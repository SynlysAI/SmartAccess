import { useEffect, useState } from 'react'
import { Button } from '../../components/ui/Button'
import { Dialog } from '../../components/ui/Dialog'
import { Input } from '../../components/ui/fields'

/** 单个文本输入的命名对话框（添加锚点 / 新增视图）。 */
export function PromptDialog({
  open,
  title,
  label,
  defaultValue,
  validate,
  onCancel,
  onSubmit,
}: {
  open: boolean
  title: string
  label: string
  defaultValue: string
  validate?: (value: string) => string | null
  onCancel: () => void
  onSubmit: (value: string) => void
}) {
  const [value, setValue] = useState(defaultValue)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    if (open) {
      setValue(defaultValue)
      setError(null)
    }
  }, [open, defaultValue])
  const submit = () => {
    const next = value.trim()
    const problem = next ? (validate?.(next) ?? null) : '不能为空'
    if (problem) {
      setError(problem)
      return
    }
    onSubmit(next)
  }
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => !next && onCancel()}
      title={title}
      width="max-w-sm"
      footer={
        <>
          <Button variant="default" onClick={onCancel}>
            取消
          </Button>
          <Button variant="primary" onClick={submit}>
            确定
          </Button>
        </>
      }
    >
      <label className="block text-xs text-fg-muted">
        {label}
        <Input
          autoFocus
          value={value}
          invalid={Boolean(error)}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => event.key === 'Enter' && submit()}
          className="mt-1.5"
        />
        {error ? <div className="mt-1 text-xs text-danger">{error}</div> : null}
      </label>
    </Dialog>
  )
}
