import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { ListOrdered, Plus } from 'lucide-react'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Menu } from '../../components/ui/Menu'
import { PageHeader } from '../../components/layout/PageHeader'
import { ConfirmDialog } from '../../components/ui/Dialog'
import { Table, TBody, TD, TH, THead, TR } from '../../components/ui/Table'
import { api } from '../../lib/api'
import type { WorkflowSummary } from '../../types/api'
import { useUiStore } from '../../stores/ui'

/** 工作流列表。 */
export function WorkflowListPage() {
  const navigate = useNavigate()
  const notify = useUiStore((state) => state.notify)
  const [items, setItems] = useState<WorkflowSummary[] | null>(null)
  const [pendingDelete, setPendingDelete] = useState<WorkflowSummary | null>(null)

  const load = () => {
    api
      .get<WorkflowSummary[]>('/api/workflows')
      .then(setItems)
      .catch((error) => notify(error instanceof Error ? error.message : String(error), 'danger'))
  }
  useEffect(load, [notify])

  const remove = async () => {
    const target = pendingDelete
    setPendingDelete(null)
    if (!target) return
    try {
      await api.delete(`/api/workflows/${encodeURIComponent(target.workflow_id)}`)
      notify(`已删除工作流 ${target.workflow_id}`, 'success')
      load()
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader
        title="工作流"
        subtitle="生成、编辑、检查和保存工作流"
        actions={
          <Button variant="primary" onClick={() => navigate('/workflows/new')}>
            <Plus className="h-4 w-4" />
            新建工作流
          </Button>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        {items === null ? (
          <div className="text-sm text-fg-subtle">加载中…</div>
        ) : items.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 py-24 text-fg-subtle">
            <ListOrdered className="h-8 w-8" strokeWidth={1.5} />
            <div className="text-sm">还没有工作流</div>
            <Button variant="primary" size="sm" onClick={() => navigate('/workflows/new')}>
              <Plus className="h-3.5 w-3.5" />
              新建工作流
            </Button>
          </div>
        ) : (
          <div className="overflow-hidden rounded-lg border border-border bg-surface">
            <Table>
              <THead>
                <TR>
                  <TH>工作流</TH>
                  <TH>状态</TH>
                  <TH>设备</TH>
                  <TH className="w-20 text-right">步骤</TH>
                  <TH>模板</TH>
                  <TH className="w-12" />
                </TR>
              </THead>
              <TBody>
                {items.map((item) => (
                  <TR key={item.workflow_id} className="cursor-pointer" onClick={() => navigate(`/workflows/${encodeURIComponent(item.workflow_id)}`)}>
                    <TD className="font-mono text-xs font-medium">{item.workflow_id}</TD>
                    <TD>
                      <Badge tone={item.lifecycle_state === 'Published' ? 'success' : 'neutral'}>{item.lifecycle_state}</Badge>
                    </TD>
                    <TD className="text-xs text-fg-muted">{item.anchor_profile || '-'}</TD>
                    <TD className="text-right tabular-nums">{item.step_count}</TD>
                    <TD className="font-mono text-xs text-fg-muted">{item.template_label}</TD>
                    <TD>
                      <div onClick={(event) => event.stopPropagation()}>
                        <Menu items={[{ label: '删除工作流', danger: true, onSelect: () => setPendingDelete(item) }]} />
                      </div>
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </div>
        )}
      </div>
      <ConfirmDialog
        open={pendingDelete !== null}
        onOpenChange={(open) => !open && setPendingDelete(null)}
        title="删除工作流"
        message={`将删除工作流「${pendingDelete?.workflow_id ?? ''}」的草稿文件。继续？`}
        confirmLabel="删除"
        danger
        onConfirm={() => void remove()}
      />
    </div>
  )
}
