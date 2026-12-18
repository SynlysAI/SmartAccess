import { create } from 'zustand'
import { api } from '../lib/api'
import type { Bootstrap, RuntimeStatus } from '../types/api'

interface AppState {
  bootstrap: Bootstrap | null
  status: RuntimeStatus | null
  error: string | null
  /** 首次 bootstrap 尚未返回；为 true 时不要渲染登录页，避免闪一下 */
  booting: boolean
  loadBootstrap: () => Promise<void>
  /** 网页化登录：成功后重新拉 bootstrap 以进入主界面；错误以消息抛出 */
  login: (username: string, password: string) => Promise<void>
  refreshStatus: () => Promise<void>
  setStatus: (status: RuntimeStatus) => void
}

export const useAppStore = create<AppState>((set) => ({
  bootstrap: null,
  status: null,
  error: null,
  booting: true,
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
}))
