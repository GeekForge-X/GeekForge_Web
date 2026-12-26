<!-- 照明面板只显示 Hub 实际亮度与滤光片反馈。 -->
<script setup lang="ts">
import { useDashboard } from '@/stores/dashboard'
import { computed } from 'vue'
import { lampColor } from '@/services/colors'

// ==================== 照明反馈与输入 ====================
const store = useDashboard()
// 直接显示 IR-cut 原始开关状态，不推测日夜模式。
const filterLabel = computed(() => {
  if (store.deviceState.ircut_state === true) return 'IR-cut ON'
  if (store.deviceState.ircut_state === false) return 'IR-cut OFF'
  return '—'
})
const channelIcons = { led: '#bulb', ir: '#irIcon' }
// 提交单路亮度，后端处理互斥。
function setBrightness(channel: 'led' | 'ir', event: Event) {
  const slider = event.target as HTMLInputElement
  store.sendCommand('light_control', { channel, brightness: slider.valueAsNumber })
  // 实测滑块只显示反馈，不把发送成功当作亮度已改变。
  slider.value = String(store.deviceState[channel] ?? 0)
}
// 将 0–100% 映射为滑块的 CSS 变量。渐变暗端取当前归一化亮度的 38%。
function sliderColors(currentChannel: string, value: number) {
  return {
    '--lamp': lampColor(currentChannel, value / 100),
    '--tone': lampColor(currentChannel, value * 0.0038),
    '--pct': value + '%',
  }
}
</script>
<template>
  <!-- ==================== 照明面板 ==================== -->
  <section class="section">
    <div class="heading">
      <svg class="ic"><use href="#bulb" /></svg>照明<span
        id="lightMode"
        class="note"
        title="照明反馈"
        ><span id="modeLabel">{{ filterLabel }}</span></span
      >
    </div>
    <!-- 两个滑块共享模板。数值标签跟随服务端最终亮度，设备离线时禁用输入。 -->
    <div
      v-for="channel in ['led', 'ir'] as const"
      :key="channel"
      class="light-row"
      :id="channel + 'Row'"
      :style="sliderColors(channel, store.deviceState[channel] ?? 0)"
      :data-lit="(store.deviceState[channel] ?? 0) > 0"
    >
      <svg class="ic"><use :href="channelIcons[channel]" /></svg
      ><label :for="channel">{{ channel.toUpperCase() }}</label>
      <input
        class="range"
        :id="channel"
        type="range"
        min="0"
        max="100"
        :value="store.deviceState[channel] ?? 0"
        :disabled="!store.controlsEnabled"
        @input="setBrightness(channel, $event)"
      />
      <output :id="channel + 'Val'">
        <template v-if="store.deviceState[channel] !== null">{{ store.deviceState[channel] }}%</template>
        <template v-else>—</template>
      </output>
    </div>
  </section>
</template>
