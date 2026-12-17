import { useMemo } from 'react'
import { Background, BackgroundVariant, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, ReactFlowProvider, type NodeProps, type NodeTypes, type OnNodesChange } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { X } from 'lucide-react'
import type { StepAction, StepDefaults, StepRow } from '../../../lib/workflowSteps'
import { NODE_GROUPS, NODE_META, describeNode } from './nodeMeta'
import { END_ID, START_ID, appendNode, autoLayout, flowToRows, removeNode, rowsToFlow, type FlowNode } from './flowModel'

const EDGE = { animated: true, markerEnd: { type: MarkerType.ArrowClosed, color: '#a9b4c4', width: 16, height: 16 } }

/** 工作流画布：左侧节点库，点或拖入添加节点；点击节点选中，参数在页面右侧栏填写。 */
export function FlowCanvas({
  rows,
  defaults,
  selectedId,
  onSelect,
  onChange,
}: {
  rows: StepRow[]
  defaults: StepDefaults
  selectedId: string | null
  onSelect: (id: string | null) => void
  onChange: (rows: StepRow[]) => void
}) {
  return (
    <ReactFlowProvider>
      <FlowCanvasInner rows={rows} defaults={defaults} selectedId={selectedId} onSelect={onSelect} onChange={onChange} />
    </ReactFlowProvider>
  )
}

function FlowCanvasInner({ rows, defaults, selectedId, onSelect, onChange }: {
  rows: StepRow[]
  defaults: StepDefaults
  selectedId: string | null
  onSelect: (id: string | null) => void
  onChange: (rows: StepRow[]) => void
}) {
  const flow = useMemo(() => rowsToFlow(rows), [rows])
  const commit = (nodes: FlowNode[]) => onChange(flowToRows(nodes, flow.edges))

  const add = (action: StepAction) => {
    const next = appendNode(flow.nodes, flow.edges, action, defaults)
    onChange(flowToRows(next.nodes, next.edges))
    onSelect(next.nodes[next.nodes.length - 1]?.id ?? null)
  }

  const nodeTypes = useMemo<NodeTypes>(() => {
    const types: NodeTypes = {}
    ;(Object.keys(NODE_META) as StepAction[]).forEach((action) => {
      types[action] = function ActionNode({ id, data }: NodeProps<FlowNode>) {
        const meta = NODE_META[data.action as StepAction]
        const active = selectedId === id
        const missing = meta.hasAnchor && !data.anchorId
        const { title, detail } = describeNode(data)
        const Icon = meta.icon
        return (
          <div className={`w-[220px] rounded-lg border bg-surface text-xs shadow-sm ${active ? 'ring-2 ring-[color-mix(in_srgb,var(--node-color)_18%,transparent)]' : ''} ${missing ? 'border-danger' : 'border-border'}`} style={{ '--node-color': meta.color, borderColor: active ? meta.color : undefined } as React.CSSProperties}>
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
                  const next = removeNode(flow.nodes, flow.edges, id)
                  onChange(flowToRows(next.nodes, next.edges))
                  if (selectedId === id) onSelect(null)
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
    })
    types.start = () => <Terminal label="开始" side="right" />
    types.end = () => <Terminal label="结束" side="left" />
    return types
    // 节点渲染读取的是本次渲染的 flow，不能放进依赖，否则节点类型每次都变
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId])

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
                    onDragStart={(event) => event.dataTransfer.setData('application/smartaccess-node', action)}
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
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          const action = event.dataTransfer.getData('application/smartaccess-node') as StepAction
          if (NODE_META[action]) add(action)
        }}
      >
        <ReactFlow
          nodes={flow.nodes}
          edges={flow.edges}
          nodeTypes={nodeTypes}
          defaultEdgeOptions={EDGE}
          onNodeClick={(_event, node) => onSelect(node.id === START_ID || node.id === END_ID ? null : node.id)}
          onPaneClick={() => onSelect(null)}
          onNodesChange={((changes) => {
            const next = changes.applyTo(flow.nodes)
            if (next.some((node, index) => node.position !== flow.nodes[index]?.position)) commit(next)
          }) as OnNodesChange<FlowNode>}
          onConnect={(connection) => {
            if (!connection.source || !connection.target || connection.source === connection.target) return
            const edges = flow.edges.filter((edge) => edge.source !== connection.source && edge.target !== connection.target)
            onChange(flowToRows(flow.nodes, [...edges, { id: `e-${connection.source}-${connection.target}`, source: connection.source, target: connection.target }]))
          }}
          onNodesDelete={(deleted) => {
            let next = { nodes: flow.nodes, edges: flow.edges }
            deleted.forEach((node) => {
              next = removeNode(next.nodes, next.edges, node.id)
            })
            onChange(flowToRows(next.nodes, next.edges))
          }}
          fitView
          fitViewOptions={{ padding: 0.3, maxZoom: 1 }}
          minZoom={0.4}
          maxZoom={1.5}
          proOptions={{ hideAttribution: true }}
        >
          <Background variant={BackgroundVariant.Dots} gap={20} size={1.4} color="#c4ccd8" />
          <Controls showInteractive={false} />
          <MiniMap pannable zoomable nodeColor={(node) => NODE_META[node.type as StepAction]?.color ?? '#94a3b8'} maskColor="rgb(244,246,248,0.7)" />
        </ReactFlow>
        <button type="button" onClick={() => commit(autoLayout(flow.nodes, flow.edges))} className="absolute bottom-3 left-14 z-10 rounded-md border border-border bg-surface px-2 py-1 text-[11px] text-fg-muted shadow-sm hover:text-fg">
          自动排列
        </button>
      </div>
    </div>
  )
}

const TERMINAL_COLOR = '#0f766e'

function Terminal({ label, side }: { label: string; side: 'left' | 'right' }) {
  return (
    <div className="flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm" style={{ background: TERMINAL_COLOR }}>
      {label}
      <HandleDot side={side} color={TERMINAL_COLOR} type={side === 'right' ? 'source' : 'target'} />
    </div>
  )
}

function HandleDot({ side, color, type }: { side: 'left' | 'right'; color: string; type: 'source' | 'target' }) {
  return <Handle type={type} position={side === 'left' ? Position.Left : Position.Right} style={{ width: 11, height: 11, background: '#fff', border: `2.5px solid ${color}`, [side]: -16 }} />
}
