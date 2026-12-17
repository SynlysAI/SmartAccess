import { create } from 'zustand'
import { api } from '../lib/api'
import type { Bootstrap, RuntimeStatus } from '../types/api'

interface AppState {
  bootstrap: Bootstrap | null
  status: RuntimeStatus | null
  error: string | null
  loadBootstrap: () => Promise<void>
  refreshStatus: () => Promise<void>
  setStatus: (status: RuntimeStatus) => void
}

export const useAppStore = create<AppState>((set) => ({
  bootstrap: null,
  status: null,
  error: null,
  loadBootstrap: async () => {
    try {
      const [bootstrap, status] = await Promise.all([
        api.get<Bootstrap>('/api/bootstrap'),
        api.get<RuntimeStatus>('/api/status').catch(() => null),
      ])
      set({ bootstrap, status, error: null })
    } catch (error) {
      set({ error: error instanceof Error ? error.message : String(error) })
    }
  },
  refreshStatus: async () => {
    const status = await api.get<RuntimeStatus>('/api/status').catch(() => null)
    if (status) set({ status })
  },
  setStatus: (status) => set({ status }),
}))
