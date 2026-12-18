import { describe, expect, it } from 'vitest'
import { newStep, renumber, type StepDefaults, type StepRow } from '../../../lib/workflowSteps'
import { appendNode, autoLayout, flowToRows, removeNode, replaceConnection, rowsToFlow, validateGraph } from './flowModel'

const DEFAULTS: StepDefaults = { actionWait: 1, ocrTimeout: 10, ocrPoll: 0.5 }

function rows(): StepRow[] {
  return renumber([newStep('action', 0, DEFAULTS), newStep('wait', 1, DEFAULTS), newStep('action', 2, DEFAULTS)])
}

describe('画布与步骤互转', () => {
  it('铺成链再还原，顺序与字段不变', () => {
    const source = rows()
    const { nodes, edges } = rowsToFlow(source)
    expect(nodes.map((node) => node.type)).toEqual(['start', 'click', 'wait', 'click', 'end'])
    expect(edges).toHaveLength(4)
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
    expect(next.edges.some((edge) => edge.source === 'step_4' && edge.target === 'end')).toBe(true)
  })

  it('删除节点只移除节点及其端口连线，完整性留给保存校验', () => {
    const flow = rowsToFlow(rows())
    const next = removeNode(flow.nodes, flow.edges, 'step_2')
    expect(flowToRows(next.nodes, next.edges).map((row) => row.action)).toEqual(['click', 'click'])
    expect(flowToRows(next.nodes, next.edges).map((row) => row.id)).toEqual(['step_1', 'step_2'])
    expect(next.edges).toHaveLength(2)
    expect(validateGraph(next.nodes, next.edges)).toContain('存在未连接、断开的节点或环，请连接所有节点后再保存')
    expect(removeNode(next.nodes, next.edges, 'start').nodes.some((node) => node.id === 'start')).toBe(true)
  })

  it('重连端口只替换冲突连线，不自动重排或重连下游节点', () => {
    const flow = rowsToFlow(rows())
    const edges = replaceConnection(flow.edges, { source: 'step_1', target: 'step_3' })
    expect(edges).toContainEqual(expect.objectContaining({ source: 'step_1', target: 'step_3' }))
    expect(edges.some((edge) => edge.source === 'step_1' && edge.target === 'step_2')).toBe(false)
    expect(edges.some((edge) => edge.source === 'step_2' && edge.target === 'step_3')).toBe(false)
    expect(edges.some((edge) => edge.source === 'step_3' && edge.target === 'end')).toBe(true)
    expect(validateGraph(flow.nodes, edges)).not.toHaveLength(0)
  })

  it('只在开始到结束的单链完整时校验通过', () => {
    const flow = rowsToFlow(rows())
    expect(validateGraph(flow.nodes, flow.edges)).toEqual([])
    const disconnected = flow.edges.filter((edge) => !(edge.source === 'step_2' && edge.target === 'step_3'))
    expect(validateGraph(flow.nodes, disconnected)).not.toHaveLength(0)
  })

  it('开始与结束节点可拖动但不可删除', () => {
    const { nodes } = rowsToFlow(rows())
    const start = nodes.find((node) => node.id === 'start')
    const end = nodes.find((node) => node.id === 'end')
    expect(start?.deletable).toBe(false)
    expect(end?.deletable).toBe(false)
    expect(start?.draggable).not.toBe(false)
    expect(end?.draggable).not.toBe(false)
  })

  it('自动布局按顺序从左到右对齐', () => {
    const flow = rowsToFlow(rows())
    const moved = flow.nodes.map((node) => ({ ...node, position: { x: 5, y: 9 } }))
    const laid = autoLayout(moved, flow.edges)
    expect(laid.map((node) => node.position.x)).toEqual([0, 320, 640, 960, 1280])
    expect(laid.every((node) => node.position.y === 80)).toBe(true)
  })
})
