import { useState } from 'react'
import { AlertCircle, CheckCircle2, Circle, CircleDashed, Clock, Loader2, PauseCircle } from 'lucide-react'
import { imageUrl } from '../../lib/api'
import { cn } from '../../lib/cn'
import { ACTION_LABEL, STEP_STATUS_LABEL, STEP_STATUS_TONE, type Tone } from '../../lib/format'
import type { StepDetail } from '../../stores/runs'
import type { RunSession } from '../../types/api'
import { Badge, StatusDot } from '../../components/ui/Badge'
import { Card, CardHeader } from '../../components/ui/Card'
import { Dialog } from '../../components/ui/Dialog'

const ICON: Record<string, typeof Circle> = {
  pending: CircleDashed,
  running: Loader2,
  observed: Clock,
  succeeded: CheckCircle2,
  blocked: PauseCircle,
  failed: AlertCircle,
  cancelled: Circle,
}
const ICON_TONE: Record<Tone, string> = {
  neutral: 'text-fg-subtle',
  info: 'text-fg-muted',
  accent: 'text-accent',
  success: 'text-success',
  warning: 'text-warning',
  danger: 'text-danger',
}

function text(value: unknown): string {
  return value == null || value === '' ? '-' : String(value)
}

/** 步骤时间线：状态、动作、展开后显示执行前校验与 OCR 观测。 */
export function StepTimeline({ session, details }: { session: RunSession; details: Record<string, StepDetail> }) {
  const [open, setOpen] = useState<string | null>(null)
  const [shot, setShot] = useState<string | null>(null)
  return (
    <Card className="min-h-0">
      <CardHeader title="步骤" description={`共 ${session.steps.length} 步`} />
      <ol className="p-2">
        {session.steps.length === 0 ? <li className="px-2 py-6 text-center text-xs text-fg-subtle">没有步骤</li> : null}
        {session.steps.map((step, index) => {
          const detail = details[step.step_id]
          const Icon = ICON[step.status] ?? Circle
          const tone = STEP_STATUS_TONE[step.status] ?? 'neutral'
          const observed = detail?.observed
          const precheck = detail?.precheck
          const screenshot = observed?.screenshot_path ? String(observed.screenshot_path) : null
          return (
            <li key={step.step_id} className="rounded-md transition-colors hover:bg-subtle/60">
              <button
                type="button"
                className="flex w-full items-center gap-3 px-2 py-2 text-left"
                onClick={() => setOpen(open === step.step_id ? null : step.step_id)}
              >
                <Icon className={cn('h-4 w-4 shrink-0', step.status === 'running' && 'animate-spin', ICON_TONE[tone])} />
                <span className="w-14 shrink-0 text-xs text-fg-subtle">第 {index + 1}/{session.steps.length} 步</span>
                <span className="w-16 shrink-0 text-sm font-medium">{ACTION_LABEL[step.action] ?? step.action}</span>
                <span className="min-w-0 flex-1 truncate text-sm text-fg-muted">{step.step_id}</span>
                <Badge tone={tone}>{STEP_STATUS_LABEL[step.status] ?? step.status}</Badge>
              </button>
              {open === step.step_id ? (
                <div className="space-y-2 px-2 pb-3 pl-9 text-xs text-fg-muted">
                  {precheck ? (
                    <div className="rounded-md border border-border bg-subtle/60 p-2">
                      <div className="mb-1 flex items-center gap-2 font-medium text-fg">
                        <StatusDot
                          tone={detail?.precheckName?.endsWith('passed') ? 'success' : detail?.precheckName?.endsWith('failed') ? 'danger' : 'warning'}
                        />
                        执行前校验
                      </div>
                      <div>
                        方式 {text(precheck.precheck_mode)} · 尝试 {text(precheck.attempt)}/{text(precheck.max_attempts)}
                        {precheck.image_score != null ? ` · 相似度 ${Number(precheck.image_score).toFixed(3)}` : ''}
                        {precheck.image_threshold != null ? `（阈值 ${Number(precheck.image_threshold).toFixed(3)}）` : ''}
                      </div>
                      {precheck.reference_text != null ? (
                        <div>
                          参考文字 {text(precheck.reference_text)} · 当前文字 {text(precheck.current_text)}
                        </div>
                      ) : null}
                      {precheck.detail ? <div className="text-fg-subtle">{text(precheck.detail)}</div> : null}
                    </div>
                  ) : null}
                  {observed ? (
                    <div className="rounded-md border border-border bg-subtle/60 p-2">
                      <div className="mb-1 flex items-center gap-2 font-medium text-fg">
                        <StatusDot tone={observed.matched ? 'success' : 'danger'} />
                        OCR 观测
                      </div>
                      <div>
                        规则 {text(observed.match_mode)} {Array.isArray(observed.expected_text) ? observed.expected_text.join(' | ') : text(observed.expected_text)}
                      </div>
                      <div>
                        实际 {text(observed.actual_text)} · 匹配 {text(observed.matched)} · 置信度 {observed.confidence != null ? Number(observed.confidence).toFixed(3) : '-'} ·
                        尝试 {text(observed.attempts)} · 耗时 {observed.elapsed_seconds != null ? `${Number(observed.elapsed_seconds).toFixed(1)}s` : '-'}
                      </div>
                      {screenshot ? (
                        <button type="button" className="mt-1 text-accent hover:underline" onClick={() => setShot(screenshot)}>
                          查看截图
                        </button>
                      ) : null}
                    </div>
                  ) : null}
                  {detail?.error ? <div className="text-danger">{detail.error}</div> : null}
                  {!precheck && !observed && !detail?.error ? <div>暂无详细信息</div> : null}
                </div>
              ) : null}
            </li>
          )
        })}
      </ol>
      <Dialog open={shot !== null} onOpenChange={(next) => !next && setShot(null)} title="步骤截图" width="max-w-4xl">
        {shot ? (
          <img
            className="max-h-[70vh] w-full rounded-md object-contain"
            src={imageUrl(`/api/runs/${encodeURIComponent(session.session_id)}/screenshot?path=${encodeURIComponent(shot)}`)}
            alt="步骤截图"
          />
        ) : null}
      </Dialog>
    </Card>
  )
}
