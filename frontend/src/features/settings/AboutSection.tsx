import { useState } from 'react'
import { Download, ExternalLink, FolderOpen, History, RefreshCw } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/Dialog'
import { api } from '../../lib/api'
import { describeProgress } from '../../lib/updates'
import { useAppStore } from '../../stores/app'
import { useUiStore } from '../../stores/ui'

/** 关于与更新：版本信息、检查/自动更新/手动下载、打开配置目录、导入旧工作区。检查结果与下载进度都和启动横幅共用同一份状态。 */
export function AboutSection({ envFileDir }: { envFileDir: string }) {
  const bootstrap = useAppStore((state) => state.bootstrap)
  const result = useAppStore((state) => state.update)
  const checkUpdate = useAppStore((state) => state.checkUpdate)
  const startAutoUpdate = useAppStore((state) => state.autoUpdate)
  const progress = useAppStore((state) => state.updateProgress)
  const starting = useAppStore((state) => state.updateStarting)
  const notify = useUiStore((state) => state.notify)
  const [checking, setChecking] = useState(false)
  const [confirmImport, setConfirmImport] = useState(false)
  const shown = progress?.state === 'downloading' ? describeProgress(progress) : null
  const done = progress?.state === 'done'
  // 准备、下载、启动安装三个阶段都不允许再点，避免重复触发
  const busy = starting || shown !== null || done

  const check = async () => {
    setChecking(true)
    try {
      await checkUpdate()
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    } finally {
      setChecking(false)
    }
  }

  const autoUpdate = async () => {
    if (!result?.latest) return
    try {
      await startAutoUpdate(result.latest.version)
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const openPath = async (path: string) => {
    try {
      await api.post('/api/shell/open-path', { path })
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'warning')
    }
  }

  const importLegacy = async () => {
    setConfirmImport(false)
    try {
      // 先让用户确认旧工作区位置：升级到 v2 后数据目录变了，旧数据可能在安装目录或别处
      const picked = await api.post<{ path: string | null }>('/api/shell/pick-path', { kind: 'dir', title: '选择 v1.x 的旧 workspace 目录' })
      if (!picked.path) return
      const report = await api.post<{
        imported_anchors: number
        imported_workflows: number
        imported_templates: number
        skipped: string[]
      }>('/api/shell/import-legacy-workspace', { legacy_workspace: picked.path })
      notify(
        `已导入锚点 ${report.imported_anchors}、工作流 ${report.imported_workflows}、模板 ${report.imported_templates}，跳过 ${report.skipped.length} 个文件`,
        'success',
      )
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-4 rounded-lg border border-border bg-surface p-4">
        <div className="flex h-14 w-14 items-center justify-center rounded-lg bg-fg text-lg font-bold text-white">SA</div>
        <div className="min-w-0 flex-1">
          <div className="text-lg font-semibold">{bootstrap?.app_name ?? 'SmartAccess'}</div>
          <div className="text-sm text-fg-muted">实验室桌面执行端</div>
        </div>
        <div className="text-right text-sm text-fg-muted">
          <div className="text-base font-semibold text-fg">{bootstrap?.version_display ?? 'v-'}</div>
          <div className="text-xs">
            {bootstrap?.release_channel} · {bootstrap?.release_date}
          </div>
        </div>
      </div>

      <div className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-surface">
        <div className="flex items-center justify-between gap-4 px-4 py-3">
          <div className="min-w-0">
            <div className="text-sm text-fg">检查更新</div>
            {shown ? (
              <div className="mt-1 flex items-center gap-2 text-xs text-fg-muted">
                <span className="shrink-0">正在下载安装包：{shown.text}（{shown.percent}%），完成后自动安装并重新打开</span>
                <span className="h-1 w-40 shrink-0 overflow-hidden rounded-full bg-subtle">
                  <span className="block h-full rounded-full bg-accent transition-[width] duration-300" style={{ width: `${shown.percent}%` }} />
                </span>
              </div>
            ) : done ? (
              <div className="mt-1 text-xs text-fg-muted">安装包下载完成，正在启动安装程序…</div>
            ) : starting ? (
              <div className="mt-1 text-xs text-fg-muted">正在准备下载安装包…</div>
            ) : result ? (
              <div className="text-xs text-fg-muted">{result.message}</div>
            ) : null}
          </div>
          <div className="flex shrink-0 gap-2">
            {result && !result.up_to_date && result.latest ? (
              <>
                {result.can_apply ? (
                  <Button variant="primary" size="sm" disabled={busy} onClick={() => void autoUpdate()}>
                    <Download className="h-3.5 w-3.5" />
                    {shown ? `下载中 ${shown.percent}%` : done ? '正在启动安装' : starting ? '准备中' : '自动更新'}
                  </Button>
                ) : null}
                <Button size="sm" disabled={busy} onClick={() => void openPath(result.latest?.download_url ?? '')}>
                  <ExternalLink className="h-3.5 w-3.5" />
                  手动下载
                </Button>
              </>
            ) : null}
            <Button size="sm" disabled={checking || busy} onClick={() => void check()}>
              <RefreshCw className={checking ? 'h-3.5 w-3.5 animate-spin' : 'h-3.5 w-3.5'} />
              {checking ? '检查中' : '检查更新'}
            </Button>
          </div>
        </div>
        <div className="flex items-center justify-between gap-4 px-4 py-3">
          <div>
            <div className="text-sm text-fg">打开配置目录</div>
            <div className="text-xs text-fg-muted">{envFileDir}</div>
          </div>
          <Button size="sm" onClick={() => void openPath(envFileDir)}>
            <FolderOpen className="h-3.5 w-3.5" />
            打开
          </Button>
        </div>
        <div className="flex items-center justify-between gap-4 px-4 py-3">
          <div>
            <div className="text-sm text-fg">导入旧工作区</div>
            <div className="text-xs text-fg-muted">从 v1.x 的 workspace 目录导入可兼容的锚点、工作流与模板（升级到 v2 后数据目录已变更）</div>
          </div>
          <Button size="sm" onClick={() => setConfirmImport(true)}>
            <History className="h-3.5 w-3.5" />
            导入
          </Button>
        </div>
      </div>
      <ConfirmDialog
        open={confirmImport}
        onOpenChange={setConfirmImport}
        title="导入旧工作区"
        message="接下来选择 v1.x 的旧 workspace 目录（通常在旧版安装目录下），导入可兼容的数据，已存在的文件会跳过。继续？"
        confirmLabel="选择目录"
        onConfirm={() => void importLegacy()}
      />
    </div>
  )
}
