"""HTTP interface. It validates input, checks the user, and calls the service layer."""
import json
import time
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Cookie, Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__, config, report, service
from .contracts import Category
from .db import DB, audit, now
from .ingest import ImportRefused, import_log
from .knowledge import CATEGORIES
from .orchestrator import Orchestrator, RunConflict, usage
from .providers import make
from .sanitize import clean

WEB = Path(__file__).parent / "web"
SAMPLES = {
    "hdfs": ("LogHub HDFS, 40 blocks", config.ROOT / "data/hdfs_demo.log"),
    "deployment": ("Synthetic: errors blamed on a deployment", config.ROOT / "eval/scenarios/S13.log"),
    "injection": ("Synthetic: instruction-like log text", config.ROOT / "eval/scenarios/S11.log"),
    "maintenance": ("Synthetic: planned failover test", config.ROOT / "eval/scenarios/S12.log"),
    "incomplete": ("Synthetic: missing application log", config.ROOT / "eval/scenarios/S15.log"),
}


class LoginBody(BaseModel):
    name: str = Field(max_length=60)
    password: str = Field(max_length=200)


class CaseBody(BaseModel):
    source_id: int
    title: str = Field(max_length=200)
    sequence_ids: list[int] = Field(max_length=10)


class StatusBody(BaseModel):
    status: Literal["investigating", "in_review", "resolved", "false_alarm"]
    reason: str = Field(max_length=1000)


class NoteBody(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class MemberBody(BaseModel):
    name: str = Field(max_length=60)
    permission: Literal["read", "edit", "none"]


class BudgetBody(BaseModel):
    calls: int = Field(ge=1, le=100)
    tokens: int = Field(ge=1000, le=1_000_000)
    usd: float = Field(gt=0, le=5)


class ResumeBody(BaseModel):
    provider: Literal["offline", "gemini"] | None = None


class DecisionBody(BaseModel):
    action: Literal["accept", "reject", "revise"]
    reason: str = Field(max_length=1000)
    statement: str | None = Field(default=None, max_length=600)
    uncertainty: str | None = Field(default=None, max_length=600)
    confidence: Literal["low", "medium", "high"] | None = None
    lines: list[int] | None = Field(default=None, max_length=60)


class ProposalBody(BaseModel):
    category: Category
    statement: str = Field(max_length=600)
    uncertainty: str = Field(max_length=600)
    lines: list[int] = Field(max_length=60)


class EvidenceBody(BaseModel):
    line_no: int
    note: str = Field(default="", max_length=500)


def create_app(settings=None, provider_factory=make) -> FastAPI:
    s = settings or config.load()
    db = DB(s.data_dir)
    service.seed_demo_users(db, s.demo_password)
    orch = Orchestrator(db, s, provider_factory)
    app = FastAPI(title="IncidentRoom", version=__version__, docs_url=None, redoc_url=None)
    app.state.db, app.state.orch, app.state.settings = db, orch, s
    # Refusing unknown host names stops other websites from reaching this local server.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
    attempts: dict[str, deque] = defaultdict(deque)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        if request.method not in ("GET", "HEAD") and request.headers.get("x-incidentroom") != "1":
            return JSONResponse({"detail": "Request refused: missing X-IncidentRoom header."}, 403)
        r = await call_next(request)
        r.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api") else "no-cache"
        return r

    @app.exception_handler(service.Problem)
    async def problem(_, exc):
        return JSONResponse({"detail": exc.message}, exc.status)

    @app.exception_handler(RunConflict)
    async def conflict(_, exc):
        return JSONResponse({"detail": str(exc)}, 409)

    @app.exception_handler(ImportRefused)
    async def refused(_, exc):
        return JSONResponse({"detail": str(exc)}, 422)

    @app.exception_handler(RequestValidationError)
    async def invalid(_, exc):
        parts = [f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in exc.errors()[:3]]
        return JSONResponse({"detail": "Check the input. " + "; ".join(parts)}, 422)

    def me(session: Annotated[str | None, Cookie()] = None) -> dict:
        user = service.session_user(db, session)
        if not user:
            raise HTTPException(401, "Sign in to continue.")
        return user

    def staff(user: Annotated[dict, Depends(me)]) -> dict:
        if user["role"] == "viewer":
            raise HTTPException(403, "Viewers can open shared cases only.")
        return user

    Me, Staff = Annotated[dict, Depends(me)], Annotated[dict, Depends(staff)]

    # ---- session ------------------------------------------------------
    @app.post("/api/login")
    def login(body: LoginBody):
        q = attempts[body.name]
        while q and q[0] < time.time() - 60:
            q.popleft()
        if len(q) >= 8:
            raise HTTPException(429, "Too many attempts. Wait one minute.")
        token = service.login(db, body.name.strip().lower(), body.password)
        if not token:
            q.append(time.time())
            raise HTTPException(401, "The name or password is wrong.")
        r = JSONResponse({"ok": True})
        r.set_cookie("session", token, max_age=service.SESSION_SECONDS, httponly=True, samesite="strict")
        return r

    @app.post("/api/logout")
    def logout():
        r = JSONResponse({"ok": True})
        r.delete_cookie("session")
        return r

    @app.get("/api/me")
    def whoami(user: Me):
        return {**user, "provider": s.provider, "model": s.gemini_model if s.provider == "gemini" else None, "gemini_ready": bool(s.gemini_api_key), "version": __version__,
                "limits": {"bytes": s.max_upload_bytes, "lines": s.max_lines}, "samples": [{"id": k, "label": v[0]} for k, v in SAMPLES.items()],
                "causes": [{"id": k, "label": c.label} for k, c in CATEGORIES.items()]}

    # ---- logs ---------------------------------------------------------
    @app.post("/api/sources", status_code=201)
    def upload(user: Staff, file: Annotated[UploadFile, File()], timezone: Annotated[str, Form()] = "UTC", start: Annotated[str, Form()] = "", end: Annotated[str, Form()] = ""):
        data = file.file.read(s.max_upload_bytes + 1)
        return {"id": import_log(db, s, name=file.filename or "log", data=data, tz_name=timezone, user=user, start=start, end=end)}

    @app.post("/api/samples/{sample}", status_code=201)
    def sample(user: Staff, sample: str, start: str = "", end: str = ""):
        if sample not in SAMPLES:
            raise HTTPException(404, "Sample not found.")
        path = SAMPLES[sample][1]
        return {"id": import_log(db, s, name=path.name, data=path.read_bytes(), tz_name="UTC", user=user, start=start, end=end)}

    def source_row(source_id: int) -> dict:
        row = db.one("SELECT s.*, u.name imported_by_name FROM sources s LEFT JOIN users u ON u.id=s.imported_by WHERE s.id=?", source_id)
        if not row:
            raise HTTPException(404, "Log not found.")
        row["stats"] = json.loads(row["stats"])
        return row

    @app.get("/api/sources")
    def sources(user: Staff):
        rows = db.all("SELECT s.*, (SELECT COUNT(*) FROM sequences q WHERE q.source_id=s.id) sequences, (SELECT COUNT(*) FROM sequences q WHERE q.source_id=s.id AND flagged=1) flagged FROM sources s ORDER BY s.id DESC")
        return [{**r, "stats": json.loads(r["stats"])} for r in rows]

    @app.get("/api/sources/{source_id}")
    def source(user: Staff, source_id: int):
        row = source_row(source_id)
        seqs = db.all("SELECT * FROM sequences WHERE source_id=? ORDER BY flagged DESC, score DESC, id LIMIT 300", source_id)
        times = db.all("SELECT ts_utc, level IN('WARN','ERROR','FATAL') severe FROM events WHERE source_id=? AND ts_utc IS NOT NULL ORDER BY ts_utc", source_id)
        buckets = []
        if times:
            t = [datetime.fromisoformat(r["ts_utc"]).timestamp() for r in times]
            width = max(1.0, (t[-1] - t[0]) / 48)
            count = int((t[-1] - t[0]) // width) + 1
            buckets = [{"start": t[0] + i * width, "end": t[0] + (i + 1) * width, "normal": 0, "severe": 0} for i in range(count)]
            for x, r in zip(t, times):
                buckets[int((x - t[0]) // width)]["severe" if r["severe"] else "normal"] += 1
        return {**row, "sequences": [{**q, "reasons": json.loads(q["reasons"])} for q in seqs],
                "sequence_count": db.one("SELECT COUNT(*) n FROM sequences WHERE source_id=?", source_id)["n"], "timeline": buckets}

    @app.get("/api/sources/{source_id}/events")
    def events(user: Staff, source_id: int, sequence: int | None = None, q: Annotated[str, Query(max_length=100)] = "", severe: bool = False, start: str = "", end: str = "", offset: Annotated[int, Query(ge=0)] = 0):
        source_row(source_id)
        sql, args = "FROM events e WHERE e.source_id=?", [source_id]
        if sequence is not None:
            sql, args = sql + " AND e.id IN (SELECT event_id FROM sequence_events WHERE sequence_id=?)", args + [sequence]
        if q:
            sql, args = sql + " AND instr(lower(e.raw), lower(?))>0", args + [q]
        if severe:
            sql += " AND e.level IN('WARN','ERROR','FATAL')"
        for op, v in ((">=", start), ("<=", end)):
            if v:
                sql, args = sql + f" AND e.ts_utc{op}?", args + [v]
        return {"total": db.one("SELECT COUNT(*) n " + sql, *args)["n"], "events": [show(e) for e in db.all("SELECT e.* " + sql + " ORDER BY e.line_no LIMIT 200 OFFSET ?", *args, offset)]}

    @app.get("/api/sources/{source_id}/raw")
    def raw(user: Staff, source_id: int):
        row = source_row(source_id)
        path = db.dir / "raw" / f"{row['sha256']}.log"
        if not path.exists():
            raise HTTPException(410, "The original file is missing from the data folder.")
        return FileResponse(path, media_type="application/octet-stream", filename=f"{row['sha256'][:12]}.log")

    # ---- cases --------------------------------------------------------
    @app.get("/api/cases")
    def cases(user: Me):
        return service.visible_cases(db, user)

    @app.post("/api/cases", status_code=201)
    def new_case(user: Staff, body: CaseBody):
        return {"id": service.create_case(db, s, user, body.source_id, body.title, body.sequence_ids)}

    @app.get("/api/cases/{case_id}")
    def case(user: Me, case_id: int):
        c = service.access(db, user, case_id)
        with db.tx() as con:
            hyps = report.hypotheses(con, case_id)
        run = db.one("SELECT id,kind,provider,status,next_step,round,error,updated FROM runs WHERE case_id=? ORDER BY id DESC LIMIT 1", case_id)
        ev = db.all("SELECT e.*, ce.added_by, ce.note FROM case_evidence ce JOIN events e ON e.id=ce.event_id WHERE ce.case_id=? ORDER BY e.line_no", case_id)
        return {**c, "owner": db.one("SELECT name FROM users WHERE id=?", c["owner_id"])["name"], "source": source_row(c["source_id"]), "run": run, "hypotheses": hyps,
                "sequences": [{**q, "reasons": json.loads(q["reasons"])} for q in db.all("SELECT s.* FROM sequences s JOIN case_sequences cs ON cs.sequence_id=s.id WHERE cs.case_id=? ORDER BY s.score DESC", case_id)],
                "evidence": [{**show(e), "added_by": e["added_by"], "note": e["note"]} for e in ev],
                "searches": db.all("SELECT round,strategy,params,reason,found,new,created FROM searches WHERE case_id=? ORDER BY id", case_id),
                "notes": db.all("SELECT n.id,n.body,n.created,u.name author FROM notes n JOIN users u ON u.id=n.user_id WHERE case_id=? ORDER BY n.id DESC", case_id),
                "remediations": db.all("SELECT * FROM remediations WHERE case_id=? ORDER BY id", case_id),
                "members": db.all("SELECT u.name,u.role,m.permission FROM case_members m JOIN users u ON u.id=m.user_id WHERE m.case_id=?", case_id),
                "reports": db.all("SELECT version,created FROM reports WHERE case_id=? ORDER BY version DESC", case_id), "usage": usage(db, case_id)}

    @app.post("/api/cases/{case_id}/run", status_code=202)
    def run(user: Me, case_id: int):
        service.access(db, user, case_id, "edit")
        if db.one("SELECT 1 FROM runs WHERE case_id=?", case_id):
            raise HTTPException(409, "This case was already investigated. Reject a hypothesis to start new searches, or resume a stopped run.")
        return {"run_id": orch.start(case_id, user["name"])}

    @app.post("/api/runs/{run_id}/resume", status_code=202)
    def resume(user: Me, run_id: int, body: ResumeBody):
        row = db.one("SELECT * FROM runs WHERE id=?", run_id)
        if not row:
            raise HTTPException(404, "Run not found.")
        service.access(db, user, row["case_id"], "edit")
        orch.resume(run_id, user["name"], body.provider)
        return {"ok": True}

    @app.patch("/api/cases/{case_id}/status")
    def status(user: Me, case_id: int, body: StatusBody):
        service.set_status(db, user, case_id, body.status, body.reason)
        return {"ok": True}

    @app.post("/api/cases/{case_id}/notes", status_code=201)
    def note(user: Me, case_id: int, body: NoteBody):
        service.access(db, user, case_id, "edit")
        if not body.body.strip():
            raise HTTPException(422, "The note is empty.")
        with db.tx() as con:
            con.execute("INSERT INTO notes(case_id,user_id,body,created) VALUES(?,?,?,?)", (case_id, user["id"], body.body.strip(), now()))
            audit(con, case_id, user["name"], "note_added")
        return {"ok": True}

    @app.put("/api/cases/{case_id}/members")
    def members(user: Me, case_id: int, body: MemberBody):
        c = service.access(db, user, case_id, "edit")
        if c["owner_id"] != user["id"] and user["role"] != "reviewer":
            raise HTTPException(403, "Only the case owner or a reviewer can share a case.")
        target = db.one("SELECT * FROM users WHERE name=?", body.name.strip().lower())
        if not target:
            raise HTTPException(422, "No user has that name.")
        if target["role"] == "viewer" and body.permission == "edit":
            raise HTTPException(422, "A viewer can only have read access.")
        with db.tx() as con:
            con.execute("DELETE FROM case_members WHERE case_id=? AND user_id=?", (case_id, target["id"]))
            if body.permission != "none":
                con.execute("INSERT INTO case_members VALUES(?,?,?)", (case_id, target["id"], body.permission))
            audit(con, case_id, user["name"], "access_changed", user=target["name"], permission=body.permission)
        return {"ok": True}

    @app.put("/api/cases/{case_id}/budget")
    def budget(user: Me, case_id: int, body: BudgetBody):
        service.access(db, user, case_id)
        service.access(db, user, case_id, "review")
        with db.tx() as con:
            con.execute("UPDATE cases SET budget_calls=?, budget_tokens=?, budget_usd=? WHERE id=?", (body.calls, body.tokens, body.usd, case_id))
            audit(con, case_id, user["name"], "budget_changed", **body.model_dump())
        return {"ok": True}

    @app.post("/api/cases/{case_id}/evidence", status_code=201)
    def attach(user: Me, case_id: int, body: EvidenceBody):
        service.attach(db, user, case_id, body.line_no, body.note)
        return {"ok": True}

    @app.post("/api/cases/{case_id}/hypotheses", status_code=201)
    def propose(user: Me, case_id: int, body: ProposalBody):
        return service.propose(db, user, case_id, **body.model_dump())

    @app.post("/api/hypotheses/{hyp_id}/decision")
    def decision(user: Me, hyp_id: int, body: DecisionBody):
        return service.decide(db, orch, user, hyp_id, **body.model_dump())

    @app.post("/api/cases/{case_id}/remediations/{rem_id}/simulate")
    def simulate(user: Me, case_id: int, rem_id: int):
        service.simulate(db, user, case_id, rem_id)
        return {"ok": True}

    @app.get("/api/cases/{case_id}/report")
    def get_report(user: Me, case_id: int, format: Literal["json", "md"] = "json", version: int | None = None):
        service.access(db, user, case_id)
        row = db.one("SELECT * FROM reports WHERE case_id=? AND (? IS NULL OR version=?) ORDER BY version DESC LIMIT 1", case_id, version, version)
        if not row:
            raise HTTPException(404, "No report yet. Run the investigation first.")
        body = json.loads(row["body"])
        if format == "md":
            return PlainTextResponse(report.markdown(body, row["version"]), media_type="text/markdown",
                                     headers={"Content-Disposition": f'attachment; filename="incident-{case_id}-v{row["version"]}.md"'})
        return {"version": row["version"], **body}

    @app.get("/api/cases/{case_id}/audit")
    def trail(user: Me, case_id: int):
        service.access(db, user, case_id)
        return {"log": [{**r, "detail": json.loads(r["detail"])} for r in db.all("SELECT * FROM audit_log WHERE case_id=? ORDER BY id DESC LIMIT 500", case_id)],
                "messages": db.all("SELECT * FROM agent_messages WHERE case_id=? ORDER BY id DESC LIMIT 200", case_id)}

    @app.get("/api/dashboard")
    def dashboard(user: Me):
        return service.dashboard(db, user)

    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app


def show(e: dict) -> dict:
    """An event for display. The text is the raw line with control characters replaced."""
    return {"id": e["id"], "line_no": e["line_no"], "text": clean(e["raw"]), "time": e["ts_utc"], "time_raw": e["ts_raw"], "time_status": e["ts_status"], "service": e["service"],
            "level": e["level"], "template_id": e["template_id"], "injection": bool(e["injection"]), "duplicate_of": e["duplicate_of"]}
