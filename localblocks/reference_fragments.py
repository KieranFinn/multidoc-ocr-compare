"""Recover interleaved entries only when their old fragments can be placed.

A two-column OCR union may contain the first line of one work and the end
of another. Check coverage in both directions before replacing either item.
"""

from __future__ import annotations

import itertools
import re
from collections import defaultdict
from difflib import SequenceMatcher
from html import unescape

from .reference_forms import (
    COMPLETE,
    boundary,
    retrieval_address,
    separable,
    sequence_number,
    sufficient,
)
from .reference_inventory import LINK, YEAR, key

_TYPES = {"dated", "publication", "doi_publication", "quoted", "judgment", "web"}


def _strong(e, j, runs):
    if (
        e.printed
        and len(e.standalone) >= 2
        and e.kind == "web"
        and re.fullmatch(r"[가-힣A-Z][^/]{2,55}[(（](?:www\.|https?://)\S+[)）][.]?", e.raw)
    ):
        return True
    if (
        e.printed
        and len(e.standalone) >= 2
        and e.kind == "directory"
        and re.fullmatch(r"https?://\S+\s+/\s+\S.{1,60}", e.raw)
    ):
        return True
    return (
        e.printed
        and len(e.channels) >= 2
        and e.kind in _TYPES
        and len(e.token) >= 20
        and YEAR.search(e.raw)
        and sufficient(e, j, runs)
        and (e.standalone or len(e.lines) > 1)
        and (COMPLETE.search(e.raw) or len(e.standalone) >= 2)
    )


def _variant_group(t, eligible, entries, uid):
    """Allow a dropped interior line or a single OCR glyph in one box.

    Both endpoints and every number must agree with the printed group. A
    fuzzy title match is never sufficient to replace an existing record.
    """
    if not uid or len(t) < 36:
        return []
    possible = {j for j in eligible if entries[j].uid == uid and entries[j].standalone}
    for start in sorted(possible):
        if t[:9] != entries[start].token[:9]:
            continue
        whole = ""
        for j in range(start, start + 5):
            if j not in possible or j > start and not boundary(entries[j - 1], entries[j]):
                break
            whole += entries[j].token
            if len(whole) > len(t) + min(48, 0.30 * len(t)):
                break
            if j == start or len(whole) < len(t) or t[-8:] != whole[-8:]:
                continue
            if re.findall(r"\d+", t) != re.findall(r"\d+", whole):
                continue
            changes = [
                op
                for op in SequenceMatcher(None, t, whole, autojunk=False).get_opcodes()
                if op[0] != "equal"
            ]
            if (
                1 <= len(changes) <= j - start + 1
                and all(
                    op == "insert"
                    and (
                        d - c <= 32
                        or d - c <= 42
                        and j == start + 1
                        and all(
                            len(entries[k].standalone) >= 2
                            and len(entries[k].token) >= 84
                            and entries[k].token[:20] in t
                            and entries[k].token[-9:] in t
                            and YEAR.search(entries[k].raw)
                            for k in (start, j)
                        )
                    )
                    for op, a, b, c, d in changes
                )
                and all(
                    len(entries[k].standalone) >= 2 and entries[k].token[:10] in t
                    for k in range(start, j + 1)
                )
            ):
                return list(range(start, j + 1))
            if len(changes) != 1:
                continue
            op, a, b, c, d = changes[0]
            if (
                op == "insert"
                and not any(ch.isdigit() for ch in whole[c:d])
                or op == "replace"
                and b - a == d - c
                and 1 <= b - a <= 2
                and t[a:b].isalpha()
                and whole[c:d].isalpha()
                and all(len(entries[k].standalone) >= 2 for k in range(start, j + 1))
            ):
                return list(range(start, j + 1))
    return []


def _trace(t, p, lookup, entries):
    """Tile one existing row with unique prefixes, suffixes or whole works."""
    placements = []
    while t and len(placements) < 4:
        hits = []
        for j, start in lookup.get(t[:12], ()):
            e = entries[j]
            if abs(p - e.page) > 1 or start and j in (v[0] for v in placements):
                continue
            text = e.token
            size = min(len(t), len(text) - start)
            length = next((i for i in range(12, size) if t[i] != text[start + i]), size)
            if length >= 12 and (not start or start + length == len(text)):
                hits.append((length, j, start))
        if not hits:
            return []
        length, j, start = max(hits)
        if sum(n == length for n, _, _ in hits) != 1:
            return []
        placements.append((j, start, start + length))
        t = t[length:]
    return [] if t else placements


def _components(edges):
    reverse = defaultdict(set)
    for i, hits in edges.items():
        for j in hits:
            reverse[j].add(i)
    unseen = set(edges)
    while unseen:
        current = [min(unseen)]
        contributors = set()
        targets = set()
        while current:
            i = current.pop()
            if i not in unseen:
                continue
            unseen.remove(i)
            contributors.add(i)
            for j in edges[i] - targets:
                targets.add(j)
                current.extend(reverse[j] & unseen)
        yield contributors, targets


def clipped_after_repeat(rows, tokens, entries, pairs):
    """The first line of a two-work OCR union may also exist in full.

    Retain that complete row. Restore its neighbour only if the short
    readings are subsequences of two consecutive printed works and each
    has a unique start, the same numbers and an independent end.
    """
    if not any("\n" in r["raw"] for r in rows):
        return {}
    exact = {j for i, j in pairs.items() if tokens[i] == entries[j].token}
    taken = set(pairs.values())
    out = {}
    for i, r in enumerate(rows):
        if (
            i in pairs
            or len(tokens[i]) < 105
            or r["raw"].count("\n") != 1
            or any(r.get(k) for k in ("manual", "source_review", "num", "printed_structure"))
        ):
            continue
        a, b = map(key, r["raw"].split("\n"))
        if min(len(a), len(b)) < 46:
            continue
        for j in exact:
            k = j + 1
            if k >= len(entries) or k in taken or k in out:
                continue
            left, right = entries[j], entries[k]
            if (
                left.uid != r.get("uid")
                or left.uid != right.uid
                or left.page != right.page
                or left.page != r["page"]
                or abs(left.start.x - right.start.x) > 0.008
            ):
                continue
            if not all(
                e.printed
                and len(set(e.standalone) & set(e.channels)) >= 2
                and YEAR.search(e.raw)
                and not LINK.search(e.raw)
                and not sequence_number(e.raw)
                and len(e.token) >= 80
                and e.token.startswith(t[:20])
                and e.token.endswith(t[-9:])
                and re.findall(r"\d+", t) == re.findall(r"\d+", e.token)
                and sum(1 for h in entries if h.token.startswith(t[:20])) == 1
                for e, t in ((left, a), (right, b))
            ):
                continue
            if not any(h != i and b[:20] in t for h, t in enumerate(tokens)) and _variant_group(
                tokens[i], {j, k}, entries, left.uid
            ) == [j, k]:
                right.kind = right.kind or "publication"
                out[k] = [i]
                break
    return out


def _confirmed_carry(row, entry):
    printed = row.get("printed_structure") or {}
    full = key(printed.get("full_text"))
    return bool(
        full
        and printed.get("source") == "printed_boundary_and_ocr"
        and (
            full == entry.token
            or entry.token.startswith(full)
            and len(full) >= 0.80 * len(entry.token)
            and len(entry.channels) >= 2
            and re.match(r"(?i)^(?:https?://(?:dx\.)?doi\.org/|doi\b)", entry.lines[-1].text)
        )
    )


def _tail_variant(tail, work, page):
    """One OCR reading can lose a letter of the DOI after a page turn."""
    old = work[1]
    if len(old) < 80 or len(old) != len(tail) + 1 or "doi" not in tail or old[:50] != tail[:50]:
        return False
    change = next((j for j, c in enumerate(tail) if c != old[j]), None)
    if (
        change is None
        or not old[change].isalpha()
        or change < old.rfind("doi")
        or old[change + 1 :] != tail[change:]
    ):
        return False
    from .reference_inventory import Witnesses

    readings = Witnesses(page(work[2])).text.values()
    return sum(old in s for s in readings) >= 2 and any(tail in s for s in readings)


def crossed_columns(rows, tokens, entries, page):
    """Undo rotations of column heads and tails in a two-column bibliography.

    Some OCR unions read page A's left column followed by page B's left
    column. A complete prefix is then followed by a different work's exact
    suffix. Require a connected set of at least three misjoined records and
    an independently checked print boundary. No generic string slicing.
    """
    if (
        not any(r.get("printed_structure") for r in rows)
        or not any(e.start.col for e in entries)
        or sum((e.page, e.start.col) != (e.lines[-1].p, e.lines[-1].col) for e in entries) < 2
    ):
        return {}
    spans = {}
    first = defaultdict(list)
    for j, e in enumerate(entries):
        if (
            not e.printed
            or not e.channels
            or e.kind not in _TYPES
            or len(e.token) < 32
            or sequence_number(e.raw)
            or not YEAR.search(e.raw)
            or e.token in tokens
        ):
            continue
        pieces = [(k, list(lines)) for k, lines in itertools.groupby(e.lines, key=lambda l: (l.p, l.col))]
        if len(pieces) > 2:
            continue
        head = "".join(key(l.text) for l in pieces[0][1])
        tail = e.token[len(head) :]
        if len(head) < 16 or not e.token.startswith(head) or tail and len(tail) < 8:
            continue
        spans[j] = (head, tail, e.lines[-1].p)
        first[head[:12]].append(j)
    ends = defaultdict(list)
    for j, (head, tail, p) in spans.items():
        if tail:
            ends[tail].append((j, 1))
            ends[head].append((j, 0))
    edges = {}
    portions = {}
    for i, t in enumerate(tokens):
        if len(t) < 24 or any(rows[i].get(k) for k in ("manual", "source_review", "num")):
            continue
        options = []
        for j in first[t[:12]]:
            head = spans[j][0]
            if not t.startswith(head) or abs(rows[i]["page"] - entries[j].page) > 1:
                continue
            rest = t[len(head) :]
            candidates = ends.get(rest, [])
            if not candidates and "doi" in rest and len(rest) >= 79:
                candidates = [
                    (k, 1)
                    for k, s in spans.items()
                    if s[1] and len(entries[k].channels) >= 2 and _tail_variant(rest, s, page)
                ]
            for k, a in candidates:
                if k != j and abs(entries[k].page - entries[j].page) <= 2:
                    options.append((j, k, a))
        if len(options) == 1:
            j, k, a = options[0]
            edges[i] = {j, k}
            portions[i] = [(j, 0), (k, a)]
    rebuilt = {}
    for prior, targets in _components(edges):
        if not 3 <= len(prior) <= 12 or not 3 <= len(targets) <= 12 or len(prior) > len(targets):
            continue
        if (
            sum(bool(spans[j][1]) for j in targets) < 2
            or max(targets) - min(targets) > 36
            or sum(len(entries[j].channels) < 2 for j in targets) > 1
        ):
            continue
        pieces = defaultdict(list)
        for i in prior:
            for k, a in portions[i]:
                pieces[k, a].append(i)
        for i, t in enumerate(tokens):
            if i in prior or len(t) < 16 or any(rows[i].get(k) for k in ("manual", "source_review", "num")):
                continue
            attach = [
                (j, a)
                for j in targets
                for a in (0, 1)
                if spans[j][a] == t
                and (
                    rows[i].get("uid") == entries[j].uid
                    or _confirmed_carry(rows[i], entries[j])
                    or a == 1
                    and entries[j].page + 1 == rows[i]["page"] == spans[j][2]
                )
            ]
            if len(attach) == 1:
                pieces[attach[0]].append(i)
        affected = {i for ids in pieces.values() for i in ids}
        confirmed = {j for j in targets if any(_confirmed_carry(rows[i], entries[j]) for i in affected)}
        if not confirmed or any(not pieces[j, 0] for j in targets):
            continue
        if any(
            (
                tokens[i] in {spans[j][0], spans[j][1]}
                or entries[j].token[:20] in tokens[i]
                or entries[j].token in tokens[i]
            )
            for j in targets
            for i in range(len(rows))
            if i not in affected
        ):
            continue
        for j in targets:
            e = entries[j]
            if not any(rows[i].get("uid") == e.uid for i in pieces[j, 0]) and j not in confirmed:
                break
            if (
                spans[j][1]
                and not pieces[j, 1]
                and not (
                    len(e.channels) >= 2
                    and (
                        j in confirmed
                        or len(spans[j][0]) >= 80
                        and re.search(r"(?i)\bdoi\s*:\s*10[.]\d{4,9}/\S+$", e.raw)
                    )
                )
            ):
                break
            if len(e.channels) < 2 and (not spans[j][1] or not pieces[j, 1]):
                break
        else:
            for j in targets:
                rebuilt[j] = sorted(set(pieces[j, 0] + pieces[j, 1]))
    return rebuilt


def realign(rows, tokens, free, entries, pairs, used, runs, frequencies, restored=()):
    """Return verified old-index sets for the unrepresented printed entries."""
    if not free:
        return {}
    available = {j for j, e in enumerate(entries) if j not in used and frequencies[e.token] == 1}
    eligible = {j for j in available if _strong(entries[j], j, runs)}
    if not eligible:
        return {}
    paired = {j: i for i, j in pairs.items() if tokens[i] == entries[j].token}
    clipped = {}
    for i, j in pairs.items():
        if j in paired:
            continue
        t, e = tokens[i], entries[j]
        if (
            e.standalone
            and _strong(e, j, runs)
            and len(t) >= 32
            and t[:14] == e.token[:14]
            and t[-12:] == e.token[-12:]
            and len(t) < len(e.token)
            and re.findall(r"\d+", t) == re.findall(r"\d+", e.token)
            and all(
                op in {"equal", "insert"}
                for op, *_ in SequenceMatcher(None, t, e.token, autojunk=False).get_opcodes()
            )
        ):
            clipped[j] = i
    lookup = defaultdict(list)
    for j in eligible | paired.keys() | clipped.keys() | set(restored):
        e = entries[j]
        # The tail of a work can start at a hanging line, never arbitrarily
        # in the middle of a word. Most old unions preserve the printed line.
        starts = {0}
        if j in eligible:
            offset = 0
            for line in e.lines[:-1]:
                offset += len(key(line.text))
                starts.add(offset)
        for start in starts:
            if start + 12 <= len(e.token):
                lookup[e.token[start : start + 12]].append((j, start))

    placements, edges, variants = {}, {}, {}
    for i in sorted(free):
        t = tokens[i]
        if len(t) < 12 or rows[i].get("num") or sequence_number(rows[i]["raw"]):
            continue
        marks = _trace(t, rows[i]["page"], lookup, entries)
        targets = {j for j, _, _ in marks} & eligible
        if targets:
            if any(j in clipped and (a or b != len(entries[j].token)) for j, a, b in marks):
                continue
            placements[i], edges[i] = marks, targets | {j for j, _, _ in marks if j in clipped}
        elif not marks:
            uid = rows[i].get("uid")
            choices = {
                j
                for j in available
                if entries[j].uid == uid
                and entries[j].printed
                and len(entries[j].channels) >= 2
                and len(entries[j].token) >= 16
                and (j in eligible or separable(entries[j], j, runs))
            }
            group = _variant_group(t, choices, entries, uid)
            if group:
                variants[i] = group

    rebuilt = {}
    for prior, targets in _components(edges):
        mixed = any(len(placements[i]) > 1 for i in prior)
        if not mixed:
            # Never fold two distinct publications together because the PDF
            # layout joined them. A hanging continuation has no new author.
            if len(targets) != 1 or len(prior) != 2:
                continue
            j = next(iter(targets))
            head, tail = sorted(prior, key=lambda i: placements[i][0][1])
            degree = (
                rows[head]["page"] == rows[tail]["page"]
                and rows[head].get("uid") == rows[tail].get("uid") == entries[j].uid
                and len(entries[j].standalone) >= 2
                and re.match(r"^(?:국내)?(?:석|박)사(?:학위)?논문[,，. ]", rows[tail]["raw"])
            )
            if (
                placements[head][0][2] != placements[tail][0][1]
                or not degree
                and (
                    entries[j].lines[-1].p == entries[j].page
                    or rows[head]["page"] + 1 != rows[tail]["page"]
                    or COMPLETE.search(rows[head]["raw"])
                    or YEAR.search(rows[tail]["raw"])
                )
            ):
                continue
        if any(
            len(placements[i]) == 1
            and placements[i][0][2] == len(entries[placements[i][0][0]].token)
            and placements[i][0][1] == 0
            for i in prior
        ):
            continue
        if max(targets) - min(targets) > 36:
            continue
        for j in targets:
            e = entries[j]
            spans = [(a, b) for i in prior for k, a, b in placements[i] if k == j]
            if not any(a == 0 and b >= min(24, 0.32 * len(e.token)) for a, b in spans):
                break
            # Require the physical start and an unambiguous reading. Keep
            # unassigned older fragments instead of duplicating their text.
            if j in clipped:
                continue
            if not any(
                rows[i].get("uid") == e.uid or rows[i]["page"] == e.page and e.token[:20] in tokens[i]
                for i in prior
            ):
                break
            if any(
                (e.token[:18] in tokens[i] or e.token[-18:] in tokens[i])
                and (e.uid == rows[i].get("uid") or e.token[:18] in tokens[i])
                for i in free - prior
            ):
                break
            if LINK.search(e.raw) and not any(e.token == tokens[i] for i in prior):
                covers = sorted(spans)
                complete = (
                    covers[0][0] == 0
                    and covers[-1][1] == len(e.token)
                    and all(a[1] >= b[0] for a, b in itertools.pairwise(covers))
                )
                continued = (
                    e.page != e.lines[-1].p
                    and e.lines[-1].p == e.page + 1
                    and re.search(r"https?://\s*$", e.start.text, re.IGNORECASE)
                    and re.match(r"^[A-Za-z0-9-]+[.]", e.lines[1].text)
                    and len(e.channels) >= 2
                )
                # An OCR union can contain all lines of a second paper
                # except its final DOI. The exact split must stop at the
                # preceding printed line and the missing DOI must be unique.
                identifier = (
                    e.kind == "doi_publication"
                    and len(e.lines) >= 3
                    and re.fullmatch(
                        r"(?i)(?:https?://(?:dx\.)?doi\.org/|doi:\s*)10\.\d{4,9}/\S+", e.lines[-1].text
                    )
                    and e.page == e.lines[-1].p
                    and len(covers) == 1
                    and covers[0] == (0, len(e.token) - len(key(e.lines[-1].text)))
                    and len(e.token) >= 72
                    and len(e.channels) >= 2
                    and any(
                        len(placements[i]) == 2
                        and rows[i].get("uid") == e.uid
                        and not rows[i].get("manual")
                        and not rows[i].get("source_review")
                        for i in prior
                    )
                    and not any(key(e.lines[-1].text) in t for t in tokens)
                )
                directory = (
                    e.kind == "directory"
                    and complete
                    and len(e.standalone) >= 2
                    and sum(entries[k].kind == "directory" for k in targets) >= 2
                )
                separate = (
                    complete
                    and len(e.standalone) >= 2
                    and e.kind == "web"
                    and any(
                        k in paired and entries[k].uid != e.uid for i in prior for k, _, _ in placements[i]
                    )
                )
                if not (
                    directory
                    or identifier
                    or separate
                    or len(e.lines) >= 2
                    and (len(e.standalone) >= 2 or complete or continued)
                ):
                    break
        else:
            for j in targets:
                rebuilt[j] = sorted(i for i in prior if j in edges[i])
                if j in clipped:
                    rebuilt[j].insert(0, clipped[j])
    for i, group in variants.items():
        if any(
            j in rebuilt or any(entries[j].token in t for h, t in enumerate(tokens) if h != i)
            for j in group
        ):
            continue
        for j in group:
            rebuilt[j] = [i]
    return rebuilt


def duplicate_fragment(i, pairs, entries, rows, tokens, removed=()):
    """An extra adjacent reading of the same physical start, cut short."""
    t = tokens[i]
    uid = rows[i].get("uid")
    prior = i - 1
    if (
        i >= 2
        and prior in removed
        and rows[prior].get("uid") == rows[i - 2].get("uid")
        and tokens[i - 2] == tokens[prior] + t
    ):
        prior = i - 2
    if (
        i
        and uid
        and len(t) >= 12
        and not rows[i].get("num")
        and rows[prior]["page"] + 1 == rows[i]["page"]
        and tokens[prior].endswith(t)
        and len(tokens[prior]) >= len(t) + 28
        and not rows[i].get("manual")
        and not rows[i].get("source_review")
        # The last printed line of a cross-page entry can occur again as
        # the first block on the new page. Prove the whole suffix in both.
        and any(
            e.printed
            and len(e.channels) >= 2
            and e.page == rows[prior]["page"]
            and e.lines[-1].p == rows[i]["page"]
            and e.lines[-1].y < 0.23
            and key(e.lines[-1].text) == t
            and len(e.token) >= len(t) + 22
            and tokens[prior].endswith(e.token[-len(t) - 22 :])
            for e in entries
        )
    ):
        return True
    if not uid or len(t) < 24 or rows[i].get("num"):
        return False
    for h in (i - 1, i + 1):
        if h not in pairs or rows[h].get("uid") != uid or rows[h]["page"] != rows[i]["page"]:
            continue
        e = entries[pairs[h]]
        if not e.printed or not e.channels or e.uid != uid or not 0.30 <= len(t) / len(e.token) <= 0.91:
            continue
        if t != tokens[h][: len(t)] or t[:16] != e.token[:16]:
            continue
        if (
            sum(v.token.startswith(t[:16]) for v in entries) == 1
            and len(tokens[h]) - len(t) >= 12
            and not COMPLETE.search(rows[i]["raw"])
        ):
            return True
    return False


def supported_fields(originals, result, proof):
    """Move individually verified fields out of clipped/mixed input rows.

    The complete printed work is the authority. Transfer a title only if
    uniquely present, corroborated by author and year, and separated from
    the journal. This never replaces the printed string or its location.
    """
    from .reference_inventory import clean

    kept = set(proof["retained"])
    completed = {ev["index"] for ev in proof["events"] if ev["action"] == "complete"}
    tokens = [key(r["raw"]) for r in result]
    proposed = defaultdict(list)
    for i, r in enumerate(originals):
        if i in kept or r.get("style") == "footnote":
            continue
        checked = r.get("printed_structure") or {}
        full = key(checked.get("full_text"))
        if (
            full
            and tokens.count(full) == 1
            and full.endswith(key(r["raw"]))
            and len(full) > len(key(r["raw"]))
            and r["page"] == checked.get("last_page")
        ):
            j = tokens.index(full)
            if j in {event["index"] for event in proof["events"]}:
                fields = {
                    k: r[k]
                    for k in checked.get("fields", ())
                    if k in r
                    and k
                    in {
                        "title",
                        "authors",
                        "authors_raw",
                        "source",
                        "year",
                        "volume",
                        "issue",
                        "pages",
                        "editor",
                        "publisher",
                        "container_title",
                    }
                }
                if fields:
                    proposed[j].append((i, dict(fields, printed_structure=checked)))
                    continue
        title = key(r.get("title"))
        year = str(r.get("year") or "")
        authors = r.get("authors") or []
        if (
            len(title) < 9
            or not authors
            or not re.fullmatch(r"(?:18|19|20)\d\d[a-z]?", year)
            or not isinstance(authors[0], str)
        ):
            continue
        positions = [j for j, token in enumerate(tokens) if title in token]
        if len(positions) != 1:
            # Two books sometimes share a title. Prefer the one carrying
            # the rest of this reference's own printed journal and year.
            imprint = key(r.get("source"))
            positions = [
                p
                for p in positions
                if len(imprint) >= 4 and imprint in tokens[p].partition(title)[2] and year in tokens[p]
            ]
            if len(positions) != 1:
                continue
        j = positions[0]
        if j in completed:
            continue
        dest = result[j]
        token = tokens[j]
        first = key(authors[0])
        if (
            not first
            or len(first) < 2
            or year not in token
            or not token.startswith(first)
            or abs(r["page"] - dest["page"]) > 1
            or LINK.search(r["title"])
        ):
            continue
        journal = key(r.get("source"))
        current = key(dest.get("title"))
        separate = (
            len(journal) >= 3 and any(c.isalpha() for c in journal) and journal in token.partition(title)[2]
        )
        existing = key(dest.get("source"))
        if "<sub>" not in (dest.get("title") or "") and "<sub>" in (r.get("title") or ""):
            continue
        if (
            proof["retained"][j] is not None
            and current
            and current in token
            and (
                not separate
                or len(existing) >= 5
                and existing in token.partition(current)[2]
                and existing not in title
                or current in title
                and not title.startswith(current)
                or len(title) < len(current)
                and journal not in current
            )
        ):
            continue
        if (
            proof["retained"][j] is not None
            and len(existing) >= 3
            and existing in title
            and existing in token.partition(current)[2]
            and not separate
        ):
            continue
        if (
            current
            and len(existing) >= 3
            and existing in token.partition(current)[2]
            and existing in title
            and existing not in current
            and not separate
            and len(current) > 8
            and current not in key(authors[0])
        ):
            continue
        if not separate and not (
            len(title) > len(current) and len(title) >= 14 and token.startswith(key(r["raw"])[:16])
        ):
            continue
        updates = {}
        if (
            not current
            or len(title) > len(current)
            or current not in token
            or separate
            and (journal in current or current == title or title not in current)
        ):
            updates["title"] = clean(r["title"])
        if separate and (updates or current == title):
            for field in ("source", "volume", "issue", "pages"):
                value = r.get(field)
                part = key(str(value or ""))
                if part and part in token.partition(title)[2]:
                    updates[field] = clean(value) if isinstance(value, str) else value
        if updates and (not dest.get("year") or str(dest.get("year")) not in token):
            updates["year"] = r["year"]
        if re.search(r"(?i)\((?:master['’]s thesis|doctoral dissertation)\)", r.get("title") or ""):
            continue
        if (
            "[paper presentation]" in dest.get("raw", "").lower()
            and "[paper presentation]" not in (dest.get("title") or "").lower()
        ):
            continue
        if (
            "[paper presentation]" in (r.get("title") or "").lower()
            and "[paper presentation]" not in (dest.get("title") or "").lower()
        ):
            continue
        delta = {k: v for k, v in updates.items() if v != dest.get(k)}
        if delta:
            proposed[j].append((i, delta))
    restored = []
    for j, choices in proposed.items():
        if len(choices) != 1:
            continue
        i, delta = choices[0]
        result[j] = dict(result[j], **delta)
        restored.append({"index": j, "old": i, "fields": sorted(delta)})
    if restored:
        proof["supported_fields"] = restored


def same_block_copies(rows, tokens, entries, pairs, free):
    """Only one physical start, but an OCR union emitted overlapping copies.

    Require the full book or article in two OCR channels. An imperfect
    duplicate may omit the journal and volume; every remaining character
    must occur in order and the publication's endpoints must agree.
    """
    seen = defaultdict(list)
    for e in entries:
        if len(e.token) >= 28:
            seen[e.token[:18]].append(e)
    for h, j in pairs.items():
        e = entries[j]
        if (
            len(e.standalone) < 2
            or not e.printed
            or len(e.token) < 28
            or tokens[h] != e.token
            or len(seen[e.token[:18]]) != 1
            or e.uid != rows[h].get("uid")
            or rows[h].get("num")
            or not YEAR.search(e.raw)
        ):
            continue
        for i in free:
            t = tokens[i]
            if (
                rows[i].get("uid") == e.uid
                and rows[i]["page"] == e.page
                and len(t) >= 55
                and len(t) == len(e.token)
                and t[-35:] == e.token[-35:]
                and t[:6] == e.token[:6]
                and sum(a != b for a, b in zip(t, e.token)) <= 2
                and re.findall(r"\d+", t) == re.findall(r"\d+", e.token)
                and sum(v.token.endswith(t[-35:]) for v in entries) == 1
                and not LINK.search(rows[i]["raw"])
                and not rows[i].get("num")
            ):
                yield i
                continue
            if (
                rows[i].get("uid") != e.uid
                or rows[i]["page"] != e.page
                or rows[i].get("num")
                or t[:18] != e.token[:18]
                or t[-6:] != e.token[-6:]
                or not 0.72 * len(e.token) <= len(t) <= len(e.token)
            ):
                continue
            if t == e.token or all(
                op in {"equal", "insert"}
                for op, *_ in SequenceMatcher(None, t, e.token, autojunk=False).get_opcodes()
            ):
                yield i


def _line_partition(row, entries, choices):
    """Match an entire multi-line cell to a run of independent physical rows.

    A website label can differ between OCR engines, but not its address.
    No line is discarded, and a bare URL cannot start a new row here.
    """
    lines = [s.strip() for s in row["raw"].splitlines() if s.strip()]
    if len(lines) < 2:
        return []
    available = set(choices)
    for start in choices:
        if start + len(lines) - 1 not in available or entries[start].uid != row.get("uid"):
            continue
        group = []
        for k, line in enumerate(lines, start):
            e = entries[k]
            if (
                k not in available
                or e.uid != row.get("uid")
                or not e.printed
                or not e.channels
                or not e.standalone
                and len(e.channels) < 2
                or sequence_number(e.raw)
            ):
                break
            prior, printed = key(unescape(line)), e.token
            if e.kind == "web":
                a = re.search(r"https?://[^\s<>),，]+", unescape(line), re.IGNORECASE)
                b = re.search(r"https?://[^\s<>),，]+", e.raw, re.IGNORECASE)
                if not a or not b:
                    break
                old_url = re.split(r"[,，)]", unescape(line)[a.start() :], maxsplit=1)[0].replace(" ", "")
                # A corrupt separator inside a www. host is not an alternative
                # URL. Only the printed punctuation may replace one such glyph.
                host_error = (
                    re.match(r"(?i)^https?://www[^\x00-\x7f]", old_url)
                    and re.sub(r"(?i)^(https?://www)[^\x00-\x7f]", r"\1.", old_url) == b[0]
                )
                # An access date may be printed tight against a URL in
                # one reading and separated by a space in another.
                before_access = re.split(r"\((?:검색일|접속일)", b[0], maxsplit=1)[0]
                if (
                    not (a[0] == b[0] or old_url == b[0] or host_error or a[0] == before_access)
                    or len(key(line[: a.start()])) < 2
                    or len(key(e.raw[: b.start()])) < 2
                    or not COMPLETE.search(e.raw)
                ):
                    break
                if prior != printed and (
                    len(e.channels) < 2
                    and SequenceMatcher(None, prior, printed, autojunk=False).ratio() < 0.97
                    or len(e.channels) < 3
                    and re.findall(r"\d+", prior) != re.findall(r"\d+", printed)
                ):
                    break
            elif e.kind in {"statute", "record", "publication", "judgment", "dated"}:
                if not e.standalone:
                    break
                # A different Han glyph or two syllables in the same
                # name should not cause an extra entry to be appended.
                if prior.replace("ᆞ", "") != printed.replace("ᆞ", "") and (
                    e.kind not in {"publication", "dated"}
                    or not YEAR.search(e.raw)
                    or len(prior) != len(printed)
                    or len(prior) < 14
                    or sum(a != b for a, b in zip(prior, printed)) > (2 if len(printed) >= 20 else 1)
                    or re.findall(r"\d+", prior) != re.findall(r"\d+", printed)
                ):
                    break
                if e.kind in {"statute", "judgment"} and not re.search(
                    r"\d+호[.,]?$|판결$|결정$|법률 제\d+호, .+법[.]", e.raw
                ):
                    break
                if e.kind in {"publication", "dated"} and not (
                    YEAR.search(e.raw) and COMPLETE.search(e.raw)
                ):
                    break
            else:
                break
            group.append(k)
        if (
            len(group) == len(lines)
            and sum(len(entries[j].channels) >= 2 for j in group) >= max(1, int(0.6 * len(lines)))
            and (
                sum(entries[j].kind in {"web", "statute", "record", "judgment"} for j in group)
                >= len(group) - 1
                and (len(group) >= 3 or all(len(entries[j].channels) >= 2 for j in group))
                or all(
                    entries[j].kind in {"dated", "publication"}
                    and entries[j].standalone
                    and (
                        len(entries[j].channels) >= 2 or re.search(r"[「『][^」』]+[」』]", entries[j].raw)
                    )
                    for j in group
                )
                and all(boundary(entries[j], entries[j + 1]) for j in group[:-1])
            )
        ):
            return group
    return []


def structured_partition(row, entries, choices):
    """Unpack a court list or a table without discarding any substantive text."""
    raw = row["raw"]
    if not (
        raw.count("법원") + raw.count("헌재") + raw.count("재판소") >= 2 or "\n" in raw or "<table" in raw
    ):
        return []
    heading = re.match(r"^\s*[<〈〔\[]\s*(?:대법원|헌법재판소)\s*판례\s*[>〉〕\]]", raw)
    raw = raw[heading.end() :] if heading else raw
    if not heading and "\n" in raw:
        group = _line_partition(row, entries, choices)
        if group:
            return group
    text = key(unescape(re.sub(r"(?i)</?(?:table|tbody|tr|td|th)\b[^>]*>", "", raw)))
    available = set(choices)
    for j in choices:
        first = entries[j]
        if not text.startswith(first.token) or first.uid != row.get("uid"):
            continue
        group = []
        rest = text
        while rest and j in available:
            e = entries[j]
            if (
                not e.printed
                or len(e.channels) < 2
                or not e.standalone
                or not e.token
                or e.uid != first.uid
                or not rest.startswith(e.token)
                or e.kind not in {"judgment", "statute", "publication", "record", "web", "dated"}
            ):
                break
            if e.kind != "judgment" and (len(e.standalone) < 2 or not COMPLETE.search(e.raw)):
                break
            group.append(j)
            rest = rest[len(e.token) :]
            j += 1
        if rest or len(group) < 2:
            continue
        if all(entries[k].kind == "judgment" and YEAR.search(entries[k].raw) for k in group):
            return group
        if (
            not heading
            and len(group) >= 4
            and sum(entries[k].kind in {"web", "record", "statute"} for k in group) >= len(group) - 1
            and all(boundary(entries[k], entries[k + 1]) for k in group[:-1])
        ):
            return group
    return []


def directory_partition(row, entries, choices):
    """One large OCR cell with a run of distinct web resources.

    Confirm the entire normalized span, including each URL, in the same
    sequence. Repeated identical links within a printed directory are
    represented once. Preserve all source occurrences in the audit.
    """
    raw = row["raw"]
    if len(LINK.findall(raw)) < 4:
        return []
    available = set(choices)
    original = key(raw)
    for j in choices:
        if not original.startswith(entries[j].token):
            continue
        rest, occupied = original, []
        while rest and j in available:
            e = entries[j]
            if (
                e.uid != row.get("uid")
                or not e.printed
                or len(e.channels) < 2
                or not e.standalone
                or e.kind not in {"web", "link", "directory"}
                or len(re.findall(r"(?:https?://(?:www\.)?|www\.)", e.raw, re.IGNORECASE)) != 1
            ):
                break
            if not rest.startswith(e.token):
                # OCR may repeat the final line of a wrapped URL, e.g.
                # reading the last lower-case L as a one in the duplicate.
                prev = entries[j - 1]
                if not occupied or len(prev.lines) < 2:
                    break
                tail = key(prev.lines[-1].text)
                if (
                    len(tail) < 10
                    or not rest[len(tail) :].startswith(e.token)
                    or rest[1 : len(tail)] != tail[1:]
                    or rest[0] not in "1li"
                    or tail[0] not in "1li"
                ):
                    break
                rest = rest[len(tail) :]
            occupied.append(j)
            rest = rest[len(e.token) :]
            j += 1
        if not rest and len(occupied) >= 4:
            return occupied
    return []


def clipped_entries(rows, entries, page=None):
    """Recover one omitted span inside a work, without adding a second copy.

    A reading can drop the italic line of a title (or publisher) but retain
    the pages or URL. Require the entire existing text on both sides of the
    gap in the same physical entry. A missing tail needs additional proof.
    """
    if len(rows) < 3 or len(entries) < 3:
        return {}
    tokens = [key(row["raw"]) for row in rows]
    by_start = defaultdict(list)
    for i, row in enumerate(rows):
        if (
            len(tokens[i]) >= 14
            and row.get("uid")
            and "\n" not in row["raw"]
            and not row.get("source_review")
            and not row.get("manual")
        ):
            by_start[row["page"], row["uid"], tokens[i][:9]].append(i)
    combined = "".join(tokens)
    # A university and degree are often repeated verbatim. A competing
    # suffix is already accounted for if it completes a different printed
    # work in its own block. Never waive the check for a detached fragment.
    verified = {(e.page, e.uid, e.token) for e in entries if e.printed and len(e.channels) >= 2}
    verified.update(
        (e.page, e.uid, key(e.start.text) + key(e.lines[-1].text))
        for e in entries
        if e.printed
        and len(e.channels) >= 2
        and len(e.lines) == 3
        and e.standalone
        and "학위논문" in key(e.lines[-1].text)
        and e.lines[1].x - e.start.x > 0.009
        and len(key(e.start.text)) >= 16
    )
    assigned = {
        h
        for h in range(1, len(rows))
        if rows[h].get("uid")
        and rows[h].get("uid") == rows[h - 1].get("uid")
        and rows[h]["page"] == rows[h - 1]["page"]
        and YEAR.search(rows[h - 1]["raw"])
        and (rows[h]["page"], rows[h]["uid"], tokens[h - 1] + tokens[h]) in verified
    }
    candidates = defaultdict(list)
    for e in entries:
        if (
            not e.printed
            or not e.standalone
            or not e.channels
            or len(e.token) < 18
            or not YEAR.search(e.raw)
            or len(e.raw) > 650
            or e.start.p != e.lines[-1].p
        ):
            continue
        # A damaged protocol must not make a neighbouring resource on
        # the same host look like a variant of this one. Require the
        # entire remainder, including the access date, in its own block.
        if (
            len(e.standalone) >= 2
            and len(e.channels) >= 2
            and e.token not in combined
            and retrieval_address(e.raw)
        ):
            suffix = re.sub("^https?(?=://)", "", e.raw, flags=re.IGNORECASE)
            for i in by_start.get((e.page, e.uid, key(suffix)[:9]), ()):
                if (
                    not rows[i].get("printed_structure")
                    and not rows[i].get("num")
                    and rows[i]["raw"].strip() == suffix
                ):
                    candidates[i].append(e)
        possible = by_start.get((e.page, e.uid, e.token[:9]), ())
        if not possible or e.token in combined:
            continue
        for i in possible:
            raw, old, full = rows[i]["raw"], tokens[i], e.token
            checked = rows[i].get("printed_structure") or {}
            if checked and key(checked.get("full_text")) != full:
                continue
            if not checked and e.kind not in {"publication", "dated", "web", "doi_publication", "quoted"}:
                continue
            gap = len(full) - len(old)
            if gap < 4 or sequence_number(raw) != sequence_number(e.raw):
                continue
            pos = next((k for k, c in enumerate(old) if c != full[k]), len(old))
            if pos < 9 or full[pos + gap :] != old[pos:]:
                continue
            # For a shared author and year, reject any other physical
            # position that can account for the same start and ending.
            suffix = len(old) - pos
            a, b = LINK.search(raw), LINK.search(e.raw)
            same_address = a and b and suffix >= 16 and key(raw[a.start() :]) == key(e.raw[b.start() :])
            if len(e.channels) < 2 and not (same_address and sequence_number(raw) and pos >= 15):
                continue
            if suffix < 4 and (
                pos < 18 or len(e.channels) < 2 or not COMPLETE.search(e.raw) and not LINK.search(e.raw)
            ):
                continue
            if not any(c.isalpha() for c in full[pos : pos + gap]):
                continue
            if a and not same_address:
                continue
            if (
                not YEAR.search(raw)
                or len(full) > 5 * len(old)
                or (len(old) < 22 and (not e.standalone or len(e.channels) < 2))
            ):
                continue
            if any(
                h != i
                and (
                    other.startswith(old[: max(14, pos)])
                    or len(other) >= 8
                    and other in full
                    and other not in old
                    and (h not in assigned or tokens[h - 1] in full)
                )
                for h, other in enumerate(tokens)
            ):
                continue
            if any(
                alt is not e
                and (
                    alt.token.startswith(old[: max(14, pos)])
                    or len(alt.token) >= 12
                    and alt.token in full
                    and alt.token not in old
                )
                for alt in entries
            ):
                continue
            candidates[i].append(e)
    for i, e in _line_completions(rows, tokens, entries, page):
        if e not in candidates[i]:
            e.kind = e.kind or "publication"
            candidates[i].append(e)
    return {i: choices[0] for i, choices in candidates.items() if len(choices) == 1}


def joined_fragments(rows, edits, entries):
    """Reunite exact hanging lines split off by the upstream item reader.

    An indented line can also be another publication. Require corroborated
    physical boundaries, an intact author/date start, and a dependent tail.
    Both input rows must be adjacent and unchanged by all earlier steps.
    """
    if len(rows) < 3 or len(entries) < 3:
        return edits
    lookup = defaultdict(list)
    for e in entries:
        if (
            e.printed
            and len(e.lines) >= 2
            and len(e.channels) >= 2
            and e.kind in {"dated", "publication", "doi_publication", "web", "quoted"}
            and not sequence_number(e.raw)
            and YEAR.search(e.raw)
        ):
            lookup[e.uid].append(e)
    if not lookup:
        return edits
    kept = {i for i, e, a in edits if a == "keep"}
    tokens = [key(r["raw"]) for r in rows]
    out = []
    for i, entry, action in edits:
        if (
            not i
            or i not in kept
            or i - 1 not in kept
            or not out
            or out[-1] != (i - 1, None, "keep")
            or any(
                rows[h].get("manual") or rows[h].get("source_review") or rows[h].get("num")
                for h in (i - 1, i)
            )
        ):
            out.append((i, entry, action))
            continue
        found = []
        for h, t in ((i - 1, i), (i, i - 1)):
            a, b = rows[h], rows[t]
            head, tail = tokens[h], tokens[t]
            if len(head) < 16 or len(tail) < 5 or not YEAR.search(a["raw"]):
                continue
            if h > t and not re.match(r"(?i)^[<(（]?(?:https?://|doi\b|10\.\d+)", b["raw"]):
                continue
            for e in lookup[a.get("uid")]:
                if (
                    e.page != a["page"]
                    or e.lines[-1].p != b["page"]
                    or len(e.token) < len(head) + len(tail)
                    or not e.token.startswith(head)
                    or not e.token.endswith(tail)
                ):
                    continue
                cuts = [
                    k for k in range(1, len(e.lines)) if "".join(key(l.text) for l in e.lines[:k]) == head
                ]
                if len(cuts) != 1:
                    continue
                start = e.lines[cuts[0]]
                if (
                    start.x - e.start.x < 0.009
                    or start.col != e.start.col
                    or re.match(r"^[_—―─-]{2,}", b["raw"])
                ):
                    continue
                rest = "".join(l.text for l in e.lines[cuts[0] :])
                complete = head + tail == e.token
                address = re.match(r"(?i)^[<(（]?(?:https?://|doi\s*:|10\.\d{4,})", rest)
                locator = (
                    address
                    and not LINK.search(a["raw"])
                    and (
                        complete
                        or e.lines[-1].p > e.page
                        and key(e.lines[-1].text) == tail
                        and len(tail) >= 12
                    )
                )
                if not locator:
                    # A complete date on the second row is normally a new
                    # publication. Only allow dates inside access locators.
                    degree = bool(re.search(r"(?:대학원|학위논문|[석박]사\s*논문)", b["raw"]))
                    if (
                        not e.standalone
                        or YEAR.search(b["raw"])
                        or LINK.search(b["raw"])
                        or not (degree or not COMPLETE.search(a["raw"]) and complete)
                    ):
                        continue
                    if not complete and not (
                        len(e.standalone) >= 1
                        and len(tail) >= 8
                        and (
                            len(head) >= 22
                            or (
                                degree
                                and len(head) >= 16
                                and a.get("uid") == b.get("uid")
                                and len(e.lines) == 3
                                and len(e.channels) >= 2
                                and "학위논문" in tail
                            )
                        )
                        and key(e.lines[-1].text) == tail
                    ):
                        continue
                if any(
                    k not in (i - 1, i) and (e.token in s or len(s) >= 12 and s in e.token)
                    for k, s in enumerate(tokens)
                ):
                    continue
                found.append(e)
        if len(found) == 1:
            out[-1] = (i - 1, found[0], "merge")
        else:
            out.append((i, entry, action))
    return out


def _distinct_start(e):
    """An author and publication date must precede any access locator."""
    before_link = LINK.split(e.raw, 1)[0]
    year = YEAR.search(before_link)
    if not year or not 2 <= len(key(before_link[: year.start()])) <= 155:
        return False
    if re.search(r"(?i)(?:\b(?:the|in|of|or|for|and|to|a|an|with|by)|[-/,])$", e.raw):
        return False
    return bool(
        re.match(r"^[가-힣一-鿿豈-﫿A-ZÀ-Þ]", before_link)
        and re.search(r"[(（,，.]\s*$", before_link[: year.start()])
        and len(key(before_link[year.end() :])) >= 6
    )


def overlapping_lists(rows, tokens, free, entries, pairs, used, frequencies):
    """Resolve overlapping OCR unions without replacing an intact singleton.

    For example the reader can emit A+B, B, and A+B+C together. Require
    exact consecutive printed partitions of every mixed row, including all
    digits, and a unique physical occurrence of each constituent work.
    """
    if not free or len(entries) < 2:
        return {}
    exact = {j for i, j in pairs.items() if tokens[i] == entries[j].token}
    starts = defaultdict(list)
    for j, e in enumerate(entries):
        if (
            e.printed
            and len(e.token) >= 16
            and len(e.channels) >= 2
            and e.standalone
            and (e.kind in _TYPES or j in exact)
            and frequencies[e.token] == 1
        ):
            starts[e.token[:14]].append(j)
    edges = {}
    for i in free:
        row = rows[i]
        t = tokens[i]
        if len(t) < 32 or row.get("manual") or row.get("source_review"):
            continue
        # A page/box counter can be emitted as an isolated leading '1'.
        # Only discard it in an otherwise entirely unnumbered bibliography,
        # where another row independently supplies the second work.
        counter = bool(row.get("num"))
        if counter:
            if not (
                row["style"] == "authoryear"
                and str(row["num"]) == "1"
                and re.match(r"^1\s+[가-힣A-Z]", row["raw"])
                and not any(h != i and other.get("num") for h, other in enumerate(rows))
                and not any(sequence_number(e.raw) for e in entries)
            ):
                continue
            t = t[1:]
        candidates = []
        for first in starts.get(t[:14], ()):
            if entries[first].page != row["page"]:
                continue
            text = t
            for j in range(first, min(first + 64, len(entries))):
                e = entries[j]
                if (
                    j not in starts.get(text[:14], ())
                    or not text.startswith(e.token)
                    or j in used
                    and j not in exact
                    or not (
                        _distinct_start(e)
                        or (
                            len(e.standalone) >= 2
                            and re.match(r"^_{2,}[.]\s*(?:18|19|20)\d\d[a-z]?[.(]", e.raw)
                            and len(e.token) >= 16
                            and re.search(r"[,，.。]$", e.raw)
                            and not LINK.search(e.raw)
                        )
                    )
                ):
                    break
                text = text[len(e.token) :]
                if not text:
                    if j > first and (not counter or set(range(first + 1, j + 1)) <= exact):
                        candidates.append(set(range(first, j + 1)))
                    break
        if len(candidates) == 1:
            edges[i] = candidates[0]
    rebuilt = {}
    for prior, group in _components(edges):
        fresh = group - exact
        if not fresh or not all(js & fresh for i, js in edges.items() if i in prior):
            continue
        if not (group & exact or len(prior) > 1 or all(len(entries[j].standalone) >= 2 for j in group)):
            continue
        if any(
            any(
                h not in prior
                and (
                    e.token in t
                    or len(t) >= 14
                    and t in e.token
                    or len(t) >= 30
                    and t[:18] == e.token[:18]
                    and t[-12:] == e.token[-12:]
                )
                for h, t in enumerate(tokens)
            )
            for e in (entries[j] for j in fresh)
        ):
            continue
        for j in fresh:
            rebuilt[j] = sorted(i for i in prior if j in edges[i])
    return rebuilt


def _line_completions(rows, tokens, entries, page=None):
    """Recognize a preserved author line ending at the page or column turn.

    A period after the year cannot prove that the title was present. Require
    exact source lines up to the cut, independent readings of both parts,
    and no other row accounting for the omitted portion.
    """
    heads = defaultdict(list)
    for i, row in enumerate(rows):
        if (
            len(tokens[i]) >= 14
            and row.get("uid")
            and "\n" not in row["raw"]
            and not any(row.get(k) for k in ("source_review", "manual", "printed_structure"))
        ):
            heads[row["page"], tokens[i][:13]].append(i)
    for e in entries:
        if (
            not e.printed
            or len(e.lines) < 2
            or len(e.channels) < 2
            or not 32 <= len(e.token) <= 560
            or not YEAR.search(e.raw)
            or len(LINK.findall(e.raw)) > 1
            or "@" in e.raw
            or not (COMPLETE.search(e.raw) or LINK.search(e.raw) and re.search(r"[\w/]$", e.raw))
            or e.kind
            and e.kind not in _TYPES
        ):
            continue
        for i in heads.get((e.page, e.token[:13]), ()):
            old = tokens[i]
            row = rows[i]
            if (
                page is not None
                and e.lines[1].p != e.page
                and row["uid"] == e.uid
                and not row.get("num")
                and not e.token.startswith(old)
                and len(key(e.start.text)) == len(old)
                and _ocr_alternate(e, row, page)
            ):
                old = key(e.start.text)
            if (
                len(e.token) - len(old) < 9
                or not e.token.startswith(old)
                or LINK.search(row["raw"])
                or sequence_number(row["raw"]) != sequence_number(e.raw)
            ):
                continue
            pos, cut = 0, None
            for k, line in enumerate(e.lines[:-1], 1):
                pos += len(key(line.text))
                if pos == len(old):
                    cut = k
                    break
            if cut is None:
                continue
            prior, first = e.lines[cut - 1], e.lines[cut]
            turn = (prior.p, prior.col) != (first.p, first.col)
            header = re.search(r"(?:\b|[(（])(?:18|19|20)\d\d[a-z]?[)）]?[.,]?\s*$", row["raw"])
            numbered = sequence_number(e.raw)
            if not header and not (turn and (YEAR.search(row["raw"]) or numbered)):
                continue
            if row["uid"] != e.uid and not (header and turn and len(old) >= 28 and len(e.channels) >= 3):
                continue
            if not turn and not (first.x - e.start.x >= 0.009 and len(e.channels) >= 3):
                continue
            tail = " ".join(l.text for l in e.lines[cut:])
            if (
                sequence_number(tail)
                or re.search(r"(?i)^(?:abstract|keywords|references|received|accepted|저자소개)", tail)
                or re.search(r"[(（](?:19|20)\d\d[a-z]?[)）]", tail)
                and YEAR.search(row["raw"])
                or re.match(r"^.{2,70}?[,.]\s*(?:19|20)\d\d[.,]\s", tail)
                or not e.kind
                and not numbered
            ):
                continue
            rest = e.token[len(old) :]
            if any(
                k != i
                and (
                    old in t
                    or rest in t
                    or len(t) >= 9
                    and t in e.token
                    or len(rest) > 28
                    and (rest[:24] in t or rest[-24:] in t and rest[:14] in t)
                )
                for k, t in enumerate(tokens)
            ):
                continue
            if any(
                d is not e and (d.token.startswith(old) or len(d.token) > 12 and d.token in rest)
                for d in entries
            ):
                continue
            yield i, e


def verified_tails(rows, edits, entries):
    """Identify a second copy made from the end of an already restored work.

    A recurrent ending such as a degree is insufficient. Require its own
    physical line at a page/column turn or a long unique verbatim suffix.
    """
    retained = [
        (i, key(rows[i]["raw"]))
        for i, _, a in edits
        if a == "keep" and not any(rows[i].get(k) for k in ("num", "manual", "source_review"))
    ]
    tails = {}
    for _, work, _ in edits:
        if not work or not work.printed or len(work.channels) < 2 or len(work.lines) < 2:
            continue
        last = work.lines[-1]
        for i, t in retained:
            row = rows[i]
            if (
                row["page"] != last.p
                or len(t) < 6
                or len(t) + 14 > len(work.token)
                or not work.token.endswith(t)
                or any(e.token == t for e in entries)
            ):
                continue
            checked = row.get("printed_structure") or {}
            if checked and key(checked.get("full_text")) != work.token:
                continue
            natural = (
                (last.p != work.page or last.col != work.start.col)
                and key(last.text) == t
                and sum(key(line.text) == t and line.p == last.p for e in entries for line in e.lines) == 1
            )
            unique = (
                len(t) >= 22
                and (work.uid == row.get("uid") or last.p > work.page)
                and sum(t in e.token for e in entries) == 1
            )
            if natural or unique:
                tails[i] = work
    return tails


def remove_overhangs(rows, edits, entries):
    """Keep a restored author's first line out of the preceding work.

    Also handle the mirror image, where an orphaned last line starts the
    next row. Only trim when the remainder is itself an attested citation.
    """
    if not edits:
        return edits
    tokens = [key(r["raw"]) for r in rows]
    pos = {id(e): j for j, e in enumerate(entries)}
    kept = {i for i, e, a in edits if a == "keep"}
    tails = verified_tails(rows, edits, entries)
    changes = dict.fromkeys(tails)
    confirmed = {}
    for origin, work, action in edits:
        if (
            not work
            or id(work) not in pos
            or not work.printed
            or not work.channels
            or len(work.lines) < 2
            or len(work.token) < 36
            or not YEAR.search(work.raw)
        ):
            continue
        j = pos[id(work)]
        first = key(work.start.text)
        last = key(work.lines[-1].text)
        for i in kept:
            if (
                i in changes
                or rows[i].get("num")
                or rows[i].get("manual")
                or rows[i].get("source_review")
                or rows[i].get("uid") != work.uid
                and not (
                    j + 1 < len(entries)
                    and rows[i].get("uid") == entries[j + 1].uid
                    and rows[i]["page"] == work.lines[-1].p
                )
            ):
                continue
            checked = rows[i].get("printed_structure") or {}
            t = tokens[i]
            if t == first and len(t) >= 24 and len(work.channels) >= 2 and len(t) + 15 < len(work.token):
                if sum(d.token.startswith(t) for d in entries) == 1 and rows[i].get("uid") == work.uid:
                    if checked:
                        if (
                            key(checked.get("full_text")) != work.token
                            or i in confirmed.values()
                            or id(work) in confirmed
                        ):
                            continue
                        confirmed[id(work)] = i
                        work.fragments = list(
                            dict.fromkeys(
                                [i] + (work.fragments or ([origin] if origin is not None else []))
                            )
                        )
                    changes[i] = None
                continue
            if len(first) >= 14 and t.endswith(first) and work.token.startswith(first):
                rest = t[: -len(first)]
                candidates = [d for d in entries if d.uid == work.uid and d.token == rest]
                if not candidates and j and not checked and "\n" in rows[i]["raw"]:
                    prior = entries[j - 1]
                    match = prior.token
                    if (
                        prior.uid == work.uid
                        and len(rest) >= 48
                        and match.startswith(rest)
                        and LINK.search(prior.raw)
                        and key(LINK.split(prior.raw, 1)[0]) == rest
                    ) or (
                        prior.uid == work.uid
                        and len(rest) > 55
                        and rest[:22] == match[:22]
                        and rest[-18:] == match[-18:]
                        and re.findall(r"\d+", rest) == re.findall(r"\d+", match)
                        and abs(len(match) - len(rest)) == 1
                        and SequenceMatcher(None, rest, match, autojunk=False).ratio() > 0.99
                    ):
                        candidates = [prior]
                    elif j >= 2 and entries[j - 2].uid == prior.uid == work.uid and len(rest) > 56:
                        both = entries[j - 2].token + prior.token
                        if (
                            rest[:24] == both[:24]
                            and rest[-24:] == both[-24:]
                            and both in tokens
                            and len(both) > len(rest)
                            and all(
                                op in ("equal", "insert")
                                for op, *_ in SequenceMatcher(
                                    None, rest, both, autojunk=False
                                ).get_opcodes()
                            )
                            and any(tokens[h] == both for h in kept - {i})
                        ):
                            changes[i] = None
            elif len(last) >= 14 and t.startswith(last) and j + 1 < len(entries):
                rest = t[len(last) :]
                candidates = [d for d in entries[j + 1 : j + 2] if d.token == rest]
            else:
                continue
            if len(candidates) != 1:
                continue
            target = candidates[0]
            if (
                target.printed
                and target.channels
                and YEAR.search(target.raw)
                and len(target.token) >= 18
                and not any(h != i and target.token in v for h, v in enumerate(tokens))
                and not any(e and e.token == target.token for _, e, _ in edits)
            ):
                if checked:
                    if (
                        target.uid != rows[i]["uid"]
                        or checked.get("full_text")
                        and key(checked["full_text"]) != target.token
                        or any(
                            key(str(rows[i].get(k) or "")) not in target.token
                            for k in checked.get("fields", [])
                        )
                    ):
                        continue
                    changes[i] = (i, target, "complete")
                else:
                    changes[i] = (i, target, "realign")
    resolved = []
    for i, e, a in edits:
        if id(e) in confirmed:
            resolved.append((confirmed[id(e)], e, "complete"))
        elif i not in changes:
            resolved.append((i, e, a))
        elif changes[i] is not None:
            resolved.append(changes[i])
    return resolved


def _end_section(e, tail, page, pdf):
    """Require a long continuous excerpt of a separate abstract on the next sheet."""
    from . import reference_inventory as inv

    p = e.lines[-1].p + 1
    if p > len(pdf) or len(tail) < 210:
        return False
    view = page(p)
    if not view or not view.get("unified"):
        return False
    headers = [
        key(u.get("main_text"))
        for u in view["unified"]
        if u.get("type") in ("Section-header", "Page-header")
    ]
    if not headers or any(inv.ref_heading(s) for s in headers):
        return False
    native = "".join(key(l.text) for l in inv.sheet(pdf[p - 1], p, view))
    if not (
        any(inv.STOP.fullmatch(s) for s in headers)
        or "abstract" in native[:120]
        or native.startswith("부록")
        or re.search(r"key(?:word|term)|주제어|핵심어|키워드|중심어|motscl[ée]s", native)
    ):
        return False
    # Verify across the whole suffix. Incidental matches at the start or
    # end, and a single similar article title, cannot pass this check.
    chunks = [tail[k : k + 13] for k in range(0, len(tail) - 12, 8)]

    def covered(text, optical=False):
        hit = [s in text for s in chunks]
        return sum(hit) >= len(hit) * (0.70 if optical else 0.76) and (
            optical
            or any(hit[:7])
            and any(hit[-8:])
            and not re.search("0{10}", "".join("1" if q else "0" for q in hit))
        )

    return covered(native) and sum(covered(t, True) for t in inv.Witnesses(view).text.values()) >= 2


def _terminal_parts(group):
    from . import reference_inventory as inv
    from .reference_forms import classify

    if len(group) == 1:
        return group
    if all(
        e.kind in {"publication", "dated", "quoted", "web", "doi_publication"}
        and (YEAR.search(e.raw) or LINK.search(e.raw) and len(key(LINK.split(e.raw, 1)[0])) >= 4)
        for e in group
    ):
        return group
    # Flat English lists sometimes give every continuation the same
    # margin. A new quoted title after a proper name is a separate start.
    joined = []
    for e in group:
        if not joined or re.match(r'^[A-Z][a-zA-Z-]+(?: [A-Z][a-zA-Z-]+){1,3},\s*[“"]', e.raw):
            joined.append(e)
            continue
        prev = joined[-1]
        if not (
            e.uid == prev.uid
            and e.page == prev.page
            and (
                re.match(r"^(?i:pages?\s+\d|of |between |https?://)", e.raw)
                or re.fullmatch(r"[A-Z ]{10,70}", e.raw)
            )
            and not (LINK.search(prev.raw) and LINK.search(e.raw))
        ):
            return []
        lines = prev.lines + e.lines
        voices = sorted(set(prev.channels) & set(e.channels))
        if len(voices) < 2:
            return []
        obj = inv.Entry(
            lines,
            uid=prev.uid,
            box=prev.box,
            raw=inv._stitch(lines, []),
            token=prev.token + e.token,
            channels=voices,
            tag=prev.tag,
        )
        obj.kind = classify(obj) or ("web" if LINK.search(obj.raw) else "publication")
        joined[-1] = obj
    if not all(YEAR.search(e.raw) and len(e.token) >= 30 for e in joined):
        return []
    return joined


def _printed_copy(i, text, rows, current, last, page, pdf):
    """Only discard the extra reading if the full original survives once."""
    from . import reference_inventory as inv

    p = rows[i]["page"]
    fields = (rows[i].get("printed_structure") or {}).get("fields", ())
    for h, _, action in current:
        if h == i or action != "keep" or rows[h]["page"] != p:
            continue
        other = rows[h]
        token = key(other["raw"])
        if (
            len(token) < 22
            or not text.startswith(token)
            or not (YEAR.search(other["raw"]) or LINK.search(other["raw"]))
        ):
            continue
        if any(rows[i].get(k) != other.get(k) for k in fields):
            continue
        # A whole short run can have been appended twice. Every part
        # also has to survive as a separate, consecutive record.
        copies = [token]
        for k in range(h + 1, min(len(rows), h + 5)):
            next_token = key(rows[k]["raw"])
            if (
                rows[k]["page"] != p
                or k == i
                or len(next_token) < 22
                or not text.startswith(next_token, len(token))
                or not any(j == k and a == "keep" for j, _, a in current)
            ):
                break
            token += next_token
            copies.append(next_token)
        if not _end_section(last, text[len(token) :], page, pdf):
            continue
        view = page(p)
        if not view:
            continue
        native = "".join(key(l.text) for l in inv.sheet(pdf[p - 1], p, view))
        channels = inv.Witnesses(view).text.values()
        if native.count(token) == 1 and all(any(s in t for t in channels) for s in copies):
            return True
    return False


def _hanging_doi(row, text, page, pdf):
    """A short first line may have been separated from hanging DOI lines."""
    from . import reference_inventory as inv

    p = row["page"]
    view = page(p)
    if not view or "doiorg10" not in text:
        return None
    sheet = inv.sheet(pdf[p - 1], p, view)
    starts = [j for j, l in enumerate(sheet) if len(key(l.text)) >= 18 and text.startswith(key(l.text))]
    if len(starts) != 1:
        return None
    j = starts[0]
    lines = [sheet[j]]
    for line in sheet[j + 1 : j + 13]:
        if (
            line.col != lines[0].col
            or not 0.01 < line.x - lines[0].x < 0.09
            or not 0 < line.y - lines[-1].y < 0.055
        ):
            break
        lines.append(line)
        if not re.match(r"(?i)^https?://(?:dx\.)?doi\.org/10\.\d{4,9}/\S+", line.text):
            continue
        ending = key(line.text)
        if text.count(ending) != 1:
            return None
        e = inv.Entry(lines)
        witness = inv.Witnesses(view)
        if (
            not inv._printed_entry(e, lambda _, witness=witness: witness)
            or len(e.channels) < 2
            or not YEAR.search(e.raw)
        ):
            return None
        leading, tail = text.split(ending)
        if not (
            len(leading) > 70
            and SequenceMatcher(None, leading + ending, e.token, autojunk=False).ratio() >= 0.88
        ):
            return None
        if _end_section(e, tail, page, pdf):
            e.kind = "doi_publication"
            return e
        break
    return None


def _quoted_lead(rows, i, entries, j, current):
    """Join a publisher-only stub to the quoted title just above it."""
    from . import reference_inventory as inv

    if not i or j < 2 or not any(h == i - 1 and act == "keep" for h, _, act in current):
        return None
    r = rows[i - 1]
    if any(r.get(k) for k in ("manual", "source_review", "num", "printed_structure")):
        return None
    first, second, third = entries[j - 2 : j + 1]
    if not (
        first.uid == second.uid == third.uid == r.get("uid")
        and first.page == second.page == third.page == r["page"]
        and first.printed
        and second.printed
        and second.token == key(r["raw"])
        and YEAR.search(second.raw)
        and re.fullmatch(r'[A-Z][a-zA-Z-]+(?: [A-Z][a-zA-Z-]+){1,3},\s*[“"][^"”]{15,140}[”"],', first.raw)
        and re.fullmatch(r"[\w .-]+,\s*(?:19|20)\d\d,\s*[A-Z ]{10,70}", second.raw)
        and not any(first.token in key(t["raw"]) for t in rows)
        and not any(e and first.token in e.token for _, e, _ in current)
    ):
        return None
    copies = sorted(set(first.channels) & set(second.channels))
    if len(copies) < 2:
        return None
    lines = first.lines + second.lines
    return inv.Entry(
        lines,
        uid=first.uid,
        box=first.box,
        raw=inv._stitch(lines, []),
        token=first.token + second.token,
        kind="publication",
        channels=copies,
        tag=first.tag,
    )


def trim_abstract_overflow(rows, edits, entries, page, pdf):
    """Remove an abstract only after proving every retained bibliography line."""
    if not entries or len(rows) < 3:
        return edits
    if not entries[-1].printed:
        entries = [e for e in entries if e.printed]
        if not entries:
            return edits
    final = entries[-1].lines[-1].p
    if final >= len(pdf):
        return edits
    current = edits or [(j, None, "keep") for j in range(len(rows))]
    changes = {}
    for i, _, action in current:
        if action != "keep" or rows[i]["page"] != final or len(rows[i]["raw"]) < 420:
            continue
        row = rows[i]
        if any(row.get(k) for k in ("manual", "source_review", "num")):
            continue
        text = key(row["raw"])
        if _printed_copy(i, text, rows, current, entries[-1], page, pdf):
            changes[i] = []
            continue
        starts = [
            j
            for j, e in enumerate(entries)
            if e.page == final
            and e.uid == row.get("uid")
            and e.printed
            and e.channels
            and len(e.token) >= 16
            and text.startswith(e.token[: min(24, len(e.token))])
        ]
        if len(starts) != 1:
            joined = _hanging_doi(row, text, page, pdf)
            if not joined or any(h != i and joined.token in key(r["raw"]) for h, r in enumerate(rows)):
                continue
            fields = (row.get("printed_structure") or {}).get("fields", ())
            if any(key(str(row.get(k) or "")) not in joined.token for k in fields):
                continue
            joined.alternatives["abstract_page"] = final + 1
            changes[i] = [(i, joined, "complete")]
            continue
        j = starts[0]
        group = []
        offset = 0
        for e in entries[j:]:
            if not e.printed or e.lines[-1].p != final:
                break
            if (
                not group
                and len(e.channels) == 1
                and e.standalone
                and len(e.token) >= 28
                and YEAR.search(e.raw)
            ):
                # The old reading may have a very short OCR variant in
                # a report before a list of literal web addresses.
                if j + 2 >= len(entries) or not all(
                    LINK.search(q.raw) and len(q.channels) >= 2 for q in entries[j + 1 : j + 3]
                ):
                    break
                at = text.find(entries[j + 1].token)
                if not (
                    at >= 25
                    and text[:at].endswith(e.token[-4:])
                    and SequenceMatcher(None, text[:at], e.token).ratio() >= 0.90
                    and re.findall(r"\d+", text[:at]) == re.findall(r"\d+", e.token)
                ):
                    break
                group.append(e)
                offset = at
                continue
            if len(e.channels) < 2 or not text.startswith(e.token, offset):
                break
            group.append(e)
            offset += len(e.token)
            if LINK.search(e.raw) and len(e.token) >= 15 and text.startswith(e.token, offset):
                offset += len(e.token)
        for size in range(2, min(6, len(group)) + 1):
            repeat = "".join(q.token for q in group[-size:])
            if all(LINK.search(q.raw) for q in group[-size:]) and text.startswith(repeat, offset):
                offset += len(repeat)
                break
        if not group:
            # The union can skip the hanging lines, then append the next
            # abstract. Require the entire original first line verbatim.
            first = entries[j]
            head = key(first.start.text)
            for line in first.lines[1:]:
                if not text.startswith(head + key(line.text)):
                    break
                head += key(line.text)
            if (
                len(head) < 28
                or not text.startswith(head)
                or len(first.channels) < 2
                or not YEAR.search(first.raw)
                or not (COMPLETE.search(first.raw) or LINK.search(first.raw))
            ):
                continue
            group = [first]
            offset = len(head)
        if len(group) > 10 or not _end_section(group[-1], text[offset:], page, pdf):
            continue
        parts = _terminal_parts(group)
        if not parts or not all(
            (YEAR.search(e.raw) or LINK.search(e.raw))
            and not sequence_number(e.raw)
            and len(e.token) >= 16
            and not re.match(r"(?i)^(?:https?://|doi[: ])", e.raw)
            for e in parts
        ):
            continue
        duplicates = {
            e.token
            for e in parts
            if any(
                h != i and a == "keep" and rows[h]["page"] == e.page and key(rows[h]["raw"]) == e.token
                for h, _, a in current
            )
        }
        duplicates.update(
            z.token
            for h, z, _ in current
            if z and h != i and z.page == final and any(z.token == e.token for e in parts)
        )
        if duplicates and not row.get("printed_structure"):
            parts = [e for e in parts if e.token not in duplicates]
            if not parts:
                changes[i] = []
                continue
        if any(
            h != i
            and any(
                e.token in key(r["raw"])
                or len(key(r["raw"])) >= 20
                and e.token.startswith(key(r["raw"])[:22])
                for e in parts
            )
            for h, r in enumerate(rows)
        ):
            continue
        if row.get("printed_structure") and (
            len(parts) != 1
            or any(
                key(str(row.get(k) or "")) not in parts[0].token
                for k in row["printed_structure"].get("fields", ())
            )
        ):
            continue
        lead = _quoted_lead(rows, i, entries, j, current)
        if lead:
            changes[i - 1] = [(i - 1, lead, "complete")]
        for e in parts:
            e.alternatives["abstract_page"] = final + 1
        changes[i] = [(i, e, "split" if len(parts) > 1 else "complete") for e in parts]
    if not changes:
        return edits
    return [edit for old in current for edit in changes.get(old[0], [old])]


def _contact_tail(rows, i, token, page, pdf):
    """A labelled author-information page is not another set of sources."""
    from . import reference_inventory as inv

    p = rows[i]["page"] + 1
    trailing = rows[i + 1 :]
    if not (
        p <= len(pdf)
        and trailing
        and len(token) > 60
        and token.startswith("성명")
        and "소속" in token
        and ("우편번호" in token or "전자우편" in token)
    ):
        return False
    view = page(p)
    heads = {"저자소개", "필자소개", "저자정보"}
    if not view or not any(
        u.get("type") == "Section-header" and key(u.get("main_text")) in heads for u in view["unified"][:5]
    ):
        return False
    lines = inv.sheet(pdf[p - 1], p, view)
    if not any(key(l.text) in heads for l in lines[:5]) or any(inv.ref_heading(l.text) for l in lines):
        return False
    full = "".join(key(l.text) for l in lines)
    return all(
        t["page"] == p
        and not any(t.get(k) for k in ("manual", "source_review", "num", "printed_structure"))
        and key(t["raw"]).startswith(("소속", "주소", "전자우편", "우편번호", "성명"))
        and key(t["raw"]) in token
        and key(t["raw"]) in full
        for t in trailing
    )


def separate_unions(rows, edits, entries, page, pdf):
    """Undo OCR unions that interleave whole works and displaced lines.

    The first work, the following fragment, and any neighbouring input
    consumed here must all be placed. Never infer a split from a line
    break or a year alone.
    """
    if len(entries) < 3 or len(rows) < 3:
        return edits, set()
    starts = defaultdict(list)
    for j, e in enumerate(entries):
        if (
            e.printed
            and len(e.channels) >= 2
            and e.standalone
            and len(e.token) >= 16
            and e.lines[-1].p == e.page
            and not sequence_number(e.raw)
            and YEAR.search(e.raw)
        ):
            starts[e.token[:16]].append(j)
    if not starts:
        return edits, set()
    tokens = [key(t["raw"]) for t in rows]
    live = {h for h, _, a in edits if a == "keep"}
    planned = {e.token for _, e, _ in edits if e}
    positions = {h: z for z, (h, _, a) in enumerate(edits) if a == "keep"}

    def protected(h):
        return h not in live or any(
            rows[h].get(k) for k in ("num", "manual", "source_review", "printed_structure")
        )

    changes = {}
    profiles = set()
    for i, t in enumerate(tokens):
        if protected(i) or i in changes or len(t) < 36:
            continue
        js = [
            j
            for j in starts.get(t[:16], ())
            if entries[j].page == rows[i]["page"] and entries[j].uid == rows[i].get("uid")
        ]
        if len(js) != 1:
            continue
        j = js[0]
        a = entries[j]
        if a.uid != rows[i].get("uid") or a.page != rows[i]["page"] or a.token in planned:
            continue
        same = [h for h in live if h != i and tokens[h] == a.token and rows[h]["page"] == a.page]
        # Two adjacent readings have exchanged a prefix and a hanging
        # line. Their combined contents must be exactly conserved.
        adjacent = not protected(i + 1) and positions[i + 1] == positions[i] + 1
        carried = (
            j
            and i + 1 in live
            and positions[i + 1] == positions[i] + 1
            and not any(rows[i + 1].get(k) for k in ("manual", "source_review", "num"))
            and key((rows[i + 1].get("printed_structure") or {}).get("full_text")) == entries[j - 1].token
        )
        if (
            j
            and (adjacent or carried)
            and not same
            and t.startswith(a.token)
            and len(t) - len(a.token) >= 12
            and len(tokens[i + 1]) >= 18
            and rows[i + 1].get("uid") == a.uid
        ):
            prev = entries[j - 1]
            if (
                prev.printed
                and prev.channels
                and prev.standalone
                and prev.uid == a.uid
                and prev.page == a.page
                and YEAR.search(prev.raw)
                and prev.kind in _TYPES
                and not sequence_number(prev.raw)
                and prev.token == tokens[i + 1] + t[len(a.token) :]
                and prev.token not in planned
                and prev.token not in tokens
            ):
                a.fragments = prev.fragments = [i, i + 1]
                changes[i] = [
                    (i + 1, prev, "complete") if carried else (i, prev, "realign"),
                    (i, a, "realign"),
                ]
                changes[i + 1] = []
                planned.update((prev.token, a.token))
                continue
        if j + 1 >= len(entries):
            continue
        b = entries[j + 1]
        if (
            not b.printed
            or len(b.channels) < 2
            or not b.standalone
            or b.page != a.page
            or b.token in planned
            or sequence_number(b.raw)
            or b.token in t[: len(a.token)]
        ):
            continue
        if any(h != i and b.token in s for h, s in enumerate(tokens)):
            continue
        # Repeated ditto marks and OCR math markup can hide a book
        # boundary. Only strip command names for matching; use print for text.
        if t.startswith(a.token) and a.uid == b.uid and not same and "\\" in rows[i]["raw"]:
            clean = key(re.sub(r"\\[a-zA-Z]+", "", rows[i]["raw"]))
            if (
                a.kind == b.kind == "quoted"
                and len(b.token) >= 12
                and clean == a.token + b.token
                and YEAR.search(b.raw)
                and all(re.match(r"^_{2,}", x.raw) for x in (a, b))
            ):
                changes[i] = [(i, a, "split"), (i, b, "split")]
                planned.update((a.token, b.token))
                continue
            if (
                adjacent
                and clean.startswith(a.token)
                and len(b.token) >= 50
                and YEAR.search(b.raw)
                and b.kind in _TYPES
                and rows[i + 1].get("uid") == a.uid
                and len(tokens[i + 1]) >= 16
                and b.token.endswith(tokens[i + 1])
            ):
                tail = clean[len(a.token) :] + tokens[i + 1]
                if (
                    len(tail) == len(b.token)
                    and sum(x != y for x, y in zip(tail, b.token)) <= 1
                    and re.findall(r"\d+", tail) == re.findall(r"\d+", b.token)
                ):
                    a.fragments = b.fragments = [i, i + 1]
                    changes[i] = [(i, a, "realign"), (i, b, "realign")]
                    changes[i + 1] = []
                    planned.update((a.token, b.token))
                    continue
        if j + 2 >= len(entries) or not t.startswith(a.token):
            continue
        c = entries[j + 2]
        if not (
            b.kind == c.kind == "web"
            and b.uid == c.uid
            and b.page == c.page
            and c.printed
            and c.token not in planned
            and c.token not in tokens
            and c.token != b.token
            and all(
                len(x.standalone) >= 2
                and len(x.channels) >= 2
                and LINK.search(x.raw)
                and len(key(LINK.split(x.raw, 1)[0])) >= 4
                for x in (b, c)
            )
        ):
            continue
        rem = t[len(a.token) :]
        if rem.startswith(b.token + c.token) and len(same) == 1 and positions[i] < positions[same[0]]:
            last = rem[len(b.token) + len(c.token) :]
            if len(last) >= 15 and any(
                h in live and h != i and v == last and rows[h]["page"] == a.page
                for h, v in enumerate(tokens)
            ):
                changes[i] = []
                changes[same[0]] = [(same[0], None, "keep"), (i, b, "realign"), (i, c, "realign")]
                planned.update((b.token, c.token))
        elif not same and all(h in live for h in range(i + 1, len(rows))):
            lead, sep, rest = rem.partition(c.token)
            if (
                sep
                and len(lead) >= 18
                and lead in (b.token, b.token[:-1])
                and _contact_tail(rows, i, rest, page, pdf)
            ):
                changes[i] = [(i, x, "split") for x in (a, b, c)]
                profiles.update(range(i + 1, len(rows)))
                planned.update((a.token, b.token, c.token))
    return [z for old in edits if old[0] not in profiles for z in changes.get(old[0], [old])], profiles


def _verified_parts(row, *parts):
    """Account for fields already established by an earlier print pass."""
    checked = row.get("printed_structure") or {}
    if (full := key(checked.get("full_text"))) and full not in parts:
        return False
    for name in checked.get("fields", ()):
        value = row.get(name)
        for v in value if isinstance(value, list) else [value]:
            if v and not any(key(str(v)) in part for part in parts):
                return False
    return True


def _next_printed_title(entry, rest, page):
    """One OCR substitution, or a hanging last line outside the PDF segment.

    In both cases demand the complete old suffix as a separate OCR block.
    Do not use a similarity score to infer an unwitnessed boundary.
    """
    from dataclasses import replace

    if not entry.printed or not entry.channels or len(rest) < 35 or not entry.token.startswith(rest[:14]):
        return None
    if not YEAR.search(entry.raw):
        return None
    delta = len(rest) - len(entry.token)
    if delta == 0:
        if (
            sum(x != y for x, y in zip(entry.token, rest, strict=True)) != 1
            or entry.token[-12:] != rest[-12:]
        ):
            return None
    elif not (6 <= delta <= 55 and rest.startswith(entry.token) and len(entry.token) >= 32):
        return None
    unit = next((u for u in page(entry.page).get("unified", ()) if u.get("uid") == entry.uid), None)
    if not unit:
        return None
    exact = {
        v["ch"]: v["text"] for v in unit.get("readings", ()) if v.get("ch") and key(v.get("text")) == rest
    }
    if not delta:
        # Prefer the native spelling, which also has independent OCR support.
        return entry if set(exact) - set(entry.channels) else None
    if len(exact) < 2 or not re.search(
        r"\d{1,4}\s*[-–]\s*\d{1,4}[.]?$", next(iter(exact.values())).strip()
    ):
        return None
    return replace(
        entry,
        raw=next(iter(exact.values())).strip(),
        token=rest,
        channels=sorted(exact),
        standalone=sorted(exact),
        alternatives={**entry.alternatives, "hanging_line": entry.token},
    )


def _ocr_alternate(work, row, page):
    """A minority OCR rendering of the very same printed line or block."""
    text = key(row["raw"])
    line = key(work.start.text)
    same_line = False
    if row.get("printed_structure") or len(text) < 17 or text[:7] != work.token[:7]:
        return False
    if len(text) > 180 and len(line) >= 20:
        # An OCR decoder can repeat a consecutive integer series after
        # a real byline. It is not a bibliography of hundreds of titles.
        series = re.fullmatch(r"(.{14,60}?(?:19|20)\d\d)((?:\d{4}){32,})", text)
        if not series or not line.startswith(series[1]):
            return False
        digits = series[2]
        first = int(digits[:4])
        if any(int(digits[h : h + 4]) != first + h // 4 for h in range(0, len(digits), 4)):
            return False
        same_line = True
    elif len(text) == len(line) and len(work.channels) >= 2 and len(work.token) >= len(line) + 10:
        same_line = True
        if text[:14] != line[:14] or sum(x != y for x, y in zip(text, line, strict=True)) != 1:
            return False
        if re.findall(r"\d+", text) != re.findall(r"\d+", line):
            return False
    elif (
        text[-10:] == work.token[-10:]
        and re.fullmatch(r"[가-힣]{2,5}(?:19|20)\d\d", text[:7])
        and re.search(r"[a-z]{15,}", text)
        and re.search(r"[가-힣]{9,}", work.token)
        and not re.search(r"[a-z]{6,}", work.token)
    ):
        pass
    else:
        return False
    unit = next((u for u in page(work.page).get("unified", ()) if u.get("uid") == work.uid), None)
    if not unit:
        return False
    votes = set()
    old = set()
    for v in unit.get("readings", ()):
        s = key(v.get("text"))
        if not v.get("ch"):
            continue
        if text in s:
            old.add(v["ch"])
        elif (
            (same_line and line in s)
            or work.token in s
            or len(s) == len(work.token)
            and sum(x != y for x, y in zip(work.token, s, strict=True)) <= 1
        ):
            votes.add(v["ch"])
    return len(old) == 1 and len(votes - old) >= 2


def _next_address(work, rest, entries):
    """Keep a URL from the original when a restored title omitted the URL line."""
    for a, b in itertools.pairwise(entries):
        if a.token != work.token or a.uid != work.uid or b.page != work.page or b.uid != work.uid:
            continue
        if (
            not b.printed
            or len(b.channels) < 2
            or not LINK.match(b.raw)
            or len(b.token) < 18
            or not rest.endswith(b.token)
        ):
            return None
        imprint = rest[: -len(b.token)]
        if len(imprint) >= 7 and work.token.endswith(imprint):
            return b
    return None


def _across_margin(work, rest, entries, available, old, rows):
    """A publisher, then exactly the next first line, then a page break."""
    for a, b in itertools.pairwise(entries):
        if (
            a.uid != work.uid
            or a.token != work.token
            or b.page != a.page
            or not b.printed
            or len(b.channels) < 2
        ):
            continue
        start = key(b.start.text)
        if (
            len(start) < 20
            or not rest.endswith(start)
            or len(rest) - len(start) < 6
            or not a.token.endswith(rest[: -len(start)])
            or len(b.lines) < 2
            or b.lines[1].p != a.page + 1
        ):
            continue
        tail = b.token[len(start) :]
        if found := LINK.search(b.raw):
            tail = key(b.raw[: found.start()])[len(start) :]
        if len(tail) < 44:
            continue
        options = [
            h
            for h in available
            if rows[h]["page"] == b.lines[1].p
            and old[h][:24] == tail[:24]
            and old[h][-6:] == tail[-6:]
            and 0 <= len(tail) - len(old[h]) <= 4
            and all(
                op in ("equal", "insert")
                for op, *_ in SequenceMatcher(None, old[h], tail, autojunk=False).get_opcodes()
            )
            and _verified_parts(rows[h], b.token)
        ]
        if len(options) == 1:
            return b, options[0]
    return None


def _misplaced_tail(row, head, trail, route, page):
    """Check extra versions of a prefix when the next leaf repeats it."""
    if not trail or any(trail in t for t in route) or re.fullmatch(r"\d차", trail):
        return True
    if len(trail) < 18 or re.search(r"\d{4}|https?", trail) or not row.get("uid"):
        return False
    # A single OCR engine may invent the rest of a clipped line. The
    # actual continuation is supported by native print and two engines.
    unit = next((u for u in page(row["page"])["unified"] if u.get("uid") == row["uid"]), {})
    votes = {v["ch"]: key(v.get("text")) for v in unit.get("readings", ()) if v.get("ch")}
    return (
        sum(s.endswith(head) for s in votes.values()) >= 2
        and sum(head + trail in s for s in votes.values()) == 1
    )


def _carry_chain(work, start, rows, old, available, current, entries, page):
    """Follow a series of misplaced continuations back to their exact line breaks.

    Each affected publication must own a complete printed prefix and a
    separate suffix. Resolve the whole chain or keep it untouched.
    """
    if len(old[start]) < 64 or len(work.channels) < 2:
        return []
    root = key(work.start.text)
    if len(root) < 22 or not old[start].startswith(root):
        return []

    def cuts(entry):
        line = ""
        for part in entry.lines[:-1]:
            line += key(part.text)
            if len(line) >= 24 and entry.token.startswith(line) and len(entry.token) - len(line) >= 24:
                yield line, entry.token[len(line) :]

    heads = [head for head, _ in cuts(work) if old[start].startswith(head)]
    if not heads:
        return []
    head = heads[-1]
    if rows[start]["uid"] != work.uid and len(head) < 54:
        return []
    if not _verified_parts(rows[start], work.token):
        return []
    trail = old[start][len(head) :]
    if len(trail) < 24:
        return []
    route = [work.token]
    taken = {start}
    path = []
    alternates = []
    for _ in range(5):
        options = []
        for e in entries:
            if (
                not e.printed
                or len(e.channels) < 2
                or e.kind not in _TYPES
                or not YEAR.search(e.raw)
                or e.token in route
                or e.token in current.values()
                or abs(e.page - work.page) > 1
            ):
                continue
            for prefix, tail in cuts(e):
                if tail == trail or (
                    len(tail) == len(trail) + 1
                    and len(trail) > 65
                    and tail[:32] == trail[:32]
                    and tail[-9:] == trail[-9:]
                    and any(tail[:h] + tail[h + 1 :] == trail for h in range(32, len(tail) - 9))
                    and any(
                        key((rows[h].get("printed_structure") or {}).get("full_text")) == e.token
                        for h in available
                        if old[h].startswith(prefix)
                    )
                ):
                    options.append((e, prefix))
        if len(options) != 1:
            return []
        target, head = options[0]
        ids = [
            h
            for h in sorted(available - taken)
            if rows[h]["page"] == target.page and old[h].startswith(head)
        ]
        if (
            not ids
            or len(ids) > 4
            or not any(rows[h]["uid"] == target.uid for h in ids)
            or any(not _verified_parts(rows[h], target.token) for h in ids)
            or sum(e.token.startswith(head) for e in entries) != 1
        ):
            return []
        ids.sort(key=lambda h: (rows[h]["uid"] != target.uid, old[h] != head))
        taken.update(ids)
        route.append(target.token)
        path.append((target, ids))
        if any(old[h] == head for h in ids):
            alternates.extend((h, head, old[h][len(head) :]) for h in ids)
            break
        if len(ids) != 1:
            return []
        trail = old[ids[0]][len(head) :]
        if len(trail) < 24:
            return []
        if any(t.endswith(trail) for t in route):
            break
    else:
        return []
    if len(path) < 2 or not all(
        _misplaced_tail(rows[h], head, t, route, page) for h, head, t in alternates
    ):
        return []
    return path


def displaced_starts(rows, edits, entries, page):
    """Undo a carried first line only after the complete work is restored.

    The *same block* must have one unique, corroborated, multiline printed
    start. Resolve the displaced suffix against a separate printed entry.
    Never collapse records on author/year or a similar title alone.
    """
    from dataclasses import replace

    works = [
        (k, e)
        for k, (_, e, action) in enumerate(edits)
        if e
        and action in ("insert", "extend", "realign", "complete")
        and e.printed
        and e.channels
        and YEAR.search(e.raw)
        and e.uid
    ]
    if not works:
        return edits, set()
    protected = ("source_review", "manual", "num")
    old = {i: key(rows[i]["raw"]) for i, _, a in edits if a == "keep"}
    available = {
        i for i in old if not any(rows[i].get(k) for k in protected) and not sequence_number(rows[i]["raw"])
    }
    pos = {i: k for k, (i, _, a) in enumerate(edits) if a == "keep"}
    current = {k: (e.token if e else old[i]) for k, (i, e, _) in enumerate(edits)}
    native = {e.token for e in entries}
    starts = defaultdict(list)
    for i in available:
        if old[i] not in native:
            starts[rows[i].get("uid")].append(i)
    touched = set()
    removed = set()

    def restore(k, entry, ids):
        orig, _, action = edits[k]
        parts = list(dict.fromkeys([i for i in (orig, *entry.fragments, *ids) if i is not None]))
        if action in ("insert", "keep"):
            action = "realign"
        edits[k] = (parts[0], replace(entry, fragments=parts), action)
        current[k] = entry.token
        available.difference_update(parts)
        touched.add(entry.page)

    for k, work in works:
        line = key(work.start.text)
        if (
            len(work.channels) >= 2
            and len(line) >= 22
            and len(work.lines) >= 2
            and sum(e.token.startswith(line) for e in entries) == 1
        ):
            candidates = [
                i
                for i in available
                if rows[i]["page"] == work.page
                and old[i].startswith(line)
                and not work.token.startswith(old[i])
            ]
            if len(candidates) == 1:
                first = candidates[0]
                path = _carry_chain(work, first, rows, old, available, current, entries, page)
                if path:
                    restore(k, work, [first])
                    removed.add(pos[first])
                    prior = first
                    for element, ids in path:
                        restore(pos[ids[0]], element, [prior, *ids])
                        removed.update(pos[h] for h in ids[1:])
                        prior = ids[0]
                    continue
        if not starts.get(work.uid):
            continue
        if sum(e.token.startswith(work.token[:12]) for e in entries) == 1:
            alternates = [
                i
                for i in starts[work.uid]
                if i in available and rows[i]["page"] == work.page and _ocr_alternate(work, rows[i], page)
            ]
            if len(alternates) == 1:
                i = alternates[0]
                restore(k, work, [i])
                removed.add(pos[i])
                continue
        if (
            len(work.channels) < 2
            or len(work.lines) < 2
            or len(line) < 18
            or not work.token.startswith(line)
            or len(work.token) - len(line) < 14
            or sum(e.token.startswith(line) for e in entries) != 1
        ):
            continue
        matches = [
            i
            for i in starts[work.uid]
            if i in available and rows[i]["page"] == work.page and old[i].startswith(line)
        ]
        if len(matches) != 1:
            continue
        i = matches[0]
        rest = old[i][len(line) :]
        if not rest or work.token.startswith(old[i]):
            continue
        row = rows[i]
        other = [
            e
            for e in entries
            if e.token != work.token and abs(e.page - work.page) <= 1 and e.printed and e.channels and e.uid
        ]
        # A one- or two-letter OCR stub after a long, uniquely placed
        # broken word has no second title or locator.
        if (
            len(rest) <= 2
            and rest.isalpha()
            and len(line) >= 30
            and len(work.channels) == 3
            and _verified_parts(row, work.token)
        ):
            restore(k, work, [i])
            removed.add(pos[i])
            continue
        full = key((row.get("printed_structure") or {}).get("full_text"))
        link = _next_address(work, rest, entries)
        if (
            link
            and _verified_parts(row, work.token + link.token)
            and not any(link.token in t for s, t in current.items() if s != pos[i])
        ):
            entry = replace(
                work,
                raw=work.raw + " " + link.raw,
                token=work.token + link.token,
                lines=work.lines + link.lines,
                channels=sorted(set(work.channels) & set(link.channels)),
            )
            if len(entry.channels) >= 2:
                restore(k, entry, [i])
                removed.add(pos[i])
                continue
        across = _across_margin(work, rest, entries, available, old, rows)
        if across:
            target, h = across
            if _verified_parts(row, work.token, target.token) and not any(
                s != pos[i] and target.token[:18] in t for s, t in current.items()
            ):
                restore(k, work, [i])
                restore(pos[h], target, [i])
                removed.add(pos[i])
                continue
        candidates = [e for e in other if len(e.channels) >= 2 and e.token.endswith(rest)]
        if not candidates and len(rest) >= 35:
            candidates = [q for e in other if (q := _next_printed_title(e, rest, page))]
        if len(candidates) != 1:
            # For a verified full citation, a repeated generic tail already
            # present in the output must not create a second copy of it.
            if (
                full == work.token
                and len(rest) >= 8
                and _verified_parts(row, work.token)
                and any(
                    s != pos[i] and (t == rest or t.endswith(rest) and t in native)
                    for s, t in current.items()
                )
            ):
                restore(k, work, [i])
                removed.add(pos[i])
            continue
        target = candidates[0]
        if not _verified_parts(row, work.token, target.token) or len(rest) < 10:
            continue
        owners = [s for s, t in current.items() if s != pos[i] and target.token in t]
        if owners:
            if not any(current[s] == target.token for s in owners):
                continue
            restore(k, work, [i])
            removed.add(pos[i])
            continue
        # The entire next citation survived. Exclude independently present
        # near-copies and entries whose title starts are not unique.
        if target.token == rest or len(rest) == len(target.token) and target.token[:14] == rest[:14]:
            if not YEAR.search(target.raw) or len(rest) < 24 or target.kind not in _TYPES:
                continue
            conflicts = [s for s, t in current.items() if s != pos[i] and rest[:18] in t]
            if conflicts:
                # A shortened duplicate in the adjacent OCR block may
                # already hold the title and imprint with a word missing.
                if len(conflicts) != 1 or len(rest) < 60:
                    continue
                slot = conflicts[0]
                h = edits[slot][0]
                short = current[slot]
                if (
                    h not in available
                    or rows[h]["page"] != target.page
                    or not 0 < len(rest) - len(short) <= 16
                    or not rest.startswith(short[:24])
                    or not rest.endswith(short[-10:])
                    or not _verified_parts(rows[h], target.token)
                    or re.findall(r"\d+", rest) != re.findall(r"\d+", short)
                    or any(
                        op not in ("insert", "equal")
                        for op, *_ in SequenceMatcher(None, short, rest, autojunk=False).get_opcodes()
                    )
                ):
                    continue
                restore(k, work, [i])
                restore(slot, target, [i])
                removed.add(pos[i])
                continue
            restore(k, work, [i])
            restore(pos[i], target, [i])
            continue
        # An intact prefix on the other page and the displaced tail form
        # exactly one printed item, with no new characters.
        prefix = target.token[: -len(rest)]
        heads = [
            h
            for h in available
            if old[h] == prefix and rows[h].get("uid") == target.uid and rows[h]["page"] == target.page
        ]
        tails = [
            h for h in available if old[h] == rest and rows[h]["page"] in (target.page, target.lines[-1].p)
        ]
        if (
            len(heads) == 1
            and len(tails) <= 1
            and len(prefix) >= 16
            and YEAR.search(target.raw)
            and all(_verified_parts(rows[h], target.token) for h in heads + tails)
            and not any(s != pos[i] and s != pos[heads[0]] and prefix[:16] in t for s, t in current.items())
        ):
            restore(k, work, [i])
            restore(pos[heads[0]], target, [i, *tails])
            removed.update(pos[h] for h in [i, *tails])
    return [e for k, e in enumerate(edits) if k not in removed], touched
