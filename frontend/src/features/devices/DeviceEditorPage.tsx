import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { useNavigate, useParams } from 'react-router'
import { ArrowLeft, ImagePlus, UploadCloud } from 'lucide-react'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/Dialog'
import { Menu } from '../../components/ui/Menu'
import { PageHeader } from '../../components/layout/PageHeader'
import { Select } from '../../components/ui/fields'
import { api, imageUrl } from '../../lib/api'
import { cn } from '../../lib/cn'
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
import type { InstrumentDetail } from '../../types/api'
import { useUiStore } from '../../stores/ui'
import { AnchorTable, type AnchorDock } from './AnchorTable'
import { AiAssistDialog } from './AiAssistDialog'
import { OcrPreviewDialog } from './OcrPreviewDialog'
import { PromptDialog } from './PromptDialog'
import { RoiCanvas } from './RoiCanvas'
import { WindowScanner } from './WindowScanner'

const DEFAULT_ROI = { x: 60, y: 80, width: 180, height: 70 }
const IMAGE_FILTER = '图片文件 (*.png *.jpg *.jpeg *.webp *.gif);;所有文件 (*.*)'
const DEFAULT_TABLE_HEIGHT = 264
const MIN_TABLE_HEIGHT = 120
const MIN_CANVAS_HEIGHT = 240
const LEFT_WIDTH = 300
const TABLE_WIDTH = 340
const LAYOUT_KEY = 'smartaccess.deviceEditorLayout'

/** 平台上已接入的设备档案（发布前查冲突用，只取展示需要的字段）。 */
interface PlatformDevice {
  device_id: string
  node_id: string
  name: string
  window_title: string
  published_by: string
  updated_at: string
  anchors_updated_at: string
}

/** 发布前查平台设备的响应：checked=false 表示没查到（网络错误、无权限等），不能判断是否冲突。 */
interface PlatformDeviceCheck {
  checked: boolean
  exists: boolean
  /** 平台记录里的 node_id 是否等于本机执行端 ID；相同即本机之前发布的，当作更新 */
  same_node: boolean
  device: PlatformDevice | null
  detail: string
}

function readDock(): AnchorDock {
  try {
    const raw = JSON.parse(window.localStorage.getItem(LAYOUT_KEY) ?? '{}') as { dock?: string }
    return raw.dock === 'right' ? 'right' : 'bottom'
  } catch {
    return 'bottom'
  }
}

/** 设备接入编辑页：左栏设备信息/窗口扫描（宽度可拖），右侧为视图画布与锚点表（可在底部或右侧之间切换）。 */
export function DeviceEditorPage() {
  const navigate = useNavigate()
  const params = useParams<{ id: string }>()
  const isNew = params.id === 'new'
  const notify = useUiStore((state) => state.notify)

  const [deviceId, setDeviceId] = useState('')
  const [imagePreview, setImagePreview] = useState<string | null>(null)
  /** 预览图加载失败（文件不存在或不是图片）：显示「无法预览」而不是浏览器的破损图标 */
  const [imageBroken, setImageBroken] = useState(false)
  const [imagePath, setImagePath] = useState('')
  const [views, setViews] = useState<ViewDraft[]>([{ ...newView('main') }])
  const [currentViewId, setCurrentViewId] = useState('main')
  const [selectedAnchorId, setSelectedAnchorId] = useState<string | null>(null)
  const [aiReasoning, setAiReasoning] = useState<string | null>(null)
  const [aiOpen, setAiOpen] = useState(false)
  const [aiBusy, setAiBusy] = useState(false)
  const [aiError, setAiError] = useState<string | null>(null)
  const [ocrPreview, setOcrPreview] = useState<{ anchorId: string; mode: string; text: string; confidence: number; detail: string } | null>(null)
  const [prompt, setPrompt] = useState<{ kind: 'anchor' | 'view' } | null>(null)
  const [confirmDeleteView, setConfirmDeleteView] = useState(false)
  const [confirmDeleteDevice, setConfirmDeleteDevice] = useState(false)
  /** 平台上已有同 ID 设备时暂存它，等用户在确认框里选「覆盖发布」；为空表示没有冲突 */
  const [pendingOverwrite, setPendingOverwrite] = useState<PlatformDevice | null>(null)
  /** 发布前没查到平台设备时暂存原因，等用户在确认框里选「仍然发布」；空串表示查询正常 */
  const [pendingUnknown, setPendingUnknown] = useState('')
  const [stub, setStub] = useState(false)
  const [ready, setReady] = useState(isNew)
  const areaRef = useRef<HTMLElement>(null)
  const [tableHeight, setTableHeight] = useState(DEFAULT_TABLE_HEIGHT)
  const [dock, setDock] = useState(readDock)

  const current = views.find((view) => view.viewId === currentViewId) ?? views[0] as ViewDraft
  const validation = deviceId ? validateDeviceId(deviceId) : { ok: false, message: '' }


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

  // 窗口标题跟随窗口扫描里选中的窗口，不可手动编辑
  const onTitlePicked = (title: string) => updateView(current.viewId, { title })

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
        // 保存前后端还没有这个设备的图片地址，本地路径又不能直接当图片地址用，
        // 所以走按路径取图的预览接口；保存后重新进入页面仍用 /{device_id}/image
        setImageBroken(false)
        setImagePreview(imageUrl(`/api/instruments/image-preview?path=${encodeURIComponent(result.path)}`))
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
      notify('请先在 main 视图选择窗口并截图，带出主窗口标题', 'warning')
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

  const doPublish = async () => {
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

  /**
   * 发布到平台：先只读查平台上的同 ID 设备，按结果分四种处理。
   * 平台上没有 → 直接发布；已有且属于本执行端 → 当作更新直接发布（后端记 info）；
   * 已有但属于别的执行端 → 弹覆盖确认；查询失败 → 弹「无法确认」确认框。
   */
  const publish = async () => {
    let conflict: PlatformDevice | null = null
    let unknownReason = ''
    try {
      const check = await api.get<PlatformDeviceCheck>(`/api/instruments/${encodeURIComponent(deviceId)}/platform-device`)
      if (!check.checked) unknownReason = check.detail || '查询平台设备失败'
      else if (check.exists && !check.same_node) conflict = check.device
    } catch (error) {
      unknownReason = error instanceof Error ? error.message : String(error)
    }
    if (unknownReason) {
      setPendingUnknown(unknownReason)
      return
    }
    if (conflict) {
      setPendingOverwrite(conflict)
      return
    }
    await doPublish()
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
  const mainTitle = views.find((view) => view.viewId === 'main')?.title ?? ''

  const changeDock = (next: AnchorDock) => {
    setDock(next)
    window.localStorage.setItem(LAYOUT_KEY, JSON.stringify({ dock: next }))
  }

  // 底部锚点表的分隔条：向上拖增高表格，画布至少保留 MIN_CANVAS_HEIGHT。左右栏宽度固定，不提供拖动
  const startResizeTable = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.preventDefault()
    const origin = event.clientY
    const start = tableHeight
    const areaHeight = areaRef.current?.getBoundingClientRect().height ?? 0
    const max = Math.max(MIN_TABLE_HEIGHT, areaHeight - MIN_CANVAS_HEIGHT)
    const onMove = (move: PointerEvent) => setTableHeight(Math.min(max, Math.max(MIN_TABLE_HEIGHT, start - (move.clientY - origin))))
    const onUp = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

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
            <Button variant="default" disabled={isNew} title="登录后才能发布设备" onClick={() => void publish()}>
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
      <div className="flex min-h-0 flex-1">
        {/* 左栏 */}
        <aside className="flex shrink-0 flex-col border-r border-border bg-bg" style={{ width: LEFT_WIDTH }}>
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
                {imagePreview && !imageBroken ? (
                  <img src={imagePreview} alt="" className="h-full w-full object-cover" onError={() => setImageBroken(true)} />
                ) : (
                  <span className="text-xs font-bold text-fg-subtle">{imageBroken ? '无法预览' : '图片'}</span>
                )}
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-xs text-fg-muted">设备展示图片（发布时上传）</div>
                <div className="mt-1 flex gap-2">
                  <Button size="sm" onClick={() => void pickImage()}>
                    <ImagePlus className="h-3.5 w-3.5" />
                    选择
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => { setImagePath(''); setImagePreview(null); setImageBroken(false) }}>
                    清除
                  </Button>
                </div>
              </div>
            </div>
            <div className="mt-3 text-xs text-fg-muted">
              主窗口标题
              <div className="mt-1 h-8 rounded-md bg-subtle px-2.5 leading-8 text-fg truncate" title={mainTitle}>
                {mainTitle || <span className="text-fg-subtle">选择窗口后自动带出</span>}
              </div>
            </div>
          </div>
          <WindowScanner viewId={current.viewId} stub={stub} onCaptured={onCaptured} onTitlePicked={onTitlePicked} onStubDetected={setStub} />
        </aside>

        {/* 右侧：视图画布 + 锚点表。锚点表可在底部与右侧之间切换；左右栏宽度固定 */}
        <section ref={areaRef} className={cn('flex min-h-0 min-w-0 flex-1 bg-surface', dock === 'bottom' ? 'flex-col' : 'flex-row')}>
          <div className="flex min-h-0 flex-1 flex-col">
            <div className="flex h-11 shrink-0 items-center justify-between gap-3 border-b border-border px-4">
              <div className="flex min-w-0 items-center gap-2">
                <label className="flex items-center gap-2 text-xs text-fg-muted">
                  视图
                  <Select value={currentViewId} onChange={(event) => setCurrentViewId(event.target.value)} className="h-7 w-40 px-2 text-xs font-medium text-fg">
                    {viewTabs.map((tab) => (
                      <option key={tab.value} value={tab.value}>
                        {tab.label}
                      </option>
                    ))}
                  </Select>
                </label>
                <Button variant="ghost" size="sm" onClick={() => setPrompt({ kind: 'view' })}>
                  + 新增视图
                </Button>
                <Menu items={[{ label: '删除视图', danger: true, hidden: current.viewId === 'main', onSelect: () => setConfirmDeleteView(true) }]} />
              </div>
              <label className="flex shrink-0 items-center gap-2 text-xs text-fg-muted">
                视图窗口标题
                <input
                  readOnly
                  value={current.title}
                  placeholder="选择窗口后自动带出"
                  title="窗口标题随所选窗口自动带出，不可手动修改"
                  className="h-7 w-56 cursor-default rounded-md border border-transparent bg-subtle px-2 text-xs text-fg truncate focus:outline-none"
                />
              </label>
            </div>
            {!ready ? (
              <div className="flex flex-1 items-center justify-center text-sm text-fg-subtle">加载中…</div>
            ) : (
              <RoiCanvas image={current.capture} imageSize={imageSize} rois={current.rois} selectedId={selectedAnchorId} onSelect={setSelectedAnchorId} onChange={changeRois} onContextRoi={onContextRoi} />
            )}
          </div>
          {dock === 'bottom' ? (
            <div
              role="separator"
              aria-orientation="horizontal"
              aria-label="调整锚点表高度"
              onPointerDown={startResizeTable}
              className="h-1 w-full shrink-0 cursor-row-resize bg-border transition-colors hover:bg-accent/50"
            />
          ) : null}
          <div className={cn('flex shrink-0 flex-col', dock === 'right' && 'border-l border-border')} style={dock === 'bottom' ? { height: tableHeight } : { width: TABLE_WIDTH }}>
            <AnchorTable
              anchors={current.anchors}
              rois={current.rois}
              selectedId={selectedAnchorId}
              dock={dock}
              onDockChange={changeDock}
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
          </div>
        </section>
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
      <AiAssistDialog open={aiOpen} busy={aiBusy} error={aiError} onCancel={() => setAiOpen(false)} onGenerate={(text) => void runAi(text)} />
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
      <ConfirmDialog
        open={pendingOverwrite !== null}
        onOpenChange={(open) => !open && setPendingOverwrite(null)}
        title="平台上已有同名设备"
        message={
          <div className="space-y-2">
            <p>平台上已有设备 ID 为「{pendingOverwrite?.device_id ?? deviceId}」的设备：</p>
            <ul className="list-inside list-disc">
              <li>名称：{pendingOverwrite?.name || '（无）'}</li>
              <li>所属执行端：{pendingOverwrite?.node_id || '（无）'}</li>
              <li>发布人：{pendingOverwrite?.published_by || '（无）'}</li>
              <li>最近更新时间：{pendingOverwrite?.updated_at || pendingOverwrite?.anchors_updated_at || '（无）'}</li>
            </ul>
            <p>继续发布将覆盖它的锚点配置、设备图和视图截图（新配置里没有的旧截图会被删除），且平台无法回滚。</p>
          </div>
        }
        confirmLabel="覆盖发布"
        cancelLabel="取消"
        danger
        onConfirm={() => void doPublish()}
      />
      <ConfirmDialog
        open={pendingUnknown !== ''}
        onOpenChange={(open) => !open && setPendingUnknown('')}
        title="无法确认平台上是否已有同名设备"
        message={
          <div className="space-y-2">
            <p>
              无法确认平台上是否已有设备 ID 为「{deviceId}」的设备（原因：{pendingUnknown}）。
            </p>
            <p>继续发布可能覆盖已有设备，且平台无法回滚。</p>
          </div>
        }
        confirmLabel="仍然发布"
        cancelLabel="取消"
        danger
        onConfirm={() => void doPublish()}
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
