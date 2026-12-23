import { useCallback, useEffect, useRef, useState } from 'react'
import { FolderOpen, Play, Plus, Square } from 'lucide-react'
import { Badge, StatusDot } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card, CardHeader } from '../../components/ui/Card'
import { ConfirmDialog, Dialog } from '../../components/ui/Dialog'
import { Field, Input, Select } from '../../components/ui/fields'
import { PageHeader } from '../../components/layout/PageHeader'
import { TBody, TD, TH, THead, TR, Table, EmptyRow } from '../../components/ui/Table'
import { api } from '../../lib/api'
import { DATA_TYPES, WATCHER_TYPES, configToDraft, defaultPatternsFor, draftToConfig, newWatcher, validateWatcher, type CollectionConfig, type WatcherDraft } from '../../lib/collection'
import { cn } from '../../lib/cn'
import { useUiStore } from '../../stores/ui'

interface CollectorStatus {
  state: string
  message: string
  running: boolean
  started_at: string | null
  watcher_states: { name: string; path: string; running: boolean }[]
  queue_counts: Record<string, number>
  initial_scan_files: number | null
}

interface TerminalFailure {
  item_id: number
  filename: string
  file_path: string
  watcher_name: string
  attempt_count: number
  last_error: string
}

/** 采集器状态，与 data_collection/controller.py 的取值一致。 */
const STATE_LABEL: Record<string, string> = {
  stopped: '已停止',
  starting: '启动中',
  running: '运行中',
  stopping: '停止中',
  error: '异常',
}
const STATE_TONE: Record<string, 'neutral' | 'accent' | 'success' | 'warning' | 'danger'> = {
  stopped: 'neutral',
  starting: 'accent',
  running: 'success',
  stopping: 'warning',
  error: 'danger',
}
const POLL_MS = 1000

/** 监听器对话框：字段与旧采集页一致，匹配模式随数据类型自动填，手动改过就不再联动。 */
function WatcherDialog({
  draft,
  siteChoices,
  onCancel,
  onSave,
}: {
  draft: WatcherDraft | null
  siteChoices: string[]
  onCancel: () => void
  onSave: (watcher: WatcherDraft) => void
}) {
  const [form, setForm] = useState<WatcherDraft | null>(null)
  const [patternsTouched, setPatternsTouched] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [picking, setPicking] = useState(false)
  useEffect(() => {
    setForm(draft)
    setPatternsTouched(false)
    setError(null)
  }, [draft])

  const patch = (next: Partial<WatcherDraft>) => setForm((current) => (current ? { ...current, ...next } : current))

  /** 打开系统目录选择框，把选中的目录回填到「目录」输入框；取消时保留原值，手动输入不受影响。 */
  const browse = async () => {
    setPicking(true)
    setError(null)
    try {
      const result = await api.post<{ path: string | null }>('/api/shell/pick-path', { kind: 'dir', title: '选择监听目录' })
      if (result.path) patch({ path: result.path })
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error))
    } finally {
      setPicking(false)
    }
  }

  return (
    <Dialog
      open={draft !== null}
      onOpenChange={(open) => !open && onCancel()}
      title={draft ? '编辑监听器' : '添加监听器'}
      width="max-w-lg"
      footer={
        <>
          <Button variant="default" onClick={onCancel}>
            取消
          </Button>
          <Button
            variant="primary"
            onClick={() => {
              if (!form) return
              const message = validateWatcher(form)
              if (message) {
                setError(message)
                return
              }
              onSave(form)
            }}
          >
            确定
          </Button>
        </>
      }
    >
      {form ? (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <Field label="名称">
              <Input value={form.name} onChange={(event) => patch({ name: event.target.value })} />
            </Field>
            <Field label="站点">
              <Select value={form.site} onChange={(event) => patch({ site: event.target.value })}>
                <option value="">跟随采集器</option>
                {siteChoices.map((site) => (
                  <option key={site} value={site}>
                    {site}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <Field label="目录" hint="可手动输入路径，也可点「浏览…」在文件浏览器中选择目录">
            <div className="flex gap-2">
              <Input
                value={form.path}
                onChange={(event) => {
                  setError(null)
                  patch({ path: event.target.value })
                }}
                placeholder="要监听的文件或目录"
              />
              <Button variant="default" className="shrink-0" disabled={picking} onClick={() => void browse()}>
                <FolderOpen className="h-4 w-4" />
                浏览…
              </Button>
            </div>
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="类型">
              <Select value={form.type} onChange={(event) => patch({ type: event.target.value })}>
                {WATCHER_TYPES.map((type) => (
                  <option key={type.value} value={type.value}>
                    {type.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="数据类型">
              <Select
                value={form.data_type}
                onChange={(event) => {
                  const dataType = event.target.value
                  patch({ data_type: dataType, patterns: patternsTouched ? form.patterns : defaultPatternsFor(dataType).join('; ') })
                }}
              >
                {DATA_TYPES.map((type) => (
                  <option key={type.value} value={type.value}>
                    {type.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <Field label="匹配模式" hint="分号或逗号分隔，切换数据类型时自动填入默认值">
            <Input
              value={form.patterns}
              onChange={(event) => {
                setPatternsTouched(true)
                patch({ patterns: event.target.value })
              }}
              className="font-mono"
            />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="稳定等待（秒）">
              <Input type="number" min={0} value={form.settle_seconds} onChange={(event) => patch({ settle_seconds: Number(event.target.value) })} />
            </Field>
            <Field label="更新去抖（秒）">
              <Input
                type="number"
                min={0}
                disabled={!form.watch_updates}
                value={form.update_debounce_seconds ?? ''}
                placeholder="默认"
                onChange={(event) => patch({ update_debounce_seconds: event.target.value === '' ? null : Number(event.target.value) })}
              />
            </Field>
          </div>
          <div className="flex items-center gap-5 text-sm text-fg">
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={form.recursive} onChange={(event) => patch({ recursive: event.target.checked })} className="accent-[var(--color-accent)]" />
              递归子目录
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={form.watch_updates} onChange={(event) => patch({ watch_updates: event.target.checked })} className="accent-[var(--color-accent)]" />
              监听文件更新
            </label>
          </div>
          {error ? <div className="text-xs text-danger">{error}</div> : null}
        </div>
      ) : null}
    </Dialog>
  )
}

/** 数据采集：配置监听器、启动/停止采集、查看队列与终止失败；运行中每秒轮询状态。 */
export function CollectionPage() {
  const notify = useUiStore((state) => state.notify)
  const [config, setConfig] = useState<CollectionConfig | null>(null)
  const [status, setStatus] = useState<CollectorStatus | null>(null)
  const [failures, setFailures] = useState<TerminalFailure[]>([])
  const [busy, setBusy] = useState(false)
  const [uploadExisting, setUploadExisting] = useState(true)
  const [forceUpload, setForceUpload] = useState(false)
  const [editing, setEditing] = useState<WatcherDraft | null>(null)
  const [retrying, setRetrying] = useState<TerminalFailure | null>(null)
  const dirty = useRef(false)

  const loadStatus = useCallback(async () => {
    try {
      setStatus(await api.get<CollectorStatus>('/api/collection/status'))
    } catch {
      /* 状态拉取失败不打扰用户，下一轮再试 */
    }
  }, [])

  const loadFailures = useCallback(async () => {
    try {
      setFailures(await api.get<TerminalFailure[]>('/api/collection/terminal-failures'))
    } catch {
      /* 同上 */
    }
  }, [])

  useEffect(() => {
    api
      .get<Record<string, unknown>>('/api/collection/config')
      .then((raw) => setConfig(configToDraft(raw)))
      .catch((error) => notify(error instanceof Error ? error.message : String(error), 'danger'))
    void loadStatus()
    void loadFailures()
  }, [notify, loadStatus, loadFailures])

  // 运行中每秒刷新队列与监听器状态；停止后降为 5 秒，离开页面即停止轮询
  useEffect(() => {
    if (!status?.running) return
    const timer = window.setInterval(() => {
      void loadStatus()
      void loadFailures()
    }, POLL_MS)
    return () => window.clearInterval(timer)
  }, [status?.running, loadStatus, loadFailures])

  const updateConfig = (next: CollectionConfig) => {
    dirty.current = true
    setConfig(next)
  }

  const save = async (): Promise<boolean> => {
    if (!config) return false
    try {
      await api.put('/api/collection/config', draftToConfig(config))
      dirty.current = false
      notify('采集配置已保存', 'success')
      return true
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
      return false
    }
  }

  const start = async () => {
    setBusy(true)
    try {
      if (dirty.current && !(await save())) return
      await api.post('/api/collection/start', { upload_existing: uploadExisting, force_upload_existing: uploadExisting && forceUpload })
      notify('采集已启动', 'success')
      await loadStatus()
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    } finally {
      setBusy(false)
    }
  }

  const stop = async () => {
    setBusy(true)
    try {
      await api.post('/api/collection/stop')
      notify('采集已停止', 'success')
      await loadStatus()
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    } finally {
      setBusy(false)
    }
  }

  const retry = async (item: TerminalFailure) => {
    setRetrying(null)
    try {
      const result = await api.post<{ ok: boolean }>(`/api/collection/terminal-failures/${item.item_id}/retry`)
      notify(result.ok ? `已重新入队：${item.filename}` : '重新入队失败', result.ok ? 'success' : 'warning')
      await loadFailures()
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const running = status?.running ?? false
  const siteChoices = config?.site_choices ?? []
  const queue = status?.queue_counts ?? {}
  const startedAt = status?.started_at ? new Date(status.started_at) : null

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader
        title="数据采集"
        subtitle="监听本地数据目录并可靠上传到 SmartDataHub"
        actions={
          <>
            {status ? (
              <Badge tone={STATE_TONE[status.state] ?? 'neutral'} className="h-6 px-2.5">
                <StatusDot tone={STATE_TONE[status.state] ?? 'neutral'} pulse={running} className="mr-1.5" />
                {STATE_LABEL[status.state] ?? status.state}
              </Badge>
            ) : null}
            <Button variant="default" disabled={busy || running || !config} onClick={() => void save()}>
              保存配置
            </Button>
            {running ? (
              <Button variant="danger" disabled={busy} onClick={() => void stop()}>
                <Square className="h-4 w-4" />
                停止采集
              </Button>
            ) : (
              <Button variant="primary" disabled={busy || !config} onClick={() => void start()}>
                <Play className="h-4 w-4" />
                启动采集
              </Button>
            )}
          </>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        {!config ? (
          <div className="text-sm text-fg-subtle">加载中…</div>
        ) : (
          <div className="space-y-6">
            {status?.message && status.state !== 'stopped' ? (
              <div className={cn('rounded-md border px-3 py-2 text-xs', STATE_TONE[status.state] === 'danger' ? 'border-danger/30 bg-danger-soft text-danger' : 'border-border bg-subtle text-fg-muted')}>
                {status.message}
                {startedAt ? ` · 启动于 ${startedAt.toLocaleTimeString()}` : ''}
              </div>
            ) : null}

            <Card>
              <CardHeader title="连接信息" description="设备 ID 与中心地址由 .env 提供" />
              <div className="grid grid-cols-3 gap-4 p-4">
                <Field label="采集器 ID">
                  <Input value={config.collector.collector_id} disabled={running} onChange={(event) => updateConfig({ ...config, collector: { ...config.collector, collector_id: event.target.value } })} className="font-mono" />
                </Field>
                <Field label="设备 ID">
                  <Input value={config.collector.device_id || '-'} readOnly className="bg-subtle" />
                </Field>
                <Field label="中心地址">
                  <Input value={config.server.base_url || '-'} readOnly className="bg-subtle" />
                </Field>
              </div>
            </Card>

            {!running ? (
              <Card>
                <CardHeader title="启动选项" />
                <div className="space-y-2 p-4 text-sm text-fg">
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={uploadExisting} onChange={(event) => setUploadExisting(event.target.checked)} className="accent-[var(--color-accent)]" />
                    启动时扫描并上传目录中已有的历史数据
                  </label>
                  <label className={cn('flex items-center gap-2', !uploadExisting && 'opacity-50')}>
                    <input type="checkbox" disabled={!uploadExisting} checked={forceUpload} onChange={(event) => setForceUpload(event.target.checked)} className="accent-[var(--color-accent)]" />
                    重复上传已上传过的历史数据
                  </label>
                </div>
              </Card>
            ) : null}

            <Card>
              <CardHeader
                title={`监听器 · ${config.watchers.length}`}
                actions={
                  <Button
                    size="sm"
                    disabled={running}
                    onClick={() => setEditing(newWatcher(siteChoices, config.watchers))}
                  >
                    <Plus className="h-3.5 w-3.5" />
                    添加
                  </Button>
                }
              />
              <Table>
                <THead>
                  <TR>
                    <TH>名称</TH>
                    <TH>站点</TH>
                    <TH>类型</TH>
                    <TH>目录</TH>
                    <TH>数据类型</TH>
                    <TH>匹配模式</TH>
                    <TH>递归</TH>
                    <TH className="w-28" />
                  </TR>
                </THead>
                <TBody>
                  {config.watchers.length === 0 ? <EmptyRow colSpan={8}>还没有监听器</EmptyRow> : null}
                  {config.watchers.map((watcher) => (
                    <TR key={watcher.name}>
                      <TD className="font-medium">{watcher.name}</TD>
                      <TD className="text-xs text-fg-muted">{watcher.site || <span className="text-fg-subtle">跟随采集器</span>}</TD>
                      <TD className="text-xs">{WATCHER_TYPES.find((type) => type.value === watcher.type)?.label ?? watcher.type}</TD>
                      <TD className="max-w-64 truncate font-mono text-xs text-fg-muted" title={watcher.path}>
                        {watcher.path || '-'}
                      </TD>
                      <TD className="text-xs">{DATA_TYPES.find((type) => type.value === watcher.data_type)?.label ?? watcher.data_type}</TD>
                      <TD className="max-w-48 truncate font-mono text-xs text-fg-muted" title={watcher.patterns}>
                        {watcher.patterns}
                      </TD>
                      <TD className="text-xs text-fg-muted">{watcher.recursive ? '是' : '否'}</TD>
                      <TD>
                        <div className="flex justify-end gap-3 whitespace-nowrap text-xs">
                          <button type="button" disabled={running} className="text-accent hover:underline disabled:opacity-40" onClick={() => setEditing(watcher)}>
                            编辑
                          </button>
                          <button
                            type="button"
                            disabled={running}
                            className="text-danger hover:underline disabled:opacity-40"
                            onClick={() => updateConfig({ ...config, watchers: config.watchers.filter((item) => item.name !== watcher.name) })}
                          >
                            删除
                          </button>
                        </div>
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </Card>

            <div className="grid grid-cols-2 gap-6">
              <Card>
                <CardHeader title="上传队列" />
                <div className="grid grid-cols-4 gap-3 p-4">
                  <QueueStat label="待上传" value={queue.pending ?? 0} />
                  <QueueStat label="已上传" value={queue.uploaded ?? 0} tone="success" />
                  <QueueStat label="失败待重试" value={queue.failed ?? 0} tone="warning" />
                  <QueueStat label="终止失败" value={queue.terminal_failed ?? 0} tone="danger" />
                </div>
                {status?.initial_scan_files != null ? <div className="border-t border-border px-4 py-2 text-xs text-fg-muted">历史数据扫描：{status.initial_scan_files} 个文件</div> : null}
              </Card>

              <Card>
                <CardHeader title="监听器状态" />
                <Table>
                  <THead>
                    <TR>
                      <TH>名称</TH>
                      <TH>目录</TH>
                      <TH>状态</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {(status?.watcher_states.length ?? 0) === 0 ? <EmptyRow colSpan={3}>未启动</EmptyRow> : null}
                    {status?.watcher_states.map((item) => (
                      <TR key={item.name}>
                        <TD className="font-medium">{item.name}</TD>
                        <TD className="max-w-56 truncate font-mono text-xs text-fg-muted" title={item.path}>
                          {item.path}
                        </TD>
                        <TD>
                          <Badge tone={item.running ? 'success' : 'neutral'}>{item.running ? '监听中' : '已停止'}</Badge>
                        </TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              </Card>
            </div>

            <Card>
              <CardHeader title={`终止失败 · ${failures.length}`} description="超过最大重试次数的上传条目，可手动重新入队" />
              <Table>
                <THead>
                  <TR>
                    <TH>文件</TH>
                    <TH>监听器</TH>
                    <TH>尝试</TH>
                    <TH>原因</TH>
                    <TH className="w-24" />
                  </TR>
                </THead>
                <TBody>
                  {failures.length === 0 ? <EmptyRow colSpan={5}>没有终止失败的条目</EmptyRow> : null}
                  {failures.map((item) => (
                    <TR key={item.item_id}>
                      <TD className="max-w-64 truncate font-mono text-xs" title={item.file_path}>
                        {item.filename}
                      </TD>
                      <TD className="text-xs text-fg-muted">{item.watcher_name}</TD>
                      <TD className="text-xs tabular-nums">{item.attempt_count}</TD>
                      <TD className="max-w-80 truncate text-xs text-danger" title={item.last_error}>
                        {item.last_error || '-'}
                      </TD>
                      <TD>
                        <div className="flex justify-end">
                          <button type="button" className="text-xs text-accent hover:underline" onClick={() => setRetrying(item)}>
                            手动重试
                          </button>
                        </div>
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </Card>

          </div>
        )}
      </div>

      <WatcherDialog
        draft={editing}
        siteChoices={siteChoices}
        onCancel={() => setEditing(null)}
        onSave={(watcher) => {
          if (!config) return
          // 编辑时排除自己再判断重名；新建时 editing 为原草稿，名称也可能被改
          const originalName = editing?.name ?? ''
          const others = config.watchers.filter((item) => item.name !== originalName)
          if (others.some((item) => item.name === watcher.name)) {
            notify(`监听器「${watcher.name}」已存在`, 'warning')
            return
          }
          updateConfig({ ...config, watchers: [...others, watcher] })
          setEditing(null)
        }}
      />
      <ConfirmDialog
        open={retrying !== null}
        onOpenChange={(open) => !open && setRetrying(null)}
        title="手动重试"
        message={`将「${retrying?.filename ?? ''}」重新加入上传队列。继续？`}
        confirmLabel="重试"
        onConfirm={() => retrying && void retry(retrying)}
      />
    </div>
  )
}

function QueueStat({ label, value, tone }: { label: string; value: number; tone?: 'success' | 'warning' | 'danger' }) {
  return (
    <div>
      <div className={`text-2xl font-semibold tabular-nums ${tone === 'danger' ? 'text-danger' : tone === 'warning' ? 'text-warning' : tone === 'success' ? 'text-success' : ''}`}>{value}</div>
      <div className="text-xs text-fg-muted">{label}</div>
    </div>
  )
}
