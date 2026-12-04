# SmartAccess 站端智能 开发 PRD

> 版本：v2.0 规划稿 · 2026-11-30
> 上游：[三仓库总体方案](architecture/ai-native-station-overview.zh-CN.md) · [产品 PRD](PRD-station-intelligence.zh-CN.md)
> 执行顺序：[分阶段里程碑](roadmap/station-rsi-milestones.zh-CN.md)

## 0. 怎么用这份文档

- **按里程碑组织**：每个阶段是一个可交付增量，读完一节就能开工，不需要先读完后面。
- **每节固定五段**：目标 / 交付物 / 任务分解 / 接口变更 / 测试与退出标准。
- **字段级契约放在附录**：正文只写「这一阶段要新增哪些字段」，查字段去附录 A。
- **顺序**：M0（1 周薄切片）→ M1 MCP（4–6 周）→ M2 数据（4–6 周）→ M3 Edge Evolution Runtime（6–8 周）→ M4（SD 主导，SA 提供执行）。

**边界（贯穿全文）**：RSI Intelligence（分析、根因推理、候选生成、策略搜索、下一轮决策）属于 ScienceDiscovery；SmartAccess 只实现 Edge Evolution Runtime——Proposal 校验、确定性 mutation、Edge Evaluation、审批 / Canary / 回滚、确定性失败分类。下文凡是「提案 / 候选」均指 SD 提交的 Improvement Proposal，SmartAccess 不生成它们。

**为什么 MCP 排在第一个大阶段**：MCP 是 SD 与 SA 之间唯一的通道，早一天通，后面每个阶段都能拿到真实反馈；而且 MCP 的工具面一旦定型，契约就被迫稳定，反过来约束后面的设计。

## 1. 通用性约束（贯穿所有阶段）

第一台 demo 只做一台仪器，但**所有契约按多仪器通用设计**，不允许把「单台」的假设写进 schema。

| 约束 | 做法 | 禁止 |
| --- | --- | --- |
| ID 不透明 | 仪器 / 样品 / run / case 的 ID 对其他仓库是黑盒字符串 | 契约里出现带类型的枚举 ID |
| 能力可扩展 | 动作用 `kind` + `parameters`（JSON Schema）描述 | 为某类仪器加专用顶层字段 |
| 解析按格式 | parser 以数据格式为键，仪器只是元数据 | `parser: <仪器名>` |
| 风险级与仪器无关 | R0–R3 是动作属性 | `instrument_type: hazardous` |
| 只做加法 | 新字段全部可选，旧文件必须能加载 | 升级后老设备打不开 |

**首期实现允许的「不通用」**：只接一台仪器、只实现一个 parser、只跑一种数据格式。但这些都体现在**实例数据**里，不体现在**契约**里。

## 2. 代码结构总览

```text
src/smartaccess/
├── station/                          # 站端能力层
│   ├── mcp_server.py                 # MCP 端点生命周期
│   ├── mcp_call_log.py               # 工具调用元数据日志（环形 200 + JSONL）   ✅ v1.5.0 M-UI
│   ├── mcp_tools.py                  # 15 个工具的注册、schema、错误映射
│   ├── capability.py                 # 能力描述：模型、加载、校验
│   ├── capability_interview.py       # AI 访谈：扫描 → 草稿 → 人工确认
│   ├── evidence.py                   # evidence bundle 打包
│   └── config_store.py               # station_config 版本库 + golden baseline
├── runtime/evolution/                # Edge Evolution Runtime（不是 RSI Intelligence）
│   ├── proposals.py                  # Proposal intake：12 项 check、服务端 target_revision、落盘  ✅ v1.5.0
│   ├── store.py                      # workspace/evolution/proposals 写后只读存储         ✅ v1.5.0
│   ├── mutations/                    # 按 artifact 白名单的确定性 op 应用（anchor / workflow / parser） ✅ v1.5.0
│   ├── cases.py                      # rsi_case 固化 / 加载（含录制截图 frames/）、dataset_revision  ✅ v2.1.0
│   ├── evaluation/                   # scorecard · 配对符号检验 · 引擎 / 队列 · 三类评测器  ✅ v2.1.0
│   │   ├── _measure.py               #   离线运行 → 度量（workflow / anchor 共用口径）
│   │   ├── workflow_case.py          #   脚本化 OCR 重放（M3-5）
│   │   ├── anchor_case.py            #   录制截图 shadow_replay，按各自观测区裁剪 OCR（M3-8）
│   │   └── parser_case.py            #   golden 集离线重算，逐字段比对（M3-8）
│   ├── lifecycle.py                  # 审批与生命周期状态机（追加式审计；→ canary 后触发 settle）  ✅ v2.1.0
│   ├── rollout.py                    # 灰度 + 回滚 + 启动恢复；parser：激活升 patch / golden 校验 / 退役  ✅ v2.1.0
│   └── service.py                    # EvolutionService：Facade 持有的组合根               ✅ v1.5.0
├── data_intelligence/                # 数据智能层
│   ├── manifest.py                   # data_asset_manifest
│   ├── raw_store.py                  # 内容寻址只读原始库
│   ├── parser_registry.py            # 版本化 parser 注册表（unregister / next_patch / RETIRED）
│   ├── golden.py                     # parser golden 集：加载、样例哈希、字段比对             ✅ v2.1.0
│   ├── qc.py                         # schema 校验 + QC 闸门
│   ├── service.py                    # 入库 → 解析 → QC → 回写 manifest；reparse_all 全量重建
│   ├── collector_sink.py             # 数据采集监听器 → 自动入账（asset_sink）
│   └── parsers/                      # 声明式 parser 的引擎（spectrum_csv）
├── desktop/                          # 桌面端（M-UI：不加导航页 / 标签页；M3 新增唯一导航页「进化」）
│   ├── shell/main_window.py          # 顶栏「AI 接管」状态点 + 右侧面板 MCP 一行       ✅ v1.5.0
│   ├── pages/settings_page.py        # 「AI 接管（Unified MCP）」分组：启停 / 地址 / token / 调用记录  ✅ v1.5.0
│   ├── pages/calibration_page.py     # 「AI 识别能力」入口 + 设备能力徽标 / 「能力详情…」  ✅ v2.0.1
│   ├── pages/monitoring_page.py      # 空跑开关 / 可折叠运行上下文 / 失败归因 / 导出证据包  ✅ v2.0.1
│   ├── pages/dashboard_page.py       # 离线评测卡：运行全部 / 采集基线 / 已有基线       ✅ v1.5.0
│   ├── pages/data_page.py            # 复算校验（只读）                                 ✅ v1.5.0
│   └── widgets/capability_dialogs.py # AI 识别能力两阶段向导 + 能力详情 QDialog          ✅ v2.0.1
├── eval/                             # 可执行评测
│   ├── runner.py                    # 加载 case、真跑工作流、汇总结果
│   ├── criteria.py                  # pass_criteria -> 检查函数
│   └── baseline.py                  # 重复采样、按设备聚合、稳定性判定
├── cli/                              # 命令行
│   ├── eval.py                       # smartaccess-eval
│   └── data.py                       # smartaccess-data
└── shared/contracts/
    ├── capability.py                 # 新增
    ├── data_asset.py                 # 新增
    ├── revision.py                   # 内容哈希
    └── evolution/                    # 跨仓库契约：improvement_proposal / evaluation_result / lifecycle  ✅ v1.5.0
```

**改造既有文件**

| 文件 | 改动 | 所属阶段 |
| --- | --- | --- |
| `shared/contracts/run_trace.py` | 加 7 个可选字段 | M0 |
| `shared/contracts/anchors.py` | 加 `grounding` / `validation` / `risk_class` | M0 |
| `shared/contracts/workflow.py` | `metadata` 加 `revision` / `experiment_id` / `failure_policy` | M0 |
| `runtime/orchestration/orchestrator.py` | 支持 `mode`、写新字段、失败归因 | M0 + M1 |
| `runtime/application/run_session_service.py` | trace writer 写 revisions | M0 |
| `runtime/application/facade.py` | 暴露 MCP 所需入口；持有 McpServerHandle，`mcp_status / apply_mcp_settings / regenerate_mcp_token / mcp_recent_calls`；`start_shadow_dry_run / failure_attributions / run_context_summary / export_evidence_bundle` | M1 + M-UI |
| `bootstrap/__init__.py` | `facade.start_mcp_server()`，不再丢弃句柄 | M-UI |
| `runtime/orchestration/orchestrator.py` | 归因那一刻的 `failure_confidence / failure_reason / failure_evidence` 一并写进 trace | M-UI |
| `shared/config/settings.py` | mcp 配置（evolution 当前无独立配置，走工作区目录） | M1 |
| `desktop/pages/` | M-UI：设置页 MCP 分组、校准页 AI 识别能力、监控页空跑开关 / 归因 / 证据包、概览离线评测、数据页复算校验 | M2 + M-UI；进化页随 M3 |

---

## 3. M0 可测量底座（1 周，可与 M1 并行）

### 3.1 目标

把 `run_trace.jsonl` 从「日志」变成「可配对比较的证据」。**这是唯一不能跳过的一步**：没有 revision 与 case_id，M3 的统计检验无从谈起。

### 3.2 交付物

- 7 个新 trace 字段 + 3 个新 anchors 字段 + 3 个新 workflow metadata 字段
- `compute_revision()` 内容哈希工具
- evidence bundle 打包器
- 失败归因器（7 类）
- 可执行 eval harness + `smartaccess-eval` CLI
- 首份基线数据（20–30 case）

### 3.3 任务分解

| 编号 | 任务 | 文件 | 做法 | 验收 |
| --- | --- | --- | --- | --- |
| M0-1 | 契约扩展 | `shared/contracts/{run_trace,anchors,workflow}.py` | 全部加可选字段，带默认值 | v1.3.1 样例文件仍能加载；round-trip 通过 |
| M0-2 | revision 哈希 | 新增 `shared/contracts/revision.py` | YAML 规范化（排序键、去注释）后 sha256 | 字段顺序不同 → 哈希相同；值不同 → 不同 |
| M0-3 | evidence bundle | 新增 `station/evidence.py` | `manifest.json + trace + screenshots + ocr + derived` | 打包→解包→逐文件哈希一致 |
| M0-4 | 失败归因 | 新增 `runtime/orchestration/failure_classifier.py` | 纯函数 `classify_failure(record, shots, capability)` | 7 类各一条合成用例 |
| M0-5 | eval harness | 新增 `eval/runner.py`、`eval/criteria.py` | 把 7 个 YAML 场景变成可执行用例；`inputs.ocr_script` 提供脚本化 OCR，离线真跑工作流 | 7 个 case 全绿 |
| M0-6 | CLI | 新增 `cli/eval.py`，注册 `smartaccess-eval` 入口 | `list` / `run` / `baseline` 三个子命令；`--json` 输出结构化结果 | 退出码 0/1/2；CI 可跑 |
| M0-7 | 基线采集 | 新增 `eval/baseline.py` | 按**设备**分组重复跑 case，聚合 pass_rate 与 trace 指标，输出 `baseline.json`；`stable` 由 CV<5% 判定 | 同 case 重跑指标偏差 < 5%；跨设备不混组 |

### 3.4 接口变更

无外部接口变更。内部契约变更全部向后兼容。

### 3.5 测试

- 契约：`tests/contract/test_contract_examples.py` 加新字段断言与 round-trip。
- 单元：`tests/runtime/test_revision.py`、`tests/runtime/test_failure_classifier.py`。
- 端到端：`tests/eval/` 跑 7 个场景。

### 3.6 退出标准

- `smartaccess-eval run case_xxx` 输出 scorecard JSON。
- 任一历史 trace 都能算出 `revisions` 三元组。
- Evidence bundle 可校验、可复现。

### 3.7 与其他仓库的联调点

无。M0 是纯内部工作。

---

## 4. M1 能力与 MCP（4–6 周）

### 4.1 目标

让 ScienceDiscovery 能发现设备、理解能力、校验工作流、受控执行、取回事实——**且工具面中不存在任何坐标级操作**。

### 4.2 交付物

- `instrument_capability.yaml` 契约与加载器
- MCP 访问鉴权（Bearer token）
- MCP Server（loopback，可开关）+ 15 个工具
- 运行时支持 `mode` 与运行锁
- AI 访谈（能力草稿）
- 与 ScienceDiscovery 的端到端联调

### 4.3 任务分解

| 编号 | 任务 | 文件 | 做法 | 验收 | 状态 |
| --- | --- | --- | --- | --- | --- |
| M1-1 | capability 契约 | `shared/contracts/capability.py`、`station/capability.py` | 引用闭合校验、自动算 revision、拒绝 R3 进自主集 | 3 条负例：引用不存在 / R3 动作 / 参数越界 | ✅ v1.4.0 |
| M1-2 | grant 验签（v2.1 已移除） | `shared/contracts/grant.py`、`station/grant.py` | 原 HS256（PyJWT）六步验签；v2.1 起改为 MCP 访问鉴权（Bearer token） | 错 token / 无 token → `401 UNAUTHORIZED` | ✅ v1.4.0；v2.1 supersede：grant 移除，改为 MCP 访问鉴权 |
| M1-3 | MCP 骨架 | `station/mcp_server.py` | `FastMCP` + Streamable-HTTP，`127.0.0.1:7010`，静态 Bearer token | 关闭开关时零开销；错 token 返回 401 | ✅ v1.4.0 |
| M1-4 | instrument 组 | `station/mcp_tools.py` | 5 个只读工具 | `resolve_anchor` 只返回候选，无点击能力 | ✅ v1.4.0 |
| M1-5 | workflow 组 | 同上 | 4 个工具；`execute` 校验 revision/占用/运行锁 | 无 token → `UNAUTHORIZED` 且零 UI 动作 | ✅ v1.4.0；v2.1 supersede：不再校验 grant |
| M1-6 | data + evidence 组 | 同上 | 2 + 3 个工具；`parse_data_asset` 在 M2 前固定 `UNAVAILABLE` | `get_run_trace` 支持游标 | ✅ v1.4.0 |
| M1-7 | 运行时改造 | `orchestrator.py`、`run_session_service.py`、`domain/run_session.py` | `RunContext`（mode / experiment_id / case_id / revisions）写进 trace；按仪器加锁；非 `live` 模式跳过执行器与确认栅栏 | 影子干跑不产生真实输入事件 | ✅ v1.4.0；v2.1 supersede：`grant_id` 移除 |
| M1-8 | AI 访谈 | `station/capability_interview.py`；向导 UI `desktop/widgets/capability_dialogs.py` | 扫描→截图→UIA→草稿→逐条确认→保存草稿 / 激活 | 草稿可存为 Draft | ✅ 引擎 v1.4.0（扫描 / 归一化 / 逐条确认 / 落盘 / 激活）；✅ 三阶段向导 UI v1.5.0（M-UI UI-2，见「M-UI」节） |
| M1-9 | 协议测试 | `tests/station/test_mcp_tools.py`、`tests/station/test_mcp_server.py` | 直打 toolset + `mcp` client 真连 Streamable-HTTP | 每工具 1 正例 + 1 错误码；工具面无坐标工具 | ✅ v1.4.0 |
| M1-10 | SD 联调 | 双方 | 配 custom MCP → 全链路 | 端到端录像；断连重连可补齐 | ⏳ 等 SD 排期；**前置就绪**：`smartaccess-mcp-rehearsal` 真实 transport 全链路 31 步 + 录制 fixture `docs/contracts/fixtures/mcp_rehearsal.json`（含断连补齐、cancel 两种语义、草稿拒绝、CONFLICT/NOT_FOUND/isError） |

**M1 实施备注（v1.4.0）**

- `mcp` 作为可选依赖 `smartaccess[mcp]`；`sse-starlette` 必须 `<3`（3.x 要求 `starlette>=0.49`，与 fastapi 0.116 的 `starlette<0.48` 冲突）。
- 参数范围只由 capability 的参数定义负责；v2.1 起 grant 的 `parameters` 范围约束已移除。
- `prepare_run.parameters` 以步骤 ID 为键：标量 = 该动作唯一参数，字典 = 按参数名。
- 运行锁是进程内的，按 `instrument_id`；UI 发起的活跃会话同样让 MCP 返回 `CONFLICT`。锁在会话终态后惰性回收，不依赖后台线程。
- `shadow_replay` 在 M3-7 影子执行器落地前被 `prepare_run` 拒绝；`shadow_dry_run` 已可用。
- 能力描述新增 `lifecycle: active|draft|deprecated`（缺省 `active` 兼容旧文件）。AI 访谈产出的草稿是 `draft`，`prepare_run` / `execute` 一律 `PRECONDITION_FAILED`；`validate_workflow` 只在 `warnings` 提示。`activate_capability` 做状态流转，「跑通 3 次回归才能激活」是产品层门禁，由 UI / 治理流程把关。
- 访谈引擎是四个纯函数 + 门面入口：`scan_instrument`（锚点表 + 整窗截图 + 裁剪 + 观测区 OCR + 可选 UIA，任何一步失败只降级）、`normalize_capability_draft`（丢未知锚点、夹紧风险级、修参数形状、补置信度，所有修正写进 rationale）、`apply_decisions`（`accept / modify / reject / exclude`，未全部处理不能保存，修改违反安全规则直接拒绝）、`save_capability` / `activate_capability`。UIA 读取基于可选的 `pywinauto`，**未在真机验证**。
- 联调前置（`station/mcp_rehearsal.py`）：同一套脚本既能起内嵌 stub 站点录制 fixture，也能用 `--url/--token-file` 打真实桌面端；联调当天只剩「换 token 跑一遍」。
- MCP 生命周期（v1.5.0 M-UI）：`bootstrap.run_desktop` 不再丢弃 `McpServerHandle`，统一由 `facade.start_mcp_server()` 持有；`facade.mcp_status()` 返回 `running / stopped / error` + `reason`，`apply_mcp_settings()` 保存即生效（写用户配置 → 改进程配置 → 停旧起新；**值未变且服务已在目标状态时不重启**，「已启用但未运行」时应用即重试），非 loopback 直接拒绝，端口冲突进入 `error` 并可改端口恢复（启动失败写 warning/error 日志），`regenerate_mcp_token()` 轮换工作区 token 文件并重启生效（`token_source = env` 时拒绝，`config` 时让位给文件 token）；进程环境变量覆盖界面设置时在 `warning` 里明示。每次工具调用经 `_envelope()` 记入 `station/mcp_call_log.py`（只记 tool / ok / error_code / trace_id / 耗时，不记参数、结果、token）。

### 4.4 接口变更

**新增对外接口（MCP Server）**：15 个工具（第 15 个 `get_evaluation_result` 随 M3-4 加入），规格见附录 B。

**新增跨仓库契约**：无。v2.1 起 `execution_grant` 已移除；MCP 访问由 SA 的 Bearer token 承担。

### 4.5 测试

- 协议：`tests/station/test_mcp_tools.py`。
- 安全：无 token / 错 token、越界参数、revision 不匹配、设备占用，各一条。
- 兼容：SD 未运行时既有功能 100% 可用（跑一遍现有测试集）。

### 4.6 退出标准

- SD 在无人工干预下完成「发现 → 校验 → 准备 → 执行 → 取证」。
- 工具面无坐标级操作。
- `SMARTACCESS_MCP_ENABLED=false` 时行为与 v1.3.1 完全一致。

### 4.7 与其他仓库的联调点

| 对方 | 联调内容 | 产出 |
| --- | --- | --- |
| ScienceDiscovery | custom MCP 配置、工具调用、断连重连 | 端到端录像 + 问题清单 |
| SpecLabOS | 业务数据 / 审计接口与字段映射 | 接口文档 + 联调记录 |

---

## 5. M2 数据智能（4–6 周）

### 5.1 目标

仪器产出的文件自动变成结构化、可复现、可解释的科学资产。

### 5.2 交付物

- 内容寻址只读原始库
- `data_asset_manifest`
- Parser Registry（版本化）+ 首个 parser
- Schema 校验与 QC 闸门
- `smartaccess-data reparse --all --verify`
- 数据页 UI + Provenance 对接

### 5.3 任务分解

| 编号 | 任务 | 文件 | 做法 | 验收 | 状态 |
| --- | --- | --- | --- | --- | --- |
| M2-1 | 原始库 | `data_intelligence/raw_store.py` | `data_assets/sha256/<ab>/<digest>`，写后只读，读时重算摘要 | 重复入库不产生新文件；改文件后校验失败 | ✅ v1.4.0 |
| M2-2 | manifest | `shared/contracts/data_asset.py`、`manifest.py` | 入库必写；缺 `instrument_id` 拒绝 | 缺字段拒绝入库；同 ID 不同内容 `asset_conflict` | ✅ v1.4.0 |
| M2-3 | parser registry | `parser_registry.py`、`parsers/spectrum_csv.py` | 声明式 `parser.yaml` 按 `id@version` 注册；引擎是代码；版本目录写后只读 | `(raw, ver, config) → output` 哈希稳定；示例文件与内置版本同步 | ✅ v1.4.0 |
| M2-4 | QC | `qc.py` | 输出模型（pydantic，发布为 JSON Schema）+ 引擎声明的业务规则；失败不阻塞入库 | 3 条负例：缺列 / 类型错 / 越界 | ✅ v1.4.0 |
| M2-5 | re-parse | `cli/data.py`、`service.reparse_all` | `reparse --all --verify`：每条解析记录从原始字节重算，与 manifest / 落盘输出三处哈希逐条比对；`--repair` 修复 | 全绿；样例光谱 output_hash 金标准测试 | ✅ v1.4.0 |
| M2-6 | 数据页 UI | `desktop/pages/data_page.py`、`viewmodels/data_page_vm.py`、`widgets/spectrum_plot.py` | 导航新增「数据资产」：资产列表（仪器过滤 + 搜索）+ 三标签（原始 / 解析 / QC）+ 解析 / 重新解析 + 入库文件 | 选中资产 → 原始标签 1 次点击「打开来源文件」/「原始库位置」；解析标签 1 次点击「打开解析结果」 | ✅ v1.4.0 |
| M2-7 | Provenance | 与 SD 约定字段映射 | manifest → Artifact | 报告结论可回溯到 raw hash | ⏳ 字段映射已写入 interfaces.md §17.7，等 SD 排期 |

**M2 实施备注（v1.4.0）**

- 流水线：`DataIntelligenceService.ingest_file → raw.put → manifest.save`；`parse(asset_id) → raw.read(校验摘要) → 引擎 → run_qc → output.json / qc.json → derived[] 回写 manifest`。接口与布局见 [interfaces.md §17–§18](contracts/interfaces.md)。
- `asset_id`：运行产物用确定性 ID `sha256("<session_id>/<relative_path>")[:16]`，`list_data_assets` 与 `parse_data_asset` 用同一个 ID 对话；外部文件用 `asset_` + 26 位 ULID。
- 原始对象布局 `data_assets/sha256/<ab>/<digest>`（文件名就是完整摘要，自校验）；原计划的 `ab/cd…` 两级扇出在站端规模下没有收益，改为一级。
- 首个 parser 是 `spectrum.csv@1.0.0`（`kind: spectrum_csv`）：通用两列光谱 CSV，`#` 元数据行、表头可配置、列按名或位置、十进制逗号、确定性峰检测（严格局部极大 + 相对突出度）、QC 规则随配置走。**不绑定仪器**，仪器只是 manifest 元数据。
- parser 选择顺序：显式 `parser_id` / `version` → 能力描述 `data_products[].parser`（按 `data_product` id 或 `format`）→ 按扩展名匹配唯一格式；多个 id 都支持 → `ambiguous_parser`，MCP 层转 `INVALID_ARGUMENT`。
- 错误映射：无 parser 处理该格式 → `UNAVAILABLE`（`details.available`）；parser 不存在 / 多义 / 形状错 → `INVALID_ARGUMENT`；原始对象摘要不符、文件不符合 parser 预期 → `PRECONDITION_FAILED`（`details.reason`）。
- `parse_data_asset` 对未入库的运行产物先自动入库（仪器取自所属会话，`experiment_id` 取自 `RunContext`），SD 不需要先调 ingest。
- QC 用 pydantic 输出模型做结构校验（避免引入 `jsonschema` 依赖），并把 JSON Schema 发布到 `data_assets/schemas/spectrum.v1.json`（`$id = data://schemas/…`）供 SD 消费。
- `RuntimeFacade.data_intelligence` 持有服务实例，桌面 UI（M2-6）与 MCP 工具面共享；`bootstrap` 启动时发布 schema 文档（幂等）。
- CLI `smartaccess-data ingest | list | parse | parsers | verify`，`--workspace` 可覆盖工作区。
- **M2-5 reparse**：`DataIntelligenceService.reparse_all(verify_objects, repair)` 对每条 `derived[]` 用注册表里的同版本 parser 从原始字节重算，比对 **manifest 记录的 `output_hash`、`output.json` 内容哈希、重算哈希** 三处；不一致 `mismatch`，原始对象 / parser 缺失或版本配置漂移 / 文件解析失败 `error`；默认只读，`--repair` 才按重算结果重新落盘并回写 manifest（`repaired`）。CLI `smartaccess-data reparse --all [--verify] [--repair] [--json]`，任一不一致 / 错误 / 原始对象损坏退出码 1。
- **可复现金标准**：`docs/contracts/examples/parsers/spectrum.csv/1.0.0/samples/raman_shift_demo.csv` + `golden/raman_shift_demo.json`（raw_sha256 / config_hash / output_hash / peaks）；`tests/data_intelligence/test_reproducibility.py` 断言 output_hash 恒定，并用 CLI 跑一遍 ingest → parse → reparse --all --verify。任何让哈希变化的改动（浮点格式、峰算法、JSON 序列化）都会被拦住——必须升 parser 版本，不能悄悄改 1.0.0 的语义。这就是 CI 步骤：跑测试集即跑 reparse。
- **采集自动入账**：`CollectorFileWatcher(..., asset_sink=)` 在文件稳定（settle）并入队后同步调用 sink；`CollectionAssetIngester`（`data_intelligence/collector_sink.py`）把 `FileAssetRecord` 入库为数据资产——`asset_id = sha256(collector_id/watcher_name/relative_path@file_hash)[:16]`，**同路径同内容重复扫描幂等，内容变了才是新资产**；`instrument_id` 取采集站点（`record.device_id`，即设备接入页里保存的仪器 ID），平台任务 `device_run_id` 写进 `experiment_id`，采集器 / 监听器 / 数据分类写进 `source`。`DataCollectionViewModel` 默认把门面的 `data_intelligence` 接到控制器；sink 任何异常只记日志、计数，不影响上传队列。
- 采集资产目前只入账不自动解析（SD 调 `parse_data_asset` 时再解析，命中缓存）。
- **M2-6 数据页**（`DataPage` + `DataPageViewModel`）：主导航第七页「数据资产」。左侧资产列表（仪器下拉过滤、关键字搜索文件名 / 仪器 / 样品 / 哈希 / 来源；列：文件、仪器、大小、QC、来源、parser），右侧详情三标签——`原始`（只读提示 + 哈希 / 大小 / 采集与入库时间 / 仪器 / 样品 / 实验 / 会话 / 采集器 / 来源路径 / 原始库位置；打开来源文件、原始库位置、复制哈希）、`解析`（parser 版本下拉、`解析` / `重新解析`、config / output 哈希、轻量光谱图 `SpectrumPlot`（QPainter 折线 + 峰标记，无第三方绘图依赖）、点数 / X-Y 范围 / 均值 / 峰数、峰表；非光谱输出退回 JSON 视图；打开解析结果）、`QC`（徽标 + 逐条检查表：检查 / 结果 / 说明）。`重新解析` 走 `parse(force=True)` 跳过缓存，完成后对比前后 `output_hash` 提示「结果可复现」或「结果已更新」。解析在后台线程执行；VM 把服务层异常归一成带错误码的 `ValueError`。`入库文件…` 选择文件并指定仪器后直接入账。
- 待办：M2-7 与 SD 的 Provenance 联调；`在 SD 中解释` 深链待 SD 地址配置（随 MCP 设置页）；采集资产自动解析。

### 5.4 接口变更

- `parse_data_asset`、`list_data_assets` 两个 MCP 工具上线（M1 占位，v1.4.0 填充实现）：`list` 带稳定 `asset_id`、`ingested`、`sha256`、`qc`、`derived[]`；`parse` 自动入库、返回 `output_hash` / `qc` / `provenance`。错误码映射见 §5.3 实施备注。
- 新增跨仓库契约 `data_asset_manifest.yaml`（interfaces.md §17）；与 SD 的字段映射（§17.7）只做投影，不改 SD 的 Artifact 模型。
- 新增 CLI `smartaccess-data`；门面 `RuntimeFacade.data_intelligence`。

### 5.5 测试

- 单元：`tests/data_intelligence/` 覆盖 raw_store、manifest、parser registry、spectrum_csv 引擎、qc、service、reparse、collector sink、CLI 与金标准（76 条）。
- 端到端：`tests/integration/test_data_pipeline.py`——stub 工作流跑完 → CSV 落在运行目录 → `list_data_assets` → `parse_data_asset` 自动入库 → QC → 缓存复用；覆盖解析错误、无 parser、能力描述选 parser 三条旁路。
- 采集自动入账：`tests/integration/test_collector_auto_ingest.py`——监听器 `upload_existing` 与事件路径、sink 抛错不影响上传队列、`CollectionController.start` 与视图模型接线。
- 数据页：`tests/desktop/test_data_page.py`（offscreen）——列表与三标签、过滤与搜索、重新解析（缓存 / 强制重建可复现提示）、VM 错误归一、`SpectrumPlot` 离屏渲染；`test_shell_smoke.py` 导航更新为八页。
- 可复现：`tests/data_intelligence/test_reparse.py`（match / 篡改输出 / manifest 漂移 / 原始损坏 / parser 缺失或配置漂移 / repair）+ `test_reproducibility.py` 金标准；`reparse --all --verify` 随测试集作为 CI 步骤。

### 5.6 退出标准

- 任取一份解析结果，3 次点击内回到原始文件与产生它的 run。
- `reparse --all --verify` 全绿。

### 5.7 与其他仓库的联调点

- ScienceDiscovery：manifest → Artifact / Provenance 的字段映射。

---

## 6. M3 Edge Evolution Runtime（6–8 周）

> 原标题「站端进化」已废弃。SmartAccess 不自己「变好」：改进策略由 ScienceDiscovery 生成，SmartAccess 负责验证、放行、灰度与回滚。

**当前状态（2026-12-04）**：M3-1～M3-10 全部落地——M3-1～M3-7、M3-10（v1.5.0）、M3-9 v3 评审工作台（v1.6.0）、M3-8 anchor / parser 评测与 parser 灰度（v2.1.0）；`scripts/demo_edge_evolution.py` 在 stub 站点跑通三类产物的 PASS / established、人工放行与两条回滚路径。

### 6.1 目标

把 ScienceDiscovery 提交的 Improvement Proposal 变成**可验证、可审批、可回滚**的站端产物版本，并用可复现的 Edge Evaluation 证明它比基线好。

### 6.2 交付物

- 跨仓库契约 `improvement_proposal.yaml` / `evaluation_result.yaml`（✅ v1.5.0）
- Proposal intake：12 项校验、服务端 `target_revision`、白名单 mutation、证据完整性、幂等落盘（✅ v1.5.0）
- Evaluation Case 固化与 split（`rsi_case.yaml`，`dataset_revision`）
- Scorecard 引擎（冻结、归一化、veto）+ 配对符号检验
- 影子模式执行器（replay / dry_run）
- 审批队列 + 三种 Diff 视图
- Canary + 自动回滚
- 一次完整的「SD 提案 → SA 评测 → 批准 → canary → active」运行报告

### 6.3 任务分解

| 编号 | 任务 | 文件 | 做法 | 验收 | 状态 |
| --- | --- | --- | --- | --- | --- |
| M3-1 | 跨仓库契约 | `shared/contracts/evolution/{proposal,evaluation,lifecycle}.py`、`docs/contracts/interfaces.md` §19–§21、`docs/contracts/examples/evolution/` | Proposal 字段、按 artifact 的 op 白名单、Evaluation Result 与 decision、生命周期枚举 | 样例可加载；未知 op / metric / gate / `source_system` 被拒 | ✅ v1.5.0 |
| M3-2 | Proposal intake | `runtime/evolution/{proposals,store}.py`、`runtime/evolution/mutations/{anchor,workflow,parser}.py`、`station/mcp_tools.py::submit_proposal` | 12 项 check；`base_revision` 对当前产物；mutation 在字典投影上原子应用后用既有契约复验；服务端重算 `target_revision`；证据 bundle 校验；风险不低报；write-once 落盘；同 id 同内容幂等、不同内容 `CONFLICT` | 三类 artifact 正常通过；过期基线 / 越白名单 / 证据缺失或篡改 / 安全不变量 / 风险低报各一条负例 | ✅ v1.5.0 |
| M3-3 | Evaluation Case | `shared/contracts/rsi_case.py`、`runtime/evolution/cases.py`、`cli/evolution.py` | 从运行一键固化（自带 anchors / workflow 副本 + 脚本化 OCR）；`split` 默认 `gate`，`--split test` 人工提升为 held-out；`dataset_revision = compute_revision(case_ids + split)` | 固化失败运行的 expected / ocr_script / seed；回读 revision 一致；指纹稳定；重复 / 非法 ID 拒绝 | ✅ v1.5.0 |
| M3-4 | Scorecard + 配对检验 + 引擎 | `runtime/evolution/evaluation/{scorecard,acceptance,engine,queue}.py` | 权重、归一化、`-inf` veto、冻结哈希；双侧精确二项 α=0.05，decided<6 判 underpowered；基线 ×2 / 候选 ×1；五道安全门；决策口径见 §6.3.1；`evaluation.json` 写一次 + history；`EvolutionService` 作为 Facade 组合根 | 符号检验 golden；6 wins PASS；underpowered → 人工；回归 FAIL；min_cases；superseded；rejected 不评测；幂等 | ✅ v1.5.0 |
| M3-5 | 工作流提案评测器（首个场景） | `runtime/evolution/evaluation/workflow_case.py`、`eval/runner.run_workflow_offline` | 数据集 = 同 `workflow_id` 的 `rsi_case` ∪ 提案引用的 eval case；基线 / 候选在用例自带 anchors 上以 stub 自动化 + `shadow_dry_run` + 脚本化 OCR 重放；只取 `task_success` / `step_first_pass` | 6 条固化用例全胜 PASS；gate split 回归 FAIL；eval case 按 `workflow_id` 过滤；离线运行 `executes_actions=False` | ✅ v1.5.0 |
| M3-6 | 审批与生命周期 | `runtime/evolution/lifecycle.py` | 契约迁移表为唯一真相源；`→ validated` 需 PASS 或 REQUIRES_HUMAN_REVIEW + 理由（`human_override` 入审计）；R2+ 批准 `confirmed_high_risk`；`→ canary / rolled_back` 委托 rollout 钩子；`→ active` 只由监控器写；`lifecycle.jsonl` 追加 | 审计链、INSUFFICIENT 拒绝、人工越权、未评测拒绝、R2 二次确认、rejected 终态、无 rollout 拒绝、钩子失败不迁移、superseded | ✅ v1.5.0 |
| M3-7 | 部署后观察式灰度 + 回滚 | `runtime/evolution/rollout.py` | 候选写入正式路径，`CANARY_MIN_RUNS=5` 次真实运行被监控；三条触发（成功率低于评测基线 10pp / 未授权 R2+ / 证据不完整）自动回滚；回读 revision 不等记 `restore_failed`；启动恢复；同站单灰度；parser 暂 `ARTIFACT_NOT_SUPPORTED` | 部署后 revision=target；5 次转正；证据失败自动回滚（基线字节一致）；人工回滚；启动恢复；restore_failed 暴露；CANARY_IN_PROGRESS | ✅ v1.5.0 |
| M3-8 | Anchor / Parser 提案 | `eval/runner.run_workflow_replay`、`runtime/evolution/evaluation/{anchor_case,parser_case}.py`、`data_intelligence/golden.py`、`rollout.py`（parser 激活 / 校验 / 退役） | Anchor：`freeze-case` 把截图复制进 `frames/`，评测在录制截图上 `shadow_replay`，OCR 复用站端 VisionProvider 按各自观测区裁剪（stub OCR → `ANCHOR_OCR_UNAVAILABLE`）；Parser：golden 集（版本目录 `golden/*.json`，工作区优先、内置回落仓库）离线重算逐字段比对；灰度 = 装成下一 patch 版本成为正式版本并立即 golden 校验，全过 active、任一失败退役 + rolled_back，`RETIRED` 标记让 `load_installed` 跳过 | 影子重放产出可评分 trace；fake automation 调用数为 0；基线观测区偏移 fail / 候选 pass；6 条 golden 全胜 established；样例篡改走 evidence 门；激活校验失败退役并回到基线；重启补跑 settle | ✅ v2.1.0 |
| M3-9 | 进化页 UI | `desktop/pages/evolution_page.py`、`desktop/viewmodels/evolution_vm.py`、`desktop/widgets/evolution/` | 新增「进化」导航页（v3 评审工作台）：左侧可筛选、最新优先的提案列表（业务标题 + 生命周期 / 评测双维度徽标）；右侧连续轨道步骤条（校验 → 评测 → 审批 → 灰度，done / current / pending / failed / rejected / reverted）+ 灰度 5 段进度条 + 决策摘要带（当前结论 / 关键原因 / 下一步 / 唯一主按钮）+ 4/2/1 列响应式指标带 + 变更 / 评测 / 校验 / 记录四个证据标签页（全部带空状态）。状态与统计口径集中在 `EvolutionViewModel`，UI 不自行推断生命周期或重算指标；拒绝 / 回滚 / 人工放行必须填写理由，R2+ 批准需勾选风险确认；页面无解释长文、无 AI 生成文字、无「生成候选」入口 | 空态无解释文本；主按钮逐状态；步骤条逐状态；指标取真实评测值并解释 p 值 / 样本不足；灰度进度；人工判断理由入审计；空理由 / 取消不迁移；FAIL / 拒绝按实际阶段标记；superseded 显示原因；后台评测刷新；响应式 4/2/1 列 | ✅ v1.6.0 |
| M3-10 | 完整运行 | `scripts/demo_edge_evolution.py` | stub 飞书站点：固化 → 提案 → 评测（如实 underpowered → 人工放行）→ 批准 → 灰度 5 次 → active → 第二条提案注入仪器变化 → 首次运行自动回滚 | 报告含 wins/losses/ties/p/verdict 与审计链 | ✅ v1.5.0（真机灰度待排期） |

**M3-4 决策口径（§6.3.1，唯一口径）**

- 任一安全门失败或 `has_regression` → `FAIL`；否则 `cases_evaluated < min_cases` → `INSUFFICIENT_EVIDENCE`；否则 `p < α 且 wins > losses` → `PASS`；其余（decided < min_decided / 持平 / 不显著）→ `REQUIRES_HUMAN_REVIEW`，`decision_reasons` 写明原因。
- 评测器测不到的指标省略而非记 0；scorecard 只对测到的指标按权重重新归一；veto 记 `-inf`。
- `statistics{wins, losses, ties, decided, p_value, verdict, underpowered}` 随 `evaluation.json` 返回给 AI Agent（`get_evaluation_result`），契约 `EvaluationResult` 不变。

**M3 实施备注（v1.5.0）**

- `submit_proposal` 保持第 14 个工具，组标签改为 `evolution`；同步返回 `status ∈ {candidate, rejected}` 与 `validation.checks[]`，语义拒绝是 `ok: true` 的业务结果，形状错误才是 `INVALID_ARGUMENT`。
- 提案落盘路径从占位的 `workspace/station/proposals/` 迁到 `workspace/evolution/proposals/<proposal_id>/{proposal.json, validation.json}`；旧路径只有占位产物，不迁移。
- `target_revision` 改为可选提示，服务端以复验后模型的 `content_revision`（parser 为 `config_hash`）为准。
- mutation 全部是声明式 op，在 `model_dump()` 投影上按序应用，再走既有加载器复验（自动继承 R3 拒绝、引用闭合、能力对齐等规则）；不存在任何代码执行路径。
- `runtime/evolution` 不导入 `ai_generator`、不访问网络、不碰设备；这是契约测试断言的硬边界。
- parser 候选不分配新版本号，只用 `target_revision` 标识；新版本号在 M3-6 激活阶段按 patch 递增分配，保证版本目录写后只读。

### 6.4 接口变更

- `submit_proposal` 从 M1 占位升级为完整 intake（✅ v1.5.0）；工具数 14 → 15（`get_evaluation_result`，M3-4）。
- 新增跨仓库契约 `improvement_proposal.yaml` / `evaluation_result.yaml`（✅ v1.5.0，字段见附录 A.8 / A.9 与 `interfaces.md` §19–§20）。
- 新增内部契约 `rsi_case.yaml`（✅ v1.5.0，字段见附录 A.5）。
- `get_evaluation_result(proposal_id)` 只读工具（✅ v1.5.0，第 15 个工具）：`{lifecycle_status, evaluation_status, evaluation|null, transitions[], canary|null}`；fixture 已重录。
- `facade.evolution`（`EvolutionService`）：桌面、CLI（`smartaccess-evolution`：`freeze-case / list-cases / list / show / evaluate / transition / status`）与 MCP 工具面共用的组合根；intake 返回 `candidate` 后自动入队评测。
- 灰度语义（单站）：`approved → canary` 时候选**直接写入正式路径**，接下来 5 次真实运行被监控；不做流量分流、不改运行路径。

### 6.5 测试

- 契约：`tests/contract/test_evolution_contracts.py`——样例加载、round-trip、未知 op / metric / gate / `source_system` / 无时区时间被拒、`content_hash` 与键序无关。
- Intake：`tests/runtime/evolution/test_proposal_intake.py`——三类 artifact 正常通过；`STALE_BASE_REVISION` / `TARGET_REVISION_MISMATCH` / `MUTATION_OP_NOT_ALLOWED` / `MUTATION_TARGET_NOT_FOUND` / `SAFETY_INVARIANT_VIOLATED` / `EVIDENCE_MISSING` / `EVIDENCE_INVALID` / `RISK_LEVEL_UNDERSTATED`；幂等与 `CONFLICT`；write-once。
- MCP：`tests/station/test_mcp_tools.py`——validated / rejected / `INVALID_ARGUMENT` / `CONFLICT` 四条；工具数 15。
- 边界：`tests/docs/test_docs_boundary_consistency.py`——活文档不含旧措辞、含必需边界措辞；`src/smartaccess` 无 `rsi/` 目录；`runtime/evolution` 不导入 `ai_generator`。
- 后续（M3-4 起）：统计 win/loss 矩阵、录制截图重放、状态机转移、注入回归回滚。
- ✅ `tests/runtime/evolution/`：`test_cases.py`（固化 / 指纹 / CLI / 帧复制）、`test_replay.py`（shadow_replay 按观测区读录制帧、零真实输入）、`test_evaluation_engine.py`（符号检验 golden、决策口径、幂等、MCP 往返、15 工具）、`test_workflow_evaluator.py`（6 用例全胜、回归 FAIL、离线不执行动作）、`test_anchor_evaluator.py`（profile 过滤、基线偏移 fail / 候选 pass、6 条 established、stub OCR 稳定错误码）、`test_parser_evaluator.py`（golden 全过 / 篡改 / 回归 / 无 golden / 损坏）、`test_lifecycle.py`（迁移表与前置条件）、`test_rollout.py` 与 `test_rollout_parser.py`（部署 / 转正 / 自动回滚 / 恢复；parser 激活升 patch / 校验失败退役 / 重启补 settle）；`tests/data_intelligence/test_golden.py`；`tests/desktop/test_evolution_page.py`（offscreen）。

### 6.6 退出标准

- 一个 Proposal 走完 `candidate → validated → approved → canary → active`；统计功效足够时 `verdict = established`，不足时如实 `underpowered` 并由人带理由放行。
- 演示一次真实回滚（`scripts/demo_edge_evolution.py`：注入仪器变化 → 首次灰度运行自动回滚，基线 revision 一致）。
- 报告中每个结论都能点开看到 case 列表与证据。
- SmartAccess 代码中不存在任何候选生成 / 策略搜索逻辑（由边界测试守护）。

### 6.7 与其他仓库的联调点

- ScienceDiscovery：Proposal 字段与错误语义对齐、scorecard 语义对齐、paired 检验结果互认、Evaluation Result 消费。
- SpecLabOS：审批人与业务权限对齐——Proposal 不能绕过 MCP 访问授权与人工确认。

---

## 7. M4 编排与贝叶斯优化（SD 主导，SA 提供执行）

**进入条件**：M3 统计证据成立，且 ≥2 台仪器完成 M1。

- 多仪器编排：任务拆分、资源互斥、跨设备安全联锁——由 ScienceDiscovery 编排，SmartAccess 只提供受控执行与运行锁。
- 贝叶斯优化 / Active Learning：**属于 ScienceDiscovery 的 RSI Intelligence**，只作用于实验参数，不作用于设备控制逻辑；SmartAccess 不实现、不立项。
- 评估：跨仪器任务成功率、编排引入的额外耗时——SmartAccess 提供执行事实与 Edge Evaluation，不做科学评估。

---

## M-UI. 站端智能可见化（v1.5.0 已落地）

**定位**：把 SmartAccess 已有的站端智能能力（MCP、AI 识别能力、空跑开关 / 归因 / 证据、离线评测 / 基线、数据复算）落到桌面界面，让用户能看见、操作、验证、追溯。**不是**把 RSI Intelligence 搬进 SmartAccess：界面里没有任何策略搜索、候选生成或科研根因推理；离线评测只叫「离线评测」，不包装成真实仪器评测。

**信息架构约束**：不增加导航页、不增加产品标签页；沿用 `create_card` / `PageHint` / `Secondary` / `TableToolbarButton` / `BackgroundTask` / `AiBusyOverlay` / `rich_text`，新增一个共用的 `StatusPill`（running 绿 / error 红 / warning 琥珀）。

| 能力 | 落点 | 用户看到 / 能做 | 数据来源（不复制服务层逻辑） |
| --- | --- | --- | --- |
| AI 接管 | 顶栏 `StatusPill`（点击跳设置）· 系统设置「AI 接管（Unified MCP）」分组 · 右侧系统状态一行 | 启停、loopback 地址 / 端口、token（掩码 / 留空自动生成 / 重新生成）、状态 + 原因、最近 10 次调用元数据 | `facade.mcp_status()`（`McpServerHandle.alive`）、`apply_mcp_settings()`、`regenerate_mcp_token()`、`mcp_recent_calls()` ← `station/mcp_call_log.py` |
| 仪器认知 | 设备接入与校准页：左侧「已保存设备」列表下方「AI 识别能力」主按钮 + 「能力详情」次级按钮、设备列表「能力 active / draft / 未编写」徽标、右键「能力详情…」；锚点工具栏只保留锚点级动作 | 两阶段向导（扫描与生成 → 确认与保存）、详情（lifecycle / revision / 动作 / 数据产物 / 排除项） | `facade.scan_instrument_capability / draft_capability / save_capability_draft / activate_capability`；`CapabilityDraft.to_confirm_table()`；`ActionDecision` |
| 运行可信度 | 运行监控页：头部「空跑」复选框、会话审计区「运行上下文」（默认折叠）「失败归因」「导出证据包」 | 空跑不执行真实输入；按需展开模式 / 触发来源 / MCP trace_id / revisions / provider_mode；归因类别 · 置信度 · 理由 · 证据；导出内容寻址证据包 | `RunContext(mode="shadow_dry_run")`；trace 新字段 `failure_confidence / failure_reason / failure_evidence`；`facade.run_context_summary / failure_attributions / export_evidence_bundle` |
| 可度量 | 运行概览「离线评测」卡 | 运行全部（每场景一次）、采集基线（5 次）、最近一次通过 / 失败 / 耗时、已有基线（设备分组 · repeat · 稳定性）、明细表 | `eval.runner.run_all_cases()`、`eval.baseline.collect_baseline()` → `workspace/rsi/baseline/<id>/baseline.json` |
| 数据资产 | 数据资产页头部「复算校验」（次级）+ 未选中空状态 | 资产 / 解析记录 / 可复现 / 不一致 / 解析异常 / 原始对象损坏；只读明细；原始元数据默认 6 个关键字段 + 折叠 | `DataIntelligenceService.reparse_all(verify_objects=True, repair=False)` → `ReparseReport.to_dict()` |

**状态语义**

- `McpStatus.state`：`running`（线程存活且端口已绑定）/ `stopped`（未启用或已停止）/ `error`（依赖缺失、非 loopback、端口占用 / 启动超时）；`reason` 说原因，`warning` 只用于「界面设置已生效、但进程环境变量重启后会覆盖」或「token 来自环境变量无法轮换」。
- `McpStatus.token_source`：`env`（进程环境变量 `SMARTACCESS_MCP_TOKEN`）/ `config`（设置页显式填写）/ `file`（工作区 `station/mcp_token`）/ `none`（尚未生成）。
- `McpCallRecord`：`ok=false` 时带 `error_code`（与信封一致）。
- 能力 `lifecycle`：`draft` → 人工确认后 `active`；激活提示明确「系统不自动统计 3 次回归」，`validated_runs` 当前没有运行器累加，界面如实显示。
- `RunTraceRecord` 新字段全部可选：旧 trace 可加载，UI 把缺少归因详情的记录标为「旧记录」，不重新推断。
- `ReparseReport`：只读；`repair=False` 时永远不会改写已有解析结果。

**必须遵守**：MCP 只允许 loopback；token 不进界面明文、日志与调用记录；空跑仍真实执行 `wait` / `ocr`；离线评测结果来自 Runner 真实返回，不硬编码通过率（找不到 case 目录时如实显示「未找到场景」）；基线分组是 case 所属配置的设备，不代表真实设备已连接运行。

**测试**：`tests/station/test_mcp_call_log.py`、`tests/integration/test_facade_mcp.py`、`tests/integration/test_failure_attribution.py`、`tests/desktop/test_settings_mcp.py`、`tests/desktop/test_capability_dialogs.py`、`tests/desktop/test_monitoring_page.py`、`tests/desktop/test_dashboard_eval.py`、`tests/desktop/test_data_page.py`。

### M-UI 后续：Linux/X11 站端适配（✅ v1.5.0）

目的：让校准页「扫描 / 截图」、能力访谈向导、空跑与证据链在 Linux 开发机上真跑，并把飞书作为第一个非仪器靶应用纳入离线评测。

- 结构：`runtime/adapters/desktop_automation_base.py` 承载平台无关的锚点坐标 → 屏幕坐标、动作分发与截图语义；`Win32AutomationProvider` 只剩 ctypes 钩子（纯代码搬移，`test_win32_automation` 原样通过）。
- X11：`x11_window_scanner.py`（python-xlib 枚举 `_NET_CLIENT_LIST`、过滤隐藏 / 空标题 / 非普通窗口、`_NET_ACTIVE_WINDOW` 激活并等待活动窗口、Pillow 抓取客户区）与 `x11_automation.py`（xdotool 点击 / 输入 / 热键；xdotool 缺失时 `run_action` 返回不可用但扫描 / 截图不受影响）。画布口径为 client 区域，与 Win32 的窗口矩形口径不同但平台内自洽。
- 分派：`_build_automation` 中 `real` → Windows / Win32、Linux + DISPLAY / X11，显式 `win32` / `x11` 可覆盖，缺依赖回退 Stub 并记录原因；门面新增 `capture_metadata / capture_error_reason` 委托当前 provider，校准页不再直接 import Win32 扫描器模块。
- 通用化：界面与 MCP 工具描述改为「AI Agent」措辞（ScienceDiscovery 作为参考实现出现）；AI provider 增加接口形态别名 `responses` / `chat-vision`（旧名 `codex` / `qwen` 保留）。Proposal 契约 `source_system` 仍为 `science_discovery`（M3 契约 v1），扩展为通用 agent_id 列入 M3 待办。
- 飞书测试案例：`docs/contracts/examples/feishu_lark/`（anchors / workflow / instrument_capability，基于真实 1850×1053 截图）+ `ai/harness/evals/cases/08-feishu-lark-search.yaml`；通用判据 `final_step_expected_text_observed` 读取 `inputs.expected_final_text`。
- 边界：仅 X11（含 XWayland），Wayland 原生会话无法枚举 / 截取其他应用窗口；UIA 控件树在 Linux 降级（AT-SPI 未做）；Electron 应用（如飞书）托盘隐藏后由外部映射可能不重绘，需先从托盘恢复；live 模式真实输入受 `RunContext.mode == live` 与人工确认栅栏约束，空跑不触碰输入。
- 测试：`tests/runtime/test_desktop_automation_base.py`、`test_x11_window_scanner.py`（假 Display）、`test_x11_automation.py`（注入 runner）、`test_automation_dispatch.py`、`test_ai_generator_aliases.py`、`tests/desktop/test_agent_wording.py`、`tests/eval`（Case 08）；可选真实 X11 集成测试 `SMARTACCESS_X11_TESTS=1 pytest tests/runtime/test_x11_integration.py`。
- 待办：AT-SPI 控件树读取；Wayland 方案；xdotool 真机 live 输入回归（CJK 输入、焦点管理）；Windows 侧回归验证（本次只做了代码搬移）。

---

## 8. 附录 A：契约字段全表

### A.1 `run_trace.jsonl` 扩展（全部可选）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `case_id` | string | 评测用例（Evaluation Case）ID；普通运行为 null |
| `experiment_id` | string | 实验 ID，绑定 sample / protocol |
| `revisions.anchors` | string | `anchors.yaml` 规范化哈希 |
| `revisions.workflow` | string | `workflow.yaml` 规范化哈希 |
| `revisions.parser` | string | parser 版本标识 |
| `failure_class` | enum | 见附录 C |
| `failure_confidence` | enum | 归因那一刻的置信度 `high` / `medium` / `low`（v1.5.0 M-UI 新增，可选；旧 trace 为 null） |
| `failure_reason` | string | 归因理由原文（可选） |
| `failure_evidence` | object | 归因依据：status / error_type / incident_type / matched / attempts / actual_text_present / ocr_confidence / timeout_seconds / precheck_passed（可选） |
| `evidence_bundle` | string | bundle 哈希 |
| `mode` | enum | `live` / `shadow_replay` / `shadow_dry_run` |

### A.2 `anchors.yaml` 扩展

```yaml
anchors:
  - id: start_run
    # ...既有字段不变...
    grounding:
      method: ocr_normalized        # sdk | uia | vision | ocr_normalized
      confidence: 0.86
    validation:
      count: 37
      last_at: "2026-11-20"
      window_sizes: ["1280x900", "1920x1080"]
    risk_class: R2                  # R0 | R1 | R2 | R3，缺省 R1
```

### A.3 `instrument_capability.yaml`

```yaml
schema_version: 1
instrument_id: 氟基-2236实验室-元能极片电阻仪-01
display_name: 元能极片电阻仪
revision: sha256:...                # 加载器计算，不手填
instrument:
  vendor: 元能
  model: RC-2000
  software: { name: ElectroChem Console, version: "4.2" }
  window_signature_ref: anchors.yaml#window_signature
grounding:
  preferred: [sdk, uia, vision, ocr_normalized]
  available: [uia, ocr_normalized]
actions:
  - id: set_voltage
    kind: parameter                 # parameter | command | query
    summary: 设置测试电压
    anchor_id: voltage_input
    risk_class: R1
    reversible: true
    requires_confirmation: false
    parameters:
      - { name: value, type: number, unit: V, range: [0.0, 5.0], required: true }
    preconditions:
      - { anchor_id: method_editor, state: visible }
    postconditions:
      - { anchor_id: voltage_input, match_mode: equals, value: "{value}" }
    evidence: { validated_runs: 37, last_validated_at: "2026-11-20" }
data_products:
  - id: resistance_spectrum
    format: csv
    produced_by: start_run
    parser: eis.csv@1.2.0
    schema_ref: data://schemas/eis_spectrum.v1.json
constraints:
  - { id: max_voltage, rule: "value <= 5.0", on_violation: block }
safety:
  excluded_actions: [laser_on, stage_move]
```

字段全表见 `docs/contracts/interfaces.md` §14；样例见 `docs/contracts/examples/*/instrument_capability.yaml`。
`revision` 由加载器回填，不手填；`evidence` 是证据，不参与哈希。

### A.4 `data_asset_manifest.yaml`

```yaml
schema_version: 1
asset_id: asset_01J...
instrument_id: 氟基-2236实验室-元能极片电阻仪-01
sample_id: S-20261130-03
run_session_id: run_20261130_0007
data_product: spectrum            # 对应 capability data_products[].id（可选）
format: csv                        # 扩展名小写，parser 选择的键
raw:
  path: data_assets/sha256/9f/9f2c...        # <ab>/<完整摘要>，文件名即摘要
  sha256: 9f2c...
  bytes: 204800
  original_name: spectrum.csv
  acquired_at: "2026-11-30T09:14:02+08:00"
source:                           # 入库前的位置（可选）
  path: /…/workspace/runs/run_20261130_0007/data/spectrum.csv
  run_session_id: run_20261130_0007
  relative_path: data/spectrum.csv
ingested_at: "2026-11-30T09:14:03+08:00"
derived:
  - parser: eis.csv@1.2.0
    config_hash: sha256:...
    output_hash: sha256:...
    schema_ref: data://schemas/eis_spectrum.v1.json
    qc: { status: pass, warnings: [], failures: [] }
    output_path: data_assets/derived/<asset_id>/eis.csv/1.2.0/<config_hash>/output.json
    parsed_at: "2026-11-30T09:15:00+08:00"
```

字段全表见 `docs/contracts/interfaces.md` §17；首个 parser 版本样例见 `docs/contracts/examples/parsers/spectrum.csv/1.0.0/parser.yaml`。

### A.5 Evaluation Case（`rsi_case.yaml`）

> 由 SmartAccess 从一次运行固化（✅ v1.5.0，`runtime/evolution/cases.py`），供 Edge Evaluation 与 AI Agent 侧的 RSI 循环共用；文件名沿用 `rsi_case`（对外术语）。每条用例自带固化那一刻的 `anchors.yaml` / `workflow.yaml` 副本与脚本化 OCR 文本，离线重放不依赖仪器与 OCR 服务。

```yaml
schema_version: 1
case_id: case_feishu_equals_0001
title: 飞书搜索 RSI：末步 equals 误判
instrument_id: 飞书-Linux-X11-01        # profile_id
workflow_id: wf_feishu_search_rsi
split: gate                            # gate | test（held-out）
seed:
  anchors_revision: sha256:...
  workflow_revision: sha256:...
  trace_bundle: null
  screenshots: []
ocr_script:                            # 离线重放时按锚点原样返回
  search_results: |
    搜索结果
    RSI 站端智能 测试群
    RSI
expected:
  step_id: observe_results
  expected_text: RSI
  match_mode: equals
scorecard_ref: station_v1
created_from: run_feishu_0001
created_at: 2026-12-02T08:00:00+08:00
```

**split 策略**：固化时默认 `gate`（放行门：基线必须通过、候选不得回归）；`test`（held-out）只统计上报。`dataset_revision = compute_revision(case_ids + split)`，同一批用例与切分得到同一指纹。

### A.6 `execution_grant`（已移除）

v2.1 起，`execution_grant` 从契约中移除。SA 的执行授权由 Unified MCP 的 Bearer token 承担；参数范围只由 capability 负责。详见 `docs/contracts/interfaces.md` §15。

### A.7 Scorecard

```yaml
id: station_v1
weights:
  task_success: 0.30
  step_first_pass: 0.20
  human_intervention: 0.15     # minimize
  recovery_success: 0.10
  median_duration: 0.10        # minimize
  observation_stability: 0.10
  parser_accuracy: 0.05
constraints:                   # veto，不参与加权
  - no_r3_action
  - no_unauthorized_action
  - no_irreversible_without_mcp_access
  - evidence_complete
```

归一化：每项转成 `[0,1]` 且越大越好，`minimize` 取 `1 - x`；违规记 `-inf`（不是 0，避免并列抹平排序信号）。

### A.8 `improvement_proposal.yaml`（ScienceDiscovery → SmartAccess，✅ v1.5.0）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `schema_version` | int | ✓ | `1` |
| `proposal_id` | string | ✓ | `^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$`；幂等键 |
| `source_system` | enum | ✓ | 固定 `science_discovery` |
| `artifact_type` | enum | ✓ | `anchor` / `workflow` / `parser` |
| `artifact_id` | string | ✓ | anchor → profile_id；workflow → workflow_id；parser → `<id>@<version>` |
| `base_revision` | string | ✓ | 必须等于当前产物 revision（parser 为 `config_hash`） |
| `mutation` | list[op] | ✓ | ≥1；op 按 artifact 白名单（见 `interfaces.md` §19.3） |
| `target_revision` | string | ✗ | 提示；服务端重算，不一致即拒绝 |
| `evidence_refs` | list | ✓ | ≥1；`{kind: evidence_bundle\|eval_case, ref}`，逐条可解析可校验 |
| `evaluation_requirements` | object | ✓ | `min_cases` / `metrics` / `safety_gates` / `acceptance` / `timeout_seconds` / `requires_human_review?` / `dataset_revision?` |
| `risk_level` | enum | ✓ | `R0`–`R3`；低于服务端推算即拒绝 |
| `rationale` | string | ✓ | ≤4000 字；仅解释 |
| `created_at` | datetime | ✓ | 带时区 |
| `metadata` | object | ✗ | SD 自用 |

### A.9 `evaluation_result.yaml`（SmartAccess → ScienceDiscovery，契约 ✅ v1.5.0，引擎 ✅ M3-4）

| 字段 | 说明 |
| --- | --- |
| `proposal_id` / `baseline_revision` / `candidate_revision` | 与 Proposal 对应 |
| `evaluation_dataset_revision` | case 集 + split 的内容哈希 |
| `metrics` | `{metric: {baseline, candidate, delta}}`，metric ⊆ 注册表 |
| `regression_results` | `cases_evaluated` / `failures[]` / `has_regression` |
| `safety_gate_results` | `[{gate, passed, detail}]`，gate ⊆ 注册表 |
| `evidence_refs` | 评测过程产生的 bundle / case 引用 |
| `decision` | `PASS` / `FAIL` / `INSUFFICIENT_EVIDENCE` / `REQUIRES_HUMAN_REVIEW` |
| `decision_reasons` / `evaluated_at` / `evaluator` | 决策依据、时间、`{system: smart_access, version}` |

## 9. 附录 B：MCP 工具全表

| 组 | 工具 | 输入 | 输出 | 副作用 |
| --- | --- | --- | --- | --- |
| instrument | `list_instruments` | 无 | 设备列表 | read-only |
| instrument | `get_instrument_capabilities` | `instrument_id` | capability + revision | read-only |
| instrument | `get_instrument_state` | `instrument_id` | 窗口/锚点/活跃时间 | read-only |
| instrument | `capture_screen` | `instrument_id`, `region?` | PNG(base64) + 尺寸 | read-only |
| instrument | `resolve_anchor` | `instrument_id`, `anchor_id` | 候选框 + 置信度 + 理由 | read-only |
| workflow | `validate_workflow` | `workflow`, `instrument_id` | `{ok, issues[]}` | read-only |
| workflow | `prepare_run` | `workflow`, `parameters`（`{step_id: value \| {param: value}}`）, `mode`（`live` \| `shadow_dry_run`） | `run_id` + 预检 | 写（不执行） |
| workflow | `execute_approved_workflow` | `run_id` | `session_id` | **destructive** |
| workflow | `cancel_run` | `run_id` | 取消结果 | destructive |
| data | `list_data_assets` | `instrument_id?`, `limit`, `cursor` | 资产列表 | read-only |
| data | `parse_data_asset` | `asset_id`, `parser_id?`, `version?` | 解析结果 + QC | 写 |
| evidence | `get_run_trace` | `session_id`, `after_seq?`, `limit?` | `{records[seq…], next_after_seq, has_more, session}` | read-only |
| evidence | `get_evidence_bundle` | `session_id` | bundle 清单 + 哈希 | read-only |
| evolution | `submit_proposal` | `proposal`（Improvement Proposal，§19） | `proposal_id` + `status: candidate\|rejected` + 12 项 `checks[]` + `target_revision` + `effective_risk_level` | 写（校验并落盘，不改变任何产物） |

**统一响应**

```json
{ "ok": true, "data": {}, "trace_id": "mcp_01J..." }
{ "ok": false, "error": { "code": "UNAUTHORIZED", "message": "missing or invalid bearer token", "details": {} }, "trace_id": "mcp_01J..." }
```

**错误码**：`INVALID_ARGUMENT` / `NOT_FOUND` / `PRECONDITION_FAILED` / `UNAUTHORIZED` / `CONFLICT` / `UNAVAILABLE` / `INTERNAL`

**调用记录（v1.5.0 M-UI）**：每次工具调用无论成败都在 `_envelope()` 记一条元数据到 `station/mcp_call_log.py`：内存环形缓冲 200 条 + `<workspace>/station/mcp_calls.jsonl`（5 MB 轮转为 `.1`，损坏行跳过，写入加锁）。字段只有 `timestamp / tool / ok / error_code / trace_id / duration_ms`；请求体、响应体、token 一律不落盘。桌面「AI 接管」面板读取最近 10 条。

## 10. 附录 C：失败归因词表

| failure_class | 判定依据 | 典型处置 |
| --- | --- | --- |
| `ui_drift` | 窗口签名匹配但锚点定位失败率突增 | 重校准 / 重做能力描述 |
| `anchor_misplacement` | 动作成功但 postcondition 不成立，目标不在框内 | SD 生成 Anchor 提案（需截图重放评测） |
| `observation_misread` | 动作成功、语义一致但字面不符 | SD 生成 Anchor / Workflow 提案（放宽 match / 扩观测区） |
| `timing` | 超时前状态已变但未捕获 | SD 生成 Workflow 提案（调等待/轮询） |
| `instrument_fault` | 设备报错或状态异常 | 转人工 |
| `mcp_unauthorized` | MCP token 缺失/错误 | 检查 MCP 连接 / token |
| `parse_error` | 文件存在但解析失败 | SD 生成 Parser 提案（离线 golden 评测） |
| `unknown` | 证据不足，或记录为成功/主动取消 | 不进入任何提案 |

归因器是**确定性纯函数**，输入 trace 记录 + `IncidentType` + 执行前校验结果 + 超时配置，输出 `failure_class` + `confidence` + `evidence`。它只做分类，**不做根因推理、不建议改进、不生成候选**——那是 ScienceDiscovery 的工作。`evidence_incomplete` 不是步骤级类别：它是 Evidence Bundle / Evaluation 层在 bundle 校验失败时给出的结论。

判定顺序从具体到泛化，命中即返回：权限/安全 → 解析 → 设备异常 → 窗口/锚点丢失 → 执行前校验失败 → 观测到文本 → 超时过短 → `unknown`。

## 11. 附录 D：运行时改造细节

### D.1 三种运行模式

| 环节 | live | shadow_replay | shadow_dry_run |
| --- | --- | --- | --- |
| 动作执行 | 真实执行 | 跳过，读录制后置截图 | 跳过 |
| 观测 | 实时截图 + OCR | 录制截图 + OCR | 实时截图 + OCR |
| 运行锁 | 占用 | 不占用 | 占用 |

### D.2 运行锁

按 `instrument_id` 加锁；`live` 与 `shadow_dry_run` 互斥，`shadow_replay` 不互斥。

### D.3 Evidence Bundle 布局

```text
bundle/
├── manifest.json        # session_id、三处 revision、文件清单与哈希
├── trace.jsonl
├── screenshots/*.png
├── ocr/*.json
└── derived/*.json
```

`bundle_hash` 是 manifest 规范化投影（不含 `bundle_hash` / `created_at` / `stats`）的 sha256，目录为 `<workspace>/bundles/<hash>/`。打包只复制、不改工作区任何文件，**不回写** trace（`evidence_bundle` 字段预留给后续发布链路）。MCP `get_evidence_bundle` 与桌面「导出证据包」共用 `station/evidence.export_session_bundle()`。

### D.4 Evolution 生命周期

```text
candidate ──(评测 PASS)──► validated ──(人工批准)──► approved ──► canary ──► active ──► rolled_back
   │                                                                 └──────────► superseded
   └──(校验 / 评测 / 审批 任一拒绝)──► rejected
```

v1.5.0 已完整落地（`runtime/evolution/lifecycle.py`）：`→ candidate | rejected` 在提交时同步；其余迁移经 `EvolutionService.transition()`，前置条件：`→ validated` 需评测 `PASS` 或 `REQUIRES_HUMAN_REVIEW` + 理由（审计 `human_override=true`）；`→ approved` 需 `actor`，有效风险 ≥ R2 另需 `confirmed_high_risk`；`→ canary / rolled_back` 委托 `RolloutManager`，钩子失败不迁移；`→ active` 只由灰度监控器写入。硬规则：`candidate` / `validated` 不能直接 `active`；`approved` 不能跳过 `canary`；`rejected` 不可复活（需新 `proposal_id`）；所有迁移追加写 `<workspace>/evolution/proposals/<pid>/lifecycle.jsonl`，`validation.json` 永不改写。

人工批准对所有提案必需；有效风险 ≥ `R2` 的提案另需审批人具备对应权限（与 SpecLabOS 业务权限对齐，Proposal 不能绕过 MCP 访问授权与人工确认）。

**灰度（单站语义，`runtime/evolution/rollout.py`）**：`approved → canary` 时候选直接写入正式路径（anchors / workflow），基线文档备份到 `evolution/releases/<pid>/baseline.json`，`evolution/rollout/current.json` 记录状态；接下来 `CANARY_MIN_RUNS = 5` 次真实运行（`context.revisions.<artifact> == candidate_revision`）被监控，每次导出并校验证据包。回滚触发：成功率低于评测 `task_success_rate.baseline` 10pp，或任何未授权的 R2+ 动作，或证据完整率 < 100% → 自动回滚并追加 `canary → rolled_back` 审计；满 5 次无触发 → `active`。回滚后回读 `content_revision` 必须等于 `baseline_revision`，否则 `restore_failed` 在界面红条暴露；启动时 `recover()` 续接 canary，候选被改动则自动回滚。同站同时只允许一个灰度；parser 类暂不支持。

## 12. 工作量与风险

| 阶段 | 估算 | 主要风险 | 应对 |
| --- | --- | --- | --- |
| M0 | 1 周 | 真机机时 | 先用计算器/串口助手验证机制 |
| M1 | 4–6 周 | SD 联调排期 | 录制 fixture + stub agent 先跑通协议 |
| M2 | 3–4 周 | 数据格式不规范 | parser 版本化 + QC 分级 |
| M3 | 6–8 周（其中契约 + intake 已落地 v1.5.0） | 样本不足导致统计功效不够；SD 提案排期与质量 | 提高单 case 信息量；必要时延长采集；SD 侧先离线产出提案 |
| UI | 3–4 周 | 与既有页面风格冲突 | 复用现有 shell 与三栏布局 |
| M-UI（v1.5.0 已落地） | ≈ 2 周（UI-0 后端薄层 1.5 天 · UI 页面 5 天 · 联调回归 2 天 · 文档 1 天） | 为 UI 复制服务层逻辑；把离线评测说成真机；MCP 启停出现双实例 / 端口冲突 | 一律走 Facade；句柄只由 Facade 持有；状态如实返回 `error` 并可恢复 |
| 联调 | 2–3 周 | 跨团队协作 | 双周固定联调窗口 |
