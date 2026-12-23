"""Publish field comparisons from an ODPS report to the local viewers."""

import argparse
import base64
from collections import Counter
import gzip
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


DATA_FILE = "_odps_compare_data.js"
PANEL_FILE = "_odps_compare_panel.js"
VIEWER_FILE = "viewer_compare.html"
MARKUP = (
    "\n<!-- kci-odps-panel -->\n"
    f'<script src="{DATA_FILE}"></script>\n'
    f'<script src="../{PANEL_FILE}"></script>\n'
    "<!-- /kci-odps-panel -->\n"
)
MARKUP_LF = MARKUP.encode("ascii")
MARKUP_CRLF = MARKUP_LF.replace(b"\n", b"\r\n")


def viewer_panel_markup(viewer):
    return MARKUP if Path(viewer).with_name(DATA_FILE).is_file() else ""


def read_report(report):
    match = re.search(
        rb'<script\b[^>]*\bid="payload-gzip"[^>]*>\s*([A-Za-z0-9+/=]+)\s*</script>',
        report.read_bytes(),
    )
    if match is None:
        raise ValueError(f"未找到 ODPS 报告数据：{report}")
    return json.loads(gzip.decompress(base64.b64decode(match[1], validate=True)))


def replace_bytes(path, content):
    # Replace only after a complete write so an open viewer never reads a partial file.
    stream = NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(content)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def update_viewer(viewer, *, enabled):
    old = viewer.read_bytes()
    before, closing, after = old.rpartition(b"</body>")
    if not closing:
        raise ValueError(f"查看器缺少结束标签：{viewer}")
    previous = next((block for block in (MARKUP_LF, MARKUP_CRLF) if before.endswith(block)), None)
    while before.endswith((MARKUP_LF, MARKUP_CRLF)):
        before = before.removesuffix(MARKUP_LF).removesuffix(MARKUP_CRLF)
    if enabled:
        before += previous or (MARKUP_CRLF if before.endswith(b"\r\n") else MARKUP_LF)
    html = before + closing + after
    if html != old:
        replace_bytes(viewer, html)
        return True
    return False


def comparison_data(payload, record):
    workspace, doc, article, _, basis, snapshot, results, _ = record
    fields = []
    for key, result in zip(payload["fields"], results, strict=True):
        status, shape, _, local, odps, *_ = result
        if status in ("same", "empty"):
            continue
        field = {
            "key": key,
            "label": payload["fields"][key]["label"],
            "status": payload["states"][status],
            "shape": payload["shapes"].get(shape, ""),
            "local": local,
            "odps": odps,
        }
        if key == "references" and len(result) > 6 and result[6]:
            entries = result[6].get("entries") or []
            field["ordered"] = {
                name: [[entry["no"], entry["raw"]] for entry in entries if entry["side"] == side]
                for name, side in (("local", "本地"), ("odps", "ODPS"))
            }
        fields.append(field)
    return {
        "workspace": workspace,
        "doc": doc,
        "article": article,
        "basis": basis,
        "snapshot": snapshot,
        "fields": fields,
    }


def install_panel(root):
    asset = Path(__file__).with_suffix(".js").read_bytes()
    panel = root / PANEL_FILE
    if not panel.is_file() or panel.read_bytes() != asset:
        replace_bytes(panel, asset)


def comparison_bytes(data):
    """Serialize a viewer panel for either staging or live publication."""
    encoded = json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    return b"globalThis.kciOdpsComparison = " + encoded + b";\n"


def publish_document(root, doc, data):
    folder = root / doc
    if folder.resolve().parent != root.resolve():
        raise ValueError(f"文档目录在工作区之外：{folder}")
    sidecar = folder / DATA_FILE
    content = comparison_bytes(data)
    if not sidecar.is_file() or sidecar.read_bytes() != content:
        replace_bytes(sidecar, content)
    viewer = folder / VIEWER_FILE
    return update_viewer(viewer, enabled=True) if viewer.is_file() else None


def publish(payload, roots):
    # Documents are resolved under the configured workspace, not from report URLs.
    outputs = {name: (roots[name] / "out").resolve(strict=True) for name in payload["workspaces"]}
    records = {name: {} for name in outputs}
    for record in payload["records"]:
        workspace, doc = record[:2]
        if not doc or doc in (".", "..") or Path(doc).name != doc or ":" in doc or "\\" in doc:
            raise ValueError(f"无效的文档 ID：{doc!r}")
        if doc in records[workspace]:
            raise ValueError(f"重复配对：{workspace}/{doc}")
        records[workspace][doc] = comparison_data(payload, record)

    failures = []
    for workspace, root in outputs.items():
        stats = Counter()
        install_panel(root)
        matched = records[workspace]
        for doc, data in matched.items():
            folder = root / doc
            try:
                if not folder.is_dir():
                    stats["目录缺失"] += 1
                    continue
                updated = publish_document(root, doc, data)
                stats[{True: "已更新", False: "已是最新", None: "待生成查看器"}[updated]] += 1
            except (OSError, ValueError) as error:
                failures.append(f"{workspace}/{doc}: {error}")

        for sidecar in root.glob(f"*/{DATA_FILE}"):
            if sidecar.parent.name in matched:
                continue
            try:
                if sidecar.parent.resolve().parent != root:
                    raise ValueError(f"文档目录在工作区之外：{sidecar.parent}")
                viewer = sidecar.with_name(VIEWER_FILE)
                if viewer.is_file():
                    update_viewer(viewer, enabled=False)
                sidecar.unlink()
                stats["已移除过期配对"] += 1
            except (OSError, ValueError) as error:
                failures.append(f"{workspace}/{sidecar.parent.name}: {error}")
        print(workspace, dict(stats), flush=True)
    if failures:
        raise RuntimeError("\n".join(failures))


def main():
    from odps.build_report import DEFAULT_ROOTS

    parser = argparse.ArgumentParser(description="从 ODPS 差异报告发布查看器悬浮窗")
    parser.add_argument("report", type=Path)
    parser.add_argument("--workspace", action="append", default=[], metavar="NAME=PATH")
    args = parser.parse_args()
    roots = dict(DEFAULT_ROOTS)
    for override in args.workspace:
        name, separator, path = override.partition("=")
        if not name or not separator or not path:
            parser.error("--workspace 需要 NAME=PATH")
        roots[name] = Path(path)
    publish(read_report(args.report), roots)


if __name__ == "__main__":
    main()
