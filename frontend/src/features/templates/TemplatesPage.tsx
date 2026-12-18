import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router'
import { CloudDownload, Play, UploadCloud } from 'lucide-react'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Menu } from '../../components/ui/Menu'
import { Field, Input, Select } from '../../components/ui/fields'
import { PageHeader } from '../../components/layout/PageHeader'
import { EmptyRow, Table, TBody, TD, TH, THead, TR } from '../../components/ui/Table'
import { RuntimeInputDialog } from '../monitoring/RuntimeInputDialog'
import { api } from '../../lib/api'
import { cn } from '../../lib/cn'
import { formatPublishedAt, sourceLabel, sourceTone, statusText } from '../../lib/templates'
import type { InputField, InstrumentSummary } from '../../types/api'
import { useUiStore } from '../../stores/ui'
import { DeleteTemplateDialog } from './DeleteTemplateDialog'
import { PublishDialog } from './PublishDialog'
import type { TemplateRecordLike } from './types'

const STATUS_FILTERS = ['Draft', 'Published', 'Superseded']
const SOURCE_FILTERS = ['smartaccess', 'local', 'cloud']

/** 模板/平台页：工具条（发布/同步云端）、筛选、表格与行操作。 */
export function TemplatesPage() {
  const navigate = useNavigate()
  const notify = useUiStore((state) => state.notify)
  const [records, setRecords] = useState<TemplateRecordLike[] | null>(null)
  const [devices, setDevices] = useState<InstrumentSummary[]>([])
  const [workflows, setWorkflows] = useState<{ workflow_id: string; anchor_profile: string }[]>([])
  const [device, setDevice] = useState('')
  const [workflowId, setWorkflowId] = useState('')
  const [publishOpen, setPublishOpen] = useState(false)
  const [deleting, setDeleting] = useState<TemplateRecordLike | null>(null)
  const [pendingRun, setPendingRun] = useState<{ record: TemplateRecordLike; fields: InputField[] } | null>(null)
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const [source, setSource] = useState('')
  const [busy, setBusy] = useState(false)

  const load = () => {
    const params = new URLSearchParams()
    if (query.trim()) params.set('query', query.trim())
    if (status) params.set('status', status)
    if (source) params.set('source', source)
    const suffix = params.toString() ? `?${params.toString()}` : ''
    api
      .get<TemplateRecordLike[]>(`/api/templates${suffix}`)
      .then(setRecords)
      .catch((error) => notify(error instanceof Error ? error.message : String(error), 'danger'))
  }
  useEffect(load, [notify, status, source])

  useEffect(() => {
    api.get<InstrumentSummary[]>('/api/instruments').then(setDevices).catch(() => setDevices([]))
    api
      .get<{ workflow_id: string; anchor_profile: string }[]>('/api/workflows')
      .then(setWorkflows)
      .catch(() => setWorkflows([]))
  }, [])

  const deviceWorkflows = useMemo(() => workflows.filter((item) => !device || item.anchor_profile === device), [workflows, device])

  const syncCloud = async () => {
    setBusy(true)
    try {
      const stats = await api.post<{ local_count: number; cloud_count: number; failed_count: number; cloud_available: boolean }>('/api/templates/sync-cloud')
      notify(
        `同步完成：本地 ${stats.local_count} 个，云端 ${stats.cloud_count} 个${stats.failed_count ? `，失败 ${stats.failed_count} 个` : ''}`,
        stats.failed_count ? 'warning' : 'success',
      )
      load()
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    } finally {
      setBusy(false)
    }
  }

  const runTemplate = async (record: TemplateRecordLike) => {
    try {
      const fields = await api.get<InputField[]>(`/api/templates/${encodeURIComponent(record.template_id)}/${encodeURIComponent(record.template_version)}/input-fields`)
      if (fields.length) {
        setPendingRun({ record, fields })
        return
      }
      await launch(record, {})
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const launch = async (record: TemplateRecordLike, inputs: Record<string, string>) => {
    try {
      const session = await api.post<{ session_id: string }>(`/api/templates/${encodeURIComponent(record.template_id)}/${encodeURIComponent(record.template_version)}/run`, {
        runtime_inputs: inputs,
      })
      navigate(`/monitoring/${session.session_id}`)
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader title="模板/平台" subtitle="发布工作流为模板、同步云端模板并直接运行" />
      <div className="flex shrink-0 flex-wrap items-end gap-3 border-b border-border px-6 py-3">
        <Field label="设备" className="w-60">
          <Select
            value={device}
            onChange={(event) => {
              setDevice(event.target.value)
              setWorkflowId('')
            }}
          >
            <option value="">全部设备</option>
            {devices.map((item) => (
              <option key={item.device_id} value={item.device_id}>
                {item.device_id}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="工作流" className="w-60">
          <Select value={workflowId} onChange={(event) => setWorkflowId(event.target.value)}>
            <option value="">选择要发布的工作流</option>
            {deviceWorkflows.map((item) => (
              <option key={item.workflow_id} value={item.workflow_id}>
                {item.workflow_id}
              </option>
            ))}
          </Select>
        </Field>
        <Button variant="primary" disabled={!workflowId} title="登录后才能发布工作流" onClick={() => setPublishOpen(true)}>
          <UploadCloud className="h-4 w-4" />
          发布
        </Button>
        <Button variant="default" disabled={busy} onClick={() => void syncCloud()}>
          <CloudDownload className={busy ? 'h-4 w-4 animate-spin' : 'h-4 w-4'} />
          同步云端
        </Button>
        <div className="ml-auto flex items-center gap-2">
          <Input value={query} placeholder="搜索模板…" className="h-8 w-48" onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => event.key === 'Enter' && load()} />
          <Select value={status} className="h-8 w-32" onChange={(event) => setStatus(event.target.value)}>
            <option value="">全部状态</option>
            {STATUS_FILTERS.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </Select>
          <Select value={source} className="h-8 w-32" onChange={(event) => setSource(event.target.value)}>
            <option value="">全部来源</option>
            {SOURCE_FILTERS.map((item) => (
              <option key={item} value={item}>
                {sourceLabel({ source: item })}
              </option>
            ))}
          </Select>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        {records === null ? (
          <div className="text-sm text-fg-subtle">加载中…</div>
        ) : (
          <div className="overflow-hidden rounded-lg border border-border bg-surface">
            <Table>
              <THead>
                <TR>
                  <TH>模板</TH>
                  <TH>工作流</TH>
                  <TH>状态</TH>
                  <TH>设备</TH>
                  <TH>来源</TH>
                  <TH>发布时间</TH>
                  <TH>错误</TH>
                  <TH className="w-28 text-right">操作</TH>
                </TR>
              </THead>
              <TBody>
                {records.length === 0 ? <EmptyRow colSpan={8}>还没有模板</EmptyRow> : null}
                {records.map((record) => (
                  <TR key={`${record.template_id}@${record.template_version}`}>
                    <TD>
                      <div className="font-mono text-xs font-medium">{record.template_id}</div>
                      <div className="font-mono text-xs text-fg-subtle">{record.template_version}</div>
                    </TD>
                    <TD className="font-mono text-xs text-fg-muted">{record.workflow_id}</TD>
                    <TD>
                      <Badge tone={record.runnable ? 'success' : record.error ? 'danger' : 'neutral'}>{statusText(record)}</Badge>
                    </TD>
                    <TD className="text-xs text-fg-muted">{record.anchor_profile || '-'}</TD>
                    <TD>
                      <Badge tone={sourceTone(record)}>{sourceLabel(record)}</Badge>
                    </TD>
                    <TD className="text-xs text-fg-muted tabular-nums">{formatPublishedAt(record.published_at)}</TD>
                    <TD className={cn('max-w-48 truncate text-xs', record.error ? 'text-danger' : 'text-fg-subtle')} title={record.error ?? ''}>
                      {record.error || '-'}
                    </TD>
                    <TD>
                      <div className="flex items-center justify-end gap-1">
                        <Button variant="ghost" size="sm" disabled={!record.runnable} onClick={() => void runTemplate(record)}>
                          <Play className="h-3.5 w-3.5" />
                          运行
                        </Button>
                        <Menu
                          items={[
                            {
                              label: '发布新版本',
                              hidden: record.source === 'cloud' && record.platform_source !== 'smartaccess',
                              onSelect: () => {
                                setDevice(record.anchor_profile)
                                setWorkflowId(record.workflow_id)
                                setPublishOpen(true)
                              },
                            },
                            { label: '删除', danger: true, onSelect: () => setDeleting(record) },
                          ]}
                        />
                      </div>
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </div>
        )}
      </div>
      <PublishDialog
        open={publishOpen}
        device={device}
        workflowId={workflowId}
        onClose={() => setPublishOpen(false)}
        onPublished={() => {
          setPublishOpen(false)
          load()
        }}
      />
      <DeleteTemplateDialog
        record={deleting}
        onClose={() => setDeleting(null)}
        onDeleted={() => {
          setDeleting(null)
          load()
        }}
      />
      <RuntimeInputDialog
        fields={pendingRun?.fields ?? []}
        open={pendingRun !== null}
        onCancel={() => setPendingRun(null)}
        onStart={(values) => {
          const target = pendingRun
          setPendingRun(null)
          if (target) void launch(target.record, values)
        }}
      />
    </div>
  )
}
