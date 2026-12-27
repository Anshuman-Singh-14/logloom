"""Destinations for records. Subclass `Sink` to add your own."""

import sys
from collections import deque
from pathlib import Path
from typing import Callable, Dict, Optional, Union

from .formatters import EXTENSIONS, Formatter, get_formatter
from .levels import LevelFilter

COLORS = {"trace": 90, "debug": 36, "info": 32, "warning": 33, "error": 31, "critical": 41}


class Sink:
    """Base class. `levels` can make one sink stricter than the logger."""

    def __init__(self, levels: str = "trace"):
        self.levels = LevelFilter(levels)

    def handle(self, record: dict) -> None:
        if self.levels.allows(record["channel"], record["level"]):
            self.write(record)

    def write(self, record: dict) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass


class ConsoleSink(Sink):
    def __init__(self, format: Union[str, Formatter] = "text", stream=None, levels="trace"):
        super().__init__(levels)
        self._format = get_formatter(format)
        self._stream = stream if stream is not None else sys.stderr
        self._color = bool(self._stream) and self._stream.isatty() and format == "text"

    def write(self, record: dict) -> None:
        if self._stream is None:  # for example under pythonw.exe
            return
        line = self._format(record)
        if self._color:
            line = f"\033[{COLORS[record['level']]}m{line}\033[0m"
        encoding = getattr(self._stream, "encoding", None) or "utf-8"
        print(line.encode(encoding, "replace").decode(encoding), file=self._stream, flush=True)


class FileSink(Sink):
    """Appends to a file. When full, app.jsonl becomes app.1.jsonl, and so on."""

    def __init__(self, path, format: Union[str, Formatter] = "jsonl", max_bytes=5_000_000,
                 backups=5, levels="trace"):
        super().__init__(levels)
        self.path = Path(path)
        self._format = get_formatter(format)
        self._max_bytes = max_bytes
        self._backups = backups
        self._file = None

    def write(self, record: dict) -> None:
        line = (self._format(record) + "\n").encode("utf-8", "replace")
        if self._file is None:
            self._open()
        if self._max_bytes and self._file.tell() and self._file.tell() + len(line) > self._max_bytes:
            self._rotate()
        self._file.write(line)
        self._file.flush()

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None

    def _open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(self.path, "ab")
        self._file.seek(0, 2)

    def _backup(self, number: int) -> Path:
        return self.path.with_name(f"{self.path.stem}.{number}{self.path.suffix}")

    def _rotate(self) -> None:
        self.close()
        try:
            if self._backups:
                for number in range(self._backups - 1, 0, -1):
                    if self._backup(number).exists():
                        self._backup(number).replace(self._backup(number + 1))
                self.path.replace(self._backup(1))
            else:
                self.path.unlink()
        except OSError:
            pass  # open in another program; keep appending and retry next time
        self._open()


class DirectorySink(Sink):
    """Writes to separate files, split by "channel", "source" or "none"."""

    def __init__(self, directory, format: Union[str, Formatter] = "jsonl", split="channel",
                 max_bytes=5_000_000, backups=5, levels="trace"):
        super().__init__(levels)
        if split not in ("channel", "source", "none"):
            raise ValueError(f"Unknown split {split!r}. Use one of: channel, source, none")
        self.directory = Path(directory)
        self._split = split
        self._options = {"format": get_formatter(format), "max_bytes": max_bytes, "backups": backups}
        self._extension = EXTENSIONS.get(format, "log") if isinstance(format, str) else "log"
        self._files: Dict[str, FileSink] = {}

    def write(self, record: dict) -> None:
        name = "all" if self._split == "none" else record[self._split]
        if name not in self._files:
            path = self.directory / f"{name}.{self._extension}"
            self._files[name] = FileSink(path, **self._options)
        self._files[name].write(record)

    def close(self) -> None:
        for sink in self._files.values():
            sink.close()


class MemorySink(Sink):
    """Keeps the most recent records in memory. Useful in tests."""

    def __init__(self, capacity: Optional[int] = 1000, levels="trace"):
        super().__init__(levels)
        self.records: deque = deque(maxlen=capacity)

    def write(self, record: dict) -> None:
        self.records.append(record)


class CallbackSink(Sink):
    """Passes each record to a function, for example to send it elsewhere."""

    def __init__(self, callback: Callable[[dict], None], levels="trace"):
        super().__init__(levels)
        self._callback = callback

    def write(self, record: dict) -> None:
        self._callback(record)
