# API reference

Interactive OpenAPI docs: `http://localhost:8000/docs` (public API) and
`http://localhost:8001/docs` (internal agentic API).

All public routes are under `/api`. If `API_KEYS` is set, send `Authorization: Bearer <key>`.
Errors use `{"detail": "..."}` (422 adds `errors: [{field, message}]`).

## Agents and factory runs

| Method | Path | Body / params | Notes |
|---|---|---|---|
| POST | `/api/agents/create` | `{brief, name?}` | 201, creates a draft agent |
| POST | `/api/agents/{id}/upload-documents` | multipart `files[]` | 201; PDF/DOCX/TXT/MD/CSV, magic-byte check, size limit, sanitised names |
| POST | `/api/agents/upload-documents?agent_id=` | multipart `files[]` | alias |
| DELETE | `/api/agents/{id}/documents/{doc_id}` | | only before start |
| POST | `/api/agents/{id}/start` | `{unattended: bool}` | 202; 400 without documents, 409 if running |
| GET | `/api/agents/{id}/status` | | live state: `status`, `stages{}`, `questions[]`, `events[]`, `usage`, plus `requirements` and `groundability` once available |
| POST | `/api/agents/{id}/answers` | `{answers: {Q1: "..."}}` | while `awaiting_answers` (max 5) |
| POST | `/api/agents/{id}/approve` | `{requirements?: {...edited}}` | human checkpoint while `awaiting_approval` |
| POST | `/api/agents/{id}/resume` | | continue a failed/interrupted run |
| GET | `/api/agents` | | library list |
| POST | `/api/agents/sync` | | import runs created by the CLI (e.g. demos) |
| GET | `/api/agents/{id}` | | detail + documents + definition |
| GET | `/api/agents/{id}/configuration` | | the declarative `agent.json` |
| POST | `/api/agents/{id}/chat` | `{message, history[]}` | generic chat runner; returns `answer, sources[], confidence, refused, refusal_reason, tool_calls[], retrieved[], grounding_warnings[]` |

Run status values: `running`, `awaiting_answers`, `awaiting_approval`, `completed`,
`failed`, `interrupted`. Stage values: `pending`, `running`, `waiting`, `completed`, `failed`.

## Evaluations and reports

| Method | Path | Notes |
|---|---|---|
| GET | `/api/evaluations/{id}` | `{eval_set, final_scorecard}` (per-case results with checks and judge output) |
| GET | `/api/evaluations/{id}/scorecard` | final scorecard |
| GET | `/api/evaluations/{id}/iterations` | `{scorecards[], changes[], iteration_log[], tournament}` |
| GET | `/api/reports/{id}` | `{report, markdown}` |
| GET | `/api/reports/{id}/download?artifact=` | `agent`, `evals`, `iterations`, `changes`, `scorecard`, `report`, `report_md`, `requirements`, `groundability`, `tournament` |
| GET | `/api/dashboard/stats` | counts, average score, recent agents/runs |
| GET | `/api/tools` | tool registry specs |
| GET | `/api/health` | backend + agentic service + LLM configuration |

## Internal agentic API (backend -> agentic only)

`POST /runs`, `GET /runs`, `GET /runs/{id}`, `POST /runs/{id}/answers`,
`POST /runs/{id}/approve`, `POST /runs/{id}/resume`, `GET /runs/{id}/artifacts[/{name}]`,
`GET /runs/{id}/scorecards`, `POST /runs/{id}/chat`, `POST /runs/{id}/regression`,
`GET /tools`, `GET /health`. Document paths must lie inside the shared storage root.

## Example

```bash
curl -s -X POST localhost:8000/api/agents/create -H 'content-type: application/json' \
  -d '{"brief":"An assistant that answers travel-policy questions for employees."}'
curl -s -X POST localhost:8000/api/agents/<id>/upload-documents -F files=@travel_policy.pdf
curl -s -X POST localhost:8000/api/agents/<id>/start -H 'content-type: application/json' -d '{"unattended":true}'
curl -s localhost:8000/api/agents/<id>/status
curl -s -X POST localhost:8000/api/agents/<id>/chat -H 'content-type: application/json' -d '{"message":"What is the daily meal allowance abroad?"}'
```
