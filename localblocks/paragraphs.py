"""Identify a run of printed lines between two independently located roles."""

import re
from copy import deepcopy
from dataclasses import dataclass

from .anchors import locate
from .regions import JUNK, UNIT, UNREADABLE, Page, flatten, language, letters, page_view

KEY = re.compile(r"^\W{0,6}key[\s-]*words?\b", re.I)
END = re.compile(r"""[.!?][\]'")’”]*$""")


def compact(s):
    return flatten(re.sub("[\u200b-\u200f\x00-\x08\x0b-\x1f]", "", s))


@dataclass
class Band:
    page: Page
    rows: list

    @property
    def y(self):
        return self.rows[0].y

    @property
    def text(self):
        return compact(" ".join(r.raw for r in self.rows))

    @property
    def key(self):
        return letters(self.text)

    @property
    def pt(self):
        return max(r.pt for r in self.rows)

    @property
    def margin(self):
        return all(r.margin >= 2 for r in self.rows) or (
            (self.y < 0.145 * self.page.height or self.y > 0.845 * self.page.height)
            and (
                self.key.isdecimal()
                or re.search("[가-힣]", self.text)
                and re.search(r"\d", self.text)
            )
        )

    def narrative(self):
        return (
            len(self.key) >= 25
            and len(re.findall(r"\b[a-z]{2,}", self.text)) >= 4
            and not JUNK.search(self.text)
            and not self.margin
        )

    def evidence(self):
        return dict(
            page=self.page.number,
            text=self.text,
            ids=[r.id for r in self.rows],
            box=self.page.coordinate(self.rows),
            points=self.pt,
        )

    @property
    def supported(self):
        return sum(len(letters(r.raw)) for r in self.rows if len(r.proof) >= 2) >= 0.90 * len(
            self.key
        )


def bands(p):
    out = []
    for r in p.lines:
        if not out or abs(r.y - out[-1].y) > 0.22 * min(r.pt, out[-1].pt):
            out.append(Band(p, []))
        out[-1].rows.append(r)
    for b in out:
        b.rows.sort(key=lambda v: v.x)
    return out


def footer(doc, item):
    """Delete only a complete running footer with verified adjacent pages on BOTH sides."""
    value = item.get("value") or ""
    if not re.search("[가-힣]", value):
        return
    lines = value.splitlines(keepends=True)
    suspects = []
    for i, line in enumerate(lines[1:-1], 1):
        if re.search("[가-힣]", line) and re.search(r"\d+", line):
            suspects.append(i)
    if len(suspects) != 1:
        return
    i = suspects[0]
    for n, raw in doc["pages"].items():
        following = doc["pages"].get(str(int(n) + 1))
        if not following or raw["rotation"] or following["rotation"]:
            continue
        if not raw["rows"] or letters(raw["rows"][-1]["text"]) != letters(lines[i]):
            continue
        p, q = page_view(doc, n), page_view(doc, int(n) + 1)
        left = bands(p)
        right = bands(q)
        if len(left) < 2 or not right:
            continue
        last, foot = left[-2:]
        nxt = next((x for x in right if not x.margin), None)
        if (
            not foot.margin
            or foot.y - last.y < 2 * last.pt
            or not nxt
            or not last.supported
            or not nxt.supported
        ):
            continue
        if min(len(last.key), len(nxt.key)) < 13:
            continue
        if not letters("".join(lines[:i])).endswith(last.key):
            continue
        if not letters("".join(lines[i + 1 :])).startswith(nxt.key):
            continue
        return "".join(lines[:i] + lines[i + 1 :]), dict(
            page=p.number,
            rows=[r.evidence() for x in (last, foot, nxt) for r in x.rows],
            removed=foot.evidence(),
            left=last.evidence(),
            right=nxt.evidence(),
        )


def keyword_boundary(seq, keys):
    hits = []
    for i, b in enumerate(seq):
        if not KEY.match(b.text) or not b.supported:
            continue
        first = letters(keys[0]) if keys else ""
        if len(first) < 3:
            continue
        at = i
        if (
            i > 0
            and seq[i - 1].page is b.page
            and b.y - seq[i - 1].y < 1.35 * b.pt
            and first in seq[i - 1].key
            and seq[i - 1].rows[0].x > b.rows[-1].end
        ):
            at -= 1
        segment = "".join(t.key for t in seq[at : i + 5] if t.page is b.page)
        if first in segment:
            hits.append((at, b))
    return hits[0] if len(hits) == 1 else None


def start_mark(p, item):
    """Prove title location before inferring the role of the first paragraph."""
    rows = locate(p, item.get("value"))
    if rows:
        return rows, False
    if item.get("value"):
        return
    if not p.active:
        return
    x = p.active[0]
    y = p.near([x])
    if (
        not y
        or x.bad
        or x.lang != "lat"
        or not x.head
        or len(x.key) < 30
        or x.y > 0.28 * p.height
        or len(x.proof) < 2
        or (y.y - x.y) < 2.8 * x.pt
        or x.pt < y.pt * 0.96
        or UNREADABLE.search(x.value)
        or x.value.endswith((".", ":", ","))
    ):
        return
    return (x,), True


def paragraph(doc, base):
    item = base.get("title_en") or {}
    keys = base.get("keywords_en") or []
    if not keys:
        return
    candidates = []
    for sn in sorted(map(int, doc["pages"])):
        if sn <= doc["count"] // 2 or sn != item.get("page") and item.get("value"):
            continue
        p = page_view(doc, sn)
        if p.rotation:
            continue
        seed = start_mark(p, item)
        if not seed:
            continue
        rows, infer = seed
        seq = [x for x in bands(p) if x.y > rows[-1].y + 0.52 * rows[-1].pt]
        for n in range(sn + 1, min(sn + 3, doc["count"] + 1)):
            next_page = doc["pages"].get(str(n))
            if not next_page or next_page["rotation"]:
                break
            seq.extend(bands(page_view(doc, n)))
        tail = keyword_boundary(seq, keys)
        if not tail:
            continue
        end, closing = tail
        starts = [
            i
            for i, b in enumerate(seq[: min(end - 1, 14)])
            if b.page is p
            and b.narrative()
            and b.supported
            and not UNIT.search(b.text)
            and b.text[0].isupper()
            and seq[i + 1].narrative()
        ]
        if not starts:
            continue
        start = starts[0]
        head = seq[:start]
        if infer and head:
            continue
        if not infer and not head:
            continue
        if head and not (
            head[-1].key in ("abstract", "summary")
            or head[-1].pt > seq[start].pt
            or seq[start].y - head[-1].y > 2.25 * seq[start].pt
        ):
            continue
        if any(x.narrative() and not UNIT.search(x.text) for x in head):
            continue
        body = [b for b in seq[start:end] if not b.margin]
        if len(body) < 5 or not END.search(body[-1].text):
            continue
        if any(
            x.page is y.page and not 0.60 < (y.y - x.y) / x.pt < 2.65 for x, y in zip(body, body[1:])
        ):
            continue
        if any(not b.supported or not 0.85 < b.pt / body[0].pt < 1.16 for b in body):
            continue
        value = compact(" ".join(x.text for x in body))
        if (
            len(value) < 250
            or len(value) > 12000
            or JUNK.search(value)
            or UNREADABLE.search(value)
            or language(value) != "lat"
            or KEY.search(value)
        ):
            continue
        # Require a single physical reading order, including the last line before each break.
        if [sn + n for n in range(closing.page.number - sn + 1)] != sorted(
            {b.page.number for b in body}
        ):
            continue
        proof = [r for b in body for r in b.rows]
        channels = sorted(set.intersection(*(set(r.proof) for r in proof if len(r.key) > 1)))
        if len(channels) < 2:
            continue
        ev = dict(
            page=sn,
            rows=[x.evidence() for x in proof],
            title=[r.evidence() for r in rows],
            prelude=[b.evidence() for b in head],
            stop=closing.evidence(),
            channels=channels,
        )
        box = p.coordinate([r for r in proof if r.page == sn])
        after = dict(
            value=value,
            page=sn,
            box=box,
            from_tail=True,
            confidence=dict(source="local_paragraph", level="high" if len(channels) >= 3 else "mid"),
            evidence=dict(channels=channels, rows=[r.id for r in proof], stop=ev["stop"]["ids"]),
        )
        candidates.append((after, ev, rows if infer else ()))
    return candidates[0] if len(candidates) == 1 else None


def changes(doc, base):
    current = base.get("abstract_en") or {}
    if current.get("value"):
        revised = footer(doc, current)
        if not revised:
            return {}
        value, ev = revised
        new = deepcopy(current)
        new["value"] = value
        new.setdefault("evidence", {})["footer_removed"] = ev["removed"]
        reason = "page_seam"
    else:
        response = paragraph(doc, base)
        if not response:
            return {}
        new, ev, opening = response
        reason = "closed_paragraph"
    result = {
        "abstract_en": dict(before=current, after=new, reason=reason, evidence=ev, switch="paragraph")
    }
    if not current.get("value") and opening:
        page = page_view(doc, ev["page"])
        r = opening[0]
        conf = dict(level="high" if len(r.proof) >= 3 else "mid", source="heading_before_paragraph")
        value = dict(
            value=r.value,
            page=page.number,
            box=page.coordinate(opening),
            uid=None,
            confidence=conf,
            evidence=dict(rows=[r.id], channels=sorted(r.proof)),
        )
        result["title_en"] = dict(
            before=base.get("title_en"),
            after=value,
            reason="heading_before_paragraph",
            evidence=dict(page=page.number, rows=ev["title"], next=ev["rows"][0], stop=ev["stop"]),
            switch="paragraph",
        )
    return result
