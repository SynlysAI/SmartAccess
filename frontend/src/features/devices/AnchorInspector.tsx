import { useState } from 'react'
import { Plus, Sparkles, ScanText, X } from 'lucide-react'
import { IconButton } from '../../components/ui/IconButton'
import { Select } from '../../components/ui/fields'
import { PRECHECK_OPTIONS, roiText, validationRoiId, type AnchorDraft, type Roi } from '../../lib/devices'
import { cn } from '../../lib/cn'

/** 右栏锚点列表：表格形式，行内编辑校验方式与校验区域，双击 ID 重命名。 */
export function AnchorInspector({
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
  const rowGrid = 'grid grid-cols-[minmax(0,1fr)_84px_100px_24px] items-center gap-2'
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-border px-4">
        <div className="text-xs font-medium text-fg-subtle">锚点 · {anchors.length}</div>
        <div className="flex items-center gap-1">
          <IconButton label="添加锚点" size="sm" onClick={onAdd}>
            <Plus className="h-4 w-4" />
          </IconButton>
          <IconButton label="AI 辅助接入" size="sm" onClick={onAiAssist}>
            <Sparkles className="h-4 w-4" />
          </IconButton>
          <IconButton label="校验预览" size="sm" onClick={onOcrPreview}>
            <ScanText className="h-4 w-4" />
          </IconButton>
        </div>
      </div>
      <div className={`${rowGrid} shrink-0 border-b border-border bg-subtle/60 px-3 py-1.5 text-[11px] text-fg-subtle`}>
        <span>锚点</span>
        <span title="执行前校验方式">校验</span>
        <span title="校验区域">校验区域</span>
        <span />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {anchors.length === 0 ? (
          <div className="px-4 py-10 text-center text-xs text-fg-subtle">
            还没有锚点。点击右上角「+」添加，或用 AI 辅助接入根据截图自动生成。
          </div>
        ) : null}
        {anchors.map((anchor) => {
          const target = rois.find((roi) => roi.id === anchor.id)
          const validation = rois.find((roi) => roi.id === validationRoiId(anchor.id))
          const active = selectedId === anchor.id
          return (
            <div
              key={anchor.id}
              role="button"
              tabIndex={0}
              onClick={() => onSelect(anchor.id)}
              className={cn(`${rowGrid} cursor-pointer border-b border-border px-3 py-1.5 transition-colors hover:bg-subtle/60`, active && 'bg-subtle')}
            >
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
                <span className="block min-w-0" title="双击重命名" onDoubleClick={() => setEditing(anchor.id)}>
                  <span className="flex items-center gap-1.5">
                    <span className="h-2 w-2 shrink-0 rounded-sm bg-accent" />
                    <span className="truncate font-mono text-xs font-medium">{anchor.id}</span>
                  </span>
                  <span className="block truncate font-mono text-[11px] text-fg-muted" title={roiText(target)}>
                    {roiText(target)}
                  </span>
                </span>
              )}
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
              <Select
                value={anchor.validationRegion}
                disabled={anchor.precheckMode === 'none'}
                onChange={(event) => onValidationRegionChange(anchor.id, event.target.value as AnchorDraft['validationRegion'])}
                className="h-6 px-1.5 text-[11px] disabled:opacity-40"
                title={anchor.validationRegion === 'target' ? '校验区域与目标区域一致' : roiText(validation)}
              >
                <option value="target">与目标一致</option>
                <option value="custom">自定义区域</option>
              </Select>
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
        <div className="max-h-48 shrink-0 overflow-y-auto border-t border-border bg-accent-soft/40 p-3">
          <div className="mb-1 text-xs font-medium text-accent">AI 说明</div>
          <div className="whitespace-pre-wrap text-xs leading-relaxed text-fg-muted">{aiReasoning.slice(0, 800)}</div>
        </div>
      ) : null}
    </div>
  )
}
