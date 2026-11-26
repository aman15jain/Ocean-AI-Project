# ForgeAI architecture

## Components and boundaries

```mermaid
flowchart LR
    U[Browser<br/>React + Vite] -- "/api (REST)" --> B[backend/<br/>FastAPI public API]
    B -- SQLAlchemy --> DB[(SQLite / PostgreSQL<br/>agents, documents, runs,<br/>scorecards, iteration logs)]
    B -- "uploads (validated)" --> S[(storage/uploads)]
    B -- "internal HTTP<br/>services/agentic_client.py" --> A[agentic-backend/<br/>service.py]
    CLI[forge.py CLI] --> W
    A --> W[orchestration/workflow.py]
    W --> AG[agents/*<br/>intake, groundability, generator,<br/>eval writer, judge, critic, optimizer]
    W --> R[rag/*<br/>loader, splitter, embeddings,<br/>hybrid retriever]
    W --> E[evaluation/*<br/>eval generator, evaluator,<br/>scoring, report]
    W --> O[optimization/*<br/>failure classifier, fix ladders]
    W --> RT[runtime/*<br/>agent loader, chat runner]
    RT --> T[tools/registry<br/>csv_lookup, calculator,<br/>weather_api, current_date]
    AG & RT & E --> L[llm/client.py<br/>OpenAI-compatible: OpenRouter,<br/>Ollama, vLLM...]
    R --> V[(storage/vector_db<br/>ChromaDB + chunk/embedding cache)]
    W --> G[(storage/generated_agents/&lt;run&gt;<br/>every artifact, state.json)]
```

| Layer | Owns | Never does |
|---|---|---|
| `frontend/` | UI, uploads, polling, charts | call an LLM or the agentic service directly |
| `backend/` | validation, uploads, auth hook, DB persistence, run tracking, proxy | prompts, LLM calls, agent reasoning, optimisation |
| `agentic-backend/` | every prompt and LLM call, RAG, evals, judge, critic/optimizer, runtime | talk to the browser or the database |

The agentic backend is independently usable: `python forge.py run ...` runs the whole
factory without the backend or the frontend, and `service.py` exposes the same workflow
to the backend over an internal API (optionally protected by `AGENTIC_INTERNAL_TOKEN`).

## The factory pipeline

```mermaid
flowchart TD
    D[Documents] --> P[Load + profile documents<br/>injection scan]
    BR[Brief] --> I
    P --> I[Intake: draft requirements<br/>+ at most 5 questions]
    I -->|pause: answers or logged defaults| F[Finalize requirements]
    F --> GG[Groundability guard<br/>retrieve evidence per topic -> LLM verdict -><br/>verbatim quote verification]
    GG -->|pause: human approval / edits| GEN[Generator<br/>retrieval heuristics, gated tools,<br/>N prompt candidates + fixed guardrails]
    GEN --> EG[Eval generator<br/>LLM proposes, validator keeps only<br/>cases whose facts are in the source]
    EG --> J[Judge every case with the real chat runner<br/>deterministic checks + bias-hardened LLM judge]
    J --> TN{Prompt tournament<br/>pick best candidate}
    TN --> C[Critic: classify failures from signals<br/>LLM explains root cause]
    C --> OP[Optimizer: one targeted patch per category<br/>from an evidence-driven ladder]
    OP --> RE[Re-run full eval set]
    RE -->|score dropped: revert| C
    RE -->|threshold / 3 iterations / budget / no gain| REP[Honest report]
```

Every stage writes its output into `storage/generated_agents/<run_id>/` before the next
one starts; `state.json` records stage status, events and token usage. A crashed run is
marked `interrupted` on restart and `resume` continues from the last completed stage.

## Trust mechanisms (where the factory checks itself)

| Stage | LLM does | Deterministic check |
|---|---|---|
| Intake | drafts requirements and questions | question count capped at 5 in code; unanswered questions use logged defaults |
| Groundability | supported / partial / unsupported per topic | evidence quotes must be found verbatim in retrieved passages, otherwise the verdict is downgraded |
| Tool selection | proposes tools with a requirement quote | registry membership, tool precondition (e.g. CSV exists), quote must appear in the brief, quote must contain a tool intent cue |
| Eval generation | writes questions + expected facts | each fact must be in its source passage; false premises must actually be false; calculations recomputed by the safe calculator with operands from the record |
| Runtime | answers in the output contract | citations to non-retrieved passages removed; numbers absent from context flagged; relevance gate refuses without an LLM call |
| Judge | per-fact presence with quoted span | spans verified in the answer; numbers must match; judge vs matcher disagreement re-judged with reversed order; different model family |
| Critic | root-cause text | failure category comes from a decision tree over measured signals |
| Optimizer | writes one prompt rule | rule rejected if it contains test answers/numbers; regressions reverted |
| Report | narrative analysis | discarded if it contains any number not in the scorecard data |
