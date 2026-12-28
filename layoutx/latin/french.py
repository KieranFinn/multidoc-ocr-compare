"""French bibliographic bands in the PDF: HAL cover, citation and printed folios.

Publication dates never come from HAL's deposit date. No catalog or document
identifier is used to populate a field.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import replace
from difflib import SequenceMatcher


def _fold(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if c.isalnum())


def _join(rows):
    text = ""
    for row in rows:
        s = row.text.strip()
        if text.endswith("-") and len(text) > 1 and text[-2].isalpha():
            if s[:1].islower():
                text = text[:-1]
            text += s
        else:
            text += " " + s
    return " ".join(text.split())


def _number(s):
    """Keep combined issues, supplements, and letter-prefixed designations intact."""
    s = re.sub(r"\s*([-_/])\s*", r"\1", s.strip()).replace("–", "-").replace("—", "-")
    if re.fullmatch(r"\d{1,4}", s):
        return int(s)
    return s.replace("_", "-")


def _author(a, name, lines, markers=()):
    loc = a.location(lines)
    return dict(
        loc,
        name=name,
        markers=list(markers),
        affiliation=None,
        role=None,
        roman=None,
        confidence=0.95,
        evidence={"parser": "fr_byline", "line": " ".join(l.text for l in lines)[:260]},
    )


def _set_authors(a, meta, people):
    if not people:
        return
    a.byline_rows = [rows[0] for name, rows, marks in people]
    authors = [_author(a, name, rows, marks) for name, rows, marks in people]
    # OCR can give every signer in a block the same rectangle. For ties keep
    # the byline order so the evidence is identical on repeated parses.
    proof = sorted(
        dict.fromkeys(line for _, lines, _ in people for line in lines), key=lambda l: (l.page, l.y, l.x)
    )
    a.set(meta, "authors", authors, proof, "fr_byline")
    meta.update(abstain=False, abstain_reason=None)


def _extend_names(a, authors):
    """Expand an explicit 'et al.' only after matching the end of the list in the article."""
    if not authors or a.count < 2:
        return []
    rows = [l for l in a.lines(2) if l.y < a.pages[1]["h"] * 0.58 and not l.text.isdigit()]
    last = authors[-1][0].split()[-1]
    prior = [_fold(name.split()[-1]) for name, _, _ in authors[:-1]]
    for idx, line in enumerate(rows):
        match = re.search(r"(?i)\b" + re.escape(last) + r"(?=\b|\d)", line.text)
        if not match:
            continue
        context = _fold(" ".join(l.text for l in rows[max(0, idx - 10) : idx + 1]))
        if sum(n in context for n in prior) < min(4, len(prior)):
            continue
        tail = [line]
        for l in rows[idx + 1 : idx + 6]:
            if l.y - tail[-1].bottom > 11 or l.size < line.size - 1.9 or re.match(r"^\d+\s+[A-Z]", l.text):
                break
            if re.match(r"^(?:Résumé|Abstract|Summary|Mots clés|Version of Record)\b", l.text, re.IGNORECASE):
                break
            tail.append(l)
        rest = _join(tail)[match.end() :]
        rest = re.sub(r"(?:\d+(?:,\d+)*|[#¶*†])+", "", rest).strip(" ,")
        rest = re.split(r";\s*(?:Groupe|Consortium|Comité)\b", rest, flags=re.IGNORECASE)[0]
        # Spaced or concatenated initials, or a given name and capitalised surname.
        prefix = r"(?:(?:[A-ZÀ-Ö]\.\s*){1,3}|[A-ZÀ-Ö]{1,2}\s+|[A-ZÀ-Ö][a-zà-ÿ]+(?:-[A-Z][a-zà-ÿ]+)?\s+)"
        surname = r"(?:de\s+)?[A-ZÀ-Ö][A-Za-zÀ-ž’'-]{1,}"
        people = []
        for mo in re.finditer(rf"(?:^|[ ,]+)({prefix}{surname})(?=$|[,;\s])", rest):
            name = mo[1]
            if _fold(name) in {_fold(n) for n, _, _ in authors + people}:
                continue
            loc = next(([l] for l in tail if _fold(name) in _fold(l.text)), tail)
            people.append((name, loc, []))
        if people:
            return people
    return []


_MARKER = re.compile(
    r"^\s*(?:\$\s*)?(?:\^\s*)?(?:\{\s*|\(\s*|\[\s*)?"
    r"(?P<signs>(?:\d{1,2}|[a-h](?=[,})\]])|[*†‡•]{1,4})"
    r"(?:\s*[,;]?\s*(?:\d{1,2}|[a-h](?=[,})\]])|[*†‡•]{1,4})){0,4})"
    r"(?=[\s\]},.;:$)&#¶]|$)(?:\s*[}\])])?(?:\s*\$)?"
)


def _plain(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _signs(tail, ocr):
    """Treat numbered institution lines concatenated by OCR separately from names."""
    m = _MARKER.match(tail)
    if not m or re.search(r"\d{3}", m["signs"]):
        return []
    if ocr and re.match(
        r"\s*(?:INRA|CNRS|INSERM|[Uu]niv|[Ll]ab[o.]|[ÉEé]cole|[Dd]epart|[Ii]nstitut|[Cc]entre|[Ss]tation)",
        tail[m.end() :],
    ):
        return []
    if ocr and re.match(r"^\s+\d\d\b", tail):
        return []
    return re.findall(r"\d+|[a-h]|[*†‡•]{1,4}", m["signs"])


def _signature_blocks(a, p):
    """Preserve repeated asterisks in the OCR, including * / ** / *** bylines."""
    blocks = a.ocr(p).get("unified", [])
    for l in a.ocr_lines(p):
        index = -l.block - 1
        if 0 <= index < len(blocks):
            raw = blocks[index].get("main_text") or ""
            if "**" in raw or "\n" in raw:
                raw = re.sub(r"</?[^>]+>|^#+\s*", "", raw)
                raw = re.sub(r"\*\*([A-Za-zÀ-ž][^\n*]*)\*\*", r"\1", raw)
                for line in raw.splitlines():
                    if line.strip():
                        yield replace(l, text=line.strip())
                continue
        yield l


def _signature_pages(a, title):
    yield from range(getattr(a, "article_start", 2), min(a.count, 4) + 1)
    # A collected issue may precede the submitted article with a long table
    # of contents. Require the matching heading before reading later bylines.
    key = _fold(title)[:25]
    if len(key) >= 20:
        previous = max(
            (
                max(l.size for l in a.lines(p)[:6])
                for p in range(2, min(5, a.count + 1))
                if key in _fold(_join(a.lines(p)[:6]))
            ),
            default=0,
        )
        for p in range(5, a.count + 1):
            heading = a.lines(p)[:7]
            if key in _fold(_join(heading)) and max(l.size for l in heading) >= max(11.5, previous * 1.35):
                yield p


def _inline_signs(text, hit, labels):
    """Attach a suffix letter or a leading number only if the same codes are
    printed before multiple institution names on that page.
    """
    if len(labels) < 2:
        return []
    if m := re.match(r"([a-h](?:,[a-h])*)(,?\*)?(?=[,\s;.]|$)", text[hit.end() :]):
        letters = m[1].split(",")
        if set(letters) <= labels:
            return letters + (["*"] if m[2] else [])
    if (m := re.search(r"(?:^|,\s*)(\d{1,2})(\*)?$", text[: hit.start()])) and m[1] in labels:
        return [m[1]] + (["*"] if m[2] else [])
    return []


def _body_signatures(a, people):
    """Keep HAL names, locating signatures and affiliation marks in the actual article."""
    patterns = {}
    for j, (name, _, _) in enumerate(people):
        words = re.findall(r"[A-Za-z]+", _plain(name))
        if len(words) < 2 or len(words) > 6:
            continue
        given = words[0]
        family = (
            "".join(
                (rf"(?:{word}[.\s-]+)?" if len(word) == 1 else rf"{word}[-\s.’']*") for word in words[1:-1]
            )
            + words[-1]
        )
        initial = re.escape(given[0]) + r"\.?"
        patterns[j] = re.compile(
            rf"(?<![A-Za-z])(?:(?:{given}|{initial})[.\s-]+{family}|{family},?\s+{given})"
            rf"(?:(?![A-Za-z])|(?=[a-h](?:[*;,.]|\s|$)))",
            re.IGNORECASE,
        )
    found = {}
    for p in _signature_pages(a, _join(a.title_rows)):
        rows = a.lines(p) + list(_signature_blocks(a, p))
        labels = {
            m[1]
            for l in rows
            if (
                m := re.match(
                    r"^([a-h]|\d{1,2})\s*(?:Université|Institut|Laboratoire|Centre|Inserm|Service|CNRS|Hôpital|"
                    r"Faculté|CHU\b|GHT\b|École|Département|Unité)",
                    l.text,
                )
            )
        }
        for l in rows:
            if l.y > a.pages[p - 1]["h"] * 0.68 or len(l.text) < 4:
                continue
            s = _plain(l.text[:550])
            if re.search(r"https?://|doi\b|citation\b|[Pp]our citer|[Rr]eference electronique", s):
                continue
            for j, pattern in patterns.items():
                if j in found and (found[j][2] or found[j][1][0].page != p and p < 5):
                    continue
                if not (hit := pattern.search(s)):
                    continue
                marks = _inline_signs(s, hit, labels)
                if re.match(r"[A-Za-z]", s[hit.end() :]) and not marks:
                    continue
                marks = marks or _signs(s[hit.end() :], l.block < 0)
                if (
                    not marks
                    and (symbol := re.match(r"[∗αβγδ]", s[hit.end() :]))
                    and any(
                        row.text.startswith(symbol[0] + " ") and pattern.search(_plain(row.text))
                        for row in rows
                    )
                ):
                    marks = [symbol[0]]
                if marks or j not in found or p >= 5:
                    found[j] = (people[j][0], [l], marks)
        if len(found) == len(patterns):
            if p >= 5 and found and all(item[1][0].page == p for item in found.values()):
                a.article_start = p
            break
    return [found.get(j, person) for j, person in enumerate(people)]


def _repeated_byline(a, people):
    """Restore a missing signer when a full byline and a later running head agree."""
    if len(people) < 2 or any(marks for _, _, marks in people):
        return
    p = getattr(a, "article_start", 2)
    if p >= a.count:
        return
    names = [_fold(name) for name, _, _ in people]
    if len(set(names)) != len(names):
        return
    opening = a.lines(p)[:15]
    for i, line in enumerate(opening):
        if line.y > 0.55 * a.pages[p - 1]["h"] or len(line.text) > 260:
            continue
        group = re.split(r"\s+[-–—]\s+", line.text)
        if len(group) != len(people) + 1:
            continue
        roster = [_fold(s) for s in group]
        if len(set(roster)) != len(roster) or [n for n in roster if n in names] != names:
            continue
        missing = next(n for n in group if _fold(n) not in names)
        if not re.fullmatch(
            r"[A-ZÀ-Þ][a-zà-ÿ]+(?:-[A-ZÀ-Þ][a-zà-ÿ]+)?\s+(?:de\s+)?[A-ZÀ-Þ][A-Za-zÀ-ÿ’'-]+", missing
        ):
            continue
        if _fold(_join(a.title_rows))[:25] not in _fold(_join(opening[:i])):
            continue
        repeat = next(
            (
                l
                for pg in range(p + 1, a.count + 1)
                for l in a.lines(pg)[:5]
                if l.y < a.pages[pg - 1]["h"] * 0.14
                and [_fold(s) for s in re.split(r"\s+[-–—]\s+", l.text)] == roster
            ),
            None,
        )
        if repeat:
            return [(name, [line], []) for name in group], dict(a.location(repeat), quote=repeat.text)


def _printed_order(a, people):
    """Use a complete byline only if the full list is repeated in both text layers."""
    if len(people) < 2 or not all(len(rows) == 1 and rows[0].page > 1 for _, rows, _ in people):
        return people
    line = people[0][1][0]
    if any(rows[0] != line for _, rows, _ in people):
        return people
    text = _fold(line.text)
    names = [_fold(name) for name, _, _ in people]
    if any(len(n) < 5 or text.count(n) != 1 for n in names):
        return people
    order = sorted(range(len(people)), key=lambda i: text.index(names[i]))
    if order == list(range(len(people))):
        return people
    joined = "".join(names[i] for i in order)
    if re.sub(r"\d+", "", text) != joined:
        return people
    if any(
        joined in re.sub(r"\d+", "", _fold(l.text))
        and l.y < line.bottom + 16 and l.bottom > line.y - 16 for l in a.ocr_lines(line.page)
    ):
        return [people[i] for i in order]
    return people


def _hal_authors(a, meta, rows):
    raw = " ".join(l.text for l in rows)
    truncated = bool(re.search(r"\bet al\.?\s*$", raw, re.IGNORECASE))
    parts = []
    cursor = 0
    for l in rows:
        parts.append((cursor, cursor + len(l.text), l))
        cursor += len(l.text) + 1
    people = []
    for mo in re.finditer(r"[^,;]+", raw):
        name = re.sub(r"^-\s*\[\.\]\s*", "", mo[0].strip())
        if mo[0].strip().startswith("- [.]"):
            name = name[:1].upper() + name[1:].rstrip(".")
        if not name or re.fullmatch(r"et al\.?", name, re.IGNORECASE):
            continue
        source = [l for start, end, l in parts if start < mo.end() and end > mo.start()]
        if source and re.search(r"[^\W\d_]", name):
            people.append((name, source, []))
    if truncated:
        extra = _extend_names(a, people)
        if not extra:
            a.flags["byline_length"] = "封面署名以 et al. 截止，正文作者名单需核对。"
        people.extend(extra)
    printed = _printed_order(a, _body_signatures(a, people))
    # A deposit may repeat one person in both surname-first and given-name-first
    # order. Collapse only if both entries point at one standalone byline.
    unique = []
    for person in printed:
        name, lines, _ = person
        if len(lines) == 1 and lines[0].page > 1 and len(name.split()) == 2:
            reverse = " ".join(reversed(name.split()))
            pair = next(
                (j for j, old in enumerate(unique) if _fold(old[0]) == _fold(reverse) and old[1] == lines),
                None,
            )
            text = _fold(lines[0].text)
            if pair is not None and text in {_fold(name), _fold(reverse)}:
                if text == _fold(name):
                    unique[pair] = person
                a.flags["byline_order"] = (
                    "存档封面重复列出同一署名的正序和倒序，按正文独立署名保留一位，请核对。"
                )
                continue
        unique.append(person)
    if not truncated and (confirmed := _repeated_byline(a, unique)):
        roster, evidence = confirmed
        _set_authors(a, meta, roster)
        a.evidence["authors"]["repeated_byline"] = evidence
    else:
        _set_authors(a, meta, unique)


def _cover(a):
    """Separate the display title and byline from the repeated citation and legal notice."""
    rows = a.first
    start = next(
        (i for i, l in enumerate(rows) if re.fullmatch(r"To cite this version\s*:", l.text, re.IGNORECASE)),
        None,
    )
    if not start:
        return
    end = next(
        (i for i, l in enumerate(rows) if i > start and re.match(r"HAL Id\s*:", l.text, re.IGNORECASE)), None
    )
    if not end:
        return
    top = [l for l in rows[:start] if l.bold and l.size >= rows[start].size]
    if not top:
        return
    names = [l for l in rows[:start] if l.y > top[-1].y and not l.bold and l.size >= rows[start].size * 0.88]
    return top, names, rows[start + 1 : end]


def _split_citation(citation, title):
    """The displayed heading is repeated after up to five names in the source citation."""
    needle = _fold(title)
    if not needle:
        return
    text = _fold(citation)
    start = text.find(needle)
    if start < 0:
        return
    end = start + len(needle)
    for idx, char in enumerate(citation):
        end -= len(_fold(char))
        if end <= 0:
            break
    rest = citation[idx + 1 :].replace("\x00", "")
    # Strip DOI and deposit identifiers *before* looking for serial numbers.
    rest = re.split(
        r"⟨|⟪|(?:^|\s)(?:DOI\s*:|10\.\d{4,9}/|HAL Id\s*:)", rest, maxsplit=1, flags=re.IGNORECASE
    )[0]
    date = re.search(r"[,„]\s*((?:1[5-9]|20)\d\d|[AÀ] paraître)(?=,|\s|\.|$)", rest, re.IGNORECASE)
    if not date:
        return
    before, after = rest[: date.start()], rest[date.end() :].strip(" .,")
    # In some records a subtitle occurs only within the publisher's citation.
    if m := re.match(r"^[\W_]*?:\s+", before):
        before = re.split(
            r"\.{1,2}\s+(?=[A-ZÀ-Ö][a-zà-ö])|”\s+(?=[A-ZÀ-Ö][a-zà-ö])", before[m.end() :], maxsplit=1
        )[-1]
        if re.match(r"(?:Une?|Des)\s", before):
            before = re.split(r"\.{1,2}\s+(?=[A-ZÀ-Ö])", before)[-1]
    journal = re.sub(r"^[\s+)!?.\],:€…”“»-]+", "", before)
    tome = re.search(r",\s*t\.\s*(\d+)$", journal, re.IGNORECASE)
    if tome:
        journal = journal[: tome.start()]
        after = f"tome {tome[1]}, " + after
    return journal.strip(), date[1], after


_FOLIO = r"(?:[A-Z]\d?-?)?\d{1,5}[A-Za-z]?"
_RANGE = re.compile(
    rf"(?<!\w)p(?:p|ages?)?(?:\s*[.:]\s*|\s+)(?P<start>{_FOLIO})"
    rf"(?:\s*(?:[-–—]|à|\.\.)\s*(?:p\.\s*)?(?P<end>{_FOLIO}))?(?=\s|[,.]|$)",
    re.IGNORECASE,
)


def _pages(text):
    if m := _RANGE.search(text):
        start, end = m["start"], m["end"]
        value = start if not end or start == end else start + "-" + end
        serial = text[: m.start()].strip(" ,.")
        if trailing := re.match(r"\s*\(\s*(vol(?:ume)?\.?\s*\d{1,3})\s*\)", text[m.end() :], re.IGNORECASE):
            serial = (serial + " " + trailing[1]).strip()
        return value, serial


def _serial(text, year):
    """Read paired volume (issue), special numbers, or a single designation."""
    text = re.split(r"(?:^|,\s*)pp\.(?:\[|comm\b|chronique\b)", text, flags=re.IGNORECASE)[0]
    text = re.split(r"(?:^|,\s*)https?://|,\s*\[?\d+\s*p\.?\]?$", text, flags=re.IGNORECASE)[0].strip(" .,")
    if not text or re.match(r"^(?:\d+ p|https?:/|\d{2}/\d{2}/\d{4})$", text):
        return None, None
    volume, issue = None, None
    if m := re.search(r"\b(?:vol(?:ume)?\.?|tome)\s*(\d+|[IVXLCDM]+)\b", text, re.IGNORECASE):
        volume = _number(m[1])
    if m := re.search(r"\b(?:n(?:uméro|[°ºo]\.?)|issue)\s*(\d+(?:[-/]\d+)?)", text, re.IGNORECASE):
        issue = _number(m[1])
    if m := re.search(r"\bT(\d+)\s*N(\d+)\b", text, re.IGNORECASE):
        return int(m[1]), int(m[2])
    if m := re.search(r"\b([A-Z]{3,}-[A-Z]-\d+)\)$", text):
        return None, m[1]
    if m := re.search(r"\b(?:[Vv]ariation\(s\)|[Bb]ouquet)\s+([IVXL]+|\d+)$", text):
        return None, _number(m[1])
    if m := re.search(r"(\d+-\d+)\s*\(t\.\s*(\d+),", text, re.IGNORECASE):
        return int(m[2]), m[1]
    if m := re.search(r"(\d+)-(\d+/\d+)$", text):
        return int(m[1]), m[2]
    if m := re.search(
        r"(?:^|,\s*)((?:\d+|[IVXLCDM]+|S)(?:-\d+)?)(?:[eè]me année|e année)?\s*\(([^()]+)\)$", text
    ):
        val, tag = m[1], m[2]
        if not re.fullmatch(r"(?:19|20)\d\d", val):
            volume = _number(val)
        issue = issue or _number(tag)
    if m := re.search(r"\b(\d+)\s*\((\d+-\d+)\s*\(", text):
        return int(m[1]), m[2]
    if volume and not issue and (m := re.search(r"\((\d+[-\d/]*)\)$", text)):
        issue = _number(m[1])
    if issue or volume:
        return volume, issue
    if m := re.search(r"\((\d+[-/\d]*)\)$", text):
        return None, _number(m[1])
    if m := re.search(
        r"(?:^|[,.]\s+)(\d+(?:[./-]\d+|-[IVXL]+)?|[IVXL]+(?:-[IVXL]+)?)(?:\s*\|\s*\d{4})?$", text
    ):
        if re.fullmatch(r"[IVXL]+(?:-[IVXL]+)?", m[1]):
            return m[1], None
        if m[1] != year:
            return None, _number(m[1])
    if m := re.search(r"\b(Hors[- ]série(?:\s*\d+)?|Sup\d+|Supplément \d+|N° spécial)$", text, re.IGNORECASE):
        return None, m[1]
    return None, None


def _margins(a, first, *, ocr=True):
    for p in range(first, a.count + 1):
        h = a.pages[p - 1]["h"]
        rows = a.rows(p) + (a.ocr_lines(p) if ocr else [])
        for l in rows:
            if (l.y < h * 0.15 or l.y > h * 0.84) and len(l.text) <= 260:
                yield l


def _folio(l):
    """Require a standalone folio, or a page counter with an explicit separator."""
    s = l.text.strip("–—-•() \t|·<>")
    if re.fullmatch(r"(?:\d\s*){1,5}", s):
        return int(s.replace(" ", ""))
    if m := re.fullmatch(r"(?:[Pp]age\s+)?(\d+)\s*(?:sur|/|of)\s*\d+", s):
        return int(m[1])
    if m := re.fullmatch(r"[Pp](?:age|[.])\s*\|?\s*(\d+)", s):
        return int(m[1])
    if re.search(r"n[°º]\s*\d+\s*//", s, re.IGNORECASE) and (m := re.search(r"^(\d+) / | / (\d+)$", s)):
        return int(m[1] or m[2])


def _folio_candidates(a, first, margins):
    """Read offset folios only if centred or in the outer edge of a page."""
    for l in margins:
        if l.page >= first and _folio(l):
            yield l
    for p in range(first, a.count + 1):
        w, h = a.pages[p - 1]["w"], a.pages[p - 1]["h"]
        for l in a.rows(p):
            if not (h * 0.15 <= l.y <= h * 0.84 and l.text.isdigit()):
                continue
            if min(l.x, w - l.end) < w * 0.08 or (l.y > h * 0.67 and abs(l.x - w / 2) < w * 0.04):
                yield l


def _paired_folios(a, first, rows):
    """Left and right folios on a succession of two-page scans."""
    left, right = {}, {}
    for l in rows:
        w = a.pages[l.page - 1]["w"]
        if l.x < w * 0.18:
            left.setdefault(l.page, l)
        elif l.x > w * 0.82:
            right.setdefault(l.page, l)
    spreads = [p for p in sorted(left.keys() & right.keys()) if _folio(left[p]) + 1 == _folio(right[p])]
    if len(spreads) < 2 or spreads[-1] < a.count - 1 or spreads[0] > first + 2:
        return
    if len({_folio(left[p]) - 2 * p for p in spreads}) == 1:
        begin, end = left[spreads[0]], right[spreads[-1]]
        return f"{_folio(begin)}-{_folio(end)}", [begin, end]


def _prefixed_folios(a, first, margins):
    """For journals that actually print article-page numbers such as 3-2, 3-3."""
    runs = defaultdict(dict)
    for l in margins:
        if l.page < first or not (m := re.fullmatch(r"(\d{1,2})-(\d{1,3})", l.text)):
            continue
        if l.y > a.pages[l.page - 1]["h"] * 0.87:
            runs[m[1], int(m[2]) - l.page][l.page] = l
    for (prefix, offset), run in runs.items():
        if len(run) < 3 or max(run) != a.count or min(run) > first + 2:
            continue
        if not any(re.search(rf"n[°º]\s*\d+\s*:\s*{prefix}\s*\(\d{{4}}\)", l.text) for l in margins):
            continue
        begin, end = run[min(run)], run[max(run)]
        return f"{prefix}-{min(run) + offset}–{prefix}-{max(run) + offset}", [begin, end]


def _folio_range(a, first, margins):
    runs = defaultdict(dict)
    rows = list(_folio_candidates(a, first, margins))
    pairs = _paired_folios(a, first, rows) or _prefixed_folios(a, first, margins)
    if pairs:
        return pairs
    for l in rows:
        number = _folio(l)
        if not number or number > 9999 or 1800 <= number <= 2099:
            continue
        runs[number - l.page].setdefault(l.page, l)
    if not runs:
        return None
    if (
        a.count == first + 1
        and len(runs) == 1
        and 1 - a.count in runs
        and any("https://" in l.text for l in a.lines(first))
    ):
        line = runs[1 - a.count][a.count]
        if line.y > a.pages[-1]["h"] * 0.9:
            return "1", [line]
    runs = sorted(runs.items(), key=lambda pair: len(pair[1]), reverse=True)
    delta, lines = runs[0]
    if len(runs) > 1 and len(runs[1][1]) == len(lines):
        return None
    aligned = [l for l in rows if _folio(l) - l.page == delta]
    heights = sorted(l.y / a.pages[l.page - 1]["h"] for l in aligned)
    centre = heights[len(heights) // 2]
    lines = {}
    for l in aligned:
        if abs(l.y / a.pages[l.page - 1]["h"] - centre) <= 0.045:
            lines.setdefault(l.page, l)
    if len(lines) < min(2, a.count - first + 1):
        return None
    lo, hi = min(lines), max(lines)
    if lo > first + 3 or hi < a.count - 2 or hi - lo + 1 < (a.count - first + 1) * 0.5:
        return None
    if hi - lo > 3 and len(lines) < (hi - lo + 1) * 0.48:
        return None
    if lo == hi:
        return str(delta + lo), [lines[lo]]
    return f"{delta + lo}-{delta + hi}", [lines[lo], lines[hi]]


def _uncertain_pages(a, first, margins):
    """Keep isolated folios for review. Superscripts inside text, paragraph
    counters, footnote calls and cited works' page references are not folios.
    """
    if first > a.count or not any(
        len(" ".join(l.text for l in a.rows(p))) > 120 for p in range(first, a.count + 1)
    ):
        return True
    for l in margins:
        if l.page < first:
            continue
        w, h = a.pages[l.page - 1]["w"], a.pages[l.page - 1]["h"]
        if re.search(r"(?i)\b(?:pagination|pages?)\s*[:|]\s*\d+|[-–]\s*p\.\s*\d+\s+\w\s+\d+$", l.text):
            return True
        n = _folio(l)
        if not n or n > 9999 or 1800 <= n <= 2099:
            continue
        if not l.text.isdecimal() and re.search(r"[Pp./]", l.text):
            return True
        if h * 0.11 < l.y < h * 0.90:
            continue
        if (
            0 < l.size < 6
            and sum(r.size == l.size and r.text.strip().replace(" ", "").isdigit() for r in a.rows(l.page))
            >= 8
            and any(re.fullmatch(r"Figure \d+", r.text) for r in a.lines(l.page))
        ):
            # Some vector charts also expose hidden, tiny data labels as PDF text.
            continue
        if (
            l.block < 0
            and len(l.text) == 4
            and any(
                r.x <= l.x
                and r.end >= l.end
                and r.y <= l.y
                and r.bottom >= l.bottom
                and re.match(r"Université\b", r.text, re.IGNORECASE)
                for r in a.ocr_lines(l.page)
            )
        ):
            # A year embedded wholly within a university logo is not a folio.
            continue
        if not any(
            r.text != l.text
            and l.y < r.bottom + 1
            and r.y < l.bottom + 1
            and max(l.x - r.end, r.x - l.end) < w * 0.09
            for r in a.rows(l.page)
        ):
            return True
    return False


def _unprinted_start(a, first, span, rows):
    """An unnumbered title page may precede a continuous run of printed folios.
    Never silently convert this deduction into a sourced, verified start page.
    """
    if len(rows) < 2 or rows[0].page <= first or rows[-1].page - rows[0].page < 2:
        return
    prior = rows[0].page - 1
    text = _join(a.lines(prior))
    if not a.title_rows or _fold(_join(a.title_rows))[:22] not in _fold(text):
        return
    if re.search(
        r"(?i)\b(?:sommaire|référence électronique|édition électronique|table des matières)\b", text
    ):
        return
    if re.fullmatch(r"\d+-2–\d+-\d+", span):
        return span.replace("-2–", "-1–", 1)
    if not (m := re.fullmatch(r"(\d+)-(\d+)", span)):
        return
    lo, hi = int(m[1]), int(m[2])
    if lo < 2 or (lo > 2 and len(text) < 1100):
        return
    if hi - lo != rows[-1].page - rows[0].page and hi - lo != 2 * (rows[-1].page - rows[0].page) + 1:
        return
    return f"{lo - 1}-{hi}"


def _contents_folios(a, first, span, rows, margins):
    """A report's own final contents can explicitly number its opening page."""
    if len(rows) != 2 or not re.fullmatch(r"2-\d+", span) or rows[-1].page != a.count:
        return
    prior, end = rows[0].page - 1, _folio(rows[-1])
    if prior < first or end < 4 or end != a.count - prior + 1:
        return
    heading = next(
        (l for l in a.lines(prior)[:8] + a.ocr_lines(prior)[:8] if l.text.casefold() == "introduction"), None
    )
    if not heading:
        return
    # Check every printed folio against the directory, including its own page.
    printed = {l.page for l in margins if l.page > prior and _folio(l) == l.page - prior + 1}
    if len(printed) != end - 1:
        return
    for lines in (a.lines(a.count), a.ocr_lines(a.count)):
        for j, row in enumerate(lines):
            if _fold(row.text) != "tabledesmatieres":
                continue
            entries = _join(lines[j + 1 :])
            first_entry = re.match(r"Introduction\s*[.·… ]{3,}\s*1\b", entries, re.IGNORECASE)
            last_entry = re.search(rf"\bTable des matières\s*[.·… ]{{3,}}\s*{end}$", entries, re.IGNORECASE)
            if first_entry and last_entry:
                return f"1-{end}", [
                    heading,
                    rows[-1],
                    row,
                    replace(lines[j + 1], text=first_entry[0]),
                    replace(lines[-1], text=last_entry[0]),
                ]


def _reflowed_folios(a, meta, first):
    """A reflowed author copy may stack consecutive print headers on one sheet.

    The unusual printed separator in 'P. x n y' is ambiguous on its own. Require
    the same band in OCR, the article title, the author's running head at y-1
    and the journal and issue at y. The ambiguity still goes to review.
    """
    if first >= a.count:
        return
    top = a.lines(first)[:8]
    if not re.search(r"\bsans formatage\b", _join(top), re.IGNORECASE):
        return
    journal = ((meta.get("journal") or {}).get("value") or "").split(":")[0].strip()
    issue = (meta.get("issue") or {}).get("value")
    names = [_fold(person["name"].split()[-1]) for person in meta.get("authors") or [] if person.get("name")]
    if not journal or not issue or not names:
        return
    masthead = re.compile(rf"^{re.escape(journal)}\s+{re.escape(str(issue))}\b", re.IGNORECASE)
    title = _fold(_join(a.title_rows))
    tail = a.lines(a.count)
    if len(tail) < 2 or not masthead.match(tail[-1].text):
        return
    for row in top:
        m = re.search(r"[-–—]\s*(P\.\s*(\d{1,4})\s+n\s+(\d{1,4}))$", row.text, re.IGNORECASE)
        if not m or not masthead.match(row.text):
            continue
        lo, hi = int(m[2]), int(m[3])
        if not 0 < lo < hi or not re.match(rf"^{hi - 1}\s+[^\d]+$", tail[-2].text):
            continue
        if not all(name in _fold(tail[-2].text) for name in names):
            continue
        if not re.fullmatch(rf"\s+{hi}\s*[-–—]?", masthead.sub("", tail[-1].text)):
            continue
        if title and any(
            masthead.match(l.text) and m[1] in l.text and title == _fold(l.text.split(m[1], 1)[1])
            for l in a.ocr_lines(first)
        ):
            return (
                f"{lo}-{hi}",
                [row, *tail[-2:]],
                f"刊头印有 {m[1]}，末尾连续页眉为 {hi - 1}、{hi}。页段分隔符异常，需核对。",
            )


def _single_notice(a, first, span, rows):
    """A rights sheet can precede a complete, explicitly numbered book notice."""
    if span != "1" or len(rows) != 1 or a.count != first + 1 or rows[0].page != a.count:
        return
    if not any(_fold(l.text) == "avertissement" for l in a.lines(first)):
        return
    article = a.lines(a.count)
    if len(article) < 8 or _fold(article[0].text) != "vientdeparaitre":
        return
    title = _fold(article[1].text)
    if len(title) < 20 or title not in _fold(_join(a.title_rows)):
        return
    isbn = next((l for l in article[2:7] if re.fullmatch(r"ISBN\s*:\s*97[89]\d{10}", l.text)), None)
    if not isbn or not article[-2].text.endswith(".") or _folio(article[-1]) != 1:
        return
    if not any(re.match(r"Avec les contributions de\s*:", l.text) for l in article[5:-1]):
        return
    other = a.ocr_lines(a.count)
    if (
        not any(_folio(l) == 1 and l.y > a.pages[-1]["h"] * 0.9 for l in other)
        or _fold(isbn.text) not in _fold(_join(other))
        or title not in _fold(_join(other))
    ):
        return
    return [article[0], article[1], isbn, article[-2], article[-1]]


def _page_review(a, rows, span):
    """Record the two visible boundaries separately from the inferred range."""
    end = rows[-1].page
    if end < a.count:
        # The bibliography is part of the paper even when the footer stops
        # at the conclusion. Don't silently treat the last numbered page as the end.
        tail = a.lines(end + 1)
        heading = next(
            (
                l
                for l in tail[:7]
                if _fold(l.text) in {"referencesbibliographiques", "bibliographie", "references"}
            ),
            None,
        )
        if heading and len(_join(tail)) > 550 and not any(_folio(l) for l in tail[-4:]):
            a.evidence["pages"]["trailing_bibliography"] = dict(a.location(heading), quote=heading.text)
            a.flags["pages"] = (
                f"可见页段 {span}，PDF 第{end + 1}页起另有参考文献，未见连续刊载页码，需核对结束页。"
            )
    if "pages" in a.flags:
        a.evidence["pages"]["printed"] = {
            "span": span,
            "first": dict(a.location(rows[0]), quote=rows[0].text),
            "last": dict(a.location(rows[-1]), quote=rows[-1].text),
        }


def _visible_folios(a, rows, span, margins):
    """Describe visible numbers without treating gaps as printed pages."""
    left, right = rows[0].page, rows[-1].page
    if not (match := re.fullmatch(r"(\d+)-(\d+)", span)):
        return span
    offset = int(match[1]) - left
    if int(match[2]) != right + offset:
        # A two-page spread has separate left and right numbering.
        return span
    seen = {left, right}
    for row in _folio_candidates(a, left, margins):
        if not left < row.page < right:
            continue
        index = row.page + offset
        if _folio(row) == index:
            seen.add(row.page)
    # A publisher can run the folio and the title in the same footer.
    for row in margins:
        if left < row.page < right and row.page not in seen:
            number = row.page + offset
            if re.search(rf"^■\s*{number}\b|■\s*{number}$", row.text):
                seen.add(row.page)
    if len(seen) == right - left + 1:
        return span
    groups = []
    for n in sorted(seen):
        if groups and n == groups[-1][1] + 1:
            groups[-1][1] = n
        else:
            groups.append([n, n])
    return "、".join(str(i + offset) if i == j else f"{i + offset}–{j + offset}" for i, j in groups)


def _guess_pages(a, meta, first, margins):
    pages = _folio_range(a, first, margins)
    if pages:
        span, rows = pages
        estimate = _unprinted_start(a, first, span, rows)
        contents = _contents_folios(a, first, span, rows, margins)
        if contents:
            value, proof = contents
            a.set(meta, "pages", value, proof, "fr_contents_folios")
        elif notice := _single_notice(a, first, span, rows):
            a.set(meta, "pages", span, notice, "fr_single_book_notice")
        elif estimate:
            a.set(meta, "pages", estimate, rows, "fr_contiguous_folios")
            span = _visible_folios(a, rows, span, margins)
            reason = f"正文题名页未印起页，后续可见页码 {span}，推算页段为 {estimate}，起页需核对。"
            a.evidence["pages"]["inference"] = reason
            a.flags["pages"] = reason
        else:
            a.set(meta, "pages", span, rows, "fr_printed_folios")
            if len(rows) == 1:
                a.flags["pages"] = "题录页后只见一张带页码的正文，请核对本篇是否为单页。"
            elif rows[0].page > first and span.startswith("2-") and rows[-1].page - rows[0].page < 2:
                a.flags["pages"] = f"正文中仅能确认 {span}，请核对首尾页范围。"
                end = rows[-1].page
                if end < a.count:
                    trailing = a.lines(end + 1)
                    if (
                        trailing
                        and len(_join(trailing)) > 600
                        and re.match(r"[a-zà-ÿ]", trailing[0].text)
                        and not any(_folio(l) for l in margins if l.page == end + 1)
                    ):
                        a.flags["pages"] = (
                            f"PDF 第{first}页未见起页，第{end + 1}页仍有续文，未见结束页码。"
                            f"仅确认中间页 {span}，首尾页均需核对。"
                        )
                        a.evidence["pages"]["trailing_text"] = dict(
                            a.location(trailing[0]), quote=trailing[0].text
                        )
            elif span.startswith("2-") and rows[0].page > first:
                a.flags["pages"] = f"正文可见页码为 {span}，首页是否计入需核对。"
        if "la pagination ne correspond pas" in a.full.casefold():
            a.flags["pages"] = "原件注明电子版与出版版页码不同。请核实本篇刊载页码。"
        _page_review(a, rows, span)
        return
    if reflowed := _reflowed_folios(a, meta, first):
        span, rows, reason = reflowed
        a.set(meta, "pages", span, rows, "fr_reflowed_folios")
        a.flags["pages"] = reason
        return
    # Do not convert isolated identifiers, an archival PDF length, or a single
    # page from an incomplete series into a fabricated publication interval.
    if _uncertain_pages(a, first, margins):
        a.clear(meta, "pages", "fr_unconfirmed_folios")
        a.flags["pages"] = "原文有孤立页码，尚不能确定本篇刊载页段。"
        return
    a.absent(
        meta, "pages", "核对题录、正文及各页页眉页脚后，未见本篇刊载页码。引文页码未计入。", "fr_no_pages"
    )


_VOL = re.compile(r"\b(?:vol(?:umen?)?\.?|tome|t\.)\s*:?\s*(\d{1,3}|[IVXLC]+)\b", re.IGNORECASE)
_NO = re.compile(
    r"\b(?:n\s*[°ºo]\.?|num[ée]ro|issue|fasc(?:icule|\.)|num\.)\s*:?\s*(\d{1,4}(?:[-/]\d{1,3})?)\b",
    re.IGNORECASE,
)


def _imprints(a, journal, year, volume, issue, need_pages):
    """Read the publisher's own citation and issue bands on the article's first sheets.

    Require a journal name, labelled serial, or the publisher's ISBN/ISSN band.
    A bare reference with a date and a page range is insufficient.
    """
    changes = {}
    words = {w for w in re.findall(r"\w{5,}", _plain(journal.lower())) if w not in {"revue", "journal"}}
    first = getattr(a, "article_start", 2)
    for p in sorted({2, first, min(first + 1, a.count)}):
        if p > a.count:
            continue
        cover = a.lines(p)
        short_cover = len(cover) < 14 and _fold(journal) in _fold(_join(cover)) and year in _join(cover)
        for l in a.lines(p) + a.ocr_lines(p):
            s = re.split(
                r"(?:,\s*repris dans|\s+doi\s*:)", l.text.strip("* "), maxsplit=1, flags=re.IGNORECASE
            )[0]
            if len(s) > 180 or re.search(r"https?://|10\.\d{4,9}/|^doi\s*:", s, re.IGNORECASE):
                continue
            norm = _plain(s.casefold())
            title_match = any(w in norm for w in words)
            top = l.y < a.pages[p - 1]["h"] * 0.42
            same_year = bool(year in s)
            if need_pages and (
                page := re.fullmatch(r"Pagination\s*:\s*(\d+)\s*[-–]\s*(\d+)", s, re.IGNORECASE)
            ):
                changes["pages"] = (page[1] + "-" + page[2], [l])
            if (
                need_pages
                and title_match
                and (
                    entry := re.search(
                        r"(?:,\s*(\d{1,3})\s*\((\d+)\),\s*|(\d{4})/|(\d{4}),\s*(\d{1,3}),\s*)"
                        r"(\d{1,4})\s*[-–]\s*(\d{1,4})\.?$",
                        s,
                    )
                )
                and (
                    (entry[1] and volume == _number(entry[1]) and issue == _number(entry[2]))
                    or entry[3] == year
                    or entry[4] == year
                )
            ):
                changes["pages"] = (entry[6] + "-" + entry[7], [l])
                if entry[5] and not issue and not volume:
                    issue = _number(entry[5])
                    changes["issue"] = [l]
            v, n = _VOL.search(s), _NO.search(s)
            vol = _number(v[1]) if v else None
            no = _number(n[1]) if n else None
            if top and (
                serial := re.fullmatch(
                    r"(?:N[°º]\s*)?(\d{1,3}(?:\s*[-./]\s*\d{1,3})?)\s*\|\s*((?:19|20)\d\d)", s, re.IGNORECASE
                )
            ):
                if not issue and not volume:
                    issue = _number(serial[1])
                    changes["issue"] = [l]
                    if not same_year:
                        a.flags["print_date"] = "正文刊期年份与封面题录年不一致，需核对纸本与网络版日期。"
                continue
            if (
                top
                and (serial := re.match(r"^(\d{2,3})\|((?:19|20)\d\d) [A-ZÀ-Ö]", s))
                and not volume
                and not issue
            ):
                issue = _number(serial[1])
                changes["issue"] = [l]
                if not same_year:
                    a.flags["print_date"] = "刊头年份与封面题录年份不同，请核实出版版次。"
            if re.search(r"\bchron\.\s*[nN]°", s):
                # 'chronique n° 14' is an article identifier.
                continue
            if short_cover and not issue and _NO.fullmatch(s):
                issue = no
                changes["issue"] = [l]
            if (
                no
                and not volume
                and not issue
                and top
                and re.match(r"^\d{4}/\d+\s*[-–]?\s*n[°º]", s, re.IGNORECASE)
                and same_year
            ):
                issue = no
                changes["issue"] = [l]
            if (
                not volume
                and not issue
                and (top or title_match)
                and (
                    header := re.fullmatch(r"(\d+)\s*\|\s*(\d{4})\s*\|\s*([^|]+)\s*\|\s*(\d+)\s*>\s*(\d+)", s)
                )
                and same_year
                and _fold(header[3]) == _fold(journal)
            ):
                issue = _number(header[1])
                changes["issue"] = [l]
                if need_pages:
                    changes["pages"] = (header[4] + "-" + header[5], [l])
                continue
            if (
                not issue
                and not volume
                and title_match
                and (
                    serial := re.search(
                        r"(?:#|n° spécial [^,]+,)\s*((?:19|20)\d\d)/(\d+)\b", s, re.IGNORECASE
                    )
                )
                and same_year
            ):
                issue = _number(serial[2])
                changes["issue"] = [l]
            if not v and not n and not re.search(r"\b(?:ISBN|ISSN)\b", s):
                continue
            if v and n and title_match and not same_year and re.search(r"/(?:19|20)\d\d\b", s):
                if not volume and not issue:
                    a.flags["print_date"] = "正文样刊所示卷期年份与封面出版年不符，请核对是否为排版模板。"
                continue
            if (
                not same_year
                and re.search(r"(?:19|20)\d\d\b", s)
                and not (re.search(r"\bISSN\b", s) or vol and vol == volume and no == issue)
            ):
                continue
            if v and not no and (number := re.match(r"\s*\((\d{1,3}(?:[/–-]\d+)?)\)", s[v.end() :])):
                no = _number(number[1])
            bands = (
                same_year
                and (
                    title_match
                    or (top and vol and no)
                    or re.fullmatch(r"Volumen \d+ - \d{4}", s)
                    or re.match(r"^[A-Z]{3,8}\s+n[°º]", s)
                )
                or title_match
                and (v and n or len(s) < 43 and not re.search(r"\b(?:19|20)\d\d\b", s))
                or (top and no and re.search(r"(?:publié dans le|de la revue)", s, re.IGNORECASE))
                or (same_year and top and re.fullmatch(r"[\w\s:.°/-]{1,60}", s) and "numéro" in s.casefold())
            )
            if not volume and vol and bands and (not issue or issue == vol or no == issue):
                volume = vol
                changes["volume"] = [l]
                if issue == vol and not no:
                    issue = None
            if no and (not issue or issue == vol and volume == vol) and bands and (not vol or vol == volume):
                issue = no
                changes["issue"] = [l]
            if not need_pages or "pages" in changes:
                continue
            page = _RANGE.search(s)
            if (
                page
                and page["end"]
                and (
                    (no and (no == issue or same_year and top and bands))
                    or (vol and (vol == volume or title_match and bands))
                    or (top and "ISSN" in s and "ISBN" in s)
                )
            ):
                changes["pages"] = (page["start"] + "-" + page["end"], [l])
            elif vol and no and same_year and (m := re.search(r"(\d+[-–]\d+),\s*Volume", s, re.IGNORECASE)):
                changes["pages"] = (m[1].replace("–", "-"), [l])
    return volume, issue, changes


_PAIR = re.compile(
    r"^(.{5,144}?),?\s+(?:(?:vol(?:ume)?|tome)\.?\s+)?([IVXLC]{1,10}|\d{1,3})"
    r"(?:\s*\(\s*(\d{1,3})\s*\)\s*[,–-]?\s*(\d{4})|"
    r"\s*,\s*(?:n[°º]\s*)?(\d{1,3})\s*\((\d{4})\))[.,]?$",
    re.IGNORECASE,
)


def _masthead_pair(text, journal, year):
    """A compact unlabelled pair needs a matching journal name and publication year."""
    if not journal or not (m := _PAIR.fullmatch(text.strip())) or str(year) != (m[4] or m[6]):
        return None
    name = _fold(m[1].replace("&", " et "))
    full = _fold(journal.replace("&", " et "))
    if name != full and (len(name) < 10 or not full.startswith(name)):
        return None
    vol = m[2].upper()
    if vol.isdigit():
        number = int(vol)
    else:
        if not re.fullmatch(r"C{0,3}(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})", vol):
            return None
        n = 0
        number = 0
        for ch in reversed(vol):
            v = {"C": 100, "L": 50, "X": 10, "V": 5, "I": 1}[ch]
            number += -v if v < n else v
            n = v
    no = int(m[3] or m[5])
    if number > 0 and no > 0:
        return number, no
    return None


def _repeated_issue(margins, journal, year):
    """Require agreement on two physical pages for bare journal-number/year bands."""
    words = re.findall(r"[^\W\d_]+", journal, flags=re.UNICODE)
    initials = "".join(
        w[0] for w in words if w.lower() not in {"de", "du", "des", "et", "d", "la", "le", "les"}
    ).upper()
    matches = defaultdict(dict)
    for row in margins:
        if str(year) not in row.text:
            continue
        if (m := re.match(r"(.{7,125}?),\s*(\d{1,3})\s*/\s*(\d{4})\b", row.text)) and _fold(m[1]) == _fold(
            journal
        ):
            number, stamp = m[2], m[3]
        elif (abbr := re.match(r"([A-Z]{4,9})\s+(\d{1,3})\s*\((\d{4})\)", row.text)) and abbr[1] == initials:
            number, stamp = abbr[2], abbr[3]
        else:
            continue
        if stamp == str(year) and int(number):
            matches[int(number)].setdefault(row.page, row)
    if len(matches) == 1:
        number, hits = next(iter(matches.items()))
        if len(hits) > 1 and min(hits) <= 3:
            return number, list(hits.values())[:2]


def _verified_serial(a, meta, margins, journal, year, pages, volume, issue, printed):
    """Resolve a number only when additional printed labels support its role."""
    if not journal or not str(year).isdigit():
        return volume, issue
    start = getattr(a, "article_start", 2)
    if start > a.count:
        return volume, issue
    primary = _fold(re.sub(r"(?i)\b(?:et|and)\b", "", journal.split("/")[0]))
    for row in a.lines(start) + [l for l in margins if l.page == start]:
        text = row.text
        if pair := re.fullmatch(
            r"(.{5,95}?),\s*(\d{4}),\s*(\d{1,3})\s*\((\d{1,3})\)\s*[:;,]\s*(\d+)\s*[-–]\s*(\d+)\.?", text
        ):
            name = _fold(re.sub(r"(?i)\b(?:et|and)\b", "", pair[1]))
            if (
                name == primary
                and str(year) == pair[2]
                and pages == pair[5] + "-" + pair[6]
                and (not volume or volume == int(pair[3]))
                and (not issue or issue == int(pair[4]))
            ):
                printed.update(volume=[row], issue=[row])
                return int(pair[3]), int(pair[4])
        if (
            number := re.fullmatch(
                r"(.{5,130}?),\s*n[°º]\s*([IVXLC]+|\d{1,3})\s*,\s*(\d{4})\.?", text, re.IGNORECASE
            )
        ) and (
            _fold(number[1]) == _fold(journal)
            and str(year) == number[3]
            and (not issue or str(issue) == number[2])
            and (not volume or str(volume) == number[2])
        ):
            printed["issue"] = [row]
            return None, _number(number[2])
        if (
            not volume
            and not issue
            and (
                theme := re.fullmatch(
                    r"Numéro thématique\s+(\d+)\s*/\s*(\d{4})[-–]T([1-4])", text, re.IGNORECASE
                )
            )
        ):
            confirmation = next(
                (
                    q
                    for q in margins
                    if str(year) == theme[2]
                    and re.fullmatch(
                        rf"Vol\.\s*{year}\s*/\s*T{theme[3]}\s*[-–]\s*NT\s*{theme[1]}", q.text, re.IGNORECASE
                    )
                ),
                None,
            )
            if confirmation:
                printed.update(volume=[confirmation], issue=[row])
                return int(year), int(theme[1])
        if (
            not issue
            and volume
            and (
                suppl := re.fullmatch(
                    r"«?([^,]{8,96}?)»?\s+(\d{1,3}),\s*(\d{4})\s*\(suppl\.?\),\s*(\d+)\s*[-–]\s*(\d+)\.?",
                    text,
                    re.IGNORECASE,
                )
            )
            and _fold(journal).startswith(_fold(suppl[1]))
            and str(volume) == suppl[2]
            and pages == suppl[4] + "-" + suppl[5]
        ):
            printed["issue"] = [row]
            if str(year) != suppl[3]:
                a.set(meta, "year", int(suppl[3]), [row], "fr_supplement_imprint")
                a.flags["year"] = f"增刊刊头为 {suppl[3]}，存档引用为 {year}，按刊头著录，需核对。"
            return volume, "Suppl."
    if not volume and not issue and (found := _repeated_issue(margins, journal, year)):
        number, lines = found
        printed["issue"] = lines
        return None, number
    return volume, issue


def _body_serial(a, margins, journal, year, volume, issue):
    """Use a labelled masthead to qualify an otherwise unlabelled serial number."""
    serial = str(issue or "")
    printed = {}
    title_words = [w for w in re.findall(r"\w{5,}", journal.casefold()) if w not in {"revue", "journal"}]
    for l in margins:
        s = l.text
        if (
            l.page <= 4
            and (pair := _masthead_pair(s, journal, year))
            and (not volume or volume == pair[0])
            and (not issue or issue == pair[1])
        ):
            if not volume:
                printed["volume"] = [l]
            if not issue:
                printed["issue"] = [l]
            volume, issue = pair
            break
        if not (v := _VOL.search(s)) and not _NO.search(s):
            continue
        n = _NO.search(s)
        if v and n and str(year) not in s and re.search(r"/(?:19|20)\d\d\b", s):
            continue
        if re.search(r"\b(?:pp?\.|doi\s*:|\d{4}\))\s*\d", s, re.IGNORECASE) and len(s) > 95:
            continue
        matching = bool(v and serial and _number(v[1]) == issue)
        if not (str(year) in s or matching or any(w in s.casefold() for w in title_words)):
            continue
        if len(s) > 145 or (not matching and str(year) not in s and l.page > 3):
            continue
        if (
            not volume
            and v
            and (matching or not issue or n and _number(n[1]) == issue)
            and (
                not matching or str(year) in s or len(s) <= 32 or any(w in s.casefold() for w in title_words)
            )
        ):
            volume = _number(v[1])
            printed["volume"] = [l]
            if matching:
                issue = None
        if (
            not issue
            and n
            and (not v or _number(v[1]) == volume)
            and str(year) in s
            and (l.page <= 3 or any(w in s.casefold() for w in title_words))
        ):
            issue = _number(n[1])
            printed["issue"] = [l]
        if volume and issue:
            break
    return volume, issue, printed


def _display_title(a, meta, title, rows):
    """Compare damaged deposit titles against the article's printed headings."""
    if _printed_title_boundary(a, meta, title):
        return
    if title.count("(") == title.count(")") + 1 and len(title) > 20:
        # Require the entire title with the closing parenthesis in two separate
        # printed headings, never a punctuation-only guess or a repeated OCR row.
        proof = []
        for p in range(2, min(a.count, 4) + 1):
            lines = a.lines(p)[:14]
            candidate = next(
                (
                    lines[j:k]
                    for j in range(len(lines))
                    for k in range(j + 1, min(j + 8, len(lines)) + 1)
                    if _join(lines[j:k]) == title + ")"
                ),
                None,
            )
            if candidate:
                proof.extend(candidate)
                if proof[0].page != p:
                    a.set(meta, "title", title + ")", proof, "fr_matching_printed_titles")
                    return
    # A math font on the cover can join a Greek word to surrounding French.
    if re.search(r"[\U0001D400-\U0001D7FF]", title):
        key = _fold(title)
        for p in range(2, min(a.count, 4) + 1):
            body = a.lines(p)[:14]
            for j in range(len(body)):
                for end in range(j + 1, min(j + 7, len(body)) + 1):
                    candidate = _join(body[j:end])
                    if not re.search(r"[\u0370-\u03FF]{2,}", candidate):
                        continue
                    if SequenceMatcher(None, key, _fold(candidate)).ratio() > 0.95:
                        a.set(meta, "title", candidate, body[j:end], "fr_matching_script_title")
                        return
        title = unicodedata.normalize("NFKC", title)
        title = re.sub(r"(?<=[\u0370-\u03FF])(?=[a-zà-ÿ])", " ", title)
        if re.search(r"[\u0370-\u03FF\u1F00-\u1FFF]{2,}", title):
            a.flags["title_glyph"] = "封面希腊文使用混合字体，正文编码不完整，请核对题名字形。"
    a.set(meta, "title", title, rows, "fr_hal_title")


def _printed_title_boundary(a, meta, title):
    """Only repair a cover boundary supported by separate lines on the article."""
    start = getattr(a, "article_start", 2)
    if start > a.count:
        return False
    lines = [l for l in a.lines(start) if l.size >= 10 and l.y < a.pages[start - 1]["h"] * 0.49][:19]
    if not lines:
        return False
    if title.endswith(" -") and any(_fold(l.text) == _fold(title[:-2].split()[-1]) for l in lines):
        title = title[:-2]
        if _fold(title) in _fold(_join(lines)):
            i = next(j for j, l in enumerate(lines) if _fold(l.text) == _fold(title.split()[-1]))
            for j in range(i + 1):
                if _fold(_join(lines[j : i + 1])) == _fold(title):
                    a.set(meta, "title", title, lines[j : i + 1], "fr_printed_title_boundary")
                    return True
    if re.search(r"(?i)\b(?:r[ée]sum[ée]|de)$", title):
        for i, line in enumerate(lines[1:], 1):
            summary = bool(re.fullmatch(r"(?i)r[ée]sum[ée]", line.text) and title.endswith(" " + line.text))
            suffix = bool(
                title.upper().endswith(" DE")
                and line.text.isupper()
                and i + 1 < len(lines)
                and lines[i + 1].text.casefold() == "par"
                and abs(lines[i - 1].size - line.size) < 1
            )
            if not (summary or suffix):
                continue
            for j in range(i):
                if _fold(_join(lines[j : i + int(summary)])) == _fold(title):
                    proof = lines[j : i + int(suffix)]
                    a.set(meta, "title", _join(proof), proof, "fr_printed_title_boundary")
                    return True
    if not re.search(r"(?i)\b(?:the|of|towards|with|and|between|for|in)\b", title):
        return False
    # A bilingual title may be merged on the cover, sometimes with a running
    # journal header above it. Both versions must reappear as separate bands.
    candidate = re.sub(r"\s+Par$", "", title)
    if (
        re.match(r"(?i)^(revue|journal)\b", lines[0].text)
        and candidate.startswith(lines[0].text + " ")
        and any(re.search(r"\bISSN\b", l.text) for l in lines[1:3])
    ):
        candidate = candidate[len(lines[0].text) :].strip()
    for j, row in enumerate(lines):
        if len(row.text) < 6 or not _fold(candidate).startswith(_fold(row.text)):
            continue
        for i in range(j + 1, min(j + 7, len(lines))):
            primary = _join(lines[j:i])
            if len(primary) < 19 or not re.search(r"(?i)\b(?:le|la|les|du|des|une|en|de|un)\b", primary):
                continue
            if not re.match(r"[A-Z]", lines[i].text) or abs(lines[i].size - row.size) > 4:
                continue
            if not _fold(candidate).startswith(_fold(primary)):
                continue
            after = next(
                (
                    x + 1
                    for x, c in enumerate(candidate)
                    if c == " " and _fold(candidate[:x]) == _fold(primary)
                ),
                None,
            )
            if after is None:
                continue
            english = candidate[after:]
            if not re.search(r"(?i)\b(?:the|of|towards|with|between|for|in)\b", english) or re.search(
                r"(?i)\b(?:le|la|les|du|des|pour|de)\b", english
            ):
                continue
            for k in range(i + 1, min(i + 6, len(lines)) + 1):
                proof = lines[i:k]
                if SequenceMatcher(None, _fold(_join(proof)), _fold(english)).ratio() > 0.98:
                    a.set(meta, "title", candidate[: after - 1], lines[j:i], "fr_bilingual_title")
                    a.parallel_title = (english, proof)
                    return True
    return False


_COMPACT_IMPRINT = re.compile(
    r"([A-ZÀ-Ö][^,]{2,66}),\s*(\d{4}),\s*(\d+)\s*\(([^)]{1,9})\),\s*(\d+[-–]\d+)\.?"
)


def _check_original(a, meta):
    """Prefer the actual journal over conflicting archive metadata. Matching three
    other citation fields protects against an unrelated reference at the top.
    """
    p = getattr(a, "article_start", 2)
    if p > a.count:
        return
    journal = (meta.get("journal") or {}).get("value") or ""
    if re.fullmatch(r"[A-Z]{3,7}", journal) and p < a.count:
        # An abbreviated deposit journal can be expanded when the running
        # masthead repeats verbatim and is followed by an ISSN in the paper.
        top = a.lines(p)[:6]
        for i, row in enumerate(top[:-1]):
            initials = "".join(re.findall(r"\b[A-ZÀ-Ý](?=[a-zà-ÿ])", row.text))
            if (
                initials == journal
                and row.text.startswith(("Revue ", "Journal "))
                and re.search(r"\bISSN\b", top[i + 1].text)
                and (other := next((r for r in a.lines(p + 1)[:6] if r.text == row.text), None))
            ):
                a.set(meta, "journal", row.text, [row, other], "fr_repeated_journal_name")
                break
    for l in a.rows(p) + a.ocr_lines(p):
        if l.y >= a.pages[p - 1]["h"] * 0.12 or not (m := _COMPACT_IMPRINT.fullmatch(l.text)):
            continue
        values = {
            "year": int(m[2]),
            "volume": _number(m[3]),
            "issue": _number(m[4]),
            "pages": m[5].replace("–", "-"),
        }
        changed = [k for k in values if (meta.get(k) or {}).get("value") != values[k]]
        if len(changed) != 1:
            continue
        field = changed[0]
        previous = (meta.get(field) or {}).get("value")
        cover = a.evidence.get(field)
        a.set(meta, field, values[field], [l], "fr_original_imprint")
        if previous:
            if cover:
                a.evidence[field]["conflicting_cover"] = {**cover, "value": previous}
            a.flags[field] = (
                f"PDF 第{l.page}页原刊刊头为 {values[field]}，与第1页存档封面 {previous} 不同。"
                "已采用刊头值，需核对。"
            )
        return


def _crosscheck_locator(a, meta, citation):
    """Resolve an unlabelled deposit number against the original imprint and folios."""

    def value(k):
        return (meta.get(k) or {}).get("value")

    journal, year, vol, no, span = map(value, ("journal", "year", "volume", "issue", "pages"))
    if not journal or not year or not span or vol:
        return
    head = getattr(a, "article_start", 2)
    if head > a.count:
        return
    name = _fold(journal)

    def assign(field, val, proof):
        a.set(meta, field, val, proof, "fr_matching_article_locator")

    def move_to_volume(v, proof, why=None):
        assign("volume", v, proof)
        if why:
            a.clear(meta, "issue", "fr_conflicting_serial_label")
            a.flags["issue"] = why
        else:
            a.absent(
                meta, "issue", f"原刊将 {v} 标为卷号，未见另列期号。", "fr_no_serial", [1, proof[0].page]
            )

    repeats = defaultdict(set)
    for p in range(head, min(head + 1, a.count) + 1):
        rows = a.lines(p)
        for j, r in enumerate(rows):
            line = r.text
            if len(line) > 270:
                continue
            if (
                no
                and (band := re.fullmatch(r"(.{5,96}?),\s*(\d+)\s*\|\s*(\d{4})", line))
                and _fold(band[1]) == name
                and int(band[3]) == year
                and band[2] != str(no)
            ):
                repeats[band[2]].add(p)
            if (
                no
                and (v := re.fullmatch(r"Volume\s+(\d+),\s*(\d{4})", line, re.IGNORECASE))
                and str(no) == v[1]
                and year == int(v[2])
                and r.y < a.pages[p - 1]["h"] * 0.4
            ):
                move_to_volume(no, [r])
                return
            if (
                no
                and (v := re.fullmatch(r"(.{5,96}?),\s*vol\.\s*([IVXL]+)\s*\((\d{4})\)", line, re.IGNORECASE))
                and _fold(v[1]) == name
                and int(v[3]) == year
            ):
                from .portuguese import _roman

                if _roman(v[2]) == no:
                    move_to_volume(no, [r], f"原刊标为卷 {v[2]}，存档题录写为刊次 {no}，期号需核对。")
                    return
            if (
                (date := re.search(r"(?i)©[^,]{3,42}?,\s*[a-zéû]+\s+(\d{4}),\s*DOI\s*:\s*(10\.\S+)", line))
                and int(date[1]) != year
                and date[2] in _join(citation)
            ):
                a.flags["year"] = (
                    f"本篇 DOI 相同，页脚标注 {date[1]}，存档出版年为 {year}，请核对版权年与出版年。"
                )
            if (
                not no
                and (entry := re.search(r"\[([^][,]{5,64}) (\d{1,3}) (\d{4}),\s*(\d+[-–]\d+)\]", line))
                and _fold(entry[1]) == name
                and entry[4].replace("–", "-") == span
            ):
                assign("issue", int(entry[2]), [r])
                if int(entry[3]) != year:
                    a.flags["year"] = f"原刊脚注年份为 {entry[3]}，存档出版年为 {year}，请核对。"
                return
            if not no:
                continue
            proof = rows[j : j + 2]
            s = _join(proof).replace("–", "-")
            flat = re.sub(r"\s+", "", s)
            if span not in flat:
                continue
            if (
                (pair := re.search(r"(?i)\btome\s+(\d+),\s*livraison\s+(\d+)", s))
                and name in _fold(s)
                and str(year) in s
                and str(no) == pair[1] + "-" + pair[2]
            ):
                assign("volume", int(pair[1]), proof)
                assign("issue", int(pair[2]), proof)
                return
            if (
                (
                    number := re.search(
                        r"(?i)Numéro\s+(\d+)\s*:\s*\w+\s+(\d{4})\s*/\s*Volume\s+(\d+)\s*:\s*numéro\s+(\d+)", s
                    )
                )
                and (number[1], number[2]) == (str(no), str(year))
                and name[-18:] in _fold(s)
            ):
                assign("volume", int(number[3]), proof)
                assign("issue", int(number[4]), proof)
                # The journal can print both a running issue number and a
                # within-volume number in its explicit citation instructions.
                masthead = re.compile(rf"Numéro\s+{re.escape(str(no))}\s*:\s*\w+\s+{year}", re.IGNORECASE)
                headers = [
                    l
                    for pg in (p, p + 1)
                    if pg <= a.count
                    for l in a.lines(pg)[:6]
                    if masthead.fullmatch(l.text)
                ]
                guide = next(
                    (l for l in rows[max(0, j - 7) : j + 1] if _fold(l.text) == "pourcitercetarticle"), None
                )
                if guide and len({l.page for l in headers}) == 2 and number[1] != number[4]:
                    a.evidence["issue"]["running_issue"] = {
                        "value": int(number[1]),
                        "volume": int(number[3]),
                        "issue": int(number[4]),
                        "citation": dict(a.location(guide), quote=number[0]),
                        "mastheads": [dict(a.location(l), quote=l.text) for l in headers],
                    }
                else:
                    a.flags["issue"] = (
                        f"本篇引文另列总期 {no}，已取卷 {number[3]} 的第 {number[4]} 期，请核对。"
                    )
                return
            if (
                pair := re.search(r"(\d{1,3})\s*\((\d{1,3})\)\s*:\s*" + re.escape(span), s)
            ) and name in _fold(s):
                if str(no) == pair[1] + "-" + pair[2]:
                    assign("volume", int(pair[1]), proof)
                    assign("issue", int(pair[2]), proof)
                    return
                if str(no) == pair[1] and str(year) in s:
                    a.clear(meta, "volume", "fr_ambiguous_serial")
                    a.absences.pop("volume", None)
                    a.flags["volume"] = (
                        f"存档只列刊次 {no}，正文引文另列 {pair[1]}({pair[2]})，卷期对应需核实。"
                    )
                    return
            if (
                (v := re.search(r"(?i)\bvol\.\s*(\d+(?:\.\d+)?)(?![\d.]\d)", s))
                and v[1] == str(no)
                and (name in _fold(s) or len(name) > 16 and name[:16] in _fold(s))
            ):
                move_to_volume(no, proof)
                return
    for number, indices in repeats.items():
        if len(indices) > 1:
            a.flags["issue"] = f"存档题录为第 {no} 期，正文连续页脚标为第 {number} 期，需核对。"


def _hal(a, meta, cover):
    title_rows, names, citation = cover
    title = _join(title_rows)
    a.title_rows = title_rows
    _display_title(a, meta, title, title_rows)
    if names:
        _hal_authors(a, meta, names)
    text = _join(citation)
    publication = _split_citation(text, title)
    if not publication:
        for k in ("journal", "year", "volume", "issue", "pages"):
            a.clear(meta, k, "fr_uncertain_citation")
        a.flags["publication"] = "封面引用与本篇题名或出版年未能对应，请核对题录。"
        return
    journal, date, locator = publication
    if journal:
        a.set(meta, "journal", journal, citation, "fr_hal_journal")
        if "\x00" in text and journal.startswith("["):
            a.flags["journal_glyph"] = "封面原文刊名首段缺字，保留方括号内可辨读的法文刊名。"
    else:
        a.clear(meta, "journal", "fr_uncertain_journal")
        a.flags["journal"] = "题录缺少可辨识的刊名，请核对原件。"
    pages, serial = _pages(locator) or (None, locator)
    vol, no = _serial(serial, date)
    margins = []
    if not (pages and vol and no and date.isdigit()):
        margins = list(_margins(a, 2))
    if date.isdigit():
        a.set(meta, "year", int(date), citation, "fr_hal_year")
    else:
        for l in margins:
            if re.search(r"(?i)\b(?:volume|issue|n[°º])\s*\d", l.text) and (
                y := re.search(r"\b(?:19|20)\d{2}\b", l.text)
            ):
                date = y[0]
                a.set(meta, "year", int(date), [l], "fr_printed_year")
                break
        else:
            a.absent(
                meta,
                "year",
                "封面注明待刊，正文未见本篇出版年。HAL 上传日期不能代替出版年。",
                "fr_forthcoming",
            )
    printed = {}
    if not pages or not vol or not no:
        vol, no, printed = _imprints(a, journal, date, vol, no, not pages)
    if not vol or not no:
        vol, no, labels = _body_serial(a, margins, journal, date, vol, no)
        printed.update(labels)
        vol, no = _verified_serial(a, meta, margins, journal, date, pages, vol, no, printed)
    ambiguous = (
        not (vol or no)
        and re.search(r"\d", serial)
        and not re.match(
            r"^(?:https?://|\d{1,2}/\d{1,2}/\d{4}|pp\.chronique|\d+\s*p\.?$)", serial, re.IGNORECASE
        )
    )
    for k, label, value in (("volume", "卷", vol), ("issue", "期", no)):
        if value:
            a.set(
                meta,
                k,
                value,
                printed.get(k) or citation,
                "fr_printed_serial" if k in printed else "fr_hal_serial",
            )
        elif ambiguous:
            a.clear(meta, k, "fr_uncertain_serial")
            a.flags[k] = f"题录有未能区分的编号，请核对本篇{label}号。"
        elif "print_date" in a.flags and not vol and not no:
            a.clear(meta, k, "fr_conflicting_serial")
            a.flags[k] = f"题录年和正文标注年不一致，不能确定本篇{label}号。"
        else:
            reason = f"HAL 引用与正文刊头均未单列本篇{label}号。"
            if k == "volume" and no:
                reason = f"题录仅列刊次 {no}，正文未见单独的卷号。"
            a.absent(meta, k, reason, "fr_no_serial")
    if pages:
        a.set(meta, "pages", pages, citation, "fr_hal_pages")
    elif "pages" in printed:
        value, proof = printed["pages"]
        a.set(meta, "pages", value, proof, "fr_reference_pages")
    else:
        _guess_pages(a, meta, getattr(a, "article_start", 2), margins)
    if (
        "pages" in a.flags
        and not pages
        and journal
        and (bound := re.search(r"\bpp?\.\s*(\d{1,4})\s*[-–]\s*(\d{1,4})\.?\s*$", title, re.IGNORECASE))
        and _fold(journal) in _fold(title)
        and str(date) in title
    ):
        printed_pages = bound[1] + "-" + bound[2]
        current = (meta.get("pages") or {}).get("value")
        if current and current != printed_pages:
            a.evidence["cover_pages"] = {
                **a.location(title_rows),
                "rule": "fr_embedded_locator",
                "quote": bound[0],
            }
            a.flags["pages"] = (
                f"封面所引页段为 {printed_pages}，与正文页序对应的 {current} 不同，需核对首尾页。"
            )
    _check_original(a, meta)
    _crosscheck_locator(a, meta, citation)


_PERSON = re.compile(
    r"(?P<name>(?:[A-ZÀ-Ö]\.|[A-ZÀ-Ö][a-zà-ÿ’'-]+(?:-[A-ZÀ-Ö][a-zà-ÿ]+)?)"
    r"\s+[A-ZÀ-Ö][A-Za-zÀ-ž’'-]+)\s*(?P<marker>\(?\d+\)?\*?|\*)?"
)


def _signature(row):
    """Read a short, complete byline, never a fragment of a prose paragraph."""
    text = re.sub(r"^p\s*ar\s+", "", row.text)
    result = []
    while text:
        m = _PERSON.match(text)
        if not m:
            return []
        marks = re.findall(r"\d+|\*", m["marker"] or "")
        result.append((m["name"], [row], marks))
        text = re.sub(r"^(?:,\s*|&\s*|et\s+)", "", text[m.end() :].strip())
    return result


def _published(a, meta, heading, people, lines, journal, year, vol, no, pages=None):
    """Extract from a typeset masthead, independent of the HAL deposit template."""
    if not heading or not people or not lines:
        return False
    title = re.sub(r"\s+\(\s*\d\s*\)$", "", _join(heading))
    title = re.sub(r"\b(\d+) (ERE|ÈRE|EME|ÈME)\b", r"\1\2", title)
    # Scans with wide letter spacing can split one word into many fragments.
    # Repair only complete words attested elsewhere in the same document.
    if len(re.findall(r"\b\w\b", title)) >= 4:
        tokens = title.split()
        words = []
        while tokens:
            for stop in range(min(10, len(tokens)), 0, -1):
                word = "".join(tokens[:stop])
                if stop == 1 or word.casefold() in a.word_forms:
                    words.append(word)
                    del tokens[:stop]
                    break
        title = " ".join(words)
    a.title_rows = heading
    a.set(meta, "title", title, heading, "fr_printed_title")
    _set_authors(a, meta, people)
    for key, label, value in (
        ("journal", "刊名", journal),
        ("year", "出版年", int(year) if year else None),
        ("volume", "卷号", _number(vol) if vol else None),
        ("issue", "期号", _number(no) if no else None),
    ):
        if value:
            a.set(meta, key, value, lines, "fr_printed_publication")
        else:
            reason = (
                f"本篇题录及各页刊头未单列{label}。" if journal else f"原文为无刊头的文章节选，未见{label}。"
            )
            a.absent(meta, key, reason, "fr_no_masthead")
    if pages:
        a.set(meta, "pages", re.sub(r"\s*[-–—]\s*", "-", pages), lines, "fr_printed_pages")
    else:
        _guess_pages(a, meta, 1, list(_margins(a, 1)))
    return True


def _forest(a, meta, row, people):
    """A two- or three-column magazine layout, with a lower-case footer masthead."""
    title = [l for l in a.first if 55 < l.y < row.y and l.size >= 14]
    if not title:
        return False
    marks = [m[1] for l in a.first if l.y > row.y and (m := re.match(r"^\(\s*(\d+)\s*\)\s+[A-Z]", l.text))]
    if marks == [str(i + 1) for i in range(len(people))] and all(m for _, _, m in people):
        people = [(name, src, [mark]) for (name, src, _), mark in zip(people, marks)]
    for p in dict.fromkeys([1, a.count, *range(2, a.count)]):
        for l in a.ocr_lines(p) + a.rows(p):
            m = re.search(
                r"\b(forêt méditerranéenne)\s+t\.\s*([IVXLC]+),?\s+n[°º]\s*(\d+),\s*\w+\s+((?:19|20)\d\d)\b",
                l.text.replace("*", ""),
                re.IGNORECASE,
            )
            if m:
                return _published(a, meta, title, people, [l], m[1], m[4], m[2], m[3])
    # Short extracts sometimes include only the title, column byline, and folios.
    # A surviving masthead clue precludes a negative finding.
    if (
        a.count <= 3
        and a.has_text(r"\bforestier|forêts?\b")
        and not any(
            re.search(
                r"(?:\b(?:19|20)\d\d\b|\b(?:n[°º]|vol\.|t\.)\s*[\dIVXLC]|ISSN|doi\b)", l.text, re.IGNORECASE
            )
            for l in _margins(a, 1)
        )
    ):
        return _published(a, meta, title, people, [row], None, None, None, None)
    return False


def _standalone(a, meta):
    rows = a.first
    if len(rows) < 2:
        return False
    # Printed references on original journal pages take precedence over
    # the internal page counter of an author manuscript.
    for l in a.ocr_lines(1) + a.rows(1):
        s = l.text.replace("*", "")
        if l.y < a.h * 0.12 and (m := _COMPACT_IMPRINT.fullmatch(s)):
            for j, row in enumerate(rows[:10]):
                if re.search(r"\b[A-ZÀ-Ö]{3,}\b", row.text) and (people := _signature(row)):
                    return _published(a, meta, [r for r in rows[:j] if r.y > l.y], people, [l], *m.groups())
        if l.y < a.h * 0.12 and (
            m := re.fullmatch(
                r"Dans (.+?),\s*vol\.\s*(\d+),\s*n[°º]\s*(\d+),\s*\w+\s+(\d{4}),\s*p\.\s*(\d+[-–]\d+)\.?",
                s,
                re.IGNORECASE,
            )
        ):
            for j, row in enumerate(rows[:10]):
                if row.text.endswith("*") and (people := _signature(row)):
                    return _published(
                        a,
                        meta,
                        [r for r in rows[:j] if r.y > l.bottom],
                        people,
                        [l],
                        m[1],
                        m[4],
                        m[2],
                        m[3],
                        m[5],
                    )
        if l.y > a.h * 0.79 and (
            m := re.fullmatch(
                r"(.{3,105}?),\s*(\d{4}),\s*n[°º]\s*(\d+),\s*p\.\s*(\d+[-–]\d+)\.?", s, re.IGNORECASE
            )
        ):
            for j, row in enumerate(rows[:8]):
                if row.text.startswith("par ") and (people := _signature(row)):
                    return _published(a, meta, rows[:j], people, [l], m[1], m[2], None, m[3], m[4])
        if l.y > a.h * 0.79 and (
            m := re.fullmatch(
                r"(Rev\. [ÉE]col\. \(Terre Vie\)),\s*vol\.\s*(\d+),\s*(\d{4})\.?", s, re.IGNORECASE
            )
        ):
            for j, row in enumerate(rows[:8]):
                if "&" in row.text and (people := _signature(row)):
                    return _published(a, meta, rows[:j], people, [l], m[1], m[3], m[2], None)
    for j, row in enumerate(rows):
        if row.y > a.h * 0.45:
            continue
        if re.match(r"^\(?Référence\s*:", row.text, re.IGNORECASE) and j >= 2:
            citation = rows[j : j + 3]
            m = re.search(
                r",\s*(\d{4}),\s*«\s*(.*?)\s*»,\s*([^,]+),\s*Vol\.\s*(\d+),\s*\w+[-\w]*,\s*pp\.\s*(\d+[-–]\d+)",
                _join(citation),
                re.IGNORECASE,
            )
            if m and _fold(m[2]) == _fold(_join(rows[: j - 1])):
                return _published(
                    a, meta, rows[: j - 1], _signature(rows[j - 1]), citation, m[3], m[1], m[4], None, m[5]
                )
        if (
            row.size >= 11
            and re.match(r"^p\s*ar ", row.text)
            and re.search(r"\b[A-ZÀ-Ö]{3,}\b", row.text)
            and (people := _signature(row))
        ):
            return _forest(a, meta, row, people)
    if m := re.match(r"^N[°º]\s*(\d+)\s*·\s*[^0-9]+(\d{4})\s+([A-ZÀ-Ö ,’'-]{8,})$", rows[0].text):
        title = [l for l in rows if l.size >= 20 and l.y < a.h * 0.22]
        last = a.lines(a.count)
        for label in last:
            if label.text == "AUTEURS":
                people = [
                    (l.text[:-1], [l], [])
                    for l in last
                    if abs(l.x - label.x) < 4
                    and 0 < l.y - label.y < 100
                    and _PERSON.fullmatch(l.text.rstrip(","))
                    and l.text.endswith(",")
                ]
                return _published(a, meta, title, people, [rows[0]], m[3], m[2], None, m[1])
    return False


def apply(a, meta):
    """Read a French publication and locate its printed extent within a collected issue."""
    if cover := _cover(a):
        from .scope import locate

        # Some deposits have an additional citation cover inside the PDF.
        for p in range(2, min(5, a.count)):
            opening = " ".join(l.text for l in a.lines(p))
            if not re.search(r"(?i)\bto cite this version\s*:", opening) or not re.search(
                r"(?i)\bHAL Id\s*:", opening
            ):
                break
            a.article_start = p + 1
        _hal(a, meta, cover)
        locate(a, meta)
        return True
    return _standalone(a, meta)
