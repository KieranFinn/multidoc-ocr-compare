import argparse
import base64
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path
import gzip
import html
import json
import re
import sys
import unicodedata as ud


_PIPE = Path(__file__).resolve().parents[1]
if str(_PIPE) not in sys.path:
    sys.path.insert(0, str(_PIPE))
from metapy.cspan import _split_top_level  # noqa: E402
from metapy.journals import journal_alias  # noqa: E402
from odps.typography import render_work_titles  # noqa: E402

DEFAULT_ROOTS = {
    "main": Path(__file__).resolve().parents[1],
    "KCI11_17": Path(r"E:\KCI11_17"),
    "1124": Path(r"E:\1124"),
}
FIELDS = [
    ("title", "韩文题名", "title", "a_title"),
    ("title_en", "英文题名", "title_en", "a_title_en"),
    ("abstract", "韩文摘要", "abstract", "a_abstract"),
    ("abstract_en", "英文摘要", "abstract_en", "a_abstract_en"),
    ("journal", "期刊", "journal", "j_title"),
    ("journal_en", "英文刊名", "journal_en", "j_title（拉丁字母刊名）"),
    ("authors", "作者", "authors[].name", "authors_raw[].author_name"),
    ("authors_en", "英文作者名", "authors[].roman / 拉丁字母署名", "authors_raw[].author_name_en"),
    ("affiliations", "机构", "affiliations / authors[].affiliation", "authors_raw[].affiliations"),
    ("keywords", "韩文关键词", "keywords", "a_keywords（含韩文项）"),
    ("keywords_en", "英文关键词", "keywords_en", "a_keywords（其余项）"),
    ("year", "出版年", "year", "a_year"),
    ("volume", "卷", "volume", "a_volume"),
    ("issue", "期", "issue", "a_issue"),
    ("pages", "页码", "pages", "a_page_range / 首尾页"),
    ("page_count", "页数", "pages（尾页 − 首页 + 1）", "a_page_count"),
    ("references", "参考文献", "references[].raw", "references_raw"),
]
TEXT_FIELDS = frozenset(key for key, *_ in FIELDS[:4])
NUMERIC_FIELDS = {"year", "volume", "issue", "pages", "page_count"}
KEYWORD_FIELDS = {"keywords", "keywords_en"}
AUTHOR_FIELDS = {"authors", "authors_en"}
LOCAL_COMPARED = {
    "title", "title_en", "abstract", "abstract_en", "journal", "journal_en",
    "authors", "affiliations", "keywords", "keywords_en", "year", "volume", "issue", "pages",
    "references",
}
ODPS_COMPARED = {
    "a_title", "a_title_en", "a_abstract", "a_abstract_en", "j_title",
    "authors_raw", "a_keywords", "a_year", "a_volume", "a_issue",
    "a_page_range", "a_first_page", "a_last_page", "a_page_count", "references_raw",
}
LOCAL_JOIN = {"doc"}
ODPS_JOIN = {"article_kci_id", "来源工作区", "对应文件名ID"}
STATES = {"same": "完全一致", "empty": "双方为空", "format": "仅格式／顺序差",
          "odps": "仅 ODPS 有", "layout": "仅本地有", "diff": "双方值不同",
          "alias": "同刊异名（有注册证据）"}
SHAPES = {"title_author_tail": "疑似混入作者署名", "title_near": "高相似待核（≥90%）",
          "contained": "包含／疑似截断", "text": "文字不同", "list": "条目不同",
          "number": "数值或范围不同"}
LANGUAGE_FLAGS = {
    "fallback": "本地韩文摘要沿用英文",
    "local_ko": "本地韩文列未检出韩文",
    "odps_ko": "ODPS 韩文列未检出韩文",
    "local_en": "本地英文列语种待核",
    "odps_en": "ODPS 英文列语种待核",
}
GAPS = {"missing_layout": "无本地产物", "missing_odps": "工作簿无匹配 ART",
        "unmatched": "ART 未匹配", "ambiguous": "ART 映射不唯一"}
KO = re.compile(r"[가-힣ᄀ-ᇿㄱ-ㆎ]")
LATIN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]")
PERSON_NAME_TOKEN = re.compile(r"^[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'’.\-]*$")
PERSON_ORG_WORD = re.compile(
    r"(?i)\b(?:team|systems?|agency|department|dept|division|bureau|office|center|centre|"
    r"laborator(?:y|ies)|institute|university|college|school|faculty|program(?:me)?|project|"
    r"group|compan(?:y|ies)|corp(?:oration)?|ltd|inc|foundation|association|society|campus|"
    r"polytechnic|maintenance|quality|research|academy|hospital|bank|committee|council|"
    r"ministry|service|solutions|technolog(?:y|ies)|industries|enterprise|studio|gallery|"
    r"library|museum|observatory|station|unit|section|branch|press|for|of|the)\b"
)
NULL = {"", "(空)", "（空）", "null", "none", "nan", "n/a", "-", "--", "[]", '""'}
MARKUP = re.compile(
    r"</?(?:b|strong|i|em|sup|sub|p|br|u|span)(?=\s|/?>)[^>]*>", re.I
)
PUNCT = frozenset(' .,;:!?"\'‘’“”·•⋅․‧…()[]{}<>〈〉《》「」『』【】–—-‐‑~～/\\、，。；：！？')
CONTROL = {0x200B: None, 0x200C: None, 0x200D: None, 0xFEFF: None,
           0x00AD: None, 0x0000: None}


def text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).replace("\r\n", "\n").replace("\r", "\n").strip()


def display(value):
    value = text(value)
    return "" if value.casefold() in NULL else value


def normalization(value, punctuation=True):
    value = render_work_titles(MARKUP.sub("", html.unescape(value)))
    value = ud.normalize("NFKC", value).casefold().translate(CONTROL)
    return "".join(char for char in value if not char.isspace() and (not punctuation or char not in PUNCT))


JOURNAL_TAIL = re.compile(r"\(([^()]*)\)$")
HANGUL_JOURNAL_DOT = re.compile(r"(?<=[가-힣])[·ㆍᆞ・∙](?=[가-힣])")


def journal_core(value):
    """NFKC + control/typographic whitespace removal, keeping brackets for structure."""
    value = ud.normalize("NFKC", value).translate(CONTROL)
    return "".join(char for char in value if not char.isspace())


def journal_repeat_is_format(local, odps):
    """True when a journal is repeated verbatim in a trailing parenthetical."""
    for repeated, plain in ((local, odps), (odps, local)):
        core = journal_core(repeated)
        match = JOURNAL_TAIL.search(core)
        if not match:
            continue
        body, tail = core[:match.start()], match.group(1)
        if body and body == tail == journal_core(plain):
            return True
    return False


def journal_dot_is_format(local, odps):
    left, right = (HANGUL_JOURNAL_DOT.sub("·", journal_core(value)) for value in (local, odps))
    return "·" in left and left == right


def load_json(path):
    with path.open(encoding="utf-8-sig") as f:
        return json.load(f)


def as_list(value, separators=None):
    if isinstance(value, str):
        val = display(value)
        if not val:
            return []
        try:
            value = json.loads(val)
        except (ValueError, TypeError):
            value = val
        if isinstance(value, str):
            value = re.split(separators, value) if separators else [value]
    return value if isinstance(value, list) else []


def field_value(meta, key):
    x = meta.get(key)
    return x.get("value") if isinstance(x, dict) else x


def strings(values):
    return [v for item in values if (v := display(item))]


def dedup(items):
    return list(dict.fromkeys(items))


def latin_person_name(value):
    """Structural guard: accept a Latin byline, reject institution-like prose."""
    value = re.sub(r"[*†‡]+", "", display(value))
    if not value or KO.search(value) or not LATIN.search(value) or re.search(r"\d", value):
        return False
    if PERSON_ORG_WORD.search(value):
        return False
    parts = [part.strip(" .,;:'’") for part in re.split(r"[\s,]+", value)]
    parts = [part for part in parts if part]
    return 2 <= len(parts) <= 4 and all(PERSON_NAME_TOKEN.fullmatch(part) for part in parts)


def _compact_roman(name, roman):
    """Keep a printed compact personal name only when it fits the paired Korean name."""
    if not re.fullmatch("[가-힣]{2,5}", name) or not re.fullmatch(r"[A-Za-z][A-Za-z·ㆍ⋅ -]{3,35}", roman):
        return False
    if not (re.search("[·ㆍ⋅-]", roman) or re.search("[a-z][A-Z]", roman)):
        return False
    # Splitting is used only to check the existing romanization. The report
    # displays the stored spelling and sends no comparison text to extraction.
    from localblocks.identity import relation

    expanded = re.sub(r"(?<=[a-z])(?=[A-Z])|[·ㆍ⋅-]", " ", roman)
    return latin_person_name(expanded) and relation(name, expanded) >= 2


def english_author_name(author):
    roman = display(author.get("roman"))
    name = display(author.get("name"))
    if roman and (latin_person_name(roman) or _compact_roman(name, roman)):
        return roman
    if name and latin_person_name(name):
        return name
    return ""


def span_length(value):
    match = re.fullmatch(r"(\d+)-(\d+)", numeric(display(value), "pages"))
    if match:
        first, last = map(int, match.groups())
        if 0 < first <= last:
            return last - first + 1
    return None


REF_INDEX = re.compile(r"^\s*(?:\[\d+\]|\d+[.)])\s*")
REF_TYPE = re.compile(r"^\s*\[[^\]]+\]\s*")
REF_DOI = re.compile(r"10\.\d{4,}/[^\s\"'”’<>]+", re.I)
REF_YEAR = re.compile(r"(?<![/\d])((?:19|20)\d{2})(?![\d/])")
REF_QUOTES = {"“": "”", "\"": "\"", "‘": "’", "「": "」", "『": "』", "〈": "〉", "《": "》"}
REF_AUTHOR_SPLIT = re.compile(r"\s*[·・,，;；、]\s*|\s+and\s+", re.I)
REF_PAREN_TAIL = re.compile(r"\s*[\[（(][^\]）)]{1,12}[\]）)]\s*$")
REF_PAGE_TAIL = re.compile(r"\s*:\s*\d+.*$")
REF_STATUS_LABELS = {"matched": "逐条对齐", "undecided": "无法判定",
                     "local_only": "仅本地", "odps_only": "仅 ODPS"}
REF_EVIDENCE_LABELS = {"doi": "DOI", "author": "作者", "year": "年份", "title": "题名",
                       "raw": "原文一致"}
REF_NOTE_LABELS = {
    "doi_title_diff": "DOI 一致但题名不同", "duplicate_doi": "重复 DOI",
    "author_mismatch": "作者不一致", "author_missing": "作者缺失",
    "title_diff": "题名不同", "title_missing": "题名缺失",
    "year_diff": "年份不同", "year_missing": "年份缺失", "ambiguous": "候选不唯一",
}


class ReferenceList(list):
    """Reference lines with the parsed per-entry evidence kept alongside."""

    def __init__(self, values=(), entries=None):
        super().__init__(values)
        self.entries = list(entries) if entries is not None else []


def ref_doi(raw):
    match = REF_DOI.search(raw or "")
    return normalization(match.group(0)) if match else ""


def ref_raw_key(raw):
    """NFKC + casefold + all-whitespace removal; punctuation is preserved."""
    value = ud.normalize("NFKC", raw or "").casefold()
    return "".join(char for char in value if not char.isspace())


def ref_year(raw):
    match = REF_YEAR.search(raw or "")
    return match.group(1) if match else ""


def ref_authors(value):
    if isinstance(value, str):
        value = REF_AUTHOR_SPLIT.split(value)
    names = []
    for name in value or ():
        name = normalization(display(name))
        if len(name) > 1 and "http" not in name and "검색" not in name:
            names.append(name)
    return dedup(names)


def ref_quote_title(raw):
    opening_at, closing = None, ""
    for opening, end in REF_QUOTES.items():
        found = raw.find(opening)
        if found >= 0 and (opening_at is None or found < opening_at):
            opening_at, closing = found, end
    if opening_at is None:
        return ""
    end_at = raw.find(closing, opening_at + 1)
    return raw[opening_at + 1:end_at if end_at >= 0 else len(raw)]


def ref_title_key(title, odps=False):
    title = REF_PAREN_TAIL.sub("", display(title).rstrip(". 。"))
    if odps:
        title = REF_PAGE_TAIL.sub("", title)
    return normalization(title)


def local_reference(entry):
    raw = display(entry.get("raw"))
    match = REF_YEAR.search(raw)
    prefix = raw[:match.start()] if match else ""
    authors = ref_authors(entry.get("authors")) or ref_authors(prefix.rstrip(". ,;：:"))
    title = display(entry.get("title"))
    quoted = ref_quote_title(raw)
    if quoted and (not title or normalization(title) in normalization(quoted)):
        title = quoted
    if not title and match:
        title = raw[match.end():]
    return dict(raw=raw, authors=authors, year=display(entry.get("year")) or ref_year(raw),
                title_norm=ref_title_key(title), doi=ref_doi(raw))


def odps_reference(raw):
    clean = REF_TYPE.sub("", REF_INDEX.sub("", raw))
    missing_author = clean.lstrip().startswith("/")
    clean = clean.lstrip(" /")
    parts = [part.strip() for part in clean.split(" / ")]
    authors = [] if missing_author else ref_authors(parts[0])
    title = ""
    if missing_author and parts:
        title = parts[0]
    elif len(parts) > 1:
        title = parts[2] if re.fullmatch(r"(?:19|20)\d{2}", parts[1]) and len(parts) > 2 else parts[1]
    if not title:
        match = REF_YEAR.search(clean)
        title = clean[match.end():].lstrip(" .") if match else clean
    return dict(raw=raw, authors=authors, year=ref_year(clean),
                title_norm=ref_title_key(title, odps=True), doi=ref_doi(clean))


def authors_compatible(left, right):
    for a in left or ():
        for b in right or ():
            if a == b:
                return True
            short, long = sorted((a, b), key=len)
            if len(short) >= 3 and long.startswith(short):
                return True
    return False


def match_references(local_entries, odps_entries):
    """Deterministic one-to-one alignment; partial evidence stays undecided."""
    result = {
        "local": [dict(status="local_only", evidence=[], note="", peer=0) for _ in local_entries],
        "odps": [dict(status="odps_only", evidence=[], note="", peer=0) for _ in odps_entries],
    }
    used_l, used_o = set(), set()

    def free_l(i):
        return i not in used_l and result["local"][i]["peer"] == 0

    def free_o(j):
        return j not in used_o and result["odps"][j]["peer"] == 0

    def pair(li, oi, status, evidence, note=""):
        if not (free_l(li) and free_o(oi)):
            return
        used_l.add(li)
        used_o.add(oi)
        item = dict(status=status, evidence=list(evidence), note=note, peer=oi + 1)
        result["local"][li] = item
        result["odps"][oi] = dict(item, peer=li + 1)

    def review(li=None, oi=None, evidence=(), note=""):
        if li is not None and free_l(li):
            result["local"][li] = dict(status="undecided", evidence=list(evidence),
                                       note=note, peer=oi + 1 if oi is not None else 0)
        if oi is not None and free_o(oi):
            result["odps"][oi] = dict(status="undecided", evidence=list(evidence),
                                      note=note, peer=li + 1 if li is not None else 0)

    # Fast path: identical normalized raw text is decisive on its own.
    # Consume duplicates in encounter order; everything already paired here is
    # invisible to the evidence-based rules below.
    raw_l, raw_o = defaultdict(list), defaultdict(list)
    for i, entry in enumerate(local_entries):
        if entry["raw"]:
            raw_l[ref_raw_key(entry["raw"])].append(i)
    for j, entry in enumerate(odps_entries):
        if entry["raw"]:
            raw_o[ref_raw_key(entry["raw"])].append(j)
    for key in sorted(raw_l.keys() & raw_o.keys()):
        for i, j in zip(raw_l[key], raw_o[key]):
            if free_l(i) and free_o(j):
                pair(i, j, "matched", ["raw"])

    doi_l, doi_o = defaultdict(list), defaultdict(list)
    for i, entry in enumerate(local_entries):
        if entry["doi"]:
            doi_l[entry["doi"]].append(i)
    for j, entry in enumerate(odps_entries):
        if entry["doi"]:
            doi_o[entry["doi"]].append(j)
    for key in sorted(doi_l.keys() | doi_o.keys()):
        left, right = [i for i in doi_l.get(key, ()) if free_l(i)], [j for j in doi_o.get(key, ()) if free_o(j)]
        if len(left) == len(right) == 1:
            a, b = local_entries[left[0]], odps_entries[right[0]]
            conflict = bool(a["title_norm"] and b["title_norm"] and a["title_norm"] != b["title_norm"])
            pair(left[0], right[0], "matched", ["doi"], "doi_title_diff" if conflict else "")
        else:
            for i in left:
                review(li=i, evidence=["doi"], note="duplicate_doi")
            for j in right:
                review(oi=j, evidence=["doi"], note="duplicate_doi")

    def bucket(entries, key_of):
        groups = defaultdict(list)
        for i, entry in enumerate(entries):
            key = key_of(entry)
            if key:
                groups[key].append(i)
        return groups

    def exact_key(entry):
        return (entry["year"], entry["title_norm"]) if entry["year"] and entry["title_norm"] else None

    left_groups, right_groups = bucket(local_entries, exact_key), bucket(odps_entries, exact_key)
    for key in sorted(left_groups.keys() | right_groups.keys()):
        left = [i for i in left_groups.get(key, ()) if free_l(i)]
        right = [j for j in right_groups.get(key, ()) if free_o(j)]
        if not left or not right:
            continue
        for i in left:
            candidates = [j for j in right if free_o(j) and
                          authors_compatible(local_entries[i]["authors"], odps_entries[j]["authors"])]
            if len(candidates) == 1:
                pair(i, candidates[0], "matched", ["author", "year", "title"])
        loose_l = [i for i in left if free_l(i)]
        loose_o = [j for j in right if free_o(j)]
        if loose_l and loose_o:
            for i in loose_l:
                review(li=i, oi=loose_o[0] if len(loose_o) == 1 else None,
                       evidence=["year", "title"],
                       note="author_mismatch" if len(loose_o) == 1 else "ambiguous")
            for j in loose_o:
                review(oi=j, evidence=["year", "title"], note="ambiguous")

    for i, left in enumerate(local_entries):
        if not free_l(i) or not (left["year"] and left["authors"]):
            continue
        candidates = [j for j, right in enumerate(odps_entries)
                      if free_o(j) and right["year"] == left["year"]
                      and authors_compatible(left["authors"], right["authors"])
                      and (not left["title_norm"] or not right["title_norm"]
                           or left["title_norm"] != right["title_norm"])]
        if len(candidates) == 1:
            j = candidates[0]
            note = "title_diff" if left["title_norm"] and odps_entries[j]["title_norm"] else "title_missing"
            review(i, j, ["author", "year"], note)

    for j, right in enumerate(odps_entries):
        if not free_o(j):
            continue
        candidates = [i for i, left in enumerate(local_entries)
                      if free_l(i) and right["year"] == left["year"]
                      and authors_compatible(left["authors"], right["authors"])]
        if len(candidates) == 1:
            review(candidates[0], j, ["author", "year"], "title_diff")

    for i, left in enumerate(local_entries):
        if not free_l(i) or not (left["title_norm"] and left["authors"]):
            continue
        candidates = [j for j, right in enumerate(odps_entries)
                      if free_o(j) and right["title_norm"] == left["title_norm"]
                      and authors_compatible(left["authors"], right["authors"])]
        if len(candidates) == 1:
            j = candidates[0]
            note = "year_diff" if left["year"] and odps_entries[j]["year"] else "year_missing"
            review(i, j, ["author", "title"], note)

    left_titles = bucket(local_entries, lambda e: e["title_norm"] or None)
    right_titles = bucket(odps_entries, lambda e: e["title_norm"] or None)
    for key in sorted(left_titles.keys() & right_titles.keys()):
        left = [i for i in left_titles[key] if free_l(i)]
        right = [j for j in right_titles[key] if free_o(j)]
        if not left or not right:
            continue
        if len(left) == len(right) == 1:
            review(left[0], right[0], ["title"], "author_missing")
        else:
            for i in left:
                review(li=i, evidence=["title"], note="ambiguous")
            for j in right:
                review(oi=j, evidence=["title"], note="ambiguous")
    return result


def reference_detail(local, odps, pairs):
    entries = []
    for side, values in (("local", local), ("odps", odps)):
        for i, raw in enumerate(values):
            item = pairs[side][i]
            entries.append(dict(
                side="本地" if side == "local" else "ODPS", no=i + 1, raw=raw,
                status=item["status"], statusLabel=REF_STATUS_LABELS[item["status"]],
                evidence=[REF_EVIDENCE_LABELS[value] for value in item["evidence"]],
                note=REF_NOTE_LABELS.get(item["note"], ""), peer=item["peer"]))
    summary = dict(
        matched=sum(1 for item in pairs["local"] if item["status"] == "matched"),
        undecided=sum(1 for item in pairs["local"] if item["status"] == "undecided"),
        localOnly=sum(1 for item in pairs["local"] if item["status"] == "local_only"),
        odpsOnly=sum(1 for item in pairs["odps"] if item["status"] == "odps_only"))
    return dict(summary=summary, entries=entries)


def aff_key(value):
    return normalization(value, punctuation=False)


AFFILIATION_MARK = re.compile(r"[*†‡]+")
AFFILIATION_LEAD = re.compile(r"^\s*(?:[●○▪▫•⋅․‧\-–—]+|\d+[.)、]+)\s*")
AFFILIATION_SPLIT = re.compile(r"[\s·・•⋅․‧,，;；]+")
AFFILIATION_EDGE = "·・•⋅․‧,，;； "


def affiliation_value(item):
    return item.get("value") or item.get("name") if isinstance(item, dict) else item


def affiliation_name_keys(author_rows, values):
    """Names that may be glued to an affiliation, plus their normalized keys."""
    names = set()
    for author in author_rows:
        for key in ("name", "roman"):
            value = AFFILIATION_MARK.sub("", display(author.get(key)))
            if value:
                names.add(value.strip())
    for item in values:
        for token in AFFILIATION_SPLIT.split(display(affiliation_value(item))):
            if AFFILIATION_MARK.search(token):
                value = AFFILIATION_MARK.sub("", token).strip()
                if value:
                    names.add(value)
    names = {name for name in names if name}
    return names, {aff_key(name) for name in names}


def clean_affiliation(value, names, keys):
    raw = AFFILIATION_LEAD.sub("", display(value))
    if not raw:
        return ""
    raw = AFFILIATION_MARK.sub("", raw)
    for name in sorted(names, key=len, reverse=True):
        pattern = r"(?<![\w])" + re.escape(name) + r"(?=\s|[·・•⋅․‧,，;；]|$)"
        raw = re.sub(pattern, "", raw, flags=re.I)
    raw = re.sub(r"\s+", " ", raw).strip().strip(AFFILIATION_EDGE)
    return "" if not raw or aff_key(raw) in keys else raw


def local_fields(meta):
    data = {key: field_value(meta, key) for key, *_ in FIELDS}
    author_rows = [a for a in as_list(meta.get("authors")) if isinstance(a, dict)]
    data["authors"] = strings(a.get("name") for a in author_rows)
    data["authors_en"] = strings(english_author_name(a) for a in author_rows)
    data["page_count"] = span_length(data["pages"])
    all_orgs = as_list(meta.get("affiliations")) + [a.get("affiliation") for a in author_rows]
    names, keys = affiliation_name_keys(author_rows, all_orgs)
    cleaned = (clean_affiliation(affiliation_value(item), names, keys) for item in all_orgs)
    data["affiliations"] = dedup(value for value in cleaned if value)
    for field in ("keywords", "keywords_en"):
        data[field] = strings(as_list(meta.get(field), r"[,;；\n]+"))
    entries = [local_reference(x) for x in as_list(meta.get("references")) if isinstance(x, dict)]
    entries = [entry for entry in entries if entry["raw"]]
    data["references"] = ReferenceList((entry["raw"] for entry in entries), entries)
    return data


def author_order(row):
    try:
        return int(row.get("author_order"))
    except (ValueError, TypeError):
        return 999


def odps_fields(row):
    data = {key: row.get(col) for key, _, _, col in FIELDS}
    j = display(row["j_title"])
    data["journal_en"] = j if LATIN.search(j) and not KO.search(j) else ""
    authors = sorted((a for a in as_list(row["authors_raw"]) if isinstance(a, dict)), key=author_order)
    data["authors"] = strings(a.get("author_name") for a in authors)
    data["authors_en"] = strings(a.get("author_name_en") for a in authors)
    data["affiliations"] = dedup(strings(org for a in authors for org in as_list(a.get("affiliations"))))
    keywords = strings(as_list(row["a_keywords"], r"[,;；\n]+"))
    # 原库 90 条空标记均为字面量 \N；只剔除空白规范化后恰为 \N 的整项，
    # 保留 \n、全角斜杠写法及含该片段的正常关键词。
    keywords = [k for k in keywords if re.sub(r"\s+", "", k) != "\\N"]
    data["keywords"] = [k for k in keywords if KO.search(k)]
    data["keywords_en"] = [k for k in keywords if not KO.search(k)]
    data["pages"] = row["a_page_range"]
    if not display(data["pages"]):
        a, b = display(row["a_first_page"]), display(row["a_last_page"])
        if a and b:
            data["pages"] = f"{a}-{b}" if a != b else a
    refs = as_list(row["references_raw"])
    entries = []
    for entry in refs:
        raw = " / ".join(strings(entry.values())) if isinstance(entry, dict) else display(entry)
        if raw:
            entries.append(odps_reference(raw))
    data["references"] = ReferenceList((entry["raw"] for entry in entries), entries)
    return data


def numeric(value, key):
    value = ud.normalize("NFKC", value).strip()
    if key == "pages":
        match = re.fullmatch(r"\s*(?:pp?\.?\s*)?(\d+)\s*([-–—~～]\s*(\d+))?\s*", value, re.I)
        if match:
            return f"{int(match[1])}-{int(match[3] or match[1])}"
    elif re.fullmatch(r"[+]?\d+(?:\.0+)?", value):
        return str(int(float(value)))
    return normalization(value, punctuation=False)


def list_key(value, field):
    if field == "references":
        value = re.sub(r"^\s*(?:\[\d+\]|\d+[.)])\s*", "", value)
    return normalization(value)


TYPOGRAPHIC_VARIANTS = str.maketrans("・･⸱―‒", "···--")
LATIN_TITLE_APOSTROPHE = re.compile(r"(?<=[A-Za-z])\x60(?=[A-Za-z])")
# U+6DF8 and U+6E05 are documented CJK variants (RFC 3743, language variant tables).
ENGLISH_TITLE_HAN_VARIANTS = str.maketrans({"淸": "清"})
TITLE_REVIEW_SIMILARITY = 0.90
MARKDOWN_EMPHASIS = re.compile(r"(?<![\w*])(\*{1,2})(?![\s*])([^*\r\n]+?)(?<!\s)\1(?![\w*])")
TITLE_NOTE = re.compile(
    r"(?:(?<=[가-힣]{2})|(?<=[^\W\d_]{3}))\s*[*†‡]{1,3}"
    r"(?=\s*(?:$|[：:–—―（(])|\s+-\s+)"
)
AUTHOR_NOTE = re.compile(r"\s*[*†‡]+$")


def comparison_key(field, value):
    """Return a field-specific comparison value without changing the displayed value."""
    if isinstance(value, list):
        items = [list_key(item, field) for item in value]
        if field == "affiliations" or field in KEYWORD_FIELDS:
            return set(items)
        if field in AUTHOR_FIELDS:
            return Counter(items)
        return items
    if field in NUMERIC_FIELDS:
        return numeric(value, field)
    return normalization(value)


def normalize_typography(field, value):
    if field == "title_en":
        value = LATIN_TITLE_APOSTROPHE.sub("'", value).translate(ENGLISH_TITLE_HAN_VARIANTS)
    if field in TEXT_FIELDS:
        value = MARKDOWN_EMPHASIS.sub(r"\2", value)
    if field in ("title", "title_en"):
        value = TITLE_NOTE.sub("", value)
    if field in AUTHOR_FIELDS:
        name = AUTHOR_NOTE.sub("", value)
        if latin_person_name(name) or re.fullmatch(r"[가-힣]{2,5}", re.sub(r"\s+", "", name)):
            value = name
    return value.translate(TYPOGRAPHIC_VARIANTS)


def typographic_key(field, value):
    """Compare additional layout variants while retaining list item boundaries."""
    if not isinstance(value, list):
        return comparison_key(field, normalize_typography(field, value))
    if field in KEYWORD_FIELDS:
        # Decode entities before looking for separators, and retain semicolons inside terms.
        value = [
            part for item in value
            for part, _, _ in _split_top_level(ud.normalize("NFKC", html.unescape(item)))
            if part.strip()
        ]
    return comparison_key(field, [normalize_typography(field, item) for item in value])


def language_flags(field, left, right, meta):
    if field not in TEXT_FIELDS:
        return []
    flags = []
    if field == "abstract":
        abstract = meta.get("abstract")
        if isinstance(abstract, dict) and (abstract.get("confidence") or {}).get("fallback_from") == "abstract_en":
            flags.append("fallback")
    if field in ("title", "abstract"):
        for side, value in (("local", left), ("odps", right)):
            if value and not KO.search(value):
                flags.append(side + "_ko")
    else:
        for side, value in (("local", left), ("odps", right)):
            if not value:
                continue
            hangul = len(KO.findall(value))
            latin = len(LATIN.findall(value))
            if not latin or (hangul >= 3 and hangul > latin):
                flags.append(side + "_en")
    return flags


def title_author_suffix(title, other_key, names):
    """Look for a whole known byline after an otherwise matching English title."""
    if len(other_key) < 6:
        return ""
    for name in names:
        if not latin_person_name(name):
            continue
        word_count = len(name.split())
        parts = title.rsplit(None, word_count)
        if len(parts) != word_count + 1:
            continue
        tail = " ".join(parts[1:])
        if (typographic_key("title_en", parts[0]) == other_key
                and typographic_key("authors_en", tail) == typographic_key("authors_en", name)):
            return tail
    return ""


def english_title_review(left, right, left_key, right_key, contained, author_names):
    author = title_author_suffix(left, right_key, author_names)
    side = "local"
    if not author:
        author = title_author_suffix(right, left_key, author_names)
        side = "odps"
    score = SequenceMatcher(None, left_key, right_key, autojunk=False).ratio()
    if not author and score < TITLE_REVIEW_SIMILARITY:
        return "", None

    # Use original character positions so the report can show what each side actually says.
    edits = [
        [start, end, other_start, other_end]
        for op, start, end, other_start, other_end
        in SequenceMatcher(None, left, right, autojunk=False).get_opcodes()
        if op != "equal"
    ]
    detail = dict(kind="title_review", similarity=score, contained=contained, edits=edits)
    if author:
        detail.update(author=author, side=side)
        return "title_author_tail", detail
    return "title_near", detail


def printed_name_order(local, odps, meta):
    """Require a complete ordered byline and identical spelling under one surname rotation."""
    from layoutx.roman_names import _tail_surname_variants

    authors = meta.get("authors") or []
    if not authors or not len(authors) == len(local) == len(odps):
        return False
    if not all(isinstance(a, dict) and english_author_name(a) == name for a, name in zip(authors, local)):
        return False

    def variants(name, family):
        if not re.fullmatch(r"[A-Za-z]+(?:[ ,\-]+[A-Za-z]+){1,4}", name):
            return set()
        tokens = re.findall(r"[a-z]+", name.lower())
        options = set()
        for pos in (0, -1):
            rest = tokens[1:] if pos == 0 else tokens[:-1]
            if tokens[pos] in family and len("".join(rest)) >= 3:
                options.add((tokens[pos], "".join(rest), pos))
        return options

    changed = False
    for author, left, right in zip(authors, local, odps):
        if normalization(left) == normalization(right):
            continue
        native = display(author.get("name"))
        if not re.fullmatch(r"[가-힣]{2,4}", native):
            return False
        family = _tail_surname_variants(native) or set()
        a, b = variants(left, family), variants(right, family)
        if len(a) != 1 or len(b) != 1:
            return False
        surname, given, position = a.pop()
        if (surname, given, -1 - position) not in b:
            return False
        changed = True
    return changed


def _english_journal_alias(left, right, meta, odps_year):
    """Use the primary journal's registered identity, never a free-standing acronym."""
    primary = display(field_value(meta, "journal"))
    if not all(LATIN.search(s) and not KO.search(s) for s in (left, right, primary)):
        return
    local_year = display(field_value(meta, "year"))
    year = display(odps_year) or local_year
    if not year or (local_year and year != local_year):
        return
    volume = numeric(display(field_value(meta, "volume")), "volume")
    evidence = journal_alias(primary, right, year, local_volume=volume)
    if evidence and journal_alias(left, right, year, local_volume=volume) is evidence:
        return evidence


def compare(field, local, odps, meta, odps_year=None, *, odps_authors_en=(), allow_english_alias=True):
    shape = ""
    alias_row = None
    raw_local = "\n".join(local) if isinstance(local, list) else display(local)
    raw_odps = "\n".join(odps) if isinstance(odps, list) else display(odps)
    lv, ov = render_work_titles(raw_local), render_work_titles(raw_odps)
    flags = language_flags(field, lv, ov, meta)
    ref_detail = None
    if field == "references":
        local_entries = getattr(local, "entries", None)
        odps_entries = getattr(odps, "entries", None)
        if local_entries is None:
            local_entries = [local_reference({"raw": value}) for value in local] if isinstance(local, list) else []
        if odps_entries is None:
            odps_entries = [odps_reference(value) for value in odps] if isinstance(odps, list) else []
        pairs = match_references(local_entries, odps_entries)
        ref_detail = reference_detail(local, odps, pairs)
    if not lv and not ov:
        status = "empty"
    elif not lv:
        status = "odps"
    elif not ov:
        status = "layout"
    elif local == odps or (not isinstance(local, list) and not isinstance(odps, list) and raw_local == raw_odps):
        status = "same"
    elif field == "references":
        aligned = ref_detail["summary"]["matched"] == len(local) == len(odps)
        status, shape = ("format", "") if aligned else ("diff", "list")
    elif isinstance(local, list) and isinstance(odps, list):
        left, right = comparison_key(field, local), comparison_key(field, odps)
        status, shape = ("format", "") if left == right else ("diff", "list")
    elif field in NUMERIC_FIELDS:
        left, right = comparison_key(field, lv), comparison_key(field, ov)
        status, shape = ("format", "") if left == right else ("diff", "number")
    elif field == "journal" and (journal_repeat_is_format(lv, ov) or journal_dot_is_format(lv, ov)):
        status = "format"
    elif field == "journal" and (alias_row := journal_alias(
            lv, ov, display(odps_year) or display(field_value(meta, "year")),
            local_volume=numeric(display(field_value(meta, "volume")), "volume"))):
        # JX-03: 注册证据齐全的同刊异名单列; 原值不改, 形态仍记 text。
        status, shape = "alias", "text"
    else:
        a, b = comparison_key(field, lv), comparison_key(field, ov)
        if a and a == b:
            status = "format"
        else:
            status, shape = "diff", "text"
            if field in TEXT_FIELDS:
                short, long = sorted((a, b), key=len)
                min_chars = 30 if field.startswith("abstract") else 6
                if len(short) >= min_chars and len(short) / len(long) >= .35 and short in long:
                    shape = "contained"
    if status == "diff" and field != "references":
        left, right = (local, odps) if isinstance(local, list) and isinstance(odps, list) else (lv, ov)
        a, b = typographic_key(field, left), typographic_key(field, right)
        if a and a == b:
            status, shape = "format", ""
        elif (field == "journal_en" and allow_english_alias
              and (alias_row := _english_journal_alias(lv, ov, meta, odps_year))):
            status, shape = "alias", "text"
        elif (field == "authors_en" and isinstance(local, list) and isinstance(odps, list)
              and printed_name_order(local, odps, meta)):
            return ["format", "", flags, lv, ov, None, {"kind": "printed_name_order_v1"}]
        elif field == "title_en":
            local_names = (english_author_name(row) for row in as_list(meta.get("authors"))
                           if isinstance(row, dict))
            author_names = dict.fromkeys([*odps_authors_en, *local_names])
            review_shape, review = english_title_review(lv, ov, a, b, shape == "contained", author_names)
            if review is not None:
                return [status, review_shape, flags, lv, ov, None, review]
    if field == "references":
        # Count real entries, not wrapped lines in a bibliography.
        sizes = [len(local), len(odps)]
        return [status, shape, flags, lv, ov, sizes, ref_detail]
    if alias_row is not None:
        detail = dict(kind="alias", main=alias_row["main"], tail=alias_row["tail"],
                      kci=alias_row["kci"], issn=alias_row.get("issn", ""),
                      eissn=alias_row.get("eissn", ""), doiPrefix=alias_row.get("doi_prefix", ""),
                      years=list(alias_row.get("years", ())), cross=alias_row.get("cross", 0),
                      evidence=alias_row["evidence"])
        if field == "journal_en":
            detail.update(rule="english_registered_v1", matchedYear=display(odps_year) or display(field_value(meta, "year")),
                          printedJournal=display(field_value(meta, "journal")))
        if "volumes" in alias_row:
            detail["matchedVolume"] = display(field_value(meta, "volume"))
        return [status, shape, flags, lv, ov, None, detail]
    return [status, shape, flags, lv, ov, None]


def load_odps(book, roots):
    import openpyxl  # 只有真正读工作簿才需要; 比对逻辑与测试可在裸环境下导入
    wb = openpyxl.load_workbook(book, read_only=True, data_only=True)
    lookup = {}
    ws_maps = {ws: defaultdict(set) for ws in roots}
    ws_arts = {ws: set() for ws in roots}
    try:
        rows = iter(wb["ODPS原库条目"].values)
        columns = next(rows)
        for values in rows:
            row = dict(zip(columns, values))
            art = display(row["article_kci_id"])
            assert re.fullmatch(r"ART\d+", art) and art not in lookup, art
            lookup[art] = row
            for ws in re.split(r"[,，;；\s]+", display(row["来源工作区"])):
                assert ws in roots, ws
                ws_arts[ws].add(art)
                for doc in re.split(r"[,，;；\s]+", text(row["对应文件名ID"])):
                    if doc:
                        ws_maps[ws][doc].add(art)
    finally:
        wb.close()
    return lookup, ws_maps, ws_arts


def choose_match(ws, doc, meta, lookup, ids, ws_arts, legacy):
    arts = ids.get(doc, ())
    if len(arts) > 1:
        return "", "", "ambiguous"
    if arts:
        return next(iter(arts)), "工作簿文件 ID", ""
    if ws == "main" and doc in legacy:
        art = legacy[doc]
        if art not in lookup:
            return art, "旧报告 ART 映射", "missing_odps"
        if art in ws_arts:
            return art, "旧报告 ART 映射", ""
    fi = re.fullmatch(r"KCI_FI(\d+)_(\d{4})", doc)
    if fi:
        art = "ART" + fi[1]
        odps = lookup.get(art)
        if odps and art in ws_arts and text(odps.get("a_year")) == fi[2]:
            left, right = sorted((normalization(display(field_value(meta, "title"))),
                                  normalization(display(odps.get("a_title")))), key=len)
            if len(left) >= 8 and len(left) / len(right) >= .50 and (left in right):
                return art, "FI 编号、年份与题名交叉核对", ""
    return "", "", "unmatched"


def inventory_filled(value):
    if isinstance(value, dict):
        return inventory_filled(value["value"]) if "value" in value else bool(value)
    if isinstance(value, (list, tuple)):
        return bool(value)
    if isinstance(value, str):
        return bool(display(value))
    return value is not None


def add_inventory(totals, record):
    for key, value in record.items():
        stat = totals.setdefault(key, [0, 0])
        stat[0] += 1
        stat[1] += inventory_filled(value)


def local_metadata_root(root):
    """报表读取与工作台发布共用同一份当前元数据，避免旧镜像滞后。"""
    return Path(root) / "out"


def build(book, output, roots, main_map):
    lookup, references, workspace_arts = load_odps(book, roots)
    legacy = load_json(main_map) if main_map else {}
    records, gaps, coverage = [], [], []
    viewers = {}
    inventory = {"local": {ws: {} for ws in roots}, "ODPS": {ws: {} for ws in roots}}
    overall_odps = {}
    for row in lookup.values():
        add_inventory(overall_odps, row)
    inventory["ODPS"]["all"] = overall_odps
    used_art_by_workspace = defaultdict(set)
    for ws, root in roots.items():
        local = {p.parent.name: p for p in local_metadata_root(root).glob("*/metadata.json")
                 if not p.parent.name.startswith("demo_")}
        active = set(local)
        counts, stamps = Counter(), []
        for art in workspace_arts[ws]:
            add_inventory(inventory["ODPS"][ws], lookup[art])
        for doc, artifact in sorted(local.items()):
            meta = load_json(artifact)
            assert meta["doc"] == doc and LOCAL_COMPARED <= meta.keys(), artifact
            add_inventory(inventory["local"][ws], meta)
            generated = display(meta.get("generated"))
            if generated:
                stamps.append(generated)
            art, basis, gap = choose_match(ws, doc, meta, lookup, references[ws], workspace_arts[ws], legacy)
            title = display(field_value(meta, "title"))
            if gap:
                gaps.append([ws, doc, art, gap, title, basis])
                counts[gap] += 1
                continue
            assert art not in used_art_by_workspace[ws], (ws, art, doc)
            used_art_by_workspace[ws].add(art)
            row = lookup[art]
            local_data, odps_data = local_fields(meta), odps_fields(row)
            matches = [compare(field, local_data[field], odps_data[field], meta,
                               odps_year=odps_data["year"] if field in ("journal", "journal_en") else None,
                               odps_authors_en=odps_data["authors_en"])
                       for field, *_ in FIELDS]
            records.append([ws, doc, art, title or display(row["a_title"]), basis, generated, matches,
                            [display(local_data["title_en"]), display(odps_data["title_en"]),
                             display(row["a_title"])]])
            viewer = local_metadata_root(root) / doc / "viewer_compare.html"
            if viewer.is_file():
                viewers[ws + "/" + doc] = viewer.as_uri()
            counts["matched"] += 1
        for doc, arts in references[ws].items():
            if doc not in local and not (arts & used_art_by_workspace[ws]):
                art = next(iter(arts)) if len(arts) == 1 else ""
                gaps.append([ws, doc, art, "missing_layout",
                             display(lookup.get(art, {}).get("a_title")), "工作簿文件 ID"])
                counts["missing_layout"] += 1
        coverage.append(dict(ws=ws, active=len(active), layout=len(local),
                             odps=len(workspace_arts[ws]), matched=counts["matched"],
                             noLayout=counts["missing_layout"],
                             noMatch=counts["missing_odps"] + counts["unmatched"] + counts["ambiguous"],
                             first=min(stamps, default=""), last=max(stamps, default="")))
    assert sum(c["layout"] for c in coverage) == len(records) + sum(c["noMatch"] for c in coverage)
    assert sum(c["noLayout"] + c["noMatch"] for c in coverage) == len(gaps)
    assert len({(r[0], r[1]) for r in records}) == len(records)
    assert all(len(row[6]) == len(FIELDS) for row in records)
    fields = {key: dict(label=label, local=local, odps=odps) for key, label, local, odps in FIELDS}
    combined = defaultdict(lambda: [0, 0])
    for stats in inventory["local"].values():
        for key, pair in stats.items():
            combined[key][0] += pair[0]
            combined[key][1] += pair[1]
    inventory["local"]["all"] = dict(combined)
    assert len(inventory["ODPS"]["all"]) == 35
    inventory_use = {"local": dict(compared=sorted(LOCAL_COMPARED), join=sorted(LOCAL_JOIN)),
                     "ODPS": dict(compared=sorted(ODPS_COMPARED), join=sorted(ODPS_JOIN))}
    payload = dict(fields=fields, states=STATES, shapes=SHAPES, flags=LANGUAGE_FLAGS,
                   inventory=inventory, inventoryUse=inventory_use,
                   gapStates=GAPS, workspaces=list(roots), coverage=coverage, odpsTotal=len(lookup),
                   records=records, gaps=gaps, viewers=viewers)
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    packed = base64.b64encode(gzip.compress(serialized.encode("utf-8"), compresslevel=6)).decode("ascii")
    rendered = Path(__file__).with_name("report.html").read_text(encoding="utf-8").replace("<!-- KCI_DATA -->", packed)
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_name("." + output.name + ".tmp")
    try:
        temp.write_text(rendered, encoding="utf-8")
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
    print("REPORT", output, output.stat().st_size)
    print("COVERAGE", json.dumps(coverage, ensure_ascii=False))
    for i, (key, *_rest) in enumerate(FIELDS):
        print(key, Counter(record[6][i][0] for record in records),
              Counter(flag for record in records for flag in record[6][i][2]))
    print("ALL", Counter(cell[0] for record in records for cell in record[6]))


def main():
    parser = argparse.ArgumentParser(description="Generate the local extraction and ODPS comparison report")
    parser.add_argument("--workbook", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--main-map", type=Path, help="Optional existing local document-to-ART mapping")
    parser.add_argument("--workspace", action="append", default=[], metavar="NAME=PATH",
                        help="Override the main, KCI11_17 or 1124 workspace path")
    args = parser.parse_args()
    roots = dict(DEFAULT_ROOTS)
    for override in args.workspace:
        name, separator, path = override.partition("=")
        if not separator or not path or name not in roots:
            parser.error("--workspace must be main, KCI11_17 or 1124 followed by =PATH")
        roots[name] = Path(path)
    for name, path in roots.items():
        if not (path / "out").is_dir():
            parser.error("Missing out directory for %s: %s" % (name, path))
    build(args.workbook, args.output, roots, args.main_map)


if __name__ == "__main__":
    assert compare("title", "가나다！", "가 나 다", {})[:2] == ["format", ""]
    assert compare("title_en", "The complete native article", "The complete native article: A case study", {})[:2] == ["diff", "contained"]
    assert compare("issue", 1, "01", {})[0] == "format"
    assert span_length("31–40") == 10 and span_length("S1-S6") is None and span_length("5-4") is None
    assert compare("authors_en", ["First, Last"], ["Other Name"], {})[0] == "diff"
    assert inventory_filled(False) and not inventory_filled("[]")
    assert compare("references", [], ["Entry 1\nContinuation"], {})[-2] == [0, 1]
    assert compare("abstract", "English fallback", "예시", {"abstract": {"confidence": {"fallback_from": "abstract_en"}}})[2] == ["fallback", "local_ko"]
    main()
