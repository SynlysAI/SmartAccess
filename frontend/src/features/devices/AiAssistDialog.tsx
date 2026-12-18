import { AiPromptDialog } from '../../components/ui/AiPromptDialog'

/** 设备接入：AI 辅助接入弹窗。 */
export function AiAssistDialog({
  open,
  busy,
  error,
  onCancel,
  onGenerate,
}: {
  open: boolean
  busy: boolean
  error: string | null
  onCancel: () => void
  onGenerate: (prompt: string) => void
}) {
  return (
    <AiPromptDialog
      open={open}
      title="AI 辅助接入"
      description="描述这个软件界面里需要控制和识别的按钮、输入框、状态区域，AI 会根据当前截图生成锚点建议。"
      promptKey="smartaccess.lastDeviceAiPrompt"
      placeholder="例如：主界面上有「开始测试」按钮、「样品编号」输入框，结果区显示「测试完成」…"
      busy={busy}
      error={error}
      onCancel={onCancel}
      onGenerate={onGenerate}
    />
  )
}
