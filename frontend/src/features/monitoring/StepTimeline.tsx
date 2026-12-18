import { useState } from 'react'
import { AlertCircle, CheckCircle2, Circle, CircleDashed, Clock, Loader2, PauseCircle } from 'lucide-react'
import { imageUrl } from '../../lib/api'
import { cn } from '../../lib/cn'
import { ACTION_LABEL, STEP_STATUS_LABEL, STEP_STATUS_TONE, type Tone } from '../../lib/format'
import type { StepDetail } from '../../stores/runs'
import type { RunSession } from '../../types/api'
import { Badge, StatusDot } from '../../components/ui/Badge'
import { Dialog } from '../../components/ui/Dialog'
import { describeRunStep, type StepDefinitions } from '../../lib/runStepInfo'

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

const EMPTY_DEFINITIONS: StepDefinitions = new Map()

function text(value: unknown): string {
  return value == null || value === '' ? '-' : String(value)
}

/** 步骤时间线：左侧状态轨道 + 右侧锚点名与参数摘要，展开后显示执行前校验与 OCR 观测。 */
export function StepTimeline({ session, details, definitions }: { session: RunSession; details: Record<string, StepDetail>; definitions?: StepDefinitions }) {
  const [open, setOpen] = useState<string | null>(null)
  const [shot, setShot] = useState<string | null>(null)
  return (
    <div className="px-6 py-5">
      <div className="mb-3 text-xs font-medium text-fg-subtle">步骤 · 共 {session.steps.length} 步</div>
      {session.steps.length === 0 ? <div className="text-sm text-fg-subtle">没有步骤</div> : null}
      <ol>
        {session.steps.map((step, index) => {
          const detail = details[step.step_id]
          const Icon = ICON[step.status] ?? Circle
          const tone = STEP_STATUS_TONE[step.status] ?? 'neutral'
          const observed = detail?.observed
          const precheck = detail?.precheck
          const screenshot = observed?.screenshot_path ? String(observed.screenshot_path) : null
          const info = describeRunStep(step, definitions ?? EMPTY_DEFINITIONS)
          const last = index === session.steps.length - 1
          return (
            <li key={step.step_id} className="relative flex items-stretch gap-3">
              {/* 按钮有 py-2 上内边距，图标列补同样的 pt-2，图标才对准第一行文字的中心 */}
              <div className="flex w-6 shrink-0 flex-col items-center pt-2">
                <div className="flex h-5 items-center justify-center">
                  <Icon className={cn('h-4 w-4', step.status === 'running' && 'animate-spin', ICON_TONE[tone])} />
                </div>
                {last ? null : <div className="my-1 w-px flex-1 bg-border" />}
              </div>
              <button
                type="button"
                className={cn('mb-2 min-w-0 flex-1 rounded-md border border-transparent px-3 py-2 text-left transition-colors hover:bg-subtle', open === step.step_id && 'border-border bg-subtle/60')}
                onClick={() => setOpen(open === step.step_id ? null : step.step_id)}
              >
                <div className="flex items-center gap-3 leading-5">
                  <span className="w-5 shrink-0 text-right text-xs text-fg-subtle tabular-nums">{index + 1}</span>
                  <span className="w-14 shrink-0 text-xs text-fg-muted">{ACTION_LABEL[step.action] ?? step.action}</span>
                  {/* 锚点名最能说明这一步在操作哪里；拿不到工作流定义时退回显示步骤 ID */}
                  <span className={cn('min-w-0 flex-1 truncate text-sm font-medium', !info.title && 'font-mono')} title={info.title || step.step_id}>
                    {info.title || step.step_id}
                  </span>
                  <Badge tone={tone} className="shrink-0">
                    {STEP_STATUS_LABEL[step.status] ?? step.status}
                  </Badge>
                </div>
                {/* 第二行放步骤 ID 与参数摘要，便于对照右侧日志 */}
                <div className="flex gap-2 pl-[100px] text-xs leading-5 text-fg-muted">
                  <span className="shrink-0 font-mono">{step.step_id}</span>
                  {info.detail ? <span className="min-w-0 truncate" title={info.detail}>· {info.detail}</span> : null}
                </div>
                {open === step.step_id ? (
                  <div className="mt-3 space-y-2 border-t border-border pt-3 text-xs text-fg-muted">
                    {precheck ? (
                      <div className="rounded-md bg-surface p-2 ring-1 ring-border">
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
                      <div className="rounded-md bg-surface p-2 ring-1 ring-border">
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
              </button>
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
    </div>
  )
}
