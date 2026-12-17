import { Button } from '../../components/ui/Button'
import { Dialog } from '../../components/ui/Dialog'

/** OCR 校验预览结果。 */
export function OcrPreviewDialog({
  preview,
  onClose,
}: {
  preview: { anchorId: string; mode: string; text: string; confidence: number; detail: string } | null
  onClose: () => void
}) {
  return (
    <Dialog
      open={preview !== null}
      onOpenChange={(next) => !next && onClose()}
      title="校验预览"
      description="对当前截图中第一个配置了校验的锚点执行一次 OCR 识别"
      width="max-w-lg"
      footer={
        <Button variant="primary" onClick={onClose}>
          关闭
        </Button>
      }
    >
      {preview ? (
        <div className="space-y-2 text-sm">
          <div className="flex justify-between">
            <span className="text-fg-muted">锚点</span>
            <span className="font-mono text-xs">{preview.anchorId}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-fg-muted">校验方式</span>
            <span>{preview.mode}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-fg-muted">置信度</span>
            <span>{preview.confidence.toFixed(3)}</span>
          </div>
          <div className="rounded-md bg-subtle p-3">
            <div className="mb-1 text-xs text-fg-subtle">识别文本</div>
            <div className="whitespace-pre-wrap font-mono text-xs">{preview.text || '（空）'}</div>
          </div>
          {preview.detail ? <div className="text-xs text-fg-subtle">{preview.detail}</div> : null}
        </div>
      ) : null}
    </Dialog>
  )
}
