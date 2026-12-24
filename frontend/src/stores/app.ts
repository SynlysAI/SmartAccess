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
  /** 平台最近一次请求被 401 拒绝（登录已过期或尚未登录）；只由重新登录成功清除 */
  platformAuthExpired: boolean
  /** 登录对话框是否打开；侧栏按钮与「重新登录」提示共用 */
  loginDialogOpen: boolean
  /** 最近一次检查更新的结果；为 null 表示本次启动还没检查成功 */
  update: UpdateCheck | null
  /** 用户点「稍后」关掉更新横幅；只对本次运行有效，下次启动仍会提醒 */
  updateDismissed: boolean
  /** 自动更新的下载进度；开始下载后非 null，横幅与设置页共用；失败时清空，界面回到可重试状态 */
  updateProgress: UpdateProgress | null
  /** 已点「自动更新」、后端还在查发布信息并起下载线程；界面据此立刻给出反馈并禁用按钮 */
  updateStarting: boolean
  loadBootstrap: () => Promise<void>
  /** 网页化登录：成功后重新拉 bootstrap 以进入主界面；错误以消息抛出 */
  login: (username: string, password: string) => Promise<void>
  /** 用 OpenEVA（plane）账号登录：邮箱 + 密码，成功后与普通登录一样进入主界面；错误以消息抛出 */
  planeLogin: (email: string, password: string) => Promise<void>
  /** 退出登录：后端清掉登录态与本机凭据，成功后刷新启动信息并打开登录框；错误以消息抛出 */
  logout: () => Promise<void>
  /** 标记平台登录已过期（API 返回平台 401，或后台心跳/模板同步发现） */
  setPlatformAuthExpired: (expired: boolean) => void
  openLoginDialog: () => void
  closeLoginDialog: () => void
  refreshStatus: () => Promise<void>
  setStatus: (status: RuntimeStatus) => void
  /** 向后端检查最新版本并保存结果；失败以消息抛出，由调用方决定是否提示 */
  checkUpdate: () => Promise<void>
  dismissUpdate: () => void
  /** 启动自动更新：后台下载并把进度写进 updateProgress，完成后安装并退出；失败以消息抛出 */
  autoUpdate: (version: string) => Promise<void>
}

/**
 * 登录成功后的统一收尾：清掉平台过期提示、关闭登录框并重新拉 bootstrap 进入主界面。
 * 统一门户账号与 OpenEVA 账号两种登录方式共用，避免两处收尾逻辑走偏。
 */
async function finishLogin(set: (partial: Partial<AppState>) => void): Promise<void> {
  // 重新登录成功：后端已换上新 token 并清除过期状态，这里同步关掉提示与登录框
  set({ platformAuthExpired: false, loginDialogOpen: false })
  await useAppStore.getState().loadBootstrap()
}

export const useAppStore = create<AppState>((set) => ({
  bootstrap: null,
  status: null,
  error: null,
  booting: true,
  platformAuthExpired: false,
  loginDialogOpen: false,
  update: null,
  updateDismissed: false,
  updateProgress: null,
  updateStarting: false,
  loadBootstrap: async () => {
    try {
      const bootstrap = await api.get<Bootstrap>('/api/bootstrap')
      // 运行时未装配时 /api/status 返回 503，属正常情况
      const status = bootstrap.runtime_ready ? await api.get<RuntimeStatus>('/api/status').catch(() => null) : null
      // 平台 401 一旦出现就保持提示，直到重新登录成功，避免轮询与请求交错时提示闪掉
      set((state) => ({
        bootstrap,
        status,
        error: null,
        booting: false,
        platformAuthExpired: state.platformAuthExpired || bootstrap.platform_unauthorized,
      }))
    } catch (error) {
      set({ error: error instanceof Error ? error.message : String(error), booting: false })
    }
  },
  login: async (username, password) => {
    await api.post('/api/auth/login', { username, password })
    await finishLogin(set)
  },
  planeLogin: async (email, password) => {
    await api.post('/api/auth/plane-login', { email, password })
    await finishLogin(set)
  },
  logout: async () => {
    await api.post('/api/auth/logout')
    // 退出后清掉过期提示：后端已复位平台认证状态，刷新后按最新状态显示
    set({ platformAuthExpired: false })
    await useAppStore.getState().loadBootstrap()
    useAppStore.getState().openLoginDialog()
  },
  setPlatformAuthExpired: (expired) => set({ platformAuthExpired: expired }),
  openLoginDialog: () => set({ loginDialogOpen: true }),
  closeLoginDialog: () => set({ loginDialogOpen: false }),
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
    set({ updateStarting: true })
    try {
      await downloadAndInstall(version, (progress) => set({ updateProgress: progress }))
    } catch (error) {
      // 失败（含下载完成后启动安装失败）后清掉进度，界面回到可重试状态，错误信息由调用方提示
      set({ updateProgress: null })
      throw error
    } finally {
      set({ updateStarting: false })
    }
  },
}))
