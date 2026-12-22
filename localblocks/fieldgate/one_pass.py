"""Isolated single-pass postprocessor. The caller owns this article's resident index and decisions."""

from __future__ import annotations

import math

from .risk import short_field
from .recover import augment, recover


def fill(ix, bundle, decisions, gate):
    """Keep the old scores. Attach evidence only to empty previously unsupported fields.
    Return the activated fields in rank order. No I/O, dataset, training labels or external API."""
    if bundle.info.get("upstream_abstain") or bundle.info.get("missing"):
        return []
    proposals = recover(ix, bundle)
    if not proposals:
        return []
    observed = set(bundle.info["observed"])
    proposals = {
        f: u
        for f, u in proposals.items()
        if f in decisions and not decisions[f]["eligible"] and not decisions[f]["send"]
    }
    augment(ix, bundle, proposals)
    minimum = 1 / (1 + math.exp(-gate.threshold))
    for f in proposals:
        current = short_field(bundle, f, [row for row in bundle.local if row.field == f], observed)
        decisions[f].update(
            eligible=current.eligible,
            pages=list(current.pages),
            signals=list(current.reasons),
            locators=list(current.location),
        )
    ranked = sorted(
        (
            f
            for f, row in decisions.items()
            if f in proposals and row["eligible"] and row["score"] >= minimum
        ),
        key=lambda f: -decisions[f]["score"],
    )
    spare = max(0, gate.cap - sum(d["send"] for d in decisions.values()))
    for f in ranked[:spare]:
        decisions[f]["send"] = True
    return ranked


def same_pages_bonus(decisions, ranked, cap):
    """Optional sensitivity scenario. One more field only if it adds no page."""
    if sum(d["send"] for d in decisions.values()) != cap:
        return None
    pages = {p for d in decisions.values() if d["send"] for p in d["pages"]}
    for f in ranked:
        d = decisions[f]
        if not d["send"] and d["eligible"] and d["pages"] and set(d["pages"]) <= pages:
            d["send"] = True
            return f
    return None
