import { useCallback, useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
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
      <div className="grid min-h-0 flex-1 grid-cols-[300px_minmax(0,1fr)_420px] grid-rows-[minmax(0,1fr)] gap-4">
        <div className="flex min-h-0 flex-col gap-4">
          <NewRunCard workflows={workflows} onStart={select} />
          <SessionList sessions={sessions} activeId={currentId} onSelect={select} />
        </div>
        <div className="flex min-h-0 flex-col gap-3 overflow-y-auto pr-1">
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
              <ConfirmCard session={session} pending={confirmations} details={details} />
              <StepTimeline session={session} details={details} />
            </>
          ) : (
            <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed border-border-strong py-16 text-center text-sm text-fg-muted">
              选择左侧工作流开始一次运行
            </div>
          )}
        </div>
        <div className="h-full min-h-0">
          <RunLog entries={activeLogs} onClear={() => currentId && clearLogs(currentId)} />
        </div>
      </div>
    </div>
  )
}
