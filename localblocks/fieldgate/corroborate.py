"""Suppress weak language and punctuation cues when a regular publication would also trigger them."""

from __future__ import annotations

import re

from .boundary import _ADJACENT, _NUMBER_BREAK
from .candidates.core import norm

_PERSON = r"[가-힣](?:\s*[가-힣]){1,4}"
_UNIT = re.compile(r"대학|학과|학교|연구(?:소|원|위원|실)|교수|강사|센터|학회|박사")
_MARKS = r"[\s†‡*⁰¹²³⁴⁵⁶⁷⁸⁹\d]*"
_CREDITS = re.compile(rf"^\s*(?:{_PERSON}{_MARKS}[,·ㆍ/，•‧&]\s*)+{_PERSON}{_MARKS}$")
_NAMED = re.compile(rf"^\s*{_PERSON}{_MARKS}[（(]([^()\n]{{2,68}})[)）]")
_AFTER = re.compile(r"\d{1,3}(?!\d)")
_ROMAN = re.compile(r"[A-Za-z]{2,}")


def _byline(ix, v):
    """Accept a new credit page only for the article title followed by a byline with affiliation evidence."""
    title = norm(v["TITLE"])
    names = [norm(a) for a in v["AUTHOR"]]
    if len(title) < 7:
        return None
    for p in (1, 2):
        blocks = ix.by_page.get(p, ())
        for j, b in enumerate(blocks):
            if b.y > 0.48 or b.role in ("Page-header", "Page-number", "Page-footer"):
                continue
            if title not in b.key or len(b.key) > 2 * len(title) + 18:
                continue
            near = []
            for r in blocks[j + 1 : j + 5]:
                if not -0.035 < r.y - b.y < 0.24 or r.role in ("Page-header", "Page-footer"):
                    continue
                text = r.text.strip()
                if not text:
                    continue
                if re.match(r"^\W{0,6}(?:초록|요\s*약|국문초록|abstract)\b", text, re.I):
                    break
                near.append(text[:150])
            joined = norm(" ".join(near))
            if any(a and a in joined for a in names):
                # A bilingual frontispiece can precede a distinct native byline on the next page.
                continue
            for text in near:
                if (m := _NAMED.match(text)) and _UNIT.search(m[1]):
                    return p
                lines = text.splitlines()
                if _CREDITS.fullmatch(lines[0]) and _UNIT.search(" ".join(near)):
                    return p
                # A name on its own line followed immediately by a short institutional line.
                if (
                    len(lines) >= 2
                    and re.fullmatch(_PERSON + _MARKS, lines[0])
                    and len(lines[1]) <= 60
                    and _UNIT.search(lines[1])
                    and not _UNIT.search(lines[0])
                ):
                    return p
    return None


def confirm(b, ix, cues):
    output = {}
    for f, (reason, pages) in cues.items():
        current = b.original[f]
        if reason == "opposite_byline":
            p = _byline(ix, b.original)
            if p is None:
                continue
            if p not in pages:
                pages = [p] + pages[:1]
        elif reason == "author_as_title":
            # A literal match in the title is harmless when all names are supported in a separate byline.
            if b.page_signals[f].get("ox_byline_full", 0) >= 2 and b.page_signals[f].get(
                "ox_byline_native"
            ):
                continue
        elif reason == "split_number":
            if not any(_NUMBER_BREAK.search(x) and _AFTER.match(y) for x, y in zip(current, current[1:])):
                continue
        elif reason == "unsplit_list":
            if not any(
                x.count(":") >= 2
                or x.count("：") >= 2
                or (f == "KEYWORD_EN" and _ROMAN.search(x) and _ADJACENT.search(x))
                for x in current
            ):
                continue
        output[f] = (reason, pages)
    return output
