import { useEffect, useState } from 'react'
import { UploadCloud } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { Dialog } from '../../components/ui/Dialog'
import { Field, Input, Select } from '../../components/ui/fields'
import { api } from '../../lib/api'
import { useUiStore } from '../../stores/ui'

/** 发布模板：已存在同版本时可选择覆盖或发布新版本；云端创建的模板拒绝发布。 */
export function PublishDialog({
  open,
  device,
  workflowId,
  onClose,
  onPublished,
}: {
  open: boolean
  device: string
  workflowId: string
  onClose: () => void
  onPublished: () => void
}) {
  const notify = useUiStore((state) => state.notify)
  const [workflows, setWorkflows] = useState<{ workflow_id: string; anchor_profile: string }[]>([])
  const [selected, setSelected] = useState(workflowId)
  const [templateId, setTemplateId] = useState('')
  const [version, setVersion] = useState('')
  const [exists, setExists] = useState(false)
  const [cloudCreated, setCloudCreated] = useState(false)
  const [mode, setMode] = useState<'overwrite' | 'new_version'>('new_version')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api
      .get<{ workflow_id: string; anchor_profile: string }[]>('/api/workflows')
      .then((list) => {
        setWorkflows(device ? list.filter((item) => item.anchor_profile === device) : list)
      })
      .catch(() => setWorkflows([]))
  }, [device, open])

  useEffect(() => {
    if (!open) return
    setSelected(workflowId)
    setTemplateId(workflowId)
    setMode('new_version')
    setExists(false)
    setCloudCreated(false)
    if (workflowId) {
      api
        .get<{ version: string }>(`/api/templates/next-version?workflow_id=${encodeURIComponent(workflowId)}`)
        .then((result) => setVersion(result.version))
        .catch(() => setVersion('1.0.0'))
    } else {
      setVersion('1.0.0')
    }
  }, [open, workflowId])

  useEffect(() => {
    if (!open || !templateId || !version) return
    api
      .get<TemplateRecord[]>(`/api/templates?query=${encodeURIComponent(templateId)}`)
      .then((list) => {
        const same = list.find((item) => item.template_id === templateId && item.template_version === version)
        setExists(Boolean(same))
        setCloudCreated(Boolean(same && same.source === 'cloud' && same.platform_source !== 'smartaccess'))
      })
      .catch(() => undefined)
  }, [open, templateId, version])

  const publish = async () => {
    if (!selected) {
      notify('请选择要发布的工作流', 'warning')
      return
    }
    setBusy(true)
    try {
      const record = await api.post<TemplateRecord>('/api/templates/publish', {
        workflow_id: selected,
        template_id: templateId || selected,
        version,
        mode: exists ? mode : 'overwrite',
      })
      notify(`已发布模板 ${record.template_id}@${record.template_version}`, 'success')
      onPublished()
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => !next && !busy && onClose()}
      title="发布模板"
      description={cloudCreated ? '该模板版本由云端创建，不能在本站覆盖发布；请在平台上操作。' : undefined}
      width="max-w-lg"
      footer={
        <>
          <Button variant="default" disabled={busy} onClick={onClose}>
            取消
          </Button>
          <Button variant="primary" disabled={busy || cloudCreated || !selected} onClick={() => void publish()}>
            <UploadCloud className="h-4 w-4" />
            {busy ? '发布中…' : exists ? (mode === 'overwrite' ? '覆盖发布' : '发布新版本') : '发布'}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <Field label="工作流">
          <Select value={selected} disabled={Boolean(workflowId)} onChange={(event) => { setSelected(event.target.value); setTemplateId(event.target.value) }}>
            <option value="">选择工作流</option>
            {workflows.map((item) => (
              <option key={item.workflow_id} value={item.workflow_id}>
                {item.workflow_id}
              </option>
            ))}
          </Select>
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="模板 ID">
            <Input value={templateId} onChange={(event) => setTemplateId(event.target.value)} className="font-mono" />
          </Field>
          <Field label="版本" hint={exists ? '该版本已存在' : undefined}>
            <Input value={version} onChange={(event) => setVersion(event.target.value)} className="font-mono" />
          </Field>
        </div>
        {exists ? (
          <Field label="版本已存在">
            <Select value={mode} onChange={(event) => setMode(event.target.value as 'overwrite' | 'new_version')}>
              <option value="new_version">发布新版本（版本号自动 +1）</option>
              <option value="overwrite">覆盖当前版本</option>
            </Select>
          </Field>
        ) : null}
      </div>
    </Dialog>
  )
}

interface TemplateRecord {
  template_id: string
  template_version: string
  source: string
  platform_source: string | null
}
