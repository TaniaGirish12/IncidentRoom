from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from incidentroom.api import create_app
from incidentroom.config import Settings
from incidentroom.providers import make

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ROOT / "eval/scenarios"


class Client(TestClient):
    """A signed-in browser that sends the header the interface sends."""
    def __init__(self, app, name="ana"):
        super().__init__(app, headers={"X-IncidentRoom": "1"})
        r = self.post("/api/login", json={"name": name, "password": "test-only"})
        assert r.status_code == 200

    def upload(self, data, name="x.log", **form):
        return self.post("/api/sources", files={"file": (name, data)}, data=form)

    def open_case(self, scenario="S13", title="Case"):
        sid = self.upload((SCENARIOS / f"{scenario}.log").read_bytes()).json()["id"]
        seqs = self.get(f"/api/sources/{sid}").json()["sequences"]
        cid = self.post("/api/cases", json={"source_id": sid, "title": title, "sequence_ids": [seqs[0]["id"]]}).json()["id"]
        return cid

    def case(self, cid):
        return self.get(f"/api/cases/{cid}").json()


@pytest.fixture
def settings(tmp_path):
    return replace(Settings(), data_dir=tmp_path, demo_password="test-only", background=False)


@pytest.fixture
def build(settings):
    def _build(provider_factory=make, **changes):
        return create_app(replace(settings, **changes), provider_factory)
    return _build


@pytest.fixture
def app(build):
    return build()


@pytest.fixture
def ana(app):
    return Client(app)


@pytest.fixture
def ravi(app):
    return Client(app, "ravi")


@pytest.fixture
def vera(app):
    return Client(app, "vera")
