"""Find the Korean summary and gaps on resident pages without a comparison record."""
from __future__ import annotations

import re

from .abstract_window import Window, retry_field, schedule
from .apply import key
from .candidates.core import plain
from .context import page_view

FIELD = "ABSTRACT"
HANGUL = re.compile("[가-힣]")
HEAD = re.compile(
    r"^\s*[\W_]*(?:(?:국\s*문|한\s*글|한\s*국\s*어|논\s*문|한\s*국\s*문)\s*)?"
    r"(?:초\s*록|요\s*약(?:\s*문)?|提要|抄錄|要約)(?=$|[^가-힣]|본\s*연구|이\s*글|주제어|핵심어)"
    r"[\s*■◆◇◎【】\[\]()（）〈〉《》<>•:：|_\-]*"
)
TERMS = re.compile(
    r"^(?:\W|_)*(?:(?:국\s*문\s*)?(?:(?:핵\s*심\s*)?주\s*제|핵\s*심|색\s*인|중\s*심|주\s*요|검\s*색)"
    r"\s*(?:(?:용|단)\s*)?어|키\s*워\s*드)(?=$|[\W_])"
    r"(?!\s*(?:분석|빈도|추출|간의|간\s*관계|검색|선정|네트워크)(?:\s|[은는이가을를의에로]))"
)
NOTICE = re.compile(
    r"(?i)www\.kci\.go\.kr|orcid\.org|@\s*[\w.-]+\.[a-z]{2,}\b|<table\b|(?:접수|수정|게재|투고|심사|채택)\s*(?:일|일자|확정|완료)\s*[:：]?\s*20\d\d|"
    r"논문\s*(?:접수|투고)\s*(?:일)?\s*[:：]?\s*20\d\d|이루어[진졌]\s*것임|학위논문을?\s*(?:축약|수정|요약)|"
    r"지원(?:을)?\s*받아\s*(?:수행|작성)|지원(?:으로|을 받아)\s*이루어|"
    r"이\s*(?:과제|논문|연구)(?:는|은).{0,65}(?:연구지원사업|에\s*의해\s*연구되었음)"
)
INTRO = re.compile(
    r"^\s*\W*(?:[ⅠI1일][\s.．、)]+)?(?:서\s*론|머리말|들어가며|들어가는\s*말|참고\s*문헌|목\s*차|차\s*례|"
    r"연구의\s*필요성|연구\s*배경|문제\s*제기|abstract|key\s*words?)\s*(?:$|[.·:：])", re.I
)
END = re.compile(r"""[.!?。][”’'"\])」』〉》]*$""")
SEP = re.compile(r"(?i)</t[dh]\s*>|<br\s*/?>|\r?\n")
TABLE = re.compile(r"(?i)<(?:/?(?:table|tr|th|td|tbody|thead|tfoot))\b[^>]*>")
OPEN = re.compile(r"^(?:본\s*(?:고|연구|논문|글)|이\s*(?:연구|논문|글|논고))\s*[은는의에]")


def lines(reading):
    """Preserve table cell and paragraph boundaries before removing markup."""
    for part in SEP.split(reading):
        text = " ".join(plain(TABLE.sub("", part)).split()).strip()
        if text:
            yield text


def prose(text):
    return (len(text) >= 40 and len(HANGUL.findall(text)) >= max(14, len(text) * .21)
            and not NOTICE.search(text[:220]) and not TERMS.match(text) and not INTRO.match(text))


def wrong_role(value):
    return (not value or len(key(value)) < 58 or len(HANGUL.findall(value)) < len(value) * .18
            or bool(re.match(r"^\s*[A-Za-z][^가-힣]{160}", value))
            or bool(NOTICE.search(value)) or bool(re.match(r"^\s*(?:이|본)\s*(?:논문|연구|글).{0,28}학위논문", value))
            or len(re.findall(r"\d+\.\d+\.(?:\d+\.?)?\s+[가-힣]", value)) >= 3)


def unseen(text, old, size=32):
    """Find a substantial new passage even if both outer sentences are already present."""
    for i in range(0, len(text) - size + 1, 8):
        k = text[i:i + size]
        if all(k[j:j + 10] not in old for j in (0, size // 2 - 5, size - 10)):
            yield k


def english_span(blocks):
    """Some journals label Korean prose in English. Require text inside the labels."""
    body = None
    closed = False
    size = 0
    for block in blocks:
        readings = block["readings"].values()
        if any(len(s) < 100 and key(s) == "abstract" for s in readings):
            body, size = set(), 0
        elif body is not None:
            if any(TERMS.match(s) or re.match(r"(?i)^\W*key\s*words?\b", s) for s in readings):
                closed = True
                if size >= 100:
                    return body
                body = None
                continue
            amount = max((len(key(t)) for s in readings if HANGUL.search(s)
                          for t in lines(s) if prose(t)), default=0)
            if amount:
                body.add(block["uid"])
                size += amount
    # An empty set denotes a complete, foreign-only bracket. None means
    # there were no paired labels and the usual Korean cues still apply.
    return set() if closed else None


def _summary(view, old, title):
    hits = volume = 0
    marked = closed = opening = False
    material = []
    for b in view["blocks"]:
        options = []
        for ch, reading in b["readings"].items():
            # Probe the fast markers first, including a keyword row in a table.
            if not HANGUL.search(reading):
                continue
            tokens = list(lines(reading))
            body = []
            for part in tokens:
                head = HEAD.match(part)
                if head:
                    marked = True
                    part = part[head.end():]
                if TERMS.match(part):
                    closed = True
                    break
                if not prose(part):
                    continue
                opening |= bool(OPEN.match(part))
                t = key(part)
                if t in title:
                    continue
                body.append(t)
            if body:
                t = "".join(body)
                if len(old) >= 30 and (old[:24] in t or old[-24:] in t):
                    hits += 1
                options.append(t)
        if options:
            volume += min(max(map(len, options)), 3600)
            material.append((b, options))
    paired = marked and any(
        b["box"] and b["box"][0] > .46 and b["box"][1] > .32 and
        any(len(s) < 100 and key(s) == "abstract" for s in b["readings"].values()) for b in view["blocks"]
    ) and any(b["box"] and b["box"][0] < .4 and b["box"][1] > .36 and
              any(HEAD.match(s) for s in b["readings"].values()) for b in view["blocks"])
    span = english_span(view["blocks"]) if not marked else None
    return dict(head=marked or bool(span), paired=paired, foreign_only=span == set(),
                terms=closed, opening=opening, hits=hits, volume=volume, material=material)


def _gap(group, old):
    """Require two channels and a bracket surrounding the absent text, or an open end."""
    for v in group:
        for block, options in v["material"]:
            if len(options) < 2:
                continue
            for t in sorted(options, key=len, reverse=True):
                if len(t) < 36 or t in old:
                    continue
                a, b = t.find(old[:18]), t.rfind(old[-18:])
                # Only look inside the boundaries, or directly before a
                # clipped opening corroborated by the original heading.
                if a >= 0 and b > a and b + 18 - a >= len(old) + 24:
                    region = t[a:b + 18]
                elif a >= 38 and b > a and any(
                    OPEN.match(HEAD.sub("", part).strip()) for s in block["readings"].values()
                    for part in lines(s) if key(HEAD.sub("", part))[:18] == t[:18]
                ):
                    region = t[:a]
                elif 0 <= a < 18 and b >= a and len(t) - b >= 62 and any(
                    HEAD.match(part) for s in block["readings"].values() for part in lines(s)
                ):
                    region = t[b + 18:]
                else:
                    continue
                for k in unseen(region, old):
                    if sum(k[:16] in s and k[-12:] in s for s in options) >= 2:
                        return True
    return False


def find(meta, document, pages, available, prior=()):
    current = meta.get("abstract") or {}
    value = current.get("value") or ""
    old = key(value)
    suspect = wrong_role(value)
    title = key((meta.get("title") or {}).get("value") or "")
    stated = current.get("page")
    available = set(available)
    pool = set(prior) & available
    if stated in available:
        pool.add(stated)
    if suspect or not pool:
        pool.update(p for p in available if p <= 3 or p >= document["count"] - 3)
    elif stated:
        pool.update(p for p in (stated - 1, stated + 1) if p in available)
    if not pool:
        return Window((), "")
    cache = {}

    def summary(p):
        if p not in cache:
            cache[p] = _summary(page_view(p, document, pages), old, title)
        return cache[p]

    def rank(p):
        v = summary(p)
        return (6 * v["head"] + 3 * v["terms"] + 2 * v["opening"] + min(v["volume"], 500) / 250
                + (0 if suspect else 6 * bool(v["hits"]) + 4 * (p == stated)), -p)

    start = max(pool, key=rank)
    if (start - 1 in available and not summary(start)["head"] and summary(start - 1)["head"]
            and not summary(start - 1)["terms"]):
        start -= 1
    first = summary(start)
    keep = [start]
    raw = document.get("pages", {}).get(str(start), {})
    native = [r["text"] for r in raw.get("rows", ()) if r.get("text")]
    carry = (any(HEAD.match(t) for t in native) and not any(TERMS.match(t) for t in native)
             and start + 1 in available and any(TERMS.match(r.get("text") or "")
             for r in document.get("pages", {}).get(str(start + 1), {}).get("rows", ())))
    continues = (first["head"] and not first["terms"] and start + 1 in available
                 and not any(INTRO.match(t) for t in native)
                 and any(HEAD.match(t) for t in native) and first["volume"] < 550)
    if (not first["terms"] or carry) and not first["paired"]:
        for p in (start + 1, start + 2):
            if p not in available:
                break
            nxt = summary(p)
            if nxt["head"] and not nxt["hits"] and first["volume"] > 140:
                break
            if not (((carry or continues) and p == start + 1 and nxt["volume"]) or nxt["terms"] or nxt["hits"] or (nxt["volume"] and
                    (p in prior or p == stated or (p + 1 in available and summary(p + 1)["terms"])))):
                break
            keep.append(p)
            if nxt["terms"]:
                break
    group = [summary(p) for p in keep]
    reason = ""
    terms = any(v["terms"] for v in group)
    if sum(v["volume"] for v in group) >= 105 and (first["head"] or terms):
        if suspect and (first["head"] or terms and first["volume"] and not first["foreign_only"]):
            reason = "korean_abstract_role" if old else "korean_abstract_missing"
        elif old and any(v["hits"] for v in group):
            if _gap(group, old):
                reason = "korean_abstract_gap"
            elif (not END.search(value.rstrip()) and not re.search(r"(?:다|음|인가)[,，]?$", value.rstrip())
                  and (first["head"] or terms) and len(old) >= 55):
                reason = "korean_abstract_tail"
    if old and not reason and carry and len(keep) > 1:
        from .korean_printed import boundary

        target = boundary(document, keep, (meta.get("title") or {}).get("value"))
        if (len(target) >= len(old) + 32 and (target.startswith(old[:20]) or target.endswith(old[-20:]))):
            reason = "korean_abstract_continuation"
    return Window(tuple(keep), reason, start)


def nominate(meta, document, pages, bundle, decisions, known, cap, limits):
    if bundle.info.get("missing") or bundle.info.get("upstream_abstain") or not limits.check_boundaries:
        return
    row = decisions[FIELD]
    if not (row["eligible"] or row["send"] or meta.get("title") or meta.get("keywords")):
        return
    window = find(meta, document, pages, bundle.info["observed"], row["pages"])
    if not window.pages or not (row["send"] or window.reason):
        return
    if not row["send"] and window.reason in {"korean_abstract_gap", "korean_abstract_continuation"}:
        from .korean_printed import boundary

        # Some OCR engines repeat an entire column. Do not buy a second
        # opinion if a bounded printed span already confirms every character.
        target = boundary(document, window.pages, (meta.get("title") or {}).get("value"))
        if target and target == key((meta.get("abstract") or {}).get("value") or ""):
            return
    used = {p for d in decisions.values() if d["send"] for p in d["pages"]}
    full = sum(d["send"] for d in decisions.values()) >= cap + limits.bonus
    schedule(window, row, used, known, full, limits)


def retry(prepared, meta, document, pages):
    return retry_field(prepared, meta, document, pages, FIELD, find)
