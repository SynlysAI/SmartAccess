import type { AnchorOption } from './StepList'
import { StepList } from './StepList'
import type { AnchorView } from '../../types/api'
import { changeAction, insertRow, moveRow, newStep, removeRow, type StepAction, type StepDefaults, type StepRow } from '../../lib/workflowSteps'

/** 列表模式的步骤表格：点击行选中，动作、视图、锚点可就地改；完整参数在右侧栏填写。 */
export function StepListPanel({
  rows,
  defaults,
  anchorsByView,
  deviceViews,
  selectedId,
  onSelect,
  onChange,
}: {
  rows: StepRow[]
  defaults: StepDefaults
  anchorsByView: AnchorOption[]
  deviceViews: AnchorView[]
  selectedId: string | null
  onSelect: (id: string | null) => void
  onChange: (rows: StepRow[]) => void
}) {
  const selectedIndex = rows.findIndex((row) => row.id === selectedId)

  return (
    <section className="flex min-h-0 flex-1 flex-col bg-surface">
      <StepList
        rows={rows}
        selectedIndex={selectedIndex}
        anchorsByView={anchorsByView}
        deviceViews={deviceViews}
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
      />
    </section>
  )
}
