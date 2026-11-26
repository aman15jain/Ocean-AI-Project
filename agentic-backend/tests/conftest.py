import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DEMOS = ROOT.parent / "demos"


@pytest.fixture()
def isolated_storage(tmp_path, monkeypatch):
    """Point every storage path at a temp folder so tests never touch real runs."""
    from config import settings

    monkeypatch.setattr(settings, "storage_root", tmp_path / "storage")
    monkeypatch.setattr(settings, "llm_cache", False)
    monkeypatch.setattr(settings, "vector_backend", "numpy")
    return tmp_path / "storage"
