# SmartAccess 站端：发布锚点配置 · 云端模板拉取与运行 · 下发校验闸 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 SmartAccess 站端配合 SpecLabOS 的画布编排：发布设备时带上锚点配置；消费云端下发的任务前先按本机锚点校验并丢弃过期任务；自动拉取云端创建的模板并可在站端直接运行。

**Architecture:** 新增一个纯函数模块生成发布载荷；远程任务消费在启动运行前加三步检查，拒绝都回传 `run.rejected`；模板服务在刷新云端索引时把新增或有更新的模板下载到独立目录 `workspace/templates_cloud/`，按本机锚点校验并把结论记在旁边的 `meta.json`；模板页新增「运行」，复用运行监控页的运行时输入对话框与人工确认栅栏。

**Tech Stack:** Python 3.12 + PyQt6 + pydantic v2；pytest（Qt 用 offscreen）。

**Spec:** `docs/superpowers/specs/2026-12-07-smartaccess-canvas-workflow-design.md`（跨仓库契约以 SpecLabOS 仓库 `docs/superpowers/specs/2026-12-07-smartaccess-canvas-workflow-design.md` §5 为准）

## Global Constraints

- 分支：在仓库根目录执行 `git checkout develop` 后新建 `feature/workflow-orchestration`，所有提交都落在这个分支上。**基线是 `develop`（v1.3.1），不是 `edge-rsi`**。
- Python 环境：用仓库内的 `.venv`（`.venv/Scripts/python.exe`），不要新建 conda 环境。
- 遵循 PEP8：函数写中文 docstring，带 `Args:` / `Returns:`；类里未用到 `self` 的方法用 `@staticmethod`；方法顺序为 `__init__`、魔术方法、`@staticmethod`、`@classmethod`、public、`_private`；全局常量全大写。
- 提交消息用中文「标题 + 要点列表」，不加任何共同编辑署名。
- 发布载荷只增字段（`anchors_revision`、`anchors`），原有五个字段的值不变。
- `run.requested` 消息里的 `expires_at` 是可选字段：缺失或无法解析时按不过期处理；没有时区的时间按 UTC。
- 云端模板副本只放在 `workspace/templates_cloud/`，不得写进 `workspace/templates/`。
- 拉取过程中的任何异常都只记录到模板记录的 `error`，不向外抛。
- 功能分支上不改版本号；CHANGELOG 写「未发布」条目。
- 只给核心链路写自动化测试。

## Review Focus

1. 设备同步载荷只多两个字段，原有五个字段的值必须与改动前完全一致，旧版平台才能照常处理。测试在任务 2。
2. `expires_at` 没有时区或是无法解析的字符串时，不能把合法任务误判为过期。测试在任务 3。
3. 云端模板与本地模板同 ID 同版本时，「运行」应跑本地那份。测试在任务 4。
4. 平台列表项没有 `updated_at` 时，不能每次刷新都重复下载。测试在任务 4。
5. 云端模板因锚点不匹配被判不可运行后，站端重新校准并发布了锚点，它应自动恢复为可运行，且不需要重新下载。测试在任务 4。

---

### Task 1: 建分支并提交设计与计划文档

**Files:**
- 提交：`docs/superpowers/specs/2026-12-07-smartaccess-canvas-workflow-design.md` 与本计划文件

**Interfaces:**
- Consumes: 无
- Produces: 分支 `feature/workflow-orchestration`（基于 `develop`）

- [x] **Step 1: 确认工作区可以切分支**

在仓库根目录执行：

```bash
cd /e/github_project/SmartAccess && git status --short
```

预期：只有未跟踪文件（`??` 开头），没有已修改的已跟踪文件。未跟踪文件（`.env`、`workspace/`、`.venv`、`uv.lock` 等）切分支时会原样保留。如果 SmartAccess 桌面端正在从这个目录运行，先从托盘退出再继续，避免运行中的进程读到另一个分支的代码。

- [x] **Step 2: 建分支并提交文档**

```bash
cd /e/github_project/SmartAccess
git checkout develop
git checkout -b feature/workflow-orchestration
git add docs/superpowers/specs/2026-12-07-smartaccess-canvas-workflow-design.md docs/superpowers/plans/2026-12-07-smartaccess-canvas-workflow.md
git commit -m "文档：站端配合画布编排的设计 spec 与实施计划" -m "- 新增设计 spec：发布锚点配置、下发校验闸、云端模板拉取与运行
- 新增实施计划"
```

- [x] **Step 3: 确认基线测试通过**

```bash
cd /e/github_project/SmartAccess && .venv/Scripts/python.exe -m pytest tests/integration/test_remote_task_worker.py tests/integration/test_speclabos_platform_client.py tests/integration/test_services.py -q -p no:cacheprovider
```

预期：全部 PASS。这三个文件是本计划要改动或依赖的测试基线。

---

### Task 2: 发布时带上锚点配置

**Files:**
- Create: `src/smartaccess/runtime/application/device_publish.py`
- Modify: `src/smartaccess/runtime/application/facade.py`（`sync_instrument_to_platform`）
- Test: `tests/integration/test_device_publish.py`

**Interfaces:**
- Consumes: `smartaccess.shared.contracts.AnchorsContract`
- Produces（任务 4 使用 `compute_anchors_revision`）:
  - `compute_anchors_revision(anchors: dict) -> str`：规范化 JSON（键排序、`ensure_ascii=False`、无多余空白、UTF-8）的 SHA-256，格式 `sha256:<hex>`
  - `build_device_sync_payload(profile: AnchorsContract, *, node_id: str, window_title: str, published_by: str) -> dict`：返回 `device_id`、`node_id`、`name`、`window_title`、`published_by`、`anchors_revision`、`anchors`

- [x] **Step 1: 写失败的测试**

创建 `tests/integration/test_device_publish.py`：

```python
"""设备发布载荷测试：设备信息加锚点配置。"""

from pathlib import Path

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.application.device_publish import (
    build_device_sync_payload,
    compute_anchors_revision,
)
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import AnchorsContract


def _profile(device_id: str = "dev-1") -> AnchorsContract:
    """构造一台带两个锚点的设备配置。

    Args:
        device_id: 设备 ID。

    Returns:
        锚点配置契约。
    """
    return AnchorsContract.model_validate(
        {
            "profile_id": device_id,
            "window_signature": {"title_contains": "电阻仪"},
            "anchors": [
                {
                    "id": anchor_id,
                    "action_region": {
                        "pixel": {"x": 10, "y": 10, "width": 80, "height": 32},
                        "normalized": {
                            "x": 0.01,
                            "y": 0.01,
                            "width": 0.08,
                            "height": 0.03,
                        },
                    },
                }
                for anchor_id in ("开始按钮", "样品编号")
            ],
        }
    )


def test_sync_payload_carries_anchors_and_revision() -> None:
    """发布载荷包含设备信息、锚点配置全量与锚点版本号。"""
    payload = build_device_sync_payload(
        _profile(),
        node_id="pc-workstation",
        window_title="电阻仪",
        published_by="xiaoxu",
    )

    assert payload["device_id"] == "dev-1"
    assert payload["node_id"] == "pc-workstation"
    assert payload["name"] == "dev-1"
    assert payload["window_title"] == "电阻仪"
    assert payload["published_by"] == "xiaoxu"
    assert payload["anchors_revision"].startswith("sha256:")
    assert len(payload["anchors_revision"]) == len("sha256:") + 64
    assert payload["anchors"]["profile_id"] == "dev-1"
    assert [item["id"] for item in payload["anchors"]["anchors"]] == [
        "开始按钮",
        "样品编号",
    ]
    assert payload["anchors"] == _profile().model_dump(mode="json")


def test_revision_ignores_key_order_and_changes_with_content() -> None:
    """版本号与键序无关；内容变化时版本号变化。"""
    first = compute_anchors_revision({"b": 1, "a": {"y": [1, 2], "x": "值"}})
    reordered = compute_anchors_revision({"a": {"x": "值", "y": [1, 2]}, "b": 1})
    changed = compute_anchors_revision({"b": 2, "a": {"y": [1, 2], "x": "值"}})

    assert first == reordered
    assert first != changed


def test_facade_publish_sends_anchors(tmp_path: Path) -> None:
    """门面的发布把锚点配置与版本号发给平台，原有五个字段不变。"""
    settings = AppSettings(workspace_dir=tmp_path)
    settings.device_id = "pc-workstation"
    settings.platform_provider = "stub"
    facade = build_runtime_facade(settings)
    facade.save_instrument(_profile())

    facade.sync_instrument_to_platform("dev-1", "电阻仪")

    platform = facade.providers()["platform"]
    payloads = [
        payload for kind, payload in platform.uploads if kind == "sync_device"
    ]
    assert len(payloads) == 1
    sent = payloads[0]
    assert sent["device_id"] == "dev-1"
    assert sent["node_id"] == "pc-workstation"
    assert sent["name"] == "dev-1"
    assert sent["window_title"] == "电阻仪"
    assert sent["published_by"] == "smartaccess"
    assert sent["anchors_revision"].startswith("sha256:")
    assert sent["anchors"]["profile_id"] == "dev-1"
```

- [x] **Step 2: 运行测试，确认失败**

```bash
cd /e/github_project/SmartAccess && .venv/Scripts/python.exe -m pytest tests/integration/test_device_publish.py -q -p no:cacheprovider
```

预期：收集阶段报 `ModuleNotFoundError: No module named 'smartaccess.runtime.application.device_publish'`。

- [x] **Step 3: 新建发布载荷模块**

创建 `src/smartaccess/runtime/application/device_publish.py`：

```python
"""设备发布载荷：设备信息加锚点配置。"""

from __future__ import annotations

import hashlib
import json

from smartaccess.shared.contracts import AnchorsContract


def compute_anchors_revision(anchors: dict) -> str:
    """计算锚点配置的版本号。

    Args:
        anchors: 锚点配置的 JSON 导出结果。

    Returns:
        规范化 JSON 的 SHA-256，格式为 ``sha256:<hex>``。
    """
    canonical = json.dumps(
        anchors,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def build_device_sync_payload(
    profile: AnchorsContract,
    *,
    node_id: str,
    window_title: str,
    published_by: str,
) -> dict:
    """构造设备发布到 SpecLabOS 的请求体。

    Args:
        profile: 设备锚点配置。
        node_id: 当前执行端 ID。
        window_title: 绑定的窗口标题。
        published_by: 发布人。

    Returns:
        含设备信息、锚点配置全量与锚点版本号的请求体。
    """
    anchors = profile.model_dump(mode="json")
    return {
        "device_id": profile.profile_id,
        "node_id": node_id,
        "name": profile.profile_id,
        "window_title": window_title,
        "published_by": published_by,
        "anchors_revision": compute_anchors_revision(anchors),
        "anchors": anchors,
    }
```

- [x] **Step 4: 门面的发布改调新模块**

在 `src/smartaccess/runtime/application/facade.py` 的导入区，`from smartaccess.runtime.application.ports import ...` 之前按字母序加一行：

```python
from smartaccess.runtime.application.device_publish import build_device_sync_payload
```

把 `sync_instrument_to_platform` 里从 `if self._anchors.get_profile(device_id) is None:` 到 `self._platform.sync_device({...})` 调用结束的这一段替换为：

```python
        profile = self._anchors.get_profile(device_id)
        if profile is None:
            raise RuntimeError("请先保存设备，再同步到平台。")
        self._platform.sync_device(
            build_device_sync_payload(
                profile,
                node_id=node_id,
                window_title=window_title,
                published_by=(self._settings.speclabos_username or "").strip()
                or "smartaccess",
            )
        )
```

方法其余部分（保存并上传设备图片）不动。

- [x] **Step 5: 运行测试，确认通过**

```bash
cd /e/github_project/SmartAccess && .venv/Scripts/python.exe -m pytest tests/integration/test_device_publish.py -q -p no:cacheprovider
```

预期：3 个用例全部 PASS。

- [x] **Step 6: 提交**

```bash
cd /e/github_project/SmartAccess && git add src/smartaccess/runtime/application/device_publish.py src/smartaccess/runtime/application/facade.py tests/integration/test_device_publish.py
git commit -m "设备发布带上锚点配置" -m "- 新增 device_publish：生成设备信息加锚点配置的发布载荷，并计算锚点版本号
- 设备接入页发布时一并发送 anchors 与 anchors_revision，原有字段不变"
```

---

### Task 3: 消费校验闸与过期任务

**Files:**
- Modify: `src/smartaccess/runtime/application/remote_task_worker.py`（导入区、`handle_message`，新增 `_reject` 与 `_expiry_error`）
- Test: `tests/integration/test_remote_task_worker.py`（`FakeFacade` 加 `get_instrument`，新增四个用例）

**Interfaces:**
- Consumes: `facade.get_instrument(device_id) -> AnchorsContract | None`（develop 已有）；`smartaccess.shared.contracts.validate_workflow_against_anchors(workflow, anchors) -> list[str]`（develop 已有）
- Produces:
  - `RemoteTaskWorker.handle_message` 的返回值多一种 `"expired"`；拒绝事件的 `payload` 带 `error_type`，取值 `WorkflowNotMigratable`、`TaskExpired`、`AnchorProfileMissing`、`WorkflowAnchorMismatch`，迁移错误与锚点不匹配时另带 `issues` 列表

- [x] **Step 1: 给现有测试的假门面补上锚点配置，并写失败的新用例**

把 `tests/integration/test_remote_task_worker.py` 的文件开头——模块 docstring 与下面两行 import，直到 `from smartaccess.runtime.application.remote_task_worker import RemoteTaskWorker` 这一行（含）——替换为：

```python
"""SmartAccess 远程任务 worker 测试。"""

from datetime import datetime, timedelta, timezone

from smartaccess.shared.contracts import AnchorsContract
from smartaccess.shared.events.runtime import RuntimeEventName
from smartaccess.runtime.application.remote_task_worker import RemoteTaskWorker


def _profile(profile_id: str, *anchor_ids: str) -> AnchorsContract:
    """构造一台设备的锚点配置。

    Args:
        profile_id: 设备 ID。
        *anchor_ids: 设备上的锚点 ID。

    Returns:
        锚点配置契约。
    """
    return AnchorsContract.model_validate(
        {
            "profile_id": profile_id,
            "window_signature": {"title_contains": "测试"},
            "anchors": [
                {
                    "id": anchor_id,
                    "action_region": {
                        "pixel": {"x": 10, "y": 10, "width": 80, "height": 32},
                        "normalized": {
                            "x": 0.01,
                            "y": 0.01,
                            "width": 0.08,
                            "height": 0.03,
                        },
                    },
                }
                for anchor_id in anchor_ids
            ],
        }
    )
```

把文件里的 `FakeFacade` 类替换为：

```python
class FakeFacade:
    """测试 RuntimeFacade。"""

    def __init__(self, profiles: dict[str, AnchorsContract] | None = None) -> None:
        """初始化门面。

        Args:
            profiles: 本机的锚点配置，键为设备 ID；为空时默认有 weixin 一台设备。
        """
        self.started = []
        self._subscriber = None
        self._profiles = (
            profiles if profiles is not None else {"weixin": _profile("weixin", "open", "status")}
        )

    def get_instrument(self, device_id):
        """返回本机的锚点配置，不存在时返回 None。"""
        return self._profiles.get(device_id)

    def start_run(self, workflow, *, background: bool = True, trigger_source: str = "local"):
        """记录启动运行请求。"""
        self.started.append((workflow, background, trigger_source))
        return type("Session", (), {"session_id": "run_local_1"})()

    def subscribe(self, callback):
        """记录事件订阅。"""
        self._subscriber = callback
        return lambda: None
```

另外，把既有用例 `test_event_subscription_forwards_step_events` 里步骤 `{"id": "observe", "anchor_id": "status", "action": "observe"}` 的动作改为 `"ocr"`：`observe` 是旧版动作，契约会把它记为迁移错误，迁移错误闸会拒绝该工作流；这个用例验证的是事件转发，与该动作无关。

在文件末尾追加：

```python
def _click_workflow(anchor_id: str = "open", anchor_profile: str = "weixin") -> dict:
    """构造一条只有一个单击步骤的工作流消息体。

    Args:
        anchor_id: 单击的锚点 ID。
        anchor_profile: 工作流绑定的设备 ID。

    Returns:
        工作流字典。
    """
    return {
        "metadata": {"workflow_id": "wf_weixin", "anchor_profile": anchor_profile},
        "steps": [{"id": "open", "anchor_id": anchor_id, "action": "click"}],
    }


def test_worker_rejects_when_anchor_profile_missing() -> None:
    """本机没有工作流绑定的锚点配置时拒绝，且不启动运行。"""
    facade = FakeFacade(profiles={})
    uploader = FakeUploader()
    worker = RemoteTaskWorker(device_id="weixin", facade=facade, uploader=uploader)

    result = worker.handle_message(
        {
            "run_id": "sa_run_4",
            "smartaccess_node_id": "weixin",
            "workflow": _click_workflow(),
        }
    )

    assert result == "rejected"
    assert not facade.started
    assert uploader.events[0]["status"] == "rejected"
    assert uploader.events[0]["payload"]["error_type"] == "AnchorProfileMissing"
    assert "weixin" in uploader.events[0]["payload"]["error"]


def test_worker_rejects_workflow_with_unknown_anchor() -> None:
    """工作流引用了本机不存在的锚点时拒绝，并带回问题列表。"""
    facade = FakeFacade()
    uploader = FakeUploader()
    worker = RemoteTaskWorker(device_id="weixin", facade=facade, uploader=uploader)

    result = worker.handle_message(
        {
            "run_id": "sa_run_5",
            "smartaccess_node_id": "weixin",
            "workflow": _click_workflow(anchor_id="nope"),
        }
    )

    assert result == "rejected"
    assert not facade.started
    payload = uploader.events[0]["payload"]
    assert payload["error_type"] == "WorkflowAnchorMismatch"
    assert payload["issues"] == ["step open: unknown anchor_id 'nope'"]


def test_worker_rejects_expired_message() -> None:
    """消息过期后拒绝，不启动运行。"""
    facade = FakeFacade()
    uploader = FakeUploader()
    worker = RemoteTaskWorker(device_id="weixin", facade=facade, uploader=uploader)
    expired = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()

    result = worker.handle_message(
        {
            "run_id": "sa_run_6",
            "smartaccess_node_id": "weixin",
            "workflow": _click_workflow(),
            "expires_at": expired,
        }
    )

    assert result == "expired"
    assert not facade.started
    payload = uploader.events[0]["payload"]
    assert payload["error_type"] == "TaskExpired"
    assert payload["reason"] == "queued_timeout"
    assert "未执行" in payload["error"]


def test_worker_accepts_message_with_usable_expiry() -> None:
    """过期时间在未来、没有时区或无法解析时都按不过期处理，正常启动。"""
    future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    naive = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(tzinfo=None).isoformat()
    for expires_at in (future, naive, "not-a-timestamp", None):
        facade = FakeFacade()
        uploader = FakeUploader()
        worker = RemoteTaskWorker(device_id="weixin", facade=facade, uploader=uploader)
        payload = {
            "run_id": "sa_run_7",
            "smartaccess_node_id": "weixin",
            "workflow": _click_workflow(),
        }
        if expires_at is not None:
            payload["expires_at"] = expires_at

        assert worker.handle_message(payload) == "accepted"
        assert len(facade.started) == 1
        assert uploader.events[0]["status"] == "accepted"


def test_worker_rejects_workflow_with_migration_errors() -> None:
    """含无法迁移的旧步骤的工作流被拒绝：契约会静默丢掉这些步骤，不能带着残缺步骤执行。"""
    facade = FakeFacade()
    uploader = FakeUploader()
    worker = RemoteTaskWorker(device_id="weixin", facade=facade, uploader=uploader)
    workflow = _click_workflow()
    workflow["steps"].append({"id": "legacy", "anchor_id": "open", "action": "explode"})

    result = worker.handle_message(
        {
            "run_id": "sa_run_8",
            "smartaccess_node_id": "weixin",
            "workflow": workflow,
        }
    )

    assert result == "rejected"
    assert not facade.started
    payload = uploader.events[0]["payload"]
    assert payload["error_type"] == "WorkflowNotMigratable"
    assert len(payload["issues"]) == 1
    assert "explode" in payload["issues"][0]
```

- [x] **Step 2: 运行测试，确认新用例失败、原用例通过**

```bash
cd /e/github_project/SmartAccess && .venv/Scripts/python.exe -m pytest tests/integration/test_remote_task_worker.py -q -p no:cacheprovider
```

预期：三个拒绝用例 FAIL（返回了 `accepted`），`test_worker_accepts_message_with_usable_expiry` 与原有四个用例 PASS。

- [x] **Step 3: 给远程任务消费加校验闸**

在 `src/smartaccess/runtime/application/remote_task_worker.py` 的导入区做两处修改：`import logging` 之前加一行，`from smartaccess.shared.contracts.workflow import WorkflowContract` 之前加一行：

```python
from datetime import datetime, timezone
```

```python
from smartaccess.shared.contracts import validate_workflow_against_anchors
```

把 `handle_message` 整个方法替换为：

```python
    def handle_message(self, payload: dict[str, Any]) -> str:
        """处理一条远程运行消息。

        依次校验执行端、工作流契约（含无法迁移的步骤）、消息有效期与本机锚点配置，
        全部通过才启动运行；任一不通过都回传拒绝事件，不产生真实执行。

        Args:
            payload: RabbitMQ 消息体。

        Returns:
            处理结果状态：accepted、rejected 或 expired。
        """
        run_id = str(payload.get("run_id") or "")
        smartaccess_node_id = str(payload.get("smartaccess_node_id") or "")
        if smartaccess_node_id != self._device_id:
            return self._reject(
                run_id,
                (
                    "SmartAccess 执行端不匹配: "
                    f"expected={self._device_id}, actual={smartaccess_node_id}"
                ),
            )
        try:
            workflow = WorkflowContract.model_validate(
                self._normalize_workflow_payload(payload.get("workflow") or {})
            )
        except Exception as exc:  # noqa: BLE001
            return self._reject(
                run_id, str(exc), {"error_type": exc.__class__.__name__}
            )
        if workflow.migration_errors:
            # 契约会把无法迁移的旧步骤静默丢掉，这样的工作流不能带着残缺的步骤执行。
            return self._reject(
                run_id,
                "工作流含无法迁移的步骤，未执行",
                {
                    "error_type": "WorkflowNotMigratable",
                    "issues": [
                        f"步骤 {item.id}（{item.action}）：{item.reason}"
                        for item in workflow.migration_errors
                    ],
                },
            )
        expired = self._expiry_error(payload)
        if expired is not None:
            return self._reject(
                run_id,
                expired,
                {"error_type": "TaskExpired", "reason": "queued_timeout"},
                result="expired",
            )
        profile = self._facade.get_instrument(workflow.metadata.anchor_profile)
        if profile is None:
            return self._reject(
                run_id,
                f"本机不存在锚点配置：{workflow.metadata.anchor_profile}",
                {"error_type": "AnchorProfileMissing"},
            )
        issues = validate_workflow_against_anchors(workflow, profile)
        if issues:
            return self._reject(
                run_id,
                "工作流与本机锚点配置不匹配，未执行",
                {"error_type": "WorkflowAnchorMismatch", "issues": issues},
            )
        try:
            session = self._facade.start_run(
                workflow,
                background=True,
                trigger_source="remote",
            )
        except Exception as exc:  # noqa: BLE001 - 远程任务启动异常必须回传平台
            return self._reject(
                run_id,
                str(exc),
                {
                    "error_type": exc.__class__.__name__,
                    "workflow_id": workflow.metadata.workflow_id,
                },
            )
        self._run_map[session.session_id] = run_id
        self._step_index_map[run_id] = {
            step.id: idx for idx, step in enumerate(workflow.steps)
        }
        ACTIVE_RUN_CONTEXT.begin(run_id)
        self._uploader.upload_event(
            run_id,
            "run.accepted",
            "accepted",
            {
                "local_session_id": session.session_id,
                "workflow_id": workflow.metadata.workflow_id,
            },
        )
        return "accepted"
```

在类的最后（`_on_runtime_event` 之后）追加两个私有方法：

```python
    def _reject(
        self,
        run_id: str,
        error: str,
        extra: dict[str, Any] | None = None,
        *,
        result: str = "rejected",
    ) -> str:
        """回传拒绝事件并返回处理结果。

        Args:
            run_id: 平台运行 ID。
            error: 错误说明。
            extra: 附加到事件载荷的字段，如 error_type、issues。
            result: 处理结果状态。

        Returns:
            处理结果状态。
        """
        self._uploader.upload_event(
            run_id,
            "run.rejected",
            "rejected",
            {"error": error, **(extra or {})},
        )
        self._logger.info("[远程任务] 任务被拒绝 | run_id=%s %s", run_id, error)
        return result

    @staticmethod
    def _expiry_error(payload: dict[str, Any]) -> str | None:
        """判断消息是否已过期。

        Args:
            payload: RabbitMQ 消息体。

        Returns:
            已过期时返回说明文本；未过期、没有过期时间或无法解析时返回 None。
        """
        raw = payload.get("expires_at")
        if not raw:
            return None
        try:
            expires_at = datetime.fromisoformat(str(raw))
        except ValueError:
            return None
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires_at:
            return "任务已过期（排队超时），未执行"
        return None
```

- [x] **Step 4: 运行测试，确认通过**

```bash
cd /e/github_project/SmartAccess && .venv/Scripts/python.exe -m pytest tests/integration/test_remote_task_worker.py -q -p no:cacheprovider
```

预期：全部 PASS。

- [x] **Step 5: 提交**

```bash
cd /e/github_project/SmartAccess && git add src/smartaccess/runtime/application/remote_task_worker.py tests/integration/test_remote_task_worker.py
git commit -m "远程任务消费加校验闸与过期检查" -m "- 启动运行前依次检查消息有效期、本机锚点配置是否存在、工作流是否通过本机锚点校验
- 不通过时回传 run.rejected 并带 error_type 与问题列表，不启动运行
- 平台下发的 expires_at 缺失或无法解析时按不过期处理"
```

---

---

### Task 4: 云端模板自动拉取

**Files:**
- Modify: `src/smartaccess/runtime/application/template_service.py`（导入区、`TemplateRecord`、`__init__`、`load_all`、`refresh_cloud_index`、`delete_version`，新增 `load_runnable` 与若干私有方法）
- Modify: `src/smartaccess/bootstrap/runtime.py`（构造 `TemplateService` 时传入 `anchors_loader`）
- Test: `tests/integration/test_template_cloud_pull.py`

**Interfaces:**
- Consumes: 任务 2 的 `compute_anchors_revision`；`smartaccess.shared.contracts.validate_workflow_against_anchors`；平台客户端的 `list_templates` 与 `fetch_template`（develop 已有）
- Produces（任务 5 使用）:
  - `TemplateRecord` 新增字段：`pulled: bool`、`runnable: bool`、`platform_updated_at: str`
  - `TemplateService(..., anchors_loader: Callable[[str], AnchorsContract | None] | None = None)`
  - `TemplateService.load_runnable(template_id: str, template_version: str) -> WorkflowContract`；不可运行时抛 `RuntimeError`，说明为中文
  - 云端副本位置：`workspace/templates_cloud/<template_id>/<template_version>/{workflow.yaml, meta.json}`；`meta.json` 含 `platform_updated_at`、`pulled_at`、`pulled`、`ok`、`error`、`anchor_profile`、`anchors_revision`

- [x] **Step 1: 写失败的测试**

创建 `tests/integration/test_template_cloud_pull.py`：

```python
"""云端模板自动拉取测试。"""

import json
from pathlib import Path

import pytest

from smartaccess.runtime.application.template_service import TemplateService
from smartaccess.shared.contracts import AnchorsContract, WorkflowContract
from smartaccess.shared.contracts.io import dump_yaml_contract
from smartaccess.shared.events import EventBus

COPY_VERSION_DIR = Path("templates_cloud") / "tpl_web" / "1.0.0"


def _profile(profile_id: str, *anchor_ids: str) -> AnchorsContract:
    """构造一台设备的锚点配置。

    Args:
        profile_id: 设备 ID。
        *anchor_ids: 设备上的锚点 ID。

    Returns:
        锚点配置契约。
    """
    return AnchorsContract.model_validate(
        {
            "profile_id": profile_id,
            "window_signature": {"title_contains": "测试"},
            "anchors": [
                {
                    "id": anchor_id,
                    "action_region": {
                        "pixel": {"x": 10, "y": 10, "width": 80, "height": 32},
                        "normalized": {
                            "x": 0.01,
                            "y": 0.01,
                            "width": 0.08,
                            "height": 0.03,
                        },
                    },
                }
                for anchor_id in anchor_ids
            ],
        }
    )


def _cloud_workflow(anchor_id: str = "开始按钮") -> dict:
    """构造一条云端创建的模板工作流。

    Args:
        anchor_id: 单击步骤引用的锚点 ID。

    Returns:
        工作流字典。
    """
    return {
        "metadata": {
            "workflow_id": "wf_web",
            "anchor_profile": "dev-1",
            "author": "xiaoxu",
            "lifecycle_state": "Published",
            "template_id": "tpl_web",
            "template_version": "1.0.0",
        },
        "steps": [{"id": "step_1", "anchor_id": anchor_id, "action": "click"}],
    }


class FakeCloudPlatform:
    """返回固定云端模板列表与内容的测试平台。"""

    def __init__(
        self,
        templates: dict[tuple[str, str], dict],
        *,
        offline: bool = False,
    ) -> None:
        """初始化平台。

        Args:
            templates: 键为（模板 ID, 版本），值为含 workflow 与可选 updated_at 的字典。
            offline: 是否模拟平台离线。
        """
        self.templates = templates
        self.offline = offline
        self.fetch_error = ""
        self.fetched: list[tuple[str, str]] = []

    def list_templates(
        self,
        *,
        device_id: str | None = None,
        source_device_id: str | None = None,
    ) -> list[dict]:
        """返回模板列表；离线时抛错。"""
        if self.offline:
            raise RuntimeError("平台离线")
        items = []
        for (template_id, template_version), item in self.templates.items():
            metadata = item["workflow"]["metadata"]
            entry = {
                "template_id": template_id,
                "template_version": template_version,
                "workflow_id": metadata["workflow_id"],
                "anchor_profile": metadata["anchor_profile"],
            }
            if item.get("updated_at"):
                entry["updated_at"] = item["updated_at"]
            items.append(entry)
        return items

    def fetch_template(
        self,
        template_id: str,
        template_version: str,
        source_device_id: str | None = None,
    ) -> dict:
        """返回模板详情并记录拉取；离线或设置了 fetch_error 时抛错。"""
        if self.offline:
            raise RuntimeError("平台离线")
        if self.fetch_error:
            raise RuntimeError(self.fetch_error)
        self.fetched.append((template_id, template_version))
        return {
            "template_id": template_id,
            "template_version": template_version,
            "workflow": self.templates[(template_id, template_version)]["workflow"],
        }


def _build_service(
    tmp_path: Path,
    platform: FakeCloudPlatform,
    profiles: dict[str, AnchorsContract] | None,
) -> TemplateService:
    """用给定的平台与本机锚点配置构造模板服务。

    Args:
        tmp_path: 测试工作区。
        platform: 测试平台。
        profiles: 本机锚点配置，键为设备 ID；构造后会按调用时的内容读取。

    Returns:
        模板服务。
    """
    return TemplateService(
        platform=platform,
        workspace_dir=tmp_path,
        event_bus=EventBus(),
        source_device_id="pc-1",
        anchors_loader=(profiles or {}).get,
    )


def _record(service: TemplateService, template_id: str = "tpl_web"):
    """取指定模板最新版本的记录。

    Args:
        service: 模板服务。
        template_id: 模板 ID。

    Returns:
        模板记录。
    """
    return next(
        item
        for item in service.list_all()
        if item.identity.template_id == template_id
    )


def _write_local_template(tmp_path: Path, template_id: str) -> None:
    """在本地模板目录放一条站端发布的模板。

    Args:
        tmp_path: 测试工作区。
        template_id: 模板 ID。
    """
    source = _cloud_workflow()
    workflow = WorkflowContract.model_validate(
        {
            **source,
            "metadata": {
                **source["metadata"],
                "workflow_id": f"wf_{template_id}",
                "template_id": template_id,
            },
        }
    )
    dump_yaml_contract(
        workflow,
        tmp_path / "templates" / template_id / "1.0.0" / "workflow.yaml",
    )


def test_pulls_new_cloud_template_and_marks_runnable(tmp_path: Path) -> None:
    """首次刷新下载云端模板内容，锚点校验通过后标记为可运行。"""
    platform = FakeCloudPlatform(
        {
            ("tpl_web", "1.0.0"): {
                "updated_at": "2026-12-07T00:00:00+00:00",
                "workflow": _cloud_workflow(),
            }
        }
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    record = _record(service)
    assert record.source == "cloud"
    assert record.pulled is True
    assert record.runnable is True
    assert record.error == ""
    assert record.platform_updated_at == "2026-12-07T00:00:00+00:00"
    assert (tmp_path / COPY_VERSION_DIR / "workflow.yaml").exists()
    meta = json.loads(
        (tmp_path / COPY_VERSION_DIR / "meta.json").read_text(encoding="utf-8")
    )
    assert meta["ok"] is True
    assert meta["pulled"] is True
    assert meta["anchor_profile"] == "dev-1"
    assert not (tmp_path / "templates" / "tpl_web").exists()


def test_does_not_redownload_when_platform_update_time_unchanged(
    tmp_path: Path,
) -> None:
    """平台没有给出更新时间时，重复刷新不重复下载。"""
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    service.refresh_cloud_index()
    service.refresh_cloud_index()

    assert platform.fetched == [("tpl_web", "1.0.0")]
    assert _record(service).runnable is True


def test_redownloads_when_platform_update_time_changes(tmp_path: Path) -> None:
    """平台更新时间变化后重新下载。"""
    item = {"updated_at": "t1", "workflow": _cloud_workflow()}
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): item})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    item["updated_at"] = "t2"
    service.refresh_cloud_index()

    assert platform.fetched == [("tpl_web", "1.0.0"), ("tpl_web", "1.0.0")]
    assert _record(service).platform_updated_at == "t2"


def test_marks_not_runnable_when_anchors_mismatch(tmp_path: Path) -> None:
    """工作流引用的锚点本机没有时保留内容，但标记不可运行。"""
    platform = FakeCloudPlatform(
        {("tpl_web", "1.0.0"): {"workflow": _cloud_workflow(anchor_id="不存在的锚点")}}
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    record = _record(service)
    assert record.pulled is True
    assert record.runnable is False
    assert "不匹配" in record.error
    assert (tmp_path / COPY_VERSION_DIR / "workflow.yaml").exists()


def test_marks_not_runnable_when_workflow_invalid(tmp_path: Path) -> None:
    """内容不是合法工作流时不写入文件，只记录原因。"""
    broken = _cloud_workflow()
    broken["steps"][0]["action"] = "explode"
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": broken}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    record = _record(service)
    assert record.pulled is False
    assert record.runnable is False
    assert "不是合法工作流" in record.error
    assert not (tmp_path / COPY_VERSION_DIR / "workflow.yaml").exists()


def test_marks_not_runnable_when_workflow_has_migration_errors(tmp_path: Path) -> None:
    """含无法迁移的旧步骤的工作流视为不合法：不写内容、不运行，而不是丢掉步骤后照常运行。"""
    mixed = _cloud_workflow()
    mixed["steps"].append({"id": "step_2", "anchor_id": "开始按钮", "action": "explode"})
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": mixed}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    record = _record(service)
    assert record.pulled is False
    assert record.runnable is False
    assert "无法迁移" in record.error
    assert "explode" in record.error
    assert not (tmp_path / COPY_VERSION_DIR / "workflow.yaml").exists()


def test_platform_offline_keeps_local_records(tmp_path: Path) -> None:
    """平台不可用时跳过本轮，不影响本地模板。"""
    _write_local_template(tmp_path, "tpl_local")
    offline = FakeCloudPlatform({}, offline=True)
    service = _build_service(tmp_path, offline, {"dev-1": _profile("dev-1", "开始按钮")})
    assert _record(service, "tpl_local").runnable is True

    stats = service.refresh_cloud_index()

    assert stats.cloud_available is False
    assert _record(service, "tpl_local").runnable is True


def test_prunes_cloud_copy_removed_on_platform(tmp_path: Path) -> None:
    """平台上已删除的云端模板，本地副本与记录一并清理。"""
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    assert (tmp_path / COPY_VERSION_DIR).exists()

    platform.templates.clear()
    service.refresh_cloud_index()

    assert all(item.identity.template_id != "tpl_web" for item in service.list_all())
    assert not (tmp_path / COPY_VERSION_DIR).exists()


def test_restores_local_record_when_cloud_copy_pruned(tmp_path: Path) -> None:
    """云端模板删除后，同身份的本地模板记录恢复。"""
    _write_local_template(tmp_path, "tpl_web")
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    assert _record(service).source == "cloud"

    platform.templates.clear()
    service.refresh_cloud_index()

    restored = _record(service)
    assert restored.source == "local"
    assert restored.runnable is True


def test_skips_unsafe_template_id(tmp_path: Path) -> None:
    """模板 ID 含路径分隔符时跳过，不下载也不写目录。"""
    platform = FakeCloudPlatform({("../evil", "1.0.0"): {"workflow": _cloud_workflow()}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    record = _record(service, "../evil")
    assert record.pulled is False
    assert "非法" in record.error
    assert platform.fetched == []
    assert not (tmp_path / "evil").exists()


def test_revalidates_cached_copy_after_local_anchors_change(tmp_path: Path) -> None:
    """本机锚点配置变化后，已缓存的云端模板自动重新校验，且不重新下载。"""
    platform = FakeCloudPlatform(
        {("tpl_web", "1.0.0"): {"updated_at": "t1", "workflow": _cloud_workflow()}}
    )
    profiles = {"dev-1": _profile("dev-1", "别的锚点")}
    service = _build_service(tmp_path, platform, profiles)
    assert _record(service).runnable is False

    profiles["dev-1"] = _profile("dev-1", "开始按钮")
    service.refresh_cloud_index()

    record = _record(service)
    assert record.runnable is True
    assert record.error == ""
    assert platform.fetched == [("tpl_web", "1.0.0")]


def test_corrupted_meta_json_does_not_break_refresh(tmp_path: Path) -> None:
    """meta.json 被改坏成合法 JSON 但不是对象时，刷新照常进行并重新下载。"""
    platform = FakeCloudPlatform(
        {("tpl_web", "1.0.0"): {"updated_at": "t1", "workflow": _cloud_workflow()}}
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    (tmp_path / COPY_VERSION_DIR / "meta.json").write_text("[]", encoding="utf-8")

    stats = service.refresh_cloud_index()

    assert stats.cloud_available is True
    assert _record(service).runnable is True
    assert len(platform.fetched) == 2


def test_failing_anchor_loader_does_not_break_refresh(tmp_path: Path) -> None:
    """锚点读取函数抛错时只影响该模板并记录原因，不向外抛。"""
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})

    def broken_loader(device_id: str):
        """模拟损坏的锚点存储。"""
        raise RuntimeError("锚点存储损坏")

    service = TemplateService(
        platform=platform,
        workspace_dir=tmp_path,
        event_bus=EventBus(),
        source_device_id="pc-1",
        anchors_loader=broken_loader,
    )

    record = _record(service)
    assert record.runnable is False
    assert "处理失败" in record.error
    assert "锚点存储损坏" in record.error


def test_transient_fetch_failure_is_retried_on_next_refresh(tmp_path: Path) -> None:
    """拉取失败不缓存：平台恢复后下一次刷新自动重试并变为可运行。"""
    platform = FakeCloudPlatform(
        {("tpl_web", "1.0.0"): {"updated_at": "t1", "workflow": _cloud_workflow()}}
    )
    platform.fetch_error = "平台暂时不可用"
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    first = _record(service)
    assert first.pulled is False
    assert first.runnable is False
    assert "拉取失败" in first.error

    platform.fetch_error = ""
    service.refresh_cloud_index()

    assert _record(service).runnable is True
    assert len(platform.fetched) == 1


def test_write_failure_is_retried_on_next_refresh(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """本地写入失败不缓存：恢复后下一次刷新自动重试，平台不下发 updated_at 时也一样。"""
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})
    original_write = TemplateService._write_cloud_workflow

    def failing_write(self, identity, workflow):
        """模拟磁盘写不进去。"""
        raise OSError("磁盘已满")

    monkeypatch.setattr(TemplateService, "_write_cloud_workflow", failing_write)
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    failed = _record(service)
    assert failed.pulled is False
    assert failed.runnable is False
    assert "写入本地失败" in failed.error

    monkeypatch.setattr(TemplateService, "_write_cloud_workflow", original_write)
    service.refresh_cloud_index()

    record = _record(service)
    assert record.pulled is True
    assert record.runnable is True
    assert len(platform.fetched) == 2


def test_load_runnable_revalidates_against_current_anchors(tmp_path: Path) -> None:
    """运行前按当前锚点重新校验：锚点变了之后不刷新也不能运行，结论回写记录。"""
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})
    profiles = {"dev-1": _profile("dev-1", "开始按钮")}
    service = _build_service(tmp_path, platform, profiles)
    assert _record(service).runnable is True

    profiles["dev-1"] = _profile("dev-1", "别的锚点")

    with pytest.raises(RuntimeError, match="不能在本机运行"):
        service.load_runnable("tpl_web", "1.0.0")
    stale = _record(service)
    assert stale.runnable is False
    assert "不匹配" in stale.error


def test_load_runnable_prefers_local_copy_over_cloud_copy(tmp_path: Path) -> None:
    """同身份的本地模板与云端副本并存时，运行读的是本地那份。"""
    _write_local_template(tmp_path, "tpl_web")
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    assert _record(service).source == "cloud"

    workflow = service.load_runnable("tpl_web", "1.0.0")

    assert workflow.metadata.workflow_id == "wf_tpl_web"
    assert service.fetch("tpl_web", "1.0.0").metadata.workflow_id == "wf_tpl_web"


def test_load_runnable_reads_cloud_copy_and_explains_failures(tmp_path: Path) -> None:
    """云端副本可运行时读副本；不存在、不可运行时给出中文原因。"""
    platform = FakeCloudPlatform(
        {
            ("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()},
            ("tpl_bad", "1.0.0"): {
                "workflow": {**_cloud_workflow(), "metadata": {
                    **_cloud_workflow()["metadata"],
                    "template_id": "tpl_bad",
                }, "steps": [{"id": "step_1", "anchor_id": "没有的锚点", "action": "click"}]},
            },
        }
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    assert service.load_runnable("tpl_web", "1.0.0").metadata.template_id == "tpl_web"
    assert not (tmp_path / "templates" / "tpl_web").exists()

    with pytest.raises(RuntimeError, match="不能在本机运行"):
        service.load_runnable("tpl_bad", "1.0.0")
    with pytest.raises(RuntimeError, match="不存在"):
        service.load_runnable("tpl_none", "1.0.0")
```

- [x] **Step 2: 运行测试，确认失败**

```bash
cd /e/github_project/SmartAccess && .venv/Scripts/python.exe -m pytest tests/integration/test_template_cloud_pull.py -q -p no:cacheprovider
```

预期：全部 FAIL 或 ERROR，报 `TypeError: __init__() got an unexpected keyword argument 'anchors_loader'`，或 `AttributeError: 'TemplateRecord' object has no attribute 'pulled'`。

- [x] **Step 3: 扩展模板服务**

对 `src/smartaccess/runtime/application/template_service.py` 做以下修改。

导入区：`import shutil` 之前加 `import json`；`from pathlib import Path` 之后加 `from typing import Callable`（`datetime` 文件里已经导入，不用再加）。在 `from smartaccess.runtime.application.ports import (` 之前加第一行；在 `from smartaccess.shared.contracts.io import dump_yaml_contract, load_yaml_contract` 之前加后两行（保持各导入组的字母序）：

```python
from smartaccess.runtime.application.device_publish import compute_anchors_revision
from smartaccess.shared.contracts import validate_workflow_against_anchors
from smartaccess.shared.contracts.anchors import AnchorsContract
```

在导入区之后、`TemplateRecord` 之前加常量与一个模块级函数：

```python
CLOUD_COPY_DIR = "templates_cloud"
CLOUD_META_FILE = "meta.json"
CLOUD_WORKFLOW_FILE = "workflow.yaml"
UNSAFE_PATH_CHARS = set('/\\:*?"<>|')
MAX_IDENTITY_LENGTH = 128


def _now_text() -> str:
    """返回当前本地时间的 ISO 文本。

    Returns:
        当前时间文本。
    """
    return datetime.now().astimezone().isoformat()
```

给 `TemplateRecord` 加三个字段（放在 `error` 之后）：

```python
    pulled: bool = False
    runnable: bool = False
    platform_updated_at: str = ""
```

把 `__init__` 替换为：

```python
    def __init__(
        self,
        *,
        platform: PlatformClient,
        workspace_dir: Path,
        event_bus: EventBus,
        source_device_id: str = "",
        publisher: str = "",
        device_image_path: str = "",
        anchors_loader: Callable[[str], AnchorsContract | None] | None = None,
    ) -> None:
        """初始化模板服务。

        Args:
            platform: 平台客户端。
            workspace_dir: 工作区目录。
            event_bus: 运行时事件总线。
            source_device_id: 当前 SmartAccess 执行端电脑 ID。
            publisher: 当前登录用户名，发布模板时随 payload 上报给平台。
            device_image_path: 兼容旧调用，设备图片已改到设备接入页按仪器上传。
            anchors_loader: 按设备 ID 读取本机锚点配置的函数，用于校验云端模板。
        """

        del device_image_path
        self._platform = platform
        self._workspace_dir = Path(workspace_dir)
        self._event_bus = event_bus
        self._source_device_id = source_device_id
        self._publisher = publisher
        self._anchors_loader = anchors_loader
        self._records: dict[str, list[TemplateRecord]] = {}
        self._last_cloud_count = 0
        self._cloud_available = False
        self._logger = get_logger()
        self.load_all()
        self.refresh_cloud_index()
```

把 `load_all` 替换为：

```python
    def load_all(self) -> None:
        """加载本地模板工作流。"""

        self._records.clear()
        loaded_count = 0
        for path in sorted((self._workspace_dir / "templates").glob("*/*/workflow.yaml")):
            try:
                workflow = load_yaml_contract(path, WorkflowContract)
            except Exception:  # noqa: BLE001 - 单个坏文件不能阻断启动
                self._logger.exception("模板加载失败: %s", path)
                continue
            record = self._local_record(workflow)
            if record is None:
                continue
            self._upsert(record)
            loaded_count += 1
        if loaded_count:
            self._logger.info("已加载 %d 个本地模板", loaded_count)
```

把 `refresh_cloud_index` 替换为：

```python
    def refresh_cloud_index(self) -> TemplateStats:
        """刷新平台模板索引，并自动拉取新增或有更新的云端模板内容。"""

        try:
            cloud_templates = self._platform.list_templates(
                source_device_id=self._source_device_id or None,
            )
        except Exception:  # noqa: BLE001 - 平台不可用不影响本地模板
            self._cloud_available = False
            return self.stats()
        self._cloud_available = True
        self._last_cloud_count = len(cloud_templates)
        self._logger.info("云端模板索引已刷新: 共 %d 个模板", self._last_cloud_count)
        seen: set[TemplateIdentity] = set()
        for item in cloud_templates:
            template_id = str(item.get("template_id") or "").strip()
            template_version = str(
                item.get("template_version") or item.get("version") or ""
            ).strip()
            if not template_id or not template_version:
                continue
            identity = TemplateIdentity(template_id, template_version)
            seen.add(identity)
            self._upsert(
                TemplateRecord(
                    identity=identity,
                    status=TemplateVersionStatus.PUBLISHED,
                    anchor_profile=str(
                        item.get("anchor_profile")
                        or item.get("instrument_profile")
                        or ""
                    ),
                    source="cloud",
                    published_at=str(item.get("published_at") or ""),
                    workflow_id=str(item.get("workflow_id") or ""),
                )
            )
            try:
                self._ensure_cloud_copy(identity, str(item.get("updated_at") or ""))
            except Exception as exc:  # noqa: BLE001 - 单个模板处理异常不能影响其他模板与服务启动
                self._logger.exception(
                    "云端模板处理失败: %s@%s", template_id, template_version
                )
                self._apply_cloud_state(
                    identity,
                    pulled=False,
                    runnable=False,
                    error=f"云端模板处理失败：{exc}",
                    platform_updated_at="",
                )
        self._prune_cloud_copies(seen)
        return self.stats()
```

在 `delete_version` 里，`records.remove(target)` 之前加两行：

```python
        if target.source == "cloud":
            self._remove_cloud_copy(target.identity)
```

在 `fetch` 之后新增一个公开方法：

```python
    def load_runnable(self, template_id: str, template_version: str) -> WorkflowContract:
        """读取可在站端运行的模板内容：本地模板优先，其次是已拉取的云端副本。

        云端副本在运行前按本机当前的锚点配置再校验一次：校验结论是刷新时算的，
        锚点配置此后可能已变化；不通过即抛出，并把结论回写到记录。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。

        Returns:
            工作流契约。

        Raises:
            RuntimeError: 模板不存在、内容未拉取到本地或未通过本机锚点校验。
        """
        label = f"{template_id}@{template_version}"
        try:
            return self.fetch(template_id, template_version)
        except TemplateVersionMissing:
            pass
        record = next(
            (
                item
                for item in self._records.get(template_id, [])
                if item.identity.template_version == template_version
            ),
            None,
        )
        if record is None:
            raise RuntimeError(f"模板 {label} 不存在")
        if record.source != "cloud" or not record.pulled:
            raise RuntimeError(f"模板 {label} 的内容尚未拉取到本地，请点「同步云端」")
        if not record.runnable:
            raise RuntimeError(f"模板 {label} 不能在本机运行：{record.error}")
        path = self._cloud_workflow_path(record.identity)
        if not path.exists():
            raise RuntimeError(f"模板 {label} 的本地内容已丢失，请点「同步云端」")
        workflow = load_yaml_contract(path, WorkflowContract)
        if workflow.migration_errors:
            error = "工作流含无法迁移的步骤"
        else:
            error = self._validate_against_anchors(workflow)
        if error:
            record.runnable = False
            record.error = error
            raise RuntimeError(f"模板 {label} 不能在本机运行：{error}")
        return workflow
```

在类的私有方法区（`_template_path` 之前）新增以下方法：

```python
    def _local_record(self, workflow: WorkflowContract) -> TemplateRecord | None:
        """由一份本地模板工作流生成记录。

        Args:
            workflow: 模板工作流。

        Returns:
            模板记录；缺少模板身份时返回 None。
        """
        meta = workflow.metadata
        if not meta.template_id or not meta.template_version:
            return None
        return TemplateRecord(
            identity=TemplateIdentity(meta.template_id, meta.template_version),
            status=(
                TemplateVersionStatus.PUBLISHED
                if meta.lifecycle_state == "Published"
                else TemplateVersionStatus.DRAFT
            ),
            anchor_profile=meta.anchor_profile or "",
            source="smartaccess" if getattr(meta, "published_at", None) else "local",
            published_at=getattr(meta, "published_at", None) or "",
            workflow_id=meta.workflow_id,
            runnable=True,
        )

    def _ensure_cloud_copy(self, identity: TemplateIdentity, platform_updated_at: str) -> None:
        """确保一个云端模板的内容已在本地，并按本机锚点校验。

        平台暂时不可用、本地写入失败这类瞬时故障不缓存结论，下一次刷新会重试；
        内容不合法、与本机锚点不匹配这类结论缓存到平台更新该版本或本机锚点变化为止。

        Args:
            identity: 模板身份。
            platform_updated_at: 平台返回的模板更新时间，用来判断是否需要重新下载。
        """
        if not self._is_safe_identity(identity):
            self._logger.warning(
                "云端模板 ID 含非法字符，已跳过拉取: %s", identity.template_id
            )
            self._apply_cloud_state(
                identity,
                pulled=False,
                runnable=False,
                error="模板 ID 或版本含非法字符，无法在站端保存",
                platform_updated_at=platform_updated_at,
            )
            return
        meta = self._read_cloud_meta(identity)
        if (
            meta is not None
            and not meta.get("retry")
            and meta.get("platform_updated_at") == platform_updated_at
        ):
            meta = self._revalidate_if_anchors_changed(identity, meta)
            pulled = bool(meta.get("pulled"))
            self._apply_cloud_state(
                identity,
                pulled=pulled,
                runnable=pulled and bool(meta.get("ok")),
                error=str(meta.get("error") or ""),
                platform_updated_at=platform_updated_at,
            )
            return
        try:
            detail = self._platform.fetch_template(
                identity.template_id,
                identity.template_version,
                source_device_id=self._source_device_id or None,
            )
            workflow_data = detail.get("workflow") if isinstance(detail, dict) else None
        except Exception as exc:  # noqa: BLE001 - 平台暂时不可用或模板已下线：不缓存，下次刷新重试
            self._apply_cloud_state(
                identity,
                pulled=False,
                runnable=False,
                error=f"拉取失败：{exc}",
                platform_updated_at="",
            )
            return
        try:
            workflow = WorkflowContract.model_validate(workflow_data)
            # 契约会把无法迁移的旧步骤丢掉并记入 migration_errors，这样的工作流不能运行。
            if workflow.migration_errors:
                details = "；".join(
                    f"步骤 {item.id}（{item.action}）：{item.reason}"
                    for item in workflow.migration_errors
                )
                raise ValueError(f"工作流含无法迁移的步骤：{details}")
        except Exception as exc:  # noqa: BLE001 - 内容不合法：结论缓存到平台更新该版本为止
            error = f"拉取失败或内容不是合法工作流：{exc}"
            self._write_cloud_meta(
                identity,
                {
                    "platform_updated_at": platform_updated_at,
                    "pulled_at": _now_text(),
                    "pulled": False,
                    "ok": False,
                    "error": error,
                },
            )
            self._apply_cloud_state(
                identity,
                pulled=False,
                runnable=False,
                error=error,
                platform_updated_at=platform_updated_at,
            )
            return
        revision = self._local_anchors_revision(workflow.metadata.anchor_profile)
        error = self._validate_against_anchors(workflow)
        pulled = True
        try:
            self._write_cloud_workflow(identity, workflow)
        except Exception as exc:  # noqa: BLE001 - 本地写入失败：不缓存，下次刷新重试
            pulled = False
            error = f"模板内容写入本地失败：{exc}"
        self._write_cloud_meta(
            identity,
            {
                "platform_updated_at": platform_updated_at if pulled else "",
                "pulled_at": _now_text(),
                "pulled": pulled,
                "retry": not pulled,
                "ok": pulled and not error,
                "error": error,
                "anchor_profile": workflow.metadata.anchor_profile,
                "anchors_revision": revision,
            },
        )
        self._apply_cloud_state(
            identity,
            pulled=pulled,
            runnable=pulled and not error,
            error=error,
            platform_updated_at=platform_updated_at,
        )

    def _revalidate_if_anchors_changed(
        self,
        identity: TemplateIdentity,
        meta: dict,
    ) -> dict:
        """本机锚点配置变化时，用本地副本重新校验云端模板。

        Args:
            identity: 模板身份。
            meta: 本地副本的元数据。

        Returns:
            更新后的元数据。
        """
        if not meta.get("pulled"):
            return meta
        revision = self._local_anchors_revision(str(meta.get("anchor_profile") or ""))
        if meta.get("anchors_revision") == revision:
            return meta
        try:
            workflow = load_yaml_contract(
                self._cloud_workflow_path(identity),
                WorkflowContract,
            )
        except Exception as exc:  # noqa: BLE001 - 内容读不出来时按不可运行处理
            meta = {
                **meta,
                "ok": False,
                "error": f"本地模板内容无法读取：{exc}",
                "anchors_revision": revision,
            }
            self._write_cloud_meta(identity, meta)
            return meta
        error = self._validate_against_anchors(workflow)
        meta = {**meta, "ok": not error, "error": error, "anchors_revision": revision}
        self._write_cloud_meta(identity, meta)
        return meta

    def _validate_against_anchors(self, workflow: WorkflowContract) -> str:
        """用本机锚点配置校验一份工作流。

        Args:
            workflow: 工作流契约。

        Returns:
            失败原因；通过时为空字符串。
        """
        device_id = workflow.metadata.anchor_profile
        profile = (
            self._anchors_loader(device_id)
            if self._anchors_loader is not None and device_id
            else None
        )
        if profile is None:
            return f"本机不存在锚点配置：{device_id}"
        issues = validate_workflow_against_anchors(workflow, profile)
        if issues:
            return "与本机锚点配置不匹配：" + "；".join(issues)
        return ""

    def _local_anchors_revision(self, device_id: str) -> str:
        """计算一台设备在本机的锚点版本号。

        Args:
            device_id: 设备 ID。

        Returns:
            锚点版本号；取不到设备时为空字符串。
        """
        profile = (
            self._anchors_loader(device_id)
            if self._anchors_loader is not None and device_id
            else None
        )
        if profile is None:
            return ""
        return compute_anchors_revision(profile.model_dump(mode="json"))

    def _apply_cloud_state(
        self,
        identity: TemplateIdentity,
        *,
        pulled: bool,
        runnable: bool,
        error: str,
        platform_updated_at: str,
    ) -> None:
        """把拉取与校验结论写到模板记录上。

        Args:
            identity: 模板身份。
            pulled: 内容是否已在本地。
            runnable: 能否在站端运行。
            error: 失败原因。
            platform_updated_at: 平台返回的模板更新时间。
        """
        record = next(
            (
                item
                for item in self._records.get(identity.template_id, [])
                if item.identity.template_version == identity.template_version
            ),
            None,
        )
        if record is None or record.source != "cloud":
            return
        record.pulled = pulled
        record.runnable = runnable
        record.error = error
        record.platform_updated_at = platform_updated_at

    def _prune_cloud_copies(self, seen: set[TemplateIdentity]) -> None:
        """清理平台上已不存在的云端模板。

        Args:
            seen: 平台当前返回的模板身份集合。
        """
        for template_id in list(self._records):
            for record in list(self._records[template_id]):
                if record.source != "cloud" or record.identity in seen:
                    continue
                self._remove_cloud_copy(record.identity)
                self._records[template_id].remove(record)
                if self._template_path(record.identity).exists():
                    self._restore_local_record(record.identity)
                if not self._records.get(template_id):
                    self._records.pop(template_id, None)

    def _restore_local_record(self, identity: TemplateIdentity) -> None:
        """本地模板目录存在同一身份的文件时恢复其记录。

        Args:
            identity: 模板身份。
        """
        try:
            workflow = load_yaml_contract(self._template_path(identity), WorkflowContract)
        except Exception:  # noqa: BLE001 - 文件损坏时保持无记录
            self._logger.exception("本地模板加载失败: %s", identity)
            return
        record = self._local_record(workflow)
        if record is not None:
            self._upsert(record)

    def _remove_cloud_copy(self, identity: TemplateIdentity) -> None:
        """删除一个云端模板的本地副本目录。

        Args:
            identity: 模板身份。
        """
        if self._is_safe_identity(identity):
            shutil.rmtree(self._cloud_dir(identity), ignore_errors=True)

    @staticmethod
    def _is_safe_identity(identity: TemplateIdentity) -> bool:
        """判断模板身份能否安全地作为目录名。

        Args:
            identity: 模板身份。

        Returns:
            模板 ID 与版本都合法时返回 True。
        """
        for value in (identity.template_id, identity.template_version):
            if not value or value != value.strip() or value in {".", ".."}:
                return False
            if len(value) > MAX_IDENTITY_LENGTH:
                return False
            if any(char in UNSAFE_PATH_CHARS for char in value):
                return False
        return True

    def _cloud_dir(self, identity: TemplateIdentity) -> Path:
        """返回云端模板副本的版本目录。

        Args:
            identity: 模板身份。

        Returns:
            版本目录路径。
        """
        return (
            self._workspace_dir
            / CLOUD_COPY_DIR
            / identity.template_id
            / identity.template_version
        )

    def _cloud_workflow_path(self, identity: TemplateIdentity) -> Path:
        """返回云端模板副本的工作流文件路径。

        Args:
            identity: 模板身份。

        Returns:
            工作流文件路径。
        """
        return self._cloud_dir(identity) / CLOUD_WORKFLOW_FILE

    def _cloud_meta_path(self, identity: TemplateIdentity) -> Path:
        """返回云端模板副本的元数据文件路径。

        Args:
            identity: 模板身份。

        Returns:
            元数据文件路径。
        """
        return self._cloud_dir(identity) / CLOUD_META_FILE

    def _read_cloud_meta(self, identity: TemplateIdentity) -> dict | None:
        """读取云端模板副本的元数据。

        Args:
            identity: 模板身份。

        Returns:
            元数据字典；不存在或损坏时返回 None。
        """
        path = self._cloud_meta_path(identity)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _write_cloud_meta(self, identity: TemplateIdentity, meta: dict) -> None:
        """写入云端模板副本的元数据；失败只记日志。

        Args:
            identity: 模板身份。
            meta: 元数据字典。
        """
        try:
            self._write_text_atomic(
                self._cloud_meta_path(identity),
                json.dumps(meta, ensure_ascii=False, indent=2),
            )
        except OSError:
            self._logger.exception("云端模板元数据写入失败: %s", identity)

    def _write_cloud_workflow(
        self,
        identity: TemplateIdentity,
        workflow: WorkflowContract,
    ) -> None:
        """把云端模板内容写到本地副本。

        Args:
            identity: 模板身份。
            workflow: 工作流契约。

        Raises:
            OSError: 目录无法创建或文件无法写入。
        """
        path = self._cloud_workflow_path(identity)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{CLOUD_WORKFLOW_FILE}.tmp")
        dump_yaml_contract(workflow, tmp)
        tmp.replace(path)

    @staticmethod
    def _write_text_atomic(path: Path, text: str) -> None:
        """先写临时文件再替换，避免留下写了一半的文件。

        Args:
            path: 目标文件路径。
            text: 文件内容。
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
```

- [x] **Step 4: 装配时注入锚点读取函数**

在 `src/smartaccess/bootstrap/runtime.py` 的 `build_runtime_facade` 里，把 `TemplateService(...)` 的调用替换为：

```python
    templates = TemplateService(
        platform=platform,
        workspace_dir=settings.workspace_dir,
        event_bus=event_bus,
        source_device_id=settings.device_id,
        publisher=settings.speclabos_username,
        device_image_path=settings.device_image_path,
        anchors_loader=anchors.get_profile,
    )
```

`anchors` 在这段之前几行已经创建（`anchors = AnchorService(...)`），`get_profile` 的签名是 `(profile_id: str | None) -> AnchorsContract | None`，可直接作为加载函数。

- [x] **Step 5: 运行测试，确认通过**

```bash
cd /e/github_project/SmartAccess && .venv/Scripts/python.exe -m pytest tests/integration/test_template_cloud_pull.py tests/integration/test_services.py -q -p no:cacheprovider
```

预期：新文件 18 个用例全部 PASS，`test_services.py` 原有用例不受影响。

- [x] **Step 6: 提交**

```bash
cd /e/github_project/SmartAccess && git add src/smartaccess/runtime/application/template_service.py src/smartaccess/bootstrap/runtime.py tests/integration/test_template_cloud_pull.py
git commit -m "云端模板自动拉取与本机锚点校验" -m "- 刷新云端索引时下载新增或有更新的模板到 workspace/templates_cloud，与本地模板分目录
- 下载后按本机锚点校验，结论记在 meta.json；本机锚点变化后自动重新校验
- 平台删除的模板同步清理本地副本，同身份的本地模板记录自动恢复
- 新增 load_runnable：本地模板优先，其次是已拉取且可运行的云端副本"
```

---

### Task 5: 模板页「运行」

**Files:**
- Modify: `src/smartaccess/runtime/application/facade.py`（新增 `load_runnable_template`）
- Modify: `src/smartaccess/desktop/viewmodels/template_vm.py`（新增三个方法）
- Modify: `src/smartaccess/desktop/pages/template_page.py`（信号、「运行」按钮、状态文案）
- Modify: `src/smartaccess/desktop/shell/main_window.py`（保留模板页引用并连接信号）
- Test: `tests/desktop/test_template_page.py`

**Interfaces:**
- Consumes: 任务 4 的 `TemplateService.load_runnable`；develop 已有的 `runtime_input_fields(workflow)`（`smartaccess.runtime.application.workflow_input_resolver`）、`RuntimeInputDialog`、`facade.start_run`
- Produces:
  - `RuntimeFacade.load_runnable_template(template_id: str, template_version: str) -> WorkflowContract`
  - `TemplateViewModel.load_runnable_template(...)`、`.runtime_input_fields(workflow)`、`.start_template_run(workflow, runtime_inputs=None)`
  - `TemplatePage.open_monitoring_requested`（pyqtSignal，无参数）

- [x] **Step 1: 写失败的测试**

创建 `tests/desktop/test_template_page.py`：

```python
"""模板页「运行」测试。"""

from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication, QMessageBox

from smartaccess.desktop.pages.template_page import TemplatePage
from smartaccess.runtime.application.template_service import TemplateRecord
from smartaccess.runtime.domain.template import TemplateIdentity, TemplateVersionStatus
from smartaccess.shared.contracts import WorkflowContract

_APP: QApplication | None = None


def _app() -> QApplication:
    """返回测试用 QApplication（会话内复用）。

    Returns:
        QApplication 实例。
    """
    global _APP
    _APP = QApplication.instance() or _APP or QApplication([])
    return _APP


def _workflow() -> WorkflowContract:
    """构造一条不含运行时输入的工作流。"""
    return WorkflowContract.model_validate(
        {
            "metadata": {
                "workflow_id": "wf_web",
                "anchor_profile": "dev-1",
                "author": "xiaoxu",
                "lifecycle_state": "Published",
                "template_id": "tpl_web",
                "template_version": "1.0.0",
            },
            "steps": [{"id": "step_1", "anchor_id": "开始按钮", "action": "click"}],
        }
    )


def _record(runnable: bool = True) -> TemplateRecord:
    """构造一条已拉取的云端模板记录。"""
    return TemplateRecord(
        identity=TemplateIdentity("tpl_web", "1.0.0"),
        status=TemplateVersionStatus.PUBLISHED,
        anchor_profile="dev-1",
        source="cloud",
        published_at="",
        workflow_id="wf_web",
        pulled=True,
        runnable=runnable,
        error="" if runnable else "与本机锚点配置不匹配",
    )


class FakeTemplateFacade:
    """模板页测试用的门面。"""

    def __init__(self, record: TemplateRecord, *, load_error: str = "") -> None:
        """初始化门面。

        Args:
            record: 列表里返回的模板记录。
            load_error: 非空时读取模板内容抛出该错误。
        """
        self._record = record
        self._load_error = load_error
        self.started = []

    def list_instruments(self):
        """没有设备。"""
        return []

    def list_workflows(self):
        """没有工作流。"""
        return []

    def list_templates(self):
        """返回列表里的模板记录。"""
        return [self._record]

    def search_templates(self, query: str = "", status: str = ""):
        """忽略筛选，返回列表里的模板记录。"""
        return [self._record]

    def load_runnable_template(self, template_id: str, template_version: str):
        """返回模板内容，或按配置抛错。"""
        if self._load_error:
            raise RuntimeError(self._load_error)
        return _workflow()

    def start_run(
        self,
        workflow,
        *,
        background: bool = True,
        runtime_inputs=None,
        trigger_source: str = "local",
    ):
        """记录启动请求。"""
        self.started.append((workflow, runtime_inputs, trigger_source))
        return SimpleNamespace(session_id="run_1")


def test_run_button_starts_local_run_and_opens_monitoring(monkeypatch) -> None:
    """运行可运行的模板：按本地来源启动运行，并请求切到运行监控页。"""
    _app()
    facade = FakeTemplateFacade(_record())
    page = TemplatePage(facade)
    page._table.selectRow(0)
    opened: list[int] = []
    page.open_monitoring_requested.connect(lambda: opened.append(1))

    page._run_template()

    assert facade.started[0][2] == "local"
    assert facade.started[0][1] is None
    assert opened == [1]


def test_run_button_reports_unrunnable_template(monkeypatch) -> None:
    """模板不可运行时弹窗说明原因，不启动运行。"""
    _app()
    errors: list[str] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: errors.append(str(args[2])))
    facade = FakeTemplateFacade(_record(runnable=False), load_error="模板 tpl_web@1.0.0 不能在本机运行")
    page = TemplatePage(facade)
    page._table.selectRow(0)
    opened: list[int] = []
    page.open_monitoring_requested.connect(lambda: opened.append(1))

    page._run_template()

    assert facade.started == []
    assert opened == []
    assert len(errors) == 1
    assert "不能在本机运行" in errors[0]


def test_run_button_requires_selection(monkeypatch) -> None:
    """没有选中模板时提示先选择。"""
    _app()
    infos: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: infos.append(str(args[2])))
    facade = FakeTemplateFacade(_record())
    page = TemplatePage(facade)

    page._run_template()

    assert facade.started == []
    assert infos == ["请先选择模板版本"]
```

- [x] **Step 2: 运行测试，确认失败**

```bash
cd /e/github_project/SmartAccess && .venv/Scripts/python.exe -m pytest tests/desktop/test_template_page.py -q -p no:cacheprovider
```

预期：3 个用例 FAIL 或 ERROR（`TemplatePage` 没有 `open_monitoring_requested` 或 `_run_template`）。文件里的 `_app()` 辅助按仓库桌面测试的惯例提供 `QApplication`，所以单独运行这个文件也能正常收集与执行。

- [x] **Step 3: 门面新增读取可运行模板的方法**

在 `src/smartaccess/runtime/application/facade.py` 的 `fetch_template` 方法之后新增：

```python
    def load_runnable_template(
        self,
        template_id: str,
        template_version: str,
    ) -> WorkflowContract:
        """读取可在站端运行的模板内容。

        本地模板优先，其次是已拉取且通过本机锚点校验的云端副本。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。

        Returns:
            工作流契约。
        """

        return self._templates.load_runnable(template_id, template_version)
```

- [x] **Step 4: 视图模型新增三个方法**

在 `src/smartaccess/desktop/viewmodels/template_vm.py` 的导入区，`from smartaccess.runtime.application.template_service import TemplateRecord` 之后加一个导入（`WorkflowContract` 文件里已经导入，不用再加）：

```python
from smartaccess.runtime.application.workflow_input_resolver import (
    RuntimeInputField,
    runtime_input_fields,
)
```

新增下面三个方法。两个公开方法 `load_runnable_template`、`start_template_run` 放在 `instruments` 之前；静态方法 `runtime_input_fields` 放在类末尾已有的 `_is_semantic_version` 之前：

```python
    def load_runnable_template(
        self,
        template_id: str,
        template_version: str,
    ) -> WorkflowContract:
        """读取可在站端运行的模板内容。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。

        Returns:
            工作流契约。
        """

        return self._facade.load_runnable_template(template_id, template_version)

    @staticmethod
    def runtime_input_fields(workflow: WorkflowContract) -> list[RuntimeInputField]:
        """返回模板运行前需要人工填写的字段。

        Args:
            workflow: 模板工作流。

        Returns:
            运行前人工输入字段列表。
        """

        return runtime_input_fields(workflow)

    def start_template_run(
        self,
        workflow: WorkflowContract,
        runtime_inputs: dict[str, str] | None = None,
    ) -> None:
        """按模板内容启动一次本地运行。

        Args:
            workflow: 模板工作流。
            runtime_inputs: 运行前填写的输入步骤值。
        """

        self._facade.start_run(
            workflow,
            background=True,
            runtime_inputs=runtime_inputs,
            trigger_source="local",
        )
        self.changed.emit()
```

- [x] **Step 5: 模板页加「运行」**

对 `src/smartaccess/desktop/pages/template_page.py` 做以下修改。

导入区：`from PyQt6.QtCore import Qt` 改为 `from PyQt6.QtCore import Qt, pyqtSignal`；`from PyQt6.QtWidgets import (` 列表里按字母序加入 `QDialog`（放在 `QFormLayout` 之前）。在 `from smartaccess.desktop.widgets.table_style import (...)` 之后加：

```python
from smartaccess.desktop.widgets.runtime_input_dialog import RuntimeInputDialog
```

在类里 `HEADERS = (...)` 之后加一行：

```python
    open_monitoring_requested = pyqtSignal()
```

在 `_build_header` 里，`refresh_btn = QPushButton("同步云端")` 之前插入：

```python
        run_btn = QPushButton("运行")
        run_btn.clicked.connect(self._run_template)
        row.addWidget(run_btn)
```

在 `_refresh_cloud` 之后新增方法：

```python
    def _run_template(self) -> None:
        """运行选中的可运行模板。

        模板含运行时输入时先弹输入框；启动后切换到运行监控页。
        """

        record = self._selected_record()
        if record is None:
            QMessageBox.information(self, "运行模板", "请先选择模板版本")
            return
        try:
            workflow = self._vm.load_runnable_template(
                record.identity.template_id,
                record.identity.template_version,
            )
            runtime_inputs = None
            fields = self._vm.runtime_input_fields(workflow)
            if fields:
                dialog = RuntimeInputDialog(fields, self)
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    return
                runtime_inputs = dialog.values()
            self._vm.start_template_run(workflow, runtime_inputs)
        except Exception as exc:  # noqa: BLE001 - 模板不可运行时说明原因
            QMessageBox.critical(self, "无法运行", str(exc))
            return
        self.open_monitoring_requested.emit()
```

把 `_record_values` 里 `record.status.value,` 一行替换为（`_record_values` 是静态方法，要用类名调用）：

```python
            TemplatePage._status_text(record),
```

并在 `_record_values` 之前加一个静态方法：

```python
    @staticmethod
    def _status_text(record: TemplateRecord) -> str:
        """返回模板的状态文案。

        云端模板按是否可在本机运行显示；其余沿用模板状态。

        Args:
            record: 模板记录。

        Returns:
            状态文案。
        """

        if record.source == "cloud":
            return "云端 · 可运行" if record.runnable else "云端 · 不可运行"
        return record.status.value
```

- [x] **Step 6: 主窗口连接切换信号**

在 `src/smartaccess/desktop/shell/main_window.py` 里，`self._monitoring_page: MonitoringPage | None = None` 之后加一行：

```python
        self._template_page: TemplatePage | None = None
```

把页面装配里的分支：

```python
            elif title == "模板/平台" and self._facade is not None:
                self._stack.addWidget(TemplatePage(self._facade))
```

替换为：

```python
            elif title == "模板/平台" and self._facade is not None:
                self._template_page = TemplatePage(self._facade)
                self._template_page.open_monitoring_requested.connect(
                    self._open_monitoring
                )
                self._stack.addWidget(self._template_page)
```

在 `_on_nav_changed` 之后新增方法：

```python
    def _open_monitoring(self) -> None:
        """切换到运行监控页。"""

        for row, (title, _hint) in enumerate(_NAV_ITEMS):
            if title == "运行监控":
                self._nav.setCurrentRow(row)
                return
```

- [x] **Step 7: 运行测试，确认通过**

```bash
cd /e/github_project/SmartAccess && .venv/Scripts/python.exe -m pytest tests/desktop/test_template_page.py tests/desktop/test_shell_smoke.py -q -p no:cacheprovider
```

预期：全部 PASS。

- [ ] **Step 8: 手工检查**（已按裁决推迟到最终本机验收，未执行）

启动桌面端（`.venv/Scripts/python.exe -m smartaccess` 或平时的方式），进入「模板/平台」页：

- 点「同步云端」后，平台画布创建的模板出现在列表里，状态显示「云端 · 可运行」；本机没有对应锚点的显示「云端 · 不可运行」，「错误」列有原因。
- 选中一条可运行的云端模板点「运行」：工作流含 `{input}` 时先弹「填写运行参数」，确认后自动切到「运行监控」页并开始执行。
- 选中一条不可运行的模板点「运行」：弹窗说明原因，不启动。
- 本地发布的模板同样可以「运行」。

- [x] **Step 9: 提交**

```bash
cd /e/github_project/SmartAccess && git add src/smartaccess/runtime/application/facade.py src/smartaccess/desktop/viewmodels/template_vm.py src/smartaccess/desktop/pages/template_page.py src/smartaccess/desktop/shell/main_window.py tests/desktop/test_template_page.py
git commit -m "模板页支持直接运行模板" -m "- 新增「运行」：本地模板与拉取成功的云端模板都可直接运行，启动后切到运行监控页
- 含运行时输入的模板先弹输入框，人工确认栅栏沿用运行监控页
- 云端模板按是否可在本机运行显示状态"
```

---

### Task 6: 文档与全量回归

**Files:**
- Modify: `docs/CHANGELOG.zh-CN.md`
- Modify: `README.md`（「SmartAccess 与 SpecLabOS 联动」小节）

**Interfaces:**
- Consumes: 任务 2 到 5
- Produces: 文档与回归结论

- [x] **Step 1: 写 CHANGELOG**

在 `docs/CHANGELOG.zh-CN.md` 的标题行之后、第一条版本记录之前插入：

```markdown
## 未发布

- 设备接入页「发布」把锚点配置一并发到 SpecLabOS（新增 `anchors` 与 `anchors_revision`），平台上可据此做画布编排。
- 消费云端下发的任务前先校验：消息过期、本机没有对应的锚点配置、工作流与本机锚点不匹配、工作流含无法迁移的旧步骤时拒绝执行并回传原因，不再执行到一半才失败。
- 云端创建的模板自动拉取到本地（`workspace/templates_cloud/`），与本机锚点校验通过后可在「模板/平台」页直接运行。
```

- [x] **Step 2: 补 README**

在 `README.md` 的「SmartAccess 与 SpecLabOS 联动」小节末尾追加：

```markdown
- 设备接入页「发布」会把锚点配置和设备信息一起发布到 SpecLabOS，平台上的画布编排据此提供视图与锚点选项。
- 云端在画布上创建的模板会自动拉取到本站（`workspace/templates_cloud/`），与本机锚点配置校验通过后，可在「模板/平台」页选中后点「运行」直接执行。
- 平台下发的任务在执行前会按本机锚点配置校验；消息过期、锚点配置缺失或工作流引用了本机没有的锚点时不会执行，原因会回传到平台的运行记录。
```

- [x] **Step 3: 全量回归**

```bash
cd /e/github_project/SmartAccess && .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
```

预期：全部 PASS。如有与本次改动无关的既有失败，记录下来但不要顺手修改。

- [x] **Step 4: 勾选计划并提交**

把本计划里已完成的步骤勾选为 `- [x]`，然后：

```bash
cd /e/github_project/SmartAccess && git add docs/CHANGELOG.zh-CN.md README.md docs/superpowers/plans/2026-12-07-smartaccess-canvas-workflow.md
git commit -m "文档：站端配合画布编排的更新说明" -m "- CHANGELOG 增加未发布条目
- README 补充发布锚点配置、云端模板拉取与运行、下发校验的说明"
```
