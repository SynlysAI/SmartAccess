import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { RefreshCw } from 'lucide-react'
import { Badge, StatusDot } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card, CardHeader } from '../../components/ui/Card'
import { PageHeader } from '../../components/layout/PageHeader'
import { TBody, TD, TH, THead, TR, Table, EmptyRow } from '../../components/ui/Table'
import { api } from '../../lib/api'
import { INCIDENT_LABEL, SESSION_STATUS_LABEL, SESSION_STATUS_TONE, TEMPLATE_STATUS_LABEL } from '../../lib/format'
import { useRunsStore } from '../../stores/runs'
import { useUiStore } from '../../stores/ui'

interface Dashboard {
  devices: { device_id: string; status: string }[]
  recent_runs: { session_id: string; workflow_id: string; status: string }[]
  incidents: { incident_id: string; session_id: string; type: string; detail: string }[]
  workflow_count: number
  template_count: number
  local_template_count: number
  cloud_template_count: number
  template_sync_failed: number
  cloud_templates_available: boolean
  outbox_pending: number
  outbox_failed: number
}

/** KPI 卡：数值加说明，强调色只在异常项（失败、待处理）上使用。 */
function Kpi({ label, value, hint, tone }: { label: string; value: number | string; hint?: string; tone?: 'warning' | 'danger' }) {
  return (
    <div className="rounded-lg border border-border bg-bg px-4 py-3">
      <div className="text-xs text-fg-muted">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tabular-nums ${tone === 'danger' ? 'text-danger' : tone === 'warning' ? 'text-warning' : ''}`}>{value}</div>
      {hint ? <div className="mt-0.5 text-[11px] text-fg-subtle">{hint}</div> : null}
    </div>
  )
}

/** 运行概览：KPI 卡 + 最近运行 + 未关闭异常；运行事件到达时自动刷新。 */
export function OverviewPage() {
  const navigate = useNavigate()
  const notify = useUiStore((state) => state.notify)
  const [data, setData] = useState<Dashboard | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setBusy(true)
    try {
      setData(await api.get<Dashboard>('/api/dashboard'))
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    } finally {
      setBusy(false)
    }
  }, [notify])

  useEffect(() => {
    void load()
  }, [load])

  // 运行结束、模板发布、同步失败都会改变概览数字，这些事件到达后刷新一次
  const overviewVersion = useRunsStore((state) => state.overviewVersion)
  useEffect(() => {
    if (overviewVersion === 0) return
    void load()
  }, [overviewVersion, load])

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader
        title="运行概览"
        subtitle="设备、工作流、模板与运行情况一览"
        actions={
          <Button variant="ghost" disabled={busy} onClick={() => void load()}>
            <RefreshCw className={`h-4 w-4 ${busy ? 'animate-spin' : ''}`} />
            刷新
          </Button>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        {!data ? (
          <div className="text-sm text-fg-subtle">加载中…</div>
        ) : (
          <div className="space-y-6">
            <div className="grid grid-cols-4 gap-3">
              <Kpi label="设备" value={data.devices.length} hint={data.cloud_templates_available ? '云端模板可用' : '云端模板不可用'} />
              <Kpi label="工作流" value={data.workflow_count} />
              <Kpi label="模板总数" value={data.template_count} hint={`本地 ${data.local_template_count} · 云端 ${data.cloud_template_count}`} />
              <Kpi label="模板同步失败" value={data.template_sync_failed} tone={data.template_sync_failed ? 'danger' : undefined} />
              <Kpi label="补传待处理" value={data.outbox_pending} tone={data.outbox_pending ? 'warning' : undefined} />
              <Kpi label="补传失败" value={data.outbox_failed} tone={data.outbox_failed ? 'danger' : undefined} />
              <Kpi label="未关闭异常" value={data.incidents.length} tone={data.incidents.length ? 'danger' : undefined} />
              <Kpi label="最近运行" value={data.recent_runs.length} />
            </div>

            <div className="grid grid-cols-2 gap-6">
              <Card>
                <CardHeader title="最近运行" />
                <Table>
                  <THead>
                    <TR>
                      <TH>工作流</TH>
                      <TH>会话</TH>
                      <TH>状态</TH>
                      <TH />
                    </TR>
                  </THead>
                  <TBody>
                    {data.recent_runs.length === 0 ? <EmptyRow colSpan={4}>还没有运行记录</EmptyRow> : null}
                    {data.recent_runs.slice(0, 8).map((run) => (
                      <TR key={run.session_id} className="cursor-pointer" onClick={() => navigate(`/monitoring/${encodeURIComponent(run.session_id)}`)}>
                        <TD className="font-medium">{run.workflow_id}</TD>
                        <TD className="font-mono text-xs text-fg-muted">{run.session_id}</TD>
                        <TD>
                          <Badge tone={SESSION_STATUS_TONE[run.status] ?? 'neutral'}>
                            <StatusDot tone={SESSION_STATUS_TONE[run.status] ?? 'neutral'} className="mr-1" />
                            {SESSION_STATUS_LABEL[run.status] ?? run.status}
                          </Badge>
                        </TD>
                        <TD className="text-right text-xs text-fg-subtle">查看</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              </Card>

              <Card>
                <CardHeader title="未关闭异常" />
                <Table>
                  <THead>
                    <TR>
                      <TH>异常</TH>
                      <TH>会话</TH>
                      <TH>详情</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {data.incidents.length === 0 ? <EmptyRow colSpan={3}>没有未关闭的异常</EmptyRow> : null}
                    {data.incidents.map((incident) => (
                      <TR key={incident.incident_id} className="cursor-pointer" onClick={() => navigate(`/monitoring/${encodeURIComponent(incident.session_id)}`)}>
                        <TD>
                          <Badge tone="danger">{INCIDENT_LABEL[incident.type] ?? incident.type}</Badge>
                        </TD>
                        <TD className="font-mono text-xs text-fg-muted">{incident.session_id}</TD>
                        <TD className="max-w-64 truncate text-xs text-fg-muted" title={incident.detail}>
                          {incident.detail || '-'}
                        </TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              </Card>
            </div>

            <Card>
              <CardHeader title="设备" />
              <Table>
                <THead>
                  <TR>
                    <TH>设备 ID</TH>
                    <TH>状态</TH>
                  </TR>
                </THead>
                <TBody>
                  {data.devices.length === 0 ? <EmptyRow colSpan={2}>还没有接入设备</EmptyRow> : null}
                  {data.devices.map((device) => (
                    <TR key={device.device_id} className="cursor-pointer" onClick={() => navigate(`/devices/${encodeURIComponent(device.device_id)}`)}>
                      <TD className="font-medium">{device.device_id}</TD>
                      <TD>
                        <Badge>{TEMPLATE_STATUS_LABEL[device.status] ?? device.status}</Badge>
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </Card>
          </div>
        )}
      </div>
    </div>
  )
}
