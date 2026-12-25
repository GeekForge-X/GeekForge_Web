// Pinia、组件和渲染器共用的类型。字段沿用 FastAPI 的 JSON 名称，单位与 docs/DATA_MODEL.md 对应。
// ==================== 普通媒体 ====================
// 摄像头允许的 MJPG 档位。
export type Resolution = '720p' | '1080p'

// 后端目标参数，码率单位 bps。
export interface MediaConfig {
  resolution: Resolution
  video_bitrate_720p_bps: number
  video_bitrate_1080p_bps: number
  audio_bitrate_bps: number
}

// 进程与服务器分别查询，无法确认的轨道返回 null。
export interface MediaStatus {
  process_running: boolean
  process_id: number | null
  exit_code: number | null
  last_error: string | null
  media_server_online: boolean | null
  stream_online: boolean | null
  video_track_ready: boolean | null
  audio_track_ready: boolean | null
  video_width: number | null
  video_height: number | null
}

// 浏览器统计缺测时不设置相应字段。
export interface MediaStats {
  fps?: number
  mbps?: string
  rttMs?: number
}

// ==================== 设备配置与反馈 ====================
// 只读底盘类型，对应后端 CHASSIS 和 drive.ini 节名。
export type ChassisType = 'rubber' | 'track' | 'mecanum'
// PATCH /api/config 请求体。速度比为 0–1，自转为 0 至设备上限（RPM），差速比为内侧/外侧（0–1）。
export type DriveSettings = { max_speed_ratio: number; spin_rpm: number; turn_ratio: number }
// 只读舵机绝对角范围、初始角（°）和转动速度（°/s）。
export type ServoConfig = { min: number; max: number; start: number; speed: number }
// 设备配置只读，drive 为生效值，defaults 为恢复草稿。
export type ConfigSnapshot = {
  device: {
    chassis: ChassisType
    // 视觉电机数量（2 或 4）与设备转速上限（RPM）。
    motor_count: number
    motor_max_rpm: number
    // 水平轴、俯仰轴及水平外啮合齿数比（无量纲）。
    pan: ServoConfig
    tilt: ServoConfig
    gear_ratio: number
    pan_reference_deg: number
    tilt_reference_deg: number
    chassis_name?: string
    motor_names?: string[]
    motor_gear_ratio?: number
    motor_pulses?: number
    motor_pid?: number[]
    battery_warning_voltage?: number
  }
  drive: DriveSettings
  defaults: DriveSettings
}
// 未同步时整个配置不可用，不能按旧上限编辑偏好。
export type ConfigResponse =
  | ConfigSnapshot
  | { device: null; drive: null; defaults: null }
// Hub 的角度为软件输出（°），不代表实际机械位置。缺测为 null。

export type DeviceState = {
  // 后端报告控制条件，缺省一律禁用。
  test_ready?: boolean
  test_error?: string
  feedback_state?: 'offline' | 'unsynced' | 'stale' | 'invalid' | 'ready' | 'partial' | 'query_error' | 'timeout'
  age_ms?: number | null
  status?: {
    state: string | null
    config_synced: boolean | null
    reason: string | null
    report_hz: number | null
    report_age_ms: number | null
  } | null
  gimbal_pan_deg: number | null
  gimbal_tilt_deg: number | null
  // 白光和红外亮度均为 0–100%，缺测为 null。
  led: number | null
  ir: number | null
  laser_enable?: boolean | null
  launcher_enable?: boolean | null
  ircut_state?: boolean | null
  // 带符号 RPM 按左前、右前、左后、右后排列，履带仅左、右。battery_voltage 为电压（V）。
  motor_rpm: number[]
  battery_voltage: number | null
}
// control_state 包含行驶或自转模式、动作键及麦轮平移方位（车头 0°，顺时针为正，其他情况为 null）。
export type VisionModel = 'yolov8' | 'retinaface' | 'yolov8_pose' | 'yolov8_seg'
export type DetectionBox = {
  points: [number, number, number][]
  label: string
  confidence: number
  left: number
  top: number
  right: number
  bottom: number
}

export type VisionState = {
  running: boolean
  enabled: boolean
  error: string | null
  status: 'live' | 'stale' | 'disconnected' | 'starting'
  model: VisionModel
  mask?: string | null
  frame_width: number | null
  frame_height: number | null
  frame_seq: number | null
  age_ms: number | null
  detections: DetectionBox[]
}

export type ControlState = {
  drive_mode: 'drive' | 'spin'
  motion_action: keyof typeof directions
  motion_angle_deg: number | null
}
// system_state 监控快照。cpu、ram 和风扇 pwm 均为百分比，temperature 是 SoC 温度（°C）。
export type SystemState = {
  cpu: number | null
  ram: number | null
  pwm: number | null
  temperature: number | null
  // Wi-Fi 信号强度（dBm）。
  rssi: number | null
}
// ==================== 输入与通信消息 ====================
// gamepad 请求。四轴量程 [-1,1]，正向依次为右、前、右、上。drive_mode_toggle 表示一次模式切换。
export type GamepadInput = {
  chassis_x: number // 左摇杆水平输入
  chassis_y: number // 左摇杆垂直输入
  gimbal_pan: number // 右摇杆水平输入
  gimbal_tilt: number // 右摇杆垂直输入
  laser_enable: boolean
  launcher_enable: boolean
  drive_mode_toggle: boolean // 行驶模式切换事件
}
// 按 type 区分的入站消息。command_result 仅声明页面使用的错误详情，后端失败响应另含 ok=false。
export type ServerMessage =
  | { type: 'config_state'; data: ConfigResponse }
  | { type: 'device_state'; data: DeviceState }
  | { type: 'control_state'; data: ControlState }
  | { type: 'vision_state'; data: VisionState }
  | { type: 'system_state'; data: SystemState }
  | { type: 'command_result'; data: { detail: string } }
// 动作键映射到中文标签和 V23 的 SVG 路径，车模与 HUD 复用同一图标。
export const directions = {
  forward: ['前进', 'M12 21V3M5 10l7-7 7 7'],
  reverse: ['后退', 'M12 3v18m-7-7 7 7 7-7'],
  left: ['左转', 'M19 21v-6a8 8 0 0 0-8-8H3m5-5L3 7l5 5'],
  right: ['右转', 'M5 21v-6a8 8 0 0 1 8-8h8m-5-5 5 5-5 5'],
  strafeLeft: ['左移', 'M21 12H3m7-7-7 7 7 7'],
  strafeRight: ['右移', 'M3 12h18m-7-7 7 7-7 7'],
  frontRight: ['右前移', 'M5 19 19 5M8 5h11v11'],
  rearRight: ['右后移', 'M5 5 19 19M8 19h11V8'],
  rearLeft: ['左后移', 'M19 5 5 19M5 8v11h11'],
  frontLeft: ['左前移', 'M19 19 5 5M5 16V5h11'],
  spinLeft: ['原地左转', 'M3.5 9A9 9 0 1 1 4 16M3.5 3v6h6'],
  spinRight: ['原地右转', 'M20.5 9A9 9 0 1 0 20 16M20.5 3v6h-6'],
  stop: ['静止', 'M6 6H18V18H6Z'],
} as const
// 与后端 COMPASS 同序，每格 45°，用于将连续方位换算成图标旋转偏移。
export const compassKeys = [
  'forward',
  'frontRight',
  'strafeRight',
  'rearRight',
  'reverse',
  'rearLeft',
  'strafeLeft',
  'frontLeft',
]
// 将配置中的底盘标识转为界面名称。
export const chassisNames = { rubber: '橡胶轮', mecanum: '麦克纳姆轮', track: '履带' }
