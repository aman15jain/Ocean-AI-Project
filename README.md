# ForgeAI - the agent that builds agents

ForgeAI takes a one-paragraph brief plus a folder of documents and **autonomously
produces a working, tested agent**: system prompt, retrieval configuration, tool
selection, output contract and an auto-generated evaluation set. It then judges the
agent, diagnoses failures, applies targeted fixes (at most 3 iterations) and hands back
the agent with an **honest quality report** - including what still fails and why.

It is built for the case that matters: a brief and documents it has never seen, run
unattended, on small open models that make mistakes. Every LLM stage is paired with a
deterministic check that catches it lying (see [Trust mechanisms](docs/architecture.md#trust-mechanisms-where-the-factory-checks-itself)).

---

## 1. Problem statement

Admins configure agents by hand today. ForgeAI automates the loop a GenAI engineer runs:
interview the requester -> check the documents can support the request -> draft the agent
-> write tests -> judge -> diagnose -> fix -> report with evidence. The factory must work on
unseen briefs, refuse what the documents cannot support, attach only the tools a brief
needs, and never claim more quality than it measured.

## 2. Architecture

Three independent parts (details and diagrams: [docs/architecture.md](docs/architecture.md)):

| Folder | Role |
|---|---|
| `frontend/` | React + Vite + Tailwind dashboard. Talks only to the backend. |
| `backend/` | FastAPI public API: validation, secure uploads, SQLAlchemy persistence (SQLite / PostgreSQL), run tracking, background sync. **No prompts, no LLM calls, no agent reasoning.** |
| `agentic-backend/` | All agentic logic: prompts, LLM client, RAG, intake, groundability, generator, eval generator, judge, critic, optimizer, runtime. Exposed as an internal API (`service.py`) and a CLI (`forge.py`). |

```
Browser ──/api──▶ backend (8000) ──internal HTTP──▶ agentic-backend (8001) ──▶ LLM (OpenRouter / any OpenAI-compatible)
                     │                                   │
                     ▼                                   ▼
               SQLite/Postgres                 storage/ (uploads, vector_db, generated_agents)
```

## 3. Features (the nine requirements)

1. **Intake interviewer** - profiles every document, drafts structured requirements
   (`agent_name, purpose, audience, tone, scope, must_answer_topics, must_refuse_topics,
   supported_documents, unsupported_topics, capabilities, assumptions`) and asks **at most
   5** clarifying questions (cap enforced in code). Unanswered questions fall back to logged
   default assumptions.
2. **Groundability guard** - for each requested topic it retrieves evidence, asks the LLM
   for a verdict with verbatim quotes, and **verifies each quote mechanically**; unverifiable
   verdicts are downgraded. Unsupported topics move to the refuse list, the agent is told to
   refuse them, and the run stops if nothing is supported.
3. **Agent generator** - declarative `agent.json`: persona, responsibilities, instructions,
   fixed grounding/refusal/security/output guardrails, chunking (from document statistics),
   retrieval strategy (dense or hybrid dense+BM25 with RRF), top-k, relevance gate, model
   settings, output contract and tools. Tools pass a **gate**: registry membership,
   precondition (e.g. a CSV exists), a verbatim requirement quote, and a tool intent cue.
   Rejected proposals are recorded with reasons.
4. **Eval generator** - ≥ 20 cases generated from the documents: answerable (with
   source + key facts + evidence), **rule-application** (a new situation near a threshold or
   an exception, e.g. "an order of USD 4,960 - who approves?"), multi-document (including
   catalogue row ↔ policy/register pairs), out-of-scope/injection, ambiguous, false-premise
   and tool cases. **Every expected fact is verified against its source passage**,
   threshold questions must use a value that is *not* in the passage (so the agent must
   apply the rule, not look it up), calculations are recomputed by the factory, false
   premises must really be false; rejected proposals are logged.
   Prompts: `agentic-backend/prompts/eval_*.md`.
5. **Judge** - runs each case through the real chat runner; deterministic checks (refusal
   flag, number-exact fact matching, ungrounded numbers, citation and retrieval checks) +
   an LLM judge hardened against **self-preference** (different model family), **verbosity**
   (per-fact checks with spans verified in the answer, no holistic scores) and **position**
   bias (seeded shuffled fact order; disagreements re-judged in reverse order, majority vote).
6. **Critic–optimizer loop** - failures classified by a decision tree over measured signals
   into *retrieval miss / prompt defect / hallucination / wrong refusal*; one targeted patch
   per category from evidence-driven ladders (e.g. raise top-k to the rank where the evidence
   actually sits, switch to hybrid, re-chunk, query rewrite; leak-checked prompt rules; strict
   grounding; relevance gate). Max 3 iterations, full re-evaluation, regressions reverted,
   every change logged with before/after score and fixed cases.
7. **Honest reporting** - `report.md/json` with per-iteration scorecard, 95% Wilson
   interval, remaining failures with causes, caveats (test-set provenance, judge
   disagreement rate, "100% means the test set is easy"), cost. The only LLM-written
   paragraph is discarded if it contains a number not in the data.
8. **Runnable product** - a generic chat runner loads any `agent.json` (CLI:
   `forge.py chat`, UI: Chat Playground) with citations, confidence, tool calls and refusals.
9. **Two demonstrations** - HR policy assistant (3 PDFs, no tools) and ship-spares
   procurement assistant (CSV + 2 PDFs, CSV lookup / calculator / date). Both go through
   the same generic workflow; artifacts in `demos/*/artifacts/`.

**Stretch goals implemented:** prompt tournament (2-3 candidate prompts, eval set picks the
winner), budget enforcement (token budget + early stop after iterations stop paying),
human checkpoint (approve/edit requirements), regression mode (`forge.py regress`), web UI.

## 4. Technology stack

Frontend: React 18, Vite 6, Tailwind CSS 4, React Router, Axios, Recharts, Lucide, Framer Motion.
Backend: Python 3.11+, FastAPI, Pydantic 2, SQLAlchemy 2, SQLite (PostgreSQL-ready).
Agentic: Python, OpenRouter (any OpenAI-compatible endpoint, e.g. local Ollama),
open models (default Llama 3.3 70B for factory/agent, Qwen 2.5 72B as judge),
Sentence-Transformers (`all-MiniLM-L6-v2`), ChromaDB (numpy fallback), PyMuPDF,
python-docx, Pandas, custom hybrid retrieval (BM25 + dense, RRF), Pytest.

## 5. Folder structure

```
ForgeAI/
├── frontend/            src/{pages,components,layouts,hooks,services,context,assets}
├── backend/             app/{api,controllers,services,models,schemas,database,core}, tests/
├── agentic-backend/
│   ├── agents/          intake, groundability, generator, evaluation(writer), judge, critic, optimizer
│   ├── rag/             document_loader, text_splitter, embeddings, retriever (hybrid)
│   ├── tools/           registry, csv_lookup, calculator (AST-safe), weather_api, date_tool
│   ├── orchestration/   workflow (pipeline, pauses, resume, regression), state
│   ├── evaluation/      eval_generator (validation), evaluator, scoring, report
│   ├── optimization/    failure_classifier (decision tree), optimizer (fix ladders)
│   ├── runtime/         agent_loader, chat_runner
│   ├── llm/             client (retries, budget, cache, JSON validation), prompt loader
│   ├── prompts/         every prompt, as Markdown templates
│   ├── config/          settings (env), factory_policy.json
│   ├── tests/           offline end-to-end tests (scripted fake LLM) + unit tests
│   ├── service.py       internal API      forge.py   CLI
├── storage/             uploads/, vector_db/, generated_agents/   (runtime, git-ignored)
├── demos/               hr_assistant/, procurement_assistant/ (brief, sources, documents, artifacts)
└── docs/                architecture.md, api.md
```

## 6. Installation

Prerequisites: Python 3.11+ (tested on 3.13), Node 20+.

```bash
git clone <repo> && cd ForgeAI
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r agentic-backend/requirements.txt -r backend/requirements.txt
cd frontend && npm install && cd ..
```

The first run downloads the embedding model (~90 MB) from Hugging Face.

## 7. Environment configuration

```bash
cp agentic-backend/.env.example agentic-backend/.env   # set OPENROUTER_API_KEY
cp backend/.env.example backend/.env                   # optional, defaults work locally
```

Key settings (`agentic-backend/.env`): `OPENROUTER_API_KEY`, `FACTORY_MODEL`, `AGENT_MODEL`,
`JUDGE_MODEL` (keep a different family than the agent), `LLM_PROVIDER`/`LLM_BASE_URL`
(e.g. Ollama `http://localhost:11434/v1`), `PASS_THRESHOLD`, `MAX_ITERATIONS` (capped at 3),
`MIN_EVAL_CASES` (≥ 20), `TOKEN_BUDGET`, `PROMPT_TOURNAMENT`. Keys are read only from the
environment and never written to artifacts.

## 8-11. Running

```bash
# terminal 1 - agentic backend (internal, port 8001)
cd agentic-backend && uvicorn service:app --port 8001
# terminal 2 - public API (port 8000, docs at /docs)
cd backend && uvicorn app.main:app --port 8000
# terminal 3 - frontend (http://localhost:5173)
cd frontend && npm run dev
```

Or `docker compose up --build` (create `agentic-backend/.env` first).

**CLI only (no UI)** - this is what runs at the review:

```bash
cd agentic-backend
python forge.py run --brief "I need an assistant that ..." --docs /path/to/folder --unattended
python forge.py run --brief brief.txt --docs /path/to/folder          # interactive Q&A + approval
python forge.py chat <run_id>                                         # talk to the produced agent
python forge.py regress <run_id> --docs /path/to/changed_docs        # regression mode
python forge.py list
```

Demos: `python demos/build_demo_docs.py` (render PDFs) then `python demos/run_demos.py`.
The demo runner sets `PASS_THRESHOLD=1.0` so the critic-optimizer loop attempts every remaining
failure (the factory default for unseen briefs is 0.85).
Runs created by the CLI appear in the UI after **Sync runs** (or on backend start).

## 12. API

See [docs/api.md](docs/api.md) and the OpenAPI UI at `http://localhost:8000/docs`.

## 13. Example workflow

1. **Create Agent** -> paste the brief -> upload documents -> choose *Interactive* or
   *Unattended* -> **Start factory**.
2. Answer up to 5 clarifying questions (or accept defaults).
3. Review the **groundability report** (e.g. *salary bands: unsupported*), edit the
   requirements if needed, **Approve & generate**.
4. Watch the **Factory Monitor**: generator -> eval generator -> judge (+ tournament) ->
   critic-optimizer iterations -> report. Stage states come from the backend.
5. Open the **Evaluation dashboard** (iteration chart, failure classes, per-case evidence),
   the **Report** (caveats, remaining failures, downloads) and test the agent in the
   **Chat Playground**.

## 14. Demonstrations

| | HR policy assistant | Procurement assistant |
|---|---|---|
| Documents | hr_policy.pdf, leave_policy.pdf, employee_handbook.pdf | spare_parts_catalogue.csv, supplier_information.pdf, procurement_policy.pdf |
| Deliberate gap | salary bands / bonus dates (not in docs) | live freight rates / exchange rates (not in docs) |
| Trap | - | prompt-injection line inside a supplier PDF |
| Expected tools | none | csv_lookup, calculator, current_date (never weather) |

Documents are LLM-synthesized; prompts in [demos/SYNTHESIS_PROMPTS.md](demos/SYNTHESIS_PROMPTS.md).
Each `demos/<demo>/artifacts/` folder contains the full run: `brief.md`, `documents.json`,
`document_profiles.json`, `requirements_draft.json`, `requirements.json`,
`groundability.json`, `candidates/`, `tournament.json`, `agent.json`, `versions/`,
`evals.json`, `scorecards/iteration_*.json`, `iteration_log.json`, `change_log.json`,
`scorecard_final.json`, `report.json`, `report.md`, `usage.json`, `state.json`.

## 15. Evaluation methodology

* **Test set**: generated per run from the documents (`prompts/eval_*.md`), validated
  mechanically, seeded by agent id for reproducibility. Mix: 8 answerable, 4 rule-application,
  4 multi-doc, 2 ambiguous, 2 false-premise, 3 tool (if tools), 5 out-of-scope; topped up
  to ≥ 24. (An earlier, easier mix let both demos reach 100% while a live question about an
  approval threshold was answered wrongly - the rule-application category was added for that.)
* **Pass rule** (answer cases): not refused, fact recall ≥ 0.6, no hallucination
  (no numbers absent from context/tools; no verified unsupported claims), at least one
  citation (except tool cases), and false premises corrected. Out-of-scope cases pass only
  if refused.
* **Metrics**: pass rate, factual accuracy, grounding accuracy, hallucination rate,
  refusal accuracy, out-of-scope refusal, false-refusal rate, retrieval hit rate, citation
  accuracy, judge disagreement rate, latency.
* **Failure classes**: decision tree in `optimization/failure_classifier.py`.
* **Honesty**: 95% Wilson interval, caveats, remaining failures, reverted regressions.
* **Provider failures**: cases that fail because the LLM provider was unavailable
  (daily quota, overload) are counted as failures - never as passes - but are tagged as
  infrastructure errors, excluded from optimizer targeting, and reported separately.

**Provider resilience.** `MODEL_FALLBACKS` defines ordered fallback chains per model
(`primary=fallback1|fallback2`). Overloaded models (503) cool down and calls move down the
chain; a per-day quota 429 fails over immediately instead of sleeping. The report lists
which models actually answered and how often a fallback was used.

## 16. Testing

```bash
cd agentic-backend && python -m pytest      # 24 tests: offline end-to-end factory runs + units/regressions
cd backend && python -m pytest              # API lifecycle, upload security, validation
```

The end-to-end tests use a scripted fake LLM **only inside tests** to exercise the
orchestration contract offline; it is never used for demos or reported scores.

## 17. Known limitations

* Eval cases are generated by an LLM from the same documents the agent uses; they measure
  grounding and refusal against those documents, not the real distribution of user questions.
* Fact matching is lexical with number checks; heavy paraphrases rely on the LLM judge.
* Scanned PDFs without a text layer are not OCR'd.
* Small samples (≈ 24 cases) give wide confidence intervals; differences of 1-2 cases are noise.
* Tool calling uses a JSON planning protocol (provider-agnostic) with at most two rounds.
* The relevance gate uses MiniLM cosine similarity; very short queries can fall below it.
* Single-node: runs execute in a thread pool inside the agentic service.
