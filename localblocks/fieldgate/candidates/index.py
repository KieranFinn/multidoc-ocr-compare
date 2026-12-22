"""One bounded index of the production reader's open page objects."""

from __future__ import annotations

import re
from collections import defaultdict

from .core import CHANNELS, Source, flat, norm, page_of

# The worker's maps use insertion order, whereas archived JSON sorts keys.
# Break physical-witness ties deterministically, keeping the producer's ordered
# readings, member lists and text offsets intact.
_MEMBER_ORDER = tuple(sorted(CHANNELS))


def window_pages(meta, audit, document, n):
    """One-based document window plus reference region, no sequential document walk."""
    need = {1, 2, n - 2, n - 1, n}
    need.update(map(int, (document.get("pages") or {}).keys()))
    for key in (
        "title",
        "title_en",
        "journal",
        "journal_en",
        "abstract",
        "abstract_en",
        "year",
        "pages",
        "volume",
        "issue",
    ):
        q = meta.get(key) or {}
        if not isinstance(q, dict):
            continue
        need.add(page_of(q))
        conf = q.get("confidence")
        if isinstance(conf, dict):
            for uid in conf.get("body_uids") or ():
                need.add(page_of({"uid": uid}))
    for a in meta.get("authors") or ():
        need.add(page_of(a))
    # An already detected opening summary may cross the boundary of the
    # reader's fixed native window. Request at most two resident neighbours.
    for i, kind in (document.get("locations") or {}).items():
        if kind == "parallel_summary" and int(i) >= 3:
            need.update((int(i) + 1, int(i) + 2))
    region = reference_pages(meta, audit)
    if region and suspect_region(meta):
        first = min(region)
        need.update((first - 1, first - 2))
    return sorted(p for p in need | region if isinstance(p, int) and 1 <= p <= n)


def suspect_region(meta):
    refs = meta.get("references") or ()
    if len(refs) > 2:
        return False
    return not refs or all(
        re.match(r"^\W*(?:부록|저자\s*소개|초록|abstract|appendix|접수|심사|투고|게재)", flat(q), re.I)
        for q in refs
    )


def reference_pages(meta, audit):
    reg = (audit.get("layout_reference_region") or {}).get("region_pages") or ()
    return {p for p in reg if isinstance(p, int)} | {
        p for r in meta.get("references") or () if (p := page_of(r))
    }


def usable(box):
    # An inverted cross-page frame cannot locate text or justify column order.
    # Do not swap endpoints. A neighbouring row may supply its own valid frame.
    return box and len(box) == 4 and box[0] < box[2] and box[1] < box[3]


def unit(box, w, h):
    return (box[0] / w, box[1] / h, box[2] / w, box[3] / h)


def one_page(get_page, p):
    if get_page is None:
        return
    if callable(get_page):
        return get_page(p)
    if isinstance(get_page, (list, tuple)):
        return get_page[p - 1] if p <= len(get_page) else None
    return get_page.get(p) or get_page.get(str(p))


def connect(srcs):
    prev = None
    for s in srcs:
        if prev is not None:
            s.before = prev.text
            prev.after = s.text
        prev = s


class Index:
    """Raw unified pages are required only for pages outside the native window."""

    def __init__(self, meta, audit, document, pages, n):
        self.n = n
        self.region = reference_pages(meta, audit)
        self.rows = {}
        self.by_uid = {}
        self.by_row = {}
        self.votes = {}
        self.parts = {}
        self.by_page = {}
        self.resident = {}
        self.sizes = {}
        self.lanes = {}
        self.missing = []
        self.extra = []
        self.bad_boxes = []
        self.captions = set()
        self.keywords = []
        self.heads = []
        self.margins = []
        self.front = set(range(1, min(2, n) + 1))
        self.front.update(
            p for f in ("title", "title_en", "abstract", "abstract_en") if (p := page_of(meta.get(f)))
        )
        observed = document.get("pages") or {}
        for p in window_pages(meta, audit, document, n):
            g = observed.get(str(p)) or observed.get(p)
            if g is None:
                g = one_page(pages, p)
                if not g:
                    self.missing.append(p)
                    continue
                self.extra.append(p)
            if g.get("page", p) != p:
                raise ValueError("page number mismatch")
            self._add(p, g)
        self.front.update(self.captions)
        self.front.intersection_update(self.by_page)

    def _add(self, p, g):
        self.resident[p] = g
        obs = "blocks" in g
        w, h = (g["width"], g["height"]) if obs else (g["w"], g["h"])
        self.sizes[p] = tuple(g.get("frame") or (w, h))
        lanes = defaultdict(list)
        self.lanes[p] = lanes
        blocks = []
        self.by_page[p] = blocks
        native = []
        self.rows[p] = native
        for r in g.get("rows", ()):
            if not r.get("text"):
                continue
            if not usable(r.get("core") or r.get("box")):
                self.bad_boxes.append((p, r["id"]))
                continue
            line = Source(
                p,
                r["id"],
                "pdf",
                r["text"],
                unit(r.get("core") or r["box"], w, h),
                "line",
                r.get("pt", 0),
                r.get("font", ""),
                votes=len(r.get("proof") or ()),
            )
            native.append(line)
            self.by_row[line.uid] = line
            self._flag(line)
        if native:
            lanes["pdf"] = native
            connect(native)
        for u in g["blocks" if obs else "unified"]:
            if not usable(u.get("box")):
                self.bad_boxes.append((p, u["uid"]))
                continue
            uid = u["uid"]
            role = u.get("kind" if obs else "type") or ""
            b = unit(u["box"], w, h)
            vv = (
                u.get("votes") or ()
                if obs
                else ((r["ch"], r["text"]) for r in u.get("readings") or () if r.get("ch"))
            )
            sources = {}
            for ch, t in vv:
                if t and ch in CHANNELS:
                    sources[ch] = Source(p, uid, ch, t, b, role)
            parts = u.get("parts" if obs else "members") or {}
            if parts:
                self.parts[uid] = (parts, w, h)
            if not sources and parts:
                for ch in _MEMBER_ORDER:
                    if items := parts.get(ch):
                        sources[ch] = Source(
                            p, uid, ch, "\n".join(x.get("text") or "" for x in items), b, role
                        )
            text = u.get("text" if obs else "main_text") or ""
            if not text and sources:
                text = next(iter(sources.values())).text
            if not text:
                continue
            main = Source(p, uid, "unified", text, b, role)
            blocks.append(main)
            self.by_uid[uid] = main
            self.votes[uid] = sources
            self._flag(main)
            for ch, s in sources.items():
                lanes[ch].append(s)
                self._flag(s, False)
        connect(blocks)
        for ch, srcs in lanes.items():
            if ch != "pdf":
                connect(srcs)

    def _flag(self, s, primary=True):
        text = s.text
        if not text:
            return
        if (s.y <= 0.18 or s.y > 0.83 or s.role in ("Page-header", "Page-footer", "Page-number")) and len(
            text
        ) <= 400:
            self.margins.append(s)
        if s.page in self.region and s.page not in self.front and s.page <= self.n - 3:
            return
        # Restrict regex work to label-sized ends; the centre of a body paragraph is never searched.
        if ("k" in text or "K" in text or "어" in text or "키" in text) and (
            finds_keyword(text[:66]) or (len(text) > 66 and finds_keyword(text[-240:]))
        ):
            self.keywords.append(s)
        lead = text[:66]
        if (
            "초" in lead or "요" in lead or "A" in lead or "a" in lead or "s" in lead or "S" in lead
        ) and HEAD.match(lead):
            self.heads.append(s)
            self.captions.add(s.page)
            if s.page <= 4:
                self.front.add(s.page)

    def members(self, uid):
        raw = self.parts.get(uid)
        if not raw:
            return
        parts, w, h = raw
        b = self.by_uid[uid]
        for ch in _MEMBER_ORDER:
            items = parts.get(ch)
            if not items:
                continue
            for j, a in enumerate(items):
                text = a.get("text")
                if not text or not usable(a.get("box")):
                    continue
                yield Source(
                    b.page,
                    uid,
                    ch,
                    text,
                    unit(a["box"], w, h),
                    a.get("role") or a.get("cat") or b.role,
                    part=a.get("part", j),
                    before=(items[j - 1].get("text") or "") if j else b.before,
                    after=(items[j + 1].get("text") or "") if j + 1 < len(items) else b.after,
                )

    def refine(self, span):
        """Rebase exact OCR intervals onto their own physical members.
        Unified layout boxes can span two columns or only part of a reading.
        Require a unique substring in the same channel and uninterrupted
        coverage of non-whitespace characters. Fall back to the source block.
        """
        src = span.src
        if src.part >= 0 or src.channel not in CHANNELS:
            return
        raw = self.parts.get(src.uid)
        if not raw:
            return
        parts, w, h = raw
        lane = parts.get(src.channel)
        if not lane or len(lane) > 32:
            return
        result = []
        pos = span.lo
        for j, item in enumerate(lane):
            t = item.get("text")
            frame = item.get("box")
            if not t or not usable(frame):
                continue
            lo = src.text.find(t)
            if lo < 0 or lo >= span.hi or lo + len(t) <= pos:
                continue
            if src.text.find(t, lo + 1) >= 0:
                continue
            if lo > pos and src.text[pos:lo].strip():
                return
            a = max(lo, pos)
            b = min(lo + len(t), span.hi)
            if a >= b:
                continue
            s = Source(
                src.page,
                src.uid,
                src.channel,
                t,
                unit(frame, w, h),
                item.get("role") or item.get("cat") or src.role,
                part=item.get("part", j),
                before=lane[j - 1].get("text") or "" if j else src.before,
                after=lane[j + 1].get("text") or "" if j + 1 < len(lane) else src.after,
            )
            result.append(s.span(a - lo, b - lo))
            pos = b
            if pos >= span.hi:
                return result
        if result and not src.text[pos : span.hi].strip():
            return result

    def physical(self, g):
        for c in g.choices:
            if not c.spans:
                continue
            pieces = []
            for span in c.spans:
                members = self.refine(span)
                if members:
                    pieces.extend(members)
                else:
                    pieces.append(span)
            # Prefer a verified physical part as the first witness for the same block.
            if pieces[0].src.part < 0 and pieces[0].src.channel in CHANNELS:
                for j, s in enumerate(pieces[1:], 1):
                    if s.src.uid == pieces[0].src.uid and s.src.part >= 0:
                        pieces.insert(0, pieces.pop(j))
                        break
            c.spans = pieces

    def peers(self, b):
        return self.votes.get(b.uid, {}).values()

    def sources(self, p):
        return self.by_page.get(p, ()) + self.rows.get(p, ()) if p in self.rows else ()

    def anchor(self, q, text="", p=None):
        if not isinstance(q, dict):
            q = {}
        conf = q.get("confidence") or {}
        uid = q.get("uid")
        if isinstance(conf, dict) and conf.get("body_uids"):
            uid = conf["body_uids"][0]
        b = self.by_uid.get(uid)
        if not b and isinstance(conf, dict):
            b = self.by_uid.get(conf.get("uid_head"))
        if b:
            return b
        pg = page_of(q) or p
        if pg not in self.by_page:
            return
        if q.get("box") and len(q["box"]) == 4:
            x, y, _, _ = unit(q["box"], *self.sizes[pg])
            near = min(self.by_page[pg], key=lambda b: abs(b.x - x) + abs(b.y - y), default=None)
            if near and abs(near.x - x) + abs(near.y - y) < 0.085:
                return near
        if text:
            k = norm(text[:40])[:17]
            if not k:
                return
            return next((b for b in self.by_page[pg] if k in norm(b.text[:190])), None)

    def byline(self, a, name, en):
        """Follow explicit proof rows and peer UIDs before trying a page-local fallback."""
        ev = a.get("evidence") or {}
        pair = (ev.get("parallel_names") or {}).get("roman" if en else "native") or {}
        translated = (ev.get("translated_signature") or {}) if en else {}
        printed = (ev.get("printed_byline") or {}) if en else {}
        row = translated.get("row") or {}
        uid = pair.get("row") or row.get("id")
        proof = self.by_row.get(uid) if isinstance(uid, str) else None
        text = norm(name)
        spans = []
        if proof and text and text in proof.key:
            spans.append(proof.find(name))
        channels = pair.get("channels") or translated.get("votes") or {}
        if isinstance(channels, dict):
            for ch, block in sorted(channels.items()):
                s = self.votes.get(block, {}).get(ch) if isinstance(block, str) else None
                if s and text and text in s.key:
                    spans.append(s.find(name))
        if spans:
            return spans[:3]
        if en:
            p = (
                pair.get("page")
                or row.get("page")
                or printed.get("page")
                or (ev.get("ink_byline") or {}).get("roman")
                or a.get("page")
            )
            b = self.anchor({}, name, p) if isinstance(p, int) else None
        else:
            b = self.anchor(a, name, 1)
        return self.locate(b, name)[:2]

    def locate(self, b, text):
        if b is None:
            return []
        if not text:
            return [b.span()]
        peers = list(self.peers(b)) or [b]
        exact = [s.find(text) for s in peers if text in s.text]
        if exact:
            return exact
        k = norm(text)
        like = [s.span() for s in peers if k and k in s.key]
        return like or [b.span()]


HEAD = re.compile(
    r"^\s*[^a-zA-Z가-힣\d]{0,12}(?:(?:국\s*문|한\s*글|영\s*문)?\s*(?:요\s*약|초\s*록)|abstract|summary)\b",
    re.I,
)
_KW_PREFIX = re.compile(r"[KkK][EeYy]|[핵주키중색]")


def finds_keyword(t, start=0):
    return _KW_PREFIX.search(t, start) and KWL.search(t, start)


KWL = re.compile(
    r"(?<![\w])(?:(?:핵심)?주\s*제\s*어|핵심(?:용)?어|키워드|중심어|주요어|색인어|주요\s*용어|key\s*[- ]?\s*words?|kyewords?(?=\s*[:：])|key\s*terms?)\b",
    re.I,
)
