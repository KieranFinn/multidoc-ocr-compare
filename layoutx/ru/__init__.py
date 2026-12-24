"""Russian journal profiles. Routing and extraction use only the local PDF and OCR."""

from __future__ import annotations

from pathlib import Path
import json

from .source import Article, read_pdf
from .status import VERSION


def extract(article, meta, audit, *, protected=()):
    """Apply one recognized publication profile. Unknown publications are untouched."""
    from . import affiliations, bibliography, headings, imprint, people, summaries, terms

    protected_fields = {k: meta[k] for k in protected if k in meta}
    if not imprint.apply(article, meta):
        return False
    for parser in (headings, people, affiliations, terms, summaries, bibliography):
        parser.apply(article, meta)

    for field, value in protected_fields.items():
        meta[field] = value
        article.absences.pop(field, None)
        article.changes.pop(field, None)
        article.evidence.pop(field, None)
        article.flags.pop(field, None)

    detail = {
        "version": VERSION,
        "doc": meta["doc"],
        "profile": article.profile,
        "sha256": article.sha256,
        "page_count": article.count,
        "first_page": article.start,
        "absent": article.absences,
        "flags": article.flags,
    }
    meta["ru_extraction"] = detail
    audit["ru_extraction"] = {
        **detail,
        "changes": article.changes,
        "evidence": article.evidence,
        "protected": sorted(protected_fields),
    }
    return True


def enrich(meta, audit, source_dir, source_pdf, *, protected=()):
    first = Path(source_dir) / "unified" / "page_0.json"
    if not first.is_file() or not Path(source_pdf).is_file():
        return False
    from metapy import langid

    if langid.classify_page(json.loads(first.read_text(encoding="utf-8-sig"))) != "ru":
        return False
    try:
        data = read_pdf(source_pdf)
    except (OSError, ValueError, RuntimeError) as exc:
        # Keep the OCR candidate without granting any printed-absence exemptions.
        audit["ru_source_error"] = str(exc)
        return False
    if not data["pages"] or not data["pages"][0]["lines"]:
        return False
    return extract(Article(data, source_dir), meta, audit, protected=protected)
