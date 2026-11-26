"""Deterministic text matching used to keep LLM stages honest.

Used by: groundability (verify evidence quotes), eval generation (verify expected facts
exist in their source passage), judge (fact recall, number grounding, span verification)
and the optimizer (detect rules that leak test answers).
"""
from __future__ import annotations

import re
import unicodedata

_WORDNUM = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
}
_STOP = set(
    "a an the of to in on for and or is are was were be been by with as at from that this these those it its "
    "per any all can may must will shall should would do does what which who how when where your you their "
    "they he she his her our we i not no if then than there".split()
)
_NUM_RE = re.compile(r"(?<![a-z0-9])\d+(?:[.,]\d+)*(?![a-z0-9]*\d)")


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[‐-―]", "-", s)
    s = re.sub(r"[^\w.%$€£₹/\-\s]", " ", s)
    s = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", s)  # keep decimal points only
    return re.sub(r"\s+", " ", s).strip()


def _stem(t: str) -> str:
    for suf in ("ies", "es", "s"):
        if len(t) > 4 and t.endswith(suf):
            return t[: -len(suf)] + ("y" if suf == "ies" else "")
    return t


def tokens(s: str) -> list[str]:
    out = []
    for t in normalize(s).split():
        t = t.strip("-/")
        if not t or t in _STOP:
            continue
        if t in _WORDNUM:
            t = str(_WORDNUM[t])
        out.append(_stem(t))
    return out


def numbers(s: str) -> set[float]:
    """All numeric values in `s`, with thousand separators handled and word numbers mapped."""
    vals: set[float] = set()
    text = (s or "").lower()
    for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", text):
        raw = m.group(0).rstrip(",")
        if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", raw):
            raw = raw.replace(",", "")
        else:
            raw = raw.replace(",", ".") if raw.count(",") == 1 and "." not in raw and len(raw.split(",")[1]) != 3 else raw.replace(",", "")
        try:
            vals.add(round(float(raw), 4))
        except ValueError:
            pass
    for w in re.findall(r"[a-z]+", text):
        if w in _WORDNUM:
            vals.add(float(_WORDNUM[w]))
    # scaled shorthand: "50k", "1.2m", "5 thousand", "2 million" (users write these; documents/answers spell them out)
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(k|thousand|m|mn|million)\b", text):
        mult = 1_000 if m.group(2) in ("k", "thousand") else 1_000_000
        vals.add(round(float(m.group(1)) * mult, 4))
    return vals


def longest_shared_run(a: str, b: str) -> int:
    """Length (in content tokens) of the longest contiguous token run shared by a and b."""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0
    best = 0
    prev = [0] * (len(tb) + 1)
    for x in ta:
        cur = [0] * (len(tb) + 1)
        for j, y in enumerate(tb, 1):
            if x == y:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


def contains_normalized(needle: str, haystack: str) -> bool:
    n = normalize(needle)
    return bool(n) and n in normalize(haystack)


def fact_score(fact: str, text: str) -> float:
    """How well `text` states `fact` (0..1).

    * every number in the fact must appear in the text, otherwise 0;
    * then token recall of the fact's content words (stemmed) in the text.
    """
    if not fact or not text:
        return 0.0
    if contains_normalized(fact, text):
        return 1.0
    fnums = numbers(fact)
    if fnums and not fnums.issubset(numbers(text)):
        return 0.0
    ft = set(tokens(fact))
    if not ft:
        return 1.0 if fnums else 0.0
    tt = set(tokens(text))
    return len(ft & tt) / len(ft)


def quote_found(quote: str, text: str, threshold: float = 0.8) -> bool:
    """Is `quote` (approximately) a verbatim excerpt of `text`?"""
    if not quote or len(quote.strip()) < 4:
        return False
    if contains_normalized(quote, text):
        return True
    qt = tokens(quote)
    if not qt:
        return False
    tt = tokens(text)
    # sliding-window recall keeps it close to "contiguous", not bag-of-words over a long text
    win = max(len(qt) + 6, int(len(qt) * 1.6))
    qset = set(qt)
    best = 0.0
    for i in range(0, max(1, len(tt) - win + 1), max(1, win // 4)):
        window = set(tt[i : i + win])
        best = max(best, len(qset & window) / len(qset))
        if best >= threshold:
            return True
    if fact_score(quote, text) >= 0.95 and len(qt) <= 8:
        return True
    return best >= threshold


def ungrounded_numbers(answer: str, *sources: str) -> set[float]:
    """Numbers stated in `answer` that appear in none of the sources (hallucination signal).

    Small integers (<=3) are ignored because they appear in list markers and prose."""
    allowed: set[float] = set()
    for s in sources:
        allowed |= numbers(s or "")
    return {n for n in numbers(answer) if n not in allowed and not (n.is_integer() and 0 <= n <= 3)}
