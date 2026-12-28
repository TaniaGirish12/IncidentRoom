"""Builds the incident report from saved records and checks every citation."""
import json

from .db import now
from .knowledge import CATEGORIES
from .sanitize import clean

RANK = {"low": 0, "medium": 1, "high": 2}
DISCLAIMER = ("Causes below are possible explanations, not verified root causes. An anomaly score shows that a sequence is unusual; "
              "it does not show why. All corrective actions are simulated.")


class CitationError(RuntimeError):
    pass


def hypotheses(con, case_id: int) -> list[dict]:
    out = []
    for h in con.execute("SELECT * FROM hypotheses WHERE case_id=? ORDER BY id", (case_id,)).fetchall():
        versions = []
        for v in con.execute("SELECT * FROM hypothesis_versions WHERE hypothesis_id=? ORDER BY version", (h["id"],)).fetchall():
            v = dict(v)
            v["supporting"], v["contradicting"] = json.loads(v["supporting"]), json.loads(v["contradicting"])
            v["reviews"] = [{**dict(r), "objections": json.loads(r["objections"])} for r in con.execute("SELECT * FROM reviews WHERE version_id=? ORDER BY id", (v["id"],))]
            versions.append(v)
        cur = versions[-1]
        caps = [r["confidence_cap"] for r in cur["reviews"] if r["confidence_cap"]]
        shown = min(cur["confidence"], caps[-1] if caps else "medium", key=RANK.get)  # never above the reviewer's cap
        against = sorted(set(cur["contradicting"]) | {n for r in cur["reviews"][-1:] for o in r["objections"] if o["code"] == "counter_evidence" for n in o["lines"]})
        out.append({"id": h["id"], "category": h["category"], "label": CATEGORIES[h["category"]].label, "status": h["status"],
                    "confidence": shown, "statement": cur["statement"], "uncertainty": cur["uncertainty"], "supporting": cur["supporting"],
                    "contradicting": against, "versions": versions})
    return out


def build(con, case_id: int) -> dict:
    case = dict(con.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone())
    src = dict(con.execute("SELECT * FROM sources WHERE id=?", (case["source_id"],)).fetchone())
    stats = json.loads(src["stats"])
    hyps = hypotheses(con, case_id)
    seqs = [dict(r) for r in con.execute("SELECT s.* FROM sequences s JOIN case_sequences cs ON cs.sequence_id=s.id WHERE cs.case_id=? ORDER BY s.score DESC", (case_id,))]
    keep = [h for h in hyps if h["status"] in ("plausible", "accepted")]
    unresolved = [h for h in hyps if h["status"] in ("unresolved", "proposed")]
    rejected = [h for h in hyps if h["status"] == "rejected"]
    cited = sorted({n for h in hyps for v in h["versions"][-1:] for n in v["supporting"]} | {n for h in hyps for n in h["contradicting"]})
    own = [r["line_no"] for r in con.execute(
        "SELECT DISTINCT e.line_no FROM events e JOIN sequence_events se ON se.event_id=e.id JOIN case_sequences cs ON cs.sequence_id=se.sequence_id WHERE cs.case_id=? AND e.level IN('WARN','ERROR','FATAL') AND e.duplicate_of IS NULL ORDER BY e.line_no LIMIT 30", (case_id,))]
    stored = {r["line_no"]: dict(r) for r in con.execute("SELECT * FROM events WHERE source_id=?", (src["id"],))}
    unknown = [n for n in cited if n not in stored]
    # A rejected claim may cite an invented line. It is named as such and never shown as evidence.
    kept_lines = {n for h in keep + unresolved for n in h["supporting"] + h["contradicting"]}
    if kept_lines & set(unknown):
        raise CitationError("A retained explanation cites a line that does not exist.")
    lines = sorted((set(cited) | set(own)) - set(unknown))
    observations = [{"line_no": n, "event_id": stored[n]["id"], "time": stored[n]["ts_utc"], "time_raw": stored[n]["ts_raw"], "service": stored[n]["service"],
                     "level": stored[n]["level"], "text": clean(stored[n]["raw"]), "injection": bool(stored[n]["injection"])} for n in lines]
    limits = ["Detection basis: " + "; ".join(sorted({s["basis"] for s in seqs})) + "."]
    undated = [n for n in lines if stored[n]["ts_status"] != "ok"]
    if undated:
        limits.append(f"{len(undated)} cited line(s) have no valid timestamp, so their order is known only from the file: " + ", ".join(f"L{n}" for n in undated) + ".")
    if any(stored[n]["fmt"] == "hdfs" for n in lines):
        limits.append(f"The log does not record a time zone. Times assume {src['timezone']}, as chosen at import.")
    if stats["duplicates"]:
        limits.append(f"{stats['duplicates']} exact duplicate line(s) in the import were counted once.")
    if stats["outside_window"]:
        limits.append(f"{stats['outside_window']} line(s) outside the import window were not examined.")
    if stats["injection_like"]:
        limits.append(f"{stats['injection_like']} line(s) contain instruction-like text. They were withheld from the agents.")
    if not keep:
        limits.append("The available evidence does not support any specific cause.")
    checks = [{"cause": h["label"], "check": c} for h in keep + unresolved for c in CATEGORIES[h["category"]].checks]
    if not keep and not unresolved:
        checks.append({"cause": "Unknown", "check": "Collect the missing logs for this period from the affected services"})
    brief = lambda h: {k: h[k] for k in ("id", "category", "label", "status", "confidence", "statement", "uncertainty", "supporting", "contradicting")} | {  # noqa: E731
        "objections": [{"by": r["reviewer"], "code": o["code"], "message": o["message"], "lines": o["lines"]} for v in h["versions"] for r in v["reviews"] for o in r["objections"]],
        "decisions": [{"by": r["reviewer"], "verdict": r["verdict"], "reason": r["comment"]} for v in h["versions"] for r in v["reviews"] if r["comment"]],
        "revisions": len(h["versions"])}
    return {"disclaimer": DISCLAIMER, "generated": now(),
            "case": {"id": case_id, "title": case["title"], "status": case["status"], "created": case["created"]},
            "source": {k: src[k] for k in ("name", "sha256", "timezone", "window_start", "window_end")} | {"stats": stats},
            "anomalies": [{"key": s["key"], "score": s["score"], "basis": s["basis"], "reasons": json.loads(s["reasons"]), "first": s["first_ts"], "last": s["last_ts"], "events": s["n"]} for s in seqs],
            "observations": observations, "explanations": [brief(h) for h in keep], "unresolved": [brief(h) for h in unresolved], "rejected": [brief(h) for h in rejected],
            "confidence_limits": limits, "next_checks": checks,
            "remediations": [dict(r) for r in con.execute("SELECT action,expected,status,outcome FROM remediations WHERE case_id=? ORDER BY id", (case_id,))],
            "searches": [dict(r) for r in con.execute("SELECT round,strategy,reason,found,new FROM searches WHERE case_id=? ORDER BY id", (case_id,))]}


def save(con, case_id: int) -> int:
    body = build(con, case_id)
    version = con.execute("SELECT COALESCE(MAX(version),0)+1 v FROM reports WHERE case_id=?", (case_id,)).fetchone()["v"]
    con.execute("INSERT INTO reports(case_id,version,body,created) VALUES(?,?,?,?)", (case_id, version, json.dumps(body), now()))
    return version


def _refs(nums):
    return ", ".join(f"[L{n}](#l{n})" for n in nums) or "none"


def _md(text) -> str:
    """Escape text that came from a log, a person or a model."""
    text = " ".join(clean(str(text)).split())
    for ch in "\\`*_[]<>|#":
        text = text.replace(ch, "\\" + ch)
    return text


def markdown(body: dict, version: int) -> str:
    s, out = body["source"], []
    add = out.append
    add(f"# Incident report: {_md(body['case']['title'])}\n")
    add(f"Case {body['case']['id']} · report version {version} · generated {body['generated']}\n")
    add(f"> {body['disclaimer']}\n")
    add("## Detected anomaly\n")
    for a in body["anomalies"]:
        add(f"- **{_md(a['key'])}**: score {a['score']:.2f}, {a['events']} events, {a['first'] or 'no time'} to {a['last'] or 'no time'}. Basis: {a['basis']}." + ("".join(f"\n  - {_md(r)}" for r in a["reasons"])))
    for title, key, empty in (("Competing explanations", "explanations", "No explanation is supported by the evidence."), ("Unresolved hypotheses", "unresolved", "None."), ("Rejected hypotheses", "rejected", "None.")):
        add(f"\n## {title}\n")
        if not body[key]:
            add(empty)
        for h in body[key]:
            add(f"### {h['label']}\n\n{_md(h['statement'])}\n")
            add(f"- Status: {h['status']}" + (" by a human reviewer; still not a verified root cause" if h["status"] == "accepted" else ""))
            add(f"- Confidence: {h['confidence']}\n- Supporting lines: {_refs(h['supporting'])}\n- Lines against: {_refs(h['contradicting'])}\n- Still unknown: {_md(h['uncertainty'])}")
            for x in h["decisions"]:
                add(f"- Decision by {_md(x['by'])}: {x['verdict']}. {_md(x['reason'])}")
            for o in h["objections"]:
                add(f"- Objection ({_md(o['by'])}): {_md(o['message'])}" + (f" {_refs(o['lines'])}" if o["lines"] else ""))
            add("")
    add("\n## Confidence limits\n")
    out += [f"- {_md(x)}" for x in body["confidence_limits"]]
    add("\n## Suggested next checks (simulated)\n")
    out += [f"- {c['check']} ({c['cause']})" for c in body["next_checks"]]
    add("\n## Simulated remediation\n")
    out += [f"- {r['action']}. Expected: {r['expected']}. Status: {r['status']}." for r in body["remediations"]] or ["None proposed."]
    add("\n## Evidence searches\n")
    out += [f"- Round {x['round']}, {x['strategy']}: {_md(x['reason'])}. Found {x['found']}, new {x['new']}." for x in body["searches"]]
    add("\n## Log lines\n")
    add(f"Source `{_md(s['name'])}`, SHA-256 `{s['sha256']}`, time zone {s['timezone']}.\n")
    for o in body["observations"]:
        # Indented code keeps log text from being read as Markdown or HTML.
        add(f"<a id=\"l{o['line_no']}\"></a>**L{o['line_no']}** (event {o['event_id']})" + (" instruction-like text, untrusted" if o["injection"] else "") + f"\n\n    {o['text']}\n")
    return "\n".join(out) + "\n"
