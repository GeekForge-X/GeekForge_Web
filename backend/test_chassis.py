"""验证驾驶参数、输入校验和三种底盘的运动计算。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from chassis import calculate_motion
from config import CHASSIS_TYPES, DriveSettings, DeviceConfig, default_drive_settings
from device import ChassisInput, apply_drive_mode


# 每个测试使用隔离的临时 INI，避免影响工程中的用户参数。
class ChassisTests(unittest.TestCase):
    # 准备尚不存在的配置路径，并在单个测试完成后清理临时目录。
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "config" / "drive.ini"

    # 按给定底盘及转速上限从临时 INI 加载参数。
    def load_test_config(self, chassis_type="mecanum", motor_rpm_limit=240):
        return DeviceConfig(dict(chassis=chassis_type, motor_max_rpm=motor_rpm_limit), self.path)

    # 逐底盘写入再重新构造配置对象，验证独立读取及降限裁剪时原文件不变。
    def test_independent_sections_and_restart(self):
        for i, chassis_type in enumerate(CHASSIS_TYPES):
            device_config = self.load_test_config(chassis_type)
            self.assertEqual(device_config.drive_settings, default_drive_settings())
            settings = DriveSettings(max_speed_ratio=.3 + i / 10, turn_ratio=i / 2, spin_rpm=70 + i)
            device_config.save_drive_settings(settings)
        for i, chassis_type in enumerate(CHASSIS_TYPES):
            self.assertEqual(self.load_test_config(chassis_type).drive_settings,
                             DriveSettings(max_speed_ratio=.3 + i / 10, turn_ratio=i / 2, spin_rpm=70 + i))
        before = self.path.read_bytes()
        self.assertEqual(
            self.load_test_config(motor_rpm_limit=60).drive_settings,
            DriveSettings(max_speed_ratio=.4, turn_ratio=.5, spin_rpm=60),
        )
        self.assertEqual(self.path.read_bytes(), before)

    # 模拟原子替换失败，核对磁盘内容与内存中的生效参数均未改变。
    def test_failed_save(self):
        device_config = self.load_test_config()
        before = self.path.read_bytes()
        with patch("config.os.replace", side_effect=PermissionError), self.assertRaises(OSError):
            device_config.save_drive_settings(default_drive_settings(55))
        self.assertEqual(device_config.drive_settings, default_drive_settings())
        self.assertEqual(self.path.read_bytes(), before)

    # 覆盖越界、非有限值、错误类型和只读字段，并检查拒绝请求后没有写盘。
    def test_invalid(self):
        device_config = self.load_test_config()
        before = self.path.read_bytes()
        invalid_cases = (
            dict(max_speed_ratio=-.01), dict(max_speed_ratio=1.01), dict(spin_rpm=-1),
            dict(spin_rpm=241), dict(max_speed_ratio=True), dict(max_rpm=120), dict(turn_ratio=-0.1),
            dict(turn_ratio=1.1), dict(turn_ratio=float("nan")),
            dict(spin_rpm=float("inf")), dict(chassis="track"), dict(pan=10),
        )
        for fields in invalid_cases:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                device_config.save_drive_settings(DriveSettings(**(default_drive_settings().model_dump() | fields)))
        self.assertEqual(self.path.read_bytes(), before)

    # 旧 RPM 没有历史上限，不能按当前 625 RPM 猜测比例。
    def test_legacy_preferences(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("[rubber]\nmax_rpm=150\nturn_ratio=0.4\nspin_rpm=99\n")
        config = self.load_test_config("rubber", 625)
        self.assertEqual(config.drive_settings, DriveSettings(max_speed_ratio=.5, turn_ratio=.4, spin_rpm=99))
        config.save_drive_settings(config.drive_settings)
        self.assertNotIn("max_rpm", self.path.read_text())

    # 边界值和组合输入覆盖三个底盘，独立自转不受行驶速度比约束。
    def test_speed_boundaries(self):
        for chassis in CHASSIS_TYPES:
            config = self.load_test_config(chassis, 375)
            for ratio in (0, .25, 1):
                settings = DriveSettings(max_speed_ratio=ratio, turn_ratio=0, spin_rpm=375)
                config.save_drive_settings(settings)
                control, wheels = calculate_motion(chassis, settings, "drive", .8, .6, "stop", 375)
                self.assertEqual(max(map(abs, wheels)), 375 * ratio)
                if ratio == 0:
                    self.assertEqual(control["motion_action"], "stop")
                _, wheels = calculate_motion(chassis, settings, "spin", -1, 0, "stop", 375)
                self.assertEqual(wheels[:2], [-375, 375])
            settings = DriveSettings(max_speed_ratio=1, turn_ratio=1, spin_rpm=0)
            config.save_drive_settings(settings)
            control, wheels = calculate_motion(chassis, settings, "spin", 1, 0, "stop", 375)
            self.assertEqual(control["motion_action"], "stop")
            self.assertFalse(any(wheels))
            state, wheels = calculate_motion(chassis, settings, "spin", 0, .5, "spinLeft", 375)
            self.assertEqual(state["motion_action"], "forward")
            self.assertEqual(wheels, [187.5] * len(wheels))

    # 底盘输入只接受有限归一化摇杆值，不允许从消息中注入目标转速、设备上限或其他动作。
    def test_chassis_input_scope(self):
        neutral = dict(chassis_x=0, chassis_y=0)
        self.assertFalse(ChassisInput(**neutral).drive_mode_toggle)
        for extra in (
            dict(chassis_x=1.01), dict(chassis_y=float("nan")), dict(drive_mode_toggle=1),
            dict(motor_target_rpm=[1, 1, 1, 1]), dict(motor_max_rpm=1000), dict(gimbal_pan=1),
        ):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                ChassisInput(**(neutral | extra))

    # 非默认设备上限下核对速度比、内外轮定义与独立自转。小幅和组合输入不超过上限。
    def test_drive_preferences_across_chassis(self):
        for chassis in CHASSIS_TYPES:
            config = self.load_test_config(chassis, 625)
            settings = DriveSettings(max_speed_ratio=.4, turn_ratio=.25, spin_rpm=375)
            config.save_drive_settings(settings)
            for horizontal, vertical in ((1, 0), (-1, 0), (.5, .5), (-.6, -.8), (0, -1)):
                _, wheel_rpm = calculate_motion(
                    chassis, config.drive_settings, "drive", horizontal, vertical, "stop", 625
                )
                self.assertLessEqual(max(map(abs, wheel_rpm)), 250)
                if chassis != "mecanum" and vertical == 0:
                    self.assertEqual(min(wheel_rpm), 62.5)
                    self.assertEqual(max(wheel_rpm), 250)
            toggle_input = ChassisInput(chassis_x=0, chassis_y=0, drive_mode_toggle=True)
            drive_mode, neutral_required = apply_drive_mode("drive", False, toggle_input)
            self.assertFalse(neutral_required)
            _, wheel_rpm = calculate_motion(
                chassis, config.drive_settings, drive_mode, 1, 0, "stop", 625
            )
            self.assertEqual(wheel_rpm[:2], [375, -375])

    # 自转四区不受上一动作迟滞影响，纵向复用同力度直行，各轮无差速。
    def test_spin_sectors(self):
        settings = DriveSettings(max_speed_ratio=.4, turn_ratio=.25, spin_rpm=95)
        for chassis in CHASSIS_TYPES:
            for x, y, action in (
                (0, .5, "forward"), (0, -.5, "reverse"),
                (.3, .4, "forward"), (-.3, -.4, "reverse"),
                (.8, .8, "forward"), (-.8, .8, "forward"),
                (.8, -.8, "reverse"), (-.8, -.8, "reverse"),
                (.51, .5, "spinRight"), (-.51, -.5, "spinLeft"), (0, 0, "stop"),
            ):
                for previous in ("forward", "spinLeft"):
                    state, wheels = calculate_motion(chassis, settings, "spin", x, y, previous, 625)
                    self.assertEqual(state, dict(drive_mode="spin", motion_action=action, motion_angle_deg=None))
                    if action == "spinLeft":
                        expected = [-95, 95] * (len(wheels) // 2)
                    elif action == "spinRight":
                        expected = [95, -95] * (len(wheels) // 2)
                    else:
                        strength = min(1, (x ** 2 + y ** 2) ** .5)
                        if y < 0:
                            strength = -strength
                        _, expected = calculate_motion(chassis, settings, "drive", 0, strength, "stop", 625)
                    self.assertEqual(wheels, expected)

    # ==================== 底盘与设备反馈 ====================
    # 核对三种底盘在前后、差速、自转及麦轮平移时的轮速大小与符号。
    def test_motion(self):
        for chassis_type in CHASSIS_TYPES:
            # 用当前底盘和默认参数模拟单次输入，仅取返回值中的轮速数组。
            def calculate_rpm(chassis_x, chassis_y, drive_mode="drive"):
                return calculate_motion(
                    chassis_type, default_drive_settings(), drive_mode, chassis_x, chassis_y, "stop", 240
                )[1]

            motor_count = 4
            if chassis_type == "track":
                motor_count = 2
            self.assertEqual(calculate_rpm(0, .5), [60] * motor_count)
            self.assertEqual(calculate_rpm(0, -1), [-120] * motor_count)
            self.assertEqual(calculate_rpm(0, 1, "spin"), [120] * motor_count)
            self.assertEqual(calculate_rpm(-.4, 0, "spin"), [-80, 80] * (motor_count // 2))
            if chassis_type == "mecanum":
                self.assertEqual(calculate_rpm(1, 0), [120, -120, -120, 120])
                self.assertEqual(calculate_rpm(-1, 1), [0, 120, 120, 0])
                self.assertEqual(calculate_rpm(.3, -.4)[1], -60)
            else:
                self.assertEqual(calculate_rpm(-1, 0), [72, 120] * (motor_count // 2))
                self.assertEqual(calculate_rpm(1, 0), [120, 72] * (motor_count // 2))
