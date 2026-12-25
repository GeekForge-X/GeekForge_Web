// 系统面板、照明滑块和车模灯珠共享的颜色工具。
// 各通道在关闭、半亮和全亮时的 RGB 色值。
const warmWhite = [
  [98, 109, 123],
  [227, 199, 142],
  [255, 253, 238],
]
const infrared = [
  [98, 109, 123],
  [199, 77, 94],
  [255, 93, 111],
]

// 按比例 t（调用方通常传 0–1）逐通道插值，返回 CSS 可用的 RGB 字符串。
export const blend = (start: number[], end: number[], t: number) =>
  'rgb(' + start.map((x, i) => Math.round(x + (end[i]! - x) * t)).join(',') + ')'
// 按灯种选择暖白或红外色阶。归一化亮度 t 在 0.5 处分段，滑块暗端使用较小的 t。
export function lampColor(id: string, t: number) {
  let stops = infrared
  if (id === 'led') stops = warmWhite
  if (t < 0.5) return blend(stops[0]!, stops[1]!, t * 2)
  return blend(stops[1]!, stops[2]!, 2 * t - 1)
}
