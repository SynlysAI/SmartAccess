import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api, PLATFORM_UNAUTHORIZED_EVENT } from './api'

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function recordUnauthorizedEvents(): { events: Event[]; stop: () => void } {
  const events: Event[] = []
  const listener = (event: Event) => events.push(event)
  window.addEventListener(PLATFORM_UNAUTHORIZED_EVENT, listener)
  return { events, stop: () => window.removeEventListener(PLATFORM_UNAUTHORIZED_EVENT, listener) }
}

describe('api 平台 401 处理', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('平台 401：派发全局事件，抛出带中文文案与错误码的 ApiError', async () => {
    const recorder = recordUnauthorizedEvents()
    // 每次调用返回新的 Response：响应体只能读一次
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
      jsonResponse(401, { detail: '登录已过期，请重新登录', code: 'platform_unauthorized' }),
    )

    await expect(api.post('/api/instruments/dev-1/publish', {})).rejects.toMatchObject({
      status: 401,
      message: '登录已过期，请重新登录',
      code: 'platform_unauthorized',
    })
    await expect(api.post('/api/instruments/dev-1/publish', {})).rejects.toBeInstanceOf(ApiError)

    recorder.stop()
    expect(recorder.events).toHaveLength(2)
  })

  it('本地令牌无效的 401（没有平台错误码）不派发事件', async () => {
    const recorder = recordUnauthorizedEvents()
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(jsonResponse(401, { detail: '未授权的本地请求' }))

    await expect(api.get('/api/status')).rejects.toMatchObject({ status: 401, message: '未授权的本地请求', code: '' })

    recorder.stop()
    expect(recorder.events).toHaveLength(0)
  })

  it('账号密码错误的登录 401 不派发事件', async () => {
    const recorder = recordUnauthorizedEvents()
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(jsonResponse(401, { detail: '用户名或密码错误，请重新输入' }))

    await expect(api.post('/api/auth/login', { username: 'a', password: 'b' })).rejects.toMatchObject({ status: 401 })

    recorder.stop()
    expect(recorder.events).toHaveLength(0)
  })

  it('平台离线 502 不派发事件', async () => {
    const recorder = recordUnauthorizedEvents()
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(jsonResponse(502, { detail: 'POST … failed: 拒绝连接' }))

    await expect(api.post('/api/instruments/dev-1/publish', {})).rejects.toMatchObject({ status: 502 })

    recorder.stop()
    expect(recorder.events).toHaveLength(0)
  })

  it('成功请求原样返回 JSON', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(jsonResponse(200, { ok: true }))

    await expect(api.get<{ ok: boolean }>('/api/bootstrap')).resolves.toEqual({ ok: true })
  })
})
