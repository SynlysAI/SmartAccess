import { useEffect, useState } from 'react'
import { Play } from 'lucide-react'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card, CardHeader } from '../../components/ui/Card'
import { Select } from '../../components/ui/fields'
import { api } from '../../lib/api'
import { useRunsStore } from '../../stores/runs'
import { useUiStore } from '../../stores/ui'
import type { InputField, RunSummary, WorkflowSummary } from '../../types/api'
import { RuntimeInputDialog } from './RuntimeInputDialog'

/** 左栏「新建运行」卡：选工作流、看绑定设备摘要、开始。 */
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
    <Card>
      <CardHeader title="新建运行" />
      <div className="space-y-3 p-3">
        <Select value={workflowId} onChange={(event) => setWorkflowId(event.target.value)}>
          <option value="">选择工作流</option>
          {workflows.map((workflow) => (
            <option key={workflow.workflow_id} value={workflow.workflow_id}>
              {workflow.workflow_id}（{workflow.step_count} 步）
            </option>
          ))}
        </Select>
        {summary ? (
          <div className="rounded-md border border-border bg-subtle/60 p-2.5 text-xs leading-relaxed">
            <div className="mb-1 flex items-center justify-between">
              <span className="font-medium text-fg">{summary.workflow_id}</span>
              <Badge tone={summary.device_found ? 'success' : 'warning'}>{summary.device_found ? '设备已绑定' : '设备未找到'}</Badge>
            </div>
            <div className="text-fg-muted">模板：{summary.template_label} · 状态：{summary.lifecycle_state}</div>
            <div className="text-fg-muted">设备：{summary.anchor_profile} · 窗口：{summary.title_contains ?? '-'}</div>
            <div className="text-fg-muted">
              锚点 {summary.anchor_count} 个（OCR {summary.ocr_anchor_count} 个）· 动作：{summary.actions.join('、') || '-'}
            </div>
          </div>
        ) : null}
        <Button variant="primary" className="w-full" disabled={!workflowId || pending} onClick={() => void start()}>
          <Play className="h-4 w-4" />
          {pending ? '启动中' : '开始'}
        </Button>
      </div>
      <RuntimeInputDialog
        fields={fields ?? []}
        open={fields !== null}
        onCancel={() => setFields(null)}
        onStart={(values) => {
          setFields(null)
          void launch(values)
        }}
      />
    </Card>
  )
}
