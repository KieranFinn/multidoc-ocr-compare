"""Shared status for published Russian articles, the QC table and the viewer."""

from __future__ import annotations

import re


VERSION = 1
CITATIONS = "citations_or_footnotes"


def record(meta):
    detail = meta.get("ru_extraction")
    if (
        isinstance(detail, dict)
        and detail.get("version") == VERSION
        and meta.get("doc")
        and detail.get("doc") == meta["doc"]
        and detail.get("profile")
        and re.fullmatch(r"[a-f0-9]{64}", str(detail.get("sha256")))
        and type(detail.get("page_count")) is int
        and detail["page_count"] > 0
    ):
        return detail
    return {}


def _content(value):
    if isinstance(value, dict):
        value = value.get("value")
    if isinstance(value, str):
        return bool(value.strip())
    return bool(value)


def present(meta, field):
    """Require the target field itself, never an unrelated NER record or raw line."""
    if field == CITATIONS:
        return any(present(meta, k) for k in ("citation_spans", "footnote_refs"))
    value = meta.get(field)
    if field in ("authors", "affiliations", "references", "citation_spans", "footnote_refs", "keywords"):
        if not isinstance(value, list):
            return False
        attribute = {
            "authors": "name",
            "citation_spans": "sentence",
            "references": "raw",
            "footnote_refs": "raw",
        }.get(field)
        return any(
            _content(v.get(attribute))
            if attribute and isinstance(v, dict)
            else isinstance(v, str) and v.strip()
            for v in value
        )
    return _content(value)


def status(meta, required):
    """Return per-field statuses and checked notes. Never exempt unresolved evidence."""
    detail = record(meta)
    flags = detail.get("flags") if isinstance(detail.get("flags"), dict) else {}
    reasons = detail.get("absent") if isinstance(detail.get("absent"), dict) else {}
    states = {}
    notes = {}
    for field, label in required:
        value = meta.get(field)
        if isinstance(value, dict):
            value = value.get("value")
        wrong_language = (
            field in ("keywords", "abstract")
            and value
            and not re.search("[А-ЯЁа-яё]", str(value))
            and (field == "abstract" or not str(value).isupper() or value == meta.get("keywords_en"))
        )
        if field in flags or wrong_language:
            states[field] = "review"
        elif present(meta, field):
            states[field] = "extracted"
        elif meta.get(field) and field != CITATIONS and not isinstance(meta[field], dict):
            states[field] = "review"
        else:
            note = reasons.get(field)
            if (
                isinstance(note, dict)
                and str(note.get("rule", "")).startswith("ru_")
                and isinstance(note.get("reason"), str)
                and note["reason"].strip()
                and isinstance(note.get("pages"), list)
                and note["pages"]
                and all(type(p) is int and 1 <= p <= detail["page_count"] for p in note["pages"])
            ):
                states[field] = "not_printed"
                notes[label] = note["reason"]
            else:
                states[field] = "missing"
    return states, notes
