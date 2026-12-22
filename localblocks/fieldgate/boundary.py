"""Field boundary conflicts. Never synthesize edits or override upstream abstentions."""

import re

from .candidates.core import norm, page_of
from .candidates.roles import _SEASON

_NAME = re.compile(r"[가-힣]{2,5}")
_INSTITUTION = re.compile(r"대학교|대학원|병원|연구소|연구원|연구센터|연구회|학교|학과|학부|센터|재단")
_POST = re.compile(
    r"(?:^|\s)(?:조교|부처장|이사장|연구\s*위원|초빙교원|활동가|연구관|수퍼바이저|실장|팀장|회장|학장|교사|기자|편집장|목사|변호사|강사|부장|원장|교수|박사|고문|의장|소장|연구교수|연구원)\s*$"
)
_CREDIT = re.compile(
    r"(?i)^(?:this\s+(?:research|project|work|study|paper|article)\s+(?:is|was|has\s+been)\s+(?:financially\s+|partially\s+|in\s+part\s+)?(?:supported|funded|sponsored)\s+by|(?:acknowledg(?:e)?ments?|funding)\s*[:：])"
)
_DEGREE = re.compile(
    r"(?i)(?:\b(?:university|faculty|school\s+of|department\s+of|college\s+of|professor|degree\s+holder|graduate\s+student)\b|대학교|대학원|학과)"
)
_AUTH_LINE = re.compile(r"^\s*([가-힣]{2,5})\s*[（(][^)\n）]{2,62}[）)]\s*[*†‡]*\s*$")
_KEY_LABEL = re.compile(
    r"(?i)^\W{0,10}(?:key[\s-]*words?|key\s*terms|주제어|핵심어|주요어|색인어|키워드)\s*[）)】\]]?\s*[:：]"
)
_INITIAL = re.compile(r"\b[A-Z][a-zA-Z'-]{2,28},\s*(?:[A-Z]\.?\s*){1,3}(?:[,&]|and\b|$)")
_ALPHA = re.compile(r"[A-Za-z]")
_KO = re.compile(r"[가-힣]")
_BULK = re.compile(
    r"(?i)^(?:the\s+(?:purpose|aim|objective|goal|result)s?\s+of\s+(?:this|the)\s+(?:article|paper|research|study)|(?:this|our)\s+(?:paper|study|research|article)\s+(?:investigates?|examines?|explores?|aims?|presents?|identifies?|provides?|analy[sz]es?)\b|본\s*(?:연구|논문)(?:에서)?[는가])"
)
_JOURNAL_CUE = re.compile(r"(?:발제|기조연설|환영사|권두언|축사|[가-힣]{2,4}\s*/\s*.{6,}|.{6,}\s*[*†‡])$")

_ADJACENT = re.compile(r"\)\s*[^(),]{2,38}\(")
_NUMBER_BREAK = re.compile(r"\D\s*\d{1,3}$")
_SENTENCE = re.compile(r"(?:연구\s*문제는|연구\s*목적은|(?:다음과|아래와)\s*같다[.]?$)")


def _terms(f, items, english, same):
    st = "".join(items)
    if f == "KEYWORD_EN":
        if len(items) > 1 and (n := len(_KO.findall(st))) >= 5 and n >= 3 * len(_ALPHA.findall(st)):
            return "terms_wrong_language"
        if same and any(not _ALPHA.search(x) and _KO.search(x) for x in items):
            return "copied_term"
        tail = norm(st[-80:])
        if len(items) > 1 and any(len(k := norm(a)) > 4 and tail.endswith(k) for a in english):
            return "terms_with_name"
    if _KEY_LABEL.match(items[0]):
        return "keyword_marker"
    for x in items:
        if len(x) > 67 and _BULK.match(x):
            return "abstract_as_terms"
        if _SENTENCE.search(x):
            return "sentence_as_term"
        if x.rstrip().endswith(("*", "†", "‡")) and _KO.search(x):
            return "terms_with_marker"
        if x.count(":") >= 2 or x.count("：") >= 2 or (")" in x and _ADJACENT.search(x)):
            return "unsplit_list"
    if any(y[:1].isdigit() and _NUMBER_BREAK.search(x) for x, y in zip(items, items[1:])):
        return "split_number"


def _abstract(f, t):
    line = t[:112].split("\n", 1)[0]
    if _AUTH_LINE.fullmatch(line) and _DEGREE.search(line):
        return "abstract_byline"
    if (
        "*" in line
        and "\n" in t[:112]
        and len(line) < 91
        and len(t) > 120
        and not re.search(r"[.!?](?:\s|$)", line)
    ):
        return "abstract_byline_marked"
    if len(t) < 480 and _CREDIT.match(t):
        return "funding_line"
    if _KEY_LABEL.match(t):
        return "terms_as_abstract"
    if len(t) < 155 and _DEGREE.search(t) and not re.search("[.!?。]", t):
        return "unit_as_abstract"
    if (
        f == "ABSTRACT_EN"
        and len(t) > 60
        and _KO.search(t[:160])
        and len(_KO.findall(t[:160])) > len(_ALPHA.findall(t[:160])) * 3
    ):
        return "abstract_wrong_language"


def cues(b, decisions):
    # Operate before any feedback. A warning is a reason to request evidence, never a correction.
    v = b.original
    ox = b.page_signals
    names = v["AUTHOR"]
    for f in ("KEYWORD", "KEYWORD_EN"):
        if v[f] and (why := _terms(f, v[f], v["AUTHOR_EN"], ox[f].get("ox_same"))):
            yield f, why
    for f in ("ABSTRACT", "ABSTRACT_EN"):
        if v[f] and (why := _abstract(f, v[f])):
            yield f, why
    for unit in v["AFFILIATION"]:
        if not _INSTITUTION.search(unit):
            continue
        u = norm(unit)
        if any(u.startswith(a) and len(u) > len(a) + 3 for a in names if _NAME.fullmatch(a)):
            yield "AFFILIATION", "unit_starts_with_author"
        elif _POST.search(unit):
            yield "AFFILIATION", "unit_has_post"
    if len(names) > 1 and (title := v["TITLE"]) and any(len(a) >= 2 and a in title for a in names):
        yield "AUTHOR", "author_as_title"
    if (
        names
        and v["TITLE"]
        and _KO.search(v["TITLE"])
        and all(not _KO.search(a) and _ALPHA.search(a) for a in names)
    ):
        yield "AUTHOR", "opposite_byline"
    jk = v["JOURNAL"]
    if jk and (_JOURNAL_CUE.fullmatch(jk) or jk.endswith("발제") or ox["JOURNAL"].get("rx_misplaced")):
        yield "JOURNAL", "masthead_role"
    je = v["JOURNAL_EN"]
    if je:
        if _INITIAL.search(je) or (
            _ALPHA.search(je)
            and len(je.split()) == 1
            and not ox["JOURNAL_EN"].get("ox_margin_count")
            and 1 not in decisions["JOURNAL_EN"]["pages"]
        ):
            yield "JOURNAL_EN", "citation_name"
        elif je.startswith(("“", '"', "‘", "「", "《")) and je.endswith(("”", '"', "’", "」", "》")):
            yield "JOURNAL_EN", "quoted_work"
        elif _SEASON.search(je) and any(
            "native_masthead" in c.methods and norm(c.value()) == norm(_SEASON.sub("", je))
            for c in b.groups["JOURNAL_EN"].choices
        ):
            yield "JOURNAL_EN", "masthead_date"
    if (
        v["PAGES"]
        and ox["PAGES"].get("rx_peer")
        and any(
            "observed_folios" in c.methods and "keep" not in c.methods for c in b.groups["PAGES"].choices
        )
    ):
        yield "PAGES", "folio_conflict"
    for f in ("TITLE", "TITLE_EN", "AUTHOR", "AUTHOR_EN"):
        if not v[f]:
            continue
        for c in b.groups[f].choices:
            if "keep" in c.methods or not (c.features.get("native") or c.features.get("ocr_count", 0) >= 2):
                continue
            if f.startswith("TITLE") and (
                "subtitle_before_name" in c.methods or "footnote_index" in c.methods
            ):
                yield f, "supported_title_edge"
            if (
                f.startswith("AUTHOR")
                and ("printed_byline" in c.methods or "numbered_names" in c.methods)
                and len(c.value()) > len(v[f])
            ):
                yield f, "longer_byline"


def anchors(b, ix, meta, decisions):
    """Touch only existing evidence windows. Return reason and suggested pages, without mutating any task."""
    if b.info.get("missing") or b.info.get("upstream_abstain"):
        return {}
    out = {}
    for f, why in cues(b, decisions):
        row = decisions[f]
        if f in out or not row["eligible"] or not row["pages"]:
            continue
        pages = row["pages"]
        if f.startswith("ABSTRACT"):
            p = page_of(meta.get(f.lower()))
            if p is not None and p not in pages and p in ix.by_page:
                probe = norm(b.original[f][:90])[:22]
                if len(probe) >= 12 and probe in "".join(x.key for x in ix.by_page[p]):
                    pages = [p] + pages[:1]
        elif f == "PAGES" and b.info["page_count"] in ix.by_page:
            pages = list(dict.fromkeys([*pages, b.info["page_count"]]))[:2]
        elif f.startswith("JOURNAL") and 1 not in pages and 1 in ix.by_page:
            pages = [pages[0], 1]
        out[f] = (why, pages)
    return out
