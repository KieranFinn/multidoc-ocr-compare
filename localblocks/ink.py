"""Physical evidence for pages without usable text. Never manufacture a PDF string.

The raster supplies ink bounds and whitespace. Characters are attributed to OCR
members, never to pixels, and only whole member text or explicitly split lines survive.
"""

import math
import re
from .observation import letters

MASK = bytes([1] * 172 + [0] * 84)


def measure(page, ocr, scale):
    import fitz

    if page.rotation or max(page.rect.width, page.rect.height) > 1600:
        return dict(status="unsupported_extent", cells=[])
    factor = 2
    pixmap = page.get_pixmap(
        matrix=fitz.Matrix(factor, factor), colorspace=fitz.csGRAY, alpha=False, annots=False
    )
    width, height = pixmap.width, pixmap.height
    mask = pixmap.samples.translate(MASK)
    if pixmap.stride != width:
        raise ValueError("unexpected raster stride")

    def bands(rect):
        x = max(0, math.floor(rect[0] * factor))
        z = min(width, math.ceil(rect[2] * factor))
        top = max(0, math.floor(rect[1] * factor))
        bottom = min(height, math.ceil(rect[3] * factor))
        if x >= z or top >= bottom:
            return []
        areas = []
        for i in range(top, bottom):
            pixels = mask[i * width + x : i * width + z]
            first = pixels.find(b"\1")
            if first < 0:
                continue
            n = pixels.count(1)
            if n < min(4, max(2, (z - x) // 120)):
                continue
            left = x + first
            right = x + pixels.rfind(b"\1") + 1
            if areas and i - areas[-1][3] <= 1:
                prev = areas[-1]
                prev[0] = min(left, prev[0])
                prev[2] = max(right, prev[2])
                prev[3] = i + 1
                prev[4] += n
            else:
                areas.append([left, i, right, i + 1, n])
        return [
            dict(box=[v / factor for v in (x, y, z, h)], pixels=n)
            for x, y, z, h, n in areas
            if h - y >= 5 and z - x >= 6 and n >= 14 and n < 0.86 * (h - y) * (z - x)
        ]

    items = []
    for block in ocr["unified"]:
        if not block.get("box"):
            continue
        for ch, rows in (block.get("members") or {}).items():
            for i, r in enumerate(rows):
                if not (r.get("box") and r.get("text")):
                    continue
                rect = scale(r["box"])
                bounds = bands(rect)
                if not bounds:
                    continue
                items.append(
                    dict(
                        channel=ch,
                        uid=block["uid"],
                        part=i,
                        text=r["text"],
                        role=r.get("cat"),
                        box=rect,
                        lines=len(bounds),
                        bands=bounds[:3],
                        last=bounds[-1],
                    )
                )
    return dict(status="measured", factor=factor, threshold=172, cells=items)


def tie_markers(rows, marks, ocr):
    """A detached star is separate from the line in the PDF object stream.
    Check both its right-edge attachment and its occurrence in the same OCR cells.
    """
    if not marks:
        return
    groups = {r["uid"]: r for r in ocr["unified"]}
    for box, raw, y in marks:
        claims = []
        for row in rows:
            if not row["proof"] or len(row["text"]) > 80:
                continue
            pt = row["pt"]
            if not (
                -0.25 * pt <= box[0] - row["core"][2] < 0.8 * pt
                and -0.1 * pt < row["y"] - y < 0.87 * pt
            ):
                continue
            if row["text"].endswith(("*", "＊", "†", "‡")):
                continue
            key = letters(row["text"])
            proof = []
            for channel, member in sorted(row["proof"].items()):
                group = groups[member["uid"]]
                text = group["members"][channel][member["part"]]["text"]
                if letters(text) != key:
                    continue
                signs = re.findall(r"[＊*†‡]+", text)
                if signs == [raw]:
                    proof.append(channel)
            if len(proof) >= 2:
                claims.append((row, proof))
        if len(claims) == 1:
            target, proof = claims[0]
            target.setdefault("satellites", []).append(
                dict(kind="adjacent_marker", text=raw, box=box, votes=proof)
            )
