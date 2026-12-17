import { create } from 'zustand'
import type { Tone } from '../lib/format'

export interface Toast {
  id: number
  message: string
  tone: Tone
  action?: { label: string; onClick: () => void }
}

interface UiState {
  toasts: Toast[]
  sidebarCollapsed: boolean
  notify: (message: string, tone?: Tone, action?: Toast['action']) => void
  dismissToast: (id: number) => void
  toggleSidebar: () => void
}

const STORAGE_KEY = 'smartaccess.sidebarCollapsed'

function readCollapsed(): boolean {
  return window.localStorage.getItem(STORAGE_KEY) === '1'
}

let nextId = 1

export const useUiStore = create<UiState>((set) => ({
  toasts: [],
  sidebarCollapsed: readCollapsed(),
  notify: (message, tone = 'info', action) => {
    const id = nextId++
    set((state) => ({ toasts: [...state.toasts, { id, message, tone, action }] }))
    window.setTimeout(() => set((state) => ({ toasts: state.toasts.filter((toast) => toast.id !== id) })), 4000)
  },
  dismissToast: (id) => set((state) => ({ toasts: state.toasts.filter((toast) => toast.id !== id) })),
  toggleSidebar: () =>
    set((state) => {
      const collapsed = !state.sidebarCollapsed
      window.localStorage.setItem(STORAGE_KEY, collapsed ? '1' : '0')
      return { sidebarCollapsed: collapsed }
    }),
}))
