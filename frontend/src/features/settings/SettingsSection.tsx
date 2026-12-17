import type { ReactNode } from 'react'
import { Input, NumberInput, Select } from '../../components/ui/fields'

export interface SettingFieldMeta {
  key: string
  section: string
  label: string
  kind: string
}

export type Values = Record<string, string>

const SECTION_ORDER = ['basic', 'defaults', 'ocr', 'ai', 'platform', 'network', 'about']

export const SECTION_TITLE: Record<string, string> = {
  basic: '基础设置',
  defaults: '动作与校验默认值',
  ocr: 'OCR 服务',
  ai: 'AI 服务',
  platform: 'SpecLabOS 平台',
  network: '网络与消息服务',
  about: '关于与更新',
}

export function orderedSections(): string[] {
  return SECTION_ORDER
}

function Row({ label, hint, children }: { label: ReactNode; hint?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-6 px-4 py-2.5">
      <div className="min-w-0">
        <div className="text-sm text-fg">{label}</div>
        {hint ? <div className="text-xs text-fg-subtle">{hint}</div> : null}
      </div>
      <div className="w-72 shrink-0">{children}</div>
    </div>
  )
}

/** 按分区渲染设置项；AI 分区拆成文字模型与多模态模型两组。 */
export function SettingsSection({
  id,
  fields,
  values,
  options,
  onChange,
  children,
}: {
  id: string
  fields: SettingFieldMeta[]
  values: Values
  options: Record<string, string[]>
  onChange: (key: string, value: string) => void
  children?: ReactNode
}) {
  const rows = fields.filter((field) => field.section === id)
  const groups = id === 'ai' ? [rows.filter((f) => f.key.includes('_TEXT_')), rows.filter((f) => f.key.includes('_VISION_'))] : [rows]
  const subtitles = id === 'ai' ? ['文字模型（工作流生成）', '多模态模型（AI 辅助接入）'] : ['']
  return (
    <section>
      {groups.map((group, index) => (
        <div key={index} className="mb-4 overflow-hidden rounded-lg border border-border bg-surface">
          <div className="border-b border-border px-4 py-3">
            <div className="text-base font-semibold">{subtitles[index] || SECTION_TITLE[id]}</div>
            {id === 'defaults' ? (
              <div className="mt-0.5 text-xs text-fg-muted">动作等待与 OCR 参数用于新建工作流步骤；执行前图像相似度在新建或重新保存锚点配置时应用。</div>
            ) : null}
          </div>
          <div className="divide-y divide-border">
            {children && index === 0 ? children : null}
            {group.map((field) => (
              <Row key={field.key} label={field.label}>
                {field.kind === 'select' || field.kind === 'switch' ? (
                  <Select
                    value={field.kind === 'switch' ? (values[field.key] === 'true' ? 'true' : 'false') : (values[field.key] ?? '')}
                    onChange={(event) => onChange(field.key, event.target.value)}
                  >
                    {field.kind === 'switch'
                      ? [
                          <option key="false" value="false">
                            关闭
                          </option>,
                          <option key="true" value="true">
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
                ) : field.kind === 'number' ? (
                  <NumberInput value={values[field.key] ?? ''} step="any" onChange={(event) => onChange(field.key, event.target.value)} />
                ) : (
                  <Input
                    type={field.kind === 'password' ? 'password' : 'text'}
                    value={values[field.key] ?? ''}
                    onChange={(event) => onChange(field.key, event.target.value)}
                    autoComplete="off"
                  />
                )}
              </Row>
            ))}
          </div>
        </div>
      ))}
    </section>
  )
}
