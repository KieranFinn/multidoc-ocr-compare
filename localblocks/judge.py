"""Justify change at a physical seam. The frame being unique is not sufficient."""

import re
from difflib import SequenceMatcher

from .regions import SIGN, SUB, UNIT, language, letters, short_name


def heading_reading(frame):
    """Keep a literal suffix unless a matching, separately typeset paper note owns it."""
    suffix = re.search(r"[＊*†‡]+$", frame.value)
    if not suffix:
        return frame.value, None
    word = suffix[0]
    last = frame.rows[-1]
    if not last.value.rstrip().endswith(word) or len(last.proof) < 2:
        return frame.value, None
    eligible = []
    for row in frame.page.lines:
        if not (
            row.y > max(0.60 * frame.page.height, last.y + 6 * last.pt)
            and row.margin >= 2
            and row.pt < 0.90 * last.pt
            and row.raw.startswith(tuple("*＊†‡"))
        ):
            continue
        if not re.search(r"(?:논문|연구|paper|article|study|work|research)", row.raw, re.I):
            continue
        if not re.search(r"(?:수행|지원|funded|supported|grant)", row.raw, re.I):
            continue
        channels = {}
        for uid in {pr["uid"] for pr in row.proof.values()}:
            for ch, text in frame.page.blocks[uid]["votes"]:
                if re.match("^" + re.escape(word) + r"(?![*＊†‡])", text.strip()) and letters(
                    row.raw
                ) in letters(text):
                    channels[ch] = uid
        if len(channels) >= 2:
            eligible.append((row, channels))
    if len(eligible) != 1:
        return frame.value, None
    note, channels = eligible[0]
    return frame.value[: suffix.start()].rstrip(), dict(
        marker=word, row=last.id, note=note.evidence(), votes=channels
    )


def short_delta(a, b):
    # Localized glyph difference. Evidence comes from the individual printed rows.
    if a == b or min(map(len, [a, b])) < 9 or abs(len(a) - len(b)) > 2:
        return False
    diff = [
        (i, j, x, y)
        for op, i, j, x, y in SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes()
        if op != "equal"
    ]
    return len(diff) == 1 and max(diff[0][1] - diff[0][0], diff[0][3] - diff[0][2]) <= 2


def closed(frame):
    a, b = frame.rows[-1], frame.following
    if any(len(row.proof) < 2 for row in frame.rows):
        return False
    if frame.boundary not in ("credit", "affiliation", "section"):
        return False
    if b.pt >= 0.96 * a.pt and (b.head or (b.y - a.y) / a.pt < 1.72):
        return False
    if frame.boundary == "section":
        return b.label
    if SUB.match(b.value):
        return False
    if len(b.key)>78:
        # Full address and position inside the parentheses of the byline.
        if not (frame.boundary=="affiliation" and len(b.proof)>=2 and b.pt<0.84*a.pt
               and re.fullmatch(r"[A-Z][A-Za-z'’., -]{4,44}\([^()]{6,154}\)",b.value)
               and UNIT.search(b.value)):return False
    if (frame.boundary=="credit" and short_name(b.value) and not b.head
        and len(frame.credit)>=2 and frame.credit[0] is b and len(b.proof)>=2
        and len(frame.credit[1].proof)>=2 and frame.credit[1].pt<0.88*b.pt
        and UNIT.search(frame.credit[1].raw)and frame.credit[1].y-b.y<2*b.pt):
        return True
    return b.pt < 0.94 * max(x.pt for x in frame.rows) or bool(SIGN.search(b.raw))


def displaced(tail, credit):
    # Text removed as a byline must be explained *completely*, never by a shared word.
    if len(tail) < 3 or not any(c.isalpha() for c in tail):
        return False
    accum = ""
    for row in credit:
        if row.head or re.search(r"\d{4}", row.raw) or row.raw.startswith(("(", "（")):
            return False
        if not (short_name(row.value) or UNIT.search(row.value) or SIGN.search(row.raw)):
            return False
        if len(row.proof) < 2:
            return False
        x = letters(row.value)
        accum += x
        if x == tail or accum == tail:
            return True
    return False


def justify(frame, current):
    a, b = letters(current), letters(frame.value)
    if a == b or not closed(frame):
        return None
    if not a:
        # Missing fields have no anchor. Require a genuine person/credit boundary.
        if (
            frame.lang == "lat"
            and frame.boundary in ("credit", "affiliation")
            and len(b) >= 15
            and (max(v.head for v in frame.rows) >= 2 or frame.previous and frame.previous.label)
            and frame.credit
            and (short_name(frame.credit[0].value) or SIGN.search(frame.credit[0].raw))
            and len(frame.rows[0].proof) >= 2
            and frame.channels
        ):
            return "printed_heading"
        return
    if language(current) != frame.lang:
        return
    if a.startswith(b) and displaced(a[len(b) :], frame.credit):
        return "credit_outside"
    if (len(a)>=4 and len(frame.rows)>1 and len(frame.channels)>=2
        and a==frame.rows[0].key and frame.rows[0].value.endswith((":", "："))
        and all(r.head>=2 for r in frame.rows) and len(frame.following.proof)>=2
        and frame.boundary=="credit"):
        return "after_colon"
    if len(b) >= len(a) and short_delta(a, b):
        return "printed_glyph"
    parts = [letters(r.value) for r in frame.rows]
    for ix in range(len(parts)):
        for end in range(ix + 1, len(parts) + 1):
            anchor = "".join(parts[ix:end])
            if len(anchor) < 7 or anchor == b:
                continue
            if a == anchor or short_delta(a, anchor):
                return "closed_extension"
            if anchor and a.startswith(anchor) and displaced(a[len(anchor) :], frame.credit):
                return "replace_misjoined_credit"
    return None
