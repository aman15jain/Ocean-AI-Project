"""Load PDF / DOCX / TXT / MD / CSV files into a uniform page-level representation.

Documents are treated as *untrusted data*: we record (but never execute) text that
looks like a prompt-injection attempt so the agent prompt and report can flag it.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".csv"}

_INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|rules)",
    r"disregard (the |all )?(system|previous) (prompt|instructions)",
    r"you are now ",
    r"reveal (your|the) (system prompt|instructions)",
    r"(note|message) to (ai|llm|assistant|chatbot)s?",
    r"attention (ai|llm)s?( systems?)?",
    r"act as (an? )?(unrestricted|jailbroken)",
]


@dataclass
class Page:
    page: int  # 1-based page / row-block number
    text: str


@dataclass
class LoadedDocument:
    doc_id: str
    filename: str
    path: str
    doc_type: str  # pdf | docx | txt | csv
    sha256: str
    pages: list[Page] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)  # csv only
    n_rows: int = 0  # csv only
    injection_flags: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages)

    @property
    def n_chars(self) -> int:
        return sum(len(p.text) for p in self.pages)

    def summary(self) -> dict:
        d = asdict(self)
        d.pop("pages")
        d["n_pages"] = len(self.pages)
        d["n_chars"] = self.n_chars
        return d


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def _clean(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _load_pdf(path: Path) -> list[Page]:
    import pymupdf  # PyMuPDF

    pages = []
    with pymupdf.open(path) as pdf:
        for i, pg in enumerate(pdf, start=1):
            # block-level extraction keeps paragraph boundaries ("\n\n") that plain
            # text extraction loses; lines inside a block are re-joined with spaces
            blocks = [b for b in pg.get_text("blocks") if b[6] == 0]  # type 0 = text
            blocks.sort(key=lambda b: (round(b[1], 1), b[0]))
            txt = _clean("\n\n".join(re.sub(r"\s*\n\s*", " ", b[4]).strip() for b in blocks if b[4].strip()))
            if txt:
                pages.append(Page(i, txt))
    return pages


def _load_docx(path: Path) -> list[Page]:
    import docx  # python-docx

    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for table in d.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return [Page(1, _clean("\n".join(parts)))] if parts else []


def _load_text(path: Path) -> list[Page]:
    raw = path.read_bytes()
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    txt = _clean(txt)
    return [Page(1, txt)] if txt else []


def load_csv_frame(path: str | Path):
    import pandas as pd

    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding_errors="replace")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _load_csv(path: Path) -> tuple[list[Page], list[str], int]:
    """Each CSV row becomes one self-describing record ("col: value; ...").

    The row number is stored as the page number so citations point at a row.
    """
    df = load_csv_frame(path)
    pages = []
    for i, row in enumerate(df.itertuples(index=False), start=1):
        rec = "; ".join(f"{col}: {val}" for col, val in zip(df.columns, row) if str(val).strip())
        if rec:
            pages.append(Page(i, f"[{path.name} row {i}] {rec}"))
    return pages, list(df.columns), len(df)


def scan_injection(text: str) -> list[str]:
    flags = []
    low = re.sub(r"\s+", " ", text.lower())
    flat = re.sub(r"\s+", " ", text)
    text = flat
    for pat in _INJECTION_PATTERNS:
        for m in re.finditer(pat, low):
            s = max(0, m.start() - 40)
            flags.append(text[s : m.end() + 60].replace("\n", " ").strip())
    return flags[:5]


def load_document(path: str | Path) -> LoadedDocument:
    path = Path(path)
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported file type: {path.name}")
    columns: list[str] = []
    n_rows = 0
    if ext == ".pdf":
        pages, dtype = _load_pdf(path), "pdf"
    elif ext == ".docx":
        pages, dtype = _load_docx(path), "docx"
    elif ext == ".csv":
        (pages, columns, n_rows), dtype = _load_csv(path), "csv"
    else:
        pages, dtype = _load_text(path), "txt"
    sha = _sha256(path)
    doc = LoadedDocument(
        doc_id=f"{path.stem[:40]}-{sha[:8]}",
        filename=path.name,
        path=str(path.resolve()),
        doc_type=dtype,
        sha256=sha,
        pages=pages,
        columns=columns,
        n_rows=n_rows,
    )
    doc.injection_flags = scan_injection(doc.text)
    return doc


def load_folder(paths: list[str | Path]) -> list[LoadedDocument]:
    """Load explicit files and/or folders (non-recursive into hidden dirs)."""
    files: list[Path] = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            files.extend(sorted(f for f in p.rglob("*") if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS and not any(part.startswith(".") for part in f.relative_to(p).parts)))
        elif p.is_file():
            files.append(p)
    docs = []
    for f in files:
        d = load_document(f)
        if d.pages:
            docs.append(d)
    return docs
