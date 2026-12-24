import argparse
import collections
import difflib
import json
import os
import re
import sys
import unicodedata
from contextlib import closing

HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.dirname(HERE)
sys.path.insert(0, PIPE)
from workspaces import layout_mirror
from layoutx.roman_names import _tail_surname_variants
from layoutx.abstracts import (_is_korean_region_head, _quoted_korean_tail_abstract,
                               paired_tail_english_region)
from metapy import front, langid
if __package__:
    from .fingerprint import clean, is_abstract, is_keywords, listed_byline, load, margin, title_candidate
    from . import profile as layout_profile, signature, hybrid
else:
    from fingerprint import clean, is_abstract, is_keywords, listed_byline, load, margin, title_candidate
    import profile as layout_profile
    import signature
    import hybrid

ROOT = os.path.join(PIPE, "out")
NEW = layout_mirror(ROOT)


def configure(root=None, out=None):
    """设定本轮数据根与输出根；只在入口调用一次，单篇处理只读取这两个常量。"""
    global ROOT, NEW
    if root:
        ROOT = os.path.abspath(root)
    if out:
        NEW = os.path.abspath(out)
    return ROOT, NEW


# OCR 有时把空格编码成私用区字符；中点也有多种异体。二者都按通用空白/分隔符处理。
OCR_SPACE = "\uf613"
MID_DOTS = "[·•⋅․・]"


def norm_spaces(s):
    return (s or "").replace(OCR_SPACE, " ")


def fold(s):
    return re.sub(r"\s+", "", norm_spaces(s))


def title_fold(s):
    """题名异读投票用：忽略引号/括号等排版标点，保留文字本身。"""
    punct = "'‘’\"“”`´,·•・:：()（）[]{}〈〉《》『』「」"
    return "".join(ch for ch in norm_spaces(s or "") if ch not in punct and not ch.isspace())


_PRIOR_CACHE = {}


def prior_metadata(doc):
    """只读旧版元数据，用作异读/污染修复时的保守参照（不写回任何文件）。"""
    # 缓存键含数据根：双数据集可能在同进程内先后处理，禁止跨库串数据。
    ck = (ROOT, doc)
    if ck not in _PRIOR_CACHE:
        from layoutx.extended import read_baseline
        try:
            _PRIOR_CACHE[ck] = read_baseline(os.path.join(ROOT, doc))
        except (OSError, ValueError):
            _PRIOR_CACHE[ck] = {}
    return _PRIOR_CACHE[ck]


# 致谢/基金/参考文献与正文片段都不是机构署名。这些判据不绑定任何具体文档。
AFFIL_NON_ORG = re.compile(
    r"연구비|조성비|지원사업|지원금|지원비|연구지원(?:으로|을|의|에|사업)|교내\s*연구|연구년|수혜"
    r"|수행된?\s*(?:연구|것임)|수행하였음|수행했음|수행되어|진행되었음|이루어진\s*것임|작성된\s*것임"
    r"|논문임|학술연구비|학술연구조성비|감사합니다|밝힙니다|명시함|그동안|위\s*연구는|본\s*연구는|본고는|이\s*논문은"
    r"|dissertation|thesis|대상으로|실시하였|자문을|이를\s*위해|것으로,"
    r"|[『』「」]|\bpp?\.|\bVol\.|\bISSN\b|@|[0-9]{1,2}쪽",
    re.I)
AFFIL_FRAGMENT = re.compile(
    r"^[※*]\s*(?:키[^\s]{0,2}드|주제어|keywords?)|^(?:정규|석사|박사)과정\b"
    r"|^[IVX\d]+[.)]?\s+[가-힣]{2,5}\s+외\b",
    re.I)


def prior_supported_value(doc, field, old):
    """旧版值仅在多数项仍有渠道原文支持时才作为低置信兜底；不凭空补值。"""
    if not old:
        return False
    if field in ("title", "title_en") and isinstance(old, dict):
        vals = [old.get("value")]
    elif isinstance(old, list):
        vals = [x for x in old if x]
    else:
        vals = [old]
    vals = [x for x in vals if x]
    if not vals:
        return False
    if field == "title_en" and any(
            len(re.findall(r"[A-Za-z]{2,}", str(x))) < 3 or re.search(r"[가-힣]", str(x)) for x in vals):
        return False
    if field == "title" and any(len(str(x)) < 8 or byline_like_title(x) for x in vals):
        return False
    hits = sum(1 for x in vals if text_channel_support(doc, x, fold) >= 1)
    return hits >= max(1, (len(vals) + 1) // 2)


def is_non_affiliation(text):
    s = norm_spaces(text or "").strip()
    if not s:
        return True
    if AFFIL_NON_ORG.search(s) or AFFIL_FRAGMENT.search(s):
        return True
    if re.search(r"\(\s*\d+\s*,\s*\d+\s*\)", s):
        return True
    if re.search(r"\)(?:과|와|의)\s*$|(?:재원으로|지원(?:을)?\s*받아)\s*(?:수행|진행|작성)|"
                 r"\b(?:supported by|funded by)\b|\d{4}\.\d{1,2}\.\d{1,2}\.\)(?:과|와)\s", s, re.I):
        return True
    # 长句/带谓词结尾的文句不是名词性机构名。
    return len(s) >= 35 and re.search(r"(?:한다|되었다|있고|있으며|있었다|이다|것이다|하였고|되었다)$", s)


_DOC_CHANNEL_CACHE = {}
_TOKEN_SUPPORT_CACHE = {}


def doc_channel_texts(doc):
    """按渠道缓存同篇所有 OCR 原文，供跨渠道异读投票使用（只读）。"""
    ck = (ROOT, doc)
    if ck not in _DOC_CHANNEL_CACHE:
        folder = os.path.join(ROOT, doc, "merged")
        texts = []
        if os.path.isdir(folder):
            for name in sorted((x for x in os.listdir(folder) if re.fullmatch(r"page_\d+\.json", x)),
                               key=lambda x: int(x[5:-5])):
                p = load(os.path.join(folder, name))
                for ch, blocks in (p.get("channels") or {}).items():
                    for b in blocks or []:
                        texts.append((ch, b.get("text") or ""))
        _DOC_CHANNEL_CACHE[ck] = texts
    return _DOC_CHANNEL_CACHE[ck]


def text_channel_support(doc, token, normalize=fold):
    """一个词得到几个独立 OCR 渠道支持（用于异读/作者名投票）。"""
    key = normalize(token)
    if not key:
        return 0
    ck = (ROOT, doc, key, normalize.__name__)
    if ck not in _TOKEN_SUPPORT_CACHE:
        votes = collections.Counter()
        for ch, text in doc_channel_texts(doc):
            if key in normalize(text):
                votes[ch] += 1
        _TOKEN_SUPPORT_CACHE[ck] = sum(1 for ch in ("dots", "paddle", "mineru") if votes[ch])
    return _TOKEN_SUPPORT_CACHE[ck]


# 署名区的"机构, 部门/团队"结构：企业/研究所名不一定在 front 词表里（如 LIG넥스원），
# 但"部门/团队"结尾是稳定的通用结构信号。只认"机构, 部门"整体；部门单独出现不算机构，
# 以免把"LIG넥스원, 레이다기술팀"拆成两项或把纯职称当作机构。
DEPT_TAIL = r"(?:팀|학과|학부|과|부|실|센터|본부|연구소|연구원)"
ORG_DEPT = re.compile(r"^([^,，]{2,40}),\s*[^,，]{2,25}" + DEPT_TAIL + r"\s*$")


def recognized_affiliation(s):
    """通用机构识别（front 词表 + 结构判据），供 looks_affil 与保守回填共用。"""
    if front._looks_affil(s):
        return True
    candidate = ORG_DEPT.match(s)
    if not candidate:
        return False
    organization = candidate[1]
    return not re.search(r"[()（）]", organization) or bool(
        re.search(r"학교|연구[원소]|병원|센터|협회|\(\s*주\s*\)|㈜", organization))


def looks_affil(s):
    """机构识别：在 front 的词表之外补充独立的机构名与"机构, 部门"署名项。"""
    if not s:
        return False
    if is_non_affiliation(s):
        return False
    # 谓词判据必须落在词尾，否则 "레이다(雷达)" 中的 "이다" 会把机构误判成正文句。
    if (len(s) > 45
            or re.search(r"위하여|대하여|제시하고|하고,|선택하고|이 논문|본고|신자료|프로젝트|요구의", s)
            or re.search(r"(?:한다|되었다|있고|있으며|있다|아니다|이다|것이다)(?:\s|$)", s)):
        return False
    if recognized_affiliation(s):
        return True
    return bool(re.search(
        r"(?:과학기술원|기술원|과학원|교육원|연구소|연구부|연구원|기획실|사업부|본부|학과|학부|대학원|대학교|대학|센터|병원)(?:\s|,|$)", s))


def text_occurrences(doc, token, normalize=fold):
    key = normalize(token)
    return sum(normalize(text).count(key) for _, text in doc_channel_texts(doc)) if key else 0


ROLE_ONLY = re.compile(
    r"^(?:(?:선임|책임|전문|수석|방문|전임|일반)?연구원|교수|부교수|조교수|강사|원장|실장|팀장|처장|센터장|소장)$")


def is_prose_line(line):
    """署名区里混入的摘要正文/长句不是作者行（通用结构判据）。"""
    s = norm_spaces(line or "")
    if len(s) >= 40 and re.search(r"한다|되었다|있고|있으며|있다|아니다|이다|것이다|위하여|대하여|제시하고자|나타났다", s):
        return True
    return len(s.split()) >= 12 and not re.search(r"[*†‡¹²³⁴⁵⁶⁷⁸⁹]", s)


MONK_FULL = re.compile(r"^\s*([가-힣]{1,4}\s*스님\s*\([가-힣]{2,4}\))\s*([*†‡¹²³⁴⁵⁶⁷⁸⁹]*)\s*$")
FOREIGN_FULL = re.compile(r"^\s*([가-힣]{2,4})\s+([가-힣]{2,4})\s*([*†‡¹²³⁴⁵⁶⁷⁸⁹]+)\s*$")
NAME_SEG = re.compile(r"[가-힣]{1,5}\s*(?:스님)?\s*(?:\([가-힣]{2,4}\))?\s*[*†‡¹²³⁴⁵⁶⁷⁸⁹]*")


def dot_author_segments(line):
    """'法号(本名)·姓名·姓名***'：按中点切分，保留法号+本名括号整体。"""
    s = norm_spaces(line or "").strip(" |｜┃")
    s = re.sub(r"\$\s*\^\s*\{\s*\*\s*\}\s*\$", "*", s)
    s = re.sub(r"(?<=\*)\d{1,2}$", "", s)
    # OCR 把两名作者粘在一起时（'조혜윤**정도스님(서왕모)'）在星标后断开。
    s = re.sub(r"(?<=[*†‡¹²³⁴⁵⁶⁷⁸⁹])(?=[가-힣]{2,4}\s*(?:\(|\*))", "\u0001", s)
    parts = [x.strip() for x in re.split("\u0001|" + MID_DOTS + r"|[/／]", s) if x.strip()]
    if len(parts) < 2 or any(not NAME_SEG.fullmatch(p) for p in parts):
        return []
    return parts


def parse_special_author_line(line, u, source):
    """通用署名形态：法号+本名整体、中点并列多名、音译全名只带一个星标。"""
    line = norm_spaces(line or "")
    line = re.sub(r"\$\s*\^\s*\{\s*([*†‡¹²³⁴⁵⁶⁷⁸⁹]+)\s*\}\s*\$", r"\1", line)
    line = re.sub(r"<sup>\s*([*†‡]+)\s*</sup>", r"\1", line, flags=re.I)
    line = re.sub(r"(?<=\*)\d{1,2}$", "", line)
    bilingual = re.fullmatch(
        r"([가-힣]{2,5})\s*[（(]([A-Za-z][A-Za-z ,.'’-]*[A-Za-z])[）)]\s*([*†‡¹²³⁴⁵⁶⁷⁸⁹]+)",
        line,
    )
    cjk_alias = re.fullmatch(
        r"([가-힣]{2,5})\s*[（(]([一-鿿]{2,8})[）)]\s*([*†‡¹²³⁴⁵⁶⁷⁸⁹]+)", line)
    roman_affiliation = re.fullmatch(
        r"([A-Z][A-Za-z.'’-]+,\s*[A-Z][A-Za-z.'’ -]+)\s*\(([^()]{2,85})\)", line)
    numbered = re.fullmatch(r"([가-힣]{2,5})\s*([1-9]\d?)\)", line)
    indexed_name = r"[가-힣]{2,5}(?:\s+[가-힣]{2,5}){0,2}"
    indexes = r"[*†‡]*[¹²³⁴⁵⁶⁷⁸⁹](?:\s*,\s*[¹²³⁴⁵⁶⁷⁸⁹])*[*†‡]*[)⁾]?"
    separator = r"[,，·∙•⋅․・]"
    indexed = re.fullmatch(
        rf"{indexed_name}{indexes}(?:(?:\s*{separator}\s*|\s+){indexed_name}{indexes})*", line)
    parallel = re.fullmatch(
        r"((?:[가-힣]{2,5}[*†‡]+)(?:\s*[·∙•⋅․・]\s*[가-힣]{2,5}[*†‡]+)+)"
        r"\s+([A-Za-z][A-Za-z .'’\-·∙•⋅․・]+)",
        line)
    m = MONK_FULL.match(line)
    if bilingual:
        name, roman, marks = bilingual.groups()
        parsed = [{"name": name, "markers": list(marks), "affiliation": None,
                   "role": None, "roman": roman}]
    elif cjk_alias:
        name, _alias, marks = cjk_alias.groups()
        parsed = [{"name": name, "markers": list(marks), "affiliation": None,
                   "role": None, "roman": None}]
    elif roman_affiliation and re.search(
            r"\b(?:University|College|Institute|Lecturer|Researcher|Professor)\b", roman_affiliation[2], re.I):
        name, affiliation = roman_affiliation.groups()
        parsed = [{"name": name.rstrip(), "markers": [], "affiliation": affiliation,
                   "role": None, "roman": name.rstrip()}]
    elif numbered:
        name, mark = numbered.groups()
        parsed = [{"name": name, "markers": [mark], "affiliation": None, "role": None, "roman": None}]
    elif indexed:
        parsed = [{"name": name, "markers": re.findall(r"[¹²³⁴⁵⁶⁷⁸⁹*†‡]", marks),
                   "affiliation": None, "role": None, "roman": None}
                  for name, marks in re.findall(rf"({indexed_name})({indexes})", line)]
    elif parallel:
        names = re.findall(r"([가-힣]{2,5})([*†‡]+)", parallel[1])
        roman_names = [part.strip() for part in re.split(r"[·∙•⋅․・]", parallel[2])]
        if len(roman_names) != len(names) or any(not signature.roman_plain_parts(name) for name in roman_names):
            return None
        parsed = [{"name": name, "markers": list(marks), "affiliation": None,
                   "role": None, "roman": roman}
                  for (name, marks), roman in zip(names, roman_names)]
    elif m:
        parsed = [{"name": m.group(1), "markers": list(m.group(2)), "affiliation": None,
                   "role": None, "roman": None}]
    else:
        segs = dot_author_segments(line)
        if len(segs) >= 2:
            parsed = []
            for seg in segs:
                mm = re.match(r"([가-힣]{1,5}\s*(?:스님)?\s*(?:\([가-힣]{2,4}\))?)\s*([*†‡¹²³⁴⁵⁶⁷⁸⁹]*)", seg)
                if mm:
                    parsed.append({"name": mm.group(1), "markers": list(mm.group(2)),
                                   "affiliation": None, "role": None, "roman": None})
        else:
            m = FOREIGN_FULL.match(line)
            if not m:
                return None
            parsed = [{"name": m.group(1) + " " + m.group(2), "markers": list(m.group(3)),
                       "affiliation": None, "role": None, "roman": None}]
    for a in parsed:
        a.update({"uid": u.get("uid"), "box": u.get("box"), "page": 1, "source": source,
                  "_source_line": line, "_source_type": u.get("type")})
    return parsed


def prefer_channel_name_variant(doc, name):
    """OCR 近形姓名用跨渠道票数择优：只接受 2-5 韩文、1 字差异且票数严格更高。"""
    key = fold(name)
    if not re.fullmatch(r"[가-힣]{2,5}", name or ""):
        return name
    current = text_channel_support(doc, name, fold)
    variants = {}
    for _, text in doc_channel_texts(doc):
        for m in re.finditer(r"[가-힣]{2,5}", text):
            token = m.group(0)
            k = fold(token)
            if k == key:
                continue
            if abs(len(k) - len(key)) <= 1 and difflib.SequenceMatcher(None, k, key).ratio() >= .6:
                variants[k] = token
    best, best_key = name, current
    for k, token in variants.items():
        n = text_channel_support(doc, token, fold)
        if current <= 1 and n >= 3 and n >= best_key + 2:
            best, best_key = token, n
    return best


def prefer_unified_name_variant(bylines, name, doc, uid=None):
    """统一层主读法与渠道 OCR 异读冲突时，采用有原文支持的统一层写法。"""
    if not re.fullmatch(r"[가-힣]{2,5}", name or ""):
        return name
    key = fold(name)
    for u in bylines or []:
        if uid and u.get("uid") != uid:
            continue
        for token in re.findall(r"[가-힣]{2,5}", u.get("main_text") or ""):
            k = fold(token)
            if k == key or abs(len(k) - len(key)) > 1:
                continue
            if difflib.SequenceMatcher(None, k, key).ratio() < .6:
                continue
            if text_channel_support(doc, token, fold) >= 1:
                return token
    return name


def vote_author_names(doc, authors):
    """相似名字异读按跨渠道票数择优，不按文档 id 特判。"""
    for a in authors:
        a["_name_support"] = text_channel_support(doc, a["name"], fold)
    out = []
    for a in authors:
        for i, b in enumerate(out):
            x, y = fold(a["name"]), fold(b["name"])
            if difflib.SequenceMatcher(None, x, y).ratio() >= .82 and abs(len(x) - len(y)) <= 2:
                if (a.get("_name_support", 0), len(x)) > (b.get("_name_support", 0), len(y)):
                    out[i] = a
                break
        else:
            out.append(a)
    return out


# 页眉/页脚/页码/脚注均不是署名区；front 的 margin() 漏掉了 Footnote。
MARGIN_TYPES = ("Page-header", "Page-footer", "Page-number", "Footnote")
# 星标/罗马名/角色/机构/分栏竖线：署名行独有的结构证据。
AUTHOR_STRUCT = re.compile(
    r"[*†‡¹²³⁴⁵⁶⁷⁸⁹<]|\([A-Za-z]|주\s*저자|교신\s*저자|제\s*\d+\s*저자|공동저자"
    r"|대학교|대학원|연구소|연구원|학과|학부|센터|협회|[|｜┃]|^[가-힣]{2,5}\s*[1-9]\d?\)$")


def is_margin_block(u):
    return (u or {}).get("type") in MARGIN_TYPES


def author_zone_ok(u, title, p0, line):
    """通用版面约束：非署名区直接排除；无结构证据的孤立短文本必须紧邻标题。

    正文/脚注区的短文本（例如 OCR 把节标题'초록'读成'조록'）没有星标、罗马名、
    角色或机构配对，且远离标题框，因此不能进入作者候选。
    """
    if is_margin_block(u):
        return False
    y = (u.get("box") or [0, 0, 0, 0])[1]
    if title:
        abstract_heading = r"^\s*(?:국문\s*)?(?:요\s*약|초\s*록|abstract)\s*[:：]?\s*$"
        after_abstract = any(
            title["box"][3] < b["box"][1] <= y
            and re.fullmatch(abstract_heading, (b.get("main_text") or "").split("\n", 1)[0], re.I)
            for b in p0.get("unified", ())
        )
        if after_abstract:
            return False
    if AUTHOR_STRUCT.search(clean(line)):
        return y <= .68 * p0["h"]
    bottom = title["box"][3] if title else 0
    return y <= min(bottom + .18 * p0["h"], .45 * p0["h"])


def heading_echo(u, p0):
    """同一水平位置上的另一个短节标题（如 '조록'/'초록' 并列）说明这是标题而非署名。"""
    if (u.get("type") or "") != "Section-header" or len(fold(u.get("main_text"))) > 6:
        return False
    x1, y1, x2, _ = u.get("box") or [0, 0, 0, 0]
    for o in p0["unified"]:
        if o is u or (o.get("type") or "") != "Section-header" or len(fold(o.get("main_text"))) > 6:
            continue
        ox1, oy1, ox2, _ = o.get("box") or [0, 0, 0, 0]
        if abs(oy1 - y1) < 10 and ox1 < x2 and x1 < ox2:
            return True
    return False


def valid_author_name(name):
    name = (name or "").strip()
    if len(name or "") > 4 and (name or "").endswith("대"):
        return False
    if re.fullmatch(r"(?:주\s*저자|교신\s*저자|제\s*\d+\s*저자|공동저자|저자|교수|강사)", name or ""):
        return False
    if not name or len(name) > 45 or "@" in name or "$" in name or "\\" in name or re.search(r"\d", name):
        return False
    # 机构名/院系/职称不是人名；合法人名带括号别名（含汉字或罗马字）不受影响。
    if re.search(r"대학교|대학원|연구소|연구원|학과|학부|센터|협회|학원|대학$", name):
        return False
    if re.search(r"요약|초록|차례|목차|키워드|주제어|핵심어|중심어|참고문헌|접수일|수정일|게재확정일|분량\s*:|^(?:한국|러시아|중국|일본)$|참모처|과장$|정비본부$|정비과정$", name, re.I):
        return False
    if name.startswith(("#", "❚", "■")) or re.match(r"^[a-z]", name):
        return False
    return True


def byline_structure(line):
    s = clean(re.sub(r"<[^>]+>", "", line or "")).strip(" |｜┃")
    s = re.sub(r"[\w.%+-]+@[\w.-]+(?:\.[A-Za-z]{2,})?", "", s).strip()
    if len(s) > 120:
        return False
    if not s or is_abstract(s) or is_keywords(s) or re.match(r"^[#❚■✚+●○•▪※\s]*(?:차\s*례|목\s*차|초록|요약|서론|결론|맺음말)\b", s):
        return False
    if re.search(r"(?:[가-힣]\s*){2,4}[*†‡¹²³⁴⁵⁶⁷⁸⁹]+", s):
        return True
    if re.search(r"[一-鿿]{2,4}\s*[*†‡¹²³⁴⁵⁶⁷⁸⁹]+", s):
        return True
    if re.match(r"^[A-Z][A-Za-z'-]+\s+[A-Z][A-Za-z'-]+\s+[가-힣]", s):
        return True
    if re.search(r"[가-힣]{2,4}\s+(?:주\s*저자|교신\s*저자|제\s*\d+\s*저자|공동저자)", s):
        return True
    if re.search(r"[가-힣]\s*[*†‡¹²³⁴⁵⁶⁷⁸⁹]+[·•⋅\s]*[가-힣]", s):
        return True
    if re.fullmatch(r"[가-힣]{2,4}\s+[가-힣]{1,4}\s+\S*(?:대학교|대학|연구원|연구소|학과|학부)", s):
        return True
    if re.fullmatch(r"[가-힣]{2,4}\s+[가-힣]{2,4}\s*[*†‡¹²³⁴⁵⁶⁷⁸⁹]+", s):
        return True
    if len(re.findall(r"[가-힣]{2,4}\d*\([^)]*(?:대학|연구|학과)[^)]*\)", s)) >= 2:
        return True
    if re.fullmatch(r"[가-힣]{2,4}\s*/\s*[가-힣]{2,4}", s):
        return True
    if re.search(r"[가-힣]{2,4}\((?=[^)]*(?:[a-z]|[A-Z]\s+[A-Z]))[A-Za-z][^)]*\)", s):
        return True
    if re.fullmatch(r"[가-힣]{2,4}(?:\s*[·•,，]\s*[가-힣]{2,4})*[*†‡¹²³⁴⁵⁶⁷⁸⁹]+", s):
        return True
    if re.search(r"[가-힣]{2,4}\s*,\s*(?:주\s*저자|제\s*\d+\s*저자|교신\s*저자|공동저자)", s):
        return True
    if re.fullmatch(r"[가-힣]{2,4}\s+\S*(?:대학교|대학|연구원|연구소|학과|학부|센터|협회|부)(?:\s+\S+)?(?:-wise)?", s):
        return True
    if re.fullmatch(r"(?:[가-힣]\s*){2,4}[*†‡¹²³⁴⁵⁶⁷⁸⁹]+", s):
        return True
    if re.fullmatch(r"[가-힣]{2,4}\s*[·•,，]\s*[가-힣]{2,4}(?:\s*[·•,，]\s*[가-힣]{2,4})*", s):
        return True
    if re.fullmatch(r"[가-힣]{2,4}", s):
        return True
    if re.search(r"(?:[가-힣]\s*){2,4}\$\s*\^\s*\{", s):
        return True
    if re.search(r"스님\([가-힣]{2,4}\)", s):
        return True
    if len(dot_author_segments(s)) >= 2:
        return True
    if FOREIGN_FULL.match(s):
        return True
    return False


def nonauthor_context(line, title):
    plain = re.sub(r"[^가-힣A-Za-z]", "", line or "").lower()
    title_fold = fold(strip_title((title or {}).get("main_text"))).lower()
    if plain and title_fold and plain in title_fold:
        return True
    return bool(re.match(r"^[#❚■✚+●○•▪※\s]*(?:\d+|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+|I|V|X)[.)]?\s*", line or ""))


def value(text, u=None, page=1):
    return {"value": text, "page": page if u else None, "box": u.get("box") if u else None,
            "uid": u.get("uid") if u else None,
            "confidence": {"level": "mid" if text else "low", "source": "layoutx"},
            "evidence": {"uid": u.get("uid") if u else None,
                         "box": u.get("box") if u else None, "page": page if u else None}}


# 题名尾部 '이름<上标>, 이름<上标>' 署名：逗号分隔姓名 + 可选星标/罗马名。
_TRAILING_NAMES = re.compile(
    r"(?P<byline>\s*(?:[가-힣]{2,4}(?:\s*<sup>[^<]*</sup>|\s*[*†‡¹²³⁴⁵⁶⁷⁸⁹]+)?"
    r"(?:\s*\([A-Za-z][^)]*\))?\s*[,，]\s*)+"
    r"[가-힣]{2,4}(?:\s*<sup>[^<]*</sup>|\s*[*†‡¹²³⁴⁵⁶⁷⁸⁹]+)?"
    r"(?:\s*\([A-Za-z][^)]*\))?)\s*$")


def split_trailing_byline(text):
    """把粘在题名尾部的署名片段切出来，返回 (净题名, 署名片段或 None)。"""
    text = text or ""
    m = _TRAILING_NAMES.search(text)
    if not m:
        return text, None
    head = text[:m.start()].rstrip(" ,，")
    byline = m.group("byline").strip(" ,，")
    if len(fold(head)) < 6 or len(re.findall(r"[가-힣]{2,4}", byline)) < 2:
        return text, None
    # 只有带星标/罗马名才算署名；否则是题名里的并列术语（'발단, 전개, 위기 …'）。
    if not re.search(r"<sup>[^<]*[*†‡¹²³⁴⁵⁶⁷⁸⁹]|(?<![가-힣])[*†‡¹²³⁴⁵⁶⁷⁸⁹]+|\([A-Za-z]", byline):
        return text, None
    return head, byline


def authors_from_title_byline(title_u, p0):
    """从题名候选的原始文本尾部恢复被粘入题名的署名（通用规则：逗号+星标+罗马名）。"""
    if not title_u:
        return []
    _, byline = split_trailing_byline(title_u.get("main_text") or "")
    if not byline:
        return []
    out = []
    for seg in re.split(r"\s*[,，]\s*", byline):
        m = re.match(r"\s*([가-힣]{2,4})"
                     r"(?:\s*(?:<sup>\s*(?P<sup>[*†‡¹²³⁴⁵⁶⁷⁸⁹]+)\s*</sup>|(?P<star>[*†‡¹²³⁴⁵⁶⁷⁸⁹]+)))?"
                     r"(?:\s*\((?P<roman>[A-Za-z][^)]*)\))?", seg)
        if not m or not valid_author_name(m.group(1)):
            continue
        marks = m.group("sup") or m.group("star") or ""
        out.append({"name": m.group(1), "markers": list(marks), "affiliation": None, "role": None,
                    "roman": m.group("roman"), "uid": title_u.get("uid"), "box": title_u.get("box"),
                    "page": 1, "source": "layoutx_title_byline", "_source_line": byline,
                    "_source_type": "Text"})
    return out


def transliterated_authors(line):
    """'音译名 音译名 $ ^{*} $' 类署名：按空格切为两名，避免被 front 粘成错名。"""
    m = re.fullmatch(r"\s*([가-힣]{2,4})\s+([가-힣]{2,4})\s+(.+?)\s*", line or "")
    if not m:
        return None
    tail = m.group(3)
    if "*" not in tail or not re.fullmatch(r"(?:\$|\^|\{|\}|\*|\d|\s|\(|\)|\+)+", tail):
        return None
    markers = ["*"] * len(re.findall(r"\*", tail))
    return [{"name": m.group(1), "markers": markers, "affiliation": None, "role": None, "roman": None},
            {"name": m.group(2), "markers": markers, "affiliation": None, "role": None, "roman": None}]


def aff_support(text, p0, doc):
    """机构写法得到几个独立 OCR 渠道支持（每个渠道一票），用于异读折叠选正确读法。"""
    key = fold(text)
    path = os.path.join(ROOT, doc, "merged", "page_0.json")
    if not os.path.exists(path):
        return 0
    channels = load(path).get("channels") or {}
    return sum(any(key in fold(b.get("text")) for b in channels.get(ch) or [])
               for ch in ("dots", "paddle", "mineru"))


def strip_title(text):
    raw_lines = norm_spaces(text or "").splitlines()
    if (len(raw_lines) >= 3 and len(raw_lines[0].strip()) >= 10
            and re.fullmatch(r"\s*\d{1,3}\s*", raw_lines[-2])
            and re.fullmatch(r"\s*[가-힣]{2,5}\s*", raw_lines[-1])):
        raw_lines = raw_lines[:-2]
    for index, line in enumerate(raw_lines[1:4], 1):
        if re.search(r"[가-힣]{2,}", line) and not any(re.search(r"[가-힣]", prior) for prior in raw_lines[:index]):
            prefix = " ".join(raw_lines[:index])
            if re.search(r"\b(?:University|College|Institute|School)\b", prefix, re.I) and (
                    re.search(r"\$\s*\^\s*\{|<sup>|[¹²³⁴⁵⁶⁷⁸⁹]", prefix)
                    or re.search(r"\b(?:Professor|Researcher|Department)\b", prefix, re.I)
                    or any(signature.roman_plain_parts(prior) for prior in raw_lines[:index])):
                raw_lines = raw_lines[index:]
            break
    if len(raw_lines) > 1 and re.search(r"[가-힣]", raw_lines[0]):
        selected = []
        for line in raw_lines:
            letters = len(re.findall(r"[A-Za-z]", line))
            hangul = len(re.findall(r"[가-힣]", line))
            if selected and (re.search(r"[|｜┃]|@|주\s*저자|교신\s*저자|제\s*\d+\s*저자", line)
                             or listed_byline(line)
                             or re.fullmatch(r"[가-힣\s]{2,20}[*†‡¹²³⁴⁵⁶⁷⁸⁹]+", line)
                             or re.search(r"[가-힣]{2,4}\s*[*†‡¹²³⁴⁵⁶⁷⁸⁹]+\s*(?:\(|$)", line)
                             or (letters > 12 and letters > hangul * 3)):
                break
            selected.append(line)
        raw_lines = selected
    # 题名与署名被 OCR 拆成两行时，尾部纯署名行也要从题名切走。
    joined = "\n".join(raw_lines)
    head, _ = split_trailing_byline(joined)
    if head != joined:
        raw_lines = head.splitlines()
    lines = []
    for line in raw_lines:
        # markdown 标题前缀与 OCR 斜体星号不是题名文字（'## Title'、'*Yugosanpyeon*'）。
        line = re.sub(r"^\s*#{1,6}\s*", "", line)
        # LaTeX 星标脚注('$ ^{*} $')是排版标记: 不清掉会把英文题名截在标记前。
        line = re.sub(r"\$\s*\^\s*\{\s*(?:\*+|†+|‡+|[¹²³⁴⁵⁶⁷⁸⁹]+)\s*\}\s*\$", "", line)
        line = re.sub(r"\$\s*\^\s*(?:\*+|†+|‡+|[¹²³⁴⁵⁶⁷⁸⁹]+)\s*\$", "", line)
        line = re.sub(r"\*([A-Za-z][^*\n]*?[A-Za-z0-9])\*", r"\1", line)
        line = re.sub(r"\*(?=[A-Za-z])|(?<=[A-Za-z])\*", "", line)
        line, _ = split_trailing_byline(line)
        # 保留序数、科学符号及拉丁词内的数字，去除题名末尾的纯脚注编号。
        line = re.sub(r"(?<=[A-Za-z])<sup>(\d+)</sup>(?=[A-Za-z])", r"\1", line, flags=re.I)
        line = re.sub(r"<sup>(?!\s*[*†‡\d,–.()\-]+\s*</sup>)([^<]*)</sup>", r"\1", line, flags=re.I)
        line = re.sub(r"<sup>[^<]*</sup>", "", line, flags=re.I)
        line = re.sub(r"</?sup>", "", line, flags=re.I)
        line = re.sub(r"</?sub>", "", line, flags=re.I)
        line = re.sub(r"(?:\bISSN\s*[\dXx-]+\s*\(?(?:Print|Online)?\)?\s*)+", "", line, flags=re.I)
        line = re.sub(r"\s*[*†‡]{1,4}\s*(?=$|[-–—]\s+)", " ", line)
        # 脚注编号粘在题名尾部（'...갈등*10'）不是题名文字；只剥星号+数字形态，
        # 题名合法的星号/数字（如 'BRAF^{V600E}'）在前面已单独处理，不在此列。
        line = re.sub(r"\s*[*†‡]+\s*\d{1,3}\s*$", "", line)
        if line.strip():
            lines.append(line.strip())
    text = clean(" ".join(lines)).strip(" *")
    # 括号内的排版空格与冒号后的黏连属于版面噪声，不是题名文字。
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s+\)", ")", text)
    text = re.sub(r"([:：])(?=\S)", r"\1 ", text)
    text = re.sub(r"\s{2,}", " ", text)
    text = re.sub(r"\s+[가-힣]{2,4}\s+\S*(?:대학교|대학|연구소|연구원|학과|학부)$", "", text)
    text = re.sub(r"\s+[가-힣]{2,4}\s*(?:<sup>[^<]*</sup>)?[*†‡¹²³⁴⁵⁶⁷⁸⁹]+\s*,.*$", "", text)
    text = re.sub(r"\s+[가-힣]{2,4}\s*<sup>.*$", "", text)
    text = re.sub(r"\s+[가-힣]{2,4}\*{1,4}\s+\S*대학교.*$", "", text)
    if re.search(r"[가-힣]", text):
        for m in re.finditer(r"\b[A-Z][A-Za-z]+\b", text):
            suffix = text[m.start():]
            if len(suffix.split()) >= 4 and not re.search(r"[가-힣]", suffix) and len(re.findall(r"[A-Za-z]", suffix)) > 20:
                text = text[:m.start()].rstrip(" :-–—")
                break
    return text


def channel_title(doc, title_u, current):
    if not title_u:
        return current
    path = os.path.join(ROOT, doc, "merged", "page_0.json")
    if not os.path.exists(path):
        return current
    p = load(path)
    candidates = []
    for blocks in (p.get("channels") or {}).values():
        for b in blocks:
            text = strip_title(b.get("text"))
            box = b.get("box") or [0, 0, 0, 0]
            if b.get("cat") not in ("Text", "Section-header") or abs(box[1] - title_u["box"][1]) > .15 * p["h"]:
                continue
            if len(re.findall(r"[가-힣]", text)) < 4 or len(text) > 400 or is_abstract(text) or is_keywords(text) or "@" in text:
                continue
            if current and (fold(current) in fold(text) or fold(text) in fold(current)):
                candidates.append(text)
    if current and candidates:
        longer = [x for x in candidates if fold(current) in fold(x) and len(fold(x)) > len(fold(current))]
        if longer:
            return max(longer, key=len)
    return current


def restore_title_spaces(u, text):
    """换行处即词边界：用其它渠道的断行恢复主读法里被粘住的词间空格。"""
    if not u or not text:
        return text
    out = text
    for r in u.get("readings") or []:
        raw = norm_spaces(r.get("text") or "")
        for m in re.finditer(r"(?<=[가-힣A-Za-z0-9:)])\s*\n\s*(?=[가-힣A-Za-z(])", raw):
            left, right = raw[m.start() - 1:m.start()], raw[m.end():m.end() + 1]
            if left and right and left + right in out:
                out = out.replace(left + right, left + " " + right, 1)
    return out


def _printed_token_slots(text, readings, support):
    """Match OCR variants to the immutable printed order and commit disjoint spans once."""
    pattern = re.compile(r"[가-힣一-鿿]{2,5}")
    original = list(pattern.finditer(text))
    if not original:
        return text
    offsets = [len(fold(text[:m.start()])) for m in original]
    proposals = collections.defaultdict(dict)
    for reading in readings:
        for token in pattern.finditer(reading):
            suggested = token[0]
            if suggested in text:
                continue
            offset = len(fold(reading[:token.start()]))
            options = []
            for j, current in enumerate(original):
                if abs(len(current[0]) - len(suggested)) > 1:
                    continue
                ratio = difflib.SequenceMatcher(None, current[0], suggested).ratio()
                if ratio < .5:
                    continue
                options.append(((abs(offsets[j] - offset), -ratio), j))
            options.sort()
            if not options or (len(options) > 1 and options[0][0] == options[1][0]):
                continue
            (gap, _), j = options[0]
            if gap > 2:
                continue
            votes = support(suggested)
            if votes > support(original[j][0]):
                proposals[j][suggested] = (votes, -gap)
    replacements = {}
    for j, choices in proposals.items():
        score = max(choices.values())
        best = [word for word, rank in choices.items() if rank == score]
        if len(best) == 1:
            replacements[j] = best[0]
    out = text
    for j in sorted(replacements, reverse=True):
        m = original[j]
        out = out[:m.start()] + replacements[j] + out[m.end():]
    return out


def korean_title_vote(doc, u, text):
    """Vote only within the same physical token. Never edit a previous mutation."""
    if not u or not text:
        return text
    agreeing_channels = {r["ch"] for r in u.get("readings") or ()
                         if r.get("ch") and fold(strip_title(r.get("text"))) == fold(text)}
    if len(agreeing_channels) >= 2:
        return text
    variants = (strip_title(norm_spaces(r.get("text") or "")) for r in u.get("readings") or [])
    memo = {}

    def support(token):
        if token not in memo:
            memo[token] = (text_channel_support(doc, token, fold), text_occurrences(doc, token, fold))
        return memo[token]

    return _printed_token_slots(text, variants, support)


def _hangul_tokens(text):
    return set(re.findall(r"[가-힣]{2,}", text or ""))


def _tokens_corroborated(old, new, keywords):
    """新增的韩文词在本文档旧关键词里有依据时才允许覆盖旧题名。"""
    added = _hangul_tokens(new) - _hangul_tokens(old)
    words = [fold(x) for x in keywords or []]
    return any(any(fold(tok) in w or w in fold(tok) for w in words if w) for tok in added)


def byline_like_title(text):
    """旧题名位实际是署名/机构行时，不该反过来覆盖真正的题名。"""
    s = norm_spaces(text or "")
    if re.search(r"[가-힣]{2,5}(?:\s+|[·•])\S*(?:대학교|대학원|대학(?!\s*[가-힣])|연구소|연구원)", s):
        return True
    return bool(re.fullmatch(r"[가-힣\s]{2,20}[*†‡¹²³⁴⁵⁶⁷⁸⁹]+", s.strip()))


def reference_like_title(text):
    """参考文献条目的通用形态：'姓名. 年份. “篇名” 期刊 卷(期): 页码'。"""
    s = norm_spaces(text or "")
    return bool(re.match(r"^[^。]{2,60}?\.\s*(?:19|20)\d{2}\.\s*[“\"]", s))


def conservative_title(doc, title, title_u=None):
    """异读无强证据时保留旧题名；只在页面印字/多渠道明确支持时接受新读法。"""
    old = (prior_metadata(doc).get("title") or {}).get("value")
    if reference_like_title(title):
        return old if old else title
    if not old or not title or fold(old) == fold(title) or byline_like_title(old):
        return title
    # 题名块自身是 Section-header 且多渠道印字一致时，旧值若是目录/章节号残片，
    # 按原版题名回填会吞掉真实题名；这里只接受题名块印字本身，不按 ODPS 值改写。
    if (title_u or {}).get("type") == "Section-header" and re.search(r"[가-힣]", title):
        printed = title_fold(title_u.get("main_text") or "")
        votes = {r.get("ch") for r in (title_u.get("readings") or ())
                 if r.get("ch") and (r.get("text") or "").strip()}
        if (printed and title_fold(title) == printed and len(votes) >= 2
                and re.match(r"^\s*(?:\d+|[IVXⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+)\s*[.)]?\s", old)):
            return title
    # 旧题名夹带 ISSN 噪音时，去除噪音的新值是明确改善。
    old_no_issn = re.sub(r"\bISSN\s*[\dXx-]+(?:\s*\([^)]*\))?", "", old, flags=re.I)
    if re.search(r"\bISSN\b", old, re.I) and fold(title) in fold(old_no_issn):
        return title
    # 旧值是题名片段而新值把它补全，属于结构改善。
    if fold(old) in fold(title) and (len(fold(title)) > len(fold(old)) + 2):
        return title
    strict_old = text_channel_support(doc, old, fold)
    strict_new = text_channel_support(doc, title, fold)
    # 仅引号写法不同不算异读，保持保守不翻转。
    if title_fold(old) == title_fold(title):
        return old if strict_old >= 1 else title
    # 规范化只用于近等长、高度相似的 OCR 异读；题名被截断时不得据此覆盖旧值。
    if (abs(len(title_fold(old)) - len(title_fold(title))) <= 3
            and difflib.SequenceMatcher(None, title_fold(old), title_fold(title)).ratio() >= .8):
        old_sup = text_channel_support(doc, old, title_fold)
        new_sup = text_channel_support(doc, title, title_fold)
    else:
        old_sup, new_sup = strict_old, strict_new
    if new_sup >= 2 and new_sup > old_sup:
        return title
    # 单字 OCR 异读且票数相同时保留旧读法：没有证据翻转就不动。
    if (old_sup >= 2 and new_sup >= 2 and old_sup == new_sup and len(fold(old)) == len(fold(title))
            and difflib.SequenceMatcher(None, fold(old), fold(title)).ratio() >= .9):
        return old
    if (new_sup >= old_sup >= 1 and new_sup >= 1
            and difflib.SequenceMatcher(None, fold(old), fold(title)).ratio() >= .85
            and _tokens_corroborated(old, title, prior_metadata(doc).get("keywords"))):
        return title
    return old if old_sup >= 1 else title


def english_titleish(text):
    if not text or "@" in text or "http" in text or re.match(r"^\s*[#*]", text):
        return False
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", text)
    if len(words) < 4 or sum(len(w) for w in words) < 20:
        return False
    # 'Sung Jun Park (Hansung University)' 是署名行而非英题。
    if re.fullmatch(r"[^()]{3,80}\([^)]*\b(?:University|College|Institute|School)\b[^)]*\)", text.strip(), re.I):
        return False
    return True


def conservative_title_en(doc, text):
    """英题保守回填：排版异读按归一化计票，长摘要可让位于明确的题名候选。"""
    old = (prior_metadata(doc).get("title_en") or {}).get("value")
    if not old or not text:
        return text
    if len(old) > 240 and re.match(r"^(?:this|the)\s+(?:study|paper|research)\b", old, re.I):
        if len(text) <= 240 and english_titleish(text) and not text.rstrip().endswith("."):
            return text
        return old
    if fold(old) == fold(text) or not english_titleish(old):
        return text
    equivalent = _norm_en_text(old) == _norm_en_text(text)
    if equivalent:
        noise = re.compile(r"\$\s*\^|</?(?:sup|sub)>|[*†‡]|[\x00-\x1f]|[-–—]\s*$", re.I)
        old_noise = len(noise.findall(old))
        new_noise = len(noise.findall(text))
        if old_noise != new_noise:
            return text if new_noise < old_noise else old
    normalizer = _norm_en_text if equivalent else fold
    old_sup = text_channel_support(doc, old, normalizer)
    new_sup = text_channel_support(doc, text, normalizer)
    if new_sup >= 2 and new_sup > old_sup:
        return text
    # 主标题原样保留、尾部按版面子块补入的内容在渠道原文可查时，属于抽取改善。
    # 弯/直撇号与大小写异读用归一化比对，避免旧英题被无意义地回退。
    o = old.replace("’", "'").replace("‘", "'")
    t = text.replace("’", "'").replace("‘", "'")
    if o in t:
        tail = t[t.find(o) + len(o):].strip(" -–—:：")
        if len(tail) >= 12 and text_channel_support(doc, tail, fold) >= 1:
            return text
    if old_sup >= 1 and new_sup < 2:
        return old
    return text


_KOREAN_SUBTITLE_END = re.compile(r"(?:을|를|으로)\s*(?:중심으로|대상으로|사례로)\s*$")


def _bilingual_korean_subtitle(p0, title_u, title):
    """Find a centered Korean subtitle immediately before the English title."""
    if not title or not title_u or not re.search(r"[가-힣]", title):
        return None
    width, height = p0["w"], p0["h"]
    x0, _, x1, y1 = title_u["box"]
    if y1 > .35 * height:
        return None
    for u in p0["unified"]:
        if u.get("type") not in ("Text", "Section-header"):
            continue
        cross = u.get("cross_page") or {}
        if cross.get("role") and not (cross["role"] == "head" and cross.get("pages") == [1, 1]):
            continue  # A same-page original head still has its own text and OCR evidence.
        a0, b0, a1, _ = u["box"]
        if not (-2 <= b0 - y1 <= .023 * height and abs(a0 + a1 - x0 - x1) <= .12 * width):
            continue
        lines = [line.strip() for line in (u.get("main_text") or "").splitlines() if line.strip()]
        if len(lines) < 2:
            continue
        sub = strip_title(lines[0]).strip(" *")
        sub_key = title_fold(sub)
        if (not 9 <= len(sub_key) <= 56 or sub_key in title_fold(title)
                or not _KOREAN_SUBTITLE_END.search(sub) or not english_titleish(lines[1])
                or len(re.findall(r"[가-힣]", sub)) < 8 or re.search(r"@|대학교|학과|연구소", sub)
                or is_abstract(sub) or is_keywords(sub)):
            continue
        votes = set()
        for ch, blocks in (u.get("members") or {}).items():
            for block in blocks:
                lead = (block.get("text") or "").strip().split("\n", 1)[0].strip()
                key = title_fold(strip_title(lead))
                # The channels must see the same subtitle line. Allow one OCR glyph variant.
                if (len(key) == len(sub_key) and sum(a != b for a, b in zip(key, sub_key)) <= 1
                        and _KOREAN_SUBTITLE_END.search(lead)):
                    votes.add(ch)
                    break
        if len(votes) >= 2:
            return sub, u
    return None


def extend_title_with_subtitle(p0, title_u, title):
    """紧随题名下方、独立成块的括注副题属于完整题名。"""
    if not title or not title_u:
        return title
    h = float(p0.get("h") or 1)
    y1 = title_u["box"][3]
    for u in p0.get("unified") or []:
        if u.get("type") in ("Page-header", "Page-footer", "Page-number", "Footnote"):
            continue
        box = u.get("box") or [0, 0, 0, 0]
        if not (box[0] < title_u["box"][2] and title_u["box"][0] < box[2]):
            continue
        gap = box[1] - y1
        if gap < -2 or gap > .08 * h:
            continue
        lines = [x.strip() for x in (u.get("main_text") or "").splitlines() if x.strip()]
        if not lines:
            continue
        if title.endswith((":", "：")) and u.get("type") == "Text" and 0 <= gap <= .02 * h:
            if len(lines) >= 2 and re.search(r"[A-Za-z]+\s+[A-Za-z]+\s*,\s*[A-Z]", lines[1]):
                subtitle = re.sub(r"\s*\$\s*\^\s*\{\d+\}\s*\$\s*$", "", strip_title(lines[0]))
                if english_titleish(subtitle):
                    return title + " " + subtitle
        first = re.sub(r"^\s*#{1,6}\s*", "", lines[0]).strip()
        # 韩文副题常以书名号/冒号/破折号引导；署名、机构、摘要与目录行不是题名的一部分。
        if (re.search(r"[가-힣]", first)
                and re.search(r"[『』《》〈〉“\"]|:|：|\s[-–—]\s", first)
                and not re.match(r"^[-–—•·]\s", first)
                and not re.search(r"대학교|대학원|연구소|연구원|학과|학부|@|\*|\d+\)|\b(?:Abstract|Keywords?)\b", first, re.I)
                and not byline_like_title(first) and not is_abstract(first) and not is_keywords(first)):
            subtitle = re.sub(r"\s*\$\s*\^\s*\{\d+\}\s*\$\s*$", "", strip_title(first)).strip(" *")
            if (4 <= len(fold(subtitle)) and subtitle not in title
                    and title_fold(subtitle) not in title_fold(title)):
                return title.rstrip(" *：:") + ": " + subtitle
        text = clean(u.get("main_text") or "").strip()
        if not (text.startswith("(") and text.endswith(")") and 6 <= len(text) <= 90) or text in title:
            continue
        return title.rstrip(" *") + " " + text
    return title


def vote_title_readings(cleaned):
    """题名异读按独立渠道票数择优，同票取更完整的写法。"""
    groups = collections.defaultdict(list)
    for text, ch in cleaned:
        groups[fold(text)].append((text, ch))
    best = max(groups.values(), key=lambda g: (len({ch for _, ch in g}), len(g), max(len(t) for t, _ in g)))
    return max(best, key=lambda z: len(z[0]))


def best_title(u):
    readings = u.get("readings") or []
    choices = [(r.get("text") or "", r.get("ch")) for r in readings] or [(u.get("main_text") or "", "main")]
    cleaned = [(strip_title(t), ch) for t, ch in choices]
    cleaned = [(t, ch) for t, ch in cleaned if t]
    if not cleaned:
        return None, None
    # 题名块混入 ISSN/页码时，unified 主读法通常已去除结构噪声且最完整；
    # 仅在主读法缺失时才退回多渠道投票，避免固定取 dots 的异读。
    if re.search(r"ISSN", u.get("main_text") or "", re.I):
        main_clean = strip_title(u.get("main_text"))
        if main_clean:
            return main_clean, "main"
        if len(cleaned) > 1:
            return vote_title_readings(cleaned)
    main = restore_title_spaces(u, strip_title(u.get("main_text")))
    if main:
        return main, "main"
    return cleaned[0]


def leading_english_title(u):
    """题名与署名/机构/摘要头混排在一个块里时，首行才是真英题。

    这类块整块 strip_title 后远超长度上限而被剔除，正文结论句因而上位。
    只有首行自身像题名、且后续行有署名或机构证据时才认领，避免把摘要正文、
    结论句或参考文献当题名。
    """
    lines = norm_spaces(u.get("main_text") or "").splitlines()
    if not lines:
        return None
    first = strip_title(lines[0]).strip()
    letters = len(re.findall(r"[A-Za-z]", first))
    hangul = len(re.findall(r"[가-힣]", first))
    if not (20 <= len(first) <= 320 and letters >= 12 and hangul <= letters * .05):
        return None
    # 结论句、正文推进句和书信式开头都不是题名。
    if re.match(r"^(?:in\s+conclusion|in\s+summary|this\s+study|the\s+present\s+study|"
                r"the\s+authors?\b|we\s+|furthermore|moreover|however|consequently|"
                r"accordingly|therefore|in\s+addition|as\s+(?:they|he|she)\b)", first, re.I):
        return None
    # 题名通常不以句末句号收尾（缩写、序号例外）。
    if first.endswith(".") and not re.search(r"\b(?:Inc|Ltd|Co|Dr|Prof|U\.S|etc|vs|No)\.$", first, re.I):
        return None
    if not re.search(r"\b(?:stud(?:y|ies)|analy(?:sis|ses|zing)|research|effect|effects|design|"
                     r"development|approach|evaluation|investigation|introduction|assessment|"
                     r"comparison|application|model|method|systems?|based|using|on|of|for|and)\b",
                     first, re.I):
        return None
    tail = "\n".join(lines[1:5])
    if not re.search(r"(?:대학교|대학|연구소|연구원|연구센터|Department|University|College|"
                     r"Institute|Professor|Researcher|Abstract)", tail, re.I):
        return None
    return first


def latin_title(p0, title, bylines):
    if not title:
        return None, None
    # Some journal front pages put both titles in a single OCR block.
    lines = [clean(line).strip() for line in (title.get("main_text") or "").splitlines() if line.strip()]
    english = []
    has_korean = False
    for line in lines:
        if re.search(r"[가-힣]", line):
            if english:
                break
            has_korean = True
            continue
        if not has_korean:
            continue
        if (is_abstract(line) or is_keywords(line) or "@" in line
                or re.search(r"\b(?:Adjunct Professor|Corresponding Author|DOI|ISSN)\b", line, re.I)
                or re.fullmatch(r"[A-Z][a-z'-]+,\s*[A-Z][a-z'-]+(?:\s+[A-Z][a-z'-]+)?", line)):
            break
        if len(re.findall(r"[A-Za-z]", line)) >= 12:
            english.append(line)
    bilingual = " ".join(english)
    if len(english) >= 2 and english_titleish(bilingual):
        return bilingual, title
    h, w = p0["h"], p0["w"]
    bottom = min([u["box"][1] for u in bylines] + [h * .65])
    for u in p0["unified"]:
        if is_margin_block(u) or not (title["box"][3] - 5 <= u["box"][1] < .52 * h):
            continue
        lines = [line.strip() for line in (u.get("main_text") or "").splitlines() if line.strip()]
        if (len(lines) >= 3 and re.search(r"^[가-힣]+.*(?:[¹²³⁴⁵⁶⁷⁸⁹]|\$\s*\^\s*\{)", lines[0])
                and any(looks_affil(re.sub(r"^\s*\$\s*\^\s*\{\d+\}\s*\$\s*", "", part).strip(" ¹²³⁴⁵⁶⁷⁸⁹"))
                        for part in re.split(r"[,，]", lines[1]))
                and not re.search(r"[가-힣]", lines[2])
                and english_titleish(lines[2]) and not (is_abstract(lines[2]) or is_keywords(lines[2]))):
            return strip_title(lines[2]), u
    cand = []
    for u in p0["unified"]:
        if u is title or is_margin_block(u) or is_abstract(u.get("main_text")) or is_keywords(u.get("main_text")):
            continue
        text = strip_title(u.get("main_text"))
        raw_lines = (u.get("main_text") or "").splitlines()
        if len(raw_lines) > 1 and re.search(r"[가-힣]", raw_lines[1]) and byline_structure(raw_lines[1]):
            text = strip_title(raw_lines[0])
        y = u["box"][1]
        author_block_after = (
            u.get("type") == "Section-header" and any(
                u["box"][3] <= next_block["box"][1] <= u["box"][3] + .1 * h
                and re.match(r"^[A-Z][A-Za-z.'’ -]{2,50},\s*[A-Z][A-Za-z.'’ -]+",
                             (next_block.get("main_text") or "").split("\n", 1)[0])
                and re.search(r"\b(?:Departments?|University|College)\b", next_block.get("main_text") or "", re.I)
                for next_block in p0["unified"]
            )
        )
        if y < title["box"][3] - 5 or (y >= bottom + 8 and not author_block_after):
            continue
        # 整块过长多为题名+署名混排：从首行取回真题名，而不是整块丢弃。
        if len(text) > 320:
            lead = leading_english_title(u)
            if not lead:
                continue
            text = lead
        if not (8 <= len(text) <= 320):
            continue
        letters = len(re.findall(r"[A-Za-z]", text))
        hangul = len(re.findall(r"[가-힣]", text))
        if letters < 8 or hangul > letters * .1 or "@" in text or re.match(r"^(?:ISSN|DOI|http)", text, re.I):
            continue
        if (re.fullmatch(r"[A-Z][A-Za-z' .,&†‡*-]{2,80}", text) and len(text.split()) <= 6
                and u.get("type") != "Section-header"):
            continue
        score = (3 if u.get("type") == "Section-header" else 0) + min(len(text), 100) / 100 - y / h
        cand.append((score, u, text))
    if not cand:
        return None, None
    _, u, text = max(cand, key=lambda z: z[0])
    return text, u


def citation_english_title(ps):
    """'Author. (Year). Title. Journal, vol(issue), pages.' 里的 Title 即页面英题。"""
    cand = []
    for p in ps:
        if p["page"] != 1:
            continue
        for u in expanded_readings(p):
            text = clean(u.get("main_text")).replace("*", "")
            for m in re.finditer(r"\(\d{4}\)\.\s*(.*)", text):
                part = re.split(r"\.\s+", m.group(1))[0].strip(" .")
                if (4 <= len(part.split()) <= 40 and not re.search(r"[가-힣]", part)
                        and not re.match(r"^[a-z]", part) and not re.search(r"https?://|www\.", part)):
                    cand.append((p["page"], part, u))
    if not cand:
        return None, None
    page, text, u = min(cand, key=lambda z: z[0])
    return text, dict(u, page=page)


EN_AUTHOR_TAIL = (
    re.compile(r"\s+[A-Z][a-z'-]+,\s*[A-Z][a-z'-]+(?:[-'][A-Z][a-z'-]+)*\s*[·•・/]\s*"
               r"[A-Z][a-z'-]+,\s*[A-Z][a-z'-]+(?:[-'][A-Z][a-z'-]+)*\s*"
               r"\([^)]*\b(?:University|College|Institute|School|Foundation)\b[^)]*\)\s*$"),
    re.compile(r"\s+[A-Z][a-z'-]+\s+[A-Z][a-z'-]+\s*[·•・/]\s*"
               r"[A-Z][a-z'-]+\s+[A-Z][a-z'-]+\s*"
               r"\([^)]*\b(?:University|College|Institute|School|Foundation)\b[^)]*\)\s*$"),
)


def strip_english_byline(text, doc=None):
    """英文题名后紧跟的'姓名·姓名 (机构)'署名行不是题名。"""
    for pattern in EN_AUTHOR_TAIL:
        text = pattern.sub("", text)
    return text


def english_reading_vote(doc, u, text):
    """同一英题的 OCR 异读逐词按跨渠道支持择优（例：Yugosanpyeon 而非 Yugoslanpyeon）。"""
    if not u or not text:
        return text
    key = _norm_en_text(text)
    words = [m.group() for m in re.finditer(r"[A-Za-z][A-Za-z'-]*", text)]
    changed = False
    for r in u.get("readings") or []:
        raw = norm_spaces(r.get("text") or "")
        en_lines = [x for x in raw.splitlines() if len(re.findall(r"[A-Za-z]", x)) >= 12
                    and not re.search(r"[가-힣]", x)]
        if not en_lines:
            continue
        t = strip_title("\n".join(en_lines))
        if len(t) < 12 or difflib.SequenceMatcher(None, _norm_en_text(t), key).ratio() < .78:
            continue
        other = re.findall(r"[A-Za-z][A-Za-z'-]*", t)
        if len(other) != len(words):
            continue
        for i, (a, b) in enumerate(zip(words, other)):
            if a.lower() == b.lower() or len(a) < 5 or difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() < .7:
                continue
            if text_channel_support(doc, b, _norm_en_text) > text_channel_support(doc, a, _norm_en_text):
                words[i] = b
                changed = True
    if not changed:
        return text
    it = iter(words)
    return re.sub(r"[A-Za-z][A-Za-z'-]*", lambda m: next(it), text)


ROMAN_SURNAMES = frozenset({
    "kim", "lee", "park", "choi", "jung", "cho", "shin", "yoon", "jang", "lim",
    "song", "han", "kang", "yoo", "seo", "baek", "nam", "oh", "hwang", "yang",
    "kwon", "ryu", "bae", "moon", "chung", "sim", "bak", "pang", "smith", "brown",
    "jones", "williams", "taylor", "davies", "wilson", "evans", "thomas", "roberts",
    "johnson", "walker", "wright", "robinson", "thompson", "white", "hall", "green",
    "wood", "harris", "martin", "jackson", "clarke", "clark", "lewis",
})


def roman_byline_text(text):
    """罗马署名行，含多人、星标和括号机构；不吸收论文题名。"""
    value = clean(text)
    if not value or len(value) > 260 or re.search(r"[가-힣]", value):
        return False
    if re.search(r"(?i)\b(?:study|analysis|review|research|model|system|framework|method|"
                 r"approach|comparison|application|evaluation|strategy|policy|effects?|"
                 r"development|implementation|optimization|introduction|architecture)\b", value):
        return False
    value = re.sub(r"\$\s*\^\s*\{[^}]*\}\s*\$", "", value)
    value = re.sub(r"\s*\([^)]*\)", "", value)
    value = re.sub(r"[*†‡¹²³⁴⁵⁶⁷⁸⁹]+", "", value)
    value = re.sub(r"\d+\)?\s*$", "", value).strip(" ,·;|)")
    name = r"[A-Z][A-Za-z.'’\-]*(?:\s+[A-Z][A-Za-z.'’\-]*){0,3}"
    parts = re.split(r"\s*(?:·|ㆍ|,|;|/|&|\band\b)\s*", value, flags=re.I)
    if len(parts) == 1:
        words = value.split()
        return bool(words) and (words[0].strip(".").casefold() in ROMAN_SURNAMES
                                or words[-1].strip(".").casefold() in ROMAN_SURNAMES)
    return all(re.fullmatch(name, part.strip()) for part in parts if part.strip())


def english_affiliation_text(text):
    value = clean(text)
    if not value or len(value) > 260 or re.search(r"[가-힣]|[.!?]$", value):
        return False
    if re.match(r"^(?:Department|College|School|Institute|Center|Centre|Research|Faculty|Graduate\s+School)\b", value, re.I):
        return True
    return bool("," in value and re.search(
        r"\b(?:University|College|Institute|School|Academy|Museum|Research|Center|Hospital|Laboratory)\b",
        value, re.I))


def merge_english_subtitles(candidates, ps):
    """同页紧邻的 '- Focusing on ...' 是题名的副题，须与主标题合并。"""
    out = []
    for i, (score, text, u, page) in enumerate(candidates):
        # '- Focusing on …' 是显式副题；无破折号但紧贴上题、以大写开头且未以句号
        # 收尾的拉丁行同样是断行副题（页宽所限印成两块）。
        continuation = (bool(re.match(r"^[-–]\s+\S", text)) or bool(
            re.match(r"^[A-Z][A-Za-z“\(]", text) and not re.search(r"[.!?]$", text))) \
            and not roman_byline_text(text) and not english_affiliation_text(text)
        if continuation:
            best = None
            height = ps[page - 1]["h"] if 0 < page <= len(ps) else 1000
            for j, (s2, t2, u2, p2) in enumerate(candidates):
                if i == j or p2 != page or re.match(r"^[-–]", t2) or len(t2.split()) < 5:
                    continue
                gap = u["box"][1] - u2["box"][3]
                if -12 <= gap <= .08 * height and abs(u["box"][0] - u2["box"][0]) < 200:
                    raw_first = (u.get("main_text") or "").splitlines()[0].strip()
                    sep = ": " if raw_first.startswith((":", "：")) else " "
                    combined = t2 + sep + text
                    if len(combined) <= 360:
                        box = [min(u2["box"][0], u["box"][0]), u2["box"][1],
                               max(u2["box"][2], u["box"][2]), u["box"][3]]
                        best = (s2 + 3, combined, dict(u2, box=box), page)
            out.append(best or (score, text, u, page))
        else:
            out.append((score, text, u, page))
    return out


def expanded_readings(p):
    out = []
    for u in p["unified"]:
        out.append(u)
        for r in u.get("readings") or []:
            if r.get("text") and r["text"] != u.get("main_text"):
                out.append(dict(u, main_text=r["text"]))
    return out


def _norm_en_text(text):
    """英题归一：撇号直/弯同值，忽略大小写与标点，便于跨渠道异读比对。"""
    t = (text or "").lower().replace("’", "'").replace("‘", "'")
    t = re.sub(r"<\/?(?:sup|sub)>", "", t, flags=re.I)
    t = re.sub(r"\$\s*\^\s*\{([^}]*)\}\s*\$", r"\1", t)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def english_channel_support(doc, text, page, box=None):
    """英题候选在多少个独立 OCR 渠道的同页近框位置上出现（page 为 1-based 页码）。"""
    key = _norm_en_text(text)
    if len(key) < 20 or not page:
        return 0
    path = os.path.join(ROOT, doc, "merged", "page_%d.json" % (page - 1))
    if not os.path.exists(path):
        return 0
    channels = load(path).get("channels") or {}
    count = 0
    for ch in ("dots", "paddle", "mineru"):
        hit = False
        for b in channels.get(ch) or []:
            other = _norm_en_text(b.get("text"))
            if len(other) < 20 or not (key in other or other in key):
                continue
            if box:
                bbox = b.get("box") or [0, 0, 0, 0]
                # 统一块常把多行题名合并成一个更高的框，用纵向重叠而非 y1 差值判定近框。
                if bbox[3] + 10 < box[1] or box[3] + 10 < bbox[1] or abs(bbox[0] - box[0]) > 80:
                    continue
            hit = True
            break
        count += hit
    return count


def abstract_page(p):
    """该页是否为英文摘要页（页内带独立 Abstract 结构标签）。"""
    for u in p["unified"]:
        text = clean(u.get("main_text"))
        if (re.search(r"\bAbstract\b", text, re.I) and u["box"][1] < .35 * p["h"]
                and len(text) < 200):
            return True
    return False


def caption_context(u, p):
    """候选是否紧邻图注/出处/网页来源（这类文字不是论文英题）。"""
    x1, y1, x2, _ = u.get("box") or [0, 0, 0, 0]
    for o in p["unified"]:
        if o is u:
            continue
        text = fold(o.get("main_text"))
        if (o.get("type") in ("Caption", "Picture")
                or re.search(r"출처|검색일|<그림|<figure|figure\s*\d+|https?://|www\.", text, re.I)):
            ox1, oy1, ox2, _ = o.get("box") or [0, 0, 0, 0]
            if abs(oy1 - y1) < 120 and ox1 < x2 and x1 < ox2:
                return True
    return False


def extend_english_title_from_block(ps, front_u, text, doc):
    """英题下方同页紧邻的 '- Name, Book: Subtitle' 子块是题名的一部分。

    只认破折号引导、拉丁字母为主、无署名/机构/页脚标记的独立块首行；
    不把作者行、正文句或 ODPS 多出的内容回填。
    """
    if not front_u or not text or not english_titleish(text):
        return text
    page = next((p for p in ps if any(u is front_u or u.get("uid") == front_u.get("uid")
                                      for u in p.get("unified") or ())), None)
    if not page:
        return text
    height = float(page.get("h") or 1)
    for u in page.get("unified") or []:
        if u is front_u or u.get("uid") == front_u.get("uid") or is_margin_block(u):
            continue
        gap = (u.get("box") or [0, 0, 0, 0])[1] - front_u["box"][3]
        if gap < -4 or gap > .08 * height:
            continue
        lines = [x.strip() for x in (u.get("main_text") or "").splitlines() if x.strip()]
        if not lines:
            continue
        dashed = bool(re.match(r"^[-–]\s+\S", lines[0]))
        if not dashed and not re.match(r"^[A-Z][A-Za-z“\(]", lines[0]):
            continue  # 非破折号续题必须以大写拉丁词开头
        first = strip_title(lines[0])
        letters = len(re.findall(r"[A-Za-z]", first))
        if (letters < 20 or len(first) > 240
                or re.search(r"[가-힣]|@|www\.|https?://|\b(?:University|College|Institute|Department|Professor|Researcher|Corresponding)\b", first, re.I)
                or re.match(r"^[-–]\s*(?:Abstract|Keywords?)\b", first, re.I)
                or re.search(r"[.!?]$", first)):
            continue
        return text.rstrip(" -–—") + (" - " if dashed else " ") + first.lstrip("-– ").strip()
    return text


def english_title_prefix_candidate(ps, current, doc):
    key = _norm_en_text(current)
    if len(key) < 20:
        return None
    best = None
    for page in ps:
        for u in page.get("unified") or []:
            if u.get("type") != "Section-header":
                continue
            lines = [strip_title(line) for line in (u.get("main_text") or "").splitlines()]
            lines = [line for line in lines if line and not re.search(r"[|｜┃@]", line)]
            for end, line in enumerate(lines):
                if _norm_en_text(line) != key or end == 0:
                    continue
                prefix = lines[:end]
                prefix_text = " ".join(prefix)
                latin_prefix = re.sub(r"\([^)]*[가-힣][^)]*\)", "", prefix_text)
                if (re.search(r"[가-힣]", latin_prefix)
                        or re.match(r"^\s*[<「『(]?\s*(?:예문|예시|keywords?|references?|fig(?:ure)?|table)\b", prefix_text, re.I)
                        or any(is_abstract(x) or is_keywords(x) or re.search(r"[.!?]$", x) for x in prefix)):
                    continue
                text = clean(" ".join(prefix + [line]))
                added = len(text.split()) - len(current.split())
                if not (1 <= added <= 20 and len(text) <= 360 and english_titleish(text)):
                    continue
                support = english_channel_support(doc, text, page["page"], u.get("box"))
                if support < 2:
                    continue
                score = (support, -added, -page["page"])
                if best is None or score > best[0]:
                    best = (score, text, dict(u, page=page["page"]))
    return best[1:] if best else None


_PREFIX_LAYOUTS = frozenset({
    ("header", 1, "multi", "roman", "normal", "tail", "none", "noissn", "2col"),
    ("header", 2, "single", "roman", "normal", "first", "none", "noissn", "1col"),
})


def _prefix_matcher(context):
    return tuple((context.get("fp") or {}).get("cluster_key") or ()) in _PREFIX_LAYOUTS


hybrid.register("title_en.multiline_prefix", "title_en", _prefix_matcher,
                lambda context: english_title_prefix_candidate(
                    context["ps"], context["current"], context["doc"]))


def tail_abstract_title_context(ps, candidate):
    """尾页英题结构：独立标题块 → 罗马署名 → Abstract。"""
    if candidate.get("type") != "Section-header":
        return False
    for page in ps[-3:]:
        units = page.get("unified") or []
        for index, unit in enumerate(units):
            if unit.get("uid") != candidate.get("uid"):
                continue
            for next_index in range(index + 1, min(index + 4, len(units))):
                following = units[next_index]
                if is_abstract(following.get("main_text")):
                    if next_index != index + 2:
                        return False
                    byline = clean(units[index + 1].get("main_text"))
                    return roman_byline_text(byline)
                if following.get("type") == "Section-header":
                    break
    return False


def global_english_title(ps, front_title, front_u, doc):
    citation = citation_english_title(ps)
    if front_title:
        text = front_title.lstrip("# ")
        if re.search(r"[가-힣]", text):
            for m in re.finditer(r"\b[A-Z][A-Za-z]+\b", text):
                suffix = text[m.start():]
                if len(suffix.split()) >= 4 and not re.search(r"[가-힣]", suffix):
                    text = suffix
                    break
        text = re.sub(r"\s+[A-Z][a-z-]+,?(?:\s+[A-Z][a-z-]+)+\s+\([^)]*(?:University|College|Institute|UNIVERSITY|COLLEGE|INSTITUTE)[^)]*\)$", "", text)
        text = re.sub(r"\s+[A-Z][a-z]+,\s+[A-Z][a-z]+$|\s+Professor,\s+Department\s+.*$", "", text)
        text = re.sub(r"\s+(?:Department\s+of\s+[^|]*\bUniversity\b|Senior\s+Research|Principal\s+Researcher|Specialized\s+public\s+officer).*$", "", text)
        if len(re.findall(r"\b(?:19|20)\d{2}\b", text)) >= 2 or re.match(r"^(?:[IVXⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]{1,5}\.|\d+[.)])\s", text):
            front_title = None
        if front_title and not re.search(r"[가-힣]", re.sub(r"\([^)]*[가-힣][^)]*\)", "", text)) and len(re.findall(r"[A-Za-z]", text)) >= 12 and not re.search(r"<table>|^\[.*/|\b(?:Vol\.?|pp\.)\b|\b(?:Received|Accepted|Revised)\b\s*[:：]?\s+(?:[A-Z][a-z]+,?\s+\d|\d)|^#+|www\.|^\.\s*\d{4}|^[a-z]|^[A-Z][a-z]+,.*\b(?:19|20)\d{2}\b|^\([a-z]\).*Figure\s+\d+|^Figure\s+\d+|^†?\s*Corresponding\s+Author|\bis\s+expected\s+to\b|__|^Tel\s*:|^※\s*Keywords|^\$|\btxtin\b|\b(?:New York|Intermission)\b.*\b(?:19|20)\d{2}\b|\b(?:Universitat|World Englishes|ESP Review|Special Education|Cambridge Scholars)\b.*\b(?:19|20)\d{2}\b", text):
            text = extend_english_title_from_block(ps, front_u, strip_english_byline(text, doc), doc)
            return text, front_u
    if citation and citation[0]:
        return citation
    candidates = []
    for p in ps:
        for u in expanded_readings(p):
            if is_margin_block(u) or is_abstract(u.get("main_text")) or is_keywords(u.get("main_text")):
                continue
            raw_lines = [strip_title(x) for x in (u.get("main_text") or "").splitlines()
                         if not roman_byline_text(x) and not english_affiliation_text(x)]
            lines = []
            for line in raw_lines:
                if not line or re.search(r"[|｜┃]|[가-힣]{2,4}\([A-Za-z]", line) or "@" in line:
                    continue
                if re.match(r"^(?:references?|bibliography|acknowledg|appendix|abstract|keywords?)$", line, re.I):
                    continue
                if re.search(r"[가-힣]", line):
                    for m in re.finditer(r"\b[A-Z][A-Za-z]+\b", line):
                        suffix = line[m.start():]
                        if len(suffix.split()) >= 4 and not re.search(r"[가-힣]", suffix):
                            line = suffix
                            break
                if re.search(r"[가-힣]", re.sub(r"\([^)]*[가-힣][^)]*\)", "", line)):
                    continue
                # 副题引导符 '-' 要保留：稍后按版面位置与主标题合并。
                lines.append(line.lstrip(":： "))
            text = clean(" ".join(lines))
            text = re.sub(r"^<Abstract>\s*", "", text, flags=re.I)
            text = re.sub(r"\s+[가-힣]{2,4}\([A-Za-z][^)]*\).*$", "", text)
            # 整块若以韩文署名/机构开头、过滤后只剩英文职称机构行，不是题名。
            if (raw_lines and re.search(r"[가-힣]", raw_lines[0])
                    and re.match(r"^(?:Principal|Senior|Research|Associate|Assistant|Chief|Deputy|"
                                 r"Professor|Director|Head|Manager|Engineer|Officer)\b", text, re.I)):
                continue
            if re.match(r"^(?:Principal|Senior|Chief|Deputy|Associate|Assistant)\s+"
                        r"(?:Researcher|Research\s+Fellow|Engineer|Officer|Professor|Director)\b", text, re.I):
                continue
            if re.search(r"<table>|\"image_source\"|^\[.*/|\b(?:Vol\.?|pp\.)\b|\b(?:Received|Accepted|Revised)\b\s*[:：]?\s+(?:[A-Z][a-z]+,?\s+\d|\d)|^#+|www\.|^\.\s*\d{4}|^[A-Z][a-z]+,.*\bUniversity\b|^[A-Z][a-z]+,.*\b(?:19|20)\d{2}\b|^\([a-z]\).*Figure\s+\d+|^Figure\s+\d+|^†?\s*Corresponding\s+Author|\bis\s+expected\s+to\b|__|^Tel\s*:|^※\s*Keywords|^\$|\btxtin\b|\b(?:New York|Intermission)\b.*\b(?:19|20)\d{2}\b|\b(?:Universitat|World Englishes|ESP Review|Special Education|Cambridge Scholars)\b.*\b(?:19|20)\d{2}\b", text, re.I):
                continue
            # 参考文献残片（'Human Ecology Research』 55(1), 1-12.'）不是题名。
            if re.search(r"[』」』]\s*\d+\s*\(|,\s*\d+\s*[-–]\s*\d+\.\s*$", text):
                continue
            # 参考文献条目（'Author. 1875. Title. Publisher'）不是题名，即使分数略高。
            if re.match(r"^(?:[A-Z][A-Za-z'-]+\.?\s+){1,3}(?:1[89]|20)\d{2}\.\s", text):
                continue
            years = re.sub(r"\b(?:19|20)\d{2}\s*[-–]\s*(?:19|20)\d{2}\b", "", text)
            if len(re.findall(r"\b(?:19|20)\d{2}\b", years)) >= 2:
                # 'from 2003 to 2024' 是题名的一部分：多渠道支持的页首 Section-header 例外。
                title_like = (u.get("type") == "Section-header" and len(text.split()) >= 10
                              and re.search(r"\b(?:from|between)\b.*\b(?:to|and)\b|\bfrom\s+(?:19|20)\d{2}\b", text, re.I))
                if not (title_like and english_channel_support(doc, text, p["page"], u.get("box")) >= 2):
                    continue
            if re.match(r"^[a-z]", text) or re.match(r"^As\s+(?:they|he|she)\b", text, re.I):
                continue
            if re.search(r"[가-힣]", re.sub(r"\([^)]*[가-힣][^)]*\)", "", text)) or re.fullmatch(r"\([^)]*\)\s*\([^)]*\)", text):
                continue
            if len(re.findall(r"(?:\b(?:I|II|III|IV|V|VI)|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ])[.)]", text)) >= 2:
                continue
            text = re.sub(r"\s+[A-Z][a-z-]+,?(?:\s+[A-Z][a-z-]+)+\s+\([^)]*(?:University|College|Institute|UNIVERSITY|COLLEGE|INSTITUTE)[^)]*\)$", "", text)
            text = re.sub(r"\s+[A-Z][a-z]{1,6},\s+[A-Z][a-z]+$|\s+Professor,\s+Department\s+.*$", "", text)
            text = re.sub(r"\s+(?:Department\s+of\s+[^|]*\bUniversity\b|Senior\s+Research|Principal\s+Researcher|Specialized\s+public\s+officer).*$", "", text)
            text = strip_english_byline(text, doc)
            if re.match(r"^(?:[IVXⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]{1,5}\.|\d+[.)])\s", text):
                continue
            letters = len(re.findall(r"[A-Za-z]", text))
            if letters < 12 or len(text) > 360 or len(text.split()) < 4 or "@" in text or "http" in text:
                continue
            if re.search(r"\(\d{4}\).*\b(?:Vol\.|Review|Journal|University Press)\b", text):
                continue
            if re.fullmatch(r"[A-Z][A-Za-z' .,&†‡*-]{2,80}", text) and len(text.split()) <= 4 and not re.search(r"\b(?:on|of|the|in|and|for|study|analysis)\b", text, re.I):
                continue
            y = u["box"][1] / p["h"]
            if p["page"] > 1 and y > .48:
                continue
            # 题名后粘作者署名（'... Kim Yoon Young* Sim Chung Sik**'）不是渠道原文里的题名。
            if re.search(r"\b[A-Z][a-z'-]+\s+[A-Z][a-z'-]+\s*\*{1,3}\s*[A-Z][a-z'-]+", text):
                continue
            # 'SURNAME, GIVEN NAME (University/Institution)' 是署名行，不是英题候选。
            if (len(text.split()) <= 15 and re.search(
                    r"\([^)]*\b(?:Univ\.?|University|College|Institute|School|Foundation|Cent(?:er|re))\b[^)]*\)\s*$",
                    text, re.I)):
                continue
            # 后部页候选只要有近框渠道支持、位于上部题名区且无图注上下文即可接受。
            if p["page"] >= 8:
                support = english_channel_support(doc, text, p["page"], u.get("box"))
                if not (support >= 2 and not caption_context(u, p)
                        and u.get("type") in ("Section-header", "Text") and y < .45):
                    continue
            score = (4 if u.get("type") == "Section-header" else 0) + min(len(text), 150) / 150
            score += 5 if tail_abstract_title_context(ps, u) else 0
            score += .05 if re.search(r"\d+(?:st|nd|rd|th)\b", text, re.I) else 0
            score += 5 if p["page"] == 1 else 0
            score -= p["page"] * .1 + y * .1
            candidates.append((score, text, u, p["page"]))
    candidates = merge_english_subtitles(candidates, ps)
    if not candidates:
        return citation or (None, None)
    filtered = []
    for cand in candidates:
        score, text, u, page = cand
        # 同一统一块的截断异读要丢弃，保留更完整的那一条（反向判断会丢掉正确题名）。
        if any(u.get("uid") == other[2].get("uid") and other[1] != text
               and other[1].startswith(text) and len(other[1].split()) - len(text.split()) <= 3
               for other in candidates):
            continue
        filtered.append(cand)
    _, text, u, page = max(filtered or candidates, key=lambda z: z[0])
    u = dict(u, page=page)
    text = english_reading_vote(doc, u, text)
    return re.sub(r"^[-–]\s+", "", text).strip(), u


def raw_grid_authors(doc, p0, title):
    path = os.path.join(ROOT, doc, "merged", "page_0.json")
    if not os.path.exists(path):
        return []
    raw = load(path).get("channels", {}).get("dots") or []
    out = []
    for b in raw:
        text = clean(b.get("text"))
        box = b.get("box") or [0, 0, 0, 0]
        if title and box[1] < title["box"][3]:
            continue
        if box[1] > .6 * p0["h"] or box[2] - box[0] > .42 * p0["w"]:
            continue
        m = re.fullmatch(r"([가-힣]{2,4})([*†‡¹²³⁴⁵⁶⁷⁸⁹]*)[，,]\s*([A-Z][A-Za-z' .-]{2,70})", text)
        if not m:
            continue
        out.append({"name": m.group(1), "markers": list(m.group(2)), "affiliation": None,
                    "role": None, "roman": m.group(3).strip(), "uid": None, "box": box, "page": 1,
                    "source": "layoutx_dots_grid"})
    return correct_grid_names(doc, out, p0)


def correct_grid_names(doc, grid, p0):
    """dots 网格里单人名的 OCR 异读，用其它渠道同一罗马名的写法投票纠正。"""
    path = os.path.join(ROOT, doc, "merged", "page_0.json")
    if not grid or not os.path.exists(path):
        return grid
    channels = load(path).get("channels") or {}
    for a in grid:
        roman = (a.get("roman") or "").strip()
        if not roman:
            continue
        original = fold(a["name"])
        votes = collections.Counter()
        variants = {}
        for ch in ("dots", "paddle", "mineru"):
            for b in channels.get(ch) or []:
                text = clean((b.get("text") or "").replace("<sup>", "").replace("</sup>", ""))
                if roman not in text:
                    continue
                for m in re.finditer(r"([가-힣]{2,4})\s*[,，]\s*" + re.escape(roman), text):
                    key = fold(m.group(1))
                    if key != original and difflib.SequenceMatcher(None, key, original).ratio() >= .65:
                        votes[key] += 1
                        variants.setdefault(key, m.group(1))
        if votes and votes.most_common(1)[0][1] >= 2:
            a["name"] = variants[votes.most_common(1)[0][0]]
    return grid


def raw_grid_english_title(doc, title):
    path = os.path.join(ROOT, doc, "merged", "page_0.json")
    if not os.path.exists(path):
        return None, None
    raw = load(path).get("channels", {}).get("dots") or []
    cand = []
    for b in raw:
        text = strip_title(b.get("text"))
        box = b.get("box") or [0, 0, 0, 0]
        if title and not (title["box"][3] - 5 <= box[1] < title["box"][3] + 260):
            continue
        if len(re.findall(r"[A-Za-z]", text)) < 12 or re.search(r"[가-힣]", text) or len(text) > 320:
            continue
        cand.append((box[1], text, {"box": box, "uid": None}))
    return (min(cand, key=lambda z: z[0])[1], min(cand, key=lambda z: z[0])[2]) if cand else (None, None)


def dedup_authors(authors, unified_names=None):
    out = []
    if unified_names:
        unified_names = {fold(x) for x in unified_names}
        # 同一署名行的 OCR 异读：统一层正文没有印出的写法，若同行另有印出的
        # 近位署名，则视为同一人的误读并丢弃，不按 ODPS 人名回填。
        for a in authors:
            name = fold(a.get("name"))
            if name in unified_names:
                continue
            box = a.get("box") or [0, 0, 0, 0]
            if not any(fold(b.get("name")) in unified_names
                       and (b.get("box") or [0, 0, 0, 0])[1]
                       and abs((b.get("box") or [0, 0, 0, 0])[1] - box[1]) <= 20
                       and abs(len(fold(b.get("name"))) - len(name)) <= 1
                       for b in authors if b is not a):
                continue
            a["_drop_unified_ocr"] = True
        authors = [a for a in authors if not a.get("_drop_unified_ocr")]
    for a in authors:
        name = fold(a.get("name"))
        duplicate = False
        for i, b in enumerate(out):
            other = fold(b.get("name"))
            if name == other or (name.endswith(other) and 0 < len(name) - len(other) <= 2) or (other.endswith(name) and 0 < len(other) - len(name) <= 2):
                if len(name) < len(other):
                    out[i] = a
                duplicate = True
                break
            if len(name) == len(other) and name and other and difflib.SequenceMatcher(None, name, other).ratio() >= .65 and a.get("_source_line") != b.get("_source_line"):
                # 异读折叠时保留跨渠道票数更多的一边，而非偶然先出现的一边。
                if a.get("_channel_votes", 0) > b.get("_channel_votes", 0):
                    out[i] = a
                duplicate = True
                break
        if not duplicate:
            out.append(a)
    return out


def raw_authors_fallback(doc, p0, title):
    path = os.path.join(ROOT, doc, "merged", "page_0.json")
    if not os.path.exists(path) or not title:
        return []
    channels = load(path).get("channels") or {}
    channel_results = []
    for ch in ("dots", "paddle", "mineru"):
        out, seen = [], set()
        for b in channels.get(ch) or []:
            box = b.get("box") or [0, 0, 0, 0]
            if not (title["box"][1] + 5 <= box[1] <= .62 * p0["h"]):
                continue
            u = {"uid": None, "box": box, "type": b.get("cat", "Text")}
            for line in (b.get("text") or "").splitlines():
                line = line.strip()
                if not line or re.search(r"^(?:[✚+●○•▪※■*\-~\s]*)(?:핵\s*심\s*주\s*제\s*어|주\s*제\s*어|키\s*워\s*드|핵\s*심\s*어|keywords?|key[\s-]*words?)\b", line, re.I):
                    break
                if not line or is_abstract(line) or re.match(r"^[#*\s]*(?:차\s*례|목\s*차|초록|요약)", line):
                    continue
                if not re.search(r"[가-힣一-鿿]", line):
                    continue
                if not author_zone_ok(u, title, p0, line) or heading_echo(dict(u, main_text=line), p0):
                    continue
                line = re.sub(r"[\w.%+-]+@[\w.-]+(?:\.[A-Za-z]{2,})?", "", line).strip()
                if is_prose_line(line):
                    continue
                special = parse_special_author_line(line, u, "layoutx_channel_" + ch)
                if special:
                    for a in special:
                        if not valid_author_name(a["name"]) or fold(a["name"]) in seen:
                            continue
                        seen.add(fold(a["name"]))
                        out.append(a)
                    continue
                if nonauthor_context(line, title) or not byline_structure(line):
                    continue
                if re.match(r"^\S*(?:대학교|대학원|대학|연구소|연구원|학과|학부|센터)(?:\s+(?:교수|강사|연구원))?$", line):
                    continue
                if out and not re.search(r"[*†‡¹²³⁴⁵⁶⁷⁸⁹<]|\([A-Za-z]|주\s*저자|교신\s*저자|제\s*\d+\s*저자|공동저자|대학교|연구소|연구원|학과|학부", line):
                    continue
                cjk_name = re.fullmatch(r"([一-鿿]{2,4})\s*(?:[*†‡¹²³⁴⁵⁶⁷⁸⁹]+|\*+\d+\)?|\$\s*\^\s*\{\s*\*\s*\}\s*\$)", line)
                monk = re.search(r"스님\(([가-힣]{2,4})\)", line)
                transliterated = transliterated_authors(line)
                spaced_single = re.fullmatch(r"((?:[가-힣]\s*){2,4})[*¹²³⁴⁵⁶⁷⁸⁹]", line)
                simple_aff = re.fullmatch(r"([가-힣]{2,4})\s+(\S*(?:대학교|대학|연구원|연구소|학과|학부|센터|협회|부)(?:-wise)?)", line)
                name_aff = re.match(r"^([가-힣]{2,4})\s+([가-힣]{1,2})\s+(\S*(?:대학교|대학|연구원|연구소|학과|학부|센터|협회).*)$", line)
                roman_comma = re.match(r"^([가-힣]{2,4})\(([^)]*[A-Za-z][^)]*,[^)]*)\)", line)
                if cjk_name:
                    parsed = [{"name": cjk_name.group(1), "markers": [], "affiliation": None, "role": None, "roman": None}]
                elif roman_comma:
                    rest = re.split(r"[|｜┃]", line)
                    parsed = [{"name": roman_comma.group(1), "markers": [], "affiliation": rest[1].strip() if len(rest) > 1 else None, "role": None, "roman": roman_comma.group(2)}]
                elif transliterated:
                    parsed = transliterated
                elif spaced_single:
                    parsed = [{"name": re.sub(r"\s", "", spaced_single.group(1)), "markers": [], "affiliation": None, "role": None, "roman": None}]
                elif monk:
                    parsed = [{"name": monk.group(1), "markers": [], "affiliation": None, "role": None, "roman": None}]
                elif name_aff and looks_affil(name_aff.group(3)):
                    parsed = [{"name": name_aff.group(1) + " " + name_aff.group(2), "markers": [], "affiliation": name_aff.group(3), "role": None, "roman": None}]
                elif simple_aff:
                    parsed = [{"name": simple_aff.group(1), "markers": [], "affiliation": simple_aff.group(2), "role": None, "roman": None}]
                elif front._split_latin_ko_byline(line):
                    latin_name, latin_aff = front._split_latin_ko_byline(line)
                    parsed = [{"name": latin_name, "markers": [], "affiliation": latin_aff, "role": None, "roman": None}]
                else:
                    parsed = front._parse_author_line(line, u, {})
                for a in parsed or []:
                    name = re.sub(r"\s*\^\{[^}]*\}", "", (a.get("name") or "").strip())
                    name = re.sub(r"\*+\d+\)?$", "", name).strip()
                    military = re.match(r"^([가-힣]{2,4})(국방부|국방대)$", name)
                    if military:
                        name = military.group(1)
                        a["affiliation"] = (military.group(2) + " " + (a.get("affiliation") or "")).strip()
                    if (a.get("affiliation") or "").startswith(("대학교", ":", "：")) or len(a.get("affiliation") or "") > 80 or re.search(r"다\.|였다|이었다|점이다|있고$", a.get("affiliation") or ""):
                        continue
                    if not valid_author_name(name) or fold(name) in seen:
                        continue
                    seen.add(fold(name))
                    a.update({"name": name, "uid": None, "box": box, "page": 1, "source": "layoutx_channel_" + ch, "_source_line": line, "_source_type": b.get("cat")})
                    out.append(a)
        if out:
            channel_results.append(out)
    if not channel_results:
        return []
    votes = collections.Counter(fold(a["name"]) for result in channel_results for a in result)
    accepted = []
    seen = set()
    for result in channel_results:
        for a in result:
            key = fold(a["name"])
            if votes[key] >= 2 and key not in seen:
                a["_channel_votes"] = votes[key]
                accepted.append(a)
                seen.add(key)
    return accepted or channel_results[0]


def parse_authors(fp, template, profile=None):
    doc, p0, title, bys = fp["doc"], load(os.path.join(ROOT, fp["doc"], "unified", "page_0.json")), fp["title"], fp["bylines"]
    extra = authors_from_title_byline(title, p0)

    def with_extra(items):
        names = {fold(a["name"]) for a in items}
        merged = list(items)
        for a in extra:
            if fold(a["name"]) not in names:
                merged.append(a)
                names.add(fold(a["name"]))
        printed = [n for u in p0["unified"] for line in (u.get("main_text") or "").splitlines()
                   for n in re.findall(r"[가-힣]{2,4}", line)]
        merged = vote_author_names(doc, merged)

        def unified_votes(name):
            key = fold(name)
            return sum(1 for u in p0["unified"]
                       for text in [u.get("main_text") or ""]
                       + [r.get("text") or "" for r in (u.get("readings") or ())]
                       if key in fold(text))

        def first_in_line(a):
            line = re.sub(r"<sup>[^<]*</sup>|\$\s*\^\s*\{[^}]*\}\s*\$|[*†‡¹²³⁴⁵⁶⁷⁸⁹]", "",
                          a.get("_source_line") or "", flags=re.I)
            return fold(line).startswith(fold(a.get("name")))

        def near_same_line(a, b):
            ya = (a.get("box") or [0, 0, 0, 0])[1]
            yb = (b.get("box") or [0, 0, 0, 0])[1]
            x, y = fold(a.get("name")), fold(b.get("name"))
            shared = set(re.findall(r"[가-힣]", x)) & set(re.findall(r"[가-힣]", y))
            return (abs(ya - yb) <= 20 and x and y and abs(len(x) - len(y)) <= 1
                    and bool(shared) and first_in_line(a) and first_in_line(b)
                    and difflib.SequenceMatcher(None, x, y).ratio() >= .3)

        kept = []
        for a in merged:
            for i, b in enumerate(kept):
                if near_same_line(a, b):
                    if unified_votes(a["name"]) > unified_votes(b["name"]):
                        kept[i] = a
                    break
            else:
                kept.append(a)
        return dedup_authors(kept, printed)

    bys = [u for u in bys if author_zone_ok(u, title, p0, u.get("main_text") or "") and not heading_echo(u, p0)]
    grid = raw_grid_authors(doc, p0, title)
    if len(grid) >= 2:
        return with_extra(grid)
    out = []
    seen = set()
    candidates = list(bys)
    known = {u.get("uid") for u in candidates}
    if title:
        for u in p0["unified"]:
            if u.get("uid") in known or margin(u) or is_abstract(u.get("main_text")) or is_keywords(u.get("main_text")):
                continue
            text = u.get("main_text") or ""
            if not (title["box"][1] + 5 <= u["box"][1] <= .68 * p0["h"]) or len(text) > 2400 or "http" in text:
                continue
            if not author_zone_ok(u, title, p0, text) or heading_echo(u, p0):
                continue
            if AUTHOR_STRUCT.search(clean(text)) or re.fullmatch(r"[가-힣]{2,4}(?:\s*[·•,，]\s*[가-힣]{2,4})*", clean(text)):
                candidates.append(u)
                known.add(u.get("uid"))
    if title and re.search(r"[*†‡<]", title.get("main_text") or "") and len((title.get("main_text") or "").splitlines()) > 1:
        candidates.append(title)
    # 特殊署名形态（法号+本名、中点并列、音译全名）先按整体解析，避免被通用切名拆散。
    special_out, special_keys = [], set()
    for u in candidates:
        for line in (u.get("main_text") or "").splitlines():
            line = line.strip()
            if is_abstract(line) or is_keywords(line):
                break
            if not line or is_prose_line(line):
                continue
            parsed = parse_special_author_line(line, u, "layoutx_special")
            if parsed:
                special_keys.add((u.get("uid"), line))
                special_out.extend(parsed)
    for u in candidates:
        for line in (u.get("main_text") or "").splitlines():
            line = line.strip()
            if re.match(r"^[#*\s]*(?:차\s*례|목\s*차|핵심어|주제어|키워드|keywords?|key[\s-]*words?|국문초록|국문요약|초록|abstract)\b", line, re.I):
                break
            if not line or is_abstract(line) or is_keywords(line):
                continue
            line = re.sub(r"[\w.%+-]+@[\w.-]+(?:\.[A-Za-z]{2,})?", "", line).strip()
            if is_prose_line(line) or (u.get("uid"), line) in special_keys:
                continue
            if nonauthor_context(line, title) or not byline_structure(line):
                continue
            parsed = []
            if not re.search(r"[가-힣]", line) and (len(line.split()) > 4 or re.search(r"\b(?:Strategies|Grammar|Understanding|Society|Education|Narrative|Study|Analysis)\b", line, re.I)):
                continue
            if out and not re.search(r"[*†‡¹²³⁴⁵⁶⁷⁸⁹<]|\([A-Za-z]|주\s*저자|교신\s*저자|제\s*\d+\s*저자|공동저자|대학교|연구소|연구원|학과|학부", line):
                continue
            if re.match(r"^\S*(?:대학교|대학원|대학|연구소|연구원|학과|학부|센터)(?:\s+(?:교수|강사|연구원))?$", line):
                continue
            cjk_name = re.fullmatch(r"([一-鿿]{2,4})\s*(?:[*†‡¹²³⁴⁵⁶⁷⁸⁹]+|\*+\d+\)?|\$\s*\^\s*\{\s*\*\s*\}\s*\$)", line)
            if cjk_name:
                parsed = [{"name": cjk_name.group(1), "markers": [], "affiliation": None, "role": None, "roman": None}]
            transliterated = transliterated_authors(line)
            if transliterated:
                parsed = transliterated
            body_join = re.match(r"^((?:[가-힣]{2,4}\*{1,4}(?:\s*,\s*)?){2,})\s+(.{60,})$", line)
            if body_join:
                line = body_join.group(1).strip(" ,")
            spaced_single = re.fullmatch(r"((?:[가-힣]\s*){2,4})[*¹²³⁴⁵⁶⁷⁸⁹]", line)
            if spaced_single:
                parsed = [{"name": re.sub(r"\s", "", spaced_single.group(1)), "markers": ["*"], "affiliation": None, "role": None, "roman": None}]
            if template["author_grammar"] == "spaced_names_markers_split_not_rescue" and re.search(r"[가-힣]\s*\*{1,4}\s*[가-힣]", line):
                parts = re.split(r"\s*(\*{1,4})\s*(?=[가-힣])", line)
                parsed = []
                for i in range(0, len(parts), 2):
                    name = re.sub(r"\s+", "", parts[i]).strip(" *")
                    if re.fullmatch(r"[가-힣]{2,4}", name):
                        parsed.append({"name": name, "markers": list(parts[i + 1]) if i + 1 < len(parts) else [], "affiliation": None, "role": None, "roman": None})
            # 人名+机构同行：先在机构词边界剥离，再交给纯作者语法。
            m = re.match(r"^([가-힣]{2,4})\s+([가-힣]{1,4})\s+((?:\S*(?:대학교|대학|연구원|연구소|학과|학부|센터|협회|부)).*)$", line)
            simple_aff = re.fullmatch(r"([가-힣]{2,4})\s+(\S*(?:대학교|대학|연구원|연구소|학과|학부|센터|협회|부)(?:-wise)?)", line)
            if simple_aff:
                parsed = [{"name": simple_aff.group(1), "markers": [], "affiliation": simple_aff.group(2), "role": None, "roman": None}]
            roman_comma = re.match(r"^([가-힣]{2,4})\(([^)]*[A-Za-z][^)]*,[^)]*)\)", line)
            if roman_comma:
                rest = re.split(r"[|｜┃]", line)
                parsed = [{"name": roman_comma.group(1), "markers": [], "affiliation": rest[1].strip() if len(rest) > 1 else None, "role": None, "roman": roman_comma.group(2)}]
            if parsed:
                pass
            elif m and looks_affil(m.group(3)):
                # 短第二令牌多为音译名的后半（'리우 커 대구가톨릭대학교'）：保留空格，
                # 既是正确作者写法，也让机构剥离能按全名去掉前缀。
                second = m.group(2)
                full = m.group(1) + (" " + second if len(second) <= 2 else second)
                parsed = [{"name": full, "markers": [], "affiliation": m.group(3), "role": None, "roman": None}]
            elif front._split_latin_ko_byline(line):
                latin_name, latin_aff = front._split_latin_ko_byline(line)
                parsed = [{"name": latin_name, "markers": [], "affiliation": latin_aff, "role": None, "roman": None}]
            else:
                parsed = front._parse_author_line(line, u, {})
            for a in parsed or []:
                name = (a.get("name") or "").strip()
                name = re.sub(r"\s*\^\{[^}]*\}", "", name)
                name = re.sub(r"\*+\d+\)?$", "", name).strip()
                a["name"] = name
                if (a.get("affiliation") or "").startswith(("대학교", ":", "：")) or len(a.get("affiliation") or "") > 80 or re.search(r"다\.|였다|이었다|점이다|있고$", a.get("affiliation") or ""):
                    continue
                military = re.match(r"^([가-힣]{2,4})(국방부|국방대)$", name)
                if military:
                    name = military.group(1)
                    a["name"] = name
                    a["affiliation"] = (military.group(2) + " " + (a.get("affiliation") or "")).strip()
                if not valid_author_name(name) or fold(name) in seen:
                    continue
                seen.add(fold(name))
                a.update({"uid": u.get("uid"), "box": u.get("box"), "page": 1, "source": "layoutx_template", "_source_line": line, "_source_type": u.get("type")})
                out.append(a)
    out.extend(special_out)
    ps = []
    ufolder = os.path.join(ROOT, doc, "unified")
    for name in os.listdir(ufolder):
        if re.fullmatch(r"page_\d+\.json", name):
            ps.append(load(os.path.join(ufolder, name)))
    own_keywords = set(fold(x) for x in keywords(ps) + keywords(ps, True))
    title_terms = {fold(x) for x in re.split(r"[\s:：;；,，·•\-–—<>《》『』「」()（）]+", strip_title(title.get("main_text") if title else "")) if len(fold(x)) >= 2}
    blocked = own_keywords | title_terms
    out = [a for a in out if fold(a["name"]) not in blocked]
    out = [a for a in out if not (a.get("_source_type") == "Section-header" and fold(a.get("_source_line")) != fold(a["name"]) and not (a.get("roman") or a.get("role") or a.get("affiliation")))]
    out = dedup_authors(vote_author_names(doc, out))
    raw = [a for a in raw_authors_fallback(doc, p0, title) if fold(a["name"]) not in blocked]
    out_names = {fold(a["name"]) for a in out}
    raw_names = {fold(a["name"]) for a in raw}
    if len(raw_names) == len(out_names) == 1 and raw and out and raw[0].get("_channel_votes", 1) >= 2 and difflib.SequenceMatcher(None, next(iter(raw_names)), next(iter(out_names))).ratio() >= .65:
        return with_extra(raw)
    if raw_names >= out_names and len(raw_names) > len(out_names):
        return with_extra(raw)
    weak_legacy = bool(out) and len(out) <= 2 and all(
        not (a.get("markers") or a.get("roman") or a.get("role") or a.get("affiliation")) for a in out)
    if not out and not raw or weak_legacy:
        # 画像分派补捞：主路径无结果，或只给出无结构证据的弱候选时，按署名形态分派独立 parser。
        # 证据不足的写法由 signature.parse_by_profile 直接拒绝（记录为弃权），不硬出结果。
        labels = (profile or {}).get("labels") or layout_profile.compute_profile(ROOT, doc)["labels"]
        rescued = signature.parse_by_profile(ROOT, doc, p0, title, labels)
        if weak_legacy:
            rescued = [a for a in rescued if a.get("_confidence", 0) >= .9
                       or (a.get("_confidence", 0) >= .65
                           and (a.get("affiliation") or a.get("markers") or a.get("roman")))]
            if not rescued:
                return with_extra(out or raw)
        if rescued:
            # 题名候选常把署名粘在尾部（本类文档的画像标签 title_zone=upper），
            # 因此 rescue 结果不能再被 title_terms 过滤；只按结构证据与渠道票数去重。
            rescued = dedup_authors(vote_author_names(doc, rescued))
            # 弱补捞只有部分作者时，不得整体替换已经由同一署名块证实的多人名单。
            # 保留有结构证据的既有作者，并补入 rescue 里尚未出现的人。
            if weak_legacy and len(out) >= 2 and len(rescued) < len(out):
                keep = [a for a in out if a.get("markers") or a.get("roman")
                        or a.get("role") or a.get("affiliation")]
                if not keep:
                    keep = out
                names = {fold(a["name"]) for a in keep}
                for a in rescued:
                    if fold(a["name"]) not in names:
                        keep.append(a)
                        names.add(fold(a["name"]))
                return with_extra(keep)
            names = {fold(a["name"]) for a in rescued}
            for a in extra:
                if weak_legacy and not (a.get("roman") or a.get("markers") or a.get("role") or a.get("affiliation")):
                    continue  # 弱候选已被 rescue 取代，不再把无结构 extra 塞回去
                if fold(a["name"]) not in names:
                    rescued.append(a)
                    names.add(fold(a["name"]))
            return rescued
    return with_extra(out or raw)


def clean_keyword_values(vals):
    out = []
    for x in vals:
        x = re.sub(r"\s+ISSN\s*[\dXx-]+\s*\(?(?:Print|Online)?\)?$", "", x, flags=re.I)
        # JEL 分类码是索引 residue，不是关键词本体；只在明确标签或括号形态下剥离。
        jel = r"(?:[A-Z]\d{2})(?:\s*[,;/]\s*[A-Z]\d{2})*"
        x = re.sub(r"\s*[（(]\s*(?:JEL|J\.E\.L\.)\s*(?:Classification|Codes?)?\s*[:：]?\s*" + jel + r"\s*[)）]$", "", x, flags=re.I)
        x = re.sub(r"\s*[,;：:]?\s*(?:JEL|J\.E\.L\.)\s*(?:Classification|Codes?)?\s*[:：]?\s*" + jel + r"\s*$", "", x, flags=re.I)
        if re.search(r"<table>|<tr>|<td|</?td>|</?tr>|\"image_source\"", x) or x.startswith(("td>", "tr>")) or x.endswith("<"):
            continue
        x = re.sub(r"\s+[A-Z][a-z-]+(?:\s+[A-Z][a-z-]+)+\s+\([^)]*(?:University|College|Institute)[^)]*\)+$", "", x).strip(" .|")
        if not x or len(x) > 140 or re.search(r"본고는|본\s*연구는|분석\s*결과|하였다|판단된다|전망된다|보고되었다|에\s*따르면|에\s*의하면|명시했다|이처럼", x):
            continue
        if x not in out:
            out.append(x)
    return out


def split_keyword_content(content):
    """按关键词分隔符切项；括号/成对引号内的逗号属于多词术语，不切。"""
    out, buf = [], []
    depth, quote = 0, None
    pairs = {'"': '"', "'": "'", "“": "”", "‘": "’"}
    text = content or ""
    for i, ch in enumerate(text):
        if ch in "([（【〈《『「":
            depth += 1
        elif ch in ")]）】〉》』」":
            depth = max(0, depth - 1)
        elif ch in pairs or ch in pairs.values():
            # 英文所有格/缩写里的单引号（Yu's、O'Reilly）不是引号边界。
            apostrophe = (ch == "'" and i > 0 and i + 1 < len(text)
                          and (text[i - 1].isalnum() or text[i - 1] in "-’")
                          and text[i + 1].isalnum())
            if not apostrophe:
                if quote is None:
                    quote = pairs.get(ch)
                elif ch == quote:
                    quote = None
        if ch in ";；,，" and depth == 0 and quote is None:
            out.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    out.append("".join(buf))
    return out


def keywords(ps, english=False):
    pat = (r"keywords?|key[\s-]*words?" if english else
           r"핵\s*심\s*주\s*제\s*어|주\s*제\s*어|키\s*워\s*드|핵\s*심\s*어|중\s*심\s*어"
           r"|keywords?|key[\s-]*words?")
    # 韩文标签容忍表格竖线前缀；英文 "|Key words|" 常是 OCR 表格残片，交渠道投票处理。
    prefix = r"^[●○•▪※■✚+*\-~\s]*" if english else r"^[●○•▪※■✚+*\-~|｜\s]*"
    found = []
    for pi, p in enumerate(ps):
        for ui, u in enumerate(p["unified"]):
            lines = [re.sub(r"\*\*", "", x).strip() for x in (u.get("main_text") or "").splitlines()]
            for i, line in enumerate(lines):
                m = re.match(prefix + r"(?:" + pat + r")\s*[:：]?\s*(.*)$", line, re.I)
                if not m:
                    continue
                content = m.group(1)
                if not content and i + 1 < len(lines):
                    content = lines[i + 1]
                if not content:
                    # 有些版式把 "KEYWORD" 标签与词表拆成相邻两块。
                    for u2 in p["unified"][ui + 1:]:
                        nxt = (u2.get("main_text") or "").splitlines()
                        if not nxt:
                            continue
                        cand = clean(nxt[0]).strip()
                        if (2 <= len(cand) <= 300 and len(re.split(r"[;；,，]", cand)) >= 2
                                and not re.search(r"[.?]\s*$|https?://|@", cand)):
                            content = cand
                        break
                if i + 1 < len(lines) and re.fullmatch(r"[A-Z]+\)?", lines[i + 1].strip()):
                    content += ", " + lines[i + 1].strip()
                content = re.split(r"\n|\bDOI\s*:", content, flags=re.I)[0]
                vals = [clean(x).strip(" .") for x in split_keyword_content(content)]
                vals = clean_keyword_values(vals)
                if not vals:
                    continue
                if not english and not any(re.search(r"[가-힣]", x) for x in vals):
                    continue  # 韩文列不收纯拉丁词块
                found.append(vals)
    if english and found:
        # 韩文页的 "KEYWORD" 标签不能把韩文词块送进英文列；优先取拉丁词块。
        latin = [vals for vals in found if not any(re.search(r"[가-힣]", x) for x in vals)]
        return latin[0] if latin else found[0]
    return found[0] if found else []


def keyword_label(english=False):
    if english:
        return r"^[●○•▪※■✚+*\-~\s]*(?:keywords?|key[\s-]*words?)"
    return (r"^[●○•▪※■✚+*\-~|｜\s]*(?:핵\s*심\s*주\s*제\s*어|주\s*제\s*어"
            r"|키\s*워\s*드|핵\s*심\s*어|중\s*심\s*어)")


def keyword_content(lines, i, m, label):
    """标签后的关键词串：OCR 折行仍属于同一关键词行，不能在第一处换行截断。"""
    start = i + 1
    content = m.group(1)
    if not content and start < len(lines):
        content = lines[start]
        start += 1
    parts = [(content or "").strip()]
    for nxt in lines[start:]:
        s = nxt.strip()
        if (not s or "@" in s or re.match(r"^(?:www\.|https?://|DOI\b|doi\b)", s, re.I)
                or re.match(label + r"\b", s, re.I)
                or re.search(r"본고|본\s*연구|이\s*논문|요약\s*:|초록\s*:|abstract\s*:", s, re.I)):
            break
        if len(s) > 120 or len(" ".join(parts)) > 300:
            break
        if not re.fullmatch(r"[A-Z]+\)?", s) and not re.search(r"[,;；]", s) and not re.search(r"[,;；]$", parts[-1]):
            break
        if re.search(r"[.。!?]$", parts[-1]) and not re.search(r"[,;；]$", parts[-1]):
            break
        parts.append(s)
    return " ".join(parts)


def _keyword_continuation_values(text):
    """短小、顿号/逗号分隔、无句子边界的块才可能是跨页关键词续项。"""
    s = re.sub(r"<[^>]+>", "", text or "").strip()
    if not s or len(s) > 120 or "@" in s or re.match(r"^(?:www\.|https?://|DOI\b|doi\b)", s, re.I):
        return []
    if re.search(r"본고|본\s*연구|이\s*논문|요약\s*:|초록\s*:|abstract\s*:|다\.|하였다", s, re.I):
        return []
    if re.match(r"^[●○•▪※■✚+*\-~|｜\s]*(?:핵\s*심\s*주\s*제\s*어|주\s*제\s*어|키\s*워\s*드|핵\s*심\s*어|중\s*심\s*어|keywords?)\b", s, re.I):
        return []
    vals = [clean(x).strip(" .") for x in split_keyword_content(s)]
    vals = clean_keyword_values(vals)
    if len(vals) < 2 or len(vals) > 6 or any(len(x) > 80 for x in vals):
        return []
    if any(re.search(r"[.。!?]$", x) for x in vals):
        return []
    return vals


def keyword_continuation_from_merged(pages, pi, ch, content):
    """标签块以逗号收尾时，续接后页独立短列表；摘要/署名块不并入。"""
    if not re.search(r"[,;；]\s*$", (content or "").strip()):
        return ""
    seen = set()
    order = [ch] + [x for x in ("dots", "paddle", "mineru") if x != ch]
    for p in pages[pi + 1:pi + 3]:
        for channel in order:
            for b in ((p.get("channels") or {}).get(channel) or []):
                text = re.sub(r"<[^>]+>", "", re.sub(r"\*\*", "", b.get("text") or "")).strip()
                key = fold(text)
                if not text or key in seen:
                    continue
                seen.add(key)
                if _keyword_continuation_values(text):
                    return text.splitlines()[0].strip()
    return ""


def _keyword_pages(doc):
    folder = os.path.join(ROOT, doc, "merged")
    if not os.path.isdir(folder):
        return []
    return [load(os.path.join(folder, name))
            for name in sorted((x for x in os.listdir(folder) if re.fullmatch(r"page_\d+\.json", x)),
                               key=lambda x: int(x[5:-5]))]


def _channel_keyword_candidates(doc, english=False, *, pages=None, located=False):
    """列出各渠道的关键词候选；同页互证和 PDF 回查需要来源框。"""
    pages = _keyword_pages(doc) if pages is None else pages
    label = keyword_label(english)
    candidates = []
    for pi, p in enumerate(pages):
        channels = p.get("channels") or {}
        for ch in ("dots", "paddle", "mineru"):
            pending_label = False
            for b in channels.get(ch) or []:
                lines = [re.sub(r"\*\*", "", x).strip() for x in (b.get("text") or "").splitlines()]
                for i, line in enumerate(lines):
                    label_only = label + r"\s*[:：]?\s*$"
                    # 有的渠道把'주제어'单独成行放在关键词前面，而不是后面。
                    if re.match(label_only, line, re.I):
                        pending_label = True
                        continue
                    if pending_label:
                        pending_label = False
                        if re.search(r"[,，;；]", line):
                            vals = clean_keyword_values(re.split(r"[;；,，]", line))
                            if vals:
                                candidates.append((vals, ch, pi, b.get("box")))
                            continue
                    if i + 1 < len(lines) and re.match(label_only, lines[i + 1], re.I) and re.search(r"[,，;；]", line):
                        vals = clean_keyword_values(re.split(r"[;；,，]", line))
                        if vals:
                            candidates.append((vals, ch, pi, b.get("box")))
                        continue
                    # OCR 有时把标签排在词表后；只接受行末独立标签，排除正文里的 주제어로 等。
                    trailing_label = re.search(r"\s+주제어\s*[:：]?$", line) if not english else None
                    if trailing_label and re.search(r"[,，]", line[:trailing_label.start()]):
                        content = line[:trailing_label.start()].rstrip(" ,，;；")
                        vals = clean_keyword_values(split_keyword_content(content))
                        if vals:
                            candidates.append((vals, ch, pi, b.get("box")))
                        continue
                    m = re.match(label + r"\s*[:：]?\s*(.*)$", line, re.I)
                    if m:
                        content = keyword_content(lines, i, m, label)
                        if i + 1 < len(lines) and re.fullmatch(r"[A-Z]+\)?", lines[i + 1].strip()):
                            content += ", " + lines[i + 1].strip()
                        continuation = keyword_continuation_from_merged(pages, pi, ch, content)
                        if continuation:
                            content += ", " + continuation
                        vals = [clean(x).strip(" .") for x in split_keyword_content(content)]
                        vals = clean_keyword_values(vals)
                        if vals:
                            candidates.append((vals, ch, pi, b.get("box")))
    return candidates if located else [(values, ch) for values, ch, _, _ in candidates]


def _keyword_key(values):
    return tuple(fold(value).lower() for value in values)


def _keyword_region_values(text, label, *, allow_unlabelled=False):
    lines = [line.strip() for line in (text or "").replace("**", "").splitlines() if line.strip()]
    for i, line in enumerate(lines):
        match = re.match(label + r"\s*[:：]?\s*(.*)$", line, re.I)
        if match:
            content = keyword_content(lines, i, match, label)
            return clean_keyword_values([clean(value).strip(" .") for value in split_keyword_content(content)])
    if allow_unlabelled and len(lines) == 1 and re.search(r"[,，;；]", lines[0]):
        return clean_keyword_values([clean(value).strip(" .") for value in split_keyword_content(lines[0])])
    return []


def _keyword_row_votes(candidate, pages, label):
    values, source, page, box = candidate
    if not box or len(values) < 3:
        return 0
    x1, y1, x2, y2 = box
    width, height = x2 - x1, y2 - y1
    if width <= 0 or height <= 0:
        return 0
    key = _keyword_key(values)
    votes = 0
    for channel, blocks in pages[page]["channels"].items():
        if channel == source:
            continue
        matches = []
        for block in blocks or []:
            if not block.get("box"):
                continue
            left, top, right, bottom = block["box"]
            # Keep evidence on the same line and in the same column as the labelled list.
            if (not .5 * height <= bottom - top <= 2 * height
                    or min(y2, bottom) - max(y1, top) < .65 * min(height, bottom - top)
                    or min(x2, right) - max(x1, left) < .75 * min(width, right - left)):
                continue
            other = _keyword_region_values(block.get("text"), label, allow_unlabelled=True)
            if len(other) == len(values):
                hits = sum(a == b for a, b in zip(key, _keyword_key(other)))
                if 3 * hits >= 2 * len(key):
                    matches.append(hits)
        votes += max(matches, default=0)
    return votes


def _printed_keyword_key(doc, finalists, pages, label):
    """Resolve a tie only when the text inside a labelled PDF crop matches a full candidate."""
    filename = os.path.join(os.path.dirname(ROOT), "uploads", doc + ".pdf")
    if not os.path.isfile(filename):
        return None
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return None
    keys = {_keyword_key(values) for values, _, _, _ in finalists}
    verified = set()
    seen = set()
    try:
        with closing(pdfium.PdfDocument(filename)) as pdf:
            for _, _, pno, box in finalists:
                if not box or pno >= len(pdf) or not (pages[pno].get("w") and pages[pno].get("h")):
                    continue
                region = (pno, tuple(box))
                if region in seen:
                    continue
                seen.add(region)
                with closing(pdf[pno]) as page, closing(page.get_textpage()) as text_page:
                    width, height = page.get_size()
                    sx, sy = width / pages[pno]["w"], height / pages[pno]["h"]
                    x1, y1, x2, y2 = box
                    value = text_page.get_text_bounded(left=x1 * sx - 2, right=x2 * sx + 2,
                                                       bottom=height - y2 * sy - 2, top=height - y1 * sy + 2)
                key = _keyword_key(_keyword_region_values(value, label))
                if key in keys:
                    verified.add(key)
    except (OSError, ValueError, pdfium.PdfiumError):
        return None
    return next(iter(verified)) if len(verified) == 1 else None


def channel_keywords(doc, english=False):
    pages = _keyword_pages(doc)
    candidates = _channel_keyword_candidates(doc, english, pages=pages, located=True)
    if not candidates:
        return []
    frequencies = collections.Counter(key for values, _, _, _ in candidates for key in _keyword_key(values))

    def candidate_score(v):
        bad = sum(bool(len(x) > 45 or re.search(r"본고|본\s*연구|하였다|다\.|살았다$|수행한\s*결과|[가-힣][A-Za-z]+[가-힣]|주\s*제\s*어|키\s*워\s*드", x)) for x in v)
        # 同样干净时按分隔符完整切分（不能为了票数高而漏掉末尾关键词）。
        return -bad, len(v), sum(frequencies[key] for key in _keyword_key(v))

    scores = [candidate_score(values) for values, _, _, _ in candidates]
    top = max(scores)
    finalists = [candidate for score, candidate in zip(scores, candidates) if score == top]
    if len({_keyword_key(c[0]) for c in finalists}) == 1:
        return min((c[0] for c in finalists), key=lambda values: (max(map(len, values)), sum(map(len, values))))

    label = keyword_label(english)
    reviewed = max(finalists, key=lambda c: _keyword_row_votes(c, pages, label))
    printed = _printed_keyword_key(doc, finalists, pages, label)
    if printed is not None:
        return next(values for values, _, _, _ in finalists if _keyword_key(values) == printed)
    return reviewed[0]


def _hangul_syllable_plausibility(doc, token):
    """通用音节结构判据：各韩文音节在本文档 OCR 语料中的常见度均值。"""
    syls = re.findall(r"[가-힣]", token or "")
    if not syls:
        return 0
    corpus = [norm_spaces(t) for _, t in doc_channel_texts(doc)]
    return sum(min(5, sum(t.count(s) for t in corpus)) for s in syls) / len(syls)


def vote_keyword_variants(doc, current, english=False, extra_lists=()):
    """韩文汉字词异读按渠道数/出现次数/音节常见度择优；同票保持原读法。"""
    if not current or not re.search(r"[가-힣]", " ".join(current)):
        return current
    sources = [list(current)] + [list(v) for v in extra_lists]
    sources += [v for v, _ in _channel_keyword_candidates(doc, english)]
    slots = [collections.Counter() for _ in current]
    for vals in sources:
        for i, x in enumerate(vals):
            if i < len(current) and re.search(r"[가-힣]", x):
                slots[i][x] += 1

    def score(x):
        return (text_channel_support(doc, x, fold), text_occurrences(doc, x, fold),
                _hangul_syllable_plausibility(doc, x))

    out = []
    for i, x in enumerate(current):
        best = x
        if re.search(r"[가-힣]", x) and clean_keyword_values([x]):
            for y in slots[i]:
                if y == x or fold(y) == fold(x) or len(y) != len(x) or not clean_keyword_values([y]):
                    continue
                if difflib.SequenceMatcher(None, fold(x), fold(y)).ratio() < .6:
                    continue
                sy, sb = score(y), score(best)
                # 只处理低频、单渠道的 OCR 汉字词异读；高频常用词的分歧保持原读法。
                if max(text_occurrences(doc, x, fold), text_occurrences(doc, y, fold)) > 20:
                    continue
                if sy[0] >= 2 and sb[0] <= 1 and sy[:3] > sb[:3]:
                    best = y
        out.append(best)
    return out


def bracket_keywords(ps):
    for p in ps[:1]:
        for u in p["unified"]:
            text = clean(u.get("main_text")).strip("[]")
            if "/" not in text or not re.search(r"[가-힣]", text) or not re.search(r"[A-Za-z]", text):
                continue
            groups = re.split(r",\s*(?=[^,/]*[가-힣])", text, maxsplit=1)
            if len(groups) == 1:
                groups = re.split(r"/(?=[^/]*[가-힣])", text, maxsplit=1)
            if len(groups) == 2:
                en = [clean(x) for x in groups[0].split("/") if re.search(r"[A-Za-z]", x)]
                ko = [clean(x) for x in groups[1].split("/") if re.search(r"[가-힣]", x)]
            else:
                en, ko = [], []
                for item in text.split(","):
                    pair = item.split("/")
                    if len(pair) == 2 and re.search(r"[A-Za-z]", pair[0]) and re.search(r"[가-힣]", pair[1]):
                        en.append(clean(pair[0]))
                        ko.append(clean(pair[1]))
            if len(en) >= 2 and len(ko) >= 2:
                return ko, en
    return [], []


def affil_lines(text):
    lines = (text or "").splitlines()
    out = []
    for line in lines:
        if out and re.search(r"\b(?:Korea|Chungnam|Gyeongsang)\s*$", out[-1]) and re.match(r"^(?:Military\s+Academy|National\s+University|University|Institute|College)\b", line):
            out[-1] += " " + line.strip()
        elif out and re.search(r"\b(?:Electric|Department)\s*$", out[-1]) and re.match(r"^(?:Engineering|Kyungpook|National|University)\b", line):
            out[-1] += " " + line.strip()
        else:
            out.append(line)
    return out


# 学位/学历残片：不是机构，不能和机构并列输出，更不能把多行署名拼成一条。
DEGREE_ONLY = re.compile(
    r"^(?:[가-힣A-Za-z.\s]{1,30}?)(?:석사|박사|학사|M\.?S\.?|M\.?Sc\.?|Ph\.?D\.?"
    r"|Master|Doctor|Bachelor)(?:\s*\([^)]*\))?$", re.I)
INST_WORD = re.compile(
    r"대학교|대학원|대학|연구소|연구원|학과|학부|센터|협회|국방부|본부|팀"
    r"|University|Institute|College|Department|Center", re.I)


def dedupe_degree_variants(items):
    """多名作者同一机构各带学位残片时，只保留裸机构（学位不是机构）。"""
    groups = {}
    for x in items:
        parts = [p.strip() for p in x.split(",")]
        if (len(parts) == 2 and DEGREE_ONLY.match(parts[1]) and not INST_WORD.search(parts[1])
                and not re.search(r"교수|강사|연구원|소장|박사과정|석사과정", parts[0])):
            groups.setdefault(fold(parts[0]), []).append(x)
    replace = {}
    for key, vals in groups.items():
        if len(vals) >= 2:
            bare = vals[0].split(",", 1)[0].strip()
            for v in vals:
                replace[v] = bare
    if not replace:
        return items
    out = []
    for x in items:
        target = replace.get(x, x)
        if target not in out:
            out.append(target)
    return out


def collapse_degree_parts(aff):
    """把同一机构重复 + 多个学位残片折叠为单一机构名（通用规则，不按 doc 特判）。"""
    parts = [x.strip() for x in (aff or "").split(",")]
    if len(parts) < 2:
        return aff
    inst = [p for p in parts if INST_WORD.search(p) and not DEGREE_ONLY.match(p)]
    if len(inst) < 2:
        return aff
    kept = []
    for p in parts:
        if not p or DEGREE_ONLY.match(p) and not INST_WORD.search(p):
            continue
        if not any(fold(p) == fold(k) for k in kept):
            kept.append(p)
    return ", ".join(kept) if kept else aff


def strip_affiliation_contact(value):
    """机构项里的邮箱/空括号是对外联系方式，不是机构名的一部分。"""
    text = re.sub(r"\([^)]*@[^)]*\)", "", value or "")
    return re.sub(r"(?:E?-?mail\s*:\s*)?[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}", "", text,
                  flags=re.I).strip(" ,;()")


def merge_author_affiliations(affs, authors):
    """署名块每位作者都带机构时，affiliations 不应只留第一家。"""
    out = [x for x in (strip_affiliation_contact(a) for a in affs or []) if x]
    seen = {fold(x) for x in out}
    for author in authors or []:
        extra = strip_affiliation_contact((author or {}).get("affiliation") or "")
        if extra and fold(extra) not in seen:
            out.append(extra)
            seen.add(fold(extra))
    return out


def conservative_affiliations(doc, affs):
    """旧机构都有渠道证据时，不用无法独立识别/无证据的新串替换。"""
    old = prior_metadata(doc).get("affiliations") or []
    if not old or not affs:
        return affs

    old = [y for y in (strip_affiliation_contact(x) for x in old) if y]
    affs = [strip_affiliation_contact(x) for x in affs]
    if not old:
        return affs

    def supported(x):
        return text_channel_support(doc, x, fold) >= 1
    # 新机构若未被 front 词表收录但有稳定"机构, 部门"结构且多渠道有证据，
    # 不应被当作无法识别而回退到旧值（否则并列的 LIG 机构会被整条丢掉）。
    if (all(front._looks_affil(x) and supported(x) for x in old)
            and any(not recognized_affiliation(x) or not supported(x) for x in affs)):
        return old
    return affs


def affiliation_from_contact_notes(channels, authors):
    """Read an institution next to a marked author's email in a first-page note."""
    if len(authors) != 1:
        return []
    names = {}
    for channel, blocks in channels.items():
        for block in blocks:
            if block.get("cat") != "Footnote":
                continue
            for raw in (block.get("text") or "").splitlines():
                line = raw.replace("\x00", " ").strip()
                if not re.match(r"^[*∗†‡]{1,4}\s*", line):
                    continue
                if not re.search(r"[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}", line):
                    continue
                left = re.split(r"[|｜┃]", line, maxsplit=1)[0]
                match = re.match(
                    r"^[*∗†‡]+\s*([가-힣A-Za-z0-9· ]{2,32}(?:회계법인|법무법인|교통부|"
                    r"주식회사|대학교|연구원|연구소)|[가-힣A-Za-z0-9· ]{2,22}\(\s*(?:유|주)\s*\))(?=\s|,|，|$)",
                    left)
                if match:
                    label = match[1].strip()
                    names.setdefault(label, set()).add(channel)
    supported = [name for name, votes in names.items() if len(votes) >= 2]
    return supported if len(supported) == 1 else []


def extract_affiliations(p0, title, authors, doc):
    out = list(dict.fromkeys(a["affiliation"] for a in authors if a.get("affiliation") and looks_affil(a["affiliation"])))
    # 署名行里每位作者明确标注的机构是独立署名，不能被近形折叠误删。
    author_affs = {fold(a["affiliation"]) for a in authors
                   if a.get("affiliation") and looks_affil(a["affiliation"])}
    if not title:
        return out
    role = re.compile(r"\s*(?:초빙교수|겸임교수|객원교수|명예교수|특임교수|전임교수|부교수|조교수|교수|강사|총장|부총장|학장|선임연구원|책임연구원|전문연구원|전임강사|박사과정|석사과정|대학원생|제\s*\d+\s*저자|교신저자)\s*$")

    def add_line(line):
        if re.search(r"\*\*\s*(?:교신저자|제\s*\d+\s*저자)", line):
            parts = re.split(r"\*\*\s*(?=교신저자|제\s*\d+\s*저자)", line)
            for part in parts:
                add_line(part)
            return
        if re.search(r"[|｜┃]", line):
            for part in re.split(r"[|｜┃]", line):
                add_line(part)
            return
        superscript_parts = re.split(r"[,，]\s*(?=[¹²³⁴⁵⁶⁷⁸⁹]\s*[가-힣])", line)
        if len(superscript_parts) > 1 and re.match(r"\s*[¹²³⁴⁵⁶⁷⁸⁹]\s*[가-힣]", line):
            for part in superscript_parts:
                add_line(part.strip().lstrip("¹²³⁴⁵⁶⁷⁸⁹").lstrip())
            return
        indexed = [part.strip(" ¹²³⁴⁵⁶⁷⁸⁹") for part in re.split(r"[,，]\s*", line)]
        if len(indexed) > 1 and re.search(r"[¹²³⁴⁵⁶⁷⁸⁹]", line) and all(looks_affil(part) for part in indexed):
            for part in indexed:
                add_line(part)
            return
        line = clean(re.sub(r"<[^>]+>", "", line)).lstrip("*∗†‡¹²³⁴⁵⁶⁷⁸⁹●-:： ")
        # 上一姓名被 OCR 丢掉时（'(광운대학교)우경민**(육군사관학교)'）按名字后的括号切开。
        if re.search(r"\)\s*[가-힣]{2,4}[*†‡¹²³⁴⁵⁶⁷⁸⁹]*\(", line):
            for part in re.split(r"(?<=\))\s*(?=[가-힣]{2,4}[*†‡¹²³⁴⁵⁶⁷⁸⁹]*\()", line):
                add_line(part)
            return
        # '권은영*(광운대학교)우경민**(육군사관학교)'：韩文括号机构也要按署名锚点切开。
        anchors = list(re.finditer(r"[가-힣]{2,4}[*†‡¹²³⁴⁵⁶⁷⁸⁹]*\([^)]{2,40}\)", line))
        if len(anchors) >= 2:
            for i, m in enumerate(anchors):
                add_line(line[m.start():anchors[i + 1].start() if i + 1 < len(anchors) else len(line)])
            return
        # 投稿/修改日期前缀和正文句子都不是机构。
        line = re.sub(r"^(?:접수일|투고일|수정일|게재확정일|게재결정일)\s*\(?[^)]{0,60}\)?\s*[.,]?\s*", "", line)
        line = re.sub(r"(?:19|20)\d{2}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일\s*", "", line)
        if (not line or is_abstract(line) or is_keywords(line)
                or re.search(r"본고는|학위논문은|학위논문의|dissertation|thesis|제출됨", line, re.I)):
            return
        line = re.sub(r"\([^)]*@[^)]*\)", "", line)
        line = re.sub(r"(?:E?-?mail\s*:\s*)?[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}", "", line, flags=re.I).strip(" ,()")
        aff = role.sub("", line).strip(" ,·•")
        if not looks_affil(aff) and re.search(r"(?:교수|강사|연구원|연구소장|박사과정|석사과정|박사\s*수료)", aff):
            aff = re.split(r"(?:초빙교수|겸임교수|객원교수|명예교수|특임교수|전임교수|부교수|조교수|교수|전임강사|전임대우강의교수|강사|책임연구원|선임연구원|전문연구원|연구소장|박사과정|석사과정|박사\s*수료)", aff)[0].strip(" ,·•")
            if "," in aff and not looks_affil(aff.split(",")[0]):
                aff = aff.split(",", 1)[1].strip()
        aff = re.sub(r"^(?!한국\s|중국\s|일본\s)[가-힣]{2,4}(?<!대)[*†‡¹²³⁴⁵⁶⁷⁸⁹]*(?:\s*[·•]\s*[가-힣]{2,4}[*†‡¹²³⁴⁵⁶⁷⁸⁹]*)?\s+(?=.*(?:대학교|대학원|연구소|연구원|학과|학부|국방부))", "", aff)
        # 署名行残留在机构名前的人名/音译片段（'리우 커 대구가톨릭대학교' → '대구가톨릭대학교'）
        aff = re.sub(r"^(?!(?:한국|중국|일본|러시아|전)\s)(?:[가-힣]{1,4}(?<!대)\s+)+(?=[가-힣]{2,}(?:대학교|대학원|대학|연구소|연구원|학과|학부|센터)(?![가-힣]))", "", aff)
        # 机构前的署名残片（'水 李好, 서울대학교 국사학과 박사수료'）: 逗号前是
        # 1~4 字人名(可含星标/汉字), 逗号后才是机构时, 只保留机构部分。
        if re.search(r"[,，]", aff):
            head, tail = re.split(r"[,，]", aff, 1)
            if (re.fullmatch(r"[\s*∗†‡¹²³⁴⁵⁶⁷⁸⁹]*[一-鿿가-힣][一-鿿가-힣\s]{0,7}[\s*∗†‡¹²³⁴⁵⁶⁷⁸⁹]*", head)
                    and head.strip() not in ("한국", "중국", "일본", "러시아")
                    and looks_affil(tail.strip())):
                aff = tail.strip()
        if looks_affil(aff) and re.search(r"(?:박사|석사)\s*수료", aff):
            for part in re.split(r"(?<=\.)\s+", aff):
                part = role.sub("", part).strip(" ,·•")
                if looks_affil(part) and part not in out:
                    out.append(part)
            return
        if (looks_affil(aff) or re.search(r"협동과정$", aff)) and aff not in out:
            out.append(aff)

    for u in p0["unified"]:
        if u.get("type") in ("Page-header", "Page-number") or u["box"][1] < title["box"][3] - 3:
            continue
        for line in affil_lines(u.get("main_text")):
            add_line(line)
    path = os.path.join(ROOT, doc, "merged", "page_0.json")
    channels = {}
    if os.path.exists(path):
        channels = load(path).get("channels") or {}
        for ch in ("dots", "paddle", "mineru"):
            for b in channels.get(ch) or []:
                # 脚注常是作者机构的唯一来源（博士毕业生/교수署名），不能整块跳过；
                # 混入的纯英文对译串在后面的"已有韩文机构则丢弃 ASCII 机构"规则里清理。
                if b.get("cat") in ("Page-header", "Page-number") or (b.get("box") or [0, 0])[1] < title["box"][3] - 12:
                    continue
                for line in affil_lines(b.get("text")):
                    add_line(line)
    cleaned = []
    role_tail = re.compile(r"\s*(?:초빙교수|겸임교수|객원교수|명예교수|특임교수|전임교수|부교수|조교수|교수|전임강사|전임대우강의교수|강사|전임연구원|일반연구원|수석연구원|총장|부총장|학장|기획처장|처장|원장|실장|팀장|선임연구원|책임연구원|전문연구원|방문연구원|전임|초빙강의|박사과정|석사과정|대학원생|제\s*\d+\s*저자|교신저자|주저자)\s*$")
    for aff in out:
        aff = clean(aff).strip(" ,;|｜┃")
        aff = aff.strip("¹²³⁴⁵⁶⁷⁸⁹ ")
        if "\ufffd" in aff or is_non_affiliation(aff):
            continue
        # 学位残片/英文职称对译不是独立机构。
        if re.match(r"^(?:석사|박사|학사)\b", aff) and re.search(r"[A-Za-z]{4,}", aff):
            continue
        if len(aff) > 55 and re.search(r"\b(?:Researcher|Professor|Senior|Engineer|Center)\b", aff):
            continue
        aff = re.sub(r"^(?:X\s+|\$\s*\^\s*\{[^}]*\}\s*\$?\s*)", "", aff)
        aff = re.sub(r",\s*\.[A-Za-z]+$", "", aff)
        aff = re.sub(r"^(?:[가-힣]{2,4}[*†‡¹²³⁴⁵⁶⁷⁸⁹]+[·•]?){2,}\s+", "", aff)
        aff = re.sub(r"^(?:[*∗]+\s*)?(?:제\s*\d+\s*저자|교신저자|주저자)\s*[:：]?\s*", "", aff)
        for author in authors:
            for key in (author.get("name"), author.get("roman")):
                if key and aff.startswith(key) and len(aff) > len(key):
                    aff = aff[len(key):].lstrip(" *†‡¹²³⁴⁵⁶⁷⁸⁹,·•")
        aff = re.sub(r"^[A-Z][A-Za-z'-]+\s+[A-Z][A-Za-z'-]+\s+(?=[가-힣])", "", aff)
        aff = re.sub(r"^[\u3400-\u9fff\u2e80-\u2fff]{2,4}\s*,\s*", "", aff)
        m_paren = re.match(r"^[가-힣]{2,4}\(([^()]+)$", aff)
        if m_paren:
            aff = m_paren.group(1)
        if re.search(r"(?:대학교|대학원|학과|학부|연구소|센터).*\s+연구원$", aff):
            aff = re.sub(r"\s+연구원$", "", aff)
        aff = re.sub(r"(?<=과)\s+대학원$|(?:\s+박사)$", "", aff)
        aff = re.sub(r"[가-힣]{2,4}[*†‡¹²³⁴⁵⁶⁷⁸⁹]+$", "", aff).strip()
        aff = re.sub(r"\($", "", aff).strip()
        # '강원대학교 총장. 강원대학교 경영회계학부'：角色词后的第二机构是另一条
        # 署名，不能粘进第一机构；按"角色词 + 句号"切断并保留前置机构。
        aff = re.split(r"\s+(?:초빙교수|겸임교수|객원교수|명예교수|특임교수|전임교수|부교수|조교수|교수|강사|총장|부총장|학장|원장|실장|팀장|선임연구원|책임연구원|전문연구원|박사과정|석사과정)\s*[.．]\s*(?=[가-힣])", aff)[0].strip(" ,;().")
        previous = None
        while previous != aff:
            previous = aff
            aff = role_tail.sub("", aff).strip(" ,;().")
        aff = re.sub(r"(?<=과)\s+대학원$|(?:\s+박사)$", "", aff)
        if re.search(r"(?:대학교|대학원|학과|학부|연구소|센터).*\s+연구원$", aff):
            aff = re.sub(r"\s+연구원$", "", aff)
        if not aff or len(aff) > 120 or re.match(r"^[#\s]*(?:\d+|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+|IV|V|VI|IX|X)[.)]\s*", aff):
            continue
        if ROLE_ONLY.match(aff.strip()):
            continue
        if re.search(r"본고는|본\s*논문은|이\s*연구는|이러한\s|연구\s*결과|제시한다|필요성|분석하고|제출됨|학위논문은|학위논문의", aff):
            continue
        aff = re.sub(r"\s*(?:Professor|Research Engineer|Chief Research Engineer)\s*,?\s*", "", aff, flags=re.I).strip(" ,;")
        aff = re.sub(r"(?:부교수|조교수|교수)\s*,\s*현\s*", ", ", aff)
        aff = collapse_degree_parts(aff)
        parts = [x.strip() for x in aff.split(",")]
        if len(parts) > 1 and not looks_affil(parts[-1]) and len(parts[-1].split()) <= 3:
            parts = parts[:-1]
        if len(parts) < 2 or not all(looks_affil(x) for x in parts):
            parts = [aff]
        for part in parts:
            if part and part not in cleaned:
                cleaned.append(part)
    # 已有韩文机构时，混入的纯英文对译串（含脚注/署名行里的旧英文串）不再是独立机构。
    if any(re.search(r"[가-힣]", x) for x in cleaned):
        cleaned = [x for x in cleaned if re.search(r"[가-힣]", x)
                   or not re.search(r"(?:University|Institute|Department|College|Center|Research|Engineering|Systems)", x, re.I)]
    cleaned = dedupe_degree_variants(cleaned)
    # 连续的"机构 + 部门/团队"合并为一项（경북대학교 + 전기공학과 等）。
    merged = []
    for aff in cleaned:
        joined = (merged[-1] + ", " + aff) if merged else ""
        if (merged and fold(aff) not in fold(merged[-1])
                and re.search(r"(?:대학교|대학|과학기술원|기술원|연구원|연구소|회사|시스템|넥스원|사|부|Co\.?|Systems)$", merged[-1])
                and re.match(r"^[가-힣]{2,12}(?:과|학과|학부|팀|센터|본부|부|실)(?:[,，]|$)", aff)
                and aff_support(joined, p0, doc) >= 1):
            # 拼接串必须在至少一个 OCR 渠道原文中真实出现，避免把多作者机构拼成假串。
            merged[-1] = joined
        else:
            merged.append(aff)
    cleaned = merged
    # 机构与部门可能隔了其它渠道异读：再按" institution + 部门"补一次配对合并。
    final_merge = []
    consumed = set()
    for i, inst in enumerate(cleaned):
        if i in consumed:
            continue
        combined = inst
        for j in range(i + 1, len(cleaned)):
            if j in consumed:
                continue
            dept = cleaned[j]
            if (re.search(r"(?:대학교|대학|과학기술원|기술원|연구원|연구소)$", combined)
                    and re.match(r"^[가-힣]{2,12}(?:과|학과|학부|팀|센터|본부|부|실)(?:[,，]|$)", dept)
                    and aff_support(combined + ", " + dept, p0, doc) >= 1):
                combined += ", " + dept
                consumed.add(j)
        final_merge.append(combined)
    cleaned = final_merge
    result = []
    prior_kws = [fold(x) for x in (prior_metadata(doc).get("keywords") or [])]
    for aff in cleaned:
        fa = fold(aff)
        parts = [x.strip() for x in re.split(r"[,，]", aff) if x.strip()]
        if (len(parts) >= 2 and prior_kws
                and all(any(fold(p) in k or k in fold(p) for k in prior_kws if k) for p in parts)):
            continue  # 关键词行回显不是机构
        if any(fa == fold(x) for x in result):
            continue
        if any(fa != fold(x) and fa in fold(x) and fa[:3] == fold(x)[:3] for x in result):
            continue
        # 异读可能出现在首字之后（숭실/승실），不能只比较前三个字符。
        near = next((x for x in result if fa != fold(x) and abs(len(fa) - len(fold(x))) <= 2
                     and difflib.SequenceMatcher(None, fa, fold(x)).ratio() >= .78), None)
        if near:
            # 两个机构分别挂在署名区不同作者名下时是并列机构，不是同名的 OCR 异读。
            if fa in author_affs and fold(near) in author_affs:
                result.append(aff)
                continue
            # OCR 异读折叠：保留跨渠道出现次数更多的写法，而不是先出现的一边。
            if aff_support(aff, p0, doc) > aff_support(near, p0, doc):
                result[result.index(near)] = aff
            continue
        result.append(aff)
    return conservative_affiliations(doc, result or affiliation_from_contact_notes(channels, authors))


_KEYWORD_BYLINE = re.compile(
    r"\b[A-Z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){1,3}\s*\([^)]{0,70}\b"
    r"(?:University|Univ\.?|Institute|College|School|Department|Center|Academy|Seminary|Hospital|Research)\b"
    r"|Corresponding\s+Author|\b저자\s*:")


def keyword_dirty(vals):
    """散文/署名/多句污染算脏；英文多行结构完整的长关键词项不算脏。"""
    out = []
    for x in vals:
        if (_KEYWORD_BYLINE.search(x)
                or re.search(r"본고|본\s*연구|결과|하였다|다\.|살았다$|[가-힣][A-Za-z]+[가-힣]", x)
                or len(re.findall(r"\.\s+", x)) >= 2):
            out.append(True)
            continue
        if len(x) > 45:
            # 英文关键词行会被 OCR 折成多个词组，长度本身不是污染证据。
            words = x.split()
            complete_en = (len(words) >= 4 and re.match(r"^[A-Z][A-Za-z]", x)
                           and sum(w[:1].isupper() for w in words) >= .7 * len(words)
                           and not re.search(r"\([^)]*\b(?:University|Institute|College|School|Department)\b", x, re.I))
            out.append(not complete_en)
        else:
            out.append(False)
    return any(out)


def prefer_channel_keywords(primary, fallback, doc=None):
    if not primary:
        return fallback
    if not fallback:
        return primary
    if len(fallback) > len(primary):
        return fallback
    if keyword_dirty(primary) and len(fallback) <= len(primary) + 2 and sum(len(x) for x in fallback) < sum(len(x) for x in primary):
        return fallback
    return primary


def _restore_keyword_bullet(doc, values):
    """Remove only a detached label bullet confirmed by a second labelled reading."""
    audit = {"rule": "keyword_label_bullet_v1", "field": "keywords"}
    if len(values) < 2 or not re.match(r"^●\s+[가-힣]", values[0]):
        return values, dict(audit, reason="no_label_bullet")
    first = values[0][1:].lstrip()
    for index in range(2):
        path = os.path.join(ROOT, doc, "merged", f"page_{index}.json")
        if not os.path.isfile(path):
            continue
        channels = load(path).get("channels") or {}
        marked, corroborated = {}, {}
        for channel in ("dots", "paddle", "mineru"):
            for block in channels.get(channel) or []:
                for line in norm_spaces(block.get("text")).splitlines():
                    match = re.match(r"^\s*주제어(?:\s+(●|\$\\bullet\$)\s+|\s*)([^,，]+)[,，]", line)
                    if not match or fold(match[2]) != fold(first) or not block.get("box"):
                        continue
                    group = marked if match[1] == "●" else corroborated
                    group[channel] = {"box": block["box"], "line": line}
        if marked and corroborated.keys() - marked.keys():
            return [first] + values[1:], dict(audit, reason="matched", page=index + 1,
                                             before=values[0], after=first,
                                             channels={**corroborated, **marked})
    return values, dict(audit, reason="no_independent_label")


def _restore_keyword_boundary(doc, values, authors):
    """Require two independent first-page keyword/byline pairs before trimming."""
    audit = {"rule": "keyword_byline_v1", "field": "keywords", "page": 1}
    if len(values) < 2:
        return values, dict(audit, reason="short_list")
    last = values[-1]
    names = {fold(a.get("name")) for a in authors if a.get("page", 1) == 1}
    names = {n for n in names if re.fullmatch(r"[가-힣]{2,5}", n) and n in fold(last)[1:]}
    if not names:
        return values, dict(audit, reason="no_author_suffix")
    byline_start = re.compile(r"(?:" + "|".join(r"\s*".join(n) for n in sorted(names)) + r")[\s*·•,]")
    path = os.path.join(ROOT, doc, "merged", "page_0.json")
    if not os.path.isfile(path):
        return values, dict(audit, reason="no_front_page")
    page = load(path)
    height = page.get("h") or 0
    if height <= 0:
        return values, dict(audit, reason="no_geometry")
    votes = collections.defaultdict(dict)
    candidates = _channel_keyword_candidates(doc, pages=[page], located=True)
    for terms, channel, _, box in candidates:
        if not box or len(terms) != len(values):
            continue
        # Earlier OCR variants do not change the boundary. Require at least half of the preceding terms, normally two or more.
        anchors = zip(_keyword_key(terms[:-1]), _keyword_key(values[:-1]))
        if sum(a == b for a, b in anchors) < min(len(values) - 1, max(2, len(values) // 2)):
            continue
        key = fold(terms[-1])
        if not key or not fold(last).startswith(key):
            continue
        suffix = fold(last)[len(key):].replace("*", "")
        if not any(suffix.startswith(n) and len(suffix) >= len(n) + 2 for n in names):
            continue
        for block in page["channels"][channel]:
            upper = block.get("box")
            if not upper or upper[3] + .2 * height > box[1]:
                continue
            for line in (block.get("text") or "").splitlines():
                if (fold(line).replace("*", "") == suffix
                        and byline_start.match(line.strip())):
                    votes[key][channel] = {"keyword_box": box, "byline_box": upper, "line": line}
    if len(votes) != 1 or len(next(iter(votes.values()))) < 2:
        return values, dict(audit, reason="conflicting_or_insufficient_pairs")
    key, evidence = next(iter(votes.items()))
    # Keep the original spelling and spacing of every surviving term.
    end = list(re.finditer(r"[^\s\uf613]", last))[len(key) - 1].end()
    restored = last[:end]
    return values[:-1] + [restored], dict(audit, reason="matched", channels=evidence,
                                         before=last, after=restored)


def _drop_keyword_subtitle(doc, values, subtitle):
    """Restore a keyword when unified attached a confirmed front-page subtitle."""
    if not values or not subtitle or not values[-1].endswith(subtitle):
        return values
    last = values[-1][:-len(subtitle)].strip()
    if not last:
        return values
    expected = [fold(x) for x in values[:-1]] + [fold(last)]
    votes = {ch for terms, ch in _channel_keyword_candidates(doc)
             if [fold(x) for x in terms] == expected}
    return values[:-1] + [last] if len(votes) >= 2 else values


def template_for_fingerprint(key):
    """Select a layout template by its actual fingerprint, never by dataset-local rank."""
    template_dir = os.path.join(HERE, "templates")
    for name in sorted(os.listdir(template_dir)):
        if not re.fullmatch(r"C\d+\.json", name):
            continue
        with open(os.path.join(template_dir, name), encoding="utf-8") as f:
            candidate = json.load(f)
        if tuple(candidate.get("fingerprint_key") or ()) == tuple(key):
            return candidate
    return None


# --- 尾页英文署名证据（作者列表确定后的只读后处理，OD-05） ---
# 只认"可信英文题名 -> 摘要正文"之间的整行署名结构；不猜罗马化、不按文档 ID 特判。
_TAIL_ORG = re.compile(
    r"\b(?:University|College|Institute|Department|School|Center|Centre|Laboratory|Academy|"
    r"Hospital|Agency|Ministry|Faculty|Programme|Program|Professor|Researcher|Lecturer|"
    r"Associate|Assistant|Emeritus|Visiting|Corresponding|Author|Studies|Journal|Review|"
    r"Society|Education|Dissertation|Thesis|"
    r"대학교|대학원|대학|연구소|연구원|학과|학부|센터|협회|병원|재단)\b", re.I)
_TAIL_STOP = re.compile(
    r"^\s*(?:<[^>]*>\s*)?(?:abstract|keywords?|key[\s-]*words?|references?|"
    r"참고문헌|주제어|키워드|핵심어)\b", re.I)
_TAIL_PROSE = re.compile(
    r"^\s*(?:This|The|In|We|Our|Using|Based|Results|Findings|Methods|Conclusion|Overall)\b", re.I)
_TAIL_NAME_COMMA = re.compile(r"([A-Z][A-Za-z'’.\-]{1,30})\s*,\s*([A-Z][A-Za-z'’.\- ]{1,49}?)\s*")
_TAIL_NAME_TOKEN = re.compile(r"[A-Z][A-Za-z'’.\-]*")


# LaTeX / HTML 上标与星标。刻意不剥「姓名尾部裸数字编号」(60) / 2))：
# byline_formats.json 的反例 "Yunseong Chun60)*" 必须被拒绝，裸数字编号
# 只在 LaTeX 形态 ^{6)} 或 <sup>1)</sup> 内剥离。
_TAIL_MARKUP = re.compile(
    r"\$\s*\^\s*\{[^}]*\}\s*\$"
    r"|<sup[^>]*>.*?</sup>|<sub[^>]*>.*?</sub>"
    r"|</?(?:sup|sub)[^>]*>"
    r"|\^\s*\{?\s*[\*\u2020\u2021\u00b9\u00b2\u00b3\u2070-\u2079\u2080-\u2089\d]+\)?\s*\}?"
    r"|[\*\u2020\u2021\u00b9\u00b2\u00b3\u2070-\u2079\u2080-\u2089]+",
    re.I | re.S)

# 学位 / 角色后缀（只作旁证，绝不写入 roman）。
# "Ph. D." 中间常带空格，故用 Ph\.?\s*D 一并覆盖 Ph.D / Ph. D. / PhD 三种写法。
_TAIL_ROLE = re.compile(
    r"\b(?:B\.H\.Sc|M\.S|Ph\.?\s*D|PhD|B\.Sc|M\.A|O\.T)\b\.?"
    r"|\b(?:Corresponding|First|Primary|Secondary)\s+Author\b", re.I)

# bind 层二次闸门专用「学位 / 角色 / 机构残留」词表。_TAIL_ROLE 只在解析阶段
# 剥后缀，bind 拿到 names 之后必须再判一次，避免 Master's course /
# Ph. D. Candidate / The Doctor's Course / Research Fellow 被当成姓名回填。
# Foundation 用于拦住 "Lee, Chul Peace Foundation" 这类旧版机构误抽。
_TAIL_ROLE_WORD = re.compile(
    r"\b(?:master'?s?|doctor'?s?|doctoral|course|ph\.?\s*d|phd|"
    r"candidate|fellow|lecturer|professor|teacher|researcher|counselor|"
    r"foundation)\b"
    r"|\b(?:corresponding|first|primary|secondary)\s+author\b", re.I)

# 独立机构行（拆行版式里姓名行之后的那一块）。
_TAIL_ORG_LINE = re.compile(
    r"^(?:Department|College|School|Institute|Center|Centre|Research|Faculty|"
    r"Graduate\s+School|Univ\.?|University)\b", re.I)

# 题名词闸门：沿用 extract.roman_byline_text / metapy.abs._roman_byline_lead
# 的词表，再加 PDF 里常见的题名尾缀。
_TAIL_TITLE_WORDS = re.compile(
    r"\b(?:study|analysis|review|research|model|system|framework|method|"
    r"approach|comparison|application|evaluation|strategy|policy|effects?|"
    r"development|implementation|optimization|introduction|architecture|"
    r"detection|classification|visualization|techniques?|perspectives?)\b", re.I)

# 反例闸门：参考文献题录 / 声明句 / 邮箱 / 韩文角色 / 数字脚注粘连。
_TAIL_REJECT = re.compile(
    r"(?:19|20)\d{2}\.\s*\d{1,2}\.\s*\d{1,2}"
    r"|\.\s*(?:19|20)\d{2}\."
    r"|(?:19|20)\d{2}[.,]\s*[\"\u201c]"
    r"|\bpp?\.|\bet\s+al\.|\bdoi\b|\bVol\.?\s*\d|https?://"
    r"|\d+\(\d+\)\s*:\s*\d+\s*[-\u2013]\s*\d+"
    r"|\bReferences?\b|\uc81c[1-9]?\uc800\uc790|\uad50\uc2e0\uc800\uc790"
    r"|\uc8fc\uc800\uc790|\ubc15\uc0ac\ud559\uc704|\ub17c\ubb38\s*\uc81c\ubaa9"
    r"|\ud3a0\ub85c\uc6b0\uc2ed|\ubc15\uc0ac\s*\uc218\ub8cc|\ucc38\uace0\ubb38\ud5cc|\u300e"
    r"|@[\w.\-]+\.[a-z]{2,}"
    r"|\bis\s+a\s+(?:Ph\.?D|PhD|Master'?s?|Researcher|Professor|Lecturer)\b"
    r"|research\s+interests?|\uc5f0\uad6c\s*\uad00\uc2ec|\ubcf8\s*\ub17c\ubb38\uc740", re.I)

# 首页韩英双语署名行的韩文 lead：韩文姓名 + 上标标记 + 分隔点。
_TAIL_KO_LEAD = re.compile(
    r"^[\uac00-\ud7a3]{2,5}\s*"
    r"(?:<sup[^>]*>.*?</sup>|<sub[^>]*>.*?</sub>|\$\s*\^\s*\{[^}]*\}\s*\$"
    r"|\^\s*\{?[^}]*\}?|[\*\u2020\u2021\u00b9\u00b2\u00b3\u2070-\u2079\d)\s])*"
    r"[\u00b7\u2219\u2022\u22c5\u2024\u30fb,]?\s*", re.U | re.S)

# 姓名 token：允许名小写开头 (Oh hyunhee) / camelCase (Liu XiaoHan)。
_TAIL_NAME_LOOSE = re.compile(r"[A-Za-z][A-Za-z'.\-\u2019]*")

# 结构锚头：Abstract / Keywords（含 <Abstract>、【ABSTRACT】、Key Words）。
_TAIL_ANCHOR = re.compile(
    r"^\s*(?:<[^>]*>\s*|[*\u25a0\u25cf\u25aa\u25c6\u203b\u2759\u2503|\s]*)?"
    r"(?:abstract|key[\s-]*words?|keywords?|\ucd08\ub85d|\uc8fc\uc81c\uc5b4"
    r"|\ud0a4\uc6cc\ub4dc|\ud575\uc2ec\uc5b4)\b", re.I)

def _tail_strip_markup(s):
    """去 LaTeX/HTML 上标、星标、角色括号、学位后缀；保留逗号姓名形态。"""
    value = norm_spaces(s or "")
    value = re.sub(r"\s*\((?:Corresponding|First|Primary|Secondary)\s+Author[^)]*\)",
                   " ", value, flags=re.I)
    value = _TAIL_MARKUP.sub(" ", value)
    value = _TAIL_ROLE.sub(" ", value)
    value = re.sub(r"\s*\(\s*\)", " ", value)
    value = re.sub(r"\s*,\s*,", ",", value)
    value = re.sub(r"\s+,", ",", value)
    value = re.sub(r"\s*,\s*$", "", value)
    return re.sub(r"\s+", " ", value).strip(" ,\u00b7\u2219\u2022\u22c5;|")


def _tail_strip_korean_lead(s):
    """首页韩英双语行：剥掉韩文姓名+上标段与行尾韩文机构，只留拉丁署名。"""
    value = norm_spaces(s or "").strip()
    if not re.search(r"[\uac00-\ud7a3]", value):
        return value
    prev = None
    while prev != value:
        prev = value
        m = _TAIL_KO_LEAD.match(value)
        if m and m.end() > 0 and re.search(r"[A-Za-z]", value[m.end():]):
            value = value[m.end():].strip()
    ko = re.search(r"[\uac00-\ud7a3]", value)
    if ko and re.search(r"[A-Za-z]", value[:ko.start()]):
        value = value[:ko.start()].strip(" ,\u00b7\u2219\u2022\u22c5;|")
    return value.strip()


def _tail_multi_comma(s):
    """逗号串是「多人 First Last」而非「Last, First」时为真。"""
    if "," not in s:
        return False
    parts = [x.strip() for x in s.split(",") if x.strip()]
    if len(parts) < 2:
        return False
    return all(len(x.split()) >= 2
               and re.fullmatch(r"[A-Z][A-Za-z'.\-\u2019 ]+", x)
               and not _TAIL_ORG.search(x)
               for x in parts)


def _tail_byline_shape(s):
    """结构锚用：一个块看起来是罗马署名（含首页韩英双语行）。"""
    value = norm_spaces(s or "").strip()
    if not value or len(value) > 260 or _TAIL_REJECT.search(value) \
            or _TAIL_TITLE_WORDS.search(value):
        return False
    latin = _tail_strip_korean_lead(value)
    latin = _tail_strip_markup(latin)
    return bool(tail_roman_names(latin, allow_caps=True)) or roman_byline_text(latin)


def _tail_bad_roman(name):
    """bind 二次闸门：任何题名词/机构/声明/引文/韩文残留都不写 roman。"""
    s = (name or "").strip()
    return (not s or len(s) > 90 or bool(_TAIL_TITLE_WORDS.search(s))
            or bool(_TAIL_REJECT.search(s)) or bool(_TAIL_ORG.search(s))
            or bool(_TAIL_ROLE_WORD.search(s))
            or bool(re.search(r"[\uac00-\ud7a3]", s)))


def _tail_structural_title(units, title_u):
    """与 tail_abstract_title_context(:1307) 同构，但允许 Keywords 锚与跨块署名。

    严格顺序：独立 Section-header 英题 -> [至多 1 个题名续行] -> 罗马署名块
    -> 连续署名/机构块 -> Abstract/Keywords 锚。返回 (byline_i, anchor_i)，
    否则 None。锚必须在署名「之后」：这正是
    test_unmatched_english_title_not_bound 不会被误命中的原因（该用例的
    Abstract 头在英题之前，署名之后只有摘要正文）。
    """
    idx = next((k for k, u in enumerate(units)
                if u.get("uid") == title_u.get("uid")), None)
    if idx is None or title_u.get("type") != "Section-header":
        return None
    head = norm_spaces(title_u.get("main_text") or "")
    if re.search(r"[\uac00-\ud7a3]", head) or roman_byline_text(head.strip()):
        return None
    byline_i = None
    for k in range(idx + 1, min(idx + 3, len(units))):
        u = units[k]
        if u.get("type") in ("Page-header", "Page-footer", "Page-number", "Footnote"):
            continue
        t = norm_spaces(u.get("main_text") or "")
        if _tail_byline_shape(t):
            byline_i = k
            break
        if u.get("type") == "Section-header" or _TAIL_ANCHOR.match(t):
            return None
        if len(t) >= 70 and _TAIL_PROSE.match(t):
            return None
    if byline_i is None:
        return None
    for k in range(byline_i + 1, min(byline_i + 4, len(units))):
        u = units[k]
        if u.get("type") in ("Page-header", "Page-footer", "Page-number", "Footnote"):
            continue
        t = norm_spaces(u.get("main_text") or "")
        if _TAIL_ANCHOR.match(t) or is_abstract(t) or is_keywords(t):
            return byline_i, k
        if _tail_byline_shape(t) or _TAIL_ORG_LINE.match(t):
            continue
        return None
    return None

def _tail_name_surname(name):
    """仅用于歧义检测：逗号形取姓，空格形取末词；不做任何罗马化。"""
    return (name.split(",", 1)[0] if "," in name else name.split()[-1]).strip().casefold()


def _tail_first_surname_aligned(authors, names):
    """首位姓氏对齐守卫：authors[0] 的韩姓可判定时，首个 roman 姓名任一
    token（小写、按非字母切分）须命中该姓的允许变体；姓氏不可判定则放行。"""
    if not authors or not names:
        return True
    variants = _tail_surname_variants((authors[0] or {}).get("name"))
    if not variants:
        return True                      # 外文姓名 / 法号 / 无法判定 -> 不拦
    tokens = [t for t in re.split(r"[^a-z]+", (names[0] or "").lower()) if t]
    return any(t in variants for t in tokens)


def tail_roman_names(line, allow_caps=False):
    """整行拉丁署名 -> [原文拼写, ...]；含机构/正文/引文/题名则整行弃权。

    allow_caps 只在结构锚已命中的路径为 True，允许全大写印刷姓名
    (KIM MINJEONG / FENG SHUANGYI)；fold 旧路径保持原大小写判据。
    """
    s = norm_spaces(line or "").strip()
    s = re.sub(r"^[*#\u25cf\u25cb\u2022\u25aa\u203b\s]+", "", s)
    if not s or len(s) > 260:
        return []
    if _TAIL_REJECT.search(s) or _TAIL_TITLE_WORDS.search(s):
        return []
    s = _tail_strip_markup(s)
    if not s:
        return []
    # 拆行：姓名行 "(Lecturer," 的括号在下一块才闭合，本行只保留姓名段。
    s = re.sub(r"\s*\([^)]*$", "", s).strip(" ,;.")
    if not s:
        return []
    # 同一块内多组 "Name (Inst) Name (Inst)"：只取每组姓名，机构段丢弃。
    groups = []
    for m in re.finditer(r"([A-Z][A-Za-z'.,\-\u2019 ]{2,60}?)\s*\(([^()]{2,120})\)", s):
        if _TAIL_ORG.search(m.group(2)) or _TAIL_ROLE.search(m.group(2)):
            groups.append(m.group(1).strip(" ,\u00b7\u2219\u2022\u22c5;"))
    if len(groups) >= 2:
        s = "\u00b7".join(groups)
    # 尾部闭合括号机构、逗号机构从句、竖线机构一律剥离，不进 roman。
    while True:
        m = re.search(r"\s*\(([^()]{2,120})\)\s*$", s)
        if not (m and (_TAIL_ORG.search(m.group(1)) or _TAIL_ROLE.search(m.group(1)))):
            break
        s = s[:m.start()].strip()
    segments = [x.strip() for x in re.split(r"[|\uff5c\u2503]", s) if x.strip()]
    s = segments[0] if segments else s
    while True:
        m = re.search(r",\s*([^,]*)$", s)
        if not (m and (_TAIL_ORG.search(m.group(1)) or _TAIL_ROLE.search(m.group(1)))):
            break
        s = s[:m.start()]
    s = re.sub(r"\s*[\*\u2020\u2021\u00b9\u00b2\u00b3\u2070-\u2079]+\s*$", "", s).strip(" ,;.")
    if not s or re.search(r"[\uac00-\ud7a3]", s):
        return []
    split_re = MID_DOTS + r"|\u2219|/|\s*&\s*"
    if _tail_multi_comma(s):
        split_re += r"|\s*[,;]\s*"
    names = []
    for part in re.split(split_re, s):
        part = re.sub(r"\s*[\*\u2020\u2021\u00b9\u00b2\u00b3\u2070-\u2079]+\s*$", "",
                      part).strip(" ,;.")
        if not part or _TAIL_ORG.search(part) or _TAIL_REJECT.search(part) \
                or _TAIL_TITLE_WORDS.search(part):
            return []
        if "," in part:
            m = _TAIL_NAME_COMMA.fullmatch(part)
            if not m:
                return []
            if not re.search(r"[a-z]", m.group(2)) and not (
                    allow_caps and re.fullmatch(r"[A-Z][A-Z'.\-\u2019 ]{1,49}", m.group(2))):
                return []
        else:
            tokens = part.split()
            if not 2 <= len(tokens) <= 3 or not all(_TAIL_NAME_LOOSE.fullmatch(t) for t in tokens):
                return []
            if not tokens[0][:1].isupper():
                return []
            if not any(re.search(r"[a-z]", t[1:]) for t in tokens):
                if not (allow_caps and all(re.fullmatch(r"[A-Z][A-Z'\-\u2019]{1,20}", t)
                                           for t in tokens)):
                    return []
            # 裸 "Online Platforms" 这类普通名词短语：fold 路径仍拒绝；
            # 结构锚路径(allow_caps)与含 ROMAN_SURNAMES / camelCase / 小写名的放行。
            if (len(tokens) == 2 and not allow_caps
                    and not any(t[:1].islower() or re.search(r"[a-z][A-Z]", t)
                                for t in tokens[1:])
                    and not any(t.strip(".").casefold() in ROMAN_SURNAMES for t in tokens)):
                return []
        names.append(part)
    return names

def _tail_legacy_names(line):
    """改动前 tail_roman_names() 的逐行口径（只读复刻）。

    仅供「首个命中署名行」保守 fallback 使用：先剥尾部括号/逗号机构与竖线，
    再按 [A-Z] 开头的 2~3 token 解析；不含补丁新增的上标/全大写放宽。
    """
    s = norm_spaces(line or "").strip()
    s = re.sub(r"^[*#\u25cf\u25cb\u2022\u25aa\u203b\s]+", "", s)
    if not s or len(s) > 160:
        return []
    while True:
        m = re.search(r"\s*\(([^()]{2,120})\)\s*$", s)
        if not (m and _TAIL_ORG.search(m.group(1))):
            break
        s = s[:m.start()].strip()
    segments = [x.strip() for x in re.split(r"[|\uff5c\u2503]", s) if x.strip()]
    s = segments[0] if segments else s
    while True:
        m = re.search(r",\s*([^,]*)$", s)
        if not (m and _TAIL_ORG.search(m.group(1))):
            break
        s = s[:m.start()]
    s = re.sub(r"\s*[*\u2020\u2021\u00b9\u00b2\u00b3\u2070-\u2079]+\s*$", "", s).strip(" ,;.")
    if not s or re.search(r"[\uac00-\ud7a3]", s):
        return []
    names = []
    for part in re.split(MID_DOTS + r"|\u2219", s):
        part = re.sub(r"\s*[*\u2020\u2021\u00b9\u00b2\u00b3\u2070-\u2079]+\s*$", "",
                      part).strip(" ,;.")
        if not part or _TAIL_ORG.search(part):
            return []
        if "," in part:
            m = _TAIL_NAME_COMMA.fullmatch(part)
            if not m or not re.search(r"[a-z]", m.group(2)):
                return []
        else:
            tokens = part.split()
            if not 2 <= len(tokens) <= 3 or not all(_TAIL_NAME_TOKEN.fullmatch(t) for t in tokens):
                return []
            if not any(re.search(r"[a-z]", t[1:]) for t in tokens):
                return []
        names.append(part)
    return names


def _tail_legacy_evidence(ps, title_en):
    """改动前 fold 路径的保守复刻：首个命中署名行即返回（等价于旧版行为）。

    仅在补丁的跨行聚合扫描完全未命中、或需要 first_names 保守回填时调用；
    返回带 legacy=True 的锚点，names/first_names 均为该首行单独解析结果。
    """
    val = (title_en or {}).get("value")
    if not val or re.search(r"[\uac00-\ud7a3]", val) or len(re.findall(r"[A-Za-z]", val)) < 12:
        return None
    key = title_fold(val)
    base_val = re.split(r"\s+[-\u2013]\s+", val, maxsplit=1)[0].strip()
    keys = {k for k in (key, title_fold(base_val)) if k}
    if not keys:
        return None
    for p in sorted(ps or [], key=lambda z: z.get("page") or 0):
        if int(p.get("page") or 0) <= 1:
            continue
        units = p.get("unified") or []
        h, w = float(p.get("h") or 1), float(p.get("w") or 1)
        for title_u in units:
            text = norm_spaces(title_u.get("main_text") or "")
            if (not text or re.search(r"[\uac00-\ud7a3]", text)
                    or title_u.get("type") not in ("Section-header", "Text")):
                continue
            raw_lines = [x for x in text.splitlines() if x.strip()]
            matched_lines = set()
            for start in range(len(raw_lines)):
                for end in range(start, len(raw_lines)):
                    folded = title_fold(" ".join(raw_lines[start:end + 1]))
                    if any(folded == k or (folded.startswith(k) and len(folded) - len(k) <= 20)
                           for k in keys):
                        matched_lines.update(range(start, end + 1))
            if not matched_lines:
                continue
            box = title_u.get("box") or [0, 0, 0, 0]
            lines = [(x, title_u) for i, x in enumerate(raw_lines) if i not in matched_lines]
            for u in units:
                if (u is title_u or u.get("type") in
                        ("Page-header", "Page-footer", "Page-number")):
                    continue
                ub = u.get("box") or [0, 0, 0, 0]
                if not (box[3] - 4 <= ub[1] <= box[3] + .35 * h):
                    continue
                if not (ub[2] > box[0] - .12 * w and ub[0] < box[2] + .12 * w):
                    continue
                for line in (norm_spaces(u.get("main_text") or "")).splitlines():
                    lines.append((line, u))
            for line, u in sorted(lines, key=lambda z: ((z[1].get("box") or [0])[1],
                                                         (z[1].get("box") or [0, 0])[0])):
                s = norm_spaces(line).strip()
                if not s:
                    continue
                if _TAIL_STOP.match(s) or (len(s) >= 70 and _TAIL_PROSE.match(s)):
                    break
                names = _tail_legacy_names(s)
                if names:
                    return {"line": s, "uid": u.get("uid"), "box": u.get("box"),
                            "page": int(p.get("page") or 0),
                            "title_uid": title_u.get("uid"),
                            "names": names, "first_names": list(names),
                            "legacy": True}
    return None


def tail_byline_evidence(ps, title_en):
    """在英文题名与 Abstract/Keywords 之间找署名行，返回原文锚点。

    两种题名锚共用同一套版面扫描与守卫：
      fold      — 尾页印刷英题与 title_en 折值一致（原行为、优先、page>1）；
      structure — 独立 Section-header 英题块 -> 紧邻罗马署名 -> Abstract/Keywords
                  （首页韩英双语署名区 + 尾页英题与 title_en 异写），与
                  tail_abstract_title_context(:1307) 同构。
    首页强制只走 structure；命中 evidence 含 uid/page/box/line/title_uid/names。
    """
    val = (title_en or {}).get("value")
    if not val or re.search(r"[\uac00-\ud7a3]", val) or len(re.findall(r"[A-Za-z]", val)) < 12:
        return None
    key = title_fold(val)
    base_val = re.split(r"\s+[-\u2013]\s+", val, maxsplit=1)[0].strip()
    keys = {k for k in (key, title_fold(base_val)) if k}
    if not keys:
        return None
    for p in sorted(ps or [], key=lambda z: z.get("page") or 0):
        page_no = int(p.get("page") or 0)
        front_page = page_no <= 1
        units = p.get("unified") or []
        if not units:
            continue
        h, w = float(p.get("h") or 1), float(p.get("w") or 1)
        for title_u in units:
            text = norm_spaces(title_u.get("main_text") or "")
            if (not text or re.search(r"[\uac00-\ud7a3]", text)
                    or title_u.get("type") not in ("Section-header", "Text")):
                continue
            raw_lines = [x for x in text.splitlines() if x.strip()]
            matched_lines = set()
            for start in range(len(raw_lines)):
                for end in range(start, len(raw_lines)):
                    folded = title_fold(" ".join(raw_lines[start:end + 1]))
                    if any(folded == k or (folded.startswith(k) and len(folded) - len(k) <= 20)
                           for k in keys):
                        matched_lines.update(range(start, end + 1))
            mode = "fold" if (matched_lines and not front_page) else None
            span = None
            if mode is None and title_u.get("type") == "Section-header":
                span = _tail_structural_title(units, title_u)
                if span:
                    mode = "structure"
                    matched_lines = set(range(len(raw_lines)))
            if mode is None:
                continue
            if mode == "structure":
                ordered = [(ln, u) for u in units[span[0]:span[1]]
                           if u.get("type") not in
                           ("Page-header", "Page-footer", "Page-number", "Footnote")
                           for ln in (norm_spaces(u.get("main_text") or "")).splitlines()]
            else:
                box = title_u.get("box") or [0, 0, 0, 0]
                lines = [(x, title_u) for i, x in enumerate(raw_lines) if i not in matched_lines]
                for u in units:
                    if (u is title_u or u.get("type") in
                            ("Page-header", "Page-footer", "Page-number", "Footnote")):
                        continue
                    ub = u.get("box") or [0, 0, 0, 0]
                    if not (box[3] - 4 <= ub[1] <= box[3] + .35 * h):
                        continue
                    if not (ub[2] > box[0] - .12 * w and ub[0] < box[2] + .12 * w):
                        continue
                    for line in (norm_spaces(u.get("main_text") or "")).splitlines():
                        lines.append((line, u))
                ordered = sorted(lines, key=lambda z: ((z[1].get("box") or [0])[1],
                                                       (z[1].get("box") or [0, 0])[0]))
            allow_caps = mode == "structure" or front_page
            names, hit = [], None
            first_line_names, parsed_lines = [], 0
            for line, u in ordered:
                s = norm_spaces(line).strip()
                if not s:
                    continue
                if _TAIL_STOP.match(s) or (len(s) >= 70 and _TAIL_PROSE.match(s)):
                    break
                if _TAIL_TITLE_WORDS.search(s) or _TAIL_REJECT.search(s):
                    if hit is not None and (_TAIL_ORG_LINE.match(s) or _TAIL_ORG.search(s)):
                        continue
                    break
                cand = _tail_strip_korean_lead(s) if front_page else s
                parsed = tail_roman_names(cand, allow_caps=allow_caps)
                if parsed:
                    if hit is None:
                        hit = {"line": s, "uid": u.get("uid"), "box": u.get("box"),
                               "page": page_no, "title_uid": title_u.get("uid")}
                        first_line_names = list(parsed)
                    parsed_lines += 1
                    names.extend(parsed)
                    continue
                if hit is not None:
                    # 署名区已开始：拆行机构行可跳过，其它内容一律结束聚合。
                    if (_TAIL_ORG_LINE.match(s) or _TAIL_ORG.search(s)
                            or re.match(r"^\s*\(", s)):
                        continue
                    break
            if hit and names:
                # first_names = 首个命中署名行单独解析出的姓名（等价于改动前
                # tail_byline_evidence 命中首行即 return 的单名口径）。发生跨行
                # 聚合时优先取旧版整页首命中行，避免把首位作者换成新版因上标
                # 剥离而先命中的另一位作者。
                first_names = first_line_names
                if parsed_lines > 1:
                    legacy = _tail_legacy_evidence(ps, title_en)
                    if legacy and legacy.get("names"):
                        first_names = legacy["names"]
                hit["names"] = names
                hit["first_names"] = first_names
                return hit
    # 补丁聚合扫描整轮未命中（结构锚/fold 均失败）时，退回旧版单名 fold 扫描，
    # 让改动前已正确的 roman 不因放宽的解析闸门而丢失。
    legacy = _tail_legacy_evidence(ps, title_en)
    if legacy and legacy.get("names"):
        return legacy
    return None

# 只在有印刷英题锚点且两路独立互证的回退中，按上标编号切分连续署名。
_BYLINE_NUMBER = re.compile(
    r"<sup\b[^>]*>\s*(?:\*?[1-9][)†*]*\s*){1,3}</sup>"
    r"|\$\s*\^\s*\{\s*\*?[1-9][)†*]*\s*\}\s*\$"
    r"|[¹²³⁴⁵⁶⁷⁸⁹]+\)?[†*]*|(?<=[A-Za-z])\s*\*?[1-9]\)[†*]*", re.I)
_PRINTED_SURNAME_VARIANTS = {"진": {"jin"}}


def _printed_name_row(text):
    """复用署名解析，先剥离独立括注机构和作者序号。"""
    text = re.sub(r"\(([^()]+)\)", lambda m: " " if (
        _TAIL_ORG.search(m[1]) or re.search(r"\bUniv\b", m[1], re.I)) else m[0], text)
    numbered = _BYLINE_NUMBER.sub("·", text)
    if numbered != text:
        text = re.sub(r"(?:[·∙•⋅․・,;]\s*){2,}", "·", numbered).strip(" ·,;")
    names = tail_roman_names(text, allow_caps=True)
    return names if not any(_tail_bad_roman(name) for name in names) else []


def _printed_surname_tokens(name):
    tokens = re.findall(r"[a-z]+", name.casefold().split(",", 1)[0])
    return {tokens[0], tokens[-1]} if tokens else set()


def _printed_byline_on_page(page, title_key, surnames, korean_names):
    """只取英题之后的相邻署名行，保留各渠道的原块坐标。"""
    hits = {}
    for channel, blocks in (page.get("channels") or {}).items():
        rows = [(line.strip(), block["box"]) for block in
                sorted((b for b in blocks if b.get("box") and b.get("cat") in ("Text", "Section-header")),
                       key=lambda b: (b["box"][1], b["box"][0]))
                for line in norm_spaces(block.get("text")).splitlines() if line.strip()]
        keys = [title_fold(line).casefold().strip("#*") for line, _ in rows]
        for start, key in enumerate(keys):
            if not key or not title_key.startswith(key):
                continue
            for end in range(start, min(len(rows), start + 5)):
                combined = "".join(keys[start:end + 1])
                if not title_key.startswith(combined):
                    break
                if combined != title_key:
                    continue
                names, name_box = [], None
                title_box = rows[end][1]
                for line, box in rows[end + 1:end + 10]:
                    if box[1] - title_box[3] > .16 * page["h"]:
                        break
                    if box[2] <= title_box[0] or box[0] >= title_box[2]:
                        break
                    compact_korean = re.sub(r"[\s·∙•⋅․・,]+", "", _tail_strip_markup(line))
                    if not names and compact_korean in korean_names:
                        continue
                    parsed = _printed_name_row(line)
                    if not parsed:
                        break
                    names.extend(parsed)
                    name_box = name_box or box
                if len(names) == len(surnames) and all(
                        choices & _printed_surname_tokens(name)
                        for choices, name in zip(surnames, names)):
                    norm = tuple(re.sub(r"[^a-z]", "", name.casefold()) for name in names)
                    if len(set(norm)) == len(names):
                        hits.setdefault(norm, {})[channel] = (names, name_box)
                break
    return hits


def fill_printed_english_byline(doc, pages, title_en, authors):
    """仅补整组空缺，要求两路一致且作者人数、顺序、每个人的姓均可对应。"""
    if not authors or any(a.get("roman") for a in authors):
        return
    title_key = title_fold((title_en or {}).get("value")).casefold()
    if len(re.findall(r"[a-z]", title_key)) < 15:
        return
    korean_names = [fold(a.get("name")) for a in authors]
    surnames = [_tail_surname_variants(name) or _PRINTED_SURNAME_VARIANTS.get(name[:1])
                for name in korean_names]
    if any(not family for family in surnames):
        return
    if any(a & b for n, a in enumerate(surnames) for b in surnames[n + 1:]):
        return  # 仅靠姓和次序无法排除同姓作者换绑。
    korean_names = {*korean_names, "".join(korean_names)}
    page_numbers = {p.get("page") for p in pages[-3:]} | {1, (title_en or {}).get("page")}
    supported = {}
    for number in sorted(n for n in page_numbers if isinstance(n, int) and n > 0):
        path = os.path.join(ROOT, doc, "merged", f"page_{number - 1}.json")
        if not os.path.isfile(path):
            continue
        try:
            page = load(path)
        except (OSError, ValueError):
            continue
        if not page.get("h"):
            continue
        for key, sources in _printed_byline_on_page(page, title_key, surnames, korean_names).items():
            if len(sources) >= 2:
                supported.setdefault(key, (number, sources))
    if len(supported) != 1:
        return
    number, sources = next(iter(supported.values()))
    names, box = next(sources[ch] for ch in ("dots", "paddle", "mineru") if ch in sources)
    for author, name in zip(authors, names):
        author["roman"] = name
        author.setdefault("evidence", {})["printed_byline"] = {
            "page": number, "box": box, "channels": sorted(sources),
            "source": "printed_english_title", "title": (title_en or {}).get("value")}


def bind_tail_roman_byline(doc, ps, title_en, authors, prior_title_en=None,
                           prior_authors_en=None):
    """仅给全部 roman 为空、人数一一对应的作者补写印刷英文名。"""
    if not authors or any((a.get("roman") or "").strip() for a in authors):
        return authors
    ev = tail_byline_evidence(ps, title_en)
    if not ev:
        return authors
    names = ev["names"]
    if any(_tail_bad_roman(n) for n in names):
        return authors  # 二次闸门：题名词/机构/学位角色词/声明句/引文一律弃权
    first_names = ev.get("first_names") or []

    def _fill(targets, vals):
        for a, v in zip(targets, vals):
            a["roman"] = v
            a.setdefault("evidence", {})["tail_byline"] = {
                "uid": ev["uid"], "page": ev["page"], "box": ev["box"],
                "line": ev["line"], "title_uid": ev["title_uid"]}

    if len(names) != len(authors):
        # G2 人数不一致：补丁「多名跨行聚合」把旧版只切 1 名的署名行切成
        # 2/3/4 名。先用 first_names（首个命中署名行的旧版单名口径）保守回填：
        # 人数一致、各值过二次闸门、且无同名/同姓歧义才按序写入。
        if (first_names and len(first_names) == len(authors)
                and all(not _tail_bad_roman(n) for n in first_names)
                and len(set(first_names)) == len(first_names)
                and (len(first_names) == 1 or
                     len({_tail_name_surname(n) for n in first_names}) == len(first_names))):
            _fill(authors, first_names)
            return authors
        # 再走原有「尾页只印第一位作者」的单人页眉匹配特例；优先沿用旧版
        # 单名 first_names，不用聚合后的多名去定位。
        single = first_names if len(first_names) == 1 else names
        if len(single) == 1 and not _tail_bad_roman(single[0]):
            header = " ".join(u.get("main_text") or ""
                              for p in ps if int(p.get("page") or 0) == int(ev["page"])
                              for u in (p.get("unified") or ())
                              if u.get("type") == "Page-header")
            matches = [a for a in authors if fold(a.get("name")) in fold(header)]
            if len(matches) == 1:
                a = matches[0]
                a["roman"] = single[0]
                a.setdefault("evidence", {})["tail_byline"] = {
                    "uid": ev["uid"], "page": ev["page"], "box": ev["box"],
                    "line": ev["line"], "title_uid": ev["title_uid"]}
        return authors
    # 旧英题里已粘着该署名时，它属于题名污染而非 authors_en 漏抽。
    if prior_title_en and any(fold(n) in fold(prior_title_en) for n in names):
        return authors
    if len(names) > 1 and (len(set(names)) != len(names)
                           or len({_tail_name_surname(n) for n in names}) != len(names)):
        return authors  # 同名/同姓无法排除错配，宁可留空
    # 首位姓氏对齐守卫（conservative）：只有多名按序回填才存在跨作者错配风险；
    # 单名证据保持改动前行为不变（现有守卫测试的署名口径不受影响）。
    # authors[0] 的姓无法判定（外文姓名/法号/非韩字）时放行不拦。
    if len(names) > 1 and not _tail_first_surname_aligned(authors, names):
        return authors
    _fill(authors, names)
    return authors

def _printed_title_key(value):
    return "".join(char for char in unicodedata.normalize("NFKC", value).casefold() if char.isalnum())


def _verified_title_in_pdf(doc, page, unit, choices, anchors):
    """Use the original front-matter crop to adjudicate conflicting OCR titles."""
    if not doc or (len(choices) < 2 and not anchors):
        return None, None
    filename = os.path.join(os.path.dirname(ROOT), "uploads", doc + ".pdf")
    if not os.path.isfile(filename):
        return None, None
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return None, None
    try:
        with closing(pdfium.PdfDocument(filename)) as pdf:
            with closing(pdf[0]) as printed, closing(printed.get_textpage()) as text:
                width, height = printed.get_size()
                sx, sy = width / page["w"], height / page["h"]
                def read_title(box):
                    x1, y1, x2, y2 = box
                    region = text.get_text_bounded(left=x1 * sx - 3, right=x2 * sx + 3,
                                                   bottom=height - y2 * sy - 3, top=height - y1 * sy + 3)
                    return clean(" ".join(region.splitlines()))

                source = _printed_title_key(read_title(unit["box"]))
                matches = [key for key in choices if key in source]
                if len(matches) == 1:
                    return matches[0], None

                # A labelled member box excludes the byline that may occupy the
                # same unified block. Accept one full, nearly identical printed title.
                crops = {}
                for reading, box in anchors:
                    source = read_title(box)
                    key, candidate = _printed_title_key(source), _printed_title_key(reading)
                    if (len(re.findall(r"[가-힣]", source)) < 5
                            or re.search(r"[\ufffd\ue000-\uf8ff]", source)
                            or abs(len(key) - len(candidate)) > 2
                            or difflib.SequenceMatcher(None, key, candidate, autojunk=False).ratio() < .92):
                        continue
                    crops[key] = source
                if len(crops) == 1:
                    key, source = next(iter(crops.items()))
                    return (key, None) if key in choices else (None, source)
    except (OSError, ValueError, pdfium.PdfiumError):
        return None, None
    return None, None


def recover_korean_title(ps, title, title_u, english_title, *, doc=None):
    """Recover a printed Korean title without replacing the independent English title."""
    if not title or not english_title or re.search(r"[가-힣]", title):
        return title, title_u, None
    if len(ps) > 1:
        page = ps[1]
        candidates = []
        for u in page["unified"]:
            if u.get("cross_page", {}).get("role") or u["type"] != "Section-header":
                continue
            if not (.1 * page["h"] <= u["box"][1] <= .28 * page["h"]):
                continue
            lines = [line for line in (u.get("main_text") or "").splitlines() if line.strip()]
            if len(lines) > 1 and all(re.search(r"[가-힣]", line) for line in lines):
                text = clean(" ".join(strip_title(line) for line in lines))
            else:
                text = strip_title(u.get("main_text"))
            if len(re.findall(r"[가-힣]", text)) >= 5 and len(fold(text)) >= 8:
                candidates.append((text, u))
        if len(candidates) == 1:
            text, candidate = candidates[0]
            following = [u for u in page["unified"] if u["box"][1] >= candidate["box"][3] - 2]
            body_top = next((u["box"][1] for u in following
                             if u["type"] in ("Text", "Section-header")
                             and len(re.findall(r"[가-힣]", u.get("main_text") or "")) >= 60), None)
            keyword_top = next((u["box"][1] for u in following
                                if is_keywords(u.get("main_text") or "")), None)
            abstract_top = next((u["box"][1] for u in following if _is_korean_region_head(u)), None)
            section_top = next((u["box"][1] for u in following
                                if re.match(r"^(?:[#\s]*)(?:[ⅠⅡⅢⅣⅤ]+|I{1,3})[.)]\s+",
                                            u.get("main_text") or "")), None)
            keyword_bounded = body_top is not None and keyword_top is not None and body_top < keyword_top
            marked_bounded = (abstract_top is not None and body_top is not None
                              and section_top is not None and abstract_top <= body_top < section_top)
            if keyword_bounded or marked_bounded:
                return text, candidate, "second_page_korean_front"
    if title_u:
        page = ps[0]
        for u in page["unified"]:
            if u.get("cross_page", {}).get("role"):
                continue
            same_unit = u["uid"] == title_u["uid"]
            if not same_unit and not (title_u["box"][3] - 2 <= u["box"][1] <= title_u["box"][3] + .35 * page["h"]):
                continue
            printed, text_tails, anchors = [], [], []
            for channel, blocks in (u.get("members") or {}).items():
                for b in blocks:
                    lines = [line for line in (b.get("text") or "").splitlines() if line.strip()]
                    if b.get("cat") == "Section-header":
                        text = clean(" ".join(filter(None, map(strip_title, lines))))
                        if len(re.findall(r"[가-힣]", text)) >= 5 and len(fold(text)) >= 8:
                            printed.append((text, channel))
                            box = b.get("box") or b.get("bbox")
                            if box:
                                anchors.append((text, box))
                    elif b.get("cat") == "Text":
                        text_tails.extend((clean(" ".join(lines[-size:])), channel)
                                          for size in range(1, min(len(lines), 4) + 1))
            if printed:
                choices = {_printed_title_key(text) for text, _ in printed}
                verified, original = _verified_title_in_pdf(doc, page, u, choices, anchors)
                if original:
                    return original, u, "english_then_korean_title_pdf"
                corroborated = printed + [(text, channel) for text, channel in text_tails
                                          if _printed_title_key(text) in choices]
                if verified:
                    corroborated = [(text, channel) for text, channel in corroborated
                                    if _printed_title_key(text) == verified]
                    return vote_title_readings(corroborated)[0], u, "english_then_korean_title_pdf"
                # A mixed text block may substantiate a title when its final lines
                # agree with the entire candidate from another OCR channel.
                groups = collections.defaultdict(dict)
                for text, channel in corroborated:
                    readings = groups[_printed_title_key(text)]
                    if channel not in readings or len(text) > len(readings[channel]):
                        readings[channel] = text
                qualifying = max(groups.values(), key=lambda readings: (
                    len(readings), max(map(len, readings.values()))))
                return max(qualifying.values(), key=len), u, "english_then_korean_title"
    return title, title_u, None


def extract(fp, clusters, *, restore_keyword_byline=True, restore_keyword_bullet=True):
    key = tuple(fp["cluster_key"])
    observed_cluster_id = (clusters.get(key) if hasattr(clusters, "get") else
                           next((c["cluster_id"] for c in clusters if tuple(c["key"]) == key), None))
    template = template_for_fingerprint(key)
    matched = template is not None
    if not matched:
        template = {"cluster_id": "C00", "author_grammar": "generic_byline", "channel_policy": "unified_best_reading", "min_confidence": 0.4}
    base = {"doc": fp["doc"], "layout": {"cluster_id": observed_cluster_id, "fingerprint": list(key)},
            "title": value(None), "title_en": value(None), "authors": [], "affiliations": [],
            "keywords": [], "keywords_en": [], "abstain": True, "abstain_reason": "no_template"}
    cluster_id = template["cluster_id"]
    p0 = load(os.path.join(ROOT, fp["doc"], "unified", "page_0.json"))
    folder = os.path.join(ROOT, fp["doc"], "unified")
    ps = [load(os.path.join(folder, n)) for n in sorted(os.listdir(folder)) if re.fullmatch(r"page_\d+\.json", n)]
    ps.sort(key=lambda p: p["page"])
    fp = dict(fp, title=title_candidate(p0) or fp["title"])
    title, source = best_title(fp["title"]) if fp["title"] else (None, None)
    expanded_title = channel_title(fp["doc"], fp["title"], title)
    title = expanded_title if expanded_title != title else korean_title_vote(fp["doc"], fp["title"], title)
    title = restore_title_spaces(fp["title"], title)
    subtitle = _bilingual_korean_subtitle(p0, fp["title"], title)
    if subtitle:
        title = conservative_title(fp["doc"], title, fp["title"])
        if title_fold(subtitle[0]) in title_fold(title):
            subtitle = None
        else:
            title = title.rstrip(" *：:") + ": " + subtitle[0]
    else:
        title = extend_title_with_subtitle(p0, fp["title"], title)
        title = conservative_title(fp["doc"], title, fp["title"])
    authors = parse_authors(fp, template)
    if not authors and fp["title"]:
        raw_front = os.path.join(ROOT, fp["doc"], "merged", "page_0.json")
        if os.path.isfile(raw_front):
            authors = signature.first_page_numbered_byline(load(raw_front).get("channels") or {},
                                                           fp["title"], p0["h"])
    en, en_u = latin_title(p0, fp["title"], fp["bylines"])
    if not en and template["author_grammar"] == "korean_name_comma_roman_name":
        en, en_u = raw_grid_english_title(fp["doc"], fp["title"])
    en, en_u = global_english_title(ps, en, en_u, fp["doc"])
    if not en:
        en = front._citation_title_from_source(os.path.dirname(folder))
    if (title and fp["title"] and fp["title"].get("type") == "Section-header"
            and not re.search(r"[가-힣]", title) and langid.classify_page(p0) == "en"
            and (len(title.split()) <= 4 or english_titleish(title))):
        en, en_u = title, fp["title"]
    if en:
        en = re.sub(r"\s*[❙│┃|]\s*Abstract\s*[❙│┃|]\s*$", "", en, flags=re.I)
        for a in authors:
            roman = (a.get("roman") or "").strip()
            if roman and en.startswith(roman + " (") and en.endswith(")") and a.get("affiliation"):
                en, en_u = (title, fp["title"]) if title and not re.search(r"[가-힣]", title) else ("", None)
                break
            if roman and en.endswith(roman):
                en = en[:-len(roman)].rstrip(" ,;:-–")
        en = re.sub(r"\s+[A-Z][A-Za-z-]+\s+[A-Z][A-Za-z-]+\s+\$\s*\^\s*\{[^}]*\}\s*\$?$", "", en)
        en = re.sub(r"\s+(?:Military\s+Science\s+and\s+Technology\s+Soldier|Consolidated\s+Maintenance\s+Depot).*$", "", en, flags=re.I)
    en = conservative_title_en(fp["doc"], en)
    hybrid_context = {"doc": fp["doc"], "fp": fp, "ps": ps, "current": en}
    (en, en_u), hybrid_selected, hybrid_attempts = hybrid.dispatch(
        "title_en", hybrid_context, lambda: (en, en_u))
    if en and en.rstrip().endswith((":", "：")):
        en = front._join_en_subtitle(en, os.path.join(ROOT, fp["doc"]),
                                     title_page=en_u.get("page", 1) if en_u else 1,
                                     toc_fallback=False)
    pdata = {p["page"] - 1: p for p in ps}
    pages = list(pdata)
    paired = paired_tail_english_region(
        pdata, pages, _quoted_korean_tail_abstract(pdata, pages, title))
    if paired and english_titleish(paired[0]):
        en, en_u = paired[:2]
    primary_ko, primary_en = keywords(ps), keywords(ps, True)
    ko_kw = prefer_channel_keywords(primary_ko, channel_keywords(fp["doc"]), fp["doc"])
    en_kw = prefer_channel_keywords(primary_en, channel_keywords(fp["doc"], True), fp["doc"])
    ko_kw = vote_keyword_variants(fp["doc"], ko_kw, False, (primary_ko,))
    if subtitle:
        ko_kw = _drop_keyword_subtitle(fp["doc"], ko_kw, subtitle[0])
    en_kw = vote_keyword_variants(fp["doc"], en_kw, True, (primary_en,))
    ko_dirty = keyword_dirty(ko_kw)
    if not ko_kw or not en_kw or ko_dirty:
        bracket_ko, bracket_en = bracket_keywords(ps)
        ko_kw = bracket_ko if ko_dirty and bracket_ko else (ko_kw or bracket_ko)
        en_kw = en_kw or bracket_en
    if en_kw and (not ko_kw or keyword_dirty(ko_kw)) and langid.classify_page(p0) != "ru":
        ko_kw = en_kw
    blocked = set(fold(x) for x in ko_kw + en_kw)
    blocked |= {fold(x) for x in re.split(r"[\s:：;；,，·•\-–—<>《》『』「」()（）]+", title or "") if len(fold(x)) >= 2}
    # 画像补捞的作者带结构证据；题名常把署名粘在尾部，不能因此再次删掉。
    if any(a.get("roman") for a in authors):
        authors = [a for a in authors if a.get("roman") or a.get("markers") or a.get("affiliation")
                   or a.get("role") or a.get("uid") != (fp["title"] or {}).get("uid")
                   or fold(a["name"]) not in fold(title)]
    authors = [a for a in authors if a.get("_rescue") or a.get("markers") or a.get("roman") or a.get("affiliation")
               or (fold(a["name"]) not in blocked and fold(a["name"]) not in fold(title or ""))]
    verified_authors = []
    coverage = collections.Counter()
    for a in authors:
        coverage[a.get("_source_line") or ""] += len(fold(a["name"]))
    prior_author_names = [x.get("name") for x in (prior_metadata(fp["doc"]).get("authors") or []) if x.get("name")]
    for a in authors:
        line = a.get("_source_line") or ""
        affiliation = a.get("affiliation") or ""
        # 救援解析器把"大学 学科"整体当姓名；有院系从属证据的机构名不是作者。
        if (re.search(r"대학교|대학원|연구소|연구원|학과|학부|센터|협회|학원|대학$", a.get("name") or "")
                and (affiliation or a.get("_rescue"))):
            continue
        if (not a.get("markers") and not a.get("roman")
                and re.match(r"^(?:여자)?대학교\b", affiliation)
                and line.startswith(a["name"] + affiliation.split()[0])):
            continue
        if (en and en_u and en_u.get("page", 1) == 1 and a.get("roman") and not a.get("uid")
                and not any(a.get(k) for k in ("markers", "affiliation", "role"))
                and a.get("box") and en_u.get("box")
                and abs(a["box"][1] - en_u["box"][1]) < .015 * p0["h"]
                and re.search(r"(?<!\w)" + re.escape(a["roman"]) + r"(?!\w)", en, re.I)):
            continue
        if re.fullmatch(r"[가-힣]{2,5}", a.get("name") or "") and not a.get("roman"):
            a["name"] = prefer_unified_name_variant(fp["bylines"], a["name"], fp["doc"], a.get("uid"))
            a["name"] = prefer_channel_name_variant(fp["doc"], a["name"])
            # 跨版本 OCR 异读校验：旧版近形姓名若同样有 >=2 渠道支持，保留旧读法，
            # 避免单渠道票数偶然偏高把人名读错（不加入新名字，不产生跨篇状态）。
            cur = a["name"]
            cur_sup = text_channel_support(fp["doc"], cur, fold)
            for old_name in prior_author_names:
                if not re.fullmatch(r"[가-힣]{2,5}", old_name or "") or fold(old_name) == fold(cur):
                    continue
                if abs(len(fold(old_name)) - len(fold(cur))) > 1:
                    continue
                if difflib.SequenceMatcher(None, fold(old_name), fold(cur)).ratio() < .6:
                    continue
                if text_channel_support(fp["doc"], old_name, fold) >= 2 and cur_sup <= 3:
                    a["name"] = old_name
                    break
        box = a.get("box") or [0, 0, 0, 0]
        low_in_page = box[1] > .5 * float(p0.get("h") or 1)
        if low_in_page and not any((a.get(k) for k in ("roman", "markers", "role", "affiliation", "_rescue"))):
            continue
        marker = re.search(re.escape(a["name"]) + r"\s*(\*+|[†‡¹²³⁴⁵⁶⁷⁸⁹]+)", line)
        if marker and not a.get("markers"):
            a["markers"] = list(marker.group(1))
        structural = a.get("roman") or a.get("markers") or a.get("role") or a.get("affiliation") or a.get("_rescue")
        line = a.get("_source_line") or ""
        if not structural and a.get("_source_type") == "Section-header" and fold(line) != fold(a["name"]):
            continue
        if not structural and coverage[a.get("_source_line") or ""] < .2 * max(1, len(fold(line))):
            continue
        a.setdefault("evidence", {"line": line or None, "box": a.get("box"),
                                  "channel_votes": a.get("_channel_votes", 1),
                                  "parser": a.get("_parser", a.get("source", "legacy"))})
        a.pop("_source_line", None)
        a.pop("_source_type", None)
        a.pop("_channel_votes", None)
        a.pop("_name_support", None)
        verified_authors.append(a)
    authors = verified_authors
    # 纯罗马署名作为独立作者条目时，按版面阅读顺序排列；不改姓名拼写或配对。
    roman_idx = [i for i, a in enumerate(authors)
                 if a.get("roman") and not re.search(r"[가-힣]", a.get("name") or "")]
    if len(roman_idx) >= 2:
        ordered = sorted((authors[i] for i in roman_idx),
                         key=lambda a: ((a.get("page") or 1), (a.get("box") or [0, 0, 0, 0])[1]))
        for i, a in zip(roman_idx, ordered):
            authors[i] = a
    for a in authors:
        a.setdefault("confidence", .7)
    abstain = not authors
    abstain_reason = "no_author_evidence" if abstain else None
    affs = extract_affiliations(p0, fp["title"], authors, fp["doc"]) or front._xpage_affils(os.path.dirname(folder))
    affs = merge_author_affiliations(affs, authors)
    title, recovered_title_u, title_selection_rule = recover_korean_title(
        ps, title, fp["title"], en, doc=fp["doc"])
    base.update({"layout": {"cluster_id": observed_cluster_id, "observed_cluster_id": observed_cluster_id,
                 "template_id": template["cluster_id"] if matched else None, "template": template,
                 "confidence": 1.0 if matched else .45, "fingerprint": list(key), "title_channel": source,
                 "profile_rules": layout_profile.RULES_VERSION, "signature_rules": signature.RULES_VERSION,
                 "hybrid_rules": hybrid.VERSION, "hybrid_selected": hybrid_selected,
                 "hybrid_attempted": hybrid_attempts},
                 "title": value(title, recovered_title_u, recovered_title_u.get("page", 1) if recovered_title_u else 1), "title_en": value(en, en_u, en_u.get("page", 1) if en_u else 1), "authors": authors,
                 "affiliations": affs, "keywords": ko_kw, "keywords_en": en_kw,
                 "abstain": abstain, "abstain_reason": abstain_reason})
    if title_selection_rule:
        base["title"]["evidence"]["selection_rule"] = title_selection_rule
    if subtitle:
        block = subtitle[1]
        base["title"]["evidence"]["subtitle"] = {
            "uid": block["uid"], "box": block["box"], "page": block["page"]}
    # 作者/题名/机构都已定稿后再补写 roman：不改人数、顺序和其它字段，也不影响题名去污。
    prior_meta = prior_metadata(fp["doc"])
    prior_en = (prior_meta.get("title_en") or {}).get("value")
    # 基线署名区完全为空时，不凭尾页单行凭空新增整列罗马名。
    if prior_meta.get("authors"):
        bind_tail_roman_byline(fp["doc"], ps, base.get("title_en"), base["authors"], prior_en)
    # 旧版已核的罗马名按同名保守继承：新增作者不应让原有对译凭空消失。
    prior_roman = {fold(a.get("name")): a.get("roman")
                   for a in (prior_metadata(fp["doc"]).get("authors") or [])
                   if a.get("name") and a.get("roman")}
    for a in base["authors"]:
        if not a.get("roman") and fold(a.get("name")) in prior_roman:
            a["roman"] = prior_roman[fold(a.get("name"))]
    fill_printed_english_byline(fp["doc"], ps, base.get("title_en"), base["authors"])
    # 低置信兜底：新路径完全没产出，且旧值多数项仍有渠道原文支持时保留旧值。
    # 这是画像未覆盖体例的保守回退，不改变任何已有新值，也不引入跨篇状态。
    prior = prior_metadata(fp["doc"])
    for field in ("title", "title_en", "affiliations", "keywords", "keywords_en"):
        cur = base.get(field)
        if field == "title_en" and not (isinstance(cur, dict) and cur.get("value") == ""):
            continue  # 只有"空字符串"才回退；None 代表主动弃权，不得借旧值补写
        empty = not (cur.get("value") if isinstance(cur, dict) else cur)
        if not empty or not prior_supported_value(fp["doc"], field, prior.get(field)):
            continue
        old = prior[field]
        if field == "affiliations" and isinstance(old, list):
            old = [x for x in (strip_affiliation_contact(a) for a in old) if x]
        if isinstance(cur, dict):
            base[field] = dict(old, confidence={"level": "low", "source": "prior_supported"},
                               evidence={"source": "prior_supported", "box": old.get("box")})
        else:
            base[field] = old
    if restore_keyword_bullet and base["keywords"] and base["keywords"][0].startswith("●"):
        base["keywords"], base["layout"]["keyword_bullet"] = _restore_keyword_bullet(
            fp["doc"], base["keywords"])
    if restore_keyword_byline:
        base["keywords"], base["layout"]["keyword_boundary"] = _restore_keyword_boundary(
            fp["doc"], base["keywords"], base["authors"])
    return base


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--docs", nargs="*")
    ap.add_argument("--root", default=ROOT, help="数据集 out 目录（含 <doc>/unified 与 <doc>/merged）")
    ap.add_argument("--out", required=True, help="独立实验输出目录")
    ap.add_argument("--clusters", default=os.path.join(HERE, "clusters.json"))
    ap.add_argument("--fingerprints", default=os.path.join(HERE, "fingerprints.jsonl"))
    ap.add_argument("--disable-signature-rules", nargs="*", default=(),
                    help="A/B 开关：关闭指定署名 parser（规则 id 见 signature.RULES）")
    ap.add_argument("--disable-hybrid-rules", nargs="*", default=(),
                    help="A/B 开关：关闭指定混合分派规则")
    ap.add_argument("--disable-keyword-byline", action="store_true",
                    help="禁用首页署名粘连关键词修复")
    ap.add_argument("--disable-keyword-bullet", action="store_true",
                    help="禁用韩文关键词标签圆点修复")
    from layoutx.source_boundaries import RULES as boundary_rules
    ap.add_argument("--disable-source-boundaries", nargs="*", default=(),
                    choices=(*boundary_rules, "printed_citations"),
                    help="禁用指定的原文边界规则")
    args = ap.parse_args()
    output = os.path.normcase(os.path.realpath(args.out))
    for path in (args.root, ROOT, layout_mirror(args.root), layout_mirror(ROOT)):
        protected = os.path.normcase(os.path.realpath(path))
        if output == protected or output.startswith(protected + os.sep):
            ap.error("--out 必须是独立输出目录，不能指向正式产物或工作台镜像")
    configure(args.root, args.out)
    signature.configure_rules(args.disable_signature_rules)
    hybrid.configure(args.disable_hybrid_rules)
    clusters = load(args.clusters)["cluster_list"]
    with open(args.fingerprints, encoding="utf-8") as fh:
        fps = [json.loads(x) for x in fh if x.strip()]
    keyword_options = {}
    if args.disable_keyword_byline:
        keyword_options["restore_keyword_byline"] = False
    if args.disable_keyword_bullet:
        keyword_options["restore_keyword_bullet"] = False
    wanted = set(args.docs or [])
    count = 0
    for fp in fps:
        if wanted and fp["doc"] not in wanted:
            continue
        doc = fp["doc"]
        meta = extract(fp, clusters, **keyword_options)
        try:
            from . import extended
        except ImportError:
            import extended
        options = {"disabled_boundaries": args.disable_source_boundaries} if args.disable_source_boundaries else {}
        meta = extended.complete_metadata(doc, NEW, meta, ROOT, **options)
        count += 1
        if count % 100 == 0:
            print("extracted", count, file=sys.stderr)
    print(json.dumps({"written": count, "out": NEW}, ensure_ascii=False))


if __name__ == "__main__":
    main()
