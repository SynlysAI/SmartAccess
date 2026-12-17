import { useState } from 'react'
import { Plus, Sparkles, ScanText } from 'lucide-react'
import { IconButton } from '../../components/ui/IconButton'
import { Menu } from '../../components/ui/Menu'
import { Select } from '../../components/ui/fields'
import { PRECHECK_OPTIONS, roiText, validationRoiId, type AnchorDraft, type Roi } from '../../lib/devices'
import { cn } from '../../lib/cn'

/** 右栏锚点列表：可编辑 ID、校验方式、校验区域、坐标、删除。 */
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
              className={cn('border-b border-border px-4 py-3 text-left transition-colors hover:bg-subtle/60', active && 'bg-subtle')}
            >
              <div className="flex items-center gap-2">
                <span className="h-2 w-2 shrink-0 rounded-sm bg-accent" />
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
                  <span
                    className="min-w-0 flex-1 cursor-text truncate font-mono text-xs font-medium"
                    title="点击重命名"
                    onDoubleClick={() => setEditing(anchor.id)}
                  >
                    {anchor.id}
                  </span>
                )}
                <Menu
                  items={[
                    { label: '重命名', onSelect: () => setEditing(anchor.id) },
                    { label: '删除锚点', danger: true, onSelect: () => onDelete(anchor.id) },
                  ]}
                />
              </div>
              <div className="mt-2 grid grid-cols-2 gap-2">
                <label className="text-[11px] text-fg-subtle">
                  执行前校验
                  <Select
                    value={anchor.precheckMode}
                    onChange={(event) => onPrecheckChange(anchor.id, event.target.value as AnchorDraft['precheckMode'])}
                    className="mt-0.5 h-7 text-xs"
                  >
                    {PRECHECK_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </Select>
                </label>
                <label className="text-[11px] text-fg-subtle">
                  校验区域
                  <Select
                    value={anchor.validationRegion}
                    disabled={anchor.precheckMode === 'none'}
                    onChange={(event) => onValidationRegionChange(anchor.id, event.target.value as AnchorDraft['validationRegion'])}
                    className="mt-0.5 h-7 text-xs disabled:opacity-50"
                  >
                    <option value="target">与目标一致</option>
                    <option value="custom">自定义区域</option>
                  </Select>
                </label>
              </div>
              <div className="mt-2 space-y-0.5 font-mono text-[11px] text-fg-muted">
                <div>目标 {roiText(target)}</div>
                {anchor.precheckMode !== 'none' ? <div>校验 {roiText(anchor.validationRegion === 'target' ? target : validation)}</div> : null}
              </div>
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
