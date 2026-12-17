import { useCallback, useEffect, useRef, useState, type MouseEvent as ReactMouseEvent } from 'react'
import { Maximize2, Minus, Plus } from 'lucide-react'
import { clampRect, fitScale, imageToScreen, moveRect, resizeRect, screenToImage, type Handle, type Point, type Rect, type Size } from '../../lib/geometry'
import { cn } from '../../lib/cn'
import { roiText, type Roi } from '../../lib/devices'

const MIN_ZOOM = 0.25
const MAX_ZOOM = 4
const ZOOM_STEP = 1.15
const HANDLE = 10
const HANDLES: Handle[] = ['nw', 'ne', 'sw', 'se']

interface Viewport {
  zoom: number
  offset: Point
}

type Drag =
  | { kind: 'move'; id: string; start: Point; original: Rect }
  | { kind: 'resize'; id: string; handle: Handle; start: Point; original: Rect }
  | { kind: 'pan'; startLocal: Point; originalOffset: Point }

/** ROI 截图画布：适应/以鼠标为中心缩放/平移，拖动与四角缩放 ROI，右键删除，底部坐标读数。 */
export function RoiCanvas({
  image,
  imageSize,
  rois,
  selectedId,
  onSelect,
  onChange,
  onContextRoi,
}: {
  image: string | null
  imageSize: Size
  rois: Roi[]
  selectedId: string | null
  onSelect: (id: string | null) => void
  onChange: (rois: Roi[]) => void
  onContextRoi: (id: string) => void
}) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [container, setContainer] = useState<Size>({ width: 0, height: 0 })
  // zoom 与 offset 必须一起更新，否则缩放锚点（鼠标下的点）会对不上
  const [viewport, setViewport] = useState<Viewport>({ zoom: 1, offset: { x: 0, y: 0 } })
  const [cursor, setCursor] = useState<Point | null>(null)
  const [draft, setDraft] = useState<Roi | null>(null)
  const drag = useRef<Drag | null>(null)

  const { zoom, offset } = viewport
  const fit = fitScale(imageSize, container)
  const scale = fit * zoom

  const centeredOffset = (at: number): Point => ({ x: (container.width - imageSize.width * at) / 2, y: (container.height - imageSize.height * at) / 2 })

  // 新截图：重置缩放并居中
  useEffect(() => {
    setViewport({ zoom: 1, offset: centeredOffset(fitScale(imageSize, container)) })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [imageSize.width, imageSize.height])

  // 容器尺寸变化：保持缩放重新居中；滚轮缩放不走这里，保持鼠标下的点不动
  useEffect(() => {
    setViewport((prev) => ({ ...prev, offset: centeredOffset(fitScale(imageSize, container) * prev.zoom) }))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [container.width, container.height])

  useEffect(() => {
    const element = containerRef.current
    if (!element) return
    const observer = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect
      if (rect) setContainer({ width: rect.width, height: rect.height })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  const toLocal = (event: { clientX: number; clientY: number }): Point => {
    const bounds = containerRef.current?.getBoundingClientRect()
    return { x: event.clientX - (bounds?.left ?? 0), y: event.clientY - (bounds?.top ?? 0) }
  }

  const toImage = useCallback((event: { clientX: number; clientY: number }): Point => screenToImage(toLocal(event), scale, offset), [scale, offset])

  const applyZoom = (next: number, anchor?: Point) => {
    const clamped = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, next))
    if (clamped === zoom) return
    const anchorScreen = anchor ?? { x: container.width / 2, y: container.height / 2 }
    const imagePoint = screenToImage(anchorScreen, scale, offset)
    const nextScale = fit * clamped
    setViewport({ zoom: clamped, offset: { x: anchorScreen.x - imagePoint.x * nextScale, y: anchorScreen.y - imagePoint.y * nextScale } })
  }

  // React 的 onWheel 是被动监听，preventDefault 无效；Ctrl+滚轮必须用非被动原生监听拦截浏览器缩放
  useEffect(() => {
    const element = containerRef.current
    if (!element) return
    const onWheel = (event: WheelEvent) => {
      if (!event.ctrlKey) return
      event.preventDefault()
      applyZoom(zoom * (event.deltaY < 0 ? ZOOM_STEP : 1 / ZOOM_STEP), toLocal(event))
    }
    element.addEventListener('wheel', onWheel, { passive: false })
    return () => element.removeEventListener('wheel', onWheel)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [zoom, scale, offset, fit, container.width, container.height])

  const onPointerDown = (event: ReactMouseEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement
    const point = toImage(event)
    // 手柄是 ROI 框的子元素，要从最近的带 data-roi 的祖先取 ID
    const roiElement = target.closest('[data-roi]') as HTMLElement | null
    const roiId = roiElement?.dataset.roi
    const handle = target.dataset.handle as Handle | undefined
    if (roiId) {
      event.stopPropagation()
      onSelect(roiId)
      const roi = draftOf(roiId)
      if (!roi) return
      drag.current = handle
        ? { kind: 'resize', id: roiId, handle, start: point, original: rectOf(roi) }
        : { kind: 'move', id: roiId, start: point, original: rectOf(roi) }
      setDraft(roi)
      return
    }
    if (zoom > 1) {
      drag.current = { kind: 'pan', startLocal: toLocal(event), originalOffset: offset }
    } else {
      onSelect(null)
    }
  }

  const rectOf = (roi: Roi): Rect => ({ x: roi.x, y: roi.y, width: roi.width, height: roi.height })
  const draftOf = (id: string): Roi | undefined => (draft?.id === id ? draft : rois.find((roi) => roi.id === id))

  const onPointerMove = (event: ReactMouseEvent<HTMLDivElement>) => {
    const point = toImage(event)
    setCursor(point)
    const current = drag.current
    if (!current) return
    if (current.kind === 'pan') {
      const local = toLocal(event)
      setViewport((prev) => ({ ...prev, offset: { x: current.originalOffset.x + (local.x - current.startLocal.x), y: current.originalOffset.y + (local.y - current.startLocal.y) } }))
      return
    }
    const dx = point.x - current.start.x
    const dy = point.y - current.start.y
    const moved = current.kind === 'move' ? moveRect(current.original, dx, dy) : resizeRect(current.original, current.handle, dx, dy)
    const clamped = clampRect(moved, imageSize)
    const next: Roi = { ...(draftOf(current.id) as Roi), ...clamped }
    setDraft(next)
  }

  const onPointerUp = () => {
    const current = drag.current
    drag.current = null
    if (!current || current.kind === 'pan' || !draft) return
    onChange(rois.map((roi) => (roi.id === current.id ? draft : roi)))
    setDraft(null)
  }

  const display = (roi: Roi) => (draft?.id === roi.id ? draft : roi)
  const selectedRoi = rois.find((roi) => roi.id === selectedId) ?? null

  const fitToContainer = () => setViewport({ zoom: 1, offset: centeredOffset(fit) })

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div
        ref={containerRef}
        className={cn('relative min-h-0 flex-1 overflow-hidden bg-subtle select-none', zoom > 1 ? 'cursor-grab' : '')}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerLeave={() => {
          setCursor(null)
          onPointerUp()
        }}
      >
        {image ? (
          <img
            src={image}
            alt="校准截图"
            draggable={false}
            className="pointer-events-none absolute max-w-none"
            style={{ left: offset.x, top: offset.y, width: imageSize.width * scale, height: imageSize.height * scale }}
          />
        ) : (
          <div className="absolute inset-0 flex items-center justify-center text-sm text-fg-subtle">先在左侧扫描窗口并截图，再在截图上标注锚点</div>
        )}
        {image
          ? rois.map((roi) => {
              const rect = imageToScreen(display(roi), scale, offset)
              const selected = selectedId === roi.id
              const validation = roi.kind === 'validation'
              return (
                <div
                  key={roi.id}
                  data-roi={roi.id}
                  className={cn(
                    'absolute cursor-move rounded-[3px] border',
                    validation ? 'border-dashed border-warning bg-warning/10' : 'border-accent bg-accent/10',
                    selected && 'ring-2 ring-accent ring-offset-0',
                  )}
                  style={{ left: rect.x, top: rect.y, width: rect.width, height: rect.height }}
                  onContextMenu={(event) => {
                    event.preventDefault()
                    onContextRoi(roi.id)
                  }}
                >
                  <span
                    className={cn(
                      'absolute -top-5 left-0 max-w-48 truncate rounded-sm px-1.5 py-0.5 text-[11px] leading-4 whitespace-nowrap',
                      validation ? 'bg-warning text-white' : 'bg-accent text-white',
                    )}
                  >
                    {roi.id}
                  </span>
                  {selected
                    ? HANDLES.map((handle) => (
                        <span
                          key={handle}
                          data-handle={handle}
                          className="absolute z-10 h-2.5 w-2.5 cursor-nwse-resize rounded-sm border border-white bg-accent shadow-sm"
                          style={{
                            left: handle.includes('w') ? -HANDLE / 2 : undefined,
                            right: handle.includes('e') ? -HANDLE / 2 : undefined,
                            top: handle.includes('n') ? -HANDLE / 2 : undefined,
                            bottom: handle.includes('s') ? -HANDLE / 2 : undefined,
                          }}
                        />
                      ))
                    : null}
                </div>
              )
            })
          : null}
      </div>
      <div className="flex h-9 shrink-0 items-center justify-between border-t border-border bg-surface px-3 text-xs text-fg-muted">
        <span className="font-mono tabular-nums">
          {selectedRoi ? `${selectedRoi.id} ${roiText(display(selectedRoi))}` : ''}
          {cursor && image ? `${selectedRoi ? ' · ' : ''}鼠标 (${Math.round(cursor.x)}, ${Math.round(cursor.y)})` : ''}
        </span>
        <div className="flex items-center gap-1">
          <button type="button" aria-label="缩小" onClick={() => applyZoom(zoom / 1.25)} className="flex h-6 w-6 items-center justify-center rounded-md hover:bg-subtle">
            <Minus className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={fitToContainer} className="flex h-6 items-center gap-1 rounded-md px-2 hover:bg-subtle">
            <Maximize2 className="h-3 w-3" />
            适应
          </button>
          <span className="w-11 text-center font-mono tabular-nums">{image ? `${Math.round(scale * 100)}%` : '—'}</span>
          <button type="button" aria-label="放大" onClick={() => applyZoom(zoom * 1.25)} className="flex h-6 w-6 items-center justify-center rounded-md hover:bg-subtle">
            <Plus className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  )
}
