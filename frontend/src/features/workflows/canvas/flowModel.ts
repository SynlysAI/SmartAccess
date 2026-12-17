import type { Edge, Node, XYPosition } from '@xyflow/react'
import { changeAction, newStep, renumber, type StepAction, type StepDefaults, type StepRow } from '../../../lib/workflowSteps'

/** 画布布局：相邻节点间距（按 220px 卡片宽度留出连线空隙）与所在纵坐标。 */
export const LAYOUT_GAP = 320
export const LAYOUT_Y = 80
export const START_ID = 'start'
export const END_ID = 'end'

export type FlowNodeData = StepRow & { seq: number } & Record<string, unknown>
export type FlowNode = Node<FlowNodeData, StepAction | 'start' | 'end'>

const terminal = (id: typeof START_ID | typeof END_ID, x: number): FlowNode => ({ id, type: id, position: { x, y: LAYOUT_Y }, data: {} as FlowNodeData, deletable: false, draggable: false })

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

export interface GraphConnection {
  source: string
  target: string
}

/** 建立连线前只断开源端已有出线和目标端已有入线，不自动补接其余节点。 */
export function replaceConnection(edges: Edge[], connection: GraphConnection): Edge[] {
  const kept = edges.filter((edge) => edge.source !== connection.source && edge.target !== connection.target)
  if (kept.some((edge) => edge.source === connection.source && edge.target === connection.target)) return kept
  return [...kept, { id: `e-${connection.source}-${connection.target}`, ...connection }]
}

/** 保存前校验开始/结束、端口唯一连接及所有动作是否处于同一条完整链路。 */
export function validateGraph(nodes: FlowNode[], edges: Edge[]): string[] {
  const actions = nodes.filter(isAction)
  const allIds = new Set(nodes.map((node) => node.id))
  const outgoing = new Map<string, string[]>()
  const incoming = new Map<string, string[]>()
  for (const edge of edges) {
    if (!allIds.has(edge.source) || !allIds.has(edge.target)) continue
    outgoing.set(edge.source, [...(outgoing.get(edge.source) ?? []), edge.target])
    incoming.set(edge.target, [...(incoming.get(edge.target) ?? []), edge.source])
  }

  const issues: string[] = []
  if (incoming.has(START_ID)) issues.push('开始节点不能有入线')
  if (outgoing.has(END_ID)) issues.push('结束节点不能有出线')
  if ((outgoing.get(START_ID)?.length ?? 0) !== 1) issues.push('开始节点必须连接一条出线')
  if ((incoming.get(END_ID)?.length ?? 0) !== 1) issues.push('结束节点必须连接一条入线')
  for (const node of actions) {
    if ((incoming.get(node.id)?.length ?? 0) !== 1) issues.push(`节点「${node.data.seq}」必须有且只有一条入线`)
    if ((outgoing.get(node.id)?.length ?? 0) !== 1) issues.push(`节点「${node.data.seq}」必须有且只有一条出线`)
  }

  const visited = new Set<string>()
  let current = START_ID
  while (!visited.has(current)) {
    visited.add(current)
    const next = outgoing.get(current)
    if (!next || next.length !== 1) break
    current = next[0] ?? ''
    if (current === END_ID) {
      visited.add(current)
      break
    }
  }
  if (current !== END_ID || visited.size !== nodes.length) issues.push('存在未连接、断开的节点或环，请连接所有节点后再保存')
  return [...new Set(issues)]
}

/** 画布按连线顺序还原成步骤行，开始与结束节点不计入步骤。 */
export function orderedActionNodes(nodes: FlowNode[], edges: Edge[]): FlowNode[] {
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
  return ordered
}

/** 连线顺序转成后端的线性步骤，不携带画布坐标或序号。 */
export function flowToRows(nodes: FlowNode[], edges: Edge[]): StepRow[] {
  return renumber(orderedActionNodes(nodes, edges).map(({ data: { seq: _seq, ...row } }) => row))
}

/** 在结束节点前追加动作，拖入时使用画布落点，点击时沿用默认排列。 */
export function appendNode(nodes: FlowNode[], edges: Edge[], action: StepAction, defaults: StepDefaults, position?: XYPosition): { nodes: FlowNode[]; edges: Edge[] } {
  const count = nodes.filter(isAction).length
  const row = changeAction(newStep('action', count, defaults), action, defaults)
  let number = count + 1
  while (nodes.some((node) => node.id === `step_${number}`)) number += 1
  const id = `step_${number}`
  const end = nodes.find((node) => node.id === END_ID)
  const incoming = edges.find((edge) => edge.target === END_ID)
  const node: FlowNode = {
    id,
    type: action,
    position: position ?? end?.position ?? { x: LAYOUT_GAP, y: LAYOUT_Y },
    data: { ...row, id, seq: count + 1 },
  }
  const rest = edges.filter((edge) => edge.target !== END_ID)
  const previous = incoming?.source ?? START_ID
  return {
    nodes: [...nodes.map((item) => (item.id === END_ID ? { ...item, position: { x: item.position.x + LAYOUT_GAP, y: LAYOUT_Y } } : item)), node],
    edges: [...rest, { id: `e-${previous}-${id}`, source: previous, target: id }, { id: `e-${id}-${END_ID}`, source: id, target: END_ID }],
  }
}

/** 删除一个动作节点及其入出线；其他节点与连线原样保留，完整性由保存校验提示。 */
export function removeNode(nodes: FlowNode[], edges: Edge[], nodeId: string): { nodes: FlowNode[]; edges: Edge[] } {
  if (nodeId === START_ID || nodeId === END_ID) return { nodes, edges }
  return {
    nodes: nodes.filter((node) => node.id !== nodeId),
    edges: edges.filter((edge) => edge.source !== nodeId && edge.target !== nodeId),
  }
}

/** 按连线顺序从左到右重新排布，开始在最左、结束在最右。 */
export function autoLayout(nodes: FlowNode[], edges: Edge[]): FlowNode[] {
  const order = [START_ID, ...orderedActionNodes(nodes, edges).map((node) => node.id), END_ID]
  const xOf = new Map(order.map((id, index) => [id, index * LAYOUT_GAP]))
  return nodes.map((node) => (xOf.has(node.id) ? { ...node, position: { x: xOf.get(node.id) ?? 0, y: LAYOUT_Y } } : node))
}
