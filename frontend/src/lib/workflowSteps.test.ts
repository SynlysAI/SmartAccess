import { describe, expect, it } from 'vitest'
import { changeAction, contractFromRows, insertRow, moveRow, newStep, removeRow, renumber, rowsFromContract, summaryOf } from './workflowSteps'

const defaults = { actionWait: 1, ocrTimeout: 10, ocrPoll: 0.5 }

describe('steps', () => {
  it('renumbers, creates and moves', () => {
    const rows = renumber([newStep('action', 0, defaults), newStep('wait', 1, defaults)])
    expect(rows.map((r) => r.id)).toEqual(['step_1', 'step_2'])
    expect(rows[1]).toMatchObject({ action: 'wait', viewId: 'main', anchorId: null, waitSeconds: 1 })
    const moved = moveRow(rows, 1, 0)
    expect(moved.map((r) => r.action)).toEqual(['wait', 'click'])
    expect(moved.map((r) => r.id)).toEqual(['step_1', 'step_2'])
  })

  it('inserts at a position and clamps out-of-range positions to the end', () => {
    const rows = renumber([newStep('action', 0, defaults), newStep('action', 1, defaults)])
    const middle = insertRow(rows, newStep('wait', 0, defaults), 1)
    expect(middle.index).toBe(1)
    expect(middle.rows.map((r) => r.action)).toEqual(['click', 'wait', 'click'])
    expect(middle.rows.map((r) => r.id)).toEqual(['step_1', 'step_2', 'step_3'])
    const end = insertRow(rows, newStep('wait', 0, defaults), 99)
    expect(end.index).toBe(2)
    expect(end.rows.map((r) => r.action)).toEqual(['click', 'click', 'wait'])
  })

  it('removes a row and renumbers, ignoring invalid indexes', () => {
    const rows = renumber([newStep('action', 0, defaults), newStep('wait', 1, defaults), newStep('action', 2, defaults)])
    const next = removeRow(rows, 1)
    expect(next.map((r) => r.action)).toEqual(['click', 'click'])
    expect(next.map((r) => r.id)).toEqual(['step_1', 'step_2'])
    expect(removeRow(rows, 5)).toBe(rows)
  })

  it('changeAction resets ocr fields and restores defaults when switching back', () => {
    let row = changeAction(newStep('action', 0, defaults), 'ocr', defaults)
    expect(row).toMatchObject({ matchMode: 'not_empty', timeoutSeconds: 10, pollIntervalSeconds: 0.5 })
    row = { ...row, expectedText: '完成' }
    row = changeAction(row, 'click', defaults)
    expect(row).toMatchObject({ matchMode: 'none', expectedText: '', timeoutSeconds: null, pollIntervalSeconds: null, waitSeconds: 1 })
    row = changeAction(row, 'ocr', defaults)
    expect(row).toMatchObject({ matchMode: 'not_empty', timeoutSeconds: 10, expectedText: '' })
    expect(changeAction({ ...row, viewId: 'view_1', anchorId: 'a' }, 'wait', defaults)).toMatchObject({ viewId: 'main', anchorId: null, waitSeconds: 1 })
  })

  it('summarizes a row using camel-case fields', () => {
    const row = { ...newStep('action', 0, defaults), action: 'ocr' as const, matchMode: 'contains', expectedText: '完成', timeoutSeconds: 10, pollIntervalSeconds: 0.5 }
    expect(summaryOf(row)).toBe('包含：完成；超时 10s；间隔 0.5s')
  })

  it('round-trips contract', () => {
    const contract = {
      metadata: { workflow_id: 'wf', anchor_profile: 'dev', author: 'me', lifecycle_state: 'Draft' },
      steps: [
        { id: 'step_1', action: 'type', anchor_id: 'in', value: '{input}', view_id: 'main' },
        { id: 'step_2', action: 'type', anchor_id: 'in', input_mode: 'incrementing', increment_rule: { pattern: '{counter}' }, view_id: 'main' },
        { id: 'step_3', action: 'ocr', anchor_id: 'btn', expected_text: ['a', 'b'], match_mode: 'contains', timeout_seconds: 5, view_id: 'main' },
        { id: 'step_4', action: 'wait', wait_seconds: 2 },
      ],
    }
    const rows = rowsFromContract(contract as never)
    expect(rows[2]?.expectedText).toBe('a | b')
    const built = contractFromRows(contract.metadata as never, rows) as { steps: Array<Record<string, unknown>> }
    expect(built.steps[2]).toMatchObject({ expected_candidates: ['a', 'b'], match_mode: 'contains', timeout_seconds: 5 })
    expect(built.steps[1]).toMatchObject({ input_mode: 'incrementing', increment_rule: { pattern: '{counter}' } })
    expect(built.steps[3]).toMatchObject({ action: 'wait', wait_seconds: 2 })
    expect(built.steps[3]).not.toHaveProperty('anchor_id')
    expect(built.steps[0]).not.toHaveProperty('match_mode')
  })
})
