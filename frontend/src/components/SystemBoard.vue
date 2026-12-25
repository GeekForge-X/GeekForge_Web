<!-- 首页底部电路板。Pinia 的 system_state 提供 CPU、内存、温度和风扇占空比，SVG 与全局 CSS 负责展示。 -->
<script setup lang="ts">
import { useDashboard } from '@/stores/dashboard'
import { ref, computed, watchPostEffect, onMounted, onBeforeUnmount } from 'vue'
import { blend } from '@/services/colors'

// ==================== 屏幕适配与系统状态 ====================
const store = useDashboard()
// board 用于查找动画节点，systemMetrics 跟随系统通道约 1 Hz 的反馈。
const board = ref<SVGSVGElement>()
const systemMetrics = computed(() => store.systemState)
// 600 像素及以下采用窄版 viewBox，配合 v23.css 中的元件位移和缩放。
const narrowScreenQuery = window.matchMedia('(max-width:600px)')
const isNarrowScreen = ref(narrowScreenQuery.matches)
// 视口宽度和元件布局共用同一断点。
const boardViewBox = computed(() => {
  if (isNarrowScreen.value) return '0 0 506 74'
  return '0 0 700 74'
})
// 媒体查询跨越断点时同步窄屏标志。
function updateScreenSize() {
  isNarrowScreen.value = narrowScreenQuery.matches
}
// 挂载后监听断点变化。
onMounted(() => narrowScreenQuery.addEventListener('change', updateScreenSize))
// 卸载时移除同一个监听函数。
onBeforeUnmount(() => narrowScreenQuery.removeEventListener('change', updateScreenSize))
// 在 50、62、74°C 三个节点之间插值，温度超出色阶时使用端点颜色。
const temperatureColor = computed(() => {
  const heat = systemMetrics.value.temperature
  if (heat === null) return '#8996a6'
  const cold = [102, 209, 240],
    warm = [255, 183, 86],
    hot = [255, 90, 83]
  if (heat < 62) return blend(cold, warm, Math.max(0, (heat - 50) / 12))
  return blend(warm, hot, Math.min(1, (heat - 62) / 12))
})
// PWM 变化时同步调节气流与风扇动画的播放速率，50% 对应原速，不代表实测风扇 RPM。
watchPostEffect(() => {
  const playbackRate = (systemMetrics.value.pwm ?? 0) / 50
  for (const element of board.value?.querySelectorAll('#breeze,#rotor18') ?? []) {
    for (const animation of element.getAnimations({ subtree: true })) animation.playbackRate = playbackRate
  }
})

// 无 PWM 数据时隐藏气流，避免显示虚假的风扇活动。
const airflowOpacity = computed(() => {
  const pwm = systemMetrics.value.pwm
  if (pwm === null) return 0
  return 0.3 + pwm * 0.007
})

// 数值按原有整数宽度显示，缺测与真实零值分开。
function formatMetric(measurement: number | null, unit = '%') {
  if (measurement === null) return '—'
  return Math.round(measurement) + unit
}
const readings = computed(() => ({
  cpu: formatMetric(systemMetrics.value.cpu),
  ram: formatMetric(systemMetrics.value.ram),
  temperature: formatMetric(systemMetrics.value.temperature, '°C'),
  pwm: formatMetric(systemMetrics.value.pwm),
}))
</script>
<template>
  <!-- ==================== 系统监控电路板 ==================== -->
  <footer class="system-footer">
    <div class="pcb">
      <svg
        id="loadBoard"
        class="circuit"
        ref="board"
        :style="{ '--heat': temperatureColor }"
        :viewBox="boardViewBox"
        :aria-label="`CPU ${readings.cpu}，内存 ${readings.ram}，温度 ${readings.temperature}，风扇 PWM ${readings.pwm}`"
        role="img"
        font-family="Inter,Segoe UI,Arial,sans-serif"
        font-weight="600"
        fill="#edf2f9"
        font-size="18"
      >
        <!-- 散热片、叶片、轮毂和气流共用的渐变定义。 -->
        <defs>
          <linearGradient id="edge18" x1="0" y1="0" x2="0" y2="1">
            <stop stop-color="#526679" />
            <stop offset="1" stop-color="#27313b" />
          </linearGradient>
          <linearGradient id="fin18" x1="0" y1="0" x2="0" y2="1">
            <stop stop-color="#99aebe" />
            <stop offset=".35" stop-color="#516679" />
            <stop offset="1" stop-color="#2c4053" />
          </linearGradient>
          <linearGradient id="blade18" x1="0" y1="0" x2="1" y2="1">
            <stop stop-color="#ceeefa" />
            <stop offset="1" stop-color="#6392ac" />
          </linearGradient>
          <linearGradient id="wind18">
            <stop stop-color="#72cfff" stop-opacity="0" />
            <stop offset=".5" stop-color="#73d3ff" />
            <stop offset="1" stop-color="#bdefff" />
          </linearGradient>
        </defs>
        <!-- 芯片间的装饰走线，虚线动画由 CSS 驱动。 -->
        <g class="electric" stroke-linecap="round" fill="none" stroke-width="1.2">
          <path d="M151 29h23l10 -8h49l10 8h23" stroke="#43505f" />
          <path
            d="M151 29h23l10 -8h49l10 8h23"
            pathLength="100"
            class="packet"
            style="animation-delay: -0s; animation-duration: 1.65s; animation-direction: normal"
            stroke-dasharray="13 50 4 47"
            stroke-width="2"
            stroke="#ff7269"
          />
          <path d="M151 34h23l10 -4h49l10 4h23" stroke="#43505f" />
          <path
            d="M151 34h23l10 -4h49l10 4h23"
            pathLength="100"
            class="packet"
            style="animation-delay: -0.59s; animation-duration: 1.94s; animation-direction: reverse"
            stroke-dasharray="13 50 4 47"
            stroke-width="2"
            stroke="#ffae66"
          />
          <path d="M151 39h23l10 0h49l10 0h23" stroke="#43505f" />
          <path
            d="M151 39h23l10 0h49l10 0h23"
            pathLength="100"
            class="packet"
            style="animation-delay: -1.18s; animation-duration: 2.23s; animation-direction: normal"
            stroke-dasharray="13 50 4 47"
            stroke-width="2"
            stroke="#79c9ff"
          />
          <path d="M151 44h23l10 4h49l10 -4h23" stroke="#43505f" />
          <path
            d="M151 44h23l10 4h49l10 -4h23"
            pathLength="100"
            class="packet"
            style="
              animation-delay: -1.77s;
              animation-duration: 2.5199999999999996s;
              animation-direction: reverse;
            "
            stroke-dasharray="13 50 4 47"
            stroke-width="2"
            stroke="#ff656c"
          />
          <path d="M151 49h23l10 8h49l10 -8h23" stroke="#43505f" />
          <path
            d="M151 49h23l10 8h49l10 -8h23"
            pathLength="100"
            class="packet"
            style="
              animation-delay: -2.36s;
              animation-duration: 2.8099999999999996s;
              animation-direction: normal;
            "
            stroke-dasharray="13 50 4 47"
            stroke-width="2"
            stroke="#90d9ca"
          />
        </g>
        <!-- 气流的透明度和播放速率随 PWM 变化。 -->
        <g
          id="breeze"
          :style="{ opacity: airflowOpacity }"
          fill="none"
          stroke="url(#wind18)"
          stroke-linecap="round"
        >
          <path
            class="air"
            d="M555 27 C521 23,512 1,466 4 S339 7,245 3 S95 5,2 9"
            stroke-dasharray="29 60"
            stroke-width="1.55"
            style="--travel: -445; animation-delay: -0s; animation-duration: 1.9s"
          />
          <path
            class="air"
            d="M555 32 C521 30,512 19,466 21 S339 22,245 20 S95 21,2 23"
            stroke-dasharray="33 69"
            stroke-width="1.55"
            style="--travel: -510; animation-delay: -0.31s; animation-duration: 2.11s"
          />
          <path
            class="air"
            d="M555 37 C521 37,512 37,466 38 S339 37,245 37 S95 37,2 37"
            stroke-dasharray="37 78"
            stroke-width="1.55"
            style="--travel: -575; animation-delay: -0.62s; animation-duration: 2.32s"
          />
          <path
            class="air"
            d="M555 42 C521 44,512 55,466 55 S339 52,245 54 S95 53,2 51"
            stroke-dasharray="41 87"
            stroke-width="1.55"
            style="--travel: -640; animation-delay: -0.9299999999999999s; animation-duration: 2.53s"
          />
          <path
            class="air"
            d="M555 47 C521 51,512 73,466 72 S339 67,245 71 S95 69,2 65"
            stroke-dasharray="45 96"
            stroke-width="1.55"
            style="--travel: -705; animation-delay: -1.24s; animation-duration: 2.7399999999999998s"
          />
          <path
            class="air"
            d="M556 35 C503 31 522 10 456 10 H65 Q27 10 9 18"
            style="--travel: -600"
            stroke-dasharray="40 80"
            stroke-width="1.1"
          />
          <path
            class="air"
            d="M557 41 C508 43 518 65 447 65 H45"
            stroke-dasharray="37 79"
            stroke-width="1.2"
          />
        </g>
        <!-- RAM 百分比映射到 81 个绘图单位的进度条。 -->
        <g transform="translate(7 18)">
          <title>内存占用率</title>
          <path d="M0 3L3 0H141L145 4V37L141 41H3L0 38Z" stroke="#5a9189" fill="#213b3b" />
          <path d="M6 41H64M74 41H140" stroke="#d2b67d" stroke-width="3.5" stroke-dasharray="3 1" />
          <rect x="6" y="9" rx="1.5" width="10" height="23" stroke="#71928f" fill="#151f26" />
          <path d="M7 7h9m-9 27h9" stroke="#a3c9c0" stroke-dasharray="1 1.8" />
          <rect x="19" y="9" rx="1.5" width="10" height="23" stroke="#71928f" fill="#151f26" />
          <path d="M20 7h9m-9 27h9" stroke="#a3c9c0" stroke-dasharray="1 1.8" />
          <rect x="32" y="9" rx="1.5" width="10" height="23" stroke="#71928f" fill="#151f26" />
          <path d="M33 7h9m-9 27h9" stroke="#a3c9c0" stroke-dasharray="1 1.8" />
          <text x="51" y="24" font-size="13" fill="#a2d9cc">RAM</text>
          <text id="ramLoad" x="93" y="25">{{ readings.ram }}</text>
          <rect x="51" y="31" width="81" height="3" rx="1.5" fill="#53706d" />
          <rect
            id="memoryBar"
            :width="(systemMetrics.ram ?? 0) * 0.81"
            x="51"
            y="31"
            height="3"
            rx="1.5"
            fill="#80dbc5"
          />
        </g>
        <!-- 处理器负载条宽度上限为 136 个绘图单位，芯片颜色取自温度。 -->
        <g
          id="core18"
          transform="translate(263 15)"
          style="color: var(--heat); transition: color 0.85s"
        >
          <title>CPU 占用率与芯片温度</title>
          <path
            d="M8 -2H205M8 48H205M-2 8V39M215 8V39"
            stroke="#8b98a3"
            stroke-width="4"
            stroke-dasharray="2 4"
          />
          <rect width="213" height="46" rx="5" fill="#1b242e" stroke="#687582" />
          <rect width="213" height="46" rx="5" fill="currentColor" opacity=".08" />
          <rect x="8" y="6" width="34" height="34" rx="4" fill="currentColor" opacity=".16" />
          <rect x="12" y="10" width="12" height="12" rx="2" fill="currentColor" opacity="0.6" />
          <rect x="26" y="10" width="12" height="12" rx="2" fill="currentColor" opacity="0.72" />
          <rect x="12" y="24" width="12" height="12" rx="2" fill="currentColor" opacity="0.84" />
          <rect x="26" y="24" width="12" height="12" rx="2" fill="currentColor" opacity="0.96" />
          <text x="54" y="27" font-size="13" fill="currentColor">CPU</text>
          <text id="cpuLoad" x="91" y="28">{{ readings.cpu }}</text>
          <g transform="translate(146 20)" stroke="currentColor" stroke-width="1.6" fill="none">
            <path d="M-2.6 2V-6a2.6 2.6 0 1 1 5.2 0V2a4.4 4.4 0 1 1-5.2 0ZM0 -3V5" />
            <circle cy="5.5" r="1.2" fill="currentColor" />
          </g>
          <text id="socTemp" x="158" y="28" fill="currentColor">
            {{ readings.temperature }}
          </text>
          <rect x="54" y="34" width="136" height="3" rx="1.5" fill="#4c5660" />
          <rect
            id="coreBar"
            :width="(systemMetrics.cpu ?? 0) * 1.36"
            x="54"
            y="34"
            height="3"
            rx="1.5"
            fill="currentColor"
          />
        </g>
        <!-- 散热片固定，风扇叶片组绕局部原点旋转。 -->
        <g id="fan18" transform="translate(584 37)">
          <title>散热器 · 风扇 PWM 占空比</title>
          <rect x="-33" y="-26" width="66" height="52" rx="4" fill="#121b23" stroke="#647788" />
          <rect x="-36" y="-24" width="72" height="3.5" rx="1.3" fill="url(#fin18)" />
          <rect x="-36" y="-19" width="72" height="3.5" rx="1.3" fill="url(#fin18)" />
          <rect x="-36" y="-14" width="72" height="3.5" rx="1.3" fill="url(#fin18)" />
          <rect x="-36" y="-9" width="72" height="3.5" rx="1.3" fill="url(#fin18)" />
          <rect x="-36" y="-4" width="72" height="3.5" rx="1.3" fill="url(#fin18)" />
          <rect x="-36" y="1" width="72" height="3.5" rx="1.3" fill="url(#fin18)" />
          <rect x="-36" y="6" width="72" height="3.5" rx="1.3" fill="url(#fin18)" />
          <rect x="-36" y="11" width="72" height="3.5" rx="1.3" fill="url(#fin18)" />
          <rect x="-36" y="16" width="72" height="3.5" rx="1.3" fill="url(#fin18)" />
          <rect x="-36" y="21" width="72" height="3.5" rx="1.3" fill="url(#fin18)" />
          <circle r="25.5" fill="#131e27" stroke="#8599a7" stroke-width="1.5" />
          <circle r="23" fill="none" stroke="#395769" />
          <g id="rotor18" fill="url(#blade18)">
            <path transform="rotate(0.0)" d="M-2 -5Q-7 -18 0 -21Q11 -21 10 -15Q3 -14 3 -5Z" />
            <path
              transform="rotate(51.42857142857143)"
              d="M-2 -5Q-7 -18 0 -21Q11 -21 10 -15Q3 -14 3 -5Z"
            />
            <path
              transform="rotate(102.85714285714286)"
              d="M-2 -5Q-7 -18 0 -21Q11 -21 10 -15Q3 -14 3 -5Z"
            />
            <path
              transform="rotate(154.28571428571428)"
              d="M-2 -5Q-7 -18 0 -21Q11 -21 10 -15Q3 -14 3 -5Z"
            />
            <path
              transform="rotate(205.71428571428572)"
              d="M-2 -5Q-7 -18 0 -21Q11 -21 10 -15Q3 -14 3 -5Z"
            />
            <path
              transform="rotate(257.14285714285717)"
              d="M-2 -5Q-7 -18 0 -21Q11 -21 10 -15Q3 -14 3 -5Z"
            />
            <path
              transform="rotate(308.57142857142856)"
              d="M-2 -5Q-7 -18 0 -21Q11 -21 10 -15Q3 -14 3 -5Z"
            />
          </g>
          <circle r="6" fill="url(#edge18)" stroke="#b4cad4" />
          <circle r="2" fill="#8ea6b5" />
        </g>
        <!-- 独立显示占空比，方便在窄屏单独定位。 -->
        <g id="pwm18">
          <text x="637" y="32" fill="#9fb7c9" font-size="12" letter-spacing="1">PWM</text>
          <text id="fanLoad" x="636" y="53">{{ readings.pwm }}</text>
        </g>
      </svg>
    </div>
  </footer>
</template>
