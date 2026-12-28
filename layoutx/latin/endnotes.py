"""Recover identifiable works in unlabelled lists and Portuguese/French printed notes.

This pass is reserved for articles where the ordinary bibliography is empty.
Numbers alone, a bibliography heading and a URL are not evidence of a work.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from statistics import median

from layoutx.ru.source import join

from . import library as lib
from .affiliations import fold

_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_NUM = re.compile(
    r"^(?:\[(?P<bracket>[1-9]\d{0,2})\]|\((?P<paren>[1-9]\d{0,2})\)|"
    r"(?P<digits>[1-9]\d{0,2})(?:\s*[.)/:|–—-](?!\d)|\s+|(?=[A-ZÀ-Ý]))|"
    r"\(?(?P<star>[\*†‡]{1,3})\)?\s+)\s*(?:[-–—]\s*)?"
)
_BREAK = re.compile(
    r"(?<![-–])(?<!n<sup>e</sup>)(?<!n°)\n+(?!\s*[1-9]\d{0,2}\.?\s*(?:ed\.|éd\.|edição|édition|<sup>[eoa]))"
    r"(?=\s*(?:\**(?:(?:<sup>|<u>|\$?\s*\^\s*\{)?[1-9]\d{0,2}(?!\d)|\(\d+\)|\[\d+\])|[•–—-]\s))|"
    r"\s+(?=[1-9]\d{0,2}\s+[-–—]\s+[A-ZÀ-Ý«])|"
    r"(?<![pPnN]\.)(?<!pt\.)(?<!vol\.)(?<=[.;!?])\s+(?=(?:\[[1-9]\d{0,2}\]|[1-9]\d{0,2}\.|"
    r"<sup>\d+</sup>|\([1-9]\d{0,2}\))\s*[A-ZÀ-Ý«])"
)
_YEAR = re.compile(r"(?<!\d)(?:1\s?[5-9]|20)\d{2}[a-f]?(?!\d)")
_NAME = re.compile(
    r"(?:\b[A-ZÀ-Ý][a-zà-ÿ'’\-]{2,}(?:,\s*|\s+)(?:[A-ZÀ-Ý]\.|[A-ZÀ-Ý]{2,}\b|"
    r"[A-ZÀ-Ý][a-zà-ÿ'’\-]{2,}\s*[,.:;(—–])|"
    r"\b[A-ZÀ-Ý]{3,}[,.(]\s*[A-ZÀ-Ý]|(?:[A-ZÀ-Ý]\.\s*){1,3}[A-ZÀ-Ý][\w'’-]{2,}|"
    r"\b[A-ZÀ-Ý][\w'’\-]{2,}\s*\([A-ZÀ-Ý]\.\))"
)
_DETAILS = re.compile(
    r"(?i)(?:\b(?:pp?|p[aá]g|vol|v|ed|org|trad|fasc|n[º°o]?)\.\s*\d|"
    r"\b(?:press(?:es)?|revista|journal|revue|[ée]ditions?|editora|anais|paris|london|"
    r"s[ãa]o paulo|new york|montr[ée]al|brasilia|rio de janeiro|porto alegre|coimbra|"
    r"bulletin|cambridge|gallimard|publications?|collection|tome|tese|th[eè]se|dissertaç[ãa]o|"
    r"university|bruxelles|washington|londres|lisboa|fayard)\b|"
    r"\bn[°º]\s*\d+\b|"
    r"\b(?:ISBN|DOI|in\s*:|consult[ée] le|dispon[ií]vel em|acesso em)\b|"
    r"\d{1,4}\s*[-–]\s*\d{1,4}\b|\d+\s*pp?\.|10\.\d{4,}/)"
)
_MEDICAL = re.compile(
    r"\b(?:19|20)\d\d\s*;\s*\d{1,4}(?:\s*(?:\(\d+\)|Suppl\s*\d+))?\s*:\s*e?\d+", re.IGNORECASE
)
_CITE = re.compile(
    r"(?i)\b(?:cf\.|voir\b|veja\b|ver\b|se reporter [aà]\b|apud\b|citad[oa]\b|cit[eé] par\b|"
    r"op\.\s*cit\b|ibid(?:em)?\.|idem\b|loc\.\s*cit\b|consult(?:er|ar)\b)"
)
_REJECT = re.compile(
    r"(?i)(?:\b(?:hal id|to cite this version|citer ce document|r[eé]f[eé]rence [eé]lectronique|"
    r"pour citer cet article|author-produced version|distribu[eé] sous|distributed under|"
    r"e-?mail|issn|orcid|copyright|agradecimentos?|remerciements?|adh[eé]sion|tarifs?|prix de vente|"
    r"correspond[eê]ncia|accepted|submetido|recebido|recebida|aceito|aceita|soumis le)\b|"
    r"[\w.+-]+@\w|\b(?:figure|tabela|tableau|quadro|figura|graphique)\s*\d+\s*[:.-]|"
    r"\b(?:doutorand[oa]|mestrand[oa]|graduand[oa]|coordinat[oe]ur|directrice adjointe|"
    r"tel\.|tél\.|aucune référence|cf\. tab\.|nous menons une thèse)\s)"
)
_PERSON = re.compile(
    r"(?i)^(?:\S+ (?:\S+ ){0,5}(?:[ée] |est )?(?:professor|professeur|doutorand|mestrand)|"
    r"professor|professeur|doutor|mestr|institut[oa] |universidade |faculdade |universit[eé] |"
    r"departamento |membre |pesquisador|enseignant|correspond|auteur|author|charg[eé]e? de|"
    r"compte rendu de fin|directeur |docteur en |\d+ tomes |l['’]essentiel de ce texte|"
    r"carte de \S+ de |segundo o autor,|por fim,|em declara[çc][õo]es,|ibid(?:em)?\. +type )"
)
_SOURCES = re.compile(
    r"^(?:sources|ouvragescites|fontesconsultadas|obrasconsultadas|elementsdebibliographie|"
    r"bibliographie|bibliografia|references(?:bibliographiques)?|referencias(?:bibliograficas)?)$"
)
_NOTES = re.compile(r"^(?:notas|notasdefim|notes|notesdefin|notasexplicativas|notesetreferences|endnotes)$")
_TITLE = re.compile(r"(?:«[^\n»]{7,}»|“[^”]{7,}”|\*[^*]{8,}\*|\"[^\"\n]{7,}\")")
_BULLET = re.compile(r"^\s*[•·–—-]\s+")
_PUBLICATION = re.compile(
    r"(?i)(?:\bpp?\.?\s*\d+|\b(?:[ée]ditions?|editora|presses?|livraria|gallimard|journal|revue|"
    r"revista|bulletin|in:|online|[ée]diteur|tome|fayard|tese|th[eè]se)\b|\d+\(\d+\)|"
    r"\b(?:doi|isbn)\b|10\.\d{4,}/|\bn[°º]\s*\d+|\b\d+ pp?\.$)"
)
_REFER_TO = re.compile(
    r"^(?:[Vv]er|[Vv]oir|[Cc]f\.) +[A-ZÀ-Ý][\w’-]+[: ](?:[^.;]{10,100})"
    r", (?:de|par) [A-ZÀ-Ý][\w’'-]+ [A-ZÀ-Ý][\w’'-]+\.?$"
)
_CHAPTER = re.compile(
    r"^(?:Recomendaria para [Cc]onsulta|[Vv]er|[Vv]oir) [A-ZÀ-Ý][\w’'-]+ .{2,60} [—–-] "
    r".{6,170}, (?:cap|chap)\. ?\d+\.?$"
)
_AUTHOR_PAIR = re.compile(
    r"^[A-ZÀ-Ý][\w’'-]+ [A-ZÀ-Ý][\w’'-]+ (?:et|e|&|and) [A-ZÀ-Ý][\w’'-]+ [A-ZÀ-Ý][\w’'-]+[, (]"
)
_ISSUE_PAGES = re.compile(r"\b\d+ *\((?:1[5-9]|20)\d\d\)[, :]+(?:pp?\. *)?\d+\s*[-–]\s*\d+")
_INSTITUTION = re.compile(r"^(?:Companhia|Prefeitura|Instituto|Ministério|Banco|Ver Relat[óo]rios)\b")
_DISSERTATION = re.compile(r"\b(?:tese|th[eè]se|disserta[çc][ãa]o)\b", re.IGNORECASE)
_SCIENTISTS = (
    r"^(?:(?:(?:[Vv]an|[Dd]e|[Dd]a|[Dd]os) +(?:der +)?)?[A-ZÀ-Ý][\w'’-]+ +[A-ZÀ-Ý]{1,4},? +)"
    r"{1,14}\((?:(?:19|20)\d\d| )?\) "
)
_JOURNAL = re.compile(
    _SCIENTISTS + r".{3,145}?(?:\d{1,4}(?:\s*\(\w{1,4}\))?[,;:] *)?(?:\d+\s*[-–]\s*\d+|\d+ p)[.]?$"
)
_CONGRESS = re.compile(_SCIENTISTS + r".{20,200}\bCong\w* .{5,140}\babstr\.? \d+\.?$")
_AUTHOR_YEAR = re.compile(
    r"^([A-ZÀ-Ý][\w’'-]+)\s+(?:1[5-9]|20)\d\d[a-e]?\s*:\s*[A-ZÀ-Ý]{3,}\s*\([A-ZÀ-Ý]{1,3}\.?\)"
)
_BOOK = re.compile(r"^(?:[A-ZÀ-Ý][\w’-]+ +){1,3}[A-ZÀ-Ý][\w’-]+, .{8,180}, .+ (?:1[5-9]|20)\d\d[.]?$")
_DOCUMENT = re.compile(
    r"(?i)(?:^(?:revue|journal|revista|actes des? |anais d[ao]s? ).+\b(?:19|20)\d\d|"
    r"^.{9,160}, (?:dunod|fayard|gallimard|hachette|grasset|le seuil|seuil), (?:19|20)\d\d\.?$|"
    r"\b(?:report|rapport)\b.{0,16}publi[eé] par|\bnum[eé]ro sp[eé]cial\b.{6,60}n[°º]\s*\d+|"
    r"^.{15,75}, d[eé]finition .+adopt[eé]e? au congr[eè]s)"
)


@dataclass
class Entry:
    number: int | str | None
    raw: str
    proof: list[lib.Block]
    mode: str
    source: str

    @property
    def page(self):
        return self.proof[0].page


def _parts(text):
    """Keep note boundaries when OCR has run multiple entries into one block."""
    text = text.translate(_DIGITS)
    if re.match(r"^\s*\**\d{1,3}/", text):
        text = re.sub(r"(?<=[.;!?]) +(?=[1-9]\d{0,2}/ +[A-ZÀ-Ý])", "\n", text)
    # Superscript tens and units are sometimes two distinct OCR spans.
    text = re.sub(r"(?<=\d)</sup>\s*<sup>(?=\d)", "", text)
    for part in _BREAK.split(text):
        raw = lib.plain(part)
        if not raw:
            continue
        raw = re.sub(r"^([1-9])\s+(\d)(?=\s*[A-ZÀ-Ý])", r"\1\2", raw)
        if m := _NUM.match(raw):
            num = next(g for g in m.groups() if g is not None)
            yield int(num) if num.isdigit() else num, raw[m.end() :], raw
        else:
            yield None, raw, raw


def _valid(t):
    return (
        18 <= len(t) <= 2200
        and not _REJECT.search(t)
        and (not _PERSON.match(t) or _INSTITUTION.match(t) and _YEAR.search(t) and "." in t[:-8])
        and not lib.END.match(t)
        and len(re.findall(r"[A-Za-zÀ-ÿ]", t)) >= 13
    )


def _work(t):
    if not _valid(t):
        return False
    if _MEDICAL.search(t) and _NAME.search(t[:155]):
        return True
    if (
        _REFER_TO.match(t)
        or _CHAPTER.match(t)
        or _INSTITUTION.match(t)
        and _YEAR.search(t)
        and _DETAILS.search(t)
    ):
        return True
    author = _NAME.search(t)
    title = _TITLE.search(t)
    year = _YEAR.search(t)
    detail = _DETAILS.search(t)
    cited = _CITE.search(t)
    if year and author and (title or detail or cited):
        return True
    if year and title and (detail or cited):
        return True
    if cited and author and (title or detail or re.search(r"(?i)\bop\.\s*cit", t)):
        return True
    return bool(author and title and detail)


def _markers(a, items, first):
    marks = set()
    for b in items:
        if len(b.text) < 48:
            marks.add((b.page, round(b.line.y), fold(b.text)))
    for p in range(first, a.count + 1):
        for l in a.rows(p):
            if len(l.text) < 45 and l.y > 20:
                marks.add((p, round(l.y), fold(l.text)))
    notes = sorted((p, y) for p, y, label in marks if _NOTES.fullmatch(label))
    sources = sorted((p, y) for p, y, label in marks if _SOURCES.fullmatch(label))
    return notes, sources


def _printed_note(a, b):
    """An OCR footnote sometimes includes a body paragraph from the next page."""
    if b.kind != "Footnote" or b.line.bottom - b.line.y < a.pages[b.page - 1]["h"] * 0.48:
        return b
    lines = a.lines(b.page)
    # Header stripping may already have removed a small numbered line that
    # was misclassified as a page footer. Keep the original box as evidence.
    original = max((b.text, b.line.text), key=len)
    for first in lines:
        if not _NUM.match(first.text) or first.y < a.pages[b.page - 1]["h"] * 0.55:
            continue
        group = [first]
        for l in lines:
            if l.block != first.block or l.y <= first.y:
                continue
            if _NUM.match(l.text):
                break
            group.append(l)
        t = join([l.text for l in group], article=a)
        if len(t) >= 40 and len(t) < len(original) * 0.85 and fold(original).startswith(fold(t)):
            return lib.Block(first, b.kind, None, t, t, b.width)
    return b


def _entries(a, items, first):
    notes, sources = _markers(a, items, first)
    found = []
    closed = False
    for b in items:
        if (
            len(b.text) < 95
            and lib.END.match(b.text)
            and not _NOTES.fullmatch(fold(b.text))
            and not b.text.startswith("©")
            and any(marks and marks[0] < (b.page, b.line.y) for marks in (sources, notes))
        ):
            closed = True
        if closed or b.page < first or b.kind in ("Section-header", "Caption", "Page-header", "Page-footer"):
            continue
        position = (b.page, b.line.y + 2)
        mode = ""
        if notes and notes[0] <= position:
            mode = "notes"
        if (
            sources
            and sources[0] <= position
            and (b.page == sources[0][0] or _YEAR.search(b.text) and not re.search(r"\d+\s*F\b", b.text))
        ):
            mode = "list"
        if notes and position < notes[0] and b.kind != "Footnote":
            continue
        if b.kind == "Footnote":
            b = _printed_note(a, b)
            mode = "note"
        for num, t, raw in _parts(b.original or b.text):
            t = re.sub(r"\s+(?:(?:Notas|Notes)\s*:?|page \d+/\d+)$", "", t)
            if not _valid(t):
                continue
            if not num and not mode and not _BULLET.match(raw):
                continue
            found.append(Entry(num, t, [b], mode, raw))
    return found


def _credible(x):
    t = x.raw
    if x.mode in ("note", "notes") and len(t) < 460 and _YEAR.search(t) and _DOCUMENT.search(t):
        return True
    if (
        x.mode in ("note", "notes")
        and len(t) < 420
        and (
            _ISSUE_PAGES.search(t)
            or _AUTHOR_PAIR.match(t)
            and _YEAR.search(t)
            and _DETAILS.search(t)
            or _TITLE.search(t)
            and _YEAR.search(t)
            and _NAME.search(t)
        )
    ):
        return True
    if not _work(t):
        return False
    if _REFER_TO.match(t) or _CHAPTER.match(t):
        return x.mode in ("note", "notes")
    if (
        len(t) < 350
        and _YEAR.search(t)
        and (_INSTITUTION.match(t) or _DISSERTATION.search(t) or _NAME.match(t))
    ):
        return True
    if not x.mode and len(t) > 660 and not _CITE.match(t) and not _NAME.match(t):
        return False
    if len(t) > 365 and not (_PUBLICATION.search(t) or _CITE.search(t) and _NAME.search(t)):
        return False
    if x.mode == "notes":
        return bool(
            _PUBLICATION.search(t)
            or _YEAR.search(t)
            and (_CITE.search(t) or _NAME.match(t) or _TITLE.search(t))
        )
    return bool(
        _PUBLICATION.search(t)
        or x.mode == "note"
        and _YEAR.search(t)
        and _DETAILS.search(t)
        or _CITE.search(t)
        and _NAME.search(t)
        and _DETAILS.search(t)
    )


def _numbered(entries):
    """Require independent evidence of a work, even in a run of numbered paragraphs."""
    numbered = [x for x in entries if x.number is not None]
    credible = {id(x) for x in numbered if _credible(x)}
    anchors = [(x.page, x.number) for x in numbered if isinstance(x.number, int) and id(x) in credible]
    groups = defaultdict(set)
    for x in numbered:
        if isinstance(x.number, int) and id(x) in credible:
            groups[x.proof[0].line.block, x.page].add(x.number)
    works = [x for x in numbered if _MEDICAL.search(x.raw) and _valid(x.raw)]
    medical = len(works) >= 2
    out = []
    for x in numbered:
        n = x.number
        adjacent = isinstance(n, int) and any(
            abs(x.page - p) <= 1 and 0 < abs(n - num) <= 2 for p, num in anchors
        )
        if medical and x in works:
            out.append((n, x.source, x.proof, False))
            continue
        if x.mode == "list" and _work(x.raw):
            out.append((n, x.source, x.proof, False))
            continue
        clustered = len(groups[x.proof[0].line.block, x.page]) >= 3
        if (
            id(x) in credible
            and (
                x.mode in ("notes", "note")
                or adjacent
                or clustered
                or _CITE.search(x.raw)
                or _TITLE.search(x.raw)
                and _DETAILS.search(x.raw)
            )
            or (x.mode == "notes" or adjacent)
            and len(x.raw) < 440
            and (
                _CITE.search(x.raw)
                and _NAME.search(x.raw)
                and (_TITLE.search(x.raw) or _DETAILS.search(x.raw))
                or _NAME.match(x.raw)
                and _YEAR.search(x.raw)
                and len(x.raw) < 255
                or _NAME.search(x.raw)
                and re.search(r"(?i)op\.\s*cit", x.raw)
                and len(x.raw) < 140
            )
        ):
            out.append((n, x.raw, x.proof, True))
    return out


def _unnumbered(entries):
    out = []
    by_page = defaultdict(list)
    for x in entries:
        if x.number is not None:
            continue
        if x.mode == "note" and _work(x.raw) and (_CITE.search(x.raw) or _NAME.match(x.raw)):
            out.append((None, x.raw, x.proof, True))
        elif _BULLET.match(x.raw):
            by_page[x.page].append(x)
        elif (
            x.mode == "list"
            and not _BOOK.match(x.raw)
            and _NAME.match(x.raw)
            and _YEAR.search(x.raw)
            and (_DETAILS.search(x.raw) or _TITLE.search(x.raw))
            and len(x.raw) < 420
            and "\n" not in x.proof[0].original
        ):
            out.append((None, x.raw, x.proof, False))
    for group in by_page.values():
        named = [x for x in group if _work(_BULLET.sub("", x.raw))]
        under_label = [x for x in group if x.mode == "list"]
        if len(under_label) < 2 and len(named) < 3 and not any(x in named for x in under_label):
            continue
        for x in group:
            t = _BULLET.sub("", x.raw)
            if x in named or (
                x.mode == "list"
                and len(t) <= 260
                and (
                    _YEAR.search(t)
                    or _NAME.search(t)
                    or " - " in t
                    or " : " in t
                    or len(t) <= 65
                    and len(t.split()) >= 2
                    and t[0].isupper()
                )
            ):
                out.append((None, t, x.proof, False))
    return out


_DATED = re.compile(r"(?:1\s?[5-9]|20)\d{2}[a-e]?\s*[:—–]")


def _short_lists(a, items, first):
    """Some short articles end with bare scientific citations or a reading box."""
    journals = defaultdict(list)
    books = defaultdict(list)
    label = None
    result = []
    previous = None
    for b in items:
        if len(b.text) < 70 and _SOURCES.fullmatch(fold(b.text)):
            label = b
            continue
        if label and (b.page != label.page or b.kind == "Section-header"):
            label = None
        if b.page < first or b.kind not in ("Text", "Footnote"):
            continue
        if _BULLET.match(b.text) and previous and previous.page == b.page and previous.text.endswith(":"):
            t = _BULLET.sub("", b.text)
            if (
                _valid(t)
                and re.search(r"\([A-ZÀ-Ý][\w’-]+\s*:\s*\S.+(?:1[6-9]|20)\d\d\)\.?$", t)
                and re.search(r"(?:de|par) [A-ZÀ-Ý] *\. *[A-ZÀ-Ý][\w’'-]+\s*:$", previous.text)
            ):
                result.append((None, t, [b], False))
        for line in (b.original or b.text).splitlines():
            t = lib.plain(line)
            if len(t) < 290 and _JOURNAL.match(t):
                journals[b.page].append((None, t, [b], False))
            elif len(t) < 370 and _CONGRESS.match(t):
                result.append((None, t, [b], False))
            elif label and label.column in (0, b.column) and _BOOK.match(t):
                books[b.page].append((None, t, [b], False))
        previous = b
    for group in journals.values():
        if sum(bool(_YEAR.search(t)) for _, t, _, _ in group) >= 2:
            result.extend(group)
    for group in books.values():
        if len(group) >= 2:
            result.extend(group)
    for page in range(max(first, a.count - 1), a.count + 1):
        rows = a.lines(page)
        heads = [
            l
            for l in rows
            if len(l.text) < 30 and fold(l.text) in ("ensavoir", "pourensavoirplus", "parasabermais")
        ]
        if not heads:
            continue
        head = max(heads, key=lambda l: l.y)
        groups = defaultdict(list)
        w = a.pages[page - 1]["w"]
        for l in rows:
            if head.bottom < l.y < head.bottom + 115 and l.size < head.size and abs(head.x - l.x) < 20:
                groups[l.block].append(l)
        records = []
        for lines in groups.values():
            t = join([l.text for l in lines], article=a)
            if _valid(t) and len(t) < 360 and (_NAME.search(t) or _PUBLICATION.search(t)):
                blocks = [lib.Block(l, "Text", None, l.text, l.text, w) for l in lines]
                records.append((None, t, blocks, False))
        if len(records) >= 2 and any(_PUBLICATION.search(t) and _YEAR.search(t) for _, t, _, _ in records):
            result.extend(records)
    return result


def _author_year_list(a, items):
    """A series of short author-year keys can replace an explicit section heading."""
    result = []
    for b in lib._ordered(items):
        if b.kind != "Text" or b.page < a.count * 0.5:
            continue
        if _AUTHOR_YEAR.match(b.text) and _valid(b.text):
            result.append((None, b.text, [b], False))
        elif result:
            _, t, proof, _ = result[-1]
            if len(t) < 90 and not t.endswith((".", ")")) and _DETAILS.search(b.text) and len(b.text) < 150:
                result[-1] = (None, t + " " + b.text, proof + [b], False)
    return result if len(result) >= 3 else []


def _native_list(a, first):
    """Recover densely printed hanging lists split or reordered by multi-column OCR."""
    heading = next(
        (
            l
            for p in range(max(first, a.count // 2), a.count + 1)
            for l in a.rows(p)
            if len(l.text) < 47
            and fold(l.text)
            in {"referencesbibliographiques", "referenciasbibliograficas", "bibliographie", "bibliografia"}
        ),
        None,
    )
    if not heading:
        return []
    result, current = [], []

    def flush():
        if not current:
            return
        t = join([l.text for l in current], article=a)
        if _valid(t) and (_DATED.search(t[:135]) or re.search("(?i)in press|sous presse", t)):
            proof = [lib.Block(l, "Text", None, l.text, l.text, a.pages[l.page - 1]["w"]) for l in current]
            result.append((None, t, proof, False))
        current.clear()

    for p in range(heading.page, a.count + 1):
        w = a.pages[p - 1]["w"]
        rows = [l for l in a.lines(p) if not l.text.isdigit() and l.end - l.x <= 0.45 * w]
        dates = [l for l in rows if _DATED.search(l.text)]
        if len(dates) < 4:
            break
        # Estimate the column starts from the left positions of date-bearing rows.
        starts = []
        for x in sorted(l.x for l in dates):
            if not starts or x - starts[-1] >= 0.15 * w:
                starts.append(x)
        if len(starts) < 2:
            break
        font = median(l.size for l in dates)
        for index, lo in enumerate(starts):
            hi = starts[index + 1] if index + 1 < len(starts) else w + 5
            group = [
                l
                for l in rows
                if lo - 0.062 * w <= l.x <= lo + 0.125 * w and l.end < hi + 1 and abs(l.size - font) < 1.7
            ]
            if p == heading.page and (
                not index or not any(l.y < heading.y and _DATED.search(l.text) for l in group)
            ):
                group = [l for l in group if l.y > heading.bottom - 2]
            if not group:
                continue
            edge = min(l.x for l in group)
            for i, l in enumerate(group):
                start = l.x > edge + 5 and l.text[:1].isupper()
                lead = " ".join(row.text for row in group[i : i + 3])
                continued = i + 1 == len(group) and current and current[-1].text.endswith(".")
                if start and (
                    continued
                    or _DATED.search(lead[:115])
                    or re.search(r"(?i)in press|sous presse", lead[:60])
                ):
                    flush()
                    current.append(l)
                elif current:
                    current.append(l)
    flush()
    return result if len(result) >= 5 else []


def recover(a, items, first):
    """Return (number, printed text, evidence blocks, is_note) candidates."""
    if native := _native_list(a, first):
        return native
    items = list(items)
    if keyed := _author_year_list(a, items):
        return keyed
    entries = _entries(a, items, first)
    found = _numbered(entries) + _unnumbered(entries) + _short_lists(a, items, first)
    if any(not x[3] for x in found):
        # A printed list takes precedence over incidental repeated citations in notes.
        found = [x for x in found if not x[3]]
    seen = set()
    result = []
    for num, t, proof, is_note in found:
        key = (num, fold(t)[:48]) if num is not None else fold(t)
        if key in seen:
            continue
        seen.add(key)
        result.append((num, t, proof, is_note))
    return sorted(
        result, key=lambda x: (x[2][0].page, x[0] if isinstance(x[0], int) else 9999, x[2][0].line.y)
    )
