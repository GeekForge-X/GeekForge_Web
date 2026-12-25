<script setup lang="ts">
import { useDashboard } from '@/stores/dashboard'
import type { VisionModel } from '@/types'
import { computed, ref, watch } from 'vue'
import { setVision } from '@/services/media'

const store = useDashboard()
const pending = ref(false)
const models: Record<VisionModel, string> = {
  yolov8: 'YOLOv8 目标检测',
  retinaface: 'RetinaFace 人脸检测',
  yolov8_pose: 'YOLOv8-Pose 姿态估计',
  yolov8_seg: 'YOLOv8-Seg 实例分割',
}
const selected = ref<VisionModel>(store.visionState.model)
watch(() => store.visionState.model, (model) => {
  if (store.visionState.enabled) selected.value = model
})

async function switchModel() {
  if (store.visionState.enabled) await updateVision(true)
}

async function updateVision(enabled: boolean) {
  pending.value = true
  try {
    await setVision(store.clientId, enabled, selected.value)
  } catch (error) {
    if (store.visionState.enabled) selected.value = store.visionState.model
    if (error instanceof Error) store.showError(error.message)
  } finally {
    pending.value = false
  }
}

const visionDescription = computed(() => {
  if (!store.visionState.running) return '请先打开音视频'
  if (store.visionState.error) return '检测启动或运行失败'
  if (store.visionState.status === 'starting') return '等待首帧检测结果' 
  if (store.visionState.status === 'live') {
    return `实时检测 · ${store.visionState.detections.length} 个目标`
  }
  if (store.visionState.status === 'stale') return '检测数据过期'
  return '视觉算法已关闭'
})
</script>
<template>
  <!-- ==================== 视觉算法面板 ==================== -->
  <section class="section">
    <div class="heading">
      <svg class="ic"><use href="#vision" /></svg>视觉算法
    </div>
    <div class="vision-panel" id="visionPanel">
      <div class="model-row">
        <svg
          width="30"
          height="30"
          viewBox="0 0 32 32"
          fill="none"
          stroke-width="1.6"
          aria-hidden="true"
        >
          <path
            stroke="#8dbdf9"
            d="M11 4H6Q4 4 4 6V11M21 4H26Q28 4 28 6V11M4 21V26Q4 28 6 28H11M21 28H26Q28 28 28 26V21"
          />
          <rect x="9" y="9" width="11" height="9" rx="1" fill="#83b9ff33" stroke="#8dbdf9" />
          <rect x="15" y="14" width="8" height="9" rx="1" fill="#244644" stroke="#6fdac3" />
        </svg>
        <div class="algo-choice">
          <select
            id="algo"
            aria-label="选择视觉算法"
            v-model="selected"
            :disabled="pending"
            @change="switchModel"
          >
            <option v-for="(title, id) in models" :key="id" :value="id">{{ title }}</option>
          </select>
          <small id="algoDesc">{{ visionDescription }}</small>
        </div>
        <button
          id="algoToggle"
          class="switch"
          role="switch"
          aria-label="启用所选视觉算法"
          :aria-checked="store.visionState.enabled"
          :class="{ active: store.visionState.enabled }"
          :disabled="pending || !store.visionState.running"
          @click="updateVision(!store.visionState.enabled)"
        ></button>
      </div>
      <div id="algoNote" aria-live="polite">
        {{ store.visionState.error || models[selected] }}
      </div>
    </div>
  </section>
</template>
