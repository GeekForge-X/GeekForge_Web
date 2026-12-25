"""管理 Hub 设备配置与按底盘保存的驾驶参数。"""
import configparser
import logging
import os
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

# V23 显示参考角（°），不随上电初始角变化。安装零位和方向待实机校准。
DISPLAY_GEOMETRY = dict(gear_ratio=25 / 80, pan_reference_deg=90, tilt_reference_deg=90)

# 三个标识同时用作设备类型和 INI 节名，依次表示橡胶轮、麦克纳姆轮和履带。
CHASSIS_TYPES = ("rubber", "mecanum", "track")
# 相对模块定位文件，启动终端所在目录不影响配置路径。
DRIVE_INI_PATH = Path(__file__).parent / "config" / "drive.ini"


# ==================== 用户参数校验 ====================
# PATCH 和 INI 加载共用的不可变模型。拒绝多余字段、隐式字符串转换和非有限数值。
class DriveSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, frozen=True)
    # 两项比例无量纲，行驶和自转相互独立，允许单独设为零。
    max_speed_ratio: float = Field(ge=0, le=1)
    turn_ratio: float = Field(ge=0, le=1)
    spin_rpm: float = Field(ge=0)


# ==================== 底盘默认参数 ====================
# 每个底盘的视觉轮位数量。实际配置生效后再按底盘选择。
MOTOR_COUNTS = {"rubber": 4, "mecanum": 4, "track": 2}
DEFAULT_MAX_SPEED_RATIO = 0.50
DEFAULT_SPIN_RPM = 80
DEFAULT_TURN_RATIO = 0.60


# 生成三项默认操作值。motor_rpm_limit 以 RPM 计，设备降限时收窄默认自转转速。
def default_drive_settings(motor_rpm_limit=DEFAULT_SPIN_RPM):
    return DriveSettings(
        max_speed_ratio=DEFAULT_MAX_SPEED_RATIO,
        turn_ratio=DEFAULT_TURN_RATIO,
        spin_rpm=min(DEFAULT_SPIN_RPM, motor_rpm_limit),
    )


# ==================== 用户参数管理 ====================
# 保存三组 INI 数据和当前生效的 DriveSettings。运动循环只读内存，网页只可更新当前底盘。
class DeviceConfig:
    # Hub 启动时尚无有效配置，只加载 Web 自己的 INI。
    def __init__(self, device_spec, ini_path=DRIVE_INI_PATH):
        self.ini_path = ini_path
        self.device_spec = None
        # 接受带或不带 BOM 的 UTF-8。仅缺文件时创建三组常规默认值，读取或语法错误会中止启动。
        self.drive_ini = configparser.ConfigParser(interpolation=None)
        try:
            with ini_path.open(encoding="utf-8-sig") as fp:
                self.drive_ini.read_file(fp)
        except FileNotFoundError:
            for chassis_type in CHASSIS_TYPES:
                self.drive_ini[chassis_type] = default_drive_settings().model_dump()
            self._write_drive_ini(self.drive_ini)
        # 旧文件没有历史设备上限，无法从 RPM 可靠反推速比。仅迁移内存，保存时原子落盘。
        for chassis in CHASSIS_TYPES:
            if chassis not in self.drive_ini:
                continue
            section = self.drive_ini[chassis]
            if "max_rpm" in section:
                del section["max_rpm"]
                if "max_speed_ratio" not in section:
                    section["max_speed_ratio"] = str(DEFAULT_MAX_SPEED_RATIO)
                    logging.warning("%s 缺少历史电机上限，行驶速比采用默认值 %s", chassis, DEFAULT_MAX_SPEED_RATIO)
        self.sync_device(device_spec)

    # 配置变化时按底盘重新选择偏好。降限仅裁剪内存中的自转值，保留其他参数和原文件。
    def sync_device(self, device_spec):
        self.device_spec = device_spec
        if device_spec is None:
            self.chassis_type = None
            self.drive_settings = None
            self.drive_defaults = None
            return
        self.chassis_type = device_spec["chassis"]
        limit = device_spec["motor_max_rpm"]
        self.drive_defaults = default_drive_settings(limit)
        try:
            settings = DriveSettings(**{
                name: float(raw) for name, raw in self.drive_ini[self.chassis_type].items()
            })
            self.drive_settings = settings.model_copy(update={"spin_rpm": min(settings.spin_rpm, limit)})
        except (ValueError, KeyError):
            logging.warning("底盘 %s 的参数无效，暂用默认值", self.chassis_type)
            self.drive_settings = self.drive_defaults

    # 仅校验固定自转转速与只读设备上限，比例范围已由 DriveSettings 校验。
    def validate_rpm_limit(self, drive_settings):
        if self.device_spec is None:
            raise ValueError("设备配置未同步，不能保存")
        motor_rpm_limit = self.device_spec["motor_max_rpm"]
        if drive_settings.spin_rpm > motor_rpm_limit:
            raise ValueError(f"自转转速不能超过设备限制 {motor_rpm_limit:g} RPM")

    # 为 GET、PATCH 响应及 config_state 生成同一结构的快照，不暴露其他底盘的用户参数。
    def config_snapshot(self):
        if self.device_spec is None:
            return dict(device=None, drive=None, defaults=None)
        return dict(
            device=self.device_spec,
            drive=self.drive_settings.model_dump(),
            defaults=self.drive_defaults.model_dump(),
        )

    # 校验后复制三个已知节，补齐缺节并替换当前节。写盘成功才切换内存中的生效参数。
    def save_drive_settings(self, drive_settings: DriveSettings):
        self.validate_rpm_limit(drive_settings)
        updated_ini = configparser.ConfigParser(interpolation=None)
        for chassis_type in CHASSIS_TYPES:
            if chassis_type in self.drive_ini:
                updated_ini[chassis_type] = dict(self.drive_ini[chassis_type])
            else:
                updated_ini[chassis_type] = default_drive_settings().model_dump()
        updated_ini[self.chassis_type] = drive_settings.model_dump()
        self._write_drive_ini(updated_ini)
        self.drive_ini, self.drive_settings = updated_ini, drive_settings

    # 在目标目录创建临时文件，刷新并同步后用 os.replace 原子替换，最后清理临时路径。
    # ConfigParser.write 会重新排版，不保留原文件注释。参数说明亦见 docs/CODE_GUIDE.md。
    def _write_drive_ini(self, drive_ini):
        self.ini_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=self.ini_path.parent, delete=False, mode="w", encoding="utf-8"
        ) as fp:
            temporary_path = Path(fp.name)
        try:
            with temporary_path.open("w", encoding="utf-8") as out:
                drive_ini.write(out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary_path, self.ini_path)
        finally:
            temporary_path.unlink(missing_ok=True)
