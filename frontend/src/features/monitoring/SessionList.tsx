import { StatusDot } from '../../components/ui/Badge'
import { cn } from '../../lib/cn'
import { SESSION_STATUS_LABEL, SESSION_STATUS_TONE } from '../../lib/format'
import type { RunSession } from '../../types/api'

/** 左栏会话列表：状态点 + 工作流名 + 状态文字。 */
export function SessionList({
  sessions,
  activeId,
  onSelect,
}: {
  sessions: RunSession[]
  activeId: string | null
  onSelect: (sessionId: string) => void
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center justify-between px-4 pb-2 pt-4 text-xs font-medium text-fg-subtle">
        <span>会话</span>
        <span>{sessions.length} 条</span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        {sessions.length === 0 ? <div className="px-2 py-8 text-center text-xs text-fg-subtle">还没有运行记录</div> : null}
        {sessions.map((session) => {
          const active = activeId === session.session_id
          return (
            <button
              key={session.session_id}
              type="button"
              onClick={() => onSelect(session.session_id)}
              className={cn(
                'flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left transition-colors hover:bg-subtle',
                active && 'bg-surface shadow-xs ring-1 ring-border hover:bg-surface',
              )}
            >
              <StatusDot tone={SESSION_STATUS_TONE[session.status] ?? 'neutral'} pulse={session.status === 'running'} />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm text-fg">{session.workflow_name || session.workflow_id}</span>
                <span className="block truncate text-xs text-fg-subtle">
                  {SESSION_STATUS_LABEL[session.status] ?? session.status} · {session.session_id.slice(4, 10)}
                </span>
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}
