"""OCR-only views for gated fields. Never read files or run an OCR engine."""

from __future__ import annotations

import math
from typing import Any

from .candidates.core import norm

CHANNELS = ("mineru", "dots", "paddle")


def page_view(number: int, document: dict, pages: dict) -> dict[str, Any]:
    observed = document.get("pages", {})
    raw = observed.get(str(number)) or observed.get(number)
    if not raw:
        raw = pages.get(number) or pages.get(str(number))
    if not raw or raw.get("page") != number:
        raise ValueError("resident page absent or mismatched")
    native = "blocks" in raw
    width, height = (raw["width"], raw["height"]) if native else (raw["w"], raw["h"])
    if width <= 0 or height <= 0:
        raise ValueError("invalid page bounds")
    view = []
    seen = set()
    for b in raw["blocks" if native else "unified"]:
        uid = b["uid"]
        if uid in seen:
            raise ValueError("repeated block")
        seen.add(uid)
        box = [
            round(a / bound, 6) for a, bound in zip(b["box"], (width, height, width, height), strict=True)
        ]
        if any(not math.isfinite(s) for s in box) or box[0] >= box[2] or box[1] >= box[3]:
            box = None
        pairs = b.get("votes", ()) if native else [(q["ch"], q.get("text")) for q in b["readings"]]
        txt = {}
        for ch, text in pairs:
            if ch in CHANNELS and text:
                txt[ch] = text.replace("\x00", " ").strip()
        view.append(
            dict(
                uid=uid,
                role=b.get("kind" if native else "type"),
                box=box,
                readings={ch: txt[ch] for ch in CHANNELS if txt.get(ch)},
            )
        )
    view.sort(key=lambda item: ((item["box"] or [2, 2])[1], (item["box"] or [2, 2])[0], item["uid"]))
    return dict(page=number, blocks=view)


def requests(bundle, decisions, document, pages):
    """Read each requested resident page once and share it between same-page fields."""
    fields = {f: d for f, d in decisions.items() if d["send"]}
    union = sorted({p for d in fields.values() for p in d["pages"]})
    if any(p not in bundle.info["observed"] for p in union):
        raise ValueError("outside index")
    views = {p: page_view(p, document, pages) for p in union}
    # Numeric handles point to existing bibliography positions, not gold indices.
    groups = [g for g in bundle.local if g.kind == "entry"] if "REFERENCE" in fields else []
    entries = [
        dict(
            index=g.at,
            page=g.meta.get("page"),
            uid=g.meta.get("uid"),
            text=bundle.original["REFERENCE"][g.at],
        )
        for g in groups
        if g.meta.get("page") in fields["REFERENCE"]["pages"]
    ]
    tasks = {
        f: dict(pages=d["pages"], current=entries if f == "REFERENCE" else bundle.original[f])
        for f, d in fields.items()
    }
    if "AFFILIATION" in tasks:
        # Read-only ordering for relation evidence. AUTHOR can only change
        # if it independently passed the classifier and its own checks.
        tasks["AFFILIATION"]["authors"] = list(bundle.original["AUTHOR"])
    return dict(tasks=tasks, views=views)


def extend_reference_window(bundle, decisions):
    """Add a bounded number of resident pages *after* classification.

    A carried row may be anchored on either side of a page break. Preserve
    model pages and record why any extra page was included. Nothing here
    changes eligibility, ranking or which fields may be edited.
    """
    choice = decisions["REFERENCE"]
    if not choice["send"]:
        return
    focus = set(choice["pages"])
    available = set(bundle.info["observed"]) - focus
    extra = {}

    def suggest(number, priority, reason):
        if number in available and (number not in extra or priority > extra[number][0]):
            extra[number] = (priority, reason)

    titles = [norm(bundle.original[f]) for f in ("JOURNAL", "JOURNAL_EN")]
    titles = [v for v in titles if len(v) >= 4]
    last = None
    for g in bundle.local:
        if g.kind != "item_edge" or not g.choices:
            continue
        previous, last = last, g.meta.get("page")
        p = last
        if not p or not {p - 1, p, p + 1}.intersection(focus):
            continue
        row = bundle.original["REFERENCE"][g.at]
        fault = g.meta.get("risk")
        edge = g.choices[0].features
        if "\ufffd" in row:
            suggest(p, 90, "unreadable_glyph")
        if p in focus:
            if fault == "translation_heading":
                suggest(p + 1, 85, "heading_break")
            if fault == "overlap_abstract":
                suggest(p - 1, 85, "abstract_start")
            # Printed running titles can interrupt a row after an OCR page join.
            if titles and ("\n" in row or any(norm(row[:100]).startswith(v) for v in titles)):
                words = norm(row)
                if any(t in words and len(words) >= len(t) + 12 for t in titles):
                    suggest(p + 1, 80, "embedded_title")
                    if previous == p + 1:
                        suggest(previous + 1, 75, "reversed_anchor")
        if edge.get("cross_page") and not edge.get("prev_closed"):
            if p in focus:
                suggest(p - 1 if not previous or previous < p else p + 1, 50, "open_edge")
            elif p - 1 in focus:
                suggest(p, 50, "open_edge")

    if extra:
        chosen = sorted(extra, key=lambda p: (-extra[p][0], p))[: 3 - len(focus)]
        choice["gate_pages"] = choice["pages"]
        choice["pages"] = sorted(focus.union(chosen))
        choice["added_pages"] = [dict(page=p, reason=extra[p][1]) for p in chosen]
