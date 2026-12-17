/** 模板/平台页的分支规则（与旧模板页一致）。 */

import { TEMPLATE_SOURCE_LABEL, TEMPLATE_STATUS_LABEL } from './format'

export interface TemplateRecordLike {
  source: string
  platform_source?: string | null
  status: string
  runnable: boolean
}

export interface DeleteScopeOption {
  value: 'local' | 'cloud_first'
  label: string
}

/** 删除选项：云端创建的模板只能移除本地副本；本站发布的可同时删除云端。 */
export function deleteScopeOptions(record: { source: string; platform_source?: string | null }): DeleteScopeOption[] {
  const cloudCreated = record.source === 'cloud' && record.platform_source !== 'smartaccess'
  if (cloudCreated) return [{ value: 'local', label: '移除本地副本' }]
  if (record.source === 'local') return [{ value: 'local', label: '删除本地草稿' }]
  return [
    { value: 'local', label: '仅删除本地副本' },
    { value: 'cloud_first', label: '同时删除云端' },
  ]
}

/** 模板状态文案：云端模板显示可运行性。 */
export function statusText(record: TemplateRecordLike): string {
  if (record.source === 'cloud') return `云端 · ${record.runnable ? '可运行' : '不可运行'}`
  return TEMPLATE_STATUS_LABEL[record.status] ?? record.status
}

/** 来源徽章颜色。 */
export function sourceTone(record: TemplateRecordLike): 'neutral' | 'accent' | 'success' {
  if (record.source === 'cloud') return 'success'
  if (record.source === 'smartaccess') return 'accent'
  return 'neutral'
}

/** 来源文案。 */
export function sourceLabel(record: TemplateRecordLike): string {
  return TEMPLATE_SOURCE_LABEL[record.source] ?? record.source
}

/** 发布时间 → `YYYY-MM-DD HH:mm`。 */
export function formatPublishedAt(iso: string | null | undefined): string {
  if (!iso) return '-'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return String(iso).slice(0, 16)
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}
