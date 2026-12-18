export interface SettingFieldMeta {
  key: string
  section: string
  label: string
  kind: string
}

export type Values = Record<string, string>

export interface SettingsResponse {
  values: Values
  options: Record<string, string[]>
  fields: Record<string, SettingFieldMeta>
  editable_keys: string[]
  advanced_keys: string[]
  restart_required_keys: string[]
  hot_apply_keys: string[]
  env_file: string
  env_file_exists: boolean
  workspace_dir: string
  user_settings_path: string
}
