import { api } from './api'

/** 下载指定版本并静默安装；安装脚本会等主程序退出后覆盖安装目录并重新打开软件。 */
export async function downloadAndInstall(version: string): Promise<void> {
  const downloaded = await api.post<{ ok: boolean; path: string }>('/api/updates/download', { version })
  await api.post('/api/updates/install', { path: downloaded.path })
}
