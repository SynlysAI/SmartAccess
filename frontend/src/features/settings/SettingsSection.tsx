import { useState, type ReactNode } from 'react'
import { ChevronDown, Plug, Wand2 } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { Input, NumberInput, Select } from '../../components/ui/fields'
import { api } from '../../lib/api'
import { cn } from '../../lib/cn'
import { useUiStore } from '../../stores/ui'
import type { SettingFieldMeta, Values } from './settingsTypes'

const SECTION_ORDER = ['basic', 'defaults', 'ocr', 'ai', 'platform', 'network', 'status', 'about']

export const SECTION_TITLE: Record<string, string> = {
  basic: '基础设置',
  defaults: '动作与校验默认值',
  ocr: 'OCR 服务',
  ai: 'AI 服务',
  platform: 'SpecLabOS 平台',
  network: '网络与消息服务',
  status: '系统状态',
  about: '关于与更新',
}

export function orderedSections(): string[] {
  return SECTION_ORDER
}

/** 各字段的行内说明与操作按钮。 */
const HINTS: Record<string, string> = {
  SMARTACCESS_DEVICE_ID: '每台电脑唯一，用于平台识别本机',
  SMARTACCESS_OCR_API_URL: 'OCR 模式选 local 时留空',
  SMARTACCESS_AI_TEXT_BASE_URL: '任意 OpenAI 兼容接口，如 https://api.example.com/v1',
  SMARTACCESS_AI_VISION_BASE_URL: '需支持 image_url 内容格式的多模态接口',
  SPECLABOS_BASE_URL: '留空则不连接平台；填了地址后重启进入登录页',
  SPECLABOS_API_KEY: '无人值守执行端使用；普通用户账号密码登录即可',
  SPECLABOS_DATAHUB_KEY: '无人值守执行端上传数据使用；普通用户登录 token 即可',
}

/** 开关型字段的取值映射：[开启值, 关闭值]；未列出的开关沿用 true / false。 */
const SWITCH_VALUES: Record<string, [string, string]> = {
  SMARTACCESS_PLATFORM_PROVIDER: ['real', 'stub'],
}

function Row({ label, hint, error, actions, children }: { label: ReactNode; hint?: ReactNode; error?: string | null; actions?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-6 px-4 py-2.5">
      <div className="min-w-0 pt-1.5">
        <div className="text-sm text-fg">{label}</div>
        {hint ? <div className="mt-0.5 text-xs text-fg-subtle">{hint}</div> : null}
        {error ? <div className="mt-0.5 text-xs text-danger">{error}</div> : null}
      </div>
      <div className="flex w-72 shrink-0 items-center gap-1.5">
        <div className="min-w-0 flex-1">{children}</div>
        {actions}
      </div>
    </div>
  )
}

/** 按分区渲染设置项；AI 分区拆成文字模型与多模态模型两组，高级项默认折叠。 */
export function SettingsSection({
  id,
  fields,
  values,
  options,
  onChange,
  advancedKeys = [],
  children,
}: {
  id: string
  fields: SettingFieldMeta[]
  values: Values
  options: Record<string, string[]>
  onChange: (key: string, value: string) => void
  advancedKeys?: string[]
  children?: ReactNode
}) {
  const rows = fields.filter((field) => field.section === id)
  const groups = id === 'ai' ? [rows.filter((f) => f.key.includes('_TEXT_')), rows.filter((f) => f.key.includes('_VISION_'))] : [rows]
  const subtitles = id === 'ai' ? ['文字模型（工作流生成）', '多模态模型（AI 辅助接入）'] : ['']
  const advancedSet = new Set(advancedKeys)
  return (
    <section>
      {id === 'defaults' ? (
        <div className="mb-3 text-xs text-fg-muted">动作等待与 OCR 参数用于新建工作流步骤；执行前图像相似度在新建或重新保存锚点配置时应用。</div>
      ) : null}
      {groups.map((group, index) => {
        const normal = group.filter((field) => !advancedSet.has(field.key))
        const advanced = group.filter((field) => advancedSet.has(field.key))
        return (
          <div key={index} className="mb-4 overflow-hidden rounded-lg border border-border bg-surface">
            {subtitles[index] ? (
              <div className="flex items-center justify-between border-b border-border px-4 py-3">
                <div className="text-sm font-semibold text-fg">{subtitles[index]}</div>
                {id === 'ai' ? <TestAiButton values={values} vision={index === 1} /> : null}
              </div>
            ) : null}
            <div className="divide-y divide-border">
              {children && index === 0 ? children : null}
              {normal.map((field) => (
                <Row key={field.key} label={field.label} hint={HINTS[field.key]} actions={field.key === 'SMARTACCESS_DEVICE_ID' ? <SuggestDeviceIdButton onPick={(value) => onChange('SMARTACCESS_DEVICE_ID', value)} /> : undefined}>
                  <FieldControl field={field} values={values} options={options} onChange={onChange} />
                </Row>
              ))}
            </div>
            {advanced.length ? <AdvancedRows fields={advanced} values={values} options={options} onChange={onChange} /> : null}
          </div>
        )
      })}
    </section>
  )
}

function FieldControl({ field, values, options, onChange }: { field: SettingFieldMeta; values: Values; options: Record<string, string[]>; onChange: (key: string, value: string) => void }) {
  if (field.kind === 'select' || field.kind === 'switch') {
    const [onValue, offValue] = SWITCH_VALUES[field.key] ?? ['true', 'false']
    return (
      <Select value={field.kind === 'switch' ? (values[field.key] === onValue ? onValue : offValue) : (values[field.key] ?? '')} onChange={(event) => onChange(field.key, event.target.value)}>
        {field.kind === 'switch'
          ? [
              <option key={offValue} value={offValue}>
                关闭
              </option>,
              <option key={onValue} value={onValue}>
                开启
              </option>,
            ]
          : [...new Set([...(options[field.key] ?? []), values[field.key] ?? ''])]
              .filter(Boolean)
              .map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
      </Select>
    )
  }
  if (field.kind === 'number') return <NumberInput value={values[field.key] ?? ''} step="any" onChange={(event) => onChange(field.key, event.target.value)} />
  return <Input type={field.kind === 'password' ? 'password' : 'text'} value={values[field.key] ?? ''} onChange={(event) => onChange(field.key, event.target.value)} autoComplete="off" />
}

/** 高级项折叠区：静态 Key 只在无人值守执行端上需要。 */
function AdvancedRows({ fields, values, options, onChange }: { fields: SettingFieldMeta[]; values: Values; options: Record<string, string[]>; onChange: (key: string, value: string) => void }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="border-t border-border">
      <button type="button" onClick={() => setOpen((current) => !current)} className="flex w-full items-center gap-1.5 px-4 py-2.5 text-left text-xs text-fg-muted hover:text-fg">
        <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', open && 'rotate-180')} />
        高级选项（无人值守执行端）
      </button>
      {open ? (
        <div className="divide-y divide-border border-t border-border">
          {fields.map((field) => (
            <Row key={field.key} label={field.label} hint={HINTS[field.key]}>
              <FieldControl field={field} values={values} options={options} onChange={onChange} />
            </Row>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/** 「检测本机」：按 pc-用户名-机器名 生成设备 ID 建议。 */
function SuggestDeviceIdButton({ onPick }: { onPick: (value: string) => void }) {
  const notify = useUiStore((state) => state.notify)
  const [busy, setBusy] = useState(false)
  return (
    <Button
      size="sm"
      variant="default"
      disabled={busy}
      onClick={() => {
        setBusy(true)
        api
          .get<{ device_id: string }>('/api/settings/suggest-device-id')
          .then((result) => onPick(result.device_id))
          .catch((error) => notify(error instanceof Error ? error.message : String(error), 'danger'))
          .finally(() => setBusy(false))
      }}
    >
      <Wand2 className="h-3.5 w-3.5" />
      检测本机
    </Button>
  )
}

/** 「测试连接」：用当前填写的地址、模型与 Key 发一条最小请求。 */
function TestAiButton({ values, vision }: { values: Values; vision: boolean }) {
  const notify = useUiStore((state) => state.notify)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<string | null>(null)
  const prefix = vision ? 'SMARTACCESS_AI_VISION' : 'SMARTACCESS_AI_TEXT'
  return (
    <div className="flex items-center gap-2">
      {result ? <span className="text-xs text-success">{result}</span> : null}
      <Button
        size="sm"
        variant="default"
        disabled={busy}
        onClick={() => {
          setBusy(true)
          setResult(null)
          api
            .post<{ ok: boolean; elapsed_ms: number; reply: string }>('/api/settings/test-ai', {
              base_url: values[`${prefix}_BASE_URL`] ?? '',
              model: values[`${prefix}_MODEL`] ?? '',
              api_key: values[`${prefix}_API_KEY`] ?? '',
              timeout_seconds: Number(values[`${prefix}_TIMEOUT_SECONDS`] ?? 15) || 15,
              vision,
            })
            .then((response) => {
              setResult(`${response.elapsed_ms} ms`)
              notify(`连接成功（${response.elapsed_ms} ms），模型回复：${response.reply.slice(0, 40)}`, 'success')
            })
            .catch((error) => notify(error instanceof Error ? error.message : String(error), 'danger'))
            .finally(() => setBusy(false))
        }}
      >
        <Plug className={cn('h-3.5 w-3.5', busy && 'animate-pulse')} />
        {busy ? '测试中…' : '测试连接'}
      </Button>
    </div>
  )
}
