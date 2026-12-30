"""Replay narrowly scoped corrections checked against the same Russian PDF.

The enclosing review checks the document identity, PDF hash and page ranges.
A field is committed only after checking both its initial and final state.
Registry values are never inputs. Citation changes require exact old and new targets.
"""

from __future__ import annotations

import re
from copy import deepcopy

from .original_review import _digest, signature

REFERENCE_KEYS = ("raw", "authors_raw", "authors", "title", "source", "volume", "issue", "pages", "year")
RULE = "ru_checked_print"


def fingerprint(meta, field):
    """Include the structured reference columns even if the raw text did not change."""
    if field == "references":
        return _digest(
            [
                [row.get(k) for k in (*REFERENCE_KEYS, "doi", "num", "page")]
                for row in meta.get(field) or ()
                if isinstance(row, dict)
            ]
        )
    return signature(meta, field)


def _references(meta, case):
    rows = meta.get("references")
    changes = case.get("items")
    if not isinstance(rows, list) or not isinstance(changes, list) or not 0 < len(changes) <= len(rows):
        return None
    result = rows.copy()
    seen = set()
    for item in changes:
        if not isinstance(item, dict):
            return None
        i, old, new = item.get("index"), item.get("old"), item.get("new")
        if type(i) is not int or not 0 <= i < len(rows) or i in seen:
            return None
        seen.add(i)
        row = rows[i]
        if not (
            isinstance(row, dict)
            and isinstance(old, dict)
            and isinstance(new, dict)
            and old
            and old.keys() == new.keys()
            and new.keys() <= set(REFERENCE_KEYS)
        ):
            return None
        if row.get("source_review") or any(k not in row or row[k] != v for k, v in old.items()):
            return None
        for k, value in new.items():
            if k == "authors":
                if not isinstance(value, list) or not all(isinstance(a, str) and a.strip() for a in value):
                    return None
            elif value is not None and not (isinstance(value, str) and value.strip()):
                return None
        if "raw" in new:
            # Only restore line breaks in a printed address. Never rewrite wording.
            if not isinstance(old["raw"], str) or not isinstance(new["raw"], str):
                return None
            if re.sub(r"[\s-]", "", old["raw"]) != re.sub(r"[\s-]", "", new["raw"]):
                return None
        result[i] = {**row, **deepcopy(new)}
    return {"references": result}


def _citations(meta, case, rows):
    """Allow only an exact, individually checked reference target in an existing span."""
    spans = meta.get("citation_spans")
    checks = case.get("links")
    if not isinstance(spans, list) or not isinstance(checks, list) or not checks:
        return None
    result = deepcopy(spans)
    seen = set()
    for link in checks:
        if not isinstance(link, dict):
            return None
        i, j = link.get("span_idx"), link.get("link_idx")
        if type(i) is not int or type(j) is not int or not 0 <= i < len(spans) or (i, j) in seen:
            return None
        seen.add((i, j))
        span = result[i]
        if not isinstance(span, dict) or any(
            span.get(k) != link.get(k) for k in ("page", "citation_text", "sentence")
        ):
            return None
        refs = span.get("linked_refs")
        if not isinstance(refs, list) or not 0 <= j < len(refs) or refs[j] != link.get("old"):
            return None
        target = link.get("new")
        n = target.get("index") if isinstance(target, dict) else None
        if type(n) is not int or not 0 <= n < len(rows) or target in refs:
            return None
        expected = {"index": n, "uid": rows[n].get("uid"), "num": rows[n].get("num")}
        if target != expected:
            return None
        refs[j] = expected
    return result if _digest(result) == case.get("links_after") else None


def _affiliations(meta, case):
    # Omit only specifically checked job/degree text. Keep both the original
    # spelling and the link to the very same author.
    names, authors = meta.get("affiliations"), meta.get("authors")
    cuts = case.get("omit")
    if (
        not isinstance(names, list)
        or not isinstance(authors, list)
        or not isinstance(cuts, dict)
        or not cuts
    ):
        return None
    changes = {}
    for name, omissions in cuts.items():
        if not (
            isinstance(name, str)
            and name
            and names.count(name) == 1
            and isinstance(omissions, list)
            and omissions
        ):
            return None
        shorter = name
        for part in omissions:
            if not isinstance(part, str) or not part or shorter.count(part) != 1:
                return None
            shorter = shorter.replace(part, "", 1)
        if not shorter.strip() or shorter.strip() != shorter:
            return None
        changes[name] = shorter
    if not all(
        isinstance(a, dict) and isinstance(a.get("affiliation"), (str, type(None))) for a in authors
    ):
        return None
    if not set(changes) <= {a.get("affiliation") for a in authors} or not all(
        isinstance(v, str) for v in names
    ):
        return None
    return {
        "affiliations": [changes.get(v, v) for v in names],
        "authors": [
            {**a, "affiliation": changes[a["affiliation"]]} if a.get("affiliation") in changes else a
            for a in authors
        ],
    }


def _imprint(article, meta, field, case, pages):
    page, value, quote = case.get("page"), case.get("printed"), case.get("quote")
    if type(page) is not int or page not in pages or not isinstance(meta.get(field), dict):
        return None
    if not isinstance(quote, str) or not quote:
        return None
    if field == "issue":
        if type(value) is not int or not re.search(r"№\s*" + str(value) + r"(?!\d)", quote):
            return None
    elif not isinstance(value, str) or not value or value not in quote:
        return None
    found = [line for line in article.rows(page) if line.text == quote]
    if len(found) != 1:
        return None
    loc = article.location(found)
    return {
        field: {
            **meta[field],
            **loc,
            "value": value,
            "evidence": {**loc, "source": "pdf"},
            "confidence": {"level": "high", "source": RULE},
        }
    }


def restore(article, meta, audit, field, item, protected):
    guards = {
        "references": {"references", "citation_spans", "footnote_refs"},
        "affiliations": {"authors", "affiliations"},
        "issue": {"issue"},
        "journal_en": {"journal_en"},
    }
    cases = item.get("recheck")
    if field not in guards or not isinstance(cases, list) or not 1 <= len(cases) <= 2:
        return False
    active = fingerprint(meta, field)
    for case in cases:
        if not isinstance(case, dict) or case.get("output") not in (
            item["value"],
            item.get("checked_rendering"),
        ):
            continue
        links = field == "references" and "links" in case
        link_hash = _digest(meta.get("citation_spans")) if links else None
        if (
            active == case.get("after")
            and signature(meta, field) == case.get("output")
            and (not links or link_hash == case.get("links_after"))
        ):
            return True
        if (
            active != case.get("before")
            or guards[field].intersection(protected)
            or audit.get("source_review")
        ):
            continue
        if field == "references":
            result = _references(meta, case)
            if result and links:
                if link_hash != case.get("links_before"):
                    continue
                spans = _citations(meta, case, result["references"])
                if spans is None:
                    continue
                result["citation_spans"] = spans
        elif field == "affiliations":
            result = _affiliations(meta, case)
        else:
            result = _imprint(article, meta, field, case, item["pages"])
        if not result:
            continue
        trial = {**meta, **result}
        if fingerprint(trial, field) != case.get("after") or signature(trial, field) != case.get("output"):
            continue
        section = audit["ru_extraction"]
        evidence = section["evidence"]
        proof = {"rule": RULE, "pages": item["pages"]}
        if field in {"issue", "journal_en"}:
            loc = {k: result[field][k] for k in ("page", "box", "uid")}
            evidence[field] = {**loc, "rule": RULE, "quote": case["quote"], "page_end": loc["page"]}
        if field == "issue" and isinstance(case.get("conflict"), str) and case["conflict"]:
            for target in (meta["ru_extraction"], section):
                target["flags"]["imprint_issue"] = case["conflict"]
        if field == "references":
            proof["entries"] = [row["index"] for row in case["items"]]
            if links:
                section["changes"]["citation_spans"] = RULE
                evidence.setdefault("citation_spans", {})["print_check"] = {
                    "rule": RULE,
                    "spans": [row["span_idx"] for row in case["links"]],
                }
        evidence.setdefault(field, {})["print_check"] = proof
        section["changes"][field] = RULE
        meta.update(result)
        return True
    return False
