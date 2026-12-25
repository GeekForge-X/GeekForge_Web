<!-- 首页由根路由加载，组装顶部状态、设备侧栏、视频区和系统面板，统一管理 Pinia 通信生命周期。 -->
<script setup lang="ts">
import { useDashboard } from '@/stores/dashboard'
import { computed, onBeforeUnmount, onMounted } from 'vue'
import IconSprite from './components/IconSprite.vue'
import TopBar from './components/TopBar.vue'
import RobotPanel from './components/RobotPanel.vue'
import LightPanel from './components/LightPanel.vue'
import VisionPanel from './components/VisionPanel.vue'
import VideoPanel from './components/VideoPanel.vue'
import SystemBoard from './components/SystemBoard.vue'
// V23 全局样式同时覆盖模板和 model.ts 动态插入的 SVG 元素。
import '@/assets/v23.css'

// ==================== 页面状态与生命周期 ====================
const store = useDashboard()
// 停止时弱化车模与 HUD 共用的运动颜色。
const motionColor = computed(() => {
  if (store.controlState.motion_action === 'stop') return '#a5b1be'
  return '#73decb'
})
// 保存 start 返回的清理函数，避免离开页面后仍采集输入或自动重连。
let stopDashboard: (() => void) | undefined
// 子组件已挂载后才启动配置请求、两条连接与本地采集。
onMounted(() => (stopDashboard = store.startDashboard()))
// 卸载前释放本页持有的资源。
onBeforeUnmount(() => stopDashboard?.())
</script>
<template>
  <!-- ==================== 首页布局 ==================== -->
  <!-- 图标库只挂载一次，供顶栏及各面板通过 SVG use 引用。 -->
  <IconSprite /><TopBar />
  <!-- 工作区统一提供运动颜色，车模箭头和视频 HUD 共享动作状态。 -->
  <main class="workspace" :style="{ '--move-color': motionColor }">
    <!-- 左栏等配置就绪后绘制车模。底盘标识改变时重建 RobotPanel。 -->
    <aside class="panel left">
      <RobotPanel v-if="store.config" :key="store.config.device.chassis" :config="store.config" />
      <section v-else class="section">{{ store.feedbackLabel }}</section>
      <LightPanel /><VisionPanel />
    </aside>
    <!-- 视频区包含网络统计、画面、刻度和工具栏。 -->
    <VideoPanel />
  </main>
  <!-- 底部监控和跨面板错误提示。 -->
  <SystemBoard />
  <div v-if="store.error" class="status-error" role="alert">{{ store.error }}</div>
</template>
