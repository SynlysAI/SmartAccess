import { useState } from 'react'
import { Clock, ImageIcon, Plus } from 'lucide-react'
import { Checkbox, NumberInput, Select } from '../../components/ui/fields'
import { Menu } from '../../components/ui/Menu'
import { STEP_ACTIONS, summaryOf, type StepAction, type StepRow } from '../../lib/workflowSteps'
import type { AnchorView } from '../../types/api'
import { cn } from '../../lib/cn'
import { ViewPreviewDialog } from './ViewPreviewDialog'

export interface AnchorOption {
  viewId: string
  anchorIds: string[]
}

/** 列模板：序号 / 动作 / 视图 / 锚点 / 参数摘要 / 动作后等待 / 执行前确认 / 行菜单。 */
const COLUMNS = 'grid grid-cols-[28px_112px_128px_minmax(120px,1fr)_minmax(140px,1.4fr)_92px_64px_28px] items-center gap-2'

/** 步骤表格：点击行选中并在右侧栏填参数；动作、视图、锚点可就地改，视图旁的图片按钮打开截图弹窗。 */
export function StepList({
  rows,
  selectedIndex,
  anchorsByView,
  deviceViews,
  onSelect,
  onUpdate,
  onMove,
  onDelete,
  onAddAction,
  onAddWait,
}: {
  rows: StepRow[]
  selectedIndex: number
  anchorsByView: AnchorOption[]
  deviceViews: AnchorView[]
  onSelect: (index: number) => void
  onUpdate: (index: number, patch: Partial<StepRow>) => void
  onMove: (from: number, to: number) => void
  onDelete: (index: number) => void
  onAddAction: () => void
  onAddWait: () => void
}) {
  const [preview, setPreview] = useState<{ viewId: string; anchorId: string | null } | null>(null)
  const views = anchorsByView.length ? anchorsByView : [{ viewId: 'main', anchorIds: [] as string[] }]
  const hasScreenshots = deviceViews.some((view) => view.capture_url)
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
        <span className="text-center">#</span>
        <span>动作</span>
        <span>视图</span>
        <span>锚点</span>
        <span>参数</span>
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
              key={row.id || index}
              role="button"
              tabIndex={0}
              onClick={() => onSelect(index)}
              className={cn(`${COLUMNS} border-b border-border px-4 py-1.5 transition-colors hover:bg-subtle/60`, active && 'bg-subtle')}
            >
              <span className="text-center text-xs text-fg-subtle tabular-nums">{index + 1}</span>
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
                <span className="flex items-center gap-1" onClick={(event) => event.stopPropagation()}>
                  <span className="min-w-0 flex-1">
                    <Select value={row.viewId} onChange={(event) => onUpdate(index, { viewId: event.target.value, anchorId: null })} className="h-7 px-1.5 text-xs">
                      {views.map((view) => (
                        <option key={view.viewId} value={view.viewId}>
                          {view.viewId}
                        </option>
                      ))}
                    </Select>
                  </span>
                  <button
                    type="button"
                    aria-label="预览视图截图"
                    title={hasScreenshots ? '查看该视图的截图与全部锚点' : '该设备还没有视图截图'}
                    disabled={!hasScreenshots}
                    onClick={() => setPreview({ viewId: row.viewId, anchorId: row.anchorId })}
                    className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-border text-fg-muted hover:bg-subtle hover:text-fg disabled:opacity-40"
                  >
                    <ImageIcon className="h-3.5 w-3.5" />
                  </button>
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
              <span className="min-w-0 truncate text-xs text-fg-muted">{summaryOf(row)}</span>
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
              <span onClick={(event) => event.stopPropagation()} title="执行前弹窗等待人工确认">
                <Checkbox checked={row.requiresConfirmation} onChange={(event) => onUpdate(index, { requiresConfirmation: event.target.checked })} />
              </span>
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
      <ViewPreviewDialog
        open={preview !== null}
        viewId={preview?.viewId ?? 'main'}
        anchorId={preview?.anchorId ?? null}
        views={deviceViews}
        onClose={() => setPreview(null)}
      />
    </div>
  )
}
