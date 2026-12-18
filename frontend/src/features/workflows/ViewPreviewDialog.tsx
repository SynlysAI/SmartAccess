import { useState } from 'react'
import { Dialog } from '../../components/ui/Dialog'
import { Select } from '../../components/ui/fields'
import { imageUrl } from '../../lib/api'
import { cn } from '../../lib/cn'
import type { AnchorView } from '../../types/api'

/** 视图截图弹窗：左侧为校准截图与锚点框（按原始尺寸显示，可滚动），右侧为锚点列表；两者互相高亮。 */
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
  const [hovered, setHovered] = useState<string | null>(null)
  const shown = current || viewId
  const view = views.find((item) => item.view_id === shown) ?? null
  const size = view?.screenshot_size
  const focus = hovered ?? anchorId

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()} title="视图与锚点" width="max-w-6xl">
      <div className="mb-3 flex items-center gap-2 text-xs text-fg-muted">
        视图
        <Select
          value={shown}
          onChange={(event) => {
            setCurrent(event.target.value)
            setHovered(null)
          }}
          className="h-7 w-40 text-xs"
        >
          {views.map((item) => (
            <option key={item.view_id} value={item.view_id}>
              {item.view_id}
            </option>
          ))}
        </Select>
        <span className="ml-auto">{view ? `${view.anchors.length} 个锚点` : ''}</span>
      </div>
      <div className="flex h-[520px] gap-3">
        <div className="min-w-0 flex-1 overflow-auto rounded-md bg-subtle">
          {!view?.capture_url ? (
            <div className="flex h-full items-center justify-center text-sm text-fg-subtle">该视图还没有校准截图，请先到设备接入页截图</div>
          ) : (
            <div className="relative min-w-fit">
              {/* 按原始尺寸渲染：缩小后相邻锚点框会叠在一起看不清，超出部分靠滚动查看 */}
              <img
                src={imageUrl(view.capture_url)}
                alt={`${view.view_id} 校准截图`}
                draggable={false}
                className="block max-w-none"
                style={size?.width ? { width: size.width, height: 'auto' } : undefined}
              />
              {size?.width && size.height
                ? view.anchors.map((anchor) => {
                    const region = anchor.action_region.pixel
                    const active = focus === anchor.id
                    return (
                      <div
                        key={anchor.id}
                        data-anchor-id={anchor.id}
                        className={cn(
                          'pointer-events-none absolute rounded-[3px] border-2 transition-colors',
                          active ? 'border-accent bg-accent/25' : 'border-warning bg-warning/20',
                          hovered && !active && 'opacity-40',
                        )}
                        style={{ left: `${(region.x / size.width) * 100}%`, top: `${(region.y / size.height) * 100}%`, width: `${(region.width / size.width) * 100}%`, height: `${(region.height / size.height) * 100}%` }}
                      >
                        <span className={cn('absolute -top-5 left-0 max-w-48 truncate rounded-sm px-1.5 py-0.5 text-[11px] leading-4 whitespace-nowrap text-white', active ? 'bg-accent' : 'bg-warning')}>{anchor.id}</span>
                      </div>
                    )
                  })
                : null}
            </div>
          )}
        </div>
        <aside className="flex w-[220px] shrink-0 flex-col overflow-hidden rounded-md border border-border">
          <div className="flex h-8 shrink-0 items-center border-b border-border px-3 text-xs font-medium text-fg-subtle">锚点</div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {view?.anchors.length === 0 ? <div className="px-3 py-6 text-center text-xs text-fg-subtle">该视图没有锚点</div> : null}
            {view?.anchors.map((anchor) => {
              const active = anchor.id === anchorId
              return (
                <button
                  key={anchor.id}
                  type="button"
                  onMouseEnter={() => setHovered(anchor.id)}
                  onMouseLeave={() => setHovered(null)}
                  className={cn('flex w-full items-start gap-2 border-b border-border px-3 py-2 text-left last:border-b-0 hover:bg-subtle', active && 'bg-accent-soft')}
                >
                  <span className={cn('mt-1 h-2 w-2 shrink-0 rounded-sm', active ? 'bg-accent' : 'bg-warning')} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-mono text-xs font-medium" title={anchor.id}>{anchor.id}</span>
                    <span className="block truncate font-mono text-[11px] text-fg-muted">{regionText(anchor.action_region.pixel)}</span>
                  </span>
                  {active ? <span className="shrink-0 text-[11px] text-accent">当前</span> : null}
                </button>
              )
            })}
          </div>
        </aside>
      </div>
    </Dialog>
  )
}

function regionText(region: { x: number; y: number; width: number; height: number }): string {
  return `(${Math.round(region.x)}, ${Math.round(region.y)}, ${Math.round(region.width)}, ${Math.round(region.height)})`
}
