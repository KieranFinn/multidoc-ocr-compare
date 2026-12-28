"""Keep complete, independently anchored endnote sections out of standalone references.

Only a contiguous set of printed calls and the same sequence of original note
paragraphs permits a move. A chapter heading or a run of numbers alone is not
enough. Original records and all link changes remain reversible in the audit.
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
import re
import unicodedata

from layoutx.ru import reference_overlap
from layoutx.ru.bibliography import _FIELDS
from layoutx.ru.source import join


@dataclass
class Band:
    kind: str
    notes: list
    bib: object
    heading: object
    before: list


def _key(s):
    s = re.sub(r"</?(?:i|b|em|strong|u|sup|sub)>", "", s or "", flags=re.I)
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKD", s.casefold()))


def _rows(a):
    first = getattr(a, "article_start", None) or a.start
    last = getattr(a, "article_end", None) or a.count
    return [l for p in range(first, min(last, a.count) + 1) for l in a.rows(p)]


def _anchor_rows(a, first, stop):
    result = []
    for p in range(first, stop.page + 1):
        page = a.pages[p - 1]
        rows = a.rows(p)
        markers = {**page.get("superscripts", {}), **page.get("note_markers", {})}
        for i, row in enumerate(rows):
            entry = markers.get(str(i))
            if not entry or p == stop.page and row.y >= stop.y:
                continue
            mark = entry[0]
            for token in re.split(r"\s*,\s*", mark):
                if token in ("e", "er", "o", "."):
                    continue  # ordinal or superscript abbreviation, no lost digits
                if not re.fullmatch(r"\d{1,3}", token):
                    return []
                result.append((int(token), row))
    return result


def _wrap(rows):
    # Preserve hyphens, including those in names and month ranges. Keep a URL
    # together when the PDF places its second half on a new line.
    parts = []
    for row in rows:
        text = row.text
        if parts and (
            parts[-1].endswith("-")
            or re.search(r"https?://(?:[^\s<>]*/)?$", parts[-1])
            and re.match(r"^[\w./%?=&-]+(?:\s|$)", text)
        ):
            parts[-1] += text
        else:
            parts.append(text)
    return join(parts)


_FR = re.compile(r"^([1-9]\d{0,2})\.(?:\s+|$)")
_PT = re.compile(r"^([1-9]\d{0,2})(?:\.?\s+|(?=[A-ZÀ-Ý]))")
_LITERAL = re.compile(r"^Note\s+[1-9]\d{0,2}\s+")


def _band(a, refs, language):
    if language == "fr" and sum(bool(_LITERAL.match(r.get("raw") or "")) for r in refs) >= 4:
        from layoutx.latin.french_note_callouts import _body_notes

        rows = _rows(a)
        series = _body_notes(rows)
        if len(series) < 6 or any(_key(l.text) in ("bibliographie", "bibliography") for l in rows):
            return
        return Band("literal", series, None, series[0][2][0], [])
    if sum(r.get("style") == "numbered" and r.get("num") is not None for r in refs) < 4:
        return
    rows = _rows(a)
    if not rows:
        return
    if language == "fr":
        heads = [i for i, l in enumerate(rows) if l.text == "NOTES" and l.size >= 11.5]
        if len(heads) != 1:
            return
        i = heads[0]
        stop = next((t for t in range(i + 1, len(rows)) if rows[t].size >= 11.5), None)
        if stop is None or _key(rows[stop].text) not in (
            "resumes",
            "abstracts",
            "auteur",
            "auteurs",
            "index",
        ):
            return
        bib = [l for l in rows[:i] if _key(l.text) in ("bibliographie", "bibliography") and l.size >= 11.5]
        if len(bib) > 1:
            return
        pattern = _FR
        region = rows[i + 1 : stop]
    elif language == "pt":
        bib = [l for l in rows if _key(l.text) in ("referencias", "referenciasbibliograficas")]
        if len(bib) != 1 or sum(r.get("style") == "authoryear" for r in refs) < 5:
            return
        first = [r for r in refs if r.get("style") == "numbered" and str(r.get("num")) == "1"]
        if len(first) != 1:
            return
        starts = [
            j
            for j, l in enumerate(rows)
            if j
            and l.page == first[0].get("page")
            and l.page >= bib[0].page
            and re.match(r"^1 ", l.text)
            and len(l.text) > 24
            and _key(first[0]["raw"]).startswith(_key(l.text)[:24])
            and l.y - rows[j - 1].bottom > l.size * 1.5
            and l.size + 1 < rows[j - 1].size
        ]
        if len(starts) != 1:
            return
        i = starts[0]
        pattern = _PT
        region = rows[i:]
    else:
        return
    calls = _anchor_rows(a, rows[0].page, bib[0] if bib else rows[i])
    if len(calls) < 6 or [n for n, _ in calls] != list(range(1, len(calls) + 1)):
        return
    body = []
    for l in region:
        height = a.pages[l.page - 1]["h"]
        if l.y < 0.07 * height or l.y > 0.915 * height:
            if (
                l.size <= 7.5
                or language == "pt"
                and (l.text.isdigit() or l.y < 0.07 * height and re.search(r"ISSN|^https?://", l.text, re.I))
            ):
                continue
            return
        if not 7.9 <= l.size <= 10.5:
            return
        body.append(l)
    starts = [(j, int(m[1])) for j, l in enumerate(body) if (m := pattern.match(l.text))]
    if [n for _, n in starts] != [n for n, _ in calls] or starts[0][0] != 0:
        return
    series = []
    for k, (offset, num) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else len(body)
        group = body[offset:end]
        if abs(group[0].x - body[0].x) > 4 or group[-1].page - group[0].page > 1:
            return
        value = pattern.sub("", _wrap(group), count=1)
        if not 3 <= len(value) <= 5000:
            return
        series.append((str(num), value, group, calls[k][1]))
    return Band("numbered", series, bib[0] if bib else None, rows[i], rows[:i])


def _printed_note(a, item, language):
    num, value, rows, call = item
    location = a.location(rows)
    # A loose OCR block can cover a dozen short notes. In that case use
    # the unique block containing this literal note prefix, on this page only.
    if not location.get("uid"):
        prefix = _key(rows[0].text)[:36]
        blocks = [
            b
            for b in a.ocr(rows[0].page).get("unified", [])
            if b.get("uid") and prefix in _key(b.get("main_text"))
        ]
        if len(blocks) == 1 and len(prefix) >= 6:
            location["uid"] = blocks[0]["uid"]
    note = {k: None for k in _FIELDS}
    note.update(
        location,
        num=num,
        raw=value,
        page_end=rows[-1].page,
        authors=[],
        et_al=False,
        anchor=dict(a.location(call), quote=call.text[:220]),
        confidence={"level": "mid", "source": language + "_verified_endnote"},
    )
    return note


def _coverage(a, row, text):
    raw = _key(row.get("raw"))
    if not raw:
        return False
    if raw in text:
        return True
    if len(raw) < 60 or raw[:26] not in text or raw[-14:] not in text:
        return False
    # A merged OCR block may lose the next superscript or repeat the previous
    # page. Require the old reading to be independently present in that block
    # and all except a tiny fraction of its text to match PDF note lines.
    if not any(
        b.get("uid") == row.get("uid")
        and raw[:32] in _key(b.get("main_text"))
        and raw[-14:] in _key(b.get("main_text"))
        for b in a.ocr(row["page"]).get("unified", [])
    ):
        return False
    return sum(raw[i : i + 10] in text for i in range(len(raw) - 9)) >= 0.97 * (len(raw) - 9)


def _paragraph(a, n):
    """Old 'footnotes' can be printed paragraph numbers in the left margin."""
    raw = _key(n["raw"])
    number = str(n.get("num") or "")
    if len(raw) < 30 or not number.isdigit():
        return False
    rows = a.rows(n["page"])
    for j, l in enumerate(rows):
        if not j:
            continue
        marker = rows[j - 1]
        if (
            marker.text == number
            and marker.size <= 7.5
            and l.size >= 9.5
            and l.x - marker.x > 10
            and abs(marker.y - l.y) <= 7
            and _key(l.text).startswith(raw[:25])
        ):
            return raw in _key("".join(z.text for z in rows[j:]))
        if l.text.startswith("(" + number + ") ") and _key(l.text).startswith(number + raw[:20]):
            section = _key("".join(z.text for z in rows[j:]))
            if sum(bool(re.match(r"^\(\d{1,3}\) ", z.text)) and abs(z.x - l.x) < 3 for z in rows) >= 3:
                # The same word can end one line and begin the next.
                section = re.sub(r"([a-z]{6,16})\1", r"\1", section)
                return number + raw in section
    return False


def _same_paragraph(a, band, row, key):
    num = str(row.get("num") or "")
    if not num.isdigit() or not 0 < int(num) <= len(band.notes) or len(key) < 24:
        return False
    _, raw, lines, _ = band.notes[int(num) - 1]
    original = num + _key(raw)
    # The reference was a noisy OCR copy of this very paragraph. Require
    # the OCR block itself, the same page and number, and only a few changed
    # characters within a single short span. No approximate call matching.
    if lines[0].page != row["page"]:
        return False
    if re.fullmatch(r"Voir <https?://[^>]+>\.", raw) and key.startswith(num + "voirhttp"):
        block = next(
            (b for b in a.ocr(row["page"]).get("unified", []) if b.get("uid") == row.get("uid")), None
        )
        return (
            block is not None
            and num + _key(raw) in _key(lines[0].text)
            and original in _key(block.get("main_text"))
            and len(key) == len(original) + 1
            and any(key[:j] + key[j + 1 :] == original for j in range(11, len(key) - 7))
        )
    if len(key) < 90 or len(original) != len(key) or original[:18] != key[:18]:
        return False
    diff = [j for j, (x, y) in enumerate(zip(original, key)) if x != y]
    if diff and diff[-1] - diff[0] > 2:
        return False
    return any(
        b.get("uid") == row.get("uid") and key in _key(b.get("main_text"))
        for b in a.ocr(row["page"]).get("unified", [])
    )


def _split_first(a, band, row, prior):
    """First note appended to the final journal entry on the same page."""
    parts = row["raw"].splitlines()
    if row.get("num") is not None or len(parts) != 2 or _key(parts[0]) not in prior:
        return
    if _key(parts[1]) != "1" + _key(band.notes[0][1]):
        return
    head = re.fullmatch(r"(.+?) \(((?:19|20)\d\d)\), « (.+?) », \*([^*]+)\*, .+", parts[0])
    if not head or head[2] != row.get("year") or not _key(head[1]) == _key(row.get("authors_raw")):
        return
    prior_lines = [l for l in band.before if l.page == row["page"]]
    for size in range(1, min(7, len(prior_lines)) + 1):
        if _key("".join(l.text for l in prior_lines[-size:])) == _key(parts[0]):
            location = a.location(prior_lines[-size:])
            if location.get("uid") == row.get("uid"):
                return dict(
                    row,
                    raw=parts[0],
                    title=head[3],
                    source=head[4],
                    authors=[head[1]],
                    authors_raw=head[1],
                    grammar="quoted",
                    **location,
                )


def _partition(a, band, refs, old_notes):
    by_page = {}
    for _, _, rows, _ in band.notes:
        for l in rows:
            by_page[l.page] = by_page.get(l.page, "") + _key(l.text)
    prior = _key("".join(l.text for l in band.before if l.page == band.heading.page))
    post = []
    footers = set()
    if band.bib:
        all_rows = _rows(a)
        stop = all_rows.index(band.notes[-1][2][-1]) + 1
        post = [l for l in all_rows[stop:] if l.size >= 8]
        if post and _key(post[0].text) not in ("resumes", "auteur", "auteurs", "abstracts"):
            post = []
        counts = Counter(
            _key(l.text) for l in all_rows if l.size <= 7.5 and l.y > 0.91 * a.pages[l.page - 1]["h"]
        )
        footers = {s for s, n in counts.items() if n >= 2 and len(s) >= 12}
    moved, kept, other, outside, edits = [], [], [], [], {}

    def in_notes(row):
        p = row.get("page")
        return p in by_page and _coverage(a, row, by_page[p] + by_page.get(p + 1, ""))

    for i, row in enumerate(refs):
        p = row.get("page")
        key = _key(row.get("raw"))
        if not p or not key:
            return
        # Some same-page entries share a surname or a title with a note.
        # Their whole reading must be present in the earlier bibliography.
        if band.bib and (p < band.heading.page or p == band.heading.page and key in prior):
            kept.append(i)
            continue
        if row.get("source_review") or row.get("printed_structure"):
            return
        if in_notes(row) or _same_paragraph(a, band, row, key):
            moved.append(i)
            continue
        if band.bib and p == band.heading.page and (edit := _split_first(a, band, row, prior)):
            kept.append(i)
            edits[i] = edit
            continue
        # An abstract or an author bio was appended to the numbered list.
        # Require the entire remainder in the original, *after* the explicit
        # section break. Exclude only repeated (independently seen) footers.
        if not post:
            return
        for footer in footers:
            key = key.replace(footer, "")
        trail = _key("".join(l.text for l in post if p <= l.page <= p + 1))
        if len(key) >= 65 and key in trail:
            outside.append(i)
            moved.append(i)
            continue
        num, raw, *_ = band.notes[-1]
        start = num + _key(raw)
        if (
            str(row.get("num")) == num
            and len(start) >= 25
            and key.startswith(start)
            and _key(post[0].text) in ("resumes", "abstracts")
            and len(key) >= len(start) + 65
            and trail.startswith(_key(post[0].text) + key[len(start) :])
        ):
            moved.append(i)
            continue
        return
    for i, row in enumerate(old_notes):
        if row.get("source_review") or row.get("printed_structure"):
            return
        if not in_notes(row):
            if not row.get("page") or row["page"] >= band.heading.page or not _paragraph(a, row):
                return
            other.append(i)
    if len(moved) - len(outside) < 4 or band.bib and len(kept) < 2:
        return
    return kept, moved, other, outside, edits


_INITIAL = r"[A-ZÀ-Ý][a-z]{0,2}\.(?:-[A-ZÀ-Ý][a-z]{0,2}\.)?"
_FAMILY = r"[\w’'-]+"
_NAME = rf"{_INITIAL} {_FAMILY}"
_SIGNATURE = re.compile(rf"^({_NAME}(?: et {_NAME})*), (.+)$")
_YEAR = re.compile(r"\b(?:1[6789]|20)\d{2}\b")


def _work(note, raw, authors, title, source, year, **more):
    entry = dict(
        note,
        style="footnote",
        raw=raw,
        authors=authors,
        title=title or None,
        source=source or None,
        year=year or None,
        **more,
    )
    entry["confidence"] = {"level": "mid", "source": "fr_verified_endnote_work"}
    return entry


def _literal_works(notes):
    """French legal apparatus: named, titled works with an imprint only."""
    result = []
    for note in notes:
        for part in re.split(r"(?<=\.)\s+[–—]\s+", note["raw"]):
            raw = re.sub(rf"^.+?, V\. (?={_INITIAL} )", "", part) if part.startswith("Plus ") else part
            raw = re.sub(rf"^V\. (?:en ce sens |entre autres, )?(?={_INITIAL} )", "", raw)
            match = _SIGNATURE.match(raw)
            if not match:
                continue
            title, delim, imprint = match[2].rpartition(" : ")
            if not delim or len(title) < 5 or re.match(r"(?i)concl\.|note (?:sous|sur)|art\.", title):
                continue
            if re.fullmatch(r"[A-Z]\. [A-ZÀ-Ý]{2,}", match[1]) or title[0].isdigit():
                continue
            years = _YEAR.findall(re.split(r", (?:p\. |(?=\d{4}\.$))", imprint)[0])
            if not years:
                years = _YEAR.findall(imprint)
            if not years or not re.match(r"[A-Za-zÀ-ÿ]", imprint):
                continue
            title, _, container = title.partition(", in ")
            source = imprint[: imprint.index(years[0])].rstrip(", ")
            source = re.sub(r", \d{1,2} [a-zéèû]+\.$", "", source)
            source = re.split(r", (?:coll\.|fasc\.|vol\.|[0-9]+e éd\.)", source)[0]
            result.append(
                _work(
                    note,
                    raw,
                    match[1].split(" et "),
                    title,
                    source,
                    years[0],
                    authors_raw=match[1],
                    container_title=container or None,
                )
            )
    return result


_LETTER = r"[A-ZÀ-Ý][a-zà-ÿ’'-]+"
_FRENCH_AUTHOR = rf"{_LETTER},? (?:{_LETTER}|[A-ZÀ-Ý]\.)"
_DATED = re.compile(rf"^({_FRENCH_AUTHOR}(?:, {_FRENCH_AUTHOR})*),? ((?:18|19|20)\d\d), (.+)")
_QUOTE = re.compile(rf"^(?:({_FRENCH_AUTHOR}), )?[“\"](.+?)[”\"],\s*(.+)$")
_DASHED = re.compile(r"^-\s+(?:Par exemple : )?([A-ZÀ-Ý -]+, [A-ZÀ-Ý][a-zà-ÿ'-]+)\. (.+)$")


def _named_works(notes):
    """Numbered apparatus without a separate bibliography.

    Recognize two consistent printed styles. Avoid interpreting explanatory
    prose, repeated short citations, or URLs as additional works.
    """
    much_dashed = sum(bool(_DASHED.match(n["raw"])) for n in notes) >= 5
    much_dated = sum(bool(_DATED.match(n["raw"])) for n in notes) >= 5
    if much_dashed == much_dated:
        return []
    works = []
    for note in notes:
        raw = note["raw"]
        if much_dashed:
            match = _DASHED.match(raw)
            if not match:
                continue
            author, rest = match.groups()
            title, _, source = rest.partition(" ». " if rest.startswith("« ") else ". ")
            years = _YEAR.findall(source)
            if source and years:
                works.append(
                    _work(
                        note,
                        raw[raw.index(author) :],
                        [author],
                        title.lstrip("« "),
                        re.split(r", (?:\d{1,2} [a-zéèû]+ )?" + years[0], source)[0],
                        years[0] if len(years) == 1 else None,
                        authors_raw=author,
                    )
                )
            continue
        if "le livre de " in raw:
            raw = raw.split("le livre de ", 1)[1]
        year = author = source = title = None
        rest = raw
        if dated := _DATED.match(raw):
            author, year, rest = dated.groups()
        quoted = _QUOTE.match(rest)
        if quoted:
            who, title, source = quoted.groups()
            author = author or who
            if not year:
                witness = _YEAR.search(source)
                if not witness:
                    continue
                years = set(_YEAR.findall(re.split(r", Online since|[.;] URL:", source)[0]))
                if len(years) == 1:
                    year = witness[0]
            if re.match(r"^[a-zé]+(?:[- ][a-zé]+)?\. Dans ", source):
                source = source.split(". Dans ", 1)[1].split(', "')[0].lstrip('"')
            elif re.match(r"^\d{1,2}/|\w+[- ](?:\w+ )?\d{4}", source):
                source = None if '("' in source else source
            if source:
                source = re.split(r", (?:n[°o ]|[Vv]ol\.|\d{1,2} [a-zé])", source, maxsplit=1)[0]
        elif dated:
            # Distinguish an imprint from commas internal to the title.
            pieces = re.split(
                r"(?:, (?=Ed\.? |Mémoire de |[A-ZÀ-Ý][a-zà-ÿ'’-]+, [A-ZÀ-Ý])|"
                r"(?:\. | / préf\. [^.]+\. )[–—-] )",
                rest,
                maxsplit=1,
            )
            if len(pieces) == 2:
                title, source = pieces
                title = title.lstrip("« ")
                source = re.sub(r"^\d+e mille\. - ", "", source)
                source = re.split(r", (?:p\. |\d{3,4}, |\[sept\.\]|- \d+ p)|\. - ", source)[0].rstrip(". ")
            elif rest.startswith("« ") and ", " in rest:
                title, source = rest[2:].split(", ", 1)
                source = source.split(", ")[0]
        elif m := re.match(rf"^(?:(.+\?), )?({_FRENCH_AUTHOR}), (.+?)\. - (.+?s\.d\.)", rest):
            author, title, source = m[2], m[1] or m[3], m[4]
        elif re.search(r", Fonds [A-ZÀ-Ý][^,]*, \d+ [A-Z]{2} \d+", rest):
            if re.match(r'^(?:"Lettre|Article) de ', rest) and (date := _YEAR.search(rest)):
                year = date[0]
                source = rest.split(date[0] + ", ")[-1]
        elif re.match(r"^\(\d+\) .+? n°\d+, ", rest) and (date := _YEAR.search(rest)):
            source, year = re.split(r"\)\s+", rest, maxsplit=1)[1].split(" n°", 1)[0], date[0]
        if title or source and year:
            people = re.split(rf", (?={_FRENCH_AUTHOR}(?:, |$))", author) if author else []
            works.append(_work(note, raw, people, title, source, year, authors_raw=author))
    return works


def _call_matches(a, span, call, num):
    """The local words next to the raised number must match the citation.

    An OCR block crossing pages can start one page before its call. A
    paragraph number, example '(6)' or misread 'XVe' is not a note call.
    """
    if span.get("kind") != "numeric" or str(span.get("citation_text")) != num:
        return False
    offset = span.get("offset")
    raw = span.get("raw") or ""
    if not offset or len(offset) != 2 or span.get("page") not in (call.page, call.page - 1):
        return False
    u, v = offset
    if raw[u:v] != num:
        return False
    left, right = _key(raw[:u]), _key(raw[v:])
    rows = a.rows(call.page)
    k = next((i for i, l in enumerate(rows) if l == call), None)
    if k is None:
        return False
    # Match within this line only, bringing in text from its neighbours
    # solely to disambiguate short first/last words.
    previous = _key(rows[k - 1].text) if k else ""
    after = _key(rows[k + 1].text) if k + 1 < len(rows) else ""
    line = _key(call.text)
    for m in re.finditer(num, line):
        before = previous + line[: m.start()]
        following = line[m.end() :] + after
        if (
            len(left) >= 7
            and before.endswith(left[-7:])
            or len(right) >= 7
            and following.startswith(right[:7])
        ):
            return True
    return False


def _author_year(a, span, refs):
    names = span.get("authors") or []
    year = str(span.get("year") or "")
    if (
        span.get("kind") not in ("parenthetical", "narrative")
        or len(names) != 1
        or not re.fullmatch(r"(?:19|20)\d\d[a-z]?", year)
    ):
        return
    name = _key(names[0])
    if len(name) < 5 or name not in _key(span.get("citation_text")):
        return
    values = []
    for i, ref in enumerate(refs):
        if ref.get("num") is not None:
            continue
        raw = ref["raw"]
        if not _key(raw).startswith(name) or not re.search(rf"(?<!\d){year}(?![\da-z])", raw):
            continue
        if _key("".join(l.text for l in a.rows(ref["page"]))).count(_key(raw)) == 1:
            values.append(i)
    if len(values) == 1:
        return values[0]


def _redirect(a, spans, refs, notes, mapping, band, old_refs):
    changed = deepcopy(spans)
    problems = []
    for k, span in enumerate(changed):
        old = span.get("linked_refs") or []
        if not old:
            continue
        new, to_notes = [], []
        unresolved = False
        for link in old:
            src = link["index"]
            if src in mapping:
                i = mapping[src]
                new.append({**link, **reference_overlap._target(refs[i], i)})
                continue
            num = str(old_refs[src].get("num") or "")
            if num.isdigit() and 0 < int(num) <= len(notes):
                j = int(num) - 1
                if (
                    notes[j]["num"] == num
                    and notes[j].get("uid")
                    and _call_matches(a, span, band.notes[j][3], num)
                ):
                    to_notes.append(reference_overlap._target(notes[j], j))
                    continue
            i = _author_year(a, span, refs)
            if i is not None:
                new.append(reference_overlap._target(refs[i], i))
                continue
            unresolved = True
            problems.append(
                dict(
                    page=span.get("page"),
                    quote=span.get("citation_text"),
                    index=k,
                    old_index=src,
                    note_page=old_refs[src].get("page"),
                    number=num,
                )
            )
        if new != old or to_notes:
            span["linked_refs"] = new
            if to_notes:
                span["linked_notes"] = to_notes
            count = len(new) + len(to_notes)
            span["n_candidates"] = count
            if unresolved:
                span["confidence"] = "partial" if count else "unlinked"
    if reference_overlap._valid(changed, refs) and reference_overlap._valid(
        [{"linked_refs": s.get("linked_notes")} for s in changed], notes
    ):
        return changed, problems


def _mark(a, field, text):
    old = a.flags.get(field, "")
    if text not in old:
        a.flags[field] = (old + " " + text).strip()


def _review(a, band, refs, reason):
    # Require several literal, distinct numbered paragraphs to have been
    # treated as references. Do not infer a problem just from a heading.
    hits = set()
    for num, text, lines, _ in band.notes:
        for r in refs:
            if str(r.get("num")) != num or lines[0].page != r.get("page"):
                continue
            key = _key(text)
            if len(key) >= 15 and _key(r["raw"]).startswith(num + key[:24]):
                hits.add(int(num))
    if len(hits) < 3:
        return
    start = band.heading.page
    end = band.notes[-1][2][-1].page
    location = str(start) if start == end else f"{start}–{end}"
    examples = "、".join(map(str, sorted(hits)[:3]))
    _mark(
        a,
        "references",
        f"PDF 第 {location} 页 NOTES 的第 {examples} 等注同时见于书目，"
        f"{reason}。暂保留原记录，需核对书目与注释。",
    )


def apply(a, meta, language):
    if language not in ("fr", "pt") or getattr(a, "incomplete_source", False):
        return
    refs = meta.get("references") or []
    old_notes = meta.get("footnote_refs") or []
    spans = meta.get("citation_spans") or []
    if (
        len(refs) < 4
        or "endnote_groups" in a.evidence
        or any(s.get("linked_notes") for s in spans)
        or any(reference_overlap._manual(r) for r in refs + old_notes + spans)
        or not reference_overlap._valid(spans, refs)
    ):
        return
    band = _band(a, refs, language)
    if not band:
        return
    part = _partition(a, band, refs, old_notes)
    if not part:
        if band.kind == "numbered" and language == "fr":
            _review(a, band, refs, "有跨段或其他内容尚不能逐项分离")
        return
    kept, moved, body_examples, outside, edits = part
    if any(t["index"] in outside for span in spans for t in span.get("linked_refs") or []):
        _review(a, band, refs, "部分关联可能跨入摘要或作者说明")
        return
    if band.kind == "literal":
        if [(n.get("num"), n.get("raw")) for n in old_notes] != [(j, text) for j, text, _, _ in band.notes]:
            return
        notes = old_notes
        after = _literal_works(notes)
        if len(after) < 4:
            return
    else:
        notes = [_printed_note(a, x, language) for x in band.notes]
        after = [edits.get(i, refs[i]) for i in kept] if band.bib else _named_works(notes)
        if not after or not band.bib and len(after) < len(notes) / 2:
            _review(a, band, refs, "未见独立书目区，所引作品与说明文字仍有混排")
            return
    mapping = {idx: j for j, idx in enumerate(kept)}
    result = _redirect(a, spans, after, notes, mapping, band, refs)
    if not result:
        return
    updated, unresolved = result
    excluded = {}
    if language == "fr" and unresolved:
        from layoutx.latin.note_call_context import classify

        excluded = classify(a, updated, unresolved)
        unresolved = [r for r in unresolved if r["index"] not in excluded]
    if unresolved:
        pages = "、".join(str(i) for i in sorted({k["page"] for k in unresolved}))
        dest = "、".join(str(i) for i in sorted({k["note_page"] for k in unresolved}))
        _mark(
            a,
            "citations_or_footnotes",
            f"PDF 第 {pages} 页「{unresolved[0]['quote']}」等 "
            f"{len(unresolved)} 处原指向第 {dest} 页注释，正文引文与该注上标或出处未能对应。"
            "已保留引文和旧关联记录，需核对。",
        )
    rule = language + "_verified_endnote_groups"
    proof = dict(
        rule=rule,
        kind=band.kind,
        heading=a.location(band.heading),
        page_end=band.notes[-1][2][-1].page,
        count=len(notes),
        bibliography=a.location(band.bib) if band.bib else None,
        old_rows={str(i): refs[i] for i in moved + list(edits)},
        outside=outside,
        detached=list(edits),
        old_to_new=[mapping.get(i) for i in range(len(refs))],
        body_examples=body_examples,
        unresolved=unresolved,
        old_citations={str(i): s for i, s in enumerate(spans) if s != updated[i]},
    )
    meta["references"] = after
    a.changes["references"] = rule
    if notes != old_notes:
        proof["old_notes"] = old_notes
        proof["old_validation"] = deepcopy(meta.get("footnote_ref_validation"))
        meta["footnote_refs"] = notes
        meta.setdefault("footnote_ref_validation", {}).update(
            entry_count=len(notes),
            per_page=dict(Counter(str(n["page"]) for n in notes)),
            candidate_blocks=len(notes),
            dup_alarm=[],
        )
        a.changes["footnote_refs"] = rule
    if excluded:
        proof["non_calls"] = {str(i): v for i, v in excluded.items()}
        proof["indices_before_filter"] = [i for i in range(len(updated)) if i not in excluded]
        for item in unresolved:
            item["original_index"] = item["index"]
            item["index"] = proof["indices_before_filter"].index(item["index"])
        updated = [s for i, s in enumerate(updated) if i not in excluded]
    if updated != spans:
        meta["citation_spans"] = updated
        a.changes["citation_spans"] = rule
    a.evidence["endnote_groups"] = proof
