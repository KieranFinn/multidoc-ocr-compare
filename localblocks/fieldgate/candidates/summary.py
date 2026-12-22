"""Bounded abstract and term windows, with local glyph and boundary decisions."""

import re
from collections import defaultdict

from .core import Group, Reading, norm, page_of, plain
from .index import HEAD, KWL

INTRO = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:[ⅠI1][.．)]?\s*)?(?:서\s*론|들어가며|머리말|introduction|참고문헌|references|목\s*차|차례)\b",
    re.I,
)
from .index import finds_keyword

NOISE = re.compile(
    r"https?://|\S+@\w|투고일|접수일|심사완료|게재확정|이 논문은 .*?지원|지원받|^www\.|^\W*doi\b|연구비|^(?:received|accepted)\b",
    re.I,
)
_NOISE_ANCHOR = re.compile(
    r"@|://|투고일|접수일|심사완료|게재확정|지원|연구비|[Ww][Ww][Ww]|[Dd][Oo]|[Rr][Ee][Cc]|[Aa][Cc][Cc]"
)


def noisy(t):
    return _NOISE_ANCHOR.search(t) and NOISE.search(t)


TRIM = " \r\n\t#*.:：<>[]▣▢【】▪•◆|·"
LABEL = re.compile(r"(?i)(?:\babstract\b|\bsummary\b|(?:국\s*문|한\s*글|영\s*문)?(?:요\s*약|초\s*록))")
END = re.compile(
    r"(?:\r?\n|[.。]\s+)\s*(?:[#*•ⅠI1]{1,5}[.．]?\s*)?(?:서\s*론|머리말|목\s*차|참고문헌|차례|introduction)\b",
    re.I,
)
NATIVE_SKIP = re.compile(
    r"(?i)^www\.\w+|https?://|^\s*[-·]?\s*\d{1,4}\s*[-·]?\s*$|접수일|게재확정|심사완료|연구비|^[＊*†‡]\s*"
)


def en_text(s):
    return len(re.findall("[a-zA-Z]", s[:190])) > max(5, len(re.findall("[가-힣]", s[:190])) * 2)


def lang_label(t):
    return bool(re.search("[a-z]", t, re.I))


def first_non(s, start, end):
    while start < end and s[start] in TRIM:
        start += 1
    return start


def crop(b, lo=0, hi=None):
    t = b.text
    hi = len(t) if hi is None else hi
    if lo == 0:
        while lo < hi and t[lo].isspace():
            lo += 1
    else:
        while lo < hi and t[lo] in " \n\r\t#*.:：>]▣▢【】▪•◆|·":
            lo += 1
    while hi > lo and t[hi - 1] in " \r\n\t#*":
        hi -= 1
    return b.span(lo, hi) if lo < hi else None


def trim_body(b, en, head=False):
    t = b.text
    lo = 0
    if head:
        m = HEAD.match(t) or LABEL.search(t[:170])
        if m and (lang_label(m[0]) == en):
            lo = m.end()
    kw = finds_keyword(t, lo)
    hi = kw.start() if kw else len(t)
    if "\n" in t or "서론" in t:
        stop = END.search(t, lo, hi)
        if stop:
            hi = stop.start()
    return crop(b, lo, hi), bool(kw)


def compatible(v, base, closed=False):
    if not 65 <= len(v) <= 8500 or noisy(v) or INTRO.match(v):
        return False
    if not base:
        return closed and len(v) >= 130
    k = norm(base)
    u = norm(v)
    if k == u:
        return True
    if len(u) < max(52, len(k) * 0.54):
        return False
    if len(u) > len(k) * 1.65 and not closed:
        return False
    a = k[:16]
    b = k[-16:]
    return (
        a in u[:120]
        or b in u[-115:]
        or u[:15] in k[:130]
        or (closed and len(k) < 185 and k[:10] in u[:100])
    )


def add_flow(g, base, parts, method, score, closed, joiner="\n", source=None):
    if not parts:
        return
    read = Reading(tuple(parts), joiner)
    v = read.render()
    read._text = v
    if not compatible(v, base, closed) or en_text(v) != g.field.endswith("_EN"):
        return
    if (
        len(v) > 160
        and (re.search(r"(?i)^\s*(der|die|das|den)\s", v) or " och " in v[:500])
        and not re.search(r"\b(the|and|of)\b", v[:500], re.I)
    ):
        return
    overlap = 0
    if base:
        k = norm(base)
        u = norm(v)
        overlap = int(k[:14] == u[:14]) + int(k[-16:] == u[-16:])
        if k != u and len(k) > 220 and (len(u) < len(k) * 0.88 or len(u) > len(k) * 1.23):
            if not closed or (
                len(u) > len(k)
                and base.endswith(".")
                and not re.search("첫째|둘째|목적\\s*:", v)
                and len(k) > 420
            ):
                return
    spans = parts if len(parts) <= 6 else parts[:3] + parts[-3:]
    f = dict(
        pieces=len(parts),
        cross_page=int(parts[0].src.page != parts[-1].src.page),
        closed=int(closed),
        same_edges=overlap,
        has_markup=int(bool(re.search(r"\\[a-z]+|</?su[bp]>", v))),
        mixed_han=int(bool(re.search(r"\([\u3400-\u9fff]+[가-힣]+[)]", v))),
    )
    g.offer(read, method, score + overlap * 2, spans, features=f)


def body_blocks(z, f):
    q = z.meta.get(f.lower()) or {}
    base = z.base[f] or ""
    if not isinstance(q, dict):
        q = {}
    conf = q.get("confidence")
    ids = conf.get("body_uids") if isinstance(conf, dict) else None
    blocks = [z.ix.by_uid[u] for u in ids or () if u in z.ix.by_uid]
    if not blocks:
        b = z.ix.anchor(q, base, 1)
        if b and len(b.text) > 70:
            blocks = [b]
    return blocks


def existing_lanes(z, f, blocks):
    g = z.groups[f]
    base = z.base[f] or ""
    en = f.endswith("_EN")
    ix = z.ix
    if not blocks or not base:
        return
    for ch in ("dots", "mineru", "paddle"):
        parts = []
        done = False
        for b in blocks:
            s = ix.votes.get(b.uid, {}).get(ch)
            if not s:
                continue
            piece, done = trim_body(s, en, not parts and bool(HEAD.match(s.text)))
            if not piece:
                break
            if not parts:
                # A credited author and title may share the first OCR block.
                if (
                    len(blocks) > 1
                    and norm(base[:28])[:15] not in s.key
                    and (
                        len(piece.text()) < 95
                        or "|" in piece.text()
                        or "@" in piece.text()
                        or any(norm(name) in s.key for name in z.base["AUTHOR_EN" if en else "AUTHOR"])
                    )
                ):
                    continue
                if en_text(piece.text()) != en and len(blocks) > 1:
                    continue
            if not parts and "\n" in piece.text()[:95]:
                prefix, rest = piece.text().split("\n", 1)
                names = z.base["AUTHOR_EN" if en else "AUTHOR"]
                if (
                    names
                    and norm(prefix) == norm("".join(names))
                    and norm(rest[:49]).startswith(norm(base[:20])[:12])
                ):
                    piece = crop(s, piece.lo + len(prefix) + 1, piece.hi)
                    if not piece:
                        continue
            parts.append(piece)
            if done:
                break
        if not parts:
            continue
        last = parts[-1]
        if not done and (kw := z.base["KEYWORD_EN" if en else "KEYWORD"]):
            tail = last.text()
            split = tail.rfind(kw[0])
            if split > 50 and len(tail) - split < min(400, sum(map(len, kw)) * 2 + 30):
                parts[-1] = crop(last.src, last.lo, last.lo + split)
                done = True
        if (
            not done
            and len(parts) == 1
            and len(parts[0].text()) > len(base) + 12
            and norm(base[-24:]) in norm(parts[0].text()[-300:])
        ):
            end = parts[0].text().rfind(base[-18:])
            if end > 15:
                parts[0] = crop(parts[0].src, parts[0].lo, parts[0].lo + end + 18)
        add_flow(g, base, parts, "aligned_body", 78 + (ch == "dots") * 2, done)


def section_lanes(z, f):
    g = z.groups[f]
    base = z.base[f] or ""
    en = f.endswith("_EN")
    if (
        len(base) > 270
        and base.endswith((".", "。", "!", "?"))
        and not re.search("키워드|주제어|핵심어|key ?words?|www\\.kci\\.", base, re.I)
    ):
        return
    ix = z.ix
    seen = set()
    for label in ix.heads:
        ch = label.channel
        if ch not in ("dots", "mineru", "paddle"):
            continue
        m = HEAD.match(label.text)
        if not m or lang_label(m[0]) != en or (label.page, ch) in seen:
            continue
        seen.add((label.page, ch))
        parts = []
        done = False
        found = False
        chars = 0
        stop = False
        for p in range(label.page, min(ix.n, label.page + 2) + 1):
            for b in ix.lanes.get(p, {}).get(ch, ()):
                if b is label:
                    found = True
                if not found:
                    continue
                if finds_keyword(b.text[:24]) and parts:
                    done = True
                    break
                if b.role in ("Page-number", "Page-footer", "Footnote", "Figure", "Table") or (
                    b.role == "Page-header" and len(b.text) < 180
                ):
                    continue
                if b is not label and (HEAD.match(b.text) or INTRO.match(b.text)):
                    stop = True
                    break
                if b is not label and noisy(b.text[:120]):
                    continue
                piece, done = trim_body(b, en, b is label)
                if piece:
                    t = piece.text()
                    if b.role == "Page-header" and "\n" in t:
                        piece = crop(b, piece.lo + t.index("\n") + 1, piece.hi)
                        if not piece:
                            continue
                        t = piece.text()
                    if not parts and (
                        len(t) < 62
                        or "|" in t
                        or "@" in t
                        or en_text(t) != en
                        or b.role == "Section-header"
                    ):
                        continue
                    if parts and len(t) < 6 and t.isnumeric():
                        continue
                    if len(parts) >= 28 or chars > 7500:
                        stop = True
                        break
                    # Unified tail readings sometimes already include the first
                    # member of the following page. Suppress exact overlap only.
                    watermark = re.search(r"(?i)(?:\s|^)www\.kci\.go\.kr\s*$", t)
                    if watermark:
                        piece = crop(b, piece.lo, piece.lo + watermark.start())
                        if not piece:
                            continue
                        t = piece.text()
                    if parts and parts[-1].src.page != p:
                        prev = parts[-1].text()
                        if len(t) > 7 and (prev.endswith(t) or norm(prev).endswith(norm(t))):
                            continue
                    parts.append(piece)
                    chars += len(t)
                if done:
                    break
            if done or stop:
                break
        if done:
            add_flow(g, base, parts, "section_to_terms", 89, True)


def native_flow(z, f, blocks):
    ix = z.ix
    v = z.base[f] or ""
    g = z.groups[f]
    en = f.endswith("_EN")
    if len(v) < 64:
        return
    n = norm(v)
    head = n[:21]
    tail = n[-22:]
    p0 = blocks[0].page if blocks else page_of(z.meta.get(f.lower())) or 1
    plausible = {p0}
    if not blocks:
        plausible.update(p for p in ix.captions if en or p <= 3)
    end = False
    beg = False
    parts = []
    chars = 0
    size = 0
    closed = False
    for p in sorted(ix.rows):
        if not beg and p not in plausible:
            continue
        if beg and p > parts[-1].src.page + 1:
            break
        for r in ix.rows[p]:
            if not 0.066 < r.y < 0.935 or not r.text.strip():
                continue
            t = r.text.strip()
            if not beg:
                k = r.key
                if len(k) < 9 or not (head in k[:55] or head.startswith(k)):
                    continue
                lo = 0
                if (m := LABEL.search(t[:15])) and k.find(head) > 0:
                    lo = m.end()
                if lo == 0 and k[:11] != head[:11] and len(k) >= 11:
                    continue
                beg = True
                size = r.size
            else:
                lo = 0
                if finds_keyword(t[:18]) or INTRO.match(t) or HEAD.match(t):
                    end = True
                    closed = True
                    break
                if (
                    NATIVE_SKIP.search(t)
                    or (r.size < size * 0.93 and (r.y > 0.7 or r.y < 0.16))
                    or (r.y < 0.115 and p != p0)
                ):
                    continue
                if r.size > size * 1.38:
                    break
            span = crop(r, lo)
            if not span:
                continue
            parts.append(span)
            chars += len(t)
            if (
                len(v) > 200
                and chars > len(v) * 0.82
                and v.rstrip().endswith((".", "。", "?", "!"))
                and norm("".join(x.text() for x in parts[-3:])).endswith(tail)
            ):
                end = True
                break
            if chars > 8200 or len(parts) > 160:
                return
        if end:
            break
    if not end or len(parts) < 2:
        return
    u = " ".join(b.text() for b in parts)
    k = norm(u)
    if n == k:
        return
    if "�" in u or re.search(r"목\s*차|연구비|투고일|참고문헌|\bwww\.|@", u):
        return
    # A small bounded sample of internal anchors prevents accidental column capture.
    stride = max(14, len(n) // 18)
    hit = [n[i : i + 11] in k for i in range(0, len(n) - 10, stride)]
    if not hit or sum(hit) / len(hit) < (0.62 if len(n) < 170 else 0.82):
        return
    if (
        len(k) > max(1100, len(n) * 1.5)
        or abs(len(k) - len(n)) > max(14, 0.07 * len(n))
        and len(n) >= 260
        and v.endswith(".")
    ):
        return
    if not closed and not k.endswith(tail):
        return
    add_flow(g, v, parts, "native_paragraph", 92, closed, " ")


def glyph_spans(ix, spans, old, offset, old_width, value):
    """Recover the exact printed disagreement without a document-wide search."""
    left = old[max(0, offset - 7) : offset]
    right = old[offset + old_width : offset + old_width + 7]
    needle = left + value + right
    located = []
    seen = set()
    for span in spans:
        sources = list(ix.peers(span.src)) or [span.src]
        for s in sources:
            token = (s.uid, s.channel)
            if token in seen:
                continue
            seen.add(token)
            pos = s.key.find(needle)
            if pos < 0 or s.key.find(needle, pos + 1) >= 0:
                continue
            if len(value) > 1 and value not in s.text:
                # A split OCR token may still have an exact normalized anchor.
                # Keep its original half-open span including the inner space.
                for m in re.finditer(r"\s*".join(map(re.escape, value)), s.text):
                    if norm(s.text[max(0, m.start() - 26) : m.start()]).endswith(left) and norm(
                        s.text[m.end() : m.end() + 26]
                    ).startswith(right):
                        located.append(s.span(*m.span()))
                        break
                continue
            raw = s.text.find(value)
            while raw >= 0:
                if norm(s.text[max(0, raw - 26) : raw]).endswith(left) and norm(
                    s.text[raw + len(value) : raw + len(value) + 26]
                ).startswith(right):
                    located.append(s.span(raw, raw + len(value)))
                    break
                raw = s.text.find(value, raw + len(value))
    return located


def glyph_groups(z, f, prefix=None):
    """Only local clashes in aligned, near-equal passages. Linear, no edit matrix."""
    g = z.groups[f]
    base = z.base[f] or ""
    if len(base) < 80 or len(g.choices) < 2:
        return
    old = norm(prefix or base)
    bypos = {}
    for c in g.choices[1:]:
        v = c.value()
        new = norm(v)
        if abs(len(old) - len(new)) > 16:
            continue
        i = j = 0
        edits = []
        while i < len(old) and j < len(new):
            if old[i] == new[j]:
                i += 1
                j += 1
                continue
            if len(edits) > 9:
                break
            # Bounded resynchronization, also covers a short OCR command
            # substituted for one ideograph. No whole-passage edit matrix.
            pair = None
            for d in range(1, 9):
                for di, dj in ((d, d), (0, d), (d, 0), (d, 1), (1, d)):
                    if len(old) - i - di >= 7 and old[i + di : i + di + 7] == new[j + dj : j + dj + 7]:
                        pair = di, dj
                        break
                if pair:
                    break
            if not pair:
                break
            di, dj = pair
            edits.append((i, old[i : i + di], new[j : j + dj], j))
            i += di
            j += dj
        if len(edits) > 9:
            continue
        for off, a, b, jx in edits:
            if not a or not b or off < 7 or len(a) > 4 or len(b) > 4:
                continue
            if not f.endswith("_EN") and len(b) > 2 and b.isascii() and b.isalpha() and not a.isascii():
                continue
            u = bypos.get((off, a))
            if u is None:
                if len(bypos) >= 8:
                    break
                u = bypos[off, a] = Group(f, "glyph", off)
                u.meta.update(
                    prefix=old[max(0, off - 28) : off],
                    suffix=old[off + len(a) : off + len(a) + 28],
                    unit="normalized",
                )
                supports = glyph_spans(z.ix, g.choices[0].spans, old, off, len(a), a)
                u.offer(
                    a,
                    "keep",
                    10000,
                    supports or g.choices[0].spans[:1],
                    features={
                        "localized": int(bool(supports)),
                        "han_context": int(bool(re.search("[一-鿿]", old[max(off - 2, 0) : off + 2]))),
                    },
                )
            supports = glyph_spans(z.ix, c.spans, old, off, len(a), b)
            u.offer(
                b,
                "local_reading",
                80,
                supports or c.spans[:1],
                features={
                    "localized": int(bool(supports)),
                    "han_form": int(bool(re.search("[一-鿿]", b))),
                    "width_change": len(b) - len(a),
                },
            )
    z.result.local.extend(row for row in bypos.values() if len(row.choices) > 1)
    if prefix:
        return
    # A two-channel local vote can repair a glyph even if each full channel
    # also has an unrelated error. Preserve an alternate whole-lane reading.
    fixes = []
    proof = []
    for (off, oldchar), u in bypos.items():
        if len(oldchar) != 1:
            continue
        for c in u.choices[1:]:
            if len(c.value()) != 1:
                continue
            needle = old[off - 7 : off] + c.value() + old[off + 1 : off + 8]
            alt = old[off - 7 : off + 8]
            seen = {}
            opposed = set()
            for s in c.spans:
                for peer in z.ix.peers(s.src):
                    if needle in peer.key:
                        seen[peer.channel] = peer
                    if alt in peer.key:
                        opposed.add(peer.channel)
            c.features["local_votes"] = len(seen)
            if len(seen) >= 2 and len(seen) > len(opposed):
                fixes.append((off, oldchar, c.value()))
                proof.extend(c.spans)
                break
    if fixes:
        offsets = [i for i, ch in enumerate(base) if ch.isalnum()]
        if len(offsets) != len(old):
            return
        newtext = base
        for pos, was, now in fixes:
            i = offsets[pos]
            if norm(base[i]) == was:
                newtext = newtext[:i] + now + newtext[i + 1 :]
        # Do not displace a distinct well-bounded reading if it is the
        # only one beginning with a term printed in the title or term list.
        if newtext != base:
            for c in g.choices[1:]:
                u = norm(c.value())
                if (
                    u[:6] != old[:6]
                    and u[:4]
                    and any(u[:4] in norm(t) for t in (z.base["TITLE"] or "", *z.base["KEYWORD"]))
                ):
                    return
            g.offer(newtext, "local_consensus", 90, proof[:7], features={"joint_sites": len(fixes)})


def terms_inside(base, keywords):
    """Find a lost label solely at a closed sentence followed by an ordered
    multi-item keyword line. A later heading distinguishes body bleed."""
    if len(keywords) < 3 or "\n" not in base:
        return
    first = [norm(s) for s in keywords[:4]]
    if not all(first) or len("".join(first)) < 9:
        return
    for boundary in re.finditer(r"[.。!?][ \t]*\r?\n", base):
        if boundary.start() < 95:
            continue
        rest = base[boundary.end() : boundary.end() + 425]
        line, sep, after = rest.partition("\n")
        if not sep or len(line) > 360 or not re.search("[,;·•，]", line):
            continue
        k = norm(line)
        if not 0 <= k.find("".join(first)) <= 8:
            continue
        if not (INTRO.match(after) or END.search("\n" + after[:120])):
            continue
        return base[: boundary.start() + 1]


CONTACT = re.compile(r"(?i)^\s*(?:received|accepted|revised|submitted)\s*[:：.]?\s*(?:[a-z]{3,10}\s*)?\d")
CONTACT_DETAILS = re.compile(r"(?i)corresponding\s+author|(?:e-?mail|fax|tel)\s*[:：]")
CJK = re.compile(r"[가-힣一-鿿]")


def role_check(z, f):
    """Supply evidence for the existing reject/unknown decisions. No auto-deletion."""
    base = z.base[f]
    if not base:
        return
    group = z.groups[f]
    c = group.choices[0]
    if f.startswith("ABSTRACT") and CONTACT.match(base) and CONTACT_DETAILS.search(base, 0, 350):
        group.meta["check_role"] = "contact_details"
        c.features["contact_lead"] = 1
        c.features["has_table"] = int("<table" in base[:550])
        # A title can be the recorded upstream anchor. Prefer the actual notice.
        mark = base[:18]
        for b in z.ix.by_page.get(1, ()):
            if mark in b.text:
                line = base.split("\n", 1)[0][:62]
                c.spans = [b.find(line if line in b.text else mark)]
                break
        return True
    if f in ("ABSTRACT", "KEYWORD") and base == z.base[f + "_EN"]:
        text = " ".join(base) if f == "KEYWORD" else base
        if not CJK.search(text) and re.search("[a-zA-Z]{3}", text):
            group.meta["check_role"] = "parallel_language"
            c.features["parallel_identical_latin"] = 1


def summaries(z, f):
    if role_check(z, f):
        # Reformatting a contact or an editorial date cannot yield an abstract.
        # Still consider a genuine, independently labelled summary.
        section_lanes(z, f)
        return
    blocks = body_blocks(z, f)
    base = z.base[f] or ""
    g = z.groups[f]
    existing_lanes(z, f, blocks)
    section_lanes(z, f)
    native_flow(z, f, blocks)
    if f == "ABSTRACT_EN" and not base and not g.choices:
        unlabelled_summary(z, g)
    if base and plain(base) != base:
        g.offer(plain(base), "typesetting", 81, [b.span() for b in blocks[:2]])
    if base and (m := finds_keyword(base, 65)) and m.start() > 0.54 * len(base):
        g.offer(base[: m.start()].rstrip(TRIM), "trim_terms", 95, [b.span() for b in blocks[-2:]])
    if base and (m := END.search(base, 70)):
        g.offer(base[: m.start() + 1].strip(), "before_body", 94, [b.span() for b in blocks[-2:]])
    cut = terms_inside(base, z.base["KEYWORD_EN" if f.endswith("_EN") else "KEYWORD"])
    if cut:
        # Record dissenting glyphs while both complete lanes remain visible.
        glyph_groups(z, f, cut)
        ending = cut[-24:]
        proof = [s.find(ending) for b in blocks[-2:] for s in z.ix.peers(b) if ending in s.text]
        g.offer(
            cut,
            "ordered_terms",
            97,
            proof or [b.find(ending) for b in blocks[-2:]],
            features={"closed": 1, "term_overlap": 1},
        )
    if base and g.choices:
        for b in blocks[:1]:
            if INTRO.match(b.before) or (
                b.page == 1 and b.y > 0.55 and any(INTRO.match(s.before) for s in z.ix.peers(b))
            ):
                g.choices[0].features["after_intro"] = 1
                u = Group(f, "edge", "start")
                u.offer("retain", "keep", 10000, [b.span()])
                u.offer("reject_body", "intro_boundary", 96, [b.span()])
                z.result.local.append(u)
    if len(g.choices) > 1 and base:
        old = norm(base)
        for where in ("start", "end"):
            u = Group(f, "edge", where)
            side = 0 if where == "start" else -1

            def seg(t):
                return t[:16] if where == "start" else t[-16:]

            u.offer(
                "retain", "keep", 10000, g.choices[0].spans[:1] if side == 0 else g.choices[0].spans[-1:]
            )
            for c in g.choices[1:]:
                k = norm(c.value())
                if seg(k) == seg(old) or abs(len(k) - len(old)) < 12:
                    continue
                if seg(k) in old or seg(old) in k:
                    u.offer(
                        "extend" if len(k) > len(old) else "trim",
                        "bounded_edge",
                        86,
                        c.spans[:1] if side == 0 else c.spans[-1:],
                        features={"chars_delta": len(k) - len(old)},
                    )
            if len(u.choices) > 1:
                z.result.local.append(u)
    repair_print(z, f)
    if not cut:
        glyph_groups(z, f)


TERMSTOP = re.compile(
    r"(?i)(?:\r?\n+|[　 ]{2,}|[.] +)(?=(?:[ⅠI1][.．]\s*)?(?:서\s*론|머리말|목\s*차|abstract|(?:key\s*words?|주제어)\b|접수|투고일|심사일|게재확정|논문\s*접수|received|accepted|[†*]|https?:))"
)


def split_terms(t):
    # Commas inside parenthesized words do not define a new keyword.
    parts = []
    depth = 0
    start = 0
    for i, c in enumerate(t):
        if c in "（([":
            depth += 1
        if c in "）)]":
            depth = max(0, depth - 1)
        if not depth and (
            c in ",;，；、" or c in "•·∙/|" and t[i - 1 : i] == " " and t[i + 1 : i + 2] == " "
        ):
            parts.append(t[start:i])
            start = i + 1
    parts.append(t[start:])
    return [" ".join(v.strip(" \r\n\t,*;.:•").split()) for v in parts if norm(v)]


def terms(z, f):
    role_check(z, f)
    en = f.endswith("_EN")
    g = z.groups[f]
    old = z.base[f]
    ix = z.ix
    for b in ix.keywords:
        t = b.text
        m = finds_keyword(t)
        if not m or lang_label(m[0]) != en:
            continue
        if m.start() > 18 and not (
            t[m.start() - 1] in "#*\n：: " and (m.start() > 65 or "\n" in t[: m.start()])
        ):
            continue
        if b.channel == "unified" and ix.votes.get(b.uid):
            continue
        if b.page > 4 and b.page < ix.n - 5 and b.page not in ix.front:
            continue
        if b.page in ix.region and b.page not in ix.front and not en:
            continue
        rest = t[m.end() :]
        stop = TERMSTOP.search(rest)
        end = m.end() + stop.start() if stop else len(t)
        if end - m.end() > 500:
            continue
        head = crop(b, m.end(), end)
        body = head.text().strip(TRIM) if head else ""
        proof = [head or b.span()]
        lane = ix.lanes.get(b.page, {}).get(b.channel, ())
        if (
            not stop
            and lane
            and (
                not body
                or body.endswith((",", ";", "-"))
                or b.channel == "pdf"
                and (
                    len(old) > len(split_terms(body))
                    or (
                        not old
                        and body.count(",") >= 2
                        and b.after.count(",") >= 1
                        and b.after[:1].islower()
                    )
                )
            )
        ):
            j = lane.index(b)
            for a in lane[j + 1 : j + 4]:
                v = a.text.strip()
                if (
                    a.y < b.y - 0.01
                    or a.y - b.box[3] > 0.085
                    or (b.size and abs(a.size - b.size) > 1.3)
                    or (len(v) > 160 or finds_keyword(v) or HEAD.match(v) or noisy(v) or INTRO.match(v))
                ):
                    break
                if re.search(r"@|교신|^\*|저자|https?:|^\d+$|[.]\s+\w+", v) or a.role in (
                    "Page-number",
                    "Page-footer",
                ):
                    break
                if body and not body.endswith((",", ";", "-")) and len(v) > 50 and "," not in v:
                    break
                body += (" " if not body.endswith("-") else "") + v
                proof.append(a.span())
                if not v.endswith((",", ";", "-")):
                    break
        if not body or re.search(
            r"(?i)@|https?://|교신|접수|논문투고|게재|copyright|www\.|서\s*론|received|accepted|연구비|[.?!]\s+[A-Z][a-z]+\s+[a-z]{2}",
            body,
        ):
            continue
        items = split_terms(plain(body))
        if not 2 <= len(items) <= 22 or any(len(t) > 118 for t in items):
            continue
        if en and not re.search("[a-zA-Z]", body):
            continue
        if (
            not en
            and not re.search(r"[가-힣一-鿿]", body)
            and old
            and any(re.search("[가-힣]", q) for q in old)
        ):
            continue
        if old and len(items) < len(old) * 0.56:
            continue
        g.offer(
            items,
            "terms_following" if len(proof) > 1 else "term_label",
            86 + (b.channel == "pdf") * 4 + (b.channel == "dots") * 2,
            proof,
            features={"label": 1, "continuation": int(len(proof) > 1), "separator_count": len(items) - 1},
        )
    term_columns(z, f)
    paired_terms(z, f)
    if len(old) >= 3:
        continued_terms(z, f)
    if old and any(re.search(r"[;；，、]", v) for v in old):
        parts = [item for v in old for item in split_terms(v)]
        if len(old) < len(parts) <= 20:
            g.offer(parts, "term_separator", 74, g.choices[0].spans[:2])


HOLE = re.compile(r"\(\s*([\u3400-\u9fff\uf900-\ufaff]{0,10})\s*([,)])")
HAN_FORM = re.compile(r"\(\s*([\u3400-\u9fff\uf900-\ufaff]{2,12})\s*([,)])")


def repair_print(z, f):
    """Fill a parenthesis only where two distinct OCR readings agree locally.
    Also expose a conservative consensus for isolated same-position glyphs."""
    base = z.base[f] or ""
    if not base:
        return
    g = z.groups[f]
    ix = z.ix
    if "\\langle" in base and "\\rangle" in base:
        simple = base.replace("\\langle", "<").replace("\\rangle", ">")
        pieces = []
        for b in ix.by_page.get(page_of(z.meta.get(f.lower())), ()):
            for v in ix.peers(b):
                if "<" in v.text and norm(simple[:70])[:24] in v.key:
                    pieces.append(v.span())
        if pieces:
            g.offer(simple, "bracket_markup", 93, pieces[:3])
    if "(" not in base or not re.search(r"\(\s+(?:[\u3400-\u9fff\uf900-\ufaff]\s*)?[,)]|\([,)]", base):
        return
    p0 = page_of(z.meta.get(f.lower()))
    if not p0:
        return
    slots = [
        (m, norm(base[max(0, m.start() - 42) : m.start()])[-10:], norm(base[m.end() : m.end() + 34])[:8])
        for m in HOLE.finditer(base)
    ]
    if not slots:
        return
    proposals = defaultdict(dict)
    for p in range(p0, min(ix.n, p0 + 3) + 1):
        for b in ix.by_page.get(p, ()):
            for s in ix.peers(b):
                t = s.text
                if "(" not in t:
                    continue
                for a in HAN_FORM.finditer(t):
                    left = norm(t[max(0, a.start() - 42) : a.start()])
                    right = norm(t[a.end() : a.end() + 34])
                    for m, u, w in slots[:16]:
                        if len(u) < 5 or a[2] != m[2] or len(a[1]) <= len(m[1]):
                            continue
                        if not left.endswith(u) and not (
                            len(w) >= 7 and left.endswith(u[-3:]) and right.startswith(w[:7])
                        ):
                            continue
                        if w and not right.startswith(w[:5]):
                            continue
                        proposals[m.start(), m.end(), a[0]][s.channel] = s.span(a.start(), a.end())
    slots = defaultdict(list)
    for (lo, hi, value), views in proposals.items():
        if len(views) >= 2:
            slots[lo, hi].append((value, list(views.values())))
    result = base
    ids = []
    for (lo, hi), opts in sorted(slots.items(), reverse=True):
        if len(opts) != 1:
            continue
        val, ss = opts[0]
        result = result[:lo] + val + result[hi:]
        ids += ss
    if ids:
        g.offer(result, "parenthetic_reading", 98, ids, features={"joint_sites": len(ids) // 2})


def term_columns(z, f):
    ix = z.ix
    g = z.groups[f]
    en = f.endswith("_EN")
    if en and not z.base[f]:
        # Two-cell caption. Both text lines must start to its right.
        for p, rows in ix.rows.items():
            if p not in ix.front and p < ix.n - 2:
                continue
            for i, a in enumerate(rows):
                if not 3 <= len(a.text) <= 6 or a.text.strip().lower() != "key":
                    continue
                b = next(
                    (
                        r
                        for r in rows[i + 1 : i + 5]
                        if r.text.lower().strip(" .:：") in ("word", "words")
                        and abs(r.x - a.x) < 0.045
                        and 0 < r.y - a.y < 0.046
                    ),
                    None,
                )
                if not b:
                    if a.y > 0.77 and p < ix.n:
                        following = ix.rows.get(p + 1, ())[:10]
                        b = next(
                            (
                                r
                                for r in following
                                if r.y < 0.215
                                and abs(a.x - r.x) < 0.04
                                and r.text.lower().strip(" .:：") in ("word", "words")
                            ),
                            None,
                        )
                        if b:
                            prev = [
                                r
                                for r in rows[max(i - 2, 0) : i + 3]
                                if abs(a.y - r.y) < 0.01 and r.x > a.box[2]
                            ]
                            more = [
                                r
                                for r in following
                                if abs(r.y - b.y) < 0.035 and r.x > b.box[2] and abs(r.size - a.size) < 1
                            ]
                            if (
                                len(prev) == 1
                                and 1 <= len(more) <= 3
                                and all(abs(r.x - prev[0].x) < 0.025 for r in more)
                            ):
                                t = " ".join(r.text for r in prev + more)
                                pieces = split_terms(t)
                                if (
                                    3 <= len(pieces) <= 14
                                    and en_text(t)
                                    and not noisy(t)
                                    and all(len(v) < 88 for v in pieces)
                                ):
                                    g.offer(
                                        pieces,
                                        "two_leaf_caption",
                                        91,
                                        [a.span(), b.span()] + [r.span() for r in prev + more],
                                        features={"label": 1, "cross_page": 1},
                                    )
                    continue
                lane = [
                    r
                    for r in rows[max(i - 1, 0) : i + 6]
                    if r.x > max(a.box[2], b.box[2]) and min(abs(a.y - r.y), abs(b.y - r.y)) < 0.008
                ]
                if len(lane) != 2 or abs(lane[0].x - lane[1].x) > 0.025:
                    continue
                text = " ".join(r.text for r in lane)
                terms = split_terms(text)
                if (
                    en_text(text)
                    and 3 <= len(terms) <= 15
                    and all(len(t) < 75 for t in terms)
                    and not noisy(text)
                ):
                    g.offer(
                        terms,
                        "term_column",
                        94,
                        [a.span(), b.span()] + [r.span() for r in lane],
                        features={"label": 1, "continuation": 1},
                    )
    for s in ix.keywords:
        if s.channel != "pdf" or len(s.text) > 18 or not finds_keyword(s.text) or en != lang_label(s.text):
            continue
        if not re.fullmatch(r"[\W_]*" + KWL.pattern + r"[\W_]*", s.text, re.I):
            continue
        # A left-hand caption can sit between lines in baseline order.
        rows = [
            r
            for r in ix.rows[s.page]
            if r.x >= s.box[2] - 0.01
            and abs(r.y - s.y) < 0.055
            and abs(r.size - s.size) < 0.85
            and not finds_keyword(r.text)
        ]
        if len(rows) > 6 or not rows:
            continue
        items = split_terms(" ".join(r.text for r in rows))
        if (
            3 <= len(items) <= 16
            and all(len(t) < 85 for t in items)
            and not any(noisy(t) for t in items)
            and (en or all(re.search("[가-힣一-鿿]", t) for t in items))
        ):
            g.offer(items, "term_column", 94, [s.span()] + [r.span() for r in rows])
    if len(z.base[f]) < 3:
        return
    for p in (1, 2):
        for b in ix.by_page.get(p, ()):
            if b.text.count("/") < 3 or len(b.text) > 355:
                continue
            for s in ix.peers(b):
                if s.text.count("/") < 3:
                    continue
                t = s.text.strip("[] \r\n")
                pair = re.split(r"[,，]\s*(?=[가-힣])", t, maxsplit=1)
                if len(pair) != 2:
                    continue
                v = pair[0] if en else pair[1]
                arr = [t.strip() for t in v.split("/")]
                if len(arr) != len(z.base[f]) or not all(arr):
                    continue
                if sum(norm(t) == norm(u) for t, u in zip(arr, z.base[f])) >= len(arr) - 2:
                    g.offer(arr, "bilingual_slashes", 91, [s.find(v)])


def paired_terms(z, f):
    """A bilingual paired term must be consistently parallel across the list."""
    en = f.endswith("_EN")
    g = z.groups[f]
    for src in (f, "KEYWORD" if en else "KEYWORD_EN"):
        raw = z.base[src]
        if len(raw) < 2:
            continue
        arr = []
        kind = set()
        for term in raw:
            m = re.fullmatch(r"\s*([^()]{2,95}?)\s*[(（]([^()]{2,92})[)）]\s*", term)
            if not m:
                break
            a, b = m[1].strip(), m[2].strip()
            if (
                re.search("[가-힣]", a)
                and re.fullmatch(r"[A-Za-z0-9 &',.:\-/]+", b)
                and re.search("[a-zA-Z]", b)
            ):
                kind.add(1)
                arr.append(b if en else a)
            elif (
                re.search("[가-힣]", b)
                and re.fullmatch(r"[A-Za-z0-9 &',.:\-/]+", a)
                and re.search("[a-zA-Z]", a)
            ):
                kind.add(2)
                arr.append(a if en else b)
            else:
                break
        if len(arr) == len(raw) and len(kind) == 1:
            ss = z.groups[src].choices[0].spans if z.groups[src].choices else []
            if not ss:
                head = norm(raw[0])[:14]
                ss = [
                    t.span()
                    for p in z.ix.by_page
                    if p in z.ix.front
                    for t in z.ix.by_page[p]
                    if len(t.text) < 550 and head in t.key
                ][:2]
            if ss:
                g.offer(arr, "parallel_terms", 92, ss, features={"paired": len(arr)})


def unlabelled_summary(z, g):
    """Without an abstract label, require independent closing and opening
    structures. Only consider the beginning of a paper with an English title,
    byline, immediately following institution and a keyword-to-body boundary."""
    author = z.groups["AUTHOR_EN"].choices
    if not author or not (z.base["TITLE_EN"] and z.base["KEYWORD_EN"]):
        return
    names = [norm(v) for v in author[0].value()]
    if not names or len(names) > 12:
        return
    rows = z.ix.rows.get(1, ())[:90]
    last = -1
    for j, r in enumerate(rows[:35]):
        if 0.075 < r.y < 0.62 and len(r.text) < 128 and names[-1] in r.key:
            last = j
    if last < 0 or last + 2 >= len(rows):
        return
    org = rows[last + 1]
    first = rows[last + 2]
    if not re.search(r"(?i)university|college|department|institute|school", org.text):
        return
    if first.y - org.y > 0.075 or len(first.text) < 22 or not en_text(first.text) or not first.votes:
        return
    if not all(any(n in row.key for row in rows[: last + 1]) for n in names):
        return
    found = []
    target = norm(z.base["KEYWORD_EN"][0])[:12]
    for lane in [rows[last + 2 :], z.ix.rows.get(2, ())[:78]]:
        for i, row in enumerate(lane):
            if row.page == 2 and row.y < 0.115:
                continue
            text = row.text.strip()
            if KWL.match(text):
                if (
                    not target
                    or not any(target in r.key for r in lane[i : i + 3])
                    or not any(INTRO.match(r.text) for r in lane[i + 1 : i + 6])
                ):
                    return
                if len(found) >= 5 and found[-1].text().rstrip().endswith((".", "?", "!")):
                    add_flow(g, "", found, "front_to_terms", 85, True, " ")
                return
            if not text or NATIVE_SKIP.match(text):
                continue
            if (
                abs(row.size - first.size) > 1
                or INTRO.match(text)
                or HEAD.match(text)
                or not en_text(text)
                and len(text) > 14
            ):
                return
            found.append(row.span())


def continued_terms(z, f):
    """The closing punctuation must be an open separator. The next leaf
    must repeat the indentation, font and list syntax with no new label."""
    old = z.base[f]
    last = norm(old[-1])
    if not last:
        return
    for p in sorted(z.ix.rows):
        before = z.ix.rows[p]
        after = z.ix.rows.get(p + 1)
        if not after:
            continue
        row = next(
            (
                r
                for r in reversed(before[-6:])
                if r.y > 0.76 and r.text.rstrip().endswith((",", ";", "，")) and r.key.endswith(last)
            ),
            None,
        )
        if not row:
            continue
        prev = [r for r in before[-16:] if r.y <= row.y and finds_keyword(r.text[:24])]
        if not prev:
            continue
        spans = []
        fragments = []
        for r in after[:9]:
            if r.y < 0.075:
                continue
            t = r.text.strip()
            if r.y > 0.36 or abs(r.x - row.x) > 0.028 or abs(r.size - row.size) > 0.7 or not r.votes:
                break
            if (
                len(t) > 165
                or re.search(r"[?!@:]|[.。]\s*$", t)
                or HEAD.match(t)
                or INTRO.match(t)
                or finds_keyword(t)
                or noisy(t)
            ):
                break
            fragments.append(t)
            spans.append(r.span())
            if not t.endswith((",", ";", "，")):
                break
        if not fragments or fragments[-1].endswith((",", ";", "，")):
            continue
        parts = split_terms(" ".join(fragments))
        if not 2 <= len(parts) <= 22 - len(old) or not all(len(q) < 85 for q in parts):
            continue
        if f.endswith("_EN") != en_text(" ".join(fragments)):
            continue
        z.groups[f].offer(
            old + parts,
            "terms_next_page",
            97,
            [prev[0].span(), row.span(), *spans],
            features={"label": 1, "continuation": 1, "cross_page": 1},
        )
