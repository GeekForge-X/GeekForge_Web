// 使用项目已有 Vite 加载带路径别名的音频模块，不启动监听端口。
import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createServer } from 'vite'

const server = await createServer({ server: { middlewareMode: true, hmr: false } })
after(() => server.close())
const talk = await server.ssrLoadModule('/src/services/talk.ts')

test('默认音量和算法偏好不包含开启状态', () => {
  assert.deepEqual(talk.defaults, {
    gain: 100, playback: 100, echoCancellation: true, noiseSuppression: true, autoGainControl: true,
  })
})

test('采集只包含浏览器支持的处理项，不强制硬件格式', () => {
  talk.supported.noiseSuppression = true
  talk.localAudio.noiseSuppression = false
  assert.deepEqual(talk.microphoneConstraints(), {
    sampleRate: { ideal: 48000 }, channelCount: { ideal: 1 }, noiseSuppression: false,
  })
})

test('区分拒绝授权、设备缺失、占用及对讲冲突', () => {
  assert.match(talk.talkError(new DOMException('', 'NotAllowedError')), /拒绝/)
  assert.match(talk.talkError(new DOMException('', 'NotFoundError')), /未找到/)
  assert.match(talk.talkError(new DOMException('', 'NotReadableError')), /占用/)
  assert.equal(talk.talkError(new Error('已有对讲会话')), '已有对讲会话')
})
