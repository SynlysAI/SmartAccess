"""原生壳桥接端点测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient


class FakeShell:
    """记录调用的假原生壳。"""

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


def test_capabilities(auth: TestClient) -> None:
    data = auth.get("/api/shell/capabilities").json()
    assert data["host"] == "browser"
    assert data["tray_available"] is False
    assert data["can_pick_path"] is False
    assert "can_apply_update" in data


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


def test_open_path(app, auth: TestClient) -> None:
    fake = FakeShell()
    app.state.shell = fake
    assert auth.post("/api/shell/open-path", json={"path": "C:/x"}).json() == {"ok": True}
    assert fake.calls == [("open", "C:/x")]


def test_import_legacy_workspace_reports_counts(auth: TestClient, tmp_path) -> None:
    (tmp_path / "legacy" / "anchors").mkdir(parents=True)
    response = auth.post(
        "/api/shell/import-legacy-workspace",
        json={"legacy_workspace": str(tmp_path / "legacy")},
    )
    assert response.status_code == 200
    body = response.json()
    assert {"imported_anchors", "imported_workflows", "imported_templates", "skipped"} <= set(body)


def test_import_legacy_workspace_empty_path_uses_default(auth: TestClient, monkeypatch, tmp_path) -> None:
    """路径留空时自动定位：源码运行指向仓库下的 workspace。"""
    from smartaccess.shared.config import paths

    (tmp_path / "workspace" / "anchors").mkdir(parents=True)
    monkeypatch.setattr(paths, "is_packaged", lambda: False)
    monkeypatch.setattr(paths, "project_root", lambda: tmp_path)
    response = auth.post("/api/shell/import-legacy-workspace", json={})
    assert response.status_code == 200, response.text


def test_import_legacy_workspace_empty_path_packaged(auth: TestClient, monkeypatch, tmp_path) -> None:
    """打包版默认指向安装目录下 v1.x 遗留的 workspace，而不是用户数据目录。"""
    from smartaccess.shared.config import paths

    install = tmp_path / "SmartAccess"
    install.mkdir()
    (install / "workspace").mkdir()
    monkeypatch.setattr(paths, "is_packaged", lambda: True)
    monkeypatch.setattr("smartaccess.runtime.api.shell.sys.executable", str(install / "python.exe"))
    response = auth.post("/api/shell/import-legacy-workspace", json={})
    assert response.status_code == 200, response.text
