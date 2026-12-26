// 首页的 Pinia 仓库。组件通过 useDashboard() 读取本地输入和后端反馈，通过 sendCommand 或 saveDriveSettings 提交意图。
// 浏览器刷新会重建此仓库，后端重启仅从 INI 恢复驾驶参数，其他运行状态由新快照覆盖。
import { defineStore } from 'pinia'
import { computed, reactive, ref, shallowRef, watch } from 'vue'
import type {
  ServerMessage,
  ConfigResponse,
  ConfigSnapshot,
  ControlState,
  DeviceState,
  DriveSettings,
  SystemState,
  VisionState,
} from '@/types'
import { directions } from '@/types'
import { connectSocket } from '@/services/socket'
import { createGamepadState, PAD_CONFIG, startGamepadPolling } from '@/services/gamepad'

// 定义 dashboard 仓库。第一次使用时建立响应式状态，网络资源等 HomeView 挂载后由 startDashboard 创建。
export const useDashboard = defineStore('dashboard', () => {
  // ==================== 后端快照与本地状态 ====================
  // 两条 WS 和配置保存使用同一临时标识。重连时沿用，刷新时重新生成，不持久化。
  const clientId = crypto.getRandomValues(new Uint32Array(4)).join('-')
  // 配置由 GET、PATCH 或 config_state 提供。shallowRef 按整份快照替换，初次连接前尚无配置。
  const config = shallowRef<ConfigSnapshot>()
  // 无效配置立即撤销设置入口，禁止复用上一次同步的上限。
  function applyConfig(snapshot: ConfigResponse) {
    if (config.value?.device.chassis !== snapshot.device?.chassis) deviceState.value = emptyDeviceState
    if (snapshot.device === null) config.value = undefined
    else config.value = snapshot
  }
  // 手柄模块更新浏览器按键和名称。
  const localGamepad = reactive(createGamepadState())
  // 两个连接各自报告在线状态，错误提示只在本页短暂显示。
  const deviceOnline = ref(false),
    systemOnline = ref(false)
  const error = ref('')
  // 设备帧到达前的显示占位值。绝对角、轮速、电压和照明最终均取自 device_state。
  const emptyDeviceState: DeviceState = {
    motor_rpm: [],
    gimbal_pan_deg: null,
    gimbal_tilt_deg: null,
    battery_voltage: null,
    led: null,
    ir: null,
  }
  const deviceState = shallowRef<DeviceState>(emptyDeviceState)
  // 初始和设备断线时显示静止。模式与动作由 control_state 更新，motionDisplay 为中文名和图标路径。
  const stoppedControl: ControlState = {
    motion_action: 'stop',
    drive_mode: 'drive',
    motion_angle_deg: null,
  }
  const controlState = shallowRef<ControlState>(stoppedControl)
  const emptyVisionState: VisionState = {
    running: false,
    enabled: false,
    error: null,
    status: 'disconnected',
    model: 'yolov8',
    frame_width: null,
    frame_height: null,
    frame_seq: null,
    age_ms: null,
    detections: [],
  }
  const visionState = shallowRef<VisionState>(emptyVisionState)
  const motionDisplay = computed(() => directions[controlState.value.motion_action])
  // 约每秒替换一次的系统监控数据，供底部电路板和视频上方统计读取。
  const emptySystemState: SystemState = {
    cpu: null,
    ram: null,
    pwm: null,
    rssi: null,
    temperature: null,
  }
  const systemState = shallowRef<SystemState>(emptySystemState)
  // V23 安装参考与回中角分开。刻度端点和软件输出共用同一换算，SVG 只处理投影。
  function estimateAngle(axis: 'pan' | 'tilt', outputDeg: number) {
    const settings = config.value!.device
    if (axis === 'pan') return (outputDeg - settings.pan_reference_deg) * settings.gear_ratio
    return outputDeg - settings.tilt_reference_deg
  }
  const relativeGimbalAngles = computed(() => {
    const { gimbal_pan_deg: pan, gimbal_tilt_deg: tilt } = deviceState.value
    if (!config.value || pan === null || tilt === null) return null
    return { pan: estimateAngle('pan', pan), tilt: estimateAngle('tilt', tilt) }
  })
  // ==================== 输入与设备状态 ====================
  // 顶栏只表示摇杆输入，SVG 与 HUD 共用上面的反馈角度。
  const stickLabel = ref('')
  // 设备通道和配置均有效时才使用后端的就绪标志。
  const controlReady = computed(() => {
    if (!deviceOnline.value || !config.value) return false
    return deviceState.value.test_ready === true
  })
  const locked = ref(true)
  const controlsEnabled = computed(() => controlReady.value && !locked.value)
  let polling: ReturnType<typeof startGamepadPolling> | undefined
  let stopTimer = 0

  // release 撤销摇杆、回中及本连接的持续输出，照明需要分路归零。
  function lockControls() {
    locked.value = true
    polling?.resetForLock()
    stickLabel.value = ''
    clearTimeout(stopTimer)
    stopTimer = 0
    if (deviceOnline.value) transmit('release')
    if (!controlReady.value) return
    for (const channel of ['led', 'ir']) transmit('light_control', { channel, brightness: 0 })
    const previous = deviceState.value
    stopTimer = window.setTimeout(() => {
      stopTimer = 0
      const state = deviceState.value
      if (
        state === previous || !state.test_ready || state.led !== 0 || state.ir !== 0 ||
        state.laser_enable !== false || state.launcher_enable !== false ||
        !state.motor_rpm.length || state.motor_rpm.some((rpm) => rpm !== 0)
      ) showError('网页已锁定，未确认设备停止或外设关闭，请检查反馈')
    }, 1000)
  }

  // 仅由安全锁按钮解除。断线或反馈失效后不恢复旧控制。
  function toggleLock() {
    if (!locked.value) lockControls()
    else if (controlReady.value) {
      clearTimeout(stopTimer)
      stopTimer = 0
      locked.value = false
    }
  }

  const feedbackLabel = computed(() => {
    if (!deviceOnline.value) return '设备通道离线'
    const state = deviceState.value.feedback_state
    if (!state) return '等待 Hub'
    if (controlReady.value) return '已连接'
    return {
      offline: 'Hub 离线',
      query_error: 'Hub 请求失败',
      timeout: 'Hub 查询超时',
      unsynced: '配置未同步',
      invalid: '反馈无效',
      stale: '反馈过期',
      partial: '反馈不完整',
      ready: '等待有效反馈',
    }[state]
  })
  // 仅仓库持有两条连接的操作句柄，业务组件不自行建立连接。
  let deviceSocket: ReturnType<typeof connectSocket> | undefined,
    systemSocket: ReturnType<typeof connectSocket> | undefined
  let errorTimer = 0
  let outputTimer = 0
  // 显示最近一条错误 3.5 秒，重复触发时重新计时。
  function showError(detail: string) {
    error.value = detail
    clearTimeout(errorTimer)
    errorTimer = window.setTimeout(() => (error.value = ''), 3500)
  }
  // ==================== 消息分发 ====================
  // 按 ServerMessage.type 将两个通道的 data 写入相应快照。错误提示不覆盖最后一次设备或系统状态。
  function handleServerMessage(message: ServerMessage) {
    switch (message.type) {
      case 'config_state':
        applyConfig(message.data)
        break
      case 'control_state':
        controlState.value = message.data
        break
      case 'vision_state':
        visionState.value = message.data
        break
      case 'device_state':
        if (message.data.test_error && message.data.test_error !== deviceState.value.test_error)
          showError(message.data.test_error)
        deviceState.value = message.data
        // 套接字静默时撤销旧的开启显示，不凭本地按键推断输出。
        clearTimeout(outputTimer)
        if (message.data.laser_enable === true || message.data.launcher_enable === true) {
          outputTimer = window.setTimeout(() => {
            deviceState.value = { ...deviceState.value, laser_enable: null, launcher_enable: null }
          }, PAD_CONFIG.timeoutMs)
        }
        break
      case 'system_state':
        systemState.value = message.data
        break
      case 'command_result':
        showError(message.data.detail)
    }
  }
  // ==================== 页面生命周期与操作 ====================
  // HomeView 挂载后调用一次。并行发起配置请求和连接，再启动手柄采集，返回卸载清理函数。
  function startDashboard() {
    locked.value = true
    const stopWatching = watch(controlReady, (ready) => {
      if (!ready && (!locked.value || stopTimer)) showError('控制连接或反馈异常，网页已锁定，停止未确认')
      lockControls()
    }, { flush: 'sync' })
    const configRequest = new AbortController()
    fetch('/api/config', { signal: configRequest.signal })
      .then(async (response) => {
        if (response.ok) {
          const data = await response.json()
          // 只在尚无配置时采用 GET 结果，避免较慢的响应覆盖已到达的 WS 配置。
          if (!deviceOnline.value && !config.value) applyConfig(data)
        }
      })
      .catch(() => {
        // GET 失败时仍可从设备通道首次连接或重连后的 config_state 获得配置。
      })
    // 设备断开时清空转速并复位动作，清除失效反馈。
    deviceSocket = connectSocket(`/ws/device?client_id=${clientId}`, handleServerMessage, (online) => {
      deviceOnline.value = online
      if (!online) {
        clearTimeout(outputTimer)
        stickLabel.value = ''
        controlState.value = stoppedControl
        deviceState.value = emptyDeviceState
        visionState.value = emptyVisionState
        config.value = undefined
      }
    })
    // 系统断开时清空读数，避免旧值继续显示为实时监控。
    systemSocket = connectSocket(
      `/ws/system?client_id=${clientId}`,
      handleServerMessage,
      (online) => {
        systemOnline.value = online
        if (!online) systemState.value = emptySystemState
      },
    )
    // 反馈失效时只显示输入，不缓存旧事件。
    polling = startGamepadPolling(
      localGamepad,
      () => controlsEnabled.value,
      (type, data) => {
        if (type === 'release') {
          stickLabel.value = ''
          return sendCommand('release')
        }
        if (!data) return false
        if (data.gimbal_pan || data.gimbal_tilt) stickLabel.value = '右摇杆'
        else if (data.chassis_x || data.chassis_y) stickLabel.value = '左摇杆'
        else stickLabel.value = ''
        return sendCommand('gamepad', data)
      },
    )
    // 中止尚未结束的 GET，先停止手柄再关通道，最后清理错误提示计时器。
    return () => {
      configRequest.abort()
      stopWatching()
      if (!locked.value) lockControls()
      clearTimeout(stopTimer)
      polling?.()
      polling = undefined
      deviceSocket?.close()
      systemSocket?.close()
      clearTimeout(outputTimer)
      clearTimeout(errorTimer)
    }
  }
  // 设备请求只发往设备通道，显示等待真实反馈。
  function sendCommand(
    type: 'home_pose' | 'gamepad' | 'light_control' | 'release',
    data: object = {},
  ) {
    if (!controlsEnabled.value && type !== 'release') return false
    return transmit(type, data)
  }
  // 锁定期间仅内部停止请求可使用底层发送入口。
  function transmit(type: string, data: object = {}) {
    if (deviceSocket?.send(type, data)) return true
    showError(type + ' 未发送，连接不可用或发送缓冲已满')
    return false
  }
  // 将当前底盘的三项草稿整体 PATCH。成功替换配置，失败抛出错误给 WheelDialog 展示。
  async function saveDriveSettings(driveSettings: DriveSettings) {
    const currentConfig = config.value
    if (!currentConfig || !deviceOnline.value) throw new Error('设备配置未同步')
    const query = new URLSearchParams({ client_id: clientId, chassis: currentConfig.device.chassis })
    const response = await fetch(`/api/config?${query}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(driveSettings),
    })
    const data = await response.json()
    if (!response.ok) throw new Error(data.detail || '保存失败')
    if (config.value === currentConfig) applyConfig(data)
  }
  return {
    clientId,
    config,
    deviceOnline,
    systemOnline,
    deviceState,
    controlState,
    visionState,
    systemState,
    localGamepad,
    relativeGimbalAngles,
    stickLabel,
    estimateAngle,
    controlReady,
    controlsEnabled,
    locked,
    toggleLock,
    feedbackLabel,
    motionDisplay,
    error,
    startDashboard,
    sendCommand,
    saveDriveSettings,
    showError,
  }
})
