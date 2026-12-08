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


class FakeUploader:
    """测试事件上传器。"""

    def __init__(self) -> None:
        """初始化上传器。"""
        self.events = []

    def upload_event(
        self,
        run_id: str,
        event_type: str,
        status: str,
        payload: dict,
    ) -> None:
        """记录上传事件。"""
        self.events.append(
            {
                "run_id": run_id,
                "event_type": event_type,
                "status": status,
                "payload": payload,
            }
        )


def _make_event(name, session_id, **payload):
    """构造 RuntimeEvent 测试辅助函数。"""
    from smartaccess.shared.events.bus import RuntimeEvent
    return RuntimeEvent(name=name, session_id=session_id, payload=payload)


def test_worker_starts_matching_device_workflow() -> None:
    """验证 worker 消费匹配设备任务并启动本地 workflow。"""
    facade = FakeFacade()
    uploader = FakeUploader()
    worker = RemoteTaskWorker(
        device_id="weixin",
        facade=facade,
        uploader=uploader,
    )

    result = worker.handle_message(
        {
            "run_id": "sa_run_1",
            "smartaccess_node_id": "weixin",
            "workflow": {
                "metadata": {
                    "workflow_id": "wf_weixin",
                    "anchor_profile": "weixin",
                },
                "steps": [{"id": "open", "anchor_id": "open", "action": "click"}],
            },
        }
    )

    assert result == "accepted"
    assert facade.started[0][0].metadata.workflow_id == "wf_weixin"
    assert facade.started[0][2] == "remote"
    assert uploader.events[0]["status"] == "accepted"


def test_worker_rejects_other_device_task() -> None:
    """验证 worker 拒绝其他设备任务。"""
    facade = FakeFacade()
    uploader = FakeUploader()
    worker = RemoteTaskWorker(
        device_id="weixin",
        facade=facade,
        uploader=uploader,
    )

    result = worker.handle_message(
        {
            "run_id": "sa_run_2",
            "smartaccess_node_id": "other",
            "workflow": {"metadata": {"workflow_id": "wf_other"}, "steps": []},
        }
    )

    assert result == "rejected"
    assert not facade.started
    assert uploader.events[0]["status"] == "rejected"


def test_event_subscription_forwards_step_events() -> None:
    """验证 worker 将本地运行时事件转换为平台事件上传。"""
    facade = FakeFacade()
    uploader = FakeUploader()
    worker = RemoteTaskWorker(
        device_id="weixin",
        facade=facade,
        uploader=uploader,
    )

    worker.handle_message(
        {
            "run_id": "sa_run_3",
            "smartaccess_node_id": "weixin",
            "workflow": {
                "metadata": {
                    "workflow_id": "wf_weixin",
                    "anchor_profile": "weixin",
                },
                "steps": [
                    {"id": "open", "anchor_id": "open", "action": "click"},
                    {"id": "observe", "anchor_id": "status", "action": "ocr"},
                ],
            },
        }
    )

    uploader.events.clear()
    facade._subscriber(
        _make_event(
            RuntimeEventName.RUN_STARTED,
            "run_local_1",
            workflow_id="wf_weixin",
        )
    )
    assert uploader.events[0]["status"] == "running"
    assert uploader.events[0]["event_type"] == "run.started"

    uploader.events.clear()
    facade._subscriber(
        _make_event(
            RuntimeEventName.RUN_STEP_SUCCEEDED,
            "run_local_1",
            step_id="open",
            workflow_id="wf_weixin",
        )
    )
    assert uploader.events[0]["event_type"] == "step.completed"
    assert uploader.events[0]["payload"]["step_id"] == "open"
    assert uploader.events[0]["payload"]["step_index"] == 0

    uploader.events.clear()
    facade._subscriber(
        _make_event(
            RuntimeEventName.RUN_COMPLETED,
            "run_local_1",
            workflow_id="wf_weixin",
        )
    )
    assert uploader.events[0]["status"] == "success"
    assert uploader.events[0]["event_type"] == "run.completed"


def test_event_ignores_unmapped_session() -> None:
    """验证 worker 忽略未映射 session 的事件。"""
    facade = FakeFacade()
    uploader = FakeUploader()
    RemoteTaskWorker(
        device_id="weixin",
        facade=facade,
        uploader=uploader,
    )

    facade._subscriber(
        _make_event(
            RuntimeEventName.RUN_STARTED,
            "unknown_session",
            workflow_id="wf_other",
        )
    )
    assert len(uploader.events) == 0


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
