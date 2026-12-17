"""Build complete article headings on visible printed baselines, independently by language.

The prior value is a conflict check, never a source of missing words. The
boundaries are established before looking at the previous field contents.
"""

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import re
import unicodedata

if __package__:
    from .printed_geometry import clean, key, ocr_sources, read_printed, unite
else:
    from printed_geometry import clean, key, ocr_sources, read_printed, unite


VERSION = "printed_title_bands_v1"
RULES = (
    "title_join_rows",
    "title_join_subtitle",
    "title_restore_main",
    "title_deduplicate_subtitle",
    "title_stop_byline",
    "title_opening_block",
    "title_closing_block",
    "title_after_cover",
    "title_raised_note",
    "title_printed_symbols",
    "title_native_spelling",
    "title_review_credit",
)
_KO = re.compile("[가-힣]")
_WORD = re.compile(r"[a-zA-ZÀ-ž]{2,}")
_SUB = re.compile(r"^[:：\-‐–—－−]")
_BIB = re.compile(r"(?i)https?[:/]|www\.|@|\b(?:p?issn|eissn|doi|vol\.|pp\.)\s*[:.0-9]|제\s*\d+\s*권")
_LABEL = re.compile(r"(?i)^[\W_]*(?:abstract|summary|fazit|zusammenfassung|논문요약|국문초록|요약|초록|차례|목차|한글요약)[\W_]*$")
_EXCLUDE = re.compile(
    r"(?i)\b(?:key[\s-]*words?|received|corresponding author|abstract|curriculum vitae|copyright|"
    r"introduction|references|appendix|funding|acknowledg[e]?ments?)\b\s*[:：]|"
    r"^(?:\d{1,2}[.)]\s|[ⅠⅡⅢⅣIVX]+\s*[.)]\s*|figure\s+\d|table\s+\d|"
    r"correspondence\b|full\s+text\b|this (?:paper|study|article|research) (?:is|was|has|aims|examines)\b)|"
    r"주제어|핵심어|국문초록|논문요약|교신저자|접수일|논문투고"
)
_ORG = re.compile(
    r"(?i)\b(?:university|universit[äy]t|college|institute|faculty|department|school of|"
    r"professor|lecturer|graduate student|laboratory|researcher|ph\.?\s*d\.?|hospital)\b|"
    r"대학교|대학원|대학\s*교수|연구원|연구소|조교수|부교수|박사과정"
)
_NAME = re.compile(r"^[A-ZÀ-Þ][A-Za-zÀ-ž'.’\-]+,?(?:\s+[A-ZÀ-Þ][A-Za-zÀ-ž'.’\-]+){1,4}(?:\s*[,*(†‡\d]|$)")
_MARK = re.compile(r"[＊*※†‡]+|[0-9０-９]{1,2}[)）]?")
_CONTROL = re.compile(r"[\ue000-\uf8ff\ufffd\U000F0000-\U0010ffff]|[\x00-\x08\x0b-\x1f]")
_JOURNAL = re.compile(r"(?i)\b(?:journal|proceedings|transactions)\s+of\b|학회지|논문지|학술지")
_LEGACY_NOISE = re.compile(r"(?i)\$|\^\s*\{|\\(?:mu|mathrm|text|cdot)\b|</?(?:sup|sub)>")
_TAIL = re.compile(r"(?i)(?:\b(?:abstract|summary|fazit|zusammenfassung|key\s*words?)\b|[pe]?issn|vol\.\s*\d)")
_COVER = re.compile(r"(?i)\bcontents\b|목\s*차|(?:□[^\n]+\n?){2}|(?:서\s*평|특별\s*기고)\s*(?:\n|$)")
_REVIEWED = {"odps_manual", "publisher_registry", "web_record"}


def _lang(text):
    if len(_KO.findall(text)) >= 2:
        return "ko"
    return "latin" if _WORD.search(text) else ""


def _label(text):
    return _LABEL.fullmatch(re.sub(r"\s+", "", text)) is not None


def _note_only(s):
    return bool(re.fullmatch(r"(?:\s*[＊*†‡]|\s*[0-9０-９]{1,3}[)）])+\s*", s))


def _name(text):
    text = re.sub(r"^\s*\d{1,3}\)\s*", "", text)
    return bool(
        re.match(r"^(?:[가-힣]\s*){2,5}(?:\d|[*†‡·∙․ㆍ⋅･,（(]|$)", text)
        or _NAME.match(text)
        or re.search(r"[a-zA-Z가-힣][\d*†‡]+\)?\s*[,⋅·∙ㆍ･]|[A-Za-z가-힣]\s*\d{1,2}\)\s*$", text)
    )


def _row_text(row):
    """A raised footnote is distinguished from a power, unit or algorithm symbol."""
    parts, removed = [], []
    for j, span in enumerate(row.spans):
        symbol = span.text.strip()
        rest = "".join(s.text for s in row.spans[j + 1:]).strip()
        prefix = "".join(parts).rstrip()
        raised = row.baseline - span.baseline > .08 * row.size and span.size < .89 * row.size
        marker = unicodedata.normalize("NFKC", symbol)
        if raised and _MARK.fullmatch(symbol) and (
            marker.endswith(")") and prefix.count("(") == prefix.count(")")
            or marker in ("*", "**", "†", "‡", "※") and not prefix.endswith(("A", "a")) and rest in ("", ":", "：")
            or marker == "1" and not rest and prefix and (prefix[-1].isalpha() or prefix[-1] == "?") and not _KO.search(prefix)
            or marker == "1" and re.match(r"^[을를이가]\s", rest)
        ):
            removed.append({"text": symbol, "size": round(span.size, 2), "rise": round(row.baseline - span.baseline, 2),
                            "box": list(span.box)})
            continue
        if (symbol.isdecimal() and span.size < .84 * row.size
                and span.baseline - row.baseline > .055 * row.size and prefix[-1:].isalpha()):
            parts.append(symbol.translate(str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")))
        else:
            parts.append(span.text)
    text = clean("".join(parts))
    if not text.endswith(("A*", "a*")):
        text = re.sub(r"(?:\s*[,，]?\s*[*＊†‡※])+\s*$", "", text).strip()
    return text, removed


def _aligned(left, right, width):
    return min(abs(left.center - right.center), abs(left.box[0] - right.box[0]),
               abs(left.box[2] - right.box[2])) <= .065 * width


def _continues(rows, following, width):
    prev = rows[-1]
    gap = following.baseline - prev.baseline
    if not (.64 * min(prev.size, following.size) < gap <= 2.65 * prev.size):
        return False
    if not _aligned(prev, following, width):
        return False
    before = _row_text(prev)[0]
    text = _row_text(following)[0]
    if not text or _label(text) or _BIB.search(text) or _EXCLUDE.search(text):
        return False
    if _name(following.text) and (following.size < .92 * prev.size or gap > 1.86 * prev.size) and (
        re.search(r"[*†‡]|\d{1,2}\)", following.text) or _ORG.search(following.text)
    ) and not _SUB.match(text) and not before.endswith((":", "：")) and not re.search(r"중심으로|대상으로", text):
        return False
    a, b = _lang(" ".join(x.text for x in rows)), _lang(text)
    if a and b and a != b and not (
        (a == "ko" and re.search(r"[가-힣]", text)) or before.count("(") > before.count(")")
    ):
        return False
    ratio = following.size / prev.size
    if not .56 <= ratio <= 1.09:
        return False
    if _SUB.match(text) or before.endswith((":", "：")):
        return True
    if .925 <= ratio <= 1.08 and gap <= 1.94 * prev.size and (
        prev.font == following.font or gap <= 1.67 * prev.size
    ):
        return True
    if .74 <= ratio <= .93 and gap <= 1.88 * prev.size:
        if a == "ko" and (re.match(r"^[<(〈（『]", text) or re.search(r"중심으로|대상으로|관련하여|사례로", text)):
            return True
        if a == "ko" and prev.font == following.font and len(key(text)) >= 13:
            return True
    return False


def _can_start(row, width, height, closing):
    t = row.text
    if not (.065 <= row.baseline / height <= (.43 if closing else .66)):
        return False
    if row.size < max(10.4, .013 * height) or row.box[2] - row.box[0] < .083 * width:
        return False
    if _BIB.search(t) or _EXCLUDE.search(t) or _label(t) or _JOURNAL.search(t):
        return False
    if _SUB.match(t) or _note_only(t) or len(key(t)) < 4 or _lang(t) == "":
        return False
    if re.fullmatch(r"(?i)(?:original|review|research|special)\s+(?:article|paper)|case report|brief communication", t):
        return False
    if _name(t) and (_ORG.search(t) or re.search(r"\d{1,2}\)\s*[,·∙ㆍ･]|[*†‡]$", t) and len(key(t)) < 13):
        return False
    return True


@dataclass(frozen=True)
class Band:
    page: int
    rows: tuple
    before: tuple
    after: tuple
    width: float
    height: float
    closing: bool

    @property
    def box(self):
        return unite(r.box for r in self.rows)


def groups(lines, page, width, height, closing=False):
    # Skip isolated footnote numbers even when text order puts them between rows.
    active = [r for r in lines if key(r.text) and not _note_only(r.text)
              and not (r.size < 8 and len(key(r.text)) <= 3)]
    for j, start in enumerate(active):
        if not _can_start(start, width, height, closing):
            continue
        if j and _can_start(active[j-1], width, height, closing) and _continues([active[j-1]], start, width):
            continue
        band = [start]
        k = j + 1
        while k < len(active):
            nxt = active[k]
            if (abs(nxt.baseline - band[-1].baseline) <= .58 * band[-1].size
                    and nxt.size < .8 * band[-1].size and nxt.box[2] < band[-1].box[0]):
                k += 1
                continue
            if not _continues(band, nxt, width):
                break
            band.append(nxt)
            k += 1
        if band[-1].baseline - start.baseline > .27 * height:
            continue
        yield Band(page, tuple(band), tuple(active[max(j - 5, 0):j]), tuple(active[k:k + 9]),
                   width, height, closing)


def _plain(text):
    # These substitutions are only for locating independent witnesses.
    s = re.sub(r"(?i)</?(?:sup|sub|b|i|em|strong)>|\\(?:mathrm|mathit|text)\b", "", text)
    return clean(s.replace("\\mu", "μ").replace("\\cdot", "·").replace("$", ""))


def _breaks(text, example):
    """Recover word spacing only when the complete sequence of letters agrees."""
    if not _KO.search(text) or len(key(text)) < 5 or key(text) != key(example):
        return text
    if " " in text.strip() and not re.search(r"[가-힣]{9}", text):
        return text
    breaks = set()
    pos = 0
    for ch in example:
        if ch.isspace():
            breaks.add(pos)
        pos += len(key(ch))
    pos = 0
    result = []
    for ch in text:
        if pos in breaks and result and result[-1].isalnum() and ch.isalnum():
            result.append(" ")
        result.append(ch)
        pos += len(key(ch))
    return "".join(result)


def _paragraphs_by_key(page):
    lookup = {}
    for s in page.splitlines():
        k = key(s)
        if not k:
            continue
        lookup.setdefault(k, clean(s))
    return lookup


def _printed(band, page, readings):
    # PyMuPDF retains the baseline and font. PDFium often keeps spacing
    # better for Hangul glyphs drawn separately, but may reorder whole blocks.
    line_map = _paragraphs_by_key(page)
    parts, notes = [], []
    for row in band.rows:
        part, marks = _row_text(row)
        notes.extend(marks)
        if key(part) in line_map:
            part = _breaks(part, line_map[key(part)])
        elif key(row.text) in line_map and marks:
            example = line_map[key(row.text)]
            for mark in marks:
                if example.endswith(mark["text"]):
                    example = example[:-len(mark["text"])]
            part = _breaks(part, example)
        if re.search(r"[\ue000-\uf8ff]", part):
            # Paired private glyphs in a printed work title need an actual
            # reading of the delimiters. A single unknown glyph is not guessed.
            sides = re.findall(r"[\ue000-\uf8ff]", part)
            if len(sides) == 2:
                pairs = [("『", "』"), ("《", "》"), ("「", "」")]
                work = key(re.split(r"[\ue000-\uf8ff]", part)[1])
                extent = sum(len(key(v.text)) for v in band.rows)
                options = {(a, b) for a, b in pairs for records in readings.values()
                           for _, text in records if work and len(key(text)) <= extent + 12 and any(
                               key(v) == work for v in re.findall(a + "([^" + b + "]+)" + b, text)
                           )}
                if len(options) == 1:
                    a, b = next(iter(options))
                    part = part.replace(sides[0], a, 1).replace(sides[1], b, 1)
        if re.search(r"𝜇𝜇", part):
            # Some embedded math fonts repeat a single printed glyph in the
            # Unicode mapping. Require two OCR witnesses to the single symbol.
            count = sum(any(len(re.findall(r"\\mu\b|[μµ]", s)) == 1
                            and key(part.replace("𝜇𝜇", "μ")) in key(_plain(s))
                            for _, s in group) for group in readings.values())
            if count >= 2:
                part = part.replace("𝜇𝜇", "μ")
        if not part or _CONTROL.search(part):
            return None
        parts.append(part)
    text = parts[0]
    for nxt in parts[1:]:
        gap = "" if text.endswith(("-", "‐")) and re.match(r"[a-z]", nxt) else " "
        text += gap + nxt
    return clean(text), parts, notes


def _support(parts, rows, page, readings):
    native = key(page)
    streams = {ch: "".join(key(_plain(s)) for _, s in group) for ch, group in readings.items()}
    fragments = []
    for part, row in zip(parts, rows):
        needle = key(part)
        original = key(row.text)
        if not needle:
            return []
        n = min(10, max(3, (len(needle) + 1) // 3))
        full = sorted(ch for ch, value in streams.items() if needle in value or original in value)
        anchors = sorted(ch for ch, value in streams.items() if ch not in full
                         and (needle[:n] in value or needle[-n:] in value))
        direct = needle in native or original in native
        if not direct and len(full) < 2:
            return []
        if not full and not anchors:
            return []
        fragments.append(dict(pdfium=direct, channels=full, partial=anchors))
    return fragments


def _usable(band, text):
    if not band.after or len(key(text)) < 6 or _CONTROL.search(text):
        return False
    if _BIB.search(text) or _JOURNAL.search(text) or _EXCLUDE.search(text):
        return False
    if re.search(r"^[#\-–—:]|[:：,∙·]$|\b(?:of|and|for|the|in|by|on|a|an|with|to|at)$", text, re.I):
        return False
    if any(text.count(start) != text.count(end) for start, end in ("()", "[]", "（）", "『』", "「」", "《》")):
        return False
    if _lang(text) == "latin" and len(_WORD.findall(text)) < 3:
        return False
    if _lang(text) == "ko" and len(_KO.findall(text)) < 3:
        return False
    if re.search(r"\d+\)\s*[,⋅·]|(?:교수|연구원|대학교|university|institute|college)\s*$", text, re.I):
        return False
    if band.rows[0].baseline / band.height < .103 and len(band.rows) == 1 and not band.closing:
        return False
    return True


def _boundary(band, text, names):
    after = band.after
    next_line = after[0]
    gap = next_line.baseline - band.rows[-1].baseline
    if gap < .54 * next_line.size or gap > .182 * band.height:
        return ""
    first, later = next_line.text, [r.text for r in after[1:]]
    if _SUB.match(first) and len(key(first)) >= 5:
        return ""
    if next_line.size > band.rows[0].size * 1.09:
        return ""
    if _lang(text) == "ko" and _lang(first) == "latin" and not _name(first) and (
        len(_WORD.findall(first)) >= 4 and not _ORG.search(first)
    ) and next_line.size >= .75 * band.rows[0].size:
        return "parallel_heading"
    if _label(first):
        return ""
    literal = key(re.sub(r"^\d+\)", "", first))
    known = any(len(v) >= 2 and literal.startswith(v) for v in names)
    marked = _name(first) or re.search(r"[)a-zA-Z가-힣][*†‡]+\s*$|[가-힣]\s*\d{1,2}\)|[a-zA-Z][·∙][A-Z]", first)
    if known or marked:
        if (next_line.size >= .96 * band.rows[-1].size and gap <= 1.8 * band.rows[-1].size
                and not (known or re.search(r"[*†‡]|\d+\)", first))):
            return ""
        return "author_anchor" if known else "byline"
    if next_line.size < .86 * band.rows[0].size and (
        _ORG.search(first) or any(_ORG.search(v) or _label(v) for v in later[:4])
        or len(literal) < 6 and (re.search(r"\d|[*†‡]", first) or _KO.search(first))
    ):
        return "smaller_roster"
    if _lang(text) == "ko" and len(literal) >= 25 and next_line.size < .78 * band.rows[0].size:
        return "body"
    return ""


def _opening_pages(pages, count, read):
    yield 1
    front = pages.get(1, "")
    if len(key(front)) >= 170 and not _COVER.search(front):
        return
    # Blank versos, a contents leaf and section divider may precede the
    # article. Never scan the body for a replacement first-page heading.
    cue = bool(_COVER.search(front) or re.search(r"□.*【", front))
    for n in range(2, min(count, 8) + 1):
        s = pages[n] if n in pages else read(n)
        if re.search(r"(?i)\bcontents\b|(?:□.*【)", s):
            cue = True
            continue
        if len(key(s)) < 32:
            continue
        if cue or n <= 3:
            yield n
        return


def _candidates(document, pages, units, read, names, count):
    opening = set(_opening_pages(pages, count, read))
    numbers = set(opening)
    numbers.update(p for p in pages if p > 2 and p >= count - 2 and _TAIL.search(pages[p]))
    for number in sorted(numbers):
        if not 1 <= number <= len(document):
            continue
        page = document[number - 1]
        raw = pages[number] if number in pages else read(number)
        lines = read_printed(page)
        readings = None
        for band in groups(lines, number, page.rect.width, page.rect.height, number not in opening):
            if readings is None:
                readings = ocr_sources(units(number))
            candidate = _printed(band, raw, readings)
            if not candidate:
                continue
            text, parts, notes = candidate
            if not _usable(band, text):
                continue
            boundary = _boundary(band, text, names)
            if not boundary:
                continue
            support = _support(parts, band.rows, raw, readings)
            if not support:
                continue
            yield band, text, parts, notes, boundary, support



def _letters(text):
    # The Hangul punctuation ㆍ is alphabetic under NFKC. It separates words.
    return key(_plain(text).replace("ㆍ", "").replace("ᆞ", "").replace("ʼ", ""))


def _glyphs(old, new):
    """Exact context on both sides of an isolated transcription error.

    This is a conflict test on the physical heading. The spelling of the
    proposed correction is always read from that heading.
    """
    if min(len(old), len(new)) < 11 or old == new:
        return ""
    if len(old) == len(new):
        wrong = [(c, x) for c, x in zip(old, new) if c != x]
        if len(wrong) == 1:
            return "single_glyph"
        if len(wrong) == 2 and (wrong[0] == wrong[1][::-1] or all(
            _KO.search(c) or "\u3400" <= c <= "\u9fff" for pair in wrong for c in pair
        )):
            return "two_glyphs"
    head = 0
    for x, y in zip(old, new):
        if x != y:
            break
        head += 1
    tail = 0
    while tail < min(len(old), len(new)) - head and old[-tail-1] == new[-tail-1]:
        tail += 1
    missing = new[head:len(new) - tail]
    noise = old[head:len(old) - tail]
    if tail and head and not noise and re.fullmatch("[a-z가-힣]{1,2}", missing):
        return "dropped_letter"
    if (head and tail >= 5 and len(missing) == 1 and _KO.fullmatch(missing)
            and re.fullmatch("[a-z]{2,6}", noise) and _KO.search(old[:head])):
        return "latin_fragment"
    return ""


def _native_glyphs(old, text, kind):
    # Keep punctuation, spacing and scientific subscripts already correctly
    # represented when only one or two base glyphs were mistranscribed.
    if kind in {"dropped_letter", "latin_fragment"} and not _LEGACY_NOISE.search(old):
        bad = r"\ufffd" if kind == "dropped_letter" else r"(?<=[가-힣])[a-zA-Z]{2,6}(?=[가-힣])"
        for found in re.finditer(bad, old):
            left = len(_letters(old[:found.start()]))
            values = [ch for ch in text if _letters(ch)]
            if left >= len(values) or not _KO.match(values[left]):
                continue
            rebuilt = old[:found.start()] + values[left] + old[found.end():]
            if _letters(rebuilt) == _letters(text) and not _CONTROL.search(rebuilt):
                return rebuilt
    if kind not in {"single_glyph", "two_glyphs"} or _LEGACY_NOISE.search(old):
        return text
    original = [i for i, c in enumerate(old) if _letters(c)]
    printed = [c for c in text if _letters(c)]
    if len(original) != len(printed):
        return text
    result = list(old)
    for i, char in zip(original, printed):
        if _letters(old[i]) != _letters(char):
            result[i] = char
    result = "".join(result)
    return result if _letters(result) == _letters(text) and not _CONTROL.search(result) else text


def _following(band, tail):
    """Does the material beyond a verified heading belong below its boundary?"""
    if len(tail) < 2:
        return False
    adjacent = [_letters(v.text) for v in band.after[:8]]
    after = "".join(adjacent)
    # Superscripts and leading affiliation numbers differ between channels.
    for s in adjacent + [after]:
        core = re.sub(r"^\d{1,2}", "", s)
        suffix = re.sub(r"^\d{1,2}", "", tail)
        width = min(9, len(core), len(suffix))
        if width >= 2 and (core[:width] == suffix[:width] or core[:width] in suffix and width >= 5):
            return True
    return False


def _byline_error(band, old):
    if _BIB.search(old) or _EXCLUDE.search(old) or _JOURNAL.search(old):
        return True
    if re.search(r"(?i)^(?:source\s*[:：]|\d+\)\s*(?:this|the)\s)|\b(?:19|20)\d{2}\)\.?$", old):
        return True
    if _ORG.search(old) or re.search(r"(?i)\b(?:this (?:paper|study|research)|the present study|was supported by)\b", old):
        return True
    if old.count(",") >= 3 or re.search(r"(?i)^(?:given this|based on these|in this study),", old):
        return True
    k = _letters(old)
    next_row = re.sub(r"^\d{1,2}", "", _letters(band.after[0].text))
    return len(next_row) >= 5 and (next_row[:6] in k or k[:9] in next_row)


def _sub_index(parts):
    for j in range(1, len(parts)):
        if _SUB.search(parts[j]) or parts[j-1].endswith((":", "：")):
            return j
    return None


def _proposal(field, prior, item, items, pages):
    band, text, parts, notes, bound, support = item
    old = prior.get("value") or ""
    old_page = prior.get("page")
    source = (prior.get("confidence") or {}).get("source") or ""
    if not old or not old.strip() or source in _REVIEWED or source.startswith("source_boundaries_"):
        return
    x, y = _letters(old), _letters(text)
    if not x or not y:
        return
    lang = _lang(text)
    if field == "title_en" and lang != "latin" or field == "title" and band.closing:
        return
    if bound == "smaller_roster" and _name(text) and len(text.split()) <= 5:
        return
    if len(parts) > 1 and _ORG.search(parts[-1]) and any(_name(s) for s in parts):
        return
    if (field == "title" and not band.closing and band.page > 1 and (old_page or 1) < band.page
            and (bound in ("author_anchor", "byline") or band.before and _COVER.search(band.before[-1].text))
            and (len(key(pages.get(1, ""))) < 30 or _COVER.search(pages.get(1, ""))
                 or _JOURNAL.search(pages.get(1, "")) and len(key(pages[1])) < 200)):
        if (x != y and _letters(old) not in _letters(text)
                and (len(key(pages.get(1, ""))) < 30 or _letters(old) in _letters(pages.get(1, ""))
                     or _COVER.search(old))):
            return "title_after_cover", text, "article_after_cover"
    if field == "title" and _lang(old) != lang and not _BIB.search(old):
        # Only displace a duplicated foreign heading if the original-script
        # title comes first and both independent title + byline pairs exist.
        if (lang == "ko" and _lang(old) == "latin" and _KO.search(band.after[0].text)
                and bound in ("byline", "author_anchor")
                and all(v["pdfium"] and len(v["channels"]) >= 2 for v in support)
                and any(b.page == band.page and b.box[1] > band.box[3] and _letters(t) == x
                        and bb in ("byline", "author_anchor") for b, t, _, _, bb, _ in items)):
            return "title_opening_block", text, "two_ordered_byline_pairs"
        return
    raw = _letters(" ".join(r.text for r in band.rows))
    if (notes and x == raw and x != y or
            notes and x == y and "*" in old and "*" not in text and any(z["text"] == "*" for z in notes)):
        return "title_raised_note", text, "separate_raised_glyph"
    if x == y:
        if re.search(r"『\s*』|「\s*」", old) and re.search(r"『[^』]+』|「[^」]+」", text):
            return "title_printed_symbols", text, "displaced_work_delimiters"
        if _LEGACY_NOISE.search(old) and not _LEGACY_NOISE.search(text) and all(
            v["pdfium"] and v["channels"] for v in support
        ):
            return "title_printed_symbols", text, "typesetting_markup"
        return
    cut = _sub_index(parts)
    if cut:
        a, b = _letters("".join(parts[:cut])), _letters("".join(parts[cut:]))
        if x == y + b and len(b) >= 6:
            return "title_deduplicate_subtitle", text, "same_subtitle_twice"
        if (len(a) >= 6 and len(b) >= 3 and (
                x == a or _glyphs(x, a)
                or re.match(r"^[ⅠⅡⅢIVX]+[.．]", old) and x.endswith(a))):
            return "title_join_subtitle", text, "main_before_subtitle"
        if len(b) >= 7 and x.startswith(b) and (x == b or _following(band, x[len(b):])):
            return "title_restore_main", text, "subtitle_without_main"
    # In two-column layouts a marginal author or address can fall on
    # the baseline between two complete rows. Never cut off this continuation.
    if x.startswith(y):
        tail = x[len(y):]
        for adjacent in band.after[:5]:
            if adjacent.size < .67 * band.rows[-1].size:
                continue
            row = _letters(adjacent.text)
            if not row:
                continue
            if (_SUB.match(adjacent.text) or _continues(list(band.rows), adjacent, band.width)
                    or not (_name(adjacent.text) or _ORG.search(adjacent.text)) and
                    _aligned(band.rows[-1], adjacent, band.width)):
                n = min(len(row), len(tail), 9)
                if n >= 5 and row[:n] == tail[:n] and _lang(adjacent.text) == lang:
                    return
    if len(parts) >= 2 and len(x) >= 7:
        if (y.startswith(x) or y.endswith(x)) and len(y) - len(x) >= 2:
            return "title_join_rows", text, "missing_end" if y.startswith(x) else "missing_start"
        for j in range(1, len(parts)):
            a, b = _letters("".join(parts[:j])), _letters("".join(parts[j:]))
            bare = _letters(re.sub(r"\s*[1１¹]\)\s*$", "", old))
            if len(b) >= 8 and (bare == b or _glyphs(bare, b)):
                return "title_join_rows", text, "missing_start_with_marker_or_glyph"
            if (len(a) >= 11 and x.startswith(a) and not x.startswith(y) and _following(band, x[len(a):])
                    and not x[len(a):].startswith(b[:5]) and not _glyphs(x, y)):
                return "title_join_rows", text, "first_rows_then_author"
    if x.startswith(y) and (_following(band, x[len(y):]) or _ORG.search(old)
                            or _EXCLUDE.search(old) or len(x) > 3 * len(y)):
        return "title_stop_byline", text, "material_below_boundary"
    mismatch = _glyphs(x, y)
    if (mismatch and all(v["pdfium"] for v in support) and
            all(v["channels"] or len(v["partial"]) >= 2 for v in support)):
        return "title_native_spelling", _native_glyphs(old, text, mismatch), mismatch
    if band.closing and field != "title_en":
        return
    if bound not in ("byline", "author_anchor"):
        return
    if old_page and old_page != band.page and old_page == 1 and not _byline_error(band, old):
        return
    if field == "title" and len(x) > 160 and re.search(r"다\.\s", old):
        return "title_opening_block", text, "prose"
    if len(x) >= 7 and (x in y or y in x):
        return
    if any(_letters(v) == x and reason in ("author_anchor", "byline")
           for _, v, _, _, reason, _ in items):
        return
    if field == "title_en":
        if (_byline_error(band, old) or old_page and old_page not in (band.page, 1)
                and (band.closing or band.page == 1 and len(parts) >= 2)):
            return ("title_closing_block" if band.closing else "title_opening_block"), text, "non_heading"
    elif _BIB.search(old):
        return "title_opening_block", text, "imprint_or_prose"


def _elect(field, prior, items, pages):
    decisions = []
    for item in items:
        proposal = _proposal(field, prior, item, items, pages)
        if proposal:
            decisions.append((proposal, item))
    if not decisions:
        return None
    after_cover = [v for v in decisions if v[0][0] == "title_after_cover"]
    if after_cover:
        decisions = after_cover
    if len({_letters(proposal[1]) for proposal, _ in decisions}) > 1:
        return None  # conflicting complete headings
    return decisions[0]



def _review_credit(prior, units):
    """Scanned book review with a separately printed book-author credit."""
    old = prior.get("value") or ""
    if not re.search(r"』\s*[^『』]{2,40}\s*지음\s*$", old):
        return
    if not units or not any(key((u.get("main_text") or "")) == "서평" for u in units[:3]):
        return
    for j, u in enumerate(units[1:5], 1):
        if u.get("type") not in ("Title", "Section-header") or len(units) <= j + 1:
            continue
        reviewer = units[j+1]
        box, below = u.get("box"), reviewer.get("box")
        if not box or not below or below[1] < box[3] or not _name(reviewer.get("main_text") or ""):
            continue
        sources = {}
        for r in u.get("readings") or ():
            match = re.fullmatch(r"\s*(『[^『』]+』)(\s+[^『』]{2,40}\s*지음)\s*", r.get("text") or "")
            if match and r.get("ch"):
                sources[r["ch"]] = match
        if (len(sources) < 2 or len({_letters(v.group(1)) for v in sources.values()}) != 1
                or not any("\n" in v.group(2) for v in sources.values())):
            continue
        found = next((v for v in sources.values() if _letters(v.group()) == _letters(old)), None)
        if not found:
            continue
        return clean(found.group(1)), dict(
            signal="bracketed_title_separate_credit", channels=sorted(sources),
            original=found.group(), boundary=found.group(2), next_line=reviewer.get("main_text"),
            uid=u.get("uid"), box=box, coordinate_space="unified"
        )


def _proof(decision, units):
    (rule, text, reason), (b, _, parts, notes, bound, support) = decision
    readings = ocr_sources(units)
    witnesses = []
    for part, row, seen in zip(parts, b.rows, support):
        found = []
        needle = _letters(part)
        width = min(10, max(3, (len(needle) + 1) // 3))
        for channel, group in readings.items():
            for uid, value in group:
                s = _letters(value)
                if (needle in s or _letters(row.text) in s or needle[:width] in s or needle[-width:] in s):
                    found.append({"uid": uid, "ch": channel,
                                  "full": needle in s or _letters(row.text) in s})
                    break
        witnesses.append(dict(seen, units=found))
    return dict(
        signal=reason, placement="closing" if b.closing else "opening", pdf_page=b.page,
        pdf_box=[round(v, 2) for v in b.box], coordinate_space="pdf_crop_pt",
        rows=[row.record() for row in b.rows], parts=parts, witnesses=witnesses,
        notes=notes, boundary=bound, following=b.after[0].record(),
        previous=b.before[-1].record() if b.before else None,
        typographic_runs=[
            {"row": j, "text": s.text, "size": round(s.size, 2), "relative_y": round(s.baseline - r.baseline, 2)}
            for j, r in enumerate(b.rows) for s in r.spans
            if s.text.strip() and abs(s.baseline - r.baseline) > .05 * r.size
        ],
    )


def reconcile(meta, pages, units, offer, disabled, read, pdf):
    result = {"version": VERSION}
    fields = {}
    for field in ("title", "title_en"):
        v = meta.get(field)
        if not isinstance(v, dict) or not v.get("value"):
            result[field] = "no_prior"
            continue
        source = (v.get("confidence") or {}).get("source") or ""
        if source.startswith("source_boundaries_") or source in _REVIEWED:
            result[field] = "owned"
            continue
        fields[field] = v
    if not fields:
        return result
    if not pdf or not Path(pdf).is_file():
        return dict(result, state="no_pdf")
    try:
        import fitz

        names = {key(a.get(n)) for a in meta.get("authors") or [] if isinstance(a, dict)
                 for n in ("name", "roman") if a.get(n)}
        with fitz.open(pdf) as document:
            items = list(_candidates(document, pages, units, read, names, len(document)))
    except (ImportError, OSError, ValueError, RuntimeError) as error:
        return dict(result, state="unavailable", error=type(error).__name__)
    result["candidates"] = len(items)
    for field, prior in fields.items():
        result[field] = "no_corroborated_band" if not items else "no_unique_conflict"
        if field == "title" and not key(pages.get(1, "")):
            review = _review_credit(prior, units(1))
            if review:
                rule = "title_review_credit"
                result[field] = "disabled" if rule in disabled else rule
                offer(rule, field, review[0], 1, review[1])
                continue
        decision = _elect(field, prior, items, pages)
        if not decision:
            continue
        (rule, new, reason), (band, *_) = decision
        result[field] = "disabled" if rule in disabled else rule
        if rule not in disabled:
            offer(rule, field, new, band.page, _proof(decision, units(band.page)))
    return result
