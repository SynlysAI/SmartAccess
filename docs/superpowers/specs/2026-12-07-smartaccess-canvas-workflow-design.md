# SmartAccess 站端：发布锚点配置 · 云端模板拉取与运行 · 下发校验闸：设计

> 日期：2026-12-07
> 分支：基于 `develop`（v1.3.1）新建 `feature/workflow-orchestration`
> 跨仓库契约以 SpecLabOS 仓库 `docs/superpowers/specs/2026-12-07-smartaccess-canvas-workflow-design.md` §5 为准，本文只摘录站端用到的部分。

## 1. 背景

SpecLabOS 新增画布编排：平台上可以把 SmartAccess 的动作节点连成一条线、配好参数、保存为模板（来源记为云端创建）并下发。站端需要配合三件事：

1. 设备接入页的「发布」目前只发设备 ID、名称、窗口标题、发布人和一张图片，平台拿不到锚点配置，画布无从知道设备有哪些视图和锚点。
2. 站端消费云端下发的任务时只校验消息形状，工作流引用了本机不存在的锚点要到执行时才暴露，前面几步可能已经真实执行。
3. 站端只同步云端模板的索引，不下载内容，云端创建的模板在站端看得见、打不开。

## 2. 改动一览

| 模块 | 改动 |
| --- | --- |
| 发布 | 新增 `runtime/application/device_publish.py`：生成发布载荷（设备信息 + 锚点配置 + 锚点版本） |
| 消费 | `runtime/application/remote_task_worker.py`：启动运行前加过期检查与锚点校验闸 |
| 拉取 | `runtime/application/template_service.py`：刷新云端索引时自动下载模板内容，按本机锚点校验 |
| 运行 | `desktop/pages/template_page.py`、`desktop/viewmodels/template_vm.py`：模板页新增「运行」 |
| 装配 | `runtime/application/facade.py`：发布改调新模块；新增读取可运行模板的方法；`bootstrap/runtime.py`：给模板服务注入锚点加载函数 |

## 3. 发布：设备信息加锚点配置

新增纯函数模块 `src/smartaccess/runtime/application/device_publish.py`：

| 函数 | 行为 |
| --- | --- |
| `compute_anchors_revision(anchors)` | 对字典做规范化 JSON（键排序、`ensure_ascii=False`、无多余空白、UTF-8）后取 SHA-256，返回 `sha256:<hex>` |
| `build_device_sync_payload(profile, *, node_id, window_title, published_by)` | 返回 `device_id`、`node_id`、`name`、`window_title`、`published_by`、`anchors_revision`、`anchors`。其中 `anchors` 为 `profile.model_dump(mode="json")`，`name` 取 `profile.profile_id` |

`RuntimeFacade.sync_instrument_to_platform` 改为调用 `build_device_sync_payload`，其余流程（先保存设备、再同步、再传图片）不变。平台客户端的 `sync_device` 原样透传载荷，不需要改。

## 4. 消费校验闸与过期任务

`RemoteTaskWorker.handle_message` 在工作流契约校验通过之后、调用 `start_run` 之前，依次执行：

| 顺序 | 检查 | 不通过时 |
| --- | --- | --- |
| 1 | `workflow.migration_errors` 非空（站端契约会把无法迁移的旧步骤静默丢掉，这样的工作流不能带着残缺的步骤执行） | 回传 `run.rejected`，`error_type = WorkflowNotMigratable`，`issues` 为迁移错误列表，返回 `rejected` |
| 2 | 消息带 `expires_at` 且当前时间已超过 | 回传 `run.rejected`，`error_type = TaskExpired`，`reason = queued_timeout`，返回 `expired` |
| 3 | `facade.get_instrument(workflow.metadata.anchor_profile)` 为空 | 回传 `run.rejected`，`error_type = AnchorProfileMissing`，返回 `rejected` |
| 4 | `validate_workflow_against_anchors(workflow, profile)` 返回问题列表 | 回传 `run.rejected`，`error_type = WorkflowAnchorMismatch`，`issues` 为问题列表，返回 `rejected` |

四种情况都不调用 `start_run`。`expires_at` 缺失或无法解析时按不过期处理。拒绝事件的 `payload` 形状与现有的「执行端不匹配」拒绝一致：`error` 为中文说明，另带 `error_type`，第 1、4 种另带 `issues`。

## 5. 云端模板自动拉取

### 5.1 存储

拉取的云端模板存在 `workspace/templates_cloud/<template_id>/<template_version>/`，与站端自己的模板目录 `workspace/templates/` 分开，避免被 `load_all()` 当成本地模板：

| 文件 | 内容 |
| --- | --- |
| `workflow.yaml` | 平台返回的工作流，原样落盘 |
| `meta.json` | `platform_updated_at`、`pulled_at`、`pulled`、`ok`、`error`，以及可选的 `retry`（瞬时故障标记）、`anchor_profile`、`anchors_revision` |

### 5.2 记录

`TemplateRecord` 新增三个字段：

| 字段 | 说明 |
| --- | --- |
| `pulled` | 云端模板的内容是否已下载到本地 |
| `runnable` | 能否在站端运行 |
| `platform_updated_at` | 本地副本对应的平台更新时间 |

`load_all()` 给本地模板记录置 `runnable = True`。

### 5.3 刷新流程

`TemplateService.refresh_cloud_index()`：

1. 调平台列表接口；失败时置 `cloud_available = False` 并返回，不改动任何记录（现有行为）。
2. 对列表里的每个模板：更新索引记录（现有行为），然后执行「确保本地副本」。
3. 清理：来源为云端、且平台列表里已不存在的模板，删除其本地副本并移除记录；若本地模板目录存在同一标识的文件，恢复其本地记录。

「确保本地副本」：

1. 模板 ID 不是安全的目录名时跳过并记日志（不得含路径分隔符、不得为 `.` 或 `..`、不得含 `/\:*?"<>|`、长度不超过 128）。
2. 读 `meta.json`；若存在、没有 `retry` 标记且 `platform_updated_at` 等于列表项的 `updated_at`，把缓存的状态应用到记录后返回，不重复下载。
3. 调 `platform.fetch_template(template_id, template_version, source_device_id)`，取返回里的 `workflow`。
4. 依次校验：
   - 能被 `WorkflowContract` 解析，且没有迁移错误（`migration_errors` 为空；含无法迁移的旧步骤的工作流视为不合法，不写 `workflow.yaml`）；
   - `anchors_loader(workflow.metadata.anchor_profile)` 能取到本机锚点配置；
   - `validate_workflow_against_anchors` 无问题。
5. 工作流可解析时写 `workflow.yaml`；无论是否可运行都写 `meta.json`。
6. 更新记录：`pulled = True`、`runnable` 取校验结论、`error` 取第一条失败原因、`platform_updated_at`。
7. 过程中的任何异常（平台离线、模板不存在、磁盘错误）都只记录到 `error`，不向外抛。

瞬时故障不缓存：平台暂时不可用、模板已下线时不写缓存；本地写入失败时缓存记录带 `retry: true`。三者都在下一次刷新自动重试，即使平台不下发 `updated_at` 也是如此。内容不合法、与本机锚点不匹配的结论则缓存到平台更新该版本或本机锚点变化为止。`meta.json` 被改坏（含合法 JSON 但不是对象）时视作没有缓存。

写入采用先写临时文件再替换。

### 5.4 装配

`TemplateService` 构造函数新增可选参数 `anchors_loader: Callable[[str], AnchorsContract | None]`。装配运行时门面时传入锚点存储的读取函数；未提供时按取不到锚点配置处理。

## 6. 模板页「运行」

### 6.1 可运行的条件

| 来源 | 可运行条件 |
| --- | --- |
| 本地 / 本站发布 | `workspace/templates/` 下存在该版本的 `workflow.yaml` |
| 云端 | `pulled` 为真且 `runnable` 为真，且运行前按本机当前的锚点配置再校验一次通过 |

### 6.2 门面与视图模型

| 位置 | 新增 | 行为 |
| --- | --- | --- |
| `RuntimeFacade` | `load_runnable_template(template_id, template_version)` | 本地模板目录有则读本地，否则读云端副本；都没有或不可运行时抛出带中文说明的异常。云端副本在运行前按本机当前的锚点配置再校验一次（含迁移错误检查）：校验结论是刷新时算的，锚点配置此后可能已变化；不通过即抛出，并把结论回写到记录 |
| `TemplateViewModel` | `load_runnable_template`、`runtime_input_fields(workflow)`、`start_template_run(workflow, runtime_inputs)` | 运行时输入字段的计算复用运行监控页用的同一个函数；启动调用 `facade.start_run(workflow, background=True, runtime_inputs=..., trigger_source="local")` |

### 6.3 界面

- 模板页表格新增「运行」按钮，选中一条可运行的记录时可用。表格沿用现有各列，可运行状态与失败原因显示在现有的「状态」「错误」列。
- 点击「运行」：工作流含 `{input}` 时先弹现有的运行时输入对话框；确认后启动运行，并切换到运行监控页。
- 页面通过信号通知主窗口切换到运行监控页。人工确认栅栏由运行监控页的视图模型持有，行为不变。

## 7. 错误处理

| 场景 | 行为 |
| --- | --- |
| 消息过期 | 拒绝并回传，不执行 |
| 本机没有该锚点配置 | 拒绝并回传，不执行 |
| 工作流与本机锚点不匹配 | 拒绝并回传，带问题列表，不执行 |
| 下发的任务含无法迁移的旧步骤 | 拒绝并回传（`WorkflowNotMigratable`，带迁移错误列表），不执行 |
| 刷新时平台不可用 | 跳过本轮，不影响本地模板 |
| 下载的内容不是合法工作流 | 记录标「不可运行」，`error` 写明原因，不写 `workflow.yaml` |
| 下载的内容与本机锚点不匹配 | 写入 `workflow.yaml`，记录标「不可运行」，`error` 写明原因 |
| 模板 ID 不是安全的目录名 | 跳过并记日志 |
| 拉取过程中磁盘或网络异常 | 记录 `error`，不向外抛 |
| 模板内容写入本地失败 | 记录 `error`，缓存带 `retry` 标记，下一次刷新自动重试 |
| 「运行」时模板不可运行，或运行前按当前锚点再校验不通过 | 弹窗说明原因，不启动；再校验的结论回写到记录 |

## 8. 测试

自动化测试只覆盖核心链路。

`tests/integration/test_device_publish.py`（新增）：

- 载荷包含 `anchors` 与 `anchors_revision`，`anchors` 与锚点配置的导出一致。
- 版本号与键序无关；内容变化时版本号变化。

`tests/integration/test_remote_task_worker.py`（扩展）：

- 锚点配置缺失：被拒、不启动运行、回传事件带 `AnchorProfileMissing`。
- 工作流引用不存在的锚点：被拒、不启动运行、回传事件带问题列表。
- 消息已过期：被拒、不启动运行。
- 无过期字段或过期时间在未来：正常启动（现有用例保持通过）。
- 工作流含无法迁移的旧步骤：被拒、不启动运行、回传事件带 `WorkflowNotMigratable` 与迁移错误列表。

`tests/integration/test_template_cloud_pull.py`（新增）：

- 首次刷新下载内容并写入云端副本目录。
- 平台更新时间未变时不重复下载；变化后重新下载。
- 锚点校验失败：标不可运行并带原因。
- 内容不是合法工作流（含迁移错误）：标不可运行，不写 `workflow.yaml`。
- 平台不可用：不改动本地记录。
- 平台删除模板后：本地副本被清理。
- 模板 ID 含非法字符：跳过。
- 拉取失败、写入失败不缓存：恢复后下一次刷新自动重试。
- `meta.json` 被改坏成非对象、锚点读取函数抛错：不影响服务启动。
- 运行前按当前锚点再校验：锚点变化后不刷新直接运行会抛出，结论回写记录。

`sync_device` 透传锚点字段由 `test_device_publish.py::test_facade_publish_sends_anchors` 经真实门面覆盖，不另扩展 `test_speclabos_platform_client.py`。

## 9. 兼容、版本与文档

- 发布载荷只增字段，旧版平台忽略新字段。
- `expires_at` 为可选字段，旧版平台不发时站端行为不变。
- 云端模板副本与本地模板分目录存放，`load_all()` 不受影响。
- 功能分支上不改版本号，合入 `develop` 时再升；`CHANGELOG.zh-CN.md` 写「未发布」条目；`README.md` 补充「发布带锚点配置」与「云端模板拉取与运行」的说明。

## 10. 不在本次范围

- 风险级校验（`develop` 上没有风险级概念）。
- 事件上传失败重试与补传。
- 在站端编辑云端模板（只能运行；需要修改时在平台画布上改）。
