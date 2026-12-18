import { useEffect, useState } from 'react'
import { Field, Input, NumberInput, Select } from '../../components/ui/fields'
import { api } from '../../lib/api'
import { validateIncrementTemplate } from '../../lib/validation'
import type { IncrementRule } from '../../lib/workflowSteps'

/** 递增输入规则：模板、起始值、计数位数、范围与循环；实时预览本次输入值。 */
export function IncrementRuleForm({
  rule,
  workflowId,
  onChange,
}: {
  rule: IncrementRule
  workflowId: string
  onChange: (rule: IncrementRule) => void
}) {
  const [preview, setPreview] = useState<number | null>(null)
  const check = validateIncrementTemplate(rule.pattern)
  const set = <K extends keyof IncrementRule>(key: K, value: IncrementRule[K]) => onChange({ ...rule, [key]: value })

  useEffect(() => {
    if (!check.ok) {
      setPreview(null)
      return
    }
    const timer = window.setTimeout(() => {
      api
        .get<{ value: number }>(
          `/api/workflows/increment-preview?workflow_id=${encodeURIComponent(workflowId)}&rule=${encodeURIComponent(JSON.stringify(rule))}`,
        )
        .then((result) => setPreview(result.value))
        .catch(() => setPreview(null))
    }, 250)
    return () => window.clearTimeout(timer)
  }, [rule, workflowId, check.ok])

  return (
    <div className="space-y-2.5">
      <Field label="变量名" hint="同一变量名共用一个计数器">
        <Input value={rule.sequence_key} onChange={(event) => set('sequence_key', event.target.value)} />
      </Field>
      <Field label="输入模板" error={check.ok ? undefined : check.message} hint="可用占位符：{device_id} {author} {date} {counter} {workflow_id} {workflow_name} {session}">
        <Input value={rule.pattern} invalid={!check.ok} className="font-mono" onChange={(event) => set('pattern', event.target.value)} />
      </Field>
      <div className="grid grid-cols-3 gap-2">
        <Field label="起始值">
          <NumberInput value={rule.start} min={0} step={1} onChange={(event) => set('start', Number(event.target.value))} />
        </Field>
        <Field label="计数位数">
          <NumberInput value={rule.width} min={1} max={12} step={1} onChange={(event) => set('width', Number(event.target.value))} />
        </Field>
        <Field label="日期格式">
          <Input value={rule.date_format} className="font-mono" onChange={(event) => set('date_format', event.target.value)} />
        </Field>
        <Field label="最小值">
          <NumberInput value={rule.min_value ?? ''} step={1} onChange={(event) => set('min_value', event.target.value === '' ? null : Number(event.target.value))} />
        </Field>
        <Field label="最大值">
          <NumberInput value={rule.max_value ?? ''} step={1} onChange={(event) => set('max_value', event.target.value === '' ? null : Number(event.target.value))} />
        </Field>
        <Field label="循环">
          <Select value={rule.cycle ? 'true' : 'false'} onChange={(event) => set('cycle', event.target.value === 'true')}>
            <option value="false">否</option>
            <option value="true">是（需填最大值）</option>
          </Select>
        </Field>
      </div>
      <div className="rounded-md bg-subtle px-3 py-2 text-xs text-fg-muted">
        本次预览值：<span className="font-mono text-fg">{check.ok && preview !== null ? `第 ${preview} 个` : '-'}</span>
      </div>
    </div>
  )
}
