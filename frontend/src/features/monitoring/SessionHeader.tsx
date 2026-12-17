import { useEffect, useState } from 'react'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { ACTION_LABEL, elapsedBetween, SESSION_STATUS_LABEL, SESSION_STATUS_TONE } from '../../lib/format'
import type { RunSession } from '../../types/api'

const STOPPABLE = new Set(['created', 'ready', 'running', 'blocked', 'stopping'])

/** 会话状态头：状态徽章、工作流/设备/来源、当前步骤、耗时与进度条；运行中每秒刷新耗时。 */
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
    <div className="rounded-lg border border-border bg-surface p-4">
      <div className="flex items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-3">
          <Badge tone={SESSION_STATUS_TONE[session.status] ?? 'neutral'} className="h-6 px-2.5 text-sm">
            {SESSION_STATUS_LABEL[session.status] ?? session.status}
          </Badge>
          <div className="min-w-0">
            <div className="truncate text-base font-semibold">{session.workflow_name || session.workflow_id}</div>
            <div className="truncate text-xs text-fg-muted">
              设备 {session.device_id || '-'} · {session.trigger_source === 'remote' ? '云端下发' : '本地发起'}
              {session.template_id ? ` · 模板 ${session.template_id}@${session.template_version}` : ''}
            </div>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-3 text-xs text-fg-muted">
          {current ? (
            <span>
              第 {session.steps.indexOf(current) + 1}/{total} 步 {ACTION_LABEL[current.action] ?? current.action} {current.step_id}
            </span>
          ) : (
            <span>
              已完成 {done}/{total} 步
            </span>
          )}
          <span>耗时 {elapsedBetween(startedAt, endedAt ?? new Date().toISOString())}</span>
          <Button variant="danger" size="sm" disabled={!STOPPABLE.has(session.status) || stopping} onClick={onStop}>
            停止
          </Button>
        </div>
      </div>
      <div className="mt-3 h-1 overflow-hidden rounded-full bg-subtle">
        <div className="h-full rounded-full bg-accent transition-[width]" style={{ width: `${percent}%` }} />
      </div>
    </div>
  )
}
