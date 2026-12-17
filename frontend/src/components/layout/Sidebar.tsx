import { Activity, Crosshair, Database, Layers, LayoutDashboard, ListOrdered, Minus, PanelLeft, Settings, type LucideIcon } from 'lucide-react'
import { api } from '../../lib/api'
import { cn } from '../../lib/cn'
import { useAppStore } from '../../stores/app'
import { useUiStore } from '../../stores/ui'
import { Tooltip } from '../ui/Tabs'

interface NavItem {
  path: string
  label: string
  icon: LucideIcon
}

interface NavGroup {
  title: string
  items: NavItem[]
}

const GROUPS: NavGroup[] = [
  {
    title: '配置',
    items: [
      { path: '/devices', label: '设备接入', icon: Crosshair },
      { path: '/workflows', label: '工作流', icon: ListOrdered },
      { path: '/templates', label: '模板/平台', icon: Layers },
    ],
  },
  {
    title: '运行',
    items: [
      { path: '/monitoring', label: '运行监控', icon: Activity },
      { path: '/overview', label: '运行概览', icon: LayoutDashboard },
    ],
  },
  { title: '数据', items: [{ path: '/collection', label: '数据采集', icon: Database }] },
  { title: '其他', items: [{ path: '/settings', label: '系统设置', icon: Settings }] },
]

export function Sidebar({ currentPath, onNavigate }: { currentPath: string; onNavigate: (path: string) => void }) {
  const collapsed = useUiStore((state) => state.sidebarCollapsed)
  const toggleSidebar = useUiStore((state) => state.toggleSidebar)
  const bootstrap = useAppStore((state) => state.bootstrap)
  const notify = useUiStore((state) => state.notify)
  const isActive = (path: string) => currentPath === path || currentPath.startsWith(`${path}/`)
  const version = bootstrap?.version_display ?? ''
  const connected = Boolean(bootstrap?.user?.username)

  const hideToTray = async () => {
    try {
      await api.post('/api/shell/hide-to-tray')
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'warning')
    }
  }

  return (
    <aside className={cn('flex h-full shrink-0 flex-col border-r border-border bg-bg transition-[width] duration-200', collapsed ? 'w-[60px]' : 'w-[232px]')}>
      <div className={cn('flex h-12 items-center gap-2 px-3', collapsed && 'flex-col justify-center gap-1 px-0 py-2')}>
        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-fg text-xs font-bold text-white">SA</div>
        {!collapsed ? (
          <div className="min-w-0 flex-1 leading-tight">
            <div className="truncate text-sm font-semibold">SmartAccess</div>
            <div className="truncate text-xs text-fg-subtle">{version}</div>
          </div>
        ) : null}
        <button
          type="button"
          aria-label={collapsed ? '展开侧栏' : '收起侧栏'}
          onClick={toggleSidebar}
          className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-fg-subtle hover:bg-subtle hover:text-fg"
        >
          <PanelLeft className="h-4 w-4" />
        </button>
      </div>
      <nav className="flex-1 overflow-y-auto px-2 py-2">
        {GROUPS.map((group) => (
          <div key={group.title} className="mb-3">
            {collapsed ? (
              <div className="mx-auto mb-1 h-px w-6 bg-border" />
            ) : (
              <div className="mb-1 px-2.5 text-xs text-fg-subtle">{group.title}</div>
            )}
            {group.items.map((item) => {
              const active = isActive(item.path)
              const Icon = item.icon
              const button = (
                <button
                  type="button"
                  onClick={() => onNavigate(item.path)}
                  className={cn(
                    'flex h-8 w-full items-center gap-2.5 rounded-md px-2.5 text-left text-sm text-fg-muted transition-colors hover:bg-subtle hover:text-fg',
                    active && 'bg-subtle font-medium text-fg',
                    collapsed && 'justify-center px-0',
                  )}
                >
                  <Icon className="h-4 w-4 shrink-0" strokeWidth={1.75} />
                  {collapsed ? null : <span className="truncate">{item.label}</span>}
                </button>
              )
              return collapsed ? (
                <Tooltip key={item.path} content={item.label}>
                  {button}
                </Tooltip>
              ) : (
                <span key={item.path} className="block">
                  {button}
                </span>
              )
            })}
          </div>
        ))}
      </nav>
      {!collapsed ? (
        <div className="m-2 rounded-lg border border-border bg-surface p-2.5">
          <div className="text-xs text-fg-subtle">执行端</div>
          <div className="truncate text-sm font-medium" title={bootstrap?.device_id}>
            {bootstrap?.device_id || '未配置设备 ID'}
          </div>
          <div className="mt-1.5 flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-xs text-fg-muted">
              <span className={cn('h-1.5 w-1.5 rounded-full', connected ? 'bg-success' : 'bg-fg-subtle')} />
              {connected ? '已登录平台' : '未登录平台'}
            </span>
            {bootstrap?.tray_available ? (
              <Tooltip content="缩到托盘">
                <button
                  type="button"
                  aria-label="缩到托盘"
                  onClick={() => void hideToTray()}
                  className="flex h-6 w-6 items-center justify-center rounded-md text-fg-muted hover:bg-subtle hover:text-fg"
                >
                  <Minus className="h-4 w-4" />
                </button>
              </Tooltip>
            ) : null}
          </div>
        </div>
      ) : null}
    </aside>
  )
}
