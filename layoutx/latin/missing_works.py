"""Recover omitted French works in a bibliography ending at a proven Notes block."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from copy import deepcopy

from layoutx.ru import header_works as native
from layoutx.ru.reference_overlap import _manual

_RULE = "missing_works"
_SOURCE = "fr_verified_missing_works"
_CITE = "citations_or_footnotes"
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d[a-z]?(?!\d)")
_TRIGGER = re.compile(r"^\([A-ZÀ-Ý][\w'’ -]{1,42}, (?:19|20)\d{2}[a-z]?\)$")
_TITLED = re.compile(r"^(.{2,180}?)\s+\(((?:19|20)\d\d)(?:\s+\[\d{4}\])?\)\s*,\s*(.+)$")
_COLON = re.compile(r"^(.{2,205}?),\s*((?:19|20)\d\d)\s*:\s*(.+)$")
_BARE = re.compile(r"^([^,]{3,65}),\s+(.+)$")
_TOPIC = re.compile(r"(?i)\b(?:espaces numériques|forums? de discussion|listes? de diffusion)\b")
_END = re.compile(r"^(?:ANNEXES?|NOTES|RÉSUMÉS|INDEX)$")
_TAG = re.compile(r"^«\s*(.+?)\s*»")
_POST = re.compile(r"(?i)^\((?:[\w.-]+,\s*)?p\.\s*\d+,\s*\d+\s+\w+,?\s*\d{4}\s+\d+h\d+\)$")
_MONTH = re.compile(
    r"(?i)^\((?:janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre) \d{4}\)$"
)


def _key(text):
    return native._key(text)


def _text(lines):
    """Keep meaningful hyphens in titles and URL segments across line breaks."""
    text = lines[0].text
    for line in lines[1:]:
        space = "" if text.endswith("-") or re.search(r"https?://\S*[./?=&]$", text) else " "
        text += space + line.text
    return text


def _heading(a, page, label, marker):
    matches = [
        j
        for j, t in enumerate(a.rows(page))
        if t.text.strip().upper() == label
        and t.size > 10
        and abs(a.location(t)["box"][1] - marker["box"][1]) < 4
    ]
    return matches[0] if len(matches) == 1 else None


def _witnesses(a, p, text):
    """Count engines, not multiple OCR regions from the same engine."""
    key = _key(text)
    matches = defaultdict(dict)
    for block in a.ocr(p).get("unified") or []:
        if not block.get("uid"):
            continue
        for engine, parts in (block.get("members") or {}).items():
            for part in parts:
                value = _key(part.get("text"))
                if key and key in value:
                    matches[block["uid"]][engine] = (
                        block["uid"],
                        block.get("type"),
                        part.get("cat"),
                        key == value,
                    )
    qualified = [(uid, v) for uid, v in matches.items() if len(v) >= 2]
    if not qualified:
        return {}
    return max(qualified, key=lambda pair: (len(pair[1]), sum(x[3] for x in pair[1].values())))[1]


def _printed(a, p, start, rows):
    text = _text(rows)
    witnesses = _witnesses(a, p, text)
    if not witnesses:
        return
    uid = next(iter(witnesses.values()))[0]
    proof = dict(
        a.location(rows),
        uid=uid,
        quote=text,
        row_start=start,
        row_end=start + len(rows) - 1,
        engines=sorted(witnesses),
        native_rows=[l.text for l in rows],
    )
    return dict(rows=rows, proof=witnesses, text=text, evidence=proof, page=p)


def _groups(a, section):
    first = section.get("bibliography") or {}
    stop = section.get("heading") or {}
    if not all(isinstance(v, dict) and v.get("box") and type(v.get("page")) is int for v in (first, stop)):
        return
    lo, hi = first["page"], stop["page"]
    if not 1 <= lo <= hi <= a.count:
        return
    start = _heading(a, lo, "BIBLIOGRAPHIE", first)
    finish = _heading(a, hi, "NOTES", stop)
    if start is None or finish is None:
        return
    sections = []
    works = []
    resources = []
    appendix = []
    in_appendix = False
    topic = ""
    for p in range(lo, hi + 1):
        page = a.rows(p)
        first_row = start + 1 if p == lo else 0
        last_row = finish if p == hi else len(page)
        info = a.pages[p - 1]
        groups = []
        for j in range(first_row, last_row):
            t = page[j]
            if t.size < 7 or t.y < 0.065 * info["h"] or t.y > 0.9 * info["h"]:
                continue
            if groups:
                prior = groups[-1][1][-1]
                same = (prior.size > 11) == (t.size > 11)
                together = (
                    same and abs(t.x - prior.x) < 8 and 0 < t.y - prior.y < 1.94 * max(t.size, prior.size)
                )
                if together:
                    groups[-1][1].append(t)
                    continue
            groups.append((j, [t]))
        for j, rows in groups:
            raw = _text(rows)
            if _END.match(raw):
                in_appendix = True
                continue
            entry = _printed(a, p, j, rows)
            if not entry:
                return
            if in_appendix:
                appendix.append(entry["evidence"])
            elif rows[0].size > 11:
                topic = raw
                sections.append(entry["evidence"])
            elif _TOPIC.search(topic):
                resources.append(dict(entry["evidence"], section=topic))
            else:
                entry["evidence"]["section"] = topic
                works.append(entry)
    return works, sections, resources, appendix


def _structure(raw):
    if found := _TITLED.match(raw):
        return found[1], found[2], found[3], "parenthetical"
    if found := _COLON.match(raw):
        return found[1], found[2], found[3], "colon"
    found = _BARE.match(raw)
    if not found:
        return
    head, body = found.groups()
    # Exclude a title, an ISSN and an access date from the imprint search.
    tail = re.split(
        r"(?i)\b(?:consulté le|URL\b|disponible en ligne)|;\s*en ligne|https?://", body, maxsplit=1
    )[0]
    tail = re.sub(r"«[^»]*»|\bISSN\s*\d{4}-\d{4}|\[(?:colloque|séminaire)[^]]*\]", "", tail, flags=re.I)
    years = _YEAR.findall(tail)
    if years:
        return head, years[-1], body, "imprint"


def _marked(a, record):
    """A typographic title or source must occur verbatim within this native entry."""
    p = record["page"]
    key = _key(record["text"])
    uid = record["evidence"]["uid"]
    for block in a.ocr(p).get("unified") or []:
        if block.get("uid") != uid:
            continue
        for part in block.get("members", {}).get("dots", []):
            for value in re.findall(r"\*([^*\n]{3,260})\*", part.get("text") or ""):
                if _key(value) in key:
                    yield value.strip()


def _split_fields(a, record):
    raw = record["text"]
    author, year, body, kind = record["structure"]
    parsed = native._parse(a, "fr", record)
    names = [author]
    if kind != "imprint":
        expanded = re.findall(r"[A-ZÀ-Ý][A-ZÀ-Ý'’ -]+?\s+(?:[A-ZÀ-Ý]\.)+", author)
        if len(expanded) > 1 and _key(" ".join(expanded)) == _key(author):
            names = expanded
    elif " & " in author:
        one, two = author.split(" & ", 1)
        if " " in one and " " not in two:
            names = [one, one.split(" ", 1)[0] + " " + two]
    quoted = _TAG.match(body)
    title = quoted[1] if quoted else None
    source = None
    marks = list(_marked(a, record))
    for v in marks:
        if not title and _key(body).startswith(_key(v)):
            title = v
        elif title and _key(v) != _key(title):
            source = v
            break
        elif not title and v in body:
            title = body.split(v, 1)[0].rstrip(" ,")
            source = v
            break
    if not title:
        title = re.split(
            r"(?i),\s*(?:Date publication|Thèse de|Deuxième édition)|\s+\d+\s*p\.?$", body, maxsplit=1
        )[0]
        title = title.rstrip(" ,")
    if not source and quoted:
        rest = body[quoted.end() :].strip(" ,")
        rest = re.sub(r"^\[[^]]*\],\s*", "", rest)
        rest = re.sub(r"^in\s+", "", rest)
        source = re.split(r"\s*\[En ligne\]|,|;\s| n°", rest, maxsplit=1)[0].strip() or None
    if source and source.startswith("Date publication"):
        source = None
    if source and re.search(r"(?i),\s*(?:vol\.|20\d\d/|n°)", source):
        source = re.split(r"(?i),\s*(?:vol\.|20\d\d/|n°)", source, maxsplit=1)[0]
    doi = re.search(r"(?i)(?:doi\.org/|\bDOI\s*:\s*)(10\.\d{4,9}/[^\s<>]+)", raw)
    page = re.search(r"(?i)\bpp?\.\s*(\d+[-–]\d+)", raw)
    volume = re.search(r"(?i)\bvol\.?\s*(\d+)", raw)
    issue = re.search(r"(?i)\bn°\s*(\d+)", raw)
    parsed.update(
        authors_raw=author,
        authors=names,
        year=year,
        title=title,
        source=source,
        lang="fr",
        pages=page[1] if page else None,
        volume=volume[1] if volume else None,
        issue=issue[1] if issue else None,
        doi=doi[1].rstrip(".,") if doi else None,
        style="authoryear",
        num=None,
        confidence={"level": "high", "source": _SOURCE},
    )
    return parsed


def _align(a, chunks, refs):
    """Every old value is accounted for by one or two full consecutive printed works."""
    native_keys = [_key(x["text"]) for x in chunks]
    if len(set(native_keys)) != len(native_keys):
        return
    by_key = {k: i for i, k in enumerate(native_keys)}
    mapping = {}
    owners = {}
    split = {}
    for old, ref in enumerate(refs):
        key = _key(ref["raw"])
        match = by_key.get(key)
        if match is not None and chunks[match]["page"] == ref["page"] and match not in owners:
            mapping[old] = [match]
            owners[match] = old
            continue
        pairs = [
            i
            for i in range(len(chunks) - 1)
            if chunks[i]["page"] == ref["page"] and native_keys[i] + native_keys[i + 1] == key
        ]
        if len(pairs) != 1:
            return
        head = pairs[0]
        mapping[old] = [head, head + 1]
        split[old] = [head, head + 1]
    final = []
    additions = []
    for n, c in enumerate(chunks):
        fields = _structure(c["text"])
        if not fields:
            return
        c["structure"] = fields
        if n in owners:
            final.append(refs[owners[n]])
        else:
            entry = _split_fields(a, c)
            if not entry.get("title") or not entry.get("year") or not entry.get("authors"):
                return
            final.append(entry)
            additions.append(dict(index=n, **c["evidence"]))
    if not additions:
        return
    return final, mapping, split, additions


def _pairs(label):
    """Extract one or several literal author, year pairs from a printed parenthesis."""
    text = label.strip()
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1]
    text = re.sub(r"\s+\(((?:19|20)\d{2})\)$", r", \1", text)
    text = re.sub(r"(?i)^(?:conjecture de|par exemple)\s+", "", text)
    text = re.sub(r"(?i),\s*pp?\.\s*\d+([-–]\d+)?$", "", text)
    if re.search(r"[\[\]()«»;:]", text):
        return []
    result = []
    lead = ""
    for token in text.split(","):
        value = token.replace("*", "").strip()
        if _YEAR.fullmatch(value):
            if not lead:
                return []
            result.append((lead, value))
        else:
            lead = re.sub(r"\s+et al\.?$", "", value, flags=re.I)
    return result


def _surname(head, kind):
    if kind == "imprint":
        return head.split()[0]
    return re.split(r"\s+[A-ZÀ-Ý](?:-[A-ZÀ-Ý])?\.|,\s+", head, maxsplit=1)[0]


def _match(name, year, records, context):
    lead, *others = [s.strip() for s in name.split("&")]
    key = _key(lead)
    choices = []
    for j, c in enumerate(records):
        head, date, body, kind = c["structure"]
        if date[:4] != year[:4]:
            continue
        author = _key(_surname(head, kind))
        if key == author and all(_key(v) in _key(head) for v in others):
            choices.append((j, "author_year"))
        elif len(key) >= 6 and _key(head).endswith(key) and not others:
            choices.append((j, "coauthor_year"))
        elif kind == "colon" and not others:
            initials = "".join(w[0] for w in re.findall(r"[A-ZÀ-Ý][a-zà-ÿ]{2,}", head))
            if len(key) >= 3 and lead.isupper() and key == _key(initials):
                choices.append((j, "institution_initials"))
            elif len(lead.split()) >= 2 and key == _key(body.split(":", 1)[0]):
                choices.append((j, "title_year"))
    if len(choices) == 1 and len(year) == 4:
        return choices[0]
    titled = []
    for j, _ in choices:
        title = _TAG.match(records[j]["structure"][2])
        if title and len(_key(title[1])) > 16 and _key(title[1]) in context:
            titled.append((j, "quoted_title_year"))
    if len(titled) == 1:
        return titled[0]


def _body(a, span, count, ordinal):
    literal = span["citation_text"]
    key = _key(literal)
    page = span["page"]
    for p in (page, page + 1):
        if p > a.count:
            continue
        rows = a.rows(p)
        text = ""
        owners = []
        for j, t in enumerate(rows):
            fragment = _key(t.text)
            text += fragment
            owners.extend([j] * len(fragment))
        sites = [m.start() for m in re.finditer(re.escape(key), text)]
        if not sites:
            continue
        if len(sites) == 1:
            start = sites[0]
        elif len(sites) == count and ordinal < count:
            start = sites[ordinal]
        else:
            sentence = _key(span.get("sentence"))
            if not sentence or text.count(sentence) != 1 or sentence.count(key) != 1:
                return
            start = text.index(sentence) + sentence.index(key)
        lines = rows[owners[start] : owners[start + len(key) - 1] + 1]
        witnesses = _witnesses(a, p, literal)
        if not witnesses:
            return
        proof = dict(
            a.location(lines), quote=literal, engines=sorted(witnesses), native_rows=[l.text for l in lines]
        )
        return proof, text[max(0, start - 255) : start]


def _source(i, refs):
    return dict(index=i, num=refs[i].get("num"), uid=refs[i].get("uid"))


def _previous(problems):
    pages = "、".join(map(str, sorted({t["page"] for t in problems})))
    notes = "、".join(map(str, sorted({t["note_page"] for t in problems})))
    return (
        f"PDF 第 {pages} 页「{problems[0]['quote']}」等 {len(problems)} 处原指向第 {notes} 页注释，"
        "正文引文与该注上标或出处未能对应。已保留引文和旧关联记录，需核对。"
    )


def _diagnose(name, year, records, appendix):
    if any(_key(name + year) in _key(v["quote"]) for v in appendix):
        return "仅见附录中的调查链接，未列独立书目"
    found = []
    for c in records:
        head, date, body, kind = c["structure"]
        if _key(name) in _key(head):
            found.append(date)
    if found and year not in found:
        return "书目中该署名涉及的年份为 " + "、".join(sorted(set(found))) + "，与引文不符"
    return "未找到署名和年份能同时对应的独立书目"


def _repair(a, spans, refs, mapping, records, appendix, problems):
    updated = deepcopy(spans)
    affected = {v["index"] for v in problems}
    counts = Counter((s["page"], _key(s.get("citation_text"))) for s in spans)
    seen = Counter()
    proof = []
    review = []
    for j, span in enumerate(updated):
        label = span.get("citation_text") or ""
        k = (span["page"], _key(label))
        ordinal = seen[k]
        seen[k] += 1
        old = [v["index"] for v in span.get("linked_refs") or ()]
        multi = any(len(mapping[i]) > 1 for i in old)
        for field in ("linked_refs", "candidate_refs"):
            if not span.get(field):
                continue
            if field == "candidate_refs" and any(len(mapping[v["index"]]) > 1 for v in span[field]):
                return
            span[field] = [{**t, **_source(mapping[t["index"]][0], refs)} for t in span[field]]
        if (
            not label
            or not span.get("year")
            or span.get("linked_notes")
            or (not multi and j not in affected and span.get("confidence") == "exact")
        ):
            if multi:
                return
            continue
        body = _body(a, span, counts[k], ordinal)
        if not body:
            if multi or j in affected:
                return
            continue
        evidence, context = body
        targets = []
        reason = ""
        basis = []
        pairs = _pairs(label)
        if _POST.fullmatch(label):
            reason = "论坛帖子页码和发帖时间未对应到独立出版物"
            basis.append("forum_post")
        elif _MONTH.fullmatch(label):
            basis.append("calendar_month")
        elif pairs:
            for name, year in pairs:
                match = _match(name, year, records, context)
                if not match:
                    if len(pairs) > 1:
                        return
                    if not multi and len(old) == 1 and j not in affected:
                        entry = records[mapping[old[0]][0]]
                        head, date, _, kind = entry["structure"]
                        if date == year and _key(_surname(head, kind)) in _key(label):
                            targets = [mapping[old[0]][0]]
                            break
                    reason = _diagnose(name, year, records, appendix)
                    basis.append("ambiguous")
                    if len(old) == 1 and not multi:
                        index = mapping[old[0]][0]
                        head, date, _, kind = records[index]["structure"]
                        actual = _key(_surname(head, kind))
                        key = _key(name)
                        if (
                            date == year
                            and len(key) >= 5
                            and len(actual) == len(key)
                            and any(
                                key[:i] + key[i : i + 2][::-1] + key[i + 2 :] == actual
                                for i in range(len(key) - 1)
                            )
                        ):
                            targets = [index]
                            reason = f"正文署名与书目「{_surname(head, kind)}」拼写不同，保留原关联待核"
                    break
                index, why = match
                targets.append(index)
                basis.append(why)
        else:
            if multi or j in affected:
                return
            continue
        if not reason and not multi and j not in affected and targets == [mapping[i][0] for i in old]:
            continue
        if span.get("candidate_refs"):
            return
        if reason:
            review.append(dict(index=j, reason=reason, basis=basis, **evidence))
        if evidence["page"] != span["page"]:
            span.update(page=evidence["page"], uid=evidence["uid"])
        span["linked_refs"] = [_source(i, refs) for i in targets]
        span["n_candidates"] = len(targets)
        span["confidence"] = ("partial" if reason else "exact") if targets else "unlinked"
        proof.append(dict(index=j, indices=targets, reason=reason, basis=basis, **evidence))
    if not affected.issubset({row["index"] for row in proof}):
        return
    return updated, proof, review


def _report(a, spans, records, refs, first):
    """An institutional report can be cited by title, location and year range."""
    candidates = [
        (j, r)
        for j, r in enumerate(records)
        if "rapport" in _key(r["text"]) and re.search(r"\b20\d{2}/20\d{2}\b", r["text"])
    ]
    if not candidates:
        return
    for p in range(max(1, getattr(a, "article_start", 1) or 1), first):
        rows = a.rows(p)
        for k, t in enumerate(rows):
            if not re.search(r"\(Rapport\b", t.text, re.I):
                continue
            block = rows[k : k + 2]
            text = " ".join(l.text for l in block)
            found = re.search(r"\(Rapport [^()]{18,150}?\b(20\d{2}/20\d{2})\)", text, re.I)
            if not found or any(_key(found[0]) == _key(s.get("citation_text")) for s in spans):
                continue
            words = lambda s: {_key(w) for w in re.findall(r"[^\W\d_]{4,}", s)}
            title = words(found[0])
            yes = [
                (j, r)
                for j, r in candidates
                if found[1] in r["text"]
                and len(title) >= 6
                and title.issubset(words(r["text"]))
                and len(words(r["structure"][0]) & title) >= 2
            ]
            if len(yes) != 1 or not (votes := _witnesses(a, p, found[0])):
                continue
            j, record = yes[0]
            uid = next(iter(votes.values()))[0]
            author, year, _, _ = record["structure"]
            if year != found[1][-4:]:
                continue
            evidence = dict(
                a.location(block),
                uid=uid,
                quote=found[0],
                engines=sorted(votes),
                native_rows=[row.text for row in block],
            )
            span = dict(
                page=p,
                uid=uid,
                kind="parenthetical",
                citation_text=found[0],
                sentence=text,
                raw=text,
                offset=[found.start(), found.end()],
                authors=[author],
                year=year,
                n_candidates=1,
                confidence="exact",
                linked_refs=[_source(j, refs)],
            )
            return span, evidence


def _review_text(items):
    if not items:
        return ""
    groups = defaultdict(list)
    for entry in items:
        key = "论坛原帖" if "forum_post" in entry["basis"] else entry["quote"]
        groups[key, entry["reason"]].append(entry["page"])
    lines = []
    for (label, why), pages in groups.items():
        numbers = "、".join(map(str, sorted(set(pages))))
        if label == "论坛原帖":
            lines.append(f"第 {numbers} 页共 {len(pages)} 处{why}，已保留原帖定位。")
        else:
            lines.append(f"第 {numbers} 页「{label}」{why}。")
    return " ".join(lines) + " 请核对引文出处。"


def apply(a, meta, language):
    """Preserve the previous endnote audit and update only proved bibliography links."""
    section = a.evidence.get("endnote_groups") or {}
    errors = section.get("unresolved") or []
    if (
        language != "fr"
        or _RULE in a.evidence
        or not errors
        or not section.get("bibliography")
        or not any(_TRIGGER.fullmatch(v.get("quote") or "") for v in errors)
        or "references" in a.flags
        or "references" in a.absences
        or meta.get("manual")
        or meta.get("manual_note")
        or meta.get("protected")
        or getattr(a, "incomplete_source", False)
        or native._PROTECTED.intersection(getattr(a, "protected", ()) or ())
    ):
        return
    refs = meta.get("references") or []
    spans = meta.get("citation_spans") or []
    notes = meta.get("footnote_refs") or []
    if (
        len(refs) < 3
        or not spans
        or any(not isinstance(v, dict) or _manual(v) or v.get("manual_note") for v in (*refs, *spans, *notes))
        or any(v.get("num") is not None or not v.get("raw") or not v.get("page") for v in refs)
        or any(type(s.get("page")) is not int or not 1 <= s["page"] <= a.count for s in spans)
        or not native._valid(spans, refs)
        or not native._valid([{"linked_refs": s.get("linked_notes")} for s in spans], notes)
    ):
        return
    for error in errors:
        index = error.get("index")
        if (
            type(index) is not int
            or not 0 <= index < len(spans)
            or not error.get("note_page")
            or error["quote"] != spans[index].get("citation_text")
            or error.get("page") != spans[index].get("page")
        ):
            return
    original = _groups(a, section)
    if not original:
        return
    records, topics, resources, appendix = original
    aligned = _align(a, records, refs)
    if not aligned:
        return
    final, mapping, split, added = aligned
    result = _repair(a, spans, final, mapping, records, appendix, errors)
    if not result:
        return
    updated, proof, review = result
    if not any(updated[v["index"]].get("linked_refs") for v in errors):
        return
    supplement = _report(a, updated, records, final, section["bibliography"]["page"])
    if supplement:
        item, evidence = supplement
        proof.append(
            dict(
                index=len(updated),
                indices=[item["linked_refs"][0]["index"]],
                reason="",
                basis=["printed_report_title"],
                **evidence,
            )
        )
        updated.append(item)
    if not native._valid(updated, final):
        return
    if any(s.get("linked_notes") != t.get("linked_notes") for s, t in zip(spans, updated)):
        return
    previous = a.flags.get(_CITE, "")
    baseline = previous.replace(_previous(errors), "").strip()
    review_text = _review_text(review)
    mark = " ".join(v for v in (baseline, review_text) if v)
    evidence = dict(
        rule=_SOURCE,
        old_count=len(refs),
        new_count=len(final),
        old_span_count=len(spans),
        old_to_new=[mapping[j][0] if len(mapping[j]) == 1 else None for j in range(len(refs))],
        split_targets={str(j): v for j, v in split.items()},
        old_rows={str(j): refs[j] for j in split},
        old_citations={str(j): spans[j] for j in range(len(spans)) if spans[j] != updated[j]},
        old_mark=previous,
        sections=topics,
        reference_works=added,
        resources=resources,
        resolved_indices=[e["index"] for e in errors if updated[e["index"]].get("linked_refs")],
        appendix=appendix,
        body=proof,
        unresolved=review,
    )
    if mark:
        a.flags[_CITE] = mark
    elif previous:
        a.flags.pop(_CITE, None)
    meta["references"] = final
    meta["citation_spans"] = updated
    a.changes["references"] = _SOURCE
    a.changes["citation_spans"] = _SOURCE
    a.evidence[_RULE] = evidence
