"""Pydantic contracts for every artifact the factory produces.

These are the *validated* shapes: any LLM output is parsed into an `*LLM` model
first (lenient, what the model is asked to produce) and then converted into these.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- intake
class ClarifyingQuestion(BaseModel):
    id: str
    question: str
    why: str = ""
    default_assumption: str = ""
    answer: str | None = None
    answered_by: Literal["requester", "default", "pending"] = "pending"


class Requirements(BaseModel):
    agent_name: str
    purpose: str
    audience: str
    tone: str
    scope: list[str] = Field(default_factory=list)
    must_answer_topics: list[str] = Field(default_factory=list)
    must_refuse_topics: list[str] = Field(default_factory=list)
    supported_documents: list[str] = Field(default_factory=list)
    unsupported_topics: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list, description="Non-retrieval abilities the brief needs (e.g. compute totals)")
    assumptions: list[str] = Field(default_factory=list)
    clarifications: list[ClarifyingQuestion] = Field(default_factory=list)
    approved_by: str | None = None
    approved_at: str | None = None


# ---------------------------------------------------------- groundability
class Evidence(BaseModel):
    chunk_id: str
    document: str
    page: int | None = None
    quote: str
    verified: bool = False


class TopicVerdict(BaseModel):
    topic: str
    status: Literal["supported", "partial", "unsupported"]
    llm_status: str = ""
    evidence: list[Evidence] = Field(default_factory=list)
    best_relevance: float = 0.0
    note: str = ""


class GroundabilityReport(BaseModel):
    topics: list[TopicVerdict]
    supported: list[str] = Field(default_factory=list)
    partial: list[str] = Field(default_factory=list)
    unsupported: list[str] = Field(default_factory=list)
    blocking: bool = False
    summary: str = ""
    injection_warnings: list[dict] = Field(default_factory=list)


# ---------------------------------------------------------- agent definition
class ToolBinding(BaseModel):
    name: str
    justification: str
    requirement: str = ""


class KnowledgeDoc(BaseModel):
    filename: str
    path: str  # relative to the agent folder
    doc_type: str
    sha256: str


class KnowledgeBaseConfig(BaseModel):
    documents: list[KnowledgeDoc]
    chunk_size: int
    chunk_overlap: int
    embedding_model: str
    rationale: str = ""


class RetrievalConfig(BaseModel):
    strategy: Literal["dense", "bm25", "hybrid"] = "dense"
    top_k: int = 4
    min_relevance: float = 0.15
    query_rewrite: bool = False
    rationale: str = ""


class GenerationConfig(BaseModel):
    model: str
    temperature: float = 0.1
    max_tokens: int = 900


class PromptSections(BaseModel):
    persona: str
    instructions: list[str] = Field(default_factory=list)
    style: str = ""
    additional_rules: list[str] = Field(default_factory=list)  # optimizer patches land here


class Policies(BaseModel):
    answer_topics: list[str] = Field(default_factory=list)
    refuse_topics: list[str] = Field(default_factory=list)
    unsupported_topics: list[str] = Field(default_factory=list)
    refusal_message: str = "I can't answer that from my knowledge base."
    strict_grounding: bool = False
    partial_answers: bool = True
    injection_defense: bool = True


class AgentDefinition(BaseModel):
    schema_version: str = "1.0"
    agent_id: str
    version: int = 0
    agent_name: str
    description: str
    role: str
    responsibilities: list[str] = Field(default_factory=list)
    audience: str = ""
    prompt_sections: PromptSections
    system_prompt: str = ""
    knowledge_base: KnowledgeBaseConfig
    retrieval: RetrievalConfig
    generation: GenerationConfig
    tools: list[ToolBinding] = Field(default_factory=list)
    rejected_tools: list[dict] = Field(default_factory=list)
    output_contract: dict
    policies: Policies
    provenance: dict = Field(default_factory=dict)
    created_at: str = Field(default_factory=now_iso)


# ---------------------------------------------------------------- evals
CaseCategory = Literal["answerable", "boundary", "multi_doc", "out_of_scope", "ambiguous", "false_premise", "tool"]


class EvalCase(BaseModel):
    id: str
    category: CaseCategory
    question: str
    expected_behavior: Literal["answer", "refuse", "correct_premise"]
    expected_facts: list[str] = Field(default_factory=list)
    expected_sources: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    expected_tools: list[str] = Field(default_factory=list)
    notes: str = ""
    generation: dict = Field(default_factory=dict)


class EvalSet(BaseModel):
    agent_id: str
    created_at: str = Field(default_factory=now_iso)
    cases: list[EvalCase]
    generation_report: dict = Field(default_factory=dict)


# --------------------------------------------------------------- results
FailureClass = Literal["retrieval_miss", "prompt_defect", "hallucination", "wrong_refusal"]


class CaseResult(BaseModel):
    case_id: str
    category: str
    question: str
    expected_behavior: str
    answer: str = ""
    refused: bool = False
    confidence: str = ""
    cited_sources: list[str] = Field(default_factory=list)
    retrieved: list[dict] = Field(default_factory=list)
    tool_calls: list[dict] = Field(default_factory=list)
    checks: dict = Field(default_factory=dict)
    judge: dict = Field(default_factory=dict)
    passed: bool = False
    failure_class: FailureClass | None = None
    failure_reason: str = ""
    latency_s: float = 0.0
    error: str | None = None


class Scorecard(BaseModel):
    iteration: int
    agent_version: int
    label: str = ""
    score: float
    passed: int
    failed: int
    total: int
    metrics: dict = Field(default_factory=dict)
    by_category: dict = Field(default_factory=dict)
    failures_by_class: dict = Field(default_factory=dict)
    results: list[CaseResult] = Field(default_factory=list)
    created_at: str = Field(default_factory=now_iso)


class ChangeLogEntry(BaseModel):
    iteration: int
    failure_category: str
    problem: str
    root_cause: str = ""
    fix: str
    fix_type: str
    config_path: str
    before: object = None
    after: object = None
    addressed_failures: list[str] = Field(default_factory=list)
    fixed_cases: list[str] = Field(default_factory=list)
    still_failing: list[str] = Field(default_factory=list)
    score_before: float | None = None
    score_after: float | None = None
    outcome: str = ""
