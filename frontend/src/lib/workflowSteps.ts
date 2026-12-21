/** 工作流步骤的前端行模型与契约互转（规则移植自旧步骤表）。 */

import { stepSummary, type StepLike } from './stepSummary'

export type StepAction = 'click' | 'double_click' | 'right_click' | 'type' | 'hotkey' | 'press_enter' | 'ocr' | 'wait'

export const STEP_ACTIONS: { value: StepAction; label: string }[] = [
  { value: 'click', label: '单击' },
  { value: 'double_click', label: '双击' },
  { value: 'right_click', label: '右键单击' },
  { value: 'type', label: '输入' },
  { value: 'hotkey', label: '快捷键' },
  { value: 'press_enter', label: '回车' },
  { value: 'ocr', label: 'OCR 识别' },
  { value: 'wait', label: '等待' },
]

export const MATCH_MODES: { value: string; label: string }[] = [
  { value: 'contains', label: '包含' },
  { value: 'equals', label: '等于' },
  { value: 'regex', label: '正则' },
  { value: 'not_empty', label: '非空' },
  { value: 'none', label: '无' },
]

export interface IncrementRule {
  pattern: string
  start: number
  width: number
  sequence_key: string
  date_format: string
  min_value: number | null
  max_value: number | null
  cycle: boolean
}

export const DEFAULT_INCREMENT_RULE: IncrementRule = {
  pattern: '{device_id}-{author}-{date}-{counter:03d}',
  start: 1,
  width: 3,
  sequence_key: 'default',
  date_format: '%Y%m%d',
  min_value: null,
  max_value: null,
  cycle: false,
}

export interface StepDefaults {
  actionWait: number
  ocrTimeout: number
  ocrPoll: number
}

export interface StepRow extends StepLike {
  id: string
  viewId: string
  anchorId: string | null
  inputMode: 'free' | 'incrementing'
  incrementRule: IncrementRule | null
  expectedText: string
  matchMode: string
  timeoutSeconds: number | null
  pollIntervalSeconds: number | null
  waitSeconds: number
  requiresConfirmation: boolean
}

/** 新建一行：action 为普通动作（默认单击），wait 为等待步骤。 */
export function newStep(kind: 'action' | 'wait', _index: number, defaults: StepDefaults): StepRow {
  const base: StepRow = {
    id: '',
    action: kind === 'wait' ? 'wait' : 'click',
    viewId: 'main',
    anchorId: null,
    value: null,
    inputMode: 'free',
    incrementRule: null,
    expectedText: '',
    matchMode: 'none',
    timeoutSeconds: null,
    pollIntervalSeconds: null,
    waitSeconds: defaults.actionWait,
    requiresConfirmation: false,
  }
  return base
}

/** 按当前顺序重新编号 step_1..n。 */
export function renumber(rows: StepRow[]): StepRow[] {
  return rows.map((row, index) => ({ ...row, id: `step_${index + 1}` }))
}

/** 移动行并重新编号。 */
export function moveRow(rows: StepRow[], from: number, to: number): StepRow[] {
  if (from === to || from < 0 || to < 0 || from >= rows.length || to >= rows.length) return rows
  const next = [...rows]
  const [moved] = next.splice(from, 1)
  next.splice(to, 0, moved as StepRow)
  return renumber(next)
}

/** 在指定位置插入一行并重新编号；位置越界时追加到末尾。返回新行与所在下标。 */
export function insertRow(rows: StepRow[], row: StepRow, at: number): { rows: StepRow[]; index: number } {
  const index = Math.min(Math.max(at, 0), rows.length)
  return { rows: renumber([...rows.slice(0, index), row, ...rows.slice(index)]), index }
}

/** 删除指定行并重新编号；下标无效时原样返回。 */
export function removeRow(rows: StepRow[], index: number): StepRow[] {
  if (index < 0 || index >= rows.length) return rows
  return renumber(rows.filter((_, i) => i !== index))
}

/** 切换动作：清理不适用参数并生成默认配置（与旧步骤表 _step_for_action 一致）。 */
export function changeAction(row: StepRow, action: StepAction, defaults: StepDefaults): StepRow {
  const fromWait = row.action === 'wait'
  const toWait = action === 'wait'
  const waitSeconds = fromWait || toWait ? defaults.actionWait : row.waitSeconds
  const updated: StepRow = {
    ...row,
    action,
    viewId: toWait ? 'main' : row.viewId,
    anchorId: toWait ? null : row.anchorId,
    value: null,
    inputMode: 'free',
    incrementRule: null,
    expectedText: '',
    matchMode: 'none',
    timeoutSeconds: null,
    pollIntervalSeconds: null,
    waitSeconds,
    requiresConfirmation: row.requiresConfirmation,
  }
  if (action === 'ocr') {
    updated.matchMode = 'not_empty'
    updated.timeoutSeconds = defaults.ocrTimeout
    updated.pollIntervalSeconds = defaults.ocrPoll
  }
  return updated
}

/** 期望文本：`|` 分隔多候选。 */
export function parseExpectedText(text: string): string[] {
  return text
    .split('|')
    .map((item) => item.trim())
    .filter(Boolean)
}

/** 候选列表 → 显示文本。 */
export function formatExpectedText(candidates: string[] | string | null | undefined): string {
  if (Array.isArray(candidates)) return candidates.join(' | ')
  return candidates ? String(candidates) : ''
}

/** 契约 → 行模型。 */
export function rowsFromContract(contract: { steps: Array<Record<string, unknown>> }): StepRow[] {
  return contract.steps.map((step, index) => {
    const action = String(step.action ?? 'click') as StepAction
    const rule = step.increment_rule as Partial<IncrementRule> | null | undefined
    return {
      id: String(step.id ?? `step_${index + 1}`),
      action,
      viewId: String(step.view_id ?? 'main'),
      anchorId: step.anchor_id == null ? null : String(step.anchor_id),
      value: step.value ?? null,
      inputMode: step.input_mode === 'incrementing' ? 'incrementing' : 'free',
      incrementRule: rule ? { ...DEFAULT_INCREMENT_RULE, ...rule } : null,
      // 后端归一化后存的是 expected_candidates；兼容旧契约里的 expected_text
      expectedText: formatExpectedText((step.expected_candidates ?? step.expected_text) as string | string[] | null | undefined),
      matchMode: String(step.match_mode ?? 'none'),
      timeoutSeconds: step.timeout_seconds == null ? null : Number(step.timeout_seconds),
      pollIntervalSeconds: step.poll_interval_seconds == null ? null : Number(step.poll_interval_seconds),
      waitSeconds: step.wait_seconds == null ? 1 : Number(step.wait_seconds),
      requiresConfirmation: Boolean(step.requires_confirmation),
    }
  })
}

/** 行模型 → 契约 JSON（只带适用的字段，避免后端归一化后出现 migration_error）。 */
export function contractFromRows(metadata: Record<string, unknown>, rows: StepRow[]): Record<string, unknown> {
  const steps = rows.map((row) => {
    const step: Record<string, unknown> = { id: row.id, action: row.action }
    if (row.action === 'wait') {
      step.wait_seconds = row.waitSeconds
      step.requires_confirmation = row.requiresConfirmation
      return step
    }
    step.view_id = row.viewId || 'main'
    if (row.anchorId) step.anchor_id = row.anchorId
    step.wait_seconds = row.waitSeconds
    step.requires_confirmation = row.requiresConfirmation
    if (row.action === 'type') {
      step.value = row.value ?? ''
      if (row.inputMode === 'incrementing') {
        step.input_mode = 'incrementing'
        step.increment_rule = row.incrementRule ?? DEFAULT_INCREMENT_RULE
      }
    } else if (row.action === 'hotkey') {
      step.value = row.value ?? ''
    } else if (row.action === 'ocr') {
      step.match_mode = row.matchMode
      const candidates = parseExpectedText(row.expectedText)
      if (candidates.length) step.expected_candidates = candidates
      step.timeout_seconds = row.timeoutSeconds
      step.poll_interval_seconds = row.pollIntervalSeconds
    }
    return step
  })
  return { metadata, steps, retry_policy: { max_attempts: 1 } }
}

/** 行模型的参数摘要（把驼峰字段映射到摘要函数的 snake_case 入参）。 */
export function summaryOf(row: StepRow): string {
  return stepSummary({
    action: row.action,
    value: row.value,
    input_mode: row.inputMode,
    increment_rule: row.incrementRule,
    expected_text: row.expectedText,
    match_mode: row.matchMode,
    timeout_seconds: row.timeoutSeconds,
    poll_interval_seconds: row.pollIntervalSeconds,
    wait_seconds: row.waitSeconds,
  })
}
