# Architecture

## Data flow

```mermaid
sequenceDiagram
  actor A as Analyst
  actor R as Reviewer
  participant API
  participant O as Orchestrator
  participant G as Agents
  participant D as SQLite
  A->>API: import log
  API->>D: raw file, events, sequences (write-once)
  A->>API: start investigation
  loop at most 3 rounds
    O->>G: triage or new searches
    G->>D: evidence and the next step, in one transaction
    O->>G: hypotheses, counter-evidence, review
    G->>D: versions, verdicts, messages
  end
  O->>D: report, after its citations are checked
  R->>API: reject with a reason
  API->>O: run searches not used on this case
  A->>API: export report
```

## Agent contracts

Typed definitions are in [`contracts.py`](../incidentroom/contracts.py). Output that does not fit is refused.

| Module | Input | Output | Uses a model |
|---|---|---|---|
| Triage | Case and sequences | Starting lines, linked sequences, reasons | No |
| Evidence | Named search and its parameters | Lines found, lines that are new, search signature | No |
| Hypothesis | Sanitised lines, excluded causes, objections | Up to three causes with cited lines | Gemini or offline rules |
| Review | One draft and the evidence | Verdict, coded objections, confidence cap, next searches | Rules, then Gemini when enabled |
| Report | Saved records | Structured report | No |

## Decisions and their reasons

| Decision | Reason | Cost |
|---|---|---|
| Triage and retrieval are ordinary code | They are repeatable, free and testable | Less flexible than a model that writes its own queries |
| Review rules run before the model, which can only lower a verdict | A persuasive model cannot approve its own claim | Some good causes stay unresolved |
| "Plausible" is the best automatic verdict, with confidence capped at medium | Logs cannot prove a cause | Reports never sound certain |
| A fault counts only if the log links its service to the affected one, by name, shared ID or shared name prefix | Unrelated faults often happen at the same time | A real cause without a written link stays unresolved |
| Search signatures are unique per case, enforced by the database | A rejection must lead to a new search, not to new wording | Searches eventually run out, and the app says so |
| Each step saves its result and the next step together | A crash or outage loses at most one step | A failed model step is paid for again |
| SQLite and plain JavaScript | One start command, no build step or server to install | One computer, modest load |
| Detector weights are stored as JSON | Readable, and loading them cannot run code | Linear models only |

## Safety

- **Evidence:** the file is stored read-only under its SHA-256. Database triggers refuse updates and deletes on events, versions, reviews, reports and audit records. Someone with access to the disk could still alter the files, so this protects against application errors and not against an administrator.
- **Untrusted text:** a flagged line is withheld from prompts and cannot support a claim. People still see the original. The interface never builds HTML from data.
- **No commands:** a test scans the source for process execution. Remediation is stored text.
- **Labels:** the application never opens a label file, and a test checks this.
- **Access:** other people's cases are reported as not found. Only a reviewer can decide on hypotheses or change a budget.

## Files

| Path | Content |
|---|---|
| `incidentroom/parsing.py`, `sanitize.py`, `ingest.py` | From raw bytes to events and sequences |
| `incidentroom/detect.py` | Detector, keyword baseline, rules for unlabelled formats |
| `incidentroom/agents/` | The four agents |
| `incidentroom/orchestrator.py`, `providers.py` | Steps, recovery, budgets, Gemini and offline providers |
| `incidentroom/service.py`, `api.py`, `web/` | Case rules, HTTP interface, workspace |
| `eval/`, `tests/`, `scripts/` | Evaluation, tests, data preparation and training |
