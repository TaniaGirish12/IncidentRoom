# IncidentRoom

Specialised agents investigate system logs, propose possible causes and challenge weak claims. Every observation links to exact log lines.

**Status: v0.1, feasibility and baseline.** See the [proposal](docs/proposal.md) and [progress log](PROGRESS.md).

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/python eval/run_detector.py
```

Data comes from LogHub HDFS_v1. See [data/README.md](data/README.md) for source, licence and citation.
