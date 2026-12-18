import { useState, type FormEvent } from 'react'
import { Loader2 } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { Dialog } from '../../components/ui/Dialog'
import { Field, Input } from '../../components/ui/fields'
import { useAppStore } from '../../stores/app'

const REGISTER_URL = 'https://speclabos.xmuzc.com/register'

/** 侧栏触发的账号登录对话框。 */
export function LoginDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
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
      setPassword('')
      onOpenChange(false)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="登录 SpecLabOS"
      description="使用统一门户账号登录后，才能发布设备和工作流。"
      width="max-w-sm"
      footer={
        <>
          <Button type="button" onClick={() => onOpenChange(false)} disabled={busy}>
            取消
          </Button>
          <Button variant="primary" type="submit" form="sidebar-login" disabled={busy}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
            {busy ? '登录中…' : '登录'}
          </Button>
        </>
      }
    >
      <form id="sidebar-login" onSubmit={(event) => void submit(event)} className="space-y-3">
        <Field label="用户名">
          <Input value={username} autoFocus autoComplete="username" disabled={busy} onChange={(event) => setUsername(event.target.value)} placeholder="请输入统一门户用户名" />
        </Field>
        <Field label="密码">
          <Input type="password" value={password} autoComplete="current-password" disabled={busy} onChange={(event) => setPassword(event.target.value)} placeholder="请输入密码" />
        </Field>
        <a href={REGISTER_URL} target="_blank" rel="noreferrer" className="inline-block text-xs text-accent hover:underline">
          没有账号？点击注册
        </a>
        <div className="h-5 text-xs leading-5 text-danger" role="alert">
          {error}
        </div>
      </form>
    </Dialog>
  )
}
