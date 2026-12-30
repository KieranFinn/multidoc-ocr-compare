"""Carry Russian print checks across reruns of the same uploaded article.

Registration data are for annotation only. A short replacement for a lost
glyph or a term boundary must match the exact checked PDF, field and text.
The ordinary workbench's protected fields always have priority.
"""

from __future__ import annotations

import hashlib
import json
import re

RECORD = "ru_original_review"
FIELDS = {
    "title": "俄文题名",
    "title_en": "英文题名",
    "authors": "作者",
    "affiliations": "机构",
    "keywords": "俄文关键词",
    "keywords_en": "英文关键词",
    "abstract": "俄文摘要",
    "abstract_en": "英文摘要",
    "journal": "原刊名称",
    "journal_en": "英文刊名",
    "year": "年份",
    "volume": "卷",
    "issue": "期",
    "pages": "页码",
    "doi": "DOI",
    "references": "参考文献",
}
REPLACE = {"abstract", "abstract_en", "keywords", "keywords_en"}


def _value(meta, field):
    value = meta.get(field)
    if isinstance(value, dict):
        return value.get("value")
    if field == "authors":
        return [r.get("name") if isinstance(r, dict) else r for r in value or ()]
    if field == "affiliations":
        return [
            value,
            [
                (r.get("name"), r.get("affiliation"))
                for r in meta.get("authors") or ()
                if isinstance(r, dict)
            ],
        ]
    if field == "references":
        return [(r.get("raw"), r.get("year"), r.get("doi")) for r in value or () if isinstance(r, dict)]
    return value


def _digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def signature(meta, field):
    return _digest(_value(meta, field))


def _restore(meta, audit, field, item):
    if field not in REPLACE or signature(meta, field) != item.get("input"):
        return False
    current = _value(meta, field)
    if field.startswith("keywords"):
        if not isinstance(current, list) or not all(isinstance(t, str) and t for t in current):
            return False
        text = "\n".join(current)
    else:
        if not isinstance(current, str) or not current or not isinstance(meta.get(field), dict):
            return False
        text = current
    changes = item.get("edits")
    if not isinstance(changes, list) or not 1 <= len(changes) <= 100:
        return False
    for edit in changes:
        if not isinstance(edit, dict):
            return False
        old, new = edit.get("old"), edit.get("new")
        if not isinstance(old, str) or not old or not isinstance(new, str) or text.count(old) != 1:
            return False
        text = text.replace(old, new, 1)
    revised = text.split("\n") if field.startswith("keywords") else text
    if not text.strip() or (isinstance(revised, list) and not all(t.strip() for t in revised)):
        return False
    if _digest(revised) != item.get("value"):
        return False
    if isinstance(revised, list):
        meta[field] = revised
    else:
        meta[field]["value"] = revised
    audit["changes"][field] = "ru_checked_print"
    entry = audit["evidence"].setdefault(field, {})
    entry["print_check"] = {"rule": "ru_checked_print", "pages": item["pages"]}
    return True


def _read(root):
    path = root / "metadata_audit.json"
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return raw.get(RECORD) if isinstance(raw, dict) else None


def apply(article, meta, audit, *, protected=(), record=None):
    """Attach only a matching, versioned print review. Never import registry values."""
    detail = meta.get("ru_extraction")
    checked = audit.get("ru_extraction")
    if not detail or not checked or not article.sha256 or not re.fullmatch("[a-f0-9]{64}", article.sha256):
        return
    if record is None:
        record = _read(article.root)
    if not (
        isinstance(record, dict)
        and record.get("version") == 1
        and record.get("sha256") == article.sha256 == detail.get("sha256")
        and record.get("doc") == meta.get("doc") == detail.get("doc")
        and isinstance(record.get("fields"), dict)
    ):
        return
    valid = {}
    for field, item in record["fields"].items():
        if field not in FIELDS or not isinstance(item, dict):
            continue
        pages = item.get("pages")
        if not (
            isinstance(pages, list)
            and pages
            and all(type(p) is int and 1 <= p <= article.count for p in pages)
            and isinstance(item.get("value"), str)
            and re.fullmatch("[a-f0-9]{64}", item["value"])
        ):
            continue
        message = item.get("warning", "")
        if not isinstance(message, str) or not (
            message.strip() or item.get("edits") or item.get("recheck")
        ):
            continue
        valid[field] = item
        current = signature(meta, field)
        # Older records may retain emphasis from OCR. An alternate exact
        # digest is accepted only for a separately checked extraction of this
        # PDF's printed list. No text is copied from either representation.
        verified = (
            field == "references"
            and field not in protected
            and item.get("checked_rendering") == current
            and item.get("checked_count") == len(meta.get("references") or ())
        )
        if "recheck" in item:
            from .print_corrections import restore

            if not restore(article, meta, audit, field, item, protected):
                message = FIELDS[field] + "已变更，原有逐页核对结论需重新确认。"
        elif current != item["value"] and not verified:
            if field in protected or not _restore(meta, checked, field, item):
                message = FIELDS[field] + "已变更，原有逐页核对结论需重新确认。"
        if message:
            for section in (detail, checked):
                section["flags"]["registration_" + field] = message
    if valid:
        audit[RECORD] = {**record, "fields": valid}
