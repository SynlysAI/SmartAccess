"""带行高亮的只读 Diff 视图。"""

from __future__ import annotations

import html

from PyQt6.QtGui import QFont, QTextCursor
from PyQt6.QtWidgets import QTextBrowser

from smartaccess.desktop.shell.theme import SURFACE


class DiffView(QTextBrowser):
    """把 unified diff 渲染为可读的彩色文本。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("EvoDiffView")
        self.setReadOnly(True)
        self.setOpenLinks(False)
        self.setLineWrapMode(QTextBrowser.LineWrapMode.NoWrap)
        self.setFont(QFont("JetBrains Mono", 10))

    def set_diff(self, text: str, meta: str = "") -> None:
        lines = text.splitlines()
        if not lines:
            self.setHtml(
                '<div style="color:#7A8798;font-size:12px;">没有可显示的差异。</div>'
            )
            return
        parts = [
            (
                '<div style="font-family:\'JetBrains Mono\',\'Cascadia Mono\',Consolas,Menlo,monospace;'
                'font-size:11px;line-height:1.45;white-space:pre;">'
            )
        ]
        if meta:
            parts.append(
                f'<div style="color:#7A8798;background:#F8FAFC;padding:2px 4px;">{html.escape(meta)}</div>'
            )
        for line in lines:
            escaped = html.escape(line).replace(" ", "&nbsp;")
            if line.startswith(("+++", "---")):
                color, background = "#4B5B73", "#F8FAFC"
            elif line.startswith("@@"):
                color, background = "#1E40AF", "#EFF6FF"
            elif line.startswith("+"):
                color, background = "#065F46", "#ECFDF5"
            elif line.startswith("-"):
                color, background = "#991B1B", "#FFF1F2"
            else:
                color, background = "#111827", SURFACE
            parts.append(
                f'<div style="color:{color};background:{background};padding:0px 4px;">{escaped}</div>'
            )
        parts.append("</div>")
        self.setHtml("".join(parts))
        self.moveCursor(QTextCursor.MoveOperation.Start)
