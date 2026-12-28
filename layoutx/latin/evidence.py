"""Align evidence used by the reader with the final printed lists."""

from __future__ import annotations

from layoutx.ru.list_evidence import synchronize_lists


def review_incomplete_source(article, meta):
    """A cover and a figure cannot prove that an entire article lacks a field."""
    reason = getattr(article, "incomplete_source", None)
    if not reason:
        return
    from qc import QC_GROUPS

    article.flags["article_body"] = f"{reason}，请核对完整原文。"
    for field, label in QC_GROUPS:
        if field in article.absences:
            article.absences.pop(field)
            article.changes[field] = article.language + "_incomplete_source"
            article.flags.setdefault(field, f"原件不完整，无法确认原刊是否列有{label}，需核对完整原文。")
    for field, label in (("volume", "卷"), ("issue", "期")):
        proof = article.evidence.get(field) or {}
        if proof.get("rule") != "fr_hal_serial":
            continue
        number = (meta.get(field) or {}).get("value")
        if number and f", {number}," in proof.get("quote", ""):
            article.flags.setdefault(
                field, f"原件不完整，题录仅列数字 {number}，无法确认它是否为{label}号，保留候选待核。"
            )
    article.evidence["incomplete_source"] = {
        "rule": article.language + "_incomplete_source",
        "pages": [1, 2],
        "reason": reason,
    }


def _other_language(meta, article):
    """Show where the other edition was found without filling the target language."""
    for key, label in (("abstract", "摘要"), ("keywords", "关键词")):
        note = article.absences.get(key)
        if not note or note.get("rule") != f"{article.language}_no_printed_{key}":
            continue
        other = key + "_en"
        value = meta.get(other)
        if isinstance(value, dict):
            value = value.get("value")
        proof = article.evidence.get(other) or {}
        p = proof.get("page")
        if (
            value
            and other not in article.flags
            and type(p) is int
            and 1 <= p <= article.count
            and proof.get("rule", "").startswith(f"{article.language}_en_{key}_")
            and "英文" not in note["reason"]
        ):
            note["reason"] += f"第 {p} 页的英文{label}已另存。"
            note["pages"] = sorted(set([*note.get("pages", []), p]))


def _pending(meta, article):
    """Keep printed candidates visible, but never give them high confidence."""
    for key in article.flags:
        field = meta.get(key)
        if isinstance(field, dict) and isinstance(field.get("confidence"), dict):
            field["confidence"]["level"] = "low"
    if "author_affiliation" not in article.flags:
        return
    unresolved = [
        {k: person.get(k) for k in ("name", "markers", "page", "box", "uid")}
        for person in meta.get("authors") or []
        if not person.get("affiliation")
    ]
    if not unresolved:
        return
    article.evidence["author_affiliation"] = {
        "rule": f"{article.language}_unresolved_links",
        "people": unresolved,
    }
    labels = []
    for person in unresolved[:3]:
        marker = "、".join(map(str, person.get("markers") or []))
        labels.append(person["name"] + (f"（{marker}）" if marker else ""))
    who = "、".join(labels)
    if len(unresolved) > len(labels):
        who += f"等 {len(unresolved)} 位作者"
    article.flags["author_affiliation"] = f"已保留原文机构，{who}的机构归属待核。"
    if reason := (article.evidence.get("link_review") or {}).get("reason"):
        article.flags["author_affiliation"] += reason


def synchronize(meta, audit, article):
    """Retain the channel verdicts separately when the source pass changed the entries."""
    _other_language(meta, article)
    _pending(meta, article)
    history = audit.setdefault("pre_latin", {})

    def retain(key):
        if key in audit:
            history.setdefault(key, audit.pop(key))

    for key in ("title", "title_en"):
        if key in article.changes:
            retain(key)
            audit[key] = {"basis": article.changes[key]}

    synchronize_lists(meta, audit, article.changes, history)
    if not history:
        audit.pop("pre_latin", None)
