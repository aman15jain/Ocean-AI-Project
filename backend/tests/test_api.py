import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    monkeypatch.setenv("FORGE_STORAGE", str(tmp_path / "storage"))
    for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[m]
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services.agentic_client import get_agentic

    class FakeAgentic:
        def __init__(self):
            self.started = None
            self.state = {"run_id": None, "status": "running", "stages": {"intake": {"status": "running"}}, "questions": [], "events": [], "usage": {}}

        def start_run(self, run_id, brief, paths, unattended):
            assert all(Path(p).exists() for p in paths)
            self.started = (run_id, paths, unattended)
            self.state["run_id"] = run_id
            return self.state

        def get_run(self, run_id):
            return self.state

        def list_runs(self):
            return []

        def artifact_or_none(self, run_id, name):
            return None

        def scorecards(self, run_id):
            return []

        def health(self):
            return {"status": "ok"}

        def chat(self, *a):
            return {"answer": "x"}

    fake = FakeAgentic()
    app.dependency_overrides[get_agentic] = lambda: fake
    import app.main as main_mod

    monkeypatch.setattr(main_mod, "get_agentic", lambda: fake)
    with TestClient(app) as c:
        c.fake = fake
        yield c
    app.dependency_overrides.clear()


BRIEF = "An assistant that answers questions about our travel policy for employees."


def test_full_lifecycle(client):
    r = client.post("/api/agents/create", json={"brief": BRIEF})
    assert r.status_code == 201
    aid = r.json()["id"]
    # starting without documents is rejected
    assert client.post(f"/api/agents/{aid}/start", json={}).status_code == 400
    files = [("files", ("policy.txt", b"Employees may claim USD 60 per day.", "text/plain")), ("files", ("../../evil.md", b"# hi there", "text/markdown"))]
    r = client.post(f"/api/agents/{aid}/upload-documents", files=files)
    assert r.status_code == 201, r.text
    names = [d["filename"] for d in r.json()]
    assert "evil.md" in names  # directory components stripped
    stored = list((Path(os.environ["FORGE_STORAGE"]) / "uploads" / aid).iterdir())
    assert len(stored) == 2
    r = client.post(f"/api/agents/{aid}/start", json={"unattended": True})
    assert r.status_code == 202
    assert client.fake.started[2] is True
    assert client.post(f"/api/agents/{aid}/start", json={}).status_code == 409  # already running
    assert client.get(f"/api/agents/{aid}/status").json()["status"] == "running"
    assert client.post(f"/api/agents/{aid}/chat", json={"message": "hi"}).status_code == 409  # not built
    stats = client.get("/api/dashboard/stats").json()
    assert stats["total_agents"] == 1 and stats["total_documents"] == 2 and stats["running_agents"] == 1


def test_upload_validation(client):
    aid = client.post("/api/agents/create", json={"brief": BRIEF}).json()["id"]
    bad = [
        (("files", ("x.exe", b"MZ....", "application/octet-stream")), 415),
        (("files", ("fake.pdf", b"not really a pdf", "application/pdf")), 415),
        (("files", ("empty.txt", b"", "text/plain")), 400),
        (("files", ("bin.csv", b"a,b\x00\x01", "text/csv")), 415),
    ]
    for f, code in bad:
        assert client.post(f"/api/agents/{aid}/upload-documents", files=[f]).status_code == code


def test_validation_and_404(client):
    assert client.post("/api/agents/create", json={"brief": "short"}).status_code == 422
    assert client.get("/api/agents/nope-123").status_code == 404
    aid = client.post("/api/agents/create", json={"brief": BRIEF}).json()["id"]
    assert client.get(f"/api/reports/{aid}/download?artifact=../../etc").status_code == 400
    assert client.get(f"/api/agents/{aid}/configuration").status_code == 404
