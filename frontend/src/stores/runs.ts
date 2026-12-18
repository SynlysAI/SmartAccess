import { create } from 'zustand'
import { api } from '../lib/api'
import { formatLog, TERMINAL_STATUSES, type LogEntry } from '../lib/format'
import type { PendingConfirmation, RunSession, RuntimeEvent, RuntimeStatus } from '../types/api'

const MAX_LOGS_PER_SESSION = 500

const STEP_STATUS_BY_EVENT: Record<string, string> = {
  'run.step.started': 'running',
  'run.step.succeeded': 'succeeded',
  'run.step.failed': 'failed',
  'run.blocked': 'blocked',
}
const SESSION_STATUS_BY_EVENT: Record<string, string> = {
  'run.created': 'created',
  'run.ready': 'ready',
  'run.started': 'running',
  'run.blocked': 'blocked',
  'run.recovered': 'running',
  'run.stopping': 'stopping',
  'run.completed': 'completed',
  'run.failed': 'failed',
  'run.cancelled': 'cancelled',
}

/** 会改变概览统计（最近运行、异常、模板与补传数字）的事件 */
const OVERVIEW_EVENTS = new Set([
  'run.completed',
  'run.failed',
  'run.cancelled',
  'run.blocked',
  'workflow.standardized',
  'template.published',
  'platform.sync.failed',
])

export interface StepDetail {
  precheck?: Record<string, unknown>
  precheckName?: string
  observed?: Record<string, unknown>
  blocked?: Record<string, unknown>
  error?: string
}

interface RunsState {
  sessions: RunSession[]
  activeSessionId: string | null
  logs: Record<string, LogEntry[]>
  confirmations: PendingConfirmation[]
  startedAt: Record<string, string>
  endedAt: Record<string, string>
  stepDetails: Record<string, Record<string, StepDetail>>
  /** 运行结束、模板发布、同步失败时递增，运行概览据此刷新统计数字 */
  overviewVersion: number
  applySnapshot: (sessions: RunSession[], confirmations: PendingConfirmation[], status: RuntimeStatus | null) => void
  applyConfirmation: (request: PendingConfirmation, kind: 'pending' | 'resolved') => void
  applyEvent: (event: RuntimeEvent) => void
  setActiveSession: (sessionId: string | null) => void
  clearLogs: (sessionId: string) => void
  refreshSessions: () => Promise<void>
}

function withStatus(session: RunSession, status: string): RunSession {
  return status ? { ...session, status } : session
}

export const useRunsStore = create<RunsState>((set, get) => ({
  sessions: [],
  activeSessionId: null,
  logs: {},
  confirmations: [],
  startedAt: {},
  endedAt: {},
  stepDetails: {},
  overviewVersion: 0,
  applySnapshot: (sessions, confirmations) => set({ sessions, confirmations }),
  applyConfirmation: (request, kind) =>
    set((state) => {
      const exists = state.confirmations.some(
        (item) => item.session_id === request.session_id && item.step_id === request.step_id,
      )
      if (kind === 'pending') {
        return { confirmations: exists ? state.confirmations : [...state.confirmations, request] }
      }
      return {
        confirmations: state.confirmations.filter(
          (item) => !(item.session_id === request.session_id && item.step_id === request.step_id),
        ),
      }
    }),
  applyEvent: (event) => {
    const sessionId = event.session_id
    const overviewChanged = OVERVIEW_EVENTS.has(event.name)
    if (!sessionId) {
      if (event.name === 'platform.sync.failed') {
        set((state) => ({
          logs: { ...state.logs, global: [...(state.logs.global ?? []), formatLog(event)].slice(-MAX_LOGS_PER_SESSION) },
          overviewVersion: overviewChanged ? state.overviewVersion + 1 : state.overviewVersion,
        }))
      }
      return
    }
    const stepId = event.payload.step_id as string | undefined
    const known = get().sessions.some((session) => session.session_id === sessionId)
    set((state) => {
      const entry = formatLog(event)
      const logs = {
        ...state.logs,
        [sessionId]: [...(state.logs[sessionId] ?? []), entry].slice(-MAX_LOGS_PER_SESSION),
      }
      const startedAt =
        event.name === 'run.started' && event.timestamp ? { ...state.startedAt, [sessionId]: event.timestamp } : state.startedAt
      const sessionStatus = SESSION_STATUS_BY_EVENT[event.name]
      const stepStatus = STEP_STATUS_BY_EVENT[event.name]
      const sessions = state.sessions.map((session) => {
        if (session.session_id !== sessionId) return session
        let next = sessionStatus ? withStatus(session, sessionStatus) : session
        if (stepStatus && stepId) {
          next = { ...next, steps: next.steps.map((step) => (step.step_id === stepId ? { ...step, status: stepStatus } : step)) }
        }
        return next
      })
      let details = state.stepDetails[sessionId] ?? {}
      if (stepId && event.name.startsWith('run.step.precheck.')) {
        details = { ...details, [stepId]: { ...details[stepId], precheck: event.payload, precheckName: event.name } }
      }
      if (stepId && event.name === 'run.step.observed') {
        details = { ...details, [stepId]: { ...details[stepId], observed: event.payload } }
      }
      if (stepId && event.name === 'run.blocked') {
        details = { ...details, [stepId]: { ...details[stepId], blocked: event.payload } }
      }
      if (stepId && (event.name === 'run.step.failed' || event.name === 'run.failed')) {
        const message = event.payload.detail ?? event.payload.error
        details = { ...details, [stepId]: { ...details[stepId], error: String(message ?? '') } }
      }
      const terminal = TERMINAL_STATUSES.has(SESSION_STATUS_BY_EVENT[event.name] ?? '') && event.timestamp
      const endedAt = terminal ? { ...state.endedAt, [sessionId]: event.timestamp as string } : state.endedAt
      const confirmations =
        event.name === 'run.recovered'
          ? state.confirmations.filter((item) => !(item.session_id === sessionId && item.step_id === stepId))
          : state.confirmations
      return {
        activeSessionId: sessionId,
        sessions,
        logs,
        startedAt,
        endedAt,
        stepDetails: { ...state.stepDetails, [sessionId]: details },
        confirmations,
        overviewVersion: overviewChanged ? state.overviewVersion + 1 : state.overviewVersion,
      }
    })
    // 新会话（本地新建或云端下发）在终态前不会出现在列表里：首次看到其事件时拉一次列表
    if (!known && event.name === 'run.created') void get().refreshSessions()
    if (TERMINAL_STATUSES.has(SESSION_STATUS_BY_EVENT[event.name] ?? '')) void get().refreshSessions()
  },
  setActiveSession: (sessionId) => set({ activeSessionId: sessionId }),
  clearLogs: (sessionId) => set((state) => ({ logs: { ...state.logs, [sessionId]: [] } })),
  refreshSessions: async () => {
    const sessions = await api.get<RunSession[]>('/api/runs?limit=50').catch(() => null)
    if (sessions) set({ sessions })
  },
}))
