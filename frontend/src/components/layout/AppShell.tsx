import { useEffect, useMemo } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router'
import { LoginDialog } from '../../features/auth/LoginDialog'
import { api, PLATFORM_UNAUTHORIZED_EVENT } from '../../lib/api'
import { connectWs } from '../../lib/ws'
import { useAppStore } from '../../stores/app'
import { useRunsStore } from '../../stores/runs'
import { useUiStore } from '../../stores/ui'
import type { AuthStatus } from '../../types/api'
import { FirstRunBanner } from './FirstRunBanner'
import { PlatformAuthBanner } from './PlatformAuthBanner'
import { RunStatusBar } from './RunStatusBar'
import { Sidebar } from './Sidebar'
import { Toasts } from './Toasts'
import { UpdateBanner } from './UpdateBanner'

/** 轮询平台认证状态的间隔，与后台心跳周期一致。 */
const PLATFORM_AUTH_POLL_MS = 30_000

/** 应用外壳：侧栏 + 内容区（页面自行控制布局）+ 首次引导横幅 + 更新提醒 + 运行状态条 + 通知。 */
export function AppShell() {
  const navigate = useNavigate()
  const location = useLocation()
  const loadBootstrap = useAppStore((state) => state.loadBootstrap)
  const checkUpdate = useAppStore((state) => state.checkUpdate)
  const applySnapshot = useRunsStore((state) => state.applySnapshot)
  const applyEvent = useRunsStore((state) => state.applyEvent)
  const applyConfirmation = useRunsStore((state) => state.applyConfirmation)
  const setStatus = useAppStore((state) => state.setStatus)
  const refreshStatus = useAppStore((state) => state.refreshStatus)
  const loginDialogOpen = useAppStore((state) => state.loginDialogOpen)
  const closeLoginDialog = useAppStore((state) => state.closeLoginDialog)
  const notify = useUiStore((state) => state.notify)

  useEffect(() => {
    void loadBootstrap()
    return connectWs((message) => {
      if (message.type === 'snapshot') {
        applySnapshot(message.sessions, message.confirmations, message.runtime_status)
        if (message.runtime_status) setStatus(message.runtime_status)
      } else if (message.type === 'event') {
        applyEvent(message.event)
        if (message.event.name === 'template.published' || message.event.name === 'platform.sync.failed') void refreshStatus()
      } else if (message.type === 'confirmation.pending') {
        applyConfirmation(message.request, 'pending')
      } else if (message.type === 'confirmation.resolved') {
        applyConfirmation(message.request, 'resolved')
      }
    })
  }, [loadBootstrap, applySnapshot, applyEvent, applyConfirmation, setStatus, refreshStatus])

  // 启动后后台静默检查一次更新：有新版本时顶部提醒，检查失败（无网络等）不打扰
  useEffect(() => {
    void checkUpdate().catch(() => undefined)
  }, [checkUpdate])

  // 平台以 401 拒绝认证：请求失败时由 api.ts 派发事件；后台心跳、模板同步等静默失败由轮询发现。
  // 两种情况都只置位 platformAuthExpired，由顶部横幅常驻提示，重新登录成功后清除。
  useEffect(() => {
    const flag = () => {
      if (!useAppStore.getState().platformAuthExpired) useAppStore.getState().setPlatformAuthExpired(true)
    }
    const onUnauthorized = () => flag()
    window.addEventListener(PLATFORM_UNAUTHORIZED_EVENT, onUnauthorized)
    const timer = window.setInterval(() => {
      void api
        .get<AuthStatus>('/api/auth/status')
        .then((status) => {
          if (!status.platform_unauthorized) return
          const first = !useAppStore.getState().platformAuthExpired
          flag()
          // 后台任务发现的过期没有页面级报错，补一条带「重新登录」按钮的通知
          if (first) {
            const loggedIn = useAppStore.getState().bootstrap?.logged_in ?? false
            notify(loggedIn ? '平台登录已过期，请重新登录' : '尚未登录平台，请先登录', 'danger', {
              label: loggedIn ? '重新登录' : '去登录',
              onClick: () => useAppStore.getState().openLoginDialog(),
            })
          }
        })
        .catch(() => undefined)
    }, PLATFORM_AUTH_POLL_MS)
    return () => {
      window.removeEventListener(PLATFORM_UNAUTHORIZED_EVENT, onUnauthorized)
      window.clearInterval(timer)
    }
  }, [notify])

  // 桌面软件不应被 Ctrl+滚轮整体缩放；画布等组件自己监听 wheel 做局部缩放
  useEffect(() => {
    const block = (event: WheelEvent) => {
      if (event.ctrlKey) event.preventDefault()
    }
    window.addEventListener('wheel', block, { passive: false })
    return () => window.removeEventListener('wheel', block)
  }, [])

  // 原生壳（悬浮条、置顶告警）通过该事件让前端切换路由
  useEffect(() => {
    const handler = (event: Event) => {
      const path = (event as CustomEvent<{ path?: string }>).detail?.path
      if (path) navigate(path)
    }
    window.addEventListener('smartaccess:navigate', handler)
    return () => window.removeEventListener('smartaccess:navigate', handler)
  }, [navigate])

  const section = useMemo(() => routeSection(location.pathname), [location.pathname])

  return (
    <div className="flex h-full min-h-0 bg-surface text-fg">
      {location.pathname.startsWith('/settings') ? null : <Sidebar currentPath={location.pathname} onNavigate={(path) => navigate(path)} />}
      <main className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <FirstRunBanner onGoToSettings={() => navigate('/settings/basic')} />
        <PlatformAuthBanner />
        <UpdateBanner />
        <RunStatusBar onClick={() => navigate('/monitoring')} />
        <div className="flex min-h-0 flex-1 flex-col">
          <Outlet key={section} />
        </div>
      </main>
      <LoginDialog open={loginDialogOpen} onOpenChange={closeLoginDialog} />
      <Toasts />
    </div>
  )
}

function routeSection(pathname: string): string {
  const [, first] = pathname.split('/')
  return first ?? ''
}
