"""Shared JSON decoding and workbench viewer rebuild."""

import io
import json
import os
import re

import pipeline
from .common import load_audit


def _json_objs(txt):
    """从模型输出中稳健抽取顶层 JSON 对象(raw_decode 顺序扫描, 支持 fields 嵌套)。"""
    dec = json.JSONDecoder()
    objs, pos = [], 0
    while True:
        i = (txt or "").find("{", pos)
        if i < 0:
            break
        try:
            obj, end = dec.raw_decode(txt, i)
            objs.append(obj)
            pos = end
        except Exception:
            pos = i + 1
    return objs


def rebuild_viewer(doc, out_root, *, use_unified=True, snapshot=None, destination=None):
    """按磁盘现有 merged+unified 重建 1:3 对照查看器(不重跑 unify/adapt, M3 标记保留)。
    src_dirs 口径同 pipeline.main: out 内 API 源=raw 下渠道 _api 目录名, out 外归档源=raw 下渠道目录。"""
    doc_dir = os.path.join(out_root, doc)
    with io.open(os.path.join(doc_dir, "merged.json"), encoding="utf-8") as fh:
        mj = json.load(fh)
    sizes = [(pg["w"], pg["h"]) for pg in mj["page_data"]]
    per_ch = {}
    src_dirs = {}
    for pg in mj["page_data"]:
        for ch, blks in (pg.get("channels") or {}).items():
            out_blks = []
            for b in blks:
                bb = dict(b)
                img = bb.get("img")
                if img and img.startswith("raw/"):
                    # merged.json 的 img 已带全前缀(raw/<dir>/images/...); 查看器模板还会再拼
                    # raw/<src_dir>/, 这里剥回引擎目录内相对路径, 与 pipeline.main 传参形态一致
                    parts = img.split("/", 2)
                    if len(parts) == 3:
                        src_dirs.setdefault(ch, parts[1])
                        bb["img"] = parts[2]
                out_blks.append(bb)
            per_ch.setdefault(ch, {})[pg["page"] - 1] = out_blks   # merged.json 页号 1 基, 查看器 0 基
    udir = os.path.join(doc_dir, "unified")
    upages = {}
    if use_unified and os.path.isdir(udir):
        for f in os.listdir(udir):
            m = re.match(r"page_(\d+)\.json$", f)
            if m:
                upages[int(m.group(1))] = json.load(
                    io.open(os.path.join(udir, f), encoding="utf-8")).get("unified", [])
    for ch in per_ch:
        if ch not in src_dirs:
            api = os.path.join(doc_dir, "raw", "%s_api" % ch)
            src_dirs[ch] = os.path.basename(api) if os.path.isdir(api) else ch
    fp = os.path.join(doc_dir, "viewer_compare.html")
    if snapshot is not None:
        meta, audit = snapshot
        if destination is None or os.path.normcase(os.path.realpath(destination)) == os.path.normcase(os.path.realpath(fp)):
            raise ValueError("预发布题录必须写到独立的查看器文件")
        if meta.get("doc") != doc or not meta.get("publish_id") or meta["publish_id"] != audit.get("publish_id"):
            raise ValueError("题录与审计的发布批次不一致")
    else:
        meta = None
        mfp = os.path.join(doc_dir, "metadata.json")
        if os.path.exists(mfp):
            try:
                with io.open(mfp, encoding="utf-8") as fh:
                    meta = json.load(fh)
            except (ValueError, OSError):
                meta = None
        audit = load_audit(doc_dir)
    options = {} if destination is None else {"destination": destination}
    nc = pipeline.build_compare_viewer(fp, "%s ｜ 1:3 渠道对照" % doc, sizes, per_ch,
                                       src_dirs, unified_pages=upages or None,
                                       unified_driven=bool(upages), meta=meta, audit=audit, **options)
    if destination is not None:
        return nc
    print("查看器重建 -> %s (%d 块, unified驱动=%s)" % (fp, nc, bool(upages)))
