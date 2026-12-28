"""Fit the HDFS detector on CPU in seconds and store it as readable JSON.

The regularisation strength and threshold are chosen on the dev split only.
"""
import csv
import gzip
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from incidentroom.detect import FEATURES, MODEL_PATH, featurize  # noqa: E402


def load(name):
    with gzip.open(ROOT / "data" / f"hdfs_{name}.csv.gz", "rt") as f:
        rows = list(csv.DictReader(f))
    return np.array([featurize(r["trace"].split()) for r in rows]), np.array([int(r["label"]) for r in rows])


def main():
    (xt, yt), (xd, yd) = load("train"), load("dev")
    scaler = StandardScaler().fit(xt)
    best = None
    for c in (0.01, 0.1, 1.0, 10.0):
        clf = LogisticRegression(alpha=1 / c, max_iter=5000).fit(scaler.transform(xt), yt)
        p = clf.predict_proba(scaler.transform(xd))[:, 1]
        for t in np.arange(0.1, 0.95, 0.05):
            f1 = f1_score(yd, p >= t)
            # On ties prefer stronger regularisation, then a threshold near 0.5.
            key = (round(f1, 6), -c, -abs(t - 0.5))
            if best is None or key > best[0]:
                best = (key, clf, float(round(t, 2)), c, f1)
    _, clf, threshold, c, f1 = best
    MODEL_PATH.write_text(json.dumps({
        "kind": "logistic regression over LogHub template counts",
        "features": FEATURES, "mean": scaler.mean_.round(6).tolist(), "scale": scaler.scale_.round(6).tolist(),
        "weights": clf.coef_[0].round(6).tolist(), "bias": round(float(clf.intercept_[0]), 6),
        "threshold": threshold, "C": c, "dev_f1": round(float(f1), 4),
    }, indent=1) + "\n")
    print(f"C={c} threshold={threshold} dev F1={f1:.4f}")


if __name__ == "__main__":
    main()
