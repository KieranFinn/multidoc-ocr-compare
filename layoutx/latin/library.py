"""Locate a printed reference section without treating its entries as footnotes."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from .affiliations import fold

YEAR = re.compile(r"(?<!\d)(?:1[5-9]\d{2}|20[0-3]\d)[a-e]?(?!\d)")
NAMED = re.compile(r"\[([A-ZÀ-Ý][A-Za-zÀ-ÿ'’\-]{2,24}(?:\s*\d{1,4}[a-z]?)?)\]")
HEAD = re.compile(
    r"(?:[ivx]{1,5}|\d{1,2})?(?:references?(?:bibliographiques?|citees|utilisees|generales|selectionnees)?|"
    r"referencias?(?:bibliograficas?|citadas|consultadas|documentais|utilizadas|dasfontes|eletronicas)?|"
    r"bibliografia(?:citada|consultada|selecionada|utilizada|basica|geral|recomendada)?|"
    r"bibliograph(?:y|ie)(?:sommaire|selective|indicative|generale|citee|consultee|succincte)?|"
    r"literatur[ae]citad[ao]|obras(?:citadas|consultadas)|ouvrages(?:cites|consultes)|"
    r"pour(?:ensavoirplus|allerplusloin)|fontes(?:ebibliografia|consultadas)|"
    r"textescites|notase?referencias|indicacoesbibliograficas|sourcesbibliographiques|"
    r"literaturecited|workscited|citedliterature|bibliografiche|orientacaobibliografica)"
)
END = re.compile(
    r"(?i)^\s*(?:annex[ea]s?\b|ap[eê]ndice|appendix|fig(?:ure|ura)?\.?\s+\d|"
    r"notas?(?:\s+de fim)?\s*[:.]*$|notes?\s*[:.]*$|[aà] propos de l['’]auteur|"
    r"r[eé]sum[eé]\b|resum[oe]\b|abstract\b|summary\b|zusammenfassung|"
    r"mots?[- ]cl[ée]s?|palavras[- ]chave|key\s*words|sobre [oa]s? autor|"
    r"re[çc]u le|recebid[oa]\b|aceit[oa]\b|submitted\b|accepted\b|received\b|"
    r"remerciements\b|agradecimentos\b|contribui[cç][aã]o d[oa]s? autor|"
    r"[aà] propos de\b|les auteurs\b|conflit[s]? d['’]int[ée]r[êe]ts|copyright\b|"
    r"como citar|how to cite|correspond[eê]ncia\b|tradu[cç][aã]o de\b|©|"
    r"financiamento\b|autores\s*$|pour citer|cr[ée][ée]e en |date de r[ée]ception|"
    r"texto (?:recebido|aprovado)|d[ée]p[oô]t l[ée]gal\b)"
)
ORDER = re.compile(
    r"^\s*(?:\[\s*(\d{1,3})\s*\]|\(\s*(\d{1,3})\s*\)|"
    r"(\d{1,3})\s*[|•.)–-](?!\d)|(\d{1,3})\s+(?=[A-ZÀ-Ý]))\s*"
)
INLINE = re.compile(
    r"^(?:R[ÉE]F[ÉE]RENCES(?: BIBLIOGRAPHIQUES)?|REFER[ÊE]NCIAS(?: BIBLIOGR[ÁA]FICAS)?|"
    r"BIBLIOGRAPHIE|BIBLIOGRAFIA|Pour en savoir plus)\s*[:.–-]?\s+(?=[A-ZÀ-Ý\[•\d])"
)
DETAIL = re.compile(
    r"(?i)(?:\b(?:p{1,2}|vol|v|t|ed|org|trad|n[º°o]?|fasc)\.\s*\d|"
    r"\b(?:press|presses|revista|journal|revue|[ée]ditions?|editora|anais|paris|london|"
    r"s[ãa]o paulo|new york|montr[ée]al|dispon[ií]vel em|consult[ée] le|acesso em|"
    r"brasilia|rio de janeiro|porto alegre|coimbra|cidades|doutorado|dissertaç[ãa]o|"
    r"th[eè]se|tese|bulletin|university|universit[ée]|universidade|in:\s*|ISBN|doi)\b|"
    r"https?://|10\.\d{4,}/|\d+[-–]\d+\.?\s*$|\d+\(\d+\):\d+)"
)
AUTHOR = re.compile(
    r"^(?:[_—-]{2,}|[A-ZÀ-ÖØ-Ý][\w'’\-]{1,32}\s*(?:,|\([A-Z]{1,3}\.|"
    r"[A-ZÀ-Ý](?:\.|[A-Z]{1,3}\b)|\((?:19|20)\d\d)|"
    r"(?:[A-ZÀ-Ý]\.\s*){1,3}[A-ZÀ-Ý][\w'’-]{2,}|"
    r"[A-ZÀ-ÖØ-Ý]{3,}(?:[ ,(.]|$))"
)
PROSE = re.compile(
    r"(?i)^(?:ce(?:tte|s)? |pour |les? |une? |dans |sur |ainsi |nous |au |en |"
    r"il |d'après |c['’]est |l['’](?![A-Z]{2,})|o[s]? |a[s]? |um[a]? |"
    r"para |em |entre |com |trata-se |este |esta |uma |conforme |the |this |"
    r"selon |on |desde |comme |n[ao]s? |sous |ver |source\s*:|fonte\s*:|"
    r"fig(?:ure|ura)?\b|tabl(?:eau|e|a)\b|tabela\b|quadro\b)"
)


@dataclass(frozen=True)
class Block:
    line: object
    kind: str
    uid: str | None
    text: str
    original: str
    width: float

    @property
    def page(self):
        return self.line.page

    @property
    def column(self):
        if self.line.end <= self.width * 0.566 and self.line.x < self.width * 0.31:
            return -1
        if self.line.x >= self.width * 0.415 and self.line.end > self.width * 0.62:
            return 1
        return 0


def plain(text):
    text = re.sub(r"\$?\s*(?:\{\})?\^\s*\{([^{}]+)\}\s*\$?", r"\1", text)
    text = re.sub(r"</?(?!https?://)[^>]{1,50}>|^#+\s*|\*\*", "", text, flags=re.IGNORECASE)
    return " ".join(text.replace("\xad", "").replace("\u200b", "").split())


def blocks(a, first):
    for p in range(first, a.count + 1):
        for line in a.ocr_lines(p):
            b = a.ocr(p)["unified"][-line.block - 1]
            original = b.get("main_text") or line.text
            text = plain(original)
            if not text or text.casefold() in {"accepted manuscript", "author accepted manuscript"}:
                continue
            kind = b.get("type") or "Text"
            if kind in {"Page-number", "Image", "Picture", "Table", "Figure", "Formula", "Equation"}:
                continue
            # Some OCR paragraphs begin with a second copy of the native
            # footer, including a running journal citation with issue and year.
            if len(text) > 86 and YEAR.search(text[:90]) and not ORDER.match(text):
                h = a.pages[p - 1]["h"]
                for l in a.rows(p):
                    if l.y < 0.9 * h or len(l.text) < 36 or not text.startswith(l.text):
                        continue
                    if len(text) - len(l.text) > 45:
                        original = text = text[len(l.text) :].lstrip()
                        break
            if kind in ("Page-header", "Page-footer") and not (
                len(text) < 76 and HEAD.fullmatch(fold(text)) or ORDER.match(text) and YEAR.search(text)
            ):
                continue
            width = a.pages[p - 1]["w"]
            prefix = INLINE.match(text)
            if prefix and len(text) > 46 and (YEAR.search(text) or "[" in text):
                yield Block(line, "Section-header", b.get("uid"), prefix[0], prefix[0], width)
                original = text = text[prefix.end() :]
            yield Block(line, kind, b.get("uid"), text, original, width)


def label(b):
    if len(b.text) >= 79:
        return False
    f = fold(b.text)
    return (
        bool(HEAD.fullmatch(f))
        and (b.kind == "Section-header" or f not in ("reference", "referencia", "fontes"))
        and not (f.isdigit() or re.match(r"^\s*\d{3}", b.text))
    )


def _head_score(head, pages):
    return (
        4 * (head.kind == "Section-header")
        + 3 * (head.page >= pages * 0.54)
        + 2 * (fold(head.text) not in ("referencia", "reference", "fontes"))
        + int(fold(head.text).startswith(("referenc", "bibliogr")))
    )


def _after(head, b):
    if b.page != head.page:
        return b.page > head.page
    if head.line == b.line:
        return b != head and not label(b)
    if head.line.x > head.width * 0.37 and b.line.end < head.line.x + 30:
        return False
    if head.column and b.column and b.column != head.column:
        if b.column < head.column:
            return False
        if b.line.y < head.line.bottom - 3:
            return bool(
                number(b.text)
                or len(b.text) < 360
                and AUTHOR.match(_strip(b.text))
                and looks_like_work(b.text, True)
            )
    return b.line.y >= head.line.bottom - 3


def _ordered(data):
    """Order references down each column, not across matching baselines."""
    pages = defaultdict(list)
    for b in data:
        pages[b.page].append(b)
    for page in sorted(pages):
        items = pages[page]
        sides = Counter(b.column for b in items)
        if min(sides[-1], sides[1]) >= 1 and sides[0] < (sides[-1] + sides[1]) * 0.5:
            items.sort(key=lambda b: (b.column > 0, b.line.y, b.line.x))
        yield from items


def _strip(text):
    return text.strip(" \t*•·–—-▸\x17\x84")


def number(text):
    match = ORDER.match(_strip(text))
    if not match:
        return None
    return int(next(v for v in match.groups() if v is not None))


def looks_like_work(text, strict=False):
    raw = ORDER.sub("", _strip(text))
    if len(raw) < 10 or len(raw) > 1000 or END.match(raw):
        return False
    if re.search(r"(?i)\b(?:ISSN|correspond[eê]ncia|corresponding author|e-?mail)\b|[\w.+-]+@\w", raw):
        return False
    if re.match(
        r"(?i)^(?:janvier|décembre|février|juillet|juin|mars|avril|mai|novembre|"
        r"octobre|septembre|août)\s+(?:19|20)\d{2}\b",
        raw,
    ):
        return False
    name = bool(AUTHOR.match(raw))
    year = YEAR.search(raw)
    detail = bool(DETAIL.search(raw))
    if PROSE.match(raw) and not (name and detail or number(text) and year):
        return False
    if strict:
        return (
            name
            and bool(year)
            and (detail or year.start() < 98)
            or detail
            and bool(year)
            and (name or len(raw) < 260 and not PROSE.match(raw))
            or bool(number(text))
            and detail
            and (bool(year) or name)
        )
    return bool(
        year
        or name
        and detail
        or number(text)
        and (name or detail and len(raw) > 32)
        or re.search(r"https?://|ISBN", raw)
    )


def _parts(b):
    text = b.original
    # Printed lists sometimes arrive as a single OCR block. A line break by itself
    # is not sufficient evidence that a second reference starts there.
    parts = re.split(
        r"\n+(?=\s*(?:\[\d{1,3}\]|\(\d{1,3}\)|\d{1,3}\.\s+|[•–—]\s*|"
        r"[A-ZÀ-Ý][A-ZÀ-Ý'’\-]{2,}\s*[,.(]|[A-ZÀ-Ý][\w'’-]+,\s+[A-ZÀ-Ý]\.))|"
        r"(?<=[.;)])\s+(?=\[\d{1,3}\]\s*[A-ZÀ-Ý])",
        text,
    )
    for part in parts:
        s = plain(part)
        if s:
            yield s


def _region(ordered):
    result = []
    waiting = 0
    pending = None
    for b in ordered:
        if label(b):
            continue
        if (b.kind == "Footnote" or len(b.text) < 110) and re.match(
            r"(?i)^(?:correspond[eê]ncia\b|e-mail|endere[çc]o|d[ée]p[oô]t l[ée]gal)", b.text
        ):
            continue
        if b.kind == "Footnote" and re.match(r"^\s*(?:\*|[†‡])", b.text):
            continue
        if END.match(b.text):
            if result:
                break
            continue
        if b.kind == "Section-header" and not (ORDER.match(b.text) or looks_like_work(b.text)):
            if result and not re.match(
                r"(?i)(?:sites?|ouvrages|revues|articles|sources|documents|textes|"
                r"obras|livros|fontes|web|autres r[ée]f[ée]rences)",
                b.text,
            ):
                break
            continue
        for part in _parts(b):
            if END.match(part):
                return result
            if (
                len(part) < 92
                and not YEAR.search(part)
                and AUTHOR.match(_strip(part))
                and not DETAIL.search(part)
                and not number(part)
            ):
                pending = (part, b)
                continue
            proof = [b]
            if pending:
                if YEAR.match(part) or part.startswith(("(", "—", "-")):
                    part = pending[0] + " " + part
                    proof.insert(0, pending[1])
                pending = None
            n = number(part)
            is_work = looks_like_work(part)
            if (
                not is_work
                and part.startswith(("- ", "• "))
                and len(part) > 30
                and re.search(
                    r"(?i)(?:edit|publicat|[ée]di[st]|[ée]cologie|rapport|dossiers?|chiffres?)", part
                )
            ):
                is_work = True
            if (
                not is_work
                and result
                and not n
                and not PROSE.match(part)
                and len(part) < 380
                and (
                    not result[-1][0].rstrip().endswith((".", "!", "?"))
                    or part[:1].islower()
                    or re.match(r"(?i)^(?:https?://|doi:?|dispon[ií]vel|acesso|consult[ée]|p\.)", part)
                )
            ):
                result[-1][0] += " " + part
                result[-1][1].append(b)
                continue
            if is_work and not (b.kind == "Footnote" and not n and not looks_like_work(part, True)):
                result.append([part, proof])
                waiting = 0
            elif result:
                waiting += 1
                if waiting >= 3:
                    return result
    if not result:
        return []
    nums = [number(t) for t, rows in result]
    keyed = {v for v in nums if v is not None}
    if len(keyed) >= 3 and len(keyed) >= len(result) * 0.70:
        result = [item for item in result if number(item[0]) is not None or looks_like_work(item[0], True)]
        if all(number(t) is not None for t, rows in result):
            result.sort(key=lambda x: number(x[0]))
    return result


def _cluster(items, pages):
    """Require a consecutive cluster of bibliographic records for an unlabelled list."""
    best = []
    run = []
    for b in _ordered([b for b in items if b.page >= pages * 0.45 and b.kind != "Footnote"]):
        if not looks_like_work(b.text, True) or len(b.text) > 510:
            run = []
            continue
        run.append([b.text, [b]])
        if len(run) > len(best):
            best = list(run)
    if len(best) < 3:
        return []
    nums = {number(t) for t, rows in best}
    if {1, 2, 3} <= nums or (
        len(best) >= 4 and sum(bool(AUTHOR.match(_strip(t))) for t, rows in best) >= len(best) * 0.7
    ):
        return best
    return []


def _named_list(a, head, after):
    """Read a labelled list across page breaks, including rows OCR missed at a page edge."""
    keys = {fold(m[1]) for b in after if (m := NAMED.match(b.text))}
    if len(keys) < 3:
        return []
    records = []
    for page in range(head.page, a.count + 1):
        w, h = (a.pages[page - 1][k] for k in ("w", "h"))
        for line in a.lines(page):
            if page == head.page and line.y < head.line.bottom - 3 or line.y > 0.953 * h:
                continue
            t = line.text.strip()
            if not t or t.isdigit() or t.casefold() == "accepted manuscript":
                continue
            b = Block(line, "Text", None, t, t, w)
            if NAMED.match(t):
                records.append([t, [b]])
            elif records:
                if END.match(t) or label(b):
                    break
                prev, proof = records[-1]
                if abs(proof[0].line.size - line.size) > 1.1 or len(prev) > 650:
                    continue
                records[-1][0] = (prev[:-1] if prev.endswith("-") and t[0].islower() else prev + " ") + t
                proof.append(b)
    read = [fold(NAMED.match(t)[1]) for t, _ in records]
    if len(set(read)) != len(read) or not keys.issubset(set(read)):
        return []
    if sum(bool(YEAR.search(t) or DETAIL.search(t)) for t, _ in records) < 0.8 * len(records):
        return []
    return records


def find(a, items, existing):
    """Return the section delimiter, the entries, and all plausible delimiters."""
    heads = [b for b in items if label(b)]
    heads.sort(key=lambda b: (_head_score(b, a.count), b.page), reverse=True)
    for head in heads:
        after = [b for b in items if _after(head, b)]
        found = _named_list(a, head, after) or _region(_ordered(after))
        if fold(head.text) == "reference" and found and head.page < a.count * 0.65:
            # French review articles place the single work under « Référence »
            # before the first review paragraph, which often repeats its year.
            found = found[:1]
        if found and (
            len(found) >= 2
            or looks_like_work(found[0][0], True)
            or head.kind == "Section-header"
            and YEAR.search(found[0][0])
        ):
            return head, found, heads
    if not existing or not heads:
        return None, _cluster(items, a.count), heads
    return None, [], heads
