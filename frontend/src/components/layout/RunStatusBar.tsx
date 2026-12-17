import { AlertTriangle, Loader2 } from 'lucide-react'
import { ACTIVE_STATUSES } from '../../lib/format'
import { cn } from '../../lib/cn'
import { useRunsStore } from '../../stores/runs'

/** 有活跃会话时显示的运行状态条；点击跳转运行监控。 */
export function RunStatusBar({ onClick }: { onClick: () => void }) {
  const sessions = useRunsStore((state) => state.sessions)
  const active = sessions.filter((session) => ACTIVE_STATUSES.has(session.status))
  if (active.length === 0) return null
  const blocked = active.find((session) => session.status === 'blocked')
  const running = active.find((session) => session.status === 'running' || session.status === 'stopping')
  const target = blocked ?? running ?? active[0]
  const steps = target?.steps ?? []
  const current = steps.find((step) => step.status === 'running' || step.status === 'blocked')
  const index = current ? steps.indexOf(current) + 1 : 0
  const label = blocked
    ? `等待人工确认 · ${blocked.workflow_name || blocked.workflow_id}`
    : running
      ? `运行中 · ${running.workflow_name || running.workflow_id}${current ? ` · 第 ${index}/${steps.length} 步 ${current.action} ${current.step_id}` : ''}`
      : `${active.length} 个运行`
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        'mb-4 flex w-full items-center gap-2 rounded-lg border px-3 py-2 text-left text-sm transition-colors',
        blocked
          ? 'border-danger/30 bg-danger-soft text-danger hover:bg-danger-soft/80'
          : 'border-accent/20 bg-accent-soft text-accent hover:bg-accent-soft/80',
      )}
    >
      {blocked ? <AlertTriangle className="h-4 w-4" /> : <Loader2 className="h-4 w-4 animate-spin" />}
      <span className="truncate">{label}</span>
    </button>
  )
}
