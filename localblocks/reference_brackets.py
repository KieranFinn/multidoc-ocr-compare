"""Recover missing bracketed records from the printed sequence and two OCR readings."""
from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
from difflib import SequenceMatcher
import re

from .fieldgate.apply import key, single_change

_HEAD = re.compile(r"(?m)^[ \t]*\[(\d{1,3})\][ \t]*")
_NUM = re.compile(r"^\s*\[(\d{1,3})\]")
_FOLIO = re.compile(r"^\s*[-–]?\s*\d{1,4}\s*[-–]?\s*$")
_SKIP = {"Page-header", "Page-footer", "Page-number", "Picture", "Table", "Footnote"}
_URL = re.compile(r"https?://[^\s]+", re.I)


def _number(r):
    m = _NUM.match(r.get("raw") or "")
    if m and int(m[1]) == r.get("num") and r.get("style") != "footnote":
        return r["num"]


def _compact(s):
    return re.sub(r"\s+", "", s)


def _valid_links(value, printed):
    """Letters-only comparison cannot distinguish query strings or URL punctuation."""
    links = _URL.findall(value)
    if len(links) != len(_URL.findall(printed)):
        return False
    for link in links:
        if link not in _compact(printed):
            return False
        rest = value.split(link, 1)[1].strip()
        if (link.endswith(",") and re.match(r"^(?:19|20)\d\d\b", rest)):
            continue
        if rest and not re.match(r"(?i)^(?:\(|\[|accessed\b|visited\b|retrieved\b)", rest):
            return False
    return True


def _join(a, b, printed):
    """The preceding OCR block may already contain the next block's first line."""
    aa, bb = key(a), key(b)
    overlap = len(aa) + len(bb) - len(printed)
    if overlap < 0 or not aa or not bb or overlap >= min(len(aa), len(bb)):
        return
    if overlap:
        if overlap < 3 or aa[-overlap:] != bb[:overlap]:
            return
        cut = next((m.end() for m in re.finditer(r"\s+", b)
                    if key(b[:m.start()]) == aa[-overlap:]), None)
        if cut is None:
            return
        b = b[cut:]
    joiner = ""
    if not (a.endswith(("_", "/")) and _URL.search(a)
            and re.match(r"^[A-Za-z0-9_%/-]+\.(?:pdf|html)\b", b)):
        joiner = " "
    merged = a.rstrip() + joiner + b.lstrip()
    if key(merged) == printed:
        return merged


def _readings(view):
    starts, tails = defaultdict(list), []
    for u in view["unified"]:
        if u.get("type") in _SKIP or not u.get("uid") or not u.get("box"):
            continue
        for r in u.get("readings") or ():
            text, ch = r.get("text") or "", r.get("ch")
            if not ch or not text:
                continue
            marks = list(_HEAD.finditer(text))
            front = text[:marks[0].start()] if marks else text
            if 1 <= len(front.strip()) <= 1200:
                tails.append((ch, u["uid"], front.strip(), key(front)))
            for j, m in enumerate(marks):
                stop = marks[j+1].start() if j+1 < len(marks) else len(text)
                part = text[m.start():stop].strip()
                part = re.sub(r"(?i)\n\s*www\.kci\.go\.kr\s*$", "", part)
                if 2 <= len(part) <= 1800:
                    starts[int(m[1])].append((ch, u, part, key(part)))
    return starts, tails


def _alternate(text, token):
    # An almost identical second reading may corroborate an exact one, never supply output.
    if (len(token) < 55 or text == token or abs(len(text) - len(token)) > 2
            or re.findall(r"\d+", text) != re.findall(r"\d+", token)):
        return False
    if single_change(text, token):
        return True
    if len(token) < 120 or text[:12] != token[:12] or text[-12:] != token[-12:]:
        return False
    return sum(max(b-a, d-c) for op, a, b, c, d in SequenceMatcher(
        None, text, token, autojunk=False).get_opcodes() if op != "equal") <= 2


def _verified(n, p, q, printed, catalog):
    """Select one original OCR reading after checking the complete native text."""
    token = key(printed)
    if not 9 <= len(token) <= 1300 or len(printed) > 2200:
        return
    options = defaultdict(list)
    for ch, u, value, k in catalog(p)[0].get(n, ()):
        if q == p and (k == token or _alternate(k, token)):
            options[u["uid"], None].append((ch, value, u))
        elif len(k) >= 4:
            for other, uid, tail, suffix in catalog(q)[1]:
                if ch != other or uid == u["uid"] or not suffix:
                    continue
                if k == token and token.endswith(suffix) and len(suffix) >= 8:
                    merged = value
                elif _alternate(k + suffix, token):
                    merged = value + " " + tail
                elif token.endswith(suffix):
                    merged = _join(value, tail, token)
                    if not merged and (u.get("cross_page") or {}).get("role") == "tail":
                        # A chained OCR block may already have absorbed a different
                        # continuation. Both ends must match the printed boundary.
                        prefix = token[:-len(suffix)]
                        if len(prefix) >= 15 and k.startswith(prefix):
                            cuts = [m.start() for m in re.finditer(r"\s+", value)
                                    if key(value[:m.start()]) == prefix]
                            if len(cuts) == 1:
                                merged = _join(value[:cuts[0]], tail, token)
                else:
                    continue
                if merged:
                    options[u["uid"], uid].append((ch, merged, u))
    allowed = []
    for (uid, extra), members in options.items():
        votes = {ch for ch, _, _ in members}
        if len(votes) < 2:
            continue
        counts = Counter(x for _, x, _ in members)
        exact = [(ch, t, u) for ch, t, u in members if key(t) == token]
        values = [(t, u) for _, t, u in exact if _valid_links(t, printed)]
        if not values:
            continue
        value, unit = max(values, key=lambda x: (
            not re.search(r"(?i)\bdoi\s*:\s*10\.\d+/\S+\.\s+\d", x[0]),
            counts[x[0]], x[0].count(" ")))
        if not _NUM.match(value) or int(_NUM.match(value)[1]) != n:
            continue
        row = dict(num=n, page=p, uid=uid, raw=value, box=unit["box"])
        proof = dict(num=n, pages=sorted({p, q}), uid=uid, voices=sorted(votes))
        proof["exact"] = sorted({ch for ch, _, _ in exact})
        if extra:
            proof.update(continuation_uid=extra)
        allowed.append((row, proof))
    if len(allowed) == 1:
        return allowed[0]


def _without_header(p, pdf, text):
    """Only omit text physically printed in the running header of the next page."""
    pg = pdf[p-1]
    limit = pg.rect.height * .1
    header = "".join(key(b[4]) for b in pg.get_text("blocks", flags=0)
                     if b[1] < limit and b[3] <= pg.rect.height * .115)
    lines = text.splitlines(keepends=True)
    while lines and header:
        head = key(lines[0])
        if not head or header.startswith(head):
            lines.pop(0)
            header = header[len(head):]
        else:
            break
    return "".join(lines)


def _print_bounds(n, marks, text):
    """Use a unique left label and its actual successor. Never guess a final item."""
    if len(marks[n]) != 1 or len(marks[n+1]) != 1:
        return
    p, a, end, successor = marks[n][0]
    q, b, _, _ = marks[n+1][0]
    if successor != n+1 and not (successor is None and q == p+1):
        return
    printed = text(p)[a:end].strip()
    if p == q and b == end:
        return p, q, printed
    if q != p+1 or end != len(text(p)):
        return
    # Across pages, only admit a verified continuation before the first label.
    lines = text(q)[:b].strip().splitlines()
    if lines and _FOLIO.fullmatch(lines[0]):
        lines.pop(0)
    if lines and len(lines) <= 12 and not _HEAD.search("\n".join(lines)):
        return p, q, printed + "\n" + "\n".join(lines)


def _extends(old, updated):
    """Only fill a missing printed span. Never replace a single character here."""
    a, b = key(old), key(updated)
    if len(a) < 12 or len(b) < len(a)+8:
        return False
    if b.startswith(a):
        return True
    if not _URL.search(updated):
        return False
    i = next((j for j, (x, y) in enumerate(zip(a, b)) if x != y), len(a))
    return i >= 12 and len(a)-i >= 8 and b.endswith(a[i:])


def changes(rows, page, pdf):
    """Constrain the search to bibliographies with an internal gap between anchors."""
    positions = [(i, _number(r)) for i, r in enumerate(rows) if _number(r)]
    if len(positions) < max(3, len(rows) * .5) or not all(r.get("page") and r.get("uid") for r in rows):
        return []
    values = {n for _, n in positions}
    if len(values) != len(positions):
        return []
    displaced = len(positions) < len(rows) and [n for _, n in positions] != sorted(values)
    positions.sort(key=lambda t: t[1])
    holes = [(i, a, j, b) for (i, a), (j, b) in zip(positions, positions[1:])
             if 2 <= b - a <= 20 and values.isdisjoint(range(a+1, b))
             and rows[i]["page"] <= rows[j]["page"] <= rows[i]["page"]+1]
    if not holes and not displaced:
        return []
    pages = sorted({r["page"] for r in rows if _number(r)})
    if pages[0] < 1 or pages[-1] > len(pdf) or pages[-1] - pages[0] > 40:
        return []

    @lru_cache(None)
    def text(p):
        return _without_header(p, pdf, pdf[p-1].get_text("text", flags=0))

    @lru_cache(None)
    def catalog(p):
        return _readings(page(p))

    marks = defaultdict(list)
    start_page = pages[0] - 1 if min(values) > 1 and pages[0] > 1 else pages[0]
    for p in range(start_page, pages[-1]+1):
        found = list(_HEAD.finditer(text(p)))
        for j, m in enumerate(found):
            other = found[j+1] if j+1 < len(found) else None
            marks[int(m[1])].append((p, m.start(), other.start() if other else len(text(p)),
                                     int(other[1]) if other else None))

    if len(marks[1]) > 1 and marks[1][0][0] < pages[0] == marks[1][1][0]:
        marks[1].pop(0)
    if len(marks[1]) != 1:
        return []
    start, offset, _, _ = marks[1][0]
    prior = text(start)[:offset]
    if re.search(r"(?im)^\s*(?:부\s*록|appendix|endnotes?|주\s*석)\s*$", prior):
        return []
    if not re.search(r"(?im)^[\s#\d.()]*?(?:참\s*고\s*문\s*헌|references?|bibliography)\s*$", prior):
        return []

    def witness(n):
        bounds = _print_bounds(n, marks, text)
        if bounds:
            return _verified(n, *bounds, catalog)

    def event(i, reason, action, **data):
        r = rows[i]
        return dict(index=i, page=r["page"], uid=r["uid"], before=r["raw"],
                    reason=reason, action=action, **data)

    edits = {}
    original = [key(r["raw"]) for r in rows]
    first, begin = positions[0]
    if 1 < begin <= 10:
        holes.append((first, 0, first, begin))
    for i, a, j, b in holes:
        if not all(len(marks[t]) == 1 for t in range(max(1, a), b+1)):
            continue
        if any(marks[n][0][0] != rows[t]["page"] for t, n in ((i, a), (j, b)) if n):
            continue
        run = [marks[t][0][:2] for t in range(max(1, a), b+1)]
        if run != sorted(run):
            continue
        inserted, proofs, drops = [], [], {}
        for n in range(a+1, b):
            if any(f"[{n}]" in r["raw"] for r in rows):
                break
            result = witness(n)
            if not result:
                break
            row, proof = result
            body = key(row["raw"].split("]", 1)[1])
            # Repeated works with different printed ordinals are legitimate.
            # Require the other full ordinal and text as well in this case.
            conflicts = [k for k, t in enumerate(original) if body in t]
            if any(not _number(rows[k]) or len(marks[rows[k]["num"]]) != 1
                   or key(_NUM.sub("", rows[k]["raw"])) != body
                   or body not in key(text(rows[k]["page"])[slice(*marks[rows[k]["num"]][0][1:3])])
                   for k in conflicts):
                break
            fragments = [k for k, t in enumerate(original) if not rows[k].get("num")
                         and len(t) >= 10 and (t in body or _tail_match(rows[k], t, body, proof))]
            if any(k in edits or k in drops or rows[k].get("style") == "footnote"
                   or rows[k]["page"] not in proof["pages"] or not _tail_match(rows[k], original[k], body, proof)
                   or rows[k]["uid"] not in (row["uid"], proof.get("continuation_uid"))
                   for k in fragments):
                break
            for k in fragments:
                drops[k] = event(k, "restored_continuation", "drop", restored=n, voices=proof["voices"])
            inserted.append(row)
            proofs.append(proof)
        else:
            edits.update(drops)
            base = edits.setdefault(i, event(i, "number_gap", "insert", insert=[], witnesses=[]))
            base["insert" if a else "prepend"] = inserted
            base["witnesses"].extend(proofs)
            base["pages"] = sorted({p for w in base["witnesses"] for p in w["pages"]})

    if not edits and not displaced:
        return []
    # A final reference can run over to the author page. A printed profile
    # heading and a detached, verified continuation are both required.
    last_i, last = positions[-1]
    if (len(marks[last+1]) == 1 and not marks[last+2] and last_i not in edits
            and marks[last+1][0][0] == rows[last_i]["page"] < len(pdf)):
        from .reference_profiles import _HEADING
        p, a, end, _ = marks[last+1][0]
        boundary = _HEADING.search(text(p+1))
        if end == len(text(p)) and boundary and len(boundary[0]) < 40:
            front = text(p+1)[:boundary.start()].strip().splitlines()
            if front and _FOLIO.fullmatch(front[0]):
                front = front[1:]
            if front and len(front) <= 12:
                printed = text(p)[a:end] + "\n" + "\n".join(front)
                candidate = _verified(last+1, p, p+1, printed, catalog)
                if candidate:
                    new, proof = candidate
                    tail = [i for i, r in enumerate(rows) if i not in edits and r.get("num") is None
                            and r.get("style") != "footnote" and r["uid"] == proof.get("continuation_uid")
                            and len(original[i]) >= 20 and key(new["raw"]).endswith(original[i])]
                    if len(tail) == 1 and not any(f"[{last+1}]" in r["raw"] for r in rows):
                        edits[last_i] = event(last_i, "number_gap", "insert", insert=[new],
                                              pages=[p, p+1], witnesses=[proof])
                        edits[tail[0]] = event(tail[0], "restored_continuation", "drop",
                                               restored=last+1, voices=proof["voices"])
    # A skipped URL or column end can also affect existing records on the same pages.
    for i, n in positions:
        if i in edits or n+1 not in values or len(marks[n]) != 1 or marks[n][0][0] != rows[i]["page"]:
            continue
        result = witness(n)
        if not result:
            continue
        row, proof = result
        if row["uid"] != rows[i]["uid"]:
            continue
        old, full = rows[i]["raw"], key(row["raw"])
        copies = [k for k, term in enumerate(original) if k != i and len(term) >= 10 and full.endswith(term)]
        details = {}
        if copies:
            if len(copies) != 1:
                continue
            k = copies[0]
            doi_line = (rows[k].get("num") == n and rows[k]["uid"] == row["uid"]
                        and re.fullmatch(r"(?i)doi\s*:\s*10\.\d{4,9}/\S+", rows[k]["raw"])
                        and row["raw"].lower().endswith(rows[k]["raw"].lower())
                        and full == original[i] + original[k])
            if (k in edits or rows[k].get("style") == "footnote"
                    or not doi_line and (rows[k].get("num") or rows[k]["uid"] != proof.get("continuation_uid"))):
                continue
            prefix = full[:-len(original[k])]
            if len(prefix) < 12:
                continue
            if not original[i].startswith(prefix):
                # Preserve a previously chosen spelling in the actual record.
                # Only a detached, proven suffix can be added this way.
                if (not _alternate(original[i], prefix) or _URL.search(old)
                        or _URL.search(rows[k]["raw"])):
                    continue
                row["raw"] = old.rstrip() + " " + rows[k]["raw"].lstrip()
            else:
                displaced = original[i][len(prefix):]
                if displaced:
                    owners = [r["raw"] for k2, r in enumerate(rows)
                              if k2 != i and _number(r) and k2 not in edits]
                    owners.extend(r["raw"] for e in edits.values() for r in e.get("insert", ()))
                    if len(displaced) >= 10 and any(key(t).endswith(displaced) for t in owners):
                        details["returned_to_peer"] = True
                    elif re.search(r"(?:19|20)\d\d", displaced) and re.search("회원|학사|석사|박사", displaced):
                        from .reference_profiles import _Profile, _prove_suffix
                        offset = next((m.end() for m in re.finditer(r"\s+", old)
                                       if key(old[:m.start()]) == prefix), None)
                        zone = _Profile(max(proof["pages"]), page, pdf)
                        evidence = _prove_suffix(old[offset:], zone) if offset and zone.tokens else None
                        if not evidence:
                            continue
                        details["profile"] = evidence
                    else:
                        continue
            edits[k] = event(k, "restored_continuation", "drop", restored=n, voices=proof["voices"])
        elif not _extends(old, row["raw"]):
            continue
        edits[i] = event(i, "numbered_omission", "replace", after=row["raw"], pages=proof["pages"],
                         voices=proof["voices"], witnesses=[proof], **details)
    _check_residue(rows, edits, marks, text, page, pdf, event)
    # A reordered column is safe only if every resulting numeral has its own
    # native label on that page. Leave partial or repeated sequences alone.
    kept = [r for j, r in enumerate(rows) if edits.get(j, {}).get("action") != "drop"]
    kept += [r for e in edits.values() for k in ("insert", "prepend") for r in e.get(k, ())]
    order = [_number(r) for r in kept]
    expected = list(range(1, len(kept) + 1))
    if edits and all(order) and sorted(order) == expected:
        sequence = sorted((p, a, n) for n in expected for p, a, _, _ in marks[n])
        if ([n for p, a, n in sequence] == expected
                and all(marks[r["num"]][0][0] == r["page"] for r in kept)
                and [n for _, n in sorted(positions)] != sorted(values)):
            edits[min(edits)]["printed_order"] = expected
    return [edits[i] for i in sorted(edits)]


def _tail_match(row, token, body, proof):
    if body.endswith(token):
        return True
    # Only accept an alternative spelling of a detached continuation at the
    # actual cited block. Retain the form matching the printed page.
    return (len(token) >= 80 and row.get("uid") == proof.get("continuation_uid")
            and not _URL.search(row["raw"]) and any(
                single_change(token, x) and re.findall(r"\d+", token) == re.findall(r"\d+", x)
                for x in (body[-k:] for k in range(len(token)-1, len(token)+2))))


def _check_residue(rows, edits, marks, text, page, pdf, event):
    """Reading-order errors sometimes place profile rows inside a numbered run."""
    from .reference_profiles import _Profile, _separate, _TRAIL, _ROLE
    profiles = {}
    complete = {r["num"]: edits.get(i, {}).get("after", r["raw"])
                for i, r in enumerate(rows) if _number(r)}
    for edit in edits.values():
        for slot in ("insert", "prepend"):
            for r in edit.get(slot, ()):
                complete[r["num"]] = r["raw"]
    for i, r in enumerate(rows):
        if i in edits or _number(r) or r.get("style") == "footnote":
            continue
        p, raw = r["page"], r["raw"]
        if not 1 <= p <= len(pdf):
            continue
        if not r.get("num") and 4 <= len(raw) <= 230 and not _TRAIL.search(raw):
            if not (re.match(r"(?:19|20)\d\d", key(raw)) or _ROLE.search(key(raw))):
                continue
            if p not in profiles:
                profiles[p] = _Profile(p, page, pdf)
            proof = _separate(raw, profiles[p])
            if proof:
                edits[i] = event(i, "profile_row", "drop", **proof)
        elif r.get("num") in complete and len(raw) > 200:
            # A split date can be mistaken for a second copy of number one
            # followed by a block of references already covered in full.
            ids = [int(m) for m in re.findall(r"\[(\d{1,3})\]", raw)]
            if len(ids) < 3 or ids != list(range(ids[0], ids[-1]+1)):
                continue
            run = [ids[0] - 1, *ids]
            if any(k not in complete or len(marks[k]) != 1 for k in run):
                continue
            token = key(raw)
            if token in key(text(p)) and token in key(" ".join(complete[k] for k in run)):
                edits[i] = event(i, "overlapping_block", "drop", covered_by=run)
