import { describe, expect, it } from 'vitest'
import { anchorFromDefinition, applyAiDraft, buildSavePayload, newAnchorId, newView, newViewId, validationRoiId } from './devices'

const view = (id: string, title = '主窗口') => ({ ...newView(id, title), captureMetadata: null })

describe('buildSavePayload', () => {
  it('maps rois and anchors into contract payload', () => {
    const v = { ...view('main'), captureMetadata: { width: 1000, height: 600 } }
    v.rois = [
      { id: 'start', kind: 'action', x: 10, y: 20, width: 50, height: 20 },
      { id: validationRoiId('start'), kind: 'validation', x: 10, y: 20, width: 50, height: 20 },
    ]
    v.anchors = [{ id: 'start', precheckMode: 'text', validationRegion: 'target', imageThreshold: null }]
    const payload = buildSavePayload([v], 'png')
    expect(payload.errors).toEqual([])
    expect(payload.anchors[0]).toMatchObject({ id: 'start', action_region: { x: 10, y: 20, width: 50, height: 20 } })
    expect(payload.anchors[0]?.precheck).toMatchObject({ mode: 'text', region: { x: 10, y: 20, width: 50, height: 20 } })
    expect(payload.views[0]).toMatchObject({
      view_id: 'main',
      title_contains: '主窗口',
      capture_metadata: { width: 1000, height: 600, capture_mode: 'window' },
    })
  })

  it('reports missing roi, missing validation roi and missing capture size', () => {
    const v = view('main')
    v.anchors = [{ id: 'a', precheckMode: 'none', validationRegion: 'target', imageThreshold: null }]
    const result = buildSavePayload([v], null)
    expect(result.errors).toEqual(['锚点 a 缺少目标区域', '视图 main 缺少截图尺寸，请先截图'])
    v.anchors = [{ id: 'b', precheckMode: 'text', validationRegion: 'custom', imageThreshold: null }]
    expect(buildSavePayload([{ ...v, captureMetadata: { width: 10, height: 10 } }], null).errors).toContain('锚点 b 已配置执行前校验，但缺少校验区域')
  })

  it('generates unique ids', () => {
    expect(newAnchorId([])).toBe('anchor_1')
    expect(newAnchorId([{ id: 'anchor_1' }])).toBe('anchor_2')
    expect(newViewId([view('main')])).toBe('view_1')
    expect(newViewId([view('main'), view('view_1')])).toBe('view_2')
  })
})

describe('applyAiDraft', () => {
  it('overrides only the target view anchors and keeps others', () => {
    const other = view('view_1', '弹窗')
    other.anchors = [{ id: 'keep', precheckMode: 'none', validationRegion: 'target', imageThreshold: null }]
    other.rois = [{ id: 'keep', kind: 'action', x: 1, y: 1, width: 5, height: 5 }]
    const main = view('main')
    const profile = {
      views: [
        {
          view_id: 'main',
          screenshot_size: { width: 800, height: 500 },
          anchors: [
            {
              id: 'btn',
              action_region: { pixel: { x: 10, y: 10, width: 40, height: 20 } },
              precheck: { mode: 'text', region: { pixel: { x: 10, y: 10, width: 40, height: 20 } } },
            },
            { id: 'name', action_region: { pixel: { x: 10, y: 50, width: 200, height: 24 } }, precheck: null },
          ],
        },
      ],
    }
    const [updatedMain, untouched] = applyAiDraft([main, other], profile, 'main')
    expect(updatedMain?.anchors.map((a) => a.id)).toEqual(['btn', 'name'])
    expect(updatedMain?.rois.map((r) => r.id)).toEqual(['btn', validationRoiId('btn'), 'name'])
    expect(updatedMain?.captureMetadata).toEqual({ width: 800, height: 500 })
    expect(untouched?.anchors[0]?.id).toBe('keep')
  })
})

describe('anchorFromDefinition', () => {
  it('creates validation roi when precheck exists', () => {
    const draft = anchorFromDefinition({
      id: 'a',
      action_region: { pixel: { x: 1, y: 2, width: 3, height: 4 } },
      precheck: { mode: 'image', region: { pixel: { x: 5, y: 6, width: 7, height: 8 } }, image_threshold: 0.9 },
    })
    expect(draft.anchor).toMatchObject({ id: 'a', precheckMode: 'image', validationRegion: 'custom', imageThreshold: 0.9 })
    expect(draft.rois).toEqual([
      { id: 'a', kind: 'action', x: 1, y: 2, width: 3, height: 4 },
      { id: validationRoiId('a'), kind: 'validation', x: 5, y: 6, width: 7, height: 8 },
    ])
  })
})
