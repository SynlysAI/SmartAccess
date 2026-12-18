import type { StepRow } from './workflowSteps'
import { formatExpectedText, rowsFromContract, summaryOf } from './workflowSteps'
import { ACTION_LABEL } from './format'

/** 工作流契约里的步骤定义，和编辑页用同一个行模型解析。 */
export type WorkflowContract = { steps: Array<Record<string, unknown>> }

/** 按步骤 ID 索引的工作流步骤定义，运行监控用它补全锚点名、输入内容等信息。 */
export type StepDefinitions = Map<string, StepRow>

/** 把工作流契约解析成按步骤 ID 索引的定义表；契约为空时返回空表。 */
export function indexStepDefinitions(contract: WorkflowContract | null | undefined): StepDefinitions {
  if (!contract?.steps?.length) return new Map()
  return new Map(rowsFromContract(contract).map((row) => [row.id, row]))
}

/** 运行时间线上一步的说明：标题为锚点名，说明为「视图 · 参数摘要」；等待步骤只有时长。 */
export function describeRunStep(step: { step_id: string; action: string }, definitions: StepDefinitions): { title: string; detail: string } {
  const definition = definitions.get(step.step_id)
  if (!definition) return { title: '', detail: '' }
  const detail = summaryOf(definition)
  const params = detail === '无额外参数' ? '' : detail
  if (definition.action === 'wait') return { title: '', detail: params }
  // 标题只放锚点名，时间线中间区域窄，视图名放到说明里
  const view = definition.viewId && definition.viewId !== 'main' ? definition.viewId : ''
  return { title: definition.anchorId ?? '未选锚点', detail: [view, params].filter(Boolean).join(' · ') }
}

/** OCR 步骤的期望文本（`|` 分隔多候选），非 OCR 或未设置时为空串。 */
export function expectedTextOf(stepId: string, definitions: StepDefinitions): string {
  const definition = definitions.get(stepId)
  return definition?.action === 'ocr' ? formatExpectedText(definition.expectedText) : ''
}

/** 日志行里的步骤说明：`step_2 单击 配置页面`，拿不到定义时只有步骤 ID；非步骤事件返回空串。 */
export function logStepLabel(stepId: string | null | undefined, definitions: StepDefinitions): string {
  if (!stepId) return ''
  const definition = definitions.get(stepId)
  if (!definition) return stepId
  if (definition.action === 'wait') return `${stepId} 等待 ${summaryOf(definition).replace(/^等待\s*/, '')}`
  const anchor = definition.anchorId ? ` ${definition.anchorId}` : ''
  return `${stepId} ${ACTION_LABEL[definition.action] ?? definition.action}${anchor}`
}
