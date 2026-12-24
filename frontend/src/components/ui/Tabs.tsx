import { Loader2 } from 'lucide-react'
import { Tooltip as TooltipPrimitive } from 'radix-ui'
import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'

export function Tabs<T extends string>({
  value,
  onChange,
  items,
  className,
  itemClassName,
}: {
  value: T
  onChange: (next: T) => void
  items: { value: T; label: ReactNode }[]
  className?: string
  /** 追加到每个页签按钮上的样式；需要页签平分容器宽度时传 "flex-1 text-center"。 */
  itemClassName?: string
}) {
  return (
    <div role="tablist" className={cn('flex items-center gap-0.5 rounded-md bg-subtle p-0.5', className)}>
      {items.map((item) => (
        <button
          key={item.value}
          role="tab"
          type="button"
          aria-selected={value === item.value}
          onClick={() => onChange(item.value)}
          className={cn(
            'h-7 rounded-[6px] px-3 text-sm text-fg-muted transition-colors hover:text-fg',
            value === item.value && 'bg-surface text-fg shadow-xs',
            itemClassName,
          )}
        >
          {item.label}
        </button>
      ))}
    </div>
  )
}

export function Tooltip({ content, children }: { content: ReactNode; children: ReactNode }) {
  return (
    <TooltipPrimitive.Provider delayDuration={300}>
      <TooltipPrimitive.Root>
        <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
        <TooltipPrimitive.Portal>
          <TooltipPrimitive.Content
            sideOffset={6}
            className="z-50 rounded-md border border-border bg-surface px-2 py-1 text-xs text-fg shadow-md"
          >
            {content}
            <TooltipPrimitive.Arrow className="fill-border" width={10} height={4} />
          </TooltipPrimitive.Content>
        </TooltipPrimitive.Portal>
      </TooltipPrimitive.Root>
    </TooltipPrimitive.Provider>
  )
}

export function EmptyState({
  title,
  description,
  action,
  className,
}: {
  title: ReactNode
  description?: ReactNode
  action?: ReactNode
  className?: string
}) {
  return (
    <div className={cn('flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border-strong px-6 py-10 text-center', className)}>
      <div className="text-sm font-medium text-fg">{title}</div>
      {description ? <div className="max-w-sm text-xs text-fg-muted">{description}</div> : null}
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  )
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn('h-4 w-4 animate-spin text-fg-muted', className)} />
}
