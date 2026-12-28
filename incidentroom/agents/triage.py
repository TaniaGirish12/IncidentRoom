"""Triage agent. In: case and sequences. Out: the lines to start from and why they are unusual."""
import json
from datetime import datetime, timedelta

from ..contracts import TriageInput, TriageOutput
from ..detect import ALARM

MAX_FOCUS = 60
SEVERE = ("WARN", "ERROR", "FATAL")


def rank_focus(events: list[dict]) -> list[int]:
    """Keep every alarm line first, then the start and end of the sequence."""
    if len(events) <= MAX_FOCUS:
        return sorted(e["line_no"] for e in events)
    alarm = [e for e in events if (e["level"] in SEVERE or ALARM.search(e["message"])) and not e["duplicate_of"]]
    chosen = {e["line_no"] for e in alarm[: MAX_FOCUS - 20]}
    for e in events[:10] + events[-10:] + events:
        if len(chosen) >= MAX_FOCUS:
            break
        chosen.add(e["line_no"])
    return sorted(chosen)


def run(con, inp: TriageInput) -> TriageOutput:
    marks = ",".join("?" * len(inp.sequence_ids))
    seqs = [dict(r) for r in con.execute(f"SELECT * FROM sequences WHERE id IN ({marks})", inp.sequence_ids)]
    linked = []
    windows = [s for s in seqs if s["kind"] == "service window" and s["first_ts"]]
    if windows:
        lo = min(datetime.fromisoformat(s["first_ts"]) for s in windows) - timedelta(minutes=10)
        hi = max(datetime.fromisoformat(s["last_ts"]) for s in windows) + timedelta(minutes=10)
        for r in con.execute("SELECT * FROM sequences WHERE source_id=? AND kind='service window' AND flagged=1", (seqs[0]["source_id"],)):
            if r["id"] in inp.sequence_ids or not r["first_ts"]:
                continue
            if datetime.fromisoformat(r["first_ts"]) <= hi and datetime.fromisoformat(r["last_ts"]) >= lo:
                linked.append(dict(r))
    everything = seqs + linked
    marks = ",".join("?" * len(everything))
    events = [dict(r) for r in con.execute(
        f"SELECT DISTINCT e.* FROM events e JOIN sequence_events se ON se.event_id=e.id WHERE se.sequence_id IN ({marks}) ORDER BY e.line_no",
        [s["id"] for s in everything])]
    findings = [f"{s['key']}: score {s['score']:.2f}" + (". " + "; ".join(json.loads(s["reasons"])) if json.loads(s["reasons"]) else "") for s in everything]
    return TriageOutput(focus_lines=rank_focus(events), linked_sequence_ids=[s["id"] for s in linked],
                        findings=findings, basis=sorted({s["basis"] for s in everything}))
