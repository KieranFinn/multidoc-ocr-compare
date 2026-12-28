"""Distinguish endnote calls from numbered examples, century suffixes and event datelines."""

from __future__ import annotations

import re

from layoutx.ru.note_rows import _key


def _century(a, span):
    value = span.get("citation_text", "")
    if value != "6" or span.get("kind") != "numeric":
        return
    sentence = span.get("sentence") or ""
    left, right = span.get("offset") or (0, 0)
    match = re.search(r"(?i)\b([ivxlcdm]{1,7})\s*$", sentence[:left])
    if not match or sentence[left:right] != "6" or not re.match(r"\s+siècle\b", sentence[right:], re.I):
        return
    p = span["page"]
    roman = match[1]
    hits = [l for l in a.rows(p) if re.search(rf"\b{roman}e siècle\b", l.text, re.I)]
    if len(hits) != 1:
        return
    block = next((b for b in a.ocr(p).get("unified", []) if b["uid"] == span["uid"]), None)
    if not block:
        return
    sources = {
        s.get("ch")
        for s in block.get("readings") or []
        if s.get("ch") and re.search(rf"\b{roman}(?:<sup>e</sup>|e)\s+siècle\b", s.get("text") or "", re.I)
    }
    if len(sources) >= 2:
        return dict(a.location(hits), role="century", channels=sorted(sources), quote=hits[0].text)


def _example(a, span):
    q = re.fullmatch(r"\((\d{1,3})\)", span.get("citation_text") or "")
    if not q or span.get("kind") != "numeric":
        return
    p = span["page"]
    num = int(q[1])
    s = span.get("sentence") or ""
    lines = a.rows(p)
    labels = [j for j, r in enumerate(lines) if r.text.startswith(q[0] + " ") and len(r.text) > 22]
    if len(labels) != 1:
        return
    idx = labels[0]
    mentions = [j for j, r in enumerate(lines) if " " + q[0] in r.text and not r.text.startswith(q[0])]
    if len(mentions) != 1:
        return
    mention = mentions[0]
    if abs(mention - idx) > 16:
        return
    if not re.search(rf"(?i)\bexemple\s+\({num}\)", s):
        if (
            not mention < idx
            or f"({num - 1})" not in " ".join(l.text for l in lines[max(0, mention - 4) : mention])
            or not any(l.text.startswith(f"({num - 1}) ") for l in lines[mention:idx])
        ):
            return
    label = lines[idx]
    if not any(_key(label.text)[:24] in _key(r.text) for r in a.ocr_lines(p)):
        return
    return dict(
        a.location(lines[mention]),
        role="numbered_example",
        quote=lines[mention].text,
        target=dict(a.location(label), quote=label.text),
    )


def _event(a, span):
    q = span.get("citation_text") or ""
    if not re.fullmatch(r"\([^()]*\b\d{1,2} [a-zà-ÿ]+, 1er et \d [a-zà-ÿ]+ (?:19|20)\d{2}\)", q):
        return
    p = span["page"]
    rows = a.rows(p)
    hits = [i for i, l in enumerate(rows[:18]) if q in l.text]
    if len(hits) != 1:
        return
    j = hits[0]
    band = rows[max(0, j - 3) : j + 2]
    header = " ".join(l.text for l in band)
    if not re.search(
        r"Cet article fait partie des actes du colloque « .+? » " + re.escape(q) + r" publiés sur le ", header
    ):
        return
    if not any(_key(q) in _key(l.text) for l in a.ocr_lines(p)):
        return
    return dict(a.location(rows[j]), role="conference_dateline", quote=header)


def classify(a, spans, problems):
    """Return evidence keyed by the unmodified citation index. Never touch a real link."""
    resolved = {}
    for row in problems:
        i = row["index"]
        s = spans[i]
        if s.get("linked_refs") or s.get("linked_notes") or s.get("manual") or s.get("source_review"):
            continue
        if not s.get("uid") or s.get("page") != row["page"] or s.get("citation_text") != row["quote"]:
            continue
        proof = _century(a, s) or _example(a, s) or _event(a, s)
        if proof:
            resolved[i] = dict(proof, prior=s, old_target=row)
    return resolved if len(resolved) < len(spans) else {}
