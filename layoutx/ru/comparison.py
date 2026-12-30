"""Compare Russian workbench records with matched registry or publisher entries.

Both inputs to a field use the same key. Only the offline report consumes these
keys. Do not feed them to the extractor or use them as printed-absence evidence.
"""

import html
import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache
from difflib import SequenceMatcher

NUM = ("year", "issue", "volume", "pages")
LIST = ("authors", "affiliations", "keywords", "keywords_en")
ALT = {
    k: v for b in ("title", "abstract", "journal", "keywords") for k, v in ((b, b + "_en"), (b + "_en", b))
}
DASH = "‐‑‒–—―﹘﹣－"
QUOTE = "«»„“”‟〝〞＂"
INVISIBLE = "\u00ad\ufeff\u200b\u200c\u200d\u200e\u200f\u2060\u202a\u202b\u202c\u202d\u202e"
TRAN = str.maketrans(
    {
        **dict.fromkeys(DASH, "-"),
        **dict.fromkeys(QUOTE, '"'),
        **dict.fromkeys(INVISIBLE, None),
        "’": "'",
        "‘": "'",
        "ʼ": "'",
        chr(96): "'",
        "…": "...",
        "。": ".",
        **{chr(a): chr(a - 0xFEE0) for a in range(0xFF01, 0xFF5F)},
        **{a: unicodedata.normalize("NFKC", a) for a in "ﬀﬁﬂﬃﬄﬅﬆ"},
    }
)
TAG = re.compile(
    r"</?(?:(?:jats|xhtml):)?(p|div|br|break|sec|bold|italic|em|strong|sub|sup|b|i|u|span|sc|styled-content|ext-link|xref|a|fn|small|emphasis|title|abstract|li|ul|ol|h[1-6]|font)\b[^>]*>",
    re.I,
)
ENTITY = re.compile(r"&(?:#\d+|#x[0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]+);")


def tag(m):
    t = m[1].lower()
    if t in ("sup", "sub"):
        return "}" if m[0].startswith("</") else ("^{" if t == "sup" else "_{")
    return " " if t in ("p", "div", "br", "break", "sec", "li", "ul", "ol", "abstract", "title") else ""


def plain(v):
    v = str(v or "")
    for _ in range(2):
        if "&" not in v:
            break
        v = ENTITY.sub(lambda m: html.unescape(m[0]), v)
    v = unicodedata.normalize("NFC", v).translate(TRAN)
    if "<" in v:
        v = TAG.sub(tag, v)
    if "*" in v:
        v = re.sub(r"(?<![\w*])(\*{1,3})(?=\S)([^*\n]+?)(?<=\S)\1(?![\w*])", r"\2", v)
    return v.strip()


def canon(v):
    t = plain(v)
    t = re.sub(r"(?<=[A-Za-zА-Яа-яЁё])-[ \t]*\r?\n[ \t]*(?=[a-zа-яё])", "", t)
    return re.sub(r"\s+", " ", t.casefold()).strip()


@lru_cache(30000)
def lang(v):
    t = canon(v)
    ru = len(re.findall(r"[а-яё]", t))
    en = len(re.findall(r"[a-z]", t))
    return "ru" if ru >= 2 and ru > en * 1.6 else "en" if en >= 2 and en > ru * 1.6 else ""


def number(k, v):
    t = canon(v).replace("−", "-")
    pref = {
        "year": r"(?:год|year)",
        "issue": r"(?:выпуск|вып\.?|номер|no\.?|issue|№|#|n[°º])",
        "volume": r"(?:том|т\.?|volume|vol\.?|v\.)",
        "pages": r"(?:стр\.?|с\.?|pp?\.?|pages?|c\.)",
    }
    t = re.sub("^" + pref[k] + r"\s*(?=\d)", "", t)
    if k == "year":
        t = re.sub(r"(?<=\d)\s*(?:г\.?|года?|году|year)$", "", t)
    t = re.sub(r"\s*([-/(),])\s*", r"\1", t)
    if re.fullmatch(r"\d+(?:[-/,]\d+)*(?:\(\d+(?:[-/,]\d+)*\))?", t):
        t = re.sub(r"(?<!\d)0+(?=\d)", "", t)
    return t


def doi(v):
    t = re.sub(r"\s+", "", canon(v))
    return re.sub(r"^(?:doi:)?(?:(?:https?://)?(?:dx\.)?doi\.org/)?(?=10\.\d{4,9}/)", "", t)


def phrase(v):
    t = canon(v)
    t = re.sub(r"(?<!\w)'(.*?)'(?!\w)", r"\1", t).replace('"', "")
    t = re.sub(r"(?<=\w)'\s+(?=\w)", "'", t)
    t = re.sub(r"\s*([/(){}\[\]])\s*", r"\1", t)
    t = re.sub(r"\s*([\-:;,.?!])\s*", r"\1", t)
    t = re.sub(r"[,;:](?!\d)|(?<!\d)[,;:]", " ", t)
    t = re.sub(r"(?<!\d)\.(?!\d)|(?<=[А-Яа-яЁёa-z])\.(?=\d)", " ", t)
    return re.sub(r"\s+", " ", t).strip(" \t\n,.;:!?")


def journal(k, v):
    t = canon(v)
    t = re.sub(r"\s*[|;]\s*(?:e[- ]?)?issn\s*:?\s*\d{4}\s*-\s*\d{3}[\dx]\s*$", "", t)
    parts = re.split(r"\s+[/|]\s+", t)
    if len(parts) == 2 and {lang(x) for x in parts} == {"ru", "en"}:
        return phrase(next(x for x in parts if lang(x) == ("en" if k.endswith("_en") else "ru")))
    return phrase(t)


def name(raw):
    t = re.sub(r"\s*-\s*", "-", canon(raw))

    def tokens(s):
        return tuple(w for w in re.split(r"[.\s,]+", s.strip()) if w)

    if t.count(",") == 1:
        fam, giv = t.split(",")
        return tokens(giv) + tokens(fam)
    a = tokens(t)
    if 2 <= len(a) <= 4 and len(a[0]) > 1 and all(len(w) == 1 for w in a[1:]):
        return a[1:] + a[:1]
    if (
        len(a) == 3
        and a[-1].endswith(("вич", "вна", "ична", "оглы", "кызы"))
        and not a[1].endswith(("вич", "вна", "ична"))
    ):
        return a[1:] + a[:1]
    return a


def splits(k, v):
    return [
        s.strip()
        for s in re.split(r"(?:\r?\n|[;；])+" if k.startswith("keywords") else r"[\r\n]+", str(v))
        if s.strip()
    ]


def multikey(k, v):
    if k == "authors":
        return tuple(name(x) for x in splits(k, v))
    items = [phrase(x) for x in splits(k, v)]
    return tuple(sorted(x for x in items if x or not k.startswith("keywords")))


def wrap_piece(t):
    # No concatenated digit groups, signed numbers, variable pairs, qualifiers or URL slugs.
    if not re.search(r"[\w]", t) or re.search(r"(?:https?://|www\.|10\.\d{4,9}/|[=+<>^{}|])", t):
        return re.sub(r"(?<=[^\W\d_])\s+(?=[^\W\d_])", "", t)
    t = re.sub(r"(?<=[^\W\d_]{2})-(?=[^\W\d_]{2})", "", t)
    if t.count("(") == t.count(")") and not re.search(r"\d[()]|[()]\d+\)|\([^)]*[-+*/]\d", t):
        t = t.replace("(", " ").replace(")", " ")
    return re.sub(r"(?<!\d)\s+|\s+(?!\d)", "", t.strip())


def compact_key(x):
    return tuple(sorted(wrap_piece(z) for z in x)) if isinstance(x, tuple) else wrap_piece(x)


def name_order(x):
    # A pair of full tokens in one name may be inverted. Never reorder people or initials.
    without_hyphens = [tuple(p for token in row for p in token.split("-")) for row in x]
    return tuple(
        tuple(sorted(row)) if len(row) == 2 and all(len(w) > 1 for w in row) else row
        for row in without_hyphens
    )


LOOKALIKE = str.maketrans("аеорсхуікмтв", "aeopcxyikmtb")


def mixed_script(t):
    return bool(re.search(r"[A-Za-z][а-яА-ЯёЁ]|[а-яА-ЯёЁ][A-Za-z]", t))


def reference(v):
    t = plain(v)
    t = re.sub(r"(?i)(?:\bdoi\s*:\s*)?(?:https?://(?:dx\.)?doi\.org/|\bdoi\s*:\s*)(?=10\.\d{4,9}/)", " ", t)
    t = re.sub(r"(?i)^\s*(?:\[\d+\]|\d+\.(?=\s))\s*", "", t)
    return phrase(t)


@lru_cache(100000)
def key(k, v):
    """Build an immutable typed comparison key from a display string."""
    if k in NUM:
        return number(k, v)
    if k == "doi":
        return doi(v)
    if k in LIST:
        return multikey(k, v)
    if k in ("journal", "journal_en"):
        return journal(k, v)
    if k == "references":
        return reference(v)
    return phrase(v)


def placeholder(k, s):
    if not s or len(s) > 180:
        return False
    t = canon(s)
    if not t:
        return False
    if re.fullmatch(r"[,. ;:·–—\-/]+", t):
        return True
    return k in ("authors", "affiliations") and bool(
        re.fullmatch(r"(?:нет[,. ]*|[-,./ ]+|n/a|none|null|без автора)+", t)
    )


def flags(k, a, b, alt):
    if k not in ALT and k not in LIST:
        return []
    la, lb = lang(a), lang(b)
    f = []
    if la and lb and la != lb:
        f.append("different")
    if k.endswith("_en") and "ru" in (la, lb):
        f.append("en")
    if k in ("title", "keywords", "abstract") and "en" in (la, lb):
        f.append("ru")
    if k.startswith("title") and b and not lb:
        f.append("unclear")
    if b and alt and b == alt:
        f.append("repeat")
    return f


def abbrev(a, b):
    """A shorter form may be a candidate, never proof of equality."""
    if a == b:
        return True
    if min(len(a), len(b)) < 2 or max(len(a), len(b)) > 4:
        return False

    def same(first, last):
        return first == last or min(len(first), len(last)) == 1 and first[:1] == last[:1]

    if a[-1] != b[-1] or len(a[-1]) < 2:
        return False
    if len(a) != len(b) and {len(a), len(b)} != {2, 3}:
        return False
    return all(same(i, j) for i, j in zip(a[:-1], b[:-1]))


def label_state(k, a, b, other, marked, issue_pairs):
    f = flags(k, a, b, other)
    x, y = key(k, a), key(k, b)
    if placeholder(k, b) or placeholder(k, a):
        return ["scope", "placeholder", f]
    if not b and other and k in ALT:
        return ["otherlang", "", f]
    if not b and not a:
        return ["empty", "", f]
    if k in ALT and b and other:
        target = "en" if k.endswith("_en") else "ru"
        if (
            "repeat" in f
            and lang(b)
            and lang(b) != target
            and ("journal" not in k or not (" / " in b or " | " in b))
        ):
            return ["scope", "duplicateLang", f]
    if not a:
        if marked and marked.get("state") == "原文未列":
            return ["marked", "absent", f]
        return ["ext", "right", f]
    if not b:
        return ["local", "left", f]
    if a == b:
        return ["same", "", f]
    if x and x == y:
        reason = "typography"
        if k in ("journal", "journal_en") and ("|" in a or "|" in b or " / " in a or " / " in b):
            reason = "container"
        elif k == "authors":
            reason = "name"
        elif k in LIST:
            reason = "order"
        elif k == "doi":
            reason = "doiForm"
        elif k in NUM:
            reason = "numForm"
        return ["format", reason, f]
    if k == "authors" and x and name_order(x) == name_order(y):
        return ["format", "name", f]
    if k == "authors" and len(x) == len(y) and all(Counter(i) == Counter(j) for i, j in zip(x, y)):
        return ["scope", "nameOrder", f]
    if k in ("abstract", "abstract_en", "title", "title_en", "keywords", "keywords_en") and x and y:
        if compact_key(x) == compact_key(y):
            return ["format", "wrap", f]
        if (
            isinstance(x, str)
            and (mixed_script(x) or mixed_script(y))
            and x.translate(LOOKALIKE) == y.translate(LOOKALIKE)
        ):
            return ["scope", "lookalike", f]
    if k == "issue" and (x, y) in issue_pairs:
        return ["scope", "twoIssues", f]
    if k == "doi":
        return ["diff", "ident", f]
    if k in NUM:
        return ["diff", "num", f]
    if k == "authors" and len(x) != len(y):
        return ["diff", "peopleCount", f]
    if "different" in f:
        return ["scope", "script", f]
    if k == "authors":
        if Counter(x) == Counter(y):
            return ["scope", "bylineOrder", f]
        if all(abbrev(u, w) for u, w in zip(x, y)):
            return ["scope", "initials", f]
    if k == "journal_en":

        def expanded(t):
            return (
                re.sub(r"^j of (?=[cс]orporate finance research$)", "journal of ", t)
                .replace("сorporate", "corporate")
                .replace("higher school of economics economic journal", "hse economic journal")
            )

        if expanded(x) == expanded(y):
            return ["scope", "journalShort", f]
        return ["diff", "journalVariant", f]
    if k in LIST:
        return ["diff", "list", f]
    if min(len(x), len(y)) >= 4 and (x in y or y in x):
        return ["diff", "part", f]
    if (
        k.startswith("title")
        and min(len(x), len(y)) >= 10
        and SequenceMatcher(None, x, y, autojunk=False).ratio() >= 0.9
    ):
        return ["diff", "close", f]
    return ["diff", "text", f]


def refstate(refrec, rows):
    right = refrec.get("reference")
    if not right:
        return ["nolist", "", []]
    if not rows:
        return ["ext", "right", []]
    a = [i["raw"] for i in rows]
    b = [j["unstructured"] for j in right]
    x = [key("references", u) for u in a]
    y = [key("references", u) for u in b]
    matches = refrec["matches"]
    seen = {i["local"] for i in matches}
    claimed = {i["remote"] for i in matches}
    assert len(seen) == len(claimed) == len(matches)
    left = defaultdict(list)
    other = defaultdict(list)
    for i, t in enumerate(x):
        if t:
            left[t].append(i)
    for j, t in enumerate(y):
        if t:
            other[t].append(j)
    for t, ids in left.items():
        if len(ids) != 1 or len(other.get(t, ())) != 1:
            continue
        i = ids[0]
        j = other[t][0]
        if i in seen or j in claimed or len(t) < 12:
            continue
        d1 = doi(rows[i].get("doi", ""))
        d2 = doi(right[j].get("DOI", ""))
        if d1 and d2 and d1 != d2:
            continue
        if not ref_compatible(a[i], b[j], d1 or d2):
            continue
        matches.append({"local": i, "remote": j, "method": "normalized"})
    assert len({i["local"] for i in matches}) == len({i["remote"] for i in matches}) == len(matches)
    refrec["sameText"] = sum(bool(x[m["local"]]) and x[m["local"]] == y[m["remote"]] for m in matches)
    if a == b:
        return ["same", "", []]
    if all(x) and Counter(x) == Counter(y):
        return ["format", "order", []]
    if len(x) != len(y):
        return ["diff", "amount", []]
    return ["diff", "cited" if len(matches) < len(x) else "text", []]


def ref_compatible(a, b, extern):
    vals = []
    for t in (a, b):
        parts = list(re.finditer(r"(?<!\d)10\.\d{4,9}/", t))
        if len(parts) > 1:
            return False
        if parts:
            raw = canon(t[parts[0].start() :])
            if extern:
                if not raw.startswith(extern) or not re.match(
                    r"""(?:$|\s|[.,;:!?"’»)\]]+(?:$|\s))""", raw[len(extern) :]
                ):
                    return False
            else:
                vals.append(raw.split()[0])
    return not vals or len(vals) == 2 and vals[0] == vals[1]


def two_issues(d):
    q = d.get("proof", {}).get("issue", {}).get("quote", "")
    pairs = set()
    for a, b in re.findall(r"№\s*(\d+(?:\s*-\s*\d+)?)\s*\(\s*(\d+(?:\s*-\s*\d+)?)\s*\)", plain(q)):
        x, y = number("issue", a), number("issue", b)
        pairs.update(((x, y), (y, x)))
    return pairs


def with_subtitles(ent):
    """Form one comparison title per script from the source's parallel arrays."""
    titles = ent["meta"].get("rawTitle") or []
    subtitles = ent["meta"].get("subtitle") or ""
    extra = {}
    if not subtitles:
        return extra
    for i, t in enumerate(subtitles.splitlines()):
        if i >= len(titles):
            continue
        target = lang(titles[i])
        source = "ru" if re.match(r"^[\s.]*рецензия\s+на\b", t, re.I) else lang(t)
        if not target or source != target:
            continue
        field = "title_en" if target == "en" else "title"
        head = ent["v"].get(field, "")
        if not head or head != titles[i] or key(field, t) in key(field, head):
            continue
        if any(key(field, t) == key(field, z) for z in titles):
            continue
        extra[field] = {"part": t, "index": i + 1, "text": head + " " + t}
    return extra


def compare(d, src, ent):
    """Return per-field [state, basis, language flags] for one registration.

    d contains the untouched local values, review marks and imprint evidence.
    ent provides raw display strings in v and the supported field set in stat.
    The auxiliary parallel and ref fields keep alignment details for inspection.
    Neither side's source values are modified.
    """
    local = d["local"]
    other = ent["v"]
    out = {}
    pairs = two_issues(d)
    if src == "cr" and ent["meta"].get("subtitle"):
        ent["parallel"] = with_subtitles(ent)
        other = dict(other, **{k: item["text"] for k, item in ent["parallel"].items()})
    for k in ent["stat"]:
        if k == "references":
            out[k] = refstate(ent["ref"], local["references"])
        else:
            out[k] = label_state(
                k, local[k], other.get(k, ""), other.get(ALT.get(k, ""), ""), d["marks"].get(k), pairs
            )
            if k in ent.get("parallel", {}) and out[k][0] == "same":
                out[k] = ["format", "subtitle", out[k][2]]
    return out
