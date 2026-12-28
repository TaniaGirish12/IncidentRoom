"""Evidence agent. In: a named search. Out: line numbers, and which of them are new.

Every search has a signature. A case never runs the same signature twice, so a
rejected hypothesis always leads to a search that is really different.
"""
import hashlib
import json
import re
from datetime import datetime, timedelta

from ..contracts import SearchRequest, SearchResult
from ..knowledge import CATEGORIES, CHANGE, HEALTHY

LIMIT = 40
SEVERE = ("WARN", "ERROR", "FATAL")
IP = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")


class RepeatedSearch(ValueError):
    pass


def signature(req: SearchRequest) -> str:
    return hashlib.sha256(json.dumps([req.strategy, req.params], sort_keys=True).encode()).hexdigest()[:16]


def _when(e):
    return datetime.fromisoformat(e["ts_utc"]) if e["ts_utc"] else None


def _span(focus):
    """Time span of the problem: alarm lines if there are any, otherwise all focus lines."""
    dated = [e for e in focus if e["ts_utc"]]
    core = [e for e in dated if e["level"] in SEVERE] or dated
    return (min(map(_when, core)), max(map(_when, core))) if core else (None, None)


def _time_neighbourhood(events, focus, p):
    lo, hi = _span(focus)
    if lo is None:
        return []
    pad = timedelta(minutes=p["minutes"])
    return [e for e in events if e["ts_utc"] and lo - pad <= _when(e) <= hi + pad
            and (e["level"] in SEVERE or CHANGE.search(e["message"]) or (e["fmt"] != "hdfs" and HEALTHY.search(e["message"])))]


def _preceding_changes(events, focus, p):
    lo, _ = _span(focus)
    return [e for e in events if CHANGE.search(e["message"]) and
            (lo is None or not e["ts_utc"] or lo - timedelta(hours=p["hours"]) <= _when(e) <= lo + timedelta(hours=1))]


def _counter_evidence(events, focus, p):
    rx = CATEGORIES[p["category"]].counter
    planned = CATEGORIES["operator_or_planned_action"].direct
    keys = _focus_blocks(focus)
    return [e for e in events if ((rx and rx.search(e["message"])) or planned.search(e["message"]))
            and (e["fmt"] != "hdfs" or any(k in e["message"] for k in keys))]


def _category_signals(events, focus, p):
    c = CATEGORIES[p["category"]]
    return [e for e in events if any(r and r.search(e["message"]) for r in (c.direct, c.symptom))]


def _repeat_pattern(events, focus, p):
    wanted = {e["template_id"] for e in focus if e["level"] in SEVERE}
    return [e for e in events if e["template_id"] in wanted]


def _shared_host(events, focus, p):
    hosts = {ip for e in focus if e["level"] in SEVERE for ip in IP.findall(e["message"])}
    return [e for e in events if e["level"] in SEVERE and hosts & set(IP.findall(e["message"]))]


def _undated_lines(events, focus, p):
    services = {e["service"] for e in focus}
    return [e for e in events if e["ts_status"] != "ok" and (e["service"] in services or e["fmt"] == "unparsed")]


def _same_service(events, focus, p):
    services = {e["service"] for e in focus if e["level"] in SEVERE}
    return [e for e in events if e["service"] in services and e["fmt"] != "hdfs"]


def _focus_blocks(focus):
    from collections import Counter
    from ..parsing import BLOCK
    counts = Counter(k for e in focus for k in BLOCK.findall(e["message"]))
    return {k for k, n in counts.items() if n == max(counts.values())} if counts else set()


STRATEGIES = {
    "time_neighbourhood": _time_neighbourhood, "preceding_changes": _preceding_changes,
    "counter_evidence": _counter_evidence, "category_signals": _category_signals,
    "repeat_pattern": _repeat_pattern, "shared_host": _shared_host,
    "undated_lines": _undated_lines, "same_service": _same_service,
}

# After a person rejects a cause, look in places the agents have not looked yet.
FEEDBACK = [
    SearchRequest(strategy="preceding_changes", params={"hours": 24}, reason="Look for changes before the first error"),
    SearchRequest(strategy="same_service", reason="Read the affected services' other lines"),
    SearchRequest(strategy="shared_host", reason="Look for other trouble on the same hosts"),
    SearchRequest(strategy="undated_lines", reason="Check lines that have no timestamp"),
    SearchRequest(strategy="repeat_pattern", reason="See whether the pattern occurs elsewhere"),
    SearchRequest(strategy="time_neighbourhood", params={"minutes": 60}, reason="Widen the time window to one hour"),
    SearchRequest(strategy="time_neighbourhood", params={"minutes": 360}, reason="Widen the time window to six hours"),
]


def run(events: list[dict], focus: list[dict], known: set[int], used: set[str], req: SearchRequest) -> SearchResult:
    sig = signature(req)
    if sig in used:
        raise RepeatedSearch(req.strategy)
    if req.strategy not in STRATEGIES:
        raise ValueError(f"Unknown search strategy {req.strategy}")
    hits = [e["line_no"] for e in STRATEGIES[req.strategy](events, focus, req.params) if not e["duplicate_of"]][:LIMIT]
    return SearchResult(strategy=req.strategy, signature=sig, found=hits, new=[n for n in hits if n not in known])
