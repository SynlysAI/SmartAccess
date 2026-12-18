import { useCallback, useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { PlayCircle } from 'lucide-react'
import { PageHeader } from '../../components/layout/PageHeader'
import { api } from '../../lib/api'
import { ACTIVE_STATUSES } from '../../lib/format'
import { useRunsStore } from '../../stores/runs'
import { useUiStore } from '../../stores/ui'
import type { WorkflowSummary } from '../../types/api'
import { ConfirmCard } from './ConfirmCard'
import { NewRunCard } from './NewRunCard'
import { RunLog } from './RunLog'
import { SessionHeader } from './SessionHeader'
import { SessionList } from './SessionList'
import { StepTimeline } from './StepTimeline'
import { useWorkflowDefinitions } from './useWorkflowDefinitions'

/** 运行监控：左栏新建运行与会话列表，中栏当前会话，右栏实时日志。 */
export function MonitoringPage() {
  const navigate = useNavigate()
  const params = useParams<{ session: string }>()
  const sessions = useRunsStore((state) => state.sessions)
  const activeSessionId = useRunsStore((state) => state.activeSessionId)
  const setActiveSession = useRunsStore((state) => state.setActiveSession)
  const refreshSessions = useRunsStore((state) => state.refreshSessions)
  const logs = useRunsStore((state) => state.logs)
  const clearLogs = useRunsStore((state) => state.clearLogs)
  const confirmations = useRunsStore((state) => state.confirmations)
  const startedAt = useRunsStore((state) => state.startedAt)
  const endedAt = useRunsStore((state) => state.endedAt)
  const stepDetails = useRunsStore((state) => state.stepDetails)
  const notify = useUiStore((state) => state.notify)
  const [workflows, setWorkflows] = useState<WorkflowSummary[]>([])
  const [stopping, setStopping] = useState(false)

  useEffect(() => {
    api
      .get<WorkflowSummary[]>('/api/workflows')
      .then(setWorkflows)
      .catch((error) => notify(error instanceof Error ? error.message : String(error), 'danger'))
    void refreshSessions()
  }, [notify, refreshSessions])

  const currentId = params.session ?? activeSessionId ?? sessions[0]?.session_id ?? null
  const session = sessions.find((item) => item.session_id === currentId) ?? null
  const live = session ? ACTIVE_STATUSES.has(session.status) : false
  const definitions = useWorkflowDefinitions(session?.workflow_id)

  const select = useCallback(
    (sessionId: string) => {
      setActiveSession(sessionId)
      navigate(`/monitoring/${sessionId}`)
    },
    [navigate, setActiveSession],
  )

  const stop = async () => {
    if (!currentId) return
    setStopping(true)
    try {
      await api.post(`/api/runs/${encodeURIComponent(currentId)}/stop`, { reason: '用户请求停止' })
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    } finally {
      setStopping(false)
    }
  }

  const activeLogs = currentId ? (logs[currentId] ?? []) : []
  const details = currentId ? (stepDetails[currentId] ?? {}) : {}

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader title="运行监控" subtitle="选择工作流开始运行，查看步骤时间线、OCR 观测与实时日志" />
      <div className="grid min-h-0 flex-1 grid-cols-[280px_minmax(0,1fr)_400px] grid-rows-[minmax(0,1fr)]">
        <aside className="flex min-h-0 flex-col border-r border-border bg-bg">
          <NewRunCard workflows={workflows} onStart={select} />
          <SessionList sessions={sessions} activeId={currentId} onSelect={select} />
        </aside>
        <section className="flex min-h-0 flex-col bg-surface">
          {session ? (
            <>
              <SessionHeader
                session={session}
                startedAt={(currentId && startedAt[currentId]) || null}
                endedAt={(currentId && endedAt[currentId]) || null}
                onStop={() => void stop()}
                stopping={stopping}
                key={live ? 'live' : 'done'}
              />
              <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
                <ConfirmCard session={session} pending={confirmations} details={details} />
                <StepTimeline session={session} details={details} definitions={definitions} />
              </div>
            </>
          ) : (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 text-fg-subtle">
              <PlayCircle className="h-8 w-8" strokeWidth={1.5} />
              <div className="text-sm">在左侧选择工作流，开始一次运行</div>
            </div>
          )}
        </section>
        <aside className="min-h-0 border-l border-border">
          <RunLog entries={activeLogs} definitions={definitions} onClear={() => currentId && clearLogs(currentId)} />
        </aside>
      </div>
    </div>
  )
}
