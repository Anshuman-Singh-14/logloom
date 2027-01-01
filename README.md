# logloom

**Structured logging for Python and JavaScript, with channels, separate files, redaction and system vitals.**

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg?logo=python&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-no%20dependencies-F7DF1E.svg?logo=javascript&logoColor=black)

logloom sorts what your program does into **channels** such as `network`, `user` or `vitals`. Each channel can have its own detail level and its own file. The Python package and the browser script produce the same kind of record, so a browser extension and its backend can share one set of logs.

- **Levels:** `trace`, `debug`, `info`, `warning`, `error`, `critical` and `off`, set overall or per channel
- **Formats:** JSON lines, logfmt, readable text, or your own function
- **Destinations:** console, one file, a file per channel or source, memory, or your own
- **Rotation:** files are capped in size and number
- **Redaction:** passwords, tokens and any value you register are removed before anything is written
- **Trace IDs and spans:** follow one operation across programs and see how long each step took
- **Vitals:** CPU, memory, disk and battery samples
- **No required dependencies**

## Install

### Python

```bash
pip install "logloom @ git+https://github.com/Anshuman-Singh-14/logloom@v1.1.0"
```

Use `logloom[vitals] @ …` to include [psutil](https://pypi.org/project/psutil/), which adds CPU, memory and battery to the vitals.

### JavaScript

Copy [`js/logloom.js`](js/logloom.js) into your project. It works as a `<script>`, an extension content script, with `importScripts()` and with `require()`.

## Python

```python
from logloom import VitalsSampler, setup

loom = setup("server", levels="info,network=trace,user=off", directory="logs")
log = loom.channel("network")

log.info("http.request", method="GET", status=200)
log.error("http.failed", "Could not connect", exc=error)

# Time a block. Exceptions are logged and re-raised.
with log.span("db.query", table="users") as result:
    result["rows"] = 42

# Tie together everything one operation does.
with loom.context(trace="a1b2c3"):
    log.info("step.one")

loom.add_secret(api_key)       # hidden wherever it appears from now on
VitalsSampler(loom).start()    # one sample a minute on the "vitals" channel
```

`setup` covers the common case. For full control, build a `Loom` from sinks:

```python
from logloom import ConsoleSink, FileSink, Loom

loom = Loom("server", "debug", [
    ConsoleSink(levels="warning"),
    FileSink("logs/errors.log", format="text", levels="error"),
])
```

To capture an existing program's standard logging, add `StdlibHandler(loom)` to its root logger.

## JavaScript

```js
const loom = Logloom.createLoom({
  source: "page",
  levels: "info,user=debug",
  sinks: [
    Logloom.consoleSink({ levels: "warning" }),
    Logloom.batchSink({ send: Logloom.httpSender("http://127.0.0.1:8000/logs") }),
  ],
});

const log = loom.channel("network");
log.info("socket.open", { attempt: 1, msg: "Connected" });
const user = await log.span("load.user", () => fetchUser());
```

`batchSink` keeps records when sending fails and tries again later. Give it a `store` to keep them across restarts.

On the receiving side, pass the posted records to Python. Bad ones are skipped, and levels and redaction apply again:

```python
loom.ingest(body["records"], sources=["page"], channels=["network", "user"])
```

## Levels

A level setting is a default followed by exceptions. Later entries win:

| Setting | Meaning |
| --- | --- |
| `info` | `info` and above, everywhere |
| `info,user=off` | the same, but nothing from `user` |
| `warning,network=trace` | warnings, plus everything from `network` |

Dotted channels inherit: `network.http` follows `network` unless it has its own entry.

## Settings from the environment

`setup("server", **options_from_env(os.environ))` reads these. All are optional.

| Setting | Default | Meaning |
| --- | --- | --- |
| `LOG_LEVEL` | `info` | level setting, as above |
| `LOG_DIR` | none | folder for log files |
| `LOG_FORMAT` | `jsonl` | `jsonl`, `logfmt` or `text` |
| `LOG_SPLIT` | `channel` | one file per `channel`, per `source`, or `none` |
| `LOG_MAX_MB` | `5` | size at which a file is rotated |
| `LOG_BACKUPS` | `5` | old files to keep, per file |
| `LOG_CONSOLE` | `info` | level setting for the console, or `off` |

## Reading logs

The viewer merges all `.jsonl` files in a folder by time:

```bash
python -m logloom logs --level warning
python -m logloom logs --channel network,user --last 50
python -m logloom logs --trace a1b2c3
```

In a program, `read_logs` takes the same filters and returns the records, oldest first:

```python
from logloom import read_logs

for record in read_logs("logs", level="warning", channel=["network", "user"], last=50):
    print(record["ts"], record["event"])
```

## Record format

```json
{"ts":"2026-01-02T03:04:05.678Z","level":"info","channel":"network","event":"http.request","source":"server","session":"9f3a1c2e","thread":"MainThread","trace":"a1b2c3","data":{"method":"GET","status":200},"seq":12}
```

`msg`, `trace` and `error` appear only when set. `session` changes each time a program starts, and `seq` counts its records.

## Adding your own

```python
from logloom import FORMATTERS, Sink

class AlertSink(Sink):
    def write(self, record):
        send_alert(record["event"])

loom.sinks.append(AlertSink(levels="critical"))

FORMATTERS["short"] = lambda record: f"{record['level']} {record['event']}"
```

A JavaScript sink is any object with a `write(record)` method.

## Limits

- Redaction catches sensitive key names, registered values and your own patterns. It can't recognise a secret it has never been told about, so avoid logging raw user input.
- Only one process should write to a given log folder.

## Development

```bash
python -m unittest discover tests
node --test js/test/logloom.test.js
```

## License

[MIT](LICENSE)
