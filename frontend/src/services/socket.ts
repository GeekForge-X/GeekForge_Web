// dashboard 共用的 WebSocket 客户端。每次 connectSocket 管理一条连接及其重试计时器，不保存业务快照。
import type { ServerMessage } from '@/types'

// ==================== 重连和发送限制 ====================
const INITIAL_RETRY_MS = 500
const MAX_RETRY_MS = 5000
const MAX_PENDING_BYTES = 16 * 1024

// ==================== 连接生命周期 ====================
// path 是同源通道路径。handleMessage 接收消息，setOnline 通知在线状态，返回 send 和 close 供仓库使用。
export function connectSocket(
  path: string,
  handleMessage: (message: ServerMessage) => void,
  setOnline: (online: boolean) => void,
) {
  let socket: WebSocket
  // reconnectTimer 保存定时器编号，retryDelayMs 为毫秒，closedByClient 区分主动关闭和意外断开。
  let reconnectTimer = 0,
    retryDelayMs = INITIAL_RETRY_MS,
    closedByClient = false
  // 使用页面的主机和端口建立连接，HTTPS 页面使用 wss，开发环境交由 Vite 转发。
  function openSocket() {
    const url = new URL(path, location.href)
    if (location.protocol === 'https:') url.protocol = 'wss:'
    else url.protocol = 'ws:'
    socket = new WebSocket(url)
    // 握手成功后复位重连间隔并通知对应的设备或系统通道上线。
    socket.onopen = () => {
      retryDelayMs = INITIAL_RETRY_MS
      setOnline(true)
    }
    // 忽略无法解析的文本和不符合外层结构的消息。这里只检查 type 与 data 的形状，业务分发见 dashboard.handleMessage。
    socket.onmessage = (e) => {
      let message
      try {
        message = JSON.parse(e.data)
      } catch {
        return
      }
      if (
        typeof message?.type === 'string' &&
        message.data &&
        typeof message.data === 'object' &&
        !Array.isArray(message.data)
      )
        handleMessage(message)
    }
    // 意外断开从 500 ms 开始重试，间隔逐次翻倍，上限 5 秒。
    socket.onclose = () => {
      setOnline(false)
      if (!closedByClient) {
        reconnectTimer = window.setTimeout(openSocket, retryDelayMs)
        retryDelayMs = Math.min(MAX_RETRY_MS, retryDelayMs * 2)
      }
    }
    // 发生连接错误时关闭套接字，由 onclose 统一安排重连。
    socket.onerror = () => socket.close()
  }
  openSocket()
  return {
    // 连接未打开或待发数据超过 16 KiB 时返回 false。true 仅说明调用了 send，不代表后端执行成功。
    send(type: string, data: object = {}) {
      if (socket.readyState !== WebSocket.OPEN || socket.bufferedAmount > MAX_PENDING_BYTES)
        return false
      socket.send(JSON.stringify({ type, data }))
      return true
    },
    // 首页卸载时主动关闭并取消待执行的重试，避免离开页面后重新连接。
    close() {
      closedByClient = true
      clearTimeout(reconnectTimer)
      socket.close()
    },
  }
}
