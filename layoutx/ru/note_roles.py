"""Separate confirmed note lines from their accidental bibliography copies."""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import re

from layoutx.ru import reference_overlap
from layoutx.ru.note_rows import _key, _integer, Start, _entry
from layoutx.ru.source import join


def _protected(row):
    return row.get("source_review") or row.get("manual") or row.get("printed_structure")


def _remove_copy(a, meta, language, proof):
    """Remove a cross-page bibliography item from the notes only after its recovery."""
    correction = a.evidence.get("reference_overlap") or {}
    if correction.get("rule") != "pt_printed_questionnaire_boundary":
        return
    j = correction.get("inserted_index")
    refs = meta.get("references") or []
    if not isinstance(j, int) or not 0 <= j < len(refs):
        return
    ref = refs[j]
    notes = meta.get("footnote_refs") or []
    copied = [
        i
        for i, n in enumerate(notes)
        if _integer(n) == _integer(ref)
        and not _protected(n)
        and n.get("page") == ref.get("page")
        and n.get("uid")
        and n.get("uid") == ref.get("uid")
        and _key(ref["raw"]) == str(_integer(n)) + _key(n["raw"])
    ]
    if len(copied) != 1 or len(notes) == 1 and not meta.get("citation_spans"):
        return
    i = copied[0]
    proof["restored_reference"] = dict(index=j, note_index=i, before=notes[i], page=ref["page"])
    meta["footnote_refs"] = notes[:i] + notes[i + 1 :]
    a.changes["footnote_refs"] = language + "_verified_note_roles"


def _credential_rows(a, meta, language, proof):
    """An OCR block can repeat an author number and join it to the next affiliation."""
    if language != "pt":
        return
    first = getattr(a, "article_start", None) or a.start
    notes = meta.get("footnote_refs") or []
    front = [(i, n) for i, n in enumerate(notes) if n["page"] == first and _integer(n)]
    if not 3 <= len(front) <= 16 or any(_protected(n) for i, n in front):
        return
    codes = {str(j) for u in meta.get("authors") or [] for j in u.get("markers") or []}
    if codes != {str(j + 1) for j in range(len(front))} or len({_integer(n) for _, n in front}) >= len(front):
        return
    if any(
        not re.match(r"(?i)^(?:doutor|mestre|profess|profes|pesquisador|estudante|graduand|alun)", n["raw"])
        for _, n in front
    ):
        return
    rows = a.rows(first)
    groups = {}
    for idx, l in enumerate(rows):
        hit = re.match(
            r"^(\d{1,2})\s*((?:Doutor|Mestre|Profess|Pesquisador|Estudante|Graduand|Alun).{15,})", l.text
        )
        if not hit or hit[1] not in codes or l.y < 0.58 * a.pages[first - 1]["h"]:
            continue
        if hit[1] in groups:
            return
        band = [l]
        for r in rows[idx + 1 : idx + 4]:
            if (
                r.block != l.block
                or r.y <= band[-1].y
                or re.match(r"^[1-9]\d?", r.text)
                or abs(r.size - l.size) > 0.6
            ):
                break
            band.append(r)
        title = join([hit[2]] + [r.text for r in band[1:]])
        if not re.search(r"(?i)universi|institut|dept|faculdade|hospital|departamento", title):
            return
        groups[hit[1]] = Start(int(hit[1]), "", band, title)
    if set(groups) != codes or list(map(int, groups)) != list(range(1, len(codes) + 1)):
        return
    scanned = _key(" ".join(l.text for l in a.ocr_lines(first)))
    if not all(label + _key(x.text) in scanned for label, x in groups.items()):
        return
    if not all(
        x.lines[-1].y < y.line.y and abs(x.line.x - y.line.x) < 4
        for x, y in zip(groups.values(), list(groups.values())[1:])
    ):
        return
    changed = list(notes)
    for (i, old), start in zip(front, groups.values()):
        if _key(old["raw"]) == _key(start.text) and _integer(old) == start.number:
            continue
        changed[i] = _entry(a, language, start, start.text)
        proof.setdefault("author_notes", []).append(
            dict(a.location(start.lines), index=i, number=start.number, before=old)
        )
    if "author_notes" in proof:
        meta["footnote_refs"] = changed
        a.changes["footnote_refs"] = "pt_verified_note_roles"


def _page(a, p, cache):
    if p not in cache:
        cache[p] = _key(" ".join(l.text for l in a.rows(p)))
    return cache[p]


def _article_end(a, p, s, language):
    """A note beneath the bibliography may interrupt a spanning reference."""
    if not s.endswith((" et", " des", " de", " of", " and", " du", " d’")) or p >= a.count:
        return
    candidates = [
        l
        for l in a.rows(p + 1)
        if 0.085 * a.pages[p]["h"] < l.y < 0.22 * a.pages[p]["h"]
        and l.text[0].islower()
        and re.match(r"^[a-zà-ÿ].{5,86}\.\s+[A-ZÀ-Ý][\w -]{1,22}\s*:\s*[A-ZÀ-Ý].{2,63}\.$", l.text)
    ]
    if len(candidates) != 1:
        return
    following = candidates[0]
    if not any(_key(following.text) in _key(l.text) for l in a.ocr_lines(p + 1)):
        return
    return following


def _tail(a, language, ref, notes, refs, cache):
    """Detach a numbered note appended verbatim to the preceding work."""
    p = ref["page"]
    text = ref["raw"]
    value = _key(text)
    for n in notes:
        num = _integer(n)
        body = _key(n.get("raw"))
        if not num or len(body) < 37 or not value.endswith(str(num) + body):
            continue
        left = value[: -(len(body) + len(str(num)))]
        if len(left) < 42 or not re.search(r"(?:18|19|20)\d\d", left):
            continue
        pg = _page(a, p, cache)
        if pg.count(value) != 1 or pg.count(body) != 1:
            return
        others = [
            j
            for j, r in enumerate(refs)
            if r.get("page") == p
            and r.get("style") == ref.get("style")
            and _key(r.get("raw")) == left
            and not _protected(r)
        ]
        if len(others) > 1:
            return
        if others:
            raw = refs[others[0]]["raw"]
        else:
            cut = re.search(
                rf"\s+(?:\$\s*\^\{{{num}\}}\s*\$|<sup>{num}</sup>|{num}[.)]?)\s+(\S+.*)$", text, re.S
            )
            if not cut or _key(text[: cut.start()]) != left:
                return
            raw = text[: cut.start()].rstrip()
        # The full independent work must be identifiable before editing the graph.
        addition = _article_end(a, p, raw.replace("*", "").strip(), language)
        completed = bool(re.search(r"(?:[.?!]\*?|p\.\s*\d+)\s*$", raw))
        if not completed and not addition:
            return
        if addition is None and others:
            return others[0], None, n
        rows = a.rows(p)
        start = [j for j, l in enumerate(rows) if _key(l.text)[:24] == left[:24]]
        if len(start) != 1:
            return
        group = []
        for l in rows[start[0] : start[0] + 23]:
            group.append(l)
            if _key(" ".join(q.text for q in group)) == left:
                break
        else:
            return
        if addition is not None:
            raw += " " + addition.text
            group.append(addition)
        from layoutx.ru.joined_works import _entry as work

        fresh = work(a, raw, group, ref.get("num"), ref["style"], language)
        fresh.update(uid=ref.get("uid") or fresh.get("uid"), page_end=group[-1].page)
        return others[0] if others else None, fresh, n


def _duplicate(a, ref, notes, cache, refs):
    s = _key(ref.get("raw"))
    if len(s) < 45:
        return
    p = ref["page"]
    for u in notes:
        if not _integer(u):
            continue
        n = str(_integer(u))
        text = _key(u["raw"])
        if len(text) < 40:
            continue
        # A citation can also be printed a second time in the bibliography.
        # Require a unique physical run, not just a text match between roles.
        complete = s == n + text
        fragment = s.startswith(n + text[:34]) and (n + text).startswith(s) or s in text and len(s) >= 95
        same = ref.get("uid") and ref.get("uid") == u.get("uid")
        alternate = (
            same
            and 110 <= len(s) < len(text)
            and s[:44] == (n + text)[:44]
            and sum(x != y for x, y in zip(s, n + text)) == 1
        )
        if not (complete or fragment or alternate):
            continue
        page = _page(a, p, cache)
        if page.count(n + text) != 1:
            continue
        if alternate:
            if len(_replicated(a, p, text)) < 2 or page.count(s):
                continue
        elif page.count(s) != 1:
            continue
        if not complete and not (p > min(r["page"] for r in refs) and len(notes) >= 3 and len(s) >= 66):
            continue
        if not re.search(r"(?i)\b(?:19|20|18)\d{2}", ref["raw"]) and not complete and len(s) < 110:
            continue
        return u


def _replicated(a, p, body):
    """Independent readings of the complete printed line, ignoring its marker."""
    from layoutx.latin.readings import members

    return sorted({ch for ch, l, *_ in members(a, p) if _key(l.text).endswith(body)})


def _bio(a, persons, ref, cache):
    """A named contributor biography is not a cited work, even when it includes dates."""
    raw = ref.get("raw") or ""
    hit = re.match(
        r"(?i)^([^0-9;:()]{6,75}?)\s+é\s+(?:professor|doutor|mestre|graduad|pesquisador|bacharel|licenciad)",
        raw,
    )
    if not hit or not _key(hit[1]) in persons or len(raw) < 110:
        return
    if not re.search(
        r"(?i)\b(?:universi|instituto|centro|faculdade|departamento|escola|programa de pós)", raw
    ):
        return
    page = ref["page"]
    val = _key(raw)
    native = _page(a, page, cache)
    if native.count(val) == 1:
        return {"action": "biography", "page": page, "name": hit[1], "source": "pdf_full_biography"}
    if page >= a.count or native.count(val[:72]) != 1:
        return
    from layoutx.latin.readings import members

    channels = {ch for ch, l, *_ in members(a, page) if _key(l.text).startswith(val[:72])}
    if len(channels) >= 2 and _page(a, page + 1, cache).count(val[-85:]) == 1:
        for ch, l, *_ in members(a, page):
            if _key(l.text) == val:
                return {
                    "action": "biography",
                    "page": page,
                    "name": hit[1],
                    "source": "pdf_ends_and_ocr",
                    "channels": sorted(channels),
                    "end": page + 1,
                }


def _continuation(a, left, right, cache):
    if right["page"] != left["page"] + 1 or not right["raw"][0].islower() or _protected(right):
        return
    x, y = map(_key, (left["raw"], right["raw"]))
    if not 85 < len(y) < len(x) - 60 or not x.endswith(y[-65:]):
        return
    # A single doubled letter in the overlapping channel is allowed only with
    # independent readings of the whole continuation and a matching native end.
    p = right["page"]
    if not _page(a, p, cache).count(y[-65:]) == 1 or len(_replicated(a, p, y)) < 2:
        return
    if x.endswith(y):
        return True
    tail = x[-len(y) - 1 :]
    for i in range(1, len(tail)):
        if tail[i] == tail[i - 1] and tail[:i] + tail[i + 1 :] == y:
            return True


def _backfill(a, m, left, right, cache):
    """A repeated footer was copied onto the otherwise blank last page by OCR."""
    p = right["page"]
    if p != a.count or p != left["page"] + 1 or a.rows(p) or p < 3 or _protected(right):
        return
    blocks = a.ocr(p).get("unified") or []
    if (
        len(blocks) != 1
        or not blocks[0].get("cross_page", {}).get("backfilled")
        or blocks[0].get("uid") != right.get("uid")
    ):
        return
    value = _key(right["raw"])
    if len(value) < 25:
        return
    for name in ("year", "journal", "pages"):
        item = m.get(name)
        if isinstance(item, dict):
            item = item.get("value")
        if not item or _key(str(item)) not in value:
            return
    if not all(_page(a, page, cache).count(value) == 1 for page in (p - 2, p - 1)):
        return
    return all(
        any(
            b.get("type") == "Page-footer" and _key(b.get("main_text")) == value
            for b in a.ocr(page).get("unified") or []
        )
        for page in (p - 2, p - 1)
    )


def _exclude_people(a, m, refs, cache, drop, evidence):
    authors = {_key(r.get("name")) for r in m.get("authors") or [] if isinstance(r, dict)}
    if not authors:
        return
    for i, r in enumerate(refs):
        if _protected(r) or not r.get("page") or r.get("num") is not None or i in drop:
            continue
        match = _bio(a, authors, r, cache)
        if not match:
            continue
        drop[i] = None
        evidence[str(i)] = match
        if not match.get("end") or i + 1 >= len(refs):
            continue
        second = refs[i + 1]
        if _continuation(a, r, second, cache):
            drop[i + 1] = None
            evidence[str(i + 1)] = {
                "action": "biography_continuation",
                "page": second["page"],
                "starts_at": i,
            }
            if i + 2 == len(refs) - 1 and _backfill(a, m, second, refs[i + 2], cache):
                drop[i + 2] = None
                evidence[str(i + 2)] = {
                    "action": "page_footer",
                    "page": refs[i + 2]["page"],
                    "source": "repeated_footer",
                }


def _author_match(raw, span, name):
    if _key(raw).startswith(name):
        return True
    # Portuguese references can name both authors, while the body detector
    # keeps only the second surname in the selected quotation.
    authors = re.match(r"(?i)^([\wÀ-ÿ’'-]+), [^;]{1,55}; ([\wÀ-ÿ’'-]+), ", raw)
    if authors and _key(authors[2]) == name:
        key = rf"\b{re.escape(authors[1])}\s*;\s*{re.escape(authors[2])}\s*,?\s*{re.escape(str(span.get('year') or ''))}\b"
        return bool(re.search(key, span.get("sentence") or span.get("raw") or "", re.I))
    return False


def _targets(a, span, final, cache):
    from layoutx.ru.work_dates import parts, dates

    name, year = reference_overlap._author_parts(span)
    name = _key(name)
    if len(name) < 4 or not year:
        return [], []
    text = span.get("citation_text") or ""
    explicit = dates(text)
    if not explicit or year not in {yr[:4] for yr in explicit}:
        return [], []
    if len(explicit) > 1:
        # Only a single-author group of consecutive years can be expanded.
        if not re.fullmatch(r"\(?[^\d;,()]{2,46},?\s*\(?(?:\d{4}[a-z]?,\s*)+\d{4}[a-z]?\)?", text):
            return [], []
    candidates = defaultdict(list)
    for i, r in enumerate(final):
        if (
            r.get("num") is not None
            or r.get("style") != "authoryear"
            or not _author_match(r["raw"], span, name)
        ):
            continue
        years = dates(parts(r["raw"])[0])
        if len(years) != 1 or not explicit.intersection(years):
            continue
        raw = _key(r["raw"])
        page = _page(a, r["page"], cache)
        if page.count(raw) != 1:
            # A book title may be repeated after "In:" in a chapter entry.
            lines = a.rows(r["page"])
            starts = [
                l
                for j, l in enumerate(lines)
                if len(_key(l.text)) >= 20
                and _key(l.text)[:20] == raw[:20]
                and (not j or not re.search(r"(?i)\b(?:in|dans)\s*:\s*$", lines[j - 1].text))
            ]
            if page.count(raw) != 2 or len(starts) != 1:
                continue
        candidates[next(iter(years))].append(i)
    wanted = sorted(explicit, key=text.index)
    return [candidates[y][0] for y in wanted if len(candidates[y]) == 1], [
        y for y in wanted if len(candidates[y]) != 1
    ]


def _separate(a, m, language, proof):
    refs = m.get("references") or []
    spans = m.get("citation_spans") or []
    if len(refs) < 3 or not all(r.get("style") == "authoryear" for r in refs):
        return
    if any(reference_overlap._manual(row) for row in refs + spans) or not reference_overlap._valid(
        spans, refs
    ):
        return
    notes = defaultdict(list)
    for n in m.get("footnote_refs") or []:
        if n.get("page") and n.get("raw") and _integer(n) and not _protected(n):
            notes[n["page"]].append(n)
    if not notes and language != "pt":
        return
    cache = {}
    drop = {}
    edits = {}
    evidence = {}
    if language == "pt":
        _exclude_people(a, m, refs, cache, drop, evidence)
    for i, ref in enumerate(refs):
        p = ref["page"]
        if i in drop or _protected(ref) or p not in notes:
            continue
        if hit := _tail(a, language, ref, notes[p], refs, cache):
            target, updated, note = hit
            if target is not None:
                drop[i] = target
                if updated:
                    edits[target] = updated
            elif updated:
                edits[i] = updated
            evidence[str(i)] = dict(page=p, action="detach", number=note["num"], uid=note.get("uid"))
        elif note := _duplicate(a, ref, notes[p], cache, refs):
            drop[i] = None
            evidence[str(i)] = dict(page=p, action="move", number=note["num"], uid=note.get("uid"))
    if (
        not evidence
        or len(refs) - len(drop) < 2
        or any(v in drop for v in drop.values())
        or set(edits) & set(drop)
    ):
        return
    kept = [i for i in range(len(refs)) if i not in drop]
    mapping = {orig: i for i, orig in enumerate(kept)}
    after = [edits.get(i, refs[i]) for i in kept]
    changed = deepcopy(spans)
    warnings = []
    for k, span in enumerate(changed):
        original = span.get("linked_refs") or []
        if not original:
            continue
        current = []
        for link in original:
            prev = link["index"]
            dst = drop.get(prev, prev)
            targets, missing = ([mapping[dst]], []) if dst is not None else _targets(a, span, after, cache)
            if not targets or missing:
                warnings.append(
                    dict(
                        page=span.get("page"),
                        citation=k,
                        old_index=prev,
                        quote=span.get("citation_text"),
                        years=missing,
                    )
                )
            for target in targets:
                new = {**link, **reference_overlap._target(after[target], target)}
                if new not in current:
                    current.append(new)
        if current != original:
            span["linked_refs"] = current
            span["n_candidates"] = (
                max(len(current), (span.get("n_candidates") or 0) - len(original) + len(current))
                if current
                else 0
            )
            if not current:
                span["confidence"] = "unlinked"
            elif len(current) < len(original) or (warnings and warnings[-1]["citation"] == k):
                span["confidence"] = "partial"
    if not reference_overlap._valid(changed, after):
        return
    if warnings:
        k = "citations_or_footnotes"
        note = f"第 {warnings[0]['page']} 页「{warnings[0]['quote']}」等 {len(warnings)} 处引文原先指向非书目内容，已撤销误连并存档，需核对独立出处。"
        a.flags[k] = a.flags.get(k, "") + note
    rule = language + "_verified_note_roles"
    m["references"] = after
    a.changes["references"] = rule
    if spans != changed:
        a.changes["citation_spans"] = rule
        m["citation_spans"] = changed
    proof["separation"] = dict(
        decisions=evidence,
        old_count=len(refs),
        new_count=len(after),
        unresolved=warnings,
        old_rows={str(k): refs[k] for k in sorted(set(drop) | set(edits))},
        old_to_new=[mapping.get(drop.get(i, i)) for i in range(len(refs))],
        old_citations={str(k): c for k, c in enumerate(spans) if c != changed[k]},
    )


def apply(a, meta, language):
    if getattr(a, "incomplete_source", False):
        return
    proof = {}
    _remove_copy(a, meta, language, proof)
    _credential_rows(a, meta, language, proof)
    _separate(a, meta, language, proof)
    if proof:
        a.evidence["note_roles"] = dict(rule=language + "_verified_note_roles", **proof)
