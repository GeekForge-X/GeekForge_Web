<!-- 普通 WebRTC 播放窗口，设备刻度和全屏操作独立于播放状态。 -->
<script setup lang="ts">
import { useDashboard } from '@/stores/dashboard'
import { computed, ref } from 'vue'
import type { DetectionBox } from '@/types'
import { useMedia } from '@/services/media'
import { localAudio, useTalk } from '@/services/talk'
import NetworkStats from './NetworkStats.vue'
import AngleScale from './AngleScale.vue'

// ==================== 预览状态 ====================
const store = useDashboard()
const { phase, unavailable, toggleTalk } = useTalk()
const videoViewport = ref<HTMLElement>()
const showHud = ref(true)
const crop = ref(false)
// 与 video 的 contain / cover 使用相同的中心对齐方式。
const overlayFit = computed(() => {
  if (crop.value) return 'xMidYMid slice'
  return 'xMidYMid meet'
})
const frameWidth = computed(() => store.visionState.frame_width || 1)
const frameHeight = computed(() => store.visionState.frame_height || 1)

// COCO 17 点骨骼。低置信度关节不参与连线。
const skeleton = [
  [15, 13], [13, 11], [16, 14], [14, 12], [11, 12], [5, 11], [6, 12],
  [5, 6], [5, 7], [6, 8], [7, 9], [8, 10], [1, 2], [0, 1], [0, 2],
  [1, 3], [2, 4], [3, 5], [4, 6],
] as const
function posePath(detection: DetectionBox) {
  let path = ''
  for (const [start, end] of skeleton) {
    const a = detection.points[start]
    const b = detection.points[end]
    if (!a || !b || a[2] < 0.5 || b[2] < 0.5) continue
    path += `M${a[0] * frameWidth.value} ${a[1] * frameHeight.value}L${b[0] * frameWidth.value} ${b[1] * frameHeight.value}`
  }
  return path
}

// 将相邻同色像素合并为水平线段，每个实例只创建一个 SVG 路径。
const maskColors = ['#39ddbc', '#ffb04c', '#8b97ff', '#ff709c', '#69ccff', '#bdda46']
const maskPaths = computed(() => {
  const mask = store.visionState.mask
  if (!mask || store.visionState.model !== 'yolov8_seg') return []
  const pixels = atob(mask)
  const paths: string[] = Array(store.visionState.detections.length).fill('')
  for (let row = 0; row < 90; row++) {
    let x = 0
    while (x < 160) {
      const start = x
      const id = pixels.charCodeAt(row * 160 + x)
      do { x++ } while (x < 160 && pixels.charCodeAt(row * 160 + x) === id)
      if (id > 0 && id <= paths.length) paths[id - 1] += `M${start} ${row}H${x}v1H${start}Z`
    }
  }
  return paths
})
const {
  video, resolution, active, busy, muted, hasAudio, playing, message, dimensions, stats,
  showPicture, showWaiting, changeMedia, toggleSound,
} = useMedia()
// 通过浏览器全屏接口切换预览区，失败时显示仓库提示。
async function toggleFullscreen() {
  try {
    if (document.fullscreenElement) await document.exitFullscreen()
    else await videoViewport.value!.requestFullscreen()
  } catch {
    store.showError('浏览器未允许全屏')
  }
}
</script>
<template>
  <!-- ==================== 视频预览与工具栏 ==================== -->
  <section class="center">
    <div class="media-block">
      <NetworkStats :stats="stats" />
      <div
        class="view"
        ref="videoViewport"
        id="view"
        :class="{ idle: !playing, withHud: showHud }"
        aria-label="音视频预览"
      >
        <div class="video-frame" id="picture">
          <!-- 启动接收时即参与布局。短暂缓冲只更新待机提示，不撤掉视频渲染区域。 -->
          <video
            ref="video"
            autoplay
            playsinline
            :muted="muted"
            :volume="localAudio.playback / 100"
            :class="{ crop }"
            :hidden="!active"
            @loadeddata="showPicture"
            @canplay="showPicture"
            @playing="showPicture"
            @resize="showPicture"
            @waiting="showWaiting"
            @pause="showWaiting"
          ></video>
          <div class="shade"></div>
          <!-- 未连接时 HUD 仍可独立显示设备角度。 -->
          <svg
            v-if="playing && store.visionState.status === 'live' && store.visionState.detections.length"
            class="detection-overlay"
            :viewBox="`0 0 ${store.visionState.frame_width} ${store.visionState.frame_height}`"
            :preserveAspectRatio="overlayFit"
            aria-label="视觉检测结果"
          >
            <svg
              v-if="maskPaths.length"
              :width="frameWidth" :height="frameHeight"
              viewBox="0 0 160 90" preserveAspectRatio="none" opacity="0.42"
            >
              <path
                v-for="(path, index) in maskPaths" :key="index" :d="path"
                :fill="maskColors[index % maskColors.length]"
              />
            </svg>
            <g v-for="(detection, index) in store.visionState.detections" :key="index">
              <rect
                :x="detection.left * frameWidth"
                :y="detection.top * frameHeight"
                :width="(detection.right - detection.left) * frameWidth"
                :height="(detection.bottom - detection.top) * frameHeight"
                fill="none"
                stroke="#73decb"
                stroke-width="2"
                vector-effect="non-scaling-stroke"
              />
              <path
                v-if="store.visionState.model === 'yolov8_pose'"
                :d="posePath(detection)" fill="none" stroke="#ffb04c"
                stroke-width="2" vector-effect="non-scaling-stroke"
              />
              <template v-for="(point, joint) in detection.points" :key="joint">
                <circle
                  v-if="point[2] >= 0.5"
                  :cx="point[0] * frameWidth" :cy="point[1] * frameHeight"
                  :r="frameHeight * 0.0045" fill="#ffed87" stroke="#10252a"
                />
              </template>
              <text
                :x="detection.left * frameWidth"
                :y="Math.max(0.026, detection.top - 0.006) * frameHeight"
                fill="#73decb"
                :font-size="frameHeight * 0.023"
                stroke="#10252a"
                :stroke-width="frameHeight * 0.0025"
                paint-order="stroke"
              >{{ detection.label }} {{ Math.round(detection.confidence * 100) }}%</text>
            </g>
          </svg>
          <div class="standby" id="standby" :hidden="playing">
            <svg class="ic"><use href="#cameraoff" /></svg><span>{{ message }}</span>
          </div>
          <!-- 两轴反馈有效时绘制刻度。 -->
          <div class="hud" id="hud" :hidden="!showHud">
            <svg
              class="camera-guide"
              viewBox="0 0 1600 900"
              preserveAspectRatio="xMidYMid meet"
              aria-hidden="true"
            >
              <path d="M762 430v-18h18M820 412h18v18M762 470v18h18M820 488h18v-18" />
            </svg>
            <template v-if="store.relativeGimbalAngles"
              ><AngleScale axis="pan" /><AngleScale axis="tilt"
            /></template>
          </div>
        </div>
      </div>
      <!-- ==================== 媒体工具栏 ==================== -->
      <div class="panel toolbar">
        <div class="group">
          <button
            class="tool"
            id="streamBtn"
            title="开启或关闭视频"
            :disabled="busy"
            :aria-pressed="active"
            @click="changeMedia()"
            aria-label="视频启停"
          >
            <svg class="ic">
              <use v-if="active" href="#camera" />
              <use v-else href="#cameraoff" />
            </svg>
          </button>
          <div class="seg" id="quality" :title="'实际解码分辨率 ' + (dimensions ?? '—')">
            <button
              v-for="preset in ['720p', '1080p'] as const"
              :key="preset"
              :disabled="busy"
              :class="{ active: resolution === preset }"
              :aria-pressed="resolution === preset"
              @click="changeMedia(preset)"
            >
              {{ preset.toUpperCase() }}
            </button>
          </div>
        </div>
        <div class="group">
          <button
            class="tool"
            id="soundBtn"
            :disabled="!hasAudio"
            :aria-pressed="!muted"
            @click="toggleSound"
            aria-label="静音 / 播放"
          >
            <svg class="ic">
              <use v-if="muted" href="#mute" />
              <use v-else href="#volume" />
            </svg>
          </button>
          <button
            class="tool"
            id="micBtn"
            :title="unavailable || '麦克风 · ' + phase"
            :aria-label="unavailable || '麦克风 · ' + phase"
            :aria-pressed="phase !== '关闭'"
            :aria-disabled="!!unavailable"
            :class="{ speaking: phase === '播放中', pending: phase !== '关闭' }"
            @click="toggleTalk"
          >
            <svg class="ic">
              <use v-if="phase === '关闭'" href="#micOff" />
              <use v-else href="#micOn" />
            </svg>
          </button>
          <button
            class="tool"
            id="hudBtn"
            title="显示 / 隐藏 HUD"
            aria-label="显示 / 隐藏 HUD"
            :class="{ active: showHud }"
            :aria-pressed="showHud"
            @click="showHud = !showHud"
          >
            <svg class="ic"><use href="#hudicon" /></svg><span class="label">HUD</span>
          </button>
          <button
            class="tool"
            id="fitBtn"
            :disabled="!playing"
            :aria-pressed="crop"
            @click="crop = !crop"
            aria-label="切换完整显示或等比裁切"
          >
            <svg class="ic" aria-hidden="true">
              <use id="fitIcon" href="#fit" /></svg
            ><span class="label" id="fitText">
              <template v-if="crop">裁切</template>
              <template v-else>完整</template>
            </span>
          </button>
          <button
            class="tool"
            id="fullBtn"
            @click="toggleFullscreen"
            title="全屏"
            aria-label="全屏"
          >
            <svg class="ic"><use href="#full" /></svg>
          </button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
/* 与板端 PCM 状态同步。 */
#micBtn.pending { color: #ffbf61 }
#micBtn.speaking { color: #39ddbc }
#micBtn[aria-disabled="true"] { opacity: .48 }
/* ==================== 等比视频画面 ==================== */
video {
  width: 100%;
  height: 100%;
  object-fit: contain;
  vertical-align: top;
}
video.crop {
  object-fit: cover;
}
.detection-overlay {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
</style>
