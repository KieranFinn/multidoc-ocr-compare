"""Independent works formally cited in numbered footnotes, without an end list."""

import re

from .bibliography import _FIELDS, _NEXT_NAME, _PRINTED_NAME
from .source import cyr, join, key

_RULE = "ru_printed_note_work"
_EXCLUDE = re.compile(
    r"(?i)https?://|www\.|@|<sup>|\^\{|^(?:источник|перевод|оригинал|рецензия|"
    r"продолжение|начало|там же|ibid|авторск|благодар|исследование выполнено|издание «)|"
    r"начало см\.|продолжение\.|рус\. перевод|пер\. с |перев\. с |русская версия"
)
_PREFIX = re.compile(r"^(?:См\.(?: также|, например)?|Рассчитано по|Составлено по):\s*")
_DATE = r"(?:1[5-9]|20)\d\d"
_PAGES = r"\d+(?:\s*[-–—,]\s*\d+)*"
# Published articles, including the two orders of year and issue found in print.
_JOURNAL = re.compile(
    rf"(?P<source>[^;/]{{2,145}}?)(?:\.\s*[–—-]?\s*(?P<date>{_DATE})\.\s*[–—-]?\s*"
    rf"№\s*(?P<issue>[\d]+(?:\s*[-–—/]\s*\d+)?)|,\s*№\s*(?P<number>\d+),\s*(?P<year>{_DATE}))"
    rf"\.?(?:\s*[-–—]?\s*(?:[Сс]\.\s*(?P<pages>{_PAGES})|Ст\.\s*{_PAGES})\.?)?"
)
# Authored or edited books and statistical collections, with dated imprint.
_BOOK = re.compile(
    rf"(?P<title>.{{6,400}}?)\.\s+(?:[-–—]\s*)?(?:М\.|СПб\.|Москва|[A-Z][a-z]{{2,20}})"
    rf"(?::\s*(?P<publisher>[^,;]{{2,100}}))?,\s*(?P<year>{_DATE})\.*"
    rf"(?:\s+[Сс]\.\s*(?P<pages>{_PAGES})\.?)?"
)
# A quoted passage can be followed by a self-contained parenthesized book.
_QUOTED = re.compile(
    rf"(?P<year>{_DATE})(?:\s*\(\d{{4}}\))?\.\s+(?P<title>.{{6,360}}?)\.\s+"
    rf"(?:(?:В изд\.: )(?P<container>.+?)\.\s+)?"
    rf"(?:М\.|СПб\.|[А-ЯЁ][а-яё-]{{2,30}}):\s*(?P<publisher>[^;]{{2,100}});\s*(?P<pages>{_PAGES})"
)
_EDITOR = re.compile(r"\.\s+(?:Ред|Сост)\.\s+(.+)$")
_VOLUME = re.compile(r"\.\s+Т\.\s*(\d+(?:[-–—]\d+)?)$")
_TITLE_ONLY = re.compile(r"^(?:Методика |Издания «|(?:\S+ кодекс|Закон) Российской Федерации\b)")
_STATS = re.compile(r"(?i):\s*(?:крат\.\s*)?стат\.\s*сб$")


def _parse(raw):
    if _EXCLUDE.search(raw):
        return
    text = _PREFIX.sub("", raw)
    quoted = re.search(r"»\s+\(([^()]+(?:\(\d{4}\)[^()]+)?)\)\.?$", text)
    if quoted:
        text = quoted[1]
    values = dict.fromkeys(_FIELDS)
    names = []
    rest = text
    first = _PRINTED_NAME.match(text)
    if first:
        names.append(first[0].strip())
        end = len(first[0].rstrip())
        while other := _NEXT_NAME.match(text, end):
            names.append(other[1].strip())
            end = other.end() - len(other[0]) + len(other[0].rstrip())
        values["authors_raw"] = text[:end]
        rest = text[end:].strip()
    values.update(authors=names, et_al=False, lang="ru" if cyr(text) else "en")
    title, sep, source = rest.partition(" // ")
    if quoted:
        m = _QUOTED.fullmatch(rest)
        if not names or not m:
            return
        title = m["title"]
        values.update(
            year=m["year"],
            publisher=m["publisher"],
            pages=m["pages"],
            container_title=m["container"],
        )
    elif sep and (m := _JOURNAL.fullmatch(source)):
        if not names and not _TITLE_ONLY.match(title):
            return
        issue = m["issue"] or m["number"]
        values.update(
            source=m["source"],
            year=m["date"] or m["year"],
            pages=m["pages"],
            issue=re.sub(r"\s*[-–—]\s*", "-", issue),
        )
    elif m := _BOOK.fullmatch(source if sep else rest):
        values.update(year=m["year"], publisher=m["publisher"], pages=m["pages"])
        if sep:
            if not names or not m["publisher"]:
                return
            values["container_title"] = m["title"]
        else:
            title = m["title"]
            if editor := _EDITOR.search(title):
                title, values["editor"] = title[: editor.start()], editor[1]
            if volume := _VOLUME.search(title):
                title, values["volume"] = title[: volume.start()], volume[1]
            if not values["editor"] and not (m["publisher"] and (names or _STATS.search(title))):
                return
            title = re.sub(r"\.\s*[-—–]\s*\d+(?:st|nd|rd|th) edition$", "", title)
    else:
        return
    if len(title) < 6 or " // " in title or not re.search(r"[а-яёa-z]{3}", title):
        return
    return dict(values, title=title.strip(" ."), raw=text)


def _callout(a, p, num):
    """Require an actual main-text callout, not a short biography or title asterisk."""
    data = a.pages[p - 1]
    marks = data.get("note_markers") or data.get("superscripts") or {}
    for index, (numbers, plain) in marks.items():
        if num in re.split(r"[,;]\s*", numbers) and len(plain) > 4:
            line = a.rows(p)[int(index)]
            if line not in a.title_rows:
                return dict(a.location(line), text=line.text, source="pdf")
    # Some PDF encoders collapse a whole page into one line. OCR can still
    # place a raised number immediately after a word rather than before a note.
    raised = num.translate(str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹"))
    marker = re.compile(rf"[\w»)%]\s*\$?\s*(?:<sup>\s*{num}\s*</sup>|\^\{{\s*{num}\s*\}}|{raised})")
    for block in a.ocr(p).get("unified", []):
        text = block.get("main_text") or ""
        if hit := marker.search(text):
            return {
                "page": p,
                "box": block.get("box"),
                "source": "ocr",
                "text": text[max(0, hit.start() - 65) : hit.end() + 35],
            }


def _source(a, n):
    """Verify the bibliography fragment on its actual printed page, including continuations."""
    p, num = n.get("page"), str(n.get("num"))
    if not isinstance(p, int) or not a.start <= p <= a.count or not re.fullmatch(r"[1-9]\d{0,2}", num):
        return
    raw = n.get("raw") or ""
    if not 30 <= len(raw) <= 1100 or not n.get("box"):
        return
    # Recover discretionary hyphenation from the PDF, only if all letters agree.
    rows = a.rows(p)
    for i, line in enumerate(rows):
        if not line.text.startswith(num + " "):
            continue
        pieces = [line.text[len(num) + 1 :]]
        for following in rows[i + 1 : i + 14]:
            if len(key(" ".join(pieces))) >= len(key(raw)):
                break
            pieces.append(following.text)
        if key(" ".join(pieces)) == key(raw):
            raw = join(pieces)
            break
    work = _parse(raw)
    if not work:
        return
    anchor = _callout(a, p, num)
    if not anchor:
        return
    needle = key(work["raw"])
    for page in range(p, min(a.count, n.get("page_end") or p, p + 1) + 1):
        lines = a.rows(page)
        content = "".join(key(l.text) for l in lines)
        start = content.find(needle)
        if start < 0 or content.count(needle) != 1:
            continue
        loc = {k: n.get(k) for k in ("page", "box", "uid", "num")}
        selected = []
        pos = 0
        for line in lines:
            end = pos + len(key(line.text))
            if pos < start + len(needle) and end > start:
                selected.append(line)
            pos = end
        # Keep the original OCR location for a single collapsed PDF paragraph.
        if page != p or sum(len(key(l.text)) for l in selected) < len(needle) + 60:
            loc.update(a.location(selected))
        item = dict(work, **loc, style="footnote", confidence={"level": "mid", "source": _RULE})
        return item, anchor


def apply(a, meta):
    """Supplement an empty list only. The original notes and callouts stay intact."""
    if meta.get("references") or not meta.get("footnote_refs"):
        return
    refs, links, seen = [], [], {}
    for n in meta["footnote_refs"]:
        match = _source(a, n)
        if not match:
            continue
        item, anchor = match
        identity = tuple(item[k] for k in ("authors_raw", "title", "year", "source", "issue", "publisher"))
        if identity not in seen:
            seen[identity] = len(refs)
            refs.append(item)
        links.append(
            {
                "page": n["page"],
                "num": n["num"],
                "uid": n.get("uid"),
                "ref_index": seen[identity],
                "anchor": anchor,
            }
        )
    if not refs:
        return
    r = refs[0]
    meta["references"] = refs
    a.changes["references"] = _RULE
    a.evidence["references"] = {
        "page": r["page"],
        "box": r["box"],
        "uid": r["uid"],
        "rule": _RULE,
        "quote": r["raw"][:350],
        "page_end": refs[-1]["page"],
        "note_links": links,
    }
    a.absences.pop("references", None)
    a.flags.pop("references", None)
