import { Plus, Clock } from 'lucide-react'
import { Checkbox, NumberInput } from '../../components/ui/fields'
import { Menu } from '../../components/ui/Menu'
import { ACTION_LABEL } from '../../lib/format'
import { stepSummary } from '../../lib/stepSummary'
import type { StepRow } from '../../lib/workflowSteps'
import { cn } from '../../lib/cn'

/** 左栏步骤列表：序号、动作、锚点、参数摘要、动作后等待、执行前确认、行菜单。 */
export function StepList({
  rows,
  selectedIndex,
  onSelect,
  onUpdate,
  onMove,
  onDelete,
  onAddAction,
  onAddWait,
}: {
  rows: StepRow[]
  selectedIndex: number
  onSelect: (index: number) => void
  onUpdate: (index: number, patch: Partial<StepRow>) => void
  onMove: (from: number, to: number) => void
  onDelete: (index: number) => void
  onAddAction: () => void
  onAddWait: () => void
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-border px-4">
        <div className="text-xs font-medium text-fg-subtle">步骤 · {rows.length}</div>
        <div className="flex items-center gap-1.5">
          <button type="button" onClick={onAddAction} className="flex h-7 items-center gap-1 rounded-md px-2 text-xs text-fg-muted hover:bg-subtle hover:text-fg">
            <Plus className="h-3.5 w-3.5" />
            添加动作
          </button>
          <button type="button" onClick={onAddWait} className="flex h-7 items-center gap-1 rounded-md px-2 text-xs text-fg-muted hover:bg-subtle hover:text-fg">
            <Clock className="h-3.5 w-3.5" />
            插入等待
          </button>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {rows.length === 0 ? <div className="px-4 py-10 text-center text-xs text-fg-subtle">还没有步骤，点击「添加动作」或用 AI 生成。</div> : null}
        {rows.map((row, index) => {
          const active = index === selectedIndex
          const wait = row.action === 'wait'
          return (
            <div
              key={index}
              role="button"
              tabIndex={0}
              onClick={() => onSelect(index)}
              className={cn('border-b border-border px-4 py-2.5 transition-colors hover:bg-subtle/60', active && 'bg-subtle')}
            >
              <div className="flex items-center gap-3">
                <span className="w-5 shrink-0 text-right text-xs text-fg-subtle tabular-nums">{index + 1}</span>
                <span className="w-16 shrink-0 text-sm font-medium">{ACTION_LABEL[row.action] ?? row.action}</span>
                <span className="min-w-0 flex-1 truncate text-xs text-fg-muted">
                  {wait ? null : (
                    <span className="font-mono">
                      {row.viewId !== 'main' ? `${row.viewId} / ` : ''}
                      {row.anchorId ?? <span className="text-danger">未选锚点</span>}
                      {' · '}
                    </span>
                  )}
                  {stepSummary(row)}
                </span>
                <label className="flex shrink-0 items-center gap-1 text-xs text-fg-subtle" onClick={(event) => event.stopPropagation()}>
                  等待
                  <NumberInput
                    value={wait ? '' : row.waitSeconds}
                    step={0.5}
                    min={0}
                    max={3600}
                    disabled={wait}
                    placeholder="-"
                    onChange={(event) => onUpdate(index, { waitSeconds: Number(event.target.value) })}
                    className="h-6 w-16 text-xs"
                  />
                  s
                </label>
                <label onClick={(event) => event.stopPropagation()} title="执行前确认">
                  <Checkbox checked={row.requiresConfirmation} onChange={(event) => onUpdate(index, { requiresConfirmation: event.target.checked })} />
                </label>
                <div onClick={(event) => event.stopPropagation()}>
                  <Menu
                    items={[
                      { label: '上移', hidden: index === 0, onSelect: () => onMove(index, index - 1) },
                      { label: '下移', hidden: index === rows.length - 1, onSelect: () => onMove(index, index + 1) },
                      { label: '删除步骤', danger: true, onSelect: () => onDelete(index) },
                    ]}
                  />
                </div>
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
