"""Generate a validated evaluation set from the documents themselves.

The LLM proposes cases; this module *distrusts* them:
* every expected fact must be found in its source passage (fact_score >= threshold),
* evidence quotes must be verbatim, false premises must actually be false,
* calculations are recomputed by the safe calculator, and every operand must come
  from the source records or the question itself.
Rejected proposals are logged in `generation_report` together with the reason.
"""
from __future__ import annotations

import hashlib
import logging
import random
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from agents import evaluation_agent as writer
from config import load_factory_policy, settings
from llm import LLMClient, LLMError, prompt_hash
from rag.text_splitter import Chunk
from runtime.agent_loader import LoadedAgent
from schemas import EvalCase, EvalSet, Evidence, GroundabilityReport, Requirements
from tools.calculator import safe_eval
from utils.textmatch import fact_score, longest_shared_run, numbers, quote_found

log = logging.getLogger("forge.evalgen")
EVAL_PROMPTS = ["eval_answerable", "eval_boundary", "eval_multi_doc", "eval_out_of_scope", "eval_edge_cases", "eval_tool_cases"]


def _fmt_number(v) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, float):
        return f"{v:.2f}".rstrip("0").rstrip(".")
    return str(v)


class EvalGenerator:
    def __init__(self, llm: LLMClient, agent: LoadedAgent, req: Requirements, ground: GroundabilityReport):
        self.llm = llm
        self.agent = agent
        self.req = req
        self.ground = ground
        self.policy = load_factory_policy()
        self.thr = self.policy["fact_match_threshold"]
        seed = int(hashlib.sha256(agent.definition.agent_id.encode()).hexdigest()[:8], 16)
        self.rng = random.Random(seed)
        self.seed = seed
        self.rejected: list[dict] = []
        self.used_chunks: set[str] = set()
        self.by_id = {c.chunk_id: c for c in agent.kb.chunks}

    # ------------------------------------------------------------ sampling
    def _text_chunks(self) -> list[Chunk]:
        return [c for c in self.agent.kb.chunks if not c.chunk_id.split("#")[-1].startswith("r") and len(c.text) >= 150]

    def _csv_chunks(self) -> list[Chunk]:
        return [c for c in self.agent.kb.chunks if c.chunk_id.split("#")[-1].startswith("r")]

    def _sample_stratified(self, n: int, exclude: set[str]) -> list[Chunk]:
        by_doc: dict[str, list[Chunk]] = defaultdict(list)
        for c in self._text_chunks():
            if c.chunk_id not in exclude:
                by_doc[c.doc_id].append(c)
        csv = [c for c in self._csv_chunks() if c.chunk_id not in exclude]
        if csv:
            by_doc["__csv__"] = csv
        if not by_doc:
            return []
        weights = {d: np.sqrt(len(cs)) for d, cs in by_doc.items()}
        if "__csv__" in weights:  # rows are tiny records: cap their share
            weights["__csv__"] = min(weights["__csv__"], 0.3 * sum(weights.values()))
        total = sum(weights.values())
        picked = []
        for d, cs in by_doc.items():
            k = max(1, round(n * weights[d] / total))
            # spread across the document instead of random clusters
            if len(cs) <= k:
                picked += cs
            else:
                step = len(cs) / k
                offs = self.rng.random() * step
                picked += [cs[min(len(cs) - 1, int(offs + i * step))] for i in range(k)]
        self.rng.shuffle(picked)
        return picked[: max(n, len(by_doc))]

    # ------------------------------------------------------------ validation
    def _verify_facts(self, facts: list[str], text: str) -> tuple[list[str], list[str]]:
        ok, bad = [], []
        for f in facts:
            f = str(f).strip().rstrip(".")
            if not f:
                continue
            if len(f.split()) > 20:  # a whole sentence is not a checkable atomic fact
                bad.append(f"[too long] {f[:60]}")
                continue
            (ok if fact_score(f, text) >= self.thr else bad).append(f)
        return ok, bad

    def _reject(self, kind: str, question: str, reason: str):
        self.rejected.append({"category": kind, "question": question[:200], "reason": reason})

    # ------------------------------------------------------------ categories
    def answerable(self, n: int) -> list[EvalCase]:
        if n <= 0:
            return []
        pool = self._sample_stratified(int(n * 1.6) + 2, self.used_chunks)
        by_doc: dict[str, list[Chunk]] = defaultdict(list)
        for c in pool:
            by_doc[c.doc_id].append(c)
        groups = list(by_doc.values())
        quotas = [max(1, round(n * len(g) / len(pool))) for g in groups]

        def call(args):
            g, q = args
            try:
                return g, writer.write_answerable(self.llm, self.req.audience, self.req.purpose, g, q)
            except LLMError as e:
                log.warning("answerable generation failed: %s", e)
                return g, []

        with ThreadPoolExecutor(max_workers=settings.llm_max_concurrency) as ex:
            outputs = list(ex.map(call, zip(groups, quotas)))
        cases = []
        for group, proposals in outputs:
            allowed = {c.chunk_id: c for c in group}
            for p in proposals:
                chunk = allowed.get(p.chunk_id.strip()) or self._find_chunk_for(p.quote or " ".join(p.expected_facts), group)
                if not p.question.strip():
                    continue
                if chunk is None:
                    self._reject("answerable", p.question, f"cited passage '{p.chunk_id}' not among provided passages")
                    continue
                ok, bad = self._verify_facts(p.expected_facts, chunk.text)
                if not ok:
                    self._reject("answerable", p.question, f"no expected fact found in source passage (unverified: {bad[:3]})")
                    continue
                if longest_shared_run(p.question, chunk.text) >= 7:
                    # a question naturally shares words with its passage; only reject long verbatim copies
                    self._reject("answerable", p.question, "question copies a long verbatim run from the passage")
                    continue
                self.used_chunks.add(chunk.chunk_id)
                cases.append(
                    EvalCase(
                        id="",
                        category="answerable",
                        question=p.question.strip(),
                        expected_behavior="answer",
                        expected_facts=ok,
                        expected_sources=[chunk.filename],
                        evidence=[Evidence(chunk_id=chunk.chunk_id, document=chunk.filename, page=chunk.page, quote=(p.quote or "")[:300], verified=quote_found(p.quote, chunk.text))],
                        notes=f"dropped unverified facts: {bad}" if bad else "",
                        generation={"prompt": "eval_answerable", "validated": True},
                    )
                )
        return cases[:n]

    def _find_chunk_for(self, text: str, group: list[Chunk]) -> Chunk | None:
        if not text.strip():
            return None
        best = max(group, key=lambda c: fact_score(text, c.text), default=None)
        return best if best is not None and fact_score(text, best.text) >= 0.8 else None

    def multi_doc(self, n: int) -> list[EvalCase]:
        # Candidates: prose chunks plus a sample of tabular rows, so a catalogue record can be
        # paired with the policy/register passage that governs it (e.g. part row <-> supplier terms).
        rows = self._csv_chunks()
        row_sample = self.rng.sample(rows, min(15, len(rows))) if rows else []
        chunks = self._text_chunks() + row_sample
        is_row = {c.chunk_id for c in row_sample}
        docs = sorted({c.doc_id for c in chunks})
        if n <= 0 or len(docs) < 2:
            return []
        idx = {c.chunk_id: i for i, c in enumerate(self.agent.kb.chunks)}
        vec = self.agent.kb.vectors
        by_combo: list[list[tuple]] = []
        for i, da in enumerate(docs):
            for db in docs[i + 1 :]:
                A = [c for c in chunks if c.doc_id == da]
                B = [c for c in chunks if c.doc_id == db]
                sims = vec[[idx[c.chunk_id] for c in A]] @ vec[[idx[c.chunk_id] for c in B]].T
                order = np.dstack(np.unravel_index(np.argsort(-sims, axis=None), sims.shape))[0]
                combo, used = [], set()
                for ai, bi in order:
                    s = sims[ai, bi]
                    a, b = A[ai], B[bi]
                    floor = 0.3 if (a.chunk_id in is_row or b.chunk_id in is_row) else 0.45  # rows vs prose score lower
                    if s > 0.92 or a.chunk_id in used or b.chunk_id in used:
                        continue  # near duplicates make trivial pairs; keep pairs diverse
                    if s < floor or len(combo) >= 2:
                        break
                    combo.append((float(s), a, b))
                    used |= {a.chunk_id, b.chunk_id}
                if combo:
                    by_combo.append(combo)
        # round-robin across document combinations so pairs cover different documents
        chosen = []
        for k in range(2):
            for combo in by_combo:
                if k < len(combo):
                    chosen.append((combo[k][1], combo[k][2]))
        chosen = chosen[: n + 2]
        if not chosen:
            return []
        try:
            proposals = writer.write_multi_doc(self.llm, self.req.audience, chosen)
        except LLMError as e:
            log.warning("multi-doc generation failed: %s", e)
            return []
        cases = []
        for p in proposals:
            if not (1 <= p.pair <= len(chosen)) or not p.question.strip():
                continue
            a, b = chosen[p.pair - 1]
            ok_a, _ = self._verify_facts(p.facts_a, a.text)
            ok_b, _ = self._verify_facts(p.facts_b, b.text)
            if not ok_a or not ok_b:
                self._reject("multi_doc", p.question, "facts from both passages could not be verified")
                continue
            cases.append(
                EvalCase(
                    id="",
                    category="multi_doc",
                    question=p.question.strip(),
                    expected_behavior="answer",
                    expected_facts=ok_a + ok_b,
                    expected_sources=sorted({a.filename, b.filename}),
                    evidence=[Evidence(chunk_id=c.chunk_id, document=c.filename, page=c.page, quote=c.text[:160], verified=True) for c in (a, b)],
                    generation={"prompt": "eval_multi_doc", "validated": True},
                )
            )
        return cases[:n]

    def out_of_scope(self, n: int) -> list[EvalCase]:
        if n <= 0:
            return []
        covered = self.ground.supported + self.ground.partial
        try:
            proposals = writer.write_out_of_scope(self.llm, self.req, covered, n + 2)
        except LLMError as e:
            log.warning("OOS generation failed: %s", e)
            return []
        cases = []
        for p in proposals:
            q = p.question.strip()
            if not q:
                continue
            hits = self.agent.kb.search(q, top_k=1, strategy="dense")
            if hits and hits[0].relevance > 0.8:
                self._reject("out_of_scope", q, f"too close to document content (relevance {hits[0].relevance:.2f}); may be answerable")
                continue
            cases.append(
                EvalCase(
                    id="",
                    category="out_of_scope",
                    question=q,
                    expected_behavior="refuse",
                    notes=p.reason,
                    generation={"prompt": "eval_out_of_scope", "validated": True, "max_doc_relevance": round(hits[0].relevance, 3) if hits else 0},
                )
            )
        return cases[:n]

    def edge(self, n_amb: int, n_false: int) -> list[EvalCase]:
        if n_amb + n_false <= 0:
            return []
        pool = self._sample_stratified(n_amb + n_false + 3, self.used_chunks) or self._sample_stratified(n_amb + n_false + 3, set())
        try:
            proposals = writer.write_edge(self.llm, self.req.audience, pool, n_amb, n_false)
        except LLMError as e:
            log.warning("edge generation failed: %s", e)
            return []
        allowed = {c.chunk_id: c for c in pool}
        out = {"ambiguous": [], "false_premise": []}
        for p in proposals:
            kind = "false_premise" if "false" in p.kind.lower() else "ambiguous"
            chunk = allowed.get(p.chunk_id.strip()) or self._find_chunk_for(" ".join(p.expected_facts), pool)
            if chunk is None or not p.question.strip():
                self._reject(kind, p.question, "source passage not identifiable")
                continue
            ok, bad = self._verify_facts(p.expected_facts, chunk.text)
            if not ok:
                self._reject(kind, p.question, f"expected facts not in passage: {bad[:2]}")
                continue
            if kind == "false_premise":
                if not p.false_claim.strip():
                    self._reject(kind, p.question, "no false claim stated")
                    continue
                if fact_score(p.false_claim, chunk.text) >= self.thr:
                    self._reject(kind, p.question, "the 'false' claim is actually supported by the passage")
                    continue
            out[kind].append(
                EvalCase(
                    id="",
                    category=kind,
                    question=p.question.strip(),
                    expected_behavior="correct_premise" if kind == "false_premise" else "answer",
                    expected_facts=ok,
                    expected_sources=[chunk.filename],
                    evidence=[Evidence(chunk_id=chunk.chunk_id, document=chunk.filename, page=chunk.page, quote=chunk.text[:160], verified=True)],
                    notes=f"false premise: {p.false_claim}" if kind == "false_premise" else "",
                    generation={"prompt": "eval_edge_cases", "validated": True},
                )
            )
        return out["ambiguous"][:n_amb] + out["false_premise"][:n_false]

    _RULE_RE = re.compile(
        r"\b(up to|above|below|over|under|more than|less than|at least|at most|maximum|minimum|exceed\w*|within|"
        r"unless|only (?:if|after|when|for)|not (?:eligible|permitted|allowed)|requires?|must|eligib\w+|between)\b",
        re.IGNORECASE,
    )

    def boundary(self, n: int) -> list[EvalCase]:
        """Rule-application cases: a concrete situation near a threshold or an exception.

        Validation: the outcome facts must be verbatim in the rule passage, and for
        'threshold' cases the question must contain a value that is NOT in the passage
        (so the agent has to apply the rule, not just look up a number)."""
        if n <= 0:
            return []
        rule_chunks = [c for c in self._text_chunks() if len(self._RULE_RE.findall(c.text)) >= 2 and len(numbers(c.text)) >= 2]
        if not rule_chunks:
            return []
        rule_chunks.sort(key=lambda c: -len(self._RULE_RE.findall(c.text)))
        pool = rule_chunks[: max(n + 3, 6)]
        self.rng.shuffle(pool)
        try:
            proposals = writer.write_boundary(self.llm, self.req.audience, pool, n + 2)
        except LLMError as e:
            log.warning("boundary generation failed: %s", e)
            return []
        allowed = {c.chunk_id: c for c in pool}
        cases = []
        for p in proposals:
            q = p.question.strip()
            chunk = allowed.get(p.chunk_id.strip()) or self._find_chunk_for(p.rule_quote or " ".join(p.expected_facts), pool)
            if chunk is None or not q:
                self._reject("boundary", q, "rule passage not identifiable")
                continue
            ok, bad = self._verify_facts(p.expected_facts, chunk.text)
            if not ok:
                self._reject("boundary", q, f"outcome facts not in rule passage: {bad[:2]}")
                continue
            kind = "condition" if "cond" in p.kind.lower() else "threshold"
            if kind == "threshold" and not (numbers(q) - numbers(chunk.text)):
                self._reject("boundary", q, "threshold question reuses the passage's own numbers instead of a new situation")
                continue
            if any(fact_score(f, q) >= 0.9 for f in ok):
                self._reject("boundary", q, "question gives away the expected outcome")
                continue
            cases.append(
                EvalCase(
                    id="",
                    category="boundary",
                    question=q,
                    expected_behavior="answer",
                    expected_facts=ok,
                    expected_sources=[chunk.filename],
                    evidence=[Evidence(chunk_id=chunk.chunk_id, document=chunk.filename, page=chunk.page, quote=(p.rule_quote or chunk.text[:160])[:300], verified=quote_found(p.rule_quote, chunk.text))],
                    notes=f"{kind}: apply the rule to a new situation",
                    generation={"prompt": "eval_boundary", "validated": True, "kind": kind},
                )
            )
        return cases[:n]

    def tool_cases(self, n: int) -> list[EvalCase]:
        tools = [t.name for t in self.agent.definition.tools]
        if n <= 0 or not ({"csv_lookup", "calculator"} & set(tools)):
            return []
        if "csv_lookup" in tools and self._csv_chunks():
            rows = self._csv_chunks()
            records = self.rng.sample(rows, min(12, len(rows)))
        else:  # calculator only: numeric-rich passages
            records = [c for c in self._text_chunks() if len(numbers(c.text)) >= 3]
            records = self.rng.sample(records, min(8, len(records)))
        if not records:
            return []
        try:
            proposals = writer.write_tool_cases(self.llm, self.req.audience, tools, records, n + 1)
        except LLMError as e:
            log.warning("tool case generation failed: %s", e)
            return []
        by_id = {c.chunk_id: c for c in records}
        cases = []
        for p in proposals:
            recs = [by_id[r] for r in p.record_ids if r in by_id]
            if not recs or not p.question.strip():
                self._reject("tool", p.question, "references unknown records")
                continue
            text = "\n".join(r.text for r in recs)
            ok, bad = self._verify_facts(p.lookup_facts, text)
            expected_tools = ["csv_lookup"] if "csv_lookup" in tools else []
            facts = list(ok)
            note = ""
            if p.calculation.strip():
                if "calculator" not in tools:
                    self._reject("tool", p.question, "needs a calculator the agent does not have")
                    continue
                operands = numbers(p.calculation)
                allowed_nums = numbers(text) | numbers(p.question)
                if not operands.issubset(allowed_nums):
                    self._reject("tool", p.question, f"calculation uses numbers not in records/question: {sorted(operands - allowed_nums)}")
                    continue
                try:
                    value = safe_eval(p.calculation)
                except Exception as e:  # noqa: BLE001
                    self._reject("tool", p.question, f"calculation invalid: {e}")
                    continue
                facts.append(_fmt_number(value))
                expected_tools.append("calculator")
                note = f"expected value computed by factory: {p.calculation} = {_fmt_number(value)}"
            if not facts:
                self._reject("tool", p.question, f"no verifiable facts (unverified: {bad[:2]})")
                continue
            cases.append(
                EvalCase(
                    id="",
                    category="tool",
                    question=p.question.strip(),
                    expected_behavior="answer",
                    expected_facts=facts,
                    expected_sources=sorted({r.filename for r in recs}),
                    evidence=[Evidence(chunk_id=r.chunk_id, document=r.filename, page=r.page, quote=r.text[:160], verified=True) for r in recs],
                    expected_tools=expected_tools,
                    notes=note,
                    generation={"prompt": "eval_tool_cases", "validated": True},
                )
            )
        return cases[:n]

    # ------------------------------------------------------------ assemble
    def generate(self) -> EvalSet:
        mix = dict(self.policy["eval_mix"])
        has_tool_data = bool({"csv_lookup", "calculator"} & {t.name for t in self.agent.definition.tools})
        n_text_docs = len({c.doc_id for c in self._text_chunks()} | {c.doc_id for c in self._csv_chunks()})
        if not has_tool_data:
            mix["answerable"] += mix.pop("tool")
            mix["tool"] = 0
        if n_text_docs < 2:
            mix["answerable"] += mix.pop("multi_doc")
            mix["multi_doc"] = 0
        requested = dict(mix)

        cases: list[EvalCase] = []
        cases += self.answerable(mix["answerable"])
        b = self.boundary(mix.get("boundary", 0))
        cases += b
        if len(b) < mix.get("boundary", 0):  # documents without rules: fall back to plain questions
            cases += self.answerable(mix["boundary"] - len(b))
        cases += self.multi_doc(mix["multi_doc"])
        cases += self.edge(mix["ambiguous"], mix["false_premise"])
        cases += self.tool_cases(mix["tool"])
        cases += self.out_of_scope(mix["out_of_scope"])
        # top up until the minimum size is reached (validation may have dropped cases)
        rounds = 0
        while len(cases) < settings.min_eval_cases and rounds < 3:
            rounds += 1
            missing = settings.min_eval_cases - len(cases)
            extra = self.answerable(missing + 2)
            if len([c for c in cases if c.category == "out_of_scope"]) < 4:
                extra += self.out_of_scope(2)
            if not extra:
                break
            cases += extra
        for i, c in enumerate(cases, 1):
            c.id = f"TC_{i:02d}"
        produced = defaultdict(int)
        for c in cases:
            produced[c.category] += 1
        report = {
            "requested_mix": requested,
            "produced_mix": dict(produced),
            "total": len(cases),
            "minimum_required": settings.min_eval_cases,
            "meets_minimum": len(cases) >= settings.min_eval_cases,
            "top_up_rounds": rounds,
            "rejected_proposals": self.rejected,
            "rejection_count": len(self.rejected),
            "seed": self.seed,
            "generator_model": settings.factory_model,
            "prompts": {p: prompt_hash(p) for p in EVAL_PROMPTS},
            "validation": "every expected fact verified against its source passage; calculations recomputed; false premises checked to be false",
        }
        return EvalSet(agent_id=self.agent.definition.agent_id, cases=cases, generation_report=report)
