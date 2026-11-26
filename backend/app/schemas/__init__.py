"""Request / response schemas of the public API."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AgentCreate(BaseModel):
    brief: str = Field(..., min_length=20, max_length=5000, description="One-paragraph description of the assistant")
    name: str | None = Field(None, max_length=200)


class StartRequest(BaseModel):
    unattended: bool = False


class AnswersRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


class ApproveRequest(BaseModel):
    requirements: dict | None = None


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    history: list[dict] = Field(default_factory=list, max_length=20)


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    filename: str
    size_bytes: int
    doc_type: str
    sha256: str
    uploaded_at: datetime


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    brief: str
    description: str
    status: str
    current_stage: str | None
    unattended: bool
    initial_score: float | None
    final_score: float | None
    n_tools: int
    tools: list = []
    n_documents: int = 0
    error: str | None
    source: str
    created_at: datetime
    updated_at: datetime


class AgentDetail(AgentOut):
    documents: list[DocumentOut] = []
    definition: dict | None = None


class DashboardStats(BaseModel):
    total_agents: int
    completed_agents: int
    running_agents: int
    total_documents: int
    total_evaluation_runs: int
    average_quality_score: float | None
    recent_agents: list[AgentOut]
    recent_runs: list[dict]
