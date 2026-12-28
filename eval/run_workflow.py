"""Compare the single agent with the specialised workflow on 15 scenarios.

    python eval/run_workflow.py                      offline rules, free
    python eval/run_workflow.py --provider gemini    needs GEMINI_API_KEY, costs money

Both systems use the same provider and start from the same triaged lines, so the
difference comes from the extra searches and the review.
"""
import argparse
import json
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from incidentroom import config, providers  # noqa: E402
from incidentroom.agents import reviewer  # noqa: E402
from incidentroom.contracts import Draft, HypothesisInput, ReviewInput  # noqa: E402
from incidentroom.db import DB  # noqa: E402
from incidentroom.ingest import import_log  # noqa: E402
from incidentroom.orchestrator import Orchestrator, affected_services, to_line  # noqa: E402
from incidentroom.service import create_case, create_user  # noqa: E402


def judge(kept, gold):
    """kept: list of (category, supporting lines) that the system presents as an explanation."""
    good = set(gold["supporting_lines"])
    cites = [n for _, lines in kept for n in set(lines)]
    causes = set(gold["plausible_causes"])
    return {"kept": [c for c, _ in kept], "cited": len(cites), "cited_correct": sum(n in good for n in cites),
            "relevant": len(good), "relevant_found": len(good & set(cites)),
            "unsupported": [c for c, _ in kept if c not in causes],
            "covered": bool(causes & {c for c, _ in kept}) if causes else None,
            "correct_silence": (not kept) if not causes else None}


def total(rows, system):
    rs = [r[system] for r in rows if not r[system]["error"]]  # an outage is not an answer
    if not rs:
        return {"scored": 0}
    cited = sum(r["cited"] for r in rs)
    hyp = sum(len(r["kept"]) for r in rs)
    cov = [r["covered"] for r in rs if r["covered"] is not None]
    quiet = [r["correct_silence"] for r in rs if r["correct_silence"] is not None]
    return {"scored": len(rs), "provider_failures": len(rows) - len(rs), "explanations_presented": hyp, "evidence_precision": round(sum(r["cited_correct"] for r in rs) / cited, 3) if cited else None,
            "evidence_recall": round(sum(r["relevant_found"] for r in rs) / max(1, sum(r["relevant"] for r in rs)), 3),
            "unsupported_hypotheses": sum(len(r["unsupported"]) for r in rs), "cause_coverage": f"{sum(cov)}/{len(cov)}",
            "correct_when_no_cause": f"{sum(quiet)}/{len(quiet)}",
            "mean_seconds": round(sum(r["seconds"] for r in rs) / len(rs), 4), "model_calls": sum(r["calls"] for r in rs),
            "tokens": sum(r["tokens"] for r in rs), "cost_usd": round(sum(r["usd"] for r in rs), 5),
            "estimated_prompt_tokens_if_sent_to_a_model": sum(r["est_tokens"] for r in rs)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=["offline", "gemini"], default="offline")
    ap.add_argument("--set", choices=["main", "service"], default="main", help="main: the 15 scenarios; service: 8 about unrelated services")
    ap.add_argument("--retry-failed", action="store_true", help="keep the saved results and re-run only scenarios that a provider failure interrupted")
    args = ap.parse_args()
    folder, prefix = {"main": ("scenarios", "workflow"), "service": ("scenarios_service", "service")}[args.set]
    settings = replace(config.load(), provider=args.provider, background=False, demo_fail_step="")
    if args.provider == "gemini" and not settings.gemini_api_key:
        sys.exit("Set GEMINI_API_KEY in .env first.")
    rows, claims = [], []
    out = ROOT / f"eval/results/{prefix}_{args.provider}.json"
    old = json.loads(out.read_text()) if args.retry_failed else None
    kept = {r["id"]: r for r in old["scenarios"] if not (r["single_agent"]["error"] or r["workflow"]["error"])} if old else {}
    made = []

    def factory(name, s):
        made.append(providers.make(name, s))
        return made[-1]

    def waited():
        return sum(getattr(p, "waited", 0) for p in made)
    with tempfile.TemporaryDirectory() as tmp:
        settings = replace(settings, data_dir=Path(tmp))
        db = DB(settings.data_dir)
        orch = Orchestrator(db, settings, factory)
        user = create_user(db, "evaluator", "analyst", "evaluation-only")
        for path in sorted((ROOT / "eval" / folder).glob("*.json")):
            gold = json.loads(path.read_text())
            tz = "UTC"
            sid = import_log(db, settings, name=path.stem + ".log", data=path.with_suffix(".log").read_bytes(), tz_name=tz, user=user)
            seqs = db.all("SELECT * FROM sequences WHERE source_id=? ORDER BY score DESC", sid)
            flagged = [s for s in seqs if s["flagged"]]
            missed = gold["focus_key"] and gold["focus_key"] not in {s["key"] for s in flagged}
            seed = next((s for s in seqs if s["key"] == gold["focus_key"]), None) or (flagged or seqs)[0]

            t0, w0 = time.perf_counter(), waited()
            case = create_case(db, settings, user, sid, gold["title"], [seed["id"]])
            run = orch.start(case, "evaluator", provider="offline" if gold["id"] in kept else None)
            seconds = time.perf_counter() - t0 - (waited() - w0)
            status = db.one("SELECT * FROM runs WHERE id=?", run)
            u = db.one("SELECT SUM(provider LIKE 'gemini%') calls, SUM(tokens_in+tokens_out) tokens, SUM(cost_usd) usd FROM agent_messages WHERE case_id=?", case)
            est = db.one("SELECT SUM(LENGTH(input))/4 n FROM agent_messages WHERE case_id=? AND agent='hypothesis'", case)["n"] or 0
            rep = db.one("SELECT body FROM reports WHERE case_id=? ORDER BY version DESC LIMIT 1", case)
            body = json.loads(rep["body"]) if rep else {"explanations": [], "unresolved": [], "rejected": []}
            multi = judge([(h["category"], h["supporting"]) for h in body["explanations"]], gold)
            multi.update(run=status["status"], error=status["error"], unresolved=[h["category"] for h in body["unresolved"]], rejected=[h["category"] for h in body["rejected"]],
                         seconds=round(seconds, 3), calls=u["calls"], tokens=u["tokens"], usd=u["usd"], est_tokens=est)

            focus = json.loads(db.one("SELECT output FROM agent_messages WHERE case_id=? AND agent='triage'", case)["output"])["focus_lines"]
            ev = {e["line_no"]: to_line(e) for e in db.all("SELECT * FROM events WHERE source_id=?", sid)}
            single_provider = factory("offline" if gold["id"] in kept else args.provider, settings)
            t0, w0 = time.perf_counter(), waited()
            inp = HypothesisInput(evidence=[ev[n] for n in focus])
            try:
                drafts, err = single_provider.hypothesize(inp).hypotheses, None
            except providers.ProviderError as exc:
                drafts, err = [], str(exc)
            single = judge([(d.category, d.supporting) for d in drafts], gold)
            single.update(error=err, seconds=round(time.perf_counter() - t0 - (waited() - w0), 5), calls=len(single_provider.calls) if args.provider != "offline" else 0,
                          tokens=sum(c.tokens_in + c.tokens_out for c in single_provider.calls), usd=sum(c.cost_usd for c in single_provider.calls), est_tokens=len(inp.model_dump_json()) // 4)
            rows.append({"id": gold["id"], "title": gold["title"], "split": gold["split"], "source": gold["source"], "plausible_causes": gold["plausible_causes"],
                         "triage_missed_the_sequence": bool(missed), "rerun_after_provider_failure": bool(old), "single_agent": single, "workflow": multi})
            if gold["id"] in kept:  # the free offline pass above only prepared the claim check below
                rows[-1] = kept[gold["id"]]

            own = {e["line_no"] for e in db.all("SELECT e.line_no FROM events e JOIN sequence_events se ON se.event_id=e.id WHERE se.sequence_id=?", seed["id"])}
            lines = [x.model_copy(update={"context": gold["source"] != "synthetic" and n not in own}) for n, x in ev.items()]
            for c in gold["claims"]:
                verdict = reviewer.run(ReviewInput(draft=Draft(category=c["category"], statement=c["statement"], supporting=c["cites"], confidence="medium", uncertainty="Not stated."), evidence=lines,
                                                   affected_services=affected_services(db, case)))
                got = "supported" if verdict.verdict == "plausible" else "unsupported"
                claims.append({"id": c["id"], "split": gold["split"], "expected": c["expected"], "got": got, "correct": got == c["expected"], "codes": [o.code for o in verdict.objections]})
    parts = {"all": rows, "dev": [r for r in rows if r["split"] == "dev"], "heldout": [r for r in rows if r["split"] == "heldout"]}
    acc = lambda cs: {"correct": sum(c["correct"] for c in cs), "n": len(cs), "accuracy": round(sum(c["correct"] for c in cs) / len(cs), 3)}  # noqa: E731
    result = {"provider": args.provider, "model": settings.gemini_model if args.provider == "gemini" else None,
              "summary": {k: {s: total(v, s) for s in ("single_agent", "workflow")} for k, v in parts.items() if v},
              "review_accuracy": {"all": acc(claims), "heldout": acc([c for c in claims if c["split"] == "heldout"]),
                                  "supported_claims": acc([c for c in claims if c["expected"] == "supported"]), "unsupported_claims": acc([c for c in claims if c["expected"] == "unsupported"])},
              "review_errors": [c for c in claims if not c["correct"]], "scenarios": rows}
    out.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({k: result[k] for k in ("summary", "review_accuracy", "review_errors")}, indent=1))
    for r in rows:
        print(r["id"], r["split"], "| gold", r["plausible_causes"], "| single", r["single_agent"]["kept"], "| workflow", r["workflow"]["kept"], "unresolved", r["workflow"]["unresolved"], "rejected", r["workflow"]["rejected"], r["workflow"]["run"])


if __name__ == "__main__":
    main()
