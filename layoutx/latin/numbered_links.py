"""Revisit printed bracketed citations after changes to a reference list."""

from __future__ import annotations

import re

from . import quotations as qt
from .affiliations import fold


def _printed_label(a, b, start, end, pages):
    # A collected block can contain a duplicate of the first paragraph of
    # the next page. Prefer markers explicitly present on this physical sheet.
    if b.page not in pages:
        pages[b.page] = fold(" ".join(r.text for r in a.rows(b.page)))
    label = fold(b.text[start:end])
    before = fold(b.text[:start])[-15:]
    after = fold(b.text[end:])[:15]
    if (len(before) >= 12 and before + label in pages[b.page]) or (
        len(after) >= 12 and label + after in pages[b.page]
    ):
        return True
    # Legacy fonts may encode a bracket or an accent as a different glyph.
    # Require the native sentence end at the same page and two agreeing scans.
    context = fold(b.text[:start])[-23:]
    if len(context) < 20 or len(after) > 0 or not b.uid:
        return False
    if context[:12] not in pages[b.page] and context[-13:] not in pages[b.page]:
        return False
    block = next((q for q in a.ocr(b.page).get("unified", []) if q.get("uid") == b.uid), {})
    tag = b.text[start:end]
    return (
        sum(
            any(tag in (r.get("text") or "") and context + label in fold(r["text"]) for r in group)
            for group in (block.get("members") or {}).values()
        )
        >= 2
    )


def _duplicate(s, by_number):
    """A copy of the bibliography in the previous OCR page is not a body marker."""
    text = s.get("sentence") or ""
    offset = s.get("offset") or ()
    if len(offset) != 2 or text[slice(*offset)] != s.get("citation_text"):
        return False
    for m in re.finditer(r"\[(\d{1,3})\]\s*", text):
        ref = by_number.get(int(m[1]))
        if not ref or ref["page"] not in (s["page"], s["page"] + 1) or m.start() > offset[0]:
            continue
        full = fold(ref["raw"])
        if not full.startswith(m[1]) or len(full) < 26:
            continue
        tail = fold(text[m.start() :])
        if len(tail) < 26 or not (full.startswith(tail) or tail.startswith(full)):
            continue
        if len(fold(text[m.start() : offset[1]])) <= len(full):
            return True
    return False


def reconcile(a, meta, body, first):
    evidence = a.evidence
    new = {
        v["num"]
        for key in ("printed_sequence", "printed_column_continuations")
        for v in evidence.get(key, {}).get("entries", [])
        if v.get("bibliographic", True)
    }
    if not new and "printed_column_corrections" not in evidence:
        return
    refs = meta.get("references") or []
    old = meta.get("citation_spans") or []
    index = {t["num"]: t for t in refs if t.get("style") == "bracketed" and isinstance(t.get("num"), int)}
    if not index:
        return
    page = min(x["page"] for x in index.values())
    removed = []
    remaining = []
    for s in old:
        if s["page"] >= page - 1 and _duplicate(s, index):
            removed.append(
                {
                    "uid": s.get("uid"),
                    "page": s["page"],
                    "label": s.get("citation_text"),
                    "quote": s["sentence"][:160],
                }
            )
        else:
            remaining.append(s)
    existing = {(s["page"], s.get("uid"), qt._citation_key(s.get("citation_text") or "")) for s in remaining}
    links = qt.Links(refs)
    inserted = []
    pages = {}
    suffix = qt._after_keywords(a, meta, body)
    excluded = qt._attribution_uids(a, meta, suffix)
    for block in body:
        if not new or not first <= block.page < page or "[" not in block.text:
            continue
        if block.kind not in ("Text", "Paragraph") or block.uid in excluded:
            continue
        b = suffix.get(block.uid, block)
        for i, j, kind, _, _ in qt._matches(b, links):
            tag = b.text[i:j]
            if kind != "numeric" or not tag.startswith("[") or not new.intersection(qt._numbers(tag)):
                continue
            if (b.page, b.uid, qt._citation_key(tag)) in existing or not _printed_label(a, b, i, j, pages):
                continue
            text, pos = qt._sentence(b.text, i, j)
            found = {
                "uid": b.uid,
                "page": b.page,
                "citation_text": tag,
                "sentence": text,
                "raw": text,
                "offset": pos,
                "kind": "numeric",
                "authors": [],
                "year": None,
            }
            links.relink(found)
            if found["confidence"] != "exact":
                continue
            if b.page == first:
                found = qt._without_notice(found, b, meta.get("authors") or [])
            inserted.append(found)
    if not inserted and not removed:
        return
    clean = qt._clean_spans(a, [*remaining, *inserted], body)
    keep = {id(v) for v in clean}
    # Supplement only; a pre-existing verified sentence always takes precedence.
    existing_ids = {id(v) for v in remaining}
    if not existing_ids <= keep:
        inserted = [
            s
            for s in inserted
            if not any(
                abs(r["page"] - s["page"]) <= 1
                and qt._citation_key(r.get("citation_text") or "") == qt._citation_key(s["citation_text"])
                for r in remaining
            )
        ]
        clean = qt._clean_spans(a, [*remaining, *inserted], body)
        if not existing_ids <= {id(v) for v in clean}:
            clean = remaining
    clean.sort(key=lambda q: q["page"])
    if clean == old:
        return
    meta["citation_spans"] = clean
    a.changes["citation_spans"] = a.language + "_printed_bracket_links"
    a.evidence["printed_bracket_links"] = {
        "rule": "body_numbers_after_recovery",
        "removed_list_markers": removed,
        "entries": [
            {"page": q["page"], "uid": q["uid"], "label": q["citation_text"], "quote": q["sentence"][:160]}
            for q in clean
            if id(q) not in existing_ids
        ],
    }
