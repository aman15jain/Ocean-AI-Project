"""Backend settings (environment driven). No LLM configuration lives here: the
backend never talks to a model, only to the agentic service."""
from __future__ import annotations

import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent
if load_dotenv:
    load_dotenv(BACKEND_ROOT / ".env")
    load_dotenv(PROJECT_ROOT / ".env")


class Settings:
    app_name = "ForgeAI API"
    database_url: str = os.getenv("DATABASE_URL", f"sqlite:///{(BACKEND_ROOT / 'forgeai.db').as_posix()}")
    agentic_url: str = os.getenv("AGENTIC_URL", "http://127.0.0.1:8001").rstrip("/")
    agentic_token: str = os.getenv("AGENTIC_INTERNAL_TOKEN", "")
    agentic_timeout_s: float = float(os.getenv("AGENTIC_TIMEOUT_S", "120"))
    storage_root: Path = Path(os.getenv("FORGE_STORAGE", str(PROJECT_ROOT / "storage"))).resolve()
    max_upload_mb: int = int(os.getenv("MAX_UPLOAD_MB", "20"))
    max_files_per_agent: int = int(os.getenv("MAX_FILES_PER_AGENT", "20"))
    cors_origins: list[str] = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]
    # Optional API keys (comma separated). Empty = open local mode.
    api_keys: set[str] = {k.strip() for k in os.getenv("API_KEYS", "").split(",") if k.strip()}
    sync_interval_s: float = float(os.getenv("SYNC_INTERVAL_S", "4"))

    @property
    def uploads_dir(self) -> Path:
        return self.storage_root / "uploads"


settings = Settings()
