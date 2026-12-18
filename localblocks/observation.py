"""PDF lines are immutable. Link each line to the *member* that supports it.
No registry values, document IDs, cohort statistics or destination paths are part of this adapter.
"""

import hashlib
import json
import re
import unicodedata

VERSION = "row-observation/6"


def identity(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def letters(s):
    # Localization only. Output strings and comparisons never use this projection.
    s = re.sub(
        r"</?(?:sup|sub|i|b|strong|em)>|\\(?:mathrm|text|textsuperscript)\b", "", s or "", flags=re.I
    )
    return "".join(c for c in unicodedata.normalize("NFKC", s).casefold() if c.isalnum())


def overlap(a, b):
    x = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    y = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return (x * y) / max(1, (a[2] - a[0]) * (a[3] - a[1]))


def observe(page, source, ocr, source_page):
    width = round(page.rect.width, 3)
    height = round(page.rect.height, 3)
    sx, sy = width / ocr["w"], height / ocr["h"]

    def box(b):
        return [round(v * (sy if i % 2 else sx), 2) for i, v in enumerate(b)]

    members = []
    parts = {}
    for group in ocr["unified"]:
        if not group.get("box"):
            continue
        for channel, items in (group.get("members") or {}).items():
            for idx, item in enumerate(items):
                if not (item.get("text") and item.get("box")):
                    continue
                # A group-level reading can conflate label, value, footer,
                # or even two columns. Preserve the original member limits
                # only where the group contains independently boxed pieces.
                if len(items) > 1:
                    parts.setdefault(group["uid"], {}).setdefault(channel, []).append(
                        dict(part=idx, box=box(item["box"]), text=item["text"], role=item.get("cat"))
                    )
                members.append(
                    (
                        channel,
                        group["uid"],
                        idx,
                        item.get("cat") or "",
                        box(item["box"]),
                        letters(item["text"]),
                        box(group["box"]),
                    )
                )
    rows = []
    marks = []
    for bi, block in enumerate(page.get_text("rawdict", flags=0)["blocks"]):
        for ri, line in enumerate(block.get("lines", [])):
            for span in line["spans"]:
                span["text"] = "".join(c["c"] for c in span["chars"])
            spans = [s for s in line["spans"] if s["text"].strip()]
            if not spans or line.get("dir", [1, 0])[0] < 0.995:
                continue
            lead = max(spans, key=lambda x: len(letters(x["text"])))
            raw = "".join(s["text"] for s in line["spans"]).strip()
            q = letters(raw)
            if not q:
                if re.fullmatch(r"[＊*†‡]{1,12}", raw):
                    marks.append(([round(z, 2) for z in line["bbox"]], raw, lead["origin"][1]))
                continue
            rect = [round(z, 2) for z in line["bbox"]]
            pt = round(lead["size"], 2)
            base = round(lead["origin"][1], 2)
            proof = {}
            # A whitespace span can stretch the reported bbox over several rows.
            # Keep it for audit, map ink using the physical baseline of the dominant run.
            start = min(s["bbox"][0] for s in spans)
            end = max(s["bbox"][2] for s in spans)
            # Leading and trailing padding often lives *inside* a text run.
            # Keep the untouched line and row id, but localize against painted
            # characters. Internal gutters and literal spacing remain intact.
            if any(s["text"] != s["text"].strip() for s in spans):
                ink = [c["bbox"] for s in spans for c in s["chars"] if c["c"].strip()]
                start = min(b[0] for b in ink)
                end = max(b[2] for b in ink)
            core = [
                start,
                base - 0.83 * pt,
                end,
                base + 0.16 * pt,
            ]
            core = [round(i, 2) for i in core]
            without_marker = re.sub(r"\s*[*＊†‡※]+\s*\d{0,2}[).]?\s*$", "", raw).strip()
            token = letters(without_marker) or q
            for channel, uid, idx, cat, b, t, parent in members:
                if len(token) < 2 or token not in t:
                    continue
                area = overlap(core, b)
                if area < 0.42:
                    continue
                if channel in proof and proof[channel]["cover"] >= area:
                    continue
                proof[channel] = dict(
                    uid=uid,
                    part=idx,
                    cat=cat,
                    cover=round(area, 3),
                    whole=q in t,
                    unified_cover=round(overlap(core, parent), 3),
                    member_box=b,
                    unified_box=parent,
                )
            rowid = identity([source, source_page, bi, ri, rect, raw])
            rows.append(
                dict(
                    id=rowid,
                    block=bi,
                    line=ri,
                    text=raw,
                    core=core,
                    box=rect,
                    font=lead["font"],
                    pt=pt,
                    y=base,
                    proof=proof,
                    spans=[
                        dict(
                            text=s["text"],
                            box=[round(z, 2) for z in s["bbox"]],
                            pt=round(s["size"], 2),
                            y=round(s["origin"][1], 2),
                            font=s["font"],
                        )
                        for s in line["spans"]
                    ]
                    if len(spans) > 1
                    else [],
                )
            )
    rows.sort(key=lambda x: (x["y"], x["box"][0], x["id"]))
    from .ink import measure, tie_markers

    tie_markers(rows, marks, ocr)
    assert len({r["id"] for r in rows}) == len(rows)
    return dict(
        page=source_page,
        width=width,
        height=height,
        rows=rows,
        ink=None if rows else measure(page, ocr, box),
        ocr=identity(ocr),
        version=VERSION,
        rotation=page.rotation,
        has_references=bool(ocr.get("in_ref")),
        frame=[ocr["w"], ocr["h"]],
        blocks=[
            dict(
                uid=u["uid"],
                box=box(u["box"]),
                kind=u.get("type"),
                text=u.get("main_text", ""),
                parts=parts.get(u["uid"], {}),
                votes=[(r["ch"], r.get("text", "")) for r in u.get("readings", []) if r.get("ch")],
            )
            for u in ocr["unified"]
            if u.get("box")
        ],
    )
