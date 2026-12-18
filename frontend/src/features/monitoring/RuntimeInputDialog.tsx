import { useEffect, useState } from 'react'
import { Button } from '../../components/ui/Button'
import { Dialog } from '../../components/ui/Dialog'
import { Field, Input } from '../../components/ui/fields'
import { ACTION_LABEL } from '../../lib/format'
import type { InputField } from '../../types/api'

/** 运行前填写输入步骤的值；全部必填。 */
export function RuntimeInputDialog({
  fields,
  open,
  onCancel,
  onStart,
}: {
  fields: InputField[]
  open: boolean
  onCancel: () => void
  onStart: (values: Record<string, string>) => void
}) {
  const [values, setValues] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  useEffect(() => {
    if (open) {
      setValues({})
      setError('')
    }
  }, [open, fields])

  const submit = () => {
    const missing = fields.filter((field) => !values[field.step_id]?.trim())
    if (missing.length) {
      setError(`请填写：${missing.map((field) => field.step_id).join('、')}`)
      return
    }
    onStart(Object.fromEntries(fields.map((field) => [field.step_id, values[field.step_id]?.trim() ?? ''])))
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onCancel()
      }}
      title="填写运行参数"
      description="本次运行需要以下输入，全部为必填项。"
      footer={
        <>
          <Button variant="default" onClick={onCancel}>
            取消
          </Button>
          <Button variant="primary" onClick={submit}>
            开始运行
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {fields.map((field) => (
          <Field key={field.step_id} label={`${field.step_id} / ${ACTION_LABEL[field.action] ?? field.action} / ${field.anchor_id ?? '-'}`}>
            <Input
              value={values[field.step_id] ?? ''}
              placeholder={field.template.replace('{input}', '')}
              onChange={(event) => setValues((prev) => ({ ...prev, [field.step_id]: event.target.value }))}
              onKeyDown={(event) => {
                if (event.key === 'Enter') submit()
              }}
            />
          </Field>
        ))}
        {error ? <div className="text-xs text-danger">{error}</div> : null}
      </div>
    </Dialog>
  )
}
