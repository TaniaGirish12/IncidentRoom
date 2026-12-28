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

**Next:** storage, agents, API and interface.
