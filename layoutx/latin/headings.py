"""Validate title endings against the article's physical lines and caption size."""

from __future__ import annotations

import itertools
import re
from difflib import SequenceMatcher
from statistics import median

from .affiliations import _head, fold
from .readings import members


def _spaced(words, text, size):
    """Reassemble letter-spaced lines only when both gap sizes are visible."""
    letters = "".join(text.split())
    if "".join(t[4] for t in words) != letters or len(words) < 7:
        return None
    gaps = [b[0] - a[2] for a, b in itertools.pairwise(words)]
    typical = median(gaps)
    if typical <= 0 or max(gaps) < max(0.8 * size, 2.8 * typical):
        return None
    threshold = max(0.79 * size, 2.3 * typical)
    return words[0][4] + "".join(
        (" " if gap > threshold else "") + w[4] for gap, w in zip(gaps, words[1:], strict=True)
    )


def _spacing(a, p, title):
    import fitz

    source = getattr(a, "source_pdf", None)
    if not source:
        return
    lines = [
        l
        for l in a.lines(p)[:16]
        if re.search(r"(?:\b[A-ZÀ-Ý]\s){6}", l.text) and fold(l.text) in fold(title)
    ]
    if not lines or fold(" ".join(l.text for l in lines)) != fold(title):
        return
    try:
        with fitz.open(source) as doc:
            words = doc[p - 1].get_text("words")
    except (OSError, RuntimeError, ValueError):
        return
    values = []
    for l in lines:
        matched = [q for q in words if abs(q[1] - l.y) < 1.5 and l.x - 1 <= q[0] <= l.end + 1]
        value = _spaced(sorted(matched), l.text, l.size)
        if not value:
            return
        values.append(value)
    return " ".join(values), lines


def _overprint(a, text, lines):
    """A decorative printed shadow can split words several times on a single line."""
    if len({round(r.y) for r in lines[:9]}) > 6:
        return text
    # An interior split requires independent evidence of the full spelling.
    parts = text.split()
    fixed = []
    j = 0
    while j < len(parts):
        if j + 1 < len(parts):
            x, y = parts[j : j + 2]
            together = x + y
            if (
                min(len(x), len(y)) <= 6
                and len(together) >= 7
                and re.fullmatch("[A-Za-zÀ-ÿ]+", x)
                and re.fullmatch("[a-zà-ÿ]+[),.]?", y)
                and together.rstrip("),.").casefold() in a.word_forms
                and not re.fullmatch(r"(?i)de|da|das|do|dos|com|por|em|no|na|ao|e|a|o", x)
            ):
                fixed.append(together)
                j += 2
                continue
        fixed.append(parts[j])
        j += 1
    return " ".join(fixed)


def _printed_extension(a, meta, title, p):
    """Recover a cut-off title only when the printed band and OCR agree on its end."""
    prefix = fold(title)
    if len(prefix) < 22:
        return
    rows = a.lines(p)[:18]
    for start, row in enumerate(rows[:9]):
        if row.size < 10 or not prefix.startswith(fold(row.text)[:16]) or len(fold(row.text)) < 9:
            continue
        for stop in range(start + 1, min(len(rows), start + 9)):
            group = rows[start:stop]
            last = group[-1]
            if last.size < row.size * 0.74 or last.size > row.size * 1.12 or last.superscripts:
                break
            if len(group) > 1 and last.y - group[-2].y > row.size * 2.25:
                break
            printed = " ".join(r.text for r in group)
            key = fold(printed)
            if len(key) <= len(prefix):
                continue
            if not key.startswith(prefix) or len(key) > min(270, len(prefix) * 2):
                break
            rest = printed[len(title.rstrip()) :]
            version = bool(re.match(r"(?i)^version\s+\d", rows[stop].text))
            if not (
                title.endswith(":")
                or rest.lstrip().startswith(":")
                or (len(group) > 1 and last.block == row.block and abs(last.y - group[-2].y) <= 1)
                or (a.language == "fr" and last.size < row.size * 0.92 and (last.size >= 14 or version))
            ):
                continue
            if rows[stop].size > last.size - (0.3 if version else 1.4):
                continue
            if re.search(
                r"(?i)^\s*(?:par|by|abstract|résumé|resumo|université|doi|version)\b|@|https?:", rest
            ):
                continue
            if any(
                len(name := fold(author.get("name", ""))) > 3 and name in key[len(prefix) :]
                for author in meta.get("authors", [])
            ):
                continue
            matches = {
                c for c, box, _, _ in members(a, p) if abs(box.y - row.y) < row.size and fold(box.text) == key
            }
            if len(matches) >= 2:
                if printed.isupper() and not title.isupper() and fold(printed[: len(title)]) == prefix:
                    printed = title + rest
                return printed, group


def _portuguese(a, title, p):
    if re.search(r"(?:\b[A-ZÀ-Ý]\s){6}", title):
        return _spacing(a, p, title)
    lines = a.lines(p)[:42]
    proof = a.title_rows
    if not proof:
        return None
    if re.search(r"\\(?:mathrm|text)\s*\{", title):
        # Preserve a mass number; strip a separate raised, parenthesized author note.
        plain = re.sub(r"\\(?:mathrm|text)|[{}^ $]", "", title)
        for j, line in enumerate(lines):
            if not line.superscripts or not fold(plain).startswith(fold(line.text)):
                continue
            for k in range(j + 1, min(j + 6, len(lines)) + 1):
                group = lines[j:k]
                text = " ".join(q.text for q in group)
                if fold(text) == fold(plain):
                    if group[-1].superscripts and group[-1].baseline_text:
                        text = " ".join([*(r.text for r in group[:-1]), group[-1].baseline_text])
                    return text, group
    tail = re.search(r"(?:\s*\([1-3]\)|\s*1(?:[ ,]*[23])?,?)$", title)
    if tail:
        base = title[: tail.start()]
        for row in lines:
            if not row.superscripts or not row.baseline_text or len(row.baseline_text) < 6:
                continue
            if fold(base).endswith(fold(row.baseline_text)) and re.fullmatch(
                r"[\s,()1-3]+", row.superscripts
            ):
                return base, proof
    if title.endswith(",") or re.search(r"\s[A-HJ-Z]$", title):
        for i, row in enumerate(lines):
            if not fold(title).endswith(fold(row.text)) or len(row.text) < 9:
                continue
            for other in lines[i + 1 : i + 5]:
                if other.block != row.block or abs(other.size - row.size) > 1.2:
                    continue
                if title.endswith(",") and 0 < other.y - row.y < 1.8 * row.size and not other.superscripts:
                    return title + " " + other.text, [*proof, other]
                if (
                    abs(row.y - other.y) < 1.5
                    and other.text.startswith(row.text)
                    and re.fullmatch(r"[a-zà-ÿ]{2,11}", other.text[len(row.text) :])
                ):
                    return title + other.text[len(row.text) :], [*proof, other]
    better = _overprint(a, title, lines)
    if better != title:
        return better, proof
    return None


def _french(a, title, p):
    lines = [l for l in a.lines(p)[:25] if len(l.text) >= 2]
    if match := re.match(r"^(?:L[ea]|Les|Une?)(?=\d+(?:e|ème)\b)", title, re.IGNORECASE):
        # Only restore a missing word boundary. Keep the mixed-case catalog title.
        spaced = title[: match.end()] + " " + title[match.end() :]
        for line in lines:
            if line.size < 10 or not spaced.casefold().startswith(line.text.casefold()):
                continue
            if any(r.text.casefold() == spaced.casefold() for r in a.ocr_lines(p)[:5]):
                return spaced, [r for r in lines if r.block == line.block and fold(r.text) in fold(spaced)]
    if title.endswith(":"):
        for line in lines:
            if (
                line.size >= 11
                and " : " in line.text
                and fold(line.text) == fold(title)
                and any(line.text == r.text for r in a.ocr_lines(p)[:8])
            ):
                return line.text, [line]
    if re.search(r"(?i)\bvol\.\s*\d+.*\bpp\.?\s*\d+\s*[-–]\s*\d+", title):
        # A deposit may abbreviate part of the title, then append journal and pages.
        # Require both a shared opening and the complete printed subtitle.
        for j in range(1, min(9, len(lines))):
            group = lines[:j]
            size = min(r.size for r in group)
            if size < max(12, lines[j].size + 2):
                continue
            printed = " ".join(r.text for r in group)
            _, _, tail = printed.partition(":")
            if (
                len(fold(tail)) >= 22
                and fold(tail) in fold(title)
                and fold(printed)[:17] == fold(title)[:17]
                and len(printed) < len(title) * 0.9
                and any(fold(r.text) == fold(printed) for r in a.ocr_lines(p)[:6])
            ):
                return printed, group
    if re.search(r" [A-Z]$", title):
        # A subscript can be absent from the cover or encoded as a letter.
        # Require it in both the recognized heading and a separate body line.
        ocr = a.ocr_lines(p)
        for row in ocr[:8]:
            match = re.fullmatch(r"(.{18,180}\s[A-Z])\s*\$?\s*[_^]\s*\{\s*(\d)\s*}\s*\$?", row.text)
            if not match or SequenceMatcher(None, fold(title), fold(match[1])).ratio() < 0.95:
                continue
            text = match[1] + match[2]
            if any(fold(text) in fold(r.text) for r in ocr if r != row):
                return text, [row]
    if title.endswith(" -"):
        # The HAL template sometimes leaves a separator before the author's name.
        for i in range(min(4, len(lines))):
            for j in range(i + 1, min(i + 12, len(lines)) + 1):
                if fold(" ".join(q.text for q in lines[i:j])) == fold(title):
                    return title[:-2], lines[i:j]
    if re.search(r"(?i)(?:\b(?:19|20)\d\d,\s*(?:n°|,|\d,|$)|\bn°\s*\d+.*\bp+p?\.\s*\d)", title):
        # A bibliographical description can be much longer than the printed title.
        # Require a distinct title band separated from the byline or the abstract.
        for j in range(1, min(9, len(lines))):
            group = lines[:j]
            if min(r.size for r in group) < 9.8 or min(r.size for r in group) - lines[j].size < 1.4:
                continue
            printed = " ".join(row.text for row in group)
            if len(printed) < 24:
                continue
            if printed.endswith("1") and fold(printed[:-1]) in fold(title):
                printed = printed[:-1]
            if fold(printed) in fold(title) and len(printed) < len(title) * 0.88:
                return printed, group
            if printed.endswith("?") and "?" in title:
                candidate = title.split("?", 1)[0] + "?"
                if SequenceMatcher(None, fold(candidate), fold(printed)).ratio() > 0.96:
                    return candidate, group
    for j, row in enumerate(lines[:-1]):
        if fold(title) != fold(row.text) or not re.match(r"^[IVX]{1,5}\.\s+[A-ZÀ-Ý]", lines[j + 1].text):
            continue
        # A numbered installment subtitle must be in the same band and confirmed
        # by a title block in the independently recognized page.
        for line in a.ocr_lines(p):
            if not fold(line.text).startswith(fold(title)) or len(line.text) > 310:
                continue
            for k in range(j + 2, min(j + 5, len(lines)) + 1):
                group = lines[j:k]
                text = " ".join(r.text for r in group)
                if fold(text) == fold(line.text):
                    return text, group
    return None


def apply(a, meta):
    title = (meta.get("title") or {}).get("value")
    if not title or "title" in a.flags:
        return
    p = _head(a)
    if p > a.count:
        return
    corrected = (_portuguese if a.language == "pt" else _french)(a, title, p)
    if not corrected:
        corrected = _printed_extension(a, meta, title, p)
    if corrected:
        text, proof = corrected
        a.set(meta, "title", text, proof, a.language + "_verified_title_lines")
    if a.language == "pt" and a.title_rows:
        from .spelling import restored

        text, proof = corrected or (title, a.title_rows)
        final = restored(a, p, text)
        if final != text:
            a.set(meta, "title", final, proof, "pt_verified_title_spelling")
            a.evidence["title"]["before"] = text
