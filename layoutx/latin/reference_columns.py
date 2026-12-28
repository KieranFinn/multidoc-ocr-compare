"""Verify detached and cross-page numbered references against both printed ends.

Use repair_columns(a, meta, items, head) after repair_series, before _negative.
Only explicit printed numbers are used. Body labels, offsets and existing
targets survive insertion. Each proposal retains the part on the next page
as a separate evidence locator rather than extending a box across two pages.
"""

from __future__ import annotations

import itertools
import re
from collections import Counter, defaultdict

from . import library as lib
from .affiliations import fold
from .quotations import Links, _numbers

_ID = re.compile(r"^\s*\*?\[(\d{1,3})\]\s*")
_CUT = re.compile(r"(?:\n+|(?<=[.;)])\s+)(?=\*?\[\d{1,3}\]\s*)")
_OPEN = re.compile(r"(?:,|\bProc\.|\bEd\.\s*(?:[A-Z]\.\s*){1,3})$")
_BAD = re.compile(r"[�\x00]")
_END = re.compile(r"\.\s*$")


def _num(text):
    m = _ID.match(text)
    return int(m[1]) if m else None


def _pieces(text):
    for t in _CUT.split(text):
        s = lib.plain(t).strip(" *")
        n = _num(s)
        if n:
            yield n, s


def _box(a, b):
    data = a.ocr(b.page)
    return data["unified"][-b.line.block - 1]["box"]


def _readings(a, b):
    raw = a.ocr(b.page)["unified"][-b.line.block - 1]
    if raw.get("uid") != b.uid:
        return {}
    return raw.get("members") or {}


def _support(a, b, number=None):
    proof = []
    for source, rows in _readings(a, b).items():
        text = lib.plain(" ".join(r.get("text") or "" for r in rows))
        if _BAD.search(text):
            continue
        if number and _num(text) == number or not number and fold(text) == fold(b.text):
            proof.append(source)
    return sorted(proof)


def _near(left, right, h):
    return -0.005 * h <= right[1] - left[3] <= 0.024 * h


def _same_end(a, b, c):
    x, y, r, z = _box(a, b)
    x2, y2, r2, z2 = _box(a, c)
    d = a.ocr(b.page)
    return abs(x - x2) < 0.04 * d["w"] and _near([x, y, r, z], [x2, y2, r2, z2], d["h"])


def _orphan(a, b, tail, prev, nxt):
    """The next column begins with an indented line before the following number."""
    if prev.page != b.page or tail.page != nxt.page or tail.page - b.page not in (0, 1):
        return False
    page = a.ocr(b.page)
    follow = a.ocr(tail.page)
    before, after = _box(a, b), _box(a, tail)
    if not _same_end(a, prev, b) or not _near(after, _box(a, nxt), follow["h"]):
        return False
    if not 0.027 * follow["w"] < after[0] - _box(a, nxt)[0] < 0.11 * follow["w"]:
        return False
    if b.page == tail.page:
        return before[2] < 0.55 * page["w"] and after[0] > 0.50 * page["w"] and after[3] < before[1]
    return (
        before[0] > 0.46 * page["w"]
        and before[3] > 0.8 * page["h"]
        and after[0] < 0.27 * follow["w"]
        and after[1] < 0.2 * follow["h"]
    )


def _sides(a, b, tail):
    """Read coordinates from source members rather than a cross-page union."""
    p = a.ocr(b.page)
    q = a.ocr(tail.page)
    tx, ty, tr, tb = _box(a, tail)
    votes = defaultdict(lambda: defaultdict(dict))
    separate = defaultdict(list)
    for source, rows in _readings(a, b).items():
        if len(rows) < 2 or any(not row.get("box") for row in rows):
            continue
        last = rows[-1]
        if fold(last.get("text") or "") != fold(tail.text):
            continue
        if max(abs(i - j) for i, j in zip(last["box"], [tx, ty, tr, tb])) > 0.025 * q["w"]:
            continue
        if any(row["box"][1] < 0.76 * p["h"] for row in rows[:-1]):
            continue
        for row in rows[:-1]:
            parts = list(_pieces(row.get("text") or ""))
            for n, t in parts:
                if _BAD.search(t) or len(t) < 32:
                    continue
                votes[n][fold(t)][source] = t
                if len(parts) == 1:
                    separate[n].append((row["box"], t, source))
    records = []
    for n, g in sorted(votes.items()):
        ok = [(key, s) for key, s in g.items() if len(s) >= 2]
        if len(ok) != 1:
            return []
        key, sources = ok[0]
        boxes = [(box, t) for box, t, k in separate[n] if k in sources and fold(t) == key]
        if not boxes:
            return []
        box, t = boxes[0]
        if len(boxes) > 1:
            if any(max(abs(i - j) for i, j in zip(box, other)) > 0.03 * p["w"] for other, _ in boxes):
                return []
        else:
            # A split row may be separately boxed by only one engine.
            # Require the complete native text at the same coordinates.
            sx, sy = a.pages[b.page - 1]["w"] / p["w"], a.pages[b.page - 1]["h"] / p["h"]
            native = [
                line.text
                for line in a.rows(b.page)
                if box[0] * sx - 6 <= line.x < box[2] * sx
                and box[1] * sy - 2 <= (line.y + line.bottom) * 0.5 <= box[3] * sy + 2
            ]
            if key != fold(" ".join(native)):
                return []
        records.append((n, t, b, box, sorted(sources)))
    return records


def _bridged(a, b, tail, prev, nxt, head, need, blocks):
    """An OCR member copied the continuation back across a physical page edge."""
    if tail.page != b.page + 1 or tail.page != nxt.page:
        return
    p, q = a.ocr(b.page), a.ocr(tail.page)
    if _box(a, tail)[1] > 0.19 * q["h"] or not _same_end(a, tail, nxt):
        return
    pieces = _sides(a, b, tail)
    if not pieces or pieces[-1][0] != need[-1] or [x[0] for x in pieces] != need[-len(pieces) :]:
        return
    if not pieces[-1][1].endswith(("-", ",")):
        return
    if len(pieces) < len(need):
        if prev or head.page != b.page or need[0] != 1 or len(pieces) + 1 != len(need):
            return
        starts = [
            c
            for c in blocks
            if c.page == b.page
            and _num(c.text) == 1
            and lib.YEAR.search(c.text)
            and _END.search(c.text)
            and _same_end(a, head, c)
        ]
        if len(starts) != 1 or len(_support(a, starts[0])) < 2:
            return
        c = starts[0]
        pieces.insert(0, (1, c.text, c, _box(a, c), _support(a, c)))
    anchor = prev or head
    if anchor.page != b.page or not _near(_box(a, anchor), pieces[0][3], p["h"]):
        return
    if any(not _near(x[3], y[3], p["h"]) for x, y in itertools.pairwise(pieces)):
        return
    if pieces[-1][3][3] < 0.85 * p["h"]:
        return
    return pieces


def _attempt(a, head, blocks, numbered, need, tail, first):
    prev = numbered.get(need[0] - 1)
    nxt = numbered[need[-1] + 1]
    if not (prev or need[0] == 1) or len(_support(a, nxt, need[-1] + 1)) < 2:
        return
    if prev and len(_support(a, prev, need[0] - 1)) < 2:
        return
    if not _END.search(tail.text) or not lib.YEAR.search(tail.text) or len(_support(a, tail)) < 2:
        return
    if (
        len(need) == 1
        and prev
        and _OPEN.search(first.text)
        and not lib.YEAR.search(first.text)
        and len(_support(a, first)) >= 2
        and _orphan(a, first, tail, prev, nxt)
    ):
        pieces = [(need[0], first.text, first, _box(a, first), _support(a, first))]
    else:
        pieces = _bridged(a, first, tail, prev, nxt, head, need, blocks)
    if not pieces:
        return
    n, t, b, box, sources = pieces[-1]
    if t.count("*") == 1:
        t = t.replace("*", "")
    pieces[-1] = (n, t + ("" if t.endswith("-") else " ") + tail.text, b, box, sources)
    if any(
        _BAD.search(t) or not lib.YEAR.search(t) or not _END.search(t) or len(t) > 910
        for _, t, _, _, _ in pieces
    ):
        return
    return pieces


def _find(a, items, head, refs):
    if not head or len(refs) < 4 or any(r.get("style") != "bracketed" for r in refs):
        return
    nums = [r.get("num") for r in refs if r.get("num") is not None]
    if (
        len(nums) < 0.8 * len(refs)
        or any(type(n) is not int or n < 1 for n in nums)
        or nums != sorted(nums)
        or nums[-1] > 2 * len(refs)
    ):
        return
    gaps = sorted(set(range(1, nums[-1])) - set(nums))
    if not gaps:
        return
    blocks = [
        b
        for b in items
        if b.uid and b.page >= head.page and b.line.block < 0 and b.kind in ("Text", "Paragraph", "List-item")
    ]
    by_uid = {b.uid: b for b in blocks}
    count = Counter(nums)
    known = {r["num"]: by_uid[r["uid"]] for r in refs if r.get("uid") in by_uid and count[r.get("num")] == 1}
    missing = defaultdict(list)
    for b in blocks:
        if _num(b.text) in gaps:
            missing[_num(b.text)].append(b)
    result = []
    for n in gaps:
        if n + 1 not in known:
            continue
        need = [n - 1, n] if n - 1 in gaps else [n]
        if need[0] - 1 in gaps:
            continue
        starters = missing[n] or missing[need[0]]
        if len(starters) != 1:
            continue
        for tail in blocks:
            if tail.page != known[n + 1].page or _num(tail.text) or tail.uid == starters[0].uid:
                continue
            if not _near(_box(a, tail), _box(a, known[n + 1]), a.ocr(tail.page)["h"]):
                continue
            parts = _attempt(a, head, blocks, known, need, tail, starters[0])
            if parts:
                result.append((parts, tail))
    if len(result) == 1:
        return result[0]


def _align(old, refs, spans, parts, tail):
    remap = {id(r): i for i, r in enumerate(refs)}
    links = Links(refs)
    added = {n for n, *_ in parts}
    kept = []
    rejected = []
    for span in spans:
        label = span.get("citation_text") or ""
        sentence = span.get("sentence") or ""
        uid = span.get("uid")
        offset = span.get("offset") or []
        anchored = bool(sentence and len(offset) == 2 and sentence[slice(*offset)] == label)
        if anchored and any(
            uid == b.uid
            and span.get("page") == b.page
            and fold(sentence) in fold(b.text)
            and (
                label == f"[{n}]"
                and offset[0] == 0
                or re.fullmatch(r"\d{1,3}\s*\(\d{4}\)", label)
                and fold(sentence) in fold(tail.text)
            )
            for n, _, b, _, _ in parts
        ):
            rejected.append({"uid": uid, "page": span["page"], "quote": sentence[:135], "label": label})
            continue
        updated = dict(span)
        for key in ("linked_refs", "candidate_refs"):
            if not span.get(key):
                continue
            updated[key] = []
            for target in span[key]:
                i = target.get("index") if isinstance(target, dict) else None
                # A linked detached fragment may be a different work. Stop
                # rather than retargeting an already resolved citation.
                if type(i) is not int or not 0 <= i < len(old) or id(old[i]) not in remap:
                    return
                updated[key].append({**target, "index": remap[id(old[i])]})
        if anchored and label.startswith("[") and label.endswith("]") and set(_numbers(label)) & added:
            relinked = dict(updated)
            links.relink(relinked)
            prior = {x["index"] for x in updated.get("linked_refs") or []}
            if prior <= {x["index"] for x in relinked["linked_refs"]}:
                updated = relinked
        kept.append(updated)
    return kept, rejected


def _fields(entry):
    """Preserve literal bibliographic components when a seam splits the author list."""
    raw = _ID.sub("", entry["raw"])
    if re.match(r"^a\)\s", raw) and re.search(r"\bb\)\s", raw) and len(set(lib.YEAR.findall(raw))) >= 2:
        # A single printed marker covers two editions with different editors.
        entry.update(
            authors=[],
            authors_raw=None,
            year=None,
            title=None,
            source=None,
            editor=None,
            pages=None,
            volume=None,
            issue=None,
        )
        return "multiple_works"
    contributor = r"(?:[A-ZÀ-Ý]\.\s*){1,3}[A-ZÀ-Ý][\w'’-]+"
    ed = re.fullmatch(rf"({contributor})\s+Ed\.,\s+[“\"](.+?)[”\"],\s+(.+?),\s+(\d{{4}})\.", raw)
    if ed:
        entry.update(authors=[], authors_raw=None, editor=[ed[1]], title=ed[2], source=ed[3], year=ed[4])
        return "editor"
    front = re.match(rf"^({contributor}(?:,\s+{contributor})+),\s+", raw)
    if front:
        work = re.fullmatch(
            r"(.+?),\s+([A-Z][A-Za-zÀ-ÿ. -]{5,})\s+(\d+)(?:,\s*(\d+))?\s+\((\d{4})\)\s+(\d+[-–]\d+)\.",
            raw[front.end() :],
        )
        if work:
            entry.update(
                authors=front[1].split(", "),
                authors_raw=front[1],
                title=work[1].strip("*"),
                source=work[2],
                volume=work[3],
                issue=work[4],
                year=work[5],
                pages=work[6],
            )
            return "journal"
    names = []
    rest = raw
    while person := re.match(r"^([A-ZÀ-Ý][A-ZÀ-Ý'-]+),\s+((?:[A-ZÀ-Ý]\.\s*){1,3}),\s+", rest):
        names.append(f"{person[1]} {person[2].rstrip('.')}")
        rest = rest[person.end() :]
    if len(names) >= 2:
        entry.update(authors=names, authors_raw=raw[: -len(rest)].rstrip(", "))
        pub = re.fullmatch(
            r"(?:.*?à paraître dans )?(.+?)\s+([A-Z]{1,4}-\d+|\d+)\s+\((\d{4})\)(?:\s+(\d+))?\.", rest
        )
        if pub:
            entry.update(source=pub[1], volume=pub[2], year=pub[3], pages=pub[4])
        return "author_sequence"
    chapter = re.fullmatch(
        r".+?,\s+in (.+?),\s+Ed\.\s+(.+?)\s+\((.+?)\)\s+(\d+)\s+\((\d{4})\)\s+pp\.\s+(\d+[-–]\d+)\.", raw
    )
    if chapter:
        entry.update(
            title=None,
            container_title=chapter[1],
            editor=[chapter[2]],
            source=chapter[3],
            volume=chapter[4],
            year=chapter[5],
            pages=chapter[6],
        )
        return "chapter"
    return "printed_entry"


def repair_columns(a, meta, items, head):
    from .bibliography import _entry, _key

    old = meta.get("references") or []
    found = _find(a, items, head, old)
    if not found:
        return
    parts, tail = found
    old_tail = [r for r in old if r.get("uid") == tail.uid]
    if len(old_tail) > 1 or any(
        r.get("num") is not None or fold(r["raw"]) != fold(tail.text) for r in old_tail
    ):
        return
    if not old_tail and len(parts) == 1:
        return
    if any(r.get("uid") == b.uid or _key(r["raw"]) == _key(t) for r in old for _, t, b, _, _ in parts):
        return
    added = []
    evidence = []
    for n, text, b, box, proof in parts:
        entry = _entry(a, text, [b])
        if entry.get("num") != n or entry.get("uid") != b.uid:
            return
        entry["box"] = box
        if n == parts[-1][0] and tail.page != b.page:
            entry["page_end"] = tail.page
        added.append(entry)
        evidence.append(
            {
                "num": n,
                "uid": b.uid,
                "page": b.page,
                "box": box,
                "quote": text,
                "sources": proof,
                "structure": _fields(entry),
            }
        )
    following = parts[-1][0] + 1
    refs = []
    for r in old:
        if r in old_tail:
            continue
        if r.get("num") == following:
            refs.extend(added)
        refs.append(r)
    if len(refs) != len(old) + len(added) - len(old_tail):
        return
    linked = _align(old, refs, meta.get("citation_spans") or [], parts, tail)
    if linked is None:
        return
    spans, removed = linked
    notes = []
    dropped = []
    for note in meta.get("footnote_refs") or []:
        if any(
            str(note.get("num")) == str(n)
            and note.get("uid") == b.uid
            and _key(note.get("raw")) in _key(b.text)
            for n, _, b, _, _ in parts
        ):
            dropped.append(
                {"uid": note["uid"], "num": note["num"], "page": note["page"], "quote": note["raw"][:125]}
            )
        else:
            notes.append(note)
    anchors = [
        {k: r.get(k) for k in ("num", "page", "uid", "box")}
        for r in old
        if r.get("num") in (parts[0][0] - 1, following)
    ]
    if parts[0][0] == 1:
        anchors.insert(0, {"page": head.page, "uid": head.uid, "box": _box(a, head), "quote": head.text})
    a.evidence["printed_column_continuations"] = {
        "rule": "printed_column_continuations",
        "entries": evidence,
        "neighbors": anchors,
        "continuation": {
            "page": tail.page,
            "uid": tail.uid,
            "box": _box(a, tail),
            "quote": tail.text,
            "sources": _support(a, tail),
        },
        "removed_list_markers": removed,
        "removed_list_notes": dropped,
    }
    for key, value in (("references", refs), ("citation_spans", spans), ("footnote_refs", notes)):
        if value != meta.get(key):
            meta[key] = value
            a.changes[key] = a.language + "_printed_column_continuations"


def _patent(a, record, b):
    """Validate a cross-page patent citation with one missing interior print line."""
    if record.get("uid") or record.get("style") != "bracketed" or b.page >= a.count:
        return
    text = b.text
    if _num(text) != record.get("num") or not b.uid or _BAD.search(text):
        return
    if not (
        parts := re.fullmatch(
            r"\[\d+\]\s+([A-ZÀ-Ý][A-ZÀ-Ý'-]+),\s*([A-Z]\.),\s+(.+?),\s+"
            r"(brevet d['’]invention français),\s+No\.\s*([\d ]+),\s+déposé le \d+ \w+ (\d{4}), .+\.",
            text,
        )
    ):
        return
    old = fold(record["raw"])
    new = fold(text)
    if (
        len(old) < 72
        or not len(old) < len(new) < len(old) + 95
        or old[:28] != new[:28]
        or old[-44:] != new[-44:]
    ):
        return
    # A whole printed row is missing, not a conflict between two spellings.
    if not any(new.startswith(old[:i]) and new.endswith(old[i:]) for i in range(28, len(old) - 43)):
        return
    if not all(a.ocr(p).get("w") and a.ocr(p).get("h") for p in (b.page, b.page + 1)):
        return
    votes = []
    location = None
    for source, group in _readings(a, b).items():
        if len(group) != 2 or not all(x.get("box") and x.get("text") for x in group):
            continue
        if fold(" ".join(x["text"] for x in group)) != new:
            continue
        if (
            group[0]["box"][1] < 0.7 * a.ocr(b.page)["h"]
            or group[1]["box"][1] > 0.22 * a.ocr(b.page + 1)["h"]
        ):
            continue
        for p, q in enumerate(group, b.page):
            source_page = a.ocr(p)
            x, y, x1, y1 = q["box"]
            sx = a.pages[p - 1]["w"] / source_page["w"]
            sy = a.pages[p - 1]["h"] / source_page["h"]
            printed = [
                r.text
                for r in a.rows(p)
                if x * sx - 5 <= r.x < x1 * sx and y * sy - 3 <= (r.y + r.bottom) * 0.5 <= y1 * sy + 3
            ]
            if p == b.page:
                starts = [i for i, t in enumerate(printed) if _num(t) == record["num"]]
                if len(starts) != 1:
                    break
                printed = printed[starts[0] :]
            if fold(" ".join(printed)) != fold(q["text"]):
                break
        else:
            votes.append(source)
            location = group[1]["box"]
    if len(votes) < 2:
        return
    updated = {
        **record,
        "raw": text,
        "page_end": b.page + 1,
        "authors": [parts[1] + " " + parts[2].rstrip(".")],
        "authors_raw": parts[1] + ", " + parts[2],
        "title": parts[3],
        "source": parts[4],
        "notice_no": parts[5],
        "year": parts[6],
        "issue": None,
        "lang": "fr",
    }
    proof = {
        "num": record["num"],
        "page": b.page,
        "uid": b.uid,
        "quote": text,
        "sources": ["pdf", *votes],
        "page_end": b.page + 1,
        "before": record["raw"],
        "end_box": location,
    }
    return updated, proof


def repair_interior(a, meta, items):
    """Keep the printed box and link identity while restoring a line lost to column grouping."""
    refs = meta.get("references") or []
    changes = []
    for i, r in enumerate(refs):
        if r.get("uid") or not re.search(r"brevet d['’]invention", r.get("raw") or ""):
            continue
        hits = [v for b in items if b.page == r["page"] and (v := _patent(a, r, b))]
        if len(hits) == 1:
            refs[i], record = hits[0]
            changes.append(record)
    if changes:
        a.evidence["printed_column_corrections"] = {"rule": "printed_patent_columns", "entries": changes}
        a.changes["references"] = a.language + "_verified_columns"
