import { createContext, useContext, useEffect, useMemo, useRef } from 'react'
import { Background, BackgroundVariant, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, ReactFlowProvider, useEdgesState, useNodesState, useReactFlow, type Edge, type NodeProps, type NodeTypes, type XYPosition } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { X } from 'lucide-react'
import type { StepAction, StepDefaults, StepRow } from '../../../lib/workflowSteps'
import { NODE_GROUPS, NODE_META, describeNode } from './nodeMeta'
import { END_ID, START_ID, appendNode, autoLayout, flowToRows, orderedActionNodes, removeNode, replaceConnection, rowsToFlow, validateGraph, type FlowNode } from './flowModel'

const NODE_MIME = 'application/smartaccess-node'
const DeleteNode = createContext<(id: string) => void>(() => undefined)

/** 自动适应视图时最低缩到 0.6，再小节点文字就看不清了，改为靠平移查看其余节点。 */
const FIT_MIN_ZOOM = 0.6

const EDGE = { animated: true, markerEnd: { type: MarkerType.ArrowClosed, color: '#a9b4c4', width: 16, height: 16 } }

/** 工作流画布：左侧节点库，点或拖入添加节点；点击节点选中，参数在页面右侧栏填写。 */
export function FlowCanvas({
  rows,
  defaults,
  selectedId,
  onSelect,
  onChange,
  onValidationChange,
}: {
  rows: StepRow[]
  defaults: StepDefaults
  selectedId: string | null
  onSelect: (id: string | null) => void
  onChange: (rows: StepRow[]) => void
  onValidationChange: (issues: string[]) => void
}) {
  return (
    <ReactFlowProvider>
      <FlowCanvasInner rows={rows} defaults={defaults} selectedId={selectedId} onSelect={onSelect} onChange={onChange} onValidationChange={onValidationChange} />
    </ReactFlowProvider>
  )
}

function FlowCanvasInner({ rows, defaults, selectedId, onSelect, onChange, onValidationChange }: {
  rows: StepRow[]
  defaults: StepDefaults
  selectedId: string | null
  onSelect: (id: string | null) => void
  onChange: (rows: StepRow[]) => void
  onValidationChange: (issues: string[]) => void
}) {
  // React Flow 作为节点位置与连线的本地状态源。拖动不经过工作流步骤行，避免整张图随每帧重建。
  const initial = useMemo(() => rowsToFlow(rows), [])
  const [nodes, setNodes, onNodesChange] = useNodesState<FlowNode>(initial.nodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState(initial.edges)
  const { screenToFlowPosition, fitView } = useReactFlow<FlowNode>()
  const internalRowsUpdate = useRef(false)
  const topologyKey = (items: StepRow[]) => items.map((row) => `${row.id}:${row.action}`).join('|')
  const lastTopology = useRef(topologyKey(rows))
  const lastValidation = useRef('')
  const validationCallback = useRef(onValidationChange)
  validationCallback.current = onValidationChange

  // 父级参数修改只刷新节点 data；只有外部新增/删除/重排步骤才重建规范链路。
  useEffect(() => {
    const nextTopology = topologyKey(rows)
    const canonical = rowsToFlow(rows)
    const byId = new Map(canonical.nodes.map((node) => [node.id, node]))
    if (internalRowsUpdate.current) {
      internalRowsUpdate.current = false
      lastTopology.current = nextTopology
      setNodes((current) => current.map((node) => {
        const updated = byId.get(node.id)
        return updated ? { ...node, data: updated.data } : node
      }))
      return
    }
    if (nextTopology === lastTopology.current) {
      setNodes((current) => current.map((node) => {
        const updated = byId.get(node.id)
        return updated ? { ...node, data: updated.data } : node
      }))
      return
    }
    lastTopology.current = nextTopology
    setNodes((current) => canonical.nodes.map((node) => {
      const previous = current.find((item) => item.id === node.id)
      return previous ? { ...node, position: previous.position } : node
    }))
    setEdges(canonical.edges)
  }, [rows, setNodes, setEdges])

  useEffect(() => {
    const issues = validateGraph(nodes, edges)
    const key = issues.join('|')
    if (key === lastValidation.current) return
    lastValidation.current = key
    validationCallback.current(issues)
  }, [nodes, edges])

  // 工作流异步加载，首屏 fitView 执行时画布还是空的；首次出现节点时补一次，之后不再干预用户的缩放。
  // 链路通常比画布宽，整条适配会把首尾挤出可视区且字小到看不清，所以只适配链头几个节点，其余靠平移和小地图查看。
  const fitted = useRef(false)
  useEffect(() => {
    if (fitted.current || nodes.length <= 2) return
    fitted.current = true
    const head = nodes.slice(0, 3).map((node) => ({ id: node.id }))
    const timer = window.setTimeout(() => void fitView({ nodes: head, padding: 0.15, maxZoom: 1, minZoom: FIT_MIN_ZOOM }), 80)
    return () => window.clearTimeout(timer)
  }, [nodes.length, fitView])

  const publishGraph = (nextNodes: FlowNode[], nextEdges: Edge[], select = selectedId) => {
    const ordered = orderedActionNodes(nextNodes, nextEdges)
    const nextRows = flowToRows(nextNodes, nextEdges)
    const idMap = new Map(ordered.map((node, index) => [node.id, nextRows[index]?.id ?? node.id]))
    const nextId = select ? idMap.get(select) ?? select : null
    const stableNodes = nextNodes.map((node) => {
      const id = idMap.get(node.id)
      if (!id) return node
      const rowIndex = ordered.findIndex((item) => item.id === node.id)
      const row = nextRows[rowIndex]
      return row ? { ...node, id, data: { ...node.data, ...row, seq: rowIndex + 1 } } : node
    })
    const stableEdges = nextEdges.map((edge) => ({
      ...edge,
      id: `e-${idMap.get(edge.source) ?? edge.source}-${idMap.get(edge.target) ?? edge.target}`,
      source: idMap.get(edge.source) ?? edge.source,
      target: idMap.get(edge.target) ?? edge.target,
    }))
    setNodes(stableNodes)
    setEdges(stableEdges)
    internalRowsUpdate.current = true
    onChange(nextRows)
    if (nextId !== selectedId) onSelect(nextId)
  }

  const add = (action: StepAction, position?: XYPosition) => {
    const next = appendNode(nodes, edges, action, defaults, position)
    publishGraph(next.nodes, next.edges, next.nodes.at(-1)?.id ?? null)
  }

  const deleteNode = (id: string) => {
    const next = removeNode(nodes, edges, id)
    publishGraph(next.nodes, next.edges, selectedId === id ? null : selectedId)
  }

  return (
    <div className="flex min-h-0 flex-1">
      <aside className="flex w-[188px] shrink-0 flex-col overflow-y-auto border-r border-border bg-surface p-2">
        {NODE_GROUPS.map((group) => {
          const items = (Object.keys(NODE_META) as StepAction[]).filter((action) => NODE_META[action].group === group.key)
          return (
            <div key={group.key} className="mb-2.5">
              <div className="mb-1 flex items-center gap-1.5 px-1.5 text-xs font-semibold">
                <span className="h-2 w-2 rounded-sm" style={{ background: group.color }} />
                {group.label}
              </div>
              {items.map((action) => {
                const meta = NODE_META[action]
                const Icon = meta.icon
                return (
                  <button
                    key={action}
                    type="button"
                    draggable
                    onDragStart={(event) => {
                      event.dataTransfer.effectAllowed = 'copy'
                      event.dataTransfer.setData(NODE_MIME, action)
                    }}
                    onClick={() => add(action)}
                    title={meta.description}
                    className="mb-0.5 flex w-full cursor-grab items-center gap-2 rounded-md px-1.5 py-1 text-left hover:bg-subtle active:cursor-grabbing"
                  >
                    <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md border" style={{ color: meta.color, background: `color-mix(in srgb, ${meta.color} 10%, white)`, borderColor: `color-mix(in srgb, ${meta.color} 22%, white)` }}>
                      <Icon className="h-3.5 w-3.5" />
                    </span>
                    <span className="min-w-0">
                      <span className="block truncate text-xs font-medium">{meta.label}</span>
                    </span>
                  </button>
                )
              })}
            </div>
          )
        })}
        <div className="mt-auto border-t border-dashed border-border pt-2 text-[11px] leading-relaxed text-fg-subtle">点击或拖入添加，新节点接到链路末尾；点节点在右侧配置。</div>
      </aside>
      <div
        className="relative min-w-0 flex-1"
        onDragOver={(event) => {
          if (!event.dataTransfer.types.includes(NODE_MIME)) return
          event.preventDefault()
          event.dataTransfer.dropEffect = 'copy'
        }}
        onDrop={(event) => {
          const action = event.dataTransfer.getData(NODE_MIME) as StepAction
          if (!Object.hasOwn(NODE_META, action)) return
          event.preventDefault()
          add(action, screenToFlowPosition({ x: event.clientX, y: event.clientY }))
        }}
      >
      <DeleteNode.Provider value={deleteNode}>
        <ReactFlow<FlowNode>
          nodes={nodes}
          edges={edges}
          nodeTypes={NODE_TYPES}
          defaultEdgeOptions={EDGE}
          onNodeClick={(_event, node) => onSelect(node.id === START_ID || node.id === END_ID ? null : node.id)}
          onPaneClick={() => onSelect(null)}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onConnect={(connection) => {
            if (!connection.source || !connection.target || connection.source === connection.target) return
            publishGraph(nodes, replaceConnection(edges, { source: connection.source, target: connection.target }))
          }}
          onReconnect={(_oldEdge, connection) => {
            if (!connection.source || !connection.target || connection.source === connection.target) return
            publishGraph(nodes, replaceConnection(edges, { source: connection.source, target: connection.target }))
          }}
          onNodesDelete={(deleted) => {
            let next: { nodes: FlowNode[]; edges: Edge[] } = { nodes, edges }
            deleted.forEach((node) => {
              next = removeNode(next.nodes, next.edges, node.id)
            })
            setNodes(next.nodes)
            setEdges(next.edges)
            publishGraph(next.nodes, next.edges, selectedId && deleted.some((node) => node.id === selectedId) ? null : selectedId)
          }}
          fitView
          fitViewOptions={{ padding: 0.15, maxZoom: 1, minZoom: FIT_MIN_ZOOM }}
          minZoom={0.2}
          maxZoom={1.5}
          proOptions={{ hideAttribution: true }}
        >
          <Background variant={BackgroundVariant.Dots} gap={20} size={1.4} color="#c4ccd8" />
          <Controls showInteractive={false} />
          <MiniMap pannable zoomable nodeColor={(node) => NODE_META[node.type as StepAction]?.color ?? '#94a3b8'} maskColor="rgb(244,246,248,0.7)" />
        </ReactFlow>
      </DeleteNode.Provider>
        <button type="button" onClick={() => setNodes(autoLayout(nodes, edges))} className="absolute bottom-3 left-14 z-10 rounded-md border border-border bg-surface px-2 py-1 text-[11px] text-fg-muted shadow-sm hover:text-fg">
          自动排列
        </button>
      </div>
    </div>
  )
}

/** 节点组件保持稳定，避免选中或拖动节点时卡片被重新挂载。 */
function ActionNode({ id, data, selected }: NodeProps<FlowNode>) {
  const deleteNode = useContext(DeleteNode)
  const meta = NODE_META[data.action as StepAction]
  const missing = meta.hasAnchor && !data.anchorId
  const { title, detail } = describeNode(data)
  const Icon = meta.icon
  return (
    <div className={`w-[220px] rounded-lg border bg-surface text-xs shadow-sm ${selected ? 'ring-2 ring-[color-mix(in_srgb,var(--node-color)_18%,transparent)]' : ''} ${missing ? 'border-danger' : 'border-border'}`} style={{ '--node-color': meta.color, borderColor: selected ? meta.color : undefined } as React.CSSProperties}>
      <div className="flex items-center gap-2 rounded-lg px-2.5 py-2" style={{ background: `color-mix(in srgb, ${meta.color} 8%, white)` }}>
        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md border bg-surface" style={{ color: meta.color, borderColor: `color-mix(in srgb, ${meta.color} 30%, white)` }}>
          <Icon className="h-3.5 w-3.5" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-semibold">{title}</span>
          <span className="block truncate font-mono text-[11px] text-fg-muted">{detail}</span>
        </span>
        <span className="flex h-5 min-w-5 shrink-0 items-center justify-center rounded-full bg-fg px-1 font-mono text-[11px] text-white">{data.seq}</span>
        <button
          type="button"
          aria-label="删除节点"
          onClick={(event) => {
            event.stopPropagation()
            deleteNode(id)
          }}
          className="nodrag flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-fg-subtle hover:bg-danger-soft hover:text-danger"
        >
          <X className="h-3 w-3" />
        </button>
      </div>
      <HandleDot side="left" color={meta.color} type="target" />
      <HandleDot side="right" color={meta.color} type="source" />
    </div>
  )
}

const NODE_TYPES: NodeTypes = {
  ...Object.fromEntries(Object.keys(NODE_META).map((action) => [action, ActionNode])),
  start: () => <Terminal label="开始" side="right" />,
  end: () => <Terminal label="结束" side="left" />,
}

const TERMINAL_COLOR = '#0f766e'

function Terminal({ label, side }: { label: string; side: 'left' | 'right' }) {
  return (
    <div className="flex h-full w-full items-center justify-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm" style={{ background: TERMINAL_COLOR }}>
      {label}
      <HandleDot side={side} color={TERMINAL_COLOR} type={side === 'right' ? 'source' : 'target'} />
    </div>
  )
}

/** 连接点贴在卡片边缘：偏移过大时节点包围盒会被撑到圆角外，导致拖动点不中。 */
function HandleDot({ side, color, type }: { side: 'left' | 'right'; color: string; type: 'source' | 'target' }) {
  return <Handle type={type} position={side === 'left' ? Position.Left : Position.Right} style={{ width: 11, height: 11, background: '#fff', border: `2.5px solid ${color}`, [side]: -5 }} />
}
