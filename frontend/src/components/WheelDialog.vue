<!-- RobotPanel 的轮组参数弹窗。配置经 props 传入，草稿仅在本地编辑，保存时由 Pinia 调用配置接口。 -->
<script setup lang="ts">
import { useDashboard } from '@/stores/dashboard'
import { computed, ref, watch } from 'vue'
import type { ConfigSnapshot, DriveSettings } from '@/types'

// ==================== 参数草稿与校验 ====================
const store = useDashboard()
const props = defineProps<{ config: ConfigSnapshot }>()
// driveDialog 指向原生弹窗。复制三个数值，避免 v-model 改写已生效配置。
const driveDialog = ref<HTMLDialogElement>()
const driveDraft = ref<DriveSettings>({ ...props.config.drive })
// isSaving 防止重复提交，saveError 显示本次请求失败原因。
const isSaving = ref(false),
  saveError = ref('')
// 设备上限来自只读配置（RPM），不能通过草稿提高。
const motorRpmLimit = computed(() => props.config.device.motor_max_rpm)
// 前端预检返回第一条提示或空字符串，最终仍由后端校验有限数值、范围和转速关系。
const validationError = computed(() => {
  const { max_speed_ratio: speedRatio, turn_ratio: turnRatio, spin_rpm: spinRpm } = driveDraft.value
  if (![speedRatio, turnRatio, spinRpm].every(Number.isFinite)) return '请填写三个有效数值'
  if (!store.deviceOnline || !(motorRpmLimit.value > 0)) return '设备配置未同步'
  if (speedRatio < 0 || speedRatio > 1) return '最大行驶速度比必须在 0–1 之间'
  if (turnRatio < 0 || turnRatio > 1) return '转向差速比必须在 0–1 之间'
  if (spinRpm < 0 || spinRpm > motorRpmLimit.value) return '自转转速超出设备范围'
  return ''
})
// 复制当前值或受限默认值到草稿，清除上次请求错误，不发送请求。
function fillDriveDraft(drive: DriveSettings) {
  driveDraft.value = { ...drive }
  saveError.value = ''
}
// 设备限速变化时丢弃已过期的草稿，避免沿用旧范围提交。
watch(motorRpmLimit, () => fillDriveDraft(props.config.drive))
// 滑块使用百分数，草稿和提交数据保持 0–1 比例。
function setRatio(field: 'max_speed_ratio' | 'turn_ratio', event: Event) {
  driveDraft.value[field] = (event.target as HTMLInputElement).valueAsNumber / 100
}
const driveLimit = computed(() => +(driveDraft.value.max_speed_ratio * motorRpmLimit.value).toFixed(2))
defineExpose({
  // 父组件通过 settingsDialog 引用调用公开的 open，每次都以最新生效值重新填表。
  open() {
    fillDriveDraft(props.config.drive)
    driveDialog.value?.showModal()
  },
})
// 合法且未提交时才保存，成功关闭，失败保留草稿并展示服务端错误。
async function submitDriveSettings() {
  if (validationError.value || isSaving.value) return
  isSaving.value = true
  try {
    await store.saveDriveSettings(driveDraft.value)
    driveDialog.value?.close()
  } catch (e) {
    if (e instanceof Error) saveError.value = e.message
    else saveError.value = '无法保存，请检查连接'
  } finally {
    isSaving.value = false
  }
}
</script>
<template>
  <!-- ==================== 轮组参数弹窗 ==================== -->
  <!-- 保存期间阻止原生取消操作。输入新值时清除旧的请求错误。 -->
  <dialog
    id="wheelDialog"
    ref="driveDialog"
    @cancel="isSaving && $event.preventDefault()"
    aria-labelledby="wheelTitle"
  >
    <form id="wheelForm" @submit.prevent="submitDriveSettings" @input="saveError = ''">
      <h2 id="wheelTitle">轮组参数</h2>
      <!-- 行驶与自转分别受设备上限约束，拖动滑块只改变本地草稿。 -->
      <div class="field19">
        <label for="speedRatio">最大行驶速度<small>{{ driveLimit }} / {{ motorRpmLimit }} RPM</small></label>
        <div>
          <input
            id="speedRatio"
            type="range"
            min="0"
            max="100"
            step="1"
            :value="Math.round(driveDraft.max_speed_ratio * 100)"
            @input="setRatio('max_speed_ratio', $event)"
          />
          <span>{{ Math.round(driveDraft.max_speed_ratio * 100) }}%</span>
        </div>
      </div>
      <div class="field19">
        <label for="turnRatio">转向差速比<small>内侧转速 ÷ 外侧转速</small></label>
        <div>
          <input
            id="turnRatio"
            type="range"
            min="0"
            max="100"
            step="1"
            :value="Math.round(driveDraft.turn_ratio * 100)"
            @input="setRatio('turn_ratio', $event)"
          />
          <span>{{ Math.round(driveDraft.turn_ratio * 100) }}%</span>
        </div>
      </div>
      <div class="field19">
        <label for="spinRpm">原地自转转速<small>设备上限 {{ motorRpmLimit }} RPM</small></label>
        <div>
          <input
            id="spinRpm"
            v-model.number="driveDraft.spin_rpm"
            type="range"
            min="0"
            :max="motorRpmLimit"
            step="1"
          />
          <span>{{ driveDraft.spin_rpm }} RPM</span>
        </div>
      </div>
      <!-- 优先显示本地校验结果，其次显示请求错误。 -->
      <div id="wheelHint" role="status" :class="{ invalid: validationError || saveError }">
        {{ validationError || saveError || '仅保存当前底盘的操作参数' }}
      </div>
      <!-- 恢复默认只填表，取消直接关闭，只有提交表单才调用保存。 -->
      <footer>
        <button
          id="defaults"
          :disabled="isSaving"
          @click="fillDriveDraft(config.defaults)"
          type="button"
        >
          恢复默认</button
        ><button id="cancelWheel" :disabled="isSaving" @click="driveDialog?.close()" type="button">
          取消</button
        ><button
          class="primary"
          :disabled="isSaving || !!validationError || !store.deviceOnline"
          type="submit"
        >
          保存
        </button>
      </footer>
    </form>
  </dialog>
</template>
