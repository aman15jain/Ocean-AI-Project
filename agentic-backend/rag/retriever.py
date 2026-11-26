"""Knowledge base: chunk + embed + index, then dense / lexical (BM25) / hybrid search.

Index identity is a hash of (document hashes, chunk params, embedding model), so an
optimizer change to chunking transparently builds a new index while the old one is
kept for comparison. Dense search uses ChromaDB when available and falls back to an
exact numpy search otherwise (same results, no extra dependency at review time).
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from config import settings
from .document_loader import LoadedDocument
from .embeddings import embed
from .text_splitter import Chunk, split_documents

log = logging.getLogger("forge.retriever")

_TOKEN = re.compile(r"[a-z0-9]+(?:[.\-/][a-z0-9]+)*")
_STOP = set(
    "a an the of to in on for and or is are was were be been by with as at from that this these those it its "
    "what which who whom how when where why do does did can could should would will shall may might i we you "
    "they he she my our your their me us them not no yes if then than there here any all some".split()
)


def _stem(t: str) -> str:
    if t[0].isdigit() or len(t) <= 4:
        return t
    for suf, rep in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if t.endswith(suf) and len(t) - len(suf) >= 3:
            return t[: -len(suf)] + rep
    return t


def tokenize(text: str) -> list[str]:
    return [_stem(t) for t in _TOKEN.findall(text.lower().replace("_", " ")) if t not in _STOP]


@dataclass
class Hit:
    chunk: Chunk
    score: float  # fused ranking score
    relevance: float  # dense cosine similarity (0..1), used for thresholding
    rank: int

    def to_dict(self) -> dict:
        d = self.chunk.to_dict()
        d.update({"score": round(self.score, 4), "relevance": round(self.relevance, 4), "rank": self.rank})
        return d


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = docs
        self.N = len(docs)
        self.avgdl = sum(len(d) for d in docs) / max(1, self.N)
        df: Counter = Counter()
        for d in docs:
            df.update(set(d))
        self.idf = {t: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for t, n in df.items()}
        self.tf = [Counter(d) for d in docs]

    def scores(self, query: list[str]) -> np.ndarray:
        out = np.zeros(self.N, dtype=np.float32)
        for i, tf in enumerate(self.tf):
            dl = len(self.docs[i]) or 1
            s = 0.0
            for t in query:
                if t in tf:
                    f = tf[t]
                    s += self.idf.get(t, 0.0) * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            out[i] = s
        return out


def index_key(docs: list[LoadedDocument], chunk_size: int, chunk_overlap: int, embedding_model: str) -> str:
    h = hashlib.sha256()
    for d in sorted(docs, key=lambda d: d.sha256):
        h.update(d.sha256.encode())
    h.update(f"{chunk_size}|{chunk_overlap}|{embedding_model}".encode())
    return "kb_" + h.hexdigest()[:20]


class KnowledgeBase:
    def __init__(self, key: str, chunks: list[Chunk], vectors: np.ndarray, embedding_model: str):
        self.key = key
        self.chunks = chunks
        self.vectors = vectors
        self.embedding_model = embedding_model
        self.bm25 = BM25([tokenize(c.text) for c in chunks])
        self._chroma = None
        if settings.vector_backend == "chroma":
            self._chroma = _ChromaIndex.try_open(key, chunks, vectors)

    # ------------------------------------------------------------------
    @classmethod
    def build(cls, docs: list[LoadedDocument], chunk_size: int, chunk_overlap: int, embedding_model: str | None = None) -> "KnowledgeBase":
        embedding_model = embedding_model or settings.embedding_model
        key = index_key(docs, chunk_size, chunk_overlap, embedding_model)
        with _cache_lock:
            if key in _kb_cache:
                return _kb_cache[key]
        folder = settings.vector_dir / key
        chunks_path, vec_path = folder / "chunks.json", folder / "embeddings.npy"
        if chunks_path.exists() and vec_path.exists():
            chunks = [Chunk(**c) for c in json.loads(chunks_path.read_text(encoding="utf-8"))]
            vectors = np.load(vec_path)
        else:
            chunks = split_documents(docs, chunk_size, chunk_overlap)
            if not chunks:
                raise ValueError("Documents produced no text chunks (scanned PDFs without OCR?)")
            vectors = embed([c.text for c in chunks], embedding_model)
            folder.mkdir(parents=True, exist_ok=True)
            chunks_path.write_text(json.dumps([c.to_dict() for c in chunks], ensure_ascii=False), encoding="utf-8")
            np.save(vec_path, vectors)
            (folder / "meta.json").write_text(
                json.dumps({"chunk_size": chunk_size, "chunk_overlap": chunk_overlap, "embedding_model": embedding_model, "n_chunks": len(chunks), "documents": [d.filename for d in docs]}, indent=2),
                encoding="utf-8",
            )
        kb = cls(key, chunks, vectors, embedding_model)
        with _cache_lock:
            _kb_cache[key] = kb
        return kb

    # ------------------------------------------------------------------
    def _dense_rank(self, qvec: np.ndarray, depth: int) -> list[int]:
        if self._chroma is not None:
            try:
                return self._chroma.query(qvec, depth)
            except Exception as e:  # pragma: no cover - fall back silently but log
                log.warning("Chroma query failed (%s); using numpy search", e)
        sims = self.vectors @ qvec
        return list(np.argsort(-sims)[:depth])

    def search(
        self,
        query: str,
        top_k: int = 4,
        strategy: str = "dense",
        min_relevance: float = 0.0,
        extra_queries: list[str] | None = None,
        depth: int | None = None,
    ) -> list[Hit]:
        """Return up to `top_k` hits. strategy: dense | bm25 | hybrid (RRF)."""
        queries = [query] + [q for q in (extra_queries or []) if q and q.strip()]
        depth = depth or max(top_k * 4, 20)
        depth = min(depth, len(self.chunks))
        qvecs = embed(queries, self.embedding_model)
        dense_sim = (self.vectors @ qvecs.T).max(axis=1)  # best similarity over all query variants
        fused: dict[int, float] = {}
        rrf_k = 60
        for qi, q in enumerate(queries):
            rank_lists = []
            if strategy in ("dense", "hybrid"):
                rank_lists.append(self._dense_rank(qvecs[qi], depth))
            if strategy in ("bm25", "hybrid"):
                bm = self.bm25.scores(tokenize(q))
                # RRF ignores score magnitude, so near-zero lexical matches (a term that
                # occurs in every CSV row) would outrank real dense hits: keep only
                # lexical matches that are meaningfully strong.
                floor = max(0.5, 0.3 * float(bm.max())) if bm.size else 0.5
                order = [int(i) for i in np.argsort(-bm)[:depth] if bm[i] >= floor]
                rank_lists.append(order)
            for rl in rank_lists:
                for r, idx in enumerate(rl):
                    fused[int(idx)] = fused.get(int(idx), 0.0) + 1.0 / (rrf_k + r + 1)
        ordered = sorted(fused.items(), key=lambda kv: -kv[1])
        hits = []
        for idx, sc in ordered:
            rel = float(dense_sim[idx])
            if rel < min_relevance and strategy == "dense":
                continue
            hits.append(Hit(self.chunks[idx], sc, rel, len(hits) + 1))
            if len(hits) >= top_k:
                break
        return hits

    def chunks_for_doc(self, doc_id: str) -> list[Chunk]:
        return [c for c in self.chunks if c.doc_id == doc_id]


class _ChromaIndex:
    """Thin wrapper around a persistent Chroma collection (cosine space)."""

    def __init__(self, collection):
        self.col = collection

    @classmethod
    def try_open(cls, key: str, chunks: list[Chunk], vectors: np.ndarray):
        try:
            import chromadb

            client = _chroma_client()
            col = client.get_or_create_collection(name=key, metadata={"hnsw:space": "cosine"})
            if col.count() != len(chunks):
                if col.count():
                    client.delete_collection(key)
                    col = client.get_or_create_collection(name=key, metadata={"hnsw:space": "cosine"})
                for s in range(0, len(chunks), 500):
                    part = chunks[s : s + 500]
                    col.add(
                        ids=[str(s + i) for i in range(len(part))],
                        embeddings=vectors[s : s + len(part)].tolist(),
                        metadatas=[{"doc_id": c.doc_id, "page": c.page} for c in part],
                        documents=[c.text for c in part],
                    )
            return cls(col)
        except Exception as e:
            log.warning("ChromaDB unavailable (%s) - using numpy vector search", e)
            return None

    def query(self, qvec: np.ndarray, depth: int) -> list[int]:
        res = self.col.query(query_embeddings=[qvec.tolist()], n_results=depth)
        return [int(i) for i in res["ids"][0]]


_chroma_singleton = None
_kb_cache: dict[str, KnowledgeBase] = {}
_cache_lock = threading.Lock()


def _chroma_client():
    global _chroma_singleton
    if _chroma_singleton is None:
        import chromadb

        path = settings.vector_dir / "chroma"
        path.mkdir(parents=True, exist_ok=True)
        _chroma_singleton = chromadb.PersistentClient(path=str(path))
    return _chroma_singleton
