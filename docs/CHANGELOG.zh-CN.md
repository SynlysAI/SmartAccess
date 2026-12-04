# SmartAccess 功能更新日志

## 2026-12-04 v2.1.0 M3-8：锚点 / 解析器提案评测与解析器灰度，M3 全部落地

把 M3 最后一片补齐：三类产物（工作流 / 锚点 / 解析器）的提案都能离线评测、审批、灰度与回滚。SmartAccess 仍不生成候选、不推理。

### shadow_replay 底座与锚点评测器（M3-8a / M3-8b）

- `eval/runner.run_workflow_replay`：`shadow_replay` 模式下截图来自**录制帧**，自动化 provider 只回答窗口与截图（任何动作都会被记下并拒绝），OCR 走站端 `VisionProvider`、按锚点自己的观测区裁剪——候选改了观测区，读到的文字才会不同。编排器 trace 的 `provider_mode` 在 replay 下写 `replay`。
- `rsi_case.seed.frames`（可选、向后兼容）：`freeze-case` 把每个观测步的截图复制进 `frames/<step_id>.png`，会话目录清理后仍可重放；旧用例无帧照常加载、只是不进锚点数据集。
- `AnchorCaseEvaluator`：数据集 = 同 `profile_id` 且带帧的 `rsi_case`，每条用例以自带 workflow 在基线 / 候选 anchors 下重放，度量与工作流评测器同口径（`task_success` / `step_first_pass`，抽到 `evaluation/_measure.py` 共用）。
- 新增 `eval/frame_oracle.py`：合成录制帧 + 几何 OCR 预言机，测试与演示在没有 OCR 引擎的机器上也能跑通 anchor 评测；生产评测用站端真实 `VisionProvider`。
- 引擎新增 `EvaluatorUnavailable`：评测器缺失统一写 `EVALUATOR_UNAVAILABLE`，站端只有 stub OCR 时锚点重放如实写 `ANCHOR_OCR_UNAVAILABLE`，不再伪装成单条用例失败。

### 解析器评测与灰度（M3-8c / M3-8d）

- `data_intelligence/golden.py`：golden 放在版本目录 `golden/*.json`（`sample / raw_sha256 / qc_status` + 任意钉住的输出字段；`parser / config_hash / schema_ref / output_hash` 为元数据不比对），一个版本只认一个目录：工作区安装目录优先，内置版本回落仓库样例目录。
- `ParserCaseEvaluator`：每条 golden 用同一份样例字节分别解析基线 / 候选，钉住字段与 QC 状态全部对上才算通过；样例哈希不符走 `evidence_complete` 安全门；golden 损坏整次以 `PARSER_GOLDEN_INVALID` 失败；解析失败记为该方不通过。`DataIntelligenceService` 抽出模块级 `compute_parse` 供评测与灰度复用。
- parser 灰度 = **激活即离线校验**：`approved → canary` 时把候选装成下一个 patch 版本（已注册版本与磁盘目录取最大 +1，跳过退役目录）成为正式版本；lifecycle 写完 `→ canary` 审计后调用 `rollout.settle()`，用基线版本的 golden 集复算——全部通过 → `active`，任一失败或没有 golden → 退役候选、回到基线、`rolled_back`；两条审计都由 `rollout-monitor` 写。
- 退役不删目录：`ParserRegistry.unregister` + `RETIRED` 标记（含 `spec / reason / at`），`load_installed` 跳过带标记目录；启动恢复对未校验的 parser canary 补跑 settle。
- 进化页：解析器提案显示「开始灰度」，文案改为激活 + golden 校验口径，灰度进度按 golden 条数计。
- 仓库样例 golden 的 `peaks` 补齐 `prominence`（完整输出字段），`test_reproducibility` 改为比对完整 peaks。

### 收尾

- `scripts/demo_edge_evolution.py`：固化 12 条用例（6 败 6 过）让提案 A 得到 **PASS / `established`**（7 胜 0 负 6 平，含引用的 eval case，p=0.016）；新增提案 C（锚点 `set_observe_region`，第二台站端 6 条带帧用例 → established → active）与提案 D（解析器 `set_config delimiter`，6 条 golden → established → 激活 1.0.1 → active → 人工回滚演示退役）；提案 B 仍演示 underpowered → 人工放行 → 自动回滚。
- `facade.start_run`：启动前的 1 秒防误触等待只在 `live` 模式生效，空跑 / 影子重放不再白等。
- 修复锚点灰度两处从未跑通的路径：监控器读 trace 的 `revisions.anchors`（此前按 `anchor` 取值永远对不上），`CapabilityStore.errors` 是 property 不是方法；补 `test_anchor_canary_deploys_candidate_and_promotes` 端到端用例。
- 文档：`interfaces.md` §16.4 改为 15 个工具并补 `get_evaluation_result`，§22 补 `frames/`、golden 格式、`RETIRED` 与 parser 灰度语义；`mcp-server.zh-CN.md` 工具全表 15；路线图 M3 全部勾选、风险表 token 行更新；DEV-PRD 代码结构 / M3-8 / 测试 / A.9 同步；PRD §6.5 解析器灰度说明。

## 2026-12-04 v2.0.1 新增界面简化与交互凝练（渐进披露）

对 edge-rsi 新增的进化页、数据资产页、AI 识别能力向导，以及监控 / 概览 / 设置中的新增入口做一次「渐进披露」式简化；保留全部功能、状态机、审计与后端契约，不改 9 项导航。

- **进化页**：详情区删除重复的状态行、「当前阶段」标题与 Proposal ID 行；步骤条 76→64 / 52px 且默认只显示当前步副标题；评测指标从 4 格压成 2 个关键格（成功率、配对检验），完整指标在「评测」标签页；证据标签页高度 260→320，首屏可见更多证据；左侧列表卡片去掉 ID 行；空状态只保留一处引导 + 刷新动作。
- **数据资产页**：头部只留「入库文件…」主按钮，刷新 / 复算校验降为统计行小按钮；未选中资产显示空状态，不再铺 14 个「—」字段；原始元数据默认 6 个关键字段 + 「更多元数据」折叠；原始库位置 / 复制哈希收进「更多」菜单。
- **AI 识别能力**：入口由「能力访谈」改名；向导由 3 步合并为 2 步（扫描与生成 → 确认与保存），可选补充说明与扫描详情默认折叠；「能力详情」降为次级按钮。
- **运行监控**：「空跑」改为「开始」旁复选框；「导出证据包」移到会话审计区；「运行上下文」默认折叠，可展开。
- **运行概览**：离线评测卡只留「运行评测」主按钮，「查看明细」降为文本链接，「采集基线」收进「更多」菜单；摘要与基线合并为一行。
- **系统设置 MCP**：「最近工具调用」默认折叠；Token 与页面提示缩短。
- **工程**：新增 `CollapsibleSection` 与 `EmptyState.set_action`；补充 / 更新桌面测试；重新生成进化页截图；版本升至 2.0.1。

## 2026-12-04 v2.0.0 移除 execution_grant：MCP 访问即可执行

代码落地 v1.6.1 的产品决策：删除 `execution_grant` 契约、签发/验签、`SMARTACCESS_GRANT_SECRET` 与 `grant_id` 审计；`prepare_run` 不再接收 grant，`instrument_id` 从 `workflow.metadata.anchor_profile` 解析；执行授权由 Unified MCP 的 Bearer token 承担。这是 MCP 契约的破坏性变更（`prepare_run` 签名变化、grant 相关 `PERMISSION_DENIED` 移除、`RunContext.grant_id` 移除），主版本号升到 2.0.0。

- **契约**：删除 `shared/contracts/grant.py` 与 `station/grant.py`；`RunContext` / `RunTraceRecord` 移除 `grant_id`（旧 trace 读取时丢弃该字段以保持兼容）；错误码移除 grant 相关 `PERMISSION_DENIED`，token 缺失/错误统一 `UNAUTHORIZED`。
- **工具面**：`prepare_run(workflow, parameters?, mode?)`；`execute_approved_workflow(run_id)` 不再复核 grant；prepared run 改为 1 小时 TTL，过期返回 `NOT_FOUND`；参数范围只由 capability 负责。
- **配置**：移除 `SMARTACCESS_GRANT_SECRET` / `AppSettings.grant_secret`；MCP 访问只依赖 `SMARTACCESS_MCP_TOKEN` / `station/mcp_token`。
- **联调**：`smartaccess-mcp-rehearsal` 不再需要 `--grant-secret`；fixture 重新录制，移除 grant 字段。
- **UI/审计**：运行上下文移除 Grant 行；trace 不再写 `grant_id`。
- **测试**：删除 `test_grant.py`；更新 MCP/工具面/联调/集成/进化测试；fixture 版本与结构同步。

## 2026-12-04 v1.6.1 产品决策变更：移除 execution_grant，MCP 访问即可执行

产品 PRD 与关联文档改为「SD 通过 Unified MCP 访问即可执行」：SD 不再向 SpecLabOS 申请/透传 `execution_grant`，MCP Bearer token 即执行授权边界。SpecLabOS 仍是账号/样品/预约/ACL/审计的业务治理层，但不再是 SA 执行授权的前置依赖。

- **产品 PRD v2.1**：新增 §3.1「授权与安全边界」；移除 grant 相关成功标准、旅程、UI 文案、审计字段、依赖与风险。
- **架构方案**：§2 权威矩阵与硬约束、§4.6 改为「MCP 访问授权」、§5.1 执行流、§7 失效表、§8 R1/R2 与审计、§9 协作节奏、§10 术语表同步。
- **开发 PRD**：M1-2/M1-5/M1-7 标注 v2.1 supersede；A.6 保留编号并标注已移除；`prepare_run` 不再接收 grant；错误码/安全门/调用记录同步。
- **MCP 契约**：`prepare_run(workflow, parameters?, mode?)`；§7 改为「MCP 访问授权」；移除 `SMARTACCESS_GRANT_SECRET`、grant 签发/验签、本地 grant 示例；fixture 不再记录 grant 签名。
- **interfaces**：删除 `execution_grant` 工件行与 `grant_id` 字段；§15 保留编号并标注已移除；§16 工具顺序/运行上下文/责任边界同步。
- **其他**：README、术语表、路线图、项目记忆同步；历史 CHANGELOG 条目保留不改写。
- **代码与测试未在本次修改**：grant 相关代码、测试与 fixture 的移除列入后续任务。

## 2026-12-03 v1.6.0 「进化」页 v3：评审工作台信息架构与视觉重构

把「进化」页从"状态词 + 数字格 + 标签页"重构为面向科研人员的提案评审工作台。业务边界不变：ScienceDiscovery 生成提案，SmartAccess 负责校验、离线评测、安全审批、灰度与回滚；页面没有 AI 生成、根因分析或自主提案入口。

- **左侧提案列表**：业务标题由 mutation 字段确定性生成（如「调整 observe_result 的期望文本」），Proposal ID 降为次要信息；每条同时显示「生命周期阶段」与「评测结论」两个维度；新增状态筛选（全部 / 待处理 / 进行中 / 已结束）与按提交时间倒序；选中态用浅蓝背景 + 左侧强调条。
- **生命周期步骤条**：连续轨道 + 四段节点（校验 → 评测 → 审批 → 灰度），区分 done / current / pending / failed / rejected / reverted，并显示每步副标题（如「通过 · 待确认」「2/5 次运行」）；拒绝按实际发生阶段标记，不再与评测失败混淆。
- **决策摘要带**：当前结论 + 关键原因 + 下一步 + 唯一主按钮；明确「评测通过 ≠ 已批准，批准 ≠ 已生效」；拒绝、回滚、人工放行必须填写理由并写入审计，R2/R3 批准需要勾选风险确认。
- **评测数据**：4 / 2 / 1 列响应式指标带，展示基线 → 候选、百分点变化、p 值通俗解释；样本不足显示「样本不足 · 不能判断」；评测中 / 未评测 / 失败均有明确空状态。
- **证据标签页**：变更 / 评测 / 校验 / 记录四个标签页全部带空状态；变更页增加可读的 mutation 摘要 + YAML Diff 高亮；评测页包含指标明细、配对检验、安全门与逐用例；校验页中文化检查项并高亮失败行；记录页显示提案理由与完整生命周期审计。
- **工程**：新增 `desktop/widgets/evolution/`（步骤条、列表、指标带、证据标签页、Diff、对话框、Toast）与通用 `EmptyState`；状态与统计口径集中在 `EvolutionViewModel`，UI 不自行推断生命周期或重算指标；`StatusPill` 新增 `info` 状态与紧凑模式。
- **验收**：新增 `tests/desktop/test_evolution_vm.py`、`tests/desktop/test_evolution_widgets.py`，重写 `tests/desktop/test_evolution_page.py`；新增 `scripts/capture_evolution_screens.py`，截图见 `docs/screenshots/evolution/`。

## 2026-12-02 v1.5.0 M3 Edge Evolution Runtime：候选评测 · 审批 · 灰度 · 回滚 · 「进化」页

把 `submit_proposal` 之后的链路补齐：AI Agent 的提案 → 站端离线评测 → 人工审批 → 部署后观察式灰度 → 转正 / 自动回滚。SmartAccess 仍不生成候选、不推理；候选只来自 Proposal。

### 评测用例与评测引擎（M3-3 / M3-4）

- 新增内部契约 `shared/contracts/rsi_case.py`（`gate` / `test` split、`seed`、`ocr_script`、`expected`、`scorecard_ref`）与 `runtime/evolution/cases.py`：`freeze-case` 把一次运行固化为 `evolution/cases/<case_id>/{case,anchors,workflow}.yaml`（自带产物副本与脚本化 OCR，进程重启后按磁盘 trace 回放）；`dataset_revision = compute_revision(case_ids + split)`。
- `eval/runner.py` 抽出 `run_workflow_offline`：临时 stub 站点 + `shadow_dry_run` + 脚本化 OCR，任何 `.env` 下都不产生真实输入，作为离线评测与 Edge Evaluation 的共同底座。
- `runtime/evolution/evaluation/`：Scorecard `station_v1`（权重 / 归一化 / `-inf` veto / 冻结哈希）、双侧精确二项配对符号检验（α=0.05，`decided<6` 判 underpowered）、`EvaluationEngine`（基线 ×2、候选 ×1；五道安全门；决策口径 FAIL / INSUFFICIENT_EVIDENCE / PASS / REQUIRES_HUMAN_REVIEW；`evaluation.json` 写一次 + history；同数据集幂等）与单线程 `EvaluationQueue`（intake 返回 candidate 后自动入队）。

### 工作流提案评测器（M3-5，首个场景）

- `runtime/evolution/evaluation/workflow_case.py`：数据集 = 同 `workflow_id` 的 `rsi_case` ∪ 提案 `evidence_refs` 引用的仓库 eval case；基线与候选在用例自带 anchors 上重放；只取 `task_success` / `step_first_pass`，离线计时不进 scorecard。

### 生命周期与灰度（M3-6 / M3-7）

- `runtime/evolution/lifecycle.py`：契约迁移表为唯一真相源；`→ validated` 需 PASS 或 `REQUIRES_HUMAN_REVIEW` + 理由（`human_override` 入审计）；`→ approved` 需 actor，有效风险 ≥ R2 另需 `confirmed_high_risk`；`→ canary / rolled_back` 委托 rollout 钩子，钩子失败不迁移；`→ active` 只由灰度监控器写入；`lifecycle.jsonl` 追加审计，`validation.json` 永不改写。
- `runtime/evolution/rollout.py`（部署后观察式灰度）：`approved → canary` 时候选直接写入正式路径，基线备份到 `evolution/releases/<pid>/baseline.json`，接下来 5 次真实运行被监控并逐一导出 / 校验证据包；三条触发（成功率低于评测基线 10pp / 未授权 R2+ 动作 / 证据不完整）自动回滚并追加审计；回滚后回读 `content_revision` 必须等于基线，否则 `restore_failed` 红条暴露；启动时 `recover()` 续接 canary、候选被改动则自动回滚；同站单灰度；parser 类暂 `ARTIFACT_NOT_SUPPORTED`。

### 接入面

- `facade.evolution`（`EvolutionService`）成为桌面 / CLI / MCP 共用的组合根；`submit_proposal` 改走它。
- MCP 新增第 15 个只读工具 `get_evaluation_result(proposal_id)`：`lifecycle_status / evaluation_status / evaluation（含 statistics 与 per_case）/ transitions / canary`；`mcp_rehearsal.json` 重录（新增 INVALID_ARGUMENT / NOT_FOUND 两条）；工具数断言 14 → 15。
- 新增 CLI `smartaccess-evolution`：`freeze-case / list-cases / list / show / evaluate [--wait] / transition / status`。

### 「进化」页（M3-9）

- 新增导航页 `desktop/pages/evolution_page.py`：左侧提案列表；右侧可滚动详情——收件校验、离线评测指标表、安全门、配对检验一行、决策理由、基线→候选 Diff、生命周期时间线、灰度进度；底部 拒绝 / 重新评测 / 标记评测通过 / 批准 / 开始灰度 / 回滚 / 打开评测文件，随生命周期启停。拒绝 / 回滚 / 人工放行必须填理由；R2 批准二次确认；无「生成候选」入口。
- **v2（用户反馈"解释太多、不引导、不专业"后重做）**：删掉整段提示与底部七按钮；改为四段步骤条（校验 → 评测 → 审批 → 灰度）+ 决定行（大字决策 · 一行原因 · 唯一主按钮 · 「更多」菜单）+ 四个数字格 + 灰度圆点 x/5 + 标签页（变更 / 评测 / 校验 / 记录，默认跟随阶段）。状态 → 界面映射集中在 `EvolutionViewModel`（`primary_action / step_states / stat_cells / run_pills / default_tab`），与 MCP 同源；文案只剩状态词与数字（决策理由经确定性模板映射为一句中文，原文保留在「记录」）。

### 演示与文档（M3-10）

- `scripts/demo_edge_evolution.py`：stub 飞书站点跑通 固化 → 提案 → 评测（如实 underpowered → 人工放行）→ 批准 → 灰度 5 次 → active → 第二条提案注入仪器变化 → 首次运行自动回滚，输出 Markdown 报告。
- DEV-PRD §6 状态与决策口径、附录 A.5 / D.4；路线图 M3；`mcp-server.zh-CN.md` 工具 15 与评测消费方式；`interfaces.md` §21 修订 + §22 站内文件；产品 PRD §6.5；memory VER11。
- 边界不变：`runtime/evolution` 不导入 LLM 客户端、不联网、不碰设备；离线评测不冒充真机；样本不足不伪造 PASS。

## 2026-12-01 v1.5.0 Linux/X11 站端适配 · AI Agent 通用措辞 · 飞书测试案例

### Linux/X11 站端适配（增强）

- 新增 `runtime/adapters/desktop_automation_base.py`：锚点坐标 → 屏幕坐标、动作分发、截图语义的平台无关骨架；`Win32AutomationProvider` 只保留 ctypes 钩子（纯代码搬移，行为不变）。
- 新增 `x11_window_scanner.py`：python-xlib 枚举 `_NET_CLIENT_LIST`（过滤隐藏 / 空标题 / 非普通窗口 / 小窗），`_NET_ACTIVE_WINDOW` 激活并等待成为活动窗口（source=1 被忽略时 source=2 重试），Pillow 抓取客户区；`capture_metadata / capture_error_reason` 与 Win32 同口径。
- 新增 `x11_automation.py`：click / type / hotkey / press_enter 经 xdotool；xdotool 未安装时 `run_action` 明确返回不可用，扫描 / 截图不受影响。
- `_build_automation`：`SMARTACCESS_AUTOMATION_PROVIDER=real` 按平台分派（Windows → Win32，Linux + DISPLAY → X11），显式 `win32` / `x11` 可覆盖，缺依赖回退 Stub 并记录原因；设置页下拉补充 x11 / win32。
- 门面新增 `capture_metadata() / capture_error_reason()` 委托当前 provider，校准页不再直接读取 Win32 扫描器模块；`CaptureErrorReason.NOT_WINDOWS` 文案平台中立。依赖新增 `pillow`、`python-xlib`（真实输入另需系统包 `xdotool`）。
- 边界：仅 X11（含 XWayland）；UIA 控件树在 Linux 降级；Electron 应用托盘隐藏后需先从托盘恢复再扫描；live 真实输入仍受运行模式与人工确认栅栏约束，空跑不触碰输入。
- 能力访谈扫描：视觉提供者为 stub 时跳过观测区 OCR（stub 会按 ROI 名返回占位文本如「OK」，不能当作观测喂给模型），并在扫描 warnings 明示「OCR 未配置」；真机联调发现 glm-5.4 会把占位文本当成依据。
- 校准页入口：设备级的「能力访谈」「能力详情」从右侧锚点工具栏挪到左侧「已保存设备」列表下方（Secondary 按钮），锚点工具栏只保留锚点级动作；用户反馈在锚点工具栏里找不到入口。

### 通用化

- 设置页「AI 接管」、顶栏状态点、MCP 状态原因、`cancel_run` 原因、`submit_proposal` 工具描述改用「AI Agent」措辞（ScienceDiscovery 作为参考实现出现）；`mcp_rehearsal.json` 重录以保持 fixture 与在线工具面一致。
- AI provider 增加接口形态别名：`responses`（= `codex`，OpenAI Responses API，含 `input_image`）、`chat-vision`（= `qwen`，Chat Completions + `image_url`）；旧名保留，设置页下拉与 `.envexample` 同步（示例：智谱 glm-5.4 走 `https://open.bigmodel.cn/api/v1` 的 Responses 接口）。

### 飞书（Linux/X11）测试案例

- `docs/contracts/examples/feishu_lark/`：基于真实 1850×1053 截图的 8 个锚点（搜索框、左侧导航、页面标题、会话列表、消息输入框、搜索结果区）、`wf_feishu_search_rsi` 工作流、`instrument_capability.yaml`（7 个动作，R0 / R1，Electron 托盘空白截图约束）。
- 新增离线评测 Case `08-feishu-lark-search`（脚本化 OCR 离线真跑编排器）与通用判据 `final_step_expected_text_observed`（期望文本来自 `inputs.expected_final_text`，并要求 trace 真实观测）；evals 用例数改为按目录推导。

### 文档

- README 平台说明、`software-design.md` 技术选型与待确认项、`ai-native-station-overview` 架构图、产品 PRD 不变项、开发 PRD「M-UI 后续：Linux/X11 站端适配」、路线图 M-UI、`mcp-server.zh-CN.md` 接入方通用说明、memory VER10。

## 2026-12-01 v1.5.0 M-UI 站端智能可见化：AI 接管 · 仪器认知 · 运行可信度 · 可度量 · 数据资产

把 M0–M2 已有的站端智能能力落到桌面界面，让用户能看见、操作、验证和追溯。**不新增导航页、不新增标签页**，沿用现有卡片 / `PageHint` / `Secondary` / `TableToolbarButton` 设计语言；界面里没有任何 RSI 智能（策略搜索、候选生成、根因推理仍只在 ScienceDiscovery）。

### AI 接管（Unified MCP）

- `McpServerHandle` 由 `RuntimeFacade` 持有（`bootstrap.run_desktop` 不再丢弃句柄）；`facade.mcp_status()` 返回 `running / stopped / error` + `reason`，`apply_mcp_settings()` 保存即生效（写用户配置 → 改进程配置 → 停旧起新），非 loopback 拒绝，端口冲突进入 `error` 并可改配置恢复，`regenerate_mcp_token()` 轮换工作区 token 文件并重启生效（env 提供的 token 拒绝并提示），进程环境变量覆盖界面设置时给出 `warning`。`AppSettings.from_env(workspace_dir=...)` 支持按已知工作区读用户配置。
- 新增 `station/mcp_call_log.py`：`_envelope()` 每次工具调用只记 `tool / ok / error_code / trace_id / duration_ms / timestamp`（环形 200 条 + `station/mcp_calls.jsonl`，5 MB 轮转，损坏行跳过，加锁）；参数、结果、token、grant 一律不落盘。`mcp_preflight()` 收口启动前置检查；启动失败时让 uvicorn 线程退出。
- 系统设置新增「AI 接管（Unified MCP）」分组：启用、loopback 地址 / 端口、token（掩码 / 留空自动生成 / 重新生成）、状态徽标 + 地址 + 原因、最近 10 次调用；全局「保存配置」同步应用，「恢复 .env 默认」按 `.env` 重启服务但不落用户配置。顶栏新增「AI 接管 · 运行中 / 已停止 / 异常」状态点（点击进设置，2 s 低频刷新），右侧系统状态面板加 MCP 一行；真正退出时才停服务，关闭到托盘不打断。

### 仪器认知

- 新增 `desktop/widgets/capability_dialogs.py`：`CapabilityInterviewDialog` 三阶段向导（扫描 → 逐条确认 → 保存草稿 / 激活）与 `CapabilityDetailDialog`，全部复用 `facade.scan_instrument_capability / draft_capability / save_capability_draft / activate_capability`，不重做能力生成。
- 扫描页展示窗口 / 尺寸 / 锚点数 / UIA 可用性 / 当前 AI 与扫描 warnings；无锚点或 AI 多模态未配置时「下一步」不可用并说明降级原因。确认页用 `to_confirm_table()` 渲染，处理列映射 接受 / 修改… / 拒绝 / 排除 → `ActionDecision`，未处理完不能进入保存；修改走 `ActionEditDialog`（说明 / 风险 R0–R2 / 需确认 / 可撤销），交给 `apply_decisions` 重新安全复核，违规直接拒绝。「接受全部高置信度（≥0.6）」只处理可信项。
- 「保存并激活」前弹人工确认，明确「系统不自动统计 3 次回归」；保存后显示 lifecycle / revision，共享 `CapabilityStore` 已重载。校准页工具栏新增「能力访谈」，设备列表显示「能力 active / draft / 未编写」徽标，右键「能力详情…」。

### 运行可信度

- `RunTraceRecord` 新增可选 `failure_confidence / failure_reason / failure_evidence`，编排器把归因那一刻的完整结论写进 trace（旧 trace 仍可加载）。
- 运行监控页新增「空跑」（`RunContext(mode="shadow_dry_run")`：不执行真实输入、不进人工确认，wait / OCR 仍真实读取界面）；会话审计区新增「运行上下文」（模式 / 触发来源 / 实验 ID / grant / revisions / 执行方式）与「失败归因」（类别 · 置信度 · 理由 · 证据，旧记录标「旧记录」不重推断）；日志面板新增「导出证据包」，与 MCP `get_evidence_bundle` 共用 `station/evidence.export_session_bundle()`。

### 可度量与数据资产

- 运行概览新增「离线评测」卡：「运行全部」（每场景一次）、「采集基线（5 次）」、「查看明细」；明确标注为离线评测（结构校验 + 脚本化 OCR 的 stub 运行），结果来自真实 Runner / Baseline；基线按 case 所属配置的设备分组写入 `workspace/rsi/baseline/<id>/baseline.json`，无基线显示「尚无离线评测基线」。
- 数据资产页新增「复算校验」：后台调用 `reparse_all(verify_objects=True, repair=False)`，显示资产 / 解析记录 / 可复现 / 不一致 / 解析异常 / 原始对象损坏，只读不修复不覆盖，有问题时给出只读明细。

### 文档

- 产品 PRD §4（v1.5.0 落地的信息架构）/ §6.1 / §6.3 / §6.4 / 新增 §6.7；开发 PRD §2 代码结构、M1-8 状态、M1 实施备注、附录 A.1 / B / D.3、新增「M-UI」节、工作量；路线图新增「M-UI」节；`mcp-server.zh-CN.md` 桌面管理与调用记录；`interfaces.md` §8.2 / §16；memory VER9；README。

### 审查修复（同日）

- token 轮换判定：`token_source` 区分 `env`（进程环境变量）/ `config`（设置页显式填写）/ `file` / `none`；只有 env 来源拒绝轮换，界面配置的 token 轮换后让位给新文件 token，设置页提示按真实来源显示。
- 「保存配置」不再无故重启 MCP：`apply_mcp_settings()` 值未变且服务已在目标状态时只持久化、不动服务（ScienceDiscovery 不会因改日志级别而断连）；「已启用但未运行」时点「应用」视为重试。
- 离线评测：非仓库 / 打包环境找不到 `ai/harness/evals/cases` 时显示「未找到场景」并禁用按钮，不再出现「0 通过 / 0 失败 · 全部通过」。
- `eval/runner.py` 临时 facade 显式 `ocr_mode="stub"`，桌面端跑离线评测不再向应用日志打 PaddleOCR 缺失的 ERROR traceback。
- 向导第 3 步按钮在保存前显示「关闭」（取消），保存成功后才显示「完成」；`_run()` 未真正启动时不进入 busy 态。
- `facade.start_mcp_server()` 在依赖缺失 / 非 loopback / 端口冲突时写 warning/error 日志，排障不必进设置页。
- UX：顶栏「AI 接管」状态点跳设置后自动滚到 MCP 分组；校准页「能力访谈」在表单设备 ID 为空时回退到列表选中项，`on_show` 重载 `CapabilityStore` 让徽标反映外部写入的能力文件；能力详情的 `instrument` 按字段可读展示；确认页显示模型建议显示名与模型说明；空跑失败的通知标题改为「空跑失败」并注明未执行真实输入；全局保存后若 MCP 为 `error`，状态行明确写「AI 接管配置未应用」。

## 2026-12-01 v1.5.0 架构边界修正：SmartAccess = Edge Evolution Runtime，Proposal 契约与 intake

本版修正 RSI 的职责边界：**RSI Intelligence（分析、根因推理、候选生成、策略搜索、下一轮决策）只属于 ScienceDiscovery；SmartAccess 只实现 Edge Evolution Runtime**——能力与证据、Proposal 校验、Edge Evaluation、生命周期与安全、确定性失败分类。SpecLabOS 仍是业务权限与治理层，Proposal 不能绕过 Execution Grant。代码审查确认 SmartAccess 内此前**没有任何 RSI 智能逻辑**，唯一占位是 `submit_proposal`；职责越界只存在于文档，本版一并修正。

### 契约

- 新增跨仓库契约 `smartaccess.shared.contracts.evolution`：`ImprovementProposal`（`source_system = science_discovery`、`artifact_type` 白名单、`base_revision`、按 artifact 判别的 `mutation` op 联合、可选 `target_revision` 提示、`evidence_refs`、`evaluation_requirements`、`risk_level`、`rationale`、带时区 `created_at`）、`EvaluationResult`（指标对比 / 回归 / 安全门 / `PASS | FAIL | INSUFFICIENT_EVIDENCE | REQUIRES_HUMAN_REVIEW`，决策与门、回归事实必须一致）、生命周期（`candidate → validated → approved → canary → active`，`rejected` 不可复活）。
- Mutation 白名单全部声明式、不含代码：anchor（`set_observe_region` / `shift_action_region` / `set_grounding` / `raise_risk_class`，只能升风险、区域不得越界、不删 precheck、结果含 R3 拒绝）；workflow（`set_expected_text` / `set_match_mode` / `set_timeout_seconds` / `set_wait_seconds` / `set_poll_interval_seconds`，不得增删重排步骤、改动作、关掉 `requires_confirmation`）；parser（`set_config` 只改已有键，`id/version/kind/schema_ref/formats` 不可变，变更后必须过引擎配置模型）。
- 样例 `docs/contracts/examples/evolution/{improvement_proposal,evaluation_result}.yaml`；字段全表 `docs/contracts/interfaces.md` §19–§21。

### Proposal intake（`runtime/evolution/`）

- `runtime/evolution/proposals.py`：12 项固定顺序校验——schema → source_system → artifact_exists → base_revision_current → mutation_ops_whitelisted → mutation_applied（字典投影上原子应用 + 既有契约复验）→ safety_invariants → target_revision_recomputed → evidence_verifiable → risk_level_consistent → evaluation_requirements_known → persisted。
- 服务端权威：`target_revision` = 复验后模型的 `content_revision`（parser 为 `config_hash`），调用方提示不一致即拒；`risk_level` 以服务端推算为准（anchor 取被触碰锚点最高风险，workflow 取被触碰步骤有效风险，parser 为 R0），低报即拒；`base_revision` 过期即拒并返回 `current_revision`。
- 证据完整性：`evidence_bundle` 必须在 `workspace/bundles/` 可校验（复用 `verify_evidence_bundle`），`eval_case` 必须是站内 scenario_id；缺失 `EVIDENCE_MISSING`，篡改 `EVIDENCE_INVALID`。
- `runtime/evolution/store.py`：`workspace/evolution/proposals/<id>/{proposal,validation}.json` write-once；同 `proposal_id` 同内容幂等（`duplicate = true`），不同内容 `CONFLICT`，存储不可写 `UNAVAILABLE`；替代占位路径 `workspace/station/proposals/`。
- `runtime/evolution/mutations/`：op 应用与契约复验分离；anchor op 同时作用于顶层 `anchors` 与 `views[].anchors`（运行时按 views 取锚点，否则 revision 变了运行时读到的还是旧区域）；`runtime/evolution` 不导入任何 LLM 客户端、不访问网络、不碰设备（边界测试守护）。
- `submit_proposal` 就地升级（工具数仍 14，组标签 `evolution`）：形状 / 枚举错误 `INVALID_ARGUMENT` 不落盘；语义拒绝是 `ok: true` 的业务结果（`status: rejected` + `issues[]`）。

### 文档

- `docs/architecture/ai-native-station-overview.zh-CN.md`：三层职责与权威矩阵、硬约束 4/5（SA 不做 RSI Intelligence；Proposal 不等于生效）、拓扑图、接口表、§4.5 Proposal 契约、兼容表、排除项、术语表。
- `docs/PRD-station-intelligence.zh-CN.md`：定位、场景 C（识别与候选生成在 SD）、原则 1、进化页改为提案收件 + 校验结果 + Evaluation Result、§5.2 流程、指标、明确不做、SD 依赖。
- `docs/DEV-PRD-station-intelligence.zh-CN.md`：§2 代码结构（`runtime/evolution/` 取代 `rsi/`，删除 `operators/`）、§6 M3 重写为 M3-1…M3-10（契约与 intake ✅ v1.5.0）、M4 归 SD、附录 A.8/A.9/B/C/D.4、工作量。
- `docs/roadmap/station-rsi-milestones.zh-CN.md`：M3 目标 / 退出标准 / 任务重排、SD Proposal 外部依赖、M4 归 SD、风险项。
- `docs/contracts/interfaces.md` §13 / §14.6 / §16 / 新增 §19–§21；`docs/contracts/mcp-server.zh-CN.md` 版本、工具表、§6.2 提案协议、§9 安全边界、§11 兼容说明；`README.md` 边界声明；`ai/memory/repo/{milestones,glossary}.md` VER8 与术语。
- 守护：`tests/docs/test_docs_boundary_consistency.py`——7 份活文档不含旧措辞（「站端自己变好」「自动开始第一次进化」「LLM 提议 + 阈值网格」「rsi/operators」等）、含必需边界措辞、`src/smartaccess` 无 `rsi/` 目录、`runtime/evolution` 不导入 `ai_generator`。

### 验证

- 全仓库 `pytest`：532 passed / 0 failed（本任务新增 72 条：契约 22、intake 20、文档边界 26，`submit_proposal` 由 1 条占位测试改为 5 条；其余增量为并行进行中的桌面端改动，不属于本版）。
- `smartaccess-eval run --all`：7/7 通过（评测底座未受影响）。
- `ruff check` 对新增模块与测试全部通过（仓库既有 ruff 基线未变）。

### 已知限制

- Evaluation 引擎、scorecard、配对检验、Evaluation Case 固化与 split、审批 / Canary / 回滚、Anchor / Workflow 提案评测、进化页 UI、`get_evaluation_result` 工具均未实现（M3-3 起）；`EvaluationResult` 目前只有契约与样例。
- 真机基线与 M1-10 SD 联调仍待排期；`submit_proposal` 语义变更（`target_revision` 可选、`status` 改为 `candidate | rejected`、落盘路径迁移）无在线消费者。
- anchor op 只在归一化坐标上生效，`pixel` 按参考截图尺寸换算；`observe_region` 仍是 anchors 契约的前向兼容扩展字段。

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
