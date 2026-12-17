import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { Crosshair } from 'lucide-react'
import { imageUrl } from '../../lib/api'
import { cn } from '../../lib/cn'
import type { AnchorView, RegionPixel } from '../../types/api'

/** 右侧预览：所选步骤的视图截图，高亮该步骤的锚点框与坐标。 */
export function AnchorPreview({
  view,
  anchorId,
  stepLabel,
}: {
  view: AnchorView | null
  anchorId: string | null
  stepLabel: string | null
}) {
  const anchor = view?.anchors.find((item) => item.id === anchorId) ?? null
  const size = view?.screenshot_size
  const region = anchor?.action_region.pixel ?? null
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const drag = useRef<{ startX: number; startY: number; originX: number; originY: number } | null>(null)
  // 切换步骤或视图时回到初始位置，避免沿用上一次的平移
  useEffect(() => {
    setPan({ x: 0, y: 0 })
  }, [view?.view_id, anchorId])

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-border px-4">
        <div className="min-w-0 truncate text-xs font-medium text-fg-subtle">
          {stepLabel ? `${stepLabel} · ` : ''}
          {view ? view.view_id : '视图预览'}
          {anchor ? ` / ${anchor.id}` : ''}
        </div>
        {region ? <div className="shrink-0 font-mono text-[11px] text-fg-muted">{regionText(region)}</div> : null}
      </div>
      <div
        className="flex min-h-0 flex-1 cursor-grab items-center justify-center overflow-hidden bg-subtle p-4 active:cursor-grabbing"
        onPointerDown={(event: ReactPointerEvent<HTMLDivElement>) => {
          drag.current = { startX: event.clientX, startY: event.clientY, originX: pan.x, originY: pan.y }
        }}
        onPointerMove={(event: ReactPointerEvent<HTMLDivElement>) => {
          const current = drag.current
          if (!current) return
          setPan({ x: current.originX + (event.clientX - current.startX), y: current.originY + (event.clientY - current.startY) })
        }}
        onPointerUp={() => {
          drag.current = null
        }}
      >
        {!view ? (
          <Empty text="选择一个步骤，这里显示它对应的视图截图和锚点位置" />
        ) : !view.capture_url ? (
          <Empty text="该视图还没有校准截图，请先到设备接入页截图" />
        ) : (
          <div className="relative" style={{ transform: `translate(${pan.x}px, ${pan.y}px)` }}>
            <img src={imageUrl(view.capture_url)} alt={`${view.view_id} 校准截图`} className="block max-h-[70vh] max-w-full rounded-md shadow-sm" />
            {region && size?.width && size.height ? (
              <div
                className="pointer-events-none absolute rounded-[3px] border-2 border-accent bg-accent/15"
                style={{ left: `${(region.x / size.width) * 100}%`, top: `${(region.y / size.height) * 100}%`, width: `${(region.width / size.width) * 100}%`, height: `${(region.height / size.height) * 100}%` }}
              >
                <span className={cn('absolute -top-5 left-0 max-w-48 truncate rounded-sm bg-accent px-1.5 py-0.5 text-[11px] leading-4 whitespace-nowrap text-white')}>{anchor?.id}</span>
              </div>
            ) : null}
          </div>
        )}
      </div>
    </div>
  )
}

function Empty({ text }: { text: string }) {
  return (
    <div className="flex flex-col items-center gap-2 text-center text-sm text-fg-subtle">
      <Crosshair className="h-6 w-6" strokeWidth={1.5} />
      <div className="max-w-64">{text}</div>
    </div>
  )
}

function regionText(region: RegionPixel): string {
  return `(${Math.round(region.x)}, ${Math.round(region.y)}, ${Math.round(region.width)}, ${Math.round(region.height)})`
}
