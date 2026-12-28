"""Turn raw log lines into events without losing anything.

Two formats are recognised: LogHub HDFS, and a general form
``<ISO timestamp> <LEVEL> <service> <message>``. A line that matches neither is
still kept as an event, with its missing fields reported as missing.
"""
import csv
import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .sanitize import looks_like_injection

HDFS_LINE = re.compile(r"^(\d{6}) (\d{6}) (\d+) ([A-Z]+) ([^:\s]+): (.*)$")
ISO_TS = r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?"
GENERIC_LINE = re.compile(rf"^(?:({ISO_TS})\s+)?(TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERROR|FATAL|CRITICAL)\s+([\w.\-/$]+):?\s+(.*)$")
BLOCK = re.compile(r"blk_-?\d+")
TRACE_ID = re.compile(r"\b(?:req|trace|request_id|trace_id|order|job)=([\w\-]+)", re.I)
MASKS = [
    (BLOCK, "<BLK>"),
    (re.compile(r"\b(?:req|trace|request_id|trace_id|order|job)=[\w\-]+", re.I), "<ID>"),
    (re.compile(r"/?\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?"), "<IP>"),
    (re.compile(r"(?:/[\w.\-]+){2,}"), "<PATH>"),
    (re.compile(r"\b0x[0-9a-f]+\b|\b[0-9a-f]{12,}\b", re.I), "<HEX>"),
    (re.compile(r"\d+(?:\.\d+)?"), "<N>"),
]


def _load_hdfs_templates():
    path = Path(__file__).parent / "data" / "hdfs_templates.csv"
    rows = list(csv.DictReader(path.open()))
    compiled = {}
    for r in rows:
        parts = [re.escape(p) for p in r["EventTemplate"].split("[*]") if p]
        compiled[r["EventId"]] = (re.compile(".*?".join(parts)), r["EventTemplate"].replace("[*]", " <*> ").strip())
    # E6 ("... src: dest: of size") is the more specific form of E9.
    order = ["E6"] + [k for k in compiled if k != "E6"]
    return [(k, *compiled[k]) for k in order]


HDFS_TEMPLATES = _load_hdfs_templates()


@dataclass
class Event:
    line_no: int
    raw: str
    fmt: str
    ts_raw: str | None
    ts_utc: str | None
    ts_status: str  # ok | missing | invalid
    level: str | None
    service: str | None
    message: str
    template_id: str
    template: str
    keys: list[str] = field(default_factory=list)
    injection: bool = False


def template_of(message: str, hdfs: bool) -> tuple[str, str]:
    if hdfs:
        for tid, rx, text in HDFS_TEMPLATES:
            if rx.search(message):
                return tid, text
    masked = message
    for rx, token in MASKS:
        masked = rx.sub(token, masked)
    return "T" + hashlib.sha1(masked.encode("utf-8", "replace")).hexdigest()[:8], masked


def _to_utc(dt: datetime, tz: ZoneInfo) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def parse_line(line_no: int, raw: str, tz: ZoneInfo) -> Event:
    m = HDFS_LINE.match(raw)
    if m:
        date, clock, _pid, level, service, message = m.groups()
        ts_raw = f"{date} {clock}"
        try:
            ts, status = _to_utc(datetime.strptime(ts_raw, "%y%m%d %H%M%S"), tz), "ok"
        except ValueError:
            ts, status = None, "invalid"
        tid, template = template_of(message, True)
        keys = list(dict.fromkeys(BLOCK.findall(message)))
        return Event(line_no, raw, "hdfs", ts_raw, ts, status, level, service, message, tid, template, keys,
                     looks_like_injection(raw))
    m = GENERIC_LINE.match(raw)
    if m:
        ts_raw, level, service, message = m.groups()
        ts, status = None, "missing"
        if ts_raw:
            try:
                ts, status = _to_utc(datetime.fromisoformat(ts_raw.replace(",", ".")), tz), "ok"
            except ValueError:
                status = "invalid"
        level = {"WARNING": "WARN", "CRITICAL": "FATAL"}.get(level, level)
        tid, template = template_of(message, False)
        keys = list(dict.fromkeys(TRACE_ID.findall(message) + BLOCK.findall(message)))
        return Event(line_no, raw, "generic", ts_raw, ts, status, level, service, message, tid, template, keys,
                     looks_like_injection(raw))
    tid, template = template_of(raw, False)
    return Event(line_no, raw, "unparsed", None, None, "missing", None, None, raw, tid, template, [],
                 looks_like_injection(raw))
