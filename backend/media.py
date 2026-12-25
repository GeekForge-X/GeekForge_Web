# 普通媒体配置、子进程管理、ZLMediaKit 实际流查询及播放协商。
import asyncio
import base64
import configparser
import json
import logging
import math
import os
import socket
import secrets
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from time import monotonic
from typing import Annotated, Literal
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import APIRouter, Body, HTTPException
from fastapi import Request as ClientRequest
from pydantic import BaseModel, ConfigDict, Field

# ==================== 配置与校验 ====================
CONFIG_PATH = Path(__file__).parent / "config" / "media.ini"
# 兼容尚未增加 config_path 的板端 media.ini。
DEFAULT_ZLM_CONFIG_PATH = "/home/geekforge/ZLMediaKit/config.ini"
# 仅为直连的私有 IPv4 地址指定播放候选。回环转发继续使用 ZLM 自身配置。
DIRECT_RTC_NETWORKS = (
    IPv4Network("10.0.0.0/8"),
    IPv4Network("172.16.0.0/12"),
    IPv4Network("192.168.0.0/16"),
)
API_TIMEOUT_SECONDS = 4
STOP_TIMEOUT_SECONDS = 6
VISION_UDP_HOST = "127.0.0.1"
VISION_UDP_PORT = 8888
VISION_STALE_SECONDS = 0.5
VisionModel = Literal["yolov8", "retinaface", "yolov8_pose", "yolov8_seg"]
VISION_COMMANDS = {"yolov8": b"1", "retinaface": b"2", "yolov8_pose": b"3", "yolov8_seg": b"4"}
VISION_POINTS = {"retinaface": 5, "yolov8_pose": 17}
# 参考配置续推窗口为 15 秒。
UNREGISTER_TIMEOUT_SECONDS = 17
STREAM_CHECK_SECONDS = 0.5
logger = logging.getLogger("uvicorn.error")
Bitrate = Annotated[int, Field(strict=True, gt=0, le=2147483647)]


class VisionReceiver:
    """Receive the board's local RKNN UDP snapshot and keep only the latest valid frame."""

    def __init__(self):
        self.transport = None
        self.port = VISION_UDP_PORT
        self.changed = asyncio.Event()
        self.reset(None, False)

    def reset(self, pid, enabled, generation=0, error=None, model="yolov8"):
        """每次切换使上一轮的结果失效。"""
        self.model = model
        self.pid = pid
        self.generation = generation
        self.enabled = enabled
        self.error = error
        self.started = monotonic()
        self.latest = None
        self.received_at = None
        self.changed.set()

    async def start(self):
        loop = asyncio.get_running_loop()
        receiver = self

        class DatagramReceiver:
            def connection_made(self, transport):
                receiver.transport = transport

            def datagram_received(self, data, address):
                del address
                if receiver.enabled:
                    receiver.accept_json(data)

            def error_received(self, error):
                logger.warning("视觉 UDP 接收错误: %s", error)

            def connection_lost(self, error):
                del error

        try:
            config = await asyncio.to_thread(read_config)
            self.port = config.getint("vision", "udp_port", fallback=VISION_UDP_PORT)
            if not 1 <= self.port <= 65535:
                raise ValueError("vision udp_port")
            self.transport, _ = await loop.create_datagram_endpoint(
                DatagramReceiver,
                local_addr=(VISION_UDP_HOST, self.port),
            )
        except (OSError, ValueError, KeyError, configparser.Error) as error:
            logger.warning("视觉 UDP 监听启动失败: %s", error)
            self.transport = None

    def stop(self):
        if self.transport is not None:
            self.transport.close()
            self.transport = None
        self.latest = None
        self.received_at = None

    def accept_json(self, data):
        def reject_constant(value):
            raise ValueError(value)

        try:
            payload = json.loads(data.decode("utf-8"), parse_constant=reject_constant)
            if not isinstance(payload, dict):
                return
            if self.pid is not None:
                if payload.get("pid") != self.pid or payload.get("generation") != self.generation:
                    return
                error = payload.get("error")
                if isinstance(error, str) and error:
                    self.reset(self.pid, False, self.generation, error[:128], self.model)
                    return
            frame_width = payload.get("frame_width")
            frame_height = payload.get("frame_height")
            frame_sequence = payload.get("frame_seq", 0)
            results = payload.get("results")
            if type(frame_width) not in (int, float) or type(frame_height) not in (int, float):
                return
            if not math.isfinite(frame_width) or not math.isfinite(frame_height):
                return
            if frame_width <= 0 or frame_height <= 0 or frame_width > 8192 or frame_height > 8192:
                return
            if type(frame_sequence) not in (int, float) or not math.isfinite(frame_sequence):
                return
            if not isinstance(results, list) or len(results) > 128:
                return

            detections = []
            for result in results:
                if not isinstance(result, dict):
                    return
                label = result.get("cls")
                confidence = result.get("conf")
                values = [result.get("left"), result.get("top"), result.get("right"), result.get("bottom")]
                if not isinstance(label, str) or not label or len(label) > 64:
                    return
                if type(confidence) not in (int, float) or not math.isfinite(confidence):
                    return
                if confidence < 0 or confidence > 1:
                    return
                if any(type(value) not in (int, float) or not math.isfinite(value) for value in values):
                    return

                left, top, right, bottom = values
                left = max(0.0, min(1.0, left / frame_width))
                top = max(0.0, min(1.0, top / frame_height))
                right = max(0.0, min(1.0, right / frame_width))
                bottom = max(0.0, min(1.0, bottom / frame_height))
                if not left < right or not top < bottom:
                    continue
                points = result.get("points", [])
                if not isinstance(points, list) or len(points) != VISION_POINTS.get(self.model, 0):
                    return
                normalized_points = []
                for point in points:
                    if not isinstance(point, list) or len(point) != 3:
                        return
                    if any(type(v) not in (int, float) or not math.isfinite(v) for v in point):
                        return
                    x, y, score = point
                    if not (0 <= x <= frame_width and 0 <= y <= frame_height and 0 <= score <= 1):
                        return
                    normalized_points.append([x / frame_width, y / frame_height, score])
                detections.append({
                    "points": normalized_points,
                    "label": label,
                    "confidence": confidence,
                    "left": left,
                    "top": top,
                    "right": right,
                    "bottom": bottom,
                })

            # 每个像素为实例序号，0 表示背景。当前两档视频均为 16:9。
            mask = payload.get("mask")
            if self.model == "yolov8_seg" and detections:
                if not isinstance(mask, str) or len(mask) != 19200:
                    return
                pixels = base64.b64decode(mask, validate=True)
                if len(pixels) != 160 * 90 or max(pixels) > len(detections):
                    return
            elif mask is not None:
                return
            self.latest = {
                "mask": mask,
                "status": "live",
                "model": self.model,
                "frame_width": int(frame_width),
                "frame_height": int(frame_height),
                "frame_seq": int(frame_sequence),
                "detections": detections,
            }
            self.received_at = monotonic()
            self.changed.set()
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError, OverflowError):
            return

    def web_state(self, running):
        if not running and self.pid is not None:
            self.reset(None, False)
        state = self.snapshot()
        state.update(running=running, enabled=self.enabled, error=self.error)
        if self.enabled and self.latest is None:
            state["status"] = "starting"
            if monotonic() - self.started > 5:
                state["status"] = "stale"
        if state["status"] == "stale":
            state["detections"] = []
            state["mask"] = None
        return state

    def snapshot(self):
        if self.latest is None or self.received_at is None:
            return {
                "status": "disconnected",
                "model": self.model,
                "frame_width": None,
                "frame_height": None,
                "frame_seq": None,
                "age_ms": None,
                "detections": [],
            }

        age_seconds = monotonic() - self.received_at
        age_ms = round(age_seconds * 1000)
        status = "live"
        if age_seconds > VISION_STALE_SECONDS:
            status = "stale"
        snapshot = dict(self.latest)
        snapshot["status"] = status
        snapshot["age_ms"] = age_ms
        snapshot["detections"] = [dict(detection) for detection in snapshot["detections"]]
        return snapshot


vision_receiver = VisionReceiver()


class MediaUpdate(BaseModel):
    """只接受两档分辨率及视频目标码率，禁止传入路径或命令。"""

    model_config = ConfigDict(extra="forbid")
    resolution: Literal["720p", "1080p"] | None = None
    video_bitrate_720p_bps: Bitrate | None = None
    video_bitrate_1080p_bps: Bitrate | None = None


class PlaybackOffer(BaseModel):
    """浏览器播放 SDP 提议。"""

    model_config = ConfigDict(extra="forbid")
    sdp: str = Field(min_length=1, max_length=65536)


def public_settings(config):
    """仅返回可公开的参数，码率限制与 C++ 正整数范围一致。"""
    media = config["media"]
    settings = MediaUpdate(
        resolution=media["resolution"],
        video_bitrate_720p_bps=int(media["video_bitrate_720p_bps"]),
        video_bitrate_1080p_bps=int(media["video_bitrate_1080p_bps"]),
    )
    audio_bitrate_bps = int(media["audio_bitrate_bps"])
    if not 0 < audio_bitrate_bps <= 2147483647:
        raise ValueError("audio_bitrate_bps")
    return {**settings.model_dump(), "audio_bitrate_bps": audio_bitrate_bps}


def read_config():
    """按请求读取配置，缺少媒体配置不影响 Web 启动。"""
    config = configparser.ConfigParser(interpolation=None)
    with CONFIG_PATH.open(encoding="utf-8-sig") as source:
        config.read_file(source)
    for name in ("executable", "camera_device", "audio_device"):
        if not config["media"][name]:
            raise ValueError(name)
    server = config["zlmediakit"]
    for name in ("api_base_url", "app", "stream"):
        if not server[name]:
            raise ValueError(name)
    if not 1 <= int(server["rtsp_port"]) <= 65535:
        raise ValueError("rtsp_port")
    public_settings(config)

    return config


async def load_config():
    """将文件读写和网络访问移出事件循环。"""
    try:
        return await asyncio.to_thread(read_config)
    except (OSError, ValueError, KeyError, configparser.Error) as error:
        raise HTTPException(500, "请检查板端 media.ini") from error


def save_config(config):
    """同目录写完再替换，写入失败保留原配置。"""
    pending = CONFIG_PATH.with_suffix(".ini.new")
    try:
        with pending.open("w", encoding="utf-8") as output:
            config.write(output)
        pending.replace(CONFIG_PATH)
    finally:
        pending.unlink(missing_ok=True)


def media_command(config):
    """根据档位选取独立码率，参数数组不经过 shell。"""
    media = config["media"]
    server = config["zlmediakit"]
    resolution = media["resolution"]
    stream_path = f"{server['app']}/{server['stream']}"
    command = [
        media["executable"],
        "--camera-device", media["camera_device"],
        "--audio-device", media["audio_device"],
        "--resolution", resolution,
        "--video-bitrate-bps", media[f"video_bitrate_{resolution}_bps"],
        "--audio-bitrate-bps", media["audio_bitrate_bps"],
        "--rtsp-url", f"rtsp://127.0.0.1:{server['rtsp_port']}/{stream_path}",
    ]

    # 默认关闭时也传入模型路径，播放期间可直接启用。
    if "vision" in config:
        vision = config["vision"]
        try:
            confidence = vision.getfloat("confidence", fallback=0.60)
            port = vision.getint("udp_port", fallback=VISION_UDP_PORT)
            if not 0 <= confidence <= 1 or not 1 <= port <= 65535:
                raise ValueError("视觉参数越界")
            enabled = str(vision.getboolean("enabled", fallback=False)).lower()
            command.extend([
                "--enable-vision", enabled,
                "--model-path", vision.get("model_path") or "/dev/null",
                "--labels-path", vision.get("labels_path") or "/dev/null",
                "--detection-udp-host", VISION_UDP_HOST,
                "--detection-udp-port", str(port),
                "--detection-confidence", str(confidence),
            ])
        except ValueError:
            logger.warning("视觉配置无效，仅启动普通音视频")
    return command


# ==================== 媒体服务 ====================
def read_api_secret(server):
    """只读管理请求优先使用非空环境变量，否则从本机配置读取，不缓存或回写。"""
    override = os.getenv("GF_ZLM_SECRET", "").strip()
    if override:
        return override

    config_path = Path(server.get("config_path", DEFAULT_ZLM_CONFIG_PATH))
    # ZLMediaKit 允许重复节。关闭插值，保留密钥中的百分号等字符。
    config = configparser.ConfigParser(strict=False, interpolation=None, default_section="")
    try:
        with config_path.open(encoding="utf-8-sig") as source:
            config.read_file(source)
    except FileNotFoundError:
        raise HTTPException(503, "ZLMediaKit 配置文件不存在，请检查 media.ini 的 config_path") from None
    except PermissionError:
        raise HTTPException(503, "Web 运行用户无权读取 ZLMediaKit 配置文件") from None
    except (OSError, UnicodeError, configparser.Error):
        # 解析异常可能包含配置原文，禁止向接口或日志转发。
        raise HTTPException(503, "无法读取或解析 ZLMediaKit 配置文件，请检查路径和格式") from None

    secret = config.get("api", "secret", fallback="").strip()
    if not secret:
        raise HTTPException(503, "ZLMediaKit 配置文件的 [api] secret 缺失或为空")
    return secret


def local_media_ip(request: ClientRequest) -> str | None:
    """读取 Uvicorn 已接受连接的板端地址。忽略客户端 IP、Host 和各类转发头。"""
    endpoint = request.scope.get("server")
    if not endpoint or not endpoint[0]:
        return None
    try:
        address = IPv4Address(endpoint[0])
    except ValueError:
        return None
    for network in DIRECT_RTC_NETWORKS:
        if address in network:
            return str(address)
    return None


def playback_candidates(server, local_ip):
    """每次协商读取板端实际 RTC 端口。只覆盖本次播放，不写回 ZLM 配置。"""
    if not local_ip:
        return {}

    config_path = Path(server.get("config_path", DEFAULT_ZLM_CONFIG_PATH))
    config = configparser.ConfigParser(strict=False, interpolation=None, default_section="")
    try:
        with config_path.open(encoding="utf-8-sig") as source:
            config.read_file(source)
        rtc = config["rtc"]
        candidates = {}
        for field, parameter in (("port", "cand_udp"), ("tcpPort", "cand_tcp")):
            port = rtc.getint(field, fallback=0)
            if not 0 <= port <= 65535:
                raise ValueError(field)
            if port > 0:
                candidates[parameter] = f"{local_ip}:{port}"
    except (OSError, ValueError, KeyError, configparser.Error):
        # 配置文件可能含有密钥，不输出原文。读取失败时保留原有播放协商方式。
        logger.warning("无法读取 ZLMediaKit 的 [rtc] 端口，本次沿用默认候选地址")
        return {}

    if candidates:
        logger.info("WebRTC 直连候选 %s", candidates)
    else:
        logger.warning("未找到已启用的 RTC 端口，本次沿用默认候选地址")
    return candidates


def query_server(server, offer=None, local_ip=None, action="play"):
    """查询指定流或转交播放协商，管理凭据只在本机请求体中使用。"""
    parameters = {"app": server["app"], "stream": server["stream"]}
    base_url = server["api_base_url"].rstrip("/")
    if offer is None:
        parameters["schema"] = "rtsp"
        parameters["secret"] = read_api_secret(server)
        request = Request(base_url + "/index/api/getMediaList", urlencode(parameters).encode())
    else:
        parameters["type"] = action
        parameters.update(playback_candidates(server, local_ip))
        request = Request(
            base_url + "/index/api/webrtc?" + urlencode(parameters),
            offer.encode(),
            headers={"Content-Type": "text/plain"},
        )
    with urlopen(request, timeout=API_TIMEOUT_SECONDS) as response:
        result = json.load(response)
    if not isinstance(result, dict) or "code" not in result:
        raise ValueError("媒体服务响应异常")
    if offer is None and result["code"] == -100:
        raise HTTPException(503, "ZLMediaKit 管理 API 认证失败，请核对运行配置及 GF_ZLM_SECRET")
    return result


def stream_details(server, result):
    """区别 API 不可达、查询被拒、无流和轨道未知。"""
    details = dict(
        media_server_online=None,
        stream_online=None,
        video_track_ready=None,
        audio_track_ready=None,
        video_width=None,
        video_height=None,
    )
    if result is None:
        details["media_server_online"] = False
        return details
    details["media_server_online"] = True
    if result["code"] != 0:
        return details
    streams = result.get("data")
    if streams is None:
        streams = []
    if not isinstance(streams, list):
        return details
    details["stream_online"] = False
    for stream in streams:
        if stream.get("app") != server["app"] or stream.get("stream") != server["stream"]:
            continue
        if stream.get("schema") != "rtsp":
            continue
        details["stream_online"] = True
        tracks = stream.get("tracks")
        if not isinstance(tracks, list):
            break
        details.update(video_track_ready=False, audio_track_ready=False)
        for track in tracks:
            ready = track.get("ready")
            if not isinstance(ready, bool):
                ready = None
            if track.get("codec_type") == 0:
                details["video_track_ready"] = ready
                details["video_width"] = track.get("width")
                details["video_height"] = track.get("height")
            elif track.get("codec_type") == 1:
                details["audio_track_ready"] = ready
        break
    return details


async def probe_stream(config):
    """网络异常只影响媒体查询，不阻止用户停止采集。"""
    server = config["zlmediakit"]
    try:
        result = await asyncio.to_thread(query_server, server)
    except (OSError, ValueError):
        result = None
    return stream_details(server, result)


# ==================== 音频配置与本地播放控制 ====================
NOISE_LEVELS = ("low", "moderate", "high", "very-high")
TALK_WAIT_SECONDS = 15


class AudioSettings(BaseModel):
    """板端软件音量与采集处理偏好，禁止额外字段和隐式类型转换。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    speaker_volume: int = Field(default=50, ge=0, le=100)
    # DSP 后的采集软件增益，100% 保留原始电平。
    microphone_gain: int = Field(default=100, ge=0, le=100)
    noise_suppression: bool = True
    noise_suppression_level: Literal["low", "moderate", "high", "very-high"] = "moderate"
    echo_cancellation: bool = True
    high_pass_filter: bool = True
    auto_gain_control: bool = False

    def packet(self):
        """本地进程固定顺序，与 audio.cpp 一致。"""
        return " ".join(map(str, (
            self.speaker_volume, int(self.noise_suppression), NOISE_LEVELS.index(self.noise_suppression_level),
            int(self.echo_cancellation), int(self.high_pass_filter), int(self.auto_gain_control),
            self.microphone_gain,
        )))


def audio_settings(config):
    """旧 media.ini 没有音频节时使用默认值。"""
    try:
        if "audio" not in config:
            return AudioSettings()
        return AudioSettings.model_validate_json(config["audio"]["settings"])
    except (KeyError, ValueError) as error:
        raise HTTPException(500, "请检查 media.ini 的 audio.settings") from error


def close_push(server):
    """只注销本次生成的随机 RTSP 流，密钥不进入 URL。"""
    body = {"app": server["app"], "stream": server["stream"], "schema": "rtsp",
            "vhost": "__defaultVhost__", "force": 1, "secret": read_api_secret(server)}
    url = server["api_base_url"].rstrip("/") + "/index/api/close_streams"
    with urlopen(Request(url, urlencode(body).encode()), timeout=API_TIMEOUT_SECONDS) as response:
        if json.load(response).get("code") != 0:
            logger.warning("对讲流注销被拒绝")


class AudioLink:
    """每个进程一个继承的本地消息通道，不使用固定端口或视觉 stdin。"""

    def __init__(self):
        """初始化进程能力缓存。"""
        self.channel = None
        self.reset()

    def reset(self):
        """丢弃旧进程的能力与播放状态。"""
        if self.channel:
            self.channel.close()
        self.channel = None
        self.state = "idle"
        self.capabilities = None

    async def spawn(self, command, config, talk_only=False):
        """Linux socketpair 随子进程启动，关闭父端也会通知子进程退出。"""
        self.reset()
        settings = audio_settings(config)
        parent, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
        parent.setblocking(False)
        env = {**os.environ, "GF_AUDIO_FD": str(child.fileno()), "GF_AUDIO_SETTINGS": settings.packet(),
               "GF_SPEAKER_DEVICE": config["media"].get("speaker_device", "plughw:0,0")}
        if talk_only:
            env["GF_TALK_ONLY"] = "1"
        else:
            env["GF_VISION_PIPE"] = "1"
        try:
            process = await asyncio.create_subprocess_exec(
                *command, stdin=asyncio.subprocess.PIPE, env=env, pass_fds=(child.fileno(),)
            )
        except BaseException:
            parent.close()
            raise
        finally:
            child.close()
        self.channel = parent
        return process

    def read(self):
        """只保留最新状态，实际存在的插件由运行中的媒体进程报告。"""
        while self.channel:
            try:
                packet = self.channel.recv(128)
            except BlockingIOError:
                return
            except OSError:
                packet = b""
            if not packet:
                self.reset()
                self.state = "error"
                return
            self.state, dsp, probe, playback = packet.decode().split()
            self.capabilities = {"dsp": dsp == "1", "probe": probe == "1", "playback": playback == "1"}

    def send(self, command):
        """本地队列不可用时明确报错，不阻塞设备控制循环。"""
        if self.channel is None:
            raise HTTPException(503, "音频控制通道未连接")
        try:
            self.channel.send(command.encode())
        except OSError as error:
            raise HTTPException(503, "音频控制通道不可用") from error


class TalkSession:
    """独立管理 WebRTC 发布身份，按视频状态将播放交给唯一的媒体进程。"""

    def __init__(self):
        """对讲默认关闭，不从配置恢复。"""
        self.link = AudioLink()
        self.receiver = None
        self.owner = None
        self.server = None
        self.task = None
        self.state = "idle"
        self.detail = ""
        self.url = None

    async def stop_receiver(self):
        """仅回收不带摄像头的播放进程。"""
        if self.receiver is None:
            return
        process = self.receiver
        self.link.reset()
        try:
            await asyncio.wait_for(process.wait(), STOP_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            if process.returncode is None:
                process.kill()
            await process.wait()
        self.receiver = None

    async def attach(self, config):
        """上行不重新协商，视频启停时仅迁移本机 RTSP 接收端。"""
        if not self.url:
            return
        if not session.running() and self.receiver is None:
            self.receiver = await self.link.spawn([config["media"]["executable"]], config, talk_only=True)
        self.link.send("play " + self.url)
        self.state = "starting"

    async def stop(self):
        """停止板端播放和所属推流，允许重复调用。"""
        if self.task and self.task != asyncio.current_task():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        self.task = None
        server = self.server
        self.server = self.owner = self.url = None
        self.state = "idle"
        if self.receiver:
            await self.stop_receiver()
        elif server and self.link.channel:
            try:
                self.link.send("stop")
            except HTTPException:
                logger.warning("对讲播放停止指令未送达")
        if server:
            try:
                await asyncio.to_thread(close_push, server)
            except (OSError, ValueError, HTTPException):
                logger.warning("对讲流注销未确认，请检查 ZLMediaKit")

    async def migrate(self):
        """只迁移本机接收支路，失败时不影响视频启动及停止。"""
        if not self.url:
            return
        try:
            await self.attach(await load_config())
        except (HTTPException, OSError):
            await self.stop()
            self.state = "error"
            self.detail = "板端对讲接收端切换失败"

    def opus_registered(self, result):
        """仅接受本次发布的 RTSP Opus 音轨。"""
        if result["code"] != 0:
            raise ValueError("无法查询对讲流")
        for stream in result.get("data") or []:
            if stream.get("stream") != self.server["stream"] or stream.get("schema") != "rtsp":
                continue
            for track in stream.get("tracks") or []:
                if track.get("codec_type") != 1 or track.get("ready") is False:
                    continue
                if str(track.get("codec_id_name", "")).lower() != "opus":
                    raise ValueError("对讲 RTSP 音轨不是 Opus")
                return True
        return False

    async def monitor(self):
        """手机设置 Answer 后才可能注册 RTSP，等待期间不占用媒体锁。"""
        started = monotonic()
        try:
            while self.server:
                if not self.url:
                    result = await asyncio.to_thread(query_server, self.server)
                    if self.opus_registered(result):
                        async with session.lock:
                            server = self.server
                            path = f"{server['app']}/{server['stream']}"
                            self.url = f"rtsp://127.0.0.1:{server['rtsp_port']}/{path}"
                            await self.attach(await load_config())
                    if not self.url and monotonic() - started > TALK_WAIT_SECONDS:
                        raise ValueError("未检测到 RTSP Opus 流，请检查 ZLMediaKit 推流和协议转换")
                else:
                    async with session.lock:
                        self.link.read()
                        if self.link.state == "error":
                            raise ValueError("板端播放中断，请检查 RTSP、音频插件和声卡占用")
                        if self.link.state == "playing":
                            self.state = "playing"
                        if self.state == "starting" and monotonic() - started > TALK_WAIT_SECONDS + 10:
                            raise ValueError("板端未收到播放音频")
                        if self.state == "playing":
                            started = monotonic()
                await asyncio.sleep(0.5)
        except (OSError, HTTPException, ValueError, TypeError, AttributeError) as error:
            async with session.lock:
                await self.stop()
                self.state = "error"
                self.detail = "对讲播放失败，请检查板端服务"
                if type(error) is ValueError:
                    self.detail = str(error)


talk = TalkSession()


# ==================== 子进程管理 ====================
class MediaSession:
    """只持有本实例创建的进程，串行处理写请求。"""

    def __init__(self):
        """初始关闭，保留最近一次退出信息。"""
        self.lock = asyncio.Lock()
        self.process = None
        self.owner_id = None
        self.last_error = None
        self.exit_code = None
        self.vision_error = None
        self.last_stream = None
        self.unregister_deadline = 0.0

    def running(self):
        """收集意外退出信息，不能根据流名推断进程归属。"""
        if self.process is None:
            return False
        if self.process.returncode is None:
            return True
        self.exit_code = self.process.returncode
        self.last_error = f"媒体进程已退出，退出码 {self.exit_code}"
        self.process = None
        self.owner_id = None
        return False

    async def launch(self, config, client_id):
        """切档和快速重开共用原流的注销窗口。反复点击不延长等待，不接管外部流。"""
        if self.running():
            return
        server = config["zlmediakit"]
        stream = (server["api_base_url"], server["app"], server["stream"])
        started = monotonic()
        checks = 0
        while True:
            details = await probe_stream(config)
            checks += 1
            if details["stream_online"] is None:
                raise HTTPException(503, "无法查询 ZLMediaKit，请检查服务和 API 凭据")
            if not details["stream_online"]:
                break
            remaining = self.unregister_deadline - monotonic()
            if stream != self.last_stream or remaining <= 0:
                raise HTTPException(409, "同名流仍在发布或等待注销，请稍后重试")
            await asyncio.sleep(min(STREAM_CHECK_SECONDS, remaining))
        self.unregister_deadline = 0.0
        spawn_started = monotonic()
        try:
            command = media_command(config)
            enabled = False
            self.vision_error = None
            if "--enable-vision" in command:
                index = command.index("--enable-vision") + 1
                port = int(command[command.index("--detection-udp-port") + 1])
                if not vision_receiver.transport or vision_receiver.port != port:
                    command[index] = "false"
                    self.vision_error = "视觉 UDP 不可用，请检查端口并重启后端"
                enabled = command[index] == "true"
            elif "vision" in config:
                self.vision_error = "视觉配置无效"
            await talk.stop_receiver()
            self.process = await talk.link.spawn(command, config)
            vision_receiver.reset(self.process.pid, enabled, error=self.vision_error)
        except OSError as error:
            await talk.migrate()
            self.last_error = "无法启动媒体程序，请检查路径和执行权限"
            raise HTTPException(503, self.last_error) from error
        self.owner_id = client_id
        self.last_stream = stream
        await talk.migrate()
        logger.info(
            "媒体启动 %s，查流 %d 次共 %.0f ms，创建进程 %.0f ms",
            config["media"]["resolution"], checks,
            (spawn_started - started) * 1000, (monotonic() - spawn_started) * 1000,
        )
        self.last_error = None
        self.exit_code = None

    async def stop(self):
        """先发送 SIGTERM，超时仅强制停止当前持有的进程。"""
        if not self.running():
            if talk.url and not talk.receiver:
                await talk.migrate()
            return
        process = self.process
        started = monotonic()
        try:
            process.terminate()
            await asyncio.wait_for(process.wait(), STOP_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            self.last_error = "媒体进程退出超时，已强制停止"
        except ProcessLookupError:
            pass
        if process.returncode is None:
            await process.wait()
        self.exit_code = process.returncode
        # 进程退出和流注销是两个事件。只在下一次启动仍查到同名流时等待。
        self.unregister_deadline = monotonic() + UNREGISTER_TIMEOUT_SECONDS
        logger.info("媒体停止耗时 %.0f ms，退出码 %s", (monotonic() - started) * 1000, self.exit_code)
        self.process = None
        self.owner_id = None
        talk.link.reset()
        await talk.migrate()

    async def release(self, client_id=None):
        """所属页面全部离线或 Web 退出时释放设备。"""
        async with self.lock:
            if client_id is None or talk.owner == client_id:
                await talk.stop()
            if client_id is None or self.owner_id == client_id:
                await self.stop()


# ==================== 媒体 HTTP 接口 ====================
session = MediaSession()


def media_routes(channel_clients):
    """复用现有单页面标识，不引入第三条 WebSocket。"""
    router = APIRouter(prefix="/api/media")

    def check_client(client_id):
        """写操作及播放协商只允许当前业务连接所属页面。"""
        if not client_id or client_id not in channel_clients.values():
            raise HTTPException(409, "请使用当前已连接的页面")

    def audio_snapshot(settings):
        """能力为 null 表示当前没有媒体进程反馈，配置不代表算法已运行。"""
        talk.link.read()
        return {**settings.model_dump(), "capabilities": talk.link.capabilities}

    @router.get("/audio")
    async def get_audio(client_id: str):
        """读取板端持久化偏好。"""
        check_client(client_id)
        return audio_snapshot(audio_settings(await load_config()))

    @router.patch("/audio")
    async def update_audio(update: AudioSettings, client_id: str):
        """部分更新，复用媒体配置锁和原子替换。"""
        changes = update.model_dump(exclude_unset=True)
        if not changes:
            raise HTTPException(422, "请提交音频参数")
        async with session.lock:
            check_client(client_id)
            config = await load_config()
            settings = audio_settings(config).model_copy(update=changes)
            config["audio"] = {"settings": settings.model_dump_json()}
            try:
                await asyncio.to_thread(save_config, config)
            except OSError as error:
                raise HTTPException(500, "保存音频配置失败") from error
            if session.running() or talk.receiver:
                talk.link.send("set " + settings.packet())
            return audio_snapshot(settings)

    @router.post("/talk")
    async def start_talk(request: ClientRequest, offer: PlaybackOffer, client_id: str):
        """只允许单条 Opus 音频上行。服务端决定流名和候选地址。"""
        lines = offer.sdp.splitlines()
        sections = [line for line in lines if line.startswith("m=")]
        if (len(sections) != 1 or not sections[0].startswith("m=audio ")
                or "a=sendonly" not in lines or " opus/48000" not in offer.sdp.lower()):
            raise HTTPException(422, "需要仅发送 Opus 的音频 Offer")
        async with session.lock:
            check_client(client_id)
            if talk.owner:
                raise HTTPException(409, "已有对讲会话，请先停止")
            config = await load_config()
            server = dict(config["zlmediakit"])
            server["stream"] = "talk_" + secrets.token_hex(12)
            try:
                answer = await asyncio.to_thread(query_server, server, offer.sdp, local_media_ip(request), "push")
            except (OSError, ValueError) as error:
                raise HTTPException(502, "ZLMediaKit 推流信令不可用") from error
            if answer["code"] != 0 or not answer.get("sdp"):
                raise HTTPException(502, "音频推流被拒绝，请检查 ZLMediaKit 版本和推流权限")
            talk.owner = client_id
            talk.server = server
            talk.state = "starting"
            talk.detail = ""
            talk.task = asyncio.create_task(talk.monitor())
            return {"sdp": answer["sdp"]}

    @router.get("/talk")
    async def talk_status(client_id: str):
        """区分信令就绪、实际收到 PCM 和异常退出。"""
        check_client(client_id)
        return {"state": talk.state, "detail": talk.detail}

    @router.post("/talk/stop")
    async def stop_talk(client_id: str):
        """只停止当前客户端上行。"""
        async with session.lock:
            check_client(client_id)
            if talk.owner and talk.owner != client_id:
                raise HTTPException(409, "对讲属于其他客户端")
            await talk.stop()
            talk.detail = ""
            return {"state": talk.state}

    @router.get("/config")
    async def get_config():
        """读取公开配置。"""
        return public_settings(await load_config())

    @router.patch("/config")
    async def update_config(update: MediaUpdate, client_id: str):
        """保存参数，仅生效命令变化时重启，启动失败明确说明已保存。"""
        changes = update.model_dump(exclude_unset=True)
        if not changes or None in changes.values():
            raise HTTPException(422, "请提交非空媒体参数")
        async with session.lock:
            check_client(client_id)
            config = await load_config()
            previous_command = media_command(config)
            for name, setting in changes.items():
                config["media"][name] = str(setting)
            try:
                await asyncio.to_thread(save_config, config)
            except OSError as error:
                raise HTTPException(500, "保存 media.ini 失败") from error
            if session.running() and previous_command != media_command(config):
                await session.stop()
                try:
                    await session.launch(config, client_id)
                except HTTPException as error:
                    raise HTTPException(error.status_code, f"配置已保存，{error.detail}") from error
            return public_settings(config)

    @router.post("/start")
    async def start(client_id: str):
        """只确认进程创建结果，流注册通过状态接口核对。"""
        async with session.lock:
            check_client(client_id)
            await session.launch(await load_config(), client_id)
            return {"process_running": session.running()}

    @router.post("/vision")
    async def set_vision(
        client_id: str,
        enabled: Annotated[bool, Body(embed=True, strict=True)],
        model: Annotated[VisionModel, Body()] = "yolov8",
    ):
        """只向当前页面的媒体子进程写入一个开关字节。"""
        async with session.lock:
            check_client(client_id)
            if not session.running() or session.owner_id != client_id:
                raise HTTPException(409, "请先打开音视频")
            if session.vision_error or not vision_receiver.transport:
                raise HTTPException(503, session.vision_error or "视觉 UDP 不可用")
            if enabled != vision_receiver.enabled or (enabled and model != vision_receiver.model):
                process = session.process
                command = b"0"
                if enabled:
                    command = VISION_COMMANDS[model]
                try:
                    process.stdin.write(command)
                    vision_receiver.reset(process.pid, enabled, vision_receiver.generation + 1, model=model)
                    await process.stdin.drain()
                except (OSError, RuntimeError) as error:
                    vision_receiver.reset(None, False)
                    raise HTTPException(503, "视觉控制通道已关闭") from error
            return vision_receiver.web_state(True)

    @router.post("/stop")
    async def stop(client_id: str):
        """停止不依赖媒体服务器或配置文件可用。"""
        async with session.lock:
            check_client(client_id)
            await session.stop()
            return {"process_running": session.running()}

    @router.get("/status")
    async def get_status():
        """分别返回服务、流、进程状态，外部流可能独立存在。"""
        details = await probe_stream(await load_config())
        running = session.running()
        process_id = None
        if running:
            process_id = session.process.pid
        return {
            **details,
            "process_running": running,
            "process_id": process_id,
            "exit_code": session.exit_code,
            "last_error": session.last_error,
        }

    @router.post("/webrtc")
    async def negotiate(request: ClientRequest, offer: PlaybackOffer, client_id: str):
        """只允许播放配置指定的流，不接受任意转发地址。"""
        check_client(client_id)
        if not session.running() or session.owner_id != client_id:
            raise HTTPException(409, "当前页面未启动媒体进程")
        config = await load_config()
        try:
            answer = await asyncio.to_thread(
                query_server,
                config["zlmediakit"],
                offer.sdp,
                local_media_ip(request),
            )
        except (OSError, ValueError) as error:
            raise HTTPException(502, "媒体信令服务不可用") from error
        if answer["code"] != 0 or not answer.get("sdp"):
            raise HTTPException(502, "WebRTC 播放协商失败")
        return {"sdp": answer["sdp"]}

    return router
