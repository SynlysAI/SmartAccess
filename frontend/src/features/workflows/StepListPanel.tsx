import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { AnchorPreview } from './AnchorPreview'
import { StepList } from './StepList'
import { StepParamDialog } from './StepParamDialog'
import type { AnchorOption } from './StepList'
import type { AnchorView } from '../../types/api'
import { changeAction, insertRow, moveRow, newStep, removeRow, type StepAction, type StepDefaults, type StepRow } from '../../lib/workflowSteps'

const DEFAULT_PREVIEW_HEIGHT = 300
const MIN_PREVIEW_HEIGHT = 140
const MIN_TABLE_HEIGHT = 180

/** 列表模式：步骤表格逐行填写，双击或点配置按钮打开参数弹窗，下方显示所选步骤的锚点位置。 */
export function StepListPanel({
  rows,
  defaults,
  anchorsByView,
  deviceViews,
  workflowId,
  selectedId,
  onSelect,
  onChange,
}: {
  rows: StepRow[]
  defaults: StepDefaults
  anchorsByView: AnchorOption[]
  deviceViews: AnchorView[]
  workflowId: string
  selectedId: string | null
  onSelect: (id: string | null) => void
  onChange: (rows: StepRow[]) => void
}) {
  const selectedIndex = rows.findIndex((row) => row.id === selectedId)
  const [configIndex, setConfigIndex] = useState(-1)
  const [previewHeight, setPreviewHeight] = useState(DEFAULT_PREVIEW_HEIGHT)
  const bodyRef = useRef<HTMLDivElement>(null)

  // 行被删除后，参数弹窗指向的下标要一并失效
  useEffect(() => {
    if (configIndex >= rows.length) setConfigIndex(-1)
  }, [configIndex, rows.length])

  const startResizePreview = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.preventDefault()
    const origin = event.clientY
    const start = previewHeight
    const bodyHeight = bodyRef.current?.getBoundingClientRect().height ?? 0
    const max = Math.max(MIN_PREVIEW_HEIGHT, bodyHeight - MIN_TABLE_HEIGHT)
    const onMove = (move: PointerEvent) => setPreviewHeight(Math.min(max, Math.max(MIN_PREVIEW_HEIGHT, start - (move.clientY - origin))))
    const onUp = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

  const selected = selectedIndex >= 0 ? rows[selectedIndex] : null

  return (
    <div ref={bodyRef} className="flex min-h-0 flex-1 flex-col">
      <section className="flex min-h-0 flex-1 flex-col border-b border-border bg-surface">
        <StepList
          rows={rows}
          selectedIndex={selectedIndex}
          anchorsByView={anchorsByView}
          onSelect={(index) => onSelect(rows[index]?.id ?? null)}
          onUpdate={(index, patch) => {
            const current = rows[index]
            if (!current) return
            const next = patch.action ? changeAction(current, patch.action as StepAction, defaults) : { ...current, ...patch }
            onChange(rows.map((row, i) => (i === index ? next : row)))
          }}
          onMove={(from, to) => {
            const next = moveRow(rows, from, to)
            onChange(next)
            onSelect(next[to]?.id ?? null)
          }}
          onDelete={(index) => {
            const next = removeRow(rows, index)
            onChange(next)
            if (selectedIndex === index) onSelect(null)
          }}
          onAddAction={() => {
            const { rows: next, index } = insertRow(rows, newStep('action', rows.length, defaults), rows.length)
            onChange(next)
            onSelect(next[index]?.id ?? null)
          }}
          onAddWait={() => {
            const at = selectedIndex >= 0 ? selectedIndex + 1 : rows.length
            const { rows: next, index } = insertRow(rows, newStep('wait', at, defaults), at)
            onChange(next)
            onSelect(next[index]?.id ?? null)
          }}
          onConfigure={(index) => {
            onSelect(rows[index]?.id ?? null)
            setConfigIndex(index)
          }}
        />
      </section>
      <div
        role="separator"
        aria-orientation="horizontal"
        aria-label="调整预览区高度"
        onPointerDown={startResizePreview}
        className="h-1 w-full shrink-0 cursor-row-resize bg-border transition-colors hover:bg-accent/50"
      />
      <section className="flex shrink-0 flex-col bg-surface" style={{ height: previewHeight }}>
        <AnchorPreview
          view={selected ? deviceViews.find((view) => view.view_id === selected.viewId) ?? null : null}
          anchorId={selected?.anchorId ?? null}
          stepLabel={selected ? `步骤 ${selectedIndex + 1}` : null}
        />
      </section>

      <StepParamDialog
        row={configIndex >= 0 ? (rows[configIndex] ?? null) : null}
        workflowId={workflowId}
        onCancel={() => setConfigIndex(-1)}
        onSave={(patch) => {
          if (configIndex < 0) return
          onChange(rows.map((row, i) => (i === configIndex ? { ...row, ...patch } : row)))
          setConfigIndex(-1)
        }}
      />
    </div>
  )
}
