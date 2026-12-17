import { useEffect, useRef, useState } from 'react'
import { Eraser } from 'lucide-react'
import { cn } from '../../lib/cn'
import type { LogEntry } from '../../lib/format'
import { IconButton } from '../../components/ui/IconButton'

type Filter = 'ALL' | 'INFO' | 'WARN' | 'ERROR'

/** 右栏运行日志：按级别过滤、自动滚到底部、START/END 渲染为分隔行。 */
export function RunLog({ entries, onClear }: { entries: LogEntry[]; onClear: () => void }) {
  const [filter, setFilter] = useState<Filter>('ALL')
  const bodyRef = useRef<HTMLDivElement>(null)
  const stick = useRef(true)
  useEffect(() => {
    if (stick.current) bodyRef.current?.scrollTo({ top: bodyRef.current.scrollHeight })
  }, [entries])
  const visible = filter === 'ALL' ? entries : entries.filter((entry) => entry.level === filter || entry.boundary)
  return (
    <div className="flex h-full min-h-0 flex-col bg-surface">
      <div className="flex h-12 shrink-0 items-center justify-between gap-3 border-b border-border px-4">
        <div className="flex items-center gap-1 rounded-md bg-subtle p-0.5">
          {(['ALL', 'INFO', 'WARN', 'ERROR'] as Filter[]).map((level) => (
            <button
              key={level}
              type="button"
              onClick={() => setFilter(level)}
              className={cn('h-6 rounded-[6px] px-2 text-xs text-fg-muted transition-colors hover:text-fg', filter === level && 'bg-surface text-fg shadow-xs')}
            >
              {level === 'ALL' ? '全部' : level}
            </button>
          ))}
        </div>
        <IconButton label="清空日志" size="sm" onClick={onClear}>
          <Eraser className="h-3.5 w-3.5" />
        </IconButton>
      </div>
      <div
        ref={bodyRef}
        className="min-h-0 flex-1 overflow-y-auto px-4 py-3 font-mono text-xs leading-5"
        onScroll={(event) => {
          const el = event.currentTarget
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24
        }}
      >
        {visible.length === 0 ? <div className="py-10 text-center font-sans text-fg-subtle">暂无日志</div> : null}
        {visible.map((entry) =>
          entry.boundary ? (
            <div
              key={entry.id}
              className={cn(
                'my-2 flex items-center gap-2 border-y px-2 py-1 font-sans',
                entry.boundary === 'START' ? 'border-accent/20 bg-accent-soft text-accent' : 'border-border bg-subtle text-fg',
              )}
            >
              <span className="text-[10px] font-semibold tracking-wide">{entry.boundary}</span>
              <span className="truncate text-xs">{entry.message.replace(/^(START|END \w+) \/ /, '')}</span>
            </div>
          ) : (
            <div key={entry.id} className="flex gap-3 rounded px-1 hover:bg-subtle/60">
              <span className="shrink-0 text-fg-subtle">{entry.timestamp}</span>
              <span
                className={cn(
                  'min-w-0 break-words',
                  entry.level === 'ERROR' && 'text-danger',
                  entry.level === 'WARN' && 'text-warning',
                  entry.level === 'INFO' && 'text-fg-muted',
                )}
              >
                {entry.message}
              </span>
            </div>
          ),
        )}
      </div>
    </div>
  )
}
