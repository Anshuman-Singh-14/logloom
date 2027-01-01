"""Read .jsonl logs back: merged, filtered and sorted by time."""

import json
from pathlib import Path
from typing import Iterable, List, Optional, Union

from .levels import LEVELS

Names = Union[str, Iterable[str], None]


def read_logs(path, level: str = "trace", channel: Names = None, source: Names = None,
              trace: Optional[str] = None, event: Optional[str] = None,
              last: Optional[int] = None) -> List[dict]:
    """Return the records in a log directory or one .jsonl file, oldest first.

    `channel` and `source` take one name or several. `event` matches part of the
    event. `last` keeps only the newest ones. Lines that aren't records are
    skipped. Raises FileNotFoundError when there are no logs.
    """
    if level not in LEVELS or level == "off":
        raise ValueError(f"Invalid level {level!r}")
    path = Path(path)
    files = sorted(path.glob("*.jsonl")) if path.is_dir() else [path]
    if not files or not files[0].is_file():
        raise FileNotFoundError(f"No .jsonl logs in {path}")
    channels, sources = _names(channel), _names(source)

    records = []
    for file in files:
        try:
            lines = open(file, encoding="utf-8", errors="replace")
        except FileNotFoundError:
            continue  # rotated away a moment ago
        with lines:
            for line in lines:
                try:
                    record = json.loads(line)
                    if (LEVELS[record["level"]] >= LEVELS[level]
                            and (channels is None or record["channel"] in channels)
                            and (sources is None or record["source"] in sources)
                            and (not trace or record.get("trace") == trace)
                            and (not event or event in record["event"])
                            and isinstance(record["ts"], str) and isinstance(record["data"], dict)):
                        records.append(record)
                except (ValueError, KeyError, TypeError):
                    continue  # half-written or foreign line
    records.sort(key=lambda record: (record["ts"], record.get("seq", 0)))
    if last is not None:
        records = records[-last:] if last > 0 else []
    return records


def _names(names: Names):
    if not names:
        return None
    return {names} if isinstance(names, str) else set(names)
