"""原生弹窗与悬浮条测试：回车/Esc 走向、网页化样式与阻塞态切换。"""

from __future__ import annotations

import pytest
from PyQt6.QtWidgets import QApplication

from smartaccess.desktop import native_dialogs
from smartaccess.desktop.shell.run_banner import RunBanner


@pytest.fixture(scope="module")
def app() -> QApplication:
    return QApplication.instance() or QApplication(["pytest"])


def _dialog(app: QApplication, **overrides) -> native_dialogs.TokenDialog:
    kwargs = {
        "title": "标题",
        "message": "正文",
        "buttons": [("取消", "default"), ("确定", "primary")],
        "default_index": 1,
        "cancel_index": 0,
    }
    kwargs.update(overrides)
    return native_dialogs.TokenDialog(None, **kwargs)


def test_enter_triggers_default_and_escape_triggers_cancel(app: QApplication) -> None:
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QKeyEvent

    dialog = _dialog(app)
    dialog.show()
    enter = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    dialog.keyPressEvent(enter)
    assert dialog.clicked_index == 1
    assert dialog.result() == native_dialogs.TokenDialog.DialogCode.Accepted

    again = _dialog(app)
    again.show()
    esc = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    again.keyPressEvent(esc)
    assert again.clicked_index == 0


def test_confirm_defaults_to_keep_blocked(app: QApplication, monkeypatch) -> None:
    seen: list[native_dialogs.TokenDialog] = []
    monkeypatch.setattr(
        native_dialogs.TokenDialog,
        "run",
        lambda self: (seen.append(self), self._cancel_index)[1],
    )
    # 直接关闭（未点按钮）时走取消 = 保持阻塞
    assert native_dialogs.ask_confirmation(None, "请确认") is False
    assert seen[0]._cancel_index == 0
    assert seen[0]._default_index == 1


def test_quit_lists_interrupted_items(app: QApplication, monkeypatch) -> None:
    messages: list[str] = []

    def _fake_init(self, parent, **kw) -> None:
        messages.append(kw["message"])

    monkeypatch.setattr(native_dialogs.TokenDialog, "__init__", _fake_init)
    monkeypatch.setattr(native_dialogs.TokenDialog, "run", lambda self: 1)
    assert native_dialogs.confirm_quit(None, ["工作流 A 正在运行", "数据采集正在运行"]) is True
    assert "· 工作流 A 正在运行" in messages[0]
    assert "· 数据采集正在运行" in messages[0]


def test_run_banner_switches_tone_when_blocked(app: QApplication) -> None:
    banner = RunBanner()
    banner.set_running("s1", "wf", "第 1/3 步 单击")
    assert banner.is_blocked() is False
    assert banner.property("blocked") is False
    assert banner._label.text() == "正在执行自动化 · wf"  # noqa: SLF001
    assert banner._detail.text() == "第 1/3 步 单击"  # noqa: SLF001

    banner.set_blocked("s1", "请确认")
    assert banner.is_blocked() is True
    assert banner.property("blocked") is True
    assert banner._label.text() == "等待人工确认 · wf"  # noqa: SLF001
    assert "#dc2626" in banner.styleSheet()

    banner.clear_blocked("s1")
    assert banner.is_blocked() is False
    assert "#dc2626" not in banner.styleSheet()

    banner.set_running("s2", "wf2", "")
    assert banner._label.text() == "正在执行自动化 · 2 个运行"  # noqa: SLF001
    banner.remove("s1")
    banner.remove("s2")
    assert banner.session_ids() == set()
    assert banner.isVisible() is False
