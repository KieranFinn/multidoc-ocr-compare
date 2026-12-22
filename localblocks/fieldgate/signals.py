"""Single-article agreement between readings, boundaries and bylines."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from .candidates.core import norm as _norm
from .candidates.core import seq as _seq

_DIGITS = re.compile(r"\d")

_LATIN = re.compile(r"[a-z]", re.I)

_HANGUL = re.compile(r"[가-힣]")

_POST = re.compile(
    r"(?i)(?:교수|강사|총장|학장|교장|목사|부장|실장|회장|센터장|원장|소장|학감|연구사|연구교수|연구위원|박사|석사|박사과정|석사과정|학위과정|과정생|대학원생|재학|수료|연수생|교육생|구성원|교사|무원|[가-힣]연구원|연구원\s*[,*†]|(?<![a-z])(?:professors?|lecturer|students?|director|ph\.?\s*d\.?|researcher|fellow|candidate)\b)"
)

_POST_END = re.compile(_POST.pattern + r"\s*[).,*†+\]\d ]*$")

_UNIT = re.compile(
    r"(?i)(?:대학교|대학원|연구소|연구원|센터|학부|학교|학과|[가-힣]대학|학회|병원|연구실|대학|대\s+|학원|[가-힣]부\b|university|univ\b|college|department|dept\b|school|institute|hospital|laboratory|faculty|centre|center|academy)"
)

_NUM_START = re.compile(r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})[.)]\s)")

_CHANS = ("pdf", "mineru", "dots", "paddle")


def _bounds(s):
    return sum(
        abs(s.count(a) - s.count(b))
        for a, b in (
            ("(", ")"),
            ("[", "]"),
            ("「", "」"),
            ("『", "』"),
            ("《", "》"),
            ("〈", "〉"),
            ("“", "”"),
        )
    )


def _lead_len(a, b):
    # Most alternatives differ by only a few glyphs. Binary comparisons avoid per-character Python loops.
    hi = min(len(a), len(b))
    if a[:hi] == b[:hi]:
        return hi
    lo = 0
    while hi - lo > 1:
        mid = (hi + lo) // 2
        if a[:mid] == b[:mid]:
            lo = mid
        else:
            hi = mid
    return lo


def _closeness(a, b):
    n = max(1, len(a), len(b))
    i = _lead_len(a, b)
    j = min(_lead_len(a[::-1], b[::-1]), min(len(a), len(b)) - i)
    return i / n, j / n, n - i - j


def _features(row, **kw):
    for k, v in kw.items():
        if v:
            row[k] = v


def _base_support(c, terms):
    # Only spans already attached to the candidate are considered. Work per field stays bounded.
    if not c or not c.spans or not terms:
        return 0, 0, 0, 0
    votes = defaultdict(list)
    seen = defaultdict(set)
    for s in c.spans[:20]:
        origin = s.src
        if origin.channel not in _CHANS or origin.text in seen[origin.channel]:
            continue
        seen[origin.channel].add(origin.text)
        if len(origin.text) > 4096:
            raw = origin.text[max(s.lo - 64, 0) : max(s.lo, 0) + 4096]
        else:
            raw = origin.text
        votes[origin.channel].append(_norm(raw))
    totals = []
    for pieces in votes.values():
        evidence = "".join(pieces)
        totals.append(sum(1 for t in terms[:40] if t and t in evidence) / min(40, len(terms)))
    return max(totals, default=0), sum(v == 1 for v in totals), len(totals), sum(totals)


def _alternatives(row, g, terms, text):
    original = "".join(terms)
    keep = None
    alts = []
    for c in g.choices:
        if "keep" in c.methods:
            keep = c
        else:
            alts.append(c)
    if keep:
        fx = keep.features
        _features(
            row,
            keep_methods=len(keep.methods) - 1,
            keep_support=fx.get("ocr_count", 0) + fx.get("native", 0),
            keep_after_body=fx.get("after_intro", 0),
            keep_stop=fx.get("next_stop", 0),
            keep_footer=fx.get("role") in ("Page-footer", "Page-header", "Footnote"),
            keep_coverage=fx.get("coverage", 0),
            keep_paired=fx.get("paired", 0),
        )
        for ch in _CHANS[1:]:
            if fx.get(ch):
                row["keep_" + ch] = 1
        if terms:
            match, full, channels, mass = _base_support(keep, terms)
            _features(
                row,
                supported=match,
                confirmed_sources=full,
                source_count=channels,
                support_deficit=channels - mass,
                unsupported=int(not match),
            )
    if not alts:
        return
    total = max(1, len(original))
    consensus = competing = small = 0
    coverage = []
    for c in alts:
        opts = [_norm(x) for x in _seq(c.value())]
        other = "".join(opts)
        if not other:
            continue
        fx = c.features
        channels = fx.get("ocr_count", 0) + fx.get("native", 0)
        match, full, _, _ = _base_support(c, opts)
        consensus = max(consensus, full)
        coverage.append(match)
        row["alt_support"] = max(row.get("alt_support", 0), channels)
        row["alt_method_count"] = max(row.get("alt_method_count", 0), len(c.methods))
        direct = "initial" not in c.methods or len(c.methods) > 1
        if direct:
            row["alt_direct"] = 1
        if not original:
            continue
        if other == original:
            row["same_letters"] = 1
            if len(opts) != len(terms):
                row["segmentation"] = 1
            continue
        if full >= 2 and direct:
            competing += 1
        a, z, width = _closeness(original, other)
        small += int(width <= 2)
        outside = int(original in other)
        cropped = int(other in original)
        same_head = original.startswith(other) or other.startswith(original)
        same_tail = original.endswith(other) or other.endswith(original)
        for k, v in (
            ("alt_head", a),
            ("alt_tail", z),
            ("alt_outer", a + z),
            ("alt_extra", (len(other) - len(original)) / total),
            ("alt_trim", (len(original) - len(other)) / total),
            ("alt_missing", len(opts) - len(terms)),
            ("alt_spurious", len(terms) - len(opts)),
            ("alt_kept_items", len(set(opts) & set(terms)) / max(1, len(terms))),
            ("alt_close_width", 1 / (1 + width)),
            ("alt_encloses", outside),
            ("alt_embedded", cropped),
            ("alt_subhead", same_head),
            ("alt_subtail", same_tail),
            ("alt_inner_noise", int(a > 0 and z > 0 and (a + z) > 0.8)),
            ("alt_clipped", int(outside and full > 0)),
            ("alt_credible_cut", int(cropped and full > 0)),
            ("alt_longer", int(len(other) > len(original) and direct)),
            ("alt_native", fx.get("native", 0)),
            ("alt_closed", fx.get("closed", 0)),
            ("alt_digits", abs(fx.get("digits", 0) - len(_DIGITS.findall(text)))),
        ):
            if v > row.get(k, 0):
                row[k] = v
    _features(
        row,
        alt_match=max(coverage, default=0),
        alt_sources=consensus,
        rival_count=competing,
        close_typo=small,
        alt_advantage=max(0, consensus - row.get("confirmed_sources", 0)),
    )


def _credits(row, field, items, local, values):
    authors, roman, units = values["AUTHOR"], values["AUTHOR_EN"], values["AFFILIATION"]
    names = [x for x in authors + roman if len(x) >= 2]
    orgs = sum(bool(_UNIT.search(t)) for t in items)
    _features(
        row,
        post=sum(bool(_POST.search(t)) for t in items),
        post_suffix=sum(bool(_POST_END.search(t)) for t in items),
        unit_mark=orgs,
        linked_author=any(n in o for n in names[:30] for o in units[:30] if n != o),
        units_per_name=len(units) / max(1, len(authors), len(roman)),
        en_absent=bool(authors) and not roman,
    )
    if field != "AFFILIATION":
        limit = 35 if field == "AUTHOR_EN" else 8
        row["over_name"] = sum(len(x) > limit for x in values[field])
        return
    keys = units[:40]
    overlaps = [len(y) - len(x) for x in keys if len(x) >= 5 for y in keys if len(y) > len(x) and x in y]
    kept = set()
    other = set()
    for g in local:
        if g.kind != "relation":
            continue
        for c in g.choices:
            dest = kept if "keep" in c.methods else other
            dest.update(_norm(x) for x in _seq(c.value()) if x)
    _features(
        row,
        subunits=len(overlaps),
        near_duplicate=sum(d <= 5 for d in overlaps),
        excess_units=max(0, len(keys) - max(len(authors), len(roman))),
        unit_name_absent=len(keys) - orgs,
        pair_missing=len(set(keys) - kept) if kept else 0,
        pair_alternative=len(other - set(keys)),
        pair_consensus=len(other & set(keys)),
        ambiguous_role=any(_POST.search(t) and _UNIT.search(t) for t in items),
    )


def _abstract_and_terms(row, f, value, keys, values):
    other = values[f.removesuffix("_EN") if f.endswith("_EN") else f + "_EN"]
    k = "".join(keys)
    peer = "".join(other)
    ratio = len(k) / len(peer) if peer else 0
    _features(
        row,
        parallel_factor=ratio,
        other_content=bool(peer),
        parallel_values=bool(k) and k == peer,
        shared_lexemes=len(set(keys) & set(other)),
    )
    row["han_touches_ko"] = bool(re.search("[一-鿿][가-힣]|[가-힣][一-鿿]", value))
    if f.startswith("KEYWORD"):
        row["term_subcount"] = max(0, len(other) - len(keys))
        row["too_few"] = 0 < len(keys) < 3
        abstract = "".join(values["ABSTRACT_EN" if f.endswith("_EN") else "ABSTRACT"])
        row["term_overlap"] = sum(x in abstract for x in keys) / max(1, len(keys))
    else:
        byline = values["AUTHOR_EN" if f.endswith("_EN") else "AUTHOR"]
        _features(
            row,
            abstract_short=bool(k) and len(k) < 140,
            byline_lead=sum(len(x) > 2 and x in k[:90] for x in byline),
            abstract_length_balance=ratio,
            paragraphs=value.count("\n") + bool(value),
            tail_stop=bool(re.search(r"[\.\?!。…][\"'”’)\]]?\s*$", value)),
            sentences=len(re.findall(r"[.。!?](?:\s|$)", value)),
        )


def _entries(groups, entries, used):
    row = Counter()
    lengths = []
    n = len(entries)
    previous = None
    near = bool({"ref_near_rival", "ref_typo_supported", "ref_typo_supported_rate"} & used)
    for g in groups:
        if not g.choices:
            continue
        fx = g.choices[0].features
        if g.kind == "item_edge" and fx.get("cross_page") and not fx.get("prev_closed"):
            row["ref_open_seam"] += 1
        if g.kind == "order":
            row["ref_moves"] += fx.get("moves", 0)
        elif g.kind == "boundary":
            if fx.get("support", 0) > 1 and len(g.choices) > 1:
                row["ref_disputed_box"] += 1
        if g.kind != "entry":
            continue
        text = entries[g.at]
        lengths.append(len(text))
        if len(text) > 1800:
            text = text[:1100] + "\n" + text[-700:]
        votes = fx.get("votes", 0)
        if "ref_supported" in used or "ref_supported_rate" in used:
            row["ref_supported"] += int(votes > 0)
        row["ref_consensus"] += int(votes >= 2)
        row["ref_minority"] += int(votes <= 1)
        row["ref_weak_confidence"] += int(fx.get("confidence", 1) < 0.5)
        if "ref_unclosed" in used or "ref_unclosed_rate" in used:
            row["ref_unclosed"] += int(not fx.get("terminal"))
        if m := _NUM_START.match(text):
            row["ref_numbered"] += 1
            number = int(m[1] or m[2])
            if previous is not None and number != previous + 1:
                row["ref_number_jump"] += 1
            previous = number
        for c in g.choices[1:]:
            if "entry_reading" not in c.methods:
                continue
            votes2 = c.features.get("ocr_count", 0) + c.features.get("native", 0)
            if not near and votes2 <= votes and "ref_alt_max_votes" not in used:
                continue
            key = _norm(text)
            other = _norm(c.value()[:1800])
            if not key or not other or key == other:
                continue
            row["ref_alt_max_votes"] = max(votes2, row["ref_alt_max_votes"])
            if votes2 > votes:
                row["ref_outvoted"] += 1
            if near:
                head, tail, gap = _closeness(key, other)
                if head + tail > 0.8 and votes2 > votes:
                    row["ref_near_rival"] += 1
                if head > 0.05 and tail > 0.05 and gap <= 3 and votes2 >= 2:
                    row["ref_typo_supported"] += 1
    if lengths:
        total = sum(lengths)
        row["ref_chars"] = total
        row["ref_min"] = min(lengths)
        row["ref_max"] = max(lengths)
        row["ref_avg"] = total / len(lengths)
        row["ref_numbered_fraction"] = row["ref_numbered"] / max(1, n)
        row["ref_spread"] = (row["ref_max"] - row["ref_min"]) / max(1, row["ref_avg"])
        row["ref_last_fraction"] = lengths[-1] / max(1, row["ref_avg"])
        row["ref_max_fraction"] = max(lengths) / max(1, total)
        for k in (
            "ref_supported",
            "ref_consensus",
            "ref_outvoted",
            "ref_weak_confidence",
            "ref_unclosed",
            "ref_typo_supported",
        ):
            if row[k]:
                row[k + "_rate"] = row[k] / n
    return row


def details(bundle, used):
    """Only return the shortlisted signals for a field. No corpus lookups."""
    v = {f: [_norm(s) for s in _seq(x)] for f, x in bundle.original.items() if f != "REFERENCE"}
    local = defaultdict(list)
    for g in bundle.local:
        local[g.field].append(g)
    result = {}
    for f, val in bundle.original.items():
        if f == "REFERENCE":
            row = _entries(local[f], val, used)
        else:
            items = _seq(val)
            keys = v[f]
            raw = " ".join(items)
            row = {}
            _alternatives(row, bundle.groups[f], keys, raw)
            if items:
                hangul = bool(_HANGUL.search(raw))
                _features(
                    row,
                    linguistic_shift=hangul and bool(_LATIN.search(raw)),
                    foreign_ko=hangul and f.endswith("_EN"),
                    word_count=len(raw.split()),
                    whitespace=raw.count(" ") / max(1, len(raw)),
                    normalized_length=sum(map(len, keys)),
                    shortest=min(map(len, keys)),
                )
                if "imbalance" in used:
                    row["imbalance"] = _bounds(raw)
            if f.startswith("AUTHOR") or f == "AFFILIATION":
                _credits(row, f, items, local[f], v)
            elif f.startswith(("ABSTRACT", "KEYWORD")):
                _abstract_and_terms(row, f, raw, keys, v)
            elif f == "PAGES":
                ns = re.findall(r"\d+", raw)
                if len(ns) == 2 and max(map(len, ns)) <= 7:
                    a, b = map(int, ns)
                    series = bundle.info.get("printed_series") or {}
                    _features(
                        row,
                        page_delta=abs(b - a + 1 - bundle.info.get("page_count", 0)),
                        series_support=series.get("support", 0),
                        series_mismatch=bool(
                            series and (series.get("first") != a or series.get("last") != b)
                        ),
                    )
        result[f] = {"bx_" + k: v for k, v in row.items() if k in used and v}
    return result
