"""模板页「运行」测试。"""

from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication, QMessageBox

from smartaccess.desktop.pages.template_page import TemplatePage
from smartaccess.runtime.application.template_service import TemplateRecord
from smartaccess.runtime.domain.template import TemplateIdentity, TemplateVersionStatus
from smartaccess.shared.contracts import WorkflowContract

_APP: QApplication | None = None


def _app() -> QApplication:
    """返回测试用 QApplication（会话内复用）。

    Returns:
        QApplication 实例。
    """
    global _APP
    _APP = QApplication.instance() or _APP or QApplication([])
    return _APP


def _workflow() -> WorkflowContract:
    """构造一条不含运行时输入的工作流。"""
    return WorkflowContract.model_validate(
        {
            "metadata": {
                "workflow_id": "wf_web",
                "anchor_profile": "dev-1",
                "author": "xiaoxu",
                "lifecycle_state": "Published",
                "template_id": "tpl_web",
                "template_version": "1.0.0",
            },
            "steps": [{"id": "step_1", "anchor_id": "开始按钮", "action": "click"}],
        }
    )


def _record(runnable: bool = True) -> TemplateRecord:
    """构造一条已拉取的云端模板记录。"""
    return TemplateRecord(
        identity=TemplateIdentity("tpl_web", "1.0.0"),
        status=TemplateVersionStatus.PUBLISHED,
        anchor_profile="dev-1",
        source="cloud",
        published_at="",
        workflow_id="wf_web",
        pulled=True,
        runnable=runnable,
        error="" if runnable else "与本机锚点配置不匹配",
    )


class FakeTemplateFacade:
    """模板页测试用的门面。"""

    def __init__(self, record: TemplateRecord, *, load_error: str = "") -> None:
        """初始化门面。

        Args:
            record: 列表里返回的模板记录。
            load_error: 非空时读取模板内容抛出该错误。
        """
        self._record = record
        self._load_error = load_error
        self.started = []

    def list_instruments(self):
        """没有设备。"""
        return []

    def list_workflows(self):
        """没有工作流。"""
        return []

    def list_templates(self):
        """返回列表里的模板记录。"""
        return [self._record]

    def search_templates(self, query: str = "", status: str = ""):
        """忽略筛选，返回列表里的模板记录。"""
        return [self._record]

    def load_runnable_template(self, template_id: str, template_version: str):
        """返回模板内容，或按配置抛错。"""
        if self._load_error:
            raise RuntimeError(self._load_error)
        return _workflow()

    def start_run(
        self,
        workflow,
        *,
        background: bool = True,
        runtime_inputs=None,
        trigger_source: str = "local",
    ):
        """记录启动请求。"""
        self.started.append((workflow, runtime_inputs, trigger_source))
        return SimpleNamespace(session_id="run_1")


def test_run_button_starts_local_run_and_opens_monitoring(monkeypatch) -> None:
    """运行可运行的模板：按本地来源启动运行，并请求切到运行监控页。"""
    _app()
    facade = FakeTemplateFacade(_record())
    page = TemplatePage(facade)
    page._table.selectRow(0)
    opened: list[int] = []
    page.open_monitoring_requested.connect(lambda: opened.append(1))

    page._run_template()

    assert facade.started[0][2] == "local"
    assert facade.started[0][1] is None
    assert opened == [1]


def test_run_button_reports_unrunnable_template(monkeypatch) -> None:
    """模板不可运行时弹窗说明原因，不启动运行。"""
    _app()
    errors: list[str] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: errors.append(str(args[2])))
    facade = FakeTemplateFacade(_record(runnable=False), load_error="模板 tpl_web@1.0.0 不能在本机运行")
    page = TemplatePage(facade)
    page._table.selectRow(0)
    opened: list[int] = []
    page.open_monitoring_requested.connect(lambda: opened.append(1))

    page._run_template()

    assert facade.started == []
    assert opened == []
    assert len(errors) == 1
    assert "不能在本机运行" in errors[0]


def test_run_button_requires_selection(monkeypatch) -> None:
    """没有选中模板时提示先选择。"""
    _app()
    infos: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: infos.append(str(args[2])))
    facade = FakeTemplateFacade(_record())
    page = TemplatePage(facade)

    page._run_template()

    assert facade.started == []
    assert infos == ["请先选择模板版本"]
