"""Hub 2.0 适配。后台线程独占客户端，读取反馈并提交设备目标。"""
import logging
import math
import os
from threading import Event, Lock, Thread
from time import monotonic

from chassis import calculate_motion
from config import DISPLAY_GEOMETRY, MOTOR_COUNTS
from device import DeviceCommand, DualStickInput, INPUT_TIMEOUT_SECONDS, LightControl, apply_drive_mode

logger = logging.getLogger("uvicorn.error")

# ==================== Hub 采集配置 ====================
# wheel 只说明硬件方案，显示模型与偏好分组由部署者指定，不向 Hub 写配置。
WHEEL_MODEL = os.getenv("GF_WHEEL_MODEL", "rubber")
MOTOR_SLOTS = ("lf", "lb", "rf", "rb")
OUTPUT_FIELDS = ("launcher_enable", "laser_enable")
HOME_ANGLE_DEG = 90.0
WHEEL_ORDER = ("lf", "rf", "lb", "rb")
TRACK_ORDER = ("lb", "rb")
REQUEST_ERRORS = ("SAFETY_LOCKED", "NOT_SYNCED", "TIMEOUT", "PARTIAL", "OFFLINE")
RECONNECT_SECONDS = 1.0
SNAPSHOT_TIMEOUT_SECONDS = 1.0  # IPC 无新快照时撤销配置及反馈，独立于 actual.stale。


# ==================== 快照校验与字段映射 ====================
# 只接受有限的 JSON 数值，拒绝把布尔和字符串隐式转换为角度或转速。
def number_in_range(measurement, minimum=-math.inf, maximum=math.inf):
    if type(measurement) not in (int, float) or not math.isfinite(measurement):
        raise ValueError("数值缺失或无效")
    if not minimum <= measurement <= maximum:
        raise ValueError("数值超出范围")
    return measurement


# NVS 的 pitch 对应 Web 的 tilt，start 仅表示启动角，不作为机械零位。
def servo_config(nvs, axis):
    minimum = number_in_range(nvs[axis + "_min_angle"], 0, 180)
    maximum = number_in_range(nvs[axis + "_max_angle"], minimum, 180)
    return dict(
        min=minimum, max=maximum,
        start=number_in_range(nvs[axis + "_start_angle"], minimum, maximum),
        speed=number_in_range(nvs[axis + "_speed"], 0),
    )


# 根据有效电机名称确认视觉轮位，不把电机减速比用作云台齿比。
def parse_device_spec(config):
    host, ram, nvs = config["host"], config["ram"], config["nvs"]
    chassis_name = host["chassis_name"]
    if chassis_name == "wheel" and WHEEL_MODEL in ("rubber", "mecanum"):
        chassis = WHEEL_MODEL
        active_names = WHEEL_ORDER
    elif chassis_name == "track":
        chassis = "track"
        active_names = TRACK_ORDER
    else:
        raise ValueError("未知底盘或轮组配置")
    names = host["motor_names"]
    if not isinstance(names, list) or host["motor_count"] != MOTOR_COUNTS[chassis]:
        raise ValueError("电机数量不匹配")
    if sorted(names) != sorted(active_names):
        raise ValueError("电机配置不匹配")
    limit = number_in_range(host["motor_max_rpm"], 0)
    if not limit or not isinstance(ram["motor_pid"], list) or len(ram["motor_pid"]) != 3:
        raise ValueError("无效的设备配置")
    return dict(
        chassis=chassis, chassis_name=chassis_name, motor_count=host["motor_count"],
        motor_names=names, motor_max_rpm=limit,
        motor_gear_ratio=number_in_range(ram["motor_gear_ratio"], 0),
        motor_pulses=number_in_range(ram["motor_pulses"], 0),
        motor_pid=[number_in_range(gain) for gain in ram["motor_pid"]],
        pan=servo_config(nvs, "pan"), tilt=servo_config(nvs, "pitch"),
        battery_warning_voltage=number_in_range(nvs["battery_warning_voltage"], 0),
        **DISPLAY_GEOMETRY,
    )


# 缺测时保持 null，清空转速数组。绝不从 target 或上一个快照补值。
def empty_feedback(reason, status=None, age_ms=None):
    return dict(
        feedback_state=reason, status=status, age_ms=age_ms,
        gimbal_pan_deg=None, gimbal_tilt_deg=None,
        laser_enable=None, launcher_enable=None,
        motor_rpm=[], battery_voltage=None, led=None, ir=None, ircut_state=None,
    )


# 有效反馈按字段降级。实际转速始终取四槽数组，履带只读取 lb、rb。
def parse_feedback(actual, chassis, status, age_ms):
    feedback = empty_feedback("invalid", status, age_ms)
    if actual.get("stale") is True:
        feedback["feedback_state"] = "stale"
        return feedback
    readings = actual.get("data")
    fresh = actual.get("valid") is True and actual.get("stale") is False
    if not fresh or not isinstance(readings, dict):
        return feedback
    for field, key, maximum in (
        ("battery_voltage", "battery_voltage", math.inf),
        ("gimbal_pan_deg", "pan_actual_angle", 180),
        ("gimbal_tilt_deg", "pitch_actual_angle", 180),
        ("led", "led_brightness", 100),
        ("ir", "ir_brightness", 100),
    ):
        try:
            feedback[field] = number_in_range(readings.get(key), 0, maximum)
        except ValueError:
            continue
    for field in OUTPUT_FIELDS:
        if isinstance(readings.get(field), bool):
            feedback[field] = readings[field]
    if isinstance(readings.get("ircut_state"), bool):
        # 反馈为 GPIO 软件输出电平，不代表机械位置检测。
        feedback["ircut_state"] = readings["ircut_state"]
    rpm = readings.get("motor_actual_rpm")
    if isinstance(rpm, list) and len(rpm) == len(MOTOR_SLOTS):
        order = WHEEL_ORDER
        if chassis == "track":
            order = TRACK_ORDER
        try:
            feedback["motor_rpm"] = [number_in_range(rpm[MOTOR_SLOTS.index(name)]) for name in order]
        except ValueError:
            pass
    feedback["feedback_state"] = "ready"
    required_fields = ("battery_voltage", "gimbal_pan_deg", "gimbal_tilt_deg", "led", "ir", "ircut_state")
    if not feedback["motor_rpm"] or any(feedback[key] is None for key in required_fields):
        feedback["feedback_state"] = "partial"
    return feedback


# 通信状态、配置同步、反馈新鲜度分开判断。只在配置可信时开放 Web 偏好设置。
def parse_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        return None, empty_feedback("offline")
    status = snapshot.get("status") or {}
    actual = snapshot.get("actual") or {}
    config = snapshot.get("config") or {}
    if not isinstance(status, dict) or not isinstance(config, dict):
        return None, empty_feedback("unsynced")
    if not isinstance(actual, dict):
        actual = {}
    # 只选择页面使用的通信字段，不转发调试计数、串口路径或其他无关数据。
    status = {key: status.get(key) for key in ("state", "reason", "config_synced", "report_hz", "report_age_ms")}
    for key in ("report_hz", "report_age_ms"):
        try:
            status[key] = number_in_range(status[key], 0)
        except ValueError:
            status[key] = None
    try:
        age_ms = number_in_range(actual.get("age_ms"), 0)
    except ValueError:
        age_ms = None
    if status.get("state") == "OFFLINE":
        return None, empty_feedback("offline", status, age_ms)
    synced = status.get("state") == "ONLINE" and status.get("config_synced") is True
    if not synced or config.get("valid") is not True:
        return None, empty_feedback("unsynced", status, age_ms)
    try:
        spec = parse_device_spec(config["data"])
    except (KeyError, ValueError, TypeError):
        return None, empty_feedback("unsynced", status, age_ms)
    return spec, parse_feedback(actual, spec["chassis"], status, age_ms)


# ==================== 设备控制 ====================
# 视觉轮位转换为固定四槽。向零取整，不因舍入突破行驶速比或硬件上限。
def motor_targets(chassis, wheel_rpm, motor_max_rpm):
    order = WHEEL_ORDER
    if chassis == "track":
        order = TRACK_ORDER
    elif chassis not in ("rubber", "mecanum"):
        raise ValueError("未知底盘，拒绝生成目标")
    targets = [0] * len(MOTOR_SLOTS)
    for name, rpm in zip(order, wheel_rpm, strict=True):
        targets[MOTOR_SLOTS.index(name)] = int(number_in_range(rpm, -motor_max_rpm, motor_max_rpm))
    return targets


# 每次以本帧软件输出角为起点，按 Hub 速度（度/秒）推进一个采集周期，水平轴向右减角。
def servo_targets(axes, spec, feedback, interval_seconds):
    targets = {}
    for axis, stick_input, target_field in (
        ("pan", -axes.gimbal_pan, "pan_target_angle"),
        ("tilt", axes.gimbal_tilt, "pitch_target_angle"),
    ):
        output_deg = feedback[f"gimbal_{axis}_deg"]
        if not stick_input or output_deg is None:
            continue
        limits = spec[axis]
        next_deg = output_deg + stick_input * limits["speed"] * interval_seconds
        target_deg = max(limits["min"], min(limits["max"], next_deg))
        if target_deg != output_deg:
            targets[target_field] = target_deg
    return targets


# 生成底盘、舵机和照明请求，不用目标覆盖反馈。外部通过短临界区同步，IPC 在锁外执行。
class DeviceControl:
    # 初次接入或恢复后需先收到一次中位输入，避免重放旧动作。
    def __init__(self):
        self.spec = None
        self.ready_until = 0
        self.pending_lights = {}
        self.unconfirmed_ircut = None
        self.ircut_confirmation_until = 0
        # 非零请求一旦准备提交就需要停车清理，不据此判断实际运动。
        self.motor_stop_required = False
        # 已尝试开启的输出在释放后仍需由工作线程关闭。
        self.outputs_to_close = set()
        self.launcher_refresh_at = 0
        self.error = ""
        self.clear_drive_input()

    # 清除输入、模式和期限。已提交的非零目标由工作线程单独撤销。
    def clear_drive_input(self):
        self.input_deadline = 0
        self.neutral_required = True
        self.pending_rpm = None
        self.pending_sticks = None
        self.home_deadline = 0
        self.requested_outputs = set()
        self.blocked_outputs = set(OUTPUT_FIELDS)
        self.launcher_input_pending = False
        self.control_state = dict(drive_mode="drive", motion_action="stop", motion_angle_deg=None)

    # 断开或反馈丢失时撤销尚未处理的亮度请求，已生效照明按 Hub 规则保持。
    def reset(self):
        self.clear_drive_input()
        self.pending_lights.clear()
        self.unconfirmed_ircut = None
        self.spec = None
        self.ready_until = 0

    # 过期输入不得通过下一帧直接续期；恢复后必须先回中。
    def expire(self, current_time):
        if self.spec is not None and current_time >= self.ready_until:
            self.error = "反馈超龄，已取消待发请求，请回中"
            self.reset()
        elif self.input_deadline and current_time >= self.input_deadline:
            self.clear_drive_input()
            self.error = "手柄输入超时，请将左摇杆回中"

    # 单次回中独立于底盘输入和照明，不改变运动期限。
    def handle_message(self, message_type, payload, current_time, config):
        self.expire(current_time)
        if message_type == "release":
            self.clear_drive_input()
            DeviceCommand(**payload)
            return
        if self.spec is None or self.spec != config.device_spec:
            raise ValueError("底盘配置或反馈不可用")
        if message_type == "home_pose":
            DeviceCommand(**payload)
            self.pending_sticks = None
            self.home_deadline = current_time + INPUT_TIMEOUT_SECONDS
            self.error = ""
            return
        if message_type == "light_control":
            light = LightControl(**payload)
            self.error = ""
            if light.brightness:
                self.pending_lights.update(led_brightness=0, ir_brightness=0)
            self.pending_lights[light.channel + "_brightness"] = light.brightness
            return
        if message_type != "gamepad":
            raise ValueError(f"设备不支持请求 {message_type}")
        axes = DualStickInput(**payload)
        if self.neutral_required and (axes.chassis_x or axes.chassis_y or axes.drive_mode_toggle):
            if not self.error:
                self.error = "请先将左摇杆回中"
            return
        if axes.chassis_x or axes.chassis_y or axes.drive_mode_toggle:
            self.error = ""
        drive_mode, self.neutral_required = apply_drive_mode(
            self.control_state["drive_mode"], self.neutral_required, axes
        )
        previous_action = self.control_state["motion_action"]
        self.control_state, wheel_rpm = calculate_motion(
            config.chassis_type, config.drive_settings, drive_mode, axes.chassis_x, axes.chassis_y,
            previous_action, self.spec["motor_max_rpm"],
        )
        if self.neutral_required:
            self.error = "切换模式后请将左摇杆回中"
        self.pending_rpm = motor_targets(config.chassis_type, wheel_rpm, self.spec["motor_max_rpm"])
        if axes.gimbal_pan or axes.gimbal_tilt:
            self.home_deadline = 0
        self.pending_sticks = axes
        # 重连或拒绝后先看到关闭帧，避免按住恢复旧输出。
        for field in OUTPUT_FIELDS:
            if not getattr(axes, field):
                self.blocked_outputs.discard(field)
                self.requested_outputs.discard(field)
            elif field not in self.blocked_outputs:
                self.requested_outputs.add(field)
        self.launcher_input_pending = axes.launcher_enable
        self.input_deadline = current_time + INPUT_TIMEOUT_SECONDS
        if axes.drive_mode_toggle or previous_action != self.control_state["motion_action"]:
            logger.info("gamepad %s → %s 四槽目标 %s", payload, drive_mode, self.pending_rpm)

    # 每次 IPC 查询后复核配置和真实反馈年龄。只消费一次最新输入，照明不延长运动期限。
    def next_commands(self, started, spec, feedback, current_time):
        self.expire(current_time)
        # 舵机逐轴检查反馈，缺测不影响底盘与补光。
        age_ms = feedback["age_ms"]
        usable = (
            spec is not None and age_ms is not None and bool(feedback["motor_rpm"])
            and feedback["battery_voltage"] is not None
            and feedback["led"] is not None and feedback["ir"] is not None
        )
        if not usable or spec != self.spec:
            if self.pending_lights or self.input_deadline or self.home_deadline:
                self.error = "配置变化或反馈不可用，已取消待发请求，请回中"
            self.reset()
        if usable:
            self.spec = spec
            self.ready_until = started + INPUT_TIMEOUT_SECONDS - age_ms / 1000
            self.expire(current_time)
        lights = self.pending_lights
        self.pending_lights = {}
        # 本机高电平使滤光片进入光路，低电平移出。等待反馈期间合并同向请求，反向切换立即覆盖。
        actual_ircut = feedback["ircut_state"]
        if actual_ircut is not None:
            # 旧快照失效后仍有明确的电平偏差，允许下一次调光纠正。
            if actual_ircut == self.unconfirmed_ircut or current_time >= self.ircut_confirmation_until:
                self.unconfirmed_ircut = None
        if lights:
            ircut_target = feedback["ir"] == 0
            if self.unconfirmed_ircut is not None:
                # 单独将 LED 调到零不应反转尚未回报的 IR 请求。
                ircut_target = self.unconfirmed_ircut
            if "ir_brightness" in lights:
                ircut_target = lights["ir_brightness"] == 0
            previous_ircut = self.unconfirmed_ircut
            if previous_ircut is None:
                previous_ircut = actual_ircut
            if previous_ircut != ircut_target:
                lights["ircut_state"] = ircut_target
                self.unconfirmed_ircut = ircut_target
                self.ircut_confirmation_until = self.ready_until
        rpm = self.pending_rpm
        self.pending_rpm = None
        # 无新输入时不续发。输入已撤销或主动回中时，按需清零一次。
        if rpm is None and self.input_deadline:
            return None, None, lights
        if rpm and any(rpm):
            target_deadline = min(self.input_deadline, self.ready_until)
            remaining_ms = int((target_deadline - current_time) * 1000)
            if remaining_ms > 0:
                return rpm, remaining_ms, lights
        if self.motor_stop_required:
            return [0] * len(MOTOR_SLOTS), None, lights
        return None, None, lights


# ==================== 持久连接 ====================
# 线程通过 latest 交接最新快照，待处理请求使用短锁，均不积压历史帧。
class HubDevice:
    # 初始状态离线，收到有效快照后同步配置。
    def __init__(self, device_config, interval_seconds):
        self.device_config = device_config
        self.interval_seconds = interval_seconds
        self.device_state = empty_feedback("offline")
        self.latest = None
        self.command_lock = Lock()
        self.last_motor_target = None  # 仅用于合并连续相同的调试日志。
        self.control = DeviceControl()
        self.control_state = self.control.control_state
        self.stop_requested = Event()
        self.worker = Thread(target=self.poll_snapshots, daemon=True)

    # 设备连接断开、请求非法或偏好改变时复位，下一次有效采样前不接受写入。
    def release_control(self):
        with self.command_lock:
            self.control.reset()

    # 所有 IPC 都在工作线程执行。事件循环只验证并替换待处理输入。
    def handle_message(self, message_type, payload, current_time):
        with self.command_lock:
            self.control.handle_message(message_type, payload, current_time, self.device_config)

    # 明确的业务拒绝保留 IPC 连接。通信异常交由会话退出处理。
    def write_target(self, client, targets, duration_ms=None):
        rpm = targets.get("motor_target_rpm")
        moving = rpm is not None and any(rpm)
        # 非零写入即使超时也可能已被受理，清零成功前始终保留停车责任。
        if moving:
            self.control.motor_stop_required = True
        try:
            if duration_ms is None:
                result = client.set_target(targets)
            else:
                result = client.set_target(targets, duration_ms=duration_ms)
        except Exception as error:
            code = getattr(error, "code", type(error).__name__)
            detail = f"set_target {targets} {code}: {error}"
            if code in REQUEST_ERRORS or str(error).split(":", 1)[0] in REQUEST_ERRORS:
                raise ValueError(detail) from error
            raise RuntimeError(detail) from error
        result_code = result
        if isinstance(result, dict):
            result_code = result.get("code")
            rejected = (
                result.get("ok") is False or result.get("success") is False
                or bool(result.get("error")) or result_code in REQUEST_ERRORS
            )
        else:
            rejected = result is False or result in REQUEST_ERRORS
        if result_code == "CONNECTION":
            raise ConnectionError(f"set_target {targets}: {result!r}")
        if rejected:
            raise ValueError(f"set_target {targets} 被拒绝: {result!r}")
        if rpm is None or rpm != self.last_motor_target:
            logger.info("set_target %s duration_ms=%s 返回 %r", targets, duration_ms, result)
        if rpm is not None:
            self.last_motor_target = rpm
            self.control.motor_stop_required = moving

    # 普通停车只清零四槽电机，不能将整机 stop 当作底盘停车。
    def stop_motors(self, client):
        if self.control.motor_stop_required:
            try:
                self.write_target(client, {"motor_target_rpm": [0] * len(MOTOR_SLOTS)})
            except ValueError as error:
                logger.warning("Hub 拒绝停车请求：%s", error)
                self.control.error = f"停车请求失败 {error} · {self.control.error}"[:400]

    # 输出各自提交。只有新的按住帧可在有效期过半后续期，最终许可与时限由 Hub 校验。
    def submit_outputs(self, client, feedback):
        control = self.control
        for field in OUTPUT_FIELDS:
            duration_ms = None
            with self.command_lock:
                now = monotonic()
                control.expire(now)
                enabled = field in control.requested_outputs
                if enabled and feedback.get(field) is None:
                    control.error = f"{field} 输出反馈缺失，请释放后重试"
                    control.blocked_outputs.add(field)
                    control.requested_outputs.discard(field)
                    enabled = False
                if field == "launcher_enable" and enabled:
                    if not control.launcher_input_pending:
                        continue
                    control.launcher_input_pending = False
                    if now < control.launcher_refresh_at:
                        continue
                    remaining = min(control.input_deadline, control.ready_until) - now
                    duration_ms = int(remaining * 1000)
                    if duration_ms <= 0:
                        continue
                    control.launcher_refresh_at = now + remaining / 2
                elif enabled == (field in control.outputs_to_close):
                    continue
                if enabled:
                    control.outputs_to_close.add(field)
            try:
                self.write_target(client, {field: enabled}, duration_ms)
                if not enabled:
                    control.outputs_to_close.discard(field)
                    if field == "launcher_enable":
                        control.launcher_refresh_at = 0
            except ValueError as error:
                logger.warning("Hub 拒绝输出请求：%s", error)
                with self.command_lock:
                    control.error = str(error)
                    control.requested_outputs.discard(field)
                    control.blocked_outputs.add(field)

    # 各类目标分开调用。电机期限只用于电机，舵机使用最新反馈并且每帧输入只消费一次。
    def submit_commands(self, client, started, spec, feedback):
        with self.command_lock:
            rpm, duration_ms, lights = self.control.next_commands(started, spec, feedback, monotonic())
        if rpm is not None:
            self.write_target(client, {"motor_target_rpm": rpm}, duration_ms)
        if lights:
            self.write_target(client, lights)
        self.submit_outputs(client, feedback)
        with self.command_lock:
            now = monotonic()
            axes = self.control.pending_sticks
            self.control.pending_sticks = None
            home_deadline = self.control.home_deadline
            self.control.home_deadline = 0
            if home_deadline:
                if now >= min(home_deadline, self.control.ready_until):
                    self.control.error = "回中请求或反馈已过期"
                    return
                for axis in ("pan", "tilt"):
                    limits = spec[axis]
                    if feedback[f"gimbal_{axis}_deg"] is None:
                        self.control.error = "云台反馈缺失，无法回中"
                        return
                    if not limits["min"] <= HOME_ANGLE_DEG <= limits["max"]:
                        self.control.error = "回中角超出云台逻辑限位"
                        return
                targets = dict(pan_target_angle=HOME_ANGLE_DEG, pitch_target_angle=HOME_ANGLE_DEG)
            else:
                if axes is None or now >= min(self.control.input_deadline, self.control.ready_until):
                    return
                targets = servo_targets(axes, spec, feedback, self.interval_seconds)
        if targets:
            try:
                self.write_target(client, targets)
            except ValueError as error:
                # 舵机业务拒绝单独报告，不改变电机请求和停车状态。
                logger.warning("Hub 拒绝舵机请求：%s", error)
                with self.command_lock:
                    self.control.error = str(error)

    # 每轮先读快照再提交，查询期间关闭服务则丢弃本轮。退出前仅清理本连接的运动目标。
    def run_session(self, client):
        try:
            while not self.stop_requested.is_set():
                started = monotonic()
                spec, feedback = parse_snapshot(client.get_snapshot())
                if self.stop_requested.is_set():
                    break
                try:
                    self.submit_commands(client, started, spec, feedback)
                except ValueError as error:
                    # 拒绝后丢弃旧输入，保留本帧真实反馈并继续读取快照。
                    logger.warning("Hub 拒绝请求：%s", error)
                    with self.command_lock:
                        self.control.clear_drive_input()
                        self.control.pending_lights.clear()
                        self.control.unconfirmed_ircut = None
                        self.control.error = f"{error} · 请将左摇杆回中"[:400]
                    self.stop_motors(client)
                self.latest = (started, spec, feedback)
                self.stop_requested.wait(max(0, self.interval_seconds - (monotonic() - started)))
        finally:
            self.release_control()
            try:
                self.stop_motors(client)
            finally:
                self.submit_outputs(client, {})

    # 持久连接独占在工作线程。异常、关闭和重连前不保留旧请求，不解除 Hub 保护。
    def poll_snapshots(self):
        try:
            from gf_client import GeekForgeClient
        except ImportError:
            self.latest = (monotonic(), None, empty_feedback("query_error"))
            logging.exception("无法加载 gf_client，设备保持离线")
            return
        while not self.stop_requested.is_set():
            try:
                with GeekForgeClient() as client:
                    self.run_session(client)
            except Exception as error:
                self.latest = (monotonic(), None, empty_feedback("query_error"))
                code = getattr(error, "code", type(error).__name__)
                self.control.error = f"Hub 请求失败，请将左摇杆回中 · {code} {error}"[:400]
                logger.exception("Hub 请求失败，等待重连")
                self.stop_requested.wait(RECONNECT_SECONDS)

    # 超时撤销配置并标记超时，不并发创建新连接。仅在配置内容改变时重新选择 INI 节。
    def refresh(self, current_time):
        latest = self.latest
        if latest is None:
            spec = None
            self.device_state = empty_feedback("offline")
        elif current_time - latest[0] > SNAPSHOT_TIMEOUT_SECONDS and latest[1] is not None:
            spec = None
            self.device_state = empty_feedback("timeout")
        else:
            _, spec, self.device_state = latest
        if self.device_config.device_spec != spec:
            self.device_config.sync_device(spec)
        with self.command_lock:
            self.control.expire(current_time)
            ready = spec is not None and self.control.spec == spec
            self.control_state = self.control.control_state
            self.device_state = dict(
                self.device_state, test_ready=ready,
                test_error=self.control.error,
            )
