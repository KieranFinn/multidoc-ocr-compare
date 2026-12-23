"""Display-only summaries for a completed field review in a bound ODPS report.

The comparator cannot supply corrections. It only sees published records and their
decision ledgers. Names remain in the native schema until this presentation step.
"""
from collections import Counter

from . import build_report as br


FIELD_MAP = {
    "authors": "AUTHOR", "authors_en": "AUTHOR_EN", "affiliations": "AFFILIATION",
    "references": "REFERENCE", "keywords": "KEYWORD", "keywords_en": "KEYWORD_EN",
}
DIFFERENCES = frozenset({"diff", "layout", "odps", "alias"})


def transitions(before, after, log):
    """Return a sparse record for the HTML, excluding prompts and OCR evidence."""
    if before[:3] != after[:3]:
        raise ValueError("工作区、文档或 ODPS 配对已改变")
    fields = {}
    for (field, *_), previous, current in zip(br.FIELDS, before[6], after[6], strict=True):
        old, new = previous[0], current[0]
        item = {}
        if field == "page_count":
            if previous[3] != current[3]:
                item["action"] = "derived"
        else:
            key = FIELD_MAP.get(field, field.upper())
            decision = log.get(key)
            if decision and decision["status"] != "not_triggered":
                item["action"] = decision["status"]
                if decision.get("changed"):
                    item["applied"] = True
                if decision.get("bindings"):
                    item["bindings"] = decision["bindings"]
                if decision.get("relation_error"):
                    item["relationHeld"] = True
        if old in DIFFERENCES and new not in DIFFERENCES:
            item["change"] = "resolved"
        if old not in DIFFERENCES and new in DIFFERENCES:
            item["change"] = "added"
        if old != new:
            item["oldState"] = old
        if previous[3] != current[3]:
            item["previous"] = previous[3]
        if item:
            fields[field] = item
    return fields


def counts(changes):
    """Keep field decisions and paired comparison outcomes on their own denominators."""
    stats = Counter()
    for item in changes.values():
        if item.get("action") not in (None, "derived", "printed_byline", "display", "source_checked"):
            stats["requested"] += 1
        if item.get("applied"):
            stats["applied"] += 1
        if item.get("change"):
            stats[item["change"]] += 1
        if "previous" in item:
            stats["displayChanged"] += 1
    return stats



def add_controls(html):
    """Attach review filters to either workbench report template, before gzip embedding."""
    from pathlib import Path

    if 'function reviewMatches(entry, filter)' in html:
        return html

    def replace(old, new):
        nonlocal html
        if html.count(old) != 1:
            raise ValueError(f"报告模板缺少唯一入口 {old[:50]}")
        html = html.replace(old, new, 1)

    script = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
    marker = "let data, fieldKeys, fieldOrder;"
    replace(marker, marker + "\n" + script)
    marker = '["all","全部对比结果"],...Object.entries(data.states)'
    replace(marker, '...(data.fieldReview ? reviewFilters : []),' + marker)
    selector = "mode(e.state)" if "entries.filter(e => mode(e.state)" in html else "mode(e)"
    replace("entries.filter(e => " + selector + " && (!lang",
            'entries.filter(e => (toolbarStatus.startsWith("batch_") ? reviewMatches(e, toolbarStatus) : '
            + selector + ") && (!lang")
    marker = "    const start = () => openDetail(entry.row, entry.i);"
    replace(marker, """    const operation = reviewItem(entry.row, entry.i);
    const message = operation && reviewDescription(operation);
    if (message) notes.append(el("p", message, operation.change === "added" ? "review-added" : "review-item"));
""" + marker)
    marker = '  $("detail-body").replaceChildren(bar,status,cols,...extra);'
    replace(marker, '  reviewDetails(r, i, status, extra);\n' + marker)
    replace("</style>", """
.review-item{color:var(--blue)}
.review-added{color:#e4ad43}
.review-prior{margin:12px 0;padding:10px 14px;border:1px solid var(--line);border-radius:8px}
.review-prior summary{cursor:pointer;color:var(--blue)}
.review-prior pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;line-height:1.6}
</style>""")
    return html
