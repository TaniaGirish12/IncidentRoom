# Progress log

Updated at least weekly. Each entry says what was done, by whom, what was measured and what went wrong.
Code so far was written with the AI assistant Claude Code; commits carry a co-author line.

## 28 December 2026: v0.1, feasibility and baseline

**Contributor:** Tania Girish, with Claude Code.

- Wrote the proposal, with success criteria fixed before any evaluation.
- Built disjoint HDFS splits from the checksum-verified LogHub archive.
- Wrote the parser. Its template IDs match LogHub's own on all 240 raw blocks.
- Trained a CPU-only linear detector and compared it with a keyword baseline.

| Data | Keyword F1 | Detector F1 |
|---|---|---|
| 200 held-out blocks (30% anomalous) | 0.662 | 1.000 |
| 20,000 blocks at the natural rate | 0.133 (template words only) | 0.975 |
| 219 of those with patterns never seen in training | not measured | 0.702 |

**Obstacle.** The perfect score is misleading. Only 4 of the 200 held-out blocks have an event pattern that training did not contain. On unseen patterns precision falls to 0.54, although no anomaly is missed.

**Commits:** [922e1ff](https://github.com/TaniaGirish12/IncidentRoom/commit/922e1ff), [977407c](https://github.com/TaniaGirish12/IncidentRoom/commit/977407c)

## 28 December 2026: v0.2, integrated workflow

**Contributor:** Tania Girish, with Claude Code.

- Froze 15 scenarios and their key ([e43aeb3](https://github.com/TaniaGirish12/IncidentRoom/commit/e43aeb3)), then wrote the agents ([8c46a51](https://github.com/TaniaGirish12/IncidentRoom/commit/8c46a51)).
- Added storage, recovery, budgets, API and workspace ([e9e8114](https://github.com/TaniaGirish12/IncidentRoom/commit/e9e8114), [ed6a9bd](https://github.com/TaniaGirish12/IncidentRoom/commit/ed6a9bd), [c5257e4](https://github.com/TaniaGirish12/IncidentRoom/commit/c5257e4), [8b00586](https://github.com/TaniaGirish12/IncidentRoom/commit/8b00586)).
- Tested the five journeys ([c8cc51e](https://github.com/TaniaGirish12/IncidentRoom/commit/c8cc51e)).

**Experiment.** With the offline rules, the workflow presented 1 unsupported cause and the single agent presented 6.

**Obstacles and fixes.** The lifecycle test showed that simulating a remediation crashed. The browser walk-through showed that the report omitted the reviewer's reason. Both were fixed before the commit.

**Design change.** Confidence is now capped at medium until a reviewer has looked at a hypothesis, because an unreviewed draft was shown as "high".

## 28 December 2026: v1.0, tests, evaluation and documentation

**Contributor:** Tania Girish, with Claude Code.

- People can now propose a cause themselves. Before this, a case where the agents found nothing was a dead end.
- Added evidence recall to the comparison, because precision alone rewards citing little.
- Wrote the evaluation report, architecture, backlog and review forms.

**Still open:** live Gemini results ([1](https://github.com/TaniaGirish12/IncidentRoom/issues/1)), independent scenario review ([2](https://github.com/TaniaGirish12/IncidentRoom/issues/2)), usability review ([3](https://github.com/TaniaGirish12/IncidentRoom/issues/3)), and the reviewer error in S08 ([4](https://github.com/TaniaGirish12/IncidentRoom/issues/4)).

**Team:** Members B and C have not contributed yet. Their names still need to be added to the proposal.

## 28 December 2026: reviewer checks the affected service

**Contributor:** Tania Girish, with Claude Code. [Issue 4](https://github.com/TaniaGirish12/IncidentRoom/issues/4), scenarios in [14e041f](https://github.com/TaniaGirish12/IncidentRoom/commit/14e041f).

- Committed eight new scenarios first. The v1.0 reviewer failed on all four with an unrelated fault, so S08 was not a single case.
- After the fix, unsupported causes on the new set fell from 4 to 0.
- **Cost of the change:** in R04 a real cause stays unresolved, because no log line links the two services.

## 28 December 2026: live Gemini evaluation

**Contributor:** Tania Girish, with Claude Code. [Issue 1](https://github.com/TaniaGirish12/IncidentRoom/issues/1).

- With Gemini, the single agent presented 6 unsupported causes and the workflow none. The workflow cost about three times as much.
- **Obstacle:** the first attempt hit the free tier's limit of 15 requests per minute, and the script counted those failures as answers. Both faults are fixed, and the four affected scenarios were run again.
