"""共享可折叠分区与空状态动作。"""

from __future__ import annotations

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication, QLabel

from smartaccess.desktop.widgets.collapsible_section import CollapsibleSection
from smartaccess.desktop.widgets.empty_state import EmptyState

_APP: QApplication | None = None


def _app() -> QApplication:
    global _APP
    _APP = QApplication.instance() or _APP or QApplication([])
    return _APP


def test_collapsible_section_toggles_content_and_title() -> None:
    _app()
    content = QLabel("hello")
    section = CollapsibleSection("更多元数据", content, expanded=False)

    assert section.is_expanded() is False
    assert section._content.isHidden() is True
    section.set_expanded(True)
    assert section.is_expanded() is True
    assert section._content.isHidden() is False
    section.set_title("新标题")
    assert section._header.text() == "新标题"


def test_empty_state_action_invokes_callback() -> None:
    _app()
    empty = EmptyState("空", "提示")
    calls: list[int] = []
    empty.set_action("刷新", lambda: calls.append(1), primary=False)

    assert empty._action.isHidden() is False
    assert empty._action.objectName() == "Secondary"
    empty._action.click()
    assert calls == [1]
    empty.clear_action()
    assert empty._action.isHidden() is True
