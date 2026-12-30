"""Reconcile printed works, notes and their citations as one group for all three languages."""

from __future__ import annotations

import re

from . import (
    bibseries,
    joined_works,
    note_math,
    note_roles,
    note_rows,
    ref_parts,
    reference_overlap,
    work_dates,
)

_LISTS = frozenset(("references", "citation_spans", "footnote_refs"))
_BAD = re.compile(r"[\x00\ufffd□☐]")


def _review(a, meta, language, protected):
    """Unresolved glyphs belong in the review queue, even in a newly rebuilt list."""
    proof = []
    for section, key, label in (
        ("references", "references", "参考文献"),
        ("footnote_refs", "citations_or_footnotes", "脚注"),
        ("citation_spans", "citations_or_footnotes", "引文"),
    ):
        if section in protected:
            continue
        found = []
        for j, row in enumerate(meta.get(section) or []):
            if not isinstance(row, dict):
                continue
            value = row.get("citation_text") if section == "citation_spans" else row.get("raw")
            if not value or not (hit := _BAD.search(value)) or reference_overlap._manual(row):
                continue
            found.append(
                dict(
                    section=section,
                    index=j,
                    page=row.get("page"),
                    uid=row.get("uid"),
                    num=row.get("num"),
                    fragment=value[max(0, hit.start() - 29) : hit.end() + 29],
                )
            )
        if not found:
            continue
        proof += found
        pages = "、".join(map(str, sorted({v["page"] for v in found if v["page"]})))
        if key not in a.flags:
            a.flags[key] = f"第 {pages} 页{label}含未辨明字符，原样留存，待核原页。"
    if proof:
        a.evidence["unresolved_glyphs"] = {"rule": language + "_unresolved_glyphs", "items": proof}


def apply(a, meta, language, *, protected=()):
    """Never renumber a graph with a protected member or an invalid existing link."""
    protected = set(protected)
    before = {k: a.changes.get(k) for k in _LISTS}
    if getattr(a, "incomplete_source", False):
        return set()
    spans = meta.get("citation_spans") or []
    refs = meta.get("references") or []
    notes = meta.get("footnote_refs") or []
    if any(not isinstance(r, dict) for rows in (spans, refs, notes) for r in rows):
        return set()
    editable = not (_LISTS & protected) and not any(
        reference_overlap._manual(r) for entries in (refs, notes, spans) for r in entries
    )
    if editable and reference_overlap._valid(spans, refs) and not any(s.get("linked_notes") for s in spans):
        if language == "fr" and "pages" not in protected:
            from layoutx.latin import french_boundaries

            french_boundaries.apply(a, meta, language)
        reference_overlap.apply(a, meta, language)
        if language == "fr":
            from layoutx.latin import french_work_blocks

            french_work_blocks.apply(a, meta, language)
        joined_works.apply(a, meta, language)
        bibseries.apply(a, meta, language)
        from . import header_works, reference_copies, note_edges

        header_works.apply(a, meta, language)
        reference_copies.apply(a, meta, language)
        if language == "ru":
            from . import foresight_sections

            foresight_sections.apply(a, meta, language)
        note_rows.apply(a, meta, language)
        if language == "fr":
            from layoutx.latin import scanned_numbering

            scanned_numbering.apply(a, meta, language)
        note_edges.apply(a, meta, language)
        if language == "fr":
            from layoutx.latin import image_calls

            image_calls.apply(a, meta, language)
        note_math.apply(a, meta, language)
        note_roles.apply(a, meta, language)
        if language == "fr":
            from layoutx.latin import french_endnotes

            french_endnotes.apply(a, meta, language)
        from . import endnote_groups, note_credits

        endnote_groups.apply(a, meta, language)
        note_credits.apply(a, meta, language, protected=protected)
        if language == "fr":
            from layoutx.latin import field_evidence, missing_works, primary_sources, signature_scope

            primary_sources.apply(a, meta, language)
            missing_works.apply(a, meta, language)
            field_evidence.apply(a, meta, language, protected=protected)
            signature_scope.apply(a, meta, language, protected=protected)
        elif language == "pt":
            from layoutx.latin import pt_doi_footer, pt_more_links

            pt_more_links.apply(a, meta, language)
            pt_doi_footer.apply(a, meta, language)
        from . import printed_sources

        printed_sources.apply(a, meta, language, protected=protected)
    if editable:
        from . import bibliography_mentions, printed_dates

        bibliography_mentions.apply(a, meta, language)
        ref_parts.apply(a, meta, language)
        work_dates.apply(a, meta, language)
        printed_dates.apply(a, meta, language)
        if language == "ru":
            from . import printed_refcheck

            printed_refcheck.apply(a, meta, language)
        _review(a, meta, language, protected)
    return {k for k in _LISTS if a.changes.get(k) != before[k]}
