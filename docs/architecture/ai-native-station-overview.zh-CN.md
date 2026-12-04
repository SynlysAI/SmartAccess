# AI-Native Scientific Station：三仓库总体方案

> 本文档定义 SmartAccess、ScienceDiscovery、SpecLabOS 三个仓库在「站端 RSI」产品中的职责、权威边界、接口与协作方式。
> **核心边界**：RSI Intelligence（分析、根因推理、候选生成、策略搜索）只属于 ScienceDiscovery；SmartAccess 只实现 **Edge Evolution Runtime**（能力与证据、Proposal 校验、Edge Evaluation、生命周期与安全、确定性失败分类），不建设独立 RSI Intelligence Engine。
> SmartAccess 侧的产品与开发细节分别见 [产品 PRD](../PRD-station-intelligence.zh-CN.md) 与 [开发 PRD](../DEV-PRD-station-intelligence.zh-CN.md)。
> v2.1 变更：移除 `execution_grant`，执行授权改为 Unified MCP 的 Bearer token；SpecLabOS 不再签发执行凭据。

## 1. 一句话定位

**AI-Native Scientific Station**：科研人员用自然语言提出实验任务，AI 理解设备、编排实验、执行操作、解析数据，并把真实实验结果反馈给科研人员。

三个仓库各管一段，不重叠、不互相替代：

| 仓库 | 角色 | 一句话职责 |
| --- | --- | --- |
| ScienceDiscovery | 科研智能层（RSI Intelligence） | 理解意图、设计实验、解释数据；分析失败、推理根因、搜索并生成 Improvement Proposal；根据 Evaluation Result 决定下一轮改进 |
| SmartAccess | 站端能力与执行层（Edge Evolution Runtime） | 描述设备能力、受控执行、采集数据、记录事实；校验 Proposal、确定性应用 mutation、Edge Evaluation、审批 / Canary / 回滚 |
| SpecLabOS | 业务与治理层 | 用户、样品、预约、权限、审计、任务与模板治理 |

## 2. 职责与权威边界

### 2.1 权威矩阵

「权威」指谁说了算、谁的数据是 source of truth。其他方只能读取或订阅，不能反向覆盖。

| 领域 | 权威方 | 其他方关系 |
| --- | --- | --- |
| 科研会话、假设、分析报告、RSI 搜索过程 | ScienceDiscovery | SmartAccess 提供事实与执行结果，不解释科学 |
| 仪器能力描述、锚点、工作流、执行事实 | SmartAccess | ScienceDiscovery 只能读取 capability 与 trace，不能直接改 |
| 改进策略、候选 mutation 的生成 | ScienceDiscovery | SmartAccess 只校验提案是否合法、安全、未过期，不替它搜索 |
| Proposal 校验结论、Evaluation Result、产物发布与回滚 | SmartAccess | ScienceDiscovery 依据 Evaluation Result 决定下一轮提案，不能跳过校验直接改产物 |
| 用户、项目、样品、预约、ACL、审计 | SpecLabOS | 业务治理与审计；SA/SD 不自建账号体系，但 SA 的执行授权改为 MCP token，不再校验 SpecLabOS 签发的执行凭据 |
| 原始数据文件 | SmartAccess（站端只读原始库） | SpecLabOS 保留归档副本，ScienceDiscovery 通过 manifest 引用 |
| 模板与任务下发 | SpecLabOS | SmartAccess 执行；ScienceDiscovery 不参与平台任务回路 |

### 2.2 五条不可越界的硬约束

1. **SmartAccess 不做 Agent。** 设备 Agent、数据 Agent、工作流 Agent 一律是 ScienceDiscovery 的 Specialist（角色 + 技能 + 工具域）。SmartAccess 保持确定性、可审计、可回滚。
2. **ScienceDiscovery 不碰坐标。** 工具面不提供任何「按坐标点击」的能力；只有 `resolve_anchor` 返回候选与置信度，执行必须走 `execute_approved_workflow`。
3. **SpecLabOS 不进高频回路。** 它负责业务治理与审计，不参与 SA 的执行授权；SA 的执行授权由 MCP token 承担。RSI 的延迟预算里不允许出现一次跨广域网调用。
4. **SmartAccess 不做 RSI Intelligence。** 不实现候选生成、策略搜索、科研根因推理，不训练模型，不让 LLM 直接修改仪器控制代码。SmartAccess 内部不出现任何「提案生成器」；LLM 只在「AI 能力访谈」里产能力草稿，且必须逐条人工确认、草稿不可执行，不属于 Proposal 回路。
5. **Proposal 不等于生效。** Candidate 未通过 Edge Evaluation 不得 `approved`，未经 Canary 不得 `active`；确定性安全规则优先于任何提案。

### 2.3 通用性约束（三方共同遵守）

第一台 demo 只做一台仪器，但**所有契约必须按多仪器通用设计**，不允许把「单台」的假设写进 schema。

| 约束 | 含义 | 反例（禁止） |
| --- | --- | --- |
| ID 不透明 | 仪器、样品、run、case 的 ID 对其他仓库是黑盒字符串 | 在契约里用 `raman_01` 这种带类型的枚举 |
| 能力可扩展 | 动作用 `kind` + `parameters`（JSON Schema）描述，新增动作不改 schema | 为每类仪器加一个 `raman_params` 字段 |
| 解析按格式不按仪器 | parser 以数据格式为键，仪器只是元数据 | `parser: 元能极片电阻仪` |
| 风险级与仪器无关 | R0–R3 是动作属性，不是设备属性 | `instrument_type: hazardous` |
| 演进不破坏旧设备 | 新字段全部可选，旧 `anchors.yaml` 必须能加载 | 升级后老设备打不开 |

一句话：**单台仪器是第一个实例，不是设计前提。**

## 3. 运行时拓扑

### 3.1 部署形态

ScienceDiscovery 与 SmartAccess **同机双开**在仪器工位机上，SpecLabOS 在云端。

```text
┌──────────────────────────── 仪器工位机（Windows） ───────────────────────────┐
│                                                                              │
│  ┌────────────────────────────────────┐    ┌──────────────────────────────┐  │
│  │ ScienceDiscovery (Electron/Node)    │    │ SmartAccess (PyQt，单实例)     │  │
│  │  RSI Intelligence                   │    │  Edge Evolution Runtime      │  │
│  │                                      │    │                              │  │
│  │ Research / Instrument / Data Agent  │    │ Unified MCP Server (:7010)   │  │
│  │ Specialist · Skill · Memory          │◄──►│ Capability Store             │  │
│  │ 分析 · 根因 · 候选生成 · Proposal     │MCP │ Proposal Intake · Validation │  │
│  │ Artifact · Provenance                │    │ Anchor / Workflow Runtime    │  │
│  │                                      │    │ Executor · Observer          │  │
│  │                                      │    │ Data Collector · Parser      │  │
│  │                                      │    │ Edge Evaluation · Lifecycle  │  │
│  │                                      │    │ Trace & Evidence Bundle      │  │
│  └────────────────────────────────────┘    │ MCP Access Control           │  │
│                                            └──────────────┬───────────────┘  │
│                                                           │ Win32·X11/UIA/SDK │
│                                                    ┌──────▼────────┐        │
│                                                    │ 仪器上位机软件  │        │
│                                                    └───────────────┘        │
└──────────────────────────────────────────────────────────────────────────────┘
                              │
                    云端 SpecLabOS：任务 / 模板 / 数据归档 / 权限
```

### 3.2 为什么 MCP Server 放在桌面进程内

- 桌面进程已经持有运行时权威状态（orchestrator、anchor profile、trace writer、单实例锁）。独立进程会立刻引入状态分裂与双实例问题。
- 复用现有 `RuntimeFacade` 与 `EventBus`，MCP 工具只是另一层入口，不需要第二套业务逻辑。
- 现有 `smartaccess-edge` 进程保持不变，继续服务既有的 experiment trigger / UDP 场景，不承担 MCP。

## 4. 跨仓库接口

### 4.1 三种「方向」必须分开看

讨论接口时最容易混的三件事：

| 概念 | 含义 | 例子 |
| --- | --- | --- |
| **调用方向** | 谁发起请求 | SD 调 `execute_approved_workflow` |
| **服务提供方** | 谁是 server | SmartAccess 托管 MCP Server |
| **数据流向** | 事实从哪流到哪 | trace 从 SA 流向 SD |

一个接口的调用方向和数据流向可以相反。比如 `get_run_trace`：调用方向是 SD → SA，数据流向是 SA → SD。

### 4.2 接口总表（按调用方向）

| 接口 | 调用方向 | 服务提供方 | 协议 | 频率 |
| --- | --- | --- | --- | --- |
| Unified MCP（能力调用） | SD → SA | SmartAccess | MCP Streamable-HTTP（loopback） | 高频 |
| Improvement Proposal（提交改进提案） | SD → SA | SmartAccess | MCP tool `submit_proposal`（同步返回 12 项校验结果） | 低频 |
| Evaluation Result（返回工程验证结论） | SA → SD | SmartAccess | 随 `submit_proposal` 同步返回 intake 结论；M3 评测结果经只读工具取回 | 低频 |
| 进化请求 / 运行通知 | SA → SD | ScienceDiscovery | SD REST API 或 webhook，**不是 MCP** | 低频 |
| 任务 / 模板 / 状态 / trace / 数据归档 | SA ↔ SpecLabOS | SpecLabOS | 现有 REST + RabbitMQ + DataHub | 中频 |

### 4.3 为什么只有一个 MCP Server

**SmartAccess 是唯一的 MCP Server，ScienceDiscovery 是唯一的 MCP Client。** 两个接口的调用方向都是 SD → SA，这不是笔误，原因是：

1. **ScienceDiscovery 的产品形态是 MCP Client。** 它的能力模型是「连接外部 MCP server」，不是「对外暴露 MCP server」。让它反向做 server，等于在它里面再造一个工具平台。
2. **RSI 的循环发生在 SD 侧。** 分析、根因推理、候选搜索、提案生成、下一轮决策都由 SD 发起；SA 只接收提案、校验、做 Edge Evaluation、走审批与发布。所以是 SD 调 SA。
3. **一个 server、一个 token、一套错误模型。** 双 MCP server 会带来双份鉴权、双份版本协商、双份可观测性，收益却很低。

**反向通道确实存在，但不用 MCP。** SA 需要「请求进化」或「通知运行完成」时，走 ScienceDiscovery 现成的 REST API（`POST /api/sessions/:id/runs`）或一个 webhook。这条通道是低频、松耦合的，失败不应阻塞站端执行。

### 4.4 Unified MCP（SD 调 SA）

- 传输：Streamable-HTTP，绑定 `127.0.0.1:7010`，不监听外网。
- 鉴权：本地随机 token，首次启动写入 `workspace/station/mcp_token`，ScienceDiscovery 配置时读取。
- 工具面：14 个工具，分 instrument / workflow / data / evidence / evolution 五组，字段级规格见开发 PRD 与 `interfaces.md` §16、§19。
- 副作用标注：每个工具声明 `readOnlyHint` / `destructiveHint` / `idempotentHint`，让 SD 的治理层无需定制代码即可套用权限策略。
- 版本：`schema_version` 从 1 开始，同一大版本内只允许加字段，不允许改语义。

### 4.5 Improvement Proposal（SD 提交，SA 校验）

调用方向仍是 SD → SA，但语义与能力调用不同：这是**提案校验与入队**，不是**能力调用**。
候选不是「配置文件」，而是带证据、带基线、带白名单 mutation 的提案（字段全表见 `interfaces.md` §19）：

```yaml
proposal_id: prop_20261130_001
source_system: science_discovery
artifact_type: anchor            # anchor | workflow | parser（白名单）
artifact_id: 氟基-2236实验室-元能极片电阻仪-01
base_revision: sha256:4a11...    # 必须等于当前产物内容哈希
mutation:                       # 结构化 op 列表，按 artifact 白名单；不接受整份 YAML，更不接受代码
  - { op: set_observe_region, anchor_id: start_run, region: { x: 0.31, y: 0.42, width: 0.08, height: 0.04 } }
target_revision: sha256:9f2c...  # 可选提示；服务端重算，不一致即拒绝
evidence_refs:                   # 每条都必须能在站端解析并校验
  - { kind: evidence_bundle, ref: "sha256:..." }
  - { kind: eval_case, ref: windows_calculator_ocr }
evaluation_requirements: { min_cases: 5, metrics: [task_success_rate], safety_gates: [evidence_complete] }
risk_level: R1                   # 低于服务端推算即拒绝
rationale: "观测区在 1920×1080 下漏掉状态栏右侧。"
created_at: "2026-11-30T10:00:00+08:00"
```

SmartAccess 服务端做四件事，缺一不可：**校验 schema 与白名单 → 核对 base_revision 未过期 → 确定性应用 mutation 并重算 target_revision → 逐条验证证据可追溯**。
`rationale` 只作解释，不作为任何安全判断的依据；`risk_level` 以服务端推算为准。

**提案不等于生效。** `submit_proposal` 只把提案落盘为 `candidate`（或 `rejected`）；真正生效要经过 Edge Evaluation、人工批准、canary 三道关（见 `interfaces.md` §21）。

### 4.6 MCP 访问授权（SD → SA）

v2.1 起，`execution_grant` 从架构中移除。SpecLabOS 不再签发执行凭据；SA 的执行授权由 Unified MCP 的访问控制承担。

- **连接层**：MCP 只绑 loopback（`127.0.0.1:7010`），调用方必须持有正确 Bearer token（`<workspace>/station/mcp_token`，0600，可轮换）。
- **执行层**：`prepare_run(workflow, parameters?, mode?)` 做工作流/锚点/能力/参数校验与预检，`execute_approved_workflow(run_id)` 复核 revision 与运行锁后真跑；两段式执行、运行锁、revision 校验、R2 人工确认、R3 不自主执行保持不变。
- **身份**：SA 不区分调用方是哪个 SD 实例或哪个人；MCP 连接层只证明「持有 token」。审计依赖 MCP 调用记录（`trace_id`）+ run trace 的 `workflow_revision` / `anchors_revision` / `capability_revision`。
- **风险与缓解**：token 泄露 = 执行权泄露；loopback 只限制网络暴露，不限制本机进程。缓解：token 文件 0600、支持轮换、调用日志只记元数据、R2 人工确认、R3 不自主执行。

### 4.7 现有 SpecLabOS 链路

保持不变，只做增量：

- 新增 `evidence_bundle` 上报端点（可选，失败不阻塞现有补传）。
- `run_trace.jsonl` 新增字段对旧平台透明：平台不认识的字段忽略即可。
- 模板发布仍只接收标准化后的简化 workflow，不因 capability 引入而改变。

## 5. 数据与事实流

### 5.1 执行流

```text
SD 会话（科研意图）
  → 实验 Manifest（sample × instrument × protocol × parameters × acceptance）
  → SD 调 prepare_run(workflow, parameters, mode)
  → SA 校验：窗口存在 / 锚点可定位 / 动作在能力内 / 参数在范围 / 风险级允许
  → SD 调 execute_approved_workflow
  → SA 执行 → 每步写 run_trace.jsonl
  → SA 产出 evidence bundle
  → SD 取回 trace + bundle，做分析与解释
```

### 5.2 数据流

```text
仪器输出文件
  → SmartAccess Data Collector（监听 / 哈希 / 只读入库）
  → Data Asset Manifest（raw hash × instrument × sample × run × parser）
  → Parser Registry（版本化解析）
  → Schema 校验 + QC 闸门
  → SD Data Agent（解释）
  → Artifact + Provenance（SD）
  → 归档副本 → SpecLabOS
```

### 5.3 事实流

`run_trace.jsonl` 是唯一事实源。三类消费者各取所需：

| 消费者 | 用途 | 读取方式 |
| --- | --- | --- |
| ScienceDiscovery | 分析、根因推理、生成 Improvement Proposal、依据 Evaluation Result 决定下一轮 | MCP `get_run_trace` / `get_evidence_bundle` / `submit_proposal` |
| SpecLabOS | 审计、报表 | 现有补传链路 |
| SmartAccess 自身 | 确定性失败归因、基线采集、Proposal 校验、Edge Evaluation | 本地直读 |

## 6. 版本与兼容

| 对象 | 版本策略 | 兼容规则 |
| --- | --- | --- |
| MCP 工具 schema | `schema_version` 整数 | 同大版本只加字段；删字段或改语义必须升大版本并双写一个周期 |
| `instrument_capability.yaml` | `schema_version` | 同上 |
| `anchors.yaml` / `workflow.yaml` | 内容哈希 `revision` | 只做加法，旧文件必须能加载 |
| `run_trace.jsonl` | 字段级 additive | 旧行可解析，新字段缺省为 `null` |
| Improvement Proposal / Evaluation Result | `schema_version` | 同上；新增字段可选，语义不变 |
| 提案 mutation | 结构化 op 列表，按 artifact 白名单 | 新增 op 必须同时提供白名单条目；旧版本遇到未知 op 必须**拒绝**而不是跳过 |

契约测试是唯一闸门：SmartAccess 的契约测试必须加载 `docs/contracts/examples/` 全部样例；ScienceDiscovery 侧的 MCP client 测试必须使用录制的 fixture，禁止对着未冻结的 schema 写断言。

## 7. 失效与降级

| 故障 | 行为 | 用户可见 |
| --- | --- | --- |
| ScienceDiscovery 未运行 | SmartAccess 全部现有功能正常；MCP 端点仍就绪 | 无 |
| MCP 连接中断（执行中） | SmartAccess 继续跑完当前运行，事件本地缓冲；SD 重连后用 `get_run_trace` 补齐 | SD 侧提示「正在补齐事实」 |
| MCP token 缺失 / 错误 | 拒绝调用，返回 `401 UNAUTHORIZED` | SA 提示检查 MCP 连接 / token |
| SpecLabOS 断连 | 沿用现有 outbox 重试与本地模板副本 | 现有行为不变 |
| 能力描述与实际界面不符 | 执行前校验失败，转人工 | 阻塞确认弹窗 |

## 8. 安全与治理

### 8.1 动作风险分级

| 级别 | 定义 | 自主性 |
| --- | --- | --- |
| R0 | 只读（截图、OCR、读状态） | 全自动 |
| R1 | 可逆的界面动作（切换标签、输入参数） | 全自动，需 MCP 访问 |
| R2 | 改变设备状态（启动测量、切换模式） | 需 MCP 访问 + 人工确认 |
| R3 | 物理危险（激光、加热、运动、化学） | v1 完全排除在自主之外 |

### 8.2 明确排除

- 校准的执行与判定（涉及计量合规与保修），即使厂商提供自动化接口，v1 也只做「记录与提醒」。
- 任何绕过 `execute_approved_workflow` 的执行入口。
- 任何在线修改 `R2`/`R3` 动作定义的通路。
- SmartAccess 内任何形式的候选生成、LLM 提案、策略搜索或「自动开始进化」；RSI Intelligence 只在 ScienceDiscovery。
- 任何以 Python / Shell / 可执行代码形式提交的 mutation；Proposal 只接受声明式 op。
- Candidate 未通过 Edge Evaluation 直接 `approved`，或未经 Canary 直接 `active`。

### 8.3 审计

每次执行必须记录 `trace_id`、`workflow_revision`、`anchors_revision`、`capability_revision`、`mode`（live / shadow）。审计字段进入 trace，随 evidence bundle 一起固化。

## 9. 协作节奏

| 事项 | 频率 | 参与方 | 产出 |
| --- | --- | --- | --- |
| 契约 RFC | 按需 | SA + SD | `docs/contracts/` 变更 + 版本号 |
| 联调 | 双周 | SA + SD | 端到端录像 + 问题清单 |
| 平台对齐 | 月度 | SA + SpecLabOS | 业务数据 / 审计接口与字段映射确认 |
| RSI 评审 | 每季度 | 三方 | 进化报告与基线更新 |

契约变更流程：RFC（问题描述 + 字段表 + 兼容性说明）→ 双方评审 → 落 `docs/contracts/examples/` → 双方契约测试通过 → 发布。

## 10. 术语表

| 术语 | 含义 |
| --- | --- |
| Anchor | 可操作区域，含动作区与可选观测区 |
| Capability | 仪器「能做什么」的结构化描述，含动作、参数、约束、风险级 |
| Experiment Manifest | 一次实验的完整绑定：样品 × 设备 × 协议版本 × 参数 × 验收标准 |
| Evidence Bundle | 一次运行的全部证据（trace、截图、OCR 裁剪、解析结果）的内容寻址包 |
| MCP 访问授权 | 通过 Unified MCP 的 Bearer token 获得的执行授权；token 是唯一执行授权边界 |
| Edge Evolution Runtime | SmartAccess 内负责 Proposal 校验、Edge Evaluation、生命周期与安全发布的运行时；不是 RSI Intelligence |
| RSI Intelligence | ScienceDiscovery 内负责分析、根因推理、候选生成与策略搜索的部分；SmartAccess 不实现 |
| Improvement Proposal | SD 向 SA 提交的结构化改进提案：基线 revision + 白名单 mutation + 可追溯证据 + 评测要求 |
| Evaluation Result | SA 对 candidate 的工程验证结论：指标对比、回归、安全门、`PASS/FAIL/INSUFFICIENT_EVIDENCE/REQUIRES_HUMAN_REVIEW` |
| Candidate / Validated / Approved / Canary / Active | Evolution 生命周期状态；Candidate 不生效，Active 必须经过 Evaluation、批准与 Canary |
| RSI Case（Evaluation Case） | 可重放的评测用例，含种子证据与期望结果；由 SA 从真实运行固化，供 Edge Evaluation 与 SD 的 RSI 循环共用 |
| Shadow Run | 不产生真实动作的运行，用于评分与回归 |
| Canary | 小样本真机验证，通过后才全量生效 |
