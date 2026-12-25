"""在本地用临时文件和命令输出验证只读采样，不访问板端设备。"""
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import system


# ==================== Linux 监控输入 ====================
class SystemTests(unittest.TestCase):
    # 验证动态编号、禁用、非法周期和越界占空时间。
    def test_pwm(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(system, "PWM_PLATFORM", Path(folder)):
            self.assertIsNone(system.read_fan_pwm())
            channel = Path(folder) / "pwmchip17" / "pwm0"
            channel.mkdir(parents=True)
            (channel / "enable").write_text("0")
            self.assertEqual(system.read_fan_pwm(), 0)
            (channel / "enable").write_text("1")
            self.assertIsNone(system.read_fan_pwm())
            for period, duty, expected in [
                ("40000", "0", 0), ("40000", "15000", 37.5), ("0", "0", None),
                ("40000", "-1", None), ("40000", "40001", None), ("bad", "0", None),
            ]:
                (channel / "period").write_text(period)
                (channel / "duty_cycle").write_text(duty)
                self.assertEqual(system.read_fan_pwm(), expected)

    # STA 与非固定名称的 AP 分别走 link 和 station dump，未连接及超时无读数。
    @patch("system.subprocess.run")
    def test_wifi(self, run_command):
        for interface, mode, arguments, output, expected in [
            ("wlan0", "managed", ["link"], "signal: -67 dBm\ntx bitrate: 99 MBit/s", -67),
            ("wlan0", "managed", ["link"], "Not connected.", None),
            ("hotspot3", "AP", ["station", "dump"], " signal: -54 [-54, -60] dBm", -54),
            ("hotspot3", "AP", ["station", "dump"], "", None),
        ]:
            listing = f"phy#0\n Interface {interface}\n  type {mode}\n"
            run_command.side_effect = [SimpleNamespace(stdout=listing), SimpleNamespace(stdout=output)]
            self.assertEqual(system.read_wifi_rssi(), expected)
            self.assertEqual(run_command.call_args.args[0], ["iw", "dev", interface, *arguments])
            self.assertEqual(run_command.call_args.kwargs["timeout"], system.IW_TIMEOUT_SECONDS)
        run_command.side_effect = subprocess.TimeoutExpired("iw", 1)
        self.assertIsNone(system.read_wifi_rssi())

    # 首次 CPU 不上报，缺少 SoC 时不使用 GPU 温度，部分失败不影响其他字段。
    @patch("system.read_wifi_rssi", return_value=None)
    @patch("system.read_fan_pwm", return_value=0)
    @patch("system.psutil")
    def test_linux_metrics(self, sensors, fan, wifi):
        sensors.Error = OSError
        sensors.cpu_percent.side_effect = [0, 15.3]
        sensors.virtual_memory.return_value.percent = 42.1
        sensors.sensors_temperatures.side_effect = [
            {"gpu_thermal": [SimpleNamespace(current=68)]},
            {"soc_thermal": [SimpleNamespace(current=52.5)]},
        ]
        initial = system.sample_linux_metrics(initialize_cpu=True)
        self.assertIsNone(initial["cpu"])
        self.assertIsNone(initial["temperature"])
        metrics = system.sample_linux_metrics()
        sensors.cpu_percent.assert_called_with(interval=None)
        self.assertEqual(metrics, dict(cpu=15.3, ram=42.1, temperature=52.5, pwm=0, rssi=None))
