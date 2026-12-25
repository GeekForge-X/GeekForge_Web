<!-- 音频偏好按作用端分组。设备只提交被修改的字段。 -->
<script setup lang="ts">
import { ref, watch } from 'vue'
import { useDashboard } from '@/stores/dashboard'
import { actualAudio, algorithms, defaults, localAudio, supported } from '@/services/talk'
import { requestMedia } from '@/services/media'

// ==================== 音频配置 ====================
const store = useDashboard()
const labels = {
  echoCancellation: '回声消除',
  noiseSuppression: '噪声抑制',
  autoGainControl: '自动增益',
}
const boardLabels = {
  echo_cancellation: '回声消除',
  noise_suppression: '噪声抑制',
  auto_gain_control: '自动增益',
  high_pass_filter: '高通滤波',
}
const boardDefaults = {
  microphone_gain: 100,
  speaker_volume: 50,
  noise_suppression_level: 'moderate',
  echo_cancellation: true,
  noise_suppression: true,
  auto_gain_control: false,
  high_pass_filter: true,
}
// 能力仅在媒体进程运行后可知，不能回写。
type Settings = typeof boardDefaults
type Snapshot = Settings & {
  capabilities: { dsp: boolean; probe: boolean; playback: boolean } | null
}
const board = ref<Snapshot>()
const expanded = ref(false)
const error = ref('')
let pending: Partial<Settings> = {}
let saving = false
let timer = 0
let revision = 0

// 重新展开时读取当前设备参数，忽略过期响应。
async function readBoard() {
  if (saving || Object.keys(pending).length) return
  const current = ++revision
  board.value = undefined
  if (!expanded.value || !store.deviceOnline) return
  try {
    const snapshot = await requestMedia<Snapshot>(store.clientId, 'audio')
    if (current !== revision) return
    board.value = snapshot
    error.value = ''
  } catch {
    if (current === revision) error.value = '无法读取设备音频设置'
  }
}
watch([expanded, () => store.deviceOnline], readBoard)

// 合并连续拖动，慢请求期间不并发覆盖设置。
function queue(changes: Partial<Settings>) {
  if (!board.value) return
  revision++
  Object.assign(board.value, changes)
  Object.assign(pending, changes)
  if (!timer && !saving) timer = window.setTimeout(save, 180)
}

// 失败时清空未保存的数值，重新展开后再读取。
async function save() {
  timer = 0
  saving = true
  const changes = pending
  pending = {}
  try {
    const result = await requestMedia<Snapshot>(store.clientId, 'audio', 'PATCH', changes)
    board.value = { ...result, ...pending }
    error.value = ''
  } catch {
    error.value = '音频设置保存失败，请重新展开核对'
    board.value = undefined
    pending = {}
  } finally {
    saving = false
    if (Object.keys(pending).length) timer = window.setTimeout(save, 180)
  }
}

// 默认值与 FastAPI 一致，不改变播放和对讲的开关状态。
function resetAudio() {
  Object.assign(localAudio, defaults)
  if (board.value) queue(boardDefaults)
}
</script>

<template>
  <details class="audio" @toggle="expanded = ($event.target as HTMLDetailsElement).open">
    <summary>音频设置</summary>
    <h3>本地音频</h3>
    <label
      >麦克风增益<input v-model.number="localAudio.gain" type="range" max="200" />{{
        localAudio.gain
      }}%</label
    >
    <label
      >播放音量<input v-model.number="localAudio.playback" type="range" />{{
        localAudio.playback
      }}%</label
    >
    <small v-if="localAudio.gain > 100">增益过高可能失真，建议佩戴耳机</small>
    <label v-for="key in algorithms" :key="key">
      {{ labels[key] }}
      <small v-if="!supported[key]">浏览器不支持</small>
      <small v-else-if="actualAudio && actualAudio[key] == null">实际状态未知</small>
      <small v-else-if="actualAudio && actualAudio[key] !== localAudio[key]">
        <template v-if="actualAudio[key]">实际开启</template><template v-else>实际关闭</template>
      </small>
      <input v-model="localAudio[key]" type="checkbox" :disabled="!supported[key]" />
    </label>
    <h3>设备音频</h3>
    <small v-if="error">{{ error }}</small>
    <small v-else-if="!board">等待设备音频配置</small>
    <template v-else>
      <small v-if="!board.capabilities">媒体运行后重新展开可查看处理能力</small>
      <small
        v-else-if="
          !board.capabilities.dsp || !board.capabilities.probe || !board.capabilities.playback
        "
      >
        设备缺少部分音频能力，相关选项不可用
      </small>
      <label v-for="key in ['microphone_gain', 'speaker_volume'] as const" :key="key">
        <template v-if="key === 'microphone_gain'">麦克风增益</template
        ><template v-else>扬声器音量</template>
        <input
          v-model.number="board[key]"
          type="range"
          :disabled="
            board[key] == null ||
            (key === 'speaker_volume' && board.capabilities?.playback === false)
          "
          @input="queue({ [key]: ($event.target as HTMLInputElement).valueAsNumber })"
        />
        {{ board[key] }}%
      </label>
      <label v-for="(label, key) in boardLabels" :key="key">
        {{ label }}
        <input
          v-model="board[key]"
          type="checkbox"
          :disabled="
            board.capabilities?.dsp === false ||
            (key === 'echo_cancellation' && board.capabilities?.probe === false)
          "
          @change="queue({ [key]: board[key] })"
        />
      </label>
      <label
        >降噪等级
        <select
          v-model="board.noise_suppression_level"
          :disabled="!board.noise_suppression || board.capabilities?.dsp === false"
          @change="queue({ noise_suppression_level: board.noise_suppression_level })"
        >
          <option value="low">低</option>
          <option value="moderate">中</option>
          <option value="high">高</option>
          <option value="very-high">极高</option>
        </select>
      </label>
    </template>
    <button class="ghost" @click="resetAudio">恢复默认音频设置</button>
  </details>
</template>

<style scoped>
/* ==================== 音频设置 ==================== */
.audio {
  border-block: 1px solid #39414c;
  margin: 14px 0;
  padding: 12px 0;
  font-size: 14px;
}
summary {
  cursor: pointer;
}
h3 {
  color: #73decb;
  font-size: 13px;
  margin: 16px 0 6px;
}
label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  min-height: 32px;
  font-variant-numeric: tabular-nums;
}
input {
  accent-color: #73decb;
  cursor: pointer;
}
input[type='range'] {
  flex: 1;
  min-width: 40px;
}
small {
  color: #abb6c5;
}
button {
  margin-top: 12px;
  width: 100%;
}
</style>
