"""Second-pass signatures and contact columns detached from the title block."""

from __future__ import annotations

import re

from .affiliations import (
    MARK,
    ROLE,
    STOP,
    Note,
    _before_person,
    _bibliographic,
    _extract_unit,
    _fits_unit,
    _head,
    _join_column,
    _org,
    _person_match,
    _run_in_column,
    fold,
    tidy,
)

_CONTACT = re.compile(
    r"(?i)(?:\b(?:les contacts?|coordonn[ée]es|adresse des auteurs|"
    r"adresses? professionnelles?|quelques mots .{0,6}propos de|l[’']autrice)\b)"
)
_SHORT_BIO = re.compile(
    r"(?i)^(?:ma[iî]tre(?:sse)? de conf[ée]rence|professeure? (?:en |de |d['’]|à )|"
    r"enseignant[- ]chercheur|enseignante\b|artiste et chercheu[rs]|"
    r"doctorante?\b|agr[ée]g[ée]e? de |allocataire |conservatrice )"
)
_WORD_END = re.compile(
    r"(?i)\s+(?:au moment de|de haut en bas|[lL]es [pP]laines|\(?th[èe]se (?:de |r[ée]dig)|"
    r"sa th[èe]se|doutora em |e sua atua[cç]|aupr[èe]s de |en litt[ée]rature|"
    r"\d{1,3}\s*(?:bis[,.]? )?(?:rue|avenue|boulevard|route|place|cours)\b|"
    r"for[êe]t m[ée]diterran[ée]enne t\.|[Ll]e [Pp]etit [Pp]uy\b)|"
    r"[,;]\s*(?:elle |il |doctorante? |B[âa]timent |membre |enseignant|pr[ée]pare )|"
    r"(?<=[a-zà-ÿ])\.\s+(?=[A-ZÀ-Ý])"
)
_UNIT = re.compile(
    r"(?i)\b(?:universit[ée]\b|[ée]cole nationale\b|institut(?:o|e)?\b|"
    r"(?:servi[cç]e|laboratoire) (?:de |des |d[’'])|faculdade\b|cl[ií]nica\b)"
)
_TAG = re.compile(r"^\s*([A-ZÀ-Ý])\.\s*([A-ZÀ-Ý])\.\s*:\s*")
_SITE = re.compile(
    r"(?i)\b(?:trabalho|estudo)\s+(?:realizado|desenvolvido)\s+"
    r"(?:no|na|pela|pelo)\s+(?=(?:departamento |área de |hospital |disciplina |serviço ))"
)


def _signer(text, authors):
    """Require more than the surname when matching biography paragraphs."""
    for person in _person_match(text, authors):
        name = authors[person]["name"]
        pieces = re.findall(r"[^\W\d_]+", name)
        if len(pieces) < 2 or len(pieces[0]) < 3:
            continue
        anchor = re.search(r"\b" + re.escape(pieces[0]) + r"\b", text, re.IGNORECASE)
        if anchor is None:
            continue
        start = text[anchor.start() : anchor.start() + 108]
        if person in _person_match(start, authors):
            yield person, text[anchor.start() :]


def _party(text, authors):
    mark = _TAG.match(text)
    if not mark:
        return set()
    hits = set()
    for i, author in enumerate(authors):
        parts = re.findall(r"[^\W\d_]+", author["name"])
        if len(parts) > 1 and parts[0][0].upper() == mark[1] and parts[-1][0].upper() == mark[2]:
            hits.add(i)
    return hits if len(hits) == 1 else set()


def _crop(t, authors):
    text = _WORD_END.split(t, maxsplit=1)[0].strip("* ()•-–")
    m = _org(text)
    if not m or m.start() > 188:
        return ""
    text = text[m.start() :]
    if re.match(r"(?i)^(?:forêt méditerranéenne|espaces méditerranéens)\b", text):
        return " ".join(text.split()[:2]).rstrip(".,;")
    return _before_person(_extract_unit(text), authors)


def _last_lines(a, page, line):
    if page < a.count - 3:
        return False
    below = [r for r in a.lines(page) if r.y > line.bottom and len(r.text) > 4]
    return (page == a.count and len(below) < 4) or any(
        re.match(
            r"(?i)^\s*(?:ouvrages cit[ée]s|bibliographie|r[ée]f[ée]rences|"
            r"notes\b|references\b|annexe)",
            r.text,
        )
        for r in below[:5]
    )


def _row_notes(a, p, authors, rows, markers):
    for i, line in enumerate(rows):
        text = tidy(line.text)
        if (
            len(text) < 4
            or len(text) >= 180
            or STOP.match(text)
            or _bibliographic(text)
            or re.search(r"(?i)^(?:figure|photo|éditeurs?)\b", text)
        ):
            continue
        kind = ""
        code = ""
        who = set()
        mark = MARK.match(text)
        if mark:
            code = mark[1]
        direct = bool(_UNIT.match(text))
        above = [
            r
            for r in rows[max(0, i - 25) : i]
            if -3 <= line.y - r.bottom < 55
            and r.x <= line.end + 26
            and r.end + 26 >= line.x
            and len(r.text) < 98
        ]
        for r in above[-4:]:
            if not _bibliographic(r.text):
                who.update(_person_match(r.text, authors))
        if (
            re.match(r"(?i)^association$", text)
            and who
            or direct
            and len(text) < 86
            and _last_lines(a, p, line)
            or _org(text)
            and who
            and not (re.search(r"(?i)^(?:il |en |son |sa |le |elle |un )", text))
        ):
            kind = "signature"
        elif (
            a.language == "fr"
            and code
            and (code in markers or code.startswith("*"))
            and p <= _head(a) + 1
            and (direct or _org(text))
        ):
            kind = "note"
        if not kind:
            continue
        group = list(_run_in_column(rows, i))[:4]
        if direct and _last_lines(a, p, line):
            group = [line]
        combined = _join_column(group)
        if re.search(
            r"(?i)\b(?:enseignement dispensé|éditions|thèse|[Cc]olloque|revue de|"
            r"sous la direction|références|[12]\d\d\d[-/:]\d|(?:19|20)\d\d)\b",
            combined,
        ):
            continue
        unit = _crop(combined, authors)
        if unit:
            yield Note(unit, group, code, who, kind)


def _isolated(a, meta, p, l, raw, head):
    """Recognize self-contained author blocks by role, name and contact cues."""
    authors = meta["authors"]
    text = tidy(raw)
    french = a.language == "fr"
    note = a.ocr(p)["unified"][-l.block - 1].get("type", "") in ("Footnote", "Page-footer")
    near = p <= head + 2
    end = p >= a.count - 2
    if not french:
        # Group contact entries can put the common unit after all email addresses.
        if note and near and text.count("@") >= 2 and re.search(r"\s[–-] Universidade\b", text):
            part = re.split(r"\s[–-] (?=Universidade\b)", text)[-1]
            yield part, "", set(), "note"
        if (
            end
            and len(text) <= 135
            and re.match(r"(?i)^Cl[ií]nica [A-ZÀ-Ý]", text)
            and (re.search(r"(?i)\b(?:Faculdade|Universidade|hospital)\b", text))
        ):
            yield text, "", set(), "contact"
    # A signature is often embedded in a very long OCR paragraph or beside a bibliography.
    for index, bio in _signer(text, authors):
        m = _org(bio)
        if m and m.start() < 175 and not _bibliographic(bio[: m.start()]):
            intro = bio[: m.start()]
            if not re.search(
                r"(?i)(?:^.{1,65}\.\s+|[12]\d{3}|à l’occasion|dire[cç][aã]o de|"
                r"agrade[cç]|remerci|^.{0,64},\s*[A-Z]\.)",
                intro,
            ) and (
                ROLE.search(intro)
                or "conservatrice" in intro
                or len(intro.split()) < 6
                and (len(bio) < 105 or "@" in bio[:220] or re.search(r"\b\d{5}\b", bio[:192]))
            ):
                yield bio[m.start() : m.start() + 240], "", {index}, "signature"
    if not french:
        return
    if note and near and re.search(r"(?:대학교|大学校).{1,25}(?:교수|강사)", text):
        match = re.search(r"([가-힣]{2,12}대학교\s*[가-힣]{2,18}학과)\s*(?:조|부)?교수", text)
        if match:
            yield match[1], "", set(), "note"
    if _CONTACT.match(text) and len(text) < 800:
        for t in re.split(r"(?<=\s)[a-z]\.\s+|;\s+", text):
            if _org(t):
                yield t, "", set(), "contact"
    if (end or near) and _SHORT_BIO.match(text):
        m = _org(text)
        if m and m.start() < 175 and not _bibliographic(text[: m.start()]):
            yield text[:360], "", set(), "signature"
    if end:
        for t in text.split(";"):
            who = _party(t, authors)
            if who and _org(t):
                yield t, "", who, "signature"
    first_line = text.lstrip("*–• -")
    if (
        near
        and re.match(
            r"(?i)^(?:Servi[cv]e des calculs|Laboratoire de |"
            r"Espaces méditerranéens|Forêt méditerranéenne|Société française |"
            r"Chargé d’études |Chargé d'études )",
            first_line,
        )
        and (re.match(r"^\s*\*", text) or "URA " in first_line)
    ):
        yield first_line[:265], "*" if text.startswith("*") else "", set(), "note"
    if near and note and re.match(r"^\d{1,2}\.\s*", text) and "@" in text[:220] and _org(text[:70]):
        yield text[:240], text.split(".")[0], set(), "note"


def recover(a, meta):
    """Return only author-linked evidence. The calling parser handles ambiguous links."""
    head = _head(a)
    authors = meta["authors"]
    title = fold((meta.get("title") or {}).get("value") or "")
    journal = fold((meta.get("journal") or {}).get("value") or "")
    markers = {m for u in authors for m in u.get("markers") or []}
    for p in range(head, a.count + 1):
        if head + 3 < p < a.count - 3:
            continue
        for line in a.ocr_lines(p):
            original = a.ocr(p)["unified"][-line.block - 1]
            kind = original.get("type")
            if kind in ("Table", "Figure", "Reference", "Page-header", "Page-number"):
                continue
            for part, code, who, reason in _isolated(a, meta, p, line, line.text, head):
                if part.endswith("학과"):
                    unit = part
                else:
                    unit = _crop(part, authors)
                if (
                    _fits_unit(unit, title, journal, a.language)
                    or unit
                    and fold(unit) == journal
                    and (who or code)
                ):
                    yield Note(unit, [line], code, who, reason)
        rows = sorted(a.rows(p), key=lambda l: (round(l.y), l.x))
        for entry in _row_notes(a, p, authors, rows, markers):
            if _fits_unit(entry.value, title, journal, a.language) or (
                fold(entry.value) == journal and (entry.people or entry.code)
            ):
                yield entry
