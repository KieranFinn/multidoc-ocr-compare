"""Locate an already read caption on its own lines before using its neighbours."""

import re

from .observation import overlap
from .regions import UNIT, Frame, letters, page_view


def local_votes(page,rows,expected,normalize=letters):
    """Exact coverage in the OCR members linked to these PDF lines.
    Collect each member once in physical reading order. A merged group
    cannot lend its other, unrelated members to this region.
    """
    votes={}
    if not rows or not expected:return votes
    for channel in sorted(set.intersection(*(set(r.proof)for r in rows))):
        seen=set();parts=[]
        for row in rows:
            claim=row.proof[channel];key=(claim["uid"],claim["part"])
            if key in seen:continue
            seen.add(key)
            block=page.blocks[key[0]]
            area=block.get("parts",{}).get(channel)
            if area:
                item=next((s for s in area if s["part"]==key[1]),None)
                if not item:break
                value=item["text"]
            else:
                value=next((s for ch,s in block["votes"] if ch==channel),None)
                if not value:break
            parts.append(dict(uid=key[0],part=key[1],box=claim["member_box"],text=value))
        else:
            if "".join(normalize(p["text"])for p in parts)==expected:
                votes[channel]=parts
    return votes


def support(page, row, text):
    """Votes at the same location; neither the preferred OCR reading nor a global word search counts."""
    word = letters(text)
    if not word:
        return {}
    found = {}
    for channel, proof in row.proof.items():
        if proof["whole"] and word in letters(row.raw):
            found[channel] = proof["uid"]
    for uid, b in page.blocks.items():
        if overlap(row.original["core"], b["box"]) < 0.35:
            continue
        for channel, value in b["votes"]:
            if channel not in found and word in letters(value):
                found[channel] = uid
    return found


def aligned_column(page, origin):
    """Select a lane only if a gap physically separates two page-width columns."""
    if origin.end < page.width * 0.49 and any(
        x.x > page.width * 0.51 and abs(x.y - origin.y) < 2 * origin.pt for x in page.lines
    ):
        return [x for x in page.lines if x.mid < page.width * 0.5]
    if origin.x > page.width * 0.51 and any(
        x.end < page.width * 0.49 and abs(x.y - origin.y) < 2 * origin.pt for x in page.lines
    ):
        return [x for x in page.lines if x.mid > page.width * 0.5]
    return page.lines


def under(page, rows):
    last = rows[-1]
    after = [
        x for x in aligned_column(page, rows[0]) if x.y - last.y > 0.53 * last.pt and len(x.key) > 1
    ]
    if not after or (after[0].y - last.y) > 6 * last.pt:
        return ()
    credit = []
    for r in after[:12]:
        if r.bad or len(r.key) > 85 and not UNIT.search(r.value):
            break
        if credit and r.y - credit[-1].y > 4 * max(credit[-1].pt, r.pt):
            break
        credit.append(r)
    return tuple(credit)


def locate(page, title, coverage=0.56):
    """Find the complete heading, including one-letter lines, columns and embedded numbers.
    The returned anchor proves location only. It never authorizes a change of the title.
    """
    target = letters(title)
    if len(target) < 12 or page.rotation:
        return ()
    matches = []
    for i, start in enumerate(page.lines):
        if start.y > 0.70 * page.height:
            break
        if start.bad or not target.startswith(start.key) or len(start.key) < 2:
            continue
        buf = ""
        rows = []
        lane = aligned_column(page, start)
        offset = i if lane is page.lines else lane.index(start)
        for r in lane[offset : offset + 12]:
            if r.bad or r.margin >= 2:
                break
            if rows and (
                r.y - rows[-1].y > 3.3 * start.pt or r.pt < 0.52 * start.pt or r.pt > 1.35 * start.pt
            ):
                break
            rows.append(r)
            buf += r.key
            if buf == target:
                if sum(len(x.key) for x in rows if len(x.proof) >= 2) >= coverage * len(
                    target
                ) and all(len(x.proof) >= 1 for x in rows):
                    matches.append(tuple(rows))
                break
            if not target.startswith(buf):
                break
    return matches[0] if len(matches) == 1 else ()


def latin_credit(credit, names):
    while credit and credit[0].key.isdecimal() and credit[0].value.endswith((")", "）")):
        credit = credit[1:]
    if not credit:
        return ()
    if credit[0].lang == "ko":
        if "".join(sorted(names, key=lambda n: credit[0].key.find(n))) != re.sub(
            "[^가-힣]", "", credit[0].value
        ):
            return ()
        credit = credit[1:]
    if not credit or credit[0].lang != "lat" or len(credit[0].key) > 88:
        return ()
    if (
        len(credit[0].value.split()) > 11
        and not UNIT.search(credit[0].value)
        and not re.search("[·ㆍ⋅∙･,]", credit[0].value)
    ):
        return ()
    return credit


def anchor_byline(doc, base):
    old = base.get("title_en") or {}
    value = old.get("value")
    if not value:
        return
    candidates = []
    for k in sorted(doc["pages"], key=int):
        if int(k) != old.get("page") and int(k) <= doc["count"] // 2:
            continue
        p = page_view(doc, k)
        rows = locate(p, value)
        if not rows:
            continue
        credit = latin_credit(
            under(p, rows), [letters(a.get("name")) for a in base.get("authors", [])]
        )
        if not credit:
            continue
        candidates.append(
            Frame(p, rows, p.near(rows[:1], -1), credit[0], credit, (), value, "anchor")
        )
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        marked = [
            x for x in candidates if x.page.number == old.get("page") and any(r.head for r in x.rows)
        ]
        if len(marked) == 1 and sum(any(r.head for r in x.rows) for x in candidates) == 1:
            return marked[0]
