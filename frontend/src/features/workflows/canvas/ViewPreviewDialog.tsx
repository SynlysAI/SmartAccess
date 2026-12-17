import { useState } from 'react'
import { Dialog } from '../../../components/ui/Dialog'
import { Select } from '../../../components/ui/fields'
import { imageUrl } from '../../../lib/api'
import type { AnchorView } from '../../../types/api'

/** 视图截图弹窗：显示所选视图的校准截图，并把该视图下的全部锚点框叠加上去，当前节点的锚点高亮。 */
export function ViewPreviewDialog({
  open,
  viewId,
  anchorId,
  views,
  onClose,
}: {
  open: boolean
  viewId: string
  anchorId: string | null
  views: AnchorView[]
  onClose: () => void
}) {
  const [current, setCurrent] = useState(viewId)
  const shown = current || viewId
  const view = views.find((item) => item.view_id === shown) ?? null
  const size = view?.screenshot_size

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()} title="视图与锚点" width="max-w-4xl">
      <div className="mb-3 flex items-center gap-2 text-xs text-fg-muted">
        视图
        <Select value={shown} onChange={(event) => setCurrent(event.target.value)} className="h-7 w-40 text-xs">
          {views.map((item) => (
            <option key={item.view_id} value={item.view_id}>
              {item.view_id}
            </option>
          ))}
        </Select>
        <span className="ml-auto">{view ? `${view.anchors.length} 个锚点` : ''}</span>
      </div>
      <div className="flex h-[460px] items-center justify-center overflow-auto rounded-md bg-subtle">
        {!view?.capture_url ? (
          <div className="text-sm text-fg-subtle">该视图还没有校准截图，请先到设备接入页截图</div>
        ) : (
          <div className="relative">
            <img src={imageUrl(view.capture_url)} alt={`${view.view_id} 校准截图`} className="block max-h-[440px] max-w-full" />
            {size?.width && size.height
              ? view.anchors.map((anchor) => {
                  const region = anchor.action_region.pixel
                  const active = anchor.id === anchorId
                  return (
                    <div
                      key={anchor.id}
                      className={`pointer-events-none absolute rounded-[3px] border-2 ${active ? 'border-accent bg-accent/25' : 'border-warning bg-warning/20'}`}
                      style={{ left: `${(region.x / size.width) * 100}%`, top: `${(region.y / size.height) * 100}%`, width: `${(region.width / size.width) * 100}%`, height: `${(region.height / size.height) * 100}%` }}
                    >
                      <span className={`absolute -top-5 left-0 max-w-40 truncate rounded-sm px-1.5 py-0.5 text-[11px] leading-4 whitespace-nowrap text-white ${active ? 'bg-accent' : 'bg-warning'}`}>{anchor.id}</span>
                    </div>
                  )
                })
              : null}
          </div>
        )}
      </div>
    </Dialog>
  )
}
