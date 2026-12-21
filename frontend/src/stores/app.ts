import { create } from 'zustand'
import { api } from '../lib/api'
import { downloadAndInstall } from '../lib/updates'
import type { Bootstrap, RuntimeStatus, UpdateCheck, UpdateProgress } from '../types/api'

interface AppState {
  bootstrap: Bootstrap | null
  status: RuntimeStatus | null
  error: string | null
  /** 首次 bootstrap 尚未返回；为 true 时不要渲染登录页，避免闪一下 */
  booting: boolean
  /** 最近一次检查更新的结果；为 null 表示本次启动还没检查成功 */
  update: UpdateCheck | null
  /** 用户点「稍后」关掉更新横幅；只对本次运行有效，下次启动仍会提醒 */
  updateDismissed: boolean
  /** 自动更新的下载进度；开始下载后非 null，横幅与设置页共用；失败时停在 error 状态 */
  updateProgress: UpdateProgress | null
  loadBootstrap: () => Promise<void>
  /** 网页化登录：成功后重新拉 bootstrap 以进入主界面；错误以消息抛出 */
  login: (username: string, password: string) => Promise<void>
  refreshStatus: () => Promise<void>
  setStatus: (status: RuntimeStatus) => void
  /** 向后端检查最新版本并保存结果；失败以消息抛出，由调用方决定是否提示 */
  checkUpdate: () => Promise<void>
  dismissUpdate: () => void
  /** 启动自动更新：后台下载并把进度写进 updateProgress，完成后安装并退出；失败以消息抛出 */
  autoUpdate: (version: string) => Promise<void>
}

export const useAppStore = create<AppState>((set) => ({
  bootstrap: null,
  status: null,
  error: null,
  booting: true,
  update: null,
  updateDismissed: false,
  updateProgress: null,
  loadBootstrap: async () => {
    try {
      const bootstrap = await api.get<Bootstrap>('/api/bootstrap')
      // 运行时未装配时 /api/status 返回 503，属正常情况
      const status = bootstrap.runtime_ready ? await api.get<RuntimeStatus>('/api/status').catch(() => null) : null
      set({ bootstrap, status, error: null, booting: false })
    } catch (error) {
      set({ error: error instanceof Error ? error.message : String(error), booting: false })
    }
  },
  login: async (username, password) => {
    await api.post('/api/auth/login', { username, password })
    await useAppStore.getState().loadBootstrap()
  },
  refreshStatus: async () => {
    const status = await api.get<RuntimeStatus>('/api/status').catch(() => null)
    if (status) set({ status })
  },
  setStatus: (status) => set({ status }),
  checkUpdate: async () => {
    const update = await api.post<UpdateCheck>('/api/updates/check')
    set({ update })
  },
  dismissUpdate: () => set({ updateDismissed: true }),
  autoUpdate: async (version) => {
    await downloadAndInstall(version, (progress) => set({ updateProgress: progress }))
  },
}))
