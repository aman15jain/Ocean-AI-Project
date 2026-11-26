"""Persist the agentic service's run state into the database (status, stages,
scorecards, iteration logs) so important data never lives only in memory."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Agent, Document, EvaluationResult, FactoryRun, IterationLog
from app.services.agentic_client import AgenticClient

log = logging.getLogger("forgeai.sync")
TERMINAL = {"completed", "failed"}


def _latest_run(db: Session, agent_id: str) -> FactoryRun | None:
    return db.scalars(select(FactoryRun).where(FactoryRun.agent_id == agent_id).order_by(FactoryRun.id.desc())).first()


def apply_state(db: Session, agent: Agent, state: dict, client: AgenticClient) -> None:
    prev_status = agent.status
    agent.status = state["status"]
    agent.current_stage = state.get("current_stage")
    agent.error = state.get("error")
    agent.initial_score = state.get("initial_score")
    agent.final_score = state.get("final_score")
    if state.get("agent_name"):
        agent.name = state["agent_name"]
    run = _latest_run(db, agent.id)
    if run is None:
        run = FactoryRun(agent_id=agent.id)
        db.add(run)
    run.status = state["status"]
    run.stages = state.get("stages", {})
    run.usage = state.get("usage", {})
    run.error = state.get("error")
    if state["status"] in TERMINAL and run.finished_at is None:
        run.finished_at = datetime.now(timezone.utc)
    if state["status"] == "completed" and (prev_status != "completed" or not agent.tools):
        _import_results(db, agent, client)
    db.commit()


def _import_results(db: Session, agent: Agent, client: AgenticClient) -> None:
    definition = client.artifact_or_none(agent.id, "agent")
    if definition:
        agent.description = definition.get("description", agent.description)
        agent.tools = [t["name"] for t in definition.get("tools", [])]
        agent.n_tools = len(agent.tools)
    for card in client.scorecards(agent.id):
        row = db.scalars(select(EvaluationResult).where(EvaluationResult.agent_id == agent.id, EvaluationResult.iteration == card["iteration"])).first()
        if row is None:
            row = EvaluationResult(agent_id=agent.id, iteration=card["iteration"])
            db.add(row)
        row.agent_version, row.label, row.score = card["agent_version"], card.get("label", ""), card["score"]
        row.passed, row.failed, row.total = card["passed"], card["failed"], card["total"]
        row.metrics, row.failures_by_class = card.get("metrics", {}), card.get("failures_by_class", {})
    changes = client.artifact_or_none(agent.id, "change_log") or []
    db.query(IterationLog).filter(IterationLog.agent_id == agent.id).delete()
    for c in changes:
        db.add(
            IterationLog(
                agent_id=agent.id,
                iteration=c["iteration"],
                failure_category=c["failure_category"],
                fix_type=c["fix_type"],
                problem=c["problem"],
                fix=c["fix"],
                score_before=c.get("score_before"),
                score_after=c.get("score_after"),
                addressed=c.get("addressed_failures", []),
                fixed=c.get("fixed_cases", []),
                outcome=c.get("outcome", ""),
            )
        )
    if definition and not agent.documents:
        for d in definition.get("knowledge_base", {}).get("documents", []):
            db.add(Document(agent_id=agent.id, filename=d["filename"], stored_path=d["path"], size_bytes=0, doc_type=d["doc_type"], sha256=d["sha256"]))


def sync_agent(db: Session, agent: Agent, client: AgenticClient) -> dict | None:
    """Pull the latest state for one agent. Returns the raw state (or None if unknown)."""
    if agent.status == "draft":
        return None
    try:
        state = client.get_run(agent.id)
    except HTTPException as e:
        if e.status_code == 404:
            return None
        raise
    apply_state(db, agent, state, client)
    return state


def import_runs(db: Session, client: AgenticClient) -> int:
    """Register runs that were produced outside the UI (e.g. CLI demo runs)."""
    n = 0
    for r in client.list_runs():
        if db.get(Agent, r["run_id"]) is None:
            agent = Agent(id=r["run_id"], name=r.get("agent_name") or r["run_id"], brief=r.get("brief", ""), description=r.get("description", ""), status=r["status"], source="imported")
            db.add(agent)
            db.flush()
            try:
                apply_state(db, agent, client.get_run(agent.id), client)
            except HTTPException:
                log.warning("could not import run %s", r["run_id"])
            n += 1
    db.commit()
    return n
