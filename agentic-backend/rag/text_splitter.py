"""Recursive character splitter with overlap, keeping document/page provenance."""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict

from .document_loader import LoadedDocument


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    filename: str
    page: int
    text: str

    def to_dict(self) -> dict:
        return asdict(self)


_SEPARATORS = ["\n\n", "\n", ". ", "; ", ", ", " "]


def _split_recursive(text: str, size: int, seps: list[str]) -> list[str]:
    if len(text) <= size:
        return [text]
    if not seps:
        return [text[i : i + size] for i in range(0, len(text), size)]
    sep, rest = seps[0], seps[1:]
    parts = text.split(sep)
    if len(parts) == 1:
        return _split_recursive(text, size, rest)
    out, buf = [], ""
    for part in parts:
        piece = part + (sep if sep.strip() else sep)
        if len(buf) + len(piece) <= size:
            buf += piece
            continue
        if buf:
            out.append(buf)
        if len(piece) > size:
            out.extend(_split_recursive(piece, size, rest))
            buf = ""
        else:
            buf = piece
    if buf:
        out.append(buf)
    return out


def _with_overlap(pieces: list[str], overlap: int) -> list[str]:
    if overlap <= 0 or len(pieces) < 2:
        return [p.strip() for p in pieces if p.strip()]
    out = []
    prev_tail = ""
    for p in pieces:
        merged = (prev_tail + p).strip()
        if merged:
            out.append(merged)
        tail = p[-overlap:]
        # start the overlap at a word boundary
        sp = tail.find(" ")
        prev_tail = tail[sp + 1 :] + " " if 0 <= sp < len(tail) - 1 else tail
    return out


def split_documents(docs: list[LoadedDocument], chunk_size: int, chunk_overlap: int) -> list[Chunk]:
    chunk_overlap = max(0, min(chunk_overlap, chunk_size // 2))
    chunks: list[Chunk] = []
    for doc in docs:
        n = 0
        if doc.doc_type == "csv":
            # one row = one chunk: rows are atomic records and must never be split
            for pg in doc.pages:
                chunks.append(Chunk(f"{doc.doc_id}#r{pg.page}", doc.doc_id, doc.filename, pg.page, pg.text))
            continue
        for pg in doc.pages:
            text = re.sub(r"[ \t]+", " ", pg.text)
            pieces = _with_overlap(_split_recursive(text, chunk_size, _SEPARATORS), chunk_overlap)
            for piece in pieces:
                if len(piece) < 20:
                    continue
                n += 1
                chunks.append(Chunk(f"{doc.doc_id}#c{n}", doc.doc_id, doc.filename, pg.page, piece))
    return chunks
