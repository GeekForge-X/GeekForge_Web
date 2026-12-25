"""校验设备通道输入并处理行驶模式切换。"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


# ==================== 输入保护与消息校验 ====================
# 单位为秒，每次收到有效输入都重新计算截止时间。
INPUT_TIMEOUT_SECONDS = 0.25


# 设备命令共用严格校验规则。直接实例化时仅接受空对象，用于释放请求。
class DeviceCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


# 普通底盘只接收两根轴和单次切换事件。各轴在 [-1, 1]，向右、向前为正。
# drive_mode_toggle 是浏览器检测到的模式切换事件，长按期间不会逐帧重复触发。
class ChassisInput(DeviceCommand):
    chassis_x: float = Field(ge=-1, le=1)
    chassis_y: float = Field(ge=-1, le=1)
    drive_mode_toggle: bool = False


# 云台输入向右、向上为正，旧底盘帧缺省为中位。
class DualStickInput(ChassisInput):
    laser_enable: bool = False
    launcher_enable: bool = False
    gimbal_pan: float = Field(default=0, ge=-1, le=1)
    gimbal_tilt: float = Field(default=0, ge=-1, le=1)


# 单路照明请求。亮度为 0 到 100 的整数百分比，0 表示关闭该路。
class LightControl(DeviceCommand):
    channel: Literal["ir", "led"]
    brightness: int = Field(ge=0, le=100)


# ==================== 应用层控制状态 ====================
# 模式切换后屏蔽底盘两轴直到回中，避免相同摇杆位置立即触发另一种运动。
def apply_drive_mode(drive_mode, neutral_required, gamepad_input):
    if gamepad_input.drive_mode_toggle:
        if drive_mode == "drive":
            drive_mode = "spin"
        else:
            drive_mode = "drive"
        neutral_required = True
    if neutral_required:
        neutral_required = bool(gamepad_input.chassis_x or gamepad_input.chassis_y)
        gamepad_input.chassis_x = 0
        gamepad_input.chassis_y = 0
    return drive_mode, neutral_required
