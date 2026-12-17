import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { useNavigate, useParams } from 'react-router'
import { ArrowLeft, CheckCircle2, ChevronDown, ListChecks, Sparkles, XCircle } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/Dialog'
import { Menu } from '../../components/ui/Menu'
import { Field, Input, Select } from '../../components/ui/fields'
import { PageHeader } from '../../components/layout/PageHeader'
import { api } from '../../lib/api'
import { TEMPLATE_STATUS_LABEL } from '../../lib/format'
import { changeAction, contractFromRows, moveRow, newStep, renumber, rowsFromContract, type StepAction, type StepDefaults, type StepRow } from '../../lib/workflowSteps'
import type { AnchorView, InstrumentDetail, InstrumentSummary } from '../../types/api'
import { useAppStore } from '../../stores/app'
import { useUiStore } from '../../stores/ui'
import { AiPromptDialog } from '../../components/ui/AiPromptDialog'
import { AnchorPreview } from './AnchorPreview'
import { StepParamDialog } from './StepParamDialog'
import { StepList, type AnchorOption } from './StepList'

const LIFECYCLE_OPTIONS = ['Draft', 'Standardized', 'Published']
const DEFAULT_PREVIEW_HEIGHT = 340
const MIN_PREVIEW_HEIGHT = 160
const FALLBACK_DEFAULTS: StepDefaults = { actionWait: 1, ocrTimeout: 10, ocrPoll: 0.5 }

/** 工作流编辑页：步骤表行内选择动作、视图与锚点，参数用弹窗配置，右侧显示所选步骤的视图截图与锚点位置。 */
export function WorkflowEditorPage() {
  const navigate = useNavigate()
  const params = useParams<{ id: string }>()
  const isNew = params.id === 'new'
  const notify = useUiStore((state) => state.notify)
  const username = useAppStore((state) => state.bootstrap?.user?.username)

  const [workflowId, setWorkflowId] = useState(isNew ? '' : (params.id ?? ''))
  const [anchorProfile, setAnchorProfile] = useState('')
  const [author, setAuthor] = useState(username?.trim() || 'smartaccess')
  const [lifecycle, setLifecycle] = useState('Draft')
  const [templateMeta, setTemplateMeta] = useState<Record<string, unknown>>({})
  const [rows, setRows] = useState<StepRow[]>([])
  const [selectedIndex, setSelectedIndex] = useState<number>(-1)
  const [devices, setDevices] = useState<InstrumentSummary[]>([])
  const [anchorsByView, setAnchorsByView] = useState<AnchorOption[]>([])
  const [deviceViews, setDeviceViews] = useState<AnchorView[]>([])
  const [configIndex, setConfigIndex] = useState<number>(-1)
  const [previewHeight, setPreviewHeight] = useState(DEFAULT_PREVIEW_HEIGHT)
  const bodyRef = useRef<HTMLDivElement>(null)
  const [defaults, setDefaults] = useState<StepDefaults>(FALLBACK_DEFAULTS)
  const [aiOpen, setAiOpen] = useState(false)
  const [aiBusy, setAiBusy] = useState(false)
  const [aiError, setAiError] = useState<string | null>(null)
  const [aiReasoning, setAiReasoning] = useState<string | null>(null)
  const [reasoningOpen, setReasoningOpen] = useState(true)
  const [check, setCheck] = useState<{ ok: boolean; issues: string[] } | null>(null)
  const [pendingDelete, setPendingDelete] = useState(false)

  // 设备列表、默认值、AI 标签
  useEffect(() => {
    api.get<InstrumentSummary[]>('/api/instruments').then(setDevices).catch(() => setDevices([]))
    api
      .get<{ values: Record<string, string> }>('/api/settings')
      .then((settings) => {
        const values = settings.values
        setDefaults({
          actionWait: Number(values.SMARTACCESS_DEFAULT_ACTION_WAIT_SECONDS ?? 1),
          ocrTimeout: Number(values.SMARTACCESS_DEFAULT_OCR_TIMEOUT_SECONDS ?? 10),
          ocrPoll: Number(values.SMARTACCESS_DEFAULT_OCR_POLL_INTERVAL_SECONDS ?? 0.5),
        })
      })
      .catch(() => undefined)
  }, [])

  // 加载工作流
  useEffect(() => {
    if (isNew) return
    api
      .get<{ metadata: Record<string, unknown>; steps: Array<Record<string, unknown>> }>(`/api/workflows/${encodeURIComponent(params.id ?? '')}`)
      .then((contract) => {
        const meta = contract.metadata
        setWorkflowId(String(meta.workflow_id ?? ''))
        setAnchorProfile(String(meta.anchor_profile ?? ''))
        setAuthor(String(meta.author || username?.trim() || 'smartaccess'))
        setLifecycle(String(meta.lifecycle_state ?? 'Draft'))
        const { workflow_id: _w, anchor_profile: _a, author: _au, lifecycle_state: _l, ...rest } = meta
        setTemplateMeta(rest)
        setRows(rowsFromContract(contract))
      })
      .catch((error) => {
        notify(error instanceof Error ? error.message : String(error), 'danger')
        navigate('/workflows')
      })
  }, [isNew, params.id, notify, navigate])

  // 登录信息晚于首帧到达时，补齐新工作流的默认作者
  useEffect(() => {
    if (isNew && !author.trim() && username?.trim()) setAuthor(username.trim())
  }, [isNew, author, username])

  // 选中设备的锚点集合（按视图）
  useEffect(() => {
    if (!anchorProfile) {
      setAnchorsByView([])
      setDeviceViews([])
      return
    }
    api
      .get<InstrumentDetail>(`/api/instruments/${encodeURIComponent(anchorProfile)}`)
      .then((detail) => {
        const options: AnchorOption[] = detail.views.map((view) => ({ viewId: view.view_id, anchorIds: view.anchors.map((anchor) => anchor.id) }))
        if (!options.some((option) => option.viewId === 'main')) options.unshift({ viewId: 'main', anchorIds: detail.anchors.map((anchor) => anchor.id) })
        setAnchorsByView(options)
        setDeviceViews(detail.views)
      })
      .catch(() => {
        setAnchorsByView([])
        setDeviceViews([])
      })
  }, [anchorProfile])

  const selected = rows[selectedIndex] ?? null

  const updateRow = (index: number, patch: Partial<StepRow>) => {
    setRows((prev) => prev.map((row, i) => (i === index ? { ...row, ...patch } : row)))
  }

  const changeStepAction = (index: number, action: StepAction) => {
    setRows((prev) => prev.map((row, i) => (i === index ? changeAction(row, action, defaults) : row)))
  }

  const addAction = () => {
    const index = rows.length
    setRows((prev) => renumber([...prev, newStep('action', index, defaults)]))
    setSelectedIndex(index)
  }

  const addWait = () => {
    const index = selectedIndex >= 0 ? selectedIndex + 1 : rows.length
    setRows((prev) => renumber([...prev.slice(0, index), newStep('wait', index, defaults), ...prev.slice(index)]))
    setSelectedIndex(index)
  }

  const removeRow = (index: number) => {
    setRows((prev) => renumber(prev.filter((_, i) => i !== index)))
    setSelectedIndex((prev) => (prev === index ? -1 : Math.min(prev, rows.length - 2)))
  }

  const runCheck = async () => {
    try {
      const contract = contractFromRows({ ...templateMeta, workflow_id: workflowId, anchor_profile: anchorProfile, author, lifecycle_state: lifecycle }, rows)
      const result = await api.post<{ ok: boolean; issues: string[] }>('/api/workflows/standardize', contract)
      setCheck(result)
      if (result.ok) notify('标准化检查通过', 'success')
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const save = async () => {
    if (!workflowId.trim()) {
      notify('请填写工作流 ID', 'warning')
      return
    }
    if (!anchorProfile) {
      notify('请选择绑定设备', 'warning')
      return
    }
    try {
      const contract = contractFromRows({ ...templateMeta, workflow_id: workflowId.trim(), anchor_profile: anchorProfile, author, lifecycle_state: lifecycle }, rows)
      await api.put(`/api/workflows/${encodeURIComponent(workflowId.trim())}`, contract)
      notify(`工作流 ${workflowId.trim()} 已保存`, 'success')
      if (isNew) navigate(`/workflows/${encodeURIComponent(workflowId.trim())}`)
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const runAi = async (prompt: string) => {
    if (!workflowId.trim() || !anchorProfile) {
      notify('AI 生成前请先填写工作流 ID 并选择设备', 'warning')
      return
    }
    setAiBusy(true)
    setAiError(null)
    try {
      const options = anchorsByView
      const context = {
        workflow_id: workflowId.trim(),
        anchor_profile: anchorProfile,
        experiment_type: 'generic_automation',
        anchors: options.flatMap((view) => view.anchorIds.map((id) => ({ id, view_id: view.viewId }))),
        views: options.map((view) => ({ view_id: view.viewId, anchors: view.anchorIds })),
        available_actions: ['click', 'double_click', 'type', 'hotkey', 'press_enter', 'ocr', 'wait'],
      }
      const result = await api.post<{ workflow: { metadata: Record<string, unknown>; steps: Array<Record<string, unknown>> }; reasoning: string }>('/api/workflows/ai-draft', { prompt, context })
      const contract = result.workflow
      setWorkflowId(String(contract.metadata.workflow_id ?? workflowId))
      setRows(rowsFromContract(contract))
      setAiReasoning(result.reasoning)
      setSelectedIndex(-1)
      setReasoningOpen(true)
      setAiOpen(false)
      notify('AI 已生成工作流并保存，可在右侧逐步检查参数', 'success')
    } catch (error) {
      setAiError(error instanceof Error ? error.message : String(error))
    } finally {
      setAiBusy(false)
    }
  }

  const remove = async () => {
    setPendingDelete(false)
    try {
      await api.delete(`/api/workflows/${encodeURIComponent(workflowId)}`)
      notify(`已删除工作流 ${workflowId}`, 'success')
      navigate('/workflows')
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const missingAnchors = useMemo(() => rows.filter((row) => row.action !== 'wait' && !row.anchorId).length, [rows])

  // 拖动步骤表与预览区之间的分隔条：向上拖增高预览，步骤表至少保留 160px
  const startResizePreview = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.preventDefault()
    const origin = event.clientY
    const start = previewHeight
    const bodyHeight = bodyRef.current?.getBoundingClientRect().height ?? 0
    const max = Math.max(MIN_PREVIEW_HEIGHT, bodyHeight - 160)
    const onMove = (move: PointerEvent) => setPreviewHeight(Math.min(max, Math.max(MIN_PREVIEW_HEIGHT, start - (move.clientY - origin))))
    const onUp = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader
        title={isNew ? '新建工作流' : workflowId || '工作流'}
        subtitle="线性步骤：动作 → 锚点 → OCR 观测"
        actions={
          <>
            <Button variant="ghost" onClick={() => navigate('/workflows')}>
              <ArrowLeft className="h-4 w-4" />
              返回
            </Button>
            <Button variant="default" onClick={() => { setAiError(null); setAiOpen(true) }}>
              <Sparkles className="h-4 w-4" />
              AI 生成
            </Button>
            <Button variant="default" onClick={() => void runCheck()}>
              <ListChecks className="h-4 w-4" />
              检查
            </Button>
            <Button variant="primary" onClick={() => void save()}>
              保存
            </Button>
            <Menu items={[{ label: '删除工作流', danger: true, hidden: isNew, onSelect: () => setPendingDelete(true) }]} />
          </>
        }
      />

      <div className="shrink-0 border-b border-border px-6 py-3">
        <div className="grid grid-cols-[minmax(0,1.2fr)_minmax(0,1.6fr)_minmax(0,1fr)_180px] gap-3">
          <Field label="工作流 ID">
            <Input value={workflowId} disabled={!isNew} className="font-mono" onChange={(event) => setWorkflowId(event.target.value)} />
          </Field>
          <Field label="设备">
            <Select value={anchorProfile} onChange={(event) => setAnchorProfile(event.target.value)}>
              <option value="">选择设备</option>
              {devices.map((device) => (
                <option key={device.device_id} value={device.device_id}>
                  {device.device_id}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="作者">
            <Input value={author} onChange={(event) => setAuthor(event.target.value)} />
          </Field>
          <Field label="状态">
            <Select value={lifecycle} onChange={(event) => setLifecycle(event.target.value)}>
              {LIFECYCLE_OPTIONS.map((option) => (
                <option key={option} value={option}>
                  {TEMPLATE_STATUS_LABEL[option] ?? option}
                </option>
              ))}
            </Select>
          </Field>
        </div>
      </div>

      {aiReasoning ? (
        <div className="shrink-0 border-b border-border px-6 py-2">
          <button type="button" onClick={() => setReasoningOpen(!reasoningOpen)} className="flex items-center gap-1 text-xs text-accent hover:underline">
            <ChevronDown className={`h-3.5 w-3.5 transition-transform ${reasoningOpen ? '' : '-rotate-90'}`} />
            AI 说明
          </button>
          {reasoningOpen ? <div className="mt-1.5 whitespace-pre-wrap rounded-md bg-accent-soft/50 px-3 py-2 text-xs leading-relaxed text-fg-muted">{aiReasoning}</div> : null}
        </div>
      ) : null}

      {check ? (
        <div className={`shrink-0 border-b px-6 py-2 text-xs ${check.ok ? 'border-success/30 bg-success-soft text-success' : 'border-danger/30 bg-danger-soft text-danger'}`}>
          <div className="flex items-start gap-2">
            {check.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0" />}
            <div className="min-w-0 flex-1">
              <div className="font-medium">{check.ok ? '标准化检查通过' : `标准化检查发现 ${check.issues.length} 个问题`}</div>
              {!check.ok ? (
                <ul className="mt-1 list-disc space-y-0.5 pl-4">
                  {check.issues.map((issue) => (
                    <li key={issue}>{issue}</li>
                  ))}
                </ul>
              ) : null}
            </div>
            <button type="button" className="opacity-70 hover:opacity-100" onClick={() => setCheck(null)} aria-label="关闭检查结果">
              ✕
            </button>
          </div>
        </div>
      ) : null}

      <div ref={bodyRef} className="flex min-h-0 flex-1 flex-col">
        <section className="flex min-h-0 flex-1 flex-col border-b border-border bg-surface">
          <StepList
            rows={rows}
            selectedIndex={selectedIndex}
            anchorsByView={anchorsByView}
            onSelect={setSelectedIndex}
            onUpdate={(index, patch) => {
              if (patch.action) changeStepAction(index, patch.action as StepAction)
              else updateRow(index, patch)
            }}
            onMove={(from, to) => {
              setRows((prev) => moveRow(prev, from, to))
              setSelectedIndex(to)
            }}
            onDelete={removeRow}
            onAddAction={addAction}
            onAddWait={addWait}
            onConfigure={(index) => {
              setSelectedIndex(index)
              setConfigIndex(index)
            }}
          />
          {missingAnchors > 0 ? <div className="shrink-0 border-t border-warning/30 bg-warning-soft px-4 py-1.5 text-xs text-warning">有 {missingAnchors} 个步骤未选择锚点，保存前请补齐。</div> : null}
        </section>
        <div
          role="separator"
          aria-orientation="horizontal"
          aria-label="调整预览区高度"
          onPointerDown={startResizePreview}
          className="h-1 w-full shrink-0 cursor-row-resize bg-border transition-colors hover:bg-accent/50"
        />
        <section className="flex shrink-0 flex-col bg-surface" style={{ height: previewHeight }}>
          <AnchorPreview view={selected ? deviceViews.find((view) => view.view_id === selected.viewId) ?? null : null} anchorId={selected?.anchorId ?? null} stepLabel={selected ? `步骤 ${selectedIndex + 1}` : null} />
        </section>
      </div>

      <StepParamDialog
        row={rows[configIndex] ?? null}
        workflowId={workflowId}
        onCancel={() => setConfigIndex(-1)}
        onSave={(patch) => {
          updateRow(configIndex, patch)
          setConfigIndex(-1)
        }}
      />
      <AiPromptDialog
        open={aiOpen}
        title="AI 生成工作流"
        description="输入实验步骤或自动化目标，AI 会结合所选设备的锚点生成线性步骤。"
        promptKey="smartaccess.lastWorkflowAiPrompt"
        placeholder="例如：打开软件后点击「开始测试」，输入样品编号，等待结果区显示「测试完成」…"
        busy={aiBusy}
        error={aiError}
        onCancel={() => setAiOpen(false)}
        onGenerate={(text) => void runAi(text)}
      />
      <ConfirmDialog
        open={pendingDelete}
        onOpenChange={setPendingDelete}
        title="删除工作流"
        message={`将删除工作流「${workflowId}」的草稿文件。继续？`}
        confirmLabel="删除"
        danger
        onConfirm={() => void remove()}
      />
    </div>
  )
}
