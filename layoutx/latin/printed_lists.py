"""Reconstruct reference lists whose row or column breaks were lost by OCR."""

from __future__ import annotations

import re
from statistics import median

from layoutx.ru.source import aligned, join

from . import library as lib
from .affiliations import fold

_SERIAL = re.compile(
    r"(?:^|(?<=[\s]))(?:\[\s*(\d{1,3})\s*\]|\((\d{1,3})\)|"
    r"(\d{1,3})\s*[.–-])\s*(?=[A-ZÀ-Ý«“]|$)"
)
_STOP = re.compile(
    r"(?i)^(?:endereço (?:para|d[eo])|adresse de |postal\b|cl[ií]nica\b|"
    r"trabalho receb|texto receb|recebido\b|aprovado|correspond[eê]ncia|"
    r"autor para|manuscrit|agradecimento|auteur|curr[ií]culo|agrade[cç]|dépôt légal)"
)
_DATE = re.compile(r"^.{0,143}?\(\s*((?:1\s*[5-9]|2\s*0)\s*\d\s*\d[a-d]?)\s*\)")
_YEAR = re.compile(r"^(?:(?:1[5-9]|20)\d\d[a-d]?|s\.\s*d\.)\s")
_LIST_START = re.compile(r"^(?:\[\s*)?[A-ZÀ-Ý][\w’'.,-]{1,28}(?:\s|,|\.)")


def _block(a, row):
    return lib.Block(row, "Text", None, row.text, row.text, a.pages[row.page - 1]["w"])


def _record(a, rows):
    return [join([l.text for l in rows]), [_block(a, l) for l in rows]]


def joined_fragments(a, refs, sources, cited):
    """A duplicated list number can be a page-range ending or a detached DOI.

    Require one and only one extra record in a complete serial run, plus an
    independently located continuation. Keep the cited row's original anchor.
    """
    numbers = [r.get("num") for r in refs]
    if len(refs) < 4 or any(r.get("style") != "numbered" or not isinstance(r.get("num"), int) for r in refs):
        return {}
    if set(numbers) != set(range(1, len(refs))) or numbers != sorted(numbers):
        return {}
    for i, ref in enumerate(refs):
        num = ref["num"]
        if i in cited or numbers.count(num) != 2:
            continue
        text, page = ref["raw"], ref["page"]
        block = sources.get(ref.get("uid"))
        if not block or block.page != page:
            continue
        other = refs[i + 1] if numbers[i + 1 : i + 2] == [num] else refs[i - 1]
        if lib.number(other["raw"]) != num:
            continue
        # A complete, identically numbered entry also appears without the
        # journal footer. The extra line must be printed at the page edge.
        if text.startswith(other["raw"] + "\n") and len(other["raw"]) > 60:
            tail = text[len(other["raw"]) :].strip()
            if lib.YEAR.search(tail) and any(
                l.y > a.pages[page - 1]["h"] * 0.90 and fold(l.text) == fold(tail) for l in a.rows(page)
            ):
                return {i: ""}
        # Digits printed after a hyphen at the right margin can look like
        # the start of an entry. Rejoin only within the same OCR block.
        if re.fullmatch(r"\d{1,3}\. doi:\s*https?://doi\.org/10\.\S+-", text):
            for j, prev in enumerate(refs[:i]):
                if prev.get("uid") != block.uid or not re.search(r":\d+-$", prev["raw"]):
                    continue
                prefix = prev["raw"] + " " + text + " "
                if not block.text.startswith(prefix) or not re.fullmatch(r"\d", block.text[len(prefix) :]):
                    continue
                native = " ".join(l.text for l in a.rows(page))
                pages = re.search(r":\d+-$", prev["raw"])[0]
                if pages + " " + text + " " + block.text[-1] in native:
                    return {i: "", j: prev["raw"] + text + block.text[-1]}
        # The prior page ends mid-title. The final page contains a short
        # continuation and its DOI before a "how to cite" panel. Two OCR
        # fragments are attached to the preceding entry across the footer.
        if not (
            0 < i == len(refs) - 2
            and numbers[i - 1] == num
            and page == a.count
            and refs[i - 1]["page"] == refs[i + 1]["page"] == page - 1
            and re.match(r"(?i)^(?:<u>)?https?://doi\.org/\S+\s+\**comment citer cet article", text)
        ):
            continue
        rows = sorted(a.rows(page), key=lambda l: l.y)
        if len(rows) < 3 or not re.match(r"(?i)^comment citer cet article\b", rows[2].text):
            continue
        continuation, doi = rows[0].text, rows[1].text
        if (
            not doi.startswith("https://doi.org/")
            or doi not in text
            or fold(continuation) not in fold(block.text)
        ):
            continue
        before, footer, after = refs[i - 1]["raw"].partition("\n")
        last = refs[i + 1]["raw"]
        if not footer or "ISSN" not in after or not fold(after).endswith(fold(continuation)):
            continue
        previous = sorted(a.rows(page - 1), key=lambda l: l.y)
        if not any(fold(l.text) == fold(last) and l.y > a.h * 0.84 for l in previous):
            continue
        if any(
            "ISSN" in l.text and l.y > a.h * 0.90 and fold(after) == fold(l.text + continuation)
            for l in previous
        ):
            return {i - 1: before, i: "", i + 1: f"{last} {continuation} {doi}"}
    return {}


def _rows(a, head, p):
    w, h = (a.pages[p - 1][k] for k in ("w", "h"))
    lines = a.lines(p)
    right = [
        l.x
        for l in a.rows(p)
        if 0.44 * w <= l.x < 0.62 * w and _SERIAL.match(l.text) and (p != head.page or l.y >= head.line.y - 4)
    ]
    if (
        len(right) > 1
        and max(right) - min(right) < 6
        and any(l.x < w * 0.35 and _SERIAL.match(l.text) for l in a.rows(p))
    ):
        split = min(right) - 2
        lines = [
            *aligned([l for l in a.rows(p) if l.x < split]),
            *aligned([l for l in a.rows(p) if l.x >= split]),
        ]
    for l in sorted(lines, key=lambda x: (x.y, x.x)):
        if (
            p == head.page
            and l.y < head.line.y - 4
            and not (
                head.column == -1 and l.x >= 0.46 * head.width and _SERIAL.match(l.text) and len(l.text) >= 14
            )
        ):
            continue
        if not (0.038 * h < l.y < 0.949 * h) or not l.text.strip() or l.text.strip().isdigit():
            continue
        if lib.HEAD.fullmatch(fold(l.text)) or re.match(r"^\s*[-–]\s*\d+\s*[-–]\s*$", l.text):
            continue
        yield l


def _serials(a, head, pools):
    """Keep ordered number runs only when author and publication evidence agree."""
    starters = [l for rows in pools for l in rows if _SERIAL.match(l.text)]
    if not starters or not any(lib.number(l.text) == 1 for l in starters):
        return []
    by_number = {lib.number(l.text) for l in starters}
    size = median(l.size for l in starters)
    split = any(0.438 < l.x / a.pages[l.page - 1]["w"] < 0.62 for l in starters) and (
        len(by_number) >= 3
        and sum(l.end - l.x < head.width * 0.49 for l in starters) >= len(starters) * 0.8
        and sum(l.end - l.x > head.width * 0.57 for rows in pools for l in rows) < 0.35 * len(starters)
    )
    current, proof, result = [], [], []

    def flush():
        if current:
            result.append([join(current), list(proof)])
            current.clear()
            proof.clear()

    for lines in pools:
        if not lines:
            continue
        w = a.pages[lines[0].page - 1]["w"]
        if split:
            lines = sorted(
                (l for l in lines if l.end - l.x < 0.51 * w), key=lambda l: (l.x >= 0.438 * w, l.y, l.x)
            )
        for l in lines:
            if abs(l.size - size) > 1.25:
                continue
            if _STOP.match(l.text) or (
                lib.END.match(l.text)
                and (not current or not l.text[:1].islower() or current[-1].endswith("."))
            ):
                if current:
                    flush()
                continue
            if (
                current
                and proof[-1].page == l.page
                and (
                    l.y - proof[-1].line.bottom > max(9, size * 1.3)
                    and re.search(r"\.\s*$", current[-1])
                    and not _SERIAL.match(l.text)
                )
            ):
                flush()
            # A running journal masthead may be in the same font as the list.
            if (
                current
                and split
                and proof[-1].page != l.page
                and l.y < a.pages[l.page - 1]["h"] * 0.14
                and len(l.text) < 44
                and not _SERIAL.match(l.text)
                and not lib.YEAR.search(l.text)
            ):
                continue
            t = l.text.strip()
            offset = 0
            b = _block(a, l)
            for m in _SERIAL.finditer(t):
                n = int(next(x for x in m.groups() if x))
                if n != len(result) + bool(current) + 1:
                    continue
                if current and m.start() > offset:
                    current.append(t[offset : m.start()].rstrip())
                    proof.append(b)
                flush()
                current.append(m[0].strip())
                proof.append(b)
                offset = m.end()
            if current and t[offset:].strip():
                current.append(t[offset:].strip())
                if proof[-1] != b:
                    proof.append(b)
    flush()
    if len(result) < 3 or [lib.number(t) for t, _ in result] != list(range(1, len(result) + 1)):
        return []
    if any(len(t) < 15 or len(t) > 940 for t, _ in result):
        return []
    if sum(bool(lib.YEAR.search(t)) for t, _ in result) < 0.8 * len(result):
        return []
    return result


def _hanging(a, pools):
    """Handle indented author lines followed by a separately printed year."""
    rows = []
    for lines in pools:
        for l in lines:
            if lib.END.match(l.text):
                break
            if re.match(r"(?i)^\d+\.\s*(?:ouvrages|sources|travaux|livres)", l.text):
                continue
            rows.append(l)
        else:
            continue
        break
    starts = [i for i, l in enumerate(rows) if _YEAR.match(l.text)]
    if len(starts) < 5:
        return []
    begins = []
    for i in starts:
        l = rows[i]
        j = i
        while j and j > i - 3 and rows[j - 1].page == l.page:
            prev = rows[j - 1]
            if not 2.5 < l.x - prev.x < 24 or l.y - prev.y > 38:
                break
            j -= 1
        begins.append(j)
    if sum(i != j for i, j in zip(starts, begins)) < 0.59 * len(starts):
        return []
    result = []
    for j, i in enumerate(starts):
        lo, hi = begins[j], begins[j + 1] if j + 1 < len(begins) else len(rows)
        group = rows[lo:hi]
        if not group:
            return []
        if i == lo and j:
            before = starts[j - 1]
            author = rows[begins[j - 1] : before]
            if author and rows[before].page == rows[i].page:
                group = author + group
        record = _record(a, group)
        if not 18 <= len(record[0]) < 750:
            return []
        result.append(record)
    return result


def _author_dates(a, pools):
    """Read down each column of a densely set author-date bibliography."""
    result = []
    current = []
    for rows in pools:
        starts = [l for l in rows if _DATE.match(l.text) and _LIST_START.match(l.text)]
        if len(starts) < 3:
            break
        width = a.pages[rows[0].page - 1]["w"]
        size = median(l.size for l in starts)
        columns = []
        for x in sorted(l.x for l in starts):
            if not columns or x - columns[-1] > 0.19 * width:
                columns.append(x)
        if len(columns) > 2:
            return []
        for k, x in enumerate(columns):
            end = columns[k + 1] if k + 1 < len(columns) else width
            lines = [
                l
                for l in rows
                if x - 5 <= l.x < x + 0.16 * width and l.end < end + 3 and abs(l.size - size) < 1.15
            ]
            for j, l in enumerate(lines):
                if lib.END.match(l.text) or _STOP.match(l.text):
                    break
                if (
                    current
                    and l.x < x + 6
                    and re.search(r"\.\s*$", current[-1].text)
                    and (l.y - current[-1].bottom > 24 and current[-1].page == l.page)
                    and not _DATE.match(l.text)
                ):
                    break
                first = _LIST_START.match(l.text)
                if (
                    abs(l.x - x) < 6
                    and first
                    and (
                        _DATE.match(l.text)
                        or (
                            j + 1 < len(lines)
                            and _DATE.match(l.text + " " + lines[j + 1].text)
                            and not _LIST_START.match(lines[j + 1].text)
                        )
                    )
                ):
                    if current:
                        result.append(_record(a, current))
                    current = [l]
                elif current and abs(l.size - current[0].size) < 1.2:
                    current.append(l)
    if current:
        result.append(_record(a, current))
    if len(result) < 8 or any(not 28 <= len(t) <= 640 for t, _ in result):
        return []
    if sum(bool(lib.DETAIL.search(t) or re.search(r"\d+\s*[-–:]\s*\d+", t)) for t, _ in result) < 0.5 * len(
        result
    ):
        return []
    return result


def better(a, items, first, head, found, existing):
    heads = [b for b in items if lib.label(b) and b.page >= a.count * 0.4]
    seen = {h.page for h in heads}
    for p in range(max(first, int(a.count * 0.5)), a.count + 1):
        if p not in seen:
            heads.extend(
                _block(a, l)
                for l in a.lines(p)
                if len(l.text) < 47
                and fold(l.text)
                in {
                    "bibliographie",
                    "bibliografia",
                    "references",
                    "referencias",
                    "referencesbibliographiques",
                    "referenciasbibliograficas",
                }
            )
    for h in sorted(heads, key=lambda b: (b.page, b.line.y)):
        bound = max(len(found), len(existing))
        if (
            bound > 12
            and sum(lib.number(t) is not None for t, _ in found) == len(found)
            and ({lib.number(t) for t, _ in found} == set(range(1, len(found) + 1)))
        ):
            continue
        if h.page < max(first, a.count * 0.42):
            continue
        pools = [list(_rows(a, h, p)) for p in range(h.page, a.count + 1)]
        if sum(map(len, pools)) < max(3, bound):
            continue
        native = _serials(a, h, pools)
        if (
            native
            and len(native) >= bound
            and (len(native) > bound or [lib.number(t) for t, _ in found] != list(range(1, len(native) + 1)))
        ):
            head, found = h, native
            continue
        if bound > 30 and len(found) > 20:
            continue
        dated = _hanging(a, pools) or _author_dates(a, pools)
        if dated and len(dated) >= max(bound * 1.2, bound + 3):
            head, found = h, dated
    return head, found
