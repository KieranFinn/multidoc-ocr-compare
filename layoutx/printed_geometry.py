"""Read printed lines in physical order. PDF coordinates use the visible crop box."""

from collections import Counter, defaultdict
from dataclasses import dataclass
import re
import unicodedata


def key(value):
    return "".join(ch for ch in unicodedata.normalize("NFKC", value or "").casefold() if ch.isalnum())


def clean(value):
    return " ".join(re.sub(r"[\x00-\x09\x0b-\x1f\uf613]", " ", value).split())


@dataclass(frozen=True)
class Span:
    text: str
    size: float
    font: str
    box: tuple
    baseline: float
    flags: int


@dataclass(frozen=True)
class Line:
    spans: tuple
    box: tuple
    size: float
    baseline: float
    font: str
    text: str

    @property
    def center(self):
        return (self.box[0] + self.box[2]) / 2

    def record(self):
        return {
            "text": self.text,
            "box": [round(x, 2) for x in self.box],
            "size": round(self.size, 2),
            "baseline": round(self.baseline, 2),
            "font": self.font,
        }


def unite(boxes):
    boxes = list(boxes)
    return tuple(fn(b[i] for b in boxes) for i, fn in enumerate((min, min, max, max)))


def line(spans):
    # Use the prevailing baseline. Large CJK ascenders often overlap the next row.
    weight = Counter()
    for part in spans:
        if part.text.strip():
            weight[round(part.size, 1), round(part.baseline, 1), part.font] += len(part.text.strip())
    if not weight:
        return None
    (size, baseline, font), _ = weight.most_common(1)[0]
    text = clean("".join(s.text for s in spans))
    if not text or not size:
        return None
    return Line(tuple(spans), unite(s.box for s in spans), size, baseline, font, text)


def page_lines(page):
    result = []
    from fitz import TEXTFLAGS_DICT, TEXT_PRESERVE_IMAGES

    for block in page.get_text("dict", flags=TEXTFLAGS_DICT & ~TEXT_PRESERVE_IMAGES)["blocks"]:
        for row in block.get("lines", ()):
            if row["dir"][0] < .98:
                continue
            item = line([
                Span(s["text"], s["size"], s["font"], tuple(s["bbox"]), s["origin"][1], s["flags"])
                for s in row["spans"]
            ])
            if item and 0 <= item.baseline <= page.rect.height:
                result.append(item)
    return sorted(result, key=lambda item: (item.baseline, item.box[0]))


def _combine(parts):
    spans = []
    for item in sorted(parts, key=lambda row: row.box[0]):
        if spans:
            gap = item.box[0] - spans[-1].box[2]
            if gap > .18 * item.size:
                prior = spans[-1]
                spans.append(Span(" ", prior.size, prior.font, prior.box, prior.baseline, 0))
        spans.extend(item.spans)
    return line(spans)


def join_row_fragments(lines, width, *, prose=False):
    """Join disconnected word runs on a baseline, but never parallel columns."""
    groups = []
    for item in lines:
        if not groups or item.baseline - groups[-1][0].baseline > .13 * item.size:
            groups.append([])
        groups[-1].append(item)
    for group in groups:
        parts = []
        for item in sorted(group, key=lambda row: row.box[0]):
            if parts:
                prev = parts[-1]
                gap = item.box[0] - prev.box[2]
                if item.text in ("-", "–", "‐") and item.box[2] < prev.box[2] and gap < 0:
                    # A superimposed separator is not a new line or a column.
                    continue
                if not (
                    .86 <= item.size / prev.size <= 1.16
                    and not (prose and gap > .022 * width and prev.box[2] < .52 * width
                             and item.box[0] > .48 * width and prev.box[0] < .28 * width
                             and item.box[2] > .72 * width)
                    and -.32 * item.size <= gap <= min(1.65 * item.size, .056 * width)
                    and abs(item.baseline - prev.baseline) <= .13 * item.size
                ):
                    yield _combine(parts)
                    parts = []
            parts.append(item)
        if parts:
            yield _combine(parts)


def read_printed(page):
    return list(join_row_fragments(page_lines(page), page.rect.width))


def ocr_sources(units):
    """Keep independent channel texts and their unit IDs in source order."""
    by = {}
    for unit in units:
        for r in unit.get("readings") or ():
            ch, text = r.get("ch"), r.get("text")
            if not ch or not text:
                continue
            by.setdefault(ch, []).append((unit.get("uid"), text))
    return by


def _reorder_printed(page, lines):
    """Recover punctuation and word spacing overprinted by a second font.

    Work only on horizontal Hangul rows with a physical overlap. Preserve
    the intact rows when the glyph order is not unambiguous.
    """
    from fitz import TEXTFLAGS_RAWDICT, TEXT_PRESERVE_IMAGES

    pending = defaultdict(list)
    for block in page.get_text("rawdict", flags=TEXTFLAGS_RAWDICT & ~TEXT_PRESERVE_IMAGES)["blocks"]:
        for row in block.get("lines", ()):
            if row["dir"][0] < .98:
                continue
            for s in row["spans"]:
                for c in s["chars"]:
                    if not c["c"].strip():
                        continue
                    pending[round(round(c["origin"][1], 1))].append(
                        Span(c["c"], s["size"], s["font"], tuple(c["bbox"]), c["origin"][1], s["flags"])
                    )
    by = defaultdict(list)
    for r in lines:
        by[round(r.baseline)].append(r)
    corrected = []
    for y, group in sorted(by.items()):
        if not any(re.search("[가-힣]|[『』]", r.text) for r in group) or not pending[y]:
            corrected.extend(group)
            continue
        letters = sorted(pending[y], key=lambda c: c.box[0])
        if (any(b.box[0] - a.box[2] > .046 * page.rect.width
                for a, b in zip(letters, letters[1:])) or
                abs(max(c.size for c in letters) - min(c.size for c in letters)) > .6):
            corrected.extend(group)
            continue
        spans = []
        for c in letters:
            if spans and c.box[0] - spans[-1].box[2] > .18 * c.size:
                prev = spans[-1]
                spans.append(Span(" ", prev.size, prev.font, prev.box, prev.baseline, 0))
            spans.append(c)
        rebuilt = line(spans)
        if rebuilt and Counter(key(rebuilt.text)) == Counter(key("".join(r.text for r in group))):
            corrected.append(rebuilt)
        else:
            corrected.extend(group)
    return sorted(corrected, key=lambda r: (r.baseline, r.box[0]))


def prose_lines(page):
    lines = page_lines(page)
    if (sum(bool(re.fullmatch(r"""[,.“”‘’「」\s·'-]+""", v.text)) for v in lines) >= 5
            or any(re.search(r"[가-힣]{15}|[『』]", v.text) for v in lines)):
        lines = _reorder_printed(page, lines)
    return list(join_row_fragments(lines, page.rect.width, prose=True))
