"""Intake Interviewer: brief + documents -> draft requirements + <=5 questions -> final requirements."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel, Field

from config import settings
from llm import LLMClient, render
from rag.document_loader import LoadedDocument
from schemas import ClarifyingQuestion, Requirements


# ---- lenient LLM output models --------------------------------------
class _ProfileLLM(BaseModel):
    summary: str = ""
    topics: list[str] = Field(default_factory=list)
    key_entities: list[str] = Field(default_factory=list)
    document_kind: str = "other"


class _QuestionLLM(BaseModel):
    question: str
    why: str = ""
    default_assumption: str = ""


class _DraftLLM(BaseModel):
    agent_name: str
    purpose: str
    audience: str = "general users"
    tone: str = "professional and concise"
    scope: list[str] = Field(default_factory=list)
    must_answer_topics: list[str] = Field(default_factory=list)
    must_refuse_topics: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    questions: list[_QuestionLLM] = Field(default_factory=list)


class _FinalLLM(BaseModel):
    agent_name: str
    purpose: str
    audience: str
    tone: str
    scope: list[str] = Field(default_factory=list)
    must_answer_topics: list[str] = Field(default_factory=list)
    must_refuse_topics: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------
def _excerpt(doc: LoadedDocument, budget: int = 6000) -> tuple[str, str]:
    if doc.doc_type == "csv":
        rows = "\n".join(p.text for p in doc.pages[:15])
        return rows[:budget], f", CSV with {doc.n_rows} rows, columns: {', '.join(doc.columns)}"
    text = doc.text
    if len(text) <= budget:
        return text, f", {len(doc.pages)} pages"
    third = budget // 3
    mid = len(text) // 2
    return (
        text[:third] + "\n[...]\n" + text[mid - third // 2 : mid + third // 2] + "\n[...]\n" + text[-third:],
        f", {len(doc.pages)} pages",
    )


def profile_documents(llm: LLMClient, docs: list[LoadedDocument]) -> list[dict]:
    def one(doc: LoadedDocument) -> dict:
        excerpt, extra = _excerpt(doc)
        system, user = render(
            "document_profile", filename=doc.filename, doc_type=doc.doc_type, n_chars=doc.n_chars, extra=extra, excerpt=excerpt
        )
        prof = llm.complete_json(system, user, _ProfileLLM, task="intake.profile", max_tokens=800)
        return {
            "filename": doc.filename,
            "doc_type": doc.doc_type,
            "n_pages": len(doc.pages),
            "n_chars": doc.n_chars,
            "columns": doc.columns,
            "n_rows": doc.n_rows,
            "injection_flags": doc.injection_flags,
            **prof.model_dump(),
        }

    with ThreadPoolExecutor(max_workers=settings.llm_max_concurrency) as ex:
        return list(ex.map(one, docs))


def _profiles_block(profiles: list[dict]) -> str:
    lines = []
    for p in profiles:
        cols = f" | columns: {', '.join(p['columns'])}" if p.get("columns") else ""
        lines.append(
            f"- {p['filename']} ({p['doc_type']}, {p.get('document_kind', '')}{cols})\n"
            f"  summary: {p['summary']}\n  topics: {'; '.join(p['topics'])}"
        )
    return "\n".join(lines)


def draft_requirements(llm: LLMClient, brief: str, profiles: list[dict]) -> tuple[dict, list[ClarifyingQuestion]]:
    system, user = render(
        "requirements_extraction",
        brief=brief.strip(),
        profiles=_profiles_block(profiles),
        max_questions=settings.max_clarifying_questions,
    )
    draft = llm.complete_json(system, user, _DraftLLM, task="intake.draft", max_tokens=1800)
    # hard cap enforced in code, never trusted to the model
    questions = [
        ClarifyingQuestion(id=f"Q{i + 1}", question=q.question.strip(), why=q.why, default_assumption=q.default_assumption)
        for i, q in enumerate(draft.questions[: settings.max_clarifying_questions])
        if q.question.strip()
    ]
    d = draft.model_dump(exclude={"questions"})
    d["supported_documents"] = [p["filename"] for p in profiles]
    return d, questions


def apply_answers(questions: list[ClarifyingQuestion], answers: dict[str, str] | None) -> list[ClarifyingQuestion]:
    """Fill answers; unanswered questions fall back to their logged default assumption."""
    answers = answers or {}
    out = []
    for q in questions:
        a = (answers.get(q.id) or "").strip()
        if a:
            out.append(q.model_copy(update={"answer": a, "answered_by": "requester"}))
        else:
            out.append(q.model_copy(update={"answer": q.default_assumption or "No preference", "answered_by": "default"}))
    return out


def finalize_requirements(llm: LLMClient, brief: str, draft: dict, questions: list[ClarifyingQuestion]) -> Requirements:
    if questions:
        clar = json.dumps([{"question": q.question, "answer": q.answer, "answered_by": q.answered_by} for q in questions], indent=1)
        system, user = render(
            "requirements_finalize",
            brief=brief.strip(),
            draft=json.dumps({k: v for k, v in draft.items() if k != "supported_documents"}, indent=1),
            clarifications=clar,
        )
        final = llm.complete_json(system, user, _FinalLLM, task="intake.finalize", max_tokens=1800).model_dump()
    else:
        final = {k: draft[k] for k in _FinalLLM.model_fields if k in draft}
    defaults = [f"{q.question} -> assumed: {q.answer}" for q in questions if q.answered_by == "default"]
    final["assumptions"] = list(dict.fromkeys(final.get("assumptions", []) + defaults))
    # de-duplicate topics, keep order
    for key in ("scope", "must_answer_topics", "must_refuse_topics", "capabilities"):
        final[key] = list(dict.fromkeys(t.strip() for t in final.get(key, []) if t and t.strip()))
    return Requirements(**final, supported_documents=draft.get("supported_documents", []), clarifications=questions)
