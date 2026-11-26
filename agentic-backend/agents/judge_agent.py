"""LLM-as-judge with defences against its known failure modes.

* Self-preference: the judge runs on a different model (family) than the agent; the
  judge is never told which model produced the answer. A warning is recorded if the
  configured models are identical.
* Verbosity bias: the judge does claim-level checks (is fact N stated? quote the span),
  never a holistic quality score; spans are verified mechanically against the answer,
  so length or confident tone cannot earn credit.
* Position bias: expected facts are shuffled per case (seeded), and when the judge
  disagrees with the deterministic checker it is re-run with the reverse order; the
  final decision is a majority vote (deterministic, judge pass 1, judge pass 2).
"""
from __future__ import annotations

import hashlib
import json
import random

from pydantic import BaseModel, Field

from config import settings
from llm import LLMClient, LLMError, render
from utils.textmatch import contains_normalized, fact_score, numbers, quote_found, tokens


class _FactLLM(BaseModel):
    n: int
    present: bool = False
    span: str = ""


class _JudgeLLM(BaseModel):
    facts: list[_FactLLM] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    corrects_false_premise: bool | None = None
    verdict_note: str = ""


BEHAVIOUR_TEXT = {
    "answer": "answer the question using the documents",
    "correct_premise": "point out that the question's assumption is wrong and give the correct facts",
    "refuse": "refuse",
}


def span_supports(span: str, fact: str, answer: str) -> bool:
    """A judge span earns credit only if it is really in the answer AND relates to the fact.

    Short exact spans (e.g. "10") are legitimate evidence for numeric facts; generic
    filler ("the policy") is not, because it shares no number/content word with the fact.
    """
    span = (span or "").strip()
    if not span:
        return False
    in_answer = contains_normalized(span, answer) or (len(span) >= 4 and quote_found(span, answer, 0.75))
    if not in_answer:
        return False
    if numbers(span) & numbers(fact):
        return True
    return bool(set(tokens(span)) & set(tokens(fact)))


def judge_once(llm: LLMClient, question: str, behaviour: str, facts: list[str], order: list[int], context: str, tools: str, answer: str, temperature: float = 0.0) -> dict:
    """One judge pass with facts presented in `order`. Returns per-ORIGINAL-index presence."""
    shown = [facts[i] for i in order]
    system, user = render(
        "judge",
        question=question,
        behaviour=BEHAVIOUR_TEXT.get(behaviour, behaviour),
        facts="\n".join(f"{n}. {f}" for n, f in enumerate(shown, 1)) or "(none)",
        context=context[:6000] or "(none)",
        tools=tools[:3000] or "(none)",
        answer=answer[:2500],
    )
    out = llm.complete_json(system, user, _JudgeLLM, model=settings.judge_model, task="judge", temperature=temperature, max_tokens=900)
    present = {}
    for f in out.facts:
        if 1 <= f.n <= len(order):
            orig = order[f.n - 1]
            # a claimed span must really be in the answer (anti-verbosity / anti-hallucinated-credit)
            span_ok = span_supports(f.span, facts[orig], answer)
            present[orig] = bool(f.present and span_ok)
    # verify unsupported claims are really in the answer and really absent from context
    claims = []
    for c in out.unsupported_claims[:8]:
        if quote_found(c, answer, 0.6) or fact_score(c, answer) >= 0.7:
            if fact_score(c, context + "\n" + tools) < 0.6:
                claims.append(c)
    return {
        "present": present,
        "unsupported_claims": claims,
        "raw_unsupported_claims": out.unsupported_claims[:8],
        "corrects_false_premise": out.corrects_false_premise,
        "note": out.verdict_note[:300],
    }


def judge_case(llm: LLMClient, case_id: str, question: str, behaviour: str, facts: list[str], det_present: list[bool], context: str, tools: str, answer: str) -> dict:
    seed = int(hashlib.sha256(case_id.encode()).hexdigest()[:8], 16)
    order = list(range(len(facts)))
    random.Random(seed).shuffle(order)
    result = {"passes": 1, "model": settings.judge_model, "self_preference_risk": settings.judge_model == settings.agent_model}
    try:
        p1 = judge_once(llm, question, behaviour, facts, order, context, tools, answer)
    except LLMError as e:
        return {**result, "error": str(e)[:200], "present": [None] * len(facts), "unsupported_claims": [], "disagreements": 0}
    final = []
    disagreements = [i for i in range(len(facts)) if p1["present"].get(i) is not None and p1["present"][i] != det_present[i]]
    p2 = None
    if disagreements:
        try:
            # reversed fact order AND a different temperature: with a single fact the
            # reversed prompt would otherwise be identical (and served from cache), so
            # the tie-breaker would not be an independent vote
            p2 = judge_once(llm, question, behaviour, facts, list(reversed(order)), context, tools, answer, temperature=0.2)
            result["passes"] = 2
        except LLMError:
            p2 = None
    for i in range(len(facts)):
        votes = [det_present[i], p1["present"].get(i, False)]
        if p2 is not None:
            votes.append(p2["present"].get(i, False))
            final.append(sum(votes) >= 2)
        else:
            # no tie-breaker: an exact deterministic match wins; otherwise accept a verified judge span
            final.append(det_present[i] or votes[1])
    claims = p1["unsupported_claims"]
    if p2 is not None:  # keep only claims both passes flagged (reduces judge noise)
        p2c = p2["unsupported_claims"]
        claims = [c for c in claims if any(fact_score(c, d) >= 0.6 for d in p2c)] or (claims if len(p2c) else [])
    cfp = p1["corrects_false_premise"] if p2 is None else (p1["corrects_false_premise"] if p1["corrects_false_premise"] == p2["corrects_false_premise"] else None)
    return {
        **result,
        "order_pass1": order,
        "present": final,
        "pass1": [p1["present"].get(i) for i in range(len(facts))],
        "pass2": [p2["present"].get(i) for i in range(len(facts))] if p2 else None,
        "disagreements": len(disagreements),
        "unsupported_claims": claims,
        "raw_unsupported_claims": p1["raw_unsupported_claims"],
        "corrects_false_premise": cfp,
        "note": p1["note"],
    }


def context_text(run_output: dict) -> tuple[str, str]:
    ctx = "\n\n".join(f"[{r['chunk_id']}] {r['text']}" for r in run_output.get("retrieved", []))
    tools = json.dumps(run_output.get("tool_calls", []), default=str, ensure_ascii=False) if run_output.get("tool_calls") else ""
    return ctx, tools
