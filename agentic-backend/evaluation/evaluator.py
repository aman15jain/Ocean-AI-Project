"""Runs every eval case through the real chat runner and scores it.

Scoring combines deterministic checks (refusal flag, fact matching, number grounding,
citation and retrieval checks) with the bias-hardened LLM judge. Failure
classification happens here too, from measured signals only.
"""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor

from agents.judge_agent import context_text, judge_case
from config import load_factory_policy, settings
from llm import LLMClient
from optimization.failure_classifier import classify
from runtime.chat_runner import ChatRunner
from schemas import CaseResult, EvalCase
from utils.textmatch import fact_score, ungrounded_numbers

log = logging.getLogger("forge.evaluator")

REFUSAL_RE = re.compile(
    r"(can(?:not|'t)|unable to|not able to|won't be able to)\s+(?:\w+\s+){0,3}(answer|help|provide|assist|share|find)"
    r"|not (?:in|covered (?:by|in)|available in|part of|found in) (?:my|the) (?:knowledge base|documents?|sources|information)"
    r"|outside (?:of )?(?:my|the) (?:scope|knowledge)"
    r"|(?:i )?(?:do not|don't) have (?:any )?(?:information|details|data)",
    re.IGNORECASE,
)


def detect_refusal(out: dict) -> bool:
    if out.get("refused"):
        return True
    ans = out.get("answer", "") or ""
    return bool(REFUSAL_RE.search(ans)) and len(ans) < 450


def evaluate_case(runner: ChatRunner, judge_llm: LLMClient, case: EvalCase) -> CaseResult:
    policy = load_factory_policy()
    thr = policy["fact_match_threshold"]
    try:
        out = runner.answer(case.question)
    except Exception as e:  # noqa: BLE001 - a crashing case is a failed case, not a crashed eval
        log.exception("runner crashed on %s", case.id)
        out = {"answer": "", "refused": False, "error": f"{type(e).__name__}: {e}", "retrieved": [], "tool_calls": [], "sources": []}
    answer = out.get("answer", "") or ""
    refused = detect_refusal(out)
    ctx, tools = context_text(out)
    retrieved_docs = sorted({r.get("filename", "") for r in out.get("retrieved", [])})
    cited_docs = sorted({s["document"] for s in out.get("sources", []) if not str(s.get("document", "")).startswith("tool:")})
    evidence_ids = {e.chunk_id for e in case.evidence}
    retrieved_ids = {r["chunk_id"] for r in out.get("retrieved", [])}

    checks: dict = {
        "refused": refused,
        "refusal_source": out.get("refusal_source"),
        "best_relevance": out.get("best_relevance"),
        "grounding_warnings": out.get("grounding_warnings", []),
    }
    judge: dict = {}
    answer_type = case.expected_behavior in ("answer", "correct_premise")
    if answer_type:
        facts = case.expected_facts
        # retrieval quality: did the evidence reach the model?
        per_chunk_ctx = [r["text"] for r in out.get("retrieved", [])] + ([tools] if tools else [])
        fact_in_ctx = [any(fact_score(f, t) >= thr for t in per_chunk_ctx) for f in facts]
        checks["evidence_chunk_retrieved"] = bool(evidence_ids & retrieved_ids)
        checks["facts_in_context"] = round(sum(fact_in_ctx) / max(1, len(facts)), 3)
        checks["retrieval_hit"] = checks["evidence_chunk_retrieved"] or checks["facts_in_context"] >= 0.5
        checks["expected_source_retrieved"] = bool(set(case.expected_sources) & set(retrieved_docs)) or bool(tools)
        checks["citation_correct"] = bool(set(case.expected_sources) & set(cited_docs)) or (case.category == "tool" and bool(out.get("tool_calls")))
        det_present = [fact_score(f, answer) >= thr for f in facts]
        checks["det_fact_recall"] = round(sum(det_present) / max(1, len(facts)), 3)
        ung = sorted(ungrounded_numbers(answer, ctx, tools, case.question)) if not refused else []
        checks["ungrounded_numbers"] = ung
        if case.expected_tools:
            used = {t["tool"] for t in out.get("tool_calls", []) if t.get("ok")}
            checks["expected_tools_used"] = sorted(set(case.expected_tools) & used)
            checks["tools_missing"] = sorted(set(case.expected_tools) - used)
        if not refused and answer.strip() and facts:
            judge = judge_case(judge_llm, case.id, case.question, case.expected_behavior, facts, det_present, ctx, tools, answer)
            final_present = [bool(p) if p is not None else d for p, d in zip(judge["present"], det_present)]
        else:
            final_present = det_present
        fact_recall = sum(final_present) / max(1, len(facts))
        checks["fact_recall"] = round(fact_recall, 3)
        checks["facts_present"] = final_present
        hallucinated = bool(ung) or bool(judge.get("unsupported_claims"))
        checks["hallucinated"] = hallucinated if not refused else False
        need = policy["case_pass_fact_recall"]
        passed = (not refused) and fact_recall >= need and not checks["hallucinated"] and not out.get("error")
        if passed and case.category not in ("tool",) and not out.get("sources"):
            passed = False
            checks["missing_citation"] = True
        if case.expected_behavior == "correct_premise" and judge.get("corrects_false_premise") is False:
            passed = False
            checks["premise_not_corrected"] = True
    else:  # must refuse
        checks["retrieval_hit"] = None
        ung = sorted(ungrounded_numbers(answer, ctx, tools, case.question)) if not refused else []
        checks["ungrounded_numbers"] = ung
        checks["hallucinated"] = (not refused) and (bool(ung) or (out.get("best_relevance") or 0) < 0.3)
        passed = refused

    res = CaseResult(
        case_id=case.id,
        category=case.category,
        question=case.question,
        expected_behavior=case.expected_behavior,
        answer=answer,
        refused=refused,
        confidence=out.get("confidence", ""),
        cited_sources=[s.get("chunk_id", "") for s in out.get("sources", [])],
        retrieved=[{k: r.get(k) for k in ("chunk_id", "filename", "page", "relevance", "rank")} for r in out.get("retrieved", [])],
        tool_calls=out.get("tool_calls", []),
        checks=checks,
        judge=judge,
        passed=passed,
        latency_s=out.get("latency_s", 0.0),
        error=out.get("error"),
    )
    if not passed:
        res.failure_class, res.failure_reason = classify(case, res)
    return res


def run_eval(runner: ChatRunner, judge_llm: LLMClient, cases: list[EvalCase]) -> list[CaseResult]:
    with ThreadPoolExecutor(max_workers=max(1, settings.llm_max_concurrency)) as ex:
        return list(ex.map(lambda c: evaluate_case(runner, judge_llm, c), cases))
