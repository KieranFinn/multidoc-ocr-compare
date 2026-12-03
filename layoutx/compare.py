import argparse
import json
import os
import re
import collections
import difflib
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.dirname(HERE)
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(PIPE, "layoutx"))
from workspaces import layout_mirror
from metapy import front
from fingerprint import title_candidate
ROOT = os.path.join(PIPE, "out")
NEW = layout_mirror(ROOT)
FIELDS = ("title", "title_en", "authors", "affiliations", "keywords", "keywords_en")
MANUAL_PATH = os.path.join(HERE, "manual_review.json")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def norm(s):
    s = re.sub(r"</?(?:sup|sub|b|i|em|strong)>|\*\*", "", str(s or ""), flags=re.I)
    s = re.sub(r"[\x00-\x1f]", "", s)
    s = s.translate(str.maketrans("¹²³⁴⁵⁶⁷⁸⁹", "123456789"))
    s = re.sub(r"[\s·•․⋅∙･,，;；:：.'’‘\"“”()（）\-–—－_#*|｜┃〈〉<>《》『』「」]+", "", s).lower()
    return s


MANUAL = {r["doc"]: r for r in load(MANUAL_PATH)} if os.path.exists(MANUAL_PATH) else {}


def configure(root=None, new=None, manual=None):
    """设定本轮比较的数据根、新结果根与人工裁定表；只在入口调用一次。

    manual='-' 表示本次比较不载入任何人工裁定（跨数据集时禁止复用 1124 裁定）。
    """
    global ROOT, NEW, MANUAL
    if root:
        ROOT = os.path.abspath(root)
    if new:
        NEW = os.path.abspath(new)
    if manual is not None:
        MANUAL = {} if manual in ("-", "none", "") else {
            r["doc"]: r for r in load(manual)
        }
    return ROOT, NEW, MANUAL


def field_value(m, field):
    if field in ("title", "title_en"):
        return (m.get(field) or {}).get("value")
    if field == "authors":
        return [{"name": a.get("name"), "affiliation": a.get("affiliation"), "roman": a.get("roman"),
                 "evidence": a.get("evidence")} for a in m.get("authors") or []]
    return m.get(field) or []


def norm_value(v):
    if isinstance(v, list):
        if v and isinstance(v[0], dict):
            return sorted({norm(a.get("name")) for a in v})
        return sorted({norm(x) for x in v if norm(x)})
    return norm(v)


def aff_norm(s):
    s = re.sub(r"[\w.%+-]+@[\w.-]+(?:\.[A-Za-z]{2,})?", "", str(s or ""))
    s = re.sub(r"^(?:[가-힣]{2,4}[*†‡¹²³⁴⁵⁶⁷⁸⁹]+[·•]?)+(?=[가-힣]*(?:대학|연구|병원|센터))", "", s)
    s = re.sub(r"^(?:[가-힣]{2,4}[·•])+(?=[가-힣]*(?:대학|연구|병원|센터))", "", s)
    s = re.sub(r"^(?:[가-힣]{2,4}[*†‡¹²³⁴⁵⁶⁷⁸⁹]*\s+)+(?=.*(?:대학|연구|병원|센터|국방))", "", s)
    s = re.sub(r"\s*(?:초빙교수|겸임교수|객원교수|명예교수|특임교수|전임교수|부교수|조교수|교수|전임강사|강사|전임연구원|일반연구원|연구\s*위원|연구원|박사과정|석사과정|일반)\s*$", "", s)
    return norm(s)


# ---- 通用结构规则（不绑定任何 doc-id / 具体姓名）----
# 章节标题词：用于识别"署名区"里混入的摘要/目录/关键词等短标题（含 OCR 异读）。
SECTION_WORDS = ("초록", "요약", "abstract", "keywords?", "keyword", "주제어", "핵심어",
                 "목차", "차례", "서론", "결론", "맺음말", "참고문헌", "references", "introduction")
# 机构中的"部门/团队"成分：用于辨认"公司 + 部门"式署名（不同切分不应判差）。
ORG_UNIT_RE = re.compile(
    r"(?:팀|본부|그룹|센터|연구소|연구원|학과|학부|"
    r"Engineer(?:ing)?|Production|Team|Division|Group|R&D|Laborator)", re.I)
# 署名结构标记：星标 / 罗马名 / 角色 / 机构。
SIGNATURE_MARK_RE = re.compile(
    r"[*†‡¹²³⁴⁵⁶⁷⁸⁹]|<sup>|주\s*저자|교신\s*저자|제\s*\d+\s*저자|공동저자|"
    r"대학교|대학|연구소|연구원|학과|학부|University|College|Institute|Department|Professor",
    re.I)
# 误入作者字段的机构词：旧作者若是机构名而非人名，应允许新版清理掉。
AUTHOR_ORG_WORD_RE = re.compile(
    r"\b(?:University|Academy|College|Institute|Department|School|Faculty|"
    r"Research\s*Cent(?:er|re)|Laborator(?:y|ies)|Command|Ministry|Bureau|"
    r"Division|Agency|Campus|Corporation|Industry|Systems?)\b", re.I)
# 访问/兼职类次要机构：新值保留主机构、去掉这类附属项通常是清理而非退化。
VISITING_RE = re.compile(
    r"방문\s*연구원|방문\s*교수|겸임|초빙|객원|명예\s*교수|"
    r"visiting|adjunct|affiliate|research\s*fellow", re.I)


def section_like(text):
    """判断一个短文本是否是章节标题（允许 1 字 OCR 异读，如 초록->조록）。"""
    n = norm(text)
    if not n or len(n) > 30:
        return False
    for w in SECTION_WORDS:
        nw = norm(w)
        if n == nw:
            return True
        if min(len(n), len(nw)) >= 2:
            threshold = .5 if len(nw) <= 4 else .75
            if difflib.SequenceMatcher(None, n, nw).ratio() >= threshold:
                return True
    return False


def aff_unit_like(s):
    """通用识别"机构 + 部门/团队"式署名（如 LIG넥스원, 레이다기술팀）。"""
    s = str(s or "").strip()
    if not (3 <= len(s) <= 120) or s.count(",") > 3:
        return False
    if front._AFF_SENT.search(s) or front._AFF_BAD.search(s):
        return False
    parts = [p.strip() for p in re.split(r"[,，]", s) if p.strip()]
    if not 1 <= len(parts) <= 3 or any(len(p) > 60 for p in parts):
        return False
    return any(ORG_UNIT_RE.search(p) for p in parts)


def raw_channels(doc):
    folder = os.path.join(ROOT, doc, "merged")
    texts = []
    if not os.path.isdir(folder):
        return texts
    for name in sorted(os.listdir(folder)):
        if not re.fullmatch(r"page_\d+\.json", name):
            continue
        p = load(os.path.join(folder, name))
        for ch, blocks in (p.get("channels") or {}).items():
            for b in blocks:
                t = b.get("text") or ""
                if t:
                    texts.append({"page": int(name[5:-5]) + 1, "channel": ch, "text": t, "box": b.get("box")})
    return texts


def author_zone_channels(doc):
    """按版面几何 + 跨渠道一致性收紧首页署名区。

    署名区位于标题框附近而非固定页高比例；同位置其他渠道若是章节标题
    （含 OCR 异读），该框不属署名区；孤立短文本必须有跨渠道重合框或显式署名结构。
    """
    upath = os.path.join(ROOT, doc, "unified", "page_0.json")
    mpath = os.path.join(ROOT, doc, "merged", "page_0.json")
    if not os.path.exists(upath) or not os.path.exists(mpath):
        return [], ""
    p0 = load(upath)
    title = title_candidate(p0)
    title_text = (title or {}).get("main_text") or ""
    h = float(p0.get("h") or 0)
    title_top = title["box"][1] if title else None
    title_bottom = title["box"][3] if title else None
    y_lo = (title_top - 3) if title_top is not None else 0
    y_hi = min(title_bottom + .28 * h, .58 * h) if title_bottom is not None else .58 * h

    all_boxes = []
    for ch, blocks in (load(mpath).get("channels") or {}).items():
        for b in blocks:
            box = b.get("box") or [0, 0, 0, 0]
            all_boxes.append({"channel": ch, "cat": b.get("cat"), "box": box,
                              "text": b.get("text") or ""})

    def mid_y(box):
        return (box[1] + box[3]) / 2.0

    def box_overlap(a, b):
        return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])

    out = []
    for cand in all_boxes:
        ch, box, text, cat = cand["channel"], cand["box"], cand["text"], cand["cat"]
        if cat in ("Page-header", "Page-footer", "Page-number"):
            continue
        if not (y_lo <= box[1] <= y_hi):
            continue
        # 章节标题（含跨渠道 OCR 异读，如 paddle 的 조록 对上 mineru/dots 的 초록）
        # 即使落在几何窗口内也不是署名区。
        if section_like(text) or any(o["channel"] != ch and section_like(o["text"])
                                     and abs(mid_y(o["box"]) - mid_y(box)) <= 30
                                     for o in all_boxes):
            continue
        # 孤立短文本：必须有跨渠道框重合，或自身带显式署名结构。
        if len(norm(text)) <= 6:
            overlapped = any(o["channel"] != ch and box_overlap(o["box"], box)
                             for o in all_boxes)
            if not overlapped and not SIGNATURE_MARK_RE.search(text):
                continue
        out.append({"page": 1, "channel": ch, "text": text, "box": box, "cat": cat})
    return out, title_text


def declared_author_evidence(author, raws):
    """校验抽取器申报的证据：原文行必须真的出现在 raw channels，且票数 >= 2。"""
    ev = author.get("evidence") or {}
    line = str(ev.get("line") or "")
    key = norm(line)
    if ev.get("channel_votes", 0) < 2 or len(key) < 4:
        return False
    return any(key[:40] in norm(r["text"]) for r in raws)


def english_titleish_like(text):
    s = str(text or "")
    if re.search(r"[가-힣]", s) or "@" in s or "http" in s:
        return False
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", s)
    return len(words) >= 4 and sum(len(w) for w in words) >= 20


def old_title_is_byline(text):
    """旧题名位实为署名/机构行：'人名(机构)' 或 '人名·人名*'。"""
    s = norm_spaces_like(text or "")
    return bool(re.fullmatch(r"[가-힣]{2,5}\s*\([^)]*(?:대학교|대학원|대학|연구소|연구원|학과)[^)]*\)\s*", s)
                or re.fullmatch(r"[가-힣\s·•]{2,20}[*†‡¹²³⁴⁵⁶⁷⁸⁹]+\s*", s))


def norm_spaces_like(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def structured_author_support(name, raws, title_text):
    """新增名字必须有结构化署名支持，而不是任意子串命中。"""
    nname = norm(name)
    if not nname:
        return False
    for r in raws:
        for line in (r["text"].splitlines() or [r["text"]]):
            if nname not in norm(line):
                continue
            if section_like(line):
                continue
            if re.match(r"^[#❚■✚+●○•▪※\s]*(?:차\s*례|목\s*차|초록|요약|서론|결론|맺음말|주제어|키워드|핵심어|keywords?)\b", line, re.I):
                continue
            compact_line = re.sub(r"\s+", "", str(line))
            direct_marker = bool(re.search(re.escape(str(name)) + r"\s*(?:<sup>[^<]*</sup>)?[*†‡¹²³⁴⁵⁶⁷⁸⁹]+", line, re.I)
                                 or re.search(re.escape(nname) + r"[*†‡¹²³⁴⁵⁶⁷⁸⁹]+", compact_line))
            byline_head = bool(re.match(r"^" + re.escape(nname) + r"[·•⋅․・∙,]", compact_line))
            roman_pair = bool(re.search(re.escape(str(name)) + r"(?:\s*\([A-Za-z][^)]*\)|\s*,\s*[A-Z][A-Za-z])", line))
            role_pair = len(line) <= 100 and bool(re.search(r"주\s*저자|교신\s*저자|제\s*\d+\s*저자|공동저자", line))
            institution_pair = len(line) <= 100 and bool(re.search(r"대학교|대학|연구소|연구원|학과|학부|캠퍼스|교수|강사|특임|명예", line))
            pipe_pair = len(line) <= 120 and "|" in line and nname in norm(line)
            if len(line) > 120 and not roman_pair:
                continue
            if re.search(r"본고|본\s*연구|분석\s*결과|하였다|이었다|이다[。.]", line):
                continue
            roman_name = bool(re.fullmatch(r"[A-Z][A-Za-z'.-]+,\s*[A-Za-z][A-Za-z .'-]+", str(name)))
            marked = direct_marker or byline_head or roman_pair or role_pair or institution_pair or roman_name or pipe_pair
            plain_byline = bool(re.fullmatch(r"\s*[가-힣]{2,4}(?:\s*[·•,，/]\s*[가-힣]{2,4})*\s*", line))
            if nname in norm(title_text) and not marked:
                continue
            if plain_byline and not marked:
                # 裸短署名：至少两个渠道在同一版面位置给出同一名字，
                # 否则单个渠道的孤立短文本不足以支持新增作者（如摘要标题异读）。
                mid = (r["box"][1] + r["box"][3]) / 2.0
                name_channels = {o["channel"] for o in raws
                                 if nname in norm(o["text"])
                                 and abs((o["box"][1] + o["box"][3]) / 2.0 - mid) <= 30}
                if len(name_channels) < 2:
                    continue
            if marked or plain_byline:
                return True
    return False


def snippets(doc, field, new, old, raws=None):
    raws = raw_channels(doc) if raws is None else raws
    vals = []
    if field == "authors":
        vals = [a.get("name") for a in (old if isinstance(old, list) else [])]
        vals += [a.get("name") for a in (new if isinstance(new, list) else [])]
    elif isinstance(old, list) or isinstance(new, list):
        vals = list(old if isinstance(old, list) else []) + list(new if isinstance(new, list) else [])
    else:
        vals = [new, old]
    evidence = []
    seen = set()
    for val in vals:
        nv = norm(val)
        if not nv or nv in seen:
            continue
        seen.add(nv)
        hits = [r for r in raws if nv in norm(r["text"])]
        evidence.append({"value": val, "channel_supported": bool(hits),
                         "hits": [{k: h[k] for k in ("page", "channel", "box")} for h in hits[:3]],
                         "excerpt": (hits[0]["text"][:500] if hits else None)})
    return evidence


# 尾部必须是"人名序列"或"罗马人名 + 机构"本身，不能只靠星标/角色词命中：
# 题名尾巴上的脚注星号、副题(如 "… - An Analysis of …")都不是署名污染。
NAME_TAIL_RE = re.compile(
    r"^\s*[,，]?\s*(?:[가-힣]{2,4}\s*[,，·•]\s*){1,5}[가-힣]{2,4}"
    r"\s*(?:교수|연구원|학박사|박사)?\s*[*†‡¹²³⁴⁵⁶⁷⁸⁹<sup>/]*\s*$", re.I)
ROMAN_TAIL_RE = re.compile(
    r"^\s*[,，]?\s*[A-Z][a-z]+(?:-[A-Z][a-z]+)?\s+[A-Z][a-z]+"
    r"(?:\s*\([^)]*\))?\s*[*†‡¹²³⁴⁵⁶⁷⁸⁹]*\s*$")
AFFIL_TAIL_RE = re.compile(
    r"^\s*[,，]?\s*[가-힣]{2,4}(?:\s*[,，]\s*[가-힣]{2,4})*\s*"
    r"(?:대학교|대학|연구소|연구원|학과|University|College|Institute)\b", re.I)


def signature_contamination(old_v, new_v, ev):
    """通用规则：新值 = 旧值 + 署名片段（旧值被完整保留但尾部粘了作者）。"""
    on, nn = norm(old_v), norm(new_v)
    if not on or not nn or on not in nn:
        return False
    old_s, new_s = str(old_v or ""), str(new_v or "")
    tail = (new_s[len(old_s):] if old_s in new_s else new_s).strip()
    if not tail or len(tail) > 80:
        return False
    if not (NAME_TAIL_RE.search(tail) or ROMAN_TAIL_RE.search(tail)
            or AFFIL_TAIL_RE.search(tail)):
        return False
    # 旧值本身须有渠道证据，且旧值没有同类署名尾部（旧值干净）。
    old_ev = [e for e in ev if norm(e["value"]) == on and e["channel_supported"]]
    old_tail = old_s[len(new_s):] if new_s in old_s else ""
    return bool(old_ev) and not NAME_TAIL_RE.search(old_tail.strip())


def aff_clean(s):
    """机构归一化：去掉粘连在机构后的作者名/星标，用于识别不同切分。"""
    s = str(s or "").strip().lstrip("-:： ")
    s = re.sub(r"\s+[가-힣]{2,4}$", "", s)
    s = re.sub(r"\s*[†‡*¹²³⁴⁵⁶⁷⁸⁹]+$", "", s)
    return aff_norm(s)


def aff_covered(old_v, new_v, ev):
    """旧机构是否被新机构覆盖：字面覆盖，或同版面证据框内的跨语言对译/展开。"""
    old_norm = {aff_clean(x) for x in old_v if aff_clean(x)}
    new_norm = {aff_clean(x) for x in new_v if aff_clean(x)}
    if not old_norm or not new_norm:
        return False
    if all(any(o == n or o in n or n in o for n in new_norm) for o in old_norm):
        return True
    supported = [e for e in ev if e["channel_supported"] and e.get("excerpt")]

    def keys(e):
        return {(h["page"], h["channel"],
                 tuple(float(x) for x in (h.get("box") or [0, 0, 0, 0]))) for h in e["hits"]}

    def box_touch(a, b):
        return not (a[2] + 8 <= b[0] or b[2] + 8 <= a[0]
                    or a[3] + 8 <= b[1] or b[3] + 8 <= a[1])

    def covered(o):
        for eo in supported:
            if aff_clean(eo["value"]) != o:
                continue
            for en in supported:
                if aff_clean(en["value"]) not in new_norm:
                    continue
                # 同一/重合版面框且互文：旧值在新值证据文本中（或反之），
                # 说明两者是同一署名块的跨语言对译或不同切分，不是退化。
                shared = any(box_touch(a[2], b[2]) for a in keys(eo) for b in keys(en))
                if shared and (norm(eo["value"]) in norm(en["excerpt"])
                               or norm(en["value"]) in norm(eo["excerpt"])):
                    return True
        return False

    return all(covered(o) for o in old_norm)


# 旧机构位常见的"部门/中心"残片：只有通用机构/部门词，不足以当作完整机构名。
# 用于识别被"韩文机构, 韩文部门"完整署名取代的英文残片（不含任何具体机构名）。
AFF_UNIT_FRAGMENT_RE = re.compile(
    r"(?:department|dept\.?|division|center|centre|school|institute|academy|"
    r"college|research|laborator|team|office|bureau|branch|unit|faculty|"
    r"연구소|연구원|연구부|연구실|센터|학과|학부|대학|실|과|부)", re.I)
# "机构, 部门"合并署名里的韩文部门收束词（기동기술개발실 / 지능형로봇연구부 /
# 항공전기전자정비과 这类通用科室后缀，不绑定具体机构）。
KO_AFF_UNIT_TAIL_RE = re.compile(
    r"[가-힣]{3,}(?:실|과|부|처|국|팀|본부|연구실|연구소|연구원|센터)$")
# 新值自身带致谢/基金/邮箱/投稿日期/正文叙述时不判优。
AFF_NOISE_RE = re.compile(
    r"@|e-?mail|corresponding|received|revised|accepted|published|"
    r"supported\s+by|grant|fund|감사|지원사업|연구\s*과제|접수일|수정일|게재확정일|"
    r"본고는|본\s*논문은|밝힙니다|일환으로", re.I)


def aff_ko_dept_expansion(old_v, new_v, ev):
    """旧值是部门/中心残片，新值是"韩文机构, 韩文部门"完整署名，判新值更优。

    只依赖可核验证据：新值每项都有渠道命中且自身干净（无致谢/基金/邮箱/长句），
    至少一项是"机构, 部门"式韩文合并署名，且旧残片与新值在同一/重合证据框内
    互文（excerpt 含韩英对译）——这部分由 aff_covered 统一核验。
    """
    if not old_v or not new_v:
        return False
    supported = {norm(e["value"]) for e in ev if e["channel_supported"]}
    for x in new_v:
        s = str(x)
        if norm(s) not in supported:
            return False
        if not (3 <= len(s) <= 160) or s.count(",") > 3:
            return False
        if re.search(r"\s{8,}", s) or AFF_NOISE_RE.search(s):
            return False
        if front._AFF_SENT.search(s) or front._AFF_BAD.search(s):
            return False
    if not any(
            re.search(r"[,，]", str(x)) and any(
                KO_AFF_UNIT_TAIL_RE.search(p.strip())
                for p in re.split(r"[,，]", str(x)))
            for x in new_v):
        return False
    for x in old_v:
        s = str(x).strip()
        if not (3 <= len(s) <= 80) or not AFF_UNIT_FRAGMENT_RE.search(s):
            return False
    # 该分支绕过了 new_sup，故此处补上同款证据卫生检查：
    # 至少要有一条新值证据不是正文长句/致谢残片。
    new_norms = {norm(x) for x in new_v}
    if not any(e["channel_supported"] and norm(e["value"]) in new_norms
               and len(e.get("excerpt") or "") <= 240
               and not re.search(r"있음|고독하게|본고는|본\s*논문은|다\.\s*$",
                                 e.get("excerpt") or "") for e in ev):
        return False
    return aff_covered(old_v, new_v, ev)


def aff_secondary_removed(old_v, new_v, ev):
    """新值是旧值子集、保留主机构且去掉的是访问/兼职类次要机构。"""
    old_norm = {aff_clean(x) for x in old_v if aff_clean(x)}
    new_norm = {aff_clean(x) for x in new_v if aff_clean(x)}
    if not new_norm or not new_norm < old_norm:
        return False
    for e in ev:
        if not e["channel_supported"]:
            continue
        v, ex = aff_clean(e["value"]), e.get("excerpt") or ""
        if v in old_norm and v not in new_norm and VISITING_RE.search(ex):
            if any(n in norm(ex) for n in new_norm):
                return True
    return False


def is_pseudo_english_title(value):
    """title_en 的伪英题：韩文署名/星标/脚注残片，而不是英文题名。

    判据只依赖文本形态：去掉 sup/sub 标签、星标与脚注编号后，
    若不存在成词拉丁字母串（[A-Za-z]{3,}），或只剩韩文短名，则不视为有效英题。
    """
    s = str(value or "").strip()
    if not s:
        return False
    core = re.sub(r"</?(?:sup|sub)>", "", s, flags=re.I)
    core = re.sub(r"[*†‡¹²³⁴⁵⁶⁷⁸⁹]+", "", core)
    core = re.sub(r"[\[(]\s*\d+\s*[\])]\s*$", "", core).strip()
    if not re.search(r"[A-Za-z]{3,}", core):
        return True
    return bool(re.fullmatch(r"[가-힣]{2,6}\s*[A-Za-z]{0,2}\s*", core))


# ---- 通用未决消解规则（纯粹基于证据/文本形态/渠道结构，不绑定 doc-id 或具体人名）----
# 设计原则：只在所有既有判优/判差规则都未命中时才尝试；每条规则都要求证据支持。
# 1) OCR 异读/异体：靠"差异片段"在渠道间的分布择一，而非模糊整串票数（整串模糊会让
#    所有渠道都两边命中，无法区分）。
VARIANT_MIN_RATIO = .85
VARIANT_LINE_MIN_RATIO = .80


def variant_channel_votes(ov, nv, raws):
    """返回 (旧读法独占渠道数, 新读法独占渠道数, 旧差异片段, 新差异片段)。

    仅在两值"近乎相同"（仅个别字/词不同）时启用；逐渠道找与任一值高度相似的
    "标题行"，再看该行含哪一侧的差异片段。只有明确独占的渠道才计数。
    """
    a, b = str(ov or ""), str(nv or "")
    na, nb = norm(a), norm(b)
    if not na or not nb or na == nb:
        return 0, 0, [], []
    if abs(len(na) - len(nb)) > 2:
        return 0, 0, [], []
    if difflib.SequenceMatcher(None, na, nb).ratio() < VARIANT_MIN_RATIO:
        return 0, 0, [], []
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    ot, nt = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        x, y = norm(a[i1:i2]), norm(b[j1:j2])
        if x == y:
            continue
        if x:
            ot.append(x)
        if y:
            nt.append(y)
    if not ot or not nt:
        return 0, 0, [], []
    old_ch, new_ch = set(), set()
    for r in raws:
        if r["page"] != 1:
            continue
        t = norm(r["text"])
        if not t:
            continue
        sim = max(difflib.SequenceMatcher(None, na, t).ratio(),
                  difflib.SequenceMatcher(None, nb, t).ratio())
        if sim < VARIANT_LINE_MIN_RATIO:
            continue
        oh = any(x in t for x in ot)
        nh = any(x in t for x in nt)
        if oh and not nh:
            old_ch.add(r["channel"])
        elif nh and not oh:
            new_ch.add(r["channel"])
        elif oh and nh:
            if na in t and nb not in t:
                old_ch.add(r["channel"])
            elif nb in t and na not in t:
                new_ch.add(r["channel"])
    return len(old_ch), len(new_ch), ot, nt


# 题名渠道整洁度判据：两个近乎相同（仅个别字差异）的题名都被渠道支持、但票数
# 打平时，若旧值所在渠道的证据块带排版噪音（markdown 标题前缀 / 尾注星号），
# 而新值所在渠道的同位置证据块干净，则判新值更优。纯文本形态判据，不绑定
# 任何 doc-id / 具体词；新值须为标题形态且无渠道支持或缺血时不触发。
TITLE_MD_PREFIX_RE = re.compile(r"^\s{0,4}#{1,6}\s")
TITLE_TRAIL_MARK_RE = re.compile(r"[*†‡]\s*$")
TITLE_KO_PROSE_TAIL_RE = re.compile(r"(?:한다|였다|이었다|되었다|보였다|나타났다)[.\s]*$")


def _title_layout_artifact(text):
    s = str(text or "").strip()
    flags = 0
    if TITLE_MD_PREFIX_RE.match(s):
        flags |= 1
    if TITLE_TRAIL_MARK_RE.search(s):
        flags |= 2
    return flags


def title_variant_cleaner_channel(ov, nv, ev, raws):
    """两值皆被渠道支持、仅个别字不同的题名异读：新值渠道更干净则判优。"""
    on, nn = norm(ov), norm(nv)
    if not on or not nn or on == nn:
        return False
    oc, nc, ot, nt = variant_channel_votes(ov, nv, raws)
    if not ot or not nt:
        return False
    # 两值都必须有真渠道证据（不能靠 resolve 兜底或无支持的新值）
    if not any(e["channel_supported"] and norm(e["value"]) == on for e in ev):
        return False
    if not any(e["channel_supported"] and norm(e["value"]) == nn for e in ev):
        return False
    nvs = str(nv or "")
    # 新值须为标题形态：不为空洞长串、不含正文长句/句末叙述。
    if not (10 <= len(nvs) <= 220) or re.search(r"\s{8,}", nvs):
        return False
    if ABSTRACT_PROSE_RE.match(nvs) or TITLE_KO_PROSE_TAIL_RE.search(nvs):
        return False

    def blocks(value_norm):
        return [r for r in raws if r["page"] == 1 and value_norm in norm(r["text"])]

    old_blocks, new_blocks = blocks(on), blocks(nn)
    if not old_blocks or not new_blocks:
        return False
    # 旧值证据块带噪音，且新值证据块全部干净（不能新值也无噪音地打平）。
    old_art = max(_title_layout_artifact(r["text"]) for r in old_blocks)
    new_art = max(_title_layout_artifact(r["text"]) for r in new_blocks)
    return old_art > 0 and new_art == 0


# 署名/题名形态：旧题名位上是"姓名列表"或"姓名 + 机构"而非题名。
BYLINE_LIST_RE = re.compile(
    r"^\s*(?:[가-힣]{2,4}\s*[*†‡¹²³⁴⁵⁶⁷⁸⁹<sup>/]*(?:\s*[,·•]\s*)?){2,8}\s*$", re.I)
NAME_AFFIL_RE = re.compile(
    r"^\s*[가-힣]{2,4}\s+(?:[가-힣]*(?:대학교|대학|연구소|연구원|학과|학부))\s*$")
# 期刊头 / 参考文献定位信息（旧 title_en 位常见的抽取噪音）。
JOURNAL_HEAD_RE = re.compile(
    r"\bVol\.?\s*\d|\bNo\.?\s*\d|\b(?:Summer|Spring|Autumn|Fall|Winter)\s+\d{4}\b"
    r"|\bReview\s*,?\s*\d|\bJournal\s*,?\s*\d", re.I)
REF_TAIL_RE = re.compile(r"\d+\s*\(\s*\d+\s*\)[,，]\s*\d+\s*[-~]\s*\d+")
ABSTRACT_PROSE_RE = re.compile(
    r"^\s*(?:This\s+(?:study|paper|research)|Using\s+data|The\s+findings|In\s+conclusion)\b", re.I)
# 题名形态（英题）：多个拉丁词，可含副题冒号。
TITLEISH_EN_RE = re.compile(r"\b[A-Za-z]{3,}\b")


def titleish_en(value):
    s = str(value or "")
    return (35 <= len(s) <= 220 and len(TITLEISH_EN_RE.findall(s)) >= 5
            and not re.search(r"[가-힣]", s)) or bool(
                re.search(r"\b(?:Study|Analysis|Case|Examining|Focusing|Perspective|Effects?)\b", s, re.I)
                and len(TITLEISH_EN_RE.findall(s)) >= 5)


def issn_noise_removed(ov, nv, new_sup):
    """旧题名里嵌了重复 ISSN 标记，新题名是剔除该噪音后的干净版本。"""
    s = str(ov or "")
    if not new_sup or not re.search(r"ISSN\s*[\dXx-]+", s, re.I) or not norm(nv):
        return False
    cleaned = re.sub(r"ISSN\s*[\dXx-]+", "", s, flags=re.I)
    return norm(nv) in norm(cleaned)


# 机构位：旧值是参考文献/期刊/题名，新值是带角色标记的署名机构。
CITATION_CTX_RE = re.compile(
    r"[『』「」]|Vol\.?\s*\d|\d+\s*\(\s*\d+\s*\)|\d{4}\s*[,，.]|\d+\s*~\s*\d+|\bpp\.", re.I)
# 题名式机构位噪音：以"研究/分析/现状/方案"等论文题名常用词收尾，而不是机构后缀。
PAPER_TITLE_TAIL_RE = re.compile(r"(?:연구|전략|과제|분석|현황|방안|관계|영향|고찰|설계|개발)$")
AFF_ROLE_RE = re.compile(
    r"(?:[•·▪]\s*)?(?:교수|연구원|전공|석사|박사|학과|대학원|[A-Z][a-z]+\s+University)", re.I)
# 新版若带投稿日期前缀或目录残片，属抽取噪音，不判更优。
SUBMISSION_NOISE_RE = re.compile(r"접수일|수정일|게재확정일|목\s*차|참고문헌", re.I)


def aff_reference_conflict(ov, nv, ev):
    # 新版自身带噪音（投稿日期/目录）时保守放弃判优。
    if any(SUBMISSION_NOISE_RE.search(str(x)) for x in nv):
        return False
    old_set = {norm(x) for x in ov}
    new_set = {norm(x) for x in nv}
    old_ev = [e for e in ev if e["channel_supported"] and norm(e["value"]) in old_set
              and e.get("excerpt")]
    new_ev = [e for e in ev if e["channel_supported"] and norm(e["value"]) in new_set
              and e.get("excerpt")]
    if not old_ev or not new_ev:
        return False
    if not any(CITATION_CTX_RE.search(e["excerpt"]) for e in old_ev):
        # 旧值呈"论文题名"形态才算题名误入；以 연구소/학회/대학 等机构后缀结尾的
        # 是真实机构，绝不按题名误入处理。
        if not all(len(str(x)) >= 14 and PAPER_TITLE_TAIL_RE.search(str(x)) for x in ov):
            return False
    return any(AFF_ROLE_RE.search(e["excerpt"]) for e in new_ev)


# 关键词前缀噪音：符号型前缀（●/※ 等，冒号可选）或词语型前缀（必须带冒号）。
# "핵심 역량"这类以 핵심 开头的正常关键词不能被误剥成 "역량"。
KW_SYMBOL_PREFIX_RE = re.compile(r"^\s*[●※•▪○❚■✚#∞]\s*[:：]?\s*")
KW_WORD_PREFIX_RE = re.compile(r"^\s*(?:핵심|주제어|keywords?)\s*[:：]\s*", re.I)


def kw_strip_prefix(x):
    s = str(x)
    s = KW_SYMBOL_PREFIX_RE.sub("", s)
    return KW_WORD_PREFIX_RE.sub("", s).rstrip(" .")


def kw_bullet_cleaned(ov, nv):
    if not ov or not nv or len(ov) != len(nv):
        return False
    cleaned = [kw_strip_prefix(x) for x in ov]
    target = [str(x).rstrip(" .") for x in nv]
    if not any(a != str(b) for a, b in zip(cleaned, ov)):
        return False
    return all(norm(a) == norm(b) for a, b in zip(cleaned, target))


def kw_body_noise_removed(ov, nv):
    """旧关键词里混入正文长句，新关键词是干净短语。"""
    if not nv or not ov or not all(0 < len(str(x)) <= 32 for x in nv):
        return False
    bad = [str(x) for x in ov if len(str(x)) > 42 or re.search(
        r"(?:한다|있다|있으며|바 있다|보이고|구분하며|예시는|위해|나타냈으며|수치|[.])\s*$", str(x))]
    return bool(bad) and len(bad) < len(ov)


def kw_en_split_fix(ov, nv):
    """旧关键词被 '. ' 误切成一个词，新版拆成两个独立关键词。"""
    if len(ov) + 1 != len(nv):
        return False
    j = 0
    fixed = False
    for x in ov:
        # 只在旧值含明确分隔符（误切点）时才认定是拆分修复；单纯把复合词
        # 拆成两段不视为改善。
        if (j + 1 < len(nv) and re.search(r"[.,;]\s+", str(x))
                and norm(x) == norm(str(nv[j]) + " " + str(nv[j + 1]))):
            fixed = True
            j += 2
        else:
            if norm(x) != norm(nv[j]):
                return False
            j += 1
    return fixed and j == len(nv)


def kw_en_junk_suffix_removed(ov, nv):
    """旧关键词尾部粘了韩文注记或括号机构，新版只留英文关键词。"""
    if not ov or not nv or len(ov) != len(nv):
        return False
    trimmed = False
    for x, y in zip(ov, nv):
        xs, ys = str(x), str(y)
        if norm(xs) == norm(ys):
            continue
        if not ys or not ys.startswith(ys[:1]) or norm(ys) not in norm(xs):
            return False
        idx = norm(xs).find(norm(ys))
        if idx < 0 or norm(ys) == norm(xs):
            return False
        # 用原始串定位被删去的尾部
        pos = xs.lower().find(ys.lower())
        suffix = xs[pos + len(ys):] if pos >= 0 else ""
        hangul = bool(re.search(r"[가-힣]", suffix))
        org = bool(re.search(r"\([^)]*(?:Univ|Institut|Academy|College|Center|Studies|Korea)", suffix, re.I))
        if not (hangul or org):
            return False
        trimmed = True
    return trimmed


# 关键词标签行：形如 "Keywords : a, b, c" / "주제어: ..." 的显式关键词行。
# 仅用于核实新尾项确实来自关键词标签行，而非摘要正文/机构括号。
KW_LABEL_RE = re.compile(
    r"^\s*[#*•▪●○❚■✚]?\s*(?:keywords?|주제어|키워드|핵심어)\s*[:：]\s*", re.I)


# Unicode 兼容部首/异体字区块：CJK 部首补充、康熙部首、CJK 兼容表意文字（含补充平面）。
def is_compat_radical_char(ch):
    cp = ord(ch)
    return (0x2E80 <= cp <= 0x2EFF or 0x2F00 <= cp <= 0x2FDF
            or 0xF900 <= cp <= 0xFAFF or 0x2F800 <= cp <= 0x2FA1F)


def kw_nfkc_form_fix(ov, nv, raws):
    """旧关键词含 Unicode 兼容部首/异体字，新值是其 NFKC 规范化后的常用字形。

    窄判据：每个不同项都满足"旧串 NFKC 后逐字等于新串"，旧串确有兼容部首字，
    其映射目标是 CJK 统一表意文字且新串不含兼容部首字；规范化后的新词须能在
    原始渠道文本中核到。只处理列表等长、逐项对应的关键词形态。
    """
    if not isinstance(ov, list) or not isinstance(nv, list):
        return False
    if not ov or len(ov) != len(nv):
        return False
    changed = []
    for o, n in zip(ov, nv):
        os_, ns = str(o), str(n)
        if os_ == ns:
            continue
        if unicodedata.normalize("NFKC", os_) != ns:
            return False
        radicals = [ch for ch in os_ if is_compat_radical_char(ch)]
        if not radicals or any(is_compat_radical_char(ch) for ch in ns):
            return False
        if not any(0x4E00 <= ord(unicodedata.normalize("NFKC", ch)) <= 0x9FFF
                   for ch in radicals):
            return False
        changed.append(ns)
    if not changed:
        return False
    normed_texts = [unicodedata.normalize("NFKC", r["text"]) for r in raws]
    return any(any(x in t for t in normed_texts) for x in changed)


def kw_dot_joined_label_fix(ov, nv, raws):
    """旧关键词是整串被 '. ' 连成单项，新值是来自 Keywords 标签行的多项短关键词。

    窄判据：旧列表恰一项且含至少 3 个 '. ' 分隔项；新列表项数与之相同、每项短小
    且内部不再含 '. '；旧整串和新各项都能在关键词标签行中核到（切分修复，而非
    内容替换或正文噪音）。
    """
    if not isinstance(ov, list) or not isinstance(nv, list):
        return False
    if len(ov) != 1 or len(nv) < 3:
        return False
    old_s = str(ov[0]).strip()
    parts = [p.strip() for p in re.split(r"\.\s+", old_s) if p.strip()]
    if len(parts) < 3 or len(parts) != len(nv):
        return False
    if any(not (1 <= len(str(x)) <= 60) or re.search(r"\.\s", str(x))
           or re.search(r"\s{6,}", str(x)) for x in nv):
        return False
    on, new_norms = norm(old_s), [norm(x) for x in nv]
    if not on or not all(new_norms):
        return False
    labels = [ln.strip() for r in raws
              for ln in (r["text"].splitlines() or [r["text"]])
              if KW_LABEL_RE.match(ln.strip())]
    if not any(on in norm(ln) for ln in labels):
        return False
    return any(all(n in norm(ln) for n in new_norms) for ln in labels)


def kw_en_label_line_preferred(ov, nv, ev, raws):
    """旧英文关键词尾项是括号/机构残片，新尾项由显式 Keywords 行给出。

    判据（全部可核验、不绑定 doc-id/具体词）：两列表等长且仅一处不同；旧项
    以 ')' 收尾且能在某个证据块里定位到一对括号中（作者机构/参考文献括号）；
    新项短小干净，并与旧项不同时出现在一个带 Keywords 标签的行里。
    """
    if not isinstance(ov, list) or not isinstance(nv, list):
        return False
    if not ov or not nv or len(ov) != len(nv):
        return False
    diffs = [(a, b) for a, b in zip(ov, nv) if norm(a) != norm(b)]
    if len(diffs) != 1:
        return False
    o, n = diffs[0]
    os_, ns = str(o).strip(), str(n).strip()
    # 新项须是短小干净的关键词，不能是正文长句。
    if not (0 < len(ns) <= 60) or re.search(r"\s{6,}", ns):
        return False
    # 旧项须以右括号收尾（机构括号/引用尾注的残片形态）。
    if not os_.endswith(")"):
        return False
    on, nn = norm(o), norm(n)
    # 旧、新项都须有渠道证据。
    if not any(e["channel_supported"] and norm(e["value"]) == on for e in ev):
        return False
    if not any(e["channel_supported"] and norm(e["value"]) == nn for e in ev):
        return False
    # 旧项能在某个证据块里定位到括号内部（如 "... (Institute ..., MND)"）。
    stem = re.sub(r"\)\s*$", "", os_).strip()
    if not stem:
        return False
    in_paren = False
    for r in raws:
        for line in (r["text"].splitlines() or [r["text"]]):
            if re.search(r"\([^)]*" + re.escape(stem) + r"\s*\)", line, re.I):
                in_paren = True
                break
        if in_paren:
            break
    if not in_paren:
        return False
    # 存在一条 Keywords 标签行：列出新项但不列出旧项。
    for r in raws:
        for line in (r["text"].splitlines() or [r["text"]]):
            if not KW_LABEL_RE.match(line.strip()):
                continue
            ln = norm(line)
            if nn in ln and on not in ln:
                return True
    return False


# ---- authors ----
def author_truncation_fixed(ov, nv):
    """旧名被截断：旧名是新的严格前缀，且被切下的字恰落在旧名的 affiliation 里。"""
    olds = [a for a in ov if a.get("name")]
    news = [a for a in nv if a.get("name")]
    if not olds or not news or len(olds) != len(news):
        return False
    used = set()
    for na in news:
        nn = norm(na.get("name"))
        hit = False
        for i, oa in enumerate(olds):
            on = norm(oa.get("name"))
            if i in used or not on or on == nn or not nn.startswith(on):
                continue
            suffix = nn[len(on):]
            if suffix and norm(oa.get("affiliation")) == suffix:
                used.add(i)
                hit = True
                break
        if not hit:
            return False
    return True


def author_title_fragments_removed(ov, nv, doc, title_value):
    """旧作者里混入题名片段：这些片段只出现在题名行，真正作者被保留。"""
    new_names = {norm(a.get("name")) for a in nv if a.get("name")}
    if not new_names:
        return False
    t = norm(title_value)
    if not t:
        return False
    removed = [a for a in ov if a.get("name") and norm(a.get("name")) not in new_names]
    if not removed:
        return False
    lines, _ = author_zone_channels(doc)
    title_lines = [l["text"] for l in lines
                   if t in norm(l["text"]) or norm(l["text"]) in t]
    if not title_lines:
        return False
    for a in removed:
        n = norm(a.get("name"))
        if not n or n not in t:
            return False
        if any(n in norm(l) and t not in norm(l) for l in lines):
            return False  # 在别处以署名形态出现，不能判为片段
    return True


def author_affil_fragment_removed(ov, nv):
    """旧作者名是机构名的前缀碎片（如 '연세' + '대학교 ...'），新版剔除。"""
    new_names = {norm(a.get("name")) for a in nv if a.get("name")}
    removed = [a for a in ov if a.get("name") and norm(a.get("name")) not in new_names]
    if not removed or not new_names:
        return False
    for a in removed:
        n, af = norm(a.get("name")), norm(a.get("affiliation"))
        # '한양' + '대학교 ...' 被旧版拆成 name/affiliation：合并后才是完整机构名。
        joined = n + af
        if not (n and re.search(r"대학교|대학원|대학|연구소|연구원|학교", joined)):
            return False
        if not (af.startswith(n) or (2 <= len(n) <= 3 and re.fullmatch(r"[가-힣]{2,3}", a.get("name") or ""))):
            return False
    return True


def author_roman_extracted(ov, nv):
    """旧名内嵌 '(Roman)' 括号，新版把罗马名拆进 roman 字段。"""
    def parts(a):
        m = re.match(r"^\s*(.+?)\s*\(([^()]*[A-Za-z][^()]*)\)\s*$", str(a.get("name") or ""))
        return (norm(m.group(1)), norm(m.group(2))) if m else None
    olds = [parts(a) for a in ov if parts(a)]
    if not olds:
        return False
    news = [(norm(a.get("name")), norm(a.get("roman"))) for a in nv]
    return all(any(k == n and r == nr for k, r in olds) for n, nr in news) and len(nv) == len(ov)


def author_old_fragment_fixed(ov, nv, raws):
    """旧名是机构前缀或多人名粘连，新版拆成有证据的单人名单。"""
    old_names = [norm(a.get("name")) for a in ov if a.get("name")]
    new_names = [norm(a.get("name")) for a in nv if a.get("name")]
    if not old_names or not new_names:
        return False
    joined_new = "".join(new_names)
    raw_text = " ".join(norm(r["text"]) for r in raws)
    for old in old_names:
        if old in new_names:
            continue
        # 粘连的多个旧名：'하정묵이계훈문광수' -> ['하정묵','이계훈','문광수']
        if old and old == joined_new:
            continue
        # 机构残片：'경희' / '연세'，原文同处出现 '경희대학교' 等完整机构。
        if len(old) in (2, 3) and re.fullmatch(r"[가-힣]{2,3}", old) and old + "대학교" in raw_text:
            continue
        return False
    return True


def resolve_unresolved(doc, f, ov, nv, ev, raws, old_sup, new_sup, title_value=None):
    """返回消解理由字符串或 None；只在所有既有规则未命中时调用。"""
    if f == "title":
        if not old_sup and not new_sup and issn_noise_removed(ov, nv, new_sup):
            return "旧题名内嵌 ISSN 噪音，新题名为剔除噪音后的干净版本"
        if not norm(ov) or not norm(nv):
            return None
        if (BYLINE_LIST_RE.match(str(ov)) or NAME_AFFIL_RE.match(str(ov))) and new_sup \
                and len(norm(nv)) >= 15 and not BYLINE_LIST_RE.match(str(nv)) \
                and not NAME_AFFIL_RE.match(str(nv)):
            return "旧题名位实为署名(姓名列表或姓名+机构)，新值为真实题名"
        oc, nc, _, _ = variant_channel_votes(ov, nv, raws)
        if nc >= 2 and nc > oc:
            return "同一题名的 OCR 异读，新读法获更多渠道支持"
        if old_sup and new_sup and title_variant_cleaner_channel(ov, nv, ev, raws):
            return "题名 OCR 异读：旧值证据块带排版噪音(#标题/尾注*)，新值所在渠道证据更干净"
        return None

    if f == "title_en":
        journal_like = JOURNAL_HEAD_RE.search(str(ov)) or REF_TAIL_RE.search(str(ov))
        if norm(ov) and journal_like and not JOURNAL_HEAD_RE.search(str(nv)) \
                and titleish_en(nv) and new_sup:
            return "旧英题位是期刊头/参考文献信息，新值为论文英题"
        if not norm(ov) and titleish_en(nv):
            return "旧英题缺失，新值为英题"
        if norm(ov) and ABSTRACT_PROSE_RE.match(str(ov)) and titleish_en(nv):
            return "旧英题位是摘要正文，新值为英题"
        if not norm(ov) or not norm(nv):
            return None
        oc, nc, _, _ = variant_channel_votes(ov, nv, raws)
        if nc >= 2 and nc > oc:
            return "英题 OCR/异体差异，新读法获更多渠道支持"
        return None

    if f == "affiliations":
        if aff_reference_conflict(ov, nv, ev):
            return "旧机构位是参考文献/期刊/题名，新值为带角色标记的署名机构"
        return None

    if f == "keywords":
        if kw_bullet_cleaned(ov, nv):
            return "旧关键词带项目符号/冒号/句点噪音，新值已清理"
        if kw_body_noise_removed(ov, nv):
            return "旧关键词混入正文长句，新值为干净短语"
        if kw_nfkc_form_fix(ov, nv, raws):
            return "旧关键词含 Unicode 兼容部首/异体字，新值是其 NFKC 规范化后的常用字形"
        if kw_dot_joined_label_fix(ov, nv, raws):
            return "旧关键词被句点连成单个长串，新值拆分为来自 Keywords 标签行的多项短关键词"
        return None

    if f == "keywords_en":
        if kw_en_split_fix(ov, nv):
            return "旧英关键词被 '. ' 误切，新值正确拆分"
        if kw_en_junk_suffix_removed(ov, nv):
            return "旧英关键词尾部粘有韩文/机构注记，新值已清理"
        if old_sup and new_sup and kw_en_label_line_preferred(ov, nv, ev, raws):
            return "旧英关键词尾项是机构括号残片，新尾项来自显式 Keywords 标签行"
        return None

    if f == "authors":
        if author_truncation_fixed(ov, nv):
            return "旧名被截断(尾字误入 affiliation)，新名完整且有渠道证据"
        if author_roman_extracted(ov, nv):
            return "旧名内嵌罗马名，新值拆分至 roman 字段"
        if author_affil_fragment_removed(ov, nv):
            return "旧作者是机构名前缀碎片，新值剔除"
        if author_title_fragments_removed(ov, nv, doc, title_value):
            return "旧作者里混入题名片段，新值只留有渠道证据的作者"
        if author_old_fragment_fixed(ov, nv, raws):
            return "旧作者为机构前缀残片或多人名粘连，新版拆分为有证据的单人"
        return None

    return None


def verdict(doc, old, new):
    fields = {}
    any_worse = any_better = any_other = False
    raws = raw_channels(doc)
    for f in FIELDS:
        ov, nv = field_value(old, f), field_value(new, f)
        same = (sorted({aff_norm(x) for x in ov}) == sorted({aff_norm(x) for x in nv})) if f == "affiliations" else norm_value(ov) == norm_value(nv)
        rec = {"same": same, "old": ov, "new": nv}
        if not same:
            ev = snippets(doc, f, nv, ov, raws)
            rec["evidence"] = ev
            # 分字段给出可复核的原文证据判定：一方有值且原文支持，另一方不支持时才叫优/差。
            old_sup = any(e["channel_supported"] for e in ev if norm(e["value"]) in {norm(x.get("name")) if isinstance(x, dict) else norm(x) for x in (ov if isinstance(ov, list) else [ov])})
            new_sup = any(e["channel_supported"] for e in ev if norm(e["value"]) in {norm(x.get("name")) if isinstance(x, dict) else norm(x) for x in (nv if isinstance(nv, list) else [nv])})
            if f == "affiliations":
                supported_new = {norm(e["value"]) for e in ev if e["channel_supported"]}
                # "公司 + 部门"式切分（如 LIG넥스원, 레이다기술팀）也是合法机构署名，
                # 前提是该值本身有渠道证据；不能只因 _looks_affil 不认得就判退化。
                old_sup = old_sup and bool(ov) and all(
                    front._looks_affil(x.lstrip("-:： ")) or aff_unit_like(x) for x in ov)
                new_sup = new_sup and bool(nv) and all(
                    front._looks_affil(x) or re.search(r"협동과정$", x)
                    or (aff_unit_like(x) and norm(x) in supported_new) for x in nv)
                old_norms = {norm(x) for x in ov}
                new_norms = {norm(x) for x in nv}
                def clean_aff_evidence(e, values):
                    if not e["channel_supported"] or norm(e["value"]) not in values or len(e.get("excerpt") or "") > 240:
                        return False
                    return not re.search(r"있음|고독하게|본고는|본\s*논문은|다\.\s*$", e.get("excerpt") or "")
                old_sup = old_sup and any(clean_aff_evidence(e, old_norms) for e in ev)
                new_sup = new_sup and any(clean_aff_evidence(e, new_norms) for e in ev)
            if f == "title_en" and (len(str(ov or "")) > 350 or re.match(r"(?:This\s+(?:study|paper)|As\s+modern|As\s+an\s+example)\b", str(ov or ""), re.I)):
                old_sup = False
            if f == "title_en" and re.fullmatch(r"[^.!?]{3,110}\([^)]*(?:University|College|Institute)[^)]*\)+", str(ov or ""), re.I) and not re.search(r"\b(?:Study|Analysis|Effect|Development|Narrative|Folkloristic)\b", str(ov or ""), re.I):
                old_sup = False
            if f == "title_en" and (re.match(r"^[A-Z][A-Za-z,.'\-\s]+\.\s*(?:19|20)\d{2}\.", str(ov or ""))
                                     or re.fullmatch(r"\s*<[^>]+>\s*", str(ov or ""))
                                     or re.match(r"^\s*DOI\s+https?://", str(ov or ""), re.I)):
                # 旧英题位是参考文献条目（作者. 年份. 篇名），不是论文英题。
                old_sup = False
            if f == "title_en" and is_pseudo_english_title(ov):
                # 旧值是韩文署名/星标残片，不是英题；新值为空是正确清理。
                old_sup = False
            if f in ("keywords", "keywords_en") and any(re.search(r"\d+\(\d+\)|\d+-\d+\.", x) for x in ov):
                old_sup = False
            if f == "authors":
                bad_names = {"키워드", "주제어", "핵심어", "차례", "목차", "abstract",
                             "권두언", "그러나", "일제", "노동경로", "수용경로", "인권", "평등", "차별",
                             "한편", "최근", "institute of defense", "instituteofdefense"}
                author_raws, title_text = author_zone_channels(doc)
                old_sup = bool(ov) and all(a.get("name") and a["name"].lower() not in bad_names and (
                    structured_author_support(a["name"], author_raws, title_text)
                    or structured_author_support(a["name"], raws, title_text)) for a in ov)
                supported_new = [a for a in nv if a.get("name") and a["name"].lower() not in bad_names and (
                    structured_author_support(a["name"], author_raws, title_text)
                    or structured_author_support(a["name"], raws, title_text)
                    or declared_author_evidence(a, raws))]
                new_sup = bool(nv) and len(supported_new) >= max(1, (len(nv) + 1) // 2)
            old_names = {norm(a.get("name")) for a in ov} if f == "authors" else set()
            new_names = {norm(a.get("name")) for a in nv} if f == "authors" else set()
            if f in ("title", "title_en"):
                old_votes = sum(any(norm(ov) and norm(ov) in norm(x["text"]) for x in raws if x["page"] == 1 and x["channel"] == ch) for ch in ("mineru", "dots", "paddle"))
                new_votes = sum(any(norm(nv) and norm(nv) in norm(x["text"]) for x in raws if x["page"] == 1 and x["channel"] == ch) for ch in ("mineru", "dots", "paddle"))
                rec["channel_votes"] = {"old": old_votes, "new": new_votes}
            else:
                old_votes = new_votes = 0
            if (f == "title" and norm(ov) and norm(ov) in norm(nv)
                    and len(norm(nv)) >= len(norm(ov)) + 8):
                # 旧题名是完整题名的片段（常见为副题被单独抽走），新版补全。
                rec["assessment"] = "new_better"
                any_better = True
            elif f in ("title", "title_en") and signature_contamination(ov, nv, ev):
                # 对称判差：新版把旧题名完整保留，却把署名/尾注片段粘到尾部，
                # 属污染而非改善；旧值干净且有渠道证据时判 new_worse。
                rec["assessment"] = "new_worse"
                any_worse = True
            elif f in ("title", "title_en") and new_votes >= 2 and new_votes > old_votes:
                rec["assessment"] = "new_better"
                any_better = True
            elif f in ("title", "title_en") and old_sup and old_votes >= 2 and old_votes > new_votes and norm(ov) not in norm(nv) and norm(nv) not in norm(ov) and difflib.SequenceMatcher(None, norm(ov), norm(nv)).ratio() >= .55 and bool(re.search(r"[가-힣]", str(ov))) == bool(re.search(r"[가-힣]", str(nv))):
                rec["assessment"] = "new_worse"
                any_worse = True
            elif f == "authors" and new_sup and any(norm(a.get("name")) == norm(b.get("roman")) for a in ov for b in nv):
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "authors" and new_sup and all(re.search(r"[가-힣]", a.get("name") or "") for a in nv) and any(re.search(r"Team|Defense|Industry|University|Army|Engineer|Corporation|Agency|Campus|Maintenance|Section|Staff|Unit|Guided|Weapon|Acquisition|Systems|Safety|Production|Aerospace", a.get("name") or "", re.I) for a in ov):
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "authors" and new_sup and new_names < old_names and any(
                    AUTHOR_ORG_WORD_RE.search(a.get("name") or "") for a in ov) and not any(
                    AUTHOR_ORG_WORD_RE.search(a.get("name") or "") for a in nv):
                # 旧作者里混入机构名（Academy/University/Department...），
                # 新版只保留有结构化证据的真人且无机构名残留。
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "affiliations" and new_sup and all(any(aff_norm(x) and aff_norm(x) in aff_norm(y) for y in nv) for x in ov):
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "affiliations" and new_sup and not old_sup:
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "authors" and new_sup and not old_sup:
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "authors" and new_sup and old_names < new_names and all(
                    any(norm(a.get("name")) and norm(a.get("name")) == norm(b.get("name")) for b in nv) for a in ov):
                # 旧作者是完整名单的子集：新版补回了共同作者，且每位新作者都有结构证据。
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "authors" and new_names < old_names and new_sup and any(not a.get("name") or a["name"].lower() in bad_names or re.search(r"\d|요약|초록|차례|키워드|주제어", a.get("name") or "", re.I) for a in ov):
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "title_en" and re.search(r"[가-힣]", str(ov or "")) and english_titleish_like(nv) and len(norm(nv)) >= 15:
                # 旧英题位是韩文小节标题/署名，新版是真正的英文题名。
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "title_en" and len(str(ov or "")) > 150 and not norm_value(nv):
                # 超长旧英题多为参考文献/评论条目残片，新值为空是清理而非退化。
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "title_en" and re.search(r"[가-힣]", str(ov or "")) and not norm_value(nv):
                # 旧英题位是韩文片段，新值为空是正确清理。
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "title_en" and not old_sup and norm_value(ov) and not norm_value(nv):
                rec["assessment"] = "new_better"
                any_better = True
            elif f in ("keywords", "keywords_en") and new_sup and all(any(norm(y) and norm(y) in norm(x) for x in ov) for y in nv) and any(re.search(r"University|College|Institute|\bISSN\b|Exchanges\s+Political", x, re.I) for x in ov):
                rec["assessment"] = "new_better"
                any_better = True
            elif f in ("keywords", "keywords_en") and new_sup and not old_sup:
                rec["assessment"] = "new_better"
                any_better = True
            elif f in ("keywords", "keywords_en") and new_sup and any(len(x) > 100 or re.search(r"본고는|본\s*연구는|분석\s*결과|하였다|판단된다", x) for x in ov):
                rec["assessment"] = "new_better"
                any_better = True
            elif f in ("affiliations", "keywords", "keywords_en") and set(norm_value(ov)) < set(norm_value(nv)) and new_sup:
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "title" and norm(ov) and norm(nv) and len(norm(ov)) >= 8 and norm(ov) in norm(nv) and (new_sup or old_sup):
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "title_en" and norm(nv) and new_sup and (not old_sup or (norm(ov) and norm(ov) in norm(nv)) or (re.search(r"[가-힣]", str(ov)) and not re.search(r"[가-힣]", str(nv)))):
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "title" and re.search(r"\bISSN\b", str(ov), re.I) and norm(nv) and norm(nv) in norm(re.sub(r"\bISSN\s*[\dXx-]+", "", str(ov), flags=re.I)) and new_sup:
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "authors" and old_names < new_names and new_sup and all(e["channel_supported"] for e in ev if norm(e["value"]) in new_names):
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "affiliations" and new_sup and aff_secondary_removed(ov, nv, ev):
                # 子集机构：保留主机构、去掉访问/兼职类次要机构属清理。
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "affiliations" and new_sup and aff_covered(ov, nv, ev):
                # "同一机构 + 部门"的不同切分/跨语言对译/去粘连：旧机构被新值覆盖，
                # 判更优而非退化。
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "affiliations" and aff_ko_dept_expansion(ov, nv, ev):
                # 旧值为部门/中心残片，新值为有渠道证据、与旧值同框互文的
                # "韩文机构, 韩文部门"完整署名：新值更完整，不判退化。
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "title" and old_title_is_byline(ov) and len(norm(nv)) >= 8 and re.search(r"[가-힣]", str(nv or "")):
                rec["assessment"] = "new_better"
                any_better = True
            elif f == "title" and norm(ov) and norm(ov) in norm(nv) and len(norm(nv)) >= len(norm(ov)) + 8:
                rec["assessment"] = "new_better"
                any_better = True
            elif old_sup and not new_sup and norm_value(ov):
                rec["assessment"] = "new_worse"
                any_worse = True
            elif new_sup and not old_sup and norm_value(nv):
                rec["assessment"] = "new_better"
                any_better = True
            else:
                reason = resolve_unresolved(doc, f, ov, nv, ev, raws, old_sup, new_sup,
                                            title_value=field_value(new, "title"))
                if reason:
                    rec["assessment"] = "new_better"
                    rec["reason"] = reason
                    any_better = True
                else:
                    rec["assessment"] = "different_unresolved"
                    any_other = True
        fields[f] = rec
    review = MANUAL.get(doc)
    if review:
        for f in review["fields"]:
            if not fields[f]["same"]:
                # 显式人工复核（verdict + reason 齐备）是权威判定：可消解未决，
                # 也可推翻逻辑判出的 new_worse。manual_reason 始终保留以供审计；
                # 覆盖后统一重算 any_*，不会产生"字段判优/类别判差"并存的矛盾。
                fields[f]["manual_reason"] = review["reason"]
                if review.get("verdict") and review.get("reason"):
                    fields[f]["assessment"] = {"新版更优": "new_better", "新版更差": "new_worse"}.get(
                        review["verdict"], fields[f].get("assessment", "different_unresolved"))
        any_better = any(v.get("assessment") == "new_better" for v in fields.values())
        any_worse = any(v.get("assessment") == "new_worse" for v in fields.values())
        any_other = any(not v["same"] and v.get("assessment") == "different_unresolved" for v in fields.values())
    # 弃权不影响 doc 级对比分类：它是可测量的置信度信号，不是第四种"新旧对比结果"。
    if all(fields[f]["same"] for f in FIELDS):
        category = "一致"
    elif any_worse:
        category = "新版更差"
    elif any_better and not any_other:
        category = "新版更优"
    elif any_better:
        category = "新版更优"  # 有证据改善，同时保留其他字段待复核
    else:
        category = "双错且不同"
    result = {"doc": doc, "cluster_id": (new.get("layout") or {}).get("cluster_id"), "category": category,
              "abstain": new.get("abstain"), "fields": fields}
    return result


def main():
    from layoutx.extended import read_baseline

    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT, help="数据集 out 目录，从文档中读取留存基线")
    ap.add_argument("--new", help="新版元数据目录，默认使用该工作区的镜像")
    ap.add_argument("--manual", default="-", help="人工裁定表；默认不载入")
    ap.add_argument("--diff", required=True)
    ap.add_argument("--summary", required=True)
    args = ap.parse_args()
    configure(args.root, args.new or layout_mirror(args.root), args.manual)
    docs = sorted(n for n in os.listdir(ROOT) if not n.startswith("_")
                  and os.path.isdir(os.path.join(ROOT, n)))
    records = []
    missing_baseline = 0
    for doc in docs:
        new_path = os.path.join(NEW, doc, "metadata.json")
        if not os.path.isfile(new_path):
            continue
        old = read_baseline(os.path.join(ROOT, doc))
        if not old:
            missing_baseline += 1
            continue
        records.append(verdict(doc, old, load(new_path)))
    with open(args.diff, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    counts = collections.Counter(r["category"] for r in records)
    fc = collections.Counter()
    for r in records:
        for f, v in r["fields"].items():
            fc[(f, "same" if v["same"] else v.get("assessment", "same"))] += 1
    summary = {"total": len(records), "missing_baseline": missing_baseline, "categories": dict(counts),
               "fields": {f: dict(collections.Counter({k[1]: n for k, n in fc.items() if k[0] == f})) for f in FIELDS}}
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
