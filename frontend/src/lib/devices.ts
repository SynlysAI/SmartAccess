/** 设备接入页的前端草稿模型与保存载荷组装。 */

export type PrecheckMode = 'none' | 'image' | 'text' | 'image_text'

export interface Roi {
  id: string
  kind: 'action' | 'validation'
  x: number
  y: number
  width: number
  height: number
}

export interface AnchorDraft {
  id: string
  precheckMode: PrecheckMode
  validationRegion: 'target' | 'custom'
  imageThreshold: number | null
}

export interface CaptureMetadata {
  width: number
  height: number
  originX?: number
  originY?: number
  windowX?: number
  windowY?: number
  offsetX?: number
  offsetY?: number
}

export interface CaptureWindow {
  title: string
  hwnd: number
}

export interface ViewDraft {
  viewId: string
  title: string
  capture: string | null
  captureMetadata: CaptureMetadata | null
  captureMode: 'window' | 'screen_canvas'
  captureWindows: CaptureWindow[]
  rois: Roi[]
  anchors: AnchorDraft[]
}

export interface RegionPayload {
  x: number
  y: number
  width: number
  height: number
}

export interface AnchorPayload {
  id: string
  action_region: RegionPayload
  precheck: { mode: Exclude<PrecheckMode, 'none'>; region: RegionPayload; image_threshold: number | null } | null
}

export interface ViewPayload {
  view_id: string
  title_contains: string
  capture_png: string | null
  capture_metadata: {
    width: number
    height: number
    origin_x: number
    origin_y: number
    window_x: number
    window_y: number
    offset_x: number
    offset_y: number
    capture_mode: 'window' | 'screen_canvas'
  }
  capture_windows: CaptureWindow[]
  anchors: AnchorPayload[]
}

export interface InstrumentSavePayload {
  title_contains: string
  device_image_path: string
  main_capture_png: string | null
  views: ViewPayload[]
}

export const PRECHECK_OPTIONS: { value: PrecheckMode; label: string }[] = [
  { value: 'none', label: '无' },
  { value: 'image', label: '图像' },
  { value: 'text', label: '文字' },
  { value: 'image_text', label: '图像 + 文字' },
]

/** 校验区域 ROI 的固定命名：{锚点ID}_validation。 */
export function validationRoiId(anchorId: string): string {
  return `${anchorId}_validation`
}

/** 新建一个空视图草稿。 */
export function newView(viewId: string, title = ''): ViewDraft {
  return {
    viewId,
    title,
    capture: null,
    captureMetadata: null,
    captureMode: 'window',
    captureWindows: [],
    rois: [],
    anchors: [],
  }
}

/** 生成下一个锚点 ID（anchor_N）。 */
export function newAnchorId(anchors: { id: string }[]): string {
  let index = 1
  const used = new Set(anchors.map((anchor) => anchor.id))
  while (used.has(`anchor_${index}`)) index += 1
  return `anchor_${index}`
}

/** 生成下一个视图 ID（view_N）。 */
export function newViewId(views: { viewId: string }[]): string {
  let index = 1
  const used = new Set(views.map((view) => view.viewId))
  while (used.has(`view_${index}`)) index += 1
  return `view_${index}`
}

function regionOf(roi: Roi): RegionPayload {
  return { x: roi.x, y: roi.y, width: roi.width, height: roi.height }
}

/** 组装保存载荷并做前端预检；errors 非空时不应发起保存。

 * 校验区域「与目标一致」时不要求单独的 validation ROI，直接复用目标区域。
 */
export function buildSavePayload(
  views: ViewDraft[],
  mainCapture: string | null,
): { payload: InstrumentSavePayload; anchors: AnchorPayload[]; views: ViewPayload[]; errors: string[] } {
  const errors: string[] = []
  const allAnchors: AnchorPayload[] = []
  const viewPayloads: ViewPayload[] = []
  for (const view of views) {
    const meta = view.captureMetadata
    const roiMap = new Map(view.rois.map((roi) => [roi.id, roi]))
    const anchors: AnchorPayload[] = view.anchors.map((anchor) => {
      const target = roiMap.get(anchor.id)
      if (!target || target.kind !== 'action') {
        errors.push(`锚点 ${anchor.id} 缺少目标区域`)
      }
      let precheck: AnchorPayload['precheck'] = null
      if (anchor.precheckMode !== 'none') {
        const validation =
          anchor.validationRegion === 'target' ? target : roiMap.get(validationRoiId(anchor.id))
        if (!validation) {
          errors.push(`锚点 ${anchor.id} 已配置执行前校验，但缺少校验区域`)
        } else {
          precheck = {
            mode: anchor.precheckMode,
            region: regionOf(validation),
            image_threshold: anchor.imageThreshold,
          }
        }
      }
      return {
        id: anchor.id,
        action_region: target ? regionOf(target) : { x: 0, y: 0, width: 0, height: 0 },
        precheck,
      }
    })
    if (!meta) errors.push(`视图 ${view.viewId} 缺少截图尺寸，请先截图`)
    allAnchors.push(...anchors)
    viewPayloads.push({
      view_id: view.viewId,
      title_contains: view.title,
      capture_png: view.capture,
      capture_metadata: {
        width: meta?.width ?? 0,
        height: meta?.height ?? 0,
        origin_x: meta?.originX ?? 0,
        origin_y: meta?.originY ?? 0,
        window_x: meta?.windowX ?? 0,
        window_y: meta?.windowY ?? 0,
        offset_x: meta?.offsetX ?? 0,
        offset_y: meta?.offsetY ?? 0,
        capture_mode: view.captureMode,
      },
      capture_windows: view.captureWindows,
      anchors,
    })
  }
  const payload: InstrumentSavePayload = {
    title_contains: views[0]?.title ?? '',
    device_image_path: '',
    main_capture_png: mainCapture,
    views: viewPayloads,
  }
  return { payload, anchors: allAnchors, views: viewPayloads, errors }
}

/** 把 AI 建议里的目标视图锚点覆盖到草稿；其它视图原样保留。

 * AI 契约里的坐标是像素值；有 precheck 的锚点同时创建独立校验 ROI。
 */
export function applyAiDraft(
  views: ViewDraft[],
  profile: { views: Array<{ view_id: string; screenshot_size?: { width: number; height: number } | null; anchors?: unknown[] }> },
  targetViewId: string,
): ViewDraft[] {
  const aiView = profile.views.find((view) => view.view_id === targetViewId) ?? profile.views[0]
  const anchorDefs = (aiView?.anchors ?? []) as Parameters<typeof anchorFromDefinition>[0][]
  const built = anchorDefs.map((definition) => anchorFromDefinition(definition))
  const size = aiView?.screenshot_size
  return views.map((view) => {
    if (view.viewId !== targetViewId || !aiView) return view
    return {
      ...view,
      captureMetadata: size ? { ...(view.captureMetadata ?? {}), width: size.width, height: size.height } : view.captureMetadata,
      anchors: built.map((item) => item.anchor),
      rois: built.flatMap((item) => item.rois),
    }
  })
}

/** 已保存契约中的锚点 → 草稿（像素区域）。 */
export function anchorFromDefinition(definition: {
  id: string
  action_region: { pixel: RegionPayload }
  precheck: { mode: string; region: { pixel: RegionPayload }; image_threshold?: number | null } | null
}): { anchor: AnchorDraft; rois: Roi[] } {
  const target = definition.action_region.pixel
  const rois: Roi[] = [{ id: definition.id, kind: 'action', ...target }]
  const precheck = definition.precheck
  if (precheck && precheck.mode !== 'none') {
    rois.push({ id: validationRoiId(definition.id), kind: 'validation', ...precheck.region.pixel })
  }
  return {
    anchor: {
      id: definition.id,
      precheckMode: precheck && precheck.mode !== 'none' ? (precheck.mode as PrecheckMode) : 'none',
      validationRegion: precheck && precheck.mode !== 'none' ? 'custom' : 'target',
      imageThreshold: precheck?.image_threshold ?? null,
    },
    rois,
  }
}

/** 矩形文本 `(x, y, w, h)`。 */
export function roiText(roi: Roi | undefined): string {
  if (!roi) return '-'
  return `(${Math.round(roi.x)}, ${Math.round(roi.y)}, ${Math.round(roi.width)}, ${Math.round(roi.height)})`
}
