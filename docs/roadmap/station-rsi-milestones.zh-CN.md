# SmartAccess 站端智能：分阶段里程碑与执行步骤

> 版本：v2.1 规划稿 · 2026-12-01（架构边界修正：SmartAccess = Edge Evolution Runtime，RSI Intelligence 属 ScienceDiscovery）
> 配套：[总体方案](../architecture/ai-native-station-overview.zh-CN.md) · [产品 PRD](../PRD-station-intelligence.zh-CN.md) · [开发 PRD](../DEV-PRD-station-intelligence.zh-CN.md)
> **任务明细以开发 PRD 为准**，本文只定顺序、依赖、节奏与验收。

## 0. 总览

| 里程碑 | 周期 | 目标 | 退出标准 |
| --- | --- | --- | --- |
| M0 可测量底座 | 1 周 | trace 能当证据用 | 同 case 重跑可复现；scorecard 可出 |
| M1 能力与 MCP | 4–6 周 | SD 能安全操作仪器 | 全链路跑通且工具面无坐标操作 |
| M2 数据智能 | 4–6 周 | 数据变成可解释资产 | raw → parse → QC → 解释全链路可追溯 |
| M3 Edge Evolution Runtime | 6–8 周（契约 + intake 已落地 v1.5.0） | SD 提案经 SA 验证后安全发布 | 一个 Proposal 走完 candidate→validated→approved→canary→active；held-out 配对检验成立；演示回滚；SA 内无候选生成代码 |
| M4 编排（SD 主导） | — | 多仪器编排与贝叶斯优化属 ScienceDiscovery | SmartAccess 只提供受控执行与 Edge Evaluation，不立项 |

**关键顺序**：M0 只做 1 周，因为它只补「MCP 必须返回的字段」；M0-7 基线采集与 M1 并行。这样 MCP 在第 2 周就能开工。

## 1. 阶段依赖

```text
M0 契约薄切片（1 周）
 │
 ├─► M1 能力与 MCP（第 2 周开工）──► M1-10 SD 联调
 │        │
 │        └─► M2 数据智能（可与 M1 后半段并行）
 │                 │
 │                 └─► M3 Edge Evolution Runtime（依赖 M0 的 case + M1 的 grant/MCP + M2 的 parser + **SD 的 Proposal 生成**）
 │                          │
 │                          └─► M4 编排（SD 主导；SA 只提供执行）
 └─► M0-7 基线采集（与 M1 并行，需真机）
```

**硬依赖**

- M1 的 `get_instrument_capabilities` 要返回 revision → 依赖 M0-2。
- M3 的 scorecard 要读 case → 依赖 M0-5 与 M0-7。
- M3 的 Parser 提案评测要有 parser → 依赖 M2-3。
- M3 的全部候选来自 ScienceDiscovery → 依赖 SD 实现 Improvement Proposal 生成与 Evaluation Result 消费（外部依赖，双周联调跟踪）。

## 2. 每个阶段做什么（摘要）

### M0 可测量底座（1 周）

- M0-1 契约扩展：trace 加 7 字段、anchors 加 3 字段、workflow 加 3 字段
- M0-2 `compute_revision()` 内容哈希
- M0-3 evidence bundle 打包器
- M0-4 失败归因器（7 类）
- M0-5 eval harness（7 个场景变可执行）
- M0-6 `smartaccess-eval` CLI
- **M0-7 基线采集**：`smartaccess-eval baseline` 已可用；离线已在计算器/串口两个 case 上各跑 5 次得到稳定基线；真机基线待设备到位后执行

退出：`smartaccess-eval run <case>` 出 scorecard；bundle 可校验。

### M1 能力与 MCP（4–6 周）

- ✅ M1-1 capability 契约与加载器（v1.4.0）
- ✅ M1-2 grant 验签（HS256，六步顺序）
- ✅ M1-3 MCP server 骨架（Streamable-HTTP，loopback:7010，静态 Bearer token）
- ✅ M1-4 instrument 组 5 工具
- ✅ M1-5 workflow 组 4 工具（prepare/execute 两段式，运行锁）
- ✅ M1-6 data + evidence 组 5 工具（`parse_data_asset` 在 M2 前为 `UNAVAILABLE`，v1.4.0 已由 M2 填充实现）
- ✅ M1-7 运行时改造（`RunContext` 写 trace；非 live 模式零真实输入）
- ✅ M1-8 AI 访谈引擎（扫描 / 归一化 / 逐条确认 / 落盘 / 激活；`lifecycle` 门禁）；✅ 三阶段确认向导 UI（v1.5.0 M-UI UI-2）
- ✅ M1-9 MCP 协议测试（直打 toolset + 真连 Streamable-HTTP）
- ⏳ M1-10 与 SD 联调（接入文档 + 脚本化全链路 `smartaccess-mcp-rehearsal` + 录制 fixture 已就绪，等 SD 排期）

退出：SD 完成「发现 → 校验 → 准备 → 执行 → 取证」；关闭开关时行为与 v1.3.1 一致。

**当前状态（2026-12-01）**：M1-1 ~ M1-9 全部落地（M1-8 引擎 + 向导 UI 均已落地）；SD 联调待排期。

### M2 数据智能（4–6 周）

- ✅ M2-1 内容寻址原始库（`data_assets/sha256/<ab>/<digest>`，写后只读，读时重算摘要）
- ✅ M2-2 data asset manifest（入库必写；运行产物确定性 `asset_id`；同 ID 不同内容拒绝）
- ✅ M2-3 parser registry + 首个 parser（声明式 `parser.yaml` 按 `id@version`；`spectrum.csv@1.0.0` 通用两列光谱 CSV，不绑定仪器）
- ✅ M2-4 QC 闸门（结构校验 + 引擎声明的业务规则；失败不阻塞入库）
- ✅ MCP `list_data_assets` / `parse_data_asset` 落地（自动入库、parser 选择、错误码映射）+ CLI `smartaccess-data`
- ✅ M2-5 re-parse 全量重建（`reparse --all --verify`：三处哈希逐条比对、`--repair`；样例光谱 output_hash 金标准）+ 采集监听器落盘自动入账
- ✅ M2-6 数据页 UI（「数据资产」页：资产列表 + 原始 / 解析 / QC 三标签 + 重新解析 + 入库文件；轻量光谱图）
- ⏳ M2-7 Provenance 对接（字段映射已写入 `interfaces.md` §17.7，等 SD 排期）

退出：`reparse --all --verify` 全绿；3 次点击回到原始文件。✅

**当前状态（2026-11-30）**：M2-1 ~ M2-6 落地（v1.4.0），采集文件落盘即入账，桌面端可浏览 / 解析 / 看 QC；下一步 M2-7 Provenance 联调。

### M3 Edge Evolution Runtime（6–8 周）

> 原名「站端进化」。SmartAccess 不自己生成候选：改进策略由 ScienceDiscovery 提出，SmartAccess 负责校验、评测、审批、灰度与回滚。

- ✅ M3-1 跨仓库契约 `improvement_proposal.yaml` / `evaluation_result.yaml` / 生命周期（v1.5.0）
- ✅ M3-2 Proposal intake：12 项校验、服务端 `target_revision`、白名单 mutation、证据完整性、幂等落盘；`submit_proposal` 就地升级（v1.5.0）
- ⏳ M3-3 Evaluation Case 固化与 split（`rsi_case.yaml`，`dataset_revision`）
- ⏳ M3-4 Scorecard 引擎 + 配对符号检验（产出 `evaluation_result.yaml`）
- ⏳ M3-5 Parser 提案评测——第一个 Edge Evolution 场景（离线 golden；候选 = 改 `parser.yaml` config；激活时升 patch 版本）
- ⏳ M3-6 审批与生命周期状态机（`candidate → validated → approved → canary → active`；`rejected` 不可复活；全部迁移写审计）
- ⏳ M3-7 Canary + 自动回滚（三条触发）
- ⏳ M3-8 Anchor / Workflow 提案评测（门控：Anchor 必须截图重放，Workflow 必须影子运行；均不得绕过能力校验）
- ⏳ M3-9 进化页 UI（提案收件 · 校验结果 · Diff · Evaluation Result · 审批 · canary · 回滚；无「生成候选」入口）
- ⏳ M3-10 一次完整运行：SD 提案 → SA 校验 → 评测 → 批准 → canary → active → 注入回滚

退出：一个 Proposal 走完 `candidate → validated → approved → canary → active`；至少一个产物 `verdict = established`；演示一次真实回滚；`tests/docs` 边界检查通过（SA 内无候选生成代码）。

**当前状态（2026-12-01）**：M3-1 / M3-2 落地（v1.5.0）；M3-3 起等 SD 提案能力与排期。

### M-UI 站端智能可见化（跨 M0–M2 的产品化，v1.5.0 已落地）

不加导航页、不加标签页；把已有引擎做成看得见、点得动、能追溯的界面。**不是**把 RSI Intelligence 搬进 SA。

- ✅ UI-0 后端薄层：`McpServerHandle` 由 Facade 持有（`mcp_status / apply_mcp_settings / regenerate_mcp_token`）、`station/mcp_call_log.py` 调用元数据日志、trace 新增 `failure_confidence / failure_reason / failure_evidence`、`export_session_bundle` 共用打包、`start_shadow_dry_run / failure_attributions / run_context_summary`
- ✅ UI-1 AI 接管：系统设置「AI 接管（Unified MCP）」分组（启停 / 地址 / token / 调用记录，保存即生效）+ 顶栏状态点 + 右侧面板一行
- ✅ UI-2 仪器认知：「能力访谈」三阶段向导（扫描 → 逐条确认 → 保存草稿 / 激活）+ 能力详情 + 设备列表能力徽标
- ✅ UI-3 运行可信度：「空跑」+ 会话审计「运行上下文」「失败归因」+「导出证据包」
- ✅ UI-4 可度量 / 数据资产：运行概览「离线评测」卡（运行全部 / 采集基线 5 次 / 已有基线）+ 数据资产页「复算校验」（只读）
- ✅ UI-5 文档：产品 PRD §4 / §6.1 / §6.3 / §6.4 / §6.7、开发 PRD「M-UI」节与附录、MCP 文档、interfaces、本路线图、CHANGELOG、memory
- ✅ M-UI 后续 Linux/X11 站端适配：`DesktopAutomationBase` 抽基类，`X11AutomationProvider`（python-xlib + Pillow + xdotool），`real` 按平台分派；界面 / MCP 工具描述改为「AI Agent」通用措辞，AI provider 别名 `responses` / `chat-vision`
- ✅ 飞书（Linux/X11）测试案例：`docs/contracts/examples/feishu_lark/` + eval Case 08 + 通用判据 `final_step_expected_text_observed`

退出：桌面端可启停 MCP 并看到真实状态与调用记录；能力访谈从扫描到激活全程在 UI 完成；空跑零真实输入且归因详情可追溯；离线评测结果来自真实 Runner；复算校验只读。✅

后续：AT-SPI 控件树、Wayland 方案、xdotool 真机 live 输入回归、Windows 侧代码搬移回归； Proposal `source_system` 扩展为通用 agent_id（M3）。

### M4 编排（SD 主导，门控）

进入条件：M3 统计证据成立 + ≥2 台仪器完成 M1。内容：多仪器编排、贝叶斯优化 / Active Learning、跨设备安全联锁——**全部属于 ScienceDiscovery 的 RSI Intelligence**；SmartAccess 只提供受控执行、运行锁与 Edge Evaluation，不立项、不实现。

## 3. 每周节奏

| 时间 | 动作 |
| --- | --- |
| 周一 | 对齐本周任务，确认阻塞（尤其跨仓库依赖） |
| 周三 | 中期检查：契约是否漂移、测试是否变红 |
| 周五 | 演示 + 更新里程碑勾选 + 回写 CHANGELOG |

- 双周：与 ScienceDiscovery 联调一次。
- 月度：与 SpecLabOS 对一次 grant 接口。

## 4. 第一步：今天就能做的三件事

1. M0 / M1 / M2 / M-UI 已完成；当前在 `edge-rsi` 分支完成架构边界修正、M3-1 / M3-2 与 M-UI（v1.5.0）。
2. 下一步与 ScienceDiscovery 对齐 Proposal 字段与错误语义（`interfaces.md` §19），请其离线产出第一份 Parser 提案。
3. M3-3 从失败运行固化评测用例，先在计算器 / 串口两个离线 case 上把 split 与 `dataset_revision` 跑通。

## 5. 风险与应对

| 风险 | 影响 | 应对 |
| --- | --- | --- |
| 真机机时拿不到 | M0-7 / M3-10 延期 | 先用计算器/串口助手验证机制，真机只做基线与 canary |
| SD 联调排期不确定 | M1-10 阻塞 | 录制 fixture + stub agent 先跑通协议，联调只做最后确认 |
| grant 接口未就绪 | M1-5 无法端到端 | 降级为本地静态授权，界面标注「未联网授权」 |
| 工位机算力不足 | Edge Evaluation 与仪器争抢 | 预算 + 互斥锁 + 仅空闲时段运行 |
| 归因不准 | SD 生成错误提案 | M0-4 单独验收，7 类各一条用例；上线后每月抽检；SA 只负责分类不负责推理 |
| SD 提案排期 / 质量不确定 | M3-5 起阻塞 | 先用 `docs/contracts/examples/evolution/` 样例与 stub 提案跑通 intake；SD 离线产出提案后再联调 |
| 单仪器样本不足 | 统计功效不够 | 提高 case 信息量；必要时延长采集窗口 |
