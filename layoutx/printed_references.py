"""Resolve field boundaries *inside* a printed citation after link construction.

The bibliography's original text, entry order, reference identifiers and all
link targets are invariants. Reject non-unique page anchors or partial entries.
This module never consults a registry or the comparison workbook.
"""

import hashlib
import re
import unicodedata

if __package__:
    from . import printed_bibliography
else:
    import printed_bibliography

VERSION = "printed_references_v1"
RULES = ("ref_numbered_journal", "ref_author_date", "ref_initials") + printed_bibliography.RULES
_PAGES = r"[A-Za-z]{0,4}\d{1,7}(?:[–−—-][A-Za-z]?\d{1,7})?"
_VAN = re.compile(
    r"(?P<num>[1-9]\d{0,2})\.\s+(?P<authors>[^.;:]{3,240}?)\.\s+"
    r"(?P<title>.{9,450}[.?!])\s+(?P<journal>[A-Z][A-Za-z&()\- ]{1,74})\s+"
    r"(?P<year>(?:19|20)\d\d);(?P<volume>\d{1,4})(?:\((?P<issue>\d{1,3})\))?:"
    r"(?P<pages>" + _PAGES + r")\.(?:\s*(?:PUBMED|CROSSREF)(?:\s*\|\s*(?:PUBMED|CROSSREF))?)?"
)
_APA = re.compile(
    r"(?P<authors>.{2,290}?)\s*\((?P<year>(?:19|20)\d\d)\)\.?\s*"
    r"(?P<title>.{9,425}[.?!])\s+(?P<journal>[A-Za-z가-힣][^\d.;:!?<>\[\],{}*]{1,95}),\s*"
    r"(?P<volume>\d{1,3})(?:\((?P<issue>\d{1,3})\))?,\s*"
    r"(?P<pages>\d{1,6}\s*[–−—-]\s*\d{1,6})\.?(?:\s*https?://(?:dx\.)?doi\.org/\S+)?"
)
_NAME = re.compile(r"(?:[^\W\d_][^\W\d_’'\-]*(?:[’'\-][^\W\d_]+)* ){1,4}[A-ZÀ-ÖØ-Þ]{1,4}(?: 2nd| 3rd| Jr| Sr)?")
_INITIAL = re.compile(r"(?:[A-Z]\.\s*){1,3}[A-Z][a-zA-Z'’\-]{1,26}")
_VOL = re.compile(r"\d{1,3}(?:\(\d{1,3}\))?")


def key(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text or "").casefold() if c.isalnum())


def _parts(m):
    title = m["title"].removesuffix(".")
    source = m["journal"].strip()
    if (
        not title
        or title.count("(") != title.count(")")
        or source.count("(") != source.count(")")
        or re.search(r"(?:https?://|[<>{}*]|\b(?:PUBMED|CROSSREF)\b|(?:19|20)\d\d;)", title)
        or len(key(title)) < 9
        or len(key(source)) < 2
        or len(source.split()) > 12
    ):
        return
    return {"title": title, "source": source, "volume": m["volume"], "issue": m["issue"], "pages": m["pages"]}


def numbered(row, text):
    """Vancouver: the year is after the journal, not the end of the author list."""
    if (
        row.get("style") != "numbered"
        or row.get("grammar") != "noquote"
        or not row.get("title")
        or row.get("source")
        or any(row.get(k) for k in ("volume", "issue", "pages"))
    ):
        return
    m = _VAN.fullmatch(text)
    if not m or m["year"] != row.get("year") or m["num"] != str(row.get("num")):
        return
    value = _parts(m)
    names = m["authors"].split(", ")
    # Both failure shapes leave a fragment of the citation in the author column.
    wrong_year_split = row["title"].startswith(";") and key(row.get("authors_raw")) == key(
        m["authors"] + m["title"] + m["journal"]
    )
    wrong_comma_split = (
        len(names) > 1
        and key(row.get("authors_raw")) == key(m["num"] + names[0])
        and key(row["title"]).startswith(key(names[1]))
    )
    if not (wrong_year_split or wrong_comma_split):
        return
    trunc = names[-1] == "et al"
    if trunc:
        names.pop()
    if not value or not names or not all(_NAME.fullmatch(n) for n in names):
        return
    if re.search(r"\.\s+[A-Z][a-z]", value["title"]):
        return
    value.update(authors=names, authors_raw=m["authors"] + ("." if trunc else ""), et_al=trunc)
    return value


def author_date(row, text):
    """Only split a title that demonstrably includes the complete journal name."""
    if (
        row.get("grammar") != "noquote"
        or not _VOL.fullmatch(row.get("source") or "")
        or not row.get("authors")
        or not row.get("authors_raw")
        or row.get("volume")
        or row.get("issue")
        or not row.get("pages")
    ):
        return
    match = _APA.fullmatch(text)
    if not match or match["year"] != row.get("year"):
        return
    if len(re.findall(r"\((?:19|20)\d\d\)", text)) != 1:
        return
    authors = re.sub(r"^(?:\[\d+\]|\d+[.)])\s*", "", match["authors"])
    if key(row["authors_raw"]) != key(authors):
        return
    value = _parts(match)
    if not value or key(row.get("title")) != key(match["title"] + match["journal"]):
        return
    vol = value["volume"] + ("(" + value["issue"] + ")" if value["issue"] else "")
    if vol != row["source"] or key(value["pages"]) != key(row["pages"]):
        return
    if re.search(r"(?i)\b(?:doi|retrieved|pp|vol|in)\b", value["source"].split()[0]):
        return
    # Preserve the existing normalized page range and every other correct field.
    value.pop("pages")
    return value


def initials(row, text):
    """IEEE-style full initials on the author side of an opening quote."""
    authors = row.get("authors") or []
    raw = row.get("authors_raw") or ""
    if (
        row.get("grammar") != "quoted"
        or not row.get("title")
        or not row.get("year")
        or not authors
        or not any(re.fullmatch("[A-Z]", n or "") for n in authors)
        or row.get("style") != "bracketed"
        or not raw
    ):
        return
    m = re.match(r'^\[(\d+)\]\s*([^"“”\[\]]{3,260}?),\s*["“]', text)
    if not m or m[1] != str(row.get("num")) or key(m[2]) != key(raw):
        return
    names = re.split(r",\s*(?:and\s+)?|\s+and\s+", m[2])
    if (
        not all(_INITIAL.fullmatch(s) for s in names)
        or len(names) >= len(authors)
        or key("".join(authors)) != key("".join(names))
    ):
        return
    return {"authors": names}


def proposals(row, disabled=()):
    if (
        not isinstance(row, dict)
        or not row.get("uid")
        or type(row.get("page")) is not int
        or row["page"] < 1
        or (row.get("confidence") or {}).get("source") != "layoutx_region"
        or row.get("source_review")
        or row.get("manual")
        or row.get("printed_structure")
    ):
        return
    text = " ".join((row.get("raw") or "").split())
    if not 40 <= len(text) <= 900:
        return
    for rule, fn in zip(RULES, (numbered, author_date, initials)):
        if change := fn(row, text):
            if rule in disabled:
                return
            return rule, {k: v for k, v in change.items() if row.get(k) != v}
    if proposed := printed_bibliography.proposal(row, text, disabled):
        rule, change = proposed
        return rule, {k: v for k, v in change.items() if row.get(k) != v}


def reconcile(meta, pages, reader, disabled=()):
    """Return a sparse, reversible audit with a stable index and raw digest per entry."""
    states = {r: "disabled" if r in disabled else "insufficient_evidence" for r in RULES}
    changes = []
    cache = {}
    printed = {}
    original = {}
    for i, row in enumerate(meta.get("references") or []):
        proposed = proposals(row, disabled)
        if not proposed:
            continue
        rule, fields = proposed
        pg = row["page"]
        if pg not in cache:
            original[pg] = pages[pg] if pg in pages else reader(pg)
            printed[pg] = " ".join(original[pg].split())
            cache[pg] = key(printed[pg])
        wrapped = None
        if "source" in fields and fields["source"] not in printed[pg]:
            if "ref_linebreak_imprint" not in disabled:
                wrapped = printed_bibliography.wrapped_imprint(fields["source"], original[pg])
        if (
            not fields
            or cache[pg].count(key(row["raw"])) != 1
            or ("source" in fields and fields["source"] not in printed[pg] and not wrapped)
        ):
            if states[rule] != "matched":
                states[rule] = "page_not_unique_or_incomplete"
            continue
        extension = rule in printed_bibliography.RULES or bool(wrapped)
        version = printed_bibliography.VERSION if extension else VERSION
        proof = {
            "rule": rule,
            "index": i,
            "page": pg,
            "uid": row["uid"],
            "raw_sha256": hashlib.sha256(row["raw"].encode("utf8")).hexdigest(),
            "before": {k: row.get(k) for k in fields},
            "after": fields,
        }
        if extension:
            proof.update(version=version, box=row.get("box"), source="pdfium_complete_entry")
        if wrapped:
            proof.update(anchor_rule="ref_linebreak_imprint", printed_lines=wrapped.splitlines())
            states["ref_linebreak_imprint"] = "matched"
        changes.append(proof)
        states[rule] = "matched"
        row.update(fields)
        row["printed_structure"] = {
            "version": version,
            "rule": rule,
            "page": pg,
            "fields": sorted(fields),
            "source": "pdfium_complete_entry",
            "uid": row["uid"],
        }
    return {"version": VERSION, "rules": states, "changes": changes}
