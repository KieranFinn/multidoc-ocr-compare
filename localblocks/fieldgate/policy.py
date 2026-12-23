"""Conservative one-request additions after the existing 6-field queue has been frozen.

An anchor only nominates a field for review. It carries NO replacement or answer.
Per-article state only, no additional model inference and no extra page fetches.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Limits:
    bonus: int = 1
    page_budget: int = 2
    check_boundaries: bool = True
    overflow: bool = True
    rescue: bool = True
    floor: float = 1.0
    overflow_minimum: float = 0.0
    # Only the efficient profile can open one independent English abstract
    # request on already indexed pages. Custom policies opt in explicitly.
    abstract_pages: int = 0

    def __post_init__(self):
        if (
            self.bonus not in (0, 1)
            or self.page_budget not in (0, 1, 2)
            or self.abstract_pages not in (0, 1, 2, 3)
            or not 0 <= self.floor <= 1
            or not 0 <= self.overflow_minimum <= 1
        ):
            raise ValueError("invalid review limits")


DEFAULT = Limits(overflow_minimum=0.75, abstract_pages=3)


def extend(rows, recovered, added, anchors, *, minimum, cap, limits=DEFAULT):
    """Keep every earlier task and its pages. Add only supported items to a nonempty task."""
    if not 1 <= cap <= 6 or not 0 <= minimum <= 1:
        raise ValueError("invalid base policy")
    original = [k for k, r in rows.items() if r["send"]]
    n = len(original)
    if not n:
        return {}
    known = {p for f in original for p in rows[f]["pages"]}
    pool = []
    for f, r in rows.items():
        if r["send"] or not r["eligible"] or not r["pages"] or f == "REFERENCE":
            continue
        score = r["score"]
        mark = anchors.get(f) if limits.check_boundaries else None
        pages = mark[1] if mark else r["pages"]
        # The pre-existing same-page rescue has priority over all new extras.
        if f in recovered and score >= minimum and set(pages) <= known:
            group, reason = 0, "recovered_on_page"
        elif f in added and limits.rescue and score >= minimum:
            group, reason = 1, added[f]
        elif mark:
            group, reason = 2, mark[0]
        elif limits.overflow and score >= max(minimum, limits.overflow_minimum):
            group, reason = 3, "above_cutoff"
        elif limits.floor < minimum and score >= limits.floor and set(pages) <= known:
            group, reason = 4, "shared_page_margin"
        else:
            continue
        if pages:
            pool.append((group, -score, f, reason, pages))
    extra = set()
    approved = {}
    for group, _, f, reason, pages in sorted(pool, key=lambda row: row[:2]):
        if n >= cap + limits.bonus:
            break
        remaining = set(pages) - known
        if len(extra | remaining) > limits.page_budget:
            continue
        # Discretionary low-score margin can never open an additional page or take two slots.
        if group == 4 and (remaining or approved):
            continue
        extra.update(remaining)
        row = rows[f]
        row.update(send=True, pages=list(pages), review_reason=reason)
        approved[f] = reason
        n += 1
    if limits.check_boundaries:
        for f in original:
            if f not in anchors:
                continue
            reason, pages = anchors[f]
            current = set(rows[f]["pages"])
            # Strict supersets only. Nothing previously available can be taken away.
            if current < set(pages) and len(extra | (set(pages) - known)) <= limits.page_budget:
                rows[f].update(pages=list(pages), evidence_reason=reason)
                extra.update(set(pages) - known)
    return approved
