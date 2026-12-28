"""Do not count the author and date of a bibliography item again as a body citation."""

from __future__ import annotations

from collections import defaultdict
import re

from .note_rows import _key
from .reference_overlap import _manual

_RULE = "bibliographic_mentions"
_WHEN_SEARCH = re.compile(r"\(((?:1[5-9]|20)\d\d[a-zа-я]?)\)", re.I)
_WHEN = re.compile(_WHEN_SEARCH.pattern + "$", re.I)


def _match(a, span, entry, cache):
    text = span.get("citation_text") or ""
    date = _WHEN.search(text)
    if not date or not text[: date.start()].strip() or span.get("kind") != "narrative":
        return
    if not str(span.get("year") or "").startswith(date[1][:4]):
        return
    raw = entry.get("raw") or ""
    s = _key(span.get("sentence"))
    t = _key(raw)
    if len(s) < 15 or len(t) < 50 or not t.startswith(s) or _key(text) not in s:
        return
    occurrence = _WHEN_SEARCH.search(raw)
    if not occurrence or occurrence[1] != date[1] or occurrence.start() > 180 or occurrence.start() < 1:
        return
    head = raw[: occurrence.end()]
    if not _key(head).endswith(_key(text)) or not s.startswith(_key(head)) or len(t) - len(_key(head)) < 23:
        return
    if re.search(r"\b(?:см|cf|voir|segundo|e\.g|например)\b", head, re.I):
        return
    p = span["page"]
    if p not in cache:
        cache[p] = (
            _key(" ".join(r.text for r in a.rows(p))),
            {b.get("uid"): b for b in a.ocr(p).get("unified", []) if b.get("uid")},
        )
    native, blocks = cache[p]
    needle = t[: max(45, len(_key(head)) + 12)]
    if native.count(needle) != 1:
        return
    block = blocks.get(span["uid"]) or {}
    sources = {
        r.get("ch")
        for r in block.get("readings", [])
        if r.get("ch") and _key(r.get("text")).count(needle) == 1
    }
    if len(sources) < 2:
        return
    return dict(
        page=p,
        uid=span["uid"],
        quote=raw[: min(len(raw), len(head) + 65)],
        channels=sorted(sources),
        printed=date[1],
    )


def apply(a, m, language):
    if getattr(a, "incomplete_source", False) or _RULE in a.evidence:
        return
    spans = m.get("citation_spans") or []
    refs = m.get("references") or []
    if len(spans) < 2 or len(refs) < 2 or not any(s.get("kind") == "narrative" for s in spans):
        return
    if any(_manual(x) or x.get("source_review") for x in [*refs, *spans]):
        return
    groups = defaultdict(list)
    for j, r in enumerate(refs):
        if r.get("page") and r.get("uid") and r.get("style") != "footnote":
            groups[r["page"], r["uid"]].append((j, r))
    observations = []
    cache = {}
    keep = []
    for i, s in enumerate(spans):
        rows = groups.get((s.get("page"), s.get("uid")))
        if not rows or s.get("linked_notes"):
            keep.append(s)
            continue
        matches = []
        for j, r in rows:
            proof = _match(a, s, r, cache)
            if proof:
                matches.append(dict(proof, index=i, reference=j, original=s))
        if len(matches) != 1:
            keep.append(s)
        else:
            observations.extend(matches)
    if not observations or not keep:
        return
    rule = language + "_verified_bibliography_mentions"
    a.evidence[_RULE] = dict(rule=rule, old_count=len(spans), new_count=len(keep), changes=observations)
    m["citation_spans"] = keep
    a.changes["citation_spans"] = rule
