"""Field boundaries for printed journal references in French and Portuguese."""

from __future__ import annotations

import re

from layoutx.ru.ref_parts import _PAGES, _YEAR, _clean, _imprint, _key, _range, _source, _title, _year

# In these styles it is the journal, not the article title, that is italic.
_MARKED = re.compile(r"(?<!\*)\*([^*]{3,130})\*(?!\*)")
_PREFIX = re.compile(rf"^(.{{2,225}}?)\s*[\[(]({_YEAR})[a-z]?[\])]\s*[.:,;–—-]?\s*(.+)$")
_PLAIN = re.compile(rf"^(.{{2,190}}?[.,])\s*({_YEAR})[a-z]?[.,]\s*[-–—]?\s+(.+)$")
_QUOTE = re.compile(r"^(.{2,205}?)[,.:\s]\s*(?:«\s*(.+)\s*»|“(.+)”|\"(.+)\")\s*[.,]?$")
_VOLUME_PAGES = re.compile(rf"^[\s,.:]*(\d{{1,3}})(?:\s*\((\d{{1,3}})\))?\s*[,:]\s*{_PAGES}[.,]?$")
_POSTFIX = re.compile(rf"^(.{{3,115}}?)\s+(\d{{1,3}})\s+\(({_YEAR})\)\s*{_PAGES}\.?$")
_PLAIN_AUTHORS = re.compile(
    r"^[A-ZÀ-Ý][A-Za-zÀ-ž’' -]{1,52}\s*,\s*(?:(?:[A-ZÀ-Ý]\.\s*){1,5}|"
    r"[A-ZÀ-Ý][a-zà-ÿ’'-]+(?: (?:[A-ZÀ-Ý][a-zà-ÿ’'-]+|do|da|de|dos|das|e|[A-ZÀ-Ý]\.)){0,5}\.?)$"
)
_IN = re.compile(
    r"(?i)(?:\b(?:in|dans|eds?|org|coord|dir|anais|vol|pp|no)\.?\s*[:.(]|\b(?:dir\.|ed\.|org\.|eds\.)\s*\)|\b(?:coordenação|congresso|anais|dissertação|report|tese|pp|volume)\b|https?://|<|>)"
)
_PEOPLE = re.compile(
    r"(?i)\b(?:organisation|[ée]dit(?:eur|ion)|uni(?:versidade|versité)|sous la|avril|dezembro|etudes|[ée]tudes|th[èe]se)\b"
)


def _author_head(head):
    if not (2 <= len(head) <= 220) or _IN.search(head) or _PEOPLE.search(head):
        return False
    if not head[0].isalpha() or re.search(r"\d|[!?«»“”\"]", head) or len(head.split()) > 42:
        return False
    if len(head) > 65 and not re.search(r"[,;&]", head):
        return False
    return True


def _pt_people(s):
    for sep in re.finditer(r"\.\s+(?=[A-ZÀ-Ý0-9])", s):
        start = s[: sep.end()].strip()
        tail = s[sep.end() :]
        if not _title(tail) or re.match(
            r"^(?:[A-ZÀ-Ý]\s*[.;]\s*|[A-ZÀ-Ý]{3,}\s*,|(?:de|da|dos)\s+|"
            r"\w{1,16}[.;]\s+|\w+,\s*[A-ZÀ-Ý]\.|De [A-Z]\.|[A-Z] et al\b)",
            tail,
        ):
            continue
        names = [n.strip() for n in start.split(";")]
        if not all(_PLAIN_AUTHORS.fullmatch(n) for n in names):
            continue
        return names, start, tail


def _authors(result, head, row):
    if len(head) < 2 or head.rstrip(" .,") == str(row.get("authors_raw") or "").rstrip(" .,"):
        return
    if not row.get("authors_raw") or _key(result["title"]) in _key(row.get("authors_raw")):
        result["authors_raw"] = head.rstrip(", ")


def _lead(text, row, language):
    text = _clean(text)
    if not text or _IN.search(text):
        return
    if match := _QUOTE.fullmatch(text):
        lead = match[1].rstrip(" ,.")
        inner = next(t for t in match.groups()[1:] if t)
        # Only accept one (possibly nested) outer quote, not a string of titles.
        if re.search(r"[»”].{0,75}[«“]", inner) or not _title(inner):
            return
        parts = re.match(rf"^(.+?)(?:\s+\(?|\s*,\s*|\s*\[)({_YEAR})[a-z]?[\])]?$", lead)
        if parts:
            lead = parts[1].strip(" ,")
        if _author_head(lead) and (parts or _key(lead) == _key(row.get("authors_raw"))):
            result = {"title": inner.strip()}
            if parts:
                result["year"] = parts[2]
            _authors(result, lead, row)
            return "quoted", result
    if prefix := _PREFIX.match(text) or _PLAIN.match(text):
        head, year, title = prefix.groups()
        head = head.strip(" ,")
        title = title.strip(" .—–-")
        if (
            _author_head(head)
            and _title(title)
            and not re.match(r"^[«“\"]|^[-–—,.;:]", title)
            and not title.endswith(("»", "”", '"'))
            and not re.search(rf"\({_YEAR}[a-z]?\)|[,.]\s+{_YEAR}[a-z]?[.,]\s+[A-ZÀ-Ý]", title)
        ):
            result = {"title": title, "year": year}
            _authors(result, head, row)
            return "dated", result
    if language == "pt" and (data := _pt_people(text)):
        names, start, tail = data
        return "surname", {"title": _clean(tail), "authors_raw": start, "authors": names}
    if language == "fr" and (
        em := re.fullmatch(r"(.+?\([A-ZÀ-Ý][A-ZÀ-Ý.\- ]*\)\.)\s+[—–]\s+(.{9,355})\s+[—–]", text)
    ):
        head, title = em.groups()
        names = re.split(r"(?<=\)),\s*", head.rstrip("."))
        if all(re.fullmatch(r"[A-ZÀ-Ý'’ -]{2,55}\s*\([A-ZÀ-Ý][A-ZÀ-Ý.\- ]*\)", n) for n in names) and _title(
            title
        ):
            return "dash", {"authors": names, "authors_raw": head, "title": _clean(title)}


def _marked(text, row, language):
    parts = list(_MARKED.finditer(text))
    if not parts:
        return
    journal = parts[-1]
    front = text[: journal.start()].strip()
    source = journal[1].strip(" .,")
    end = text[journal.end() :].strip()
    if not end or not _source(source) or len(end) > 154 or not re.search(r"\d", end):
        return
    if not re.search(r"[!?,.»”–—\"]\s*$", front) or re.search(
        r"(?i)^(?:in\b|dans\b|actes de )|\b(?:editeur|presses|[ée]ditions|en hommage|in honorem|tome [IVX]+)\b|[:—–-]$",
        source,
    ):
        return
    if re.search(
        r"(?i)^[-–—]|(?:\bEditora\b|\bEditions\b|\bEd\.\s+[A-Z]|\.?\s*\(?Vol\. \d+\)\.\s+[A-Z])", end
    ):
        return
    if re.search(r"(?i)\b(?:vol\.?|n[º°.]|pp?\.)\s*[\dIVX]\w*[^*]{0,65},\s*(?:19|20)\d\d\b", front):
        return
    if _IN.search(_clean(front)) or re.search(
        r"(?i)(?:\bin\b|\bdir\.|:\s*[A-ZÀ-Ý][a-zà-ÿ]+ Press\b|[;«»*])", end
    ):
        return
    tail = end.strip(" ,.")
    info = _imprint(tail)
    if m := _VOLUME_PAGES.fullmatch(end):
        if not (pg := _range(m[3], m[4])):
            return
        info.update(pages=pg, volume=m[1])
        if m[2]:
            info["issue"] = m[2]
    if not ({"volume", "issue", "pages"} & info.keys()):
        return
    if list(info) == ["pages"] and not (
        "«" in front
        or "“" in front
        or "—" in front
        or re.search(r"(?i)\b(?:journal|revista|revue|rev|annales|bulletin|bull)\b", source)
    ):
        return
    if not (lead := _lead(front, row, language)):
        return
    kind, fields = lead
    if kind == "surname" and not ("volume" in info or "issue" in info):
        return
    if y := _year(tail):
        if fields.get("year") and fields["year"] != y:
            return
        fields["year"] = y
    if not fields.get("year"):
        return
    if (
        fields.get("authors_raw")
        and "authors" not in fields
        and (not row.get("authors") or any(_key(fields["title"]) in _key(u) for u in row["authors"]))
    ):
        # Do not make up the boundaries between individual people.
        if re.fullmatch(r"[A-Za-zÀ-ž'’ -]{2,45},?\s+(?:[A-ZÀ-Ý]\.?\s*){1,3}", fields["authors_raw"]):
            fields["authors"] = [fields["authors_raw"]]
        else:
            return
    fields.update(info, source=source)
    return kind + "_serial", fields


def _numeric(text, row):
    # In a numbered bibliography the comma after the complete title is
    # decisive. A generic first-comma split would cut titles in the middle.
    if not (row.get("style") in ("bracketed", "numbered") and row.get("title") and row.get("authors_raw")):
        return
    plain = text.replace("*", "")
    for comma in reversed(list(re.finditer(r",\s+", plain))):
        if not (match := _POSTFIX.fullmatch(plain[comma.end() :])):
            continue
        journal, vol, year, lo, hi = match.groups()
        if not journal[0].isupper() or not _source(journal) or not (span := _range(lo, hi)) or "," in journal:
            return
        left = plain[: comma.start()]
        head = row["authors_raw"]
        if not left.startswith(head) or len(head) < 3:
            return
        title = left[len(head) :].strip(" .,")
        if not _title(title) or _key(title) != _key(row["title"]) or _IN.search(title):
            return
        return "volume_date_range", dict(source=journal, volume=vol, year=year, pages=span)


def latin(text, row, language):
    if "//" in text or text.count("*") > 14 or text.count("«") != text.count("»"):
        return
    return _marked(text, row, language) or _numeric(text, row)
