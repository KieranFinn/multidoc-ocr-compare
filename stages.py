# -*- coding: utf-8 -*-
"""stages.py — 按阶段独立重跑(工作台二级菜单的执行端)。

工作台和命令行共用阶段注册表。执行器按固定顺序检查输入并运行所选阶段。
合跑时先跨页拼接（m3），再独立抽取实体（ner），最后由 layoutx_live 完成字段复核与发布。

用法:
  python stages.py list                        # 阶段表 + 当前文档可用性
  python stages.py <doc> m3,layoutx_live            # 只跑后链两段
  python stages.py <doc> all                   # 全链
  python stages.py <doc> all --pdf uploads/x.pdf
  python stages.py --batch a,b,c all --workers 5   # 5 篇并发(一篇一子进程)
"""
import io
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import workspaces

OUT = os.path.join(HERE, "out")
UP = os.path.join(HERE, "uploads")
# 工作区覆盖(2026-11-24 收敛口径, 三 CLI 共用 workspaces.resolve_ws_root):
#   --ws 显式值 > KCI_WS_ROOT 环境变量 > GUI 当前工作区(.gui_prefs.json) > 主库。
# 导入期只读环境变量(GUI 走显式 out_root 且不设此变量, 行为不变); --ws 与 prefs 缺省
# 只在 _main(CLI 入口)解析, 解析后调 _apply_ws 重指 OUT/UP。
WS = (os.environ.get("KCI_WS_ROOT") or "").replace("\\", "/")
if WS:
    OUT = os.path.join(WS, "out")
    UP = os.path.join(WS, "uploads")
CH = ("mineru", "dots", "paddle")
CH_ZH = {"mineru": "MinerU", "dots": "dots.ocr", "paddle": "PaddleOCR"}

CHILD_LOG_QUEUE_LIMIT = 256
LOG_LINE_LIMIT = 4096
_OVERFLOW_ALERT_LIMIT = 24
_LOG_LINE = re.compile(r"[^\r\n]+")
_RUN_ALERT = re.compile(
    r"^(?:\[pipeline\]\s*)?(?:\[阶段\] \S+ 警告:|\[(?:警告|错误|异常|日志)\]|"
    r"② (?:mineru|dots|paddle) 云端 API 失败|渠道\[[^\]]+\].*(?:失败|超时)|"
    r"(?:本地覆盖)?配置读取失败|batch \d+/\d+ 网络错误)"
)
STAGE_MILESTONE = re.compile(r"^\[阶段\] (acquire|merge|unify) 完成 (\d+)s (.+)$")


def is_log_alert(line):
    return bool(_RUN_ALERT.match(line.lstrip()))


def limit_log_line(line):
    return line if len(line) <= LOG_LINE_LIMIT else line[:LOG_LINE_LIMIT - 1] + "…"


# ---------- 产物探测(依赖判据的唯一来源) ----------

def _has(d, pattern=None):
    """目录下有(符合 pattern 的)文件。用 scandir 并显式关闭, 防 Windows 拖住句柄。"""
    if not os.path.isdir(d):
        return False
    with os.scandir(d) as it:
        if pattern is None:
            return any(True for _ in it)
        return any(pattern.match(e.name) for e in it if e.is_file())


_PAGE_RE = re.compile(r"page_\d+\.jpg$")
_MERGED_RE = re.compile(r"page_\d+\.json$")

ARTIFACTS = {
    "pages":   lambda dd: _has(os.path.join(dd, "pages"), _PAGE_RE),
    "raw":     lambda dd: any(_has(os.path.join(dd, "raw", c)) or _has(os.path.join(dd, "raw", c + "_api"))
                              for c in CH),
    "merged":  lambda dd: _has(os.path.join(dd, "merged"), _MERGED_RE),
    "unified": lambda dd: _has(os.path.join(dd, "unified"), _MERGED_RE),
    "metadata": lambda dd: os.path.isfile(os.path.join(dd, "metadata.json")),
    "ner":     lambda dd: os.path.isfile(os.path.join(
                   workspaces.entity_output(os.path.dirname(dd)), os.path.basename(dd), "ner_lite.json")),
}
ARTIFACT_ZH = {"pages": "页图 pages/*.jpg", "raw": "渠道原始产物 raw/<ch>",
               "merged": "合并产物 merged/", "unified": "归一化层 unified/",
               "metadata": "元数据 metadata.json", "ner": "实体产物 ner_lite.json"}


def _sizes(doc_dir):
    """页尺寸 [(w,h)]。按页号数值排序——merge_out 的磁盘兜底用字符串排序,
    page_10 会排到 page_2 前(11 页以上即错位), 这里显式给对的顺序。"""
    pages_dir = os.path.join(doc_dir, "pages")
    if not os.path.isdir(pages_dir):
        return []
    files = [f for f in os.listdir(pages_dir) if _PAGE_RE.match(f)]
    files.sort(key=lambda s: int(re.search(r"(\d+)", s).group(1)))
    from PIL import Image
    out = []
    for f in files:
        with Image.open(os.path.join(pages_dir, f)) as im:
            out.append(im.size)
    return out


def _read_json(fp):
    return json.load(io.open(fp, encoding="utf-8"))


# ---------- 各阶段实现 ----------

def _st_render(ctx):
    import pipeline
    sizes = pipeline.render_pages(ctx["pdf"], os.path.join(ctx["doc_dir"], "pages"))
    return "页图 %d 张" % len(sizes)


def _st_acquire(ctx):
    import pipeline
    from workbench_jobs import current
    session = current.get()
    job = session.job if session else {}
    pipeline.CFG = pipeline.ensure_cfg() if pipeline.CFG is None else pipeline.CFG
    pages_dir = os.path.join(ctx["doc_dir"], "pages")
    n_pages = len([f for f in os.listdir(pages_dir)
                   if f.startswith("page_") and f.endswith(".jpg")]) if os.path.isdir(pages_dir) else 0
    if "ocr_resume" in job:
        resume = job["ocr_resume"]
        if not session.pdf or session.pdf != resume["pdf_stamp"]:
            raise RuntimeError("取数期间原稿已变更，未执行后续阶段")
        src = dict(resume["sources"])
        for channel, source in list(src.items()):
            if source in ("API缓存", "API新获取") and not pipeline._cached_channel_dir(ctx["doc_dir"], channel, n_pages):
                ctx["log"]("[警告] %s 缓存已变更，标记待续跑" % channel)
                del src[channel]
        chans = dict(src)
        ctx["ocr_elapsed"] = resume["elapsed"]
    else:
        split = job.get("ocr_scheduling") == "independent"
        resolve = pipeline.local_channels if split else pipeline.fetch_channels
        chans, src = resolve(ctx["doc"], ctx["pdf"], ctx["doc_dir"], dict.fromkeys(CH), echo=ctx["log"],
                             workspace_root=os.path.dirname(os.path.abspath(ctx["out_root"])), n_pages=n_pages)
        if split:
            missing = [c for c in CH if not chans.get(c) and pipeline.provider_enabled(c)]
            if missing:
                if not session.pdf:
                    raise RuntimeError("未找到待取数原稿 PDF")
                pending = dict(channels=missing, n_pages=n_pages, sources=src, pdf_stamp=session.pdf)
                if "mineru" in missing:
                    # Native PDF readers stay in the isolated preparation process.
                    from metapy.document_language import mineru_language
                    meta = pipeline.CFG.get("mineru_api") or {}
                    if str(meta.get("model_version")).lower() != "mineru-html":
                        pending["language"] = mineru_language(ctx["pdf"], meta.get("language"))
                ctx["ocr_pending"] = pending
                return
    got = [c for c in CH if chans.get(c)]
    ctx["chans"] = chans
    ctx["log_details"] = {"ocr_sources": {c: src.get(c) for c in got}}
    if len(got) == len(CH) and all(src.get(c) == "API缓存" for c in got):
        return "已获取: 三路缓存"
    sources = ", ".join("%s(%s)" % (c, src.get(c, "?")) for c in got)
    return "已获取: %d/%d 路%s" % (len(got), len(CH), " · " + sources if sources else "")


def _st_merge(ctx):
    import merge_out
    sizes = ctx["sizes"] or _sizes(ctx["doc_dir"])
    if not sizes:
        raise RuntimeError("缺 pages/*.jpg, 无法确定页尺寸")
    info = merge_out.merge_doc(ctx["doc"], ctx["doc_dir"], sizes=sizes)
    ctx["sizes"] = sizes
    return "merged: %d 页 / %d 块" % (info["pages"], info["blocks"])


def _st_unify(ctx):
    import unify
    st = unify.unify_doc(ctx["doc"], ctx["out_root"])
    if st and st.get("pages", 1):
        metrics = st["metrics"]
        low_coverage = metrics["coverage"] < unify.COVERAGE_TARGET
        high_orphan_rate = metrics["orphan_rate"] > unify.ORPHAN_RATE_TARGET
        warnings = []
        if low_coverage:
            warnings.append("映射覆盖率 %.2f%%（目标 ≥ %g%%）" %
                            (metrics["coverage"] * 100, unify.COVERAGE_TARGET * 100))
        if high_orphan_rate:
            warnings.append("未对齐块 %.2f%%（目标 ≤ %g%%）" %
                            (metrics["orphan_rate"] * 100, unify.ORPHAN_RATE_TARGET * 100))
        if warnings:
            ctx["log_details"] = {"quality_warning": " · ".join(warnings)}
        coverage_target = ("（目标 ≥ %g%%）" % (unify.COVERAGE_TARGET * 100)
                           if low_coverage else "")
        orphan_target = ("，目标 ≤ %g%%" % (unify.ORPHAN_RATE_TARGET * 100)
                         if high_orphan_rate else "")
        return "映射覆盖率 %.2f%%%s · 一对一 %.2f%% · 未对齐 %d 组（%.2f%%%s）" % (
            metrics["coverage"] * 100, coverage_target, metrics["one_to_one"] * 100,
            len(st["orphans"]), metrics["orphan_rate"] * 100, orphan_target)
    raise RuntimeError("本轮没有生成可用的归一化层")


def _st_m3(ctx):
    from metapy.m3 import m3_doc

    m3_doc(ctx["doc"], ctx["out_root"])
    return "m3 完成"


def _job_llm(ctx):
    """Use one channel snapshot for the two prompts. Never put it in log_details."""
    if ctx.get("review_llm") is None:
        import pipeline
        # 加载失败时也锁定空配置。后续元数据仍可在本地抽取并判分。
        ctx["review_llm"] = {}
        ctx["review_llm"] = pipeline.load_cfg().get("llm") or {}
    return ctx["review_llm"]


def _st_ner(ctx):
    import ner_lite
    cfg = _job_llm(ctx)
    if not ner_lite.has_configured_channel(cfg):
        raise RuntimeError("NER 未配置可用渠道或凭证")
    model = ner_lite.make_model(cfg)
    product, audit = ner_lite.run_doc(ctx["doc"], model, echo=ctx["log"],
                                out_root=ctx["out_root"])
    ner_root = workspaces.entity_output(ctx["out_root"])
    ner_lite.write_outputs(ctx["doc"], product, audit, dst=ner_root)
    # 组合运行时，等待本轮元数据发布。不能提前改写上一版或污染首次发布的备份。
    if ACTIVE_METADATA_ID not in ctx.get("requested_stages", ()):
        import final_output
        final_output.sync_metadata(ctx["doc"], ctx["out_root"])
    c = audit["counts"]
    if c["errors_network"]:
        raise RuntimeError("实体抽取有 %d 批网络错误，已保留可用实体" % c["errors_network"])
    if c.get("dropped_parse_fail") and not product["records"]:
        raise RuntimeError("实体回复无法解析，未获得有效实体")
    return "提名 %d 准入 %d 记录 %d (丢弃 anchor_miss %d)" % (
        c["nominations"], c["admitted"], c["records"], c["dropped_anchor_miss"])


def _st_viewer(ctx):
    from metapy.llmrep import rebuild_viewer
    rebuild_viewer(ctx["doc"], ctx["out_root"])
    return "viewer_compare.html 已重建"


# ---------- 阶段表 ----------

STAGES = [
    # id, 分组, 名称, 说明, 依赖产物, 需 PDF
    ("render",  "① 取数", "页图渲染",     "PDF → pages/page_N.jpg",        (), True),
    ("acquire", "① 取数", "渠道获取",     "API/缓存/inbox 取三渠道原始产物",  (), True),
    ("merge",   "② 归一", "渠道适配与合并", "raw/ → merged/ + merged.json", ("pages", "raw"), False),
    ("unify",   "② 归一", "归一化层",     "merged/ → unified/",            ("merged",), False),
    ("m3",      "③ 提取", "跨页拼接", "unified 跨页块拼接(会写回)", ("unified",), False),
    ("ner",     "③ 提取", "实体抽取", "先从正文单独提取实体，需配置大模型", ("unified",), False),
    ("layoutx_live", "③ 提取", "layoutx 元数据", "按语种筛查字段疑点，可独立启用 AI 复核", ("unified", "merged"), False),
    ("viewer",  "④ 呈现", "对照查看器", "viewer_compare.html 重建",     ("merged",), False),
]

BY_ID = {s[0]: s for s in STAGES}
ACTIVE_METADATA_ID = "layoutx_live"
ORDER = [s[0] for s in STAGES]
POST_IDS = tuple(s for s in ORDER if s in ("m3", "ner", ACTIVE_METADATA_ID))
META_IDS = tuple(s for s in POST_IDS if s != "ner")
# 收敛链: 只重跑“会改 metadata/查看器”的后段。取数(render/acquire)、渠道适配与合并、
# LLM实体(ner)都不是规则收敛的必要输入; 默认快速重跑走这条, 需要补渠道时再显式勾选全链。
LEAN_IDS = list(META_IDS) + ["viewer"]


def _stage_missing(sid, dd, have, pdf=None):
    miss = [ARTIFACT_ZH[r] for r in BY_ID[sid][4] if not have.get(r)]
    if BY_ID[sid][5] and not pdf:
        miss.append("uploads/%s.pdf" % os.path.basename(dd))
    return miss

def extract_layoutx_candidate(doc, out_root, dest, *, field_review=None, review_llm=None,
                              classifier_only=False):
    """Compute the workbench candidate from current OCR without activating it."""
    import layoutx.compare  # Sets the direct-script imports used by layoutx.extract.
    import layoutx.extract as lx
    import layoutx.extended as lx_extended
    import layoutx.fingerprint as lxf

    if os.path.normcase(os.path.realpath(dest)) == os.path.normcase(os.path.realpath(out_root)):
        raise ValueError("layoutx 输入与输出根目录重合")
    # Route using the same body-language test as the workbench, in the current
    # document's OCR directory. Do not consult the evaluation or document list.
    import qc
    from metapy.document_language import CODES
    root = os.path.dirname(os.path.abspath(out_root))
    article = os.path.join(out_root, doc)
    pdf_path = os.path.join(root, "uploads", doc + ".pdf")
    language = CODES.get(qc._body_stats(doc, article, cache=False)[1], "unknown")
    if classifier_only and field_review is not None:
        # Recheck the actual OCR after stitching. A selection can be stale or
        # originate from a desktop version that did not yet gate the button.
        from localblocks.fieldgate import model_available
        if not model_available(language):
            field_review = None if language == "ko" else False
    if (os.path.basename(os.path.abspath(out_root)).lower() == "out"
            and os.path.isfile(pdf_path) and language == "ko"):
        from localblocks.engine import extract_one
        # Direct comparisons stay offline. The publishing stage supplies the job's explicit LLM choice.
        capture = None
        if field_review is not None:
            from localblocks.fieldgate.review import Review
            # Separate headings, summary spans and reference checks in the efficient review path.
            capture = Review(enabled=field_review, llm=review_llm, profile="efficient", pdf_path=pdf_path)
        meta, decision, _, audit = extract_one(
            root, doc, workspace=True, include_input=True,
            on_evidence=capture.capture if capture is not None else None)
        if capture is not None:
            meta = capture.finish(meta, audit)
            if "fieldgate" in audit:
                audit["fieldgate"]["language"] = language
        audit["source_only"] = {"inputs": ["pdf", "ocr"], "sha256": decision["source"],
                                "version": decision["version"]}
        audit["localblocks"] = decision
        target = os.path.join(dest, doc)
        lx_extended._write(target, meta)
        lx_extended._replace_bytes(os.path.join(target, "metadata_audit.json"),
                                   json.dumps(audit, ensure_ascii=False, indent=1, allow_nan=False).encode("utf-8"))
        return audit["source_fingerprint"], meta
    lx.configure(out_root, dest)
    lxf.configure(out_root)

    # 工作台的画像必须来自当前工作区的当前页面：预生成的 fingerprints.jsonl
    # 只按 doc 索引、没有输入版本校验，缓存里的 bylines/title 可能是上一版页面
    # 的旧候选（题名刷新后署名未同步时尤其明显）。这里按本轮 unified 现场算一份，
    # 保证 title/bylines 与当前页面一致；独立 CLI 的 --fingerprints 是另一条
    # 显式路径，仍照常读取它指定的文件。
    fp = lxf.fingerprint(doc)

    with io.open(os.path.join(HERE, "layoutx", "clusters.json"), encoding="utf-8") as fh:
        clusters = json.load(fh)["cluster_list"]
    meta = lx.extract(fp, clusters)
    options = {}
    if field_review is not None:
        from functools import partial
        from localblocks.fieldgate.multilingual import finish
        options["field_reviewer"] = partial(finish, article=article, pdf_path=pdf_path,
                                            language=language, llm=review_llm,
                                            enabled=field_review is True)
    return fp, lx_extended.complete_metadata(doc, dest, meta, out_root, workbench=True, **options)


def _st_layoutx(ctx):
    import layoutx.extended as lx_extended
    from workbench_jobs import signature

    doc = ctx["doc"]
    out_root = os.path.abspath(ctx["out_root"])
    ws_root = os.path.dirname(out_root)
    dest = workspaces.layout_mirror(out_root)
    online = ctx["field_review"]
    # An editor can save an authoritative correction while the external model runs.
    # Do not publish a candidate derived from an older OCR or review snapshot.
    def source_state():
        return tuple(signature(os.path.join(out_root, doc, name))
                     for name in ("metadata.json", "metadata_audit.json", "unified"))

    original = source_state() if online else None
    _, meta = extract_layoutx_candidate(doc, out_root, dest, field_review=online,
                                       review_llm=_job_llm(ctx) if online else None,
                                       classifier_only=ctx.get("classifier_only", False))
    audit = lx_extended.load_audit(os.path.join(dest, doc))
    guard = audit.get("ref_yield_guard") or {}
    if guard.get("state") in ("RED", "AMBER"):
        ctx["warn"] = "ref_yield_guard=%s: %s" % (guard["state"], guard.get("reason") or "")

    review = audit.get("fieldgate")
    if review:
        from metapy.document_language import LABELS
        info = {k: review.get(k, []) for k in ("requested", "sent", "changed")}
        info["status"] = review["status"]
        info["language"] = LABELS.get(review.get("language"), "未知")
        info["reason"] = review.get("reason")
        info["manual"] = [f for f, row in review.get("log", {}).items()
                          if row.get("reason") == "printed_conflict"]
        parts = review.get("transport", {}).get("parts", [])
        if parts:
            info["requests"] = len(parts)
            info["heading"] = [f for part in parts if part["context"] == "heading" for f in part["fields"]]
        info["printed_byline"] = review.get("printed_byline", {}).get("changed", [])
        info["rejected"] = [f for f, v in review.get("log", {}).items()
                            if v["status"] in ("rejected", "partial", "no_response", "defer")
                            or v.get("relation_error")]
        ctx.setdefault("log_details", {})["fieldgate"] = info
        ctx["log"]("字段复核 %s · %s · 待审 %d · 送审 %d · 修改 %d" %
                   (info["language"], info["status"], len(info["requested"]), len(info["sent"]),
                    len(info["changed"])))
        if parts:
            ctx["log"]("独立复核共 %d 次请求 · 使用局部题头 %d 项" % (len(parts), len(info["heading"])))
        if info["printed_byline"]:
            ctx["log"]("原刊署名核对已更新 " + ", ".join(info["printed_byline"]))
        if info["status"] not in ("received", "not_required", "local_only") or (
                info["status"] == "received" and info["rejected"]):
            failure = ", ".join(info["rejected"]) or info["status"]
            if info["manual"]:
                notice = "原刊与 OCR 有分歧，已保留原值，请人工核对（%s）" % failure
            else:
                notice = "字段复核未完成，未采纳未通过的 AI 答复（%s）" % failure
            ctx["warn"] = " · ".join(filter(None, (ctx.get("warn"), notice)))
    if online and original != source_state():
        raise RuntimeError("复核期间原文或元数据已更新，本次候选未发布")
    lx_extended.publish_active(doc, out_root, dest, meta)
    import final_output
    final_output.sync_metadata(doc, out_root)
    # 已存在的 HTML 是正式元数据的派生产物。只跑元数据也须刷新其中的题录，
    # 复用磁盘上的 OCR 和版面数据。显式选择查看器时由最后的查看器阶段生成。
    if ("viewer" not in ctx.get("requested_stages", ()) and
            os.path.isfile(os.path.join(out_root, doc, "viewer_compare.html"))):
        try:
            from metapy.llmrep import rebuild_viewer

            rebuild_viewer(doc, out_root)
            ctx.setdefault("log_details", {})["viewer_refreshed"] = True
        except (OSError, ValueError, KeyError) as exc:
            ctx["warn"] = " · ".join(filter(None, (ctx.get("warn"), f"查看器刷新失败：{exc}")))
    return "layoutx → %s/%s/metadata.json" % (
        os.path.relpath(out_root, ws_root).replace(os.sep, "/"), doc)


RUNNERS = {
    "render": _st_render, "acquire": _st_acquire,
    "merge": _st_merge, "unify": _st_unify, "ner": _st_ner,
    "viewer": _st_viewer,
    "m3": _st_m3,
    ACTIVE_METADATA_ID: _st_layoutx,
}

PRESETS = [
    ("全链", list(ORDER)),
    ("收敛链(元数据+呈现,不取数/不跑NER)", list(LEAN_IDS)),
    ("只后链(实体→元数据)", list(POST_IDS)),
    ("只重建对照证据", ["viewer"]),
    ("只归一化及以下", ["merge", "unify"]),
]
# CLI 的全链包含实体。桌面勾选由 GUI 自行初始化。
DEFAULT_IDS = list(ORDER)


def _check_registry():
    """Validate registered runners before executing any stage."""
    miss = [s for s in ORDER if s not in RUNNERS]
    if miss:
        raise RuntimeError("阶段缺执行函数: %s" % ", ".join(miss))


def doc_dir_of(doc, out_root=None):
    return os.path.join(out_root or OUT, doc)


def _apply_ws(root):
    """CLI --ws 应用: 重指 WS/OUT/UP。GUI 路径从不调用(走显式 out_root)。
    WS 键斜杠归一为正斜杠——台账环比按字符串相等, 环境变量(手敲正斜杠)与
    resolve 的 abspath(反斜杠)必须是同一个键。"""
    global WS, OUT, UP
    WS = root.replace("\\", "/")
    OUT = os.path.join(root, "out") if root else os.path.join(HERE, "out")
    UP = os.path.join(root, "uploads") if root else os.path.join(HERE, "uploads")


def availability(doc, out_root=None):
    """{id: (可跑, 缺什么)}——GUI 置灰与 CLI 拒跑共用同一判据。"""
    dd = doc_dir_of(doc, out_root)
    have = {k: bool(f(dd)) for k, f in ARTIFACTS.items()}
    res = {}
    for sid in ORDER:
        need_pdf = BY_ID[sid][5]
        pdf = _find_pdf(doc, out_root) if need_pdf else None
        miss = _stage_missing(sid, dd, have, pdf)
        res[sid] = (not miss, miss, pdf)
    return res


def _find_pdf(doc, out_root=None):
    uploads = os.path.join(os.path.dirname(os.path.abspath(out_root)), "uploads") if out_root else UP
    if os.path.isdir(uploads):
        for f in sorted(os.listdir(uploads)):
            if f.lower().endswith(".pdf") and re.sub(r"\.pdf$", "", f, flags=re.I) == doc:
                return os.path.join(uploads, f)
    return None


def plan(ids, doc, out_root=None):
    """当前产物快照下的 (按序 id 列表, 错误列表)，供菜单和命令行预览。"""
    avail = availability(doc, out_root)
    bad_meta = [i for i in ids if i not in BY_ID]
    ordered = [i for i in ORDER if i in set(ids)]
    errs, ok = [], []
    for i in ordered:
        miss = avail[i][1]
        if miss:
            errs.append("%s(%s): 缺 %s" % (i, BY_ID[i][2], "、".join(miss)))
        else:
            ok.append(i)
    errs.extend("未知阶段: %s" % i for i in bad_meta)
    return ok, errs


def run(doc, ids, pdf=None, out_root=None, log=print, *, review_llm=None, field_review=None):
    """按序执行所选阶段。返回 {"doc","results","ok"}。

    results[stage] = {"ok":bool, "skipped":bool, "msg":str, "elapsed":int}
    每段执行前重新检查依赖，因此本阶段新生成的产物可供下一段立即使用。
    依赖缺失或上游失败即停。实体不是字段抽取的输入，合跑时实体失败仍继续复核和发布。
    """
    out_root = out_root or OUT
    dd = doc_dir_of(doc, out_root)
    _check_registry()
    ids = list(ids)
    todo = [i for i in ORDER if i in set(ids)]
    unknown = [i for i in ids if i not in BY_ID]
    results = {}
    if unknown:
        for sid in unknown:
            log("[阶段] 拒绝 未知阶段: " + sid)
        return {"doc": doc, "results": results, "ok": False,
                "error": "未知阶段: " + ", ".join(unknown)}
    if not todo:
        return {"doc": doc, "results": results, "ok": False, "error": "无可执行阶段: 未选择"}
    from workbench_jobs import current
    session = current.get()
    if session:
        todo = session.plan(todo)
        if not todo:
            return {"doc": doc, "results": {}, "ok": True}
    pdf = pdf or _find_pdf(doc, out_root)
    # Legacy callers may omit the option. Freeze it before NER loads any shared configuration.
    # Desktop jobs and automatic NER never opt in to unclassified review.
    classifier_only = field_review is None or session is not None
    if field_review is None:
        field_review = review_llm is not None or "ner" in todo
    ctx = {"doc": doc, "doc_dir": dd, "out_root": out_root, "pdf": pdf,
           "field_review": field_review is True, "classifier_only": classifier_only,
           "log": log, "sizes": _sizes(dd) if ARTIFACTS["pages"](dd) else [],
           "requested_stages": todo, "review_llm": review_llm}
    for pos, sid in enumerate(todo):
        have = {k: bool(f(dd)) for k, f in ARTIFACTS.items()}
        miss = _stage_missing(sid, dd, have, pdf)
        if miss:
            error = "%s(%s): 缺 %s" % (sid, BY_ID[sid][2], "、".join(miss))
            log("[阶段] 拒绝 " + error)
            results[sid] = {"ok": False, "skipped": False, "elapsed": 0, "msg": error}
            for rest in todo[pos + 1:]:
                results[rest] = {"ok": False, "skipped": True, "elapsed": 0,
                                 "msg": "上游 %s 缺依赖" % sid}
            return {"doc": doc, "results": results, "ok": False, "error": error}
        t0 = time.time()
        log("[阶段] %s %s …" % (sid, BY_ID[sid][2]))
        ctx.pop("warn", None)
        ctx.pop("log_details", None)
        try:
            if session:
                session.stage = sid
            msg = RUNNERS[sid](ctx) or ""
            if sid == "acquire" and "ocr_pending" in ctx:
                # No checkpoint, merge or user-visible completion until all providers have settled.
                pending = dict(ctx["ocr_pending"], remaining=todo[pos:], started=t0)
                return {"doc": doc, "results": results, "ok": True, "ocr_pending": pending}
            if session:
                session.mark(sid, ctx)
            el = int(time.time() - t0)
            if sid == "acquire":
                el += ctx.get("ocr_elapsed", 0)
            results[sid] = {"ok": True, "skipped": False, "msg": msg, "elapsed": el}
            if ctx.get("log_details"):
                results[sid]["log_details"] = ctx["log_details"]
            if ctx.get("warn"):
                results[sid]["warn"] = ctx["warn"]
                log("[阶段] %s 警告: %s" % (sid, ctx["warn"]))
            log("[阶段] %s 完成 %ds %s" % (sid, el, msg))
        except Exception as e:
            el = int(time.time() - t0)
            results[sid] = {"ok": False, "skipped": False, "msg": str(e)[:200], "elapsed": el}
            log("[阶段] %s 失败 %ds: %s" % (sid, el, str(e)[:160]))
            if sid == "ner" and ACTIVE_METADATA_ID in todo:
                continue
            for rest in todo[pos + 1:]:
                results[rest] = {"ok": False, "skipped": True, "elapsed": 0,
                                 "msg": "上游 %s 失败" % sid}
            return {"doc": doc, "results": results, "ok": False, "error": str(e)[:200]}
    if "ner" in results and not results["ner"]["ok"]:
        return {"doc": doc, "results": results, "ok": False, "error": results["ner"]["msg"]}
    return {"doc": doc, "results": results, "ok": True}


# ---------- 并发: 一篇一进程 ----------
#
# 为什么是进程而不是线程(2026-11-13):
#   阶段里 CPU 密集段(refs 正则、unify 的 dice 矩阵、md2html)在 GIL 下线程并发等于没并发;
#   更麻烦的是**全局污染**: pipeline.log 是模块级函数(被 GUI 猴补丁替换过), pipeline.CFG 是
#   模块级配置 —— 多线程跑不同文档时日志会串台、配置会互相看见。进程隔离一次解决两件事,
#   顺带让"改了抽取器代码不用重启 GUI"变成天然成立(每个子进程新 import)。
#
# 为什么必须带闸(见 crossproc.py):
#   并发的代价不在本机, 在 LLM/渠道 API 这些共享且失败静默的外部资源上。


def _child_entry(job, log_pipe, result_pipe, out_root):
    """子进程体: 日志经有界缓冲发送，阶段结果走单独的管道。

    必须模块顶层 —— Windows 用 spawn, 子进程要重新 import 本模块再反序列化入口。
    """
    import sys as _sys
    from queue import Empty, Full, Queue
    from threading import Event, Lock, Thread

    doc = job["doc"]
    logs = Queue(maxsize=CHILD_LOG_QUEUE_LIMIT)
    finished = Event()
    overflow_lock = Lock()
    overflow_alerts = []
    omitted = omitted_alerts = 0

    def note_overflow(line):
        nonlocal omitted, omitted_alerts
        with overflow_lock:
            if is_log_alert(line):
                if len(overflow_alerts) < _OVERFLOW_ALERT_LIMIT:
                    overflow_alerts.append(line)
                else:
                    omitted_alerts += 1
            else:
                omitted += 1

    def forward_logs():
        # 父进程读不动时只阻塞发送线程，文档处理仍可继续。
        try:
            while True:
                try:
                    line = logs.get(timeout=0.05)
                except Empty:
                    if finished.is_set():
                        return
                    continue
                if line is None:
                    return
                log_pipe.send(line)
        except (OSError, EOFError):
            pass
        finally:
            log_pipe.close()

    sender = Thread(target=forward_logs, daemon=True)
    sender.start()

    class _W(io.TextIOBase):
        def write(self, s):
            text = str(s)
            for match in _LOG_LINE.finditer(text):
                start, end = match.span()
                line = limit_log_line(text[start:min(end, start + LOG_LINE_LIMIT + 1)])
                if line.strip():
                    try:
                        logs.put_nowait(line)
                    except Full:
                        note_overflow(line)
            return len(s)
        def flush(self):
            pass

    _sys.stdout = _sys.stderr = _W()
    try:
        import pipeline
        pipeline.log = lambda *a: _sys.stdout.write(
            "[pipeline] " + " ".join(str(x) for x in a) + "\n")
    except Exception:
        pass
    res = {"doc": doc, "results": {}, "ok": False, "error": ""}
    try:
        from workbench_jobs import scope
        with scope(out_root, job) as session:
            res = run(doc, job["ids"], pdf=job.get("pdf"), out_root=out_root,
                      field_review=job.get("field_review"),
                      log=lambda s: _sys.stdout.write(str(s) + "\n"))
            if session:
                res.update(feedback=session.feedback, resumed=session.skipped, incomplete=session.missing)
    except BaseException as e:            # 子进程里任何异常都要变成结果, 不许静默消失
        res = {"doc": doc, "results": {}, "ok": False,
               "error": "%s: %s" % (type(e).__name__, str(e)[:200])}
    finished.set()
    try:
        logs.put_nowait(None)
    except Full:
        pass
    sender.join(timeout=0.5)
    while True:
        try:
            line = logs.get_nowait()
        except Empty:
            break
        if line is not None:
            note_overflow(line)
    try:
        result_pipe.send((res, overflow_alerts, omitted, omitted_alerts))
    except (OSError, EOFError):
        pass
    finally:
        result_pipe.close()


def needs_signal_review(result):
    stages_run = result.get("results") or {}
    return any((stages_run.get(stage) or {}).get("ok") for stage in (ACTIVE_METADATA_ID, "ner"))


def review_layout_signals(out_root, docs, log=print, *, quiet=False):
    if not docs:
        return
    from layoutx import adaptation_signals
    try:
        result = adaptation_signals.review_batch(out_root, docs)
    except Exception as exc:
        log("[复核] 信号汇总失败，可用 stages.py review 补跑: %s" % exc)
        return
    if not quiet or result["upserts"] or result["removed"]:
        log("[复核] 已检查 %d 篇 · 写入 %d · 核销 %d" %
            (result["reviewed"], result["upserts"], result["removed"]))
    if result["errors"] or result["stale"]:
        log("[复核] %d 篇读取失败，%d 篇复核期间产物有更新，可用 stages.py review 补跑" %
            (len(result["errors"]), result["stale"]))


def run_batch(jobs, workers=5, log=print, out_root=None, *, review=True):
    """并发跑多篇(一篇一进程), 返回 {doc: result}。

    jobs  = [{"doc":..., "ids":[...], "pdf":... or None}, ...]
    workers 上限受 len(jobs) 约束; 任一子进程崩溃只影响它自己, 其余照跑(失败隔离)。
    日志顺序即到达顺序(多篇交错), 每行带 [doc] 前缀 —— 并发下"哪篇在说什么"比"顺序好看"重要。
    """
    import multiprocessing as mp
    from collections import deque
    from multiprocessing.connection import wait

    out_root = out_root or OUT
    jobs = list(jobs)
    results = {}
    if not jobs:
        return results
    workers = max(1, min(int(workers), len(jobs)))
    ctx = mp.get_context("spawn")
    pending = deque(jobs)              # pop(0) 会逐次搬移剩余元素; 批量上百篇时改用 deque
    running = {}
    readers = {}
    nlog = lambda d, s: log("[%s] %s" % (d, s) if workers > 1 else s)

    def _start(job):
        logs, log_pipe = ctx.Pipe(duplex=False)
        result, result_pipe = ctx.Pipe(duplex=False)
        try:
            p = ctx.Process(target=_child_entry, args=(job, log_pipe, result_pipe, out_root), daemon=False)
            p.start()
        except BaseException:
            logs.close()
            result.close()
            raise
        finally:
            log_pipe.close()
            result_pipe.close()
        doc = job["doc"]
        running[p] = (doc, logs, result)
        readers[logs] = (doc, False)
        readers[result] = (doc, True)

    def _receive(pipe):
        doc, is_result = readers[pipe]
        try:
            payload = pipe.recv()
        except (EOFError, OSError):
            readers.pop(pipe)
            pipe.close()
            return
        if not is_result:
            nlog(doc, payload)
            return
        results[doc], alerts, omitted, omitted_alerts = payload
        readers.pop(pipe)
        pipe.close()
        for alert in alerts:
            nlog(doc, alert)
        if omitted or omitted_alerts:
            nlog(doc, "[日志] 子进程队列已满，省略 %d 条明细、%d 条额外告警" % (omitted, omitted_alerts))

    try:
        while pending or running:
            while pending and len(running) < workers:
                _start(pending.popleft())
            ready = wait([*readers, *(p.sentinel for p in running)], timeout=0.3)
            for pipe in ready:
                if pipe in readers:
                    _receive(pipe)
            for p, (doc, logs, result) in list(running.items()):
                if not p.is_alive():
                    p.join()
                    for pipe in (logs, result):
                        # 发送端只属于已退出的子进程，读完会得到 EOF。
                        while pipe in readers:
                            _receive(pipe)
                    if doc not in results:
                        results[doc] = {"doc": doc, "results": {}, "ok": False,
                                        "error": "子进程异常退出(exitcode=%s)" % p.exitcode}
                    running.pop(p)
                    p.close()
    finally:
        for pipe in readers:
            pipe.close()
        for p in running:   # Ctrl-C / 上层异常: 不留孤儿进程
            try:
                p.terminate()
            except Exception:
                pass
    if review:
        review_layout_signals(out_root, [doc for doc, result in results.items()
                                         if needs_signal_review(result)], log)
    return {j["doc"]: results.get(j["doc"], {"doc": j["doc"], "results": {}, "ok": False,
                                             "error": "无结果返回"}) for j in jobs}


def run_one_child(job, log=print, out_root=None):
    """单篇也走子进程(与批量同一实现): GUI 用它做并发的工作单元。"""
    return run_batch([job], workers=1, log=log, out_root=out_root, review=False)[job["doc"]]


# ---------- CLI ----------

def _main(argv):
    """工作台命令行入口。

        python stages.py list [doc]                 阶段表 + 该文档哪些能跑
        python stages.py <doc> <stage[,stage...]>   跑阶段(旧语法, 保持不变)
        python stages.py --batch a,b,c <stage|all> [--workers N]   多篇并发
        python stages.py archive add|list|check|restore|export
        python stages.py audit [doc] [--html f]     字段值后验
        python stages.py serve                     起浏览器工作台
        python stages.py ui                        起桌面工作台
    """
    ws_val = None
    if "--ws" in argv:
        i = argv.index("--ws")
        if i + 1 >= len(argv):
            print("--ws 需要一个工作区名或路径")
            return 2
        ws_val = argv[i + 1]
        del argv[i:i + 2]
    if argv and argv[0] in ("serve", "web") and ws_val is None and not os.environ.get("KCI_WS_ROOT"):
        ws_val = "main"
    try:
        _root, _name, _src = workspaces.resolve_ws_root(explicit=ws_val, here=HERE)
    except ValueError as e:
        print(str(e))
        return 2
    _apply_ws(_root)
    ws = workspaces.custom_workspace(_root) if _root else workspaces.get_workspace(HERE)
    if ws_val is not None or _root:
        print("[工作区] %s (%s) · 来源 %s" % (_name, _root or os.path.join(HERE), _src))

    if not argv or argv[0] in ("list", "-l"):
        doc = argv[1] if len(argv) > 1 else None
        avail = availability(doc) if doc else {}
        available_stages = set(ORDER)
        for sid, group, label, hint, req, npdf in STAGES:
            if sid not in available_stages:
                continue
            flag = ""
            if doc:
                ok, miss, _ = avail[sid]
                flag = "  ✔" if ok else "  ✘ 缺 " + "、".join(miss)
            print("%-8s %-10s %-14s %s%s" % (sid, group, label, hint, flag))
        if not doc:
            print("\n用法: python stages.py <doc> <stage[,stage...]|all> [--pdf x.pdf]")
            print("      python stages.py --batch doc1,doc2,... <stage|all> [--workers 5]")
            print("      python stages.py archive <add|list|check|restore|export> ...")
            print("      python stages.py audit [doc] [--all] [--html 报告.html]")
            print("      python stages.py review <doc ...|--all>")
            print("      python stages.py serve | ui")
            print("文档: 归档/后验/UI 都由本入口转派, 不必再记其它脚本名。")
            print("预设: " + "; ".join("%s=%s" % (n, ",".join(ids)) for n, ids in PRESETS))
        return 0

    workers = 1
    if "--workers" in argv:
        i = argv.index("--workers")
        try:
            workers = max(1, int(argv[i + 1]))
        except (IndexError, ValueError):
            print("--workers 需要一个整数"); return 2
        del argv[i:i + 2]

    # 并发批量: 篇与篇之间互不依赖, 各写自己的 out/<doc>/, 因此可以同时跑。
    # 单篇仍走原路径(同进程), 批量才起子进程 —— 不为一次跑一篇付进程启动开销。
    # (GUI 的批量任务按钮不受此分支管: 那边统一经 run_one_child 起子进程, 见 gui.py 调用点。)
    if argv and argv[0] in ("--batch", "-b"):
        if len(argv) < 2:
            print("用法: python stages.py --batch doc1,doc2,... [all|阶段列表] [--workers 5]")
            return 2
        docs = [x for x in re.split(r"[,\s]+", argv[1]) if x]
        spec = argv[2] if len(argv) > 2 and not str(argv[2]).startswith("-") else "all"
        ids = ORDER if spec == "all" else [x.strip() for x in spec.split(",") if x.strip()]
        import archive
        jobs, skipped = [], []
        for d in docs:
            if archive.is_archived(d, arch_root=ws.archive):
                skipped.append("%s(已归档)" % d)
                continue
            jobs.append({"doc": d, "ids": ids, "pdf": _find_pdf(d)})
        for s in skipped:
            print("[批量] 跳过 %s" % s)
        if not jobs:
            print("[批量] 无可执行文档"); return 2
        print("[批量] %d 篇 × %d 段 · 并发 %d" % (len(jobs), len(ids), min(workers, len(jobs))))
        t0 = time.time()
        res = run_batch(jobs, workers=workers, log=lambda s: print(s))
        wall = time.time() - t0
        seq = sum(sum(int(v.get("elapsed") or 0) for v in ((r.get("results") or {}).values()))
                  for r in res.values())
        print("\n===== 汇总: 墙钟 %.0fs · 各篇阶段耗时合计 %ds · 并发 %d =====" % (
            wall, seq, min(workers, len(jobs))))
        for j in jobs:
            r = res.get(j["doc"]) or {}
            st = (r.get("results") or {})
            nok = sum(1 for v in st.values() if v.get("ok"))
            print("%-24s %s  %d/%d 段%s" % (
                j["doc"], "OK  " if r.get("ok") else "FAIL", nok, len(st),
                ("  " + str(r.get("error"))[:80]) if r.get("error") else ""))
        return 0 if all((res.get(j["doc"]) or {}).get("ok") for j in jobs) else 1

    app = argv[0]
    if app == "archive":
        import archive
        options = argv[1:]
        if options and options[0] in ("add", "list", "check", "restore", "export"):
            options = ["--" + options[0], *options[1:]]
        return archive._cli(options, out_root=ws.out, up_root=ws.uploads, arch_root=ws.archive)
    if app == "audit":
        from metapy import audit_value
        return audit_value._main(argv[1:], out_root=ws.out)
    if app == "review":
        from layoutx import adaptation_signals
        return adaptation_signals.review_cli(argv[1:], ws.out)
    if app in ("serve", "web"):
        if os.path.normcase(os.path.realpath(ws.root)) != os.path.normcase(os.path.realpath(HERE)):
            print("浏览器工作台只服务主库。外部工作区请用 stages.py --ws <工作区> ui。")
            return 2
        import subprocess, sys as _sys
        return subprocess.call([_sys.executable,
                                os.path.join(os.path.dirname(os.path.abspath(__file__)), "webapp.py")])
    if app in ("ui", "gui"):
        import subprocess, sys as _sys
        return subprocess.call([_sys.executable, os.path.join(HERE, "gui.py"),
                                "--workspace-root", ws.root])

    doc = argv[0]
    # 已归档的文档不该再从命令行重跑: 产物在 archive/ 里, 再跑一遍会在 out/ 分裂出一份同名产物,
    # 之后归档清单与工作台各有一份, 恢复时还会撞"目标已存在"。要重跑先 --restore。
    import archive
    if "--force" not in argv and archive.is_archived(doc, arch_root=ws.archive):
        print("拒绝: %s 已在归档中 (archive/%s)。\n"
              "  恢复: python stages.py --ws \"%s\" archive restore %s\n"
              "  或加 --force 强行重跑(会在 out/ 另生一份产物)"
              % (doc, doc, ws.root, doc))
        return 2
    spec = argv[1] if len(argv) > 1 else "all"
    ids = ORDER if spec == "all" else [x.strip() for x in spec.split(",") if x.strip()]
    pdf = None
    if "--pdf" in argv:
        pdf = argv[argv.index("--pdf") + 1]
    r = run(doc, ids, pdf=pdf, log=lambda s: print(s))
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    import sys
    sys.exit(_main(sys.argv[1:]))
