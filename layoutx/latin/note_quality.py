"""Distinguish bibliographic notes from comments, addresses and numbered prose."""

from __future__ import annotations

import re
from collections import defaultdict

from . import endnotes as en
from . import library as lib
from .affiliations import fold

_CONTACT = re.compile(
    r"(?i)(?:\b(?:t[eé]l(?:[ée]phone)?|fax|cep)\.?\s*[.:(]*\s*\d|"
    r"[\w.-]+@[\w.-]+|\b(?:e-?mail|orcid|endere[çc]o eletr[oô]nico|caixa postal|"
    r"mestrand[oa]|doutorand[oa]|ma[iî]tre de conf[eé]rences|charg[eé]e? d['’][eé]tudes|"
    r"enseignant-chercheur|professeur [aà] l['’]universit[eé]|coordinatrice de|"
    r"professor d[oa] departamento|licenciad[ao] em)\b)"
)
_NONWORK = re.compile(
    r"(?i)^(?:(?:liens?|links?|sites? web|fonte|source)\s*:\s*|(?:voir|cf\.?)\s+)?"
    r"(?:https?://|www\.)\S*(?:\s*(?:e |et |, )?(?:https?://|www\.)\S*)*[., ]*$|"
    r"^(?:\W*)(?:liens?|links?)\s*:\s*https?://|"
    r"^(?:(?:[a-z]{1,4}\.)?\s*)?(?:ibid(?:em)?|idem|id|op\.?\s*cit|obra citada)\b"
    r"[.,\s0-9ipà-]{0,36}$|"
    r"\binsufici[eê]ncia de informa[çc][õo]es\b|[0-9]+(?:[.,]\d+)?(?:\s+\d+[.,]\d+){3,}|"
    r"\b(?:consulte[rz]? le site|"
    r"sous-pr[eé]fet et d[eé]put[eé]|fut [eé]galement consultant|cette association de loi|"
    r"f[eé]d[eé]ration en nombre|nombre de licenci[eé]s|"
    r"testes? (?:qui-quadrado|de Mann)|n[ií]vel de signific[aâ]ncia|impressa em|"
    r"th[eè]se en pr[eé]paration|trata-se de uma pesquisa de doutorado|"
    r"(?:este|o presente) artigo (?:[eé] (?:uma|a) vers[aã]o|tem origem|se baseia no)|"
    r"(?:le pr[eé]sent|cet) article provient d['’]une|"
    r"remercie(?:r|ments)? (?:ici |l['’]|le |les )|gostaria de agradecer|a quem o autor agradece)\b"
)
_CATALOGUE = re.compile(
    r"(?i)(?:\b(?:revue|revista|journal|bulletin|actes|anais|vol\.|tome|diss\.|th[eè]se|tese|"
    r"press(?:es)?|[ée]ditions?|editora|gallimard|seuil|ISBN|doi|apud|acesso em|dispon[ií]vel em)\b|"
    r"\b(?:pp?|chap|cap|vol)\. *\d+|10\.\d{4,}/|\bn[°º]\s*\d+|"
    r"\bin\s*:\s*[a-z]|(?:19|20)\d\d[,;: ]+\d{1,4}[-–]\d{1,4})"
)
_IN_DOCUMENT = re.compile(
    r"(?i)\b(?:ci-dessus|ci-dessous|supra|infra|tableau|tabela|tab\.|quadro|"
    r"fig\.?|figura|figure|annexe|anexo|sch[eé]ma|nota acima|note pr[eé]c[eé]dente) *\d*"
)
_ARCHIVE = re.compile(
    r"(?i)(?:^(?:AD\d+|A\.[CD]\.|S\.H\.D\.|B\.?N\.?F\.?|AMR|AN)\b.{0,95}(?:fol|f°|\d+[,;/.-]\s*\d+)|"
    r"\b(?:archives? (?:d[eé]partementales|nationales|municipales)|fonds de|"
    r"arr[eê]t du|circulaire n[o°]|d[eé]cret n[o°]|tribunal|CJUE|CE,? \d+ [a-zéû]+ \d{4})\b)"
)
_AUTHOR = re.compile(
    r"^(?:(?:[A-ZÀ-Ý]\.\s*){1,3}[A-ZÀ-Ý][\w’'-]+|[A-ZÀ-Ý]{3,}[, ]|"
    r"[A-ZÀ-Ý][\w’'-]+, *[A-ZÀ-Ý]|[A-ZÀ-Ý][\w’'-]+ +[A-ZÀ-Ý][\w’'-]+[,(:])"
)
_LINK = re.compile(r"(?:https?://|www\.)", re.IGNORECASE)
_WEB_WORK = re.compile(
    r"(?i)(?:\b(?:voir|ver|consulter|cf\.) +[«“*\"].{7,110}[»”*\"] +(sur|em|in) (?:www|http)|"
    r"\bvoir le discours .{8,150} par .{8,90}(?:www|http)|"
    r"n[°º]\s*\d+[^.]{2,22}(?:19|20)\d{2}.*\brev(?:ue|ista)\b)"
)
_DATED_INTERVIEW = re.compile(
    r"\b[A-ZÀ-Ý][\wÀ-ÿ'’-]+(?: +[A-ZÀ-Ý][\wÀ-ÿ'’-]+){0,4} du \d{1,2} [a-zéû]+ "
    r"(?:19|20)\d\d *: *«[^»]{8,250}»[, ]+entretien avec [A-ZÀ-Ý][\w’-]+ +[A-ZÀ-Ý][\w’-]+"
    r"\.?\s+https?://\S+"
)
_BOOK_PART = re.compile(r"(?i)(?:\b(?:art\.|op\.)?\s*cit\.,? *p+\. *\d+|\*\s*\([IVX,\d ]+\) .{0,12}pp?\.\d+)")
_NOTES_END = re.compile(r"(?i)^(?:auteurs?|sobre os? autores?|abstracts?|r[eé]sum[eé]s?|resumos?)\s*:?$")


def _discard(t):
    return (
        not t
        or _CONTACT.search(t)
        or _NONWORK.search(t)
        or re.search(r"(?i)\b(?:r[eé]sum[eé]|abstract|resumo|mots[- ]clés) *:", t[:130])
        or t.startswith(("©", "ISSN", "HAL Id:", "To cite this version:"))
        or re.match(r"(?i)^(?:fig(?:ura|ure)?|tableau|tabela|quadro|annexe) *\d", t)
        or _IN_DOCUMENT.search(t)
        and len(t) < 135
        and not en._YEAR.search(t)
    )


def _identifiable(t, *, anchored=False):
    """A work may be abbreviated, but a year, a place or an URL alone is not enough."""
    if _discard(t) or len(t) < 18 or len(t) > 2800:
        return False
    if _ARCHIVE.search(t) and re.search(r"\d", t):
        return True
    if _WEB_WORK.search(t):
        return True
    if en._CHAPTER.match(t) or en._REFER_TO.match(t) or en._ISSUE_PAGES.search(t):
        return True
    if en._YEAR.search(t) and en._DOCUMENT.search(t):
        return True
    if en._MEDICAL.search(t):
        return bool(en._NAME.search(t) or _AUTHOR.match(t))
    if en._PERSON.match(t) and not en._INSTITUTION.match(t):
        return False
    year = en._YEAR.search(t)
    author = _AUTHOR.match(t) or en._NAME.match(t) or en._AUTHOR_PAIR.match(t)
    named = en._NAME.search(t)
    catalog = _CATALOGUE.search(t)
    title = en._TITLE.search(t)
    cited = en._CITE.search(t)
    if _LINK.search(t):
        if re.match(r"(?i)^[: ]*(?:https?://|www\.)", t):
            return False
        if year and author and year.start() < 100:
            return True
        if not (catalog or title and named and year):
            return False
    if _BOOK_PART.search(t) and (named or author or title):
        return True
    if (
        author
        and len(t) >= 45
        and re.search(r"(?i)\bop\.\s*cit", t)
        and re.search(r"\.\s+[A-ZÀ-Ý]\w{2,} ", t)
    ):
        return True
    if re.search(r"\*[^*]{8,120}\* *\([A-ZÀ-Ý][^()]{2,72}, *(?:19|20)\d{2}\)", t):
        return True
    if year and catalog and (author or named or cited or title):
        return True
    if year and author and len(t) < 650 and (title or en._DETAILS.search(t) or anchored and "," in t):
        return True
    if year and title and named and (cited or anchored and len(t) < 420):
        return True
    if named and cited and (catalog or title and len(t) < 360):
        return True
    if author and title and catalog:
        return True
    return bool(cited and catalog and len(t) < 350 and re.search(r"\b[A-ZÀ-Ý]{3,}\b", t))


def _key(text):
    return fold(lib.ORDER.sub("", lib.plain(text or "")))


def _belongs_to(item, seen):
    """Allow tiny OCR differences when the same note occurs in both text layers."""
    num, text, proof, _ = item
    key = _key(text)
    for n, s, uid in seen[proof[0].page]:
        if num is not None and n != "None" and n != str(num):
            continue
        if (
            s == key
            or num is not None
            and n == str(num)
            and (uid and uid == proof[0].uid or min(len(key), len(s)) > 28 and key[:28] == s[:28])
        ):
            return True
        if min(len(s), len(key)) > 29 and abs(len(s) - len(key)) > 24 and (s in key or key in s):
            return True
    return False


def _under_notes(items):
    return [(b.page, b.line.y) for b in items if len(b.text) < 55 and en._NOTES.fullmatch(fold(b.text))]


def _clean_number(text, n):
    t = lib.plain(text).split(" ## ", 1)[0]
    match = en._NUM.match(t)
    if match and str(n) in match.groups():
        t = t[match.end() :]
    return t.strip()


def _remember(item, seen):
    num, text, proof, _ = item
    seen[proof[0].page].append((str(num), _key(text), proof[0].uid))


def _web_notes(a, items):
    """An interview may follow a long explanatory note whose digit was detached by OCR."""
    for b in items:
        if b.kind != "Footnote" or "entretien avec" not in b.text:
            continue
        match = _DATED_INTERVIEW.search(b.text)
        if not match:
            continue
        num = next(
            (
                int(l.text)
                for l in a.rows(b.page)
                if l.text.isdigit()
                and len(l.text) < 4
                and abs(l.y - b.line.y) < 8
                and abs(l.x - b.line.x) < 25
            ),
            None,
        )
        yield num, match[0], [b], True


def _formal_notes(a, items, first, printed, old_notes, heads):
    """Only supplement a formal list with separately printed notes."""
    occupied = {r["uid"] for r in printed if r.get("uid")}
    old = {n["uid"] for n in old_notes if n.get("uid")}
    known = occupied | old
    candidates = [
        b
        for b in items
        if b.kind == "Footnote" and b.uid not in known and en._YEAR.search(b.text) and en._NUM.match(b.text)
    ]
    if not heads and not candidates:
        return []
    source = items if heads else candidates
    entries = [x for x in en._entries(a, source, first) if x.mode in ("note", "notes")]
    seen = defaultdict(list)
    for r in printed + old_notes:
        seen[r.get("page")].append((str(r.get("num")), _key(r.get("raw")), r.get("uid")))
    extra = []
    for item in en._numbered(entries) + en._unnumbered(entries):
        num, text, proof, is_note = item
        if (
            not is_note
            or num is None
            or num == "*"
            and not _AUTHOR.match(text)
            or proof[0].uid in occupied
            or _belongs_to(item, seen)
            or not _identifiable(text, anchored=True)
        ):
            continue
        _remember(item, seen)
        extra.append(item)
    return sorted(extra, key=_order)


def _order(item):
    n, _, proof, _ = item
    return proof[0].page, int(n) if str(n).isdigit() else 9999, proof[0].line.y


def select(a, items, first, refs, old_notes):
    """Retain formal references and recover independently attested printed notes."""
    printed = [r for r in refs if r.get("style") != "footnote"]
    heads = _under_notes(items)
    if heads:
        stop = next(
            ((b.page, b.line.y) for b in items if (b.page, b.line.y) > heads[0] and _NOTES_END.match(b.text)),
            None,
        )
        if stop:
            items = [b for b in items if (b.page, b.line.y) < stop]
    if printed:
        return printed, _formal_notes(a, items, first, printed, old_notes, heads)
    if not refs:
        return [], []
    fresh = en.recover(a, items, first)
    if any(not x[-1] for x in fresh):
        return [], fresh
    by_uid = {(b.page, b.uid): b for b in items if b.uid}
    seen = defaultdict(list)
    records = []
    nums = {n for n, *_ in fresh if isinstance(n, int)}
    for item in fresh:
        n, t, proof, _ = item
        t = _clean_number(t, n)
        item = n, t, proof, True
        if n is None and not (_AUTHOR.match(t) or en._CITE.match(t) or _ARCHIVE.search(t)):
            continue
        if isinstance(n, int) and n > 100 and not any(0 < abs(n - nn) < 6 for nn in nums):
            continue
        if _belongs_to(item, seen) or not _identifiable(
            t, anchored=proof[0].kind == "Footnote" or bool(heads)
        ):
            continue
        _remember(item, seen)
        records.append(item)
    for item in _web_notes(a, items):
        if not _belongs_to(item, seen):
            _remember(item, seen)
            records.append(item)
    keep = []
    segmented = {}
    # Legacy records can contain real works not recognized by the new segmenter.
    for r in refs + old_notes:
        p, uid = r.get("page"), r.get("uid")
        b = by_uid.get((p, uid))
        t = _clean_number(r.get("raw") or "", r.get("num"))
        if not b or p < first or _discard(t):
            continue
        if heads and (p, b.line.y + 1) < heads[0] and b.kind != "Footnote":
            continue
        # A formerly merged entry must not reintroduce its following notes.
        if (p, uid) not in segmented:
            segmented[p, uid] = {
                str(n): value for n, value, _ in en._parts(b.original or b.text) if n is not None
            }
        parts = segmented[p, uid]
        if str(r.get("num")) in parts:
            printed_text = parts[str(r.get("num"))]
            if len(t) > len(printed_text) + 8 and _key(printed_text)[:24] in _key(t):
                t = printed_text
        elif parts and _key(t) not in _key(b.text):
            continue
        anchored = b.kind == "Footnote" or bool(heads)
        if not _identifiable(t, anchored=anchored):
            continue
        if _key(t)[:32] not in _key(b.text) or len(t) > len(b.text) * 1.2 + 25:
            continue
        item = (r.get("num"), t, [b], True)
        if _belongs_to(item, seen):
            continue
        if r in refs and t == _clean_number(r.get("raw"), r.get("num")):
            keep.append(r)
        _remember(item, seen)
        records.append(item)
    if len(records) == len(keep):
        return keep, []
    records.sort(key=_order)
    return [], records
