"""ForgeAI public API.

    uvicorn app.main:app --reload --port 8000     (from the backend/ folder)

Responsibilities: validation, uploads, persistence, run tracking, and proxying to the
agentic service. Agent reasoning, prompts and LLM calls live in agentic-backend/.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.api.routes import router
from app.core.config import settings
from app.database.session import SessionLocal, init_db
from app.models import Agent
from app.services.agentic_client import get_agentic
from app.services.sync_service import import_runs, sync_agent

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("forgeai")


async def _background_sync():
    """Persist progress of active runs even when no browser is polling."""
    while True:
        await asyncio.sleep(settings.sync_interval_s)
        try:
            await asyncio.to_thread(_sync_active)
        except Exception as e:  # pragma: no cover - keep the loop alive
            log.debug("background sync skipped: %s", e)


def _sync_active():
    with SessionLocal() as db:
        client = get_agentic()
        for a in db.scalars(select(Agent).where(Agent.status.in_(["running", "awaiting_answers", "awaiting_approval"]))).all():
            try:
                sync_agent(db, a, client)
            except Exception:
                continue


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    init_db()
    try:
        with SessionLocal() as db:
            n = await asyncio.to_thread(import_runs, db, get_agentic())
            if n:
                log.info("imported %d existing factory run(s)", n)
    except Exception:
        log.warning("agentic service not reachable at startup; runs will sync later")
    task = asyncio.create_task(_background_sync())
    yield
    task.cancel()


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan, description="Public API of ForgeAI - the agent that builds agents.")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(router)


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    errs = [{"field": ".".join(str(p) for p in e.get("loc", [])[1:]), "message": e.get("msg")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": "invalid request", "errors": errs})


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):
    log.exception("unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "internal server error"})


@app.get("/api/health", tags=["meta"])
def health():
    try:
        agentic = get_agentic().health()
    except Exception:
        agentic = {"status": "unreachable"}
    return {"status": "ok", "agentic": agentic}
