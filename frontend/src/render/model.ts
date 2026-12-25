// V23 设备 SVG 绘制器。RobotPanel 在挂载时传入容器和底盘类型，之后只更新运动、姿态和灯光。
// 所有几何尺寸均为模型或 SVG 坐标单位。轮速来自设备反馈，此处不做底盘控制或真实电机映射。
import type { ControlState, ChassisType, DeviceState } from '@/types'
import { compassKeys } from '@/types'
import { lampColor } from '@/services/colors'

// Point 表示三维点，Pair 表示平面坐标，PointTransform 将局部坐标换到上一级坐标系。
type Point = [number, number, number]
type Pair = [number, number]
type PointTransform = (p: Point) => Point
// 轮位、当前 RPM 及标签节点。生成整车 SVG 后才绑定读数、引线和数字元素。
type WheelRenderState = {
  id: string
  x: number
  y: number
  rpm: number
  labelY: number
  readout: SVGElement
  lead: SVGElement
  number: Element
}
// pan、tilt 为相对角（°），led、ir 为反馈亮度百分比。
type CameraRenderState = {
  pan: number
  tilt: number
  led: number
  ir: number
  // 仅来自浏览器本地的视觉状态，不代表硬件反馈。
  laserActive: boolean
  launcherStartedAt: number | null
}
// 正转速加正号，零和负数直接显示。
const formatSignedRpm = (n: number) => {
  if (n > 0) return '+' + n
  return String(n)
}
// 根据后端动作键区分原地自转与普通转向。
const isSpinAction = (key: string) => key === 'spinLeft' || key === 'spinRight'
// ==================== V23 投影与几何图元 ====================
// 模型沿用原型的局部坐标，车头朝 −Y，Z 向上。画面右侧对应车身左轮，不能按屏幕左右分配轮速。
// 将角度转为三角函数使用的弧度。
const rad = (angle: number) => (angle * Math.PI) / 180
// 固定观察方位 24°、仰角 38°，预先缓存投影和深度计算重复使用的三角值。
const az = rad(24),
  el = rad(38)
const ca = Math.cos(az),
  sa = Math.sin(az),
  ce = Math.cos(el),
  se = Math.sin(el)
// 正交投影到 300×250 的 viewBox。模型原点落在 (150,158)，高度增加时画面坐标向上。
const projectPoint = ([x, y, z]: Point): Pair => [
  150 + ca * x + sa * y,
  158 + se * (sa * x - ca * y) - ce * z,
]
// 沿视线比较点的前后关系，决定可见侧面和遮挡顺序。
const depth = ([x, y, z]: Point) => ce * (sa * x - ca * y) + se * z
// 把投影点格式化为保留两位小数的 SVG 坐标对。
const pt = (p: Point) =>
  projectPoint(p)
    .map((v) => v.toFixed(2))
    .join(',')
// 将三维折线投影为带样式类的 polyline。
const line = (points: Point[], cls = 'detail3d') =>
  `<polyline class="${cls}" points="${points.map(pt).join(' ')}"/>`
// 将封闭轮廓投影为指定填色和描边样式的多边形。
const poly = (points: Point[], fill: string, cls = 'outline3d') =>
  `<polygon class="${cls}" fill="${fill}" points="${points.map(pt).join(' ')}"/>`
// 已处于模型坐标系的点无需额外变换。
const identity = (p: Point) => p
// 按弧度区间等分为 n 段，返回包含两端点的圆弧采样。
const arc = (r: number, start: number, end: number, n: number): Pair[] =>
  Array.from({ length: n + 1 }, (_, i) => {
    const a = start + ((end - start) * i) / n
    return [r * Math.cos(a), r * Math.sin(a)]
  })
// 按半宽、半高和切角长度生成八点矩形轮廓。
const chamfer = (w: number, h: number, c: number): Pair[] => [
  [-w + c, -h],
  [w - c, -h],
  [w, -h + c],
  [w, h - c],
  [w - c, h],
  [-w + c, h],
  [-w, h - c],
  [-w, -h + c],
]

// 沿局部 Z 轴拉伸切角轮廓，仅绘制可见侧面。
// shape 为局部轮廓，z0、z1 为两端高度，t 负责定位。返回可拼接的面片 SVG。
function plate(
  shape: Pair[],
  z0: number,
  z1: number,
  t: PointTransform = identity,
  colors = ['#46515d', '#303944', '#222a33'],
) {
  // 将同一轮廓分别放到两端平面。
  const face = (z: number) => shape.map(([x, y]) => t([x, y, z]))
  const low = face(z0),
    high = face(z1)
  // 通过方向向量的深度增量判断面法线是否朝向观察者。
  const d = (x: number, y: number, z: number) => depth(t([x, y, z])) - depth(t([0, 0, 0]))
  let svg = ''
  shape.forEach(([x, y], i) => {
    const j = (i + 1) % shape.length,
      dx = shape[j]![0] - x,
      dy = shape[j]![1] - y
    if (d(dy, -dx, 0) > 0.001) {
      let sideColor = colors[2]!
      if (Math.abs(dx) > Math.abs(dy)) sideColor = colors[1]!
      svg += poly([low[i]!, low[j]!, high[j]!, high[i]!], sideColor)
    }
  })
  if (d(0, 0, 1) > 0) return svg + poly(high, colors[0]!)
  return svg + poly(low, colors[0]!)
}

// 圆柱仅保留外轮廓和端面，不描三角网格。
// 由轴向变换 t 确定近端和可见半圆，再拼接侧壁与近端盖。
function cylinder(
  r: number,
  z0: number,
  z1: number,
  t: PointTransform,
  side: string,
  cap: string,
  cls = 'outline3d',
) {
  const origin = depth(t([0, 0, 0]))
  const angle = Math.atan2(depth(t([0, 1, 0])) - origin, depth(t([1, 0, 0])) - origin)
  let near = z0
  if (depth(t([0, 0, 1])) >= origin) near = z1
  let far = z1
  if (near === z1) far = z0
  const edge = arc(r, angle - Math.PI / 2, angle + Math.PI / 2, 18)
  // 把可见半圆放到给定轴向位置，组成侧壁的一条边。
  const rim = (z: number) => edge.map(([x, y]) => t([x, y, z]))
  const wall = poly([...rim(far), ...rim(near).reverse()], side, cls)
  return (
    wall +
    poly(
      arc(r, 0, 2 * Math.PI, 36).map(([x, y]) => t([x, y, near])),
      cap,
      cls,
    )
  )
}

// ==================== 地面方向与动作提示 ====================
// 以车头为 0°，顺时针为正。不同方向沿车身外缘取点，绕开顶部云台和轮胎。
// 每隔 22.5° 记录一个屏幕锚点，三列依次为横坐标、纵坐标和图标旋转角。
const perimeter = [
  [105, 223, 119],
  [70, 206, 143],
  [30, 160, 164],
  [30, 141, 181],
  [35, 116, 195],
  [49, 81, 211],
  [80, 39, 233],
  [132, 18, 262],
  [222, 29, 299],
  [235, 66, 320],
  [260, 82, 342],
  [268, 118, 359],
  [266, 151, 375],
  [252, 181, 394],
  [216, 222, 415],
  [155, 229, 450],
]
// 把负数也折回 [0,m)，供角度与滚动相位循环使用。
const mod = (v: number, m: number) => ((v % m) + m) % m
// 在相邻锚点间插值，返回 [横坐标, 纵坐标, 旋转角度, 缩放倍数]。
function arrowPose(degrees: number) {
  const t = mod(degrees, 360) / 22.5,
    i = Math.floor(t),
    a = perimeter[i]!,
    b = perimeter[i + 1] || [105, 223, 479]
  const pose = a.map((v, k) => v + (b[k]! - v) * (t - i))
  // 顶部可用高度较小，经过机身最高点时平滑收窄。
  const size = [1, 0.86, 0.94, 1, 1, 0.94, 1, 0.69, 1, 0.91, 1, 1, 1, 0.92, 0.91, 0.84, 1]
  pose.push(size[i]! + (size[i + 1]! - size[i]!) * (t - i))
  if (i === 1) {
    pose[0]! -= 6 * Math.sin(Math.PI * (t - i))
    pose[3]! -= 0.11 * Math.sin(Math.PI * (t - i))
  }
  if (i === 13) pose[3]! -= 0.12 * Math.sin(Math.PI * (t - i))
  if (i === 7) pose[1]! -= 2 * Math.sin(Math.PI * (t - i))
  if (i === 14) pose[1]! += 1 * Math.sin(Math.PI * (t - i))
  return pose
}
// 生成三枚错时闪动的方向标，curve 控制两侧偏移与弯曲。
function chevrons(curve = 0) {
  return [-1, 0, 1]
    .map((i) => {
      const bend = curve * 0.88 * i * i,
        angle = curve * i * 8
      return `<path class="chevron20" style="animation-delay:${(i + 1) * 0.16}s" transform="translate(${12 * i} ${bend}) rotate(${angle})" d="M-6 -15 3 0 -6 15 1 15 10 0 1 -15Z"/>`
    })
    .join('')
}
// 将箭头姿态数组格式化为 SVG 的平移、旋转和缩放属性。
function arrowTransform([x, y, a, size = 1]: number[]) {
  return 'translate(' + x + ' ' + y + ') rotate(' + a + ') scale(' + size + ')'
}
// 用沿路径的距离和法向偏移来绘制 V 形箭头。弯道内、外侧的间距随曲率变化。
// count 和 spacing 决定排列密度，project 映射路径点，widthAt 按行进比例控制宽度。
function flowMarks(
  count: number,
  spacing: number,
  project: (s: number, v: number) => Pair,
  widthAt: (f: number) => number,
) {
  let svg = ''
  for (let i = 0; i < count; i++) {
    const f = i / (count - 1),
      width = widthAt(f),
      s = i * spacing
    // 把单枚箭头的纵向偏移与相对半宽投影为路径顶点。
    const point = (delta: number, v: number) => {
      const [x, y] = project(s + delta * spacing, v * width)
      return x.toFixed(2) + ' ' + y.toFixed(2)
    }
    const p = [
      point(-0.47, -1),
      point(0.23, 0),
      point(-0.47, 1),
      point(0.06, 1),
      point(0.76, 0),
      point(0.06, -1),
    ]
    // 负延时使各枚箭头一开始就处于不同动画阶段，与 CSS 的 chase22 配合。
    const delay = ((i - 1 - count) * 0.148).toFixed(3)
    svg +=
      '<path class="chevron20 flowMark" style="--delay:' +
      delay +
      's;--shade:' +
      (0.38 + 0.62 * f).toFixed(2) +
      '" d="M' +
      p.join('L') +
      'Z"/>'
  }
  return '<g class="flowMarks" style="--period:' + (count * 0.148).toFixed(3) + 's">' + svg + '</g>'
}
// 箭头与底盘共用投影。车头沿 -Y，前沿沿 X，车体按绘制时的比例缩放。
function groundPoint(x: number, y: number): Pair {
  return projectPoint([x, y, 0]).map((v) => 5.25 + 0.965 * v) as Pair
}
// 车头朝向与轮轴朝向是投影后的平面角，单位为弧度。
const noseHeading = Math.atan2(se * ca, -sa)
const axleHeading = Math.atan2(se * sa, ca)
// 生成前后两条反向流动的弧线，以 right 选择旋转方向。
function spinMarks(right: boolean) {
  // 将两排箭头的中点放在同一条车身纵轴上。后排沿该轴退到云台轮廓以外。
  let sense = -1
  if (right) sense = 1
  return [-1, 1]
    .map((end) => {
      let distance = 206
      let step = 11.6
      let arrowWidth = 10.5
      if (end < 0) {
        distance = 125
        step = 12.6
        arrowWidth = 11.4
      }
      const [cx, cy] = groundPoint(0, end * distance)
      const radius = 129
      const tx = Math.cos(axleHeading),
        ty = Math.sin(axleHeading)
      return flowMarks(
        6,
        step,
        (s, v) => {
          const angle = (s - 2.645 * step) / radius
          const r = radius - sense * v
          const along = end * sense * r * Math.sin(angle)
          const across = end * (radius - r * Math.cos(angle))
          return [cx + tx * along - ty * across, cy + ty * along + tx * across]
        },
        () => arrowWidth,
      )
    })
    .join('')
}
// 生成左转或右转路径，由直线、圆弧和切向延长段组成。
function turningMarks(left: boolean) {
  // 从前沿中点沿车头方向出发，圆角两端分别与纵轴和前沿相切。
  const [x, y] = groundPoint(0, -80)
  const start = noseHeading
  let exit = axleHeading
  if (!left) exit += Math.PI
  const straight = 12.4,
    arcLen = 27.5,
    step = 10
  const k = (exit - start) / arcLen
  return flowMarks(
    7,
    step,
    (s, v) => {
      const run = Math.min(s, straight),
        bend = Math.max(0, Math.min(arcLen, s - straight))
      const a = start + bend * k,
        tail = Math.max(0, s - straight - arcLen)
      return [
        x +
          run * Math.cos(start) +
          (Math.sin(a) - Math.sin(start)) / k +
          tail * Math.cos(a) -
          v * Math.sin(a),
        y +
          run * Math.sin(start) +
          (Math.cos(start) - Math.cos(a)) / k +
          tail * Math.sin(a) +
          v * Math.cos(a),
      ]
    },
    (f) => 8.1 + 1.1 * f,
  )
}
// 根据动作键选择空图层、弯道、自转或平移箭头。连续角度由 update 再行定位。
function renderMotionArrows(key: string) {
  if (key === 'stop') return ''
  if (isSpinAction(key) || key === 'left' || key === 'right') {
    let motionMarks: string
    if (isSpinAction(key)) motionMarks = spinMarks(key === 'spinRight')
    else motionMarks = turningMarks(key === 'left')
    return `<g class="direction20" aria-hidden="true">${motionMarks}</g>`
  }
  const pose = arrowPose(compassKeys.indexOf(key) * 45)
  return `<g id="travelArrow" class="direction20" aria-hidden="true" transform="${arrowTransform(pose)}">${chevrons()}</g>`
}
// ==================== 车模实例与轮组动画 ====================
// 每个 svg 容器建立一份独立的相位和节点缓存。返回 camera、update 和 dispose 供组件管理。
export function createModel(svg: SVGSVGElement, type: ChassisType) {
  // 仅在本车模内部查找已创建的 SVG 子节点。
  const $ = (id: string) => svg.querySelector<SVGElement>('#' + id)!
  // 只更新胎纹、滚子和轮毂上的标记。慢放一圈，让小尺寸下也能看清转向。
  // 按视觉轮位 ID 保存相位（弧度），同一轮上的多个动态路径使用同一相位。
  const wheelPhases = Object.create(null)
  // 每项关联所属轮位、路径生成函数和插入 SVG 后取得的 DOM 节点。
  const animatedPaths: {
    id: string
    wheel: WheelRenderState
    render: () => string
    node?: SVGElement
  }[] = []
  let animationFrameId = 0,
    lastFrame: number | null = null
  const tau = 2 * Math.PI
  const visibleStart = Math.atan2(-ce * ca, se) - Math.PI / 2
  // 把一组空间点拼成移动到起点后连续连线的路径数据。
  const pathOf = (ps: Point[]) => 'M' + ps.map(pt).join('L')
  // 注册随轮位相位变化的几何函数，返回初始路径标签，后续仅更新 d 属性。
  function motionPath(wheel: WheelRenderState, cls: string, geometry: (phase: number) => string) {
    const id = 'rolling' + animatedPaths.length
    // 每次重绘都读取同一轮位的最新相位，停转后保留最后位置。
    const render = () => geometry(wheelPhases[wheel.id] || 0)
    animatedPaths.push({ id, wheel, render })
    return `<path id="${id}" class="${cls}" d="${render()}"/>`
  }
  // 动画帧回调接收浏览器时间戳（毫秒）。几何更新上限约 32 Hz，单步最多计入 80 ms。
  function animateWheels(frameTimeMs: number) {
    animationFrameId = 0
    if (document.hidden) return
    if (lastFrame === null) lastFrame = frameTimeMs
    const dt = frameTimeMs - lastFrame
    if (dt >= 1000 / 32) {
      lastFrame = frameTimeMs
      const elapsed = Math.min(dt, 80) / 1000
      for (const wheel of visibleWheels) {
        // 转速换算为相位时除以 300，按实际转速的五分之一慢放。负号匹配观察方向，双圈周期兼容 1.5 倍轮毂。
        wheelPhases[wheel.id] = mod((wheelPhases[wheel.id] || 0) - (wheel.rpm * tau * elapsed) / 300, 2 * tau)
      }
      for (const part of animatedPaths) if (part.wheel.rpm) part.node!.setAttribute('d', part.render())
    }
    animationFrameId = requestAnimationFrame(animateWheels)
  }
  // 根据可见性和非零 RPM 启停唯一动画帧，重新开始时不累计后台停留时间。
  function syncWheelAnimation() {
    if (animationFrameId) cancelAnimationFrame(animationFrameId)
    animationFrameId = 0
    lastFrame = null
    if (!document.hidden && visibleWheels.some((wheel) => wheel.rpm))
      animationFrameId = requestAnimationFrame(animateWheels)
  }
  document.addEventListener('visibilitychange', syncWheelAnimation)
  let visibleWheels: WheelRenderState[] = []
  // 在指定轮轴端面绘制三组轮毂标记，ratio 调整相对履带相位的转速。
  function hubMark(wheel: WheelRenderState, axis: PointTransform, r: number, k: number, ratio = 1) {
    return motionPath(wheel, 'hub-mark', (phase) => {
      const angle = phase * ratio
      // 按半径和相位取端面上的点，再通过轴向变换定位。
      const p = (radius: number, a: number) => axis([radius * Math.sin(a), radius * Math.cos(a), k])
      return [0, tau / 3, (2 * tau) / 3]
        .map((offset) => pathOf([p(r * 0.58, angle + offset), p(r * 0.88, angle + offset + 0.15)]))
        .join('')
    })
  }
  // 生成单个橡胶轮或麦克纳姆轮。i 是视觉轮位索引，用于确定对角滚子的倾斜方向。
  function drawWheel(wheel: WheelRenderState, i: number, mecanum: boolean) {
    const radius = 26,
      half = 12,
      // 把轮面上的点及轴向偏移换到当前轮心所在的车体坐标。
      axis: PointTransform = ([u, v, k]) => [wheel.x + k, wheel.y + u, radius + v]
    let wheelSvg = cylinder(radius, -half, half, axis, '#29313a', '#20272f')
    // 麦轮 14 组斜滚子，橡胶轮 18 组胎纹。间距以弧度计。
    let pitch = tau / 18
    let markClass = 'tread-mark'
    const roller: Pair[] = [
      [-11, -0.03],
      [-8, -0.115],
      [6, -0.12],
      [11, -0.06],
      [11, 0.03],
      [8, 0.115],
      [-6, 0.12],
      [-11, 0.06],
    ]
    const grooves: Pair[] = [
      [-10, 0],
      [-3, 0.08],
      [3, 0.08],
      [10, 0],
    ]
    let motionMarks = grooves
    if (mecanum) {
      pitch = tau / 14
      markClass = 'roller moving-roller'
      let skew = -0.32
      if (i === 1 || i === 2) skew = 0.32
      motionMarks = roller.map(([k, a]) => [k, a + (skew * k) / 22])
    }
    const offsets = motionMarks.map((m) => m[1])
    const minOffset = Math.min(...offsets),
      maxOffset = Math.max(...offsets)
    // 滚动时仅生成朝向观察者的半圈纹理，并把跨边界的顶点裁到可见范围。
    wheelSvg += motionPath(wheel, markClass, (phase) => {
      let d = ''
      for (
        let a = visibleStart + mod(phase, pitch) - pitch;
        a < visibleStart + Math.PI + 0.3;
        a += pitch
      ) {
        if (a + maxOffset <= visibleStart || a + minOffset >= visibleStart + Math.PI) continue
        const points = motionMarks.map(([k, delta]) => {
          const u = Math.max(visibleStart, Math.min(visibleStart + Math.PI, a + delta))
          return axis([radius * Math.sin(u), radius * Math.cos(u), k])
        })
        d += pathOf(points)
        if (mecanum) d += 'Z'
      }
      return d
    })
    if (wheel.x > 0) {
      wheelSvg += cylinder(16, 12, 13, axis, '#242d36', '#414e5b', 'rim-edge')
      wheelSvg += hubMark(wheel, axis, 16, 13)
      wheelSvg += cylinder(9, 13, 14, axis, '#293540', '#202831', 'rim-edge')
      wheelSvg += cylinder(4, 14, 15, axis, '#36414c', '#7b8b98', 'no-edge')
    }
    return wheelSvg
  }

  // 生成一侧履带的外轮廓、连续纹理及可见轮毂。两侧各自接收一个有符号 RPM。
  function drawTrack(wheel: WheelRenderState) {
    const x = wheel.x,
      // 履带局部纵向与高度坐标平移到当前侧。
      axis: PointTransform = ([u, v, k]) => [x + k, u, 22 + v]
    // 按角度范围采样端部圆弧，并移到指定的纵向中心。
    const edge = (u: number, a: number, b: number, n: number): Pair[] =>
      arc(22, rad(a), rad(b), n).map(([y, z]) => [u + y, z])
    const outline = [...edge(-56, 90, 270, 18), ...edge(56, -90, 90, 18)]
    const wrap = [...edge(-56, 230, 90, 14), ...edge(56, 90, 50, 4)]
    // 将履带平面轮廓放到指定侧面。
    const side = (points: Pair[], k: number) => points.map(([u, v]) => axis([u, v, k]))
    let trackSvg = poly([...side(wrap, -13), ...side(wrap, 13).reverse()], '#323d48')
    trackSvg += poly(side(outline, 13), '#1e262e')
    // 按表面弧长等距排布，直线与两端圆弧共用一个相位。
    const pitch = (tau * 22) / 15
    trackSvg += motionPath(wheel, 'tread-mark', (phase) => {
      let d = ''
      for (let q = mod(phase * 22, pitch) - 6 * pitch; q <= 112 + 22 * rad(40); q += pitch) {
        if (q < -22 * rad(140)) continue
        let a = 0
        if (q < 0) a = q / 22
        else if (q > 112) a = (q - 112) / 22
        const y = Math.max(-56, Math.min(56, q - 56)) + 22 * Math.sin(a)
        const z = 22 * Math.cos(a)
        d += pathOf([axis([y, z, -12]), axis([y, z, 12])])
      }
      return d
    })
    if (x > 0) {
      for (const y of [-55, -27, 0, 27, 55]) {
        let r = 10
        if (Math.abs(y) > 40) r = 15
        // 按轮径调整轮心高度，使大小轮底部保持对齐。
        const hub: PointTransform = ([u, v, k]) => axis([y + u, v + r - 15, k])
        trackSvg += cylinder(r, 13, 14, hub, '#20272f', '#404c58', 'rim-edge')
        if (r === 15) trackSvg += hubMark(wheel, hub, r, 14, 1.5)
        trackSvg += cylinder(r * 0.43, 14, 15, hub, '#222931', '#202730', 'rim-edge')
      }
    }
    return trackSvg
  }

  // 生成三种底盘共用的静态甲板、灯饰和散热槽，位于远侧与近侧轮组之间。
  function drawDeck() {
    let deckSvg = plate(chamfer(42, 74, 10), 10, 33, identity, ['#39434f', '#28313b', '#212933'])
    deckSvg += plate(chamfer(45, 77, 11), 33, 41)
    deckSvg += poly(
      chamfer(38, 69, 10).map(([x, y]) => [x, y, 41.2]),
      '#35404b',
      'rim-edge',
    )
    for (const side of [-1, 1]) {
      const x = side * 33
      deckSvg += line([
        [x, -51, 42],
        [x, -36, 42],
        [side * 29, -30, 42],
        [side * 29, 32, 42],
        [x, 38, 42],
        [x, 54, 42],
      ])
      deckSvg += line(
        [
          [side * 18, -74.2, 25],
          [side * 29, -74.2, 25],
        ],
        'deck-light',
      )
    }
    for (const y of [-56, -49, -42])
      deckSvg += line(
        [
          [-16, y, 42],
          [16, y, 42],
        ],
        'vent',
      )
    deckSvg += poly(
      [
        [-13, -74.2, 29],
        [13, -74.2, 29],
        [9, -74.2, 18],
        [-9, -74.2, 18],
      ],
      '#18212a',
      'rim-edge',
    )
    return deckSvg
  }

  // ==================== 云台和照明 ====================
  // 用 Pinia 已换算的相对姿态绘制底座、支架、外壳与镜头。AngleScale 读取同一姿态，勿在此再乘齿比。
  function renderGimbal(state: CameraRenderState) {
    const { pan, tilt, led, ir, laserActive, launcherStartedAt } = state
    // PAN 右转为正，当前视角下模型的 +X 指向车身左侧，仅在绘制时反转水平角。
    const a = rad(-pan),
      b = rad(tilt)
    // 底座绕竖直轴水平旋转，再抬到甲板高度。
    const yaw: PointTransform = ([x, y, z]) => [
      x * Math.cos(a) - y * Math.sin(a),
      x * Math.sin(a) + y * Math.cos(a) + 5,
      z + 42,
    ]
    // 机头先在局部坐标中俯仰，再叠加底座的水平角。
    const head: PointTransform = ([x, y, z]) =>
      yaw([x, y * Math.cos(b) + z * Math.sin(b), z * Math.cos(b) - y * Math.sin(b) + 55])
    // 把灯板和镜头上的点放到机头正面。
    const front: PointTransform = ([x, z, k]) => head([x, -37 - k, z + 4])
    // 将外壳截面沿机头横向拉伸。
    const section: PointTransform = ([u, v, k]) => head([k, u, v])
    // 支架只跟随水平旋转，不跟随机头俯仰。
    const support: PointTransform = ([u, v, k]) => yaw([k, u, v])
    // near 选择可见侧，facing 决定前面板相对机壳的绘制顺序。
    let near = -1
    if (depth(yaw([1, 0, 0])) > depth(yaw([-1, 0, 0]))) near = 1
    const facing = depth(front([0, 0, 1])) - depth(front([0, 0, 0]))

    let mountSvg = cylinder(29, 0, 5, yaw, '#242d37', '#55616d')
    mountSvg += cylinder(25, 5, 9, yaw, '#303b47', '#2c3640', 'rim-edge')
    const neck: Pair[] = [
      [-21, 9],
      [13, 9],
      [21, 18],
      [25, 40],
      [5, 40],
      [-21, 14],
    ]
    mountSvg += plate(neck, -18, 18, support, ['#34404e', '#444f5b', '#3b4754'])
    for (const y of [-11, -4, 3])
      mountSvg += line(
        (
          [
            [18 * near, y, 12],
            [18 * near, y + 10, 25],
          ] as Point[]
        ).map(yaw),
        'slot15',
      )
    mountSvg += line(
      (
        [
          [-11, -16, 19],
          [0, -8, 27],
          [11, -16, 19],
        ] as Point[]
      ).map(yaw),
      'detail3d',
    )
    // 侧壳与横向散热筋
    const body: Pair[] = [
      [-28, -21],
      [33, -21],
      [39, -13],
      [39, 10],
      [31, 17],
      [-19, 17],
      [-28, 9],
    ]
    let shell = plate(body, -30, 30, section, ['#3b4754', '#35414d', '#2e3946'])
    const sideVisible = Math.abs(depth(yaw([1, 0, 0])) - depth(yaw([0, 0, 0]))) > 0.065
    const x = near * 30.2
    if (sideVisible) {
      for (const z of [-13, -8, -3]) {
        shell += line(
          (
            [
              [x, -24, z],
              [x, 32, z],
            ] as Point[]
          ).map(head),
          'slot15',
        )
        shell += line(
          (
            [
              [x, -24, z + 1],
              [x, 32, z + 1],
            ] as Point[]
          ).map(head),
          'edge15',
        )
      }
      shell += line(
        (
          [
            [x, -21, 3],
            [x, -16, 11],
            [x, 27, 11],
            [x, 34, 5],
          ] as Point[]
        ).map(head),
        'edge15',
      )
    }
    if (facing > 0) {
      for (const sign of [-1, 1])
        for (const z of [-13, -8, -3])
          shell += line(
            (
              [
                [sign * 21, -28, z],
                [sign * 29, -28, z],
              ] as Point[]
            ).map(head),
            'edge15',
          )
    }
    // 绘制面板及手柄触发的本地预览。
    function statusBlock() {
      // 将状态块的局部点变换到机头下方。
      const box: PointTransform = ([u, v, k]) => head([u, -28 - k, v - 16])
      let panelSvg = plate(chamfer(10.5, 7.5, 2.5), 0, 26, box, ['#364451', '#44515d', '#303a46'])
      if (sideVisible)
        for (let j = 0; j < 4; j++)
          panelSvg += line(
            (
              [
                [near * 10.6, -4, 4 + j * 5],
                [near * 10.6, 4, 8 + j * 5],
              ] as Point[]
            ).map(box),
            'slot15',
          )
      if (facing > 0.03) {
        panelSvg += poly(
          arc(5, 0, tau, 24).map(([u, v]) => box([u, v + 2, 26.2])),
          '#10171e',
          'rim-edge',
        )
        let statusColor = '#1b232b'
        if (laserActive) statusColor = '#ff5a59'
        panelSvg += poly(
          arc(2, 0, tau, 16).map(([u, v]) => box([u, v - 4.6, 26.3])),
          statusColor,
          'status-bezel',
        )
      }
      if (!laserActive && launcherStartedAt === null) return panelSvg

      // 原型光效仅绘制在 SVG 内，按面板投影旋转，避免覆盖两侧转速文字。
      const [x0, y0] = projectPoint(box([0, 0, 0]))
      const [x1, y1] = projectPoint(box([0, 0, 26]))
      const theta = Math.atan2(y1 - y0, x1 - x0)
      // 将光效的局部起点投影到模型坐标。
      function orient([x, y]: Pair) {
        return `translate(${x} ${y}) rotate(${(theta * 180) / Math.PI})`
      }
      // 计算当前方向到画框内边缘的距离，平行方向不限制长度。
      function edgeDistance(position: number, direction: number, size: number) {
        if (Math.abs(direction) < 1e-6) return Infinity
        if (direction < 0) return (7 - position) / direction
        return (size - 7 - position) / direction
      }

      let effectSvg = ''
      if (laserActive) {
        const dot = projectPoint(box([0, -4.6, 26.3]))
        const dx = Math.cos(theta)
        const dy = Math.sin(theta)
        let length = Math.min(87, edgeDistance(dot[0], dx, 300), edgeDistance(dot[1], dy, 250))
        if (Math.abs(dx) >= 0.001) {
          let labelEdge = 245
          if (dx < 0) labelEdge = 55
          const edge = (labelEdge - dot[0]) / dx
          const startY = dot[1] + edge * dy
          const endY = dot[1] + length * dy
          for (const wheel of wheels) {
            if (edge >= length || (dx < 0) !== (wheel.x < 0)) continue
            if (Math.min(startY, endY) < wheel.labelY + 12 && Math.max(startY, endY) > wheel.labelY - 25) {
              length = Math.max(0, edge)
              break
            }
          }
        }
        effectSvg += `<g class="light-line" transform="${orient(dot)}">
            <defs><linearGradient id="lineFade" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="${length}" y2="0">
              <stop stop-color="#ff8181"/><stop offset=".09" stop-color="#ff484a"/>
              <stop offset=".76" stop-color="#ff373f"/><stop offset="1" stop-color="#ff363c" stop-opacity="0"/>
            </linearGradient></defs>
            <path d="M0 0H${length}" stroke="url(#lineFade)" stroke-width="1.12" vector-effect="non-scaling-stroke"/>
            <circle r="1.65" fill="#ff5758"/><circle r=".77" fill="#fff2ee"/>
          </g>`
      }
      if (launcherStartedAt !== null) {
        // 姿态或灯光变化会重绘 SVG，按已过时间续播同一帧动画。
        const age = Math.max(0, performance.now() - launcherStartedAt)
        effectSvg += `<g transform="${orient(projectPoint(box([0,2,26.2])))}" class="jet-fx" style="--elapsed:-${age.toFixed(1)}ms">
            <defs>
              <radialGradient id="amberBloom"><stop stop-color="#ffdc8b" stop-opacity=".78"/><stop offset=".45" stop-color="#ff9228" stop-opacity=".34"/><stop offset="1" stop-color="#ff691d" stop-opacity="0"/></radialGradient>
              <linearGradient id="amberTongue"><stop stop-color="#ffdc7a"/><stop offset=".36" stop-color="#ffa32b"/><stop offset=".82" stop-color="#ff6018"/><stop offset="1" stop-color="#ff4213" stop-opacity=".16"/></linearGradient>
              <linearGradient id="hotCenter"><stop stop-color="#fff"/><stop offset=".5" stop-color="#fff9c5"/><stop offset="1" stop-color="#ffd569" stop-opacity=".15"/></linearGradient>
            </defs>
            <g class="jet-bloom"><ellipse cx="10" cy="0" rx="25" ry="18" fill="url(#amberBloom)"/></g>
            <g class="jet-body">
              <path fill="url(#amberTongue)" d="M0 -2.6 Q6 -3 18 -11 L14 -6.1 Q20 -6 30 -8 L21 -3 Q33 -3 48 -.5 Q33 .2 25 3 L33 6.2 Q21 5.2 16 4 L21 10 Q9 7 4 3 L0 2.5Z"/>
              <path fill="#ffbf43" d="M0 -2 L16 -7 11 -3 27 -4 21 -1 39 -.3 21 1.5 24 4 13 3 17 6 0 2Z"/>
              <path fill="url(#hotCenter)" d="M0 -2 Q7 -1.6 12 -4 L10 -2 31 -.2 15 1.7 17 3.7 Q6 1.6 0 2Z"/>
              <circle r="3" fill="#fff9d9"/>
            </g>
            <g class="jet-sparks" fill="none" stroke-linecap="round" stroke-width="1.18">
              <path d="M18 -9l6 -3 M30 4l4 1 M24 10l3 1.8" stroke="#ffc473"/>
              <path d="M34 -5l6 -1 M38 2l3 .2 M15 11l2.5 2" stroke="#ff963f"/>
            </g>
          </g>`
      }
      if (facing > 0) return panelSvg + effectSvg
      return effectSvg + panelSvg
    }
    // 方形面板，四边各三颗灯，上下为白光，左右为红外状态示意。
    function cameraFace() {
      let cameraSvg = plate(chamfer(18, 13, 1.8), -9, 0, front, ['#1e2832', '#475562', '#35434f'])
      if (facing <= 0.045) return cameraSvg
      cameraSvg += poly(
        chamfer(15.8, 12, 1.2).map(([u, v]) => front([u, v, 0.2])),
        '#151d25',
        'rim-edge',
      )
      cameraSvg += cylinder(8.2, 0.3, 2, front, '#22313c', '#475563', 'rim-edge')
      cameraSvg += cylinder(7, 2, 2.6, front, '#2b3946', '#0d1a25', 'lens')
      cameraSvg += cylinder(4.3, 2.6, 2.9, front, '#263a48', '#365769', 'lens-inner')
      cameraSvg += poly(
        arc(1.5, 0, tau, 12).map(([u, v]) => front([u - 1.9, v + 1.9, 3])),
        '#c5edf5',
        'no-edge',
      )
      // 六颗灯的光斑从面板出发，沿镜头正前方展开，随姿态一起移动。
      // 按后端互斥亮度选择色调并归一化。双零时跳过散射，灯珠仍保留熄灭外观。
      const intensity = (ir || led) / 100
      let scatter = ''
      if (intensity > 0) {
        let tint = '#ffe4ac'
        let glow = '#fff9d7'
        if (ir) {
          tint = '#ff465b'
          glow = '#ff8d88'
        }
        const [cx, cy] = projectPoint(front([0, 0, 1])),
          [ex, ey] = projectPoint(front([0, 0, 101]))
        const dir = (Math.atan2(ey - cy, ex - cx) * 180) / Math.PI
        // 用镜头轴的投影长度缩放光束，并通过亮度控制延伸距离和透明度。
        const length = ((60 + intensity * 115) * Math.hypot(ex - cx, ey - cy)) / 100
        scatter = `<defs>
        <linearGradient id="lightFall"><stop stop-color="${tint}" stop-opacity=".95"/><stop offset=".35" stop-color="${tint}" stop-opacity=".45"/><stop offset="1" stop-color="${tint}" stop-opacity="0"/></linearGradient>
        <radialGradient id="lightGlow"><stop stop-color="${glow}"/><stop offset=".32" stop-color="${tint}" stop-opacity=".58"/><stop offset="1" stop-color="${tint}" stop-opacity="0"/></radialGradient>
        <filter id="mist" x="-50%" y="-100%" width="210%" height="300%"><feGaussianBlur stdDeviation="2.3"/></filter>
        </defs><g pointer-events="none" style="mix-blend-mode:screen" opacity="${intensity ** 0.72}">`
        for (const side of [-1, 1]) {
          let source: Point = [0, side * 10.3, 1]
          let spread = side
          if (ir) {
            source = [side * 12.5, 0, 1]
            spread = -side
          }
          const [x, y] = projectPoint(front(source))
          scatter += `<g transform="translate(${x} ${y}) rotate(${dir + spread * 6})">
          <ellipse rx="20" ry="18" fill="url(#lightGlow)" opacity=".76"/>
          <g filter="url(#mist)" fill="url(#lightFall)">
            <path d="M0 -6 L${length} -40 V40 L0 6Z" opacity=".5"/>
            <path d="M0 -3 L${length * 0.9} -12 V12 L0 3Z" opacity=".34"/>
          </g></g>`
        }
        scatter += '</g>'
      }
      // 在给定面板坐标绘制一颗灯珠及光晕，颜色与 LightPanel 滑块共用 lampColor。
      const lamp = (x: number, z: number, id: string) => {
        let brightness = ir
        let coreColor = '#ffdad3'
        if (id === 'led') {
          brightness = led
          coreColor = '#fff'
        }
        const t = brightness / 100
        const color = lampColor(id, t)
        // 将切角小方块放到灯板上，分别绘制灯体和亮芯。
        const bulb = (size: number, fill: string) =>
          poly(
            chamfer(size, size, 0.4).map(([u, v]) => front([u + x, v + z, 1])),
            fill,
            'no-edge',
          )
        const point = projectPoint(front([x, z, 1]))
        let bodyColor = '#414e59'
        if (t) bodyColor = color
        return `<g class="lamp-${id}"><circle cx="${point[0]}" cy="${point[1]}" r="${2 + t * 3.4}" fill="${color}" opacity="${t * 0.25}"/>${bulb(2.05, bodyColor)}<g opacity="${t * 0.87}">${bulb(1.1, coreColor)}</g></g>`
      }
      for (const sign of [-1, 1])
        for (const p of [-6, 0, 6]) {
          cameraSvg += lamp(p, sign * 10.3, 'led') + lamp(sign * 12.5, p, 'ir')
        }
      return cameraSvg + scatter
    }
    // 斜削边缘、分段肩板、内凹的中央面板。整个顶盖位于机壳上方。
    function canopy() {
      let canopySvg = plate(chamfer(34, 37, 9), 17, 21, head, ['#44515c', '#2e3945', '#27323c'])
      canopySvg += plate(chamfer(31, 34, 8), 21, 26, head, ['#52606d', '#41505e', '#354250'])
      const top: Pair[] = [
        [-17, -29],
        [17, -29],
        [21, -23],
        [21, 18],
        [12, 28],
        [-12, 28],
        [-21, 18],
        [-21, -23],
      ]
      canopySvg += plate(top, 26, 28, head, ['#394652', '#303c49', '#293440'])
      for (const sign of [-1, 1]) {
        // 把顶盖两侧的装饰条镜像放置到机头上方。
        const rail: PointTransform = ([u, v, k]) => head([sign * (26 + u), v, k])
        const bevel: Pair[] = [
          [-4, -23],
          [2, -23],
          [5, -17],
          [5, 18],
          [1, 23],
          [-4, 23],
        ]
        canopySvg += plate(bevel, 26, 29, rail, ['#647381', '#4c5b68', '#374756'])
        for (const y of [-11, 2, 15])
          canopySvg += line([rail([-3, y, 29.2]), rail([4, y - 3, 29.2])], 'seam15')
      }
      for (const y of [4, 10, 16])
        canopySvg += line(
          (
            [
              [-11, y, 28.1],
              [11, y, 28.1],
            ] as Point[]
          ).map(head),
          'slot15',
        )
      canopySvg += line(
        (
          [
            [-10, -17, 28.2],
            [0, -10, 28.2],
            [10, -17, 28.2],
          ] as Point[]
        ).map(head),
        'badge15',
      )
      canopySvg += line(
        (
          [
            [-5, -19, 28.2],
            [0, -15, 28.2],
            [5, -19, 28.2],
          ] as Point[]
        ).map(head),
        'edge15',
      )
      return canopySvg
    }
    // 按前后可见性排列不相交的体块。背向时，前面板会被外壳自然遮住。
    const nose = statusBlock() + cameraFace()
    if (facing >= 0) return mountSvg + shell + nose + canopy()
    return mountSvg + nose + shell + canopy()
  }
  // 连续平移时按箭头与转速读数的距离移动标签并淡化引线，传 null 恢复原位。
  function clearArrowSpace(arrowPlacement: number[] | null) {
    for (const wheel of visibleWheels) {
      const left = wheel.x < 0,
        front = wheel.y < 0
      let shift = 0
      if (arrowPlacement) {
        let targetY = 26
        if (front) targetY = 240
        const dist = Math.abs(arrowPlacement[0]! - rpmLabelX(left))
        const dy = Math.abs(arrowPlacement[1]! - (wheel.labelY - 5))
        const weight = Math.max(0, Math.min(1, (75 - dist) / 26, (91 - dy) / 31))
        shift = Math.round(weight * (targetY - wheel.labelY))
      }
      let offset = Math.round(5 * Math.min(1, Math.abs(shift) / 15))
      if (left) offset = -offset
      wheel.readout.setAttribute('transform', 'translate(' + offset + ' ' + shift + ')')
      if (shift) wheel.lead.style.opacity = '.12'
      else wheel.lead.style.opacity = ''
    }
  }
  // ==================== 整车装配与增量更新 ====================
  const track = type === 'track'
  // 车头斜向观察者，车身左侧投影在屏幕右边。
  // 数组顺序与 backend/chassis.py 的 rpm 一致。履带为左、右，四轮为左前、右前、左后、右后。
  let positions = [
    { x: 58, y: -49, id: 'LF' },
    { x: -58, y: -49, id: 'RF' },
    { x: 58, y: 49, id: 'LB' },
    { x: -58, y: 49, id: 'RB' },
  ]
  if (track)
    positions = [
      { x: 59, y: 0, id: 'L' },
      { x: -59, y: 0, id: 'R' },
    ]
  const wheels: WheelRenderState[] = positions.map(
    (wheel) => ({ ...wheel, rpm: 0, labelY: 0 }) as WheelRenderState,
  )
  visibleWheels = wheels
  // 按投影侧筛选轮位，分派到履带、麦轮或橡胶轮绘制函数。
  const side = (sign: number) =>
    wheels
      .map((wheel, i) => {
        if (Math.sign(wheel.x) !== sign) return ''
        if (track) return drawTrack(wheel)
        return drawWheel(wheel, i, type === 'mecanum')
      })
      .join('')
  let modelSvg =
    '<ellipse class="ground" cx="150" cy="164" rx="84" ry="47" transform="rotate(10 150 164)"/>'
  modelSvg =
    '<g transform="translate(5.25 5.25) scale(.965)">' +
    modelSvg +
    side(-1) +
    drawDeck() +
    side(1) +
    '</g>'
  // RPM 标签和箭头避让共用横坐标（SVG 单位）。
  function rpmLabelX(left: boolean) {
    if (left) return 28
    return 272
  }
  // 按车体轮位编号记录标签纵坐标、引线起点和折点。车体左侧投影在画面右侧。
  const rpmLabelLayout = {
    L: [167, 226, 151, 243, 252],
    R: [127, 76, 115, 59, 48],
    LF: [222, 197, 196, 243, 252],
    RF: [197, 55, 169, 53, 48],
    LB: [94, 238, 99, 243, 252],
    RB: [72, 102, 70, 59, 48],
  } as const
  // 按轮位生成固定读数和引线，后续只改数字与避让位置。
  wheels.forEach((wheel) => {
    const wheelRpm = wheel.rpm
    const tx = rpmLabelX(wheel.x < 0)
    const [ty, startX, startY, bendX, endX] = rpmLabelLayout[wheel.id as keyof typeof rpmLabelLayout]
    wheel.labelY = ty
    modelSvg += `<path class="rpm-lead" d="M${startX.toFixed(1)} ${startY.toFixed(1)} L${bendX} ${ty - 5} H${endX}"/>
        <g class="rpmReadout"><text x="${tx}" y="${ty - 12}" text-anchor="middle" class="rpm-label">${wheel.id}</text>
        <text x="${tx}" y="${ty + 6}" text-anchor="middle" class="rpm-number">${formatSignedRpm(wheelRpm)}</text></g>`
  })
  // 轮组引线位于云台后方，避免转动时透过外壳。
  svg.innerHTML =
    '<g id="arrows"></g>' +
    modelSvg +
    '<g transform="translate(5.25 5.25) scale(.965)" id="cameraModel"></g>'
  // 一次性绑定各路径和轮位标签，避免动画循环反复查询整个 SVG。
  for (const part of animatedPaths) part.node = $(part.id)
  const readouts = svg.querySelectorAll('.rpmReadout')
  wheels.forEach((wheel, i) => {
    wheel.readout = readouts[i] as SVGElement
    wheel.lead = wheel.readout.previousElementSibling as SVGElement
    wheel.number = wheel.readout.lastElementChild!
  })
  let previousArrowKey = ''
  return {
    // 软件角度不可用时撤去机头，不能把缺测显示成已回中。
    clearCamera() {
      $('cameraModel').replaceChildren()
    },
    // 只替换云台分组，保留底盘及当前轮组相位。
    camera(state: CameraRenderState) {
      $('cameraModel').innerHTML = renderGimbal(state)
    },
    // 按 controlState 切换动作图层，按 motorRpm 数组更新轮速。连续平移复用同一箭头节点。
    update(controlState: ControlState, motorRpm: DeviceState['motor_rpm']) {
      const { motion_angle_deg: motionAngleDeg, motion_action: motionAction } = controlState
      let arrowKey: string = 'omni'
      if (motionAngleDeg === null) arrowKey = motionAction
      if (previousArrowKey !== arrowKey) {
        $('arrows').innerHTML = renderMotionArrows(motionAction)
        previousArrowKey = arrowKey
        if (motionAngleDeg === null) clearArrowSpace(null)
      }
      if (motionAngleDeg !== null) {
        const arrowPosition = arrowPose(motionAngleDeg)
        $('travelArrow').setAttribute('transform', arrowTransform(arrowPosition))
        clearArrowSpace(arrowPosition)
      }
      // 只有静止与运动互相切换时才重排动画帧，数字取整不影响相位积分。
      const wasMoving = wheels.some((wheel) => wheel.rpm)
      wheels.forEach((wheel, i) => {
        const reading = motorRpm[i]
        wheel.rpm = reading ?? 0
        let label = '—'
        if (reading !== undefined) label = formatSignedRpm(Math.round(reading))
        if (wheel.number.textContent !== label) wheel.number.textContent = label
      })
      if (wasMoving !== wheels.some((wheel) => wheel.rpm)) syncWheelAnimation()
    },
    // 组件卸载或更换底盘时移除页面监听并取消待执行帧。
    dispose() {
      document.removeEventListener('visibilitychange', syncWheelAnimation)
      cancelAnimationFrame(animationFrameId)
    },
  }
}
