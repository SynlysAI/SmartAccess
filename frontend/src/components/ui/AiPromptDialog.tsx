import { useEffect, useState } from 'react'
import { Sparkles } from 'lucide-react'
import { Button } from './Button'
import { Dialog } from './Dialog'
import { Textarea } from './fields'

/** 单段描述 → AI 生成的通用对话框；promptKey 记住上次输入。 */
export function AiPromptDialog({
  open,
  title,
  description,
  promptKey,
  placeholder,
  busy,
  error,
  onCancel,
  onGenerate,
}: {
  open: boolean
  title: string
  description: string
  promptKey: string
  placeholder: string
  busy: boolean
  error: string | null
  onCancel: () => void
  onGenerate: (prompt: string) => void
}) {
  const [prompt, setPrompt] = useState('')
  useEffect(() => {
    if (open) setPrompt(window.localStorage.getItem(promptKey) ?? '')
  }, [open, promptKey])
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => !next && !busy && onCancel()}
      title={title}
      description={description}
      width="max-w-xl"
      footer={
        <>
          <Button variant="default" disabled={busy} onClick={onCancel}>
            取消
          </Button>
          <Button
            variant="primary"
            disabled={busy || !prompt.trim()}
            onClick={() => {
              window.localStorage.setItem(promptKey, prompt)
              onGenerate(prompt.trim())
            }}
          >
            <Sparkles className={busy ? 'h-4 w-4 animate-spin' : 'h-4 w-4'} />
            {busy ? '生成中…' : '生成'}
          </Button>
        </>
      }
    >
      <Textarea value={prompt} onChange={(event) => setPrompt(event.target.value)} placeholder={placeholder} className="min-h-40" />
      {error ? <div className="mt-2 text-xs text-danger">{error}</div> : null}
    </Dialog>
  )
}
