"""数据智能层测试共用的夹具。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from smartaccess.data_intelligence.service import DataIntelligenceService

from samples import SPECTRUM_CSV

CLOCK = datetime(2026, 11, 30, 9, 30, tzinfo=timezone(timedelta(hours=8)))
INSTRUMENT = "氟基-2236实验室-拉曼光谱仪-01"


class Clock:
    def __call__(self) -> datetime:
        return CLOCK


@pytest.fixture
def service(tmp_path: Path) -> DataIntelligenceService:
    return DataIntelligenceService(tmp_path, clock=Clock())


@pytest.fixture
def spectrum_file(tmp_path: Path) -> Path:
    path = tmp_path / "incoming" / "spectrum.csv"
    path.parent.mkdir(parents=True)
    path.write_bytes(SPECTRUM_CSV)
    return path
