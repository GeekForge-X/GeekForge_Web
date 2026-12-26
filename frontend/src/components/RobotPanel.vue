<!-- 设备状态面板。按 Hub 反馈绘制 SVG，并提供轮组参数入口。 -->
<script setup lang="ts">
import { useDashboard } from '@/stores/dashboard'
import { ref, computed, onMounted, onBeforeUnmount, watch, watchEffect } from 'vue'
import { createModel } from '@/render/model'
import { driveModeHint, PAD_CONFIG } from '@/services/gamepad'
import { chassisNames, compassKeys, type ConfigSnapshot } from '@/types'
import WheelDialog from './WheelDialog.vue'

// ==================== 设备反馈与模型绘制 ====================
const store = useDashboard()
// 锁图标只说明网页输入状态，实际输出仍看设备反馈。
const lockHint = computed(() => {
  if (!store.locked) return '网页已解锁，点击锁定并请求停止'
  if (!store.controlReady) return '网页已锁定，等待设备就绪'
  return '网页已锁定，点击解锁。手柄需先回中并松开按键'
})
// 底盘来自只读配置。svg 是绘制容器，settingsDialog 指向公开 open 方法的轮组弹窗。
const props = defineProps<{ config: ConfigSnapshot }>()
const svg = ref<SVGSVGElement>(),
  settingsDialog = ref<InstanceType<typeof WheelDialog>>()
// 名称取自配置，模式取自 control_state。按钮样式的行驶与自转标签只显示状态。
const chassisLabel = computed(() => chassisNames[props.config.device.chassis])
const isSpinMode = computed(() => store.controlState.drive_mode === 'spin')
// 麦轮平移时用连续方位减去八方向图标的基准角（°），让图标指向输入方向。
const arrowRotationDeg = computed(() => {
  const { motion_angle_deg: motionAngleDeg, motion_action: motionAction } = store.controlState
  if (motionAngleDeg === null) return 0
  return motionAngleDeg - 45 * compassKeys.indexOf(motionAction)
})
// 回中只发送一次，显示始终跟随设备逻辑角。
function requestGimbalHome() {
  if (store.sendCommand('home_pose')) {
    store.localGamepad.waitForGimbalNeutral = store.localGamepad.gimbalStickActive
  }
}

// 仅在有效软件输出期间按原周期重播，姿态更新不重置动画起点。
const launcherStartedAt = ref<number | null>(null)
watch(
  () => store.controlReady && store.deviceState.launcher_enable === true,
  (enabled, _, onCleanup) => {
    if (!enabled) {
      launcherStartedAt.value = null
      return
    }
    launcherStartedAt.value = performance.now()
    const timer = window.setInterval(() => {
      launcherStartedAt.value = performance.now()
    }, PAD_CONFIG.launcherDurationMs)
    onCleanup(() => window.clearInterval(timer))
  },
  { immediate: true },
)

// 当前底盘对应的绘制句柄。HomeView 按底盘类型设置 key，切换时卸载旧实例。
let model: ReturnType<typeof createModel>
// 等待 SVG 存在后初始化轮位和车体，并在组件作用域中注册两个响应式监听。
onMounted(() => {
  model = createModel(svg.value!, props.config.device.chassis)
  // 自动追踪控制状态与轮速，更新箭头、读数和轮组动画。
  watchEffect(() => model.update(store.controlState, store.deviceState.motor_rpm))
  // 角度、照明和开关均来自设备反馈。
  watch(
    [
      () => store.relativeGimbalAngles?.pan,
      () => store.relativeGimbalAngles?.tilt,
      () => store.deviceState.led,
      () => store.deviceState.ir,
      () => store.controlReady && store.deviceState.laser_enable === true,
      () => launcherStartedAt.value,
    ],
    ([pan, tilt, led, ir, laserActive, launcherStartedAt]) => {
      if (pan === undefined || tilt === undefined) {
        model.clearCamera()
        return
      }
      // 亮度缺测时不绘制对应光束，照明面板显示缺测符号。
      model.camera({
        pan, tilt, led: led ?? 0, ir: ir ?? 0, laserActive, launcherStartedAt,
      })
    },
    { immediate: true },
  )
})
// 卸载时释放轮组动画及监听器。
onBeforeUnmount(() => {
  model?.dispose()
})
</script>
<template>
  <!-- ==================== 设备状态面板 ==================== -->
  <section class="section robot-section">
    <!-- RPM 齿轮通过组件引用打开轮组参数窗口。 -->
    <div class="heading">
      <svg class="ic"><use href="#wheel" /></svg>设备状态<button
        id="wheelSettings"
        @click="settingsDialog?.open()"
        :disabled="!store.deviceOnline"
        class="ghost"
        type="button"
        aria-label="轮组参数设置"
        title="轮组参数设置"
      >
        <span>RPM</span><svg class="ic" aria-hidden="true"><use href="#gear" /></svg>
      </button>
    </div>
    <!-- Vue 管理 SVG 容器，内部路径和轮速标签由 render/model.ts 维护。 -->
    <svg
      id="chassis"
      ref="svg"
      class="robot-model"
      :style="{ '--launcher-duration': PAD_CONFIG.launcherDurationMs + 'ms' }"
      viewBox="0 0 300 250"
      role="img"
      :aria-label="chassisLabel + '，' + store.feedbackLabel"
    ></svg>
    <div class="model-caption" title="轮位和方向以车头为准，车模面向观察者">
      <span id="chassisName">{{ chassisLabel }}</span>
      <span v-if="!store.relativeGimbalAngles">角度缺测</span>
      <span v-else>双轴云台</span>
    </div>
    <!-- 模式和运动方向来自后端。 -->
    <div id="travelBar" class="travel-bar">
      <div class="mode20" role="group" aria-label="运行模式">
        <span id="driveMode" :class="{ active: !isSpinMode }" title="行驶模式"
          ><svg class="ic" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M5 21 8 3m8 0 3 18M12 4v3m0 4v3m0 4v3" /></svg
          >行驶</span
        >
        <span id="spinMode" :class="{ active: isSpinMode }" title="原地自转模式"
          ><svg class="ic" viewBox="0 0 24 24" aria-hidden="true">
            <path
              d="M3 10a9 9 0 0 1 15-5l2.5 3M21 14a9 9 0 0 1-15 5l-2.5-3M20.5 3v5h-5M3.5 21v-5h5"
            /></svg
          >自转</span
        >
      </div>
      <div id="liveMotion" :title="driveModeHint">
        <svg id="motionIcon" class="ic" viewBox="0 0 24 24" aria-hidden="true">
          <path
            id="motionGlyph"
            :d="store.motionDisplay[1]"
            :transform="'rotate(' + arrowRotationDeg + ' 12 12)'"
          />
        </svg>
        <span id="motionLabel" aria-live="polite">
          输入 · {{ store.motionDisplay[0] }}
        </span>
      </div>
    </div>
    <div class="pose-actions">
      <button
        id="homePose"
        @click="requestGimbalHome"
        :disabled="!store.relativeGimbalAngles || !store.controlsEnabled"
        title="双轴回到逻辑水平姿态"
        type="button"
      >
        <svg class="ic" aria-hidden="true"><use href="#recenter" /></svg>
        <span id="homeText" aria-live="polite">姿态回中</span>
      </button>
      <button
        id="safetyLock"
        type="button"
        aria-label="网页安全锁"
        :aria-pressed="store.locked"
        :disabled="store.locked && !store.controlReady"
        :title="lockHint"
        @click="store.toggleLock"
      >
        <svg class="ic" viewBox="0 0 24 24" aria-hidden="true">
          <rect x="4" y="10" width="16" height="12" rx="2" />
          <path v-if="store.locked" d="M7 10V7a5 5 0 0 1 10 0v3" />
          <path v-else d="M7 10V7a5 5 0 0 1 10 0" />
          <path d="M12 15v2" />
        </svg>
      </button>
    </div>
    <WheelDialog ref="settingsDialog" :config="config" />
  </section>
</template>
