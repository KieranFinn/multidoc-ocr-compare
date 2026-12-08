# -*- coding: utf-8 -*-
"""印出栏目标签 → 「结构上不设摘要/关键词」的体例判据(唯一实现)。

为什么需要(2026-12-07 第二轮收敛)
--------------------------------
韩文期刊里有一类稿件**原文本来就不印摘要与关键词**: 书评/展览评论/专栏/时论/
基调发表/勘误, 以及会议专辑里的特别寄稿。它们首页会把栏目名直接印出来——
『인문과 예술』印成页眉 `인문예술학회 논문집 [칼럼]`, 「기록과 정보·문화 연구」
印成独立页眉行 `특별기고` + 署名后紧跟 `목 차`。

此前 qc 只对「书评」且首页印出书籍四要素的情形豁免, 其余一律报红; 而
layoutx 的 `_unmarked_korean` 又会把这类文章的**正文首段**当成摘要补出来
(13644113 实证: 摘要值 = "이 글은 관심(關心)이란 …" 正文第一句)。

本模块给出**唯一**判据, 供两处共用:
  * qc.py —— 命中则从缺项清单移除「摘要」「关键词」, 其余缺项继续报红;
  * layoutx/abstracts.py —— 命中则禁止 `_unmarked_korean` 凭正文首段伪造摘要。

判据(四条必须全部成立)
----------------------
T1 印出栏目标签: 文章自身首页(page 1 / 2)出现下列形态之一, 且只在页面顶部 35%
   区域或 Page-header 块内 —— 正文、脚注、参考文献里出现该词不算:
     (a) 方括号栏目词 `[<label>]`;
     (b) 独立成行: 剥掉方括号/markdown 标题壳/LaTeX 壳后整行恰好等于标签
         (长度 ≤ 12, 且无句末标点)。
T2 标签属于结构上不设摘要与关键词的体例白名单。
T3 特别寄稿(특별기고)必须另有「专辑/会议体例」佐证: 同页印出 목차/차 례,
   **且**全篇无摘要头与关键词头。
   —— 实证: 『인문과 예술』的 `[특별기고]` 10/10 篇都印了 국문초록+주제어,
   只看标签名会把它们误豁免; 「기록과 정보·문화 연구」的 특별기고 才是不设的。
T4 全文反证: 任一渠道、任一页都不存在摘要头(국문초록/초록/요약/Abstract)与
   关键词头(주제어/핵심어/키워드/Keywords)。原文印了头 = 真抽取缺口, 照常报红。

误报边界
--------
* 散文里出现该词(如 "서평을 쓴다"、"칼럼을 통해")不触发 —— 必须独立成行或方括号;
* 只看文章自身首页顶部区, 参考文献/脚注/后页提及不算;
* T4 保证「原文印了头却抽不出来」仍然报红, 不会把抽取缺口洗白;
* 标签白名单是体例清单, 不是刊名清单 —— 同一刊物里不同栏目待遇不同
  (『인문과 예술』[특별기고] 有摘要, [칼럼]/[시론]/[서평]/[전시리뷰] 没有)。

回滚: 删除本模块并去掉 qc.py / abstracts.py 里的两处调用即可, 不影响其它字段。
"""
import re

__all__ = ["NO_ABSTRACT_LABELS", "TOC_CONFIRMED_LABELS", "FRONT_PAGES", "TOP_RATIO",
           "unwrapped", "front_column_labels", "has_toc_block",
           "abstract_head_line", "keyword_head_line", "column_exemption"]

# 规范形(去空格 + 小写) -> 中文体例名
NO_ABSTRACT_LABELS = {
    "서평": "书评",
    "전시리뷰": "展览评论",
    "칼럼": "专栏",
    "시론": "时论",
    "기조발제": "基调发表",
    "정오표": "勘误",
    "erratum": "勘误",
    "correction": "勘误",
    "corrigendum": "勘误",
}
# 仅凭标签不足以判定, 必须另有 T3 佐证
TOC_CONFIRMED_LABELS = {"특별기고": "特稿"}

FRONT_PAGES = (0, 1)
TOP_RATIO = 0.35

_TEX_SHELL = re.compile(r"\$?\s*\\+(?:underline|textbf|mathrm|text)\s*\{\s*([^}]*)\s*\}\s*\$?")
_MD_MARK = re.compile(r"^[#*>\s]+|[*_`]+$")
_BRACKET_LABEL = re.compile(r"\[\s*([^\]\[]{1,14}?)\s*\]")
_SENT_END = re.compile(r"[.!?。！？…]")

_ABS_HEAD = re.compile(
    r"(?i)^(?:국\s*문\s*초\s*록|초\s*록|요\s*약|abstract|summary)$"
    r"|^(?:국\s*문\s*초\s*록|초\s*록|요\s*약|abstract)\s*[:：]")
_KW_HEAD = re.compile(
    r"(?i)^(?:주\s*제\s*어|핵\s*심\s*어|키\s*워\s*드|key\s*words?|keywords?)$"
    r"|^(?:주\s*제\s*어|핵\s*심\s*어|키\s*워\s*드|key\s*words?|keywords?)\s*[:：]")
_TOC_BLOCK = re.compile(r"^(?:목\s*차|차\s*례|차\s*레|목\s*록|contents?)$", re.I)


def unwrapped(line):
    """剥掉 LaTeX 壳(`$ \\underline{\\text{ABSTRACT}} $`)、markdown 标题/粗体壳与方括号。

    LaTeX 壳可嵌套(`\\underline{\\text{...}}`), 单次替换会在内层 `}` 处截断,
    所以叠到不再变化为止(最多 4 次, 防病态输入)。
    """
    s = line or ""
    for _ in range(4):
        nxt = _TEX_SHELL.sub(r"\1", s)
        if nxt == s:
            break
        s = nxt
    s = _MD_MARK.sub("", s.strip())
    return s.strip("[]〔〕【】()（）<>《》 　")


def _norm(s):
    return re.sub(r"\s+", "", s or "").lower()


def _readings(u):
    out = []
    mt = u.get("main_text")
    if mt:
        out.append(mt)
    for v in (u.get("alternates") or {}).values():
        if isinstance(v, str) and v.strip():
            out.append(v)
    return out


def front_column_labels(pages):
    """T1: pages 是首页 page dict 列表。返回 [(label, raw_line, kind, block_type)]。"""
    hits = []
    for j in pages:
        if not j:
            continue
        h = j.get("h") or 1000
        for u in j.get("unified") or []:
            top = (u.get("box") or [0, 0, 0, 0])[1] <= TOP_RATIO * h
            if not (top or u.get("type") == "Page-header"):
                continue
            for text in _readings(u):
                for line in text.splitlines():
                    s = line.strip()
                    if not s:
                        continue
                    for m in _BRACKET_LABEL.finditer(s):
                        lab = _norm(m.group(1))
                        if lab in NO_ABSTRACT_LABELS or lab in TOC_CONFIRMED_LABELS:
                            hits.append((lab, s, "bracket", u.get("type")))
                    for cand in (s.strip("[]〔〕【】()（）<>《》 　"), unwrapped(s)):
                        if not cand or len(cand) > 12 or _SENT_END.search(cand):
                            continue
                        lab = _norm(cand)
                        if lab in NO_ABSTRACT_LABELS or lab in TOC_CONFIRMED_LABELS:
                            hits.append((lab, s, "standalone", u.get("type")))
                            break
    return hits


def has_toc_block(pages):
    """T3: 首页是否印出独立的 목차/차 례 块。"""
    for j in pages:
        if not j:
            continue
        for u in j.get("unified") or []:
            for text in _readings(u):
                for line in text.splitlines():
                    if _TOC_BLOCK.match(unwrapped(line)):
                        return True
    return False


def abstract_head_line(pages):
    """T4: 任一页出现摘要头则返回该行, 否则 None。"""
    for j in pages:
        if not j:
            continue
        for u in j.get("unified") or []:
            for text in _readings(u):
                for line in text.splitlines():
                    if _ABS_HEAD.search(unwrapped(line)):
                        return line.strip()[:120]
    return None


def keyword_head_line(pages):
    for j in pages:
        if not j:
            continue
        for u in j.get("unified") or []:
            for text in _readings(u):
                for line in text.splitlines():
                    if _KW_HEAD.search(unwrapped(line)):
                        return line.strip()[:120]
    return None


def column_exemption(front_pages, all_pages):
    """判定是否结构性豁免「摘要」「关键词」。

    front_pages: 文章自身首页(page 1/2)的 page dict 列表;
    all_pages:   全篇 page dict 列表(用于 T4 反证)。
    返回 None(不豁免) 或 dict(special_type / exempt_fields / source / label)。
    """
    hits = front_column_labels(front_pages)
    if not hits:
        return None
    abs_head = abstract_head_line(all_pages)
    kw_head = keyword_head_line(all_pages)
    if abs_head or kw_head:
        return None                       # T4: 原文印了头, 属抽取缺口, 照常报红
    toc = has_toc_block(front_pages)
    for label, raw, kind, btype in hits:
        if label in NO_ABSTRACT_LABELS:
            return {"special_type": NO_ABSTRACT_LABELS[label], "label": label,
                    "exempt_fields": ["摘要", "关键词"],
                    "source": "印出栏目标签(%s/%s)" % (kind, btype), "raw": raw[:80]}
    label, raw, kind, btype = hits[0]
    if toc:                                # T3: 只有专辑/会议体例佐证齐全才认特别寄稿
        return {"special_type": TOC_CONFIRMED_LABELS[label], "label": label,
                "exempt_fields": ["摘要", "关键词"],
                "source": "印出栏目标签(%s/%s)+목차" % (kind, btype), "raw": raw[:80]}
    return None
