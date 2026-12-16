"""Read printed keyword cells and the preceding inline English abstract.

A PDF boundary selects the text. Independent channel readings verify the label
and the start/end of the selected span. No external comparison data is read.
"""

import html
import re
import unicodedata

RULES = ("english_inline", "stacked_terms", "bounded_terms")
_INLINE = re.compile(r"(?m)^[ \t]*Abstract[ \t]+(?=[A-Z])")
_END = re.compile(r"(?im)^[ \t]*key[ \t]*words?\b[ \t]*[:：]?[ \t]+(?=[A-Za-z0-9])")
_STACKED = re.compile(r"(?im)^[ \t]*Key[ \t]*\n[ \t]*words[ \t]*[:：]?\s+")
_WORDS = re.compile(r"(?im)^[ \t]*Key[ \t]*words?[ \t]*[:：][ \t]+")
_STOP = re.compile(
    r"(?m)^[ \t]*(?:INTRODUCTION[ \t]*$|Short Communication[ \t]*$|Original Article[ \t]*$|"
    r"Received\s+(?:[A-Z][a-z]+\.?\s+)?\d{1,2}[,./ ]|[A-Z][A-Za-z .&'-]{2,54}\.\s+(?:19|20)\d{2}\s+[A-Z][a-z]{2};\d+\(\d+\):\d+)"
)
_NOISE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\ue000-\uf8ff\ufffd가-힣]|@|https?://|www\.|<[^>]*>", re.IGNORECASE
)


def compact(s):
    text = html.unescape(
        re.sub(r"</?(?:table|tr|td|th|b|i|sup|sub|strong)(?:\s[^>]*)?>", " ", s or "", flags=re.IGNORECASE)
    )
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def support(units, label, body, *, table=False):
    """Two OCR engines must support the same span in reading order."""
    target = compact(body)
    if not target:
        return
    readings = {}
    for unit in units:
        for r in unit.get("readings") or []:
            if r.get("ch") and r.get("text"):
                readings.setdefault(r["ch"], []).append((unit.get("uid"), r["text"]))
    accepted = {}
    whole = {}
    side = {}
    for channel, rows in readings.items():
        if table and not any(
            re.search(r"(?is)<td\b[^>]*>\s*key\s*words?\s*</td>\s*<td", text) for _, text in rows
        ):
            for uid, text in rows:
                # Some table readers interleave the two cells row-by-row.
                m = re.match(r"(?i)^Key\s+(.{5,270},)\s+words\s+([^\n]{6,300})", text.strip())
                if m and compact(m[1] + m[2]) == target:
                    side[channel] = [uid]
            continue
        joined = "".join(compact(t) for _, t in rows)
        if label == "abstract":
            if target in joined:
                whole[channel] = [
                    uid for uid, t in rows if target[:28] in compact(t) or target[-28:] in compact(t)
                ]
            if (
                joined.count(label + target[:42]) != 1
                or target[-42:] + "keyword" not in joined
                or joined.index(label + target[:42]) >= joined.index(target[-42:] + "keyword")
            ):
                continue
            anchors = (target[:42], target[-42:])
        else:
            if label + target not in joined:
                continue
            anchors = (target[:18], target[-18:])
        accepted[channel] = [uid for uid, t in rows if any(k in compact(t) for k in anchors)]
    if table and accepted:
        accepted.update(side)
    if label == "abstract" and accepted and len(whole) >= 2:
        accepted.update(whole)
    if len(accepted) >= 2:
        return accepted


def inline_summary(front, current, units):
    heads = list(_INLINE.finditer(front))
    ends = list(_END.finditer(front))
    if len(heads) != 1 or len(ends) != 1 or heads[0].end() >= ends[0].start():
        return
    head, tail = heads[0], ends[0]
    prefix = front[: head.start()]
    local_head = re.compile(r"(?m)^[ \t]*(?:주제어|주요어|키워드|초[ \t]*록|요[ \t]*약)[ \t:：]")
    reversed_order = not local_head.search(prefix)
    if reversed_order and not (
        local_head.search(front[tail.end() : tail.end() + 480]) and re.search("[가-힣]", prefix)
    ):
        return
    raw = front[head.end() : tail.start()].strip()
    body = " ".join(raw.split())
    starts_with_heading = compact(current) == "abstract" + compact(body)
    if (
        not 280 <= len(body) <= 3700
        or _NOISE.search(body)
        or (not body.endswith(".") and not starts_with_heading)
        or re.search(
            r"(?im)^\s*(?:[*†‡]|introduction\b|corresponding\s+author|references\b|figure\s+\d|table\s+\d)",
            raw,
        )
        or len(re.findall(r"[a-zA-Z]+", body)) < 48
    ):
        return
    old = compact(current)
    new = compact(body)
    if old == new:
        return
    if current and not (
        old.startswith("abstract")
        or "<table" in current.lower()
        or re.search("[가-힣]", current)
        or (len(old) >= 180 and old in new)
        or reversed_order
        or re.search(r"[_{}]\S*=", current)
    ):
        return
    evidence = support(units(1), "abstract", body)
    if evidence:
        return body, {
            "order": "english_first" if reversed_order else "korean_first",
            "label": "Abstract",
            "start": body[:48],
            "end": body[-48:],
            "next_label": tail[0].strip(),
            "channels": evidence,
        }


def split_terms(raw):
    if (
        not 18 <= len(raw) <= 380
        or _NOISE.search(raw)
        or re.search(r"[#<>@{}]|(?:\.\s+)[A-Z][a-z]{3,}\s+[a-z]", raw)
    ):
        return
    sep = ";" if ";" in raw else ","
    result = [" ".join(term.split()) for term in raw.split(sep)]
    if not 3 <= len(result) <= 14 or len(set(result)) != len(result):
        return
    if not all(
        2 <= len(t) <= 100 and t.count("(") == t.count(")") and re.search("[A-Za-z]{2}", t) for t in result
    ):
        return
    return result


def keyword_band(page, units, stacked):
    label = _STACKED if stacked else _WORDS
    matches = list(label.finditer(page))
    if len(matches) != 1:
        return
    m = matches[0]
    tail = page[m.end() :]
    if stacked:
        # The right-hand table cell ends at the page edge or the dated receipt row.
        raw = re.split(r"(?m)^[ \t]*원고투고일\s+(?:19|20)\d{2}년", tail, maxsplit=1)[0].strip()
        page_no = 2
    else:
        stop = _STOP.search(tail)
        if not stop or stop.start() > 380:
            return
        raw = tail[: stop.start()].strip()
        page_no = 1
    if len(raw.splitlines()) > 4 or raw.endswith((",", ";")):
        return
    terms = split_terms(raw)
    if not terms:
        return
    evidence = support(units(page_no), "keywords", raw, table=stacked)
    if evidence:
        return terms, {
            "label": m[0].strip(),
            "source": raw,
            "channels": evidence,
            "end": "table" if stacked else stop[0].strip(),
        }


def reconcile(meta, pages, units, offer, disabled):
    if not units:
        return
    front = pages.get(1, "")
    if "english_inline" not in disabled:
        correction = inline_summary(front, (meta.get("abstract_en") or {}).get("value") or "", units)
        if correction:
            offer("english_inline", "abstract_en", correction[0], 1, correction[1])
    english = meta.get("keywords_en") or []
    original = meta.get("keywords") or []
    if not all(isinstance(x, str) for x in [*original, *english]):
        return
    stacked = not english
    rule = "stacked_terms" if stacked else "bounded_terms"
    if rule in disabled:
        return
    page = 2 if stacked else 1
    result = keyword_band(pages.get(page, ""), units, stacked)
    if not result:
        return
    terms, proof = result
    if english:
        # A partial list is not enough to delete other terms. Require a repeated
        # prefix and explicit editorial/prose intrusion or a detached final term.
        if english == terms or len(english) < len(terms):
            return
        if compact("".join(terms)) == compact("".join(english)):
            return
        intrusion = r"(?i)\b(?:Conceptualization|Data curation|Formal analysis|Funding acquisition):|\b(?:Received|Accepted|Revised)\s+[A-Z][a-z]+\s+\d+|\b[a-z]{3,}\s+[a-z]+\s+\(\d+\)$"
        if not any(re.search(intrusion, s) for s in english):
            return
        if not all(compact(a) == compact(b) for a, b in zip(english[:2], terms[:2])):
            return
        if not (
            len(english) > len(terms)
            or (
                compact(english[-1]).startswith(compact(terms[-1]))
                and len(english[-1]) > len(terms[-1]) + 8
            )
        ):
            return
    offer(rule, "keywords_en", terms, page, proof)
    # Preserve a separate Korean list. Clean the existing Latin fallback only
    # when it mirrors the contaminated list or contains fragments of the table.
    if (
        original
        and not re.search("[가-힣]", "".join(original))
        and (
            original == english
            or (
                stacked
                and any("<td>" in x or "</td>" in x for x in original)
                and (
                    compact(terms[0]) in compact("".join(original))
                    or all(compact(t) in compact("".join(original)) for t in terms[-2:])
                )
            )
        )
    ):
        offer(rule, "keywords", list(terms), page, dict(proof, existing_fallback=True))
