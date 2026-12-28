"""Only refine existing reference subfields when the entire row is printed once on its page."""

from __future__ import annotations

import hashlib
import re
import unicodedata

_ORDINAL = re.compile(r"^(?:\[\d{1,4}\]|\d{1,4}[.)])\s*")
_YEAR = r"(?:18|19|20)\d{2}"
_PAGES = r"([1-9]\d{0,5})\s*[-‐‑−–—]\s*([1-9]\d{0,5}|0\d{0,4})"
_IMPRINT = re.compile(
    r"(?i)(?:\b(?:URL|DOI)\s*[:.]?\s*(?=https?|10\.)|https?://|(?:\(|\[)?(?:дата обращения|accessed)\b|\bdoi\s*:|\bDisponível em\s*:)"
)
_RANGE = re.compile(rf"(?i)\b(?:pp?|[cср])\.?\s*{_PAGES}(?![\d/])")
_VOL = re.compile(r"(?i)\b(?:[vтt]\.|vol[. ]|volume |том )\s*([1-9]\d{0,2})\b(?!\s*[-–]\s*\d)")
_NUM = re.compile(
    r"(?i)(?:№|\b(?:no\.? |no\.|núm\.|n[.º°]|n\.?[º°]|вып\.))\s*([1-9]\d{0,3}(?:\s*[-–/]\s*[1-9]\d{0,3})?)\b"
)
_INVALID = re.compile(r"[\x00\ufffd□☐{}]|</?(?:sup|sub)>|(?<!\*)\*\*\*")
_BAD_SOURCE = re.compile(
    r"(?i)^(?:in\b|dans\b|[№#]|т\.|с\.|pp?\.|vol\.|[nN][.º°]|et al\b|op\. cit|ibid\b)|"
    r"\b(?:dir|eds?|орг|org|orgs|éd)\.\s*\)|http|[<>;]|\. [–—] |\b(?:isbn|issn|doi|URL)\b"
)
_BAD_TITLE = re.compile(
    r"(?i)\s+(?:[vd]|vol|pp?)\.\s*[0-9]+\b|\b(?:in|dans|sous la dir\.?)\s*:|"
    r"\b(?:http|url|doi|isbn|issn|dissertação|monografia|tese de|ibid)\b|"
    r"^\W*(?:et al\b|и др\b|and |e |&|in\b|dans\b|ed\.)|<|>|//|"
    r"\. (?:In|Dans|Em)\s+[A-ZÀ-Ý]|[;]\s*[\w'-]+,\s+|[.;]\s*[–—]\s*|"
    r"^\w\.\s*[,;]|[.:]?\s+Tradução de\b|\b(?:Orgs?|Eds?)\.\)|\b\d+\s+p\.\s+[A-ZÀ-Ý]"
)


def _key(t):
    return "".join(c for c in unicodedata.normalize("NFKC", t or "").casefold() if c.isalnum())


def _clean(s):
    return " ".join(re.sub(r"</?(?:u|i|b|em|strong)>", "", s).replace("*", "").split()).strip(" .,\u00a0")


def _year(s):
    s = re.sub(rf"\b{_PAGES}\b", "", s)
    years = set(re.findall(rf"(?<!\d){_YEAR}(?!\d)", s))
    return years.pop() if len(years) == 1 else None


def _range(lo, hi):
    if (len(lo) <= len(hi) and int(lo) >= int(hi)) or (len(lo) > len(hi) and len(lo) > 4):
        return
    return f"{lo}-{hi}"


def _imprint(text):
    fields = {}
    for key, pat in (("volume", _VOL), ("issue", _NUM)):
        hits = pat.findall(text)
        if len(hits) == 1:
            fields[key] = re.sub(r"\s+", "", hits[0]).replace("–", "-")
    pages = _RANGE.findall(text)
    if len(pages) == 1 and (span := _range(*pages[0])):
        fields["pages"] = span
    return fields


def _title(s):
    s = _clean(s)
    return (
        9 <= len(s) <= 380
        and not _BAD_TITLE.search(s)
        and sum(c.isalpha() for c in s) >= 7
        and all(s.count(left) == s.count(right) for left, right in (("(", ")"), ("[", "]"), ("«", "»")))
    )


def _source(s):
    return (
        3 <= len(s) <= 135
        and sum(c.isalpha() for c in s) >= 3
        and not _BAD_SOURCE.search(s)
        and not re.search(r"(?i)\.(?:\s+\d{4}\b|\s+(?:vol|т|n|вып)\.)|\s№\s*\d|//", s)
        and s.count("(") == s.count(")")
        and s.count("«") == s.count("»")
        and s.count("[") == s.count("]")
    )


def _russian(s, row):
    if s.count("//") != 1 or not re.search(r"\s//\s", s):
        return
    left, right = s.split("//")
    dates = re.findall(rf"\(({_YEAR})[а-яa-z]?\)(?=\W)", left)
    if len(dates) > 1 or re.search(rf"\d\s*[.–-]\s*\d{{1,4}}\.\s+[^.\d]+.{{0,40}}\({_YEAR}", right):
        return
    right = right.replace("*", "").replace("‒", "–").replace("−", "–").strip(". –—-")
    # Interval and issue/volume labels delimit serials and exclude city/publisher tails.
    m = re.match(
        rf"^(.{{3,145}}?)\s*(?:[.,]\s+|\s+[–—-]\s+)(?:[–—-]\s*)?"
        rf"(?=(?:{_YEAR}[a-zа-я]?\b|[ТT]\.|Том |Vol\.|V\.|№|No[. ]|Вып\.|С\.|P\.))(.+)$",
        right,
        re.I,
    )
    if not m:
        return
    source, tail = _clean(m[1]), m[2]
    info = _imprint(tail)
    if (
        not info
        or not _source(source)
        or re.search(
            r"(?i)(?:сб\.|под ред|материал[ыа] |конфер|conference |proceedings of |сборник|: [Мм]\.|изд-во|\s/|\beds?\.\s|\. *(?:СПб|М|Мск)\.?:|\b\d{4}\b|collection \d|законодательства|\. [–—-]|\.\s+(?:Vol|No|[ТT])\.)",
            source,
        )
    ):
        return
    if not (
        "issue" in info or "volume" in info or "pages" in info and re.match(r"\d{4}\.\s+\d{1,3}\.", tail)
    ):
        return
    front = left.strip().replace("*", "")
    date = _year(tail)
    if dates and date and dates[0] != date:
        return
    if date:
        info["year"] = date
    elif re.search(rf"\({_YEAR}[a-zа-я]?\)", front) and (date := _year(front)):
        info["year"] = date
    elif not row.get("year"):
        return
    info["source"] = source
    from layoutx.ru.bibliography import _printed_fields

    values = {}
    _printed_fields(front + " // " + source, values)
    title = values.get("title")
    if (
        title
        and _title(title)
        and values.get("authors_raw")
        and not re.match(r"^(?:[A-ZА-ЯЁ]\.\s*){1,2}[\w,-]", title)
    ):
        info["title"] = title
        if (not row.get("authors_raw") or _key(title) in _key(row["authors_raw"])) and values.get("authors"):
            info.update(authors_raw=values["authors_raw"], authors=values["authors"])
    elif (
        "/" in front
        and (
            split := re.fullmatch(
                r"([^/]{10,260})\s*/\s*((?:[A-ZА-ЯЁ]\.\s*){1,3}[A-ZА-ЯЁ][\w-]{2,45})\s*\[(?:и др|et al)\.\]",
                front,
            )
        )
        and _title(split[1])
    ):
        info.update(title=_clean(split[1]), authors_raw=split[2], authors=[split[2]], et_al=True)
    return "double_slash_serial", info


def proposal(row, language):
    if not (
        row.get("page")
        and row.get("box")
        and row.get("raw")
        and not any(
            row.get(k) for k in ("manual", "source_review", "printed_structure", "editor", "notice_no")
        )
        and row.get("style") in ("numbered", "bracketed", "authoryear")
    ):
        return
    raw = row["raw"]
    if (
        not 40 <= len(raw) <= 850
        or _INVALID.search(raw)
        or re.search(r"[.!?)][ \t]*\n\s*(?:[A-ZÀ-Ý][\w-]+|\d+\.)", raw)
    ):
        return
    text = _ORDINAL.sub("", " ".join(raw.split()), count=1)
    text = _IMPRINT.split(text, maxsplit=1)[0].strip()
    if not text or len(text) < 35 or text.count("*") % 2 or re.search(r"\w{2}\s+//\s+.*\s+//\s+", text):
        return
    if len(re.findall(rf"\({_YEAR}[a-zа-я]?\)\s*[,.:]", text)) > 1:
        return
    if re.search(
        r"(?i)\b(?:working paper|discussion paper|preprint|texto para discuss[ãa]o|report №|"
        r"proceedings of|акт[ыа]\s+конференции|доклады конференции)\b",
        text,
    ):
        return
    if language == "ru":
        result = _russian(text, row)
    elif language in ("fr", "pt"):
        from layoutx.latin.journal_parts import latin

        result = latin(text, row, language)
    else:
        return
    if not result:
        return
    rule, fields = result
    changed = {}
    for k, v in fields.items():
        old = row.get(k)
        if not v or old == v:
            continue
        if isinstance(v, list) and isinstance(old, list) and list(map(_key, v)) == list(map(_key, old)):
            continue
        if isinstance(v, str) and isinstance(old, str) and _key(old) == _key(v):
            continue
        if k == "year" and old and str(old).startswith(v):
            continue
        if (
            k in ("volume", "issue", "pages")
            and old
            and (
                str(old).startswith(str(v)) or str(v).startswith(str(old)) and not re.search(r"[-/–]", str(v))
            )
        ):
            continue
        changed[k] = v
    if changed:
        return rule, changed


def apply(a, meta, language):
    """Use native page text as a second reading. Never edit order, links or the original text."""
    if "references" in a.flags and not a.evidence.get("glyph_recovery"):
        return
    linked = {
        r.get("index")
        for span in meta.get("citation_spans") or []
        for r in span.get("linked_refs") or []
        if isinstance(r, dict)
    }
    cache = {}
    changes = []
    for i, entry in enumerate(meta.get("references") or []):
        if not isinstance(entry, dict) or not (result := proposal(entry, language)):
            continue
        rule, fields = result
        p = entry["page"]
        first = getattr(a, "article_start", None) or getattr(a, "start", 1)
        if type(p) is not int or not first <= p <= min(a.count, getattr(a, "article_end", None) or a.count):
            continue
        raw = entry["raw"]
        if p not in cache:
            cache[p] = _key(" ".join(line[-1] for line in a.pages[p - 1]["lines"]))
        if cache[p].count(_key(re.sub(r"</?(?:u|i|b|em|strong)>", "", raw))) != 1:
            continue
        if i in linked and entry.get("year") and "year" in fields:
            fields.pop("year")
        if not fields:
            continue
        rule = language + "_" + rule
        proof = {
            "rule": rule,
            "page": p,
            "uid": entry.get("uid"),
            "box": entry["box"],
            "source": "pdf_complete_entry",
            "index": i,
            "raw_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            "before": {k: entry.get(k) for k in fields},
            "after": fields,
        }
        changes.append(proof)
        entry.update(fields)
        entry["printed_structure"] = {k: proof[k] for k in ("rule", "page", "uid", "source")}
        entry["printed_structure"].update(version="journal_parts_v1", fields=sorted(fields))
    if changes:
        a.evidence["reference_fields"] = {"rule": language + "_printed_journal_parts", "changes": changes}
        a.changes["reference_fields"] = language + "_printed_journal_parts"
