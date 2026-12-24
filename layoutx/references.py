# -*- coding: utf-8 -*-
"""参考文献与脚注的 layout 区域适配；条目语法由 metapy.refs 提供。"""
import collections
import io
import json
import os
import re

import regress
if __package__:
    from . import reference_roles
else:
    import reference_roles
from metapy import langid, refs as grammar
from metapy.reference_text import reference_text
from metapy.common import (CONTENT_TYPES, channel_blocks, channel_lines, load_audit,
                           read_unified, save_audit)


def _meta_path(doc_dir):
    return os.path.join(doc_dir, "metadata.json")


def _read_meta(doc_dir):
    with io.open(_meta_path(doc_dir), encoding="utf-8") as fh:
        return json.load(fh)


def _write_meta(doc_dir, meta):
    with io.open(_meta_path(doc_dir), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)


def _is_reference_header(u, line):
    line = line.strip()
    if not line or len(line) > 80:
        return False
    if u["type"] == "Footnote":
        return False
    if line.startswith(("▌", "■", "◆")) and reference_roles.heading(line):
        return True
    label = r"(?:Referências\s+bibliográficas|" + regress.REF_HEAD.pattern + r")"
    if u["type"] == "Section-header":
        return bool(re.fullmatch(
            r"[-–—<(<【\[]?\s*(?:[IVX0-9.、\s]*\)?\s*)?"
            + label + r"\s*[>\)】\]]?\s*(?:[-–—:：].*)?", line, re.I))
    return bool(re.fullmatch(r"[-–—<(<【\[]?\s*" + label + r"\s*[>\)】\]]?",
                             line, re.I))


_APPENDIX_HEADING = re.compile(
    r"^\s*(?:#+\s*)?[\[〈<【(]?\s*(?:부\s*록|appendi(?:x|ces))(?=$|[\s\]〉>】):：.\d])", re.I)


def _before_appendix(pdata, pages, headers, density, start):
    """Recover a continuous printed list when the supplied tail starts in an appendix."""
    if not headers or headers[-1][0] >= start or any(p >= start for p in density):
        return None
    head = headers[-1]
    first = head[0]
    if first < len(pages) // 2 or first + 2 > start:
        return None
    for p in range(first, start + 1):
        if p not in pdata:
            return None
        if p >= first + 2 and p not in density:
            for unit in pdata[p]["unified"]:
                if unit["type"] == "Section-header" and _APPENDIX_HEADING.match(unit.get("main_text") or ""):
                    return head, p, unit["uid"]
        if p not in density:
            return None
    return None


def reference_region(pdata, pages, *, audit=None):
    """节头 + 条目密度共同确定页区间，返回页集合与首页节头位置。"""
    headers = []
    for p in pages:
        for u in pdata[p]["unified"]:
            for line in (u.get("main_text") or "").splitlines():
                if _is_reference_header(u, line):
                    headers.append((p, u["uid"], u["box"][1], u["box"][3]))
                    break
    in_ref = {p for p in pages if pdata[p].get("in_ref")}
    dense = []
    density = {}
    for p in pages:
        text = "\n".join((u.get("main_text") or "") for u in pdata[p]["unified"]
                         if u["type"] in CONTENT_TYPES)
        numbered = len(re.findall(r"(?m)^\s*(?:\[\d{1,3}\]|\d{1,3}[.)])\s+", text))
        years = len(re.findall(r"(?:19|20)\d{2}", text))
        score = len(grammar.AY_HEAD.findall(text)) + numbered
        if (len(grammar.AY_HEAD.findall(text)) >= 4 and years >= 4) or (numbered >= 4 and years >= 4):
            dense.append(p)
            density[p] = score
    def early_header_page():
        if not headers:
            return None
        page = headers[0][0]
        return page if density.get(page, 0) >= 4 or density.get(page + 1, 0) >= 4 else None

    early = early_header_page()
    if in_ref:
        start = min(in_ref)
        recovered = _before_appendix(pdata, pages, headers, density, start)
        if recovered:
            head, end, appendix = recovered
            if audit is not None:
                audit["recovered_before_appendix"] = {
                    "start": head[0] + 1, "end": end, "heading": head[1],
                    "appendix": appendix, "old_start": start + 1}
            return set(range(head[0], end)), head
        # Earlier table-of-contents entries can sit next to citation-heavy
        # body pages. Extend only along a continuous bibliography region.
        if early is not None and early < start and (
                early == start - 1 or all(p in density for p in range(early, start))):
            start = early
    elif early is not None:
        start = early
    elif headers and density.get(headers[-1][0], 0) >= 4:
        start = headers[-1][0]
    elif headers and langid.classify_page(pdata[0]) in ("ru", "pt", "fr"):
        start = headers[-1][0]
    else:
        # 正文引文也可能很密集；无节头时取书目证据最强的后半部连续尾区。
        tail = [p for p in dense if p >= len(pages) // 2]
        if len(tail) < 2:
            return set(), None
        peak = max(density[p] for p in tail)
        start = min(p for p in tail if density[p] >= .7 * peak)
    stop = set()
    for p, uid, y1, y3 in headers:
        if p > start and any(pdata[p]["unified"][i]["uid"] == uid and
                             re.search(r"(?i)감사의\s*글|acknowledg", pdata[p]["unified"][i]["main_text"] or "")
                             for i in range(len(pdata[p]["unified"]))):
            stop.add(p)
    end = min(stop) if stop else pages[-1] + 1
    selected = {p for p in range(start, end) if p in pages}
    head = next((h for h in headers if h[0] == start), None)
    return selected, head


ADMIN_RE = re.compile(
    r"투고일|최초접수일|논문접수일|심사일|심사\(수정\)일|심사완료일자|게재확정일|"
    r"본\s*연구는.*지원에\s*의하여|제\s*\d+\s*저자|교신\s*저자|"
    r"관심분야|저자의\s*소속과\s*직위|정회원|우수회원", re.I)
_KOREAN_SUBMISSION_DATE = re.compile(
    r"(?:^|SEP(?:SEP)?|(?<=\s))\s*[■□▣▪*•·\[【(]*\s*(?:논\s*문\s*|최\s*초\s*|수\s*정\s*본\s*|"
    r"(?:수\s*정\s*)?(?:원|윈|완)\s*고\s*)?"
    r"(?:접\s*수|투\s*고|심\s*사(?:\s*\(\s*수\s*정\s*\)|\s*완\s*료)?"
    r"|수\s*정(?:\s*제\s*출)?|[게계]\s*재\s*(?:확\s*정|승\s*인|신\s*청))(?:\s*일\s*자?)?"
    r"\s*[:：]?\s*(?:19|20)\d{2}\s*[년./-]", re.M)
ADMIN_DATE_RE = re.compile(
    # 投稿状态标签 + 日期：覆盖 Month, D, YYYY / D Month YYYY / (1st) Month D, YYYY
    # 及 Revised(1st: ..., 2nd: ...) 重复修订状态；标签前需行首/项目符号/空白，
    # 避免命中 “Death Attitude Profile-Revised: ...” 这类书名和普通出版日期。
    r"(?:^|[•\s])(?:Received|Revised|Accepted)"
    r"(?:\s*\([^)]*\))?\s*:\s*"
    r"(?:\d{4}|\(\d+(?:st|nd|rd|th)\)|"
    r"[A-Z][a-z]+\s*,?\s*\d{1,2}(?:\s*,?\s*(?:19|20)\d{2})?|"
    r"\d{1,2}\s+[A-Z][a-z]+\s+(?:19|20)\d{2})"
    r"|(?:^|[•\s])Revised\s*\(\s*\d+(?:st|nd|rd|th)?\s*:\s*"
    r"(?:[A-Z][a-z]+\s+\d{1,2}|\d{1,2}\s+[A-Z][a-z]+)", re.I)
ABSTRACT_RE = re.compile(r"^(?:This\s+study|The\s+purpose\s+of\s+this\s+study|"
                         r"In\s+this\s+study|Abstract\b|본\s*연구는|본고는)", re.I)
DISCOURSE_RE = re.compile(
    r"^(?:정리하면|하지만|따라서|이와\s*같은|이러한|트럼프|바이든|백악관의|"
    r"도서국들을|앞에서|면서|특히|또한|첫째|둘째|셋째|넷째|마지막으로)")

# 英文摘要尾边界：摘要头必须独立成行；题名/正文中的 Abstract 不算。
_EN_ABSTRACT_HEAD_RE = re.compile(r"^Abstract\s*(?:[:：\-–—]\s*)?$", re.I)
_BRACKETED_ABSTRACT_HEAD = re.compile(r"^[<〈＜\[【]\s*Abstract\s*[>〉＞\]】]\s*[:：]?$", re.I)
_RUNNING_JOURNAL_LINE = re.compile(r"^[A-Z][A-Za-z &]+Vol\.\d+.*\d+\s*$")
_AUTHOR_BIO_START = re.compile(
    r"^\s*[*▪■□]\s*(?:[가-힣]\s*){2,5}(?:은|는)\s+"
    r".{0,120}(?:학위\s*를\s*취득|재직\s*중|현재\s*.*?(?:교수|박사과정))")
_AUTHOR_BIO_INLINE = re.compile(
    r"(?:^|\s)[가-힣]{2,4}\([^)\n]{1,20}\):\s*[^\n]*(?:박사과정|재직\s*중|학위\s*를\s*취득)")
_AUTHOR_CAREER_LINE = re.compile(
    r"^[·▪■•-]\s*(?:19|20)\d{2}년\s*[:：]?\s*.*(?:학사|석사|박사|교수|재직|현재)")
_AUTHOR_AFFILIATION_LINE = re.compile(r"^[가-힣]{2,5}\s*\([^()\d]*(?:대학교|대학원|연구소|연구원)[^()\d]*\)$")
_EN_ABSTRACT_BODY_RE = re.compile(
    r"^(?:This\s+(?:paper|study|article|research|work)|"
    r"In\s+this\s+(?:paper|study|article|work)|"
    r"The\s+purpose\s+of\s+this\s+(?:paper|study|article)|"
    r"The\s+present\s+study|"
    r"We\s+(?:compared|investigated|examined|propose|argue))", re.I)
_EN_ABSTRACT_TAIL_RE = re.compile(r"^(?:Keywords?|Key\s+words)\b\s*[:：]?\s*", re.I)


def _trim_author_tail(entry):
    lines = (entry.get("text") or "").splitlines()
    cut = None
    for i, line in enumerate(lines):
        if not re.match(r"^\s*[\[【〈<]*\s*(?:정회원|우수회원|관심분야)", line):
            continue
        cut = i
        if i and re.fullmatch(r"[가-힣\s]{2,10}\([A-Za-z][^)]*\)", lines[i - 1].strip()):
            cut = i - 1
        break
    if cut is None:
        return entry
    return dict(entry, text="\n".join(lines[:cut]).strip())


def is_valid_reference(entry):
    text = (entry.get("text") or "").strip()
    if (not text or ADMIN_RE.search(text) or _KOREAN_SUBMISSION_DATE.search(text)
            or _BRACKETED_ABSTRACT_HEAD.fullmatch(text) or _RUNNING_JOURNAL_LINE.fullmatch(text)
            or _AUTHOR_BIO_START.match(text) or _AUTHOR_BIO_INLINE.search(text) or _AUTHOR_CAREER_LINE.match(text)
            or _AUTHOR_AFFILIATION_LINE.fullmatch(text)
            or ADMIN_DATE_RE.search(text) or re.match(r"^\s*(?:Received|Revised|Accepted)\s*[:：]", text, re.I)
            or ABSTRACT_RE.match(text)):
        return False
    if re.match(r"^(?:Keywords?|Key\s+words)\s*[:：]", text, re.I):
        return False
    if DISCOURSE_RE.match(text) and not re.search(r"https?://|doi\.|『|「|『", text, re.I):
        return False
    return True


def _best_reading(u, current, p, col, doc_heads):
    """ unified 可能选中英文摘要读法；按实际可解析条目数选择渠道证据。"""
    candidates = [current]
    for reading in u.get("readings") or []:
        if reading.get("text"):
            candidates.append(reading["text"])
    best, best_score = current, None
    seen = set()
    for text in candidates:
        text, _ = grammar._clean_lines(text, (), doc_heads)
        key = grammar._fold(text)
        if not key or key in seen:
            continue
        seen.add(key)
        block = {"p": p, "col": col, "uid": u["uid"], "u": u, "t": text}
        entries = grammar._blocks_to_entries([block])
        score = (len(entries), len(key))
        if best_score is None or score > best_score:
            best, best_score = text, score
    return best


def first_page_body_uids(pdata, ref_pages, head, *, events=None):
    """首个书目页的正文块 UID：以节头为界，按栏 + 栏内纵向阅读顺序归属。

    双栏页先读左栏再读右栏：节头所在栏之前的栏全属正文，之后的栏全属书目；
    同栏内节头之上的块属正文，节头及其下的块属书目。上游 unified 数组顺序
    不参与判断（节头可能排在正文块之前）。无节头/节头不在首页时返回空映射，
    首页维持原书目归属，纯书目页不会产生正文引文。
    """
    if not head or not ref_pages:
        return {}
    p, huid, hy1, _hy3 = head
    if p not in ref_pages or p not in pdata:
        return {}
    page = pdata[p]
    head_u = next((u for u in page["unified"] if u["uid"] == huid), None)
    if head_u is None:
        return {}
    hx0, hx1 = head_u["box"][0], head_u["box"][2]
    if hx1 - hx0 < 5:
        return {}
    label = head_u["box"] if reference_roles.heading(head_u.get("main_text")) else None
    body = set()
    for u in page["unified"]:
        if u["type"] not in CONTENT_TYPES:
            continue
        if (u.get("cross_page") or {}).get("role") == "head":
            continue
        text = (u.get("main_text") or "").strip()
        single_reference = (grammar.AY_HEAD.match(text) or re.match(
            r"^(?:대법원|헌법재판소|[^\n]{1,30}지방법원)\s+(?:18|19|20)\d{2}[.]", text))
        if _has_reference_density(text) or (grammar._cjk_ref_entry_like(text) and single_reference):
            # A citation inside a paragraph can match the author/year grammar.
            # Keep genuine bibliographies and continuation columns eligible.
            why = reference_roles.block_reason(text, u["box"], label, page.get("w"), page.get("h"))
            if why:
                body.add(u["uid"])
                if events is not None:
                    events.append(dict(page=p + 1, uid=u["uid"], heading=huid,
                                       reason=why, action="body"))
            continue
        bx0, bx1 = u["box"][0], u["box"][2]
        if bx1 <= hx0 + 2:
            body.add(u["uid"])  # 节头之前的栏：双栏左栏先读完，属正文
            continue
        if bx0 >= hx1 - 2:
            continue  # 节头之后的栏：右栏在左栏之后，属书目
        if u["box"][1] < hy1:
            body.add(u["uid"])
    return {p: body} if body else {}


def _en_abstract_body_line(text):
    """独立的英文摘要正文/关键词行，避免在书目题名里按词命中。"""
    for line in (text or "").splitlines():
        s = line.strip()
        if len(s) < 45:
            continue
        if _EN_ABSTRACT_BODY_RE.match(s) or _EN_ABSTRACT_TAIL_RE.match(s):
            return True
    return False


def _reference_column(unit, boundary):
    # The boundary is fitted from left edges. Comparing box centers moves
    # wide bibliography blocks into the adjacent abstract column.
    return int(boundary is not None and unit["box"][0] >= boundary)


def _en_abstract_companion(pdata, p, col, y, colb):
    """摘要头同栏、其下的正文/英文题名/关键词伴随证据。"""
    page = pdata[p]
    for u in page["unified"]:
        if (u.get("cross_page") or {}).get("role") == "head":
            continue
        if _reference_column(u, colb[p]) != col:
            continue
        if u["box"][1] + 2 < y:
            continue
        text = (u.get("main_text") or "").strip()
        if not text:
            continue
        if u["type"] in CONTENT_TYPES and _en_abstract_body_line(text):
            return True
        if u["type"] == "Section-header" and len(text) >= 25 \
                and re.search(r"[A-Za-z]{4}", text) and not _is_reference_header(u, text):
            return True
    return False


def _page_has_reference_header(pdata, p):
    for u in pdata[p]["unified"]:
        for line in (u.get("main_text") or "").splitlines():
            if _is_reference_header(u, line):
                return True
    return False


def _page_has_reference_density(pdata, p):
    text = "\n".join((u.get("main_text") or "") for u in pdata[p]["unified"]
                     if u["type"] in CONTENT_TYPES)
    return _has_reference_density(text)


def _has_reference_density(text):
    years = len(re.findall(r"(?:19|20)\d{2}", text))
    numbered = len(re.findall(r"(?m)^\s*(?:\[\d{1,3}\]|\d{1,3}[.)])\s+", text))
    return (len(grammar.AY_HEAD.findall(text)) >= 4 and years >= 4) or (numbered >= 4 and years >= 4)


def _reference_boundary(page):
    boundary = grammar._page_col_boundary(page)
    if boundary is not None:
        return boundary
    # A whole bibliography column can be represented by one OCR block. Use the
    # detached right-column heading and paragraph together with the left citations.
    width = page["w"]
    units = [u for u in page["unified"] if u["type"] in CONTENT_TYPES]
    for head in units:
        if not _EN_ABSTRACT_HEAD_RE.fullmatch((head.get("main_text") or "").strip()):
            continue
        x1, _, x2, bottom = head["box"]
        centre = (x1 + x2) / 2
        for body in units:
            left, top, right, _ = body["box"]
            if not (.46 * width <= left <= centre <= right and top >= bottom - 2):
                continue
            if not _en_abstract_body_line(body.get("main_text") or ""):
                continue
            opposite = [u for u in units if u["box"][2] <= left - .02 * width]
            if _has_reference_density("\n".join(u.get("main_text") or "" for u in opposite)):
                return (max(u["box"][2] for u in opposite) + left) / 2
    return None


def _en_abstract_tail(pdata, ref_pages, colb=None):
    """英文摘要结束边界；返回 (同栏禁入 {(p,col)}, 跨页禁入 {p})。

    同页有参考节头/密集书目时只封住摘要所在栏，书目栏继续；独立摘要页则从
    摘要头起跨页封到重新出现参考节头或书目密度为止。
    """
    if not ref_pages:
        return set(), set()
    if colb is None:
        colb = {p: _reference_boundary(pdata[p]) for p in ref_pages}
    col_excluded, page_excluded = set(), set()
    for p in sorted(ref_pages):
        if p not in pdata:
            continue
        for u in pdata[p]["unified"]:
            text = (u.get("main_text") or "").strip()
            if not text:
                continue
            first = text.splitlines()[0].strip()
            if len(first) > 40 or not _EN_ABSTRACT_HEAD_RE.fullmatch(first):
                continue
            col = _reference_column(u, colb[p])
            if not _en_abstract_companion(pdata, p, col, u["box"][1], colb):
                continue
            col_excluded.add((p, col))
            if _page_has_reference_header(pdata, p) or _page_has_reference_density(pdata, p):
                continue  # 同页对栏：边界只在本栏，不吞后续书目页
            for q in sorted(ref_pages):
                if q < p:
                    continue
                if q > p and (_page_has_reference_header(pdata, q)
                              or _page_has_reference_density(pdata, q)):
                    break  # 新参考节头/书目页恢复准入
                page_excluded.add(q)
    return col_excluded, page_excluded


_PAGE_TAIL_RE = re.compile(r"^\s*\d{1,4}\s*[-–—~]\s*\d{1,4}\s*\.?\s*$")


def _header_core(fold):
    """页眉核心：剥首部页码（随页变化），保留刊名/卷期等稳定部分。"""
    return re.sub(r"^\d+", "", fold or "")


def _block_header_folds(u, page_h):
    """混排块内页眉证据：页顶带至少两渠道互证同一核心。
    单一渠道的 Page-header 标签不足以定案(渠道常把续行误标页眉)。
    """
    top = 0.12 * page_h
    by_ch = {}
    for ch, units in (u.get("members") or {}).items():
        for m in units:
            if m.get("cat") not in ("Page-header", "Page-number"):
                continue
            box = m.get("box") or ()
            if len(box) >= 4 and box[1] > top:
                continue
            core = _header_core(grammar._fold((m.get("text") or "").strip()))
            if len(core) >= 6 and core[0].isalnum() and not re.search(r"www\.|https?://", core, re.I):
                by_ch.setdefault(ch, set()).add(core)
    count = collections.Counter(c for cs in by_ch.values() for c in cs)
    return {c for c, n in count.items() if n >= 2}


def _header_prefix_re(folds):
    parts = [r"\s*".join(re.escape(c) for c in f)
             for f in sorted(folds, key=len, reverse=True)]
    return re.compile(r"^\s*(?:\d{1,4}\s*)?(?:" + "|".join(parts) + r")")


def _strip_block_headers(text, folds):
    """剥块内运行页眉；返回 (净文本, 被页眉粘入的页码续行)。
    整行命中则删行；行首命中则保留其后真实续行（如 '489-523.'）。
    """
    if not text or not folds:
        return text, ""
    pat = _header_prefix_re(folds)
    kept, carry, pending = [], "", True  # 仅块首（及紧随删行后）剥页眉
    for ln in text.split("\n"):
        s = ln.strip()
        if not s:
            continue
        if pending and re.fullmatch(r"\d{1,4}", s):
            continue  # 块首独立页码行，保持待剥状态
        rest = s
        hit = False
        if pending:
            for _ in range(3):
                m = pat.match(rest)
                if not m:
                    break
                nxt = rest[m.end():].strip()
                if nxt == rest:
                    break
                rest = nxt
                hit = True
        if hit:
            if not rest:
                pending = True
                continue
            if _PAGE_TAIL_RE.match(rest):
                carry = rest
                pending = False
                continue
            pending = False
            kept.append(rest)
            continue
        if pending and _PAGE_TAIL_RE.match(s):
            carry = s
        else:
            kept.append(s)
        pending = False
    return "\n".join(kept), carry


def _reference_blocks(pdata, ref_pages, head, *, events=None):
    doc_heads = grammar._doc_heads(pdata, sorted(ref_pages))
    first_body = first_page_body_uids(pdata, ref_pages, head, events=events)
    colb = {p: _reference_boundary(pdata[p]) for p in ref_pages}
    abstract_cols, abstract_pages = _en_abstract_tail(pdata, ref_pages, colb)
    blocks = []
    for p in sorted(ref_pages):
        if p in abstract_pages:
            continue
        page = pdata[p]
        # A bracketed abstract heading is a lower bound for the tail, not a
        # reason to drop bibliography printed above it in the same column.
        caption_y = {}
        for unit in page["unified"]:
            lines = (unit.get("main_text") or "").strip().splitlines()
            if not lines or not _BRACKETED_ABSTRACT_HEAD.fullmatch(lines[0].strip()):
                continue
            col = _reference_column(unit, colb[p])
            top = unit["box"][1]
            if any(_reference_column(other, colb[p]) == col and other["box"][1] > top
                   and any(_is_reference_header(other, line) for line in (other.get("main_text") or "").splitlines())
                   for other in page["unified"]):
                continue
            caption_y[col] = min(top, caption_y.get(col, top))
        for u in page["unified"]:
            if u.get("cross_page", {}).get("role") == "head" or u["type"] not in CONTENT_TYPES:
                continue
            text = (u.get("main_text") or "").strip()
            if not text:
                continue
            if head and p == head[0] and u["uid"] == head[1]:
                lines = text.splitlines()
                text = "\n".join(lines[1:]).strip()
                if not text:
                    continue
            col = _reference_column(u, colb[p])
            if (p, col) in abstract_cols or (col in caption_y and u["box"][1] >= caption_y[col]):
                continue  # 英文摘要尾区不进书目候选
            if u["uid"] in first_body.get(p, ()):
                continue
            text = _best_reading(u, text, p, col, doc_heads)
            text, carry = _strip_block_headers(text, _block_header_folds(u, page["h"]))
            if carry and blocks:
                prev = blocks[-1]
                if prev["p"] in (p - 1, p) and not grammar._complete(prev["t"]):
                    prev["t"] = prev["t"].rstrip() + " " + carry
            if text and grammar._is_running(text, doc_heads):
                lines = text.splitlines()
                if len(lines) > 1 and _has_reference_density("\n".join(lines[1:])):
                    text = "\n".join(lines[1:]).strip()
            if not text or grammar._is_running(text, doc_heads):
                continue
            if blocks and blocks[-1]["p"] == p - 1:
                prev = blocks[-1]
                tail = prev["t"].splitlines()[-1].rstrip()
                first, _, rest = text.partition("\n")
                if (re.fullmatch(r"[가-힣]{1,6}\s*[,，]\s*(?:19|20)\d{2}[.。]", first.strip())
                        and _has_reference_density(rest)
                        and (grammar.AY_HEAD.match(tail) or grammar.DASH_HEAD.match(tail))
                        and grammar.QUOTE_TITLE.search(tail) and re.search(r"[가-힣]$", tail)
                        and prev["u"]["box"][3] >= .8 * pdata[p - 1]["h"]):
                    # The next bibliography column begins with the end of a Korean publisher name.
                    prev["t"] = prev["t"].rstrip() + first.strip()
                    text = rest.strip()
            blocks.append({"p": p, "col": col, "y": u["box"][1], "uid": u["uid"], "u": u, "t": text})
    return blocks


_FIRST_NUM_RE = re.compile(r"^\s*(\d{1,3})\s*[.)、]?\s+(.*)$", re.S)


def _cross_column_first_entry(pdata, ref_pages, head, blocks):
    """同页跨栏首条装配：节头下栏底带号头段 + 对栏顶未完续段拼成编号条目。

    仅在四项证据同时成立时拼接：头段某渠道读法行首带编号且正文无年份、句未完；
    续段位于另一栏且起点更高，首行小写起、含年份、句尾收束；次行是后继编号。
    锚点取头段的页/栏/框/uid，不按 doc ID 或具体作者配置。
    """
    if not head or head[0] not in ref_pages:
        return None
    p, huid, hy1, _hy3 = head
    page = pdata.get(p)
    if page is None:
        return None
    hu = next((u for u in page["unified"] if u["uid"] == huid), None)
    if hu is None:
        return None
    w = page.get("w") or 0
    cx = lambda b: (b["u"]["box"][0] + b["u"]["box"][2]) / 2.0
    heads = [b for b in blocks if b["p"] == p and b["uid"] != huid
             and b["y"] > hy1 and cx(b) < w * 0.5]
    for hb in heads:
        head_text, num = None, None
        for reading in (hb["u"].get("readings") or []):
            m = _FIRST_NUM_RE.match((reading.get("text") or "").strip())
            if not m or not m.group(2).strip() or m.group(1) != "1":
                continue
            candidate = m.group(2).strip()
            if re.search(r"(?:19|20)\d{2}", candidate) \
                    or candidate.endswith((".", "。", "!", "！", "?", "？")):
                continue
            head_text, num = candidate, int(m.group(1))
            break
        if not head_text:
            continue
        tails = [b for b in blocks if b["p"] == p and b["uid"] != hb["uid"]
                 and b["y"] < hb["y"] and cx(b) > w * 0.5]
        for tb in tails:
            lines = [s.strip() for s in tb["t"].splitlines() if s.strip()]
            if len(lines) < 2:
                continue
            tail, nxt = lines[0], lines[1]
            if not tail[:1].islower() or not tail.endswith((".", "。")) \
                    or not re.search(r"(?:19|20)\d{2}", tail):
                continue
            m2 = re.match(r"^\s*(\d{1,3})\s*[.)、]?\s+", nxt)
            if not m2 or int(m2.group(1)) != num + 1:
                continue
            return {"num": num, "text": "%d. %s %s" % (num, head_text, tail),
                    "page": p + 1, "col": hb["col"], "box": hb["u"]["box"],
                    "uid": hb["uid"], "block_review": hb["u"]["review"],
                    "block_level": hb["u"]["confidence"]["level"],
                    "tail": tail}
    return None


def _dated_entries(blocks, ref_pages):
    """中文/韩文 '作者. 2023.10.25, “题名”' 及其英文同构条目，按日期边界切分。"""
    boundary = re.compile(r"(?:^|(?<=[。！？；;])|(?<=\.))(?=\s*[A-Za-z一-鿿·&'’\-]{1,50}\.\s*(?:19|20)\d{2}(?:\.\d{1,2}){0,2}[,，])")
    # 日期切分片段的专用准入: 片段自身须有书目条首(作者/机构 + 日期, 或编号 +
    # 作者), 或具完整条目结构(作者头 + 引号题名/刊名/卷页); 摘要句与未完续段
    # 只有年份不构成条目证据, 不单独成条。
    head = re.compile(
        r"^\s*(?:"
        r"[一-鿿가-힣·]{2,20}\s*[.,，]?\s*(?:19|20)\d{2}(?:\.\d{1,2}){0,2}\s*[,，]"
        r"|[A-ZÀ-Ý][A-Za-zÀ-ÿ'’\-]{0,30}(?:,\s*[A-Z]\.?)?\s*[.,]?\s*"
        r"(?:19|20)\d{2}(?:\.\d{1,2}){0,2}\s*[,，]"
        r"|[A-ZÀ-Ý][A-Za-zÀ-ÿ'’\-]{0,30}(?:,\s*[A-Z]\.?)?\s*\((?:19|20)\d{2}\)"
        r"|(?:\[\d{1,3}\]|\d{1,3}(?:\s*[.)、]|\s+)|[■•])\s*"
        r"(?:[A-ZÀ-Ý][A-Za-zÀ-ÿ'’\-]{0,30}|[一-鿿가-힣]{2,20})"
        r")")
    author = re.compile(
        r"^\s*(?:\[\d{1,3}\]|\d{1,3}(?:\s*[.)、]|\s+)|[■•])?\s*"
        r"(?:[一-鿿가-힣]{2,20}|[A-ZÀ-Ý][A-Za-zÀ-ÿ'’\-]{0,30}(?:,\s*[A-Z]\.?)?)")
    prose = re.compile(
        r"^\s*(?:This\s+(?:paper|study|article|research|work|review)\b|"
        r"In\s+this\s+(?:paper|study|article|work)\b|The\s+purpose\s+of\s+this\b|"
        r"Abstract\b|We\s+(?:compared|investigated|examined|propose|argue)\b)", re.I)
    out = []
    for b in blocks:
        if b["p"] not in ref_pages:
            continue
        for line_no, line in enumerate(b["t"].splitlines()):
            for text in boundary.split(line):
                text = text.strip()
                if len(grammar._fold(text)) < grammar.ENTRY_MIN_LEN \
                        or not re.search(r"(?:19|20)\d{2}", text) \
                        or prose.match(text) \
                        or not (head.match(text)
                                or (author.match(text) and grammar._looks_cite(text))):
                    continue
                out.append({"num": None, "text": text, "page": b["p"] + 1, "col": b["col"],
                            "box": b["u"]["box"], "uid": b["u"]["uid"],
                            "block_review": b["u"]["review"], "block_level": b["u"]["confidence"]["level"]})
    return out


def _cross_page_reference_heads(pdata, ref_pages):
    doc_heads = grammar._doc_heads(pdata, sorted(ref_pages))
    out = []
    for p in sorted(ref_pages):
        for u in pdata[p]["unified"]:
            if u.get("cross_page", {}).get("role") != "head" or u["type"] not in CONTENT_TYPES:
                continue
            text, _ = grammar._clean_lines((u.get("main_text") or "").strip(), (), doc_heads)
            if len(grammar.AY_HEAD.findall(text)) < 2 and len(re.findall(r"(?:19|20)\d{2}", text)) < 3:
                # 单条跨页 head 仍须在书目页上满足完整条目语法，避免正文年份句/残片放行。
                probe = [{"p": p, "col": 0, "uid": u["uid"], "u": u, "t": text}]
                if not (_latin_entries(probe, ref_pages) and grammar._looks_cite(text)):
                    continue
            out.append({"p": p, "col": 0, "y": u["box"][1], "uid": u["uid"], "u": u, "t": text})
    return out


def _latin_entries(blocks, ref_pages):
    out = []
    head = re.compile(r"^(?:(?:VAN|VON|DE|DEL|DER|DEN|LA|LE)\s+)?[A-ZÀ-Ý][a-zA-ZÀ-ÿ'\-]{1,24}"
                      r"(?:\s+[A-Z](?:\.-?[A-Z])?)?(?:[.,]{1,2}\s|,\s*[A-ZÀ-Ý][a-zA-ZÀ-ÿ'\-]{1,24}\s+[A-Z]{1,4}[a-z]?)")
    multi_initial = re.compile(r"^[A-ZÀ-Ý][a-zA-ZÀ-ÿ'\-]{1,24}(?:\s+[A-Z]\.){1,3}\s*,")
    for b in blocks:
        if b["p"] not in ref_pages:
            continue
        numbered_block = bool(re.search(r"(?m)^\s*\d{1,3}\s*[.、]\s", b["t"]))
        for line_no, line in enumerate(b["t"].splitlines()):
            s = line.strip()
            if numbered_block and not re.match(r"^\d{1,3}\s*[.、]\s", s):
                continue
            if len(grammar._fold(s)) < grammar.ENTRY_MIN_LEN or not (head.match(s) or multi_initial.match(s)) \
                    or not re.search(r"(?:17|18|19|20)\d{2}|;\s*\d{1,3}\s*[:(]", s):
                continue
            out.append({"num": None, "text": s, "page": b["p"] + 1, "col": b["col"],
                        "box": b["u"]["box"], "uid": b["u"]["uid"], "line_no": line_no,
                        "block_review": b["u"]["review"], "block_level": b["u"]["confidence"]["level"]})
    return out


def _cjk_entries(blocks, ref_pages):
    out = []
    for b in blocks:
        if b["p"] not in ref_pages:
            continue
        for line_no, line in enumerate(b["t"].splitlines()):
            s = line.strip()
            standalone_source = bool(re.fullmatch(r"[〈<][^〈〉<>]{2,60}[〉>]", s))
            if (grammar._cjk_ref_entry_like(s) or standalone_source) and not grammar._BIO_MARK.search(s):
                out.append({"num": None, "text": s, "page": b["p"] + 1, "col": b["col"],
                            "box": b["u"]["box"], "uid": b["u"]["uid"], "line_no": line_no,
                            "block_review": b["u"]["review"], "block_level": b["u"]["confidence"]["level"]})
    return out


def _cyrillic_entries(blocks, ref_pages):
    out = []
    for b in blocks:
        if b["p"] not in ref_pages:
            continue
        for line_no, line in enumerate(b["t"].splitlines()):
            text = line.strip()
            if not re.match(r"^[А-ЯЁ_“\"]", text) or len(grammar._fold(text)) < grammar.ENTRY_MIN_LEN:
                continue
            if not re.search(r"(?:18|19|20)\d{2}|pp?\.|№|\b[ДФЛ]\.\s*\d+|\bОп\.\s*\d+|https?://", text, re.I):
                continue
            out.append({"num": None, "text": text, "page": b["p"] + 1, "col": b["col"],
                        "box": b["u"]["box"], "uid": b["u"]["uid"],
                        "block_review": b["u"]["review"], "block_level": b["u"]["confidence"]["level"]})
    return out


def _numbered_entries(blocks, ref_pages):
    out = []
    for b in blocks:
        if b["p"] not in ref_pages:
            continue
        for line_no, line in enumerate(b["t"].splitlines()):
            text = line.strip()
            match = re.match(r"^(\d{1,3})\s*[.、]\s+(.+)$", text)
            if not match or len(grammar._fold(match.group(2))) < grammar.ENTRY_MIN_LEN:
                continue
            out.append({"num": int(match.group(1)), "text": text, "page": b["p"] + 1, "col": b["col"],
                        "box": b["u"]["box"], "uid": b["u"]["uid"],
                        "block_review": b["u"]["review"], "block_level": b["u"]["confidence"]["level"]})
    return out


def _field_entries(entries, style, doc_dir, pdata):
    pages = sorted(pdata)
    grammar._reanchor_reference_entries(entries, doc_dir, pdata)
    umap = {u["uid"]: u for p in pages for u in pdata[p]["unified"]}
    uid_count = collections.Counter(e["uid"] for e in entries)
    refs, audits = [], []
    for e in entries:
        raw = reference_text(e["text"])
        fields = grammar._extract_fields(raw, tailflow=grammar._manual_like(raw))
        issues = grammar._validate_fields(fields)
        if any(k in issues for k in grammar.T_NULL_KEYS):
            fields["title"] = None
        agree = grammar._field_agree(fields, umap[e["uid"]], probe_suspect=uid_count[e["uid"]] >= 3)
        level, basis, review = grammar._grade_entry(fields, agree, e["block_review"],
                                                    e["block_level"], umap.get(e["uid"]), issues)
        refs.append({"num": e["num"], "style": style, "raw": raw, "page": e["page"],
                     "box": e["box"], "uid": e["uid"], "authors": fields["authors"],
                     "authors_raw": fields["authors_raw"], "et_al": fields.get("et_al"),
                     "year": fields["year"], "title": fields["title"], "source": fields["source"],
                     "volume": fields["volume"], "issue": fields["issue"], "pages": fields["pages"],
                     "doi": fields["doi"], "lang": fields["lang"], "notice_no": fields.get("notice_no"),
                     "grammar": fields.get("grammar"), "layout": fields.get("layout"),
                     "container_title": fields.get("container_title"), "publisher": fields.get("publisher"),
                     "editor": fields.get("editor"), "confidence": {"level": level, "source": "layoutx_region"}})
        audits.append({"num": e["num"], "uid": e["uid"], "page": e["page"], "basis": basis,
                       "ch_agree": agree, "review_comment": review})
        if raw != e["text"]:
            audits[-1]["ocr_raw"] = e["text"]
    return refs, audits


def _entry_key(entry):
    import unicodedata
    text = unicodedata.normalize("NFKC", entry.get("text") or "").casefold()
    return "".join(c for c in text if c.isalnum())


def _split_independent_entries(entries):
    out = []
    for entry in entries:
        lines = [line.strip() for line in (entry.get("text") or "").splitlines() if line.strip()]
        starts = []
        for i, line in enumerate(lines):
            numbered = re.match(r"^(?:\[\d{1,3}\]|\d{1,3}[.、]\s)", line)
            url_source = (re.match(r"^[«≪《〈<]", line)
                          and not re.match(r"^[〈<]\s*(?:https?://|www\.|doi\s*[:/])", line, re.I)
                          and re.search(r"https?://|doi\s*[:/]", line, re.I))
            if numbered or grammar.AY_HEAD.match(line) or grammar.DASH_HEAD.match(line) or url_source:
                starts.append(i)
        if len(lines) < 2 or not starts or (len(starts) == 1 and starts[0] == 0):
            out.append(entry)
            continue
        cuts = starts + [len(lines)]
        if starts[0] > 0:
            cuts = [0] + cuts
        for left, right in zip(cuts, cuts[1:]):
            if left == right:
                continue
            text = "\n".join(lines[left:right]).strip()
            if text:
                out.append(dict(entry, text=text, split_independent=True))
    return out


def _merge_numbered_continuations(entries):
    numbered = [entry for entry in entries if entry.get("num") is not None]
    consumed, replacements = set(), {}
    for i, fragment in enumerate(entries):
        if fragment.get("num") is not None or not fragment.get("fallback"):
            continue
        if fragment.get("line_no") != 0:
            continue
        successors = [entry for entry in numbered
                      if entry.get("page") == fragment.get("page")
                      and entry.get("uid") == fragment.get("uid")]
        if not successors:
            continue
        successor = min(successors, key=lambda entry: entry["num"])
        previous = [entry for entry in numbered if entry.get("num") == successor["num"] - 1]
        if len(previous) != 1:
            continue
        previous = previous[0]
        head_lines = [line for line in previous["text"].splitlines()
                      if not _RUNNING_JOURNAL_LINE.fullmatch(line.strip())]
        head = "\n".join(head_lines).strip()
        if re.search(r"[.!?。][\"”’)\]]*$", head) or grammar.AY_HEAD.match(fragment["text"]) \
                or re.match(r"^(?:\[\d{1,3}\]|\d{1,3}[.、]\s)", fragment["text"]):
            continue
        combined = head.rstrip() + " " + fragment["text"].strip()
        replacements[id(previous)] = dict(previous, text=combined,
                                          continuation_merged={"page": fragment.get("page"),
                                                               "uid": fragment.get("uid"),
                                                               "next_num": successor["num"]})
        consumed.add(i)
    return [replacements.get(id(entry), entry) for i, entry in enumerate(entries) if i not in consumed]


def _dedup_entries(entries):
    # A newspaper/site label can be a separate source even when OCR joined it
    # to the preceding citation. Keep that citation when removing the repeated tail.
    source_label = re.compile(r"[〈<][^〈〉<>]{2,60}[〉>]")
    standalone = {(entry.get("page"), _entry_key(entry)) for entry in entries
                  if source_label.fullmatch(entry["text"].strip())}
    out, seen, numbered = [], set(), {}
    for entry in entries:
        lines = entry["text"].strip().splitlines()
        while (len(lines) > 1 and source_label.fullmatch(lines[-1].strip())
               and (entry.get("page"), _entry_key({"text": lines[-1]})) in standalone):
            lines.pop()
        if len(lines) != len(entry["text"].strip().splitlines()):
            entry = dict(entry, text="\n".join(lines))
        key = _entry_key(entry)
        if not key or key in seen:
            continue
        match = re.match(r"^\s*(?:\[(\d+)\]|(\d{1,3})[.、]\s)", entry["text"])
        number = entry.get("num") or (int(match[1] or match[2]) if match else None)
        if number is not None:
            group = (entry.get("page"), entry.get("uid"), number)
            base = _channel_cmp_key(entry)
            prior = numbered.get(group, [])
            duplicate = next(((index, previous) for index, previous in prior
                              if base.startswith(previous) or previous.startswith(base)), None)
            if duplicate:
                index, previous = duplicate
                if len(base) > len(previous):
                    out[index] = entry
                    prior[prior.index(duplicate)] = (index, base)
                seen.add(key)
                continue
            numbered.setdefault(group, []).append((len(out), base))
        seen.add(key)
        out.append(entry)
    # Drop an unnumbered reading only when it duplicates the complete text
    # of a numbered citation at the same OCR source occurrence.
    numbered_text = {(page, uid, base) for (page, uid, _), matches in numbered.items() for _, base in matches}
    primary_lines, complete_by_origin = set(), collections.defaultdict(list)
    for entry in out:
        if entry.get("fallback"):
            continue
        page, uid = entry.get("page"), entry.get("uid")
        if page is not None and uid:
            complete_by_origin[(page, uid)].append(_entry_key(entry))
        lines = entry["text"].splitlines()
        if uid and len(lines) > 1:
            primary_lines.update((page, uid, _entry_key({"text": line}))
                                 for i, line in enumerate(lines) if i == 0 or not grammar.AY_HEAD.match(line))
    return [entry for entry in out if _keep_reference_reading(entry, numbered_text, primary_lines, complete_by_origin)]


def _keep_reference_reading(entry, numbered_text, primary_lines, complete_by_origin):
    key = _entry_key(entry)
    origin = (entry.get("page"), entry.get("uid"), key)
    if entry.get("fallback"):
        if origin in primary_lines:
            return False
        text, page, uid = entry["text"], entry.get("page"), entry.get("uid")
        quotes = text.count("“") - text.count("”")
        if page is not None and uid and quotes and entry.get("num") is None:
            for complete in complete_by_origin.get((page, uid), ()):
                if len(complete) > len(key) and (complete.startswith(key) if quotes > 0 else complete.endswith(key)):
                    return False
    return entry.get("num") is not None or key != _channel_cmp_key(entry) or origin not in numbered_text


_CHANNEL_NUM_RE = re.compile(r"^\s*(?:\[\s*\d{1,3}\s*\]|\d{1,3}\s*[.、)]?\s+)")


def _channel_cmp_key(entry):
    """渠道/主体同条读法比较键: 剥体例编号后折叠, 避免 '2. X' 与 'X' 误判互补。"""
    return _entry_key({"text": _CHANNEL_NUM_RE.sub("", (entry.get("text") or ""), count=1)})


def _channel_anchor_score(entry):
    """同条读法的结构证据分(不按条目数): 编号/页锚/框/uid/列/块级/句尾完整度。"""
    text = (entry.get("text") or "").strip()
    score = 0
    if str(entry.get("num") or "").isdigit():
        score += 4
    for key in ("page", "box", "uid"):
        if entry.get(key):
            score += 1
    if entry.get("col") is not None:
        score += 1
    if (entry.get("block_level") or "").lower() in ("high", "mid"):
        score += 1
    if entry.get("block_review"):
        score += 1
    if re.search(r"(?:19|20)\d{2}", text):
        score += 1
    if text.endswith((".", "。", ")", "）")):
        score += 1
    return score


def _merge_channel_entries(base, channel):
    """渠道长列表不整体替换: 有证据的互补项逐条并入, 同条读法按结构证据选一。"""
    merged = [dict(e) for e in base]
    keys = [(e, _channel_cmp_key(e)) for e in merged]
    for cand in channel:
        text = (cand.get("text") or "").strip()
        key = _channel_cmp_key(cand)
        if not key or len(grammar._fold(text)) < grammar.ENTRY_MIN_LEN:
            continue
        if not is_valid_reference(cand) or not (cand.get("uid") and cand.get("box") and cand.get("page")):
            continue
        # 裸编号渠道行会把条目正文中的编号片段误当成独立条目。
        # 去掉编号后正文已完整落在某条既有读法内 => 判为残片, 交回相邻完整条目, 不再追加。
        # 独立短条目不满足包含关系, 不会被吞。
        if cand.get("num") is not None and len(key) >= grammar.ENTRY_MIN_LEN:
            if any(key in k and k != key for _e, k in keys):
                continue
        match = next((e for e, k in keys if k == key or grammar._gdice(k, key) >= 0.90), None)
        if match is not None:
            # 同条读法: 仅当渠道候选结构证据严格更强时替换, 否则保留已有读法。
            if _channel_anchor_score(cand) > _channel_anchor_score(match):
                idx = merged.index(match)
                merged[idx] = dict(cand)
                keys[idx] = (merged[idx], key)
            continue
        merged.append(dict(cand))
        keys.append((merged[-1], key))
    return merged


def _split_printed_citations(entries):
    """Separate only complete, unnumbered citations with independent publication years."""
    out = []
    evidence = []
    for entry in entries:
        text = entry.get("text") or ""
        parts = re.split(r"(?<=\.)[ \t]*\n(?=[가-힣]{2,4},\s*「)",text)
        if (entry.get("num") is not None or len(parts)!=2
                or not re.search(r"『[^』]+』.*(?:19|20)\d{2}\.$",parts[0])
                or not re.search(r"「[^」]+」.*『[^』]+』.*(?:19|20)\d{2}",parts[1])
                or not all(is_valid_reference({"text":line}) for line in parts)):
            out.append(entry)
            continue
        evidence.append({"page":entry["page"],"uid":entry["uid"],"raw":text})
        out.extend(dict(entry,text=line,split_independent=True) for line in parts)
    return out,evidence


def _check_reference_roles(entries, pdata, head, events, doc_dir):
    """Check each row after channel merging, before any reader stores row indices."""
    # A cropped review date can leave a two-character ordinal anchored to
    # the previous page. Resolve it just as the final field reader does.
    rounds = [e for e in entries if reference_roles.review_round(e["text"])]
    if rounds:
        grammar._reanchor_reference_entries(rounds, doc_dir, pdata)
    units = {}
    kept = []
    for e in entries:
        p = e["page"] - 1
        page = pdata.get(p, {})
        if p not in units:
            units[p] = {u["uid"]: u for u in page.get("unified", ())}
        u = units[p].get(e["uid"], {})
        title = units[p].get(head[1], {}) if head and head[0] == p else {}
        label = title.get("box") if reference_roles.heading(title.get("main_text")) else None
        readings = [u.get("main_text") or ""]
        readings.extend(r["text"] for r in u.get("readings") or () if r.get("text"))
        hit = reference_roles.inspect_entry(e, readings, u.get("box"), label, page.get("w"), page.get("h"))
        if hit:
            events.append(dict(page=e["page"], uid=e["uid"], before=e["text"], **hit))
            if hit["action"] == "drop":
                continue
            e = dict(e, text=hit["after"])
        kept.append(e)
    return kept


def extract_references(doc, out_root, *, split_printed=True, reader=None):
    doc_dir = os.path.join(out_root, doc)
    pages, pdata = read_unified(os.path.join(doc_dir, "unified"))
    region_audit = {}
    ref_pages, head = reference_region(pdata, pages, audit=region_audit)
    role_events = []
    blocks = _reference_blocks(pdata, ref_pages, head, events=role_events) if ref_pages else []
    style = grammar._detect_style([b["u"] for b in blocks]) if blocks else "authoryear"
    entries = grammar._blocks_to_entries(blocks) if blocks else []
    if blocks and ref_pages:
        first = _cross_column_first_entry(pdata, ref_pages, head, blocks)
        if first and not any(e["num"] == first["num"] for e in entries):
            tail = first.pop("tail")
            entries.insert(0, first)
            entries = [e for e in entries
                       if _entry_key(e) != _entry_key({"text": tail})]
    if ref_pages:
        covered = {_entry_key(e) for e in entries}
        for candidate in (_latin_entries(blocks, ref_pages) + _cjk_entries(blocks, ref_pages)
                          + _cyrillic_entries(blocks, ref_pages) + _numbered_entries(blocks, ref_pages)):
            key = _entry_key(candidate)
            if key and key not in covered:
                entries.append(dict(candidate, fallback=True))
                covered.add(key)
        dated = _dated_entries(blocks, ref_pages)
        for candidate in dated:
            key = _entry_key(candidate)
            if key and key not in covered:
                entries.append(dict(candidate, fallback=True))
                covered.add(key)
        head_blocks = _cross_page_reference_heads(pdata, ref_pages)
        extra = (_latin_entries(head_blocks, ref_pages) + _cjk_entries(head_blocks, ref_pages)
                 + _cyrillic_entries(head_blocks, ref_pages) + _numbered_entries(head_blocks, ref_pages))
        for candidate in extra:
            key = _entry_key(candidate)
            if key and key not in covered:
                entries.append(dict(candidate, fallback=True))
                covered.add(key)
    streams = list(channel_lines(doc_dir))
    if ref_pages:
        for candidates in (grammar._barenum_entries(streams, blocks, ref_pages),
                           grammar._bullet_square_entries(streams, blocks, ref_pages)):
            if candidates:
                entries = _merge_channel_entries(entries, candidates)
        if not entries:
            entries = grammar._appendix_table_entries(pdata, ref_pages)
    entries = _split_independent_entries(entries)
    entries = _merge_numbered_continuations(entries)
    entries.sort(key=lambda e: (e["page"], e.get("col", 0), e["box"][1], e["box"][0]))
    entries = [_trim_author_tail(e) for e in entries]
    trimmed = []
    for entry in entries:
        text = entry["text"]
        date = _KOREAN_SUBMISSION_DATE.search(text)
        if date:
            text = text[:date.start()].rstrip()
        if text.endswith("SEPSEP"):
            text = text.removesuffix("SEPSEP").rstrip()
        bio = _AUTHOR_BIO_INLINE.search(text)
        if bio:
            text = text[:bio.start()].rstrip()
        lines = text.splitlines()
        stop = next((i for i, line in enumerate(lines) if _AUTHOR_BIO_START.match(line)
                     or _BRACKETED_ABSTRACT_HEAD.fullmatch(line.strip())), len(lines))
        if text != entry["text"] or stop != len(lines):
            entry = dict(entry, text="\n".join(lines[:stop]).strip())
        trimmed.append(entry)
    pre_filter_count = sum(bool(e.get("text")) for e in trimmed)
    entries = [e for e in trimmed if is_valid_reference(e)]
    filtered_count = pre_filter_count - len(entries)
    # Invalid combined blocks should never suppress a separately read citation.
    separated = []
    if split_printed:
        entries, separated = _split_printed_citations(entries)
    entries = _check_reference_roles(entries, pdata, head, role_events, doc_dir)
    filtered_count += sum(hit["action"] == "drop" for hit in role_events)
    entries = _dedup_entries(entries)
    if reader is not None:
        entries = reader.numbered(entries, pdata, ref_pages)
    numbered = sum(e.get("num") is not None for e in entries)
    if numbered >= 3 and numbered >= .8 * len(entries):
        entries.sort(key=lambda e: (e.get("num") is None, e.get("num") or 0))
    if reader is not None:
        entries = reader.partition(entries, pdata, doc_dir)
    refs, audits = _field_entries(entries, style, doc_dir, pdata) if entries else ([], [])
    if reader is not None:
        reader.interpret(refs)

    meta = _read_meta(doc_dir)
    if not refs and not ref_pages:
        notes = meta.get("footnote_refs") or []
        refs = [{"num": x.get("num"), "style": "footnote", "raw": x.get("raw"),
                 "page": x.get("page"), "box": x.get("box"), "uid": x.get("uid"),
                 "authors": x.get("authors") or [], "authors_raw": x.get("authors_raw"),
                 "et_al": x.get("et_al"), "year": x.get("year"), "title": x.get("title"),
                 "source": x.get("source"), "volume": x.get("volume"), "issue": x.get("issue"),
                 "pages": x.get("pages"), "doi": x.get("doi"), "lang": x.get("lang"),
                 "grammar": x.get("grammar"), "layout": x.get("layout"),
                 "container_title": x.get("container_title"), "publisher": x.get("publisher"),
                 "editor": x.get("editor"), "confidence": {"level": "mid", "source": "layoutx_footnote_biblio"}}
                for x in notes if grammar._fref_has_biblio_evidence(x.get("raw") or "")]
        # Only normalise the bibliography copy, not the source footnote.
        for ref in refs:
            for name in ("raw", "title", "authors_raw", "source"):
                ref[name] = reference_text(ref[name])
            ref["authors"] = [reference_text(author) for author in ref["authors"]]
    meta["references"] = refs
    _write_meta(doc_dir, meta)
    validation = {"entry_count": len(refs), "region_pages": sorted(p + 1 for p in ref_pages),
                  "candidate_blocks": len(blocks), "candidate_entries": len(entries),
                  "non_reference_filtered": filtered_count, **region_audit}
    audit = load_audit(doc_dir)
    audit["reference_roles"] = {"events": role_events}
    audit["printed_citations_v1"] = {"enabled":split_printed, "field":"references","matches":separated}
    audit.update({"references": audits, "layout_reference_region": validation,
                  "ref_yield_guard": grammar._yield_guard(pdata, pages, ref_pages, len(refs)),
                  "ref_coverage_guard": grammar._coverage_guard(meta, pdata, pages)})
    save_audit(doc_dir, audit)
    return refs, validation


def _mixed_footnote_text(u):
    members = u.get("members") or {}
    cats = {m.get("cat") for units in members.values() for m in units}
    if "Text" not in cats or "Footnote" not in cats:
        return (u.get("main_text") or "").strip()
    candidates = []
    for units in members.values():
        parts = [(m.get("text") or "").strip() for m in units if m.get("cat") == "Footnote"]
        text = "\n".join(x for x in parts if x)
        marks = sum(bool(grammar.FN_CITE_X.match(line.strip())) for line in text.splitlines() if line.strip())
        candidates.append((marks, len(parts), len(text), text))
    return max(candidates, default=(0, 0, 0, ""))[-1].strip()


def _marked_footer(u):
    texts = [u.get("main_text") or ""]
    texts += [(m.get("text") or "") for units in (u.get("members") or {}).values() for m in units]
    for text in texts:
        if any(grammar.FN_CITE_X.match(line.strip()) for line in text.splitlines() if line.strip()):
            return text.strip()
    return None


def _margin_noise(text, pdata, pages):
    plain = re.sub(r"\s+", " ", text or "").strip()
    folded = grammar._fold(plain).casefold()
    if not folded:
        return True
    if len(plain) < 140 and re.search(r"제\s*\d+\s*(?:권|호|집)|\bVol\.", plain, re.I) \
            and not re.search(r"https?://|doi\.|[『「“”]", plain, re.I):
        return True
    appearances = 0
    for p in pages:
        for u in pdata[p]["unified"]:
            for line in (u.get("main_text") or "").splitlines():
                if grammar._fold(line).casefold() == folded:
                    appearances += 1
    return appearances >= 2


def _footnote_blocks(pdata, pages, ref_pages):
    blocks, colb = [], {}
    umap = {u["uid"]: u for p in pages for u in pdata[p]["unified"]}
    for p in pages:
        page = pdata[p]
        for u in page["unified"]:
            if p in ref_pages:
                # 1124-F1: 编号文献条目被判进 in_ref 页的 Text 块时, 旧逻辑整页跳过,
                # footnote_refs 全空。只补"行首编号 + 文献证据"的行, strict 块不并散文;
                # Section-header(目录/章节编号标题)不收。
                if u["type"] != "Text":
                    continue
                text = "\n".join(grammar._inref_biblio_lines(u))
                if not text:
                    continue
                strict = True
            else:
                cp = u.get("cross_page") or {}
                if cp.get("role") == "head":
                    target = umap.get(cp.get("merged_into"))
                    if u["type"] != "Footnote" or (target or {}).get("type") == "Footnote":
                        continue
                text = _mixed_footnote_text(u)
                strict = False
                if u["type"] != "Footnote":
                    cats = {m.get("cat") for units in (u.get("members") or {}).values() for m in units}
                    if "Footnote" in cats and "Text" in cats and text:
                        strict = True
                    elif u["type"] in ("Page-footer", "Page-number"):
                        text = _marked_footer(u)
                        strict = True
                    else:
                        continue
                if not text or (strict and not any(grammar.FN_CITE_X.match(line.strip())
                                                   for line in text.splitlines() if line.strip())):
                    continue
                if (strict or u["type"] in ("Page-footer", "Page-number")) \
                        and _margin_noise(text, pdata, pages):
                    continue
            if p not in colb:
                colb[p] = grammar._page_col_boundary(page)
            blocks.append({"p": p, "col": grammar._col_of_b(u, colb[p], page["w"]),
                           "uid": u["uid"], "u": u, "t": text, "strict": strict})
    return blocks


def extract_footnotes(doc, out_root):
    doc_dir = os.path.join(out_root, doc)
    pages, pdata = read_unified(os.path.join(doc_dir, "unified"))
    ref_pages, _ = reference_region(pdata, pages)
    blocks = _footnote_blocks(pdata, pages, ref_pages)
    doc_heads = grammar._doc_heads(pdata, pages)
    entries = grammar._fnote_collect(sorted(blocks, key=lambda x: (x["p"], x["col"], x["u"]["box"][3])),
                                     doc_heads, channel_blocks(doc_dir))
    umap = {u["uid"]: u for p in pages for u in pdata[p]["unified"]}
    kept, duplicates = grammar._fnote_dedup(entries, umap)
    kept.sort(key=lambda e: (e["page"], int(e["num"]) if str(e["num"]).isdigit() else 0))
    uid_count = collections.Counter(e["uid"] for e in kept)
    notes, audits = [], []
    for e in kept:
        if grammar._fref_has_biblio_evidence(e["text"]):
            fields = grammar._extract_fields(e["text"], tailflow=True)
        else:
            fields = {"authors": [], "authors_raw": None, "et_al": False, "year": None,
                      "title": None, "source": None, "volume": None, "issue": None,
                      "pages": None, "doi": None, "lang": None, "notice_no": None,
                      "grammar": None, "layout": None, "container_title": None,
                      "publisher": None, "editor": None}
        grammar._resolve_repeat_reference(e["text"], fields, notes)
        issues = grammar._validate_fields(fields)
        if any(k in issues for k in grammar.T_NULL_KEYS):
            fields["title"] = None
        agree = grammar._field_agree(fields, umap.get(e["uid"]) or {"readings": []},
                                     probe_suspect=uid_count[e["uid"]] >= 3)
        level, basis, review = grammar._grade_entry(fields, agree, e["block_review"],
                                                    e["block_level"], umap.get(e["uid"]), issues)
        notes.append({"num": e["num"], "raw": e["text"], "page": e["page"],
                      "page_end": e.get("page_end") or e["page"], "box": e["box"], "uid": e["uid"],
                      "authors": fields["authors"], "authors_raw": fields["authors_raw"],
                      "et_al": fields.get("et_al"), "year": fields["year"], "title": fields["title"],
                      "source": fields["source"], "volume": fields["volume"], "issue": fields["issue"],
                      "pages": fields["pages"], "doi": fields["doi"], "lang": fields["lang"],
                      "notice_no": fields.get("notice_no"), "grammar": fields.get("grammar"),
                      "layout": fields.get("layout"), "container_title": fields.get("container_title"),
                      "publisher": fields.get("publisher"), "editor": fields.get("editor"),
                      "confidence": {"level": level, "source": "layoutx_footnote_region"}})
        audits.append({"num": e["num"], "uid": e["uid"], "page": e["page"], "basis": basis,
                       "ch_agree": agree, "review_comment": review})
    validation = {"entry_count": len(notes), "per_page": dict(collections.Counter(e["page"] for e in notes)),
                  "candidate_blocks": len(blocks), "region_excluded_ref_pages": sorted(p + 1 for p in ref_pages),
                  "dup_alarm": sorted("p%d#%s" % (page, num) for (page, num), count in
                                      collections.Counter((e["page"], str(e["num"])) for e in notes).items() if count > 1)}
    meta = _read_meta(doc_dir)
    meta["footnote_refs"] = notes
    meta["footnote_ref_validation"] = validation
    _write_meta(doc_dir, meta)
    audit = load_audit(doc_dir)
    audit.update({"footnote_refs": audits, "footnote_dups": duplicates,
                  "layout_footnote_region": validation})
    save_audit(doc_dir, audit)
    return notes, validation
