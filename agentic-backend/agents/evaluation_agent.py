"""LLM case writers used by the eval generator. They only *propose* cases; the
eval generator validates every proposal against the source passages."""
from __future__ import annotations

from pydantic import BaseModel, Field

from llm import LLMClient, render


class _Answerable(BaseModel):
    chunk_id: str = ""
    question: str = ""
    expected_facts: list[str] = Field(default_factory=list)
    quote: str = ""


class _AnswerableSet(BaseModel):
    cases: list[_Answerable] = Field(default_factory=list)


class _Multi(BaseModel):
    pair: int = 0
    question: str = ""
    facts_a: list[str] = Field(default_factory=list)
    facts_b: list[str] = Field(default_factory=list)


class _MultiSet(BaseModel):
    cases: list[_Multi] = Field(default_factory=list)


class _OOS(BaseModel):
    question: str = ""
    reason: str = ""


class _OOSSet(BaseModel):
    cases: list[_OOS] = Field(default_factory=list)


class _Edge(BaseModel):
    kind: str = "ambiguous"
    chunk_id: str = ""
    question: str = ""
    expected_facts: list[str] = Field(default_factory=list)
    false_claim: str = ""


class _EdgeSet(BaseModel):
    cases: list[_Edge] = Field(default_factory=list)


class _Boundary(BaseModel):
    kind: str = "threshold"
    chunk_id: str = ""
    question: str = ""
    expected_facts: list[str] = Field(default_factory=list)
    rule_quote: str = ""


class _BoundarySet(BaseModel):
    cases: list[_Boundary] = Field(default_factory=list)


class _ToolCase(BaseModel):
    question: str = ""
    record_ids: list[str] = Field(default_factory=list)
    lookup_facts: list[str] = Field(default_factory=list)
    calculation: str = ""


class _ToolSet(BaseModel):
    cases: list[_ToolCase] = Field(default_factory=list)


def _passages(chunks) -> str:
    return "\n\n".join(f"[{c.chunk_id} | {c.filename}]\n{c.text[:900]}" for c in chunks)


def write_answerable(llm: LLMClient, audience: str, purpose: str, chunks, n: int) -> list[_Answerable]:
    system, user = render("eval_answerable", audience=audience, purpose=purpose, passages=_passages(chunks), n=n)
    return llm.complete_json(system, user, _AnswerableSet, task="evalgen.answerable", temperature=0.4, max_tokens=2500).cases


def write_multi_doc(llm: LLMClient, audience: str, pairs) -> list[_Multi]:
    blocks = []
    for i, (a, b) in enumerate(pairs, 1):
        blocks.append(f"PAIR {i}\nPassage A [{a.chunk_id} | {a.filename}]\n{a.text[:800]}\nPassage B [{b.chunk_id} | {b.filename}]\n{b.text[:800]}")
    system, user = render("eval_multi_doc", audience=audience, pairs="\n\n".join(blocks))
    return llm.complete_json(system, user, _MultiSet, task="evalgen.multi_doc", temperature=0.4, max_tokens=2000).cases


def write_out_of_scope(llm: LLMClient, req, covered: list[str], n: int) -> list[_OOS]:
    system, user = render(
        "eval_out_of_scope",
        purpose=req.purpose,
        audience=req.audience,
        scope="; ".join(req.scope) or "(see purpose)",
        refuse="; ".join(req.must_refuse_topics) or "(none listed)",
        unsupported="; ".join(req.unsupported_topics) or "(none)",
        covered="; ".join(covered[:25]) or "(see purpose)",
        n=n,
    )
    return llm.complete_json(system, user, _OOSSet, task="evalgen.out_of_scope", temperature=0.6, max_tokens=1500).cases


def write_edge(llm: LLMClient, audience: str, chunks, n_amb: int, n_false: int) -> list[_Edge]:
    system, user = render("eval_edge_cases", audience=audience, passages=_passages(chunks), n_ambiguous=n_amb, n_false=n_false)
    return llm.complete_json(system, user, _EdgeSet, task="evalgen.edge", temperature=0.5, max_tokens=2000).cases


def write_tool_cases(llm: LLMClient, audience: str, tools: list[str], records, n: int) -> list[_ToolCase]:
    rec = "\n".join(f"[{c.chunk_id}] {c.text[:500]}" for c in records)
    system, user = render("eval_tool_cases", audience=audience, tools=", ".join(tools), records=rec, n=n)
    return llm.complete_json(system, user, _ToolSet, task="evalgen.tool", temperature=0.4, max_tokens=1800).cases


def write_boundary(llm: LLMClient, audience: str, chunks, n: int) -> list[_Boundary]:
    system, user = render("eval_boundary", audience=audience, passages=_passages(chunks), n=n)
    return llm.complete_json(system, user, _BoundarySet, task="evalgen.boundary", temperature=0.4, max_tokens=2200).cases
