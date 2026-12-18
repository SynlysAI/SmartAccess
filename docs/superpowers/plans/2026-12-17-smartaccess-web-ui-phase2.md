# SmartAccess Web UI 重构 · Phase 2（配置页：设备接入 / 工作流 / 模板）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用 Phase 1 的本地 API 与设计系统实现设备接入（含 ROI 画布、AI 辅助接入、校验预览）、工作流设计（步骤列表 + 内联检查器、递增规则、AI 生成、标准化检查）与模板/平台三页，替换占位页。

**Architecture:** 全部为 `frontend/` 内的 React 页面，数据只经 `lib/api.ts` 调 Phase 1 的端点；纯逻辑（载荷组装、步骤归一化、模板分支）放进 `lib/` 并单测；ROI 画布基于 Phase 1 的 `lib/geometry.ts`。布局沿用 Phase 1 重设计后的风格：白色通栏 + 单行页头 + 三栏分割线，不再套卡片。

**Tech Stack:** 同 Phase 1（React 19 / TS / Tailwind 4 / radix-ui / zustand / react-router 7 / Vitest）。

**Spec:** `docs/superpowers/specs/2026-12-17-smartaccess-web-ui-design.md` §8.2、§8.3、§8.5

## Global Constraints

- 分支 `feature/web-ui`；提交信息中文、标题 + 要点、不带 AI 共同编辑字样。
- 不改后端（API 已在 Phase 1 完成）；不改 `runtime/`、`shared/`。
- TypeScript strict、禁止 `any`；UI 文案中文；设计 token 只在 `tokens.css`。
- 只写纯逻辑单测；页面交互靠浏览器冒烟截图。
- 设备 ID 用 `validateDeviceId` 四段校验；递增模板用 `validateIncrementTemplate`。
- 旧 PyQt 页面的交互语义一比一保留（见盘点报告 §1.1/§1.3/§1.4），只改进 spec §1 列出的三个痛点。

## Review Focus

1. 设备保存：锚点区域坐标超出截图、或校验模式非 none 却没画校验区域 → 应在前端给出明确提示，不能发 400 才知道。
2. 工作流切换动作：从 ocr 切到 click 再切回 → OCR 字段应重置为默认值而非残留；wait 步骤的视图/锚点强制 main/空。
3. 模板删除分支：云端创建的模板不能出现「同时删除云端」选项。
4. AI 生成应用：设备 AI 建议只覆盖目标视图的锚点，不影响其它视图。
5. 画布缩放后拖拽：坐标换算必须按当前缩放/偏移反算到源像素。

---

### Task 1: 共享原语（表格、下拉菜单）

**Files:**
- Create: `frontend/src/components/ui/Table.tsx`、`frontend/src/components/ui/Menu.tsx`

- [ ] **Step 1: Table.tsx**
```tsx
import type { HTMLAttributes, ReactNode } from 'react'
import { cn } from '../../lib/cn'

export function Table({ className, ...props }: HTMLAttributes<HTMLTableElement>) {
  return <table className={cn('w-full border-collapse text-sm', className)} {...props} />
}
export function THead({ className, ...props }: HTMLAttributes<HTMLTableSectionElement>) {
  return <thead className={cn('bg-subtle/60 text-xs text-fg-muted', className)} {...props} />
}
export function TBody({ className, ...props }: HTMLAttributes<HTMLTableSectionElement>) {
  return <tbody className={cn('divide-y divide-border', className)} {...props} />
}
export function TR({ className, ...props }: HTMLAttributes<HTMLTableRowElement>) {
  return <tr className={cn('transition-colors hover:bg-subtle/60', className)} {...props} />
}
export function TH({ className, ...props }: HTMLAttributes<HTMLTableCellElement>) {
  return <th className={cn('h-9 px-3 text-left font-medium', className)} {...props} />
}
export function TD({ className, ...props }: HTMLAttributes<HTMLTableCellElement>) {
  return <td className={cn('px-3 py-2 align-middle', className)} {...props} />
}
export function EmptyRow({ colSpan, children }: { colSpan: number; children: ReactNode }) {
  return (
    <tr>
      <td colSpan={colSpan} className="px-3 py-10 text-center text-sm text-fg-subtle">{children}</td>
    </tr>
  )
}
```
- [ ] **Step 2: Menu.tsx**（radix DropdownMenu 封装：触发按钮 + 条目，条目 `danger` 红字，`hidden` 不渲染）
```tsx
import { DropdownMenu } from 'radix-ui'
import { MoreHorizontal } from 'lucide-react'
import { cn } from '../../lib/cn'

export interface MenuItem { label: string; onSelect: () => void; danger?: boolean; hidden?: boolean }
export function Menu({ items, trigger, align = 'end' }: { items: MenuItem[]; trigger?: React.ReactNode; align?: 'start' | 'end' }) {
  const visible = items.filter((item) => !item.hidden)
  if (visible.length === 0) return null
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        {trigger ?? <button type="button" aria-label="更多操作" className="flex h-7 w-7 items-center justify-center rounded-md text-fg-muted hover:bg-subtle hover:text-fg"><MoreHorizontal className="h-4 w-4" /></button>}
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align={align} sideOffset={4} className="z-50 min-w-32 rounded-lg border border-border bg-surface p-1 shadow-md">
          {visible.map((item) => (
            <DropdownMenu.Item key={item.label} onSelect={item.onSelect} className={cn('cursor-pointer rounded-md px-2.5 py-1.5 text-sm outline-none data-[highlighted]:bg-subtle', item.danger ? 'text-danger' : 'text-fg')}>
              {item.label}
            </DropdownMenu.Item>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  )
}
```
- [ ] **Step 3: 提交** `新增表格与下拉菜单原语`

---

### Task 2: 纯逻辑库（设备载荷、工作流步骤归一化、模板分支）+ 单测

**Files:**
- Create: `frontend/src/lib/devices.ts`、`workflowSteps.ts`、`templates.ts`
- Test: `devices.test.ts`、`workflowSteps.test.ts`、`templates.test.ts`

**Interfaces（Produces）:**
- `devices.ts`：
  - `interface Roi { id: string; x: number; y: number; width: number; height: number; kind: 'action' | 'validation' }`
  - `interface AnchorDraft { id: string; precheckMode: 'none'|'image'|'text'|'image_text'; validationRegion: 'target'|'custom'; imageThreshold: number | null }`
  - `interface ViewDraft { viewId: string; title: string; capture: string | null; captureMetadata: CaptureMetadata | null; captureMode: 'window'|'screen_canvas'; captureWindows: {title: string; hwnd: number}[]; rois: Roi[]; anchors: AnchorDraft[] }`
  - `validationRoiId(anchorId) => \`${anchorId}_validation\``；`newView(viewId, title?)`；`newAnchorId(anchors) => anchor_N`；`newViewId(views) => view_N`
  - `buildSavePayload(views: ViewDraft[], mainCapture: string | null) => { anchors: AnchorPayload[]; views: ViewPayload[]; errors: string[] }`（归一化不在此算，服务端算；校验：每个锚点有 action ROI、precheck≠none 必须有 validation ROI、视图必须有 captureMetadata）
  - `applyAiDraft(view: ViewDraft, profile: any, targetViewId) => ViewDraft`：把 AI 建议里目标视图的 anchors 转成 rois+anchors，覆盖该视图，不动其它视图；尺寸取 AI 视图 screenshot_size。
  - `anchorFromDefinition(def) / definitionsForView(profile, viewId)`：读取已保存设备 → drafts（pixel 区域）。
- `workflowSteps.ts`：
  - `interface StepRow { id; action; viewId; anchorId: string|null; value; inputMode; incrementRule; expectedText: string; matchMode; timeoutSeconds; pollIntervalSeconds; waitSeconds; requiresConfirmation }`
  - `DEFAULT_INCREMENT_RULE`；`DEFAULTS = { actionWait: 1, ocrTimeout: 10, ocrPoll: 0.5 }`
  - `newStep(kind: 'action'|'wait', index, defaults) => StepRow`（action 默认 click，matchMode none，wait 默认 actionWait；id 在 renumber 时统一生成）
  - `renumber(rows) => step_1..n`；`moveRow(rows, from, to)`；`changeAction(row, action, defaults) => StepRow`（清理规则同旧表：wait→view main/anchor null/wait=默认；其它动作切换保留 wait/requiresConfirmation，清空 value/inputMode/incrementRule/expectedText/matchMode/timeout/poll；切到 ocr → matchMode not_empty + 默认超时间隔）
  - `rowsFromContract(contract) => StepRow[]`；`contractFromRows(meta, rows) => WorkflowContract JSON`（expectedText 用 `|` 分隔多候选 → expected_candidates；非 ocr 不带 OCR 字段；type 且 incrementing 带 increment_rule；wait 不带 anchor/view）
  - `parseExpectedText(text) => string[]`、`formatExpectedText(list) => string`
- `templates.ts`：`deleteScopeOptions(record) => { value: 'local'|'cloud_first'; label: string }[]`（本地草稿/云端 → 仅本地或移除本地副本；本站发布 → 两个选项；云端创建绝不给 cloud_first）；`statusText(record)`（云端显示「云端 · 可运行/不可运行」）。

- [ ] **Step 1: 写失败测试**

`devices.test.ts`:
```ts
import { describe, expect, it } from 'vitest'
import { applyAiDraft, buildSavePayload, newAnchorId, newView, newViewId, validationRoiId } from './devices'

const view = (id: string, title = '主窗口') => newView(id, title)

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
    expect(payload.views[0]).toMatchObject({ view_id: 'main', window_signature: { title_contains: '主窗口', screenshot_size: { width: 1000, height: 600 } } })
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
        { view_id: 'main', screenshot_size: { width: 800, height: 500 }, anchors: [
          { id: 'btn', action_region: { pixel: { x: 10, y: 10, width: 40, height: 20 } }, precheck: { mode: 'text', region: { pixel: { x: 10, y: 10, width: 40, height: 20 } } } },
          { id: 'name', action_region: { pixel: { x: 10, y: 50, width: 200, height: 24 } }, precheck: null },
        ] },
      ],
    }
    const [updatedMain, untouched] = applyAiDraft([main, other], profile, 'main')
    expect(updatedMain.anchors.map((a) => a.id)).toEqual(['btn', 'name'])
    expect(updatedMain.rois.map((r) => r.id)).toEqual(['btn', validationRoiId('btn'), 'name'])
    expect(updatedMain.captureMetadata).toEqual({ width: 800, height: 500 })
    expect(untouched.anchors[0]?.id).toBe('keep')
  })
})
```

`workflowSteps.test.ts`:
```ts
import { describe, expect, it } from 'vitest'
import { changeAction, contractFromRows, newStep, renumber, rowsFromContract } from './workflowSteps'

const defaults = { actionWait: 1, ocrTimeout: 10, ocrPoll: 0.5 }

describe('steps', () => {
  it('renumbers and creates', () => {
    const rows = renumber([newStep('action', 0, defaults), newStep('wait', 1, defaults)])
    expect(rows.map((r) => r.id)).toEqual(['step_1', 'step_2'])
    expect(rows[1]).toMatchObject({ action: 'wait', viewId: 'main', anchorId: null, waitSeconds: 1 })
  })
  it('changeAction resets ocr fields and restores defaults when switching back', () => {
    let row = changeAction(newStep('action', 0, defaults), 'ocr', defaults)
    expect(row).toMatchObject({ matchMode: 'not_empty', timeoutSeconds: 10, pollIntervalSeconds: 0.5 })
    row = { ...row, expectedText: '完成' }
    row = changeAction(row, 'click', defaults)
    expect(row).toMatchObject({ matchMode: 'none', expectedText: '', timeoutSeconds: null, pollIntervalSeconds: null, waitSeconds: 1 })
    row = changeAction(row, 'ocr', defaults)
    expect(row).toMatchObject({ matchMode: 'not_empty', timeoutSeconds: 10, expectedText: '' })
    expect(changeAction({ ...row, viewId: 'view_1', anchorId: 'a' }, 'wait', defaults)).toMatchObject({ viewId: 'main', anchorId: null, waitSeconds: 1 })
  })
  it('round-trips contract', () => {
    const contract = {
      metadata: { workflow_id: 'wf', anchor_profile: 'dev', author: 'me', lifecycle_state: 'Draft' },
      steps: [
        { id: 'step_1', action: 'type', anchor_id: 'in', value: '{input}', view_id: 'main' },
        { id: 'step_2', action: 'type', anchor_id: 'in', input_mode: 'incrementing', increment_rule: { pattern: '{counter}' }, view_id: 'main' },
        { id: 'step_3', action: 'ocr', anchor_id: 'btn', expected_text: ['a', 'b'], match_mode: 'contains', timeout_seconds: 5, view_id: 'main' },
        { id: 'step_4', action: 'wait', wait_seconds: 2 },
      ],
    }
    const rows = rowsFromContract(contract as never)
    expect(rows[2]?.expectedText).toBe('a | b')
    const built = contractFromRows(contract.metadata as never, rows)
    expect(built.steps[2]).toMatchObject({ expected_candidates: ['a', 'b'], match_mode: 'contains', timeout_seconds: 5 })
    expect(built.steps[1]).toMatchObject({ input_mode: 'incrementing', increment_rule: { pattern: '{counter}' } })
    expect(built.steps[3]).toMatchObject({ action: 'wait', wait_seconds: 2 })
    expect(built.steps[3]).not.toHaveProperty('anchor_id')
    expect(built.steps[0]).not.toHaveProperty('match_mode')
  })
})
```

`templates.test.ts`:
```ts
import { describe, expect, it } from 'vitest'
import { deleteScopeOptions, statusText } from './templates'

describe('templates', () => {
  it('never offers cloud deletion for cloud-created templates', () => {
    expect(deleteScopeOptions({ source: 'cloud', platform_source: 'web' }).map((o) => o.value)).toEqual(['local'])
    expect(deleteScopeOptions({ source: 'local', platform_source: null }).map((o) => o.value)).toEqual(['local'])
    expect(deleteScopeOptions({ source: 'smartaccess', platform_source: 'smartaccess' }).map((o) => o.value)).toEqual(['local', 'cloud_first'])
  })
  it('status text distinguishes cloud templates', () => {
    expect(statusText({ source: 'cloud', runnable: true, status: 'Published' })).toBe('云端 · 可运行')
    expect(statusText({ source: 'local', runnable: false, status: 'Draft' })).toBe('草稿')
  })
})
```
- [ ] **Step 2: 运行确认失败** `npx vitest run src/lib/devices.test.ts src/lib/workflowSteps.test.ts src/lib/templates.test.ts`
- [ ] **Step 3: 实现** 三个库（接口见上；`contractFromRows` 对 wait 步骤 `omit anchor_id/view_id`，非 ocr `omit match_mode/timeout/poll/expected_*`）。
- [ ] **Step 4: 运行通过并提交** `新增设备载荷、工作流步骤与模板分支纯逻辑库及单测`

---

### Task 3: ROI 画布

**Files:** Create `frontend/src/features/devices/RoiCanvas.tsx`

**行为规格（与旧 RoiCanvas 对齐）：**
- 容器 `bg-subtle` 占满；图片按 `fitScale` 适应；`zoom` 25%–400%，Ctrl+滚轮缩放（以鼠标点为中心），放大后空白处拖拽平移；右下角显示 `− 适应 +` 与当前比例。
- ROI 框：action 蓝色（`border-accent bg-accent/10`）、validation 琥珀虚线（`border-warning border-dashed bg-warning/10`），标签 chip 在左上；选中 `ring-2 ring-accent`；四角手柄 8px。
- 交互：拖动移动；手柄缩放（`resizeRect`，最小 12px）；右键删除 ROI（`on_roiContext`）；坐标经 `screenToImage` 换算并 `clampRect` 到图片范围；变化时 `onChange(rois)`。
- 底部读数：选中 ROI `(x, y, w, h)`，鼠标位置。
- 无图：占位文案。

**Props:** `{ image: string | null; imageSize: {width,height}; rois: Roi[]; selectedId: string | null; onSelect(id); onChange(rois: Roi[]); onContextRoi(id) }`

- [ ] 实现 + typecheck；提交 `新增 ROI 截图画布组件`

---

### Task 4: 设备接入列表页与编辑页

**Files:**
- Create `frontend/src/features/devices/DeviceListPage.tsx`、`DeviceEditorPage.tsx`、`DeviceInfoPanel.tsx`、`WindowScanner.tsx`、`AnchorInspector.tsx`、`AiAssistDialog.tsx`、`OcrPreviewDialog.tsx`
- Modify `frontend/src/App.tsx`

**列表页**：页头「设备接入 / 扫描窗口、截图并标注锚点」+ 右侧「新建设备」；设备卡片网格（`grid-cols-[repeat(auto-fill,minmax(260px,1fr))]`）：缩略图（`imageUrl(image_url)`，无图显示 SA 占位）、设备 ID、窗口标题、`N 锚点 · N OCR · N 视图`、动作列表小标签；行菜单「删除」（确认）；点击卡片进编辑页。空态文案 + 新建按钮。

**编辑页**三栏（左 300 / 中自适应 / 右 340，分割线风格）：
- 页头：标题 = 设备 ID（新建「新建设备」）；右侧 `发布到平台`、`保存`（primary）、菜单 `删除设备`。
- 左栏：`DeviceInfoPanel`（设备 ID 输入 + 实时校验提示；设备图片缩略 + 选择/清除；窗口标题只读）；`WindowScanner`（过滤框、`扫描`、窗口复选列表（stub 项显示「模拟」标签）、`截图`；stub 模式顶部提示）；「已保存设备」列表（点击加载、菜单删除）。
- 中栏：视图标签（`Tabs`：main + 各视图，`+ 新增视图`，当前视图菜单 `删除视图`，main 不可删）；工具条 `添加锚点`、`AI 辅助接入`、`校验预览`；`RoiCanvas`。
- 右栏：`AnchorInspector`（锚点列表：色点、可编辑 ID、校验模式下拉、校验区域下拉、坐标、菜单删除；点击选中联动画布）；AI 结果面板（`reasoning` 前 800 字）。
- 对话框：`AiAssistDialog`（prompt 文本框 + 当前模型标签 + 生成中）；`OcrPreviewDialog`（显示 OCR 文本/置信度）。
- 保存流程：`buildSavePayload` → 有 errors 则 toast 并中止 → `PUT /api/instruments/{id}`（device_image_path 一并）→ toast → 返回列表。发布：`POST .../publish {window_title, image_path}` → failed_views 提示。
- 加载：`GET /api/instruments/{id}` → views → drafts（`anchorFromDefinition` 取 pixel 区域；有 precheck 的锚点创建 `{id}_validation` ROI）；截图经 `capture_url` 拉取为 data URL 放入 `capture`（保存时原样回传 base64）。
- 截图：`POST /api/windows/capture {hwnds}` → `png_base64` → 当前视图 capture/metadata/mode/captureWindows（按勾选顺序，选中项最后）。
- AI：`POST /api/instruments/ai-draft {prompt, context}`（context 含 `device_id/title_contains/window_title/capture_width/capture_height/screenshot{mime_type,data}`）→ `applyAiDraft` 覆盖目标视图 → toast「AI 已生成 N 个锚点」+ 显示 reasoning。
- 校验预览：取当前视图第一个配置了 precheck 的锚点 → `POST /api/instruments/ocr-preview {capture_png, anchor}`（anchor = `{id, action_region:{pixel: precheck.region}}`）→ 对话框显示。
- [ ] 实现 + typecheck + build；提交 `新增设备接入列表页与编辑页`

---

### Task 5: 工作流列表页与编辑页

**Files:**
- Create `frontend/src/features/workflows/WorkflowListPage.tsx`、`WorkflowEditorPage.tsx`、`StepList.tsx`、`StepInspector.tsx`、`IncrementRuleForm.tsx`、`OcrConditionForm.tsx`、`AiGenerateBar.tsx`
- Modify `frontend/src/App.tsx`

**列表页**：表格（工作流 ID、状态徽章、设备、步骤数、模板标签），行菜单「删除」；页头「新建工作流」。

**编辑页**（左列表 420 / 右检查器自适应）：
- 页头：标题 = 工作流 ID；右侧 `检查`、`保存`、菜单 `删除`。
- 元数据条：设备下拉（`GET /api/instruments`）、作者（默认 `smartaccess`）、状态下拉（Draft/Standardized/Published）。
- `AiGenerateBar`：textarea（记住上次 prompt，localStorage）+ 当前文字模型标签（`/api/workflows/ai-label`）+ `AI 生成`；完成后载入步骤并展开「AI 说明」（reasoning）。
- `StepList`：行 = 序号、动作标签、视图/锚点、参数摘要（`stepSummary`）、动作后等待（数字输入）、执行前确认（复选）、菜单（上移/下移/删除）；工具条 `添加动作`、`插入等待`；点击选中。
- `StepInspector`：动作下拉；视图/锚点下拉（按视图过滤，锚点集合 = 顶层 ∪ 各视图）；参数区按动作：type（输入模式；free 文本框提示 `{input}`/`{date}`；incrementing → 只读预览 + `IncrementRuleForm`：变量名、模板、日期格式、起始值、计数位数、最小/最大值、循环、本次预览值（`GET /api/workflows/increment-preview`），模板校验 `validateIncrementTemplate`）；hotkey 文本；ocr → `OcrConditionForm`（匹配方式、期望文本 `|` 分隔、识别超时、轮询间隔）；wait 时长。
- 检查结果面板：`POST /api/workflows/standardize` → ok 绿色「标准化检查通过」/ 问题列表。
- 保存：`contractFromRows` → `PUT /api/workflows/{id}`（路径 ID 与元数据一致，改名时提示需保持一致——编辑页不允许改 ID，新建时在列表页用对话框输入 ID）。
- 默认值来自 `GET /api/settings` 的 4 个热更新键。
- [ ] 实现 + typecheck + build；提交 `新增工作流列表页与编辑页`

---

### Task 6: 模板/平台页

**Files:** Create `frontend/src/features/templates/TemplatesPage.tsx`、`PublishDialog.tsx`、`DeleteTemplateDialog.tsx`; Modify `App.tsx`

- 工具条（页头下方）：设备下拉、工作流下拉（按设备过滤）、模板 ID（默认工作流 ID）、版本（默认 `next-version`）、`发布`（primary，打开发布对话框：已存在同版本 → 三选一「覆盖 / 发布新版本（默认） / 取消」；云端创建的 → 拒绝提示）、`同步云端`；筛选：搜索、状态、来源。
- 表格：模板/版本、工作流、状态（`statusText`）、设备、来源徽章、发布时间（`YYYY-MM-DD HH:mm`）、错误、操作：`运行`（有运行参数先弹 `RuntimeInputDialog`，启动后跳 `/monitoring/{session}`）、菜单「发布新版本」「删除」。
- 删除对话框：按 `deleteScopeOptions` 给选项，确认后 `DELETE /api/templates/{id}/{version}?scope=`。
- 同步云端后 toast 统计（本地/云端/失败），保持当前选中行。
- [ ] 实现 + typecheck + build；提交 `新增模板/平台页`

---

### Task 7: 路由、冒烟、文档与提交

- [ ] `App.tsx`：devices/workflows/templates 路由指向新页面；移除 `PlaceholderPage`（仍被 overview/collection 使用，保留文件）。
- [ ] 浏览器冒烟（dev 模式）：设备列表 → 新建 → 填 ID → 扫描/截图（stub 模式下验证提示）→ 添加锚点 → 保存 → 列表出现；工作流：新建 → 添加步骤 → 检查 → 保存 → AI 入口可见；模板：发布 → 表格出现 → 运行跳监控。截图 `tmp-debug/web-ui-phase2-*.png`。
- [ ] CHANGELOG 未发布条目补充三页；README 功能清单补「Web 界面已覆盖页面」。
- [ ] 全量：`npm run typecheck && npm test && npm run build`；提交 `接入设备接入、工作流与模板页面并更新文档`。
