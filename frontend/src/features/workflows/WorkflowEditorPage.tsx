import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { ArrowLeft, CheckCircle2, ChevronDown, ListChecks, Sparkles, Waypoints, XCircle } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/Dialog'
import { Menu } from '../../components/ui/Menu'
import { Field, Input, Select } from '../../components/ui/fields'
import { PageHeader } from '../../components/layout/PageHeader'
import { api } from '../../lib/api'
import { TEMPLATE_STATUS_LABEL } from '../../lib/format'
import { contractFromRows, rowsFromContract, type StepDefaults, type StepRow } from '../../lib/workflowSteps'
import type { AnchorView, InstrumentDetail, InstrumentSummary } from '../../types/api'
import { useAppStore } from '../../stores/app'
import { useUiStore } from '../../stores/ui'
import { AiPromptDialog } from '../../components/ui/AiPromptDialog'
import { FlowCanvas } from './canvas/FlowCanvas'
import { StepSidePanel } from './canvas/StepSidePanel'
import { nextEditorMode, readEditorMode, saveEditorMode, type EditorMode } from './editorMode'
import { StepListPanel } from './StepListPanel'
import type { AnchorOption } from './StepList'

const LIFECYCLE_OPTIONS = ['Draft', 'Standardized', 'Published']
const FALLBACK_DEFAULTS: StepDefaults = { actionWait: 1, ocrTimeout: 10, ocrPoll: 0.5 }

/** 工作流编辑页：默认用列表逐行填写步骤，可切换为画布拖拽编排；两种模式共用同一份步骤数据。 */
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
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [mode, setMode] = useState<EditorMode>(readEditorMode)
  const [devices, setDevices] = useState<InstrumentSummary[]>([])
  const [anchorsByView, setAnchorsByView] = useState<AnchorOption[]>([])
  const [deviceViews, setDeviceViews] = useState<AnchorView[]>([])
  const [defaults, setDefaults] = useState<StepDefaults>(FALLBACK_DEFAULTS)
  const [aiOpen, setAiOpen] = useState(false)
  const [aiBusy, setAiBusy] = useState(false)
  const [aiError, setAiError] = useState<string | null>(null)
  const [aiReasoning, setAiReasoning] = useState<string | null>(null)
  const [reasoningOpen, setReasoningOpen] = useState(true)
  const [check, setCheck] = useState<{ ok: boolean; issues: string[] } | null>(null)
  const [graphIssues, setGraphIssues] = useState<string[]>([])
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

  const selected = rows.find((row) => row.id === selectedId) ?? null
  // 列表模式天然是一条有序链，不存在断链问题；连线校验只在画布模式下才需要拦截
  const blockingIssues = mode === 'canvas' ? graphIssues : []

  const switchMode = () => {
    const next = nextEditorMode(mode)
    setMode(next)
    saveEditorMode(next)
    setSelectedId(null)
    // 画布卸载后不再上报校验结果，清掉旧值，避免下次进入时误拦截
    setGraphIssues([])
  }

  const runCheck = async () => {
    if (blockingIssues.length) {
      notify(`画布连接有问题：${blockingIssues.join('；')}`, 'warning')
      return
    }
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
    if (blockingIssues.length) {
      notify(`画布连接有问题：${blockingIssues.join('；')}`, 'warning')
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
      setSelectedId(null)
      setReasoningOpen(true)
      setAiOpen(false)
      // 生成结果是整条替换的线性步骤，列表模式最适合逐个核对参数
      if (mode === 'canvas') {
        setMode('list')
        saveEditorMode('list')
      }
      notify('AI 已生成工作流并保存，可在列表中逐步检查参数', 'success')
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

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader
        title={isNew ? '新建工作流' : workflowId || '工作流'}
        subtitle={mode === 'canvas' ? '画布编排：拖入节点并连线，点节点在右侧配置' : '线性步骤：动作 → 锚点 → OCR 观测'}
        actions={
          <>
            <Button variant="ghost" onClick={() => navigate('/workflows')}>
              <ArrowLeft className="h-4 w-4" />
              返回
            </Button>
            <Button variant="default" onClick={switchMode} title={mode === 'canvas' ? '切换为列表逐行填写' : '切换为画布拖拽编排'}>
              <Waypoints className="h-4 w-4" />
              {mode === 'canvas' ? '列表模式' : '画布模式'}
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

      {mode === 'canvas' ? (
        <div className="flex min-h-0 flex-1">
          <FlowCanvas rows={rows} defaults={defaults} selectedId={selectedId} onSelect={setSelectedId} onChange={setRows} onValidationChange={setGraphIssues} />
          <StepSidePanel
            row={selected}
            anchorsByView={anchorsByView}
            deviceViews={deviceViews}
            workflowId={workflowId}
            onChange={(patch) => {
              if (!selectedId) return
              setRows((prev) => prev.map((row) => (row.id === selectedId ? { ...row, ...patch } : row)))
            }}
            onClose={() => setSelectedId(null)}
          />
        </div>
      ) : (
        <StepListPanel
          rows={rows}
          defaults={defaults}
          anchorsByView={anchorsByView}
          deviceViews={deviceViews}
          workflowId={workflowId}
          selectedId={selectedId}
          onSelect={setSelectedId}
          onChange={setRows}
        />
      )}
      {blockingIssues.length ? (
        <div className="shrink-0 border-t border-danger/30 bg-danger-soft px-4 py-1.5 text-xs text-danger">
          画布连接待修复：{blockingIssues.join('；')}
        </div>
      ) : missingAnchors > 0 ? (
        <div className="shrink-0 border-t border-warning/30 bg-warning-soft px-4 py-1.5 text-xs text-warning">有 {missingAnchors} 个步骤未选择锚点，保存前请补齐。</div>
      ) : null}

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
