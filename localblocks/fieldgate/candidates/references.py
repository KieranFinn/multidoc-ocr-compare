"""Local bibliography decisions. Full lists are never candidate features.

The original sequence is untouched. A row is considered only inside a marked
bibliography or the immediate envelope of 86's anchored entries. A line with
multiple possible starts is not assumed correct. Raw page order is not column
order. A row-only decision is never silently applied to the output.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from .core import Group, confidence, flat, norm, page_of, plain
from .endmatter import (
    appended_section,
    kind_for,
    profile_tail,
    source_bands,
    without_running_title,
)
from .flow import (
    after_masthead,
    arrangement,
    enumerated,
    first_link,
    repeated_heads,
    split_point,
)
from .index import HEAD, suspect_region

HEADING = re.compile(
    r"^(?:참고문헌|인용문헌|참고자료|참고서적|references?|bibliography|참고문헌references|참고문헌및자료|인용자료|참고논저)$"
)
SUB = re.compile(
    r"^(?:[ⅠⅡⅢ\d가-하][.)]\s*)?(?:원전|자료|저서|단행본|기본\s*자료|단행본 및 논문|기타\s*자료|국내문헌|해외문헌|논문|저서 및 논문|잡지|신문|[국내외한영문어 ]{1,7}(?:저서|논문|자료|문헌|도서)|웹사이트|인터넷 자료|기타)$"
)
YEAR = re.compile(r"(?<!\d)(?:1[789]|20)\d{2}(?!\d)")
NUMBER = re.compile(r"^\s*(?:\[\s*\d{1,4}\s*\]|\d{1,3}[.)]\s+)")
DATES = re.compile(
    r"(?:논문\s*)?(?:게재\s*(?:확정|결정|승인|일)|접수\s*(?:완료|일|[:：])|투고\s*(?:완료|일|[:：])|심사\s*(?:위원|완료|일)|수정\s*(?:일|완료))|(?:received|revised|accepted|submitted)\b.{0,28}\d|(?:19|20)\d\d\s*년.{0,32}(?:심사|투고|게재|접수)",
    re.I,
)
ENDMATTER = re.compile(
    r"^\W*(?:저자\s*소개|저자\s*약력|필자\s*소개|부록(?:[\s>.:：\d]|$)|author\s*(?:biograph|profile)|(?:국문|영문|한글)?(?:초록|요약)\b|abstract\b|keywords?\s*[:：]|e-?mail\s*[:：]|소\s*속\s*[:：])",
    re.I,
)
PUBLISH = re.compile(
    r"(?i)(?:www\.kci\.go\.kr|^\s*(?:copyright|ⓒ|[ep]?issn\b)|^https?://dx\.doi\.org/.{0,65}\s+Vol\.)"
)
CITE = re.compile(
    r"^\s*(?:[가-힣一-鿿]{2,9}(?:\s*[·ㆍ,․･⋅\.(「『]| 등| 외| 편)|[A-Z][A-Za-zÀ-ÿ’\'-]{1,24},\s*(?:[A-Z]|[a-z]{2,})|_{2,}|[―—]{2,})"
)
CONT = re.compile(
    r"^\s*(?:\([가-힣]{1,7}\)(?:의|에서|을|를|에|가|는)|[a-z]\w{1,15}\s|(?:pp?[.]\s*|vol[.]?\s*|no[.]\s*)\d|[):,;]|\d+[-–~]\d+[.]?$|https?://(?:dx\.)?doi\.org/)"
)


def action(group, kind, why, score, spans, **f):
    group.offer(kind, why, score, spans, features=f)


# DATES cannot match unless one of these literals occurs. The Unicode
# long s is also a legal match for re.IGNORECASE in "submitted".
_DATE_TOKEN = re.compile(r"게재|접수|투고|심사|수정|[Rr][Ee][CcVv]|[Aa][Cc][Cc]|[Ssſ][Uu][Bb]")


def has_dates(text):
    return _DATE_TOKEN.search(text) and DATES.search(text)


def signals(text):
    return dict(
        year=int(bool(YEAR.search(text))),
        number=int(bool(NUMBER.match(text))),
        credit=int(bool(CITE.match(text))),
        date_notice=int(bool(has_dates(text[:190]))),
        endmatter=int(bool(ENDMATTER.match(text))),
        left_cont=int(bool(CONT.match(text))),
        chars=len(text),
        terminal=int(text.endswith((".", "。", "」", "』"))),
    )


def noise(text, flags, tail, dup, abstract, role):
    if dup:
        return "duplicate"
    if flags["date_notice"] and (tail or role == "Footnote") and not flags["number"]:
        return "editorial_dates"
    if flags["endmatter"] and (tail or not flags["year"]):
        return "end_section"
    if PUBLISH.search(text[:100]) and (tail or role in ("Page-header", "Page-footer")):
        return "running_text"
    if tail and len(text) > 64 and norm(text[:64])[:35] in abstract:
        return "overlap_abstract"
    if role == "Footnote" and not flags["number"] and not flags["year"] and re.match(r"^\d{1,3}[.)]", text):
        return "footnote"
    return ""


def segments(s):
    text = s.text
    if "\r" not in text and "\n" not in text:
        a = text.strip()
        if a and len(a) <= 1200:
            lo = len(text) - len(text.lstrip())
            yield s.span(lo, lo + len(a))
        return
    lo = 0
    for m in re.finditer(r"[^\r\n]+", text):
        a = m[0].strip()
        if a and len(a) <= 1200:
            lo = m.start() + len(m[0]) - len(m[0].lstrip())
            yield s.span(lo, lo + len(a))


class Lane:
    """One scan of each member/line. Prefix buckets are bounded for repeated authors."""

    def __init__(self, ix, b):
        self.lookup = defaultdict(list)
        self.channel = defaultdict(list)
        self.seen = set()
        self.b = b
        for s in ix.members(b.uid):
            if len(s.text) <= 950 and "\n" not in s.text:
                self.add(s.span())
        for s in ix.peers(b):
            for span in segments(s):
                self.add(span)

    def add(self, span):
        v = span.text()
        k = norm(plain(v))
        if not k:
            return
        ch = span.src.channel
        if (ch, k) in self.seen:
            return
        self.seen.add((ch, k))
        self.channel[ch].append((k, span))
        for idx in {k[:7], k[-9:]}:
            li = self.lookup[idx]
            if len(li) < 15:
                li.append((k, span))

    def close(self, k):
        best = {}
        if not k:
            return []
        prefix = k[:7]
        tail = k[-9:]
        size = len(k)
        tol = max(3, min(32, size * 0.24))
        for bucket in (prefix, tail):
            for u, s in self.lookup.get(bucket, ()):
                ch = s.src.channel
                if abs(len(u) - size) > tol:
                    continue
                if ch in best and best[ch][2]:
                    continue
                same = int(k == u)
                if not same:
                    if len(k) < 10 or len(u) < 9:
                        continue
                    if not (
                        (k[:7] == u[:7] and k[-5:] == u[-5:])
                        or k[:14] == u[:14]
                        and len(k) >= 20
                        or k[-14:] == u[-14:]
                        and len(k) >= 20
                    ):
                        continue
                    if len(k) > 41 and k[len(k) // 2 - 4 : len(k) // 2 + 5] not in u and k[-10:] != u[-10:]:
                        continue
                score = 100 * same + int(k[-9:] == u[-9:]) - abs(len(u) - len(k)) * 0.1
                if ch not in best or score > best[ch][0]:
                    best[ch] = (score, s, same)
        return [(s, same) for _, s, same in best.values()]

    def moved_year(self, v, k):
        """A flattened native line may move punctuation and a parenthesized
        year past the title. Search only the same block and explicit year."""
        if len(k) < 13 or not re.match("[가-힣一-鿿]", k):
            return []
        year = re.search(r"[(（]((?:19|20)\d\d)[)）]", v)
        if not year or year.start() < 11 or year[1] in k[:12]:
            return []
        if not hasattr(self, "years"):
            self.years = defaultdict(list)
            for ch, rows in self.channel.items():
                for u, s in rows:
                    hit = re.search(r"[(（]((?:19|20)\d\d)[)）]", s.text()[:42])
                    if not hit or hit.start() > 26 or len(u) < 13:
                        continue
                    bucket = self.years[u[:3], hit[1]]
                    if len(bucket) < 12:
                        bucket.append((u, s))
        out = {}
        for u, s in self.years.get((k[:3], year[1]), ()):
            if abs(len(u) - len(k)) > max(4, len(k) * 0.18):
                continue
            if u[: u.index(year[1])] != k[: u.index(year[1])]:
                continue
            # The year is at the head in this channel. Require the same
            # lexical order on both sides of the relocated numbers.
            left = re.sub(r"\d+", "", k)
            right = re.sub(r"\d+", "", u)
            if len(left) < 9 or (left != right and (left[:15] != right[:15] or left[-6:] != right[-6:])):
                continue
            out.setdefault(s.src.channel, s)
        return list(out.values())

    def lines(self):
        # Avoid choosing a single merged paragraph over segmented OCR rows.
        if not self.channel:
            return
        ch = max(
            self.channel,
            key=lambda c: (
                sum(
                    len({r.src.channel for v, r in self.lookup.get(k[:7], ()) if v == k}) >= 2
                    for k, _ in self.channel[c]
                ),
                c == "dots",
                len(self.channel[c]),
            ),
        )
        rows = self.channel[ch]
        if len(rows) == 1 and len(self.channel) > 1:
            # Repeated short heads are stronger than a channel preference.
            peers = [opts[0] for opts in self.channel.values() if len(opts) == 1]
            best = max(
                peers, key=lambda kv: (sum(x[0][:14] == kv[0][:14] for x in peers), kv[1].src.channel == ch)
            )
            if sum(x[0][:14] == best[0][:14] for x in peers) >= 2:
                rows = [best]
        members = {v[:14] for v, part in rows if part.src.part >= 0 and len(v) >= 14}
        for k, s in rows:
            if s.src.part < 0 and k[:14] in members:
                continue
            matched = {r.src.channel for v, r in self.lookup.get(k[:7], ()) if v[:14] == k[:14]}
            yield s, len(matched)


def audited_pairs(audit):
    # Reader 86 already computed some nontrivial joins and column proofs.
    cols = {}
    joins = set()
    for event in (audit.get("reference_print") or {}).get("events") or ():
        proof = event.get("proof") or {}
        if isinstance(proof, dict) and proof.get("column") in (0, 1, 2):
            cols[event.get("index")] = proof["column"]
    for item in (audit.get("reference_members") or {}).get("groups") or ():
        for j in item.get("joins") or ():
            if j.get("adjacent") and isinstance(j.get("at"), int):
                joins.add(item.get("begin", 0) + j["at"])
    return cols, joins


def region(z, active, uids, lanes, bands):
    ix = z.ix
    eligible = set()
    body = defaultdict(list)
    cuts = {}
    for p in sorted(active):
        blocks = ix.by_page.get(p, ())
        if not blocks:
            continue
        anchors = [b for b in blocks if b.uid in uids]
        titles = [b for b in blocks if len(b.text) < 46 and HEADING.fullmatch(b.key)]
        carried = not titles and not anchors and p - 1 in body and bool(body[p - 1])
        if carried:
            # Accept a continuation page only when the preceding region
            # reaches its bottom and at least two early citations agree.
            high = max((b.box[3] for b in body[p - 1]), default=0)
            early = [
                b
                for b in blocks
                if b.y < 0.50
                and b.role == "Text"
                and len(b.text) >= 18
                and YEAR.search(b.text[:130])
                and not has_dates(b.text[:160])
                and not ENDMATTER.match(b.text)
            ]
            if (
                high < 0.66
                or len(early) < 2
                or not any(CITE.match(b.text) or NUMBER.match(b.text) for b in early)
            ):
                continue
            anchors = early
        if not titles and not anchors:
            continue
        split = any(b.x >= 0.48 and b.box[2] > 0.69 for b in anchors) and any(
            b.box[2] < 0.54 and b.x < 0.38 for b in anchors
        )
        for col in (0, 1):
            here = [b for b in anchors if (b.x >= 0.48) == bool(col)]
            label = [b for b in titles if (b.x >= 0.48) == bool(col)]
            if not here and not label:
                continue
            top = min(
                (b.y for b in label), default=max(0.04, min((b.y for b in here), default=0.1) - 0.047)
            )
            if carried:
                top = 0.05
            starts = [
                b.y
                for b in blocks
                if (b.x >= 0.48) == bool(col)
                and b.y > top
                and len(b.text) < 350
                and (ENDMATTER.match(b.text) or HEAD.match(b.text) or (carried and has_dates(b.text[:160])))
            ]
            cuts[p, col] = (top, min(starts, default=0.965))
        for b in blocks:
            col = int(b.x >= 0.48)
            lo, hi = cuts.get((p, col), (0.04, 0.965))
            is_base = b.uid in uids
            if not is_base and (p, col) not in cuts:
                continue
            if not is_base and (
                not lo < b.y <= hi
                or b.role in ("Page-header", "Page-number", "Page-footer", "Footnote", "Table", "Figure")
            ):
                continue
            continuation = carried and b.y < 0.19 and b.role == "Text"
            if not is_base and (
                len(b.text) < 12
                or SUB.fullmatch(b.text.strip(" #[]"))
                or not (YEAR.search(b.text) or NUMBER.match(b.text) or continuation)
            ):
                continue
            eligible.add(b.uid)
            lanes[b.uid] = Lane(ix, b)
            flags = signals(b.text[:180])
            end = bool(flags["date_notice"] or flags["endmatter"] or b.y >= hi)
            gr = Group("REFERENCE", "region", b.uid)
            gr.meta.update(page=p, column=col, two_columns=bool(split), from_rule=is_base)
            if b.uid in bands:
                gr.meta["section_signal"] = bands[b.uid]
                flags["section_signal"] = bands[b.uid]
            act = "inside" if is_base else "outside"
            action(
                gr,
                act,
                "keep",
                10000,
                [b.span()],
                **flags,
                has_heading=int(bool(titles)),
                column=col,
                stop=int(end),
            )
            if end or b.uid in bands or b.role in ("Page-header", "Page-footer", "Footnote"):
                if is_base:
                    action(gr, "outside", "region_stop", 90, [b.span()], **flags, stop=1)
            elif not is_base:
                action(gr, "inside", "between_anchors", 80, [b.span()], **flags)
            z.result.local.append(gr)
            if not end:
                body[p].append(b)
    return eligible, body, cuts


def rows_for_page(z, p, blocks, lanes, cuts):
    """Yield physical lines on eligible columns; OCR-only pages use anchored members."""
    ix = z.ix
    lines = ix.rows.get(p, ())
    if not blocks:
        return
    if lines:
        left = any(b.x < 0.42 and b.box[2] < 0.565 for b in blocks)
        right = any(b.x > 0.46 for b in blocks)
        for r in lines:
            col = int(r.x > 0.46 and right)
            if left and not right and r.x > 0.48:
                continue
            if not left and right and r.x < 0.425 and all(b.x > 0.46 for b in blocks):
                continue
            lo, hi = cuts.get((p, col), (0.075, 0.92))
            if not max(0.05, lo - 0.008) <= r.y < min(0.955, hi):
                continue
            if r.y < 0.12 and r.size < 7.3:
                continue
            if len(r.text) > 700 or not r.text:
                continue
            if len(r.text) < 44 and (HEADING.fullmatch(r.key) or SUB.fullmatch(r.text.strip("[]# ·"))):
                continue
            if PUBLISH.match(r.text) or len(r.text) < 5 and r.text.isdigit():
                continue
            yield (col, r.span(), r.votes)
    else:
        for b in blocks:
            for s, support in lanes[b.uid].lines():
                yield (int(b.x > 0.46), s, support)


def line_groups(z, body, cuts, lanes, entries):
    old = defaultdict(list)
    for i, q in enumerate(entries):
        key = norm(plain(q["raw"]))
        if len(key) >= 7:
            old[q["page"], key[:10]].append((key, i))
    prev = None
    seq = 0
    stats = Counter()
    positions = {}
    anchors = {}
    for p in sorted(body):
        rows = list(rows_for_page(z, p, body[p], lanes, cuts))
        rows.sort(key=lambda r: (r[0], r[1].src.y, r[1].src.x))
        left = {}
        for col, s, proof in rows:
            if len(s.text()) >= 10:
                left[col] = min(left.get(col, 1), s.src.x)
        for col, s, proof in rows:
            text = s.text().strip()
            k = norm(plain(text))
            if len(k) < 3 or text.startswith("www.kci"):
                continue
            st = signals(text)
            at_left = s.src.x - left.get(col, s.src.x) < 0.016
            hits = old.get((p, k[:10]), ())
            matches = [i for key, i in hits[:8] if key.startswith(k[:18]) or k.startswith(key[:18])]
            is_head = bool(matches)
            if is_head and len(matches) == 1:
                i = matches[0]
                positions.setdefault(i, (p, col, seq))
                anchors.setdefault(i, s)
            turn = prev is not None and (p, col) != prev[:2]
            complete = prev[2] if prev else True
            seq += 1
            facts = dict(
                **st,
                column=col,
                at_left=int(at_left),
                support=proof,
                cross_page=int(bool(prev and prev[0] != p)),
                cross_column=int(bool(prev and prev[1] != col and prev[0] == p)),
                prev_closed=int(complete),
                indent=s.src.x - left.get(col, s.src.x),
                old_start=int(is_head),
            )
            bad = bool(st["endmatter"] or st["date_notice"] or PUBLISH.match(text))
            credible = st["number"] or (
                at_left
                and proof >= 1
                and (st["credit"] or st["year"] and len(k) >= 12 and not st["left_cont"])
            )
            if (
                not credible
                and not bad
                and at_left
                and proof >= 2
                and len(k) > 14
                and complete
                and not st["left_cont"]
            ):
                credible = (text.count(",") >= 1 or re.search("[「『“]", text)) and not text[0].isdigit()
            start = bool(credible and not bad)
            continuation = bool(
                prev
                and (
                    turn
                    and not complete
                    or not at_left
                    or st["left_cont"]
                    or not complete
                    and not st["credit"]
                    and not st["number"]
                )
            )
            # Do not allocate a second group for an unambiguous inherited start.
            # Keep genuinely competing OCR or page-turn decisions and missing starts.
            if not is_head or continuation or bad or turn:
                role = "start" if is_head else "continue" if prev else "outside"
                group = Group("REFERENCE", "boundary", seq)
                group.meta.update(page=p, column=col, owner=matches[0] if len(matches) == 1 else None)
                action(group, role, "keep" if is_head else "row_context", 10000, [s], **facts)
                if bad:
                    action(
                        group,
                        "outside",
                        "end_section" if st["endmatter"] else "editorial_dates",
                        96,
                        [s],
                        **facts,
                    )
                elif start and not is_head:
                    action(
                        group,
                        "start",
                        "numbered_start" if st["number"] else "hanging_start",
                        90,
                        [s],
                        **facts,
                    )
                if continuation and role != "continue" and not bad:
                    action(
                        group,
                        "continue",
                        "turn_continuation" if turn else "hanging_indent",
                        80,
                        [s],
                        **facts,
                    )
                if not is_head and not bad and not start and not continuation and (not prev or proof == 0):
                    action(group, "outside", "unanchored", 64, [s], **facts)
                if len(group.choices) > 1 or (not is_head and (st["year"] or turn or continuation)):
                    z.result.local.append(group)
                    stats["rows"] += 1
                    stats["new_starts"] += int(start and not is_head)
            stats["examined"] += 1
            prev = (p, col, bool(st["terminal"] or re.search(r"\d{4}[).]?\s*$", text)))
    return positions, anchors, stats


def references(z):
    ix = z.ix
    original = z.base["REFERENCE"]
    raw = [
        r if isinstance(r, dict) else dict(raw=r)
        for r in z.meta.get("references") or ()
        if flat(r.get("raw") if isinstance(r, dict) else r)
    ]
    entries = [dict(uid=r.get("uid"), page=page_of(r) or 0, raw=s) for r, s in zip(raw, original)]
    uids = {r["uid"] for r in entries if r["uid"]}
    active = {p for p in ix.region if p in ix.by_page}
    if not active:
        active = {
            p
            for p in ix.by_page
            if p > ix.n - 4 and any(len(s.text) < 40 and HEADING.fullmatch(s.key) for s in ix.by_page[p])
        }
    if active:
        first = min(active)
        # A preceding leaf may already be resident in the observer's window.
        # Consult at most one such leaf, or two for a suspiciously empty region.
        back = 2 if suspect_region(z.meta) else 1
        for p in range(max(1, first - back), first):
            page = ix.by_page.get(p, ())
            if not any(len(s.text) < 46 and HEADING.fullmatch(s.key) for s in page):
                continue
            if sum(len(b.text) > 20 and bool(YEAR.search(b.text)) for b in page) >= 2:
                active.update(range(p, first))
                break
    lanes = {}
    bands = source_bands(ix, active)
    opening = next(
        (
            p
            for p in sorted(active)
            if any(
                b.role in ("Title", "Section-header") and len(b.text) < 44 and HEADING.fullmatch(b.key)
                for b in ix.by_page[p]
            )
        ),
        None,
    )
    eligible, body, cuts = region(z, active, uids, lanes, bands)
    positions, anchors, stats = line_groups(z, body, cuts, lanes, entries)
    columns, adjacent = audited_pairs(z.audit)
    insert = numbered_gaps(z, entries, lanes, body)
    order = arrangement(z, entries, positions, anchors)
    after_masthead(z, active, entries)
    repeats = repeated_heads(entries)
    last_on_page = {entries[i]["page"]: i for i in order}
    seen = set()
    exclude = []
    clean = []
    merge = []
    split = []
    trim = []
    abs_text = "|".join(norm(z.base[f]) for f in ("ABSTRACT", "ABSTRACT_EN"))
    unlocated = 0
    after_table = None
    title = norm(z.base["TITLE_EN"])
    masthead = norm(z.base["JOURNAL_EN"])
    for i, ent in enumerate(entries):
        r = raw[i]
        uid = ent["uid"]
        p = ent["page"]
        value = ent["raw"]
        k = norm(plain(value))
        b = ix.by_uid.get(uid)
        lane = lanes.get(uid)
        matches = lane.close(k) if lane else []
        same = [s for s, eq in matches if eq]
        source = same or ([anchors[i]] if i in anchors else [b.span()] if b else [])
        if not source:
            unlocated += 1
        gr = Group("REFERENCE", "entry", i)
        gr.meta.update(page=p, uid=uid, column=positions.get(i, (0, columns.get(i, -1)))[1])
        flags = signals(value)
        duplicate = bool(len(k) >= 16 and k in seen)
        seen.add(k)
        tail = i >= max(0, len(entries) - 6)
        cut = editorial_cut(value) if tail else None
        why = (
            "trailing_notice"
            if cut
            else noise(value, flags, tail, duplicate, abs_text, b.role if b else "")
        )
        cut_method = "before_notice"
        if tail and not why and (bio := profile_tail(z, p, value)):
            cut, proof = bio
            flags["profile_band"] = 1
            why = cut_method = "before_biography" if cut else "biography"
            source = [proof, *source[:2]]
        later = ix.by_page.get(p + 1, ())
        if not why and (detail := appended_section(value, k, later, title)):
            cut, why, other = detail
            cut_method = why
            source = [*source, *other]
        section = kind_for(r, b, flags, tail, bands.get(uid), p == after_table)
        if not section and opening and p < opening and not flags["number"] and not flags["credit"]:
            if len(value) > 100 and re.search(r"(?:[하되었한]다\.|였다\.|한다\.)", value[:350]):
                section = "before_region"
        if section:
            flags["section_signal"] = section
            if section == "table_note":
                after_table = p
            if not why:
                why = section
        gr.meta["risk"] = why
        gr.offer(
            value,
            "keep",
            10000,
            source,
            key=(norm(value),),
            features=dict(**flags, confidence=confidence(r), duplicate=int(duplicate), votes=len(same)),
        )
        if cut:
            gr.offer(plain(value[:cut]), cut_method, 99, source, features={"removed": len(value) - cut})
        if not why and "\n" in value and (fixed := without_running_title(value, later, masthead)):
            gr.offer(
                fixed[0],
                "page_seam",
                97,
                [*source, fixed[1]],
                features={"cross_page": 1, "same_boundary": 1, "masthead_inside": 1},
            )
        if (
            not why
            and last_on_page[p] == i
            and p + 1 in active
            and (attached := first_link(ix, p + 1, value))
        ):
            if not any(attached[1][0].text() in r["raw"] for r in entries):
                gr.offer(
                    attached[0],
                    "next_link",
                    94,
                    [*source, *attached[1]],
                    features={"cross_page": 1, "continuation_url": 1},
                )
        if not why and len(value) <= 350 and (value.count(",") >= 2 or "、" in value) and not flags["year"]:
            enumerated(z, gr.choices[0], i, p, source)
        if "<" in value and plain(value) != value and norm(plain(value)) != norm(value):
            gr.offer(plain(value), "strip_markup", 92, source)
            clean.append(i)
        if lane and not why and "(" in value:
            for span in lane.moved_year(value, k):
                gr.offer(
                    span.text(),
                    "author_year_order",
                    91,
                    [span],
                    features={"same_boundary": 1, "year": 1, "year_moved": 1},
                )
        for span, eq in matches:
            if not eq and not why and not has_dates(span.text()[:175]):
                gr.offer(
                    span.text(),
                    "entry_reading",
                    78 + (span.src.channel == "dots"),
                    [span],
                    features={"same_boundary": 1, "year": int(bool(YEAR.search(span.text())))},
                )
        z.result.local.append(gr)
        edge = Group("REFERENCE", "item_edge", i)
        edge.meta.update(page=p, uid=uid, risk=why)
        previous = entries[i - 1] if i else None
        turn = bool(i and p != previous["page"])
        col_turn = bool(
            i
            and i - 1 in positions
            and i in positions
            and positions[i - 1][:2] != positions[i][:2]
            and not turn
        )
        prior_closed = bool(i and re.search(r"[.!?。』」]\s*$", previous["raw"]))
        fx = dict(
            **flags,
            tail=int(tail),
            cross_page=int(turn),
            cross_column=int(col_turn),
            prev_closed=int(prior_closed),
            duplicate=int(duplicate),
            already_joined=int(i in adjacent),
            column=columns.get(i, -1),
        )
        if i in repeats:
            other, delta, ending = repeats[i]
            edge.meta["sibling"] = other
            fx.update(same_head=1, repeat_delta=delta, repeat_ending=ending)
        action(edge, "start", "keep", 10000, source, **fx)
        if cut:
            action(edge, "trim", cut_method, 99, source, offset=cut, **fx)
            edge.meta["cut"] = cut
            trim.append((i, cut))
        elif why:
            action(edge, "outside", why, 96, source, **fx)
            # An explicit note source is a real competing class even in
            # disciplines where footnotes legitimately supply references.
            if why not in ("footnote_route", "numbered_notes", "footnote", "before_region"):
                exclude.append(i)
        elif (
            i
            and not flags["number"]
            and (flags["left_cont"] or (turn or col_turn) and not prior_closed and not flags["credit"])
            and not (flags["year"] and flags["credit"])
        ):
            action(
                edge,
                "continue",
                "turn_continuation" if turn or col_turn else "continuation_cue",
                78,
                source,
                **fx,
            )
            if not prior_closed and (flags["left_cont"] or turn or col_turn):
                merge.append(i)
        m = re.search(r"(?<=\s)\[\d{1,3}\]\s+(?=[A-Za-z가-힣])", value[8:]) if flags["number"] else None
        if m and len(value) > m.start() + 25 and not why:
            off = m.start() + 8
            action(edge, "split", "two_numbers", 91, source, offset=off, **fx)
            edge.meta["split"] = off
            split.append((i, off))
        elif not why and "\n" in value and (breakpoint_data := split_point(value, lane)):
            off, aligned = breakpoint_data
            action(edge, "split", "aligned_split", 89, aligned, offset=off, support=len(aligned), **fx)
            edge.meta["split"] = off
            split.append((i, off))
        if i in repeats and not why and len(edge.choices) < 3:
            edge.meta["risk"] = "similar_entry"
            action(edge, "outside", "similar_entry", 73, source, **fx)
        z.result.local.append(edge)
    if order and opening and order[0] not in {j for j, _ in insert}:
        extra = first_citation(z, body.get(opening, ()), entries, order[0])
        if extra:
            insert.append(extra)
    if merge:
        # Never bridge a removed/reordered neighbour when combining previews.
        allowed = set(zip(order, order[1:]))
        removed = set(exclude)
        merge = [i for i in merge if (i - 1, i) in allowed and i - 1 not in removed and i not in removed]
    # Recipes are reversible previews for list-level auditing only, never model examples.
    recipes = z.groups["REFERENCE"]
    recipes.kind = "recipe"
    recipes.meta.update(
        exclude=exclude,
        strip=clean,
        merge=merge,
        split=split,
        trim=trim,
        insert=insert,
        order=order if order != list(range(len(entries))) else [],
    )
    if original:
        recipes.offer("original", "keep", 10000)
    if exclude or clean or trim:
        recipes.offer("filter", "local_filter", 90)
    reordered = bool(recipes.meta["order"])
    if reordered and exclude:
        # An order decision can move only entries the filter removes. The
        # two audit recipes would then render exactly the same visible list.
        skipped = set(exclude)
        visible = [i for i in order if i not in skipped]
        reordered = any(a > b for a, b in zip(visible, visible[1:]))
    if split or merge or insert or reordered:
        recipes.offer("edges", "local_edges", 80)
    if z.initial["REFERENCE"] and z.initial["REFERENCE"] != original:
        recipes.offer("initial", "initial", 72)
    z.result.info["reference"] = dict(
        stats,
        region_pages=sorted(active),
        eligible_blocks=len(eligible),
        entries=len(entries),
        uid_missing=sum(r["uid"] not in ix.by_uid for r in entries),
        unlocated=unlocated,
    )


def materialize(bundle, recipe="original"):
    """Audit-only preview. Reading this is optional, including for future inference."""
    src = bundle.original["REFERENCE"]
    if recipe == "original":
        return src
    if recipe == "initial":
        return bundle.prior["REFERENCE"][-1]
    if recipe not in ("filter", "edges"):
        raise ValueError(recipe)
    plan = bundle.groups["REFERENCE"].meta
    omit = set(plan["exclude"])
    clean = set(plan["strip"])
    join = set(plan["merge"])
    split = dict(plan["split"])
    trim = dict(plan["trim"])
    insert = dict(plan["insert"])
    vals = []
    last = None
    for i in (plan["order"] if recipe == "edges" else None) or range(len(src)):
        if i in omit:
            continue
        if recipe == "edges" and i in insert:
            vals.append(insert[i])
        t = plain(src[i][: trim[i]]) if i in trim else plain(src[i]) if i in clean else src[i]
        if recipe == "edges" and i in join and last == i - 1 and vals:
            vals[-1] += " " + t
        elif recipe == "edges" and i in split:
            # Offsets always refer to the untouched original, including markup.
            before, after = src[i][: split[i]], src[i][split[i] :]
            vals.extend([plain(before), plain(after)] if i in clean else [before.strip(), after.strip()])
        else:
            vals.append(t)
        last = i
    return vals


ORDINAL = re.compile(r"^\s*(?:\[\s*(\d{1,4})\s*\]|(\d{1,3})[.)]\s+)")
NOTICE_SEAM = re.compile(
    r"(?im)(?:\r?\n|[ \t]{2,}|(?<=\.) )\s*(?:[>*·•◦◼#-]\s*)?(?=(?:received|submitted|accepted|revised)\s*[:：\d(]|(?:논문\s*)?(?:접수|투고|게재확정|심사완료)(?:일|일자)?\s*[:：\d(]|저자\s*(?:소개|약력)\s*$|(?:국문초록|영문초록|abstract)\s*$)"
)


def editorial_cut(v):
    m = NOTICE_SEAM.search(v, 12)
    if not m:
        return
    head = v[: m.start()].rstrip()
    if len(head) < 14 or not (NUMBER.match(head) or YEAR.search(head) or re.search("https?://", head)):
        return
    return len(head)


def ordinal(s):
    if m := ORDINAL.match(s):
        return int(m[1] or m[2])


def numbered_gaps(z, entries, lanes, body):
    """Bridge a single skipped ordinal only between two adjacent rule entries.
    Require agreeing starts and a bounded, independently segmented OCR unit."""
    gaps = {}
    for i in range(1, len(entries)):
        a, b = entries[i - 1 : i + 1]
        j = ordinal(a["raw"])
        if j and ordinal(b["raw"]) == j + 2 and 0 <= b["page"] - a["page"] <= 1:
            for p in {a["page"], b["page"]}:
                gaps[p, j + 1] = i
    if not gaps:
        return []
    found = defaultdict(lambda: defaultdict(dict))
    for p in sorted({k[0] for k in gaps}):
        for b in body.get(p, ()):
            for ch, rows in lanes[b.uid].channel.items():
                for key, s in rows:
                    t = s.text().strip()
                    n = ordinal(t)
                    if (p, n) not in gaps or len(key) < 18 or len(t) > 680 or has_dates(t[:180]):
                        continue
                    if re.search(r"\s\[\d{1,3}\]\s+", t[7:]):
                        continue
                    if not (YEAR.search(t) or re.search(r"(?i)https?://|doi[.:]|[.。]$", t)):
                        continue
                    found[gaps[p, n], n][key[:16]][ch] = s
    ops = []
    for (idx, n), heads in sorted(found.items()):
        good = [ss for ss in heads.values() if len(ss) >= 2]
        if len(good) != 1:
            continue
        ss = good[0]
        w = ss.get("dots") or ss.get("mineru") or next(iter(ss.values()))
        gr = Group("REFERENCE", "insert", idx)
        gr.meta.update(ordinal=n, page=w.src.page, before=idx)
        for s in [w] + [v for v in ss.values() if v is not w]:
            gr.offer(s.text(), "ordinal_gap", 89, [s], features={"ordinal": n, "agreed_start": len(ss)})
        if gr.choices:
            z.result.local.append(gr)
            ops.append((idx, gr.choices[0].value()))
    return ops


def first_citation(z, blocks, entries, first):
    """Single missing lead block, between a printed heading and the first anchor."""
    if len(blocks) < 2 or blocks[1].uid != entries[first]["uid"]:
        return
    b = blocks[0]
    if (
        b.role != "Text"
        or not 22 <= len(b.text) <= 680
        or "\n" in b.text
        or b.uid == blocks[1].uid
        or b.y >= blocks[1].y
        or abs(b.x - blocks[1].x) > 0.045
        or has_dates(b.text[:180])
    ):
        return
    if not (HEADING.fullmatch(norm(b.before)) and CITE.match(b.text) and YEAR.search(b.text[:28])):
        return
    if any(e["uid"] == b.uid or norm(plain(e["raw"]))[:8] == b.key[:8] for e in entries):
        return
    # Independent readings must agree on the complete lead name plus year.
    heads = defaultdict(dict)
    for s in z.ix.peers(b):
        yr = YEAR.search(s.text[:28])
        if yr and "\n" not in s.text and CITE.match(s.text) and 22 <= len(s.text) <= 680:
            heads[norm(s.text[: yr.end()])][s.channel] = s
    group = next((h for h in heads.values() if len(h) >= 2), None)
    if not group:
        return
    g = Group("REFERENCE", "insert", first)
    g.meta.update(page=b.page, before=first, lead=True)
    for s in group.values():
        g.offer(
            plain(s.text),
            "leading_citation",
            87,
            [s.span()],
            features={"lead": 1, "agreed_start": len(group)},
        )
    if g.choices:
        z.result.local.append(g)
        return first, g.choices[0].value()
