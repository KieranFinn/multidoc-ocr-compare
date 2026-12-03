# -*- coding: utf-8 -*-
"""Shared citation grammar and reference linking for layoutx."""
import re

from .common import AFFIL_HEAD, FOOTNOTE_CITE, NUMERIC_CITE_MIN, YEAR_OK, _foldv


def _sentences(t):
    """切句(一套规则): 句末标点(.。．!?)后随空白/行尾才切; 小数 \\d.\\d 与常见缩写
    (Fig. et al. p. pp. vol. no. Dr. Prof. Mr. Ms. St. vs. etc.) 不切; 失败兜底整块。"""
    t = (t or "").strip()
    if not t:
        return []
    prot = re.sub(r"\d\.\d", lambda m: m.group(0).replace(".", u"\x00"), t)
    prot = re.sub(r"(?i)\b(fig|et al|p|pp|vol|no|dr|prof|mr|ms|st|vs|etc)\.",
                  lambda m: m.group(0).replace(".", u"\x00"), prot)
    # 姓名首字母缩写(Liu, X. 2022 / Parmar, D. 2022): 单个大写字母后的点不是句末,
    # 否则 '(Liu, X. 2022)' 被切成两句, 括号失配导致引文全漏(2026-12-02 T06, 3 篇实证)。
    prot = re.sub(r"(?<=\b[A-Z])\.(?=\s)", lambda m: u"\x00", prot)
    parts = re.split(r"(?<=[.。．!?])\s+", prot)
    return [p.replace(u"\x00", ".").strip() for p in parts if p.strip()]


NARR = re.compile(r"([0-9A-Za-z가-힣一-鿿·.'\-]{2,40}?)[ ]?(\((?:19|20)\d{2}[a-z]?\))")
NUM_LOOSE = re.compile(r"\[\s*\d{1,3}(?:[,\-\s]\d{1,3})*\s*\]")
NUM_STRICT = re.compile(r"(?<![\[\d])\[\s*(\d{1,3})\s*\]")

# 韩语人文体例(2026-11-17 三批实证): 括注单元内 "이원상 2024" 作者+空格+年份(无逗号),
# 多引仍由 _split_top_level 按 ; 顶层拆分。锚定整单元 ^...$, 与既有逗号形态互斥分流。
_KO_AY = re.compile(r"^([0-9A-Za-z가-힣一-鿿·.'’\-]{2,40}?)\s+((?:19|20)\d{2}[a-z]?)$")
_SENT_CITE = (
    (u"narrative", NARR),
    (u"numeric", NUM_STRICT),
)


def _year_ok(y):
    return y[:4].isdigit() and int(y[:4]) in YEAR_OK


def _paren_cite(inner):
    """括注式判定: 括号内必须同时有(作者段)与(四位年份段)——只含年份的括号(如
    '(2015 개정교육과정)')在此自然出局, 回链比对兼任误报过滤器。返回 (author_token, year) 或 None。"""
    year = None
    segs = [s.strip() for s in inner.split(",") if s.strip()]
    for s in segs:
        m = re.search(r"(?:19|20)\d{2}[a-z]?", s)
        if m and _year_ok(m.group(0)):
            year = m.group(0)
    if year is None:
        return None
    for s in segs:
        if re.search(r"(?:19|20)\d{2}", s):
            # 作者与年份同段('이상원 2024, 556'): 段内含年不代表整段是年份段,
            # 先用 _KO_AY 从段内剥出作者+年(2026-12-02 收敛轮 T06, 18 篇实证)。
            _m = _KO_AY.match(s.strip())
            if _m and _year_ok(_m.group(2)):
                return _m.group(1).strip(), _m.group(2)
            continue   # 纯年份段不当作者
        if re.search(u"[A-Za-z가-힣一-鿿]{2}", s):
            return s, year
    # 韩语人文体例兜底: 单元整体是 '作者 年份'(无逗号, 多引已由 ; 顶层拆开)。
    # 只在逗号形态全部失败后尝试, 旧行为零改动(2026-11-17 三批实证: 历史/社会学科
    # '(이원상 2024; 박성수 2023)' 体例, 17 篇 QC 引文句/脚注 全空由此而起)。
    m = _KO_AY.match(inner.strip())
    if m:
        author = m.group(1).strip()
        if _year_ok(m.group(2)):
            return author, m.group(2)
    return None


def _narr_name_ok(name):
    """叙述式名字段: 至少含 2 个字母/韩文/汉字, 排除纯句尾碎片('는'/'과' 等)。"""
    core = re.sub(u"[^0-9A-Za-z가-힣一-鿿]", "", name or "")
    if re.match(r"^[a-z]", (name or "").strip()):
        return False
    return len(core) >= 2


def _author_fold(s):
    value = re.sub(r"\*", "", s or "").strip()
    value = re.sub(r"(?:\bet\s+al\.?|\betc\.?|외)\s*$", "", value, flags=re.I).strip()
    return _foldv(value)


def _edit_distance_le1(a, b):
    """有界 OCR 容错：只允许一次替换或单字符插入/删除。"""
    if a == b:
        return True
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    if len(a) > len(b):
        a, b = b, a
    if len(b) != len(a) + 1:
        return False
    i = j = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
        else:
            j += 1
            if j - i > 1:
                return False
    return True


def _author_matches(value, row):
    key = _author_fold(value)
    if key and key in row["af"]:
        return True
    if len(key) < 5:
        return False
    return any(_edit_distance_le1(key, _author_fold(k)) for k in row["akeys"])


def _fold_map(text):
    """返回折叠文本及每个折叠字符对应的原文下标，匹配后仍可精确切原文。"""
    folded, positions = [], []
    for i, ch in enumerate(text or ""):
        for out in _foldv(ch):
            folded.append(out)
            positions.append(i)
    return "".join(folded), positions


def _author_keys(r):
    """由本篇 references 生成作者定位键；机构只留全名，人名补常见姓氏形态。"""
    authors = [a for a in (r.get("authors") or []) if a]
    raw = (r.get("authors_raw") or "").strip()
    vals = list(authors)
    if raw and len(authors) <= 1:
        vals.append(raw)
    keys = set()
    for value in vals:
        value = re.sub(r"(?:\bet\s+al\.?|\betc\.?|외)\s*$", "", value.strip(), flags=re.I)
        value = value.strip(" ,.;·*")
        if len(_author_fold(value)) >= 2:
            keys.add(value)
        if not AFFIL_HEAD.search(value):
            tokens = [x for x in re.findall(r"[A-Za-z]+", value) if len(x) >= 2]
            for token in {tokens[0] if tokens else "", tokens[-1] if tokens else ""}:
                if len(token) >= 2:
                    keys.add(token)
    return sorted(keys, key=lambda x: (-len(_author_fold(x)), x))


def _narrative_reverse(sent, m, ridx):
    """用本篇同年作者键向左锚定叙述式边界，返回 (原文起点, 完整作者段)。"""
    year = m.group(2).strip("()")[:5]
    if not _year_ok(year):
        return None
    left = sent[:m.start(2)]
    folded, positions = _fold_map(left)
    best = None
    for row in ridx.rows:
        if row["y4"] != year[:4]:
            continue
        for key in row["akeys"]:
            k = _author_fold(key)
            if len(k) < 2:
                continue
            idx = folded.rfind(k)
            while idx >= 0:
                between = folded[idx + len(k):]
                if re.fullmatch(r"(?:etal\.?|etc\.?|외|[·*])*", between, re.I):
                    start = positions[idx]
                    name = left[start:].strip()
                    score = (row["yfull"] == year, len(k), idx)
                    if best is None or score > best[0]:
                        best = (score, start, name)
                    break
                idx = folded.rfind(k, 0, idx)
    if best is None:
        for token in re.finditer(r"[A-Za-z가-힣一-鿿]{5,}", left):
            key = _author_fold(token.group(0))
            between = _foldv(left[token.end():])
            if not re.fullmatch(r"(?:etal\.?|etc\.?|외|[·*])*", between, re.I):
                continue
            for row in ridx.rows:
                if row["y4"] != year[:4] or not _author_matches(key, row):
                    continue
                score = (row["yfull"] == year, len(key), token.start())
                if best is None or score > best[0]:
                    best = (score, token.start(), left[token.start():].strip())
    if best is None:
        latin = re.search(r"([A-ZÀ-Ý][A-Za-zÀ-ÿ'`-]+(?:\s+(?:et|and)\s+[A-ZÀ-Ý][A-Za-zÀ-ÿ'`-]+|\s+et\s+al\.)?)\s*$", left)
        if latin:
            return latin.start(), latin.group(1)
    return (best[1], best[2]) if best else None


def _split_top_level(text, separators=";；"):
    """按非嵌套分号切分，返回 (文本, 起点, 终点)。"""
    out, start, depth = [], 0, 0
    for i, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch in separators and depth == 0:
            out.append((text[start:i], start, i))
            start = i + 1
    out.append((text[start:], start, len(text)))
    return out


def _paren_hits(sent):
    """平衡括号扫描；多引括注逐单元返回不重叠的 (start,end,kind,(author,year))。"""
    # 全角括号归一化(2026-12-02 T06): 中文论文用 '（姜秀玉 2009）', 原扫描只认半角。
    # 逐字符替换保留 1:1 位置映射, 不影响返回的 offset。
    if u"（" in sent or u"）" in sent:
        sent = sent.replace(u"（", "(").replace(u"）", ")")
    hits, stack = [], []
    for i, ch in enumerate(sent):
        if ch == "(":
            stack.append(i)
        elif ch == ")" and stack:
            start = stack.pop()
            if stack:
                continue
            inner = sent[start + 1:i]
            units = _split_top_level(inner)
            parsed = []
            for text, a, b in units:
                got = _paren_cite(text)
                if got:
                    parsed.append((a, b, text, got))
            if not parsed:
                continue
            if len(units) == 1 and len(parsed) == 1:
                hits.append((start, i + 1, "parenthetical", parsed[0][3]))
                continue
            for a, b, text, got in parsed:
                lead = len(text) - len(text.lstrip())
                trail = len(text) - len(text.rstrip())
                hits.append((start + 1 + a + lead, start + 1 + b - trail,
                             "parenthetical", got))
    return hits


class _RefIndex(object):
    """references[] 对号索引: 作者键、原文折叠文本与完整年份。"""

    def __init__(self, refs):
        self.refs = refs or []
        self.rows = []
        for i, r in enumerate(self.refs):
            self.rows.append({
                "index": i, "num": r.get("num"), "uid": r.get("uid"),
                "page": (r.get("page") or 1),
                "af": _author_fold(r.get("authors_raw") or "; ".join(r.get("authors") or [])),
                "akeys": _author_keys(r),
                "yfull": r.get("year") or "",
                "y4": (r.get("year") or "")[:4],
            })
        self.max_num = max([r["num"] for r in self.rows if isinstance(r["num"], int)] or [0])

    def link_ay(self, author_tok, year, page):
        """作者+年份对号：完整年份后缀优先，再退四年前四位；多候选仍按页距取最近。
        返回 (best_row, n_candidates, matched_author, matched_year)。"""
        key = _author_fold(author_tok)
        y4 = year[:4]
        a_hits = [r for r in self.rows if key and key in r["af"]]
        if not a_hits:
            a_hits = [r for r in self.rows if r["y4"] == y4 and _author_matches(key, r)]
        full = [r for r in a_hits if r["yfull"] == year]
        exact = [r for r in a_hits if r["y4"] == y4]
        pool = full or exact or a_hits or [r for r in self.rows if r["y4"] == y4]
        if not pool:
            return None, 0, False, False
        best = min(pool, key=lambda r: abs((r["page"] or 1) - (page or 1)))
        return best, len(pool), bool(a_hits), any(r["y4"] == y4 for r in self.rows)

    def link_num(self, num, page):
        """数字式对号: 按 num 过滤(1632041 两段重复 1..13/1..14 由此消歧), 页距升序取最近。"""
        pool = [r for r in self.rows if r["num"] == num]
        if not pool:
            return None, 0
        return min(pool, key=lambda r: abs((r["page"] or 1) - (page or 1))), len(pool)


def _selftest():
    refs = [
        {"num": 1, "uid": "uA", "page": 30, "authors_raw": u"김교헌", "year": "2000",
         "authors": [u"김교헌"], "title": u"T1"},
        {"num": 2, "uid": "uB", "page": 30, "authors_raw": u"전현숙·손정락", "year": "2011",
         "authors": [u"전현숙", u"손정락"], "title": u"T2"},
        {"num": 1, "uid": "uC", "page": 36, "authors_raw": u"유재춘", "year": "1999",
         "authors": [u"유재춘"], "title": u"T3"},
    ]
    ridx = _RefIndex(refs)
    n_ok = 0
    # 1) 切句: 小数/缩写不切, 句末切
    ss = _sentences(u"결과는 3.5배였다. Kim et al. argued that stress. 다음 단계를 본다")
    ok1 = len(ss) == 3 and u"3.5" in ss[0] and u"et al. argued" in ss[1]
    # 2) 叙述式: 紧贴(년) 命中; 过远名字不命中为 parenthetical 或漏
    m = NARR.search(u"김교헌(2000)은 주장했다")
    ok2 = bool(m) and m.group(1) == u"김교헌"
    # 3) 括注式: 双要素过; 只年份出局
    ok3 = _paren_cite(u"김교헌, 2000") == (u"김교헌", u"2000") and _paren_cite(u"2015 개정교육과정") is None
    # 4) 对号: exact + 1632041 型重复 num 页距消歧
    best, nc, ma, my = ridx.link_ay(u"김교헌", "2000", 29)
    ok4 = best["uid"] == "uA" and ma and my
    best2, nc2 = ridx.link_num(1, 36)
    ok5 = best2["uid"] == "uC" and nc2 == 2   # num=1 两条, 按页距取 36 页的 uC
    # 6) 数字式严格形态: 纯数字过, 列表/紧贴违规不过
    ok6 = bool(NUM_STRICT.search(u"결과[12]로")) and not NUM_STRICT.search(u"[12, 15]") \
        and not NUM_STRICT.search(u"[[12]]")
    # 7) 名字碎片: '는' 之类不成立
    ok7 = not _narr_name_ok(u"는") and _narr_name_ok(u"김교헌")
    hard_refs = [
        {"uid": "uM", "num": 1, "page": 12, "authors_raw": "McCarty et al.",
         "authors": ["McCarty"], "year": "1998"},
        {"uid": "uC", "num": 2, "page": 12, "authors_raw": "Childs et al.",
         "authors": ["Childs"], "year": "1982"},
        {"uid": "uL", "num": 3, "page": 12, "authors_raw": "Lazaroff et al.",
         "authors": ["Lazaroff"], "year": "1982"},
        {"uid": "uB", "num": 4, "page": 12, "authors_raw": "Bigham et al.",
         "authors": ["Bigham"], "year": "1990"},
    ]
    hard = _RefIndex(hard_refs)
    # 8) 叙述式反向定位: 原 NARR 在此形态只抓 al.，词典恢复完整作者段和起点
    text8 = "McCarty et al. (1998)은 주장했다"
    m8 = NARR.search(text8)
    ok8 = _narrative_reverse(text8, m8, hard) == (0, "McCarty et al.")
    # 9) 多引括注: 三个独立原文 span，各自对号，不再首作者配末年份
    text9 = "(Childs et al., 1982; Lazaroff et al., 1982; Bigham *et al.*, 1990)"
    hits9 = _paren_hits(text9)
    linked9 = []
    for a, b, kind, got in hits9:
        author, year = got
        best9, _, _, _ = hard.link_ay(author, year, 1)
        linked9.append((text9[a:b], best9["uid"] if best9 else None))
    ok9 = len(hits9) == 3 and linked9 == [
        ("Childs et al., 1982", "uC"), ("Lazaroff et al., 1982", "uL"),
        ("Bigham *et al.*, 1990", "uB")]
    suffix_refs = [
        {"uid": "uNA", "authors_raw": "Nordstrom", "authors": ["Nordstrom"], "year": "1982a"},
        {"uid": "uNB", "authors_raw": "Nordstrom", "authors": ["Nordstrom"], "year": "1982b"},
    ]
    best10, _, _, _ = _RefIndex(suffix_refs).link_ay("Nordstrom", "1982b", 1)
    ok10 = best10["uid"] == "uNB"
    fuzzy_refs = [{"uid": "uF", "num": 14, "page": 13,
                   "authors_raw": "Filipek, L. H., Nordstrom, D. K. and Ficklin, W. H",
                   "authors": ["Filipek L. H", "Nordstrom D. K", "Ficklin W. H"],
                   "year": "1987"}]
    fuzzy = _RefIndex(fuzzy_refs)
    text11 = "Fillipek et al. (1987)은 보고했다"
    reverse11 = _narrative_reverse(text11, NARR.search(text11), fuzzy)
    best11, _, ma11, my11 = fuzzy.link_ay("Fillipek et al.", "1987", 12)
    ok11 = (reverse11 == (0, "Fillipek et al.") and best11["uid"] == "uF"
            and ma11 and my11 and not _author_matches("Kim", fuzzy.rows[0]))
    # 12) 韩语人文体例: '이원상 2024' 无逗号单元过; 多引 ; 拆分逐单元; 纯年份续引单元不出作者
    ok12 = _paren_cite(u"이원상 2024") == (u"이원상", u"2024") and _paren_cite(u"2015 개정교육과정") is None
    hits12 = _paren_hits(u"(이원상 2024; 박성수 2023)")
    ok12 = ok12 and [(h[3][0], h[3][1]) for h in hits12] == [(u"이원상", u"2024"),
                                                             (u"박성수", u"2023")]
    hits12b = _paren_hits(u"(박강 2018; 2015)")
    ok12 = ok12 and [h[3][0] for h in hits12b] == [u"박강"]
    oks = (ok1, ok2, ok3, ok4, ok5, ok6, ok7, ok8, ok9, ok10, ok11, ok12)
    for i, ok in enumerate(oks, 1):
        if ok:
            n_ok += 1
        else:
            print("FAIL [cspan case %d]" % i)
    print("cspan selftest: %d/%d PASS" % (n_ok, len(oks)))
    return n_ok == len(oks)

if __name__ == "__main__":
    raise SystemExit(0 if _selftest() else 1)
