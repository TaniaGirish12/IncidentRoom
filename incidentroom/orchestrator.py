"""Runs an investigation as saved steps.

triage -> retrieve -> hypothesize -> challenge -> review -> (retrieve ... | report)

Each step commits its results and the name of the next step together. After a
failure, "resume" starts at the step that failed and repeats nothing earlier.
"""
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor

from . import report
from .agents import evidence, reviewer, triage
from .contracts import Draft, HypothesisInput, Line, ReviewInput, SearchRequest, TriageInput
from .db import DB, audit, now
from .knowledge import CATEGORIES
from .providers import BudgetExceeded, ProviderError, make
from .sanitize import for_prompt

log = logging.getLogger("incidentroom")
MAX_EVIDENCE = 120


class RunConflict(ValueError):
    """The run cannot start or resume in its present state."""


class Orchestrator:
    def __init__(self, db: DB, settings, provider_factory=make):
        self.db, self.s, self.make = db, settings, provider_factory
        self.pool = ThreadPoolExecutor(max_workers=2) if settings.background else None
        self._failed_once: set[tuple[int, str]] = set()
        with db.tx() as con:  # a run cannot still be active after a restart
            con.execute("UPDATE runs SET status='interrupted', error='The application stopped during this step. Resume to continue.', updated=? WHERE status IN('running','queued')", (now(),))

    # ---- entry points -------------------------------------------------
    def start(self, case_id: int, actor: str, kind="investigation", provider=None, state=None) -> int:
        with self.db.tx() as con:
            if con.execute("SELECT 1 FROM runs WHERE case_id=? AND status NOT IN('completed','abandoned')", (case_id,)).fetchone():
                raise RunConflict("This case already has an unfinished run. Resume it first.")
            first = "triage" if kind == "investigation" else "retrieve"
            rnd = con.execute("SELECT COALESCE(MAX(round),0)+1 r FROM searches WHERE case_id=?", (case_id,)).fetchone()["r"]
            state = {"excluded": [], "pending": [], "objections": [], "start_round": rnd, **(state or {})}
            rid = con.execute("INSERT INTO runs(case_id,kind,provider,status,next_step,round,state,created,updated) VALUES(?,?,?,?,?,?,?,?,?)",
                              (case_id, kind, provider or self.s.provider, "queued", first, rnd, json.dumps(state), now(), now())).lastrowid
            con.execute("UPDATE cases SET status='investigating', updated=? WHERE id=?", (now(), case_id))
            audit(con, case_id, actor, "run_started", run_id=rid, kind=kind)
        self._submit(rid)
        return rid

    def resume(self, run_id: int, actor: str, provider=None) -> None:
        with self.db.tx() as con:
            run = con.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            if run["status"] not in ("failed", "interrupted", "budget_reached"):
                raise RunConflict("Only a stopped run can be resumed.")
            con.execute("UPDATE runs SET status='queued', error=NULL, provider=?, updated=? WHERE id=?", (provider or run["provider"], now(), run_id))
            audit(con, run["case_id"], actor, "run_resumed", run_id=run_id, step=run["next_step"], provider=provider or run["provider"])
        self._submit(run_id)

    def _submit(self, run_id):
        self.pool.submit(self._drive, run_id) if self.pool else self._drive(run_id)

    # ---- the loop -----------------------------------------------------
    def _drive(self, run_id: int) -> None:
        run = self.db.one("SELECT * FROM runs WHERE id=?", run_id)
        try:
            provider = self.make(run["provider"], self.s)
        except ProviderError as exc:
            return self._stop(run, "failed", str(exc))
        while True:
            run = self.db.one("SELECT * FROM runs WHERE id=?", run_id)
            step = run["next_step"]
            if step == "done":
                return
            try:
                if self.s.demo_fail_step == step and (run_id, step) not in self._failed_once:
                    self._failed_once.add((run_id, step))
                    raise ProviderError("Simulated provider outage (INCIDENTROOM_DEMO_FAIL_STEP is set).")
                getattr(self, "_" + step)(run, json.loads(run["state"]), provider)
            except BudgetExceeded as exc:
                self._flush(run, provider)
                return self._stop(run, "budget_reached", str(exc))
            except ProviderError as exc:
                self._flush(run, provider)
                return self._stop(run, "failed", str(exc))
            except Exception:
                log.exception("run %s failed in step %s", run_id, step)
                self._flush(run, provider)
                return self._stop(run, "failed", f"Unexpected error in step '{step}'. Earlier steps are saved. Details are in the server log.")

    def _stop(self, run, status, message):
        with self.db.tx() as con:
            con.execute("UPDATE runs SET status=?, error=?, updated=? WHERE id=?", (status, message, now(), run["id"]))
            audit(con, run["case_id"], "system", f"run_{status}", run_id=run["id"], step=run["next_step"], message=message)

    def _advance(self, con, run, state, step, rnd=None):
        con.execute("UPDATE runs SET status=?, next_step=?, state=?, round=?, updated=? WHERE id=?",
                    ("completed" if step == "done" else "running", step, json.dumps(state), rnd or run["round"], now(), run["id"]))

    def _message(self, con, run, agent, provider, inp, out, status="ok", tin=0, tout=0, cost=0.0, ms=0):
        con.execute("INSERT INTO agent_messages(case_id,run_id,round,agent,provider,input,output,status,tokens_in,tokens_out,cost_usd,ms,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (run["case_id"], run["id"], run["round"], agent, provider, inp, out, status, tin, tout, cost, ms, now()))

    def _drain(self, con, run, provider):
        for c in provider.calls:
            self._message(con, run, c.agent, c.provider, c.input, c.output, c.status, c.tokens_in, c.tokens_out, c.cost_usd, c.ms)

    def _flush(self, run, provider):
        """Failed calls still cost money, so they are recorded too."""
        with self.db.tx() as con:
            self._drain(con, run, provider)
        provider.calls.clear()

    def _guard(self, case_id, provider):
        def check(tokens_in, tokens_out, cost):
            case = self.db.one("SELECT * FROM cases WHERE id=?", case_id)
            u = usage(self.db, case_id)
            calls = u["calls"] + len(provider.calls)
            tokens = u["tokens"] + sum(c.tokens_in + c.tokens_out for c in provider.calls)
            usd = u["usd"] + sum(c.cost_usd for c in provider.calls)
            if calls + 1 > case["budget_calls"] or tokens + tokens_in + tokens_out > case["budget_tokens"] or usd + cost > case["budget_usd"]:
                raise BudgetExceeded("The next model call could exceed this case's budget. A reviewer can raise the budget, or you can continue in offline mode.")
        return check

    # ---- shared reads -------------------------------------------------
    def _events(self, case_id):
        return self.db.all("SELECT e.* FROM events e JOIN cases c ON c.source_id=e.source_id WHERE c.id=? ORDER BY e.line_no", case_id)

    def _lines(self, case_id) -> list[Line]:
        rows = self.db.all("SELECT e.* FROM events e JOIN case_evidence ce ON ce.event_id=e.id WHERE ce.case_id=? ORDER BY e.line_no", case_id)
        own = {r["line_no"] for r in self.db.all(
            "SELECT e.line_no FROM events e JOIN sequence_events se ON se.event_id=e.id JOIN case_sequences cs ON cs.sequence_id=se.sequence_id WHERE cs.case_id=?", case_id)}
        lines = [to_line(r, context=r["fmt"] == "hdfs" and r["line_no"] not in own) for r in rows]
        if len(lines) > MAX_EVIDENCE:
            keep = sorted(lines, key=lambda x: (x.context, x.duplicate, x.level not in ("WARN", "ERROR", "FATAL")))[:MAX_EVIDENCE]
            lines = sorted(keep, key=lambda x: x.line_no)
        return lines

    def _search(self, con, run, req: SearchRequest, events, focus):
        used = {r["signature"] for r in con.execute("SELECT signature FROM searches WHERE case_id=?", (run["case_id"],))}
        known = {r["line_no"] for r in con.execute("SELECT e.line_no FROM events e JOIN case_evidence ce ON ce.event_id=e.id WHERE ce.case_id=?", (run["case_id"],))}
        t0 = time.perf_counter()
        try:
            res = evidence.run(events, focus, known, used, req)
        except evidence.RepeatedSearch:
            return None
        con.execute("INSERT INTO searches(case_id,run_id,round,strategy,signature,params,reason,found,new,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (run["case_id"], run["id"], run["round"], req.strategy, res.signature, json.dumps(req.params), req.reason, len(res.found), len(res.new), now()))
        self._add_evidence(con, run["case_id"], res.new, events, f"evidence agent: {req.strategy}")
        self._message(con, run, "evidence", "module", req.model_dump_json(), res.model_dump_json(), ms=int((time.perf_counter() - t0) * 1000))
        return res

    @staticmethod
    def _add_evidence(con, case_id, line_nos, events, by):
        ids = {e["line_no"]: e["id"] for e in events}
        con.executemany("INSERT OR IGNORE INTO case_evidence(case_id,event_id,added_by,created) VALUES(?,?,?,?)", [(case_id, ids[n], by, now()) for n in line_nos])

    def _focus(self, case_id):
        return self.db.all("SELECT DISTINCT e.* FROM events e JOIN sequence_events se ON se.event_id=e.id JOIN case_sequences cs ON cs.sequence_id=se.sequence_id WHERE cs.case_id=? ORDER BY e.line_no", case_id)

    # ---- steps --------------------------------------------------------
    def _triage(self, run, state, provider):
        cid, events = run["case_id"], self._events(run["case_id"])
        with self.db.tx() as con:
            inp = TriageInput(case_id=cid, sequence_ids=[r["sequence_id"] for r in con.execute("SELECT sequence_id FROM case_sequences WHERE case_id=?", (cid,))])
            t0 = time.perf_counter()
            out = triage.run(con, inp)
            con.executemany("INSERT OR IGNORE INTO case_sequences VALUES(?,?)", [(cid, i) for i in out.linked_sequence_ids])
            self._add_evidence(con, cid, out.focus_lines, events, "triage agent")
            self._message(con, run, "triage", "module", inp.model_dump_json(), out.model_dump_json(), ms=int((time.perf_counter() - t0) * 1000))
            state["pending"] = [SearchRequest(strategy="time_neighbourhood", params={"minutes": 5}, reason="Read warnings, changes and health records near the anomaly").model_dump()]
            self._advance(con, run, state, "retrieve")

    def _retrieve(self, run, state, provider):
        events, focus = self._events(run["case_id"]), self._focus(run["case_id"])
        with self.db.tx() as con:
            for r in state["pending"]:
                self._search(con, run, SearchRequest(**r), events, focus)
            state["pending"] = []
            self._advance(con, run, state, "hypothesize")

    def _hypothesize(self, run, state, provider):
        cid = run["case_id"]
        lines = self._lines(cid)
        closed = [h["category"] for h in self.db.all("SELECT category FROM hypotheses WHERE case_id=? AND status IN('rejected','accepted')", cid)]
        excluded = sorted(set(state["excluded"]) | set(closed))
        out = provider.hypothesize(HypothesisInput(evidence=lines, excluded_categories=excluded, objections=state["objections"][:8]), self._guard(cid, provider))
        with self.db.tx() as con:
            self._drain(con, run, provider)
            for d in out.hypotheses:
                if d.category not in excluded:
                    save_draft(con, cid, d, run["round"], "hypothesis agent")
            self._advance(con, run, state, "challenge")
        provider.calls.clear()

    def _open(self, con, cid):
        rows = con.execute("""SELECT h.id, h.category, h.status, v.* , v.id vid FROM hypotheses h JOIN hypothesis_versions v ON v.hypothesis_id=h.id
            WHERE h.case_id=? AND h.status IN('proposed','plausible','unresolved') AND v.version=(SELECT MAX(version) FROM hypothesis_versions WHERE hypothesis_id=h.id) ORDER BY h.id""", (cid,)).fetchall()
        return [(r["hypothesis_id"], r["vid"], Draft(category=r["category"], statement=r["statement"], supporting=json.loads(r["supporting"]), contradicting=json.loads(r["contradicting"]),
                                                    confidence=r["confidence"], uncertainty=r["uncertainty"])) for r in rows]

    def _challenge(self, run, state, provider):
        """The reviewer looks for evidence against each open hypothesis before judging it."""
        events, focus = self._events(run["case_id"]), self._focus(run["case_id"])
        with self.db.tx() as con:
            for _, _, d in self._open(con, run["case_id"]):
                self._search(con, run, SearchRequest(strategy="counter_evidence", params={"category": d.category},
                                                     reason=f"Look for evidence against: {CATEGORIES[d.category].label.lower()}"), events, focus)
            self._advance(con, run, state, "review")

    def _review(self, run, state, provider):
        cid = run["case_id"]
        lines, affected = self._lines(cid), affected_services(self.db, cid)
        with self.db.tx() as con:
            items = self._open(con, cid)
        t0 = time.perf_counter()
        results = {hid: reviewer.run(ReviewInput(draft=d, evidence=lines, affected_services=affected)) for hid, _, d in items}
        ms = int((time.perf_counter() - t0) * 1000)
        ask = [ReviewInput(draft=d, evidence=lines, affected_services=affected) for hid, _, d in items if results[hid].verdict != "rejected"][:3]
        critiques = {c.category: c for c in provider.critique(ask, self._guard(cid, provider)).critiques}
        with self.db.tx() as con:
            self._drain(con, run, provider)
            wanted, objections = [], []
            for hid, vid, d in items:
                res = results[hid]
                if d.category in critiques:
                    res = reviewer.tighten(res, critiques[d.category], {x.line_no for x in lines})
                self._message(con, run, "review", "module", d.model_dump_json(), res.model_dump_json(), ms=ms)
                con.execute("INSERT INTO reviews(version_id,reviewer,verdict,confidence_cap,comment,objections,created) VALUES(?,?,?,?,?,?,?)",
                            (vid, "review agent", res.verdict, res.confidence_cap, "", json.dumps([o.model_dump() for o in res.objections]), now()))
                con.execute("UPDATE hypotheses SET status=? WHERE id=?", ({"plausible": "plausible", "needs_evidence": "unresolved", "rejected": "rejected"}[res.verdict], hid))
                if res.verdict != "plausible":
                    wanted += res.next_searches
                    objections += [f"{CATEGORIES[d.category].label}: {o.message}" for o in res.objections]
            if not items:
                wanted = [r for r in evidence.FEEDBACK]
            used = {r["signature"] for r in con.execute("SELECT signature FROM searches WHERE case_id=?", (cid,))}
            fresh = {}
            for r in wanted:
                if evidence.signature(r) not in used:
                    fresh.setdefault(evidence.signature(r), r)
            if fresh and run["round"] - state["start_round"] + 1 < self.s.max_rounds:
                state.update(pending=[r.model_dump() for r in list(fresh.values())[:2]], objections=objections)
                self._advance(con, run, state, "retrieve", run["round"] + 1)
            else:
                self._advance(con, run, state, "report")
        provider.calls.clear()

    def _report(self, run, state, provider):
        cid = run["case_id"]
        with self.db.tx() as con:
            for h in con.execute("SELECT * FROM hypotheses WHERE case_id=? AND status IN('plausible','accepted')", (cid,)).fetchall():
                c = CATEGORIES[h["category"]]
                con.execute("INSERT OR IGNORE INTO remediations(case_id,hypothesis_id,action,expected,status,updated) VALUES(?,?,?,?,'proposed',?)", (cid, h["id"], c.remedy, c.expected, now()))
            version = report.save(con, cid)
            con.execute("UPDATE cases SET status='in_review', updated=? WHERE id=?", (now(), cid))
            audit(con, cid, "system", "report_generated", version=version)
            self._advance(con, run, state, "done")


def affected_services(db: DB, case_id: int) -> list[str]:
    """Services of the sequences a person opened the case on, not those triage linked later."""
    row = db.one("SELECT detail FROM audit_log WHERE case_id=? AND action='case_created'", case_id)
    ids = json.loads(row["detail"])["sequences"] if row else []
    rows = db.all(f"SELECT DISTINCT e.service FROM events e JOIN sequence_events se ON se.event_id=e.id JOIN sequences s ON s.id=se.sequence_id "
                  f"WHERE s.kind='service window' AND e.service IS NOT NULL AND s.id IN ({','.join('?' * len(ids))})", *ids)
    return sorted(r["service"] for r in rows)


def to_line(r: dict, context=False) -> Line:
    return Line(line_no=r["line_no"], time=r["ts_utc"], service=r["service"], level=r["level"], text=for_prompt(r["message"], bool(r["injection"])),
                duplicate=r["duplicate_of"] is not None, injection=bool(r["injection"]), context=context)


def save_draft(con, case_id: int, d: Draft, rnd: int, author: str) -> int:
    """Add a new version. Earlier versions stay. An unchanged draft adds nothing."""
    con.execute("INSERT OR IGNORE INTO hypotheses(case_id,category,status) VALUES(?,?,'proposed')", (case_id, d.category))
    hid = con.execute("SELECT id FROM hypotheses WHERE case_id=? AND category=?", (case_id, d.category)).fetchone()["id"]
    last = con.execute("SELECT * FROM hypothesis_versions WHERE hypothesis_id=? ORDER BY version DESC LIMIT 1", (hid,)).fetchone()
    sup, con_ = json.dumps(sorted(set(d.supporting))), json.dumps(sorted(set(d.contradicting)))
    if last and (last["statement"], last["supporting"], last["contradicting"], last["confidence"]) == (d.statement, sup, con_, d.confidence):
        return hid
    con.execute("INSERT INTO hypothesis_versions(hypothesis_id,version,round,author,statement,confidence,uncertainty,supporting,contradicting,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (hid, (last["version"] if last else 0) + 1, rnd, author, d.statement, d.confidence, d.uncertainty, sup, con_, now()))
    return hid


def usage(db: DB, case_id: int) -> dict:
    r = db.one("SELECT COALESCE(SUM(provider LIKE 'gemini%'),0) calls, COALESCE(SUM(tokens_in+tokens_out),0) tokens, COALESCE(SUM(cost_usd),0) usd FROM agent_messages WHERE case_id=?", case_id)
    return {"calls": r["calls"], "tokens": r["tokens"], "usd": round(r["usd"], 6)}
