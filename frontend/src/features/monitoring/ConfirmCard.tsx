import { AlertTriangle, ShieldAlert } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { api } from '../../lib/api'
import { INCIDENT_LABEL } from '../../lib/format'
import { useUiStore } from '../../stores/ui'
import type { StepDetail } from '../../stores/runs'
import type { PendingConfirmation, RunSession } from '../../types/api'

/** 等待人工确认时的置顶卡片；阻塞无需确认（窗口缺失/异常弹窗）时只提示。 */
export function ConfirmCard({
  session,
  pending,
  details,
}: {
  session: RunSession
  pending: PendingConfirmation[]
  details: Record<string, StepDetail>
}) {
  const notify = useUiStore((state) => state.notify)
  if (session.status !== 'blocked') return null
  const blockedStep = session.steps.find((step) => step.status === 'blocked')
  const request = pending.find((item) => item.session_id === session.session_id) ?? (pending.length ? pending[0] : null)
  const detail = blockedStep ? details[blockedStep.step_id] : undefined
  const reason = request?.reason ?? String(detail?.blocked?.reason ?? detail?.blocked?.detail ?? '工作流已阻塞')
  const incident = String(detail?.blocked?.incident_type ?? request?.incident_type ?? '')
  const needsReply = Boolean(request)

  const respond = async (confirmed: boolean) => {
    if (!request) return
    try {
      await api.post(`/api/runs/${encodeURIComponent(session.session_id)}/confirm`, {
        step_id: request.step_id,
        confirmed,
      })
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  return (
    <div className={`flex items-start gap-3 rounded-lg border p-3 ${needsReply ? 'border-danger/30 bg-danger-soft' : 'border-warning/30 bg-warning-soft'}`}>
      {needsReply ? <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-danger" /> : <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />}
      <div className="min-w-0 flex-1">
        <div className="text-sm font-semibold text-fg">{needsReply ? '需要人工确认' : (INCIDENT_LABEL[incident] ?? '运行阻塞')}</div>
        <div className="mt-0.5 text-sm break-words text-fg-muted">{reason}</div>
        {needsReply ? (
          <div className="mt-0.5 text-xs text-fg-subtle">确认后继续运行；保持阻塞则运行不会继续。</div>
        ) : (
          <div className="mt-0.5 text-xs text-fg-subtle">此类阻塞不等待人工确认，运行将结束；可点击「停止」结束会话。</div>
        )}
      </div>
      {needsReply ? (
        <div className="flex shrink-0 gap-2">
          <Button variant="default" size="sm" onClick={() => void respond(false)}>
            保持阻塞
          </Button>
          <Button variant="primary" size="sm" onClick={() => void respond(true)}>
            确认继续
          </Button>
        </div>
      ) : null}
    </div>
  )
}
