"""Select whole article headings, never registration or running-title substitutions."""

import copy
import html
import re
import unicodedata
from collections import defaultdict

if __package__:
    from .printed_blocks import attached_byline
    from .printed_recovery import witness
    from .printed_sections import clean, key
else:
    from printed_blocks import attached_byline
    from printed_recovery import witness
    from printed_sections import clean, key

VERSION = "printed_headings_v1"
RULES = (
    "heading_footnote",
    "complete_local_heading",
    "complete_english_heading",
    "heading_transcription",
    "closing_heading",
    "byline_in_heading",
    "heading_anchored_byline",
)
_HANGUL = re.compile("[가-힣]")
_BAD = re.compile(
    r"(?i)[\x00-\x1f\ue000-\uf8ff\ufffd\U000f0000-\U0010ffff]|(?:https?://|www\.|@|"
    r"abstract\b|주제어|주요어|키워드|차\s*례|국\s*문\s*초\s*록|저자|교신|연구원$|대학교$|교수$|"
    r"p?issn\b|\\begin|\\end|</?(?:table|tr|td|sup|sub)>|"
    r"(?:^|\s)Vol\.\s*\d|pp\.\s*\d|^[ⅠⅡⅢI]\s*\.|^[0-9]{1,2}\s*\.|교수[ .]*$|[{}])"
)
_BASE = re.compile(
    r"(?i)^(?:[<\[▮【]?\s*(?:abstract|research article|original article|case report)\s*[\]>】]?|[0-9]{1,3}\))$"
)
_HY = re.compile(r"^[:：–\-—－]|^[（(](?:부제|subtitle)", re.IGNORECASE)
_NOTE = re.compile(r"(?:\s*[*†‡※]{1,4})?\s*([1-9]\d?)[)）]\s*$")
_SHARP = re.compile(r"(?:\s*[*†‡※]{1,4}\s*)+$")
_NAME = re.compile(
    r"^(?:\d{1,3}\))?(?:[가-힣]\s*){2,4}\s*(?:[*†‡]|\d\)?|\([가-힣]|[·∙․]|$)|"
    r"^(?:\d{1,3}\))?[A-Z][a-zA-ZÀ-ž'’-]+,?\s+[A-Z][a-zA-ZÀ-ž.'’-]+"
    r"(?:\s+[A-Z][a-zA-ZÀ-ž.'’-]+){0,2}(?:[\s]*[†*‡·,ㆍ∙․(0-9]|$)"
)


def normalize(s):
    s = html.unescape(re.sub(r"(?i)</?(?:sup|sub|b|i|strong|em)>", "", s or ""))
    s = s.replace("**", "*").lstrip("# ").replace("**", "*")
    return clean(re.sub(r"\$\s*\^\{(\d{1,2}\)?)\}\s*\$", r"\1", s))


def strip_note(s):
    note = _NOTE.search(s)
    if note and s[: note.start()].count("(") == s[: note.start()].count(")"):
        return s[: note.start()].rstrip(), note[0]
    marker = _SHARP.search(s)
    if marker and not s[: marker.start()].endswith(("A", "a")):
        return s[: marker.start()].rstrip(), marker[0]
    if s and s[-1] in "¹²³⁴⁵⁶⁷⁸⁹" and not s.endswith(("m²", "m³")):
        return s[:-1].rstrip(), s[-1]
    return s, ""


def location(t, target):
    """Map the normalized spelling back to the exact enclosing PDF lines."""
    source = []
    positions = []
    for i, c in enumerate(t):
        for v in unicodedata.normalize("NFKC", c).casefold():
            if v.isalnum():
                source.append(v)
                positions.append(i)
    full = "".join(source)
    i = full.find(target)
    while i >= 0:
        a = positions[i]
        b = positions[i + len(target) - 1] + 1
        left = t[t.rfind("\n", 0, a) + 1 : a]
        right = t[b:].split("\n", 1)[0]
        if not key(left) or re.fullmatch(r"[ \t]*\d{1,3}\)[ \t]*", left):
            yield a, b, left, right
        i = full.find(target, i + 1)


def acceptable(s):
    k = key(s)
    if (
        not 10 <= len(k) <= 220
        or _BAD.search(s)
        or s.endswith((",", ":", "：", "_", "·", "∙"))
        or s.startswith(("-", ":", "—", "–", "ㆍ", "·"))
        or s.count("(") != s.count(")")
        or s.count("[") != s.count("]")
        or re.search(r"\b(?:and|of|in|on|the|for|to)$", s, re.IGNORECASE)
        or re.match(r"(?i)^(?:department|graduate school|faculty|college) of ", s)
    ):
        return
    if _HANGUL.search(s):
        if len(_HANGUL.findall(s)) < 5:
            return
        return "title"
    if len(re.findall(r"[a-zA-Z]+", s)) >= 3 and not re.search(r"[\u3400-\u9fff]", s):
        return "title_en"


def gather(unit):
    values = [unit.get("main_text") or ""] + [r.get("text") or "" for r in unit.get("readings") or []]
    seen = set()
    for s in values:
        text = re.sub(r"(?i)^<\s*Abstract\s*>\s*", "", normalize(s))
        if not 8 <= len(text) <= 370:
            continue
        no_note, mark = strip_note(text)
        if no_note and no_note not in seen:
            seen.add(no_note)
            yield no_note, mark


def author_start(s, persons):
    k = key(s)
    return (
        any(len(name) >= 2 and k.startswith(name) for name in persons)
        or _NAME.match(s)
        and not re.search(
            r"(?i)^(?:A |An |The |On |A Study|Development |From |For |Using |Based |Effect |Analysis )", s
        )
    )


def extension_safe(old, body, field, context, anchors):
    was, now = key(old), key(body)
    prefix, _, suffix = now.partition(was)
    if any(k and (k.isdigit() or k in anchors) for k in (prefix, suffix)):
        return False
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", context["after"]):
        return False
    if field == "title" and any(re.search(r"[a-z]{5,}", k) and len(k) > 8 for k in (prefix, suffix)):
        return False
    if suffix:
        if field == "title" and (len(suffix) < 5 or not _HANGUL.search(suffix)):
            return False
        if field == "title_en":
            if any(len(n) >= 4 and suffix.startswith(n) for n in anchors) or re.search(
                r"(?i)\([^)]*\b(?:university|college|department|institute)\b[^)]*\)\s*$", body
            ):
                return False
            last = context["raw"].splitlines()[-1].strip()
            if (
                re.search(r"(?<=\s)[-–]\s+[A-Z][A-Za-z.-]+,\s*[A-Z]", last)
                or re.fullmatch(r"[A-Z][A-Za-z-]+,?\s+(?:[A-Z][A-Za-z-]+\s*){1,3}", last)
                and not re.search(r"(?i)\b(?:in|and|the|from|for|with|on|of|to|through|a)$", old.rstrip())
            ):
                return False
    return True


def gate(old, body, field, context, anchors):
    was, now = key(old), key(body)
    if was == now:
        return
    if not was:
        return "closing_heading" if field == "title_en" and context["page"] > 2 else None
    if was == now + key(context["marker"]) and context["marker"]:
        return "heading_footnote"
    if (
        len(now) >= 10
        and was.startswith(now)
        and (re.fullmatch(r"[1-9]\d?", was[len(now) :]) and context["note_confirmed"])
    ):
        return "heading_footnote"
    if (
        len(was) >= 6
        and was in now
        and len(was) >= min(16, len(now) // 3)
        and extension_safe(old, body, field, context, anchors)
    ):
        return "complete_local_heading" if field == "title" else "complete_english_heading"
    if now in was:
        before, _, after = was.partition(now)
        if before and not (before.isdigit() and len(before) <= 3 or before in ("abstract", "논문", "기획논문")):
            return
        if (
            not after
            and before
            or after.startswith(
                ("차례", "주제어", "주요용어", "국문초록", "http", "교신저자", "초록", "abstract")
            )
            or any(len(x) >= 2 and after.startswith(x) for x in anchors)
            or len(after) >= 5
            and key(context["after"]).startswith(after[:20])
        ):
            return "byline_in_heading"
    if len(now) >= 13 and len(now) == len(was) and sum(a != b for a, b in zip(was, now)) in (1, 2):
        return "heading_transcription"
    if (
        field == "title_en"
        and context["page"] > 2
        and context["label"]
        and (
            _BAD.search(old)
            or _HANGUL.search(old)
            or (len(was) > 7 and was not in context["page_key"])
            or ("keyword" in context["page_key"] and "keyword" + was[:15] in context["page_key"])
        )
    ):
        return "closing_heading"


def scan(meta, p, page, units):
    people = meta.get("authors") or []
    names = {key(a.get(k)) for a in people if isinstance(a, dict) for k in ("name", "roman") if a.get(k)}
    old = {f: (meta.get(f) or {}).get("value") or "" for f in ("title", "title_en")}
    channels = units(p)
    results = defaultdict(dict)
    page_key = key(page)
    for idx, u in enumerate(channels[:12]):
        if u.get("type") not in ("Section-header", "Title") and not (
            p > 2 and re.match(r"(?i)^<\s*abstract\s*>", u.get("main_text") or "")
        ):
            continue
        for text, marker in gather(u):
            candidates = [(text, marker)]
            if idx + 1 < len(channels):
                for extra, mark in gather(channels[idx + 1]):
                    if _HY.match(extra) and 6 <= len(key(extra)) <= 105 and not _BAD.search(extra):
                        candidates.insert(0, (text + " " + extra, mark or marker))
            for body, mark in candidates:
                if (
                    re.search(r"[A-Za-z] *1$", body)
                    and re.search(r"(?m)^1\s+This (?:case|research|study|paper|work)\b", page)
                    and re.search(r"(?i)issn", page[:200])
                ):
                    body, mark = body[:-1].rstrip(), "1"
                field = acceptable(body)
                if not field or (field == "title" and p > 1) or (p > 1 and field == "title_en" and p <= 2):
                    continue
                k = key(body)
                if k == key(old[field]) or k not in page_key:
                    continue
                for a, b, left, right in location(page, k):
                    raw = page[a:b]
                    if len(raw.splitlines()) > 6 or len(raw) > 390:
                        continue
                    trailing = page[b:].splitlines()
                    after = [s.strip() for s in trailing if s.strip()][:4]
                    preceding = [s.strip() for s in page[:a].splitlines() if s.strip()]
                    prev = preceding[-1] if preceding else ""
                    label = any(_BASE.fullmatch(s) for s in preceding[-3:])
                    if (
                        p > 2
                        and any(
                            re.search(r"(?i)\bVol\.\s*\d.*\bNo\.\s*\d|doi\.org/10\.", s) for s in preceding[-2:]
                        )
                        and re.search(r"(?i)\bAbstract\b|\d\)Department of", page[b : b + 600])
                    ):
                        label = True
                    if p > 2 and not label and not re.search(r"\bVol\.\s*\d|[-–]\s*\d+\s*[-–]", prev):
                        continue
                    if raw[-1].isdigit() and right.startswith(")") and not body.endswith(")"):
                        continue
                    if _HANGUL.search(raw) and field == "title_en":
                        continue
                    # Only allow a whole row, a marked byline, or a title
                    # followed by its footnote. A subtitle is part of it.
                    post = re.sub(r"^[\s.\-:：—–’'”〉」】\])?!]+", "", right)
                    pdf_note = re.match(r"^(?:[＊*†‡※]+|\d{1,2}\)|[¹²³⁴⁵⁶⁷⁸⁹]|1$)", post)
                    if pdf_note:
                        mark = mark or pdf_note[0]
                        post = post[pdf_note.end() :].lstrip()
                    rest = (
                        post
                        if key(post)
                        else (
                            after[1]
                            if right.strip() and len(after) > 1
                            else after[0]
                            if not right.strip() and after
                            else ""
                        )
                    )
                    if rest and _HY.match(rest):
                        continue
                    if not key(rest) and len(after) > 1:
                        rest = after[1]
                    adjacent = bool(rest and author_start(rest, names))
                    if not adjacent and not (not rest and re.fullmatch(r"[가-힣 ]{2,15}[*†]+", prev)):
                        continue
                    if post and not author_start(post, names):
                        continue
                    if len(key(rest)) > 98 and not any(key(rest).startswith(n) for n in names):
                        continue
                    context = {
                        "page": p,
                        "marker": mark,
                        "after": rest,
                        "raw": raw,
                        "prev": prev,
                        "label": label,
                        "page_key": page_key,
                        "note_confirmed": bool(pdf_note or mark),
                    }
                    rule = gate(old[field], body, field, context, names)
                    if not rule:
                        continue
                    verified = witness(channels, [body])
                    if len(verified) < 2:
                        continue
                    proof = {
                        "raw": raw,
                        "unit": u.get("uid"),
                        "channels": verified,
                        "marker": mark,
                        "preceding": prev[:74],
                        "following": rest[:94],
                        "heading_type": u.get("type"),
                    }
                    results[field].setdefault(k, (rule, body, p, proof))
                    break
    return results


def reconcile(meta, pages, units, offer, disabled):
    if not units or not pages or all(r in disabled for r in RULES):
        return
    before = (meta.get("title_en") or {}).get("value")
    found = defaultdict(dict)
    for p, t in sorted(pages.items()):
        if (
            not t
            or p not in (1, max(pages), max(pages) - 1, max(pages) - 2)
            or p != 1
            and not re.search(r"(?i)abstract|key\s*words?\s*[:：]", t)
        ):
            continue
        for field, choices in scan(meta, p, t, units).items():
            found[field].update(choices)
    for field, choices in found.items():
        if len(choices) != 1:
            continue
        rule, body, p, proof = next(iter(choices.values()))
        if rule not in disabled:
            offer(rule, field, body, p, proof)

    # Recover names in this pass if the adjacent byline parser only now
    # has a complete title. Keep the original byline switch effective.
    if (
        "heading_anchored_byline" in disabled
        or "adjacent_names" in disabled
        or (meta.get("title_en") or {}).get("value") == before
        or meta.get("abstain")
    ):
        return
    match = attached_byline(meta, pages, max(pages))
    if not match:
        return
    title, roman, pg, source = match
    authors = copy.deepcopy(meta["authors"])
    if title != meta["title_en"]["value"] or all(a.get("roman") for a in authors):
        return
    front = witness(units(1), [a["name"] for a in authors])
    tail = witness(units(pg), roman)
    if min(len(front), len(tail)) < 2:
        return
    for person, name in zip(authors, roman):
        if not person.get("roman"):
            person["roman"] = name
            person.setdefault("evidence", {})["printed_name_en"] = {"page": pg, "name": name}
    offer(
        "heading_anchored_byline",
        "authors",
        authors,
        1,
        dict(
            source,
            pages=sorted({1, pg}),
            channels=front,
            english={"page": pg, "names": roman, "channels": tail},
        ),
    )
