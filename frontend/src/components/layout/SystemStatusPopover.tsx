import { Info } from 'lucide-react'
import { Popover } from 'radix-ui'
import { useAppStore } from '../../stores/app'
import type { RuntimeStatus } from '../../types/api'

const ROWS: { key: keyof RuntimeStatus; label: string }[] = [
  { key: 'automation_provider', label: '自动化' },
  { key: 'ocr_mode', label: 'OCR' },
  { key: 'platform_provider', label: '平台' },
  { key: 'ai_text_provider', label: 'AI 文字' },
  { key: 'ai_vision_provider', label: 'AI 多模态' },
]

/** 内容区右上角的 ⓘ 系统状态浮层，替代旧版右侧状态栏。 */
export function SystemStatusPopover() {
  const status = useAppStore((state) => state.status)
  const bootstrap = useAppStore((state) => state.bootstrap)
  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <button
          type="button"
          aria-label="系统状态"
          className="flex h-8 w-8 items-center justify-center rounded-md text-fg-muted hover:bg-subtle hover:text-fg"
        >
          <Info className="h-4 w-4" />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content sideOffset={6} className="z-50 w-72 rounded-lg border border-border bg-surface p-3 text-sm shadow-md focus:outline-none">
          <div className="mb-2 text-xs font-medium text-fg-subtle">系统状态</div>
          <dl className="space-y-1.5">
            <div className="flex justify-between gap-3">
              <dt className="shrink-0 text-fg-muted">工作区</dt>
              <dd className="truncate text-fg" title={status?.workspace_dir}>
                {status?.workspace_dir ?? '-'}
              </dd>
            </div>
            {ROWS.map((row) => (
              <div key={row.key} className="flex justify-between gap-3">
                <dt className="text-fg-muted">{row.label}</dt>
                <dd className="text-fg">{status?.[row.key] ?? '-'}</dd>
              </div>
            ))}
            <div className="flex justify-between gap-3">
              <dt className="text-fg-muted">执行端</dt>
              <dd className="truncate text-fg">{bootstrap?.device_id || '未配置'}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-fg-muted">登录用户</dt>
              <dd className="text-fg">{bootstrap?.user?.username || '未登录'}</dd>
            </div>
          </dl>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}
