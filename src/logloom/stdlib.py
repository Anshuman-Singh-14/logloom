"""Bridge from Python's built-in `logging` module."""

import logging

from .logger import Loom


class StdlibHandler(logging.Handler):
    """Sends standard log records to a channel:

    logging.getLogger().addHandler(StdlibHandler(loom))
    """

    def __init__(self, loom: Loom, channel: str = "python"):
        super().__init__()
        self._channel = loom.channel(channel)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            names = [("critical", 50), ("error", 40), ("warning", 30), ("info", 20), ("debug", 10)]
            level = next((name for name, number in names if record.levelno >= number), "trace")
            error = record.exc_info[1] if record.exc_info else None
            self._channel.log(level, record.name, record.getMessage(), exc=error)
        except Exception:
            self.handleError(record)
