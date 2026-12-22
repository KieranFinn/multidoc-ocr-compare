"""Look for discrepancies on already indexed reference pages, never replace any text here."""

from .candidates.agreement import clean


def _interval(stream, value, edge):
    # A repeated frame cannot isolate one reference. Both ends must stay on this page.
    left, right = value[:edge], value[-edge:]
    i = stream.find(left)
    if i < 0 or stream.find(left, i + 1) >= 0:
        return None
    radius = min(58, max(6, len(value) // 3))
    end = i + len(value)
    start = stream.find(right, max(i + edge, end - edge - radius), end + radius)
    if start < 0 or stream.find(right, start + 1, end + radius) >= 0:
        return None
    return stream[i : start + edge]


def conflict(value, lanes):
    """Require a bounded alternative interval and independent channels pointing to it."""
    if not 30 <= len(value) <= 700 or len(lanes) < 2:
        return 0
    direct = sum(value in text for text in lanes.values())
    if direct >= 2:
        return 0
    votes = {}
    edge = min(12, len(value) // 4)
    for ch, text in lanes.items():
        alt = _interval(text, value, edge)
        if alt and alt != value:
            votes.setdefault(alt, []).append(ch)
    for alt, known in votes.items():
        n = len(known)
        if n < 2:
            continue
        if "pdf" in known:
            return 4 if n >= 3 else 2
        return 3
    return 0


def nominations(b, ix, skip=()):
    seen = set()
    out = {}
    skipped = set(skip)
    for g in b.local:
        if g.kind != "entry" or not g.meta.get("uid"):
            continue
        p = g.meta["page"]
        if not p or p not in ix.page_text or g.meta["uid"] not in ix.by_uid:
            continue
        raw = clean(b.original["REFERENCE"][g.at])
        repeated = len(raw) > 32 and raw in seen
        seen.add(raw)
        if p in skipped:
            continue
        rank = conflict(raw, ix.page_text[p])
        if not rank and repeated:
            rank = 1
        if rank:
            out.setdefault(p, []).append((rank, g.at))
    return out


def target(options, prior, shared, *, floor=2, only_gap=True, room=1, cap=3):
    """One prioritized page at most. Never discard a page or score another article."""
    if not prior or len(prior) >= cap:
        return None
    if only_gap and any(rank >= floor for p in prior for rank, j in options.get(p, ())):
        return None
    pool = []
    for p, hits in options.items():
        if p in prior or (p not in shared and room <= 0):
            continue
        ranks = [grade for grade, i in hits if grade >= floor]
        if ranks:
            pool.append((max(ranks), len(ranks), int(p in shared), -p))
    return -max(pool)[-1] if pool else None


def _summary_samples(b):
    for f in ("ABSTRACT", "ABSTRACT_EN"):
        value = clean(b.original[f] or "")
        if len(value) >= 90:
            yield {value[i : i + 24] for i in range(0, min(len(value) - 23, 360), 48)} | {value[-24:]}


def abstract_bridge(b, ix, pages):
    """A long reference may absorb a following abstract across the page break.

    Keep the original editable index. The extra page need not own a separate
    entry: it supplies the OCR evidence for text wrongly attached to that index.
    """
    samples = None
    for g in b.local:
        if g.kind != "entry" or not g.meta.get("uid"):
            continue
        p = g.meta.get("page")
        if p not in pages or p not in ix.page_text:
            continue
        raw = b.original["REFERENCE"][g.at]
        if len(raw) < 160:
            continue
        if samples is None:
            samples = list(_summary_samples(b))
            if not samples:
                return None
        item = clean(raw)
        for anchors in samples:
            overlap = [s for s in anchors if s in item]
            if len(overlap) < 2:
                continue
            for q in (p + 1, p + 2):
                if q in pages or q not in ix.page_text:
                    continue
                if any(
                    not any(a in v for v in ix.page_text[p].values())
                    and sum(a in v for ch, v in ix.page_text[q].items() if ch != "pdf") >= 2
                    for a in overlap
                ):
                    return q
    return None


def extend(b, ix, decisions, before, *, budget, coverage=False):
    """Keep all existing targets. Add only resident pages inside the shared budget."""
    choice = decisions["REFERENCE"]
    if not choice["send"] or not 0 < len(choice["pages"]) < 3:
        return
    shared = {p for r in decisions.values() if r["send"] for p in r["pages"]}

    def include(p, reason):
        if p is None or p in choice["pages"] or p not in b.info["observed"]:
            return
        if len((shared | {p}) - before) > budget:
            return
        choice.setdefault("gate_pages", list(choice["pages"]))
        choice["pages"] = sorted([*choice["pages"], p])
        choice.setdefault("added_pages", []).append(dict(page=p, reason=reason))
        shared.add(p)

    opts = nominations(b, ix, skip=choice["pages"] if coverage else ())
    p = target(
        opts, choice["pages"], shared, floor=3, only_gap=not coverage, room=budget - len(shared - before)
    )
    include(p, "entry_disagreement")
    if len(choice["pages"]) < 3:
        include(abstract_bridge(b, ix, choice["pages"]), "reference_abstract_bridge")
