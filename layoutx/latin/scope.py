"""Restrict an article inside an issue to the printed folios that identify it."""

from __future__ import annotations

import re
from collections import defaultdict
from contextlib import contextmanager

from .affiliations import fold


def includes(a, item):
    """Do not carry an old citation or note across the binding of a facing-page scan."""
    p = item.get("page")
    side = getattr(a, "article_sides", {}).get(p)
    if not side:
        return True
    data = a.ocr(p)
    box = item.get("box")
    if box and len(box) == 4:
        return (box[0] + box[2] >= (data.get("w") or a.pages[p - 1]["w"])) == (side == "right")
    return bool(
        item.get("uid")
        and any(b.get("uid") == item["uid"] and b.get("main_text") for b in data.get("unified", []))
    )


@contextmanager
def article_pages(a):
    count = a.count
    clips = getattr(a, "article_sides", {})
    try:
        a.count = min(getattr(a, "article_end", count), count)
        if clips:
            original = a.pages, a._lines, a._ocr
            a.pages, a._lines, a._ocr = list(a.pages), dict(a._lines), dict(a._ocr)
            for p, side in clips.items():
                page = a.pages[p - 1]
                w = page["w"]

                def keep(x0, x1, width, wanted=side):
                    return (x0 + x1 >= width) == (wanted == "right")

                a.pages[p - 1] = {**page, "lines": [row for row in page["lines"] if keep(row[0], row[2], w)]}
                a._lines.pop(p, None)
                data = a.ocr(p)
                w = data.get("w") or w
                # Retain array indices: a negative Line.block maps back to the original UID.
                a._ocr[p] = {
                    **data,
                    "unified": [
                        b if not b.get("box") or keep(b["box"][0], b["box"][2], w) else {**b, "main_text": ""}
                        for b in data.get("unified", [])
                    ],
                }
        yield
    finally:
        if clips:
            a.pages, a._lines, a._ocr = original
        a.count = count


def _facing(a, p):
    if p > a.count:
        return None
    page = a.pages[p - 1]
    l, r = [], []
    for line in a.ocr_lines(p):
        if line.y > 0.075 * page["h"] or len(line.text) > 115:
            continue
        nums = re.findall(r"\b\d{1,3}\b", line.text)
        if line.end < page["w"] * 0.55 and nums:
            l.append(int(nums[0]))
        if line.x >= page["w"] * 0.45 and nums:
            r.append(int(nums[-1]))
    if len(l) == len(r) == 1 and r[0] == l[0] + 1:
        return l[0], r[0]


def _short_cover(a, meta, lo, hi):
    first = getattr(a, "article_start", 2)
    if first != 2 or a.count < 3:
        return
    if max(sum(len(l.text) for l in lines) for lines in (a.lines(first), a.ocr_lines(first))) >= 145:
        return
    people = [fold(u["name"]) for u in meta.get("authors") or []]
    title = fold((meta.get("title") or {}).get("value") or "")
    if not people or not title:
        return
    for p in range(3, min(a.count, 4) + 1):
        native = a.lines(p)
        rows = native[:12] + a.ocr_lines(p)[:12]
        opening = fold(" ".join(l.text for l in rows))
        if not all(n in opening for n in people) or len(opening) < 145:
            continue
        same_title = title[:35] in opening
        if not same_title and re.fullmatch(r"universite(?:de|du|des)\w{2,28}", title):
            # Some deposits reproduce the institution on the issue cover as a title.
            # Require a second, independent imprint with both printed end points.
            follows = [
                l
                for l in native[:8]
                if l.size >= 16
                and l.y < 0.25 * a.pages[p - 1]["h"]
                and not any(n in fold(l.text) for n in people)
                and len(l.text) > 12
            ]
            if len(follows) == 1 and any(re.search(rf"\b{lo}\s*[-–]\s*{hi}\b", l.text) for l in native[-8:]):
                a.evidence["deposit_title"] = a.evidence.get("title", {})
                a.set(meta, "title", follows[0].text, follows, "fr_printed_article_heading")
                a.flags["title_source"] = "存档题录将刊物封面上的大学名称列作篇名，已按正文标题抽取，请复核。"
                same_title = True
        if not same_title:
            continue
        start_pair = _facing(a, p)
        if start_pair and start_pair[1] == lo:
            last = p + (hi - lo + 1) // 2
            if last > a.count or not all(
                _facing(a, k) == (lo - 1 + 2 * (k - p), lo + 2 * (k - p)) for k in range(p, last + 1)
            ):
                continue
            a.article_sides = {p: "right"}
            if _facing(a, last)[0] == hi:
                a.article_sides[last] = "left"
            a.article_end = last
            a.evidence["article_pages"] = {
                "page": p,
                "page_end": last,
                "rule": "fr_facing_pages",
                "quote": f"{lo}–{hi}",
                "sides": {str(k): v for k, v in a.article_sides.items()},
            }
            named = [
                l
                for l in rows
                if l.x >= a.pages[p - 1]["w"] * 0.49 and all(n in fold(l.text) for n in people)
            ]
            if named:
                row = min(named, key=lambda l: len(l.text))
                a.byline_rows = [row]
                a.set(
                    meta,
                    "authors",
                    [
                        {**u, **a.location(row), "evidence": {"parser": "fr_facing_byline", "line": row.text}}
                        for u in meta["authors"]
                    ],
                    [row],
                    "fr_facing_byline",
                )
        elif not any(
            len(l.text) < 220
            and (
                title[:35] in fold(l.text) or fold((meta.get("title") or {}).get("value", "")) in fold(l.text)
            )
            for l in rows
        ):
            continue
        a.article_start = p
        return


def locate(a, meta):
    """An author manuscript can have completely different pagination from its citation."""
    span = (meta.get("pages") or {}).get("value") or ""
    m = re.fullmatch(r"(\d{1,4})\s*[-–]\s*(\d{1,4})", span)
    if not m:
        return
    lo, hi = map(int, m.groups())
    _short_cover(a, meta, lo, hi)
    length = hi - lo + 1
    if length < 3 or a.count <= length + 1:
        return
    first = getattr(a, "article_start", 2)
    offsets = defaultdict(dict)
    for p in range(2, a.count + 1):
        h = a.pages[p - 1]["h"]
        for l in a.lines(p):
            if 0.16 * h < l.y < 0.84 * h or not (n := re.fullmatch(r"[\s–—/-]*(\d{1,4})[\s–—/-]*", l.text)):
                continue
            folio = int(n[1])
            if lo <= folio <= hi:
                offsets[p - folio][folio] = l
    runs = [
        (shift, proof)
        for shift, proof in offsets.items()
        if len(proof) >= max(3, length * 0.78)
        and lo + shift >= first
        and hi + shift <= a.count
        and hi in proof
        and (lo in proof or lo + 1 in proof)
    ]
    if len(runs) != 1:
        return
    shift, proof = runs[0]
    start, end = lo + shift, hi + shift
    # A short lead-in is often an author-supplied title page with the only
    # affiliation. Short overflows can contain notes, translations or an index.
    # Delimit the physical edition only for an actual multi-page insert.
    keep_lead = start - first < 3
    keep_tail = a.count - end < 3
    if keep_lead and keep_tail:
        return
    title = fold((meta.get("title") or {}).get("value") or "")
    authors = meta.get("authors") or []
    rows = a.lines(start)
    opening = fold(" ".join(l.text for l in rows[:42]))
    same_title = bool(title and title[: min(len(title), 26)] in opening)
    matches = {}
    for i, person in enumerate(authors):
        name = fold(person.get("name", ""))
        if len(name) > 5:
            candidates = [l for l in rows if name in fold(l.text)]
            if candidates:
                matches[i] = min(candidates, key=lambda l: len(l.text))
    if not same_title and not matches:
        return
    if lo not in proof and not (same_title and matches):
        return
    a.article_start = first if keep_lead else start
    a.article_end = a.count if keep_tail else end
    a.evidence["article_pages"] = {
        "page": start,
        "page_end": end,
        "rule": "fr_contiguous_issue_segment",
        "quote": f"{span} / {len(proof)} 个印刷页码相符",
        "folios": [dict(a.location(proof[k]), number=k) for k in sorted(proof)],
    }
    if (
        not keep_lead
        and authors
        and len(matches) == len(authors)
        and any((u.get("page") or 1) < start or (u.get("page") or 1) > end for u in authors)
    ):
        corrected = []
        for i, author in enumerate(authors):
            line = matches[i]
            corrected.append(
                {**author, **a.location(line), "evidence": {"parser": "fr_issue_byline", "line": line.text}}
            )
        a.byline_rows = list(matches.values())
        a.set(meta, "authors", corrected, a.byline_rows, "fr_issue_byline")
