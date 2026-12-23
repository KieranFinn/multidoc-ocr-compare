"""Verify numbered bibliography breaks with adjacent printed ordinals and independent OCR."""
from __future__ import annotations

from collections import Counter, defaultdict
import re

from .fieldgate.apply import key
from .reference_margins import _folio

_NUM = re.compile(r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})[.)])(?=\s|[^\d]|$)")
_YEAR = re.compile(r"(?:19|20)\d{2}")
_IMPRINT = re.compile(
    r"(?m)^(?:\d{1,4}\s*)?[가-힣A-Za-z][가-힣A-Za-z0-9 ]{2,45}제\s*\d+권\s*제\s*\d+호"
    r"\s*\(\s*(?:19|20)\d\d년\s*\d+월\s*\)(?:\s+\d{1,4}(?=\s|$))?")
_LINK = re.compile(r"https?://[^\s]+$", re.I)
_DATE = re.compile(r"(?i)\b(?:received|revised|accepted)\b|수정일|투고일|게재확정")


def _number(text):
    m = _NUM.match(text)
    return int(m[1] or m[2]) if m else None


def _grid(pg):
    """Merge PDF text spans on the same baseline within a column only."""
    width, height = pg.rect.width, pg.rect.height
    if not width or not height or pg.rotation:
        return [], []
    cols = defaultdict(list)
    for block in pg.get_text("dict", flags=0)["blocks"]:
        for line in block.get("lines", ()):
            x, top, right, bottom = line["bbox"]
            value = "".join(s["text"] for s in line["spans"]).strip()
            if (not value or top < .10 * height or top >= .916 * height or bottom > .94 * height
                    or x < width * .48 and right > width * .525):
                continue
            cols[int(x >= width * .49)].append((top / height, x / width, value))
    result = []
    for c in range(2):
        rows = []
        for y, x, value in sorted(cols[c]):
            if not rows or abs(rows[-1][0] - y) > .0028:
                rows.append((y, []))
            rows[-1][1].append((x, value))
        result.append([(y, min(xs)[0], " ".join(t for _, t in sorted(xs))) for y, xs in rows])
    return result


def _continuation(prefix, number, prev, curr, across):
    """The printed head ends one column and the next number bounds the continuation."""
    left, right = (prev[1], curr[0]) if across else (curr[0], curr[1])
    if not left or not right or right[0][0] > .22:
        return
    seq = [i for i, (_, _, line) in enumerate(left) if _number(line) == number]
    if len(seq) != 1:
        return
    head = left[seq[0]:]
    cut = next((j for j, (_, _, t) in enumerate(head) if _DATE.match(t)), len(head))
    if key(" ".join(t for _, _, t in head[:cut])) != key(prefix):
        return
    stop = next((i for i, (_, _, s) in enumerate(right) if _number(s) is not None), None)
    if stop is None or stop > 6 or _number(right[stop][-1]) != number + 1:
        return
    if not stop:
        return ""
    if any(x < right[stop][1] + .004 for _, x, _ in right[:stop]):
        return
    tail = " ".join(t for _, _, t in right[:stop])
    if 6 <= len(key(tail)) <= 250 and not _DATE.search(tail):
        return tail


def _witness(tail, view):
    """Find a complete leading reading, with the same letters in two channels."""
    token = key(tail)
    confirmations = []
    for u in view["unified"]:
        votes, versions = set(), []
        for read in u.get("readings") or ():
            if not read.get("ch"):
                continue
            value = ""
            for line in (read.get("text") or "").splitlines()[:6]:
                if not value:
                    line = line.replace("\x00", " ").strip()
                    line = re.sub(r"^\d{1,4}\s+https?://doi\.org/\S+\s+", "", line)
                    line = _IMPRINT.sub("", line, count=1)
                value = (value + " " + line.strip()).strip()
                if key(value) == token:
                    votes.add(read["ch"])
                    versions.append(value)
                    break
                if not token.startswith(key(value)):
                    break
        if len(votes) >= 2:
            readable = [s for s in versions if not re.search(r"[\ue000-\uf8ff\ufffd\x00<>↑↓]", s)]
            if not readable:
                continue
            def priority(t):
                # PDF line breaks inside query parameters must not become spaces.
                address = re.search(r"https?://\S+", t)
                exact = bool(address and address[0] in re.sub(r"\s+", "", tail))
                return (exact, len(address[0]) if exact else 0, versions.count(t), t.count(" "), "』" in t)

            best = max(readable, key=priority)
            confirmations.append((u["uid"], best, sorted(votes)))
    if len(confirmations) == 1:
        return confirmations[0]


def _stitched(prefix, tail):
    if _LINK.search(prefix):
        # A broken URL requires a printed, visibly contiguous alphanumeric tail.
        if re.fullmatch(r"[\da-fA-F ]{12,80}", tail):
            return prefix + tail.replace(" ", "")
        return
    if not (tail.endswith((".", "。", ")")) or re.search(r"(?:19|20)\d{2}$", tail)
            or _LINK.search(tail)):
        return
    if re.search(r"[가-힣]$", prefix) and re.match(r"[가-힣]", tail):
        if prefix.split()[-1] in ("및", "등", "중", "그", "한", "본", "각", "두", "수", "시"):
            return prefix + " " + tail
        if re.search(r"(?:^|\s)[가-힣]$", prefix) or re.match(r"[가-힣][ .”\u2019\u0022]", tail):
            return prefix + tail
    return prefix + " " + tail


def _text(prefix, tail, value):
    # PDF text layers frequently collapse Korean word spacing.
    if "http" in tail or re.search(r"[가-힣\ue000-\uf8ff\ufffd]", tail):
        tail = value
    if re.search(r"[\ue000-\uf8ff\ufffd\x00]", tail):
        return
    return _stitched(prefix, tail)


def _strip_displaced(text, suffix):
    """Remove only the exact displaced reading. Keep punctuation and markup before it."""
    if not key(text).endswith(suffix):
        return
    for start in range(max(0, len(text) - 3 * len(suffix) - 32), len(text)):
        if text[start].isalnum() and key(text[start:]) == suffix:
            value = text[:start].rstrip()
            # An OCR engine may attach the running footer before the displaced tail.
            lines = value.splitlines()
            if len(lines) > 1 and re.fullmatch(
                    r"(?i)(?:\d+ +https?://doi\.org/\S+|journal of .{2,100}vol\..*\d{4}\) +\d+)",
                    lines[-1].strip()):
                value = "\n".join(lines[:-1]).rstrip()
            return value


def _split(row, number, printed, view):
    cuts = [m.start() for m in re.finditer(r"(?m)^[ \t]*(?=\[?\d{1,3}[.)\]])", row["raw"])
            if _number(row["raw"][m.start():]) == number + 1]
    if len(cuts) != 1 or key(row["raw"]) not in printed:
        return
    first, second = row["raw"][:cuts[0]].strip(), row["raw"][cuts[0]:].strip()
    if not all(_YEAR.search(t) and len(key(t)) >= 15 for t in (first, second)):
        return
    block = next((u for u in view["unified"] if u["uid"] == row["uid"]), {})
    variants = []
    for r in block.get("readings") or ():
        for t in (r.get("text") or "").splitlines():
            if _number(t) == number + 1 and key(t) == key(second) and r.get("ch"):
                variants.append((r["ch"], t.strip()))
    if len({c for c, _ in variants}) >= 2:
        second = max((t for _, t in variants), key=lambda s: s.count(" "))
        return first, dict(page=row["page"], uid=row["uid"], num=number + 1, raw=second)


def _pairs(rows, *, bridge=False):
    numbered = {i: q["num"] for i, q in enumerate(rows) if q.get("style") != "footnote"
                and isinstance(q.get("num"), int) and q["num"] and _number(q["raw"]) == q["num"]}
    counts = Counter(numbered.values())
    for i, num in numbered.items():
        if counts[num] != 1 or i + 1 >= len(rows):
            continue
        k = i + 1
        if rows[k].get("num") == num and _IMPRINT.match(rows[k]["raw"]):
            k += 1
        if bridge:
            while k < len(rows) and k <= i + 3 and rows[k].get("num") is None:
                k += 1
        if k in numbered and counts[numbered[k]] == 1:
            yield i, num, k, numbered[k], counts


def changes(rows, page, pdf):
    if not any(r.get("num") for r in rows) or not all(
            isinstance(r.get("raw"), str) and r.get("page") and r.get("uid") for r in rows):
        return []
    grids, margins, native, updates, pending = {}, {}, {}, {}, {}
    tails = {}

    def grid(p):
        if p not in grids:
            grids[p] = _grid(pdf[p-1])
        return grids[p]

    def printed(p):
        if p not in native:
            native[p] = key(pdf[p-1].get_text("text", flags=0))
        return native[p]

    def event(i, action, reason, **details):
        r = rows[i]
        return dict(index=i, page=r["page"], uid=r["uid"], action=action, reason=reason,
                    before=r["raw"], **details)

    for i, number, j, following, counts in _pairs(rows):
        item, other = rows[i], rows[j]
        text, p, q = item["raw"], item["page"], other["page"]
        if not p or not q or not 1 <= p <= q <= len(pdf) or q > p + 1:
            continue
        if following == number + 2 and not counts[number + 1] and "\n" in text and j == i + 1:
            pair = _split(item, number, printed(p), page(p))
            if pair:
                updates[i] = event(i, "replace", "printed_number_split", after=pair[0], insert=[pair[1]])
            continue
        if following != number + 1:
            continue
        marker = _IMPRINT.search(rows[j-1]["raw"])
        if marker and not _folio(marker[0], p, pdf, margins):
            continue
        if j != i + 1 and (not marker or rows[j-1]["page"] != p):
            continue
        prefix = (text[:marker.start()] if marker and j == i + 1 else text).rstrip()
        if (len(prefix) < 18 or not _YEAR.search(prefix)
                or not marker and (not prefix[-1].isalpha() or _LINK.search(prefix) or "doi" in prefix.lower())):
            continue
        tail = _continuation(prefix, number, grid(p), grid(q), p != q)
        witness = _witness(tail, page(q)) if tail else None
        if not witness:
            continue
        uid, value, channels = witness
        merged = _text(prefix, tail, value)
        if not merged or key(merged) != key(prefix) + key(value):
            continue
        if key(merged) in key(text) or any(k != i and key(merged) in key(r["raw"]) for k, r in enumerate(rows)):
            continue
        details = dict(after=merged, pages=sorted({p, q}), continuation_uid=uid, voices=channels,
                       next_num=following, next_uid=other["uid"])
        change = event(i, "replace", "printed_number_join", **details)
        tails[i] = key(tail)
        if marker:
            remainder = rows[j-1]["raw"][marker.end():].strip()
            if j != i + 1:
                pending[j-1] = (i, change, remainder)
                continue
            if remainder and key(remainder) != key(tail):
                continue
        updates[i] = change

    # A misassigned continuation must survive exactly once, under the right number.
    for k, (i, change, tail) in pending.items():
        token = key(tail)
        if token and not key(change["after"]).endswith(token):
            if not any(t != k and key(updates.get(t, {}).get("after", row["raw"])).endswith(token)
                       and _number(row["raw"]) for t, row in enumerate(rows)):
                continue
        updates[i] = change
        updates[k] = event(k, "drop", "imprint_with_tail", peer=i)

    # A page's first column and its second column can both start with a
    # continuation. Some OCR engines attach the latter to the preceding page.
    # Reassign only if both numbers and both printed tails are established.
    for i, number, j, following, counts in _pairs(rows):
        if i in updates or following != number + 1 or j != i + 1:
            continue
        p, q = rows[i]["page"], rows[j]["page"]
        if not 1 <= p <= q <= len(pdf) or q > p + 1:
            continue
        text = rows[i]["raw"]
        matches = [(k, tail) for k, tail in tails.items()
                   if k in updates and k != i and len(tail) >= 13 and abs(rows[k]["page"] - p) <= 1
                   and key(text).endswith(tail)]
        if len(matches) != 1:
            continue
        peer, wrong = matches[0]
        prefix = _strip_displaced(text, wrong)
        if not prefix or len(key(prefix)) < 16:
            continue
        tail = _continuation(prefix, number, grid(p), grid(q), p != q)
        if tail == "" and _LINK.search(prefix) and "\n" in text:
            # An uninterrupted URL at the foot of a column followed immediately
            # by the next printed number requires no continuation.
            block = next((u for u in page(p)["unified"] if u["uid"] == rows[i]["uid"]), {})
            voices = {s["ch"] for s in block.get("readings") or () if s.get("ch")
                      and key(prefix)[-32:] in key(s.get("text") or "")}
            if len(voices) >= 2:
                updates[i] = event(i, "replace", "swapped_continuation", peer=peer,
                                   after=prefix, pages=sorted({p, q}), voices=sorted(voices),
                                   next_num=following, next_uid=rows[j]["uid"])
            continue
        if not tail or key(tail) == wrong:
            continue
        witness = _witness(tail, page(q))
        if not witness:
            continue
        uid, value, channels = witness
        merged = _text(prefix, tail, value)
        if (merged and key(merged) == key(prefix) + key(value)
                and key(updates[peer]["after"]).endswith(wrong)):
            updates[i] = event(i, "replace", "swapped_continuation", peer=peer,
                               after=merged, pages=sorted({p, q}), voices=channels, next_num=following,
                               continuation_uid=uid, next_uid=rows[j]["uid"])

    _proven_runs(rows, updates, page, pdf, grid, margins, event)

    # A detached line from the top of a page can reappear after the whole
    # numbered list. Require the unique full item, next ordinal and page proof.
    for i, r in enumerate(rows):
        text = r.get("raw") or ""
        p = r.get("page")
        if (i in updates or r.get("num") is not None or r.get("style") == "footnote"
                or not p or not 1 <= p <= len(pdf) or len(text) > 220 or _number(text) or _DATE.search(text)):
            continue
        token = key(text)
        if re.match(r"^(?:V{2}\s+){3}\.\s*I\s+", text):
            # A broken watermark on a stitched OCR block can leave a second
            # copy of the exact first line, anchored to the previous page.
            anchor = next((b for b in page(p)["unified"] if b["uid"] == r["uid"]), {})
            link = anchor.get("cross_page") or {}
            clean = re.sub(r"^(?:V{2}\s+){3}\.\s*I\s+", "", text)
            if (link.get("role") == "tail" and link.get("pages") == [p, p+1] and p < len(pdf)
                    and len(key(clean)) >= 26 and printed(p+1).count(key(clean)) == 1):
                verified = _witness(clean, page(p+1))
                matches = [j for j, a in enumerate(rows) if a.get("num") and a.get("page") == p
                           and key(updates.get(j, {}).get("after", a["raw"])).endswith(key(clean))]
                if verified and verified[0] in link.get("joined", ()) and len(matches) == 1:
                    updates[i] = event(i, "drop", "joined_watermark", pages=[p, p+1],
                                       peer=matches[0], voices=verified[2])
                    continue
        if len(token) < 12:
            continue
        peers = []
        for j in range(i):
            t = rows[j]
            if not t.get("num") or t.get("page") not in (p-1, p) or t.get("style") == "footnote":
                continue
            value = updates.get(j, {}).get("after", t["raw"])
            if _number(value) != t["num"] or not key(value).endswith(token) or len(key(value)) < len(token) + 16:
                continue
            after = next((s for s in rows[j+1:] if s.get("num") != t["num"] and s.get("num")), None)
            if not after or after.get("page") != p or after["num"] != t["num"] + 1:
                continue
            if not 1 <= t["page"] <= len(pdf) or key(value)[:-len(token)][-14:] not in printed(t["page"]):
                continue
            if token in key(t["raw"]) and t["page"] == p and key(value) not in printed(p):
                continue
            peers.append(j)
        if len(peers) != 1 or printed(p).count(token) != 1:
            continue
        witness = _witness(text, page(p))
        if witness and witness[0] == r["uid"]:
            updates[i] = event(i, "drop", "numbered_continuation", peer=peers[0], voices=witness[2])
    _back_matter(rows, updates, page, pdf, printed, margins, event)
    return [updates[i] for i in sorted(updates)]


_EN_DATE = r"\d{1,2}\s+[A-Za-z]{3,9},?\s+(?:19|20)\d{2}"
_FIRST_REVISION = re.compile(r"(?i)\s+Received\s*:\s*" + _EN_DATE + r"\s+Revised\s*:\s*" + _EN_DATE + r"\s*\(1st\)\s*$")
_LATER = re.compile(r"(?i)" + _EN_DATE + r"\s*\([2-9](?:nd|rd|th)\)")
_LEGEND = re.compile(r"^(?:[A-Z①-⑳]\s*[:：]\s*[^,]{2,48},\s*){2,}[A-Z①-⑳]\s*[:：]\s*[^,]{2,48}\.?$")


def _back_matter(rows, updates, page, pdf, printed, margins, event):
    """Footer plus appendix legend, or submission dates split over several blocks."""
    last = max((i for i, r in enumerate(rows) if r.get("num") and r.get("style") != "footnote"
                and _number(r["raw"]) == r["num"]), default=-1)
    if last < 0:
        return
    end = rows[last]["page"]
    for i in range(last, len(rows)):
        r = rows[i]
        p, raw = r["page"], r["raw"]
        if i in updates or not 1 <= p <= len(pdf) or r.get("style") == "footnote":
            continue
        if i == last:
            hit = _FIRST_REVISION.search(raw.replace("\x00", " "))
            if not hit or hit.start() < 25:
                continue
            readings = page(p)["unified"]
            text = " ".join((u.get("main_text") or "").replace("\x00", " ") for u in readings)
            approval = re.search(r"(?i)Accepted\s*:\s*" + _EN_DATE + r"\s+\d인\s*익명\s*심사필", text)
            stamps = re.split(r"(?i)(?=revised)", hit[0], maxsplit=1)
            if (not approval or not all(key(t) in key(text) for t in stamps)
                    or not any(u["uid"] == r["uid"] and key(stamps[0]) in key(u.get("main_text") or "")
                               for u in readings) or "receivedrevisedaccepted" not in printed(p)):
                continue
            updates[i] = event(i, "trim", "split_editorial_dates", after=raw[:hit.start()].rstrip())
            for k in range(i + 1, len(rows)):
                row = rows[k]
                if (k not in updates and row.get("num") is None and row["page"] == p
                        and _LATER.fullmatch(row["raw"].strip()) and key(row["raw"]) in key(text)
                        and any(u["uid"] == row["uid"] and key(u.get("main_text") or "") == key(row["raw"])
                                for u in readings)):
                    updates[k] = event(k, "drop", "split_editorial_round", peer=i)
            continue
        if (p >= end and not r.get("num") and 8 <= len(raw) <= 48
                and re.fullmatch(r"[가-힣\s]+", raw) and "대학교" in raw):
            block = next((u for u in page(p)["unified"] if u["uid"] == r["uid"]), {})
            support = set()
            for reading in block.get("readings") or ():
                text = reading.get("text") or ""
                if len(re.findall(r"20\d\d년\s*\d\d?월", text)) < 2:
                    continue
                if any("교수" in line and ":" in line and key(line.split(":", 1)[1]).startswith(key(raw))
                       and re.search(r"20\d\d년", line) for line in text.splitlines()):
                    support.add(reading.get("ch"))
            if len(support - {None}) >= 2 and key(raw) in printed(p):
                updates[i] = event(i, "drop", "career_fragment", voices=sorted(support - {None}))
                continue
        if p <= end or r.get("num") is not None or len(raw) > 215:
            continue
        marker = _IMPRINT.match(raw)
        if not marker:
            continue
        units = page(p)["unified"]
        u = next((b for b in units if b["uid"] == r["uid"]), None)
        if not u or not any(b.get("type") == "Table" for b in units):
            continue
        line = (u.get("main_text") or "").strip().splitlines()
        if not line or key(marker[0]) not in key(line[-1]) or not _folio(line[-1], p, pdf, margins):
            continue
        tail = raw[marker.end():].strip()
        if tail and (p == len(pdf) or not (
                _folio(tail, p + 1, pdf, margins) or
                _LEGEND.fullmatch(tail) and key(tail) in printed(p + 1)
                and any(key(b.get("main_text") or "") == key(tail) for b in page(p+1)["unified"]))):
            continue
        updates[i] = event(i, "drop", "appendix_imprint", pages=[p, p+1] if tail else [p])


_PRINT_FOOTER = re.compile(r"(?i)\n[ \t]*(?:\d{1,4}\s*https?://doi\.org/|[^\n]{3,64}\bvol\.\s*\d+.*\bno\.)")
_CAREER_DATE = re.compile(r"(?:19|20)\d\d년\s*(?:\d{1,2}월\s*)?[:：]")


def _confirmed_head(row, head, view):
    """Require two independent readings in the original block and an exact printed head."""
    from .fieldgate.apply import plain
    token = key(head)
    if len(token) < 15:
        return
    u = next((b for b in view["unified"] if b["uid"] == row["uid"]), {})
    channels = set()
    choices = []
    for r in u.get("readings") or ():
        body = r.get("text") or ""
        if not r.get("ch") or token not in key(body):
            continue
        channels.add(r["ch"])
        for line in body.splitlines():
            if key(line) == token and not re.search(r"[\ue000-\uf8ff\ufffd\x00<>]", line):
                choices.append(line.strip())
    if len(channels) < 2:
        return
    # Keep previously corrected letters and punctuation if the published prefix agrees.
    original = plain(row["raw"].split("\n")[0]).strip()
    if key(original) == token:
        return original, sorted(channels)
    if choices:
        return max(choices, key=lambda v: (choices.count(v), v.count(" "))), sorted(channels)
    if not re.search(r"[\ue000-\uf8ff\ufffd\x00]", head):
        return head, sorted(channels)


def _proven_runs(rows, updates, page, pdf, grid, margins, event):
    """Resolve cycles of misplaced continuations as a group, including three or more columns."""
    from .reference_margins import _margin
    from .fieldgate.apply import plain, single_change
    loose = {key(row["raw"]) for row in rows if row.get("num") is None and row.get("style") != "footnote"}
    imprint = {i for i, r in enumerate(rows) if _PRINT_FOOTER.search(r["raw"])}
    if not loose and not imprint:
        return
    candidates, owners = {}, defaultdict(list)
    for i, k, j, following, _ in _pairs(rows, bridge=True):
        if following != k + 1:
            continue
        r, other = rows[i], rows[j]
        p, q = r["page"], other["page"]
        if (not 1 <= p <= q <= len(pdf) or q > p + 1
                or (r["uid"] == other["uid"] and not any(len(t) >= 12 and key(r["raw"]).endswith(t) for t in loose))):
            continue
        left = grid(p)[int(p != q)]
        starts = [a for a, t in enumerate(left) if _number(t[-1]) == k]
        if len(starts) != 1 or len(left) - starts[0] > 13:
            continue
        printed = " ".join(t[-1] for t in left[starts[0]:])
        tail = _continuation(printed, k, grid(p), grid(q), p != q)
        if not tail:
            continue
        confirmed = _confirmed_head(r, printed, page(p))
        witness = _witness(tail, page(q))
        if not confirmed or not witness:
            continue
        head, votes = confirmed
        uid, value, voices = witness
        joined = _text(head, tail, plain(value))
        if joined and "http" in tail:
            links = re.findall(r"https?://\S+", joined)
            printed_urls = re.sub(r"\s+", "", tail)
            if not links or any(t not in printed_urls for t in links):
                continue
        if (not joined or key(joined) != key(printed + tail)
                or not _YEAR.search(joined) or re.search(r"[\x00\ue000-\uf8ff\ufffd]", joined)):
            continue
        owners[key(tail)].append(i)
        old = r["raw"]
        if i in updates or key(joined) == key(old):
            continue
        tok, body = key(printed), key(old)
        residue, why = None, None
        if body.startswith(tok):
            residue = body[len(tok):]
        elif i in imprint and key(old.splitlines()[0])[:14] == tok[:14]:
            # At a running footer, the whole preceding printed line is independently corroborated.
            residue = key("\n".join(old.splitlines()[1:]))
        elif (key(tail) in loose and (single_change(tok, body)
                or len(tok) == len(body) >= 25 and sum(a != b for a, b in zip(tok, body)) <= 2
                or body.startswith(tok[:18]) and body.endswith(key(tail))
                and _duplicated_span(body, key(joined)))):
            residue = ""
            why = "verified_reading"
        if residue is None:
            continue
        if i in imprint:
            if p not in margins:
                margins[p] = _margin(pdf[p-1])
            markers = [s for s in margins[p] if len(s) >= 15 and residue.startswith(s)
                       and ("httpsdoiorg" in s or "vol" in s and "no" in s)]
            if markers:
                residue = residue[len(max(markers, key=len)):]
                why = "printed_imprint"
        if (key(tail) in loose and len(_CAREER_DATE.findall(old)) >= 2
                and re.search(r"학사|석사|박사|초빙교수", old)):
            pivot = _CAREER_DATE.search(old)
            if pivot and key(old[:pivot.start()]) == tok:
                residue = ""
                why = "career_overlap"
        if (residue and _CAREER_DATE.search(old) and re.search(r"학사|석사|박사", old) and p < len(pdf)
                and (key(tail) in loose or any(t != i and key(v["raw"]).endswith(key(tail))
                                             for t, v in enumerate(rows)))):
            # OCR can append the first degree on the next page to an unfinished entry.
            # Require the same dated line in print and in two readings on that page.
            date = _CAREER_DATE.search(old)
            role = key(old[date.start():])
            if (len(role) >= 16 and key(old[:date.start()].rstrip(" \n•·ㆍ-")) in (tok, tok + "준회원", tok + "정회원")
                    and role in key(pdf[p].get_text("text", flags=0))
                    and any(len({r["ch"] for r in block.get("readings") or () if r.get("ch")
                                 and role in key(r.get("text") or "")}) >= 2 for block in page(p+1)["unified"])):
                residue = ""
                why = "career_overlap"
        if not residue and not why and key(tail) not in loose and not imprint:
            if not any(other != i and key(s["raw"]).endswith(key(tail)) for other, s in enumerate(rows)):
                continue
        if residue and len(residue) < 12:
            continue
        candidates[i] = (residue, event(i, "replace", "verified_number_run", after=joined,
                                        pages=sorted({p, q}), voices=voices, head_voices=votes,
                                        continuation_uid=uid, next_uid=other["uid"], next_num=following,
                                        evidence=why or "printed_break"))
    # No disappearing evidence. A displaced suffix must be held by exactly
    # one other verified numbered entry after every change in the group.
    while True:
        unsafe = set()
        for i, (tail, change) in candidates.items():
            if not tail:
                continue
            owners_here = [j for j in owners[tail] if j != i]
            if len(owners_here) != 1:
                unsafe.add(i)
                continue
            j = owners_here[0]
            owner = candidates[j][1] if j in candidates else updates.get(j, {})
            if owner.get("action") == "drop" or not key(owner.get("after", rows[j]["raw"])).endswith(tail):
                unsafe.add(i)
                continue
            change.update(peer=j, evidence="displaced")
        if not unsafe:
            break
        for i in unsafe:
            del candidates[i]
    updates.update({i: change for i, (_, change) in candidates.items()})


def _duplicated_span(old, new):
    extra = len(old) - len(new)
    if not 12 <= extra <= 140:
        return False
    return any(old[p:p+extra] in new and old[:p] + old[p+extra:] == new
               for p in range(12, min(len(new), 700)))
