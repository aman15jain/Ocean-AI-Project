"""Generic chat runner: executes any AgentDefinition.

Pipeline per question:
  (optional) query rewrite -> retrieval -> (optional) tool planning + registry execution
  -> relevance gate -> grounded answer LLM call (output contract) -> deterministic post-checks.
The evaluation harness uses this exact runner, so what is tested is what ships.
"""
from __future__ import annotations

import json
import logging
import time

from pydantic import BaseModel, Field, model_validator

from llm import LLMClient, LLMError, render
from tools.registry import REGISTRY, execute
from utils.textmatch import ungrounded_numbers
from .agent_loader import LoadedAgent

log = logging.getLogger("forge.runtime")


class _AnswerLLM(BaseModel):
    """Output contract. `answer` is REQUIRED: a lenient default here once let models that
    replied with another key (e.g. "response") pass validation with an empty answer."""

    answer: str
    sources: list[str] = Field(default_factory=list)
    confidence: str = "medium"
    refused: bool = False
    refusal_reason: str = ""

    @model_validator(mode="before")
    @classmethod
    def _aliases(cls, v):
        if isinstance(v, dict) and "answer" not in v:
            for alt in ("response", "final_answer", "text", "content", "reply"):
                if isinstance(v.get(alt), str):
                    v = {**v, "answer": v[alt]}
                    break
        if isinstance(v, dict) and isinstance(v.get("sources"), list):
            v = {**v, "sources": [s if isinstance(s, str) else str(s.get("chunk_id") or s.get("id") or s) if isinstance(s, dict) else str(s) for s in v["sources"]]}
        return v

    @model_validator(mode="after")
    def _non_empty(self):
        if not self.refused and not self.answer.strip():
            raise ValueError('"answer" must contain the answer text (it may only be empty when "refused" is true)')
        return self


class _Call(BaseModel):
    tool: str
    args: dict = Field(default_factory=dict)


class _Plan(BaseModel):
    calls: list[_Call] = Field(default_factory=list)


class _Queries(BaseModel):
    queries: list[str] = Field(default_factory=list)


class ChatRunner:
    def __init__(self, agent: LoadedAgent, llm: LLMClient | None = None):
        self.agent = agent
        self.llm = llm or LLMClient()

    @property
    def d(self):
        return self.agent.definition

    # ---------------------------------------------------------------
    def _rewrite(self, question: str) -> list[str]:
        try:
            system, user = render("query_rewrite", domain=self.d.description, question=question)
            return self.llm.complete_json(system, user, _Queries, task="runtime.rewrite", max_tokens=200).queries[:3]
        except LLMError:
            return []

    def _plan_and_run_tools(self, question: str) -> list[dict]:
        names = self.agent.tool_names
        if not names:
            return []
        specs = [{"name": n, "description": REGISTRY[n].description, "input_schema": REGISTRY[n].input_model.model_json_schema()} for n in names]
        csv_info = "\n".join(f"- {d.filename}: columns {', '.join(d.columns)} ({d.n_rows} rows)" for d in self.agent.documents if d.doc_type == "csv") or "(none)"
        results: list[dict] = []
        for _round in range(2):  # lookup -> then compute with looked-up values
            system, user = render(
                "tool_planning",
                tools=json.dumps(specs, indent=1),
                csv_info=csv_info,
                previous=json.dumps(results, default=str)[:4000] if results else "(none)",
                question=question,
            )
            try:
                plan = self.llm.complete_json(system, user, _Plan, model=self.d.generation.model, task="runtime.tool_plan", max_tokens=400)
            except LLMError as e:
                log.warning("tool planning failed: %s", e)
                break
            new_calls = [c for c in plan.calls[:3] if not any(c.tool == r["tool"] and c.args == r["args"] for r in results)]
            if not new_calls:
                break
            for c in new_calls:
                out = execute(c.tool, c.args, self.agent.tool_ctx, allowed=names)
                results.append({"tool": c.tool, "args": c.args, **out})
        return results

    # ---------------------------------------------------------------
    def answer(self, question: str, history: list[dict] | None = None) -> dict:
        t0 = time.time()
        d = self.d
        question = (question or "").strip()[:2000]
        extra = self._rewrite(question) if d.retrieval.query_rewrite else []
        hits = self.agent.kb.search(question, top_k=d.retrieval.top_k, strategy=d.retrieval.strategy, extra_queries=extra)
        tool_calls = self._plan_and_run_tools(question)
        ok_tools = [t for t in tool_calls if t.get("ok")]
        best_rel = max((h.relevance for h in hits), default=0.0)
        retrieved = [h.to_dict() for h in hits]

        base = {
            "question": question,
            "retrieved": retrieved,
            "tool_calls": tool_calls,
            "query_variants": extra,
            "best_relevance": round(best_rel, 4),
        }
        # Relevance gate: nothing remotely relevant and no tool output -> refuse without an LLM call.
        if best_rel < d.retrieval.min_relevance and not ok_tools:
            return {
                **base,
                "answer": d.policies.refusal_message,
                "sources": [],
                "confidence": "high",
                "refused": True,
                "refusal_reason": f"no relevant passage (best relevance {best_rel:.2f} < {d.retrieval.min_relevance})",
                "refusal_source": "relevance_gate",
                "grounding_warnings": [],
                "latency_s": round(time.time() - t0, 2),
            }

        context = "\n\n".join(f"[{h.chunk.chunk_id} | {h.chunk.filename} p.{h.chunk.page}]\n{h.chunk.text}" for h in hits) or "(no passages)"
        tool_text = json.dumps(tool_calls, default=str, ensure_ascii=False)[:6000] if tool_calls else "(none)"
        hist = ""
        if history:
            turns = [f"{m.get('role', 'user')}: {str(m.get('content', ''))[:400]}" for m in history[-6:]]
            hist = "Conversation so far:\n" + "\n".join(turns) + "\n\n"
        system, user = render("agent_answer", system_prompt=d.system_prompt, context=context, tool_results=tool_text, history=hist, question=question)
        try:
            out = self.llm.complete_json(
                system, user, _AnswerLLM, model=d.generation.model, temperature=d.generation.temperature, max_tokens=d.generation.max_tokens, task="runtime.answer"
            )
        except LLMError as e:
            return {**base, "answer": "", "sources": [], "confidence": "low", "refused": False, "refusal_reason": "", "error": str(e), "grounding_warnings": [], "latency_s": round(time.time() - t0, 2)}

        # ---- deterministic post-checks --------------------------------
        valid_ids = {h.chunk.chunk_id: h for h in hits}
        sources, invalid = [], []
        for s in out.sources:
            s = str(s).strip().strip("[]")
            sid = s.split("|")[0].strip()
            if sid in valid_ids:
                h = valid_ids[sid]
                sources.append({"chunk_id": sid, "document": h.chunk.filename, "page": h.chunk.page})
            elif sid.startswith("tool:") and sid[5:] in self.agent.tool_names:
                sources.append({"chunk_id": sid, "document": sid, "page": None})
            else:
                invalid.append(s)
        warnings = []
        if invalid:
            warnings.append(f"removed citations to passages that were not retrieved: {invalid[:5]}")
        if not out.refused:
            ung = ungrounded_numbers(out.answer, context, tool_text, question)
            if ung:
                warnings.append(f"numbers not found in context or tool results: {sorted(ung)[:8]}")
        confidence = out.confidence.lower() if out.confidence.lower() in ("high", "medium", "low") else "medium"
        if warnings and confidence == "high":
            confidence = "medium"
        if d.policies.strict_grounding and any(w.startswith("numbers not found") for w in warnings):
            confidence = "low"
        return {
            **base,
            "answer": out.answer.strip(),
            "sources": sources,
            "confidence": confidence,
            "refused": bool(out.refused),
            "refusal_reason": out.refusal_reason,
            "refusal_source": "model" if out.refused else None,
            "grounding_warnings": warnings,
            "latency_s": round(time.time() - t0, 2),
        }
