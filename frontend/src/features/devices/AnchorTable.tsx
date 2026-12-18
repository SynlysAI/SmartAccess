import { useState } from 'react'
import { ChevronDown, PanelBottom, PanelRight, Plus, ScanText, Sparkles, X } from 'lucide-react'
import { Select } from '../../components/ui/fields'
import { PRECHECK_OPTIONS, roiText, validationRoiId, type AnchorDraft, type Roi } from '../../lib/devices'
import { cn } from '../../lib/cn'

/** 底部宽表：序号 / 锚点 ID / 目标区域 / 校验 / 校验区域 / 弹性留白 / 删除（固定在最右）。 */
const WIDE = 'grid grid-cols-[32px_220px_minmax(140px,200px)_108px_minmax(160px,220px)_minmax(0,1fr)_32px] items-center gap-3 px-4'

const TOOL_BUTTON = 'flex h-7 shrink-0 items-center gap-1 rounded-md px-1.5 text-xs text-fg-muted hover:bg-subtle hover:text-fg'

export type AnchorDock = 'bottom' | 'right'

/** 锚点表格：带表头的网格行，行内编辑校验方式与校验区域，双击 ID 重命名。dock 决定列布局。 */
export function AnchorTable({
  anchors,
  rois,
  selectedId,
  dock,
  onDockChange,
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
  dock: AnchorDock
  onDockChange: (dock: AnchorDock) => void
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
  const wide = dock === 'bottom'

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-border pl-3 pr-1.5">
        <div className="shrink-0 text-xs font-medium text-fg-subtle">锚点 · {anchors.length}</div>
        <div className="flex items-center">
          <button type="button" aria-label="添加锚点" title="添加锚点" onClick={onAdd} className={TOOL_BUTTON}>
            <Plus className="h-3.5 w-3.5" />
            {wide ? '添加锚点' : null}
          </button>
          <button type="button" aria-label="AI 辅助接入" title="AI 辅助接入" onClick={onAiAssist} className={TOOL_BUTTON}>
            <Sparkles className="h-3.5 w-3.5" />
            {wide ? 'AI 辅助接入' : null}
          </button>
          <button type="button" aria-label="校验预览" title="校验预览" onClick={onOcrPreview} className={TOOL_BUTTON}>
            <ScanText className="h-3.5 w-3.5" />
            {wide ? '校验预览' : null}
          </button>
          <button
            type="button"
            aria-label={wide ? '锚点表移到右侧' : '锚点表移到底部'}
            title={wide ? '移到右侧' : '移到底部'}
            onClick={() => onDockChange(wide ? 'right' : 'bottom')}
            className={cn(TOOL_BUTTON, 'ml-1 border-l border-border pl-2')}
          >
            {wide ? <PanelRight className="h-3.5 w-3.5" /> : <PanelBottom className="h-3.5 w-3.5" />}
            {wide ? '移到右侧' : null}
          </button>
        </div>
      </div>
      {wide ? (
        <div className={`${WIDE} shrink-0 border-b border-border bg-subtle/60 py-1.5 text-[11px] text-fg-subtle`}>
          <span className="text-center">#</span>
          <span>锚点 ID</span>
          <span>目标区域</span>
          <span title="执行前校验方式">校验</span>
          <span title="校验区域">校验区域</span>
          <span />
          <span />
        </div>
      ) : null}
      <div className={cn('min-h-0 flex-1 overflow-y-auto', !wide && 'flex flex-col gap-1.5 p-2')}>
        {anchors.length === 0 ? (
          <div className="px-4 py-6 text-center text-xs text-fg-subtle">还没有锚点。点击「添加锚点」，或用 AI 辅助接入根据截图自动生成。</div>
        ) : null}
        {anchors.map((anchor, index) => (
          <AnchorRow
            key={anchor.id}
            anchor={anchor}
            index={index}
            wide={wide}
            editing={editing === anchor.id}
            active={selectedId === anchor.id}
            target={rois.find((roi) => roi.id === anchor.id)}
            validation={rois.find((roi) => roi.id === validationRoiId(anchor.id))}
            onSelect={() => onSelect(anchor.id)}
            onEdit={() => setEditing(anchor.id)}
            onCommit={(next) => {
              setEditing(null)
              if (next && next !== anchor.id) onRename(anchor.id, next)
            }}
            onCancelEdit={() => setEditing(null)}
            onPrecheckChange={(mode) => onPrecheckChange(anchor.id, mode)}
            onValidationRegionChange={(region) => onValidationRegionChange(anchor.id, region)}
            onDelete={() => onDelete(anchor.id)}
          />
        ))}
      </div>
      {aiReasoning ? (
        <div className="shrink-0 border-t border-border bg-accent-soft/40">
          <button type="button" onClick={() => setReasoningOpen((open) => !open)} className="flex w-full items-center gap-1.5 px-3 py-1.5 text-left text-xs text-accent">
            <Sparkles className="h-3.5 w-3.5 shrink-0" />
            <span className="shrink-0">AI 说明</span>
            <span className="truncate font-normal text-fg-muted">{aiReasoning.split('\n')[0]}</span>
            <ChevronDown className={cn('ml-auto h-3.5 w-3.5 shrink-0 transition-transform', reasoningOpen && 'rotate-180')} />
          </button>
          {reasoningOpen ? <div className="max-h-32 overflow-y-auto px-3 pb-2 text-xs leading-relaxed whitespace-pre-wrap text-fg-muted">{aiReasoning.slice(0, 800)}</div> : null}
        </div>
      ) : null}
    </div>
  )
}

/** 一行锚点：底部为表格行，右侧为定宽卡片（ID 一行，坐标与两个下拉各占一行）。 */
function AnchorRow({
  anchor,
  index,
  wide,
  editing,
  active,
  target,
  validation,
  onSelect,
  onEdit,
  onCommit,
  onCancelEdit,
  onPrecheckChange,
  onValidationRegionChange,
  onDelete,
}: {
  anchor: AnchorDraft
  index: number
  wide: boolean
  editing: boolean
  active: boolean
  target: Roi | undefined
  validation: Roi | undefined
  onSelect: () => void
  onEdit: () => void
  onCommit: (next: string) => void
  onCancelEdit: () => void
  onPrecheckChange: (mode: AnchorDraft['precheckMode']) => void
  onValidationRegionChange: (region: AnchorDraft['validationRegion']) => void
  onDelete: () => void
}) {
  const custom = anchor.validationRegion === 'custom'
  const idCell = editing ? (
    <input
      autoFocus
      defaultValue={anchor.id}
      onBlur={(event) => onCommit(event.target.value.trim())}
      onKeyDown={(event) => {
        if (event.key === 'Enter') event.currentTarget.blur()
        if (event.key === 'Escape') onCancelEdit()
      }}
      className="h-6 w-full rounded-sm border border-border-strong bg-surface px-1 font-mono text-xs"
    />
  ) : (
    <span className="flex min-w-0 items-center gap-1.5" title={`${anchor.id}（双击重命名）`} onDoubleClick={onEdit}>
      <span className={cn('h-2 w-2 shrink-0 rounded-sm', anchor.precheckMode !== 'none' ? 'bg-warning' : 'bg-accent')} />
      <span className="truncate font-mono text-xs font-medium">{anchor.id}</span>
    </span>
  )
  const precheck = (
    <Select value={anchor.precheckMode} onChange={(event) => onPrecheckChange(event.target.value as AnchorDraft['precheckMode'])} className="h-6 px-1.5 text-[11px]">
      {PRECHECK_OPTIONS.map((option) => (
        <option key={option.value} value={option.value}>
          {option.label}
        </option>
      ))}
    </Select>
  )
  const region = (
    <Select
      value={anchor.validationRegion}
      disabled={anchor.precheckMode === 'none'}
      onChange={(event) => onValidationRegionChange(event.target.value as AnchorDraft['validationRegion'])}
      title={custom ? roiText(validation) : '校验区域与目标区域一致'}
      className="h-6 px-1.5 text-[11px] disabled:opacity-40"
    >
      <option value="target">与目标一致</option>
      <option value="custom">自定义区域</option>
    </Select>
  )
  const remove = (
    <button
      type="button"
      aria-label={`删除锚点 ${anchor.id}`}
      title="删除锚点"
      onClick={(event) => {
        event.stopPropagation()
        onDelete()
      }}
      className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-fg-subtle hover:bg-danger-soft hover:text-danger"
    >
      <X className="h-3.5 w-3.5" />
    </button>
  )

  if (wide) {
    return (
      <div role="button" tabIndex={0} onClick={onSelect} className={cn(`${WIDE} border-b border-border py-1.5 transition-colors hover:bg-subtle/60`, active && 'bg-subtle')}>
        <span className="text-center text-xs text-fg-subtle tabular-nums">{index + 1}</span>
        {idCell}
        <span className="truncate font-mono text-xs text-fg-muted">{roiText(target)}</span>
        {precheck}
        <div className="flex min-w-0 items-center gap-1.5">
          <div className="w-[96px] shrink-0">{region}</div>
          {custom ? <span className="truncate font-mono text-[11px] text-fg-subtle">{roiText(validation)}</span> : null}
        </div>
        <span />
        {remove}
      </div>
    )
  }

  return (
    <div role="button" tabIndex={0} onClick={onSelect} className={cn('rounded-md border border-border px-2.5 py-2 transition-colors hover:bg-subtle/60', active && 'border-accent bg-subtle')}>
      <div className="flex items-center gap-1.5">
        <span className="w-4 shrink-0 text-center text-[11px] text-fg-subtle tabular-nums">{index + 1}</span>
        <span className="min-w-0 flex-1">{idCell}</span>
        {remove}
      </div>
      <div className="mt-1 pl-[22px] font-mono text-[11px] text-fg-muted">{roiText(target)}</div>
      <div className="mt-1.5 grid grid-cols-2 gap-1.5 pl-[22px]">
        <label className="block text-[11px] text-fg-subtle">
          校验
          <span className="mt-0.5 block">{precheck}</span>
        </label>
        <label className="block text-[11px] text-fg-subtle">
          校验区域
          <span className="mt-0.5 block">{region}</span>
        </label>
      </div>
    </div>
  )
}
