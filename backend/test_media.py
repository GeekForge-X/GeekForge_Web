# 普通媒体配置、启动参数和子进程清理的本地回归，不连接硬件。
import asyncio
import base64
import json
import os
import sys
import unittest

import media as media_backend
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from media import MediaSession, MediaUpdate, VisionReceiver, media_command, read_api_secret, read_config


class MediaTests(unittest.IsolatedAsyncioTestCase):
    """仅检查接口边界和本实例的进程归属。"""

    def test_api_secret(self):
        """重复节和特殊字符不影响读取，环境变量覆盖时无需打开文件。"""
        with TemporaryDirectory() as directory, patch.dict(os.environ, GF_ZLM_SECRET=""):
            path = Path(directory) / "config.ini"
            server = {"config_path": str(path)}
            secret = token_hex() + "%&="
            path.write_text(f"[http]\nport=8080\n[api]\nsecret={secret}\n[http]\n", encoding="utf-8")
            self.assertTrue(read_api_secret(server) == secret)
            os.environ["GF_ZLM_SECRET"] = token_hex()
            path.unlink()
            self.assertTrue(read_api_secret(server) == os.environ["GF_ZLM_SECRET"])

    def test_api_secret_errors(self):
        """缺少文件、权限或密钥时返回不同提示，解析异常不回显配置原文。"""
        with TemporaryDirectory() as directory, patch.dict(os.environ, GF_ZLM_SECRET=""):
            path = Path(directory) / "config.ini"
            server = {"config_path": str(path)}
            with self.assertRaisesRegex(HTTPException, "不存在"):
                read_api_secret(server)
            with patch.object(Path, "open", side_effect=PermissionError):
                with self.assertRaisesRegex(HTTPException, "无权读取"):
                    read_api_secret(server)
            path.write_text("[api]\nsecret=  \n", encoding="utf-8")
            with self.assertRaisesRegex(HTTPException, "缺失或为空"):
                read_api_secret(server)
            malformed = token_hex()
            path.write_text(malformed, encoding="utf-8")
            with self.assertRaises(HTTPException) as failure:
                read_api_secret(server)
            self.assertEqual(failure.exception.status_code, 503)
            self.assertNotIn(malformed, failure.exception.detail)

    def test_config(self):
        """切档后使用对应码率，命令行显式指定采集路径。"""
        config = read_config()
        for resolution in ("720p", "1080p"):
            media = config["media"]
            media["resolution"] = resolution
            command = media_command(config)
            bitrate = command[command.index("--video-bitrate-bps") + 1]
            self.assertEqual(bitrate, media[f"video_bitrate_{resolution}_bps"])
            self.assertEqual(command[command.index("--camera-device") + 1], media["camera_device"])

    def test_vision_payload_normalization(self):
        """像素检测框按源宽高归一化，并拒绝越界置信度和畸形 JSON。"""
        receiver = VisionReceiver()
        receiver.accept_json(json.dumps({
            "frame_seq": 12,
            "frame_width": 1920,
            "frame_height": 1080,
            "count": 1,
            "results": [{
                "cls": "person",
                "left": 192,
                "top": 108,
                "right": 960,
                "bottom": 540,
                "conf": 0.92,
            }],
        }).encode("utf-8"))

        snapshot = receiver.snapshot()
        self.assertEqual(snapshot["frame_seq"], 12)
        self.assertEqual(snapshot["status"], "live")
        detection = snapshot["detections"][0]
        self.assertEqual(detection["label"], "person")
        self.assertEqual(detection["left"], 0.1)
        self.assertEqual(detection["right"], 0.5)

        receiver.accept_json(b'{"frame_width":1920,"frame_height":1080,"results":[{"cls":"person","left":0,"top":0,"right":100,"bottom":100,"conf":2}]}' )
        self.assertEqual(receiver.snapshot()["detections"][0]["label"], "person")

        receiver.accept_json(b"not json")
        self.assertEqual(receiver.snapshot()["detections"][0]["label"], "person")

    def test_vision_generation(self):
        receiver = VisionReceiver()
        receiver.reset(123, True, 1)
        frame = {"pid": 123, "generation": 1, "frame_width": 640, "frame_height": 360,
                 "results": [{"cls": "行人", "conf": 0.95, "left": 1, "top": 2,
                              "right": 40, "bottom": 80}]}
        packet = json.dumps(frame, ensure_ascii=False).encode()
        receiver.accept_json(packet)
        self.assertEqual(receiver.web_state(True)["detections"][0]["label"], "行人")
        receiver.received_at -= 1
        self.assertEqual(receiver.web_state(True)["detections"], [])
        receiver.reset(123, False, 2)
        receiver.accept_json(packet)
        self.assertEqual(receiver.web_state(True)["detections"], [])
        receiver.reset(123, True, 3)
        receiver.accept_json(json.dumps({"pid": 123, "generation": 3, "error": "失败"}).encode())
        self.assertFalse(receiver.web_state(True)["enabled"])
        self.assertEqual(receiver.web_state(True)["error"], "失败")
        self.assertIsNone(receiver.web_state(False)["error"])

    def test_model_overlays(self):
        receiver = VisionReceiver()
        box = {"cls": "人体", "conf": 0.9, "left": 1, "top": 2, "right": 40, "bottom": 80}
        frame = {"pid": 42, "generation": 1, "frame_width": 640, "frame_height": 360, "results": [box]}
        for name, count in (("retinaface", 5), ("yolov8_pose", 17)):
            receiver.reset(42, True, 1, model=name)
            box["points"] = [[320, 90, 0.9]] * count
            receiver.accept_json(json.dumps(frame).encode())
            self.assertEqual(receiver.snapshot()["detections"][0]["points"][-1], [0.5, 0.25, 0.9])
        receiver.reset(42, True, 2, model="yolov8_seg")
        receiver.accept_json(json.dumps(frame).encode())
        self.assertEqual(receiver.snapshot()["detections"], [])
        frame["generation"] = 2
        box["points"] = []
        for pixel in (2, 1):
            frame["mask"] = base64.b64encode(bytes([pixel]) * 14400).decode()
            receiver.accept_json(json.dumps(frame).encode())
            self.assertEqual(len(receiver.snapshot()["detections"]), int(pixel == 1))
        self.assertEqual(receiver.web_state(True)["mask"], frame["mask"])
        receiver.received_at -= 1
        self.assertIsNone(receiver.web_state(True)["mask"])

    def test_vision_paths_when_disabled(self):
        config = read_config()
        config["vision"]["enabled"] = "false"
        config["vision"]["model_path"] = "/missing.rknn"
        self.assertIn("/missing.rknn", media_command(config))
        config["vision"]["confidence"] = "nan"
        self.assertNotIn("--enable-vision", media_command(config))

    def test_invalid_settings(self):
        """拒绝未支持的分辨率、非法码率和外部命令。"""
        for settings in (
            {"resolution": "900p"},
            {"video_bitrate_720p_bps": True},
            {"video_bitrate_1080p_bps": 0},
            {"executable": "other"},
        ):
            with self.assertRaises(ValidationError):
                MediaUpdate(**settings)

    async def test_vision_switch_pipe(self):
        """真实子进程回显控制字节，确认同一进程可反复启停。"""
        session = MediaSession()
        receiver = VisionReceiver()
        receiver.transport = object()
        session.owner_id = "first"
        session.process = await asyncio.create_subprocess_exec(
            sys.executable, "-u", "-c",
            "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read(5))",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        )
        process = session.process
        try:
            with patch.object(media_backend, "session", session), patch.object(
                media_backend, "vision_receiver", receiver
            ):
                router = media_backend.media_routes({"device": "first"})
                switch = next(route.endpoint for route in router.routes if route.path.endswith("/vision"))
                with self.assertRaises(HTTPException):
                    await switch("other", True)
                self.assertTrue((await switch("first", True))["enabled"])
                await switch("first", True)
                for model in ("retinaface", "yolov8_pose", "yolov8_seg"):
                    self.assertEqual((await switch("first", True, model))["model"], model)
                self.assertFalse((await switch("first", False))["enabled"])
                self.assertEqual(await asyncio.wait_for(process.stdout.readexactly(5), 3), b"12340")
                self.assertEqual(receiver.generation, 5)
        finally:
            await session.stop()

    async def test_release(self):
        """用独立短时 Python 子进程检查非所属页面释放及重复停止。"""
        session = MediaSession()
        session.owner_id = "first"
        session.process = await asyncio.create_subprocess_exec(
            sys.executable, "-c", "import time; time.sleep(10)"
        )
        try:
            await session.release("second")
            self.assertTrue(session.running())
        finally:
            await session.release("first")
        await session.stop()
        self.assertFalse(session.running())
        self.assertIsNotNone(session.exit_code)
