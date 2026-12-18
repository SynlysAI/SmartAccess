import { describe, expect, it } from 'vitest'
import type { RuntimeEvent } from '../types/api'
import { formatLog } from './format'
import { parseLogMessage } from './logSegments'

const event = (name: string, payload: Record<string, unknown> = {}): RuntimeEvent => ({ name, session_id: 'run_1', payload, timestamp: '2026-12-17T08:00:00+08:00' })

describe('日志消息分段', () => {
  it('把步骤 ID 替换成带动作与锚点的说明', () => {
    const entry = formatLog(event('run.step.started', { step_id: 'step_2', action: 'click' }))
    const segments = parseLogMessage(entry.message, 'step_2 单击 配置页面')
    expect(segments).toEqual([
      { kind: 'text', value: 'run.step.started' },
      { kind: 'text', value: 'step_2 单击 配置页面' },
      { kind: 'text', value: 'click' },
    ])
  })

  it('OCR 字段各自成段并标色，普通文字保留在前', () => {
    const entry = formatLog(
      event('run.step.observed', {
        step_id: 'step_3',
        action: 'ocr',
        match_mode: 'contains',
        expected_text: ['完成'],
        actual_text: '已完成',
        matched: true,
        attempts: 2,
        elapsed_seconds: 1.5,
      }),
    )
    const segments = parseLogMessage(entry.message, 'step_3 OCR 识别 状态')
    expect(segments.slice(0, 3).map((item) => item.value)).toEqual(['run.step.observed', 'step_3 OCR 识别 状态', 'ocr'])
    expect(segments.filter((item) => item.kind === 'field')).toEqual([
      { kind: 'field', label: 'OCR规则:', value: 'contains 完成', tone: 'accent' },
      { kind: 'field', label: 'OCR实际:', value: '已完成', tone: 'danger' },
      { kind: 'field', label: '匹配:', value: 'true', tone: 'warning' },
      { kind: 'field', label: '尝试:', value: '2', tone: 'subtle' },
      { kind: 'field', label: '耗时:', value: '1.5s', tone: 'subtle' },
    ])
  })

  it('没有步骤说明时保留原步骤 ID', () => {
    const entry = formatLog(event('run.step.succeeded', { step_id: 'step_9' }))
    expect(parseLogMessage(entry.message, '')[1]).toEqual({ kind: 'text', value: 'step_9' })
  })
})
