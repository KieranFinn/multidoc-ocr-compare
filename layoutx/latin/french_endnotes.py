"""Recover French endnotes that also contain works or overlap a bibliography.

Apply immediately before endnote_groups, using the same complete callout
and note sequence. A physical bibliography must reconcile every old record,
including any split page furniture. In a notes-only section preserve every
paragraph and read the work titles from their original font runs.
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from pathlib import Path
import re

from layoutx.ru import endnote_groups as groups, reference_overlap
from layoutx.ru.bibliography import _FIELDS
from layoutx.ru.source import clean

_key = groups._key
_YEAR = r"(?:1[6-9]|20)\d{2}"
_ENTRY = re.compile(rf"^(.{{3,123}}?)\s*\(({_YEAR}[a-z]?)\)[,.]?\s+(.+)$")
_RULE = "fr_verified_endnote_sections"


def _book_key(text):
    return _key(re.sub(r"\bn[°º]\s*(?=\d)", "no ", text, flags=re.I))


def _place(a, lines):
    return dict(a.location(lines), quote=groups._wrap(lines)[:190])


def _base(a, lines, text):
    place = a.location(lines)
    key = _key(text)
    if len(key) < 20:
        return
    blocks = [
        b
        for b in a.ocr(lines[0].page).get("unified", [])
        if b.get("uid") and key[:24] in _key(b.get("main_text")) and key[-19:] in _key(b.get("main_text"))
    ]
    if len(blocks) != 1:
        return
    place["uid"] = blocks[0]["uid"]
    record = {k: None for k in _FIELDS}
    record.update(
        place,
        num=None,
        style="authoryear",
        raw=text,
        et_al=False,
        confidence={"level": "mid", "source": _RULE},
    )
    return record


def _columns(a, band):
    rows = [
        l
        for l in band.before[band.before.index(band.bib) + 1 :]
        if 0.07 * a.pages[l.page - 1]["h"] < l.y < 0.91 * a.pages[l.page - 1]["h"]
    ]
    result = []
    for i, l in enumerate(rows):
        if not 8 <= l.size <= 10.5:
            return
        if not i or l.page != rows[i - 1].page or l.y - rows[i - 1].y > 1.75 * l.size:
            result.append([])
        result[-1].append(l)
    return result


def _authors(head):
    head = re.sub(r",?\s*\((?:dir|ed)\.\)\.?$", "", head).rstrip(", ")
    # A surname and initials followed by commas, or surname, given name
    # followed by 'et' between people. Keep institutions indivisible.
    names = head.split(", ")
    if all(re.search(r" (?:[A-Z]\.? ?)+$", s) for s in names):
        return names, [re.sub(r" (?:[A-Z]\.? ?)+$", "", s) for s in names]
    if "," in head:
        names = head.split(" et ")
        return names, [s.split(",")[0] for s in names]
    return [head], [head]


def _writer_fields(row, match):
    head, year, rest = match.groups()
    authors, _ = _authors(head)
    row.update(authors=authors, authors_raw=head, year=year[:4])
    if title := re.match(r"« (.+?) »\s*,? (.+)", rest):
        row.update(
            title=title[1], source=re.split(r", (?:n[°o]|p\.|vol\.|URL\s*:)", title[2])[0].rstrip(", ")
        )
    elif re.search(r"(?i), https?://", rest):
        row["title"] = re.split(r"(?i), https?://", rest)[0]
    elif title := re.match(r"(.+?), ([A-ZÀ-Ý][a-zà-ÿ]+ [a-zà-ÿ]+ d’[^.]+)\. ", rest):
        row.update(title=title[1], source=title[2])
    elif title := re.match(r"(.+?), (Actes (?:du|des) .+)", rest):
        row.update(title=title[1], source=title[2].rstrip("."))
    elif title := re.match(r"(.+?), Région .+", rest):
        row["title"] = title[1]
    return row


def _note_fragment(row, item, footers):
    num, raw, lines, _ = item
    if row.get("page") != lines[0].page or str(row.get("num")) != num:
        return False
    full = num + _key(raw)
    old = _key(row["raw"])
    if old == full:
        return True
    # A running footer may have replaced a few wrapped lines in OCR.
    # Both surviving sides must match the independently numbered full note.
    for footer in footers:
        if old.count(footer) == 1:
            left, right = old.split(footer)
            if min(len(left), len(right)) >= 26 and full.startswith(left) and full.endswith(right):
                return True
    return False


def _real_list(a, band, refs):
    columns = _columns(a, band)
    if not columns or len(columns) < 6:
        return
    physical = groups._rows(a)
    count = Counter(
        _key(l.text)
        for l in physical
        if l.y > 0.91 * a.pages[l.page - 1]["h"] and l.size <= 7.5 and "|" in l.text
    )
    footers = {s for s, n in count.items() if n >= 2 and len(s) > 12}
    if not footers:
        return
    trail = [l for l in physical[physical.index(band.notes[-1][2][-1]) + 1 :] if l.size >= 8]
    if not trail or _key(trail[0].text) not in ("resumes", "abstracts"):
        return
    handles = {}
    headers = {}
    for rows in columns:
        text = groups._wrap(rows)
        key = _book_key(text)
        match = _ENTRY.match(text)
        if not match:
            if len(rows) == 1 and rows[0].flags & 16 and re.match(r"(?i)^rapports?\s+", text):
                headers[key] = _place(a, rows)
                continue
            return
        if key in handles:
            return
        handles[key] = (rows, text, match)
    matched, moved, outside, changed = {}, [], [], []
    for i, row in enumerate(refs):
        num = str(row.get("num") or "")
        if num.isdigit():
            if not 1 <= int(num) <= len(band.notes) or not _note_fragment(
                row, band.notes[int(num) - 1], footers
            ):
                return
            moved.append(i)
            continue
        raw = _book_key(row["raw"])
        key = raw
        for h in footers:
            key = key.removeprefix(h)
        for h in headers:
            key = key.removesuffix(h)
        if key in handles:
            if key in matched or handles[key][0][0].page != row["page"]:
                return
            matched[key] = i
            if raw != key:
                changed.append(i)
        elif len(key) >= 64 and key in _key(
            "".join(l.text for l in trail if row["page"] <= l.page <= row["page"] + 1)
        ):
            outside.append(i)
        else:
            return
    if len(moved) < 3 or not outside or len(handles) - len(matched) > len(handles) // 5:
        return
    after, mapping, inserted = [], {}, []
    for key, (rows, text, match) in handles.items():
        i = matched.get(key)
        if i is not None:
            mapping[i] = len(after)
        if i is None or i in changed:
            row = _base(a, rows, text)
            if not row:
                return
            _writer_fields(row, match)
            if i is None:
                inserted.append(dict(index=len(after), **_place(a, rows)))
        else:
            row = dict(refs[i], style="authoryear")
        after.append(row)
    return (
        after,
        mapping,
        dict(
            removed=moved,
            detached=changed,
            outside=outside,
            inserted=inserted,
            subheadings=list(headers.values()),
            after_heading=_place(a, trail[:1]),
        ),
    )


def _aliases(match):
    head = match[1]
    _, names = _authors(head)
    aliases = {_key(" ".join(names)), _key(" et ".join(names))}
    if len(names) >= 3:
        aliases.add(_key(names[0] + " et al."))
    if len(names) == 1:
        name = names[0]
        # A three-letter institution must have the printed long form and
        # an identical publication year in this list.
        words = [w for w in name.split() if w.casefold() not in ("au", "du", "de", "la", "des", "d’")]
        if len(words) >= 3 and all(w[0].isupper() for w in words):
            aliases.add(_key("".join(w[0] for w in words)))
        if name.startswith("El "):
            aliases.add(_key(name[3:]))
    return aliases


def _quotation(a, span, refs, year):
    """A year/page-only citation after a named quotation."""
    citation = span.get("citation_text") or ""
    pages = re.search(r"pp?\.\s*(\d+\s*[-–]\s*\d+)", citation)
    if not pages:
        return
    text = " ".join(l.text for l in a.rows(span["page"]))
    if text.count(citation) != 1:
        return
    source = text[: text.index(citation)]
    authors = re.search(r"([A-ZÀ-Ý][a-zà-ÿ'’-]+),\s*«[^»]{10,750}»\s*$", source)
    if not authors:
        return
    results = [
        i
        for i, x in enumerate(refs)
        if (m := _ENTRY.match(x["raw"]))
        and m[2] == year
        and _key(authors[1]) in _aliases(m)
        and re.search(rf"\bp{{1,2}}\.\s*{re.escape(pages[1])}\b", x["raw"])
    ]
    if len(results) == 1:
        return results[0]


def _lookup(a, span, refs, book):
    citation = span.get("citation_text") or ""
    if not citation or span.get("kind") == "numeric" or not isinstance(span.get("page"), int):
        return
    p = span["page"]
    original = _key(" ".join(l.text for j in range(p, min(p + 1, a.count) + 1) for l in a.rows(j)))
    if _key(citation) not in original:
        return
    years = list(re.finditer(rf"(?<!\d)({_YEAR}[a-z]?)(?!\d)", citation))
    if not years:
        return
    matches, previous, carry, uncertain = [], 0, "", []
    for date in years:
        words = citation[previous : date.start()].strip(" (),;:«»")
        words = re.sub(r"(?i)^(?:(?:voir )?par exemple|voir aussi|au sens de|et)\s*:?\s+", "", words)
        if "," in words and "»" in words:
            words = words.split("»", 1)[1].lstrip(", ")
        alias = _key(words) if words else carry
        previous = date.end()
        carry = alias
        candidates = book.get((alias, date[1]), []) if alias else []
        if not alias and len(years) == 1:
            quoted = _quotation(a, span, refs, date[1])
            candidates = [quoted] if quoted is not None else []
        offset = span.get("offset") or ()
        if (
            not candidates
            and alias
            and span.get("raw")
            and offset
            and isinstance(offset[0], int)
            and 0 <= offset[0] < len(span["raw"])
        ):
            # Narrative spans sometimes contain only the final word of an
            # institution. Do not use a bare surname for a combined work.
            context = _key(span["raw"][: span["offset"][0]] + words)
            candidates = [
                i
                for i, ref in enumerate(refs)
                if (m := _ENTRY.match(ref["raw"]))
                and m[2] == date[1]
                and "," not in m[1]
                and _key(m[1]).endswith(alias)
                and context.endswith(_key(m[1]))
            ]
        if len(candidates) != 1:
            uncertain.append(date[1])
        elif candidates[0] not in matches:
            matches.append(candidates[0])
    return matches, uncertain


def _title_support(a, span, refs, out):
    """Keep (but do not upgrade) a pre-existing candidate when the body
    names the full printed work yet spells the co-author differently."""
    links = out.get("linked_refs") or []
    if len(links) != 1:
        return
    i = links[0]["index"]
    ref = refs[i]
    title = _key(ref.get("title"))
    match = _ENTRY.match(ref["raw"])
    if not match or len(title) < 38 or title not in _key(ref["raw"]) or match[2] != str(span.get("year")):
        return
    _, names = _authors(match[1])
    if len(names) != 2:
        return
    p = span["page"]
    body = _key(" ".join(l.text for page in range(max(1, p - 1), p + 1) for l in a.rows(page)))
    if body.count(title) != 1:
        return
    context = body.split(title, 1)[1][:75]
    phrase = _key(span.get("citation_text"))
    first = _key(names[0])
    suffix = phrase.removeprefix(first).removeprefix("et") if phrase.startswith(first) else phrase
    if (
        len(suffix) >= 8
        and suffix in context
        and first in context
        and _key(names[1]) not in phrase
        and suffix.endswith(match[2])
    ):
        return dict(index=i, printed=names[1], printed_page=ref["page"], title=ref["title"])


def _other_year(span, refs):
    """A reversed pair with a different year is evidence of a discrepancy,
    not a licence to supply the missing link."""
    text = span.get("citation_text") or ""
    m = re.fullmatch(rf"\(?([^,()]+),\s*({_YEAR})\)?", text)
    if not m or " et " not in m[1]:
        return
    names = sorted(_key(s) for s in m[1].split(" et "))
    if len(names) != 2 or min(map(len, names)) < 4:
        return
    candidates = []
    for x in refs:
        work = _ENTRY.match(x["raw"])
        if not work or work[2] == m[2]:
            continue
        _, authors = _authors(work[1])
        if names == sorted(_key(s) for s in authors):
            candidates.append(dict(page=x["page"], by=work[1], year=work[2]))
    if len(candidates) == 1:
        return candidates[0]


def _repair_links(a, old, refs, before, updated, unresolved):
    book = {}
    for i, row in enumerate(refs):
        m = _ENTRY.match(row["raw"])
        if m:
            for name in _aliases(m):
                book.setdefault((name, m[2]), []).append(i)
    result, seen, changes = [], set(), []
    for k, (s, out) in enumerate(zip(before, updated)):
        if s.get("kind") == "numeric":
            continue
        match = _lookup(a, s, refs, book)
        if match is None:
            continue
        seen.add(k)
        indices, ambiguous = match
        new = [reference_overlap._target(refs[i], i) for i in indices]
        original = s.get("linked_refs") or []
        candidate = _title_support(a, s, refs, out) if ambiguous and original and not new else None
        if candidate:
            new = out["linked_refs"]
            indices = [candidate["index"]]
        if ambiguous and original:
            result.append(
                dict(
                    index=k,
                    page=s["page"],
                    quote=s["citation_text"],
                    old_indices=[t["index"] for t in original],
                    old_pages=[old[t["index"]]["page"] for t in original],
                    years=ambiguous,
                    title_support=candidate,
                    conflicting_pair=_other_year(s, refs),
                )
            )
        if new == (out.get("linked_refs") or []) and not ambiguous:
            continue
        if not original and not new:
            continue
        out["linked_refs"] = new
        out["n_candidates"] = len(new)
        out["confidence"] = ("partial" if ambiguous else "exact") if new else "unlinked"
        changes.append(dict(index=k, page=out["page"], quote=out["citation_text"], target_indices=indices))
    result += [u for u in unresolved if u["index"] not in seen]
    return result, changes


def _italic_runs(a, band):
    """Read the actual font boundaries. Index by page and physical line,
    then check the complete printed line again before using any span."""
    import fitz

    source = getattr(a, "source_pdf", None)
    if not source or not Path(source).is_file():
        return
    table, result = {}, {}
    try:
        with fitz.open(source) as pdf:
            for num, _, lines, _ in band.notes:
                runs = []
                active = False
                for line in lines:
                    if line.page not in table:
                        text = pdf[line.page - 1].get_text(
                            "dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
                        )
                        table[line.page] = {
                            tuple(round(x, 1) for x in row["bbox"]): row["spans"]
                            for section in text["blocks"]
                            for row in section.get("lines", [])
                        }
                    spans = table[line.page].get((line.x, line.y, line.end, line.bottom))
                    if not spans or clean("".join(s["text"] for s in spans)) != line.text:
                        return
                    for sp in spans:
                        text = sp["text"]
                        if sp["flags"] & fitz.TEXT_FONT_ITALIC:
                            if not active:
                                runs.append("")
                            runs[-1] += text
                            active = True
                        elif text.strip():
                            active = False
                    if active and not runs[-1].endswith("-"):
                        runs[-1] += " "
                result[num] = [clean(t).strip(" ,.") for t in runs if len(_key(t)) > 3]
    except (ValueError, IndexError, OSError, RuntimeError):
        return
    return result


_FAMILY = r"[A-ZÀ-Ý][A-ZÀ-Ý’'-]+(?: [A-ZÀ-Ý][A-ZÀ-Ý’'-]+){0,2}"
_INITIALS = rf"(?:[A-ZÀ-Ý]\.(?:[A-ZÀ-Ý][a-zà-ÿ-]+[A-Za-zà-ÿ]+)?\s*)?{_FAMILY}"
_FIRST = re.compile(
    rf"(?:^|[.:] )(?P<by>(?:{_INITIALS})(?:, {_INITIALS})*|[A-ZÀ-Ý][a-zà-ÿ]+ [A-Z]\.[A-Z]), (?P<rest>.+)"
)
_NAME = rf"{_FAMILY} [A-ZÀ-Ý][a-zà-ÿ’-]+"
_LATER = re.compile(
    rf"(?P<by>{_NAME}(?:(?:, | & ){_NAME})*)(?: \(dir\.\))?, (?P<year>{_YEAR})"
    rf"(?: \[\d{{4}}\]| \(à paraître\))?, (?P<rest>.+)"
)
_QUOTED = re.compile(r"^[«»] (.+?) »(?:, |\.\s+)(.+)")
_SHORT = re.compile(r"(?i)\b(?:op\.\s*cit|ibid|idem|art\.\s*préc)\b")


def _named_title(text, styles):
    """Locate the longest title at the current start, preserving its case,
    line-break spelling and punctuation from the actual note."""
    match = _QUOTED.match(text)
    if match:
        title, tail = match.groups()
        source = next((s for s in styles if _key(s) in _key(tail) and len(_key(s)) >= 5), None)
        return title, tail, source
    for heading in styles:
        if _key(text).startswith(_key(heading)) and len(_key(heading)) >= 5:
            # Font boundaries can split a superscript or a ligature.
            end = next(
                (
                    i
                    for i in range(max(1, len(heading) - 6), min(len(text), len(heading) + 6) + 1)
                    if _key(text[:i]) == _key(heading)
                ),
                None,
            )
            if text.startswith(heading):
                end = len(heading)
            if end is None:
                continue
            title = text[:end].rstrip(" ,.")
            tail = text[end:].lstrip(" ,.")
            source = next((s for s in styles if s != heading and _key(s) in _key(tail)), None)
            return title, tail, source


def _locators(row, tail):
    if p := re.search(r"\b(?:p{1,2}\.|page) (\d+\s*(?:[-–]|à)\s*\d+)", tail):
        row["pages"] = p[1]
    if n := re.search(r"\b(?:no|numéro) (\d+)\b", tail):
        row["issue"] = n[1]
    if v := re.search(r"\b(?:vol\.|volume) (\d+|[IVXL]+)\b", tail):
        row["volume"] = v[1]
    return row


def _traditional(note, styles):
    text = note["raw"]
    if _SHORT.search(text) or not styles:
        return
    match = _FIRST.search(text)
    if not match:
        # Titled proceedings with a named congress, place and year.
        if (
            text.startswith("Acte")
            and len(styles) == 1
            and styles[0] in text
            and (m := re.search(r", \d+e congrès, [^,]+, (\d{4})\.$", text))
        ):
            return groups._work(note, text, [], styles[0], text.split(". ")[0], m[1])
        return
    part = _named_title(match["rest"], styles)
    if not part:
        return
    title, tail, source = part
    years = re.findall(rf"(?<![-–\d]){_YEAR}\b(?![-–])", tail)
    year = years[-1] if years else None
    if not year and (not source or not re.search(r"\bp\. \d+", tail)):
        return
    if source:
        source = re.sub(r", (?:University of [^,]+, )?p(?:\. \d+)?$", "", source)
    name = match["by"]
    row = groups._work(
        note, text[match.start("by") :], name.split(", "), title, source, year, authors_raw=name
    )
    return _locators(row, tail)


def _narrative_title(note, styles):
    """Publication explicitly identified after a biographical clause."""
    text = note["raw"]
    if len(styles) != 1 or styles[0] not in text:
        return
    title = styles[0]
    hit = re.search(
        rf"{re.escape(title)} (?:paru chez (.+?) en ({_YEAR})\.|est un album édité en ({_YEAR}) par (.+?)(?= ;))",
        text,
    )
    if not hit:
        return
    publisher, year = hit[1] or hit[4], hit[2] or hit[3]
    return groups._work(note, hit[0], [], title, publisher, year, publisher=publisher)


def _dated(note, styles, conflicts):
    text = note["raw"]
    if _SHORT.search(text):
        return []
    parts = re.split(rf"\s*;\s*(?={_NAME}(?:, | & | \(dir\.\)))", text)
    result = []
    for part in parts:
        part = re.split(r"\. (?=Entre \d{4} et \d{4}, )", part)[0]
        intro = re.match(r"Voir le chapitre \d+, « (.+?) », in ", part)
        label = intro[0] if intro else ""
        if not intro and (cue := re.match(r"^(?:Voir |.+?\. Se référer à )", part)):
            label = cue[0]
        match = _LATER.fullmatch(part[len(label) :])
        if not match:
            continue
        headings = _named_title(match["rest"], styles)
        if not headings:
            continue
        title, tail, source = headings
        if intro:
            title, source = intro[1], title
        name = match["by"]
        people = re.split(r", | & ", name)
        year = match["year"]
        if extra := re.search(rf", ({_YEAR}), p\. \d+", tail):
            if extra[1] != year:
                conflicts.append(dict(num=note["num"], page=note["page"], years=[year, extra[1]]))
                year = None
        raw = part if intro else part[len(label) :]
        row = groups._work(note, raw, people, title, source, year, authors_raw=name)
        if year is None:
            row["source_review"] = "conflicting_printed_years"
        result.append(_locators(row, tail))
    if not result and (row := _narrative_title(note, styles)):
        result.append(row)
    return result


def _consolidate(rows):
    """Collapse the work only. Every numbered note retains its literal text,
    article callout and source location, including a different cited page."""

    def identity(row):
        text = re.sub(r"\s+", " ", row["raw"]).strip()
        text = re.sub(r"^(.+?), p\. \d+\.$", r"\1.", text)
        return text.replace("https://", "http://")

    result, works, by_title, duplicates, disputed = [], {}, {}, [], []
    for row in rows:
        title = _key(row.get("title"))
        people = tuple(row.get("authors") or [])
        year = row.get("year")
        if people and year and len(title) >= 25:
            key = (people, title, year, identity(row))
            if key in works:
                i = works[key]
                duplicates.append(dict(index=i, note=result[i]["num"], repeated=row))
                continue
            works[key] = len(result)
            if (title, year) in by_title:
                other = result[by_title[title, year]]
                if tuple(other["authors"]) != people:
                    disputed.append(
                        dict(
                            title=other["title"],
                            year=year,
                            pages=[other["page"], row["page"]],
                            nums=[other["num"], row["num"]],
                            authors=[other["authors"], row["authors"]],
                        )
                    )
            by_title[title, year] = len(result)
        result.append(row)
    return result, duplicates, disputed


def _in_notes(a, band, notes):
    styles = _italic_runs(a, band)
    if not styles:
        return
    dated = sum(bool(_LATER.match(n["raw"])) for n in notes)
    named = sum(bool(_FIRST.match(n["raw"])) for n in notes)
    if (dated >= 6) == (named >= 6):
        return
    result, conflicts = [], []
    for n in notes:
        font = styles[n["num"]]
        if dated >= 6:
            result.extend(_dated(n, font, conflicts))
        elif row := _traditional(n, font):
            result.append(row)
    if len(result) < max(5, len(notes) // 3):
        return
    result, duplicates, disputed = _consolidate(result)
    return result, dict(
        italics={k: v for k, v in styles.items() if v},
        years=conflicts,
        repeated_works=duplicates,
        author_conflicts=disputed,
    )


def _alerts(a, evidence, notes):
    def pages(items):
        return "、".join(str(j) for j in sorted({v["page"] for v in items}))

    warnings = evidence["unresolved"]
    named = [x for x in warnings if x.get("title_support")]
    if named:
        hit = named[0]
        supplied = hit["title_support"]
        groups._mark(
            a,
            "citations_or_footnotes",
            f"PDF 第 {pages(named)} 页「{hit['quote']}」等 {len(named)} 处与第 {supplied['printed_page']} 页"
            f"书目「{supplied['printed']}」署名写法不同。原文同时给出了作品全题，已保留候选关联，需核对。",
        )
    for item in warnings:
        if printed := item.get("conflicting_pair"):
            groups._mark(
                a,
                "citations_or_footnotes",
                f"PDF 第 {item['page']} 页「{item['quote']}」与第 {printed['page']} 页书目"
                f"「{printed['by']} ({printed['year']})」的年份不同。旧链接已存档，需核对。",
            )
    other = [x for x in warnings if not x.get("title_support") and not x.get("conflicting_pair")]
    if other:
        which = f"等 {len(other)} 处引文" if len(other) > 1 else ""
        groups._mark(
            a,
            "citations_or_footnotes",
            f"PDF 第 {pages(other)} 页「{other[0]['quote']}」{which}缺少与书目唯一对应的署名及年份。"
            "已保留正文和旧关联记录，需核对出处。",
        )
    for note in notes:
        if bad := re.search(r"\bF0\s?[0-9A-F]{2}\b", note["raw"]):
            groups._mark(
                a,
                "citations_or_footnotes",
                f"PDF 第 {note['page']} 页第 {note['num']} 注可见异常字形「{bad[0]}」，保留原文，需核对符号。",
            )
    for err in evidence.get("author_conflicts") or []:
        groups._mark(
            a,
            "references",
            f"PDF 第 {err['pages'][0]} 页第 {err['nums'][0]} 注与第 {err['pages'][1]} 页第 {err['nums'][1]} 注"
            f"均列「{err['title']}」（{err['year']}），署名分别为「{', '.join(err['authors'][0])}」"
            f"和「{', '.join(err['authors'][1])}」。已保留两条出处，需核对。",
        )
    for err in evidence.get("years") or []:
        groups._mark(
            a,
            "references",
            f"PDF 第 {err['page']} 页第 {err['num']} 注书目同时列出 {err['years'][0]}、{err['years'][1]}，"
            "未擅定出版年份，需核对。",
        )


def _store(a, meta, band, after, notes, mapping, detail):
    old = meta["references"]
    original = meta.get("citation_spans") or []
    prior = meta.get("footnote_refs") or []
    redirected = groups._redirect(a, original, after, notes, mapping, band, old)
    if not redirected:
        return
    updated, warnings = redirected
    adjustments = []
    if band.bib:
        warnings, adjustments = _repair_links(a, old, after, original, updated, warnings)
    if not reference_overlap._valid(updated, after):
        return
    proof = dict(
        rule=_RULE,
        kind=band.kind,
        count=len(notes),
        heading=_place(a, [band.heading]),
        page_end=band.notes[-1][2][-1].page,
        bibliography=_place(a, [band.bib]) if band.bib else None,
        old_rows={str(i): x for i, x in enumerate(old)},
        old_notes=prior,
        old_validation=deepcopy(meta.get("footnote_ref_validation")),
        old_to_new=[mapping.get(i) for i in range(len(old))],
        old_citations={str(i): x for i, x in enumerate(original) if updated[i] != x},
        unresolved=warnings,
        authors_and_years=adjustments,
        **detail,
    )
    meta["references"] = after
    meta["footnote_refs"] = notes
    validation = meta.get("footnote_ref_validation") or {}
    validation.update(
        entry_count=len(notes),
        per_page=dict(Counter(str(n["page"]) for n in notes)),
        candidate_blocks=len(notes),
        dup_alarm=[],
    )
    meta["footnote_ref_validation"] = validation
    a.changes.update(references=_RULE, footnote_refs=_RULE)
    if updated != original:
        meta["citation_spans"] = updated
        a.changes["citation_spans"] = _RULE
    a.evidence["endnote_groups"] = proof
    _alerts(a, proof, notes)


def apply(a, meta, language):
    if language != "fr" or getattr(a, "incomplete_source", False) or "endnote_groups" in a.evidence:
        return
    old = meta.get("references") or []
    prior = meta.get("footnote_refs") or []
    spans = meta.get("citation_spans") or []
    if (
        len(old) < 6
        or meta.get("manual")
        or meta.get("manual_note")
        or sum(r.get("style") == "numbered" and r.get("num") is not None for r in old) < 4
        or any(o.get("linked_notes") for o in spans)
        or any(
            reference_overlap._manual(o) or o.get("source_review") or o.get("printed_structure")
            for o in old + prior + spans
        )
        or not reference_overlap._valid(spans, old)
    ):
        return
    band = groups._band(a, old, language)
    if not band or band.kind != "numbered":
        return
    part = groups._partition(a, band, old, prior)
    if band.bib:
        if part or prior:
            return
        real = _real_list(a, band, old)
        if not real:
            return
        after, mapping, detail = real
        notes = [groups._printed_note(a, item, "fr") for item in band.notes]
    else:
        if not part or part[0] or part[2] or len(band.notes) < 12:
            return
        notes = [groups._printed_note(a, item, "fr") for item in band.notes]
        if groups._named_works(notes):
            return
        derived = _in_notes(a, band, notes)
        if not derived:
            return
        after, detail = derived
        mapping = {}
    if all(n.get("uid") for n in notes):
        _store(a, meta, band, after, notes, mapping, detail)
