"""Level names and the "info,user=off,network=trace" filter syntax."""

from typing import Dict, Union

LEVELS: Dict[str, int] = {
    "trace": 5,
    "debug": 10,
    "info": 20,
    "warning": 30,
    "error": 40,
    "critical": 50,
    "off": 100,  # only valid as a threshold, not as a record's level
}


class LevelFilter:
    """A default threshold plus optional thresholds per channel.

    `LevelFilter("info,user=off,network=trace")` keeps info and above, except
    that `user` is silent and `network` keeps everything. Dotted channels
    inherit: `network.imap` uses `network` unless it has its own entry. Later
    entries win.
    """

    def __init__(self, spec: Union[str, "LevelFilter"] = "info"):
        self.default = LEVELS["info"]
        self.channels: Dict[str, int] = {}
        self.spec = str(spec)
        for part in self.spec.split(","):
            part = part.strip().lower()
            if not part:
                continue
            channel, separator, level = part.rpartition("=")
            if level.strip() not in LEVELS or (separator and not channel.strip()):
                raise ValueError(f"Invalid level {part!r}. Use one of: {', '.join(LEVELS)}")
            if separator:
                self.channels[channel.strip()] = LEVELS[level.strip()]
            else:
                self.default = LEVELS[level.strip()]

    def allows(self, channel: str, level: str) -> bool:
        return LEVELS[level] >= self.threshold(channel)

    def threshold(self, channel: str) -> int:
        while channel:
            if channel in self.channels:
                return self.channels[channel]
            channel = channel.rpartition(".")[0]
        return self.default

    def __str__(self) -> str:
        return self.spec
