"""Recover a printed list only inside a certified pre-appendix region."""
from __future__ import annotations
import re
from collections import Counter
from layoutx.reference_roles import compact


def _bands(pg, first):
    """Group fragments on one baseline, then read the complete left column first."""
    w, h = pg.rect.width, pg.rect.height
    if pg.rotation or not w or not h:
        return []
    lanes = [[], []]
    for block in pg.get_text("dict", flags=0)["blocks"]:
        for ln in block.get("lines", []):
            x, y, r, b = ln["bbox"]
            text = "".join(s["text"] for s in ln["spans"]).strip()
            if not text or y / h < .08 or b / h > .935:
                continue
            if x / w < .47 and r / w > .53:
                return []
            col = int(x >= w / 2)
            if first and not col and (y + b) / (2 * h) <= first:
                continue
            lanes[col].append((y / h, x / w, r / w, b / h, text))
    result = []
    for lane in lanes:
        bands = []
        for item in sorted(lane):
            if not bands or item[0] - bands[-1][0][0] > .004:
                bands.append([])
            bands[-1].append(item)
        if len(bands) < 5:
            return []
        edges = Counter(round(min(a[1] for a in band), 2) for band in bands)
        left, indent = sorted(k for k, _ in edges.most_common(2)) if len(edges) > 1 else (0, 0)
        if not .02 <= indent - left <= .08 or min(edges[left], edges[indent]) < 2:
            return []
        for band in bands:
            band.sort(key=lambda a: a[1])
            y, x, _, b, _ = band[0]
            if abs(x - left) > .012 and abs(x - indent) > .014:
                return []
            result.append((x < (left + indent) / 2, " ".join(" ".join(t[-1].split()) for t in band),
                           (x, y, max(t[2] for t in band), b)))
    return result


def _anchor(pg, box, text):
    heads = compact(text)[:13]
    x, y, r, b = box
    candidates = {}
    for u in pg["unified"]:
        hits = set()
        for name, members in (u.get("members") or {}).items():
            for m in members:
                if m.get("cat") != "Text":
                    continue
                l, t, right, bottom = m["box"]
                if (l - .02 * pg["w"] <= x * pg["w"] <= right and
                        t - .01 * pg["h"] <= (y + b) * .5 * pg["h"] <= bottom + .01 * pg["h"]):
                    hits.add(name)
        if hits:
            texts = [u.get("main_text") or "", *(q.get("text") or "" for q in u.get("readings", []))]
            candidates[u["uid"]] = (any(heads in compact(v) for v in texts), len(hits))
    if not candidates:
        return None
    score = max(candidates.values())
    matches = [key for key, v in candidates.items() if v == score]
    if len(matches) == 1 and (score[0] or score[1] >= 2):
        return matches[0]


def _stitch(parts):
    """Keep the printed spelling. Suppress a line break inside a URL or a supported word."""
    text = parts[0][0]
    for value, readings in parts[1:]:
        link = re.search(r"https?://\S*$", text, re.I)
        token = re.match(r"\w{1,6}", value)
        boundary = text[-6:] + (token[0] if token else value[:6])
        seam = text[-7:]
        attached = any(m.start() < len(seam) < m.end()
                       for m in re.finditer(r"https?://", seam + value[:7], re.I))
        supported = sum(boundary in s for s in readings) >= 2
        glue = "" if link or attached or supported or text.endswith("-") else " "
        text += glue + value
    return text


def recover(region, page, pdf):
    """Require printed indentation, OCR anchors and author-year evidence throughout."""
    start, end = region["start"], region["end"]
    records = []
    for p in range(start, end + 1):
        pg = page(p)
        top = None
        if p == start:
            header = next((u for u in pg["unified"] if u["uid"] == region["heading"]), None)
            if not header or header["box"][2] >= pg["w"] / 2:
                return []
            top = header["box"][3] / pg["h"]
        bands = _bands(pdf[p - 1], top)
        if not bands:
            return []
        signals = {}
        for u in pg["unified"]:
            for name, members in (u.get("members") or {}).items():
                signals.setdefault(name, []).extend(m.get("text") or "" for m in members)
        readings = [" ".join(lines) for lines in signals.values()]
        for beginning, line, box in bands:
            if beginning:
                uid = _anchor(pg, box, line)
                if not uid:
                    return []
                bounds = [round(v * base, 1) for v, base in zip(box, (pg["w"], pg["h"]) * 2)]
                records.append(dict(num=None, style="authoryear", page=p, box=bounds, uid=uid, lines=[]))
            if not records:
                return []
            records[-1]["lines"].append((line, readings))
    for row in records:
        raw = _stitch(row.pop("lines"))
        if not re.search(r"(?:19|20)\d\d", raw[:150]) or "\ufffd" in raw:
            return []
        row["raw"] = raw
    if len({compact(row["raw"]) for row in records}) != len(records):
        return []
    return records
