import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'

/** 页面顶栏：标题 + 副标题 + 右侧操作，底部细分割线。 */
export function PageHeader({
  title,
  subtitle,
  actions,
  className,
}: {
  title: ReactNode
  subtitle?: ReactNode
  actions?: ReactNode
  className?: string
}) {
  return (
    <div className={cn('flex h-12 shrink-0 items-center justify-between gap-4 border-b border-border bg-surface px-6', className)}>
      <div className="flex min-w-0 items-baseline gap-3">
        <h1 className="truncate text-base font-semibold">{title}</h1>
        {subtitle ? <div className="truncate text-xs text-fg-muted">{subtitle}</div> : null}
      </div>
      {actions ? <div className="flex shrink-0 items-center gap-2">{actions}</div> : null}
    </div>
  )
}
