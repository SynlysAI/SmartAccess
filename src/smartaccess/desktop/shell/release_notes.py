"""Offline release history for the desktop version button."""

from __future__ import annotations

import re
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QListWidget, QPushButton, QTextBrowser, QVBoxLayout, QWidget,
)

from smartaccess import APP_NAME, RELEASE_CHANNEL, __version__
from smartaccess.desktop.shell.updater import GITHUB_REPO


def _read_history() -> list[tuple[str, str, str]]:
    source = Path(__file__).resolve()
    for path in (
        source.parents[2] / "CHANGELOG.zh-CN.md",
        source.parents[4] / "docs" / "CHANGELOG.zh-CN.md",
    ):
        try:
            markdown = path.read_text(encoding="utf-8")
            break
        except OSError:
            continue
    else:
        return []
    versions = []
    for section in re.split(r"^## ", markdown, flags=re.MULTILINE)[1:]:
        heading, _, body = section.partition("\n")
        match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\s+(v\d+(?:\.\d+)+(?:-beta\.\d+)?)", heading.strip())
        if match:
            versions.append((match[2], match[1], body.strip()))
    return versions


class ReleaseNotesDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} 版本与更新")
        self.resize(670, 420)
        layout = QVBoxLayout(self)
        title = QLabel("版本与更新")
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        current = f"v{__version__.replace('b', '-beta.')}"
        installed = QLabel(f"当前版本  {current} · {RELEASE_CHANNEL}")
        installed.setObjectName("PageHint")
        layout.addWidget(installed)

        content = QHBoxLayout()
        layout.addLayout(content, 1)
        versions = QListWidget()
        versions.setObjectName("ReleaseHistory")
        versions.setAccessibleName("历史版本")
        versions.setFixedWidth(124)
        content.addWidget(versions)
        notes = QTextBrowser()
        notes.setObjectName("ReleaseNotes")
        notes.setOpenLinks(False)
        content.addWidget(notes, 1)

        history = _read_history()
        versions.addItems([version for version, _, _ in history])

        def show_version(row: int) -> None:
            if row < 0:
                return
            version, date, body = history[row]
            notes.setMarkdown(f"## {version}\n\n{date}\n\n{body}")

        versions.currentRowChanged.connect(show_version)
        if history:
            versions.setCurrentRow(next((i for i, (v, _, _) in enumerate(history) if v == current), 0))
        else:
            versions.hide()
            notes.setPlainText("此安装包未包含离线更新说明。联网后可查看 GitHub 版本历史。")

        buttons = QHBoxLayout()
        github = QPushButton("查看 GitHub 发布记录")
        github.setObjectName("Secondary")
        github.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(f"https://github.com/{GITHUB_REPO}/releases")))
        buttons.addWidget(github)
        buttons.addStretch()
        close = QPushButton("关闭")
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
