<!-- 浏览器媒体统计与 Linux Wi-Fi 独立采样，缺测时使用横线。 -->
<script setup lang="ts">
import { useDashboard } from '@/stores/dashboard'
import { computed } from 'vue'
import type { MediaStats } from '@/types'

defineProps<{ stats: MediaStats }>()

// ==================== 网络状态 ====================
const store = useDashboard()
const systemMetrics = computed(() => store.systemState)
// 按 −55 和 −65 dBm 划分三档，控制图标颜色及亮起的弧线数量。
const wifiSignal = computed(() => {
  const { rssi } = systemMetrics.value
  if (rssi === null) return { level: 0, color: '#8996a6' }
  if (rssi >= -55) return { level: 4, color: '#77dbba' }
  if (rssi >= -65) return { level: 3, color: '#93c7fc' }
  return { level: 2, color: '#ffc079' }
})
// 未点亮的信号弧保留淡色轮廓。
function arcOpacity(level: number) {
  if (wifiSignal.value.level >= level) return 1
  return 0.22
}
</script>
<template>
  <!-- ==================== 网络统计 ==================== -->
  <div class="media-stats" id="stats" aria-label="视频与网络统计">
    <div class="stat-group">
      <span title="浏览器每秒解码的视频帧数"
        ><svg class="ic" viewBox="0 0 24 24">
          <rect x="7" y="4" width="14" height="13" rx="2" />
          <path d="M3 8v10a3 3 0 0 0 3 3h11M11 9h6m-6 4h4" /></svg
        ><em>帧率</em><b id="fps">{{ stats.fps ?? '—' }} FPS</b></span
      >
      <span title="浏览器到媒体服务器的网络往返时间，不代表采集到显示的完整延迟"
        ><svg class="ic"><use href="#latency" /></svg><em class="always">RTT</em
        ><b id="delay">{{ stats.rttMs ?? '—' }} ms</b></span
      >
    </div>
    <div class="stat-group">
      <span title="Wi-Fi 接收信号强度。负值越接近 0，信号越强。"
        ><svg id="wifiBars" :style="{ color: wifiSignal.color }" class="ic" viewBox="0 0 24 24">
          <circle cx="12" cy="19.5" r="1.5" fill="currentColor" stroke="none" />
          <path d="M8.5 16a5.2 5.2 0 0 1 7 0" />
          <path :opacity="arcOpacity(3)" d="M5.4 12.6a10 10 0 0 1 13.2 0" />
          <path :opacity="arcOpacity(4)" d="M2.2 9a15 15 0 0 1 19.6 0" /></svg
        ><em>Wi-Fi</em><b id="rssi">{{ systemMetrics.rssi ?? '—' }} dBm</b></span
      >
      <span title="视频接收码率，每秒接收的视频数据量"
        ><svg class="ic" viewBox="0 0 24 24"><path d="M12 3v13m-6-6 6 6 6-6M4 17v3h16v-3" /></svg
        ><em>码率</em><b id="mbps">{{ stats.mbps ?? '—' }} Mbps</b
        ><svg id="history" viewBox="0 0 62 20" aria-hidden="true"></svg></span>
    </div>
  </div>
</template>
