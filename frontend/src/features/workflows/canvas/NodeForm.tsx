import { useState } from 'react'
import { ImageIcon } from 'lucide-react'
import { Field, Input, NumberInput, Select } from '../../../components/ui/fields'
import { DEFAULT_INCREMENT_RULE, MATCH_MODES, type StepRow } from '../../../lib/workflowSteps'
import type { AnchorView } from '../../../types/api'
import { ViewPreviewDialog } from './ViewPreviewDialog'
import { IncrementRuleForm } from '../IncrementRuleForm'
import type { AnchorOption } from '../StepList'

/** 节点展开后的参数表单：按动作显示适用字段，改动即时写回节点。 */
export function NodeForm({
  row,
  anchorsByView,
  deviceViews,
  workflowId,
  onChange,
}: {
  row: StepRow
  anchorsByView: AnchorOption[]
  deviceViews: AnchorView[]
  workflowId: string
  onChange: (patch: Partial<StepRow>) => void
}) {
  const [previewOpen, setPreviewOpen] = useState(false)
  const views = anchorsByView.length ? anchorsByView : [{ viewId: 'main', anchorIds: [] as string[] }]
  const anchorIds = views.find((view) => view.viewId === row.viewId)?.anchorIds ?? []
  const wait = row.action === 'wait'

  return (
    <div className="nodrag nowheel space-y-2 border-t border-dashed border-border px-3 py-2.5" onClick={(event) => event.stopPropagation()}>
      {!wait ? (
        <>
          <Field label="视图">
            <div className="flex w-full items-center gap-1.5">
              <div className="min-w-0 flex-1">
              <Select value={row.viewId} onChange={(event) => onChange({ viewId: event.target.value, anchorId: null })} className="h-7 text-xs">
                {views.map((view) => (
                  <option key={view.viewId} value={view.viewId}>
                    {view.viewId}
                  </option>
                ))}
              </Select>
              </div>
              <button
                type="button"
                aria-label="预览视图截图"
                title={deviceViews.some((view) => view.capture_url) ? '查看该视图的截图与全部锚点' : '该设备还没有视图截图'}
                disabled={!deviceViews.some((view) => view.capture_url)}
                onClick={() => setPreviewOpen(true)}
                className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-border text-fg-muted hover:bg-subtle hover:text-fg disabled:opacity-40"
              >
                <ImageIcon className="h-3.5 w-3.5" />
              </button>
            </div>
          </Field>
          <Field label="锚点" error={anchorIds.length === 0 ? '该视图没有锚点' : undefined}>
            <Select value={row.anchorId ?? ''} onChange={(event) => onChange({ anchorId: event.target.value || null })} className={`h-7 text-xs ${row.anchorId ? '' : 'border-danger'}`}>
              <option value="">选择锚点</option>
              {anchorIds.map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </Select>
          </Field>
        </>
      ) : null}
      {row.action === 'type' ? (
        <>
          <Field label="输入模式">
            <Select value={row.inputMode} onChange={(event) => onChange({ inputMode: event.target.value as StepRow['inputMode'], incrementRule: event.target.value === 'incrementing' ? row.incrementRule ?? { ...DEFAULT_INCREMENT_RULE } : null })} className="h-7 text-xs">
              <option value="free">自由输入</option>
              <option value="incrementing">递增输入</option>
            </Select>
          </Field>
          {row.inputMode === 'incrementing' && row.incrementRule ? (
            <IncrementRuleForm rule={row.incrementRule} workflowId={workflowId} onChange={(rule) => onChange({ incrementRule: rule })} />
          ) : (
            <Field label="输入内容" hint="可用 {input}、{date} 占位">
              <Input value={String(row.value ?? '')} className="h-7 font-mono text-xs" onChange={(event) => onChange({ value: event.target.value })} />
            </Field>
          )}
        </>
      ) : null}
      {row.action === 'hotkey' ? (
        <Field label="快捷键" hint="例如 ctrl+s">
          <Input value={String(row.value ?? '')} className="h-7 font-mono text-xs" onChange={(event) => onChange({ value: event.target.value })} />
        </Field>
      ) : null}
      {row.action === 'ocr' ? (
        <>
          <Field label="匹配方式">
            <Select value={row.matchMode} onChange={(event) => onChange({ matchMode: event.target.value })} className="h-7 text-xs">
              {MATCH_MODES.map((mode) => (
                <option key={mode.value} value={mode.value}>
                  {mode.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="期望文本" hint="多个候选用 | 分隔">
            <Input value={row.expectedText} className="h-7 text-xs" onChange={(event) => onChange({ expectedText: event.target.value })} />
          </Field>
          <Field label="超时（秒）">
            <NumberInput min={0} max={3600} step={0.5} value={row.timeoutSeconds ?? ''} className="h-7 text-xs" onChange={(event) => onChange({ timeoutSeconds: Number(event.target.value) })} />
          </Field>
          <Field label="轮询间隔（秒）">
            <NumberInput min={0.1} max={60} step={0.1} value={row.pollIntervalSeconds ?? ''} className="h-7 text-xs" onChange={(event) => onChange({ pollIntervalSeconds: Number(event.target.value) })} />
          </Field>
        </>
      ) : null}
      <Field label={wait ? '等待时长（秒）' : '动作后等待（秒）'}>
        <NumberInput min={0} max={3600} step={0.5} value={row.waitSeconds} className="h-7 text-xs" onChange={(event) => onChange({ waitSeconds: Number(event.target.value) })} />
      </Field>
      <ViewPreviewDialog open={previewOpen} viewId={row.viewId} anchorId={row.anchorId} views={deviceViews} onClose={() => setPreviewOpen(false)} />
      <label className="flex items-center justify-between text-xs text-fg-muted">
        执行前确认
        <input type="checkbox" checked={row.requiresConfirmation} onChange={(event) => onChange({ requiresConfirmation: event.target.checked })} className="h-4 w-4 accent-accent" />
      </label>
    </div>
  )
}
