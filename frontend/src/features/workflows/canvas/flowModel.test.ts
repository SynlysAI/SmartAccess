import { describe, expect, it } from 'vitest'
import { newStep, renumber, type StepDefaults, type StepRow } from '../../../lib/workflowSteps'
import { appendNode, autoLayout, flowToRows, removeNode, rowsToFlow } from './flowModel'

const DEFAULTS: StepDefaults = { actionWait: 1, ocrTimeout: 10, ocrPoll: 0.5 }

function rows(): StepRow[] {
  return renumber([newStep('action', 0, DEFAULTS), newStep('wait', 1, DEFAULTS), newStep('action', 2, DEFAULTS)])
}

describe('画布与步骤互转', () => {
  it('铺成链再还原，顺序与字段不变', () => {
    const source = rows()
    const { nodes, edges } = rowsToFlow(source)
    expect(edges).toHaveLength(2)
    const back = flowToRows(nodes, edges)
    expect(back.map((row) => row.action)).toEqual(['click', 'wait', 'click'])
    expect(back.map((row) => row.id)).toEqual(['step_1', 'step_2', 'step_3'])
  })

  it('追加节点接到链路末尾', () => {
    const flow = rowsToFlow(rows())
    const next = appendNode(flow.nodes, flow.edges, 'ocr', DEFAULTS)
    const back = flowToRows(next.nodes, next.edges)
    expect(back.map((row) => row.action)).toEqual(['click', 'wait', 'click', 'ocr'])
    expect(back[3]?.matchMode).toBe('not_empty')
    expect(next.edges.some((edge) => edge.target === 'step_4')).toBe(true)
  })

  it('删除中间节点后前后自动接上', () => {
    const flow = rowsToFlow(rows())
    const next = removeNode(flow.nodes, flow.edges, 'step_2')
    expect(flowToRows(next.nodes, next.edges).map((row) => row.id)).toEqual(['step_1', 'step_2'])
    expect(next.edges).toHaveLength(1)
  })

  it('自动布局按顺序从左到右对齐', () => {
    const flow = rowsToFlow(rows())
    const moved = flow.nodes.map((node) => ({ ...node, position: { x: 5, y: 9 } }))
    const laid = autoLayout(moved, flow.edges)
    expect(laid.map((node) => node.position.x)).toEqual([0, 300, 600])
    expect(laid.every((node) => node.position.y === 80)).toBe(true)
  })
})
