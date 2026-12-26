// 浏览器本地手柄采集。dashboard.startDashboard 提供响应式 LocalGamepadState 和发送回调，载具状态仍由后端反馈。
import type { GamepadInput } from '@/types'

// ==================== 手柄配置区 ====================
// 标准手柄的 Gamepad.buttons 下标。名称也用于顶栏和设置窗口。
export const BUTTON = {
  A: 0, // 正面下键
  B: 1, // 正面右键
  X: 2, // 正面左键
  Y: 3, // 正面上键
  LB: 4, // 左肩键
  RB: 5, // 右肩键
  LT: 6, // 左模拟扳机，行程 0–1
  RT: 7, // 右模拟扳机，行程 0–1
  Back: 8, // 选择
  Start: 9, // 开始
  L3: 10, // 左摇杆下压
  R3: 11, // 右摇杆下压
  Up: 12, // 十字键上
  Down: 13, // 十字键下
  Left: 14, // 十字键左
  Right: 15, // 十字键右
  Home: 16, // 主键
} as const

// 标准 Gamepad.axes 下标。横轴向右为正，纵轴向下为正。
export const AXIS = {
  leftX: 0, // 左摇杆水平
  leftY: 1, // 左摇杆垂直
  rightX: 2, // 右摇杆水平
  rightY: 3, // 右摇杆垂直
} as const

export const PAD_CONFIG = {
  deadZoneStart: 0.22, // 摇杆径向幅度达到此值开始移动
  deadZoneStop: 0.16, // 移动中低于此值停止，须小于启动值
  launcherDurationMs: 200, // 本地 SVG 闪光周期（毫秒），仅影响页面绘制
  sampleHz: 60, // 浏览器采集频率（Hz）
  sendHz: 30, // 向设备通道发送最新样本的频率（Hz）
  timeoutMs: 150, // 有效样本最大间隔（毫秒），独立于后端超时
  pressAt: 0.55, // 按键行程达到此值生效，可在单项映射中覆盖
  releaseAt: 0.45, // 行程降至此值释放，须满足 0 ≤ releaseAt < pressAt ≤ 1
} as const

// ==================== 手柄功能映射 ====================
// press   按下时触发一次，长按不重复。
// release 松开时触发一次。
// hold    按住期间生效，松开失效。
// toggle  每次按下切换开关状态，松开保持。
// analog  生效后连续输出按键行程（0–1），释放后输出 0，当前未绑定。
// 可选阈值 pressAt（达到时生效）、releaseAt（降至时释放）默认取自 PAD_CONFIG。
// 两阈值之间保持原按压状态，须满足 0 ≤ releaseAt < pressAt ≤ 1。

// prettier-ignore
export const MAPPING = {
  // 摇杆控制
  chassisMove: { x: AXIS.leftX,  y: AXIS.leftY },  // 底盘移动
  gimbalMove:  { x: AXIS.rightX, y: AXIS.rightY }, // 云台控制

  // 功能按键
  driveMode: { button: BUTTON.LB, trigger: 'press' }, // 行驶模式切换
  laser:     { button: BUTTON.X,  trigger: 'toggle' },  // 红灯
  launcher:  { button: BUTTON.RT, trigger: 'hold' }, // 水枪
} as const satisfies {
  chassisMove: StickAxes
  gimbalMove: StickAxes
  driveMode: ButtonBinding<'press' | 'release'>
  laser: ButtonBinding<'hold' | 'toggle'>
  launcher: ButtonBinding<'press' | 'hold' | 'release'>
}

// ==================== 映射说明与触发判断 ====================
// 两个下标共同指定一支摇杆的水平、垂直输入。
type StickAxes = { x: number; y: number }
const { chassisMove, gimbalMove, ...buttonMapping } = MAPPING
// 通用触发器支持持续量和单次事件。
type TriggerMode = 'toggle' | 'hold' | 'press' | 'release' | 'analog'
// 按键可独立覆盖行程阈值，T 限制当前功能允许的触发方式。
type ButtonBinding<T extends TriggerMode = TriggerMode> = {
  button: (typeof BUTTON)[keyof typeof BUTTON]
  trigger: T
  pressAt?: number
  releaseAt?: number
}

// 用同一套名称显示物理按键与功能绑定，未知按键仍显示浏览器下标。
const directionLabels: Record<string, string> = { Up: '↑', Down: '↓', Left: '←', Right: '→' }
const buttonNames = new Map<number, string>(
  Object.entries(BUTTON).map(([name, index]) => [index, directionLabels[name] ?? name]),
)
const triggerText = {
  toggle: '点按切换',
  hold: '按住',
  press: '按下',
  release: '松开',
  analog: '按行程',
}
// 把当前映射转换为操作提示，供顶栏、设置窗口和运动提示共用。
function describeBinding({ button, trigger }: ButtonBinding) {
  return triggerText[trigger] + ' ' + buttonNames.get(button)
}
export const driveModeHint = describeBinding(MAPPING.driveMode) + ' 切换行驶模式'
// 按标准轴顺序显示摇杆名称。若混用两杆或交换横纵轴，则直接显示配置下标。
function stickHint({ x, y }: StickAxes) {
  if (x === AXIS.leftX && y === AXIS.leftY) return '左摇杆'
  if (x === AXIS.rightX && y === AXIS.rightY) return '右摇杆'
  return `摇杆轴 ${x}/${y}`
}
export const mappingHint =
  `标准手柄用${stickHint(chassisMove)}行驶，${driveModeHint}后先回中，自转模式上下直行、左右原地转向。` +
  `${stickHint(gimbalMove)}控制云台。` +
  `红灯（${describeBinding(MAPPING.laser)}）、水枪（${describeBinding(MAPPING.launcher)}）按设备反馈显示。`

// 数字键通常只有 0/1。扳机使用原始行程，不让浏览器的 pressed 判定覆盖自定义阈值。
function buttonPressure(button: GamepadButton | undefined) {
  return button?.value ?? Number(!!button?.pressed)
}

// 每个功能独立保存迟滞和开关状态，即使复用同一物理键也互不影响。
// 返回的读取器每次采集调用一次。事件只在对应边沿输出 1，持续量在每帧输出 0–1。
export function createTrigger({
  button,
  trigger,
  pressAt = PAD_CONFIG.pressAt,
  releaseAt = PAD_CONFIG.releaseAt,
}: ButtonBinding) {
  if (!(0 <= releaseAt && releaseAt < pressAt && pressAt <= 1))
    throw new RangeError('手柄阈值须满足 0 ≤ releaseAt < pressAt ≤ 1')
  let isPressed = false,
    toggleEnabled = false
  return (buttons: readonly GamepadButton[]) => {
    const pressure = buttonPressure(buttons[button])
    const wasPressed = isPressed
    if (wasPressed) isPressed = pressure > releaseAt
    else isPressed = pressure >= pressAt
    const justPressed = isPressed && !wasPressed
    switch (trigger) {
      case 'toggle':
        if (justPressed) toggleEnabled = !toggleEnabled
        return Number(toggleEnabled)
      case 'hold':
        return Number(isPressed)
      case 'press':
        return Number(justPressed)
      case 'release':
        return Number(wasPressed && !isPressed)
      case 'analog':
        if (isPressed) return pressure
        return 0
    }
  }
}

// 回中通过后才创建读取器。失控时整组丢弃，旧开关和释放边沿都不会带到下一次连接。
function createInputReaders() {
  return Object.fromEntries(
    Object.entries(buttonMapping).map(([key, binding]) => [key, createTrigger(binding)]),
  ) as Record<keyof typeof buttonMapping, ReturnType<typeof createTrigger>>
}

// 待所有已映射按键退回各自的释放区，避免恢复时误触发按下、松开或持续输入。
function mappedButtonsReleased(buttons: readonly GamepadButton[]) {
  return Object.values(buttonMapping).every(
    ({ button, releaseAt = PAD_CONFIG.releaseAt }: ButtonBinding) =>
      buttonPressure(buttons[button]) <= releaseAt,
  )
}

// 径向死区分别记忆左右摇杆移动状态，超出单位圆的斜向输入等比缩短。
function readStickAxes(x: number, y: number, moved: boolean) {
  const length = Math.hypot(x, y)
  let threshold: number = PAD_CONFIG.deadZoneStart
  if (moved) threshold = PAD_CONFIG.deadZoneStop
  if (length < threshold) return [0, 0] as const
  const scale = Math.max(length, 1)
  return [x / scale, y / scale] as const
}

// ==================== 本地状态与采集生命周期 ====================
// connected 表示已检测到手柄，standard 表示映射可用于控制。held 是持续状态，pressed/released 仅表示本次变化。
export type LocalGamepadState = {
  connected: boolean
  standard: boolean
  name: string
  held: string[]
  pressed: string[]
  released: string[]
  gimbalStickActive: boolean
  // 点击回中后屏蔽已采集的右杆，松杆后允许新的操作。
  waitForGimbalNeutral: boolean
}
// 每次创建独立的空按键数组，用于初始显示和更换手柄时复位。
export const createGamepadState = (): LocalGamepadState => ({
  connected: false,
  standard: false,
  name: '未检测到手柄，连接后按任一键激活',
  held: [],
  pressed: [],
  released: [],
  gimbalStickActive: false,
  waitForGimbalNeutral: false,
})

// 启动采集与发送。localGamepad 仅供顶栏与模型读取，isDeviceReady 检查连接及配置，send 返回是否交给套接字。
// 返回清理函数供首页卸载调用。网络接收两组轴、模式切换事件或释放请求。
export function startGamepadPolling(
  localGamepad: LocalGamepadState,
  isDeviceReady: () => boolean,
  send: (type: string, data?: GamepadInput) => boolean,
) {
  let lastSampleMs = 0
  let waitForAllButtons = false
  let gamepadKey = '',
    accessDenied = false,
    previousButtons: boolean[] | undefined
  let hasSentInput = false,
    chassisStickActive = false
  let inputReaders: ReturnType<typeof createInputReaders> | undefined
  // 只保留最新轴值。单次模式事件保留到成功发送或释放，不在前端切换模式。
  let pendingInput: GamepadInput | undefined

  // 两个定时器都检查页面控制条件，防止采集后、发送前打开弹窗或失焦。
  function canControl() {
    return (
      localGamepad.standard &&
      isDeviceReady() &&
      !document.hidden &&
      document.hasFocus() &&
      !document.querySelector('dialog[open]')
    )
  }

  // 释放已有控制并清除未发事件。若无法送达，后端另有超时处理。
  function releaseControl() {
    if (hasSentInput) send('release')
    clearInput()
  }

  // 网页上锁时同步清空采样和开关，下一次采集重新检查中立状态。
  function clearInput() {
    hasSentInput = chassisStickActive = false
    localGamepad.gimbalStickActive = false
    inputReaders = pendingInput = undefined
    localGamepad.waitForGimbalNeutral = false
  }

  // 断开后即使同一型号在同一索引重新出现，也要重新建立按键基线。
  function resetGamepad() {
    releaseControl()
    gamepadKey = ''
    previousButtons = undefined
    Object.assign(localGamepad, createGamepadState())
  }

  // 顶栏保留浏览器原始按键显示，与功能阈值分开。首次采样仅记录当前按住的键。
  function displayButtons(buttons: readonly GamepadButton[]) {
    const pressedButtons = buttons.map((b) => b.pressed)
    const pressed: string[] = []
    const released: string[] = []
    const held: string[] = []
    pressedButtons.forEach((isPressed, index) => {
      const name = buttonNames.get(index) ?? String(index)
      if (isPressed) held.push(name)
      if (!previousButtons) return
      if (isPressed && !previousButtons[index]) pressed.push(name)
      if (!isPressed && previousButtons[index]) released.push(name)
    })
    localGamepad.pressed = pressed
    localGamepad.released = released
    if (!previousButtons || pressed.length || released.length) localGamepad.held = held
    previousButtons = pressedButtons
  }

  // 优先使用标准手柄。非标准映射或页面暂停时仍允许查看物理按键。
  function sampleGamepad() {
    let gamepad: Gamepad | undefined
    try {
      const connectedGamepads = Array.from(navigator.getGamepads()).filter(
        (p): p is Gamepad => !!p?.connected,
      )
      if (accessDenied) Object.assign(localGamepad, createGamepadState())
      accessDenied = false
      gamepad = connectedGamepads.find((p) => p.mapping === 'standard') ?? connectedGamepads[0]
    } catch {
      if (!accessDenied) {
        resetGamepad()
        localGamepad.name = '浏览器未提供手柄访问权限'
        if (!window.isSecureContext)
          localGamepad.name = '当前页面无法读取手柄，请使用 HTTPS 或 localhost'
      }
      accessDenied = true
      return
    }
    let nextGamepadKey = ''
    if (gamepad) nextGamepadKey = gamepad.index + ':' + gamepad.id + ':' + gamepad.mapping
    if (nextGamepadKey !== gamepadKey) {
      resetGamepad()
      gamepadKey = nextGamepadKey
      if (gamepad) {
        localGamepad.connected = true
        localGamepad.standard = gamepad.mapping === 'standard'
        localGamepad.name = gamepad.id
        if (!localGamepad.standard) localGamepad.name += ' · 非标准映射，控制已暂停'
      }
    }
    if (!gamepad) return
    const { buttons, axes: axisValues } = gamepad
    displayButtons(buttons)
    if (!canControl()) {
      releaseControl()
      return
    }
    // 若两个定时器同时被挂起，采集可能先恢复，不能让新样本掩盖上次超时。
    const sampleTimeMs = performance.now()
    if (pendingInput && sampleTimeMs - lastSampleMs > PAD_CONFIG.timeoutMs) releaseControl()

    // 浏览器纵轴向下为正，翻转后正值表示前进和抬头。
    const [chassisX, chassisY] = readStickAxes(
      axisValues[chassisMove.x] ?? 0,
      -(axisValues[chassisMove.y] ?? 0),
      chassisStickActive,
    )
    const [gimbalPan, gimbalTilt] = readStickAxes(
      axisValues[gimbalMove.x] ?? 0,
      -(axisValues[gimbalMove.y] ?? 0),
      localGamepad.gimbalStickActive,
    )
    chassisStickActive = !!(chassisX || chassisY)
    localGamepad.gimbalStickActive = !!(gimbalPan || gimbalTilt)
    if (!inputReaders) {
      if (chassisStickActive || localGamepad.gimbalStickActive || !mappedButtonsReleased(buttons)) return
      if (waitForAllButtons && buttons.some((button) => button.pressed || buttonPressure(button) > PAD_CONFIG.releaseAt)) return
      waitForAllButtons = false
      inputReaders = createInputReaders()
    }

    if (!localGamepad.gimbalStickActive) localGamepad.waitForGimbalNeutral = false
    lastSampleMs = sampleTimeMs
    // 单次模式切换事件保留到发送成功。
    pendingInput = {
      laser_enable: Boolean(inputReaders.laser(buttons)),
      launcher_enable: Boolean(inputReaders.launcher(buttons)),
      chassis_x: chassisX,
      chassis_y: chassisY,
      gimbal_pan: gimbalPan,
      gimbal_tilt: gimbalTilt,
      drive_mode_toggle: !!inputReaders.driveMode(buttons) || !!pendingInput?.drive_mode_toggle,
    }
  }

  // ==================== 网络发送 ====================
  // 独立发送最新样本。输入超时、暂停或发送失败均要求重新回中。
  function sendLatestInput() {
    if (!pendingInput) return
    if (performance.now() - lastSampleMs > PAD_CONFIG.timeoutMs || !canControl()) {
      releaseControl()
      return
    }
    if (localGamepad.waitForGimbalNeutral) {
      pendingInput.gimbal_pan = 0
      pendingInput.gimbal_tilt = 0
    }
    if (send('gamepad', pendingInput)) {
      pendingInput.drive_mode_toggle = false
      hasSentInput = true
    } else releaseControl()
  }
  // 定时器周期由 Hz 换算为毫秒，不跟随 SVG 刷新率。
  const sampleTimerId = window.setInterval(sampleGamepad, 1000 / PAD_CONFIG.sampleHz)
  const sendTimerId = window.setInterval(sendLatestInput, 1000 / PAD_CONFIG.sendHz)
  window.addEventListener('blur', releaseControl)
  window.addEventListener('pagehide', releaseControl)
  window.addEventListener('gamepaddisconnected', resetGamepad)
  document.addEventListener('visibilitychange', releaseControl)
  sampleGamepad()
  // 先尝试通知后端释放控制，再清理定时器和页面监听器。
  function stopPolling() {
    resetGamepad()
    clearInterval(sampleTimerId)
    clearInterval(sendTimerId)
    window.removeEventListener('blur', releaseControl)
    window.removeEventListener('pagehide', releaseControl)
    window.removeEventListener('gamepaddisconnected', resetGamepad)
    document.removeEventListener('visibilitychange', releaseControl)
  }
  // 网页安全锁解除后，未映射的按键也必须先释放。
  function resetForLock() {
    clearInput()
    waitForAllButtons = true
  }
  return Object.assign(stopPolling, { resetForLock })
}
