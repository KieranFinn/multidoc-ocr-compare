"""Parenthesized marginal notes on scans, using a consecutive chain and shared printed coordinates."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher

from layoutx.ru.note_edges import _rebuild
from layoutx.ru.note_rows import _integer, _key
from layoutx.ru.reference_overlap import _manual

_LABEL = re.compile(r"(?:^|\s)\(([0-9g]{1,3})\)\s*")
_BAD = re.compile(r"[\x00\ufffd□]")


def _lines(b):
    for item in b.get("readings") or []:
        raw = item.get("text") or ""
        indices = list(_LABEL.finditer(raw))
        rows = []
        for j, hit in enumerate(indices):
            left = hit.end()
            end = indices[j + 1].start() if j + 1 < len(indices) else len(raw)
            val = " ".join(raw[left:end].split())
            if val:
                rows.append((int(hit[1].replace("g", "9")), val, hit[1]))
        if rows:
            yield item["ch"], rows


def _similar(x, y):
    x, y = _key(x), _key(y)
    return min(len(x), len(y)) >= 11 and SequenceMatcher(None, x, y, autojunk=False).ratio() >= 0.80


def _candidate(rows, other, n):
    matches = [s for i, s, k in rows if n == i and k == str(n)]
    if len(matches) != 1 or _BAD.search(matches[0]):
        return
    value = matches[0]
    readers = [ch for ch, block in other if any(n == i and _similar(value, t) for i, t, _ in block)]
    if not readers:
        return
    return value, readers


def apply(a, m, lang):
    if lang != "fr" or "scanned_margin_notes" in a.evidence or getattr(a, "incomplete_source", False):
        return
    refs = m.get("references") or []
    notes = m.get("footnote_refs") or []
    if (
        len(notes) < 32
        or not refs
        or any(r.get("style") != "footnote" for r in refs)
        or m.get("citation_spans")
    ):
        return
    if any(_manual(n) or n.get("source_review") for n in notes + refs):
        return
    active = defaultdict(list)
    for j, n in enumerate(notes):
        if _integer(n) and n.get("uid") and n.get("box"):
            active[n["page"], n["uid"]].append(j)
    numbers = [_integer(n) for n in notes]
    high = max(numbers)
    if high < 32 or len(set(numbers)) < high * 0.89:
        return
    groups = {}
    verified = set()
    for (p, uid), items in active.items():
        if len(a.rows(p)) > 11:
            continue
        blocks = [q for q in a.ocr(p).get("unified", []) if q.get("uid") == uid]
        if len(blocks) != 1:
            continue
        options = list(_lines(blocks[0]))
        # Choose the version with correct ascending numeric starts, a full
        # boundary and typographic markup where available. Alternates are
        # used to verify the individual entry, never to invent a number.
        first = min(numbers[j] for j in items)
        viable = []
        for ch, z in options:
            ids = [n for n, s, k in z]
            if not ids or ids != list(range(first, first + len(ids))) or any(str(n) != k for n, _, k in z):
                continue
            if not all(numbers[j] in ids for j in items):
                continue
            viable.append(
                (
                    (
                        len(ids),
                        sum(s.endswith(".") for _, s, _ in z),
                        sum("*" in s or "<sup>" in s for _, s, _ in z),
                    ),
                    ch,
                    z,
                )
            )
        if not viable:
            continue
        score, ch, selected = max(viable)
        if any(
            k == score and v != selected and any(_key(x[1]) != _key(y[1]) for x, y in zip(v, selected))
            for k, c, v in viable
        ):
            continue
        groups[(p, uid)] = (items, ch, selected, [(c, v) for c, v in options if c != ch])
        verified.update(n for n, s, _ in selected)
    if len(verified) < high * 0.80:
        return
    plans = {}
    remove = set()
    insert = defaultdict(list)
    changed_refs = {}
    new_refs = defaultdict(list)
    log = []
    for (p, uid), (indices, ch, rows, other) in groups.items():
        for n, raw, token in rows:
            result = _candidate(rows, other, n)
            if not result:
                continue
            hits = [i for i in indices if numbers[i] == n]
            if not hits:
                if not (n - 1 in verified and n + 1 in verified and n not in numbers):
                    continue
                before = [i for i in indices if numbers[i] == n - 1]
                if len(before) != 1:
                    continue
                idx = before[0]
                if not re.search(rf"\({str(n).replace('9', '[g9]')}\)", notes[idx]["raw"]):
                    continue
                item = _rebuild(a, notes[idx], raw, lang, num=n)
                insert[idx].append(item)
                # Only a separate publication with a unique imprint is mirrored as a work.
                if re.search(r"[A-Z]\. [A-Z][a-zà-ÿ]+, \*[^*]{5,}\*, .+?, [A-Z]{2,}, (?:19|20)\d\d\b", raw):
                    near = [j for j, r in enumerate(refs) if r.get("uid") == uid and _integer(r) == n - 1]
                    if len(near) == 1:
                        new_refs[near[0]].append(dict(item, style="footnote"))
                kind = "split"
            else:
                idx = hits[0]
                old = notes[idx]["raw"]
                merged = _LABEL.search(old)
                if len(hits) == 1 and not merged:
                    continue
                if len(hits) > 2 or len(set(hits) & remove):
                    continue
                if len(hits) == 2 and not (
                    any(_key(notes[i]["raw"]) == _key(raw) for i in hits)
                    and all(_similar(notes[i]["raw"], raw) for i in hits)
                ):
                    continue
                if len(hits) == 1:
                    label = merged[1]
                    if int(label.replace("g", "9")) not in (n, n + 1):
                        continue
                    if not _similar(old[: merged.start()], raw):
                        continue
                    if int(label.replace("g", "9")) == n + 1 and not _candidate(rows, other, n + 1):
                        continue
                item = _rebuild(a, notes[idx], raw, lang, num=n)
                plans[idx] = item
                remove.update(hits[1:])
                kind = "one_reading" if len(hits) > 1 else "shorten"
                for j, r in enumerate(refs):
                    if r.get("page") == p and r.get("uid") == uid and _integer(r) == n:
                        changed_refs[j] = {**item, "style": "footnote", "num": r["num"]}
            log.append(dict(page=p, uid=uid, number=n, action=kind, basis=ch, corroboration=result[1]))
    if not log:
        return
    rebuilt = []
    works = []
    for i, n in enumerate(notes):
        if i not in remove:
            rebuilt.append(plans.get(i, n))
        rebuilt.extend(insert[i])
    newnums = Counter(_integer(x) for x in rebuilt)
    if any(newnums[n] != 1 for n in range(2, high + 1)):
        return
    for j, r in enumerate(refs):
        works.append(changed_refs.get(j, r))
        works.extend(new_refs[j])
    rule = "fr_scanned_parentheses"
    a.evidence["scanned_margin_notes"] = dict(rule=rule, changes=log, before_notes=notes, before_refs=refs)
    a.changes["footnote_refs"] = rule
    m["footnote_refs"] = rebuilt
    if works != refs:
        a.changes["references"] = rule
        m["references"] = works
