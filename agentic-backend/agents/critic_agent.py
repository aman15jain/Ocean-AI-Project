"""Critic: explains the root cause of each (already classified) failure category."""
from __future__ import annotations

import json
from collections import defaultdict

from pydantic import BaseModel, Field

from llm import LLMClient, LLMError, render
from schemas import AgentDefinition, CaseResult


class _Diag(BaseModel):
    category: str
    root_cause: str = ""
    suggested_fix: str = ""


class _Diags(BaseModel):
    diagnoses: list[_Diag] = Field(default_factory=list)


def group_failures(results: list[CaseResult]) -> dict[str, list[CaseResult]]:
    g: dict[str, list[CaseResult]] = defaultdict(list)
    for r in results:
        if not r.passed and r.failure_class and not r.checks.get("infra_error"):
            g[r.failure_class].append(r)
    return dict(g)


def diagnose(llm: LLMClient, defn: AgentDefinition, groups: dict[str, list[CaseResult]]) -> dict[str, dict]:
    if not groups:
        return {}
    cfg = {
        "retrieval": defn.retrieval.model_dump(),
        "chunking": {"chunk_size": defn.knowledge_base.chunk_size, "chunk_overlap": defn.knowledge_base.chunk_overlap},
        "instructions": defn.prompt_sections.instructions,
        "additional_rules": defn.prompt_sections.additional_rules,
        "policies": defn.policies.model_dump(include={"strict_grounding", "partial_answers"}),
        "temperature": defn.generation.temperature,
    }
    lines = []
    for cat, rs in groups.items():
        lines.append(f"## {cat} ({len(rs)} cases)")
        for r in rs[:4]:
            lines.append(
                f"- [{r.case_id}] Q: {r.question[:200]}\n  answer: {r.answer[:300]!r}\n  signal: {r.failure_reason}"
            )
    try:
        system, user = render("failure_diagnosis", config=json.dumps(cfg, indent=1), failures="\n".join(lines))
        out = llm.complete_json(system, user, _Diags, task="critic.diagnose", max_tokens=1200)
        return {d.category: d.model_dump() for d in out.diagnoses if d.category in groups}
    except LLMError as e:
        return {c: {"category": c, "root_cause": f"critic unavailable: {e}", "suggested_fix": ""} for c in groups}
