"""Turn a record (a dict) into one line of text.

Every formatter must return a single line, so that logged text can never
forge an extra record.
"""

import json
import re
from typing import Callable, Dict, Union

Formatter = Callable[[dict], str]
_PLAIN = re.compile(r'[^\s"=\x00-\x1f\x7f-\x9f\u2028\u2029]+')


def jsonl(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"))


def logfmt(record: dict) -> str:
    return " ".join(f"{_value(key)}={_value(value)}" for key, value in _flatten(record))


def text(record: dict) -> str:
    parts = [
        record["ts"],
        record["level"].upper().ljust(8),
        f"{record['source']}/{record['channel']}",
        _value(record["event"]),
    ]
    if record.get("msg"):
        parts.append(_quoted(record["msg"]))
    parts += [f"{_value(key)}={_value(value)}" for key, value in record["data"].items()]
    if isinstance(record.get("error"), dict):  # the stack is only in jsonl and logfmt
        error = record["error"]
        parts.append(f"error={_value(str(error.get('type')) + ': ' + str(error.get('message')))}")
    if record.get("trace"):
        parts.append(f"trace={_value(record['trace'])}")
    return " ".join(parts)


FORMATTERS: Dict[str, Formatter] = {"jsonl": jsonl, "logfmt": logfmt, "text": text}
EXTENSIONS = {"jsonl": "jsonl", "logfmt": "log", "text": "log"}


def get_formatter(formatter: Union[str, Formatter]) -> Formatter:
    if callable(formatter):
        return formatter
    if formatter not in FORMATTERS:
        raise ValueError(f"Unknown format {formatter!r}. Use one of: {', '.join(FORMATTERS)}")
    return FORMATTERS[formatter]


def _flatten(record: dict):
    for key, value in record.items():
        if key == "data":
            yield from ((f"data.{name}", item) for name, item in value.items())
        else:
            yield key, value


def _value(value) -> str:
    return value if isinstance(value, str) and _PLAIN.fullmatch(value) else _quoted(value)


def _quoted(value) -> str:
    # Escaping to ASCII also neutralises terminal codes and exotic line breaks.
    return json.dumps(value, ensure_ascii=not (isinstance(value, str) and value.isprintable()))
