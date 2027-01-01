"""Merge and filter jsonl logs:  python -m logloom logs --level warning"""

import argparse
import sys
from pathlib import Path

from .formatters import FORMATTERS, get_formatter
from .levels import LEVELS
from .reader import read_logs


def main() -> int:
    parser = argparse.ArgumentParser(prog="logloom", description="Merge and filter logloom .jsonl files.")
    parser.add_argument("path", type=Path, help="a log directory or one .jsonl file")
    parser.add_argument("--level", default="trace", choices=[n for n in LEVELS if n != "off"])
    parser.add_argument("--channel", help="comma-separated channels")
    parser.add_argument("--source", help="comma-separated sources")
    parser.add_argument("--trace", help="only this trace ID")
    parser.add_argument("--event", help="only events containing this text")
    parser.add_argument("--format", default="text", choices=list(FORMATTERS))
    parser.add_argument("-n", "--last", type=int, metavar="N", help="only the last N records")
    args = parser.parse_args()

    try:
        records = read_logs(
            args.path, level=args.level, trace=args.trace, event=args.event, last=args.last,
            channel=args.channel and args.channel.split(","),
            source=args.source and args.source.split(","),
        )
    except FileNotFoundError as error:
        print(error, file=sys.stderr)
        return 1

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    formatter = get_formatter(args.format)
    try:
        for record in records:
            print(formatter(record))
    except BrokenPipeError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
