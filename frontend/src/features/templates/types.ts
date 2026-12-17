/** 模板记录的 API 形状（GET /api/templates 条目）。 */
export interface TemplateRecordLike {
  template_id: string
  template_version: string
  identity: { template_id: string; template_version: string }
  status: string
  anchor_profile: string
  source: string
  published_at: string | null
  workflow_id: string
  error: string | null
  pulled: boolean
  runnable: boolean
  platform_updated_at: string | null
  platform_source: string | null
}
