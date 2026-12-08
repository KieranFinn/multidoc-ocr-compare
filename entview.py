# -*- coding: utf-8 -*-
"""实体/题录矩阵视图数据层: 文档 × (14 必抽项字段 + 4 实体 kind) 的单元格取值。

纯函数、零 tkinter 依赖, GUI 与 CLI 两用(2026-11-17 实体视图需求扩展):
- 字段列: metadata.json 直读; 长字段截断; 计数列(正文/参考文献/引文句/脚注)
  无值即空串, 符合"没有就空着"。
- 整行单元格: 按 metadata、NER、unified summary 的文件指纹做增量持久缓存
  (out/.view_cells.json)——首次全库读取，后续只重读发生变化的篇目。
- 实体列: ner_lite 产物, 去重最多 4 个 ";"连接。
- export_xlsx: 与视图同一份数据落 Excel(需 openpyxl, 惰性导入; 无则抛说明)。"""

import io
import json
import os
import re
import threading

# (key, 表头, 基准宽) —— 字段列在前, 实体列在后; "机构"字段与 org 实体并存,
# 实体列表头加 "·实体" 后缀区分。
FIELDS = (("title", u"标题", 260), ("authors", u"作者", 130), ("affiliations", u"机构", 180),
          ("journal", u"期刊", 140), ("year", u"出版年", 56), ("volume", u"卷", 40),
          ("issue", u"期", 40), ("pages", u"页码", 70), ("keywords", u"关键词", 200),
          ("abstract", u"摘要", 240), ("body", u"正文", 76), ("refs", u"参考文献", 64),
          ("cspan", u"引文句", 56), ("frefs", u"脚注", 56))
KINDS = (("org", u"机构·实体", 200), ("funding", u"基金", 180),
         ("software", u"软件", 200), ("dataset", u"数据集", 180))
COLUMNS = FIELDS + KINDS
MAX_PER_CELL = 4
_VIEW_CACHE = ".view_cells.json"
_CACHE_VERSION = 1


def _trunc(s, n):
    s = (s or "").strip()
    return s if len(s) <= n else s[:n] + u"…"


def _body_chars(doc, out_root):
    """正文总字符(QC 同口径: unified Text/Footnote 主读法)。"""
    total = 0
    udir = os.path.join(out_root, doc, "unified")
    if not os.path.isdir(udir):
        return 0
    for name in os.listdir(udir):
        if not re.match(r"page_\d+\.json$", name):
            continue
        try:
            with io.open(os.path.join(udir, name), encoding="utf-8") as fh:
                j = json.load(fh)
        except Exception:
            continue
        for u in j.get("unified") or []:
            if u.get("type") in ("Text", "Footnote"):
                total += len((u.get("main_text") or "").strip())
    return total


def cells_for(doc, out_root, ner_root):
    """单篇 → {key: 单元格文本}(字段+实体全量; 任何读取失败安静置空, 视图不炸)。"""
    out = {k: "" for k, _h, _w in COLUMNS}
    m = {}
    mfp = os.path.join(out_root, doc, "metadata.json")
    if os.path.isfile(mfp):
        try:
            with io.open(mfp, encoding="utf-8") as fh:
                m = json.load(fh) or {}
        except Exception:
            m = {}
    out["title"] = _trunc((m.get("title") or {}).get("value"), 60)
    out["authors"] = _trunc(u";".join(a.get("name") or ""
                                      for a in (m.get("authors") or [])), 80)
    out["affiliations"] = _trunc(u";".join(m.get("affiliations") or []), 100)
    out["journal"] = _trunc((m.get("journal") or {}).get("value"), 50)
    out["year"] = str((m.get("year") or {}).get("value") or "")
    out["volume"] = str((m.get("volume") or {}).get("value") or "")
    out["issue"] = str((m.get("issue") or {}).get("value") or "")
    out["pages"] = (m.get("pages") or {}).get("value") or ""
    out["keywords"] = _trunc(u";".join((m.get("keywords") or [])
                                       + (m.get("keywords_en") or [])), 80)
    ab = m.get("abstract") or {}
    out["abstract"] = _trunc(ab.get("value") if isinstance(ab, dict) else "", 60)
    refs = m.get("references") or []
    out["refs"] = u"%d 条" % len(refs) if refs else ""
    cs = m.get("citation_spans") or []
    out["cspan"] = str(len(cs)) if cs else ""
    fr = m.get("footnote_refs") or []
    out["frefs"] = str(len(fr)) if fr else ""
    # 实体 kind
    fp = os.path.join(ner_root, "fds_extract", "ner_lite", doc, "ner_lite.json")
    if os.path.isfile(fp):
        try:
            with io.open(fp, encoding="utf-8") as fh:
                recs = (json.load(fh).get("records")) or []
        except Exception:
            recs = []
        seen = {k: [] for k, _h, _w in KINDS}
        for r in recs:
            k = r.get("kind")
            name = (r.get("name_model") or "").strip()
            if k in seen and name and name not in seen[k]:
                seen[k].append(name)
        for k, _h, _w in KINDS:
            if seen[k]:
                out[k] = u"；".join(seen[k][:MAX_PER_CELL])
    return out


def _file_key(fp):
    try:
        st = os.stat(fp)
        return [st.st_mtime_ns, st.st_size]
    except OSError:
        return None


def matrix(docs, out_root, ner_root):
    """全量矩阵；题录/NER 与正文分别按输入指纹复用持久化单元格。"""
    docs = list(docs)
    cache_fp = os.path.join(out_root, _VIEW_CACHE)
    cached = {}
    try:
        with io.open(cache_fp, encoding="utf-8") as fh:
            payload = json.load(fh)
        if payload.get("version") == _CACHE_VERSION and isinstance(payload.get("rows"), dict):
            cached = payload["rows"]
    except Exception:
        pass

    out, rows = {}, {}
    dirty = set(cached) != set(docs)
    for d in docs:
        key = [
            _file_key(os.path.join(out_root, d, "metadata.json")),
            _file_key(os.path.join(ner_root, "fds_extract", "ner_lite", d, "ner_lite.json")),
        ]
        body_key = _file_key(os.path.join(out_root, d, "unified", "_unified_summary.json"))
        ent = cached.get(d) or {}
        cells = ent.get("cells")
        if ent.get("key") != key or not isinstance(cells, dict):
            cells = cells_for(d, out_root, ner_root)
            dirty = True
        n = ent.get("body")
        if ent.get("body_key") != body_key or not isinstance(n, int):
            n = _body_chars(d, out_root)
            dirty = True
        cells["body"] = u"%d 字" % n if n else ""
        out[d] = cells
        rows[d] = {"key": key, "body_key": body_key, "body": n, "cells": cells}
    if dirty:
        try:
            tmp = "%s.%d.tmp" % (cache_fp, threading.get_ident())
            with io.open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"version": _CACHE_VERSION, "rows": rows}, fh, ensure_ascii=False)
            os.replace(tmp, cache_fp)
        except Exception:
            try:
                os.remove(tmp)
            except OSError:
                pass
    return out


def export_xlsx(fp, docs, out_root, ner_root):
    """实体矩阵 → xlsx(与实体视图严格同一份数据: 同一 matrix())。
    首行表头加粗冻结, 列宽按 COLUMNS 基准宽换算。返回导出的篇数。"""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
        from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    except ImportError:
        raise RuntimeError(u"导出 Excel 需要 openpyxl(本机 3.1.5 已装, 请勿卸载)")
    def _clean(v):
        # OCR 文本可能混入 XML 1.0 非法控制字符(如 \x0b), openpyxl 会直接拒写
        return ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v
    data = matrix(docs, out_root, ner_root)
    ws = Workbook().active
    ws.title = u"实体视图"
    ws.append([u"文档"] + [h for _k, h, _w in COLUMNS])
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="D9E1F2")
        c.alignment = Alignment(horizontal="center", vertical="center")
    for i, (_k, _h, w) in enumerate(COLUMNS, start=2):
        ws.column_dimensions[get_column_letter(i)].width = max(6, round(w / 10.0))
    ws.column_dimensions["A"].width = 16
    for d in docs:
        cells = data.get(d) or {}
        ws.append([_clean(d)] + [_clean(cells.get(k, "")) for k, _h, _w in COLUMNS])
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = "A1:%s1" % get_column_letter(1 + len(COLUMNS))
    ws.parent.save(fp)
    return len(docs)
