"""Reconcile overlapping readings of the same printed institution, after byline linking."""

from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher
from itertools import combinations

from .affiliations import fold
from .readings import members


def _overlap(a, b):
    if a.get("page") != b.get("page") or not a.get("box") or not b.get("box"):
        return False
    x, y, end, bottom = a["box"]
    u, v, right, last = b["box"]
    w, h = min(end - x, right - u), min(bottom - y, last - v)
    return (
        w > 0
        and h > 0
        and min(end, right) - max(x, u) >= 0.62 * w
        and min(bottom, last) - max(y, v) >= 0.58 * h
    )


def _sources(a, entry):
    p = entry["page"]
    data = a.ocr(p)
    if not data.get("w") or not data.get("h"):
        return {}
    xp, yp = data["w"] / a.pages[p - 1]["w"], data["h"] / a.pages[p - 1]["h"]
    x, y, right, end = entry["box"]
    grouped = defaultdict(list)
    for channel, r, _, _ in members(a, p):
        if r.end * xp > x and r.x * xp < right and r.y * yp < end and r.bottom * yp > y:
            grouped[channel].append(r.text)
    for r in a.rows(p):
        if r.end * xp > x and r.x * xp < right and r.y * yp < end and r.bottom * yp > y:
            grouped["pdf"].append(r.text)
    return {k: fold(" ".join(v)) for k, v in grouped.items()}


def _choose(a, left, right):
    codes = {str(row.get("marker") or "") for row in (left, right)}
    if len(codes) > 1 and any(q.isdigit() for q in codes) and codes != {"1", "I"}:
        return
    x, y = left["text"], right["text"]
    # Some OCR engines shift a side column. Only permit non-overlapping
    # coordinates for an otherwise identical long name and a broken unit code.
    if not _overlap(left, right):
        if left["page"] != right["page"] or len(x) < 55 or not re.search(r"\d-£\d", x + y):
            return
        if fold(x.replace("£", "E")) != fold(y.replace("£", "E")):
            return
    u, v = fold(x), fold(y)
    if min(len(u), len(v)) < 22 or abs(len(u) - len(v)) > 2 or u == v:
        return
    if SequenceMatcher(None, u, v, autojunk=False).ratio() < 0.94:
        return
    if (mx := re.search(r"\b[A-Z]{2,8}$", x)) and (my := re.search(r"\b[A-Z]{2,8}$", y)) and mx[0] != my[0]:
        return
    if re.findall(r"\d", x) != re.findall(r"\d", y) and not re.search(
        r"\d/\d|\d(?=[a-zA-Z]{3})", x + " " + y
    ):
        return
    first = {c for c, s in _sources(a, left).items() if u in s}
    second = {c for c, s in _sources(a, right).items() if v in s}
    if len(first) < len(second):
        first, second = second, first
        x, y = y, x
    if len(second) > 1 or len(first) < 3:
        return
    return y, x, sorted(first)


def apply(a, meta):
    proof = a.evidence.get("affiliations") or {}
    notes = proof.get("notes") or []
    values = meta.get("affiliations") or []
    if not 2 <= len(values) <= 60:
        return
    candidates = defaultdict(dict)
    for l, r in combinations(notes, 2):
        if l["text"] == r["text"] or l["text"] not in values or r["text"] not in values:
            continue
        if choice := _choose(a, l, r):
            variant, confirmed, sources = choice
            candidates[variant][confirmed] = sources
    fixes = {
        k: next(iter(group))
        for k, group in candidates.items()
        if len(group) == 1 and next(iter(group)) not in candidates
    }
    if not fixes:
        return
    meta["affiliations"] = list(dict.fromkeys(fixes.get(x, x) for x in values))
    for person in meta.get("authors") or []:
        if person.get("affiliation") in fixes:
            person["affiliation"] = fixes[person["affiliation"]]
    for note in notes:
        if note["text"] in fixes:
            old = note["text"]
            note.update(text=fixes[old], before=old, readings=candidates[old][fixes[old]])
    a.changes["affiliations"] = a.language + "_verified_unit_spelling"
    proof["spelling"] = fixes
