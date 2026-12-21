import { Command, CornerDownLeft, Eye, Hourglass, Keyboard, MousePointer, MousePointer2, MousePointerClick, type LucideIcon } from 'lucide-react'
import { summaryOf, type StepAction, type StepRow } from '../../../lib/workflowSteps'

export interface NodeMeta {
  label: string
  description: string
  color: string
  icon: LucideIcon
  group: string
  hasAnchor: boolean
}

/** 节点分组：与 SpecLabOS 画布的节点库配色一致。 */
export const NODE_GROUPS: { key: string; label: string; color: string }[] = [
  { key: 'mouse', label: '鼠标键盘', color: '#0d4f8c' },
  { key: 'input', label: '输入', color: '#c2410c' },
  { key: 'vision', label: '识别', color: '#6d28d9' },
  { key: 'flow', label: '等待', color: '#0f766e' },
]

export const NODE_META: Record<StepAction, NodeMeta> = {
  click: { label: '单击', description: '点击锚点所在位置', color: '#0d4f8c', icon: MousePointerClick, group: 'mouse', hasAnchor: true },
  double_click: { label: '双击', description: '双击锚点所在位置', color: '#0d4f8c', icon: MousePointer2, group: 'mouse', hasAnchor: true },
  right_click: { label: '右键单击', description: '右键点击锚点所在位置', color: '#0d4f8c', icon: MousePointer, group: 'mouse', hasAnchor: true },
  hotkey: { label: '快捷键', description: '发送快捷键，如 ctrl+v', color: '#0d4f8c', icon: Keyboard, group: 'mouse', hasAnchor: true },
  press_enter: { label: '回车', description: '按一次回车', color: '#0d4f8c', icon: CornerDownLeft, group: 'mouse', hasAnchor: true },
  type: { label: '输入', description: '填写文本或递增编号', color: '#c2410c', icon: Command, group: 'input', hasAnchor: true },
  ocr: { label: 'OCR 识别', description: '读取观测区文字并判断', color: '#6d28d9', icon: Eye, group: 'vision', hasAnchor: true },
  wait: { label: '等待', description: '固定等待一段时间', color: '#0f766e', icon: Hourglass, group: 'flow', hasAnchor: false },
}

/** 节点卡片的标题与一行说明：有锚点时以锚点为标题。 */
export function describeNode(row: StepRow): { title: string; detail: string } {
  const meta = NODE_META[row.action as StepAction]
  if (!meta.hasAnchor) return { title: meta.label, detail: summaryOf(row) }
  if (!row.anchorId) return { title: meta.label, detail: '未选锚点' }
  const view = row.viewId && row.viewId !== 'main' ? row.viewId : ''
  return { title: row.anchorId, detail: [meta.label, view, summaryOf(row)].filter(Boolean).join(' · ') }
}
