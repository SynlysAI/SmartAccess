import type { RuntimeEvent } from '../types/api'

export type Tone = 'neutral' | 'accent' | 'success' | 'warning' | 'danger' | 'info'
export type LogLevel = 'INFO' | 'WARN' | 'ERROR'
export type Boundary = 'START' | 'END' | null

export interface LogEntry {
  id: string
  timestamp: string
  level: LogLevel
  message: string
  sessionId: string | null
  stepId: string | null
  boundary: Boundary
}

export const SESSION_STATUS_LABEL: Record<string, string> = {
  created: '已创建',
  ready: '就绪',
  running: '运行中',
  blocked: '等待确认',
  stopping: '停止中',
  cancelled: '已取消',
  completed: '已完成',
  failed: '失败',
  archived: '已归档',
}

export const SESSION_STATUS_TONE: Record<string, Tone> = {
  created: 'neutral',
  ready: 'accent',
  running: 'accent',
  blocked: 'danger',
  stopping: 'warning',
  cancelled: 'neutral',
  completed: 'success',
  failed: 'danger',
  archived: 'neutral',
}

export const STEP_STATUS_LABEL: Record<string, string> = {
  pending: '待执行',
  running: '执行中',
  observed: '已观测',
  succeeded: '成功',
  blocked: '阻塞',
  failed: '失败',
  cancelled: '已取消',
}

export const STEP_STATUS_TONE: Record<string, Tone> = {
  pending: 'neutral',
  running: 'accent',
  observed: 'accent',
  succeeded: 'success',
  blocked: 'danger',
  failed: 'danger',
  cancelled: 'neutral',
}

export const ACTION_LABEL: Record<string, string> = {
  click: '单击',
  double_click: '双击',
  right_click: '右键单击',
  type: '输入',
  hotkey: '快捷键',
  press_enter: '回车',
  ocr: 'OCR 识别',
  wait: '等待',
}

export const TEMPLATE_SOURCE_LABEL: Record<string, string> = {
  local: '本地草稿',
  smartaccess: '本站发布',
  cloud: '云端',
}

export const TEMPLATE_STATUS_LABEL: Record<string, string> = {
  Draft: '草稿',
  Standardized: '已标准化',
  Published: '已发布',
  Superseded: '已被替代',
  RolledBack: '已回滚',
}

export const INCIDENT_LABEL: Record<string, string> = {
  WindowMissing: '未检测到目标窗口',
  DevicePopup: '设备软件出现异常弹窗',
  SafetyLimitViolation: '触发安全限制',
  TemplateVersionMissing: '模板版本缺失',
  LowConfidence: 'OCR 置信度不足',
  OcrMismatch: 'OCR 结果不匹配',
  Timeout: '等待超时',
  Unknown: '未知异常',
}

export const TERMINAL_STATUSES = new Set(['completed', 'failed', 'cancelled'])
export const ACTIVE_STATUSES = new Set(['created', 'ready', 'running', 'blocked', 'stopping'])

/** 事件级别：失败为 ERROR，阻塞/停止/重试为 WARN，其余 INFO。 */
export function logLevel(name: string): LogLevel {
  if (name.endsWith('failed')) return 'ERROR'
  if (name.includes('blocked') || name.includes('stopping') || name.includes('retrying')) return 'WARN'
  return 'INFO'
}

/** 秒数 → 「X小时Y分Z秒」「Y分Z秒」「Z秒」。 */
export function formatElapsed(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  if (hours) return `${hours}小时${minutes}分${secs}秒`
  if (minutes) return `${minutes}分${secs}秒`
  return `${secs}秒`
}

/** 两个 ISO 时间之间的耗时；缺少起点时返回「-」。 */
export function elapsedBetween(startIso: string | null | undefined, endIso: string | null | undefined): string {
  if (!startIso || !endIso) return '-'
  return formatElapsed((new Date(endIso).getTime() - new Date(startIso).getTime()) / 1000)
}

/** ISO 时间 → 本地 HH:MM:SS。 */
export function localTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const date = new Date(iso)
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

/** OCR 规则文案：not_empty 直接显示，其它为「匹配方式 期望文本」。 */
export function ocrRule(matchMode: string | null | undefined, expected: unknown): string {
  const mode = matchMode || 'none'
  if (mode === 'not_empty') return mode
  return `${mode} ${formatExpected(expected)}`
}

function formatExpected(expected: unknown): string {
  if (Array.isArray(expected)) {
    const values = expected.map((item) => String(item ?? '')).filter(Boolean)
    return values.length ? values.join(' | ') : '-'
  }
  return expected ? String(expected) : '-'
}

function hasOcrPayload(payload: Record<string, unknown>): boolean {
  const mode = payload.match_mode as string | null | undefined
  return (mode != null && mode !== 'none') || payload.expected_text != null || payload.actual_text != null
}

function str(value: unknown): string {
  return value == null ? '' : String(value)
}

function boundaryMessage(name: string, payload: Record<string, unknown>, sessionId: string | null): string {
  const labels: Record<string, string> = {
    'run.started': 'START',
    'run.completed': 'END completed',
    'run.failed': 'END failed',
    'run.cancelled': 'END cancelled',
  }
  const label = labels[name]
  if (!label) return ''
  if (!['device_id', 'author', 'workflow_name', 'workflow_id'].some((key) => key in payload)) return ''
  const workflow = str(payload.workflow_name) || str(payload.workflow_id) || '-'
  return `${label} / device_id=${str(payload.device_id) || '-'} / author=${str(payload.author) || '-'} / workflow=${workflow} / session=${sessionId || '-'}`
}

function precheckMessage(name: string, payload: Record<string, unknown>): string {
  const labels: Record<string, string> = {
    'run.step.precheck.started': '执行前校验开始',
    'run.step.precheck.retrying': '执行前校验未通过，准备重试',
    'run.step.precheck.passed': '执行前校验通过',
    'run.step.precheck.failed': '执行前校验失败',
  }
  const modes: Record<string, string> = { image: '图像一致', text: '文字一致', image_text: '图像 + 文字' }
  const parts = [labels[name] ?? name]
  if (payload.step_id) parts.push(str(payload.step_id))
  if (payload.anchor_id) parts.push(`锚点=${str(payload.anchor_id)}`)
  const mode = str(payload.precheck_mode)
  if (mode) parts.push(`方式=${modes[mode] ?? mode}`)
  if (payload.attempt != null && payload.max_attempts != null) {
    parts.push(`尝试=${str(payload.attempt)}/${str(payload.max_attempts)}`)
  } else if (payload.max_attempts != null) {
    parts.push(`最多尝试=${str(payload.max_attempts)}`)
  }
  if (payload.image_score != null) {
    parts.push(`相似度=${Number(payload.image_score).toFixed(3)}`)
    if (payload.image_threshold != null) parts.push(`阈值=${Number(payload.image_threshold).toFixed(3)}`)
  }
  if (payload.reference_text != null) parts.push(`参考文字=${str(payload.reference_text) || '-'}`)
  if (payload.current_text != null) parts.push(`当前文字=${str(payload.current_text) || '-'}`)
  if (payload.detail) parts.push(`原因=${str(payload.detail)}`)
  return parts.join(' / ')
}

let counter = 0

/** 把运行事件转换成日志行（规则移植自旧监控页 monitoring_vm._log_entry）。 */
export function formatLog(event: RuntimeEvent): LogEntry {
  const payload = event.payload ?? {}
  const stepId = payload.step_id == null ? null : str(payload.step_id)
  const detail = str(payload.detail) || str(payload.reason)
  const action = payload.action == null ? '' : str(payload.action)
  let boundary: Boundary = null
  let message = event.name
  if (event.name.startsWith('run.step.precheck.')) {
    message = precheckMessage(event.name, payload)
  } else {
    const boundaryText = boundaryMessage(event.name, payload, event.session_id)
    if (boundaryText) {
      message = boundaryText
      boundary = boundaryText.startsWith('START') ? 'START' : 'END'
    }
    if (stepId) message = `${message} / ${stepId}`
    if (action) message = `${message} / ${action}`
    if (['run.step.observed', 'run.step.ocr.retrying', 'run.failed'].includes(event.name) && hasOcrPayload(payload)) {
      const rule = ocrRule(payload.match_mode as string, payload.expected_text ?? payload.expected_candidates)
      message = `${message} / OCR规则: ${rule} / OCR实际: ${str(payload.actual_text) || '-'} / 匹配: ${str(payload.matched)} / 尝试: ${str(payload.attempts)} / 耗时: ${Number(payload.elapsed_seconds ?? 0).toFixed(1)}s`
    }
    if (detail) message = `${message} / ${detail}`
  }
  counter += 1
  return {
    id: `${event.timestamp ?? ''}-${counter}`,
    timestamp: localTime(event.timestamp),
    level: logLevel(event.name),
    message,
    sessionId: event.session_id,
    stepId,
    boundary,
  }
}
