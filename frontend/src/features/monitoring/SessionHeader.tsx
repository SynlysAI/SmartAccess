import { useEffect, useState } from 'react'
import { Square } from 'lucide-react'
import { Badge, StatusDot } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { ACTION_LABEL, SESSION_STATUS_LABEL, SESSION_STATUS_TONE, elapsedBetween } from '../../lib/format'
import type { RunSession } from '../../types/api'

const STOPPABLE = new Set(['created', 'ready', 'running', 'blocked', 'stopping'])

/** 会话头：状态、工作流/设备/来源、当前步骤与耗时；运行中每秒刷新耗时。 */
export function SessionHeader({
  session,
  startedAt,
  endedAt,
  onStop,
  stopping,
}: {
  session: RunSession
  startedAt: string | null
  endedAt: string | null
  onStop: () => void
  stopping: boolean
}) {
  const live = STOPPABLE.has(session.status)
  const [, tick] = useState(0)
  useEffect(() => {
    if (!live) return
    const timer = window.setInterval(() => tick((value) => value + 1), 1000)
    return () => window.clearInterval(timer)
  }, [live])
  const total = session.steps.length
  const done = session.steps.filter((step) => ['succeeded', 'failed', 'cancelled'].includes(step.status)).length
  const current = session.steps.find((step) => ['running', 'blocked'].includes(step.status))
  const percent = total ? Math.round((done / total) * 100) : 0
  return (
    <div className="shrink-0 border-b border-border bg-surface">
      <div className="flex items-center justify-between gap-4 px-6 py-4">
        <div className="flex min-w-0 items-center gap-3">
          <StatusDot tone={SESSION_STATUS_TONE[session.status] ?? 'neutral'} pulse={session.status === 'running'} className="h-2.5 w-2.5" />
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="truncate text-base font-semibold">{session.workflow_name || session.workflow_id}</span>
              <Badge tone={SESSION_STATUS_TONE[session.status] ?? 'neutral'}>{SESSION_STATUS_LABEL[session.status] ?? session.status}</Badge>
            </div>
            <div className="truncate text-xs text-fg-muted">
              设备 {session.device_id || '-'} · {session.trigger_source === 'remote' ? '云端下发' : '本地发起'}
              {session.template_id ? ` · 模板 ${session.template_id}@${session.template_version}` : ''}
            </div>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-4 text-xs text-fg-muted">
          {current ? (
            <span>
              第 {session.steps.indexOf(current) + 1}/{total} 步 · {ACTION_LABEL[current.action] ?? current.action} <span className="font-mono">{current.step_id}</span>
            </span>
          ) : (
            <span>
              已完成 {done}/{total} 步
            </span>
          )}
          <span className="font-mono tabular-nums">{session.session_id.slice(4, 12)}</span>
          <span className="tabular-nums">耗时 {elapsedBetween(startedAt, endedAt ?? (live ? new Date().toISOString() : null))}</span>
          <Button variant="ghost" size="sm" disabled={!STOPPABLE.has(session.status) || stopping} onClick={onStop} className="text-danger hover:bg-danger-soft hover:text-danger">
            <Square className="h-3 w-3" />
            停止
          </Button>
        </div>
      </div>
      <div className="h-0.5 w-full bg-subtle">
        <div className="h-full bg-accent transition-[width] duration-300" style={{ width: `${percent}%` }} />
      </div>
    </div>
  )
}
