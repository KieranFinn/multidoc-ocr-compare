"""Resolve bibliography fields using a bounded, complete imprint.

Only proposals are made here. The caller owns the single-page evidence test,
review and duplicate protections, audit, and the immutable reference graph.
"""

import re
import unicodedata

VERSION = "printed_bibliography_v1"
RULES = (
    "ref_marked_serial",
    "ref_quoted_serial",
    "ref_comma_title",
    "ref_serial_subtitle",
    "ref_degree_note",
    "ref_numbered_imprint",
    "ref_book_imprint",
    "ref_angle_journal",
    "ref_located_serial",
    "ref_degree_bracket",
    "ref_linebreak_imprint",
)

_DATE = re.compile(r"\(((?:19|20)\d{2})[a-z]?\)")
_RANGE = r"(?P<pages>\d{1,6}\s*[-–—−~]\s*\d{1,6})"
_FOLIOS = re.compile(
    r"(?P<volume>[1-9]\d{0,2})\s*(?:\(\s*(?P<issue>[1-9]\d{0,2})\s*\))?\s*[,：:]\s*" + _RANGE + r"\.?"
)
_LOCATOR = re.compile(r"\s*https?://(?:dx\.)?doi\.org/10\.\d{4,9}/\S+$", re.I)
_BAD = re.compile(
    r"[<>{}\x00-\x08\ufffd\ue000-\uf8ff]|\b(?:https?://|www\.|doi:|PUBMED|CROSSREF)\b|\d+\s*[-–]\s*\d+\.\s+\w+,\s*[A-Z]\."
)
_SERIAL = re.compile(
    r"(?P<title>.{8,480}[.?!])\s+(?P<source>[^\d.,;?!*「」『』]{2,100})\s*,\s*(?P<end>\d.*)"
)
_DEGREE = re.compile(
    r"(?P<title>.{9,350}?)\.\s+"
    r"(?P<source>(?:미(?:간행|발행|출판)\s*)?"
    r"(?:[가-힣· ]{2,32}대학(?:교|원)(?:\s*[가-힣· ]{1,24}대학원)?\s*[,\.]?\s*"
    r"(?:석|박)사\s*(?:학위\s*)?논문|"
    r"(?:석|박)사\s*(?:학위\s*)?논문\s*[,\.]?\s*[가-힣· ]{2,32}대학(?:교|원)(?:\s*[가-힣· ]{0,24}대학원)?))\.?"
)
_NUMERIC = re.compile(
    r"(?P<number>[1-9]\d{0,2})\.\s+(?P<authors>[^.;:]{3,230})\.\s+"
    r"(?P<title>.{9,440}[.?!])\s+(?P<source>[A-Z][A-Za-z&()\- ]{1,75})\s+"
    r"(?P<year>(?:19|20)\d{2});(?P<volume>\d{1,4})(?:\((?P<issue>\d{1,3})\))?:"
    r"\s*(?P<pages>[A-Za-z]?\d{1,7}(?:\s*[-–−—]\s*[A-Za-z]?\d{1,7})?)\."
    r"(?:\s*(?:\|\s*)?(?:\*\*)?(?:PUBMED|CROSSREF)(?:\s*\|\s*(?:PUBMED|CROSSREF))?(?:\*\*)?)?"
)
_SURNAME = re.compile(r"(?:[^\W\d_][^\W\d_’'\-]*(?:[’'\-][^\W\d_]+)* ){1,4}[A-ZÀ-ÖØ-Þ]{1,4}(?: 2nd| 3rd| Jr| Sr)?")


def key(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text or "").casefold() if c.isalnum())


def _balanced(text):
    return all(text.count(a) == text.count(b) for a, b in ("()", "[]", "“”", "「」", "『』"))


def _fields(row, title, source, tail):
    """All printed numeric parts must agree with every existing populated part."""
    title = title.strip().removesuffix(".")
    source = source.strip()
    volume, issue = tail["volume"], tail["issue"]
    if (
        len(key(title)) < 9
        or len(key(source)) < 2
        or not _balanced(title)
        or not _balanced(source)
        or re.search(r"(?:[*]|^in\b|\bet al\.|(?:19|20)\d\d;)", title, re.I)
        or re.search(r"(?:\*|[{};?!]|^(?:pp|in|eds|retrieved|vol)\.?(?:\s|$))", source, re.I)
        or len(source.split()) > 15
        or (row.get("volume") and row["volume"] != volume)
        or (row.get("issue") and row["issue"] != issue)
        or (row.get("pages") and key(row["pages"]) != key(tail["pages"]))
    ):
        return
    fields = {"title": title, "source": source, "volume": volume, "issue": issue}
    if not row.get("pages"):
        fields["pages"] = tail["pages"]
    return fields


def _marked(row, body):
    # Only a single pair of emphasis markers followed by a journal locator.
    if row.get("grammar") != "italic" or body.count("*") != 2:
        return
    prefix, span, remainder = body.split("*")
    prefix = prefix.strip()
    span = span.strip()
    if (
        not prefix.endswith((".", ",", "?", "!"))
        or key(span) != key(row.get("title"))
        or (row.get("source") and not key(row["source"]).startswith(key(prefix + span)))
    ):
        return
    embedded = re.fullmatch(r"(.+?),\s*(\d{1,3}(?:\(\d{1,3}\))?)", span)
    if embedded:
        span, remainder = embedded[1], embedded[2] + remainder
    if not re.fullmatch(r"[^\d,]{2,110}", span):
        return
    tail = _FOLIOS.fullmatch(remainder.lstrip(" ,"))
    if not tail:
        return
    return _fields(row, prefix.removesuffix(","), span, tail)


def _quoted(row, body):
    # A bracketed journal is distinct from a quoted article or book title.
    if row.get("grammar") not in ("quoted", "ambiguous_quote"):
        return
    match = re.fullmatch(r"([^「」『』]{9,425}[.?!])\s+[「『]([^「」『』]{2,85})[」』]\s*,?\s*(\d.*)", body)
    if not match or not _balanced(body) or not key(row.get("title")):
        return
    title = key(match[1])
    if key(row["title"]) not in title or not (
        key(row.get("source")).startswith(title) or key(row.get("source")) == key(match[3])
    ):
        return
    tail = _FOLIOS.fullmatch(match[3])
    if tail:
        return _fields(row, match[1], match[2], tail)


def _serial(row, body):
    if row.get("grammar") != "noquote" or not row.get("title") or not row.get("source"):
        return
    match = _SERIAL.fullmatch(body)
    if not match or not (tail := _FOLIOS.fullmatch(match["end"])):
        return
    title, source = match["title"], match["source"]
    old_title, old_source = key(row["title"]), key(row["source"])
    if not old_title or not old_source:
        return
    # A comma may instead separate a correct title from a multi-part
    # journal name. Do not turn the earlier dotted segments into a subtitle.
    if (
        "," in title
        and not re.search(r"[.?!]\s", title.partition(",")[2])
        and old_title == key(title.split(",")[0])
        and key(title + source).startswith(old_title + old_source)
    ):
        rule = "ref_comma_title"
    elif (
        ":" in source
        and key(title + source) == old_title
        and old_source == key(tail["volume"] + (tail["issue"] or ""))
        and re.fullmatch(r"[가-힣a-zA-Z· ]{2,65}\s*:\s*[가-힣a-zA-Z· ]{2,30}", source)
    ):
        rule = "ref_serial_subtitle"
    else:
        return
    return rule, _fields(row, title, source, tail)


def _degree(row, body):
    if row.get("grammar") != "noquote" or any(row.get(k) for k in ("volume", "issue", "pages", "doi")):
        return
    match = _DEGREE.fullmatch(body)
    if not match or not _balanced(body) or "*" in body or not row.get("title"):
        return
    old = key(row["title"])
    if not old.startswith(key(match["title"])) or old == key(match["title"]):
        return
    if row.get("source") and key(row["source"]) not in key(match["source"]):
        return
    return {"title": match["title"], "source": match["source"]}


def _numbered(row, text):
    """The existing parse must itself demonstrate a year/author boundary error."""
    if row.get("style") != "numbered" or row.get("grammar") not in ("noquote", "italic"):
        return
    m = _NUMERIC.fullmatch(text)
    if not m or str(row.get("num")) != m["number"] or row.get("year") != m["year"]:
        return
    if key(row.get("source")) and key(row.get("title")) not in ("pubmed", "crossref", "pubmedcrossref"):
        return
    if re.search(r"\.\s+[A-Z][a-z]", m["title"]) and len(m["title"].split(". ")) != 2:
        return
    old = key(row.get("authors_raw"))
    complete = key(m["authors"] + m["title"] + m["source"])
    split_name = (
        len(names := m["authors"].split(", ")) >= 2
        and old == key(m["number"] + names[0])
        and key(row.get("title")).startswith(key(names[1]))
    )
    if old not in (complete, m["number"] + complete) and not split_name:
        return
    if row.get("title") and not split_name and not (
        row["title"].startswith((";", ":")) or key(row["title"]) in ("pubmed", "crossref", "pubmedcrossref")
    ):
        return
    truncated = names[-1] == "et al"
    if truncated:
        names.pop()
    if not names or not all(_SURNAME.fullmatch(n) for n in names):
        return
    title = re.sub(r"(?<=\s)\*([A-Za-z][a-zA-Z0-9-]{1,18})\*(?=[,.\s])", r"\1", m["title"])
    fields = _fields(row, title, m["source"], m)
    if fields:
        fields.update(authors=names, authors_raw=m["authors"] + ("." if truncated else ""), et_al=truncated)
        return fields


_ANGLE = re.compile(
    r"(?P<title>[^<>〈〉*]{8,300}[.?!])\s+[<〈](?P<source>[^<>〈〉*]{2,80})[>〉]\s*[,\.]?\s*"
    r"(?:제\s*)?(?P<volume>[1-9]\d{0,2})\s*권\s*(?:(?:제\s*)?(?P<issue>[1-9]\d{0,2})\s*호)?"
    r"\s*[,.]?\s*" + _RANGE + r"\.?"
)
_BOOK = re.compile(
    r"(?P<title>[^<>〈〉*]{4,270}|<[^<>*]{3,240}>|〈[^〈〉*]{3,240}〉)\.\s+"
    r"(?P<source>[가-힣]{2,7}\s*:\s*[가-힣a-zA-Z· ]{2,30})\.?"
)
_BRACKET = re.compile(
    r"(?P<title>[^*\[\]]{8,330}?)\.?\s*\[(?P<source>(?:석|박)사\s*학위\s*논문\s*,\s*"
    r"[가-힣 ]{2,36}대학(?:교|원)(?:\s*[가-힣 ]{0,18}대학원)?)\]\.?"
)


def _angle(row, body):
    match = _ANGLE.fullmatch(body)
    if not match or not _balanced(body) or body.count("<") != body.count(">"):
        return
    if not key(row.get("title")).startswith(key(match["title"] + match["source"])):
        return
    if row.get("source") and not key(row["source"]).isnumeric():
        return
    return _fields(row, match["title"], match["source"], match)


def _book(row, body):
    if row.get("source") or any(row.get(k) for k in ("pages", "issue", "volume", "doi")):
        return
    match = _BOOK.fullmatch(body)
    if not match or not _balanced(body) or key(row.get("title")) != key(body):
        return
    title = match["title"]
    if title[0] in "<〈":
        title = title[1:-1]
    elif not re.search(r"(?:출판사|출판부|학회|연구원|출판|서원|서적|문고|문사|출판문화원|연구소|북스|사)$", match["source"]):
        return
    if re.search(r"논문|http|[<〉>〈*]|\.\s+", title):
        return
    return {"title": title, "source": match["source"]}


def _degree_bracket(row, body):
    if any(row.get(k) for k in ("pages", "issue", "volume")):
        return
    m = _BRACKET.fullmatch(body)
    if m and _balanced(body) and key(row.get("title")) and key(row.get("title")) != key(m["title"]):
        if key(body).startswith(key(row["title"]) + key(row.get("source"))):
            return {"title": m["title"], "source": m["source"]}


def _located(row, body):
    m = _SERIAL.fullmatch(body)
    if not m or not (tail := _FOLIOS.fullmatch(m["end"])):
        return
    if (
        key(row.get("title")) == key(m["title"] + m["source"])
        and key(row.get("source")) == key(tail["volume"] + (tail["issue"] or ""))
        and row.get("pages")
        and ":" not in m["source"]
        and not re.search(r"[<>〈〉「」『』]", body)
    ):
        return _fields(row, m["title"], m["source"], tail)


def wrapped_imprint(value, text):
    """Require exact reproduction after joining one bare, internal Hangul newline."""
    if not value or not re.search(r"[가-힣]", value):
        return
    hits = []
    for offset in range(1, len(value)):
        if not re.fullmatch("[가-힣]{2}", value[offset - 1 : offset + 1]):
            continue
        broken = value[:offset] + "\n" + value[offset:]
        if text.count(broken) == 1:
            hits.append(broken)
    return hits[0] if len(hits) == 1 else None


def proposal(row, text, disabled):
    if row.get("reviewed") or row.get("manual_review") or re.search(r"[\ufffd\ue000-\uf8ff]", text):
        return
    if "ref_numbered_imprint" not in disabled and (fields := _numbered(row, text)):
        return "ref_numbered_imprint", fields
    dates = list(_DATE.finditer(text))
    if len(dates) != 1 or not row.get("authors") or not row.get("authors_raw"):
        return
    stamp = dates[0]
    lead = re.sub(r"^(?:\[\d+\]|\d+[.)])\s*", "", text[: stamp.start()])
    if stamp[1] != row.get("year") or key(lead) != key(row["authors_raw"]) or re.search(r"[\d*<>]", lead):
        return
    # A page range or a closed degree note may be followed by a complete
    # external locator. It stays verbatim in raw and cannot supply any field.
    suffix = text[stamp.end() :].strip().lstrip("., ")
    body = re.sub(r"(?<=[.\d\]])\s*https?://\s*[A-Za-z0-9.-]+\.[A-Za-z]{2,}/\S+$", "", suffix)
    body = _LOCATOR.sub("", body).rstrip()
    if row.get("grammar") == "noquote" and not re.search(r"</?su[bp]>|\bhttps?://|\ufffd|\bdoi:", body, re.I):
        for rule, parse in (
            ("ref_angle_journal", _angle),
            ("ref_book_imprint", _book),
            ("ref_degree_bracket", _degree_bracket),
        ):
            if rule not in disabled and (fields := parse(row, body)):
                return rule, fields
        if body != suffix or "~" in body:
            if "ref_located_serial" not in disabled and (fields := _located(row, body)):
                return "ref_located_serial", fields
    if not body or _BAD.search(body) or body.count("(") != body.count(")"):
        return
    for rule, parse in (("ref_marked_serial", _marked), ("ref_quoted_serial", _quoted), ("ref_degree_note", _degree)):
        if rule not in disabled and (fields := parse(row, body)):
            return rule, fields
    parsed = _serial(row, body)
    if parsed and parsed[0] not in disabled and parsed[1]:
        return parsed
