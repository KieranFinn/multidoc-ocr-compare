# -*- coding: utf-8 -*-
"""全库产物健康巡检。

只读扫描工作区 out/<doc>/，复用 qc.qc_of 的必抽项判定，并补充编码替换字符、
查看器缺失、页图/合并页数量不一致等工程性告警。输出 JSON/CSV/HTML，便于日常
巡检和回归对比，不修改任何文档产物。

用法:
    python corpus_health.py
    python corpus_health.py --out out --html report.html --csv summary.csv --json report.json
    python corpus_health.py --fail-on-bad
"""
from __future__ import annotations

import argparse
import csv
import html
import io
import json
import os
import re
import sys
from collections import Counter

import qc
from workspaces import entity_root

ROOT = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(ROOT, "out")

_PAGE_IMG = re.compile(r"^page_\d+\.(?:jpe?g|png)$", re.I)
_PAGE_JSON = re.compile(r"^page_\d+\.json$", re.I)


def _load_meta(doc_dir):
    path = os.path.join(doc_dir, "metadata.json")
    try:
        with io.open(path, encoding="utf-8") as fh:
            meta = json.load(fh)
        return meta if isinstance(meta, dict) else {}, ""
    except FileNotFoundError:
        return None, "无 metadata.json"
    except Exception as exc:
        return None, "metadata.json 解析失败: %s" % exc


def _value(meta, key):
    value = (meta or {}).get(key)
    if isinstance(value, dict):
        value = value.get("value")
    if isinstance(value, (list, tuple)):
        return "; ".join(str(x) for x in value if x is not None)
    return "" if value is None else str(value)


def _count_strings(value, needle="\ufffd"):
    if isinstance(value, str):
        return value.count(needle)
    if isinstance(value, dict):
        return sum(_count_strings(v, needle) for v in value.values())
    if isinstance(value, (list, tuple)):
        return sum(_count_strings(v, needle) for v in value)
    return 0


def _count_files(path, pattern):
    try:
        return sum(1 for name in os.listdir(path) if pattern.match(name))
    except OSError:
        return 0


def audit_doc(doc, out_dir):
    doc_dir = os.path.join(out_dir, doc)
    meta, meta_error = _load_meta(doc_dir)
    qc_res = qc.qc_of(doc, out_dir=out_dir, ner_root=entity_root(out_dir))
    issues = list(qc_res.get("issues") or [])

    flags = []
    pages = _count_files(os.path.join(doc_dir, "pages"), _PAGE_IMG)
    merged_pages = _count_files(os.path.join(doc_dir, "merged"), _PAGE_JSON)
    viewer = os.path.isfile(os.path.join(doc_dir, "viewer_compare.html")) and \
        os.path.getsize(os.path.join(doc_dir, "viewer_compare.html")) > 0
    if not viewer:
        flags.append("查看器缺失")
    if pages != merged_pages:
        flags.append("页图%d/合并页%d" % (pages, merged_pages))
    if meta_error and meta_error != "无 metadata.json":
        flags.append(meta_error)
    fffd = _count_strings(meta) if meta is not None else 0
    if fffd:
        flags.append("替换字符×%d" % fffd)

    level = "bad" if issues else ("warn" if flags else "ok")
    return {
        "doc": doc,
        "level": level,
        "issues": issues,
        "flags": flags,
        "language": qc_res.get("language") or "",
        "special_type": qc_res.get("special_type") or "",
        "pages": pages,
        "merged_pages": merged_pages,
        "fffd": fffd,
        "viewer": viewer,
        "title": _value(meta, "title"),
        "journal": _value(meta, "journal"),
        "year": _value(meta, "year"),
        "volume": _value(meta, "volume"),
        "issue": _value(meta, "issue"),
        "pages_text": _value(meta, "pages"),
        "has_metadata": meta is not None,
    }


def audit_corpus(out_dir):
    docs = []
    if os.path.isdir(out_dir):
        for name in sorted(os.listdir(out_dir)):
            if name.startswith("_") or name.startswith("."):
                continue
            if os.path.isdir(os.path.join(out_dir, name)):
                docs.append(audit_doc(name, out_dir))
    levels = Counter(row["level"] for row in docs)
    issue_counter = Counter()
    flag_counter = Counter()
    language_counter = Counter()
    special_counter = Counter()
    for row in docs:
        issue_counter.update(row["issues"])
        flag_counter.update(flag for flag in row["flags"] if not flag.startswith("替换字符"))
        if row["language"]:
            language_counter[row["language"]] += 1
        if row["special_type"]:
            special_counter[row["special_type"]] += 1
    return {
        "out_dir": os.path.abspath(out_dir),
        "total": len(docs),
        "summary": {
            "ok": levels.get("ok", 0),
            "warn": levels.get("warn", 0),
            "bad": levels.get("bad", 0),
            "with_fffd": sum(1 for row in docs if row["fffd"]),
            "missing_viewer": sum(1 for row in docs if not row["viewer"]),
            "page_mismatch": sum(1 for row in docs if row["pages"] != row["merged_pages"]),
            "issues": dict(issue_counter.most_common()),
            "flags": dict(flag_counter.most_common()),
            "languages": dict(language_counter.most_common()),
            "special_types": dict(special_counter.most_common()),
        },
        "docs": docs,
    }


def write_json(report, path):
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)


def write_csv(report, path):
    fields = [
        "文档", "级别", "质检问题", "工程告警", "语种", "特殊体例",
        "页图数", "合并页数", "替换字符", "查看器",
        "标题", "期刊", "出版年", "卷", "期", "页码",
    ]
    with io.open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(fields)
        for row in report["docs"]:
            writer.writerow([
                row["doc"], row["level"], "; ".join(row["issues"]),
                "; ".join(row["flags"]), row["language"], row["special_type"],
                row["pages"], row["merged_pages"], row["fffd"],
                "有" if row["viewer"] else "无",
                row["title"], row["journal"], row["year"], row["volume"],
                row["issue"], row["pages_text"],
            ])


def _esc(value):
    return html.escape(str(value or ""))


def write_html(report, path):
    s = report["summary"]
    cards = [
        ("文档总数", report["total"], ""),
        ("健康", s["ok"], "ok"),
        ("告警", s["warn"], "warn"),
        ("质检不通过", s["bad"], "bad"),
        ("含替换字符", s["with_fffd"], "bad" if s["with_fffd"] else ""),
        ("缺查看器", s["missing_viewer"], "warn" if s["missing_viewer"] else ""),
        ("页数不一致", s["page_mismatch"], "warn" if s["page_mismatch"] else ""),
    ]
    card_html = "".join(
        '<div class="card %s"><div class="num">%s</div><div class="lbl">%s</div></div>'
        % (cls, _esc(num), _esc(lbl)) for lbl, num, cls in cards
    )

    issue_html = "".join(
        '<span class="chip">%s <b>%s</b></span>' % (_esc(k), v)
        for k, v in s["issues"].items()
    ) or "—"
    flag_html = "".join(
        '<span class="chip">%s <b>%s</b></span>' % (_esc(k), v)
        for k, v in s["flags"].items()
    ) or "—"

    rows = []
    for row in report["docs"]:
        doc_cell = _esc(row["doc"])
        if row["viewer"]:
            doc_cell = '<a href="%s/viewer_compare.html">%s</a>' % (
                _esc(row["doc"]), doc_cell)
        meta_line = " · ".join(x for x in [row["journal"], row["year"],
                                          ("%s(%s)" % (row["volume"], row["issue"])).strip("()"),
                                          row["pages_text"]] if x)
        rows.append(
            '<tr data-level="%s">'
            '<td><div class="doc">%s</div><div class="meta">%s</div></td>'
            '<td><span class="badge %s">%s</span></td>'
            '<td>%s</td><td>%s</td><td>%s</td><td>%s</td>'
            '<td class="num-cell">%s/%s</td><td class="num-cell">%s</td>'
            '<td>%s</td><td>%s</td></tr>' % (
                _esc(row["level"]), doc_cell, _esc(meta_line),
                _esc(row["level"]),
                {"ok": "健康", "warn": "告警", "bad": "不通过"}.get(row["level"], row["level"]),
                _esc(row["title"]),
                _esc("; ".join(row["issues"]) or "—"),
                _esc("; ".join(row["flags"]) or "—"),
                _esc(row["language"]),
                _esc(row["special_type"] or "—"),
                row["pages"], row["merged_pages"], row["fffd"],
                "有" if row["viewer"] else "无",
            )
        )
    html_text = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>全库产物健康巡检</title>
<style>
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;margin:24px;color:#1f2937;background:#f7f8fa}
h1{font-size:22px;margin:0 0 4px}.sub{color:#6b7280;font-size:13px;margin-bottom:18px}
.cards{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:16px}
.card{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:12px 16px;min-width:112px}
.card .num{font-size:22px;font-weight:700}.card .lbl{font-size:12px;color:#6b7280;margin-top:2px}
.card.ok .num{color:#15803d}.card.warn .num{color:#b45309}.card.bad .num{color:#b91c1c}
.panel{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:12px 16px;margin-bottom:14px;font-size:13px;line-height:2}
.chip{display:inline-block;background:#f3f4f6;border-radius:999px;padding:1px 9px;margin-right:6px}
.tools{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:14px 0}
input[type=search]{padding:7px 10px;border:1px solid #d1d5db;border-radius:8px;min-width:260px}
button{border:1px solid #d1d5db;background:#fff;border-radius:8px;padding:6px 12px;cursor:pointer}
button.active{background:#111827;color:#fff;border-color:#111827}
table{width:100%;border-collapse:collapse;background:#fff;font-size:12.5px}
th,td{border-bottom:1px solid #e5e7eb;padding:8px 10px;text-align:left;vertical-align:top}
th{position:sticky;top:0;background:#f3f4f6;z-index:1}
.doc{font-weight:600}.meta{color:#6b7280;font-size:11.5px;margin-top:2px}
.num-cell{text-align:right;font-variant-numeric:tabular-nums}
.badge{display:inline-block;border-radius:999px;padding:1px 8px;font-size:11.5px}
.badge.ok{background:#dcfce7;color:#166534}.badge.warn{background:#fef3c7;color:#92400e}.badge.bad{background:#fee2e2;color:#991b1b}
</style></head><body>
<h1>全库产物健康巡检</h1>
<div class="sub">数据源：<code>@@OUT@@</code> · 总览基于 metadata.json、unified 页文本、pages/、merged/ 与 viewer_compare.html</div>
<div class="cards">@@CARDS@@</div>
<div class="panel"><b>质检问题分布</b>：@@ISSUES@@<br><b>工程告警分布</b>：@@FLAGS@@</div>
<div class="tools">
  <input id="q" type="search" placeholder="搜索文档号 / 标题 / 期刊 / 问题…">
  <button class="active" data-level="all">全部</button>
  <button data-level="bad">不通过</button>
  <button data-level="warn">告警</button>
  <button data-level="ok">健康</button>
</div>
<table id="t"><thead><tr>
<th>文档 / 题录</th><th>级别</th><th>题名</th><th>质检问题</th><th>工程告警</th><th>语种</th><th>特殊体例</th><th>页图/合并页</th><th>替换字符</th><th>查看器</th>
</tr></thead><tbody>@@ROWS@@</tbody></table>
<script>
(function(){
  var level='all', q=document.getElementById('q');
  var rows=[].slice.call(document.querySelectorAll('#t tbody tr'));
  var btns=[].slice.call(document.querySelectorAll('button[data-level]'));
  function apply(){
    var kw=(q.value||'').trim().toLowerCase();
    rows.forEach(function(tr){
      var okLevel=level==='all'||tr.getAttribute('data-level')===level;
      var okQ=!kw||tr.textContent.toLowerCase().indexOf(kw)>=0;
      tr.style.display=(okLevel&&okQ)?'':'none';
    });
    btns.forEach(function(b){b.classList.toggle('active',b.getAttribute('data-level')===level);});
  }
  btns.forEach(function(b){b.addEventListener('click',function(){level=b.getAttribute('data-level');apply();});});
  q.addEventListener('input',apply);
})();
</script>
</body></html>
"""
    html_text = (html_text
                 .replace("@@OUT@@", _esc(report["out_dir"]))
                 .replace("@@CARDS@@", card_html)
                 .replace("@@ISSUES@@", issue_html)
                 .replace("@@FLAGS@@", flag_html)
                 .replace("@@ROWS@@", "".join(rows)))
    with io.open(path, "w", encoding="utf-8") as fh:
        fh.write(html_text)


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读巡检 out 下全部文档产物并生成健康报告")
    parser.add_argument("--out", default=DEFAULT_OUT, help="工作区输出目录（默认仓库 out/）")
    parser.add_argument("--html", default=os.path.join(ROOT, "corpus_health_report.html"))
    parser.add_argument("--csv", default=os.path.join(ROOT, "corpus_health_summary.csv"))
    parser.add_argument("--json", dest="json_path", default="")
    parser.add_argument("--fail-on-bad", action="store_true",
                        help="存在质检不通过文档时以退出码 1 结束")
    args = parser.parse_args(argv)
    report = audit_corpus(args.out)
    if args.html:
        write_html(report, args.html)
    if args.csv:
        write_csv(report, args.csv)
    if args.json_path:
        write_json(report, args.json_path)
    s = report["summary"]
    print("docs=%d ok=%d warn=%d bad=%d fffd=%d missing_viewer=%d page_mismatch=%d" % (
        report["total"], s["ok"], s["warn"], s["bad"], s["with_fffd"],
        s["missing_viewer"], s["page_mismatch"]))
    if args.html:
        print("html:", args.html)
    if args.csv:
        print("csv:", args.csv)
    if args.json_path:
        print("json:", args.json_path)
    return 1 if (args.fail_on_bad and s["bad"]) else 0


if __name__ == "__main__":
    sys.exit(main())
