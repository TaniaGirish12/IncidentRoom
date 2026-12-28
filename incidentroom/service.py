"""Case rules: who may do what, and what each action changes."""
import hashlib
import hmac
import json
import secrets
import time

from . import report
from .agents import evidence, reviewer
from .contracts import Draft, ReviewInput
from .db import DB, audit, now
from .knowledge import CATEGORIES
from .orchestrator import affected_services, save_draft, to_line

SESSION_SECONDS = 12 * 3600
DEMO_USERS = [("ana", "analyst"), ("ravi", "reviewer"), ("vera", "viewer")]


class Problem(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


# ---- users ------------------------------------------------------------
def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def create_user(db: DB, name: str, role: str, password: str) -> dict:
    salt = secrets.token_bytes(16)
    with db.tx() as con:
        con.execute("INSERT INTO users(name,role,salt,hash) VALUES(?,?,?,?)", (name, role, salt, _hash(password, salt)))
    return db.one("SELECT id,name,role FROM users WHERE name=?", name)


def seed_demo_users(db: DB, password: str) -> None:
    for name, role in DEMO_USERS:
        if not db.one("SELECT 1 FROM users WHERE name=?", name):
            create_user(db, name, role, password)


def login(db: DB, name: str, password: str) -> str | None:
    u = db.one("SELECT * FROM users WHERE name=?", name)
    salt = u["salt"] if u else b"0" * 16
    if not hmac.compare_digest(_hash(password, salt), u["hash"] if u else b"") or not u:
        return None
    token = secrets.token_urlsafe(32)
    with db.tx() as con:
        con.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
        con.execute("INSERT INTO sessions VALUES(?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), u["id"], time.time() + SESSION_SECONDS))
    return token


def session_user(db: DB, token: str | None) -> dict | None:
    if not token:
        return None
    return db.one("SELECT u.id,u.name,u.role FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>?",
                  hashlib.sha256(token.encode()).hexdigest(), time.time())


# ---- access -----------------------------------------------------------
def visible_cases(db: DB, user: dict) -> list[dict]:
    sql = "SELECT c.*, u.name owner, s.name source_name FROM cases c JOIN users u ON u.id=c.owner_id JOIN sources s ON s.id=c.source_id"
    if user["role"] == "reviewer":
        return db.all(sql + " ORDER BY c.updated DESC, c.id DESC")
    return db.all(sql + " WHERE c.owner_id=? OR c.id IN (SELECT case_id FROM case_members WHERE user_id=?) ORDER BY c.updated DESC, c.id DESC", user["id"], user["id"])


def access(db: DB, user: dict, case_id: int, need: str = "read") -> dict:
    """Return the case, or 404 if the user may not know it exists, or 403 if read-only."""
    case = db.one("SELECT * FROM cases WHERE id=?", case_id)
    member = db.one("SELECT permission FROM case_members WHERE case_id=? AND user_id=?", case_id, user["id"])
    if not case or not (user["role"] == "reviewer" or case["owner_id"] == user["id"] or member):
        raise Problem(404, "Case not found.")
    can_edit = user["role"] == "reviewer" or (user["role"] == "analyst" and (case["owner_id"] == user["id"] or (member and member["permission"] == "edit")))
    if need == "edit" and not can_edit:
        raise Problem(403, "You can read this case but not change it.")
    if need == "review" and user["role"] != "reviewer":
        raise Problem(403, "Only a reviewer can do this.")
    case["can_edit"], case["can_review"] = bool(can_edit), user["role"] == "reviewer"
    return case


def idle(db: DB, case_id: int) -> None:
    if db.one("SELECT 1 FROM runs WHERE case_id=? AND status NOT IN('completed','abandoned')", case_id):
        raise Problem(409, "An investigation run is not finished. Wait for it, or resume it first.")


# ---- cases ------------------------------------------------------------
def create_case(db: DB, settings, user: dict, source_id: int, title: str, sequence_ids: list[int]) -> int:
    title = " ".join(title.split())
    if not title:
        raise Problem(422, "Give the case a title.")
    if not sequence_ids or len(sequence_ids) > 10:
        raise Problem(422, "Choose between 1 and 10 sequences.")
    ids = sorted(set(sequence_ids))
    found = db.all(f"SELECT id FROM sequences WHERE source_id=? AND id IN ({','.join('?' * len(ids))})", source_id, *ids)
    if len(found) != len(ids):
        raise Problem(422, "Every sequence must belong to the chosen log.")
    with db.tx() as con:
        cid = con.execute("INSERT INTO cases(title,source_id,status,owner_id,budget_calls,budget_tokens,budget_usd,created,updated) VALUES(?,?,'new',?,?,?,?,?,?)",
                          (title[:200], source_id, user["id"], settings.budget_calls, settings.budget_tokens, settings.budget_usd, now(), now())).lastrowid
        con.executemany("INSERT INTO case_sequences VALUES(?,?)", [(cid, i) for i in ids])
        audit(con, cid, user["name"], "case_created", source_id=source_id, sequences=ids)
    return cid


def set_status(db: DB, user: dict, case_id: int, status: str, reason: str) -> None:
    access(db, user, case_id, "edit")
    idle(db, case_id)
    reason = reason.strip()
    if not reason:
        raise Problem(422, "Give a reason for the status change.")
    with db.tx() as con:
        con.execute("UPDATE cases SET status=?, status_reason=?, updated=? WHERE id=?", (status, reason[:1000], now(), case_id))
        audit(con, case_id, user["name"], "status_changed", status=status, reason=reason[:1000])
        if con.execute("SELECT 1 FROM reports WHERE case_id=?", (case_id,)).fetchone():
            report.save(con, case_id)


def _hyp(db: DB, user: dict, hyp_id: int) -> dict:
    h = db.one("SELECT * FROM hypotheses WHERE id=?", hyp_id)
    if not h:
        raise Problem(404, "Hypothesis not found.")
    access(db, user, h["case_id"])  # hides cases the user cannot see
    access(db, user, h["case_id"], "review")
    return h


def decide(db: DB, orch, user: dict, hyp_id: int, action: str, reason: str, statement=None, confidence=None, uncertainty=None, lines=None) -> dict:
    h = _hyp(db, user, hyp_id)
    cid, reason = h["case_id"], reason.strip()
    idle(db, cid)
    if not reason:
        raise Problem(422, "Give a reason. It is stored with the decision.")
    last = db.one("SELECT * FROM hypothesis_versions WHERE hypothesis_id=? ORDER BY version DESC LIMIT 1", hyp_id)
    supporting = sorted(set(lines)) if lines is not None else json.loads(last["supporting"])

    if action == "reject":
        with db.tx() as con:
            _review(con, last["id"], user, "rejected", reason, [], None)
            con.execute("UPDATE hypotheses SET status='rejected' WHERE id=?", (hyp_id,))
            con.execute("UPDATE remediations SET status='withdrawn', updated=? WHERE hypothesis_id=? AND status='proposed'", (now(), hyp_id))
            audit(con, cid, user["name"], "hypothesis_rejected", hypothesis=h["category"], reason=reason)
            used = {r["signature"] for r in con.execute("SELECT signature FROM searches WHERE case_id=?", (cid,))}
            fresh = [r for r in evidence.FEEDBACK if evidence.signature(r) not in used][:2]
            if not fresh:
                report.save(con, cid)
                audit(con, cid, "system", "no_search_left")
        if not fresh:
            return {"message": "Rejected. Every search strategy has been used on this case, so no new run was started."}
        run = orch.start(cid, user["name"], kind="feedback", state={
            "excluded": [h["category"]], "pending": [r.model_dump() for r in fresh], "objections": [f"A reviewer rejected '{CATEGORIES[h['category']].label}': {reason}"]})
        return {"message": "Rejected. New searches started: " + " and ".join(r.strategy.replace("_", " ") for r in fresh) + ".", "run_id": run}

    # Accept and revise go through the same checks as an agent's draft.
    ev = {e["line_no"]: e for e in db.all("SELECT e.* FROM events e JOIN cases c ON c.source_id=e.source_id WHERE c.id=?", cid)}
    if [n for n in supporting if n not in ev]:
        raise Problem(422, "These lines are not in the imported log: " + ", ".join(str(n) for n in supporting if n not in ev))
    in_case = {r["line_no"] for r in db.all("SELECT e.line_no FROM case_evidence ce JOIN events e ON e.id=ce.event_id WHERE ce.case_id=?", cid)}
    contradicting = [n for n in json.loads(last["contradicting"]) if n not in supporting]
    try:
        draft = Draft(category=h["category"], statement=(statement or last["statement"]).strip(), supporting=supporting, contradicting=contradicting,
                      confidence=confidence or last["confidence"], uncertainty=(uncertainty or last["uncertainty"]).strip())
    except ValueError:
        raise Problem(422, "The statement needs 10 to 600 characters, and at most 60 supporting lines.") from None
    check = reviewer.run(ReviewInput(draft=draft, evidence=[to_line(ev[n]) for n in sorted(in_case | set(supporting))], affected_services=affected_services(db, cid)))
    blocking = [o for o in check.objections if o.code in ("overclaim", "no_citation", "unknown_citation")]
    if blocking:
        raise Problem(422, " ".join(o.message for o in blocking))
    changed = action == "revise" or supporting != json.loads(last["supporting"])
    with db.tx() as con:
        con.executemany("INSERT OR IGNORE INTO case_evidence(case_id,event_id,added_by,created) VALUES(?,?,?,?)", [(cid, ev[n]["id"], user["name"], now()) for n in supporting])
        if changed:
            save_draft(con, cid, draft, last["round"], user["name"])
        vid = con.execute("SELECT id FROM hypothesis_versions WHERE hypothesis_id=? ORDER BY version DESC LIMIT 1", (hyp_id,)).fetchone()["id"]
        _review(con, vid, user, "accepted" if action == "accept" else "revised", reason, check.objections, check.confidence_cap)
        con.execute("UPDATE hypotheses SET status=? WHERE id=?", ("accepted" if action == "accept" else "plausible", hyp_id))
        c = CATEGORIES[h["category"]]
        con.execute("INSERT INTO remediations(case_id,hypothesis_id,action,expected,status,updated) VALUES(?,?,?,?,'proposed',?) ON CONFLICT(case_id,action) DO UPDATE SET status='proposed' WHERE status='withdrawn'",
                    (cid, hyp_id, c.remedy, c.expected, now()))
        audit(con, cid, user["name"], f"hypothesis_{action}ed" if action == "accept" else "hypothesis_revised", hypothesis=h["category"], reason=reason, lines=supporting)
        report.save(con, cid)
        con.execute("UPDATE cases SET updated=? WHERE id=?", (now(), cid))
    return {"message": "Accepted as the working explanation. It is still not a verified root cause." if action == "accept" else "Revision saved as a new version."}


def propose(db: DB, user: dict, case_id: int, category: str, statement: str, uncertainty: str, lines: list[int]) -> dict:
    """A person's own hypothesis. The review agent checks it like any other."""
    case = access(db, user, case_id, "edit")
    idle(db, case_id)
    if db.one("SELECT 1 FROM hypotheses WHERE case_id=? AND category=?", case_id, category):
        raise Problem(409, "This cause is already on the case. A reviewer can revise it.")
    ev = {e["line_no"]: e for e in db.all("SELECT * FROM events WHERE source_id=?", case["source_id"])}
    missing = [n for n in lines if n not in ev]
    if missing or not lines:
        raise Problem(422, "These lines are not in the imported log: " + ", ".join(map(str, missing)) if missing else "Name at least one supporting line.")
    try:
        draft = Draft(category=category, statement=statement.strip(), supporting=sorted(set(lines)), confidence="low", uncertainty=uncertainty.strip())
    except ValueError:
        raise Problem(422, "The statement needs 10 to 600 characters, and the open question at least 5.") from None
    known = {r["line_no"] for r in db.all("SELECT e.line_no FROM case_evidence ce JOIN events e ON e.id=ce.event_id WHERE ce.case_id=?", case_id)}
    check = reviewer.run(ReviewInput(draft=draft, evidence=[to_line(ev[n]) for n in sorted(known | set(lines))], affected_services=affected_services(db, case_id)))
    if any(o.code == "overclaim" for o in check.objections):
        raise Problem(422, "The wording claims certainty. Logs alone cannot verify a root cause.")
    # The catalogue cannot judge every human argument, so a doubt leaves it open for a reviewer.
    status = "plausible" if check.verdict == "plausible" else "unresolved"
    with db.tx() as con:
        con.executemany("INSERT OR IGNORE INTO case_evidence(case_id,event_id,added_by,created) VALUES(?,?,?,?)", [(case_id, ev[n]["id"], user["name"], now()) for n in lines])
        rnd = con.execute("SELECT COALESCE(MAX(round),0) r FROM searches WHERE case_id=?", (case_id,)).fetchone()["r"]
        hid = save_draft(con, case_id, draft, rnd, user["name"])
        vid = con.execute("SELECT id FROM hypothesis_versions WHERE hypothesis_id=?", (hid,)).fetchone()["id"]
        con.execute("INSERT INTO reviews(version_id,reviewer,verdict,confidence_cap,comment,objections,created) VALUES(?,'review agent',?,?,'',?,?)",
                    (vid, check.verdict, check.confidence_cap, json.dumps([o.model_dump() for o in check.objections]), now()))
        con.execute("UPDATE hypotheses SET status=? WHERE id=?", (status, hid))
        audit(con, case_id, user["name"], "hypothesis_proposed", hypothesis=category, lines=sorted(set(lines)))
        if con.execute("SELECT 1 FROM reports WHERE case_id=?", (case_id,)).fetchone():
            report.save(con, case_id)
    return {"id": hid, "message": "Added. The review agent found it plausible." if status == "plausible" else "Added as unresolved. See the review agent's objections."}


def _review(con, version_id, user, verdict, comment, objections, cap):
    con.execute("INSERT INTO reviews(version_id,reviewer,verdict,confidence_cap,comment,objections,created) VALUES(?,?,?,?,?,?,?)",
                (version_id, user["name"], verdict, cap, comment[:1000], json.dumps([o.model_dump() for o in objections]), now()))


def attach(db: DB, user: dict, case_id: int, line_no: int, note: str) -> None:
    case = access(db, user, case_id, "edit")
    ev = db.one("SELECT id FROM events WHERE source_id=? AND line_no=?", case["source_id"], line_no)
    if not ev:
        raise Problem(422, f"Line {line_no} is not in the imported log.")
    with db.tx() as con:
        cur = con.execute("INSERT OR IGNORE INTO case_evidence VALUES(?,?,?,?,?)", (case_id, ev["id"], user["name"], note.strip()[:500] or None, now()))
        if cur.rowcount:
            audit(con, case_id, user["name"], "evidence_attached", line=line_no)


def simulate(db: DB, user: dict, case_id: int, rem_id: int) -> None:
    access(db, user, case_id, "edit")
    with db.tx() as con:
        r = con.execute("SELECT * FROM remediations WHERE id=? AND case_id=?", (rem_id, case_id)).fetchone()
        if not r:
            raise Problem(404, "Proposal not found.")
        if r["status"] != "proposed":
            raise Problem(409, "Only an open proposal can be simulated.")
        con.execute("UPDATE remediations SET status='simulated', outcome=?, updated=? WHERE id=?",
                    (f"Simulation only. Assumed result: {r['expected'][0].lower() + r['expected'][1:]}. No system was contacted or changed.", now(), rem_id))
        audit(con, case_id, user["name"], "remediation_simulated", proposal=r["action"])
        report.save(con, case_id)


def dashboard(db: DB, user: dict) -> dict:
    cases = visible_cases(db, user)
    ids = [c["id"] for c in cases] or [0]
    marks = ",".join("?" * len(ids))
    status = {}
    for c in cases:
        status[c["status"]] = status.get(c["status"], 0) + 1
    closed = status.get("resolved", 0) + status.get("false_alarm", 0)
    days = {}
    for c in cases:
        d = days.setdefault(c["created"][:10], {"day": c["created"][:10], "cases": 0, "false_alarms": 0})
        d["cases"] += 1
        d["false_alarms"] += c["status"] == "false_alarm"
    hyps = {r["status"]: r["n"] for r in db.all(f"SELECT status, COUNT(*) n FROM hypotheses WHERE case_id IN ({marks}) GROUP BY status", *ids)}
    spend = db.one(f"SELECT COALESCE(SUM(cost_usd),0) usd, COALESCE(SUM(tokens_in+tokens_out),0) tokens FROM agent_messages WHERE case_id IN ({marks})", *ids)
    history = db.all(f"SELECT a.created, a.actor, a.action, a.case_id, c.title FROM audit_log a JOIN cases c ON c.id=a.case_id WHERE a.case_id IN ({marks}) ORDER BY a.id DESC LIMIT 25", *ids)
    return {"total": len(cases), "status": status, "closed": closed, "false_alarms": status.get("false_alarm", 0),
            "false_alarm_rate": round(status.get("false_alarm", 0) / closed, 3) if closed else None,
            "per_day": sorted(days.values(), key=lambda d: d["day"])[-30:], "hypotheses": hyps, "spend": spend, "history": history}
