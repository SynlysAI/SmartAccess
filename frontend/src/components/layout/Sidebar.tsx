import { useState } from 'react'
import { Activity, Crosshair, Database, Layers, LayoutDashboard, ListOrdered, LogIn, LogOut, Minus, PanelLeft, Settings, UserRound, type LucideIcon } from 'lucide-react'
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
]

/** 左侧导航：品牌区、分组导航、底部一个设置按钮（托盘可用时附带缩到托盘）。 */
export function Sidebar({ currentPath, onNavigate }: { currentPath: string; onNavigate: (path: string) => void }) {
  const collapsed = useUiStore((state) => state.sidebarCollapsed)
  const toggleSidebar = useUiStore((state) => state.toggleSidebar)
  const bootstrap = useAppStore((state) => state.bootstrap)
  const notify = useUiStore((state) => state.notify)
  const openLoginDialog = useAppStore((state) => state.openLoginDialog)
  const logout = useAppStore((state) => state.logout)
  const [loggingOut, setLoggingOut] = useState(false)
  const username = bootstrap?.logged_in ? bootstrap.user?.username : ''
  const updateAvailable = useAppStore((state) => state.update?.up_to_date === false)
  const isActive = (path: string) => currentPath === path || currentPath.startsWith(`${path}/`)
  const settingsActive = currentPath.startsWith('/settings')
  const version = bootstrap?.version_display ?? ''

  const hideToTray = async () => {
    try {
      await api.post('/api/shell/hide-to-tray')
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'warning')
    }
  }

  /** 退出登录：成功后 store 只刷新启动信息（不弹登录框）；失败只提示，不动当前登录态。 */
  const handleLogout = async () => {
    if (loggingOut) return
    setLoggingOut(true)
    try {
      await logout()
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    } finally {
      setLoggingOut(false)
    }
  }

  const iconButton =
    'flex h-8 w-8 items-center justify-center rounded-md text-fg-muted transition-colors hover:bg-subtle hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40'

  return (
    <aside
      className={cn(
        'flex h-full shrink-0 flex-col border-r border-border bg-bg',
        collapsed ? 'w-[60px]' : 'w-[232px]',
      )}
    >
      {collapsed ? (
        <div className="flex h-12 items-center justify-center">
          <button type="button" aria-label="展开侧栏" title="展开侧栏" onClick={toggleSidebar} className={iconButton}>
            <PanelLeft className="h-4 w-4" />
          </button>
        </div>
      ) : (
        <div className="flex h-12 items-center gap-2 px-3">
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-fg text-xs font-bold text-white">SA</div>
          <div className="min-w-0 flex-1 leading-tight">
            <div className="truncate text-sm font-semibold">SmartAccess</div>
            <div className="truncate text-xs text-fg-subtle">{version}</div>
          </div>
          <button type="button" aria-label="收起侧栏" title="收起侧栏" onClick={toggleSidebar} className={cn(iconButton, 'h-7 w-7')}>
            <PanelLeft className="h-4 w-4" />
          </button>
        </div>
      )}

      <nav className="flex-1 overflow-y-auto px-2 py-3">
        {GROUPS.map((group) => (
          <div key={group.title} className="mb-4">
            {collapsed ? <div className="mx-auto mb-1 h-px w-6 bg-border" /> : <div className="mb-1 px-2.5 text-xs text-fg-subtle">{group.title}</div>}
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

      <div className={cn('flex items-center gap-1 border-t border-border p-2', collapsed && 'flex-col')}>
        <Tooltip content={username ? `${username}（重新登录 / 切换账号）` : '登录'}>
          <button
            type="button"
            aria-label={username || '登录'}
            title={username ? `${username}（重新登录 / 切换账号）` : '登录'}
            onClick={() => {
              // 没有平台地址就没有可登录的平台，提示先去配置
              if (!bootstrap?.login_available) {
                notify('请先在系统设置配置平台地址', 'warning')
                return
              }
              // 已登录时也能打开：登录 token 过期后需要重新登录，或换另一个账号
              openLoginDialog()
            }}
            className={cn('flex h-8 min-w-0 items-center gap-2 rounded-md px-2 text-sm text-fg-muted hover:bg-subtle hover:text-fg', collapsed ? 'w-8 justify-center px-0' : 'flex-1')}
          >
            {username ? <UserRound className="h-4 w-4 shrink-0" /> : <LogIn className="h-4 w-4 shrink-0" />}
            {collapsed ? null : <span className="truncate">{username || '登录'}</span>}
          </button>
        </Tooltip>
        {username ? (
          <Tooltip content="退出登录">
            <button
              type="button"
              aria-label="退出登录"
              title="退出登录"
              disabled={loggingOut}
              onClick={() => void handleLogout()}
              className={iconButton}
            >
              <LogOut className="h-4 w-4" strokeWidth={1.75} />
            </button>
          </Tooltip>
        ) : null}
        <Tooltip content="系统设置">
          <button
            type="button"
            aria-label="系统设置"
            title="系统设置"
            onClick={() => onNavigate('/settings/basic')}
            className={cn(iconButton, 'relative', settingsActive && 'bg-subtle text-fg')}
          >
            <Settings className="h-4 w-4" strokeWidth={1.75} />
            {updateAvailable ? <span aria-hidden className="absolute right-1 top-1 h-1.5 w-1.5 rounded-full bg-accent" /> : null}
          </button>
        </Tooltip>
        {bootstrap?.tray_available ? (
          <Tooltip content="缩到托盘">
            <button type="button" aria-label="缩到托盘" title="缩到托盘" onClick={() => void hideToTray()} className={iconButton}>
              <Minus className="h-4 w-4" />
            </button>
          </Tooltip>
        ) : null}
      </div>
    </aside>
  )
}
