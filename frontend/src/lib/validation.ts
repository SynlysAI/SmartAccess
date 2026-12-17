export interface ValidationResult {
  ok: boolean
  message: string
}

const FORBIDDEN = /[/\\:*?"<>|]/
export const INCREMENT_PLACEHOLDERS = new Set([
  'device_id',
  'author',
  'date',
  'counter',
  'workflow_id',
  'workflow_name',
  'session',
])
const PLACEHOLDER_RE = /\{([a-z_]+)(?::[^}]*)?\}/g

/** 设备 ID 必须是「体系-实验室-产品型号-设备编号」四段 ASCII 短横线格式。 */
export function validateDeviceId(value: string): ValidationResult {
  if (value !== value.trim()) return { ok: false, message: '设备 ID 首尾不能有空格' }
  const parts = value.split('-')
  if (parts.length !== 4) return { ok: false, message: '设备 ID 必须是四段：体系-实验室-产品型号-设备编号' }
  if (parts.some((part) => !part || part.trim() !== part)) {
    return { ok: false, message: '设备 ID 每一段都不能为空且首尾无空格' }
  }
  const illegal = [...new Set([...value].filter((char) => FORBIDDEN.test(char)))].join('')
  if (illegal) return { ok: false, message: `设备 ID 不能包含 Windows 路径字符：${illegal}` }
  return { ok: true, message: '' }
}

/** 递增模板必须包含 {counter}，占位符必须在白名单内。 */
export function validateIncrementTemplate(pattern: string): ValidationResult {
  const names = [...pattern.matchAll(PLACEHOLDER_RE)].map((match) => match[1] ?? '')
  if (!names.includes('counter')) return { ok: false, message: '递增模板必须包含 {counter}' }
  const unknown = names.filter((name) => !INCREMENT_PLACEHOLDERS.has(name))
  if (unknown.length) return { ok: false, message: `递增模板包含未知占位符：${unknown.join(', ')}` }
  return { ok: true, message: '' }
}
