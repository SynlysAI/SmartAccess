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


def _record(
    runnable: bool = True,
    source: str = "cloud",
    platform_source: str = "web",
) -> TemplateRecord:
    """构造一条模板记录；默认是已拉取的云端创建模板。"""
    return TemplateRecord(
        identity=TemplateIdentity("tpl_web", "1.0.0"),
        status=TemplateVersionStatus.PUBLISHED,
        anchor_profile="dev-1",
        source=source,
        published_at="",
        workflow_id="wf_web",
        pulled=source == "cloud",
        runnable=runnable,
        error="" if runnable else "与本机锚点配置不匹配",
        platform_source=platform_source if source == "cloud" else "",
    )


class FakeTemplateFacade:
    """模板页测试用的门面。"""

    def __init__(
        self,
        record: TemplateRecord,
        *,
        load_error: str = "",
        workflows: list[WorkflowContract] | None = None,
    ) -> None:
        """初始化门面。

        Args:
            record: 列表里返回的模板记录。
            load_error: 非空时读取模板内容抛出该错误。
            workflows: 可发布的工作流。
        """
        self._record = record
        self._load_error = load_error
        self._workflows = workflows or []
        self.searches: list[str] = []
        self.started = []

    def list_instruments(self):
        """没有设备。"""
        return []

    def list_workflows(self):
        """返回可发布的工作流。"""
        return self._workflows

    def list_templates(self):
        """返回列表里的模板记录。"""
        return [self._record]

    def search_templates(self, query: str = "", status: str = "", source: str = ""):
        """忽略筛选，返回列表里的模板记录，并记下来源过滤值。"""
        self.searches.append(source)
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


def _offered_delete_buttons(monkeypatch, record: TemplateRecord) -> list[str]:
    """走一遍删除流程（弹窗不真点），返回弹窗提供的按钮文字。

    Args:
        monkeypatch: pytest 的替换工具。
        record: 列表里唯一的模板记录。

    Returns:
        按钮文字列表。
    """
    offered: list[list[str]] = []
    monkeypatch.setattr(
        QMessageBox,
        "exec",
        lambda self: offered.append(sorted(button.text() for button in self.buttons())) or 0,
    )
    page = TemplatePage(FakeTemplateFacade(record))
    page._table.selectRow(0)
    page._delete()
    return offered[0]


def test_delete_range_follows_template_source(monkeypatch) -> None:
    """「同时删除云端」只对本站发布的模板出现；云端创建的只能移除本地副本，本地草稿只有删除。"""
    _app()
    assert _offered_delete_buttons(monkeypatch, _record(source="smartaccess")) == [
        "仅删除本地",
        "取消",
        "同时删除云端",
    ]
    assert _offered_delete_buttons(monkeypatch, _record()) == ["取消", "移除本地副本"]
    assert _offered_delete_buttons(monkeypatch, _record(source="local")) == ["删除", "取消"]


def test_publish_refuses_to_overwrite_cloud_created_template(monkeypatch) -> None:
    """要发布的版本是云端创建的模板时直接拒绝，不弹覆盖确认。"""
    _app()
    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(str(args[2])))
    facade = FakeTemplateFacade(_record(), workflows=[_workflow()])
    page = TemplatePage(facade)
    page._template_id.setText("tpl_web")
    page._template_version.setText("1.0.0")

    page._publish()

    assert len(warnings) == 1
    assert "云端创建" in warnings[0]


def test_source_filter_is_passed_to_search() -> None:
    """来源下拉框把来源传给搜索。"""
    _app()
    facade = FakeTemplateFacade(_record())
    page = TemplatePage(facade)

    page._source.setCurrentIndex(page._source.findData("cloud"))

    assert facade.searches[-1] == "cloud"


def test_selection_survives_refresh() -> None:
    """同步云端、发布等触发表格重建后，原来选中的行仍然选中。"""
    _app()
    page = TemplatePage(FakeTemplateFacade(_record()))
    page._table.selectRow(0)

    page._refresh()

    assert page._selected_record() is not None
