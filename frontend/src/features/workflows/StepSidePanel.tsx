import { X } from 'lucide-react'
import type { StepAction, StepRow } from '../../lib/workflowSteps'
import type { AnchorView } from '../../types/api'
import type { AnchorOption } from './StepList'
import { NODE_META } from './canvas/nodeMeta'
import { NodeForm } from './NodeForm'

/** 右侧固定栏：填写所选步骤的参数，列表与画布模式共用；视图截图从视图下拉框旁的图片按钮打开弹窗查看。 */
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
          <span className="flex-1 text-sm text-fg-subtle">步骤参数</span>
        )}
        {row ? (
          <button type="button" aria-label="关闭配置栏" onClick={onClose} className="flex h-6 w-6 items-center justify-center rounded-md text-fg-subtle hover:bg-subtle hover:text-fg">
            <X className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </div>
      {row ? (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <NodeForm row={row} anchorsByView={anchorsByView} deviceViews={deviceViews} workflowId={workflowId} onChange={onChange} />
        </div>
      ) : (
        <div className="flex flex-1 items-center justify-center px-6 text-center text-xs leading-relaxed text-fg-subtle">选中一个步骤，在这里配置参数；视图截图从视图旁的图片按钮查看</div>
      )}
    </aside>
  )
}
