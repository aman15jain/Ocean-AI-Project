"""Render the synthesized demo sources (Markdown) into the PDFs the factory ingests.

    python demos/build_demo_docs.py

Sources live in demos/<demo>/source/, output goes to demos/<demo>/documents/.
CSV sources are copied as-is. The synthesis prompt used to write the sources is in
demos/SYNTHESIS_PROMPTS.md.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

ROOT = Path(__file__).resolve().parent
PAGE_W, PAGE_H, MARGIN = 595, 842, 56


def _blocks(md: str):
    for raw in md.split("\n\n"):
        raw = raw.strip()
        if not raw:
            continue
        if raw.startswith("# "):
            yield "h1", raw[2:].strip()
        elif raw.startswith("## "):
            yield "h2", raw[3:].strip()
        elif all(line.strip().startswith("- ") for line in raw.splitlines()):
            for line in raw.splitlines():
                yield "li", line.strip()[2:]
        else:
            yield "p", re.sub(r"\s+", " ", raw)


def render_pdf(md_path: Path, pdf_path: Path) -> None:
    doc = fitz.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    y = MARGIN
    styles = {"h1": (16, 10), "h2": (12.5, 6), "p": (10, 8), "li": (10, 3)}
    for kind, text in _blocks(md_path.read_text(encoding="utf-8")):
        size, gap = styles[kind]
        font = "hebo" if kind in ("h1", "h2") else "helv"
        indent = 14 if kind == "li" else 0
        body = ("- " if kind == "li" else "") + text
        width = PAGE_W - 2 * MARGIN - indent
        est_lines = max(1, int(fitz.get_text_length(body, fontname=font, fontsize=size) / width) + 1)
        height = est_lines * size * 1.45 + 4
        if y + height > PAGE_H - MARGIN:
            page = doc.new_page(width=PAGE_W, height=PAGE_H)
            y = MARGIN
        rect = fitz.Rect(MARGIN + indent, y, PAGE_W - MARGIN, y + height + size)
        page.insert_textbox(rect, body, fontsize=size, fontname=font, lineheight=1.35)
        y += height + gap
    doc.set_metadata({"title": md_path.stem.replace("_", " ").title(), "producer": "ForgeAI demo builder"})
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(pdf_path)
    doc.close()


def main():
    for demo in ("hr_assistant", "procurement_assistant"):
        src, out = ROOT / demo / "source", ROOT / demo / "documents"
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        for f in sorted(src.iterdir()):
            if f.suffix == ".md":
                render_pdf(f, out / f"{f.stem}.pdf")
            elif f.suffix == ".csv":
                shutil.copy2(f, out / f.name)
        print(demo, "->", sorted(p.name for p in out.iterdir()))


if __name__ == "__main__":
    main()
