"""Evaluation, report and dashboard read models."""
from __future__ import annotations

import json

from fastapi import HTTPException
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Agent, Document, EvaluationResult, FactoryRun, IterationLog
from app.schemas import DashboardStats
from app.services.agentic_client import AgenticClient
from .agents_controller import get_agent_or_404, to_out

DOWNLOADS = {
    "agent": ("agent", "agent.json"),
    "evals": ("evals", "evals.json"),
    "iterations": ("iteration_log", "iteration_log.json"),
    "changes": ("change_log", "change_log.json"),
    "scorecard": ("scorecard_final", "scorecard_final.json"),
    "report": ("report", "report.json"),
    "report_md": ("report_md", "report.md"),
    "requirements": ("requirements", "requirements.json"),
    "groundability": ("groundability", "groundability.json"),
    "tournament": ("tournament", "tournament.json"),
}


def evaluation(db: Session, client: AgenticClient, agent_id: str) -> dict:
    get_agent_or_404(db, agent_id)
    evals = client.artifact_or_none(agent_id, "evals")
    final = client.artifact_or_none(agent_id, "scorecard_final")
    if evals is None:
        raise HTTPException(404, "evaluation set not generated yet")
    return {"eval_set": evals, "final_scorecard": final}


def scorecard(db: Session, client: AgenticClient, agent_id: str) -> dict:
    get_agent_or_404(db, agent_id)
    card = client.artifact_or_none(agent_id, "scorecard_final")
    if card is None:
        raise HTTPException(404, "no final scorecard yet")
    return card


def iterations(db: Session, client: AgenticClient, agent_id: str) -> dict:
    get_agent_or_404(db, agent_id)
    rows = db.scalars(select(EvaluationResult).where(EvaluationResult.agent_id == agent_id).order_by(EvaluationResult.iteration)).all()
    logs = db.scalars(select(IterationLog).where(IterationLog.agent_id == agent_id).order_by(IterationLog.iteration, IterationLog.id)).all()
    return {
        "scorecards": [
            {"iteration": r.iteration, "agent_version": r.agent_version, "label": r.label, "score": r.score, "passed": r.passed, "failed": r.failed, "total": r.total, "metrics": r.metrics, "failures_by_class": r.failures_by_class}
            for r in rows
        ],
        "changes": [
            {"iteration": l.iteration, "failure_category": l.failure_category, "fix_type": l.fix_type, "problem": l.problem, "fix": l.fix, "score_before": l.score_before, "score_after": l.score_after, "addressed_failures": l.addressed, "fixed_cases": l.fixed, "outcome": l.outcome}
            for l in logs
        ],
        "iteration_log": client.artifact_or_none(agent_id, "iteration_log") or [],
        "tournament": client.artifact_or_none(agent_id, "tournament"),
    }


def report(db: Session, client: AgenticClient, agent_id: str) -> dict:
    get_agent_or_404(db, agent_id)
    rep = client.artifact_or_none(agent_id, "report")
    if rep is None:
        raise HTTPException(404, "report not generated yet")
    md = client.artifact_or_none(agent_id, "report_md") or {}
    return {"report": rep, "markdown": md.get("content", "")}


def download(db: Session, client: AgenticClient, agent_id: str, artifact: str) -> Response:
    get_agent_or_404(db, agent_id)
    if artifact not in DOWNLOADS:
        raise HTTPException(400, f"unknown artifact; choose one of {sorted(DOWNLOADS)}")
    name, filename = DOWNLOADS[artifact]
    data = client.artifact_or_none(agent_id, name)
    if data is None:
        raise HTTPException(404, "artifact not produced yet")
    if filename.endswith(".md"):
        body, media = data.get("content", ""), "text/markdown"
    else:
        body, media = json.dumps(data, indent=2, ensure_ascii=False), "application/json"
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{agent_id}_{filename}"'})


def dashboard(db: Session) -> DashboardStats:
    agents = db.scalars(select(Agent).order_by(Agent.updated_at.desc())).all()
    finals = [a.final_score for a in agents if a.final_score is not None]
    runs = db.scalars(select(FactoryRun).order_by(FactoryRun.started_at.desc()).limit(8)).all()
    names = {a.id: a.name for a in agents}
    return DashboardStats(
        total_agents=len(agents),
        completed_agents=sum(a.status == "completed" for a in agents),
        running_agents=sum(a.status in ("running", "awaiting_answers", "awaiting_approval") for a in agents),
        total_documents=db.scalar(select(func.count(Document.id))) or 0,
        total_evaluation_runs=db.scalar(select(func.count(EvaluationResult.id))) or 0,
        average_quality_score=round(sum(finals) / len(finals), 1) if finals else None,
        recent_agents=[to_out(db, a) for a in agents[:6]],
        recent_runs=[
            {"agent_id": r.agent_id, "agent_name": names.get(r.agent_id, r.agent_id), "status": r.status, "started_at": r.started_at, "finished_at": r.finished_at, "tokens": (r.usage or {}).get("total_tokens")}
            for r in runs
        ],
    )
