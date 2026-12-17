import { X } from 'lucide-react'
import type { StepAction, StepRow } from '../../../lib/workflowSteps'
import type { AnchorView } from '../../../types/api'
import { AnchorPreview } from '../AnchorPreview'
import type { AnchorOption } from '../StepList'
import { NODE_META } from './nodeMeta'
import { NodeForm } from './NodeForm'

/** 画布右侧固定栏：上半填所选节点的参数，下半显示该节点的视图截图与锚点位置。 */
export function StepSidePanel({
  row,
  anchorsByView,
  deviceViews,
  workflowId,
  onChange,
  onClose,
}: {
  row: StepRow | null
  anchorsByView: AnchorOption[]
  deviceViews: AnchorView[]
  workflowId: string
  onChange: (patch: Partial<StepRow>) => void
  onClose: () => void
}) {
  const meta = row ? NODE_META[row.action as StepAction] : null
  const Icon = meta?.icon
  return (
    <aside className="flex w-[340px] shrink-0 flex-col border-l border-border bg-surface">
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border px-3">
        {meta && Icon ? (
          <>
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md border" style={{ color: meta.color, borderColor: `color-mix(in srgb, ${meta.color} 30%, white)` }}>
              <Icon className="h-3.5 w-3.5" />
            </span>
            <span className="min-w-0 flex-1 truncate text-sm font-medium">{meta.label}</span>
          </>
        ) : (
          <span className="flex-1 text-sm text-fg-subtle">节点配置</span>
        )}
        {row ? (
          <button type="button" aria-label="关闭配置栏" onClick={onClose} className="flex h-6 w-6 items-center justify-center rounded-md text-fg-subtle hover:bg-subtle hover:text-fg">
            <X className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </div>
      {row ? (
        <>
          <div className="shrink-0 overflow-y-auto" style={{ maxHeight: '55%' }}>
            <NodeForm row={row} anchorsByView={anchorsByView} deviceViews={deviceViews} workflowId={workflowId} onChange={onChange} />
          </div>
          <div className="flex min-h-0 flex-1 flex-col border-t border-border">
            <AnchorPreview view={deviceViews.find((view) => view.view_id === row.viewId) ?? null} anchorId={row.anchorId} stepLabel={meta?.label ?? null} />
          </div>
        </>
      ) : (
        <div className="flex flex-1 items-center justify-center px-6 text-center text-xs leading-relaxed text-fg-subtle">点击画布上的节点，在这里配置参数并查看锚点位置</div>
      )}
    </aside>
  )
}
