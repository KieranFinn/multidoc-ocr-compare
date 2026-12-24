"""Refresh a bound ODPS report and its viewer from published workbench metadata."""

import argparse
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import quote

from crossproc import Slots
from odps import build_report as br, viewer_panel


CONFIG_PATH = Path(__file__).resolve().parents[1] / ".odps_workbench.local.json"
UPDATES_PREFIX = b"globalThis.kciOdpsWorkbenchUpdates = "
PAYLOAD = '<script type="application/octet-stream" id="payload-gzip">'
START = "    data = await readPayload();"
APPLY = "\n    globalThis.kciApplyOdpsUpdates?.(data);"
MARKER = re.compile(r"<!-- kci-odps-workbench -->.*?<!-- /kci-odps-workbench -->\r?\n", re.S)


def _asset_paths(report):
    return report.with_suffix(".workbench.js"), report.with_suffix(".workbench-updates.js")


def _load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def _read_updates(path):
    content = path.read_bytes()
    if not content.startswith(UPDATES_PREFIX) or not content.endswith(b";\n"):
        raise ValueError(f"增量文件格式错误：{path}")
    return json.loads(content[len(UPDATES_PREFIX):-2])


def _write_updates(path, updates):
    viewer_panel.replace_bytes(path, UPDATES_PREFIX + _json_bytes(updates) + b";\n")


def _lock(report):
    digest = sha256(str(report).casefold().encode("utf-8")).hexdigest()
    return Slots("odps-report-" + digest, wait=90)


def bind_report(report, workbook, roots=None, *, config_path=CONFIG_PATH):
    """Add a local update layer to the current HTML without rewriting its payload."""
    report, workbook = Path(report).resolve(strict=True), Path(workbook).resolve(strict=True)
    roots = br.DEFAULT_ROOTS if roots is None else roots
    script, updates_path = _asset_paths(report)
    with _lock(report) as lock:
        if lock.degraded:
            raise TimeoutError(f"ODPS 报告正在更新：{report}")
        original = report.read_bytes()
        html = MARKER.sub("", original.decode("utf-8")).replace(APPLY, "")
        tags = ("<!-- kci-odps-workbench -->\n"
                f'<script src="{quote(updates_path.name)}"></script>\n'
                f'<script src="{quote(script.name)}"></script>\n'
                "<!-- /kci-odps-workbench -->\n")
        if html.count(PAYLOAD) != 1 or html.count(START) != 1:
            raise ValueError(f"找不到可绑定的报告入口：{report}")
        html = html.replace(PAYLOAD, tags + PAYLOAD).replace(START, START + APPLY).encode("utf-8")
        if not updates_path.is_file():
            _write_updates(updates_path, {})
        viewer_panel.replace_bytes(script, Path(__file__).with_suffix(".js").read_bytes())
        if original != html:
            viewer_panel.replace_bytes(report, html)
        config = {"report": str(report), "workbook": str(workbook),
                  "roots": {name: str(Path(root).resolve()) for name, root in roots.items()}}
        viewer_panel.replace_bytes(Path(config_path), _json_bytes(config) + b"\n")


def _stamp(path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=1)
def _report_index(report, stamp):
    with report.open("rb") as stream:
        stream.seek(max(0, stamp[1] - 8192))
        if APPLY.encode("utf-8") not in stream.read():
            raise ValueError(f"报告已被覆盖，请重新绑定：{report}")
    payload = viewer_panel.read_report(report)
    schema = {key: payload[key] for key in ("fields", "states", "shapes")}
    if list(schema["fields"]) != [key for key, *_ in br.FIELDS]:
        raise ValueError(f"报告字段与当前比较器不一致：{report}")
    rows = {tuple(row[:2]): row for row in payload["records"]}
    if len(rows) != len(payload["records"]):
        raise ValueError(f"报告含重复工作区和文档 ID：{report}")
    return schema, rows


@lru_cache(maxsize=1)
def _workbook_index(workbook, stamp, roots):
    return br.load_odps(workbook, dict(roots))


def _display(value):
    text = "\n".join(value) if isinstance(value, list) else br.display(value)
    return br.render_work_titles(text)


def _refresh_cell(field, old, local, odps, meta, states):
    old_detail = (old[6] or {}) if len(old) > 6 else {}
    left, right = _display(local[field]), _display(odps[field])
    # A Korean byline correction can change the surname evidence even with identical Latin text.
    refresh_order = (field == "authors_en" and
                     (old[0] == "diff" or old_detail.get("kind") == "printed_name_order_v1")
                     and not old_detail.get("sourceAudit"))
    refresh_english = (field == "journal_en" and "alias" in states and old[0] in ("diff", "alias")
                       and not old_detail.get("sourceAudit"))
    # A single OCR row with embedded newlines can have the same rendered
    # text as several independent works. Re-evaluate their actual boundaries.
    refresh_references = (field == "references" and isinstance(local[field], br.ReferenceList)
                          and ((len(old) > 5 and old[5] and len(local[field]) != old[5][0])
                               or (old_detail.get("entries") and
                                   [v["raw"] for v in old_detail["entries"] if v.get("side") == "本地"]
                                   != list(local[field]))))
    if ([left, right] == old[3:5] and not old_detail.get("sourceRepair")
            and not (refresh_order or refresh_english or refresh_references)):
        cell = list(old)
        cell[2] = br.language_flags(field, left, right, meta)
        return cell

    cell = br.compare(field, local[field], odps[field], meta, odps_year=odps["year"],
                      odps_authors_en=odps["authors_en"])
    if ((refresh_order or refresh_english) and [left, right] == old[3:5] and cell[0] == old[0] == "diff"
            and not old_detail.get("sourceRepair")):
        # Preserve prior review details for unresolved records.
        return list(old[:2]) + [cell[2]] + list(old[3:])
    if field == "journal_en" and cell[0] == "alias" and "alias" not in states:
        cell = cell[:6]
        cell[0] = "diff"
    if cell[0] == "format" and "format" not in states:
        cell[0] = "same"
    prior = old_detail.get("priorSourceReview")
    if old_detail.get("sourceAudit") or old_detail.get("sourceRepair"):
        prior = dict(local=old[3], odps=old[4], audit=old_detail.get("sourceAudit"),
                     repair=old_detail.get("sourceRepair"))
    if prior:
        detail = dict(cell[6]) if len(cell) > 6 else {}
        cell = cell[:6] + [dict(detail, priorSourceReview=prior)]
    return cell


def refreshed_record(schema, base, row, meta):
    """Build the same report record for a batch snapshot and a single workbench edit."""
    workspace, doc, article = base[:3]
    if meta.get("doc") != doc or not meta.get("generated") or not meta.get("publish_id"):
        raise ValueError(f"题录不属于当前文档：{workspace}/{doc}")
    if "article_kci_id" in row and br.display(row["article_kci_id"]) != article:
        raise ValueError(f"ODPS 配对不一致：{workspace}/{doc}")
    local, odps = br.local_fields(meta), br.odps_fields(row)
    cells = [_refresh_cell(field, old, local, odps, meta, schema["states"])
             for field, old in zip(schema["fields"], base[6], strict=True)]
    title = br.display(local["title"]) or br.display(row["a_title"])
    titles = [br.display(local["title_en"]), br.display(odps["title_en"]), br.display(row["a_title"])]
    return [workspace, doc, article, title, base[4], meta["generated"], cells, titles]


def refresh_document(doc, out_root, *, config_path=CONFIG_PATH):
    """Update only an article in the bound report. Return whether it was synchronized."""
    config_path = Path(config_path)
    if not config_path.is_file():
        return False
    config = _load_json(config_path)
    out = Path(out_root).resolve()
    workspace = next((name for name, root in config["roots"].items()
                      if (Path(root) / "out").resolve() == out), None)
    if workspace is None:
        return False
    if not doc or doc in (".", "..") or Path(doc).name != doc or ":" in doc or "\\" in doc:
        raise ValueError(f"无效的文档 ID：{doc!r}")
    report = Path(config["report"])
    with _lock(report) as lock:
        if lock.degraded:
            raise TimeoutError(f"ODPS 报告正在更新：{report}")
        report_stamp = _stamp(report)
        schema, rows = _report_index(report, report_stamp)
        base = rows.get((workspace, doc))
        if base is None:
            return False
        folder = out / doc
        if folder.resolve().parent != out:
            raise ValueError(f"文档目录在工作区之外：{folder}")
        meta = _load_json(folder / "metadata.json")
        if (meta.get("doc") != doc or not meta.get("publish_id") or not meta.get("generated")
                or not br.LOCAL_COMPARED <= meta.keys()):
            raise ValueError(f"缺少已发布的正式元数据：{workspace}/{doc}")

        _, updates_path = _asset_paths(report)
        updates = _read_updates(updates_path)
        key = workspace + "/" + doc
        viewer = folder / viewer_panel.VIEWER_FILE
        entry = updates.get(key)
        viewer_url = viewer.as_uri() if viewer.is_file() else None
        workbook = Path(config["workbook"])
        workbook_stamp = _stamp(workbook)
        source_version = [meta["publish_id"], str(workbook), *workbook_stamp, *report_stamp]
        if not entry or entry.get("sourceVersion") != source_version or entry.get("comparisonVersion") != 2:
            lookup, mappings, arts = _workbook_index(workbook, workbook_stamp, tuple(config["roots"].items()))
            article = base[2]
            ids = mappings[workspace].get(doc)
            if article not in arts[workspace] or (ids and ids != {article}):
                raise ValueError(f"ODPS 对应关系已变更：{workspace}/{doc} → {article}")
            refreshed = refreshed_record(schema, base, lookup[article], meta)
            cells = refreshed[6]
            entry = dict(sourceVersion=source_version, comparisonVersion=2, snapshot=refreshed[5],
                         title=refreshed[3], titles=refreshed[7],
                         cells=[[i, cell] for i, cell in enumerate(cells) if cell != base[6][i]])
        else:
            cells = list(base[6])
            for i, cell in entry["cells"]:
                cells[i] = cell

        record = [*base[:3], entry["title"], base[4], entry["snapshot"], cells, entry["titles"]]
        viewer_panel.install_panel(out)
        viewer_panel.publish_document(out, doc, viewer_panel.comparison_data(schema, record))
        entry = dict(entry, viewer=viewer_url)
        if updates.get(key) != entry:
            updates[key] = entry
            _write_updates(updates_path, updates)
        return True


def main():
    parser = argparse.ArgumentParser(description="绑定和更新工作台 ODPS 对照报告")
    commands = parser.add_subparsers(dest="command", required=True)
    bind = commands.add_parser("bind")
    bind.add_argument("report", type=Path)
    bind.add_argument("workbook", type=Path)
    refresh = commands.add_parser("refresh")
    refresh.add_argument("workspace", choices=br.DEFAULT_ROOTS)
    refresh.add_argument("doc")
    args = parser.parse_args()
    if args.command == "bind":
        bind_report(args.report, args.workbook)
        print("已绑定", args.report)
    else:
        config = _load_json(CONFIG_PATH)
        out = Path(config["roots"][args.workspace]) / "out"
        if not refresh_document(args.doc, out):
            parser.error("文档未收入绑定的报告")
        print("已同步", args.workspace, args.doc)


if __name__ == "__main__":
    main()
