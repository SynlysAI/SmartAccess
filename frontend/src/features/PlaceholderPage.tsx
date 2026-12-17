import { Construction } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'

/** Phase 2/3 接入前的页面占位。 */
export function PlaceholderPage({ title }: { title: string }) {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader title={title} />
      <div className="flex flex-col items-center justify-center gap-3 rounded-lg border border-dashed border-border-strong py-16 text-fg-muted">
        <Construction className="h-6 w-6" />
        <div className="text-sm">该页面将在后续阶段接入。</div>
      </div>
    </div>
  )
}
