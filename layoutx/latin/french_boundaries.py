"""Separate successive journal articles only with direct cover, byline and folio proof.

If two signed parts reset their numbering under the same main title, record
both openings and leave their shared bibliographic scope for review.
"""

from __future__ import annotations

from copy import deepcopy
import re
import unicodedata

from layoutx.ru import reference_overlap
from layoutx.ru.bibliography import _FIELDS


def _key(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKD", (text or "").casefold()))


def _text(field):
    return str((field.get("value") if isinstance(field, dict) else field) or "")


def _quote(a, rows):
    return dict(a.location(rows), quote=" ".join(l.text for l in rows)[:300])


def _flag(a, field, value):
    previous = a.flags.get(field, "")
    if value not in previous:
        a.flags[field] = (previous + " " + value).strip()


def _parts(a, meta, openings):
    if len(openings) != 2:
        return
    proof = []
    for pos, (p, idx) in enumerate(openings, 1):
        rows = a.rows(p)
        if idx < 4 or p >= a.count:
            return
        shared, part, label, author, abstract = rows[idx - 4 : idx + 1]
        top = _key(shared.text)
        number = [l for l in rows if l.y > 0.9 * a.pages[p - 1]["h"] and l.text == "1"]
        if (
            len(number) != 1
            or part.text != str(pos)
            or not re.match(r"(?i)^(?:[èe]re|[èe]me) partie\s*:", label.text)
            or len(top) < 12
            or not _key(_text(meta.get("title"))).startswith(top)
            or not any(_key(x.get("name")) == _key(author.text) for x in meta.get("authors") or [])
        ):
            return
        if pos == 2 and (
            _key(proof[0]["subtitle"]["quote"]) == _key(label.text)
            or _key(proof[0]["author"]["quote"]) != _key(author.text)
        ):
            return
        notes = [
            n for n in meta.get("footnote_refs") or [] if n.get("page") == p + 1 and str(n.get("num")) == "1"
        ]
        if len(notes) != 1 or len(notes[0].get("raw") or "") < 28:
            return
        nrows = [
            l
            for l in a.rows(p + 1)
            if l.text.startswith("1. ") and _key(l.text).startswith("1" + _key(notes[0]["raw"])[:20])
        ]
        if len(nrows) != 1:
            return
        summary = [abstract]
        for line in rows[idx + 1 :]:
            if abs(line.size - abstract.size) > 0.5 or not 0 < line.y - summary[-1].y < 2.4 * abstract.size:
                break
            summary.append(line)
        proof.append(
            dict(
                page=p,
                part=pos,
                title=_quote(a, [shared]),
                subtitle=_quote(a, [part, label]),
                author=_quote(a, [author]),
                abstract=dict(_quote(a, summary), quote=" ".join(l.text for l in summary)),
                folio=_quote(a, number),
                first_note=_quote(a, nrows),
            )
        )
    if _key(proof[0]["title"]["quote"]) != _key(proof[1]["title"]["quote"]):
        return
    first, second = [d["page"] for d in proof]
    proof[0]["page_end"] = second - 1
    proof[1]["page_end"] = a.count
    a.evidence["article_parts"] = dict(rule="fr_separate_numbered_parts", parts=proof)
    _flag(
        a,
        "pages",
        f"PDF 第 {first}、{second} 页分别标明第一、第二部分，同一作者、主标题，"
        "副标题与摘要不同，内页及脚注均重新编号。所印页段属于哪一部分尚不能确定，"
        "两部分内容和引注均保留，需核对收录范围。",
    )


def _front(a, p, idx):
    rows = a.rows(p)
    candidates = [i for i, l in enumerate(rows[:idx]) if _key(l.text) in ("recherche", "articleoriginal")]
    if len(candidates) != 1 or not any(_key(l.text).startswith("motscles") for l in rows[idx + 1 :]):
        return
    start = candidates[0] + 1
    end = start
    while end < idx and rows[end].size >= 13:
        end += 1
    title = rows[start:end]
    if not title or end >= idx or len(" ".join(l.text for l in title)) < 35:
        return
    byline = [rows[end]]
    if rows[end].text.endswith(","):
        byline.extend(rows[end + 1 : end + 2])
    if not re.search(r"[a-zà-ÿ]\d", byline[0].text) or "," not in byline[0].text:
        return
    return title, byline, rows[idx]


_FOLIO = re.compile(r"(?i)^Page\s*\|\s*(\d{1,4})$")
_REFS = re.compile(r"(?i)^\d+\.\s+R[ée]f[ée]rences(?: bibliographiques)?$")
_ITEM = re.compile(r"^([1-9]\d{0,2})\.\s+")
_CALL = re.compile(r"\(([1-9]\d{0,2}(?:,\s*[1-9]\d{0,2})*)\)")


def _folio(a, p):
    hits = [
        (int(m[1]), l) for l in a.rows(p) if l.y > 0.85 * a.pages[p - 1]["h"] and (m := _FOLIO.match(l.text))
    ]
    return hits[0] if len(hits) == 1 else None


def _scope(a, m, openings):
    if len(openings) != 2 or openings[0][0] != 2:
        return
    cover = a.rows(1)
    cover_text = " ".join(l.text for l in cover)
    if not re.search(r"(?i)HAL Id\s*:", cover_text) or not re.search(r"(?i)To cite this version", cover_text):
        return
    old = re.fullmatch(r"(\d+)\s*[-–]\s*(\d+)", _text(m.get("pages")))
    if not old or not re.search(rf"(?i)\bpp\.\s*{old[1]}\s*[-–]\s*{old[2]}\b", cover_text):
        return
    fronts = [_front(a, *opening) for opening in openings]
    if not all(fronts):
        return
    low, high = int(old[1]), int(old[2])
    first, second = openings[0][0], openings[1][0]
    end = second - 1
    stamps = {}
    for p in [*range(first, second + 1), a.count]:
        stamp = _folio(a, p)
        if not stamp or stamp[0] != (high if p == a.count else low + p - first):
            return
        stamps[p] = stamp
    if high <= stamps[second][0] or a.count - second < 3:
        return
    subjects = [_key(" ".join(l.text for l in title)) for title, _, _ in fronts]
    title = _key(_text(m.get("title")))
    if (
        subjects[0] != title
        or title not in _key(cover_text)
        or subjects[1] in _key(cover_text)
        or subjects[1][:30] == title[:30]
    ):
        return
    writers = [_key(" ".join(l.text for l in byline)) for _, byline, _ in fronts]
    people = [x.get("name") or "" for x in m.get("authors") or []]
    if len(people) < 2:
        return
    close = a.rows(end)
    signed = [l for l in close if _key(l.text).startswith("contributiondesauteurs")]
    if len(signed) != 1 or not any(_key(l.text).startswith("remerciements") for l in close):
        return
    for name in people:
        keys = [_key(x) for x in name.split() if len(_key(x)) > 2]
        if (
            len(keys) < 2
            or not all(k in writers[0] and k in _key(cover_text) for k in keys)
            or keys[-1] not in _key(signed[0].text)
            or keys[-1] in writers[1]
        ):
            return
    later = [l for p in range(second, a.count + 1) for l in a.rows(p) if _REFS.match(l.text)]
    if len(later) != 1:
        return
    refs = m.get("references") or []
    spans = m.get("citation_spans") or []
    if not refs or any(not r.get("page") or r["page"] < later[0].page for r in refs):
        return
    if not spans or not any(s.get("page", 0) <= end and s.get("linked_refs") for s in spans):
        return
    return dict(
        first=first,
        end=end,
        second=second,
        fronts=fronts,
        signed=signed,
        stamps=stamps,
        next_bibliography=later,
        old_span=old[0],
    )


def _content(a, first, end):
    return [
        l
        for p in range(first, end + 1)
        for l in a.rows(p)
        if 0.1 * a.pages[p - 1]["h"] <= l.y <= 0.87 * a.pages[p - 1]["h"]
    ]


def _references_region(rows):
    heads = [i for i, l in enumerate(rows) if _REFS.match(l.text)]
    stop = [i for i, l in enumerate(rows) if re.fullmatch(r"(?i)\d+\.\s+annexes?", l.text)]
    intro = [i for i, l in enumerate(rows) if re.fullmatch(r"(?i)1\.\s+introduction", l.text)]
    if len(heads) != 1 or len(stop) != 1 or len(intro) != 1 or not intro[0] < heads[0] < stop[0]:
        return
    section = rows[heads[0] + 1 : stop[0]]
    items = [(i, int(m[1])) for i, l in enumerate(section) if (m := _ITEM.match(l.text))]
    if len(items) < 4 or items[0][0] or [t for _, t in items] != list(range(1, len(items) + 1)):
        return
    groups = []
    for j, (idx, num) in enumerate(items):
        end = items[j + 1][0] if j + 1 < len(items) else len(section)
        group = section[idx:end]
        if (
            abs(group[0].x - section[0].x) > 5
            or group[-1].page - group[0].page > 1
            or any(abs(l.size - section[0].size) > 0.5 for l in group)
        ):
            return
        groups.append(group)
    return rows[intro[0] + 1 : heads[0]], rows[heads[0]], groups, rows[stop[0]]


def _unwrap(rows):
    out = ""
    for l in rows:
        # The URLs in these journal pages use actual hyphens at line breaks.
        if out.endswith("-") and re.search(r"https?://\S+$", out):
            out += l.text
        else:
            out = (out + " " + l.text).strip()
    return out


def _fields(raw):
    """Only recognize publication dates, never dates of access or years from URLs."""
    values = {k: None for k in _FIELDS}
    values.update(authors=[], et_al=False)
    clean = _ITEM.sub("", raw)
    doi = re.search(r"(?i)(?:doi\.org/|doi\s*:\s*)(10\.\d{4,9}/[^\s]+)", clean)
    if doi:
        values["doi"] = doi[1].rstrip(".")
    text = re.split(r"(?i)\s*(?:\[En ligne\]|DOI\s*:|https?://)", clean, maxsplit=1)[0].rstrip(". ")
    first, _, rest = text.partition(". ")
    by = None
    medical = re.fullmatch(
        r"([^.!?]+)\. (.{10,}?)\. ([^.!?]{2,105})\. "
        r"((?:19|20)\d\d)(?: [A-Za-z]{3,9}(?: \d\d?)?)?"
        r"(?:;(\d+)(?:\((\d+)\))?:(\d+(?:[-–]\d+)?))?",
        text,
    )
    if medical and re.search(r"\b[A-Z]{1,5}(?:,|$)", medical[1]):
        by, title, source, year, volume, issue, pages = medical.groups()
        values.update(title=title, source=source, year=year, volume=volume, issue=issue, pages=pages)
    elif book := re.match(r"^(.+?) \(((?:19|20)\d\d)\)\. (.+)\. ([^.,]{2,35})$", text):
        by = book[1]
        values.update(year=book[2], title=book[3], source=book[4])
    elif journal := re.fullmatch(
        r"([^.!?]+)\. (.+?)\. (.+?) ((?:19|20)\d\d), Issue (\d+)\. Art\. No\.: \w+", text
    ):
        by, title, source, year, issue = journal.groups()
        values.update(title=title, source=source, year=year, issue=issue)
    elif chapter := re.match(r"(.+?)\. (.+?) In: (.+?), (\d+), ((?:19|20)\d\d)\..+ pp\. (\d+[-–]\d+)", text):
        by, title, source, volume, year, pages = chapter.groups()
        values.update(title=title, source=source, volume=volume, year=year, pages=pages)
    elif paper := re.fullmatch(r"(.+?)\. (.+?), Vol\. (\d+), No (\d+)", text):
        title, source, volume, issue = paper.groups()
        values.update(title=title, source=source, volume=volume, issue=issue)
    elif report := re.fullmatch(r"(.+?)\. (Rapport [A-Z]{2,10})\. (.+) (\d+[-–]\d+)", text):
        by, source, title, pages = report.groups()
        values.update(title=title, source=source, pages=pages)
    elif text.startswith("Circulaire "):
        values["title"] = text
        years = set(re.findall(r"\b(?:19|20)\d\d\b", text))
        if len(years) == 1:
            values["year"] = years.pop()
    elif re.match(r"^(Mission|Organisation|Haute Autorité|Fédération)\b", first) and rest:
        by = first
        if date := re.fullmatch(r"\d\d? [a-zà-ÿ]+ ((?:19|20)\d\d)", rest):
            values["year"] = date[1]
        elif dated := re.fullmatch(r"(.+), ((?:19|20)\d\d)", rest):
            values.update(title=dated[1], year=dated[2])
        else:
            values["title"] = rest
    if by:
        values["authors_raw"] = by
        if re.search(r", [A-Z]\.", by):
            values["authors"] = re.split(r"(?<=\.)(?:, | & )", by)
        elif re.search(r"\b[A-Z]{1,5}(?:,|$)", by):
            values["authors"] = by.split(", ")
        else:
            values["authors"] = [by]
    return values


def _read_ref(a, group, number):
    raw = _unwrap(group)
    if len(raw) < 45 or not raw.startswith(f"{number}. "):
        return
    places = []
    for p in sorted({l.page for l in group}):
        section = [l for l in group if l.page == p]
        key = _key(_unwrap(section))[:30]
        blocks = [b for b in a.ocr(p).get("unified", []) if b.get("uid") and key in _key(b.get("main_text"))]
        if len(key) < 18 or len(blocks) != 1:
            return
        places.append(dict(a.location(section), uid=blocks[0]["uid"]))
    entry = dict(
        places[0],
        raw=raw,
        num=number,
        style="numbered",
        page_end=group[-1].page,
        confidence=dict(level="mid", source="fr_verified_article_bibliography"),
        **_fields(raw),
    )
    return entry, places


def _ocr_hit(a, p, raw, start, end):
    # Compare the actual parenthesis and its immediate words, since many
    # OCR blocks encompass entire columns, headings or more than one page.
    span = raw[start:end]
    key = _key(raw[max(0, start - 23) : min(len(raw), end + 23)])
    candidates = []
    for block in a.ocr(p).get("unified", []):
        text = block.get("main_text") or ""
        if not block.get("uid") or span not in text:
            continue
        if key in _key(text):
            candidates.append(block["uid"])
    return candidates[0] if len(candidates) == 1 else None


def _calls(a, body, references, originals):
    pending = list(originals)
    hits, seen, rows = [], [], []
    for j, l in enumerate(body):
        if len(re.findall(r"[A-Za-zÀ-ÿ]", l.text)) < 12:
            continue  # numeric tables
        for token in _CALL.finditer(l.text):
            numbers = [int(x) for x in token[1].split(",")]
            if any(v > len(references) for v in numbers):
                return
            uid = _ocr_hit(a, l.page, l.text, token.start(), token.end())
            if not uid:
                return
            links = [reference_overlap._target(references[v - 1], v - 1) for v in numbers]
            candidates = [
                s
                for s in pending
                if s.get("page") == l.page
                and s.get("uid") == uid
                and s.get("kind") == "numeric"
                and s.get("citation_text") == token[0]
            ]
            if len(candidates) > 1:
                return
            if candidates:
                old = candidates[0]
                pending.remove(old)
                span = deepcopy(old)
                if not span.get("offset") or span["raw"][slice(*span["offset"])] != token[0]:
                    return
            else:
                lines = [k for k in body[max(0, j - 8) : j] if k.page in (l.page, l.page - 1)]
                left = " ".join([k.text for k in lines] + [l.text[: token.start()]]).lstrip()
                right = " ".join(
                    [l.text[token.end() :]]
                    + [k.text for k in body[j + 1 : j + 9] if k.page in (l.page, l.page + 1)]
                ).rstrip()
                left = re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ý])", left)[-1]
                right = re.split(r"(?<=[.!?])\s*(?=[A-ZÀ-Ý])", right)[0]
                raw = left + token[0] + right
                span = dict(
                    page=l.page,
                    uid=uid,
                    kind="numeric",
                    raw=raw,
                    sentence=raw,
                    citation_text=token[0],
                    offset=[len(left), len(left) + len(token[0])],
                    authors=[],
                    year=None,
                )
            span.update(linked_refs=links, n_candidates=len(links), confidence="exact")
            hits.append(span)
            rows.append(l)
            seen += numbers
    if pending or list(dict.fromkeys(seen)) != list(range(1, len(references) + 1)):
        return
    if not reference_overlap._valid(hits, references):
        return
    return hits, rows


def _store(a, meta, scope, heading, groups, refs, ref_places, calls, call_rows, appendix):
    first, end, second = scope["first"], scope["end"], scope["second"]
    stamps = scope["stamps"]
    original = meta.get("citation_spans") or []
    rule = "fr_verified_first_article"
    fields = ("pages", "references", "citation_spans")
    old_flags = deepcopy(a.flags)
    previous = dict(
        fields={k: deepcopy(meta.get(k)) for k in (*fields, "footnote_ref_validation")},
        first_page=getattr(a, "article_start", None),
        last_page=getattr(a, "article_end", None) or a.count,
        evidence={k: deepcopy(a.evidence[k]) for k in (*fields, "article_pages") if k in a.evidence},
    )
    marks = [dict(_quote(a, [line]), number=num) for num, line in stamps.values()]
    proof = dict(
        rule=rule,
        page=first,
        page_end=end,
        previous=previous,
        cover_span=scope["old_span"],
        fronts=[
            dict(title=_quote(a, title), byline=_quote(a, authors), abstract=_quote(a, [summary]))
            for title, authors, summary in scope["fronts"]
        ],
        signed=_quote(a, scope["signed"]),
        folios=marks,
        bibliography=_quote(a, [heading]),
        reference_locations=ref_places,
        appendix=_quote(a, [appendix]),
        next_bibliography=_quote(a, scope["next_bibliography"]),
        calls=[
            dict(_quote(a, [line]), uid=s["uid"], citation=s["citation_text"])
            for line, s in zip(call_rows, calls)
        ],
        kept_call_indices=[i for i, c in enumerate(original) if first <= c["page"] <= end],
    )
    a.evidence["article_boundary"] = proof
    a.article_start, a.article_end = first, end
    span = f"{stamps[first][0]}-{stamps[end][0]}"
    a.set(meta, "pages", span, [stamps[first][1], stamps[end][1]], rule)
    a.evidence["article_pages"] = dict(
        rule=rule, page=first, page_end=end, quote=span, folios=[v for v in marks if v["page"] <= end]
    )
    a.set(meta, "references", refs, [heading, *groups[0], groups[-1][-1]], rule)
    a.set(meta, "citation_spans", calls, call_rows, rule)
    if isinstance(meta.get("footnote_ref_validation"), dict):
        meta["footnote_ref_validation"]["region_excluded_ref_pages"] = sorted(
            {l.page for group in groups for l in group}
        )
        meta["footnote_ref_validation"]["candidate_blocks"] = len(meta.get("footnote_refs") or [])
    a.flags.update(old_flags)
    _flag(
        a,
        "pages",
        f"PDF 第 1 页 HAL 标注 {scope['old_span']}，覆盖两篇。所引题名、署名与第 {first} 页相符，"
        f"第 {end} 页有署名贡献及致谢，第 {second} 页已换题名、作者和摘要。"
        f"现按首篇连续印刷页码 {span} 及第 {heading.page}–{groups[-1][-1].page} 页的 {len(refs)} 条书目"
        "重建引文关联。旧跨篇记录已存档，页段冲突需核对。",
    )


def apply(a, meta, language):
    if (
        language != "fr"
        or getattr(a, "incomplete_source", False)
        or a.count < 7
        or "article_boundary" in a.evidence
        or "article_parts" in a.evidence
    ):
        return
    first = getattr(a, "article_start", None) or 1
    last = getattr(a, "article_end", None) or a.count
    if first > 2 or last != a.count:
        return
    openings = [
        (p, i)
        for p, page in enumerate(a.pages[: a.count], 1)
        for i, row in enumerate(page["lines"][:28])
        if row[1] < 0.56 * page["h"] and re.match(r"(?i)^r[ée]sum[ée]\s*:", row[-1])
    ]
    if len(openings) != 2 or openings[1][0] - openings[0][0] < 3:
        return
    if openings[0][0] == 1:
        _parts(a, meta, openings)
        return
    refs = meta.get("references") or []
    spans = meta.get("citation_spans") or []
    if (
        meta.get("footnote_refs")
        or any(c.get("linked_notes") or not c.get("page") for c in spans)
        or any(reference_overlap._manual(x) or x.get("source_review") for x in refs + spans)
        or not reference_overlap._valid(spans, refs)
    ):
        return
    scope = _scope(a, meta, openings)
    if not scope:
        return
    first, end = scope["first"], scope["end"]
    region = _references_region(_content(a, first, end))
    if region:
        body, head, groups, appendix = region
        readings = [_read_ref(a, group, i) for i, group in enumerate(groups, 1)]
        if all(readings):
            references, places = map(list, zip(*readings))
            local = [s for s in spans if first <= s["page"] <= end]
            result = _calls(a, body, references, local)
            if result:
                _store(a, meta, scope, head, groups, references, places, *result, appendix)
                return
    _flag(
        a,
        "references",
        f"PDF 第 {first}、{scope['second']} 页为不同题名和署名，原书目来自后一篇。"
        "首篇原始书目与引文尚不能逐项核对，已保留原记录，需核对跨篇范围。",
    )
