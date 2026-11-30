# AI-Native Scientific Station：三仓库总体方案

> 本文档定义 SmartAccess、ScienceDiscovery、SpecLabOS 三个仓库在「站端 RSI」产品中的职责、权威边界、接口与协作方式。
> SmartAccess 侧的产品与开发细节分别见 [产品 PRD](../PRD-station-intelligence.zh-CN.md) 与 [开发 PRD](../DEV-PRD-station-intelligence.zh-CN.md)。

## 1. 一句话定位

**AI-Native Scientific Station**：科研人员用自然语言提出实验任务，AI 理解设备、编排实验、执行操作、解析数据，并把真实实验结果反馈给科研人员。

三个仓库各管一段，不重叠、不互相替代：

| 仓库 | 角色 | 一句话职责 |
| --- | --- | --- |
| ScienceDiscovery | 科研智能层 | 理解意图、设计实验、解释数据、运行 RSI |
| SmartAccess | 站端能力与执行层 | 描述设备能力、受控执行、采集数据、记录事实 |
| SpecLabOS | 业务与治理层 | 用户、样品、预约、权限、审计、任务与模板治理 |

## 2. 职责与权威边界

### 2.1 权威矩阵

「权威」指谁说了算、谁的数据是 source of truth。其他方只能读取或订阅，不能反向覆盖。

| 领域 | 权威方 | 其他方关系 |
| --- | --- | --- |
| 科研会话、假设、分析报告、RSI 搜索过程 | ScienceDiscovery | SmartAccess 提供事实与执行结果，不解释科学 |
| 仪器能力描述、锚点、工作流、执行事实 | SmartAccess | ScienceDiscovery 只能读取 capability 与 trace，不能直接改 |
| 用户、项目、样品、预约、ACL、审计 | SpecLabOS | 两者都校验其签发的凭据，不自建账号体系 |
| 原始数据文件 | SmartAccess（站端只读原始库） | SpecLabOS 保留归档副本，ScienceDiscovery 通过 manifest 引用 |
| 模板与任务下发 | SpecLabOS | SmartAccess 执行；ScienceDiscovery 不参与平台任务回路 |

### 2.2 三条不可越界的硬约束

1. **SmartAccess 不做 Agent。** 设备 Agent、数据 Agent、工作流 Agent 一律是 ScienceDiscovery 的 Specialist（角色 + 技能 + 工具域）。SmartAccess 保持确定性、可审计、可回滚。
2. **ScienceDiscovery 不碰坐标。** 工具面不提供任何「按坐标点击」的能力；只有 `resolve_anchor` 返回候选与置信度，执行必须走 `execute_approved_workflow`。
3. **SpecLabOS 不进高频回路。** 它签发执行凭据、回收事实，不参与 RSI 迭代。RSI 的延迟预算里不允许出现一次跨广域网调用。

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
│  │                                      │    │                              │  │
│  │ Research / Instrument / Data Agent  │    │ Unified MCP Server (:7010)   │  │
│  │ Specialist · Skill · Memory          │◄──►│ Capability Store             │  │
│  │ Evolve · Artifact · Provenance       │MCP │ Anchor / Workflow Runtime    │  │
│  │                                      │    │ Executor · Observer          │  │
│  │                                      │    │ Data Collector · Parser      │  │
│  │                                      │    │ Trace & Evidence Bundle      │  │
│  └────────────────────────────────────┘    │ Grant Verifier               │  │
│                                            └──────────────┬───────────────┘  │
│                                                           │ Win32/UIA/SDK/OCR │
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
| RSI Proposal（提交提案） | SD → SA | SmartAccess | MCP tool `submit_proposal` | 低频 |
| 进化请求 / 运行通知 | SA → SD | ScienceDiscovery | SD REST API 或 webhook，**不是 MCP** | 低频 |
| Execution Grant | SpecLabOS → SA | SpecLabOS（签发）/ SmartAccess（校验） | HTTP + 签名凭据 | 每次执行 |
| 任务 / 模板 / 状态 / trace / 数据归档 | SA ↔ SpecLabOS | SpecLabOS | 现有 REST + RabbitMQ + DataHub | 中频 |

### 4.3 为什么只有一个 MCP Server

**SmartAccess 是唯一的 MCP Server，ScienceDiscovery 是唯一的 MCP Client。** 两个接口的调用方向都是 SD → SA，这不是笔误，原因是：

1. **ScienceDiscovery 的产品形态是 MCP Client。** 它的能力模型是「连接外部 MCP server」，不是「对外暴露 MCP server」。让它反向做 server，等于在它里面再造一个工具平台。
2. **RSI 的循环发生在 SD 侧。** 搜索、变异、评分提案都由 SD 发起；SA 只是接收提案、做影子评测、走审批。所以是 SD 调 SA。
3. **一个 server、一个 token、一套错误模型。** 双 MCP server 会带来双份鉴权、双份版本协商、双份可观测性，收益却很低。

**反向通道确实存在，但不用 MCP。** SA 需要「请求进化」或「通知运行完成」时，走 ScienceDiscovery 现成的 REST API（`POST /api/sessions/:id/runs`）或一个 webhook。这条通道是低频、松耦合的，失败不应阻塞站端执行。

### 4.4 Unified MCP（SD 调 SA）

- 传输：Streamable-HTTP，绑定 `127.0.0.1:7010`，不监听外网。
- 鉴权：本地随机 token，首次启动写入 `workspace/station/mcp_token`，ScienceDiscovery 配置时读取。
- 工具面：14 个工具，分 instrument / workflow / data / evidence 四组，字段级规格见开发 PRD。
- 副作用标注：每个工具声明 `readOnlyHint` / `destructiveHint` / `idempotentHint`，让 SD 的治理层无需定制代码即可套用权限策略。
- 版本：`schema_version` 从 1 开始，同一大版本内只允许加字段，不允许改语义。

### 4.5 RSI Proposal（SD 提交，SA 审批）

调用方向仍是 SD → SA，但语义与能力调用不同：这是**提案入队**，不是**能力调用**。

RSI 产生的候选不是「配置文件」，而是带证据的提案：

```yaml
proposal_id: prop_20261130_001
artifact: anchor            # anchor | workflow | parser
target_revision: sha256:9f2c...
base_revision: sha256:4a11...
mutation:                   # 结构化 diff，不是整份文件
  - op: shift_region
    anchor_id: start_run
    observe_region: { dx: 0.004, dy: -0.002 }
evidence:
  scorecard: scorecard.station_v1@sha256:...
  cases: { train: 24, gate: 8, test: 8 }
  paired: { wins: 9, losses: 1, ties: 6, p: 0.021, verdict: established }
risk_class: R1
rollback_to: sha256:4a11...
```

SmartAccess 只接受结构化 mutation，不接受「整份 YAML 覆盖」。这样 diff 可审、可回滚、可追溯。

**提案不等于生效。** `submit_proposal` 只把它放进审批队列；真正生效要经过影子评测、人工批准、canary 三道关（见开发 PRD 的 RSI 状态机）。

### 4.6 Execution Grant（SpecLabOS → SA）

每次真实执行前必须持有有效凭据。凭据回答四个问题：谁批准、对哪台设备、用哪个 workflow revision、参数允许什么范围。

```json
{
  "grant_id": "grant_20261130_0007",
  "subject": "user:zhangsan",
  "instrument_id": "氟基-2236实验室-元能极片电阻仪-01",
  "workflow_revision": "sha256:4a11...",
  "parameters": { "voltage": { "min": 0.0, "max": 5.0 } },
  "scope": ["execute"],
  "issued_at": "2026-11-30T09:12:00+08:00",
  "expires_at": "2026-11-30T11:12:00+08:00",
  "approver": "user:lisi",
  "signature": "HS256:..."
}
```

校验顺序：签名 → 有效期 → 设备匹配 → revision 匹配 → 参数范围 → 作用域。任一失败则拒绝执行，且不产生部分执行。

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
  → SpecLabOS 签发 execution_grant
  → SD 调 prepare_run(grant, workflow_revision)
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
| ScienceDiscovery | 分析、RSI 评分 | MCP `get_run_trace` / `get_evidence_bundle` |
| SpecLabOS | 审计、报表 | 现有补传链路 |
| SmartAccess 自身 | 失败归因、基线对比 | 本地直读 |

## 6. 版本与兼容

| 对象 | 版本策略 | 兼容规则 |
| --- | --- | --- |
| MCP 工具 schema | `schema_version` 整数 | 同大版本只加字段；删字段或改语义必须升大版本并双写一个周期 |
| `instrument_capability.yaml` | `schema_version` | 同上 |
| `anchors.yaml` / `workflow.yaml` | 内容哈希 `revision` | 只做加法，旧文件必须能加载 |
| `run_trace.jsonl` | 字段级 additive | 旧行可解析，新字段缺省为 `null` |
| 提案 mutation | 结构化 op 列表 | 新增 op 需同时提供 ignore 规则，旧版本遇到未知 op 必须拒绝而不是跳过 |

契约测试是唯一闸门：SmartAccess 的契约测试必须加载 `docs/contracts/examples/` 全部样例；ScienceDiscovery 侧的 MCP client 测试必须使用录制的 fixture，禁止对着未冻结的 schema 写断言。

## 7. 失效与降级

| 故障 | 行为 | 用户可见 |
| --- | --- | --- |
| ScienceDiscovery 未运行 | SmartAccess 全部现有功能正常；MCP 端点仍就绪 | 无 |
| MCP 连接中断（执行中） | SmartAccess 继续跑完当前运行，事件本地缓冲；SD 重连后用 `get_run_trace` 补齐 | SD 侧提示「正在补齐事实」 |
| execution_grant 缺失 / 过期 | 拒绝执行，返回 `PERMISSION_DENIED`，不产生部分执行 | SA 弹审批提示 |
| SpecLabOS 断连 | 沿用现有 outbox 重试与本地模板副本 | 现有行为不变 |
| 能力描述与实际界面不符 | 执行前校验失败，转人工 | 阻塞确认弹窗 |

## 8. 安全与治理

### 8.1 动作风险分级

| 级别 | 定义 | 自主性 |
| --- | --- | --- |
| R0 | 只读（截图、OCR、读状态） | 全自动 |
| R1 | 可逆的界面动作（切换标签、输入参数） | 全自动，需 grant |
| R2 | 改变设备状态（启动测量、切换模式） | 需 grant + 人工确认 |
| R3 | 物理危险（激光、加热、运动、化学） | v1 完全排除在自主之外 |

### 8.2 明确排除

- 校准的执行与判定（涉及计量合规与保修），即使厂商提供自动化接口，v1 也只做「记录与提醒」。
- 任何绕过 `execute_approved_workflow` 的执行入口。
- 任何在线修改 `R2`/`R3` 动作定义的通路。

### 8.3 审计

每次执行必须记录 `grant_id`、`workflow_revision`、`anchors_revision`、`mode`（live / shadow）。审计字段进入 trace，随 evidence bundle 一起固化。

## 9. 协作节奏

| 事项 | 频率 | 参与方 | 产出 |
| --- | --- | --- | --- |
| 契约 RFC | 按需 | SA + SD | `docs/contracts/` 变更 + 版本号 |
| 联调 | 双周 | SA + SD | 端到端录像 + 问题清单 |
| 平台对齐 | 月度 | SA + SpecLabOS | grant 接口与字段映射确认 |
| RSI 评审 | 每季度 | 三方 | 进化报告与基线更新 |

契约变更流程：RFC（问题描述 + 字段表 + 兼容性说明）→ 双方评审 → 落 `docs/contracts/examples/` → 双方契约测试通过 → 发布。

## 10. 术语表

| 术语 | 含义 |
| --- | --- |
| Anchor | 可操作区域，含动作区与可选观测区 |
| Capability | 仪器「能做什么」的结构化描述，含动作、参数、约束、风险级 |
| Experiment Manifest | 一次实验的完整绑定：样品 × 设备 × 协议版本 × 参数 × 验收标准 |
| Evidence Bundle | 一次运行的全部证据（trace、截图、OCR 裁剪、解析结果）的内容寻址包 |
| Execution Grant | 业务系统签发的短时执行凭据 |
| RSI Case | 可重放的评测用例，含种子证据与期望结果 |
| Shadow Run | 不产生真实动作的运行，用于评分与回归 |
| Canary | 小样本真机验证，通过后才全量生效 |
