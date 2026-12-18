# SmartAccess 桌面端 Web UI 重构：设计

> 分支：`feature/web-ui`（基于 develop 1.6.2）。目标版本：2.0.0（破坏性：界面整体替换）。

## 1. 背景

SmartAccess 的桌面界面目前是 PyQt6 QWidgets（`src/smartaccess/desktop/`，39 个文件约 11.9k 行），通过 ViewModel 直接 `import` 调用 `RuntimeFacade`。界面风格陈旧、布局拥挤，用户希望换成 CC GUI（Tauri + React + TypeScript + Tailwind）那样的现代 Web 风格，并按"客户端自动化控制软件"的定位重新设计整体布局与交互。

决策（已与用户确认）：

- Python 继续做后端；界面换成 **React + TypeScript + Tailwind**。
- 承载方案：**保留 PyQt6 做原生壳，主窗口内嵌 `QWebEngineView`**，加载 Python 进程内 FastAPI 提供的页面。原生壳只负责操作系统要求必须在主窗口之外存在的能力。
- 功能范围：与现有版本一比一，并改进盘点中发现的明显不合理的交互（同步阻塞界面、弹窗编辑参数、人工确认单一入口）。
- 主题：只做浅色，设计 token 按变量组织。
- 界面语言：仅中文。
- 测试：只测核心——API 层契约测试 + 前端纯逻辑单测；页面交互靠手动验收。

## 2. 目标与非目标

**目标**

1. 全部可见界面（7 个页面、登录、首次引导、检查更新、所有对话框）由 Web 前端渲染，风格统一为 CC GUI 的中性灰白 + 细边框卡片 + 描边按钮 + 线性图标。
2. 后端新增本地 HTTP + WebSocket API 层，替代 UI 直接调用 facade；前端只依赖这层 API。
3. 原生能力全部保留：窗口、托盘、单实例、执行悬浮条、置顶告警、人工确认、文件选择、退出确认、检查更新。
4. 新旧 UI 在过渡期可通过启动参数切换，互不影响；验收通过后删除旧 UI 代码。
5. 安装包仍是现有发布流程（Nuitka 目录模式 → zip → GitHub Release → 应用内更新），安装包体积允许增加约 100 MB。

**非目标**

- 不新增后端业务能力，不改动 `runtime/`（除 API 层与一处截图返回结构）、`shared/`、`data_collection/` 的业务逻辑。
- 不做多语言、不做深色主题。
- 不允许在普通浏览器里远程访问（API 只绑 127.0.0.1）。
- 不改动 `anchors.yaml` / `workflow.yaml` / `run_trace.jsonl` 契约。
- 不做 Inno Setup 安装包（另行处理）。

## 3. 原生层边界原则

> **只有操作系统要求必须在主窗口之外存在的东西才留原生，其余一律进网页。**

| 能力 | 归属 | 说明 |
|---|---|---|
| 窗口标题栏 | 原生 | Windows 系统行为 |
| 系统托盘图标 / 菜单 / 气泡 | 原生 | 窗口隐藏后必须存在 |
| 执行悬浮条 `RunBanner` | 原生 | 置顶、不抢焦点、主窗口缩托盘时可见；按 token 重绘 |
| 运行失败告警 / 人工确认 / 退出确认 | 原生 | 必须置顶、主窗口不可见时也要弹；按 token 重绘为统一样式 |
| 文件 / 目录选择 | 系统对话框 | 经 `QFileDialog`，由网页通过 API 请求 |
| 登录、首次启动引导、检查更新 | 网页 | 原为 Qt 弹窗 |
| 运行前填参数、AI 输入、信息/错误提示 | 网页 | 原为 Qt 弹窗 |
| 右侧系统状态栏、导入旧工作区 | 网页 | 并入侧栏底部与设置页 |

**样式一致性机制**：设计 token 唯一定义在 `frontend/src/styles/tokens.css`；`src/smartaccess/desktop/theme.py` 持有同一组常量并注明来源；`tests/desktop/test_tokens_sync.py` 解析 CSS 并断言两边数值一致。

## 4. 总体架构

```
SmartAccess.exe（Nuitka 打包，单进程）
│
├─ desktop/  原生壳（PyQt6）
│   ├─ app.py            QApplication、图标、AppUserModelID、启动流程
│   ├─ web_window.py     主窗口 = 标题栏 + QWebEngineView；托盘/悬浮条/事件订阅的宿主
│   ├─ tray.py           托盘（现有）
│   ├─ run_banner.py     悬浮条（现有，重绘）
│   ├─ native_dialogs.py 运行失败告警 / 人工确认 / 退出确认（token 样式）
│   ├─ single_instance.py（现有）
│   ├─ theme.py          QSS 由 token 常量生成
│   └─ updater.py        GitHub Release 检查、下载、安装（现有）
│
├─ runtime/api/  本地 API 层（FastAPI + uvicorn 线程，只绑 127.0.0.1）
│   ├─ app.py            create_app()：路由装配、静态文件、生命周期
│   ├─ server.py         ApiServer：选端口、起线程、关闭
│   ├─ deps.py           从 app.state 取 facade/settings/broker/shell
│   ├─ schemas.py        响应模型（pydantic）
│   ├─ auth.py           登录、节点注册、bootstrap
│   ├─ windows.py        窗口扫描与截图
│   ├─ instruments.py    设备接入（锚点配置、截图、发布、AI 辅助）
│   ├─ workflows.py      工作流（增删改查、标准化、AI 生成、递增预览）
│   ├─ runs.py           运行（启动、停止、会话、轨迹、人工确认）
│   ├─ templates.py      模板/平台
│   ├─ dashboard.py      运行概览
│   ├─ collection.py     数据采集
│   ├─ settings.py       系统设置
│   ├─ shell.py          ShellBridge 端点（缩托盘、选文件、打开目录、退出、导入旧工作区）
│   ├─ updates.py        检查更新、下载、安装
│   ├─ ws.py             WebSocket 事件中枢
│   └─ errors.py         统一错误响应
│
├─ runtime/confirmation.py   ConfirmationBroker（人工确认中枢）
├─ runtime/api/shell_bridge.py ShellBridge 协议 + Qt 实现（desktop 侧注入）
│
├─ runtime/ shared/ data_collection/   业务逻辑不动
│
└─ frontend/  React 19 + TypeScript + Tailwind 4（独立工程）
    开发：Vite dev server，浏览器热更新，/api /ws 代理到 Python
    生产：npm run build → frontend/dist → Python StaticFiles 提供
```

**数据流**

- 请求/响应：前端 → `fetch` → FastAPI 端点 → facade → JSON。
- 实时：EventBus → `ws.py` 订阅 → 所有 WebSocket 连接广播 `{"type":"event", ...}`。
- 人工确认：Orchestrator 调用 `ConfirmationBroker.handler()`（阻塞运行线程）→ broker 广播 `confirmation.pending` → 原生弹窗与网页确认卡均可调 `resolve()` → 先到者生效，广播 `confirmation.resolved`。
- 原生能力：网页 → `/api/shell/*` → `ShellBridge`（Qt 实现通过信号切到主线程执行）。

**两阶段启动（登录网页化，已实施）**

1. `run_desktop` 读取 settings → 需要登录时 facade 为空，`run_app` 启动 `ApiServer` 并注册运行时装配器 → 显示主窗口加载页面。路由全部挂载，但 facade 未装配时中间件只放行 `/api/auth/login`、`/api/bootstrap`、`/api/ws`、`/api/shell/*`，其余 `/api/*` 返回 503。
2. `GET /api/bootstrap` 返回 `auth_required`（装配器已注册且 facade 未装配）；`runtime_ready` 指示运行时是否可用。
3. 前端显示登录页（无侧栏）→ `POST /api/auth/login` → `shared/auth.login` 登录 + 节点注册 → 写 settings → 装配器构造 facade、启动心跳与远程监听 → `attach_runtime` 并补订阅事件总线 → 回调 `WebWindow.attach_runtime` → 返回用户信息 → 前端重新拉 bootstrap 进入主界面。
4. 配置了静态 `SPECLABOS_API_KEY` 或未配置平台地址时 `needs_login` 为 False，启动时直接构建 facade，与旧行为一致。旧 PyQt 模式仍使用原生登录框。

## 5. 后端 API 层

### 5.1 服务生命周期

- `ApiServer.start()`：预先挑选空闲端口（绑定 `127.0.0.1:0` 后释放），在守护线程中运行 `uvicorn.Server`；`actual_port` 供主窗口拼 URL。
- `ApiServer.stop()`：设置 `server.should_exit = True`，等待线程退出（超时 3 秒）；在应用退出流程中调用。
- 浏览器开发模式：`python -m smartaccess serve --dev --port 7001`，不启动 Qt，直接构建 facade；ShellBridge 为 `BrowserShellBridge`（文件选择返回 503，前端回退为手填路径）。

### 5.2 鉴权与安全

- 只绑定 `127.0.0.1`；中间件校验 `Host` 头必须是 `127.0.0.1:{port}` 或 `localhost:{port}`（防 DNS 重绑定）。
- 启动时生成随机 token；服务 `index.html` 时注入 `<meta name="smartaccess-token">`；所有 `/api/*` 请求与 WS 必须携带 `Authorization: Bearer <token>`（WS 用 `?token=`）；图片类 GET 允许 `?token=`。
- `--dev` 模式不校验 token（Vite 提供 HTML）。
- 不启用 CORS：前端与 API 同源。

### 5.3 响应与错误约定

- 时间：ISO 8601 带时区；枚举：原样字符串（`RunSessionStatus` 等）。
- 错误：FastAPI 标准 `{"detail": "<用户可读中文>"}`；业务异常（`RuntimeError`/`ValueError`）映射为 400/409/422，未捕获异常 500 并记日志。截图失败等预期内结果放在 200 响应体的 `error` 字段。
- `pydantic` 契约用 `model_dump(mode="json")` 序列化。

### 5.4 端点清单

前缀 `/api`。`{id}` 指设备 ID / 工作流 ID，`{session}` 指会话 ID。

**bootstrap / auth**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/bootstrap` | 应用信息：`app_name, version, version_display, release_channel, release_date, env_file_exists, auth_required, user{username,role,organization}, runtime_ready, tray_available, can_apply_update, host(qt/browser), workspace_dir` |
| GET | `/status` | `RuntimeStatus`（工作区、自动化/OCR/平台/AI 文字/AI 多模态提供方），供系统状态浮层与设置保存后刷新 |
| POST | `/auth/login` | `{username, password}` → 登录 + 节点注册 + 装配运行时 → 用户信息。401/403 → "用户名或密码错误"；409 → 设备 ID 冲突提示 |

**windows**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/windows` | 扫描窗口 → `[{title, hwnd, width, height}]`；stub 模式项加 `stub: true` |
| POST | `/windows/capture` | `{hwnds: [..]}` → `CaptureResult{png_base64, metadata{origin_x, origin_y, window_x, window_y, offset_x, offset_y, width, height}, mode(window/screen_canvas), window_count, stub, error}`；有结果时 Python 侧调用 ShellBridge 把主窗口拉回前台 |

**instruments（设备接入）**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/instruments` | 设备摘要列表：`[{device_id, title_contains(main 视图), anchor_count, ocr_anchor_count, view_count, actions, image_url}]` |
| GET | `/instruments/{id}` | 完整 `AnchorsContract` + `views[*].capture_url` + `image_url` |
| PUT | `/instruments/{id}` | 保存：`{title_contains, device_image_path, main_capture_png, views:[{view_id, title_contains, capture_png, capture_metadata, capture_mode, capture_windows, anchors:[{id, action_region{x,y,width,height}, precheck{mode, region, image_threshold}, notes}]}]}` → 调 `create_calibration` + 逐视图 `save_instrument_capture` + 复制设备图片 + 删除已不在视图列表中的 `views/<id>` 截图目录；校验失败 400 |
| DELETE | `/instruments/{id}` | 删除设备 |
| GET | `/instruments/{id}/capture?view=main` | PNG 字节（`image/png`） |
| GET | `/instruments/{id}/image` | 设备图片字节 |
| POST | `/instruments/{id}/publish` | `{window_title, image_path}` → 同步到平台；返回 `{failed_views: [...]}` |
| POST | `/instruments/ai-draft` | `{prompt, context}`（context 含截图 base64、窗口标题、画布尺寸）→ AI 建议 `AnchorsContract` + `reasoning`；未配置 400 |
| POST | `/instruments/ocr-preview` | `{capture_png, anchor}` → `OcrReading` |
| GET | `/instruments/ai-label` | 当前多模态模型标签 |

**workflows**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/workflows` | `[{workflow_id, anchor_profile, lifecycle_state, author, template_label, step_count, updated_at}]` |
| GET | `/workflows/{id}` | `WorkflowContract` |
| PUT | `/workflows/{id}` | `WorkflowContract` → `save_workflow` |
| DELETE | `/workflows/{id}` | 删除草稿 |
| POST | `/workflows/standardize` | `WorkflowContract` → `{ok, issues}` |
| POST | `/workflows/ai-draft` | `{prompt, context}` → `WorkflowContract`（后端已立即保存）+ `reasoning` |
| GET | `/workflows/increment-preview` | `?workflow_id&rule(JSON)` → `{value}` |
| GET | `/workflows/{id}/run-summary` | 设备评估摘要（同现有 `workflow_summary`） |
| GET | `/workflows/{id}/input-fields` | 运行前需填参数的字段列表 |
| GET | `/workflows/ai-label` | 当前文字模型标签 |

**runs**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/runs?limit=50` | 会话列表（新→旧） |
| GET | `/runs/{session}` | 会话详情 + 轨迹记录 + `started_at/ended_at` |
| GET | `/runs/{session}/trace` | `RunTraceRecord` 列表 |
| POST | `/runs` | `{workflow_id, runtime_inputs, trigger_source}` → `RunSession`；缺参数 400 |
| POST | `/runs/{session}/stop` | `{reason}` → `{ok}` |
| POST | `/runs/{session}/confirm` | `{confirmed}` → `{ok}`（经 broker，无待确认项时 `{ok:false}`） |
| GET | `/runs/{session}/screenshot?path=` | 轨迹截图（路径必须位于工作区 `runs/` 内，否则 403） |
| GET | `/runs/{session}/artifact` | `{trace_path, artifact_dir}`，供"打开目录" |

**templates**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/templates` | `?query&status&source` → `TemplateRecord` 列表 |
| POST | `/templates/publish` | `{workflow_id, template_id, version, mode(overwrite/new_version)}` → `TemplateRecord` |
| POST | `/templates/sync-cloud` | → `TemplateStats` |
| GET | `/templates/next-version` | `?workflow_id` → 下一版本号 |
| DELETE | `/templates/{id}/{version}` | `?scope(local/cloud_first/cloud_copy)` |
| POST | `/templates/{id}/{version}/run` | `{runtime_inputs}` → `RunSession` |

**dashboard / collection / settings**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/dashboard` | `DashboardProjection` |
| GET | `/collection/config` | `CollectionConfig` + 只读来源说明 |
| PUT | `/collection/config` | 保存采集器与监听器配置 |
| POST | `/collection/start` | `{upload_existing, force_upload_existing}` |
| POST | `/collection/stop` | |
| GET | `/collection/status` | `CollectionRuntimeStatus` |
| GET | `/collection/terminal-failures` | 终止失败列表 |
| POST | `/collection/terminal-failures/{item_id}/retry` | |
| GET | `/settings` | `{values, options, editable_keys, restart_required_keys, hot_apply_keys, env_file, env_file_exists, workspace_dir, user_settings_path}` |
| PUT | `/settings` | `{overrides, workspace_dir}` → 写 JSON 与 `.env`，热更新 4 个默认值 |
| POST | `/settings/reset` | 清除用户覆盖 |

**shell / updates**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/shell/capabilities` | `{host, tray_available, can_apply_update, can_pick_path}` |
| POST | `/shell/hide-to-tray` | 缩到托盘（浏览器模式 503） |
| POST | `/shell/pick-path` | `{kind(file/dir), title, filter}` → `{path}`（浏览器模式 503） |
| POST | `/shell/open-path` | `{path}` 系统打开 |
| POST | `/shell/quit` | `{force}` |
| POST | `/shell/import-legacy-workspace` | → `MigrationReport` |
| POST | `/updates/check` | → `{current, latest{version,name,download_url,size}\|null, up_to_date, can_apply, message}` |
| POST | `/updates/download` | `{version}` 同步下载并校验 → `{ok, path}` |
| POST | `/updates/install` | `{path}` → 启动更新脚本并退出 |

### 5.5 WebSocket 协议

`GET /api/ws?token=`，服务端在连接建立后先推一条快照，再持续推送：

```json
{"type": "snapshot", "sessions": [...RunSession], "confirmations": [...pending], "runtime_status": {...}}
{"type": "event", "event": {"name": "run.step.started", "session_id": "...", "payload": {...}, "timestamp": "..."}}
{"type": "confirmation.pending", "request": {"session_id", "step_id", "reason", "incident_type"}}
{"type": "confirmation.resolved", "session_id": "...", "step_id": "...", "confirmed": true}
{"type": "app.notice", "level": "info|warning|error", "message": "..."}
```

事件名与 `RuntimeEventName` 一致。前端对高频事件（`run.step.ocr.retrying`）只更新状态不弹通知。

### 5.6 ConfirmationBroker

```python
class ConfirmationBroker:
    def handler(self, request: ConfirmRequest) -> bool   # 运行线程调用：登记 pending，广播，阻塞等待，返回结果
    def resolve(self, session_id: str, step_id: str, confirmed: bool) -> bool
    def pending(self) -> list[PendingConfirmation]
    def subscribe(self, callback) -> Callable[[], None]   # 原生壳订阅，用于弹置顶对话框
```

- `facade.set_confirm_handler(broker.handler)` 在装配时设置。
- `WindowMissing`、`DevicePopup` 阻塞不经过 handler（运行直接结束），因此不会出现在 pending 中；前端据 pending 判断是否显示"确认继续"。
- 应用退出时对所有 pending 执行 `resolve(confirmed=False)` 解除运行线程阻塞。

### 5.7 截图返回结构（唯一的 runtime 侧改动）

`runtime/adapters/ports.py` 新增 `CaptureOutcome(png: bytes|None, metadata: dict, error: str|None)` 与 `capture_window_detailed(hwnd)` / `capture_windows_detailed(hwnds)`；Win32 与 stub 实现返回结构化结果，facade 暴露对应方法。原 `capture_window` 保留以兼容现有调用与测试。API 层只使用 detailed 版本，消除 `window_scanner.py` 的模块级全局状态依赖。

### 5.8 长操作与线程

- 端点为同步函数，由 uvicorn 线程池执行；AI 生成、发布上传、云同步、更新下载等耗时操作前端显示进行中状态并禁用相关按钮，不引入任务队列。
- 数据采集状态由前端在采集页每秒轮询 `GET /collection/status`。
- 所有 facade 调用与现有 Qt 版本一样跨线程（运行线程、AI 线程早已存在），不额外加锁。

## 6. 前端工程

### 6.1 位置与构建

- 仓库根目录 `frontend/`，npm 管理（本机无 pnpm）。
- `npm run dev`：Vite dev server（1420 端口），`/api`、`/api/ws` 代理到 `http://127.0.0.1:7001`。
- `npm run build`：`tsc --noEmit` + Vite 构建 → `frontend/dist/`。
- `npm run test`：Vitest。
- `frontend/dist/` 不入库（.gitignore）；发布时由 `build.bat` 先构建再 `--include-data-dir=frontend\dist=frontend_dist`。

### 6.2 依赖（对齐 CC GUI）

react 19、react-dom 19、react-router 7（HashRouter）、typescript ~5.8、vite 7、@vitejs/plugin-react、tailwindcss 4 + @tailwindcss/vite、radix-ui（Dialog/Select/Tooltip/Checkbox/Switch/Tabs/Popover/DropdownMenu）、lucide-react、class-variance-authority、clsx、tailwind-merge、zustand；dev：vitest、jsdom、@types/*。不引入 framer-motion、i18next、TanStack Query、表单库。

### 6.3 目录

```
frontend/src/
├─ main.tsx / App.tsx          路由与顶层 Provider
├─ styles/tokens.css           设计 token（@theme）
├─ styles/base.css             基础样式、滚动条、字体
├─ lib/api.ts                  fetch 封装：token、错误归一化、JSON/PNG
├─ lib/ws.ts                   WebSocket 客户端：自动重连、订阅分发
├─ lib/format.ts               日志行、耗时、状态/动作/来源中文标签
├─ lib/geometry.ts             ROI 像素/归一化换算、缩放坐标映射
├─ lib/validation.ts           设备 ID 四段格式、递增模板占位符校验
├─ lib/stepSummary.ts          步骤参数摘要
├─ stores/app.ts               bootstrap、runtime_status、登录用户
├─ stores/runs.ts              会话、事件流、日志、pending 确认
├─ stores/ui.ts                侧栏折叠、通知队列、对话框
├─ types/api.ts                与 schemas.py 对应的类型
├─ components/ui/              Button、IconButton、Input、Textarea、Select、NumberField、Checkbox、Switch、Badge、StatusDot、Card、CardHeader、Table、Tabs、Tooltip、Dialog、ConfirmDialog、Toast、EmptyState、Spinner、Kbd
├─ components/layout/          AppShell、Sidebar、SidebarGroup、SidebarFooter、PageHeader、RunStatusBar、FirstRunBanner
├─ features/auth/              LoginPage
├─ features/devices/           DeviceListPage、DeviceEditorPage、WindowScannerPanel、ViewTabs、RoiCanvas、AnchorInspector、AiAssistDialog
├─ features/workflows/         WorkflowListPage、WorkflowEditorPage、StepList、StepInspector、IncrementRuleForm、OcrConditionForm、AiGenerateBar
├─ features/monitoring/        MonitoringPage、SessionList、NewRunCard、SessionHeader、ConfirmCard、StepTimeline、RunLog、RuntimeInputDialog
├─ features/templates/         TemplatesPage、PublishDialog、DeleteDialog
├─ features/overview/          OverviewPage
├─ features/collection/        CollectionPage、WatcherDialog
├─ features/settings/          SettingsLayout、SettingsSection、各分区、AboutSection
└─ features/shell/             useShell()：缩托盘、选文件、打开目录
```

### 6.4 设计 token

```css
--color-bg: #f7f7f8;            /* 应用底色（侧栏、页面背景） */
--color-surface: #ffffff;       /* 卡片、内容区 */
--color-subtle: #f4f4f5;        /* hover、表头、嵌套区 */
--color-border: #e5e5e7;
--color-border-strong: #d4d4d8;
--color-fg: #18181b;
--color-fg-muted: #6b6b74;
--color-fg-subtle: #a1a1aa;
--color-accent: #2563eb;        /* SmartAccess 蓝：链接、选中、焦点环、运行中 */
--color-accent-soft: #eff6ff;
--color-success: #0f9f6e;  --color-success-soft: #ecfdf5;
--color-warning: #c77900;  --color-warning-soft: #fffbeb;
--color-danger: #dc2626;   --color-danger-soft: #fef2f2;
--radius-sm: 6px; --radius-md: 8px; --radius-lg: 10px; --radius-full: 999px;
--font-sans: system-ui, "Segoe UI", "PingFang SC", "Microsoft YaHei UI", sans-serif;
--text-xs: 12px; --text-sm: 13px; --text-base: 14px; --text-lg: 16px; --text-xl: 20px;
--shadow-xs: 0 1px 2px rgba(0,0,0,.05);
```

组件规范：

- 按钮：高 32（小号 28），`px-3`，`radius-md`，13px/500。`default` = 白底 + 1px 边框 + `shadow-xs`，hover 浅灰；`primary` = 深色 `#18181b` 底白字；`danger` = 红底白字；`ghost` = 透明，hover 浅灰；`link` = 强调蓝。
- 输入：高 32，1px 边框，`radius-md`，聚焦 2px 蓝色环；数字输入右侧带单位。
- 卡片：白底、1px 边框、`radius-lg`、无阴影；卡片头 `px-4 py-3` 带下边框，标题 14px/600。
- 表格：表头 12px 灰字、`h-9`、浅灰底；行 `h-10`、13px、hover 浅灰；行间 1px 分割线。
- 徽章：胶囊、12px、`h-5 px-2`，柔和底色 + 同色深字。
- 导航项：`h-8 px-2.5 radius-md`，图标 16px（stroke 1.75），选中 = 浅灰底 + 深字。
- 图标统一 lucide-react；密度按桌面工具偏紧凑。
- 页面标题 20px/600，副标题 13px 灰字；页面内容区 `padding 20px`。
- 通知：右下角堆叠，4 秒自动消失，`info/success/warning/danger`，可带操作按钮。

### 6.5 路由

```
/login
/                       → 重定向到 /devices
/devices                设备列表
/devices/:id            设备编辑器（new 表示新建）
/workflows              工作流列表
/workflows/:id          工作流编辑器（new 表示新建）
/monitoring             运行监控
/monitoring/:session    选中会话
/templates              模板/平台
/overview               运行概览
/collection             数据采集
/settings               → /settings/basic
/settings/:section      basic | defaults | ocr | ai | platform | network | about
```

### 6.6 状态与数据获取

- `stores/app`：bootstrap、runtime_status（WS 快照/事件后刷新）、登录用户。
- `stores/runs`：由 WS 事件驱动维护会话列表、每会话事件流与日志（每会话最多 500 条）、pending 确认列表、运行中会话摘要（供 RunStatusBar）。
- `stores/ui`：侧栏折叠、通知队列、当前对话框。
- 页面数据：进入页面时 `GET` 拉取，收到相关事件后按资源失效重拉（例如 `template.published`、`workflow.*`、`run.*` 终态）。
- 请求层统一处理：`detail` → 通知；`401`（token 错误）→ 提示重新打开应用。

## 7. 全局布局

```
┌────────────┬──────────────────────────────────────────────────────────┐
│  SA  SmartAccess v1.6.2                                   [缩到托盘] [ⓘ] │
│            │  页面标题  副标题                         [次要操作] [主操作] │
│  配置       │ ┌──────────────────────────────────────────────────────┐ │
│   ◇ 设备接入 │ │ ● 运行中 · 样品测试 · 第 3/7 步 click submit_button     │ │ ← 有运行时才显示
│   ≡ 工作流   │ └──────────────────────────────────────────────────────┘ │
│   ▤ 模板/平台 │                                                          │
│            │  页面内容                                                   │
│  运行       │                                                          │
│   ⚡ 运行监控 │                                                          │
│   ⊞ 运行概览 │                                                          │
│            │                                                          │
│  数据       │                                                          │
│   ◫ 数据采集 │                                                          │
│            │                                                          │
│  其他       │                                                          │
│   ⚙ 系统设置 │                                                          │
│            │                                                          │
│ ┌────────┐ │                                                          │
│ │执行端    │ │                                                          │
│ │lab-pc-01│ │                                                          │
│ │● 已连接平台│ │                                                          │
│ └────────┘ │                                                          │
└────────────┴──────────────────────────────────────────────────────────┘
```

- **侧栏**：宽 232px，可折叠为 60px 图标栏（顶部按钮切换，折叠状态存 `localStorage`）。分组：配置（设备接入 `Crosshair`、工作流 `ListOrdered`、模板/平台 `Layers`）、运行（运行监控 `Activity`、运行概览 `LayoutDashboard`）、数据（数据采集 `Database`）、其他（系统设置 `Settings`）。底部"执行端"卡：设备 ID、平台连接状态点（已登录/未配置）、缩到托盘图标按钮（托盘不可用时隐藏）。顶栏右侧 `ⓘ` 打开"系统状态"浮层（工作区、自动化/OCR/平台/AI 提供方），替代原右侧状态栏。
- **页面头**：标题 + 副标题，右侧放该页主操作；切换页面即时生效，不重新加载。
- **运行状态条**：存在活跃会话时显示在页面头下方：运行中（蓝点脉冲）显示"工作流 · 第 i/n 步 动作 锚点"；等待人工确认（红）显示原因（80 字截断）；多个会话显示"N 个运行"。点击跳转运行监控。
- **首次引导横幅**：`env_file_exists=false` 时在页面头下方显示"尚未创建 .env，当前以模拟模式运行，无法截图、识别和连接平台。[去设置] [关闭]"。
- **通知**：右下角；保存、发布、同步等操作结果用通知反馈，不再弹窗。

## 8. 页面设计

### 8.1 登录页

居中卡片：SA 标志、"SmartAccess · 实验室桌面执行端"、用户名、密码（回车提交）、"登录"主按钮、错误行内提示（保留占位不跳动）、"没有账号？点击注册"外链。登录成功后进入 `/`。取消（关闭窗口）= 退出程序。

### 8.2 设备接入 `/devices`、`/devices/:id`

**列表页**：页面头「设备接入」/「扫描窗口、截图并标注锚点」，右侧「新建设备」。设备以两列行铺满内容区（设备不多，两列既不截断 ID 又不留大片空白）：缩略图（无图显示 SA 占位）、设备 ID、第二行窗口标题 + 徽章（N 锚点 / N OCR / N 视图）、行尾菜单。空态：说明 + 新建按钮。

**编辑页**两栏（左栏固定 300px，不可拖动；右自适应。锚点表默认在画布下方，可一键切到右侧固定 340px 宽栏，位置记在 `localStorage`）：

- 页面头：设备 ID 作为标题（新建显示"新建设备"），右侧：`删除设备`（ghost danger）`发布到平台`（default）`保存`（primary）。
- 左栏：
  - 设备信息卡：设备 ID 输入（占位示例 `氟基-2236实验室-元能极片电阻仪-01`，实时校验四段格式：合法绿边、非法红边 + 悬浮说明）；设备图片（缩略 + 选择/清除）；主窗口标题（只读，取 main 视图的标题）。
  - 窗口扫描卡：`搜索窗口…` 过滤框；窗口列表（复选框，多选 = 联合截图；当前选中项高亮，列表撑满左栏剩余高度；点击行即把该窗口标题带到当前视图）；`扫描` `截图` 按钮。stub 模式顶部显示提示"自动化提供者为模拟模式，窗口列表为模拟数据，无法截图"。截图后清空 SmartAccess 主窗口遮挡（Python 侧拉回）。
  - 不再放"已保存设备"列表：设备切换统一从列表页进入。
- 右侧上半（画布区）：
  - 工具条：`视图 [main ▾]` 紧凑下拉切换视图（宽 160px，沿用旧版视图下拉；编辑状态保存在前端内存，切换即时）、`+ 新增视图`（默认 `view_N`，继承当前标题）、`⋯` 菜单（删除视图；main 禁用，删除在前端生效，点保存时才落盘）；右侧为"视图窗口标题"只读框（随所选窗口自动带出，不可手动编辑）。
  - ROI 画布（规格见 8.2.1）：底部缩放控制 `− 适应 +`（Ctrl+滚轮以鼠标位置为锚点缩放，放大后拖拽平移）与坐标读数（选中 ROI 的 `(x, y, w, h)` 源像素 + 鼠标位置）。无截图时显示占位说明。
- 锚点表（默认在画布下方 264px 高，可拖分隔条调整高度；工具条「移到右侧」切到画布右侧固定 340px 宽栏，不提供宽度拖动。右侧为卡片行：第一行序号 + ID + 删除，第二行目标区域坐标，第三行校验方式与校验区域两个等宽下拉）：
  - 工具条：`锚点 · N`；`添加锚点` `AI 辅助接入` `校验预览` 三个按钮只在这里出现一次，另加位置切换按钮。
  - 表头：`# / 锚点 ID / 目标区域 / 校验 / 校验区域 / 删除`，ID 列固定 220px，删除列固定在最右，中间留白自适应。每行：序号、色点 + ID（双击重命名，超长截断并悬浮显示全名）、目标区域坐标、执行前校验下拉 `无/图像/文字/图像+文字`、校验区域下拉 `与目标一致/自定义`（无校验时禁用；自定义时行内显示区域坐标）、删除。选中行高亮并联动画布。
  - AI 说明：表底一行可展开的折叠条（推理摘要前 800 字）。
- 交互与原版一致：添加锚点弹出命名（默认 `anchor_N`，重名拒绝）；校验方式改为非"无"时默认校验区域 = 目标区域，切到"自定义"时创建 `{id}_validation` ROI；ID 重命名同步 `_validation` ROI；右键删除 ROI 时同步删除/清空锚点行；保存前校验：设备 ID 合法、main 视图有窗口标题、至少一个锚点、每个锚点有目标区域、有校验必有校验区域；保存成功通知并更新列表。
- **改进**：AI 辅助、发布、保存改为后台执行并显示进行中状态（原版同步卡界面）；`校验预览` 结果用对话框展示 OCR 文本与置信度（原弹窗保留为网页对话框）。

#### 8.2.1 ROI 画布规格

- 图片以源像素渲染，默认适应容器；缩放范围 25%–400%，Ctrl+滚轮以鼠标下的点为锚点缩放（沿用旧版 `AnchorUnderMouse` 语义），应用全局拦截 Ctrl+滚轮的浏览器页面缩放。
- ROI 框：动作区域 = 蓝色 1.5px 边框 + 8% 填充 + 左上标签芯片（锚点 ID）；校验区域 = 琥珀色虚线边框 + 标签 `{id}_validation`；选中 = 边框加粗 + 四角手柄。
- 拖动移动、四角手柄缩放、最小 12px、坐标裁到 ≥0；右键删除（动作 ROI 删除同时删锚点行，需确认）。
- 所有坐标以源像素存储；归一化坐标由 Python 在保存时计算。
- 画布逻辑在 `lib/geometry.ts`（纯函数，可测）。

### 8.3 工作流 `/workflows`、`/workflows/:id`

**列表页**：工作流列表（ID、生命周期徽章、设备、步骤数、模板标签），行菜单：删除；页面头「新建工作流」。空态引导。

**编辑页**：

- 页面头：工作流 ID 标题；右侧 `返回`（ghost）`列表模式 / 画布模式`（default，切换编辑方式）`AI 生成`（default）`检查`（default）`保存`（primary）`⋯`（删除工作流）。
- 元数据条：设备（下拉，列出已保存设备）、作者（默认登录用户，缺省 `smartaccess`）、状态（草稿/已标准化/已发布）。
- **AI 生成**：头部按钮打开弹窗输入目标，生成后步骤区加载结果、展开"AI 说明"（推理摘要）。生成结果是整条替换的线性步骤，生成后自动切到列表模式便于逐个核对参数。
- **编辑模式**：默认列表，可用头部按钮切换为画布，选择记在 `localStorage`（`smartaccess.workflowEditorMode`）。两种模式共用同一份步骤数据和同一个右侧参数栏，左侧区域按模式切换，切换不丢内容。
  - 右侧参数栏（两种模式共用，340px）：显示所选步骤的动作与参数，字段按动作显示（输入的自由/递增与递增规则、快捷键、OCR 的匹配方式/期望文本/超时/轮询、等待时长、动作后等待、执行前确认）；视图下拉右侧带图片按钮，锚点下拉按视图过滤。未选中时显示占位说明。
    - 图片按钮打开「视图与锚点」弹窗：显示所选视图的校准截图，并把该视图下的全部锚点框叠加上去（橙色描边），当前步骤的锚点蓝色高亮；弹窗内可切换视图。
  - 列表模式（默认）：步骤表格列 `# / 动作 / 视图 / 锚点 / 参数 / 动作后等待 / 执行前确认 / 行菜单`，动作、视图、锚点行内下拉，视图旁同样有图片按钮；参数列只显示摘要，完整参数在右侧栏填；行菜单上移/下移/删除；工具条 `添加动作` `插入等待`。
  - 画布模式（React Flow，视觉沿用 SpecLabOS 的 SmartAccess 画布）：左侧节点库按分组（鼠标键盘 / 输入 / 识别 / 等待），点击或拖入画布即在链路末尾追加一个节点；首尾为可拖动但不可删除的开始与结束节点；节点卡片显示序号、动作色点与锚点摘要，未选锚点时红框；连线为带动画的虚线箭头，每个端口一进一出；拖动节点只改画布坐标，不重建整张图；左下缩放控件与小地图，另有「自动排列」；首屏只适配链头几个节点并保持可读缩放。
    - 连线规则：连接或重连端口只断开该端口原有的线，不自动给后续节点补线；删除节点只移除节点及其关联线，不自动桥接。断链时底部提示「画布连接待修复」，保存与检查时拦截；列表模式天然有序，不做此项拦截。
  - 切换动作自动清理不适用参数；`wait` 强制视图 main、锚点空；OCR 默认 `not_empty`/10s/0.5s（取设置默认值）；插入/移动/删除后重新编号 `step_N`。
- 检查结果：面板列出问题（`ok` 时绿色"标准化检查通过"）；保存成功通知。

### 8.4 运行监控 `/monitoring`、`/monitoring/:session`

三栏（左 300 / 中自适应 / 右 420）：

- 左栏：
  - 新建运行卡：工作流下拉（显示设备与状态徽章）、设备评估摘要（基础信息/设备评估/能力评估三块，设备未找到时警告色）、`开始` 主按钮。开始前若有运行参数则弹运行参数对话框（字段来自 `input-fields`，全部必填）。
  - 会话列表：状态徽章、工作流名、时间；当前选中高亮；最多 50 条。
- 中栏：
  - 会话头：大状态徽章、工作流、设备、来源徽章（本地/云端）、耗时、进度条（已完成步骤/总步骤）、`停止`（danger，运行中可用）。
  - **确认卡片**（改进）：pending 中存在该会话时置顶显示红色卡片：原因、"确认后继续运行，保持阻塞则运行不会继续"、`确认继续`（primary）`保持阻塞`；`WindowMissing`/`DevicePopup` 阻塞无 pending，显示警告卡（无确认按钮）。
  - 步骤时间线：竖向，每步显示状态图标、`第 i/n 步`、动作、锚点、耗时；展开显示执行前校验（方式、尝试次数、图像相似度/文字对比）、OCR 观测（期望/实际/匹配/置信度/尝试次数/截图缩略图，点击放大）、错误。
  - 审计区：轨迹记录数、轨迹文件路径、`打开目录`（经 shell bridge）。
- 右栏：运行日志（实时、按级别过滤、清空、最多 500 条；START/END 边界渲染为分隔卡；OCR 字段渲染为彩色标签；文案规则移植自 `monitoring_vm.py:251-390`）。
- 收到带 `session_id` 的事件时自动切到该会话（与原版一致）；本地运行失败时原生置顶告警仍弹，点"查看运行日志"跳到该会话。

### 8.5 模板/平台 `/templates`

工具条：设备、工作流、模板 ID、版本、`发布`（primary）、`同步云端`；筛选：搜索、状态、来源。表格列：模板、版本、工作流、状态（云端显示"云端 · 可运行/不可运行"）、设备、来源徽章（本站发布/本地草稿/云端）、发布时间、错误、操作（`运行` · 行菜单：发布新版本、删除）。行菜单操作：
- 发布：已存在时对话框三选一（覆盖 / 发布新版本（默认）/ 取消）；云端创建的模板拒绝发布并提示。
- 删除：按来源三种分支（本地仅删本地 / 本站发布：仅删本地或同时删云端 / 云端：移除本地副本）。
- 运行：有运行参数先弹对话框，启动后跳转 `/monitoring/{session}`。
- 同步云端后显示统计（本地/云端/失败数），保持当前选中行。

### 8.6 运行概览 `/overview`

KPI 卡：设备数、工作流数、模板总数、本地模板、云端模板、模板错误、补传待处理、补传失败；下方两张表：最近运行（会话/工作流/状态/时间）、异常（异常/会话/类型/详情）。任何事件后自动刷新；`刷新` 按钮。

### 8.7 数据采集 `/collection`

- 页面头：状态徽章（已停止/运行中）、`保存配置`、`启动采集`（primary）/ `停止采集`（danger）。
- 连接信息卡（只读）：采集器 ID（可编辑）、站点、设备 ID、中心地址、DataHub Key（来自 `.env`，显示"由 .env 提供"提示）。
- 监听器表：名称、站点、类型（文件/目录资产）、目录、数据类型、匹配模式、递归、状态；`添加`、行编辑、行删除；监听器对话框字段与原版一致（匹配模式随数据类型自动填，手动编辑后不联动）。
- 队列卡：待上传、已上传、失败待重试、终止失败（四色数字）；监听器状态表；终止失败表（文件、监听器、尝试次数、原因）+ `手动重试`（确认后执行）。
- 启动选项：历史数据扫描、重复历史数据（随上一项启用）。每秒轮询状态；页面离开即停止轮询（后端继续运行）。

### 8.8 系统设置 `/settings/:section`

CC GUI 式二级侧栏：顶部「← 返回应用」、搜索框（输入后只显示匹配的设置行并按分区分组）、分区列表：基础设置、动作与校验默认值、OCR 服务、AI 服务、SpecLabOS 平台、网络与消息服务、关于与更新。右侧内容按分区渲染卡片，每行 = 标签 + 说明 + 控件（下拉/输入/数字/密码掩码/复选）。底部固定操作栏：`保存`（primary）`恢复 .env 默认`、保存后提示"部分设置需重启生效"（4 个默认值热更新）。

关于与更新：应用卡（SA 标志、"SmartAccess"、描述"实验室桌面执行端"、版本 `vX.Y.Z`、发布阶段/日期）；`检查更新` 行 → 结果行内显示（已是最新 / 发现新版本 → `自动更新` `手动下载` / 开发环境提示）；`打开配置目录`；`导入旧工作区`（结果通知）。

## 9. 原生壳改动

- `desktop/shell/main_window.py` → `desktop/web_window.py`：`QMainWindow` 中央控件为 `QWebEngineView`，`load(QUrl(f"http://127.0.0.1:{port}/"))`；页面内 `new-window`/导航请求一律拒绝（只允许应用内导航）；保留托盘、单实例目标、窗口尺寸/最大化状态持久化（`window_state.json`，侧栏折叠状态由前端存 `localStorage`）、悬浮条、事件订阅、运行结束提醒逻辑；截图后 `activate_window()`。
- `desktop/native_dialogs.py`：`TokenDialog` 基类（原生标题栏 + token 样式内容：标题 16px/600、可选中文本、按钮行）及三个对话框：运行失败（`查看运行日志` primary / `关闭`）、人工确认（`确认继续` primary / `保持阻塞`，默认保持阻塞，Esc = 保持阻塞）、退出确认（`退出` danger / `取消`）。
- `run_banner.py`：样式按 token 重绘：白底细边框圆角（`radius 8`），左侧状态色点（运行中蓝、等待人工确认红），标题黑字 13px/500，说明灰字 12px；阻塞时边框转红。组件自管样式，不再依赖全局 QSS。行为不变。
- 人工确认原生框改为非阻塞显示并记录对应请求；网页先回应时经 `_confirmation_resolved` 信号关闭原生框且不重复提交（台账 M15）。
- Web 模式首次启动只保留网页引导横幅，移除重复的原生弹窗（台账 M16）。
- `updater.py`：逻辑不变；触发改由 `/api/updates/*`；`install` 后经 shell bridge 调 `QApplication.quit()`。
- `app.py`：移除 Qt 登录框与首次引导弹窗（Phase 3 完成后）；`run_app` 启动 `ApiServer`、创建 `WebWindow`。
- `desktop/shell_bridge.py`：`QtShellBridge`（隐藏到托盘、激活窗口、文件选择（经信号切主线程）、打开路径、退出、导入旧工作区、读写 `nav_collapsed`）。
- `bootstrap/run_desktop`：`SMARTACCESS_UI=web` 时走新壳；默认仍为 `qt`（Phase 4 切换默认并删除旧路径）。

## 10. 目录、分支与迁移

- 过渡期：`desktop/pages|widgets|viewmodels` 与 `desktop/shell`（旧主窗口）保留；新代码在 `runtime/api/`、`runtime/confirmation.py`、`desktop/web_window.py`、`desktop/native_dialogs.py`、`desktop/shell_bridge.py`、`frontend/`。
- Phase 4：删除旧 UI；`desktop/shell/*` 平铺到 `desktop/*`；`theme.py` 精简为 token 常量 + 原生控件 QSS；`tests/desktop` 旧冒烟测试替换。
- `pyproject.toml`：`desktop` extra 增加 `PyQt6-WebEngine>=6.6,<7`；新增 `web` extra（uvicorn 已在 `serve`）。
- `build.bat`：构建前 `npm --prefix frontend ci && npm --prefix frontend run build`；Nuitka 参数增加 `--include-data-dir=%ROOT%\frontend\dist=frontend_dist`；`--enable-plugin=pyqt6` 保留（Nuitka 自动处理 QtWebEngine 的 `QtWebEngineProcess.exe`、`resources`、`translations`）；验证产物启动。
- `.gitignore`：`frontend/node_modules/`、`frontend/dist/`。
- 版本：Phase 4 升至 `2.0.0`，更新 README（界面说明、开发方式、打包）、SPEC、CHANGELOG、RELEASE 文档。
- 前端代码规范：TypeScript strict，禁止 `any`；组件就近放在各 feature 目录；UI 文案直接写中文。

## 11. 测试

**Python（pytest）**

- `tests/api/conftest.py`：临时工作区 + stub 提供方构建 facade；`TestClient` 带 token。
- 每个端点分组至少覆盖：正常路径、主要校验失败（400/404/409）、列表为空。
- `test_ws.py`：连接后收到快照；触发 `EventBus.emit` 后收到 `event`；broker pending 时收到 `confirmation.pending/resolved`。
- `test_confirmation_broker.py`：handler 阻塞、resolve 唤醒、重复 resolve 返回 False、退出时全部解除。
- `test_capture_detailed.py`：stub 与 Win32（mock）返回 `CaptureOutcome`。
- `tests/desktop/test_tokens_sync.py`：`tokens.css` 与 `theme.py` 一致。

**前端（Vitest）**

- `format.test.ts`：事件级别映射、START/END、耗时格式、状态/动作/来源标签。
- `geometry.test.ts`：像素↔屏幕坐标、缩放/平移、clamp、最小尺寸。
- `validation.test.ts`：设备 ID 四段格式、非法字符、递增模板占位符。
- `stepSummary.test.ts`：各动作摘要。

**手动验收清单（Phase 4 执行）**：对照盘点报告 §8 的 40 条细节逐条勾选；重点：托盘/悬浮条/置顶弹窗在主窗口隐藏时正常；登录、首次引导、检查更新；ROI 拖拽缩放；AI 生成；人工确认双入口；数据采集启动/停止/重试；打包产物启动与自动更新。

## 12. 风险与应对

| 风险 | 应对 |
|---|---|
| Nuitka + QtWebEngine 打包 | Phase 0 先做 spike；若自动包含不完整，参照 cv2 的做法整目录拷入 `PyQt6/Qt6` 中 WebEngine 相关 DLL、`resources`、`translations/qtwebengine_locales`、`QtWebEngineProcess.exe` |
| 内存增加 100–200 MB | 可接受；窗口隐藏到托盘时可选调用 `QWebEnginePage.setLifecycleState(Frozen)` 暂停渲染（不默认开启） |
| 登录网页化两阶段装配 | Phase 1–2 先保留原生登录框，Phase 3 再切换；失败可回退 |
| 原生弹窗与网页视觉差异 | 共用 token + 三个弹窗结构简单；验收时目视检查 |
| 截图 base64 体积 | 单张 ≤ 5 MB，回环传输可忽略；图片读取改用 URL（`<img src>`）避免重复 base64 |
| 事件风暴压垮前端 | 日志每会话上限 500 条；高频重试事件只更新状态不通知 |

## 13. 分阶段交付

| 阶段 | 内容 | 退出条件 |
|---|---|---|
| 0 基础验证 | 安装 PyQt6-WebEngine 并完成 Nuitka 打包 spike；`frontend/` 脚手架（token、原语、布局、路由）；`ApiServer` 骨架 + 静态服务 + WS；`WebWindow` 加载页面 | 打包产物能打开显示骨架页；浏览器 dev 模式可热更新 |
| 1 纵切 | 全部 API 端点 + `ConfirmationBroker` + 截图结构化；前端基础设施；运行监控页；设置页（含关于与更新）；首次引导横幅；`SMARTACCESS_UI` 切换 | 用新 UI 完成一次"选择工作流 → 开始 → 停止 → 看日志"闭环；API 契约测试通过 |
| 2 配置页 | 设备接入（含 ROI 画布、AI 辅助、校验预览）、工作流（步骤检查器、递增规则、AI 生成）、模板/平台 | 用新 UI 完成"截图 → 标锚点 → 保存 → 生成工作流 → 保存 → 发布模板" |
| 3 收尾 | 运行概览、数据采集、登录网页化、shell bridge 全部能力、原生弹窗与悬浮条 token 重绘、系统状态浮层 | 盘点 §8 的 40 条细节全部可用 |
| 4 切换清理 | 默认 `web`；删除旧 UI；平铺 `desktop/`；`build.bat` 集成；文档；版本 2.0.0；手动验收 | 打包产物启动、自动更新可用；测试全绿；文档同步 |
