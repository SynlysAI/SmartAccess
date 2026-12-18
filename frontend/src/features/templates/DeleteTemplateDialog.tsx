import { useEffect, useState } from 'react'
import { Dialog } from '../../components/ui/Dialog'
import { api } from '../../lib/api'
import { deleteScopeOptions, sourceLabel } from '../../lib/templates'
import type { TemplateRecordLike } from './types'
import { useUiStore } from '../../stores/ui'

/** 删除模板：按来源给出「仅本地 / 同时删除云端」选项。 */
export function DeleteTemplateDialog({
  record,
  onClose,
  onDeleted,
}: {
  record: TemplateRecordLike | null
  onClose: () => void
  onDeleted: () => void
}) {
  const notify = useUiStore((state) => state.notify)
  const options = record ? deleteScopeOptions(record) : []
  const [scope, setScope] = useState<'local' | 'cloud_first'>('local')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (record) setScope(options[0]?.value ?? 'local')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [record])

  const remove = async () => {
    if (!record) return
    setBusy(true)
    try {
      await api.delete(`/api/templates/${encodeURIComponent(record.template_id)}/${encodeURIComponent(record.template_version)}?scope=${scope}`)
      notify(`已${options.find((option) => option.value === scope)?.label ?? '删除'} ${record.template_id}@${record.template_version}`, 'success')
      onDeleted()
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={record !== null}
      onOpenChange={(next) => !next && !busy && onClose()}
      title="删除模板"
      description={record ? `${record.template_id}@${record.template_version} · ${sourceLabel(record)}` : undefined}
      width="max-w-md"
      footer={
        <>
          <button type="button" disabled={busy} onClick={onClose} className="h-8 rounded-md px-3 text-sm text-fg-muted hover:bg-subtle">
            取消
          </button>
          <button type="button" disabled={busy} onClick={() => void remove()} className="h-8 rounded-md bg-danger px-3 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-50">
            {busy ? '删除中…' : '删除'}
          </button>
        </>
      }
    >
      <div className="space-y-2">
        {options.map((option) => (
          <label key={option.value} className="flex cursor-pointer items-center gap-2 rounded-md border border-border px-3 py-2 text-sm hover:bg-subtle">
            <input type="radio" name="delete-scope" checked={scope === option.value} onChange={() => setScope(option.value)} className="accent-[var(--color-accent)]" />
            {option.label}
          </label>
        ))}
      </div>
    </Dialog>
  )
}
