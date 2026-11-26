"""Secure upload handling: extension + magic-byte validation, size limits, sanitised
file names, and storage strictly inside storage/uploads/<agent_id>/."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path

from fastapi import HTTPException, UploadFile

from app.core.config import settings

ALLOWED = {".pdf": "pdf", ".docx": "docx", ".txt": "txt", ".md": "txt", ".csv": "csv"}


def safe_filename(name: str) -> str:
    name = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    name = name.replace("\\", "/").split("/")[-1]  # drop any directory component
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    stem = stem[:80] or "document"
    return f"{stem}.{ext.lower()}" if ext else stem


def agent_upload_dir(agent_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_\-]{2,95}", agent_id):
        raise HTTPException(400, "invalid agent id")
    root = settings.uploads_dir.resolve()
    d = (root / agent_id).resolve()
    if root not in d.parents:
        raise HTTPException(400, "invalid path")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _check_magic(ext: str, head: bytes, data: bytes) -> None:
    if ext == ".pdf" and not head.startswith(b"%PDF"):
        raise HTTPException(415, "file content is not a PDF")
    if ext == ".docx" and not head.startswith(b"PK"):
        raise HTTPException(415, "file content is not a DOCX (zip) document")
    if ext in (".txt", ".md", ".csv"):
        if b"\x00" in data[:4096]:
            raise HTTPException(415, "text file contains binary data")
        try:
            data[:65536].decode("utf-8")
        except UnicodeDecodeError:
            try:
                data[:65536].decode("latin-1")
            except UnicodeDecodeError:
                raise HTTPException(415, "text file encoding not supported")


async def save_upload(agent_id: str, upload: UploadFile) -> dict:
    name = safe_filename(upload.filename or "")
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(415, f"unsupported file type '{ext or 'none'}'. Allowed: {', '.join(sorted(ALLOWED))}")
    limit = settings.max_upload_mb * 1024 * 1024
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"{name} exceeds the {settings.max_upload_mb} MB limit")
    if not data:
        raise HTTPException(400, f"{name} is empty")
    _check_magic(ext, data[:8], data)
    target_dir = agent_upload_dir(agent_id)
    dest = target_dir / name
    i = 1
    while dest.exists():
        dest = target_dir / f"{Path(name).stem}_{i}{ext}"
        i += 1
    dest.write_bytes(data)
    return {"filename": dest.name, "stored_path": str(dest), "size_bytes": len(data), "doc_type": ALLOWED[ext], "sha256": hashlib.sha256(data).hexdigest()}
