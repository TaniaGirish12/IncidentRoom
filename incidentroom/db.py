"""SQLite access. Evidence and audit tables refuse update and delete."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

WRITE_ONCE = ["sources", "events", "sequences", "sequence_events", "hypothesis_versions", "reviews", "reports", "agent_messages", "audit_log"]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DB:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "incidentroom.db"
        con = self._connect()
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript((Path(__file__).parent / "schema.sql").read_text())
        for t in WRITE_ONCE:
            for op in ("UPDATE", "DELETE"):
                con.execute(f"CREATE TRIGGER IF NOT EXISTS {t}_no_{op.lower()} BEFORE {op} ON {t} BEGIN SELECT RAISE(ABORT, '{t} is write-once'); END")
        con.commit()
        con.close()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        return con

    @contextmanager
    def tx(self):
        """One transaction: everything inside is saved, or nothing is."""
        con = self._connect()
        try:
            con.execute("BEGIN IMMEDIATE")
            yield con
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        finally:
            con.close()

    def all(self, sql: str, *args) -> list[dict]:
        con = self._connect()
        try:
            return [dict(r) for r in con.execute(sql, args)]
        finally:
            con.close()

    def one(self, sql: str, *args) -> dict | None:
        rows = self.all(sql, *args)
        return rows[0] if rows else None


def audit(con, case_id, actor: str, action: str, **detail) -> None:
    con.execute("INSERT INTO audit_log(case_id,actor,action,detail,created) VALUES(?,?,?,?,?)",
                (case_id, actor, action, json.dumps(detail), now()))
