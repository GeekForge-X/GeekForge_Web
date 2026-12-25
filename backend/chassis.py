"""三种底盘的运动计算。结果按视觉轮位排列，Hub 槽位转换仅在适配层完成。"""
from math import atan2, degrees, hypot

from config import MOTOR_COUNTS, DriveSettings

# ==================== 运动参数 ====================
# 两轴幅度差小于此值时沿用上次主轴，抑制斜向输入抖动。
AXIS_HYSTERESIS = 0.085

# 车头为 0°，顺时针每 45° 对应一个动作，与前端 types/index.ts 的 compassKeys 同序。
COMPASS_ACTIONS = ("forward", "frontRight", "strafeRight", "rearRight",
           "reverse", "rearLeft", "strafeLeft", "frontLeft")


# ==================== 运动计算 ====================
# 输入 chassis_type 为底盘类型，drive_mode 为行驶 drive 或原地自转 spin，chassis_x 向右、chassis_y 向前为正，各轴范围 [-1, 1]。
# 调用方已校验输入和 DriveSettings。行驶上限为设备上限乘速比，spin_rpm 独立受设备上限约束，转速单位均为 RPM。
# 返回 (控制状态, 有符号轮速)。四轮按左前、右前、左后、右后排列，履带按左、右排列。
# 前端以 motion_action 显示文字、motion_angle_deg 定位连续方向箭头，以轮速正负和大小驱动动画。
def calculate_motion(
    chassis_type: str,
    drive_settings: DriveSettings,
    drive_mode: str,
    chassis_x: float,
    chassis_y: float,
    previous_action: str,
    motor_max_rpm: float,
):
    # 输入向量的长度可能大于 1，限幅后再乘用户上限。无输入时保留静止结果。
    stick_magnitude = min(1, hypot(chassis_x, chassis_y))
    drive_limit = motor_max_rpm * drive_settings.max_speed_ratio
    # 自转模式严格按对角线分区，边界归直行。两种速度上限独立生效。
    horizontal_dominant = abs(chassis_x) > abs(chassis_y)
    spinning = drive_mode == "spin" and horizontal_dominant
    if spinning and drive_settings.spin_rpm == 0:
        stick_magnitude = 0
    if not spinning and drive_limit == 0:
        stick_magnitude = 0
    motion_angle_deg = None
    motor_count = MOTOR_COUNTS.get(chassis_type, 4)
    motion_action = "stop"
    motor_rpm = [0] * motor_count
    # 麦克纳姆轮行驶时做全向平移。交换 atan2 的常规参数顺序，使正前对应零度。
    if stick_magnitude and drive_mode == "drive" and chassis_type == "mecanum":
        motion_angle_deg = degrees(atan2(chassis_x, chassis_y)) % 360
        motion_action = COMPASS_ACTIONS[int(motion_angle_deg / 45 + 0.5) % 8]
        # 用两轴绝对值之和归一化对角轮组，最大轮速不超过峰值。先除再乘以避免极小向量产生溢出。
        axis_sum = abs(chassis_x) + abs(chassis_y)
        peak_rpm = drive_limit * stick_magnitude
        front_left = ((chassis_y + chassis_x) / axis_sum) * peak_rpm
        front_right = ((chassis_y - chassis_x) / axis_sum) * peak_rpm
        motor_rpm = [front_left, front_right, front_right, front_left]
    # 只有普通差速行驶沿用主轴迟滞，自转模式的纵向分区直接复用直行分支。
    elif stick_magnitude:
        near_diagonal = abs(abs(chassis_x) - abs(chassis_y)) < AXIS_HYSTERESIS
        if drive_mode == "drive" and near_diagonal and previous_action != "stop":
            horizontal_dominant = previous_action in ("left", "right", "spinLeft", "spinRight")
        # 左右分区固定转速，保留原有电机方向。
        if spinning:
            if chassis_x > 0:
                motion_action = "spinRight"
                spin_rpm = drive_settings.spin_rpm
            else:
                motion_action = "spinLeft"
                spin_rpm = -drive_settings.spin_rpm
            motor_rpm = [spin_rpm, -spin_rpm] * (motor_count // 2)
        # 差速转向时外侧按力度行驶，内侧乘 turn_ratio（0 到 1）。四轮重复同侧速度。
        elif horizontal_dominant and chassis_x:
            outer_rpm = drive_limit * stick_magnitude
            inner_rpm = outer_rpm * drive_settings.turn_ratio
            if chassis_x > 0:
                motion_action = "right"
                left_right_rpm = [outer_rpm, inner_rpm]
            else:
                motion_action = "left"
                left_right_rpm = [inner_rpm, outer_rpm]
            motor_rpm = left_right_rpm * (motor_count // 2)
        # 纵向主轴使各轮同速，正数前进、负数后退。
        elif chassis_y:
            if chassis_y > 0:
                motion_action = "forward"
            else:
                motion_action = "reverse"
                stick_magnitude = -stick_magnitude
            motor_rpm = [drive_limit * stick_magnitude] * motor_count
    return dict(
        drive_mode=drive_mode, motion_action=motion_action, motion_angle_deg=motion_angle_deg
    ), motor_rpm
