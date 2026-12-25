// 独立对讲上行。页面只保存本次使用的音量与算法偏好。
import { onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useDashboard } from '@/stores/dashboard'
import { requestMedia } from './media'

// ==================== 浏览器采集 ====================
export const defaults = {
  playback: 100,
  gain: 100,
  echoCancellation: true,
  noiseSuppression: true,
  autoGainControl: true,
}
export const localAudio = reactive({ ...defaults })
export const algorithms = ['echoCancellation', 'noiseSuppression', 'autoGainControl'] as const
export const supported = navigator.mediaDevices?.getSupportedConstraints?.() ?? {}
export const actualAudio = ref<MediaTrackSettings>()

// 允许硬件使用其他采样格式，以实际设置为准。
export function microphoneConstraints() {
  const audio: MediaTrackConstraints = { channelCount: { ideal: 1 }, sampleRate: { ideal: 48000 } }
  for (const key of algorithms) {
    if (supported[key]) audio[key] = localAudio[key]
  }
  return audio
}

// 授权前枚举结果可能不完整，点击后以采集错误为准。
export function talkError(error: unknown) {
  if (error instanceof DOMException) {
    switch (error.name) {
      case 'NotAllowedError':
        return '麦克风权限被拒绝，请检查网站及系统权限'
      case 'NotFoundError':
        return '未找到麦克风'
      case 'NotReadableError':
        return '麦克风被占用或不可用'
      case 'OverconstrainedError':
        return '麦克风不支持所选参数'
      case 'AbortError':
        return '麦克风采集已中断'
    }
  }
  if (error instanceof Error) return error.message
  return '麦克风启动失败'
}

// ==================== 对讲会话 ====================
// 工具栏独立持有上行连接，视频切档不会销毁此会话。
export function useTalk() {
  const store = useDashboard()
  let unavailable = ''
  if (!window.isSecureContext) unavailable = '请使用可信 HTTPS 访问麦克风'
  else if (
    !navigator.mediaDevices?.getUserMedia ||
    !window.RTCPeerConnection ||
    !window.AudioContext
  ) {
    unavailable = '浏览器不支持麦克风对讲'
  }
  const phase = ref('关闭')
  let microphone: MediaStreamTrack | undefined
  let source: MediaStreamAudioSourceNode | undefined
  let processingRevision = 0
  let gain: GainNode | undefined
  let release: (() => Promise<void>) | undefined
  let requesting = false
  let stopPending = false
  let stopping: Promise<void> | undefined

  // 离线时停止请求可能未送达。恢复网络只补发停止，不恢复采集。
  async function stopBoard() {
    if (stopping) return
    if (!stopPending || !navigator.onLine || !store.deviceOnline) return
    stopping = requestMedia<void>(store.clientId, 'talk/stop', 'POST')
    try {
      await stopping
      stopPending = false
    } catch (error) {
      store.showError(talkError(error))
    } finally {
      stopping = undefined
    }
  }

  // 在原始采集轨道应用算法，手动增益位于自动增益之后。
  watch(
    () => algorithms.map((key) => localAudio[key]),
    async (_, __, cleanup) => {
      const revision = ++processingRevision
      const track = microphone
      if (!track) return
      // 拖动或连续切换时只对最后一组偏好执行采集替换。
      const timer = window.setTimeout(() => void updateCapture(track, revision), 180)
      cleanup(() => clearTimeout(timer))
    },
  )

  // Chrome 可能接受 applyConstraints 却忽略部分布尔值。用新源接入原有增益节点。
  async function updateCapture(track: MediaStreamTrack, revision: number) {
    const audio = microphoneConstraints()
    try {
      try {
        await track.applyConstraints(audio)
      } catch {
        // 无法热更新时仍尝试重新采集。
      }
      if (track !== microphone || revision !== processingRevision) return
      const settings = track.getSettings()
      actualAudio.value = settings
      if (!algorithms.some((key) => supported[key] && settings[key] !== localAudio[key])) return
      const stream = await navigator.mediaDevices.getUserMedia({ video: false, audio })
      const replacement = stream.getAudioTracks()[0]
      if (!replacement) return
      try {
        if (track !== microphone || revision !== processingRevision || !gain || !source) return
        const next = (gain.context as AudioContext).createMediaStreamSource(stream)
        next.connect(gain)
        source.disconnect()
        source = next
        replacement.onended = track.onended
        microphone = replacement
        track.stop()
        actualAudio.value = replacement.getSettings()
      } finally {
        if (replacement !== microphone) replacement.stop()
      }
    } catch (error) {
      if (track === microphone) store.showError(talkError(error))
    }
  }
  watch(
    () => localAudio.gain,
    (percent) => {
      if (gain) gain.gain.setTargetAtTime(percent / 100, gain.context.currentTime, 0.01)
    },
  )

  // 每次开启独立闭包，迟到的权限结果只释放自己的轨道。
  async function toggleTalk() {
    if (release) return release()
    if (requesting) return store.showError('请先处理浏览器授权窗口')
    if (unavailable) return store.showError(unavailable)
    if (!store.deviceOnline) return store.showError('设备通道离线')
    if (stopPending) {
      void stopBoard()
      return store.showError('正在清理上次对讲，请稍后重试')
    }
    let context: AudioContext | undefined
    let output: MediaStreamAudioDestinationNode | undefined
    let peer: RTCPeerConnection | undefined
    let submission: Promise<{ sdp: string }> | undefined
    let timer = 0
    let cancelled = false
    let finishIce: (() => void) | undefined

    // 立即停采，等待成功的在途启动请求后再停止板端，避免冲突时误停其他会话。
    async function stop() {
      if (cancelled) return
      cancelled = true
      phase.value = '停止中'
      clearTimeout(timer)
      finishIce?.()
      microphone?.stop()
      microphone = undefined
      actualAudio.value = undefined
      source?.disconnect()
      source = undefined
      gain?.disconnect()
      gain = undefined
      output?.stream.getTracks().forEach((track) => track.stop())
      peer?.close()
      void context?.close()
      try {
        if (submission && (await submission.catch(() => null))) {
          stopPending = true
          await stopBoard()
        }
      } catch (error) {
        store.showError(talkError(error))
      } finally {
        phase.value = '关闭'
        release = undefined
      }
    }

    // 忽略旧会话的迟到错误。
    function fail(error: unknown) {
      if (cancelled) return
      void stop()
      store.showError(talkError(error))
    }

    // 板端确认收到 PCM 后才显示绿色。
    async function monitor() {
      try {
        const status = await requestMedia<{ state: string; detail: string }>(store.clientId, 'talk')
        if (cancelled) return
        if (['error', 'idle'].includes(status.state))
          throw new Error(status.detail || '板端对讲已停止')
        if (status.state === 'playing') phase.value = '播放中'
        else phase.value = '连接中'
        timer = window.setTimeout(monitor, 1000)
      } catch (error) {
        fail(error)
      }
    }

    // ==================== 采集与协商 ====================
    release = stop
    phase.value = '等待授权'
    try {
      context = new AudioContext({ latencyHint: 'interactive' })
      void context.resume().catch(fail)
      requesting = true
      const stream = await navigator.mediaDevices
        .getUserMedia({ video: false, audio: microphoneConstraints() })
        .finally(() => {
          requesting = false
        })
      if (cancelled) {
        stream.getTracks().forEach((track) => track.stop())
        return
      }
      phase.value = '连接中'
      microphone = stream.getAudioTracks()[0]
      if (!microphone) throw new Error('未找到音轨')
      microphone.onended = () => fail(new Error('麦克风已断开'))
      actualAudio.value = microphone.getSettings()
      gain = context.createGain()
      gain.gain.value = localAudio.gain / 100
      output = context.createMediaStreamDestination()
      output.channelCount = 1
      source = context.createMediaStreamSource(stream)
      source.connect(gain).connect(output)
      const connection = new RTCPeerConnection({ iceServers: [] })
      peer = connection
      connection.onconnectionstatechange = () => {
        if (['failed', 'disconnected'].includes(connection.connectionState))
          fail(new Error('对讲连接中断'))
      }
      const track = output.stream.getAudioTracks()[0]
      if (!track) throw new Error('无法生成上行音轨')
      connection.addTransceiver(track, {
        direction: 'sendonly',
        streams: [output.stream],
        sendEncodings: [{ maxBitrate: 32000 }],
      })
      await connection.setLocalDescription(await connection.createOffer())
      if (cancelled) return
      if (connection.iceGatheringState !== 'complete') {
        await new Promise<void>((resolve) => {
          finishIce = resolve
          timer = window.setTimeout(resolve, 2000)
          connection.onicegatheringstatechange = () => {
            if (connection.iceGatheringState === 'complete') resolve()
          }
        })
        clearTimeout(timer)
      }
      if (cancelled) return
      const sdp = connection.localDescription?.sdp
      if (!sdp?.toLowerCase().includes(' opus/48000')) throw new Error('浏览器未提供 Opus 音频')
      submission = requestMedia(store.clientId, 'talk', 'POST', { sdp })
      const answer = await submission
      if (cancelled) return
      await connection.setRemoteDescription({ type: 'answer', sdp: answer.sdp })
      if (!cancelled) void monitor()
    } catch (error) {
      fail(error)
    }
  }

  // ==================== 页面退出与断线 ====================
  function disconnect() {
    void release?.()
  }
  watch(
    () => store.deviceOnline,
    (online) => {
      if (!online) disconnect()
      else void stopBoard()
    },
  )
  window.addEventListener('pagehide', disconnect)
  window.addEventListener('offline', disconnect)
  window.addEventListener('online', stopBoard)
  onBeforeUnmount(() => {
    window.removeEventListener('pagehide', disconnect)
    window.removeEventListener('offline', disconnect)
    window.removeEventListener('online', stopBoard)
    disconnect()
  })
  return { phase, unavailable, toggleTalk }
}
