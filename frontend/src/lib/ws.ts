import type { PendingConfirmation, RunSession, RuntimeEvent, RuntimeStatus } from '../types/api'

export type WsMessage =
  | {
      type: 'snapshot'
      sessions: RunSession[]
      confirmations: PendingConfirmation[]
      runtime_status: RuntimeStatus | null
    }
  | { type: 'event'; event: RuntimeEvent }
  | { type: 'confirmation.pending'; request: PendingConfirmation; confirmed: boolean | null }
  | { type: 'confirmation.resolved'; request: PendingConfirmation; confirmed: boolean | null }

/** 连接本地事件流并自动重连；返回断开函数。 */
export function connectWs(onMessage: (message: WsMessage) => void): () => void {
  let socket: WebSocket | null = null
  let closedByUs = false
  let attempts = 0
  let reconnectTimer: number | null = null
  const token = document.querySelector<HTMLMetaElement>('meta[name="smartaccess-token"]')?.content ?? ''
  const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'

  const open = (): void => {
    socket = new WebSocket(`${protocol}://${window.location.host}/api/ws?token=${encodeURIComponent(token)}`)
    socket.onmessage = (event: MessageEvent<string>) => {
      attempts = 0
      try {
        onMessage(JSON.parse(event.data) as WsMessage)
      } catch {
        /* 忽略无法解析的消息 */
      }
    }
    socket.onclose = () => {
      socket = null
      if (closedByUs) return
      attempts += 1
      reconnectTimer = window.setTimeout(open, Math.min(5000, 500 * attempts))
    }
  }
  open()
  return () => {
    closedByUs = true
    if (reconnectTimer !== null) window.clearTimeout(reconnectTimer)
    socket?.close()
  }
}
