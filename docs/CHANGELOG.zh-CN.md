# SmartAccess 功能更新日志

## 未发布

- 新增 Web 界面（React + TypeScript + Tailwind，源码在 `frontend/`）：运行监控、系统设置（含检查更新）两页率先可用，其余页面随后续阶段接入；设置 `SMARTACCESS_UI=web` 启用（需先 `npm run build`），默认仍为 PyQt 界面。
- 新增本地 HTTP/WebSocket API 层（`runtime/api/`）与人工确认中枢 `ConfirmationBroker`，前端只依赖该层；`python -m smartaccess serve` 启动浏览器开发模式。
- 截图接口返回结构化结果 `CaptureOutcome`（PNG、元数据、失败原因），不再依赖模块级全局状态。

## 2026-12-16 v1.6.2

- 修复部分电脑「检查更新」报 `CERTIFICATE_VERIFY_FAILED` 的问题：更新器改用随程序打包的 certifi 根证书包验证 GitHub 证书，不再依赖系统证书存储（未自动更新根证书或受组策略限制的机器会缺 GitHub 的根证书）。AI 请求的证书逻辑同步抽成共用模块。
- 检查/下载更新失败时的提示改为可操作的说明：证书错误、超时、域名解析失败分别给出检查建议，并附上 Releases 页面手动下载地址。

## 2026-12-16 v1.6.1

- 数据采集「添加监听器」的匹配模式默认值改为随数据类型联动：日志类默认 `*.log, *.txt, *.csv`，报告类默认 `*.txt, *.csv, *.doc, *.docx, *.pdf`，样品类、数据结果类和其它默认 `*`。手动修改过匹配模式后切换数据类型不再覆盖；对话框里数据类型调整到匹配模式上方。YAML 配置里未写 `patterns` 时同样按数据类型推断。

## 2026-12-15 v1.6.0

- 数据监听「添加监听器」的匹配模式默认由 `*` 改为 `*.log, *.txt, *.csv`，只匹配常见日志文件，避免把监听目录里的其他文件一并上传。已保存的监听器不受影响，匹配模式仍为原来的值，需要时手动编辑。
- 首次启动未找到 `.env` 时弹窗引导完成配置：可直达「系统设置」页填写后重启，或按提示复制 `.envexample` 为 `.env`。
- 设备接入页在自动化提供者为 stub（含配置 real 但初始化失败回退的情况）时显示模拟模式提示，窗口列表项标注「模拟窗口」，不再让人误以为是真实窗口；右侧状态面板同步显示实际生效的自动化提供者。
- `.envexample` 按标准配置整理：合并重复项、凭据（API key、密码）一律留空并标注「向管理员获取」，用户复制后只需改设备 ID 并补齐密钥。
- 窗口关闭按钮（X）改为直接退出程序（有运行中任务仍先弹确认），不再隐藏到托盘；需要后台常驻时用顶栏新增的「缩到托盘」按钮，系统托盘不可用时该按钮不显示。
- 工作流执行期间屏幕顶部显示置顶悬浮条，提示「正在执行自动化」及当前工作流和步骤；本地发起与云端下发的运行都提示，等待人工确认时变红并显示原因，结束后自动消失。悬浮条不抢焦点，主窗口最小化或缩到托盘时仍可见，点击回到运行监控页。

## 2026-12-09 v1.5.0

- 设备接入页「发布」在同步锚点配置、设备展示图之后，会把每个视图的校准截图一并上传到 SpecLabOS（`POST /api/smartaccess/devices/{device_id}/view-images`）。截图与锚点区域是同一参考系，平台画布编排时可调出截图查看锚点的实际位置并直接在图上点选。
- 单个视图截图上传失败不中断发布：锚点配置与设备信息已同步成功，发布完成的提示里会列出失败的视图，重新发布即可补传。

## 2026-12-08 v1.4.2

- 设备接入页「发布」把锚点配置一并发到 SpecLabOS（新增 `anchors` 与 `anchors_revision`），平台上可据此做画布编排。
- 消费云端下发的任务前先校验：消息过期、本机没有对应的锚点配置、工作流与本机锚点不匹配、工作流含无法迁移的旧步骤时拒绝执行并回传原因，不再执行到一半才失败。
- 云端创建的模板自动拉取到本地（`workspace/templates_cloud/`），与本机锚点校验通过后可在「模板/平台」页选中后点「运行」直接执行；含运行时输入时先弹窗填写，启动后自动切到运行监控页。运行前会按当前的锚点配置再校验一次。
- 「模板/平台」页的来源显示为 本地 / 本站发布 / 云端，并新增「来源」筛选。同步云端不再把本站发布的模板变成云端记录，也不再为它重复下载副本。
- 删除与发布的范围按来源区分：云端创建的模板在站端只能移除本地副本，不能用发布覆盖；「同时删除云端」只对本站发布的模板提供。
- 同步云端的结果改为弹窗提示；表格刷新后保持原来选中的行。

## 2026-11-25 v1.3.1

- 数据采集上报采集人：启动采集器时记录当前登录用户名，入队时写入文件元数据。
- 上传时将 `operator` 提升到外层元数据，SpecLabOS 存为资产操作人。
- 入队时打标并随队列持久化，断网补传仍记录采集当时的用户。

## 2026-11-19 v1.2.2

- 发现新版本时提供「自动更新」和「手动下载」两个选项。
- 自动更新在原目录覆盖程序文件，保留已有的 `.env` 和 `workspace`。

## 2026-11-18 v1.2.1

- 修复发布压缩包命令被批处理拆行导致打包失败的问题，改为独立脚本生成 `SmartAccess-vX.Y.Z.zip`。

本文件记录已落地或已明确进入实现基线的产品能力。详细产品范围以 `docs/PRD.zh-CN.md` 为准，技术语义以 `docs/SPEC.zh-CN.md` 与 `docs/contracts/interfaces.md` 为准。

## 2026-11-18 校准页面锚点区域布局优化

- 校准页面右侧改为上下布局：视图选择与 ROI 画布在上、锚点表格在下，中间以可拖动分割条调整占比（禁止完全折叠），左侧设备栏保持不变。
- 锚点表格列宽策略改造：目标/校验区域列弹性伸缩、锚点 ID 列保持固定初始宽、操作列固定宽度，消除横向滚动，删除按钮始终可见，执行前校验、校验区域等后列不再被裁剪忽略。
- 移除锚点面板 350px 最小宽度限制，配合上下布局让表格获得完整宽度。
- 校准页左栏列表高度按窗口列表:已保存设备 = 3:2 分配：窗口过滤框占用的高度由窗口列表让出，已保存设备列表高于过滤框加入前的占比，窗口列表仍保持可用高度。
- 主窗口右侧系统状态面板改为默认隐藏（260px 让给主内容区），顶栏 ⓘ 按钮随时切换显示；状态键升级为 `right_visible_v2`，存量用户一次性迁移为默认隐藏，此后记住个人选择。

## 2026-11-18 工作流新建状态修复

- 修复工作流页点击"新建"后左侧列表仍高亮旧工作流、再次点击同一工作流无反应的问题：新建时同步清除列表选中项。
- 保存成功后左侧列表自动选中新保存的工作流。

## 2026-11-18 应用内检查更新

- 主窗口左下角版本号旁新增“检查更新”，读取 GitHub 最新正式 Release。
- 发现 `SmartAccess-vX.Y.Z.zip` 新版本后可下载，退出主程序并由独立脚本覆盖 `SmartAccess` 安装目录后重启。
- 更新改为在原目录覆盖程序文件，保留已有的 `.env` 和 `workspace`，不再整目录替换。
- 发现新版本时提供「自动更新」和「手动下载」两个选项。
- 开发环境只提示新版本，不覆盖源码目录；没有正式发布时提示暂无可更新版本。

## 2026-11-18 登录窗口闪黑修复

- 修复登录窗口点击登录后底部闪现黑色区域的问题：状态提示标签隐藏时保留布局占位，窗口高度不再突变。
- 主题新增只读 `QLineEdit` 样式（`[readOnly="true"]`）：浅灰背景、弱化文字、无聚焦蓝边，与可编辑输入框形成视觉区分，校准页窗口标题等只读框自动生效。

## 2026-06-19 设备 ID、输入模式与运行日志边界

- 新建设备接入的 `profile_id`/设备 ID 统一为 `体系-实验室-产品型号-设备编号` 四段格式，例如 `氟基-2236实验室-元能极片电阻仪-01`；历史旧 `anchors.yaml` 仍可加载。
- `WorkflowStep` 增加 `input_mode` 与 `increment_rule`，`type` 步骤支持 `free` 自由输入和 `incrementing` 运行内递增输入。
- 工作流表格在递增式输入行的“值”列提供模板预览和“配置”入口；每行独立保存 `increment_rule`，可配置变量名、日期格式、计数位数和循环范围。
- 递增式输入运行时解析为真实 `action.value` 写入 trace，不修改原始 workflow；计数按 `workflow_id + sequence_key` 持久化，成功运行后才推进，失败/取消/阻塞不消耗编号。
- `RunSession` 记录 `device_id`、`author`、`workflow_name`，运行日志在开始和完成/失败/取消时输出 START/END 边界。

## 2026-06-15 运行监控设备摘要与 OCR 日志增强

### 运行监控
- 运行监控页在工作流下拉框下方展示当前工作流绑定的锚点集/设备摘要，包括工作流状态、模板版本、绑定锚点集、窗口签名、锚点数量、OCR 观测锚点数量和动作能力。
- 当工作流引用的锚点集不存在时，监控页显示“未找到绑定设备配置”，不阻断用户查看或切换工作流。
- 运行日志对 `run.step.observed` OCR 观测事件追加 `OCR规则`、`OCR实际`、`匹配` 和 `尝试` 信息，便于从历史日志直接审计预期 pass 规则和实际识别结果。
- 运行监控页的工作流设备摘要、会话审计、最新 OCR 观测和运行日志改为富文本展示，区分标题、字段名、关键值和错误/警告状态。
- OCR mismatch 导致 `run.failed` 时，事件 payload 附加 `match_mode`、`expected_text`、`actual_text`、`matched`、`attempts`、耗时、截图和等待策略；ERROR 日志同步高亮 OCR pass 规则和实际识别结果。
- 工作流绑定设备摘要改为自适应三列信息评估布局，按“基础信息 / 设备评估 / 能力评估”分组展示，充分利用顶部横向空间，并允许长窗口标题、动作列表按宽度换行，避免信息被压缩裁剪。
- 运行日志取消横向单行滚动，按当前控件宽度自动换行；OCR 调试字段拆分为可换行字段组，方便查看长失败信息。

### 工作流设计
- 工作流页底部“信息”区改为富文本展示，AI reasoning 与检查结果按标题和正文分层显示。

### 验证
- 新增 `tests/desktop/test_monitoring_page.py` 覆盖绑定设备摘要、缺失设备提示、OCR 日志展开和非 OCR 日志保持简洁。
- 已执行 `pytest tests/desktop/test_monitoring_page.py -q`。
- 新增 `tests/desktop/test_workflow_result_rich_text.py` 和 `tests/integration/test_ocr_failed_event_payload.py`，覆盖工作流信息富文本和 OCR 失败事件调试 payload。
- 已执行 `pytest tests/desktop/test_workflow_result_rich_text.py -q`、`pytest tests/integration/test_ocr_failed_event_payload.py -q` 和 `python -m compileall -q src\\smartaccess ...`。
- 已补充执行 `pytest tests/desktop/test_monitoring_page.py tests/desktop/test_workflow_result_rich_text.py tests/integration/test_ocr_failed_event_payload.py -q`，覆盖摘要换行、日志换行和 OCR 字段排布。
- 当前更宽的集成/契约测试仍受既有导出问题阻塞：`smartaccess.shared.events` 未导出 `RuntimeEventName`，`smartaccess.shared.contracts` 未导出 `AnchorsContract`。

## 2026-06-11 VER5 能力示例与监控增强

### 运行监控
- 步骤时间线在窗口尺寸变化时重新计算行高，长 `anchor_id`、`value` 和状态文本可完整换行显示。
- 步骤审计改为可滚动、可选择的富文本区域；截图、trace、workflow、anchors 引用以可点击文件链接展示。

### 工作流与示例
- 工作流 AI 助手输入框不再预填“打开方法编辑器，设定目标参数，启动运行并等待状态变化。”，仅保留 placeholder。
- 新增串口调试助手 UDP 示例：`docs/contracts/examples/serial_debug_assistant_udp/`。
- 新增 Windows 计算器 OCR 示例：`docs/contracts/examples/windows_calculator/`，通过 `12+34=46` 证明 OCR 结果。
- Eval harness 从 5 个场景扩展到 7 个场景。

### 配置与环境
- 新增 `.envexample` 和 `environment.yml`，Conda 环境名为 `smartaccess`。

## 2026-06-11 VER4 规划基线

### 简化重构计划评审
- 确认主模型收敛为“锚点 -> 工作流 -> 执行”，锚点是动作区域，每个锚点最多绑定一个可选 OCR 观测区域。
- 保留 `模板/平台` 作为一级入口，主导航固定为 `锚点`、`工作流`、`模板/平台`、`执行`。
- 明确本次是断代重建，主路径只保留锚点集、线性步骤、OCR 预期和步骤级 trace 事实。

### 契约断代
- 新增 `anchors.yaml` 作为唯一锚点配置。
- 简化 `workflow.yaml`：metadata 使用 `anchor_profile`，steps 只保留 `anchor_id`、`action`、`value?`、`expected_text?`、`match_mode`、等待和确认字段。
- `run_trace.jsonl` 改为步骤级事实记录，自动记录动作、等待策略、期望 OCR、实际 OCR、匹配结果、尝试次数、耗时、截图路径和错误详情。
- 平台结果由 trace 提取，平台字段差异只在适配器中处理。

### 运行与 UI 语义
- Orchestrator 统一后置流程：动作后有 OCR 预期则轮询 observe region，否则按步骤、锚点或应用默认等待。
- Executor 明确定义动作语义：点击类动作点击 `action_region` 中心，输入类动作先聚焦锚点再输入或按键。
- Observer/VisionProvider 收敛为 OCR-only，只保留截图、裁剪、OCR 读取和文本匹配。
- 锚点页保留窗口扫描、截图、画布和锚点表；工作流页保留锚点集选择、单 prompt、生成按钮和 step 表；执行页展示期望 OCR、实际 OCR、截图路径和日志。

### 文档同步
- 已同步 README、PRD、SPEC、系统架构、软件设计、AI 组件设计、契约说明、契约样例、AI memory、runtime skill、runtime agent、harness、eval case、微信 demo 文档和 workspace demo YAML。
- 后续实现需同步替换代码层契约模型、服务、UI 页面和测试夹具。
