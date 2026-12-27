"""Removes secrets from records and limits their size."""

import re
from typing import Any, Iterable, Pattern

REDACTED = "[REDACTED]"

SENSITIVE_NAMES = frozenset({
    "password", "passwd", "pwd", "passcode", "otp", "secret", "token", "authorization",
    "cookie", "captcha", "apikey", "credential", "credentials",
})
MAX_DEPTH = 6
MAX_ITEMS = 100
MAX_TEXT = 4000
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


class Redactor:
    """Hides values by key name, by exact value and by pattern.

    * Key name: `password`, `app_password` and `authToken` are hidden, because
      their last word is sensitive. `otp_age_ms` is not.
    * Exact value: anything passed to `add_secret`, wherever it appears.
    * Pattern: every match of the given regular expressions.
    """

    def __init__(self, names: Iterable[str] = (), patterns: Iterable[Pattern] = ()):
        self._names = SENSITIVE_NAMES | {name.lower() for name in names}
        self._patterns = [re.compile(pattern) for pattern in patterns]
        self._secrets: tuple = ()

    def add_secret(self, value: str) -> None:
        """Hide `value` in every record from now on."""
        if len(value) < 4:
            raise ValueError("Secrets shorter than 4 characters would hide unrelated text")
        # Longest first, so a secret that contains another is hidden completely.
        self._secrets = tuple(sorted({*self._secrets, value}, key=len, reverse=True))

    def is_sensitive(self, key: str) -> bool:
        words = [word.lower() for word in _WORD.findall(key)]
        return bool(words) and (words[-1] in self._names or "".join(words[-2:]) in self._names)

    def text(self, value: str) -> str:
        for secret in self._secrets:
            value = value.replace(secret, REDACTED)
        for pattern in self._patterns:
            value = pattern.sub(REDACTED, value)
        # Shorten last: cutting first could leave part of a secret behind.
        return value if len(value) <= MAX_TEXT else value[:MAX_TEXT] + "…"

    def clean(self, value: Any, depth: int = 0) -> Any:
        """Return a JSON-safe copy of `value` without secrets."""
        if value is None or isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            shown = str(value)
            if self.text(shown) != shown:
                return REDACTED
            # JSON has no NaN or infinity.
            return shown if shown in ("nan", "inf", "-inf") else value
        if isinstance(value, str):
            return self.text(value)
        if depth >= MAX_DEPTH:
            return "[TOO DEEP]"
        if isinstance(value, dict):
            return {
                self.text(str(key)): (
                    REDACTED if self.is_sensitive(str(key)) else self.clean(item, depth + 1)
                )
                for key, item in list(value.items())[:MAX_ITEMS]
            }
        if isinstance(value, (list, tuple, set, frozenset)):
            return [self.clean(item, depth + 1) for item in list(value)[:MAX_ITEMS]]
        try:
            return self.text(str(value))
        except Exception:
            return f"[UNPRINTABLE {type(value).__name__}]"
