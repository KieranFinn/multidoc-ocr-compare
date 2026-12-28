"""Keep the bibliographic year separate from a URL, access date or DOI suffix."""

from __future__ import annotations

from collections import defaultdict
import hashlib
import re

from layoutx.ru import ref_parts, reference_overlap

_BOUNDARY = re.compile(
    r"(?i)(?:\b(?:дата (?:обращения|посещения)|accessed|access (?:on|date)|acesso (?:em|a)|"
    r"dispon[ií]vel (?:em|on)|disponible (?:en ligne|à|sur)|режим доступа|consult[ée]e? le)\b|"
    r"\b(?:URL|acesso)\s*:|\bDOI\s*[:. ]\s*(?=https?|10[.])|https?://)"
)
_PRINTED_YEAR = re.compile(r"(?<![\w/])((?:18|19|20)\d{2}[a-z]?)(?![\w/])")
_DIGITS = re.compile(r"(?<!\d)((?:18|19|20)\d{2})(?!\d)")
_AFTER = re.compile(
    r"(?i)^(?:\s*[]).,;:*–—-]*\s*)"
    r"(?:(?:т\.|v\.|pp?\.|[cс]\.|no\.?|n[º°.]|volume|vol\.|том|№|вып\.)\s*\d|"
    r"(?:[\[(]?\d{1,3}[\])]?\s*[(,:])|\[?(?:электронный ресурс|en ligne|internet)\]?|$)"
)
_END_YEAR = re.compile(
    r"(?i)(?:[,;]|\s[:–—-]|\.\s*|\b(?:ed|jan|fev|mar|abr|maio|jun|jul|ago|set|out|nov|dez)\.?)\s*$"
)
_BROKEN = re.compile(r"[\x00\ufffd□☐]|<sup>|<sub>|\{|\}")
_ID = re.compile(
    r"(?i)(?:\b(?:isbn|issn|n[º°.]|vol(?:ume)?\.?|v\.|t\.|т\.|том|вып\.|no\.?|núm\.?|numéro|pp?\.?|[сc]\.)|№)\s*[:#]?\s*$"
)
_MARKUP = re.compile(r"</?(?:u|i|b|em|strong)>")
_EXTRA = re.compile(
    r"(?i)(?:https?://\S+\s+|10\.\d{4,9}/\S+\s+)(?![\W_]*(?:acesso|accessed|дата|consult|dispon[ií]vel|URL|DOI|en ligne|Режим доступа))\s*(?:\d{1,3}[.)] |[A-ZÀ-ÝА-ЯЁ][^\d]{13,})"
)


def parts(raw):
    text = " ".join(_MARKUP.sub("", raw or "").replace("*", "").split())
    m = _BOUNDARY.search(text)
    return (text[: m.start()].rstrip(" <(["), text[m.start() :]) if m else (text, "")


def dates(text):
    """Keep a/b/c letters when identifying individual cited works."""
    clean = re.sub(r"(?<!\d)\d{1,6}\s*[-‐‑−–—]\s*\d{1,6}(?!\d)", " ", text)
    return set(_PRINTED_YEAR.findall(clean))


def proposal(row):
    if (
        not isinstance(row, dict)
        or not row.get("page")
        or not row.get("raw")
        or reference_overlap._manual(row)
        or row.get("year_evidence")
        or row.get("style") == "footnote"
        or row.get("source_review")
        or row.get("page_end", row["page"]) != row["page"]
        or _BROKEN.search(row["raw"])
    ):
        return
    struct = row.get("printed_structure") or {}
    if struct and (struct.get("version") != "journal_parts_v1" or "year" in struct.get("fields", [])):
        return
    old = str(row.get("year") or "")
    if old and not _DIGITS.fullmatch(old):
        return
    text, tail = parts(row["raw"])
    if not tail or len(text) < 27 or _EXTRA.search(tail):
        return
    # Never borrow a year across a joined second work. Long prose following
    # an identifier and multiple independent URLs require a split first.
    if len(re.findall(r"(?i)https?://", tail)) > 1:
        return
    residue = re.sub(r"(?i)(?:https?://|10\.\d{4,9}/)\S+", " ", tail)
    if len(re.findall(r"[^\W\d_]{3,}", residue)) >= 8:
        return
    if re.search(r"\s\d{1,3}[.)]?\s+[A-ZÀ-ÝА-ЯЁ]{2,}|\(\d{4}\)\s*[A-ZÀ-ÝА-ЯЁ]", residue):
        return
    if old and (old in text or old not in _DIGITS.findall(tail)):
        return
    choices = dates(text)
    if len(choices) != 1:
        return
    choice = next(iter(choices))
    hits = [m for m in _PRINTED_YEAR.finditer(text) if m[1] == choice]
    if len(hits) != 1:
        return
    hit = hits[0]
    pre = text[: hit.start()]
    post = text[hit.end() :]
    if _ID.search(pre) or re.search(r"(?:\d\s*[-–—]|[/=])\s*$", pre) or re.match(r"\s*[-–—]\s?\d", post):
        return
    if (
        pre.endswith("(")
        and re.match(r"^\)\s*[,.:–—]?\s*[A-ZА-ЯЁÀ-Ý«“\"']\S", post)
        and 1 < len(pre) < 240
        and not re.search(r"(?i)\b(?:vol|n|p|Т|вып|№)\.?\s*\(?$", pre)
    ):
        basis = "author_year"
    elif _AFTER.match(post) and len(pre) > 24 and _END_YEAR.search(pre):
        basis = "imprint"
        if re.search(r"(?i)(?:\b(?:de|до|от|за|из|années?|em|en|в|года?)|/\d+|\d{2}\.\d{2}\.)\s*$", pre):
            return
        if re.search(r"\d\.\s*$", pre) and not re.search(
            r"(?:\s|^)(?:pp?|[сc])\.?\s*\d+\s*[-–—]\s*\d+\.\s*$", pre, re.I
        ):
            return
        if re.match(r"^[.]\d", post):
            return
    else:
        return
    return choice[:4], choice, basis


def apply(a, meta, language):
    if getattr(a, "incomplete_source", False):
        return
    cited = defaultdict(set)
    for span in meta.get("citation_spans") or []:
        if not isinstance(span, dict) or not span.get("year"):
            continue
        for v in span.get("linked_refs") or []:
            if isinstance(v, dict):
                cited[v.get("index")].update(dates(span.get("citation_text", "")) or {str(span["year"])})
    cache = {}
    proof = []
    for i, row in enumerate(meta.get("references") or []):
        result = proposal(row)
        if not result:
            continue
        year, edition, basis = result
        if cited[i] and not (edition in cited[i] or year in cited[i]):
            continue
        p = row["page"]
        start = getattr(a, "article_start", None) or getattr(a, "start", 1)
        if type(p) is not int or not start <= p <= min(a.count, getattr(a, "article_end", None) or a.count):
            continue
        if p not in cache:
            cache[p] = ref_parts._key(" ".join(x.text for x in a.rows(p)))
        value = ref_parts._key(_MARKUP.sub("", row["raw"]))
        if cache[p].count(value) != 1:
            continue
        proof.append(
            {
                "index": i,
                "page": p,
                "before": row.get("year"),
                "after": year,
                "printed": edition,
                "uid": row.get("uid"),
                "basis": basis,
                "source": "pdf_complete_entry",
                "raw_sha256": hashlib.sha256(row["raw"].encode()).hexdigest(),
            }
        )
        row["year"] = year
        row["year_evidence"] = {"printed": edition, "rule": language + "_publication_year", "page": p}
    if proof:
        a.evidence["reference_years"] = {"rule": language + "_publication_year", "changes": proof}
        a.changes["reference_years"] = language + "_publication_year"
