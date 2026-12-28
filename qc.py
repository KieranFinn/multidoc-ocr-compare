# -*- coding: utf-8 -*-
"""质检口径: 必抽项是否齐全(2026-11-12 用户定稿)。

缺任一项即 bad，列出缺项。俄、葡、法文档原文未列、核对标注和人工备注也计为未通过。
必抽: 标题/关键词/摘要/作者/机构/期刊/出版年/卷/期/页码/正文/参考文献;
引文句与脚注二存一即可; 科学数据集/基金/研究软件三类可选, 不参与判定。

本模块从 gui.py 抽出, 动机(2026-11-13): 归档需要在**搬走产物之前**把质检状态快照进索引,
但 archiving 是 CLI 也能跑的路径, 不能为此把 tkinter 拖进依赖链。
"""
import csv
import functools
import hashlib
import io
import json
import os
import re

__all__ = ["QC_REQUIRED", "QC_ONE_OF", "QC_GROUPS", "qc_of", "qc_cached", "body_ok",
           "language_of", "clear_cache", "source_status", "source_details", "with_manual_note"]

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "out")
from workspaces import entity_root

QC_REQUIRED = [("title", "标题"), ("keywords", "关键词"), ("abstract", "摘要"),
               ("authors", "作者"), ("affiliations", "机构"), ("journal", "期刊"),
               ("year", "出版年"), ("volume", "卷"), ("issue", "期"),
               ("pages", "页码"), ("references", "参考文献")]
QC_ONE_OF = (("citation_spans", "引文句"), ("footnote_refs", "脚注"))   # 二存一即可
QC_GROUPS = QC_REQUIRED + [("citations_or_footnotes", "引文句/脚注")]


@functools.lru_cache(maxsize=8192)
def _source_digest(path, mtime_ns, size):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _source_matches(doc, out_dir, meta):
    """An old negative check cannot certify a different PDF uploaded under the same ID."""
    from layoutx.ru.status import record
    detail = record(meta)
    if not detail or detail["doc"] != doc:
        return False
    path = os.path.join(os.path.dirname(os.path.abspath(out_dir)), "uploads", doc + ".pdf")
    try:
        st = os.stat(path)
        return _source_digest(path, st.st_mtime_ns, st.st_size) == detail["sha256"]
    except FileNotFoundError:
        # Archived output can be viewed without the original uploads directory.
        return True
    except OSError:
        return False


def source_status(meta, *, out_dir=None):
    """原文未列仍是必抽缺项。工作区清单和人工备注只参与质检，不回填元数据。"""
    if not (meta.get("ru_extraction") or meta.get("latin_extraction")):
        return {}
    from layoutx.ru.review import catalog_warnings, has_note
    from layoutx.ru.status import record, status
    detail = record(meta)
    states, absent = status(meta, QC_GROUPS)
    flags = detail.get("flags") if isinstance(detail.get("flags"), dict) else {}
    notes = ["原文未列" + "、".join(absent)] if absent else []
    warnings = [str(v or k) for k, v in flags.items()]
    pending = [label for k, label in QC_GROUPS if states[k] in ("review", "missing")]
    if pending:
        notes.append("待核对" + "、".join(pending))
        for k, label in QC_GROUPS:
            if states[k] == "missing":
                warnings.append(f"{label}未抽取到，缺少足以判定原文未列的证据，请复核原文。")
            elif states[k] == "review" and not flags.get(k):
                warnings.append(f"{label}的候选内容尚未核实，请复核原文。")
    if "article_body" in flags:
        notes.append("原件不完整，正文待核对")
    if any(k not in states and k != "article_body" for k in flags):
        notes.append("刊载信息需核对")
    manual = False
    if out_dir:
        try:
            manual = has_note(meta.get("doc"), out_dir)
            catalog = catalog_warnings(meta, out_dir) if detail else []
        except (OSError, TypeError, ValueError, csv.Error):
            catalog = ["无法读取工作区备注或采集清单，需核对。"]
        if catalog:
            notes.append("采集清单需核对")
            warnings.extend(catalog)
    return {"field_status": states, "source_absent": absent,
            "source_note": " ｜ ".join(notes), "source_warnings": warnings,
            "source_body_review": "article_body" in flags,
            "has_manual_note": manual}


_ANNOTATED = "有标注待核对"


def with_manual_note(result, note):
    """在返回新结果时合并最新人工标注，避免滞后的后台质检覆盖刚刚保存的备注。"""
    if not result or "has_manual_note" not in result:
        return result
    manual = bool(str(note or "").strip())
    issues = [v for v in result["issues"] if v != _ANNOTATED]
    if not issues and (manual or result.get("source_note") or result.get("source_warnings")
                       or result.get("special_type") or result.get("source_absent")):
        issues = [_ANNOTATED]
    if issues == result["issues"]:
        return result if manual == result["has_manual_note"] else dict(result, has_manual_note=manual)
    return dict(result, has_manual_note=manual, issues=issues, level="bad" if issues else "",
                label="✘ " + _ANNOTATED if issues else "✔")


def source_details(qr):
    qr = qr or {}
    return "\n".join([f"{k}  {v}" for k, v in (qr.get("source_absent") or {}).items()]
                     + list(qr.get("source_warnings") or []))

_BODY_CACHE = {}     # (doc, article directory) -> (summary signature, body ok, language)
_QC_RESULT_CACHE = {}  # (out_dir, ner_root, doc) -> (输入指纹, qc_of 结果)


def clear_cache(doc=None):
    if doc is None:
        _BODY_CACHE.clear()
        _QC_RESULT_CACHE.clear()
    else:
        for key in tuple(_BODY_CACHE):
            if key[0] == doc:
                _BODY_CACHE.pop(key, None)
        for ck in [k for k in _QC_RESULT_CACHE if k[2] == doc]:
            del _QC_RESULT_CACHE[ck]


def body_text_chars(blocks):
    """[公共判据·唯一实现] 正文总字符 = Text/Footnote 主读法长度和。
    qc(质检)/viewer(实体清单)/将来任何调用方共用本函数, 改判据只改这一处
    (2026-11-17 收敛: 此前 viewer.py:1391 手写同款公式, 靠注释人肉同步)。"""
    return sum(len((u.get("main_text") or "").strip()) for u in blocks
               if u.get("type") in ("Text", "Footnote"))


def affiliation_present(meta, org_entity_count=0):
    """[公共判据·唯一实现] 机构三源: affiliations ∪ authors[].affiliation ∪ org 实体。
    13563526 实证: 只查两处会漏第三处。调用方传入 org 实体计数(各自的数据源)。"""
    if meta.get("affiliations"):
        return True
    if any(isinstance(a, dict) and str(a.get("affiliation") or "").strip()
           for a in (meta.get("authors") or [])):
        return True
    return bool(org_entity_count)


def _body_stats(doc, dd, *, cache=True):
    """Count body length as before. Only non-reference body text selects the review language."""
    from metapy.document_language import BodyLanguage, LABELS

    key = (doc, os.path.normcase(os.path.realpath(dd)))
    sp = os.path.join(dd, "unified", "_unified_summary.json")
    try:
        st = os.stat(sp)
        stamp = st.st_mtime_ns, st.st_size
    except OSError:
        stamp = None
    hit = _BODY_CACHE.get(key) if cache and stamp else None
    if hit and hit[0] == stamp:
        return hit[1], hit[2]
    body = BodyLanguage()
    total, udir = 0, os.path.join(dd, "unified")
    if os.path.isdir(udir):
        for f in os.listdir(udir):
            if not re.match(r"page_\d+\.json$", f):
                continue
            try:
                with io.open(os.path.join(udir, f), encoding="utf-8") as fh:
                    j = json.load(fh)
            except Exception:
                continue
            total += body_text_chars(j.get("unified") or [])
            if not j.get("in_ref"):
                body.add("\n".join(u.get("main_text") or "" for u in j.get("unified") or []
                                   if u.get("type") == "Text"
                                   and (u.get("cross_page") or {}).get("role") != "head"))
    lang = LABELS[body.code()]
    ok = total >= 500
    if cache and stamp:
        _BODY_CACHE[key] = (stamp, ok, lang)
    return ok, lang


def language_of(doc, dd):
    """按非参考文献页的正文判定文章主语种。"""
    return _body_stats(doc, dd)[1]


def body_ok(doc, dd):
    """与 viewer.py:1358 完全一致: unified 全篇 Text/Footnote 型块的 main_text 总字符 >= 500。"""
    return _body_stats(doc, dd)[0]


def _first_page_blocks(dd):
    fp = os.path.join(dd, "unified", "page_0.json")
    try:
        with io.open(fp, encoding="utf-8") as fh:
            page = json.load(fh)
    except (OSError, ValueError):
        return []
    return (page.get("unified") or []) if isinstance(page, dict) else []


_BOOK_REVIEW_HEAD = re.compile(
    r"(?i)(?:^|[\s\[(（<])(?:서\s*평|book\s+reviews?)(?=\s*\]|\s*$|\s|\))")
# 1124-F5: 书评首页常见"作者, 『书名』(城市: 出版社, 年)"著录, 旧口径只认四行标签,
# 13617053 整篇落空。只在首页有 서평/[서평]/book review 栏目时启用。
_BOOK_INLINE = re.compile(
    u"([가-힣]{2,4}(?:\\s*[·•]\\s*[가-힣]{2,4})+)\\s*,\\s*"
    u"『([^』]{2,80})』[\\s\\S]{0,80}?[:：]\\s*([^,)\\n]{2,60})\\s*[,)]\\s*"
    u"((?:19|20)\\d{2})")


def _book_review_heading(blocks):
    """首页栏目证据: 서평 / 서 평 / [서평] / Ⅲ. 서평 / book review(s)。
    正文里"서평을 쓴다"这类叙述后接助词, 不满足边界条件, 不会误判。"""
    for u in blocks[:12]:
        for ln in (u.get("main_text") or "").splitlines()[:3]:
            if _BOOK_REVIEW_HEAD.search(ln.strip()):
                return True
    return False


def _book_review(blocks):
    text = "\n".join(u.get("main_text") or "" for u in blocks)
    labels = (u"저자", u"출판사", u"출판연도", u"분량")
    if all(re.search(r"(?m)^\s*%s\s*[:：]" % re.escape(x), text) for x in labels):
        return True
    return _book_review_heading(blocks) and bool(_BOOK_INLINE.search(text))


_SPECIAL_HEADERS = (
    ("勘误", re.compile(r"^(?:correction|erratum|corrigendum|정정(?:\s*기사)?)(?:$|\s*[:：])", re.I)),
    ("卷首语", re.compile(r"^(?:권두언|편집자\s*(?:글|의\s*말)|editorial|editor['’]s note)$", re.I)),
    ("书评", re.compile(r"^서\s*평$|\[\s*서\s*평\s*\]|^book reviews?$", re.I)),
    ("特稿", re.compile(r"^special contribution(?:$|\s)|^특별\s*기고$", re.I)),
    ("现场论谈", re.compile(r"^현장\s*논단$")),
)
_ROUNDTABLE = re.compile(r"라운드\s*테이블.*지상\s*중계|\broundtable\b.*\btranscript\b", re.I)
_INTERVIEW_TITLE = re.compile(r"(?:^|[\s:：])인터뷰\s*$|^an interview with\b", re.I)


def _special_type(blocks, meta, book_review):
    """用首页栏目和题名识别类型，分类与质检字段缺失无关。"""
    headings = []
    labels = set()
    for block in blocks[:12]:
        kind = block.get("type")
        text = (block.get("main_text") or "").strip()
        if kind in ("Title", "Section-header"):
            headings.append(" ".join(text.split()))
        if kind in ("Title", "Section-header", "Page-header", "Text"):
            for line in text.splitlines()[:2]:
                line = line.strip().strip("[]〔〕【】").strip()
                for label, pattern in _SPECIAL_HEADERS:
                    if pattern.search(line):
                        labels.add(label)
    for key in ("title", "title_en"):
        value = meta.get(key)
        value = value.get("value") if isinstance(value, dict) else value
        if isinstance(value, str):
            headings.append(" ".join(value.split()))

    if "勘误" in labels:
        return "勘误"
    if any(_ROUNDTABLE.search(title) for title in headings):
        return "圆桌实录"
    if "现场论谈" in labels and any(_INTERVIEW_TITLE.search(title) for title in headings):
        return "访谈"
    if "卷首语" in labels or any(re.fullmatch(r".{0,45}\d\s*호\s*권두언", h) for h in headings):
        return "卷首语"
    if book_review or "书评" in labels or _book_review_heading(blocks) \
            or any(re.search(r"[』》]\s*서\s*평\*?$", h) for h in headings):
        return "书评"
    if any(re.search(r"(?:주년\s*기념사|^기념사)$", h) for h in headings):
        return "纪念致辞"
    return next((label for label in ("现场论谈", "特稿") if label in labels), "")


# 免卷白名单已移除(2026-11-25 用户拍板): 该刊 67 篇已按 KCI 著录批量回填卷期,
# 4 个工作区 novol 篇数均为 0 —— 第三档已是死代码。缺卷期一律照常报缺, 不再结构豁免。


def qc_of(doc, out_dir=None, ner_root=None, *, meta=None):
    """质检: 返回 issues/level/label，以及单独用于展示的 language 和 special_type。

    out_dir / ner_root 可覆盖(归档预览时传 archive/<doc>/out 之类);
    缺省走工作区, 与 GUI 表格里那一列同一份实现。
    """
    out_dir = out_dir or OUT
    ner_root = ner_root or entity_root(out_dir)
    dd = os.path.join(out_dir, doc)
    body_present, lang = _body_stats(doc, dd, cache=meta is None)
    miss = []
    mfp = os.path.join(dd, "metadata.json")
    if meta is not None:
        m = meta
    elif os.path.isfile(mfp):
        try:
            with io.open(mfp, encoding="utf-8") as fh:
                m = json.load(fh) or {}
        except Exception:
            return {"issues": ["metadata.json 解析失败"], "level": "bad",
                    "label": "\u2718 产物损坏", "language": lang}
    else:
        return {"issues": ["无 metadata.json"], "level": "bad",
                "label": "\u2718 无元数据", "language": lang}

    def _empty(v):
        if isinstance(v, dict):          # 单值字段形如 {"value":..., "confidence":...}
            v = v.get("value")
        return v is None or v == "" or v == [] or v == {}

    for key, zh in QC_REQUIRED:
        if _empty(m.get(key)):
            miss.append(zh)
    # 「期」的结构性豁免(2026-11-13, 用户拍板): 只认**出版社自己给的证据**——DOI 期位留空
    # (年..卷 / 年.卷.文号), 由 issue 阶段写成 confidence.source="volume_only"。
    # 这类刊物按通卷编号(每期递增一个卷号), 期号在原文结构里就不存在, 报"缺期"是假红;
    # 证据不足(无 DOI、或 DOI 里期位有值)仍然照常报缺, 不把「期」从必抽清单里删掉。
    if "期" in miss:
        it = m.get("issue")
        if isinstance(it, dict) and (it.get("confidence") or {}).get("source") == "volume_only":
            miss.remove("期")
    # 书评没有论文摘要/关键词: 只在首页明确印出书籍四要素时结构性豁免。
    first_page = _first_page_blocks(dd)
    book_review = _book_review(first_page)
    if book_review and _book_review_heading(first_page):
        for zh in ("关键词", "摘要"):
            if zh in miss:
                miss.remove(zh)
    # 关键词有两条通路(keywords 解析结果 / keywords_lines 原始行), 任一有即算有
    if "关键词" in miss and not _empty(m.get("keywords_lines")):
        miss.remove("关键词")
    # 机构与 viewer_compare.html 同口径(viewer.py:1027 的质检清单 + :816 的题录行 + 实体面板):
    # ①metadata.affiliations ②authors[].affiliation ③ner_lite 的 org 实体, 任一有即算有。
    # 13563526 实证: 前两处都空, 但实体面板显示 "机构 Gyeongkuk National University",
    # 质检却报"机构"缺失——就是漏了第③条。
    if "机构" in miss:
        in_ner = False
        nfp = os.path.join(ner_root, "fds_extract", "ner_lite", doc, "ner_lite.json")
        if os.path.isfile(nfp):
            try:
                with io.open(nfp, encoding="utf-8") as fh:
                    recs = json.load(fh).get("records") or []
                in_ner = any(r.get("kind") == "org" for r in recs if isinstance(r, dict))
            except Exception:
                in_ner = False
        if affiliation_present(m, 1 if in_ner else 0):
            miss.remove("机构")
    # 正文: 与查看器同口径(见 body_ok)
    if not body_present:
        miss.append("正文")
    # 引文句 / 脚注: 二存一
    if all(_empty(m.get(k)) for k, _zh in QC_ONE_OF):
        miss.append("引文句/脚注")

    extra = source_status(m, out_dir=out_dir)
    if extra:
        # 这批刊物只以结构化字段和逐篇核查记录为准。通用书评、实体和原始行
        # 均不能替代原刊的必抽字段。正文仍走同一个字数门槛。
        if not _source_matches(doc, out_dir, m):
            extra["source_absent"] = {}
            extra["source_note"] = "原文或核对记录已变动，需重新解析"
            extra["field_status"] = {k: "review" for k, _ in QC_GROUPS}
        elif m.get("latin_extraction"):
            lang = {"fr": "法语", "pt": "葡萄牙语"}.get(m["latin_extraction"]["profile"], lang)
        elif lang == "未知":
            lang = "俄语"
        miss = [zh for k, zh in QC_GROUPS if extra["field_status"][k] != "extracted"]
        if not body_present:
            miss.append("正文")
        elif extra.get("source_body_review"):
            miss.append("正文待核对")
    elif lang in ("俄语", "葡萄牙语", "法语") or doc.startswith(("RU_", "PT_", "FR_")):
        # 没有原刊核查记录时也按结构化字段逐项检查。实体、原始行和
        # 其他语种的结构豁免都不足以证明该项已经提取或原刊没有刊载。
        from layoutx.ru.review import has_note
        from layoutx.ru.status import present
        states = {k: "extracted" if present(m, k) else "missing" for k, _ in QC_GROUPS}
        miss = [label for k, label in QC_GROUPS if states[k] == "missing"]
        if not body_present:
            miss.append("正文")
        try:
            extra = {"has_manual_note": has_note(doc, out_dir)}
        except (OSError, TypeError, ValueError):
            extra = {"has_manual_note": False, "source_note": "无法读取工作区备注，需核对"}
        extra["field_status"] = states
        if miss:
            prior = extra.get("source_note")
            text = "待核对" + "、".join(miss) + "（缺少原文核查记录）"
            extra["source_note"] = " ｜ ".join(filter(None, (prior, text)))
            extra["source_warnings"] = [text]
    special_type = _special_type(first_page, m, book_review)
    if not miss:
        result = {"issues": [], "level": "", "label": "\u2714", "language": lang,
                  "special_type": special_type, **extra}
        return with_manual_note(result, extra.get("has_manual_note"))
    # 免卷第三档已移除(2026-11-25): 缺卷/期照常报 bad, 无结构豁免。
    head = "/".join(miss[:4]) + ("…" if len(miss) > 4 else "")
    return {"issues": miss, "level": "bad",
            "label": "\u2718 %d 项 %s" % (len(miss), head), "language": lang,
            "special_type": special_type, **extra}


_QC_FP_FILES = ("metadata.json", os.path.join("unified", "page_0.json"),
                os.path.join("unified", "_unified_summary.json"), "merged.json")


def _qc_input_key(doc, out_dir, ner_root):
    """质检输入的 stat 指纹：只用 os.stat，不读文件体（全库千篇 < 0.1s）。"""
    dd = os.path.join(out_dir, doc)
    key = []
    workspace = os.path.dirname(os.path.abspath(out_dir))
    for rel in (*_QC_FP_FILES, os.path.join(workspace, "uploads", doc + ".pdf"),
                os.path.join(workspace, "manifest.csv"), os.path.join(workspace, "gui_notes.json")):
        try:
            st = os.stat(os.path.join(dd, rel))
            key.append((st.st_mtime_ns, st.st_size))
        except OSError:
            key.append(None)
    try:
        st = os.stat(os.path.join(ner_root, "fds_extract", "ner_lite", doc, "ner_lite.json"))
        key.append((st.st_mtime_ns, st.st_size))
    except OSError:
        key.append(None)
    return tuple(key)


def qc_cached(doc, out_dir=None, ner_root=None):
    """带 mtime 指纹的质检入口：输入未变直接返回上次结果，跳过整篇 json.load。

    工作台每次 refresh 都会重扫全库质检——实测 962 篇 `qc_of` 约 25s，绝大多数
    是重复读未变的 metadata.json。指纹覆盖 metadata/正文产物/NER 产物，任一被
    重建即自动重算；归档走 clear_cache(doc) 显式失效。
    """
    out_dir = out_dir or OUT
    ner_root = ner_root or entity_root(out_dir)
    ck = (out_dir, ner_root, doc)
    key = _qc_input_key(doc, out_dir, ner_root)
    hit = _QC_RESULT_CACHE.get(ck)
    if hit and hit[0] == key:
        return hit[1]
    result = qc_of(doc, out_dir=out_dir, ner_root=ner_root)
    # 1124 工作区 5014 篇：旧上限 2048 会反复全清，缓存等于失效（每次全量重算质检）。
    if len(_QC_RESULT_CACHE) > 50000:
        _QC_RESULT_CACHE.clear()
    _QC_RESULT_CACHE[ck] = (key, result)
    return result
