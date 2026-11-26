"""Internal HTTP API of the agentic backend (not exposed to browsers).

The main FastAPI backend talks to this service only. All LLM, RAG, evaluation and
optimisation logic lives behind it. Long-running workflow phases run in a thread
pool; their progress is persisted in each run's state.json.

Run:  uvicorn service:app --port 8001   (from the agentic-backend folder)
"""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from config import settings
from llm import LLMClient, UsageTracker
from orchestration.state import STAGE_LABELS, RunState
from orchestration.workflow import FactoryWorkflow, regression
from runtime.agent_loader import load_agent
from runtime.chat_runner import ChatRunner
from tools.registry import registry_specs
from utils.io import load_json

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("forge.service")

app = FastAPI(title="ForgeAI Agentic Backend (internal)", version="1.0.0")
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="factory")
_active: set[str] = set()
_active_lock = threading.Lock()
_runners: dict[str, tuple[str, ChatRunner]] = {}

ARTIFACTS = {
    "requirements": "requirements.json",
    "requirements_draft": "requirements_draft.json",
    "groundability": "groundability.json",
    "profiles": "document_profiles.json",
    "documents": "documents.json",
    "agent": "agent.json",
    "evals": "evals.json",
    "iteration_log": "iteration_log.json",
    "change_log": "change_log.json",
    "scorecard_final": "scorecard_final.json",
    "tournament": "tournament.json",
    "report": "report.json",
    "report_md": "report.md",
    "usage": "usage.json",
}


def _auth(x_internal_token: str | None = Header(default=None)):
    if settings.internal_token and x_internal_token != settings.internal_token:
        raise HTTPException(401, "invalid internal token")


def _run_dir(run_id: str) -> Path:
    p = (settings.runs_dir / run_id).resolve()
    if settings.runs_dir.resolve() not in p.parents or not (p / "state.json").exists():
        raise HTTPException(404, "run not found")
    return p


def _submit(run_id: str, fn, *args):
    with _active_lock:
        if run_id in _active:
            raise HTTPException(409, "a phase of this run is already executing")
        _active.add(run_id)

    def job():
        try:
            fn(*args)
        except Exception as e:
            log.exception("run %s failed", run_id)
            # stage() records failures itself; this covers errors outside a stage
            try:
                d = settings.runs_dir / run_id
                s = RunState.load(d)
                if s.status == "running":
                    s.status, s.error = "failed", f"{type(e).__name__}: {str(e)[:300]}"
                    for st in s.stages.values():
                        if st.status == "running":
                            st.status = "failed"
                    s.event(s.current_stage, "phase crashed - use resume")
                    s.save(d)
            except Exception:
                log.exception("could not mark run %s as failed", run_id)
        finally:
            with _active_lock:
                _active.discard(run_id)

    _pool.submit(job)


def _view(state: RunState) -> dict:
    d = state.model_dump()
    d["stage_labels"] = STAGE_LABELS
    d["active"] = state.run_id in _active
    return d


# ----------------------------------------------------------------- models
class StartRun(BaseModel):
    run_id: str | None = Field(None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_\-]{2,80}$")
    brief: str = Field(..., min_length=15, max_length=5000)
    document_paths: list[str] = Field(..., min_length=1, max_length=50)
    unattended: bool = False


class Answers(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


class Approve(BaseModel):
    requirements: dict | None = None


class Chat(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    history: list[dict] = Field(default_factory=list, max_length=20)


class Regress(BaseModel):
    document_paths: list[str]


# ----------------------------------------------------------------- routes
@app.get("/health")
def health():
    return {"status": "ok", "llm_configured": bool(settings.api_key) or settings.llm_provider == "ollama", "models": settings.public_dict()}


@app.get("/tools", dependencies=[Depends(_auth)])
def tools():
    return registry_specs()


@app.post("/runs", dependencies=[Depends(_auth)], status_code=202)
def start_run(body: StartRun):
    storage = settings.storage_root.resolve()
    for p in body.document_paths:
        rp = Path(p).resolve()
        if storage not in rp.parents and rp != storage:
            raise HTTPException(400, f"document path outside storage: {Path(p).name}")
        if not rp.exists():
            raise HTTPException(400, f"document not found: {Path(p).name}")
    try:
        wf = FactoryWorkflow.create(body.brief, body.document_paths, unattended=body.unattended, run_id=body.run_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _submit(wf.state.run_id, wf.analyze)
    return _view(wf.state)


@app.get("/runs", dependencies=[Depends(_auth)])
def list_runs():
    out = []
    if settings.runs_dir.exists():
        for d in sorted(settings.runs_dir.iterdir()):
            if (d / "state.json").exists():
                try:
                    s = RunState.load(d)
                except Exception:
                    continue
                agent = load_json(d / "agent.json") or {}
                out.append(
                    {
                        "run_id": s.run_id,
                        "agent_name": agent.get("agent_name") or s.agent_name,
                        "description": agent.get("description", ""),
                        "status": s.status,
                        "initial_score": s.initial_score,
                        "final_score": s.final_score,
                        "n_documents": len(agent.get("knowledge_base", {}).get("documents", [])) or len(s.document_paths),
                        "n_tools": len(agent.get("tools", [])),
                        "created_at": s.created_at,
                        "updated_at": s.updated_at,
                        "brief": s.brief,
                    }
                )
    return out


@app.get("/runs/{run_id}", dependencies=[Depends(_auth)])
def get_run(run_id: str):
    return _view(RunState.load(_run_dir(run_id)))


@app.post("/runs/{run_id}/answers", dependencies=[Depends(_auth)], status_code=202)
def answers(run_id: str, body: Answers):
    wf = FactoryWorkflow(_run_dir(run_id), RunState.load(_run_dir(run_id)))
    if wf.state.status != "awaiting_answers":
        raise HTTPException(409, f"run is {wf.state.status}, not awaiting answers")
    _submit(run_id, wf.submit_answers, body.answers)
    return {"accepted": True}


@app.post("/runs/{run_id}/approve", dependencies=[Depends(_auth)], status_code=202)
def approve(run_id: str, body: Approve):
    wf = FactoryWorkflow(_run_dir(run_id), RunState.load(_run_dir(run_id)))
    if wf.state.status != "awaiting_approval":
        raise HTTPException(409, f"run is {wf.state.status}, not awaiting approval")
    _submit(run_id, wf.approve, body.requirements)
    return {"accepted": True}


@app.post("/runs/{run_id}/resume", dependencies=[Depends(_auth)], status_code=202)
def resume(run_id: str):
    wf = FactoryWorkflow(_run_dir(run_id), RunState.load(_run_dir(run_id)))
    if wf.state.status in ("completed", "awaiting_answers", "awaiting_approval"):
        raise HTTPException(409, f"run is {wf.state.status}")
    _submit(run_id, wf.resume)
    return {"accepted": True}


@app.get("/runs/{run_id}/artifacts", dependencies=[Depends(_auth)])
def list_artifacts(run_id: str):
    d = _run_dir(run_id)
    out = {k: (d / v).exists() for k, v in ARTIFACTS.items()}
    out["scorecards"] = sorted(p.name for p in (d / "scorecards").glob("*.json")) if (d / "scorecards").exists() else []
    out["versions"] = sorted(p.name for p in (d / "versions").glob("*.json")) if (d / "versions").exists() else []
    return out


@app.get("/runs/{run_id}/artifacts/{name}", dependencies=[Depends(_auth)])
def get_artifact(run_id: str, name: str):
    d = _run_dir(run_id)
    if name.startswith("scorecard_iter_"):
        rel = f"scorecards/iteration_{int(name.rsplit('_', 1)[1])}.json"
    elif name in ARTIFACTS:
        rel = ARTIFACTS[name]
    else:
        raise HTTPException(404, "unknown artifact")
    p = d / rel
    if not p.exists():
        raise HTTPException(404, "artifact not produced yet")
    if p.suffix == ".md":
        return {"name": name, "content": p.read_text(encoding="utf-8")}
    return load_json(p)


@app.get("/runs/{run_id}/scorecards", dependencies=[Depends(_auth)])
def scorecards(run_id: str):
    d = _run_dir(run_id) / "scorecards"
    return [load_json(p) for p in sorted(d.glob("iteration_*.json"), key=lambda p: int(p.stem.split("_")[1]))] if d.exists() else []


@app.post("/runs/{run_id}/chat", dependencies=[Depends(_auth)])
def chat(run_id: str, body: Chat):
    d = _run_dir(run_id)
    if not (d / "agent.json").exists():
        raise HTTPException(409, "agent not generated yet")
    stamp = str((d / "agent.json").stat().st_mtime)
    cached = _runners.get(run_id)
    if cached is None or cached[0] != stamp:
        try:
            cached = (stamp, ChatRunner(load_agent(d), LLMClient(UsageTracker(), use_cache=False)))
        except Exception as e:
            raise HTTPException(500, f"could not load agent: {type(e).__name__}")
        _runners[run_id] = cached
    out = cached[1].answer(body.message, body.history)
    out["retrieved"] = [{k: r[k] for k in ("chunk_id", "filename", "page", "relevance", "text")} for r in out.get("retrieved", [])]
    return out


@app.post("/runs/{run_id}/regression", dependencies=[Depends(_auth)])
def run_regression(run_id: str, body: Regress):
    d = _run_dir(run_id)
    try:
        return regression(d, body.document_paths)
    except (FileNotFoundError, ValueError) as e:
        raise HTTPException(400, str(e))


@app.on_event("startup")
def _mark_interrupted():
    """Runs that were mid-stage when the process died are marked interrupted (resumable)."""
    if not settings.runs_dir.exists():
        return
    for d in settings.runs_dir.iterdir():
        if (d / "state.json").exists():
            try:
                s = RunState.load(d)
                if s.status == "running":
                    s.status = "interrupted"
                    s.event(s.current_stage, "process restarted while running - use resume")
                    for st in s.stages.values():
                        if st.status == "running":
                            st.status = "failed"
                    s.save(d)
            except Exception:
                continue


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.service_host, port=settings.service_port)
