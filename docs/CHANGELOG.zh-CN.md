# SmartAccess 功能更新日志

## 2026-11-30 v1.4.0 站端智能 M0 + M1 + M2（数据智能）：能力描述、Unified MCP、受控执行、数据资产

本版把 SmartAccess 从「仪器接入与执行工具」升级为「站端统一 MCP 能力平台」：ScienceDiscovery 通过 MCP 发现设备、理解能力、校验并准备工作流、凭 SpecLabOS 签发的 `execution_grant` 受控执行，再取回 trace 与证据包。工具面**没有任何坐标级操作**。

### M0 可测量底座

- `run_trace.jsonl` 新增可选字段 `case_id` / `experiment_id` / `revisions{anchors,workflow,parser}` / `failure_class` / `evidence_bundle` / `mode` / `grant_id`；`anchors.yaml` 新增 `grounding` / `validation` / `risk_class`；`workflow.yaml` metadata 新增 `revision` / `experiment_id` / `failure_policy`。旧文件全部兼容。
- 内容哈希 `compute_revision()`：按规范化语义内容计算 `sha256:`，键序/注释不影响，证据字段不参与。
- Evidence Bundle：内容寻址打包、严格校验（清单外文件、摘要不符均失败）。
- 失败归因器：7 类 + `unknown`，带置信度与证据，已接入真实运行的 trace。
- `smartaccess-eval` CLI（`list` / `run` / `baseline`，`--json`，退出码 0/1/2）；7 个 eval case 全部可离线真跑；基线按设备分组、`stable = pass_rate 1.0 且 CV≤5%`。
- 修复两次重构遗留的 28 个失败测试：OCR 期望迁移为独立 `ocr` 步骤、旧锚点形状兼容、门面 API 改名；补齐文档里写了但未实现的 `observe_region` 校验；OCR 现在读 `observe_region` 而不是一直读 `action_region`。

### M1 能力与 MCP

- **`instrument_capability.yaml` 契约与加载器**：动作（`kind` + `parameters`）、风险级、前置/后置、数据产物、排除动作；三道关校验（契约形状 / 引用闭合 / 自主集边界，R3 一律拒绝）；`revision` 自动回填；工作流对照能力校验（未暴露动作、R3、`requires_confirmation` 对齐、参数范围）。样例：计算器、串口调试助手。
- **`execution_grant` 验签**：`HS256:<jwt>`，顺序固定「签名 → 有效期 → 设备 → revision → 参数 → 作用域」，任一失败 `PERMISSION_DENIED` 且零部分执行；支持 `"<step_id>.<name>"` 限定参数键。
- **Unified MCP Server**（`station/mcp_server.py`）：FastMCP + Streamable-HTTP，`127.0.0.1:7010/mcp`（仅 loopback），静态 Bearer token（`workspace/station/mcp_token`，0600），`/healthz` 免鉴权；`SMARTACCESS_MCP_ENABLED` 默认关闭，关闭时零开销；未安装 `smartaccess[mcp]` 时仅告警。
- **14 个工具**（`station/mcp_tools.py`）：instrument 5 / workflow 4 / data 2 / evidence 3，统一信封 `{ok, data|error, trace_id}` 与 8 个错误码；`prepare_run` 两段式（验签 + 校验 + 参数绑定 + 预检，不碰仪器），`execute_approved_workflow` 复核 grant 有效期 / revision / 运行锁后真跑；`get_run_trace` 游标补齐；`submit_proposal` 只入队不生效；`parse_data_asset` 在 M2 前固定 `UNAVAILABLE`。
- **运行时**：`RunContext{mode, experiment_id, grant_id, revisions}` 随会话写入每条 trace；`shadow_dry_run` 走完整编排但**不产生任何真实输入**（跳过执行器与确认栅栏）；按仪器的进程内运行锁，UI 活跃会话与 MCP 互斥；`read_trace_records` 支持进程重启后从磁盘读回。
- **AI 能力访谈引擎（M1-8）**：`station/capability_interview.py`——扫描已校准仪器（锚点表、整窗截图、每锚点裁剪、观测区 OCR、可选 UIA 控件提示）→ 多模态生成器产出草稿 → 归一化（未知锚点丢弃、R3 夹紧、风险级不低于锚点、R2 强制确认、参数形状修正、置信度与依据）→ 逐条 `接受 / 修改 / 拒绝 / 排除` → 落盘为 `lifecycle: draft` → `activate_capability` 转为 `active`。能力描述新增 `lifecycle` 字段（缺省 `active` 兼容旧文件），**草稿不能用于 `prepare_run`**（`PRECONDITION_FAILED`）。确认向导 UI 随 UI 里程碑接入；UIA 读取基于可选 `pywinauto`，未在真机验证。
- 配置新增 `SMARTACCESS_MCP_ENABLED / HOST / PORT / TOKEN` 与 `SMARTACCESS_GRANT_SECRET`；依赖新增 `PyJWT`，可选依赖组 `mcp`（`mcp>=1.9`、`sse-starlette<3`、`uvicorn`）。
- **MCP 全链路脚本化联调（M1-10 前置）**：`smartaccess-mcp-rehearsal` 用真实 Streamable-HTTP transport 按 SD 调用顺序跑 31 步（正常链路、断连重连 `after_seq` 补齐、`cancel_run` 两种语义、重复 execute `CONFLICT`、`NOT_FOUND`、MCP 层 `isError`、草稿能力 `PRECONDITION_FAILED`、401 信封），录制 fixture `docs/contracts/fixtures/mcp_rehearsal.json` 供 SD 侧 client 测试回放；同一脚本可用 `--url` 对真实桌面端跑联调。
- 文档：`docs/contracts/mcp-server.zh-CN.md`（SD 接入说明）、`interfaces.md` §14–§16、开发 PRD / 里程碑状态更新。

### M2 数据智能（M2-1 ~ M2-6）

- **内容寻址只读原始库**（`data_intelligence/raw_store.py`）：`data_assets/sha256/<ab>/<digest>`，同内容只存一份，写后只读，每次读取重算摘要——改过的文件读不出来（`digest_mismatch` / `object_corrupted`）。
- **`data_asset_manifest.yaml`**（`shared/contracts/data_asset.py`、`manifest.py`）：一份原始文件 + 来源（会话 / 样品 / 实验 / 工作流）+ 解析记录；入库必写，缺 `instrument_id` 拒绝；同 ID 不同内容 `asset_conflict`。运行产物用确定性 `asset_id`（`sha256(session/relative)[:16]`），外部文件用 ULID。
- **版本化 parser 注册表**（`parser_registry.py`）：声明式 `parser.yaml` 按 `id@version` 注册，`id` 是格式键（`spectrum.csv`）不是仪器名；引擎是代码，工作区不加载可执行内容；安装到 `parsers/<id>/<version>/` 写后只读，同版本不同配置拒绝。首个 parser `spectrum.csv@1.0.0`：通用两列光谱 CSV（`#` 元数据、表头可配置、列按名/位置、十进制逗号、确定性峰检测、QC 规则随配置），**不绑定仪器**。
- **QC 闸门**（`qc.py`）：结构校验（pydantic 输出模型，JSON Schema 发布到 `data_assets/schemas/`）+ 引擎声明的业务规则（有限值 / 点数 / 强度范围 / x 单调 / 峰存在性，各有严重级）；**QC 失败不阻塞入库**。
- **解析服务**（`service.py`）：`ingest_file → parse(asset_id) → raw.read(校验) → 引擎 → run_qc → output.json / qc.json → derived[] 回写 manifest`；`output_hash` 由 `(raw, parser, config)` 决定，与时间 / 机器 / 路径无关；同组合重复解析直接复用。
- **MCP 数据工具落地**：`list_data_assets` 返回运行产物 + 已入库文件（稳定 `asset_id`、`ingested`、`sha256`、`qc`、`derived[]`）；`parse_data_asset` 对未入库的运行产物先自动入库（仪器取自会话），parser 选择顺序「显式 → 能力描述 `data_products[].parser` → 按扩展名」；错误映射：无 parser → `UNAVAILABLE`，parser 不存在 / 多义 → `INVALID_ARGUMENT`，原始对象摘要不符 / 文件不符合 parser 预期 → `PRECONDITION_FAILED`。
- **CLI `smartaccess-data`**：`ingest | list | parse | parsers | verify`；门面 `RuntimeFacade.data_intelligence` 与 MCP 共享同一服务，启动时发布 schema 文档（幂等）。
- **M2-5 全量重建 `reparse --all --verify`**（`service.reparse_all`）：对每条解析记录用同版本 parser 从原始字节重算，比对 manifest 记录 / `output.json` 内容 / 重算三处哈希；不一致 `mismatch`，原始对象损坏 / parser 缺失 / 版本配置漂移 `error`；默认只读，`--repair` 才重新落盘。任一问题退出码 1，随测试集作为 CI 步骤。
- **可复现金标准**：`docs/contracts/examples/parsers/spectrum.csv/1.0.0/samples/raman_shift_demo.csv` + `golden/raman_shift_demo.json`，`test_reproducibility.py` 断言 output_hash 恒定；改解析语义必须升 parser 版本。
- **采集自动入账**：`CollectorFileWatcher(asset_sink=)` 在文件 settle 并入队后调用 `CollectionAssetIngester`，把采集文件入库为数据资产——`asset_id` 由 (collector, watcher, relative_path, 内容哈希) 决定，同路径同内容幂等、内容变了才是新资产；`instrument_id` 取采集站点，平台任务 `device_run_id` 写进 `experiment_id`，采集器 / 监听器 / 数据分类写进 `source`（契约新增可选字段）。`DataCollectionViewModel` 默认接线；sink 异常只记日志，不影响上传队列。
- **M2-6 数据页 UI**：主导航新增第七页「数据资产」（`DataPage` + `DataPageViewModel`）。左侧资产列表：仪器下拉过滤、关键字搜索（文件名 / 仪器 / 样品 / 哈希 / 来源），列为文件、仪器、大小、QC 徽标、来源、parser 版本；顶部统计资产 / 已解析 / QC 通过 / 警告 / 失败。右侧三标签：`原始`（「只读 · 内容寻址 · 修改即新版本」提示 + 哈希、大小、采集 / 入库时间、仪器、样品、实验、会话、采集器、来源路径、原始库位置；打开来源文件 / 原始库位置 / 复制哈希）、`解析`（parser 版本下拉、`解析` / `重新解析`、config / output 哈希、`SpectrumPlot` 轻量光谱图（QPainter 折线 + 峰标记，零第三方依赖）、点数 / X-Y 范围 / 均值 / 峰数、峰表；非光谱输出退回 JSON；打开解析结果）、`QC`（徽标 + 逐条检查表）。`重新解析` 走 `parse(force=True)` 跳过缓存并提示「结果可复现」/「结果已更新」；解析在后台线程；`入库文件…` 选文件 + 指定仪器即入账。主题新增 QTabWidget 样式。
- 契约文档：`interfaces.md` §17（manifest、parser 版本、QC、→ SD Artifact/Provenance 映射）与 §18（流水线）；`mcp-server.zh-CN.md` §6.1 数据资产调用顺序；示例 `docs/contracts/examples/parsers/spectrum.csv/1.0.0/parser.yaml`。

### 验证

- 全仓库 `pytest`：429 passed / 0 failed（含契约、编排、桌面 offscreen、MCP 协议真连、能力访谈引擎与 lifecycle 门禁、MCP 全链路联调、数据智能 76 条单元含 reparse / 金标准、6 条端到端含采集自动入账、数据页 5 条）。
- `smartaccess-eval run --all`：7/7 通过；离线基线 2 台设备各 5 次稳定。

### 已知限制

- M1-8 的确认向导 UI 未做（引擎已就绪）；M1-10 与 ScienceDiscovery 联调待排期。
- M2-7 与 SD 的 Provenance 联调未做；`在 SD 中解释` 深链等 SD 地址配置；采集资产只入账不自动解析。运行锁为进程内锁，不跨进程；`shadow_replay` 待 M3-7 影子执行器。
- 真机基线（20–30 case、3 种样品）待设备到位后补采。
- MCP 设置项目前只走环境变量 / `.env`，设置页开关随 UI 里程碑补。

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
