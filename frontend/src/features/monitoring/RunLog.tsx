import { useEffect, useRef, useState } from 'react'
import { Eraser } from 'lucide-react'
import { cn } from '../../lib/cn'
import type { LogEntry } from '../../lib/format'
import { IconButton } from '../../components/ui/IconButton'
import { Card, CardHeader } from '../../components/ui/Card'

type Filter = 'ALL' | 'INFO' | 'WARN' | 'ERROR'

/** 实时运行日志：按级别过滤、自动滚到底部、START/END 渲染为分隔卡。 */
export function RunLog({ entries, onClear }: { entries: LogEntry[]; onClear: () => void }) {
  const [filter, setFilter] = useState<Filter>('ALL')
  const bodyRef = useRef<HTMLDivElement>(null)
  const stick = useRef(true)
  useEffect(() => {
    if (stick.current) bodyRef.current?.scrollTo({ top: bodyRef.current.scrollHeight })
  }, [entries])
  const visible = filter === 'ALL' ? entries : entries.filter((entry) => entry.level === filter || entry.boundary)
  return (
    <Card className="flex h-full min-h-0 flex-col">
      <CardHeader
        title="运行日志"
        actions={
          <>
            <div className="flex items-center gap-0.5 rounded-md bg-subtle p-0.5">
              {(['ALL', 'INFO', 'WARN', 'ERROR'] as Filter[]).map((level) => (
                <button
                  key={level}
                  type="button"
                  onClick={() => setFilter(level)}
                  className={cn('h-6 rounded-[6px] px-2 text-xs text-fg-muted', filter === level && 'bg-surface text-fg shadow-xs')}
                >
                  {level === 'ALL' ? '全部' : level}
                </button>
              ))}
            </div>
            <IconButton label="清空日志" size="sm" onClick={onClear}>
              <Eraser className="h-3.5 w-3.5" />
            </IconButton>
          </>
        }
      />
      <div
        ref={bodyRef}
        className="min-h-0 flex-1 overflow-y-auto p-2 font-mono text-xs leading-5"
        onScroll={(event) => {
          const el = event.currentTarget
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24
        }}
      >
        {visible.length === 0 ? <div className="py-6 text-center text-fg-subtle">暂无日志</div> : null}
        {visible.map((entry) =>
          entry.boundary ? (
            <div
              key={entry.id}
              className={cn(
                'my-1.5 rounded-md border px-2 py-1',
                entry.boundary === 'START' ? 'border-accent/30 bg-accent-soft text-accent' : 'border-border bg-subtle text-fg',
              )}
            >
              <span className="mr-2 font-semibold">{entry.boundary === 'START' ? '▶ START' : '■ END'}</span>
              {entry.message.replace(/^(START|END \w+) \/ /, '')}
            </div>
          ) : (
            <div
              key={entry.id}
              className={cn(
                'flex gap-2 rounded px-1 hover:bg-subtle/60',
                entry.level === 'ERROR' && 'text-danger',
                entry.level === 'WARN' && 'text-warning',
              )}
            >
              <span className="shrink-0 text-fg-subtle">{entry.timestamp}</span>
              <span className="min-w-0 break-words">{entry.message}</span>
            </div>
          ),
        )}
      </div>
    </Card>
  )
}
