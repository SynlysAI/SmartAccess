# SmartAccess 站端智能 开发 PRD

> 版本：v2.0 规划稿 · 2026-11-30
> 上游：[三仓库总体方案](architecture/ai-native-station-overview.zh-CN.md) · [产品 PRD](PRD-station-intelligence.zh-CN.md)
> 执行顺序：[分阶段里程碑](roadmap/station-rsi-milestones.zh-CN.md)

## 0. 怎么用这份文档

- **按里程碑组织**：每个阶段是一个可交付增量，读完一节就能开工，不需要先读完后面。
- **每节固定五段**：目标 / 交付物 / 任务分解 / 接口变更 / 测试与退出标准。
- **字段级契约放在附录**：正文只写「这一阶段要新增哪些字段」，查字段去附录 A。
- **顺序**：M0（1 周薄切片）→ M1 MCP（4–6 周）→ M2 数据（4–6 周）→ M3 RSI（6–8 周）→ M4（门控）。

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
│   ├── mcp_tools.py                  # 14 个工具的注册、schema、错误映射
│   ├── capability.py                 # 能力描述：模型、加载、校验
│   ├── capability_interview.py       # AI 访谈：扫描 → 草稿 → 人工确认
│   ├── grant.py                      # execution_grant 验签
│   ├── evidence.py                   # evidence bundle 打包
│   └── config_store.py               # station_config 版本库 + golden baseline
├── rsi/                              # 站端进化层
│   ├── cases.py                      # rsi_case 存储与 split
│   ├── scorecard.py                  # scorecard 冻结、归一化、veto
│   ├── acceptance.py                 # 配对符号检验
│   ├── shadow.py                     # 影子模式执行器
│   ├── rollout.py                    # 审批 → canary → 生效 → 回滚
│   └── operators/                    # anchor / workflow / parser 算子
├── data_intelligence/                # 数据智能层
│   ├── manifest.py                   # data_asset_manifest
│   ├── raw_store.py                  # 内容寻址只读原始库
│   ├── parser_registry.py            # 版本化 parser 注册表
│   ├── qc.py                         # schema 校验 + QC 闸门
│   ├── service.py                    # 入库 → 解析 → QC → 回写 manifest；reparse_all 全量重建
│   ├── collector_sink.py             # 数据采集监听器 → 自动入账（asset_sink）
│   └── parsers/                      # 声明式 parser 的引擎（spectrum_csv）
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
    ├── rsi_case.py                   # 新增
    ├── grant.py                      # 新增
    └── revision.py                   # 内容哈希
```

**改造既有文件**

| 文件 | 改动 | 所属阶段 |
| --- | --- | --- |
| `shared/contracts/run_trace.py` | 加 7 个可选字段 | M0 |
| `shared/contracts/anchors.py` | 加 `grounding` / `validation` / `risk_class` | M0 |
| `shared/contracts/workflow.py` | `metadata` 加 `revision` / `experiment_id` / `failure_policy` | M0 |
| `runtime/orchestration/orchestrator.py` | 支持 `mode`、写新字段、失败归因 | M0 + M1 |
| `runtime/application/run_session_service.py` | trace writer 写 revisions | M0 |
| `runtime/application/facade.py` | 暴露 MCP 所需入口 | M1 |
| `bootstrap/runtime.py` | 装配 MCP server | M1 |
| `shared/config/settings.py` | mcp / grant / rsi 配置 | M1 |
| `desktop/pages/` | 进化页、仪器页能力标签、数据页资产视图 | M2 + M3 |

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
- `execution_grant` 验签
- MCP Server（loopback，可开关）+ 14 个工具
- 运行时支持 `mode` 与运行锁
- AI 访谈（能力草稿）
- 与 ScienceDiscovery 的端到端联调

### 4.3 任务分解

| 编号 | 任务 | 文件 | 做法 | 验收 | 状态 |
| --- | --- | --- | --- | --- | --- |
| M1-1 | capability 契约 | `shared/contracts/capability.py`、`station/capability.py` | 引用闭合校验、自动算 revision、拒绝 R3 进自主集 | 3 条负例：引用不存在 / R3 动作 / 参数越界 | ✅ v1.4.0 |
| M1-2 | grant 验签 | `shared/contracts/grant.py`、`station/grant.py` | HS256（PyJWT）；顺序：签名→有效期→设备→revision→参数→作用域 | 6 类失败各一条单测 | ✅ v1.4.0 |
| M1-3 | MCP 骨架 | `station/mcp_server.py` | `FastMCP` + Streamable-HTTP，`127.0.0.1:7010`，静态 Bearer token | 关闭开关时零开销；错 token 返回 401 | ✅ v1.4.0 |
| M1-4 | instrument 组 | `station/mcp_tools.py` | 5 个只读工具 | `resolve_anchor` 只返回候选，无点击能力 | ✅ v1.4.0 |
| M1-5 | workflow 组 | 同上 | 4 个工具；`execute` 校验 grant/过期/占用/revision | 无 grant 执行 → `PERMISSION_DENIED` 且零 UI 动作 | ✅ v1.4.0 |
| M1-6 | data + evidence 组 | 同上 | 2 + 3 个工具；`parse_data_asset` 在 M2 前固定 `UNAVAILABLE` | `get_run_trace` 支持游标 | ✅ v1.4.0 |
| M1-7 | 运行时改造 | `orchestrator.py`、`run_session_service.py`、`domain/run_session.py` | `RunContext`（mode / experiment_id / grant_id / revisions）写进 trace；按仪器加锁；非 `live` 模式跳过执行器与确认栅栏 | 影子干跑不产生真实输入事件 | ✅ v1.4.0 |
| M1-8 | AI 访谈 | `station/capability_interview.py` | 扫描→截图→UIA→草稿→逐条确认 | 草稿可存为 Draft | ✅ 引擎 v1.4.0（扫描 / 归一化 / 逐条确认 / 落盘 / 激活）；⏳ 确认向导 UI 随 UI 里程碑 |
| M1-9 | 协议测试 | `tests/station/test_mcp_tools.py`、`tests/station/test_mcp_server.py` | 直打 toolset + `mcp` client 真连 Streamable-HTTP | 每工具 1 正例 + 1 错误码；工具面无坐标工具 | ✅ v1.4.0 |
| M1-10 | SD 联调 | 双方 | 配 custom MCP → 全链路 | 端到端录像；断连重连可补齐 | ⏳ 等 SD 排期；**前置就绪**：`smartaccess-mcp-rehearsal` 真实 transport 全链路 31 步 + 录制 fixture `docs/contracts/fixtures/mcp_rehearsal.json`（含断连补齐、cancel 两种语义、草稿拒绝、CONFLICT/NOT_FOUND/isError） |

**M1 实施备注（v1.4.0）**

- `mcp` 作为可选依赖 `smartaccess[mcp]`；`sse-starlette` 必须 `<3`（3.x 要求 `starlette>=0.49`，与 fastapi 0.116 的 `starlette<0.48` 冲突）。
- grant 的 `parameters` 键支持 `"<step_id>.<name>"` 限定形式，解决多个动作共用 `value` 参数名时的歧义；grant 只管范围，类型由 capability 负责。
- `prepare_run.parameters` 以步骤 ID 为键：标量 = 该动作唯一参数，字典 = 按参数名。
- 运行锁是进程内的，按 `instrument_id`；UI 发起的活跃会话同样让 MCP 返回 `CONFLICT`。锁在会话终态后惰性回收，不依赖后台线程。
- `shadow_replay` 在 M3-7 影子执行器落地前被 `prepare_run` 拒绝；`shadow_dry_run` 已可用。
- 能力描述新增 `lifecycle: active|draft|deprecated`（缺省 `active` 兼容旧文件）。AI 访谈产出的草稿是 `draft`，`prepare_run` / `execute` 一律 `PRECONDITION_FAILED`；`validate_workflow` 只在 `warnings` 提示。`activate_capability` 做状态流转，「跑通 3 次回归才能激活」是产品层门禁，由 UI / 治理流程把关。
- 访谈引擎是四个纯函数 + 门面入口：`scan_instrument`（锚点表 + 整窗截图 + 裁剪 + 观测区 OCR + 可选 UIA，任何一步失败只降级）、`normalize_capability_draft`（丢未知锚点、夹紧风险级、修参数形状、补置信度，所有修正写进 rationale）、`apply_decisions`（`accept / modify / reject / exclude`，未全部处理不能保存，修改违反安全规则直接拒绝）、`save_capability` / `activate_capability`。UIA 读取基于可选的 `pywinauto`，**未在真机验证**。
- 联调前置（`station/mcp_rehearsal.py`）：同一套脚本既能起内嵌 stub 站点录制 fixture，也能用 `--url/--token-file/--grant-secret` 打真实桌面端；联调当天只剩「换 token 跑一遍」。

### 4.4 接口变更

**新增对外接口（MCP Server）**：14 个工具，规格见附录 B。

**新增跨仓库契约**：`execution_grant`（与 SpecLabOS 约定）。

### 4.5 测试

- 协议：`tests/station/test_mcp_tools.py`。
- 安全：无 grant、过期 grant、越界参数、revision 不匹配、设备占用，各一条。
- 兼容：SD 未运行时既有功能 100% 可用（跑一遍现有测试集）。

### 4.6 退出标准

- SD 在无人工干预下完成「发现 → 校验 → 准备 → 执行 → 取证」。
- 工具面无坐标级操作。
- `SMARTACCESS_MCP_ENABLED=false` 时行为与 v1.3.1 完全一致。

### 4.7 与其他仓库的联调点

| 对方 | 联调内容 | 产出 |
| --- | --- | --- |
| ScienceDiscovery | custom MCP 配置、工具调用、断连重连 | 端到端录像 + 问题清单 |
| SpecLabOS | grant 签发接口字段与签名方式 | 接口文档 + 联调记录 |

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

## 6. M3 站端进化（6–8 周）

### 6.1 目标

用历史证据改进站端产物，并用统计检验证明改进是真的。

### 6.2 交付物

- `rsi_case` 存储与 split 策略
- Scorecard 引擎（冻结、归一化、veto）
- 配对符号检验
- Parser / Anchor / Workflow 三套算子
- 影子模式执行器
- 审批队列 + 三种 Diff 视图
- Canary + 自动回滚
- 一次完整进化运行报告

### 6.3 任务分解

| 编号 | 任务 | 文件 | 做法 | 验收 |
| --- | --- | --- | --- | --- |
| M3-1 | case 存储 | `shared/contracts/rsi_case.py`、`rsi/cases.py` | split 按 sample/批次/日期分组 | 断言无泄漏 |
| M3-2 | scorecard | `rsi/scorecard.py` | 权重、归一化、`-inf` veto、冻结哈希 | 与 SD 的 golden 数值交叉验证 |
| M3-3 | acceptance | `rsi/acceptance.py` | α=0.05，decided<6 判 insufficient | 移植 SD 测试矩阵，结果一致 |
| M3-4 | Parser RSI | `rsi/operators/parser.py` | golden 集离线；LLM 提议 + 阈值网格 | 一次进化跑通，产出候选与配对结果 |
| M3-5 | Anchor RSI | `rsi/operators/anchor.py` | 截图重放；shift/resize/reframe/retune | scorecard 随 ROI 变化单调可解释 |
| M3-6 | Workflow RSI | `rsi/operators/workflow.py` | 影子重放 + 窗口期真机 | 影子运行产出可评分 trace |
| M3-7 | 影子执行器 | `rsi/shadow.py` | 三种模式（live/replay/dry_run） | 不占运行锁；fake automation 调用数为 0 |
| M3-8 | 审批与 Diff | `desktop/pages/evolution_page.py` | 锚点框叠加 / 步骤双栏 / 解析字段级 | 每种 1 组件测试 + 1 快照 |
| M3-9 | canary 回滚 | `rsi/rollout.py` | 状态机 + 三条回滚触发 | 注入回归 → 自动回滚 |
| M3-10 | 完整进化 | 真机 | 候选→影子→审批→canary→生效 | 报告含 wins/losses/ties/p/verdict |

### 6.4 接口变更

- `submit_proposal` MCP 工具上线（M1 占位，此处填充）。
- 新增内部契约 `rsi_case.yaml`。

### 6.5 测试

- 统计：合成 win/loss 矩阵，断言 verdict 与 p 值。
- 重放：录制截图 → 候选 → OCR 期望。
- 状态机：每个转移一条测试，含非法转移。
- 回滚：注入回归，断言 revision 指针回到 golden。

### 6.6 退出标准

- 至少一个产物在 held-out 上 `verdict = established`。
- 演示一次真实回滚。
- 报告中每个结论都能点开看到 case 列表与证据。

### 6.7 与其他仓库的联调点

- ScienceDiscovery：scorecard 语义对齐、paired 检验结果互认。

---

## 7. M4 编排与贝叶斯优化（门控）

**进入条件**：M3 统计证据成立，且 ≥2 台仪器完成 M1。

- 多仪器编排：任务拆分、资源互斥、跨设备安全联锁。
- 贝叶斯优化 / Active Learning：只作用于实验参数，不作用于设备控制逻辑。
- 评估：跨仪器任务成功率、编排引入的额外耗时。

---

## 8. 附录 A：契约字段全表

### A.1 `run_trace.jsonl` 扩展（全部可选）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `case_id` | string | RSI 用例 ID；普通运行为 null |
| `experiment_id` | string | 实验 ID，绑定 sample / protocol |
| `revisions.anchors` | string | `anchors.yaml` 规范化哈希 |
| `revisions.workflow` | string | `workflow.yaml` 规范化哈希 |
| `revisions.parser` | string | parser 版本标识 |
| `failure_class` | enum | 见附录 C |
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

### A.5 `rsi_case.yaml`

```yaml
schema_version: 1
case_id: case_eis_0012
title: 4.20V 恒压阶段启动
instrument_id: 氟基-2236实验室-元能极片电阻仪-01
split: gate                      # train | gate | test
seed:
  anchors_revision: sha256:...
  workflow_revision: sha256:...
  trace_bundle: sha256:...
  screenshots: [sha256:..., sha256:...]
expected:
  outcome: success
  key_facts:
    - { step_id: start_run, expected_text: Running, match_mode: contains }
scorecard_ref: station_v1@sha256:...
created_from: run_20261130_0007
```

**split 策略**：按 `sample_id` / 批次 / 日期分组切分，同组不得跨 split，防止同样品重复测量造成泄漏。

### A.6 `execution_grant`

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

`parameters` 的键可以是裸参数名（`value`，对同名参数一律生效）或 `"<step_id>.<name>"`（只约束该步骤）；
grant 只约束范围，类型由 capability 校验。验签细节见 `docs/contracts/interfaces.md` §15。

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
  - no_irreversible_without_grant
  - evidence_complete
```

归一化：每项转成 `[0,1]` 且越大越好，`minimize` 取 `1 - x`；违规记 `-inf`（不是 0，避免并列抹平排序信号）。

## 9. 附录 B：MCP 工具全表

| 组 | 工具 | 输入 | 输出 | 副作用 |
| --- | --- | --- | --- | --- |
| instrument | `list_instruments` | 无 | 设备列表 | read-only |
| instrument | `get_instrument_capabilities` | `instrument_id` | capability + revision | read-only |
| instrument | `get_instrument_state` | `instrument_id` | 窗口/锚点/活跃时间 | read-only |
| instrument | `capture_screen` | `instrument_id`, `region?` | PNG(base64) + 尺寸 | read-only |
| instrument | `resolve_anchor` | `instrument_id`, `anchor_id` | 候选框 + 置信度 + 理由 | read-only |
| workflow | `validate_workflow` | `workflow`, `instrument_id` | `{ok, issues[]}` | read-only |
| workflow | `prepare_run` | `grant`, `workflow`, `parameters`（`{step_id: value \| {param: value}}`）, `mode`（`live` \| `shadow_dry_run`） | `run_id` + 预检 | 写（不执行） |
| workflow | `execute_approved_workflow` | `run_id` | `session_id` | **destructive** |
| workflow | `cancel_run` | `run_id` | 取消结果 | destructive |
| data | `list_data_assets` | `instrument_id?`, `limit`, `cursor` | 资产列表 | read-only |
| data | `parse_data_asset` | `asset_id`, `parser_id?`, `version?` | 解析结果 + QC | 写 |
| evidence | `get_run_trace` | `session_id`, `after_seq?`, `limit?` | `{records[seq…], next_after_seq, has_more, session}` | read-only |
| evidence | `get_evidence_bundle` | `session_id` | bundle 清单 + 哈希 | read-only |
| evidence | `submit_proposal` | `proposal` | `proposal_id` + 状态 | 写 |

**统一响应**

```json
{ "ok": true, "data": {}, "trace_id": "mcp_01J..." }
{ "ok": false, "error": { "code": "PERMISSION_DENIED", "message": "grant expired", "details": {} }, "trace_id": "mcp_01J..." }
```

**错误码**：`INVALID_ARGUMENT` / `NOT_FOUND` / `PRECONDITION_FAILED` / `PERMISSION_DENIED` / `CONFLICT` / `UNAVAILABLE` / `INTERNAL`

## 10. 附录 C：失败归因词表

| failure_class | 判定依据 | 典型处置 |
| --- | --- | --- |
| `ui_drift` | 窗口签名匹配但锚点定位失败率突增 | 重校准 / 重做能力描述 |
| `anchor_misplacement` | 动作成功但 postcondition 不成立，目标不在框内 | Anchor RSI |
| `observation_misread` | 动作成功、语义一致但字面不符 | 放宽 match / 扩观测区 |
| `timing` | 超时前状态已变但未捕获 | 调等待/轮询 |
| `instrument_fault` | 设备报错或状态异常 | 转人工 |
| `permission_blocked` | grant 缺失/过期/越界 | 走审批 |
| `parse_error` | 文件存在但解析失败 | Parser RSI |
| `unknown` | 证据不足，或记录为成功/主动取消 | 不进入 RSI 候选 |

归因器必须是纯函数，输入 trace 记录 + `IncidentType` + 执行前校验结果 + 超时配置，输出 `failure_class` + `confidence` + `evidence`。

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

`bundle_hash = sha256(manifest.json)`，写回 trace 的 `evidence_bundle` 字段。

### D.4 RSI 状态机

```text
pending → shadow_running → shadow_passed → approved → canary_running
        → active ⇄ rolled_back
```

自动生效仅限 `risk_class: R1` 的参数类变更（观测区、等待、阈值）；新增动作、改 `requires_confirmation`、R2 相关必须人工批准。

Canary 回滚触发：任务成功率低于 golden baseline 10pp，或出现任何 R2/R3 违规，或证据完整率 < 100%。

## 12. 工作量与风险

| 阶段 | 估算 | 主要风险 | 应对 |
| --- | --- | --- | --- |
| M0 | 1 周 | 真机机时 | 先用计算器/串口助手验证机制 |
| M1 | 4–6 周 | SD 联调排期 | 录制 fixture + stub agent 先跑通协议 |
| M2 | 3–4 周 | 数据格式不规范 | parser 版本化 + QC 分级 |
| M3 | 6–8 周 | 样本不足导致统计功效不够 | 提高单 case 信息量；必要时延长采集 |
| UI | 3–4 周 | 与既有页面风格冲突 | 复用现有 shell 与三栏布局 |
| 联调 | 2–3 周 | 跨团队协作 | 双周固定联调窗口 |
