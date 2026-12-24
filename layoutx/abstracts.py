# -*- coding: utf-8 -*-
"""摘要的 layout 候选：显式头位置、同栏收集、关键词/新节边界。"""
import difflib
import io
import json
import os
import re
import unicodedata
from contextlib import closing

from metapy import langid
from metapy.abs import (ABS_HEAD_EN, ABS_HEAD_KO, ABS_INLINE_KO, ABSTRACT_START,
                         KW_LINE, _ABS_ANY, _ABS_BOLD_KO, _ABS_BRACKET_KO,
                         _ABS_PLAIN_KO, _ABS_STOP, _collect_abstract, _english_lead_line,
                         _fold, _latin_abs_res, _roman_byline_lead)
from metapy.common import (KW_LINE as COMMON_KW_LINE, _col_of_b, _gdice, _hangul_ratio, channel_blocks, channel_lines,
                           _page_col_boundary, _strip_supsub, is_abs_boundary, read_unified)


def _write_meta(doc_dir, meta):
    with io.open(os.path.join(doc_dir, "metadata.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)


def _head(pdata, pages, pattern):
    for p in pages:
        for u in pdata[p]["unified"]:
            if u.get("cross_page", {}).get("role") or u["type"] not in ("Text", "Section-header"):
                continue
            for line in (u.get("main_text") or "").splitlines():
                stripped = line.strip()
                if pattern.match(stripped) or pattern.match(re.sub(r"^#{1,6}\s+", "", stripped)):
                    return u
    return None


# 首页装饰标记的独立韩文摘要头(■ 국문초록): ABS_HEAD_KO 既不认装饰前缀也不认 국문초록,
# 只在首页块首整行命中, 正文里引用"국문초록"字样不当头; 命中后仍走原 _collect_abstract。
_ABS_HEAD_KO_MARKED = re.compile(
    u"^[■◆●○▪※]*\\s*(?:논문\\s*요약|국문\\s*초록|국문\\s*요약|한글\\s*요약|요\\s*약|초\\s*록)\\s*$")


def _head_marked_korean(pdata):
    for u in pdata[0]["unified"]:
        if u.get("cross_page", {}).get("role") or u["type"] not in ("Text", "Section-header"):
            continue
        lines = (u.get("main_text") or "").splitlines()
        if lines and _ABS_HEAD_KO_MARKED.match(lines[0].strip()):
            return u
    return None


# 摘要头词表只在 _ABS_ANY 一处维护。这里不再另写一份头列表: 凡 _ABS_ANY 认识
# 的韩文头(국문초록/국문요약/한글요약/요약/초록, 含装饰符与冒号变体)都走韩摘分支,
# 英文 Abstract/Summary 留给英摘分支。
_KO_HEAD_DECOR = re.compile(r"^[\\s*#■◆●○▪※<(【〈\\[]+|[\\s>）】〉\\]:：.]+$")


def _korean_inline_body(line):
    """行首是韩文摘要头时返回头后正文, 否则 None; 头词表取自 _ABS_ANY。"""
    m = _ABS_ANY.match(line or "")
    if not m or m.start(1) <= 0:
        return None
    head = _KO_HEAD_DECOR.sub("", (line or "")[:m.start(1)])
    return m.group(1).strip() if re.search(u"[가-힣]", head) else None


def _inline_korean(pdata):
    for u in pdata[0]["unified"]:
        if u.get("cross_page", {}).get("role") or u["type"] in ("Page-header", "Page-footer", "Page-number"):
            continue
        lines = (u.get("main_text") or "").splitlines()
        for i, line in enumerate(lines):
            s = line.strip()
            cands = []
            for kind, pat in (("inline", ABS_INLINE_KO), ("bold", _ABS_BOLD_KO),
                              ("bracket", _ABS_BRACKET_KO), ("plain", _ABS_PLAIN_KO)):
                if pat.match(s) and (kind == "inline" or len(pat.sub("", s).strip()) >= 10):
                    rest = pat.sub("", s).strip()
                    if kind == "inline" and ":" in s:
                        rest = re.split(r"[:：]", s, maxsplit=1)[-1].strip()
                    cands.append((kind, rest))
            ko_body = _korean_inline_body(s)
            if ko_body is not None:
                cands.append(("head_ko", ko_body))
            for kind, rest in cands:
                body = [rest] if rest else []
                for nxt in lines[i + 1:]:
                    if is_abs_boundary(nxt.strip()) or _ABS_ANY.match(nxt.strip()):
                        break
                    body.append(nxt.strip())
                # 续段常落在独立 Text 块: 同页、头块下方、同栏、韩文主导,
                # 关键词行/新节头即止; 相邻正文与参考文献块不得并入。
                boundary0 = _page_col_boundary(pdata[0])
                head_col = _col_of_b(u, boundary0, pdata[0]["w"])
                for v in sorted(pdata[0]["unified"], key=lambda x: (x["box"][1], x["box"][0])):
                    if v["uid"] == u["uid"] or v["box"][1] <= u["box"][3] - 2:
                        continue
                    # 只接紧邻头块的续段; 远处的正文/参考文献块不并。
                    if v["box"][1] > u["box"][3] + 60:
                        break
                    if v.get("cross_page", {}).get("role") or v["type"] in (
                            "Page-header", "Page-footer", "Page-number", "Footnote"):
                        continue
                    if v["type"] == "Section-header":
                        break
                    lines_v = [x.strip() for x in (v.get("main_text") or "").splitlines() if x.strip()]
                    # 关键词/投稿日期先于栏判据: 跨栏的关键词块同样是摘要尾界。
                    if any(is_abs_boundary(s) or _ABS_ANY.match(s) or _ABS_STOP.match(s)
                           for s in lines_v):
                        break
                    if not _same_abstract_column(v, (u["box"][0], u["box"][2]),
                                                 boundary0, pdata[0]["w"], head_col):
                        continue
                    for s in lines_v:
                        if re.search(u"[가-힣]", s):
                            body.append(s)
                text = "\n".join(x for x in body if x).strip()
                if kind == "head_ko" and (len(text) < 60 or not re.search(u"[가-힣]", text)):
                    continue  # 韩文头后必须确有成段韩文正文, 防止短标签/引文误命中
                if text:
                    return {"value": text, "page": 1, "box": u["box"],
                            "confidence": {"level": "mid", "source": "layoutx_inline",
                                           "uid_head": u["uid"]}}
    return None


def _unmarked_korean(pdata):
    start = re.compile(r"^(?:본\s*연구|본고는|본\s*논문|이\s*연구|이\s*논문|이\s*글은)")
    lines, box, uid = [], None, None
    for u in pdata[0]["unified"]:
        if u.get("cross_page", {}).get("role") or u["type"] in ("Page-header", "Page-footer", "Page-number", "Footnote"):
            continue
        for line in (u.get("main_text") or "").splitlines():
            s = line.strip()
            if not lines and not start.match(s):
                continue
            if KW_LINE.match(s) or (lines and u["type"] == "Section-header"):
                return {"value": "\n".join(lines).strip() or None, "page": 1, "box": box,
                        "confidence": {"level": "low", "source": "layoutx_unmarked", "uid_head": uid}}
            lines.append(s)
            box, uid = box or u["box"], uid or u["uid"]
    return {"value": "\n".join(lines).strip() or None, "page": 1, "box": box,
            "confidence": {"level": "low", "source": "layoutx_unmarked", "uid_head": uid}}


def _channel_korean(doc_dir):
    from metapy.common import channel_lines
    streams = {}
    for p, ch, text in channel_lines(doc_dir):
        streams.setdefault(ch, []).append((p, text))
    for ch, seq in streams.items():
        for idx, (page, text) in enumerate(seq):
            lines = text.splitlines()
            for i, line in enumerate(lines):
                m = _ABS_ANY.match(line.strip())
                if not m:
                    continue
                body0 = m.group(1).strip()
                inline_head = False
                if len(line.strip()) > 45:
                    # 首页韩文摘要头可与首段同块("국문초록 본고의…"): 只在头后确有
                    # 韩文正文时接受, 避免把正文里引用 Abstract/요약 的长行当头。
                    if page != 1 or not re.search(u"[가-힣]", body0) or len(body0) < 60:
                        continue
                    inline_head = True
                parts = [body0] if len(body0) >= 60 else []
                for nxt in lines[i + 1:]:
                    if is_abs_boundary(nxt.strip()) or _ABS_STOP.match(nxt.strip()):
                        break
                    parts.append(nxt.strip())
                if sum(map(len, parts)) < 60 or inline_head:
                    # 跨记录续接同样受摘要边界约束: 旧代码只查 _ABS_STOP,
                    # 关键词行/页脚/署名被整条并入正文(整行流入 parts)。
                    for _, following in seq[idx + 1:idx + 7]:
                        hit_boundary = False
                        for fl in following.splitlines():
                            s = fl.strip()
                            if not s:
                                continue
                            if is_abs_boundary(s) or _ABS_STOP.match(s) or _ABS_ANY.match(s):
                                hit_boundary = True
                                break
                            parts.append(s)
                        if hit_boundary:
                            break
                value = "\n".join(x for x in parts if x).strip()
                if len(value) >= 60:
                    return {"value": value, "page": page, "box": None,
                            "confidence": {"level": "mid", "source": "layoutx_channel_" + ch}}
    return None


# T29: 显式英文摘要区域的边界只在收集传参阶段收紧, 不动 T19 题名选择/韩文分支。
# 以版面顺序(页 -> y -> x)判定: 头块下方或后续页出现韩文摘要显式头时, 收集止于该头之前。
def _is_korean_region_head(u):
    if u.get("cross_page", {}).get("role") or u["type"] not in ("Section-header", "Text"):
        return False
    for line in (u.get("main_text") or "").splitlines():
        s = line.strip()
        if ABS_HEAD_KO.match(s) or ABS_INLINE_KO.match(s) or _ABS_HEAD_KO_MARKED.match(s):
            return True
        m = _ABS_ANY.match(s)
        if m and re.search(u"[가-힣]", s):
            return True
    return False


def _second_page_korean_abstract(pdata, title):
    """Read the Korean summary on an English cover's following front-matter page."""
    if not title or 1 not in pdata:
        return None
    title_value = title.get("value") or ""
    if not re.search(r"[가-힣]", title_value):
        return None
    page = pdata[1]
    title_u = next((u for u in page["unified"] if u["uid"] == title.get("uid")), None)
    if title_u is None:
        title_key = re.sub(r"[^가-힣0-9A-Za-z]+", "", title_value).casefold()
        title_u = next((u for u in page["unified"] if u["type"] == "Section-header"
                        and title_key and title_key == re.sub(
                            r"[^가-힣0-9A-Za-z]+", "", u.get("main_text") or "").casefold().rstrip("*")), None)
    if title_u is None:
        return None
    following = [u for u in sorted(page["unified"], key=lambda x: (x["box"][1], x["box"][0]))
                 if u["box"][1] >= title_u["box"][3] - 2
                 and not u.get("cross_page", {}).get("role")
                 and u["type"] not in ("Page-header", "Page-footer", "Page-number", "Footnote")]
    head = next((u for u in following if _is_korean_region_head(u)), None)
    if head is not None:
        text, uids = _collect_abstract(pdata, [0, 1], head, max_pages=1)
        text, uids = _extend_keyword_bounded_front_abstract(pdata, head, text, uids)
        if len(re.findall(r"[가-힣]", text)) >= 40 and _hangul_ratio(text) >= .45:
            return {"value": text, "page": 2, "box": head["box"],
                    "confidence": {"level": "high", "source": "layoutx_second_page_korean",
                                   "uid_head": head["uid"], "body_uids": uids}}
    parts, uids = [], []
    saw_keywords = False
    for u in following:
        if u["type"] not in ("Text", "Section-header"):
            continue
        lines = []
        for line in (u.get("main_text") or "").splitlines():
            line = line.strip()
            if not line:
                continue
            if is_abs_boundary(line):
                saw_keywords = True
                break
            if re.match(r"^(?:[ⅠⅡⅢⅣⅤ]+|I{1,3}|\d{1,2})[.)]\s+", line):
                break
            lines.append(line)
        text = "\n".join(lines)
        if len(re.findall(r"[가-힣]", text)) >= 60 and _hangul_ratio(text) >= .45:
            parts.append(text)
            uids.append(u["uid"])
        if saw_keywords:
            break
    text = "\n".join(parts).strip()
    if saw_keywords and len(re.findall(r"[가-힣]", text)) >= 100:
        return {"value": text, "page": 2, "box": title_u["box"],
                "confidence": {"level": "mid", "source": "layoutx_second_page_korean_bounded",
                               "uid_head": title_u["uid"], "body_uids": uids}}
    return None


def _limit_english_region(pdata, pages, head):
    """返回(英摘收集用 pdata/pages, 边界 uid); 无显式韩文头时原样传参。"""
    start_p = head["page"] - 1
    for p in range(start_p, min(len(pages), start_p + 3)):
        for u in pdata[p]["unified"]:
            if u.get("cross_page", {}).get("role") or u["type"] in (
                    "Page-header", "Page-footer", "Page-number", "Footnote"):
                continue
            if p == start_p and u["box"][1] < head["box"][3] - 2:
                continue
            if not _is_korean_region_head(u):
                continue
            cut = (u["box"][1], u["box"][0])
            limited = dict(pdata)
            limited[p] = dict(pdata[p])
            limited[p]["unified"] = [
                x for x in pdata[p]["unified"]
                if (x["box"][1], x["box"][0]) < cut or x["uid"] == head["uid"]]
            return limited, pages[:p + 1], u["uid"]
    return pdata, pages, None


def _is_lead_before_abstract(line):
    """Abstract 标记之前的题名/署名/机构行(含 markdown/LaTeX 星标)。"""
    s = (line or "").strip()
    if not s or re.search(u"[가-힣]", s):
        return True
    if _english_lead_line(s):
        return True
    return (len(s) <= 160 and len(re.findall(r"[A-Z][A-Za-z\-']+", s)) <= 6
            and bool(re.search(r"\$\s*\^\s*\{?\s*\*+\s*\}?\s*\$|\*{1,4}\s*[,.]?\s*$", s)))


def _shift_head_to_marked_line(pdata, head, pattern=ABS_HEAD_EN):
    """Abstract 标记落在混合块中间/末行时，把收集起点移到标记所在行。

    返回 (新 pdata, 新 head)。头块在标记之前的署名、题名、韩文正文不再进入摘要；
    真正的英文正文通常在后续独立块中，由 _collect_abstract 按 y 坐标继续收集。
    只有标记前确有内容、标记后本块没有实质正文时才启用，避免改变普通单头块。
    """
    start = head["page"] - 1
    page = pdata[start]
    target = next((u for u in page["unified"] if u["uid"] == head["uid"]), None)
    if target is None:
        return pdata, head
    lines = (target.get("main_text") or "").splitlines()
    hit = next((i for i, ln in enumerate(lines) if pattern.match(ln.strip())), None)
    if hit is None or hit == 0:
        return pdata, head
    after = [ln.strip() for ln in lines[hit + 1:] if ln.strip()]
    before = [ln.strip() for ln in lines[:hit] if ln.strip()]
    # 标记前是题名/署名/机构/韩文摘要混排均可: 此处只做区域校验, 标记后的
    # 实质正文由本块余行或后续块承接; 其它内容(如引言句)不得借移头进入摘要。
    if before and not all(_is_lead_before_abstract(ln) for ln in before):
        return pdata, head
    y1, y3 = target["box"][1], target["box"][3]
    marked_y = y1 + (y3 - y1) * (hit / max(1, len(lines) - 1))
    new_head = dict(head, box=[target["box"][0], marked_y,
                               target["box"][2], marked_y + 2])
    limited = dict(pdata)
    limited[start] = dict(page)
    if any(len(re.sub(r"\s+", "", ln)) >= 40 for ln in after):
        # 标记后本块已有正文: 保留块但只留标记行+余行, 避免署名行被 lines[1:] 收进来。
        patched = dict(target)
        patched["main_text"] = "\n".join(lines[hit:])
        patched["box"] = [target["box"][0], marked_y,
                          target["box"][2], target["box"][3]]
        limited[start]["unified"] = [patched if u["uid"] == head["uid"] else u
                                     for u in page["unified"]]
    else:
        limited[start]["unified"] = [u for u in page["unified"] if u["uid"] != head["uid"]]
    return limited, new_head


def _isolate_opposite_column(pdata, pages, head):
    """英文摘要头在右栏时，排除左栏书目等与摘要栏不重叠的块。

    仅当摘要头与正文块有明确水平占位证据、且存在与其不相交的对栏块时才隔离；
    单栏或宽版摘要保持原样。返回 (新 pdata, 新 pages)。
    """
    start = head["page"] - 1
    if start < 0 or start >= len(pdata):
        return pdata, pages
    hx1, _, hx2, _ = head["box"]
    page = pdata[start]
    width = page.get("w") or (page.get("page_size") or [0, 1241])[-1]
    # 摘要正文块（头下方、与头水平重叠）给出摘要栏的左边界；同栏块左缘应在其附近，
    # 明显更靠左且水平不与摘要栏相交的块属于对栏，予以排除。
    body_x1 = hx1
    for u in page["unified"]:
        if u is head or u["box"][1] <= head["box"][3]:
            continue
        x1, _, x2, _ = u["box"]
        if x1 < hx1 - width * 0.25:
            continue
        if u["type"] in ("Page-header", "Page-footer", "Page-number", "Footnote"):
            continue
        body_x1 = min(body_x1, x1)
    gap = 20.0
    opposite = []
    for u in page["unified"]:
        # 对栏归属由当前页坐标决定，跨页标记只表示此块还参与续接。
        if u is head:
            continue
        if u["type"] in ("Page-header", "Page-footer", "Page-number", "Footnote"):
            continue
        x1, _, x2, _ = u["box"]
        if x2 < body_x1 - gap and x2 < hx1 - gap and x1 < width * 0.55:
            opposite.append(u)
    if not opposite:
        return pdata, pages
    limited = dict(pdata)
    limited[start] = dict(page)
    limited[start]["unified"] = [u for u in page["unified"] if u not in opposite]
    return limited, pages


def _english_under_title(pdata, meta):
    """First-page English prose with an anchored title and an abstract lead."""
    title = meta.get("title_en") or {}
    if title.get("page") != 1 or not title.get("uid"):
        return None
    blocks = sorted(pdata[0]["unified"], key=lambda unit: unit["box"][1])
    anchor = next((unit for unit in blocks if unit["uid"] == title["uid"]), None)
    if not anchor:
        return None
    for unit in blocks:
        if unit["box"][1] < anchor["box"][3] - 4 or unit["uid"] == anchor["uid"]:
            continue
        if unit["type"] == "Section-header":
            break
        if unit["type"] != "Text" or unit.get("cross_page", {}).get("role"):
            continue
        lines = (unit.get("main_text") or "").strip().splitlines()
        for i, line in enumerate(lines):
            if not ABSTRACT_START.match(line.strip()) or not re.search(r"[A-Za-z]", line):
                continue
            prose = []
            for tail in lines[i:]:
                tail = tail.strip()
                if is_abs_boundary(tail) or _ABS_STOP.match(tail) or re.search(r"[가-힣]", tail):
                    break
                prose.append(tail)
            text = "\n".join(prose).strip()
            if len(text) >= 120:
                return {"value": text, "page": 1, "box": unit["box"], "from_tail": False,
                        "confidence": {"level": "mid", "source": "layoutx_front_english_without_header",
                                       "uid_head": anchor["uid"], "body_uids": [unit["uid"]]}}
    return None


def _first_page_channel_english(doc_dir):
    """Resolve an explicit abstract heading retained in raw OCR channels."""
    first_page = channel_blocks(doc_dir).get(1, [])
    for channel in ("dots", "mineru", "paddle"):
        blocks = [(kind, box, text) for ch, kind, box, text in first_page if ch == channel]
        for (kind, box, text), (next_kind, next_box, prose) in zip(blocks, blocks[1:]):
            if kind not in ("Section-header", "Text") or next_kind != "Text":
                continue
            if not ABS_HEAD_EN.fullmatch(text.strip(" \t❙│┃|")):
                continue
            if len(box) != 4 or len(next_box) != 4 or not (box[1] <= next_box[1] <= box[3] + 70):
                continue
            if next_box[2] <= box[0] or box[2] <= next_box[0]:
                continue
            body = re.split(r"(?im)^\s*(?:[❙│┃|]\s*)?(?:key\s*words?\b|doi\s*:|©)", prose, maxsplit=1)[0].strip()
            if len(body) >= 120 and _hangul_ratio(body) < 0.1:
                return {"value": body, "page": 1, "box": next_box, "from_tail": False,
                        "confidence": {"level": "mid", "source": "layoutx_channel_" + channel,
                                       "head_box": box}}
    return None


_EN_ABSTRACT_PART = re.compile(
    r"(?im)^\s*(?:[>*#]\s*)*(background|purpose|objectives?|methods?|results?|conclusions?)"
    r"\s*\**\s*[:：]\s*\**")
_EN_INLINE_PART = re.compile(
    r"(?:^|[.!?]\s+)\s*\**(background|purpose|objectives?|methods?|results?|conclusions?)"
    r"\s*\**\s*[:：]", re.I)
_EN_ABSTRACT_LEAD = re.compile(
    r"(?i)^(?:the (?:main )?(?:purpose|objective|aim) of (?:this|the) "
    r"(?:article|paper|study|research)|(?:this|the) (?:study|paper|article) "
    r"(?:aims?|examines|investigates|explores))\b")
_EN_ABSTRACT_STOP = re.compile(
    r"(?im)^\s*(?:[>*#]\s*)*(?:key\s*words?\s*[:：]|received\s*[:： ]|corresponding author"
    r"|(?:[IVX]+[.)]\s+)?introduction\s*$|references\s*$|copyright\b)")


def _unlabeled_channel_english(doc_dir, meta):
    """Recognize source-printed front abstracts with section or byline anchors."""
    title = (meta.get("title_en") or {}).get("value") or ""
    title_key = _title_fold(title) or ""
    first_page = channel_blocks(doc_dir).get(1, ())
    for channel in ("mineru", "dots", "paddle"):
        rows = [(kind, box, text) for ch, kind, box, text in first_page if ch == channel and len(box) == 4]
        rows = sorted(rows, key=lambda row: row[1][1])
        title_bottom = None
        for i, (kind, box, text) in enumerate(rows):
            key = _title_fold(text) or ""
            if len(title_key) >= 25 and len(key) >= 25 and (title_key.startswith(key) or key.startswith(title_key)):
                if kind in ("Section-header", "Text") and len(text) <= 300:
                    title_bottom = box[3]
                    continue
            if kind != "Text" or _hangul_ratio(text) >= .05:
                continue
            prose = _EN_ABSTRACT_STOP.split(text, maxsplit=1)[0].strip()
            part = _EN_ABSTRACT_PART.match(prose)
            if part and part.group(1).lower() in ("background", "purpose", "objective", "objectives"):
                for next_kind, next_box, following in rows[i + 1:i + 6]:
                    if (next_kind != "Text" or next_box[0] >= box[2] or next_box[2] <= box[0]
                            or not _EN_ABSTRACT_PART.match(following)):
                        break
                    prose += "\n" + _EN_ABSTRACT_STOP.split(following, maxsplit=1)[0].strip()
                parts = {m[1].lower().rstrip("s") for pattern in (_EN_ABSTRACT_PART, _EN_INLINE_PART)
                         for m in pattern.finditer(prose)}
                accepted = len(parts) >= 3 and bool(parts & {"method", "result", "conclusion"})
            elif title_bottom is not None and box[1] >= title_bottom - 5:
                has_keywords = any(re.match(r"(?i)^[*\s]*key\s*words?\s*[*:：]", following)
                                   and next_box[0] < box[2] and next_box[2] > box[0]
                                   and 0 <= next_box[1] - box[3] <= 100
                                   for _, next_box, following in rows[i + 1:i + 4])
                accepted = bool(_EN_ABSTRACT_LEAD.match(prose)) or has_keywords
            else:
                accepted = False
            if accepted and len(re.findall(r"\b[A-Za-z]{2,}\b", prose)) >= 45:
                return {"value": prose, "page": 1, "box": box, "from_tail": False,
                        "confidence": {"level": "mid", "source": "layoutx_front_channel_abstract",
                                       "channel": channel}}
    return None


def _bilingual_front_abstract(doc_dir, meta):
    """Read the English front matter through its printed keyword boundary."""
    channel_data = channel_blocks(doc_dir)
    names = set()
    for author in meta.get("authors") or []:
        name = author.get("roman") or author.get("name") or ""
        names.add(re.sub(r"[^a-z]", "", name.casefold()))
        if "," in name:
            surname, given = name.split(",", 1)
            names.add(re.sub(r"[^a-z]", "", (given + surname).casefold()))
    names = {name for name in names if len(name) >= 5}
    if not names:
        return None
    label = re.compile(r"(?i)^\s*[\[【* ]*key\s*words?\b")
    for channel in ("mineru", "dots", "paddle"):
        front = [(kind, box, text) for ch, kind, box, text in channel_data.get(1, ())
                 if ch == channel and len(box) == 4]
        front.sort(key=lambda row: row[1][1])
        ko_title = False
        english_title = False
        for i, (kind, box, text) in enumerate(front):
            if kind == "Section-header":
                if re.search(r"[가-힣]", text) and len(text) >= 10:
                    ko_title = True
                elif ko_title and _title_fold(text) and len(text) <= 240:
                    english_title = True
            byline = re.sub(r"[^a-z]", "", text.casefold())
            if not (ko_title and english_title and kind == "Text" and len(text) <= 240
                    and any(name in byline for name in names)):
                continue
            tail = front[i + 1:] + [(k, b, t) for ch, k, b, t in channel_data.get(2, ())
                                    if ch == channel and len(b) == 4]
            prose = []
            for next_kind, _, following in tail:
                if next_kind in ("Page-header", "Page-footer", "Page-number", "Footnote"):
                    continue
                if label.match(following):
                    body = "\n".join(prose)
                    if len(re.findall(r"\b[A-Za-z]{2,}\b", body)) >= 45:
                        return {"value": body, "page": 1, "box": box, "from_tail": False,
                                "confidence": {"level": "mid", "source": "layoutx_bilingual_front_abstract",
                                               "channel": channel}}
                    break
                if next_kind != "Text" or _hangul_ratio(following) >= .05:
                    break
                if len(following) < 100 and not prose:
                    continue
                prose.append(following.strip())
    return None


def _english_without_header(pdata, pages, title_value=None):
    """尾部英文题名块 -> 同栏英文正文 -> Keywords；首页双语括号块前置英文摘要。"""
    # OD-04: 声明/披露类小节是独立章节，既不能当题名起点，也不能续接进摘要。
    # 只按短标题整行形态识别（块首行），正文句中出现同名词不会被误伤。
    _decl_head = re.compile(
        r"(?i)^\s*[\[【]?\s*"
        r"(?:conflicts?\s+of\s+interests?|competing\s+interests?|"
        r"(?:declaration|statement)s?\s+of\s+(?:competing\s+)?interests?|"
        r"funding(?:\s+(?:sources?|information|statement))?|"
        r"authors?['’]?\s+contributions?|orcid\b|"
        r"acknowledg\w*|ethical\s+(?:approval|considerations?)|"
        r"ethics\s+approval|informed\s+consent|data\s+availability|"
        r"consent\s+for\s+publication|disclosures?(?:\s+of\s+interests?)?)"
        r"\s*[\]】]?\s*[:：.]?\s*$")

    def _is_decl_block(u):
        first = next((x.strip() for x in (u.get("main_text") or "").splitlines() if x.strip()), "")
        return bool(_decl_head.match(first))

    # 题名后、正文前的星标署名行按结构排除；只认"多人+星标"形态，不绑定姓名/机构。
    _mark = r"(?:\$\s*\^\s*\{?\s*\*+\s*\}?\s*\$|(?:\\\*)+|\*{1,3}|[¹²³])"
    _word = r"(?:[A-Z][A-Za-z'’\-]*|[A-Z]\.)"
    _name = _word + r"(?:\s+" + _word + r"){0,3}"
    _author = _name + r"\s*" + _mark
    _byline = re.compile(
        r"^\s*" + _author +
        r"(?:\s*(?:·|ㆍ|,|;|/|&|and|AND|And)\s*" + _author + r")+\s*[,.]?\s*$")
    _author_cont = r"(?:" + _name + r"(?:\s*\([^)]{0,60}\))?\s*" + _mark + r")"
    _byline_cont = re.compile(r"^\s*" + _author_cont + r"\s*[,.]?\s*$")
    # 无星标的多人署名：'Joo, Ik Hyun · Baek, Kyung Min (K-Stat Research · Soongsil University)'。
    # 稳定结构是 2+ 个 'Surname, Given Names' 由分隔点连接，行尾括号机构。
    _plain_byline = re.compile(
        r"^\s*" + _word + r",\s*" + _word + r"(?:\s+" + _word + r"){0,2}"
        r"(?:\s*(?:·|ㆍ|,|;|/|&|and|AND|And)\s*" + _word + r",\s*" + _word +
        r"(?:\s+" + _word + r"){0,2})+"
        r"\s*\([^)]{4,120}\)\s*[,.]?\s*$")
    # 尾页英文摘要头下的署名行可能是一行 'Name | (Affiliation)'，
    # 也可能被 OCR 拆成姓名行 + 括号机构行。
    _tail_author_line = re.compile(
        r"^\s*" + _name + r"\s*(?:\||,|:)?\s*\([^)]{4,120}\)\s*[,.]?\s*$")
    _tail_author_name = re.compile(r"^\s*" + _name + r"\s*[,.]?\s*$")
    _tail_affiliation_line = re.compile(r"^\s*\([^)]{4,120}\)\s*[,.]?\s*$")
    for p in range(len(pages) - 1, max(-1, len(pages) - 5), -1):
        candidates = [u for u in pdata[p]["unified"] if u["type"] == "Section-header"
                      and not u.get("cross_page", {}).get("role")
                      and len(re.sub(r"\s+", "", u.get("main_text") or "")) >= 15
                      and not re.search(r"[가-힣]", u.get("main_text") or "")
                      and not KW_LINE.match((u.get("main_text") or "").strip())
                      and not _is_decl_block(u)]
        for head in candidates:
            lines, started, byline_tail = [], False, False
            title = re.sub(r"\s+", "", head.get("main_text") or "")
            title_fold = _title_fold(title_value)
            for q in (p, p + 1):
                if q >= len(pages):
                    break
                for u in sorted(pdata[q]["unified"], key=lambda x: x["box"][1]):
                    if u.get("cross_page", {}).get("role") or u["type"] in ("Page-header", "Page-footer", "Page-number", "Footnote"):
                        continue
                    if q == p and u["box"][1] < head["box"][3] - 4:
                        continue
                    if u["uid"] != head["uid"]:
                        if _is_decl_block(u):
                            # 声明块是新章节：已收正文在此截止，否则整块跳过。
                            if started:
                                break
                            continue
                        if u["type"] == "Section-header" and started:
                            break  # 下一节标题即摘要段落边界
                        if started and lines:
                            def _dup_key(s):
                                return re.sub(r"[^0-9a-z]+", "", (s or "").lower())
                            block_text = _dup_key(u.get("main_text") or "")
                            if block_text and block_text in _dup_key(" ".join(lines)):
                                continue  # 跨页重复尾段
                    for line in (u.get("main_text") or "").splitlines():
                        s = line.strip()
                        if is_abs_boundary(s):
                            break
                        if started and re.search(r"[가-힣]", s):
                            break  # 英文摘要正文不跨语种并入韩文段落
                        if not started:
                            if re.search(r"\b(?:no potential conflicts? of interest|no funding source relevant|all the work was done by the author)\b", s, re.I):
                                continue
                            inline_start = re.search(r"\b(?:This|The)\s+(?:study|paper|article|research)\b", s, re.I)
                            if inline_start and _roman_byline_lead(s[:inline_start.start()]):
                                s = s[inline_start.start():]
                            if _roman_byline_lead(s):
                                byline_tail = True
                                continue
                            if _byline.match(s):
                                byline_tail = True
                                continue
                            if byline_tail and _byline_cont.match(s):
                                continue
                            if (_plain_byline.match(s) or _tail_author_line.match(s)
                                    or _tail_author_name.match(s)):
                                byline_tail = True
                                continue
                            if byline_tail and _tail_affiliation_line.match(s):
                                continue
                            byline_tail = False
                            if re.search(r"[가-힣]", s) or len(re.sub(r"\s+", "", s)) < 25:
                                continue
                            line_fold = _title_fold(s)
                            if line_fold and (re.sub(r"\s+", "", s) == title
                                              or title_fold and title_fold.endswith(line_fold)):
                                continue
                            started = True
                        lines.append(s)
            value = "\n".join(lines).strip()
            if started and len(re.sub(r"\s+", "", value)) >= 120:
                return {"value": value, "page": p + 1, "box": head["box"], "from_tail": True,
                        "confidence": {"level": "mid", "source": "layoutx_tail_english_without_header",
                                       "uid_head": head["uid"]}}
    blocks = pdata[0]["unified"]
    for i, u in enumerate(blocks):
        text = (u.get("main_text") or "").strip()
        if i and text.startswith("[") and text.endswith("]") and "/" in text:
            prev = blocks[i - 1]
            value = (prev.get("main_text") or "").strip()
            if len(value) >= 200 and not re.search(r"[가-힣]", value):
                return {"value": value, "page": 1, "box": prev["box"], "from_tail": False,
                        "confidence": {"level": "mid", "source": "layoutx_bracket_abstract",
                                       "uid_head": prev["uid"]}}
    return None


def _keyword_lines(pdata, pages, doc_dir):
    english_label = re.compile(r"^\s*[\[【❙│┃|]?\s*key[\s-]*(?:words?|terms?)\b\s*[\]】❙│┃|]?\s*[:：]?", re.I)

    def candidates(texts):
        found = []
        for text in texts:
            for line in (text or "").splitlines():
                if COMMON_KW_LINE.match(line.strip()) or english_label.match(line):
                    found.append(line.strip())
                    if len(found) >= 4:
                        return found
        return found

    found = (candidates(u.get("main_text") for p in pages for u in pdata[p]["unified"])
             or candidates(text for _, _, text in channel_lines(doc_dir)))
    if found:
        return found
    for p in pages[:2]:
        for u in pdata[p]["unified"]:
            if u["type"] != "Table":
                continue
            match = re.search(r"(?is)<td[^>]*>\s*key\s*(?:words?|terms?)\s*</td>\s*<td[^>]*>(.*?)</td>",
                              u.get("main_text") or "")
            if match and (terms := re.sub(r"<[^>]*>", " ", match[1]).strip()) and "," in terms:
                return ["Keywords: " + terms]
    return []


_TAIL_TITLE_STOP = re.compile(
    r"(?i)^(?:references?|bibliography|abstracts?|keywords?|key\s+words?|"
    r"acknowledg\w*|introduction|chapter|part|appendix|notes?)\b")
_TAIL_TITLE_NUMBER = re.compile(r"^\s*(?:\d{1,2}|[IVX]{1,4})[.)]?\s+")


def _title_fold(value):
    """只把有题名证据的拉丁串折成 skip_fold；正文/关键词/文献小头不供跳过。"""
    s = (value or "").strip()
    if s.startswith("(") and s.endswith(")"):
        s = s[1:-1].strip()
    if not s or re.search(r"[가-힣]", s) or KW_LINE.match(s) \
            or ABSTRACT_START.match(s) or _TAIL_TITLE_STOP.match(s) \
            or _TAIL_TITLE_NUMBER.match(s):
        return None
    if re.search(r"https?://|www\.|\bdoi\b|10\.\d{4,}/", s, re.I):
        return None
    # 与 _collect_abstract 的 _fold 同一口径：NFKC 折兼容字形、弯撇号归直、去大小写。
    s = unicodedata.normalize("NFKC", s).replace(u"’", "'").replace(u"‘", "'")
    fold = _fold(s)
    if len(fold) < 15 or len(re.findall(r"[A-Za-z]", s)) < 15:
        return None
    return fold


def _tail_skip_fold(pdata, head, meta):
    """尾页英摘头的跳过题名：同栏、有英题证据的块；否则退回 metadata 英题。"""
    meta_fold = _title_fold((meta.get("title_en") or {}).get("value"))
    if head is None or head["page"] <= 1 or head["page"] - 1 not in pdata:
        return meta_fold
    page = pdata[head["page"] - 1]
    boundary = _page_col_boundary(page)
    head_col = _col_of_b(head, boundary, page["w"])
    for u in sorted(page["unified"], key=lambda x: x["box"][1]):
        if u.get("cross_page", {}).get("role") or u["uid"] == head["uid"]:
            continue
        if u["box"][1] <= head["box"][3] - 2 or u["type"] not in ("Section-header", "Text"):
            continue
        if boundary is not None and _col_of_b(u, boundary, page["w"]) != head_col:
            continue
        lines = [x.strip() for x in (u.get("main_text") or "").splitlines() if x.strip()]
        if not lines:
            continue
        cand = _title_fold(lines[0])
        if not cand:
            continue
        if meta_fold and (cand == meta_fold or cand.startswith(meta_fold)
                          or meta_fold.startswith(cand) or _gdice(cand, meta_fold) >= 0.85):
            # 返回完整英题折叠值: 尾页题名常断成两段, 只取前段会让后段混入摘要正文。
            return meta_fold
        if u["type"] == "Section-header" and len(cand) >= 25:
            return cand
    return meta_fold


# LX-ABS-01: 首页摘要被页脚截断时的保守续接。只在末行明显未完结、且续页同栏出现
# 正文并以关键词行收口时才补空；完整摘要与无关键词锚点的续页一律原样返回。
_KCI_FOOTER_LINE = re.compile(
    r"^\s*(?:https?://)?(?:www\.)?kci\.go\.kr/?\s*$", re.I)
_KO_ABSTRACT_END = re.compile(
    u"(?:[.!?。！？…][\\)\\]\\}\"'”’]*|(?:다|요|죠|네|군)[\\)\\]\\}\"'”’]*)$")
_KO_NEW_SECTION = re.compile(u"^\\s*(?:[IVX]{1,4}\\.|[0-9]{1,2}\\.)\\s+\\S")


def _is_kci_footer_line(line):
    return bool(_KCI_FOOTER_LINE.match(line or ""))


def _footer_only_uids(pdata):
    uids = set()
    for u in pdata[0]["unified"]:
        lines = [x.strip() for x in (u.get("main_text") or "").splitlines() if x.strip()]
        if lines and all(_is_kci_footer_line(x) for x in lines):
            uids.add(u["uid"])
    return uids


def _same_abstract_column(u, ref_span, boundary, width, col):
    if u["type"] in ("Text", "Section-header") and boundary is not None:
        return _col_of_b(u, boundary, width) == col
    x1, x2 = u["box"][0], u["box"][2]
    a1, a2 = ref_span
    overlap = max(0.0, min(x2, a2) - max(x1, a1))
    return overlap >= max(40.0, 0.6 * min(x2 - x1, a2 - a1))


def _prose_page_header(u):
    """跨页续段被误标 Page-header 的版式证据: 多行、韩文主导的长行段落。

    运行页眉是单行短刊名; 摘要续段则整块由 20 字以上韩文句子构成。
    """
    if u.get("type") != "Page-header" or u.get("cross_page", {}).get("role"):
        return False
    lines = [x.strip() for x in (u.get("main_text") or "").splitlines() if x.strip()]
    body = [x for x in lines if len(x) >= 20]
    if len(body) < 3:
        return False
    return sum(1 for x in body if re.search(u"[가-힣]", x)) >= 2


def _korean_abstract_cross_page(pdata, pages, head, text, uids):
    """返回 (text, uids, continued); 不改变原文空格/标点, 不覆盖完整摘要。"""
    if not text or not uids or len(pages) < 2 or 1 not in pdata:
        return text, uids, False
    original_lines = text.splitlines()
    body_lines = [x for x in original_lines if x.strip() and not _is_kci_footer_line(x.strip())]
    if not body_lines:
        return text, uids, False
    if _KO_ABSTRACT_END.search(body_lines[-1].strip()):
        return text, uids, False  # 首页已完整: 零改动(含原有页脚)

    footer_uids = _footer_only_uids(pdata)
    kept_uids = [x for x in uids if x not in footer_uids]
    boxes = [u["box"] for u in pdata[0]["unified"]
             if u["uid"] in kept_uids and u["uid"] != head["uid"]]
    if not boxes:
        boxes = [head["box"]]
    ref_span = (min(b[0] for b in boxes), max(b[2] for b in boxes))
    boundary0 = _page_col_boundary(pdata[0])
    head_col = _col_of_b(head, boundary0, pdata[0]["w"])
    page = pdata[1]
    boundary = _page_col_boundary(page)
    cont_lines, cont_uids, saw_kw = [], [], False
    for u in sorted(page["unified"], key=lambda x: (x["box"][1], x["box"][0])):
        if u.get("cross_page", {}).get("role") or u["type"] in (
                "Page-footer", "Page-number", "Footnote"):
            continue
        if u["type"] == "Page-header" and not _prose_page_header(u):
            continue
        if not _same_abstract_column(u, ref_span, boundary, page["w"], head_col):
            continue
        first = next((x.strip() for x in (u.get("main_text") or "").splitlines() if x.strip()), "")
        if u["type"] == "Section-header" or _ABS_ANY.match(first) or _ABS_STOP.match(first) \
                or _KO_NEW_SECTION.match(first):
            break
        block = []
        for ln in (u.get("main_text") or "").splitlines():
            s = ln.strip()
            if not s or _is_kci_footer_line(s):
                continue
            if is_abs_boundary(s) or _ABS_ANY.match(s) or _ABS_STOP.match(s) \
                    or _KO_NEW_SECTION.match(s):
                saw_kw = bool(is_abs_boundary(s))
                break
            block.append(s)
        if block:
            cont_lines.extend(block)
            cont_uids.append(u["uid"])
        if saw_kw:
            break
    if not saw_kw or not cont_lines:
        return text, uids, False
    new_lines = [x for x in original_lines if not _is_kci_footer_line(x.strip())] + cont_lines
    new_uids = list(dict.fromkeys(kept_uids + cont_uids))
    return "\n".join(new_lines).strip(), new_uids, True


_BRACKETED_ENGLISH_ABSTRACT_HEAD = re.compile(r"(?:\[\s*abstract\s*\]|【\s*abstract\s*】)", re.I)
_QUOTED_KOREAN_ABSTRACT_HEAD = re.compile(
    r'^[■◆●○▪※]\s*(?:국문\s*)?초\s*록\s*[:：]?\s*(?:"(.+)"|“(.+)”)\s*$')


def _english_heading_on_page(page):
    return any(u["box"][1] <= .35 * page["h"] and (
        _BRACKETED_ENGLISH_ABSTRACT_HEAD.fullmatch((u.get("main_text") or "").strip())
        or ABS_HEAD_EN.fullmatch((u.get("main_text") or "").strip()))
        for u in page["unified"])


def _korean_tail_reading_pages(pdata, p):
    """Use an existing two-page paragraph link when an English section bounds it."""
    page = pdata[p]
    following = pdata.get(p + 1)
    links = [u for u in page["unified"] if u.get("cross_page", {}).get("role") == "tail"
             and u["cross_page"].get("pages") == [p + 1, p + 2]]
    if not links:
        if following and not _english_heading_on_page(following) and any(
                u["type"] == "Text" and u["box"][1] <= .34 * following["h"]
                and len((u.get("main_text") or "")) >= 80 and _hangul_ratio(u.get("main_text")) >= .6
                for u in following["unified"]):
            return ()
        return (page,)
    next_section = pdata.get(p + 2)
    if len(links) != 1 or not following or not next_section or not _english_heading_on_page(next_section):
        return ()
    tail = links[0]
    linked = tail["cross_page"].get("joined") or []
    if len(linked) != 2 or linked[0] != tail["uid"]:
        return ()
    head = next((u for u in following["unified"] if u["uid"] == linked[1]
                 and u.get("cross_page", {}).get("role") == "head"), None)
    if head is None:
        return ()
    # The stitched box mixes page coordinates. Recover the original tail position.
    boxes = [next((b["box"] for b in blocks if b.get("text") and
                   .5 * page["h"] <= b["box"][1] and
                   b["box"][2] - b["box"][0] >= .38 * page["w"]), None)
             for blocks in (tail.get("members") or {}).values()]
    boxes = [b for b in boxes if b is not None]
    if len(boxes) < 2 or max(b[1] for b in boxes) - min(b[1] for b in boxes) > .025 * page["h"]:
        return ()
    tail_here = dict(tail, box=boxes[0], cross_page={})
    start = dict(page, unified=[tail_here if u is tail else u for u in page["unified"]])
    continuation = dict(following, unified=[
        u for u in following["unified"] if u["box"][1] >= head["box"][3] - 2 and u is not head])
    return start, continuation


def _quoted_korean_tail_abstract(pdata, pages, title):
    """Read a marked Korean summary page headed by the article's quoted title."""
    title_key = re.sub(r"[^가-힣0-9]", "", title or "")
    if len(title_key) < 8:
        return None
    candidates = []
    for p in pages[max(1, len(pages) // 2):]:
        page = pdata[p]
        width, height = page["w"], page["h"]
        if not any(_QUOTED_KOREAN_ABSTRACT_HEAD.fullmatch(" ".join((u.get("main_text") or "").split()))
                   for u in page["unified"]):
            continue
        reading = _korean_tail_reading_pages(pdata, p)
        if not reading:
            continue
        blocks = sorted(reading[0]["unified"], key=lambda u: (u["box"][1], u["box"][0]))
        if len(reading) == 2:
            blocks += [dict(u, box=[u["box"][0], u["box"][1] + height,
                                    u["box"][2], u["box"][3] + height])
                       for u in sorted(reading[1]["unified"], key=lambda u: (u["box"][1], u["box"][0]))]
        for i, head in enumerate(blocks):
            if (head["type"] not in ("Text", "Section-header")
                    or head.get("cross_page", {}).get("role") or head["box"][1] > .35 * height):
                continue
            heading = " ".join((head.get("main_text") or "").split())
            match = _QUOTED_KOREAN_ABSTRACT_HEAD.fullmatch(heading)
            if not match:
                continue
            quoted_key = re.sub(r"[^가-힣0-9]", "", match.group(1) or match.group(2))
            if len(quoted_key) < 8 or not (quoted_key.startswith(title_key) or title_key.startswith(quoted_key)):
                continue
            parts, uids = [], []
            bottom = head["box"][3]
            for u in blocks[i + 1:]:
                x0, y0, x1, y1 = u["box"]
                if abs(x0 - head["box"][0]) > .06 * width or y0 < bottom - 2:
                    continue
                if u["type"] in ("Page-header", "Page-footer", "Page-number", "Footnote"):
                    continue
                gap = y0 - bottom
                if y0 >= height > bottom and len(reading) == 2:
                    gap = 0  # The stitched paragraph already accounts for the page break.
                if u["type"] != "Text" or gap > .11 * height or u.get("cross_page", {}).get("role"):
                    break
                lines = []
                stopped = False
                for line in (u.get("main_text") or "").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    if (is_abs_boundary(line) or _ABS_STOP.match(line) or ABS_HEAD_EN.match(line)
                            or _is_korean_region_head(dict(u, main_text=line))):
                        stopped = True
                        break
                    lines.append(line)
                body = "\n".join(lines)
                if x1 - x0 < .38 * width or len(re.findall(r"[가-힣]", body)) < 30 or _hangul_ratio(body) < .6:
                    break
                parts.append(body)
                uids.append(u["uid"])
                bottom = y1
                if stopped:
                    break
            text = "\n".join(parts)
            if len(text) >= 100 and re.search(r'[.!?。！？]["”’\)\]]*$', text):
                candidates.append({"value": text, "page": head["page"], "box": head["box"],
                                   "end_page": head["page"] + len(reading) - 1,
                                   "confidence": {"level": "mid", "source": "layoutx_quoted_korean_tail",
                                                  "uid_head": head["uid"], "body_uids": uids}})
    return candidates[0] if len(candidates) == 1 else None


_MARKED_ROMAN_BYLINE = re.compile(
    r"[A-Z][A-Za-z.'’ -]{1,30}(?:,?\s+[A-Z][A-Za-z.'’ -]{1,30})"
    r"\s*(?:\d{1,3}\))?\s*[*†‡⁕]{1,4}")


def _paired_english_title_text(text):
    lines = [line.strip() for line in _strip_supsub(text).splitlines() if line.strip()]
    if lines and _MARKED_ROMAN_BYLINE.fullmatch(lines[-1]):
        lines.pop()
    return " ".join(" ".join(lines).split())


def _paired_english_title_reading(title):
    main = _paired_english_title_text(title.get("main_text"))
    votes = {}
    for ch, blocks in (title.get("members") or {}).items():
        text = _paired_english_title_text("\n".join(b.get("text") or "" for b in blocks))
        key = re.sub(r"[^a-z0-9]", "", text.lower())
        if key:
            votes.setdefault(key, {})[ch] = text
    agreed = next(((key, readings) for key, readings in votes.items() if len(readings) >= 2), None)
    if agreed and agreed[0] != re.sub(r"[^a-z0-9]", "", main.lower()):
        return next(iter(agreed[1].values())).replace("*", "")
    return main


def _without_english_tail_note(u):
    if u["type"] != "Text":
        return u
    lines = (u.get("main_text") or "").splitlines()
    for i, line in enumerate(lines):
        if re.match(r"^\*\s+[^*]{0,80}\b(?:University|Professor|College|Institute|Lawyer)\b", line, re.I):
            return dict(u, main_text="\n".join(lines[:i]))
    return u


def paired_tail_english_region(pdata, pages, korean):
    """Find the printed title and text on the English page following a verified Korean summary."""
    if not korean or korean["end_page"] not in pages:
        return None
    p = korean["end_page"]  # The one-based Korean page number is the next zero-based index.
    page = pdata[p]
    blocks = sorted(page["unified"], key=lambda u: (u["box"][1], u["box"][0]))
    height = page["h"]
    following = pdata.get(p + 1)
    may_continue = following is not None and not _english_heading_on_page(following) and any(
        u["type"] == "Text" and u["box"][1] <= .34 * following["h"]
        and len(re.findall(r"[A-Za-z]{2,}", u.get("main_text") or "")) >= 16
        and _hangul_ratio(u.get("main_text")) <= .1 for u in following["unified"])
    visible = [u for u in blocks if u["type"] not in ("Page-footer", "Page-number", "Footnote")]
    for i, head in enumerate(visible[:-2]):
        if not (.06 * height <= head["box"][1] <= .27 * height
                and _BRACKETED_ENGLISH_ABSTRACT_HEAD.fullmatch((head.get("main_text") or "").strip())):
            continue
        title, first = visible[i + 1:i + 3]
        if (title["type"] not in ("Text", "Section-header") or first["type"] != "Text"
                or title["box"][1] < head["box"][3] - 2 or title["box"][1] > .33 * height
                or first["box"][1] < title["box"][3] - 2 or first["box"][1] > .49 * height
                or first["box"][2] - first["box"][0] < .45 * page["w"]):
            continue
        name, _, body = _strip_supsub(first.get("main_text")).partition("\n")
        text = _paired_english_title_reading(title)
        if (not _MARKED_ROMAN_BYLINE.fullmatch(name.strip()) or not 20 <= len(text) <= 480
                or len(re.findall(r"[A-Za-z]{2,}", text)) < 5
                or len(re.findall(r"[A-Za-z]{2,}", body)) < 20
                or _hangul_ratio(text) > .05 or ABSTRACT_START.match(text)):
            continue
        local_title = dict(title, main_text=text)
        selected = [local_title if u is title else dict(first, main_text=body) if u is first
                    else _without_english_tail_note(u)
                    for u in blocks if not _is_kci_footer_line((u.get("main_text") or "").strip())]
        reading = {p: dict(page, unified=selected)}
        if may_continue and p + 1 == pages[-1]:
            reading[p + 1] = dict(following, unified=[
                _without_english_tail_note(u) for u in following["unified"]
                if not _is_kci_footer_line((u.get("main_text") or "").strip())])
        text = re.sub(r"(?<=[A-Za-z])\s*([’'])\s*(?=[a-z])", r"\1", text)
        if may_continue and len(reading) == 1:
            return text, title, None
        content, uids = _collect_abstract(reading, pages, local_title, max_pages=len(reading))
        if len(content) >= 140 and re.search(r'[.!?]["”’\)\]]*$', content):
            return text, title, {
                "value": content, "page": head["page"], "box": head["box"], "from_tail": True,
                "end_page": max(reading) + 1,
                "confidence": {"level": "mid", "source": "layoutx_paired_tail_english",
                               "uid_head": head["uid"], "body_uids": uids}}
        return text, title, None
    return None


def _extend_keyword_bounded_front_abstract(pdata, head, text, uids):
    """Keep additional Korean prose between the printed Korean header and keywords."""
    lines = (head.get("main_text") or "").splitlines()
    if not text or not lines or not _ABS_HEAD_KO_MARKED.fullmatch(lines[0].strip()):
        return text, uids
    page_index = head["page"] - 1
    page = pdata[page_index]
    boundary = _page_col_boundary(page)
    col = _col_of_b(head, boundary, page["w"])
    span = (head["box"][0], head["box"][2])
    bottom = head["box"][3]
    has_keywords = any(
        u["type"] in ("Text", "Section-header") and not u.get("cross_page", {}).get("role")
        and (u is head or bottom - 2 <= u["box"][1] <= bottom + .62 * page["h"])
        and _same_abstract_column(u, span, boundary, page["w"], col)
        and any(COMMON_KW_LINE.match(line.strip()) for line in (u.get("main_text") or "").splitlines())
        for u in page["unified"])
    if not has_keywords:
        return text, uids
    longer, extra_uids = _collect_abstract(
        pdata, range(page_index + 1), head, max_pages=1, korean=True)
    if longer.startswith(text + "\n") and len(longer) >= len(text) + 20:
        return longer, extra_uids
    return text, uids


_EN_TAIL_ABSTRACT_LABEL = re.compile(
    r"^(?:[<〈＜\[(【]\s*(?:abstract|초\s*록)\s*[>〉＞\])】]|abstract\s*[:：])", re.I)
_EN_TAIL_KEYWORDS_LABEL = re.compile(
    r"^[\s*#■◆\[【|]*key[\s-]*words?\b", re.I)
_EN_TAIL_NOTE_MARK = re.compile(r"\$\s*\^\s*\{\s*[\d*†‡), ]+\}\s*\$")
_EN_TAIL_BODY_LABEL = re.compile(
    r"^(?:[(【\[]\s*(?:purpose|objective|background|aims?)\s*[)】\]]|"
    r"(?:purpose|objective|background|aims?)\s*[:：])\s*", re.I)
_EN_TAIL_ORG = re.compile(
    r"\b(?:univ(?:ersity)?|college|school|faculty|department|institute|academy|hospital|"
    r"laborator(?:y|ies)|seminary|cent(?:er|re)|foundation|national assembly|"
    r"professor|lecturer|researcher|postdoc(?:toral)?|doctoral|"
    r"ph\.?\s*d\.?\s+candidate)\b", re.I)
_EN_TAIL_AUTHOR_WORD = r"[A-Z][A-Za-z.'’\-]+"
_EN_TAIL_NAME = re.compile(
    rf"{_EN_TAIL_AUTHOR_WORD}(?:,?\s+{_EN_TAIL_AUTHOR_WORD}){{1,3}}"
    r"(?:\s*[*†‡¹²³⁴⁵⁶⁷⁸⁹]+)?")
_EN_TAIL_CLAUSE = re.compile(
    r"\b(?:a|an|this|these|those|we|they|the authors|is|are|was|were|has|have|"
    r"contributes?|compares?|examines?|investigates?|provides?|suggests?|shows?|"
    r"reveals?|found|using)\b", re.I)


def _english_tail_key(value):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", _strip_supsub(value or "")).lower())


def _english_tail_credit(line):
    """Recognize a printed name or affiliation before prose on an abstract page."""
    line = _EN_TAIL_NOTE_MARK.sub("", _strip_supsub(line)).strip(" \t*")
    if not line or len(line) > 260 or ABSTRACT_START.match(line) or _EN_TAIL_BODY_LABEL.match(line):
        return False
    if _EN_TAIL_ORG.search(line):
        return _hangul_ratio(line) < .1 and not _EN_TAIL_CLAUSE.search(line)
    parts = re.split(r"\s*(?:[·ㆍ•&;]|\band\b)\s*", line)
    if all(_EN_TAIL_NAME.fullmatch(part.strip()) for part in parts):
        return True
    # A title-cased or uppercase affiliation in parentheses can have OCR misspellings.
    name, paren, affiliation = line.partition("(")
    return bool(paren and _EN_TAIL_NAME.fullmatch(name.strip()) and re.fullmatch(
        r"[A-Z][A-Za-z.\-]+(?: +[A-Z][A-Za-z.\-]+){1,6}\)", affiliation))


def _english_tail_prose(line):
    return (len(_english_tail_key(line)) >= 65
            and _hangul_ratio(line) <= .12
            and not is_abs_boundary(line)
            and not _english_tail_credit(line)
            and not line.lstrip().startswith(("<table", "http", "www.")))


def _trim_printed_english_tail_lead(pdata, abstract, title):
    """Drop a printed title/byline that the OCR reader included before the first paragraph."""
    page_index = (abstract.get("page") or 0) - 1
    if (not abstract.get("from_tail") or page_index < 1 or page_index not in pdata
            or not abstract.get("value")):
        return abstract
    lines = abstract["value"].splitlines()
    if len(lines) < 2:
        return abstract
    page = pdata[page_index]
    blocks = sorted(page["unified"], key=lambda u: (u["box"][1], u["box"][0]))
    title_key = _english_tail_key(title)
    label = next((u for u in blocks if u["box"][1] <= .45 * page["h"] and any(
        ABS_HEAD_EN.fullmatch(line.strip()) or _EN_TAIL_ABSTRACT_LABEL.match(line.strip())
        or (line[:9].lower() == "abstract " and _english_tail_credit(line[9:]))
        for line in (u.get("main_text") or "").splitlines()[:2])), None)
    title_block = next((u for u in blocks if len(title_key) >= 25
                        and u["type"] in ("Text", "Section-header")
                        and u["box"][1] <= .45 * page["h"]
                        and any(_english_tail_key(line) == title_key
                                for line in (u.get("main_text") or "").splitlines()[:3])), None)
    if label is None and (title_block is None or not any(
            _EN_TAIL_KEYWORDS_LABEL.match(line) for u in blocks
            if u["box"][1] >= title_block["box"][3] - 2
            for line in (u.get("main_text") or "").splitlines())):
        return abstract

    start_y = min(u["box"][1] for u in (label, title_block) if u is not None)
    possible_starts = {_english_tail_key(line) for line in lines[1:8] if _english_tail_prose(line)}
    before_body = set()
    printed_titles = set()
    body_starts = {}
    for block in blocks:
        if (block["box"][1] < start_y - 2 or block["box"][1] > .84 * page["h"]
                or block["type"] not in ("Text", "Section-header")):
            continue
        wide = block["box"][2] - block["box"][0] >= .50 * page["w"]
        source_lines = [line.strip() for line in (block.get("main_text") or "").splitlines() if line.strip()]
        for i, raw in enumerate(source_lines):
            key = _english_tail_key(raw)
            if not key:
                continue
            known_title = bool(title_key and len(key) >= 19 and
                               (title_key.startswith(key) or title_key.endswith(key) or key == title_key))
            if known_title or (block is label and i == 1 and len(source_lines) <= 3
                               and not raw.endswith((".", "!", "?")) and not ABSTRACT_START.match(raw)
                               and not _EN_TAIL_BODY_LABEL.match(raw)):
                printed_titles.add(key)
            if block["type"] == "Text" and wide and key in possible_starts:
                body_starts.setdefault(key, (block["uid"], frozenset(before_body), frozenset(printed_titles)))
            before_body.add(key)

    for index, line in enumerate(lines[:8]):
        if index == 0 or not _english_tail_prose(line):
            continue
        evidence = body_starts.get(_english_tail_key(line))
        if evidence is None:
            continue
        uid, preceding, title_lines = evidence
        credits = [(part, _english_tail_key(part)) for part in lines[:index] if part.strip()]
        if not credits or not all(
                (key in preceding and (_english_tail_credit(part) or key in title_lines))
                or (_english_tail_credit(part) and len(key) >= 8 and any(
                    seen.startswith(key) or seen.endswith(key) for seen in preceding))
                for part, key in credits):
            return abstract
        text = "\n".join(lines[index:]).strip()
        text = re.sub(r"^abstract\s*[:：]\s*", "", text, flags=re.I)
        if len(_english_tail_key(text)) < 110:
            return abstract
        return dict(abstract, value=text, confidence=dict(
            abstract.get("confidence") or {}, lead_rule="printed_tail_2", uid_body_start=uid))
    return abstract


_LATEX_COMMAND = re.compile(r"\\[A-Za-z]+")
_AFFIX_VALUE = re.compile(r"(?=.*[가-힣])[-가-힣'\"(),·/+]+")


def _printed_abstract_key(text):
    quotes = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "−": "-"})
    return "".join(unicodedata.normalize("NFKC", text).translate(quotes).split())


def _only_affixes_replace_math(original, alternate):
    """Each changed passage must trade multiple TeX commands for Hangul affix text."""
    a = b = 0
    repaired = False
    matcher = difflib.SequenceMatcher(None, original, alternate, autojunk=False)
    for i, j, size in matcher.get_matching_blocks():
        if 0 < size < 10:
            continue
        old, new = original[a:i], alternate[b:j]
        if old != new:
            if len(_LATEX_COMMAND.findall(old)) < 2 or not _AFFIX_VALUE.fullmatch(new):
                return False
            repaired = True
        a, b = i + size, j + size
    return repaired


def _repair_printed_english_affixes(pdata, abstract, source_pdf):
    """Switch an entire selected OCR block only when its PDF crop confirms every character."""
    value = abstract.get("value") or ""
    confidence = abstract.get("confidence") or {}
    body_uids = set(confidence.get("body_uids") or ())
    if (not source_pdf or not body_uids or len(_LATEX_COMMAND.findall(value)) < 4
            or not os.path.isfile(source_pdf)):
        return abstract

    candidates = []
    for page_index, page in pdata.items():
        for block in page["unified"]:
            if (block["uid"] not in body_uids or block["type"] != "Text"
                    or (block.get("cross_page") or {}).get("role")):
                continue
            original = (block.get("main_text") or "").strip()
            if len(_LATEX_COMMAND.findall(original)) < 4 or value.count(original) != 1:
                continue
            original_key = _printed_abstract_key(original)
            alternatives = []
            for entry in block.get("readings") or ():
                alternate = (entry.get("text") or "").strip()
                if (not alternate or _LATEX_COMMAND.search(alternate)
                        or not re.search(r"[가-힣]", alternate)):
                    continue
                alternate_key = _printed_abstract_key(alternate)
                if _only_affixes_replace_math(original_key, alternate_key):
                    alternatives.append((entry.get("ch"), alternate, alternate_key))
            if alternatives:
                candidates.append((page_index, page, block, original, alternatives))
    if not candidates:
        return abstract

    import pypdfium2 as pdfium

    revised = value
    evidence = []
    try:
        with closing(pdfium.PdfDocument(source_pdf)) as pdf:
            for index, data, block, original, alternatives in candidates:
                if index >= len(pdf) or revised.count(original) != 1:
                    continue
                with closing(pdf[index]) as page, closing(page.get_textpage()) as text_page:
                    width, height = page.get_size()
                    x1, y1, x2, y2 = block["box"]
                    sx, sy = width / data["w"], height / data["h"]
                    printed = text_page.get_text_bounded(
                        left=x1 * sx - 2, right=x2 * sx + 2,
                        bottom=height - y2 * sy - 2, top=height - y1 * sy + 2)
                printed_key = _printed_abstract_key(printed)
                verified = next(((ch, text) for ch, text, key in alternatives if key == printed_key), None)
                if verified:
                    channel, text = verified
                    revised = revised.replace(original, text, 1)
                    evidence.append({"rule": "pdf_verified_hangul_affix", "page": index + 1,
                                     "uid": block["uid"], "box": block["box"], "channel": channel})
    except (OSError, ValueError, pdfium.PdfiumError):
        return abstract

    if not evidence:
        return abstract
    return dict(abstract, value=revised, confidence=dict(confidence, ocr_corrections=evidence))


def _english_from_head(pdata, pages, head, meta, tail):
    title_fold = _title_fold((meta.get("title_en") or {}).get("value")) or _tail_skip_fold(pdata, head, meta)
    limited, selected_pages, _ = _limit_english_region(pdata, pages, head)
    limited, head = _shift_head_to_marked_line(limited, head)
    limited, selected_pages = _isolate_opposite_column(limited, selected_pages, head)
    text, uids = _collect_abstract(limited, selected_pages, head, skip_fold=title_fold or None)
    return {"value": text or None, "page": head["page"], "box": head["box"], "from_tail": tail,
            "confidence": {"level": "high", "source": "layoutx_header",
                           "uid_head": head["uid"], "body_uids": uids}}


def _english_before_tail_head(pdata, head):
    page = pdata[head["page"] - 1]
    for u in sorted(page["unified"], key=lambda x: x["box"][1], reverse=True):
        if u["type"] != "Text" or u.get("cross_page", {}).get("role"):
            continue
        if not (head["box"][1] - .3 * page["h"] <= u["box"][3] <= head["box"][1] + 2):
            continue
        lines = [line.strip() for line in (u.get("main_text") or "").splitlines() if line.strip()]
        start = next((i for i, line in enumerate(lines)
                      if len(line) >= 80 and len(re.findall(r"[A-Za-z]", line)) >= 60
                      and _hangul_ratio(line) < .2 and not _english_lead_line(line)), None)
        if start is None:
            continue
        text = "\n".join(lines[start:]).strip()
        if not _wrong_english_language(text):
            return {"value": text, "page": head["page"], "box": u["box"], "from_tail": True,
                    "confidence": {"level": "mid", "source": "layoutx_tail_before_head",
                                   "uid_head": head["uid"], "body_uids": [u["uid"]]}}
    return None


def _wrong_english_language(text):
    hangul = len(re.findall(r"[가-힣]", text or ""))
    latin = len(re.findall(r"[A-Za-z]", text or ""))
    return not latin or (hangul >= 3 and hangul > latin)


def extract_abstracts(doc, out_root, *, source_pdf=None):
    doc_dir = os.path.join(out_root, doc)
    pages, pdata = read_unified(os.path.join(doc_dir, "unified"))
    meta_path = os.path.join(doc_dir, "metadata.json")
    with io.open(meta_path, encoding="utf-8") as fh:
        meta = json.load(fh)
    result = {}

    korean_tail = _quoted_korean_tail_abstract(pdata, pages, (meta.get("title") or {}).get("value"))
    hko = _head(pdata, [0], ABS_HEAD_KO) or _head_marked_korean(pdata)
    if hko is not None:
        text, uids = _collect_abstract(pdata, [0], hko, max_pages=1)
        text, uids = _extend_keyword_bounded_front_abstract(pdata, hko, text, uids)
        text, uids, _ = _korean_abstract_cross_page(pdata, pages, hko, text, uids)
        result["abstract"] = {"value": text or None, "page": 1, "box": hko["box"],
                              "confidence": {"level": "high", "source": "layoutx_header",
                                             "uid_head": hko["uid"], "body_uids": uids}}
    else:
        result["abstract"] = _inline_korean(pdata) or korean_tail or _unmarked_korean(pdata)
    if not result["abstract"].get("value"):
        result["abstract"] = (korean_tail or _second_page_korean_abstract(pdata, meta.get("title"))
                              or _channel_korean(doc_dir) or result["abstract"])
    else:
        # 统一块被标 review(渠道异读)、或正文明显断在句中时, 取渠道读法里更完整的版本。
        # 前缀高度一致才认作同一摘要; 渠道尾部的署名/页脚行按句末标点截掉。
        conf = result["abstract"].get("confidence") or {}
        head_uid = conf.get("uid_head")
        reviewed = any(u.get("uid") == head_uid and u.get("review")
                       for u in pdata[0]["unified"])
        cur = (result["abstract"].get("value") or "").strip()
        truncated = bool(cur) and not re.search(r"[.!?。！？…\"”’)\]}]$", cur)
        if reviewed or truncated:
            alt = _channel_korean(doc_dir) or {}
            lines = [x.strip() for x in (alt.get("value") or "").splitlines() if x.strip()]
            while lines and not re.search(r"[.!?。！？…][\"”’)\]}]*$", lines[-1]):
                lines.pop()
            a = re.sub(r"\s+", "", cur)
            b = re.sub(r"\s+", "", "\n".join(lines))
            if a and b and len(a) >= 60 and \
                    difflib.SequenceMatcher(None, a[:60], b[:60]).ratio() >= 0.9:
                better = (reviewed and abs(len(b) - len(a)) <= 40
                          and difflib.SequenceMatcher(None, a, b).ratio() >= 0.95) \
                    or (truncated and len(b) >= len(a) + 20)
                if better:
                    result["abstract"] = dict(alt, value="\n".join(lines),
                                              box=result["abstract"].get("box"),
                                              page=1,
                                              confidence=dict(conf,
                                                              level="mid",
                                                              source="layoutx_inline_channel"))

    hen = _head(pdata, [0], ABS_HEAD_EN)
    tail = False
    if hen is None:
        hen = _head(pdata, list(reversed(pages[1:])), ABS_HEAD_EN)
        tail = hen is not None
    paired_english = paired_tail_english_region(pdata, pages, korean_tail) if hen is None else None
    if paired_english and paired_english[2]:
        result["abstract_en"] = paired_english[2]
    elif hen is not None:
        result["abstract_en"] = _english_from_head(pdata, pages, hen, meta, tail)
        if _wrong_english_language(result["abstract_en"].get("value")):
            tail_head = _head(pdata, list(reversed(pages[1:])), ABS_HEAD_EN)
            if tail_head is not None and tail_head["uid"] != hen["uid"]:
                tail_candidate = _english_from_head(pdata, pages, tail_head, meta, True)
                tail_text = tail_candidate.get("value") or ""
                if (len(re.findall(r"[A-Za-z]", tail_text)) < 60 or _wrong_english_language(tail_text)):
                    tail_candidate = _english_before_tail_head(pdata, tail_head) or tail_candidate
                    tail_text = tail_candidate.get("value") or ""
                if len(re.findall(r"[A-Za-z]", tail_text)) >= 60 and not _wrong_english_language(tail_text):
                    tail_candidate["confidence"]["selection_rule"] = "english_tail_over_korean_front"
                    result["abstract_en"] = tail_candidate
    else:
        result["abstract_en"] = _english_without_header(
            pdata, pages, (meta.get("title_en") or {}).get("value")) or {
            "value": None, "from_tail": False,
            "confidence": {"level": "low", "source": "layoutx_no_region"}}
    if not result["abstract_en"].get("value"):
        result["abstract_en"] = (_first_page_channel_english(doc_dir) or _english_under_title(pdata, meta)
                                 or _unlabeled_channel_english(doc_dir, meta)
                                 or _bilingual_front_abstract(doc_dir, meta)
                                 or result["abstract_en"])
    result["abstract_en"] = _trim_printed_english_tail_lead(
        pdata, result["abstract_en"], (meta.get("title_en") or {}).get("value"))
    result["abstract_en"] = _repair_printed_english_affixes(pdata, result["abstract_en"], source_pdf)
    latin_lines = []
    language = langid.classify_page(pdata[0])
    if language in ("ru", "pt", "fr"):
        latin = _latin_abs_res(pdata, pages)
        if latin["abstract"].get("value"):
            result["abstract"] = latin["abstract"]
        if not result["abstract_en"].get("value") and latin["abstract_en"].get("value"):
            result["abstract_en"] = latin["abstract_en"]
        latin_lines = latin["keywords_lines"]
        for field in ("keywords", "keywords_en"):
            if not meta.get(field) and latin[field]:
                meta[field] = latin[field]
    if language != "ru" and not result["abstract"].get("value") and result["abstract_en"].get("value"):
        result["abstract"] = dict(result["abstract_en"], confidence=dict(
            result["abstract_en"].get("confidence") or {}, fallback_from="abstract_en"))
    meta.update(result)
    meta["keywords_lines"] = list(dict.fromkeys(_keyword_lines(pdata, pages, doc_dir) + latin_lines))
    _write_meta(doc_dir, meta)
    return result
