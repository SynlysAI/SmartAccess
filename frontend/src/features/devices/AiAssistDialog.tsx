import { useEffect, useState } from 'react'
import { Sparkles } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { Dialog } from '../../components/ui/Dialog'
import { Textarea } from '../../components/ui/fields'

const PROMPT_KEY = 'smartaccess.lastDeviceAiPrompt'

/** AI 辅助接入：输入界面描述，调用多模态模型生成锚点建议。 */
export function AiAssistDialog({
  open,
  aiLabel,
  busy,
  error,
  onCancel,
  onGenerate,
}: {
  open: boolean
  aiLabel: string
  busy: boolean
  error: string | null
  onCancel: () => void
  onGenerate: (prompt: string) => void
}) {
  const [prompt, setPrompt] = useState('')
  useEffect(() => {
    if (open) setPrompt(window.localStorage.getItem(PROMPT_KEY) ?? '')
  }, [open])
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => !next && !busy && onCancel()}
      title="AI 辅助接入"
      description={`描述这个软件界面里需要控制和识别的按钮、输入框、状态区域。当前模型：${aiLabel}`}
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
              window.localStorage.setItem(PROMPT_KEY, prompt)
              onGenerate(prompt.trim())
            }}
          >
            <Sparkles className={busy ? 'h-4 w-4 animate-spin' : 'h-4 w-4'} />
            {busy ? '生成中…' : '生成锚点建议'}
          </Button>
        </>
      }
    >
      <Textarea value={prompt} onChange={(event) => setPrompt(event.target.value)} placeholder="例如：主界面上有「开始测试」按钮、「样品编号」输入框，结果区显示「测试完成」…" className="min-h-40" />
      {error ? <div className="mt-2 text-xs text-danger">{error}</div> : null}
    </Dialog>
  )
}
