import { Clock, Plus, Settings2 } from 'lucide-react'
import { Checkbox, NumberInput, Select } from '../../components/ui/fields'
import { Menu } from '../../components/ui/Menu'
import { STEP_ACTIONS } from '../../lib/workflowSteps'
import { summaryOf, type StepAction, type StepRow } from '../../lib/workflowSteps'
import { cn } from '../../lib/cn'

export interface AnchorOption {
  viewId: string
  anchorIds: string[]
}

/** 列模板：序号 / 动作 / 视图 / 锚点 / 参数摘要 / 配置 / 动作后等待 / 执行前确认 / 行菜单。 */
const COLUMNS = 'grid grid-cols-[28px_104px_104px_minmax(120px,1fr)_minmax(140px,1.4fr)_28px_92px_64px_28px] items-center gap-2'

/** 步骤表格：动作、视图、锚点在行内下拉选择，参数摘要双击或点配置按钮打开参数弹窗。 */
export function StepList({
  rows,
  selectedIndex,
  anchorsByView,
  onSelect,
  onUpdate,
  onMove,
  onDelete,
  onAddAction,
  onAddWait,
  onConfigure,
}: {
  rows: StepRow[]
  selectedIndex: number
  anchorsByView: AnchorOption[]
  onSelect: (index: number) => void
  onUpdate: (index: number, patch: Partial<StepRow>) => void
  onMove: (from: number, to: number) => void
  onDelete: (index: number) => void
  onAddAction: () => void
  onAddWait: () => void
  onConfigure: (index: number) => void
}) {
  const views = anchorsByView.length ? anchorsByView : [{ viewId: 'main', anchorIds: [] as string[] }]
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
      <div className={`${COLUMNS} shrink-0 border-b border-border bg-subtle/60 px-4 py-1.5 text-[11px] text-fg-subtle`}>
        <span className="text-right">#</span>
        <span>动作</span>
        <span>视图</span>
        <span>锚点</span>
        <span title="双击打开参数配置">参数</span>
        <span />
        <span title="动作执行完成后再等待的秒数">动作后等待</span>
        <span title="勾选后该步骤执行前会弹窗等待人工确认">执行前确认</span>
        <span />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {rows.length === 0 ? <div className="px-4 py-10 text-center text-xs text-fg-subtle">还没有步骤，点击「添加动作」或用 AI 生成。</div> : null}
        {rows.map((row, index) => {
          const active = index === selectedIndex
          const wait = row.action === 'wait'
          const anchorIds = views.find((view) => view.viewId === row.viewId)?.anchorIds ?? []
          return (
            <div
              key={index}
              role="button"
              tabIndex={0}
              onClick={() => onSelect(index)}
              className={cn(`${COLUMNS} border-b border-border px-4 py-1.5 transition-colors hover:bg-subtle/60`, active && 'bg-subtle')}
            >
              <span className="text-right text-xs text-fg-subtle tabular-nums">{index + 1}</span>
              <span onClick={(event) => event.stopPropagation()}>
                <Select value={row.action} onChange={(event) => onUpdate(index, { action: event.target.value as StepAction })} className="h-7 px-1.5 text-xs">
                  {STEP_ACTIONS.map((action) => (
                    <option key={action.value} value={action.value}>
                      {action.label}
                    </option>
                  ))}
                </Select>
              </span>
              {wait ? (
                <span className="text-xs text-fg-subtle">—</span>
              ) : (
                <span onClick={(event) => event.stopPropagation()}>
                  <Select value={row.viewId} onChange={(event) => onUpdate(index, { viewId: event.target.value, anchorId: null })} className="h-7 px-1.5 text-xs">
                    {views.map((view) => (
                      <option key={view.viewId} value={view.viewId}>
                        {view.viewId}
                      </option>
                    ))}
                  </Select>
                </span>
              )}
              {wait ? (
                <span className="text-xs text-fg-subtle">—</span>
              ) : (
                <span onClick={(event) => event.stopPropagation()}>
                  <Select
                    value={row.anchorId ?? ''}
                    onChange={(event) => onUpdate(index, { anchorId: event.target.value || null })}
                    className={cn('h-7 px-1.5 text-xs', !row.anchorId && 'border-danger')}
                  >
                    <option value="">选择锚点</option>
                    {anchorIds.map((id) => (
                      <option key={id} value={id}>
                        {id}
                      </option>
                    ))}
                  </Select>
                </span>
              )}
              <span
                className="min-w-0 cursor-pointer truncate text-xs text-fg-muted"
                title="双击配置参数"
                onDoubleClick={(event) => {
                  event.stopPropagation()
                  onConfigure(index)
                }}
              >
                {summaryOf(row)}
              </span>
              <button
                type="button"
                aria-label="配置参数"
                title="配置参数"
                onClick={(event) => {
                  event.stopPropagation()
                  onConfigure(index)
                }}
                className="flex h-6 w-6 items-center justify-center rounded-md text-fg-subtle hover:bg-subtle hover:text-fg"
              >
                <Settings2 className="h-3.5 w-3.5" />
              </button>
              <label className="flex items-center gap-1 text-xs text-fg-subtle" onClick={(event) => event.stopPropagation()}>
                <NumberInput
                  value={row.waitSeconds}
                  step={0.5}
                  min={0}
                  max={3600}
                  onChange={(event) => onUpdate(index, { waitSeconds: Number(event.target.value) })}
                  className="h-6 w-14 text-xs"
                />
                s
              </label>
              <label onClick={(event) => event.stopPropagation()} title="执行前弹窗等待人工确认">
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
          )
        })}
      </div>
    </div>
  )
}
