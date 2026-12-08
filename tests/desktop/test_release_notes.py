"""Check offline version history and release note transport."""

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication, QListWidget, QTextBrowser

from smartaccess.desktop.shell import release_notes, updater
from smartaccess.desktop.shell.release_notes import ReleaseNotesDialog


def test_version_dialog_shows_local_release_history(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(release_notes, "__version__", "1.3.1")
    dialog = ReleaseNotesDialog()
    history = dialog.findChild(QListWidget, "ReleaseHistory")
    notes = dialog.findChild(QTextBrowser, "ReleaseNotes")
    assert history.currentItem().text() == "v1.3.1"
    assert "采集人" in notes.toPlainText()
    history.setCurrentRow(next(i for i in range(history.count()) if history.item(i).text() == "v1.2.2"))
    assert "自动更新" in notes.toPlainText()
    dialog.close()


def test_latest_release_carries_notes(monkeypatch):
    monkeypatch.setattr(updater, "_get_json", lambda *_args, **_kwargs: {
        "tag_name": "v2.0.0",
        "body": "修复设备接入提示",
        "assets": [{
            "name": "SmartAccess-v2.0.0.zip",
            "browser_download_url": "https://example.com/SmartAccess-v2.0.0.zip",
            "size": 1,
        }],
    })
    release = updater.fetch_latest_release()
    assert release.version == "2.0.0"
    assert release.notes == "修复设备接入提示"
