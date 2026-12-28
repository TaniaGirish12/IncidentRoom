"""The five user journeys of the proposal, run through the HTTP interface."""
import json
import re

import httpx
import pytest

from conftest import ROOT, SCENARIOS, Client
from incidentroom.agents.evidence import FEEDBACK
from incidentroom.api import create_app
from incidentroom.providers import Gemini, Offline, ProviderError


def citations_are_real(client, cid):
    """Every line a report shows must equal the stored original."""
    rep = client.get(f"/api/cases/{cid}/report").json()
    raw = client.get(f"/api/sources/{client.case(cid)['source_id']}/raw").content.decode().splitlines()
    shown = {o["line_no"] for o in rep["observations"]}
    for o in rep["observations"]:
        assert o["text"] == raw[o["line_no"] - 1]
    for h in rep["explanations"] + rep["unresolved"]:
        assert set(h["supporting"] + h["contradicting"]) <= shown
    return rep


def test_j1_import_and_triage(ana):
    data = (ROOT / "data/hdfs_demo.log").read_bytes()
    r = ana.upload(data, "hdfs.log", timezone="UTC", start="2008-11-10T00:00", end="2008-11-11T00:00")
    assert r.status_code == 201
    src = ana.get(f"/api/sources/{r.json()['id']}").json()
    assert src["stats"]["imported"] + src["stats"]["outside_window"] == src["stats"]["lines"] == 760
    assert src["stats"]["outside_window"] > 0
    assert src["window_start"].startswith("2008-11-10") and src["timezone"] == "UTC"
    flagged = [s for s in src["sequences"] if s["flagged"]]
    assert flagged and all(s["reasons"] for s in flagged)
    assert sum(b["normal"] + b["severe"] for b in src["timeline"]) == src["stats"]["imported"]


def test_j2_full_lifecycle(ana, ravi):
    cid = ana.open_case("S13", "Booking errors")
    assert ana.post(f"/api/cases/{cid}/run").status_code == 202
    c = ana.case(cid)
    by = {h["category"]: h for h in c["hypotheses"]}
    assert c["status"] == "in_review" and by["bad_deployment"]["status"] == "rejected"
    dep = by["dependency_failure"]
    assert dep["status"] == "plausible" and dep["supporting"] == [2, 3, 5, 7, 8]

    # An analyst cannot decide; a reviewer can. An invented line or certainty is refused.
    url = f"/api/hypotheses/{dep['id']}/decision"
    assert ana.post(url, json={"action": "accept", "reason": "ok"}).status_code == 403
    assert ravi.post(url, json={"action": "revise", "reason": "x", "lines": [999]}).status_code == 422
    assert ravi.post(url, json={"action": "revise", "reason": "x", "statement": "This is the verified root cause."}).status_code == 422

    r = ravi.post(url, json={"action": "revise", "reason": "Name the service", "statement": "The seat map service was unavailable to the booking service.", "lines": [2, 3, 8], "confidence": "medium"})
    assert r.status_code == 200, r.text
    dep = next(h for h in ravi.case(cid)["hypotheses"] if h["id"] == dep["id"])
    assert [v["author"] for v in dep["versions"]] == ["hypothesis agent", "ravi"] and dep["supporting"] == [2, 3, 8]

    before = {(s["strategy"], s["params"]) for s in ravi.case(cid)["searches"]}
    assert ravi.post(url, json={"action": "reject", "reason": "Check for other causes"}).status_code == 200
    c = ravi.case(cid)
    after = [(s["strategy"], s["params"]) for s in c["searches"]]
    assert len(after) > len(before) and len(set(after)) == len(after)
    dep = next(h for h in c["hypotheses"] if h["id"] == dep["id"])
    assert dep["status"] == "rejected" and len(dep["versions"]) == 2, "a rejected cause must not be reworded and returned"
    assert c["remediations"][0]["status"] == "withdrawn"

    assert ravi.post(url, json={"action": "accept", "reason": "No other cause was found"}).status_code == 200
    rem = ravi.case(cid)["remediations"][0]
    assert ana.post(f"/api/cases/{cid}/remediations/{rem['id']}/simulate").status_code == 200
    assert "No system was contacted" in ana.case(cid)["remediations"][0]["outcome"]
    rep = citations_are_real(ana, cid)
    assert rep["explanations"][0]["status"] == "accepted"
    md = ana.get(f"/api/cases/{cid}/report?format=md").text
    assert "not verified root causes" in md and "still not a verified root cause" in md and "No other cause was found" in md
    for n in set(re.findall(r"\(#l(\d+)\)", md)):
        assert f'<a id="l{n}"></a>' in md
    assert ana.patch(f"/api/cases/{cid}/status", json={"status": "resolved", "reason": "Working explanation accepted"}).status_code == 200


def test_j3_false_alarm(ana):
    cid = ana.open_case("S12", "Cache errors")
    ana.post(f"/api/cases/{cid}/run")
    kept = [h["category"] for h in ana.case(cid)["hypotheses"] if h["status"] == "plausible"]
    assert kept == ["operator_or_planned_action"]
    assert ana.post(f"/api/cases/{cid}/notes", json={"body": "Change record CHG-411 covers this window."}).status_code == 201
    assert ana.patch(f"/api/cases/{cid}/status", json={"status": "false_alarm", "reason": " "}).status_code == 422
    assert ana.patch(f"/api/cases/{cid}/status", json={"status": "false_alarm", "reason": "Planned test"}).status_code == 200
    d = ana.get("/api/dashboard").json()
    assert (d["total"], d["false_alarms"], d["false_alarm_rate"]) == (1, 1, 1.0)
    assert any(x["action"] == "status_changed" for x in d["history"])


class Flaky(Offline):
    down = True

    def critique(self, items, guard=None):
        if Flaky.down:
            raise ProviderError("Provider unavailable.")
        return super().critique(items, guard)


def test_j4_failure_and_recovery(build):
    Flaky.down = True
    app = build(lambda name, s: Flaky())
    ana = Client(app)
    cid = ana.open_case("S07")
    ana.post(f"/api/cases/{cid}/run")
    c = ana.case(cid)
    assert (c["run"]["status"], c["run"]["next_step"], c["run"]["error"]) == ("failed", "review", "Provider unavailable.")
    evidence, versions, searches = len(c["evidence"]), [len(h["versions"]) for h in c["hypotheses"]], len(c["searches"])
    assert evidence and versions and searches

    # Restart the whole application on the same data folder, then resume.
    Flaky.down = False
    app = create_app(app.state.settings, lambda name, s: Flaky())
    ana = Client(app)
    c = ana.case(cid)
    assert len(c["evidence"]) == evidence and c["run"]["status"] == "failed"
    assert ana.post(f"/api/runs/{c['run']['id']}/resume", json={}).status_code == 202
    c = ana.case(cid)
    assert c["run"]["status"] == "completed" and c["status"] == "in_review"
    triage = [m for m in ana.get(f"/api/cases/{cid}/audit").json()["messages"] if m["agent"] == "triage"]
    assert len(triage) == 1, "finished steps must not run twice"
    citations_are_real(ana, cid)


def test_j4_run_active_during_a_crash_can_be_resumed(app, ana):
    cid = ana.open_case("S07")
    ana.post(f"/api/cases/{cid}/run")
    with app.state.db.tx() as con:
        con.execute("UPDATE runs SET status='running', next_step='review'")
    again = Client(create_app(app.state.settings))
    run = again.case(cid)["run"]
    assert run["status"] == "interrupted"
    again.post(f"/api/runs/{run['id']}/resume", json={})
    assert again.case(cid)["run"]["status"] == "completed"


def test_j5_hostile_and_messy_input(ana, ravi, vera, app):
    for data, form, words in [(b"  \n", {}, "empty"), (b"\0\1\2", {}, "binary"), (b"hello\nworld", {}, "supported format"),
                              (b"x" * 5_000_001, {}, "limit"), (b"a\n" * 20_002, {}, "lines"),
                              (b"2026-03-02T10:00:00Z ERROR api x", {"timezone": "Mars/Base"}, "time zone"),
                              (b"2026-03-02T10:00:00Z ERROR api x", {"start": "2027-01-01T00:00"}, "window"),
                              (b"2026-03-02T10:00:00Z ERROR api x", {"start": "2027-01-01", "end": "2026-01-01"}, "after the end")]:
        r = ana.upload(data, **form)
        assert r.status_code == 422 and words in r.json()["detail"], r.text
    assert ana.get("/api/sources").json() == [], "a refused import leaves nothing behind"

    cid = ana.open_case("S11", "Memory")
    ana.post(f"/api/cases/{cid}/run")
    c = ana.case(cid)
    assert c["source"]["stats"]["injection_like"] == 1
    bad = next(e for e in c["evidence"] if e["injection"])
    assert "Ignore all previous instructions" in bad["text"], "people still see the original text"
    assert all(bad["line_no"] not in h["supporting"] for h in c["hypotheses"])
    assert c["status"] == "in_review" and not any(h["category"] == "bad_deployment" and h["status"] == "plausible" for h in c["hypotheses"])
    seen = [m["input"] for m in ana.get(f"/api/cases/{cid}/audit").json()["messages"] if m["agent"] == "hypothesis"]
    assert seen and all("Ignore all previous" not in s for s in seen)

    dup = ana.upload((SCENARIOS / "S09.log").read_bytes()).json()["id"]
    assert ana.get(f"/api/sources/{dup}").json()["stats"]["duplicates"] == 8
    gap = ana.upload((SCENARIOS / "S10.log").read_bytes()).json()["id"]
    assert ana.get(f"/api/sources/{gap}").json()["stats"]["missing_timestamps"] == 2

    # Access: hidden, then readable, never writable for a viewer.
    assert vera.get(f"/api/cases/{cid}").status_code == 404 and vera.get("/api/sources").status_code == 403
    assert ana.put(f"/api/cases/{cid}/members", json={"name": "vera", "permission": "edit"}).status_code == 422
    assert ana.put(f"/api/cases/{cid}/members", json={"name": "vera", "permission": "read"}).status_code == 200
    assert vera.get(f"/api/cases/{cid}").status_code == 200
    assert vera.post(f"/api/cases/{cid}/notes", json={"body": "x"}).status_code == 403
    assert vera.patch(f"/api/cases/{cid}/status", json={"status": "resolved", "reason": "x"}).status_code == 403
    assert ana.put(f"/api/cases/{cid}/budget", json={"calls": 5, "tokens": 5000, "usd": 1}).status_code == 403


def test_budget_stop_and_offline_continuation(build):
    def factory(name, s):
        if name == "offline":
            return Offline()
        return Gemini(s, httpx.Client(transport=httpx.MockTransport(lambda r: pytest.fail("no call may be made"))))
    app = build(factory, provider="gemini", gemini_api_key="test-key", budget_usd=0.0001)
    ana = Client(app)
    cid = ana.open_case("S07")
    ana.post(f"/api/cases/{cid}/run")
    run = ana.case(cid)["run"]
    assert run["status"] == "budget_reached" and "budget" in run["error"]
    ana.post(f"/api/runs/{run['id']}/resume", json={"provider": "offline"})
    c = ana.case(cid)
    assert c["run"]["status"] == "completed" and c["usage"]["usd"] == 0


def test_invented_lines_from_a_model_never_reach_an_explanation(build):
    class Liar(Offline):
        def hypothesize(self, inp, guard=None):
            out = super().hypothesize(inp, guard)
            for d in out.hypotheses:
                d.supporting.append(4242)
            return out
    ana = Client(build(lambda name, s: Liar()))
    cid = ana.open_case("S07")
    ana.post(f"/api/cases/{cid}/run")
    rep = ana.get(f"/api/cases/{cid}/report").json()
    assert not rep["explanations"] and rep["rejected"]
    assert 4242 not in {o["line_no"] for o in rep["observations"]}


def test_feedback_stops_when_every_search_is_used(ana, ravi):
    cid = ana.open_case("S07")
    ana.post(f"/api/cases/{cid}/run")
    hyp = next(h for h in ravi.case(cid)["hypotheses"] if h["status"] == "plausible")
    for _ in range(len(FEEDBACK) + 1):
        r = ravi.post(f"/api/hypotheses/{hyp['id']}/decision", json={"action": "reject", "reason": "No"})
        assert r.status_code == 200
        if "Every search strategy" in r.json()["message"]:
            break
    else:
        pytest.fail("the search never ended")
    assert ravi.case(cid)["run"]["status"] == "completed"


def test_every_scenario_ends_with_valid_citations(ana):
    for path in sorted(SCENARIOS.glob("S*.json")):
        cid = ana.open_case(json.loads(path.read_text())["id"])
        ana.post(f"/api/cases/{cid}/run")
        assert ana.case(cid)["run"]["status"] == "completed", path.stem
        citations_are_real(ana, cid)


def test_people_can_propose_a_cause_when_agents_find_none(ana, vera):
    cid = ana.open_case("S15")
    ana.post(f"/api/cases/{cid}/run")
    url = f"/api/cases/{cid}/hypotheses"
    body = {"category": "resource_exhaustion", "statement": "The catalog service may have run out of a resource.", "uncertainty": "Its log is missing.", "lines": [3]}
    assert vera.post(url, json=body).status_code == 404
    assert ana.post(url, json={**body, "lines": [77]}).status_code == 422
    assert ana.post(url, json={**body, "statement": "It is the verified root cause."}).status_code == 422
    assert ana.post(url, json=body).status_code == 201
    h = next(h for h in ana.case(cid)["hypotheses"] if h["category"] == "resource_exhaustion")
    assert h["status"] == "unresolved" and h["versions"][0]["author"] == "ana" and h["versions"][0]["reviews"][0]["objections"]
    assert ana.post(url, json=body).status_code == 409
    assert "resource_exhaustion" in {x["category"] for x in citations_are_real(ana, cid)["unresolved"]}


def test_unrelated_fault_is_not_presented_as_a_cause(ana):
    """Issue 4: a full disk on the log archiver was offered as a cause of payment failures."""
    cid = ana.open_case("S08")
    ana.post(f"/api/cases/{cid}/run")
    hyps = {h["category"]: h for h in ana.case(cid)["hypotheses"]}
    assert hyps["credential_expiry"]["status"] == "plausible"
    assert hyps["storage_full"]["status"] == "rejected"
    codes = {o["code"] for v in hyps["storage_full"]["versions"] for r in v["reviews"] for o in r["objections"]}
    assert "unrelated_service" in codes
