"""Local visual cross-check of a newly recovered Korean subtitle on a scan.

Do not alter OCR or model evidence. Limit the visual decision to a repeated
three-syllable span on one measured ink band. Both neighbours, both occurrences
and two contrast thresholds must agree on one single-vs-double initial.
"""
from __future__ import annotations

import hashlib
import io
from collections import defaultdict
from functools import lru_cache
from itertools import groupby
from pathlib import Path

from .apply import key


def _candidates(value, old):
    for i in range(1, len(value) - 1):
        word = value[i - 1:i + 2]
        if not all("가" <= c <= "힣" for c in word):
            continue
        # Modern Hangul groups syllables by initial, vowel and final. For
        # vertical vowels with a final, the initial occupies the upper left.
        initial, rem = divmod(ord(word[1]) - 0xAC00, 21 * 28)
        vowel, final = divmod(rem, 28)
        if initial not in (0, 3, 7, 9, 12) or vowel not in (*range(8), 20) or not final:
            continue
        if word not in old and value.count(word) == 2 and value.index(word) == i - 1:
            yield word, chr(ord(word[1]) + 21 * 28)


def _bands(document, evidence, word, value):
    groups = defaultdict(set)
    for p, uid in {(e["page"], e["uid"]) for e in evidence}:
        page = document["pages"].get(str(p))
        if not page or page.get("rows") or page.get("rotation"):
            continue
        for cell in (page.get("ink") or {}).get("cells", ()):
            if cell["uid"] != uid or not cell.get("bands") or cell["role"] not in ("Title", "Section-header"):
                continue
            first = cell["text"].strip().splitlines()[0]
            if first.count(word) == 2 and key(first) in key(value):
                box = tuple(cell["bands"][0]["box"])
                groups[p, uid, box].add(cell["channel"])
    return [(p, u, b, sorted(v)) for (p, u, b), v in groups.items() if len(v) >= 2]


def _shape(mask):
    from PIL import Image

    return mask.crop(mask.getbbox()).resize((32, 32), getattr(Image, "Resampling", Image).LANCZOS)


@lru_cache(maxsize=256)
def _sample(char):
    import fitz
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.truetype(io.BytesIO(fitz.Font(fontname="korea").buffer), 80)
    image = Image.new("L", (120, 126))
    ImageDraw.Draw(image).text((4, 6), char, font=font, fill=255)
    return _shape(image.point(lambda v: 255 if v >= 130 else 0))


def _distance(left, right):
    from PIL import ImageChops

    bins = ImageChops.difference(left, right).histogram()
    return sum(i * n for i, n in enumerate(bins)) / (255 * left.width * left.height)


def _cells(mask):
    from PIL import Image

    cols = mask.resize((mask.width, 1), getattr(Image, "Resampling", Image).BOX).tobytes()
    x = 0
    for ink, pixels in groupby(cols, key=bool):
        end = x + len(list(pixels))
        if ink:
            cell = mask.crop((x, 0, end, mask.height))
            _, top, _, bottom = cell.getbbox()
            h = bottom - top
            if h >= 28 and h >= mask.height * 0.72 and 0.65 * h <= end - x <= 1.15 * h:
                yield (x, top, end, bottom), _shape(cell)
        x = end


def _matches(mask, word, alternate):
    onset = (0, 0, 15, 21)
    cells = list(_cells(mask))
    hits = []
    for left, middle, right in zip(cells, cells[1:], cells[2:]):
        box, glyph = middle
        h = box[3] - box[1]
        gaps = (box[0] - left[0][2], right[0][0] - box[2])
        if max(gaps) > 0.36 * h or abs(gaps[0] - gaps[1]) > 0.20 * h:
            continue
        if max(_distance(left[1], _sample(word[0])), _distance(right[1], _sample(word[2]))) > 0.25:
            continue
        first, second = _sample(word[1]), _sample(alternate)
        plain, doubled = _distance(glyph, first), _distance(glyph, second)
        margin = _distance(glyph.crop(onset), first.crop(onset)) - _distance(glyph.crop(onset), second.crop(onset))
        if doubled > 0.18 or plain - doubled < 0.05 or margin < 0.15:
            return []
        hits.append(dict(box=list(box), single=round(plain, 4), double=round(doubled, 4), margin=round(margin, 4)))
    if len(hits) != 2 or hits[1]["box"][0] - hits[0]["box"][2] < mask.height:
        return []
    return hits


def verify(document, pdf_path, evidence, value, old):
    """Return a separately attributable reading only for a uniquely supported pair."""
    candidates = [(word, alt, b) for word, alt in _candidates(value, old or "")
                  for b in _bands(document, evidence, word, value)]
    if len(candidates) != 1:
        return None
    word, alt, (p, uid, box, channels) = candidates[0]
    if not (6 <= box[3] - box[1] <= 42 and 0 < box[2] - box[0] <= 900):
        return None
    import fitz
    from PIL import Image, ImageOps

    data = Path(pdf_path).read_bytes()
    if hashlib.sha256(data).hexdigest() != document["source"]:
        return None
    area = fitz.Rect(*box) + (-0.3, -0.3, 0.3, 0.3)
    with fitz.open(stream=data, filetype="pdf") as pdf:
        pix = pdf[p - 1].get_pixmap(
            matrix=fitz.Matrix(6, 6), clip=area, colorspace=fitz.csGRAY, alpha=False, annots=False
        )
    ink = ImageOps.invert(Image.frombytes("L", (pix.width, pix.height), pix.samples))
    checks = []
    for threshold in (92, 128):
        hits = _matches(ink.point(lambda v: 255 if v >= threshold else 0), word, alt)
        if not hits:
            return None
        if checks and any(
            abs(a - b) > 2
            for prev, curr in zip(checks[0]["hits"], hits, strict=True)
            for a, b in zip(prev["box"], curr["box"], strict=True)
        ):
            return None
        checks.append(dict(threshold=threshold, hits=hits))
    corrected = word[0] + alt + word[2]
    proof = dict(page=p, uid=uid, box=list(box), channels=channels, before=word, after=corrected,
                 source=document["source"], scale=6, origin=[pix.x, pix.y], checks=checks)
    return value.replace(word, corrected), proof
