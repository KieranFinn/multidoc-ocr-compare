"""Recover page-specific quotations and explicit published-work references in otherwise empty bodies."""

from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher
from types import SimpleNamespace

from layoutx.latin.affiliations import fold
from layoutx.latin.readings import members

_YEAR = re.compile(r"(?<!\d)(?:1[5-9]|20)\d{2}[abc]?\b")
_LOCATOR = r"(?i:\b(?:pp?|p[aá]g(?:ina)?s?)\s*[.;]\s*\d{1,4}(?:\s*[-–]\s*\d{1,4})?)"
_LOC = re.compile(_LOCATOR)
_WRAPPED = re.compile(r"\((?P<inner>[^()]{3,338})\)")
_BARE = re.compile(
    r"(?i)^(?:pp?|p[aá]gs?)\s*[.;]\s*\d{1,4}(?:\s*[-–]\s*\d{1,4})?(?:\s*[,;]\s*(?:pp?\.?)?\s*\d{1,4})*$"
)
_FORBID = re.compile(
    r"(?i)(?:www\.|https?://|\bDOI\b|ISSN|ISBN|\bcap[ií]tulo\s+\d|"
    r"\b(?:recebido|aceito|reçu|accepté|publicado|publié|mis en ligne|consulté|"
    r"copyright|licen[sc]e|d[ée]cret|loi n[°o]|t[ée]l\.|fax|fig[u.]|tableau|"
    r"nascid[ao]|n[ée]e? en|conf[ée]rence tenue|dipl[oô]m[ée]|doutor[ae]? em)\b)"
)
_NAME = r"(?:[A-ZÀ-Ý][a-zà-ÿ'’\-]{2,}|[A-ZÀ-Ý]{3,})"
_NARR = re.compile(r"(?P<names>" + _NAME + r"(?:\s+(?:e|et|&)\s+" + _NAME + r")?)\s*$")
_NARR_INNER = re.compile(r"(?:1[5-9]|20)\d{2}[a-z]?\s*[,;:]\s*" + _LOCATOR)
_MULTI = re.compile(
    r"(?:\b[A-ZÀ-Ý]\.\s*)?[A-ZÀ-Ý][\w'’\-]{2,}\s+(?:et|e|and|&)\s+(?:[A-ZÀ-Ý]\.\s*)?[A-ZÀ-Ý][\w'’\-]{2,}\s*,\s*\d{4}[abc]?"
)
_ETAL = re.compile(r"(?:de |du |da |dos |van |von )?[A-ZÀ-Ý][\w'’\-]{2,}\s+et al\.?,?\s+\d{4}[abc]?")
_WORK = re.compile(
    r"(?:Le|La|Les|L[’']|The|O|A)\s*(?:[A-ZÀ-Ý][\w’'\-]{2,}\s+){1,4}[A-ZÀ-Ý][\w’'\-]{2,},\s*\d{4}"
)
_SEE = re.compile(r"(?i)^(?:cf\.|voir|v\.|éd\.|ed\.|in:|ver|apud)\s+")
_REF_HEAD = re.compile(
    r"(?i)^(?:references|bibliographie|literatura citada|referências(?: bibliográficas)?|bibliografia|notas bibliográficas)\s*[:.]?$"
)


def _classify(text, hit):
    raw = hit["inner"].strip()
    if _FORBID.search(raw) or re.search(r"(?i)\b(?:figures?|tableaux?|poster|tabela|gráfico)\s*\d", raw):
        return None
    left = text[: hit.start()]
    year = _YEAR.search(raw)
    value = year[0] if year else None
    authors = []
    start = hit.start()
    kind = "parenthetical"
    if _BARE.fullmatch(raw):
        if re.search(r"(?i)(?:figures?\s+[\d à–-]+|poster)\s*$", left):
            return None
        if (not left.strip() and len(text) < len(hit[0]) + 9) or re.search(
            r"(?i)(?:fig\.|tabela|tableau|ver anexo|página|veja a tabela)\s*$", left
        ):
            return None
    elif _NARR_INNER.fullmatch(raw) and (n := _NARR.search(left)):
        authors = re.split(r"\s+(?:e|et|&)\s+", n["names"])
        start = n.start()
        kind = "narrative"
    elif _ETAL.fullmatch(raw):
        authors = [raw.split(" et al")[0]]
    elif _MULTI.fullmatch(raw):
        authors = re.split(r"\s+(?:et|e|and|&)\s+", raw.split(",")[0])
    elif _WORK.fullmatch(raw):
        pass
    elif _SEE.match(raw) and (year or _LOC.search(raw)):
        if not (
            _LOC.search(raw)
            or re.search(r"(?i)^(?:voir|éd\.|ed\.|cf\.)\s+[^,]{2,46}\s+[-–]?\s*\d{4}$", raw)
            or re.match(r"^V\.\s+[A-Z]\.\s+", raw)
            and re.search(r",\s*.{5,200}:\s*.{3,120}\d{4}", raw)
        ):
            return None
    elif re.fullmatch(r"(?i)(?:[lt][.;]\s*[ivx\d]+[,?; ]+){1,2}" + _LOCATOR, raw):
        pass
    elif _LOC.search(raw) and re.search(r"[a-zà-ÿA-Z]{3}", raw):
        if not (
            re.search(r"(?i)\b(?:livre|tome|chap\.|liv\.|t\.|l\.\s*[IVX]+|vol\.)", raw)
            or re.search(r"^[A-ZÀ-Ý](?:\.[A-Z]\.?)?[\w. -]*,\s*[\wÀ-ÿ]", raw)
            or year
            and re.search(r"^[A-ZÀ-Ý].*[,;].*", raw)
        ):
            return None
    else:
        return None
    return start, kind, authors, value


def _native_bands(a, p):
    rows = a.rows(p)
    for i, r in enumerate(rows):
        if "(" not in r.text:
            continue
        band = [r]
        text = r.text
        for n in rows[i + 1 : i + 7]:
            if text.rfind("(") <= text.rfind(")"):
                break
            if (
                n.y - band[-1].bottom > 10
                or n.y < band[-1].y - 2
                or abs(n.x - r.x) > 90
                or abs(n.size - r.size) > 2
            ):
                break
            band.append(n)
            text += (" " if not text.endswith("-") else "") + n.text
        yield text, band


def _readings(a, p):
    for row in a.ocr_lines(p):
        if "(" in row.text:
            yield row.text, [row]
    yield from _native_bands(a, p)


def _record(a, text, band, hit, parts, refs):
    start, kind, names, year = parts
    end = hit.end()
    left = max(0, start - 195)
    right = min(len(text), end + 153)
    if left and (i := text.find(" ", left, start)) > left:
        left = i + 1
    if right < len(text) and (i := text.rfind(" ", end, right)) > end:
        right = i
    context = text[left:right]
    loc = a.location(band)
    matches = []
    if names and year:
        for index, ref in enumerate(refs):
            raw = ref.get("raw") or ""
            if str(year) in raw and fold(names[0]) in fold(raw)[:48]:
                matches.append({"index": index, "num": ref.get("num"), "uid": ref.get("uid")})
    return {
        "page": band[0].page,
        "uid": loc.get("uid"),
        "kind": kind,
        "sentence": context,
        "raw": context,
        "citation_text": text[start:end],
        "offset": [start - left, end - left],
        "authors": names,
        "year": year,
        "linked_refs": matches if len(matches) == 1 else [],
        "n_candidates": len(matches),
        "confidence": "partial",
    }


def _body(a, meta, first, last):
    refs = meta.get("references") or []
    refs_by_page = defaultdict(list)
    for ref in refs:
        if ref.get("raw"):
            refs_by_page[ref.get("page")].append(fold(ref["raw"]))
    found = {}
    stop = False
    for p in range(first, last + 1):
        native = a.rows(p)
        headers = [
            l.y
            for l in native
            if _REF_HEAD.fullmatch(l.text.strip())
            and not (
                l.y < a.pages[p - 1]["h"] * 0.15
                and any(abs(z.y - l.y) < 4 and z.text.isdigit() for z in native)
            )
        ]
        words = fold(" ".join(l.text for l in native))
        if stop:
            break
        for raw, band in _readings(a, p):
            if headers and band[0].y >= min(headers):
                continue
            text = re.sub(r"\s+", " ", raw.replace("*", "")).strip()
            if _REF_HEAD.match(text):
                continue
            for hit in _WRAPPED.finditer(text):
                parts = _classify(text, hit)
                if not parts:
                    continue
                token = fold(hit[0])
                if band[0].block < 0 and len(words) > 340 and token not in words:
                    adjacent = [n for n in (p - 1, p + 1) if first <= n <= last]
                    if any(token in fold(" ".join(r.text for r in a.rows(n))) for n in adjacent):
                        continue
                if any(
                    len(ref) > 8 and token in ref and (ref[:32] in fold(text) or fold(text)[:32] in ref)
                    for ref in refs_by_page[p]
                ):
                    continue
                key = (p, token)
                if len(token) >= 21 and any(
                    q == p
                    and abs(len(s) - len(token)) <= 3
                    and SequenceMatcher(None, token, s).ratio() > 0.925
                    for q, s in found
                ):
                    continue
                if key not in found:
                    found[key] = (_record(a, text, band, hit, parts, refs), band[0])
        stop = bool(headers)
    # Some page OCR includes the opening lines of the next scan.
    out = []
    for (p, token), pair in found.items():
        if (p + 1, token) in found:
            current = fold(" ".join(l.text for l in a.rows(p)))
            following = fold(" ".join(l.text for l in a.rows(p + 1)))
            if len(token) > 12 and token[:12] not in current and token[:12] in following:
                continue
        out.append(pair)
    return out


def _entry(a, n, text, lines):
    from layoutx.latin.bibliography import _entry as make

    blocks = [SimpleNamespace(line=l, page=l.page, uid=a.location(l).get("uid")) for l in lines]
    return make(a, text, blocks, note=n)


def _roman_notes(a, first, last):
    """Verify both consecutive endnotes and Roman anchors in the body."""
    if last <= first:
        return []
    order = [
        "i",
        "ii",
        "iii",
        "iv",
        "v",
        "vi",
        "vii",
        "viii",
        "ix",
        "x",
        "xi",
        "xii",
        "xiii",
        "xiv",
        "xv",
        "xvi",
        "xvii",
        "xviii",
        "xix",
        "xx",
        "xxi",
        "xxii",
        "xxiii",
        "xxiv",
        "xxv",
        "xxvi",
        "xxvii",
        "xxviii",
        "xxix",
        "xxx",
    ]
    rows = sorted(a.rows(last), key=lambda x: (x.y, x.x))
    groups = []
    for l in rows:
        m = re.fullmatch(r"([ivx]+) ([A-ZÀ-Þ].{8,})", l.text)
        if m:
            if len(groups) >= len(order) or m[1] != order[len(groups)]:
                return []
            groups.append([m[1], m[2], [l]])
        elif groups:
            _n, txt, band = groups[-1]
            if abs(l.x - band[0].x) > 28 or l.y - band[-1].bottom > 13 or abs(l.size - band[-1].size) > 1.2:
                break
            groups[-1][1] = txt.rstrip("-") + ("" if txt.endswith("-") else " ") + l.text
            band.append(l)
    if len(groups) < 5:
        return []
    marks = set(
        re.findall(
            r"[.;:!?] *([ivx]{1,6})\b",
            " ".join(l.text for p in range(first, last) for l in a.rows(p)),
        )
    )
    if len(marks & set(order[: len(groups)])) < 3:
        return []
    if not any(_YEAR.search(text) for n, text, band in groups):
        return []
    return [(_entry(a, n, text, band), band[0]) for n, text, band in groups]


def _press_note(a, first, last):
    """A printed press quotation must have a matching marker, page and year."""
    out = []
    for p in range(first, last + 1):
        rows = a.rows(p)
        for _, line, _, parts in members(a, p):
            for raw in parts:
                m = re.fullmatch(
                    r"(\d{1,2}) ((?:Declarações prestadas|Entrevista concedida|Depoimento prestado) .{15,130})",
                    raw,
                )
                if not m or not _YEAR.search(m[2]) or not _LOC.search(m[2]):
                    continue
                if not any(
                    l.y < line.y and re.search(r'["”»][.]?\s*' + m[1] + r"\s*$", l.text) for l in rows
                ):
                    continue
                if any(n["num"] == m[1] and n["page"] == p for n, q in out):
                    continue
                out.append((_entry(a, m[1], m[2], [line]), line))
    return out


def apply(a, meta):
    if meta.get("citation_spans") or meta.get("footnote_refs"):
        return
    first = getattr(a, "article_start", None) or a.start
    last = min(getattr(a, "article_end", a.count) or a.count, a.count)
    entries = _body(a, meta, first, last)
    notes = []
    if a.language == "pt":
        notes = (
            _roman_notes(a, first, last) or _roman_notes(a, first, last - 1) or _press_note(a, first, last)
        )
    if notes:
        a.set(
            meta,
            "footnote_refs",
            [n for n, l in notes],
            [l for n, l in notes[:3]],
            a.language + "_verified_notes",
        )
        a.absences.pop("citations_or_footnotes", None)
    if entries:
        a.set(
            meta,
            "citation_spans",
            [q for q, l in entries],
            [l for q, l in entries[:3]],
            a.language + "_printed_page_citation",
        )
        a.absences.pop("citations_or_footnotes", None)
