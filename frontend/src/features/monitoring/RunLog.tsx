import { useEffect, useRef, useState } from 'react'
import { Eraser } from 'lucide-react'
import { cn } from '../../lib/cn'
import type { LogEntry } from '../../lib/format'
import type { StepDefinitions } from '../../lib/runStepInfo'
import { logStepLabel } from '../../lib/runStepInfo'
import { parseLogMessage, type LogSegment } from '../../lib/logSegments'
import { IconButton } from '../../components/ui/IconButton'

type Filter = 'ALL' | 'INFO' | 'WARN' | 'ERROR'

const LEVEL_CLASS: Record<string, string> = {
  ERROR: 'text-danger',
  WARN: 'text-warning',
  INFO: 'text-fg',
}

const SEGMENT_TONE: Record<NonNullable<LogSegment['tone']>, string> = {
  accent: 'border-accent text-accent',
  danger: 'border-danger text-danger',
  warning: 'border-warning text-warning',
  subtle: 'border-border-strong text-fg-subtle',
}

/** 右栏运行日志：两行结构（时间 + 级别 / 消息），步骤带锚点说明，OCR 字段渲染为彩色标签。 */
export function RunLog({ entries, definitions, onClear }: { entries: LogEntry[]; definitions?: StepDefinitions; onClear: () => void }) {
  const [filter, setFilter] = useState<Filter>('ALL')
  const bodyRef = useRef<HTMLDivElement>(null)
  const stick = useRef(true)
  useEffect(() => {
    if (stick.current) bodyRef.current?.scrollTo({ top: bodyRef.current.scrollHeight })
  }, [entries])
  const shown = filter === 'ALL' ? entries : entries.filter((entry) => entry.level === filter || entry.boundary)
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
        className="min-h-0 flex-1 overflow-y-auto px-4 py-3 font-mono text-xs"
        onScroll={(event) => {
          const el = event.currentTarget
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24
        }}
      >
        {shown.length === 0 ? <div className="py-10 text-center font-sans text-fg-subtle">暂无日志</div> : null}
        {shown.map((entry) =>
          entry.boundary ? (
            <BoundaryCard key={entry.id} entry={entry} />
          ) : (
            <div key={entry.id} className="rounded px-1 py-1 hover:bg-subtle/60">
              <div className="flex items-center gap-2 leading-5">
                <span className="text-fg-subtle">{entry.timestamp}</span>
                <span className={cn('font-bold', LEVEL_CLASS[entry.level] ?? 'text-fg')}>[{entry.level}]</span>
              </div>
              <div className="mb-1 ml-2.5 mt-0.5 leading-5 text-fg">
                {parseLogMessage(entry.message, logStepLabel(entry.stepId, definitions ?? EMPTY_DEFINITIONS)).map((segment, index, all) => (
                  <SegmentText key={index} segment={segment} trailing={index < all.length - 1 && all[index + 1]?.kind === 'text'} />
                ))}
              </div>
            </div>
          ),
        )}
      </div>
    </div>
  )
}

/** 普通文字用 ` / ` 连接；字段渲染为带色边框的标签，独占一行便于换行阅读。 */
function SegmentText({ segment, trailing }: { segment: LogSegment; trailing: boolean }) {
  if (segment.kind === 'text') {
    return (
      <span className="break-words">
        {segment.value}
        {trailing ? ' / ' : null}
      </span>
    )
  }
  return (
    <div className="flex items-center gap-1.5 leading-5">
      <span className={cn('inline-flex shrink-0 rounded-[5px] border px-1 font-bold', SEGMENT_TONE[segment.tone ?? 'subtle'])}>{segment.label}</span>
      <span className="min-w-0 break-words font-semibold text-fg">{segment.value}</span>
    </div>
  )
}

/** START/END 渲染为带左侧色条的卡片，运行上下文逐行列出。 */
function BoundaryCard({ entry }: { entry: LogEntry }) {
  const start = entry.boundary === 'START'
  const parts = entry.message.split(' / ').map((item) => item.trim()).filter(Boolean)
  const [title, ...context] = parts
  const tone = entry.level === 'ERROR' ? 'border-l-danger text-danger' : start ? 'border-l-success text-success' : 'border-l-accent text-accent'
  return (
    <div className={cn('my-2 rounded-md border border-border border-l-4 bg-subtle px-2.5 py-1.5 font-sans', tone)}>
      <div className="flex items-center gap-2 text-xs font-bold">
        <span>{title}</span>
        <span className="font-normal text-fg-muted">· 运行上下文 · {entry.timestamp}</span>
        <span className="font-normal">[{entry.level}]</span>
      </div>
      {context.map((item) => (
        <div key={item} className="break-all font-mono text-xs leading-5 text-fg">
          {item}
        </div>
      ))}
    </div>
  )
}

const EMPTY_DEFINITIONS: StepDefinitions = new Map()
