import { useState, type FormEvent } from 'react'
import { Loader2 } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { Field, Input } from '../../components/ui/fields'
import { useAppStore } from '../../stores/app'

const REGISTER_URL = 'https://speclabos.xmuzc.com/register'

/** 登录页：使用 SpecLabOS 统一门户账号登录；错误行内显示且保留占位，避免布局跳动。 */
export function LoginPage() {
  const bootstrap = useAppStore((state) => state.bootstrap)
  const login = useAppStore((state) => state.login)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (busy) return
    const name = username.trim()
    if (!name) {
      setError('请输入用户名')
      return
    }
    if (!password) {
      setError('请输入密码')
      return
    }
    setBusy(true)
    setError('')
    try {
      await login(name, password)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex h-full items-center justify-center bg-bg">
      <form onSubmit={(event) => void submit(event)} className="w-[400px] rounded-lg border border-border bg-surface p-7 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-fg text-sm font-bold text-white">SA</div>
          <div className="min-w-0">
            <div className="text-base font-semibold">SmartAccess</div>
            <div className="text-xs text-fg-muted">实验室桌面执行端{bootstrap?.version_display ? ` · ${bootstrap.version_display}` : ''}</div>
          </div>
        </div>
        <div className="mt-6 text-xs text-fg-muted">使用 SpecLabOS 统一门户账号登录</div>
        <div className="mt-4 space-y-3">
          <Field label="用户名">
            <Input
              value={username}
              autoFocus
              autoComplete="username"
              disabled={busy}
              onChange={(event) => setUsername(event.target.value)}
              placeholder="请输入统一门户用户名"
            />
          </Field>
          <Field label="密码">
            <Input
              type="password"
              value={password}
              autoComplete="current-password"
              disabled={busy}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="请输入密码"
            />
          </Field>
        </div>
        <a href={REGISTER_URL} target="_blank" rel="noreferrer" className="mt-3 inline-block text-xs text-accent hover:underline">
          没有账号？点击注册
        </a>
        {/* 固定高度的错误区：有错误时显示，没有时保留占位 */}
        <div className="mt-3 h-5 text-xs leading-5 text-danger" role="alert">
          {error}
        </div>
        <div className="mt-2 flex justify-end gap-2">
          <Button variant="primary" type="submit" disabled={busy} className="min-w-24">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
            {busy ? '登录中…' : '登录'}
          </Button>
        </div>
      </form>
    </div>
  )
}
