import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { PendingConfirmation, RunSession } from '../types/api'
import { useRunsStore } from './runs'

const pending = (sessionId: string, stepId: string): PendingConfirmation => ({
  session_id: sessionId,
  step_id: stepId,
  reason: '请确认',
  incident_type: null,
  requested_at: '2026-12-17T00:00:00+00:00',
})

const session = (id: string): RunSession => ({
  session_id: id,
  workflow_id: 'wf',
  workflow_name: 'wf',
  device_id: 'd',
  author: 'a',
  template_id: null,
  template_version: null,
  status: 'running',
  steps: [
    { step_id: 's1', action: 'click', status: 'pending' },
    { step_id: 's2', action: 'ocr', status: 'pending' },
  ],
  emitted_events: [],
  trigger_source: 'local',
})

describe('useRunsStore', () => {
  beforeEach(() => {
    useRunsStore.setState({
      sessions: [],
      activeSessionId: null,
      logs: {},
      confirmations: [],
      startedAt: {},
      endedAt: {},
      stepDetails: {},
    })
  })

  it('tracks confirmation pending/resolved pushed after the snapshot', () => {
    const store = useRunsStore.getState()
    store.applyConfirmation(pending('run_1', 's1'), 'pending')
    expect(useRunsStore.getState().confirmations.map((item) => item.step_id)).toEqual(['s1'])
    store.applyConfirmation(pending('run_1', 's1'), 'resolved')
    expect(useRunsStore.getState().confirmations).toEqual([])
  })

  it('deduplicates the same pending confirmation', () => {
    const store = useRunsStore.getState()
    store.applyConfirmation(pending('run_1', 's1'), 'pending')
    store.applyConfirmation(pending('run_1', 's1'), 'pending')
    expect(useRunsStore.getState().confirmations).toHaveLength(1)
  })

  it('refreshes sessions when an event names an unknown session', () => {
    const refresh = vi.fn()
    useRunsStore.setState({ refreshSessions: refresh })
    useRunsStore.getState().applyEvent({ name: 'run.created', session_id: 'run_new', payload: {}, timestamp: null })
    expect(refresh).toHaveBeenCalledTimes(1)
  })

  it('updates known session and step status from events without refetching', () => {
    const refresh = vi.fn()
    useRunsStore.setState({ sessions: [session('run_1')], refreshSessions: refresh })
    useRunsStore.getState().applyEvent({
      name: 'run.step.started',
      session_id: 'run_1',
      payload: { step_id: 's1', action: 'click' },
      timestamp: '2026-12-17T00:00:01+00:00',
    })
    const state = useRunsStore.getState()
    expect(state.sessions[0]?.status).toBe('running')
    expect(state.sessions[0]?.steps[0]?.status).toBe('running')
    expect(state.activeSessionId).toBe('run_1')
    expect(state.logs.run_1).toHaveLength(1)
    expect(refresh).not.toHaveBeenCalled()
  })
})
