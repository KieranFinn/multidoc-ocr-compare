"""Recover printed Russian reference lists, endnotes and in-text citations.

A numbered byline note is a footnote, not a bibliography entry. A bracketed
citation can still be printed in an article with no bibliography of its own.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
import re

from .source import cyr, join, key

_HEADING = re.compile(
    r"(?:список(?:использованн(?:ой|ых)|используем(?:ой|ых))?"
    r"(?:литературы|источников)(?:и?(?:использованн(?:ой|ых))?(?:литературы|источников))?"
    r"|литература(?:иисточники)?|источникиилитература|библиография|библиографическийсписок"
    r"|нормативныеактырекомендуемыекпрочтению|учебникииучебныепособия"
    r"|цитируемаялитература|references|bibliography)$"
)
_LABEL = re.compile(
    r"^(?:список|литература|источники|библиогра|цитируемая|нормативные акты|"
    r"учебники и|references|bibliography)",
    re.I,
)
_ORDINAL = re.compile(r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})\s*[.)]0?)(?:\s|$|(?=[А-ЯЁA-Z]))")
_YEAR = re.compile(r"\b(?:1[5-9]|20)\d{2}[а-яa-z]?\b", re.I)
_BIBLIO = re.compile(
    r"\b(?:1[5-9]|20)\d{2}[а-яa-z]?\b|https?://|ISBN\b|\bURL\b|дата обращ|№|\bDOI\b|изд[-а]|"
    r"\b(?:Т|С|Ч|Vol|No|pp?|Ф|Оп|Л|Д)\.\s*\d+|//\s*\w+|(?:М|СПб)\.:",
    re.I,
)
_SURNAME = re.compile(r"^[А-ЯЁA-Z][а-яёa-zÀ-ž\-']{1,32},?\s+(?:[А-ЯЁA-Z]\.|[А-ЯЁA-Z]{2}\.)")
_STOP = re.compile(
    r"^(?:аннотация|abstract(?![=])|ключевые слова|keywords|приложени[ея](?=\s*(?:\d+\.?)?$)|appendix|"
    r"сведения об автор[ае]х?|об автор[ае]х?|about the authors?|acknowledg[e]?ments|"
    r"статья (?:принята|поступила)|для цитирования|для ссылки|for citation|"
    r"представлено в редакцию|дата поступления|получено редакцией|рецензент)\b",
    re.I,
)
_YEAR4 = re.compile(r"\b((?:1[5-9]|20)\d{2})[а-яa-z]?\b", re.I)
_FIELDS = (
    "authors",
    "authors_raw",
    "et_al",
    "year",
    "title",
    "source",
    "volume",
    "issue",
    "pages",
    "doi",
    "lang",
    "notice_no",
    "grammar",
    "layout",
    "container_title",
    "publisher",
    "editor",
)


@dataclass
class Region:
    first: int
    last: int
    name: str
    end_page: int | None = None


def _headings(rows):
    """Recover a heading even when the PDF encoder made each word a line."""
    hits = []
    for n, row in enumerate(rows):
        if len(row.text) > 80 or not _LABEL.match(row.text.replace("Cп", "Сп")):
            continue
        label = ""
        best = None
        for i in range(n, min(len(rows), n + 7)):
            l = rows[i]
            if l.page != row.page or abs(l.y - row.y) > 55 or len(l.text) > 80:
                break
            label += re.sub(r"(?<=библиография)\d+$", "", key(l.text).replace("cп", "сп"))
            if _HEADING.fullmatch(label):
                best = Region(n, i, label)
        if best and (not hits or hits[-1].last < n):
            if best.name == "литература" and row.text.islower() and not row.bold:
                continue
            hits.append(best)
    return hits


def _number(row):
    text = re.sub(r"^(\d) (\d)(?=\.)", r"\1\2", row.text)
    m = _ORDINAL.match(text)
    return int(m[1] or m[2]) if m else None


def _skip(a, row):
    h = a.pages[row.page - 1]["h"]
    if row.bottom < h * 0.045 or row.y > h * 0.957:
        return True
    if row.y < h * 0.12 and re.match(
        r"(?:ЖУРНАЛ «БИЗНЕС|ЭКОНОМИЧЕСКИЙ ЖУРНАЛ|ЭКОНОМИЧЕСКАЯ СОЦИОЛОГИЯ|"
        r"ДЕМОГРАФИЧЕСКОЕ ОБОЗРЕНИЕ|СОВРЕМЕННАЯ МИРОВАЯ ЭКОНОМИКА|"
        r"БИЗНЕС.ИНФОРМАТИКА|Перевод статьи:)",
        row.text,
        re.I,
    ):
        return True
    if a.profile == "corporate" and (row.x < 30 or row.end - row.x < 25 and row.bottom - row.y > 40):
        return True
    if row.text.isdigit() and (row.y > h * 0.9 or row.y < h * 0.13):
        return True
    return False


def _continuation_date(a, prev, row):
    """A wrapped publication date may resemble a footnote number."""
    return (
        a.profile == "world"
        and prev.page == row.page
        and prev.block == row.block >= 0
        and abs(row.x - prev.x) < 1
        and abs(row.size - prev.size) < .2
        and 7 < row.y - prev.y < 16
        and re.search(r"(?:19|20)\d\d\.$", prev.text)
        and re.match(
            r"^(?:[12]?\d|3[01])\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)"
            r"\.?\s+Режим доступа:\s+https?://", row.text
        )
    )


def _refs_region(a, rows, head):
    """Only the primary list; do not join translated abstracts or an appendix."""
    tail = []
    if a.profile in ("foresight", "informatics"):
        label = rows[head.first]
        # The heading may be stored after the complete list in the PDF.
        after = label.y - 1 if head.end_page else label.y + 2
        source = sorted(
            (
                l
                for l in rows
                if (l.page > label.page or l.page == label.page and l.y > after)
                and (not head.end_page or l.page <= head.end_page)
            ),
            key=lambda t: (t.page, t.y, t.x),
        )
    else:
        source = rows[head.last + 1 :]
    notes_page = None
    for i, l in enumerate(source):
        if (
            tail
            and a.profile == "sociology"
            and l.text.startswith("Journal of Economic Sociology.")
            and l.y < 54
        ):
            break
        if tail and re.match(r"^Приложени[ея]\s+(?:\d+|[А-ЯA-Z])[.: ]", l.text):
            break
        separated_number = (
            a.profile == "informatics"
            and l.text.isdigit()
            and i + 1 < len(source)
            and source[i + 1].page == l.page
            and abs(source[i + 1].y - l.y) < 2
            and 4 < source[i + 1].x - l.x < 35
        )
        if _skip(a, l) and not separated_number:
            continue
        if a.profile in ("hse", "demography", "sociology", "world", "society"):
            if notes_page == l.page:
                continue
            if (tail and _begins_note(a, l, source[i + 1] if i + 1 < len(source) else None)
                    and not _continuation_date(a, tail[-1], l)):
                notes_page = l.page
                continue
        if (
            a.profile == "society"
            and l.size >= 15
            and l.y > 40
            and not cyr(l.text)
            and re.search("[a-zA-Z]", l.text)
        ):
            break
        if (
            a.profile == "society"
            and l.size >= 13.5
            and not cyr(l.text)
            and re.search(r"[A-Z]{3,}\s+[A-Z]{2,}", l.text)
            and l.end > 280
        ):
            break
        if a.profile == "society" and re.fullmatch(r"(?:Таблица|Рисунок|Рис\.)\s*\d+\.?", l.text, re.I):
            break
        if a.profile == "school" and (
            l.size < 9.8 or l.x < 102 or l.y < 58 or l.text.startswith(("Редактор ", "Уважаемые читатели"))
        ):
            continue
        if a.profile == "corporate":
            if l.size >= 13.5 and tail and not cyr(l.text):
                break
            if l.y < 26:
                continue
        if a.profile == "hse":
            if l.y < 110:
                continue
            if l.size >= 11 and tail:
                break
            if l.size < 8.4:
                continue
        if a.profile in ("sociology", "demography"):
            if l.y < 52 or l.size < 10.5:
                continue
            if l.size > 12.3:
                break
        if a.profile == "informatics":
            if l.y < 60 or l.y > a.pages[l.page - 1]["h"] * 0.93:
                continue
            if l.y > a.pages[l.page - 1]["h"] * 0.89 and (
                l.text.isdigit() or re.match(r"БИЗНЕС.ИНФОРМАТИКА|BUSINESS INFORMATICS", l.text, re.I)
            ):
                continue
            if l.size > 10.3 or l.size > 9.5 and l.text.isupper() and len(l.text) > 20:
                break
        if a.profile == "media":
            if l.block < 0:
                o = a.ocr(l.page)["unified"][-l.block - 1]
                if o.get("type") in ("Title", "Section-header") and tail:
                    break
                if o.get("type") != "Text" or o.get("cross_page", {}).get("role") == "head":
                    continue
            low = 754 if l.size <= 10 and l.x > 130 else 722
            if l.y < 107 or l.y > low or l.x + 24 < rows[head.first].x or l.text.startswith("©"):
                continue
            if l.size >= 14:
                break
        if (
            _STOP.search(l.text)
            and not _ORDINAL.match(l.text)
            and not (tail and _number(tail[-1]) and len(tail[-1].text) < 5 and abs(tail[-1].y - l.y) < 3)
        ):
            break
        if _LABEL.match(l.text) and _HEADING.fullmatch(key(l.text)):
            if key(l.text) in ("references", "bibliography") or a.profile not in ("society", "corporate"):
                break
            continue
        if a.profile == "society" and l.size < 10.6 and not _number(l):
            if l.y > 600 and l.size < 9.8 or re.search(r"@", l.text) and l.size < 10:
                continue
        if a.profile == "foresight" and (l.size > 9.8 or l.size < 7.8):
            continue
        if a.profile == "world" and (l.size > 9.8 or l.size < 8):
            continue
        tail.append(l)
    return tail


def _numbered(rows):
    entries = []
    active = None
    for i, l in enumerate(rows):
        num = _number(l)
        expected = (active[0] + 1) if active else 1
        if not num and (l.text == str(expected) or re.match(r"^%d\s+[А-ЯЁA-Z]" % expected, l.text)):
            num = expected
        if num == expected + 1 and any(_number(q) == expected for q in rows[i + 1 : i + 5]):
            num = None
        if num and (
            (active is None and (num == 1 or l == rows[0]))
            or (active is not None and 1 <= num - active[0] <= 2)
        ):
            active = (num, [l])
            entries.append(active)
        elif active and not (num == 1 and active[0] > 1 and len(l.text) < 4):
            active[1].append(l)
    return entries


def _continued_organisation(a, lines, row):
    """Verify a split name by another printed occurrence and a merged OCR block."""
    from . import reference_overlap

    prev = lines[-1]
    if (row.page != prev.page + 1 or prev.y < a.pages[prev.page - 1]["h"] * .84
            or row.y > a.pages[row.page - 1]["h"] * .16 or abs(row.size - prev.size) > .2):
        return False
    before = re.search(r"\b[A-Z][a-z]{5,}$", prev.text)
    after = re.match(r"^([A-Z][a-z]+(?: [a-zA-Z]+){1,6})\. Режим доступа: https?://", row.text)
    if not before or not after or not re.search(r"[a-z] [A-Z]", after[1]):
        return False
    phrase = before[0] + " " + after[1]
    if len(phrase) < 25 or phrase not in a.full:
        return False
    uid = a.location(lines).get("uid")
    nxt = a.location(row).get("uid")
    block = reference_overlap._source(a, row.page, nxt) if nxt else None
    proof = (block or {}).get("cross_page") or {}
    return bool(uid and proof.get("role") == "head" and proof.get("merged_into") == uid)


def _hanging(a, rows):
    """Follow hanging indents or paragraph starts for the unnumbered journals."""
    if not rows:
        return []
    entries = []
    start = rows[0]
    margins = {}
    for row in rows:
        margins[row.page] = min(margins.get(row.page, row.x), row.x)
    last = None
    for row in rows:
        if row.page != start.page and row.y < 38:
            continue
        begin = not entries
        if a.profile == "foresight":
            # Even and odd pages have different margins.
            begin = begin or (
                abs(row.x - margins[row.page]) < 2.5
                and bool(re.match(r"^[A-ZА-ЯЁÀ-Ý0-9«“]", row.text))
                and (row.block != last.block or _YEAR.search(row.text))
            )
        elif a.profile == "society":
            begin = begin or (
                row.x % 279 >= 62 and row.x % 279 < 78 and (last is None or abs(last.y - row.y) > 3)
            )
        elif a.profile in ("media", "world"):
            begin = begin or (
                (
                    row.page != last.page
                    or row.y - last.y > 16
                    or (
                        a.profile == "media"
                        and row.y - last.y > 10
                        and row.block != last.block
                        and _YEAR.search(row.text)
                    )
                )
                and bool(re.match(r"^[A-ZА-ЯЁÀ-Ý«“\d]", row.text))
            )
            if begin and last and a.profile == "world" and row.page != last.page:
                begin = not _continued_organisation(a, entries[-1][1], row)
        elif a.profile == "hse":
            begin = begin or (
                (
                    abs(row.x - start.x) < 3.5
                    or abs(row.x - 105) < 3.5
                    or abs(row.x - 150) < 3.5
                    or abs(row.x - margins[row.page] - 28.3) < 2
                )
                and (last.page != row.page or row.y > last.y + 4)
            )
        elif a.profile in ("demography", "sociology"):
            begin = begin or (
                abs(row.x - start.x) < 3
                and (last.page != row.page or row.block != last.block and row.y > last.y + 4)
            )
        elif a.profile == "school":
            begin = begin or _BIBLIO.search(row.text)
        else:
            begin = begin or (
                (row.page != last.page or row.block != last.block)
                and (
                    _SURNAME.match(row.text)
                    or (row.y - last.bottom > 2 and bool(re.match(r"^[A-ZА-ЯЁ«“]", row.text)))
                )
            )
        if begin:
            entries.append((None, [row]))
        elif entries:
            entries[-1][1].append(row)
        last = row
    return entries


def _join(rows):
    text = join(re.sub(r"[§*]*�+\d?", "", l.text) for l in rows)
    if rows[0].block < 0:
        text = re.split(r"\s+©\s*Коммуникации\.\s*Медиа\.", text, maxsplit=1)[0]
    text = re.sub(r'(?:\+"[A-Z]{4,}\s*){2,}', "", text)
    text = re.sub(r"^(\d) (\d)(?=\.)", r"\1\2", text)
    text = re.sub(r"^(\d{1,3})\s*\.\s*0?\s*(?=[А-ЯЁA-Z])", r"\1. ", text)
    # Join broken URLs in the same publication, preserving a genuine slash.
    return re.sub(r"(?<=[/])\s+(?=[a-zA-Z0-9_-]+[./_-])", "", text)


def _candidate(a, rows, head):
    tail = _refs_region(a, rows, head)
    extra = []
    if a.profile == "school":
        for n, l in enumerate(tail):
            if l.text == "ПЕРИОДИЧЕСКИЕ ИЗДАНИЯ":
                extra = tail[n + 1 :]
                tail = tail[:n]
                break
    items = _numbered(tail) if a.profile in ("school", "society", "corporate", "informatics") else []
    if len(items) == 1 and len(tail) > 60 and _number(tail[0]) != 1:
        items = []
    if not items:
        items = _hanging(a, tail)
    result = []
    for n, lines in items:
        text = _join(lines)
        if len(text) < 10 or len(text) > 3200:
            continue
        if n is None and not _BIBLIO.search(text):
            continue
        result.append((n, lines, text))
    if extra:
        resources = []
        for l in extra:
            if re.search(r"^«[^»]+»", l.text):
                result.append((None, [l], l.text))
            elif re.match(r"^(?:y\s*)?https?://", l.text):
                resources.append([l])
            elif resources and l.block == resources[-1][-1].block:
                resources[-1].append(l)
        result.extend((None, l, re.sub(r"^y\s+", "", _join(l))) for l in resources)
    if result and any(_BIBLIO.search(t) for _, _, t in result):
        return result
    return []


_FAMILY = r"(?:(?:de|del|van|von|da|der|den|la|di)\s+){0,3}[A-ZА-ЯЁÀ-Ý][A-Za-zА-Яа-яЁёÀ-ž'’\-]{1,45}"
_INITIAL = r"(?:[A-ZА-ЯЁÀ-Ý]\.\s*){1,4}"
_PRINTED_NAME = re.compile(rf"(?:{_FAMILY},?\s+{_INITIAL})")
_NEXT_NAME = re.compile(
    rf"(?:,\s*(?:and\s+|&\s*)?|\s+(?:and|и|&)\s+)({_FAMILY},?\s+{_INITIAL}|{_INITIAL}{_FAMILY})"
)
_LEADING_DATE = re.compile(r"^\(?((?:1[5-9]|20)\d{2}[а-яa-z]?)\)?\.?\s+", re.I)
_IMPRINT = re.compile(
    r"\s+(?:(?:[–—-]\s*)?(?:М|Л|СПб|Мск|Санкт-Петербург|Москва|Новосибирск|"
    r"Минск|Екатеринбург|London|New York|Oxford|Cambridge|Paris|Moscow)\.?\s*:"
    r"|Пер\. с |Под ред\.|(?:URL|DOI)\s*:|https?://|Режим доступа:|Available at:)",
    re.I,
)
_JOURNAL_END = re.compile(
    r"\.\s+(?:(?:19|20)\d\d\b|Том |[ТС]\.\s*\d|Vol\.|No\.|№|Вып\.|"
    r"\d+\s*\(\d+\)|URL:|DOI:|М\.?:|СПб\.?:)|,\s+\d+(?:\s*\(\d+\))?,\s*\d+|"
    r"\s*[\u2013\u2014]\s*(?:\d{4}\b|№)|\s+https?://",
    re.I,
)


def _printed_fields(text, values):
    """The Russian 'Surname I.O. Title // Journal' also occurs without a year."""
    raw = _ORDINAL.sub("", text, count=1).lstrip()
    authors = []
    first = _PRINTED_NAME.match(raw)
    pos = 0
    if first:
        authors.append(first[0].strip())
        pos = len(first[0].rstrip())
        while (other := _NEXT_NAME.match(raw, pos)) is not None:
            authors.append(other[1].strip())
            pos = other.end() - len(other[0]) + len(other[0].rstrip())
        values["authors_raw"] = raw[:pos]
        values["authors"] = authors
        rest = raw[pos:].strip()
        et_al = re.match(r"^(?:,\s*)?(?:и\s+др\.|et al\.)\s*", rest, re.I)
        if et_al:
            values["et_al"] = True
            rest = rest[et_al.end() :]
    else:
        rest = raw
        # Institutional authors commonly have an explicit parenthesized year.
        body = re.match(r"^([^.,:;/()]{2,75})\s+(?=\((?:1[5-9]|20)\d{2}[а-яa-z]?\))", raw)
        if body:
            values["authors_raw"] = body[1]
            values["authors"] = [body[1]]
            rest = raw[body.end() :]
        elif any(len(z) > 85 or "://" in z or " // " in z for z in values.get("authors") or []):
            values["authors_raw"] = None
            values["authors"] = []
    date = _LEADING_DATE.match(rest)
    if date:
        values["year"] = date[1]
        rest = rest[date.end() :]
    if (not authors and rest == raw) or not rest or rest.startswith((",", "и др", "et al", "http")):
        return
    journal = None
    if re.search(r"(?<!:)//", rest):
        title, journal = re.split(r"(?<!:)//", rest, maxsplit=1)
        journal = _JOURNAL_END.split(journal, 1)[0]
    else:
        title = _IMPRINT.split(rest, 1)[0]
        if date:
            split = re.split(r"(?<=[а-яёa-z»])\.\s+(?=[A-ZА-ЯЁÀ-Ý])", title, maxsplit=1)
            if len(split) == 2 and re.search(r"\d|Journal\b|Review\b|Economics\b|Вестник\b", split[1]):
                title, journal = split
                journal = _JOURNAL_END.split(journal, 1)[0]
    title = re.split(r"\s+/\s+", title, maxsplit=1)[0].strip(" .:–—-")
    if 6 <= len(title) <= 360 and not re.search(r"\b(?:Vol|No|Вып|Т|С)\.\s*\d|№\s*\d|https?://", title):
        values["title"] = title
    if journal:
        journal = journal.strip(" .:–—-")
        if 3 <= len(journal) <= 150 and not re.search(r"^[\d\s.,]+$|https?://", journal):
            values["source"] = journal
    elif values.get("source") and (values["source"].startswith(")") or values["source"].isnumeric()):
        values["source"] = None
    for field, pattern in (
        ("issue", r"(?:№|\bNo\.)\s*(\d+(?:[-–]\d+)?)"),
        ("volume", r"\b(?:Т\.|Vol\.|Том)\s*(\d+)"),
        ("pages", r"\b(?:С\.|[PpрР]{1,2}\.)\s*(\d+)\s*[-–—]\s*(\d+)"),
    ):
        if match := re.search(pattern, rest):
            values[field] = "-".join(match.groups())


def _fields(text, *, note=False):
    from metapy import refs as grammar

    if note and not grammar._fref_has_biblio_evidence(text):
        values = {k: None for k in _FIELDS}
        values.update(authors=[], et_al=False)
    else:
        fields = grammar._extract_fields(text, tailflow=note)
        values = {k: fields.get(k) for k in _FIELDS}
        if any(k in grammar.T_NULL_KEYS for k in grammar._validate_fields(fields)):
            values["title"] = None
        if cyr(text):
            values["lang"] = "ru"
        if not note:
            _printed_fields(text, values)
    return values


def _entry(a, num, lines, text, *, note=False):
    loc = a.location(lines)
    if note:
        loc["page_end"] = lines[-1].page
    else:
        loc["style"] = "numbered" if num is not None else "authoryear"
    return dict(
        loc,
        num=num,
        raw=text,
        **_fields(text, note=note),
        confidence={"level": "mid", "source": "ru_printed_note" if note else "ru_printed_reference"},
    )


# Inline citations are independent of the availability of a reference list.
_SQUARE = re.compile(r"\[[^\[\]]{1,500}\]")
_PAREN = re.compile(r"\([A-ZА-ЯЁÀ-Ý][^()\[\]]{1,200}?(?:1[5-9]|20)\d\d[^()\[\]]{0,60}\)")
_BOOK = re.compile(
    r"\((?:Moscow|London|New York|М\.|Москва|СПб\.)\s*:\s*"
    r"[^()\[\]]{2,80},\s*(?:1[5-9]|20)\d\d\)"
)
_ATTRIBUTION = re.compile(r"\bИсточник:\s*htt\s*ps?://[^\s]{8,}", re.I)
_SELF = re.compile(
    r"^(?:\*+\s*)?(?:цитирование|для цитирования|для ссылки|citation|for citation|"
    r"please cite|как цитировать)\s*[:.]",
    re.I | re.M,
)
_NUMBERS = re.compile(
    r"\s*[1-9]\d{0,2}(?:\s*[-–—]\s*[1-9]\d{0,2})?"
    r"(?:\s*[,;]\s*(?:(?:[сcpл]|стр|pp)\.?\s*)?[1-9]\d{0,3}(?:\s*[-–—]\s*\d+)?)?\s*"
    r"(?:;\s*[1-9]\d{0,2}(?:\s*,\s*(?:[сcpл]|стр|pp)\.?\s*\d+(?:\s*[-–—]\s*\d+)?)?\s*)*",
    re.I,
)
_NUMBER_SERIES = re.compile(
    r"\s*[1-9]\d{0,2}(?:\s*[-–—]\s*[1-9]\d{0,2})?"
    r"(?:\s*[,;]\s*[1-9]\d{0,2}(?:\s*[-–—]\s*[1-9]\d{0,2})?)+\s*"
)
_NAME = re.compile(r"[A-ZА-ЯЁÀ-Ý][A-Za-zА-Яа-яЁёÀ-ž’'\-]{1,45}")
_PREFIX = re.compile(r"^(?:(?:см|напр|ср|см\. также|see|например|также)\.?\s*[:,]?\s*)+", re.I)


def _first_word(text):
    m = _NAME.search(_PREFIX.sub("", text.strip()))
    return m.group() if m else None


def _num_list(value, limit, *, comma_groups=False):
    numbers = []
    text = value.strip(" []")
    if comma_groups and _NUMBER_SERIES.fullmatch(text):
        text = text.replace(",", ";")
    for item in text.split(";"):
        match = re.match(r"\s*(\d+)(?:\s*[-–—]\s*(\d+))?", item)
        if not match:
            continue
        lo = int(match[1])
        hi = int(match[2] or lo)
        if lo <= hi <= max(limit, lo) and hi - lo <= 100:
            numbers.extend(range(lo, hi + 1))
    return numbers


class _Index:
    """Link only when the printed number or author/year identifies one target."""

    def __init__(self, refs, profile=None):
        self.refs = refs
        self.comma_groups = profile == "informatics"
        self.numbers = defaultdict(list)
        self.ay = defaultdict(list)
        for i, r in enumerate(refs):
            if r.get("style") == "footnote":
                continue
            if str(r.get("num")).isdigit():
                self.numbers[int(r["num"])].append(i)
            raw = r.get("raw") or ""
            name = _first_word(raw)
            if name:
                year = str(r.get("year") or "")[:4]
                match = _YEAR4.search(raw)
                for y in {year, match[1] if match else ""} - {""}:
                    self.ay[key(name), y].append(i)

    def resolve(self, span):
        if span["kind"] == "numeric":
            nums = _num_list(span["citation_text"], len(self.refs), comma_groups=self.comma_groups)
            groups = [self.numbers.get(n, []) for n in nums]
        else:
            year = str(span.get("year") or "")[:4]
            names = span.get("authors") or []
            groups = [self.ay.get((key(names[0]), year), [])] if names else []
            name = names[0] if names else None
            for component in span["citation_text"].split(";")[1:]:
                y = _YEAR4.search(component)
                if y:
                    name = _first_word(component[: y.start()]) or name
                    groups.append(self.ay.get((key(name), y[1]), []))
        targets = list(dict.fromkeys(c[0] for c in groups if len(c) == 1))
        span["linked_refs"] = [
            dict(index=i, num=self.refs[i].get("num"), uid=self.refs[i].get("uid")) for i in targets
        ]
        span["n_candidates"] = sum(map(len, groups))
        span["confidence"] = (
            "exact" if targets and all(len(g) == 1 for g in groups) else "partial" if targets else "unlinked"
        )
        span.pop("candidate_refs", None)
        if "link_basis" in span:
            span["link_basis"] = "ru_printed_citation"


def _page_text(rows):
    starts = []
    parts = []
    n = 0
    last = ""
    for l in rows:
        if parts and re.search(r"[а-яёa-z]{2}-$", last) and re.match("[а-яёa-z]", l.text):
            parts[-1] = last[:-1]
            n -= 1
        elif parts:
            parts.append(" ")
            n += 1
        starts.append(n)
        last = l.text
        parts.append(last)
        n += len(last)
    return "".join(parts), starts


def _matches(a, text, index):
    for regex in (_SQUARE, _PAREN):
        if regex is _PAREN and not index.ay:
            continue
        for match in regex.finditer(text):
            value = match[0][1:-1]
            year = name = None
            if regex is _SQUARE and (
                _NUMBERS.fullmatch(value) or index.comma_groups and _NUMBER_SERIES.fullmatch(value)
            ):
                numbers = _num_list(value, len(index.refs), comma_groups=index.comma_groups)
                if not numbers or (index.numbers and numbers[0] > max(index.numbers)):
                    continue
                if not index.numbers and not (
                    a.profile in ("informatics", "society", "media")
                    and (index.refs or len(set(_SQUARE.findall(text))) > 1 or a.profile == "informatics")
                ):
                    continue
                kind = "numeric"
            else:
                y = _YEAR.search(value)
                if not y:
                    continue
                name = _first_word(value[: y.start()])
                year = y[0]
                if not name and not re.match(r"\d{4}\.\s*\d+\s*\(\d+\)\s*:\s*\d+", value):
                    continue
                if regex is _PAREN and not index.ay.get((key(name), year[:4])):
                    continue
                kind = "parenthetical"
            yield match, kind, name, year
    if not index.refs:
        for match in _BOOK.finditer(text):
            if re.search(
                r"\b(?:book|книг\w*|издан\w*)\b|[»”]", text[max(0, match.start() - 180) : match.start()], re.I
            ):
                yield match, "parenthetical", None, _YEAR.search(match[0])[0]
        for match in _ATTRIBUTION.finditer(text):
            yield match, "narrative", None, None


def _cross_page_spans(a, old, current, pages):
    """OCR can concatenate a page-end block with the opening of the next page.

    Only relocate a marker absent from the printed page and present on the
    next one. A new native citation may already cover it, including as one
    member of a multi-work citation.
    """
    if not old:
        return current
    native = {
        p: " ".join(l.text for l in group) for p, group in pages.items() if all(l.block >= 0 for l in group)
    }
    compact = {p: re.sub(r"\s+", "", t.casefold()) for p, t in native.items()}
    words = {p: key(t) for p, t in native.items()}
    tags = defaultdict(list)
    for span in current:
        tags[span["page"]].append((span["kind"], span["citation_text"]))
    originals = {id(s) for s in old}
    revised = []
    for span in current:
        p = span["page"]
        if id(span) not in originals or p not in native or p + 1 not in native:
            revised.append(span)
            continue
        numeric = span.get("kind") == "numeric"
        normalize = (lambda s: re.sub(r"\s+", "", s.casefold())) if numeric else key
        source = compact if numeric else words
        marker = normalize(span["citation_text"])
        if not marker or marker in source[p] or marker not in source[p + 1]:
            revised.append(span)
            continue
        block = next((o for o in a.ocr(p).get("unified", []) if o.get("uid") == span.get("uid")), {})
        crossing = block.get("cross_page", {}).get("role") == "tail"
        if not crossing:
            # Without explicit cross-page evidence, require matching nearby words.
            sentence = span.get("sentence") or ""
            start, end = span["offset"]
            left = key(sentence[max(0, start - 43) : start])[-20:]
            right = key(sentence[end : end + 43])[:20]
            if not any(len(t) >= 12 and t in words[p + 1] for t in (left, right)):
                revised.append(span)
                continue
        if any(
            (marker == normalize(t) if numeric else marker in normalize(t))
            for kind, t in tags[p + 1]
            if kind == "numeric" or not numeric
        ):
            continue
        # No native match was extracted. Keep the old sentence and offset, but
        # align the page and uid with the physical continuation block.
        target = next(
            (
                o
                for o in a.ocr(p + 1).get("unified", [])
                if marker in normalize(o.get("main_text") or "")
                and o.get("cross_page", {}).get("merged_into") == span.get("uid")
            ),
            None,
        )
        if target:
            span = dict(span, page=p + 1, uid=target["uid"])
        revised.append(span)
    return revised


def _spans(a, rows, index, old):
    current = list(old)
    seen = Counter((z.get("page"), key(z.get("citation_text"))) for z in old)
    evidence = []
    pages = defaultdict(list)
    for l in rows:
        if not _skip(a, l):
            pages[l.page].append(l)
    for page, lines in pages.items():
        text, starts = _page_text(lines)
        if "[" not in text and "(" not in text and "источник:" not in text.lower():
            continue
        for match, kind, name, year in _matches(a, text, index):
            tag = (page, key(match[0]))
            if seen[tag]:
                seen[tag] -= 1
                continue
            start, end = match.span()
            left = max(0, start - 300)
            left = max(left, text.rfind(". ", left, start) + 2 if ". " in text[left:start] else 0)
            stop = text.find(". ", end, end + 180)
            right = stop + 1 if stop >= 0 else min(len(text), end + 180)
            sentence = text[left:right]
            printed = lines[bisect_right(starts, start) - 1 : bisect_right(starts, end - 1)]
            if _SELF.match(printed[0].text):
                continue
            loc = a.location(printed)
            span = dict(
                page=page,
                uid=loc["uid"],
                kind=kind,
                sentence=sentence,
                raw=sentence,
                citation_text=match[0],
                offset=[start - left, end - left],
                authors=[name] if name else None,
                year=year,
            )
            index.resolve(span)
            current.append(span)
            evidence.extend(printed)
    current = _cross_page_spans(a, old, current, pages)
    return sorted(current, key=lambda z: z["page"]), evidence


_NOTE = re.compile(r"^(\d{1,3}|\*{1,3}|†|‡)(?:\s+|(?=[A-ZА-ЯЁ«])|$)")
_OCR_NOTE = re.compile(r"^(?:\$?\s*\^\s*\{\s*(\d{1,3})\s*\}\s*\$?\s*|([¹²³])\s*)")
_NOTE_LAYOUT = {
    # lower and upper type size, upper bound on indentation, lowest relative y
    "school": (7.8, 8.2, 155, 0.69),
    "society": (9.4, 11.2, 84, 0.52),
    "world": (8.8, 9.2, 75, 0.57),
    "hse": (8.7, 9.2, 110, 0.59),
    "corporate": (9.8, 10.1, 120, 0.65),
    "sociology": (5.5, 10.2, 180, 0.60),
    "demography": (6.8, 9.1, 115, 0.64),
}


def _begins_note(a, l, next_line):
    if a.profile not in _NOTE_LAYOUT:
        return None
    lo, hi, x, y = _NOTE_LAYOUT[a.profile]
    h = a.pages[l.page - 1]["h"]
    if not lo <= l.size <= hi or not y * h < l.y < h * 0.937 or not 30 < l.x <= x:
        return None
    if a.profile == "hse" and l.x < 88:
        return None
    m = _NOTE.match(l.text)
    if not m:
        return None
    s = l.text[m.end() :]
    if not s:
        if not next_line or next_line.page != l.page or next_line.block != l.block:
            return None
        if abs(next_line.y - l.y) > 4 or not 3 < next_line.x - l.x < 38:
            return None
        s = next_line.text
    if not re.search(r"[A-Za-zА-Яа-яЁё]{2,}", s) or not re.match(r"^(?:[A-ZА-ЯЁ«„“*\"(]|https?://|www\.)", s):
        return None
    return m.group(1)


def _printed_notes(a, rows):
    results = []
    current = []
    number = None
    for i, l in enumerate(rows):
        marker = _begins_note(a, l, rows[i + 1] if i + 1 < len(rows) else None)
        if current:
            prev = current[-1]
            if (
                marker
                or l.page != prev.page
                or abs(l.y - prev.y) > 16
                or l.y < prev.y - 4
                or abs(l.size - prev.size) > 1.2
                and prev.block != l.block
                or a.profile in ("demography", "world", "sociology", "corporate")
                and l.block != prev.block
            ):
                current = []
        if marker:
            number = marker
            results.append((number, current))
        if current or marker:
            current.append(l)
    for number, lines in results:
        text = _NOTE.sub("", _join(lines), count=1)
        if len(text) > 12 and len(text) < 3200 and not re.match(r"^\*+\s*\*", text):
            yield number, lines, text


def _ocr_notes(a, rows):
    for l in rows:
        if l.block >= 0 or l.y < a.pages[l.page - 1]["h"] * 0.48:
            continue
        block = a.ocr(l.page)["unified"][-l.block - 1]
        if block.get("type") != "Footnote":
            continue
        match = _OCR_NOTE.match(l.text)
        if match:
            number = match[1] or match[2].translate(str.maketrans("¹²³", "123"))
        elif l.text.startswith("\x04 ") and _PRINTED_NAME.match(l.text[2:]):
            # The glyph is present but the number is undecodable. Never infer it.
            yield None, [l], l.text[2:]
            continue
        else:
            match = _NOTE.match(l.text)
            if not match:
                continue
            number = match[1]
        text = l.text[match.end() :].strip()
        if len(text) > 12 and "�" not in text:
            yield number, [l], text


def _repair_note_fragments(a, meta):
    """Reject folios or inset formula fragments masquerading as numbered notes."""
    notes = meta["footnote_refs"]
    corrected = []
    for note in notes:
        raw = (note.get("raw") or "").strip()
        if not raw:
            continue
        if len(raw) <= 12:
            p = note["page"]
            block = next((o for o in a.ocr(p).get("unified", []) if o.get("uid") == note.get("uid")), {})
            source = block.get("main_text") or ""
            if block.get("type") in ("Page-number", "Page-footer") and source.strip().isdigit():
                continue
            if note.get("box") and block.get("type") == "Footnote" and not source.startswith("<sup>"):
                x, y, r, b = note["box"]
                if any(
                    n["page"] == p
                    and n.get("box")
                    and n["box"][0] < x < r < n["box"][2]
                    and n["box"][1] < (y + b) / 2 < n["box"][3]
                    and len(n.get("raw") or "") > len(raw) * 3
                    for n in notes
                ):
                    continue
            if re.fullmatch(r"См\.[.:]?", raw, re.I) and re.search(r"См\.\s+https?://", source, re.I):
                text = re.split(r"</sup>\s*", source, maxsplit=1)[-1]
                if text.startswith(raw) and "<sup>" not in text:
                    note = dict(note, raw=" ".join(text.split()))
        corrected.append(note)
    if corrected != notes:
        meta["footnote_refs"] = corrected
        a.changes["footnote_refs"] = "ru_footnote_fragment_check"


def _notes(a, meta, body, ocr):
    _repair_note_fragments(a, meta)
    notes = list(meta.get("footnote_refs") or [])
    seen = {(z["page"], str(z.get("num"))): i for i, z in enumerate(notes)}
    added = []
    evidence = []
    for number, lines, text in [*_printed_notes(a, body), *_ocr_notes(a, ocr)]:
        tag = (lines[0].page, str(number))
        if tag in seen:
            i = seen[tag]
            if i is not None:
                raw = notes[i]["raw"]
                if key(text)[:18] in key(raw)[:25] and (
                    len(raw) > len(text) + 6
                    and re.search(r"<sup>|\^\{", raw)
                    or lines[0].block >= 0
                    and len(text) > len(raw) * 1.15
                ):
                    notes[i] = _entry(a, number, lines, text, note=True)
                    evidence.extend(lines)
            continue
        seen[tag] = None
        added.append((_entry(a, number, lines, text, note=True), lines))
    if added or evidence:
        values = sorted(notes + [n for n, _ in added], key=lambda z: (z["page"], (z.get("box") or [0, 0])[1]))
        a.set(meta, "footnote_refs", values, evidence or added[0][1], "ru_printed_footnote")
    if added or "footnote_refs" in a.changes:
        notes = meta["footnote_refs"]
        audit = meta.setdefault("footnote_ref_validation", {})
        audit.update(entry_count=len(notes), per_page=dict(Counter(str(n["page"]) for n in notes)))
        audit["candidate_blocks"] = max(audit.get("candidate_blocks", 0), len(notes))


def _publication(text):
    if re.search(r"ПАМЯТКА ДЛЯ АВТОРОВ ЖУРНАЛА", text, re.I):
        return "投稿须知中的著录与引用示例"
    if re.search(r"Новинки [«\"]{1}[^»\"]{2,60}[»\"] для школы", text, re.I) and re.search(
        r"учебно-методические комплекты|учебник.{0,30}класс", text, re.I
    ):
        return "出版社新书介绍中的分册说明"
    return None


def _description(a, front):
    for pattern, label in (
        (r"СВЕДЕНИЯ ОБ АВТОРАХ", "作者简介汇编"),
        (r"Перевод статьи|перевод с англ", "译文"),
        (r"интервью|беседа с |беседовала|встреча участников", "访谈记录"),
        (r"кругл(?:ый|ого) стол|стенограмма", "圆桌讨论稿"),
        (r"обращение|главного редактора|уважаемые читатели", "编者按"),
        (r"научная жизнь|конференци|событие", "会议资料"),
        (r"рецензи|дайджест|обзоры и", "书评或综述"),
        (r"олимпиад|экзаменационн|задачи|тест на", "教学试题"),
    ):
        if re.search(pattern, front[:650], re.I):
            return label
    return "教学刊物正文" if a.profile == "school" else "原刊正文"


def _check_absence(a, meta, rows, ocr, heads, form):
    """Two independent text readings, including the tail and small print."""
    missing_ref = not meta.get("references")
    missing_cite = not (meta.get("footnote_refs") or meta.get("citation_spans"))
    if not missing_ref and not missing_cite:
        return
    pages = [a.start, a.count]
    description = _description(a, join(l.text for l in rows[:40]))
    coverage = Counter()
    for l in rows + ocr:
        coverage[l.page] += len(l.text)
    incomplete = any(coverage[p] < 30 for p in range(a.start, a.count + 1))
    if missing_ref:
        suspect = heads or _headings(ocr)
        if form:
            a.absent(
                meta, "references", form + "属于正文，没有独立引用文献表。", "ru_nonarticle_format", pages
            )
        elif incomplete or suspect:
            a.flags["references"] = "有疑似书目标题或原刊页缺少可读文本，需核对书目。"
        else:
            # Protect unlabelled lists with a run of numbered, dated publications.
            dense = any(
                len(
                    {
                        key(l.text)[:40]
                        for l in seq
                        if len(l.text) < 800
                        and _YEAR.search(l.text)
                        and (
                            _ORDINAL.match(l.text)
                            and re.search(r"//|№|ISBN|doi|\b[Сс]\.\s*\d+", l.text)
                            or _PRINTED_NAME.match(l.text)
                            and not re.search(r"[А-ЯЁA-Z]\.\s*[:—–-]\s", l.text[:58])
                        )
                    }
                )
                >= 2
                for seq in (rows, ocr)
            )
            if dense:
                a.flags["references"] = "文中有多条出版物信息，需核对是否为无标题书目。"
            else:
                extra = "页下注已另列。" if meta.get("footnote_refs") else ""
                a.absent(
                    meta,
                    "references",
                    description + "逐页核对原刊文字及 OCR，未见书目标题或独立文献列表。" + extra,
                    "ru_fulltext_no_reference_list",
                    pages,
                )
    if missing_cite:
        if form:
            a.absent(
                meta,
                "citations_or_footnotes",
                form + "属于正文，未见正文引文标注或脚注。",
                "ru_nonarticle_format",
                pages,
            )
        elif incomplete:
            a.flags["citations_or_footnotes"] = "部分页面无可读正文，需核对引文和脚注。"
        else:
            # An unaccounted for numbered superscript in a printed note or an
            # unresolved bracketed work is a review signal, not negative evidence.
            signals = any(
                re.search(
                    r"\[(?:\d{1,3}(?:\s*[,;]\s*[сcp]\.?\s*\d+)?|"
                    r"[А-ЯЁA-Z][^][]*?(?:18|19|20)\d\d[а-яa-z]?)\]",
                    l.text,
                )
                for l in rows
            )
            if signals:
                a.flags["citations_or_footnotes"] = "方括号可能含引文，需复查。"
            else:
                extra = "文末书目另列。" if meta.get("references") else ""
                a.absent(
                    meta,
                    "citations_or_footnotes",
                    description + "核对原刊正文、页底小字及 OCR，未见引文标注或独立脚注。" + extra,
                    "ru_fulltext_no_citations_or_notes",
                    pages,
                )


def _body(a, rows, head):
    if not head:
        return rows
    if a.profile in ("foresight", "informatics"):
        h = rows[head.first]
        return [l for l in rows if l.page < h.page or l.page == h.page and l.y < h.y]
    return rows[: head.first]


def _has_work(note):
    text = note["raw"]
    if (
        note.get("style") == "footnote"
        and note.get("title")
        and note.get("year")
        and isinstance(note.get("confidence"), dict)
        and note["confidence"].get("source") == "ru_printed_note_work"
    ):
        return True
    if _YEAR.search(text) and re.match(r"^(?:[А-ЯA-ZЁР]\.\s*){1,3}[А-ЯA-ZЁ][\w-]+", text):
        return True
    return bool(
        re.search(
            r"https?://|//|[Тт]\.\s*\d+|[Сс]\.\s*\d+|ISBN|DOI|изд-во|"
            r"(?:М|СПб)\.:|Москва[:,]|, \d{4}, p\.|\b(?:Press|Journal|Quarterly|Vol\.|Oxford)\b",
            text,
        )
    )


def _split_note_sources(a, meta):
    """Refresh old footnote-only lists after separating several notes in one block."""
    refs = meta["references"]
    if not refs or any(r.get("style") != "footnote" for r in refs):
        return
    if not any(re.search(r"<sup>|\^\{", r["raw"]) or not _has_work(r) for r in refs):
        return
    cleaned = []
    for n in meta["footnote_refs"]:
        text = n["raw"]
        if (
            not _has_work(n)
            or len(text) < 32
            or re.search(r"(?:<sup>|\^\{)", text)
            or text.startswith(("Там же", "Ibid"))
        ):
            continue
        loc = {k: n.get(k) for k in ("uid", "page", "box", "raw", "num")}
        cleaned.append(
            dict(
                loc,
                **_fields(text),
                style="footnote",
                confidence={"level": "mid", "source": "ru_bibliographic_footnote"},
            )
        )
    if cleaned and cleaned != refs:
        meta["references"] = cleaned
        a.changes["references"] = "ru_bibliographic_footnote"
        r = cleaned[0]
        a.evidence["references"] = dict(
            page=r["page"],
            box=r["box"],
            uid=r["uid"],
            rule="ru_bibliographic_footnote",
            quote=r["raw"][:350],
            page_end=cleaned[-1]["page"],
        )
        if meta.get("citation_spans"):
            index = _Index(cleaned, a.profile)
            for span in meta["citation_spans"]:
                index.resolve(span)


_RESOURCE = re.compile(
    r"^[ð√•]\s*(?:https?://|www\.|Федеральный закон|Постановление|"
    r"Положение о|Гражданский кодекс|Об утверждении|Указание|Порядок взаимодействия)",
    re.I,
)
_STATUTE = re.compile(r"^(?:Федеральный закон №|Закон РФ №|Налоговый кодекс Российской Федерации)")


def _teaching_resources(a, rows):
    """A teaching plan can give a short indented list in one text column."""
    for head in rows:
        if not head.bold or not re.fullmatch(r"(?i)образовательные ресурсы\s*:", head.text):
            continue
        w = a.pages[head.page - 1]["w"]
        part = sorted(
            (l for l in rows if l.page == head.page and head.y < l.y and
             head.x - 0.1 * w < l.x and l.end < head.x + 0.43 * w and abs(l.size - head.size) < 1),
            key=lambda l: (l.y, l.x),
        )
        items = []
        previous = head
        for line in part:
            if line.y - previous.y > head.size * 1.65:
                break
            if abs(line.x - head.x) < 4 and line.y - previous.y > 3:
                if not re.match(r"^(?:Сайт\s*$|Сайт\s+|[А-ЯЁ][а-яё-]{2,}\s+[А-ЯЁ]\.)", line.text):
                    break
                items.append([])
            if not items:
                break
            items[-1].append(line)
            previous = line
        candidates = [(None, group, " ".join(l.text for l in group)) for group in items]
        if len(candidates) >= 2 and all(
            re.fullmatch(r"Сайт\s+.{1,80}\s+[-—–]\s+https?://\S+", text)
            or re.search(r"(?:19|20)\d{2}\.\s+\d{1,4}\s+с\.$", text)
            for _, _, text in candidates
        ):
            return candidates
    return []


def _resources(a, rows):
    """Some teaching articles put the reading list in a sidebar with no text header."""
    tail = [l for l in rows if l.page >= a.count - 1 and 9.8 <= l.size <= 10.2 and l.x >= 115]
    links = sum(bool(re.match(r"^[ð√•]\s*(?:https?://|www\.)", l.text)) for l in tail)
    laws = any(l.text.startswith("Основные законодательные акты") for l in rows)
    if links < 3 and not laws:
        return []
    items = []
    for l in tail:
        if _RESOURCE.match(l.text) or laws and _STATUTE.match(l.text):
            items.append([l])
        elif (
            items
            and len(l.text) > 1
            and (
                l.block == items[-1][-1].block
                or l.page == items[-1][-1].page
                and 0 < l.y - items[-1][-1].y < 13
                or l.page == items[-1][-1].page + 1
                and l.y < 100
            )
        ):
            items[-1].append(l)
    return [(None, group, re.sub(r"^[ð√•]\s*", "", _join(group))) for group in items]


def _start_y(a, raw):
    """In a shared first page skip the end of the preceding paper."""
    if a.profile != "corporate":
        return 0
    title = getattr(a, "title_rows", None)
    if title:
        return min(l.y for l in title)
    numbered = 0
    for l in raw:
        if _number(l):
            numbered += 1
        if numbered > 1 and l.size >= 13.5 and cyr(l.text) and l.x > 40:
            return l.y
    return 0


def _primary(a, rows, heads):
    ru = [h for h in heads if h.name not in ("references", "bibliography")]
    if a.profile == "foresight" and heads and not ru:
        # Early issues put an unlabelled author-year list immediately before
        # the English translation. The heading 'References' belongs to its copy.
        candidates = defaultdict(list)
        for n, l in enumerate(rows):
            if (
                a.start < l.page < rows[heads[0].first].page
                and 7.8 <= l.size <= 9.5
                and l.y > 38
                and l.x < 110
                and re.match(r"^[A-ZА-ЯЁÀ-Ý]", l.text)
                and re.search(r"\((?:19|20)\d\d[a-zа-я]?\)", l.text)
            ):
                candidates[l.page].append(n)
        dense = [p for p, g in candidates.items() if len(g) >= 3]
        if dense:
            start = end = max(dense)
            while start - 1 in dense:
                start -= 1
            first = min(candidates[start], key=lambda n: rows[n].y)
            return Region(first, first, "unnumbered", end)
    if not ru:
        return heads[-1] if heads else None
    if len(ru) > 1 and a.profile in ("foresight", "hse"):
        return max(ru, key=lambda h: (rows[h.first].size, h.first))
    return ru[0]


def _remove_reference_notes(a, meta, head, cut):
    """A numbered reference can have the same OCR type as a page footnote."""
    if not head and not cut:
        return
    kept = []
    for note in meta["footnote_refs"]:
        page = note["page"]
        box = note.get("box")
        y = None
        if box and (page == a.start and cut or head and head.page == page):
            ratio = a.pages[page - 1]["h"] / (a.ocr(page).get("h") or a.pages[page - 1]["h"])
            y = box[1] * ratio
        if page == a.start and y is not None and y < cut - 3:
            continue
        if head and page > head.page:
            continue
        if head and page == head.page:
            if y is not None and y >= head.y - 5:
                continue
            t = key(note.get("raw"))[:24]
            if len(t) > 7 and any(t in key(r["raw"])[:55] for r in meta["references"]):
                continue
        kept.append(note)
    if kept != meta["footnote_refs"]:
        meta["footnote_refs"] = kept
        a.changes["footnote_refs"] = "ru_exclude_reference_numbers"


def _recover(a, meta, rows, head):
    refs = meta.get("references") or []
    from_notes = refs and all(r.get("style") == "footnote" for r in refs)
    if not head:
        if a.profile == "society" and (not refs or from_notes) and (resources := _teaching_resources(a, rows)):
            a.set(
                meta,
                "references",
                [_entry(a, *item) for item in resources],
                [l for _, group, _ in resources for l in group],
                "ru_printed_teaching_resources",
            )
            return
        if a.profile == "school" and (not refs or from_notes):
            resources = _resources(a, rows)
            if len(resources) >= 3:
                a.set(
                    meta,
                    "references",
                    [_entry(a, *item) for item in resources],
                    resources[0][1],
                    "ru_printed_resource_list",
                )
                return
        if from_notes and not any(_has_work(r) for r in refs):
            a.clear(meta, "references", "ru_non_bibliographic_notes")
        return
    candidates = _candidate(a, rows, head)
    if not candidates:
        return
    old_start = refs[0].get("page", 0) if refs else 0
    primary = rows[head.first].page
    changed = (
        not refs
        or from_notes
        or a.profile == "school"
        or a.profile in ("hse", "sociology", "demography", "media")
        or a.profile in ("corporate", "informatics")
        and candidates[0][0] is not None
        or a.profile == "society"
        and candidates[0][0] == 1
        or a.profile in ("foresight", "world")
        and (len(candidates) > len(refs) or old_start > primary or head.name == "unnumbered")
    )
    if changed:
        values = [_entry(a, *item) for item in candidates]
        rule = "ru_printed_reference_list"
        if a.profile == "world" and values != refs:
            proof = []
            for index, (_, lines, raw) in enumerate(candidates):
                for offset, (prev, nxt) in enumerate(zip(lines, lines[1:]), start=1):
                    if _continuation_date(a, prev, nxt):
                        action = "wrapped_date"
                    elif prev.page != nxt.page and _continued_organisation(a, lines[:offset], nxt):
                        action = "continued_organisation"
                    else:
                        continue
                    proof.append(dict(index=index, action=action, page=prev.page, page_end=nxt.page,
                                      lines=[prev.text, nxt.text], raw=raw))
            if proof:
                rule = "ru_world_reference_boundary"
                a.evidence["world_reference_boundary"] = dict(rule=rule, items=proof)
        a.set(
            meta,
            "references",
            values,
            rows[head.first : head.last + 1] + candidates[0][1],
            rule,
        )


def _bibliography_footer(a, head):
    """Require a body superscript, a separate small-print area and matching OCR."""
    if a.profile != "foresight" or key(head.text) != "библиография" or head.block < 0:
        return []
    p = head.page
    page = a.pages[p - 1]
    h = page["h"]
    rows = a.rows(p)
    marks = set()
    for i, (numbers, _) in (page.get("note_markers") or page.get("superscripts") or {}).items():
        if rows[int(i)].y < head.y:
            marks.update(re.findall(r"\d+", numbers))
    if not marks:
        return []
    below = sorted((l for l in rows if head.y < l.y < h * .945), key=lambda l: l.y)
    fine = [l for l in below if l.y > h * .82 and 7.8 <= l.size <= 8.2]
    if not fine or below[-len(fine):] != fine:
        return []
    prior = below[:-len(fine)]
    if (len(prior) < 2 or not all(8.6 <= r.size <= 9.4 for r in prior[-2:])
            or fine[0].y < prior[-1].bottom + 4 or abs(fine[0].x - min(l.x for l in prior)) > 2):
        return []
    groups = []
    for l in fine:
        start = re.match(r"^([1-9]\d{0,2})\s+(?=https?://|[А-ЯЁ])", l.text)
        if start:
            number = start[1]
            if (number not in marks or abs(l.x - fine[0].x) > 1
                    or groups and int(number) != int(groups[-1][0]) + 1):
                return []
            groups.append((number, [l]))
        elif groups and 3 <= l.x - fine[0].x <= 9 and l.y - groups[-1][1][-1].y <= 12:
            groups[-1][1].append(l)
        else:
            return []
    ocr = a.ocr(p)
    ratio = h / (ocr.get("h") or h)
    found = []
    for number, lines in groups:
        raw = _join(lines)
        k = key(raw)
        supported = []
        for b in ocr.get("unified", ()):
            if b.get("type") != "Footnote" or not b.get("box"):
                continue
            if not b["box"][1] * ratio - 16 <= lines[0].y <= b["box"][3] * ratio + 7:
                continue
            readings = [b.get("main_text"), *(r.get("text") for r in b.get("readings") or [])]
            for value in readings:
                text = key(re.sub(r"<[^>]+>", "", value or ""))
                if len(k) >= 30 and k[:14] in text and k[-14:] in text:
                    supported.append(b["uid"])
                    break
        if len(supported) != 1:
            return []
        found.append((number, lines, raw, supported[0]))
    return found


def _separate_footer(a, meta, head):
    """Relocate only printed notes swallowed whole by the first hanging-list page."""
    found = _bibliography_footer(a, head)
    if not found:
        return
    from . import reference_overlap as overlap

    refs = meta.get("references") or []
    notes = meta.get("footnote_refs") or []
    spans = meta.get("citation_spans") or []
    if (overlap._protect(a, meta, refs, spans)
            or "footnote_refs" in (getattr(a, "protected", None) or ())
            or any(overlap._manual(r) or r["page"] >= head.page for r in notes)
            or any(s.get("linked_notes") or s.get("candidate_refs") for s in spans)):
        return
    page_refs = [i for i, r in enumerate(refs) if r.get("page") == head.page]
    if not page_refs or page_refs[0] or page_refs[-1] == len(refs) - 1:
        return
    dropped = []
    extra = []
    proof = []
    for number, lines, raw, uid in found:
        hits = [i for i in page_refs if refs[i].get("raw") == raw]
        if len(hits) == 1:
            r = refs[hits[0]]
            if (r.get("style") != "authoryear" or r.get("num") is not None
                    or (r.get("confidence") or {}).get("source") != "ru_printed_reference"):
                return
            dropped.append(hits[0])
        elif hits or not dropped or any(key(raw)[:25] in key(r.get("raw")) for r in refs):
            return
        # Unlisted adjacent prose notes need all the same positive evidence.
        proof.append(dict(num=number, raw=raw, page=head.page, y=lines[0].y, ocr_uid=uid))
        extra.append(_entry(a, number, lines, raw[len(number):].lstrip(), note=True))
    if not dropped or dropped[0] < 2 or page_refs[-len(dropped):] != dropped:
        return
    if any(link["index"] in dropped for s in spans for link in s.get("linked_refs") or ()):
        return
    keep = [i for i in range(len(refs)) if i not in dropped]
    remap = {old: new for new, old in enumerate(keep)}
    final = [refs[i] for i in keep]
    linked = []
    for span in spans:
        links = span.get("linked_refs")
        if links:
            links = [dict(r, index=remap[r["index"]]) for r in links]
            span = dict(span, linked_refs=links)
        linked.append(span)
    if not overlap._valid(linked, final):
        return
    rule = "ru_bibliography_footer"
    a.evidence["bibliography_footer"] = dict(
        rule=rule, page=head.page, notes=proof,
        previous=[dict(index=i, record=refs[i]) for i in dropped],
        old_to_new=[remap.get(i) for i in range(len(refs))],
    )
    meta["references"] = final
    meta["footnote_refs"] = notes + extra
    a.changes["references"] = a.changes["footnote_refs"] = rule
    if linked != spans:
        meta["citation_spans"] = linked
        a.changes["citation_spans"] = rule
    audit = meta.setdefault("footnote_ref_validation", {})
    audit.update(entry_count=len(notes) + len(extra),
                 per_page=dict(Counter(str(n["page"]) for n in notes + extra)))
    audit["candidate_blocks"] = max(audit.get("candidate_blocks", 0), audit["entry_count"])


def _hanging_repetitions(a, meta, head):
    """Check suspicious OCR regions against individual printed hanging indents."""
    if a.profile != "foresight" or key(head.text) != "библиография":
        return
    from . import reference_overlap as overlap, foresight_sections as sections

    refs = meta.get("references") or []
    spans = meta.get("citation_spans") or []
    if (overlap._protect(a, meta, refs, spans)
            or any(s.get("linked_notes") or s.get("candidate_refs") for s in spans)
            or any(v.get("source_review") for v in [*refs, *spans])):
        return
    # Limit the full layout scan to the two kinds of overlapping OCR output.
    blocks = defaultdict(list)
    long = []
    for i, r in enumerate(refs):
        if (r.get("style") != "authoryear" or not r.get("uid")
                or (r.get("confidence") or {}).get("source") != "layoutx_region"):
            continue
        raw = r.get("raw") or ""
        if not r.get("num") and len(raw) >= 90:
            blocks[r["page"], r["uid"], sections._key(raw)[:60]].append(i)
        elif i and len(raw) >= 500 and re.match(r"^[1-9]\d?\s+[A-Z]", raw):
            long.append(i)
    # Ordinary copies are already reconciled later. Only attempt a linked
    # reading with a spurious OCR letter in the DOI and an unlinked witness.
    cited = {v["index"] for span in spans for v in span.get("linked_refs") or []}
    pairs = []
    for slots in blocks.values():
        if len(slots) != 2:
            continue
        i, other = slots
        left = refs[i].get("doi") or ""
        right = refs[other].get("doi") or ""
        if i in cited and other not in cited and right and len(left) == len(right) + 1:
            if any(c.isalpha() and left[:j] + left[j + 1:] == right for j, c in enumerate(left)):
                pairs.append(slots)
    if not long and not pairs:
        return
    scan = sections._scan(a)
    if not scan or scan[0] != head:
        return
    _, rows = scan
    text, keys, mapping, _, _ = sections._map(a, meta, head, rows)
    changed = {}
    removed = {}
    proofs = []
    cache = {}
    for i in long:
        # The leading numeral repeats the tail of the preceding printed DOI.
        # Every subsequent work also exists independently in the same OCR block.
        r = refs[i]
        label, _, tail = r["raw"].partition(" ")
        prior = mapping.get(i - 1, [])
        if len(prior) != 1 or str(r.get("num")) != label or not tail:
            continue
        j = prior[0] + 1
        if j >= len(rows) or rows[j][0].page != r["page"] or rows[j - 1][-1].page != r["page"]:
            continue
        doi_tail = r"10\.\d{4,9}/\S+[-_]" + label + "$"
        if not all(re.search(doi_tail, re.sub(r"\s+", "", q)) for q in [text[j - 1], refs[i - 1]["raw"]]):
            continue
        s = sections._key(tail)
        if not s.startswith(keys[j]) or len(keys[j]) < 60:
            continue
        end = j + 1
        while end < len(rows) and i + end - j < len(refs):
            pos = i + end - j
            if (mapping.get(pos) != [end] or refs[pos].get("uid") != r["uid"]
                    or rows[end][-1].page != r["page"] or keys[end][:30] not in s):
                break
            end += 1
        if end < j + 3 or not sections._same(s, "".join(keys[j:end])):
            continue
        proof = sections._support(a, rows[j], text[j], cache)
        if not proof or proof["uid"] != r["uid"]:
            continue
        item = sections._new(a, rows[j], text[j], proof)
        if not item or not item.get("doi") or item["doi"] != r.get("doi"):
            continue
        changed[i] = item
        proofs.append(dict(proof, action="overlapping_tail", index=i, next_works=end - j - 1,
                           preceding_doi=refs[i - 1].get("doi"), printed=text[j]))
    for i, other in pairs:
        first = mapping.get(i, [])
        if len(first) != 1 or mapping.get(other) != first:
            continue
        j = first[0]
        # Multiple printings or a different article sharing a title are ambiguous.
        if (sum(k[:60] == keys[j][:60] for k in keys) != 1
                or any(k not in (i, other) and j in js for k, js in mapping.items())
                or refs[i].get("year") != refs[other].get("year")):
            continue
        proof = sections._support(a, rows[j], text[j], cache)
        if not proof or proof["uid"] != refs[i]["uid"]:
            continue
        item = sections._new(a, rows[j], text[j], proof)
        if (not item or not item.get("doi") or item["doi"] != refs[other].get("doi")
                or item["year"] != refs[i].get("year")):
            continue
        changed[i] = item
        removed[other] = i
        proofs.append(dict(proof, action="same_printed_entry", index=i, duplicate=other, printed=text[j]))
    if not changed:
        return
    keep = [i for i in range(len(refs)) if i not in removed]
    remap = {old: new for new, old in enumerate(keep)}
    final = [changed.get(i, refs[i]) for i in keep]
    linked = []
    for span in spans:
        links = []
        for link in span.get("linked_refs") or []:
            ix = link["index"]
            if ix in removed:
                return
            if ix in changed:
                item = changed[ix]
                # Two-letter surnames need a literal author-year match.
                if (not sections._recognise(span, item["raw"])
                        and key(span.get("citation_text")) != key(item["raw"].split()[0] + item["year"])):
                    return
            new = remap[ix]
            links.append({**link, **overlap._target(final[new], new)})
        linked.append(dict(span, linked_refs=links) if links else span)
    if not overlap._valid(linked, final):
        return
    rule = "ru_hanging_repetition"
    a.evidence["repeated_reference"] = dict(
        rule=rule, proofs=proofs, old_to_new=[remap.get(i) for i in range(len(refs))],
        previous=[dict(index=i, record=refs[i]) for i in sorted(set(changed) | set(removed))],
        old_citations={str(i): s for i, s in enumerate(spans) if s != linked[i]},
    )
    meta["references"] = final
    a.changes["references"] = rule
    if linked != spans:
        meta["citation_spans"] = linked
        a.changes["citation_spans"] = rule


def apply(a, meta):
    from . import reference_overlap

    # The three lists form one graph. Rebuilding any one of them can move
    # user-verified targets even when a protected record itself is unmodified.
    fields = ("references", "footnote_refs", "citation_spans")
    if (set(fields).intersection(getattr(a, "protected", None) or ())
            or meta.get("manual") or meta.get("manual_note") or meta.get("protected")
            or any(reference_overlap._manual(r) or r.get("source_review")
                   for k in fields for r in meta.get(k) or ())):
        return
    for field in fields:
        values = meta.setdefault(field, [])
        if a.start > 1:
            keep = [v for v in values if (v.get("page") or a.start) >= a.start]
            if keep != values:
                meta[field] = keep
                a.changes[field] = "ru_current_article_pages"
    rows = []
    cut = 0
    for p in range(a.start, a.count + 1):
        raw = a.rows(p)
        if sum(len(l.text) for l in raw) < 90 or a.profile == "media" and len(raw) <= 8:
            raw = a.ocr_lines(p) or raw
        if p == a.start:
            cut = _start_y(a, raw)
            if cut:
                raw = [l for l in raw if l.y >= cut - 2]
        rows.extend(raw)
    heads = _headings(rows)
    form = _publication(join(l.text for l in rows[:16]))
    head = _primary(a, rows, heads)
    if form:
        for field in ("references", "citation_spans", "footnote_refs"):
            a.clear(meta, field, "ru_nonarticle_format")
    else:
        _recover(a, meta, rows, head)
        _remove_reference_notes(a, meta, rows[head.first] if head else None, cut)
    body = _body(a, rows, head)
    if not form:
        index = _Index(meta["references"], a.profile)
        old = [z for z in meta["citation_spans"] if not _SELF.search(z.get("sentence", "").strip())]
        if head:
            end = rows[head.first]
            old = [c for c in old if c["page"] <= end.page]
        for p in {a.start if cut else None, rows[head.first].page if head else None} - {None}:
            content = key(" ".join(l.text for l in body if l.page == p))
            old = [c for c in old if c["page"] != p or key(c["citation_text"]) in content]
        if "references" in a.changes:
            old = [dict(z) for z in old]
            for span in old:
                index.resolve(span)
        spans, added = _spans(a, body, index, old)
        if added:
            a.set(meta, "citation_spans", spans, added[:3], "ru_printed_citation")
        elif spans != meta["citation_spans"]:
            meta["citation_spans"] = spans
            a.changes["citation_spans"] = "ru_relink_printed_references"
    ocr = []
    if not head or not meta["references"] or not (meta["footnote_refs"] or meta["citation_spans"]):
        ocr = [l for p in range(a.start, a.count + 1) for l in a.ocr_lines(p)]
    # A real note can be printed below the first bibliography page.
    before = [l for l in rows if not head or l.page <= rows[head.first].page]
    before_ocr = [
        l
        for l in ocr
        if not head
        or l.page < rows[head.first].page
        or l.page == rows[head.first].page
        and l.y < rows[head.first].y
    ]
    _notes(a, meta, [] if form else before, [] if form else before_ocr)
    if not form:
        from .sidenotes import add_side_notes

        add_side_notes(a, meta, before)
        if head:
            _separate_footer(a, meta, rows[head.first])
            _hanging_repetitions(a, meta, rows[head.first])
    if not head:
        _split_note_sources(a, meta)
        if not form:
            from . import note_works

            note_works.apply(a, meta)
    _check_absence(a, meta, rows, ocr, heads, form)
