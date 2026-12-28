"""An unnumbered DOI printed in the first-page footer is not footnote 10."""

from __future__ import annotations

import re
from layoutx.ru.reference_overlap import _manual, _source


def apply(a, meta, language):
    if language != "pt" or getattr(a, "incomplete_source", False) or "doi_footer" in a.evidence:
        return
    rows = meta.get("footnote_refs") or []
    spans = meta.get("citation_spans") or []
    if (
        not spans
        or any(s.get("linked_notes") for s in spans)
        or any(_manual(n) or n.get("source_review") for n in rows)
    ):
        return
    candidates = []
    for i, row in enumerate(rows):
        if row.get("page") != 1 or str(row.get("num")) != "10":
            continue
        content = row.get("raw") or ""
        if not re.fullmatch(r"\d{4,8}/[A-Za-z0-9._/-]{7,100}", content):
            continue
        block = _source(a, 1, row.get("uid"))
        if not block or block.get("type") != "Page-footer":
            continue
        doi = "10." + content
        existing = meta.get("doi")
        if isinstance(existing, dict):
            existing = existing.get("value")
        if existing and str(existing).lower() != doi.lower():
            continue
        pattern = re.compile(r"(?:DOI\s*:?\s*)?" + re.escape(doi), re.I)
        if not pattern.fullmatch((block.get("main_text") or "").strip()):
            continue
        lines = [r for r in a.rows(1) if pattern.fullmatch(r.text.strip()) and r.y > 0.70 * a.pages[0]["h"]]
        if len(lines) != 1:
            continue
        channels = sorted(
            {
                r["ch"]
                for r in block.get("readings", [])
                if r.get("ch") and pattern.fullmatch((r.get("text") or "").strip())
            }
        )
        if len(channels) < 2:
            continue
        candidates.append(
            dict(a.location(lines), index=i, original=row, doi=doi, channels=channels, quote=lines[0].text)
        )
    if len(candidates) == 1:
        proof = candidates[0]
        k = proof["index"]
        meta["footnote_refs"] = rows[:k] + rows[k + 1 :]
        if not meta["footnote_refs"] and "footnote_refs" in a.evidence:
            proof["prior_evidence"] = a.evidence.pop("footnote_refs")
        rule = "pt_verified_doi_footer"
        a.changes["footnote_refs"] = rule
        a.evidence["doi_footer"] = dict(proof, rule=rule)
