CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, role TEXT NOT NULL CHECK(role IN('analyst','reviewer','viewer')), salt BLOB NOT NULL, hash BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires REAL NOT NULL);

-- Original evidence: written once.
CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY, name TEXT NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, timezone TEXT NOT NULL, window_start TEXT, window_end TEXT, stats TEXT NOT NULL, imported_by INTEGER REFERENCES users(id), created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES sources(id), line_no INTEGER NOT NULL, raw TEXT NOT NULL, fmt TEXT NOT NULL, ts_raw TEXT, ts_utc TEXT, ts_status TEXT NOT NULL, level TEXT, service TEXT, message TEXT NOT NULL, template_id TEXT NOT NULL, template TEXT NOT NULL, injection INTEGER NOT NULL, duplicate_of INTEGER, UNIQUE(source_id, line_no));
CREATE INDEX IF NOT EXISTS ev_ts ON events(source_id, ts_utc);
CREATE INDEX IF NOT EXISTS ev_tpl ON events(source_id, template_id);
CREATE TABLE IF NOT EXISTS sequences(id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES sources(id), key TEXT NOT NULL, kind TEXT NOT NULL, first_ts TEXT, last_ts TEXT, n INTEGER NOT NULL, score REAL NOT NULL, flagged INTEGER NOT NULL, basis TEXT NOT NULL, reasons TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sequence_events(sequence_id INTEGER NOT NULL REFERENCES sequences(id), event_id INTEGER NOT NULL REFERENCES events(id), PRIMARY KEY(sequence_id, event_id)) WITHOUT ROWID;

-- Investigation state.
CREATE TABLE IF NOT EXISTS cases(id INTEGER PRIMARY KEY, title TEXT NOT NULL, source_id INTEGER NOT NULL REFERENCES sources(id), status TEXT NOT NULL, status_reason TEXT, owner_id INTEGER NOT NULL REFERENCES users(id), budget_calls INTEGER NOT NULL, budget_tokens INTEGER NOT NULL, budget_usd REAL NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS case_members(case_id INTEGER NOT NULL REFERENCES cases(id), user_id INTEGER NOT NULL REFERENCES users(id), permission TEXT NOT NULL CHECK(permission IN('read','edit')), PRIMARY KEY(case_id, user_id));
CREATE TABLE IF NOT EXISTS case_sequences(case_id INTEGER NOT NULL REFERENCES cases(id), sequence_id INTEGER NOT NULL REFERENCES sequences(id), PRIMARY KEY(case_id, sequence_id));
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES cases(id), kind TEXT NOT NULL, provider TEXT NOT NULL, status TEXT NOT NULL, next_step TEXT NOT NULL, round INTEGER NOT NULL, state TEXT NOT NULL, error TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS searches(id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES cases(id), run_id INTEGER REFERENCES runs(id), round INTEGER NOT NULL, strategy TEXT NOT NULL, signature TEXT NOT NULL, params TEXT NOT NULL, reason TEXT NOT NULL, found INTEGER NOT NULL, new INTEGER NOT NULL, created TEXT NOT NULL, UNIQUE(case_id, signature));
CREATE TABLE IF NOT EXISTS case_evidence(case_id INTEGER NOT NULL REFERENCES cases(id), event_id INTEGER NOT NULL REFERENCES events(id), added_by TEXT NOT NULL, note TEXT, created TEXT NOT NULL, PRIMARY KEY(case_id, event_id));
CREATE TABLE IF NOT EXISTS hypotheses(id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES cases(id), category TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN('proposed','plausible','unresolved','rejected','accepted')), UNIQUE(case_id, category));
CREATE TABLE IF NOT EXISTS hypothesis_versions(id INTEGER PRIMARY KEY, hypothesis_id INTEGER NOT NULL REFERENCES hypotheses(id), version INTEGER NOT NULL, round INTEGER NOT NULL, author TEXT NOT NULL, statement TEXT NOT NULL, confidence TEXT NOT NULL, uncertainty TEXT NOT NULL, supporting TEXT NOT NULL, contradicting TEXT NOT NULL, created TEXT NOT NULL, UNIQUE(hypothesis_id, version));
CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY, version_id INTEGER NOT NULL REFERENCES hypothesis_versions(id), reviewer TEXT NOT NULL, verdict TEXT NOT NULL, confidence_cap TEXT, comment TEXT NOT NULL, objections TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES cases(id), user_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS remediations(id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES cases(id), hypothesis_id INTEGER NOT NULL REFERENCES hypotheses(id), action TEXT NOT NULL, expected TEXT NOT NULL, status TEXT NOT NULL, outcome TEXT, updated TEXT NOT NULL, UNIQUE(case_id, action));
CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES cases(id), version INTEGER NOT NULL, body TEXT NOT NULL, created TEXT NOT NULL, UNIQUE(case_id, version));

-- Audit: append only.
CREATE TABLE IF NOT EXISTS agent_messages(id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES cases(id), run_id INTEGER REFERENCES runs(id), round INTEGER NOT NULL, agent TEXT NOT NULL, provider TEXT NOT NULL, input TEXT NOT NULL, output TEXT NOT NULL, status TEXT NOT NULL, tokens_in INTEGER NOT NULL, tokens_out INTEGER NOT NULL, cost_usd REAL NOT NULL, ms INTEGER NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY, case_id INTEGER, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL, created TEXT NOT NULL);
