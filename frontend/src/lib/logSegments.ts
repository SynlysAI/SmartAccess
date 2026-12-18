/** 日志消息的结构化片段：普通文字按分隔符拆开，OCR 与校验字段单独高亮。 */
export interface LogSegment {
  kind: 'text' | 'field'
  label?: string
  value: string
  tone?: 'accent' | 'danger' | 'warning' | 'subtle'
}

/** 需要高亮成标签的字段：OCR 观测为主，兼顾执行前校验的常用字段。 */
const FIELD_TONES: Record<string, NonNullable<LogSegment['tone']>> = {
  'OCR规则:': 'accent',
  'OCR实际:': 'danger',
  '匹配:': 'warning',
  '尝试:': 'subtle',
  '耗时:': 'subtle',
}

/**
 * 把用 ` / ` 连接的日志消息拆成片段。
 * 前缀段依次是事件名、步骤标识、动作，作为普通文字；带冒号的字段各自成段并标上色调。
 */
export function parseLogMessage(message: string, stepLabel: string): LogSegment[] {
  const chunks = message.split(' / ').map((item) => item.trim()).filter(Boolean)
  const head: string[] = []
  const fields: LogSegment[] = []
  let inHead = true
  for (const chunk of chunks) {
    const label = Object.keys(FIELD_TONES).find((key) => chunk.startsWith(key))
    if (label) {
      inHead = false
      fields.push({ kind: 'field', label, value: chunk.slice(label.length).trim(), tone: FIELD_TONES[label] })
      continue
    }
    if (inHead) head.push(chunk)
    else fields.push({ kind: 'text', value: chunk })
  }
  // 第二段是步骤 ID，换成带动作与锚点的说明；找不到时不替换
  if (head.length >= 2 && stepLabel) head[1] = stepLabel
  return [...head.map((value) => ({ kind: 'text' as const, value })), ...fields]
}
