import { describe, expect, it } from 'vitest'
import {
  ACTION_LABEL,
  SESSION_STATUS_LABEL,
  elapsedBetween,
  formatElapsed,
  formatLog,
  logLevel,
  ocrRule,
} from './format'

const event = (name: string, payload: Record<string, unknown> = {}, sessionId: string | null = 'run_1') => ({
  name,
  session_id: sessionId,
  payload,
  timestamp: '2026-12-17T08:00:00+08:00',
})

describe('formatLog', () => {
  it('maps event name to level', () => {
    expect(logLevel('run.step.precheck.failed')).toBe('ERROR')
    expect(logLevel('run.blocked')).toBe('WARN')
    expect(logLevel('run.step.ocr.retrying')).toBe('WARN')
    expect(logLevel('run.step.started')).toBe('INFO')
  })

  it('renders START/END boundary lines', () => {
    const entry = formatLog(event('run.started', { device_id: 'd1', author: 'a', workflow_name: 'wf' }))
    expect(entry.boundary).toBe('START')
    expect(entry.message).toBe('START / device_id=d1 / author=a / workflow=wf / session=run_1')
    expect(formatLog(event('run.failed', { workflow_id: 'wf' })).boundary).toBe('END')
  })

  it('appends step/action/detail and OCR detail', () => {
    const entry = formatLog(
      event('run.step.ocr.retrying', {
        step_id: 's1',
        action: 'ocr',
        match_mode: 'contains',
        expected_text: '完成',
        actual_text: '未完成',
        matched: false,
        attempts: 2,
        elapsed_seconds: 1.5,
        detail: '0.5s 后重试',
      }),
    )
    expect(entry.message).toBe(
      'run.step.ocr.retrying / s1 / ocr / OCR规则: contains 完成 / OCR实际: 未完成 / 匹配: false / 尝试: 2 / 耗时: 1.5s / 0.5s 后重试',
    )
  })

  it('formats precheck lines', () => {
    const entry = formatLog(
      event('run.step.precheck.passed', {
        step_id: 's1',
        anchor_id: 'btn',
        precheck_mode: 'image_text',
        attempt: 2,
        max_attempts: 3,
        image_score: 0.912,
        image_threshold: 0.8,
        reference_text: '运行',
        current_text: '运行',
      }),
    )
    expect(entry.message).toBe(
      '执行前校验通过 / s1 / 锚点=btn / 方式=图像 + 文字 / 尝试=2/3 / 相似度=0.912 / 阈值=0.800 / 参考文字=运行 / 当前文字=运行',
    )
  })

  it('ocrRule handles not_empty and list candidates', () => {
    expect(ocrRule('not_empty', 'x')).toBe('not_empty')
    expect(ocrRule('equals', ['a', 'b'])).toBe('equals a | b')
    expect(ocrRule('contains', null)).toBe('contains -')
  })
})

describe('elapsed', () => {
  it('formats seconds/minutes/hours', () => {
    expect(formatElapsed(0)).toBe('0秒')
    expect(formatElapsed(65)).toBe('1分5秒')
    expect(formatElapsed(3600 + 120 + 3)).toBe('1小时2分3秒')
  })

  it('elapsedBetween handles missing start', () => {
    expect(elapsedBetween(null, '2026-12-17T08:00:00+08:00')).toBe('-')
    expect(elapsedBetween('2026-12-17T08:00:00+08:00', '2026-12-17T08:00:30+08:00')).toBe('30秒')
  })

  it('labels', () => {
    expect(SESSION_STATUS_LABEL.running).toBe('运行中')
    expect(ACTION_LABEL.press_enter).toBe('回车')
  })
})
