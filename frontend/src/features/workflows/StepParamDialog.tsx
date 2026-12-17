import { useState } from 'react'
import { Button } from '../../components/ui/Button'
import { Dialog } from '../../components/ui/Dialog'
import { Field, Input, Select } from '../../components/ui/fields'
import { ACTION_LABEL } from '../../lib/format'
import { DEFAULT_INCREMENT_RULE, type StepRow } from '../../lib/workflowSteps'
import { IncrementRuleForm } from './IncrementRuleForm'
import { OcrConditionForm } from './OcrConditionForm'

/** 动作参数配置弹窗：双击参数摘要或点配置按钮打开，确定后一次性写回该步骤。 */
export function StepParamDialog({
  row,
  workflowId,
  onCancel,
  onSave,
}: {
  row: StepRow | null
  workflowId: string
  onCancel: () => void
  onSave: (patch: Partial<StepRow>) => void
}) {
  return (
    <Dialog open={row !== null} onOpenChange={(open) => !open && onCancel()} title="动作参数配置" description={row ? `「${ACTION_LABEL[row.action] ?? row.action}」的参数` : undefined} width="max-w-xl">
      {row ? <ParamForm key={`${row.id}-${row.action}`} row={row} workflowId={workflowId} onCancel={onCancel} onSave={onSave} /> : null}
    </Dialog>
  )
}

function ParamForm({ row, workflowId, onCancel, onSave }: { row: StepRow; workflowId: string; onCancel: () => void; onSave: (patch: Partial<StepRow>) => void }) {
  const [draft, setDraft] = useState<StepRow>(row)
  const patch = (next: Partial<StepRow>) => setDraft((prev) => ({ ...prev, ...next }))
  const plain = ['click', 'double_click', 'press_enter'].includes(draft.action)

  return (
    <div className="space-y-3">
      {draft.action === 'type' ? (
        <>
          <Field label="输入模式">
            <Select value={draft.inputMode} onChange={(event) => patch({ inputMode: event.target.value as StepRow['inputMode'], incrementRule: event.target.value === 'incrementing' ? draft.incrementRule ?? { ...DEFAULT_INCREMENT_RULE } : null })}>
              <option value="free">自由输入</option>
              <option value="incrementing">递增输入</option>
            </Select>
          </Field>
          {draft.inputMode === 'free' ? (
            <Field label="输入内容" hint="包含 {input} 时运行前会要求填写；可用 {date} 等占位符">
              <Input value={String(draft.value ?? '')} className="font-mono" onChange={(event) => patch({ value: event.target.value })} />
            </Field>
          ) : draft.incrementRule ? (
            <IncrementRuleForm rule={draft.incrementRule} workflowId={workflowId} onChange={(rule) => patch({ incrementRule: rule })} />
          ) : null}
        </>
      ) : null}
      {draft.action === 'hotkey' ? (
        <Field label="快捷键" hint="例如 ctrl+s、alt+tab、enter">
          <Input value={String(draft.value ?? '')} className="font-mono" onChange={(event) => patch({ value: event.target.value })} />
        </Field>
      ) : null}
      {draft.action === 'ocr' ? (
        <OcrConditionForm
          matchMode={draft.matchMode}
          expectedText={draft.expectedText}
          timeoutSeconds={draft.timeoutSeconds}
          pollIntervalSeconds={draft.pollIntervalSeconds}
          onChange={(next) => patch(next as Partial<StepRow>)}
        />
      ) : null}
      {draft.action === 'wait' ? (
        <Field label="等待时长（秒）">
          <Input type="number" min={0} max={3600} step={0.5} value={draft.waitSeconds} onChange={(event) => patch({ waitSeconds: Number(event.target.value) })} />
        </Field>
      ) : null}
      {plain ? <div className="text-sm text-fg-subtle">{ACTION_LABEL[draft.action]}没有额外参数。</div> : null}
      <div className="flex justify-end gap-2 pt-2">
        <Button variant="default" onClick={onCancel}>
          取消
        </Button>
        <Button variant="primary" onClick={() => onSave(draft)}>
          确定
        </Button>
      </div>
    </div>
  )
}
