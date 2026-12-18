import { AlertCircle, AlertTriangle, CheckCircle2, Info, X } from 'lucide-react'
import type { Tone } from '../../lib/format'
import { cn } from '../../lib/cn'
import { useUiStore } from '../../stores/ui'

const ICON: Record<Tone, typeof Info> = {
  neutral: Info,
  info: Info,
  accent: Info,
  success: CheckCircle2,
  warning: AlertTriangle,
  danger: AlertCircle,
}
const STYLE: Record<Tone, string> = {
  neutral: 'border-border',
  info: 'border-border',
  accent: 'border-accent/30',
  success: 'border-success/30',
  warning: 'border-warning/30',
  danger: 'border-danger/30',
}

export function Toasts() {
  const toasts = useUiStore((state) => state.toasts)
  const dismiss = useUiStore((state) => state.dismissToast)
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-80 flex-col gap-2">
      {toasts.map((toast) => {
        const Icon = ICON[toast.tone]
        return (
          <div key={toast.id} className={cn('pointer-events-auto flex items-start gap-2 rounded-lg border bg-surface px-3 py-2.5 text-sm shadow-md', STYLE[toast.tone])}>
            <Icon className="mt-0.5 h-4 w-4 shrink-0 text-fg-muted" />
            <div className="flex-1 leading-relaxed text-fg">{toast.message}</div>
            {toast.action ? (
              <button
                type="button"
                className="text-xs font-medium text-accent hover:underline"
                onClick={() => {
                  toast.action?.onClick()
                  dismiss(toast.id)
                }}
              >
                {toast.action.label}
              </button>
            ) : null}
            <button type="button" aria-label="关闭" className="text-fg-subtle hover:text-fg" onClick={() => dismiss(toast.id)}>
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )
      })}
    </div>
  )
}
