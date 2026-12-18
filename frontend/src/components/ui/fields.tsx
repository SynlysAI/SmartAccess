import type { InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from 'react'
import { cn } from '../../lib/cn'

const FIELD =
  'h-8 w-full rounded-md border border-border-strong bg-surface px-2.5 text-sm text-fg placeholder:text-fg-subtle transition-colors hover:border-fg-subtle focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:cursor-not-allowed disabled:opacity-50'

export interface FieldProps {
  label?: ReactNode
  hint?: ReactNode
  error?: string
  className?: string
}

/** 带标签/说明/错误的表单字段容器。 */
export function Field({ label, hint, error, className, children }: FieldProps & { children: ReactNode }) {
  return (
    <label className={cn('block', className)}>
      {label ? <div className="mb-1.5 text-xs font-medium text-fg-muted">{label}</div> : null}
      {children}
      {error ? <div className="mt-1 text-xs text-danger">{error}</div> : hint ? <div className="mt-1 text-xs text-fg-subtle">{hint}</div> : null}
    </label>
  )
}

export function Input({ className, invalid, ...props }: InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean }) {
  return <input className={cn(FIELD, invalid && 'border-danger focus:border-danger focus:ring-danger/20', className)} {...props} />
}

export function Textarea({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cn(FIELD, 'h-auto min-h-20 py-2 leading-relaxed', className)} {...props} />
}

export function Select({ className, children, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <div className="relative">
      <select className={cn(FIELD, 'cursor-pointer pr-8', className)} {...props}>
        {children}
      </select>
      <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-[10px] text-fg-subtle">▼</span>
    </div>
  )
}

export function NumberInput({ className, unit, ...props }: InputHTMLAttributes<HTMLInputElement> & { unit?: string }) {
  return (
    <div className="relative">
      <input type="number" className={cn(FIELD, unit && 'pr-10', className)} {...props} />
      {unit ? <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-xs text-fg-subtle">{unit}</span> : null}
    </div>
  )
}

export function Checkbox({ className, label, ...props }: InputHTMLAttributes<HTMLInputElement> & { label?: ReactNode }) {
  return (
    <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-fg">
      <input type="checkbox" className={cn('h-3.5 w-3.5 accent-[var(--color-accent)]', className)} {...props} />
      {label ? <span>{label}</span> : null}
    </label>
  )
}

export function Switch({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean
  onChange: (next: boolean) => void
  label?: ReactNode
  disabled?: boolean
}) {
  return (
    <label className={cn('inline-flex items-center gap-2 text-sm', disabled ? 'cursor-not-allowed opacity-50' : 'cursor-pointer')}>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cn('relative h-5 w-9 rounded-full transition-colors', checked ? 'bg-accent' : 'bg-border-strong')}
      >
        <span className={cn('absolute top-0.5 h-4 w-4 rounded-full bg-white shadow-xs transition-transform', checked ? 'left-[18px]' : 'left-0.5')} />
      </button>
      {label ? <span className="text-fg">{label}</span> : null}
    </label>
  )
}
