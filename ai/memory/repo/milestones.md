# Milestones Memory

- `scope`: SmartAccess 产品与架构基线阶段目标。
- `source_of_truth`: `docs/PRD.zh-CN.md`
- `last_reviewed`: 2026-12-01
- `related_contracts`: `anchors.yaml`, `workflow.yaml`, `run_trace.jsonl`, `eval_case.yaml`

## 阶段目标

### 基线阶段

- 建立完整 PRD、架构和契约体系。
- 建立 runtime/repo 两套 AI 组件目录和模板。
- 建立关键场景回归用例骨架。

### VER1：可视化监控、模板版本和动作识别闭环（2026-06-09）

- 运行监控形成左侧时间线 + 右侧观测/审计/日志标签页。
- 模板库具备查找、状态过滤、版本时间线、基础更新/删除和切换发布版本式回滚。
- 早期工作流设计曾尝试加入绑定、手工结果声明和步骤级观测闭环。
- 校准与执行开始使用 normalized ROI 处理窗口尺寸变化下的坐标映射。
- 项目新增 `documentation-sync` skill，要求每次重要改动同步功能日志、PRD、SPEC、契约、README、memory 和 skill。

### VER2：锚点 -> 工作流 -> 执行断代简化（2026-06-11）

- 主导航收敛为 `锚点`、`工作流`、`模板/平台`、`执行` 四个一级页面。
- 公开契约改为 `anchors.yaml`、简化 `workflow.yaml` 和步骤级 `run_trace.jsonl`。
- 删除手工结果声明、复杂绑定、自由判断、独立等待动作、截图校验动作和多模式识别。
- Observer/VisionProvider 收敛为 OCR-only：截图、裁剪、OCR 读取、文本匹配。
- 平台结果从 `run_trace.jsonl` 的 OCR 事实提取，旧平台字段名只允许在适配器映射。

### VER3：能力示例与监控审计增强（2026-06-11）

- 运行监控步骤时间线和审计区支持长文本查看，截图、trace、workflow、anchors 产物引用以可点击路径展示。
- 工作流 AI 助手输入框默认保持为空，只保留 placeholder 引导。
- 受版本控制的能力示例增加 `serial_debug_assistant_udp` 和 `windows_calculator`。
- Eval harness 从 5 个关键场景扩展为 7 个关键场景。

### VER4：运行监控设备摘要与 OCR 日志审计（2026-06-15）

- 运行监控页在工作流选择区展示绑定锚点集/设备摘要，包括窗口签名、锚点数量、OCR 观测锚点数量和动作能力。
- OCR 观测事件进入运行日志时显式打印 pass 规则、实际识别文本、匹配结果和尝试次数；结构化 trace 契约不变。
- 多行说明/审计/日志区域开始使用富文本层级，至少区分标题、字段名、正文和错误/警告状态。
- OCR mismatch 的 `run.failed` 事件携带当前 OCR 规则与识别结果，运行日志可直接高亮失败原因，不需要打开 trace 才能定位。
- 运行监控摘要和日志以可读性优先：摘要字段分块换行，日志按当前宽度自动换行，不再依赖横向滚动查看长 OCR 调试信息。

### VER5：设备 ID、输入模式与运行日志边界（2026-06-19）

- 新建设备 ID 收敛为 `体系-实验室-产品型号-设备编号` 四段主键规则，作为 `anchors.yaml` 的 `profile_id` 和 workflow 的 `anchor_profile` 引用。
- 历史旧锚点文件保持加载兼容；严格校验只作用于新建设备接入 UI 和后端创建路径。
- `type` 步骤新增 `free` 自由输入和 `incrementing` 运行内递增输入；递增值在 run session 内从 `001` 开始，下一次运行重新计数。
- `RunSession` 增加设备 ID、作者和工作流名称上下文；运行日志在开始与结束事件输出 START/END 边界。
- trace 的 `action.value` 记录运行时真实输入值，原始 workflow 不被运行时回写修改。

### VER6：站端智能 M0/M1——能力描述、Unified MCP、受控执行（2026-11-30）

> v2.1 注：本节 grant 相关描述为历史记录，已被 MCP 访问授权取代；执行授权改为 Unified MCP 的 Bearer token。

- SmartAccess 升级为「站端统一 MCP 能力平台」：SA 是唯一 MCP Server（`127.0.0.1:7010/mcp`，loopback，静态 Bearer token，默认关闭），ScienceDiscovery 是唯一 MCP Client；SA → SD 反向通知走 REST/webhook，不走 MCP。
- `instrument_capability.yaml`（与 `anchors.yaml` 同目录）描述仪器动作（`kind + parameters`）、风险级、数据产物；加载过三道关（契约 / 引用闭合 / 自主集边界），R3 一律拒绝，`revision` 自动回填。
- `execution_grant`（SpecLabOS 签发，`HS256:<jwt>`）按固定顺序验签：签名 → 有效期 → 设备 → revision → 参数 → 作用域；任一失败 `PERMISSION_DENIED` 且零部分执行。`SMARTACCESS_GRANT_SECRET` 未配置时所有执行被拒。
- 14 个 MCP 工具分 instrument / workflow / data / evidence 四组，统一信封 `{ok, data|error, trace_id}`；工具面**没有坐标级操作**，最小执行单位是「已校验 + 持有 grant 的工作流」，两段式 `prepare_run` → `execute_approved_workflow`。
- `RunContext{mode, experiment_id, grant_id, revisions}` 随会话写进每条 trace；`shadow_dry_run` 走完整编排但不产生真实输入；按仪器的进程内运行锁，UI 活跃会话与 MCP 互斥。
- AI 能力访谈引擎（M1-8）：扫描 → 草稿 → 逐条确认 → `lifecycle: draft` 落盘 → 激活；安全夹紧硬编码，草稿不能 `prepare_run`。
- M0 底座：trace 7 个可选审计字段、内容哈希 `compute_revision`、Evidence Bundle、7 类失败归因、`smartaccess-eval` CLI 与按设备分组的基线。
- 待办：M1-8 确认向导 UI、M1-10 与 SD 联调、真机基线。

### VER7：站端智能 M2 数据智能——原始库、manifest、版本化 parser、QC（2026-11-30）

- 数据资产 = 只读原始字节 + manifest 账本 + 解析记录。原始库内容寻址（`data_assets/sha256/<ab>/<digest>`），同内容只存一份，读时重算摘要；manifest 入库必写，缺 `instrument_id` 拒绝，同 ID 不同内容 `asset_conflict`。
- `asset_id`：运行产物确定性 `sha256("<session>/<relative>")[:16]`，`list_data_assets` 与 `parse_data_asset` 用同一 ID 对话；外部文件用 ULID。`parse_data_asset` 对未入库的运行产物先自动入库（仪器取自会话）。
- parser 是声明式 `parser.yaml`，按 `id@version` 注册，`id` 是格式键（`spectrum.csv`）不是仪器名；引擎是代码（`spectrum_csv`），工作区不加载可执行内容；版本目录写后只读，同版本不同配置拒绝。首个版本 `spectrum.csv@1.0.0` 通用两列光谱 CSV，不绑定仪器。
- parser 选择顺序：显式 `parser_id/version` → 能力描述 `data_products[].parser` → 按扩展名匹配唯一格式；多义 → `ambiguous_parser`。
- QC 两层：结构（pydantic 输出模型，JSON Schema 发布到 `data_assets/schemas/`）+ 引擎声明的业务规则（各有严重级）；QC 失败不阻塞入库。
- `output_hash` 由 `(raw, parser, config)` 决定，与时间 / 机器 / 路径无关；同组合重复解析直接复用。
- M2-5：`reparse_all` 全量重建，比对 manifest / output.json / 重算三处哈希，`--repair` 才落盘；样例光谱 `golden/raman_shift_demo.json` 固定 output_hash，改解析语义必须升 parser 版本。采集监听器 `asset_sink` → `CollectionAssetIngester`：`asset_id` 由 (collector, watcher, relative_path, 内容哈希) 决定，同路径同内容幂等；`instrument_id` = 采集站点，`device_run_id` → `experiment_id`。
- 跨仓库契约：`interfaces.md` §17（manifest、parser、QC、→ SD Artifact/Provenance 映射）、§18（流水线）；MCP 调用顺序 `mcp-server.zh-CN.md` §6.1。
- M2-6 数据页：主导航「数据资产」（第七页）。`DataPage` + `DataPageViewModel`（服务异常归一为带错误码的 ValueError）；列表（仪器过滤 + 搜索）+ `原始` / `解析` / `QC` 三标签；`重新解析` = `parse(force=True)` 并对比前后 output_hash；`SpectrumPlot` 用 QPainter 画折线与峰，不引入绘图库。
- 待办：M2-7 Provenance 联调；`在 SD 中解释` 深链等 SD 地址配置；采集资产自动解析（当前只入账）。

### VER8：RSI 架构边界修正——SmartAccess = Edge Evolution Runtime（2026-12-01）

- 边界：RSI Intelligence（分析、根因推理、候选生成、策略搜索、下一轮决策）只属于 ScienceDiscovery；SmartAccess 只实现 Edge Evolution Runtime（能力与证据、Proposal 校验、Edge Evaluation、生命周期与安全、确定性失败分类）。SpecLabOS 仍是业务权限与治理层，Proposal 不能绕过 MCP 访问授权与人工确认（v2.1 起 grant 移除）。
- 代码审查结论：SmartAccess 内此前**没有任何 RSI 智能逻辑**（无 `rsi/`、scorecard、候选搜索、LLM 提案）；唯一占位是 `submit_proposal`。职责越界只存在于文档（DEV-PRD M3「LLM 提议 + 阈值网格」、Roadmap「站端自己变好」、PRD 场景 C「系统给出候选」）。
- 保留：`capability.py`（含 lifecycle 门禁）、`capability_interview.py`（LLM 只产草稿 + 逐条人工确认 + 草稿不可执行，属能力发现，不在 Proposal 回路）、`evidence.py`、`grant.py`（v2.1 已移除）、`failure_classifier.py`（纯函数，不扩展为根因推理）、`eval/`、`data_intelligence/`（声明式 parser）、既有工作流 AI 生成。
- 移出 / 暂缓：`rsi/operators/*`（LLM 提议、几何搜索）移出到 SD；scorecard / 配对检验 / rollout 改为 Evolution Runtime 的 M3 任务；M4 贝叶斯优化属 SD，SA 不立项。
- v1.5.0 落地：`shared/contracts/evolution/{proposal,evaluation,lifecycle}.py`；`runtime/evolution/{proposals,store}.py` + `mutations/{anchor,workflow,parser}.py`；`submit_proposal` 就地升级（12 项校验、服务端 `target_revision`、白名单 op、证据 bundle 校验、风险不低报、write-once 落盘、幂等 / `CONFLICT`）；工具数仍 14；落盘路径 `workspace/evolution/proposals/`。
- 契约文档：`interfaces.md` §19（Proposal）/ §20（Evaluation Result）/ §21（生命周期）；`mcp-server.zh-CN.md` §6.2；样例 `docs/contracts/examples/evolution/`。
- 守护：`tests/docs/test_docs_boundary_consistency.py`（活文档不含旧措辞、含必需边界措辞、无 `rsi/` 目录、`runtime/evolution` 不导入 `ai_generator`）。
- 待办：M3-3 评测用例固化、M3-4 scorecard + 配对检验、M3-5 Parser 提案评测、M3-6 生命周期、M3-7 canary + 回滚、M3-8 Anchor/Workflow 提案、M3-9 进化页 UI；SD 侧 Proposal 生成与 Evaluation Result 消费。

### VER9：M-UI 站端智能可见化——AI 接管 · 仪器认知 · 运行可信度 · 可度量 · 数据资产（2026-12-01）

- 原则：不加导航页、不加标签页；把已有引擎做成看得见、点得动、能追溯的界面；界面里没有 RSI 智能。离线评测只叫离线评测，激活能力是人工确认（系统不自动统计 3 次回归）。
- UI-0 后端薄层：`McpServerHandle` 由 `RuntimeFacade` 持有（`bootstrap.run_desktop` → `facade.start_mcp_server()`）；`mcp_status / apply_mcp_settings（保存即生效）/ stop / restart / regenerate_mcp_token / mcp_recent_calls`；`station/mcp_call_log.py` 只记元数据（环形 200 + `station/mcp_calls.jsonl` 5 MB 轮转）；trace 新增可选 `failure_confidence / failure_reason / failure_evidence`，编排器把归因那一刻的完整结论落盘；`station.evidence.export_session_bundle` 为 MCP 与桌面共用；`AppSettings.from_env(workspace_dir=...)`。
- UI-1 AI 接管：系统设置「AI 接管（Unified MCP）」分组 + 顶栏 `StatusPill`（2 s 刷新）+ 右侧面板一行；非 loopback 拒绝时直接展示原因；env 覆盖给 warning；退出才停服务。
- UI-2 仪器认知：`desktop/widgets/capability_dialogs.py` 三阶段向导（扫描 → 逐条确认 接受 / 修改 / 拒绝 / 排除 → 保存草稿 / 激活）+ 能力详情；校准页「能力访谈」入口、设备列表能力徽标、右键「能力详情…」；修改后的动作经 `apply_decisions` 安全复核。
- UI-3 运行可信度：运行监控页「空跑」（`shadow_dry_run`，零真实输入）、「运行上下文」、「失败归因」（类别 · 置信度 · 理由 · 证据，旧记录标「旧记录」）、「导出证据包」。
- UI-4 可度量 / 数据资产：运行概览「离线评测」卡（运行全部 / 采集基线 5 次 / 已有基线 `workspace/rsi/baseline/<id>/baseline.json`，结果来自真实 Runner）；数据资产页「复算校验」（`reparse_all(verify_objects=True, repair=False)`，只读）。
- 测试：`tests/station/test_mcp_call_log.py`、`tests/integration/test_facade_mcp.py`、`tests/integration/test_failure_attribution.py`、`tests/desktop/{test_settings_mcp,test_capability_dialogs,test_monitoring_page,test_dashboard_eval,test_data_page}.py`。
- 待办：M1-10 / M2-7 与 SD 联调；真机基线；M3-3 起 Edge Evaluation；UIA 读取真机验证；`validated_runs` 运行器累加（当前如实显示人工确认）。

### VER10：Linux/X11 站端适配 + 通用化 + 飞书测试案例（2026-12-01）

- 动机：Win32 窗口扫描在 Linux 开发机上不可用，校准 / 访谈 / 空跑链路无法真跑；用户要求做成 Linux 兼容的正式增强，并用飞书做能测到 edge-rsi 新功能的案例。
- 结构：抽 `DesktopAutomationBase`（锚点坐标 → 屏幕坐标、动作分发、截图语义），`Win32AutomationProvider` 只剩 ctypes 钩子（纯搬移）；新增 `X11WindowScanner`（python-xlib 枚举 / `_NET_ACTIVE_WINDOW` 激活并等待活动窗口 / Pillow 抓取）与 `X11AutomationProvider`（xdotool 输入，缺失时只禁输入不禁截图）。`real` 按平台分派；门面 `capture_metadata / capture_error_reason` 委托 provider，校准页不再 import Win32 模块。
- 事实：本机 GNOME Shell on X11，`PIL.ImageGrab(xdisplay)` 可用；飞书托盘隐藏 = 未映射且不在 `_NET_CLIENT_LIST`，外部映射后可能不重绘（需应用自身 show）；激活必须等 `_NET_ACTIVE_WINDOW` 切换，仅 viewable 会抓到上层窗口。
- 通用化：界面 5 处 + Agent 可见 3 处 "ScienceDiscovery" → 「AI Agent」；AI provider 别名 `responses` / `chat-vision`（glm-5.4 只开放 Responses 接口，`/api/v1/chat/completions` 403，`/responses` 含视觉可用）。Proposal `source_system` 契约 v1 不动。
- 飞书案例：`docs/contracts/examples/feishu_lark/`（8 锚点 / 4 步工作流 / 7 动作能力）+ eval Case 08 + 通用判据 `final_step_expected_text_observed`；evals 用例数改为按目录推导。
- 测试：606+ passed；可选 `SMARTACCESS_X11_TESTS=1` 真实 X11 集成测试已在本机通过。
- 待办：AT-SPI 控件树、Wayland、xdotool live 真机回归、Windows 搬移回归、SD 接线联调。
- UX 修正（用户反馈找不到入口）：设备级「能力访谈」「能力详情」改放左侧「已保存设备」列表下方，锚点工具栏不再承载设备级动作。

### VER11：M3 Edge Evolution Runtime 闭环（2026-12-02）

- 动机：`submit_proposal` 之后没有任何动作（candidate 即终点）；用户要求把"候选评测、灰度、回滚"做成可用、可审计、不越界的闭环，并以飞书为首个场景。
- 决策：首个评测器 = 工作流提案（复用脚本化 OCR 影子重放，替代 DEV-PRD 原定 parser 优先）；灰度 = 部署后观察（候选写入正式路径，5 次真实运行监控，不做流量分流）；UI = 新增唯一导航页「进化」；样本不足 → `REQUIRES_HUMAN_REVIEW` + 人工理由，不伪造 PASS。
- 结构：`runtime/evolution/{cases,evaluation/{scorecard,acceptance,engine,queue,workflow_case},lifecycle,rollout,service}.py`；`facade.evolution` 为组合根；`eval/runner.run_workflow_offline` 为离线底座；CLI `smartaccess-evolution`；MCP 第 15 个工具 `get_evaluation_result`。
- 事实：intake 落盘的 `validation.json` 只有 11 项 check（`persisted` 仅在 MCP 响应追加）；`WorkflowService` 与 `RolloutManager` 有进程内缓存——CLI 与桌面不要同时对一个工作区做写操作；stub 站点里 `_window_title` 必须设为窗口签名否则运行在窗口检测处失败且零 trace；Feishu 多行 OCR + `equals` 是稳定的"基线失败 / 候选通过"案例。
- 测试：`tests/runtime/evolution/` 五个文件 + `tests/desktop/test_evolution_page.py`；全量回归通过；`scripts/demo_edge_evolution.py` 端到端（约 4 分钟）。
- 待办：M3-8（Anchor 截图重放需编排器 `shadow_replay`；Parser golden + patch 版本激活 / 退役）、SD 侧自动 Proposal 与 `get_evaluation_result` 消费联调、失败卡片「转为评测用例」按钮、真机灰度、SpecLabOS 业务权限对齐（v2.1 起 grant 移除）。
- UX 修正（用户反馈：解释文字太多、五张表平铺不引导、显得不专业）：进化页重做为 步骤条 + 单主按钮 + 数字格 + 标签页；用户定义的「AI ready」= 人机同源（界面只呈现 Agent 通过 MCP 能读到的同一套事实，人只做一个决定），不加 AI 生成文字。离屏渲染必须 `apply_theme(app)`，否则 StatusPill / 按钮样式不生效，会误判为"没渲染"。

### VER12：产品决策变更——移除 execution_grant，MCP 访问即可执行（2026-12-04）

- 决策：SD 不需要向 SpecLabOS 申请/透传 execution_grant；只要能访问 SA 的 Unified MCP（`127.0.0.1:7010/mcp` + Bearer token），就能调用 `prepare_run` / `execute_approved_workflow` 执行工作流。
- 文档：产品 PRD v2.1；架构方案 §2 / §4.6 / §5 / §7 / §8 / §9 / §10；开发 PRD M1 / 附录 A.6 / B / C / D；MCP 契约 §1 / §2 / §4 / §5 / §6 / §7 / §9 / §12 / §13；interfaces §15 / §16；README；术语表。
- 代码：本次只改文档；grant 相关代码、测试与 fixture 待后续移除（见产品 PRD §3.1 与开发 PRD 实现差距）。
- 审计：`grant_id` 改为 MCP `trace_id` + `workflow_revision` / `anchors_revision` / `capability_revision`；无 per-user 身份，MCP token 即执行授权边界。

### MVP 阶段

- 打通 1 到 3 类 Windows 仪器接入。
- 实现锚点配置、线性工作流执行、OCR 观测、平台 trace 同步和异常恢复闭环。

### V1 阶段

- 增强 Linux、多窗口、模板管理和更复杂调度能力。
