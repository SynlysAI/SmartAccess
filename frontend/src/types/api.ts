export interface Bootstrap {
  app_name: string
  version: string
  version_display: string
  release_channel: string
  release_date: string
  env_file_exists: boolean
  auth_required: boolean
  user: { username: string; role: string; organization: string } | null
  runtime_ready: boolean
  tray_available: boolean
  can_apply_update: boolean
  host: 'qt' | 'browser'
  workspace_dir: string
  device_id: string
}

export interface RuntimeStatus {
  workspace_dir: string
  automation_provider: string
  ocr_mode: string
  platform_provider: string
  ai_text_provider: string
  ai_vision_provider: string
}

export interface RunStep {
  step_id: string
  action: string
  status: string
}

export interface RunSession {
  session_id: string
  workflow_id: string
  workflow_name: string
  device_id: string
  author: string
  template_id: string | null
  template_version: string | null
  status: string
  steps: RunStep[]
  emitted_events: string[]
  trigger_source: string
}

export interface RuntimeEvent {
  name: string
  session_id: string | null
  payload: Record<string, unknown>
  timestamp: string | null
}

export interface PendingConfirmation {
  session_id: string
  step_id: string
  reason: string
  incident_type: string | null
  requested_at: string
}

export interface WorkflowSummary {
  workflow_id: string
  anchor_profile: string
  lifecycle_state: string
  author: string
  template_label: string
  step_count: number
}

export interface RunSummary {
  workflow_id: string
  lifecycle_state: string
  template_label: string
  anchor_profile: string
  device_found: boolean
  status_text: string
  title_contains: string | null
  match_mode: string
  process_name: string | null
  anchor_count: number
  ocr_anchor_count: number
  actions: string[]
}

export interface InputField {
  step_id: string
  action: string
  anchor_id: string | null
  template: string
}

export interface TraceRecord {
  timestamp: string
  step_id: string
  anchor_id: string
  action: { type: string; value: unknown }
  expected_text: string | string[] | null
  actual_text: string | null
  match_mode: string | null
  confidence: number | null
  matched: boolean | null
  attempts: number | null
  elapsed_seconds: number | null
  screenshot_path: string | null
  status: string
  error: { type: string; message: string; detail: string } | null
  [key: string]: unknown
}
