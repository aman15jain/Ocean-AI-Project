"""Structured, persisted run state shared across all factory stages."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from schemas import ClarifyingQuestion, now_iso
from utils.io import load_json, save_json

STAGES = ["intake", "groundability", "generation", "eval_generation", "judging", "optimization", "report"]
STAGE_LABELS = {
    "intake": "Intake Interviewer",
    "groundability": "Groundability Guard",
    "generation": "Agent Generator",
    "eval_generation": "Evaluation Generator",
    "judging": "Automated Judge",
    "optimization": "Critic-Optimizer",
    "report": "Final Report",
}

RunStatus = Literal["created", "running", "awaiting_answers", "awaiting_approval", "completed", "failed", "interrupted"]
StageState = Literal["pending", "running", "completed", "failed", "skipped", "waiting"]


class StageStatus(BaseModel):
    status: StageState = "pending"
    started_at: str | None = None
    finished_at: str | None = None
    detail: str = ""


class RunState(BaseModel):
    run_id: str
    brief: str
    document_paths: list[str]
    unattended: bool = False
    status: RunStatus = "created"
    current_stage: str | None = None
    stages: dict[str, StageStatus] = Field(default_factory=lambda: {s: StageStatus() for s in STAGES})
    questions: list[ClarifyingQuestion] = Field(default_factory=list)
    events: list[dict] = Field(default_factory=list)
    error: str | None = None
    initial_score: float | None = None
    final_score: float | None = None
    agent_name: str | None = None
    usage: dict = Field(default_factory=dict)
    artifacts: dict[str, str] = Field(default_factory=dict)
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)

    # ----------------------------------------------------------------
    def event(self, stage: str | None, message: str) -> None:
        self.events.append({"ts": now_iso(), "stage": stage, "message": message})
        self.events = self.events[-300:]

    def save(self, run_dir: Path) -> None:
        self.updated_at = now_iso()
        with _locks.setdefault(str(run_dir), threading.Lock()):
            save_json(run_dir / "state.json", self)

    @classmethod
    def load(cls, run_dir: Path) -> "RunState":
        data = load_json(run_dir / "state.json")
        if data is None:
            raise FileNotFoundError(f"no run state in {run_dir}")
        return cls.model_validate(data)


_locks: dict[str, threading.Lock] = {}
