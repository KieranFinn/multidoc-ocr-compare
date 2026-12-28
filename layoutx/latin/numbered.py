"""Recover printed bracketed records omitted from a mostly numbered list.

Call repair_series(a, meta, items, head) after _reference_boundaries, before
_negative in bibliography._apply. Only existing square-bracket citations are
eligible for new links. Other relationships retain their previous targets.
"""

from __future__ import annotations

import re
from collections import defaultdict

from . import library as lib
from .affiliations import fold

_LABEL = re.compile(r"^\s*\*?\[\s*(\d{1,3})\s*\]\s*")
_BREAK = re.compile(r"\n+(?=\s*\*?\[\s*\d{1,3}\s*\])|(?<=[.;)])\s+(?=\[\d{1,3}\]\s*[A-ZÀ-Ý])")
_NAME = re.compile(r"^[A-ZÀ-Ý][\w'’-]{2,},\s*[A-ZÀ-Ý]\.")
_END = re.compile(r"[.?!»)]$|https?://.{24,}$")
_BAD = re.compile(r"[\x00�]|\b(?:ISSN|e[- ]?mail)\b", re.IGNORECASE)


def _split(raw):
    for piece in _BREAK.split(raw or ""):
        text = lib.plain(piece).strip("* ")
        label = _LABEL.match(text)
        if label:
            yield int(label[1]), text


def _variants(b, original):
    """Compare complete labelled records, allowing only formatting differences."""
    primary = dict(_split(b.original))
    votes = defaultdict(lambda: defaultdict(dict))
    for source, rows in (original.get("members") or {}).items():
        text = "\n".join(r.get("text") or "" for r in rows)
        for n, value in _split(text):
            if n not in primary or len(value) < 15 or _BAD.search(value):
                continue
            key = fold(value)
            if len(key) < 10:
                continue
            votes[n][key][source] = value
    for n, choices in votes.items():
        proven = [(k, options) for k, options in choices.items() if len(options) >= 2]
        if len(proven) != 1:
            continue
        key, options = proven[0]
        t = primary[n] if fold(primary[n]) == key else next(iter(options.values()))
        if not _BAD.search(t):
            yield n, t, sorted(options)


def _listed(t):
    """In a combined notes section, require bibliographic evidence before promotion."""
    text = _LABEL.sub("", t)
    return bool(
        _NAME.match(text)
        and (lib.YEAR.search(text) or re.search(r"(?i)\bop\.\s*cit\.", text))
        or lib.YEAR.search(text)
        and re.search(r"https?://", text)
    )


def _serial_gap(refs):
    if len(refs) < 4 or any(r.get("style") != "bracketed" for r in refs):
        return
    observed = [r.get("num") for r in refs if r.get("num") is not None]
    if len(observed) < len(refs) * 0.84 or any(type(n) is not int or n < 1 for n in observed):
        return
    if observed != sorted(observed) or observed[-1] > min(999, 2 * len(observed)):
        return
    missing = set(range(1, observed[-1])) - set(observed)
    if missing:
        return missing


def _part_blocks(a, items, start, end):
    for b in items:
        if (
            start <= b.page <= end
            and b.uid
            and "[" in b.text
            and b.kind in {"Text", "Footnote", "List-item", "Paragraph"}
        ):
            yield b
    # A running title sometimes overlaps the very first record of column two.
    for p in range(start, end + 1):
        for line in a.ocr_lines(p):
            b = a.ocr(p)["unified"][-line.block - 1]
            text = b.get("main_text") or ""
            if b.get("type") == "Page-header" and re.search(r"\n\[\d{1,3}\]", text):
                yield lib.Block(line, "Page-header", b.get("uid"), lib.plain(text), text, a.pages[p - 1]["w"])


def complete_series(a, meta, items, head, refs, recovered):
    from .bibliography import _entry, _key

    missing = _serial_gap(refs)
    if not missing:
        return refs, set()
    first = min(r["page"] for r in refs)
    last = max(r["page"] for r in refs)
    start = max(1, first - 1) if not head else first
    known = {_key(r.get("raw")) for r in refs}
    cites = {s.get("uid") for s in meta.get("citation_spans") or []}
    groups = defaultdict(list)
    numbered = {r["num"]: r for r in refs if r.get("num") is not None}
    for b in _part_blocks(a, items, start, last):
        if (b.uid in cites and not _LABEL.match(b.text)) or not any(
            n in missing for n, _ in _split(b.original)
        ):
            continue
        original = next((s for s in a.ocr(b.page)["unified"] if s.get("uid") == b.uid), None)
        if not original:
            continue
        for n, t, votes in _variants(b, original):
            if n not in missing or not _END.search(t) or _key(t) in known or len(t) > 1050:
                continue
            if any(r.get("uid") == b.uid and _key(t) in _key(r["raw"]) for r in refs):
                continue
            prev = max((k for k in numbered if k < n), default=None)
            nxt = min(k for k in numbered if k > n)
            if prev and b.page < numbered[prev]["page"] or b.page > numbered[nxt]["page"]:
                continue
            if not (
                prev
                and numbered[prev]["page"] == b.page
                or b.page == numbered[nxt]["page"]
                or not head
                and b.kind == "Footnote"
                and b.page == first - 1
            ):
                continue
            groups[n].append((t, b, votes))
    candidates = {n: g[0] for n, g in groups.items() if len(g) == 1}
    mixed = (
        not head
        and set(candidates) == missing
        and first > 1
        and all(
            n in candidates and candidates[n][1].kind == "Footnote" and candidates[n][1].page == first - 1
            for n in range(1, min(numbered))
        )
        and min(numbered) >= 4
    )
    if not candidates or not (head or mixed):
        return refs, set()
    # The existing sequence may contain a detached continuation. Avoid treating
    # it as a second work or accepting a truncated leading half.
    fragments = [r for r in refs if r.get("num") is None]
    added = {}
    entries = []
    note_uids = set()
    for n, (t, b, votes) in sorted(candidates.items()):
        if not mixed and any(
            str(note.get("num")) == str(n)
            and note.get("uid") == b.uid
            and _key(note.get("raw")) not in _key(t)
            for note in meta.get("footnote_refs") or []
        ):
            continue
        if any(_key(t).endswith(_key(r["raw"])) for r in fragments):
            continue
        if fragments and re.search(r"(?i)(?:\bproc|\bed\.\s*[A-Z]\.\s*[A-Z])\.$", t):
            continue
        if not mixed and not (
            lib.looks_like_work(t) or re.search(r"(?i)non publié|à paraître|sous presse|unpublished", t)
        ):
            continue
        promote = not mixed or _listed(t)
        if promote:
            added[n] = _entry(a, t, [b])
        if mixed and (b.kind == "Footnote" or not promote):
            note = _entry(a, _LABEL.sub("", t), [b], note=str(n))
            recovered.append((note, [b.line]))
            note_uids.add(b.uid)
        entries.append(
            {
                "num": n,
                "page": b.page,
                "uid": b.uid,
                "box": (added[n] if promote else note)["box"],
                "sources": votes,
                "quote": t,
                "bibliographic": promote,
            }
        )
    if not entries:
        return refs, set()
    a.evidence["printed_sequence"] = {"rule": "printed_bracketed_agreement", "entries": entries}
    result = []
    for r in refs:
        n = r.get("num")
        if n:
            for k in sorted(i for i in added if i < n):
                result.append(added.pop(k))
        result.append(r)
    return result, note_uids


def repair_series(a, meta, items, head):
    from .quotations import Links, _numbers

    old = meta.get("references") or []
    if not _serial_gap(old):
        return
    for span in meta.get("citation_spans") or []:
        for key in ("linked_refs", "candidate_refs"):
            for target in span.get(key) or []:
                if (
                    not isinstance(target, dict)
                    or not isinstance(target.get("index"), int)
                    or not 0 <= target["index"] < len(old)
                ):
                    return
    recovered = []
    refs, note_uids = complete_series(a, meta, items, head, old, recovered)
    if refs is old:
        return
    report = a.evidence["printed_sequence"]
    added = {e["num"] for e in report["entries"] if e["bibliographic"]}
    by_uid = defaultdict(set)
    for e in report["entries"]:
        by_uid[e["uid"]].add(e["num"])
    remap = {id(r): i for i, r in enumerate(refs)}
    links = Links(refs)
    spans = []
    removed = []
    for span in meta.get("citation_spans") or []:
        uid = span.get("uid")
        label = span.get("citation_text") or ""
        # A list marker or volume-year pair in a confirmed bibliography row
        # cannot be a body citation. Keep mixed blocks and unrelated labels.
        if (
            uid in by_uid
            and span.get("sentence")
            and any(
                e["uid"] == uid
                and (
                    re.fullmatch(rf"\[\s*{e['num']}\s*\]", label)
                    or re.fullmatch(r"[\wÀ-ÿ]+\s*\(\d{4}\)", label)
                )
                and fold(label) in fold(e["quote"])
                and fold(span.get("sentence") or "") in fold(e["quote"])
                for e in report["entries"]
            )
        ):
            removed.append(
                {"uid": uid, "page": span["page"], "label": label, "quote": span["sentence"][:140]}
            )
            continue
        updated = dict(span)
        for key in ("linked_refs", "candidate_refs"):
            if span.get(key):
                updated[key] = [{**target, "index": remap[id(old[target["index"]])]} for target in span[key]]
        if label.startswith("[") and label.endswith("]") and set(_numbers(label)) & added:
            new = dict(updated)
            links.relink(new)
            if {r["index"] for r in updated.get("linked_refs", [])} <= {
                r["index"] for r in new["linked_refs"]
            }:
                updated = new
        spans.append(updated)
    report["removed_list_markers"] = removed
    notes = [
        n
        for n in meta.get("footnote_refs") or []
        if not (n.get("uid") in by_uid and str(n.get("num")) in {str(x) for x in by_uid[n["uid"]]})
    ]
    notes.extend(n for n, _ in recovered)
    if note_uids:
        notes.sort(key=lambda r: (r["page"], (r.get("box") or [0, 0])[1]))
    for key, value in (("references", refs), ("footnote_refs", notes), ("citation_spans", spans)):
        if value != meta.get(key):
            meta[key] = value
            a.changes[key] = a.language + "_printed_sequence"
