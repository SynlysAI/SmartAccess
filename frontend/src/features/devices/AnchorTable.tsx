import { useState } from 'react'
import { ChevronDown, Plus, ScanText, Sparkles, X } from 'lucide-react'
import { Select } from '../../components/ui/fields'
import { PRECHECK_OPTIONS, roiText, validationRoiId, type AnchorDraft, type Roi } from '../../lib/devices'
import { cn } from '../../lib/cn'

/** 列模板：序号 / 锚点 ID / 目标区域 / 校验 / 校验区域 / 弹性留白 / 删除（固定在最右）。 */
const COLUMNS = 'grid grid-cols-[32px_220px_minmax(140px,200px)_108px_minmax(160px,220px)_minmax(0,1fr)_32px] items-center gap-3 px-4'

const TOOL_BUTTON = 'flex h-7 items-center gap-1 rounded-md px-2 text-xs text-fg-muted hover:bg-subtle hover:text-fg'

/** 画布下方的锚点表格：带表头的网格行，行内编辑校验方式与校验区域，双击 ID 重命名。 */
export function AnchorTable({
  anchors,
  rois,
  selectedId,
  onSelect,
  onRename,
  onPrecheckChange,
  onValidationRegionChange,
  onDelete,
  onAdd,
  onAiAssist,
  onOcrPreview,
  aiReasoning,
}: {
  anchors: AnchorDraft[]
  rois: Roi[]
  selectedId: string | null
  onSelect: (id: string | null) => void
  onRename: (oldId: string, newId: string) => void
  onPrecheckChange: (id: string, mode: AnchorDraft['precheckMode']) => void
  onValidationRegionChange: (id: string, region: AnchorDraft['validationRegion']) => void
  onDelete: (id: string) => void
  onAdd: () => void
  onAiAssist: () => void
  onOcrPreview: () => void
  aiReasoning: string | null
}) {
  const [editing, setEditing] = useState<string | null>(null)
  const [reasoningOpen, setReasoningOpen] = useState(false)

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-border pl-4 pr-2">
        <div className="text-xs font-medium text-fg-subtle">锚点 · {anchors.length}</div>
        <div className="flex items-center gap-1">
          <button type="button" onClick={onAdd} className={TOOL_BUTTON}>
            <Plus className="h-3.5 w-3.5" />
            添加锚点
          </button>
          <button type="button" onClick={onAiAssist} className={TOOL_BUTTON}>
            <Sparkles className="h-3.5 w-3.5" />
            AI 辅助接入
          </button>
          <button type="button" onClick={onOcrPreview} className={TOOL_BUTTON}>
            <ScanText className="h-3.5 w-3.5" />
            校验预览
          </button>
        </div>
      </div>
      <div className={`${COLUMNS} shrink-0 border-b border-border bg-subtle/60 py-1.5 text-[11px] text-fg-subtle`}>
        <span className="text-right">#</span>
        <span>锚点 ID</span>
        <span>目标区域</span>
        <span title="执行前校验方式">校验</span>
        <span title="校验区域">校验区域</span>
        <span />
        <span />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {anchors.length === 0 ? (
          <div className="px-4 py-6 text-center text-xs text-fg-subtle">还没有锚点。点击右上角「添加锚点」，或用 AI 辅助接入根据截图自动生成。</div>
        ) : null}
        {anchors.map((anchor, index) => {
          const target = rois.find((roi) => roi.id === anchor.id)
          const validation = rois.find((roi) => roi.id === validationRoiId(anchor.id))
          const custom = anchor.validationRegion === 'custom'
          const active = selectedId === anchor.id
          return (
            <div
              key={anchor.id}
              role="button"
              tabIndex={0}
              onClick={() => onSelect(anchor.id)}
              className={cn(`${COLUMNS} border-b border-border py-1.5 transition-colors hover:bg-subtle/60`, active && 'bg-subtle')}
            >
              <span className="text-right text-xs text-fg-subtle tabular-nums">{index + 1}</span>
              {editing === anchor.id ? (
                <input
                  autoFocus
                  defaultValue={anchor.id}
                  onBlur={(event) => {
                    setEditing(null)
                    const next = event.target.value.trim()
                    if (next && next !== anchor.id) onRename(anchor.id, next)
                  }}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') event.currentTarget.blur()
                    if (event.key === 'Escape') setEditing(null)
                  }}
                  className="h-6 w-full rounded-sm border border-border-strong bg-surface px-1 font-mono text-xs"
                />
              ) : (
                <span className="flex min-w-0 items-center gap-1.5" title={`${anchor.id}（双击重命名）`} onDoubleClick={() => setEditing(anchor.id)}>
                  <span className={cn('h-2 w-2 shrink-0 rounded-sm', anchor.precheckMode !== 'none' ? 'bg-warning' : 'bg-accent')} />
                  <span className="truncate font-mono text-xs font-medium">{anchor.id}</span>
                </span>
              )}
              <span className="truncate font-mono text-xs text-fg-muted">{roiText(target)}</span>
              <Select
                value={anchor.precheckMode}
                onChange={(event) => onPrecheckChange(anchor.id, event.target.value as AnchorDraft['precheckMode'])}
                className="h-6 px-1.5 text-[11px]"
              >
                {PRECHECK_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </Select>
              <div className="flex min-w-0 items-center gap-1.5" title={custom ? roiText(validation) : '校验区域与目标区域一致'}>
                <Select
                  value={anchor.validationRegion}
                  disabled={anchor.precheckMode === 'none'}
                  onChange={(event) => onValidationRegionChange(anchor.id, event.target.value as AnchorDraft['validationRegion'])}
                  className="h-6 w-[96px] shrink-0 px-1.5 text-[11px] disabled:opacity-40"
                >
                  <option value="target">与目标一致</option>
                  <option value="custom">自定义区域</option>
                </Select>
                {custom ? <span className="truncate font-mono text-[11px] text-fg-subtle">{roiText(validation)}</span> : null}
              </div>
              <button
                type="button"
                aria-label={`删除锚点 ${anchor.id}`}
                title="删除锚点"
                onClick={(event) => {
                  event.stopPropagation()
                  onDelete(anchor.id)
                }}
                className="flex h-6 w-6 items-center justify-center rounded-md text-fg-subtle hover:bg-danger-soft hover:text-danger"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )
        })}
      </div>
      {aiReasoning ? (
        <div className="shrink-0 border-t border-border bg-accent-soft/40">
          <button type="button" onClick={() => setReasoningOpen((open) => !open)} className="flex w-full items-center gap-1.5 px-4 py-1.5 text-left text-xs text-accent">
            <Sparkles className="h-3.5 w-3.5 shrink-0" />
            <span className="shrink-0">AI 说明</span>
            <span className="truncate font-normal text-fg-muted">{aiReasoning.split('\n')[0]}</span>
            <ChevronDown className={cn('ml-auto h-3.5 w-3.5 shrink-0 transition-transform', reasoningOpen && 'rotate-180')} />
          </button>
          {reasoningOpen ? <div className="max-h-32 overflow-y-auto px-4 pb-2 text-xs leading-relaxed whitespace-pre-wrap text-fg-muted">{aiReasoning.slice(0, 800)}</div> : null}
        </div>
      ) : null}
    </div>
  )
}
