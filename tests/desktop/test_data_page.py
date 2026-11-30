"""数据资产页面：列表、三标签、重新解析（offscreen）。"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

import pytest

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.desktop.pages.data_page import DataPage
from smartaccess.desktop.viewmodels.data_page_vm import DataPageViewModel
from smartaccess.desktop.widgets.spectrum_plot import SpectrumPlot
from smartaccess.shared.config.settings import AppSettings

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE = REPO_ROOT / "docs/contracts/examples/parsers/spectrum.csv/1.0.0/samples/raman_shift_demo.csv"
INSTRUMENT = "氟基-2236实验室-拉曼光谱仪-01"
_APP = None


def _app():
    global _APP

    from PyQt6.QtWidgets import QApplication

    _APP = QApplication.instance() or _APP or QApplication([])
    return _APP


def _facade(tmp_path: Path):
    return build_runtime_facade(AppSettings(workspace_dir=tmp_path, ocr_mode="stub"))


def _prepare(tmp_path: Path) -> tuple[str, str]:
    """入库并解析一份样例，再入库一份未解析的文件；返回 (解析过的 asset_id, 未解析的 asset_id)。"""

    facade = _facade(tmp_path)
    service = facade.data_intelligence
    parsed = service.ingest_file(
        SAMPLE, instrument_id=INSTRUMENT, sample_id="S-20261130-03", asset_id="asset_0000000000000100"
    )
    result = service.parse(parsed.manifest.asset_id)
    assert result.ok, result.error
    (tmp_path / "notes.csv").write_bytes(b"a,b\n1,2\n")
    unparsed = service.ingest_file(
        tmp_path / "notes.csv", instrument_id="inst-02", asset_id="asset_0000000000000200"
    )
    return parsed.manifest.asset_id, unparsed.manifest.asset_id


def _drain(page: DataPage) -> None:
    app = _app()
    if page._task is not None:
        assert page._task.wait(10_000)
    for _ in range(5):
        app.processEvents()
        time.sleep(0.01)


def test_page_lists_assets_and_fills_three_tabs(tmp_path: Path) -> None:
    _app()
    parsed_id, unparsed_id = _prepare(tmp_path)
    facade = _facade(tmp_path)
    page = DataPage(facade)
    page.resize(1400, 900)

    assert page._table.rowCount() == 2
    qc_labels = {page._table.item(row, 3).text() for row in range(2)}
    assert qc_labels == {"通过", "未解析"}
    assert [page._tabs.tabText(index) for index in range(page._tabs.count())] == ["原始", "解析", "QC"]
    stats = {
        page._stats.itemAt(index).widget().text(): page._stats.itemAt(index + 1).widget().text()
        for index in range(0, page._stats.count(), 2)
    }
    assert stats == {"资产": "2", "已解析": "1", "QC 通过": "1", "警告": "0", "失败": "0"}

    page.select_asset(parsed_id)
    assert page._name_label.text() == "raman_shift_demo.csv"
    raw_sha = hashlib.sha256(SAMPLE.read_bytes()).hexdigest()
    assert page._raw_fields["sha256"].text() == raw_sha
    assert page._raw_fields["instrument_id"].text() == INSTRUMENT
    assert page._raw_fields["sample_id"].text() == "S-20261130-03"
    assert page._qc_badge.text() == "通过"
    assert page._plot.has_data()
    assert page._peaks_table.rowCount() == 2
    assert page._peaks_table.item(0, 1).text().startswith("520")
    assert "spectrum.csv@1.0.0" in page._hash_label.text()
    assert page._qc_table.rowCount() == 5
    assert {page._qc_table.item(row, 1).text() for row in range(5)} == {"通过"}
    assert page._open_output_btn.isEnabled()
    assert page._open_source_btn.isEnabled()

    page.select_asset(unparsed_id)
    assert page._name_label.text() == "notes.csv"
    assert page._qc_badge.text() == "未解析"
    assert not page._plot.has_data()
    assert page._hash_label.text() == "尚未解析"
    assert page._qc_table.rowCount() == 0
    assert not page._open_output_btn.isEnabled()


def test_filter_and_search_narrow_the_list(tmp_path: Path) -> None:
    _app()
    parsed_id, _unparsed_id = _prepare(tmp_path)
    page = DataPage(_facade(tmp_path))
    combo = page._instrument_filter
    assert [combo.itemText(index) for index in range(combo.count())] == ["全部仪器", "inst-02", INSTRUMENT]
    combo.setCurrentIndex(combo.findText("inst-02"))
    assert page._table.rowCount() == 1
    combo.setCurrentIndex(0)
    page._search.setText("no-such-thing")
    assert page._table.rowCount() == 0
    assert page._name_label.text() == "未选择资产"
    page._search.setText(parsed_id[-8:])
    assert page._table.rowCount() == 1 and page._table.item(0, 3).text() == "通过"
    page._search.setText("")
    assert page._table.rowCount() == 2


def test_reparse_bypasses_cache_and_reports_reproducibility(tmp_path: Path) -> None:
    _app()
    parsed_id, _ = _prepare(tmp_path)
    page = DataPage(_facade(tmp_path))
    page.select_asset(parsed_id)

    page._run_parse(force=False)
    _drain(page)
    assert "命中缓存" in page._parse_status.text()

    page._run_parse(force=True)
    _drain(page)
    assert "可复现" in page._parse_status.text()
    output_path = page._vm.output_path(page._detail["derived"][-1]["output_path"])
    assert output_path is not None and output_path.is_file()


def test_view_model_normalizes_errors(tmp_path: Path) -> None:
    _app()
    parsed_id, _ = _prepare(tmp_path)
    vm = DataPageViewModel(_facade(tmp_path))
    assert vm.detail(parsed_id)["asset_id"] == parsed_id
    assert vm.detail("asset_0000000000000099") is None
    with pytest.raises(ValueError, match=r"\[asset_not_found\]"):
        vm.parse("asset_0000000000000099")
    with pytest.raises(ValueError, match=r"\[unknown_parser\]"):
        vm.parse(parsed_id, parser_id="raman.spc")
    assert [item["key"] for item in vm.parsers()] == ["spectrum.csv@1.0.0"]
    assert vm.list_assets(INSTRUMENT)[0]["origin"] == "外部文件"
    detail = vm.ingest_file(SAMPLE, "inst-03")
    assert detail["instrument_id"] == "inst-03" and vm.detail(detail["asset_id"]) is not None


def test_spectrum_plot_renders_offscreen(tmp_path: Path) -> None:
    _app()
    parsed_id, _ = _prepare(tmp_path)
    vm = DataPageViewModel(_facade(tmp_path))
    output = vm.parse(parsed_id)["output"]
    plot = SpectrumPlot()
    plot.resize(480, 260)
    plot.set_spectrum(output)
    assert plot.has_data()
    assert not plot.grab().isNull()
    plot.set_spectrum({"kind": "other"})
    assert not plot.has_data()
    assert not plot.grab().isNull()
