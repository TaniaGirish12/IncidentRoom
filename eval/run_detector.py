"""Score the detector and the keyword baseline on data not used for fitting."""
import csv
import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from incidentroom.detect import ALARM, keyword_baseline, model, score_hdfs  # noqa: E402
from incidentroom.parsing import HDFS_TEMPLATES, parse_line  # noqa: E402


def metrics(y, p):
    tp = sum(a and b for a, b in zip(y, p))
    fp = sum(b and not a for a, b in zip(y, p))
    fn = sum(a and not b for a, b in zip(y, p))
    prec, rec = tp / (tp + fp) if tp + fp else 0.0, tp / (tp + fn) if tp + fn else 0.0
    return {"n": len(y), "anomalous": sum(y), "precision": round(prec, 4), "recall": round(rec, 4),
            "f1": round(2 * prec * rec / (prec + rec), 4) if prec + rec else 0.0,
            "false_alarms": fp, "missed": fn}


def read_traces(name):
    with gzip.open(ROOT / "data" / f"hdfs_{name}.csv.gz", "rt") as f:
        return [(r["block"], int(r["label"]), r["trace"].split()) for r in csv.DictReader(f)]


def run():
    thr = model()["threshold"]
    seen = {tuple(sorted(Counter(t).items())) for _, _, t in read_traces("train")}

    groups = defaultdict(list)
    for i, line in enumerate((ROOT / "data/hdfs_heldout.log").read_text().splitlines(), 1):
        ev = parse_line(i, line, ZoneInfo("UTC"))
        for k in ev.keys:
            groups[k].append({"level": ev.level, "message": ev.message, "template_id": ev.template_id})
    labels = {r["block"]: int(r["label"]) for r in csv.DictReader((ROOT / "data/hdfs_heldout_labels.csv").open())}
    blocks = list(labels)
    y = [labels[b] for b in blocks]
    trace = {b: [e["template_id"] for e in groups[b]] for b in blocks}
    ours = [score_hdfs(trace[b])[0] >= thr for b in blocks]
    base = [keyword_baseline(groups[b]) for b in blocks]
    unseen = [i for i, b in enumerate(blocks) if tuple(sorted(Counter(trace[b]).items())) not in seen]

    natural = read_traces("natural")
    ny = [y_ for _, y_, _ in natural]
    np_ = [score_hdfs(t)[0] >= thr for _, _, t in natural]
    alarm = {tid for tid, _, text in HDFS_TEMPLATES if ALARM.search(text)}
    nb = [any(e in alarm for e in t) for _, _, t in natural]
    new = [i for i, (_, _, t) in enumerate(natural) if tuple(sorted(Counter(t).items())) not in seen]
    pick = lambda xs, idx: [xs[i] for i in idx]  # noqa: E731
    return {
        "threshold": thr,
        "heldout_200": {"keyword_baseline": metrics(y, base), "detector": metrics(y, ours)},
        "heldout_unseen_patterns": {"keyword_baseline": metrics(pick(y, unseen), pick(base, unseen)),
                                    "detector": metrics(pick(y, unseen), pick(ours, unseen))},
        "natural_rate_20000": {"keyword_baseline_template_words_only": metrics(ny, nb), "detector": metrics(ny, np_)},
        "natural_unseen_patterns": {"detector": metrics(pick(ny, new), pick(np_, new))},
        "errors_heldout": [{"block": b, "label": t, "predicted": int(p), "score": round(score_hdfs(trace[b])[0], 3),
                            "trace": Counter(trace[b])} for b, t, p in zip(blocks, y, ours) if t != p],
    }


if __name__ == "__main__":
    res = run()
    out = ROOT / "eval/results/detector.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps(res, indent=2))
