"""The ONLY bridge between the backend and the agentic backend (internal HTTP API).

Errors from the agentic service are translated into safe HTTP errors; internal
details (stack traces, paths) are never forwarded to the browser.
"""
from __future__ import annotations

import logging

import httpx
from fastapi import HTTPException

from app.core.config import settings

log = logging.getLogger("forgeai.agentic_client")


class AgenticClient:
    def __init__(self, base_url: str | None = None, token: str | None = None):
        self.base = (base_url or settings.agentic_url).rstrip("/")
        headers = {"X-Internal-Token": token or settings.agentic_token} if (token or settings.agentic_token) else {}
        self._http = httpx.Client(base_url=self.base, headers=headers, timeout=settings.agentic_timeout_s)

    def _req(self, method: str, path: str, **kw):
        try:
            r = self._http.request(method, path, **kw)
        except httpx.HTTPError as e:
            log.warning("agentic service unreachable: %s", e)
            raise HTTPException(503, "Agentic service is unavailable. Start it with: uvicorn service:app --port 8001 (in agentic-backend/).")
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", "agentic service error")
            except ValueError:
                detail = "agentic service error"
            if r.status_code >= 500:
                log.error("agentic %s %s -> %s %s", method, path, r.status_code, detail)
                raise HTTPException(502, "The agentic service failed to process the request.")
            raise HTTPException(r.status_code, detail if isinstance(detail, str) else "invalid request")
        return r.json()

    # ---- health / registry
    def health(self) -> dict:
        return self._req("GET", "/health")

    def tools(self) -> list:
        return self._req("GET", "/tools")

    # ---- runs
    def start_run(self, run_id: str, brief: str, document_paths: list[str], unattended: bool) -> dict:
        return self._req("POST", "/runs", json={"run_id": run_id, "brief": brief, "document_paths": document_paths, "unattended": unattended})

    def list_runs(self) -> list:
        return self._req("GET", "/runs")

    def get_run(self, run_id: str) -> dict:
        return self._req("GET", f"/runs/{run_id}")

    def answers(self, run_id: str, answers: dict) -> dict:
        return self._req("POST", f"/runs/{run_id}/answers", json={"answers": answers})

    def approve(self, run_id: str, requirements: dict | None) -> dict:
        return self._req("POST", f"/runs/{run_id}/approve", json={"requirements": requirements})

    def resume(self, run_id: str) -> dict:
        return self._req("POST", f"/runs/{run_id}/resume")

    def artifact(self, run_id: str, name: str):
        return self._req("GET", f"/runs/{run_id}/artifacts/{name}")

    def artifact_or_none(self, run_id: str, name: str):
        try:
            return self.artifact(run_id, name)
        except HTTPException as e:
            if e.status_code == 404:
                return None
            raise

    def artifacts_index(self, run_id: str) -> dict:
        return self._req("GET", f"/runs/{run_id}/artifacts")

    def scorecards(self, run_id: str) -> list:
        return self._req("GET", f"/runs/{run_id}/scorecards")

    def chat(self, run_id: str, message: str, history: list[dict]) -> dict:
        return self._req("POST", f"/runs/{run_id}/chat", json={"message": message, "history": history})


_client: AgenticClient | None = None


def get_agentic() -> AgenticClient:
    global _client
    if _client is None:
        _client = AgenticClient()
    return _client
