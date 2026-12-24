import { useState, type FormEvent } from 'react'
import { Loader2 } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { Dialog } from '../../components/ui/Dialog'
import { Field, Input } from '../../components/ui/fields'
import { Tabs } from '../../components/ui/Tabs'
import { useAppStore } from '../../stores/app'
import { useUiStore } from '../../stores/ui'

const REGISTER_URL = 'https://speclabos.xmuzc.com/register'

/** 登录方式：统一门户账号用用户名，OpenEVA（plane）账号用邮箱。 */
type LoginMode = 'portal' | 'openeva'

/** 账号登录对话框：由侧栏按钮与「重新登录」提示触发，已登录时用于重新登录或切换账号。 */
export function LoginDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const login = useAppStore((state) => state.login)
  const planeLogin = useAppStore((state) => state.planeLogin)
  const loggedIn = useAppStore((state) => state.bootstrap?.logged_in ?? false)
  const notify = useUiStore((state) => state.notify)
  const [mode, setMode] = useState<LoginMode>('portal')
  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const isPortal = mode === 'portal'

  /** 切换登录方式：两种方式各自保留已填的账号，清掉上一次的错误提示。 */
  const switchMode = (next: LoginMode) => {
    setMode(next)
    setError('')
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (busy) return
    const account = isPortal ? username.trim() : email.trim()
    if (!account) {
      setError(isPortal ? '请输入用户名' : '请输入邮箱')
      return
    }
    if (!password) {
      setError('请输入密码')
      return
    }
    setBusy(true)
    setError('')
    const wasExpired = useAppStore.getState().platformAuthExpired
    try {
      await (isPortal ? login(account, password) : planeLogin(account, password))
      setPassword('')
      if (wasExpired) notify('已重新登录，平台访问已恢复', 'success')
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
      description={
        loggedIn
          ? '重新登录或切换账号：登录成功后会用新令牌替换旧的登录令牌。'
          : isPortal
            ? '使用统一门户账号登录后，才能发布设备和工作流。'
            : '使用 OpenEVA 账号（邮箱 + 密码）登录，登录成功后与门户账号进入同一个主界面。'
      }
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
        <Tabs
          value={mode}
          onChange={switchMode}
          className="w-full"
          itemClassName="flex-1 text-center"
          items={[
            { value: 'portal', label: '统一门户账户' },
            { value: 'openeva', label: 'OpenEVA 账户' },
          ]}
        />
        {isPortal ? (
          <Field label="用户名">
            <Input value={username} autoFocus autoComplete="username" disabled={busy} onChange={(event) => setUsername(event.target.value)} placeholder="请输入统一门户用户名" />
          </Field>
        ) : (
          <Field label="邮箱">
            <Input value={email} autoFocus autoComplete="email" disabled={busy} onChange={(event) => setEmail(event.target.value)} placeholder="请输入 OpenEVA 账号邮箱" />
          </Field>
        )}
        <Field label="密码">
          <Input type="password" value={password} autoComplete="current-password" disabled={busy} onChange={(event) => setPassword(event.target.value)} placeholder="请输入密码" />
        </Field>
        {isPortal ? (
          <a href={REGISTER_URL} target="_blank" rel="noreferrer" className="inline-block text-xs text-accent hover:underline">
            没有账号？点击注册
          </a>
        ) : null}
        <div className="h-5 text-xs leading-5 text-danger" role="alert">
          {error}
        </div>
      </form>
    </Dialog>
  )
}
