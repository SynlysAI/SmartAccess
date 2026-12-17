import { useEffect, useState } from 'react'
import { Camera, RefreshCw } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { Checkbox } from '../../components/ui/fields'
import { api } from '../../lib/api'
import { cn } from '../../lib/cn'
import type { CaptureResult, WindowInfo } from '../../types/api'

export interface CaptureOutcome {
  viewId: string
  capture: string
  metadata: CaptureResult['metadata']
  mode: CaptureResult['mode']
  windows: { title: string; hwnd: number }[]
}

/** 窗口扫描与截图：点击行选中，复选框多选做联合截图（选中项最后前置）。 */
export function WindowScanner({
  viewId,
  stub,
  onCaptured,
  onTitlePicked,
  onStubDetected,
}: {
  viewId: string
  stub: boolean
  onCaptured: (outcome: CaptureOutcome) => void
  onTitlePicked: (title: string) => void
  onStubDetected?: (stub: boolean) => void
}) {
  const [windows, setWindows] = useState<WindowInfo[]>([])
  const [filter, setFilter] = useState('')
  const [selected, setSelected] = useState<number | null>(null)
  const [checked, setChecked] = useState<Set<number>>(new Set())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const scan = async () => {
    setBusy(true)
    try {
      const list = await api.get<WindowInfo[]>('/api/windows')
      setWindows(list)
      onStubDetected?.(list.some((window) => window.stub))
      setSelected(null)
      setChecked(new Set())
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    void scan()
  }, [viewId])

  const visible = windows.filter((window) => !filter || window.title.toLowerCase().includes(filter.toLowerCase()))

  const capture = async () => {
    const hwnds = [...checked]
    if (selected !== null && !hwnds.includes(selected)) hwnds.push(selected)
    else if (selected !== null && hwnds.includes(selected)) {
      hwnds.splice(hwnds.indexOf(selected), 1)
      hwnds.push(selected)
    }
    if (hwnds.length === 0) {
      setError('请先选择要截图的窗口')
      return
    }
    setBusy(true)
    setError('')
    try {
      const result = await api.post<CaptureResult>('/api/windows/capture', { hwnds })
      if (result.stub) {
        setError('自动化提供者为模拟模式，无法截图；请在系统设置中切换为 real')
        return
      }
      if (!result.png_base64) {
        setError(result.error || '截图失败')
        return
      }
      onCaptured({
        viewId,
        capture: `data:image/png;base64,${result.png_base64}`,
        metadata: result.metadata,
        mode: result.mode,
        windows: hwnds
          .map((hwnd) => windows.find((window) => window.hwnd === hwnd))
          .filter((window): window is WindowInfo => Boolean(window))
          .map((window) => ({ title: window.title, hwnd: window.hwnd as number })),
      })
      if (selected !== null) {
        const current = windows.find((window) => window.hwnd === selected)
        if (current) onTitlePicked(current.title)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col border-b border-border p-4">
      <div className="mb-2 flex items-center justify-between">
        <div className="text-xs font-medium text-fg-subtle">窗口扫描</div>
        <Button variant="ghost" size="sm" disabled={busy} onClick={() => void scan()}>
          <RefreshCw className={busy ? 'h-3.5 w-3.5 animate-spin' : 'h-3.5 w-3.5'} />
          扫描
        </Button>
      </div>
      {stub ? <div className="mb-2 rounded-md bg-warning-soft px-2 py-1.5 text-xs text-warning">自动化提供者为模拟模式：窗口列表为模拟数据，无法截图。</div> : null}
      <input
        value={filter}
        onChange={(event) => setFilter(event.target.value)}
        placeholder="搜索窗口…"
        className="mb-2 h-7 w-full rounded-md border border-border-strong bg-surface px-2 text-xs focus:border-accent focus:outline-none"
      />
      <div className="min-h-0 flex-1 overflow-y-auto rounded-md border border-border">
        {visible.length === 0 ? <div className="px-2 py-4 text-center text-xs text-fg-subtle">未发现可用窗口</div> : null}
        {visible.map((window) => {
          const active = selected === window.hwnd
          return (
            <div
              key={window.hwnd ?? window.title}
              role="button"
              tabIndex={0}
              onClick={() => setSelected(window.hwnd)}
              className={cn('flex cursor-pointer items-center gap-2 border-b border-border px-2 py-1.5 text-xs last:border-b-0 hover:bg-subtle', active && 'bg-accent-soft')}
            >
              <Checkbox
                checked={window.hwnd !== null && checked.has(window.hwnd)}
                onChange={(event) => {
                  const next = new Set(checked)
                  if (event.target.checked && window.hwnd !== null) next.add(window.hwnd)
                  else if (window.hwnd !== null) next.delete(window.hwnd)
                  setChecked(next)
                }}
                onClick={(event) => event.stopPropagation()}
              />
              <span className="min-w-0 flex-1 truncate" title={window.title}>
                {window.stub ? <span className="mr-1 text-fg-subtle">[模拟]</span> : null}
                {window.title}
              </span>
              <span className="shrink-0 text-fg-subtle">
                {window.width}×{window.height}
              </span>
            </div>
          )
        })}
      </div>
      <Button variant="default" size="sm" className="mt-2 w-full shrink-0" disabled={busy} onClick={() => void capture()}>
        <Camera className="h-3.5 w-3.5" />
        {checked.size > 1 ? `联合截图（${checked.size} 个窗口）` : '截图'}
      </Button>
      {error ? <div className="mt-2 text-xs text-danger">{error}</div> : null}
    </div>
  )
}
