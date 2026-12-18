"""An OCR byline sometimes has correct positional marks and wrong assigned names.
Only rebind a whole printed row when a second, complete byline confirms its order.
"""

import re
from copy import deepcopy

from .credits import KOREAN, attach_roster
from .regions import letters, page_view
from .units import canon

CHUNK = re.compile(r"([가-힣]{2,5})([*†‡]+)")
SEP = re.compile("[·⋅ㆍ∙․•,]")


def proposed_order(line, names):
    compact = canon(line.raw).replace(" ", "")
    pieces = [CHUNK.fullmatch(k) for k in SEP.split(compact)]
    if len(pieces) != len(names) or not all(pieces):
        return
    printed = [x[1] for x in pieces]
    tags = [x[2] for x in pieces]
    if len(set(tags)) != len(tags) or printed == names:
        return
    if len(names) == 1:
        if not (
            len(names[0]) == 2
            and len(printed[0]) == 3
            and printed[0].endswith(names[0])
            and re.search(r"[가-힣]\s+[가-힣]\s+[가-힣]", line.raw)
        ):
            return
    elif sorted(printed) != sorted(names):
        return
    return printed, tags


def recover(doc, meta, frames):
    authors = meta.get("authors") or []
    if not authors or any(a.get("role") or a.get("affiliation") or a.get("roman") for a in authors):
        return
    names = [letters(a.get("name")) for a in authors]
    if any(not KOREAN.fullmatch(n) for n in names):
        return
    if len(names) == 1 and len(names[0]) != 2:
        return
    evidence = {(a.get("evidence") or {}).get("line", "") for a in authors}
    if len(evidence) != 1 or not next(iter(evidence)):
        return
    old = canon(next(iter(evidence))).replace(" ", "")
    page = page_view(doc, 1)
    sources = [
        r
        for r in page.lines
        if not r.bad
        and len(r.proof) >= 2
        and r.y < page.height * 0.65
        and canon(r.raw).replace(" ", "") == old
    ]
    if len(sources) != 1:
        return
    line = sources[0]
    candidate = proposed_order(line, names)
    if not candidate:
        return
    order, marks = candidate
    new = deepcopy(authors)
    for a, name, marker in zip(new, order, marks):
        if a.get("markers") and "".join(a["markers"]) != marker:
            return
        a["name"] = name
        a["markers"] = list(marker)
        a.setdefault("evidence", {})["printed_assignment"] = dict(
            row=line.id, from_name=names[order.index(name)]
        )
    linked, _ = attach_roster({**meta, "authors": new}, frames, doc)
    if not linked:
        return
    ev = linked["evidence"]
    if ev["mapping"] != list(range(len(names))) or any(max(r) < 4 for r in ev["compatibility"]):
        return
    linked.update(before=authors, reason="verified_slot_order", switch="paired_order")
    ev["rows"] = [line.evidence()]
    return linked
