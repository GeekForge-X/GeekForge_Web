"""只读采集 Linux 系统指标。由 main 在同一后台线程中每秒调用，单项失败返回 None。"""
import math
import re
import subprocess
from pathlib import Path

import psutil


# ==================== 系统监控配置 ====================
PWM_PLATFORM = Path("/sys/devices/platform/fe700020.pwm/pwm")
IW_TIMEOUT_SECONDS = 0.35  # 每次采样最多调用两次 iw，给 1 秒周期留出余量。
EMPTY_METRICS = dict(cpu=None, ram=None, temperature=None, pwm=None, rssi=None)


# ==================== 风扇与无线信号 ====================
# 动态定位 PWM14_M0 的通道 0。只读纳秒计数，风扇控制由板端服务独立负责。
def read_fan_pwm():
    try:
        channel = next(PWM_PLATFORM.glob("pwmchip*/pwm0"))
        enabled = int((channel / "enable").read_text())
        if enabled == 0:
            return 0
        period_ns = int((channel / "period").read_text())
        duty_ns = int((channel / "duty_cycle").read_text())
        if enabled != 1 or period_ns <= 0 or not 0 <= duty_ns <= period_ns:
            return None
        return duty_ns / period_ns * 100
    except (StopIteration, OSError, ValueError):
        return None


# 仅执行 iw 的只读查询，命令失败或超时交由 read_wifi_rssi 处理。
def query_iw(*arguments):
    result = subprocess.run(
        ["iw", "dev", *arguments],
        capture_output=True, text=True, check=True, timeout=IW_TIMEOUT_SECONDS,
    )
    return result.stdout


# 优先使用 wlan0 的 managed 链路，否则按实际接口名读取 AP 的首个站点信号。
def read_wifi_rssi():
    try:
        interfaces = re.split(r"(?m)^\s*Interface\s+", query_iw())[1:]
        ap_interface = None
        for interface in interfaces:
            interface_name = interface.splitlines()[0].strip()
            if interface_name == "wlan0" and re.search(r"(?m)^\s*type managed\s*$", interface):
                link_details = query_iw(interface_name, "link")
                break
            if re.search(r"(?m)^\s*type AP\s*$", interface):
                ap_interface = interface_name
        else:
            if not ap_interface:
                return None
            link_details = query_iw(ap_interface, "station", "dump")
        # AP 可能在总信号后附加各天线数值。忽略 signal avg 和链路速率。
        signal = re.search(r"(?m)^\s*signal:\s*(-?\d+)(?:\s+\[.*?\])?\s+dBm", link_details)
        if signal:
            return int(signal.group(1))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None
    return None


# ==================== 处理器、内存与 SoC ====================
# psutil 不同平台支持的传感器不同。隔离单项读取异常，避免非有限数进入 JSON。
def read_metric(read_sensor):
    try:
        measurement = read_sensor()
        if math.isfinite(measurement):
            return measurement
    except (psutil.Error, OSError, AttributeError, LookupError, TypeError, ValueError, NotImplementedError):
        return None
    return None


# 首次调用仅建立 CPU 时间基准，其他指标可立即使用。后续使用相邻两次采样的 CPU 差值。
def sample_linux_metrics(initialize_cpu=False):
    cpu = read_metric(lambda: psutil.cpu_percent(interval=None))
    if initialize_cpu:
        cpu = None
    return dict(
        cpu=cpu,
        ram=read_metric(lambda: psutil.virtual_memory().percent),
        temperature=read_metric(lambda: psutil.sensors_temperatures()["soc_thermal"][0].current),
        pwm=read_fan_pwm(),
        rssi=read_wifi_rssi(),
    )
