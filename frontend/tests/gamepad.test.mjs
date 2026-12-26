// 纯软件回归测试。Node 直接加载 gamepad.ts，无需浏览器、硬件、后端或额外依赖。
import assert from 'node:assert/strict'
import { getEventListeners } from 'node:events'
import test from 'node:test'
import {
  BUTTON,
  AXIS,
  PAD_CONFIG,
  MAPPING,
  createTrigger,
  createGamepadState,
  startGamepadPolling,
  mappingHint,
  driveModeHint,
} from '../src/services/gamepad.ts'

// 同一段行程分别交给不同的触发器，检查边沿和持续量。
function readTriggerSequence(trigger, values, thresholds = {}) {
  const read = createTrigger({ button: BUTTON.RT, trigger, ...thresholds })
  return values.map((value) => read({ [BUTTON.RT]: { value, pressed: value >= 0.5 } }))
}

test('长按、再次按下与松开的状态及事件', () => {
  const values = [0, 1, 1, 0, 0, 1, 0]
  assert.deepEqual(readTriggerSequence('toggle', values), [0, 1, 1, 1, 1, 0, 0])
  assert.deepEqual(readTriggerSequence('hold', values), [0, 1, 1, 0, 0, 1, 0])
  assert.deepEqual(readTriggerSequence('press', values), [0, 1, 0, 0, 0, 1, 0])
  assert.deepEqual(readTriggerSequence('release', values), [0, 0, 0, 1, 0, 0, 1])
})

test('扳机按自定义阈值迟滞，跨过浏览器 pressed 边界不会误触', () => {
  const values = [0.6, 0.7, 1, 0.6, 0.31, 0.3, 0.6, 0.7]
  const thresholds = { pressAt: 0.7, releaseAt: 0.3 }
  assert.deepEqual(
    readTriggerSequence('analog', values, thresholds),
    [0, 0.7, 1, 0.6, 0.31, 0, 0, 0.7],
  )
  assert.deepEqual(readTriggerSequence('press', values, thresholds), [0, 1, 0, 0, 0, 0, 0, 1])
  assert.deepEqual(readTriggerSequence('release', values, thresholds), [0, 0, 0, 0, 0, 1, 0, 0])
  assert.throws(
    () => readTriggerSequence('hold', values, { pressAt: 0.3, releaseAt: 0.3 }),
    RangeError,
  )
})

// 用两个可手动推进的定时器模拟浏览器，保留真实 startGamepadPolling 的采集、调度和释放逻辑。
function simulateGamepadSession(t) {
  const gamepad = {
    id: 'Mock',
    index: 0,
    mapping: 'standard',
    connected: true,
    axes: Array(Object.keys(AXIS).length).fill(0),
    buttons: Object.values(BUTTON).map(() => ({ pressed: false, value: 0 })),
  }
  const intervals = new Map(),
    sentMessages = []
  const state = { now: 100, ready: true, focus: true, dialog: false }
  const browserWindow = Object.assign(new EventTarget(), {
    setInterval(fn, delay) {
      intervals.set(fn, delay)
      return fn
    },
  })
  const browserDocument = Object.assign(new EventTarget(), {
    hidden: false,
    hasFocus: () => state.focus,
    querySelector: () => state.dialog,
  })
  const globals = {
    window: browserWindow,
    document: browserDocument,
    performance: { now: () => state.now },
    navigator: { getGamepads: () => [gamepad] },
    clearInterval: (fn) => intervals.delete(fn),
  }
  const restore = []
  for (const [name, value] of Object.entries(globals)) {
    const old = Object.getOwnPropertyDescriptor(globalThis, name)
    Object.defineProperty(globalThis, name, { value, configurable: true })
    restore.push(() => {
      if (old) Object.defineProperty(globalThis, name, old)
      else delete globalThis[name]
    })
  }
  const localGamepad = createGamepadState()
  const stop = startGamepadPolling(
    localGamepad,
    () => state.ready,
    (type, data) => {
      sentMessages.push({ type, data: structuredClone(data) })
      return true
    },
  )
  const [sampleGamepad, send] = intervals.keys()
  assert.deepEqual([...intervals.values()], [1000 / PAD_CONFIG.sampleHz, 1000 / PAD_CONFIG.sendHz])
  t.after(() => {
    stop()
    restore.forEach((fn) => fn())
    assert.equal(intervals.size, 0)
    for (const name of ['blur', 'pagehide', 'gamepaddisconnected'])
      assert.equal(getEventListeners(browserWindow, name).length, 0)
    assert.equal(getEventListeners(browserDocument, 'visibilitychange').length, 0)
  })
  // 按功能名模拟物理按键行程。
  function button(action, value) {
    gamepad.buttons[MAPPING[action].button] = { pressed: value >= 0.5, value }
  }
  return {
    state,
    gamepad,
    localGamepad,
    sentMessages,
    resetForLock: stop.resetForLock,
    button,
    sampleGamepad,
    send,
    browserWindow,
    browserDocument,
  }
}

// ==================== 采集与发送 ====================
test('两次采样间上锁再解锁，清除旧帧并等待摇杆、扳机和所有按键释放', (t) => {
  const { gamepad, button, sampleGamepad, send, sentMessages, resetForLock } = simulateGamepadSession(t)
  button('laser', 1)
  button('launcher', 1)
  gamepad.axes[AXIS.rightX] = 1
  sampleGamepad()
  resetForLock()
  send()
  sampleGamepad()
  send()
  button('laser', 0)
  button('launcher', 0)
  gamepad.axes[AXIS.rightX] = 0
  gamepad.buttons[BUTTON.A] = { pressed: true, value: 1 }
  sampleGamepad()
  send()
  assert.equal(sentMessages.length, 0)
  gamepad.buttons[BUTTON.A] = { pressed: false, value: 0 }
  sampleGamepad()
  send()
  assert.equal(sentMessages.length, 1)
  assert.equal(sentMessages[0].data.gimbal_pan, 0)
  assert.equal(sentMessages[0].data.launcher_enable, false)
  assert.equal(sentMessages[0].data.laser_enable, false)
})

test('默认映射提示、摇杆死区迟滞和双轴方向', (t) => {
  const { gamepad, localGamepad, sampleGamepad, send, sentMessages } = simulateGamepadSession(t)
  assert.ok(mappingHint.includes(driveModeHint))
  assert.match(driveModeHint, /按下 LB 切换行驶模式/)
  assert.ok(mappingHint.includes('红灯（点按切换 X）'))
  assert.ok(mappingHint.includes('水枪（按住 RT）'))
  const frame = () => {
    sampleGamepad()
    send()
    return sentMessages.at(-1).data
  }
  gamepad.axes[AXIS.leftX] = 0.2
  assert.equal(frame().chassis_x, 0)
  gamepad.axes[AXIS.leftX] = 0.22
  assert.equal(frame().chassis_x, 0.22)
  gamepad.axes[AXIS.leftX] = 0.2
  assert.equal(frame().chassis_x, 0.2)
  gamepad.axes[AXIS.leftX] = 0.15
  assert.equal(frame().chassis_x, 0)
  gamepad.axes[AXIS.leftY] = -0.8
  gamepad.axes[AXIS.rightX] = 0.4
  gamepad.axes[AXIS.rightY] = -0.5
  // 径向死区按向量长度判断，纵轴越过死区后横轴 0.15 也会保留。
  assert.deepEqual(frame(), {
    chassis_x: 0.15,
    chassis_y: 0.8,
    gimbal_pan: 0.4,
    gimbal_tilt: 0.5,
    laser_enable: false,
    launcher_enable: false,
    drive_mode_toggle: false,
  })
  // 未绑定的十字键只更新顶栏，不能覆盖摇杆输入或在回中后产生移动。
  const axes = [...gamepad.axes]
  for (const [index, label] of [
    [BUTTON.Up, '↑'],
    [BUTTON.Down, '↓'],
    [BUTTON.Left, '←'],
    [BUTTON.Right, '→'],
  ]) {
    gamepad.buttons[index] = { pressed: true, value: 1 }
    assert.deepEqual(frame(), {
      chassis_x: 0.15,
      chassis_y: 0.8,
      gimbal_pan: 0.4,
      gimbal_tilt: 0.5,
      laser_enable: false,
      launcher_enable: false,
      drive_mode_toggle: false,
    })
    assert.deepEqual(localGamepad.held, [label])
    gamepad.axes.fill(0)
    assert.deepEqual(frame(), {
      chassis_x: 0,
      chassis_y: 0,
      gimbal_pan: 0,
      gimbal_tilt: 0,
      laser_enable: false,
      launcher_enable: false,
      drive_mode_toggle: false,
    })
    gamepad.buttons[index] = { pressed: false, value: 0 }
    gamepad.axes = [...axes]
  }
})

test('回中屏蔽待发右杆，重新操作恢复，左杆不受影响', (t) => {
  const { gamepad, localGamepad, sampleGamepad, send, sentMessages } = simulateGamepadSession(t)
  gamepad.axes[AXIS.rightX] = 1
  gamepad.axes[AXIS.leftX] = 1
  sampleGamepad()
  localGamepad.waitForGimbalNeutral = true
  send()
  assert.equal(sentMessages[0].data.gimbal_pan, 0)
  assert.equal(sentMessages[0].data.chassis_x, 1)
  gamepad.axes[AXIS.rightX] = 0
  sampleGamepad()
  gamepad.axes[AXIS.rightX] = -1
  sampleGamepad()
  send()
  assert.equal(sentMessages[1].data.gimbal_pan, -1)
})

test('短按跨发送周期保留一次，长按不重复', (t) => {
  const { button, sampleGamepad, send, sentMessages, state } =
    simulateGamepadSession(t)
  for (const key of ['driveMode', 'launcher', 'laser']) button(key, 1)
  sampleGamepad()
  state.now += 20
  button('driveMode', 0)
  sampleGamepad()
  send()
  send()
  assert.deepEqual(sentMessages[0].data, {
    chassis_x: 0,
    chassis_y: 0,
    gimbal_pan: 0,
    gimbal_tilt: 0,
    laser_enable: true,
    launcher_enable: true,
    drive_mode_toggle: true,
  })
  assert.equal(sentMessages[1].data.drive_mode_toggle, false)
  button('driveMode', 1)
  sampleGamepad()
  send()
  sampleGamepad()
  send()
  assert.deepEqual(
    sentMessages.map((p) => p.data.drive_mode_toggle),
    [true, false, true, false],
  )
})

for (const reason of ['断开', '失焦', '隐藏', '弹窗', '离线', '发送超时', '采集先恢复']) {
  test(reason + '清空事件，按住重连及未回中时禁止操作', (t) => {
    const {
      sampleGamepad,
      send,
      sentMessages,
      button,
      gamepad,
      state,
      browserWindow,
      browserDocument,
      localGamepad,
    } = simulateGamepadSession(t)
    send()
    for (const key of ['driveMode', 'laser', 'launcher']) button(key, 1)
    sampleGamepad()
    if (reason === '断开') {
      gamepad.connected = false
      browserWindow.dispatchEvent(new Event('gamepaddisconnected'))
      assert.deepEqual(localGamepad, createGamepadState())
    } else if (reason === '失焦') {
      state.focus = false
      browserWindow.dispatchEvent(new Event('blur'))
    } else if (reason === '隐藏') {
      browserDocument.hidden = true
      browserDocument.dispatchEvent(new Event('visibilitychange'))
    } else if (reason === '弹窗') state.dialog = true
    else if (reason === '离线') state.ready = false
    else state.now += PAD_CONFIG.timeoutMs + 1
    if (reason === '采集先恢复') sampleGamepad()
    send()
    assert.equal(sentMessages.at(-1).type, 'release')
    gamepad.connected = state.focus = state.ready = true
    browserDocument.hidden = state.dialog = false
    sampleGamepad()
    send()
    for (const key of ['driveMode', 'laser', 'launcher']) button(key, 0)
    gamepad.axes[AXIS.rightY] = 1
    sampleGamepad()
    send()
    assert.deepEqual(
      sentMessages.map((p) => p.type),
      ['gamepad', 'release'],
    )
    gamepad.axes[AXIS.rightY] = 0
    sampleGamepad()
    send()
    assert.equal(sentMessages.at(-1).data.laser_enable, false)
    assert.equal(sentMessages.at(-1).data.launcher_enable, false)
    assert.equal(sentMessages.at(-1).data.drive_mode_toggle, false)
    button('driveMode', 1)
    sampleGamepad()
    send()
    assert.equal(sentMessages.at(-1).data.drive_mode_toggle, true)
  })
}

test('非标准映射和初次接入时按住的键均不会触发控制', (t) => {
  const { sampleGamepad, send, gamepad, localGamepad, sentMessages, button } =
    simulateGamepadSession(t)
  gamepad.mapping = ''
  button('driveMode', 1)
  sampleGamepad()
  send()
  assert.equal(localGamepad.standard, false)
  gamepad.mapping = 'standard'
  sampleGamepad()
  send()
  assert.deepEqual(localGamepad.pressed, [])
  assert.equal(sentMessages.length, 0)
  button('driveMode', 0)
  sampleGamepad()
  send()
  assert.equal(sentMessages[0].data.drive_mode_toggle, false)
})
