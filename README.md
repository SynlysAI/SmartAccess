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
- 真实 UI 自动化：Win32 SendInput/SetCursorPos 驱动点击、输入、快捷键等动作原语。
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
│       └── examples/        # anchors/workflow/platform/run_trace/eval 样例
├── src/smartaccess/
│   ├── bootstrap/           # 依赖注入与桌面启动
│   ├── desktop/             # 桌面壳：承载 Web 界面、托盘、悬浮条、置顶弹窗
│   │   └── shell/           # 应用入口/托盘/更新器/单实例
│   ├── runtime/
│   │   ├── adapters/        # Win32自动化/OCR/DeepSeek/SpecLabOS
│   │   ├── api/             # 本地 HTTP/WebSocket API（界面与后端的唯一通道）
│   │   ├── application/     # 服务层（锚点/工作流/模板平台/运行/AI知识库）
│   │   └── orchestration/   # 编排器/执行器/观测器/恢复引擎
│   └── shared/
│       ├── config/          # 应用配置与数据目录定位
│       ├── contracts/       # YAML契约模型（anchors/workflow/run_trace）
│       └── events/          # 事件总线与运行时事件
├── frontend/                # Web 界面（React 19 + TypeScript + Tailwind 4）
├── installer/               # Inno Setup 安装包脚本
├── tests/
│   ├── contract/            # 契约样例验证
│   ├── integration/         # 服务/编排/外观集成测试
│   └── desktop/             # 桌面壳冒烟测试
└── workspace/               # 运行时工作区（安装版与便携版同样在程序目录下）
└── ai/                      # memory/skills/agents/harness
```

### `src/smartaccess/`

- `bootstrap/`：依赖注入、提供者装配与桌面启动入口。
- `desktop/`：桌面壳。用 `QWebEngineView` 承载 `frontend/` 构建出的 Web 界面，负责窗口、托盘、运行悬浮条、三个置顶弹窗（人工确认/运行失败/退出确认）、自动更新与单实例。界面与后端只通过 `runtime/api/` 的本地 HTTP/WebSocket 通信。
- `runtime/api/`：本地 API 层（FastAPI），监听 `127.0.0.1` 随机端口，Bearer token + Host 白名单校验。
- `runtime/adapters/`：Win32 真实自动化、本地 OCR、DeepSeek AI 生成器、SpecLabOS HTTP 客户端及对应 stub。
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
```

开发态配置从 `.env` 读取，可从示例复制：

```bash
copy .envexample .env
```

一般只需修改 `SMARTACCESS_DEVICE_ID`，并把示例中标注「向管理员获取」的密钥填上。`SMARTACCESS_DEVICE_ID` 留空（或环境变量、设置页覆盖值和 `.env` 都没配）时自动使用本机检测值（`pc-用户名-机器名`），设置页的「检测本机」用同一套规则；已配置的值原样保留。首次启动若未找到 `.env`，程序会自动从 `.envexample` 创建，并在顶部提示到「系统设置」页填写后重启。统一分发配置时，可在设置页底部点「导入 .env」选中现成的 `.env`，覆盖当前配置并清除设置页保存的覆盖值，重启生效。自动化提供者打包版默认 `real`（真实窗口），源码运行默认 `stub`：设备接入页的窗口列表为模拟数据、无法截图，页面上会有提示。

关键变量：

- `SMARTACCESS_WORKSPACE_DIR`：运行时工作区。留空时用程序目录下的 `workspace/`（源码运行即仓库下）；`.env` 同在程序目录下。程序目录不可写时（如 `C:\Program Files` 普通账号）自动回退到 `%LOCALAPPDATA%\SmartAccess\`。
- `SMARTACCESS_VISION_PROVIDER`：桌面真实 OCR 使用 `local`，测试可用 `stub`。
- `SMARTACCESS_UDP_HOST` / `SMARTACCESS_UDP_PORT`：Edge API 下发 UDP 执行信号的目标。
- `SMARTACCESS_AI_TEXT_PROVIDER` / `SMARTACCESS_AI_TEXT_BASE_URL` / `SMARTACCESS_AI_TEXT_MODEL` / `SMARTACCESS_AI_TEXT_API_KEY` / `SMARTACCESS_AI_TEXT_TIMEOUT_SECONDS`：文字 LLM 配置，用于 **AI 生成工作流**（不需要图片识别）。
- `SMARTACCESS_AI_VISION_PROVIDER` / `SMARTACCESS_AI_VISION_BASE_URL` / `SMARTACCESS_AI_VISION_MODEL` / `SMARTACCESS_AI_VISION_API_KEY` / `SMARTACCESS_AI_VISION_TIMEOUT_SECONDS`：多模态模型配置，用于 **AI 辅助接入**（需要识别截图）。目前仅 `provider=codex` 通过 Responses 接口支持图片，其他 provider 走 Chat Completions 仅文字。
- `SMARTACCESS_AI_USER_AGENT`：AI 请求头中的 `User-Agent`，用于兼容部分网关或 Cloudflare 策略；TEXT 与 VISION 共享。
- 向后兼容：若未配上述 TEXT/VISION 变量，但配了旧的 `SMARTACCESS_AI_PROVIDER` / `SMARTACCESS_AI_BASE_URL` / `SMARTACCESS_AI_MODEL` / `SMARTACCESS_AI_API_KEY` / `SMARTACCESS_AI_TIMEOUT_SECONDS` 单组写法，TEXT 与 VISION 都回退到此组；进一步若旧单组也未配，再回退到早期 `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` / `DEEPSEEK_TIMEOUT_SECONDS`。
- `provider=template` 时对应用途的 AI 功能禁用（不发起外部请求）。

### 前端开发模式（Web 界面）

新版 Web 界面源码在 `frontend/`（React 19 + TypeScript + Tailwind CSS 4），开发时不需要启动 Qt：

```powershell
# 终端 1：只启动本地 API（127.0.0.1:7001，跳过令牌校验）
.\.venv\Scripts\python.exe -m smartaccess serve --port 7001   # 等价：smartaccess-web-dev

# 终端 2：Vite 开发服务器（1420 端口，/api 与 /api/ws 代理到 7001）
cd frontend
npm install
npm run dev
```

浏览器打开 http://127.0.0.1:1420 即是完整界面，修改即时热更新。构建产物由 `npm run build` 生成到 `frontend/dist/`，桌面壳启动时读取该目录。

**改完前端务必重新构建**：`npm run build --prefix frontend`，否则桌面端看到的仍是旧版。

桌面端启动（`python run_desktop.py` 或安装版 `run_desktop.exe`）会先构建前端产物（打包时已内嵌），再以 `QWebEngineView` 承载 Web 界面，启动后直接进入主界面。左下角的「登录」始终显示：未配置 `SPECLABOS_BASE_URL` 时点击会提示先到系统设置配置平台地址；配置后登录，登录后显示用户名。未登录可以浏览和配置，但不能发布设备与工作流。界面与后端只通过本地 HTTP/WebSocket API（`src/smartaccess/runtime/api/`）通信。

登录弹窗提供两种登录方式：「统一门户账户」用用户名 + 密码，「OpenEVA 账户」用邮箱 + 密码。OpenEVA 账号的校验与临时账号创建都在 SpecLabOS 侧完成，SmartAccess 只把邮箱和密码送到 SpecLabOS 的 `/api/v1/auth/plane-login`，plane 地址只在 SpecLabOS 配置（`PLANE_BASE_URL`）；平台返回的提示（如「邮箱或密码错误」「尝试过于频繁，请稍后再试」）原样显示。两种方式登录成功后都会注册当前执行端并进入同一个主界面。

登录令牌过期（平台返回 401）时会用本机保存的凭据自动重新登录：凭据按登录方式分条目保存（门户账号一条、OpenEVA 账号一条），都用 Windows DPAPI 加密，只存在当前 Windows 用户可解密的数据目录里；自动重登按最近一次成功登录的方式走对应接口，60 秒内最多尝试一次，密码被平台拒绝后不再重试并提示重新登录。已登录时用户名旁有「退出登录」按钮：退出后清空登录态、删除本机保存的凭据（重启软件不会自动登录）、停掉正在运行的采集监听并回到登录弹窗；静态 API Key 与 DataHub Key 不受影响。

Web 界面覆盖全部功能：设备接入、工作流（列表/画布双模式）、模板/平台、运行监控、运行概览、数据采集、系统设置（含检查更新、导入 .env）。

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
4. 在设备接入页为每台设备选择图片，选择后立即按本地路径预览（文件不存在或不是图片时显示「无法预览」），点「同步到平台」后上传到 SpecLabOS。同一台电脑可以同步多台设备，在线状态跟随这台执行端的心跳。
5. 配置 `SMARTACCESS_DEVICE_ID` 和 `SMARTACCESS_RABBITMQ_*` 后，启动远程任务 worker：

```powershell
smartaccess-worker
```

worker 会消费 SpecLabOS 下发给 `SMARTACCESS_DEVICE_ID` 的任务，启动本地 workflow，并通过 `/api/smartaccess/runs/{run_id}/events` 回传接受、拒绝和运行事件。第一版回传保存本地 trace 摘要和截图路径，不上传截图二进制。

`SMARTACCESS_DEVICE_ID` 表示当前安装 SmartAccess 的执行端电脑 ID，例如 `lab-pc-01`；它决定哪台 SmartAccess worker 消费平台任务。未配置或留空时默认使用本机检测值（`pc-用户名-机器名`）。`vpn软件`、`weixin` 这类值属于目标设备/目标软件或锚点配置，不应作为 `SMARTACCESS_DEVICE_ID`。

- 设备接入页「发布」会把锚点配置、设备信息和各视图的校准截图一起发布到 SpecLabOS，平台上的画布编排据此提供视图与锚点选项，并能在截图上查看、点选锚点位置。
- 云端在画布上创建的模板会自动拉取到本站（`workspace/templates_cloud/`），与本机锚点配置校验通过后，可在「模板/平台」页选中后点「运行」直接执行。
- 「模板/平台」页的来源分三种：本站发布、本地草稿、云端。同步云端不会改变本站发布模板的来源，也不会为它重复下载副本；云端创建的模板在站端只能移除本地副本、不能用发布覆盖，要删除云端原件需在平台上操作。
- 平台下发的任务在执行前会按本机锚点配置校验；消息过期、锚点配置缺失或工作流引用了本机没有的锚点时不会执行，原因会回传到平台的运行记录。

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

**执行期间有置顶悬浮条**：只要有工作流在运行（本地发起或云端下发），屏幕顶部居中会出现一条琥珀色的置顶窄条「⚙ 正在执行自动化 · 工作流 · 第 3/7 步 …」；等待人工确认时变红并显示原因，运行结束自动消失。它不抢焦点、不挡操作，主窗口最小化或缩到托盘时照常显示，点击可回到运行监控页——让正在用这台电脑的人知道鼠标键盘是 SmartAccess 在操作。

本地发起的运行结束后会主动提醒，无需手动切回软件窗口确认结果：

- **运行失败**：自动切回并前置主窗口，弹置顶告警弹窗（含失败步骤、失败原因、耗时），可一键“查看运行日志”跳转监控页对应会话。
- **运行完成/取消**：发送系统托盘通知并闪烁任务栏图标，点击通知即可回到主窗口，不打断当前操作。
- **云端远程任务不提醒**：SpecLabOS 下发的远程运行结果在云端任务详情中查看，执行端不打扰；需要执行端人工介入的阻塞确认弹窗保持不变。

主窗口支持**最小化到系统托盘后台常驻**：

- 顶栏右侧「缩到托盘」按钮把窗口隐藏到托盘，云端远程任务接收与数据采集监听在后台继续运行；系统托盘不可用时该按钮不显示。
- 单击/双击托盘图标或点击托盘通知可还原主窗口；右键托盘图标可选择“显示主界面”或“退出”。
- 窗口关闭按钮（X）和托盘「退出」都是直接退出程序；退出时若有正在运行或等待确认的会话、或数据采集监听进行中，会先弹窗确认，防止误退出中止任务。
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

- ✅ 六页主导航：锚点、工作流、执行、模板/平台、运行概览、数据采集
- ✅ `anchors.yaml` 作为唯一锚点配置
- ✅ 新建设备 ID 使用 `体系-实验室-产品型号-设备编号` 四段主键规则
- ✅ 简化 `workflow.yaml`：线性步骤 + anchor_id + action + expected_text/match_mode + type 输入模式
- ✅ `type` 步骤支持自由输入和运行内递增输入
- ✅ OCR-only 观测链路：截图、裁剪、OCR 读取、文本匹配
- ✅ 真实 Win32 UI 自动化（click/double_click/right_click/type/hotkey/press_enter）
- ✅ `run_trace.jsonl` 自动记录每步 OCR 事实、截图路径、等待策略、真实输入值和错误详情
- ✅ 运行日志 START/END 边界标识设备、作者、工作流和 session
- ✅ 本地运行结束提醒：失败弹置顶告警、完成发托盘通知，云端远程任务不提醒
- ✅ 系统托盘常驻：「缩到托盘」后台运行云端任务与数据采集，关闭按钮直接退出
- ✅ 执行期间置顶悬浮条：本地与云端运行都提示当前步骤，等待确认变红，点击回监控页
- ✅ 平台从 trace 提取结果
- ✅ 模板/平台仍为一级入口，但只发布和回拉新简化 workflow

## 推荐开发顺序

1. 先固化契约：`anchors.yaml`、`workflow.yaml`、`platform_adapter.yaml`、`run_trace.jsonl`、`eval_case.yaml`。
2. 再实现锚点页：窗口扫描、截图、画布、action/observe 区域保存。
3. 接着实现工作流页：锚点集选择、单 prompt 生成、步骤表和标准化检查。
4. 然后实现执行页：开始/停止/取消、OCR 轮询、截图、日志和 trace。
5. 最后补模板/平台闭环：模板发布、回拉、状态/trace 上传、评测自动化。

## 打包与发布

```powershell
# 目录模式（默认）：构建前端 → Nuitka standalone 打包 → 压成 zip → 生成安装包
.\build.bat

# 单文件模式（不生成安装包）
.\build.bat --onefile
```

需要 Node.js 18+（构建前端）与 Inno Setup 6（生成安装包，从 https://jrsoftware.org/isdl.php 安装；未安装时跳过安装包，zip 照常产出）。打包前关闭正在运行的 SmartAccess。版本号在 `src/smartaccess/__init__.py` 的 `__version__`。

产物：

| 文件 | 用途 |
|---|---|
| `dist/SmartAccess-Setup-vX.Y.Z.exe` | 安装包：装到 `Program Files\SmartAccess`，创建桌面与开始菜单快捷方式，支持静默安装 `/S`；v2.0.0 起也是自动更新源 |
| `dist/SmartAccess-vX.Y.Z.zip` | 便携包；v2.0.0 之前的旧版更新器仍从它升级，发版时两个产物都要上传 |

安装版的用户数据（`.env` 与 `workspace/`）在安装目录下，与便携版一致；首次启动自动从模板创建 `.env`，升级覆盖只替换程序文件不会丢数据；卸载时询问是否一并删除。安装目录不可写时自动回退到 `%LOCALAPPDATA%\SmartAccess\`。验证产物、合并 main、打 tag、发布 Release 的完整步骤见 [docs/RELEASE.zh-CN.md](docs/RELEASE.zh-CN.md)。

应用启动后在后台「检查更新」，也可在「关于与更新」里手动检查，读取 GitHub 最新正式 Release。发现新版本时顶部横幅提醒；安装版可自动更新：下载安装包，退出后静默覆盖安装并重新打开，`.env` 和 `workspace` 保留。点「自动更新」后横幅依次显示「正在准备下载」、下载进度百分比和「安装包下载完成，正在启动安装程序」，准备、下载、启动安装三个阶段内按钮禁用；失败时清空下载进度、回到可重试状态并弹出错误提示。便携版与源码运行只提供手动下载。

## 验证

```bash
# 运行全部测试
python -m pytest tests/ -v

# 启动桌面工作台（需 PyQt6 + PyQt6-WebEngine + opencv-python + paddleocr；首次需 npm run build --prefix frontend）
python run_desktop.py

# 启动 Edge API，向串口/流程执行主机发送 UDP 执行信号
smartaccess-edge
```

## 当前默认假设

- MVP 以 `Windows` 上位机场景为主，`Linux` 支持进入 V1。
- v2 只支持线性顺序工作流，复杂流程控制进入后续版本评估。
- 平台需要结果时从 run trace 中读取每步 OCR 事实。
- 工作流 AI 界面只有一个 prompt 输入；锚点集选择属于工作流上下文，不作为 prompt token/reference 暴露给用户。
- 研发工作以“文档先行、契约先行、评测先行”为原则。
