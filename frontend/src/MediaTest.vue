<!-- 独立对照原页面的隐藏、自动播放和接收统计，不建立设备通道。 -->
<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useDashboard } from '@/stores/dashboard'
import { useMedia } from '@/services/media'

// ==================== 播放与观测 ====================
const store = useDashboard()
const {
  video, active, busy, muted, playing, message, stats, inspectPlayback,
  showPicture, showWaiting, changeMedia,
} = useMedia(record)
const online = ref(false)
const followPlaying = ref(true)
const probeAutoplay = ref(false)
const readings = ref('')
const events = ref<string[]>([])
let channel: WebSocket | undefined
let sampleTimer: number | undefined
let presentedFrames: number | undefined
let frameCallback: number | undefined
let sessionStarted = 0
let run = 0

// 记录关键事件发生时的元素状态，避免后续恢复掩盖首帧问题。
function record(name: string) {
  const element = video.value
  if (!element) return
  const seconds = ((performance.now() - sessionStarted) / 1000).toFixed(2)
  const size = `${element.videoWidth}×${element.videoHeight}`
  const state = `hidden=${element.hidden} paused=${element.paused} readyState=${element.readyState}`
  events.value.unshift(`${seconds}s  ${name}  ${size}  ${state}`)
  events.value.length = Math.min(events.value.length, 30)
  refresh()
}

// 直接读取 DOM 属性和当前接收端，不把解码帧当成已提交显示的帧。
function refresh() {
  const element = video.value
  if (!element) return
  const stream = element.srcObject
  const snapshot = {
    ...inspectPlayback(),
    srcObject: stream instanceof MediaStream,
    hidden: element.hidden,
    display: getComputedStyle(element).display,
    playing: playing.value,
    paused: element.paused,
    muted: element.muted,
    readyState: element.readyState,
    videoWidth: element.videoWidth,
    videoHeight: element.videoHeight,
    currentTime: element.currentTime.toFixed(2),
    presentedFrames,
    error: element.error?.message,
  }
  readings.value = Object.entries(snapshot)
    .map(([name, reading]) => `${name} = ${reading ?? '—'}`)
    .join('\n')
}

// 只观察首次提交到合成器的帧，不逐帧写日志。
function observeFirstFrame() {
  const element = video.value
  if (!element?.requestVideoFrameCallback) return
  frameCallback = element.requestVideoFrameCallback((_, metadata) => {
    presentedFrames = metadata.presentedFrames
    record('首帧提交合成器')
  })
}

// 原生 autoplay 没有返回值。显式调用单独记录成功、挂起或浏览器拒绝原因。
async function tryPlay(source: string) {
  const element = video.value
  if (!element?.srcObject) return
  const currentRun = run
  record(source + ' play() 等待结果')
  try {
    await element.play()
    if (run === currentRun) record(source + ' play() 成功')
  } catch (error) {
    if (run === currentRun) record(source + ' play() 失败 ' + String(error))
  }
}

// 对照原页面事件，在选择主动探测时才于元数据到达后调用 play()。
function handleEvent(event: Event) {
  if (!active.value) return
  if (event.type === 'playing' || event.type === 'resize') showPicture()
  if (event.type === 'pause' || event.type === 'waiting') showWaiting()
  record(event.type)
  if (event.type === 'loadedmetadata' && probeAutoplay.value) void tryPlay('自动')
}

// 每次重新开始时清除上次的事件、帧回调和播放结果。
async function toggleSession() {
  run++
  if (frameCallback !== undefined) video.value?.cancelVideoFrameCallback(frameCallback)
  if (!active.value) {
    sessionStarted = performance.now()
    events.value = []
    presentedFrames = undefined
    record('开始')
    observeFirstFrame()
  }
  await changeMedia()
  refresh()
}

// ==================== 页面生命周期 ====================
// 只读系统通道提供后端要求的页面标识，不启动首页的输入采集。
onMounted(() => {
  const url = new URL('/ws/system', location.href)
  url.protocol = 'ws:'
  if (location.protocol === 'https:') url.protocol = 'wss:'
  url.searchParams.set('client_id', store.clientId)
  channel = new WebSocket(url)
  channel.onopen = () => { online.value = true }
  channel.onclose = () => { online.value = false }
  refresh()
  sampleTimer = window.setInterval(refresh, 500)
})

watch(followPlaying, async () => {
  await nextTick()
  if (active.value) record('切换隐藏条件')
})
watch(message, (notice) => {
  if (active.value) record(notice)
})

onBeforeUnmount(() => {
  window.clearInterval(sampleTimer)
  if (frameCallback !== undefined) video.value?.cancelVideoFrameCallback(frameCallback)
  channel?.close()
})
</script>

<template>
  <main>
    <!-- ==================== 单变量对照 ==================== -->
    <h1>音视频播放诊断</h1>
    <p v-if="!online">只读通道未连接。请关闭控制首页，确认 Web 正在运行后刷新。</p>
    <p v-else>只读通道已连接。先按默认条件启动，再取消隐藏，最后单独尝试播放。</p>
    <section>
      <button :disabled="!online || busy" @click="toggleSession">
        <template v-if="active">停止</template>
        <template v-else>开始接收</template>
      </button>
      <label><input v-model="followPlaying" type="checkbox" />沿用首页隐藏条件</label>
      <label><input v-model="probeAutoplay" type="checkbox" :disabled="active" />元数据到达后调用 play()</label>
      <button :disabled="!active || busy" @click="tryPlay('手动')">手动播放</button>
    </section>
    <!-- ==================== 元素与接收端 ==================== -->
    <p>
      <strong v-if="playing">播放器已开始播放</strong>
      <strong v-else>{{ message }}</strong>
      · {{ stats.fps ?? '—' }} FPS · {{ stats.mbps ?? '—' }} Mbps · RTT {{ stats.rttMs ?? '—' }} ms
    </p>
    <article>
      <div>
        <video ref="video" autoplay playsinline :muted="muted" :hidden="followPlaying && !playing"
          @loadedmetadata="handleEvent" @loadeddata="handleEvent" @canplay="handleEvent"
          @play="handleEvent" @playing="handleEvent" @resize="handleEvent"
          @waiting="handleEvent" @pause="handleEvent" @error="handleEvent" />
      </div>
      <pre>{{ readings }}</pre>
    </article>
    <h2>播放事件 · 最新在前</h2>
    <pre>{{ events.join('\n') }}</pre>
  </main>
</template>

<style scoped>
/* ==================== 独立诊断页布局 ==================== */
main { max-width: 1100px; margin: 2rem auto; font: 16px/1.5 system-ui; color: #182637; }
h1 { font-size: 1.5rem; }
h2 { font-size: 1rem; }
section { display: flex; flex-wrap: wrap; align-items: center; gap: 1rem; }
button { padding: 0.4rem 0.8rem; }
article { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); gap: 1rem; }
article div { width: 100%; min-width: 0; align-self: start; aspect-ratio: 16 / 9; background: #10161e; }
video { width: 100%; height: 100%; object-fit: contain; vertical-align: top; }
pre { margin: 0; padding: 1rem; background: #eff3f7; white-space: pre-wrap; overflow-wrap: anywhere; }
@media (max-width: 760px) {
  article { grid-template-columns: minmax(0, 1fr); }
}
</style>
