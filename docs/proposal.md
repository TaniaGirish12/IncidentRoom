# IncidentRoom: project proposal

Multi-agent log investigation · Deep Learning and Generative AI, final project · 28 December 2026

## 1. Problem statement

After an incident, an operations team has thousands of log lines and little time. Two mistakes are common:

1. **Missing the signal.** The abnormal sequence is buried in routine records.
2. **Overclaiming the cause.** An anomaly gets reported as a root cause, although the logs only show that something unusual happened.

A language model makes the second problem worse, because it writes a confident explanation whether or not the log supports one. IncidentRoom separates the two questions. A detector, measured against benchmark labels, says *which sequences are abnormal*. Agents then propose *possible* causes, a reviewer attacks weak ones, and every observation in the final report links to exact log lines. A cause is never reported as verified.

## 2. Intended users

| User | Goal | Permission |
|---|---|---|
| Incident analyst | Import logs, triage anomalies, run an investigation | Create and edit own cases |
| Incident reviewer | Challenge, accept, reject or revise hypotheses | Decide on hypotheses, raise budgets |
| Viewer (for example a service owner) | Read the outcome | Read cases shared with them |

The operations team, services and remediation are simulated. The tool connects to no real infrastructure.

## 3. Five end-to-end user journeys

| # | Journey | Success means |
|---|---|---|
| J1 | **Import and triage.** An analyst imports an HDFS log with a time filter and sees ranked abnormal sequences. | Raw file hash unchanged, out-of-window lines counted, anomalies listed with reasons |
| J2 | **Full lifecycle.** Import, triage, hypothesis, reviewer objection, revision, export. | Rejection starts a search not used before; exported report cites only real lines |
| J3 | **False alarm.** The analyst closes a case as a false alarm. | Status, reason and dashboard false-alert count all update |
| J4 | **Failure and recovery.** The model provider fails during a run, then the run is resumed. | Finished steps are kept, not repeated; the case completes after resume |
| J5 | **Hostile and messy input.** Injection-like text, duplicates, missing timestamps, an oversized file, a user without access. | Raw text preserved, instruction ignored and flagged, bad input refused with a clear message, access denied |

## 4. Functional requirements

| ID | Requirement |
|---|---|
| F1 | Import a fixed log collection with time zone, time filter and size limits |
| F2 | Parse, preserve event IDs and timestamps, group events into sequences |
| F3 | Detect abnormal sequences and explain why each was flagged |
| F4 | Correlate events by timestamp, service or block identifier, and repeat pattern |
| F5 | Separate triage, evidence, hypothesis and review modules with typed contracts |
| F6 | Human accept, reject and revise, with exact supporting lines attached |
| F7 | A rejection triggers a *different* evidence search, checked by query signature |
| F8 | Structured report: anomaly, evidence, competing explanations, confidence limits, simulated next checks |
| F9 | Case notes, statuses, unresolved hypotheses, simulated remediation |
| F10 | Dashboard: case volume, false alerts, investigation history |

## 5. Non-functional requirements

| ID | Requirement | How it is enforced |
|---|---|---|
| N1 | Raw logs immutable | SHA-256, read-only stored copy, database triggers that refuse update and delete |
| N2 | No real commands | No process-execution code; an automated test scans the source for it |
| N3 | Labels separate from causes | Benchmark labels live in evaluation files and never reach the application or an agent |
| N4 | Untrusted log text | Sanitised copy for display and prompts, injection flag, original kept |
| N5 | Budgets and limits | Upload size, line count, and per-case call, token and cost limits |
| N6 | Auditability | Append-only agent messages and audit log, separate from evidence |
| N7 | Reproducible | One start command, sample configuration without secrets, offline mode, CPU only |

## 6. Dataset access and licence review

- **Source:** LogHub HDFS_v1, <https://github.com/logpai/loghub> (archive on Zenodo, record 8196385).
- **Content:** 11,175,629 lines, 575,061 blocks, of which 16,838 are labelled anomalous (2.9%).
- **Licence:** free for research or academic work. Use or distribution must reference the repository, cite the paper and include the licence notice. A small subset can therefore be committed with attribution. The full archive is not committed.
- **What the labels cover:** normal or anomalous *per block*. They do **not** state a root cause, so detection can be scored on them and causes cannot.
- **Second source:** short synthetic multi-service logs written by us, needed to test conflicting evidence, missing timestamps and injection text. They are marked as synthetic.

## 7. Architecture

```mermaid
flowchart LR
  U[Analyst or reviewer] --> UI[Web workspace]
  UI --> API[FastAPI: validation, roles]
  API --> ING[Ingest: hash, parse, sanitise]
  ING --> RAW[(Immutable raw logs)]
  ING --> EV[(Events and sequences)]
  API --> ORC[Orchestrator: checkpoints, budget]
  ORC --> T[Triage agent]
  ORC --> R[Evidence agent]
  ORC --> H[Hypothesis agent]
  ORC --> V[Review agent]
  EV --> T --> R --> H --> V
  V -- objection: new search strategy --> R
  V --> REP[Report builder: checks citations]
  H & V -.-> P[Provider: Gemini or offline rules]
  ORC --> AUD[(Append-only audit)]
```

**Technologies:** Python, FastAPI, SQLite, scikit-learn (training only), Gemini API over HTTPS, plain JavaScript interface with no build step, pytest, GitHub Actions.

## 8. Methodology

1. **Parsing.** Map HDFS lines to the published LogHub event templates E1 to E29. Mask variable parts of other formats.
2. **Detection.** A lightweight classifier over event counts, trained on CPU, stored as readable JSON weights.
3. **Evidence.** Named search strategies (same sequence, time neighbourhood, same service, repeats, counter-evidence and so on). Each search is recorded.
4. **Hypotheses.** Two to three competing causes, each citing line IDs.
5. **Review.** Deterministic checks first (does the citation exist, does it support the claim, does the cause precede the symptom, is there counter-evidence, is certainty overstated). The model reviewer may only make a verdict stricter.
6. **Report.** Assembled from database records. The model never writes citations directly into it.

## 9. Baselines

- **Detection:** keyword rule that flags any sequence with a warning, error or exception.
- **Investigation:** single agent that reads the sequence once and writes hypotheses, without a further search or a reviewer. It uses the same provider.

## 10. Evaluation plan and success criteria

These targets were set before the system was evaluated.

| Measure | Data | Target |
|---|---|---|
| Anomaly F1 | At least 40 held-out labelled sequences (we plan 200) | ≥ 0.90 and at least 0.10 above the keyword baseline |
| Evidence precision | 15 annotated incident scenarios | Higher than the single agent |
| Unsupported hypotheses | Same 15 | At least 50% fewer than the single agent |
| Cause coverage | Same 15 | No more than 10 points below the single agent, so rejecting everything does not win |
| Review accuracy | Planted good and bad claims | ≥ 0.80 |
| Citation validity | Every generated report | 100% |
| Journeys | J1 to J5 | 5 of 5 pass after integration |
| Cost | Per incident | ≤ USD 0.05 |
| Usability | 3 or more people outside the team | Every critical defect reproduced and answered |

All failures are reported, including missed targets.

## 11. Milestones

| Milestone | Content | Target |
|---|---|---|
| v0.1 | Proposal, data preparation, parsing, detector and baseline | 28 Dec 2026 |
| v0.2 | Agents, storage, API and interface working end to end | 28 Dec 2026 |
| v1.0 | Tests, evaluation, documentation | 28 Dec 2026 |
| After v1.0 | Live Gemini evaluation, independent scenario review, usability review, fixes | January 2027, weekly entries in PROGRESS.md |

## 12. Risks

| Risk | Response |
|---|---|
| Model invents evidence | Citations are checked against stored line IDs before a claim is accepted |
| Prompt injection in logs | Text is redacted for prompts, treated as data, and output is schema-checked |
| API outage, quota or cost | Checkpointed runs, per-case budget, offline provider |
| HDFS sequences repeat heavily, so scores look too good | Also report results on patterns never seen in training and at the natural anomaly rate |
| Authors annotate their own scenarios | Disclosed; independent second review tracked as an open task |

## 13. Responsibilities

| Member | Leads | Also reviews |
|---|---|---|
| Tania Girish | Orchestration, agent contracts, Gemini integration | Evaluation |
| Member B (name to be added) | Data preparation, parsing, detector, detection evaluation | Agents |
| Member C (name to be added) | Interface, usability review, scenario review, documentation | API and storage |

These are planned responsibilities. Actual contributions are recorded in PROGRESS.md. Every member must be able to explain the whole system.
