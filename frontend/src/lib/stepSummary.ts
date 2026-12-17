export interface StepLike {
  action: string
  value?: unknown
  input_mode?: string | null
  increment_rule?: { pattern?: string } | null
  expected_text?: string | string[] | null
  expected_candidates?: string[]
  match_mode?: string | null
  timeout_seconds?: number | null
  poll_interval_seconds?: number | null
  wait_seconds?: number | null
}

export const DEFAULT_ACTION_WAIT_SECONDS = 1.0
export const DEFAULT_OCR_TIMEOUT_SECONDS = 10.0
export const DEFAULT_OCR_POLL_INTERVAL_SECONDS = 0.5

const OCR_MODE_LABEL: Record<string, string> = {
  contains: '包含',
  equals: '等于',
  regex: '正则',
  not_empty: '非空',
}

/** 生成步骤列表里的参数摘要（规则移植自旧步骤表 _parameter_summary）。 */
export function stepSummary(step: StepLike): string {
  switch (step.action) {
    case 'type': {
      if (step.input_mode === 'incrementing') return `递增输入：${step.increment_rule?.pattern ?? ''}`
      return `输入：${step.value == null || step.value === '' ? '未填写' : String(step.value)}`
    }
    case 'hotkey':
      return `快捷键：${step.value || '未填写'}`
    case 'ocr': {
      const expected = step.expected_text || step.expected_candidates || '-'
      const text = Array.isArray(expected) ? expected.join(' | ') : String(expected)
      const timeout = step.timeout_seconds ?? DEFAULT_OCR_TIMEOUT_SECONDS
      const interval = step.poll_interval_seconds ?? DEFAULT_OCR_POLL_INTERVAL_SECONDS
      return `${OCR_MODE_LABEL[step.match_mode ?? ''] ?? step.match_mode}：${text}；超时 ${timeout}s；间隔 ${interval}s`
    }
    case 'wait':
      return `等待 ${step.wait_seconds ?? DEFAULT_ACTION_WAIT_SECONDS}s`
    default:
      return '无额外参数'
  }
}
