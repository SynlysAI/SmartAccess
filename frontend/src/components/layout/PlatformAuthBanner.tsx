import { LogIn, ShieldAlert } from 'lucide-react'
import { useAppStore } from '../../stores/app'
import { Button } from '../ui/Button'

/** 平台以 401 拒绝认证（登录已过期或尚未登录）时的常驻提示，带「重新登录」按钮。 */
export function PlatformAuthBanner() {
  const expired = useAppStore((state) => state.platformAuthExpired)
  const loggedIn = useAppStore((state) => state.bootstrap?.logged_in ?? false)
  const loginAvailable = useAppStore((state) => state.bootstrap?.login_available ?? false)
  const openLoginDialog = useAppStore((state) => state.openLoginDialog)

  if (!expired) return null
  return (
    <div className="flex shrink-0 items-center gap-2 border-b border-danger/30 bg-danger-soft px-6 py-1.5 text-sm text-fg">
      <ShieldAlert className="h-4 w-4 shrink-0 text-danger" />
      <div className="min-w-0 flex-1 truncate">
        {loggedIn
          ? '平台登录已过期：发布设备、同步模板、上报心跳等操作都会失败。'
          : '尚未登录平台：发布设备、同步模板、上报心跳等操作都会失败。'}
      </div>
      {loginAvailable ? (
        <Button size="sm" variant="primary" onClick={openLoginDialog}>
          <LogIn className="h-3.5 w-3.5" />
          {loggedIn ? '重新登录' : '去登录'}
        </Button>
      ) : (
        <span className="shrink-0 text-xs text-fg-muted">请先在系统设置配置平台地址</span>
      )}
    </div>
  )
}
