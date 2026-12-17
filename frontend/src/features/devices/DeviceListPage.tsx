import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { Crosshair, Plus } from 'lucide-react'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Menu } from '../../components/ui/Menu'
import { PageHeader } from '../../components/layout/PageHeader'
import { ConfirmDialog } from '../../components/ui/Dialog'
import { api, imageUrl } from '../../lib/api'
import type { InstrumentSummary } from '../../types/api'
import { useUiStore } from '../../stores/ui'

/** 设备接入列表：单列行。一台上位机通常只接一个设备，单列能完整显示设备 ID。 */
export function DeviceListPage() {
  const navigate = useNavigate()
  const notify = useUiStore((state) => state.notify)
  const [items, setItems] = useState<InstrumentSummary[] | null>(null)
  const [pendingDelete, setPendingDelete] = useState<InstrumentSummary | null>(null)

  const load = () => {
    api
      .get<InstrumentSummary[]>('/api/instruments')
      .then(setItems)
      .catch((error) => notify(error instanceof Error ? error.message : String(error), 'danger'))
  }
  useEffect(load, [notify])

  const remove = async () => {
    const target = pendingDelete
    setPendingDelete(null)
    if (!target) return
    try {
      await api.delete(`/api/instruments/${encodeURIComponent(target.device_id)}`)
      notify(`已删除设备 ${target.device_id}`, 'success')
      load()
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader
        title="设备接入"
        subtitle="扫描窗口、截图并标注锚点"
        actions={
          <Button variant="primary" onClick={() => navigate('/devices/new')}>
            <Plus className="h-4 w-4" />
            新建设备
          </Button>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        {items === null ? (
          <div className="text-sm text-fg-subtle">加载中…</div>
        ) : items.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-3 py-24 text-fg-subtle">
            <Crosshair className="h-8 w-8" strokeWidth={1.5} />
            <div className="text-sm">还没有接入任何设备</div>
            <Button variant="primary" size="sm" onClick={() => navigate('/devices/new')}>
              <Plus className="h-3.5 w-3.5" />
              新建设备
            </Button>
          </div>
        ) : (
          <div className="flex max-w-3xl flex-col gap-2">
            {items.map((item) => (
              <div
                key={item.device_id}
                role="button"
                tabIndex={0}
                onClick={() => navigate(`/devices/${encodeURIComponent(item.device_id)}`)}
                onKeyDown={(event) => event.key === 'Enter' && navigate(`/devices/${encodeURIComponent(item.device_id)}`)}
                className="group flex cursor-pointer items-center gap-4 rounded-lg border border-border bg-bg px-3 py-2.5 transition-colors hover:border-border-strong hover:bg-subtle"
              >
                <DeviceThumb src={imageUrl(item.image_url)} />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-semibold" title={item.device_id}>
                    {item.device_id}
                  </div>
                  <div className="mt-1 flex items-center gap-2">
                    <span className="min-w-0 truncate text-xs text-fg-muted" title={item.title_contains}>
                      {item.title_contains || '未设置窗口标题'}
                    </span>
                    <Badge>{item.anchor_count} 锚点</Badge>
                    <Badge>{item.ocr_anchor_count} OCR</Badge>
                    <Badge>{item.view_count} 视图</Badge>
                  </div>
                </div>
                <div onClick={(event) => event.stopPropagation()}>
                  <Menu
                    items={[
                      {
                        label: '删除设备',
                        danger: true,
                        onSelect: () => setPendingDelete(item),
                      },
                    ]}
                  />
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
      <ConfirmDialog
        open={pendingDelete !== null}
        onOpenChange={(open) => !open && setPendingDelete(null)}
        title="删除设备"
        message={`将删除设备「${pendingDelete?.device_id ?? ''}」的锚点配置与校准截图，引用它的工作流将无法运行。继续？`}
        confirmLabel="删除"
        danger
        onConfirm={() => void remove()}
      />
    </div>
  )
}

/** 设备缩略图：没有图片（接口 404）时显示占位。 */
function DeviceThumb({ src }: { src: string }) {
  const [failed, setFailed] = useState(false)
  return (
    <div className="flex h-16 w-24 shrink-0 items-center justify-center overflow-hidden rounded-md bg-surface ring-1 ring-border">
      {!failed ? <img src={src} alt="" onError={() => setFailed(true)} className="h-full w-full object-cover" /> : <span className="text-sm font-bold text-fg-subtle">SA</span>}
    </div>
  )
}
