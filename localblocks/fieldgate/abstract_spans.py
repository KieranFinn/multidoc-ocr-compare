"""Resolve repeated readings of the same abstract passage without generating prose."""
from __future__ import annotations

import re
from collections import defaultdict

from .apply import key, require

LABEL = re.compile(r"(?i)^\W*(?:abstract|bstract|summary)(?:[\s*：:|】\]〉>-]+)(?=[A-Z])")
FINISH = re.compile(r"""[.!?。][”’'"\])»]*$""")
LATEX = re.compile(r"\\(?:[a-zA-Z]{2,}|[{}])|[$]\s*[\^_]|[$][^$\n]{1,90}[$]")
CAMPUS = re.compile(r"(?i)univer(?:sity|isty)|graduate school|institute of|professor|department of")


# Several journals print a complete citation before the first sentence
# and a parenthesized affiliation after the last. Require both a full date
# and an issue/page-range boundary; a year inside prose is insufficient.
CITATION = re.compile(
    r"^.{1,100}?\b(?:19|20)\d{2}\.\s*\d{1,2}\.\s*\d{1,2}\.\s+.{20,400}?"
    r"\b\d{1,4},\s*\d{1,5}\s*[-–]\s*\d{1,5}\.\s+(?=[A-Z])"
)
AFFILIATION = re.compile(r"(?i)(?<=[.!?])\s+\([^()]{1,85}\b(?:University|College|Institute)\s*\)\s*$")
ANGLE = re.compile(r"\\(?:langle|rangle)\b")


def strip_credit(t):
    return AFFILIATION.sub("", CITATION.sub("", t)).strip()


def coverage(a, b):
    if len(a) < 20:
        return float(bool(a) and a in b)
    grams = [a[i:i + 16] for i in range(0, len(a) - 15, 8)]
    return sum(g in b for g in grams) / len(grams)


def repeated(text):
    """Length of an immediately repeated suffix, allowing lost punctuation."""
    if len(text) < 70:
        return 0
    k = text.rfind(text[-26:], 0, len(text) - 32)
    if k < 0:
        return 0
    n = len(text) - k - 26
    if n >= 35 and len(text) >= 2 * n and text[-n:] == text[-2 * n:-n]:
        return n
    return 0


def duplicates(k):
    return any(k[i:i + 90] in k[:i] for i in range(90, len(k) - 89, 18))


def _quality(t):
    return (not LATEX.search(t), bool(FINISH.search(t)), t.count(" "), -len(t))


def _prefix(text, n):
    """Cut after n normalized characters without indexing Unicode by folded length."""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi) // 2
        if len(key(text[:mid])) <= n:
            lo = mid + 1
        else:
            hi = mid
    out = text[:lo - 1].strip()
    require(key(out) == key(text)[:n], "ambiguous_overlap")
    return out


def choose(number, segment, text, entries):
    """Accept another reading only of the same block, with matching boundaries.

    Some OCR mergers append the next column a second time inside one reading.
    Collapse that interval only when a second reading attests the shorter version.
    """
    if segment.text != text or len(text) < 40:
        return number, segment, text
    options = {}
    weights = defaultdict(set)
    s = LABEL.sub("", text)
    old = key(ANGLE.sub("", s))
    for i, entry in entries.items():
        if (entry.page, entry.uid) != (segment.page, segment.uid):
            continue
        t = LABEL.sub("", entry.text)
        k = key(ANGLE.sub("", t))
        if len(k) < 35:
            continue
        if k != old:
            if not (k[:22] == old[:22] and k[-22:] == old[-22:]):
                continue
            if coverage(k, old) < .8 or coverage(old, k) < .8:
                continue
        options[i] = (k, t)
        weights[k].update(entry.channels)
    if not options:
        return number, segment, s
    winner = max(options, key=lambda i: (
        not duplicates(options[i][0]), not repeated(options[i][0]),
        not LATEX.search(options[i][1]), len(weights[options[i][0]]),
        bool(FINISH.search(options[i][1])), i == number, _quality(options[i][1])
    ))
    return winner, entries[winner], options[winner][1]


def trim(text, names, entries):
    """Remove a fused credit only if independently delimited by another OCR line or a byline."""
    text = LABEL.sub("", text)
    if CAMPUS.search(text[:100]):
        k = key(text)
        candidates = [e.text for e in entries.values()
                      if 75 <= len(e.text) < len(text) and len(e.text) > len(text) * .45
                      and not CAMPUS.search(e.text[:65]) and k.endswith(key(e.text))]
        if candidates:
            t = max(candidates, key=len)
            m = text.lower().rfind(t[:18].lower())
            if 0 < m < 180 and CAMPUS.search(text[:m]):
                text = text[m:].strip()
    if names and len(key("".join(names))) >= 8:
        suffix = r"\s*(?:[·&,，ㆍ]|and)\s*".join(map(re.escape, names))
        text = re.sub(r"\s+" + suffix + r"\s*$", "", text, flags=re.I)
    return strip_credit(text)


def join(portions):
    """Ignore a literal continuation already included in another selected span."""
    full = ""
    for piece in portions:
        left, right = key(full), key(piece)
        require(right, "empty_span")
        if left and len(right) >= 24 and left.endswith(right):
            continue
        if (len(right) >= 90 and len(left) > len(right)
                and left.endswith(right[-24:]) and coverage(right, left[-len(right) - 16:]) >= .9):
            continue
        if len(left) >= 24 and right.startswith(left):
            full = piece
            continue
        require(not left or not (right in left or left in right), "repeated_span")
        if len(right) >= 40 and left:
            # A long channel reading may stop part way through the next block.
            offset = left.rfind(right[:36])
            if offset >= 0 and right.startswith(left[offset:]):
                full = _prefix(full, offset) if offset else ""
                left = key(full)
            require(coverage(right, left) < .7, "overlapping_spans")
        sep = "\n" if FINISH.search(full) else " "
        if full.endswith(("-", "\u00ad")) and piece[0].islower():
            sep = ""
        full = full + sep + piece if full else piece
    return full


def guard_repeats(value):
    k = key(value)
    seen = set()
    for i in range(len(k) - 89):
        token = k[i:i + 90]
        require(token not in seen, "overlapping_spans")
        seen.add(token)


def page_order(ids, entries, ix):
    """A tall OCR rectangle can swallow the whole column up to a page break.

    Keep the reader's order on ordinary pages and side-by-side columns.
    Reorder only the overlapping, full-width containers on a continuing page.
    """
    order = list(ids)
    by_page = defaultdict(list)
    for position, number in enumerate(ids):
        by_page[entries[number].page].append(position)
    for page, positions in by_page.items():
        if page + 1 not in by_page or len(positions) < 2:
            continue
        boxes = {i: ix[page, entries[ids[i]].uid]["box"] for i in positions}
        if not all(b and b[2] - b[0] >= .52 for b in boxes.values()):
            continue
        # A normal two-column page has narrower, disjoint horizontal ranges.
        if min(b[2] for b in boxes.values()) - max(b[0] for b in boxes.values()) < .45:
            continue
        if not any(b[3] - b[1] >= .61 and b[3] > .82 and
                   any(b[1] <= c[1] < c[3] < b[3] for c in boxes.values()) for b in boxes.values()):
            continue
        for i, j in zip(positions, sorted(positions, key=lambda k: boxes[k][3])):
            order[i] = ids[j]
    return order


def cutoff(text, segment, entries):
    """Trim a split Key / words table only at a corroborated sentence end."""
    if not re.search(r"(?i)\bkey\b.{1,120}\bwords\b", text[-360:]):
        return text
    related = [e.text for e in entries.values() if e.uid == segment.uid and e.page == segment.page]
    if not any(re.search(r"(?i)key\s*words?", t) for t in related):
        return text
    k = key(text)
    for t in related:
        if len(t) > 130 and FINISH.search(t):
            ending = key(t)[-50:]
            end = k.rfind(ending)
            if end >= 0 and 20 <= len(k) - end - len(ending) <= 350:
                trimmed = _prefix(text, end + len(ending))
                if FINISH.search(trimmed):
                    return trimmed
    return text


def body_box(review, mark, value, evidence):
    """Some unified header boxes stop above a paragraph in an OCR child.

    Stay on the same verified page, block and channel. Return the unchanged
    block rectangle if the reader didn't store a matching physical part.
    """
    import math

    page, uid = mark["page"], mark["uid"]
    doc = getattr(review, "printed", None) or {}
    native = (doc.get("pages") or {}).get(str(page))
    if not native:
        return mark
    block = next((b for b in native["blocks"] if b["uid"] == uid), None)
    if not block:
        return mark
    allowed = {e["channel"] for e in evidence if (e["page"], e["uid"]) == (page, uid)}
    w, h = native["width"], native["height"]
    width, height = review.sizes[page]
    prefix = key(value)[:42]
    candidates = []
    for channel, parts in (block.get("parts") or {}).items():
        if channel not in allowed:
            continue
        for part in parts:
            box = part.get("box")
            if not box or len(box) != 4 or prefix not in key(part.get("text") or ""):
                continue
            if not all(isinstance(v, (float, int)) and math.isfinite(v) for v in box):
                continue
            x, y, r, b = box
            if 0 <= x < r <= w and 0 <= y < b <= h:
                candidates.append(((r - x) * (b - y), [round(z * a / bound, 2)
                                   for z, a, bound in zip(box, (width, height) * 2, (w, h) * 2)]))
    return dict(mark, box=min(candidates)[1]) if candidates else mark


def locate_credit_echo(ids, texts, entries, ix):
    """A paragraph fused with a byline may actually be below a page break.

    Move it only if it has its own next-page block below a separately attested
    continuation of the preceding body. Do not infer order from wording.
    """
    if len(ids) < 2:
        return ids, texts
    first, last = entries[ids[0]], entries[ids[-1]]
    if first.page != last.page or not CAMPUS.search(first.text[:95]) or first.text == texts[0]:
        return ids, texts
    target = key(texts[0])
    tail = key(texts[-1])
    if len(target) < 90:
        return ids, texts
    for number, e in entries.items():
        if e.page != first.page + 1 or key(e.text) != target:
            continue
        box = ix[e.page, e.uid]["box"]
        if not box:
            continue
        for nearby in entries.values():
            if nearby.page != e.page or len(nearby.channels) < 2 or nearby.uid == e.uid:
                continue
            before = ix[nearby.page, nearby.uid]["box"]
            end = key(nearby.text)
            if before and before[3] <= box[1] and len(end) >= 15 and tail.endswith(end):
                return ids[1:] + [number], texts[1:] + [e.text]
    return ids, texts


def _words(text):
    for token in re.finditer(r"[A-Za-z]{3,45}\b", text):
        i, j = token.span()
        left, right = key(text[max(0, i - 36):i])[-8:], key(text[j:j + 36])[:8]
        if len(left) == len(right) == 8:
            yield (left, right), token


def _one_letter(a, b):
    """Compare literal readings. Never generate a spelling or edit numbers."""
    if len(a) > len(b):
        a, b = b, a
    return len(b) == len(a) + 1 and any(b[:i] + b[i + 1:] == a for i in range(len(b)))


def printed_spellings(value, evidence, views, document):
    """Recover printed spellings only within an already accepted body.

    Require one alternative OCR reading in the SAME block and one unique
    PDF text-layer occurrence in the same eight-character context on both
    sides. A more fluent OCR reading must not silently modernize the source.
    """
    from .apply import index_block

    ix = index_block(views)
    cache, candidates = {}, defaultdict(list)
    for ev in evidence:
        p, uid, selected = ev["page"], ev["uid"], ev["channel"]
        if p not in cache:
            page = (document.get("pages") or {}).get(str(p), {})
            cache[p] = key(" ".join(r.get("text") or "" for r in page.get("rows", [])))
        source = cache[p]
        if not source:
            continue
        readings = ix[p, uid]["readings"]
        original = key(readings[selected])
        for channel, text in readings.items():
            if channel == selected:
                continue
            for (l, r), word in _words(text):
                candidate = word.group()
                anchor = l + candidate.lower() + r
                if anchor not in original and source.count(anchor) == 1:
                    candidates[l, r].append((original, source, candidate, dict(ev, channel=channel)))
    if not candidates:
        return value, []
    edits = []
    for (l, r), word in _words(value):
        current = word.group()
        anchor = l + current.lower() + r
        matches = [(other, proof) for block, source, other, proof in candidates.get((l, r), ())
                   if block.count(anchor) == 1 and anchor not in source and _one_letter(current, other)]
        if len({spelling for spelling, _ in matches}) == 1:
            spelling, witness = matches[0]
            edits.append(dict(start=word.start(), before=current, after=spelling, witness=witness))
    if len(edits) > 4 or len(evidence) + len(edits) > 80:
        return value, []
    for edit in reversed(edits):
        start = edit["start"]
        value = value[:start] + edit["after"] + value[start + len(edit["before"]):]
    return value, edits
