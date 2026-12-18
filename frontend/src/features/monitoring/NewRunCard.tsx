import { useEffect, useState } from 'react'
import { Play } from 'lucide-react'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Select } from '../../components/ui/fields'
import { api } from '../../lib/api'
import { useRunsStore } from '../../stores/runs'
import { useUiStore } from '../../stores/ui'
import type { InputField, RunSummary, WorkflowSummary } from '../../types/api'
import { RuntimeInputDialog } from './RuntimeInputDialog'

/** 左栏「新建运行」：选工作流、看绑定设备摘要、开始。 */
export function NewRunCard({ workflows, onStart }: { workflows: WorkflowSummary[]; onStart: (sessionId: string) => void }) {
  const notify = useUiStore((state) => state.notify)
  const refreshSessions = useRunsStore((state) => state.refreshSessions)
  const [workflowId, setWorkflowId] = useState('')
  const [summary, setSummary] = useState<RunSummary | null>(null)
  const [fields, setFields] = useState<InputField[] | null>(null)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    if (!workflowId) {
      setSummary(null)
      return
    }
    api
      .get<RunSummary>(`/api/workflows/${encodeURIComponent(workflowId)}/run-summary`)
      .then(setSummary)
      .catch(() => setSummary(null))
  }, [workflowId])

  const launch = async (runtimeInputs: Record<string, string>) => {
    try {
      const session = await api.post<{ session_id: string }>('/api/runs', {
        workflow_id: workflowId,
        runtime_inputs: runtimeInputs,
      })
      // 先把新会话拉进列表，监控页才能立刻显示状态头、时间线与确认卡
      await refreshSessions()
      onStart(session.session_id)
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const start = async () => {
    if (!workflowId) return
    setPending(true)
    try {
      const inputFields = await api.get<InputField[]>(`/api/workflows/${encodeURIComponent(workflowId)}/input-fields`)
      if (inputFields.length) {
        setFields(inputFields)
        return
      }
      await launch({})
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="border-b border-border p-4">
      <div className="mb-2 text-xs font-medium text-fg-subtle">新建运行</div>
      <Select value={workflowId} onChange={(event) => setWorkflowId(event.target.value)}>
        <option value="">选择工作流</option>
        {workflows.map((workflow) => (
          <option key={workflow.workflow_id} value={workflow.workflow_id}>
            {workflow.workflow_id}
          </option>
        ))}
      </Select>
      {summary ? (
        <dl className="mt-3 space-y-1.5 text-xs leading-relaxed">
          <div className="flex items-center justify-between gap-2">
            <dt className="text-fg-subtle">设备</dt>
            <dd>
              <Badge tone={summary.device_found ? 'success' : 'warning'}>{summary.device_found ? '已绑定' : '未找到'}</Badge>
            </dd>
          </div>
          <div className="flex items-start justify-between gap-2">
            <dt className="shrink-0 text-fg-subtle">窗口</dt>
            <dd className="truncate text-right text-fg-muted" title={summary.title_contains ?? ''}>
              {summary.title_contains ?? '-'}
            </dd>
          </div>
          <div className="flex items-start justify-between gap-2">
            <dt className="shrink-0 text-fg-subtle">锚点</dt>
            <dd className="text-right text-fg-muted">
              {summary.anchor_count} 个 · OCR {summary.ocr_anchor_count} 个
            </dd>
          </div>
          <div className="flex items-start justify-between gap-2">
            <dt className="shrink-0 text-fg-subtle">模板</dt>
            <dd className="truncate text-right text-fg-muted">{summary.template_label}</dd>
          </div>
        </dl>
      ) : null}
      <Button variant="primary" className="mt-3 w-full" disabled={!workflowId || pending} onClick={() => void start()}>
        <Play className="h-4 w-4" />
        {pending ? '启动中' : '开始运行'}
      </Button>
      <RuntimeInputDialog
        fields={fields ?? []}
        open={fields !== null}
        onCancel={() => setFields(null)}
        onStart={(values) => {
          setFields(null)
          void launch(values)
        }}
      />
    </div>
  )
}
