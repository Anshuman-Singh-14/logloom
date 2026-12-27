"""One-call setup, optionally driven by LOG_* settings."""

from typing import Mapping, Optional

from .logger import Loom
from .redact import Redactor
from .sinks import ConsoleSink, DirectorySink


def setup(source: str, levels: str = "info", directory=None, format: str = "jsonl",
          split: str = "channel", max_mb: float = 5, backups: int = 5,
          console: Optional[str] = "info", redactor: Optional[Redactor] = None) -> Loom:
    """Create a Loom that logs to the console and, given a directory, to files.

    `console` is a level filter for the console alone; None disables it.
    """
    sinks = []
    if console:
        sinks.append(ConsoleSink(levels=console))
    if directory:
        sinks.append(DirectorySink(directory, format=format, split=split,
                                   max_bytes=int(max_mb * 1_000_000), backups=backups))
    return Loom(source, levels, sinks, redactor)


def options_from_env(env: Mapping[str, Optional[str]]) -> dict:
    """Read LOG_* settings into keyword arguments for `setup`.

    LOG_LEVEL, LOG_DIR, LOG_FORMAT, LOG_SPLIT, LOG_MAX_MB, LOG_BACKUPS and
    LOG_CONSOLE. Unset or empty settings are left to the defaults.
    """
    readers = {
        "LOG_LEVEL": ("levels", str),
        "LOG_DIR": ("directory", str),
        "LOG_FORMAT": ("format", str),
        "LOG_SPLIT": ("split", str),
        "LOG_MAX_MB": ("max_mb", float),
        "LOG_BACKUPS": ("backups", int),
        "LOG_CONSOLE": ("console", str),
    }
    options = {}
    for name, (option, convert) in readers.items():
        value = (env.get(name) or "").strip()
        if value:
            try:
                options[option] = convert(value)
            except ValueError:
                raise ValueError(f"{name} must be a number, not {value!r}") from None
    return options
