"""Read only title frames, attached subtitles and physically adjacent bylines."""

import re

from .core import flat, norm, plain
from .credits import role_unit
from .index import HEAD, KWL

BAD = re.compile(r"(?i)doi\.org|https?://|@|issn|목\s*차|주제어|교신저자|연구비|\bvol\.?\s*\d")


def language(t, en):
    return (
        bool(re.search("[a-zA-Z]{3}", t)) and len(re.findall("[가-힣]", t)) < 3
        if en
        else bool(re.search("[가-힣\u3400-\u9fff]", t))
    )


def clean(t):
    return re.sub(r"[\s⋆＊*†‡]+$", "", plain(t).strip(" #\t"))


def clip_end(text, suffix):
    # Map a normalized suffix to the original, without accepting an interior token.
    k = norm(suffix)
    if not k or not norm(text).endswith(k) or len(norm(text)) < len(k) + 8:
        return
    j = len(text)
    remaining = len(k)
    while j and remaining:
        j -= 1
        if text[j].isalnum():
            remaining -= 1
    return text[:j].rstrip(" |.:,–-·•")


def titles(z, f):
    en = f.endswith("_EN")
    ix = z.ix
    g = z.groups[f]
    if not en and hasattr(z, "panel_title"):
        value, proof = z.panel_title
        g.offer(value, "folio_title", 95, proof, features={"folio_removed": 1})
    base = z.base[f] or ""
    key = norm(base)
    q = z.meta.get(f.lower()) or {}
    b = ix.anchor(q, base, 1)
    author = "AUTHOR_EN" if en else "AUTHOR"
    names = [c.value() for c in z.groups[author].choices]
    auth = {norm(n) for li in names for n in li}
    pages = {b.page if b else 1}
    for c in z.groups[author].choices:
        for values in (c.value(), c.value()[-1:]):
            suffix = " ".join(values)
            if len(values) < len(c.value()) and norm(" ".join(c.value())) == key:
                continue
            if suffix and len(norm(suffix)) >= 5 and (cut := clip_end(base, suffix)):
                g.offer(
                    cut,
                    "before_byline",
                    96,
                    ([b.span()] if b else []) + c.spans[:2],
                    features={"author_overlap": 1},
                )
    if b:
        subtitle = ((q.get("evidence") or {}).get("subtitle") or {}) if isinstance(q, dict) else {}
        sub = ix.by_uid.get(subtitle.get("uid"))
        for s in ix.peers(b):
            if len(s.text) > 600 or re.search(r"(?:Ⅱ|II)[.．].*(?:Ⅲ|III)[.．]", s.text, re.S):
                continue
            lines = [clean(t) for t in s.text.splitlines() if t.strip()]
            v = " ".join(t for t in lines if language(t, en) and norm(t) not in auth and not HEAD.match(t))
            if not v or BAD.search(v) or len(v) > 285 or re.search(r"\d+\(\d+\)\s*:\s*\d+", v):
                continue
            spans = [s.span()]
            if sub and sub is not b:
                peer = ix.votes[sub.uid].get(s.channel, sub)
                second = next(
                    (clean(t) for t in peer.text.splitlines() if language(t, en) and norm(t) not in auth), None
                )
                if second and len(second) < 128 and not BAD.search(second):
                    v += ": " + second
                    spans.append(peer.find(second))
            n = norm(v)
            if len(n) < 6 or not language(v, en):
                continue
            if key and not (
                0.78 < len(n) / max(1, len(key)) < 1.18 and (n[:6] == key[:6] or n[-8:] == key[-8:])
            ):
                continue
            if len(n) < len(key) and key.startswith(n) and len(key) - len(n) > 2:
                continue
            if n != key and len(n) < len(key) * 0.95 and not ("*" in s.text or "†" in s.text):
                continue
            g.offer(v, "title_reading", 74, spans)
    for p in pages:
        rows = [r for r in ix.rows.get(p, ()) if 0.055 < r.y < 0.57]
        for i, r in enumerate(rows):
            raw = r.text.strip()
            t = clean(raw)
            k = norm(t)
            if not k or len(t) > 275:
                continue
            if en and role_unit(t) and len(k) >= 6 and len(t) < 105 and not BAD.search(t):
                if cut := clip_end(base, t):
                    g.offer(cut, "before_unit", 95, [r.span()] + ([b.span()] if b else []))
            if (
                not en
                and k == key
                and re.search("[¹²³１２３]$", t)
                and any(re.match("^[１1]\\s*(본|이 )", s.text) for s in ix.rows[p])
            ):
                g.offer(t[:-1].strip(), "footnote_index", 98, [r.span()])
            if len(k) < 5 or not key.startswith(k[: min(8, len(k))]) or BAD.search(t) or r.size < 10:
                continue
            lines = [r]
            joined = t
            for s in rows[i + 1 : i + 6]:
                if len(norm(joined)) >= len(key):
                    break
                if (
                    abs(s.size - r.size) > 1.5
                    or not language(s.text, en)
                    or s.y - lines[-1].box[3] > 0.06
                    or norm(s.text) in auth
                ):
                    break
                joined += " " + clean(s.text)
                lines.append(s)
            j = i + len(lines)
            if norm(joined) == key and j + 1 < len(rows):
                sub, a = rows[j : j + 2]
                s = clean(sub.text)
                if (
                    r.size > sub.size > a.size
                    and sub.size >= 11
                    and language(s, en)
                    and 8 <= len(norm(s)) <= 95
                    and any(n in a.key for n in auth if n)
                    and not BAD.search(s)
                    and not re.search(r"[*@]|교수|대학교", s)
                ):
                    g.offer(
                        base + " " + s,
                        "subtitle_before_name",
                        96,
                        [l.span() for l in lines] + [sub.span(), a.span()],
                    )
            if (
                len(norm(joined)) >= max(9, len(key) - 2)
                and abs(len(norm(joined)) - len(key)) <= 3
                and norm(joined) != key
                and not re.search("[�@*]", joined)
            ):
                if norm(joined)[-5:] == key[-5:] and language(joined, en):
                    g.offer(joined, "native_band", 83, [l.span() for l in lines])
    if b and not en and base:
        # A separate multi-line subtitle may end where the marked roster
        # starts inside the very same unified reading.
        sub = ((q.get("evidence") or {}).get("subtitle") or {}) if isinstance(q, dict) else {}
        sb = ix.by_uid.get(sub.get("uid"))
        if not sb and len(b.key) >= 8 and key.startswith(b.key):
            candidate = next(
                (
                    o
                    for o in ix.by_page.get(b.page, ())
                    if o.text.strip().startswith((":", "：")) and 0 <= o.y - b.y and o.y - b.box[3] < 0.075
                ),
                None,
            )
            if candidate and norm(candidate.text.splitlines()[0]) in key:
                sb = candidate
        if sb:
            for x in ix.peers(sb):
                lines = x.text.splitlines()
                if len(lines) < 3 or len(x.text) > 310:
                    continue
                boundary = next(
                    (
                        j
                        for j, t in enumerate(lines)
                        if j >= 2 and re.search("[*†‡]", t) and any(n in norm(t) for n in auth if n)
                    ),
                    None,
                )
                if boundary is None:
                    continue
                title = (
                    clean(b.text).strip("=: ") + ": " + " ".join(clean(t).strip(" :") for t in lines[:boundary])
                )
                if key and norm(title).startswith(key) and len(key) < len(norm(title)) < len(key) + 46:
                    g.offer(title, "subtitle_before_name", 95, [b.span(), x.span()])
    # 86 offers can contain only a subordinate line, not necessarily a complete title.
    for o in z.decision.get("offers") or ():
        if not isinstance(o, dict) or o.get("lang") not in (("lat", "en") if en else ("ko",)):
            continue
        v = flat(o)
        k = norm(v)
        if not k or not language(v, en) or len(k) < 8 or len(v) > 310 or BAD.search(v) or KWL.match(v):
            continue
        ss = [ix.by_row[i].span() for i in o.get("rows", ()) if i in ix.by_row]
        if not ss:
            continue
        # A full, corroborated title frame can replace a mis-assigned
        # contents/byline/summary, even with no shared prefix.
        external = (
            not key
            or len(key) < 12
            or len(base) > 185
            or bool(re.match(r"^(?:[Ⅰ-ⅫIVX]+|\d+)[.．]\s*", base) and re.search(r"(?:Ⅱ|II)[.．]", base))
            or HEAD.match(base)
            or KWL.search(base[:24])
            or (en and ("·" in base or "," in base and len(base) < 100))
        )
        frame = ss[0].src
        complete = (
            frame.y < 0.45
            and frame.size >= 10
            and len(k) >= 14
            and max((s.src.votes for s in ss), default=0) >= 1
        )
        if (
            not key
            and en
            and not complete
            and len(ss) == 1
            and frame.size >= 12
            and frame.y < 0.43
            and frame.votes >= 2
        ):
            # Even a short English title must be bracketed by the physical
            # byline below a large heading in the parallel abstract.
            rows = ix.rows.get(frame.page, ())
            i = rows.index(frame)
            follow = rows[i + 1 : i + 4]
            complete = bool(
                follow
                and follow[0].size < frame.size
                and any(a in follow[0].key for a in auth if len(a) > 4)
                and any(HEAD.match(r.text) for r in follow[1:])
            )
        if key and not (k[:7] == key[:7] and 0.72 <= len(k) / len(key) <= 1.6):
            if not (complete and (external or len(k) > len(key) * 1.4 and frame.size >= 11)):
                continue
            if not en and (len(v) < 23 and len(ss) == 1 or re.match(r"^(?:[Ⅰ-ⅫIVX]+|\d+)\.", v)):
                continue
        if not key and not complete:
            continue
        if k != key and key.startswith(k) and len(key) > len(k) + 5:
            continue
        g.offer(v, "title_offer", 82, ss)
