"""Check broken words in a heading against other printed occurrences in the article."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict

from .affiliations import fold
from .readings import members

_WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+")
_FLOATING = re.compile(r"([´˜ˆ])([aeiouAEIOU])|([Cc])¸")


def _accent(match):
    if match[3]:
        return match[3] + "\u0327"
    return match[2] + {"´": "\u0301", "˜": "\u0303", "ˆ": "\u0302"}[match[1]]


def _joins(a, p, title):
    """For each join, require an intact word, a rare fragment and a physical break."""
    words = list(_WORD.finditer(title))
    if len(words) < 2:
        return
    used = set()
    counts = None
    for width in range(5, 1, -1):
        for i in range(len(words) - width + 1):
            if any(index in used for index in range(i, i + width)):
                continue
            group = words[i : i + width]
            left, right = group[0].start(), group[-1].end()
            part = title[left:right]
            if not re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ \-]+", part):
                continue
            candidate = "".join(s[0] for s in group)
            key = candidate.casefold()
            if not 4 <= len(key) <= 30 or key not in a.word_forms or min(len(s[0]) for s in group) > 4:
                continue
            if "-" in part:
                if width != 2 or part.casefold() in a.word_forms:
                    continue
                if not any(l.text.rstrip().endswith(group[0][0] + "-") for l in a.lines(p)[:40]):
                    continue
            if counts is None:
                counts = Counter(_WORD.findall(a.full.casefold()))
            least = min(counts[s[0].casefold()] for s in group)
            if least > 3 or counts[key] < max(3, 3 * least):
                continue
            if a.full.casefold().count(part.casefold()) > 1:
                continue
            # Preserve separate function words (e.g. 'por que' vs 'porque').
            if width == 2 and group[0][0].casefold() in {
                "por",
                "em",
                "a",
                "de",
                "do",
                "da",
                "no",
                "na",
                "ao",
                "se",
                "para",
                "que",
                "me",
                "com",
            }:
                continue
            used.update(range(i, i + width))
            yield left, right, candidate


def _marked_words(a, p, title):
    """The OCR heading proposes accent positions. Rest-of-article text verifies the spelling."""
    key = fold(title)
    if len(key) < 12:
        return
    heading = next(
        (r for r in a.ocr_lines(p) if r.y < a.pages[p - 1]["h"] * 0.68 and fold(r.text).startswith(key)), None
    )
    if not heading:
        return
    words = list(_WORD.finditer(title))
    possible = {fold(w[0]) for w in words if len(w[0]) >= 4 and w[0].isascii() and w[0].isalpha()}
    accents = {fold(w) for w in _WORD.findall(heading.text) if not w.isascii() and fold(w) in possible}
    if not accents:
        return
    # In a long, unaccented display font, several words can be unique to the
    # heading. Only consider a complete aligned heading with matching tokens.
    display = {}
    if len(accents) >= 5 and all(w[0].isascii() for w in words):
        for _, line, formatted, _ in members(a, p):
            if not formatted or abs(line.y - heading.y) > 15 or re.search(r"[ëËàÀ]", line.text):
                continue
            if fold(line.text).rstrip("123") != key:
                continue
            original = _WORD.findall(line.text)
            if [fold(w) for w in original] == [fold(w[0]) for w in words]:
                display = {fold(w): w.lower() for w in original if not w.isascii()}
                break
    counts = defaultdict(Counter)
    for page in range(p, min(a.count, getattr(a, "article_end", None) or a.count) + 1):
        for line in a.ocr_lines(page):
            if line == heading:
                continue
            for spelling in _WORD.findall(line.text.lower()):
                if (base := fold(spelling)) in accents:
                    counts[base][spelling] += 1
    verified = sum(1 for word, value in display.items() if counts[word][value] >= 2)
    for token in words:
        old = token[0]
        if not old.isascii() or old.lower() not in accents:
            continue
        ranked = counts[old.lower()].most_common(2)
        if verified >= 3 and old.lower() in display and not any(k != display[old.lower()] for k, _ in ranked):
            best = display[old.lower()]
        elif ranked and ranked[0][1] >= 2 and (len(ranked) == 1 or ranked[0][1] >= 3 * ranked[1][1]):
            best = ranked[0][0]
        else:
            continue
        if best.isascii():
            continue
        if old.isupper():
            best = best.upper()
        elif old.istitle():
            best = best.capitalize()
        elif not old.islower():
            continue
        yield token.start(), token.end(), best


def _replace(text, edits):
    for start, stop, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[stop:]
    return text


def restored(a, p, title):
    text = unicodedata.normalize("NFC", _FLOATING.sub(_accent, title))
    text = _replace(text, _joins(a, p, text))
    text = _replace(text, _marked_words(a, p, text))
    if (
        re.match(r"^[ao] [A-ZÀ-Ý]{4}", text)
        and text[1:].isupper()
        and any(
            l.text.startswith(text[0].upper() + " ") and fold(text) == fold(l.text) for l in a.ocr_lines(p)
        )
    ):
        text = text[0].upper() + text[1:]
    return text if fold(text) == fold(title) else title
