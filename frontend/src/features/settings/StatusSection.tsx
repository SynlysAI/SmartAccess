import { api } from '../../lib/api'
import { useEffect, useState, type ReactNode } from 'react'
import { useAppStore } from '../../stores/app'
import type { SettingsResponse } from './settingsTypes'

const ROWS: { label: string; value: (status: NonNullable<ReturnType<typeof useAppStore.getState>['status']>) => string }[] = [
  { label: '自动化', value: (status) => status.automation_provider },
  { label: 'OCR', value: (status) => status.ocr_mode },
  { label: '平台', value: (status) => status.platform_provider },
  { label: 'AI 文字', value: (status) => `${status.ai_text_provider}` },
  { label: 'AI 多模态', value: (status) => `${status.ai_vision_provider}` },
]

function Row({ label, value, mono = false }: { label: string; value: ReactNode; mono?: boolean }) {
  return (
    <div className="flex items-start justify-between gap-6 px-4 py-2.5">
      <div className="shrink-0 text-sm text-fg-muted">{label}</div>
      <div className={`min-w-0 truncate text-right text-sm text-fg ${mono ? 'font-mono text-xs leading-5' : ''}`} title={typeof value === 'string' ? value : undefined}>
        {value}
      </div>
    </div>
  )
}

/** 系统状态：工作区、执行端、登录用户与各提供方的当前生效值。 */
export function StatusSection({ data }: { data: SettingsResponse | null }) {
  const status = useAppStore((state) => state.status)
  const [bootstrap, setBootstrap] = useState<{ app_name: string; version_display: string; release_channel: string; release_date: string; host: string; tray_available: boolean; device_id: string; user: { username: string; role: string; organization: string } | null } | null>(null)
  useEffect(() => {
    api
      .get<typeof bootstrap>('/api/bootstrap')
      .then(setBootstrap)
      .catch(() => setBootstrap(null))
  }, [])

  return (
    <div className="space-y-4">
      <div className="overflow-hidden rounded-lg border border-border bg-surface">
        <div className="border-b border-border px-4 py-3">
          <div className="text-base font-semibold">运行环境</div>
          <div className="text-xs text-fg-muted">当前执行端的身份、工作区与宿主信息</div>
        </div>
        <div className="divide-y divide-border">
          <Row label="应用" value={`${bootstrap?.app_name ?? 'SmartAccess'} ${bootstrap?.version_display ?? ''}`} />
          <Row label="发布阶段" value={`${bootstrap?.release_channel ?? '-'} · ${bootstrap?.release_date ?? '-'}`} />
          <Row label="执行端设备 ID" value={bootstrap?.device_id || '未配置'} mono />
          <Row label="登录用户" value={bootstrap?.user?.username ? `${bootstrap.user.username}${bootstrap.user.role ? ` · ${bootstrap.user.role}` : ''}` : '未登录'} />
          <Row label="界面宿主" value={bootstrap?.host === 'qt' ? '桌面窗口' : '浏览器'} />
          <Row label="系统托盘" value={bootstrap?.tray_available ? '可用' : '不可用'} />
          <Row label="工作区" value={data?.workspace_dir ?? '-'} mono />
          <Row label=".env 文件" value={data?.env_file ?? '-'} mono />
          <Row label="用户设置文件" value={data?.user_settings_path ?? '-'} mono />
        </div>
      </div>
      <div className="overflow-hidden rounded-lg border border-border bg-surface">
        <div className="border-b border-border px-4 py-3">
          <div className="text-base font-semibold">服务提供方</div>
          <div className="text-xs text-fg-muted">当前进程中各服务实际使用的提供方；修改配置后需重启软件才会变化</div>
        </div>
        <div className="divide-y divide-border">
          {ROWS.map((row) => (
            <Row key={row.label} label={row.label} value={status ? row.value(status) : '-'} />
          ))}
        </div>
      </div>
    </div>
  )
}
