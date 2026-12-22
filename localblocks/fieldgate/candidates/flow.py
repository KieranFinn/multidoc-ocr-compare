"""Competing reference order from physical pages, blocks and OCR line agreement.

A supplemental reading may have been appended to the last slot by the
producer. Page order and within-page order are separate, reversible decisions.
Only sort indexes. No copying of whole bibliographies, permutations or fuzzy
text search. The extra OCR vote is restricted to disputed multi-entry blocks.
"""

import re
from collections import Counter, defaultdict

from .core import Group, norm, plain


def line_vote(ix, b, ids, entries):
    """Unambiguous starts within a single unified block, in each reader's order."""
    keys = [norm(plain(entries[i]["raw"])) for i in ids]
    if not all(len(k) >= 7 for k in keys):
        return
    n = 15
    while n < 61 and len({k[:n] for k in keys}) < len(keys):
        n *= 2
    mapping = {key[:n]: i for key, i in zip(keys, ids)}
    if len(mapping) != len(ids):
        return
    votes = Counter()
    witnesses = {}
    for s in ix.peers(b):
        order = []
        for line in s.text.splitlines():
            i = mapping.get(norm(plain(line))[:n])
            if i is not None:
                order.append(i)
        if len(order) == len(ids) and len(set(order)) == len(ids):
            vote = tuple(order)
            votes[vote] += 1
            witnesses.setdefault(vote, []).append(s.span())
    if votes:
        out, count = votes.most_common(1)[0]
        if count >= 2:
            return list(out), witnesses[out]


def physical_block(ix, b, first):
    # A large unified rectangle can also cover a heading on the next page.
    # Use the member beginning at the actual item when its location is confirmed.
    if b.box[2] - b.x > 0.61 and b.box[3] - b.y > 0.17:
        key = norm(plain(first))[:11]
        found = [s for s in ix.members(b.uid) if len(key) == 11 and norm(plain(s.text[:80])).startswith(key)]
        if len(found) >= 2 and abs(found[0].x - found[1].x) < 0.04 and abs(found[0].y - found[1].y) < 0.04:
            return found[0]
    return b


def page_layout(ix, p, ids, entries, positions, anchors):
    complete = all(i in positions for i in ids) and len({positions[i] for i in ids}) == len(ids)
    byline = sorted(ids, key=positions.get) if complete else None
    if complete and (byline == ids or ix.rows.get(p)):
        return byline, [anchors[i] for i in byline[:4]], "column_order"
    blocks = defaultdict(list)
    for i in ids:
        b = ix.by_uid.get(entries[i]["uid"])
        if b is None or b.page != p:
            return
        blocks[b.uid].append(i)
    coords = []
    parts = []
    used_vote = False
    for uid, subset in blocks.items():
        b = ix.by_uid[uid]
        ordered = subset
        if len(subset) > 1:
            trusted = line_vote(ix, b, subset, entries)
            if trusted:
                ordered, spans = trusted
                if ordered != subset:
                    used_vote = True
                    parts.extend(spans[:2])
            elif complete and all(anchors[i].src.part >= 0 for i in subset):
                # Do not mix the proxy rectangle of the whole block with
                # rectangles of individual members of that same block.
                ordered = sorted(subset, key=positions.get)
            elif subset != list(range(subset[0], subset[-1] + 1)):
                return
        physical = physical_block(ix, b, entries[ordered[0]]["raw"])
        coords.append((int(physical.x >= 0.48), physical.y, physical, ordered))
    coords.sort(key=lambda t: t[:2])
    for a, b in zip(coords, coords[1:]):
        if a[0] == b[0] and b[1] - a[1] < 0.004:
            return
    result = [i for _, _, _, xs in coords for i in xs]
    if result != ids:
        parts.extend(s.span() for _, _, s, _ in coords[:3])
    return result, parts[:5], "ocr_line_order" if used_vote else "block_order"


def arrangement(z, entries, positions, anchors):
    pages = defaultdict(list)
    for i, e in enumerate(entries):
        pages[e["page"]].append(i)
    original = list(range(len(entries)))
    if not pages or not all(p in z.ix.by_page for p in pages):
        return original
    by_page = [i for p in sorted(pages) for i in pages[p]]
    if by_page != original:
        # A restored record may point into a body footnote outside the marked
        # bibliography. It must never become the first citation through sorting.
        declared = (z.audit.get("layout_reference_region") or {}).get("region_pages") or []
        if declared and any(p not in declared for p in pages):
            return original
        drops = [i for i in original[1:] if entries[i]["page"] < entries[i - 1]["page"]]
        witnesses = []
        for i in drops[:2]:
            for j in (i - 1, i):
                if j in anchors:
                    witnesses.append(anchors[j])
                elif (b := z.ix.by_uid.get(entries[j]["uid"])) and b.page == entries[j]["page"]:
                    witnesses.append(b.span())
        if len(witnesses) < 2:
            return original
        g = Group("REFERENCE", "order", 0)
        g.meta.update(indices=by_page, page=min(pages), scope="pages")
        features = dict(
            reversals=len(drops), pages=len(pages), moves=sum(i != j for i, j in enumerate(by_page))
        )
        g.offer("original", "keep", 10000, witnesses, features=features)
        g.offer("page_major", "page_order", 90, witnesses, features=features)
        z.result.local.append(g)
    result = []
    for p in sorted(pages):
        ids = pages[p]
        choice = None
        if len(ids) >= 3:
            choice = page_layout(z.ix, p, ids, entries, positions, anchors)
        if not choice or choice[0] == ids:
            result.extend(ids)
            continue
        bypos, parts, how = choice
        g = Group("REFERENCE", "order", p)
        g.meta.update(indices=bypos, page=p, scope="page")
        features = dict(
            moves=sum(a != b for a, b in zip(ids, bypos)),
            columns=len({positions[i][1] for i in ids if i in positions}),
            voted=int(how == "ocr_line_order"),
        )
        g.offer("original", "keep", 10000, parts, features=features)
        g.offer("column_major", how, 80, parts, features=features)
        z.result.local.append(g)
        result.extend(bypos)
    return result


# Explicit evidence only. Each repair is anchored at a line boundary or a
# delimiter in the source. None of these operations changes the source list.
_URL = re.compile(r"https?://[^\s<>]{8,280}", re.I)
_BOOK = re.compile(r"(?:『|〈|《|[\x02-])([一-鿿가-힣]{2,18})(?:』|〉|》|\x03)")
_NEW = re.compile(
    r"^(?:_{2,}\.?|(?:[dD][aei]|van|von)\s+[A-Z][^,]{1,33},|[A-Z][A-Za-zÀ-ÿ'-]{2,22},\s*[A-Z]|[가-힣一-鿿]{2,9}(?:[\.,·ㆍ]| 등))"
)
_ACT = re.compile(r"(?:법률|시행령|시행규칙).{0,12}제\s*\d{3,6}\s*호")
_YEAR = re.compile(r"(?:1[89]|20)\d\d")


def split_point(text, lane):
    """First confirmed break inside a merged OCR entry, as a raw offset."""
    if lane is None or len(text) > 3600 or "\n" not in text:
        return
    for m in re.finditer(r"\n[ \t]*", text):
        offset = m.end()
        if (
            offset < 17
            or offset + 15 > len(text)
            or text[:offset].rstrip()[-1:] not in (".", "。", ")", "/", "”", "』")
        ):
            continue
        part = plain(text[offset : offset + 180].split("\n", 1)[0])
        if not (_ACT.search(part) or (_NEW.match(part) and _YEAR.search(part[:110]))):
            continue
        k = norm(part)
        if len(k) < 13:
            continue
        sources = {s.src.channel: s for h, s in lane.lookup.get(k[:7], ()) if h.startswith(k[:13])}
        if len(sources) >= 2:
            return offset, list(sources.values())


def enumerated(z, group, idx, p, source):
    """Ancient works printed as a single run of separately quoted titles."""
    if not source or group.features.get("year"):
        return
    first = source[0]
    value = first.text()
    if len(value) > 350 or value.count(",") + value.count("、") < 2:
        return
    titles = list(_BOOK.finditer(value))
    if len(titles) < 3 or norm(_BOOK.sub("", value)) or norm(plain(value)) != norm(plain(group.value())):
        return
    for j, m in enumerate(titles[1:], 1):
        spans = [first.src.span(first.lo + m.start(), first.lo + m.end())]
        g = Group("REFERENCE", "boundary", f"book:{idx}:{j}")
        g.meta.update(owner=idx, page=p, element=j)
        facts = {"listed_works": len(titles), "quoted": 1, "old_start": 0}
        g.offer("continue", "keep", 10000, spans, features=facts)
        g.offer("start", "quoted_series", 80, spans, features=facts)
        z.result.local.append(g)


def after_masthead(z, active, entries):
    labels = [
        v for v in (z.base["JOURNAL_EN"], z.base["TITLE"], z.base["TITLE_EN"]) if v and 10 <= len(v) <= 130
    ]
    if not labels:
        return
    old = None
    for p in sorted(active):
        for b in z.ix.by_page.get(p, ())[:3]:
            if b.role != "Text" or b.y > 0.18 or not any(t in b.text[:150] for t in labels):
                continue
            spans = defaultdict(dict)
            for s in z.ix.peers(b):
                ends = [i + len(t) for t in labels if 0 <= (i := s.text.find(t, 0, 150)) <= 30]
                if not ends:
                    continue
                n = max(ends)
                line = s.text[n:].split("\n", 1)[0]
                lit = line.lstrip(" \t·|•")
                if not _YEAR.search(lit[:60]) or not re.match(r"^[가-힣A-Za-z一-鿿]{2,24}[\s.,·ㆍ]", lit):
                    continue
                if re.match(r"(?i)^(?:vol(?:ume)?[. ]|no[. ]|issue |pp?\.|this (?:paper|study)\b)", lit):
                    continue
                key = norm(lit)[:14]
                if len(key) < 9:
                    continue
                spans[key][s.channel] = s.span(n + len(line) - len(lit), n + len(line))
            for key, rs in spans.items():
                if len(rs) < 2:
                    continue
                if old is None:
                    old = {(e["page"], norm(plain(e["raw"]))[:14]) for e in entries}
                    old.update(
                        (q.meta["page"], norm(plain(c.spans[0].text()))[:14])
                        for q in z.result.local
                        if q.kind == "boundary"
                        for c in q.choices
                        if c.value() == "start" and c.spans
                    )
                if (p, key) in old:
                    continue
                g = Group("REFERENCE", "boundary", "header:" + b.uid)
                g.meta.update(page=p, owner=None)
                facts = {"after_masthead": 1, "support": len(rs), "year": 1, "old_start": 0}
                g.offer("outside", "row_context", 95, list(rs.values()), features=facts)
                g.offer("start", "after_masthead", 85, list(rs.values()), features=facts)
                z.result.local.append(g)
                old.add((p, key))
                break


def first_link(ix, p, raw):
    """Only a stand-alone URL supported by two readings on the next page."""
    if (
        "http" in raw.lower()
        or not _YEAR.search(raw)
        or len(raw) < 25
        or not raw.rstrip(" ,").endswith((".", ")", "。", "」", "』"))
    ):
        return
    block = next((b for b in ix.by_page.get(p, ())[:4] if b.role == "Text"), None)
    if not block or not block.text.lstrip().startswith(("http://", "https://")):
        return
    urls = defaultdict(list)
    for s in ix.peers(block):
        v = s.text.split("\n", 1)[0].strip()
        if _URL.fullmatch(v):
            urls[v].append(s.span(s.text.index(v), s.text.index(v) + len(v)))
    for url, spans in urls.items():
        if len(spans) >= 2:
            return plain(raw) + " " + url, spans


def repeated_heads(entries):
    """Flag one suspect position per same-page pair, never delete it.

    A reused short author/year alone provides no evidence. Require a long
    prefix or agreement at both ends, then offer the shorter occurrence for
    review. Exact repeats already have their own rule.
    """
    seen = {}
    alternatives = {}
    for i, r in enumerate(entries):
        key = norm(plain(r["raw"]))
        if len(key) < 24:
            continue
        tag = r["page"], key[:24]
        prior = seen.get(tag)
        if prior:
            j, old = prior
            if old != key and (
                old.startswith(key)
                or key.startswith(old)
                or (old[-12:] == key[-12:] and abs(len(old) - len(key)) <= 12)
                or (len(key) > 55 and key[:54] == old[:54] and r["uid"] == entries[j]["uid"])
            ):
                a, b = (j, i) if len(old) < len(key) else (i, j)
                alternatives[a] = (b, abs(len(old) - len(key)), int(old[-12:] == key[-12:]))
        if not prior or len(key) >= len(prior[1]):
            seen[tag] = (i, key)
    return alternatives
