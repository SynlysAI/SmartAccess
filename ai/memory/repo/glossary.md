# Glossary Memory

- `scope`: SmartAccess 仓库统一术语和模块命名。
- `source_of_truth`: `docs/PRD.zh-CN.md`, `docs/architecture/system-overview.md`
- `last_reviewed`: 2026-12-01
- `related_contracts`: `anchors.yaml`, `workflow.yaml`, `platform_adapter.yaml`, `run_trace.jsonl`, `eval_case.yaml`

## 术语

- `SpecLabOS`: 实验管理平台，SmartAccess 的平台对接对象。
- `anchor profile`: 锚点集，描述窗口签名、动作区域、可选 OCR 观测区域和动作能力。
- `device_id`: 新建设备接入主键，采用 `体系-实验室-产品型号-设备编号` 四段格式，同时作为 `anchors.yaml.profile_id`。
- `workflow`: 实验工作流配置，描述线性步骤、锚点引用、动作和 OCR 预期。
- `input_mode`: `type` 步骤的输入模式，取值为 `free` 或 `incrementing`。
- `increment_rule`: 每个 `type + incrementing` 步骤独立保存的递增式输入规则，默认模式为 `{device_id}-{author}-{date}-{counter:03d}`，计数状态按 `workflow_id + sequence_key` 持久化。
- `platform adapter`: 平台适配配置，定义 API 地址和字段映射。
- `run trace`: 运行轨迹日志，记录每步动作、等待策略、OCR 事实、结果和产物。
- `run boundary`: 运行日志中的 START/END 边界，包含设备 ID、作者、工作流名称和 session。
- `runtime harness`: 运行时装配约束。
- `eval harness`: 回归评测约束。
- `instrument capability`: `instrument_capability.yaml`，描述一台仪器「能做什么」——动作（`kind` + `parameters`）、风险级、前置/后置、数据产物；与 `anchors.yaml` 同目录，`instrument_id` 等于 `profile_id`。
- `Unified MCP`: AI Agent 调用 SmartAccess 站端能力的唯一通道（Streamable-HTTP，loopback:7010，静态 Bearer token）。SA 是唯一 Server；任何 MCP 客户端 / Agent 均可接入，ScienceDiscovery 是 RSI Intelligence 侧的参考实现；没有坐标级工具。界面与工具描述统一说「AI Agent」，不写死产品名。
- `automation provider`: `SMARTACCESS_AUTOMATION_PROVIDER`，`real` 按平台分派（Windows → `Win32AutomationProvider`，Linux + DISPLAY → `X11AutomationProvider`），也可显式 `win32` / `x11`；缺依赖回退 `stub`。平台子类共用 `DesktopAutomationBase` 的锚点坐标语义；X11 画布为窗口客户区，仅支持 X11（含 XWayland），真实输入需 `xdotool`。
- `responses` / `chat-vision`: AI provider 的接口形态别名——`responses`（旧名 `codex`）走 OpenAI Responses API（`input_image`），`chat-vision`（旧名 `qwen`）走 Chat Completions（`image_url`）；其他值走纯文本 Chat Completions。
- `execution_grant`: SpecLabOS 签发的短时执行凭据（`HS256:<jwt>`），SmartAccess 按「签名 → 有效期 → 设备 → revision → 参数 → 作用域」验签。
- `prepare_run` / `execute_approved_workflow`: 两段式受控执行——先验签校验拿 `run_id`（不碰仪器），再复核后真跑拿 `session_id`。
- `run context`: `RunContext{mode, experiment_id, grant_id, revisions}`，随会话写入每条 trace；`shadow_dry_run` 不产生真实输入。
- `RSI Intelligence`: ScienceDiscovery 内负责分析、科研根因推理、候选生成、策略搜索与下一轮决策的部分。**SmartAccess 不实现**，内部不得出现提案生成器 / LLM 候选搜索。
- `Edge Evolution Runtime`: SmartAccess 内负责 Proposal 校验、确定性 mutation、Edge Evaluation、审批 / Canary / 回滚与确定性失败分类的运行时；内部命名用 `runtime/evolution/`，对外文档可说「RSI Proposal / RSI Evaluation」，但不得把 SmartAccess 描述为完整 RSI Engine。
- `Improvement Proposal`: ScienceDiscovery 向 SmartAccess 提交的结构化改进提案（`source_system = science_discovery`）：`base_revision` + 白名单 `mutation` + 可追溯 `evidence_refs` + `evaluation_requirements` + `risk_level`；`target_revision` 由 SmartAccess 服务端重算。落盘 `workspace/evolution/proposals/<id>/`。
- `Evaluation Result`: SmartAccess 对 candidate 的工程验证结论（指标对比、回归、安全门、`PASS | FAIL | INSUFFICIENT_EVIDENCE | REQUIRES_HUMAN_REVIEW`），返回 ScienceDiscovery 决定下一轮。
- `Evolution lifecycle`: `candidate → validated → approved → canary → active`，`rejected` 不可复活，`rolled_back` / `superseded` 终态；Candidate 不生效，Active 必经评测、批准与 Canary。
- `M-UI`: 站端智能可见化（v1.5.0）——把已有引擎落到桌面界面：不加导航页 / 标签页，落在顶栏、系统设置、设备接入与校准、运行监控、运行概览、数据资产页；不是 RSI Intelligence 的界面化。
- `AI 接管`: 桌面端对 Unified MCP 的管理入口（系统设置分组 + 顶栏状态点）：启停、loopback 地址 / 端口、token 轮换、最近工具调用元数据；状态 `running / stopped / error`，保存即生效。
- `MCP call log`: `station/mcp_calls.jsonl`，每次工具调用的元数据（tool / ok / error_code / trace_id / duration_ms）；不含参数、结果、token。
- `shadow_dry_run` / `空跑`: 复用编排器非 live 路径的运行模式：跳过执行器与人工确认，只做动作前校验与动作后观测（wait / OCR 仍真实读取界面）；trace `mode = shadow_dry_run`、动作步骤 `provider_mode = dry_run`。
- `Evaluation Case`（`rsi_case`）: SmartAccess 从失败运行固化、可重放的评测用例，供 Edge Evaluation 与 SD 的 RSI 循环共用；文件名沿用 `rsi_case`（对外术语）。
- `failure_class`: 确定性失败分类（`ui_drift` / `anchor_misplacement` / `observation_misread` / `timing` / `instrument_fault` / `permission_blocked` / `parse_error` / `unknown`）；只分类，不推理根因、不建议改进。`evidence_incomplete` 是 Evidence / Evaluation 层结论，不是步骤级类别。

## 命名要求

- 对外文档统一使用 `SmartAccess`。
- 平台对象统一使用 `SpecLabOS`。
- v2 对外契约统一使用 `anchor profile` / `anchors.yaml`，不再使用 `instrument profile` 作为主契约名称。
- 新建设备 ID 写法必须稳定为 `体系-实验室-产品型号-设备编号`，不要再用 `d1`、`device_01` 作为新建设备示例。
- 禁止同义词混用，例如把 `anchor profile` 写成多个无定义别名。
- 禁止在 SmartAccess 文档里写「站端自己变好」「自动开始进化」「SA 生成候选 / LLM 提议」；候选只能来自 ScienceDiscovery。内部目录用 `runtime/evolution/`，不再用 `rsi/`。
