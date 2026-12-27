"""The logger itself.

A `Loom` owns the settings and sinks. `loom.channel("network")` returns a
`Channel`, which is what application code logs with.
"""

import contextlib
import contextvars
import re
import secrets
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from typing import Any, Iterable, Iterator, List, Optional

from .levels import LEVELS, LevelFilter
from .redact import Redactor
from .sinks import Sink

# Channel and source names can become file names, so keep them simple.
_NAME = re.compile(r"[a-z][a-z0-9_-]*(\.[a-z0-9_-]+)*")
_RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?")  # Windows devices
_TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z")
_context: contextvars.ContextVar = contextvars.ContextVar("logloom_context", default={})


def valid_name(name: Any) -> bool:
    return (isinstance(name, str) and len(name) <= 40 and bool(_NAME.fullmatch(name))
            and not _RESERVED.fullmatch(name))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Loom:
    def __init__(self, source: str, levels: str = "info", sinks: Iterable[Sink] = (),
                 redactor: Optional[Redactor] = None):
        if not valid_name(source):
            raise ValueError(f"Invalid source name {source!r}")
        self.source = source
        self.session = secrets.token_hex(4)  # tells separate runs apart
        self.levels = LevelFilter(levels)
        self.sinks: List[Sink] = list(sinks)
        self.redactor = redactor or Redactor()
        self._sequence = 0
        self._lock = threading.RLock()
        self._failed_sinks: set = set()

    def channel(self, name: str, **data) -> "Channel":
        """Return a logger for one kind of activity. `data` goes in every record."""
        if not valid_name(name):
            raise ValueError(f"Invalid channel name {name!r}")
        return Channel(self, name, data)

    def set_levels(self, levels: str) -> None:
        self.levels = LevelFilter(levels)

    def add_secret(self, value: str) -> None:
        self.redactor.add_secret(value)

    @staticmethod
    @contextlib.contextmanager
    def context(trace: Optional[str] = None, **data) -> Iterator[None]:
        """Add a trace ID and data to every record logged inside the block."""
        merged = {**_context.get(), **data}
        if trace:
            merged["trace"] = trace
        token = _context.set(merged)
        try:
            yield
        finally:
            _context.reset(token)

    def emit(self, channel: str, level: str, event: str, message: Optional[str] = None,
             data: Optional[dict] = None, error: Optional[BaseException] = None) -> None:
        if level == "off" or not self.levels.allows(channel, level):
            return
        merged = {**_context.get(), **(data or {})}
        trace = merged.pop("trace", None)
        record = {
            "ts": _now(),
            "level": level,
            "channel": channel,
            "event": event,
            "msg": message,
            "source": self.source,
            "session": self.session,
            "thread": threading.current_thread().name,
            "trace": trace,
            "data": merged,
        }
        if error is not None:
            record["error"] = {
                "type": type(error).__name__,
                "message": str(error),
                "stack": "".join(traceback.format_exception(type(error), error, error.__traceback__)),
            }
        self._dispatch(record)

    def ingest(self, records: Any, channels: Optional[Iterable[str]] = None,
               sources: Optional[Iterable[str]] = None) -> int:
        """Accept records made elsewhere, such as by logloom.js.

        Input is treated as untrusted: bad records are skipped, levels and
        redaction apply as usual, and `channels` and `sources` can restrict the
        accepted names. Returns how many records were valid.
        """
        channels = None if channels is None else set(channels)
        sources = None if sources is None else set(sources)
        accepted = 0
        for raw in records if isinstance(records, list) else []:
            record = self._validate(raw)
            if (record is None
                    or (channels is not None and record["channel"] not in channels)
                    or (sources is not None and record["source"] not in sources)):
                continue
            accepted += 1
            if self.levels.allows(record["channel"], record["level"]):
                self._dispatch(record)
        return accepted

    def close(self) -> None:
        with self._lock:
            for sink in self.sinks:
                sink.close()

    @staticmethod
    def _validate(raw: Any) -> Optional[dict]:
        if not isinstance(raw, dict):
            return None
        level, event = raw.get("level"), raw.get("event")
        if not (isinstance(level, str) and level in LEVELS and level != "off"
                and isinstance(event, str) and 0 < len(event) <= 120
                and valid_name(raw.get("channel")) and valid_name(raw.get("source"))):
            return None

        def optional(key, kind):
            return raw[key] if isinstance(raw.get(key), kind) else None

        ts = optional("ts", str)
        record = {
            "ts": ts if ts and _TIMESTAMP.fullmatch(ts) else _now(),
            "level": level,
            "channel": raw["channel"],
            "event": event,
            "msg": optional("msg", str),
            "source": raw["source"],
            "session": optional("session", str),
            "source_seq": optional("seq", int),
            "trace": optional("trace", str),
            "data": optional("data", dict) or {},
        }
        if optional("error", dict):
            record["error"] = raw["error"]
        return record

    def _dispatch(self, record: dict) -> None:
        # Fields without a value are left out, except the ones always present.
        clean = {key: self.redactor.clean(value) for key, value in record.items() if value is not None}
        with self._lock:
            self._sequence += 1
            clean["seq"] = self._sequence
            for sink in self.sinks:
                try:
                    sink.handle(clean)
                    self._failed_sinks.discard(id(sink))
                except Exception as error:  # logging must never break the program
                    if id(sink) not in self._failed_sinks and sys.stderr:
                        self._failed_sinks.add(id(sink))
                        print(f"logloom: {type(sink).__name__} failed: {error}", file=sys.stderr)


class Channel:
    def __init__(self, loom: Loom, name: str, data: dict):
        self.loom = loom
        self.name = name
        self._data = data

    def bind(self, **data) -> "Channel":
        """Return a copy that adds `data` to every record."""
        return Channel(self.loom, self.name, {**self._data, **data})

    def enabled(self, level: str) -> bool:
        """Check this before doing expensive work just for a log record."""
        return self.loom.levels.allows(self.name, level)

    def log(self, level: str, event: str, message: Optional[str] = None, /, *,
            exc: Optional[BaseException] = None, **data) -> None:
        self.loom.emit(self.name, level, event, message, {**self._data, **data}, exc)

    def trace(self, event, message=None, /, **data): self.log("trace", event, message, **data)
    def debug(self, event, message=None, /, **data): self.log("debug", event, message, **data)
    def info(self, event, message=None, /, **data): self.log("info", event, message, **data)
    def warning(self, event, message=None, /, **data): self.log("warning", event, message, **data)
    def error(self, event, message=None, /, **data): self.log("error", event, message, **data)
    def critical(self, event, message=None, /, **data): self.log("critical", event, message, **data)

    @contextlib.contextmanager
    def span(self, event: str, level: str = "debug", **data) -> Iterator[dict]:
        """Time a block and log how it ended.

        Yields a dict; whatever you put in it is added to the final record.
        Exceptions are logged as errors and re-raised.
        """
        result: dict = {}
        self.trace(f"{event}.start", **data)
        started = time.perf_counter()

        def finish(final_level, **extra):
            duration = round((time.perf_counter() - started) * 1000, 1)
            self.log(final_level, event, **{**data, **result, "duration_ms": duration, **extra})

        try:
            yield result
        except Exception as error:
            finish("error", ok=False, exc=error)
            raise
        finish(level, ok=True)
