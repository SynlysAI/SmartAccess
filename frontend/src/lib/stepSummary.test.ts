import { describe, expect, it } from 'vitest'
import { stepSummary } from './stepSummary'

describe('stepSummary', () => {
  it('type free/incrementing', () => {
    expect(stepSummary({ action: 'type', input_mode: 'free', value: 'abc' })).toBe('输入：abc')
    expect(
      stepSummary({ action: 'type', input_mode: 'incrementing', increment_rule: { pattern: '{device_id}-{counter:03d}' } }),
    ).toBe('递增输入：{device_id}-{counter:03d}')
  })

  it('ocr and wait', () => {
    expect(
      stepSummary({ action: 'ocr', match_mode: 'contains', expected_text: ['a', 'b'], timeout_seconds: 10, poll_interval_seconds: 0.5 }),
    ).toBe('包含：a | b；超时 10s；间隔 0.5s')
    expect(stepSummary({ action: 'wait', wait_seconds: 2 })).toBe('等待 2s')
  })

  it('others', () => {
    expect(stepSummary({ action: 'hotkey', value: 'ctrl+s' })).toBe('快捷键：ctrl+s')
    expect(stepSummary({ action: 'click' })).toBe('无额外参数')
  })
})
