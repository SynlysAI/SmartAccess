# SmartAccess 站端智能：分阶段里程碑与执行步骤

> 版本：v2.0 规划稿 · 2026-11-30
> 配套：[总体方案](../architecture/ai-native-station-overview.zh-CN.md) · [产品 PRD](../PRD-station-intelligence.zh-CN.md) · [开发 PRD](../DEV-PRD-station-intelligence.zh-CN.md)
> **任务明细以开发 PRD 为准**，本文只定顺序、依赖、节奏与验收。

## 0. 总览

| 里程碑 | 周期 | 目标 | 退出标准 |
| --- | --- | --- | --- |
| M0 可测量底座 | 1 周 | trace 能当证据用 | 同 case 重跑可复现；scorecard 可出 |
| M1 能力与 MCP | 4–6 周 | SD 能安全操作仪器 | 全链路跑通且工具面无坐标操作 |
| M2 数据智能 | 4–6 周 | 数据变成可解释资产 | raw → parse → QC → 解释全链路可追溯 |
| M3 站端进化 | 6–8 周 | 站端自己变好 | 一个产物通过 held-out 配对检验；演示回滚 |
| M4 编排（门控） | — | 多仪器与贝叶斯优化 | 以 M3 统计证据立项 |

**关键顺序**：M0 只做 1 周，因为它只补「MCP 必须返回的字段」；M0-7 基线采集与 M1 并行。这样 MCP 在第 2 周就能开工。

## 1. 阶段依赖

```text
M0 契约薄切片（1 周）
 │
 ├─► M1 能力与 MCP（第 2 周开工）──► M1-10 SD 联调
 │        │
 │        └─► M2 数据智能（可与 M1 后半段并行）
 │                 │
 │                 └─► M3 站端进化（依赖 M0 的 case + M1 的影子模式 + M2 的 parser）
 │                          │
 │                          └─► M4 编排（门控）
 └─► M0-7 基线采集（与 M1 并行，需真机）
```

**硬依赖**

- M1 的 `get_instrument_capabilities` 要返回 revision → 依赖 M0-2。
- M3 的 scorecard 要读 case → 依赖 M0-5 与 M0-7。
- M3 的 Parser RSI 要有 parser → 依赖 M2-3。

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
- ✅ M1-8 AI 访谈引擎（扫描 / 归一化 / 逐条确认 / 落盘 / 激活；`lifecycle` 门禁）；⏳ 确认向导 UI 随 UI 里程碑
- ✅ M1-9 MCP 协议测试（直打 toolset + 真连 Streamable-HTTP）
- ⏳ M1-10 与 SD 联调（接入文档 + 脚本化全链路 `smartaccess-mcp-rehearsal` + 录制 fixture 已就绪，等 SD 排期）

退出：SD 完成「发现 → 校验 → 准备 → 执行 → 取证」；关闭开关时行为与 v1.3.1 一致。

**当前状态（2026-11-30）**：M1-1 ~ M1-9 全部落地（M1-8 为引擎，UI 待接）；SD 联调待排期。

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

### M3 站端进化（6–8 周）

- M3-1 rsi_case + split
- M3-2 scorecard 引擎
- M3-3 配对符号检验
- M3-4 Parser RSI（离线）
- M3-5 Anchor RSI（截图重放）
- M3-6 Workflow RSI（影子 + 窗口）
- M3-7 影子执行器
- M3-8 审批队列 + 三种 Diff
- M3-9 canary + 自动回滚
- M3-10 一次完整进化运行

退出：至少一个产物 `verdict = established`；演示一次真实回滚。

### M4 编排（门控）

进入条件：M3 统计证据成立 + ≥2 台仪器完成 M1。内容：多仪器编排、贝叶斯优化、跨设备安全联锁。

## 3. 每周节奏

| 时间 | 动作 |
| --- | --- |
| 周一 | 对齐本周任务，确认阻塞（尤其跨仓库依赖） |
| 周三 | 中期检查：契约是否漂移、测试是否变红 |
| 周五 | 演示 + 更新里程碑勾选 + 回写 CHANGELOG |

- 双周：与 ScienceDiscovery 联调一次。
- 月度：与 SpecLabOS 对一次 grant 接口。

## 4. 第一步：今天就能做的三件事

1. 从 `develop` 切 `feat/station-m0-measurement`。
2. 写 M0-1 的失败测试：先让 `tests/contract/test_contract_examples.py` 因缺 `revision` 而红，再补字段让它绿。
3. 圈定第一台 demo 仪器（五条标准：Windows 上位机 / 每周 ≥20 次 / 有文件输出 / 无 R3-only 步骤 / 每周能物理接触），写进 M0-7。

## 5. 风险与应对

| 风险 | 影响 | 应对 |
| --- | --- | --- |
| 真机机时拿不到 | M0-7 / M3-10 延期 | 先用计算器/串口助手验证机制，真机只做基线与 canary |
| SD 联调排期不确定 | M1-10 阻塞 | 录制 fixture + stub agent 先跑通协议，联调只做最后确认 |
| grant 接口未就绪 | M1-5 无法端到端 | 降级为本地静态授权，界面标注「未联网授权」 |
| 工位机算力不足 | RSI 与仪器争抢 | 预算 + 互斥锁 + 仅空闲时段运行 |
| 归因不准 | 进化错对象 | M0-4 单独验收，7 类各一条用例；上线后每月抽检 |
| 单仪器样本不足 | 统计功效不够 | 提高 case 信息量；必要时延长采集窗口 |
