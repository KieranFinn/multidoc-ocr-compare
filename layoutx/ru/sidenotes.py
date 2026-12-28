"""Numbered margin notes in the early Communications. Media. Design layout."""

import re
from collections import Counter, defaultdict

_NUMBER = re.compile(r"[1-9]\d{0,2}")
_RAISED = re.compile(r"<sup>\s*([1-9]\d{0,2})\s*</sup>|\^\{\s*([1-9]\d{0,2})\s*\}", re.IGNORECASE)


def _anchors(a, page, rows):
    source = a.pages[page - 1]
    width = source["w"]
    marks = source.get("note_markers") or source.get("superscripts") or {}
    main = {
        j: line
        for j, line in enumerate(a.rows(page))
        if line in rows and line.x >= width * 0.24 and 9 <= line.size <= 11.2
    }
    if marks:
        for j, line in main.items():
            raised = marks.get(str(j), ("", ""))[0]
            for num in re.split(r"[,;]\s*", raised):
                if _NUMBER.fullmatch(num):
                    yield num, line, "pdf"
        return
    # Older cached PDFs flattened raised numbers into words. Confirm the same
    # number after the same word in a marked-up OCR block in the main column.
    ocr = a.ocr(page)
    for item in ocr.get("unified", ()):
        if not item.get("box") or item["box"][0] < 0.22 * (ocr.get("w") or width):
            continue
        text = item.get("main_text") or ""
        for found in _RAISED.finditer(text):
            num = found[1] or found[2]
            stem = re.sub(r"\W+", "", text[: found.start()])[-5:].casefold()
            if len(stem) < 4:
                continue
            hits = [line for line in main.values() if stem + num in re.sub(r"\W+", "", line.text).casefold()]
            if len(hits) == 1:
                yield num, hits[0], "pdf+ocr"


def _margin(a, page, rows):
    width, height = (a.pages[page - 1][k] for k in ("w", "h"))
    left = sorted(
        (r for r in rows if r.x < width * 0.15 and r.end < width * 0.26 and r.y < height * 0.91),
        key=lambda r: (r.y, r.x),
    )
    for j, label in enumerate(left):
        if not 9 <= label.size <= 11 or not _NUMBER.fullmatch(label.text):
            continue
        part = [label]
        for line in left[j + 1 :]:
            gap = line.y - part[-1].y
            if not 5.5 <= line.size <= 6.7 or abs(line.x - label.x) > 3:
                break
            if not (9 <= gap <= 18 if len(part) == 1 else 4 <= gap <= 10):
                break
            part.append(line)
        if len(part) > 1 and not re.match(r"(?i)^\[?(?:рис|fig)\b", part[1].text):
            yield label.text, part


def add_side_notes(a, meta, rows):
    """Run after ordinary note extraction, before absence checks. Never replace notes."""
    if a.profile != "media" or meta.get("footnote_refs") or not rows:
        return
    from .bibliography import _entry, _join

    pages = defaultdict(set)
    for line in rows:
        if line.page >= a.start and line.block >= 0:
            pages[line.page].add(line)
    candidates = [(num, lines) for page in sorted(pages) for num, lines in _margin(a, page, pages[page])]
    if not candidates:
        return
    needed = {part[0].page - offset for _, part in candidates for offset in (0, 1)}
    anchors = {}
    for page in sorted(needed.intersection(pages)):
        for num, row, source in _anchors(a, page, pages[page]):
            anchors[page, num] = row, source
    notes, links = [], []
    seen = set()
    for num, part in candidates:
        page = part[0].page
        # Long sidebars sometimes place the note on the immediately following page.
        anchor = anchors.get((page, num)) or anchors.get((page - 1, num))
        if not anchor or (anchor[0].page, num) in seen:
            continue
        raw = _join(part[1:])
        # A line break inside a URL can follow the dot in a host or file name.
        for _ in range(2):
            raw = re.sub(r"(https?://\S+\.)\s+(?=[A-Za-z0-9-]+[./]|html?\b)", r"\1", raw)
        if not 12 < len(raw) < 3200 or "@" in raw or not re.search(r"[A-Za-zА-Яа-яЁё]{3}", raw):
            continue
        notes.append(_entry(a, num, part, raw, note=True))
        links.append(dict(a.location(anchor[0]), source=anchor[1], num=num, note_page=page))
        seen.add((anchor[0].page, num))
        if len(notes) == 1:
            first = part
    if notes:
        a.set(meta, "footnote_refs", notes, first, "ru_printed_sidenote")
        a.evidence["footnote_refs"]["anchors"] = links
        audit = meta.setdefault("footnote_ref_validation", {})
        audit.update(
            entry_count=len(notes),
            per_page=dict(Counter(str(n["page"]) for n in notes)),
        )
        audit["candidate_blocks"] = max(audit.get("candidate_blocks", 0), len(notes))
