# Evaluation report

28 December 2026, v1.0. Raw results: [detector.json](../eval/results/detector.json), [workflow_offline_v1.0.json](../eval/results/workflow_offline_v1.0.json). Sections 1 to 5 describe v1.0 and are unchanged. Section 6 covers the later fix for S08 and section 7 the live Gemini run.

## Targets set in the proposal

| Measure | Target | Result | Met |
|---|---|---|---|
| Anomaly F1 | ≥ 0.90, and 0.10 above the baseline | 1.000 against 0.662 | Yes |
| Evidence precision | Above the single agent | 0.939 against 0.857 | Yes, offline |
| Unsupported hypotheses | At least 50% fewer | 1 against 6 | Yes, offline |
| Cause coverage | At most 10 points lower | 13 of 13 against 12 of 13 | Yes, offline |
| Review accuracy | ≥ 0.80 | 0.982 (55 of 56 claims) | Yes, offline |
| Citation validity | 100% | Every line shown matched the original in all 15 scenarios | Yes |
| Journeys | 5 of 5 | 5 of 5 | Yes |
| Cost per incident | ≤ USD 0.05 | Gemini: 0.002 on average, 0.007 at most (section 7) | Yes |
| Usability | At least 3 people | **Not done** | Open |

## 1. Anomaly detection

The detector is a logistic regression over event counts. It was trained on 2,000 LogHub blocks; its settings were chosen on 500 others. The baseline flags any warning, error or alarm word.

| Test data | Blocks | Method | Precision | Recall | F1 |
|---|---|---|---|---|---|
| Held-out raw logs | 200 (60 anomalous) | Keywords | 0.573 | 0.783 | 0.662 |
| | | Detector | 1.000 | 1.000 | 1.000 |
| Natural anomaly rate | 20,000 (565 anomalous) | Keywords, template text only | 0.075 | 0.628 | 0.133 |
| | | Detector | 0.951 | 1.000 | 0.975 |
| Natural rate, patterns unseen in training | 219 (33 anomalous) | Detector | 0.541 | 1.000 | 0.702 |

**The perfect score overstates the detector.** HDFS repeats a small number of event patterns, and only 4 of the 200 held-out blocks have a pattern that training lacked. The last row is the better guide to new situations: no anomaly is missed, but nearly half of the alarms are false. The baseline on the 20,000 blocks sees only template text, because that file has no raw lines, so its two rows are not directly comparable.

## 2. Single agent and specialised workflow

Both start from the same triaged lines and use the same hypothesis step. The single agent stops there. The workflow adds searches, counter-evidence and review.

Six scenarios use real LogHub blocks and nine are synthetic. They cover conflicting evidence, duplicates, missing timestamps, injected instructions, misleading alarms and incomplete logs. The answer key was [committed](https://github.com/TaniaGirish12/IncidentRoom/commit/e43aeb3) before the agents were written. Five scenarios were for development and ten were held out.

| Measure | Single, all 15 | Workflow, all 15 | Single, 10 held-out | Workflow, 10 held-out |
|---|---|---|---|---|
| Causes presented | 22 | 15 | 15 | 10 |
| Unsupported causes | 6 | **1** | 5 | **1** |
| Evidence precision | 0.857 | **0.939** | 0.893 | **0.944** |
| Evidence recall | 0.651 | **0.730** | 0.744 | **0.791** |
| A plausible cause found | 12 of 13 | **13 of 13** | 8 of 8 | 8 of 8 |
| Silent when no cause is supported | 1 of 2 | **2 of 2** | 1 of 2 | **2 of 2** |
| Mean computing time | under 0.001 s | about 0.03 s | | |
| Model cost | USD 0 | USD 0 | | |

**Trade-off.** The workflow takes far more computing time, although both are instant offline. Its hypothesis prompts alone would be about 2.3 times larger with a model (roughly 22,900 against 9,900 tokens over 15 scenarios, at four characters per token). Review calls would add to that. "Time" here is machine time; we did not measure how long people take.

### Review accuracy

Each scenario has planted claims: a good one, one worded as certain, a wrong cause and one with an invented line. The rule-based reviewer judged 55 of 56 correctly, and 35 of 36 on held-out scenarios. This tests the review module, not human analysts.

## 3. Failures

| Case | What went wrong | Status |
|---|---|---|
| S08 | A full disk on the log archiver is kept as a plausible cause of payment failures, beside the correct expired certificate. The reviewer weighs lines but does not check which service is affected. | [Issue 4](https://github.com/TaniaGirish12/IncidentRoom/issues/4). Fixed after v1.0, see section 6 |
| S01, S05, S07 | A second cause that the key calls plausible stays unresolved | Accepted: caution is intended |
| S02 and others | The agent cites the line that names the condition and misses context such as the delete requests | Limits recall |
| Unseen patterns | 28 false alarms among 186 normal blocks | [Issue 5](https://github.com/TaniaGirish12/IncidentRoom/issues/5) |

## 4. Threats to validity

1. **Same author.** The rules, scenarios and key come from one author working with an AI assistant. Committing the key first stops later adjustment to results. It does not stop shared assumptions, so these scores are probably optimistic. [Issue 2](https://github.com/TaniaGirish12/IncidentRoom/issues/2) asks for an independent review.
2. **Offline rules.** Everything in section 2 uses them. Section 7 has the model results.
3. **Small sample.** Fifteen scenarios cannot support statistical claims.
4. **Labels are not causes.** LogHub labels support section 1 only. The causes in section 2 are our judgement.

## 5. Journeys after integration

| Journey | Test in [test_journeys.py](../tests/test_journeys.py) | Result |
|---|---|---|
| J1 Import and triage | `test_j1_import_and_triage` | Pass |
| J2 Full lifecycle | `test_j2_full_lifecycle` | Pass |
| J3 False alarm | `test_j3_false_alarm` | Pass |
| J4 Failure and recovery | `test_j4_...` (provider outage with restart, and a crash during a run) | Pass |
| J5 Hostile and messy input | `test_j5_hostile_and_messy_input` | Pass |

The J2 test found a real defect: simulating a remediation crashed. A walk through the interface found two more. The report left out the reviewer's reason for a rejection, and a person could not propose a cause when the agents found none. All three are fixed.

## 6. After v1.0: the affected-service check

**Problem.** In S08 the reviewer accepted a fault in a service that had nothing to do with the incident.

**Method.** S08 could no longer serve as a fair test, so eight new scenarios were [committed](https://github.com/TaniaGirish12/IncidentRoom/commit/14e041f) before the reviewer was changed. Four have an unrelated fault beside the real problem. Four are controls in which the cause really is in another service, so distrusting every other service would fail.

**Change.** The reviewer works out which services the log links to the affected one: by name, by a shared request or job ID, or by a shared name prefix. A fault in an unlinked service no longer counts as support.

| 8 new scenarios, offline | Single agent | v1.0 reviewer | New reviewer |
|---|---|---|---|
| Causes presented | 15 | 12 | 7 |
| Unsupported causes | 7 | 4 | **0** |
| Evidence precision | 0.522 | 0.600 | **1.000** |
| Evidence recall | 1.000 | 1.000 | 0.917 |
| A plausible cause found | 7 of 7 | 7 of 7 | **6 of 7** |
| Planted claims judged correctly | not applicable | 26 of 30 | 29 of 30 |

**New failure, R04.** A storage node fills up and photo uploads fail, but no line links the two services. The cause now stays unresolved instead of plausible. We accept this: the claim stays visible with its objection, and a reviewer can still accept it.

**Original 15 scenarios.** Unsupported causes fall from 1 to 0 and no plausible cause is lost. This is a regression check, not new evidence, because S08 prompted the change.

**Limits.** The same author wrote these scenarios with the intended fix in mind, and eight is few. The prefix rule can also link services that only share a first word. Raw results: [before](../eval/results/service_offline_before.json), [after](../eval/results/service_offline.json).

## 7. Live Gemini run

Model `gemini-3.5-flash-lite`, free tier, 28 December 2026, with the reviewer from section 6. Both systems use the same model. [Results](../eval/results/workflow_gemini.json).

| 15 scenarios | Single agent | Workflow |
|---|---|---|
| Causes presented | 18 | 13 |
| Unsupported causes | 6 | **0** |
| Evidence precision | 0.787 | **0.895** |
| Evidence recall | 0.651 | **0.810** |
| A plausible cause found | 11 of 13 | **13 of 13** |
| Silent when no cause is supported | 2 of 2 | 2 of 2 |
| Mean time, without rate-limit waits | **5.7 s** | 9.9 s |
| Model calls, retries included | **24** | 58 |
| Tokens | **20,751** | 70,088 |
| Cost at list price, all 15 | **USD 0.011** | USD 0.034 |

**Trade-off.** The workflow costs about three times as much and takes nearly twice as long. In return it presented no unsupported cause and found more of the relevant lines.

**First attempt, not usable.** The free tier allows 15 requests per minute. The client gave up after about six seconds, so provider failures hit four scenarios: S09, S10, S14 and S15. The script also scored those failures as deliberate silence, which even made S15 look correct. We changed three things:

1. The client now waits as long as Google asks, up to 65 seconds. For a longer wait it stops with a clear message, and the run can be resumed.
2. The evaluation no longer scores a provider failure as an answer.
3. We re-ran both systems on those four scenarios only and kept the other eleven results. The [first attempt](../eval/results/workflow_gemini_first_attempt.json) is published as it was.

**Limits.** Each scenario ran once, and a model can answer differently next time. The review step combines fixed rules with a model critique, and we did not measure what each part adds. S08 prompted the reviewer fix, so its result is not independent. The time figures include short retries when Google's servers were busy. The eight scenarios of section 6 were not run with Gemini.

## Reproduce

```bash
.venv/bin/python -m pytest -q
.venv/bin/python eval/run_detector.py
.venv/bin/python eval/run_workflow.py
.venv/bin/python eval/run_workflow.py --set service
```

With a key in `.env`, add `--provider gemini` to either of the last two commands. This can cost money. Add `--retry-failed` to re-run only scenarios that an outage interrupted.
