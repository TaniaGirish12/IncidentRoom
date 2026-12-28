import ast
import hashlib
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_no_process_execution_anywhere_in_the_application():
    banned = {"subprocess", "pty", "ctypes", "paramiko", "importlib"}
    calls = {"system", "popen", "eval", "exec", "spawnl", "spawnv", "execv", "fork", "create_subprocess_exec", "create_subprocess_shell", "__import__"}
    for path in (ROOT / "incidentroom").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                assert not banned & {a.name.split(".")[0] for a in node.names}, path
            if isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] not in banned, path
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", getattr(node.func, "attr", ""))
                assert name not in calls, f"{path}: {name}"


def test_application_never_reads_benchmark_labels():
    for path in (ROOT / "incidentroom").rglob("*.py"):
        assert "_labels" not in path.read_text(), path


def test_interface_never_writes_html_from_data():
    for path in (ROOT / "incidentroom/web").glob("*.js"):
        text = path.read_text()
        assert not any(x in text for x in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(")), path


def test_raw_evidence_and_audit_are_write_once(app, ana):
    data = b"2026-03-02T10:00:00Z ERROR api connection refused\r\n2026-03-02T10:00:01Z INFO api ok"
    sid = ana.upload(data).json()["id"]
    got = ana.get(f"/api/sources/{sid}/raw").content
    assert got == data and hashlib.sha256(got).hexdigest() == ana.get(f"/api/sources/{sid}").json()["sha256"]
    for table in ("events", "sources", "audit_log"):
        for sql in (f"DELETE FROM {table}", f"UPDATE {table} SET id=id"):
            with pytest.raises(sqlite3.IntegrityError, match="write-once"):
                with app.state.db.tx() as con:
                    con.execute(sql)


def test_requests_need_a_session_and_the_header(app, ana):
    from fastapi.testclient import TestClient
    assert TestClient(app).get("/api/cases").status_code == 401
    assert TestClient(app).post("/api/login", json={"name": "ana", "password": "test-only"}).status_code == 403
    assert TestClient(app, base_url="http://evil.example").get("/api/me").status_code == 400
    ana.post("/api/logout")
    assert ana.get("/api/cases").status_code == 401


def test_repeated_wrong_passwords_are_slowed(app, ana):
    codes = [ana.post("/api/login", json={"name": "vera", "password": "no"}).status_code for _ in range(9)]
    assert codes[0] == 401 and codes[-1] == 429
