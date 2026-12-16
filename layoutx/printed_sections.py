"""Recover a bounded summary without using titles or registrations as a source."""

import re
import unicodedata
from collections import defaultdict

VERSION = "printed_sections_v1"
RULES = ("front_english_body", "primary_english_body", "purpose_summary", "continued_contents")
_HEAD = re.compile(r"(?im)^[ \t]*abstract(?:[ \t]*\n|[ \t]*[–—:‐\-][ \t]*)")
_END = re.compile(r"(?im)^[ \t]*(?:key[ \t]*words?[ \t]*[:：—–]|주[ \t]*제[ \t]*어[ \t]*[:：])")
_KO = re.compile("[가-힣]")
_JUNK = re.compile(
    r"[\x00-\x01\x03-\x08\x0b-\x1f\ue000-\uf8ff\ufffd]|[\U0001D400-\U0001D7FF]{2}"
    r"|@|https?://|www\.|<table|orcid|terms of the Creative Commons|corresponding author"
    r"|^(?:Received|Accepted|Revised|E-mail|Tel|Fax|Introduction|Copyright)\b",
    re.MULTILINE | re.IGNORECASE,
)
_CONTENT = re.compile(r"(?m)^[ \t]*<차\s*례>[ \t]*$")
_FOLIO = re.compile(
    r"^\s*(\d{1,4})\s*[⋅∙·]\s*[가-힣 ]{3,22}제\s*\d{1,2}권\s*제\s*\d{1,2}호\s*\(20\d\d\.\d{1,2}\)\s*$"
)


def key(s):
    return "".join(c for c in unicodedata.normalize("NFKC", s or "").casefold() if c.isalnum())


def clean(s):
    return " ".join(s.split())


def signals(units):
    by = defaultdict(list)
    for u in units:
        for r in u.get("readings") or ():
            if r.get("ch") and r.get("text"):
                by[r["ch"]].append((u.get("uid"), r["text"]))
    return by


def anchors(by, body, width=25):
    needle = key(body)
    start, stop = needle[:width], needle[-width:]
    found = {}
    for ch, groups in by.items():
        full = "".join(key(t) for _, t in groups)
        if start in full and stop in full and full.index(start) < full.rindex(stop):
            found[ch] = list(dict.fromkeys(u for u, t in groups if start in key(t) or stop in key(t)))
    return found


def restored_breaks(raw, by):
    """Resolve PDF discretionary breaks only between word characters.

    Preserve a printed line-end hyphen unless two independent readings join
    the token and fewer readings support the hyphenated spelling.
    """
    if "\x02" not in raw:
        return clean(re.sub(r"(?<=\w)-[ \t]*\n(?=\w)", "-", raw)), []
    votes = []
    streams = {ch: " ".join(t for _, t in groups).casefold() for ch, groups in by.items()}

    def join(m):
        left, right = raw[: m.start()], raw[m.end() :]
        lhs = re.search(r"[A-Za-z0-9]+$", left)
        rhs = re.match(r"[A-Za-z0-9]+", right)
        if not lhs or not rhs:
            return "\x02"
        a, b = lhs[0].lower(), rhs[0].lower()
        plain = [ch for ch, s in streams.items() if a + b in s]
        dashed = [ch for ch, s in streams.items() if a + "-" + b in s]
        keep = not (len(plain) >= 2 and len(plain) > len(dashed))
        votes.append({"fragments": [a, b], "joined": plain, "dashed": dashed, "hyphen": keep})
        return "-" if keep else ""

    text = re.sub("\x02", join, raw)
    return clean(re.sub(r"(?<=\w)-[ \t]*\n(?=\w)", "-", text)), votes


def english(front, units):
    heads = list(_HEAD.finditer(front))
    ends = list(_END.finditer(front))
    if len(heads) != 1 or not ends or heads[0].end() >= ends[0].start():
        return
    start, stop = heads[0], ends[0]
    raw = front[start.end() : stop.start()].strip()
    if (
        not 220 <= len(raw) <= 4600
        or _KO.search(raw)
        or _JUNK.search(raw)
        or not re.search(r'[.!?][”"\)]?$', raw)
        or not re.match("[A-Z]", raw)
        or len(re.findall(r"[A-Za-z]{3,}", raw)) < 27
        or re.search(r"(?im)^\s*(?:abstract|key ?words?)\s*[:–—]", raw)
        or re.search(r"\d\.\s+[-−][A-Za-z]", raw)
    ):
        return
    if "주제어" in key(stop[0]) and not re.search(
        r"(?im)^\s*key\s*words?\s*[:：]", front[stop.end() : stop.end() + 450]
    ):
        return
    by = signals(units(1))
    both = anchors(by, raw)
    if len(both) < 2:
        return
    text, breaks = restored_breaks(raw, by)
    if "\x02" in text or not re.search(r"[A-Za-z]", text):
        return
    return text, {
        "head": start[0].strip(),
        "tail": stop[0].strip(),
        "start": text[:58],
        "end": text[-58:],
        "channels": both,
        "line_breaks": breaks,
    }


def eligible(item, text, primary):
    prior = item.get("value") or ""
    source = (item.get("confidence") or {}).get("source") or ""
    needle, old = key(text), key(prior)
    if old == needle or not old or not source.startswith("layoutx_") or (primary and _KO.search(prior[:120])):
        return False
    if source == "layoutx_tail_english_without_header" and (item.get("page") or 0) > 1:
        return True
    if item.get("page") != 1:
        return False
    if (
        primary
        and _KO.search(prior)
        and not (
            old.startswith(needle[:40])
            and re.search(r"주제어|교신저자|공동저자|공저자|주저자|단독저자|keyword", key(prior))
        )
    ):
        return False
    if _JUNK.search(prior) and re.search(r"copyright|creativecommons|orcid|received:", prior, re.IGNORECASE):
        return True
    return (
        old[:30] == needle[:30]
        or old[-30:] == needle[-30:]
        or needle in old
        or (len(old) >= 160 and old in needle)
    )


def purpose(front, current):
    """All four named sections must precede the framed keyword line."""
    heads = list(re.finditer(r"(?m)^[ \t]*\(연구목적\)", front))
    ends = list(re.finditer(r"(?m)^[ \t]*\[주제어\s*[:：]", front))
    if len(heads) != 1 or len(ends) != 1 or heads[0].start() > ends[0].start():
        return
    raw = front[heads[0].start() : ends[0].start()].strip()
    if (
        not 260 <= len(raw) <= 3600
        or not raw.endswith("다.")
        or _JUNK.search(raw)
        or not re.search(r"\(연구목적\).+\(연구방법\).+\(연구결과\).+\(결론 및 제언\).+", clean(raw))
        or not re.search(r"\]", front[ends[0].end() : ends[0].end() + 350])
        or _KO.search(current)
        or not re.search(r"[A-Za-z]{4}", current)
    ):
        return
    return clean(raw), {"start": raw[:46], "end": raw[-46:], "label": "[주제어", "sections": 4}


def continued(pages, current):
    front = pages.get(1, "")
    other = pages.get(2, "")
    starts = list(re.finditer(r"(?m)^국문초록[ \t]*\n", front))
    stops = list(re.finditer(r"(?m)^주제어\s*[:：]", other))
    if (
        len(starts) != 1
        or len(stops) != 1
        or not _CONTENT.search(front)
        or re.search(r"(?m)^\s*주제어\s*[:：]", front)
        or not re.search(r"(?m)^(?:Ⅰ\.\s*|\[[가-힣 ]+\]\s*\n1\.\s)", other[stops[0].end() :])
    ):
        return
    segment = front[starts[0].end() :]
    footer = re.search(r"(?m)^[ \t]*\*", segment)
    lead, sep, rest = other[: stops[0].start()].partition("\n")
    if not footer or not sep or not _FOLIO.fullmatch(lead):
        return
    one, two = segment[: footer.start()].strip(), rest.strip()
    if (
        not 220 <= len(one) <= 1900
        or not 50 <= len(two) <= 1800
        or not two.endswith("다.")
        or not key(current).startswith(key(one)[:28])
        or _JUNK.search(one + "\n" + two)
        or not _KO.search(two)
        or re.search(r"(?m)^[ⅠⅡⅢ*]|<차\s*례>|초록", one + "\n" + two)
    ):
        return
    proof = {
        "pages": [1, 2],
        "head": starts[0][0].strip(),
        "tail": stops[0][0].strip(),
        "footer": segment[footer.start() :].splitlines()[0][:44],
        "next_header": lead,
        "start": one[:46],
        "end": two[-46:],
        "join": [one[-40:], two[:40]],
        "parts": [clean(one), clean(two)],
    }
    return clean(one) + "\n" + clean(two), proof


def reconcile(meta, pages, units, offer, disabled):
    front = pages.get(1, "")
    if not front:
        return
    prior = (meta.get("abstract") or {}).get("value") or ""
    if "purpose_summary" not in disabled and (local := purpose(front, prior)):
        offer("purpose_summary", "abstract", local[0], 1, local[1])
    if "continued_contents" not in disabled and (span := continued(pages, prior)):
        offer("continued_contents", "abstract", span[0], 1, span[1])
    if not {"front_english_body", "primary_english_body"}.issubset(disabled):
        result = english(front, units)
        if result:
            text, proof = result
            for field, rule in (("abstract_en", "front_english_body"), ("abstract", "primary_english_body")):
                if rule not in disabled and eligible(meta.get(field) or {}, text, field == "abstract"):
                    offer(rule, field, text, 1, dict(proof, primary=(field == "abstract")))
