# SmartAccess

<p align="center">
  <img src="resource/icon.png" alt="SmartAccess icon" width="128">
</p>

SmartAccess 是一个面向科学仪器上位机软件的非侵入式实验接入与执行助手。它通过 `AI Agent + UI 自动化 + OCR 观测 + 平台适配` 的组合，把原本分散、手工、异构的实验操作流程沉淀为可执行、可回放、可审计的标准工作流。

当前仓库定位为`产品与架构基线`，并已进入桌面端实现阶段。下一阶段主模型收敛为“锚点 -> 工作流 -> 执行”：锚点是可操作区域，每个锚点最多绑定一个可选 OCR 观测区域；工作流步骤执行动作后，有预期 OCR 就轮询判断，没有观测就等待默认秒数。

## 产品定位

### 是什么

- 一个运行在实验室侧的 PyQt 桌面执行层。
- 一个连接 SpecLabOS 的非侵入式仪器接入方案，核心依赖 UI 模拟操作、截图裁剪、OCR 读取和结构化 trace 回传。
- 一个把“锚点配置、工作流设计、模板发布、运行执行”串成闭环的 AI 运行时。

### 不是什么

- 不是直接替代仪器原生控制软件的驱动层或固件层。
- 不是默认要求每台仪器开放 SDK、串口协议或私有 API 的深度集成方案。
- 不是首版支持复杂流程编排或多模式视觉识别的通用 RPA 平台。

## 核心价值

- 非侵入式接入：尽量不改动现有上位机软件和实验流程。
- AI 辅助配置：通过单 prompt 对话生成标准工作流，结合已保存锚点和运行时知识库。
- OCR 观测闭环：截图、裁剪、OCR 读取、文本匹配补齐接口缺口。
- 真实 UI 自动化：Windows 走 Win32 SendInput/SetCursorPos；Linux/X11 走 python-xlib 窗口扫描 + Pillow 截图 + xdotool 输入（同一套锚点坐标语义）。
- 数据统一回传：运行结果从 `run_trace.jsonl` 的步骤级事实提取并上传到 SpecLabOS。
- 可追溯和可扩展：以模板、契约和评测用例支撑后续仪器扩展。

## 双层结构化架构

SmartAccess 采用“AI 认知 + 工程落地”的双层结构化架构，不把大模型能力停留在对界面的单次识别上，而是将 AI 对仪器操作的理解能力、设备使用记忆的持续积累能力，以及软件工程中的标准接口、固定流程、实时通讯和审计机制组织成一个可交付系统。

第一层是 **AI 理解层**。这一层充分发挥多模态大模型对界面截图、按钮语义、操作意图、历史经验和异常现象的综合理解能力，通过持续积累设备使用记忆，逐步形成面向不同仪器、不同上位机软件和不同实验场景的通用操作认知框架。它关注的是“看懂界面、理解任务、识别关键控件、推理下一步动作、判断执行反馈”，用于解决跨设备、跨场景、跨软件版本的识别适配问题。

第二层是 **软件工程层**。这一层把 AI 给出的理解结果转化为稳定、可执行、可审计的工程资产：通过工具化调用接口封装点击、输入、快捷键、截图和 OCR 等动作；通过标准化识别方法沉淀锚点、观测区域和文本匹配规则；通过固定编排工作流约束执行顺序、等待策略和异常处理；通过实时通讯与平台同步机制回传执行状态、运行 trace 和结构化结果。它关注的是“能不能稳定运行、能不能复用、能不能追溯、能不能交付到真实实验室环境”。

两层之间不是简单串联，而是相互增强：AI 理解层负责把复杂、异构、变化频繁的仪器界面转化为可解释的操作意图和锚点建议；软件工程层负责把这些建议固化为 `anchors.yaml`、`workflow.yaml`、`run_trace.jsonl` 和平台适配契约。最终系统实现了 AI 理解能力与软件工程能力的深度融合，形成一个非侵入式、可复用、可扩展的智能仪器监控与信息化系统。

从产品形态上看，SmartAccess 的目标不是替代仪器厂商软件，而是在不改造原有上位机、不强依赖 SDK/API、不破坏实验人员既有习惯的前提下，为科学仪器增加一层“可观察、可执行、可回放、可接入平台”的智能外骨骼。

## 核心文档

- [产品需求文档](docs/PRD.zh-CN.md)
- [技术规格说明](docs/SPEC.zh-CN.md)
- [系统架构总览](docs/architecture/system-overview.md)
- [软件总体设计](docs/architecture/software-design.md)
- [AI 组件设计](docs/architecture/ai-components.md)
- [关键契约与样例](docs/contracts/interfaces.md)
- [功能更新日志](docs/CHANGELOG.zh-CN.md)
- [近期实现更新 2026-06-11](docs/recent-updates-2026-06-11.md)
- [仓库级 Agent 协作约束](ai/AGENT.md)

### 站端智能（v2.0 规划 · SmartAccess = Edge Evolution Runtime）

> 边界：RSI Intelligence（分析、根因推理、候选生成、策略搜索）属于 ScienceDiscovery；SmartAccess 只做能力与证据、Proposal 校验、Edge Evaluation、发布生命周期与确定性失败分类，不建设独立 RSI Engine。
> v2.1.0：M3 全部落地——锚点提案在录制截图上 `shadow_replay`（按各自观测区裁剪 OCR）、解析器提案用 golden 集离线重算；解析器灰度 = 激活升 patch 版本 + 立即 golden 校验，失败 / 回滚退役（`RETIRED`）。`scripts/demo_edge_evolution.py` 跑出 PASS / `established` 与两条回滚路径。
> v2.0.0：代码落地「MCP 访问即可执行」——删除 `execution_grant` 契约/验签/`SMARTACCESS_GRANT_SECRET` 与 `grant_id` 审计；`prepare_run(workflow, parameters?, mode?)`，执行授权由 Unified MCP 的 Bearer token 承担（破坏性变更）。
> v2.0.1：新增界面渐进披露式简化——进化页状态去重 / 2 个关键指标 / 证据首屏可见；数据资产空状态与元数据折叠；AI 识别能力两步向导；空跑开关、可折叠运行上下文、可折叠 MCP 调用记录；不改导航与功能。
> v1.6.1：产品 PRD v2.1 移除 `execution_grant`，SD 通过 Unified MCP 访问即可执行；SpecLabOS 不再参与 SA 执行授权。
> v1.6.0：「进化」页 v3 评审工作台——左侧可筛选提案列表 + 右侧生命周期步骤条 / 决策摘要 / 响应式评测指标 / 证据标签页；评测通过不等于已批准，批准不等于已生效；高风险批准需二次确认。
> v1.5.0：`submit_proposal` 已从占位升级为完整校验（服务端 `target_revision`、mutation 白名单、证据完整性、幂等落盘）。
> v1.5.0 M-UI：站端智能已在桌面可见——顶栏「AI 接管」状态点与系统设置 MCP 分组（启停 / token 轮换 / 调用记录，保存即生效）、校准页「AI 识别能力」向导与能力徽标、运行监控「空跑开关 / 可折叠运行上下文 / 失败归因 / 导出证据包」、运行概览「离线评测」卡、数据资产页「复算校验」；不新增导航页与标签页，界面内无 RSI 智能。
> v1.5.0 M3：Edge Evolution Runtime 闭环——AI Agent 提案经 `submit_proposal` 收件后自动离线评测（`get_evaluation_result`，第 15 个 MCP 工具），人在新增的「进化」页标记通过 / 批准 / 开始灰度 / 回滚；候选写入正式路径后 5 次真实运行被监控，任一回滚触发自动恢复基线。一键复现：`PYTHONPATH=src python scripts/demo_edge_evolution.py`。

- [三仓库总体方案：SA × ScienceDiscovery × SpecLabOS](docs/architecture/ai-native-station-overview.zh-CN.md)
- [站端智能产品 PRD](docs/PRD-station-intelligence.zh-CN.md)
- [站端智能开发 PRD](docs/DEV-PRD-station-intelligence.zh-CN.md)
- [分阶段里程碑与执行步骤](docs/roadmap/station-rsi-milestones.zh-CN.md)
- [Unified MCP Server 接入说明（ScienceDiscovery → SmartAccess）](docs/contracts/mcp-server.zh-CN.md)

## 仓库结构

```text
.
├── README.md
├── resource/
│   └── icon.png
├── docs/
│   ├── PRD.zh-CN.md
│   ├── SPEC.zh-CN.md
│   ├── CHANGELOG.zh-CN.md
│   ├── architecture/
│   │   ├── system-overview.md
│   │   ├── software-design.md
│   │   └── ai-components.md
│   └── contracts/
│       ├── interfaces.md
│       ├── mcp-server.zh-CN.md   # Unified MCP 接入说明（SD → SA）
│       └── examples/        # anchors/capability/workflow/platform/run_trace/eval 样例
├── src/smartaccess/
│   ├── bootstrap/           # 依赖注入与桌面启动
│   ├── desktop/             # PyQt6 工作台
│   │   ├── pages/           # 锚点/工作流/执行/模板平台/运行概览/数据采集/数据资产
│   │   ├── shell/           # 主窗口/主题/应用入口
│   │   ├── viewmodels/      # UI 状态与数据绑定
│   │   └── widgets/         # 可复用组件（截图画布/步骤表/日志视图等）
│   ├── runtime/
│   │   ├── adapters/        # Win32·X11自动化/OCR/AI生成器/SpecLabOS
│   │   ├── application/     # 服务层（锚点/工作流/模板平台/运行/AI知识库）
│   │   └── orchestration/   # 编排器/执行器/观测器/恢复引擎
│   ├── station/             # 站端能力层：能力描述/MCP Server/工具面/证据包/运行锁
│   ├── data_intelligence/   # 数据智能层：内容寻址原始库/资产清单/版本化 parser/QC（smartaccess-data）
│   ├── eval/                # 可执行评测与基线采集（smartaccess-eval）
│   └── shared/
│       ├── config/          # 应用配置
│       ├── contracts/       # YAML契约模型（anchors/capability/workflow/run_trace/data_asset）
│       └── events/          # 事件总线与运行时事件
├── tests/
│   ├── contract/            # 契约样例验证
│   ├── integration/         # 服务/编排/外观集成测试
│   └── desktop/             # 桌面冒烟测试
├── workspace/               # 运行时工作区（锚点集/工作流草稿/模板/AI知识库）
└── ai/                      # memory/skills/agents/harness
```

### `src/smartaccess/`

- `bootstrap/`：依赖注入、提供者装配与桌面启动入口。
- `desktop/`：PyQt6 工作台，主导航为 `锚点`、`工作流`、`模板/平台`、`执行` 四个一级页面。
- `runtime/adapters/`：`DesktopAutomationBase` 平台无关坐标/分发骨架 + Win32 / X11 真实自动化、本地 OCR、AI 生成器、SpecLabOS HTTP 客户端及对应 stub。
- `runtime/application/`：AnchorService、WorkflowService、TemplateService、PlatformSyncService、RunService、AIRuntimeStore 等服务层。
- `runtime/orchestration/`：Orchestrator 编排器、Executor 执行器、Observer 观测器、RecoveryEngine 恢复引擎。
- `shared/`：应用配置、Pydantic 契约模型（anchors / workflow / run_trace）、事件总线。

### `workspace/`

- `anchors/`：已保存锚点集（`anchors.yaml`）。
- `workflows/`：工作流草稿（`draft.yaml`）。
- `templates/`：本地模板副本（`{template_id}/{version}/workflow.yaml`）。
- `runs/`：运行轨迹、截图和导出产物。
- `ai-runtime/`：AI 运行时知识库（episodes / memory / skills / index.json）。

## 体系总览

### 1. 产品总览海报

![SmartAccess 产品总览海报](resource/smartaccess-product-overview.png)

### 2. 双层架构图

该图展示 SmartAccess 的“双层结构化架构”：上层负责 AI 认知、任务理解、设备使用记忆和技能复用，下层负责工程化执行、接口契约、运行编排、观测审计和异常恢复，说明系统如何把大模型能力转化为可追踪、可复用、可落地的仪器操作自动化流程。

![SmartAccess 双层结构化架构](resource/smartaccess-two-layer-architecture.png)


### 3. 非侵入式接入流程图

![SmartAccess 非侵入式接入流程](resource/smartaccess-noninvasive-workflow.png)


### 4. 技术闭环图

![SmartAccess 执行观测审计回传闭环](resource/smartaccess-runtime-loop.png)

### 5. 桌面端功能分区图

![SmartAccess 桌面端功能分区](resource/smartaccess-desktop-workbench.png)

### 6. 平台集成场景图

![SmartAccess 与 SpecLabOS 集成](resource/smartaccess-speclabos-integration.png)

### 7. SmartAccess 与 SpecLabOS 联动技术路线图

![SmartAccess 与 SpecLabOS 联动技术路线](resource/smartaccess-speclabos-technical-route.png)

### 8. 设备记忆与复用图

![SmartAccess 设备使用记忆驱动复用](resource/smartaccess-device-memory-reuse.png)


## AI 组件分层

### 产品运行时 AI

- `memory/product/`：动作原语、锚点配置、OCR 观测、恢复规则。
- `skills/runtime/`：工作流设计、UI 编排、锚点标注、平台映射、异常恢复。
- `agents/runtime/`：orchestrator、executor、observer、recovery。
- `harness/runtime/`：运行时装配、事件总线、会话边界、审计约束。

### 仓库协作 AI

- `memory/repo/`：项目背景、术语、路线图。
- `skills/repo/`：PRD 维护、架构一致性检查、README 维护、文档同步。
- `agents/repo/`：product-analyst、technical-writer、architecture-steward。
- `harness/evals/`：关键场景回归评测和契约验收。

## 文档同步约束

每次完成会影响产品行为、运行时契约、UI 语义、工作流字段或 AI 组件的改动后，都需要执行项目级 `ai/skills/repo/documentation-sync`：同步更新功能日志、PRD、SPEC、契约说明、README、memory 和相关 skill，避免实现与文档脱节。

## 环境配置

推荐使用 Conda 环境名 `smartaccess`：

```bash
conda env create -f environment.yml
conda activate smartaccess
pip install -e ".[desktop,serve,dev]"

# 需要 Unified MCP（ScienceDiscovery 接入）时
pip install -e ".[desktop,serve,dev,mcp]"
```

开发态配置从 `.env` 读取，可从示例复制：

```bash
copy .envexample .env
```

关键变量：

- `SMARTACCESS_WORKSPACE_DIR`：运行时工作区，默认 `workspace`。
- `SMARTACCESS_VISION_PROVIDER`：桌面真实 OCR 使用 `local`，测试可用 `stub`。
- `SMARTACCESS_UDP_HOST` / `SMARTACCESS_UDP_PORT`：Edge API 下发 UDP 执行信号的目标。
- `SMARTACCESS_AI_TEXT_PROVIDER` / `SMARTACCESS_AI_TEXT_BASE_URL` / `SMARTACCESS_AI_TEXT_MODEL` / `SMARTACCESS_AI_TEXT_API_KEY` / `SMARTACCESS_AI_TEXT_TIMEOUT_SECONDS`：文字 LLM 配置，用于 **AI 生成工作流**（不需要图片识别）。
- `SMARTACCESS_AI_VISION_PROVIDER` / `SMARTACCESS_AI_VISION_BASE_URL` / `SMARTACCESS_AI_VISION_MODEL` / `SMARTACCESS_AI_VISION_API_KEY` / `SMARTACCESS_AI_VISION_TIMEOUT_SECONDS`：多模态模型配置，用于 **AI 辅助接入**（需要识别截图）。目前仅 `provider=codex` 通过 Responses 接口支持图片，其他 provider 走 Chat Completions 仅文字。
- `SMARTACCESS_AI_USER_AGENT`：AI 请求头中的 `User-Agent`，用于兼容部分网关或 Cloudflare 策略；TEXT 与 VISION 共享。
- 向后兼容：若未配上述 TEXT/VISION 变量，但配了旧的 `SMARTACCESS_AI_PROVIDER` / `SMARTACCESS_AI_BASE_URL` / `SMARTACCESS_AI_MODEL` / `SMARTACCESS_AI_API_KEY` / `SMARTACCESS_AI_TIMEOUT_SECONDS` 单组写法，TEXT 与 VISION 都回退到此组；进一步若旧单组也未配，再回退到早期 `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` / `DEEPSEEK_TIMEOUT_SECONDS`。
- `provider=template` 时对应用途的 AI 功能禁用（不发起外部请求）。

### AI 配置与接入

- 工作流草稿生成和设备接入页的 AI 辅助接入都已统一到 OpenAI-compatible 生成链路。
- 桌面端右侧工具栏集中配置 AI profile：可分别选择“配置工作流”和“设备接入”使用的模型档案，选择会保存到 `workspace/config/app_settings.json`；工作流页和设备接入页内不再出现模型切换控件。
- 每个模型档案使用自己的 API key，切换 Codex / DeepSeek 时不会复用另一个模型的 key。
- 设备接入页发起 AI 辅助接入时，会把当前窗口截图作为多模态上下文一并发送，用于生成简化后的 `anchors.yaml` 建议。
- 启动时会自动读取项目根目录 `.env`；系统环境变量仍优先于 `.env`。

### Cloudflare / 网关限制

- 如果 AI 请求返回 `HTTP 403 Cloudflare 1010`，说明端点拦截了当前请求指纹，不是本地 YAML 或 OCR 配置错误。
- 运行时会自动带上浏览器风格的 `User-Agent`、`Origin`、`Referer` 请求头，并把错误压缩成可操作提示。
- 如果仍被拦截，优先调整 `SMARTACCESS_AI_USER_AGENT`，或者让模型服务提供方放行该 API 客户端。

### SmartAccess 与 SpecLabOS 联动

1. 在 `.env` 中配置 `SMARTACCESS_PLATFORM_PROVIDER=real`、`SPECLABOS_BASE_URL` 和 `SPECLABOS_API_KEY`。
2. 在 SmartAccess workflow 的 `metadata` 中填写 `template_id` 与 `template_version`，用于平台侧保存模板版本。
3. 在“模板/平台”页点击发布，SmartAccess 会调用 SpecLabOS 的 `/api/smartaccess/templates/publish`，并保留本地模板副本。
4. 在设备接入页为每台设备选择图片，点「同步到平台」后上传到 SpecLabOS。同一台电脑可以同步多台设备，在线状态跟随这台执行端的心跳。
5. 配置 `SMARTACCESS_DEVICE_ID` 和 `SMARTACCESS_RABBITMQ_*` 后，启动远程任务 worker：

```powershell
smartaccess-worker
```

worker 会消费 SpecLabOS 下发给 `SMARTACCESS_DEVICE_ID` 的任务，启动本地 workflow，并通过 `/api/smartaccess/runs/{run_id}/events` 回传接受、拒绝和运行事件。第一版回传保存本地 trace 摘要和截图路径，不上传截图二进制。

`SMARTACCESS_DEVICE_ID` 表示当前安装 SmartAccess 的执行端电脑 ID，例如 `lab-pc-01`；它决定哪台 SmartAccess worker 消费平台任务。`vpn软件`、`weixin` 这类值属于目标设备/目标软件或锚点配置，不应作为 `SMARTACCESS_DEVICE_ID`。

## 新增一个仪器接入的最小步骤

1. 在 `docs/contracts/` 明确该仪器的 `anchors.yaml`、平台字段映射和运行 trace 读取方式。
2. 在 `ai/memory/product/` 补充锚点、动作能力、OCR 观测和安全限制。
3. 在 `ai/skills/runtime/` 选择或新增对应的工作流设计、锚点标注、平台映射技能。
4. 在 `ai/agents/runtime/` 明确 orchestrator、executor、observer、recovery 的职责分配。
5. 在 `ai/harness/evals/cases/` 新增回归用例，覆盖首次接入、执行、OCR 命中/超时、异常和回传。

新建设备 ID 必须使用 `体系-实验室-产品型号-设备编号` 四段格式，并用 ASCII `-` 分隔，例如 `氟基-2236实验室-元能极片电阻仪-01`。该 ID 同时作为新建 `anchors.yaml` 的 `profile_id` 和 workflow 的 `metadata.anchor_profile` 引用；历史旧锚点文件仍可加载，但新建设备接入页和后端创建路径会阻断非法 ID。

## 观察区域锚点编辑

1. 在设备接入页先选择目标窗口并捕获截图。
2. 为可点击或输入位置添加动作锚点，例如 `搜索框`、`文本输入`、`发送按钮`。
3. 如果某个动作后需要 OCR 校验，勾选该锚点的 `OCR观测`，系统会创建或使用 `{锚点ID}_observe` 观察区域。
4. 动作区域用于点击、输入和聚焦；观察区域只用于 OCR 读取。两者可以重合，也可以分开拖拽。
5. 保存后 `anchors.yaml` 会同时写入 pixel 和 normalized 坐标，运行时按当前窗口尺寸映射。

## OCR 配置与执行逻辑

- 本地 OCR provider 是 `LocalVisionProvider`，依赖 `opencv-python`、`paddleocr` 和 `paddlepaddle`。
- 锚点配置在 `anchors.yaml`：`action_region` 用于点击/聚焦，`observe_region` 用于动作后的 OCR 读取。
- 工作流配置在 `workflow.yaml`：OCR 步骤用 `expected_text`、`match_mode`、`timeout_seconds`、`poll_interval_seconds` 声明识别规则；默认超时 `10.0s`、轮询间隔 `0.5s`。
- `type` 步骤支持 `input_mode: free` 和 `input_mode: incrementing`。自由输入沿用 `value`；递增式输入在运行时按 `{device_id}-{author}-{date}-{counter:03d}` 解析，日期由 `date_format` 控制，计数器按 `workflow_id + sequence_key` 持久化。
- 每个 `type + incrementing` 步骤都有独立 `increment_rule`；桌面工作流表格通过“参数摘要”和“配置”按钮编辑本行模板、变量名、日期格式、起始值、计数位数和循环范围。
- 同一次 run session 内相同递增变量只生成一次值并复用；只有 workflow 成功完成后才持久化推进下次值，失败、取消或阻塞不会消耗编号。
- Orchestrator 按“异常检查 → 锚点执行前校验 → 人工确认 → 动作执行”运行步骤；非等待步骤成功后按 `step.wait_seconds` 后置等待，缺省为 `1.0s`，显式 `0` 表示不等待；OCR 步骤按 `poll_interval_seconds` 周期截图并读取锚点 `action_region`，缺省间隔为 `0.5s`。
- 每步都会写入 `run_trace.jsonl`，包含期望 OCR、实际 OCR、匹配结果、尝试次数、耗时、截图路径和错误详情；递增式输入写入 trace 的 `action.value` 是运行时解析后的真实输入值。
- 运行监控日志在任务开始和结束时输出 START/END 边界，并展示执行前校验的方式、尝试次数、文字结果或图像相似度；失败日志保留 OCR 规则、实际文本、匹配结果和尝试次数。

## 能力示例

受版本控制的示例位于 `docs/contracts/examples/`，用于证明系统能力和作为导入 workspace 前的模板。

### 串口调试助手 UDP

- 锚点集：`docs/contracts/examples/serial_debug_assistant_udp/anchors.yaml`
- 工作流：`docs/contracts/examples/serial_debug_assistant_udp/workflow.yaml`
- 覆盖能力：选择 UDP 模式、设置本地端口、打开 UDP 服务、输入并发送 `SmartAccess UDP validation`，再用 OCR 检查收发日志。
- 运行前打开目标“串口调试助手/网络调试助手”，把示例锚点导入或按示例重新框选坐标，确认窗口标题包含“串口调试助手”。
- workspace 中同时提供了可直接测试的草稿：
  `workspace/anchors/serial_debug_assistant_udp/anchors.yaml`
  `workspace/instruments/serial_debug_assistant_udp/instrument_profile.yaml`
  `workspace/workflows/wf_serial_debug_assistant_udp_send/draft.yaml`
- workspace 版本按 `1322x914` 截图基准保存，并给打开/发送相关锚点配置了 OCR 观察区。

### Windows 计算器

- 锚点集：`docs/contracts/examples/windows_calculator/anchors.yaml`
- 工作流：`docs/contracts/examples/windows_calculator/workflow.yaml`
- 覆盖能力：聚焦计算器、输入 `12+34`、回车计算，并用 OCR 检查结果区包含 `46`。
- 运行前打开 Windows 计算器标准模式，确保窗口可见、无遮挡，并按当前窗口尺寸校准结果显示区和按键焦点锚点。

### 运行方法

1. 启动桌面端：`python run_desktop.py`。
2. 在“设备接入与校准”页扫描目标窗口，按示例创建或导入锚点集，保存到 `workspace/anchors/{profile_id}/anchors.yaml`。
3. 在“工作流设计”页选择锚点集，载入或按示例保存 workflow 到 `workspace/workflows/{workflow_id}/draft.yaml`。
4. 运行标准化检查，通过后切到“运行监控”页选择工作流并开始。
5. 查看步骤时间线、步骤审计、OCR 文本、截图链接和 `run_trace.jsonl`。

### 运行结束提醒与系统托盘

本地发起的运行结束后会主动提醒，无需手动切回软件窗口确认结果：

- **运行失败**：自动切回并前置主窗口，弹置顶告警弹窗（含失败步骤、失败原因、耗时），可一键“查看运行日志”跳转监控页对应会话。
- **运行完成/取消**：发送系统托盘通知并闪烁任务栏图标，点击通知即可回到主窗口，不打断当前操作。
- **云端远程任务不提醒**：SpecLabOS 下发的远程运行结果在云端任务详情中查看，执行端不打扰；需要执行端人工介入的阻塞确认弹窗保持不变。

主窗口支持**最小化到系统托盘后台常驻**：

- 点击窗口关闭按钮（X）即最小化到托盘，云端远程任务接收与数据采集监听在后台继续运行。
- 单击/双击托盘图标或点击托盘通知可还原主窗口；右键托盘图标可选择“显示主界面”或“退出”。
- 托盘退出时若有正在运行或等待确认的会话、或数据采集监听进行中，会先弹窗确认，防止误退出中止任务。
- **单实例运行**：再次双击运行程序不会启动第二个实例，而是把已在托盘后台运行的窗口唤醒带回前台。

### 数据采集

SmartAccess 已内嵌兼容 SmartDataHub 的设备端采集器，可在左侧底部的“数据采集”页完成配置、启动、停止和状态监控：

1. 填写采集器 ID 与站点；设备 ID、SmartDataHub 服务地址及采集密钥统一读取 `.env` 中的 `SMARTACCESS_DEVICE_ID`、`SPECLABOS_BASE_URL`、`SPECLABOS_DATAHUB_KEY`。
2. 添加一个或多个监听器；文件型监听器按文件模式上传，目录资产型监听器会按顶层结果目录逐文件上传。
   数据类型为固定分类：日志类（`device_log`）、样品类（`sample_record`）、报告类（`report`）、数据结果类（`result_data`）和其它（`other`）。
3. 点击“启动采集”。可选择启动时扫描已有数据，采集器会随后持续监听创建、移动和可选的修改事件。
4. 页面会显示监听器状态及 SQLite 队列中的待上传、已上传、失败待重试和终止失败数量；最大自动重试次数默认是 `3`，达到上限后可查看失败原因并通过“手动重试”重新入队。
5. 点击“停止采集”可随时安全停止。

采集配置保存在 `workspace/data_collection/collector.yaml`，格式与 SmartDataHub 原有的 `collector.config.yaml` 兼容；本地可靠上传队列位于 `workspace/data_collection/collector_queue.db`。

## v2 简化模型特性

- ✅ 七页主导航：锚点、工作流、执行、模板/平台、运行概览、数据采集、数据资产
- ✅ `anchors.yaml` 作为唯一锚点配置
- ✅ 新建设备 ID 使用 `体系-实验室-产品型号-设备编号` 四段主键规则
- ✅ 简化 `workflow.yaml`：线性步骤 + anchor_id + action + expected_text/match_mode + type 输入模式
- ✅ `type` 步骤支持自由输入和运行内递增输入
- ✅ OCR-only 观测链路：截图、裁剪、OCR 读取、文本匹配
- ✅ 真实 UI 自动化（click/type/hotkey/press_enter；双击用两个连续 click 步骤表达）：Windows Win32；Linux/X11 需 `python-xlib`、`pillow`、`xdotool`，`SMARTACCESS_AUTOMATION_PROVIDER=real` 按平台分派
- ✅ `run_trace.jsonl` 自动记录每步 OCR 事实、截图路径、等待策略、真实输入值和错误详情
- ✅ 运行日志 START/END 边界标识设备、作者、工作流和 session
- ✅ 本地运行结束提醒：失败弹置顶告警、完成发托盘通知，云端远程任务不提醒
- ✅ 系统托盘常驻：关窗最小化到托盘，云端任务与数据采集后台运行
- ✅ 平台从 trace 提取结果
- ✅ 模板/平台仍为一级入口，但只发布和回拉新简化 workflow

## 推荐开发顺序

1. 先固化契约：`anchors.yaml`、`workflow.yaml`、`platform_adapter.yaml`、`run_trace.jsonl`、`eval_case.yaml`。
2. 再实现锚点页：窗口扫描、截图、画布、action/observe 区域保存。
3. 接着实现工作流页：锚点集选择、单 prompt 生成、步骤表和标准化检查。
4. 然后实现执行页：开始/停止/取消、OCR 轮询、截图、日志和 trace。
5. 最后补模板/平台闭环：模板发布、回拉、状态/trace 上传、评测自动化。

## 打包为 EXE

```powershell
# 安装 PyInstaller
pip install pyinstaller

# 打包为单个 exe（保留终端窗口，方便查看日志）
pyinstaller --onefile --icon=resource/icon.png --name=SmartAccess --add-data="resource/icon.png;resource" run_desktop.py

# 若要隐藏终端黑窗，加上 --windowed（日志将不可见，建议配合文件日志使用）
pyinstaller --onefile --windowed --icon=resource/icon.png --name=SmartAccess --add-data="resource/icon.png;resource" run_desktop.py
```

输出文件：`dist/SmartAccess.exe`

## 验证

```bash
# 运行全部测试
python -m pytest tests/ -v

# 启动桌面工作台（需 PyQt6 + opencv-python + paddleocr）
python run_desktop.py

# 启动 Edge API，向串口/流程执行主机发送 UDP 执行信号
smartaccess-edge

# 运行全部 eval case（离线，不依赖真机）
smartaccess-eval run --all

# 采集基线（按设备分组，输出到 workspace/rsi/baseline；Edge Evaluation 的参照系）
smartaccess-eval baseline ai/harness/evals/cases/07-windows-calculator-ocr.yaml --repeat 5

# 开启 Unified MCP（默认关闭；token 写入 workspace/station/mcp_token）
SMARTACCESS_MCP_ENABLED=true python run_desktop.py

# MCP 全链路脚本化联调：内嵌 stub 站点录制 fixture；或加 --url 打真实桌面端
smartaccess-mcp-rehearsal

# 数据资产：入库 → 列出 → 解析（版本化 parser + QC）→ 校验原始对象未被改动
smartaccess-data ingest <file.csv> --instrument <instrument_id> --sample <sample_id>
smartaccess-data list --instrument <instrument_id>
smartaccess-data parse <asset_id>            # parser 按能力描述 / 扩展名自动选择，也可 --parser/--version
smartaccess-data verify
smartaccess-data reparse --all --verify      # 全量重建并逐条比对（CI 步骤）；不一致时 --repair 修复
```

开启「数据采集」后，监听目录里稳定下来的文件会在进入上传队列的同时自动入账为数据资产（同路径同内容幂等），
`list_data_assets` 立刻可见，ScienceDiscovery 调 `parse_data_asset` 时再解析。

桌面端「数据资产」页：左侧资产列表（仪器过滤 + 搜索），右侧三标签——`原始`（哈希 / 来源 / 原始库位置，只读）、
`解析`（parser 版本、光谱图与峰表、重新解析）、`QC`（逐条检查）。

## 当前默认假设

- MVP 以 `Windows` 上位机场景为主；`Linux/X11` 自 v1.5.0 起支持窗口扫描、截图与 xdotool 输入（Wayland 原生会话不支持，Electron 应用托盘隐藏后需先从托盘恢复）。
- v2 只支持线性顺序工作流，复杂流程控制进入后续版本评估。
- 平台需要结果时从 run trace 中读取每步 OCR 事实。
- 工作流 AI 界面只有一个 prompt 输入；锚点集选择属于工作流上下文，不作为 prompt token/reference 暴露给用户。
- 研发工作以“文档先行、契约先行、评测先行”为原则。
