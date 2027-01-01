import io
import json
import logging
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from logloom import (ConsoleSink, DirectorySink, FileSink, LevelFilter, Loom, MemorySink, REDACTED,
                     Redactor, Sink, StdlibHandler, VitalsSampler, options_from_env, read_logs, setup,
                     system_info)
from logloom.formatters import logfmt, text


def make(levels="trace", **options):
    memory = MemorySink()
    return Loom("test", levels, [memory], **options), memory.records


class LevelTests(unittest.TestCase):
    def test_filter(self):
        levels = LevelFilter("info, user=off, network=trace, network.imap=error")
        self.assertTrue(levels.allows("app", "info"))
        self.assertFalse(levels.allows("app", "debug"))
        self.assertFalse(levels.allows("user", "critical"))
        self.assertTrue(levels.allows("network.http", "trace"))
        self.assertFalse(levels.allows("network.imap", "warning"))
        self.assertFalse(LevelFilter("trace,off").allows("app", "critical"))

    def test_invalid(self):
        for spec in ("loud", "user=loud", "=info"):
            with self.subTest(spec), self.assertRaises(ValueError):
                LevelFilter(spec)


class LoggerTests(unittest.TestCase):
    def test_record_shape(self):
        loom, records = make()
        loom.channel("network", port=1).bind(host="h").info("http.request", "hello", status=200)
        record = records[0]
        self.assertEqual(record["data"], {"port": 1, "host": "h", "status": 200})
        self.assertEqual((record["channel"], record["event"], record["msg"], record["seq"]),
                         ("network", "http.request", "hello", 1))
        self.assertRegex(record["ts"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")

    def test_context_is_per_thread(self):
        loom, records = make()
        log = loom.channel("app")
        with loom.context(trace="abc", user=1):
            log.info("inside")
            thread = threading.Thread(target=log.info, args=("other",))
            thread.start()
            thread.join()
        by_event = {r["event"]: r for r in records}
        self.assertEqual((by_event["inside"]["trace"], by_event["inside"]["data"]), ("abc", {"user": 1}))
        self.assertNotIn("trace", by_event["other"])

    def test_span(self):
        loom, records = make()
        log = loom.channel("app")
        with log.span("work", size=1) as result:
            result["found"] = 2
        with self.assertRaises(KeyError), log.span("work"):
            raise KeyError("x")
        good, bad = records[1], records[3]
        self.assertEqual((good["data"]["found"], good["data"]["ok"], good["level"]), (2, True, "debug"))
        self.assertEqual((bad["level"], bad["error"]["type"], bad["data"]["ok"]), ("error", "KeyError", False))

    def test_broken_sink_does_not_raise(self):
        class Broken(Sink):
            def write(self, record):
                raise OSError("disk full")

        loom, records = make()
        loom.sinks.insert(0, Broken())
        stderr, sys.stderr = sys.stderr, io.StringIO()
        try:
            loom.channel("app").info("a")
            loom.channel("app").info("b")
            self.assertEqual(sys.stderr.getvalue().count("disk full"), 1)
        finally:
            sys.stderr = stderr
        self.assertEqual(len(records), 2)

    def test_names_are_safe_for_files(self):
        loom, _ = make()
        for name in ("../x", "a/b", "", "nul", "com1.x", "A b", "x..y", "x" * 41):
            with self.subTest(name), self.assertRaises(ValueError):
                loom.channel(name)

    def test_stdlib_bridge(self):
        loom, records = make()
        logger = logging.Logger("lib")
        logger.addHandler(StdlibHandler(loom))
        logger.warning("careful %s", "now")
        self.assertEqual((records[0]["event"], records[0]["msg"], records[0]["level"]),
                         ("lib", "careful now", "warning"))


class RedactionTests(unittest.TestCase):
    def test_everywhere(self):
        loom, records = make(redactor=Redactor(patterns=[r"\d{2}[A-Z]{3}\d{4}"]))
        loom.add_secret("hunter22")
        try:
            raise ValueError("bad hunter22")
        except ValueError as error:
            loom.channel("app").error("e hunter22", "m hunter22", exc=error, app_password="p", authToken="t",
                                      otp="1", otp_age_ms=5, nested=[{"x": "a hunter22 b"}],
                                      hunter22="k", student="99ABC1234")
        dumped = json.dumps(records[0])
        self.assertNotIn("hunter22", dumped)
        self.assertNotIn("99ABC1234", dumped)
        data = records[0]["data"]
        self.assertEqual((data["app_password"], data["authToken"], data["otp"], data["otp_age_ms"]),
                         (REDACTED, REDACTED, REDACTED, 5))

    def test_secret_across_the_length_limit(self):
        redactor = Redactor()
        redactor.add_secret("SECRETVALUE")
        self.assertNotIn("SECRET", redactor.text("x" * 3995 + "SECRETVALUE" + "y" * 50))

    def test_awkward_values(self):
        loop = {}
        loop["self"] = loop
        cleaned = Redactor().clean({"loop": loop, "nan": float("nan"), "bytes": b"x", "set": {1}})
        json.loads(json.dumps(cleaned, allow_nan=False))


class IngestTests(unittest.TestCase):
    GOOD = {"level": "info", "channel": "user", "event": "click", "source": "page", "seq": 7,
            "ts": "2026-01-02T03:04:05.678Z", "data": {"password": "x"}}

    def test_valid_and_invalid(self):
        loom, records = make()
        bad = [None, 1, {}, {**self.GOOD, "level": "off"}, {**self.GOOD, "level": []},
               {**self.GOOD, "channel": "../../x"}, {**self.GOOD, "event": ""}]
        self.assertEqual(loom.ingest([self.GOOD, *bad]), 1)
        self.assertEqual(loom.ingest("nonsense"), 0)
        self.assertEqual((records[0]["ts"], records[0]["source_seq"], records[0]["data"]),
                         (self.GOOD["ts"], 7, {"password": REDACTED}))

    def test_restrictions_and_levels(self):
        loom, records = make("info,user=off")
        self.assertEqual(loom.ingest([self.GOOD], channels=["app"]), 0)
        self.assertEqual(loom.ingest([self.GOOD], sources=["other"]), 0)
        self.assertEqual(loom.ingest([self.GOOD]), 1)
        self.assertFalse(records)


class OutputTests(unittest.TestCase):
    def test_one_line_per_record(self):
        loom, records = make()
        loom.channel("app").info("a\nb", "c\nd\u2028e", **{"k\ny": "v\r\nw\x1b[31m", "n": {"a": "\n"}})
        for formatter in (text, logfmt):
            line = formatter(records[0])
            self.assertEqual(len(line.splitlines()), 1, line)
            self.assertNotIn("\x1b", line)

    def test_text_shows_errors(self):
        loom, records = make()
        loom.channel("app").error("failed", exc=ValueError("bad\nthing"))
        self.assertIn(r'error="ValueError: bad\nthing"', text(records[0]))

    def test_split_files_and_viewer(self):
        with TemporaryDirectory() as folder:
            loom = setup("test", "trace", directory=folder, console=None)
            loom.channel("network").info("one")
            loom.channel("user").warning("two", emoji="✓")
            loom.close()
            self.assertEqual({p.name for p in Path(folder).iterdir()}, {"network.jsonl", "user.jsonl"})
            env = {"PYTHONPATH": str(Path(__file__).resolve().parent.parent / "src"), "PYTHONIOENCODING": "utf-8"}
            import os
            run = subprocess.run([sys.executable, "-m", "logloom", folder, "--level", "warning"],
                                 capture_output=True, encoding="utf-8", env={**os.environ, **env})
            self.assertIn("test/user two", run.stdout, run.stderr)
            self.assertNotIn("network", run.stdout)

    def test_read_logs(self):
        with TemporaryDirectory() as folder:
            with self.assertRaises(FileNotFoundError):
                read_logs(folder)
            loom = setup("app", "trace", directory=folder, console=None)
            with loom.context(trace="t1"):
                loom.channel("one").info("first")
            loom.channel("two").error("second")
            loom.channel("three").debug("third")
            loom.close()
            with open(Path(folder, "one.jsonl"), "a", encoding="utf-8") as file:
                file.write('{"half\n[1]\n{"ts":1,"level":"info","channel":"a","event":"b","data":{}}\n')

            def events(**filters):
                return [record["event"] for record in read_logs(folder, **filters)]

            self.assertEqual(events(), ["first", "second", "third"])
            self.assertEqual(events(level="warning"), ["second"])
            self.assertEqual(events(channel="one"), ["first"])
            self.assertEqual(events(channel=["one", "three"]), ["first", "third"])
            self.assertEqual(events(source="other"), [])
            self.assertEqual(events(trace="t1"), ["first"])
            self.assertEqual(events(event="ir"), ["first", "third"])
            self.assertEqual(events(last=1), ["third"])
            self.assertEqual(events(last=0), [])
            self.assertEqual(len(read_logs(Path(folder, "two.jsonl"))), 1)
            with self.assertRaises(ValueError):
                read_logs(folder, level="off")

    def test_rotation(self):
        with TemporaryDirectory() as folder:
            sink = FileSink(Path(folder) / "app.jsonl", max_bytes=600, backups=2)
            loom = Loom("test", sinks=[sink])
            for number in range(40):
                loom.channel("app").info("tick", number=number)
            loom.close()
            files = sorted(p.name for p in Path(folder).iterdir())
            self.assertEqual(files, ["app.1.jsonl", "app.2.jsonl", "app.jsonl"])
            self.assertTrue(all(p.stat().st_size <= 600 for p in Path(folder).iterdir()))
            last = (Path(folder) / "app.jsonl").read_text().splitlines()[-1]
            self.assertEqual(json.loads(last)["data"]["number"], 39)

    def test_console_without_a_stream(self):
        stderr, sys.stderr = sys.stderr, None
        try:
            Loom("test", sinks=[ConsoleSink()]).channel("app").info("quiet")
        finally:
            sys.stderr = stderr

    def test_env_options(self):
        self.assertEqual(options_from_env({"LOG_LEVEL": "debug", "LOG_MAX_MB": "2", "LOG_DIR": ""}),
                         {"levels": "debug", "max_mb": 2.0})
        with self.assertRaises(ValueError):
            options_from_env({"LOG_BACKUPS": "many"})
        with self.assertRaises(ValueError):
            DirectorySink("x", split="weird")


class VitalsTests(unittest.TestCase):
    def test_sample(self):
        loom, records = make()
        sample = VitalsSampler(loom).sample()
        self.assertGreater(sample["disk_free_mb"], 0)
        self.assertIn("python", system_info())
        json.dumps(sample)


if __name__ == "__main__":
    unittest.main()
