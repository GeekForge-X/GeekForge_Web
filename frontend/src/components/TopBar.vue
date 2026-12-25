<!-- 首页顶栏、设备信息与音频设置。 -->
<script setup lang="ts">
import { useDashboard } from '@/stores/dashboard'
import { computed, ref } from 'vue'
import { chassisNames } from '@/types'
import { driveModeHint } from '@/services/gamepad'
import AudioSettings from './AudioSettings.vue'

// ==================== 设备和手柄状态 ====================
const store = useDashboard()
// 原生 dialog 引用仅用于打开和关闭，参数不在此编辑。
const deviceDialog = ref<HTMLDialogElement>()
// Hub 的 WebSocket 在线不等于设备反馈可用。
const deviceUnavailable = computed(() => !store.controlReady)
// 电压仅按 Hub 的实际告警阈值着色。
const voltage = computed(() => store.deviceState.battery_voltage)
const battery = computed(() => {
  if (voltage.value === null) return { color: '#8996a6', level: '未知' }
  const warning = store.config?.device.battery_warning_voltage
  if (warning !== undefined) {
    if (voltage.value <= warning) return { color: '#ff827d', level: '低压' }
    return { color: '#83dcb6', level: '正常' }
  }
  return { color: '#8996a6', level: '未知' }
})
// 离线时隐藏上次电压读数。
const batteryVoltageText = computed(() => {
  if (store.deviceOnline && voltage.value !== null) return voltage.value.toFixed(2)
  return '—'
})
// 图标仅表示电压是否可用，不估算电量。
const batteryWidth = computed(() => {
  if (voltage.value === null) return 0
  return 21
})
const axisNames = { pan: '水平', tilt: '俯仰' }
const deviceSpec = computed(() => store.config?.device)
// 未按键时显示当前映射中的模式切换方式。
const gamepadSummary = computed(
  () => store.localGamepad.name + ' · ' + (store.localGamepad.held.join(' + ') || driveModeHint),
)
</script>
<template>
  <!-- ==================== 顶部状态栏 ==================== -->
  <header class="top">
    <div class="brand">
      <svg class="ic"><use href="#logo" /></svg>GeekForge
    </div>
    <!-- Hub 设备点同时检查反馈有效性，系统点表示系统通道连接。 -->
    <div class="statusbar">
      <div class="status" title="RK3566 · 系统通道">
        <svg class="ic package16" aria-label="SoC"><use href="#board" /></svg
        ><span class="status-name">RK3566</span
        ><i class="dot" :class="{ off: !store.systemOnline }"></i>
      </div>
      <div class="status" :title="store.feedbackLabel">
        <svg class="ic package16" aria-label="MCU"><use href="#chip" /></svg
        ><span class="status-name">ESP32S3</span
        ><i class="dot" :class="{ off: deviceUnavailable }"></i>
      </div>
      <!-- 手柄指示灯表示浏览器发现设备，是否允许控制另由标准映射和页面焦点决定。 -->
      <div class="status" id="padStatus" :title="gamepadSummary">
        <svg class="ic"><use href="#padicon" /></svg
        ><span class="status-name">{{
          store.localGamepad.held.join('+').slice(0, 12) || store.stickLabel || 'Gamepad'
        }}</span
        ><i class="dot" id="padDot" :class="{ connected20: store.localGamepad.connected }"></i>
      </div>
      <!-- Hub 图标只用颜色表示告警，不按电压推算剩余电量。 -->
      <div
        class="status"
        id="batteryStatus"
        :style="{ color: battery.color }"
        :title="'电压 ' + batteryVoltageText + ' V · ' + battery.level"
      >
        <svg viewBox="0 0 32 18" aria-hidden="true">
          <rect
            x="1"
            y="1.5"
            width="26"
            height="15"
            rx="3.2"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
          />
          <path d="M30 6.5v5" stroke="currentColor" stroke-linecap="round" stroke-width="2.4" />
          <rect
            v-if="voltage !== null"
            id="batteryFill"
            x="3.5"
            y="4"
            height="10"
            :width="batteryWidth"
            rx="1.3"
            fill="currentColor"
          />
        </svg>
        <span id="voltage">{{ batteryVoltageText }} V</span>
      </div>
    </div>
    <div class="topright">
      <span class="demo" :title="store.feedbackLabel">
        Hub · {{ store.feedbackLabel }}
      </span>
      <button
        class="ghost"
        title="设备与手柄"
        aria-label="设备与手柄"
        id="settings"
        @click="deviceDialog?.showModal()"
      >
        <svg class="ic"><use href="#gear" /></svg>
      </button>
    </div>
  </header>
  <!-- 打开弹窗期间暂停发送控制。 -->
  <dialog id="dlg" ref="deviceDialog" aria-label="设备与手柄">
    <h2>设备与手柄</h2>
    <AudioSettings />
    <div class="input-note">
      <span id="padInfo">{{ gamepadSummary }}</span><br />
      {{ store.feedbackLabel }} · {{ store.deviceState.status?.state ?? '—' }}
      · 反馈年龄 {{ store.deviceState.age_ms ?? '—' }} ms
      · {{ store.deviceState.status?.report_hz ?? '—' }} Hz
      · 报告年龄 {{ store.deviceState.status?.report_age_ms ?? '—' }} ms
      <span v-if="store.deviceState.feedback_state === 'partial'"> · 部分反馈缺失</span>
      <span v-if="store.deviceState.status?.reason">{{ store.deviceState.status.reason }}</span>
      <div v-if="store.deviceState.test_error">{{ store.deviceState.test_error }}</div>
    </div>
    <div v-if="deviceSpec" class="gear-note">
      {{ chassisNames[deviceSpec.chassis] }} · {{ deviceSpec.motor_count }} 电机 · 上限
      {{ deviceSpec.motor_max_rpm }} RPM
      <small v-for="axis in ['pan', 'tilt'] as const" :key="axis"
        >{{ axisNames[axis] }} {{ deviceSpec[axis].min }}° – {{ deviceSpec[axis].max }}° · 初始
        {{ deviceSpec[axis].start }}° · {{ deviceSpec[axis].speed }}°/s</small
      >
      <small>
        {{ deviceSpec.chassis_name }} · {{ deviceSpec.motor_names?.join(' / ') }}
        · 减速比 {{ deviceSpec.motor_gear_ratio?.toFixed(2) }} · 脉冲 {{ deviceSpec.motor_pulses }}
        · PID {{ deviceSpec.motor_pid?.join(' / ') }} · 告警 {{ deviceSpec.battery_warning_voltage }} V
      </small>
      <small>
        软件输出 PAN {{ store.deviceState.gimbal_pan_deg ?? '—' }}° · TILT {{ store.deviceState.gimbal_tilt_deg ?? '—' }}°
      </small>
      <small v-if="store.relativeGimbalAngles">
        估算偏角 PAN {{ +store.relativeGimbalAngles.pan.toFixed(3) }}°（反向 × {{ deviceSpec.gear_ratio }}）
        · TILT {{ +store.relativeGimbalAngles.tilt.toFixed(3) }}° · 安装零位与方向待校准
      </small>
    </div>
    <footer><button @click="deviceDialog?.close()">完成</button></footer>
  </dialog>
</template>
