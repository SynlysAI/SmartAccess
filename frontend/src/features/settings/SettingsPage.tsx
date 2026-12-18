import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { ArrowLeft, Search } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { Input } from '../../components/ui/fields'
import { api } from '../../lib/api'
import { cn } from '../../lib/cn'
import { useAppStore } from '../../stores/app'
import { useUiStore } from '../../stores/ui'
import { AboutSection } from './AboutSection'
import { StatusSection } from './StatusSection'
import { SECTION_TITLE, SettingsSection, orderedSections } from './SettingsSection'
import type { SettingFieldMeta, SettingsResponse, Values } from './settingsTypes'

/** 系统设置：二级侧栏 + 分区卡片 + 搜索过滤 + 底部保存栏。 */
export function SettingsPage() {
  const navigate = useNavigate()
  const params = useParams<{ section: string }>()
  const section = params.section ?? 'basic'
  const notify = useUiStore((state) => state.notify)
  const loadBootstrap = useAppStore((state) => state.loadBootstrap)
  const updateAvailable = useAppStore((state) => state.update?.up_to_date === false)
  const [data, setData] = useState<SettingsResponse | null>(null)
  const [values, setValues] = useState<Values>({})
  const [workspaceDir, setWorkspaceDir] = useState('')
  const [query, setQuery] = useState('')
  const [pending, setPending] = useState(false)

  useEffect(() => {
    api
      .get<SettingsResponse>('/api/settings')
      .then((response) => {
        setData(response)
        setValues(response.values)
        setWorkspaceDir(response.workspace_dir)
      })
      .catch((error) => notify(error instanceof Error ? error.message : String(error), 'danger'))
  }, [notify])

  const fieldList = useMemo<SettingFieldMeta[]>(() => Object.entries(data?.fields ?? {}).map(([key, meta]) => ({ ...meta, key })), [data])
  const keyword = query.trim()
  const filtered = useMemo(
    () => (keyword ? fieldList.filter((field) => field.label.includes(keyword) || field.key.toLowerCase().includes(keyword.toLowerCase())) : fieldList),
    [fieldList, keyword],
  )
  const dirty = useMemo(
    () => JSON.stringify(values) !== JSON.stringify(data?.values ?? {}) || workspaceDir !== (data?.workspace_dir ?? ''),
    [values, workspaceDir, data],
  )

  const applyResponse = (response: SettingsResponse) => {
    setData(response)
    setValues(response.values)
    setWorkspaceDir(response.workspace_dir)
  }

  const save = async () => {
    if (!(values.SMARTACCESS_DEVICE_ID ?? '').trim()) {
      notify('请填写执行端设备 ID：每台电脑唯一，可点「检测本机」自动生成', 'warning')
      return
    }
    setPending(true)
    try {
      const overrides = Object.fromEntries((data?.editable_keys ?? []).map((key) => [key, values[key] ?? '']))
      const result = await api.put<{ ok: boolean; path: string; restart_required: boolean }>('/api/settings', {
        overrides,
        workspace_dir: workspaceDir,
      })
      notify('配置已保存。动作与校验默认值已立即生效，AI 生成、OCR、平台和消息服务配置将在重启软件后生效。', 'success')
      applyResponse(await api.get<SettingsResponse>('/api/settings'))
      void loadBootstrap()
      void result
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    } finally {
      setPending(false)
    }
  }

  const importEnv = async () => {
    try {
      const picked = await api.post<{ path: string | null }>('/api/shell/pick-path', {
        kind: 'file',
        title: '选择要导入的 .env 文件',
        file_filter: '所有文件 (*.*)',
      })
      if (!picked.path) return
      const result = await api.post<{ imported: number }>('/api/settings/import-env', { path: picked.path })
      applyResponse(await api.get<SettingsResponse>('/api/settings'))
      void loadBootstrap()
      notify(`已导入 ${result.imported} 项配置。请重启软件后生效。`, 'success')
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const reset = async () => {
    try {
      await api.post('/api/settings/reset')
      applyResponse(await api.get<SettingsResponse>('/api/settings'))
      notify('已清除用户配置，恢复为 .env 默认值', 'success')
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const pickWorkspace = async () => {
    try {
      const result = await api.post<{ path: string | null }>('/api/shell/pick-path', { kind: 'dir', title: '选择工作区目录' })
      if (result.path) setWorkspaceDir(result.path)
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'warning')
    }
  }

  const sections = orderedSections().filter((id) => id !== 'about' || !keyword)
  const editable = section !== 'about' && section !== 'status'
  const envFileDir = (data?.env_file ?? '').replace(/[\\/][^\\/]*$/, '')

  return (
    <div className="flex min-h-0 flex-1">
      <aside className="flex w-[240px] shrink-0 flex-col border-r border-border bg-bg p-3">
        <button
          type="button"
          onClick={() => navigate('/devices')}
          className="mb-3 flex h-8 items-center gap-2 rounded-md px-2 text-sm text-fg-muted hover:bg-subtle hover:text-fg"
        >
          <ArrowLeft className="h-4 w-4" />
          返回应用
        </button>
        <div className="relative mb-3">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-fg-subtle" />
          <Input className="h-8 rounded-full pl-8" placeholder="搜索设置…" value={query} onChange={(event) => setQuery(event.target.value)} />
        </div>
        <nav className="flex-1 space-y-0.5">
          {sections.map((id) => (
            <button
              key={id}
              type="button"
              onClick={() => navigate(`/settings/${id}`)}
              className={cn(
                'flex h-8 w-full items-center rounded-md px-2.5 text-left text-sm text-fg-muted hover:bg-subtle hover:text-fg',
                section === id && !keyword && 'bg-subtle font-medium text-fg',
              )}
            >
              {SECTION_TITLE[id]}
              {id === 'about' && updateAvailable ? <span aria-hidden className="ml-auto h-1.5 w-1.5 shrink-0 rounded-full bg-accent" /> : null}
            </button>
          ))}
        </nav>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex-1 overflow-y-auto p-5">
          {keyword ? (
            <div className="space-y-4">
              {orderedSections().map((id) =>
                filtered.some((field) => field.section === id) ? (
                  <div key={id}>
                    <div className="mb-2 text-base font-semibold">{SECTION_TITLE[id]}</div>
                    <SettingsSection id={id} fields={filtered} values={values} options={data?.options ?? {}} onChange={(key, value) => setValues((prev) => ({ ...prev, [key]: value }))} />
                  </div>
                ) : null,
              )}
              {filtered.length === 0 ? <div className="py-10 text-center text-sm text-fg-subtle">没有匹配的设置项</div> : null}
            </div>
          ) : section === 'about' ? (
            <AboutSection envFileDir={envFileDir} />
          ) : section === 'status' ? (
            <>
              <div className="mb-4 text-xl font-semibold">{SECTION_TITLE.status}</div>
              <StatusSection data={data} />
            </>
          ) : (
            <>
              <div className="mb-4 text-xl font-semibold">{SECTION_TITLE[section] ?? '系统设置'}</div>
              <SettingsSection id={section} fields={fieldList} values={values} options={data?.options ?? {}} advancedKeys={data?.advanced_keys ?? []} onChange={(key, value) => setValues((prev) => ({ ...prev, [key]: value }))}>
                {section === 'basic' ? (
                  <div className="flex items-center justify-between gap-6 px-4 py-2.5">
                    <div>
                      <div className="text-sm text-fg">工作区</div>
                      <div className="text-xs text-fg-subtle">锚点、工作流、模板与运行产物的存放目录</div>
                    </div>
                    <div className="flex w-72 shrink-0 gap-2">
                      <Input value={workspaceDir} onChange={(event) => setWorkspaceDir(event.target.value)} />
                      <Button size="sm" onClick={() => void pickWorkspace()}>
                        选择目录
                      </Button>
                    </div>
                  </div>
                ) : null}
              </SettingsSection>
            </>
          )}
        </div>
        {!keyword ? (
          <div className="flex items-center justify-between gap-3 border-t border-border bg-surface px-5 py-3">
            <div className="text-xs text-fg-muted">
              {data?.user_settings_path ?? ''}
              {dirty ? ' · 有未保存的修改' : ''}
            </div>
            <div className="flex gap-2">
              <Button variant="default" onClick={() => void importEnv()}>
                导入 .env
              </Button>
              {editable ? (
                <>
                  <Button variant="default" onClick={() => void reset()}>
                    恢复 .env 默认
                  </Button>
                  <Button variant="primary" disabled={!dirty || pending} onClick={() => void save()}>
                    {pending ? '保存中' : '保存'}
                  </Button>
                </>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>
    </div>
  )
}
