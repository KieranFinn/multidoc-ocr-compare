"""Use a printed publication date only when a second date has a clear non-publication role."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date

from . import header_works, reference_overlap, work_dates


# Keep edition letters in the audit and compare them when checking compound citations.
_YEAR = r"(?:18|19|20)\d\d"
_STAMP = re.compile(rf"(?<!\d)({_YEAR})([a-zа-я]?)(?!\d)")
_ACCESS = re.compile(
    r"(?i)\b(?:дата (?:обращения|посещения)|accessed|access (?:on|date)|retrieved|"
    r"(?:último )?acesso(?: em| a)?|acessado em|(?:page )?consult[ée]e? le)\b"
)
_LINK = re.compile(
    r"(?i)^(?:(?:URL|DOI|режим доступа|dispon[ií]vel (?:em|on)|disponible (?:en ligne|à|sur))"
    r"[\s:.<–-]*)?(?P<url>(?:https?://|www\.|10\.\d{4,9}/).*)$"
)
# A URL may wrap across lines. Never admit trailing prose or a second DOI/URL.
_OTHER = re.compile(r"(?i)(?:https?://|\bwww\.|\b(?:doi|url)\s*:)")
_TAIL_DATE = re.compile(
    rf"(?i)^[\s:,.–-]*(?:(?:\d{{1,2}}\s*[./-]\s*\d{{1,2}}\s*[./-]\s*)|"
    rf"(?:(?:\d{{1,2}}(?:er|º|o)?[.\s]+)?(?:de )?[^\W\d_]{{3,10}}\.?\s+(?:de )?))"
    rf"(?P<year>{_YEAR})(?: г\.)?[\s.,;\]>)]*$"
)
_DOI = re.compile(r"(?i)^(?:https?://(?:dx\.)?doi\.org/)?10\.\d{4,9}/[-._;()/:\w]+$")
_PAREN = re.compile(rf"[\[(]({_YEAR}[a-zа-я]?)[\])]")
_HEADING = re.compile(r"^(?:\[\d{1,3}\]|\d{1,3}[.)])\s*")
_BAD = re.compile(
    r"(?i)(?:\b(?:issn|isbn|copyright|рецензия|обновлено|mise à jour|atualizad[ao])\b|[{}$]|\ufffd)"
)
_RANGE = re.compile(rf"(?:{_YEAR}\s*[-–—/]\s*\d{{2,4}}|\d{{2,4}}\s*[-–—/]\s*{_YEAR})")
_LOCATION_ID = re.compile(r"(?i)(?:№|\b(?:no|n[º°.]|[pсcтv]|pp|vol|volume|том|ст|вып|pág|ed)\.?)\s*$")
_AUTHOR = re.compile(r"^[A-ZÀ-ÞА-ЯЁØŁŽŞÇČİ]|\b(?:da|de|le|von|van|du|del)\b")
_LOWER = frozenset(
    "de da du do dos des del la les le lo von van den der et al y and of t eds ed jr e ред сост др и".split()
)
_MONTHS = {
    m: i
    for i, words in enumerate(
        (
            "января jan janeiro janvier january",
            "февраля fev fevereiro février february",
            "марта mar março mars march",
            "апреля abr abril avril april",
            "мая mai maio may",
            "июня jun junho juin june",
            "июля jul julho juillet july",
            "августа ago agosto août august",
            "сентября set setembro septembre september",
            "октября out outubro octobre october",
            "ноября nov novembro novembre november",
            "декабря dez dezembro décembre december",
        ),
        1,
    )
    for m in words.split()
}
_NUMERIC = re.compile(r"(?P<d>\d{1,2})\s*(?P<sep>[./])\s*(?P<m>\d{1,2})\s*(?P=sep)\s*$")
_NAMED = re.compile(r"(?i)(?P<d>\d{1,2})(?:er|º)?\s+(?:de )?(?P<m>[^\W\d_]+)\.?\s+(?:de )?$")
_JOURNAL = re.compile(r"(?i)^\s*;\s*\d{1,4}(?:\s*\([^)]{1,20}\))?\s*:\s*[a-z]?\d+(?:[-–—]\d+)?[.,]?$")
_IMPRINT = re.compile(
    r"(?i)^(?:[.,;:]\s*)?(?:(?:n[°ºo.]|[тч]|т\.|v\.|vol\.?|volume|issue|том|вып\.|№|no\.?|pp?\.|[сc]\.)"
    r"\s*\d+[\d \-–—/()]*[.,;:]?\s*){1,5}$"
)
_CONFLICT = re.compile(
    r"(?i)\b(?:закон|указ|постановление|приказ|распоряжение|проект|стандарт|гост|договор|"
    r"lei|decreto|portaria|resolu[çc]ão|décret|loi|convention|соглашение от|отч[её]т за|"
    r"утв|утвержд[ёе]н\w*|реестр контрактов|дата (?:выдачи|принятия)|presentation on|special message to)\b"
)


def _secondary(tail, old):
    """Validate the entire material following the bibliographic record."""
    found = list(_ACCESS.finditer(tail))
    if len(found) > 1:
        return
    if found:
        access = found[0]
        match = _TAIL_DATE.fullmatch(tail[access.end() :].strip())
        if not match or match["year"] != old:
            return
        link = tail[: access.start()].strip(" [<({.,;:])>")
        if not link:
            return "access", tail[access.start() :]
    else:
        link = tail.strip(" <>.,;")
    link = re.sub(r"(?i)^(?:doi\s*:\s*10\.\d{4,9}/\S+)\s+(?=режим доступа:)", "", link)
    link = re.sub(r"(?i)(https?://)\s+", r"\1", link)
    parts = _LINK.fullmatch(link)
    if not parts:
        return
    url = parts["url"]
    # Internal spaces are accepted only in an identifier, with a second full-page
    # verification below. A normal sentence cannot follow an identifier here.
    if _OTHER.search(re.sub(r"(?i)^(?:https?://)?(?:www\.)?", "", url)):
        return
    if re.search(r"[«»“”\"<>]|(?:^|\s)(?:\d{1,3}[.)]\s|[A-ZА-ЯЁÀ-Ý]{2,}[.,]\s)", url):
        return
    if re.search(r"\s[^\W\d_]{2,}\s+[^\W\d_]{2,}\b", url) or len(url.split()) > 6:
        return
    if re.search(rf"\s+(?:\(?{_YEAR}\)?[.,:]?\s|[^\W\d_]{{2,}}[.,]\s)", url):
        return
    if found:
        return "access", tail[access.start() :]
    if _DOI.fullmatch(url) and old in work_dates._DIGITS.findall(url):
        return "doi", url
    if re.fullmatch(r"(?i)https?://[^\s]+/[^\s]+", url) and old in work_dates._DIGITS.findall(url):
        return "url", url


def _byline(text):
    label = _HEADING.sub("", unicodedata.normalize("NFC", text.strip())).rstrip(" .,;")
    if len(label) < 2 or len(label) > 220:
        return False
    if re.search(r'[\d:!?/«»"“”]|[{}]|\.\s+[a-zа-я]{3,}\s+', label):
        return False
    words = re.findall(r"[^\W\d_]+", label)
    return bool(words and _AUTHOR.match(label) and all(s[0].isupper() or s in _LOWER for s in words))


def _calendar(prefix, year):
    for pattern in (_NUMERIC, _NAMED):
        if m := pattern.search(prefix):
            month = int(m["m"]) if pattern is _NUMERIC else _MONTHS.get(m["m"].lower(), 0)
            try:
                date(int(year), month, int(m["d"]))
            except ValueError:
                return
            if re.search(r"(?:[.,;:–—-]|\s//[^/]{3,45})\s*[(\[]?$", prefix[: m.start()]):
                return prefix[m.start() :] + year


def _primary(head, year, role):
    tokens = list(_STAMP.finditer(head))
    if not tokens or len({x[1] for x in tokens}) != 1 or _RANGE.search(head):
        return
    hit = tokens[0]
    value = hit[0]
    if hit[1] == year or (hit[1] > year and role == "access"):
        return
    prefix, suffix = head[: hit.start()], head[hit.end() :]
    if _LOCATION_ID.search(prefix) or re.match(r"[A-Za-zА-Яа-я]", suffix):
        return
    dates = list(_PAREN.finditer(head))
    if dates and len(dates) == 1 and dates[0].start() == hit.start() - 1:
        marker = dates[0]
        after = head[marker.end() :].lstrip(" .,:;–—-")
        if (
            len(after) < 12
            or not _byline(head[: marker.start()])
            or not re.match(r"""[A-ZА-ЯЁÀ-Þ«“"‘'0-9]""", after)
        ):
            return
        # An identical running year in a title or a news dateline may coexist
        # with a single edition label. A second distinct edition is ambiguous.
        if len(tokens) > 2:
            return
        if len(tokens) == 2:
            repeated = tokens[1]
            prior = head[: repeated.start()]
            if repeated[2] or re.search(r"[\[(]\s*$", prior):
                return
            if re.search(r"[.,]\s*$", prior) and not (
                _calendar(prior, repeated[1])
                or re.search(
                    r"(?i)\b(?:january|february|march|april|may|june|july|august|september|october|november|december)(?: \d{1,2})?,\s*$",
                    prior,
                )
            ):
                return
        if re.search(rf"\b[A-ZÀ-ÞА-ЯЁ]\.\s+{_YEAR}\b", after):
            return
        return value, "author_year", marker[0]
    if len(tokens) != 1 or dates or len(prefix) < 3 or _CONFLICT.search(head):
        return
    if (
        re.search(r"[,.]\s*$", prefix)
        and _byline(prefix)
        and len(suffix) > 15
        and re.match(r"""[.,:]\s+[A-ZА-ЯЁÀ-Þ«“"‘']""", suffix)
    ):
        return value, "byline_date", value
    if len(prefix) < 27 or hit[2]:
        return
    if not suffix.strip(" .)]") or re.fullmatch(r"\s*г\.?[.)]*", suffix, re.I):
        if stamp := _calendar(prefix, value):
            return value, "dateline", stamp
    if _JOURNAL.fullmatch(suffix) and re.search(r"[A-Za-zÀ-ÿ]\s+$", prefix):
        return value, "journal_volume_pages", value
    if re.search(r"(?<!\d)[.,;]\s+$", prefix) and _IMPRINT.fullmatch(suffix):
        return value, "journal_issue", value
    if suffix.strip(" .,;") or not re.search(r"(?<!\d)[,.]\s+$", prefix):
        return
    if re.search(
        r"(?i)(?:\b(?:v\.|vol\.|volume|n[.º°]|pp?\.|no\.?|[сc]\.|issue|вып\.)\s*\d|"
        r"№\s*\d|//\s*[^\d]{3,55}[.,]\s*$|\.\s+[A-ZÀ-ÞА-ЯЁ][\wÀ-ÿ.-]{1,18}(?: [A-ZÀ-ÞА-ЯЁ]\w+)?"
        r":\s+[^:,<>]{2,45},\s*$)",
        prefix,
    ):
        return value, "imprint", value


def _proposal(row):
    if (
        row.get("style") not in ("numbered", "bracketed", "authoryear")
        or not row.get("uid")
        or not row.get("box")
        or not row.get("page")
        or row.get("page_end", row["page"]) != row["page"]
        or row.get("source_review")
        or row.get("year_evidence")
        or reference_overlap._manual(row)
    ):
        return
    fields = row.get("printed_structure") or {}
    if fields and (fields.get("version") != "journal_parts_v1" or "year" in fields.get("fields", ())):
        return
    old = str(row.get("year") or "")
    raw = row.get("raw") or ""
    if (
        not re.fullmatch(_YEAR, old)
        or not 35 <= len(raw) <= 1050
        or _BAD.search(raw)
        or work_dates._BROKEN.search(raw)
    ):
        return
    unwrapped = re.sub(r"(?<=[a-zà-ÿа-яё])[-‐]\s+(?=[a-zà-ÿа-яё])", "", raw)
    head, tail = work_dates.parts(unwrapped)
    if not tail or old not in tail or old in head or len(head) < 27:
        return
    if not (role := _secondary(tail, old)):
        return
    if not (proposed := _primary(head, old, role[0])):
        return
    if role[0] != "access" and proposed[1] not in (
        "author_year",
        "byline_date",
        "journal_volume_pages",
        "journal_issue",
    ):
        return
    return (*proposed, *role)


def _key(text):
    # Some OCR engines render Cyrillic Р. 1553 as Latin P. 1553 or С. as C.
    # This equivalence is confined to page labels. Dates always match literally.
    return header_works._key(
        re.sub(r"\b[РрСс](?=\.\s*\d)", lambda x: "p" if x[0].lower() == "р" else "c", text or "")
    )


def _anchor(a, row, proposal):
    p = row["page"]
    start = getattr(a, "article_start", None) or getattr(a, "start", 1)
    stop = min(a.count, getattr(a, "article_end", None) or a.count)
    if type(p) is not int or not start <= p <= stop:
        return
    needle = _key(row["raw"])
    if len(needle) < 35:
        return
    rows = a.rows(p)
    keys = [_key(r.text) for r in rows]
    native = "".join(keys)
    if native.count(needle) != 1:
        return
    begin = native.index(needle)
    finish = begin + len(needle)
    ends = [0]
    for part in keys:
        ends.append(ends[-1] + len(part))
    if begin not in ends or finish not in ends:
        return
    first, last = ends.index(begin), ends.index(finish)
    selected = rows[first:last]
    if not selected or len(selected) > 110 or len({round(t.y) for t in selected}) > 16:
        return
    for before, after in zip(selected, selected[1:]):
        if not -3 <= after.y - before.y <= max(19, 1.95 * max(before.size, after.size)):
            return
        if re.match(r"^(?:\[\d{1,3}\]|\d{1,3}[.)])\s+[A-ZÀ-ÞА-ЯЁ]", after.text):
            return
    box = a.location(selected)
    if box["uid"] != row["uid"] or not _overlap(box["box"], row["box"]):
        return
    # Re-read the role of both dates from the original printed lines as well
    # as the OCR extraction. Hyphenation and line wrapping may differ.
    quote = " ".join(x.text for x in selected)
    pdf_result = _proposal(dict(row, raw=quote))
    if not pdf_result or (pdf_result[0], pdf_result[1], pdf_result[3]) != (
        proposal[0],
        proposal[1],
        proposal[3],
    ):
        return
    channels = set()
    for b in a.ocr(p).get("unified", ()):
        if b.get("uid") != row["uid"] or not _overlap(box["box"], b.get("box")):
            continue
        if b.get("type") in ("Page-header", "Page-footer", "Table", "Figure"):
            return
        for ch, parts in (b.get("members") or {}).items():
            text = " ".join(v.get("text") or "" for v in parts)
            if ch and _key(text).count(needle) == 1:
                channels.add(ch)
    if len(channels) < 2:
        return
    return dict(
        page=p,
        uid=row["uid"],
        box=box["box"],
        lines=[first + 1, last],
        quote=quote,
        channels=sorted(channels),
        source="pdf_and_ocr",
    )


def _overlap(a, b):
    if not a or not b or len(a) != 4 or len(b) != 4:
        return False
    return all(min(a[i + 2], b[i + 2]) - max(a[i], b[i]) >= 0.65 * max(1, a[i + 2] - a[i]) for i in (0, 1))


def _agrees(span, printed):
    if not span.get("year"):
        return True
    years = {x[0] for x in _STAMP.finditer(span.get("citation_text") or "")} or {str(span["year"])}
    return printed in years or printed[:4] in years


def apply(a, m, language):
    protected = set(getattr(a, "protected", None) or ())
    if (
        language not in {"ru", "pt", "fr"}
        or getattr(a, "incomplete_source", False)
        or protected & {"references", "citation_spans", "footnote_refs"}
        or "printed_dates" in a.evidence
    ):
        return
    refs = m.get("references") or ()
    spans = m.get("citation_spans") or ()
    if any(
        not isinstance(x, dict) or reference_overlap._manual(x)
        for group in (refs, spans, m.get("footnote_refs") or ())
        for x in group
    ):
        return
    changes = []
    rule = language + "_verified_printed_date"
    for i, r in enumerate(refs):
        proposal = _proposal(r)
        if not proposal:
            continue
        printed, basis, date_label, role, secondary = proposal
        linked = [s for s in spans if any(h.get("index") == i for h in s.get("linked_refs") or ())]
        if any(s.get("source_review") or not _agrees(s, printed) for s in linked):
            continue
        proof = _anchor(a, r, proposal)
        if not proof:
            continue
        year = printed[:4]
        changes.append(
            dict(
                proof,
                index=i,
                before=r["year"],
                after=year,
                printed=printed,
                basis=basis,
                date_label=date_label,
                secondary_role=role,
                secondary=secondary,
                raw_sha256=hashlib.sha256(r["raw"].encode("utf-8")).hexdigest(),
            )
        )
        r["year"] = year
        r["year_evidence"] = dict(printed=printed, rule=rule, page=r["page"])
    if changes:
        a.evidence["printed_dates"] = dict(rule=rule, changes=changes)
        a.changes["printed_dates"] = rule
