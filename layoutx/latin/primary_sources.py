"""Recover a separately headed French primary-source list alongside a bibliography.

Use the full physical paragraphs with matching OCR readings.  The source
section must immediately precede the complete, already recorded bibliography.
Existing articles, date ranges and explanatory text remain distinguishable.
"""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import re

from layoutx.latin import french_endnotes
from layoutx.ru import endnote_groups as groups, reference_overlap

_RULE = "fr_printed_primary_sources"
_CITE = "citations_or_footnotes"
_FIELDS = {"references", "citation_spans", "footnote_refs", _CITE}
_key = groups._key
_YEAR = r"(?:18|19|20)\d{2}"
_MONTH = r"(?:janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre)"
_DATE = re.compile(
    rf"^(?P<by>.{{3,135}}?) \((?:(?:\d{{1,2}}(?:er)? )?{_MONTH} )?(?P<year>{_YEAR})"
    rf"(?: \[(?P<edition>{_YEAR})\])?\), (?P<rest>.+)$"
)
_PAGES = re.compile(r"(?:^|, )(\d{1,4}-\d{1,4})(?=\.$|, in )")
_CALL = re.compile(
    rf"(?P<by>[^\d,;«»()]+?)(?:, |\s+)(?P<year>{_YEAR})(?: \[(?P<edition>{_YEAR})\])?"
    r"(?:, (?P<loc>\d{1,4}(?:-\d{1,4})?(?:, \d{1,4}(?:-\d{1,4})?)*))?"
    r"(?:, voir annexe \d+)?"
)


def _paragraphs(lines, head):
    result = []
    for j, line in enumerate(lines):
        if (
            abs(line.x - head.x) > 2
            or not 0.85 * head.size <= line.size < head.size
            or j
            and abs(line.size - lines[j - 1].size) > 0.3
        ):
            return
        if not j or (
            line.page == lines[j - 1].page
            and line.y - lines[j - 1].y > 2 * line.size
            or line.page != lines[j - 1].page
            and lines[j - 1].text.endswith(".")
        ):
            result.append([])
        result[-1].append(line)
    if all(r[-1].text.endswith(".") and r[-1].page - r[0].page <= 1 for r in result):
        return result


def _sets(a):
    rows = [
        l for l in groups._rows(a) if 0.06 * a.pages[l.page - 1]["h"] < l.y < 0.91 * a.pages[l.page - 1]["h"]
    ]
    names = ("Sources", "Bibliographie", "Annexes")
    found = [i for i, l in enumerate(rows) if l.text in names]
    if tuple(rows[i].text for i in found) != names:
        return
    i, j, k = found
    if not 11 <= rows[i].size <= 17 or any(abs(rows[i].size - rows[t].size) > 0.5 for t in (j, k)):
        return
    first, second = _paragraphs(rows[i + 1 : j], rows[i]), _paragraphs(rows[j + 1 : k], rows[j])
    if first and second and len(first) >= 5 and len(second) >= 6:
        return [rows[t] for t in found], first, second


def _read(a, lines):
    """An entry must be present once in the OCR of its printed start.
    Across a page break separately verify the continuation and its box."""
    locations = []
    text = groups._wrap(lines)
    for p in dict.fromkeys(l.page for l in lines):
        on_page = [l for l in lines if l.page == p]
        point = a.location(on_page)
        key = _key(text if not locations else groups._wrap(on_page))
        if not point.get("uid") or len(key) < 10:
            return
        blocks = [b for b in a.ocr(p).get("unified", []) if _key(b.get("main_text")) == key]
        if len(blocks) != 1 or blocks[0].get("uid") != point["uid"]:
            return
        locations.append(dict(point, quote=groups._wrap(on_page)))
    return locations


def _signature(by):
    """Uppercase family names followed by given names, or one corporate name."""
    by = by.removesuffix(" (dir.)")
    if ", " not in by:
        if by.isupper() and len(by.split()) >= 3:
            return [by], _key(by)
        return
    parts = by.split(", ")
    if len(parts) % 2 or any(not p.strip() for p in parts):
        return
    names, last = [], []
    for surname, given in zip(parts[::2], parts[1::2]):
        letters = [c for c in surname if c.isalpha()]
        # Small-cap fonts can contain a lowercase transliterated consonant.
        if len(letters) < 3 or not letters[0].isupper() or sum(c.islower() for c in letters) > 1:
            return
        names.append(surname + ", " + given)
        last.append(surname)
    return names, _key(" et ".join(last))


def _undated(text, styles):
    """A serial run, translated document or institutional publication.
    A later thesis date following a serial run is not a publication year."""
    if not styles or styles[0] not in text:
        return
    title = styles[0]
    prefix, tail = text.split(title, 1)
    if not prefix and (rng := re.match(rf" \(({_MONTH} {_YEAR} [–-] {_MONTH} {_YEAR})\), conservée? ", tail)):
        return dict(title=title, authors=[], year=None, source_period=rng[1])
    date = re.search(rf", ({_YEAR})\.$", tail)
    if not date:
        return
    press = re.search(rf", ([^,]+), {_YEAR}\.$", tail)
    extra = dict(publisher=press[1], source=press[1]) if press else {}
    if not prefix and tail.startswith(", traduction "):
        return dict(title=title, authors=[], year=date[1], **extra)
    head = prefix.removesuffix(", ")
    if not head.isupper() and not re.fullmatch(r"[A-ZÀ-Ý ’'-]{16,} \([^)]+\)", head):
        return
    if len(head.split()) < 4 or not tail.startswith(", "):
        return
    if volume := re.search(r"\bvol\.\s*(\d+)\.", title):
        extra["volume"] = volume[1]
    return dict(title=title, authors=[head], authors_raw=head, year=date[1], **extra)


def _entry(text, styles):
    match = _DATE.fullmatch(text)
    if not match:
        bare = _undated(text, styles)
        return (bare, None) if bare else None
    by, year, edition, body = match.groups()
    pair = _signature(by)
    if not pair or not styles:
        return
    people, key = pair
    info = dict(authors=people, authors_raw=by.removesuffix(" (dir.)"), year=year)
    quoted = re.fullmatch(r"« (.+?) », (.+)", body)
    if quoted:
        title, tail = quoted.groups()
        source = next((s for s in styles if s in tail and len(s) >= 4), None)
        pages = _PAGES.findall(tail)
        if not source or len(pages) != 1:
            return
        info.update(title=title, source=source, pages=pages[0])
        if vol := re.fullmatch(r"(.+?), (\d+) \((\d+)\), (?:\d{4}, )?\d+-\d+\.", tail):
            info.update(volume=vol[2], issue=vol[3])
        if vol := re.search(r", Volume ([IVX]+): ([^,]+),", tail):
            info.update(volume=vol[1], container_title=source + vol[0][:-1])
        if " in " in tail:
            info["container_title"] = source
    elif len(styles) == 1 and body.startswith(styles[0]):
        title = styles[0]
        tail = body[len(title) :]
        if trans := re.match(r"( \[[^\]]+\])", tail):
            title += trans[1]
            tail = tail[trans.end() :]
        press = re.fullmatch(r", [^,]+, ([^,]+)\.", tail)
        if not press:
            return
        info.update(title=title, publisher=press[1], source=press[1])
    else:
        return
    return info, (key, year, edition)


def _restore_hyphens(text, old):
    # Respect evidence for ordinary words split across lines without changing
    # name hyphens, compound words or the directly sourced raw transcription.
    def check(m):
        merged = m[1] + m[2]
        return merged if re.search(rf"(?<!\w){re.escape(merged)}(?!\w)", old) else m[0]

    return re.sub(r"\b([^\W\d_]+)-([^\W\d_]+)\b", check, text)


def _records(a, refs, first, second):
    if len(second) != len(refs) or len({r["uid"] for r in refs}) != len(refs):
        return
    old = {r["uid"]: i for i, r in enumerate(refs)}
    group_list = first + second
    band = groups.Band("source", [(j, "", g, None) for j, g in enumerate(group_list)], None, None, [])
    styles = french_endnotes._italic_runs(a, band)
    if not styles:
        return
    result, index, details, mapping = [], defaultdict(list), [], {}
    for i, lines in enumerate(group_list):
        locations = _read(a, lines)
        text = groups._wrap(lines)
        parsed = _entry(text, styles[i])
        if not locations or not parsed:
            return
        fields, identity = parsed
        point = a.location(lines)
        if i < len(first):
            if point["uid"] in old:
                return
            row = {k: None for k in groups._FIELDS}
            row.update(
                num=None,
                style="authoryear",
                raw=text,
                et_al=False,
                confidence={"level": "mid", "source": _RULE},
            )
        else:
            j = old.get(point["uid"])
            if j is None or j in mapping:
                return
            row = deepcopy(refs[j])
            if _key(row["raw"]) != _key(text) or row["page"] != point["page"] or not identity:
                return
            mapping[j] = i
            for name in ("title", "source", "container_title"):
                if fields.get(name):
                    fields[name] = _restore_hyphens(fields[name], row["raw"])
        prior = row.get("printed_structure") or {}
        if prior:
            if (
                not isinstance(prior, dict)
                or not prior.get("fields")
                or (prior.get("uid"), prior.get("page")) != (row["uid"], row["page"])
            ):
                return
            for name in prior["fields"]:
                if name in fields:
                    if _key(str(row.get(name))) != _key(str(fields[name])):
                        return
                    fields[name] = row[name]
        if identity:
            index[identity].append(i)
        row.update(point, page_end=lines[-1].page, **fields)
        if not prior:
            row["printed_structure"] = dict(
                rule=_RULE,
                version="fr_primary_sources_v1",
                page=point["page"],
                uid=point["uid"],
                fields=sorted(fields),
                source="pdf_with_ocr",
            )
        result.append(row)
        details.append(
            dict(
                index=i,
                section="Sources" if i < len(first) else "Bibliographie",
                locations=locations,
                italics=styles[i],
                fields=sorted(fields),
            )
        )
    if len({r["uid"] for r in result}) != len(result) or len(index) <= len(refs):
        return
    return result, index, details, mapping


def _where(a, span):
    text = span.get("citation_text")
    p = span.get("page")
    offset = span.get("offset")
    raw = span.get("raw")
    if (
        not text
        or not raw
        or not span.get("uid")
        or type(p) is not int
        or not 1 <= p <= a.count
        or not isinstance(offset, (list, tuple))
        or len(offset) != 2
        or not all(type(n) is int for n in offset)
        or offset[0] < 0
        or offset[1] > len(raw)
        or raw[slice(*offset)] != text
    ):
        return
    phrase = _key(text)
    matches = [
        b
        for b in a.ocr(p).get("unified", [])
        if b.get("uid") == span["uid"] and phrase in _key(b.get("main_text"))
    ]
    if len(phrase) < 6 or len(matches) != 1:
        return
    cross = matches[0].get("cross_page") or {}
    prior = ""
    for page in range(p, min(p + 1, a.count) + 1):
        current = _key(" ".join(l.text for l in a.rows(page) if l.y < a.pages[page - 1]["h"] * 0.91))
        if phrase in prior + current:
            if p == page:
                return p, p, span["uid"]
            joined = cross.get("joined") or []
            if not cross.get("spans") or cross.get("pages") != [p, page] or span["uid"] not in joined:
                return
            if phrase not in current:
                return p, page, span["uid"]
            tails = [
                b["uid"]
                for b in a.ocr(page).get("unified", [])
                if b.get("uid") in joined and phrase in _key(b.get("main_text"))
            ]
            if len(tails) == 1:
                return page, page, tails[0]
        prior = current


def _locate(candidates, refs, locator):
    """If an author-year refers to several works, every supplied page must
    fall in exactly one printed interval. No assignment by year alone."""
    if not candidates:
        return
    if len(candidates) == 1 and (not locator or not refs[candidates[0]].get("pages")):
        return list(candidates)
    if not locator:
        return
    intervals = {}
    for i in candidates:
        pages = refs[i].get("pages") or ""
        if not re.fullmatch(r"\d+-\d+", pages):
            return
        intervals[i] = tuple(map(int, pages.split("-")))
    result = []
    for piece in locator.split(", "):
        ends = list(map(int, piece.split("-")))
        matches = [i for i, (lo, hi) in intervals.items() if lo <= ends[0] <= ends[-1] <= hi]
        if len(matches) != 1:
            return
        if matches[0] not in result:
            result.extend(matches)
    return result


def _lookup(text, refs, index):
    text = text.strip().removeprefix("(").removesuffix(")")
    result, failures = [], []
    for chunk in re.split(r"\s*;\s*", text):
        part = re.sub(r"^\*[^*]+\*,\s*", "", chunk)
        m = _CALL.fullmatch(part)
        if not m or re.fullmatch(_MONTH, m["by"], re.I):
            failures.append(dict(reason="not_author_year", quote=chunk))
            continue
        who, year, edition, locator = m.groups()
        key = _key(who)
        choices = index.get((key, year, edition))
        selected = _locate(choices, refs, locator)
        if not selected:
            related = [i for (name, _, _), entries in index.items() if name == key for i in entries]
            failures.append(
                dict(reason="unresolved_work", quote=chunk, author=who, year=year, related=related)
            )
            continue
        result.extend(i for i in selected if i not in result)
    return result, failures


def _links(a, spans, refs, index, mapping, limit, heading):
    primary = {r["uid"]: i for i, r in enumerate(refs[:limit])}
    result, removed, failures, changes, old_to_new, joined = [], [], [], [], [], []
    for j, s in enumerate(spans):
        where = _where(a, s)
        if not where:
            return
        p, end, uid = where
        phrase = s["citation_text"]
        if p != s["page"] or end != p:
            joined.append(dict(old_index=j, page=p, page_end=end, uid=uid, quote=phrase))
        if uid in primary:
            i = primary[uid]
            printed = refs[i]
            # The whole supposed sentence must start this entry, not merely
            # share its date. A UID alone cannot exclude a body citation.
            if (
                p != printed["page"]
                or len(_key(s["raw"])) < 32
                or not _key(printed["raw"]).startswith(_key(s["raw"]))
            ):
                return
            old_to_new.append(None)
            removed.append(dict(old_index=j, page=p, quote=phrase, uid=uid, reference=i))
            continue
        if p >= heading.page or end >= heading.page:
            return
        ids, issues = _lookup(phrase, refs, index)
        previous = [mapping[t["index"]] for t in s.get("linked_refs") or []]
        current = deepcopy(s)
        if (
            issues
            and previous
            and any(
                item["reason"] == "not_author_year" or set(item.get("related", ())).intersection(previous)
                for item in issues
            )
        ):
            # Do not drop an earlier possibly valid target on ambiguous input.
            return
        if issues:
            failures.append(dict(old_index=j, page=p, page_end=end, uid=uid, quote=phrase, items=issues))
        new = [reference_overlap._target(refs[i], i) for i in ids]
        if previous != ids:
            changes.append(
                dict(
                    old_index=j,
                    index=len(result),
                    page=p,
                    page_end=end,
                    quote=phrase,
                    old_remapped=previous,
                    selected=ids,
                )
            )
        if ids != previous or ids:
            current.update(
                linked_refs=new,
                n_candidates=len(ids),
                confidence=("partial" if issues else "exact") if ids else "unlinked",
            )
        old_to_new.append(len(result))
        result.append(current)
    if not removed or not result or not reference_overlap._valid(result, refs):
        return
    return result, dict(
        removed=removed, unresolved=failures, changes=changes, old_span_to_new=old_to_new, cross_page=joined
    )


def _alerts(a, proof, refs, spans):
    """Replace generated stale messages only after accounting for every
    affected span. Keep all other warnings, including missing glyphs."""
    field = a.flags.get(_CITE, "")
    overlap = (a.evidence.get("reference_overlap") or {}).get("unresolved") or []
    moved = ((a.evidence.get("note_roles") or {}).get("separation") or {}).get("unresolved") or []
    addressed = {v["old_index"] for k in ("removed", "changes", "unresolved") for v in proof[k]}
    replaced = []
    for previous, label in ((overlap, "text"), (moved, "quote")):
        if not previous or any(
            item.get("citation") not in addressed
            or spans[item["citation"]]["page"] != item.get("page")
            or spans[item["citation"]]["citation_text"] != item.get(label)
            for item in previous
        ):
            continue
        first = previous[0]
        old = f"第 {first['page']} 页「{first[label]}」等 {len(previous)} 处引文"
        if label == "text":
            old += "旧关联与原刊书目不符。已保留引文和旧关联记录，需核对出处。"
        else:
            old += "原先指向非书目内容，已撤销误连并存档，需核对独立出处。"
        if field.count(old) == 1:
            field = field.replace(old, "").strip()
            replaced.append(old)
    proof["superseded"] = replaced
    if replaced:
        if field:
            a.flags[_CITE] = field
        else:
            a.flags.pop(_CITE, None)
    dates, seen = set(), set()
    for gap in proof["unresolved"]:
        for item in gap["items"]:
            if item["reason"] == "not_author_year":
                dates.update(range(gap["page"], gap["page_end"] + 1))
                continue
            key = (gap["page"], item["quote"])
            if key in seen:
                continue
            seen.add(key)
            msg = f"PDF 第 {gap['page']} 页「{item['quote']}」"
            if len(item["related"]) == 1 and (work := refs[item["related"][0]])["year"] != item["year"]:
                msg += f"与第 {work['page']} 页同署名书目（{work['year']} 年）的年份不同，"
            else:
                msg += "在原刊来源表和书目中未找到唯一对应项，"
            groups._mark(a, _CITE, msg + "未自动关联，需核对。")
    if dates:
        pages = "、".join(str(p) for p in sorted(dates))
        groups._mark(
            a,
            _CITE,
            f"PDF 第 {pages} 页部分引文只给出日期、题名或活动说明，无法确定具体来源。保留正文，需核对出处。",
        )


def apply(a, meta, language):
    if (
        language != "fr"
        or getattr(a, "incomplete_source", False)
        or "primary_sources" in a.evidence
        or meta.get("manual")
        or meta.get("manual_note")
        or meta.get("protected")
        or _FIELDS.intersection(getattr(a, "protected", ()) or ())
        or _FIELDS.intersection(getattr(a, "absences", ()) or ())
    ):
        return
    refs = meta.get("references") or []
    spans = meta.get("citation_spans") or []
    notes = meta.get("footnote_refs") or []
    if (
        len(refs) < 6
        or not spans
        or any(
            not isinstance(o, dict) or reference_overlap._manual(o) or o.get("manual_note")
            for o in (*refs, *spans, *notes)
        )
        or any(
            r.get("num") is not None
            or r.get("style") != "authoryear"
            or not r.get("uid")
            or not r.get("raw")
            or not r.get("page")
            or r.get("source_review")
            for r in refs
        )
        or any(s.get("linked_notes") or s.get("kind") not in ("narrative", "parenthetical") for s in spans)
        or not reference_overlap._valid(spans, refs)
    ):
        return
    sections = _sets(a)
    if not sections:
        return
    headings, first, second = sections
    records = _records(a, refs, first, second)
    if not records:
        return
    after, index, details, mapping = records
    result = _links(a, spans, after, index, mapping, len(first), headings[0])
    if not result:
        return
    updated, changes = result
    proof = dict(
        rule=_RULE,
        headings=[dict(a.location(h), quote=h.text) for h in headings],
        primary_count=len(first),
        bibliography_count=len(second),
        entries=details,
        old_count=len(refs),
        new_count=len(after),
        old_rows={str(i): r for i, r in enumerate(refs)},
        old_to_new=[mapping[j] for j in range(len(refs))],
        old_citations={str(i): s for i, s in enumerate(spans)},
        old_citation_count=len(spans),
        old_flags=deepcopy(a.flags),
        **changes,
    )
    _alerts(a, proof, after, spans)
    meta["references"] = after
    meta["citation_spans"] = updated
    a.evidence["primary_sources"] = proof
    a.changes.update(references=_RULE, citation_spans=_RULE)
