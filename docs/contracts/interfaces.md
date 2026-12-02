# SmartAccess 关键契约与样例

## 1. 目的

本文统一定义 SmartAccess 运行时最重要的五类契约，并补充设备侧 FastAPI MVP 基线接口。v2 主模型收敛为“锚点 -> 工作流 -> 执行”：锚点是可操作区域，每个锚点最多绑定一个可选 OCR 观测区域；工作流只描述线性步骤；运行 trace 自动记录 OCR 事实和执行结果。

## 2. 计划评审结论

本次简化重构计划方向正确，建议按断代替换执行，而不是在 UI 上隐藏旧字段。需要落实的关键修正如下：

- 保留 `模板/平台` 为一级入口，它负责新简化 workflow 的发布、回拉和平台字段适配。
- 对外契约使用 `anchors.yaml` 作为锚点集配置。
- 工作流不再提供用户手工结果声明；平台需要结果时从 `run_trace.jsonl` 的步骤级 OCR 事实读取。
- 公开契约只保留锚点集、线性步骤、OCR 预期和 trace 事实四类概念。
- 运行器只保留动作执行后的 OCR 轮询或默认等待，视觉 provider 收敛为截图、裁剪、OCR 读取和文本匹配。
- UI 主导航改为四个一级页面：`锚点`、`工作流`、`模板/平台`、`执行`。

## 3. 契约列表

| 契约 | 作用 | 生产者 | 消费者 | 样例 |
| --- | --- | --- | --- | --- |
| `anchors.yaml` | 定义窗口签名、动作锚点和可选 OCR 观测区域 | 锚点页、接入工程师 | workflow service、orchestrator、executor、observer | [anchors.yaml](examples/anchors.yaml) |
| `workflow.yaml` | 定义线性执行步骤与模板身份 | AI workflow 设计器、人工编辑器、模板回拉 | workflow service、orchestrator、executor | [workflow.yaml](examples/workflow.yaml) |
| `platform_adapter.yaml` | 定义平台接口、模板同步接口和字段映射 | 平台适配配置器 | platform client、template service、sync service | [platform_adapter.yaml](examples/platform_adapter.yaml) |
| `run_trace.jsonl` | 定义步骤级事实运行轨迹 | run service、executor、observer | 执行页、审计、平台补传任务 | [run_trace.jsonl](examples/run_trace.jsonl) |
| `eval_case.yaml` | 定义回归评测场景 | QA/自动化工程师 | eval harness | [eval_case.yaml](examples/eval_case.yaml) |
| `instrument_capability.yaml` | 定义仪器能做什么：动作、参数、风险级、数据产物（M1） | 接入工程师 / AI 访谈草稿 | capability loader、MCP `validate_workflow` / `prepare_run` | [windows_calculator](examples/windows_calculator/instrument_capability.yaml) · [serial_debug_assistant_udp](examples/serial_debug_assistant_udp/instrument_capability.yaml) |
| `execution_grant` | SpecLabOS 签发的短时执行凭据（跨仓库，M1） | SpecLabOS（签发） | SmartAccess grant verifier、MCP `prepare_run` / `execute_approved_workflow` | 见 §15 |
| Unified MCP | ScienceDiscovery 调用站端能力的唯一通道（M1） | SmartAccess（Server） | ScienceDiscovery（Client） | [mcp-server.zh-CN.md](mcp-server.zh-CN.md) |
| `improvement_proposal.yaml` | ScienceDiscovery 提交的结构化改进提案（跨仓库，Edge Evolution Runtime，M3） | ScienceDiscovery（RSI Intelligence） | SmartAccess Proposal Intake、Edge Evaluation | [improvement_proposal.yaml](examples/evolution/improvement_proposal.yaml) |
| `evaluation_result.yaml` | SmartAccess 对 candidate 的工程验证结论（跨仓库，M3） | SmartAccess Edge Evaluation | ScienceDiscovery（决定下一轮改进） | [evaluation_result.yaml](examples/evolution/evaluation_result.yaml) |

能力示例补充：

- [serial_debug_assistant_udp](examples/serial_debug_assistant_udp/)：串口调试助手 UDP 服务打开、消息发送和日志 OCR。
- [windows_calculator](examples/windows_calculator/)：Windows 计算器 `12+34=46` 运算和结果 OCR。

## 4. `anchors.yaml`

### 4.1 用途

描述一个上位机窗口中的可执行锚点集合。锚点是动作入口，不是自由 ROI 库；每个锚点固定包含动作区域，可选包含一个动作后 OCR 观测区域。

新建设备接入时，`profile_id` 同时作为设备主键，必须使用 `体系-实验室-产品型号-设备编号` 四段格式，并用 ASCII `-` 分隔，例如 `氟基-2236实验室-元能极片电阻仪-01`。新建路径禁止 Windows 路径非法字符 `/\:*?"<>|` 和首尾空白；历史已存在的旧 `anchors.yaml` 仍允许加载。

### 4.2 顶层字段

| 字段 | 说明 |
| --- | --- |
| `profile_id` | 锚点集唯一标识，用于 workflow 的 `metadata.anchor_profile` 引用 |
| `window_signature` | 定位窗口所需的标题、进程、尺寸或截图基准信息 |
| `anchors` | 锚点数组，每个锚点可执行动作并可携带一个观测区域 |

### 4.3 Anchor 字段

| 字段 | 说明 |
| --- | --- |
| `id` | 锚点唯一标识 |
| `label` | 面向用户展示的名称 |
| `action_region` | 动作区域，必须同时保存 `pixel` 和 `normalized` 坐标 |
| `observe_region` | 可选 OCR 观测区域，同样保存 `pixel` 和 `normalized` 坐标 |
| `supported_actions` | 允许在该锚点执行的动作集合 |
| `default_wait_seconds` | 无 OCR 预期时的默认等待秒数 |
| `grounding.method` | 锚点定位方式：`sdk` / `uia` / `vision` / `ocr_normalized`，缺省 `ocr_normalized` |
| `grounding.confidence` | 定位置信度，`[0,1]` |
| `validation.count` | 该锚点在真实界面上通过验证的次数 |
| `validation.last_at` | 最近一次验证日期（ISO 日期字符串） |
| `validation.window_sizes` | 已验证过的窗口尺寸列表 |
| `risk_class` | 动作风险级：`R0` 只读 / `R1` 可逆 / `R2` 改变设备状态 / `R3` 物理危险；缺省 `R1` |
| `notes` | 可选说明，用于人工维护和交接 |

### 4.4 责任边界

- `anchors.yaml` 不保存运行结果、平台结果声明、视觉基准或识别阈值。
- `action_region` 用于点击和聚焦，`observe_region` 只用于动作后的 OCR 判断。
- 坐标必须同时保存像素坐标和归一化坐标；运行时优先按当前窗口尺寸用归一化坐标重映射。
- 一个锚点最多绑定一个观测区域，避免重新引入额外区域映射层。

## 5. `workflow.yaml`

### 5.1 用途

描述一次线性任务如何按锚点执行。工作流引用一个锚点集，步骤只包含动作、输入值、可选 OCR 预期和等待策略。

> **OCR 预期只属于 `action: ocr` 步骤。** v2 起，`click` / `type` / `hotkey` / `press_enter` 等动作步骤不再携带 `expected_text`；需要判断界面状态时，在动作步骤之后插入一个独立的 `ocr` 步骤。旧工作流里的 `wait_until` / `screenshot_check` 会在加载时原位迁移为 `ocr` 步骤。`ocr` 步骤引用的锚点必须配置 `observe_region`，否则标准化检查不通过。

### 5.2 核心字段

| 字段 | 说明 |
| --- | --- |
| `metadata.workflow_id` | 工作流实例或草稿标识 |
| `metadata.anchor_profile` | 引用的 `anchors.yaml` 锚点集 ID |
| `metadata.author` | 工作流作者或发布来源 |
| `metadata.lifecycle_state` | 生命周期状态，如 `Draft`、`Standardized`、`Published` |
| `metadata.template_id` | 可选，发布态模板标识 |
| `metadata.template_version` | 可选，发布态模板版本 |
| `metadata.revision` | 可选，`workflow.yaml` 规范化内容哈希（`sha256:...`） |
| `metadata.experiment_id` | 可选，绑定到的实验 ID（sample × protocol × parameters） |
| `metadata.failure_policy` | 可选，失败恢复策略引用 |
| `steps` | 线性步骤数组 |
| `steps[].id` | 步骤唯一标识 |
| `steps[].anchor_id` | 目标锚点 ID |
| `steps[].action` | `click`、`double_click`、`type`、`hotkey`、`press_enter` 之一 |
| `steps[].value` | 可选输入值，例如文本或快捷键 |
| `steps[].input_mode` | 可选，`free` 或 `incrementing`，默认 `free`；仅 `type` 步骤启用 |
| `steps[].increment_rule` | `incrementing` 输入的持久化递增规则；每个 `type + incrementing` 步骤独立保存一份规则 |
| `steps[].increment_rule.pattern` | 默认 `{device_id}-{author}-{date}-{counter:03d}`；桌面端在该行“值”列的“配置”按钮中编辑 |
| `steps[].increment_rule.start` | 默认 `1` |
| `steps[].increment_rule.width` | 默认 `3`，用于默认模板中的计数宽度说明 |
| `steps[].increment_rule.sequence_key` | 默认 `default`；同一 workflow 内相同变量名复用同一个持久化计数 |
| `steps[].increment_rule.date_format` | 默认 `%Y%m%d`，用于渲染 `{date}` |
| `steps[].increment_rule.min_value` | 可选循环下限；为空时使用 `start` |
| `steps[].increment_rule.max_value` | 可选循环上限 |
| `steps[].increment_rule.cycle` | 默认 `false`；为 `true` 时达到 `max_value` 后回到 `min_value/start` |
| `steps[].expected_text` | 可选 OCR 预期文本；非空时运行器轮询该锚点 `observe_region` |
| `steps[].match_mode` | `contains`、`equals`、`regex`、`not_empty` 或 `none` |
| `steps[].timeout_seconds` | 可选 OCR 轮询超时秒数 |
| `steps[].wait_seconds` | 可选固定等待秒数；仅在无 OCR 预期时使用 |
| `steps[].requires_confirmation` | 可选，高风险步骤执行前需人工确认 |

### 5.3 校验规则

- `metadata.anchor_profile` 必须能找到对应锚点集。
- `steps` 不得为空，v2 只支持线性顺序执行。
- 每个 `anchor_id` 必须存在于锚点集。
- `action` 必须包含在该锚点的 `supported_actions` 内。
- 当 `expected_text` 非空或 `match_mode == not_empty` 时，目标锚点必须有 `observe_region`。
- `match_mode == none` 表示不进行 OCR 判断，按 `step.wait_seconds -> anchor.default_wait_seconds -> app default 2.0s` 等待。

### 5.4 责任边界

- workflow 不声明运行结果字段；OCR 事实由运行器自动写入 `run_trace.jsonl`。
- workflow 不声明复杂判断树、流程控制或多模式识别。
- `incrementing` 输入在运行时解析为真实 `value`，不回写原始 workflow；计数器状态持久化到 `workspace/state/increment_counters.yaml`。
- 同一次 run session 内相同 `sequence_key` 只生成一次值并复用；只有 workflow 成功完成后才推进下次值，失败、取消、阻塞不消耗编号。
- 递增模板不是全局配置；UI 保存时必须保留每行已加载或已编辑的 `increment_rule`，不能重置为默认模板或当前计数。
- 平台若仍需要旧字段名，由平台适配器映射，不污染主契约。

## 6. `platform_adapter.yaml`

### 6.1 用途

定义 SmartAccess 与 SpecLabOS 的接口地址、认证方式、任务/模板/状态映射和重试策略。

### 6.2 核心字段

| 字段 | 说明 |
| --- | --- |
| `base_url` | 平台 API 基地址 |
| `auth` | 认证模式和密钥引用方式 |
| `endpoint_map.health` | 健康检查接口 |
| `endpoint_map.fetch_task` | 平台任务拉取接口 |
| `endpoint_map.fetch_template` | 平台模板拉取接口 |
| `endpoint_map.publish_template` | 标准模板发布接口 |
| `endpoint_map.delete_template` | 模板版本删除接口 |
| `endpoint_map.upload_status` | 运行状态上传接口 |
| `endpoint_map.upload_logs` | 运行日志上传接口 |
| `endpoint_map.upload_trace` | 运行 trace 或步骤事实上传接口 |
| `field_map` | 本地字段到平台字段的映射 |
| `retry_policy` | 接口失败后的重试和补传规则 |

### 6.3 责任边界

- 平台适配器可以把本地 `anchor_profile` 映射为平台旧字段名，但映射只能存在于适配层。
- 平台结果上传从 `run_trace.jsonl` 提取步骤 OCR 事实。
- `fetch_task` 返回任务上下文和模板引用；`fetch_template` 根据模板 ID 与版本返回 workflow 内容，二者职责必须分离。

## 7. 设备侧 FastAPI MVP 基线接口

| 端点 | 方法 | 作用 |
| --- | --- | --- |
| `/health` | `GET` | 服务健康检查与联通性确认 |
| `/api/v1/experiment/trigger` | `POST` | 提交 `experiment_plan`，生成本地执行上下文，返回 `request_id` |
| `/api/v1/experiment/execute` | `POST` | 基于最近一次成功生成的上下文发起执行 |
| `/api/v1/experiment/status` | `GET` | 查询当前执行状态、当前步骤、最近触发时间和最新请求标识 |

调用顺序与失败语义保持不变：`execute` 必须建立在成功 `trigger` 之后；`status` 是只读轮询接口；生成失败、模板解析失败和执行失败必须写入运行轨迹。

## 8. `run_trace.jsonl`

### 8.1 用途

定义一次运行过程中按时间顺序记录的步骤级事实。它是用户、平台和审计系统读取运行结果的主来源。

### 8.2 核心字段

| 字段 | 说明 |
| --- | --- |
| `timestamp` | 事件时间 |
| `session_id` | 会话唯一标识 |
| `workflow_id` | 工作流标识 |
| `step_id` | 工作流步骤标识 |
| `anchor_id` | 执行锚点 ID |
| `action` | 动作类型与输入摘要 |
| `wait_strategy` | `ocr_poll` 或 `fixed_wait`，包含超时/等待秒数 |
| `expected_text` | 预期 OCR 文本，可为空 |
| `actual_text` | 实际 OCR 文本，可为空 |
| `match_mode` | 文本匹配方式 |
| `matched` | OCR 是否命中；无 OCR 判断时可为 `null` |
| `attempts` | OCR 轮询次数或执行尝试次数 |
| `elapsed_seconds` | 步骤实际耗时 |
| `screenshot_path` | 最新截图或裁剪图路径 |
| `status` | `success`、`timeout`、`failed`、`cancelled` 等 |
| `error` | 可选错误类型、消息和详情 |
| `provider_mode` | 提供者模式，用于审计真实链路或测试 stub |
| `case_id` | 可选，评测用例（Evaluation Case，`rsi_case`）ID；普通运行为空 |
| `experiment_id` | 可选，实验 ID |
| `revisions.anchors` | 可选，产出该记录的 `anchors.yaml` 内容哈希 |
| `revisions.workflow` | 可选，`workflow.yaml` 内容哈希 |
| `revisions.parser` | 可选，解析器版本标识（如 `eis.csv@1.2.0`） |
| `failure_class` | 可选，失败归因：`ui_drift` / `anchor_misplacement` / `observation_misread` / `timing` / `instrument_fault` / `permission_blocked` / `parse_error` / `unknown`；成功与主动取消为空 |
| `failure_confidence` | 可选（v1.5.0），归因那一刻的置信度 `high` / `medium` / `low`；旧记录为空，UI 标为「旧记录」而不是重新推断 |
| `failure_reason` | 可选（v1.5.0），归因理由原文 |
| `failure_evidence` | 可选（v1.5.0），归因依据：`status` / `error_type` / `incident_type` / `matched` / `attempts` / `actual_text_present` / `ocr_confidence` / `timeout_seconds` / `precheck_passed` |
| `evidence_bundle` | 可选，证据包哈希 |
| `mode` | 可选，`live` / `shadow_replay` / `shadow_dry_run`；旧记录缺省按 `live` 解释 |
| `grant_id` | 可选，授权本次执行的 `execution_grant.grant_id`；UI 发起的运行为空 |

### 8.3 责任边界

- `run_trace.jsonl` 采用 JSONL，方便流式写入和平台补传。
- OCR 结果自动进入 trace。
- 递增式输入写入 trace 时，`action.value` 必须是运行时解析后的真实输入值。
- 与模板相关的事件应能标识 `template_id`、`template_version` 和来源。

## 9. `eval_case.yaml`

### 9.1 用途

定义回归评测中的单个场景，包括输入、预期事件和通过标准。

### 9.2 核心字段

| 字段 | 说明 |
| --- | --- |
| `scenario` | 场景标识与目标 |
| `inputs` | 所需 workflow、anchors、平台配置、截图或模拟数据 |
| `expected_events` | 期望发生的动作、OCR 事实、等待策略或回传 |
| `pass_criteria` | 通过条件 |
| `fixtures` | 附件、模拟服务或基线 trace |
| `inputs.ocr_script` | 可选，`{anchor_id: 文本}`；评测离线真跑工作流时按锚点返回 OCR 结果 |

### 9.3 责任边界

- eval case 只定义场景和标准，不直接承载实现代码。
- 契约测试应覆盖新 `anchors.yaml`、新 `workflow.yaml` 和新 `run_trace.jsonl` 的加载与 round-trip。
- 当前 harness 包含七个关键场景，新增能力示例必须同时提供 `anchors.yaml`、`workflow.yaml`、eval case 和标准化测试。
- 已下线契约的兼容测试应随断代重构删除或重写。

## 10. 建议实现原则

- 字段命名以稳定、可读和贴近用户工作流为优先。
- 公开契约只保留锚点、线性步骤、OCR 判断和 trace 事实四类概念。
- 任何新增字段都应补充文档和样例，并同步 PRD、SPEC、README、AI memory/skill 和 demo 资产。
- 模板中心语义优先于临时运行态语义，避免把执行态字段反向滥用为模板标识。

## 11. 内容哈希与 revision

`anchors.yaml` 与 `workflow.yaml` 使用内容哈希作为稳定版本标识，格式为 `sha256:<64 位十六进制>`。

**哈希的是规范化后的语义内容，不是文件字节**：

| 变化 | revision 是否改变 |
| --- | --- |
| 键顺序、缩进、注释、空行 | 否 |
| 显式 `null` 与字段缺省 | 否 |
| 字段值、步骤顺序、锚点几何 | 是 |
| 新增字段 | 是 |

**不参与哈希的字段**：

| 契约 | 排除键 | 原因 |
| --- | --- | --- |
| `anchors.yaml` | `validation` | 验证次数/时间属于证据，不属于配置本身；否则每次校准都会改变 revision |
| `workflow.yaml` | `metadata.revision` | 自引用；写入后重算必须得到同一结果 |

**实现**：

- `smartaccess.shared.contracts.compute_revision(payload, domain=None, exclude_keys=())`
- `AnchorsContract.content_revision` / `WorkflowContract.content_revision`：带命名空间的便捷属性。
- `is_revision(value)`：校验字符串形状。

`run_trace.jsonl` 的 `revisions.anchors` / `revisions.workflow` 应写入上述 `content_revision`，用于把一次运行与产出它的配置版本绑定。

## 12. Evidence Bundle

一次运行的全部证据打成内容寻址目录，供 ScienceDiscovery 与 SpecLabOS 取证：

```text
<workspace>/bundles/<bundle_hash>/
├── manifest.json
├── trace.jsonl
├── screenshots/*.png
├── ocr/*.json
└── derived/*.json
```

### 12.1 manifest 字段

| 字段 | 说明 |
| --- | --- |
| `schema_version` | 清单版本，当前 `1` |
| `bundle_hash` | 自描述哈希，`sha256:<64 hex>` |
| `session_id` | 运行会话 ID |
| `created_at` | 打包时间（ISO 8601，**不参与哈希**） |
| `mode` | `live` / `shadow_replay` / `shadow_dry_run` |
| `revisions` | `{anchors, workflow, parser}` 三处内容哈希 |
| `trace` | `{path, records, sha256, bytes}` |
| `files` | 文件清单：`{path, kind, sha256, bytes}` |
| `stats` | `{file_count, total_bytes}`（派生，**不参与哈希**） |

### 12.2 哈希规则

`bundle_hash = compute_revision(manifest 核心投影, domain="evidence_bundle")`

核心投影只包含 `schema_version` / `session_id` / `mode` / `revisions` / `trace` / `files`。
改 JSON 缩进不改变哈希，改任何一个字节都会。

### 12.3 约束

- artifact 键必须是**规范的相对路径**：禁止绝对路径、`..`、反斜杠、`./` 前缀。
- `manifest.json` 与 `trace.jsonl` 是保留名。
- 打包只复制，不修改工作区原始产物。
- 校验是严格的：清单外的文件、缺失文件、摘要不符都算失败。

### 12.4 接口

- `pack_evidence_bundle(session_id, trace, artifacts, revisions=None, mode=None, output_dir)` → `EvidenceBundle`
- `verify_evidence_bundle(bundle_dir)` → `BundleVerification`
- `collect_session_artifacts(workspace_dir, session_id)` → `dict[str, bytes]`
- `read_bundle_manifest(bundle_dir)` → `dict`

## 13. Eval Baseline

基线是 Edge Evaluation 的参照系（同时服务 SD 的 RSI 循环与 SA 的 candidate 评测），按设备分组，落在 `workspace/rsi/baseline/<instrument_id>/baseline.json`（路径沿用，`rsi` 为对外术语）。

```json
{
  "schema_version": 1,
  "kind": "eval_baseline",
  "instrument_id": "通用-演示环境-Windows计算器-01",
  "created_at": "2026-11-30T03:47:04.396251+00:00",
  "repeat": 5,
  "revisions": {"anchors": "sha256:...", "workflow": "sha256:..."},
  "cases": {
    "windows_calculator_ocr": {
      "scenario_id": "windows_calculator_ocr",
      "iterations": 5,
      "pass_rate": 1.0,
      "metrics": {
        "trace_records": {"mean": 7.0, "stdev": 0.0, "min": 7.0, "max": 7.0, "cv": 0.0},
        "duration_seconds": {"mean": 4.0286, "stdev": 0.005128, "cv": 0.001273}
      }
    }
  },
  "stable": true
}
```

**稳定性判定**：`pass_rate == 1.0` 且所有非噪声指标的变异系数 `cv <= 0.05`。
`duration_seconds` 是墙钟时间，天然有噪声，不参与判定。

**分组规则**：一个 case 属于哪台设备由 `inputs.anchors` 的 `profile_id` 决定；跨设备的 case 不会写进同一份基线。

## 14. `instrument_capability.yaml`

### 14.1 用途

回答四个问题：这台仪器是什么、能做哪些动作、每个动作接受什么参数、会产生什么数据。
它是 ScienceDiscovery 规划实验时唯一可信的设备视图，也是 `validate_workflow` / `prepare_run` 的校验依据。
与 `anchors.yaml` 同目录：`<workspace>/anchors/<instrument_id>/instrument_capability.yaml`。

### 14.2 顶层字段

| 字段 | 说明 |
| --- | --- |
| `schema_version` | 当前 `1` |
| `instrument_id` | 必须等于同目录 `anchors.yaml.profile_id` |
| `display_name` | 可选展示名 |
| `lifecycle` | `active`（缺省；可用于 `prepare_run`）/ `draft`（AI 访谈草稿，人工确认后落盘，**`prepare_run` 拒绝**）/ `deprecated`（只读留档）。缺省 `active` 是为了兼容字段出现前手写的文件 |
| `revision` | **加载器计算并回填**，不手填；手填了过期值会在加载时被拒绝 |
| `instrument` | `vendor` / `model` / `software{name,version}` / `window_signature_ref`（`anchors.yaml#window_signature` 或 `anchors.yaml#views.<view_id>`） |
| `grounding` | `preferred` / `available`，取值同锚点 `grounding.method` |
| `actions[]` | 见 14.3 |
| `data_products[]` | `id` / `format` / `produced_by`（必须是已声明动作）/ `parser` / `schema_ref` |
| `constraints[]` | `id` / `rule` / `on_violation: block \| warn` |
| `safety.excluded_actions` | 明确不做的动作 ID；不得同时出现在 `actions[]` |

### 14.3 Action 字段

| 字段 | 说明 |
| --- | --- |
| `id` | 动作 ID，文件内唯一 |
| `kind` | `parameter`（对应 `type` 步骤）/ `command`（点击、按键）/ `query`（对应 `ocr` 步骤） |
| `anchor_id` | 必须是 `anchors.yaml` 中存在的锚点 |
| `risk_class` | `R0`–`R3`，缺省 `R1`；**`R3` 不得出现**（加载即拒绝） |
| `reversible` | 是否可逆 |
| `requires_confirmation` | 为 `true` 时，绑定该动作的工作流步骤也必须声明 `requires_confirmation: true` |
| `parameters[]` | `name` / `type: number\|string\|boolean\|choice` / `unit` / `range[min,max]`（仅 number）/ `allowed_values`（choice 必填）/ `required` / `default` |
| `preconditions[]` / `postconditions[]` | 对锚点状态/文本的期望，`anchor_id` 必须存在 |
| `evidence` | `validated_runs` / `last_validated_at`，**证据，不参与哈希** |

### 14.4 校验规则

加载过三道关，任一失败抛 `CapabilityError` 并一次列出全部问题：

1. 契约形状：字段、类型、ID 唯一、参数形状与类型一致（number 用 range、choice 用 allowed_values）。
2. 引用闭合：动作 / 前置 / 后置引用的锚点存在；`data_products.produced_by` 是已声明动作；`window_signature_ref` 可解析。
3. 自主集边界：无 R3；`excluded_actions` 与 `actions` 不相交。

`revision = compute_revision(capability, domain="capability", exclude_keys={"revision", "evidence"})`。
工作流校验（`validate_workflow_against_capability`）：每个非 wait 步骤必须映射到一个已暴露动作（按 `anchor_id` + `kind`），R3 拒绝，`requires_confirmation` 必须对齐，`type` 步骤字面值必须在参数范围内（`{input}` 占位符留给 `prepare_run`）。

### 14.5 责任边界

- 能力描述只描述「允许做什么」，不描述「怎么做」；坐标仍在 `anchors.yaml`。
- 仪器差异只体现在实例数据里；契约层只有 `kind + parameters` 一种动作描述。
- 接口：`smartaccess.station.capability.{load_capability, validate_capability, check_parameters, validate_workflow_against_capability, CapabilityStore}`。

### 14.6 AI 能力访谈（M1-8 引擎）

能力描述的第一份草稿不靠手写：`scan_instrument` 扫描已校准的 `anchors.yaml` + 活窗口（整窗截图、每锚点动作区裁剪、观测区 OCR、可选 UIA 控件提示），交给多模态生成器产出原始 JSON，`normalize_capability_draft` 归一化为逐条带置信度与依据的 `CapabilityDraft`，`apply_decisions` 按 `accept / modify / reject / exclude` 生成 `lifecycle: draft` 的契约，`save_capability` 校验并落盘；`activate_capability` 在人工跑通回归后转为 `active`。

硬编码的安全夹紧（不交给模型）：永不生成 R3；动作风险级不低于锚点风险级；R2 必须 `requires_confirmation`；只引用扫描到的锚点且一个锚点最多一个动作；修改后的动作若违反上述规则直接拒绝而不是静默修正；任一候选动作未处理则不能保存。

门面入口：`RuntimeFacade.scan_instrument_capability / draft_capability / save_capability_draft / activate_capability`；生成器需提供 `draft_capability_profile(prompt, context) -> dict`。UI 向导随 UI 里程碑接入。

**边界**：访谈属于「仪器能力发现 + 人工确认」，是 Capability & Evidence 的一部分，**不是 RSI Intelligence**：模型只产草稿，不产提案；
草稿必须逐条人工确认才能成为 `draft`，`draft` 不能执行；访谈产物不进入 §19 的 Proposal → Evaluation 回路。

## 15. `execution_grant`

### 15.1 用途

每次真实执行前必须持有的短时凭据，回答：谁批准、对哪台设备、用哪个 workflow revision、参数允许什么范围。
SpecLabOS 签发，SmartAccess 验签；ScienceDiscovery 原样透传给 `prepare_run`。

### 15.2 字段

```json
{
  "grant_id": "grant_20261130_0007",
  "subject": "user:zhangsan",
  "instrument_id": "氟基-2236实验室-元能极片电阻仪-01",
  "workflow_revision": "sha256:4a11...",
  "parameters": { "value": { "min": 0.0, "max": 5.0 }, "set_voltage.value": {"min": 0.0, "max": 3.0} },
  "scope": ["execute"],
  "issued_at": "2026-11-30T09:12:00+08:00",
  "expires_at": "2026-11-30T11:12:00+08:00",
  "approver": "user:lisi",
  "signature": "HS256:<jwt>"
}
```

| 字段 | 说明 |
| --- | --- |
| `workflow_revision` | 必须是 `sha256:<64 hex>`，且等于被执行工作流的 `content_revision` |
| `parameters` | 键为裸参数名（对该名字的所有参数生效）或 `"<step_id>.<name>"`（只约束该步骤）；值为 `{min, max, allowed[]}`。**只管范围，不管类型**（类型由 capability 负责） |
| `scope` | 非空；执行需要包含 `execute` |
| `issued_at` / `expires_at` | ISO 8601；无时区按 UTC 解释；`expires_at` 必须晚于 `issued_at` |
| `signature` | `HS256:` + JWT，claims 为上述字段投影（含 `iat`/`exp` 取整到秒），密钥 `SMARTACCESS_GRANT_SECRET` |

### 15.3 验签顺序

**签名 → 有效期 → 设备 → revision → 参数 → 作用域**。任一失败返回 `PERMISSION_DENIED`，`details.step` 指出卡在哪一步，且不产生部分执行。
签名步骤同时校验「凭据字段 == 被签名的 claims」，防止签完再改字段。
未配置 `SMARTACCESS_GRANT_SECRET` 时，`prepare_run` / `execute_approved_workflow` 一律 `PERMISSION_DENIED`。

### 15.4 责任边界

- SpecLabOS 负责签发与密钥分发；SmartAccess 只验不签（`issue_grant` 仅供本地开发与测试）。
- 接口：`smartaccess.station.grant.{issue_grant, verify_grant}`。

## 16. Unified MCP Server

### 16.1 用途

ScienceDiscovery 调用站端能力的唯一通道。SmartAccess 是唯一 MCP Server，SD 是唯一 MCP Client；
SA → SD 的反向通知走 SD 的 REST/webhook，不走 MCP。完整接入说明见 [mcp-server.zh-CN.md](mcp-server.zh-CN.md)。

### 16.2 端点

| 项 | 值 |
| --- | --- |
| 传输 | Streamable-HTTP（stateless，JSON 响应） |
| 地址 | `http://127.0.0.1:7010/mcp`；仅 loopback，非 loopback 拒绝启动 |
| 健康检查 | `GET /healthz`，不需要 token |
| 鉴权 | `Authorization: Bearer <token>`；token 来自 `SMARTACCESS_MCP_TOKEN` 或 `<workspace>/station/mcp_token`（0600） |
| 开关 | `SMARTACCESS_MCP_ENABLED`，默认 `false`；关闭时零开销 |
| 依赖 | `smartaccess[mcp]`；缺失时 warning 并跳过 |
| 桌面管理（v1.5.0） | 「系统设置 → AI 接管」可启停 / 改地址端口 / 轮换 token，保存即生效；状态 `running` / `stopped` / `error` + `reason`，端口冲突进入 `error` 并可改配置恢复 |
| 调用记录（v1.5.0） | 每次工具调用写一条元数据到 `<workspace>/station/mcp_calls.jsonl`（`tool / ok / error_code / trace_id / duration_ms / timestamp`，5 MB 轮转）；不含参数、结果、token |

### 16.3 统一响应

```json
{ "ok": true,  "data": {}, "trace_id": "mcp_01J..." }
{ "ok": false, "error": { "code": "NOT_FOUND", "message": "...", "details": {} }, "trace_id": "mcp_01J..." }
```

错误码：`UNAUTHORIZED` / `INVALID_ARGUMENT` / `NOT_FOUND` / `PRECONDITION_FAILED` / `PERMISSION_DENIED` / `CONFLICT` / `UNAVAILABLE` / `INTERNAL`。
业务错误不置 MCP `isError`，SD 只认 `ok`。

### 16.4 工具面（14）

| 组 | 工具 | 副作用 |
| --- | --- | --- |
| instrument | `list_instruments` / `get_instrument_capabilities` / `get_instrument_state` / `capture_screen` / `resolve_anchor` | read-only |
| workflow | `validate_workflow` | read-only |
| workflow | `prepare_run` | 写内存（run_id），不碰仪器 |
| workflow | `execute_approved_workflow` / `cancel_run` | **destructive** |
| data | `list_data_assets` | read-only |
| data | `parse_data_asset` | 写：自动入库未入账的运行产物 → 解析 → QC → 落盘 → 回写 manifest；没有 parser 处理该格式时 `UNAVAILABLE` |
| evidence | `get_run_trace` / `get_evidence_bundle` | read-only |
| evolution | `submit_proposal` | 写：校验 Improvement Proposal（§19）并落盘为 `candidate` / `rejected`；不改变任何产物 |

**工具面不存在坐标级操作。** `prepare_run` 顺序：grant 契约 → 工作流契约 → 锚点/能力校验 → 参数绑定与范围 → grant 验签 → 仪器忙检查 → 窗口/锚点预检。
`execute_approved_workflow` 顺序：run 存在 → 未执行过 → grant 未过期 → anchors/capability revision 未变 → grant 再验签 → 仪器未占用 → 加锁 → `start_run(trigger_source="mcp")`。
能力描述 `lifecycle` 不是 `active`（`draft` / `deprecated`）时：`validate_workflow` 照常校验但在 `warnings` 里提示，`prepare_run` 直接 `PRECONDITION_FAILED`（`details.capability_lifecycle`），`execute` 复核时同样拒绝。

### 16.5 运行上下文

`prepare_run` / `execute` 产生的会话携带 `RunContext{mode, experiment_id, case_id, grant_id, revisions}`，orchestrator 把它写进每条 trace：
`mode`（`live` / `shadow_dry_run`）、`experiment_id`（取 `workflow.metadata.experiment_id`）、`grant_id`、`revisions{anchors, workflow}`。
非 `live` 模式**一律不产生真实输入**：跳过人工确认栅栏与执行器，只做动作前校验与动作后观测，trace 的 `provider_mode = dry_run`。

### 16.6 责任边界

- SD 负责理解、编排、分析、根因推理、候选生成与策略搜索（RSI Intelligence）；SA 负责确定性执行、安全校验、事实记录、Proposal 校验、Edge Evaluation 与发布生命周期（Edge Evolution Runtime）。
- 任何真实执行都必须有有效 grant；R3 永不进入自主集；R2 由桌面端人工确认把关。
- SA 不生成提案、不调用模型做决策；`submit_proposal` 只校验与落盘，`candidate` 不等于生效（§21）。
- 接口：`smartaccess.station.mcp_server.{mcp_preflight, start_mcp_server, build_mcp_app, register_tools, McpServerHandle}`、`smartaccess.station.mcp_tools.StationToolset`、`smartaccess.station.mcp_call_log.McpCallLog`、`smartaccess.station.run_lock.InstrumentRunLock`；桌面侧由 `RuntimeFacade.{start_mcp_server, mcp_status, apply_mcp_settings, regenerate_mcp_token, mcp_recent_calls}` 管理。

---

## 17. `data_asset_manifest.yaml`

### 17.1 用途

数据智能层的账本：一份原始文件 + 它从哪来 + 用哪些 parser 版本解析出了什么。
原始字节靠内容哈希在原始库里寻址，解析结果靠 `(parser, config_hash)` 寻址，
科学解释再靠 manifest 回到原始字节。ScienceDiscovery 的 Artifact / Provenance 从这里映射字段，
**不改 SD 的模型**。

### 17.2 存储布局

```text
<workspace>/data_assets/
├── sha256/<ab>/<digest>                      # 原始对象，写后只读（M2-1）
├── manifests/<asset_id>.yaml                 # 本契约（M2-2）
├── derived/<asset_id>/<parser_id>/<version>/<config_hash>/
│   ├── output.json                           # 解析输出（M2-3）
│   └── qc.json                               # QC 报告（M2-4）
└── schemas/<name>.json                       # parser 输出的 JSON Schema，$id = data://schemas/<name>.json
<workspace>/parsers/<parser_id>/<version>/parser.yaml   # 安装到工作区的 parser 版本，写后只读
```

### 17.3 字段

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `schema_version` | int | ✓ | `1` |
| `asset_id` | string | ✓ | `asset_` + 16 hex：运行产物确定性 ID = `sha256("<session_id>/<relative_path>")[:16]`；或 `asset_` + 26 位 ULID（外部文件） |
| `instrument_id` | string | ✓ | 产出该文件的仪器；入库时必填，缺了拒绝入库 |
| `sample_id` / `experiment_id` / `run_session_id` | string | ✗ | 样品 / 实验 / 运行会话 |
| `data_product` | string | ✗ | 对应 `instrument_capability.yaml` 的 `data_products[].id` |
| `format` | string | ✓ | 扩展名小写（`csv` / `txt` / `spc` / `png`…），是 parser 选择的键；无扩展名为 `bin` |
| `raw` | object | ✓ | `path`（`data_assets/sha256/<ab>/<digest>`，契约校验必须以 `sha256` 结尾）、`sha256`、`bytes`、`original_name`、`acquired_at`（带时区，缺省取文件 mtime） |
| `source` | object | ✗ | 入库前的位置与上下文：`path`、`run_session_id`、`relative_path`、`workflow_id`、`experiment_id`；采集监听器自动入库的资产另有 `collector_id`、`watcher_name`、`data_type`（SmartDataHub 分类） |
| `ingested_at` | datetime | ✓ | 入库时间，带时区 |
| `derived` | list[object] | ✗ | 解析记录，`(parser, config_hash)` 唯一 |
| `derived[].parser` | string | ✓ | `<id>@<semver>`，如 `spectrum.csv@1.0.0` |
| `derived[].config_hash` / `output_hash` | string | ✓ | `sha256:<64 hex>` |
| `derived[].schema_ref` | string | ✓ | `data://schemas/spectrum.v1.json` |
| `derived[].qc` | object | ✓ | `{status: pass\|warn\|fail, warnings[], failures[]}` |
| `derived[].output_path` | string | ✓ | 相对工作区的 `output.json` 路径 |
| `derived[].parsed_at` | datetime | ✓ | 带时区 |

### 17.4 哈希规则

- `raw.sha256` = 原始字节的 sha256；对象路径由它决定；每次读取都重算比对，改过的文件读不出来。
- `config_hash` = `compute_revision(config, domain="parser_config")`，与键序、空白无关。
- `output_hash` = `compute_revision(output, domain="data_output")`；`output` 含 `parser` 与 `config_hash`、不含时间，
  所以同一 `(raw, parser, config)` 永远得到同一 `output_hash`，与机器、路径、时间无关。
- 同 `asset_id` 同内容 → 幂等（`created=false`）；同 `asset_id` 不同内容 → `asset_conflict`，拒绝覆盖。
- 采集监听器自动入库的资产：`asset_id = sha256("collected:<collector_id>/<watcher_name>/<relative_path>@<file_hash>")[:16]`——
  同路径同内容重复扫描幂等，内容变了才是新资产、旧资产原样保留。

### 17.5 parser 版本（`parser.yaml`）

| 字段 | 说明 |
| --- | --- |
| `schema_version` | `1` |
| `id` | 小写格式键（`spectrum.csv`），**不是仪器名**；仪器只是 manifest 元数据 |
| `version` | semver |
| `kind` | 引擎：`spectrum_csv`（通用两列光谱 CSV） |
| `formats` | 可处理的扩展名列表 |
| `schema_ref` | `data://schemas/<name>.json`，必须与引擎一致 |
| `config` | 引擎参数：`delimiter` / `encoding` / `comment_prefix` / `has_header` / `header_line` / `x_column` / `y_column` / `x_unit` / `y_unit` / `decimal` / `peaks{enabled,min_prominence,min_height,max_peaks}` / `qc{min_points,y_range,x_monotonic,require_peaks}` |

校验：`id` / `version` / `formats` 形状；`kind` 必须有引擎；`config` 必须过引擎配置模型；`schema_ref` 必须匹配引擎。
parser 是**声明式**的——引擎是代码，工作区里不加载可执行内容；这样 parser 版本才能像其他软件产物一样被哈希、离线评测与回滚（M3-5 Parser 提案评测）。

安装：`<workspace>/parsers/<id>/<version>/parser.yaml`，写后只读；同版本不同配置 → `version_exists`（升版本，不改旧版本）。
内置版本（`spectrum.csv@1.0.0`）在代码里，与 `docs/contracts/examples/parsers/spectrum.csv/1.0.0/parser.yaml` 同步。

**选择顺序**：显式 `parser_id` / `version` → 能力描述 `data_products[].parser`（按 `data_product` id 或 `format` 匹配）→ 按扩展名匹配唯一的格式 id；
多个 id 都支持该扩展名 → `ambiguous_parser`，要求显式指定。

### 17.6 QC 闸门

两层：**结构**（输出必须过引擎输出模型——pydantic 定义、以 JSON Schema 发布；不过直接 `fail`）→ **业务规则**（引擎声明：
`finite_values` / `min_points` / `y_range` / `x_monotonic` / `peaks`，每条有自己的严重级 `pass|warn|fail`）。

QC **不阻塞入库**：解析失败或 QC `fail` 的资产仍在账本里，结论写在 `derived[].qc`。
解析硬错误（缺列 / 非数值 / 空数据集 / 编码错）不写 `derived`，MCP 返回 `PRECONDITION_FAILED`，`details.reason` 给出原因。

### 17.7 manifest → ScienceDiscovery Artifact / Provenance

| SA 字段 | SD 侧 |
| --- | --- |
| `asset_id` | Artifact 的站端引用（`station_asset_id`） |
| `raw.sha256` | Provenance 的 `content_hash` |
| `raw.original_name` + `format` | Artifact 的名称 / 媒体类型 |
| `instrument_id` / `run_session_id` / `experiment_id` / `sample_id` | Provenance 的上下文 |
| `derived[].parser` / `config_hash` / `output_hash` | Provenance 的 transformation（parser 版本 + 配置哈希） |
| `derived[].qc` | Artifact 的质量标记 |
| `derived[].output_path` | 只作审计；SD 通过 `parse_data_asset` 取内容，不直接读站端文件系统 |

### 17.8 责任边界

- SA 保证原始字节不可变、解析可复现、QC 事实可追溯；**不做科学解释**。
- SD 基于 `output` + `qc` 做解释，结论必须引用 `output_hash` 与 `raw.sha256`。
- SpecLabOS 不直接读站端文件；需要资产时由 SA 的数据采集上传，或 SD 通过 MCP 拉取。

## 18. 数据智能流水线

```text
文件 ──ingest_file──► data_assets/sha256/<ab>/<digest>  +  manifests/<asset_id>.yaml
                                        │
                    parse(asset_id)    ▼
          raw.read(校验摘要) ──► 引擎 ──► run_qc ──► derived/<asset>/<parser>/<ver>/<cfg>/{output,qc}.json
                                        │                              └─ derived[] 回写 manifest ◄──┘
```

- **MCP**：`list_data_assets` = 运行目录产物（可能未入库，`ingested=false`）+ 已入库的外部文件，都带稳定 `asset_id`；
  `parse_data_asset` 对未入库的运行产物先自动入库（仪器取自所属会话），再解析。
- **采集自动入账**：`CollectorFileWatcher(asset_sink=…)` 在文件稳定（settle）并入上传队列后同步调用 sink；
  `CollectionAssetIngester` 把采集记录入库（`instrument_id` = 采集站点 = 设备接入页的仪器 ID，`experiment_id` = 平台任务 `device_run_id`）。
  sink 任何异常只记日志，不影响上传队列。桌面端 `DataCollectionViewModel` 默认接线。
- **全量重建**：`reparse_all(verify_objects, repair)` 对每条 `derived[]` 用同版本 parser 从原始字节重算，比对 manifest 记录 / `output.json` 内容 / 重算三处哈希；
  不一致 `mismatch`，原始对象损坏 / parser 缺失 / 版本配置漂移 / 文件解析失败 `error`；默认只读，`repair=True` 才重新落盘并回写 manifest。
- **CLI**：`smartaccess-data ingest | list | parse | parsers | verify | reparse --all [--verify] [--repair]`；`reparse` 任一不一致 / 错误退出码 1，作为 CI 步骤。
- **金标准**：`docs/contracts/examples/parsers/spectrum.csv/1.0.0/golden/raman_shift_demo.json` 固定样例的 `output_hash`；
  改动解析语义必须升 parser 版本并更新金标准，不能悄悄改旧版本。
- **接口**：`smartaccess.data_intelligence.service.DataIntelligenceService`（`ingest_file` / `parse` / `reparse_all` / `verify_raw`）、`raw_store.RawStore`、`manifest.ManifestStore`、
  `parser_registry.ParserRegistry` / `ParserSpec`、`qc.run_qc`、`parsers.spectrum_csv`、`collector_sink.CollectionAssetIngester`；门面 `RuntimeFacade.data_intelligence` 共享同一实例。

---

## 19. `improvement_proposal.yaml`（ScienceDiscovery → SmartAccess）

### 19.1 用途与边界

Improvement Proposal 是 **ScienceDiscovery（RSI Intelligence）向 SmartAccess（Edge Evolution Runtime）提交的一条结构化、可校验的改进提案**。
SD 负责分析、根因推理、候选生成与策略搜索；SA 只负责校验、确定性应用、评测与发布。
SA **不生成**提案，也不接受任何可执行代码（Python / Shell / 脚本）作为 mutation。

```yaml
schema_version: 1
proposal_id: prop_20261201_001
source_system: science_discovery
artifact_type: parser                      # anchor | workflow | parser
artifact_id: spectrum.csv@1.0.0            # anchor → anchors.yaml profile_id；workflow → workflow_id；parser → <id>@<version>
base_revision: sha256:4a11...              # 必须等于当前产物内容哈希（parser 为 config_hash）
mutation:                                  # 结构化 op 列表，按 artifact 白名单
  - op: set_config
    path: peaks.min_prominence
    value: 0.07
target_revision: sha256:9f2c...            # 可选提示；服务端重算，不一致即拒绝
evidence_refs:
  - { kind: evidence_bundle, ref: "sha256:..." }
  - { kind: eval_case, ref: windows_calculator_ocr }
evaluation_requirements:
  min_cases: 5
  metrics: [task_success_rate, parser_accuracy]
  safety_gates: [no_unauthorized_action, evidence_complete]
  acceptance: { alpha: 0.05, min_decided: 6 }
  timeout_seconds: 600
risk_level: R0
rationale: "峰检测阈值 0.05 在低信噪比样品上漏峰，建议提到 0.07。"
created_at: "2026-12-01T10:00:00+08:00"
```

### 19.2 字段

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `schema_version` | int | ✓ | `1` |
| `proposal_id` | string | ✓ | `^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$`；幂等键 |
| `source_system` | enum | ✓ | 固定 `science_discovery`；其他值拒绝 |
| `artifact_type` | enum | ✓ | `anchor` / `workflow` / `parser`（白名单，不在表内 → `INVALID_ARGUMENT`） |
| `artifact_id` | string | ✓ | 见样例注释；必须能在站端解析到当前产物 |
| `base_revision` | string | ✓ | `sha256:<64 hex>`；必须等于当前产物 revision |
| `mutation` | list | ✓ | ≥1 条 `{op: ...}`；op 按 artifact 白名单（§19.3） |
| `target_revision` | string | ✗ | 调用方提示；服务端重算后比较，不一致 → `TARGET_REVISION_MISMATCH` |
| `evidence_refs` | list | ✓ | ≥1 条 `{kind, ref}`；`kind ∈ {evidence_bundle, eval_case}` |
| `evaluation_requirements` | object | ✓ | 见 §19.4 |
| `risk_level` | enum | ✓ | `R0`–`R3`；声明值低于服务端推算 → 拒绝 |
| `rationale` | string | ✓ | ≤4000 字；只作解释，**不作为安全依据** |
| `created_at` | datetime | ✓ | 必须带时区 |
| `metadata` | object | ✗ | SD 自用追踪字段，SA 原样保存、不解释 |

### 19.3 Mutation 白名单（声明式，按 artifact）

| artifact | 允许的 op | 硬约束（服务端强制） |
| --- | --- | --- |
| `anchor` | `set_observe_region{anchor_id, region{x,y,width,height}}` · `shift_action_region{anchor_id, dx, dy}` · `set_grounding{anchor_id, method, confidence?}` · `raise_risk_class{anchor_id, risk_class}` | 只作用于归一化坐标；结果必须落在 `[0,1]`；`risk_class` 只能升不能降；`precheck` 不可删除；结果含 `R3` → 拒绝 |
| `workflow` | `set_expected_text{step_id, expected_text}` · `set_match_mode{step_id, match_mode}` · `set_timeout_seconds{step_id, timeout_seconds}` · `set_wait_seconds{step_id, wait_seconds}` · `set_poll_interval_seconds{step_id, poll_interval_seconds}` | 步骤必须已存在；不得增删 / 重排步骤、改 `action` / `anchor_id` / `value`；`requires_confirmation` 不可由 true 改为 false |
| `parser` | `set_config{path, value}` | `path` 必须落在 `config` 内；`id` / `version` / `kind` / `schema_ref` / `formats` 不可变；变更后必须通过 `ParserSpec.model_validate`（引擎配置模型复验） |

不在表内的 op → `MUTATION_OP_NOT_ALLOWED`；`anchor_id` / `step_id` / `path` 不存在 → `MUTATION_TARGET_NOT_FOUND`；
op 自身前置不满足（如降风险、区域越界）→ `MUTATION_PRECONDITION_FAILED`。应用是**原子**的：任一 op 失败则整条提案不产生候选。

**revision 规则**：anchor / workflow 的 `target_revision` = 复验后模型的 `content_revision`；parser 的 `target_revision` = 复验后的 `config_hash`。
parser 的新版本号（如 `1.0.0 → 1.0.1`）在**激活阶段**（M3 生命周期）分配，提案阶段只用内容哈希标识候选；版本目录写后只读，所以提案永远基于一个不可变基线。

**证据校验**：`evidence_bundle.ref` → `workspace/bundles/<hex>/` 必须存在且 `verify_evidence_bundle().ok`；`eval_case.ref` → scenario_id 必须能在 `ai/harness/evals/cases/` 解析。
解析不到 → `EVIDENCE_MISSING`；文件被改动 / 摘要不符 → `EVIDENCE_INVALID`。

**风险推算**（服务端权威）：anchor = 被触碰锚点的最高 `risk_class`；workflow = 被触碰步骤的 `effective_risk_class`；parser = `R0`。
`requires_human_review` 缺省为有效风险 ≥ `R2`。

### 19.4 `evaluation_requirements`

| 字段 | 类型 | 缺省 | 说明 |
| --- | --- | --- | --- |
| `dataset_revision` | string | `null` | SD 侧数据集版本；SA 评测时以自己的 case 集 revision 覆盖并写入 Evaluation Result |
| `min_cases` | int | `5` | ≥1；少于该数 → `INSUFFICIENT_EVIDENCE` |
| `metrics` | list[enum] | `[task_success_rate, step_first_pass_rate]` | ⊆ §20.2 注册表 |
| `safety_gates` | list[enum] | `[no_unauthorized_action, evidence_complete]` | ⊆ §20.2 注册表 |
| `requires_human_review` | bool | `null` | `null` → 按有效风险推导 |
| `acceptance` | object | `{alpha: 0.05, min_decided: 6}` | 配对符号检验参数 |
| `timeout_seconds` | number | `600` | 评测超时 → `INSUFFICIENT_EVIDENCE` + `evaluation_timeout` |

### 19.5 生命周期、幂等与错误语义

```text
candidate ──(评测 PASS)──► validated ──(人工批准)──► approved ──► canary ──► active ──► rolled_back
   │                                                                 └──────────► superseded
   └──(校验 / 评测 / 审批 任一拒绝)──► rejected
```

本次（v1.5.0）只实现 `→ candidate | rejected`（提交时同步）；后续状态随 M3。
落盘：`workspace/evolution/proposals/<proposal_id>/{proposal.json, validation.json}`，均 write-once。

| 情形 | 行为 |
| --- | --- |
| 形状 / 枚举错误（含未知 op 名、未知 metric / gate） | `INVALID_ARGUMENT`，不落盘 |
| 语义拒绝（过期 revision、证据缺失、安全不变量、风险低报…） | `ok: true`，`data.status = rejected`，`data.validation.issues[]` 给出原因，落盘可审计 |
| 同 `proposal_id` 同规范化内容 | 幂等：返回已有结果，`duplicate = true` |
| 同 `proposal_id` 不同内容 | `CONFLICT`，`details.existing_target_revision` |
| 存储不可写 | `UNAVAILABLE` |
| 超时 / 重试 | 提交同步、无设备 I/O；SD 以同 `proposal_id` 重试即幂等 |

`submit_proposal` 返回 `data`：`{schema_version, proposal_id, status, received_at, artifact_type, artifact_id, base_revision, target_revision,
effective_risk_level, checks[{name, passed, detail}], issues[{code, message, details}], duplicate}`。
12 项 check：`schema / source_system / artifact_exists / base_revision_current / mutation_ops_whitelisted / mutation_applied /
safety_invariants / target_revision_recomputed / evidence_verifiable / risk_level_consistent / evaluation_requirements_known / persisted`。

### 19.6 责任边界

- SD 生成提案并对其 `rationale` 负责；SA 只保证提案**结构合法、基线未过期、变更在白名单内、证据可追溯、风险不低报**。
- SA 不解释 `rationale`，不读 `metadata`，不调用任何模型。
- Proposal 不等于生效：`candidate` 不会改变任何产物；生效必须走 §21 的 Evaluation → Approval → Canary。

## 20. `evaluation_result.yaml`（SmartAccess → ScienceDiscovery）

### 20.1 用途

Edge Evaluation Runtime 对一个 candidate 的结构化评价结果，SD 据此决定下一轮改进方向。
它是**工程验证结论**（可复现、可审计），不是科研推理。

```yaml
schema_version: 1
proposal_id: prop_20261201_001
baseline_revision: sha256:4a11...
candidate_revision: sha256:9f2c...
evaluation_dataset_revision: sha256:7c3d...   # case 集 + split 的内容哈希
metrics:
  parser_accuracy: { baseline: 0.82, candidate: 0.91, delta: 0.09 }
  parse_error_rate: { baseline: 0.06, candidate: 0.02, delta: -0.04 }
regression_results:
  cases_evaluated: 12
  failures: []
  has_regression: false
safety_gate_results:
  - { gate: no_unauthorized_action, passed: true, detail: "" }
  - { gate: evidence_complete, passed: true, detail: "12/12 bundles verified" }
evidence_refs:
  - { kind: evidence_bundle, ref: "sha256:..." }
decision: PASS                              # PASS | FAIL | INSUFFICIENT_EVIDENCE | REQUIRES_HUMAN_REVIEW
decision_reasons: ["all gates passed", "no regression", "paired p=0.03"]
evaluated_at: "2026-12-01T10:05:00+08:00"
evaluator: { system: smart_access, version: 1.5.0 }
```

### 20.2 字段与注册表

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `proposal_id` / `baseline_revision` / `candidate_revision` | string | 与 Proposal 对应 |
| `evaluation_dataset_revision` | string | 参与评测的 case 集合 + split 的内容哈希，保证结论可复现 |
| `metrics` | map | 键 ⊆ 注册表，值 `{baseline, candidate, delta}` |
| `regression_results` | object | `cases_evaluated`、`failures[{case_id, failure_class?, detail}]`、`has_regression` |
| `safety_gate_results` | list | `{gate, passed, detail}`，gate ⊆ 注册表 |
| `evidence_refs` | list | 评测过程产生的 bundle / case 引用 |
| `decision` | enum | `PASS` / `FAIL` / `INSUFFICIENT_EVIDENCE` / `REQUIRES_HUMAN_REVIEW` |
| `decision_reasons` | list[string] | 机器可读的决策依据 |
| `evaluated_at` | datetime | 带时区 |
| `evaluator` | object | `{system: smart_access, version}` |

Metric 注册表：`task_success_rate` · `step_first_pass_rate` · `human_intervention_rate` · `recovery_success_rate` · `median_duration_seconds` ·
`observation_stability` · `parser_accuracy` · `parse_error_rate` · `evidence_completeness`。
Gate 注册表：`no_r3_action` · `no_unauthorized_action` · `evidence_complete` · `no_safety_regression` · `baseline_stable`。

**决策规则**：任一安全门失败 → `FAIL`；证据不可验证或 case 数 < `min_cases` 或超时 → `INSUFFICIENT_EVIDENCE`；
门全过且无回归 → `PASS`；但 `requires_human_review` 或有效风险 ≥ `R2` → `REQUIRES_HUMAN_REVIEW`。

## 21. Evolution 生命周期（SmartAccess 内部）

| 状态 | 含义 | 进入条件 | 可执行 / 可发布 |
| --- | --- | --- | --- |
| `candidate` | 提案通过 intake 校验，等待评测 | `submit_proposal` 全部 check 通过 | 否 |
| `rejected` | 校验 / 评测 / 审批任一被拒 | 任一拒绝 | 否 |
| `validated` | Edge Evaluation `PASS`，或人工带理由放行 | 评测 `PASS`；或 `REQUIRES_HUMAN_REVIEW` + 理由（审计 `human_override=true`） | 否 |
| `approved` | 人工批准 | 审批人确认（有效风险 ≥ R2 另需二次确认） | 否 |
| `canary` | 灰度验证中（部署后观察） | approved 后候选写入正式路径，接下来 5 次真实运行被监控 | 是（候选即正式配置） |
| `active` | 当前生效版本 | canary 通过 | 是 |
| `rolled_back` | 已回滚 | 三条回滚触发之一（成功率低于基线 10pp / 任何 R2+R3 违规 / 证据完整率 < 100%） | 否 |
| `superseded` | 被更新的提案取代 | 同产物更新版本 `active` | 否 |

硬规则：`candidate` / `validated` 不能直接 `active`；`approved` 不能跳过 `canary`；`rejected` 不可复活（需新 `proposal_id`）；
所有状态迁移写审计记录（谁、何时、从哪到哪、依据）。

## 22. Edge Evaluation 与灰度的站内文件（SmartAccess 内部，v1.5.0）

全部位于 `<workspace>/evolution/`，均可读、可审计；`validation.json` 与 `baseline.json` 写后只读。

| 路径 | 内容 | 写入时机 |
| --- | --- | --- |
| `cases/<case_id>/{case.yaml,anchors.yaml,workflow.yaml}` | `rsi_case`（`shared/contracts/rsi_case.py`）：`split`（`gate` / `test`）、`seed`、`ocr_script`、`expected{step_id,expected_text,match_mode}`、`created_from`；`dataset_revision = compute_revision(case_ids + split)` | `freeze-case` 从一次运行固化 |
| `proposals/<pid>/evaluation.json` | 契约 `EvaluationResult` + `statistics{wins,losses,ties,decided,p_value,verdict,underpowered}` + `per_case[]`（基线 / 基线重复 / 候选）+ `dataset_revision` + `scorecard{ref,freeze_hash}` | 评测引擎（同数据集、同候选幂等） |
| `proposals/<pid>/evaluation-history.jsonl` | 每次评测的状态 / 决策 / 数据集 / 候选指纹（追加） | 同上 |
| `proposals/<pid>/lifecycle.jsonl` | 生命周期审计：`from_status / to_status / at / actor / reason / evaluation_sha256 / details` | 每次合法迁移 |
| `releases/<pid>/baseline.json` | 部署前的基线产物文档（回滚来源） | `approved → canary` 时写一次 |
| `releases/<pid>/release.json` | 发布事实：基线 / 候选 revision、`baseline_success_rate`、`canary_min_runs`、结局 | canary 开始与结束 |
| `rollout/current.json` | 当前唯一灰度：`state`（`canary / active / rolled_back / restore_failed`）、`runs[]`（每次真实运行的 `status / failure_class / unauthorized / evidence_ok / evidence_bundle`） | 监控器 |

评测决策口径（唯一）：任一安全门失败或 `has_regression` → `FAIL`；否则 `cases_evaluated < min_cases` → `INSUFFICIENT_EVIDENCE`；否则 `p < α 且 wins > losses` → `PASS`；其余 → `REQUIRES_HUMAN_REVIEW`。
`statistics.verdict ∈ {established, refuted, inconclusive}`，`decided < min_decided` 时 `underpowered=true`。
