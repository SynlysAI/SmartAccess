import { act, createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, PLATFORM_UNAUTHORIZED_EVENT } from '../../lib/api'
import { useAppStore } from '../../stores/app'
import type { AuthStatus, Bootstrap } from '../../types/api'
import { AppShell } from './AppShell'

vi.mock('../../lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api')>()
  return { ...actual, api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }
})
vi.mock('../../lib/ws', () => ({ connectWs: vi.fn(() => () => undefined) }))

const BOOTSTRAP: Bootstrap = {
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
}

const AUTH_STATUS: AuthStatus = {
  logged_in: true,
  login_available: true,
  platform_unauthorized: false,
  detail: '',
  source: '',
  detected_at: '',
}

let container: HTMLDivElement
let root: Root

function findButton(label: string): HTMLButtonElement {
  const button = Array.from(document.querySelectorAll('button')).find((item) => item.textContent?.trim() === label)
  if (!button) throw new Error(`找不到按钮：${label}`)
  return button
}

async function renderShell(): Promise<void> {
  await act(async () => {
    root.render(
      createElement(
        MemoryRouter,
        { initialEntries: ['/devices'] },
        createElement(
          Routes,
          null,
          createElement(
            Route,
            { element: createElement(AppShell) },
            createElement(Route, { path: 'devices', element: createElement('div', null, '设备接入页面') }),
          ),
        ),
      ),
    )
  })
}

describe('AppShell 重新登录入口', () => {
  beforeEach(async () => {
    ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
    vi.mocked(api.get).mockImplementation(async (path: string) => {
      if (path === '/api/bootstrap') return BOOTSTRAP
      if (path === '/api/auth/status') return AUTH_STATUS
      return null
    })
    vi.mocked(api.post).mockResolvedValue({ current: '2.0.2', latest: null, up_to_date: true, can_apply: false, message: '' })
    useAppStore.setState({ bootstrap: BOOTSTRAP, booting: false, platformAuthExpired: false, loginDialogOpen: false, update: null })
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    await renderShell()
  })

  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    vi.clearAllMocks()
  })

  it('已登录时点侧栏用户名按钮能打开登录框', async () => {
    const account = document.querySelector<HTMLButtonElement>('button[aria-label="alice"]')
    expect(account).not.toBeNull()

    await act(async () => account?.click())

    expect(useAppStore.getState().loginDialogOpen).toBe(true)
    expect(document.body.textContent).toContain('登录 SpecLabOS')
    expect(document.body.textContent).toContain('重新登录或切换账号')
  })

  it('平台 401 事件后顶部出现常驻提示，点「重新登录」打开登录框', async () => {
    expect(document.body.textContent).not.toContain('平台登录已过期')

    await act(async () => {
      window.dispatchEvent(new CustomEvent(PLATFORM_UNAUTHORIZED_EVENT))
    })

    expect(useAppStore.getState().platformAuthExpired).toBe(true)
    expect(document.body.textContent).toContain('平台登录已过期')

    await act(async () => findButton('重新登录').click())

    expect(useAppStore.getState().loginDialogOpen).toBe(true)
    expect(document.body.textContent).toContain('登录 SpecLabOS')
  })
})
