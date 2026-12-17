import { Badge } from '../../components/ui/Badge'
import { Card, CardHeader } from '../../components/ui/Card'
import { cn } from '../../lib/cn'
import { SESSION_STATUS_LABEL, SESSION_STATUS_TONE } from '../../lib/format'
import type { RunSession } from '../../types/api'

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
    <Card className="min-h-0 flex-1">
      <CardHeader title="会话" description={`最近 ${sessions.length} 条`} />
      <div className="overflow-y-auto p-1.5">
        {sessions.length === 0 ? <div className="px-2 py-6 text-center text-xs text-fg-subtle">还没有运行记录</div> : null}
        {sessions.map((session) => (
          <button
            key={session.session_id}
            type="button"
            onClick={() => onSelect(session.session_id)}
            className={cn(
              'flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-subtle',
              activeId === session.session_id && 'bg-subtle',
            )}
          >
            <Badge tone={SESSION_STATUS_TONE[session.status] ?? 'neutral'}>{SESSION_STATUS_LABEL[session.status] ?? session.status}</Badge>
            <span className="min-w-0 flex-1 truncate text-sm">{session.workflow_name || session.workflow_id}</span>
            <span className="shrink-0 text-xs text-fg-subtle">{session.session_id.slice(4, 12)}</span>
          </button>
        ))}
      </div>
    </Card>
  )
}
