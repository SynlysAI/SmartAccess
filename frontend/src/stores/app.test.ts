import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Bootstrap } from '../types/api'
import { api } from '../lib/api'
import { useAppStore } from './app'

vi.mock('../lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
}))

function bootstrap(overrides: Partial<Bootstrap> = {}): Bootstrap {
  return {
    app_name: 'SmartAccess',
    version: '2.0.2',
    version_display: 'v2.0.2',
    release_channel: 'stable',
    release_date: '2026-12-22',
    env_file_exists: true,
    auth_required: false,
    login_available: true,
    logged_in: true,
    platform_unauthorized: false,
    user: { username: 'alice', role: 'user', organization: 'lab' },
    runtime_ready: false,
    tray_available: false,
    can_apply_update: false,
    host: 'qt',
    workspace_dir: '.',
    device_id: 'pc-test',
    ...overrides,
  }
}

describe('useAppStore 平台登录过期状态', () => {
  beforeEach(() => {
    vi.mocked(api.get).mockReset()
    vi.mocked(api.post).mockReset()
    useAppStore.setState({ bootstrap: null, platformAuthExpired: false, loginDialogOpen: false, booting: true, error: null })
  })

  it('bootstrap 报告平台 401 时置位过期标记', async () => {
    vi.mocked(api.get).mockResolvedValue(bootstrap({ platform_unauthorized: true }))

    await useAppStore.getState().loadBootstrap()

    expect(useAppStore.getState().platformAuthExpired).toBe(true)
  })

  it('重新登录成功后清除过期标记并关闭登录框', async () => {
    vi.mocked(api.post).mockResolvedValue({ ok: true })
    vi.mocked(api.get).mockResolvedValue(bootstrap())
    useAppStore.setState({ platformAuthExpired: true, loginDialogOpen: true })

    await useAppStore.getState().login('alice', 'secret')

    expect(api.post).toHaveBeenCalledWith('/api/auth/login', { username: 'alice', password: 'secret' })
    expect(useAppStore.getState().platformAuthExpired).toBe(false)
    expect(useAppStore.getState().loginDialogOpen).toBe(false)
  })

  it('登录失败时保留过期标记', async () => {
    vi.mocked(api.post).mockRejectedValue(new Error('用户名或密码错误，请重新输入'))
    useAppStore.setState({ platformAuthExpired: true, loginDialogOpen: true })

    await expect(useAppStore.getState().login('alice', 'wrong')).rejects.toThrow('用户名或密码错误')

    expect(useAppStore.getState().platformAuthExpired).toBe(true)
    expect(useAppStore.getState().loginDialogOpen).toBe(true)
  })
})
