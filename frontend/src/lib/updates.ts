import { api } from './api'
import type { UpdateProgress } from '../types/api'

const POLL_INTERVAL_MS = 500

/** 启动后台下载并轮询进度直到完成，随后安装并退出；安装向导会等主程序退出后覆盖安装目录并重新打开软件。 */
export async function downloadAndInstall(version: string, onProgress?: (progress: UpdateProgress) => void): Promise<void> {
  await api.post('/api/updates/download', { version })
  for (;;) {
    const progress = await api.get<UpdateProgress>('/api/updates/progress')
    onProgress?.(progress)
    if (progress.state === 'done') {
      if (!progress.path) throw new Error('下载完成但没有拿到安装包路径')
      await api.post('/api/updates/install', { path: progress.path })
      return
    }
    if (progress.state === 'error') throw new Error(progress.error || '下载更新失败')
    if (progress.state === 'idle') throw new Error('下载没有开始，请重试')
    await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS))
  }
}

/** 进度的百分比与「已下载 / 总大小」文本；总大小未知时只显示已下载。 */
export function describeProgress(progress: UpdateProgress): { percent: number; text: string } {
  const percent = progress.total > 0 ? Math.min(100, Math.floor((progress.received / progress.total) * 100)) : 0
  const received = formatMb(progress.received)
  const text = progress.total > 0 ? `${received} / ${formatMb(progress.total)} MB` : `${received} MB`
  return { percent, text }
}

function formatMb(bytes: number): string {
  const mb = bytes / 1024 / 1024
  return mb >= 100 ? mb.toFixed(0) : mb.toFixed(1)
}
