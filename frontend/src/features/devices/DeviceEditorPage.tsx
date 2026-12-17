import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { ArrowLeft, ImagePlus, Sparkles, UploadCloud } from 'lucide-react'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/Dialog'
import { Menu } from '../../components/ui/Menu'
import { PageHeader } from '../../components/layout/PageHeader'
import { Tabs } from '../../components/ui/Tabs'
import { api, imageUrl } from '../../lib/api'
import { clampRect } from '../../lib/geometry'
import { validateDeviceId } from '../../lib/validation'
import {
  anchorFromDefinition,
  applyAiDraft,
  buildSavePayload,
  newAnchorId,
  newView,
  newViewId,
  validationRoiId,
  type AnchorDraft,
  type Roi,
  type ViewDraft,
} from '../../lib/devices'
import type { InstrumentDetail, InstrumentSummary } from '../../types/api'
import { useUiStore } from '../../stores/ui'
import { AnchorInspector } from './AnchorInspector'
import { AiAssistDialog } from './AiAssistDialog'
import { OcrPreviewDialog } from './OcrPreviewDialog'
import { PromptDialog } from './PromptDialog'
import { RoiCanvas } from './RoiCanvas'
import { WindowScanner } from './WindowScanner'

const DEFAULT_ROI = { x: 60, y: 80, width: 180, height: 70 }
const IMAGE_FILTER = '图片文件 (*.png *.jpg *.jpeg *.webp *.gif);;所有文件 (*.*)'

/** 设备接入编辑页：左栏设备信息/窗口扫描，中栏视图与 ROI 画布，右栏锚点。 */
export function DeviceEditorPage() {
  const navigate = useNavigate()
  const params = useParams<{ id: string }>()
  const isNew = params.id === 'new'
  const notify = useUiStore((state) => state.notify)

  const [deviceId, setDeviceId] = useState('')
  const [imagePreview, setImagePreview] = useState<string | null>(null)
  const [imagePath, setImagePath] = useState('')
  const [views, setViews] = useState<ViewDraft[]>([{ ...newView('main') }])
  const [currentViewId, setCurrentViewId] = useState('main')
  const [selectedAnchorId, setSelectedAnchorId] = useState<string | null>(null)
  const [aiReasoning, setAiReasoning] = useState<string | null>(null)
  const [aiOpen, setAiOpen] = useState(false)
  const [aiBusy, setAiBusy] = useState(false)
  const [aiError, setAiError] = useState<string | null>(null)
  const [aiLabel, setAiLabel] = useState('未配置')
  const [ocrPreview, setOcrPreview] = useState<{ anchorId: string; mode: string; text: string; confidence: number; detail: string } | null>(null)
  const [prompt, setPrompt] = useState<{ kind: 'anchor' | 'view' } | null>(null)
  const [confirmDeleteView, setConfirmDeleteView] = useState(false)
  const [confirmDeleteDevice, setConfirmDeleteDevice] = useState(false)
  const [stub, setStub] = useState(false)
  const [saved, setSaved] = useState<InstrumentSummary[]>([])
  const [ready, setReady] = useState(isNew)

  const current = views.find((view) => view.viewId === currentViewId) ?? views[0] as ViewDraft
  const validation = deviceId ? validateDeviceId(deviceId) : { ok: false, message: '' }

  const loadSaved = useCallback(() => {
    api
      .get<InstrumentSummary[]>('/api/instruments')
      .then(setSaved)
      .catch(() => setSaved([]))
  }, [])
  useEffect(() => {
    void loadSaved()
    api.get<{ label: string }>('/api/instruments/ai-label').then((r) => setAiLabel(r.label)).catch(() => undefined)
  }, [loadSaved])

  // 加载已保存设备
  useEffect(() => {
    if (isNew) return
    let cancelled = false
    ;(async () => {
      try {
        const detail = await api.get<InstrumentDetail>(`/api/instruments/${encodeURIComponent(params.id ?? '')}`)
        if (cancelled) return
        setDeviceId(detail.profile_id)
        setImagePath(detail.image_path ?? '')
        setImagePreview(detail.image_path ? imageUrl(detail.image_url) : null)
        const loaded: ViewDraft[] = detail.views.length ? detail.views.map((view) => {
          const sig = view.window_signature
          const built = view.anchors.map((definition) => anchorFromDefinition(definition))
          return {
            viewId: view.view_id,
            title: sig.title_contains ?? '',
            capture: null,
            captureMetadata: {
              width: sig.screenshot_size?.width ?? 0,
              height: sig.screenshot_size?.height ?? 0,
              originX: sig.capture_screen_origin_x ?? 0,
              originY: sig.capture_screen_origin_y ?? 0,
              offsetX: sig.capture_origin_x ?? 0,
              offsetY: sig.capture_origin_y ?? 0,
            },
            captureMode: sig.capture_mode === 'screen_canvas' ? 'screen_canvas' : 'window',
            captureWindows: sig.capture_windows ?? [],
            rois: built.flatMap((item) => item.rois),
            anchors: built.map((item) => item.anchor),
          }
        }) : [newView('main', detail.window_signature.title_contains ?? '')]
        setViews(loaded)
        setCurrentViewId('main')
        setReady(true)
        // 截图异步补齐
        for (const view of loaded) {
          const url = detail.views.find((item) => item.view_id === view.viewId)?.capture_url
          if (!url) continue
          try {
            const dataUrl = await fetchAsDataUrl(imageUrl(url))
            if (!cancelled) setViews((prev) => prev.map((item) => (item.viewId === view.viewId ? { ...item, capture: dataUrl } : item)))
          } catch {
            /* 该视图没有截图 */
          }
        }
      } catch (error) {
        notify(error instanceof Error ? error.message : String(error), 'danger')
        navigate('/devices')
      }
    })()
    return () => {
      cancelled = true
    }
  }, [isNew, params.id, notify, navigate])

  const updateView = (viewId: string, patch: Partial<ViewDraft>) => {
    setViews((prev) => prev.map((view) => (view.viewId === viewId ? { ...view, ...patch } : view)))
  }

  const imageSize = useMemo(
    () => ({ width: current.captureMetadata?.width ?? 0, height: current.captureMetadata?.height ?? 0 }),
    [current],
  )

  const changeRois = (rois: Roi[]) => updateView(current.viewId, { rois })

  // ---- 锚点操作 ----
  const addAnchor = (id: string) => {
    const offset = current.anchors.length % 5
    const roi: Roi = { id, kind: 'action', ...(imageSize.width ? clampRect({ ...DEFAULT_ROI, x: DEFAULT_ROI.x + offset * 24, y: DEFAULT_ROI.y + offset * 18 }, imageSize) : DEFAULT_ROI) }
    updateView(current.viewId, { anchors: [...current.anchors, { id, precheckMode: 'none', validationRegion: 'target', imageThreshold: null }], rois: [...current.rois, roi] })
    setSelectedAnchorId(id)
  }

  const renameAnchor = (oldId: string, newId: string) => {
    if (current.anchors.some((anchor) => anchor.id === newId)) {
      notify(`锚点 ID「${newId}」已存在`, 'warning')
      return
    }
    updateView(current.viewId, {
      anchors: current.anchors.map((anchor) => (anchor.id === oldId ? { ...anchor, id: newId } : anchor)),
      rois: current.rois.map((roi) => (roi.id === oldId ? { ...roi, id: newId } : roi.id === validationRoiId(oldId) ? { ...roi, id: validationRoiId(newId) } : roi)),
    })
    setSelectedAnchorId(newId)
  }

  const deleteAnchor = (id: string) => {
    updateView(current.viewId, {
      anchors: current.anchors.filter((anchor) => anchor.id !== id),
      rois: current.rois.filter((roi) => roi.id !== id && roi.id !== validationRoiId(id)),
    })
    if (selectedAnchorId === id) setSelectedAnchorId(null)
  }

  const setPrecheck = (id: string, mode: AnchorDraft['precheckMode']) => {
    let rois = current.rois
    if (mode === 'none') rois = rois.filter((roi) => roi.id !== validationRoiId(id))
    updateView(current.viewId, {
      anchors: current.anchors.map((anchor) => (anchor.id === id ? { ...anchor, precheckMode: mode, validationRegion: mode === 'none' ? 'target' : anchor.validationRegion } : anchor)),
      rois,
    })
  }

  const setValidationRegion = (id: string, region: AnchorDraft['validationRegion']) => {
    const target = current.rois.find((roi) => roi.id === id)
    let rois = current.rois.filter((roi) => roi.id !== validationRoiId(id))
    if (region === 'custom' && target) {
      const size = imageSize.width ? imageSize : { width: target.x + target.width + 200, height: target.y + target.height + 120 }
      rois = [...rois, { id: validationRoiId(id), kind: 'validation', ...clampRect({ x: target.x, y: Math.max(0, target.y + target.height + 8), width: target.width, height: 40 }, size) }]
    }
    updateView(current.viewId, { anchors: current.anchors.map((anchor) => (anchor.id === id ? { ...anchor, validationRegion: region } : anchor)), rois })
  }

  const onContextRoi = (id: string) => {
    const roi = current.rois.find((item) => item.id === id)
    if (!roi) return
    if (roi.kind === 'validation') {
      const anchorId = id.endsWith('_validation') ? id.slice(0, -'_validation'.length) : id
      setValidationRegion(anchorId, 'target')
    } else {
      deleteAnchor(id)
    }
  }

  // ---- 视图操作 ----
  const addView = (viewId: string) => {
    const view: ViewDraft = { ...newView(viewId, current.title) }
    setViews((prev) => [...prev, view])
    setCurrentViewId(viewId)
    setSelectedAnchorId(null)
  }

  const deleteCurrentView = () => {
    setConfirmDeleteView(false)
    if (current.viewId === 'main') return
    const remaining = views.filter((view) => view.viewId !== current.viewId)
    setViews(remaining)
    setCurrentViewId('main')
    setSelectedAnchorId(null)
  }

  // ---- 截图 ----
  const onCaptured = (outcome: { viewId: string; capture: string; metadata: { width: number; height: number; origin_x: number; origin_y: number; window_x: number; window_y: number; offset_x: number; offset_y: number }; mode: 'window' | 'screen_canvas'; windows: { title: string; hwnd: number }[] }) => {
    const target = views.find((view) => view.viewId === outcome.viewId)
    updateView(outcome.viewId, {
      capture: outcome.capture,
      captureMetadata: {
        width: outcome.metadata.width,
        height: outcome.metadata.height,
        originX: outcome.metadata.origin_x,
        originY: outcome.metadata.origin_y,
        windowX: outcome.metadata.window_x,
        windowY: outcome.metadata.window_y,
        offsetX: outcome.metadata.offset_x,
        offsetY: outcome.metadata.offset_y,
      },
      captureMode: outcome.mode,
      captureWindows: outcome.windows,
      title: target?.title || '',
    })
  }

  const onTitlePicked = (title: string) => {
    if (!current.title) updateView(current.viewId, { title })
  }

  // ---- AI 辅助 ----
  const runAi = async (promptText: string) => {
    setAiBusy(true)
    setAiError(null)
    try {
      const meta = current.captureMetadata
      const context: Record<string, unknown> = {
        device_id: deviceId,
        title_contains: current.title,
        window_title: current.title,
        capture_width: meta?.width ?? 0,
        capture_height: meta?.height ?? 0,
      }
      if (current.capture) context.screenshot = { mime_type: 'image/png', data: current.capture.split(',')[1] ?? '' }
      const result = await api.post<{ profile: Parameters<typeof applyAiDraft>[1]; reasoning: string }>('/api/instruments/ai-draft', { prompt: promptText, context })
      const before = views.find((view) => view.viewId === current.viewId)?.anchors.length ?? 0
      const next = applyAiDraft(views, result.profile, current.viewId)
      setViews(next)
      setAiReasoning(result.reasoning)
      setAiOpen(false)
      const after = next.find((view) => view.viewId === current.viewId)?.anchors.length ?? 0
      notify(`AI 已生成 ${after} 个锚点${before ? `，替换了原来的 ${before} 个` : ''}`, 'success')
    } catch (error) {
      setAiError(error instanceof Error ? error.message : String(error))
    } finally {
      setAiBusy(false)
    }
  }

  // ---- 校验预览 ----
  const runOcrPreview = async () => {
    const anchor = current.anchors.find((item) => item.precheckMode !== 'none')
    if (!anchor) {
      notify('当前视图没有配置执行前校验的锚点', 'warning')
      return
    }
    if (!current.capture) {
      notify('请先截图', 'warning')
      return
    }
    const region = (anchor.validationRegion === 'custom' ? current.rois.find((roi) => roi.id === validationRoiId(anchor.id)) : current.rois.find((roi) => roi.id === anchor.id))
    if (!region) {
      notify(`锚点 ${anchor.id} 缺少校验区域`, 'warning')
      return
    }
    try {
      const reading = await api.post<{ roi: string; text: string; confidence: number; detail: string }>('/api/instruments/ocr-preview', {
        capture_png: current.capture,
        anchor: { id: anchor.id, action_region: { pixel: { x: region.x, y: region.y, width: region.width, height: region.height } } },
      })
      setOcrPreview({ anchorId: anchor.id, mode: anchor.precheckMode, text: reading.text, confidence: reading.confidence, detail: reading.detail })
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  // ---- 设备图片 ----
  const pickImage = async () => {
    try {
      const result = await api.post<{ path: string | null }>('/api/shell/pick-path', { kind: 'file', title: '选择设备图片', file_filter: IMAGE_FILTER })
      if (result.path) {
        setImagePath(result.path)
        setImagePreview(result.path)
      }
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'warning')
    }
  }

  // ---- 保存 / 发布 / 删除 ----
  const save = async () => {
    const check = validateDeviceId(deviceId)
    if (!check.ok) {
      notify(check.message, 'warning')
      return
    }
    const main = views.find((view) => view.viewId === 'main')
    if (!main?.title.trim()) {
      notify('请先在 main 视图填写主窗口标题', 'warning')
      return
    }
    if (views.every((view) => view.anchors.length === 0)) {
      notify('请至少添加一个锚点', 'warning')
      return
    }
    const { payload, errors } = buildSavePayload(views, main.capture)
    if (errors.length) {
      notify(errors.join('；'), 'warning')
      return
    }
    payload.device_image_path = imagePath
    try {
      const result = await api.put<InstrumentDetail>(`/api/instruments/${encodeURIComponent(deviceId)}`, payload)
      notify(`设备 ${result.profile_id} 已保存，锚点数：${result.anchors.length}`, 'success')
      navigate('/devices')
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const publish = async () => {
    const main = views.find((view) => view.viewId === 'main')
    try {
      const result = await api.post<{ ok: boolean; failed_views: string[] }>(`/api/instruments/${encodeURIComponent(deviceId)}/publish`, {
        window_title: main?.title ?? '',
        image_path: imagePath,
      })
      if (result.ok) notify('已发布到平台，各视图校准截图已上传', 'success')
      else notify(`锚点配置已同步，但以下视图截图上传失败：${result.failed_views.join('、')}，请重新发布`, 'warning')
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const removeDevice = async () => {
    setConfirmDeleteDevice(false)
    try {
      await api.delete(`/api/instruments/${encodeURIComponent(deviceId)}`)
      notify(`已删除设备 ${deviceId}`, 'success')
      navigate('/devices')
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  const viewTabs = useMemo(() => views.map((view) => ({ value: view.viewId, label: view.viewId })), [views])

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <PageHeader
        title={isNew ? '新建设备' : deviceId || '设备接入'}
        subtitle="设备 ID 使用「体系-实验室-产品型号-设备编号」四段格式"
        actions={
          <>
            <Button variant="ghost" onClick={() => navigate('/devices')}>
              <ArrowLeft className="h-4 w-4" />
              返回
            </Button>
            <Button variant="default" disabled={isNew} onClick={() => void publish()}>
              <UploadCloud className="h-4 w-4" />
              发布到平台
            </Button>
            <Button variant="primary" onClick={() => void save()}>
              保存
            </Button>
            <Menu items={[{ label: '删除设备', danger: true, hidden: isNew, onSelect: () => setConfirmDeleteDevice(true) }]} />
          </>
        }
      />
      <div className="grid min-h-0 flex-1 grid-cols-[300px_minmax(0,1fr)_340px] grid-rows-[minmax(0,1fr)]">
        {/* 左栏 */}
        <aside className="flex min-h-0 flex-col overflow-y-auto border-r border-border bg-bg">
          <div className="border-b border-border p-4">
            <div className="mb-2 text-xs font-medium text-fg-subtle">设备信息</div>
            <label className="block text-xs text-fg-muted">
              设备 ID
              <input
                value={deviceId}
                onChange={(event) => setDeviceId(event.target.value)}
                placeholder="氟基-2236实验室-元能极片电阻仪-01"
                className={`mt-1 h-8 w-full rounded-md border bg-surface px-2.5 text-sm focus:outline-none focus:ring-2 ${
                  deviceId && !validation.ok ? 'border-danger focus:ring-danger/20' : 'border-border-strong focus:border-accent focus:ring-accent/20'
                }`}
              />
              {deviceId && !validation.ok ? <div className="mt-1 text-[11px] text-danger">{validation.message}</div> : null}
            </label>
            <div className="mt-3 flex items-center gap-3">
              <div className="flex h-14 w-20 shrink-0 items-center justify-center overflow-hidden rounded-md bg-surface ring-1 ring-border">
                {imagePreview ? <img src={imagePreview} alt="" className="h-full w-full object-cover" /> : <span className="text-xs font-bold text-fg-subtle">图片</span>}
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-xs text-fg-muted">设备展示图片（发布时上传）</div>
                <div className="mt-1 flex gap-2">
                  <Button size="sm" onClick={() => void pickImage()}>
                    <ImagePlus className="h-3.5 w-3.5" />
                    选择
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => { setImagePath(''); setImagePreview(null) }}>
                    清除
                  </Button>
                </div>
              </div>
            </div>
            <div className="mt-3 text-xs text-fg-muted">
              窗口标题
              <div className="mt-1 h-8 rounded-md bg-subtle px-2.5 leading-8 text-fg truncate" title={current.title}>
                {current.title || <span className="text-fg-subtle">选择窗口后自动带出</span>}
              </div>
            </div>
          </div>
          <WindowScanner viewId={current.viewId} stub={stub} onCaptured={onCaptured} onTitlePicked={onTitlePicked} onStubDetected={setStub} />
          <div className="flex min-h-0 flex-1 flex-col">
            <div className="px-4 pb-2 pt-4 text-xs font-medium text-fg-subtle">已保存设备</div>
            <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
              {saved.length === 0 ? <div className="px-2 py-4 text-center text-xs text-fg-subtle">暂无</div> : null}
              {saved.map((item) => (
                <button
                  key={item.device_id}
                  type="button"
                  onClick={() => navigate(`/devices/${encodeURIComponent(item.device_id)}`)}
                  className="mb-0.5 flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left hover:bg-subtle"
                >
                  <span className="min-w-0 flex-1 truncate text-sm">{item.device_id}</span>
                  <Badge>{item.anchor_count}</Badge>
                </button>
              ))}
            </div>
          </div>
        </aside>

        {/* 中栏 */}
        <section className="flex min-h-0 flex-col bg-surface">
          <div className="flex h-11 shrink-0 items-center justify-between gap-3 border-b border-border px-4">
            <div className="flex min-w-0 items-center gap-2">
              <Tabs value={current.viewId} onChange={setCurrentViewId} items={viewTabs} />
              <Button variant="ghost" size="sm" onClick={() => setPrompt({ kind: 'view' })}>
                + 新增视图
              </Button>
              <Menu
                items={[{ label: '删除视图', danger: true, hidden: current.viewId === 'main', onSelect: () => setConfirmDeleteView(true) }]}
              />
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              <Button variant="ghost" size="sm" onClick={() => setPrompt({ kind: 'anchor' })}>
                + 添加锚点
              </Button>
              <Button variant="ghost" size="sm" disabled={aiBusy} onClick={() => { setAiError(null); setAiOpen(true) }}>
                <Sparkles className="h-3.5 w-3.5" />
                AI 辅助接入
              </Button>
              <Button variant="ghost" size="sm" onClick={() => void runOcrPreview()}>
                校验预览
              </Button>
            </div>
          </div>
          <label className="flex shrink-0 items-center gap-2 border-b border-border px-4 py-1.5 text-xs text-fg-muted">
            视图窗口标题
            <input
              value={current.title}
              onChange={(event) => updateView(current.viewId, { title: event.target.value })}
              placeholder="该视图对应的目标窗口标题"
              className="h-7 flex-1 rounded-md border border-transparent bg-transparent px-2 text-xs text-fg hover:border-border-strong focus:border-accent focus:outline-none"
            />
          </label>
          {!ready ? <div className="p-6 text-sm text-fg-subtle">加载中…</div> : <RoiCanvas image={current.capture} imageSize={imageSize} rois={current.rois} selectedId={selectedAnchorId} onSelect={setSelectedAnchorId} onChange={changeRois} onContextRoi={onContextRoi} />}
        </section>

        {/* 右栏 */}
        <aside className="flex min-h-0 flex-col border-l border-border">
          <AnchorInspector
            anchors={current.anchors}
            rois={current.rois}
            selectedId={selectedAnchorId}
            onSelect={setSelectedAnchorId}
            onRename={renameAnchor}
            onPrecheckChange={setPrecheck}
            onValidationRegionChange={setValidationRegion}
            onDelete={deleteAnchor}
            onAdd={() => setPrompt({ kind: 'anchor' })}
            onAiAssist={() => { setAiError(null); setAiOpen(true) }}
            onOcrPreview={() => void runOcrPreview()}
            aiReasoning={aiReasoning}
          />
        </aside>
      </div>

      <PromptDialog
        open={prompt?.kind === 'anchor'}
        title="添加锚点"
        label="锚点 ID"
        defaultValue={newAnchorId(current.anchors)}
        validate={(value) => (current.anchors.some((anchor) => anchor.id === value) ? '锚点 ID 已存在' : null)}
        onCancel={() => setPrompt(null)}
        onSubmit={(value) => { setPrompt(null); addAnchor(value) }}
      />
      <PromptDialog
        open={prompt?.kind === 'view'}
        title="新增视图"
        label="视图 ID"
        defaultValue={newViewId(views)}
        validate={(value) => (views.some((view) => view.viewId === value) ? '视图 ID 已存在' : null)}
        onCancel={() => setPrompt(null)}
        onSubmit={(value) => { setPrompt(null); addView(value) }}
      />
      <AiAssistDialog open={aiOpen} aiLabel={aiLabel} busy={aiBusy} error={aiError} onCancel={() => setAiOpen(false)} onGenerate={(text) => void runAi(text)} />
      <OcrPreviewDialog preview={ocrPreview} onClose={() => setOcrPreview(null)} />
      <ConfirmDialog
        open={confirmDeleteView}
        onOpenChange={setConfirmDeleteView}
        title="删除视图"
        message={`删除视图「${current.viewId}」会丢弃该视图的全部锚点与截图，保存后生效。继续？`}
        confirmLabel="删除"
        danger
        onConfirm={deleteCurrentView}
      />
      <ConfirmDialog
        open={confirmDeleteDevice}
        onOpenChange={setConfirmDeleteDevice}
        title="删除设备"
        message={`将删除设备「${deviceId}」的锚点配置与校准截图。继续？`}
        confirmLabel="删除"
        danger
        onConfirm={() => void removeDevice()}
      />
    </div>
  )
}

async function fetchAsDataUrl(url: string): Promise<string> {
  const response = await fetch(url)
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  const blob = await response.blob()
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(blob)
  })
}
