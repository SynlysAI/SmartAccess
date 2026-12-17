import { Field, Input, Select } from '../../components/ui/fields'
import { ACTION_LABEL } from '../../lib/format'
import { DEFAULT_INCREMENT_RULE, STEP_ACTIONS, type StepAction, type StepRow } from '../../lib/workflowSteps'
import { IncrementRuleForm } from './IncrementRuleForm'
import { OcrConditionForm } from './OcrConditionForm'

export interface AnchorOption {
  viewId: string
  anchorIds: string[]
}

/** 右栏步骤检查器：按动作显示参数表单（替代旧版弹窗）。 */
export function StepInspector({
  row,
  anchorsByView,
  onChange,
  workflowId,
}: {
  row: StepRow | null
  anchorsByView: AnchorOption[]
  onChange: (patch: Partial<StepRow>) => void
  workflowId: string
}) {
  if (!row) {
    return <div className="px-6 py-16 text-center text-sm text-fg-subtle">在左侧选择一个步骤编辑参数</div>
  }
  const viewOptions = anchorsByView.length ? anchorsByView : [{ viewId: 'main', anchorIds: [] }]
  const anchorIds = anchorsByView.find((item) => item.viewId === row.viewId)?.anchorIds ?? anchorsByView[0]?.anchorIds ?? []
  return (
    <div className="space-y-3 px-6 py-5">
      <div className="text-xs font-medium text-fg-subtle">步骤参数</div>
      <div className="grid grid-cols-2 gap-3">
        <Field label="动作">
          <Select value={row.action} onChange={(event) => onChange({ action: event.target.value as StepAction })}>
            {STEP_ACTIONS.map((action) => (
              <option key={action.value} value={action.value}>
                {action.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="动作后等待（秒）" hint={row.action === 'wait' ? '等待步骤的时长在下方设置' : undefined}>
          <Input
            type="number"
            min={0}
            max={3600}
            step={0.5}
            value={row.waitSeconds}
            disabled={row.action === 'wait'}
            onChange={(event) => onChange({ waitSeconds: Number(event.target.value) })}
          />
        </Field>
      </div>
      {row.action !== 'wait' ? (
        <div className="grid grid-cols-2 gap-3">
          <Field label="视图">
            <Select value={row.viewId} onChange={(event) => onChange({ viewId: event.target.value, anchorId: null })}>
              {viewOptions.map((view) => (
                <option key={view.viewId} value={view.viewId}>
                  {view.viewId}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="锚点" error={anchorIds.length === 0 ? '该视图没有锚点，请先在设备接入页标注' : undefined}>
            <Select value={row.anchorId ?? ''} className={!row.anchorId ? 'border-danger' : ''} onChange={(event) => onChange({ anchorId: event.target.value || null })}>
              <option value="">选择锚点</option>
              {anchorIds.map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </Select>
          </Field>
        </div>
      ) : null}

      {row.action === 'type' ? (
        <div className="space-y-3 rounded-lg border border-border p-3">
          <Field label="输入模式">
            <Select value={row.inputMode} onChange={(event) => onChange({ inputMode: event.target.value as StepRow['inputMode'], incrementRule: event.target.value === 'incrementing' ? row.incrementRule ?? { ...DEFAULT_INCREMENT_RULE } : null })}>
              <option value="free">自由输入</option>
              <option value="incrementing">递增输入</option>
            </Select>
          </Field>
          {row.inputMode === 'free' ? (
            <Field label="输入内容" hint="包含 {input} 时运行前会要求填写；可用 {date} 等占位符">
              <Input value={String(row.value ?? '')} className="font-mono" onChange={(event) => onChange({ value: event.target.value })} />
            </Field>
          ) : row.incrementRule ? (
            <IncrementRuleForm rule={row.incrementRule} workflowId={workflowId} onChange={(rule) => onChange({ incrementRule: rule })} />
          ) : null}
        </div>
      ) : null}
      {row.action === 'hotkey' ? (
        <Field label="快捷键" hint="例如 ctrl+s、alt+tab、enter">
          <Input value={String(row.value ?? '')} className="font-mono" onChange={(event) => onChange({ value: event.target.value })} />
        </Field>
      ) : null}
      {row.action === 'ocr' ? (
        <div className="rounded-lg border border-border p-3">
          <OcrConditionForm
            matchMode={row.matchMode}
            expectedText={row.expectedText}
            timeoutSeconds={row.timeoutSeconds}
            pollIntervalSeconds={row.pollIntervalSeconds}
            onChange={(patch) => onChange(patch as Partial<StepRow>)}
          />
        </div>
      ) : null}
      {row.action === 'wait' ? (
        <Field label="等待时长（秒）">
          <Input type="number" min={0} max={3600} step={0.5} value={row.waitSeconds} onChange={(event) => onChange({ waitSeconds: Number(event.target.value) })} />
        </Field>
      ) : null}
      {['click', 'double_click', 'press_enter'].includes(row.action) ? (
        <div className="text-xs text-fg-subtle">{ACTION_LABEL[row.action]}没有额外参数。</div>
      ) : null}
    </div>
  )
}
