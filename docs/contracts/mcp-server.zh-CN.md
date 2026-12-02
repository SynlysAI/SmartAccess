# Unified MCP Server（ScienceDiscovery → SmartAccess）

> 版本：schema_version 1 · 对应 SmartAccess v1.5.0 · 2026-12-01
> 上游：[三仓库总体方案](../architecture/ai-native-station-overview.zh-CN.md) · [开发 PRD §4](../DEV-PRD-station-intelligence.zh-CN.md)
> 字段级契约：[interfaces.md](interfaces.md) §14–§21

本文是 ScienceDiscovery（下称 SD）接入 SmartAccess 站端能力的**唯一**接口说明。
读完应能配好连接、发对请求、读懂每个错误码。

> 接入方不限于 ScienceDiscovery：任何 MCP 客户端 / AI Agent 都可按本文接入，SmartAccess 不区分调用方产品。
> ScienceDiscovery 是 RSI Intelligence 侧的参考实现；`submit_proposal` 的 `source_system` 当前按契约 v1 只接受 `science_discovery`，
> 扩展为通用 agent_id 列入 M3 待办。界面与工具描述统一使用「AI Agent」措辞。

## 1. 定位与边界

| 问题 | 答案 |
| --- | --- |
| 谁是 MCP Server | **SmartAccess**，唯一一个。SD 是 MCP Client。 |
| 跑在哪 | 桌面进程内的后台线程，与 UI 共用同一个 `RuntimeFacade`；不另起进程，不碰 `smartaccess-edge`。 |
| 监听哪 | `127.0.0.1:7010/mcp`，**只绑 loopback**。配置成外网地址会拒绝启动。 |
| 传输 | MCP Streamable-HTTP（stateless，JSON 响应）。 |
| 鉴权 | 静态 Bearer token，首次启动生成到 `<workspace>/station/mcp_token`（0600）。 |
| 能做什么 | 发现设备、读能力、看状态/截图/锚点、校验与准备工作流、**受控执行**、取 trace/证据、提交 Improvement Proposal（RSI 提案）并同步拿到校验结果。 |
| 不能做什么 | **没有任何坐标级工具**（无 click/type/press）。能执行的最小单位是一个通过校验、持有有效 grant 的工作流。 |
| 谁生成提案 | **RSI Intelligence 侧的 AI Agent**（参考实现：ScienceDiscovery）。SmartAccess 只校验、评测、审批、灰度、回滚；站端没有任何候选生成 / 策略搜索逻辑。 |
| 反向通道 | SA → SD（进化请求、运行完成通知）**不走 MCP**，用 SD 的 REST/webhook。 |

## 2. 启动与配置

全部通过环境变量 / `.env` / 工作区用户覆盖（`AppSettings.from_env`）：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `SMARTACCESS_MCP_ENABLED` | `false` | 关闭时零开销：不导入 `mcp`，不起线程，不写 token。 |
| `SMARTACCESS_MCP_HOST` | `127.0.0.1` | 必须是 loopback。 |
| `SMARTACCESS_MCP_PORT` | `7010` | 与 SD 约定好的端口。 |
| `SMARTACCESS_MCP_TOKEN` | 空 | 缺省时读/生成 `workspace/station/mcp_token`；显式配置则不再读文件。 |
| `SMARTACCESS_GRANT_SECRET` | 空 | 与 SpecLabOS 带外共享的 HS256 密钥。**未配置时所有执行一律 `PERMISSION_DENIED`。** |

依赖：`pip install "smartaccess[mcp]"`（带 `mcp>=1.9`、`sse-starlette<3`、`uvicorn`）。
未安装而 `MCP_ENABLED=true` 时，启动日志给出 warning 并继续，桌面功能不受影响。

启动成功日志：`Unified MCP 已启动: http://127.0.0.1:7010/mcp（token: <workspace>/station/mcp_token）`。

**桌面端管理（v1.5.0 M-UI）**：服务句柄由 `RuntimeFacade` 持有（`bootstrap.run_desktop` → `facade.start_mcp_server()`），「系统设置 → AI 接管（Unified MCP）」分组可以启停、改 loopback 地址 / 端口、填或轮换 token，**保存即生效，不需要重启软件**（值有变化才停旧起新——值没变的「保存配置」不会重启服务、不会让 SD 断连；调用记录跨重启保留）。

- 状态只有三种：`running`（线程存活且端口已绑定）/ `stopped` / `error`（未安装 `mcp`/`uvicorn`、非 loopback、端口被占用或启动超时），并带 `reason`；改回合法配置即可恢复。
- token 来源 `token_source`：`env`（进程环境变量 `SMARTACCESS_MCP_TOKEN`）/ `config`（设置页显式填写）/ `file`（工作区文件）/ `none`。「重新生成」对 `config` / `file` 有效：写入新 token（0600）、清掉界面配置的 token 并重启服务，旧 token 立即 401；`env` 来源拒绝并提示到 `.env` 轮换。
- 进程环境变量优先级高于界面设置：若本次设置被 env 覆盖，界面会提示「本次已立即生效，但重启后恢复为环境变量的值」。
- 每次工具调用（无论成败）都会写一条元数据到 `<workspace>/station/mcp_calls.jsonl`（内存保留 200 条，5 MB 轮转）：`timestamp / tool / ok / error_code / trace_id / duration_ms`。**不记录参数、结果、token、grant**。SD 排障时只需给出 `trace_id`，SA 侧即可对应到这一次调用。

## 3. 连接

```bash
curl -s http://127.0.0.1:7010/healthz
# {"ok": true, "service": "smartaccess-station", "schema_version": 1, "path": "/mcp"}
```

SD 侧 custom MCP 配置（示意，字段名以 SD 的配置 schema 为准）：

```json
{
  "name": "smartaccess-station",
  "transport": "streamable-http",
  "url": "http://127.0.0.1:7010/mcp",
  "headers": {"Authorization": "Bearer <workspace/station/mcp_token 的内容>"}
}
```

注意：

- `/healthz` 不需要 token；`/mcp` 下所有请求都必须带 `Authorization: Bearer <token>`，否则 **401**（响应体也是统一信封，`error.code = UNAUTHORIZED`）。
- SD 的 MCP client 请固定 `mcp` SDK 小版本：1.30 起 `streamable_http_client(url, http_client=httpx.AsyncClient(headers=...))`，之前的版本是 `streamablehttp_client(url, headers=...)`。

## 4. 统一信封与错误码

每个工具都返回（`structuredContent` 与文本内容是同一份 JSON）：

```json
{"ok": true,  "data": {...}, "trace_id": "mcp_0f3a9c2b7d41"}
{"ok": false, "error": {"code": "NOT_FOUND", "message": "...", "details": {...}}, "trace_id": "mcp_..."}
```

- 业务错误**不**置 MCP 的 `isError`；SD 只认 `ok` 字段即可。`isError=true` 只会出现在 MCP 自身的参数校验失败（缺必填参数等）。
- `trace_id` 用于日志关联（SA 日志里可检索）。

| 错误码 | 含义 | 典型场景 |
| --- | --- | --- |
| `UNAUTHORIZED` | token 缺失/错误（HTTP 401） | 配置错 token |
| `INVALID_ARGUMENT` | 请求本身不合法 | 工作流契约不过、参数越界（capability 范围）、缺运行时输入、cursor 非法、`asset_id` / `parser_id` / `version` 形状不对或 parser 不存在 / 多个 parser 都匹配 |
| `NOT_FOUND` | 对象不存在 | 未知仪器 / 锚点 / run / session / 数据资产；仪器没有能力描述 |
| `PRECONDITION_FAILED` | 前置条件不满足 | 窗口没开、锚点不可解析、prepare 后 anchors/capability 变了、原始对象摘要不符、文件不符合 parser 预期（缺列 / 非数值 / 空数据集，`details.reason`） |
| `PERMISSION_DENIED` | 授权不通过 | grant 签名/过期/设备/revision/参数范围/作用域任一失败；未配置 `GRANT_SECRET` |
| `CONFLICT` | 状态冲突 | 仪器忙（锁或活跃会话）、run 已执行、提案重复 |
| `UNAVAILABLE` | 能力尚未提供 | 没有 parser 处理该文件格式（`no_parser_for_format`，`details.available` 列出已注册版本）、截图失败 |
| `INTERNAL` | 站端内部错误 | 异常被兜底，details.type 给出异常类名 |

## 5. 工具全表（14）

注解是 MCP 标准 `ToolAnnotations`，SD 的治理层可直接据此套策略，无需定制代码。

| 组 | 工具 | 输入 | 输出（`data`） | readOnly | destructive |
| --- | --- | --- | --- | --- | --- |
| instrument | `list_instruments` | — | `instruments[]`：id、显示名、窗口标题、`window_present`、`anchors_revision`、`capability_revision`、`capability_lifecycle`、动作/数据产物数、`busy` | ✓ | ✗ |
| instrument | `get_instrument_capabilities` | `instrument_id` | `revision` + `capability`（完整 `instrument_capability.yaml`） | ✓ | ✗ |
| instrument | `get_instrument_state` | `instrument_id` | `window{present,title,width,height,hwnd}`、两处 revision、`active_session`、`busy_reason` | ✓ | ✗ |
| instrument | `capture_screen` | `instrument_id`, `region?`（归一化 `{x,y,width,height}`） | `png_base64`、`width`、`height`、`region_applied` | ✓（不改仪器状态；Win32 上会把窗口拉到前台） | ✗ |
| instrument | `resolve_anchor` | `instrument_id`, `anchor_id` | `candidates[]`（视图、定位方式、置信度、动作区/观测区、当前尺寸像素框、验证记录、理由）、`observed{text,confidence,roi}` | ✓ | ✗ |
| workflow | `validate_workflow` | `workflow`（workflow.yaml 的 JSON）, `instrument_id` | `ok`、`issues[]`、`warnings[]`、三处 revision、`capability_lifecycle`、`runtime_inputs[]` | ✓ | ✗ |
| workflow | `prepare_run` | `grant`, `workflow`, `parameters?`, `mode?` | `run_id`、`precheck`、`expires_at`、`parameters`（类型化后） | ✗ | ✗（只写内存） |
| workflow | `execute_approved_workflow` | `run_id` | `session_id`、`status` | ✗ | **✓** |
| workflow | `cancel_run` | `run_id` | `session_id`、`cancel_requested` | ✗ | ✓ |
| data | `list_data_assets` | `instrument_id?`, `limit?`, `cursor?` | `assets[]`（稳定 `asset_id`、`ingested`、`sha256`、`bytes`、`qc`、`derived[]`）、`next_cursor`、`total` | ✓ | ✗ |
| data | `parse_data_asset` | `asset_id`, `parser_id?`, `version?` | `raw{sha256,…}`、`parser{id,version,key,config_hash}`、`schema_ref`、`output_hash`、`qc`、`output`、`provenance{raw_path,output_path,cached}`；未入库的运行产物先自动入库 | ✗ | ✗（只写数据资产，不碰仪器） |
| evidence | `get_run_trace` | `session_id`, `after_seq?`, `limit?` | `records[]`（含 `seq`）、`next_after_seq`、`has_more`、`session` | ✓ | ✗ |
| evidence | `get_evidence_bundle` | `session_id` | `bundle_hash`、`path`、`file_count`、`total_bytes`、`manifest` | ✓ | ✗ |
| evolution | `submit_proposal` | `proposal`（Improvement Proposal，见 §6.2 与 [interfaces.md §19](interfaces.md)） | `proposal_id`、`status: candidate\|rejected`、`target_revision`、`effective_risk_level`、`checks[]`（12 项）、`issues[]`、`duplicate` | ✗ | ✗（只校验并落盘，不改变任何产物） |
| evolution | `get_evaluation_result` | `proposal_id` | `lifecycle_status`、`evaluation_status`（`pending / running / done / failed / superseded / not_applicable / not_found`）、`evaluation`（`decision`、`metrics`、`safety_gate_results`、`statistics{wins,losses,ties,decided,p_value,verdict,underpowered}`、`per_case[]`、`dataset_revision`、`scorecard{ref,freeze_hash}`、`path`；未评测为 `null`）、`transitions[]`（生命周期审计）、`canary`（`state / runs_done / runs_required / outcome`；无灰度为 `null`） | ✓ | ✗ |

## 6. 执行协议

```text
list_instruments → get_instrument_capabilities → validate_workflow（可反复）
      ↓
SpecLabOS 签发 execution_grant
      ↓
prepare_run(grant, workflow, parameters, mode)   ← 验签 + 校验 + 参数绑定 + 预检，不碰仪器
      ↓ run_id
execute_approved_workflow(run_id)                 ← 复核 grant 有效期 / revision / 运行锁，然后真跑
      ↓ session_id
get_run_trace(session_id, after_seq=…)           ← 轮询直到 session.status 终态；断连后用 after_seq 补齐
get_evidence_bundle(session_id)                   ← 内容寻址证据包
submit_proposal(proposal)                         ← candidate 后站端自动离线评测（stub 站点影子重放）
get_evaluation_result(proposal_id)                ← 轮询 evaluation_status 直到 done；读 decision / statistics / canary
```

`prepare_run.parameters` 以**步骤 ID** 为键：标量表示该动作唯一的参数，字典则按参数名给定。含 `{input}` 占位符的步骤必须在此提供值。

`run_id` 的生命周期：`prepared → executing(session_id) → done`。
重复调用 `execute` 同一个 `run_id` → `CONFLICT`，`details.session_id` 告知已有会话（断连重试时用它继续跟踪）。
grant 过期后再 `execute` → `PERMISSION_DENIED`，run 被丢弃，需重新 prepare。
prepare 之后 anchors 或 capability 的 revision 变化 → `PRECONDITION_FAILED`，需重新 prepare。

`mode`：`live`（默认，真实执行）| `shadow_dry_run`（走完整编排：动作前校验 + 动作后观测，但**不产生任何真实输入**，trace 里 `mode=shadow_dry_run`、`provider_mode=dry_run`）。`shadow_replay` 在 M3-7 前拒绝。

### 6.1 数据资产：list → parse

```text
list_data_assets(instrument_id)            ← 运行目录里的产物 + 已入库文件，都带稳定 asset_id（ingested 标记是否已入账）
      ↓ asset_id
parse_data_asset(asset_id, parser_id?, version?)
      ← 未入库的运行产物先自动入库（仪器取自所属会话）
      ← parser 选择：显式 parser_id/version → 能力描述 data_products[].parser → 按扩展名匹配唯一格式
      ← 返回 raw{sha256, bytes, original_name}、parser{key, config_hash}、output_hash、qc、output、provenance
```

同一 `(raw, parser, config)` 重复解析直接复用（`provenance.cached=true`，`output_hash` 不变）。
没有 parser 处理该格式 → `UNAVAILABLE`（`details.available` 列出已注册版本）；文件不符合 parser 预期 → `PRECONDITION_FAILED`（`details.reason`）。
资产、原始库、parser 版本与 QC 的完整契约见 [interfaces.md §17–§18](interfaces.md)。

### 6.2 改进提案：ScienceDiscovery → SmartAccess

```text
SD：分析 trace / 失败归因 / 评测用例 → 生成 Improvement Proposal（source_system = science_discovery）
      ↓ submit_proposal(proposal)
SA：schema 与白名单 → 产物存在 → base_revision 未过期 → mutation 可确定性应用并复验
    → 服务端重算 target_revision → 证据逐条可验证 → 风险未低报 → 落盘
      ← status: candidate（等待 Edge Evaluation）| rejected（issues[] 给原因）
      ← 同 proposal_id 同内容：duplicate = true（幂等重试）；同 id 不同内容：CONFLICT
      ↓ 站内队列自动评测（基线 ×2 / 候选 ×1，stub 站点 + shadow_dry_run，不碰仪器）
      ← get_evaluation_result(proposal_id)：decision ∈ PASS | FAIL | INSUFFICIENT_EVIDENCE | REQUIRES_HUMAN_REVIEW
        + statistics{wins, losses, ties, p_value, verdict, underpowered} + per_case[]
人工在桌面「进化」页：标记评测通过（REQUIRES_HUMAN_REVIEW 需填理由）→ 批准 → 开始灰度（候选写入正式路径，5 次真实运行被监控）
      ← get_evaluation_result：lifecycle_status 走到 canary / active / rolled_back；canary.runs_done 反映灰度进度
```

- `base_revision` 必须等于当前产物 revision（anchor / workflow 为 `content_revision`，parser 为 `config_hash`）；过期 → `rejected` + `STALE_BASE_REVISION`，`details.current_revision` 告诉你当前值，SD rebase 后用**新 `proposal_id`** 重提。
- `target_revision` 可不填；填了必须与服务端重算一致，否则 `TARGET_REVISION_MISMATCH`。
- `candidate` 只表示"验单通过"；是否值得放行看 `get_evaluation_result.evaluation.decision`：样本不足（`decided < min_decided`）时如实给 `REQUIRES_HUMAN_REVIEW` + `underpowered=true`，不伪造 PASS；SD 据此决定补充用例、换策略或交人工。
- 评测期间当前产物被改动（`base_revision` 过期）→ `evaluation_status = superseded`，需用新 `proposal_id` 重提。
- 提案的放行、灰度与回滚由站端人在桌面完成（MCP 不提供审批 / 灰度工具，AI Agent 不能自我批准）；SD 只能通过 `get_evaluation_result` 观察 `lifecycle_status` 与 `canary`。
- `mutation` 只接受 [interfaces.md §19.3](interfaces.md) 的白名单 op；不接受整份 YAML，更不接受代码。
- `evidence_refs` 至少一条；bundle 必须在 `workspace/bundles/` 可校验，case 必须是站内已存在的 scenario_id。
- 语义拒绝（过期、越界、证据缺失、风险低报）是 **`ok: true` 的业务结果**（`status: rejected`），不是传输错误；只有形状 / 枚举错误才是 `INVALID_ARGUMENT`。
- `candidate` 不生效：要经过 Edge Evaluation → 人工批准 → canary 才会 `active`；评测结果（`evaluation_result.yaml`）在 M3-4 后经只读工具取回。

## 7. 授权模型：`execution_grant`

字段见 [interfaces.md §15](interfaces.md)。要点：

- `signature = "HS256:" + JWT`，JWT claims 就是凭据字段投影（含 `iat`/`exp`），密钥 `SMARTACCESS_GRANT_SECRET`。
- 校验顺序固定：**签名 → 有效期 → 设备 → revision → 参数 → 作用域**，失败时 `details.step` 指出卡在哪一步。
- `parameters` 的键：裸参数名（如 `value`）对该名字的所有参数生效；`"<step_id>.<name>"` 只约束该步骤。grant 只管**范围**，类型由 capability 负责（且先于验签检查）。
- 本地开发可用 `smartaccess.station.grant.issue_grant` 用同一密钥签一张（见 §12）。

## 8. 能力描述 `instrument_capability.yaml`

放在 `<workspace>/anchors/<instrument_id>/instrument_capability.yaml`，与 `anchors.yaml` 同目录。字段见 [interfaces.md §14](interfaces.md)，样例见 `docs/contracts/examples/*/instrument_capability.yaml`。
没有能力描述的仪器：`list_instruments` 仍列出（`capability_revision=null`），`get_instrument_capabilities` 返回 `NOT_FOUND`，`prepare_run` 拒绝（`INVALID_ARGUMENT`）。

`lifecycle` 三态：`active`（可执行）/ `draft`（AI 能力访谈生成的草稿，等人工确认与回归）/ `deprecated`。只有 `active` 能 `prepare_run`；草稿会得到 `PRECONDITION_FAILED`，`details.capability_lifecycle` 告诉你卡在哪个状态。`validate_workflow` 对草稿照常工作（`warnings` 提示），方便在草稿阶段反复校验工作流。

## 9. 安全边界（SA 侧硬约束）


| 约束 | 实现 |
| --- | --- |
| 无坐标操作 | 工具面不存在任何点击/输入原语；`resolve_anchor` 只读。 |
| 只在本机 | 非 loopback 主机拒绝启动。 |
| token | 静态 Bearer，`hmac.compare_digest` 比较，文件 0600。 |
| R3 | 不得出现在 capability 中（加载即拒绝）；步骤解析到 R3 → 校验失败。 |
| R2 | 动作 `requires_confirmation: true` 时，工作流步骤必须同样声明；运行时由桌面端人工确认栅栏把关。 |
| 互斥 | 按 `instrument_id` 加锁；UI 发起的活跃会话也会让 MCP 的 prepare/execute 返回 `CONFLICT`。 |
| 可追溯 | 每条 trace 带 `grant_id`、`mode`、`revisions`、`experiment_id`，随证据包固化。 |
| 提案不生效 | `submit_proposal` 只校验并写 `workspace/evolution/proposals/<id>/{proposal,validation}.json`（`status: candidate` 或 `rejected`）；不修改 anchors / workflow / parser，不执行任何动作。 |
| 提案不越权 | Proposal 不能绕过 Execution Grant：任何由提案产生的版本在真机运行时仍需有效 grant；`requires_confirmation` 不可由 true 改为 false；风险只能升不能降。 |

## 10. 断连与补齐

运行期间 MCP 断开不影响执行（会话在 SA 侧继续）。重连后用 `get_run_trace(session_id, after_seq=<上次 next_after_seq>)` 拉增量，直到 `has_more=false` 且 `session.status` 为 `completed/failed/cancelled`。
进程重启后内存会话丢失，但 `run_trace.jsonl` 仍可按 `session_id` 从磁盘读回。

## 11. 版本与兼容

- `schema_version` 从 1 开始；同一大版本内**只加字段**，不改语义、不删字段。
- 工具的 `inputSchema` 由显式函数签名生成；新增可选参数不破坏旧调用。
- `instrument_capability.yaml` 的 `schema_version` 同理。
- `submit_proposal` 在 v1.5.0 由占位升级为完整校验：`target_revision` 改为可选、`status` 由 `pending` 改为 `candidate | rejected`、落盘路径迁移；M1-10 尚未联调，无在线消费者。
- Improvement Proposal / Evaluation Result 的 `schema_version` 同理；新增 op 必须同时进入白名单，旧版本遇到未知 op **拒绝**而不是跳过。

## 12. 联调脚本与录制 fixture（M1-10 前置）

`smartaccess-mcp-rehearsal` 用**真实 MCP transport** 按 SD 的调用顺序把整条链路打一遍，并把每一步的请求 / 响应录成 fixture：

```bash
# 内嵌 stub 站点（计算器示例 + 脚本化 OCR），重新录制 fixture
smartaccess-mcp-rehearsal                        # -> docs/contracts/fixtures/mcp_rehearsal.json

# 联调当天：对着一台真实的、已开启 MCP 的桌面端跑同一套脚本
smartaccess-mcp-rehearsal --url http://127.0.0.1:7010/mcp \
    --token-file workspace/station/mcp_token \
    --workflow docs/contracts/examples/windows_calculator/workflow.yaml
# grant 密钥从 SMARTACCESS_GRANT_SECRET 读取；instrument_id 缺省取示例计算器，用 --instrument-id 指定
```

覆盖 31 步：正常链路 9 步（发现 → 能力 → 状态 → 校验 → prepare → execute → 第一页轨迹 → **断连重连后按 `after_seq` 补齐** → 证据包），异常链路（重复 execute → `CONFLICT` 带出已有 session、未知 run/session → `NOT_FOUND`、`cancel_run` 两种语义、缺必填参数 → MCP `isError`），草稿门禁（`validate_workflow` 带 warnings → `prepare_run` → `PRECONDITION_FAILED` → 激活后通过；仅内嵌模式），HTTP 层（`/healthz` 免鉴权、无 token → 401 信封）。每一步都带断言，任何一步不符即非零退出。

fixture 结构（`schema_version: 1`）：

| 字段 | 内容 |
| --- | --- |
| `meta` | 录制时间、SmartAccess / mcp SDK 版本、仪器与工作流 ID、密钥说明 |
| `http` | 健康检查与 401 信封 |
| `server` | `initialize` 返回的 serverInfo / protocolVersion / instructions |
| `tools` | 15 个工具的 `inputSchema` / `outputSchema` / `annotations`——接入方可据此校验自己的请求形状 |
| `steps[]` | `{name, request{tool, arguments}, response{structuredContent, isError}, expect, error_code}` |
| `volatile_fields` | 每次录制都会变的字段（run_id / session_id / trace_id / 时间戳 / bundle_hash / grant 签名），回放时按路径忽略 |

SD 侧的 client 测试应**只对录制的 fixture 写断言**，不要对着未冻结的 schema 写；工具面或信封形状有变化时，重新录制并在 PR 里带上 diff。

fixture 里不含 token 与 grant 密钥（grant 用一次性随机密钥签发）。仓库测试会用脚本重跑一遍并与提交的 fixture 做结构比对（脚本化步骤序列、工具面、错误码必须一致；轮询次数随时序变化不参与比对）。

## 13. 手工联调片段

```python
import anyio, httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client  # mcp>=1.30

TOKEN = open("workspace/station/mcp_token").read().strip()

async def main():
    async with streamable_http_client(
        "http://127.0.0.1:7010/mcp", http_client=httpx.AsyncClient(headers={"Authorization": f"Bearer {TOKEN}"})
    ) as (read, write, _):
        async with ClientSession(read, write) as s:
            await s.initialize()
            tools = await s.list_tools()
            print([t.name for t in tools.tools])
            res = await s.call_tool("list_instruments", {})
            print(res.structuredContent)

anyio.run(main)
```

签一张本地 grant：

```python
from datetime import datetime, timedelta, timezone
from smartaccess.shared.contracts import ExecutionGrant
from smartaccess.station.grant import issue_grant

now = datetime.now(timezone.utc)
grant = ExecutionGrant.model_validate({
    "grant_id": "grant_local_001", "subject": "user:dev", "instrument_id": "<instrument_id>",
    "workflow_revision": "<validate_workflow 返回的 workflow_revision>",
    "parameters": {}, "scope": ["execute"], "approver": "user:dev",
    "issued_at": now.isoformat(), "expires_at": (now + timedelta(hours=1)).isoformat(),
})
print(issue_grant(grant, secret="<SMARTACCESS_GRANT_SECRET>").model_dump_json())
```
