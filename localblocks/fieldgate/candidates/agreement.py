"""Bounded agreement checks on the pages indexed for the current article."""

from __future__ import annotations

import re
from collections import defaultdict

from .core import norm, seq

_TAG = re.compile(r"</?(?:sub|sup|br|em|strong|b|i)(?: [^>]*)?\s*/?>", re.I)

_MIXED_KEY = re.compile(r"[KkK][Ee][Yy]")
_NUM = re.compile(r"\d+")

_SEP = re.compile(
    r"(?:[KkK][Ee][Yy]\s*[Ww][Oo][Rr][Dd][Ssſ]?|주제[어사]|핵심[어사]|키워드|주요[어사]|색인어|찾아보기)\s*[：:]*"
)

_POSITION = re.compile(
    r"(?i)(?:박사|석사|교수|강사|근무|수료|학위|과정|재직|석박|박사후|재학|소장|연구위원|정교사|박사과정|편집위원|lecturer|professor|student|fellow|director|graduate student|doctoral)"
)

_INSTITUTION = re.compile(
    r"(?i)(?:대학|학과|대학원|연구소|학부|대학병원|대학교|연구원|학회|학교|학전공|국립|학센터|대학원|대학부|교회|재단|department|univ(?:ersity)?|institute|hospital|academy|college|research center|centre|school)"
)

_MARK = re.compile(r"(?:\d+|[†‡*⁰¹²³⁴⁵⁶⁷⁸⁹])\s*$")

_OCR = ("dots", "mineru", "paddle")

_HEADERS = ("Page-header", "Page-footer", "Page-number", "Header", "Footer")

_KEY = {
    "KEYWORD": "KEYWORD_EN",
    "KEYWORD_EN": "KEYWORD",
    "ABSTRACT": "ABSTRACT_EN",
    "ABSTRACT_EN": "ABSTRACT",
    "TITLE": "TITLE_EN",
    "TITLE_EN": "TITLE",
    "AUTHOR": "AUTHOR_EN",
    "AUTHOR_EN": "AUTHOR",
    "JOURNAL": "JOURNAL_EN",
    "JOURNAL_EN": "JOURNAL",
}


def hits(terms, streams):
    if not terms:
        return {}
    return {k: sum(bool(x) and x in t for x in terms) for k, t in streams.items()}


def in_order(items, s):
    start = 0
    for t in items:
        if not t:
            return False
        p = s.find(t, start)
        if p < 0:
            return False
        start = p + len(t)
    return True


def clean(s):
    return norm(_TAG.sub("", s) if "<" in s else s)


_EN_CASE = re.compile("[İıſK]")
_INSTANCE = re.compile(_INSTITUTION.pattern.removeprefix("(?i)"))
_ROLE = re.compile(_POSITION.pattern.removeprefix("(?i)"))


def _in_byline(t):
    if len(t) > 280:
        return False
    if _EN_CASE.search(t):
        return bool(_INSTITUTION.search(t) or _POSITION.search(t))
    low = t.lower()
    return bool(_INSTANCE.search(low) or _ROLE.search(low))


def _readings(resident, used, n, by_page=None):
    words = defaultdict(list)
    margins = defaultdict(list)
    terms = defaultdict(list)
    units = defaultdict(list)
    labels = any(k.startswith("label_") for k in used)
    unit_votes = any(k in used for k in ("byline_best", "byline_full"))
    native_count = 0
    for p, pg in sorted(resident.items()):
        observed = "blocks" in pg
        lines = defaultdict(list)
        native = [r["text"] for r in pg.get("rows", ()) if r.get("text")]
        if native:
            lines["pdf"] = native
            native_count += 1
        for b in pg["blocks" if observed else "unified"]:
            peripheral = b.get("kind" if observed else "type") in _HEADERS
            readings = (
                b.get("votes", ())
                if observed
                else ((q["ch"], q.get("text")) for q in b.get("readings", ()))
            )
            for ch, text in readings:
                if text and ch in _OCR:
                    (margins if peripheral else lines)[ch].append(text)
        for ch, v in lines.items():
            raw = " ".join(v)
            if not raw:
                continue
            # A space separates readings. Reuse normalized blocks already in the article cache.
            if "<" not in raw:
                words[ch].append("".join(map(norm, v)))
            elif not _TAG.search(raw):
                words[ch].append("".join(map(norm, v)))
            else:
                words[ch].append(clean(raw))
            if by_page is not None:
                by_page.setdefault(p, {})[ch] = words[ch][-1]
            if p <= 2:
                margins[ch].extend((raw[:290], raw[-190:]))
            if p > 2 and p < n - 2:
                continue
            if labels and (
                "주제" in raw
                or "핵심" in raw
                or "주요" in raw
                or "색인어" in raw
                or "키워드" in raw
                or "찾아보기" in raw
                or "key" in raw
                or "Key" in raw
                or "KEY" in raw
                or _MIXED_KEY.search(raw)
            ):
                for mark in _SEP.finditer(raw):
                    terms[ch].append(clean(raw[mark.end() : mark.end() + 410]))
            if unit_votes or (ch == "pdf" and "byline_native" in used):
                units[ch].extend(clean(t) for t in v if _in_byline(t))
    body = {ch: "|".join(v) for ch, v in words.items()}
    sides = {ch: "|".join(clean(t) for t in v) for ch, v in margins.items()}
    near = {ch: "|".join(x) for ch, x in terms.items()}
    credits = {ch: "|".join(x) for ch, x in units.items()}
    return body, sides, near, credits, native_count


def _entries(values, streams, used):
    if not values:
        return {}
    n = len(values)
    covered = [0] * n
    counts = []
    ordered = []
    native = 0
    gaps = internal = 0
    terms = [clean(t) for t in values]
    for ch, text in streams.items():
        last = adjacent = total = side = excess = 0
        for i, k in enumerate(terms):
            if not k:
                continue
            p = text.find(k)
            if p < 0:
                if len(k) > 30 and k[:13] in text and k[-13:] in text:
                    side += 1
                continue
            if last and p - last > 70:
                excess += 1
            covered[i] += 1
            total += 1
            if p == last and last:
                adjacent += 1
            last = p + len(k)
        gaps = max(gaps, excess)
        internal = max(internal, side)
        if ch == "pdf":
            native = total
        counts.append(total)
        ordered.append(adjacent)
    return dict(
        ref_gaps=gaps,
        ref_internal=internal,
        ref_native=native / n,
        ref_matched=max(counts, default=0) / n,
        ref_all=counts.count(n),
        ref_low=min(covered),
        ref_none=covered.count(0),
        ref_onlyone=covered.count(1),
        ref_three=sum(v >= 3 for v in covered) / n,
        ref_adjacent=max(ordered, default=0) / n,
        ref_unseen=covered.count(0) / n,
        ref_agreement=sum(covered) / n,
    )


def _scores(row, terms, lanes, k):
    nums = hits(terms, lanes)
    n = len(terms)
    row[k + "_full"] = sum(v == n for v in nums.values())
    row[k + "_best"] = max(nums.values(), default=0) / n
    row[k + "_native"] = nums.get("pdf", 0) / n


def _matches(row, keys, pool, used):
    n = len(keys)
    joined = "".join(keys)
    votes = [0] * n
    complete = ordered = consecutive = mass = 0
    best = 0
    for ch, t in pool.items():
        count = 0
        for i, k in enumerate(keys):
            if k and k in t:
                votes[i] += 1
                count += 1
            elif not k:
                votes[i] += 1
        if ch == "pdf":
            row["native"] = count / n
        if count == n:
            complete += 1
            if n == 1 or joined in t:
                consecutive += 1
            if n == 1 or in_order(keys, t):
                ordered += 1
        mass += count
        best = max(count, best)
    row.update(
        contrast=max(votes) - min(votes),
        native_only=int(row.get("native") == 1 and complete == 1),
        full=complete,
        ordered=ordered,
        consecutive=consecutive,
        joined_gap=ordered - consecutive,
        one=votes.count(1),
        miss=votes.count(0),
        weakest=min(votes),
        avg=mass / n,
        sources=len(pool),
        strongest=best / n,
        ocr_full=complete - int(row.get("native", 0) == 1),
    )
    if len(joined) > 17 and {"head", "tail", "pair", "edge_only", "head_native", "tail_native"} & used:
        first, last = joined[:14], joined[-14:]
        paired = sum(first in s and last in s for s in pool.values())
        row.update(
            head=sum(first in s for s in pool.values()),
            tail=sum(last in s for s in pool.values()),
            pair=paired,
            head_native=int(first in pool.get("pdf", "")),
            tail_native=int(last in pool.get("pdf", "")),
            edge_only=paired - consecutive,
        )
    if len(joined) >= 110:
        probes = [joined[i : i + 14] for i in (j * (len(joined) - 14) // 11 for j in range(12))]
        if {"window", "windows_complete", "window_avg"} & used:
            counts = hits(probes, pool)
            row.update(
                native_window=counts.get("pdf", 0) / 12,
                window=max(counts.values(), default=0) / 12,
                window_avg=sum(counts.values()) / 12,
                windows_complete=sum(v == 12 for v in counts.values()),
            )
        elif "native_window" in used:
            row["native_window"] = sum(k in pool.get("pdf", "") for k in probes) / 12
    return joined


def support(original, info, resident, used, by_page=None):
    """No output text, identifiers, scores or model decisions are consumed here."""
    bodies, margins, near, units, count = _readings(resident, used, info["page_count"], by_page)
    mixed = {k: "|".join((margins.get(k, ""), bodies.get(k, ""))) for k in margins.keys() | bodies.keys()}
    groups = {k: [clean(t) for t in seq(v)] for k, v in original.items() if k != "REFERENCE"}
    out = {}
    for f, v in original.items():
        row = {}
        if f == "REFERENCE":
            row = _entries(v, bodies, used)
        elif groups[f]:
            marks = f in ("JOURNAL", "JOURNAL_EN", "VOLUME", "ISSUE", "YEAR", "PAGES")
            terms = groups[f][:64]
            text = " ".join(seq(v))
            joined = _matches(row, terms, mixed if marks else bodies, used)
            if _EN_CASE.search(text):
                role, unit, literal = _POSITION, _INSTITUTION, text
            else:
                role, unit, literal = _ROLE, _INSTANCE, text.lower()
            row.update(
                native_pages=count,
                contains_job=int(bool(role.search(literal))),
                terminal_mark=int(bool(_MARK.search(text))),
                unit_mentions=len(unit.findall(literal)),
            )
            if "parts_with_digits" in used:
                row["parts_with_digits"] = sum(bool(_NUM.search(t)) for t in seq(v))
            if f in _KEY and groups[_KEY[f]]:
                other = groups[_KEY[f]]
                row.update(
                    ratio=len(joined) / max(1, sum(map(len, other))),
                    another_size=len(other),
                    other_count_gap=abs(len(other) - len(terms)),
                    same=int(terms == other),
                    both_overlap=len(set(terms) & set(other)) / len(terms),
                )
            if marks:
                row.update(
                    margin_count=sum(joined in s for s in margins.values()),
                    repeat_margin=max((s.count(joined) for s in margins.values()), default=0)
                    if joined
                    else 0,
                    margin_native=int(joined in margins.get("pdf", "")),
                )
            if f.startswith("KEYWORD") and near:
                _scores(row, terms, near, "label")
            if (f.startswith("AUTHOR") or f == "AFFILIATION") and units:
                _scores(row, terms, units, "byline")
        out[f] = {"ox_" + k: x for k, x in row.items() if x and k in used}
    return out
