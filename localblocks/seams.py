"""Check line junctions lost in flattened text. Compare visible marks, not just letters."""

import re
from copy import deepcopy

from .anchors import locate
from .regions import letters, page_view


def break_evidence(page, a, b):
    overlap = {v["uid"] for v in a.proof.values()} & {v["uid"] for v in b.proof.values()}
    if not overlap:
        return {}
    left = re.sub(r"\s", "", a.value)[-2:]
    right = re.sub(r"\s", "", b.value)[:2]
    votes = {}
    for uid in sorted(overlap):
        for ch, s in page.blocks[uid]["votes"]:
            pattern = (
                r"\s*".join(map(re.escape, left)) + r"(\s*)" + r"\s*".join(map(re.escape, right))
            )
            obs = list(re.finditer(pattern, s))
            if len(obs) == 1:
                votes[ch] = dict(
                    space=bool(obs[0][1]), newline="\n" in obs[0][1], text=obs[0][0], uid=uid
                )
    return votes


def recover(doc, base):
    old = base.get("title") or {}
    val = old.get("value")
    if not val or old.get("page") not in (1, 2):
        return
    page = page_view(doc, old["page"])
    rows = locate(page, val, coverage=0.33)
    if len(rows) < 2 or not all(r.head for r in rows):
        return
    if letters(val) != "".join(r.key for r in rows):
        return
    inds = [i for i, c in enumerate(val) if c.isalnum()]
    if len(inds) != len(letters(val)):
        return
    positions = []
    for i, (a, b) in enumerate(zip(rows, rows[1:])):
        idx = sum(len(r.key) for r in rows[: i + 1])
        if idx >= len(inds) or idx < 1 or not 0.7 < (b.y - a.y) / a.pt < 2.35:
            continue
        start, stop = inds[idx - 1] + 1, inds[idx]
        join = val[start:stop]
        votes = break_evidence(page, a, b)
        if sum(v["space"] for v in votes.values()) < 2:
            continue
        parts = None
        if not join and a.value[-1].isalnum() and b.value[0].isalnum():
            parts = " "
        else:
            for left, right in [("‘", "’"), ("“", "”"), ("「", "」"), ("『", "』")]:
                if val.count(right) != val.count(left) + 1 or not b.value.startswith(left):
                    continue
                if right not in b.value or left in join:
                    continue
                # Keep punctuation already present on either side of the physical break.
                seam = re.match(r"^[^a-zA-Z0-9가-힣]*", b.value)[0]
                if seam[1:] and not join.endswith(seam[1:]):
                    continue
                parts = join[: len(join) - len(seam) + 1] + seam
        if parts is not None and parts != join:
            positions.append(dict(start=start, end=stop, before=join, after=parts, votes=votes))
    if not positions:
        return
    new = val
    for v in reversed(positions):
        new = new[: v["start"]] + v["after"] + new[v["end"] :]
    if letters(new) != letters(val):
        return
    after = deepcopy(old)
    after["value"] = new
    after.setdefault("evidence", {})["printed_seams"] = positions
    return dict(
        before=old,
        after=after,
        reason="printed_junction",
        switch="title_seams",
        evidence=dict(page=page.number, rows=[r.evidence() for r in rows], changes=positions),
    )
