"""Process and computer health. Richer when `psutil` is installed."""

import os
import platform
import shutil
import threading
import time
from pathlib import Path

try:
    import psutil
except ImportError:
    psutil = None

from .logger import Loom

_started = time.monotonic()
MB = 1024 * 1024


def system_info() -> dict:
    """Facts that don't change while the program runs."""
    return {
        "os": platform.system(),
        "os_version": platform.version(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "psutil": psutil is not None,
    }


class VitalsSampler:
    """Logs a `vitals.sample` record at a fixed interval on its own thread."""

    def __init__(self, loom: Loom, interval: float = 60, channel: str = "vitals", level: str = "info"):
        self._log = loom.channel(channel)
        self._level = level
        self._interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="logloom-vitals", daemon=True)
        self._process = psutil.Process() if psutil else None

    def start(self) -> "VitalsSampler":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def sample(self) -> dict:
        data = {
            "uptime_s": round(time.monotonic() - _started),
            "process_cpu_s": round(time.process_time(), 2),
            "threads": threading.active_count(),
            "disk_free_mb": shutil.disk_usage(Path.home()).free // MB,
        }
        if psutil:
            memory = psutil.virtual_memory()
            data.update(
                process_cpu_percent=self._process.cpu_percent(),
                process_memory_mb=round(self._process.memory_info().rss / MB, 1),
                system_cpu_percent=psutil.cpu_percent(),
                system_memory_percent=memory.percent,
                system_memory_free_mb=memory.available // MB,
            )
            battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
            if battery:
                data.update(battery_percent=battery.percent, on_mains_power=battery.power_plugged)
        return data

    def _run(self) -> None:
        while True:
            if self._log.enabled(self._level):
                try:
                    self._log.log(self._level, "vitals.sample", **self.sample())
                except Exception as error:
                    self._log.warning("vitals.failed", exc=error)
            if self._stop.wait(self._interval):
                return
