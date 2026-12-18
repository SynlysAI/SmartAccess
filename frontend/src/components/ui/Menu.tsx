import { DropdownMenu } from 'radix-ui'
import { MoreHorizontal } from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'

export interface MenuItem {
  label: string
  onSelect: () => void
  danger?: boolean
  hidden?: boolean
}

/** 行操作下拉菜单；条目可标记 danger（红字）与 hidden（不渲染）。 */
export function Menu({ items, trigger, align = 'end' }: { items: MenuItem[]; trigger?: ReactNode; align?: 'start' | 'end' }) {
  const visible = items.filter((item) => !item.hidden)
  if (visible.length === 0) return null
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        {trigger ?? (
          <button
            type="button"
            aria-label="更多操作"
            className="flex h-7 w-7 items-center justify-center rounded-md text-fg-muted hover:bg-subtle hover:text-fg"
          >
            <MoreHorizontal className="h-4 w-4" />
          </button>
        )}
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align={align} sideOffset={4} className="z-50 min-w-32 rounded-lg border border-border bg-surface p-1 shadow-md">
          {visible.map((item) => (
            <DropdownMenu.Item
              key={item.label}
              onSelect={item.onSelect}
              className={cn(
                'cursor-pointer rounded-md px-2.5 py-1.5 text-sm outline-none data-[highlighted]:bg-subtle',
                item.danger ? 'text-danger' : 'text-fg',
              )}
            >
              {item.label}
            </DropdownMenu.Item>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  )
}
