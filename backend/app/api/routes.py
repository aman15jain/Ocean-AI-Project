"""Public REST API (thin layer: validation + delegation to controllers)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.controllers import agents_controller as agents
from app.controllers import reports_controller as reports
from app.core.security import require_user
from app.database.session import get_db
from app.schemas import AgentCreate, AgentDetail, AgentOut, AnswersRequest, ApproveRequest, ChatRequest, DashboardStats, DocumentOut, StartRequest
from app.services.agentic_client import AgenticClient, get_agentic
from app.services.sync_service import import_runs

router = APIRouter(prefix="/api", dependencies=[Depends(require_user)])


# ------------------------------------------------------------------ agents
@router.post("/agents/create", response_model=AgentOut, status_code=status.HTTP_201_CREATED, tags=["agents"])
def create_agent(body: AgentCreate, db: Session = Depends(get_db), user: str = Depends(require_user)):
    return agents.create_agent(db, body, user)


@router.post("/agents/{agent_id}/upload-documents", response_model=list[DocumentOut], status_code=status.HTTP_201_CREATED, tags=["agents"])
async def upload_documents(agent_id: str, files: list[UploadFile] = File(...), db: Session = Depends(get_db)):
    return await agents.upload_documents(db, agent_id, files)


@router.post("/agents/upload-documents", response_model=list[DocumentOut], status_code=status.HTTP_201_CREATED, tags=["agents"])
async def upload_documents_q(agent_id: str = Query(...), files: list[UploadFile] = File(...), db: Session = Depends(get_db)):
    return await agents.upload_documents(db, agent_id, files)


@router.delete("/agents/{agent_id}/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["agents"])
def delete_document(agent_id: str, doc_id: int, db: Session = Depends(get_db)):
    agents.delete_document(db, agent_id, doc_id)


@router.post("/agents/{agent_id}/start", status_code=status.HTTP_202_ACCEPTED, tags=["factory"])
def start(agent_id: str, body: StartRequest, db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return agents.start(db, client, agent_id, body.unattended)


@router.get("/agents/{agent_id}/status", tags=["factory"])
def run_status(agent_id: str, db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return agents.status(db, client, agent_id)


@router.post("/agents/{agent_id}/answers", status_code=status.HTTP_202_ACCEPTED, tags=["factory"])
def answers(agent_id: str, body: AnswersRequest, db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return agents.answers(db, client, agent_id, body.answers)


@router.post("/agents/{agent_id}/approve", status_code=status.HTTP_202_ACCEPTED, tags=["factory"])
def approve(agent_id: str, body: ApproveRequest, db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return agents.approve(db, client, agent_id, body.requirements)


@router.post("/agents/{agent_id}/resume", status_code=status.HTTP_202_ACCEPTED, tags=["factory"])
def resume(agent_id: str, db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return agents.resume(db, client, agent_id)


@router.get("/agents", response_model=list[AgentOut], tags=["agents"])
def list_agents(db: Session = Depends(get_db)):
    return agents.list_agents(db)


@router.post("/agents/sync", tags=["agents"])
def sync(db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return {"imported": import_runs(db, client)}


@router.get("/agents/{agent_id}", response_model=AgentDetail, tags=["agents"])
def get_agent(agent_id: str, db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return agents.detail(db, client, agent_id)


@router.get("/agents/{agent_id}/configuration", tags=["agents"])
def configuration(agent_id: str, db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return agents.configuration(db, client, agent_id)


@router.post("/agents/{agent_id}/chat", tags=["chat"])
def chat(agent_id: str, body: ChatRequest, db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return agents.chat(db, client, agent_id, body.message, body.history)


# ------------------------------------------------------------------ evaluations & reports
@router.get("/evaluations/{agent_id}", tags=["evaluations"])
def evaluation(agent_id: str, db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return reports.evaluation(db, client, agent_id)


@router.get("/evaluations/{agent_id}/scorecard", tags=["evaluations"])
def scorecard(agent_id: str, db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return reports.scorecard(db, client, agent_id)


@router.get("/evaluations/{agent_id}/iterations", tags=["evaluations"])
def iterations(agent_id: str, db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return reports.iterations(db, client, agent_id)


@router.get("/reports/{agent_id}", tags=["reports"])
def report(agent_id: str, db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return reports.report(db, client, agent_id)


@router.get("/reports/{agent_id}/download", tags=["reports"])
def download(agent_id: str, artifact: str = Query("report_md"), db: Session = Depends(get_db), client: AgenticClient = Depends(get_agentic)):
    return reports.download(db, client, agent_id, artifact)


# ------------------------------------------------------------------ misc
@router.get("/dashboard/stats", response_model=DashboardStats, tags=["dashboard"])
def dashboard(db: Session = Depends(get_db)):
    return reports.dashboard(db)


@router.get("/tools", tags=["meta"])
def tools(client: AgenticClient = Depends(get_agentic)):
    return client.tools()
