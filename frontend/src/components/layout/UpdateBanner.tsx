import { Download, ExternalLink } from 'lucide-react'
import { Button } from '../ui/Button'
import { api } from '../../lib/api'
import { describeProgress } from '../../lib/updates'
import { useAppStore } from '../../stores/app'
import { useUiStore } from '../../stores/ui'

/** 启动时检查到新版本：顶部横幅提醒，可点「稍后」关掉；关掉后设置入口仍保留红点。自动更新时显示下载进度。 */
export function UpdateBanner() {
  const update = useAppStore((state) => state.update)
  const dismissed = useAppStore((state) => state.updateDismissed)
  const dismissUpdate = useAppStore((state) => state.dismissUpdate)
  const autoUpdate = useAppStore((state) => state.autoUpdate)
  const progress = useAppStore((state) => state.updateProgress)
  const starting = useAppStore((state) => state.updateStarting)
  const versionDisplay = useAppStore((state) => state.bootstrap?.version_display ?? '')
  const notify = useUiStore((state) => state.notify)
  const shown = progress?.state === 'downloading' ? describeProgress(progress) : null
  const done = progress?.state === 'done'
  // 准备、下载、启动安装三个阶段都不允许再点，避免重复触发
  const busy = starting || shown !== null || done

  if (!update || update.up_to_date || !update.latest || dismissed) return null
  const latest = update.latest
  const message = shown
    ? `正在下载 v${latest.version} 安装包：${shown.text}（${shown.percent}%），下载完成后会自动安装并重新打开`
    : done
      ? '安装包下载完成，正在启动安装程序…'
      : starting
        ? `正在准备下载 v${latest.version} 安装包…`
        : `发现新版本 v${latest.version}，当前 ${versionDisplay || `v${update.current}`}。`

  const run = async () => {
    try {
      await autoUpdate(latest.version)
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const openDownload = async () => {
    try {
      await api.post('/api/shell/open-path', { path: latest.download_url })
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'warning')
    }
  }

  return (
    <div className="relative flex shrink-0 items-center gap-2 border-b border-accent/30 bg-accent-soft px-6 py-1.5 text-sm text-fg">
      <Download className="h-4 w-4 shrink-0 text-accent" />
      <div className="min-w-0 flex-1 truncate">{message}</div>
      <div className="flex shrink-0 items-center gap-2">
        {update.can_apply ? (
          <Button size="sm" variant="primary" disabled={busy} onClick={() => void run()}>
            <Download className="h-3.5 w-3.5" />
            {shown ? `下载中 ${shown.percent}%` : done ? '正在启动安装' : starting ? '准备中' : '自动更新'}
          </Button>
        ) : null}
        <Button size="sm" disabled={busy} onClick={() => void openDownload()}>
          <ExternalLink className="h-3.5 w-3.5" />
          手动下载
        </Button>
        <button type="button" disabled={busy} className="px-1 text-xs text-fg-muted hover:text-fg disabled:opacity-50" onClick={dismissUpdate}>
          稍后
        </button>
      </div>
      {shown ? (
        <div className="absolute inset-x-0 bottom-0 h-1 overflow-hidden bg-subtle">
          <div className="h-full bg-accent transition-[width] duration-300" style={{ width: `${shown.percent}%` }} />
        </div>
      ) : null}
    </div>
  )
}
