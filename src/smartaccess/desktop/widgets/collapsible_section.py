"""可折叠分区：标题行 + 按需展开的内容区。

用于把次要信息（原始元数据、运行上下文、MCP 调用记录、可选输入）收进默认收起的区域，
让首屏只保留当前任务所需的信息。
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QToolButton, QVBoxLayout, QWidget


class CollapsibleSection(QFrame):
    """带折叠标题的容器；标题可点击切换内容可见性。"""

    toggled = pyqtSignal(bool)

    def __init__(
        self,
        title: str,
        content: QWidget | None = None,
        parent: QWidget | None = None,
        *,
        expanded: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("CollapsibleSection")
        self._expanded = expanded
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._header = QToolButton(self)
        self._header.setObjectName("CollapsibleHeader")
        self._header.setText(title)
        self._header.setCheckable(True)
        self._header.setChecked(expanded)
        self._header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._header.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self._header.toggled.connect(self._on_toggled)
        root.addWidget(self._header)

        self._content = QWidget(self)
        self._content.setObjectName("CollapsibleContent")
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(2, 4, 2, 4)
        self._content_layout.setSpacing(6)
        self._content.setVisible(expanded)
        root.addWidget(self._content)
        if content is not None:
            self.set_content(content)

    def set_content(self, content: QWidget) -> None:
        """替换内容区控件。"""

        while self._content_layout.count():
            item = self._content_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._content_layout.addWidget(content)

    def content_layout(self) -> QVBoxLayout:
        """返回内容区布局，便于调用方直接添加控件。"""

        return self._content_layout

    def set_expanded(self, expanded: bool) -> None:
        """展开或收起分区。"""

        self._header.setChecked(expanded)

    def is_expanded(self) -> bool:
        """返回当前是否展开。"""

        return self._header.isChecked()

    def set_title(self, title: str) -> None:
        """更新标题文案。"""

        self._header.setText(title)

    def _on_toggled(self, expanded: bool) -> None:
        self._expanded = expanded
        self._header.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self._content.setVisible(expanded)
        self.toggled.emit(expanded)
