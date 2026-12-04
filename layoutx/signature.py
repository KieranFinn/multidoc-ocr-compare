# -*- coding: utf-8 -*-
"""署名形态解析器：每种写法一个独立 parser，由版面画像 + 行文本形态分派。

规则登记（RULE 表）：每条含 适用画像 / 证据来源 / 引入原因。
默认路径不调用 LLM、不联网；单篇只读自己的 unified/merged 页。
本模块只负责"当通用路径没有产出作者时"的结构化补捞，避免改动已在 1124
上零退化的主路径；是否启用由 extract.py 的画像分派点决定。
"""
import json
import os
import re

MID = r"[·•⋅․・∙]"
STAR = r"[*†‡¹²³⁴⁵⁶⁷⁸⁹]"
LATEX_STAR = re.compile(r"\$\s*\^\s*\{\s*\*+\s*\}\s*\$")
# 3 词罗马名中的小写词只可能是姓名粒子(van/de …), 不能是普通虚词(for/of …)。
NAME_PARTICLE = r"(?:van|von|de|del|della|der|den|di|da|dos|du|la|le|bin|ibn|al|st)"
ROLE_WORDS = r"(?:주\s*저자|교신\s*저자|제\s*\d+\s*저자|공동\s*저자|저자|교수|부교수|조교수|강사|연구원|박사\s*수료|학부생)"
ORG_WORDS = (r"대학교|대학원|대학|연구소|연구원|학과|학부|센터|협회|연구정보원|불교문화연구소"
             r"|진흥원|교육원|고등학교|중학교|초등학교|학교|병원|재단|학회|기관"
             r"|University|College|Institute|Department")

# KO-02a 本 parser 专用机构词表: 在全局 ORG_WORDS 之上补中小学英文 'School',
# 不改全局以免波及 parse_org_paren 等其它 parser(1124 12 篇小学署名实证)。
NAME_PAREN_ORG_WORDS = ORG_WORDS + r"|School|Elementary|Secondary|High\s*School"
_NAME_SPACE_ORG = re.compile(
    r"((?:[가-힣]\s+){1,3}[가-힣]|[가-힣]{2,5})\s+"
    r"((?:[가-힣0-9·.\s]{1,30}(?:회|대|대학교|방송|신문|뉴스|학원|연구소|연구원|연구실|학과"
    r"|병원|협회|재단|원))|채널[A-Z])")
_NUMBERED_HANGUL = re.compile(r"((?:[가-힣]\s*){2,5})\s*(\d{1,2})\)\s*([*†‡]?)")
_BYLINE_SEPARATORS = " ·․•,，⋅∙‧ㆍ"
_TRANSLATED_CJK_BYLINE = re.compile(
    r"((?:[一-鿿]\s*){2,5})\s*(\*{1,4})\s*[/／]\s*"
    r"(?:[가-힣]\s*){2,5}\s*\*{1,4}\s*(?:옮김|번역)")

RULES = {
    "pipe_sep": ("署名行含竖线：single/multi + pipe_sep",
                 "merged/unified 同一行的竖线两侧文本 + 框坐标",
                 "KCI11_17 的 109 篇空作者中 28 篇是 '人名 | 机构 职称'，主路径的 byline_structure 不认竖线"),
    "roman_star": ("拉丁署名行：roman_name + star_sup，常伴中点并列",
                   "行文本 'Surname, Given*' 形态 + 星标/中点",
                   "KCI11_17 有大量星标空作者，多为 'Surname, Given*⋅Surname2, Given2**'，不能被韩文名切分器处理"),
    "roman_comma_star": ("长行逗号倒置署名：Surname, Given* 中点并列",
                         "长行由中点分隔且每段为 'Surname, Given' + 星标",
                         "长行超过短署名行的长度门槛，旧 roman_star 弃权、roman_plain 不接受逗号"),
    "name_paren_org": ("姓名+括号机构职称：'<姓名> (<机构>, <职称>)' 单行",
                       "整行一个括号块、括号内 ORG_WORDS、名字为韩文逐字分写或拉丁 Surname, Given",
                       "1124 미래음악교육연구 87 篇：尾部括号使 roman_star fullmatch 失败, 逐字韩文名又不被 org_paren 连续 2-5 字接受"),
    "org_paren": ("韩文名后紧跟括号机构：org_inline",
                  "行文本 '人名(机构 职称)' 形态",
                  "KCI11_17 有大量 '人名(机构 职称)' 形态，机构在括号内而非独立行"),
    "paren_roman_star": ("韩文名+括号异体名+星标并列：org_paren + star_sup",
                         "中点两侧 '韩文名(异体名) ^{**}' 形态",
                         "括号内是中文/罗马异体名而非机构，旧 parser 只认机构词"),
    "name_space_org": ("姓名+空格+机构缩写：pure_hangul + org_inline",
                       "短行 '이용호 국회방송' / '김현정 부산경상대'",
                       "机构用缩写或行业名，不含대학교等完整词表"),
    "numbered_hangul": ("韩文多作者分写及数字上标", "各姓名后有独立数字标记", "保留姓名和上标对应关系"),
    "translated_cjk_byline": ("汉字作者与译者同列", "姓名、星标、斜杠和译者标记", "单独识别原作者"),
    "spaced_syllables_star": ("单空格逐字分写 + 尾星标：star_sup",
                              "全行单字韩文以单空格分隔，末字带星标",
                              "无分隔符的多名分写按等长音节组切分，避免被当作一个超长姓名"),
    "spaced_star_multi": ("多名分写 + 尾星标：star_sup + pure_hangul",
                          "两个以上多空格分隔的韩文音节组，末组带星标",
                          "多作者名单按 2+ 空格分组而非单字符切词，避免把三人名粘成一人"),
    "star_korean": ("韩文名 + 星标/上标：star_sup",
                    "行文本中的 * / <sup> / $ ^{*}$ 与韩文名相邻",
                    "星标是署名强结构证据，但 OCR 把星标写成 LaTeX 上标时主路径会漏"),
    "dot_korean": ("韩文名中点并列：dot_joined",
                   "中点两侧均为韩文姓名片段",
                   "中点是多作者分隔，不应把整行当作一个姓名"),
    "spaced_role": ("角色前缀 + 空格拼写的韩文名",
                    "行首角色词 + 其后单字韩文序列",
                    "'주 저자 백 재 봉' 的主路径按空格切词后无法拼回姓名"),
    "roman_plain": ("无逗号拉丁姓名：roman_name",
                    "两词拉丁专名 + 跨渠道 votes>=2",
                    "KCI11_17 存在 'Kimiko Osawa' 这类无星标、无逗号的罗马名署名"),
    "pure_korean": ("纯韩文名单行：pure_hangul",
                    "2-4 音节韩文串，无其它结构",
                    "作为低置信补捞；必须有跨渠道或标题邻域证据才接受"),
}

PARSERS = {}
RULES_VERSION = "signature-v3"
DISABLED_RULES = set()


def configure_rules(disabled=()):
    """A/B 开关：传入规则 id 列表即关闭对应 parser；不影响其它规则。"""
    global DISABLED_RULES
    DISABLED_RULES = set(disabled)
    return RULES_VERSION, DISABLED_RULES


def register(name):
    def deco(fn):
        PARSERS[name] = fn
        return fn
    return deco


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def norm(s):
    s = LATEX_STAR.sub("*", re.sub(r"</?(?:sup|sub|b|i|em|strong)>", "", s or "", flags=re.I))
    return re.sub(r"\s+", "", s)


def clean_line(s):
    s = LATEX_STAR.sub("*", s or "")
    s = re.sub(r"</?(?:sup|sub|b|i|em|strong)>", "", s, flags=re.I)
    s = re.sub(r"[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}", "", s)
    # OCR 把上标截成 "$ ^{" 或 "$ ^{1} $" 粘在署名行尾; 清掉残壳不动合法标点。
    s = re.sub(r"\$\s*\^\s*\{[^}]*\}\s*\$?", "", s)
    s = re.sub(r"\$\s*\^\s*\{[^}]*$", "", s)
    # 职称紧贴在名字末尾('HoonProf.')是 OCR 粘字, 不是姓名的一部分。
    s = re.sub(r"(?<=[A-Za-z])(?:Professor|Prof\.?|Dr\.?|Mr\.?|Ms\.?|Mrs\.?|"
               r"Ph\.?D\.?|Lecturer|Researcher|Associate|Assistant)\s*$", "", s, flags=re.I)
    return s.strip(" \t\u00a0|｜┃")


def author(name, *, markers=(), affiliation=None, role=None, roman=None, line="", u=None,
           parser="", votes=1, page=1):
    name = re.sub(r"\s*\^\{[^}]*\}", "", (name or "").strip()).strip(" ,")
    if not name:
        return None
    return {"name": name, "markers": list(markers), "affiliation": affiliation, "role": role,
            "roman": roman, "uid": u.get("uid") if u else None,
            "box": u.get("box") if u else None, "page": page,
            "source": "layoutx_" + parser, "_source_line": line,
            "_parser": parser, "_rescue": True,
            "_confidence": .9 if votes >= 2 else .65 if votes == 1 else .45,
            "evidence": {"line": line[:160], "box": u.get("box") if u else None,
                         "channel_votes": votes, "parser": parser}}


def roman_plain_parts(s):
    """'Surname Given* ․ Surname2 Given2**'：返回 [(name, markers), ...] 或空。"""
    s = re.sub(r"\s+and\s+", "· ", s, flags=re.I)
    s = re.sub(r"\s+(?:[A-Z][A-Za-z]+\s+)*(?:University|College|Institute|Department)\b.*$", "", s)
    parts = [p.strip() for p in re.split(MID, s) if p.strip()]
    out = []
    for p in parts:
        if p.endswith("-"):
            return []
        # 全大写且无逗号的短行多为版式标签而非署名; 逗号体例与常规大小写混写姓名不受影响。
        if "," not in p and not any(c.islower() for c in p):
            return []
        m = re.fullmatch(r"((?:[A-Z][a-zA-Z'.-]{1,30}\s+){1,2}[A-Z][a-zA-Z'.-]{1,30}"
                         r"|[A-Z][a-zA-Z'.-]{1,30}\s+" + NAME_PARTICLE +
                         r"\s+[A-Z][a-zA-Z'.-]{1,30})"
                         r"\s*(" + STAR + r"*)\s*", p)
        if not m:
            return []
        if re.search(r"\b(?:University|College|Institute|Department|Professor|Studies|Journal|Review"
                     r"|National|Assembly|Library|Agency|Ministry|Center|Centre|School|Company|Laboratory)\b", p):
            return []
        out.append((m.group(1), m.group(2)))
    return out if out else []


def roman_comma_star_parts(s):
    """长行 'Surname, Given* · Surname2, Given2**'：返回 [(name, markers), ...] 或空。"""
    s = clean_line(s)
    if len(s) <= 80 or not re.search(MID, s):
        return []
    parts = [p.strip() for p in re.split(MID, s) if p.strip()]
    if len(parts) < 2:
        return []
    out = []
    for p in parts:
        m = re.fullmatch(r"([A-Z][A-Za-z'.-]{1,30})\s*,\s*([A-Z][A-Za-z' .-]{0,49}[A-Za-z])"
                         r"\s*(" + STAR + r"+)\s*", p)
        if not m:
            return []
        name = m.group(1) + ", " + m.group(2).strip()
        if re.search(r"\b(?:University|College|Institute|Department|Professor|Studies|Journal|Review"
                     r"|National|Assembly|Library|Agency|Ministry|Center|Centre|School|Company|Laboratory)\b",
                     name, re.I):
            return []
        out.append((name, m.group(3)))
    return out if len(out) >= 2 else []


def dispatch(line, labels=None):
    """按文本形态选 parser；画像标签只用于优先级，不替代证据。"""
    s = clean_line(line)
    labels = set(labels or [])
    if re.search(r"[|｜┃]", s):
        return "pipe_sep"
    # 2026-12-02 KO-02a: '<姓名> (<机构 职称>)' 单行形态优先于 roman_star / spaced_role,
    # 否则尾部括号会让二者的 fullmatch 失败而漏抽。必须与 parser 同一判据。
    _np = re.fullmatch(r"(.{2,60}?)\s*\(([^()]{3,90})\)\s*" + STAR + r"*\s*", s)
    if _np and len(s) <= 120 and re.search(NAME_PAREN_ORG_WORDS, _np.group(2), re.I):
        _n = _np.group(1).strip()
        # 连续 2-5 字韩文名由 org_paren 处理(不得抢); 只接逐字分写韩文或拉丁名
        _spaced_ko = bool(re.search(r"\s", _n)) and re.fullmatch(r"(?:[가-힣]{1,2}\s*){2,5}", _n)
        _latin = re.fullmatch(r"[A-Z][A-Za-z'.\-]{1,30}\s*,\s*[A-Z][A-Za-z' .\-]{1,49}", _n, re.I) \
            or re.fullmatch(r"[A-Z][A-Za-z'.\-]{1,20}(?:\s+[A-Z][A-Za-z'.\-]{1,20}){1,3}", _n)
        if _spaced_ko or _latin:
            return "name_paren_org"
    if len(s) <= 80 and re.search(r"[A-Z][A-Za-z'.-]{1,30}\s*,\s*[A-Z][A-Za-z' .-]{1,50}", s):
        return "roman_star"
    if roman_comma_star_parts(s):
        return "roman_comma_star"
    if roman_plain_parts(s):
        return "roman_plain"
    if re.search(r"[·․・∙]", s) and re.search(r"[가-힣]{2,5}\([^)]*\)\s*(?:\^|\*|†)", s):
        return "paren_roman_star"
    if re.search(r"[가-힣]{2,5}\s*\((?:[^()]|\([^()]*\))*\)", s):
        return "org_paren"
    if _NAME_SPACE_ORG.fullmatch(s):
        return "name_space_org"
    if _TRANSLATED_CJK_BYLINE.fullmatch(s):
        return "translated_cjk_byline"
    if (re.search(r"<sup>|[*†‡]", line, re.I) and len(_NUMBERED_HANGUL.findall(s)) >= 2
            and not _NUMBERED_HANGUL.sub("", s).strip(_BYLINE_SEPARATORS)):
        return "numbered_hangul"
    if re.search(MID, s) and len(re.findall(r"[가-힣]{2,5}", s)) >= 2:
        return "dot_korean"
    if re.search(STAR + r"|\$\s*\^|<sup>", s) and len(re.split(r"\s{2,}", s.strip())) >= 2:
        return "spaced_star_multi"
    if re.fullmatch(r"(?:[가-힣]\s+){5,}[가-힣]\s*" + STAR + r"+", s):
        return "spaced_syllables_star"
    if re.search(STAR + r"|\$\s*\^|<sup>", s) and re.search(r"[가-힣]{2,5}", s):
        return "star_korean"
    if re.search(ROLE_WORDS, s) and re.search(r"(?:[가-힣]\s+){2,}[가-힣]", s):
        return "spaced_role"
    if "pure_hangul" in labels and re.fullmatch(r"(?:[가-힣]\s*){1,5}", s):
        return "pure_korean"
    return None


@register("pipe_sep")
def parse_pipe(line, u, ctx):
    s = clean_line(line)
    out = []
    # 一行可含多组 '人名 | 机构 职称'：用 finditer 不丢后半段人名。
    for m in re.finditer(r"([가-힣]{2,5})(?:\([^)]*\))?\s*(?=[|｜┃])", s):
        name = re.sub(r"\s+", "", re.sub(r"\([^)]*\)", "", m.group(1)).strip())
        tail = re.sub(r"^\s*[|｜┃]\s*", "", s[m.end():])
        aff = re.split(r"[|｜┃]", tail, maxsplit=1)[0].strip()
        if not re.fullmatch(r"[가-힣]{2,5}", name):
            continue
        if not aff or len(aff) > 90 or not re.search(
                ORG_WORDS + r"|캠퍼스|교수|강사|특임|명예|前|국장|학원|종|사", aff):
            continue
        role = None
        rm = re.search(ROLE_WORDS + r"\s*$", aff)
        if rm:
            role = rm.group(0)
        a = author(name, affiliation=aff, role=role, line=s, u=u, parser="pipe_sep",
                   votes=ctx["votes"](s))
        if a:
            out.append(a)
    return out


@register("roman_star")
def parse_roman_star(line, u, ctx):
    s = clean_line(line)
    if len(s) > 80 or re.search(ORG_WORDS + r"|Dept\.|Professor|Vol\.|pp\.", s):
        return []
    parts = [p.strip() for p in re.split(MID, s) if p.strip()]
    out = []
    for p in parts:
        m = re.fullmatch(r"([A-Z][A-Za-z'.-]{1,30})\s*,\s*([A-Z][A-Za-z' .-]{1,50}?)\s*(" + STAR + r"*)\s*", p)
        if not m:
            continue
        name = m.group(1) + ", " + m.group(2).strip()
        a = author(name, markers=m.group(3), roman=name, line=s, u=u,
                   parser="roman_star", votes=ctx["votes"](s))
        if a:
            out.append(a)
    return out


@register("roman_comma_star")
def parse_roman_comma_star(line, u, ctx):
    s = clean_line(line)
    out = []
    for name, marks in roman_comma_star_parts(s):
        a = author(name, markers=marks, roman=name, line=s, u=u,
                   parser="roman_comma_star", votes=ctx["votes"](s))
        if a:
            out.append(a)
    return out


@register("roman_plain")
def parse_roman_plain(line, u, ctx):
    s = clean_line(line)
    out = []
    for name, marks in roman_plain_parts(s):
        a = author(name, markers=marks, roman=name, line=s, u=u,
                   parser="roman_plain", votes=ctx["votes"](s))
        if a:
            out.append(a)
    return out


@register("name_paren_org")
def parse_name_paren_org(line, u, ctx):
    """署名行 '<姓名> (<机构>, <职称>)' 形态(2026-12-02 KO-02a)。

    两种实证体例(1124 미래음악교육연구 87 篇):
      英文 'Kim, Gi Su (Chinju National University of Education, Professor)'
      韩文 '박 지 영(수원대학교 특임교수)' / '김 기 수(진주교육대학 교수)**'
    既有 parse_roman_star 的 fullmatch 不接受尾部括号, parse_org_paren 要求连续
    [가-힣]{2,5}, parse_spaced_role 要求角色词在名字前 —— 三处都不覆盖本形态。
    只认整行一个括号块 + 括号内 ORG_WORDS 证据; 投稿/基金/标题行不进。
    """
    s = clean_line(line)
    if len(s) > 120:
        return []
    m = re.fullmatch(r"(.{2,60}?)\s*\(([^()]{3,90})\)\s*(" + STAR + r"*)\s*", s)
    if not m:
        return []
    name_raw, inner, marks = m.group(1).strip(), m.group(2).strip(), m.group(3)
    if not re.search(NAME_PAREN_ORG_WORDS, inner, re.I):
        return []
    # 姓名守卫: 韩文=2-5 个单字(允许空格)/拉丁=2-4 词或 'Surname, Given'
    ko = bool(re.search(r"\s", name_raw)) and re.fullmatch(r"(?:[가-힣]{1,2}\s*){2,5}", name_raw)
    latin = re.fullmatch(r"[A-Z][A-Za-z'.\-]{1,30}\s*,\s*[A-Z][A-Za-z' .\-]{1,49}", name_raw, re.I) \
        or re.fullmatch(r"[A-Z][A-Za-z'.\-]{1,20}(?:\s+[A-Z][A-Za-z'.\-]{1,20}){1,3}", name_raw)
    if not (ko or latin):
        return []
    name = re.sub(r"\s+", "", name_raw) if ko else name_raw
    if len(name) > 40 or re.search(r"\d|@|https?://|www\.", name):
        return []
    # 括号内末段若为职称词则剥出 role, 其余作机构(本 parser 局部词表, 不改全局 ROLE_WORDS)
    role_rx = re.compile(r"(?:" + ROLE_WORDS + r"|특임교수|초빙교수|겸임교수|객원교수|명예교수|"
                         r"전임교수|부교수|조교수|대학원생|석사과정|박사과정|교사|"
                         r"Professor|Lecturer|Associate\s+Professor|Assistant\s+Professor|"
                         r"Researcher|Director|Doctor\s+course|Teacher)", re.I)
    parts = [p.strip() for p in re.split(r"[,，]", inner) if p.strip()]
    affiliation, role = inner, None
    if len(parts) >= 2 and role_rx.fullmatch(parts[-1]):
        affiliation = ", ".join(parts[:-1])
        role = parts[-1]
    elif len(parts) == 1:
        m_role = re.search(r"\s+(" + role_rx.pattern + r")\s*$", inner)
        if m_role:
            affiliation, role = inner[:m_role.start()].strip(), m_role.group(1)
    a = author(name, markers=marks, affiliation=affiliation, role=role, line=s, u=u,
               parser="name_paren_org", votes=ctx["votes"](s))
    return [a] if a else []


@register("org_paren")
def parse_org_paren(line, u, ctx):
    s = clean_line(line)
    pattern = r"([가-힣]{2,5})\s*(\((?:[^()]|\([^()]*\))*\))(" + STAR + r"*)"
    out = []
    for m in re.finditer(pattern, s):
        org = m.group(2)[1:-1].strip()
        if not re.search(ORG_WORDS, org):
            continue
        a = author(m.group(1), markers=m.group(3), affiliation=org, line=s, u=u,
                   parser="org_paren", votes=ctx["votes"](s))
        if a:
            out.append(a)
    return out


@register("paren_roman_star")
def parse_paren_roman_star(line, u, ctx):
    s = clean_line(line)
    if len(s) > 120:
        return []
    out = []
    for p in re.split(r"[·․・∙]", s):
        m = re.fullmatch(r"([가-힣]{2,5})\s*\(([^)]{1,30})\)\s*((?:\^\{[•*†]+\}|[*†]+))", p.strip())
        if not m:
            return []
        a = author(m.group(1), markers=m.group(3), roman=m.group(2).strip(),
                   line=s, u=u, parser="paren_roman_star", votes=ctx["votes"](s))
        if a:
            out.append(a)
    return out


@register("name_space_org")
def parse_name_space_org(line, u, ctx):
    s = clean_line(line)
    m = _NAME_SPACE_ORG.fullmatch(s)
    if not m:
        return []
    a = author(norm(m.group(1)), affiliation=m.group(2), line=s, u=u,
               parser="name_space_org", votes=ctx["votes"](s))
    return [a] if a else []


@register("spaced_syllables_star")
def parse_spaced_syllables_star(line, u, ctx):
    s = clean_line(line)
    m = re.fullmatch(r"((?:[가-힣]\s+){5,}[가-힣])\s*(" + STAR + r"+)", s)
    if not m:
        return []
    syllables = re.findall(r"[가-힣]", m.group(1))
    n = len(syllables)
    size = 3 if n % 3 == 0 else 2 if n % 2 == 0 else 0
    if not (6 <= n <= 12 and size in (2, 3)):
        return []
    out = []
    for i in range(0, n, size):
        name = "".join(syllables[i:i + size])
        a = author(name, markers=list(m.group(2)), line=s, u=u,
                   parser="spaced_syllables_star", votes=ctx["votes"](s))
        if a:
            out.append(a)
    return out


@register("numbered_hangul")
def parse_numbered_hangul(line, u, ctx):
    s = clean_line(line)
    matches = list(_NUMBERED_HANGUL.finditer(s))
    if len(matches) < 2 or _NUMBERED_HANGUL.sub("", s).strip(_BYLINE_SEPARATORS):
        return []
    votes = ctx["votes"](s)
    if votes < 2 and not re.search(r"<sup>|[*†‡]", line, re.I):
        return []
    return [author(norm(name), markers=[number, *symbol], line=s, u=u,
                   parser="numbered_hangul", votes=votes)
            for name, number, symbol in (m.groups() for m in matches)]


@register("translated_cjk_byline")
def parse_translated_cjk_byline(line, u, ctx):
    s = clean_line(line)
    match = _TRANSLATED_CJK_BYLINE.fullmatch(s)
    if not match:
        return []
    return [author(norm(match[1]), markers=match[2], line=s, u=u,
                   parser="translated_cjk_byline", votes=ctx["votes"](s))]


def first_page_numbered_byline(channels, title, height):
    """Recognize bare numbered names between the title and the abstract."""
    if not title:
        return []
    found = {}
    for channel, blocks in channels.items():
        candidates = sorted((b for b in blocks if len(b.get("box") or ()) == 4),
                            key=lambda b: b["box"][1])
        for block in candidates:
            text = clean_line(block.get("text"))
            y = block["box"][1]
            if y <= title["box"][1] + .03 * height:
                continue
            if y > title["box"][3] + .16 * height:
                break
            if re.fullmatch(r"[\s#<〈〔【\[]*(?:국문\s*)?(?:초\s*록|요\s*약)[\s>〉〕】\]]*", text):
                break
            if block.get("cat") != "Text" or not text or len(text) > 85:
                continue
            matches = tuple((norm(name), number, marker) for name, number, marker in _NUMBERED_HANGUL.findall(text))
            if matches and not _NUMBERED_HANGUL.sub("", text).strip(_BYLINE_SEPARATORS):
                slots = found.setdefault(matches, {})
                slots.setdefault(channel, (block["box"], text))
    supported = [(matches, reads) for matches, reads in found.items() if len(reads) >= 2]
    if len(supported) != 1:
        return []
    matches, reads = supported[0]
    box, text = next(iter(reads.values()))
    return [author(name, markers=[number, *marker], line=text, u={"box": box},
                   parser="numbered_hangul", votes=len(reads)) for name, number, marker in matches]


@register("spaced_star_multi")
def parse_spaced_star_multi(line, u, ctx):
    s = clean_line(line)
    parts = [p.strip() for p in re.split(r"\s{2,}", s) if p.strip()]
    if len(parts) < 2:
        return []
    out = []
    for i, p in enumerate(parts):
        m = re.fullmatch(r"((?:[가-힣]\s*){2,4})\s*(" + STAR + r"*)\s*", p)
        if not m:
            return []
        name = re.sub(r"\s+", "", m.group(1))
        a = author(name, markers=m.group(2), line=s, u=u,
                   parser="spaced_star_multi", votes=ctx["votes"](s))
        if a:
            out.append(a)
    return out


@register("star_korean")
def parse_star_korean(line, u, ctx):
    s = clean_line(line)
    m = re.fullmatch(r"([가-힣]{2,5})\s*(" + STAR + r"+)\s*", s)
    if not m:
        return []
    a = author(m.group(1), markers=m.group(2), line=s, u=u,
               parser="star_korean", votes=ctx["votes"](s))
    return [a] if a else []


@register("dot_korean")
def parse_dot_korean(line, u, ctx):
    s = clean_line(line)
    parts = [p.strip() for p in re.split(MID, s) if p.strip()]
    out = []
    for p in parts:
        m = re.fullmatch(r"([가-힣]{2,5})\s*(" + STAR + r"*)\s*", p)
        if not m:
            return []
        a = author(m.group(1), markers=m.group(2), line=s, u=u,
                   parser="dot_korean", votes=ctx["votes"](s))
        if a:
            out.append(a)
    return out


@register("spaced_role")
def parse_spaced_role(line, u, ctx):
    s = clean_line(line)
    m = re.search(r"(?:" + ROLE_WORDS + r")\s+((?:[가-힣]\s+){1,4}[가-힣])\s*$", s)
    if not m:
        return []
    name = re.sub(r"\s+", "", m.group(1))
    if not 2 <= len(name) <= 5:
        return []
    a = author(name, role=m.group(0)[:m.end() - m.start() - len(m.group(1))].strip(),
               line=s, u=u, parser="spaced_role", votes=ctx["votes"](s))
    return [a] if a else []


@register("pure_korean")
def parse_pure_korean(line, u, ctx):
    s = clean_line(line)
    name = re.sub(r"\s+", "", s)
    if not re.fullmatch(r"[가-힣]{2,5}", name):
        return []
    a = author(name, line=s, u=u, parser="pure_korean", votes=ctx["votes"](s))
    return [a] if a else []


def channel_lines(root, doc, title, p0):
    """给定期望的标题框，取标题下方相对窗口内的原始行（unified + 三渠道）。"""
    h = float(p0.get("h") or 1)
    y0 = (title["box"][3] - .05 * h) if title else 0
    y1 = (title["box"][3] + .35 * h) if title else .55 * h
    out = []
    for u in p0.get("unified") or []:
        box = u.get("box") or [0, 0, 0, 0]
        if u.get("type") in ("Page-header", "Page-footer", "Page-number") or not (y0 <= box[1] <= y1):
            continue
        out.append((u.get("main_text") or "", u))
    path = os.path.join(root, doc, "merged", "page_0.json")
    if os.path.exists(path):
        for blocks in (load(path).get("channels") or {}).values():
            for b in blocks:
                box = b.get("box") or [0, 0, 0, 0]
                if y0 <= box[1] <= y1:
                    out.append((b.get("text") or "", {"box": box, "uid": None, "type": b.get("cat")}))
    if not out:
        # 首页只有页脚时（题名/署名整页落在 page_1），用 Section-header 作锚点继续找。
        for pi in (1, 2):
            mp = os.path.join(root, doc, "merged", "page_%d.json" % pi)
            if not os.path.exists(mp):
                continue
            page = load(mp)
            h = float(page.get("h") or 1)
            anchor = next((float((b.get("box") or [0, 0, 0, 0])[1])
                           for blocks in (page.get("channels") or {}).values()
                           for b in blocks if b.get("cat") == "Section-header"), None)
            if anchor is None:
                continue
            lo, hi = anchor - 10, anchor + .35 * h
            for blocks in (page.get("channels") or {}).values():
                for b in blocks:
                    box = b.get("box") or [0, 0, 0, 0]
                    if lo <= box[1] <= hi:
                        out.append((b.get("text") or "", {"box": box, "uid": None, "type": b.get("cat")}))
            if out:
                break
    # 题名被误识别成长段正文时，几何窗口会失效；补收短小的星标署名形态。
    seen_lines = {(t, tuple(u.get("box") or ())) for t, u in out}
    for pi in (0, 1):
        mp = os.path.join(root, doc, "merged", "page_%d.json" % pi)
        if not os.path.exists(mp):
            continue
        page = load(mp)
        h = float(page.get("h") or 1)
        for blocks in (page.get("channels") or {}).values():
            for b in blocks:
                box = b.get("box") or [0, 0, 0, 0]
                text = clean_line(b.get("text") or "")
                item = (text, tuple(box))
                if (box[1] <= .6 * h and item not in seen_lines
                        and re.fullmatch(r"[가-힣]{2,5}\s*" + STAR + r"+", text)):
                    seen_lines.add(item)
                    out.append((text, {"box": box, "uid": None, "type": b.get("cat")}))
    return out


def channel_votes(root, doc, line):
    key = norm(line)
    votes = 0
    for pi in (0, 1, 2):
        path = os.path.join(root, doc, "merged", "page_%d.json" % pi)
        if not os.path.exists(path):
            continue
        blocks_all = list((load(path).get("channels") or {}).values())
        if any(any(key and key in norm(b.get("text")) for b in blocks) for blocks in blocks_all):
            votes += 1
    return votes


def parse_by_profile(root, doc, p0, title, labels, known_names=()):
    """画像分派补捞：只接受有明确形态与渠道证据的作者，低置信的拒绝。"""
    votes_cache = {}
    def votes(line):
        k = norm(line)
        if k not in votes_cache:
            votes_cache[k] = channel_votes(root, doc, line)
        return votes_cache[k]
    ctx = {"votes": votes}
    known = {norm(n) for n in known_names}
    out, seen = [], set()
    for line, u in channel_lines(root, doc, title, p0):
        for raw in (line or "").splitlines():
            s = clean_line(raw)
            if len(s) > 120 or re.search(r"본\s*연구는|한다[.。]?$|있고[.。]?$|였다[.。]?$|제시하고자", s):
                continue
            if re.match(r"^(?:[IVXLCDM]+|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+)\s*[.)]\s+", s):
                continue
            style = dispatch(raw, labels)
            if not style or style not in PARSERS or style in DISABLED_RULES:
                continue
            if style == "numbered_hangul" and (not title or u.get("type") != "Text"
                    or u["box"][1] < title["box"][3] - 4):
                continue
            for a in PARSERS[style](raw, u, ctx) or []:
                key = norm(a["name"])
                if not key or key in seen or key in known:
                    continue
                if len(key) > 40 or "@" in key or re.search(r"\d", key):
                    continue
                # 跨渠道没有任何支持时不接受：画像未覆盖/证据不足 -> 弃权。
                if a["_confidence"] < .65:
                    continue
                seen.add(key)
                out.append(a)
    return out
