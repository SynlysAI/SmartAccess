import { useEffect, useState } from 'react'
import { ChevronDown, Sparkles } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { Textarea } from '../../components/ui/fields'

const PROMPT_KEY = 'smartaccess.lastWorkflowAiPrompt'

/** 顶部 AI 生成条：输入实验步骤描述，调用文字模型生成工作流。 */
export function AiGenerateBar({
  aiLabel,
  busy,
  reasoning,
  disabled,
  onGenerate,
}: {
  aiLabel: string
  busy: boolean
  reasoning: string | null
  disabled: boolean
  onGenerate: (prompt: string) => void
}) {
  const [prompt, setPrompt] = useState(() => window.localStorage.getItem(PROMPT_KEY) ?? '')
  const [open, setOpen] = useState(false)
  useEffect(() => {
    if (reasoning) setOpen(true)
  }, [reasoning])
  return (
    <div className="border-b border-border px-6 py-3">
      <div className="flex items-start gap-3">
        <Textarea
          value={prompt}
          onChange={(event) => setPrompt(event.target.value)}
          placeholder="描述实验步骤或自动化目标，例如：打开软件后点击「开始测试」，输入样品编号，等待结果区显示「测试完成」…"
          className="min-h-16 flex-1"
        />
        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <Button variant="primary" size="sm" disabled={busy || disabled || !prompt.trim()} onClick={() => { window.localStorage.setItem(PROMPT_KEY, prompt); onGenerate(prompt.trim()) }}>
            <Sparkles className={busy ? 'h-3.5 w-3.5 animate-spin' : 'h-3.5 w-3.5'} />
            {busy ? '生成中…' : 'AI 生成'}
          </Button>
          <span className="text-[11px] text-fg-subtle">{aiLabel}</span>
        </div>
      </div>
      {reasoning ? (
        <div className="mt-2">
          <button type="button" onClick={() => setOpen(!open)} className="flex items-center gap-1 text-xs text-accent hover:underline">
            <ChevronDown className={`h-3.5 w-3.5 transition-transform ${open ? '' : '-rotate-90'}`} />
            AI 说明
          </button>
          {open ? <div className="mt-1.5 whitespace-pre-wrap rounded-md bg-accent-soft/50 px-3 py-2 text-xs leading-relaxed text-fg-muted">{reasoning}</div> : null}
        </div>
      ) : null}
    </div>
  )
}
