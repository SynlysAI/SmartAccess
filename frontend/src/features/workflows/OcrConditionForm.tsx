import { Field, Input, NumberInput, Select } from '../../components/ui/fields'
import { MATCH_MODES } from '../../lib/workflowSteps'

/** OCR 识别条件：匹配方式、期望文本（| 分隔多候选）、超时与轮询间隔。 */
export function OcrConditionForm({
  matchMode,
  expectedText,
  timeoutSeconds,
  pollIntervalSeconds,
  onChange,
}: {
  matchMode: string
  expectedText: string
  timeoutSeconds: number | null
  pollIntervalSeconds: number | null
  onChange: (patch: { matchMode?: string; expectedText?: string; timeoutSeconds?: number | null; pollIntervalSeconds?: number | null }) => void
}) {
  const needsText = ['contains', 'equals', 'regex'].includes(matchMode)
  return (
    <div className="space-y-2.5">
      <div className="grid grid-cols-2 gap-2">
        <Field label="匹配方式">
          <Select value={matchMode} onChange={(event) => onChange({ matchMode: event.target.value })}>
            {MATCH_MODES.map((mode) => (
              <option key={mode.value} value={mode.value}>
                {mode.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="识别超时（秒）">
          <NumberInput value={timeoutSeconds ?? ''} min={0.1} step={1} onChange={(event) => onChange({ timeoutSeconds: event.target.value === '' ? null : Number(event.target.value) })} />
        </Field>
      </div>
      <Field label="期望文本" hint="多个候选用 | 分隔，任一匹配即通过；regex 模式按正则匹配" error={needsText && !expectedText.trim() ? '该匹配方式需要期望文本' : undefined}>
        <Input value={expectedText} invalid={needsText && !expectedText.trim()} className="font-mono" onChange={(event) => onChange({ expectedText: event.target.value })} />
      </Field>
      <Field label="轮询间隔（秒）">
        <NumberInput value={pollIntervalSeconds ?? ''} min={0.1} step={0.1} onChange={(event) => onChange({ pollIntervalSeconds: event.target.value === '' ? null : Number(event.target.value) })} />
      </Field>
    </div>
  )
}
