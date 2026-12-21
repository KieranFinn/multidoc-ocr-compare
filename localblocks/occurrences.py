"""Reconcile alternative OCR segments against unique rows of this article.

An ordinal is an observation until its text interval has been resolved. A
repeated label on different physical rows is never a reason to discard a row.
"""
from collections import defaultdict
from difflib import SequenceMatcher
import re

from printed.reference_pages import key, plain


def _same_reading(candidate, printed):
    # Only a rejection test. Fuzzy agreement can never select the winner.
    if candidate == printed:
        return True
    if len(candidate) < 15 or len(candidate) > len(printed) + 2:
        return False
    other = printed[:len(candidate)]
    return SequenceMatcher(None, candidate, other, autojunk=False).ratio() >= .90


def resolve(entries, flow, label, log):
    """Assign each confirmed interval to a single row *before* field parsing."""
    from printed.reference_strips import labels
    from printed.reference_square_fields import _packet
    groups = defaultdict(list)
    for i, e in enumerate(entries):
        hit = label.match(e["text"])
        n = int(hit[1]) if hit else e.get("num")
        if n is not None:
            groups[n].append(i)
    todo = {n for n, ids in groups.items() if len(ids) > 1 or
            re.search(r"\[\s*\d{1,3}\s*\]", entries[ids[0]]["text"].lstrip()[1:])}
    if not todo:
        return entries
    pages = [entries[i]["page"] for ids in groups.values() for i in ids]
    heads = labels(flow, range(max(1, min(pages)-1), min(flow.count, max(pages)+1)+1))
    places = defaultdict(list)
    for j, h in enumerate(heads):
        places[h[0]].append(j)

    def physical(n, page):
        if len(places[n]) != 1:
            return
        j = places[n][0]
        h = heads[j]
        if h[1] != page:
            return
        prev = heads[j-1] if j else None
        after = heads[j+1] if j+1 < len(heads) else None
        certified = _packet(flow, h, prev, after)
        return h, after, key(certified[1]["full_text"]) if certified else None

    revised = {}
    for n in sorted(todo):
        ids = groups[n]
        rows = [entries[i] for i in ids]
        first = rows[0]
        page = first["page"]
        here = physical(n, page)
        if not here or any(r["page"] != page for r in rows) or not label.match(first["text"]):
            continue
        head, following, printed = here
        values = [key(r["text"]) for r in rows]
        if len(rows) == 1:
            # An adjacent printed entry is present both on its own and as
            # a suffix. Require independent full coverage of BOTH intervals.
            if not printed or len(groups.get(n+1, ())) != 1:
                continue
            neighbor = entries[groups[n+1][0]]
            nxt = physical(n+1, neighbor["page"])
            if not nxt or following != nxt[0] or nxt[2] != key(neighbor["text"]):
                continue
            raw = first["text"]
            mark = re.search(r"\[\s*" + str(n+1) + r"\s*\]", raw)
            if not mark or key(raw[:mark.start()]) != printed or key(raw[mark.start():]) != nxt[2]:
                continue
            chosen = dict(first, text=raw[:mark.start()].rstrip())
            reason = "adjacent_intervals"
        elif all(label.match(r["text"]) for r in rows):
            # A recomposed column may include an adjacent biography. A
            # complete, unique interval in the native PDF rows also suffices.
            exact = []
            for k, value in enumerate(values):
                match = flow.locate(page, value)
                if value == printed or (match and match[3:] == (0, 0)):
                    exact.append(k)
            if not exact or not all(flow.ocr(page, v) for v in values):
                continue
            matches = {values[k] for k in exact}
            if len(matches) > 1:
                if printed not in matches:
                    continue
                exact = [k for k in exact if values[k] == printed]
            # Equivalent spellings keep the existing structured row.
            k = min(exact, key=lambda i: (rows[i].get("num") is None, rows[i]["text"], rows[i]["uid"]))
            if not all(_same_reading(v, values[k]) for v in values):
                continue
            chosen = rows[k]
            reason = "alternative_readings"
        else:
            if (ids != list(range(ids[0], ids[-1]+1)) or not printed or
                    any(r["uid"] != first["uid"] or label.match(r["text"]) for r in rows[1:])
                    or "".join(values) != printed):
                continue
            chosen = dict(first, text=" ".join(r["text"].strip() for r in rows))
            reason = "one_printed_interval"
        revised.update(dict.fromkeys(ids))
        revised[ids[0]] = dict(chosen)
        log.append(dict(reason=reason, num=n, page=page, location=head, following=following,
                        uid=chosen["uid"], raw=chosen["text"], observations=[dict(r) for r in rows]))
    return [revised.get(i, e) for i, e in enumerate(entries) if revised.get(i, e) is not None]


def between(entries, pdata, flow, classify, log):
    """A missing whole OCR member must be bracketed by two accepted works
    on the same column, in both the PDF rows and independent OCR readings.
    """
    if len(entries) < 2:
        return entries
    units = {}
    seen = {key(e["text"]) for e in entries}
    out = []
    for a, b in zip(entries, entries[1:]):
        out.append(a)
        p, uid = a["page"], a["uid"]
        if (p != b["page"] or uid != b["uid"] or
                a.get("num") is not None or b.get("num") is not None):
            continue
        if uid not in units:
            unit = next((x for x in pdata[p-1]["unified"] if x["uid"] == uid), {})
            votes = defaultdict(lambda: defaultdict(dict))
            for channel, parts in (unit.get("members") or {}).items():
                keys = [key(m.get("text")) for m in parts]
                for i in range(1, len(parts)-1):
                    x, y, z = parts[i-1:i+2]
                    if keys[i] in seen or not keys[i] or not all(
                            m.get("cat") == "Text" and m.get("box") for m in (x, y, z)):
                        continue
                    if x["box"][1] < y["box"][1] < z["box"][1]:
                        votes[keys[i-1], keys[i+1]][keys[i]][channel] = (i, y)
            units[uid] = votes
        left, right = key(a["text"]), key(b["text"])
        for middle, support in units[uid].get((left, right), {}).items():
            if len(support) < 2 or middle in seen:
                continue
            text = plain(support[sorted(support)[0]][1]["text"])
            if not classify(text) or any(middle in k for k in seen):
                continue
            loc = [flow.locate(p, k) for k in (left, middle, right)]
            if not all(v and v[3:] == (0, 0) for v in loc):
                continue
            if not all(x[0] == y[0] and x[2]+1 == y[1] for x,y in zip(loc, loc[1:])):
                continue
            out.append(dict(a, text=text, block_review=True))
            log.append(dict(uid=uid, page=p, rows=loc, raw=text, members={
                ch: dict(position=i, box=m["box"]) for ch, (i, m) in support.items()}))
            seen.add(middle)
            break
    out.append(entries[-1])
    return out
