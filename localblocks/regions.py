"""Infer a local print block from the current page, independently of any field value."""

import re
from dataclasses import dataclass
from functools import cached_property

from .observation import letters, overlap

FORMAT = "local-roles/2"
LABEL = re.compile(
    r"^(?:[가-힣]{0,3}(?:요약|초록)|abstract|summary|fazit|zusammenfassung|keywords|keyterms|contents|introduction|references|참고문헌|차례|목차|서론|주제어|주요어|키워드|abstracts?)$",
    re.I,
)
SUB = re.compile(r"^\s*[-－–—―─﹣:：~∼～]")
JUNK = re.compile(
    r"(?i)\b(?:ISSN|pISSN|eISSN|doi\s*[:：]|vol\.\s*\d|https?://|copyright\s*©|accepted\s*[:：]|received\s*[:：])|@"
)
UNIT = re.compile(
    r"(?i)대학교|대학원|학과|교수|연구소|연구원|대학\s*|직원|소속|강사|\b(?:university|professor|department|institute|college|school|laboratory|faculty|division|researcher|lecturer)\b"
)
UNREADABLE = re.compile(r"[\ue000-\uf8ff\ufffd\U000f0000-\U0010ffff]")
HAN = re.compile("[가-힣]")
ROM = re.compile("[A-Za-zÀ-ž]")
MARK = re.compile(r"[†‡＊*※]+|(?:\d{1,2}[)）]){1,5}|\d{1,2}")
SIGN = re.compile(r"[†‡＊*]+|\d+\)")
CAPTION = re.compile(
    r"(?i)^(?:\W*(?:table|fig(?:ure)?|표|그림)\s*\d|(?:key\s*words?|abstract|summary|주제어|키워드|국문초록)\s*[:：])"
)


def heading_key(text):
    """Modifier-letter apostrophes can denote quotation marks in headings.
    This projection localizes occurrences, without changing the output spelling.
    """
    return letters((text or "").replace("ʻ","'").replace("ʼ","'"))

def heading_votes(row,blocks):
    proof=row["proof"]
    if not proof or len(proof)>=3 or not re.search("[ʻʼ]",row["text"]):return proof
    expected=heading_key(row["text"])
    if len(expected)<8:return proof
    result=dict(proof)
    for uid in sorted({s["uid"] for s in proof.values()}):
        block=blocks[uid]
        if block["kind"]not in ("Title","Section-header"):continue
        for ch,text in block["votes"]:
            if ch in result:continue
            items=block.get("parts",{}).get(ch)or[dict(text=text,box=block["box"],part=0,role=block["kind"])]
            for v in items:
                quality=overlap(row["core"],v["box"])
                if quality<0.65 or heading_key(v["text"]).count(expected)!=1:continue
                result[ch]=dict(uid=uid,part=v["part"],cat=v["role"]or"",cover=round(quality,3),
                       member_box=v["box"],whole=False,unified_box=block["box"],
                       unified_cover=round(overlap(row["core"],block["box"]),3),comparison="quotation")
                break
    return result

def language(s):
    hangul, latin = len(HAN.findall(s)), len(ROM.findall(s))
    if hangul >= 2 and 4 * hangul >= latin:
        return "ko"
    if 0<hangul<=4 and latin>=16 and not HAN.search(re.sub(r"""['‘"“][^'’"”]{1,14}['’"”]""","",s)):
        return "lat"
    return "lat" if latin >= 3 and not hangul else ""


def flatten(v):
    return " ".join(v.split())


def short_name(t):
    bare = re.sub(r"\d+[)）]?|[＊*†‡.]", "", t).strip()
    if re.match(r"^(?:[가-힣]\s*){2,5}(?:$|[,·⋅·(（|])", bare):
        return True
    if not re.search("[a-zA-Z]", bare) or UNIT.search(bare):
        return False
    parts = re.findall(r"[A-Za-zÀ-ž'’]+", re.sub(r"(?<=\s)ž(?=\s)","·",bare))
    return 2 <= len(parts) <= 6 and all(
        w[0].isupper() or "-" + w in bare or len(w) == 1 for w in parts
    )


class Line:
    def __init__(self, obs, page, blocks):
        self.original = obs
        self.page = page
        self.id = obs["id"]
        self.x, self.top, self.end, self.bottom = obs["core"]
        self.y, self.pt = obs["y"], obs["pt"]
        self.mid = (self.x + self.end) / 2
        self.raw = obs["text"]
        self.proof = heading_votes(obs,blocks)
        self.head = sum(p["cat"] in ("Section-header", "Title") for p in self.proof.values())
        self.margin = sum(
            p["cat"] in ("Page-header", "Page-footer", "Page-number", "Footnote")
            for p in self.proof.values()
        )
        self.attachments = []
        self.marked=self.raw
        if len(obs.get("satellites",[]))==1:
            self.attachments.extend(obs["satellites"])
            self.marked+=obs["satellites"][0]["text"]
        self.join_previous = False
        self.value = self.read(blocks)
        self.key = letters(self.value)
        self.lang = language(self.value)
        self.label = bool(LABEL.fullmatch(self.key))

    def read(self, blocks):
        spans = self.original["spans"]
        if not spans:
            return flatten(self.raw)
        parts = []
        for x in spans:
            t = x["text"].strip()
            # Some PDF producers append an internal cross-reference number
            # after a visible star. The number is set on the baseline at <1 pt.
            # Require the full visible row in independent OCR readings.
            if (
                x is spans[-1]
                and x["pt"] < min(1.5, 0.16 * self.pt)
                and re.fullmatch(r"\d{1,3}[)）]", t)
                and parts
                and parts[-1].rstrip().endswith(("*", "＊", "†", "‡"))
            ):
                visible = letters("".join(parts))
                agrees = sorted({
                    channel for k, unit in self.proof.items()
                    for channel, text in blocks[unit["uid"]]["votes"]
                    if k == channel and any(letters(line).endswith(visible) for line in text.splitlines())
                })
                if len(agrees) >= 2 and len(visible) >= 2:
                    self.attachments.append(dict(kind="link_index", text=t, box=x["box"], votes=agrees))
                    continue
            if (
                t
                and x["pt"] < 0.86 * self.pt
                and self.y - x["y"] > 0.12 * self.pt
                and MARK.fullmatch(t)
            ):
                if t[-1:] in ("）", ")", "*", "†", "‡", "＊", "※") or (
                    t.isdigit() and SIGN.search(self.raw)
                ):
                    self.attachments.append(dict(kind="note", text=t, box=x["box"]))
                    continue
            parts.append(x["text"])
        return flatten("".join(parts))

    def evidence(self):
        return dict(
            id=self.id,
            page=self.page,
            text=self.raw,
            box=self.original["box"],
            pt=self.pt,
            y=self.y,
            channels=self.proof,
            marks=self.attachments,
        )

    @cached_property
    def bad(self):
        return (
            self.label
            or self.margin >= 2
            or bool(JUNK.search(self.value) or CAPTION.search(self.value))
        )

    @cached_property
    def links(self):
        return {(ch, item["uid"], item["part"]) for ch, item in self.proof.items()}

    def shares_column(self, other):
        return min(self.end, other.end) - max(self.x, other.x) > 0.20 * min(
            self.end - self.x, other.end - other.x
        )

    def aligned(self, other):
        return min(
            abs(self.x - other.x), abs(self.end - other.end), abs(self.mid - other.mid)
        ) < 1.7 * max(self.pt, other.pt)


class Page:
    def __init__(self, raw):
        self.number = raw["page"]
        self.width = raw["width"]
        self.height = raw["height"]
        self.frame = raw["frame"]
        self.rotation = raw["rotation"]
        self.blocks = {b["uid"]: b for b in raw["blocks"]}
        self.lines = sorted(
            (Line(x, self.number, self.blocks) for x in raw["rows"]), key=lambda x: (x.y, x.x, x.id)
        )
        for first, last in zip(self.lines,self.lines[1:]):
            self.link_fragment(first,last)
        # Only ignore a vertical offset when looking in the current column.
        self.active = [
            x
            for x in self.lines
            if x.join_previous or len(x.key) >= 2 and not (x.key.isdecimal() and not re.fullmatch(r"(19|20)\d\d", x.key))
        ]

    def link_fragment(self, first, last):
        """A final syllable can occupy an entire physical line. It must be the
        last character in the larger OCR members that also cover its predecessor."""
        if not (HAN.fullmatch(last.value) and first.head >= 2 and len(first.key) >= 5
            and first.original["font"]==last.original["font"] and first.pt==last.pt
            and 0.8*first.pt < last.y-first.y < 2.2*first.pt and first.aligned(last)):
            return
        proof={}
        for name,pr in first.proof.items():
            if pr["cat"] not in ("Section-header","Title"):continue
            cover=overlap(last.original["core"],pr["member_box"])
            if cover<0.55:continue
            votes=self.blocks[pr["uid"]]["votes"]
            if not any(ch==name and letters(t).endswith(first.key+last.key) for ch,t in votes):
                continue
            proof[name]=dict(pr,cover=round(cover,3),whole=True,
                unified_cover=round(overlap(last.original["core"],pr["unified_box"]),3),continued_from=first.id)
        if len(proof)>=2:
            last.proof=proof
            last.head=len(proof)
            last.lang=first.lang
            last.join_previous=True

    def near(self, rows, direction=1):
        last = rows[-1]
        src = self.active if direction == 1 else reversed(self.active)
        return next(
            (s for s in src if (s.y - last.y) * direction > 0.55 * last.pt and last.shares_column(s)),
            None,
        )

    def coordinate(self, rows):
        geom = [r.original["box"] for r in rows]
        return [
            round(
                fn(b[i] for b in geom) * self.frame[i % 2] / (self.height if i % 2 else self.width), 2
            )
            for i, fn in enumerate((min, min, max, max))
        ]

    def witness_text(self, line):
        # For uncertain encoded delimiters retain a complete one-to-one OCR reading only.
        v = line.value
        if re.search(r"[\x00-\x08\x0b-\x1f]",v) and len(line.proof)>=2:
            candidate=re.sub(r"[\x00-\x08\x0b-\x1f]","",v)
            if letters(candidate)==line.key:v=candidate
        if not UNREADABLE.search(v):
            return v
        seen = {}
        # One OCR group can span several printed lines. Recover *only*
        # unencoded delimiters between identical, full literal fragments.
        recovering=None
        if UNREADABLE.search(v) and len(line.key)>=9 and len(UNREADABLE.findall(v))<=4:
            chunks=UNREADABLE.split(re.sub(r"\s","",v))
            recovering=re.compile(r"([^\w\s\ufffd])".join(map(re.escape,chunks)))
        for name, pr in sorted(line.proof.items()):
            b = self.blocks[pr["uid"]]
            for ch, t in b["votes"]:
                if ch != name:
                    continue
                if recovering:
                    matches=list(recovering.finditer(re.sub(r"\s","",t)))
                    if len(matches)==1:
                        repl=iter(matches[0].groups())
                        candidate=UNREADABLE.sub(lambda m:next(repl),v)
                        if letters(candidate)==line.key and not UNREADABLE.search(candidate):
                            seen[ch]=candidate
                for row in t.splitlines():
                    row = flatten(row.strip().rstrip("*＊†‡"))
                    if letters(row) == line.key and not UNREADABLE.search(row) and not re.search(r"[\x00-\x08\x0b-\x1f]",row):
                        seen[ch] = row
        for choice in sorted(seen.values(),key=lambda s:(-len(s),s)):
            supporters=sorted(k for k,v in seen.items()if re.sub(r"\s","",v)==re.sub(r"\s","",choice))
            if len(supporters)>=2:
                line.attachments.append(dict(kind="ocr_glyphs",text=choice,votes=supporters))
                return choice
        if "\ufffd" in v:
            candidate = flatten(v.replace("\ufffd", " "))
            ok = set()
            for pr in line.proof.values():
                for ch, t in self.blocks[pr["uid"]]["votes"]:
                    if candidate in flatten(t):
                        ok.add(ch)
            if len(ok) >= 2:
                return candidate
        return v


@dataclass(frozen=True)
class Frame:
    page: Page
    rows: tuple
    previous: Line | None
    following: Line
    credit: tuple
    edges: tuple
    value: str
    boundary: str

    @property
    def ids(self):
        return tuple(x.id for x in self.rows)

    @property
    def channels(self):
        return sorted(set.intersection(*(set(x.proof) for x in self.rows)))

    @property
    def lang(self):
        return language(self.value)

    def evidence(self):
        def evidence(x):
            return x.evidence() if x else None

        return dict(
            page=self.page.number,
            frame=self.page.frame,
            rows=[evidence(r) for r in self.rows],
            prior=evidence(self.previous),
            next=evidence(self.following),
            edges=self.edges,
            boundary=self.boundary,
            channels=self.channels,
            value=self.value,
            box=self.page.coordinate(self.rows),
        )


def connection(first, above, nxt):
    if nxt.bad or len(nxt.proof) < 2 or nxt.key.isnumeric():
        return
    if first.lang and nxt.lang and first.lang != nxt.lang:
        return
    if not (above.aligned(nxt) or first.aligned(nxt)):
        return
    ratio = nxt.pt / first.pt
    gap = (nxt.y - above.y) / above.pt
    if not 0.6 < gap < 2.6 or not 0.56 <= ratio <= 1.12:
        return
    tie = len(nxt.links & above.links)
    if SUB.match(nxt.value) or above.value.endswith((":", "：")):
        if len(nxt.key) >= 4:
            return "subtitle"
    if len(nxt.attachments)>=2 and not nxt.head and re.search(r"[·⋅ㆍ∙•]",nxt.raw):
        return
    if (
        SIGN.search(nxt.raw)
        and short_name(nxt.value)
        and not (nxt.head and abs(nxt.pt - above.pt) < 0.04 * above.pt and (
            gap < 1.85 or gap<2.25 and nxt.head>=2 and len(nxt.key)>=5 and tie>=2))
    ):
        return
    if nxt.head and (
        abs(nxt.pt - above.pt) < 0.07 * above.pt or tie >= 2 or nxt.head >= 2 and ratio >= 0.78
    ):
        return "heading"
    if abs(nxt.pt - above.pt) < 0.04 * above.pt and (SUB.match(above.value) or tie >= 2):
        return "continuation"


def frames(page):
    if page.rotation:
        return
    used = set()
    for line in page.active:
        if line.id in used or len(line.proof) < 2 or line.bad:
            continue
        if not line.head and not (page.number<=2 and line.lang=="lat" and len(line.key)>=15):
            continue
        if (
            len(line.key) < 5
            or not line.lang
            or SUB.match(line.value)
            or not 0.04 < line.y / page.height < 0.61
        ):
            continue
        prev = page.near([line], -1)
        if not line.head and not (prev and prev.head>=2 and prev.lang=="ko" and not prev.bad
            and prev.pt>line.pt and line.pt>0.6*prev.pt and 0.65< (line.y-prev.y)/prev.pt <2.5):
            continue
        if prev and not prev.bad and prev.head and connection(prev, prev, line):
            continue
        rows = [line]
        edges = []
        while len(rows) <= 8:
            nxt = page.near(rows)
            if nxt is None:
                break
            role = connection(line, rows[-1], nxt)
            if not role:
                break
            rows.append(nxt)
            edges.append(role)
        # A short last title line need not overlap a right-aligned byline.
        # Chapter prose in another lane is not evidence for that author.
        off=next((x for x in page.active if x.y-rows[-1].y>0.55*rows[-1].pt),None)
        if (off and (not nxt or off.y<nxt.y) and not off.head and not off.bad
            and len(off.proof)>=2 and short_name(off.value)
            and off.pt<0.88*line.pt and off.y-rows[-1].y<3.6*rows[-1].pt
            and not any(abs(x.y-off.y)<0.4*off.pt and x is not off and len(x.key)>24 for x in page.lines)):
            nxt=off
        if nxt is None or len(rows) > 8:
            continue
        val = flatten("".join(("" if r.join_previous else " ")+page.witness_text(r) for r in rows))
        if (
            len(letters(val)) < 7
            or len(val) > 420
            or UNREADABLE.search(val)
            or re.search(r"[\x00-\x08\x0b-\x1f]", val)
            or any(JUNK.search(v.value) for v in rows)
            or val.endswith((":", "：", ","))
        ):
            continue
        after = [r for r in page.lines if r.y - rows[-1].y > 0.54 * rows[-1].pt][:10]
        credit = []
        for c in after:
            if c.label or c.bad or (len(c.key) > 52 and not UNIT.search(c.value)):
                break
            credit.append(c)
        bound = ""
        if short_name(nxt.value) or SIGN.search(nxt.raw) and len(nxt.key) < 60:
            bound = "credit"
        elif nxt.label:
            bound = "section"
        elif nxt.lang and line.lang != nxt.lang and nxt.head:
            bound = "parallel"
        elif nxt.pt < 0.90 * line.pt and any(UNIT.search(c.value) for c in credit):
            bound = "affiliation"
        if not bound:
            continue
        used.update(r.id for r in rows)
        yield Frame(page, tuple(rows), prev, nxt, tuple(credit), tuple(edges), val, bound)


def index_document(doc):
    """Reusable views, exclusively owned by this call. Never attach objects to the input."""
    return dict(doc, _parsed={})


def page_view(doc, n):
    key = str(n)
    cache = doc.get("_parsed")
    if cache is None:
        return Page(doc["pages"][key])
    if key not in cache:
        cache[key] = Page(doc["pages"][key])
    return cache[key]


def read_frames(doc):
    out = []
    for n in sorted(map(int, doc["pages"])):
        page = page_view(doc, n)
        out.extend(frames(page))
    return out
