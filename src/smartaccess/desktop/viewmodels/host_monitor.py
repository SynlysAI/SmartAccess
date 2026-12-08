"""Read the execution computer's hardware information and resource usage."""

from __future__ import annotations

import os
import platform
import sys
from dataclasses import dataclass
from pathlib import Path
from time import time

try:
    import psutil
except ImportError:
    psutil = None


@dataclass(frozen=True)
class HostInfo:
    model: str
    processor: str
    cores: str
    operating_system: str


@dataclass(frozen=True)
class Capacity:
    used: int
    total: int
    percent: float


@dataclass(frozen=True)
class HostSample:
    cpu_percent: float
    memory: Capacity
    disk: Capacity | None
    uptime: int
    process_cpu_percent: float | None
    process_memory: int | None


def _registry_value(key: str, name: str) -> str:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as registry_key:
            value, _ = winreg.QueryValueEx(registry_key, name)
    except OSError:
        return ""
    return str(value).strip()


class HostMonitor:
    """Sample local counters without querying devices, the workspace or the network."""

    def __init__(self) -> None:
        if psutil is None:
            raise RuntimeError("缺少 psutil，请安装 SmartAccess 的桌面依赖后重试。")
        self.disk_path = Path.home().anchor or "/"
        manufacturer = model = ""
        if sys.platform == "win32":
            bios_key = r"HARDWARE\DESCRIPTION\System\BIOS"
            manufacturer = _registry_value(bios_key, "SystemManufacturer")
            model = _registry_value(bios_key, "SystemProductName")
            processor = _registry_value(
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString",
            )
            operating_system = f"Windows · Build {sys.getwindowsversion().build}"
            self.disk_path = Path(os.environ.get("SystemRoot", sys.executable)).anchor or self.disk_path
        else:
            processor = platform.processor()
            operating_system = f"{platform.system()} {platform.release()}"
        physical = psutil.cpu_count(logical=False)
        logical = psutil.cpu_count()
        cores = " / ".join(
            text for text in (
                f"{physical} 核" if physical else "",
                f"{logical} 线程" if logical else "",
            ) if text
        )
        self.info = HostInfo(
            model=" ".join(filter(None, (manufacturer, model))),
            processor=processor or platform.machine(),
            cores=cores,
            operating_system=operating_system,
        )
        self._boot_time = psutil.boot_time()
        self._process = psutil.Process()
        self._logical_cpus = logical or 1

    def prime(self) -> None:
        """Start a new CPU measurement interval."""
        psutil.cpu_percent(interval=None)
        self._process.cpu_percent(interval=None)

    def sample(self) -> HostSample:
        cpu = psutil.cpu_percent(interval=None)
        memory = psutil.virtual_memory()
        try:
            usage = psutil.disk_usage(self.disk_path)
            disk = Capacity(usage.used, usage.total, usage.percent)
        except OSError:
            disk = None
        try:
            process_cpu = self._process.cpu_percent(interval=None) / self._logical_cpus
            process_memory = self._process.memory_info().rss
        except psutil.Error:
            process_cpu = process_memory = None
        return HostSample(
            cpu,
            Capacity(memory.total - memory.available, memory.total, memory.percent),
            disk,
            max(0, int(time() - self._boot_time)),
            process_cpu,
            process_memory,
        )
