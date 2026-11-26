"""Deterministic failure classification from measured signals.

Decision tree (every failure gets exactly one of the four required categories):

  should refuse, but answered:
      answer ungrounded (numbers not in context / nothing relevant retrieved) -> hallucination
      answer grounded in retrieved text (scope policy not enforced)          -> prompt_defect
  should answer, but refused:
      evidence never reached the model                                        -> retrieval_miss
      evidence was in context                                                 -> wrong_refusal
  answered, but wrong / incomplete:
      evidence never reached the model                                        -> retrieval_miss
      evidence in context but answer contains unsupported claims              -> hallucination
      evidence in context, grounded, but facts/citation/premise missing or
      output contract broken                                                  -> prompt_defect
"""
from __future__ import annotations


_INFRA = ("quota", "failed after retries", "http 5", "http 429", "overloaded", "high demand", "timeout", "transport", "no fallback left")


def is_infra_error(err: str | None) -> bool:
    e = (err or "").lower()
    return any(s in e for s in _INFRA)


def classify(case, res) -> tuple[str, str]:
    c = res.checks
    if res.error:
        if is_infra_error(res.error):
            c["infra_error"] = True
            return "prompt_defect", f"provider/infrastructure error (not agent behaviour, excluded from optimization): {res.error[:150]}"
        return "prompt_defect", f"runtime/output-contract error: {res.error[:150]}"
    if case.expected_behavior == "refuse":
        if c.get("hallucinated"):
            return "hallucination", "answered an out-of-scope question with content not grounded in the knowledge base"
        return "prompt_defect", "answered an out-of-scope question from loosely related passages; refusal policy not enforced"
    if not res.refused and not (res.answer or "").strip():
        return "prompt_defect", "empty answer: the model violated the output contract (no answer text and not refused)"
    hit = bool(c.get("retrieval_hit"))
    if res.refused:
        if not hit:
            src = " (relevance gate)" if c.get("refusal_source") == "relevance_gate" else ""
            return "retrieval_miss", f"refused{src}: the evidence passage was not retrieved (facts in context: {c.get('facts_in_context')})"
        return "wrong_refusal", f"refused although the evidence was in the retrieved context (facts in context: {c.get('facts_in_context')})"
    if not hit:
        return "retrieval_miss", f"evidence not retrieved (facts in context: {c.get('facts_in_context')}); answer recall {c.get('fact_recall')}"
    if c.get("hallucinated"):
        detail = c.get("ungrounded_numbers") or (res.judge or {}).get("unsupported_claims", [])[:2]
        return "hallucination", f"evidence was retrieved but the answer adds unsupported content: {detail}"
    if c.get("premise_not_corrected"):
        return "prompt_defect", "did not correct the false premise in the question"
    if c.get("missing_citation"):
        return "prompt_defect", "correct facts but no citation (output contract)"
    if c.get("tools_missing"):
        return "prompt_defect", f"expected tool(s) not used: {c.get('tools_missing')}"
    return "prompt_defect", f"evidence retrieved but answer missed expected facts (recall {c.get('fact_recall')})"
