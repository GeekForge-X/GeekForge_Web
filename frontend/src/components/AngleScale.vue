<!-- 视频 HUD 的单轴刻度。VideoPanel 分别传入 pan、tilt，两个实例与车模读取同一份 Pinia 相对姿态。 -->
<script setup lang="ts">
import { useDashboard } from '@/stores/dashboard'
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'

// ==================== 刻度配置与反馈 ====================
const store = useDashboard()
// 父组件在配置加载后创建实例，每个实例固定显示一个轴。
const props = defineProps<{ axis: 'pan' | 'tilt' }>()
const isPanAxis = props.axis === 'pan'
// V23 视觉参数。factor 为滚筒放大倍数，major、half、step 分别为主刻度间隔、可见半范围和细分步长（°）。
const { factor, major, half, step, labelLimit, fadeRange, radiusRatio, rotate, label } = {
  pan: {
    factor: 2.17,
    major: 10,
    half: 35,
    step: 2.5,
    labelLimit: 21,
    fadeRange: 6,
    radiusRatio: 0.63,
    rotate: 'translateX(-50%) rotateY(',
    label: '水平',
  },
  tilt: {
    factor: 1.81,
    major: 15,
    half: 34,
    step: 5,
    labelLimit: 22,
    fadeRange: 10,
    radiusRatio: 0.66,
    rotate: 'translateY(-50%) rotateX(',
    label: '俯仰',
  },
}[props.axis]
// 相对角随设备反馈变化，水平已在仓库完成反向和齿比换算。
const relativeAngle = computed(() => store.relativeGimbalAngles![props.axis])
// 格式化带方向符号的角度，零值不带加号。
function formatAngle(angleDeg: number) {
  if (angleDeg > 0) return '+' + angleDeg + '°'
  return angleDeg + '°'
}
// 绝对限位换算成相对显示范围。水平反向使上限对应最小显示角。
const limits = computed(() => {
  const axis = store.config!.device[props.axis]
  const first = store.estimateAngle(props.axis, axis.min)
  const last = store.estimateAngle(props.axis, axis.max)
  return { min: Math.min(first, last), max: Math.max(first, last) }
})
// 按步长生成范围内的刻度，另行加入两个真实端点并去重，端点始终显示标签。
const ticks = computed(() => {
  const { min, max } = limits.value
  const angles = new Set([min, max])
  for (let angleDeg = Math.ceil(min / step) * step; angleDeg <= max; angleDeg += step) angles.add(angleDeg)
  return [...angles]
    .sort((a, b) => a - b)
    .map((angleDeg) => ({
      angleDeg,
      limit: angleDeg === min || angleDeg === max,
      major: angleDeg % major === 0 || angleDeg === min || angleDeg === max,
    }))
})
// 测量水平宽度或垂直高度（像素），供模板计算虚拟滚筒半径和透视距离。
const scaleElement = ref<HTMLElement>()
const scaleSizePx = ref(0)
const scaleObserver = new ResizeObserver(() => {
  if (isPanAxis) scaleSizePx.value = scaleElement.value!.clientWidth
  else scaleSizePx.value = scaleElement.value!.clientHeight
})
// 挂载后容器才可测量。
onMounted(() => scaleObserver.observe(scaleElement.value!))
// 卸载时停止尺寸观察，避免继续访问旧节点。
onBeforeUnmount(() => scaleObserver.disconnect())
// 根据刻度与当前角度的差值返回 0–1 透明度，数字标签比刻度线更早淡出。
function tickOpacity(angleDeg: number, label = false) {
  const delta = Math.abs(angleDeg - relativeAngle.value)
  let opacity = (half - delta) / fadeRange
  if (label) opacity = (labelLimit - delta) / 4
  return Math.max(0, Math.min(1, opacity))
}
// 抵消大部分滚筒旋转，使角度标签尽量面向观察者。
function transform(angleDeg: number) {
  return rotate + (relativeAngle.value - angleDeg) * factor * 0.86 + 'deg)'
}
// 水平读数保留至 0.1°，俯仰显示整数度，不改变模型使用的原始精度。
const angleReadout = computed(() => {
  if (isPanAxis) return formatAngle(+relativeAngle.value.toFixed(1))
  return formatAngle(Math.round(relativeAngle.value))
})
</script>
<template>
  <!-- ==================== 角度刻度 ==================== -->
  <div
    ref="scaleElement"
    :class="axis + '-scale'"
    :id="axis + 'Scale'"
    title="根据舵机软件输出估算，安装零位与方向待校准"
    role="img"
    :aria-label="
      label +
      '估算角度 ' +
      angleReadout +
      '，范围 ' +
      formatAngle(limits.min) +
      ' 至 ' +
      formatAngle(limits.max)
    "
  >
    <!-- 滚动层随相对姿态旋转，每个刻度按自身角度定位。 -->
    <div
      class="hud-drum"
      :id="axis + 'Drum'"
      :style="{ '--r': scaleSizePx * radiusRatio + 'px', perspective: scaleSizePx * 1.22 + 'px' }"
    >
      <div
        class="drum-rotor"
        :id="axis + 'Rotor'"
        :style="{ '--rotation': -relativeAngle * factor + 'deg' }"
      >
        <div
          v-for="tick in ticks"
          :key="tick.angleDeg"
          class="drum-tick"
          :class="{ major: tick.major, limit: tick.limit }"
          :style="{ '--angle': tick.angleDeg * factor + 'deg', opacity: tickOpacity(tick.angleDeg) }"
        >
          <i></i
          ><span
            v-if="tick.major"
            :style="{ opacity: tickOpacity(tick.angleDeg, true), transform: transform(tick.angleDeg) }"
            >{{ formatAngle(+tick.angleDeg.toFixed(1)) }}</span
          >
        </div>
      </div>
    </div>
    <!-- 固定指针及读数，到达任一限位时变色。 -->
    <div
      class="hud-index"
      :class="{ 'at-limit': relativeAngle === limits.min || relativeAngle === limits.max }"
      :id="axis + 'Index'"
    >
      <span :id="axis + 'Readout'">{{ angleReadout }}</span><i class="index-arrow"></i>
    </div>
  </div>
</template>
