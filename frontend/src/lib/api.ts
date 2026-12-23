const TOKEN_META = 'smartaccess-token'

/** 本地 API 在「平台以 401 拒绝认证」时返回的错误码；本地令牌无效的 401 不带这个码。 */
export const PLATFORM_UNAUTHORIZED_CODE = 'platform_unauthorized'

/** 平台拒绝认证时派发的全局事件，App 外壳据此提示重新登录。 */
export const PLATFORM_UNAUTHORIZED_EVENT = 'smartaccess:platform-unauthorized'

/** 带 HTTP 状态码的 API 错误，message 已是面向用户的中文说明。 */
export class ApiError extends Error {
  readonly status: number
  /** 响应体里的业务错误码；没有时为空字符串。 */
  readonly code: string

  constructor(status: number, message: string, code = '') {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

function readToken(): string {
  return document.querySelector<HTMLMetaElement>(`meta[name="${TOKEN_META}"]`)?.content ?? ''
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const token = readToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body !== undefined) headers.set('Content-Type', 'application/json')
  const response = await fetch(path, { ...init, headers })
  if (!response.ok) {
    let message = `请求失败（HTTP ${response.status}）`
    let code = ''
    try {
      const data = (await response.json()) as { detail?: unknown; code?: unknown }
      if (typeof data.detail === 'string') message = data.detail
      else if (Array.isArray(data.detail)) {
        message = data.detail
          .map((item: { msg?: string }) => item?.msg ?? JSON.stringify(item))
          .join('；')
      }
      if (typeof data.code === 'string') code = data.code
    } catch {
      /* 响应不是 JSON 时保留默认提示 */
    }
    if (response.status === 401 && code === PLATFORM_UNAUTHORIZED_CODE) {
      // 平台登录已过期或尚未登录：通知外壳弹出重新登录提示，调用方仍按普通错误处理
      window.dispatchEvent(new CustomEvent(PLATFORM_UNAUTHORIZED_EVENT))
    }
    throw new ApiError(response.status, message, code)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, {
      method: 'POST',
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  put: <T>(path: string, body?: unknown) =>
    request<T>(path, {
      method: 'PUT',
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  delete: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
}

/** 给 <img src> 用的图片地址：图片接口不接受请求头，令牌经 query 传递。 */
export function imageUrl(path: string): string {
  const token = readToken()
  if (!token) return path
  return `${path}${path.includes('?') ? '&' : '?'}token=${encodeURIComponent(token)}`
}
