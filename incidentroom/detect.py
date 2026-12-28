"""Anomaly detection. It says a sequence is unusual, never why it happened.

HDFS block sequences use a linear classifier trained on LogHub labels.
Other formats have no labels here, so they use transparent rules and are
reported with that weaker basis.
"""
import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

MODEL_PATH = Path(__file__).parent / "data" / "hdfs_detector.json"
TEMPLATES = [f"E{i}" for i in range(1, 30)]
FEATURES = [f"count:{t}" for t in TEMPLATES] + [f"has:{t}" for t in TEMPLATES] + ["length", "unfinished_writes"]
ALARM = re.compile(r"\b(error|exception|fail(?:ed|ure)?|timed? ?out|refused|denied|unavailable|fatal|panic|killed|interrupted)\b", re.I)


def featurize(trace: list[str]) -> list[float]:
    c = Counter(trace)
    return (
        [math.log1p(c[t]) for t in TEMPLATES]
        + [float(c[t] > 0) for t in TEMPLATES]
        + [math.log1p(len(trace)), float(max(0, c["E5"] - c["E9"] - c["E6"]))]
    )


@lru_cache(maxsize=1)
def model() -> dict:
    return json.loads(MODEL_PATH.read_text())


def score_hdfs(trace: list[str]) -> tuple[float, list[tuple[str, float]]]:
    """Probability-like score and the features that pushed it up most."""
    m = model()
    contrib = [(x - mu) / sd * w for x, mu, sd, w in zip(featurize(trace), m["mean"], m["scale"], m["weights"])]
    z = m["bias"] + sum(contrib)
    top = sorted(zip(FEATURES, contrib), key=lambda p: -p[1])[:3]
    return 1 / (1 + math.exp(-max(-500, min(500, z)))), [(f, round(v, 2)) for f, v in top if v > 0.2]


def keyword_baseline(events: list[dict]) -> bool:
    """Baseline: any warning-or-worse level, or any alarm word."""
    return any((e["level"] or "") in ("WARN", "ERROR", "FATAL") or ALARM.search(e["message"]) for e in events)


def score_generic(events: list[dict], template_freq: Counter) -> tuple[float, list[str]]:
    """Rule score for unlabelled formats: severity, alarm words, rarity and bursts."""
    n = len(events)
    severe = sum((e["level"] or "") in ("ERROR", "FATAL") for e in events)
    warns = sum((e["level"] or "") == "WARN" for e in events)
    words = sum(bool(ALARM.search(e["message"])) for e in events)
    repeats = max(Counter(e["template_id"] for e in events if (e["level"] or "") in ("WARN", "ERROR", "FATAL")).values(), default=0)
    rare = sum(template_freq[e["template_id"]] == 1 for e in events)
    reasons, score = [], 0.0
    if severe:
        score += min(0.6, 0.35 + 0.1 * severe)
        reasons.append(f"{severe} of {n} events are ERROR or FATAL")
    if warns:
        score += min(0.25, 0.1 * warns)
        reasons.append(f"{warns} warning events")
    if words:
        score += 0.1
        reasons.append(f"{words} messages contain an alarm word")
    if repeats >= 3:
        score += 0.1
        reasons.append(f"one warning or error pattern repeats {repeats} times")
    if rare and (severe or warns):
        score += 0.05
        reasons.append(f"{rare} patterns occur only once in this log")
    return min(score, 0.99), reasons


GENERIC_THRESHOLD = 0.4


def describe_feature(name: str, trace: list[str]) -> str:
    from .parsing import HDFS_TEMPLATES
    text = {tid: t for tid, _, t in HDFS_TEMPLATES}
    kind, _, tid = name.partition(":")
    if kind == "count":
        return f"{tid} seen {trace.count(tid)}×: {text[tid]}"
    if kind == "has":
        return f"{tid} {'present' if tid in trace else 'absent'}: {text[tid]}"
    if kind == "length":
        return f"sequence length {len(trace)}"
    return "more block writes started than finished"
