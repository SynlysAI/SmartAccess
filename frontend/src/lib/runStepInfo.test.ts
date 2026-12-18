import { describe, expect, it } from 'vitest'
import { describeRunStep, expectedTextOf, indexStepDefinitions, logStepLabel } from './runStepInfo'

const CONTRACT = {
  metadata: { workflow_id: 'wf', anchor_profile: 'dev' },
  steps: [
    { id: 'step_1', action: 'click', anchor_id: '开始', view_id: 'main', wait_seconds: 1 },
    { id: 'step_2', action: 'type', anchor_id: '编号', view_id: 'view_1', value: '{input}', wait_seconds: 1 },
    { id: 'step_3', action: 'ocr', anchor_id: '状态', view_id: 'main', match_mode: 'contains', expected_candidates: ['完成', '成功'], timeout_seconds: 10 },
    { id: 'step_4', action: 'wait', wait_seconds: 2 },
  ],
}

describe('运行监控的步骤说明', () => {
  it('按步骤 ID 索引工作流定义，空契约返回空表', () => {
    const definitions = indexStepDefinitions(CONTRACT)
    expect([...definitions.keys()]).toEqual(['step_1', 'step_2', 'step_3', 'step_4'])
    expect(indexStepDefinitions(null).size).toBe(0)
    expect(indexStepDefinitions({ steps: [] }).size).toBe(0)
  })

  it('用锚点名作为标题，非主视图的视图名放到说明里', () => {
    const definitions = indexStepDefinitions(CONTRACT)
    expect(describeRunStep({ step_id: 'step_1', action: 'click' }, definitions)).toEqual({ title: '开始', detail: '' })
    expect(describeRunStep({ step_id: 'step_2', action: 'type' }, definitions)).toEqual({ title: '编号', detail: 'view_1 · 输入：{input}' })
  })

  it('等待步骤只有时长，未知步骤为空', () => {
    const definitions = indexStepDefinitions(CONTRACT)
    expect(describeRunStep({ step_id: 'step_4', action: 'wait' }, definitions)).toEqual({ title: '', detail: '等待 2s' })
    expect(describeRunStep({ step_id: 'step_9', action: 'click' }, definitions)).toEqual({ title: '', detail: '' })
  })

  it('取 OCR 步骤的期望文本，多个候选用竖线连接', () => {
    const definitions = indexStepDefinitions(CONTRACT)
    expect(expectedTextOf('step_3', definitions)).toBe('完成 | 成功')
    expect(expectedTextOf('step_1', definitions)).toBe('')
  })

  it('日志行用「步骤 ID 动作 锚点」标识，非步骤事件为空', () => {
    const definitions = indexStepDefinitions(CONTRACT)
    expect(logStepLabel('step_1', definitions)).toBe('step_1 单击 开始')
    expect(logStepLabel('step_4', definitions)).toBe('step_4 等待 2s')
    expect(logStepLabel('step_9', definitions)).toBe('step_9')
    expect(logStepLabel(null, definitions)).toBe('')
  })
})
