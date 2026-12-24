"""Restore references missing between independent source anchors.

Never take text or list lengths from a catalogue. An unclaimed printed start
must have independent OCR evidence and pass both boundary and overlap tests.
Keep unchanged rows (including any earlier corrections) intact.
"""

from __future__ import annotations

import itertools
import re
from collections import Counter, defaultdict
from dataclasses import replace
from difflib import SequenceMatcher

from . import reference_inventory as source
from .reference_forms import (
    COMPLETE,
    PRIMARY,
    SITE,
    _interrupted_number,
    _join_citation_lines,
    _matched_address,
    _omitted_in_run,
    _read_captured,
    _retrieved_fragments,
    _source_and_address,
    _source_details,
    anchored_form,
    boundary,
    bounded,
    classify,
    clusters,
    complete_fields,
    convert,
    explicit_classics,
    independently_printed,
    inline_list,
    journal_parts,
    listed_form,
    parallel_parts,
    repeated_sources,
    retrieval_address,
    separable,
    sequence_number,
    sufficient,
)
from .reference_fragments import (
    clipped_after_repeat,
    clipped_entries,
    crossed_columns,
    directory_partition,
    displaced_starts,
    duplicate_fragment,
    joined_fragments,
    overlapping_lists,
    realign,
    remove_overhangs,
    same_block_copies,
    separate_unions,
    structured_partition,
    supported_fields,
    trim_abstract_overflow,
)
from .reference_inventory import BULLET, LINK, key


def _grams(s, size=7):
    return {s[i : i + size] for i in range(len(s) - size + 1)}


def _urls(s):
    if address := retrieval_address(s):
        return [address.lower()]
    return [
        v.lower().rstrip(".,。)]）")
        for v in re.findall(r"(?:https?://|www\.)[\w./%?=&#~:+@$!,'()*;-]+", s, re.IGNORECASE)
    ]


def _numeric(s):
    return re.findall(r"\d+", s)


def _similar(a, b):
    return (
        min(len(a), len(b)) >= 0.80 * max(len(a), len(b))
        and SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.87
    )


def _find_pairs(entries, tokens):
    """Conservative unique anchors, followed by near readings of the same printed row."""
    native = defaultdict(list)
    current = defaultdict(list)
    for j, e in enumerate(entries):
        native[e.token].append(j)
    for i, t in enumerate(tokens):
        current[t].append(i)
    pairs = {ix[0]: native[t][0] for t, ix in current.items() if t and len(ix) == len(native[t]) == 1}
    paired = set(pairs.values())
    grains = defaultdict(set)
    for j, e in enumerate(entries):
        if j not in paired:
            for word in _grams(e.token):
                grains[word].add(j)
    for i, t in enumerate(tokens):
        if i in pairs or len(t) < 12:
            continue
        hits = Counter(j for word in _grams(t) for j in grains.get(word, ()))
        best = [
            j
            for j, count in hits.most_common(4)
            if j not in paired and count >= 0.28 * (len(t) - 6) and _similar(t, entries[j].token)
        ]
        if len(best) == 1:
            pairs[i] = best[0]
            paired.add(best[0])
    return pairs


def _split_group(text, entries, available):
    """Require a lossless partition of the old text into independent printed rows."""
    if len(text) < 18:
        return []
    work, indices = text, []
    for j in available:
        e = entries[j]
        if not e.channels:
            continue
        if work.startswith(e.token):
            work = work[len(e.token) :]
        elif (
            indices
            and indices[-1] == j - 1
            and len(e.lines) >= 2
            and e.lines[-1].p == e.page + 1
            and e.uid == entries[j - 1].uid
            and e.printed
            and len(e.channels) >= 2
            and len(work) >= 48
            and len(entries[j - 1].standalone) >= 2
            and work == "".join(key(l.text) for l in e.lines if l.p == e.page)
            and re.fullmatch(r"\d{1,4}\(\d+\),\s*(?:19|20)\d\d[.]?", e.lines[-1].text)
        ):
            # A volume/year alone at the page turn completes a second
            # citation in the old row. Require both complete first-page spans.
            work = ""
        elif not indices and len(e.lines) > 1 and e.lines[-1].p == e.page + 1:
            # The OCR union may jump over the true hanging URL and attach
            # a later record instead. The first page must be present in full.
            head = "".join(key(l.text) for l in e.lines if l.p == e.page)
            tail = "".join(l.text for l in e.lines if l.p != e.page)
            if not (
                len(head) >= 18
                and work.startswith(head)
                and SITE.search(tail)
                and re.search(r"(?:접속|검색|열람|accessed|retrieved)", e.start.text, re.IGNORECASE)
            ):
                continue
            work = work[len(head) :]
        else:
            continue
        indices.append(j)
        if not work:
            return indices if len(indices) > 1 else []
    return []


def _url_partition(raw, entries, choices):
    """Handle a lost leading URL followed by two readings in the same OCR box."""
    allowed = set(choices)
    for j in choices:
        a = entries[j]
        if j + 1 not in allowed or len(a.lines) < 2:
            continue
        b = entries[j + 1]
        if (
            a.uid != b.uid
            or a.kind != "link"
            or b.kind != "link"
            or not a.channels
            or len(b.channels) < 2
            or not all(BULLET.match(e.raw) for e in (a, b))
        ):
            continue
        if not re.fullmatch(r"(?:https?://|www\.)\S+", source.MARK.sub("", a.start.text)):
            continue
        # The old entry contains the annotation of the first URL followed
        # by the next complete URL and annotation. Verify the entire span.
        tail = "".join(key(l.text) for l in a.lines[1:])
        actual = key(raw)
        expected = tail + b.token
        if (
            len(tail) >= 20
            and len(actual) == len(expected)
            and b.token in actual
            and _numeric(expected) == _numeric(actual)
            and SequenceMatcher(None, actual, expected, autojunk=False).ratio() >= 0.99
        ):
            return [j, j + 1]
    return []


def _separate_publication(entries, j, tokens, pairs, confirmed):
    """Do not conflate distinct publications from the same author or series.

    The text guard deliberately overmatches common publishers and long
    corporate names. Relax it only when *every* conflict has an exact,
    independently positioned witness and the new entry has its own imprint.
    """
    e = entries[j]
    if (
        e.kind not in {"publication", "doi_publication", "web", "dated", "statute", "judgment", "bullet"}
        or not e.printed
        or len(set(e.channels).intersection(e.standalone)) < 2
        or sequence_number(e.raw)
        or len(e.token) < 12
        or e.token in "".join(tokens)
        or not re.match(r"^[가-힣一-鿿A-ZÀ-Þ●•]", e.raw)
    ):
        return False
    years = re.findall(r"(?<!\d)(?:1[789]|20)\d\d[a-z]?(?!\d)", e.raw)
    if e.kind == "statute":
        if not re.search("법(?:및시행령|시행령|률)?[.]?$", e.raw):
            return False
    elif not years or e.kind not in {"judgment", "bullet"} and len(e.token) < 32:
        return False
    if LINK.search(e.raw) and any(key(s) in "".join(tokens) for s in _urls(e.raw)):
        return False
    aligned = []
    for k in confirmed:
        if k == j or abs(k - j) > 4:
            continue
        a = entries[k]
        if (
            a.printed
            and a.channels
            and (a.page == e.page or abs(k - j) == 1 and abs(a.page - e.page) == 1)
            and a.start.col == e.start.col
            and abs(a.start.x - e.start.x) < 0.009
        ):
            aligned.append(k - j)
    if len(aligned) < 2 or min(map(abs, aligned)) > 3:
        return False
    conflicts = [i for i, t in enumerate(tokens) if _overlaps(e, [t], t)]
    if not conflicts:
        return False
    for i in conflicts:
        if i not in pairs:
            return False
        a = entries[pairs[i]]
        if (
            not a.printed
            or not a.channels
            or a.token != tokens[i]
            or e.token in a.token
            or a.token in e.token
            or a.page == e.page
            and a.start.col == e.start.col
            and abs(a.start.y - e.start.y) < 0.006
        ):
            return False
        if e.kind == "statute":
            if not re.search("법|시행령", a.raw):
                return False
            continue
        other = re.findall(r"(?<!\d)(?:1[789]|20)\d\d[a-z]?(?!\d)", a.raw)
        if not other:
            return False
        # Near-identical entries with the same date may be variants of a
        # single work. A numbered volume can carry its own identity.
        different_volume = (
            e.kind == "bullet" and re.search(r"\d+[』」]", e.raw) and _numeric(e.raw) != _numeric(a.raw)
        )
        if not different_volume:
            if years[0] == other[0] and (e.token[:7] == a.token[:7] or len(e.token) < 40):
                return False
            if _numeric(a.raw) == _numeric(e.raw) and years[0] == other[0]:
                return False
            # Even conflicting publication years do not make two copies
            # of the same title at the same journal locator distinct.
            if (
                len(e.token) >= 38
                and e.token[-32:] == a.token[-32:]
                and re.search(r"\d+\s*[-–~]\s*\d+[.]?$", e.raw)
            ):
                return False
            if SequenceMatcher(None, a.token, e.token, autojunk=False).ratio() >= 0.965:
                return False
    return True


def _distinct_address(e, rows, tokens, pairs, entries):
    """A page and a subpage are different sources even with identical prefixes.

    Only bypass the usual text-similarity guard for a complete dated URL when
    every overlapping row has a separate, verified position and full address.
    """
    if not (e.printed and len(e.standalone) >= 2 and len(e.channels) >= 2):
        return False
    address = retrieval_address(e.raw)
    if not address:
        return False
    token = key(address)
    hits = [i for i, t in enumerate(tokens) if token in t]
    if not hits:
        return False
    for i in hits:
        if i not in pairs:
            return False
        anchor = entries[pairs[i]]
        other = retrieval_address(rows[i]["raw"])
        if (
            not other
            or tokens[i] == e.token
            or anchor.token != tokens[i]
            or anchor.uid == e.uid
            or anchor.page != e.page
            or anchor.start.col != e.start.col
            or abs(anchor.start.x - e.start.x) >= 0.008
            or not anchor.printed
            or len(anchor.standalone) < 2
            or len(anchor.channels) < 2
            or not (other.startswith(address.rstrip("/") + "/") or other == address)
        ):
            return False
    return True


def _overlaps(e, old, combined):
    token = e.token
    if token in combined:
        return True
    if LINK.search(e.raw):
        links = _urls(e.raw)
        if not links or any(key(link) in combined for link in links):
            return True
        if e.kind == "link" or (e.printed and len(e.standalone) >= 2 and retrieval_address(e.raw)):
            return False
    words = _grams(token)
    for t in old:
        if not t:
            continue
        if len(t) >= min(12, len(token)) and t in token:
            return True
        if len(token) < 14:
            if _similar(t, token):
                return True
            continue
        if len(t) >= 10 and not (
            token[:7] in t or token[-7:] in t or token[len(token) // 2 : len(token) // 2 + 6] in t
        ):
            continue
        # Different chapters in the same edited volume can share a long
        # imprint. Require shared title evidence before treating as repeats.
        if (
            e.kind == "bullet"
            and e.standalone
            and len(token) > 38
            and token[:12] not in t
            and not any(w in t for w in _grams(token[:20], 8))
        ):
            continue
        if (
            words
            and sum(w in t for w in words) >= 0.45 * len(words)
            and (token[:9] in t or len(words) < 5 or any(w in t for w in _grams(token[: len(token) // 3])))
        ):
            return True
    return False


def _nearby(e, rows, tokens, indices):
    """A typo at the same location is not an unclaimed reference.

    One OCR box can contain many publications. Compare the content as
    well as the uid and don't conflate unrelated works by the same author.
    """
    for i in indices:
        t = tokens[i]
        same = rows[i].get("uid") == e.uid
        if same and "\n" in rows[i]["raw"] and len(e.token) >= 10 and not LINK.search(e.raw):
            for line in rows[i]["raw"].splitlines():
                part = key(line)
                if (
                    len(part) == len(e.token)
                    and _numeric(part) == _numeric(e.token)
                    and sum(a != b for a, b in zip(part, e.token)) <= (2 if len(part) >= 20 else 1)
                ):
                    return True
        if same and e.kind == "catalogue" and len(e.token) >= 7 and e.token[:-3] in t:
            return True
        if (
            same
            and len(t) > len(e.token) >= 24
            and e.token[-20:] in t
            and SequenceMatcher(None, t, e.token, autojunk=False).find_longest_match().size
            >= 0.76 * len(e.token)
        ):
            return True
        if not t or min(len(t), len(e.token)) < 0.55 * max(len(t), len(e.token)):
            continue
        if e.kind == "link" and _numeric(t) != _numeric(e.token):
            continue
        seq = SequenceMatcher(None, t, e.token, autojunk=False)
        if seq.quick_ratio() < 0.68:
            continue
        if same:
            shared = seq.find_longest_match().size
            if (
                shared >= 18
                and shared >= 0.48 * min(len(t), len(e.token))
                and (t[:4] == e.token[:4] or t[-7:] == e.token[-7:])
            ):
                return True
            if seq.ratio() >= 0.68 or seq.quick_ratio() >= 0.95 and len(t) > 10:
                return True
        elif seq.ratio() >= 0.88:
            return True
    return False


def _running_title(row, page):
    if LINK.search(row["raw"]):
        return False
    p = row["page"]
    view = page(p)
    t = key(row["raw"])
    for u in view["unified"]:
        if u.get("uid") != row.get("uid"):
            continue
        if key(u.get("main_text")) != t:
            # A running journal name may be the first or last line of an
            # OCR body block. Require the identical isolated marginal on
            # two different earlier pages, not a substring in a citation.
            lines = (u.get("main_text") or "").splitlines()
            if len(t) < 9 or not lines or t not in {key(lines[0]), key(lines[-1])}:
                continue
            return (
                sum(
                    any(
                        v.get("type") in {"Page-header", "Page-footer"} and key(v.get("main_text")) == t
                        for v in page(q).get("unified", ())
                    )
                    for q in range(max(1, p - 5), p)
                )
                >= 2
            )
        if u.get("type") == "Page-header":
            return True
        box = u.get("box")
        if (
            p > 2
            and box
            and view.get("w")
            and view.get("h")
            and len(t) > 15
            and (box[1] < view["h"] * 0.135 or box[0] > view["w"] * 0.9)
        ):
            return any(
                v.get("type") == "Page-header" and key(v.get("main_text")) == t
                for q in (p - 2, p - 1)
                for v in page(q).get("unified", ())
            )
    return False


def _number_anchors(entries, rows, pairs, tokens):
    """Recognize a clipped numbered entry without accepting an arbitrary prefix."""
    free = set(range(len(entries))) - set(pairs.values())
    for i, r in enumerate(rows):
        if i in pairs or not r.get("num") or len(tokens[i]) < 18:
            continue
        matches = [
            j
            for j in free
            if entries[j].page == r["page"]
            and str(sequence_number(entries[j].raw)) == str(r["num"])
            and entries[j].channels
            and (
                entries[j].token.startswith(tokens[i])
                or (
                    r.get("uid") == entries[j].uid
                    and len(tokens[i]) >= 36
                    and SequenceMatcher(None, entries[j].token[:36], tokens[i][:36]).ratio() >= 0.90
                )
            )
        ]
        if len(matches) == 1:
            pairs[i] = matches[0]
            free.remove(matches[0])


def _numbered_run(entries, pairs, rows):
    """Only restore holes bounded by two correctly numbered original rows.

    Numbering may restart by subsection. Never infer an index from a
    document-wide count, or use an unrelated section as an endpoint.
    """
    ordered = sorted((j, i) for i, j in pairs.items())
    allowed = set()
    for (first, a), (last, b) in itertools.pairwise(ordered):
        if b != a + 1 or last <= first + 1:
            continue
        lo = sequence_number(entries[first].raw)
        hi = sequence_number(entries[last].raw)
        if (
            not lo
            or not hi
            or hi - lo != last - first
            or hi - lo > 40
            or str(rows[a].get("num")) != str(lo)
            or str(rows[b].get("num")) != str(hi)
        ):
            continue
        run = entries[first : last + 1]
        if any(
            sequence_number(e.raw) != lo + k
            or e.tag != run[0].tag
            or e.raw.startswith("[") != run[0].raw.startswith("[")
            for k, e in enumerate(run)
        ):
            continue
        if any(
            not e.printed
            or not e.channels
            or not e.kind
            or len(e.token) < 7
            or not (e.standalone or len(e.channels) >= 2)
            for e in run[1:-1]
        ):
            continue
        allowed.update(range(first + 1, last))
    # A complete bracketed series is also evidence for undated titles.
    # Accept no restarts, repeated markers, other sections or extrapolations.
    marked = [
        (j, sequence_number(e.raw))
        for j, e in enumerate(entries)
        if e.raw.startswith(("[", "〔")) and sequence_number(e.raw)
    ]
    if (
        len(marked) >= 5
        and len(rows) == len(pairs) >= 3
        and all(n == k + 1 for k, (j, n) in enumerate(marked))
        and all(
            entries[j].tag == entries[0].tag and entries[j].raw[0] == entries[0].raw[0] for j, n in marked
        )
        and all(
            entries[j].raw.startswith(("[", "〔"))
            and key(rows[i]["raw"]).startswith(str(sequence_number(entries[j].raw)))
            and rows[i].get("style") == "bracketed"
            for j, i in ordered
        )
    ):
        anchored = set(pairs.values())
        for (j, num), (following, _) in itertools.pairwise(marked):
            e = entries[j]
            if j in anchored or following != j + 1 or not e.printed or len(e.token) < 9:
                continue
            # Bound an omitted prefix or interior interval by two known
            # items, and require an independent complete OCR reading.
            if len([a for a in anchored if j < a <= j + 6]) < 2:
                continue
            if len(e.standalone) >= 2 and len(e.channels) >= 2:
                e.kind = e.kind or "record"
                allowed.add(j)
            elif (
                e.standalone
                and e.channels
                and re.search(r"(?:법률|법|지침|시행령)\s*제\s*\d+조\s*[(（].+[)）]$", e.raw)
                and any(j - 3 <= a < j for a in anchored)
            ):
                e.kind = "statute"
                allowed.add(j)
    # A terminal list of named websites is sometimes dropped altogether.
    # Prove an uninterrupted sequence from 1, including every retained row.
    # Do not extrapolate a number from a partially observed series.
    if (
        len(rows) >= 3
        and len(rows) < len(entries)
        and all(pairs.get(i) == i and sequence_number(r["raw"]) == i + 1 for i, r in enumerate(rows))
        and all(
            sequence_number(e.raw) == j + 1
            and e.tag == entries[0].tag
            and e.raw.startswith("[") == entries[0].raw.startswith("[")
            for j, e in enumerate(entries)
        )
        and all(
            e.printed and len(e.standalone) >= 2 and e.kind in {"web", "link"} and SITE.search(e.raw)
            for e in entries[len(rows) :]
        )
    ):
        allowed.update(range(len(rows), len(entries)))
    # Require a complete prefix starting at 1 and two retained successors
    # under the same named subsection when the numbering restarts.
    if len(pairs) == len(rows):
        for (start, _), (second, _) in itertools.pairwise(ordered):
            number = sequence_number(entries[start].raw)
            if (
                not number
                or not 2 <= number <= 32
                or start < number - 1
                or second != start + 1
                or sequence_number(entries[second].raw) != number + 1
                or not PRIMARY.search(key(entries[start].tag))
            ):
                continue
            first = start - number + 1
            if all(
                e.printed
                and e.tag == entries[start].tag
                and sequence_number(e.raw) == i + 1
                and e.kind in {"statute", "judgment", "catalogue", "archive"}
                and e.channels
                and (len(e.channels) >= 2 or e.standalone)
                for i, e in enumerate(entries[first:start])
            ):
                allowed.update(range(first, start))
    return allowed


def _verified_anchor(row, e, removed):
    """Repair an affected anchor without re-parsing unrelated citations."""
    if not e.printed or not e.channels or row.get("num") or row.get("uid") != e.uid:
        return False
    raw = row["raw"]
    trusted = row.get("printed_structure") or {}
    if (
        trusted.get("full_text")
        and len(key(trusted["full_text"])) > len(e.token)
        and key(trusted["full_text"]).startswith(e.token)
    ):
        # A separately corroborated continuation must not be truncated
        # by a cosmetic rewrite of its first line.
        return False
    if key(raw) != e.token:
        # The short duplicate may carry a more accurate structured title.
        # Require the complete printed reading to confirm that exact title.
        return any(
            r.get("uid") == e.uid
            and len(key(r.get("title"))) >= 15
            and key(r["raw"]) == key(raw)[: len(key(r["raw"]))]
            and key(r["title"]) in e.token
            and key(r["title"]) not in key(raw)
            and SequenceMatcher(None, key(raw), e.token, autojunk=False).ratio() >= 0.94
            for r in removed
        )
    if len(e.channels) < 2 or raw == e.raw:
        return False
    if re.search(r'(?:"[^"“”]{8,}”|“[^"“”]{8,}")', raw) and re.search(r'“[^“”]+”|"[^"]+"', e.raw):
        return True
    return bool(
        re.search(r"(?i)</?su[bp]>", raw[:30])
        and re.match(r"^[A-Z가-힣][^:]*?\((?:19|20)\d\d\)", source.clean(raw))
        and not LINK.search(raw)
        and len(e.standalone) >= 2
        and any("<" in str(a) for a in row.get("authors") or [])
        and not re.search(r"(?i)<su[bp]>[-+\d]", raw)
    )


def _hanging_work(e, rows, tokens, free):
    """A partial author line or an isolated end-page + DOI, at a real turn."""
    if (
        not e.printed
        or not e.channels
        or len(e.lines) < 2
        or len(e.token) < 38
        or e.kind not in {"publication", "dated", "quoted", "doi_publication", "web"}
        or sequence_number(e.raw)
        or not source.YEAR.search(e.raw)
    ):
        return None
    final = e.lines[-1]
    if (e.page, e.start.col) == (final.p, final.col):
        return None
    doi = re.search(r"(?i)(?:https?://(?:dx[.])?doi[.]org/|doi\s*:?\s*)10[.]\d{4,9}/\S+$", e.raw)
    if not doi and (len(e.channels) < 2 or LINK.search(e.raw) or not COMPLETE.search(e.raw)):
        return None
    head = "".join(key(l.text) for l in e.lines if (l.p, l.col) == (e.page, e.start.col))
    tail = e.token[len(head) :]
    if min(len(head), len(tail)) < 14 or not e.token.startswith(head):
        return None
    matches = []
    for i in free:
        r = rows[i]
        if (
            tokens[i] == head
            and len(head) >= 19
            and e.uid == r.get("uid")
            and source.YEAR.search(r["raw"])
            and not COMPLETE.search(r["raw"])
            and (doi or len(head) >= 26)
        ):
            matches.append(i)
        if (
            doi
            and tokens[i] == tail
            and r.get("page") == final.p
            and re.match(
                r"^(?:\d{1,5}[.]?\s*)?(?:https?://(?:dx\.)?doi\.org/|doi[: ])", r["raw"], re.IGNORECASE
            )
        ):
            matches.append(i)
    return matches[0] if len(matches) == 1 else None


def _fragment(e, rows, tokens, free):
    """Extend a lone page-top continuation with its missing printed first half."""
    if uid := e.alternatives.get("locator_unit"):
        ids = [
            h
            for h in free
            if rows[h].get("uid") == uid
            and len(tokens[h]) >= 9
            and e.token.endswith(tokens[h])
            and re.search(r"검색일", rows[h]["raw"])
            and not any(rows[h].get(z) for z in ("manual", "source_review", "printed_structure"))
        ]
        return ids[0] if len(ids) == 1 else None
    if len(e.lines) < 2 or e.lines[-1].p != e.page + 1 or len(e.channels) < 2:
        return None
    tail = "".join(key(l.text) for l in e.lines if l.p > e.page)
    imprint = (
        len(e.channels) >= 3
        and len(e.lines) == 2
        and e.start.text.endswith("서")
        and re.fullmatch(r"울:\s*[가-힣]{2,20},\s*(?:19|20)\d\d[.]?", e.lines[-1].text)
    )
    if (not imprint and len(tail) < 10) or len(e.token) - len(tail) < 15 or not e.token.endswith(tail):
        return None
    found = [i for i in free if rows[i]["page"] == e.page + 1 and tokens[i] == tail]
    return found[0] if len(found) == 1 else None


def _numbered_web_tail(rows, entries):
    """Fold a flat numbered list ending in separately printed web locators.

    All existing numbered rows must match full, consecutive printed spans.
    Each missing title has its own literal number and an explicit URL line.
    """
    if len(rows) < 3 or not all(row.get("style") == "bracketed" for row in rows):
        return []
    blocks = [j for j, e in enumerate(entries) if re.match(r"^\[\d{1,3}\]", e.raw)]
    old = [(h, row) for h, row in enumerate(rows) if row.get("num")]
    if len(old) < 3 or len(blocks) <= len(old) or blocks[0] != 0 or len(blocks) > len(old) + 10:
        return []
    new = []
    for num, (j, end) in enumerate(zip(blocks, blocks[1:] + [len(entries)]), 1):
        parts = entries[j:end]
        head = parts[0]
        token = "".join(e.token for e in parts)
        if not head.printed or sequence_number(head.raw) != num or head.tag != entries[0].tag:
            return []
        if num <= len(old):
            _, row = old[num - 1]
            if str(row["num"]) != str(num) or key(row["raw"]) != token:
                return []
            continue
        if not 2 <= len(parts) <= 4 or len(head.standalone) < 2 or len(head.token) < 12:
            return []
        if not all(
            e.printed and e.page == head.page and e.start.col == head.start.col and e.tag == head.tag
            for e in parts
        ):
            return []
        channels = sorted(set.intersection(*(set(e.channels) for e in parts)))
        addr = "".join(e.raw.strip() for e in parts[1:])
        if (
            len(channels) < 2
            or not re.fullmatch(r"(?i)Available:\s*(?:https?://)?[\w.-]+\.[a-z]{2,}/\S+", addr)
            or addr.endswith(("=", "/", "-", "?", "&"))
        ):
            return []
        raw = head.raw + " " + addr
        new.append(
            (
                None,
                replace(
                    head,
                    raw=raw,
                    token=token,
                    kind="web",
                    channels=channels,
                    standalone=[],
                    lines=[l for e in parts for l in e.lines],
                ),
                "insert",
            )
        )
    return [(i, None, "keep") for i in range(len(rows))] + new


def _order_gap_pages(result, rows, entries, pairs, pages):
    """Merge a late run into the surrounding printed order, keeping other slots."""
    if not pages:
        return result
    positions = {id(e): j for j, e in enumerate(entries)}
    by_head = defaultdict(list)
    for j, e in enumerate(entries):
        if e.printed and len(e.channels) >= 2 and len(e.token) >= 18:
            by_head[e.token[:18]].append(j)
    order = {}
    for pos, (i, e, _) in enumerate(result):
        if e and id(e) in positions:
            order[pos] = positions[id(e)]
            continue
        if (
            e
            or i is None
            or rows[i]["page"] not in pages
            or any(rows[i].get(k) for k in ("manual", "source_review", "num"))
        ):
            continue
        j = pairs.get(i)
        t = key(rows[i]["raw"])
        if j is None:
            options = by_head[t[:18]]
            if len(options) != 1:
                continue
            j = options[0]
        target = entries[j]
        if not (target.printed and target.channels):
            continue
        if target.uid == rows[i].get("uid") and target.page == rows[i]["page"]:
            order[pos] = j
        elif (
            len(t) >= 40
            and t == target.token
            and len(target.channels) >= 2
            and len(by_head[t[:18]]) == 1
            and abs(target.page - rows[i]["page"]) == 1
            and not rows[i].get("printed_structure")
        ):
            # Only update coordinates. Preserve the previously parsed citation.
            target.alternatives["verified_location"] = True
            result[pos] = (i, target, "restore_text")
            order[pos] = j
            pages.add(target.page)
    # Preserve unmatched entries and the relative order of identical starts.
    slots = [k for k, j in order.items() if entries[j].page in pages]
    ordered = [result[k] for k in sorted(slots, key=order.get)]
    for k, item in zip(slots, ordered):
        result[k] = item
    return result


def _plan(rows, page, entries):
    """Return (retained input, new entry, operation) in publication order."""
    if len(entries) < 3:
        return []
    terminal = _numbered_web_tail(rows, entries)
    if terminal:
        return terminal
    tokens = [key(r["raw"]) for r in rows]
    combined = "".join(tokens)
    entries = repeated_sources(entries, combined)
    pairs = _find_pairs(entries, tokens)
    runs = clusters(entries)
    # A short law or a catalogue number can be hidden in the tolerance of
    # a long fuzzy anchor. Prefer an exact, complete two-entry partition.
    for i, j in list(pairs.items()):
        if tokens[i] == entries[j].token:
            continue
        if "\n" in rows[i]["raw"]:
            choices = [
                h
                for h, entry in enumerate(entries)
                if entry.uid == entries[j].uid and (h == j or h not in pairs.values())
            ]
            parts = structured_partition(rows[i], entries, choices)
            if (
                j in parts
                and len(parts) > 1
                and all(
                    not any(h != i and entries[k].token in t for h, t in enumerate(tokens)) for k in parts
                )
            ):
                del pairs[i]
                continue
        for k in (j - 1, j + 1):
            if not 0 <= k < len(entries) or k in pairs.values():
                continue
            a, b = sorted((j, k))
            if (
                tokens[i] == entries[a].token + entries[b].token
                and all(
                    entries[h].printed
                    and len(entries[h].standalone) >= 2
                    and separable(entries[h], h, runs)
                    for h in (a, b)
                )
                and boundary(entries[a], entries[b])
            ):
                del pairs[i]
                break
    # When two channels emitted identical works in one OCR cell, retain
    # the version with an intact parsed title and no OCR script tags.
    same = defaultdict(list)
    for i, row in enumerate(rows):
        same[row.get("uid"), tokens[i]].append(i)
    for i, j in list(pairs.items()):
        group = same[entries[j].uid, entries[j].token]
        if (
            i in group
            and len(group) > 1
            and len(entries[j].standalone) >= 2
            and not any(h != i and h in pairs for h in group)
        ):
            winner = min(
                group,
                key=lambda h: (
                    bool(re.search(r"(?i)</?su[bp]>", rows[h]["raw"])),
                    not rows[h].get("title"),
                    -h,
                ),
            )
            if winner != i:
                pairs[winner] = pairs.pop(i)
    rotations = crossed_columns(rows, tokens, entries, page)
    if not rotations:
        rotations = clipped_after_repeat(rows, tokens, entries, pairs)
    rotated = {i for group in rotations.values() for i in group}
    for i in rotated:
        pairs.pop(i, None)
    _number_anchors(entries, rows, pairs, tokens)
    limited = (
        len(pairs) == 1
        and len(rows) == 2
        and pairs.get(0) == 0
        and len(entries) >= 5
        and entries[1].uid == rows[1].get("uid")
        and entries[1].token[:3] == tokens[1][:3]
        and entries[1].kind == "publication"
        and len(entries[1].standalone) >= 2
        and sum(e.printed and len(e.standalone) >= 2 and e.kind == "web" for e in entries[2:]) >= 2
    )
    if (
        len(pairs) < 2
        and not limited
        and not (
            len(pairs) == len(rows) == 1
            and len(entries) >= 4
            and all(
                e.printed and len(e.channels) >= 2 and e.kind in {"site", "web", "link", "directory"}
                for j, e in enumerate(entries)
                if j not in pairs.values()
            )
        )
    ):
        return []
    used = set(pairs.values()) | set(rotations)
    unpaired = set(range(len(rows))) - set(pairs) - rotated
    allowed = _numbered_run(entries, pairs, rows)
    nearby = defaultdict(list)
    for i in unpaired:
        nearby[rows[i]["page"]].append(i)
    fresh, split, skip, extend = set(), {}, set(rotated), {}
    frequencies = Counter(e.token for e in entries)
    for i, t in enumerate(tokens):
        if i in pairs or i in rotated:
            continue
        choices = [j for j, e in enumerate(entries) if j not in used and abs(e.page - rows[i]["page"]) <= 1]
        directory = structured_partition(rows[i], entries, choices) or directory_partition(
            rows[i], entries, choices
        )
        if directory and all(
            not any(h != i and entries[j].token in token for h, token in enumerate(tokens))
            for j in directory
        ):
            unique = {}
            for j in directory:
                original = unique.setdefault(entries[j].token, j)
                if original != j:
                    entries[original].alternatives.setdefault("repeated_lines", []).append(
                        [vars(l) for l in entries[j].lines]
                    )
            split[i] = list(unique.values())
            used.update(directory)
            fresh.update(split[i])
            skip.add(i)
            continue
        group = _split_group(t, entries, choices)
        if not group and LINK.search(rows[i]["raw"]):
            group = _url_partition(rows[i]["raw"], entries, choices)
        if (
            group
            and (
                (
                    all(boundary(entries[j], entries[k]) for j, k in itertools.pairwise(group))
                    and all(separable(entries[j], j, runs) for j in group)
                )
                or (
                    not rows[i].get("manual")
                    and not rows[i].get("source_review")
                    and not rows[i].get("printed_structure")
                    and independently_printed(group, entries, t)
                )
            )
            and all(
                frequencies[entries[j].token] == 1
                and not any(h != i and entries[j].token in other for h, other in enumerate(tokens))
                for j in group
            )
        ):
            for j in group:
                entries[j].kind = entries[j].kind or ("web" if LINK.search(entries[j].raw) else "partition")
            split[i] = group
            used.update(group)
            fresh.update(group)
            skip.add(i)
        elif group and all(
            frequencies[entries[j].token] == 1
            and not any(h != i and entries[j].token in other for h, other in enumerate(tokens))
            for j in group
        ):
            parts = parallel_parts(rows[i], group, entries, t)
            if parts:
                for j, value in parts.items():
                    entries[j] = value
                split[i] = list(parts)
                used.update(group)
                fresh.update(parts)
                skip.add(i)
    restored = overlapping_lists(rows, tokens, unpaired - skip, entries, pairs, used, frequencies)
    for indices in restored.values():
        skip.update(indices)
    restored.update(
        realign(rows, tokens, unpaired - skip, entries, pairs, used | set(restored), runs, frequencies)
    )
    restored.update(rotations)
    for j, indices in restored.items():
        entries[j].fragments = indices
        for i in indices:
            if pairs.get(i) == j:
                del pairs[i]
        skip.update(indices)
        fresh.add(j)
        used.add(j)
    comparison = [
        value
        for i, t in enumerate(tokens)
        for value in ([entries[j].token for j in split[i]] if i in split else [t])
    ]
    # Include independently established physical starts on both sides,
    # before iterating candidates. A missing subsection can otherwise
    # acquire one more neighbour on each subsequent pass.
    confirmed = used | {
        j
        for j, e in enumerate(entries)
        if e.printed and len(e.channels) >= 2 and e.standalone and sufficient(e, j, runs)
    }
    exact_authors = {
        j for i, j in pairs.items() if entries[j].token == tokens[i] and rows[i].get("authors")
    }
    for j, e in enumerate(entries):
        if j in used or frequencies[e.token] != 1:
            continue
        if limited and not (j >= 2 and e.printed and e.kind == "web" and len(e.standalone) >= 2):
            continue
        part = _hanging_work(e, rows, tokens, unpaired - skip)
        if part is None:
            if not (j in allowed or sufficient(e, j, runs) or bounded(entries, j, used)):
                form = anchored_form(entries, j, confirmed)
                if (
                    e.kind == "ditto"
                    and j - 1 in exact_authors
                    and e.printed
                    and len(e.standalone) >= 2
                    and e.tag == entries[j - 1].tag
                    and entries[j - 1].page == e.page
                    and abs(entries[j - 1].start.x - e.start.x) < 0.008
                ):
                    mark = re.match(r"^_{2,}[. ]*(?=(?:19|20)\d\d)", e.start.text)
                    if mark:
                        e.raw = mark[0] + e.raw.lstrip(". ")
                        form = "ditto"
                classics = explicit_classics(e)
                if classics and not any(
                    key(t) in tokens
                    or any(
                        t in r["raw"] and (t.startswith("『") or not source.YEAR.search(r["raw"]))
                        for r in rows
                    )
                    for t in classics
                ):
                    form = "primary_list"
                if not form and not allowed:
                    form = listed_form(entries, j, confirmed)
                if not form and not allowed:
                    form = _omitted_in_run(entries, j, confirmed)
                if not form:
                    continue
                e.kind = form
            part = _fragment(e, rows, tokens, unpaired - skip)
        if part is not None:
            rest = tokens[:part] + tokens[part + 1 :]
            if not _overlaps(e, rest, "".join(rest)):
                fresh.add(j)
                extend[j] = part
                skip.add(part)
            continue
        if e.kind in {"link", "directory"} and _distinct_address(e, rows, tokens, pairs, entries):
            fresh.add(j)
            continue
        if _nearby(e, rows, tokens, nearby[e.page]):
            continue
        if _overlaps(e, comparison, combined) and not _separate_publication(
            entries, j, tokens, pairs, confirmed
        ):
            continue
        fresh.add(j)
    if not fresh:
        return []
    # A newly restored full work can also explain the spurious prefix
    # of a different old row. Resolve it now, using that new anchor.
    if any(entries[j].token[:18] in combined for j in fresh if len(entries[j].token) >= 18):
        extra = realign(
            rows, tokens, unpaired - skip, entries, pairs, used | fresh, runs, frequencies, restored=fresh
        )
        for j, indices in extra.items():
            entries[j].fragments = indices
            for i in indices:
                if pairs.get(i) == j:
                    del pairs[i]
            skip.update(indices)
            fresh.add(j)
            restored[j] = indices
    skip.update(same_block_copies(rows, tokens, entries, pairs, unpaired - skip))
    for i in sorted(unpaired - skip):
        if duplicate_fragment(i, pairs, entries, rows, tokens, skip):
            skip.add(i)
    if allowed & fresh:
        # Only extend a truncated anchor if it survives verbatim and the
        # printed continuation is not already recorded elsewhere.
        for i, j in list(pairs.items()):
            e = entries[j]
            if (
                j + 1 in allowed
                and j + 1 in fresh
                and sequence_number(e.raw)
                and len(e.channels) >= 2
                and e.token.startswith(tokens[i])
                and len(e.token) - len(tokens[i]) >= 10
                and len(tokens[i]) >= 30
                and COMPLETE.search(e.raw)
                and e.token[len(tokens[i]) :] not in combined
            ):
                extend[j] = i
                skip.add(i)
                fresh.add(j)
                del pairs[i]
        counts = Counter(sequence_number(e.raw) for e in entries)
        for i in unpaired - skip:
            num = sequence_number(rows[i]["raw"])
            if not num or counts[num] != 1:
                continue
            if any(
                abs(i - h) == 1
                and sequence_number(entries[j].raw) == num
                and entries[j].token == tokens[h]
                and len(tokens[i]) >= 24
                and SequenceMatcher(None, tokens[i], tokens[h], autojunk=False).ratio() >= 0.95
                for h, j in pairs.items()
            ):
                skip.add(i)
        if (
            len(pairs) == len(rows)
            and fresh <= allowed
            and all(sequence_number(e.raw) for e in entries[: max(fresh) + 1])
        ):
            # A previously interleaved list can be reordered when every
            # original item can be placed unambiguously in a numbered section.
            numbered = [(j, (i, None, "keep")) for i, j in pairs.items()]
            numbered += [(j, (None, entries[j], "insert")) for j in sorted(fresh)]
            return [record for j, record in sorted(numbered)]
    # Remove an exact running head only during a successful recovery and
    # only with evidence from its original block, never from a title guess.
    for i, r in enumerate(rows):
        if (i not in pairs or not entries[pairs[i]].printed) and i not in skip and _running_title(r, page):
            skip.add(i)
    # The existing list is the authority for relative order. Split items
    # re-enter at their printed positions, even across a page break.
    bins = defaultdict(list)
    origin = {j: i for i, group in split.items() for j in group}
    origin.update(extend)
    origin.update((j, indices[0]) for j, indices in restored.items())
    ordered = list(range(len(rows)))
    if len(pairs) >= 0.65 * len(rows):
        # Some upstream passes recover a previous page by appending it.
        # Reorder only when every anchor supports the printed page order.
        physical = sorted(ordered, key=lambda i: rows[i]["page"])
        if len(pairs) + len(skip) == len(rows):
            physical = sorted(physical, key=lambda i: pairs.get(i, len(entries)))
        check = [pairs[i] for i in physical if i in pairs]
        if check == sorted(check):
            ordered = physical
    # Recover inversions among independently located anchors. Unmatched
    # slots keep their order. Never sort a numbered bibliography by text.
    if (
        len(pairs) >= 3
        and len(pairs) >= 0.50 * (len(rows) - len(skip))
        and len(pairs) + len(fresh) >= 0.55 * (len(rows) - len(skip) + len(fresh))
        and not any(rows[i].get("num") for i in pairs)
        and sum(bool(entries[j].channels) for j in pairs.values()) >= 0.9 * len(pairs)
        and all(entries[j].printed and rows[i]["page"] == entries[j].page for i, j in pairs.items())
    ):
        physical = iter(sorted(pairs, key=pairs.get))
        ordered = [
            next(physical) if i in pairs else i for i in sorted(ordered, key=lambda h: rows[h]["page"])
        ]
    # A later page may contain many unmatched sources while the current
    # page is already almost fully accounted for. Restore local order only
    # when all affected anchors on this page have corroborated starts.
    for p in {entries[j].page for j in fresh if j in origin}:
        slots = [k for k, i in enumerate(ordered) if rows[i]["page"] == p and i not in skip]
        located = [k for k in slots if ordered[k] in pairs]
        # A single merged OCR cell can contain a pair of recovered starts
        # appended after a later one. All retained positions in that cell
        # must be anchored independently before using the printed order.
        cell = (
            len(located) == len(slots) >= 3
            and len({rows[ordered[k]].get("uid") for k in slots}) == 1
            and any(
                rows[i].get("uid") == rows[ordered[slots[0]]].get("uid") and rows[i]["page"] == p
                for i in split
            )
        )
        if not cell and len(located) < max(4, 0.85 * len(slots)):
            continue
        subset = [ordered[k] for k in located]
        if all(
            not rows[i].get("num")
            and entries[pairs[i]].printed
            and entries[pairs[i]].page == p
            and entries[pairs[i]].channels
            for i in subset
        ):
            for slot, i in zip(located, sorted(subset, key=pairs.get)):
                ordered[slot] = i
    # Flat layouts can split every item into separate lines. For placement
    # only, locate a row by an exact run of lines in its own block.
    placement = pairs.copy()
    if not origin and any(entries[j].kind == "statute" for j in fresh):
        groups = defaultdict(list)
        for j, e in enumerate(entries):
            if e.printed and e.channels:
                groups[e.page, e.uid].append(j)
        for i in unpaired - skip:
            if len(tokens[i]) < 20:
                continue
            places = groups[rows[i]["page"], rows[i].get("uid")]
            for k, j in enumerate(places):
                if j in used or j in fresh or not tokens[i].startswith(entries[j].token):
                    continue
                value = entries[j].token
                for h in places[k + 1 : k + 6]:
                    if h in used or h in fresh or not tokens[i].startswith(value + entries[h].token):
                        break
                    value += entries[h].token
                    if value == tokens[i]:
                        placement[i] = j
                        break
                if i in placement:
                    break
    anchors = sorted((placement[i], rank) for rank, i in enumerate(ordered) if i in placement)
    slots = {}
    inverted_pages = set()
    for j in sorted(fresh):
        before = next(((jj, i) for jj, i in reversed(anchors) if jj < j), None)
        after = next(((jj, i) for jj, i in anchors if jj > j), None)
        if before and after and before[1] >= after[1]:
            if j in origin:
                return []
            # An older extraction can append the top of a page after the
            # bottom. Recover isolated works only if both printed neighbours
            # survived and all three starts are unambiguous on the same page.
            prev, nxt = entries[before[0]], entries[after[0]]
            work = entries[j]
            if not (
                before[0] == j - 1
                and after[0] == j + 1
                and prev.page == work.page == nxt.page
                and prev.start.col == work.start.col == nxt.start.col
                and all(e.printed and len(e.channels) >= 2 for e in (prev, work, nxt))
                and len(work.standalone) >= 2
                and len(work.token) >= 20
                and work.kind in ("publication", "doi_publication", "dated", "web")
                and not any(sequence_number(e.raw) for e in (prev, work, nxt))
                and all(not rows[ordered[p]].get("num") for p in (before[1], after[1]))
            ):
                continue
            inverted_pages.add(work.page)
            before = None
        if not before and not after:
            return []
        if entries[j].page < min(r["page"] for r in rows):
            index = 0
        elif entries[j].page > max(r["page"] for r in rows) or limited:
            index = len(rows)
        elif after and (not before or after[0] - j < j - before[0]):
            index = after[1]
        else:
            index = before[1] + 1
        # Preserve intervening rows on earlier pages.
        while (
            index < len(rows)
            and rows[ordered[index]]["page"] < entries[j].page
            and ordered[index] not in pairs
            and ordered[index] not in skip
        ):
            index += 1
        action = (
            "realign"
            if j in restored
            else "extend"
            if j in extend
            else "split"
            if j in origin
            else "insert"
        )
        slots[j] = (index, action)
    # The nearest anchors can be on opposite sides of an unplaced row.
    # Never weave that row into consecutive works in one printed block.
    # A genuinely intervening physical entry must retain its own slot.
    for i, group in split.items():
        if (
            len(group) > 1
            and group[-1] - group[0] + 1 == len(group)
            and all(
                entries[j].uid == rows[i].get("uid") and entries[j].page == rows[i]["page"] and j in slots
                for j in group
            )
        ):
            left, right = slots[group[0]][0], slots[group[-1]][0]
            if left < right:
                pos = min(right, max(left, ordered.index(i)))
                for j in group:
                    slots[j] = (pos, slots[j][1])
    for j, (index, action) in slots.items():
        bins[index].append((origin.get(j), entries[j], action))
    if not bins:
        return []
    result = []
    removed = [rows[h] for h in skip]
    for i in range(len(rows) + 1):
        result.extend(bins[i])
        if i < len(rows) and ordered[i] not in skip:
            old = ordered[i]
            anchor = entries[pairs[old]] if old in pairs else None
            presentation = (
                anchor
                and len(anchor.channels) >= 2
                and "[paper presentation]" in anchor.raw.lower()
                and "[paper presentation]" in (rows[old].get("title") or "").lower()
            )
            if anchor and (presentation or _verified_anchor(rows[old], anchor, removed)):
                result.append((old, anchor, "restore_text"))
            else:
                result.append((old, None, "keep"))
    return _order_gap_pages(result, rows, entries, pairs, inverted_pages)


def _dated_locator(head, e):
    """A press date in the article URL can bind an isolated following line.

    Check the address itself, never the access date printed after it. At a
    page turn require a hanging line at the opposite margin of adjacent pages.
    """
    last = head.lines[-1]
    if e.page == last.p:
        if head.uid != e.uid or not -0.005 <= e.start.y - last.b <= 0.04:
            return False
    elif not (
        e.page == last.p + 1
        and last.b > 0.75
        and e.start.y < 0.23
        and 0.01 < e.start.x - head.start.x < 0.16
    ):
        return False
    if not re.search(r'[「“"].{6,}[」”"]', head.raw) or re.search(
        r"검색|열람|인출|(?i:accessed)", head.raw
    ):
        return False
    dates = re.findall(r"(?<!\d)((?:19|20)\d\d)[ ./년-]+(\d{1,2})[ ./월-]+(\d{1,2})(?!\d)", head.raw)
    if len(dates) != 1:
        return False
    year, month, day = map(int, dates[0])
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return False
    addr = e.raw.split(maxsplit=1)[0].partition("://")[-1].partition("/")[2]
    return f"{year}{month:02}{day:02}" in addr or f"{month:02}{day:02}{year}" in addr


def _attach_addresses(rows, edits, entries):
    """Join a locator to an already present work, never as a new title.

    Require the complete name in the same physical block, or an explicit
    access label immediately above the URL. A page turn can leave the
    last words of a thesis repeated at the start of the link.
    """
    if not edits or not any(
        e is not None and action == "insert" and e.kind in {"link", "web"} for _, e, action in edits
    ):
        return edits
    owners = defaultdict(list)
    for i, _, action in edits:
        if action == "keep" and not sequence_number(rows[i]["raw"]) and not LINK.search(rows[i]["raw"]):
            owners[rows[i].get("uid")].append(i)
    previous = {id(b): a for a, b in itertools.pairwise(entries)}
    extensions, absorbed = {}, set()
    for _, e, action in edits:
        if action != "insert" or not e.printed or len(e.channels) < 2 or e.kind not in {"web", "link"}:
            continue
        if (
            e.kind == "web"
            and len(e.lines) == 2
            and len(e.channels) >= 2
            and re.fullmatch(r".{0,12}(?:석사|박사)(?:학위)?논문[.。]?", e.start.text)
            and re.match(r"(?i)^https?://(?:www\.)?riss\.kr/", e.lines[1].text)
        ):
            suffix = key(e.start.text)
            candidates = [
                k
                for k in owners[e.uid]
                if key(rows[k]["raw"]).endswith(suffix)
                and len(suffix) >= 7
                and len(key(rows[k]["raw"])) > len(suffix) + 16
                and source.YEAR.search(rows[k]["raw"])
            ]
            if len(candidates) == 1 and candidates[0] not in extensions:
                k = candidates[0]
                raw = rows[k]["raw"].rstrip() + " " + e.lines[1].text
                extensions[k] = replace(e, raw=raw, token=key(raw), standalone=[])
                absorbed.add(id(e))
            continue
        head = previous.get(id(e))
        if (
            not head
            or e.kind != "link"
            or not LINK.match(e.raw)
            or not head.printed
            or LINK.search(head.raw)
        ):
            continue
        shared = sorted(set(head.channels) & set(e.channels))
        if len(shared) < 2 or head.start.col != e.start.col or not source.YEAR.search(head.raw):
            continue
        explicit = re.search(r"(?i)\b(?:available(?: at| from)?|retrieved from|URL)\s*[:：]$", head.raw)
        # A bare locator whose path repeats the distinctive words of the
        # preceding title can also complete a news citation in the same box.
        words = [s.lower() for s in re.findall(r"[A-Za-z]{5,}", head.raw)]
        slug = (
            e.uid == head.uid
            and len(words) >= 4
            and sum(w in e.raw.lower() for w in words) >= max(4, len(words) * 0.7)
        )
        if not ((head.page == e.page and (explicit or slug)) or _dated_locator(head, e)):
            continue
        matches = [k for k in owners[head.uid] if key(rows[k]["raw"]) == head.token]
        if len(matches) == 1 and matches[0] not in extensions:
            k = matches[0]
            raw = rows[k]["raw"].rstrip() + " " + e.raw
            extensions[k] = replace(
                head,
                raw=raw,
                token=key(raw),
                kind="web",
                lines=head.lines + e.lines,
                channels=shared,
                standalone=[],
            )
            absorbed.add(id(e))
    return [
        (i, extensions[i], "extend") if action == "keep" and i in extensions else (i, e, action)
        for i, e, action in edits
        if id(e) not in absorbed
    ]


def _merge_links(rows, edits, entries):
    """Reunite an isolated parenthesized URL with the quoted source above.

    The unchanged text of both halves must be present in order. Keep the
    current spelling when the PDF uses a variant Han character.
    """
    merged = []
    prior_line = {id(b): a for a, b in itertools.pairwise(entries)}
    for i, entry, action in edits:
        if action == "insert" and entry.kind == "link" and LINK.match(entry.raw):
            # A directory may print the site label above the URL. Both
            # lines must be read separately in the very same OCR block.
            label = prior_line.get(id(entry))
            if (
                label
                and label.uid == entry.uid
                and label.printed
                and entry.printed
                and label.page == entry.page
                and label.start.col == entry.start.col
                and 0 < entry.start.y - label.start.y <= 0.045
                and re.search(r"인터넷|웹사이트|온라인", label.tag)
                and re.fullmatch(r"[가-힣A-Za-z ]{2,32},\s*[가-힣‘’『』「」 ]{3,44}", label.raw)
                and len(set(label.standalone) & set(entry.standalone)) >= 2
                and not any(label.token in key(r["raw"]) for r in rows)
                and not any(other is label for _, other, _ in edits)
            ):
                entry = replace(
                    label,
                    raw=label.raw + " " + entry.raw,
                    token=label.token + entry.token,
                    kind="web",
                    lines=label.lines + entry.lines,
                    standalone=[],
                    channels=sorted(set(label.channels) & set(entry.channels)),
                )
        if (
            action == "insert"
            and entry.kind == "link"
            and entry.printed
            and entry.raw.startswith("<")
            and len(entry.standalone) >= 2
            and merged
            and merged[-1][2] == "keep"
        ):
            k = merged[-1][0]
            above = rows[k]
            same = [e for e in entries if e.uid == entry.uid and e.page == entry.page]
            if (
                len(same) == 2
                and same[1] is entry
                and above.get("uid") == entry.uid
                and key(above["raw"]) == same[0].token
                and not LINK.search(above["raw"])
                and re.search(r"[『「].{2,64}[』」][.]?$", above["raw"])
            ):
                common = sorted(set(same[0].channels) & set(entry.channels))
                if len(common) >= 2:
                    raw = above["raw"].rstrip() + " " + entry.raw
                    merged[-1] = (
                        k,
                        replace(
                            same[0],
                            raw=raw,
                            token=key(raw),
                            kind="web",
                            lines=same[0].lines + entry.lines,
                            channels=common,
                            standalone=[],
                        ),
                        "extend",
                    )
                    continue
        if (
            merged
            and entry is None
            and i
            and merged[-1] == (i - 1, None, "keep")
            and rows[i]["page"] == rows[i - 1]["page"]
            and not rows[i].get("num")
            and re.match(r"^[（(](?:https?://|www\.)", rows[i]["raw"], re.IGNORECASE)
            and re.match(r"^[“”‘’「『〈《]", rows[i - 1]["raw"])
            and not LINK.search(rows[i - 1]["raw"])
        ):
            prior = rows[i - 1]
            first = key(prior["raw"])
            candidates = [
                e
                for e in entries
                if e.uid == prior.get("uid")
                and e.printed
                and len(e.lines) >= 2
                and e.channels
                and not LINK.search(e.start.text)
                and key(rows[i]["raw"]) == key(e.lines[-1].text)
                and _urls(rows[i]["raw"]) == _urls(e.lines[-1].text)
            ]
            if len(candidates) == 1:
                item = candidates[0]
                head = "".join(key(l.text) for l in item.lines[:-1])
                if (
                    len(first) >= 5
                    and _numeric(first) == _numeric(head)
                    and (first == head or SequenceMatcher(None, first, head).ratio() >= 0.90)
                ):
                    raw = prior["raw"].rstrip() + " " + rows[i]["raw"].lstrip()
                    merged[-1] = (i - 1, replace(item, raw=raw, token=key(raw), kind="web"), "merge")
                    continue
        merged.append((i, entry, action))
    return merged


def _dedicated_page(rows, entries, page, pdf):
    """Only supersede an all-footnote fallback for a complete, independently
    delimited bibliography. Keep the old note records in the audit.
    """
    if len(entries) < 4 or len({e.page for e in entries}) != 1:
        return []
    p = entries[0].page
    if p < len(pdf) - 8 or any(r["page"] == p for r in rows):
        return []
    view = page(p)
    if not any(
        u.get("type") == "Section-header" and source.ref_heading(u.get("main_text") or "")
        for u in view["unified"]
    ):
        return []
    if len({e.token for e in entries}) != len(entries) or sum(
        len(e.standalone) >= 2 for e in entries
    ) < 0.8 * len(entries):
        return []
    for e in entries:
        if (
            not e.printed
            or not e.standalone
            or not re.match(r"^[A-Z].{1,160}\((?:19|20)\d\d[a-z]?\)", e.raw)
        ):
            return []
        e.kind = classify(e)
        if e.kind not in {"web", "publication", "doi_publication", "dated"}:
            return []
    printed = source.sheet(pdf[p - 1], p, view)
    begin = next((i for i, l in enumerate(printed) if source.ref_heading(l.text)), None)
    if begin is None:
        return []
    body = [l for l in printed[begin + 1 :] if l.y <= entries[-1].lines[-1].y + 0.002]
    if "".join(key(l.text) for l in body) != "".join(e.token for e in entries):
        return []
    margin = [l for l in printed[begin + 1 + len(body) :] if l.y > entries[-1].lines[-1].y + 0.002]
    if any(
        not re.fullmatch(
            r"(?:\d{4}년\d{1,2}월\d{1,2}일|(?:원고|논문)?(?:접수|수정|게재확정)일)", key(l.text)
        )
        for l in margin
    ):
        return []
    return [(None, e, "recover_section") for e in entries]


def _author_profiles(rows, entries, page, pdf):
    """Exclude trailing author biographies only with a verified section and ID."""
    if len(rows) < 5 or not entries or not entries[-1].printed:
        return set()
    final = entries[-1].lines[-1].p
    matches = {
        i: re.search(r"(?i)orcid\.org/(\d{4}-\d{4}-\d{4}-\d{3}[\dX])", r["raw"])
        for i, r in enumerate(rows)
        if r["page"] == final and not r.get("manual") and not r.get("source_review") and not r.get("num")
    }
    # Biographical years can leak from an adjacent column into the very
    # same OCR block as the final bibliography. Require both headings and
    # the entire text exclusively in the other physical column.
    career = {
        i
        for i in matches
        if rows[i].get("style") == "bracketed"
        and re.match(r"^(?:19|20)\d\d년", rows[i]["raw"])
        and len(key(rows[i]["raw"])) >= 12
    }
    # Some journals place short author notes below the received/reviewed
    # dates without an author heading. Require both the printed boundary
    # and independent readings of the full profile.
    bios = {
        i
        for i in matches
        if re.match(r"^\*+\s*[가-힣]{2,5}[은는]\s+", rows[i]["raw"])
        and re.search(r"(?:석사|박사)(?:학위)?를?\s*취득", rows[i]["raw"])
        and re.search(r"관심|재직|역임", rows[i]["raw"])
        and not rows[i].get("printed_structure")
    }
    if bios:
        view = page(final)
        lines = source.sheet(pdf[final - 1], final, view)
        divider = next(
            (
                l
                for l in lines
                if l.y > entries[-1].lines[-1].b
                and re.search(r"투고일|접수일", l.text)
                and re.search(r"심사일|게재", l.text)
            ),
            None,
        )
        if divider:
            below = "".join(key(l.text) for l in lines if l.y > divider.b)
            above = "".join(key(l.text) for l in lines if l.y < divider.y)
            bios = {
                i
                for i in bios
                if key(rows[i]["raw"]) in below
                and key(rows[i]["raw"]) not in above
                and len(
                    {
                        v["ch"]
                        for u in view["unified"]
                        if u["uid"] == rows[i].get("uid")
                        for v in u.get("readings", ())
                        if v.get("ch") and key(rows[i]["raw"]) in key(v.get("text"))
                    }
                )
                >= 2
            }
        else:
            bios = set()
    if not any(matches.values()) and not career:
        return bios
    view = page(final)
    pattern = r"authors?information|authorbiographies|abouttheauthors?|저자정보|저자소개"
    marker = next(
        (
            l
            for l in source.sheet(pdf[final - 1], final, view)
            if re.fullmatch(pattern, key(l.text))
            and (l.y > entries[-1].lines[-1].y or l.col > entries[-1].lines[-1].col)
        ),
        None,
    )
    if not marker or not any(
        u.get("type") == "Section-header" and re.fullmatch(pattern, key(u.get("main_text")))
        for u in view["unified"]
    ):
        return set()
    excluded = set()
    if career and marker.col > entries[-1].lines[-1].col:
        lines = source.sheet(pdf[final - 1], final, view)
        bio = "".join(key(l.text) for l in lines if l.col == marker.col and l.y > marker.y)
        refs = "".join(key(l.text) for l in lines if l.col < marker.col)
        excluded = {i for i in career if key(rows[i]["raw"]) in bio and key(rows[i]["raw"]) not in refs}
    return excluded | {
        i
        for i, match in matches.items()
        if match
        and any(
            u.get("uid") == rows[i].get("uid")
            and u.get("box")
            and u["box"][1] / view["h"] > marker.y
            and match[1] in (u.get("main_text") or "")
            for u in view["unified"]
        )
    }


def _abstract_row(rows, page, pdf):
    """Match the whole final row to a separate, headed abstract.

    A preceding page footer can be attached to the abstract. Drop that
    prefix only when the exact running title repeats on an earlier page.
    """
    row = rows[-1]
    p = row["page"]
    if (
        len(rows) < 5
        or p > len(pdf)
        or rows[-2]["page"] not in (p - 1, p)
        or any(row.get(k) for k in ("num", "manual", "source_review", "printed_structure"))
    ):
        return False
    raw = row["raw"]
    contact = bool(re.match(r"(?i)^(?:\d+[.)]\s*)?corresponding author\b", raw) and "@" in raw)
    if len(raw) < 420 and not contact:
        return False
    q = p if rows[-2]["page"] == p - 1 else p + 1
    if q > len(pdf):
        return False
    view = page(q)
    if not view or not any(
        u.get("type") == "Section-header" and key(u.get("main_text")).startswith("abstract")
        for u in view.get("unified", ())[:12]
    ):
        return False
    lines = source.sheet(pdf[q - 1], q, view)
    if not any(key(l.text) == "abstract" for l in lines[:12]) or any(
        source.ref_heading(l.text) for l in lines
    ):
        return False
    native = "".join(key(l.text) for l in lines)
    token = key(raw)
    if contact:
        return (
            p == q
            and token in native
            and any(
                u.get("uid") == row.get("uid")
                and u.get("type") == "Footnote"
                and token in key(u.get("main_text"))
                for u in view["unified"]
            )
        )
    if p != q:
        prev = source.sheet(pdf[p - 1], p, page(p))
        footer = key(prev[-1].text) if prev else ""
        if (
            p >= 3
            and 12 <= len(footer) <= 55
            and footer[-1].isdigit()
            and token.startswith(footer)
            and len(re.sub(r"\d+$", "", footer)) >= 10
            and re.sub(r"\d+$", "", footer) in key(pdf[p - 3].get_text("text", flags=0))
        ):
            token = token[len(footer) :]
    if len(token) < 330 or token[:28] not in native.split("abstract", 1)[1]:
        return False
    channels = dict(source.Witnesses(view).text)
    if token[-22:] not in native and q < len(pdf) and page(q + 1):
        nxt = page(q + 1)
        following = source.sheet(pdf[q], q + 1, nxt)
        if any(source.ref_heading(l.text) for l in following):
            return False
        native += "".join(key(l.text) for l in following)
        for ch, t in source.Witnesses(nxt).text.items():
            channels[ch] = channels.get(ch, "") + t
    parts = [token[j : j + 16] for j in range(0, len(token) - 15, 8)]

    def mask(s):
        return [piece in s for piece in parts]

    hits = mask(native)
    return (
        token[-22:] in native
        and sum(hits) >= 0.94 * len(parts)
        and not re.search("0{6}", "".join("1" if b else "0" for b in hits))
        and sum(sum(mask(t)) >= 0.75 * len(parts) for t in channels.values()) >= 2
    )


def _postlude(rows, entries, page, pdf):
    """Stop before an independently delimited abstract followed by an appendix.

    Some legal appendices are numbered. A fallback can treat those clauses
    as citations even after the printed bibliography has ended.
    """
    if entries and _abstract_row(rows, page, pdf):
        return len(rows) - 1
    if not entries or not all(e.printed for e in entries):
        return None
    final = entries[-1].lines[-1].p
    first = next((i for i, r in enumerate(rows) if r["page"] > final), len(rows))
    if (
        first >= 4
        and first == len(rows) - 1
        and rows[first]["page"] == final + 1
        and len(rows[first]["raw"]) > 450
        and not rows[first].get("num")
    ):
        # A single, entire trailing abstract can survive as a spurious row.
        # Both the native heading and the exact paragraph must be recoverable.
        view = page(final + 1)
        lines = source.sheet(pdf[final], final + 1, view)
        marker = any(source.STOP.fullmatch(key(l.text)) for l in lines[:3])
        block = next((u for u in view["unified"] if u.get("uid") == rows[first].get("uid")), None)
        if (
            marker
            and block
            and key(block.get("main_text")) == key(rows[first]["raw"])
            and any(
                re.match(
                    r"^(?:abstract\b|국문초록|영문초록)", (u.get("main_text") or "").strip(), re.IGNORECASE
                )
                for u in view["unified"][:5]
            )
            and not any(source.ref_heading(l.text) for l in lines)
        ):
            return first
    if (
        first < 4
        or len(rows) - first < 8
        or any(r["page"] <= final for r in rows[first:])
        or len(entries) < 10
        or sum(len(e.channels) >= 2 for e in entries) < 0.85 * len(entries)
    ):
        return None

    def headed(p, pattern):
        lines = source.sheet(pdf[p - 1], p, page(p))
        return any(re.fullmatch(pattern, key(l.text)) for l in lines[:3]) and any(
            re.fullmatch(pattern, key(u.get("main_text"))) for u in page(p)["unified"][:6]
        )

    if not headed(final + 1, r"(?:abstract|국문초록|영문초록|요약)"):
        return None
    appendix = next(
        (
            p
            for p in range(final + 2, min(final + 5, len(pdf)) + 1)
            if headed(p, r"(?:부록|appendix)[a-z0-9]?")
        ),
        None,
    )
    if not appendix or sum(r["page"] >= appendix and r.get("num") is not None for r in rows[first:]) < 5:
        return None
    if any(
        source.ref_heading(u.get("main_text") or "")
        for p in range(final + 1, len(pdf) + 1)
        for u in page(p)["unified"]
        if u.get("type") == "Section-header"
    ):
        return None
    return first


def _paired_books(rows, edits, entries):
    """A dash repeats the preceding author, not the preceding book title."""
    printed = {
        (a.uid, b.uid, b.token): a
        for a, b in itertools.pairwise(entries)
        if a.printed
        and b.printed
        and min(len(a.channels), len(b.channels)) >= 2
        and a.uid != b.uid
        and a.page == b.page
    }
    fields = {}
    form = r"([A-Z][^.,\n]{16,160})\.\s+([A-Z][A-Za-z&' -]{2,52}),\s*((?:18|19|20)\d\d)\.?"
    for k, (left, right) in enumerate(itertools.pairwise(edits)):
        i, _, kept = left
        _, book, action = right
        if kept != "keep" or action != "insert" or book.kind != "ditto":
            continue
        row = rows[i]
        if any(row.get(x) for x in ("source_review", "manual", "printed_structure", "num")):
            continue
        before = printed.get((row.get("uid"), book.uid, book.token))
        if not before or before.token != key(row["raw"]) or before.page != row["page"]:
            continue
        a = re.fullmatch(r"([A-Z][a-z'-]+),\s*([A-Z][a-z'-]+),\s+" + form, row["raw"])
        b = re.fullmatch(r"(?:_{2,}|[─―—]{2,}|-{3,})[.]\s+" + form, book.raw)
        if not a or not b or a[4] != b[2] or row.get("title") != a[2] or row.get("authors") != [a[1]]:
            continue
        edits[k] = (i, before, "complete")
        name = f"{a[1]}, {a[2]}"
        for j, t, p, y in ((k, a[3], a[4], a[5]), (k + 1, b[1], b[2], b[3])):
            fields[j] = {
                "title": t,
                "publisher": p,
                "source": p,
                "year": y,
                "authors": [name],
                "authors_raw": name if j == k else None,
            }
    return fields


def proposal(rows, page, pdf, parse, *, entries=None):
    if not rows or any(not r.get("page") or not r.get("raw") for r in rows):
        return None
    notes = sum(r.get("style") == "footnote" for r in rows)
    if notes and notes != len(rows):
        return None
    numbers = source.region(rows, page, len(pdf))
    if entries is None:
        entries = source.inventory(rows, page, pdf, numbers=numbers)
    stop = None
    overflow = set()
    contacts = set()
    if notes:
        edits = _dedicated_page(rows, entries, page, pdf)
        if not edits:
            return None
    else:
        stop = _postlude(rows, entries, page, pdf)
        if stop:
            rows = rows[:stop]
        supplemental = list(source.scanned(numbers, page, rows, entries))
        if supplemental:
            entries = sorted(entries + supplemental, key=lambda e: e.rank)
        entries = _join_citation_lines(_source_and_address(list(_read_captured(entries, page, pdf))))
        for entry in entries:
            entry.kind = classify(entry)
        complete = clipped_entries(rows, entries, page)
        complete.update(_interrupted_number(rows, entries))
        complete.update(_matched_address(rows, entries))
        complete.update(_retrieved_fragments(rows, entries))
        planning = [dict(r, raw=complete[i].raw) if i in complete else r for i, r in enumerate(rows)]
        edits = _plan(planning, page, entries)
        if stop and not edits:
            edits = [(j, None, "keep") for j in range(len(rows))]
        if complete:
            current = edits or [(i, None, "keep") for i in range(len(rows))]
            edits = [
                (i, complete[i], "complete") if action == "keep" and i in complete else (i, entry, action)
                for i, entry, action in current
            ]
    if not notes:
        expanded = []
        for i, entry, action in edits or [(j, None, "keep") for j in range(len(rows))]:
            if action == "insert" and entry.kind == "primary_list":
                expanded.extend(
                    (None, replace(entry, raw=v, kind="book", token=key(v)), "insert")
                    for v in explicit_classics(entry)
                )
                continue
            books = inline_list(rows[i], page, entries) if entry is None else []
            if books and {b.token for b in books}.isdisjoint(
                key(row["raw"]) for j, row in enumerate(rows) if i != j
            ):
                expanded.extend((i, b, "split") for b in books)
            else:
                expanded.append((i, entry, action))
        expanded = joined_fragments(rows, expanded, entries)
        expanded, contacts = separate_unions(rows, expanded, entries, page, pdf)
        possible = {i for i, _, action in expanded if action == "keep"}
        expanded = trim_abstract_overflow(rows, expanded, entries, page, pdf)
        overflow = possible - {i for i, _, _ in expanded}
        if overflow or any(action != "keep" for i, entry, action in expanded):
            edits = expanded
    if not edits:
        return None
    edits = _merge_links(rows, _attach_addresses(rows, edits, entries), entries)
    if any(action == "split" for _, _, action in edits):
        placed = [{"raw": e.raw, "page": e.page, "uid": e.uid} if e else rows[i] for i, e, _ in edits]
        for k, entry in _matched_address(placed, entries):
            i, _, action = edits[k]
            if action == "split":
                edits[k] = (i, entry, action)
    edits = remove_overhangs(rows, edits, entries)
    if not notes:
        edits, touched = displaced_starts(rows, edits, entries, page)
        if touched:
            pairs = _find_pairs(entries, [key(r["raw"]) for r in rows])
            edits = _order_gap_pages(edits, rows, entries, pairs, touched)
    headings = set()
    for _, e, act in edits:
        if (
            act == "insert"
            and e.printed
            and len(e.channels) >= 2
            and len(e.lines) > 1
            and key(e.start.text) in {"인터넷사이트", "인터넷자료", "웹사이트"}
            and LINK.match(e.lines[1].text)
            and any(s is not e and s.page == e.page and s.printed and LINK.match(s.raw) for s in entries)
        ):
            headings.update(
                i
                for i, _, action in edits
                if action == "keep"
                and rows[i].get("uid") == e.uid
                and key(rows[i]["raw"]) == key(e.start.text)
                and not rows[i].get("manual")
                and not rows[i].get("source_review")
            )
            e.raw = e.raw[LINK.search(e.raw).start() :]
            e.token = key(e.raw)
            e.lines = e.lines[1:]
            e.kind = "link"
    for i, _, action in edits:
        if (
            action == "keep"
            and not any(rows[i].get(k) for k in ("manual", "source_review", "num"))
            and re.fullmatch(
                r"[(（]\s*검색일[:： ]+\s*(?:19|20)\d\d[./]\d\d?[./]\d\d?[.]?\s*[)）][.]?", rows[i]["raw"]
            )
            and any(
                e
                and e.printed
                and e.uid == rows[i].get("uid")
                and e.page == rows[i]["page"]
                and len(e.channels) >= 2
                and LINK.search(e.raw)
                and e.token.endswith(key(rows[i]["raw"]))
                for _, e, _ in edits
            )
        ):
            headings.add(i)
    # A second OCR block may repeat the end of a website citation plus
    # all of the next item. Neither printed item can be deleted.
    kept = {i for i, _, action in edits if action == "keep"}
    for i in kept:
        r = rows[i]
        t = key(r["raw"])
        if (
            len(t) < 100
            or not LINK.search(r["raw"])
            or sequence_number(r["raw"])
            or (r.get("num") and r.get("style") != "authoryear")
            or r.get("manual")
            or r.get("printed_structure")
            or r.get("source_review")
            or any(e.token == t for e in entries)
        ):
            continue
        for h in sorted(kept):
            if (
                h + 1 not in kept
                or h + 1 >= i
                or rows[h]["page"] != r["page"]
                or rows[h + 1]["page"] != r["page"]
            ):
                continue
            a, b = key(rows[h]["raw"]), key(rows[h + 1]["raw"])
            if (
                len(b) >= 32
                and len(t) - len(b) >= 40
                and t.endswith(b)
                and len(a) + len(b) > len(t) + 12
                and (a + b).endswith(t)
                and any(e.printed and e.page == r["page"] and e.token == b and e.channels for e in entries)
            ):
                headings.add(i)
                break
    if headings:
        edits = [(i, e, a) for i, e, a in edits if i not in headings]
    profiles = (contacts | _author_profiles(rows, entries, page, pdf)) if not notes else set()
    if profiles:
        edits = [(i, e, a) for i, e, a in edits if a != "keep" or i not in profiles]
    if any(a in {"insert", "split", "realign"} for _, _, a in edits) and not any(
        (r.get("num") and r.get("style") != "authoryear") or r.get("manual") for r in rows
    ):
        # An OCR batch may have appended a recovered earlier page at the
        # end. Use verified page numbers and a stable order within a page.
        def physical(edit):
            i, e, _ = edit
            return e.page if e is not None else rows[i]["page"]

        if any(physical(a) > physical(b) for a, b in itertools.pairwise(edits)):
            ids = {p: {u.get("uid") for u in page(p).get("unified", ())} for p in {r["page"] for r in rows}}
            if all(r.get("uid") in ids[r["page"]] for r in rows):
                edits.sort(key=physical)
    books = _paired_books(rows, edits, entries)
    result, evidence, retained = [], [], []
    for i, entry, action in edits:
        if entry is None:
            result.append(rows[i])
            retained.append(i)
        else:
            original = rows[i] if i is not None else None
            recent = None
            if result and action in {"split", "realign", "insert", "extend", "merge"}:
                prior = result[-1]
                if (
                    action in {"split", "realign"}
                    and evidence
                    and evidence[-1]["old"] == i
                    and evidence[-1]["index"] == len(result) - 1
                    or (
                        re.match(r"^(?:_+|[─―—]{2,}|-{3,})\s*[,，.(（]", BULLET.sub("", entry.raw))
                        or action == "merge"
                        and any(re.match(r"^[_—―─-]{2,}\s*[(（]", r["raw"]) for r in rows[i : i + 2])
                    )
                    and any(
                        (
                            prv.token == key(prior["raw"])
                            or action == "extend"
                            and prior.get("uid") == prv.uid
                            and len(prv.token) > 30
                            and _similar(prv.token, key(prior["raw"]))
                        )
                        and nxt.uid == entry.uid
                        and nxt.token == entry.token
                        and prv.tag == nxt.tag
                        for prv, nxt in itertools.pairwise(entries)
                    )
                ):
                    recent = prior
                    if re.match(r"^(?:_+|[─―—]{2,}|-{3,})", entry.raw):
                        for earlier in reversed(result):
                            if not re.match(r"^(?:_+|[─―—]{2,}|-{3,})", earlier["raw"]):
                                break
                            if earlier.get("authors") and key(" ".join(earlier["authors"])):
                                break
                        recent = earlier
            if action == "merge" and recent and re.match(r"^[(（](?:19|20)\d\d", entry.raw):
                original = dict(original, authors=recent.get("authors"))
            if action == "restore_text" and entry.alternatives.get("verified_location"):
                row = dict(original, page=entry.page, uid=entry.uid, box=entry.box)
            elif action == "complete" and (
                entry.alternatives.get("profile_intrusion") or entry.alternatives.get("retrieval_fragment")
            ):
                row = convert(entry, parse, original.get("style", "bracketed"))
            elif action == "complete":
                row = complete_fields(entry, parse, original)
            else:
                row = convert(entry, parse, "authoryear", original, recent)
            evidence.append(
                {
                    "action": action,
                    "index": len(result),
                    "old": i,
                    "kind": entry.kind,
                    "page": entry.page,
                    "uid": entry.uid,
                    "printed": entry.printed,
                    "channels": entry.channels,
                    "standalone": entry.standalone,
                    "lines": [vars(l) for l in entry.lines],
                }
            )
            if (
                action == "restore_text"
                and entry.token == key(original["raw"])
                and "<" not in str(original.get("authors") or "")
                and original.get("authors")
            ):
                row["authors"] = original["authors"]
                row["authors_raw"] = original.get("authors_raw")
            if entry.fragments:
                evidence[-1]["merged"] = entry.fragments
            if entry.alternatives:
                evidence[-1]["readings"] = entry.alternatives
            if action == "merge":
                evidence[-1]["merged"] = [i, i + 1]
            result.append(row)
            retained.append(None)
    proof = {"events": evidence, "retained": retained}
    if overflow:
        proof["abstract_duplicates"] = sorted(overflow)
    if profiles:
        proof["outside_profiles"] = sorted(profiles)
    if stop:
        proof["outside_section"] = stop
    supported_fields(rows, result, proof)
    for j, fields in books.items():
        result[j].update(fields)
        if (
            fields["authors_raw"] is None
            and j + 1 < len(result)
            and retained[j + 1] is None
            and re.match(r"^[-_―—]{3,}[.]\s*“[^”]{9,160}”\s*in\s", result[j + 1]["raw"])
        ):
            result[j + 1].update(authors=list(fields["authors"]), authors_raw=None)
    for event in evidence:
        journal_parts(result[event["index"]])
        if event["action"] in {"insert", "extend"} or event.get("readings", {}).get("retrieval_fragment"):
            _source_details(result[event["index"]])
    return result, proof


def _remap_offsets(audit, retained):
    """Keep prior evidence as history. Retain only still-contiguous joins."""
    index = {old: i for i, old in enumerate(retained) if old is not None}
    previous = {}
    print_events = audit.get("reference_print")
    if print_events:
        previous["reference_print"] = print_events
        kept = [
            dict(event, index=index[event["index"]])
            for event in print_events.get("events", ())
            if event.get("index") in index
        ]
        audit["reference_print"] = dict(print_events, events=kept, output_count=len(retained))
    members = audit.get("reference_members")
    if members:
        previous["reference_members"] = members
        groups = []
        for group in members.get("groups", ()):
            first = group.get("begin", 0)
            count = group.get("count", 0)
            if (
                first in index
                and count
                and all(index.get(first + j) == index[first] + j for j in range(count))
            ):
                groups.append(dict(group, begin=index[first]))
        audit["reference_members"] = dict(members, groups=groups, intervals=[])
    return previous


def apply(meta, audit, result):
    """Apply a checked plan and move reference-indexed evidence together."""
    rows, proof = result
    original = meta["references"]
    retained = proof["retained"]
    prior = audit.get("references") or []
    assertions = []
    for row, old in zip(rows, retained, strict=True):
        if (
            old is not None
            and old < len(prior)
            and prior[old].get("uid") == row.get("uid")
            and prior[old].get("page") == row.get("page")
        ):
            assertions.append(prior[old])
        else:
            assertions.append(
                {
                    "num": row.get("num"),
                    "uid": row.get("uid"),
                    "page": row.get("page"),
                    "basis": "reference_coverage" if old is None else "reference_alignment",
                    "ch_agree": None,
                    "review_comment": None,
                }
            )
    previous = _remap_offsets(audit, retained)
    if audit.get("reference_coverage"):
        previous["reference_coverage"] = audit["reference_coverage"]
    originals = set(retained)
    replaced = {i for e in proof["events"] for i in e.get("merged", [e["old"]])}
    removed = []
    for i, row in enumerate(original):
        if i not in originals:
            reason = (
                "outside_section"
                if i >= proof.get("outside_section", len(original))
                or i in proof.get("outside_profiles", [])
                else (
                    "footnote_fallback"
                    if row.get("style") == "footnote"
                    else (
                        "reconstructed"
                        if i in replaced
                        else (
                            "duplicate_number"
                            if sequence_number(row["raw"])
                            else "duplicate_fragment"
                            if (
                                i
                                and original[i - 1]["page"] + 1 == row["page"]
                                and key(original[i - 1]["raw"]).endswith(key(row["raw"]))
                            )
                            or any(
                                r.get("uid") == row.get("uid")
                                and (
                                    key(r["raw"])[:18] == key(row["raw"])[:18]
                                    or len(key(row["raw"])) >= 55
                                    and key(r["raw"])[-35:] == key(row["raw"])[-35:]
                                )
                                for r in rows
                            )
                            or any(
                                len(key(row["raw"])) >= 100
                                and LINK.search(row["raw"])
                                and key(first["raw"] + second["raw"]).endswith(key(row["raw"]))
                                for first, second in itertools.pairwise(rows)
                            )
                            or any(
                                len(key(row["raw"])) >= 6
                                and key(r["raw"]).endswith(key(row["raw"]))
                                and len(key(r["raw"])) > len(key(row["raw"]))
                                for r in rows
                            )
                            else "running_title"
                        )
                    )
                )
            )
            if i in proof.get("abstract_duplicates", ()):
                reason = "duplicate_fragment"
            removed.append(
                {
                    "index": i,
                    "reason": reason,
                    "original": row,
                    "audit": prior[i] if i < len(prior) else None,
                }
            )
    audit["reference_coverage"] = dict(
        proof, input_count=len(original), output_count=len(rows), removed=removed, previous=previous
    )
    audit["references"] = assertions
    region = audit.get("layout_reference_region")
    if isinstance(region, dict):
        pages = set(region.get("region_pages") or [])
        pages.update(l["p"] for e in proof["events"] for l in e["lines"])
        audit["layout_reference_region"] = dict(region, region_pages=sorted(pages), entry_count=len(rows))
    meta["references"] = rows


def reconcile(meta, audit, page, pdf, parse):
    """Run before citation linking, on primary-source evidence only."""
    result = proposal(meta.get("references") or [], page, pdf, parse)
    if result:
        apply(meta, audit, result)
