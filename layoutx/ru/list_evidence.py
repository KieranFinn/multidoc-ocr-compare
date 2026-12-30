"""Keep the workbench audit and its page counts in step with recovered entries."""

from __future__ import annotations

from collections import Counter


def synchronize_lists(meta, audit, changes, history):
    """Retain original channel verdicts without confusing them with new printed evidence."""
    for key, diagnostics in (
        ("references", ("ref_validation", "ref_coverage_guard", "ref_yield_guard", "reference_roles")),
        ("footnote_refs", ("footnote_dups",)),
    ):
        if key not in changes:
            continue
        old = {(v.get("uid"), str(v.get("num"))): v for v in audit.get(key) or [] if v.get("uid")}
        for name in (key, *diagnostics):
            if name in audit:
                history.setdefault(name, audit.pop(name))
        current = meta.get(key) or []
        audit[key] = []
        for item in current:
            match = old.get((item.get("uid"), str(item.get("num"))))
            source = (
                (item.get("confidence") or {}).get("source")
                if isinstance(item.get("confidence"), dict)
                else ""
            )
            if (
                match
                and match.get("page") == item.get("page")
                and not str(source).startswith(("fr_", "pt_", "ru_"))
            ):
                audit[key].append(match)
            else:
                audit[key].append(
                    {
                        "num": item.get("num"),
                        "page": item.get("page"),
                        "uid": item.get("uid"),
                        "basis": source or changes[key],
                    }
                )
        if key == "references":
            numbers = [str(x.get("num")) for x in current]
            summary = {"entry_count": len(current)}
            if (
                numbers
                and all(n.isdigit() for n in numbers)
                and all(r.get("style") != "footnote" for r in current)
            ):
                summary["num_sequence"] = {
                    "ok": [int(n) for n in numbers] == list(range(1, len(numbers) + 1))
                }
            audit["ref_validation"] = summary
        else:
            report = meta.get("footnote_ref_validation") or {}
            meta["footnote_ref_validation"] = report
            pages = Counter(str(n["page"]) for n in current)
            history.setdefault("footnote_ref_validation", report.copy())
            report.update(
                entry_count=len(current),
                per_page=dict(pages),
                candidate_blocks=max(report.get("candidate_blocks") or 0, len(current)),
                region_excluded_ref_pages=[
                    p for p in report.get("region_excluded_ref_pages", []) if str(p) not in pages
                ],
            )
            if changes[key] in {"pt_verified_notes", "pt_verified_column_notes"}:
                report["dup_alarm"] = []
            else:
                report.setdefault("dup_alarm", [])
    if "citation_spans" in changes:
        if "cspan" in audit:
            history.setdefault("cspan", audit.pop("cspan"))
        spans = meta.get("citation_spans") or []
        audit["cspan"] = {
            "entry_count": len(spans),
            "kind_dist": dict(Counter(str(s.get("kind", "")) for s in spans)),
            "conf_dist": dict(Counter(str(s.get("confidence", "")) for s in spans)),
            "linked_count": sum(bool(s.get("linked_refs")) for s in spans),
        }
        if any(s.get("linked_notes") for s in spans):
            audit["cspan"]["linked_note_count"] = sum(bool(s.get("linked_notes")) for s in spans)


def synchronize_supplements(meta, audit, changes, revised=()):
    """Include printed Russian citations, even when the initial OCR list was empty."""
    rules = {
        "ru_printed_teaching_resources",
        "ru_printed_note_work",
        "ru_printed_sidenote",
        "ru_printed_citation",
        "ru_relink_printed_references",
        "ru_bibliography_footer",
        "ru_hanging_repetition",
        "ru_world_reference_boundary",
    }
    added = {k: rule for k, rule in changes.items() if rule in rules or k in revised}
    if changes.get("references") == "ru_world_reference_boundary":
        # Restoring the boundary may also change which rows count as notes.
        for field in ("footnote_refs", "citation_spans"):
            if field in changes:
                added[field] = changes[field]
    if added:
        synchronize_lists(meta, audit, added, audit.setdefault("pre_ru", {}))
