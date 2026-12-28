"""Validate and import a log file. The original bytes are stored untouched."""
import hashlib
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import detect
from .db import DB, audit, now
from .parsing import parse_line

GAP = timedelta(minutes=10)


class ImportRefused(ValueError):
    """The file or its options cannot be used. The message is shown to the user."""


def _bound(value: str | None, tz: ZoneInfo, label: str) -> str | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        raise ImportRefused(f"The {label} time is not a valid date and time.") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def import_log(db: DB, settings, *, name: str, data: bytes, tz_name: str, user: dict, start=None, end=None) -> int:
    name = os.path.basename(name or "").strip()[:120] or "log"
    if not data.strip():
        raise ImportRefused("The file is empty.")
    if len(data) > settings.max_upload_bytes:
        raise ImportRefused(f"The file is larger than the {settings.max_upload_bytes / 1e6:g} MB limit. Import a shorter extract.")
    if b"\0" in data:
        raise ImportRefused("This looks like a binary file. Import a plain-text log.")
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ImportRefused(f"'{tz_name}' is not a known time zone. Use a name such as UTC or Europe/Berlin.") from None
    lo, hi = _bound(start, tz, "start"), _bound(end, tz, "end")
    if lo and hi and lo > hi:
        raise ImportRefused("The start time is after the end time.")
    text = data.decode("utf-8", "replace")
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    if len(lines) > settings.max_lines + 1:
        raise ImportRefused(f"The file has {len(lines):,} lines; the limit is {settings.max_lines:,}. Import a shorter extract.")

    events, outside, seen = [], 0, {}
    for no, raw in enumerate(lines, 1):
        if not raw.strip():
            continue
        ev = parse_line(no, raw, tz)
        # A line without a time cannot be shown to lie outside the window, so it stays.
        if ev.ts_utc and ((lo and ev.ts_utc < lo) or (hi and ev.ts_utc > hi)):
            outside += 1
            continue
        events.append((ev, seen.get(raw)))
        seen.setdefault(raw, no)
    if not any(e.fmt != "unparsed" for e, _ in events):
        raise ImportRefused("No log line falls inside the chosen time window." if outside else
                            "No line matches a supported format. Use HDFS logs, or lines such as '2026-03-02T10:15:03Z ERROR service message'.")

    sha = hashlib.sha256(data).hexdigest()
    raw_dir = db.dir / "raw"
    raw_dir.mkdir(exist_ok=True)
    path = raw_dir / f"{sha}.log"
    if not path.exists():
        path.write_bytes(data)
        path.chmod(0o444)
    stats = {"lines": sum(bool(x.strip()) for x in lines), "imported": len(events), "outside_window": outside,
             "unparsed": sum(e.fmt == "unparsed" for e, _ in events),
             "missing_timestamps": sum(e.ts_status == "missing" for e, _ in events),
             "invalid_timestamps": sum(e.ts_status == "invalid" for e, _ in events),
             "duplicates": sum(d is not None for _, d in events),
             "injection_like": sum(e.injection for e, _ in events),
             "undecodable_characters": text.count("\ufffd") if b"\xef\xbf\xbd" not in data else 0}
    with db.tx() as con:
        sid = con.execute("INSERT INTO sources(name,sha256,bytes,timezone,window_start,window_end,stats,imported_by,created) VALUES(?,?,?,?,?,?,?,?,?)",
                          (name, sha, len(data), tz_name, lo, hi, json.dumps(stats), user["id"], now())).lastrowid
        rows = []
        for ev, dup in events:
            eid = con.execute("INSERT INTO events(source_id,line_no,raw,fmt,ts_raw,ts_utc,ts_status,level,service,message,template_id,template,injection,duplicate_of) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              (sid, ev.line_no, ev.raw, ev.fmt, ev.ts_raw, ev.ts_utc, ev.ts_status, ev.level, ev.service, ev.message, ev.template_id, ev.template, int(ev.injection), dup)).lastrowid
            rows.append((eid, ev, dup))
        _build_sequences(con, sid, rows)
        audit(con, None, user["name"], "import", source_id=sid, sha256=sha, **stats)
    return sid


def _build_sequences(con, sid: int, rows: list) -> None:
    """HDFS lines group by block. Other lines group by service, split at long gaps."""
    blocks, windows, last, idx = defaultdict(list), defaultdict(list), {}, Counter()
    for eid, ev, dup in rows:
        if ev.fmt == "hdfs":
            for k in ev.keys:
                blocks[k].append((eid, ev, dup))
            if ev.keys:
                continue
        svc = ev.service or "unparsed lines"
        if ev.ts_utc:
            t = datetime.fromisoformat(ev.ts_utc)
            if svc in last and abs(t - last[svc]) > GAP:
                idx[svc] += 1
            last[svc] = t
        windows[(svc, idx[svc])].append((eid, ev, dup))
    # Exact duplicates are one observation, so they do not raise a score.
    freq = Counter(ev.template_id for _, ev, dup in rows if dup is None)
    thr = detect.model()["threshold"]
    out = []
    for key, items in blocks.items():
        trace = [ev.template_id for _, ev, dup in items if dup is None]
        score, top = detect.score_hdfs(trace)
        reasons = [detect.describe_feature(f, trace) for f, _ in top]
        out.append((key, "block", items, score, score >= thr, "classifier trained on LogHub labels", reasons))
    for (svc, i), items in windows.items():
        uniq = [{"level": ev.level, "message": ev.message, "template_id": ev.template_id} for _, ev, dup in items if dup is None]
        score, reasons = detect.score_generic(uniq, freq)
        out.append((f"{svc} #{i + 1}", "service window", items, score, score >= detect.GENERIC_THRESHOLD, "severity and repetition rules, no labels", reasons))
    for key, kind, items, score, flagged, basis, reasons in out:
        ts = sorted(ev.ts_utc for _, ev, _ in items if ev.ts_utc)
        qid = con.execute("INSERT INTO sequences(source_id,key,kind,first_ts,last_ts,n,score,flagged,basis,reasons) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          (sid, key, kind, ts[0] if ts else None, ts[-1] if ts else None, len(items), round(score, 4), int(flagged), basis, json.dumps(reasons))).lastrowid
        con.executemany("INSERT INTO sequence_events VALUES(?,?)", [(qid, e) for e, _, _ in items])
