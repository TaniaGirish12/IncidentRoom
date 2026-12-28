"""Build the small committed HDFS subsets from the full LogHub archive.

    python scripts/prepare_data.py /path/to/HDFS_v1.zip

Get the archive (186.6 MB) from the link in https://github.com/logpai/loghub.
Splits are disjoint by block ID and drawn with a fixed seed:

  train, dev     compact template traces, used to fit and to choose a threshold
  natural        20,000 random blocks at the natural anomaly rate
  heldout.log    raw lines of 200 blocks that go through the real import path
  demo.log       raw lines of 40 other blocks for the demonstration
"""
import csv
import gzip
import hashlib
import io
import json
import random
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from incidentroom.parsing import BLOCK, parse_line  # noqa: E402

MD5 = "76a24b4d9a6164d543fb275f89773260"  # published by Zenodo, record 8196385
OUT = Path(__file__).resolve().parents[1] / "data"
SEED = 20261228
PLAN = {"train": (1400, 600), "dev": (400, 100), "heldout": (140, 60), "demo": (34, 6)}


def main(archive: str) -> None:
    digest = hashlib.md5()
    with open(archive, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    if digest.hexdigest() != MD5:
        sys.exit("Checksum differs from the published archive. Download it again.")

    traces = {}
    with zipfile.ZipFile(archive) as z:
        with z.open("preprocessed/Event_traces.csv") as fh:
            for row in csv.DictReader(io.TextIOWrapper(fh)):
                traces[row["BlockId"]] = (int(row["Label"] == "Fail"), re.findall(r"E\d+", row["Features"]))
        rng = random.Random(SEED)
        normal = sorted(b for b, (y, _) in traces.items() if not y)
        bad = sorted(b for b, (y, _) in traces.items() if y)
        rng.shuffle(normal)
        rng.shuffle(bad)
        splits = {}
        for name, (n, a) in PLAN.items():
            splits[name] = [normal.pop() for _ in range(n)] + [bad.pop() for _ in range(a)]
            rng.shuffle(splits[name])
        splits["natural"] = rng.sample(sorted(normal + bad), 20000)

        OUT.mkdir(exist_ok=True)
        for name in ("train", "dev", "natural"):
            # mtime=0 keeps the file identical from run to run
            with open(OUT / f"hdfs_{name}.csv.gz", "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as g:
                g.write(b"block,label,trace\n")
                for b in splits[name]:
                    y, t = traces[b]
                    g.write(f"{b},{y},{' '.join(t)}\n".encode())

        want = {b: name for name in ("heldout", "demo") for b in splits[name]}
        lines = defaultdict(list)
        with z.open("HDFS.log") as fh:
            for raw in fh:
                if b"blk_" not in raw:
                    continue
                text = raw.decode("utf-8", "replace").rstrip("\r\n")
                for name in {want[b] for b in BLOCK.findall(text) if b in want}:
                    lines[name].append(text)

    mismatched = []
    for name in ("heldout", "demo"):
        (OUT / f"hdfs_{name}.log").write_text("\n".join(lines[name]) + "\n")
        ours = defaultdict(Counter)
        for i, text in enumerate(lines[name], 1):
            ev = parse_line(i, text, ZoneInfo("UTC"))
            for k in ev.keys:
                ours[k][ev.template_id] += 1
        mismatched += [b for b in splits[name] if ours[b] != Counter(traces[b][1])]
        with open(OUT / f"hdfs_{name}_labels.csv", "w") as f:
            f.write("block,label\n" + "".join(f"{b},{traces[b][0]}\n" for b in splits[name]))
    info = {
        "source": "LogHub HDFS_v1, https://github.com/logpai/loghub, Zenodo record 8196385",
        "archive_md5": MD5, "seed": SEED,
        "splits": {k: {"blocks": len(v), "anomalous": sum(traces[b][0] for b in v)} for k, v in splits.items()},
        "raw_lines": {k: len(v) for k, v in lines.items()},
        "template_mismatches_vs_loghub": len(mismatched),
    }
    (OUT / "manifest.json").write_text(json.dumps(info, indent=2) + "\n")
    print(json.dumps(info, indent=2))
    print("mismatched examples:", mismatched[:5])


if __name__ == "__main__":
    main(sys.argv[1])
