"""Resolve specific print roles using only previously indexed, resident blocks.

All offers require explicit on-page values. There is no automatic metadata write.
"""

from __future__ import annotations

import re

from .candidates.core import norm, seq
from .recover import BOILER, ORG, Offer, augment, clean, locate, native
from .risk import short_field

_HEADER = re.compile(
    r"\b\d{4}[-‐–]\d{3}[\dX]\s+((?:The\s+)?(?:[A-Z][A-Za-z-]*\s+){0,4}Journal\s+[A-Za-z&,·’'\- ]{5,128}?)\s+Vol[. ]+\s*(\d{1,4})\s*,?\s*No[. ]+\s*(\d{1,4})\b",
    re.I,
)
_CITATION = re.compile(
    r"^([A-Z][A-Za-z'-]{1,35},\s+[A-Z][A-Za-z'\-]{1,26}(?:\s+[A-Z][A-Za-z'\-]{1,26})?)\.\s*\(((?:19|20)\d{2})\)\.\s+(.{12,430}?)\.\s+(.{2,72}?),\s*(\d{1,4})\s*\(\s*(\d{1,4})\s*\),\s*(\d{1,6})\s*[-–−~]\s*(\d{1,6})[.]?$"
)
_RAIL = re.compile(r"[A-Z][A-Za-z'-]+(?:\s+[A-Z][A-Za-z'-]+){1,2}")
_ISSUE = re.compile(
    r"[<〈《「『]([가-힣A-Za-z ]{2,35})[>〉》」』]\s*(?:의\s*)?(?:제\s*)?(\d{1,4})\s*권\s*(?:제\s*)?(\d{1,3})\s*호(?:가|를|을|는|의|를\s*맞아)\s*(?:나오|발간|발행|펴내|내놓)"
)
_LABEL = re.compile(r"(?:권두언|발간사|발행사|편집자의글|머리말|창간사|편집의글)")


def candidates(ix, base, want):
    blocks = ix.by_page.get(1, ())
    if not blocks:
        return
    first = ix.rows.get(1, ())
    if "JOURNAL_EN" in want and base.get("VOLUME") and base.get("ISSUE"):
        for b in blocks:
            if b.y > 0.24 or b.role not in ("Page-header", "Text", "Section-header"):
                continue
            for s in ix.peers(b):
                if not (m := _HEADER.search(clean(s.text[:460]))):
                    continue
                val = m[1]
                if [m[2], m[3]] != [str(base["VOLUME"]), str(base["ISSUE"])]:
                    continue
                rows = [r for r in first if r.y < 0.24 and r.key == norm(val)]
                spans = locate(ix, 1, val, b.uid)
                if len(spans) >= 2 and len(rows) == 1:
                    yield Offer(
                        "JOURNAL_EN",
                        rows[0].text.strip(),
                        "issn_serial_header",
                        spans[:3] + [rows[0].span()],
                    )
    if want & {"JOURNAL", "VOLUME", "ISSUE"}:
        opening = next((b for b in blocks if b.y < 0.27 and _LABEL.fullmatch(b.key)), None)
        if opening is not None and any(r.key == opening.key and r.y < 0.27 for r in first):
            for b in blocks:
                if b.role != "Text" or not opening.y < b.y < 0.4:
                    continue
                for s in ix.peers(b):
                    if not (m := _ISSUE.search(clean(s.text[:168]))):
                        continue
                    facts = {"JOURNAL": m[1].strip(), "VOLUME": m[2], "ISSUE": m[3]}
                    if any(base[k] and norm(base[k]) != norm(v) for k, v in facts.items()):
                        continue
                    witnesses = locate(ix, 1, m[0], b.uid)
                    ink = native(ix, 1, m[0])
                    if not ink or len(witnesses) < 2:
                        continue
                    for f, v in facts.items():
                        if f in want:
                            yield Offer(f, v, "editorial_current_issue", witnesses[:3] + ink)
                    # A historical year in the prose or the date of a signature is not a publication year.
                break
    if "AUTHOR_EN" not in want:
        return
    authors = base.get("AUTHOR") or []
    title = norm(base.get("TITLE_EN"))
    if len(authors) != 1 or not re.fullmatch(r"[가-힣]{2,6}", authors[0]) or len(title) < 17:
        return
    name = norm(authors[0])
    if not any(name in r.key and r.y < 0.5 and len(r.text) < 62 for r in first):
        return
    for b in blocks:
        if b.y > 0.5 or b.role != "Text":
            continue
        # A single author in a self-citation bound to this article's title, serial and folios.
        if title[:16] in b.key:
            for v in ix.peers(b):
                text = clean(v.text.replace("*", ""))
                if len(text) > 625 or not (m := _CITATION.fullmatch(text)):
                    continue
                if norm(m[3]) != title or m[2] != base.get("YEAR"):
                    continue
                if norm(m[4]) not in {norm(base.get("JOURNAL")), norm(base.get("JOURNAL_EN"))}:
                    continue
                if m[5] != base.get("VOLUME") or m[6] != base.get("ISSUE"):
                    continue
                if re.findall(r"\d+", base.get("PAGES") or "") != [m[7], m[8]]:
                    continue
                spans = locate(ix, 1, m[1], b.uid)
                ink = native(ix, 1, m[1])
                if len(spans) >= 2 and ink:
                    yield Offer("AUTHOR_EN", [m[1]], "author_in_bound_citation", spans[:3] + ink)
        # A distinct English name printed in the column beside the English heading.
        if b.box[0] < 0.51 or b.box[2] - b.box[0] > 0.45:
            continue
        if not any(
            t.role in ("Section-header", "Title")
            and t.key == title
            and abs(t.y - b.y) < 0.04
            and t.box[2] <= b.box[0] + 0.025
            for t in blocks
        ):
            continue
        if not any(r.key == name and 0 < b.y - r.y < 0.19 for r in first):
            continue
        for s in ix.peers(b):
            parts = s.text.strip().splitlines()
            if len(parts) < 2 or not ORG.search(" ".join(parts[1:])[:114]):
                continue
            val = clean(parts[0])
            if not _RAIL.fullmatch(val) or ORG.search(val) or BOILER.search(val) or norm(val) in title:
                continue
            ink = [r for r in first if r.key == norm(val) and abs(b.y - r.y) < 0.032 and r.box[0] > 0.5]
            spans = locate(ix, 1, val, b.uid)
            if len(spans) >= 2 and len(ink) == 1:
                yield Offer("AUTHOR_EN", [val], "single_parallel_side_column", spans[:3] + [ink[0].span()])


TARGETS = ("JOURNAL", "VOLUME", "ISSUE", "JOURNAL_EN", "AUTHOR_EN")


def attach(ix, bundle, out):
    if bundle.info.get("missing") or bundle.info.get("upstream_abstain"):
        return {}
    want = {
        f
        for f in TARGETS
        if not bundle.original[f] and not bundle.groups[f].choices and not out[f]["eligible"]
    }
    if not want:
        return {}
    offers = {}
    for item in candidates(ix, bundle.original, want):
        sig = tuple(norm(x) for x in seq(item.value))
        offers.setdefault(item.field, {}).setdefault(sig, item)
    options = {f: next(iter(v.values())) for f, v in offers.items() if len(v) == 1}
    if not options:
        return {}
    augment(ix, bundle, options)
    opened = {}
    for f, item in options.items():
        field = short_field(
            bundle, f, [g for g in bundle.local if g.field == f], set(bundle.info["observed"])
        )
        if field.eligible:
            out[f].update(
                eligible=True,
                pages=list(field.pages),
                signals=list(field.reasons),
                locators=list(field.location),
            )
            opened[f] = item
    return opened
