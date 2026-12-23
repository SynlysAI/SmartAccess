export interface Bootstrap {
  app_name: string
  version: string
  version_display: string
  release_channel: string
  release_date: string
  env_file_exists: boolean
  auth_required: boolean
  login_available: boolean
  logged_in: boolean
  /** 平台最近一次请求是否被 401 拒绝（登录已过期或尚未登录）；重新登录后清除 */
  platform_unauthorized: boolean
  user: { username: string; role: string; organization: string } | null
  runtime_ready: boolean
  tray_available: boolean
  can_apply_update: boolean
  host: 'qt' | 'browser'
  workspace_dir: string
  device_id: string
}

/** /api/auth/status 的响应：登录状态与后台任务记下的平台 401。 */
export interface AuthStatus {
  logged_in: boolean
  login_available: boolean
  platform_unauthorized: boolean
  detail: string
  source: string
  detected_at: string
}

export interface RuntimeStatus {
  workspace_dir: string
  automation_provider: string
  ocr_mode: string
  platform_provider: string
  ai_text_provider: string
  ai_vision_provider: string
}

export interface UpdateCheck {
  current: string
  latest: { version: string; name: string; download_url: string; size: number } | null
  up_to_date: boolean
  can_apply: boolean
  message: string
}

/** 自动更新的后台下载进度；total 为 0 表示服务端拿不到总大小。 */
export interface UpdateProgress {
  state: 'idle' | 'downloading' | 'done' | 'error'
  version: string
  received: number
  total: number
  path: string | null
  error: string | null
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

export interface InstrumentSummary {
  device_id: string
  title_contains: string
  anchor_count: number
  ocr_anchor_count: number
  view_count: number
  actions: string[]
  image_url: string
}

export interface RegionPixel {
  x: number
  y: number
  width: number
  height: number
}

export interface AnchorDefinition {
  id: string
  action_region: { pixel: RegionPixel; normalized: RegionPixel }
  precheck: { mode: string; region: { pixel: RegionPixel; normalized: RegionPixel }; image_threshold: number | null } | null
}

export interface AnchorView {
  view_id: string
  window_signature: {
    title_contains: string
    screenshot_size: { width: number; height: number }
    capture_origin_x: number | null
    capture_origin_y: number | null
    capture_mode: string
    capture_screen_origin_x: number | null
    capture_screen_origin_y: number | null
    capture_windows: { title: string; hwnd: number }[]
  }
  screenshot_size: { width: number; height: number }
  anchors: AnchorDefinition[]
  capture_asset_path: string
  capture_url: string
}

export interface InstrumentDetail {
  profile_id: string
  window_signature: AnchorView['window_signature']
  anchors: AnchorDefinition[]
  views: AnchorView[]
  capture_url?: string
  image_url: string
  image_path: string
}

export interface WindowInfo {
  title: string
  hwnd: number | null
  width: number
  height: number
  matched: boolean
  stub: boolean
}

export interface CaptureResult {
  png_base64: string | null
  metadata: { origin_x: number; origin_y: number; window_x: number; window_y: number; offset_x: number; offset_y: number; width: number; height: number }
  mode: 'window' | 'screen_canvas'
  window_count: number
  stub: boolean
  error: string
}
