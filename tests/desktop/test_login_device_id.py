"""The login form can repair the effective execution node ID before startup."""

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QLineEdit, QPushButton

from smartaccess.desktop.shell import app as desktop_app
from smartaccess.shared.config.settings import AppSettings


@pytest.mark.parametrize("old_id", ["", "duplicate-node"])
def test_login_repairs_missing_or_conflicting_device_id(old_id, tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SMARTACCESS_DEVICE_ID", raising=False)
    monkeypatch.delenv("SMARTACCESS_WORKSPACE_DIR", raising=False)
    monkeypatch.delenv("SPECLABOS_BASE_URL", raising=False)
    monkeypatch.delenv("SPECLABOS_API_KEY", raising=False)
    env = tmp_path / ".env"
    original_env = "SPECLABOS_BASE_URL=http://localhost\nSMARTACCESS_DEVICE_ID=env-node\n"
    env.write_text(original_env, encoding="utf-8")
    workspace = tmp_path / "workspace"
    original_overrides = {"SMARTACCESS_DEVICE_ID": old_id, "SMARTACCESS_LOG_LEVEL": "DEBUG"}
    AppSettings.save_user_overrides(workspace, original_overrides)
    settings = AppSettings.from_env()
    assert settings.device_id == old_id
    attempted_ids = []

    def post(url, payload, **kwargs):
        if url.endswith("/auth/login"):
            assert payload == {"username": "example-user", "password": "example-password"}
            return {"data": {"token": "example-token", "user": {"username": "example-user"}}}
        assert url.endswith("/nodes/register")
        assert kwargs["headers"]["Authorization"] == "Bearer example-token"
        attempted_ids.append(payload["node_id"])
        if payload["node_id"] == "duplicate-node":
            raise desktop_app._HTTPStatusError(409, "Conflict")
        assert payload["node_id"] == "corrected-node"
        return {}

    def drive_login(dialog):
        device = dialog.findChild(QLineEdit, "LoginDeviceId")
        username, password = [edit for edit in dialog.findChildren(QLineEdit) if edit != device]
        login = next(button for button in dialog.findChildren(QPushButton) if button.text() == "登录")
        status = dialog.findChild(QLabel, "FormError")
        assert device.text() == old_id
        username.setText("example-user")
        password.setText("example-password")
        login.click()
        assert ("已被占用" if old_id else "请先填写") in status.text()
        assert password.text() == "example-password"
        assert settings.device_id == old_id
        assert AppSettings.load_user_overrides(workspace) == original_overrides

        device.setText(" corrected-node ")
        login.click()
        return dialog.result()

    monkeypatch.setattr(desktop_app, "_http_post_json", post)
    monkeypatch.setattr(QDialog, "exec", drive_login)
    assert desktop_app.show_login_dialog(settings)
    assert attempted_ids == ([old_id] if old_id else []) + ["corrected-node"]
    assert settings.device_id == AppSettings.from_env().device_id == "corrected-node"
    assert AppSettings.load_user_overrides(workspace) == {
        **original_overrides, "SMARTACCESS_DEVICE_ID": "corrected-node",
    }
    assert env.read_text(encoding="utf-8") == original_env
