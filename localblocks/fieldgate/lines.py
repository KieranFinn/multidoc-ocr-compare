"""Read-only byline and title completeness checks using already assigned pages."""

import re
from collections import Counter

from .candidates.core import norm

_LINE = re.compile(r"([가-힣]{2,5})\s*([*＊†‡]{1,6})\s*(?:\d{1,2}\)\s*)?([가-힣][가-힣 A-Za-z·&-]{1,50})")
_ORG = re.compile(r"대학|학교|병원|센터|기관|연구|소속|교수|재단|학과|공사|학회|학부|과학원|의원|협회")
_PAIR = re.compile(
    r"(?i)[(（]([^()（）\n]{3,85})[)）]\s*([a-z][a-z, .’'\-]{2,60})\s*[(（]([^()（）\n]{3,85})[)）]"
)
_LATIN_UNIT = re.compile(
    r"(?i)\b(?:university|institute|college|center|school|department|laboratory|company|association|hospital|foundation|academy)\b"
)
_QUOTED = re.compile(
    r"""(?:‘[^’\n]{1,56}’|“[^”\n]{1,56}”|"[^"\n]{1,56}"|'[^'\n]{1,56}'|「[^」\n]{1,56}」|『[^』\n]{1,56}』)"""
)


def _roster(reading):
    if not 10 <= len(reading) <= 480 or "\n" not in reading:
        return None
    rows = tuple(_LINE.fullmatch(line.strip()) for line in reading.splitlines() if line.strip())
    if not 2 <= len(rows) <= 9 or not all(rows):
        return None
    names = tuple(r[1] for r in rows)
    markers = tuple(r[2] for r in rows)
    if len(set(names)) != len(names) or len(set(markers)) != len(markers):
        return None
    units = tuple(norm(r[3]) for r in rows)
    if not any(_ORG.search(u) for u in units):
        return None
    return names, units


def _parallel(ix, p, first):
    # The first translated byline must already be present. Count only a second
    # name bounded on both sides by institutional text in the same OCR reading.
    checks = Counter()
    for block in ix.by_page.get(p, ())[:18]:
        if block.y > 0.62 or first not in block.key or len(block.text) > 700:
            continue
        for vote in ix.votes.get(block.uid, {}).values():
            if len(vote.text) > 800:
                continue
            for match in _PAIR.finditer(vote.text):
                if (
                    not norm(vote.text[: match.start()]).endswith(first)
                    or not _LATIN_UNIT.search(match[1])
                    or not _LATIN_UNIT.search(match[3])
                    or len(match[2].split()) < 2
                    or first == norm(match[2])
                ):
                    continue
                checks[(block.uid, norm(match[2]))] += 1
                break
    return any(n >= 2 for n in checks.values())


def _marked(ix, v, decisions):
    names = tuple(v["AUTHOR"])
    if not names or len(names) > 8 or not all(re.fullmatch("[가-힣]{2,5}", k) for k in names):
        return
    for p in decisions["AUTHOR"]["pages"]:
        if p not in (1, 2):
            continue
        for block in ix.by_page.get(p, ())[:20]:
            if (
                block.y > 0.55
                or block.role.startswith("Page-")
                or len(block.text) > 480
                or "\n" not in block.text
                or names[0] not in block.text
            ):
                continue
            seen = Counter(x for r in ix.votes.get(block.uid, {}).values() if (x := _roster(r.text)))
            for (printed, units), n in seen.items():
                if n < 2 or len(names) >= len(printed) or printed[: len(names)] != names:
                    continue
                yield "AUTHOR", "marked_roster_suffix"
                current = {norm(x) for x in v["AFFILIATION"]}
                if (
                    current
                    and p in decisions["AFFILIATION"]["pages"]
                    and units[0] in current
                    and any(
                        u not in current and all(z not in u and u not in z for z in current)
                        for u in units[len(names) :]
                    )
                ):
                    yield "AFFILIATION", "marked_roster_unit"
                roman = v["AUTHOR_EN"]
                if (
                    len(roman) == 1
                    and len(norm(roman[0])) >= 5
                    and any(_parallel(ix, q, norm(roman[0])) for q in decisions["AUTHOR_EN"]["pages"])
                ):
                    yield "AUTHOR_EN", "marked_parallel_line"
                return


def _title(ix, current, pages):
    if not isinstance(current, str) or not 12 <= len(current) <= 330:
        return False
    for p in pages:
        for block in ix.by_page.get(p, ())[:16]:
            if (
                block.y > 0.49
                or block.role not in ("Title", "Section-header")
                or not len(current) < len(block.text) <= len(current) + 67
                or not block.text.startswith(current)
            ):
                continue
            end = block.text[len(current) :].strip()
            if not _QUOTED.fullmatch(end) or not norm(end):
                continue
            if sum(r.key == block.key for r in ix.votes.get(block.uid, {}).values()) >= 2:
                return True
    return False


def check(b, ix, decisions):
    if b.info.get("missing") or b.info.get("upstream_abstain"):
        return {}
    out = {}

    def accept(f, reason):
        row = decisions[f]
        if row["eligible"] and row["pages"] and b.original[f]:
            out[f] = (reason, row["pages"])

    for f, reason in _marked(ix, b.original, decisions):
        accept(f, reason)
    for f in ("TITLE", "TITLE_EN"):
        if _title(ix, b.original[f], decisions[f]["pages"]):
            accept(f, "quoted_title_tail")
    return out
