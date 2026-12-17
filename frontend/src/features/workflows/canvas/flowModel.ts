import type { Edge, Node } from '@xyflow/react'
import { changeAction, renumber, type StepAction, type StepDefaults, type StepRow } from '../../../lib/workflowSteps'

/** 画布布局：节点横向间距与所在纵坐标。 */
export const LAYOUT_GAP = 300
export const LAYOUT_Y = 80

export type FlowNodeData = StepRow & { seq: number } & Record<string, unknown>
export type FlowNode = Node<FlowNodeData, StepAction>

/** 步骤行铺成一条从左到右的链，不含起止节点。 */
export function rowsToFlow(rows: StepRow[]): { nodes: FlowNode[]; edges: Edge[] } {
  const nodes: FlowNode[] = rows.map((row, index) => ({
    id: row.id || `step_${index + 1}`,
    type: row.action as StepAction,
    position: { x: index * LAYOUT_GAP, y: LAYOUT_Y },
    data: { ...row, seq: index + 1 },
  }))
  const edges: Edge[] = nodes.slice(1).map((node, index) => ({
    id: `e-${nodes[index]?.id}-${node.id}`,
    source: nodes[index]?.id ?? '',
    target: node.id,
  }))
  return { nodes, edges }
}

/** 画布按连线顺序还原成步骤行；断链或环里到不了的节点排在后面，避免丢步骤。 */
export function flowToRows(nodes: FlowNode[], edges: Edge[]): StepRow[] {
  const byId = new Map(nodes.map((node) => [node.id, node]))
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
  let current = nodes.find((node) => !incoming.has(node.id))
  while (current && !seen.has(current.id)) {
    seen.add(current.id)
    ordered.push(current)
    const nextId = outgoing.get(current.id)
    current = nextId ? byId.get(nextId) : undefined
  }
  nodes.filter((node) => !seen.has(node.id)).forEach((node) => ordered.push(node))
  return renumber(ordered.map(({ data }) => ({ ...data })))
}

/** 在链路末尾追加一个动作节点，并连到前一个节点。 */
export function appendNode(nodes: FlowNode[], edges: Edge[], action: StepAction, defaults: StepDefaults): { nodes: FlowNode[]; edges: Edge[] } {
  const rows = flowToRows(nodes, edges)
  const row = changeAction({ ...rows[0], id: '', action: 'click' } as StepRow, action, defaults)
  const id = `step_${rows.length + 1}`
  const last = nodes.find((node) => !edges.some((edge) => edge.source === node.id))
  const node: FlowNode = {
    id,
    type: action,
    position: { x: (last?.position.x ?? -LAYOUT_GAP) + LAYOUT_GAP, y: last?.position.y ?? LAYOUT_Y },
    data: { ...row, id, seq: rows.length + 1 },
  }
  const nextEdges = last ? [...edges, { id: `e-${last.id}-${id}`, source: last.id, target: id }] : edges
  return { nodes: [...nodes, node], edges: nextEdges }
}

/** 删除一个节点，并把它的前驱直接连到后继。 */
export function removeNode(nodes: FlowNode[], edges: Edge[], nodeId: string): { nodes: FlowNode[]; edges: Edge[] } {
  const incoming = edges.find((edge) => edge.target === nodeId)
  const outgoing = edges.find((edge) => edge.source === nodeId)
  const rest = edges.filter((edge) => edge.source !== nodeId && edge.target !== nodeId)
  const bridge = incoming && outgoing ? [{ id: `e-${incoming.source}-${outgoing.target}`, source: incoming.source, target: outgoing.target }] : []
  return { nodes: nodes.filter((node) => node.id !== nodeId), edges: [...rest, ...bridge] }
}

/** 按连线顺序从左到右重新排布，纵坐标对齐。 */
export function autoLayout(nodes: FlowNode[], edges: Edge[]): FlowNode[] {
  const order = flowToRows(nodes, edges).map((row) => row.id)
  const xOf = new Map(order.map((id, index) => [id, index * LAYOUT_GAP]))
  return nodes.map((node) => (xOf.has(node.id) ? { ...node, position: { x: xOf.get(node.id) ?? 0, y: LAYOUT_Y } } : node))
}
