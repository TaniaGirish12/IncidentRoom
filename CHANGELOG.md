# Change log

## Unreleased
- Measured results with Gemini (issue 1).
- The Gemini client waits as long as a rate limit asks, and reports a used-up quota clearly.
- The evaluation no longer scores a provider failure as an answer.
- The reviewer no longer accepts a fault in a service that the log does not link to the affected one (issue 4).
- Eight new scenarios: `python eval/run_workflow.py --set service`.

## v1.0 (28 December 2026)
- People can propose their own hypotheses, with the same review checks.
- Evaluation report with all failures, evidence recall, architecture and backlog.
- **Not included:** measured Gemini results, independent scenario review and usability review. They are open issues.
- Reproduce: `python -m pytest -q`, `python eval/run_detector.py`, `python eval/run_workflow.py`.

## v0.2 (28 December 2026)
- Complete workflow: import, triage, evidence, hypotheses, review, feedback loop, report.
- Web workspace with roles, case sharing, notes, simulated remediation, audit and dashboard.
- Gemini and offline providers, per-case budgets, resumable runs.
- Demonstrate: `python -m incidentroom`, import the sample "errors blamed on a deployment", open a case and start the investigation.

## v0.1 (28 December 2026)
- Proposal, LogHub data preparation, parser, sanitiser.
- Linear anomaly detector and keyword baseline, with held-out evaluation.
- Reproduce: `python -m pytest -q` and `python eval/run_detector.py`.
