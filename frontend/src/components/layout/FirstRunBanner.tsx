import { useEffect, useState } from 'react'
import { Info, X } from 'lucide-react'
import { useAppStore } from '../../stores/app'

const DISMISS_KEY = 'smartaccess.firstRunDismissed'

/** 尚未创建 .env 时提示用户去设置页；关闭后本次不再显示。 */
export function FirstRunBanner({ onGoToSettings }: { onGoToSettings: () => void }) {
  const envExists = useAppStore((state) => state.bootstrap?.env_file_exists)
  const [dismissed, setDismissed] = useState(() => window.localStorage.getItem(DISMISS_KEY) === '1')
  useEffect(() => {
    if (envExists) window.localStorage.removeItem(DISMISS_KEY)
  }, [envExists])
  if (envExists !== false || dismissed) return null
  return (
    <div className="mx-5 mt-4 flex items-start gap-2 rounded-lg border border-warning/30 bg-warning-soft px-3 py-2 text-sm text-fg">
      <Info className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
      <div className="flex-1">尚未创建配置文件 .env，当前各服务运行在模拟模式，无法截图、识别和连接平台。</div>
      <button type="button" className="text-xs font-medium text-warning hover:underline" onClick={onGoToSettings}>
        去设置
      </button>
      <button
        type="button"
        aria-label="关闭"
        className="text-fg-subtle hover:text-fg"
        onClick={() => {
          window.localStorage.setItem(DISMISS_KEY, '1')
          setDismissed(true)
        }}
      >
        <X className="h-4 w-4" />
      </button>
    </div>
  )
}
