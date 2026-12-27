"""Merge and filter jsonl logs:  python -m logloom logs --level warning"""

import argparse
import json
import sys
from pathlib import Path

from .formatters import FORMATTERS, get_formatter
from .levels import LEVELS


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

    files = sorted(args.path.glob("*.jsonl")) if args.path.is_dir() else [args.path]
    if not files or not files[0].is_file():
        print(f"No .jsonl logs in {args.path}", file=sys.stderr)
        return 1

    def wanted(record):
        return (
            LEVELS[record["level"]] >= LEVELS[args.level]
            and (not args.channel or record["channel"] in args.channel.split(","))
            and (not args.source or record["source"] in args.source.split(","))
            and (not args.trace or record.get("trace") == args.trace)
            and (not args.event or args.event in record["event"])
        )

    records = []
    for file in files:
        with open(file, encoding="utf-8", errors="replace") as lines:
            for line in lines:
                try:
                    record = json.loads(line)
                    if wanted(record):
                        records.append(record)
                except (ValueError, KeyError, TypeError):
                    continue  # half-written or foreign line
    records.sort(key=lambda r: (r["ts"], r.get("seq", 0)))
    if args.last is not None:
        records = records[-args.last:] if args.last > 0 else []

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
