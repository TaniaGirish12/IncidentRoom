# IncidentRoom

IncidentRoom helps an operations team investigate an incident from its logs. It finds abnormal sequences, proposes possible causes, and challenges weak claims before anything reaches the report. Every observation links to an exact log line, and no cause is ever called verified.

![A case: hypotheses on the left, original log lines on the right](docs/images/case.jpg)

## Start

You need Python 3.12 or later. No GPU, account or API key is required.

```bash
git clone https://github.com/TaniaGirish12/IncidentRoom.git
cd IncidentRoom
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m incidentroom
```

Open <http://127.0.0.1:8000>. Demo accounts are `ana` (analyst), `ravi` (reviewer) and `vera` (viewer). The password is in `.env.example`.

**To use Gemini,** copy `.env.example` to `.env`, set `INCIDENTROOM_PROVIDER=gemini` and add your `GEMINI_API_KEY`. On the free tier, Google may use what you send to improve its products, so do not send private logs.

## Five-minute demo

1. Sign in as `ravi`. Under **Logs**, import the sample "errors blamed on a deployment".
2. Pick the flagged sequence, open a case and start the investigation.
3. The deployment is rejected because the errors began before it. Select a line number to see the original record.
4. Reject the remaining cause. The agents run searches they have not used before.
5. Accept or revise a cause, simulate the action, then export the report.

To show recovery, start with `INCIDENTROOM_DEMO_FAIL_STEP=review .venv/bin/python -m incidentroom`. Each run stops once at the review step, and **Resume** continues without repeating finished steps.

![An imported log: event timeline above the flagged sequences](docs/images/log.jpg)

## How it works

```mermaid
flowchart LR
  L[Log file] --> I[Validate, hash, parse]
  I --> R[(Write-once evidence)]
  R --> T[Triage agent]
  T --> E[Evidence agent]
  E --> H[Hypothesis agent]
  H --> C[Search for counter-evidence]
  C --> V[Review agent]
  V -- doubt or rejection: a new search --> E
  V --> P[Report, citations checked]
  U[Human reviewer] -- accept, revise, reject --> P
  U -- rejection --> E
```

Contracts, data flow and design decisions are in [docs/architecture.md](docs/architecture.md).

## Results

| Measure | Baseline | IncidentRoom |
|---|---|---|
| Anomaly F1, 200 held-out HDFS blocks | 0.662 (keywords) | **1.000** |
| Anomaly F1, 20,000 blocks at the natural rate | 0.133 (keywords, template text only) | **0.975** |
| Anomaly F1, 219 blocks with patterns unseen in training | not measured | 0.702 |
| Unsupported causes presented, 15 scenarios (v1.0) | 6 of 22 (single agent) | **1 of 15** |
| Evidence precision / recall, 15 scenarios (v1.0) | 0.857 / 0.651 | **0.939 / 0.730** |
| Unsupported causes presented, 8 new scenarios about unrelated services | 4 of 12 (v1.0 reviewer) | **0 of 7** (current reviewer) |
| **Gemini:** unsupported causes presented, 15 scenarios | 6 of 18 (single agent) | **0 of 13** |
| **Gemini:** evidence precision / recall, 15 scenarios | 0.787 / 0.651 | **0.895 / 0.810** |

**Read these with care.** One author wrote the rules and the scenarios, and Gemini was run once per scenario. Rows without "Gemini" use the offline rules. The results show what review adds to a single agent. They do not predict quality on unfamiliar incidents. Method, failures and missing evidence are in [docs/evaluation.md](docs/evaluation.md).

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/python eval/run_detector.py
.venv/bin/python eval/run_workflow.py
```

The tests cover the parser, each agent, the Gemini client (with simulated replies), safety rules and the five user journeys.

## Cost

Offline mode is free. The defaults allow 12 model calls, 60,000 tokens and USD 0.05 per case. The limit is checked before each call, and failed calls are recorded.

With `gemini-3.5-flash-lite` (USD 0.30 per million input tokens and 2.50 per million output tokens, read on 28 December 2026), the 15 test incidents cost USD 0.002 each on average and 0.007 at most, at list prices. The free tier allows 15 requests per minute, so the app sometimes waits up to a minute.

## Known limitations

- **Few Gemini measurements.** It was measured on 15 scenarios, once each. Its answers can differ between runs.
- **A real cause can stay unresolved.** If no log line links the faulty service to the affected one, the reviewer keeps the cause as unresolved and a person must decide.
- **The cause catalogue has 12 entries.** Offline mode recognises only wording it knows.
- **Injection detection uses patterns.** A new phrasing can pass the filter. Schema checks, line checks and the absence of any command execution limit the damage.
- **It is built for one computer.** It uses SQLite, listens only locally and ships demo accounts. It is not hardened for the internet.
- **Supported formats:** HDFS, and lines in the form `timestamp LEVEL service message`.

## Next version

1. Complete the independent reviews ([2](https://github.com/TaniaGirish12/IncidentRoom/issues/2), [3](https://github.com/TaniaGirish12/IncidentRoom/issues/3)).
2. Improve precision on unseen patterns ([5](https://github.com/TaniaGirish12/IncidentRoom/issues/5)).

## Project records

[Proposal](docs/proposal.md) · [Progress](PROGRESS.md) · [Backlog](BACKLOG.md) · [Change log](CHANGELOG.md) · [Usability review](docs/usability-review.md) · [Scenario review](docs/scenario-review.md)

Log data comes from [LogHub](https://github.com/logpai/loghub) (Zhu et al., ISSRE 2023). See [data/README.md](data/README.md) for its licence. This project was developed with the AI assistant Claude Code.
