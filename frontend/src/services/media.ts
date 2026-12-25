// 普通媒体请求、浏览器接收会话和真实统计，生命周期跟随视频窗口。
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useDashboard } from '@/stores/dashboard'
import type { MediaConfig, MediaStats, MediaStatus, Resolution, VisionModel } from '@/types'

// ==================== 媒体请求 ====================
const SAMPLE_MS = 1000
const START_TIMEOUT_MS = 20000
const STREAM_CHECK_MS = 500
// 诊断页只记录启动期的前几次已有采样，不额外调用 getStats。
const STARTUP_SAMPLE_COUNT = 5

// 播放、对讲和板端设置共用当前页面标识与同源接口。
export async function requestMedia<T>(clientId: string, path: string, method = 'GET', body?: object): Promise<T> {
  const request: RequestInit = { method }
  if (path === 'talk/stop') request.keepalive = true
  if (path.startsWith('talk') && typeof AbortSignal.timeout === 'function') {
    request.signal = AbortSignal.timeout(12000)
  }
  if (body) {
    request.headers = { 'Content-Type': 'application/json' }
    request.body = JSON.stringify(body)
  }
  const response = await fetch(`/api/media/${path}?client_id=${clientId}`, request)
  const result = await response.json()
  if (!response.ok) throw new Error(result.detail ?? '媒体请求失败')
  return result
}

export function setVision(clientId: string, enabled: boolean, model: VisionModel) {
  return requestMedia(clientId, 'vision', 'POST', { enabled, model })
}

// ==================== 浏览器媒体统计 ====================
// 使用同一视频流相邻两次计数差，重连、缺测和计数回退时不显示旧数据。
async function sampleVideo(peer: RTCPeerConnection, previous?: RTCInboundRtpStreamStats) {
  const reports = await peer.getStats()
  const stats: MediaStats = {}
  let inbound: RTCInboundRtpStreamStats | undefined
  reports.forEach((report) => {
    if (report.type === 'inbound-rtp' && report.kind === 'video') inbound = report
    if (report.type === 'transport' && report.selectedCandidatePairId) {
      const pair = reports.get(report.selectedCandidatePairId)
      if (Number.isFinite(pair?.currentRoundTripTime)) {
        stats.rttMs = Math.round(pair.currentRoundTripTime * 1000)
      }
    }
  })
  if (inbound && previous && previous.id === inbound.id) {
    const elapsedMs = inbound.timestamp - previous.timestamp
    if (elapsedMs > 0) {
      const frames = inbound.framesDecoded
      const bytes = inbound.bytesReceived
      if (frames != null && previous.framesDecoded != null && frames >= previous.framesDecoded) {
        stats.fps = Math.round(((frames - previous.framesDecoded) * 1000) / elapsedMs)
      }
      if (bytes != null && previous.bytesReceived != null && bytes >= previous.bytesReceived) {
        stats.mbps = ((bytes - previous.bytesReceived) * 8 / elapsedMs / 1000).toFixed(2)
      }
    }
  }
  return { stats, inbound }
}

// ==================== 采集与播放 ====================
// 每个窗口只维护一个接收端。开启和切档请求串行执行，设备控制沿用原有通道。
export function useMedia(recordStage?: (stage: string) => void) {
  const store = useDashboard()
  const video = ref<HTMLVideoElement>()
  const resolution = ref<Resolution>()
  const active = ref(false)
  const busy = ref(false)
  const muted = ref(true)
  const hasAudio = ref(false)
  const playing = ref(false)
  const message = ref('音视频未连接')
  const dimensions = ref<string>()
  const stats = ref<MediaStats>({})
  let peer: RTCPeerConnection | undefined
  let inboundVideo: RTCInboundRtpStreamStats | undefined
  let statsError: string | undefined
  let timer: number | undefined
  let firstFrameTimer: number | undefined
  let disposed = false

  // 更新窗口内错误提示，不覆盖设备通道状态。
  function reportError(error: unknown) {
    if (disposed) return
    message.value = '媒体连接失败'
    if (error instanceof Error) message.value = error.message
    store.showError(message.value)
  }

  // 关闭接收端，立即清空上一次画面、音轨和统计。
  function closePlayer() {
    window.clearTimeout(timer)
    window.clearTimeout(firstFrameTimer)
    peer?.close()
    peer = undefined
    inboundVideo = undefined
    statsError = undefined
    if (video.value) video.value.srcObject = null
    playing.value = false
    hasAudio.value = false
    dimensions.value = undefined
    stats.value = {}
    muted.value = true
  }

  // 连接和媒体事件可能先后到达。元数据已有尺寸时，当前帧仍可能尚未就绪。
  function showPicture() {
    const element = video.value
    if (peer?.connectionState !== 'connected' || !element?.srcObject) return
    if (element.paused || element.error || element.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) return
    if (!element.videoWidth || !element.videoHeight) return
    dimensions.value = `${element.videoWidth}×${element.videoHeight}`
    window.clearTimeout(firstFrameTimer)
    playing.value = true
  }

  // 暂停呈现不代表停止接收。网络读数由独立采样和连接状态维护。
  function showWaiting() {
    if (!peer) return
    playing.value = false
    dimensions.value = undefined
    message.value = '等待视频画面'
  }

  // 诊断页直接读取现有接收器，避免另建连接或再次采样。
  function inspectPlayback() {
    const track = peer?.getReceivers().find((receiver) => receiver.track.kind === 'video')?.track
    const stream = video.value?.srcObject
    return {
      connection: peer?.connectionState,
      ice: peer?.iceConnectionState,
      track: track?.readyState,
      trackMuted: track?.muted,
      bound: !!track && stream instanceof MediaStream && stream.getVideoTracks().includes(track),
      bytesReceived: inboundVideo?.bytesReceived,
      framesDecoded: inboundVideo?.framesDecoded,
      statsError,
    }
  }

  // 只报告能观察到的阻塞位置。解码计数无法证明视频元素已经播放。
  function firstFrameMessage() {
    const state = inspectPlayback()
    const element = video.value
    if (!element) return '找不到视频元素'
    if (element.error) return '视频元素错误 ' + element.error.code
    if (state.connection !== 'connected') return 'WebRTC 尚未连接'
    if (!state.track) return '尚未收到视频轨道'
    if (!state.bound) return '视频轨道未绑定到播放器'
    if (state.framesDecoded === 0) return '尚未解码首帧'
    if (element.paused) return '播放器处于暂停状态'
    if (state.framesDecoded) return '已解码视频，播放器尚未确认出画'
    return '等待首帧超时，解码统计缺测'
  }

  // 采样任务完成后再安排下一次，旧连接的异步结果不得覆盖新连接。
  async function monitor(connection: RTCPeerConnection, previous?: RTCInboundRtpStreamStats, sampleIndex = 0) {
    if (peer !== connection) return
    let nextSample: RTCInboundRtpStreamStats | undefined
    try {
      const sample = await sampleVideo(connection, previous)
      if (peer !== connection) return
      nextSample = sample.inbound
      inboundVideo = sample.inbound
      statsError = undefined
      if (recordStage && sampleIndex < STARTUP_SAMPLE_COUNT) {
        recordStage(
          `累计解码 ${inboundVideo?.framesDecoded ?? '—'}，关键帧 ${inboundVideo?.keyFramesDecoded ?? '—'}，` +
          `丢包 ${inboundVideo?.packetsLost ?? '—'}，丢帧 ${inboundVideo?.framesDropped ?? '—'}`,
        )
      }
      const connected = connection.connectionState === 'connected'
      if (connected) {
        // 解码计数和元素呈现相互独立，单次采样为零也不能判定播放器暂停。
        stats.value = sample.stats
      } else {
        stats.value = {}
      }
      const audio = connection.getReceivers().find((receiver) => receiver.track.kind === 'audio')
      hasAudio.value = connected && audio?.track.readyState === 'live' && !audio.track.muted
    } catch (error) {
      if (peer !== connection) return
      inboundVideo = undefined
      stats.value = {}
      statsError = '统计读取失败'
      if (error instanceof Error) statsError = error.message
    }
    if (peer === connection) {
      timer = window.setTimeout(() => monitor(connection, nextSample, sampleIndex + 1), SAMPLE_MS)
    }
  }

  // 等待发布注册。轨道就绪字段缺失时仍由浏览器实际解码结果判定播放。
  async function connect() {
    const deadline = Date.now() + START_TIMEOUT_MS
    let checks = 0
    while (!disposed) {
      const state = await requestMedia<MediaStatus>(store.clientId, 'status')
      checks++
      if (!state.process_running) throw new Error(state.last_error ?? '媒体进程已退出')
      if (!state.media_server_online) throw new Error('媒体服务不可用')
      if (state.stream_online && state.video_track_ready !== false) break
      if (Date.now() >= deadline) throw new Error('等待媒体流超时')
      await new Promise((resolve) => window.setTimeout(resolve, STREAM_CHECK_MS))
    }
    if (disposed) return
    recordStage?.(`第 ${checks} 次查询确认流可协商`)
    const connection = new RTCPeerConnection()
    peer = connection
    const stream = new MediaStream()
    connection.addTransceiver('video', { direction: 'recvonly' })
    connection.addTransceiver('audio', { direction: 'recvonly' })
    connection.ontrack = ({ track }) => {
      if (peer !== connection || !video.value) return
      stream.addTrack(track)
      if (video.value.srcObject !== stream) video.value.srcObject = stream
      if (track.kind === 'video') {
        track.onended = () => {
          if (peer === connection) showWaiting()
        }
      }
    }
    connection.onconnectionstatechange = () => {
      if (peer !== connection) return
      recordStage?.(`WebRTC ${connection.connectionState}`)
      if (connection.connectionState === 'connected') showPicture()
      if (['failed', 'disconnected', 'closed'].includes(connection.connectionState)) {
        hasAudio.value = false
        stats.value = {}
        inboundVideo = undefined
        showWaiting()
        message.value = '媒体连接已断开'
      }
    }
    await connection.setLocalDescription(await connection.createOffer())
    if (disposed) return
    recordStage?.('发送 SDP Offer')
    const answer = await requestMedia<{ sdp: string }>(store.clientId, 'webrtc', 'POST', {
      sdp: connection.localDescription?.sdp,
    })
    if (disposed) return
    await connection.setRemoteDescription({ type: 'answer', sdp: answer.sdp })
    if (peer !== connection) return
    recordStage?.('已应用 SDP Answer')
    // 协商成功仍可能没有可用的 ICE 路径或视频帧。
    window.clearTimeout(firstFrameTimer)
    firstFrameTimer = window.setTimeout(() => {
      if (peer === connection && !playing.value) message.value = firstFrameMessage()
    }, START_TIMEOUT_MS)
    void monitor(connection)
  }

  // 停止失败时保留关闭按钮，允许重试。
  async function stop() {
    recordStage?.('请求停止')
    closePlayer()
    await requestMedia(store.clientId, 'stop', 'POST')
    recordStage?.('停止接口返回')
    active.value = false
    message.value = '音视频未连接'
  }

  // 未开启时切档只保存参数。已开启时关闭旧连接，等后端重启再协商。
  async function changeMedia(target?: Resolution) {
    if (busy.value || disposed) return
    if (target && resolution.value === target) return
    busy.value = true
    const stopping = active.value && !target
    try {
      if (stopping) {
        await stop()
        return
      }
      closePlayer()
      message.value = '音视频连接中'
      if (target) {
        const config = await requestMedia<MediaConfig>(store.clientId, 'config', 'PATCH', {
          resolution: target,
        })
        resolution.value = config.resolution
      } else {
        active.value = true
        await requestMedia(store.clientId, 'start', 'POST')
        recordStage?.('启动接口返回')
      }
      if (active.value) await connect()
      else message.value = '音视频未连接'
    } catch (error) {
      if (!stopping && active.value && !disposed) {
        await stop().catch(reportError)
      }
      reportError(error)
      if (target) await readSettings()
    } finally {
      busy.value = false
    }
  }

  // 静音只控制本地播放，不改变板端采集。
  async function toggleSound() {
    const element = video.value
    if (!element) return
    element.muted = !element.muted
    try {
      await element.play()
    } catch {
      element.muted = true
      store.showError('浏览器未允许音频播放')
    }
    muted.value = element.muted
  }

  // 首次进入页面只读配置，不打开摄像头。
  async function readSettings() {
    try {
      const config = await requestMedia<MediaConfig>(store.clientId, 'config')
      resolution.value = config.resolution
    } catch (error) {
      reportError(error)
    }
  }

  onMounted(readSettings)
  onBeforeUnmount(() => {
    disposed = true
    closePlayer()
    // 业务连接全部断开时，后端负责兜底释放所属进程。
    if (active.value) void requestMedia(store.clientId, 'stop', 'POST').catch(reportError)
  })
  return {
    video, resolution, active, busy, muted, hasAudio, playing, message, dimensions, stats,
    showPicture, showWaiting, changeMedia, toggleSound, inspectPlayback,
  }
}
