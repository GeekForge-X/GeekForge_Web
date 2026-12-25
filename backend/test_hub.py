"""基于用户提供的 Hub 2.0.0 脱敏样本验证只读映射和独立底盘测试边界，不依赖板端安装包。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from config import DeviceConfig, DriveSettings
from hub import HubDevice, motor_targets, parse_snapshot


# wheel 来自实机样本，非零转速、不同目标角以及 track 为区分字段而构造的测试输入。
def wheel_snapshot():
    return {
        "status": {
            "state": "ONLINE", "config_synced": True, "report_hz": 50.3,
            "report_age_ms": 10, "event": None, "version": "2.0.0",
        },
        "config": {"valid": True, "data": {
            "host": {"chassis_name": "wheel", "motor_count": 4, "motor_max_rpm": 625,
                     "motor_names": ["lf", "lb", "rf", "rb"]},
            "ram": {"motor_gear_ratio": 9.600000381469727, "motor_pulses": 11,
                    "motor_pid": [0.004000000189989805, 0.0031999999191612005, 0.0]},
            "nvs": {
                "battery_warning_voltage": 10.5,
                "pan_max_angle": 180, "pan_min_angle": 0, "pan_start_angle": 90, "pan_speed": 33.3,
                "pitch_max_angle": 115, "pitch_min_angle": 75, "pitch_start_angle": 90, "pitch_speed": 11.7,
            },
        }},
        "actual": {"valid": True, "stale": False, "age_ms": 10, "data": {
            "motor_actual_rpm": [10, -20, 30, -40], "motor_target_rpm": [0] * 4,
            "pan_actual_angle": 90, "pitch_actual_angle": 90, "battery_voltage": 11.595,
            "led_brightness": 0, "ir_brightness": 0, "ircut_state": False,
        }},
        "target": {"data": {"pan_target_angle": 60}},
    }


# 不写项目 INI，验证快照变化、失效和持久连接。
class HubTests(unittest.TestCase):
    # 相同 wheel 配置支持两种显示模型，反馈按视觉轮位重排。
    def test_wheel(self):
        for model in ("rubber", "mecanum"):
            with patch("hub.WHEEL_MODEL", model):
                spec, feedback = parse_snapshot(wheel_snapshot())
            self.assertEqual(spec["chassis"], model)
            self.assertEqual(spec["gear_ratio"], 25 / 80)
            self.assertEqual(spec["motor_max_rpm"], 625)
            self.assertEqual(spec["motor_pulses"], 11)
            self.assertEqual(spec["tilt"]["max"], 115)
            self.assertEqual(feedback["feedback_state"], "ready")
            self.assertEqual(feedback["motor_rpm"], [10, 30, -20, -40])
            self.assertEqual(feedback["battery_voltage"], 11.595)
            self.assertEqual(feedback["gimbal_pan_deg"], 90)
            self.assertEqual(feedback["status"]["report_hz"], 50.3)

    # 动态切换到履带，四槽只取 lb/rb。超时撤销配置，不能写偏好。
    def test_switch_and_timeout(self):
        with tempfile.TemporaryDirectory() as folder:
            config = DeviceConfig(None, Path(folder) / "drive.ini")
            device = HubDevice(config, .05)
            snapshot = wheel_snapshot()
            device.latest = (1, *parse_snapshot(snapshot))
            device.refresh(1)
            settings = DriveSettings(max_speed_ratio=0, turn_ratio=1, spin_rpm=625)
            config.save_drive_settings(settings)
            snapshot["config"]["data"]["host"].update(
                chassis_name="track", motor_count=2, motor_names=["lb", "rb"], motor_max_rpm=282,
            )
            device.latest = (2, *parse_snapshot(snapshot))
            device.refresh(2)
            self.assertEqual(device.device_state["motor_rpm"], [-20, -40])
            self.assertEqual(config.chassis_type, "track")
            with self.assertRaises(ValueError):
                config.save_drive_settings(settings)
            device.refresh(4)
            self.assertEqual(device.device_state["feedback_state"], "timeout")
            self.assertIsNone(config.config_snapshot()["device"])
            with self.assertRaises(ValueError):
                config.save_drive_settings(settings)

    # 离线、未同步、不完整配置、无效与过期反馈均不得沿用之前的值。
    def test_invalid_snapshots(self):
        for snapshot in ({}, {"status": {"state": "OFFLINE"}}, {"status": {"state": "SYNCING"}}):
            spec, feedback = parse_snapshot(snapshot)
            self.assertIsNone(spec)
            self.assertIsNone(feedback["battery_voltage"])
        snapshot = wheel_snapshot()
        snapshot["actual"]["stale"] = True
        spec, feedback = parse_snapshot(snapshot)
        self.assertIsNotNone(spec)
        self.assertEqual(feedback["feedback_state"], "stale")
        self.assertEqual(feedback["motor_rpm"], [])
        snapshot["actual"] = {"valid": False}
        self.assertEqual(parse_snapshot(snapshot)[1]["feedback_state"], "invalid")
        snapshot["config"]["data"]["nvs"]["pan_max_angle"] = 270
        self.assertIsNone(parse_snapshot(snapshot)[0])
        snapshot = wheel_snapshot()
        snapshot["status"]["config_synced"] = False
        self.assertIsNone(parse_snapshot(snapshot)[0])
        snapshot = wheel_snapshot()
        snapshot["config"]["valid"] = False
        self.assertIsNone(parse_snapshot(snapshot)[0])

    # 两次读取应共用同一上下文，退出后关闭。替身只暴露需要验证的快照接口。
    def test_persistent_idle_client(self):
        with tempfile.TemporaryDirectory() as folder:
            config = DeviceConfig(None, Path(folder) / "drive.ini")
            device = HubDevice(config, .001)
            module = MagicMock()
            client = module.GeekForgeClient.return_value.__enter__.return_value

            # 收到第二帧即退出，避免依赖定时等待。
            def next_snapshot():
                if client.get_snapshot.call_count == 2:
                    device.stop_requested.set()
                return wheel_snapshot()

            client.get_snapshot.side_effect = next_snapshot
            with patch.dict(sys.modules, gf_client=module):
                device.poll_snapshots()
            module.GeekForgeClient.assert_called_once_with()
            module.GeekForgeClient.return_value.__exit__.assert_called_once()
            self.assertEqual([call[0] for call in client.method_calls], ["get_snapshot", "get_snapshot"])

# ==================== 隔离底盘测试替身 ====================
# 所有请求只进入 MagicMock，无真实 IPC。用单调时间替身推进输入与反馈的独立期限。
class ChassisTestCases(unittest.TestCase):
    # 使用静止的 wheel 快照初始化，模拟第一次同步。
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = DeviceConfig(None, Path(folder.name) / "drive.ini")
        self.device = HubDevice(config, .05)
        self.snapshot = wheel_snapshot()
        self.snapshot["actual"]["data"]["motor_actual_rpm"] = [0] * 4
        self.client = MagicMock()
        self.frame(1)

    # 模拟一次工作线程读取、受限写入和事件循环刷新。
    def frame(self, now):
        spec, feedback = parse_snapshot(self.snapshot)
        with patch("hub.monotonic", return_value=now):
            self.device.submit_commands(self.client, now, spec, feedback)
        self.device.latest = (now, spec, feedback)
        self.device.refresh(now)

    # 回中和前进分开发送，不允许以运动帧代替回中。
    def begin_motion(self, start=1):
        self.device.handle_message("gamepad", dict(chassis_x=0, chassis_y=0), start + .02)
        self.device.handle_message("gamepad", dict(chassis_x=0, chassis_y=1), start + .03)
        self.frame(start + .05)

    # 固定四槽，小数朝零取整。履带只使用 lb 和 rb，错误长度及超限均拒绝。
    def test_slots(self):
        self.assertEqual(motor_targets("rubber", [1, -2, 3, -4], 5), [1, 3, -2, -4])
        self.assertEqual(motor_targets("mecanum", [3, -3, -3, 3], 5), [3, -3, -3, 3])
        self.assertEqual(motor_targets("track", [-1.9, 2.9], 5), [0, -1, 0, 2])
        for speeds in ([1], [42, 0], [0, float("nan")]):
            with self.assertRaises(ValueError):
                motor_targets("track", speeds, 5)

    # 首次必须回中、禁止额外请求；零输入不产生非零输出。
    def test_initial_neutral(self):
        self.device.handle_message("gamepad", dict(chassis_x=0, chassis_y=1), 1.02)
        self.frame(1.05)
        self.client.set_target.assert_not_called()
        self.assertIn("回中", self.device.device_state["test_error"])
        with self.assertRaises(ValueError):
            self.device.handle_message("home_pose", {"pan_target_angle": 90}, 1.06)
        with self.assertRaises(ValueError):
            self.device.handle_message("light_control", dict(channel="led", brightness=101), 1.07)

    # Mock 启动角、安装偏移和输出角各不相同，回中只消费一次。
    def test_home_pose(self):
        self.snapshot["config"]["data"]["nvs"].update(pitch_start_angle=80, pitch_angle_offset=5)
        self.snapshot["actual"]["data"].update(pitch_actual_angle=82)
        self.frame(1.01)
        neutral = dict(chassis_x=0, chassis_y=0)
        self.device.handle_message("gamepad", dict(neutral, gimbal_pan=1), 1.02)
        deadline = self.device.control.input_deadline
        self.device.handle_message("home_pose", {}, 1.03)
        self.assertEqual(self.device.control.input_deadline, deadline)
        self.device.handle_message("gamepad", neutral, 1.04)
        self.frame(1.05)
        self.frame(1.1)
        self.client.set_target.assert_called_once_with(dict(pan_target_angle=90.0, pitch_target_angle=90.0))
        self.assertEqual(self.device.device_state["gimbal_tilt_deg"], 82)
        self.device.handle_message("home_pose", {}, 1.11)
        self.device.handle_message("gamepad", dict(neutral, gimbal_pan=1), 1.12)
        self.frame(1.15)
        self.assertEqual(self.client.set_target.call_args.args[0], {"pan_target_angle": 90 - 33.3 * .05})

    # 任一轴缺测或回中角越界都不提交另一轴。
    def test_home_limits(self):
        self.snapshot["config"]["data"]["nvs"].update(pan_min_angle=95, pan_start_angle=100)
        self.frame(1.02)
        self.device.handle_message("home_pose", {}, 1.03)
        self.frame(1.05)
        self.assertIn("限位", self.device.device_state["test_error"])
        self.snapshot["config"]["data"]["nvs"].update(pan_min_angle=0)
        self.snapshot["actual"]["data"].pop("pitch_actual_angle")
        self.frame(1.1)
        self.device.handle_message("home_pose", {}, 1.11)
        self.frame(1.15)
        self.assertIn("缺失", self.device.device_state["test_error"])
        self.client.set_target.assert_not_called()

    # Mock 输出按键与实际反馈分离，关闭、超时和重连不得重放。
    def test_output_lifecycle(self):
        readings = self.snapshot["actual"]["data"]
        readings.update(laser_enable=False, launcher_enable=False)
        neutral = dict(chassis_x=0, chassis_y=0)
        active = dict(neutral, laser_enable=True, launcher_enable=True)
        self.device.handle_message("gamepad", neutral, 1.01)
        self.device.handle_message("gamepad", active, 1.02)
        self.frame(1.05)
        launcher, laser = self.client.set_target.call_args_list
        self.assertEqual(launcher.args, ({"launcher_enable": True},))
        self.assertTrue(0 < launcher.kwargs["duration_ms"] <= 220)
        self.assertEqual(laser.args, ({"laser_enable": True},))
        self.assertFalse(self.device.device_state["laser_enable"])
        readings.update(laser_enable=True, launcher_enable=True)
        self.device.handle_message("gamepad", active, 1.08)
        self.frame(1.1)
        self.assertTrue(self.device.device_state["launcher_enable"])
        self.assertEqual(self.client.set_target.call_count, 2)
        self.device.handle_message("gamepad", dict(active, launcher_enable=False), 1.11)
        self.frame(1.15)
        self.client.set_target.assert_called_with({"launcher_enable": False})
        self.device.handle_message("gamepad", active, 1.16)
        self.frame(1.2)
        self.frame(1.35)
        self.frame(1.42)
        self.client.set_target.assert_called_with({"laser_enable": False})
        self.assertEqual(self.client.set_target.call_args_list[-2].args, ({"launcher_enable": False},))
        self.client.reset_mock()
        self.device.release_control()
        self.frame(1.45)
        self.device.handle_message("gamepad", active, 1.46)
        self.frame(1.5)
        self.client.set_target.assert_not_called()
        self.snapshot["actual"]["stale"] = True
        self.frame(1.55)
        self.assertIsNone(self.device.device_state["laser_enable"])
        self.assertIsNone(self.device.device_state["launcher_enable"])
        with self.assertRaises(ValueError):
            self.device.handle_message("home_pose", {}, 1.56)

    # 持续按住只用新帧续期，释放撤销两路，期间不提交电机。
    def test_output_release(self):
        self.snapshot["actual"]["data"].update(laser_enable=False, launcher_enable=False)
        neutral = dict(chassis_x=0, chassis_y=0)
        active = dict(neutral, laser_enable=True, launcher_enable=True)
        self.device.handle_message("gamepad", neutral, 1.01)
        self.device.handle_message("gamepad", active, 1.02)
        self.frame(1.05)
        self.frame(1.17)
        self.assertEqual(self.client.set_target.call_count, 2)
        self.device.handle_message("gamepad", active, 1.18)
        self.frame(1.2)
        renewal = self.client.set_target.call_args
        self.assertEqual(renewal.args, ({"launcher_enable": True},))
        self.assertTrue(0 < renewal.kwargs["duration_ms"] <= 230)
        self.device.handle_message("release", {}, 1.21)
        self.frame(1.25)
        self.assertEqual(self.client.set_target.call_count, 5)
        self.assertEqual(self.client.set_target.call_args_list[-2].args, ({"launcher_enable": False},))
        self.client.set_target.assert_called_with({"laser_enable": False})

    # 严格布尔校验，业务拒绝不重放开启。
    def test_output_rejection(self):
        neutral = dict(chassis_x=0, chassis_y=0)
        self.device.handle_message("gamepad", neutral, 1.01)
        for field in ("laser_enable", "launcher_enable"):
            with self.assertRaises(ValueError):
                self.device.handle_message("gamepad", {**neutral, field: 1}, 1.02)
        self.snapshot["actual"]["data"]["launcher_enable"] = False
        self.client.set_target.return_value = {"ok": False, "code": "SAFETY_LOCKED"}
        active = dict(neutral, launcher_enable=True)
        self.device.handle_message("gamepad", active, 1.03)
        self.frame(1.05)
        self.assertIn("SAFETY_LOCKED", self.device.device_state["test_error"])
        self.client.set_target.return_value = True
        self.device.handle_message("gamepad", active, 1.08)
        self.frame(1.1)
        self.client.set_target.assert_called_with({"launcher_enable": False})

    # 目标不能变成实际反馈；照明不续期运动，输入超时即停车，后续空帧不续发。
    def test_independent_deadlines(self):
        self.snapshot["actual"]["data"]["ircut_state"] = True
        self.begin_motion()
        motion = self.client.set_target.call_args
        self.assertEqual(motion.args[0], {"motor_target_rpm": [312] * 4})
        self.assertTrue(0 < motion.kwargs["duration_ms"] <= 250)
        self.assertEqual(self.device.device_state["motor_rpm"], [0] * 4)
        self.device.handle_message("light_control", dict(channel="ir", brightness=100), 1.09)
        self.frame(1.1)
        self.client.set_target.assert_called_with(dict(led_brightness=0, ir_brightness=100, ircut_state=False))
        self.assertEqual(self.device.device_state["ir"], 0)
        self.snapshot["actual"]["data"]["ir_brightness"] = 100
        self.frame(1.2)
        self.assertEqual(self.device.device_state["ir"], 100)
        self.frame(1.29)
        self.client.set_target.assert_called_with({"motor_target_rpm": [0] * 4})
        self.assertTrue(self.device.control.neutral_required)
        self.frame(1.32)
        self.assertEqual(self.client.set_target.call_count, 3)
        self.client.stop.assert_not_called()

    # 模拟滤光片反馈延迟、亮度互斥、全关和外部电平变化。
    def test_ircut_link(self):
        readings = self.snapshot["actual"]["data"]

        # 每次调光只提交一次，返回本次 Host 目标。
        def adjust(channel, brightness, now):
            self.client.reset_mock()
            self.device.handle_message("light_control", dict(channel=channel, brightness=brightness), now)
            self.frame(now + .01)
            self.client.set_target.assert_called_once()
            return self.client.set_target.call_args.args[0]

        readings["ircut_state"] = True
        self.assertEqual(adjust("led", 50, 1.01), dict(led_brightness=50, ir_brightness=0))
        night = dict(led_brightness=0, ir_brightness=50, ircut_state=False)
        self.assertEqual(adjust("ir", 50, 1.05), night)
        self.assertEqual(adjust("led", 0, 1.07), dict(led_brightness=0))
        self.assertEqual(adjust("ir", 80, 1.1), dict(led_brightness=0, ir_brightness=80))
        readings.update(ir_brightness=80, ircut_state=False)
        self.assertEqual(adjust("led", 0, 1.15), dict(led_brightness=0))
        self.assertEqual(adjust("ir", 0, 1.2), dict(ir_brightness=0, ircut_state=True))
        readings.update(ir_brightness=0, ircut_state=True)
        self.assertEqual(adjust("ir", 50, 1.25), night)
        self.assertEqual(adjust("led", 50, 1.3), dict(led_brightness=50, ir_brightness=0, ircut_state=True))
        self.frame(1.35)
        readings.update(ircut_state=False)
        self.assertEqual(adjust("led", 0, 1.4), dict(led_brightness=0, ircut_state=True))
        self.frame(1.55)
        self.assertEqual(adjust("led", 20, 1.7), dict(led_brightness=20, ir_brightness=0, ircut_state=True))

    # 重连丢弃未确认的低电平目标，按新的实际高电平重新判断。
    def test_ircut_reconnect(self):
        self.snapshot["actual"]["data"]["ircut_state"] = True
        infrared = dict(channel="ir", brightness=50)
        self.device.handle_message("light_control", infrared, 1.01)
        self.frame(1.05)
        self.device.release_control()
        self.client.reset_mock()
        self.frame(1.1)
        self.client.set_target.assert_not_called()
        self.device.handle_message("light_control", infrared, 1.11)
        self.frame(1.15)
        self.client.set_target.assert_called_once_with(dict(led_brightness=0, ir_brightness=50, ircut_state=False))

    # 释放输入会清空未提交的运动，重发非零摇杆不能恢复。LED/IR 零值无运动时限。
    def test_manual_release_and_lights(self):
        self.begin_motion()
        self.device.handle_message("gamepad", dict(chassis_x=1, chassis_y=0), 1.06)
        self.device.handle_message("release", {}, 1.07)
        self.frame(1.1)
        self.client.set_target.assert_called_with({"motor_target_rpm": [0] * 4})
        self.device.handle_message("gamepad", dict(chassis_x=1, chassis_y=0), 1.11)
        self.assertIsNone(self.device.control.pending_rpm)
        self.device.handle_message("light_control", dict(channel="led", brightness=15), 1.12)
        self.frame(1.15)
        self.client.set_target.assert_called_with(dict(led_brightness=15, ir_brightness=0, ircut_state=True))
        self.device.handle_message("light_control", dict(channel="led", brightness=0), 1.16)
        self.frame(1.2)
        self.client.set_target.assert_called_with({"led_brightness": 0})

    # 失效和重同步必须丢弃旧动作、待发补光并要求回中。
    def test_feedback_loss(self):
        start = 1
        for section, field, bad in (
            ("status", "state", "OFFLINE"), ("status", "config_synced", False),
            ("config", "valid", False), ("actual", "valid", False),
            ("actual", "stale", True), ("actual", "age_ms", 300), ("actual", "age_ms", None),
        ):
            with self.subTest(field=field):
                self.begin_motion(start)
                self.device.handle_message("light_control", dict(channel="led", brightness=35), start + .06)
                original = self.snapshot[section][field]
                self.snapshot[section][field] = bad
                self.frame(start + .1)
                self.client.set_target.assert_called_with({"motor_target_rpm": [0] * 4})
                self.assertFalse(self.device.device_state["test_ready"])
                self.snapshot[section][field] = original
                self.client.reset_mock()
                start += .15
                self.frame(start)
                self.client.set_target.assert_not_called()
                self.assertTrue(self.device.control.neutral_required)

    # 断连及配置变更均清零，不能自动恢复旧动作。
    def test_disconnect_and_limit_change(self):
        self.begin_motion()
        self.device.release_control()
        self.frame(1.1)
        self.client.set_target.assert_called_with({"motor_target_rpm": [0] * 4})
        self.begin_motion(1.1)
        self.snapshot["config"]["data"]["host"]["motor_max_rpm"] = 123
        self.frame(1.2)
        self.assertTrue(self.device.control.neutral_required)
        self.client.set_target.assert_called_with({"motor_target_rpm": [0] * 4})

    # Hub 异常或明确拒绝后只尝试清零，不能自动恢复上次输入。
    def test_rejected_writes(self):
        start = 1
        for failure in (RuntimeError("SAFETY_LOCKED"), TimeoutError("TIMEOUT"), RuntimeError("PARTIAL"), False):
            with self.subTest(failure=failure):
                self.frame(start)
                self.device.handle_message("gamepad", dict(chassis_x=0, chassis_y=0), start + .02)
                self.device.handle_message("gamepad", dict(chassis_x=1, chassis_y=0), start + .03)
                # 业务拒绝后同一客户端仍会查询下一帧，用完快照后结束测试。
                self.device.stop_requested.clear()
                self.client.get_snapshot.side_effect = [self.snapshot, self.snapshot]
                self.client.set_target.side_effect = [failure, None]
                with patch("hub.monotonic", return_value=start + .04), self.assertRaises(StopIteration):
                    self.device.run_session(self.client)
                self.assertIn(str(failure), self.device.control.error)
                self.assertGreaterEqual(self.client.get_snapshot.call_count, 2)
                self.client.set_target.assert_called_with({"motor_target_rpm": [0] * 4})
                self.client.reset_mock()
                start += .1
                self.frame(start)
                self.client.set_target.assert_not_called()
                self.assertTrue(self.device.control.neutral_required)

    # 云台或滤光片缺测不能拦截普通补光。实际 RPM 缺测时仍撤销驾驶权限。
    def test_display_only_feedback(self):
        readings = self.snapshot["actual"]["data"]
        del readings["ircut_state"], readings["pitch_actual_angle"]
        self.frame(1.01)
        self.assertEqual(self.device.device_state["feedback_state"], "partial")
        self.assertTrue(self.device.device_state["test_ready"])
        self.device.handle_message("light_control", dict(channel="ir", brightness=21), 1.02)
        self.frame(1.05)
        self.client.set_target.assert_called_once_with(dict(ir_brightness=21, led_brightness=0, ircut_state=False))
        self.assertEqual(self.device.device_state["ir"], 0)
        del readings["motor_actual_rpm"]
        self.frame(1.1)
        self.assertFalse(self.device.device_state["test_ready"])

    # 以下形状只用于测试明确拒绝的处理，不代表已取得板端成功或失败样本。
    def test_light_rejection_detail(self):
        for result in ({"ok": False, "code": "NOT_SYNCED"}, "TIMEOUT", {"error": "PARTIAL"}):
            with self.subTest(result=result):
                self.client.set_target.return_value = result
                self.device.handle_message("light_control", dict(channel="led", brightness=5), 1.02)
                with self.assertRaises(ValueError) as failure:
                    self.frame(1.05)
                self.assertIn("led_brightness", str(failure.exception))
                self.assertIn(str(result), str(failure.exception))
