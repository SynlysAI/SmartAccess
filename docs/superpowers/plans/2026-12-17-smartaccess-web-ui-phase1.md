# SmartAccess Web UI 重构 · Phase 0+1（基础验证 + 纵切）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立"PyQt6 原生壳 + QWebEngineView 承载 React 前端 + 本地 FastAPI/WebSocket API 层"的完整骨架，并用新 UI 跑通"选择工作流 → 开始 → 停止/确认 → 看日志"与"系统设置/检查更新"两条闭环。

**Architecture:** Python 进程内启动 uvicorn（只绑 127.0.0.1，随机端口 + Bearer token），`runtime/api/` 下按资源分组的 FastAPI 路由把 `RuntimeFacade` 暴露为 REST；`EventHub` 订阅 `EventBus` 并经 WebSocket 广播；`ConfirmationBroker` 作为人工确认中枢供原生弹窗与网页共同回应。`frontend/` 是独立 Vite + React 19 + TS + Tailwind 4 工程，开发时在浏览器热更新，生产由 Python 提供静态文件、`QWebEngineView` 加载。原生壳 `desktop/web_window.py` 只负责窗口、托盘、悬浮条、置顶弹窗、文件选择、退出确认。

**Tech Stack:** Python 3.12 / FastAPI 0.137 / uvicorn 0.49 / pydantic 2 / PyQt6 6.11 + PyQt6-WebEngine / Nuitka 4.3；React 19 / TypeScript 5.8 / Vite 7 / Tailwind CSS 4 / radix-ui / lucide-react / zustand / react-router 7 / Vitest。

**Spec:** `docs/superpowers/specs/2026-12-17-smartaccess-web-ui-design.md`

> 本计划只覆盖 spec 的 Phase 0 与 Phase 1（见 spec §13）。Phase 2（设备接入/工作流/模板页）、Phase 3（概览/采集/登录网页化/原生弹窗重绘）、Phase 4（切换与清理）各自另出计划。

## Global Constraints

- 分支 `feature/web-ui`；提交信息中文、标题 + 要点列表、不带任何 AI 共同编辑字样。
- 不改动 `runtime/`、`shared/`、`data_collection/` 的业务逻辑；允许的例外只有 spec §5.7（截图结构化返回）。
- Python 代码遵循 PEP8 与 CLAUDE.md 的注释规范（功能注释 + Args/Returns），类内未用到 `self` 的方法用 `@staticmethod`，全局常量大写。
- API 只绑定 `127.0.0.1`；非 dev 模式下所有 `/api/*`（含 WS）必须携带 Bearer token；`Host` 头必须是 `127.0.0.1`/`localhost`/`[::1]`。
- 响应错误统一 `{"detail": "<中文>"}`；枚举值原样输出字符串；时间 ISO 8601 带时区。
- 前端 TypeScript strict，禁止 `any`；UI 文案直接写中文；只做浅色主题；设计 token 只在 `frontend/src/styles/tokens.css` 定义。
- 过渡期 `SMARTACCESS_UI=web|qt` 切换（默认 `qt`），旧 PyQt 页面代码本阶段不删除、不修改行为。
- 测试范围：API 契约测试（pytest + TestClient）与前端纯逻辑（Vitest）；不写 UI 渲染测试。
- 不运行任何 `rm -rf`；临时文件用 pytest `tmp_path`。

## Review Focus

1. **token 缺失/错误但 Host 合法**：应返回 401 且不执行任何 facade 副作用（Task 4 测试覆盖）。
2. **WS 在 token 错误时**：应关闭连接，且不得注册到 EventHub（Task 5 测试）。
3. **facade 尚未装配（503）时前端进入**：`/bootstrap` 必须仍能返回且 `runtime_ready=false`，其余 facade 路由返回 503 而不是 500（Task 4 测试）。
4. **运行线程阻塞在确认上时应用退出**：`broker.resolve_all(False)` 必须解除阻塞，否则进程无法退出（Task 3 测试）。
5. **截图失败原因**：API 必须把 `CaptureOutcome.error` 原样返回给前端，而不是吞成 `png=null`（Task 8 测试）。

---

### Task 1: 计划入库与依赖准备

**Files:**
- Create: `docs/superpowers/plans/2026-12-17-smartaccess-web-ui-phase1.md`（本文件）
- Modify: `pyproject.toml`（`desktop` extra 增加 `PyQt6-WebEngine`）
- Modify: `.gitignore`

- [ ] **Step 1: 在 .venv 安装 PyQt6-WebEngine 并确认版本匹配**

Run:
```powershell
.\.venv\Scripts\python.exe -m pip install "PyQt6-WebEngine>=6.6,<7"
.\.venv\Scripts\python.exe -c "import PyQt6.QtWebEngineWidgets; print('ok')"
```
Expected: 打印 `ok`，无 ImportError。

- [ ] **Step 2: 更新 pyproject.toml 的 desktop extra**

```toml
desktop = [
  "PyQt6>=6.6,<7",
  "PyQt6-WebEngine>=6.6,<7",
]
```

- [ ] **Step 3: .gitignore 增加前端产物**

```gitignore
frontend/node_modules/
frontend/dist/
```

- [ ] **Step 4: 提交**

```bash
git add docs/superpowers/plans/2026-12-17-smartaccess-web-ui-phase1.md pyproject.toml .gitignore
git commit -m "新增 Web UI 重构 Phase 0+1 实施计划并引入 PyQt6-WebEngine 依赖

- 拆分为基础验证与纵切两个阶段的任务清单
- desktop 可选依赖增加 PyQt6-WebEngine
- 忽略前端 node_modules 与构建产物"
```

---

### Task 2: 截图结构化返回（CaptureOutcome）

**Files:**
- Modify: `src/smartaccess/runtime/application/ports.py`
- Modify: `src/smartaccess/runtime/adapters/window_scanner.py`（`capture_metadata` 之后）
- Modify: `src/smartaccess/runtime/adapters/automation_stub.py`（`capture_windows` 之后）
- Modify: `src/smartaccess/runtime/adapters/win32_automation.py`（import 区与 `capture_windows` 之后）
- Modify: `src/smartaccess/runtime/application/facade.py:201-229`
- Test: `tests/integration/test_capture_outcome.py`

**Interfaces:**
- Produces: `CaptureOutcome(png: bytes|None, metadata: dict[str,int], error: str, stub: bool)`；`facade.capture_window_detailed(hwnd) -> CaptureOutcome`、`facade.capture_windows_detailed(hwnds) -> CaptureOutcome`；`window_scanner.capture_window_detailed / capture_windows_detailed`。

- [ ] **Step 1: 写失败测试**

`tests/integration/test_capture_outcome.py`:
```python
"""截图结构化返回测试。"""

from __future__ import annotations

from pathlib import Path

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.adapters import window_scanner
from smartaccess.shared.config.settings import AppSettings


def test_stub_provider_marks_outcome_as_stub(tmp_path: Path) -> None:
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path))
    single = facade.capture_window_detailed(101)
    joined = facade.capture_windows_detailed([101, 102])
    assert single.stub is True and single.png is None and single.error == ""
    assert joined.stub is True and joined.png is None


def test_window_scanner_outcome_carries_metadata(monkeypatch) -> None:
    monkeypatch.setattr(window_scanner, "capture_window", lambda hwnd: b"png-bytes")
    monkeypatch.setattr(
        window_scanner,
        "capture_metadata",
        lambda: {"origin_x": 3, "origin_y": 4, "width": 10, "height": 20},
    )
    outcome = window_scanner.capture_window_detailed(1)
    assert outcome.png == b"png-bytes"
    assert outcome.metadata["width"] == 10
    assert outcome.error == ""


def test_window_scanner_outcome_reports_error(monkeypatch) -> None:
    monkeypatch.setattr(window_scanner, "capture_windows", lambda hwnds: None)
    monkeypatch.setattr(
        window_scanner, "capture_error_reason", lambda: "GDI_FAILED"
    )
    outcome = window_scanner.capture_windows_detailed([1])
    assert outcome.png is None
    assert outcome.error == "GDI_FAILED"
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/integration/test_capture_outcome.py -v`
Expected: 3 个 FAIL（`AttributeError: 'RuntimeFacade' object has no attribute 'capture_window_detailed'` 等）。

- [ ] **Step 3: ports.py 新增 CaptureOutcome 与协议方法**

在 `Screenshot` 数据类之后追加：
```python
@dataclass(slots=True)
class CaptureOutcome:
    """一次窗口截图的结构化结果。

    Attributes:
        png: PNG 字节；失败或模拟模式为 None。
        metadata: 截图画布元数据（原点、窗口位置、尺寸）。
        error: 失败原因；成功时为空字符串。
        stub: 是否为模拟提供者返回的占位结果。
    """

    png: bytes | None = None
    metadata: dict[str, int] = field(default_factory=dict)
    error: str = ""
    stub: bool = False
```
把 `from dataclasses import dataclass` 改为 `from dataclasses import dataclass, field`。在 `AutomationProvider` 协议的 `capture_windows` 之后追加：
```python
    def capture_window_detailed(self, hwnd: int) -> CaptureOutcome:
        """按窗口句柄截图并返回结构化结果。"""

    def capture_windows_detailed(self, hwnds: list[int]) -> CaptureOutcome:
        """按多个窗口的屏幕联合区域截图并返回结构化结果。"""
```

- [ ] **Step 4: window_scanner.py 新增结构化入口**

在 `capture_metadata()` 之后追加：
```python
def capture_window_detailed(hwnd: int) -> CaptureOutcome:
    """按窗口句柄截图并返回结构化结果。

    Args:
        hwnd: 窗口句柄。

    Returns:
        截图结构化结果。
    """

    return _to_outcome(capture_window(hwnd))


def capture_windows_detailed(hwnds: list[int]) -> CaptureOutcome:
    """按多个窗口的屏幕联合区域截图并返回结构化结果。

    Args:
        hwnds: 参与联合截图的窗口句柄列表。

    Returns:
        截图结构化结果。
    """

    return _to_outcome(capture_windows(hwnds))


def _to_outcome(data: bytes | None) -> CaptureOutcome:
    """把模块级截图状态收拢为结构化结果。

    Args:
        data: 截图字节；失败为 None。

    Returns:
        截图结构化结果。
    """

    if data is None:
        return CaptureOutcome(png=None, metadata={}, error=capture_error_reason())
    return CaptureOutcome(png=data, metadata=capture_metadata(), error="")
```
并在 import 区加入 `from smartaccess.runtime.application.ports import CaptureOutcome`（与现有 `WindowInfo` 导入同组）。

- [ ] **Step 5: automation_stub.py 与 win32_automation.py 实现**

`automation_stub.py` 在 `capture_windows` 之后追加：
```python
    @staticmethod
    def capture_window_detailed(hwnd: int) -> CaptureOutcome:
        """返回模拟截图的结构化结果。

        Args:
            hwnd: 窗口句柄。

        Returns:
            标记为 stub 的空结果。
        """

        return CaptureOutcome(stub=True)

    @staticmethod
    def capture_windows_detailed(hwnds: list[int]) -> CaptureOutcome:
        """返回模拟多窗口截图的结构化结果。

        Args:
            hwnds: 窗口句柄列表。

        Returns:
            标记为 stub 的空结果。
        """

        return CaptureOutcome(stub=True)
```
`win32_automation.py`：在 `from .window_scanner import (...)` 中追加 `capture_window_detailed as _capture_real_window_detailed, capture_windows_detailed as _capture_real_windows_detailed`，并在 `capture_windows` 之后追加：
```python
    @staticmethod
    def capture_window_detailed(hwnd: int) -> CaptureOutcome:
        """按句柄截取窗口图像并返回结构化结果。"""

        Win32AutomationProvider._restore_and_focus_window(hwnd)
        return _capture_real_window_detailed(hwnd)

    @staticmethod
    def capture_windows_detailed(hwnds: list[int]) -> CaptureOutcome:
        """按多个窗口的屏幕联合区域截图并返回结构化结果。

        Args:
            hwnds: 窗口句柄列表。

        Returns:
            截图结构化结果。
        """

        for hwnd in hwnds:
            Win32AutomationProvider._restore_and_focus_window(hwnd)
        return _capture_real_windows_detailed(hwnds)
```
两个文件的 import 区补 `CaptureOutcome`（与 `WindowInfo` 同组）。

- [ ] **Step 6: facade.py 暴露 detailed 方法**

在 `capture_windows` 之后追加（import 区补 `CaptureOutcome`）：
```python
    def capture_window_detailed(self, hwnd: int) -> CaptureOutcome:
        """截取指定窗口并返回结构化结果。

        Args:
            hwnd: 窗口句柄。

        Returns:
            截图结构化结果。
        """

        method = getattr(self._automation, "capture_window_detailed", None)
        if callable(method):
            return method(hwnd)
        return CaptureOutcome(png=self.capture_window(hwnd))

    def capture_windows_detailed(self, hwnds: list[int]) -> CaptureOutcome:
        """截取多个窗口的联合区域并返回结构化结果。

        Args:
            hwnds: 窗口句柄列表。

        Returns:
            截图结构化结果。
        """

        method = getattr(self._automation, "capture_windows_detailed", None)
        if callable(method):
            return method(hwnds)
        if len(hwnds) == 1:
            return self.capture_window_detailed(hwnds[0])
        return CaptureOutcome(png=None, error="当前自动化提供者不支持多窗口截图")
```

- [ ] **Step 7: 运行测试通过**

Run: `.venv\Scripts\python.exe -m pytest tests/integration/test_capture_outcome.py tests/runtime/test_win32_automation.py -v`
Expected: 全部 PASS。

- [ ] **Step 8: 提交**

```bash
git add src/smartaccess/runtime/application/ports.py src/smartaccess/runtime/application/facade.py src/smartaccess/runtime/adapters/window_scanner.py src/smartaccess/runtime/adapters/automation_stub.py src/smartaccess/runtime/adapters/win32_automation.py tests/integration/test_capture_outcome.py
git commit -m "截图返回结构化结果，替代模块级全局状态读取

- 新增 CaptureOutcome 与 capture_window_detailed/capture_windows_detailed
- Win32 与 stub 提供者实现结构化截图
- facade 暴露结构化截图方法并兼容旧提供者"
```

---

### Task 3: ConfirmationBroker 人工确认中枢

**Files:**
- Create: `src/smartaccess/runtime/confirmation.py`
- Test: `tests/integration/test_confirmation_broker.py`

**Interfaces:**
- Consumes: `ConfirmRequest(session_id, step_id, reason, incident_type)`（`runtime/orchestration/orchestrator.py:49-56`）。
- Produces: `PendingConfirmation(session_id, step_id, reason, incident_type, requested_at).to_dict()`；`ConfirmationBroker.handler(request) -> bool`、`resolve(session_id, step_id, confirmed) -> bool`、`resolve_all(confirmed=False) -> int`、`pending() -> list[PendingConfirmation]`、`subscribe(listener: Callable[[str, PendingConfirmation], None]) -> Callable[[], None]`；listener 第二参数 kind ∈ `{"pending", "resolved"}`。

- [ ] **Step 1: 写失败测试**

`tests/integration/test_confirmation_broker.py`:
```python
"""人工确认中枢测试。"""

from __future__ import annotations

import threading

from smartaccess.runtime.confirmation import ConfirmationBroker
from smartaccess.runtime.orchestration.orchestrator import ConfirmRequest


def test_handler_blocks_until_resolved() -> None:
    broker = ConfirmationBroker()
    seen: list[tuple[str, str]] = []
    broker.subscribe(lambda kind, pending: seen.append((kind, pending.step_id)))
    results: list[bool] = []

    thread = threading.Thread(
        target=lambda: results.append(
            broker.handler(ConfirmRequest("run_1", "step_1", "请确认", None))
        )
    )
    thread.start()
    assert thread.is_alive()
    assert [p.step_id for p in broker.pending()] == ["step_1"]

    assert broker.resolve("run_1", "step_1", True) is True
    thread.join(timeout=5)
    assert results == [True]
    assert broker.pending() == []
    assert seen == [("pending", "step_1"), ("resolved", "step_1")]


def test_resolve_without_pending_returns_false() -> None:
    broker = ConfirmationBroker()
    assert broker.resolve("run_x", "step_x", True) is False


def test_resolve_all_unblocks_every_waiter() -> None:
    broker = ConfirmationBroker()
    results: list[bool] = []
    threads = [
        threading.Thread(
            target=lambda index=index: results.append(
                broker.handler(ConfirmRequest(f"run_{index}", "step", "r", None))
            )
        )
        for index in range(3)
    ]
    for thread in threads:
        thread.start()
    assert len(broker.pending()) == 3
    assert broker.resolve_all(False) == 3
    for thread in threads:
        thread.join(timeout=5)
    assert results == [False, False, False]
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/integration/test_confirmation_broker.py -v`
Expected: ModuleNotFoundError `smartaccess.runtime.confirmation`。

- [ ] **Step 3: 实现 ConfirmationBroker**

`src/smartaccess/runtime/confirmation.py`:
```python
"""人工确认中枢：运行线程、原生弹窗与网页共同使用。"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from smartaccess.runtime.orchestration.orchestrator import ConfirmRequest
from smartaccess.shared.logging import get_logger

ConfirmationListener = Callable[["PendingConfirmation", str], None]


@dataclass(frozen=True, slots=True)
class PendingConfirmation:
    """一条等待人工回应的确认请求。"""

    session_id: str
    step_id: str
    reason: str
    incident_type: str | None
    requested_at: str

    def to_dict(self) -> dict:
        """返回可序列化字典。"""

        return {
            "session_id": self.session_id,
            "step_id": self.step_id,
            "reason": self.reason,
            "incident_type": self.incident_type,
            "requested_at": self.requested_at,
        }


@dataclass(slots=True)
class _Waiter:
    """运行线程等待确认用的信号。"""

    pending: PendingConfirmation
    event: threading.Event
    result: bool = False


class ConfirmationBroker:
    """登记人工确认请求并在回应后唤醒运行线程。"""

    def __init__(self) -> None:
        """初始化确认中枢。"""

        self._lock = threading.Lock()
        self._waiters: dict[tuple[str, str], _Waiter] = {}
        self._listeners: list[ConfirmationListener] = []
        self._logger = get_logger()

    def handler(self, request: ConfirmRequest) -> bool:
        """运行线程调用的确认处理器：登记请求并阻塞到被回应。

        Args:
            request: 确认请求。

        Returns:
            用户是否确认继续。
        """

        pending = PendingConfirmation(
            session_id=request.session_id,
            step_id=request.step_id,
            reason=request.reason,
            incident_type=request.incident_type,
            requested_at=datetime.now(timezone.utc).isoformat(),
        )
        waiter = _Waiter(pending=pending, event=threading.Event())
        key = (request.session_id, request.step_id)
        with self._lock:
            self._waiters[key] = waiter
        self._notify(waiter.pending, "pending")
        waiter.event.wait()
        with self._lock:
            self._waiters.pop(key, None)
        return waiter.result

    def resolve(self, session_id: str, step_id: str, confirmed: bool) -> bool:
        """回应用户对指定步骤的确认。

        Args:
            session_id: 运行会话 ID。
            step_id: 步骤 ID。
            confirmed: 是否确认继续。

        Returns:
            找到待确认请求并完成回应时返回 True。
        """

        with self._lock:
            waiter = self._waiters.get((session_id, step_id))
            if waiter is None:
                return False
            waiter.result = bool(confirmed)
            waiter.event.set()
        self._notify(waiter.pending, "resolved")
        self._logger.info(
            "人工确认已回应: session=%s step=%s confirmed=%s",
            session_id,
            step_id,
            confirmed,
        )
        return True

    def resolve_all(self, confirmed: bool = False) -> int:
        """回应全部待确认请求，用于应用退出前解除运行线程阻塞。

        Args:
            confirmed: 统一回应值。

        Returns:
            被回应的请求数量。
        """

        with self._lock:
            waiters = list(self._waiters.values())
            for waiter in waiters:
                waiter.result = bool(confirmed)
                waiter.event.set()
        for waiter in waiters:
            self._notify(waiter.pending, "resolved")
        return len(waiters)

    def pending(self) -> list[PendingConfirmation]:
        """返回当前待确认请求列表。"""

        with self._lock:
            return [waiter.pending for waiter in self._waiters.values()]

    def subscribe(self, listener: ConfirmationListener) -> Callable[[], None]:
        """订阅确认请求状态变化。

        Args:
            listener: 回调，参数为请求与变化类型（pending/resolved）。

        Returns:
            取消订阅函数。
        """

        with self._lock:
            self._listeners.append(listener)

        def _unsubscribe() -> None:
            """取消当前订阅。"""

            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return _unsubscribe

    def _notify(self, pending: PendingConfirmation, kind: str) -> None:
        """通知所有订阅者，单个订阅者异常不中断。"""

        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(pending, kind)
            except Exception:  # noqa: BLE001 - 订阅者异常不能中断确认流程
                self._logger.exception("确认订阅者处理失败: kind=%s", kind)
```

- [ ] **Step 4: 运行测试通过**

Run: `.venv\Scripts\python.exe -m pytest tests/integration/test_confirmation_broker.py -v`
Expected: 3 个 PASS。

- [ ] **Step 5: 提交**

```bash
git add src/smartaccess/runtime/confirmation.py tests/integration/test_confirmation_broker.py
git commit -m "新增人工确认中枢 ConfirmationBroker

- 运行线程经 handler 登记请求并阻塞等待回应
- resolve/resolve_all 唤醒运行线程，支持原生弹窗与网页双入口
- 提供订阅接口供 WebSocket 与原生壳跟踪状态"
```

---

### Task 4: ApiServer 骨架（应用、守卫、错误、静态文件、bootstrap）

**Files:**
- Create: `src/smartaccess/runtime/api/__init__.py`（已有包，追加导出）
- Create: `src/smartaccess/runtime/api/app.py`
- Create: `src/smartaccess/runtime/api/server.py`
- Create: `src/smartaccess/runtime/api/paths.py`
- Create: `src/smartaccess/runtime/api/errors.py`
- Create: `src/smartaccess/runtime/api/deps.py`
- Create: `src/smartaccess/runtime/api/schemas.py`（本任务只放序列化助手）
- Create: `src/smartaccess/runtime/api/app_info.py`
- Create: `tests/api/__init__.py`、`tests/api/conftest.py`
- Test: `tests/api/test_app_guard.py`

**Interfaces:**
- Produces: `create_app(*, token: str, dev: bool = False, static_dir: Path | None = None, trusted_hosts: tuple[str, ...] = DEFAULT_TRUSTED_HOSTS, subscribe: Callable[[Subscriber], Callable[[], None]] | None = None) -> FastAPI`；`attach_runtime(app, *, settings, facade, broker, shell)`；`ApiServer(app).start() -> int` / `.stop()`；`status_to_dict(RuntimeStatus) -> dict`；`resolve_static_dir() -> Path`。
- `app.state` 约定：`token, dev, static_dir, hub, settings, facade, broker, shell`。

- [ ] **Step 1: 写测试夹具与失败测试**

`tests/api/conftest.py`:
```python
"""API 契约测试公共夹具。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.api.app import create_app
from smartaccess.runtime.api.deps import attach_runtime
from smartaccess.runtime.api.shell_bridge import BrowserShellBridge
from smartaccess.runtime.confirmation import ConfirmationBroker
from smartaccess.shared.config.settings import AppSettings

TOKEN = "test-token"
TRUSTED = ("testserver", "127.0.0.1", "localhost")


@pytest.fixture
def settings(tmp_path: Path) -> AppSettings:
    return AppSettings(workspace_dir=tmp_path)


@pytest.fixture
def facade(settings: AppSettings):
    return build_runtime_facade(settings)


@pytest.fixture
def broker() -> ConfirmationBroker:
    return ConfirmationBroker()


@pytest.fixture
def app(settings, facade, broker, tmp_path: Path):
    application = create_app(
        token=TOKEN,
        static_dir=tmp_path / "static",
        trusted_hosts=TRUSTED,
        subscribe=facade.subscribe,
    )
    attach_runtime(
        application,
        settings=settings,
        facade=facade,
        broker=broker,
        shell=BrowserShellBridge(),
    )
    return application


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth(client: TestClient) -> TestClient:
    client.headers.update({"Authorization": f"Bearer {TOKEN}"})
    return client
```

`tests/api/test_app_guard.py`:
```python
"""API 应用守卫与基础端点测试。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from smartaccess.runtime.api.app import create_app

from .conftest import TOKEN, TRUSTED

_HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def test_api_requires_token(client: TestClient) -> None:
    assert client.get("/api/bootstrap").status_code == 401


def test_bootstrap_reports_host_and_runtime(auth: TestClient) -> None:
    data = auth.get("/api/bootstrap").json()
    assert data["app_name"] == "SmartAccess"
    assert data["runtime_ready"] is True
    assert data["host"] == "browser"
    assert data["tray_available"] is False
    assert data["auth_required"] is False
    assert data["device_id"] == ""


def test_foreign_host_is_rejected(auth: TestClient) -> None:
    response = auth.get("/api/bootstrap", headers={"Host": "evil.example"})
    assert response.status_code == 400


def test_status_reports_providers(auth: TestClient) -> None:
    data = auth.get("/api/status").json()
    assert data["automation_provider"] == "stub"
    assert data["ocr_mode"] == "stub"
    assert data["workspace_dir"]


def test_facade_routes_return_503_before_runtime_ready(tmp_path: Path) -> None:
    application = create_app(token=TOKEN, static_dir=tmp_path, trusted_hosts=TRUSTED)
    with TestClient(application) as client:
        response = client.get("/api/status", headers=_HEADERS)
        assert response.status_code == 503
        bootstrap = client.get("/api/bootstrap", headers=_HEADERS).json()
        assert bootstrap["runtime_ready"] is False


def test_index_injects_token_meta(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text(
        "<html><head></head><body>x</body></html>", encoding="utf-8"
    )
    application = create_app(token=TOKEN, static_dir=tmp_path, trusted_hosts=TRUSTED)
    with TestClient(application) as client:
        html = client.get("/").text
    assert '<meta name="smartaccess-token" content="test-token">' in html


def test_index_without_build_returns_hint(tmp_path: Path) -> None:
    application = create_app(token=TOKEN, static_dir=tmp_path, trusted_hosts=TRUSTED)
    with TestClient(application) as client:
        response = client.get("/")
    assert response.status_code == 503
    assert "npm run build" in response.text


@pytest.mark.parametrize("host", ["127.0.0.1:7001", "localhost:1", "[::1]:9"])
def test_loopback_hosts_are_allowed(auth: TestClient, host: str) -> None:
    assert auth.get("/api/bootstrap", headers={"Host": host}).status_code == 200
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/api -v`
Expected: ImportError（`smartaccess.runtime.api.app` 不存在）。`tests/api/` 需要 `__init__.py`（空文件）以免与 `tests/station`等同名包冲突。

- [ ] **Step 3: 实现 errors.py / paths.py / schemas.py**

`src/smartaccess/runtime/api/errors.py`:
```python
"""统一错误响应。"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from smartaccess.runtime.application.ports import (
    PlatformOffline,
    TemplateVersionExists,
    TemplateVersionMissing,
)
from smartaccess.shared.logging import get_logger


def register(app: FastAPI) -> None:
    """为应用注册业务异常到 HTTP 状态码的映射。

    Args:
        app: FastAPI 应用。
    """

    @app.exception_handler(ValueError)
    async def _value_error(request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(RuntimeError)
    async def _runtime_error(request: Request, exc: RuntimeError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(FileNotFoundError)
    async def _not_found(request: Request, exc: FileNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(TemplateVersionMissing)
    async def _version_missing(request: Request, exc: TemplateVersionMissing):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(TemplateVersionExists)
    async def _version_exists(request: Request, exc: TemplateVersionExists):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(PlatformOffline)
    async def _offline(request: Request, exc: PlatformOffline):
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        get_logger().exception("API 处理失败: %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": f"服务器内部错误：{exc}"})
```
注意：`TemplateVersionMissing` 继承 `Exception`，但 Starlette 按类层级精确匹配最近的处理器，无需担心顺序。

`src/smartaccess/runtime/api/paths.py`:
```python
"""静态资源目录解析。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_WEB_DIR_ENV = "SMARTACCESS_WEB_DIR"


def resolve_static_dir() -> Path:
    """解析前端构建产物目录。

    优先级：环境变量 `SMARTACCESS_WEB_DIR` > 可执行文件同级 `frontend_dist`（Nuitka 打包）
    > 仓库 `frontend/dist`（开发）。

    Returns:
        静态目录路径；不存在时返回开发路径以便给出提示。
    """

    override = os.environ.get(_WEB_DIR_ENV)
    if override:
        return Path(override)
    candidates = [
        Path(sys.argv[0]).resolve().parent / "frontend_dist",
        Path(__file__).resolve().parents[4] / "frontend" / "dist",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[-1]
```

`src/smartaccess/runtime/api/schemas.py`（本任务先放序列化助手，后续任务追加请求模型）:
```python
"""API 请求模型与序列化助手。"""

from __future__ import annotations

from datetime import datetime

from smartaccess.runtime.application.facade import RuntimeStatus
from smartaccess.shared.events.bus import RuntimeEvent


def iso(value: datetime | None) -> str | None:
    """把时间转换为 ISO 8601 字符串。

    Args:
        value: 时间；为空时返回 None。

    Returns:
        ISO 字符串。
    """

    return value.isoformat() if value is not None else None


def status_to_dict(status: RuntimeStatus) -> dict:
    """序列化运行时状态。

    Args:
        status: 运行时状态。

    Returns:
        可 JSON 序列化的字典。
    """

    return {
        "workspace_dir": str(status.workspace_dir),
        "automation_provider": status.automation_provider,
        "ocr_mode": status.ocr_mode,
        "platform_provider": status.platform_provider,
        "ai_text_provider": status.ai_text_provider,
        "ai_vision_provider": status.ai_vision_provider,
    }


def event_to_dict(event: RuntimeEvent) -> dict:
    """序列化运行时事件。

    Args:
        event: 运行时事件。

    Returns:
        可 JSON 序列化的字典。
    """

    return {
        "name": str(event.name.value),
        "session_id": event.session_id,
        "payload": event.payload,
        "timestamp": iso(event.timestamp),
    }
```

- [ ] **Step 4: 实现 deps.py 与 app_info.py**

`src/smartaccess/runtime/api/deps.py`:
```python
"""从应用状态取出运行时依赖。"""

from __future__ import annotations

from fastapi import HTTPException, Request

from smartaccess.runtime.api.shell_bridge import ShellBridge
from smartaccess.runtime.confirmation import ConfirmationBroker
from smartaccess.shared.config.settings import AppSettings


def attach_runtime(app, *, settings, facade, broker, shell: ShellBridge) -> None:
    """把运行时依赖挂到应用状态。

    Args:
        app: FastAPI 应用。
        settings: 应用配置。
        facade: 运行时门面。
        broker: 人工确认中枢。
        shell: 原生壳桥接。
    """

    app.state.settings = settings
    app.state.facade = facade
    app.state.broker = broker
    app.state.shell = shell
    if facade is not None and broker is not None:
        facade.set_confirm_handler(broker.handler)


def get_facade(request: Request):
    """返回运行时门面；未装配时返回 503。"""

    facade = request.app.state.facade
    if facade is None:
        raise HTTPException(status_code=503, detail="运行时尚未就绪，请先完成登录")
    return facade


def get_settings(request: Request) -> AppSettings:
    """返回应用配置。"""

    return request.app.state.settings


def get_broker(request: Request) -> ConfirmationBroker:
    """返回人工确认中枢。"""

    return request.app.state.broker


def get_shell(request: Request) -> ShellBridge:
    """返回原生壳桥接。"""

    return request.app.state.shell
```

`src/smartaccess/runtime/api/app_info.py`:
```python
"""应用信息与运行时状态端点。"""

from __future__ import annotations

from fastapi import APIRouter, Request

from smartaccess import APP_NAME, RELEASE_CHANNEL, RELEASE_DATE, VERSION_DISPLAY, __version__
from smartaccess.runtime.api.deps import get_facade
from smartaccess.runtime.api.schemas import status_to_dict
from smartaccess.shared.config.settings import AppSettings

router = APIRouter(prefix="/api")


def _can_apply_update() -> bool:
    """判断是否运行在可覆盖的打包目录中（无 Qt 依赖，失败按 False 处理）。"""

    try:
        from smartaccess.desktop.shell.updater import can_apply_update

        return bool(can_apply_update())
    except Exception:  # noqa: BLE001 - 更新能力探测失败不应影响启动
        return False


@router.get("/bootstrap")
def bootstrap(request: Request) -> dict:
    """返回前端启动所需的应用信息。"""

    settings: AppSettings | None = request.app.state.settings
    shell = request.app.state.shell
    user = None
    if settings is not None:
        user = {
            "username": settings.speclabos_username,
            "role": settings.speclabos_user_role,
            "organization": settings.speclabos_user_organization,
        }
    return {
        "app_name": APP_NAME,
        "version": __version__,
        "version_display": VERSION_DISPLAY,
        "release_channel": RELEASE_CHANNEL,
        "release_date": RELEASE_DATE,
        "env_file_exists": AppSettings.env_file_exists(),
        "auth_required": False,
        "user": user,
        "runtime_ready": request.app.state.facade is not None,
        "tray_available": bool(shell is not None and shell.tray_available()),
        "can_apply_update": _can_apply_update(),
        "host": "browser" if shell is None else shell.host,
        "workspace_dir": str(settings.workspace_dir) if settings else "",
        "device_id": settings.device_id if settings else "",
    }


@router.get("/status")
def status(request: Request) -> dict:
    """返回运行时提供方状态摘要。"""

    return status_to_dict(get_facade(request).status())
```

- [ ] **Step 5: 实现 app.py 与 server.py，更新包 __init__**

`src/smartaccess/runtime/api/shell_bridge.py`（本任务只需空壳，Task 6 补全方法）:
```python
"""原生壳能力桥接协议与浏览器实现。"""

from __future__ import annotations

from typing import Protocol


class ShellUnavailable(RuntimeError):
    """当前运行环境不提供该原生能力。"""


class ShellBridge(Protocol):
    """网页调用原生壳能力的协议。"""

    host: str

    def tray_available(self) -> bool: ...

    def hide_to_tray(self) -> bool: ...

    def activate_window(self) -> None: ...

    def pick_path(self, *, kind: str, title: str, file_filter: str) -> str | None: ...

    def open_path(self, path: str) -> bool: ...

    def quit(self, force: bool) -> None: ...


class BrowserShellBridge:
    """浏览器开发模式：不提供原生能力。"""

    host = "browser"

    def tray_available(self) -> bool:
        return False

    def hide_to_tray(self) -> bool:
        return False

    def activate_window(self) -> None:
        return None

    def pick_path(self, *, kind: str, title: str, file_filter: str) -> str | None:
        raise ShellUnavailable("浏览器模式不支持系统文件对话框，请手动填写路径")

    def open_path(self, path: str) -> bool:
        import webbrowser

        return webbrowser.open(path)

    def quit(self, force: bool) -> None:
        return None
```

`src/smartaccess/runtime/api/ws.py` 的 `EventHub` 在 Task 5 实现；本任务 `app.py` 先引用占位类，因此 Task 4 与 Task 5 在同一次提交前完成。为避免占位，**Task 4 的 Step 5 只写 server.py，app.py 放到 Task 5 一起写**；本任务测试先保留为失败状态。

`src/smartaccess/runtime/api/server.py`:
```python
"""进程内 API 服务线程。"""

from __future__ import annotations

import socket
import threading
import time

import uvicorn
from fastapi import FastAPI

_STARTUP_TIMEOUT_SECONDS = 5.0


class ApiServer:
    """在守护线程中运行 uvicorn，只绑定 127.0.0.1。"""

    def __init__(self, app: FastAPI) -> None:
        """初始化 API 服务。

        Args:
            app: FastAPI 应用。
        """

        self._app = app
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    def start(self) -> int:
        """启动服务并等待监听就绪。

        Returns:
            实际监听端口。
        """

        self.port = _free_port()
        config = uvicorn.Config(
            self._app,
            host="127.0.0.1",
            port=self.port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(
            target=self._server.run, name="smartaccess-api", daemon=True
        )
        self._thread.start()
        _wait_for_port(self.port)
        return self.port

    def stop(self) -> None:
        """停止服务并等待线程退出（最多 3 秒）。"""

        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=3.0)
        self._server = None
        self._thread = None


def _free_port() -> int:
    """挑选一个当前空闲的本机回环端口。"""

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _wait_for_port(port: int) -> None:
    """轮询直到端口可连接或超时。

    Args:
        port: 端口。

    Raises:
        RuntimeError: 服务未在超时时间内监听。
    """

    deadline = time.monotonic() + _STARTUP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"本地 API 服务未能在 {_STARTUP_TIMEOUT_SECONDS}s 内启动")
```
`tests/api/test_server.py`:
```python
"""ApiServer 线程启动/停止测试。"""

from __future__ import annotations

import urllib.request

from smartaccess.runtime.api.app import create_app
from smartaccess.runtime.api.server import ApiServer

from .conftest import TOKEN


def test_server_serves_bootstrap(tmp_path) -> None:
    application = create_app(token=TOKEN, static_dir=tmp_path, trusted_hosts=("127.0.0.1", "localhost"))
    server = ApiServer(application)
    port = server.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/bootstrap",
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            assert response.status == 200
    finally:
        server.stop()
    assert server.port == port
```

- [ ] **Step 6: 提交**

```bash
git add src/smartaccess/runtime/api/paths.py src/smartaccess/runtime/api/errors.py src/smartaccess/runtime/api/schemas.py src/smartaccess/runtime/api/deps.py src/smartaccess/runtime/api/app_info.py src/smartaccess/runtime/api/shell_bridge.py src/smartaccess/runtime/api/server.py tests/api/__init__.py tests/api/conftest.py tests/api/test_server.py
git commit -m "新增本地 API 服务骨架

- ApiServer 在守护线程运行 uvicorn，仅绑定 127.0.0.1
- 统一业务异常到 HTTP 状态码映射与运行时依赖挂载
- bootstrap/status 端点与 ShellBridge 协议及浏览器实现"
```
（`tests/api/test_app_guard.py` 随 Task 5 一起提交，因为它依赖 app.py。）

---

### Task 5: 应用装配、请求守卫与 WebSocket 事件中枢

**Files:**
- Create: `src/smartaccess/runtime/api/ws.py`
- Create: `src/smartaccess/runtime/api/app.py`
- Modify: `src/smartaccess/runtime/api/__init__.py`
- Test: `tests/api/test_app_guard.py`（Task 4 已写）、`tests/api/test_ws.py`

**Interfaces:**
- Produces: `EventHub.start(subscribe) -> stop`、`publish(message: dict)`（任意线程）、`register/unregister(websocket)`；WS 消息：`{"type":"snapshot","sessions":[...],"confirmations":[...],"runtime_status":{...}|null}`、`{"type":"event","event":{name,session_id,payload,timestamp}}`、`{"type":"confirmation.pending"|"confirmation.resolved","request":{...},"confirmed"?:bool}`。

- [ ] **Step 1: 写 WS 失败测试**

`tests/api/test_ws.py`:
```python
"""WebSocket 事件中枢测试。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from smartaccess.runtime.orchestration.orchestrator import ConfirmRequest

from .conftest import TOKEN


def _ws_url() -> str:
    return f"/api/ws?token={TOKEN}"


def test_ws_rejects_wrong_token(app) -> None:
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as excinfo:
            with client.websocket_connect("/api/ws?token=wrong") as ws:
                ws.receive_json()
        assert excinfo.value.code == 4401
        assert app.state.hub.client_count == 0


def test_ws_sends_snapshot_then_events(client: TestClient, facade) -> None:
    with client.websocket_connect(_ws_url()) as ws:
        snapshot = ws.receive_json()
        assert snapshot["type"] == "snapshot"
        assert snapshot["sessions"] == []
        assert snapshot["confirmations"] == []
        assert snapshot["runtime_status"]["automation_provider"] == "stub"
        facade._event_bus.emit("run.started", session_id="run_x")  # noqa: SLF001 - 测试直接发布事件
        message = ws.receive_json()
        assert message["type"] == "event"
        assert message["event"]["name"] == "run.started"
        assert message["event"]["session_id"] == "run_x"


def test_ws_broadcasts_confirmation_lifecycle(client: TestClient, broker) -> None:
    with client.websocket_connect(_ws_url()) as ws:
        ws.receive_json()
        thread = threading.Thread(
            target=broker.handler,
            args=(ConfirmRequest("run_1", "step_1", "请确认", None),),
        )
        thread.start()
        message = ws.receive_json()
        assert message["type"] == "confirmation.pending"
        assert message["request"]["step_id"] == "step_1"
        assert broker.resolve("run_1", "step_1", True) is True
        resolved = ws.receive_json()
        assert resolved["type"] == "confirmation.resolved"
        assert resolved["confirmed"] is True
        thread.join(timeout=5)
```
文件顶部 import：`import threading`、`import pytest`、`from fastapi.testclient import TestClient`、`from starlette.websockets import WebSocketDisconnect`、`from smartaccess.runtime.orchestration.orchestrator import ConfirmRequest`、`from .conftest import TOKEN`。

- [ ] **Step 2: 运行确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/api/test_app_guard.py tests/api/test_ws.py -v`
Expected: ImportError `smartaccess.runtime.api.app`。

- [ ] **Step 3: 实现 EventHub 与 WS 端点**

`src/smartaccess/runtime/api/ws.py`:
```python
"""WebSocket 事件中枢。"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from smartaccess.runtime.api.schemas import event_to_dict, session_to_dict, status_to_dict
from smartaccess.shared.events.bus import RuntimeEvent, Subscriber
from smartaccess.shared.logging import get_logger

WS_UNAUTHORIZED_CODE = 4401


class EventHub:
    """把任意线程产生的事件安全地广播到所有 WebSocket 客户端。"""

    def __init__(self) -> None:
        """初始化事件中枢。"""

        self._clients: set[WebSocket] = set()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[dict] | None = None
        self._pump: asyncio.Task | None = None
        self._unsubscribe: Callable[[], None] | None = None
        self._logger = get_logger()

    @property
    def client_count(self) -> int:
        """当前连接数。"""

        with self._lock:
            return len(self._clients)

    def start(
        self, subscribe: Callable[[Subscriber], Callable[[], None]] | None
    ) -> Callable[[], None]:
        """在事件循环线程中启动泵任务并订阅事件总线。

        Args:
            subscribe: 事件总线订阅函数（如 `facade.subscribe`）；为空时只支持 publish。

        Returns:
            停止函数。
        """

        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()
        self._pump = self._loop.create_task(self._drain())
        if subscribe is not None:
            self._unsubscribe = subscribe(self._on_event)
        return self.stop

    def stop(self) -> None:
        """停止泵任务并取消订阅。"""

        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self._pump is not None:
            self._pump.cancel()
            self._pump = None

    def publish(self, message: dict) -> None:
        """从任意线程投递一条消息给所有客户端。

        Args:
            message: 可 JSON 序列化的消息。
        """

        if self._loop is None or self._queue is None:
            return
        try:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, message)
        except RuntimeError:  # 事件循环已关闭
            self._logger.debug("事件循环已关闭，丢弃消息: %s", message.get("type"))

    def _on_event(self, event: RuntimeEvent) -> None:
        """事件总线回调（发布线程）。"""

        self.publish({"type": "event", "event": event_to_dict(event)})

    async def _drain(self) -> None:
        """串行地把队列消息广播给所有客户端。"""

        assert self._queue is not None
        while True:
            message = await self._queue.get()
            with self._lock:
                clients = list(self._clients)
            for websocket in clients:
                try:
                    await websocket.send_json(message)
                except Exception:  # noqa: BLE001 - 单个客户端断开不影响其他客户端
                    self.unregister(websocket)

    def register(self, websocket: WebSocket) -> None:
        """登记客户端连接。"""

        with self._lock:
            self._clients.add(websocket)

    def unregister(self, websocket: WebSocket) -> None:
        """移除客户端连接。"""

        with self._lock:
            self._clients.discard(websocket)


def register_ws_routes(app: FastAPI) -> None:
    """给应用挂载 WebSocket 端点。

    Args:
        app: FastAPI 应用。
    """

    @app.websocket("/api/ws")
    async def events_socket(websocket: WebSocket, token: str = "") -> None:
        """推送快照后持续广播运行时事件。"""

        if not websocket.app.state.dev and token != websocket.app.state.token:
            await websocket.close(code=WS_UNAUTHORIZED_CODE)
            return
        await websocket.accept()
        hub: EventHub = websocket.app.state.hub
        await websocket.send_json(_snapshot(websocket.app))
        hub.register(websocket)
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            hub.unregister(websocket)


def _snapshot(app: FastAPI) -> dict:
    facade = app.state.facade
    sessions = (
        [session_to_dict(session) for session in facade.recent_sessions(50)]
        if facade is not None
        else []
    )
    broker = app.state.broker
    confirmations = (
        [pending.to_dict() for pending in broker.pending()]
        if broker is not None
        else []
    )
    status = status_to_dict(facade.status()) if facade is not None else None
    return {
        "type": "snapshot",
        "sessions": sessions,
        "confirmations": confirmations,
        "runtime_status": status,
    }
```
在 `schemas.py` 追加：
```python
def session_to_dict(session: RunSession) -> dict:
    """序列化运行会话。

    Args:
        session: 运行会话。

    Returns:
        可 JSON 序列化的字典。
    """

    return {
        "session_id": session.session_id,
        "workflow_id": session.workflow_id,
        "workflow_name": session.workflow_name,
        "device_id": session.device_id,
        "author": session.author,
        "template_id": session.template_id,
        "template_version": session.template_version,
        "status": str(session.status.value),
        "steps": [
            {"step_id": step.step_id, "action": step.action, "status": str(step.status.value)}
            for step in session.steps
        ],
        "emitted_events": list(session.emitted_events),
        "trigger_source": session.trigger_source,
    }
```
import 区加 `from smartaccess.runtime.domain.run_session import RunSession`。

- [ ] **Step 4: 实现 app.py**

`src/smartaccess/runtime/api/app.py`:
```python
"""SmartAccess 本地 API 应用装配。"""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from smartaccess import __version__
from smartaccess.runtime.api import errors
from smartaccess.runtime.api.app_info import router as app_info_router
from smartaccess.runtime.api.paths import resolve_static_dir
from smartaccess.runtime.api.ws import EventHub, register_ws_routes
from smartaccess.shared.events.bus import Subscriber

DEFAULT_TRUSTED_HOSTS = ("127.0.0.1", "localhost", "[::1]")
_TOKEN_META = '<meta name="smartaccess-token" content="{token}">'
_MISSING_BUILD_HTML = (
    "<h1>SmartAccess</h1>"
    "<p>前端尚未构建：请在 frontend/ 目录执行 <code>npm run build</code>。</p>"
)


def create_app(
    *,
    token: str,
    dev: bool = False,
    static_dir: Path | None = None,
    trusted_hosts: tuple[str, ...] = DEFAULT_TRUSTED_HOSTS,
    subscribe: Callable[[Subscriber], Callable[[], None]] | None = None,
) -> FastAPI:
    """创建本地 API 应用。

    Args:
        token: 本地访问令牌。
        dev: 开发模式；为 True 时跳过令牌校验。
        static_dir: 前端静态目录；为空时自动解析。
        trusted_hosts: 允许的 Host 头主机名。
        subscribe: 事件总线订阅函数。

    Returns:
        FastAPI 应用。
    """

    static_dir = static_dir if static_dir is not None else resolve_static_dir()
    hub = EventHub()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stop = hub.start(subscribe)
        yield
        stop()

    app = FastAPI(
        title="SmartAccess",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.token = token
    app.state.dev = dev
    app.state.static_dir = static_dir
    app.state.hub = hub
    app.state.settings = None
    app.state.facade = None
    app.state.broker = None
    app.state.shell = None

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable) -> Response:
        host = request.headers.get("host", "")
        if not _host_allowed(host, trusted_hosts):
            return JSONResponse(status_code=400, content={"detail": "请求来源不被允许"})
        if request.url.path.startswith("/api/") and not dev:
            if _bearer(request) != token:
                return JSONResponse(status_code=401, content={"detail": "未授权的本地请求"})
        return await call_next(request)

    errors.register(app)
    app.include_router(app_info_router)
    register_ws_routes(app)

    @app.get("/", include_in_schema=False)
    async def index() -> HTMLResponse:
        index_file = static_dir / "index.html"
        if not index_file.is_file():
            return HTMLResponse(_MISSING_BUILD_HTML, status_code=503, media_type="text/html")
        html = index_file.read_text(encoding="utf-8").replace(
            "</head>", _TOKEN_META.format(token=token) + "</head>", 1
        )
        return HTMLResponse(html)

    if static_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(static_dir), html=False), name="static")
    return app


def new_token() -> str:
    """生成一次性本地访问令牌。"""

    return secrets.token_urlsafe(24)


def _bearer(request: Request) -> str:
    """读取 Authorization: Bearer 或 query 中的 token。"""

    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.query_params.get("token", "")


def _host_allowed(host: str, trusted: tuple[str, ...]) -> bool:
    """判断 Host 头是否为受信任的回环地址。"""

    name = host.strip().lower()
    if not name:
        return False
    if name.startswith("["):
        name = name[: name.find("]") + 1]
    else:
        name = name.split(":", 1)[0]
    return name in trusted
```
import 区补 `from starlette.responses import Response`。

`src/smartaccess/runtime/api/__init__.py` 追加：
```python
from smartaccess.runtime.api.app import create_app, new_token
from smartaccess.runtime.api.server import ApiServer

__all__ = ["ApiServer", "create_app", "new_token"]
```
（保留文件内原有的 `create_edge_app` 等导出。）

- [ ] **Step 5: 运行测试通过**

Run: `.venv\Scripts\python.exe -m pytest tests/api -v`
Expected: 全部 PASS（含 Task 4 的 server 测试）。

- [ ] **Step 6: 提交**

```bash
git add src/smartaccess/runtime/api/app.py src/smartaccess/runtime/api/ws.py src/smartaccess/runtime/api/schemas.py src/smartaccess/runtime/api/__init__.py tests/api/test_app_guard.py tests/api/test_ws.py
git commit -m "新增应用装配、请求守卫与 WebSocket 事件中枢

- Host 白名单与 Bearer token 守卫，index.html 注入 token meta
- EventHub 把任意线程的事件广播到所有 WebSocket 客户端
- 连接建立后推送会话/确认/运行时状态快照"
```

---

### Task 6: ShellBridge 的 Qt 实现、shell 与 updates 端点

**Files:**
- Create: `src/smartaccess/desktop/shell_bridge.py`
- Create: `src/smartaccess/runtime/api/shell.py`
- Create: `src/smartaccess/runtime/api/updates.py`
- Modify: `src/smartaccess/runtime/api/app.py`（挂载两组路由）
- Test: `tests/api/test_shell.py`、`tests/api/test_updates.py`、`tests/desktop/test_qt_shell_bridge.py`

**Interfaces:**
- Consumes: `ShellBridge` 协议（Task 4）；`updater.fetch_latest_release / download_release / launch_update / is_newer_version`（`desktop/shell/updater.py`）。
- Produces: `QtShellBridge(QObject)`：`set_window(window)`；信号 `pick_requested(object)`。端点：`GET /api/shell/capabilities`、`POST /api/shell/hide-to-tray`、`POST /api/shell/pick-path`、`POST /api/shell/open-path`、`POST /api/shell/quit`、`POST /api/shell/import-legacy-workspace`；`POST /api/updates/check|download|install`。

- [ ] **Step 1: 写失败测试**

`tests/api/test_shell.py`:
```python
"""原生壳桥接端点测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from smartaccess.runtime.api.shell_bridge import ShellUnavailable


class FakeShell:
    host = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.path_to_return: str | None = None

    def tray_available(self) -> bool:
        return True

    def hide_to_tray(self) -> bool:
        self.calls.append(("hide", None))
        return True

    def activate_window(self) -> None:
        self.calls.append(("activate", None))

    def pick_path(self, *, kind: str, title: str, file_filter: str) -> str | None:
        self.calls.append(("pick", kind))
        return self.path_to_return

    def open_path(self, path: str) -> bool:
        self.calls.append(("open", path))
        return True

    def quit(self, force: bool) -> None:
        self.calls.append(("quit", force))


def _client_with(fake: FakeShell, app) -> TestClient:
    app.state.shell = fake
    return TestClient(app)


def test_capabilities(auth: TestClient) -> None:
    data = auth.get("/api/shell/capabilities").json()
    assert data == {
        "host": "browser",
        "tray_available": False,
        "can_pick_path": False,
        "can_apply_update": data["can_apply_update"],
    }


def test_hide_to_tray_in_browser_mode_returns_503(auth: TestClient) -> None:
    assert auth.post("/api/shell/hide-to-tray").status_code == 503


def test_hide_to_tray_with_fake_shell(app, auth: TestClient) -> None:
    fake = FakeShell()
    app.state.shell = fake
    assert auth.post("/api/shell/hide-to-tray").json() == {"ok": True}
    assert fake.calls == [("hide", None)]


def test_pick_path_returns_path(app, auth: TestClient) -> None:
    fake = FakeShell()
    fake.path_to_return = "D:/data"
    app.state.shell = fake
    response = auth.post(
        "/api/shell/pick-path", json={"kind": "dir", "title": "选择目录"}
    )
    assert response.json() == {"path": "D:/data"}
    assert fake.calls == [("pick", "dir")]


def test_pick_path_unavailable_maps_to_503(auth: TestClient) -> None:
    response = auth.post("/api/shell/pick-path", json={"kind": "file"})
    assert response.status_code == 503


def test_import_legacy_workspace_reports_counts(auth: TestClient, tmp_path) -> None:
    (tmp_path / "legacy" / "anchors").mkdir(parents=True)
    response = auth.post(
        "/api/shell/import-legacy-workspace",
        json={"legacy_workspace": str(tmp_path / "legacy")},
    )
    assert response.status_code == 200
    body = response.json()
    assert {"imported_anchors", "imported_workflows", "imported_templates", "skipped"} <= set(body)
```
（`test_shell.py` 中未用到的 `ShellUnavailable`、`_client_with` 删除。）

`tests/api/test_updates.py`:
```python
"""检查更新端点测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from smartaccess.desktop.shell import updater


def test_check_reports_up_to_date(auth: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(updater, "fetch_latest_release", lambda timeout=20.0: updater.ReleaseAsset(
        version="0.0.1", name="SmartAccess-v0.0.1.zip", download_url="u", size=1
    ))
    data = auth.post("/api/updates/check").json()
    assert data["up_to_date"] is True
    assert data["latest"]["version"] == "0.0.1"


def test_check_reports_new_version(auth: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(updater, "fetch_latest_release", lambda timeout=20.0: updater.ReleaseAsset(
        version="99.0.0", name="SmartAccess-v99.0.0.zip", download_url="u", size=2
    ))
    data = auth.post("/api/updates/check").json()
    assert data["up_to_date"] is False
    assert data["latest"]["version"] == "99.0.0"
    assert "message" in data


def test_check_translates_errors(auth: TestClient, monkeypatch) -> None:
    def _boom(timeout: float):
        raise updater.UpdateError("连接 GitHub 超时")

    monkeypatch.setattr(updater, "fetch_latest_release", _boom)
    response = auth.post("/api/updates/check")
    assert response.status_code == 409
    assert "超时" in response.json()["detail"]


def test_download_returns_path(auth: TestClient, monkeypatch, tmp_path) -> None:
    target = tmp_path / "SmartAccess-v99.0.0.zip"
    target.write_bytes(b"zip")
    monkeypatch.setattr(updater, "fetch_latest_release", lambda timeout=20.0: updater.ReleaseAsset(
        version="99.0.0", name="SmartAccess-v99.0.0.zip", download_url="u", size=3
    ))
    monkeypatch.setattr(updater, "download_release", lambda asset, timeout=120.0: target)
    data = auth.post("/api/updates/download", json={"version": "99.0.0"}).json()
    assert data == {"ok": True, "path": str(target)}


def test_install_refuses_in_dev_environment(auth: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(updater, "can_apply_update", lambda: False)
    response = auth.post("/api/updates/install", json={"path": "x.zip"})
    assert response.status_code == 409
```

`tests/desktop/test_qt_shell_bridge.py`:
```python
"""Qt 原生壳桥接测试（offscreen）。"""

from __future__ import annotations

from PyQt6.QtWidgets import QApplication

from smartaccess.desktop.shell_bridge import QtShellBridge


def test_pick_path_runs_dialog_on_main_thread(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    bridge = QtShellBridge()
    monkeypatch.setattr(
        "smartaccess.desktop.shell_bridge.QFileDialog.getExistingDirectory",
        lambda parent, title, directory: "C:/chosen",
    )
    result: dict = {}

    def _call() -> None:
        result["path"] = bridge.pick_path(kind="dir", title="选择", file_filter="")

    import threading

    thread = threading.Thread(target=_call)
    thread.start()
    deadline = __import__("time").time() + 5
    while thread.is_alive() and __import__("time").time() < deadline:
        app.processEvents()
    thread.join(timeout=1)
    assert result["path"] == "C:/chosen"
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/api/test_shell.py tests/api/test_updates.py tests/desktop/test_qt_shell_bridge.py -v`
Expected: ImportError / 404。

- [ ] **Step 3: 实现 QtShellBridge**

`src/smartaccess/desktop/shell_bridge.py`:
```python
"""PyQt 实现的原生壳桥接。"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication, QFileDialog

from smartaccess.shared.logging import get_logger


class QtShellBridge(QObject):
    """把网页发起的原生请求转交 Qt 主线程执行。"""

    pick_requested = pyqtSignal(object)

    host = "qt"

    def __init__(self) -> None:
        """初始化桥接；窗口通过 set_window 注入。"""

        super().__init__()
        self._window = None
        self._logger = get_logger()
        self.pick_requested.connect(self._run_pick)

    def set_window(self, window) -> None:
        """注入主窗口。

        Args:
            window: WebWindow 实例。
        """

        self._window = window

    def tray_available(self) -> bool:
        """托盘是否可用。"""

        return bool(self._window is not None and self._window.tray_available())

    def hide_to_tray(self) -> bool:
        """隐藏到托盘；托盘不可用时返回 False。"""

        if self._window is None or not self.tray_available():
            return False
        self._window.request_hide_to_tray()
        return True

    def activate_window(self) -> None:
        """把主窗口还原并前置。"""

        if self._window is not None:
            self._window.request_activate()

    def pick_path(self, *, kind: str, title: str, file_filter: str) -> str | None:
        """弹出系统文件/目录对话框（阻塞调用线程直到用户选择）。

        Args:
            kind: file 或 dir。
            title: 对话框标题。
            file_filter: 文件过滤串（仅 file 有效）。

        Returns:
            选中的路径；取消返回 None。
        """

        request = {"kind": kind, "title": title, "filter": file_filter, "done": threading.Event()}
        self.pick_requested.emit(request)
        request["done"].wait()
        return request.get("path")

    def open_path(self, path: str) -> bool:
        """用系统默认程序打开路径。"""

        try:
            if sys.platform == "win32":
                os.startfile(path)  # noqa: S606 - 用户主动打开本地路径
            else:
                subprocess.Popen(["xdg-open", path])  # noqa: S603, S607
            return True
        except OSError as exc:
            self._logger.warning("打开路径失败: %s (%s)", path, exc)
            return False

    def quit(self, force: bool) -> None:
        """请求退出应用。"""

        if self._window is not None:
            self._window.request_quit()
        else:
            QApplication.quit()

    def _run_pick(self, request: dict) -> None:
        """主线程槽：弹出对话框并回填结果。"""

        parent = self._window
        if request["kind"] == "dir":
            path = QFileDialog.getExistingDirectory(parent, request["title"], "")
        else:
            path, _ = QFileDialog.getOpenFileName(
                parent, request["title"], "", request["filter"]
            )
        request["path"] = path or None
        request["done"].set()
```
`request_activate/request_hide_to_tray/request_quit/tray_available` 是 Task 7 `WebWindow` 的方法；本任务测试只用 `pick_path`（不依赖窗口）。

- [ ] **Step 4: 实现 shell.py 与 updates.py，挂载到 app.py**

`src/smartaccess/runtime/api/shell.py`:
```python
"""原生壳能力端点。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from smartaccess.runtime.api.deps import get_facade, get_shell
from smartaccess.runtime.api.schemas import migration_report_to_dict
from smartaccess.runtime.api.shell_bridge import ShellUnavailable

router = APIRouter(prefix="/api/shell")


class PickPathRequest(BaseModel):
    """文件/目录选择请求。"""

    kind: str = Field(pattern="^(file|dir)$")
    title: str = ""
    file_filter: str = ""


class OpenPathRequest(BaseModel):
    """打开路径请求。"""

    path: str


class QuitRequest(BaseModel):
    """退出请求。"""

    force: bool = False


class ImportLegacyRequest(BaseModel):
    """导入旧工作区请求。"""

    legacy_workspace: str = "workspace"


def _shell_or_503(request: Request):
    shell = get_shell(request)
    if shell is None:
        raise HTTPException(status_code=503, detail="当前环境不提供原生能力")
    return shell


@router.get("/capabilities")
def capabilities(request: Request) -> dict:
    """返回当前宿主提供的原生能力。"""

    shell = request.app.state.shell
    can_apply = False
    try:
        from smartaccess.desktop.shell.updater import can_apply_update

        can_apply = shell is not None and shell.host == "qt" and bool(can_apply_update())
    except Exception:  # noqa: BLE001
        can_apply = False
    return {
        "host": "browser" if shell is None else shell.host,
        "tray_available": bool(shell is not None and shell.tray_available()),
        "can_pick_path": shell is not None and shell.host == "qt",
        "can_apply_update": can_apply,
    }


@router.post("/hide-to-tray")
def hide_to_tray(request: Request) -> dict:
    """隐藏主窗口到系统托盘。"""

    shell = _shell_or_503(request)
    if not shell.hide_to_tray():
        raise HTTPException(status_code=503, detail="系统托盘不可用")
    return {"ok": True}


@router.post("/pick-path")
def pick_path(payload: PickPathRequest, request: Request) -> dict:
    """弹出系统文件/目录选择对话框。"""

    shell = _shell_or_503(request)
    try:
        return {"path": shell.pick_path(kind=payload.kind, title=payload.title, file_filter=payload.file_filter)}
    except ShellUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/open-path")
def open_path(payload: OpenPathRequest, request: Request) -> dict:
    """用系统默认程序打开路径。"""

    shell = _shell_or_503(request)
    return {"ok": shell.open_path(payload.path)}


@router.post("/quit")
def quit_app(payload: QuitRequest, request: Request) -> dict:
    """请求退出应用（有活跃任务时由原生壳确认）。"""

    shell = _shell_or_503(request)
    shell.quit(payload.force)
    return {"ok": True}


@router.post("/import-legacy-workspace")
def import_legacy_workspace(payload: ImportLegacyRequest, request: Request) -> dict:
    """从旧工作区导入可兼容数据。"""

    report = get_facade(request).import_legacy_workspace(payload.legacy_workspace)
    return migration_report_to_dict(report)
```
`errors.py` 增加 `ShellUnavailable → 503` 的处理器（放在 `RuntimeError` 处理器之前注册）：
```python
    from smartaccess.runtime.api.shell_bridge import ShellUnavailable

    @app.exception_handler(ShellUnavailable)
    async def _shell_unavailable(request: Request, exc: ShellUnavailable):
        return JSONResponse(status_code=503, content={"detail": str(exc)})
```
`errors.py` 顶部直接 import `ShellUnavailable` 即可（无循环：shell_bridge 不依赖 errors）。

`src/smartaccess/runtime/api/updates.py`:
```python
"""检查、下载与安装更新端点。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from smartaccess import VERSION_DISPLAY, __version__
from smartaccess.desktop.shell import updater
from smartaccess.runtime.api.app_info import _can_apply_update
from smartaccess.runtime.api.deps import get_shell

router = APIRouter(prefix="/api/updates")


class DownloadRequest(BaseModel):
    """下载指定版本的发布包。"""

    version: str


class InstallRequest(BaseModel):
    """安装已下载的发布包。"""

    path: str


def _release_dict(release: updater.ReleaseAsset | None) -> dict | None:
    if release is None:
        return None
    return {
        "version": release.version,
        "name": release.name,
        "download_url": release.download_url,
        "size": release.size,
    }


@router.post("/check")
def check() -> dict:
    """读取 GitHub 最新正式发布并比较版本。"""

    release = updater.fetch_latest_release()
    can_apply = _can_apply_update()
    newer = updater.is_newer_version(release.version)
    if not newer:
        message = f"当前已是最新版本 {VERSION_DISPLAY}。"
    elif not can_apply:
        message = f"发现新版本 v{release.version}。当前是开发环境运行，不能自动覆盖安装目录。"
    else:
        message = f"发现新版本 v{release.version}。"
    return {
        "current": __version__,
        "latest": _release_dict(release),
        "up_to_date": not newer,
        "can_apply": can_apply,
        "message": message,
    }


@router.post("/download")
def download(payload: DownloadRequest) -> dict:
    """下载并校验指定版本的发布包。"""

    release = updater.fetch_latest_release()
    if release.version != payload.version:
        raise HTTPException(status_code=409, detail="最新版本已变化，请重新检查更新")
    path = updater.download_release(release)
    return {"ok": True, "path": str(path)}


@router.post("/install")
def install(payload: InstallRequest, request: Request) -> dict:
    """启动独立更新脚本并退出程序。"""

    if not updater.can_apply_update():
        raise HTTPException(status_code=409, detail="当前是开发环境运行，不能覆盖安装目录")
    updater.launch_update(Path(payload.path))
    shell = get_shell(request)
    if shell is not None:
        shell.quit(force=True)
    return {"ok": True}
```
`errors.py` 追加 `updater.UpdateError → 409` 处理器：
```python
    from smartaccess.desktop.shell.updater import UpdateError

    @app.exception_handler(UpdateError)
    async def _update_error(request: Request, exc: UpdateError):
        return JSONResponse(status_code=409, content={"detail": str(exc)})
```
`errors.py` import `smartaccess.desktop.shell.updater` 不引入 Qt（该模块只用 urllib）。

`schemas.py` 追加：
```python
def migration_report_to_dict(report) -> dict:
    """序列化旧工作区导入报告。"""

    return {
        "imported_anchors": int(report.imported_anchors),
        "imported_workflows": int(report.imported_workflows),
        "imported_templates": int(report.imported_templates),
        "skipped": list(report.skipped),
    }
```
`app.py` 在 `app.include_router(app_info_router)` 之后追加：
```python
    from smartaccess.runtime.api.shell import router as shell_router
    from smartaccess.runtime.api.updates import router as updates_router

    app.include_router(shell_router)
    app.include_router(updates_router)
```
（放到函数顶部统一 import。）

- [ ] **Step 5: 运行测试通过**

Run: `.venv\Scripts\python.exe -m pytest tests/api tests/desktop/test_qt_shell_bridge.py -v`
Expected: 全部 PASS。

- [ ] **Step 6: 提交**

```bash
git add src/smartaccess/desktop/shell_bridge.py src/smartaccess/runtime/api/shell.py src/smartaccess/runtime/api/updates.py src/smartaccess/runtime/api/errors.py src/smartaccess/runtime/api/schemas.py src/smartaccess/runtime/api/app.py tests/api/test_shell.py tests/api/test_updates.py tests/desktop/test_qt_shell_bridge.py
git commit -m "新增原生壳桥接的 Qt 实现与 shell/updates 端点

- QtShellBridge 经信号把文件选择转交主线程执行
- 缩托盘、选路径、打开目录、退出、导入旧工作区端点
- 检查/下载/安装更新端点，ShellUnavailable 与 UpdateError 映射为 503/409"
```

---

### Task 7: WebWindow、UI 切换开关与 Nuitka 打包 spike（Phase 0 退出条件）

**Files:**
- Create: `src/smartaccess/desktop/web_window.py`
- Modify: `src/smartaccess/desktop/shell/app.py`（`run_app` 增加 `ui` 参数与 web 分支）
- Modify: `src/smartaccess/bootstrap/__init__.py`（读取 `SMARTACCESS_UI`）
- Create: `scripts/spike_webengine_probe.py`
- Test: `tests/desktop/test_web_window.py`、`tests/desktop/test_ui_switch.py`

**Interfaces:**
- Consumes: `ApiServer`、`create_app`、`attach_runtime`、`new_token`（Task 4/5）、`QtShellBridge`（Task 6）、`ConfirmationBroker`（Task 3）、`TrayController`（`desktop/shell/tray.py`）、`RunBanner`（`desktop/shell/run_banner.py`）。
- Produces: `WebWindow(settings, facade, broker, shell, url)`，方法：`request_hide_to_tray()`、`request_activate()`、`request_quit()`、`tray_available()`、`show_and_activate()`、`navigate_monitoring(session_id)`；`run_app(settings, facade, single_instance=None, ui="qt")`。

- [ ] **Step 1: 写失败测试**

`tests/desktop/test_web_window.py`:
```python
"""WebWindow 原生行为测试（offscreen）。"""

from __future__ import annotations

import time
from pathlib import Path

from PyQt6.QtWidgets import QApplication

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.desktop.shell_bridge import QtShellBridge
from smartaccess.desktop.web_window import WebWindow
from smartaccess.runtime.confirmation import ConfirmationBroker
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.events.runtime import RuntimeEventName


def _pump(app: QApplication, seconds: float = 0.2) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def test_banner_follows_run_events(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    settings = AppSettings(workspace_dir=tmp_path)
    facade = build_runtime_facade(settings)
    window = WebWindow(settings, facade, ConfirmationBroker(), QtShellBridge(), "about:blank")
    window.show()
    facade._event_bus.emit("run.started", session_id="run_a", workflow_id="wf")  # noqa: SLF001
    _pump(app)
    assert window.run_banner.session_ids() == {"run_a"}
    facade._event_bus.emit("run.blocked", session_id="run_a", step_id="s1", reason="请确认")  # noqa: SLF001
    _pump(app)
    assert window.run_banner.is_blocked()
    facade._event_bus.emit("run.completed", session_id="run_a")  # noqa: SLF001
    _pump(app)
    assert window.run_banner.session_ids() == set()
    window.shutdown()


def test_quit_confirmation_asks_when_sessions_active(tmp_path: Path, monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    settings = AppSettings(workspace_dir=tmp_path)
    facade = build_runtime_facade(settings)
    window = WebWindow(settings, facade, ConfirmationBroker(), QtShellBridge(), "about:blank")
    asked: list[str] = []

    class _FakeBox:
        def __init__(self, *args, **kwargs) -> None:
            asked.append("quit")
            self.clicked = None

        def exec(self) -> int:
            return 0

    monkeypatch.setattr("smartaccess.desktop.web_window.NativeQuitDialog", _FakeBox)
    monkeypatch.setattr(WebWindow, "_active_reasons", lambda self: ["1 个正在运行或等待确认的会话"])
    window.request_quit()
    _pump(app)
    assert asked == ["quit"]
```

`tests/desktop/test_ui_switch.py`:
```python
"""SMARTACCESS_UI 开关解析测试。"""

from __future__ import annotations

from smartaccess.desktop.shell.app import resolve_ui_mode


def test_default_is_qt(monkeypatch) -> None:
    monkeypatch.delenv("SMARTACCESS_UI", raising=False)
    assert resolve_ui_mode() == "qt"


def test_web_mode(monkeypatch) -> None:
    monkeypatch.setenv("SMARTACCESS_UI", "web")
    assert resolve_ui_mode() == "web"


def test_unknown_falls_back_to_qt(monkeypatch) -> None:
    monkeypatch.setenv("SMARTACCESS_UI", "nope")
    assert resolve_ui_mode() == "qt"
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/desktop/test_web_window.py tests/desktop/test_ui_switch.py -v`
Expected: ImportError。

- [ ] **Step 3: 实现 WebWindow**

`src/smartaccess/desktop/web_window.py`:
```python
"""Web UI 承载窗口：标题栏 + QWebEngineView + 托盘 + 悬浮条 + 置顶提醒。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QEvent, QTimer, QUrl, Qt
from PyQt6.QtWidgets import QApplication, QMainWindow, QMessageBox

from smartaccess import APP_NAME, VERSION_DISPLAY
from smartaccess.desktop.shell.run_banner import RunBanner
from smartaccess.desktop.shell.tray import TrayController
from smartaccess.desktop.shell.updater import RELEASES_PAGE_URL
from smartaccess.desktop.shell_bridge import QtShellBridge
from smartaccess.desktop.viewmodels.base import EventRelay
from smartaccess.runtime.confirmation import ConfirmationBroker, PendingConfirmation
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.events.bus import RuntimeEvent
from smartaccess.shared.events.runtime import RuntimeEventName
from smartaccess.shared.logging import get_logger

_TERMINAL_EVENT_NAMES = {
    RuntimeEventName.RUN_COMPLETED,
    RuntimeEventName.RUN_FAILED,
    RuntimeEventName.RUN_CANCELLED,
}
_ACTIVE_STATUSES = {"created", "ready", "running", "blocked", "stopping"}
_NAV_MONITORING_URL = "http://127.0.0.1/#/monitoring"


class WebWindow(QMainWindow):
    """承载 Web 前端的主窗口。"""

    def __init__(
        self,
        settings: AppSettings,
        facade,
        broker: ConfirmationBroker,
        shell: QtShellBridge,
        url: str,
        parent=None,
    ) -> None:
        """初始化窗口。

        Args:
            settings: 应用配置。
            facade: 运行时门面。
            broker: 人工确认中枢。
            shell: 原生壳桥接。
            url: 前端页面地址。
            parent: 可选父窗口。
        """

        super().__init__(parent)
        self._settings = settings
        self._facade = facade
        self._broker = broker
        self._logger = get_logger()
        self._base_url = url
        self._state_path = Path(settings.workspace_dir) / "app_state" / "window_state.json"
        self._run_started_at: dict[str, datetime] = {}
        self._quitting = False
        self._quit_confirming = False
        self._tray_hint_shown = False

        self.setWindowTitle(f"{APP_NAME} {VERSION_DISPLAY}")
        self.setMinimumSize(800, 500)
        from PyQt6.QtWebEngineWidgets import QWebEngineView

        self._view = QWebEngineView(self)
        self._view.setPage(_SameOriginPage(url, self._view))
        self.setCentralWidget(self._view)
        self._restore_window_state()
        self._build_tray()
        self._run_banner = RunBanner(screen_anchor=self)
        self._run_banner.clicked.connect(self._open_run_monitor)
        self._relay = EventRelay(facade, self)
        self._relay.event_received.connect(self._on_runtime_event)
        self._unsubscribe_confirm = broker.subscribe(self._on_confirmation_change)
        self._view.load(QUrl(url))
        self._logger.info("Web 主窗口初始化完成: %s", url)

    # ---- 对外接口（供 QtShellBridge 与 run_app 调用）----
    @property
    def run_banner(self) -> RunBanner:
        """执行悬浮条。"""

        return self._run_banner

    def tray_available(self) -> bool:
        """托盘是否可用。"""

        return self._tray is not None

    def request_hide_to_tray(self) -> None:
        """隐藏到系统托盘。"""

        if self._tray is None:
            return
        self._save_window_state()
        self.hide()
        if not self._tray_hint_shown:
            self._tray.show_message(APP_NAME, "SmartAccess 已最小化到系统托盘，点击托盘图标可还原。")
            self._tray_hint_shown = True

    def request_activate(self) -> None:
        """还原并前置主窗口。"""

        self.show_and_activate()

    def show_and_activate(self) -> None:
        """还原并前置主窗口。"""

        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def request_quit(self) -> None:
        """统一退出入口：有活跃任务时先确认。"""

        if self._quitting:
            return
        if not self._quit_confirming:
            self._quit_confirming = True
            QTimer.singleShot(0, self._confirm_quit)

    def navigate_monitoring(self, session_id: str | None = None) -> None:
        """让前端切到运行监控页。"""

        target = f"{self._base_url}#/monitoring" + (f"/{session_id}" if session_id else "")
        self._view.page().runJavaScript(
            f"window.dispatchEvent(new CustomEvent('smartaccess:navigate', {{detail: {{path: {json.dumps(target.split('#')[1])}}}}}));",
            None,
        )

    def shutdown(self) -> None:
        """释放订阅并关闭悬浮条。"""

        self._unsubscribe_confirm()
        self._relay.close()
        self._run_banner.close()

    # ---- 事件处理 ----
    def closeEvent(self, event) -> None:  # noqa: N802
        """关闭按钮走退出确认；真正退出前保存窗口状态。"""

        if not self._quitting:
            event.ignore()
            self.request_quit()
            return
        self._save_window_state()
        self.shutdown()
        super().closeEvent(event)
        QApplication.quit()

    def _on_confirmation_change(self, pending: PendingConfirmation, kind: str) -> None:
        """确认请求出现时弹置顶原生对话框（回应经 broker）。"""

        if kind != "pending":
            return
        QTimer.singleShot(0, lambda: self._ask_confirmation(pending))

    def _ask_confirmation(self, pending: PendingConfirmation) -> None:
        if pending not in self._broker.pending():
            return
        self.show_and_activate()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("需要人工确认")
        box.setText(f"{pending.reason}\n\n确认后继续运行，取消后工作流保持阻塞。")
        yes = box.addButton("确认继续", QMessageBox.ButtonRole.AcceptRole)
        keep = box.addButton("保持阻塞", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(keep)
        box.setWindowModality(Qt.WindowModality.ApplicationModal)
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        box.show()
        box.raise_()
        box.activateWindow()
        box.exec()
        self._broker.resolve(pending.session_id, pending.step_id, box.clickedButton() is yes)

    def _confirm_quit(self) -> None:
        self._quit_confirming = False
        if self._has_active_work() and not NativeQuitDialog.confirm(self, self._active_reasons()):
            return
        self._quitting = True
        self._broker.resolve_all(False)
        self.close()
        QApplication.quit()

    def _has_active_work(self) -> bool:
        return bool(self._active_reasons())

    def _active_reasons(self) -> list[str]:
        reasons: list[str] = []
        active = [s for s in self._facade.list_sessions() if s.status.value in _ACTIVE_STATUSES]
        if active:
            reasons.append(f"{len(active)} 个正在运行或等待确认的会话")
        collecting = self._facade.collection_running() if hasattr(self._facade, "collection_running") else False
        if collecting:
            reasons.append("数据采集监听正在运行")
        return reasons

    def _on_runtime_event(self, event: RuntimeEvent) -> None:
        session_id = event.session_id
        if not session_id:
            return
        self._update_run_banner(event, session_id)
        if event.name == RuntimeEventName.RUN_STARTED:
            self._run_started_at[session_id] = event.timestamp
            return
        if event.name not in _TERMINAL_EVENT_NAMES:
            return
        started = self._run_started_at.pop(session_id, None)
        session = self._facade.get_session(session_id)
        if session is None or session.trigger_source != "local":
            return
        elapsed = _format_elapsed(started, event.timestamp)
        if event.name == RuntimeEventName.RUN_FAILED:
            self._notify_run_failed(event, session, elapsed)
        else:
            self._notify_run_finished(event, session, elapsed)

    def _update_run_banner(self, event: RuntimeEvent, session_id: str) -> None:
        banner = self._run_banner
        if event.name == RuntimeEventName.RUN_STARTED:
            banner.set_running(session_id, self._workflow_label(session_id), "")
        elif event.name == RuntimeEventName.RUN_STEP_STARTED:
            banner.set_running(session_id, self._workflow_label(session_id), self._step_text(session_id, event))
        elif event.name == RuntimeEventName.RUN_BLOCKED:
            payload = event.payload
            banner.set_blocked(session_id, str(payload.get("reason") or payload.get("detail") or ""))
        elif event.name == RuntimeEventName.RUN_RECOVERED:
            banner.clear_blocked(session_id)
        elif event.name in _TERMINAL_EVENT_NAMES:
            banner.remove(session_id)

    def _workflow_label(self, session_id: str) -> str:
        session = self._facade.get_session(session_id)
        if session is not None:
            return session.workflow_name or session.workflow_id
        return session_id[:8]

    def _step_text(self, session_id: str, event: RuntimeEvent) -> str:
        step_id = str(event.payload.get("step_id") or "")
        action = str(event.payload.get("action") or "")
        prefix = ""
        session = self._facade.get_session(session_id)
        if session is not None and session.steps:
            for index, step in enumerate(session.steps, start=1):
                if step.step_id == step_id:
                    prefix = f"第 {index}/{len(session.steps)} 步 "
                    break
        detail = " ".join(part for part in (action, step_id) if part)
        return f"{prefix}{detail}" if detail else prefix.rstrip()

    def _open_run_monitor(self) -> None:
        self.show_and_activate()
        self.navigate_monitoring()

    def _notify_run_finished(self, event, session, elapsed: str) -> None:
        label = "运行完成" if event.name == RuntimeEventName.RUN_COMPLETED else "运行已取消"
        QApplication.alert(self)
        if self._tray is not None:
            self._tray.show_message(f"{label}: {session.workflow_id}", f"耗时 {elapsed}\n会话: {session.session_id}")

    def _notify_run_failed(self, event, session, elapsed: str) -> None:
        payload = event.payload
        error = str(payload.get("error") or payload.get("detail") or "-")
        step_id = str(payload.get("step_id") or "-")
        QApplication.alert(self)
        self.show_and_activate()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("运行失败")
        box.setText(
            f"工作流 {session.workflow_id} 运行失败。\n\n失败步骤: {step_id}\n耗时: {elapsed}\n"
            f"会话: {session.session_id}\n\n失败原因:\n{error}"
        )
        view_button = box.addButton("查看运行日志", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
        box.setWindowModality(Qt.WindowModality.ApplicationModal)
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        box.exec()
        if box.clickedButton() is view_button:
            self.navigate_monitoring(session.session_id)

    # ---- 托盘 / 状态 ----
    def _build_tray(self) -> None:
        self._tray = TrayController(self.windowIcon(), self)
        if not self._tray.available:
            self._tray = None
            return
        self._tray.restore_requested.connect(self.show_and_activate)
        self._tray.quit_requested.connect(self.request_quit)

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and not self.isMinimized():
            self._save_window_state()

    def _restore_window_state(self) -> None:
        default = (1440, 900)
        if not self._state_path.exists():
            self.resize(*default)
            return
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.resize(*default)
            return
        self.resize(max(960, int(data.get("width", default[0]))), max(680, int(data.get("height", default[1]))))
        if data.get("maximized"):
            self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)

    def _save_window_state(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        if self.isMinimized():
            return
        self._state_path.write_text(
            json.dumps(
                {"width": self.width(), "height": self.height(), "maximized": bool(self.windowState() & Qt.WindowState.WindowMaximized)},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )


class NativeQuitDialog:
    """退出确认对话框（Phase 3 换成 token 样式）。"""

    @staticmethod
    def confirm(parent, reasons: list[str]) -> bool:
        text = f"当前有{'、'.join(reasons)}，退出后将中止这些任务。\n\n确认退出 SmartAccess？"
        reply = QMessageBox.question(
            parent,
            "退出确认",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes


class _SameOriginPage(QWebEnginePage):
    """只允许加载同源页面，拒绝新窗口与外部导航。"""

    def __init__(self, base_url: str, parent=None) -> None:
        """初始化页面。

        Args:
            base_url: 前端页面地址（http://127.0.0.1:port/）。
            parent: 父对象。
        """

        super().__init__(parent)
        self._prefix = base_url.rstrip("/")

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):  # noqa: N802, ANN001
        """只接受同源、data: 与 about: 导航。"""

        text = url.toString()
        return text.startswith(self._prefix) or text.startswith(("data:", "about:"))

    def createWindow(self, window_type):  # noqa: N802, ANN001
        """页面请求新窗口时一律拒绝。"""

        return None


def _format_elapsed(started: datetime | None, ended: datetime) -> str:
    if started is None:
        return "-"
    seconds = max(0, int((ended - started).total_seconds()))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}小时{minutes}分{secs}秒"
    if minutes:
        return f"{minutes}分{secs}秒"
    return f"{secs}秒"
```
实现要点：
- `web_window.py` 顶部 import `from PyQt6.QtWebEngineCore import QWebEnginePage`。
- `RunBanner` 需补两个测试用访问器：`session_ids() -> set[str]`、`is_blocked() -> bool`（Step 5），不改行为。
- `_active_reasons` 中的 `collection_running` 分支用 `hasattr` 探测，Phase 3 接入真实采集状态后生效。
- `_SameOriginPage` 替代已废弃的 `setUrlRequestInterceptor`，页面级拒绝外部导航与新窗口。

- [ ] **Step 4: run_app 增加 UI 切换**

`src/smartaccess/desktop/shell/app.py`：
顶部追加：
```python
import os

_UI_ENV = "SMARTACCESS_UI"


def resolve_ui_mode() -> str:
    """读取界面模式：qt（旧 PyQt 界面）或 web（新 Web 界面）。

    Returns:
        规范化后的模式；未知值回退为 qt。
    """

    mode = os.environ.get(_UI_ENV, "qt").strip().lower()
    return mode if mode in {"qt", "web"} else "qt"
```
`run_app` 签名改为：
```python
def run_app(
    settings: AppSettings,
    facade: object | None = None,
    single_instance: object | None = None,
    ui: str | None = None,
) -> int:
```
函数体开头保留 QApplication/图标/主题逻辑，然后在 `from smartaccess.desktop.shell.main_window import MainWindow` 之前插入：
```python
    mode = ui or resolve_ui_mode()
    if mode == "web":
        return _run_web_app(app, settings, facade, single_instance)
```
并新增：
```python
def _run_web_app(app, settings, facade, single_instance) -> int:
    """启动本地 API 与 Web 承载窗口。"""

    from smartaccess.desktop.shell_bridge import QtShellBridge
    from smartaccess.desktop.web_window import WebWindow
    from smartaccess.runtime.api import ApiServer, create_app, new_token
    from smartaccess.runtime.api.deps import attach_runtime
    from smartaccess.runtime.api.shell_bridge import BrowserShellBridge  # noqa: F401
    from smartaccess.runtime.confirmation import ConfirmationBroker

    logger = get_logger()
    broker = ConfirmationBroker()
    shell = QtShellBridge()
    application = create_app(token=new_token(), subscribe=facade.subscribe if facade else None)
    attach_runtime(application, settings=settings, facade=facade, broker=broker, shell=shell)
    server = ApiServer(application)
    port = server.start()
    url = f"http://127.0.0.1:{port}/"
    window = WebWindow(settings, facade, broker, shell, url)
    shell.set_window(window)
    if _load_app_icon() is not None:
        window.setWindowIcon(_load_app_icon())
    window.show()
    logger.info("Web 桌面主窗口已显示: %s", url)
    if not AppSettings.env_file_exists():
        QTimer.singleShot(0, lambda: _prompt_first_run_setup_web(window))
    if single_instance is not None:
        single_instance.set_target(window)
    code = app.exec()
    server.stop()
    broker.resolve_all(False)
    return code


def _prompt_first_run_setup_web(window) -> None:
    """首次启动且无 .env 时提示（前端同时显示引导横幅）。"""

    box = QMessageBox(window)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle("首次使用：请先完成配置")
    box.setText("检测到尚未创建配置文件 .env，当前各服务均运行在模拟模式。\n可到「系统设置」页填写后保存。")
    go_button = box.addButton("去设置页", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("稍后再说", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is go_button:
        window.navigate_settings()
```
`WebWindow.navigate_settings()`：与 `navigate_monitoring` 同样用 `runJavaScript` 派发 `smartaccess:navigate`，path 为 `/settings/basic`。

`src/smartaccess/bootstrap/__init__.py` 的 `run_desktop` 末行改为 `return run_app(settings, facade, single_instance=guard, ui=resolve_ui_mode())`（从 `smartaccess.desktop.shell.app` import `resolve_ui_mode`）。

- [ ] **Step 5: RunBanner 访问器与 run_desktop 接线**

`desktop/shell/run_banner.py` 的 `RunBanner` 类追加：
```python
    def session_ids(self) -> set[str]:
        """返回当前显示的会话 ID 集合（供测试与诊断）。"""

        return set(self._items)

    def is_blocked(self) -> bool:
        """是否有会话处于等待人工确认状态。"""

        return any(item.blocked_reason for item in self._items.values())
```

- [ ] **Step 6: 运行桌面测试通过**

Run: `.venv\Scripts\python.exe -m pytest tests/desktop/test_web_window.py tests/desktop/test_ui_switch.py tests/desktop/test_shell_smoke.py -v`
Expected: 全部 PASS（`test_shell_smoke` 仍走旧 qt 模式，确认未破坏）。
若 offscreen 平台下 QtWebEngine 无法创建（`QtWebEngineWidgets` 需要 GPU/共享内存），在 `tests/conftest.py` 的 `QT_QPA_PLATFORM=offscreen` 基础上追加环境变量 `QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu --no-sandbox` 与 `QTWEBENGINE_DISABLE_SANDBOX=1`，并在 `test_web_window.py` 顶部用 `pytest.importorskip("PyQt6.QtWebEngineWidgets")`。

- [ ] **Step 7: Nuitka 打包 spike**

创建 `scripts/spike_webengine_probe.py`:
```python
"""Nuitka + QtWebEngine 打包探针：加载页面成功后写标记文件并退出。"""

from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtCore import QUrl, QTimer
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QApplication

_MARKER = Path(sys.argv[0]).resolve().parent / "webengine-probe.ok"
_TIMEOUT_MS = 30000


def main() -> int:
    """运行探针。

    Returns:
        进程退出码。
    """

    app = QApplication(sys.argv)
    view = QWebEngineView()

    def _on_load(ok: bool) -> None:  # noqa: ANN001
        if ok:
            _MARKER.write_text("ok", encoding="utf-8")
        app.quit()

    view.loadFinished.connect(_on_load)
    view.load(QUrl("data:text/html,<title>probe</title><h1>ok</h1>"))
    QTimer.singleShot(_TIMEOUT_MS, app.quit)
    view.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
```
Run（PowerShell，仓库根目录，产物放在 `dist/spike/`）:
```powershell
.\.venv\Scripts\python.exe -m nuitka --standalone --assume-yes-for-downloads --enable-plugin=pyqt6 --include-package=PyQt6.QtWebEngineWidgets --windows-console-mode=disable --output-dir=dist\spike --remove-output scripts\spike_webengine_probe.py
dist\spike\spike_webengine_probe.dist\spike_webengine_probe.exe; echo "exit=$LASTEXITCODE"; Test-Path dist\spike\spike_webengine_probe.dist\webengine-probe.ok
```
Expected: 30 秒内进程退出、`exit=0`、`True`。再检查产物包含 `QtWebEngineProcess.exe`、`Qt6WebEngineCore.dll`、`resources\`、`translations\qtwebengine_locales\`：
```powershell
Get-ChildItem dist\spike\spike_webengine_probe.dist -Recurse -Include QtWebEngineProcess.exe,Qt6WebEngineCore.dll | Select-Object FullName
Test-Path dist\spike\spike_webengine_probe.dist\translations\qtwebengine_locales
```
Expected: 两个文件都存在；locales 目录存在。若 locales 缺失，记录到 `docs/RELEASE.zh-CN.md` 的"打包注意事项"：构建命令追加 `--include-qt-plugins=webengine` 或 `--include-data-files=%VENV%\Lib\site-packages\PyQt6\Qt6\translations\qtwebengine_locales\*=qtwebengine_locales`（spike 中实测哪条有效就记录哪条）。

- [ ] **Step 8: 提交**

```bash
git add src/smartaccess/desktop/web_window.py src/smartaccess/desktop/shell/app.py src/smartaccess/desktop/shell/run_banner.py src/smartaccess/bootstrap/__init__.py scripts/spike_webengine_probe.py tests/desktop/test_web_window.py tests/desktop/test_ui_switch.py
git commit -m "新增 Web 承载窗口并以 SMARTACCESS_UI 切换新旧界面

- WebWindow 内嵌 QWebEngineView，保留托盘、悬浮条、置顶提醒与退出确认
- 原生壳经 QtShellBridge 与ConfirmationBroker 接入网页请求
- SMARTACCESS_UI=web 启用新界面，默认仍为 qt
- 增加 QtWebEngine 打包探针脚本"
```

---

### Task 8: 窗口截图与设备接入端点

**Files:**
- Create: `src/smartaccess/runtime/api/windows.py`
- Create: `src/smartaccess/runtime/api/instruments.py`
- Modify: `src/smartaccess/runtime/api/schemas.py`（请求模型 + 设备序列化）
- Modify: `src/smartaccess/runtime/api/app.py`（挂载路由）
- Test: `tests/api/test_windows.py`、`tests/api/test_instruments.py`

**Interfaces:**
- Produces: `GET /api/windows`、`POST /api/windows/capture` → `{png_base64, metadata, mode, window_count, stub, error}`；`GET /api/instruments`、`GET/PUT/DELETE /api/instruments/{device_id}`、`GET .../capture?view=`、`GET .../image`、`POST .../publish`、`POST /api/instruments/ai-draft`、`POST /api/instruments/ocr-preview`、`GET /api/instruments/ai-label`。序列化：`instrument_summary(profile)`、`instrument_detail(profile)`。
- 保存时归一化坐标由服务端计算：`normalized = clamp(pixel / screenshot_size)`，`screenshot_size` 取视图 `capture_metadata.width/height`。

- [ ] **Step 1: 写失败测试**

`tests/api/test_windows.py`:
```python
"""窗口扫描与截图端点测试。"""

from __future__ import annotations

import base64

from fastapi.testclient import TestClient

from .test_shell import FakeShell


def test_list_windows_marks_stub(auth: TestClient) -> None:
    windows = auth.get("/api/windows").json()
    assert len(windows) == 1
    assert windows[0]["stub"] is True
    assert "title" in windows[0]


def test_capture_in_stub_mode_reports_stub(auth: TestClient) -> None:
    data = auth.post("/api/windows/capture", json={"hwnds": [1]}).json()
    assert data["stub"] is True
    assert data["png_base64"] is None
    assert data["error"] == ""


def test_capture_returns_png_and_reactivates_window(app, auth: TestClient, facade) -> None:
    from smartaccess.runtime.application.ports import CaptureOutcome

    class _Provider:
        is_stub = False

        def discover_windows(self):
            return []

        def capture_window_detailed(self, hwnd: int) -> CaptureOutcome:
            return CaptureOutcome(png=b"png-bytes", metadata={"width": 3, "height": 4})

    facade._automation = _Provider()  # noqa: SLF001 - 测试替换提供者
    fake = FakeShell()
    app.state.shell = fake
    data = auth.post("/api/windows/capture", json={"hwnds": [7]}).json()
    assert base64.b64decode(data["png_base64"]) == b"png-bytes"
    assert data["metadata"]["width"] == 3
    assert data["mode"] == "window"
    assert ("activate", None) in fake.calls


def test_capture_reports_provider_error(auth: TestClient, facade) -> None:
    from smartaccess.runtime.application.ports import CaptureOutcome

    class _Provider:
        is_stub = False

        def discover_windows(self):
            return []

        def capture_window_detailed(self, hwnd: int) -> CaptureOutcome:
            return CaptureOutcome(png=None, error="GDI_FAILED")

    facade._automation = _Provider()  # noqa: SLF001
    data = auth.post("/api/windows/capture", json={"hwnds": [7]}).json()
    assert data["png_base64"] is None
    assert data["error"] == "GDI_FAILED"


def test_capture_requires_hwnds(auth: TestClient) -> None:
    assert auth.post("/api/windows/capture", json={"hwnds": []}).status_code == 422
```

`tests/api/test_instruments.py`:
```python
"""设备接入端点测试。"""

from __future__ import annotations

import base64
from pathlib import Path

from fastapi.testclient import TestClient

_PNG = base64.b64encode(b"fake-png").decode("ascii")
_DEVICE = "氟基-2236实验室-元能极片电阻仪-01"


def _payload(device_id: str = _DEVICE) -> dict:
    return {
        "title_contains": "元能极片电阻仪",
        "device_image_path": "",
        "main_capture_png": _PNG,
        "views": [
            {
                "view_id": "main",
                "title_contains": "元能极片电阻仪",
                "capture_png": _PNG,
                "capture_metadata": {"width": 1000, "height": 600, "offset_x": 0, "offset_y": 0},
                "capture_windows": [{"title": "x", "hwnd": 1}],
                "anchors": [
                    {
                        "id": "start_button",
                        "action_region": {"x": 100, "y": 200, "width": 50, "height": 20},
                        "precheck": {
                            "mode": "text",
                            "region": {"x": 100, "y": 200, "width": 50, "height": 20},
                        },
                    }
                ],
            },
            {
                "view_id": "view_1",
                "title_contains": "设置弹窗",
                "capture_png": _PNG,
                "capture_metadata": {"width": 400, "height": 300},
                "anchors": [
                    {"id": "ok_button", "action_region": {"x": 10, "y": 10, "width": 40, "height": 20}}
                ],
            },
        ],
    }


def test_save_and_get_instrument(auth: TestClient) -> None:
    response = auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["profile_id"] == _DEVICE
    assert len(detail["anchors"]) == 2
    main = detail["views"][0]
    assert main["anchors"][0]["action_region"]["normalized"]["x"] == 0.1
    assert main["capture_url"].endswith("/capture?view=main")

    listed = auth.get("/api/instruments").json()
    assert listed[0]["device_id"] == _DEVICE
    assert listed[0]["ocr_anchor_count"] == 1
    assert listed[0]["view_count"] == 2

    capture = auth.get(f"/api/instruments/{_DEVICE}/capture?view=main")
    assert capture.status_code == 200
    assert capture.content == b"fake-png"
    assert capture.headers["content-type"] == "image/png"
    view_capture = auth.get(f"/api/instruments/{_DEVICE}/capture?view=view_1")
    assert view_capture.content == b"fake-png"


def test_save_rejects_invalid_device_id(auth: TestClient) -> None:
    response = auth.put("/api/instruments/bad id", json=_payload("bad id"))
    assert response.status_code in {400, 422}


def test_save_requires_anchor(auth: TestClient) -> None:
    payload = _payload()
    payload["views"][0]["anchors"] = []
    response = auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    assert response.status_code == 400
    payload = _payload()
    payload["views"] = [payload["views"][1]]
    response = auth.put(f"/api/instruments/{_DEVICE}", json=payload)
    assert response.status_code == 400
    assert "main" in response.json()["detail"]


def test_save_removes_stale_view_capture(auth: TestClient, facade, tmp_path: Path) -> None:
    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    stale = tmp_path / "anchors" / _DEVICE / "views" / "view_1" / "capture.png"
    assert stale.is_file()
    payload = _payload()
    payload["views"] = [payload["views"][0]]
    assert auth.put(f"/api/instruments/{_DEVICE}", json=payload).status_code == 200
    assert not stale.exists()


def test_delete_instrument(auth: TestClient) -> None:
    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    assert auth.delete(f"/api/instruments/{_DEVICE}").json() == {"ok": True}
    assert auth.get(f"/api/instruments/{_DEVICE}").status_code == 404


def test_ai_draft_without_generator_is_409(auth: TestClient) -> None:
    response = auth.post(
        "/api/instruments/ai-draft", json={"prompt": "描述", "context": {}}
    )
    assert response.status_code == 409


def test_publish_requires_saved_device(auth: TestClient) -> None:
    response = auth.post(
        f"/api/instruments/{_DEVICE}/publish", json={"window_title": "x"}
    )
    assert response.status_code == 409
    assert "先保存" in response.json()["detail"]
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/api/test_windows.py tests/api/test_instruments.py -v`
Expected: 404/断言失败。

- [ ] **Step 3: schemas.py 追加请求模型与设备序列化**

在 `schemas.py` 追加：
```python
import base64
from typing import Literal

from pydantic import BaseModel, Field

from smartaccess.shared.contracts.anchors import AnchorsContract


class CaptureRequest(BaseModel):
    """窗口截图请求。"""

    hwnds: list[int] = Field(min_length=1)


class RegionInput(BaseModel):
    """像素区域。"""

    x: float
    y: float
    width: float = Field(gt=0)
    height: float = Field(gt=0)


class PrecheckInput(BaseModel):
    """执行前校验配置。"""

    mode: Literal["none", "image", "text", "image_text"] = "none"
    region: RegionInput | None = None
    image_threshold: float | None = Field(default=None, ge=0, le=1)


class AnchorInput(BaseModel):
    """锚点输入。"""

    id: str = Field(min_length=1)
    action_region: RegionInput
    precheck: PrecheckInput | None = None


class CaptureMetadataInput(BaseModel):
    """截图画布元数据。"""

    width: int = Field(gt=0)
    height: int = Field(gt=0)
    origin_x: int = 0
    origin_y: int = 0
    window_x: int = 0
    window_y: int = 0
    offset_x: int = 0
    offset_y: int = 0
    capture_mode: Literal["window", "screen_canvas"] = "window"


class ViewInput(BaseModel):
    """单个视图的保存载荷。"""

    view_id: str = Field(min_length=1)
    title_contains: str = ""
    capture_png: str | None = None
    capture_metadata: CaptureMetadataInput | None = None
    capture_windows: list[dict] = Field(default_factory=list)
    anchors: list[AnchorInput] = Field(default_factory=list)


class InstrumentSaveRequest(BaseModel):
    """设备保存请求。"""

    title_contains: str = ""
    device_image_path: str = ""
    main_capture_png: str | None = None
    views: list[ViewInput] = Field(min_length=1)


class PublishInstrumentRequest(BaseModel):
    """设备发布到平台请求。"""

    window_title: str = ""
    image_path: str = ""


class AiDraftRequest(BaseModel):
    """AI 生成请求。"""

    prompt: str = Field(min_length=1)
    context: dict = Field(default_factory=dict)


class OcrPreviewRequest(BaseModel):
    """OCR 校验预览请求。"""

    capture_png: str
    anchor: dict


def decode_png(encoded: str | None) -> bytes | None:
    """解码 base64 PNG。

    Args:
        encoded: base64 字符串（可带 data URL 前缀）。

    Returns:
        PNG 字节；为空时返回 None。
    """

    if not encoded:
        return None
    _, _, payload = encoded.partition(",")
    return base64.b64decode(payload)


def instrument_summary(profile: AnchorsContract) -> dict:
    """生成设备摘要。

    Args:
        profile: 锚点配置。

    Returns:
        列表页使用的摘要字典。
    """

    main = profile.view_map().get("main")
    title = main.window_signature.title_contains if main else profile.window_signature.title_contains
    ocr_count = sum(
        1
        for anchor in profile.anchors
        if anchor.precheck is not None and anchor.precheck.mode in {"text", "image_text"}
    )
    return {
        "device_id": profile.profile_id,
        "title_contains": title,
        "anchor_count": len(profile.anchors),
        "ocr_anchor_count": ocr_count,
        "view_count": len(profile.views),
        "actions": list(profile.actions),
        "image_url": f"/api/instruments/{profile.profile_id}/image",
    }


def instrument_detail(profile: AnchorsContract) -> dict:
    """生成设备详情（契约 + 资源 URL）。

    Args:
        profile: 锚点配置。

    Returns:
        契约字典，并附带每个视图的截图 URL。
    """

    data = profile.model_dump(mode="json")
    for view in data.get("views", []):
        view["capture_url"] = f"/api/instruments/{profile.profile_id}/capture?view={view['view_id']}"
    data["image_url"] = f"/api/instruments/{profile.profile_id}/image"
    return data
```
`view_map()` 的键是 `view.view_id`，返回 `dict[str, AnchorView]`（`anchors.py:170-210`）。

- [ ] **Step 4: 实现 windows.py 与 instruments.py**

`src/smartaccess/runtime/api/windows.py`:
```python
"""窗口扫描与截图端点。"""

from __future__ import annotations

import base64

from fastapi import APIRouter, Request

from smartaccess.runtime.api.deps import get_facade
from smartaccess.runtime.api.schemas import CaptureRequest

router = APIRouter(prefix="/api")


@router.get("/windows")
def list_windows(request: Request) -> list[dict]:
    """扫描可接入窗口；模拟模式下每项标记 stub。"""

    facade = get_facade(request)
    stub = facade.automation_is_stub()
    return [
        {
            "title": window.title,
            "hwnd": window.hwnd,
            "width": window.width,
            "height": window.height,
            "matched": window.matched,
            "stub": stub,
        }
        for window in facade.discover_windows()
    ]


@router.post("/windows/capture")
def capture(payload: CaptureRequest, request: Request) -> dict:
    """按句柄截图；多窗口时取屏幕联合区域。截图成功后把主窗口拉回前台。"""

    facade = get_facade(request)
    hwnds = list(dict.fromkeys(payload.hwnds))
    if len(hwnds) > 1:
        outcome = facade.capture_windows_detailed(hwnds)
        mode = "screen_canvas"
    else:
        outcome = facade.capture_window_detailed(hwnds[0])
        mode = "window"
    shell = request.app.state.shell
    if shell is not None and outcome.png is not None:
        shell.activate_window()
    return {
        "png_base64": base64.b64encode(outcome.png).decode("ascii") if outcome.png else None,
        "metadata": outcome.metadata,
        "mode": mode,
        "window_count": len(hwnds),
        "stub": outcome.stub,
        "error": outcome.error,
    }
```

`src/smartaccess/runtime/api/instruments.py`:
```python
"""设备接入端点：锚点配置、校准截图、平台发布与 AI 辅助。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from smartaccess.runtime.api.deps import get_facade
from smartaccess.runtime.api.schemas import (
    AiDraftRequest,
    AnchorInput,
    CaptureMetadataInput,
    InstrumentSaveRequest,
    OcrPreviewRequest,
    PublishInstrumentRequest,
    ViewInput,
    decode_png,
    instrument_detail,
    instrument_summary,
)
from smartaccess.shared.contracts.anchors import AnchorsContract

router = APIRouter(prefix="/api/instruments")

_IMAGE_MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}


@router.get("")
def list_instruments(request: Request) -> list[dict]:
    """列出已保存设备摘要。"""

    return [instrument_summary(p) for p in get_facade(request).list_instruments()]


@router.get("/ai-label")
def ai_label(request: Request) -> dict:
    """返回当前多模态模型标签。"""

    return {"label": get_facade(request).ai_label()}


@router.post("/ai-draft")
def ai_draft(payload: AiDraftRequest, request: Request) -> dict:
    """调用多模态模型生成锚点建议。"""

    facade = get_facade(request)
    profile = facade.draft_instrument_from_prompt(payload.prompt, payload.context)
    return {"profile": instrument_detail(profile), "reasoning": facade.ai_reasoning()}


@router.post("/ocr-preview")
def ocr_preview(payload: OcrPreviewRequest, request: Request) -> dict:
    """对当前截图中的锚点执行一次 OCR 预览。"""

    reading = get_facade(request).preview_anchor_ocr(
        capture_data=decode_png(payload.capture_png) or b"",
        anchor_payload=payload.anchor,
    )
    return {"roi": reading.roi, "text": reading.text, "confidence": reading.confidence, "detail": reading.detail}


@router.get("/{device_id}")
def get_instrument(device_id: str, request: Request) -> dict:
    """读取设备锚点配置。"""

    profile = _require(request, device_id)
    return instrument_detail(profile)


@router.put("/{device_id}")
def save_instrument(device_id: str, payload: InstrumentSaveRequest, request: Request) -> dict:
    """保存设备：创建锚点配置、逐视图保存截图、清理已删除视图的截图、复制设备图片。"""

    facade = get_facade(request)
    threshold = facade.settings().default_precheck_image_threshold
    anchors, views = _build_contract_payload(payload, threshold)
    main_view = next((v for v in views if v["view_id"] == "main"), None)
    if main_view is None:
        raise ValueError("必须包含 main 视图")
    if not anchors:
        raise ValueError("请至少添加一个锚点")
    if not str(main_view["window_signature"]["title_contains"] or "").strip():
        raise ValueError("请先在 main 视图填写主窗口标题，再保存弹窗视图")
    main_meta = next(v.capture_metadata for v in payload.views if v.view_id == "main")
    previous = facade.get_instrument(device_id)
    signature = main_view["window_signature"]
    profile = facade.create_calibration(
        device_id=device_id,
        title_contains=signature["title_contains"],
        anchors=anchors,
        views=views,
        capture_width=signature["screenshot_size"]["width"],
        capture_height=signature["screenshot_size"]["height"],
        capture_origin_x=signature["capture_origin_x"],
        capture_origin_y=signature["capture_origin_y"],
        capture_mode=signature["capture_mode"],
        capture_screen_origin_x=signature["capture_screen_origin_x"],
        capture_screen_origin_y=signature["capture_screen_origin_y"],
        capture_windows=signature["capture_windows"],
    )
    main_png = decode_png(payload.main_capture_png) or decode_png(
        next((v.capture_png for v in payload.views if v.view_id == "main"), None)
    )
    if main_png:
        facade.save_instrument_capture(profile.profile_id, main_png)
    for view in payload.views:
        if view.view_id == "main":
            continue
        data = decode_png(view.capture_png)
        if data:
            facade.save_instrument_capture(profile.profile_id, data, view_id=view.view_id)
    if previous is not None:
        kept = {v.view_id for v in payload.views}
        for stale in {view.view_id for view in previous.views} - kept:
            facade.delete_instrument_capture(profile.profile_id, view_id=stale)
    if payload.device_image_path:
        facade.save_device_image_path(profile.profile_id, payload.device_image_path)
    return instrument_detail(facade.get_instrument(profile.profile_id))


@router.delete("/{device_id}")
def delete_instrument(device_id: str, request: Request) -> dict:
    """删除设备及其截图。"""

    _require(request, device_id)
    get_facade(request).delete_instrument(device_id)
    return {"ok": True}


@router.get("/{device_id}/capture")
def get_capture(device_id: str, request: Request, view: str = "main") -> Response:
    """返回视图校准截图 PNG。"""

    profile = _require(request, device_id)
    data = get_facade(request).load_instrument_capture(profile.profile_id, view_id=view)
    if not data:
        raise HTTPException(status_code=404, detail=f"视图 {view} 没有校准截图")
    return Response(content=data, media_type="image/png")


@router.get("/{device_id}/image")
def get_image(device_id: str, request: Request) -> FileResponse:
    """返回设备展示图片。"""

    profile = _require(request, device_id)
    path = Path(get_facade(request).load_device_image_path(profile.profile_id) or "")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="设备没有设置图片")
    return FileResponse(path, media_type=_IMAGE_MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream"))


@router.post("/{device_id}/publish")
def publish_instrument(device_id: str, payload: PublishInstrumentRequest, request: Request) -> dict:
    """把设备同步到 SpecLabOS 并上传各视图截图。"""

    _require(request, device_id)
    failed = get_facade(request).sync_instrument_to_platform(
        device_id, payload.window_title, payload.image_path
    )
    return {"ok": not failed, "failed_views": list(failed)}


def _require(request: Request, device_id: str) -> AnchorsContract:
    profile = get_facade(request).get_instrument(device_id)
    if profile is None:
        raise HTTPException(status_code=404, detail=f"设备不存在: {device_id}")
    return profile


def _region(region, width: int, height: int) -> dict:
    pixel = region.model_dump()
    normalized = {
        "x": min(1.0, max(0.0, region.x / width)),
        "y": min(1.0, max(0.0, region.y / height)),
        "width": min(1.0, region.width / width),
        "height": min(1.0, region.height / height),
    }
    return {"pixel": pixel, "normalized": normalized}


def _anchor_dict(anchor: AnchorInput, width: int, height: int, threshold: float) -> dict:
    if anchor.precheck is not None and anchor.precheck.mode != "none":
        if anchor.precheck.region is None:
            raise ValueError(f"锚点 {anchor.id} 已配置执行前校验，但缺少校验区域")
        precheck = {
            "mode": anchor.precheck.mode,
            "region": _region(anchor.precheck.region, width, height),
            "image_threshold": (
                anchor.precheck.image_threshold
                if anchor.precheck.image_threshold is not None
                else threshold
            ),
            "ignore_case": True,
            "normalize_text": True,
        }
    else:
        precheck = None
    return {"id": anchor.id, "action_region": _region(anchor.action_region, width, height), "precheck": precheck}


def _view_anchor_payload(view: ViewInput, threshold: float) -> tuple[list[dict], dict]:
    meta: CaptureMetadataInput | None = view.capture_metadata
    if meta is None:
        raise ValueError(f"视图 {view.view_id} 缺少截图尺寸，无法计算归一化坐标")
    anchors = [_anchor_dict(a, meta.width, meta.height, threshold) for a in view.anchors]
    legacy_origin = (0, 0) if meta.capture_mode == "screen_canvas" else (meta.offset_x, meta.offset_y)
    view_payload = {
        "view_id": view.view_id,
        "window_signature": {
            "title_contains": view.title_contains,
            "screenshot_size": {"width": meta.width, "height": meta.height},
            "capture_origin_x": legacy_origin[0],
            "capture_origin_y": legacy_origin[1],
            "capture_mode": meta.capture_mode,
            "capture_screen_origin_x": meta.origin_x,
            "capture_screen_origin_y": meta.origin_y,
            "capture_windows": view.capture_windows or [],
        },
        "screenshot_size": {"width": meta.width, "height": meta.height},
        "anchors": anchors,
        "capture_asset_path": "capture.png" if view.view_id == "main" else f"views/{view.view_id}/capture.png",
    }
    return anchors, view_payload


def _build_contract_payload(payload: InstrumentSaveRequest, threshold: float) -> tuple[list[dict], list[dict]]:
    all_anchors: list[dict] = []
    views: list[dict] = []
    for view in payload.views:
        anchors, view_payload = _view_anchor_payload(view, threshold)
        all_anchors.extend(anchors)
        views.append(view_payload)
    return all_anchors, views
```
`app.py` 顶部 import 并在 `include_router(updates_router)` 后追加 `windows_router`、`instruments_router`。

- [ ] **Step 5: 运行测试通过**

Run: `.venv\Scripts\python.exe -m pytest tests/api -v`
Expected: 全部 PASS。

- [ ] **Step 6: 提交**

```bash
git add src/smartaccess/runtime/api/windows.py src/smartaccess/runtime/api/instruments.py src/smartaccess/runtime/api/schemas.py src/smartaccess/runtime/api/app.py tests/api/test_windows.py tests/api/test_instruments.py
git commit -m "新增窗口截图与设备接入 API 端点

- 扫描窗口与结构化截图，成功后把主窗口拉回前台
- 设备保存时由服务端计算归一化坐标、逐视图落盘并清理已删除视图截图
- 设备发布、AI 辅助接入与 OCR 校验预览端点"
```

---

### Task 9: 工作流端点

**Files:**
- Create: `src/smartaccess/runtime/api/workflows.py`
- Modify: `src/smartaccess/runtime/api/schemas.py`（`workflow_summary`、`workflow_to_dict`、`run_summary`）
- Modify: `src/smartaccess/runtime/api/app.py`
- Test: `tests/api/test_workflows.py`

**Interfaces:**
- Produces: `GET /api/workflows`、`GET /api/workflows/ai-label`、`GET /api/workflows/increment-preview?workflow_id&rule`、`POST /api/workflows/standardize`、`POST /api/workflows/ai-draft`、`GET/PUT/DELETE /api/workflows/{workflow_id}`、`GET .../run-summary`、`GET .../input-fields`。
- 序列化：`workflow_summary(workflow) -> {workflow_id, anchor_profile, lifecycle_state, author, template_label, step_count}`；`run_summary(facade, workflow) -> dict`（字段同 `monitoring_vm.WorkflowRunSummary`）。

- [ ] **Step 1: 写失败测试**

`tests/api/test_workflows.py`:
```python
"""工作流端点测试。"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from .test_instruments import _DEVICE, _payload


def _workflow(workflow_id: str = "wf_demo") -> dict:
    return {
        "metadata": {
            "workflow_id": workflow_id,
            "anchor_profile": _DEVICE,
            "author": "tester",
            "lifecycle_state": "Draft",
            "experiment_type": "generic_automation",
        },
        "steps": [
            {"id": "step_1", "action": "type", "anchor_id": "start_button", "value": "{input}"},
            {"id": "step_2", "action": "click", "anchor_id": "start_button"},
            {"id": "step_3", "action": "ocr", "anchor_id": "start_button", "expected_text": "完成", "match_mode": "contains"},
        ],
        "retry_policy": {"max_attempts": 1},
    }


def test_save_list_get_delete_workflow(auth: TestClient) -> None:
    created = auth.put("/api/workflows/wf_demo", json=_workflow())
    assert created.status_code == 200, created.text
    assert created.json()["metadata"]["workflow_id"] == "wf_demo"
    listed = auth.get("/api/workflows").json()
    assert [w["workflow_id"] for w in listed] == ["wf_demo"]
    assert listed[0]["step_count"] == 3
    fetched = auth.get("/api/workflows/wf_demo").json()
    assert [s["id"] for s in fetched["steps"]] == ["step_1", "step_2", "step_3"]
    assert auth.delete("/api/workflows/wf_demo").json() == {"ok": True}
    assert auth.get("/api/workflows/wf_demo").status_code == 404


def test_save_rejects_id_mismatch(auth: TestClient) -> None:
    assert auth.put("/api/workflows/other", json=_workflow("wf_demo")).status_code == 400


def test_standardize_reports_issues(auth: TestClient) -> None:
    result = auth.post("/api/workflows/standardize", json=_workflow()).json()
    assert result["ok"] is False
    assert result["issues"]


def test_run_summary_without_device(auth: TestClient) -> None:
    auth.put("/api/workflows/wf_demo", json=_workflow())
    data = auth.get("/api/workflows/wf_demo/run-summary").json()
    assert data["device_found"] is False
    assert data["status_text"] == "未找到绑定设备配置"


def test_run_summary_with_device(auth: TestClient) -> None:
    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    auth.put("/api/workflows/wf_demo", json=_workflow())
    data = auth.get("/api/workflows/wf_demo/run-summary").json()
    assert data["device_found"] is True
    assert data["anchor_count"] == 2
    assert data["ocr_anchor_count"] == 1


def test_input_fields(auth: TestClient) -> None:
    auth.put("/api/workflows/wf_demo", json=_workflow())
    fields = auth.get("/api/workflows/wf_demo/input-fields").json()
    assert fields == [
        {"step_id": "step_1", "action": "type", "anchor_id": "start_button", "template": "{input}"}
    ]


def test_increment_preview(auth: TestClient) -> None:
    rule = {"pattern": "{device_id}-{counter:03d}", "start": 1, "width": 3, "sequence_key": "default"}
    data = auth.get(
        "/api/workflows/increment-preview", params={"workflow_id": "wf_demo", "rule": json.dumps(rule)}
    ).json()
    assert data["value"] == 1


def test_ai_draft_without_generator_is_409(auth: TestClient) -> None:
    response = auth.post("/api/workflows/ai-draft", json={"prompt": "打开软件", "context": {}})
    assert response.status_code == 409
    assert auth.get("/api/workflows/ai-label").json()["label"] == "未配置"
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/api/test_workflows.py -v`
Expected: 404。

- [ ] **Step 3: schemas.py 追加工作流序列化**

```python
def workflow_summary(workflow: WorkflowContract) -> dict:
    """生成工作流列表项。

    Args:
        workflow: 工作流契约。

    Returns:
        列表使用的摘要字典。
    """

    meta = workflow.metadata
    return {
        "workflow_id": str(meta.workflow_id),
        "anchor_profile": str(meta.anchor_profile or ""),
        "lifecycle_state": str(meta.lifecycle_state),
        "author": str(meta.author or ""),
        "template_label": template_label(meta.template_id, meta.template_version),
        "step_count": len(workflow.steps),
    }


def template_label(template_id, template_version) -> str:
    """格式化模板版本标签。"""

    if template_id and template_version:
        return f"{template_id}@{template_version}"
    if template_id:
        return str(template_id)
    return "-"


def run_summary(facade, workflow: WorkflowContract) -> dict:
    """生成工作流与绑定设备的运行摘要（与旧监控页一致）。"""

    meta = workflow.metadata
    profile_id = str(meta.anchor_profile or "")
    base = {
        "workflow_id": str(meta.workflow_id),
        "lifecycle_state": str(meta.lifecycle_state),
        "template_label": template_label(meta.template_id, meta.template_version),
        "anchor_profile": profile_id,
    }
    profile = facade.get_instrument(profile_id)
    if profile is None:
        return {**base, "device_found": False, "status_text": "未找到绑定设备配置", "title_contains": None,
                "match_mode": "equals", "process_name": None, "anchor_count": 0, "ocr_anchor_count": 0, "actions": []}
    ocr_count = sum(
        1 for a in profile.anchors if a.precheck is not None and a.precheck.mode in {"text", "image_text"}
    )
    signature = profile.window_signature
    return {
        **base,
        "device_found": True,
        "status_text": "已绑定设备配置",
        "title_contains": signature.title_contains,
        "match_mode": signature.match_mode or "equals",
        "process_name": signature.process_name,
        "anchor_count": len(profile.anchors),
        "ocr_anchor_count": ocr_count,
        "actions": list(profile.actions),
    }
```
import 区加 `from smartaccess.shared.contracts.workflow import WorkflowContract`。

- [ ] **Step 4: 实现 workflows.py**

`src/smartaccess/runtime/api/workflows.py`:
```python
"""工作流端点：增删改查、标准化检查、AI 生成与递增预览。"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from smartaccess.runtime.api.deps import get_facade
from smartaccess.runtime.api.schemas import AiDraftRequest, run_summary, workflow_summary
from smartaccess.runtime.application.workflow_input_resolver import runtime_input_fields
from smartaccess.shared.contracts.workflow import WorkflowContract

router = APIRouter(prefix="/api/workflows")


class IncrementPreviewRequest(BaseModel):
    """递增输入预览查询参数。"""

    workflow_id: str = ""
    rule: str = "{}"


def _require_workflow(facade, workflow_id: str) -> WorkflowContract:
    workflow = facade.get_workflow(workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail=f"工作流不存在: {workflow_id}")
    return workflow


@router.get("")
def list_workflows(request: Request) -> list[dict]:
    """列出工作流。"""

    return [workflow_summary(w) for w in get_facade(request).list_workflows()]


@router.get("/ai-label")
def ai_label(request: Request) -> dict:
    """返回当前文字模型标签。"""

    return {"label": get_facade(request).workflow_ai_label()}


@router.get("/increment-preview")
def increment_preview(payload: IncrementPreviewRequest, request: Request) -> dict:
    """预览递增输入的下一个计数值。"""

    try:
        rule = json.loads(payload.rule or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="递增规则不是合法 JSON") from exc
    if not isinstance(rule, dict):
        raise HTTPException(status_code=400, detail="递增规则必须是 JSON 对象")
    return {"value": get_facade(request).preview_increment_value(payload.workflow_id, rule)}


@router.post("/standardize")
def standardize(payload: dict, request: Request) -> dict:
    """执行标准化检查。"""

    result = get_facade(request).standardize(_validate(payload))
    return {"ok": bool(result.ok), "issues": list(result.issues)}


@router.post("/ai-draft")
def ai_draft(payload: AiDraftRequest, request: Request) -> dict:
    """调用文字模型生成工作流（生成后已自动保存）。"""

    facade = get_facade(request)
    workflow = facade.draft_workflow_from_prompt(payload.prompt, payload.context)
    return {"workflow": workflow.model_dump(mode="json"), "reasoning": facade.workflow_ai_reasoning()}


@router.get("/{workflow_id}")
def get_workflow(workflow_id: str, request: Request) -> dict:
    """读取工作流。"""

    return _require_workflow(get_facade(request), workflow_id).model_dump(mode="json")


@router.put("/{workflow_id}")
def save_workflow(workflow_id: str, payload: dict, request: Request) -> dict:
    """保存工作流；路径 ID 必须与元数据一致。"""

    workflow = _validate(payload)
    if str(workflow.metadata.workflow_id) != workflow_id:
        raise ValueError("路径中的工作流 ID 与内容不一致")
    saved = get_facade(request).save_workflow(workflow)
    return saved.model_dump(mode="json")


@router.delete("/{workflow_id}")
def delete_workflow(workflow_id: str, request: Request) -> dict:
    """删除工作流草稿。"""

    _require_workflow(get_facade(request), workflow_id)
    get_facade(request).delete_workflow(workflow_id)
    return {"ok": True}


@router.get("/{workflow_id}/run-summary")
def workflow_run_summary(workflow_id: str, request: Request) -> dict:
    """返回工作流与绑定设备的运行摘要。"""

    facade = get_facade(request)
    return run_summary(facade, _require_workflow(facade, workflow_id))


@router.get("/{workflow_id}/input-fields")
def input_fields(workflow_id: str, request: Request) -> list[dict]:
    """返回运行前需人工填写的字段。"""

    facade = get_facade(request)
    return [
        {"step_id": f.step_id, "action": f.action, "anchor_id": f.anchor_id, "template": f.template}
        for f in runtime_input_fields(_require_workflow(facade, workflow_id))
    ]


def _validate(payload: dict) -> WorkflowContract:
    try:
        return WorkflowContract.model_validate(payload)
    except Exception as exc:  # noqa: BLE001 - pydantic 校验错误统一转 400
        raise ValueError(f"工作流内容不合法：{exc}") from exc
```
`app.py` 挂载 `workflows_router`（在 `instruments_router` 之后）。

- [ ] **Step 5: 运行测试通过**

Run: `.venv\Scripts\python.exe -m pytest tests/api/test_workflows.py -v`
Expected: 全部 PASS。

- [ ] **Step 6: 提交**

```bash
git add src/smartaccess/runtime/api/workflows.py src/smartaccess/runtime/api/schemas.py src/smartaccess/runtime/api/app.py tests/api/test_workflows.py
git commit -m "新增工作流 API 端点

- 增删改查、标准化检查、AI 生成、递增输入预览
- 运行摘要与运行前输入字段端点，与旧监控页口径一致"
```

---

### Task 10: 运行、模板与概览端点

**Files:**
- Create: `src/smartaccess/runtime/api/runs.py`
- Create: `src/smartaccess/runtime/api/templates.py`
- Create: `src/smartaccess/runtime/api/dashboard.py`
- Modify: `src/smartaccess/runtime/api/schemas.py`（`trace_to_dict`、`template_to_dict`、`stats_to_dict`）
- Modify: `src/smartaccess/runtime/api/app.py`
- Test: `tests/api/test_runs.py`、`tests/api/test_templates.py`

**Interfaces:**
- Produces: 运行 `GET /api/runs?limit=`、`POST /api/runs`、`GET /api/runs/{session}`（含 `trace`）、`GET .../trace`、`POST .../stop`、`POST .../confirm`、`GET .../screenshot?path=`、`GET .../artifact`；模板 `GET /api/templates?query&status&source`、`GET /next-version?workflow_id`、`POST /publish`、`POST /sync-cloud`、`DELETE /{id}/{version}?scope`、`POST /{id}/{version}/run`、`GET /{id}/{version}/input-fields`；`GET /api/dashboard`。
- `broker` 订阅在 `attach_runtime` 中完成：确认状态经 `hub.publish` 广播。

- [ ] **Step 1: 写失败测试**

`tests/api/test_runs.py`:
```python
"""运行端点测试。"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from .test_instruments import _DEVICE, _payload
from .test_workflows import _workflow


def _seed(auth: TestClient) -> None:
    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    auth.put("/api/workflows/wf_demo", json=_workflow())


def test_start_and_get_run(auth: TestClient) -> None:
    _seed(auth)
    response = auth.post("/api/runs", json={"workflow_id": "wf_demo", "runtime_inputs": {"step_1": "A-1"}})
    assert response.status_code == 201, response.text
    session = response.json()
    assert session["workflow_id"] == "wf_demo"
    assert session["trigger_source"] == "local"
    deadline = time.time() + 5
    while time.time() < deadline:
        detail = auth.get(f"/api/runs/{session['session_id']}").json()
        if detail["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.05)
    assert detail["status"] in {"completed", "failed"}
    assert isinstance(detail["trace"], list)


def test_start_without_required_input_is_400(auth: TestClient) -> None:
    _seed(auth)
    response = auth.post("/api/runs", json={"workflow_id": "wf_demo", "runtime_inputs": {}})
    assert response.status_code == 400


def test_start_unknown_workflow_is_404(auth: TestClient) -> None:
    assert auth.post("/api/runs", json={"workflow_id": "nope"}).status_code == 404


def test_stop_unknown_session(auth: TestClient) -> None:
    assert auth.post("/api/runs/run_x/stop", json={"reason": "x"}).json() == {"ok": False}


def test_confirm_without_pending(auth: TestClient) -> None:
    assert auth.post("/api/runs/run_x/confirm", json={"confirmed": True}).json() == {"ok": False}


def test_screenshot_path_outside_runs_is_403(auth: TestClient, tmp_path) -> None:
    outside = tmp_path / "secret.png"
    outside.write_bytes(b"x")
    response = auth.get("/api/runs/run_x/screenshot", params={"path": str(outside)})
    assert response.status_code == 403


def test_list_sessions(auth: TestClient) -> None:
    _seed(auth)
    auth.post("/api/runs", json={"workflow_id": "wf_demo", "runtime_inputs": {"step_1": "A-1"}})
    assert len(auth.get("/api/runs").json()) == 1


def test_dashboard(auth: TestClient) -> None:
    _seed(auth)
    data = auth.get("/api/dashboard").json()
    assert data["workflow_count"] == 1
    assert data["devices"] == [{"device_id": _DEVICE, "status": "ready"}]
```
（`devices[0].status` 以 `WorkspaceService` 实际输出为准；若不是 `"ready"`，改为断言 `"device_id" in data["devices"][0]`。）

`tests/api/test_templates.py`:
```python
"""模板端点测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from .test_instruments import _DEVICE, _payload
from .test_workflows import _workflow


def _seed(auth: TestClient) -> None:
    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    auth.put("/api/workflows/wf_demo", json=_workflow())


def test_next_version_starts_at_default(auth: TestClient) -> None:
    _seed(auth)
    assert auth.get("/api/templates/next-version", params={"workflow_id": "wf_demo"}).json() == {"version": "1.0.0"}


def test_publish_new_version_bumps(auth: TestClient) -> None:
    _seed(auth)
    first = auth.post(
        "/api/templates/publish",
        json={"workflow_id": "wf_demo", "template_id": "tpl", "version": "1.0.0", "mode": "overwrite"},
    )
    assert first.status_code == 200, first.text
    assert first.json()["source"] == "smartaccess"
    second = auth.post(
        "/api/templates/publish",
        json={"workflow_id": "wf_demo", "template_id": "tpl", "version": "1.0.0", "mode": "new_version"},
    )
    assert second.json()["identity"]["template_version"] == "1.0.1"
    listed = auth.get("/api/templates", params={"source": "smartaccess"}).json()
    assert len(listed) == 2


def test_delete_local_template(auth: TestClient) -> None:
    _seed(auth)
    auth.post(
        "/api/templates/publish",
        json={"workflow_id": "wf_demo", "template_id": "tpl", "version": "1.0.0", "mode": "overwrite"},
    )
    response = auth.delete("/api/templates/tpl/1.0.0", params={"scope": "local"})
    assert response.json() == {"ok": True}
    assert auth.get("/api/templates").json() == []


def test_run_template_starts_session(auth: TestClient) -> None:
    _seed(auth)
    auth.post(
        "/api/templates/publish",
        json={"workflow_id": "wf_demo", "template_id": "tpl", "version": "1.0.0", "mode": "overwrite"},
    )
    response = auth.post(
        "/api/templates/tpl/1.0.0/run", json={"runtime_inputs": {"step_1": "B-1"}}
    )
    assert response.status_code == 201, response.text
    assert response.json()["workflow_id"] == "wf_demo"


def test_sync_cloud_reports_stats(auth: TestClient) -> None:
    data = auth.post("/api/templates/sync-cloud").json()
    assert {"local_count", "cloud_count", "failed_count", "cloud_available"} <= set(data)
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/api/test_runs.py tests/api/test_templates.py -v`
Expected: 404。

- [ ] **Step 3: schemas.py 与 deps.py 追加**

`schemas.py` 追加：
```python
class StartRunRequest(BaseModel):
    """启动运行请求。"""

    workflow_id: str
    runtime_inputs: dict[str, str] | None = None
    trigger_source: str = "local"


class StopRunRequest(BaseModel):
    """停止运行请求。"""

    reason: str = "用户请求停止"


class ConfirmRunRequest(BaseModel):
    """回应人工确认请求。"""

    confirmed: bool
    step_id: str | None = None


class PublishTemplateRequest(BaseModel):
    """发布模板请求。"""

    workflow_id: str
    template_id: str | None = None
    version: str = "1.0.0"
    mode: str = "overwrite"


class TemplateRunRequest(BaseModel):
    """按模板启动运行请求。"""

    runtime_inputs: dict[str, str] | None = None


def trace_to_dict(record) -> dict:
    """序列化运行轨迹记录。"""

    return record.model_dump(mode="json")


def template_to_dict(record) -> dict:
    """序列化模板记录。"""

    identity = record.identity
    return {
        "identity": {
            "template_id": identity.template_id,
            "template_version": identity.template_version,
        },
        "template_id": identity.template_id,
        "template_version": identity.template_version,
        "status": str(record.status.value),
        "anchor_profile": record.anchor_profile,
        "source": record.source,
        "published_at": record.published_at.isoformat() if getattr(record.published_at, "isoformat", None) else str(record.published_at or ""),
        "workflow_id": record.workflow_id,
        "error": record.error,
        "pulled": bool(record.pulled),
        "runnable": bool(record.runnable),
        "platform_updated_at": getattr(record.platform_updated_at, "isoformat", lambda: record.platform_updated_at)(),
        "platform_source": record.platform_source,
    }


def stats_to_dict(stats) -> dict:
    """序列化模板统计。"""

    return {
        "local_count": stats.local_count,
        "cloud_count": stats.cloud_count,
        "failed_count": stats.failed_count,
        "cloud_available": bool(stats.cloud_available),
    }
```
`deps.py` 的 `attach_runtime` 末尾追加（需 `from smartaccess.runtime.api.ws import EventHub` 仅为类型提示，不导入）：
```python
    hub = app.state.hub
    if broker is not None:
        broker.subscribe(
            lambda pending, kind: hub.publish(
                {
                    "type": f"confirmation.{kind}",
                    "request": pending.to_dict(),
                    **({"confirmed": _last_confirmed(broker, pending)} if kind == "resolved" else {}),
                }
            )
        )
```
`resolved` 消息里的 `confirmed` 值在 `resolve()` 设置 `waiter.result` 之后才可读，而 `_notify` 在设置之后调用，因此可通过给 `PendingConfirmation` 附加 `confirmed` 字段实现：把 `ConfirmationBroker._notify(pending, kind, confirmed=None)` 改为带 `confirmed` 参数，listener 签名变为 `(pending, kind, confirmed)`。修改 Task 3 的 broker：
```python
ConfirmationListener = Callable[["PendingConfirmation", str, bool | None], None]
# _notify(self, pending, kind, confirmed=None)；resolve/resolve_all 传入 waiter.result；handler 传 None
```
同步更新 `tests/integration/test_confirmation_broker.py` 的订阅 lambda 为三参数：`lambda kind, pending, confirmed: ...`（注意参数顺序为 `(pending, kind, confirmed)`）。
`attach_runtime` 内：
```python
        broker.subscribe(
            lambda pending, kind, confirmed: hub.publish(
                {
                    "type": f"confirmation.{kind}",
                    "request": pending.to_dict(),
                    "confirmed": confirmed,
                }
            )
        )
```

- [ ] **Step 4: 实现 runs.py / templates.py / dashboard.py**

`src/smartaccess/runtime/api/runs.py`:
```python
"""运行端点：启动、停止、会话、轨迹、人工确认与截图。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from smartaccess.runtime.api.deps import get_broker, get_facade
from smartaccess.runtime.api.schemas import (
    ConfirmRunRequest,
    StartRunRequest,
    StopRunRequest,
    session_to_dict,
    trace_to_dict,
)
from smartaccess.shared.contracts.run_trace import RunTraceRecord

router = APIRouter(prefix="/api/runs")


@router.get("")
def list_runs(request: Request, limit: int = 50) -> list[dict]:
    """列出最近的运行会话。"""

    return [session_to_dict(s) for s in get_facade(request).recent_sessions(limit)]


@router.post("", status_code=201)
def start_run(payload: StartRunRequest, request: Request) -> dict:
    """启动工作流运行。"""

    facade = get_facade(request)
    workflow = facade.get_workflow(payload.workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail=f"工作流不存在: {payload.workflow_id}")
    session = facade.start_run(
        workflow,
        background=True,
        runtime_inputs=payload.runtime_inputs,
        trigger_source=payload.trigger_source,
    )
    return session_to_dict(session)


@router.get("/{session_id}")
def get_run(session_id: str, request: Request) -> dict:
    """返回会话详情与轨迹。"""

    facade = get_facade(request)
    session = _require(facade, session_id)
    trace = facade.get_trace(session_id)
    return {**session_to_dict(session), "trace": [trace_to_dict(r) for r in trace]}


@router.get("/{session_id}/trace")
def get_trace(session_id: str, request: Request) -> list[dict]:
    """返回运行轨迹记录。"""

    facade = get_facade(request)
    _require(facade, session_id)
    return [trace_to_dict(r) for r in facade.get_trace(session_id)]


@router.post("/{session_id}/stop")
def stop_run(session_id: str, payload: StopRunRequest, request: Request) -> dict:
    """请求停止运行。"""

    return {"ok": bool(get_facade(request).request_run_stop(session_id, reason=payload.reason))}


@router.post("/{session_id}/confirm")
def confirm_run(session_id: str, payload: ConfirmRunRequest, request: Request) -> dict:
    """回应人工确认；未指定步骤且该会话只有一个待确认项时自动匹配。"""

    broker = get_broker(request)
    step_id = payload.step_id
    if not step_id:
        pending = [p for p in broker.pending() if p.session_id == session_id]
        if len(pending) != 1:
            return {"ok": False}
        step_id = pending[0].step_id
    return {"ok": broker.resolve(session_id, step_id, payload.confirmed)}


@router.get("/{session_id}/screenshot")
def get_screenshot(session_id: str, request: Request, path: str) -> FileResponse:
    """返回轨迹截图；只允许访问工作区 runs 目录内的文件。"""

    facade = get_facade(request)
    workspace = Path(facade.workspace_dir()).resolve()
    target = Path(path).resolve()
    if workspace not in target.parents or "runs" not in target.parts:
        raise HTTPException(status_code=403, detail="只能访问工作区 runs 目录内的截图")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="截图文件不存在")
    return FileResponse(target, media_type="image/png")


@router.get("/{session_id}/artifact")
def get_artifact(session_id: str, request: Request) -> dict:
    """返回轨迹文件与产物目录。"""

    facade = get_facade(request)
    _require(facade, session_id)
    trace = facade.get_trace(session_id)
    trace_path = next((Path(r.screenshot_path).parent for r in trace if r.screenshot_path), None)
    artifact_dir = Path(facade.workspace_dir()) / "runs" / session_id
    return {"artifact_dir": str(artifact_dir), "trace_path": str(artifact_dir / "run_trace.jsonl"), "screenshot_dir": str(trace_path) if trace_path else None}


def _require(facade, session_id: str):
    session = facade.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"会话不存在: {session_id}")
    return session
```
`RunTraceRecord` import 未用则删除。

`src/smartaccess/runtime/api/templates.py`:
```python
"""模板/平台端点。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from smartaccess.runtime.api.deps import get_facade
from smartaccess.runtime.api.schemas import (
    PublishTemplateRequest,
    TemplateRunRequest,
    stats_to_dict,
    template_to_dict,
)
from smartaccess.runtime.application.workflow_input_resolver import runtime_input_fields
from smartaccess.shared.contracts.workflow import WorkflowContract

router = APIRouter(prefix="/api/templates")
DEFAULT_TEMPLATE_VERSION = "1.0.0"


@router.get("")
def list_templates(request: Request, query: str = "", status: str = "", source: str = "") -> list[dict]:
    """按条件列出模板。"""

    return [template_to_dict(r) for r in get_facade(request).search_templates(query=query, status=status, source=source)]


@router.get("/next-version")
def next_version(request: Request, workflow_id: str) -> dict:
    """计算模板的下一个版本号。"""

    return {"version": _next_version(get_facade(request), workflow_id)}


@router.post("/publish")
def publish(payload: PublishTemplateRequest, request: Request) -> dict:
    """发布工作流为模板；已存在时可覆盖或发布新版本。"""

    facade = get_facade(request)
    workflow = facade.get_workflow(payload.workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail=f"工作流不存在: {payload.workflow_id}")
    template_id = payload.template_id or payload.workflow_id
    version = payload.version or DEFAULT_TEMPLATE_VERSION
    existing = facade.search_templates(query=template_id)
    same = [r for r in existing if r.identity.template_id == template_id and r.identity.template_version == version]
    if same:
        record = same[0]
        if record.source == "cloud" and record.platform_source != "smartaccess":
            raise ValueError("云端创建的模板不能用发布覆盖，请在平台上操作")
        if payload.mode == "new_version":
            version = _next_version(facade, template_id)
    workflow = WorkflowContract.model_validate(workflow.model_dump(mode="json", exclude_none=True))
    workflow.metadata.template_id = template_id
    workflow.metadata.template_version = version
    return template_to_dict(facade.publish_template(workflow))


@router.post("/sync-cloud")
def sync_cloud(request: Request) -> dict:
    """同步云端模板索引。"""

    return stats_to_dict(get_facade(request).refresh_cloud_templates())


@router.delete("/{template_id}/{version}")
def delete_template(template_id: str, version: str, request: Request, scope: str = "local") -> dict:
    """删除模板版本；scope=cloud_first 时先删云端再删本地副本。"""

    facade = get_facade(request)
    if scope == "cloud_first":
        facade.delete_template_version_cloud_first(template_id, version, force=True)
    else:
        facade.delete_template_version(template_id, version, force=True)
    return {"ok": True}


@router.get("/{template_id}/{version}/input-fields")
def input_fields(template_id: str, version: str, request: Request) -> list[dict]:
    """返回模板运行前需填写的字段。"""

    workflow = get_facade(request).load_runnable_template(template_id, version)
    return [
        {"step_id": f.step_id, "action": f.action, "anchor_id": f.anchor_id, "template": f.template}
        for f in runtime_input_fields(workflow)
    ]


@router.post("/{template_id}/{version}/run", status_code=201)
def run_template(template_id: str, version: str, payload: TemplateRunRequest, request: Request) -> dict:
    """按模板内容启动一次本地运行。"""

    from smartaccess.runtime.api.schemas import session_to_dict

    facade = get_facade(request)
    workflow = facade.load_runnable_template(template_id, version)
    session = facade.start_run(workflow, background=True, runtime_inputs=payload.runtime_inputs, trigger_source="local")
    return session_to_dict(session)


def _next_version(facade, template_id: str) -> str:
    versions = [r.identity.template_version for r in facade.list_templates() if r.identity.template_id == template_id]
    semantic = [tuple(int(p) for p in v.split(".")) for v in versions if _is_semantic(v)]
    if semantic:
        major, minor, patch = max(semantic)
        return f"{major}.{minor}.{patch + 1}"
    numeric = [int(v) for v in versions if v.isdigit()]
    return str(max(numeric) + 1) if numeric else DEFAULT_TEMPLATE_VERSION


def _is_semantic(version: str) -> bool:
    parts = version.split(".")
    return len(parts) == 3 and all(part.isdigit() for part in parts)
```

`src/smartaccess/runtime/api/dashboard.py`:
```python
"""运行概览端点。"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Request

from smartaccess.runtime.api.deps import get_facade

router = APIRouter(prefix="/api")


@router.get("/dashboard")
def dashboard(request: Request) -> dict:
    """返回概览投影。"""

    projection = get_facade(request).dashboard()
    data = asdict(projection)
    data["devices"] = [{"device_id": d.device_id, "status": str(d.status)} for d in projection.devices]
    return data
```
`app.py` 挂载三个路由。

- [ ] **Step 5: 运行测试通过**

Run: `.venv\Scripts\python.exe -m pytest tests/api tests/integration/test_confirmation_broker.py -v`
Expected: 全部 PASS。

- [ ] **Step 6: 提交**

```bash
git add src/smartaccess/runtime/api/runs.py src/smartaccess/runtime/api/templates.py src/smartaccess/runtime/api/dashboard.py src/smartaccess/runtime/api/schemas.py src/smartaccess/runtime/api/deps.py src/smartaccess/runtime/api/app.py src/smartaccess/runtime/confirmation.py tests/api/test_runs.py tests/api/test_templates.py tests/integration/test_confirmation_broker.py
git commit -m "新增运行、模板与概览 API 端点

- 启动/停止运行、会话轨迹、人工确认回应与受限截图访问
- 模板发布（覆盖/新版本）、云同步、删除与按模板运行
- 确认状态经 WebSocket 广播，resolved 消息携带回应结果"
```

---

### Task 11: 数据采集与系统设置端点

**Files:**
- Create: `src/smartaccess/runtime/api/collection.py`
- Create: `src/smartaccess/runtime/api/settings_api.py`
- Modify: `src/smartaccess/runtime/api/deps.py`（`attach_runtime` 创建 `app.state.collector`）
- Modify: `src/smartaccess/runtime/api/app.py`
- Test: `tests/api/test_collection.py`、`tests/api/test_settings.py`

**Interfaces:**
- Produces: `GET/PUT /api/collection/config`、`POST /api/collection/start|stop`、`GET /api/collection/status`、`GET /api/collection/terminal-failures`、`POST /api/collection/terminal-failures/{item_id}/retry`；`GET/PUT /api/settings`、`POST /api/settings/reset`。`settings_to_dict(settings)`、`SETTING_FIELDS`（39 键的元数据：label/section/option/key/kind）。

- [ ] **Step 1: 写失败测试**

`tests/api/test_collection.py`:
```python
"""数据采集端点测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from .test_instruments import _DEVICE, _payload


def test_default_config_and_save(auth: TestClient, tmp_path) -> None:
    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    config = auth.get("/api/collection/config").json()
    assert config["collector"]["collector_id"]
    assert config["site_choices"] == [_DEVICE]
    assert config["watchers"] == []
    watcher_dir = tmp_path / "watch-me"
    watcher_dir.mkdir()
    config["collector"]["collector_id"] = "collector-1"
    config["watchers"] = [
        {"name": "w1", "site": _DEVICE, "type": "directory", "path": str(watcher_dir), "data_type": "report", "patterns": ["*"], "recursive": True}
    ]
    assert auth.put("/api/collection/config", json=config).status_code == 200
    again = auth.get("/api/collection/config").json()
    assert again["collector"]["collector_id"] == "collector-1"
    assert again["watchers"][0]["name"] == "w1"


def test_save_requires_existing_directory(auth: TestClient, tmp_path) -> None:
    config = auth.get("/api/collection/config").json()
    config["watchers"] = [{"name": "w1", "site": "", "type": "file", "path": str(tmp_path / "missing.txt"), "data_type": "report", "patterns": ["*"]}]
    response = auth.put("/api/collection/config", json=config)
    assert response.status_code == 400


def test_start_requires_env(auth: TestClient) -> None:
    response = auth.post("/api/collection/start", json={"upload_existing": True})
    assert response.status_code == 400
    assert "SMARTACCESS_DEVICE_ID" in response.json()["detail"]


def test_status_when_stopped(auth: TestClient) -> None:
    data = auth.get("/api/collection/status").json()
    assert data["state"] == "stopped"
    assert data["running"] is False
    assert auth.get("/api/collection/terminal-failures").json() == []
```

`tests/api/test_settings.py`:
```python
"""系统设置端点测试。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from smartaccess.shared.config.settings import AppSettings


def test_get_settings_lists_all_keys(auth: TestClient) -> None:
    data = auth.get("/api/settings").json()
    assert len(data["editable_keys"]) == 39
    assert "SMARTACCESS_OCR_MODE" in data["options"]
    assert data["values"]["SMARTACCESS_AUTOMATION_PROVIDER"] == "stub"
    assert data["env_file_exists"] is False or isinstance(data["env_file"], str)


def test_put_settings_persists_overrides(auth: TestClient, settings, tmp_path: Path) -> None:
    response = auth.put(
        "/api/settings",
        json={
            "overrides": {"SMARTACCESS_DEVICE_ID": "pc-01", "SMARTACCESS_DEFAULT_ACTION_WAIT_SECONDS": "2.5"},
            "workspace_dir": str(tmp_path),
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["restart_required"] is True
    assert settings.default_action_wait_seconds == 2.5
    saved = AppSettings.load_user_overrides(tmp_path)
    assert saved["SMARTACCESS_DEVICE_ID"] == "pc-01"


def test_reset_settings(auth: TestClient, tmp_path: Path) -> None:
    auth.put("/api/settings", json={"overrides": {"SMARTACCESS_DEVICE_ID": "pc-01"}, "workspace_dir": str(tmp_path)})
    assert auth.post("/api/settings/reset").json() == {"ok": True}
    assert AppSettings.load_user_overrides(tmp_path) == {}


def test_put_requires_workspace(auth: TestClient) -> None:
    response = auth.put("/api/settings", json={"overrides": {}, "workspace_dir": ""})
    assert response.status_code == 400
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/api/test_collection.py tests/api/test_settings.py -v`
Expected: 404。

- [ ] **Step 3: 实现 collection.py**

`src/smartaccess/runtime/api/collection.py`:
```python
"""数据采集端点。"""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import BaseModel

from smartaccess.data_collection.config import (
    CollectionConfig,
    WatcherConfig,
    default_config,
    load_config,
    save_config,
    validate_config,
)
from smartaccess.data_collection.controller import CollectionController
from smartaccess.runtime.api.deps import get_facade

router = APIRouter(prefix="/api/collection")


class CollectionStartRequest(BaseModel):
    """启动采集请求。"""

    upload_existing: bool = True
    force_upload_existing: bool = False


def _controller(request: Request) -> CollectionController:
    collector = getattr(request.app.state, "collector", None)
    if collector is None:
        collector = CollectionController()
        request.app.state.collector = collector
    return collector


def _config_path(request: Request) -> Path:
    return get_facade(request).workspace_dir() / "data_collection" / "collector.yaml"


def _with_environment(request: Request, config: CollectionConfig, *, require_values: bool) -> CollectionConfig:
    settings = get_facade(request).settings()
    device_id = settings.device_id.strip()
    base_url = (settings.speclabos_base_url or "").strip().rstrip("/")
    datahub_key = (settings.speclabos_datahub_key or "").strip()
    if require_values and not device_id:
        raise ValueError("请先在 .env 中配置 SMARTACCESS_DEVICE_ID")
    if require_values and not base_url:
        raise ValueError("请先在 .env 中配置 SPECLABOS_BASE_URL")
    if require_values and not datahub_key:
        raise ValueError("请先在 .env 中配置 SPECLABOS_DATAHUB_KEY")
    return replace(
        config,
        collector=replace(config.collector, device_id=device_id),
        server=replace(config.server, base_url=base_url, api_token=datahub_key),
    )


def _config_to_dict(config: CollectionConfig) -> dict:
    data = asdict(config)
    data["queue"]["sqlite_path"] = str(config.queue.sqlite_path)
    for watcher in data["watchers"]:
        watcher["path"] = str(watcher["path"])
    return data


def _dict_to_config(raw: dict, base: CollectionConfig) -> CollectionConfig:
    watchers = [
        WatcherConfig(
            name=str(w.get("name") or ""),
            type=str(w.get("type") or "file"),
            path=Path(str(w.get("path") or "")),
            patterns=[str(p) for p in (w.get("patterns") or ["*"])],
            recursive=bool(w.get("recursive", True)),
            data_type=str(w.get("data_type") or "other"),
            settle_seconds=int(w.get("settle_seconds", 5)),
            watch_updates=bool(w.get("watch_updates", False)),
            update_debounce_seconds=(int(w["update_debounce_seconds"]) if w.get("update_debounce_seconds") is not None else None),
            site=str(w.get("site") or ""),
        )
        for w in raw.get("watchers", [])
    ]
    collector_raw = raw.get("collector", {})
    server_raw = raw.get("server", {})
    queue_raw = raw.get("queue", {})
    return replace(
        base,
        collector=replace(base.collector, collector_id=str(collector_raw.get("collector_id") or ""), site=str(collector_raw.get("site") or "")),
        server=replace(base.server, timeout_seconds=int(server_raw.get("timeout_seconds", base.server.timeout_seconds))),
        queue=replace(
            base.queue,
            retry_interval_seconds=int(queue_raw.get("retry_interval_seconds", base.queue.retry_interval_seconds)),
            max_retry_count=int(queue_raw.get("max_retry_count", base.queue.max_retry_count)),
        ),
        watchers=watchers,
    )


@router.get("/config")
def get_config(request: Request) -> dict:
    """读取采集配置；不存在时返回默认配置，并列出可作为站点的设备 ID。"""

    facade = get_facade(request)
    path = _config_path(request)
    config = load_config(path) if path.is_file() else default_config(facade.workspace_dir(), facade.settings().device_id)
    config = _with_environment(request, config, require_values=False)
    _controller(request).load_queue(config)
    return {
        **_config_to_dict(config),
        "site_choices": [profile.profile_id for profile in facade.list_instruments()],
        "config_path": str(path),
    }


@router.put("/config")
def save_config_endpoint(payload: dict, request: Request) -> dict:
    """校验并保存采集配置。"""

    path = _config_path(request)
    base = load_config(path) if path.is_file() else default_config(get_facade(request).workspace_dir(), "")
    config = _dict_to_config(payload, base)
    validate_config(config)
    config = _with_environment(request, config, require_values=True)
    save_config(config, path)
    return {"ok": True, "config_path": str(path)}


@router.post("/start")
def start(payload: CollectionStartRequest, request: Request) -> dict:
    """保存配置并启动采集器。"""

    path = _config_path(request)
    config = _with_environment(request, load_config(path), require_values=True)
    _controller(request).start(
        config,
        upload_existing=payload.upload_existing,
        force_upload_existing=payload.force_upload_existing,
        operator=get_facade(request).settings().speclabos_username,
    )
    return {"ok": True}


@router.post("/stop")
def stop(request: Request) -> dict:
    """停止采集器。"""

    _controller(request).stop()
    return {"ok": True}


@router.get("/status")
def status(request: Request) -> dict:
    """返回采集器实时状态。"""

    current = _controller(request).status()
    return {
        "state": current.state,
        "message": current.message,
        "running": _controller(request).is_running,
        "started_at": current.started_at.isoformat() if isinstance(current.started_at, datetime) else None,
        "watcher_states": [{"name": n, "path": p, "running": r} for n, p, r in current.watcher_states],
        "queue_counts": dict(current.queue_counts),
        "initial_scan_files": current.initial_scan_files,
    }


@router.get("/terminal-failures")
def terminal_failures(request: Request) -> list[dict]:
    """列出停止自动重试的上传失败条目。"""

    return [
        {
            "item_id": item.item_id,
            "filename": item.filename,
            "file_path": str(item.file_path),
            "watcher_name": item.watcher_name,
            "attempt_count": item.attempt_count,
            "last_error": item.last_error,
        }
        for item in _controller(request).list_terminal_failures()
    ]


@router.post("/terminal-failures/{item_id}/retry")
def retry_failure(item_id: int, request: Request) -> dict:
    """手动重新入队一条终止失败条目。"""

    return {"ok": bool(_controller(request).retry_terminal_failure(item_id))}
```

- [ ] **Step 4: 实现 settings_api.py**

`src/smartaccess/runtime/api/settings_api.py`:
```python
"""系统设置端点：读取、保存用户覆盖与热更新默认值。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import BaseModel

from smartaccess.runtime.api.deps import get_facade
from smartaccess.shared.config.settings import AppSettings

router = APIRouter(prefix="/api/settings")

HOT_APPLY_KEYS = {
    "SMARTACCESS_DEFAULT_ACTION_WAIT_SECONDS",
    "SMARTACCESS_DEFAULT_OCR_TIMEOUT_SECONDS",
    "SMARTACCESS_DEFAULT_OCR_POLL_INTERVAL_SECONDS",
    "SMARTACCESS_DEFAULT_PRECHECK_IMAGE_THRESHOLD",
}

# 键：(分区, 标签, 控件类型, 选项, 取值属性)
SETTING_FIELDS: dict[str, tuple[str, str, str, list[str], str]] = {
    "SMARTACCESS_LOG_LEVEL": ("basic", "日志级别", "select", ["DEBUG", "INFO", "WARNING", "ERROR"], "log_level"),
    "SMARTACCESS_AUTOMATION_PROVIDER": ("basic", "自动化 Provider", "select", ["real", "stub"], "automation_provider"),
    "SMARTACCESS_DEVICE_ID": ("basic", "执行端设备 ID", "text", [], "device_id"),
    "SMARTACCESS_DEFAULT_ACTION_WAIT_SECONDS": ("defaults", "动作后等待（秒）", "number", [], "default_action_wait_seconds"),
    "SMARTACCESS_DEFAULT_OCR_TIMEOUT_SECONDS": ("defaults", "OCR 识别超时（秒）", "number", [], "default_ocr_timeout_seconds"),
    "SMARTACCESS_DEFAULT_OCR_POLL_INTERVAL_SECONDS": ("defaults", "OCR 轮询间隔（秒）", "number", [], "default_ocr_poll_interval_seconds"),
    "SMARTACCESS_DEFAULT_PRECHECK_IMAGE_THRESHOLD": ("defaults", "执行前图像相似度", "number", [], "default_precheck_image_threshold"),
    "SMARTACCESS_OCR_MODE": ("ocr", "OCR 模式", "select", ["local", "paddleocr-vl", "paddlex", "stub"], "ocr_mode"),
    "SMARTACCESS_OCR_API_URL": ("ocr", "OCR API 地址", "text", [], "ocr_api_url"),
    "SMARTACCESS_AI_TEXT_PROVIDER": ("ai", "文字模型 Provider", "select", ["template", "deepseek", "codex", "qwen"], "ai_text_provider"),
    "SMARTACCESS_AI_TEXT_BASE_URL": ("ai", "文字模型 Base URL", "text", [], "ai_text_base_url"),
    "SMARTACCESS_AI_TEXT_MODEL": ("ai", "文字模型", "text", [], "ai_text_model"),
    "SMARTACCESS_AI_TEXT_API_KEY": ("ai", "文字模型 API Key", "password", [], "ai_text_api_key"),
    "SMARTACCESS_AI_TEXT_TIMEOUT_SECONDS": ("ai", "文字模型请求超时（秒）", "number", [], "ai_text_timeout_seconds"),
    "SMARTACCESS_AI_VISION_PROVIDER": ("ai", "多模态模型 Provider", "select", ["template", "codex", "qwen", "deepseek"], "ai_vision_provider"),
    "SMARTACCESS_AI_VISION_BASE_URL": ("ai", "多模态模型 Base URL", "text", [], "ai_vision_base_url"),
    "SMARTACCESS_AI_VISION_MODEL": ("ai", "多模态模型", "text", [], "ai_vision_model"),
    "SMARTACCESS_AI_VISION_API_KEY": ("ai", "多模态模型 API Key", "password", [], "ai_vision_api_key"),
    "SMARTACCESS_AI_VISION_TIMEOUT_SECONDS": ("ai", "多模态模型请求超时（秒）", "number", [], "ai_vision_timeout_seconds"),
    "SMARTACCESS_AI_VISION_ENABLE_THINKING": ("ai", "启用模型思考模式", "switch", [], "ai_vision_enable_thinking"),
    "SMARTACCESS_PLATFORM_PROVIDER": ("platform", "平台 Provider", "select", ["real", "stub"], "platform_provider"),
    "SPECLABOS_BASE_URL": ("platform", "平台地址", "text", [], "speclabos_base_url"),
    "SPECLABOS_API_KEY": ("platform", "平台 API Key", "password", [], "speclabos_api_key"),
    "SPECLABOS_DATAHUB_KEY": ("platform", "DataHub Key", "password", [], "speclabos_datahub_key"),
    "SPECLABOS_TIMEOUT_SECONDS": ("platform", "平台请求超时（秒）", "number", [], "speclabos_timeout_seconds"),
    "SMARTACCESS_RABBITMQ_ENABLED": ("network", "启用 RabbitMQ 远程任务", "switch", [], "rabbitmq_enabled"),
    "SMARTACCESS_RABBITMQ_HOST": ("network", "RabbitMQ 主机", "text", [], "rabbitmq_host"),
    "SMARTACCESS_RABBITMQ_PORT": ("network", "RabbitMQ 端口", "number", [], "rabbitmq_port"),
    "SMARTACCESS_RABBITMQ_USERNAME": ("network", "RabbitMQ 用户名", "text", [], "rabbitmq_username"),
    "SMARTACCESS_RABBITMQ_PASSWORD": ("network", "RabbitMQ 密码", "password", [], "rabbitmq_password"),
    "SMARTACCESS_EDGE_API_HOST": ("network", "Edge API 主机", "text", [], "edge_api_host"),
    "SMARTACCESS_EDGE_API_PORT": ("network", "Edge API 端口", "number", [], "edge_api_port"),
    "SMARTACCESS_UDP_HOST": ("network", "UDP 主机", "text", [], "udp_host"),
    "SMARTACCESS_UDP_PORT": ("network", "UDP 端口", "number", [], "udp_port"),
    "SMARTACCESS_UDP_TIMEOUT_SECONDS": ("network", "UDP 超时（秒）", "number", [], "udp_timeout_seconds"),
}
# 保存时派生写入的兼容键（不单独展示）
DERIVED_KEYS = {"SMARTACCESS_VISION_PROVIDER": "SMARTACCESS_OCR_MODE", "SMARTACCESS_VISION_API_URL": "SMARTACCESS_OCR_API_URL"}


class SettingsUpdateRequest(BaseModel):
    """保存设置请求。"""

    overrides: dict[str, str]
    workspace_dir: str = ""


def _bool_text(value: object) -> str:
    return "true" if bool(value) else "false"


def _value_of(settings: AppSettings, key: str) -> str:
    spec = SETTING_FIELDS.get(key)
    if spec is None:
        return ""
    raw = getattr(settings, spec[4])
    if isinstance(raw, bool):
        return _bool_text(raw)
    if raw is None:
        return ""
    return str(raw)


@router.get("")
def get_settings(request: Request) -> dict:
    """返回当前生效的设置值、可编辑键、选项与文件位置。"""

    facade = get_facade(request)
    current = AppSettings.from_env()
    values = {key: _value_of(current, key) for key in SETTING_FIELDS}
    for target, source in DERIVED_KEYS.items():
        values[target] = values[source]
    return {
        "values": values,
        "options": {key: spec[3] for key, spec in SETTING_FIELDS.items() if spec[3]},
        "fields": {key: {"section": spec[0], "label": spec[1], "kind": spec[2]} for key, spec in SETTING_FIELDS.items()},
        "editable_keys": list(SETTING_FIELDS) + list(DERIVED_KEYS),
        "restart_required_keys": sorted(set(SETTING_FIELDS) - HOT_APPLY_KEYS),
        "hot_apply_keys": sorted(HOT_APPLY_KEYS),
        "env_file": str(AppSettings._env_file_path()),  # noqa: SLF001 - 复用默认 .env 路径解析
        "env_file_exists": AppSettings.env_file_exists(),
        "workspace_dir": str(current.workspace_dir.resolve()),
        "user_settings_path": str(AppSettings.user_settings_path(facade.workspace_dir())),
    }


@router.put("")
def save_settings(payload: SettingsUpdateRequest, request: Request) -> dict:
    """保存用户覆盖与工作区目录；4 个默认值立即生效，其余提示重启。"""

    facade = get_facade(request)
    workspace_text = payload.workspace_dir.strip()
    if not workspace_text:
        raise ValueError("请选择有效的工作区目录")
    workspace_dir = Path(workspace_text).expanduser()
    workspace_dir.mkdir(parents=True, exist_ok=True)
    AppSettings.save_env_value("SMARTACCESS_WORKSPACE_DIR", str(workspace_dir.resolve()))
    overrides = dict(payload.overrides)
    ocr_mode = overrides.get("SMARTACCESS_OCR_MODE", "")
    overrides["SMARTACCESS_VISION_PROVIDER"] = "local" if ocr_mode == "local" else "stub" if ocr_mode == "stub" else "api"
    overrides["SMARTACCESS_VISION_API_URL"] = overrides.get("SMARTACCESS_OCR_API_URL", "")
    path = AppSettings.save_user_overrides(workspace_dir, overrides)
    _apply_runtime_defaults(facade.settings(), AppSettings.from_env())
    return {"ok": True, "path": str(path), "restart_required": True}


@router.post("/reset")
def reset_settings(request: Request) -> dict:
    """清除用户覆盖，回退到 .env。"""

    facade = get_facade(request)
    AppSettings.clear_user_overrides(facade.workspace_dir())
    _apply_runtime_defaults(facade.settings(), AppSettings.from_env())
    return {"ok": True}


def _apply_runtime_defaults(current: AppSettings, reloaded: AppSettings) -> None:
    """把无需重建 Provider 的默认值更新到当前进程。"""

    current.default_action_wait_seconds = reloaded.default_action_wait_seconds
    current.default_ocr_timeout_seconds = reloaded.default_ocr_timeout_seconds
    current.default_ocr_poll_interval_seconds = reloaded.default_ocr_poll_interval_seconds
    current.default_precheck_image_threshold = reloaded.default_precheck_image_threshold
```
说明：`editable_keys` 共 39 个（37 个展示键 + 2 个派生键），与旧设置页 `_collect_overrides` 的 39 键一致。`AppSettings.from_env()` 读取的是进程环境/用户覆盖/.env，与旧页面 `on_show` 行为一致。`app.py` 挂载 `collection_router`、`settings_router`。

- [ ] **Step 5: 运行测试通过**

Run: `.venv\Scripts\python.exe -m pytest tests/api -v`
Expected: 全部 PASS。

- [ ] **Step 6: 提交**

```bash
git add src/smartaccess/runtime/api/collection.py src/smartaccess/runtime/api/settings_api.py src/smartaccess/runtime/api/app.py tests/api/test_collection.py tests/api/test_settings.py
git commit -m "新增数据采集与系统设置 API 端点

- 采集配置读写、启动/停止、实时状态与终止失败重试
- 设置读取/保存/恢复默认，39 个可编辑键按分区给出元数据，4 个默认值热更新"
```

---

### Task 12: 前端工程脚手架（设计系统、布局、API 客户端、状态、纯逻辑库）

**Files:**
- Create: `frontend/package.json`、`frontend/vite.config.ts`、`frontend/tsconfig.json`、`frontend/index.html`
- Create: `frontend/src/styles/tokens.css`、`frontend/src/styles/base.css`
- Create: `frontend/src/main.tsx`、`frontend/src/App.tsx`
- Create: `frontend/src/lib/cn.ts`、`api.ts`、`ws.ts`、`format.ts`、`geometry.ts`、`validation.ts`、`stepSummary.ts`
- Create: `frontend/src/types/api.ts`
- Create: `frontend/src/stores/app.ts`、`runs.ts`、`ui.ts`
- Create: `frontend/src/components/ui/{Button,IconButton,Badge,StatusDot,Card,Input,Textarea,Select,NumberInput,Checkbox,Switch,Dialog,Tabs,Tooltip,EmptyState,Spinner}.tsx`
- Create: `frontend/src/components/layout/{AppShell,Sidebar,PageHeader,RunStatusBar,FirstRunBanner,SystemStatusPopover,Toasts}.tsx`
- Create: `frontend/src/features/PlaceholderPage.tsx`
- Test: `frontend/src/lib/format.test.ts`、`geometry.test.ts`、`validation.test.ts`、`stepSummary.test.ts`

**Interfaces:**
- Produces（后续页面依赖）：`api.get/post/put/delete<T>(path, body?)`、`imageUrl(path)`、`ApiError{status,message}`；`connectWs(onMessage) => disconnect`；stores：`useAppStore`（`bootstrap, status, loadBootstrap, refreshStatus`）、`useRunsStore`（`sessions, activeSessionId, logs, confirmations, applySnapshot, applyEvent, setActiveSession, clearLogs, refreshSessions`）、`useUiStore`（`toasts, notify, dismissToast, sidebarCollapsed, toggleSidebar`）；`formatLog(event): LogEntry`、`formatElapsed(seconds)`、`elapsedBetween(startIso, endIso)`、标签映射常量；`validateDeviceId(value)`；`stepSummary(step)`；几何函数 `fitScale/screenToImage/imageToScreen/moveRect/resizeRect/clampRect/normalize`。

- [ ] **Step 1: 创建工程配置并安装依赖**

`frontend/package.json`:
```json
{
  "name": "smartaccess-frontend",
  "private": true,
  "version": "2.0.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc --noEmit && vite build",
    "typecheck": "tsc --noEmit",
    "test": "vitest run"
  },
  "dependencies": {
    "class-variance-authority": "^0.7.1",
    "clsx": "^2.1.1",
    "lucide-react": "^0.562.0",
    "radix-ui": "^1.4.3",
    "react": "^19.1.0",
    "react-dom": "^19.1.0",
    "react-router": "^7.0.0",
    "tailwind-merge": "^3.4.1",
    "zustand": "^5.0.0"
  },
  "devDependencies": {
    "@tailwindcss/vite": "^4.1.18",
    "@types/react": "^19.1.8",
    "@types/react-dom": "^19.1.6",
    "@vitejs/plugin-react": "^4.6.0",
    "jsdom": "^27.0.1",
    "tailwindcss": "^4.1.18",
    "typescript": "~5.8.3",
    "vite": "^7.0.4",
    "vitest": "^3.2.4"
  }
}
```
`frontend/vite.config.ts`:
```ts
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vitest/config'

const API_TARGET = process.env.SMARTACCESS_API_URL ?? 'http://127.0.0.1:7001'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 1420,
    strictPort: true,
    proxy: { '/api': { target: API_TARGET, ws: true } },
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.ts'],
  },
})
```
`frontend/tsconfig.json`:
```json
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "moduleResolution": "Bundler",
    "jsx": "react-jsx",
    "strict": true,
    "noUncheckedIndexedAccess": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true,
    "skipLibCheck": true,
    "isolatedModules": true,
    "resolveJsonModule": true,
    "noEmit": true
  },
  "include": ["src", "vite.config.ts"]
}
```
`frontend/index.html`:
```html
<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>SmartAccess</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```
Run（仓库根目录）: `cd frontend && npm install`
Expected: 生成 `node_modules/` 与 `package-lock.json`，无 error。

- [ ] **Step 2: 设计 token 与基础样式**

`frontend/src/styles/tokens.css`:
```css
@import "tailwindcss";

/* 设计 token 唯一定义处；PyQt 壳的 theme.py 持有同一组值，由 tests/desktop/test_tokens_sync.py 校验一致。 */
@theme {
  --color-bg: #f7f7f8;
  --color-surface: #ffffff;
  --color-subtle: #f4f4f5;
  --color-muted: #ececee;
  --color-border: #e5e5e7;
  --color-border-strong: #d4d4d8;
  --color-fg: #18181b;
  --color-fg-muted: #6b6b74;
  --color-fg-subtle: #a1a1aa;
  --color-accent: #2563eb;
  --color-accent-soft: #eff6ff;
  --color-success: #0f9f6e;
  --color-success-soft: #ecfdf5;
  --color-warning: #c77900;
  --color-warning-soft: #fffbeb;
  --color-danger: #dc2626;
  --color-danger-soft: #fef2f2;
  --radius-sm: 6px;
  --radius-md: 8px;
  --radius-lg: 10px;
  --radius-full: 999px;
  --font-sans: system-ui, "Segoe UI", "PingFang SC", "Microsoft YaHei UI", sans-serif;
  --text-xs: 12px;
  --text-sm: 13px;
  --text-base: 14px;
  --text-lg: 16px;
  --text-xl: 20px;
  --shadow-xs: 0 1px 2px rgba(0, 0, 0, 0.05);
}
```
`frontend/src/styles/base.css`:
```css
@import "./tokens.css";

html,
body,
#root {
  height: 100%;
}

body {
  margin: 0;
  font-family: var(--font-sans);
  font-size: var(--text-sm);
  line-height: 1.5;
  color: var(--color-fg);
  background: var(--color-bg);
  -webkit-font-smoothing: antialiased;
}

* {
  box-sizing: border-box;
}

::-webkit-scrollbar {
  width: 8px;
  height: 8px;
}

::-webkit-scrollbar-thumb {
  background: var(--color-border-strong);
  border-radius: 999px;
}

::-webkit-scrollbar-track {
  background: transparent;
}

input,
select,
textarea,
button {
  font: inherit;
}

select {
  appearance: none;
}
```

- [ ] **Step 3: 类型定义与 API 客户端**

`frontend/src/types/api.ts`:
```ts
export interface Bootstrap {
  app_name: string
  version: string
  version_display: string
  release_channel: string
  release_date: string
  env_file_exists: boolean
  auth_required: boolean
  user: { username: string; role: string; organization: string } | null
  runtime_ready: boolean
  tray_available: boolean
  can_apply_update: boolean
  host: 'qt' | 'browser'
  workspace_dir: string
  device_id: string
}

export interface RuntimeStatus {
  workspace_dir: string
  automation_provider: string
  ocr_mode: string
  platform_provider: string
  ai_text_provider: string
  ai_vision_provider: string
}

export interface RunStep {
  step_id: string
  action: string
  status: string
}

export interface RunSession {
  session_id: string
  workflow_id: string
  workflow_name: string
  device_id: string
  author: string
  template_id: string | null
  template_version: string | null
  status: string
  steps: RunStep[]
  emitted_events: string[]
  trigger_source: string
}

export interface RuntimeEvent {
  name: string
  session_id: string | null
  payload: Record<string, unknown>
  timestamp: string | null
}

export interface PendingConfirmation {
  session_id: string
  step_id: string
  reason: string
  incident_type: string | null
  requested_at: string
}

export interface WorkflowSummary {
  workflow_id: string
  anchor_profile: string
  lifecycle_state: string
  author: string
  template_label: string
  step_count: number
}

export interface RunSummary {
  workflow_id: string
  lifecycle_state: string
  template_label: string
  anchor_profile: string
  device_found: boolean
  status_text: string
  title_contains: string | null
  match_mode: string
  process_name: string | null
  anchor_count: number
  ocr_anchor_count: number
  actions: string[]
}

export interface InputField {
  step_id: string
  action: string
  anchor_id: string | null
  template: string
}

export interface TraceRecord {
  timestamp: string
  step_id: string
  anchor_id: string
  action: { type: string; value: unknown }
  expected_text: string | string[] | null
  actual_text: string | null
  match_mode: string | null
  confidence: number | null
  matched: boolean | null
  attempts: number | null
  elapsed_seconds: number | null
  screenshot_path: string | null
  status: string
  error: { type: string; message: string; detail: string } | null
  [key: string]: unknown
}
```

`frontend/src/lib/cn.ts`:
```ts
import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

/** 合并 Tailwind 类名，后者覆盖前者。 */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs))
}
```

`frontend/src/lib/api.ts`:
```ts
const TOKEN_META = 'smartaccess-token'

/** 带 HTTP 状态码的 API 错误，message 已是面向用户的中文说明。 */
export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function readToken(): string {
  return document.querySelector<HTMLMetaElement>(`meta[name="${TOKEN_META}"]`)?.content ?? ''
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const token = readToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body !== undefined) headers.set('Content-Type', 'application/json')
  const response = await fetch(path, { ...init, headers })
  if (!response.ok) {
    let message = `请求失败（HTTP ${response.status}）`
    try {
      const data = (await response.json()) as { detail?: unknown }
      if (typeof data.detail === 'string') message = data.detail
    } catch {
      /* 响应不是 JSON 时保留默认提示 */
    }
    throw new ApiError(response.status, message)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) }),
  put: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: 'PUT', body: body === undefined ? undefined : JSON.stringify(body) }),
  delete: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
}

/** 给 <img src> 用的图片地址：图片接口不接受请求头，令牌经 query 传递。 */
export function imageUrl(path: string): string {
  const token = readToken()
  if (!token) return path
  return `${path}${path.includes('?') ? '&' : '?'}token=${encodeURIComponent(token)}`
}
```

`frontend/src/lib/ws.ts`:
```ts
import type { PendingConfirmation, RunSession, RuntimeEvent, RuntimeStatus } from '../types/api'

export type WsMessage =
  | { type: 'snapshot'; sessions: RunSession[]; confirmations: PendingConfirmation[]; runtime_status: RuntimeStatus | null }
  | { type: 'event'; event: RuntimeEvent }
  | { type: 'confirmation.pending'; request: PendingConfirmation; confirmed: null | boolean }
  | { type: 'confirmation.resolved'; request: PendingConfirmation; confirmed: boolean | null }

/** 连接本地事件流并自动重连；返回断开函数。 */
export function connectWs(onMessage: (message: WsMessage) => void): () => void {
  let socket: WebSocket | null = null
  let closedByUs = false
  let attempts = 0
  const token = document.querySelector<HTMLMetaElement>('meta[name="smartaccess-token"]')?.content ?? ''
  const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'

  const open = (): void => {
    socket = new WebSocket(`${protocol}://${window.location.host}/api/ws?token=${encodeURIComponent(token)}`)
    socket.onmessage = (event: MessageEvent<string>) => {
      attempts = 0
      try {
        onMessage(JSON.parse(event.data) as WsMessage)
      } catch {
        /* 忽略无法解析的消息 */
      }
    }
    socket.onclose = () => {
      if (closedByUs) return
      attempts += 1
      window.setTimeout(open, Math.min(5000, 500 * attempts))
    }
  }
  open()
  return () => {
    closedByUs = true
    socket?.close()
  }
}
```

- [ ] **Step 4: 纯逻辑库与测试（先写测试）**

`frontend/src/lib/format.test.ts`:
```ts
import { describe, expect, it } from 'vitest'
import { ACTION_LABEL, elapsedBetween, formatElapsed, formatLog, logLevel, ocrRule, SESSION_STATUS_LABEL } from './format'

const event = (name: string, payload: Record<string, unknown> = {}, sessionId: string | null = 'run_1') => ({
  name,
  session_id: sessionId,
  payload,
  timestamp: '2026-12-17T08:00:00+08:00',
})

describe('formatLog', () => {
  it('maps event name to level', () => {
    expect(logLevel('run.step.precheck.failed')).toBe('ERROR')
    expect(logLevel('run.blocked')).toBe('WARN')
    expect(logLevel('run.step.ocr.retrying')).toBe('WARN')
    expect(logLevel('run.step.started')).toBe('INFO')
  })
  it('renders START/END boundary lines', () => {
    const entry = formatLog(event('run.started', { device_id: 'd1', author: 'a', workflow_name: 'wf' }))
    expect(entry.boundary).toBe('START')
    expect(entry.message).toBe('START / device_id=d1 / author=a / workflow=wf / session=run_1')
    expect(formatLog(event('run.failed', { workflow_id: 'wf' })).boundary).toBe('END')
  })
  it('appends step/action/detail and OCR detail', () => {
    const entry = formatLog(event('run.step.ocr.retrying', { step_id: 's1', action: 'ocr', match_mode: 'contains', expected_text: '完成', actual_text: '未完成', matched: false, attempts: 2, elapsed_seconds: 1.5, detail: '0.5s 后重试' }))
    expect(entry.message).toBe('run.step.ocr.retrying / s1 / ocr / OCR规则: contains 完成 / OCR实际: 未完成 / 匹配: false / 尝试: 2 / 耗时: 1.5s / 0.5s 后重试')
  })
  it('formats precheck lines', () => {
    const entry = formatLog(event('run.step.precheck.passed', { step_id: 's1', anchor_id: 'btn', precheck_mode: 'image_text', attempt: 2, max_attempts: 3, image_score: 0.912, image_threshold: 0.8, reference_text: '运行', current_text: '运行' }))
    expect(entry.message).toBe('执行前校验通过 / s1 / 锚点=btn / 方式=图像 + 文字 / 尝试=2/3 / 相似度=0.912 / 阈值=0.800 / 参考文字=运行 / 当前文字=运行')
  })
  it('ocrRule handles not_empty and list candidates', () => {
    expect(ocrRule('not_empty', 'x')).toBe('not_empty')
    expect(ocrRule('equals', ['a', 'b'])).toBe('equals a | b')
    expect(ocrRule('contains', null)).toBe('contains -')
  })
})

describe('elapsed', () => {
  it('formats seconds/minutes/hours', () => {
    expect(formatElapsed(0)).toBe('0秒')
    expect(formatElapsed(65)).toBe('1分5秒')
    expect(formatElapsed(3600 + 120 + 3)).toBe('1小时2分3秒')
  })
  it('elapsedBetween handles missing start', () => {
    expect(elapsedBetween(null, '2026-12-17T08:00:00+08:00')).toBe('-')
    expect(elapsedBetween('2026-12-17T08:00:00+08:00', '2026-12-17T08:00:30+08:00')).toBe('30秒')
  })
  it('labels', () => {
    expect(SESSION_STATUS_LABEL.running).toBe('运行中')
    expect(ACTION_LABEL.press_enter).toBe('回车')
  })
})
```

`frontend/src/lib/geometry.test.ts`:
```ts
import { describe, expect, it } from 'vitest'
import { clampRect, fitScale, imageToScreen, moveRect, normalize, resizeRect, screenToImage } from './geometry'

describe('geometry', () => {
  it('fitScale fits image inside container', () => {
    expect(fitScale({ width: 2000, height: 1000 }, { width: 1000, height: 1000 })).toBe(0.5)
    expect(fitScale({ width: 500, height: 1000 }, { width: 1000, height: 500 })).toBe(0.5)
  })
  it('converts between screen and image coordinates', () => {
    const scale = 0.5
    const offset = { x: 100, y: 50 }
    expect(screenToImage({ x: 200, y: 100 }, scale, offset)).toEqual({ x: 200, y: 100 })
    expect(imageToScreen({ x: 200, y: 100, width: 400, height: 200 }, scale, offset)).toEqual({ x: 200, y: 100, width: 200, height: 100 })
  })
  it('moveRect keeps size and resizeRect respects min size', () => {
    expect(moveRect({ x: 10, y: 10, width: 50, height: 50 }, 5, -5)).toEqual({ x: 15, y: 5, width: 50, height: 50 })
    expect(resizeRect({ x: 10, y: 10, width: 50, height: 50 }, 'se', -100, -100, 12)).toEqual({ x: 10, y: 10, width: 12, height: 12 })
    expect(resizeRect({ x: 10, y: 10, width: 50, height: 50 }, 'nw', 20, 20, 12)).toEqual({ x: 30, y: 30, width: 30, height: 30 })
  })
  it('clampRect clamps to origin and normalize divides by size', () => {
    expect(clampRect({ x: -5, y: -10, width: 50, height: 50 }, { width: 100, height: 100 })).toEqual({ x: 0, y: 0, width: 45, height: 40 })
    expect(normalize({ x: 50, y: 25, width: 50, height: 50 }, { width: 100, height: 100 })).toEqual({ x: 0.5, y: 0.25, width: 0.5, height: 0.5 })
  })
})
```

`frontend/src/lib/validation.test.ts`:
```ts
import { describe, expect, it } from 'vitest'
import { validateDeviceId, validateIncrementTemplate } from './validation'

describe('validateDeviceId', () => {
  it('accepts four-part ascii id', () => {
    expect(validateDeviceId('氟基-2236实验室-元能极片电阻仪-01').ok).toBe(true)
  })
  it('rejects wrong part count', () => {
    expect(validateDeviceId('a-b-c').ok).toBe(false)
    expect(validateDeviceId('a-b-c-d-e').message).toContain('四段')
  })
  it('rejects whitespace and path characters', () => {
    expect(validateDeviceId(' a-b-c-d').ok).toBe(false)
    expect(validateDeviceId('a-b-c-d ').ok).toBe(false)
    expect(validateDeviceId('a/b-c-d-e').message).toContain('/'))
  })
})

describe('validateIncrementTemplate', () => {
  it('requires counter and known placeholders', () => {
    expect(validateIncrementTemplate('{device_id}-{counter:03d}').ok).toBe(true)
    expect(validateIncrementTemplate('{device_id}').message).toContain('{counter}')
    expect(validateIncrementTemplate('{counter}-{unknown}').message).toContain('unknown'))
  })
})
```

`frontend/src/lib/stepSummary.test.ts`:
```ts
import { describe, expect, it } from 'vitest'
import { stepSummary } from './stepSummary'

describe('stepSummary', () => {
  it('type free/incrementing', () => {
    expect(stepSummary({ action: 'type', input_mode: 'free', value: 'abc' })).toBe('输入：abc')
    expect(stepSummary({ action: 'type', input_mode: 'incrementing', increment_rule: { pattern: '{device_id}-{counter:03d}' } })).toBe('递增输入：{device_id}-{counter:03d}')
  })
  it('ocr and wait', () => {
    expect(stepSummary({ action: 'ocr', match_mode: 'contains', expected_text: ['a', 'b'], timeout_seconds: 10, poll_interval_seconds: 0.5 })).toBe('包含：a | b；超时 10s；间隔 0.5s')
    expect(stepSummary({ action: 'wait', wait_seconds: 2 })).toBe('等待 2s')
  })
  it('others', () => {
    expect(stepSummary({ action: 'hotkey', value: 'ctrl+s' })).toBe('快捷键：ctrl+s')
    expect(stepSummary({ action: 'click' })).toBe('无额外参数')
  })
})
```

Run: `cd frontend && npx vitest run`
Expected: 4 个测试文件全部 FAIL（模块不存在）。

- [ ] **Step 5: 实现纯逻辑库**

`frontend/src/lib/format.ts`:
```ts
import type { RuntimeEvent } from '../types/api'

export type Tone = 'neutral' | 'accent' | 'success' | 'warning' | 'danger'
export type LogLevel = 'INFO' | 'WARN' | 'ERROR'
export type Boundary = 'START' | 'END' | null

export interface LogEntry {
  id: string
  timestamp: string
  level: LogLevel
  message: string
  sessionId: string | null
  stepId: string | null
  boundary: Boundary
}

export const SESSION_STATUS_LABEL: Record<string, string> = {
  created: '已创建', ready: '就绪', running: '运行中', blocked: '等待确认', stopping: '停止中',
  cancelled: '已取消', completed: '已完成', failed: '失败', archived: '已归档',
}
export const SESSION_STATUS_TONE: Record<string, Tone> = {
  created: 'neutral', ready: 'accent', running: 'accent', blocked: 'danger', stopping: 'warning',
  cancelled: 'neutral', completed: 'success', failed: 'danger', archived: 'neutral',
}
export const STEP_STATUS_LABEL: Record<string, string> = {
  pending: '待执行', running: '执行中', observed: '已观测', succeeded: '成功', blocked: '阻塞', failed: '失败', cancelled: '已取消',
}
export const STEP_STATUS_TONE: Record<string, Tone> = {
  pending: 'neutral', running: 'accent', observed: 'accent', succeeded: 'success', blocked: 'danger', failed: 'danger', cancelled: 'neutral',
}
export const ACTION_LABEL: Record<string, string> = {
  click: '单击', double_click: '双击', type: '输入', hotkey: '快捷键', press_enter: '回车', ocr: 'OCR 识别', wait: '等待',
}
export const TEMPLATE_SOURCE_LABEL: Record<string, string> = { local: '本地草稿', smartaccess: '本站发布', cloud: '云端' }
export const TEMPLATE_STATUS_LABEL: Record<string, string> = {
  Draft: '草稿', Standardized: '已标准化', Published: '已发布', Superseded: '已被替代', RolledBack: '已回滚',
}
export const TERMINAL_STATUSES = new Set(['completed', 'failed', 'cancelled'])
export const ACTIVE_STATUSES = new Set(['created', 'ready', 'running', 'blocked', 'stopping'])

export function logLevel(name: string): LogLevel {
  if (name.endsWith('failed')) return 'ERROR'
  if (name.includes('blocked') || name.includes('stopping') || name.includes('retrying')) return 'WARN'
  return 'INFO'
}

export function formatElapsed(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  if (hours) return `${hours}小时${minutes}分${secs}秒`
  if (minutes) return `${minutes}分${secs}秒`
  return `${secs}秒`
}

export function elapsedBetween(startIso: string | null | undefined, endIso: string | null | undefined): string {
  if (!startIso || !endIso) return '-'
  return formatElapsed((new Date(endIso).getTime() - new Date(startIso).getTime()) / 1000)
}

export function localTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const date = new Date(iso)
  return `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}:${String(date.getSeconds()).padStart(2, '0')}`
}

export function ocrRule(matchMode: string | null | undefined, expected: unknown): string {
  const mode = matchMode || 'none'
  if (mode === 'not_empty') return mode
  return `${mode} ${formatExpected(expected)}`
}

function formatExpected(expected: unknown): string {
  if (Array.isArray(expected)) {
    const values = expected.map((item) => String(item ?? '')).filter(Boolean)
    return values.length ? values.join(' | ') : '-'
  }
  return expected ? String(expected) : '-'
}

function hasOcrPayload(payload: Record<string, unknown>): boolean {
  return !['none', undefined, null].includes(payload.match_mode as string) || payload.expected_text != null || payload.actual_text != null
}

function str(value: unknown): string {
  return value == null ? '' : String(value)
}

function boundaryMessage(name: string, payload: Record<string, unknown>, sessionId: string | null): Boundary & string {
  const labels: Record<string, string> = { 'run.started': 'START', 'run.completed': 'END completed', 'run.failed': 'END failed', 'run.cancelled': 'END cancelled' }
  const label = labels[name]
  if (!label) return ''
  if (!['device_id', 'author', 'workflow_name', 'workflow_id'].some((key) => key in payload)) return ''
  const workflow = str(payload.workflow_name) || str(payload.workflow_id) || '-'
  return `${label} / device_id=${str(payload.device_id) || '-'} / author=${str(payload.author) || '-'} / workflow=${workflow} / session=${sessionId || '-'}`
}

function precheckMessage(name: string, payload: Record<string, unknown>): string {
  const labels: Record<string, string> = {
    'run.step.precheck.started': '执行前校验开始', 'run.step.precheck.retrying': '执行前校验未通过，准备重试',
    'run.step.precheck.passed': '执行前校验通过', 'run.step.precheck.failed': '执行前校验失败',
  }
  const modes: Record<string, string> = { image: '图像一致', text: '文字一致', image_text: '图像 + 文字' }
  const parts = [labels[name] ?? name]
  if (payload.step_id) parts.push(str(payload.step_id))
  if (payload.anchor_id) parts.push(`锚点=${str(payload.anchor_id)}`)
  const mode = str(payload.precheck_mode)
  if (mode) parts.push(`方式=${modes[mode] ?? mode}`)
  if (payload.attempt != null && payload.max_attempts != null) parts.push(`尝试=${str(payload.attempt)}/${str(payload.max_attempts)}`)
  else if (payload.max_attempts != null) parts.push(`最多尝试=${str(payload.max_attempts)}`)
  if (payload.image_score != null) {
    parts.push(`相似度=${Number(payload.image_score).toFixed(3)}`)
    if (payload.image_threshold != null) parts.push(`阈值=${Number(payload.image_threshold).toFixed(3)}`)
  }
  if (payload.reference_text != null) parts.push(`参考文字=${str(payload.reference_text) || '-'}`)
  if (payload.current_text != null) parts.push(`当前文字=${str(payload.current_text) || '-'}`)
  if (payload.detail) parts.push(`原因=${str(payload.detail)}`)
  return parts.join(' / ')
}

let counter = 0

/** 把运行事件转换成日志行（规则移植自旧监控页）。 */
export function formatLog(event: RuntimeEvent): LogEntry {
  const payload = event.payload ?? {}
  const stepId = payload.step_id == null ? null : str(payload.step_id)
  const detail = str(payload.detail) || str(payload.reason)
  const action = payload.action == null ? '' : str(payload.action)
  let boundary: Boundary = null
  let message = event.name
  if (event.name.startsWith('run.step.precheck.')) {
    message = precheckMessage(event.name, payload)
  } else {
    const boundaryText = boundaryMessage(event.name, payload, event.session_id)
    if (boundaryText) {
      message = boundaryText
      boundary = boundaryText.startsWith('START') ? 'START' : 'END'
    }
    if (stepId) message = `${message} / ${stepId}`
    if (action) message = `${message} / ${action}`
    if (['run.step.observed', 'run.step.ocr.retrying', 'run.failed'].includes(event.name) && hasOcrPayload(payload)) {
      const rule = ocrRule(payload.match_mode as string, payload.expected_text ?? payload.expected_candidates)
      message = `${message} / OCR规则: ${rule} / OCR实际: ${str(payload.actual_text) || '-'} / 匹配: ${str(payload.matched)} / 尝试: ${str(payload.attempts)} / 耗时: ${Number(payload.elapsed_seconds ?? 0).toFixed(1)}s`
    }
    if (detail) message = `${message} / ${detail}`
  }
  counter += 1
  return {
    id: `${event.timestamp ?? ''}-${counter}`,
    timestamp: localTime(event.timestamp),
    level: logLevel(event.name),
    message,
    sessionId: event.session_id,
    stepId,
    boundary,
  }
}
```

`frontend/src/lib/geometry.ts`:
```ts
export interface Rect { x: number; y: number; width: number; height: number }
export interface Point { x: number; y: number }
export interface Size { width: number; height: number }
export type Handle = 'nw' | 'ne' | 'sw' | 'se'

export const MIN_ROI_SIZE = 12

/** 让图片完整放入容器的缩放比例（不放大超过 1 以外的限制由调用方处理）。 */
export function fitScale(image: Size, container: Size): number {
  if (image.width <= 0 || image.height <= 0) return 1
  return Math.min(container.width / image.width, container.height / image.height)
}

/** 屏幕坐标 → 图片源像素坐标。 */
export function screenToImage(point: Point, scale: number, offset: Point): Point {
  return { x: (point.x - offset.x) / scale, y: (point.y - offset.y) / scale }
}

/** 图片源像素矩形 → 屏幕矩形。 */
export function imageToScreen(rect: Rect, scale: number, offset: Point): Rect {
  return { x: rect.x * scale + offset.x, y: rect.y * scale + offset.y, width: rect.width * scale, height: rect.height * scale }
}

export function moveRect(rect: Rect, dx: number, dy: number): Rect {
  return { ...rect, x: rect.x + dx, y: rect.y + dy }
}

/** 按四角手柄缩放，保持左上/右下锚点，最小尺寸 min。 */
export function resizeRect(rect: Rect, handle: Handle, dx: number, dy: number, min = MIN_ROI_SIZE): Rect {
  let { x, y } = rect
  let right = rect.x + rect.width
  let bottom = rect.y + rect.height
  if (handle === 'nw' || handle === 'ne') y = Math.min(y + dy, bottom - min)
  if (handle === 'sw' || handle === 'se') bottom = Math.max(bottom + dy, y + min)
  if (handle === 'nw' || handle === 'sw') x = Math.min(x + dx, right - min)
  if (handle === 'ne' || handle === 'se') right = Math.max(right + dx, x + min)
  return { x, y, width: right - x, height: bottom - y }
}

/** 把矩形裁到图片范围内（原点 ≥ 0，右/下不超出，越界部分从宽高里扣掉）。 */
export function clampRect(rect: Rect, image: Size): Rect {
  const x = Math.max(0, Math.min(rect.x, image.width))
  const y = Math.max(0, Math.min(rect.y, image.height))
  const right = Math.min(rect.x + rect.width, image.width)
  const bottom = Math.min(rect.y + rect.height, image.height)
  return { x, y, width: Math.max(0, right - x), height: Math.max(0, bottom - y) }
}

/** 像素矩形 → 0~1 归一化矩形（展示用；保存时以服务端计算为准）。 */
export function normalize(rect: Rect, size: Size): Rect {
  if (size.width <= 0 || size.height <= 0) return { x: 0, y: 0, width: 0, height: 0 }
  return {
    x: Math.min(1, Math.max(0, rect.x / size.width)),
    y: Math.min(1, Math.max(0, rect.y / size.height)),
    width: Math.min(1, rect.width / size.width),
    height: Math.min(1, rect.height / size.height),
  }
}
```

`frontend/src/lib/validation.ts`:
```ts
export interface ValidationResult { ok: boolean; message: string }

const FORBIDDEN = /[/\\:*?"<>|]/
export const INCREMENT_PLACEHOLDERS = new Set(['device_id', 'author', 'date', 'counter', 'workflow_id', 'workflow_name', 'session'])
const PLACEHOLDER_RE = /\{([a-z_]+)(?::[^}]*)?\}/g

/** 设备 ID 必须是「体系-实验室-产品型号-设备编号」四段 ASCII 短横线格式。 */
export function validateDeviceId(value: string): ValidationResult {
  if (value !== value.trim()) return { ok: false, message: '设备 ID 首尾不能有空格' }
  const parts = value.split('-')
  if (parts.length !== 4) return { ok: false, message: '设备 ID 必须是四段：体系-实验室-产品型号-设备编号' }
  if (parts.some((part) => !part || part.trim() !== part)) return { ok: false, message: '设备 ID 每一段都不能为空且首尾无空格' }
  const illegal = [...new Set([...value].filter((char) => FORBIDDEN.test(char)))].join('')
  if (illegal) return { ok: false, message: `设备 ID 不能包含 Windows 路径字符：${illegal}` }
  return { ok: true, message: '' }
}

/** 递增模板必须包含 {counter}，占位符必须在白名单内。 */
export function validateIncrementTemplate(pattern: string): ValidationResult {
  const names = [...pattern.matchAll(PLACEHOLDER_RE)].map((match) => match[1] ?? '')
  if (!names.includes('counter')) return { ok: false, message: '递增模板必须包含 {counter}' }
  const unknown = names.filter((name) => !INCREMENT_PLACEHOLDERS.has(name))
  if (unknown.length) return { ok: false, message: `递增模板包含未知占位符：${unknown.join(', ')}` }
  return { ok: true, message: '' }
}
```

`frontend/src/lib/stepSummary.ts`:
```ts
export interface StepLike {
  action: string
  value?: unknown
  input_mode?: string | null
  increment_rule?: { pattern?: string } | null
  expected_text?: string | string[] | null
  expected_candidates?: string[]
  match_mode?: string | null
  timeout_seconds?: number | null
  poll_interval_seconds?: number | null
  wait_seconds?: number | null
}

export const DEFAULT_ACTION_WAIT_SECONDS = 1.0
export const DEFAULT_OCR_TIMEOUT_SECONDS = 10.0
export const DEFAULT_OCR_POLL_INTERVAL_SECONDS = 0.5

const OCR_MODE_LABEL: Record<string, string> = { contains: '包含', equals: '等于', regex: '正则', not_empty: '非空' }

/** 生成步骤列表里的参数摘要（规则移植自旧步骤表）。 */
export function stepSummary(step: StepLike): string {
  switch (step.action) {
    case 'type': {
      if (step.input_mode === 'incrementing') return `递增输入：${step.increment_rule?.pattern ?? ''}`
      return `输入：${step.value == null || step.value === '' ? '未填写' : String(step.value)}`
    }
    case 'hotkey':
      return `快捷键：${step.value || '未填写'}`
    case 'ocr': {
      const expected = step.expected_text || step.expected_candidates || '-'
      const text = Array.isArray(expected) ? expected.join(' | ') : String(expected)
      const timeout = step.timeout_seconds ?? DEFAULT_OCR_TIMEOUT_SECONDS
      const interval = step.poll_interval_seconds ?? DEFAULT_OCR_POLL_INTERVAL_SECONDS
      return `${OCR_MODE_LABEL[step.match_mode ?? ''] ?? step.match_mode}：${text}；超时 ${timeout}s；间隔 ${interval}s`
    }
    case 'wait':
      return `等待 ${step.wait_seconds ?? DEFAULT_ACTION_WAIT_SECONDS}s`
    default:
      return '无额外参数'
  }
}
```

Run: `cd frontend && npx vitest run`
Expected: 全部 PASS。

- [ ] **Step 6: 状态仓库**

`frontend/src/stores/app.ts`:
```ts
import { create } from 'zustand'
import { api } from '../lib/api'
import type { Bootstrap, RuntimeStatus } from '../types/api'

interface AppState {
  bootstrap: Bootstrap | null
  status: RuntimeStatus | null
  error: string | null
  loadBootstrap: () => Promise<void>
  refreshStatus: () => Promise<void>
  setStatus: (status: RuntimeStatus) => void
}

export const useAppStore = create<AppState>((set) => ({
  bootstrap: null,
  status: null,
  error: null,
  loadBootstrap: async () => {
    try {
      const [bootstrap, status] = await Promise.all([api.get<Bootstrap>('/api/bootstrap'), api.get<RuntimeStatus>('/api/status').catch(() => null)])
      set({ bootstrap, status, error: null })
    } catch (error) {
      set({ error: error instanceof Error ? error.message : String(error) })
    }
  },
  refreshStatus: async () => {
    const status = await api.get<RuntimeStatus>('/api/status').catch(() => null)
    if (status) set({ status })
  },
  setStatus: (status) => set({ status }),
}))
```

`frontend/src/stores/runs.ts`:
```ts
import { create } from 'zustand'
import { api } from '../lib/api'
import { formatLog, TERMINAL_STATUSES, type LogEntry } from '../lib/format'
import type { PendingConfirmation, RunSession, RuntimeEvent, RuntimeStatus } from '../types/api'

const MAX_LOGS_PER_SESSION = 500

const STEP_STATUS_BY_EVENT: Record<string, string> = {
  'run.step.started': 'running',
  'run.step.succeeded': 'succeeded',
  'run.step.failed': 'failed',
  'run.blocked': 'blocked',
}
const SESSION_STATUS_BY_EVENT: Record<string, string> = {
  'run.created': 'created', 'run.ready': 'ready', 'run.started': 'running', 'run.blocked': 'blocked',
  'run.recovered': 'running', 'run.stopping': 'stopping', 'run.completed': 'completed', 'run.failed': 'failed', 'run.cancelled': 'cancelled',
}

interface RunsState {
  sessions: RunSession[]
  activeSessionId: string | null
  logs: Record<string, LogEntry[]>
  confirmations: PendingConfirmation[]
  startedAt: Record<string, string>
  applySnapshot: (sessions: RunSession[], confirmations: PendingConfirmation[], status: RuntimeStatus | null) => void
  applyEvent: (event: RuntimeEvent) => void
  setActiveSession: (sessionId: string | null) => void
  clearLogs: (sessionId: string) => void
  refreshSessions: () => Promise<void>
}

function withStatus(session: RunSession, status: string): RunSession {
  return status ? { ...session, status } : session
}

export const useRunsStore = create<RunsState>((set, get) => ({
  sessions: [],
  activeSessionId: null,
  logs: {},
  confirmations: [],
  startedAt: {},
  applySnapshot: (sessions, confirmations, status) => set({ sessions, confirmations }),
  applyEvent: (event) => {
    const sessionId = event.session_id
    if (!sessionId) {
      if (event.name === 'platform.sync.failed') {
        set((state) => ({ logs: { ...state.logs, global: [...(state.logs.global ?? []), formatLog(event)].slice(-MAX_LOGS_PER_SESSION) } }))
      }
      return
    }
    set((state) => {
      const entry = formatLog(event)
      const logs = { ...state.logs, [sessionId]: [...(state.logs[sessionId] ?? []), entry].slice(-MAX_LOGS_PER_SESSION) }
      const startedAt = event.name === 'run.started' && event.timestamp ? { ...state.startedAt, [sessionId]: event.timestamp } : state.startedAt
      const sessionStatus = SESSION_STATUS_BY_EVENT[event.name]
      const stepStatus = STEP_STATUS_BY_EVENT[event.name]
      const stepId = event.payload.step_id as string | undefined
      const sessions = state.sessions.map((session) => {
        if (session.session_id !== sessionId) return session
        let next = sessionStatus ? withStatus(session, sessionStatus) : session
        if (stepStatus && stepId) {
          next = { ...next, steps: next.steps.map((step) => (step.step_id === stepId ? { ...step, status: stepStatus } : step)) }
        }
        return next
      })
      const exists = sessions.some((session) => session.session_id === sessionId)
      const pending = state.confirmations.filter((item) => !(item.session_id === sessionId && item.step_id === stepId) || event.name !== 'run.recovered')
      return {
        activeSessionId: sessionId,
        sessions: exists ? sessions : state.sessions,
        logs,
        startedAt,
        confirmations: pending,
      }
    })
    if (TERMINAL_STATUSES.has(SESSION_STATUS_BY_EVENT[event.name] ?? '')) void get().refreshSessions()
  },
  setActiveSession: (sessionId) => set({ activeSessionId: sessionId }),
  clearLogs: (sessionId) => set((state) => ({ logs: { ...state.logs, [sessionId]: [] } })),
  refreshSessions: async () => {
    const sessions = await api.get<RunSession[]>('/api/runs?limit=50').catch(() => null)
    if (sessions) set({ sessions })
  },
}))
```

`frontend/src/stores/ui.ts`:
```ts
import { create } from 'zustand'
import type { Tone } from '../lib/format'

export interface Toast { id: number; message: string; tone: Tone; action?: { label: string; onClick: () => void } }

interface UiState {
  toasts: Toast[]
  sidebarCollapsed: boolean
  systemStatusOpen: boolean
  notify: (message: string, tone?: Tone, action?: Toast['action']) => void
  dismissToast: (id: number) => void
  toggleSidebar: () => void
  setSystemStatusOpen: (open: boolean) => void
}

const STORAGE_KEY = 'smartaccess.sidebarCollapsed'

function readCollapsed(): boolean {
  return window.localStorage.getItem(STORAGE_KEY) === '1'
}

let nextId = 1

export const useUiStore = create<UiState>((set) => ({
  toasts: [],
  sidebarCollapsed: readCollapsed(),
  systemStatusOpen: false,
  notify: (message, tone = 'info', action) => {
    const id = nextId++
    set((state) => ({ toasts: [...state.toasts, { id, message, tone, action }] }))
    window.setTimeout(() => set((state) => ({ toasts: state.toasts.filter((toast) => toast.id !== id) })), 4000)
  },
  dismissToast: (id) => set((state) => ({ toasts: state.toasts.filter((toast) => toast.id !== id) })),
  toggleSidebar: () =>
    set((state) => {
      const collapsed = !state.sidebarCollapsed
      window.localStorage.setItem(STORAGE_KEY, collapsed ? '1' : '0')
      return { sidebarCollapsed: collapsed }
    }),
  setSystemStatusOpen: (open) => set({ systemStatusOpen: open }),
}))
```
`Tone` 需增加 `'info'`：在 `format.ts` 中 `export type Tone = 'neutral' | 'accent' | 'success' | 'warning' | 'danger' | 'info'`。

- [ ] **Step 7: UI 原语**

`frontend/src/components/ui/Button.tsx`:
```tsx
import { cva, type VariantProps } from 'class-variance-authority'
import type { ButtonHTMLAttributes, forwardRef } from 'react'
import { cn } from '../../lib/cn'

const button = cva(
  'inline-flex items-center justify-center gap-1.5 rounded-md font-medium whitespace-nowrap transition-colors select-none disabled:pointer-events-none disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40',
  {
    variants: {
      variant: {
        default: 'border border-border-strong bg-surface text-fg shadow-xs hover:bg-subtle',
        primary: 'bg-fg text-white hover:bg-zinc-700',
        danger: 'bg-danger text-white hover:bg-red-700',
        ghost: 'text-fg-muted hover:bg-subtle hover:text-fg',
        link: 'h-auto px-0 text-accent hover:underline',
      },
      size: { sm: 'h-7 px-2.5 text-xs', md: 'h-8 px-3 text-sm', lg: 'h-9 px-4 text-base' },
    },
    defaultVariants: { variant: 'default', size: 'md' },
  },
)

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof button> {}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button({ className, variant, size, type = 'button', ...props }, ref) {
  return <button ref={ref} type={type} className={cn(button({ variant, size }), className)} {...props} />
})
```
`IconButton.tsx`:
```tsx
import type { ButtonHTMLAttributes } from 'react'
import { cn } from '../../lib/cn'

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  label: string
  size?: 'sm' | 'md'
}

/** 只有图标的方形按钮，label 作为无障碍名称与悬浮提示。 */
export function IconButton({ label, size = 'md', className, children, ...props }: IconButtonProps) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      className={cn(
        'inline-flex items-center justify-center rounded-md text-fg-muted transition-colors hover:bg-subtle hover:text-fg disabled:pointer-events-none disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40',
        size === 'sm' ? 'h-7 w-7' : 'h-8 w-8',
        className,
      )}
      {...props}
    >
      {children}
    </button>
  )
}
```
`Badge.tsx` + `StatusDot.tsx`:
```tsx
import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'
import type { Tone } from '../../lib/format'

const TONE_CLASS: Record<Tone, string> = {
  neutral: 'bg-subtle text-fg-muted',
  info: 'bg-accent-soft text-accent',
  accent: 'bg-accent-soft text-accent',
  success: 'bg-success-soft text-success',
  warning: 'bg-warning-soft text-warning',
  danger: 'bg-danger-soft text-danger',
}

export function Badge({ tone = 'neutral', className, children }: { tone?: Tone; className?: string; children: ReactNode }) {
  return <span className={cn('inline-flex h-5 items-center rounded-full px-2 text-xs font-medium whitespace-nowrap', TONE_CLASS[tone], className)}>{children}</span>
}

const DOT_CLASS: Record<Tone, string> = {
  neutral: 'bg-fg-subtle', info: 'bg-accent', accent: 'bg-accent', success: 'bg-success', warning: 'bg-warning', danger: 'bg-danger',
}

export function StatusDot({ tone = 'neutral', pulse = false, className }: { tone?: Tone; pulse?: boolean; className?: string }) {
  return <span className={cn('inline-block h-2 w-2 shrink-0 rounded-full', DOT_CLASS[tone], pulse && 'animate-pulse', className)} />
}
```
`Card.tsx`:
```tsx
import type { HTMLAttributes, ReactNode } from 'react'
import { cn } from '../../lib/cn'

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('rounded-lg border border-border bg-surface', className)} {...props} />
}

export function CardHeader({ title, description, actions, className }: { title: ReactNode; description?: ReactNode; actions?: ReactNode; className?: string }) {
  return (
    <div className={cn('flex items-center justify-between gap-3 border-b border-border px-4 py-2.5', className)}>
      <div className="min-w-0">
        <div className="text-base font-semibold text-fg">{title}</div>
        {description ? <div className="text-xs text-fg-muted">{description}</div> : null}
      </div>
      {actions ? <div className="flex shrink-0 items-center gap-2">{actions}</div> : null}
    </div>
  )
}
```
`Input.tsx`（含 `Input`、`Textarea`、`Select`、`NumberInput`、`Checkbox`、`Switch` 合并为一个文件 `fields.tsx`）:
```tsx
import { cn } from '../../lib/cn'
import type { InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from 'react'

const FIELD =
  'h-8 w-full rounded-md border border-border-strong bg-surface px-2.5 text-sm text-fg placeholder:text-fg-subtle transition-colors hover:border-fg-subtle focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:cursor-not-allowed disabled:opacity-50'

export interface FieldProps {
  label?: ReactNode
  hint?: ReactNode
  error?: string
  inline?: boolean
}

export function Field({ label, hint, error, inline, children, className }: FieldProps & { children: ReactNode; className?: string }) {
  return (
    <label className={cn('block', className)}>
      {label ? <div className={cn('mb-1.5 text-xs font-medium text-fg-muted', inline && 'mb-0 flex items-center gap-3')}>{label}</div> : null}
      {children}
      {error ? <div className="mt-1 text-xs text-danger">{error}</div> : hint ? <div className="mt-1 text-xs text-fg-subtle">{hint}</div> : null}
    </label>
  )
}

export function Input({ className, invalid, ...props }: InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean }) {
  return <input className={cn(FIELD, invalid && 'border-danger focus:border-danger focus:ring-danger/20', className)} {...props} />
}

export function Textarea({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cn(FIELD, 'h-auto min-h-20 py-2 leading-relaxed', className)} {...props} />
}

export function Select({ className, children, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <div className="relative">
      <select className={cn(FIELD, 'appearance-none pr-8', className)} {...props}>
        {children}
      </select>
      <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-[10px] text-fg-subtle">▼</span>
    </div>
  )
}

export function NumberInput({ className, unit, ...props }: InputHTMLAttributes<HTMLInputElement> & { unit?: string }) {
  return (
    <div className="relative">
      <input type="number" className={cn(FIELD, unit && 'pr-10', className)} {...props} />
      {unit ? <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-xs text-fg-subtle">{unit}</span> : null}
    </div>
  )
}

export function Checkbox({ className, label, ...props }: InputHTMLAttributes<HTMLInputElement> & { label?: ReactNode }) {
  return (
    <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-fg">
      <input type="checkbox" className={cn('h-3.5 w-3.5 accent-[var(--color-accent)]', className)} {...props} />
      {label ? <span>{label}</span> : null}
    </label>
  )
}

export function Switch({ checked, onChange, label, disabled }: { checked: boolean; onChange: (next: boolean) => void; label?: ReactNode; disabled?: boolean }) {
  return (
    <label className={cn('inline-flex items-center gap-2 text-sm', disabled ? 'cursor-not-allowed opacity-50' : 'cursor-pointer')}>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cn('relative h-5 w-9 rounded-full transition-colors', checked ? 'bg-accent' : 'bg-border-strong')}
      >
        <span className={cn('absolute top-0.5 h-4 w-4 rounded-full bg-white shadow-xs transition-transform', checked ? 'left-[18px]' : 'left-0.5')} />
      </button>
      {label ? <span className="text-fg">{label}</span> : null}
    </label>
  )
}
```
`Dialog.tsx`（基于 radix-ui）:
```tsx
import { Dialog as Primitive } from 'radix-ui'
import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'
import { Button } from './Button'

export function Dialog({ open, onOpenChange, title, description, children, footer, width = 'max-w-lg' }: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: ReactNode
  description?: ReactNode
  children?: ReactNode
  footer?: ReactNode
  width?: string
}) {
  return (
    <Primitive.Root open={open} onOpenChange={onOpenChange}>
      <Primitive.Portal>
        <Primitive.Overlay className="fixed inset-0 z-40 bg-black/30 data-[state=open]:animate-in data-[state=open]:fade-in-0" />
        <Primitive.Content className={cn('fixed left-1/2 top-1/2 z-50 w-[calc(100vw-32px)] -translate-x-1/2 -translate-y-1/2 rounded-lg border border-border bg-surface p-5 shadow-lg focus:outline-none', width)}>
          <Primitive.Title className="text-base font-semibold text-fg">{title}</Primitive.Title>
          {description ? <Primitive.Description className="mt-1 text-sm text-fg-muted">{description}</Primitive.Description> : null}
          <div className="mt-4">{children}</div>
          {footer ? <div className="mt-5 flex justify-end gap-2">{footer}</div> : null}
        </Primitive.Content>
      </Primitive.Portal>
    </Primitive.Root>
  )
}

export function ConfirmDialog({ open, onOpenChange, title, message, confirmLabel = '确定', cancelLabel = '取消', danger, onConfirm }: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: ReactNode
  message: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  danger?: boolean
  onConfirm: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={title} width="max-w-md"
      footer={<>
        <Button variant="default" onClick={() => onOpenChange(false)}>{cancelLabel}</Button>
        <Button variant={danger ? 'danger' : 'primary'} onClick={() => { onConfirm(); onOpenChange(false) }}>{confirmLabel}</Button>
      </>}
    >
      <div className="text-sm leading-relaxed text-fg-muted">{message}</div>
    </Dialog>
  )
}
```
`Tabs.tsx`（同时导出 `Tooltip`、`EmptyState`、`Spinner`）:
```tsx
import { Tooltip as TooltipPrimitive } from 'radix-ui'
import type { ReactNode } from 'react'
import { Loader2 } from 'lucide-react'
import { cn } from '../../lib/cn'

export function Tabs<T extends string>({ value, onChange, items, className }: { value: T; onChange: (next: T) => void; items: { value: T; label: ReactNode }[]; className?: string }) {
  return (
    <div role="tablist" className={cn('flex items-center gap-0.5 rounded-md bg-subtle p-0.5', className)}>
      {items.map((item) => (
        <button key={item.value} role="tab" type="button" aria-selected={value === item.value} onClick={() => onChange(item.value)}
          className={cn('h-7 rounded-[6px] px-3 text-sm text-fg-muted transition-colors hover:text-fg', value === item.value && 'bg-surface text-fg shadow-xs')}>
          {item.label}
        </button>
      ))}
    </div>
  )
}

export function Tooltip({ content, children }: { content: ReactNode; children: ReactNode }) {
  return (
    <TooltipPrimitive.Provider delayDuration={300}>
      <TooltipPrimitive.Root>
        <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
        <TooltipPrimitive.Portal>
          <TooltipPrimitive.Content sideOffset={6} className="z-50 rounded-md border border-border bg-surface px-2 py-1 text-xs text-fg shadow-md">
            {content}
            <TooltipPrimitive.Arrow className="fill-border" width={10} height={4} />
          </TooltipPrimitive.Content>
        </TooltipPrimitive.Portal>
      </TooltipPrimitive.Root>
    </TooltipPrimitive.Provider>
  )
}

export function EmptyState({ title, description, action, className }: { title: ReactNode; description?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={cn('flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border-strong px-6 py-10 text-center', className)}>
      <div className="text-sm font-medium text-fg">{title}</div>
      {description ? <div className="max-w-sm text-xs text-fg-muted">{description}</div> : null}
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  )
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn('h-4 w-4 animate-spin text-fg-muted', className)} />
}
```

- [ ] **Step 8: 布局组件**

`frontend/src/components/layout/AppShell.tsx`:
```tsx
import { useEffect, useMemo } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router'
import { useAppStore } from '../../stores/app'
import { useRunsStore } from '../../stores/runs'
import { connectWs } from '../../lib/ws'
import { Sidebar } from './Sidebar'
import { FirstRunBanner } from './FirstRunBanner'
import { RunStatusBar } from './RunStatusBar'
import { Toasts } from './Toasts'

/** 应用外壳：侧栏 + 内容区 + 首次引导横幅 + 运行状态条 + 通知。 */
export function AppShell() {
  const navigate = useNavigate()
  const location = useLocation()
  const loadBootstrap = useAppStore((state) => state.loadBootstrap)
  const applySnapshot = useRunsStore((state) => state.applySnapshot)
  const applyEvent = useRunsStore((state) => state.applyEvent)
  const setStatus = useAppStore((state) => state.setStatus)
  const refreshStatus = useAppStore((state) => state.refreshStatus)

  useEffect(() => {
    void loadBootstrap()
    return connectWs((message) => {
      if (message.type === 'snapshot') {
        applySnapshot(message.sessions, message.confirmations, message.runtime_status)
        if (message.runtime_status) setStatus(message.runtime_status)
      } else if (message.type === 'event') {
        applyEvent(message.event)
        if (message.event.name === 'template.published' || message.event.name === 'workflow.standardized') void refreshStatus()
      }
    })
  }, [loadBootstrap, applySnapshot, applyEvent, setStatus, refreshStatus])

  // 原生壳点击悬浮条/告警后通过该事件让前端跳转
  useEffect(() => {
    const handler = (event: Event) => {
      const path = (event as CustomEvent<{ path?: string }>).detail?.path
      if (path) navigate(path)
    }
    window.addEventListener('smartaccess:navigate', handler)
    return () => window.removeEventListener('smartaccess:navigate', handler)
  }, [navigate])

  const section = useMemo(() => routeSection(location.pathname), [location.pathname])

  return (
    <div className="flex h-full min-h-0 bg-bg text-fg">
      <Sidebar currentPath={location.pathname} onNavigate={(path) => navigate(path)} />
      <main className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <FirstRunBanner onGoToSettings={() => navigate('/settings/basic')} />
        <RunStatusBar onClick={() => navigate('/monitoring')} />
        <div className="min-h-0 flex-1 overflow-y-auto p-5">
          <Outlet key={section} />
        </div>
      </main>
      <Toasts />
    </div>
  )
}

function routeSection(pathname: string): string {
  const [, first] = pathname.split('/')
  return first ?? ''
}
```

`frontend/src/components/layout/Sidebar.tsx`:
```tsx
import { Activity, Crosshair, Database, Layers, LayoutDashboard, ListOrdered, Minus, PanelLeft, Settings, type LucideIcon } from 'lucide-react'
import { api } from '../../lib/api'
import { cn } from '../../lib/cn'
import { useAppStore } from '../../stores/app'
import { useUiStore } from '../../stores/ui'
import { Tooltip } from '../ui/Tabs'

interface NavItem { path: string; label: string; icon: LucideIcon }
interface NavGroup { title: string; items: NavItem[] }

const GROUPS: NavGroup[] = [
  { title: '配置', items: [
    { path: '/devices', label: '设备接入', icon: Crosshair },
    { path: '/workflows', label: '工作流', icon: ListOrdered },
    { path: '/templates', label: '模板/平台', icon: Layers },
  ] },
  { title: '运行', items: [
    { path: '/monitoring', label: '运行监控', icon: Activity },
    { path: '/overview', label: '运行概览', icon: LayoutDashboard },
  ] },
  { title: '数据', items: [{ path: '/collection', label: '数据采集', icon: Database }] },
  { title: '其他', items: [{ path: '/settings', label: '系统设置', icon: Settings }] },
]

export function Sidebar({ currentPath, onNavigate }: { currentPath: string; onNavigate: (path: string) => void }) {
  const collapsed = useUiStore((state) => state.sidebarCollapsed)
  const toggleSidebar = useUiStore((state) => state.toggleSidebar)
  const bootstrap = useAppStore((state) => state.bootstrap)
  const notify = useUiStore((state) => state.notify)
  const isActive = (path: string) => currentPath === path || currentPath.startsWith(`${path}/`)
  const version = bootstrap?.version_display ?? ''
  const connected = Boolean(bootstrap?.user?.username)

  const hideToTray = async () => {
    try { await api.post('/api/shell/hide-to-tray') } catch (error) { notify(error instanceof Error ? error.message : String(error), 'warning') }
  }

  return (
    <aside className={cn('flex h-full shrink-0 flex-col border-r border-border bg-bg transition-[width] duration-200', collapsed ? 'w-[60px]' : 'w-[232px]')}>
      <div className={cn('flex h-12 items-center gap-2 px-3', collapsed && 'justify-center px-0')}>
        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-fg text-xs font-bold text-white">SA</div>
        {!collapsed ? (
          <div className="min-w-0 flex-1 leading-tight">
            <div className="truncate text-sm font-semibold">SmartAccess</div>
            <div className="truncate text-xs text-fg-subtle">{version}</div>
          </div>
        ) : null}
        <button type="button" aria-label={collapsed ? '展开侧栏' : '收起侧栏'} onClick={toggleSidebar} className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-fg-subtle hover:bg-subtle hover:text-fg">
          <PanelLeft className="h-4 w-4" />
        </button>
      </div>
      <nav className="flex-1 overflow-y-auto px-2 py-2">
        {GROUPS.map((group) => (
          <div key={group.title} className="mb-3">
            {collapsed ? <div className="mx-auto mb-1 h-px w-6 bg-border" /> : <div className="mb-1 px-2.5 text-xs text-fg-subtle">{group.title}</div>}
            {group.items.map((item) => {
              const active = isActive(item.path)
              const Icon = item.icon
              return (
                <Tooltip key={item.path} content={collapsed ? item.label : null}>
                  <button type="button" onClick={() => onNavigate(item.path)}
                    className={cn('flex h-8 w-full items-center gap-2.5 rounded-md px-2.5 text-left text-sm text-fg-muted transition-colors hover:bg-subtle hover:text-fg', active && 'bg-subtle font-medium text-fg', collapsed && 'justify-center px-0')}>
                    <Icon className="h-4 w-4 shrink-0" strokeWidth={1.75} />
                    {collapsed ? null : <span className="truncate">{item.label}</span>}
                  </button>
                </Tooltip>
              )
            })}
          </div>
        ))}
      </nav>
      {!collapsed ? (
        <div className="m-2 rounded-lg border border-border bg-surface p-2.5">
          <div className="text-xs text-fg-subtle">执行端</div>
          <div className="truncate text-sm font-medium" title={bootstrap?.device_id}>{bootstrap?.device_id || '未配置设备 ID'}</div>
          <div className="mt-1.5 flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-xs text-fg-muted">
              <span className={cn('h-1.5 w-1.5 rounded-full', connected ? 'bg-success' : 'bg-fg-subtle')} />
              {connected ? '已登录平台' : '未登录平台'}
            </span>
            {bootstrap?.tray_available ? (
              <Tooltip content="缩到托盘">
                <button type="button" aria-label="缩到托盘" onClick={() => void hideToTray()} className="flex h-6 w-6 items-center justify-center rounded-md text-fg-muted hover:bg-subtle hover:text-fg">
                  <Minus className="h-4 w-4" />
                </button>
              </Tooltip>
            ) : null}
          </div>
        </div>
      ) : null}
    </aside>
  )
}
```
`frontend/src/components/layout/PageHeader.tsx`:
```tsx
import type { ReactNode } from 'react'

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-4 flex items-start justify-between gap-4">
      <div className="min-w-0">
        <h1 className="truncate text-xl font-semibold leading-tight">{title}</h1>
        {subtitle ? <div className="mt-0.5 text-sm text-fg-muted">{subtitle}</div> : null}
      </div>
      {actions ? <div className="flex shrink-0 items-center gap-2">{actions}</div> : null}
    </div>
  )
}
```

`frontend/src/components/layout/RunStatusBar.tsx`:
```tsx
import { AlertTriangle, Loader2 } from 'lucide-react'
import { ACTIVE_STATUSES } from '../../lib/format'
import { useRunsStore } from '../../stores/runs'
import { cn } from '../../lib/cn'

/** 有活跃会话时显示的运行状态条；点击跳转运行监控。 */
export function RunStatusBar({ onClick }: { onClick: () => void }) {
  const sessions = useRunsStore((state) => state.sessions)
  const active = sessions.filter((session) => ACTIVE_STATUSES.has(session.status))
  if (active.length === 0) return null
  const blocked = active.find((session) => session.status === 'blocked')
  const running = active.find((session) => session.status === 'running' || session.status === 'stopping')
  const target = blocked ?? running ?? active[0]
  const steps = target?.steps ?? []
  const current = steps.find((step) => step.status === 'running' || step.status === 'blocked')
  const index = current ? steps.indexOf(current) + 1 : 0
  const label = blocked
    ? `等待人工确认 · ${blocked.workflow_name || blocked.workflow_id}`
    : running
      ? `运行中 · ${running.workflow_name || running.workflow_id}${current ? ` · 第 ${index}/${steps.length} 步 ${current.action} ${current.step_id}` : ''}`
      : `${active.length} 个运行`
  return (
    <button type="button" onClick={onClick}
      className={cn('mb-4 flex w-full items-center gap-2 rounded-lg border px-3 py-2 text-left text-sm transition-colors',
        blocked ? 'border-danger/30 bg-danger-soft text-danger hover:bg-danger-soft/80' : 'border-accent/20 bg-accent-soft text-accent hover:bg-accent-soft/80')}>
      {blocked ? <AlertTriangle className="h-4 w-4" /> : <Loader2 className="h-4 w-4 animate-spin" />}
      <span className="truncate">{label}</span>
    </button>
  )
}
```

`frontend/src/components/layout/FirstRunBanner.tsx`:
```tsx
import { useEffect, useState } from 'react'
import { Info, X } from 'lucide-react'
import { useAppStore } from '../../stores/app'

const DISMISS_KEY = 'smartaccess.firstRunDismissed'

/** 尚未创建 .env 时提示用户去设置页；关闭后本次不再显示。 */
export function FirstRunBanner({ onGoToSettings }: { onGoToSettings: () => void }) {
  const envExists = useAppStore((state) => state.bootstrap?.env_file_exists)
  const [dismissed, setDismissed] = useState(() => window.localStorage.getItem(DISMISS_KEY) === '1')
  useEffect(() => { if (envExists) window.localStorage.removeItem(DISMISS_KEY) }, [envExists])
  if (envExists !== false || dismissed) return null
  return (
    <div className="mx-5 mt-4 flex items-start gap-2 rounded-lg border border-warning/30 bg-warning-soft px-3 py-2 text-sm text-fg">
      <Info className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
      <div className="flex-1">尚未创建配置文件 .env，当前各服务运行在模拟模式，无法截图、识别和连接平台。</div>
      <button type="button" className="text-xs font-medium text-warning hover:underline" onClick={onGoToSettings}>去设置</button>
      <button type="button" aria-label="关闭" className="text-fg-subtle hover:text-fg" onClick={() => { window.localStorage.setItem(DISMISS_KEY, '1'); setDismissed(true) }}>
        <X className="h-4 w-4" />
      </button>
    </div>
  )
}
```

`frontend/src/components/layout/SystemStatusPopover.tsx`:
```tsx
import { Info } from 'lucide-react'
import { Popover } from 'radix-ui'
import { useAppStore } from '../../stores/app'

const ROWS: { key: keyof NonNullable<ReturnType<typeof useAppStore.getState>['status']>; label: string }[] = [
  { key: 'automation_provider', label: '自动化' }, { key: 'ocr_mode', label: 'OCR' }, { key: 'platform_provider', label: '平台' },
  { key: 'ai_text_provider', label: 'AI 文字' }, { key: 'ai_vision_provider', label: 'AI 多模态' },
]

/** 顶栏 ⓘ 系统状态浮层，替代旧版右侧状态栏。 */
export function SystemStatusPopover() {
  const status = useAppStore((state) => state.status)
  const bootstrap = useAppStore((state) => state.bootstrap)
  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <button type="button" aria-label="系统状态" className="flex h-8 w-8 items-center justify-center rounded-md text-fg-muted hover:bg-subtle hover:text-fg">
          <Info className="h-4 w-4" />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content sideOffset={6} className="z-50 w-72 rounded-lg border border-border bg-surface p-3 text-sm shadow-md focus:outline-none">
          <div className="mb-2 text-xs font-medium text-fg-subtle">系统状态</div>
          <dl className="space-y-1.5">
            <div className="flex justify-between gap-3"><dt className="text-fg-muted">工作区</dt><dd className="truncate text-fg" title={status?.workspace_dir}>{status?.workspace_dir ?? '-'}</dd></div>
            {ROWS.map((row) => (
              <div key={row.key} className="flex justify-between gap-3"><dt className="text-fg-muted">{row.label}</dt><dd className="text-fg">{status?.[row.key] ?? '-'}</dd></div>
            ))}
            <div className="flex justify-between gap-3"><dt className="text-fg-muted">执行端</dt><dd className="text-fg">{bootstrap?.device_id || '未配置'}</dd></div>
            <div className="flex justify-between gap-3"><dt className="text-fg-muted">登录用户</dt><dd className="text-fg">{bootstrap?.user?.username || '未登录'}</dd></div>
          </dl>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}
```
`SystemStatusPopover` 放在内容区右上角：`AppShell` 的 `<main>` 内加一个绝对定位容器 `<div className="absolute right-4 top-3 z-30"><SystemStatusPopover /></div>`（`main` 设 `relative`）。

`frontend/src/components/layout/Toasts.tsx`:
```tsx
import { AlertCircle, AlertTriangle, CheckCircle2, Info, X } from 'lucide-react'
import type { Tone } from '../../lib/format'
import { cn } from '../../lib/cn'
import { useUiStore } from '../../stores/ui'

const ICON: Record<Tone, typeof Info> = { neutral: Info, info: Info, accent: Info, success: CheckCircle2, warning: AlertTriangle, danger: AlertCircle }
const STYLE: Record<Tone, string> = {
  neutral: 'border-border', info: 'border-border', accent: 'border-accent/30', success: 'border-success/30', warning: 'border-warning/30', danger: 'border-danger/30',
}

export function Toasts() {
  const toasts = useUiStore((state) => state.toasts)
  const dismiss = useUiStore((state) => state.dismissToast)
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-80 flex-col gap-2">
      {toasts.map((toast) => {
        const Icon = ICON[toast.tone]
        return (
          <div key={toast.id} className={cn('pointer-events-auto flex items-start gap-2 rounded-lg border bg-surface px-3 py-2.5 text-sm shadow-md', STYLE[toast.tone])}>
            <Icon className="mt-0.5 h-4 w-4 shrink-0 text-fg-muted" />
            <div className="flex-1 leading-relaxed text-fg">{toast.message}</div>
            {toast.action ? (
              <button type="button" className="text-xs font-medium text-accent hover:underline" onClick={() => { toast.action?.onClick(); dismiss(toast.id) }}>{toast.action.label}</button>
            ) : null}
            <button type="button" aria-label="关闭" className="text-fg-subtle hover:text-fg" onClick={() => dismiss(toast.id)}><X className="h-3.5 w-3.5" /></button>
          </div>
        )
      })}
    </div>
  )
}
```

- [ ] **Step 9: 入口、路由与占位页**

`frontend/src/main.tsx`:
```tsx
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { HashRouter } from 'react-router'
import './styles/base.css'
import { App } from './App'

const root = document.getElementById('root')
if (!root) throw new Error('缺少 #root 挂载点')
createRoot(root).render(
  <StrictMode>
    <HashRouter>
      <App />
    </HashRouter>
  </StrictMode>,
)
```

`frontend/src/App.tsx`（Phase 1 先挂占位页，Task 13/14 替换为真实页面）:
```tsx
import { Navigate, Route, Routes } from 'react-router'
import { AppShell } from './components/layout/AppShell'
import { PlaceholderPage } from './features/PlaceholderPage'

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Navigate to="/devices" replace />} />
        <Route path="devices" element={<PlaceholderPage title="设备接入" />} />
        <Route path="devices/:id" element={<PlaceholderPage title="设备接入" />} />
        <Route path="workflows" element={<PlaceholderPage title="工作流" />} />
        <Route path="workflows/:id" element={<PlaceholderPage title="工作流" />} />
        <Route path="monitoring" element={<PlaceholderPage title="运行监控" />} />
        <Route path="templates" element={<PlaceholderPage title="模板/平台" />} />
        <Route path="overview" element={<PlaceholderPage title="运行概览" />} />
        <Route path="collection" element={<PlaceholderPage title="数据采集" />} />
        <Route path="settings/*" element={<PlaceholderPage title="系统设置" />} />
        <Route path="*" element={<Navigate to="/devices" replace />} />
      </Route>
    </Routes>
  )
}
```

`frontend/src/features/PlaceholderPage.tsx`:
```tsx
import { Construction } from 'lucide-react'
import { PageHeader } from '../components/layout/PageHeader'

/** Phase 2/3 接入前的页面占位。 */
export function PlaceholderPage({ title }: { title: string }) {
  return (
    <div>
      <PageHeader title={title} />
      <div className="flex flex-col items-center justify-center gap-3 rounded-lg border border-dashed border-border-strong py-16 text-fg-muted">
        <Construction className="h-6 w-6" />
        <div className="text-sm">该页面将在后续阶段接入。</div>
      </div>
    </div>
  )
}
```

Run: `cd frontend && npm run typecheck && npm run build`
Expected: 无类型错误；生成 `frontend/dist/index.html` 与 `frontend/dist/assets/`。

- [ ] **Step 10: 提交**

```bash
git add frontend/package.json frontend/package-lock.json frontend/vite.config.ts frontend/tsconfig.json frontend/index.html frontend/src
git commit -m "新增 React 前端工程脚手架

- Vite + React 19 + TypeScript + Tailwind 4，设计 token 唯一定义
- API 客户端、WebSocket 自动重连、应用/运行/界面三个状态仓库
- 按钮/徽章/卡片/表单/对话框等原语与侧栏、页面头、运行状态条、首次引导横幅、通知布局
- 日志格式化、ROI 几何、设备 ID 校验、步骤摘要纯逻辑库及单测"
```

---

### Task 13: 运行监控页

**Files:**
- Modify: `frontend/src/stores/runs.ts`（增加 `stepDetails`、`endedAt`）
- Create: `frontend/src/features/monitoring/MonitoringPage.tsx`、`NewRunCard.tsx`、`SessionList.tsx`、`SessionHeader.tsx`、`ConfirmCard.tsx`、`StepTimeline.tsx`、`RunLog.tsx`、`RuntimeInputDialog.tsx`
- Modify: `frontend/src/App.tsx`（挂载 `/monitoring`、`/monitoring/:session`）
- Modify: `frontend/src/lib/format.ts`（`ACTION_LABEL` 已有；补 `INCIDENT_LABEL`）

**Interfaces:**
- Consumes: `useRunsStore`（Task 12）、`api`、`format.ts` 标签。
- Produces: `StepDetail { precheck?: Record<string, unknown>; observed?: Record<string, unknown>; blocked?: Record<string, unknown>; error?: string }`；store 新增 `stepDetails: Record<string, Record<string, StepDetail>>`、`endedAt: Record<string, string>`。

- [ ] **Step 1: 扩展 runs store**

在 `stores/runs.ts` 的 `RunsState` 增加：
```ts
export interface StepDetail {
  precheck?: Record<string, unknown>
  precheckName?: string
  observed?: Record<string, unknown>
  blocked?: Record<string, unknown>
  error?: string
}
```
state 字段 `stepDetails: Record<string, Record<string, StepDetail>>`、`endedAt: Record<string, string>`（初值 `{}`）。`applyEvent` 的 `set` 回调里，在计算 `sessions` 之后追加：
```ts
      let details = state.stepDetails[sessionId] ?? {}
      if (stepId && event.name.startsWith('run.step.precheck.')) details = { ...details, [stepId]: { ...details[stepId], precheck: event.payload, precheckName: event.name } }
      if (stepId && event.name === 'run.step.observed') details = { ...details, [stepId]: { ...details[stepId], observed: event.payload } }
      if (stepId && event.name === 'run.blocked') details = { ...details, [stepId]: { ...details[stepId], blocked: event.payload } }
      if (stepId && (event.name === 'run.step.failed' || event.name === 'run.failed')) details = { ...details, [stepId]: { ...details[stepId], error: String(event.payload.detail ?? event.payload.error ?? '') } }
      const terminal = TERMINAL_STATUSES.has(SESSION_STATUS_BY_EVENT[event.name] ?? '') && event.timestamp
```
返回对象追加 `stepDetails: { ...state.stepDetails, [sessionId]: details }` 与 `endedAt: terminal ? { ...state.endedAt, [sessionId]: event.timestamp! } : state.endedAt`。
`refreshSessions` 时对不在列表中的新会话（如启动后快照尚未包含）保持原样；`applySnapshot` 同时把 `endedAt` 置空（`{ ...set, endedAt: {} }` 不必要，保持简单：不动）。
`format.ts` 追加：
```ts
export const INCIDENT_LABEL: Record<string, string> = {
  WindowMissing: '未检测到目标窗口', DevicePopup: '设备软件出现异常弹窗', SafetyLimitViolation: '触发安全限制',
  TemplateVersionMissing: '模板版本缺失', LowConfidence: 'OCR 置信度不足', OcrMismatch: 'OCR 结果不匹配', Timeout: '等待超时', Unknown: '未知异常',
}
```

- [ ] **Step 2: 实现 NewRunCard、RuntimeInputDialog**

`frontend/src/features/monitoring/RuntimeInputDialog.tsx`:
```tsx
import { useEffect, useState } from 'react'
import type { InputField } from '../../types/api'
import { ACTION_LABEL } from '../../lib/format'
import { Dialog } from '../../components/ui/Dialog'
import { Field, Input } from '../../components/ui/fields'
import { Button } from '../../components/ui/Button'

/** 运行前填写输入步骤的值；全部必填。 */
export function RuntimeInputDialog({ fields, open, onCancel, onStart }: { fields: InputField[]; open: boolean; onCancel: () => void; onStart: (values: Record<string, string>) => void }) {
  const [values, setValues] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  useEffect(() => { if (open) { setValues({}); setError('') } }, [open, fields])
  const submit = () => {
    const missing = fields.filter((field) => !values[field.step_id]?.trim())
    if (missing.length) { setError(`请填写：${missing.map((field) => field.step_id).join('、')}`); return }
    onStart(Object.fromEntries(fields.map((field) => [field.step_id, values[field.step_id]?.trim() ?? ''])))
  }
  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) onCancel() }} title="填写运行参数" description="本次运行需要以下输入，全部为必填项。"
      footer={<><Button variant="default" onClick={onCancel}>取消</Button><Button variant="primary" onClick={submit}>开始运行</Button></>}>
      <div className="space-y-3">
        {fields.map((field) => (
          <Field key={field.step_id} label={`${field.step_id} / ${ACTION_LABEL[field.action] ?? field.action} / ${field.anchor_id ?? '-'}`}>
            <Input value={values[field.step_id] ?? ''} placeholder={field.template.replace('{input}', '')} onChange={(event) => setValues((prev) => ({ ...prev, [field.step_id]: event.target.value }))} onKeyDown={(event) => { if (event.key === 'Enter') submit() }} />
          </Field>
        ))}
        {error ? <div className="text-xs text-danger">{error}</div> : null}
      </div>
    </Dialog>
  )
}
```

`frontend/src/features/monitoring/NewRunCard.tsx`:
```tsx
import { useEffect, useState } from 'react'
import { Play } from 'lucide-react'
import { api } from '../../lib/api'
import type { InputField, RunSummary, WorkflowSummary } from '../../types/api'
import { useUiStore } from '../../stores/ui'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card, CardHeader } from '../../components/ui/Card'
import { Select } from '../../components/ui/fields'
import { RuntimeInputDialog } from './RuntimeInputDialog'

/** 左栏"新建运行"卡：选工作流、看绑定设备摘要、开始。 */
export function NewRunCard({ workflows, onStart }: { workflows: WorkflowSummary[]; onStart: (sessionId: string) => void }) {
  const notify = useUiStore((state) => state.notify)
  const [workflowId, setWorkflowId] = useState('')
  const [summary, setSummary] = useState<RunSummary | null>(null)
  const [fields, setFields] = useState<InputField[] | null>(null)
  const [pending, setPending] = useState(false)

  useEffect(() => {
    if (!workflowId) { setSummary(null); return }
    api.get<RunSummary>(`/api/workflows/${encodeURIComponent(workflowId)}/run-summary`).then(setSummary).catch(() => setSummary(null))
  }, [workflowId])

  const start = async () => {
    if (!workflowId) return
    setPending(true)
    try {
      const inputFields = await api.get<InputField[]>(`/api/workflows/${encodeURIComponent(workflowId)}/input-fields`)
      if (inputFields.length) { setFields(inputFields); return }
      await launch({})
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    } finally {
      setPending(false)
    }
  }

  const launch = async (runtimeInputs: Record<string, string>) => {
    try {
      const session = await api.post<{ session_id: string }>('/api/runs', { workflow_id: workflowId, runtime_inputs: runtimeInputs })
      onStart(session.session_id)
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }

  return (
    <Card>
      <CardHeader title="新建运行" />
      <div className="space-y-3 p-3">
        <Select value={workflowId} onChange={(event) => setWorkflowId(event.target.value)}>
          <option value="">选择工作流</option>
          {workflows.map((workflow) => <option key={workflow.workflow_id} value={workflow.workflow_id}>{workflow.workflow_id}（{workflow.step_count} 步）</option>)}
        </Select>
        {summary ? (
          <div className="rounded-md border border-border bg-subtle/60 p-2.5 text-xs leading-relaxed">
            <div className="mb-1 flex items-center justify-between">
              <span className="font-medium text-fg">{summary.workflow_id}</span>
              <Badge tone={summary.device_found ? 'success' : 'warning'}>{summary.device_found ? '设备已绑定' : '设备未找到'}</Badge>
            </div>
            <div className="text-fg-muted">模板：{summary.template_label} · 状态：{summary.lifecycle_state}</div>
            <div className="text-fg-muted">设备：{summary.anchor_profile} · 窗口：{summary.title_contains ?? '-'}</div>
            <div className="text-fg-muted">锚点 {summary.anchor_count} 个（OCR {summary.ocr_anchor_count} 个）· 动作：{summary.actions.join('、') || '-'}</div>
          </div>
        ) : null}
        <Button variant="primary" className="w-full" disabled={!workflowId || pending} onClick={() => void start()}>
          <Play className="h-4 w-4" />{pending ? '启动中' : '开始'}
        </Button>
      </div>
      <RuntimeInputDialog fields={fields ?? []} open={fields !== null} onCancel={() => setFields(null)} onStart={(values) => { setFields(null); void launch(values) }} />
    </Card>
  )
}
```

- [ ] **Step 3: 实现 SessionList、SessionHeader、ConfirmCard**

`frontend/src/features/monitoring/SessionList.tsx`:
```tsx
import type { RunSession } from '../../types/api'
import { SESSION_STATUS_LABEL, SESSION_STATUS_TONE } from '../../lib/format'
import { cn } from '../../lib/cn'
import { Badge } from '../../components/ui/Badge'
import { Card, CardHeader } from '../../components/ui/Card'

export function SessionList({ sessions, activeId, onSelect }: { sessions: RunSession[]; activeId: string | null; onSelect: (sessionId: string) => void }) {
  return (
    <Card className="min-h-0 flex-1">
      <CardHeader title="会话" description={`最近 ${sessions.length} 条`} />
      <div className="overflow-y-auto p-1.5">
        {sessions.length === 0 ? <div className="px-2 py-6 text-center text-xs text-fg-subtle">还没有运行记录</div> : null}
        {sessions.map((session) => (
          <button key={session.session_id} type="button" onClick={() => onSelect(session.session_id)}
            className={cn('flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-subtle', activeId === session.session_id && 'bg-subtle')}>
            <Badge tone={SESSION_STATUS_TONE[session.status] ?? 'neutral'}>{SESSION_STATUS_LABEL[session.status] ?? session.status}</Badge>
            <span className="min-w-0 flex-1 truncate text-sm">{session.workflow_name || session.workflow_id}</span>
            <span className="shrink-0 text-xs text-fg-subtle">{session.session_id.slice(4, 12)}</span>
          </button>
        ))}
      </div>
    </Card>
  )
}
```

`frontend/src/features/monitoring/SessionHeader.tsx`:
```tsx
import { useEffect, useState } from 'react'
import type { RunSession } from '../../types/api'
import { ACTION_LABEL, elapsedBetween, SESSION_STATUS_LABEL, SESSION_STATUS_TONE } from '../../lib/format'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'

const STOPPABLE = new Set(['created', 'ready', 'running', 'blocked', 'stopping'])

/** 会话状态头：状态徽章、工作流/设备/来源、当前步骤、耗时与进度条；运行中每秒刷新耗时。 */
export function SessionHeader({ session, startedAt, endedAt, onStop, stopping }: { session: RunSession; startedAt: string | null; endedAt: string | null; onStop: () => void; stopping: boolean }) {
  const live = STOPPABLE.has(session.status)
  const [, tick] = useState(0)
  useEffect(() => {
    if (!live) return
    const timer = window.setInterval(() => tick((value) => value + 1), 1000)
    return () => window.clearInterval(timer)
  }, [live])
  const total = session.steps.length
  const done = session.steps.filter((step) => ['succeeded', 'failed', 'cancelled'].includes(step.status)).length
  const current = session.steps.find((step) => ['running', 'blocked'].includes(step.status))
  const percent = total ? Math.round((done / total) * 100) : 0
  return (
    <div className="rounded-lg border border-border bg-surface p-4">
      <div className="flex items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-3">
          <Badge tone={SESSION_STATUS_TONE[session.status] ?? 'neutral'} className="h-6 px-2.5 text-sm">{SESSION_STATUS_LABEL[session.status] ?? session.status}</Badge>
          <div className="min-w-0">
            <div className="truncate text-base font-semibold">{session.workflow_name || session.workflow_id}</div>
            <div className="truncate text-xs text-fg-muted">设备 {session.device_id || '-'} · {session.trigger_source === 'remote' ? '云端下发' : '本地发起'}{session.template_id ? ` · 模板 ${session.template_id}@${session.template_version}` : ''}</div>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-3 text-xs text-fg-muted">
          {current ? <span>第 {session.steps.indexOf(current) + 1}/{total} 步 {ACTION_LABEL[current.action] ?? current.action} {current.step_id}</span> : <span>已完成 {done}/{total} 步</span>}
          <span>耗时 {elapsedBetween(startedAt, endedAt ?? new Date().toISOString())}</span>
          <Button variant="danger" size="sm" disabled={!STOPPABLE.has(session.status) || stopping} onClick={onStop}>停止</Button>
        </div>
      </div>
      <div className="mt-3 h-1 overflow-hidden rounded-full bg-subtle">
        <div className="h-full rounded-full bg-accent transition-[width]" style={{ width: `${percent}%` }} />
      </div>
    </div>
  )
}
```

`frontend/src/features/monitoring/ConfirmCard.tsx`:
```tsx
import { AlertTriangle, ShieldAlert } from 'lucide-react'
import { api } from '../../lib/api'
import type { PendingConfirmation, RunSession } from '../../types/api'
import type { StepDetail } from '../../stores/runs'
import { INCIDENT_LABEL } from '../../lib/format'
import { useUiStore } from '../../stores/ui'
import { Button } from '../../components/ui/Button'

/** 等待人工确认时的置顶卡片；阻塞无需确认（窗口缺失/异常弹窗）时只提示。 */
export function ConfirmCard({ session, pending, details }: { session: RunSession; pending: PendingConfirmation[]; details: Record<string, StepDetail> }) {
  const notify = useUiStore((state) => state.notify)
  if (session.status !== 'blocked') return null
  const blockedStep = session.steps.find((step) => step.status === 'blocked')
  const request = pending.find((item) => item.session_id === session.session_id) ?? (pending.length ? pending[0] : null)
  const detail = blockedStep ? details[blockedStep.step_id] : undefined
  const reason = request?.reason ?? String(detail?.blocked?.reason ?? detail?.blocked?.detail ?? '工作流已阻塞')
  const incident = String(detail?.blocked?.incident_type ?? request?.incident_type ?? '')
  const respond = async (confirmed: boolean) => {
    if (!request) return
    try {
      await api.post(`/api/runs/${encodeURIComponent(session.session_id)}/confirm`, { step_id: request.step_id, confirmed })
    } catch (error) {
      notify(error instanceof Error ? error.message : String(error), 'danger')
    }
  }
  const needsReply = Boolean(request)
  return (
    <div className={`flex items-start gap-3 rounded-lg border p-3 ${needsReply ? 'border-danger/30 bg-danger-soft' : 'border-warning/30 bg-warning-soft'}`}>
      {needsReply ? <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-danger" /> : <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />}
      <div className="min-w-0 flex-1">
        <div className="text-sm font-semibold text-fg">{needsReply ? '需要人工确认' : INCIDENT_LABEL[incident] ?? '运行阻塞'}</div>
        <div className="mt-0.5 text-sm text-fg-muted break-words">{reason}</div>
        {needsReply ? <div className="mt-0.5 text-xs text-fg-subtle">确认后继续运行；保持阻塞则运行不会继续。</div> : <div className="mt-0.5 text-xs text-fg-subtle">此类阻塞不等待人工确认，运行将结束；可点击「停止」结束会话。</div>}
      </div>
      {needsReply ? (
        <div className="flex shrink-0 gap-2">
          <Button variant="default" size="sm" onClick={() => void respond(false)}>保持阻塞</Button>
          <Button variant="primary" size="sm" onClick={() => void respond(true)}>确认继续</Button>
        </div>
      ) : null}
    </div>
  )
}
```

- [ ] **Step 4: 实现 StepTimeline 与 RunLog**

`frontend/src/features/monitoring/StepTimeline.tsx`:
```tsx
import { useState } from 'react'
import { AlertCircle, CheckCircle2, Circle, CircleDashed, Clock, Loader2, PauseCircle } from 'lucide-react'
import type { RunSession } from '../../types/api'
import type { StepDetail } from '../../stores/runs'
import { ACTION_LABEL, STEP_STATUS_LABEL, STEP_STATUS_TONE, type Tone } from '../../lib/format'
import { imageUrl } from '../../lib/api'
import { cn } from '../../lib/cn'
import { Badge, StatusDot } from '../../components/ui/Badge'
import { Card, CardHeader } from '../../components/ui/Card'
import { Dialog } from '../../components/ui/Dialog'

const ICON: Record<string, typeof Circle> = { pending: CircleDashed, running: Loader2, observed: Clock, succeeded: CheckCircle2, blocked: PauseCircle, failed: AlertCircle, cancelled: Circle }
const ICON_TONE: Record<Tone, string> = { neutral: 'text-fg-subtle', info: 'text-fg-muted', accent: 'text-accent', success: 'text-success', warning: 'text-warning', danger: 'text-danger' }

function text(value: unknown): string { return value == null || value === '' ? '-' : String(value) }

/** 步骤时间线：状态、动作、展开后显示执行前校验与 OCR 观测。 */
export function StepTimeline({ session, details }: { session: RunSession; details: Record<string, StepDetail> }) {
  const [open, setOpen] = useState<string | null>(null)
  const [shot, setShot] = useState<string | null>(null)
  return (
    <Card className="min-h-0">
      <CardHeader title="步骤" description={`共 ${session.steps.length} 步`} />
      <ol className="p-2">
        {session.steps.length === 0 ? <li className="px-2 py-6 text-center text-xs text-fg-subtle">没有步骤</li> : null}
        {session.steps.map((step, index) => {
          const detail = details[step.step_id]
          const Icon = ICON[step.status] ?? Circle
          const tone = STEP_STATUS_TONE[step.status] ?? 'neutral'
          const observed = detail?.observed
          const precheck = detail?.precheck
          const screenshot = observed?.screenshot_path ? String(observed.screenshot_path) : null
          return (
            <li key={step.step_id} className="rounded-md transition-colors hover:bg-subtle/60">
              <button type="button" className="flex w-full items-center gap-3 px-2 py-2 text-left" onClick={() => setOpen(open === step.step_id ? null : step.step_id)}>
                <Icon className={cn('h-4 w-4 shrink-0', step.status === 'running' && 'animate-spin', ICON_TONE[tone])} />
                <span className="w-12 shrink-0 text-xs text-fg-subtle">第 {index + 1}/{session.steps.length} 步</span>
                <span className="w-16 shrink-0 text-sm font-medium">{ACTION_LABEL[step.action] ?? step.action}</span>
                <span className="min-w-0 flex-1 truncate text-sm text-fg-muted">{step.step_id}</span>
                <Badge tone={tone}>{STEP_STATUS_LABEL[step.status] ?? step.status}</Badge>
              </button>
              {open === step.step_id ? (
                <div className="space-y-2 px-2 pb-3 pl-9 text-xs text-fg-muted">
                  {precheck ? (
                    <div className="rounded-md border border-border bg-subtle/60 p-2">
                      <div className="mb-1 flex items-center gap-2 font-medium text-fg"><StatusDot tone={detail?.precheckName?.endsWith('passed') ? 'success' : detail?.precheckName?.endsWith('failed') ? 'danger' : 'warning'} />执行前校验</div>
                      <div>方式 {text(precheck.precheck_mode)} · 尝试 {text(precheck.attempt)}/{text(precheck.max_attempts)}{precheck.image_score != null ? ` · 相似度 ${Number(precheck.image_score).toFixed(3)}` : ''}{precheck.image_threshold != null ? `（阈值 ${Number(precheck.image_threshold).toFixed(3)}）` : ''}</div>
                      {precheck.reference_text != null ? <div>参考文字 {text(precheck.reference_text)} · 当前文字 {text(precheck.current_text)}</div> : null}
                      {precheck.detail ? <div className="text-fg-subtle">{text(precheck.detail)}</div> : null}
                    </div>
                  ) : null}
                  {observed ? (
                    <div className="rounded-md border border-border bg-subtle/60 p-2">
                      <div className="mb-1 flex items-center gap-2 font-medium text-fg"><StatusDot tone={observed.matched ? 'success' : 'danger'} />OCR 观测</div>
                      <div>规则 {text(observed.match_mode)} {Array.isArray(observed.expected_text) ? observed.expected_text.join(' | ') : text(observed.expected_text)}</div>
                      <div>实际 {text(observed.actual_text)} · 匹配 {text(observed.matched)} · 置信度 {observed.confidence != null ? Number(observed.confidence).toFixed(3) : '-'} · 尝试 {text(observed.attempts)} · 耗时 {observed.elapsed_seconds != null ? `${Number(observed.elapsed_seconds).toFixed(1)}s` : '-'}</div>
                      {screenshot ? <button type="button" className="mt-1 text-accent hover:underline" onClick={() => setShot(screenshot)}>查看截图</button> : null}
                    </div>
                  ) : null}
                  {detail?.error ? <div className="text-danger">{detail.error}</div> : null}
                  {!precheck && !observed && !detail?.error ? <div>暂无详细信息</div> : null}
                </div>
              ) : null}
            </li>
          )
        })}
      </ol>
      <Dialog open={shot !== null} onOpenChange={(next) => { if (!next) setShot(null) }} title="步骤截图" width="max-w-4xl">
        {shot ? <img className="max-h-[70vh] w-full rounded-md object-contain" src={imageUrl(`/api/runs/${encodeURIComponent(session.session_id)}/screenshot?path=${encodeURIComponent(shot)}`)} alt="步骤截图" /> : null}
      </Dialog>
    </Card>
  )
}
```

`frontend/src/features/monitoring/RunLog.tsx`:
```tsx
import { useEffect, useRef, useState } from 'react'
import { Eraser } from 'lucide-react'
import type { LogEntry } from '../../lib/format'
import { cn } from '../../lib/cn'
import { IconButton } from '../../components/ui/IconButton'
import { Card, CardHeader } from '../../components/ui/Card'

type Filter = 'ALL' | 'INFO' | 'WARN' | 'ERROR'

/** 实时运行日志：按级别过滤、自动滚到底部、START/END 渲染为分隔卡。 */
export function RunLog({ entries, onClear }: { entries: LogEntry[]; onClear: () => void }) {
  const [filter, setFilter] = useState<Filter>('ALL')
  const bodyRef = useRef<HTMLDivElement>(null)
  const stick = useRef(true)
  useEffect(() => { if (stick.current) bodyRef.current?.scrollTo({ top: bodyRef.current.scrollHeight }) }, [entries])
  const visible = filter === 'ALL' ? entries : entries.filter((entry) => entry.level === filter || entry.boundary)
  return (
    <Card className="min-h-0">
      <CardHeader title="运行日志" actions={<>
        <div className="flex items-center gap-0.5 rounded-md bg-subtle p-0.5">
          {(['ALL', 'INFO', 'WARN', 'ERROR'] as Filter[]).map((level) => (
            <button key={level} type="button" onClick={() => setFilter(level)} className={cn('h-6 rounded-[6px] px-2 text-xs text-fg-muted', filter === level && 'bg-surface text-fg shadow-xs')}>{level === 'ALL' ? '全部' : level}</button>
          ))}
        </div>
        <IconButton label="清空日志" size="sm" onClick={onClear}><Eraser className="h-3.5 w-3.5" /></IconButton>
      </>} />
      <div ref={bodyRef} className="h-full overflow-y-auto p-2 font-mono text-xs leading-5" onScroll={(event) => { const el = event.currentTarget; stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24 }}>
        {visible.length === 0 ? <div className="py-6 text-center text-fg-subtle">暂无日志</div> : null}
        {visible.map((entry) => entry.boundary ? (
          <div key={entry.id} className={cn('my-1.5 rounded-md border px-2 py-1', entry.boundary === 'START' ? 'border-accent/30 bg-accent-soft text-accent' : 'border-border bg-subtle text-fg')}>
            <span className="mr-2 font-semibold">{entry.boundary === 'START' ? '▶ START' : '■ END'}</span>{entry.message.replace(/^(START|END \w+) \/ /, '')}
          </div>
        ) : (
          <div key={entry.id} className={cn('flex gap-2 rounded px-1 hover:bg-subtle/60', entry.level === 'ERROR' && 'text-danger', entry.level === 'WARN' && 'text-warning')}>
            <span className="shrink-0 text-fg-subtle">{entry.timestamp}</span>
            <span className="min-w-0 break-words">{entry.message}</span>
          </div>
        ))}
      </div>
    </Card>
  )
}
```

- [ ] **Step 5: 实现 MonitoringPage 并挂路由**

`frontend/src/features/monitoring/MonitoringPage.tsx`:
```tsx
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { api } from '../../lib/api'
import type { WorkflowSummary } from '../../types/api'
import { useRunsStore } from '../../stores/runs'
import { useUiStore } from '../../stores/ui'
import { PageHeader } from '../../components/layout/PageHeader'
import { NewRunCard } from './NewRunCard'
import { SessionList } from './SessionList'
import { SessionHeader } from './SessionHeader'
import { ConfirmCard } from './ConfirmCard'
import { StepTimeline } from './StepTimeline'
import { RunLog } from './RunLog'

export function MonitoringPage() {
  const navigate = useNavigate()
  const params = useParams<{ session: string }>()
  const sessions = useRunsStore((state) => state.sessions)
  const activeSessionId = useRunsStore((state) => state.activeSessionId)
  const setActiveSession = useRunsStore((state) => state.setActiveSession)
  const refreshSessions = useRunsStore((state) => state.refreshSessions)
  const logs = useRunsStore((state) => state.logs)
  const clearLogs = useRunsStore((state) => state.clearLogs)
  const confirmations = useRunsStore((state) => state.confirmations)
  const startedAt = useRunsStore((state) => state.startedAt)
  const endedAt = useRunsStore((state) => state.endedAt)
  const stepDetails = useRunsStore((state) => state.stepDetails)
  const notify = useUiStore((state) => state.notify)
  const [workflows, setWorkflows] = useState<WorkflowSummary[]>([])
  const [stopping, setStopping] = useState(false)

  useEffect(() => {
    api.get<WorkflowSummary[]>('/api/workflows').then(setWorkflows).catch((error) => notify(error instanceof Error ? error.message : String(error), 'danger'))
    void refreshSessions()
  }, [notify, refreshSessions])

  const currentId = params.session ?? activeSessionId ?? sessions[0]?.session_id ?? null
  const session = sessions.find((item) => item.session_id === currentId) ?? null

  const select = useCallback((sessionId: string) => { setActiveSession(sessionId); navigate(`/monitoring/${sessionId}`) }, [navigate, setActiveSession])

  const stop = async () => {
    if (!currentId) return
    setStopping(true)
    try { await api.post(`/api/runs/${encodeURIComponent(currentId)}/stop`, { reason: '用户请求停止' }) } catch (error) { notify(error instanceof Error ? error.message : String(error), 'danger') } finally { setStopping(false) }
  }

  const activeLogs = currentId ? logs[currentId] ?? [] : []
  const details = currentId ? stepDetails[currentId] ?? {} : {}

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader title="运行监控" subtitle="选择工作流开始运行，查看步骤时间线、OCR 观测与实时日志" />
      <div className="grid min-h-0 flex-1 grid-cols-[300px_minmax(0,1fr)_420px] gap-4">
        <div className="flex min-h-0 flex-col gap-4">
          <NewRunCard workflows={workflows} onStart={select} />
          <SessionList sessions={sessions} activeId={currentId} onSelect={select} />
        </div>
        <div className="flex min-h-0 flex-col gap-3 overflow-y-auto pr-1">
          {session ? (
            <>
              <SessionHeader session={session} startedAt={startedAt[session.session_id] ?? null} endedAt={endedAt[session.session_id] ?? null} onStop={() => void stop()} stopping={stopping} />
              <ConfirmCard session={session} pending={confirmations} details={details} />
              <StepTimeline session={session} details={details} />
            </>
          ) : <div className="rounded-lg border border-dashed border-border-strong py-16 text-center text-sm text-fg-muted">选择左侧工作流开始一次运行</div>}
        </div>
        <div className="min-h-0"><RunLog entries={activeLogs} onClear={() => currentId && clearLogs(currentId)} /></div>
      </div>
    </div>
  )
}
```
`App.tsx`：把 `monitoring` 两条路由替换为 `element={<MonitoringPage />}`。

Run: `cd frontend && npm run typecheck && npm test`
Expected: 无类型错误；测试全部 PASS。

- [ ] **Step 6: 提交**

```bash
git add frontend/src
git commit -m "新增运行监控页

- 新建运行卡含设备评估摘要与运行前参数填写
- 会话列表、状态头、人工确认卡片、步骤时间线（执行前校验/OCR 观测/截图）与实时日志
- 运行状态仓库记录步骤明细与结束时间"
```

---

### Task 14: 系统设置页（含关于与更新）、系统状态浮层接入

**Files:**
- Create: `frontend/src/features/settings/SettingsPage.tsx`、`SettingsSection.tsx`、`AboutSection.tsx`
- Modify: `frontend/src/App.tsx`（`/settings/:section`）
- Modify: `frontend/src/components/layout/AppShell.tsx`（挂 `SystemStatusPopover`）
- Test: 手动 + `npm run typecheck`

**Interfaces:**
- Consumes: `GET/PUT /api/settings`、`POST /api/settings/reset`（Task 11）、`POST /api/updates/*`、`POST /api/shell/open-path|import-legacy-workspace`（Task 6）。

- [ ] **Step 1: 实现 SettingsSection（通用分区渲染）**

`frontend/src/features/settings/SettingsSection.tsx`:
```tsx
import type { ReactNode } from 'react'
import { Input, NumberInput, Select } from '../../components/ui/fields'

export interface SettingFieldMeta { key: string; section: string; label: string; kind: string }
export type Values = Record<string, string>

const SECTION_ORDER = ['basic', 'defaults', 'ocr', 'ai', 'platform', 'network', 'about']
export const SECTION_TITLE: Record<string, string> = {
  basic: '基础设置', defaults: '动作与校验默认值', ocr: 'OCR 服务', ai: 'AI 服务', platform: 'SpecLabOS 平台', network: '网络与消息服务', about: '关于与更新',
}

export function orderedSections(): string[] { return SECTION_ORDER }

function Row({ label, children, hint }: { label: ReactNode; children: ReactNode; hint?: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-6 px-4 py-2.5">
      <div className="min-w-0">
        <div className="text-sm text-fg">{label}</div>
        {hint ? <div className="text-xs text-fg-subtle">{hint}</div> : null}
      </div>
      <div className="w-72 shrink-0">{children}</div>
    </div>
  )
}

export function SettingsSection({ id, fields, values, options, onChange, children }: {
  id: string
  fields: SettingFieldMeta[]
  values: Values
  options: Record<string, string[]>
  onChange: (key: string, value: string) => void
  children?: ReactNode
}) {
  const rows = fields.filter((field) => field.section === id)
  const groups = id === 'ai' ? [rows.filter((f) => f.key.includes('_TEXT_')), rows.filter((f) => f.key.includes('_VISION_'))] : [rows]
  const subtitles = id === 'ai' ? ['文字模型（工作流生成）', '多模态模型（AI 辅助接入）'] : ['']
  return (
    <section>
      {groups.map((group, index) => (
        <div key={index} className="mb-4 overflow-hidden rounded-lg border border-border bg-surface">
          <div className="border-b border-border px-4 py-3">
            <div className="text-base font-semibold">{subtitles[index] || SECTION_TITLE[id]}</div>
            {id === 'defaults' ? <div className="mt-0.5 text-xs text-fg-muted">动作等待与 OCR 参数用于新建工作流步骤；执行前图像相似度在新建或重新保存锚点配置时应用。</div> : null}
          </div>
          <div className="divide-y divide-border">
            {children && index === 0 ? children : null}
            {group.map((field) => (
              <Row key={field.key} label={field.label}>
                {field.kind === 'select' ? (
                  <Select value={values[field.key] ?? ''} onChange={(event) => onChange(field.key, event.target.value)}>
                    {[...new Set([...(options[field.key] ?? []), values[field.key] ?? ''])].filter(Boolean).map((option) => <option key={option} value={option}>{option}</option>)}
                  </Select>
                ) : field.kind === 'number' ? (
                  <NumberInput value={values[field.key] ?? ''} step="any" onChange={(event) => onChange(field.key, event.target.value)} />
                ) : field.kind === 'switch' ? (
                  <Select value={values[field.key] === 'true' ? 'true' : 'false'} onChange={(event) => onChange(field.key, event.target.value)}>
                    <option value="false">关闭</option><option value="true">开启</option>
                  </Select>
                ) : (
                  <Input type={field.kind === 'password' ? 'password' : 'text'} value={values[field.key] ?? ''} onChange={(event) => onChange(field.key, event.target.value)} autoComplete="off" />
                )}
              </Row>
            ))}
          </div>
        </div>
      ))}
    </section>
  )
}
```

- [ ] **Step 2: 实现 AboutSection**

`frontend/src/features/settings/AboutSection.tsx`:
```tsx
import { useState } from 'react'
import { Download, ExternalLink, FolderOpen, History, RefreshCw } from 'lucide-react'
import { api } from '../../lib/api'
import { useAppStore } from '../../stores/app'
import { useUiStore } from '../../stores/ui'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/Dialog'

interface UpdateCheck { current: string; latest: { version: string; name: string; download_url: string; size: number } | null; up_to_date: boolean; can_apply: boolean; message: string }

export function AboutSection({ envFileDir }: { envFileDir: string }) {
  const bootstrap = useAppStore((state) => state.bootstrap)
  const notify = useUiStore((state) => state.notify)
  const [checking, setChecking] = useState(false)
  const [result, setResult] = useState<UpdateCheck | null>(null)
  const [downloading, setDownloading] = useState(false)
  const [confirmImport, setConfirmImport] = useState(false)

  const check = async () => {
    setChecking(true)
    try { setResult(await api.post<UpdateCheck>('/api/updates/check')) } catch (error) { notify(error instanceof Error ? error.message : String(error), 'danger') } finally { setChecking(false) }
  }
  const autoUpdate = async () => {
    if (!result?.latest) return
    setDownloading(true)
    try {
      const downloaded = await api.post<{ ok: boolean; path: string }>('/api/updates/download', { version: result.latest.version })
      await api.post('/api/updates/install', { path: downloaded.path })
    } catch (error) { notify(error instanceof Error ? error.message : String(error), 'danger') } finally { setDownloading(false) }
  }
  const openPath = async (path: string) => {
    try { await api.post('/api/shell/open-path', { path }) } catch (error) { notify(error instanceof Error ? error.message : String(error), 'warning') }
  }
  const importLegacy = async () => {
    setConfirmImport(false)
    try {
      const report = await api.post<{ imported_anchors: number; imported_workflows: number; imported_templates: number; skipped: string[] }>('/api/shell/import-legacy-workspace', {})
      notify(`已导入锚点 ${report.imported_anchors}、工作流 ${report.imported_workflows}、模板 ${report.imported_templates}，跳过 ${report.skipped.length} 个文件`, 'success')
    } catch (error) { notify(error instanceof Error ? error.message : String(error), 'danger') }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-4 rounded-lg border border-border bg-surface p-4">
        <div className="flex h-14 w-14 items-center justify-center rounded-lg bg-fg text-lg font-bold text-white">SA</div>
        <div className="min-w-0 flex-1">
          <div className="text-lg font-semibold">{bootstrap?.app_name ?? 'SmartAccess'}</div>
          <div className="text-sm text-fg-muted">实验室桌面执行端</div>
        </div>
        <div className="text-right text-sm text-fg-muted">
          <div className="text-base font-semibold text-fg">{bootstrap?.version_display ?? 'v-'}</div>
          <div className="text-xs">{bootstrap?.release_channel} · {bootstrap?.release_date}</div>
        </div>
      </div>

      <div className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-surface">
        <div className="flex items-center justify-between gap-4 px-4 py-3">
          <div><div className="text-sm text-fg">检查更新</div>{result ? <div className="text-xs text-fg-muted">{result.message}</div> : null}</div>
          <div className="flex shrink-0 gap-2">
            {result && !result.up_to_date && result.latest ? (
              <>
                {result.can_apply ? <Button variant="primary" size="sm" disabled={downloading} onClick={() => void autoUpdate()}><Download className="h-3.5 w-3.5" />{downloading ? '下载中' : '自动更新'}</Button> : null}
                <Button size="sm" onClick={() => void openPath(result.latest!.download_url)}><ExternalLink className="h-3.5 w-3.5" />手动下载</Button>
              </>
            ) : null}
            <Button size="sm" disabled={checking} onClick={() => void check()}><RefreshCw className={checking ? 'h-3.5 w-3.5 animate-spin' : 'h-3.5 w-3.5'} />{checking ? '检查中' : '检查更新'}</Button>
          </div>
        </div>
        <div className="flex items-center justify-between gap-4 px-4 py-3">
          <div><div className="text-sm text-fg">打开配置目录</div><div className="text-xs text-fg-muted">{envFileDir}</div></div>
          <Button size="sm" onClick={() => void openPath(envFileDir)}><FolderOpen className="h-3.5 w-3.5" />打开</Button>
        </div>
        <div className="flex items-center justify-between gap-4 px-4 py-3">
          <div><div className="text-sm text-fg">导入旧工作区</div><div className="text-xs text-fg-muted">从程序目录下的 workspace 导入可兼容的锚点、工作流与模板</div></div>
          <Button size="sm" onClick={() => setConfirmImport(true)}><History className="h-3.5 w-3.5" />导入</Button>
        </div>
      </div>
      <ConfirmDialog open={confirmImport} onOpenChange={setConfirmImport} title="导入旧工作区" message="将扫描旧 workspace 目录并导入可兼容的数据，已存在的文件会跳过。继续？" confirmLabel="开始导入" onConfirm={() => void importLegacy()} />
    </div>
  )
}
```

- [ ] **Step 3: 实现 SettingsPage（二级侧栏 + 搜索 + 保存栏）**

`frontend/src/features/settings/SettingsPage.tsx`:
```tsx
import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { ArrowLeft, Search } from 'lucide-react'
import { api } from '../../lib/api'
import { cn } from '../../lib/cn'
import { useAppStore } from '../../stores/app'
import { useUiStore } from '../../stores/ui'
import { Button } from '../../components/ui/Button'
import { Input } from '../../components/ui/fields'
import { AboutSection } from './AboutSection'
import { SECTION_TITLE, SettingsSection, orderedSections, type SettingFieldMeta, type Values } from './SettingsSection'

interface SettingsResponse { values: Values; options: Record<string, string[]>; fields: Record<string, SettingFieldMeta>; editable_keys: string[]; restart_required_keys: string[]; hot_apply_keys: string[]; env_file: string; env_file_exists: boolean; workspace_dir: string; user_settings_path: string }

const HOT_KEYS = ['SMARTACCESS_DEFAULT_ACTION_WAIT_SECONDS', 'SMARTACCESS_DEFAULT_OCR_TIMEOUT_SECONDS', 'SMARTACCESS_DEFAULT_OCR_POLL_INTERVAL_SECONDS', 'SMARTACCESS_DEFAULT_PRECHECK_IMAGE_THRESHOLD']

export function SettingsPage() {
  const navigate = useNavigate()
  const params = useParams<{ section: string }>()
  const section = params.section ?? 'basic'
  const notify = useUiStore((state) => state.notify)
  const loadBootstrap = useAppStore((state) => state.loadBootstrap)
  const [data, setData] = useState<SettingsResponse | null>(null)
  const [values, setValues] = useState<Values>({})
  const [workspaceDir, setWorkspaceDir] = useState('')
  const [query, setQuery] = useState('')
  const [pending, setPending] = useState(false)

  useEffect(() => {
    api.get<SettingsResponse>('/api/settings').then((response) => { setData(response); setValues(response.values); setWorkspaceDir(response.workspace_dir) }).catch((error) => notify(error instanceof Error ? error.message : String(error), 'danger'))
  }, [notify])

  const fieldList = useMemo<SettingFieldMeta[]>(() => Object.entries(data?.fields ?? {}).map(([key, meta]) => ({ key, ...meta })), [data])
  const filtered = useMemo(() => query.trim() ? fieldList.filter((field) => field.label.includes(query.trim()) || field.key.toLowerCase().includes(query.trim().toLowerCase())) : fieldList, [fieldList, query])
  const dirty = useMemo(() => JSON.stringify(values) !== JSON.stringify(data?.values ?? {}) || workspaceDir !== (data?.workspace_dir ?? ''), [values, workspaceDir, data])

  const save = async () => {
    setPending(true)
    try {
      const overrides = Object.fromEntries((data?.editable_keys ?? []).map((key) => [key, values[key] ?? '']))
      const result = await api.put<{ ok: boolean; path: string; restart_required: boolean }>('/api/settings', { overrides, workspace_dir: workspaceDir })
      notify(`配置已保存：${result.path}。动作与校验默认值已立即生效，其余设置重启软件后生效。`, 'success', { label: '确定', onClick: () => undefined })
      const fresh = await api.get<SettingsResponse>('/api/settings')
      setData(fresh); setValues(fresh.values); setWorkspaceDir(fresh.workspace_dir)
      void loadBootstrap()
    } catch (error) { notify(error instanceof Error ? error.message : String(error), 'danger') } finally { setPending(false) }
  }
  const reset = async () => {
    try { await api.post('/api/settings/reset'); const fresh = await api.get<SettingsResponse>('/api/settings'); setData(fresh); setValues(fresh.values); setWorkspaceDir(fresh.workspace_dir); notify('已清除用户配置，恢复为 .env 默认值', 'success') } catch (error) { notify(error instanceof Error ? error.message : String(error), 'danger') }
  }

  const sections = orderedSections().filter((id) => id !== 'about' || !query.trim())
  const envFileDir = (data?.env_file ?? '').replace(/[\\/][^\\/]*$/, '')

  return (
    <div className="flex h-full min-h-0 -m-5">
      <aside className="flex w-[240px] shrink-0 flex-col border-r border-border bg-bg p-3">
        <button type="button" onClick={() => navigate('/devices')} className="mb-3 flex h-8 items-center gap-2 rounded-md px-2 text-sm text-fg-muted hover:bg-subtle hover:text-fg"><ArrowLeft className="h-4 w-4" />返回应用</button>
        <div className="relative mb-3">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-fg-subtle" />
          <Input className="h-8 rounded-full pl-8" placeholder="搜索设置…" value={query} onChange={(event) => setQuery(event.target.value)} />
        </div>
        <nav className="flex-1 space-y-0.5">
          {sections.map((id) => (
            <button key={id} type="button" onClick={() => navigate(`/settings/${id}`)} className={cn('flex h-8 w-full items-center rounded-md px-2.5 text-left text-sm text-fg-muted hover:bg-subtle hover:text-fg', section === id && !query.trim() && 'bg-subtle font-medium text-fg')}>{SECTION_TITLE[id]}</button>
          ))}
        </nav>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex-1 overflow-y-auto p-5">
          {query.trim() ? (
            <div className="space-y-4">
              {orderedSections().map((id) => filtered.some((field) => field.section === id) ? (
                <div key={id}>
                  <div className="mb-2 text-base font-semibold">{SECTION_TITLE[id]}</div>
                  <SettingsSection id={id} fields={filtered} values={values} options={data?.options ?? {}} onChange={(key, value) => setValues((prev) => ({ ...prev, [key]: value }))} />
                </div>
              ) : null)}
              {filtered.length === 0 ? <div className="py-10 text-center text-sm text-fg-subtle">没有匹配的设置项</div> : null}
            </div>
          ) : section === 'about' ? (
            <AboutSection envFileDir={envFileDir} />
          ) : (
            <>
              <div className="mb-4 text-xl font-semibold">{SECTION_TITLE[section] ?? '系统设置'}</div>
              <SettingsSection id={section} fields={fieldList} values={values} options={data?.options ?? {}} onChange={(key, value) => setValues((prev) => ({ ...prev, [key]: value }))}>
                {section === 'basic' ? (
                  <div className="flex items-center justify-between gap-6 px-4 py-2.5">
                    <div><div className="text-sm text-fg">工作区</div><div className="text-xs text-fg-subtle">锚点、工作流、模板与运行产物的存放目录</div></div>
                    <div className="flex w-72 shrink-0 gap-2">
                      <Input value={workspaceDir} onChange={(event) => setWorkspaceDir(event.target.value)} />
                      <Button size="sm" onClick={() => void api.post<{ path: string | null }>('/api/shell/pick-path', { kind: 'dir', title: '选择工作区目录' }).then((result) => result.path && setWorkspaceDir(result.path)).catch((error) => notify(error instanceof Error ? error.message : String(error), 'warning'))}>选择目录</Button>
                    </div>
                  </div>
                ) : null}
              </SettingsSection>
            </>
          )}
        </div>
        {section !== 'about' && !query.trim() ? (
          <div className="flex items-center justify-between gap-3 border-t border-border bg-surface px-5 py-3">
            <div className="text-xs text-fg-muted">{data?.user_settings_path ?? ''}{dirty ? ' · 有未保存的修改' : ''}</div>
            <div className="flex gap-2">
              <Button variant="default" onClick={() => void reset()}>恢复 .env 默认</Button>
              <Button variant="primary" disabled={!dirty || pending} onClick={() => void save()}>{pending ? '保存中' : '保存'}</Button>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  )
}
```

- [ ] **Step 4: 挂路由与系统状态浮层**

`App.tsx` 的 `settings/*` 改为 `element={<SettingsPage />}`。`AppShell.tsx`：`<main className="relative flex min-w-0 flex-1 flex-col overflow-hidden">`，并在 `<FirstRunBanner />` 之前加入 `<div className="absolute right-4 top-3 z-30"><SystemStatusPopover /></div>`；import `SystemStatusPopover`。

Run: `cd frontend && npm run typecheck && npm run build`
Expected: 通过。

- [ ] **Step 5: 提交**

```bash
git add frontend/src
git commit -m "新增系统设置页与系统状态浮层

- 二级侧栏、搜索过滤、按分区渲染 39 个设置项与工作区目录选择
- 关于与更新：版本信息、检查/自动更新/手动下载、打开配置目录、导入旧工作区
- 顶栏 ⓘ 浮层显示工作区与各提供方状态"
```

---

### Task 15: 开发模式 CLI、文档、切换开关说明与全量回归

**Files:**
- Modify: `src/smartaccess/__main__.py`（`serve` 子命令：浏览器开发模式）
- Modify: `pyproject.toml`（`[project.scripts]` 增加 `smartaccess-web-dev`）
- Modify: `README.md`（开发方式与 `SMARTACCESS_UI` 说明）、`docs/CHANGELOG.zh-CN.md`（未发布条目）
- Test: `tests/api/test_dev_cli.py`

- [ ] **Step 1: 写 serve 子命令测试**

`tests/api/test_dev_cli.py`:
```python
"""python -m smartaccess serve 子命令测试。"""

from __future__ import annotations

from pathlib import Path

from smartaccess.__main__ import build_dev_app


def test_build_dev_app_skips_token_and_uses_browser_shell(tmp_path: Path) -> None:
    app = build_dev_app(static_dir=tmp_path, trusted_hosts=("127.0.0.1", "localhost"))
    assert app.state.dev is True
    assert app.state.shell.host == "browser"
    assert app.state.facade is not None
    assert app.state.broker is not None
```

- [ ] **Step 2: 实现 serve 子命令**

`src/smartaccess/__main__.py` 改为：
```python
"""支持 `python -m smartaccess` 启动桌面应用，`python -m smartaccess serve` 启动浏览器开发模式 API。"""

from __future__ import annotations

import argparse
from pathlib import Path

from smartaccess.bootstrap import build_runtime_facade, run_desktop
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.logging import configure_logging

DEV_PORT = 7001


def build_dev_app(*, static_dir: Path | None = None, trusted_hosts: tuple[str, ...] = ("127.0.0.1", "localhost")):
    """构建浏览器开发模式使用的 API 应用（跳过令牌、不依赖 Qt）。

    Args:
        static_dir: 前端静态目录；为空时自动解析。
        trusted_hosts: 允许的 Host 头。

    Returns:
        FastAPI 应用。
    """

    from smartaccess.runtime.api import create_app
    from smartaccess.runtime.api.deps import attach_runtime
    from smartaccess.runtime.api.shell_bridge import BrowserShellBridge
    from smartaccess.runtime.confirmation import ConfirmationBroker

    settings = AppSettings.from_env()
    configure_logging(settings)
    facade = build_runtime_facade(settings)
    app = create_app(token="dev", dev=True, static_dir=static_dir, trusted_hosts=trusted_hosts, subscribe=facade.subscribe)
    attach_runtime(app, settings=settings, facade=facade, broker=ConfirmationBroker(), shell=BrowserShellBridge())
    return app


def serve(*, port: int = DEV_PORT) -> int:
    """在当前进程运行 API 服务供前端开发调试。

    Args:
        port: 监听端口。

    Returns:
        进程退出码。
    """

    import uvicorn

    app = build_dev_app()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
    return 0


def main(argv: list[str] | None = None) -> int:
    """加载配置并启动桌面应用或浏览器开发模式。"""

    parser = argparse.ArgumentParser(prog="smartaccess")
    sub = parser.add_subparsers(dest="command")
    serve_parser = sub.add_parser("serve", help="只启动本地 API（浏览器开发模式）")
    serve_parser.add_argument("--port", type=int, default=DEV_PORT)
    args = parser.parse_args(argv)
    if args.command == "serve":
        return serve(port=args.port)

    settings = AppSettings.from_env()
    logger = configure_logging(settings)
    logger.info("通过 python -m smartaccess 启动")
    logger.info("SmartAccess 执行端 ID: %s", settings.device_id or "未配置")
    return run_desktop(settings)


if __name__ == "__main__":
    raise SystemExit(main())
```
`pyproject.toml` 的 `[project.scripts]` 追加 `smartaccess-web-dev = "smartaccess.__main__:serve"`。`tests/api/test_dev_cli.py` 需要工作区隔离：`build_dev_app` 用 `AppSettings.from_env()` 会读仓库 `.env`；测试里用 `monkeypatch.setenv("SMARTACCESS_WORKSPACE_DIR", str(tmp_path))` 包裹调用：
```python
def test_build_dev_app_skips_token_and_uses_browser_shell(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SMARTACCESS_WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setenv("SPECLABOS_BASE_URL", "")
    app = build_dev_app(static_dir=tmp_path, trusted_hosts=("127.0.0.1", "localhost"))
    ...
```
Run: `.venv\Scripts\python.exe -m pytest tests/api/test_dev_cli.py -v`
Expected: PASS。

- [ ] **Step 3: 文档更新**

`README.md` 在「环境配置」之后增加小节：
```markdown
### 前端开发模式（Web 界面）

新版 Web 界面源码在 `frontend/`，开发时不需要启动 Qt：

```powershell
# 终端 1：只启动本地 API（127.0.0.1:7001，跳过令牌校验）
.\.venv\Scripts\python.exe -m smartaccess serve --port 7001   # 等价：smartaccess-web-dev

# 终端 2：Vite 开发服务器（1420 端口，/api 与 /api/ws 代理到 7001）
cd frontend
npm install
npm run dev
```

浏览器打开 http://127.0.0.1:1420 即是完整界面，修改即时热更新。构建产物由 `npm run build` 生成到 `frontend/dist/`。

桌面端通过环境变量切换新旧界面：`SMARTACCESS_UI=web` 使用 Web 界面（需先执行 `npm run build`），默认 `qt` 仍为原 PyQt 界面。
```
`docs/CHANGELOG.zh-CN.md` 顶部「未发布」追加：
```markdown
- 新增 Web 界面（React + TypeScript + Tailwind，`frontend/`）：运行监控、系统设置（含检查更新）两页率先可用，其余页面随后续阶段接入；`SMARTACCESS_UI=web` 启用，默认仍为 PyQt 界面。
- 新增本地 HTTP/WebSocket API 层（`runtime/api/`）与人工确认中枢，前端只依赖该层；浏览器开发模式 `python -m smartaccess serve`。
- 截图接口返回结构化结果（`CaptureOutcome`），不再依赖模块级全局状态。
```

- [ ] **Step 4: 全量回归**

Run:
```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
cd frontend; npm run typecheck; npm test; npm run build; cd ..
```
Expected: pytest 全绿（含旧 desktop 冒烟测试）；前端类型检查、单测、构建全部通过。

- [ ] **Step 5: 浏览器冒烟（浏览器开发模式）**

Run（两个终端）:
```powershell
.\.venv\Scripts\python.exe -m smartaccess serve --port 7001
cd frontend; npm run dev
```
用 playwright-cli 打开 `http://127.0.0.1:1420`，依次检查：侧栏 7 个入口可切换、`/monitoring` 显示新建运行卡与会话列表、`/settings/about` 点击「检查更新」出现结果文案、`/settings/basic` 修改设备 ID 后「保存」出现成功通知。截图留存在 `tmp-debug/web-ui-phase1-*.png` 供验收。
Expected: 页面无控制台报错；截图与设计一致。

- [ ] **Step 6: 提交**

```bash
git add src/smartaccess/__main__.py pyproject.toml README.md docs/CHANGELOG.zh-CN.md tests/api/test_dev_cli.py
git commit -m "新增浏览器开发模式入口并更新文档

- python -m smartaccess serve 只启动本地 API，供前端热更新开发
- README 补充前端开发方式与 SMARTACCESS_UI 切换说明
- CHANGELOG 记录 Web 界面与本地 API 层"
```

---

## 自审记录

- spec 覆盖：Phase 0（Task 1、7）与 Phase 1（Task 2–6、8–15）全部有对应任务；Phase 2–4 另出计划。
- 类型一致性：`CaptureOutcome`、`PendingConfirmation.to_dict()`、`session_to_dict`、`instrument_detail`、`attach_runtime`、`resolve_ui_mode` 在各任务中的签名一致；broker 监听器在 Task 10 改为三参数并回写 Task 3 测试。
- Review Focus 对应：1 → Task 4 `test_api_requires_token`；2 → Task 5 `test_ws_rejects_wrong_token`；3 → Task 4 `test_facade_routes_return_503_before_runtime_ready`；4 → Task 3 `test_resolve_all_unblocks_every_waiter` + Task 7 `_confirm_quit` 调用 `resolve_all`；5 → Task 8 `test_capture_reports_provider_error`。
