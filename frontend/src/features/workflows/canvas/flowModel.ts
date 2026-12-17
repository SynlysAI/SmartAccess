import type { Edge, Node } from '@xyflow/react'
import { changeAction, renumber, type StepAction, type StepDefaults, type StepRow } from '../../../lib/workflowSteps'

/** 画布布局：相邻节点间距（按 220px 卡片宽度留出连线空隙）与所在纵坐标。 */
export const LAYOUT_GAP = 320
export const LAYOUT_Y = 80
export const START_ID = 'start'
export const END_ID = 'end'

export type FlowNodeData = StepRow & { seq: number } & Record<string, unknown>
export type FlowNode = Node<FlowNodeData, StepAction | 'start' | 'end'>

const terminal = (id: string, x: number): FlowNode => ({ id, type: id as 'start' | 'end', position: { x, y: LAYOUT_Y }, data: {} as FlowNodeData, deletable: false })

const isAction = (node: FlowNode): boolean => node.type !== START_ID && node.type !== END_ID

/** 步骤行铺成一条链，首尾固定为不可删除的开始与结束节点。 */
export function rowsToFlow(rows: StepRow[]): { nodes: FlowNode[]; edges: Edge[] } {
  const actions: FlowNode[] = rows.map((row, index) => ({
    id: row.id || `step_${index + 1}`,
    type: row.action as StepAction,
    position: { x: (index + 1) * LAYOUT_GAP, y: LAYOUT_Y },
    data: { ...row, seq: index + 1 },
  }))
  const nodes = [terminal(START_ID, 0), ...actions, terminal(END_ID, (actions.length + 1) * LAYOUT_GAP)]
  const edges: Edge[] = nodes.slice(1).map((node, index) => ({
    id: `e-${nodes[index]?.id}-${node.id}`,
    source: nodes[index]?.id ?? '',
    target: node.id,
  }))
  return { nodes, edges }
}

/** 画布按连线顺序还原成步骤行，开始与结束节点不计入步骤。 */
export function flowToRows(nodes: FlowNode[], edges: Edge[]): StepRow[] {
  const actions = nodes.filter(isAction)
  const byId = new Map(actions.map((node) => [node.id, node]))
  const incoming = new Map<string, string>()
  const outgoing = new Map<string, string>()
  edges.forEach((edge) => {
    if (byId.has(edge.source) && byId.has(edge.target)) {
      outgoing.set(edge.source, edge.target)
      incoming.set(edge.target, edge.source)
    }
  })
  const ordered: FlowNode[] = []
  const seen = new Set<string>()
  let current = actions.find((node) => !incoming.has(node.id))
  while (current && !seen.has(current.id)) {
    seen.add(current.id)
    ordered.push(current)
    const nextId = outgoing.get(current.id)
    current = nextId ? byId.get(nextId) : undefined
  }
  actions.filter((node) => !seen.has(node.id)).forEach((node) => ordered.push(node))
  return renumber(ordered.map(({ data }) => ({ ...data })))
}

/** 在结束节点之前追加一个动作节点，结束节点右移让位。 */
export function appendNode(nodes: FlowNode[], edges: Edge[], action: StepAction, defaults: StepDefaults): { nodes: FlowNode[]; edges: Edge[] } {
  const rows = flowToRows(nodes, edges)
  const row = changeAction({ ...rows[0], id: '', action: 'click' } as StepRow, action, defaults)
  const id = `step_${rows.length + 1}`
  const end = nodes.find((node) => node.id === END_ID)
  const incoming = edges.find((edge) => edge.target === END_ID)
  const node: FlowNode = {
    id,
    type: action,
    position: { x: (end?.position.x ?? LAYOUT_GAP) , y: LAYOUT_Y },
    data: { ...row, id, seq: rows.length + 1 },
  }
  const rest = edges.filter((edge) => edge.target !== END_ID)
  const previous = incoming?.source ?? START_ID
  return {
    nodes: [...nodes.map((item) => (item.id === END_ID ? { ...item, position: { x: item.position.x + LAYOUT_GAP, y: LAYOUT_Y } } : item)), node],
    edges: [...rest, { id: `e-${previous}-${id}`, source: previous, target: id }, { id: `e-${id}-${END_ID}`, source: id, target: END_ID }],
  }
}

/** 删除一个动作节点并接回前后；开始与结束节点不可删除。 */
export function removeNode(nodes: FlowNode[], edges: Edge[], nodeId: string): { nodes: FlowNode[]; edges: Edge[] } {
  if (nodeId === START_ID || nodeId === END_ID) return { nodes, edges }
  const incoming = edges.find((edge) => edge.target === nodeId)
  const outgoing = edges.find((edge) => edge.source === nodeId)
  const rest = edges.filter((edge) => edge.source !== nodeId && edge.target !== nodeId)
  const bridge = incoming && outgoing ? [{ id: `e-${incoming.source}-${outgoing.target}`, source: incoming.source, target: outgoing.target }] : []
  return { nodes: nodes.filter((node) => node.id !== nodeId), edges: [...rest, ...bridge] }
}

/** 按连线顺序从左到右重新排布，开始在最左、结束在最右。 */
export function autoLayout(nodes: FlowNode[], edges: Edge[]): FlowNode[] {
  const order = [START_ID, ...flowToRows(nodes, edges).map((row) => row.id), END_ID]
  const xOf = new Map(order.map((id, index) => [id, index * LAYOUT_GAP]))
  return nodes.map((node) => (xOf.has(node.id) ? { ...node, position: { x: xOf.get(node.id) ?? 0, y: LAYOUT_Y } } : node))
}
