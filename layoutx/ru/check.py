r"""Recount a printed-source workspace. The denominator starts with every uploaded PDF.

Run from pipeline with `python -m layoutx.ru.check E:\KCI_RU`. Never writes workbench data.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import qc

from .status import record


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def inspect_document(root, doc, *, published=None):
    out = root / "out"
    location = (published or out) / doc
    missing = {key: "missing" for key, _ in qc.QC_GROUPS}
    errors = []
    try:
        m = _read(location / "metadata.json")
        doc_record = record(m)
        if not doc_record or doc_record["doc"] != doc:
            raise ValueError("缺少可验证的原刊记录")
        q = qc.qc_of(doc, str(out), meta=m)
        states = q["field_status"]
        if "正文" in q["issues"]:
            errors.append("正文未达原质检标准")
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return {"doc": doc, "status": missing, "problems": [str(exc)]}
    try:
        audit = _read(location / "metadata_audit.json")
        if not m.get("publish_id") or m["publish_id"] != audit.get("publish_id"):
            errors.append("元数据与审计版本不一致")
        source = audit.get("latin_extraction" if m.get("latin_extraction") else "ru_extraction") or {}
        if any(source.get(k) != v for k, v in doc_record.items()):
            errors.append("原刊记录与审计不一致")
            states = {k: "review" if v == "not_printed" else v for k, v in states.items()}
        html = (location / "viewer_compare.html").read_text(encoding="utf-8")
        absent = q.get("source_absent") or {}
        if (
            doc not in html
            or "</html>" not in html.lower()
            or any("原文未列" + k not in html for k in absent)
        ):
            errors.append("查看器或缺项备注不完整")
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        errors.append(str(exc))
        states = {k: "review" if v == "not_printed" else v for k, v in states.items()}
    annotations = list(q.get("source_warnings") or [])
    if q.get("has_manual_note"):
        annotations.append("有人工备注")
    if q.get("special_type"):
        annotations.append("特殊文献 · " + q["special_type"])
    if q["issues"] and not annotations and not errors and all(v == "extracted" for v in states.values()):
        errors.extend(q["issues"])
    return {
        "doc": doc,
        "profile": doc_record["profile"],
        "status": states,
        "annotations": annotations,
        "problems": errors,
    }


def summarize(rows):
    """An unreadable, missing or unresolved field always remains in the denominator."""
    fields = {}
    n = len(rows)
    for k, label in qc.QC_GROUPS:
        counts = Counter(row["status"].get(k) for row in rows)
        eligible = n - counts["not_printed"]
        fields[k] = {
            "label": label,
            "extracted": counts["extracted"],
            "not_printed": counts["not_printed"],
            "unresolved": eligible - counts["extracted"],
            "applicable": eligible,
            "coverage": counts["extracted"] / eligible if eligible else None,
        }
    values = sum(x["extracted"] for x in fields.values())
    unprinted = sum(x["not_printed"] for x in fields.values())
    total = n * len(fields)
    applicable = total - unprinted
    # A confirmed absence affects field applicability only. It never clears the document.
    pending = {}
    with_absences = annotated_only = 0
    for row in rows:
        absent = [label for k, label in qc.QC_GROUPS if row["status"].get(k) == "not_printed"]
        missing = [label for k, label in qc.QC_GROUPS if row["status"].get(k) != "extracted"]
        annotations = row.get("annotations") or []
        if not (missing or annotations or row["problems"]):
            continue
        if absent:
            with_absences += 1
        elif annotations and not missing and not row["problems"]:
            annotated_only += 1
        pending[row["doc"]] = {
            "fields": missing,
            "not_printed": absent,
            "annotations": annotations,
            "problems": row["problems"],
        }
    complete = n - len(pending)
    all_filled = sum(all(row["status"].get(k) == "extracted" for k in fields) for row in rows)
    return {
        "documents": n,
        "fully_populated": all_filled,
        "passed": complete,
        "not_passed": len(pending),
        "with_absences": with_absences,
        "annotated_only": annotated_only,
        "other_failures": len(pending) - with_absences - annotated_only,
        "pass_rate": complete / n if n else None,
        "total": total,
        "extracted": values,
        "not_printed": unprinted,
        "unresolved": applicable - values,
        "raw_rate": values / total if total else None,
        "applicable": applicable,
        "coverage": values / applicable if applicable else None,
        "fields": fields,
        "pending": pending,
    }


def run(root, *, published=None):
    root = Path(root)
    docs = sorted(p.stem for p in (root / "uploads").glob("*.pdf") if p.is_file())
    if not docs:
        raise ValueError("工作区 uploads 目录没有 PDF")
    return summarize([inspect_document(root, d, published=published) for d in docs])


def main():
    parser = argparse.ArgumentParser(description="按工作台必抽字段复核俄语、葡语或法语工作区")
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    report = run(args.workspace)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if (report["coverage"] or 0) > 0.99 and report["pass_rate"] > 0.99 else 1


if __name__ == "__main__":
    raise SystemExit(main())
