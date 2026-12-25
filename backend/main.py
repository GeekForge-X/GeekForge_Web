# FastAPI 入口。Uvicorn 加载 main:app，HTTP 管理配置，两个业务 WebSocket 共用进程内快照。
import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from config import DriveSettings, DeviceConfig
from hub import HubDevice
from media import media_routes, session as media_session, vision_receiver
from system import EMPTY_METRICS, sample_linux_metrics


# ==================== 推送周期（秒） ====================
DEVICE_INTERVAL_SECONDS = 0.05  # 20 Hz
SYSTEM_INTERVAL_SECONDS = 1.0  # 1 Hz


# 同一页面的设备、系统通道各占一个位置。只记录通道路径和临时标识，断开即删除。
channel_clients: dict[str, str] = {}


# ==================== 生命周期与共享时钟 ====================
# 按单调时间更新设备快照。设备目标周期 50 ms（20 Hz），系统约每秒采样一次，均不依赖客户端数量。
async def run_device_clock():
    next_frame_time = monotonic()
    while True:
        current_time = monotonic()
        device.refresh(current_time)
        # 唤醒正在等待的发送任务后立即清除事件。慢连接错过的帧不补发。
        frame_ready.set()
        frame_ready.clear()
        # 没有新检测帧时仍需检查数据过期及媒体进程退出。
        vision_receiver.changed.set()
        # 以计划时刻为基准，扣除本轮计算耗时。若已错过下一帧，则从当前时间重新计时。
        next_frame_time += DEVICE_INTERVAL_SECONDS
        if next_frame_time <= current_time:
            next_frame_time = current_time + DEVICE_INTERVAL_SECONDS
        await asyncio.sleep(max(0, next_frame_time - monotonic()))


# Linux 采样独立于设备帧。固定一个线程保持 psutil 的 CPU 基准，慢查询不堆积。
async def run_linux_monitor():
    global system_state
    loop = asyncio.get_running_loop()
    next_sample_time = monotonic()
    initialize_cpu = True
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        while True:
            metrics = await loop.run_in_executor(executor, sample_linux_metrics, initialize_cpu)
            initialize_cpu = False
            current_time = monotonic()
            system_state = metrics
            next_sample_time += SYSTEM_INTERVAL_SECONDS
            if next_sample_time <= current_time:
                next_sample_time = current_time + SYSTEM_INTERVAL_SECONDS
            await asyncio.sleep(next_sample_time - current_time)
    finally:
        executor.shutdown(wait=False)


# 启动时先创建通知事件、读取设备配置和 INI，再初始化设备与系统并启动设备时钟及所需的采样任务。
# yield 期间处理请求，退出时取消并等待时钟结束。全局状态仅在当前进程内共享。
@asynccontextmanager
async def lifespan(app):
    global device_config, device, system_state, frame_ready
    frame_ready = asyncio.Event()
    device_config = DeviceConfig(None)
    device = HubDevice(device_config, DEVICE_INTERVAL_SECONDS)
    device.worker.start()
    system_state = EMPTY_METRICS
    tasks = [asyncio.create_task(run_linux_monitor())]
    tasks.append(asyncio.create_task(run_device_clock()))
    await vision_receiver.start()
    try:
        yield
    finally:
        device.stop_requested.set()
        await asyncio.to_thread(device.worker.join, 1)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await media_session.release()
        vision_receiver.stop()


# 注册生命周期。端口由启动命令指定，开发环境使用 127.0.0.1:8000。
app = FastAPI(title="GeekForge Web", lifespan=lifespan)
app.include_router(media_routes(channel_clients))


# ==================== HTTP 配置与健康检查 ====================
# 应用级请求校验异常处理器。将首个字段错误转为轮组窗口可显示的 422 detail。
@app.exception_handler(RequestValidationError)
async def invalid_config(request, exc):
    error = exc.errors()[0]
    field = error["loc"][-1]
    if request.url.path.startswith("/api/media/"):
        return JSONResponse(status_code=422, content={"detail": f"媒体参数错误 {field}"})
    reason = {
        "max_speed_ratio": "最大行驶速度比必须为 0 到 1",
        "spin_rpm": "自转转速必须是大于等于 0 的有限数值",
        "turn_ratio": "转向差速比必须是 0 到 1 之间的有限数值",
    }.get(field, "只允许提交 max_speed_ratio、turn_ratio、spin_rpm 三个数值")
    if error["type"] == "value_error":
        reason = error["msg"]
    return JSONResponse(status_code=422, content={"detail": reason})


# GET 返回只读设备信息、当前底盘已生效的参数和恢复默认用的参数。
@app.get("/api/config")
async def get_config():
    return device_config.config_snapshot()


# PATCH 接受完整 DriveSettings。校验设备上限并保存后返回生效快照，超限和写盘失败分别返回 422、500。
@app.patch("/api/config")
async def save_drive_settings(drive_settings: DriveSettings, client_id: str = "", chassis: str = ""):
    # 无连接时仍允许独立调试配置接口。页面在线期间仅接受该页面的修改。
    if channel_clients and client_id not in channel_clients.values():
        raise HTTPException(409, "设备正在由其他客户端使用")
    device.refresh(monotonic())
    if not device_config.device_spec:
        raise HTTPException(409, "设备配置未同步")
    if chassis != device_config.chassis_type:
        raise HTTPException(409, "底盘已变化，请重新打开设置")
    try:
        device.release_control()
        device_config.save_drive_settings(drive_settings)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(500, "写入 drive.ini 失败，原配置未变") from exc
    return device_config.config_snapshot()


# GET 检查 Web 服务是否可响应，不探测硬件或媒体服务。
@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"service": "GeekForge Web", "status": "ok"}


# 作为 json.loads 的回调拒绝 NaN 和正负 Infinity，交由各通道报告错误。
def reject_json_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


# 独立联通测试。合法 JSON 文本原样回送，二进制或解析错误只回报本次错误。
@app.websocket("/ws/test")
async def websocket_test(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        while True:
            event = await websocket.receive()
            if event["type"] == "websocket.disconnect":
                return

            message = event.get("text")
            if message is None:
                await websocket.send_json({"error": "Expected a JSON text message"})
                continue

            try:
                json.loads(message, parse_constant=reject_json_constant)
            except (ValueError, RecursionError):
                await websocket.send_json({"error": "Invalid JSON"})
                continue

            await websocket.send_text(message)
    except WebSocketDisconnect:
        return


# ==================== WebSocket 消息处理 ====================
# 每条连接独立发送。is_device_channel 决定消息集合，首次发送全量状态，此后按变化或采样周期推送。
async def publish_vision(websocket):
    """新结果到达立即发送，慢连接只保留最新结果，避免重复发送仅年龄变化的帧。"""
    previous = None
    while True:
        vision_receiver.changed.clear()
        state = vision_receiver.web_state(media_session.running())
        key = (vision_receiver.pid, vision_receiver.generation, state["frame_seq"],
               state["running"], state["enabled"], state["status"], state["error"])
        if key != previous:
            await websocket.send_json({"type": "vision_state", "data": state})
            previous = key
        await vision_receiver.changed.wait()


async def publish_states(websocket, is_device_channel):
    # previous_snapshots 缓存本连接上次发出的低频状态，last_system_state 标记已经发过的系统快照。
    previous_snapshots = {}
    last_system_state = None
    while True:
        if is_device_channel:
            state_snapshots = {
                "config_state": device_config.config_snapshot(),
                "control_state": device.control_state,
            }
        else:
            state_snapshots = {}
        for message_type, payload in state_snapshots.items():
            if previous_snapshots.get(message_type) != payload:
                await websocket.send_json({"type": message_type, "data": payload})
        previous_snapshots = state_snapshots
        if is_device_channel:
            await websocket.send_json({"type": "device_state", "data": device.device_state})
        elif last_system_state is not system_state:
            last_system_state = system_state
            await websocket.send_json({"type": "system_state", "data": last_system_state})
        await frame_ready.wait()


# 读取文本消息并解析 type 和 data。设备通道传入单调时间，供输入超时判断。
async def receive_messages(websocket, is_device_channel):
    while True:
        event = await websocket.receive()
        if event["type"] == "websocket.disconnect":
            return
        message_type = "unknown"
        try:
            message = json.loads(event.get("text") or "", parse_constant=reject_json_constant)
            if not isinstance(message, dict) or not isinstance(message.get("data"), dict):
                raise ValueError("需要 type 和 data 对象")
            message_type, payload = message.get("type"), message["data"]
            if not is_device_channel:
                raise ValueError("系统监控通道只读")
            device.handle_message(message_type, payload, monotonic())
            if message_type != "gamepad":
                logging.getLogger("uvicorn.error").info("设备通道已接收 %s %s", message_type, payload)
        # 错误返回 command_result，设备通道同时释放输入。
        except (ValueError, RecursionError) as error:
            if is_device_channel:
                device.release_control()
            if isinstance(error, ValidationError):
                problem = error.errors()[0]
                detail = f"{message_type} 参数错误 {problem['loc']} · {problem['msg']}"
            elif isinstance(error, (json.JSONDecodeError, RecursionError)):
                detail = "消息格式或参数无效"
            else:
                detail = str(error)
            logging.warning("通道拒绝 %s: %s", message_type, detail)
            await websocket.send_json({"type": "command_result", "data": {"ok": False, "detail": detail}})


# 单进程内先检查并占用通道，再等待握手，避免两个页面同时进入。拒绝时由前端按原间隔重连。
async def run_channel(websocket, is_device_channel):
    channel_path = websocket.scope["route"].path
    client_id = websocket.query_params.get("client_id")
    other_client_connected = bool(channel_clients) and client_id not in channel_clients.values()
    if not client_id or channel_path in channel_clients or other_client_connected:
        await websocket.close()
        return

    channel_clients[channel_path] = client_id
    tasks = []
    try:
        await websocket.accept()
        # 收发并行，任一方向结束后取消另一方向。
        tasks = [
            asyncio.create_task(handler(websocket, is_device_channel))
            for handler in (receive_messages, publish_states)
        ]
        if is_device_channel:
            tasks.append(asyncio.create_task(publish_vision(websocket)))
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            # 主动取出任务结果，使非断开类异常在清理后继续向上传递。
            task.result()
    except WebSocketDisconnect:
        pass
    finally:
        if is_device_channel:
            device.release_control()
        for task in tasks:
            task.cancel()
        del channel_clients[channel_path]
        await asyncio.gather(*tasks, return_exceptions=True)
        if client_id not in channel_clients.values():
            await media_session.release(client_id)


# 设备通道接收双摇杆、补光和释放请求。
@app.websocket("/ws/device")
async def device_channel(websocket: WebSocket):
    await run_channel(websocket, True)


# 系统通道仅推送 Linux 采样。
@app.websocket("/ws/system")
async def system_channel(websocket: WebSocket):
    await run_channel(websocket, False)


# ==================== 前端静态托管 ====================
# 在所有业务路由之后挂载首页和构建资源。未构建时仍可使用 Vite 开发代理。
FRONTEND_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if (FRONTEND_DIST / "index.html").is_file():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
