"""Field-level screening. Only current-article in-memory data can enter these rows."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from .candidates import FIELDS

REF = "REFERENCE"
ACTIONS = ("outside", "trim", "continue", "split")
NUMERAL = re.compile(r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})[.)]\s)")
UNIT_MARKER = re.compile(r"(?i)@|https?://|corresponding|교신|연락처|이메일|\d{2,4}-\d{3,4}-\d{4}")
ROLE_END = re.compile(
    r"(?i)(?:교수|연구원|선임연구위원|박사|석사|박사과정|대학원생|professor|student)\s*[.,*†]*$"
)
META_NOISE = re.compile(
    r"(?i)abstract|keywords?|received|accepted|초록|요약|핵심어|주제어|게재|투고|논문접수"
)
VALUE_SIGNALS = (
    "confidence",
    "length",
    "items",
    "ocr_count",
    "native",
    "aligned",
    "witnesses",
    "hangul",
    "han",
    "latin",
    "digits",
    "dirty",
    "punct",
    "unmatched",
    "terminal",
    "marks",
    "markers",
    "votes",
    "height",
    "width",
    "pt",
    "y",
    "prev_stop",
    "next_stop",
    "has_markup",
    "label",
    "closed",
    "cross_page",
    "pieces",
    "same_edges",
    "continuation",
    "via_initial",
    "prefix_equal",
    "suffix_equal",
    "unit_agreement",
    "delta",
    "removed",
    "other_number_label",
    "contact_lead",
    "has_table",
    "parallel_identical_latin",
)
TAGS = (
    "date_notice",
    "endmatter",
    "duplicate",
    "cross_page",
    "cross_column",
    "profile_band",
    "already_joined",
)


@dataclass(slots=True)
class Focus:
    field: str
    row: dict
    pages: tuple
    reasons: tuple
    eligible: bool
    location: tuple = ()


def common(bundle, f):
    return {
        "field_" + f: 1,
        "english": int(f.endswith("_EN")),
        "is_list": int(isinstance(bundle.original[f], list)),
        "missing_original": int(not bundle.original[f]),
        "no_native": int(not bundle.info["rows"]),
        "pages": bundle.info["page_count"],
    }


def short_field(bundle, f, locals_, available):
    g = bundle.groups[f]
    original = bundle.original[f]
    row = common(bundle, f)
    page_votes = Counter()
    reasons = []
    size = len(g.choices)
    row["choices"] = size
    row["role_warning"] = int(bool(g.meta.get("check_role")))
    if row["role_warning"]:
        reasons.append("role_warning")
    if not original and size:
        reasons.append("proposed_fill")
    if size > 1:
        reasons.append("competing_values")
    row["alternatives"] = max(0, size - int(bool(original)))
    if f in ("AUTHOR", "AUTHOR_EN", "AFFILIATION"):
        row.update(
            mark_conflict=int(bool(bundle.info.get("mark_conflict"))),
            names=len(bundle.original["AUTHOR"]),
            roman=len(bundle.original["AUTHOR_EN"]),
            units=len(bundle.original["AFFILIATION"]),
        )
        row["count_gap"] = abs(row["names"] - row["roman"])
    if f.startswith("KEYWORD"):
        row["terms_gap"] = abs(len(bundle.original["KEYWORD"]) - len(bundle.original["KEYWORD_EN"]))
    if original and f in ("AUTHOR", "AUTHOR_EN", "AFFILIATION", "KEYWORD", "KEYWORD_EN"):
        row["repeat"] = len(original) - len(set(original))
        row["max_item"] = max(map(len, original))
        row["item_contact"] = int(any(UNIT_MARKER.search(v) for v in original))
        row["item_post"] = sum(bool(ROLE_END.search(v)) for v in original)
        if row["item_contact"]:
            reasons.append("contact")
    if original and f.startswith(("TITLE", "ABSTRACT", "KEYWORD")):
        row["marker_text"] = int(
            bool(META_NOISE.search(str(original)[:80]) or META_NOISE.search(str(original)[-100:]))
        )
    for c in g.choices:
        keep = "keep" in c.methods
        tag = "base_" if keep else "option_"
        for k in VALUE_SIGNALS:
            x = c.features.get(k)
            if isinstance(x, (int, float)):
                label = tag + k
                if label not in row or x > row[label]:
                    row[label] = x
        # Method names come from the generator, not from raw document text.
        for m in c.methods:
            if not keep:
                row["via_" + m] = 1
        for p in {s.src.page for s in c.spans}:
            if p in available:
                page_votes[p] += 3 if not keep else 2
    if original:
        base_size = row.get("base_length", 0)
        if base_size:
            row["fraction_latin"] = row.get("base_latin", 0) / base_size
            if "option_length" in row:
                row["length_ratio"] = row["option_length"] / base_size
                row["items_delta"] = row["option_items"] - row.get("base_items", 0)
        if g.choices:
            row["weak_locator"] = int(not g.choices[0].spans)
    if f.startswith("ABSTRACT"):
        row["glyphs"] = sum(v.kind == "glyph" for v in locals_)
        row["open_edges"] = sum(v.kind == "edge" and len(v.choices) > 1 for v in locals_)
        if row["glyphs"]:
            reasons.append("letter_variants")
        if row["open_edges"]:
            reasons.append("edge")
    if f == "AFFILIATION":
        sg = [v for v in locals_ if v.kind == "relation"]
        row["no_link"] = sum(not v.choices for v in sg)
        row["multiple_links"] = sum(len(v.choices) > 1 for v in sg)
        if row["no_link"]:
            reasons.append("missing_link")
    if not page_votes and original and 1 in available:
        if f.endswith("_EN") and f != "JOURNAL_EN":
            page_votes[bundle.info["page_count"]] += 1
        page_votes[1] += 1
    # Follow actual candidate pages. For mastheads a repeated heading on later
    # pages is usually less informative than the page where it was announced.
    ordered = sorted(page_votes, key=lambda p: (-page_votes[p], p))
    if f in ("JOURNAL", "JOURNAL_EN", "YEAR", "VOLUME", "ISSUE", "PAGES") and 1 in page_votes:
        ordered = [1] + [p for p in ordered if p != 1]
    take = 2 if f.startswith(("ABSTRACT", "KEYWORD", "TITLE")) or f in ("AFFILIATION", "PAGES") else 1
    pages = tuple(p for p in ordered if p in available)[:take]
    if not reasons:
        reasons.append("context_only")
    return Focus(f, row, pages, tuple(reasons), bool(size and pages))


def ordinal(v):
    m = NUMERAL.match(v)
    return int(m[1] or m[2]) if m else None


def bibliography(bundle, groups, available):
    # The reference list itself never enters the model as one text. Counts are
    # computed during one pass over existing local decisions, including gaps.
    counter = Counter()
    evidence = Counter()
    candidates = []
    reason = set()
    entries = bundle.original[REF]
    previous = None
    n = len(entries)
    for g in groups:
        kind = g.kind
        page = g.meta.get("page")
        count = len(g.choices)
        if kind == "entry":
            counter["entry_variants"] += int(count > 1)
            if page in available:
                evidence[page] += 1 + int(count > 1)
            raw = entries[g.at]
            counter["entry_markup"] += int("<" in raw or "\x02" in raw)
            counter["entry_long"] += int(len(raw) > 400)
            no = ordinal(raw)
            if no is not None:
                counter["numbered"] += 1
                if previous and no == previous[0] + 2:
                    counter["number_hole"] += 1
                    candidates.append((95, "missing_number", (previous[1], page), g.at))
                previous = (no, page)
            else:
                previous = None
        elif kind == "item_edge":
            risk = g.meta.get("risk")
            if g.choices:
                feat = g.choices[0].features
                for label in TAGS:
                    counter[label] += int(bool(feat.get(label)))
            if risk:
                counter["risks"] += 1
                counter["kind_" + risk] += 1
                candidates.append(
                    (
                        90 if risk not in ("similar_entry", "duplicate") else 75,
                        "suspect_entry",
                        (page,),
                        g.at,
                    )
                )
            for c in g.choices[1:]:
                act = c.value()
                if act in ACTIONS:
                    counter["can_" + act] += 1
                    if not risk:
                        candidates.append((68, "entry_edge", (page,), g.at))
        elif kind == "order":
            counter["order_choices"] += int(count > 1)
            reason.add("sequence")
        elif kind == "insert":
            counter["insert"] += 1
            candidates.append((92, "insert", (page,), g.at))
        elif kind == "boundary":
            counter["competing_rows"] += int(count > 1)
            if count > 1 and page in available:
                evidence[page] += 1
    ref = bundle.info["reference"]
    row = common(bundle, REF)
    row["entries"] = n
    row["eligible_blocks"] = ref.get("eligible_blocks", 0)
    row["region_pages"] = len(ref.get("region_pages", ()))
    row["line_starts"] = ref.get("new_starts", 0)
    row["ref_rows"] = ref.get("examined", 0)
    row["unlocated"] = ref.get("unlocated", 0)
    row.update(counter)
    row["ref_variant_rate"] = counter["entry_variants"] / max(1, n)
    row["ref_competition_rate"] = counter["competing_rows"] / max(1, row["ref_rows"])
    row["ref_extent"] = row["ref_rows"] / max(1, n)
    row["explicit_risk"] = int(bool(candidates))
    row["alternatives"] = int(bool(candidates or counter["entry_variants"] or counter["order_choices"]))
    priority = []
    for weight, why, where, index in sorted(candidates, key=lambda x: (-x[0], x[3])):
        reason.add(why)
        for page in where:
            if page in available and page not in priority:
                priority.append(page)
    if not priority:
        priority = sorted(evidence, key=lambda p: (-evidence[p], -p))[:1]
        if counter["entry_variants"]:
            reason.add("entry_variants")
    chosen = tuple(sorted(priority[:2]))
    slots = tuple(sorted({i for _, _, ps, i in candidates if any(p in chosen for p in ps)}))
    return Focus(REF, row, chosen, tuple(sorted(reason or {"context_only"})), bool(chosen), slots)


def describe(bundle):
    """Return 16 model rows and bounded view requests; no labels, file reads or images."""
    if tuple(bundle.groups) != tuple(FIELDS):
        raise ValueError("missing or wrongly ordered fields")
    available = set(bundle.info["observed"])
    local = defaultdict(list)
    for g in bundle.local:
        local[g.field].append(g)
    rows = [short_field(bundle, f, local[f], available) for f in FIELDS[:-1]]
    rows.append(bibliography(bundle, local[REF], available))
    if bundle.info.get("missing") or bundle.info.get("upstream_abstain"):
        for t in rows:
            t.eligible = False
    return rows
