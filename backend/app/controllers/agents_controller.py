"""Agent lifecycle: create -> upload documents -> start factory -> answer questions ->
approve requirements -> (factory runs) -> chat. No reasoning happens here; every
factory action is delegated to the agentic service."""
from __future__ import annotations

import re
import secrets
from datetime import datetime

from fastapi import HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Agent, Document, FactoryRun
from app.schemas import AgentCreate, AgentDetail, AgentOut
from app.services.agentic_client import AgenticClient
from app.services.storage_service import save_upload
from app.services.sync_service import sync_agent

ACTIVE = {"running", "awaiting_answers", "awaiting_approval"}


def _new_id(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", " ".join(text.lower().split()[:5])).strip("-")[:40] or "agent"
    return f"{slug}-{datetime.now().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(2)}"


def get_agent_or_404(db: Session, agent_id: str) -> Agent:
    agent = db.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(404, "agent not found")
    return agent


def to_out(db: Session, a: Agent) -> AgentOut:
    n_docs = db.scalar(select(func.count(Document.id)).where(Document.agent_id == a.id)) or 0
    return AgentOut.model_validate({**{c: getattr(a, c) for c in AgentOut.model_fields if hasattr(a, c)}, "n_documents": n_docs})


def create_agent(db: Session, body: AgentCreate, user: str) -> AgentOut:
    agent = Agent(id=_new_id(body.name or body.brief), name=body.name or "New agent", brief=body.brief.strip(), owner=user)
    db.add(agent)
    db.commit()
    return to_out(db, agent)


async def upload_documents(db: Session, agent_id: str, files: list[UploadFile]) -> list[Document]:
    agent = get_agent_or_404(db, agent_id)
    if agent.status not in ("draft", "failed"):
        raise HTTPException(409, "documents can only be added before the factory starts")
    if not files:
        raise HTTPException(400, "no files uploaded")
    existing = db.scalar(select(func.count(Document.id)).where(Document.agent_id == agent_id)) or 0
    if existing + len(files) > settings.max_files_per_agent:
        raise HTTPException(413, f"at most {settings.max_files_per_agent} documents per agent")
    saved = []
    for f in files:
        meta = await save_upload(agent_id, f)
        dup = db.scalars(select(Document).where(Document.agent_id == agent_id, Document.sha256 == meta["sha256"])).first()
        if dup:
            continue
        doc = Document(agent_id=agent_id, **meta)
        db.add(doc)
        saved.append(doc)
    db.commit()
    return saved


def delete_document(db: Session, agent_id: str, doc_id: int) -> None:
    agent = get_agent_or_404(db, agent_id)
    if agent.status not in ("draft", "failed"):
        raise HTTPException(409, "documents cannot be removed after the factory starts")
    doc = db.get(Document, doc_id)
    if doc is None or doc.agent_id != agent_id:
        raise HTTPException(404, "document not found")
    from pathlib import Path

    p = Path(doc.stored_path)
    if settings.uploads_dir.resolve() in p.resolve().parents and p.exists():
        p.unlink()
    db.delete(doc)
    db.commit()


def start(db: Session, client: AgenticClient, agent_id: str, unattended: bool) -> dict:
    agent = get_agent_or_404(db, agent_id)
    if agent.status in ACTIVE:
        raise HTTPException(409, f"factory already {agent.status}")
    if agent.status == "completed":
        raise HTTPException(409, "agent already built")
    docs = db.scalars(select(Document).where(Document.agent_id == agent_id)).all()
    if not docs:
        raise HTTPException(400, "upload at least one document before starting")
    state = client.start_run(agent.id, agent.brief, [d.stored_path for d in docs], unattended)
    agent.status, agent.unattended, agent.error = "running", unattended, None
    db.add(FactoryRun(agent_id=agent.id, status="running", stages=state.get("stages", {})))
    db.commit()
    return state


def status(db: Session, client: AgenticClient, agent_id: str) -> dict:
    agent = get_agent_or_404(db, agent_id)
    state = sync_agent(db, agent, client)
    if state is None:
        return {"run_id": agent.id, "status": agent.status, "stages": {}, "questions": [], "events": []}
    if state["status"] in ("awaiting_approval", "completed", "running", "failed") and state["stages"].get("groundability", {}).get("status") in ("completed", "failed"):
        state["requirements"] = client.artifact_or_none(agent.id, "requirements")
        state["groundability"] = client.artifact_or_none(agent.id, "groundability")
    return state


def answers(db: Session, client: AgenticClient, agent_id: str, ans: dict) -> dict:
    get_agent_or_404(db, agent_id)
    if len(ans) > 5:
        raise HTTPException(400, "at most 5 answers")
    return client.answers(agent_id, {k: v[:1000] for k, v in ans.items()})


def approve(db: Session, client: AgenticClient, agent_id: str, requirements: dict | None) -> dict:
    get_agent_or_404(db, agent_id)
    return client.approve(agent_id, requirements)


def resume(db: Session, client: AgenticClient, agent_id: str) -> dict:
    agent = get_agent_or_404(db, agent_id)
    out = client.resume(agent_id)
    agent.status = "running"
    db.commit()
    return out


def list_agents(db: Session) -> list[AgentOut]:
    return [to_out(db, a) for a in db.scalars(select(Agent).order_by(Agent.created_at.desc())).all()]


def detail(db: Session, client: AgenticClient, agent_id: str) -> AgentDetail:
    agent = get_agent_or_404(db, agent_id)
    definition = client.artifact_or_none(agent_id, "agent") if agent.status != "draft" else None
    docs = db.scalars(select(Document).where(Document.agent_id == agent_id)).all()
    base = to_out(db, agent).model_dump()
    return AgentDetail(**base, documents=docs, definition=definition)


def configuration(db: Session, client: AgenticClient, agent_id: str) -> dict:
    get_agent_or_404(db, agent_id)
    cfg = client.artifact_or_none(agent_id, "agent")
    if cfg is None:
        raise HTTPException(404, "agent definition not generated yet")
    return cfg


def chat(db: Session, client: AgenticClient, agent_id: str, message: str, history: list[dict]) -> dict:
    agent = get_agent_or_404(db, agent_id)
    if agent.status != "completed":
        sync_agent(db, agent, client)
        if agent.status != "completed":
            raise HTTPException(409, "the agent is not built yet")
    return client.chat(agent_id, message, history)
