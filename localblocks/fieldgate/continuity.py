"""Detect truncated keyword lists and abstract boundaries in the resident page window.

These checks return only a review reason and page numbers. A PDF line can
corroborate a candidate, but the request still carries only original OCR readings.
"""

import re

from .candidates.core import norm

_EN = re.compile(r"[a-zA-Z]")
_KO = re.compile(r"[가-힣]")
_TERMS = re.compile(
    r"(?i)(?:\bkey[\s-]*(?:words?|terms)\b|주\s*제\s*어|핵\s*심\s*(?:용\s*)?어|주\s*요\s*어|색\s*인\s*어|중\s*심\s*어|키\s*워\s*드)"
)
_HEADING = re.compile(r"(?i)^[^a-z가-힣]{0,6}(?:국문\s*)?(?:요\s*약|초\s*록|abstract\b|summary\b)")
_TERM_METHODS = frozenset(("term_label", "term_column", "terms_following"))


def readings(ix, block):
    return (v.text for v in ix.votes.get(block.uid, {}).values())


def _wrap(ix, page, last, extra):
    if not re.fullmatch("[가-힣]{3,15}", extra):
        return False
    lines = ix.rows.get(page, ())
    return any(
        a.key.endswith(last)
        and b.key == extra
        and 0 < b.y - a.y < 0.05
        and -0.025 <= b.box[0] - a.box[0] < 0.22
        and b.text.strip() == extra
        for a, b in zip(lines, lines[1:])
    )


def _interrupted_label(ix, block, packed):
    # In a hanging list the centred label may occur *inside* the OCR text.
    # Require a second reading with the same head, and one with the uninterrupted list.
    heads = []
    streams = []
    for s in readings(ix, block):
        label = _TERMS.search(s)
        if not label:
            continue
        before = s[: label.start()]
        left, right = norm(before), norm(s[label.end() :])
        streams.append((left, right))
        if (
            right == packed
            and len(left) >= 9
            and "," in before
            and _EN.search(before)
            and not _KO.search(before)
            and not re.search(r"[?!]|\.\s*$|\bvol\.|\d{4}", before, re.I)
        ):
            heads.append(left)
    return len(heads) >= 2 and any(
        heads.count(h) >= 2 and any(h + packed in lane for pair in streams for lane in pair) for h in heads
    )


def terms(b, ix, field, pages, score):
    original = b.original[field]
    base = [norm(s) for s in original]
    packed = "".join(base)
    if len(base) < 2 or not 7 <= len(packed) <= 450 or not all(base):
        return
    for c in b.groups[field].choices:
        if "keep" in c.methods or _TERM_METHODS.isdisjoint(c.methods):
            continue
        alt = [norm(x) for x in c.value()]
        p = c.features.get("page")
        if p not in pages or not all(alt):
            continue
        if len(alt) > len(base):
            if alt[-len(base) :] == base:
                yield "term_head_omitted", [p]
            if "".join(alt) == packed and (
                c.features.get("native") or any(re.search(r"[a-z][.]\s+[a-z]", x) for x in original)
            ):
                yield "term_separator", [p]
        if (
            len(alt) == len(base)
            and alt[:-1] == base[:-1]
            and alt[-1].startswith(base[-1])
            and _wrap(ix, p, base[-1], alt[-1][len(base[-1]) :])
        ):
            yield "term_line_wrap", [p]
    if field != "KEYWORD_EN" or len(packed) < 14:
        return
    for p in pages:
        for block in ix.by_page.get(p, ()):
            if not 15 < len(block.text) <= 680 or not (label := _TERMS.search(block.text)):
                continue
            if block.role == "Text" and label.start() >= 9 and _interrupted_label(ix, block, packed):
                yield "term_label_inside_list", [p]
            if score >= 0.2:
                # A minority spelling alone is weak: restrict it to a near-cutoff list.
                seen = [norm(s[m.end() :]) for s in readings(ix, block) if (m := _TERMS.search(s))]
                if packed in seen and any(_missing_letter(s, packed) for s in seen):
                    yield "term_spelling_disagreement", [p]


def _missing_letter(text, current):
    if len(text) + 1 != len(current):
        return False
    j = next((i for i, (x, y) in enumerate(zip(text, current)) if x != y), None)
    return bool(j and 2 < j < len(text) - 2 and current[j].isalpha() and text[j:] == current[j + 1 :])


def _body(ix, block, lang, current):
    # Check the middle and end too: page metadata may name only page one
    # even though the extracted abstract already contains the continuation.
    s = block.text
    if (
        block.role != "Text"
        or len(s) < 50
        or len(s) > 10000
        or len(block.key) < 32
        or len(ix.votes.get(block.uid, {})) < 2
        or _TERMS.search(s[:60])
        or _HEADING.match(s)
    ):
        return False
    if len(lang.findall(s[:115])) < (37 if lang is _EN else 24) or (lang is _EN and _KO.search(s[:45])):
        return False
    k = block.key
    return all(piece not in current for piece in (k[len(k) // 2 - 8 : len(k) // 2 + 8], k[-16:]))


def _term_heading(block, lang):
    mark = _TERMS.search(block.text[:22])
    return mark and mark.start() < 7 and lang.search(mark[0])


def _follow(ix, page, blocks, j, lang, current):
    block = blocks[j]
    for k in range(j + 1, min(j + 7, len(blocks))):
        nxt = blocks[k]
        if not (
            -0.013 <= nxt.y - block.box[3] <= 0.055
            and abs(nxt.box[0] - block.box[0]) < 0.046
            and abs(nxt.box[2] - block.box[2]) < 0.092
        ):
            continue
        if not _body(ix, nxt, lang, current) or nxt.key[:16] in current:
            continue
        if k + 1 < len(blocks) and _term_heading(blocks[k + 1], lang):
            yield "abstract_before_terms", [page]
        elif (
            nxt.box[2] - nxt.box[0] < 0.47
            and j
            and any(
                _HEADING.match(u.text) and lang.search(u.text[:18]) and abs(u.box[0] - block.box[0]) < 0.08
                for u in blocks[max(0, j - 4) : j]
            )
        ):
            yield "abstract_column", [page]
    if block.box[3] <= 0.72:
        return
    following = ix.by_page.get(page + 1, ())[:9]
    for u, v in zip(following, following[1:]):
        if u.y <= 0.21 and _term_heading(v, lang) and _body(ix, u, lang, current):
            yield "abstract_across_pages", [page, page + 1]
            break
    # A second column can precede the first in y-sorted OCR. A translated
    # heading underneath separates this continuation from the other abstract.
    if lang is _KO and block.box[2] < 0.53 and len(current) < 360:
        for k, other in enumerate(blocks[:j]):
            if (
                other.box[0] > 0.5
                and _body(ix, other, lang, current)
                and other.key[:16] not in current
                and any(
                    abs(h.box[0] - other.box[0]) < 0.07
                    and 0 <= h.y - other.box[3] < 0.14
                    and _HEADING.match(h.text)
                    and _EN.search(h.text[:16])
                    for h in blocks[k + 1 :]
                )
            ):
                yield "abstract_reading_order", [page]
                break


def abstract(b, ix, field, pages):
    text = b.original[field]
    if not text or len(text) < 45:
        return
    lang = _EN if field == "ABSTRACT_EN" else _KO
    for c in b.groups[field].choices:
        if "keep" not in c.methods:
            if "parenthetic_reading" in c.methods:
                yield "abstract_parentheses", pages
            if lang is _EN and text[0].islower() and "section_to_terms" in c.methods:
                yield "abstract_start", pages
    if re.search(r"[,·](?:\s*[,·]){2,}", text) or (
        lang is _KO and len(re.findall(r"[가-힣]\s+\.\s+", text)) >= 2
    ):
        yield "abstract_punctuation", pages
    if lang is _EN and re.search(r"\s\d{2,4}\s+(?:This|The|In)\b", text[:92]):
        yield "abstract_running_head", pages
    if (
        len(pages) == 1
        and text.count("(") > text.count(")")
        and not re.search(r"[.!?]\s*$", text)
        and pages[-1] + 1 in ix.by_page
    ):
        yield "abstract_open_edge", [*pages, pages[-1] + 1]
    front = norm(text[:61])[:17]
    tail = norm(text[-61:])[-17:]
    if min(len(front), len(tail)) < 12:
        return
    for p in pages:
        blocks = ix.by_page.get(p, ())
        for j, u in enumerate(blocks):
            if len(u.text) < 48:
                continue
            if (
                lang is _KO
                and front in u.key
                and _HEADING.match(u.text)
                and sum(_HEADING.match(s) is not None and norm(s).find(front) > 28 for s in readings(ix, u))
                >= 2
            ):
                yield "abstract_leading_text", [p]
            if tail in u.key:
                yield from _follow(ix, p, blocks, j, lang, norm(text))


_KOREAN_HEADING = re.compile(r"^\W{0,8}(?:(?:국문|논문|한글)\s*)?(?:요\s*약|초\s*록)")
_ENGLISH_HEADING = re.compile(r"(?i)^\W{0,8}(?:abstract|summary)\b")


def language_page(b, ix, field, pages):
    """Supplement a wrong-language abstract with a matching header AND body."""
    text = b.original[field]
    if not text:
        return None
    lang, other, header = (
        (_EN, _KO, _ENGLISH_HEADING) if field == "ABSTRACT_EN" else (_KO, _EN, _KOREAN_HEADING)
    )
    if len(other.findall(text[:200])) < 48 or len(lang.findall(text[:200])) > 12:
        return None
    for p in sorted(ix.front, key=lambda k: (k not in pages, k)):
        blocks = ix.by_page.get(p, ())
        for j, block in enumerate(blocks[:24]):
            if not header.match(block.text[:30]):
                continue
            if any(
                t.role in ("Text", "Section-header")
                and sum(len(lang.findall(s[:190])) >= 36 for s in readings(ix, t)) >= 2
                for t in blocks[j : j + 5]
            ):
                return p
    return None
