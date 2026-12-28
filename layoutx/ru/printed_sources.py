"""Recover explicit in-text sources without a note call or an author-year citation.

Use the PDF text for the verbatim anchor. Require OCR to corroborate that
anchor at the same place. A year, a law number or a quoted title by itself
is insufficient. Never attach a date inferred from an instrument number.
"""

from __future__ import annotations

import re

from .note_credits import _body, _key, _line_text, _span
from .status import CITATIONS

_RU_DATE = (
    r"(?:0?[1-9]|[12]\d|3[01])(?: (?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)"
    r" |[.](?:0?[1-9]|1[0-2])[.])(?P<year>(?:1[5-9]|20)\d{2})\b(?: года| г[.])?"
)
_NUMBER = r"№\s*\d{1,5}(?:[-–]ФЗ)?\b"
_NAME = r"«[^«»\n]{6,290}»"
_CODE = (
    r"(?P<code>Конституци[ия] РФ|Гражданского (?:процессуального )?кодекса(?: РФ)?(?: \(ГПК\))?"
    r"|Уголовного кодекса(?: РФ)?|(?:ГПК|ГК|УК)(?: РФ)?)(?!\w)"
)
_ARTICLE = r"(?:пункт(?:а|ом|у)? \d{1,3} )?стать(?:я|и|ю|[её]й?) \d{1,4}(?:[.]\d+)?"
_REVIEW = re.compile(
    r"(?i:рецензи[юя] на книгу): (?P<work>(?P<author>[А-ЯЁ][а-яё-]{2,} [А-ЯЁ]\. ?[А-ЯЁ]\.) "
    r"(?P<year>(?:19|20)\d\d)\. [^!?.]{12,160}\. (?:М\.|СПб\.|Москва|Санкт-Петербург): (?:Изд\. дом )?[^;.!?]{2,118}\.(?= [А-ЯЁ]|$))"
)
_RU = (
    re.compile(
        rf"\bфедеральн(?:ый|ого|ым|ому) закон(?:а|ом|у)?(?: РФ)? от {_RU_DATE} {_NUMBER}(?: {_NAME})?",
        re.I,
    ),
    re.compile(
        rf"\b(?:федеральн(?:ый|ого|ым|ому) закон(?:а|ом|у)?(?: РФ)?|указ(?:а|ом)? президента(?: РФ)?) {_NUMBER}"
        rf"(?: {_NAME})?(?: от {_RU_DATE})?(?: {_NAME})?",
        re.I,
    ),
    re.compile(rf"\b{_ARTICLE}(?: и {_ARTICLE})? {_CODE}", re.I),
    re.compile(rf"\b{_ARTICLE} федерального закона {_NAME}", re.I),
    re.compile(r"\bпункт(?:ом|е|а)? \d+ постановления пленумов ВС и ВАС №\s*\d+/\d+\b", re.I),
    re.compile(rf"\bуказ(?:ом|а)?(?: [А-ЯЁ][а-яё]+ [IVX]+)? от {_RU_DATE}(?: {_NAME})?", re.I),
    re.compile(rf"\b(?:банковский |федеральный )?закон (?P<year>1[6789]\d\d) года {_NAME}", re.I),
    re.compile(
        r"\b[Вв] книге (?P<work>«[^«»]{12,150}»)(?= [Вв]ы (?:пишете|говорите|утверждаете|отмечаете)\b)"
    ),
    _REVIEW,
)
_FR_DATE = (
    r"(?:1er|0?[1-9]|[12]\d|3[01]) (?:janvier|février|févr\.|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre)"
    r" (?P<year>(?:1[789]|20)\d{2})\b"
)
_FR = (
    re.compile(
        rf"\b(?:loi(?: d[’']orientation [a-zéèêà-]+)?|décret|arrêté|ordonnance|circulaire|conventions? de La Haye)"
        rf"(?: n[°ºo]\s*\d{{2,4}}[-‐–]\d+)? du {_FR_DATE}",
        re.I,
    ),
    re.compile(rf"\b(?:CJUE|CJCE),? {_FR_DATE}, [CT][ ‐–-]\d{{1,4}}/\d{{2}}\b", re.I),
    re.compile(
        r"\b(?:article \d{1,3}(?:-\d{1,2})?(?:, [a-z]\), [ivx]+\))? (?:du )?)"
        r"(?:Règl[.] Bruxelles [12] bis|Règl[.] \d{2,4}/\d{4}|\[?règlement n[°ºo]\s*\d{2,4}/\d{4}\]?)",
        re.I,
    ),
    re.compile(r"\bRègl[.] \d{2,4}/\d{4}\b"),
    re.compile(r"\bRèglement \((?:UE|CE|CEE)\) n[°ºo]\s*\d{2,4}/\d{4}\b", re.I),
)
_PT = (
    re.compile(
        r"\b(?:(?:[Cc]onvenção|[Pp]rotocolo|[Tt]ratado|[Aa]cordo) de |(?<![Dd]e )[Aa]cordo com (?:a |o ))"
        r"(?:[A-ZÀ-Ý][a-zà-ÿ-]{2,})(?: [A-ZÀ-Ý][a-zà-ÿ-]{2,}){0,2}"
        r"(?: \((?P<bracket>(?:19|20)\d{2})\)|(?:,? em | de )(?:\d{1,2} de [a-zç]{3,9} de )?(?P<year>(?:19|20)\d{2})\b)"
    ),
    re.compile(
        r"\b(?:Lei|Decreto|Resolução)(?: Federal)?(?: n[º°o.]?)? \d{1,4}(?:[.]\d{3})?(?:-[A-Z])?, de "
        r"(?:\d{1,2} de [a-zç]{3,9} de )?(?P<year>(?:19|20)\d\d)\b"
    ),
)

_PATTERNS = {"ru": _RU, "fr": _FR, "pt": _PT}
_CODES = (
    ("конституци", "конституция рф"),
    ("гражданского процессуального", "гражданский процессуальный кодекс"),
    ("гпк", "гражданский процессуальный кодекс"),
    ("гражданского", "гражданский кодекс"),
    ("гк", "гражданский кодекс"),
    ("уголовного", "уголовный кодекс"),
    ("ук", "уголовный кодекс"),
)


def _pair(quote, code, refs):
    """Only a unique explicit work can be linked, never a shared number alone."""
    prefix = next((v for pat, v in _CODES if code and code.casefold().startswith(pat)), None)
    title = re.search(_NAME, quote)
    number = re.search(r"№\s*(\d+(?:/\d+)?)", quote)
    hits = []
    for i, r in enumerate(refs):
        raw = re.sub(r"^\s*(?:\[\d+\]|\d+[.)])\s*", "", r.get("raw") or "").casefold()
        if prefix:
            if re.match(re.escape(prefix) + r"\b", raw) and re.search(
                r"\b(?:рф|российской федерации)\b", raw
            ):
                hits.append((i, r))
        elif (
            title
            and any(_key(title[0]) == _key(full) for full in re.findall(_NAME, raw))
            and re.match("федеральный закон", raw)
            and "федеральн" in quote.casefold()
        ):
            if number and not re.search(r"№\s*" + re.escape(number[1]) + r"\b", raw):
                continue
            hits.append((i, r))
        elif (
            number
            and "/" in number[1]
            and "пленумов" in quote.casefold()
            and raw.startswith("постановление пленума")
            and "арбитражного" in raw
            and "верховного суда" in raw
        ):
            if re.search(r"№\s*" + re.escape(number[1]) + r"\b", raw):
                hits.append((i, r))
    return hits[0] if len(hits) == 1 else None


def _matches(text, language):
    found = []
    for pattern in _PATTERNS[language]:
        for m in pattern.finditer(text):
            start, end = m.span("work") if "work" in m.groupdict() else m.span()
            fragment = text[start:end]
            if language == "ru" and "№" in fragment and "/" not in fragment:
                if "«" not in fragment and not m.groupdict().get("year"):
                    continue
            found.append((start, end, m.groupdict()))
    # Keep the complete provision if an inner match also names the act.
    stop = 0
    for start, end, groups in sorted(found, key=lambda z: (z[0], -z[1])):
        if start >= stop:
            yield start, end, groups
            stop = end


def _reading(s):
    clean = re.sub(r"<[^>]{1,44}>", "", s or "")
    return _key(re.sub(r"\bn[º°o]\s*(?=\d)", "n", clean))


def _anchor(a, c):
    """Original OCR boxes can cover more text than the merged representative box."""
    needle = _reading(c["citation_text"])
    if len(needle) < 9 or not c.get("box"):
        return None
    left, top, right, bottom = c["box"]
    hits = set()
    for b in a.ocr(c["page"]).get("unified") or []:
        if not b.get("uid"):
            continue
        readings = [(b.get("type"), b.get("box"), b.get("main_text"))]
        lanes = b.get("members") or {}
        for members in lanes.values() if isinstance(lanes, dict) else ():
            if not isinstance(members, list):
                continue
            readings.extend(
                (r.get("cat"), r.get("box"), r.get("text")) for r in members if isinstance(r, dict)
            )
        for kind, box, value in readings:
            if not box or len(box) != 4 or kind not in ("Text", "List-item", "Paragraph"):
                continue
            x, y, r, z = box
            if x >= right or r <= left or y >= bottom or z <= top:
                continue
            if needle in _reading(value):
                hits.add(b["uid"])
                break
    return next(iter(hits)) if len(hits) == 1 else None


def _first(a, language):
    first = getattr(a, "article_start", None) or a.start
    if language == "fr" and first == 1 and a.count > 1:
        from layoutx.latin import cover

        if cover(a):
            return 2
    return first


def collect(a, meta, language):
    refs = meta.get("references") or []
    first = _first(a, language)
    last = getattr(a, "article_end", None) or a.count
    for b in _body(a, first, last, refs, language):
        text = _line_text(b)
        for start, end, parts in _matches(text, language):
            anchor = text[start:end]
            author = parts.get("author")
            c, rows = _span(
                a,
                b,
                text,
                start,
                end,
                names=[author] if author else (),
                year=parts.get("year") or parts.get("bracket"),
                pair=_pair(anchor, parts.get("code"), refs),
            )
            c["uid"] = _anchor(a, c)
            yield c, rows


def _front(a, meta, quote, page):
    """A quoted document in the title, a keyword or an abstract is not a body call."""
    needle = _reading(quote)
    for key in ("title", "abstract", "abstract_en", "keywords", "keywords_en"):
        value = meta.get(key)
        proof = a.evidence.get(key) or {}
        start = proof.get("page")
        end = proof.get("page_end") or start
        if start and end and not start <= page <= end:
            continue
        if isinstance(value, dict):
            value = value.get("value")
        if value and needle in _reading(str(value)):
            return True
    return False


def apply(a, meta, language, *, protected=()):
    """Recheck empty groups only. Preserve prior lists, review flags and curated data."""
    if (
        language not in _PATTERNS
        or CITATIONS not in a.absences
        or CITATIONS in a.flags
        or {"citation_spans", "footnote_refs", "references", CITATIONS} & set(protected)
        or meta.get("citation_spans")
        or meta.get("footnote_refs")
        or meta.get("manual")
        or meta.get("manual_note")
        or a.evidence.get("collection_entries")
        or getattr(a, "incomplete_source", False)
    ):
        return
    found = []
    pending = []
    for c, rows in collect(a, meta, language):
        if _front(a, meta, c["citation_text"], c["page"]):
            continue
        if c["uid"]:
            found.append((c, rows))
        else:
            pending.append({"page": c["page"], "quote": c["citation_text"], "box": c["box"]})
    if not found and not pending:
        return
    rule = language + "_explicit_body_sources"
    a.absences.pop(CITATIONS, None)
    if found:
        a.set(meta, "citation_spans", [v for v, _ in found], found[0][1], rule)
        proof = a.evidence["citation_spans"]
        proof["uid"] = found[0][0]["uid"]
        proof["page_end"] = max(v["page"] for v, _ in found)
        proof["source_pages"] = sorted({v["page"] for v, _ in found})
        proof["locations"] = [
            dict(
                page=v["page"],
                uid=v["uid"],
                box=v["box"],
                quote=v["citation_text"],
                source="pdf_plus_ocr",
            )
            for v, _ in found
        ]
    if pending:
        pages = "、".join(map(str, sorted({v["page"] for v in pending})))
        a.flags[CITATIONS] = f"第 {pages} 页有正文出处，原文与识别结果未能在同一位置核实，待核。"
        a.evidence["unverified_body_sources"] = {"rule": rule, "items": pending}
