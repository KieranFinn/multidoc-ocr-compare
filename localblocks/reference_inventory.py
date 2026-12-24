"""Read *physical* bibliography rows independently of the initial entry filter.

The OCR aligner can concatenate blocks on opposite sides of a page turn.
Use the original member boxes, not the bounding rectangle of that union.
A page is only opened within a bounded distance of a known reference list.
"""

from __future__ import annotations

import itertools
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from layoutx.reference_roles import compact, heading
from metapy.reference_text import reference_text

YEAR = re.compile(r"(?<!\d)(?:1[789]|20)\d{2}(?!\d)")
LINK = re.compile(r"https?://|www\.", re.IGNORECASE)
BULLET = re.compile(r"^\s*[●•‣◆▪○◦▸▶■]\s*")
STOP = re.compile(
    r"^(?:abstracts?|englishabstract|국문초록|영문초록|부록\d*|appendix[a-z0-9]?|"
    r"저자소개|저자정보|authors?information|abouttheauthors?|authorbiographies|필자소개|국문요약|연구자소개|저자약력|acknowledg(?:e)?ments?)$",
    re.IGNORECASE,
)
NOTICE = re.compile(
    r"^(?:(?:최초|수정|논문|원고|최종){0,2}(?:투고|접수|심사완료|게재결정|게재확정|심사일|"
    r"게재승인)(?:일자?|일시)?\d{4}|(?:received|revised|accepted)(?:\d{1,4}|"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\d)|\d차(?:원고|논문)접수\d|keywords|주제어|핵심어|"
    r"(?:국한문|국문|한글|한문|한국어|국내)?참고문헌의?영문(?:표기|번역)|"
    r"englishtranslation(?:romanization|ofreferences)|romanizationofreferences|"
    r"관심분야|관심연구분야|저자약력|저자소개|필자소개|연구분야|저자프로필|저자정보|"
    r"(?:이|본)(?:연구|논문|글)(?:에서|는|의목적)|(?:국문|한국어|한글|영문)?초록(?:$|[가-힣a-z])|"
    r"(?:this|thepresent)(?:paper|study|article|research)"
    r"(?:was|is|aims|examines)|thepurposeofthis(?:study|research|paper)|manuscript(?:received|[a-z]{3}\d))"
)
CONTROL = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\ufeff]")
MARK = re.compile(r"^[\s*●•◆▪○◦▶■-]+")
CONTENT = {"Text", "List-item", "Section-header", "List", "Reference"}
# Tables of canonical texts use a volume and a distinct catalogue number
# for every translation. Other tables in the paper remain excluded.
CANON_CODE = re.compile(r"\b[A-Z]{1,3}\s*\d{1,3}\s*[,，]\s*No\.\s*\d{2,6}[a-z]?\b")
CANON_ROW = re.compile(
    r"^([一-鿿豈-﫿]{2,48})\s+(" + CANON_CODE.pattern + r")\s*(?:[\[〔(][^\[\]()〔〕]{2,72}[\]〕)])?[.]?$"
)


def clean(text):
    return CONTROL.sub("", reference_text(text or "")).strip()


def key(text):
    return compact(reference_text(text or ""))


def ref_heading(text):
    return (
        heading(text)
        or len(text) < 38
        and bool(
            re.fullmatch(
                r"(?:[ⅰ-ⅹivx0-9]{0,5})(?:参考文献|參考文獻|참고문헌(?:및자료)?|참고문헌목록|참고자료|인용문헌|"
                r"참고문헌references|references?|bibliography|참고문헌및사이트)",
                key(text),
            )
        )
    )


def region(rows, page, count):
    pages = [r.get("page") for r in rows]
    if not pages or not all(isinstance(p, int) and 0 < p <= count for p in pages):
        return []
    first, last = min(pages), max(pages)
    if all(r.get("style") == "footnote" for r in rows):
        for p in range(count, max(0, count - 9), -1):
            if any(
                u.get("type") == "Section-header" and ref_heading(u.get("main_text") or "")
                for u in page(p).get("unified", ())
            ):
                return range(p, min(p + 1, count) + 1)
        return []
    # First multilingual sections may have been skipped by the year-density
    # heuristic. Look back from the first real anchor to the nearest heading.
    for p in range(first, max(0, first - 9), -1):
        units = page(p).get("unified") or ()
        if any(ref_heading((u.get("main_text") or "").partition("\n")[0]) for u in units):
            return range(p, min(count, last + 4) + 1)
    return range(first, min(count, last + 2) + 1)


@dataclass
class Line:
    p: int
    x: float
    y: float
    r: float
    b: float
    text: str
    col: int = 0


@dataclass
class Entry:
    lines: list[Line]
    uid: str = ""
    box: list = field(default_factory=list)
    channels: list = field(default_factory=list)
    raw: str = ""
    token: str = ""
    kind: str = ""
    printed: bool = True
    tag: str = ""
    standalone: list = field(default_factory=list)
    alternatives: dict = field(default_factory=dict)
    fragments: list[int] = field(default_factory=list)

    @property
    def start(self):
        return self.lines[0]

    @property
    def page(self):
        return self.start.p

    @property
    def rank(self):
        return self.page, self.start.col, self.start.y


def _band(parts):
    first = parts[0]
    return Line(
        first.p,
        first.x,
        first.y,
        max(x.r for x in parts),
        max(x.b for x in parts),
        " ".join(x.text for x in parts),
        first.col,
    )


def _columns(parts):
    # Reject a full-width multi-line list as a two-column page, even if a
    # handful of lines finish early. A long line crossing the gutter is a
    # strong counterexample.
    inner = [x for x in parts if 0.1 < x.y < 0.9]
    left = sum(x.x < 0.35 and 0.25 < x.r < 0.518 for x in inner)
    right = sum(0.46 < x.x < 0.76 and x.r > 0.68 for x in inner)
    across = sum(x.x < 0.37 and x.r > 0.63 for x in inner)
    if min(left, right) >= 3 and across <= 1:
        return min(x.x for x in inner if 0.46 < x.x < 0.76 and x.r > 0.68) - 0.015
    return 1.0


def sheet(pg, p, view):
    if pg.rotation or pg.rect.width <= 0 or pg.rect.height <= 0:
        return []
    w, h = pg.rect.width, pg.rect.height
    margin = [
        (u["box"][1] / view["h"], u["box"][3] / view["h"], key(u.get("main_text")))
        for u in view["unified"]
        if u.get("type") in {"Page-number", "Page-header", "Page-footer"} and u.get("box")
    ]
    parts = []
    for block in pg.get_text("dict", flags=0)["blocks"]:
        for line in block.get("lines", ()):
            x, y, r, b = line["bbox"]
            # A misplaced middle dot may have the baseline of the previous
            # heading. Use text-bearing spans for an abnormally tall line
            # so that two physical rows do not collapse into one band.
            if b - y > 0.045 * h:
                spans = [s["bbox"] for s in line["spans"] if s.get("bbox") and key(s["text"])]
                if spans and min(q[1] for q in spans) - y > 0.009 * h:
                    y = min(q[1] for q in spans)
            text = clean("".join(s["text"] for s in line["spans"]))
            if not text or y < 0.036 * h or b > 0.966 * h:
                continue
            token = key(text)
            if not token and not BULLET.match(text):
                continue
            if token in {"wwwkcigokr", "kcigokr"} or (
                text.isdigit() and len(text) <= 4 and (y < 0.14 * h or b > 0.84 * h)
            ):
                continue
            if (
                (y < 0.145 * h or b > 0.845 * h)
                and not ref_heading(text)
                and not STOP.fullmatch(token)
                and any(
                    top - 0.006 <= (y + b) / (2 * h) <= bot + 0.006
                    and label
                    and (
                        token in label
                        or label in token
                        and len(label) >= 6
                        or len(token) >= 5
                        and SequenceMatcher(None, label, token).ratio() >= 0.80
                    )
                    for top, bot, label in margin
                )
            ):
                continue
            parts.append(Line(p, x / w, y / h, r / w, b / h, text))
    gutter = _columns(parts)
    for line in parts:
        line.col = int(line.x >= gutter)
    bands = []
    for line in sorted(parts, key=lambda a: (a.col, a.y, a.x)):
        if (
            not bands
            or line.col != bands[-1][0].col
            or line.y - bands[-1][0].y > 0.004
            or line.x <= bands[-1][-1].x + 0.002
            and line.y - bands[-1][0].y > 0.001
        ):
            bands.append([])
        bands[-1].append(line)
    result = []
    for band in bands:
        band.sort(key=lambda a: a.x)
        # A name and an adjacent URL may occupy separate table columns.
        # Require the URL at the start of the right cell on the same row.
        wide = any(right.x - left.r > 0.085 for left, right in itertools.pairwise(band))
        if wide and not (
            len(band) == 2
            and abs(band[0].y - band[1].y) < 0.002
            and len(band[0].text) <= 65
            and (LINK.match(band[1].text) or CANON_CODE.match(band[1].text))
            and not LINK.search(band[0].text)
        ):
            continue
        result.append(_band(band))
    return result


def _edges(lines):
    """Locate the two indentation levels. Page margins often alternate."""
    xs = sorted(l.x for l in lines if key(l.text) and 0.04 < l.x < 0.8)
    groups = []
    for x in xs:
        if not groups or x - groups[-1][0] > 0.0055:
            groups.append([])
        groups[-1].append(x)
    peaks = [(a[len(a) // 2], len(a)) for a in groups if len(a) >= 2]
    if not peaks:
        return None, None
    # Ignore sparse running heads to the left of the actual text.
    best = max(c for x, c in peaks)
    left = next(x for x, c in peaks if c >= min(3, best) or c >= best / 5)
    second = [(n, x) for x, n in peaks if 0.008 < x - left < 0.145]
    return left, max(second)[1] if second else None


def _subheading(text, labels):
    if len(text) > 54 or YEAR.search(text) or LINK.search(text) or "『" in text:
        return False
    token = key(text)
    return token in labels or bool(
        re.fullmatch(
            r"\d{0,2}(?:(?:국내|국외|외국|한국어|중국어|영어|일본어|영문|한글|동양|서양)"
            r"(?:문헌|논문|자료)|사료|원전|신문기사|판례|기타|단행본|전자자료|"
            r"(?:인터넷|온라인|웹|기타|참고|기본|연구|영상|신문|법령)자료|"
            r"저서및논문|단행본및논문|학술지논문|웹사이트|법령|국제문서|대정신수대장경)",
            token,
        )
    )


def _page_units(view):
    for u in view.get("unified", ()):
        if not u.get("uid") or not u.get("box") or len(u["box"]) != 4:
            continue
        if u.get("type") in CONTENT or (
            u.get("type") == "Table" and len(set(CANON_CODE.findall(u.get("main_text") or ""))) >= 3
        ):
            yield u


def profile(text):
    if re.search(r"[\[［]\s*(?:종신|정|준|일반|우수)회원\s*[\]］]", text):
        return True
    if not BULLET.match(text):
        return False
    t = MARK.sub("", text)
    return bool(
        re.match(
            r"(?i)^(?:(?:19|20)\d\d\s*(?:년|\d{1,2}월|[:：~∼～])|"
            r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z.]*\s+\d\d\d\d\s*[-~])",
            t,
        )
        or re.search(r"~\s*현재|관심\s*분야", t)
    )


def _next_line(previous, line):
    """Some lists wrap at the left margin, with no hanging indent at all."""
    head = previous.lines[-1].text
    tail = line.text
    # Long query strings can wrap at a page boundary, even when the next
    # page uses another text margin. Only consume explicit query fragments.
    if (
        previous.lines[-1].p in (line.p, line.p - 1)
        and LINK.search(previous.start.text)
        and "?" in "".join(part.text for part in previous.lines)
        and re.match(r"^[a-zA-Z0-9_%=&.#?+/\-]{3,}$", tail)
        and "=" in tail
        and not LINK.search(tail)
        and not head.endswith((")", "）"))
    ):
        return True
    if previous.page != line.p or previous.start.col != line.col:
        return False
    if LINK.search(head) and re.search(r"[(（][^()（）]{0,22}\d{2,4}[/.-]$", head):
        return bool(re.fullmatch(r"\d{1,2}(?:[/.-]\d{1,2})?\.?\s*[)）][.。]?", tail))
    if re.fullmatch(r"(?:19|20)\d\d[)）]\.?", tail) and "(" in head and ")" not in head:
        return True
    if (
        re.match(r"^[（(](?:https?://|www\.)", tail, re.IGNORECASE)
        and not LINK.search(head)
        and re.match(r"^[“”‘’「『〈《]", previous.start.text)
        and head.endswith(("”", "“", "」", "』", "’", "〉", "》"))
    ):
        return True
    if not re.match(r"(?i)^[<(（]?(?:https?://|www\.)", tail) or LINK.search(head):
        return False
    # Repeated named site + URL pairs, or an explicit title above a URL.
    # A normal self-contained citation followed by a link is ambiguous.
    return bool(
        len(head) < 180
        and (
            re.search(
                r"(?:사이트|홈페이지|누리집|포털|웹페이지|네트워크|디지털 컬렉션|블로그|카탈로그|아카이브|"
                r"센터|웹주소|재단|자료실|도서관|"
                r"website|web site|homepage|catalogue)[ .]?$",
                head,
                re.IGNORECASE,
            )
            or head.endswith((",", "，", ":"))
            and not YEAR.search(head)
        )
    )


def _first_line_indent(lines, left, right, view, page_rows):
    """Detect first-line indentation rather than a hanging indent.

    Rely on corroborated starts in the OCR blocks, not on which margin
    has more lines. Checking every page lets the inner margin alternate.
    """
    if not right or not 0.013 <= right - left <= 0.07:
        return False
    by_margin = [[], []]
    for line in lines:
        token = key(line.text)
        if len(token) < 12:
            continue
        for i, margin in enumerate((left, right)):
            if abs(line.x - margin) <= 0.006:
                by_margin[i].append(token[:12])
    if len(by_margin[0]) < 2 or len(by_margin[1]) < 3:
        return False
    existing = {key(row.get("raw"))[:12] for row in page_rows}
    if sum(t in existing for t in by_margin[0]) >= 2:
        return False
    starts = defaultdict(set)
    for u in _page_units(view):
        for reading in u.get("readings") or ():
            ch = reading.get("ch")
            if ch:
                for line in (reading.get("text") or "").splitlines():
                    starts[key(line)[:12]].add(ch)
    counts = [sum(len(starts[t]) >= 2 for t in group) for group in by_margin]
    return counts[1] >= max(3, 4 * counts[0], 0.60 * len(by_margin[1])) and (
        sum(t in existing for t in by_margin[1]) >= 2 or counts[1] >= 5 and not counts[0]
    )


def _continued_at_margin(previous, line, left, page):
    """A detached footer can break the hand-off to the next sheet.

    Only restore a bibliographic suffix, never a generic first paragraph.
    Require optical support on both pages, even for a one-word publisher.
    """
    last = previous.lines[-1]
    if (
        last.p + 1 != line.p
        or last.b < 0.79
        or line.y > 0.17
        or line.col
        or LINK.search(previous.start.text)
        or not 0 <= line.x - left < 0.13
        or re.search(r"[.。]$", last.text.rstrip())
    ):
        return False
    journal = (
        YEAR.search(previous.start.text)
        and 0.009 < line.x - left
        and re.fullmatch(r"[가-힣]{1,5},\s*\d{1,4}(?:\(\d+\))?,\s*\d{1,6}[-–]\d{1,6}[.]", line.text)
    )
    publisher = (
        YEAR.search(previous.start.text)
        and len(previous.lines) > 1
        and abs(line.x - last.x) < 0.006
        and line.x - left > 0.01
        and re.search(r"[ /:][A-Z][a-z]{2,}$", last.text)
        and re.fullmatch(r"[A-Z][a-z]{3,17}[.]", line.text)
    )
    thesis = re.search(r"대학교\s*(?:박사|석사)학$", last.text) and re.fullmatch(
        r"위(?:청구)?논문,\s*(?:19|20)\d\d[.]?", line.text
    )
    if not (journal or publisher or thesis):
        return False
    candidate = Entry([*previous.lines, line])
    return _printed_entry(candidate, lambda p: Witnesses(page(p))) and len(candidate.channels) >= 2


def _last_indented_start(prev, lines, left, page):
    """One new entry after the carry-over can invert the estimated margin.

    Some OCR engines place the next page's first work in the preceding
    block. Recover the physical boundary only if the *complete* carry and
    the entire next work are both read independently by multiple engines.
    """
    if not prev or prev.lines[-1].p + 1 != lines[0].p or prev.lines[-1].b < 0.78 or lines[0].y > 0.21:
        return None
    starts = [i for i, l in enumerate(lines) if 0.012 <= abs(l.x - left) <= 0.082]
    if len(starts) != 1 or not 0 < starts[0] < len(lines) - 1:
        return None
    i = starts[0]
    if abs(lines[i].x - prev.start.x) > 0.008 or any(
        abs(l.x - left) > 0.008 for h, l in enumerate(lines) if h != i
    ):
        return None
    if not re.match(r"^[A-ZÀ-Þ가-힣一-鿿]", lines[i].text):
        return None
    prior = Witnesses(page(prev.page))
    current = Witnesses(page(lines[0].p))
    for group, witness in ((prev.lines + lines[:i], prior), (lines[i:], current)):
        t = "".join(key(l.text) for l in group)
        if len(t) < 32 or not any(YEAR.search(l.text) for l in group):
            return None
        anchor = witness.anchor(group[0])
        if not anchor or len({ch for ch, uid, _ in witness.lines[t] if uid == anchor[0] and ch}) < 2:
            return None
    return lines[i].x


def _running_folio(line, pdf):
    """Verify a decorated page number against the same margin on the preceding recto/verso."""
    if line.p <= 2 or (line.y < 0.89 and line.b > 0.105):
        return False
    pattern = r"(?:^(\d{1,4})\s*[∙·•|]\s*(.{8,})$|^(.{8,}?)\s*[∙·•|]\s*(\d{1,4})$)"
    m = re.fullmatch(pattern, line.text)
    if not m:
        return False
    for prev in sheet(pdf[line.p - 3], line.p - 2, {"unified": []}):
        if abs(prev.y - line.y) > 0.008 or not (q := re.fullmatch(pattern, prev.text)):
            continue
        if int(m[1] or m[4]) - int(q[1] or q[4]) == 2 and key(m[2] or m[3]) == key(q[2] or q[3]):
            return True
    return False


def segments(numbers, page, pdf, rows):
    """Split by indentation in reading order, retaining hanging page-turn lines."""
    refs = {r.get("uid") for r in rows}
    result, opened, prev, tag = [], False, None, ""
    for p in numbers:
        view = page(p)
        if not view.get("w") or not view.get("h"):
            return []
        units = list(_page_units(view))
        labels = {
            key((u.get("main_text") or "").partition("\n")[0])
            for u in units
            if u["type"] == "Section-header"
        }
        bands = [line for line in sheet(pdf[p - 1], p, view) if not _running_folio(line, pdf)]
        if not bands:
            prev = None
            continue
        cut = next((i for i, l in enumerate(bands) if ref_heading(l.text)), None)
        # An abstract heading is frequently classified as a running head.
        # When its font is missing from the PDF text layer, the OCR header
        # and a keyword line still establish a full-page boundary.
        if (
            opened
            and cut is None
            and not any(l.col for l in bands)
            and any(
                u.get("type") == "Page-header" and STOP.fullmatch(key(u.get("main_text")))
                for u in view["unified"]
            )
            and any(re.match(r"^(?:주제어|핵심어|keywords)", key(u.get("main_text"))) for u in units)
        ):
            break
        if cut is not None:
            opened = True
            prev = None
            bands = bands[cut + 1 :]
        if not opened:
            # Some PDFs map the heading font to replacement characters.
            head = next(
                (u for u in view["unified"] if ref_heading((u.get("main_text") or "").partition("\n")[0])),
                None,
            )
            if head and head.get("box"):
                opened = True
                bands = [
                    l
                    for l in bands
                    if l.y >= head["box"][1] / view["h"] - 0.008
                    and (head["box"][0] < view["w"] * 0.48 or l.x >= 0.45)
                ]
        if not opened:
            continue
        for col in sorted({l.col for l in bands}):
            lines = []
            closed = False
            for l in bands:
                if l.col != col:
                    continue
                token = key(l.text)
                if STOP.fullmatch(token) or NOTICE.match(token[:60]) or profile(l.text):
                    closed = True
                    break
                if not token and not BULLET.match(l.text):
                    continue
                lines.append(l)
            left, indent = _edges([l for l in lines if not _subheading(l.text, labels)])
            # A single last reference has no second start from which
            # to learn the margin. A repeated hanging indent following
            # an author-year line still establishes the correct order.
            if (
                closed
                and 3 <= len(lines) <= 10
                and left
                and not indent
                and 0.012 <= left - lines[0].x <= 0.068
                and YEAR.search(lines[0].text)
                and re.match(r"^[가-힣A-ZÀ-Þ]", lines[0].text)
                and all(abs(l.x - left) < 0.006 for l in lines[1:])
                and (
                    re.search(r"(?i)(?:\d\s*[-–]\s*\d{1,6}[.]?$|doi\.org/)", lines[-1].text)
                    or any("[paper presentation]" in l.text.lower() for l in lines)
                )
            ):
                left, indent = lines[0].x, left
            if left is None:
                prev = None
                if closed:
                    return result
                continue
            # A final column may have just one new work after a long
            # continuation. In that case the common margin belongs to
            # the continuation. Require an independent existing start.
            if (
                not indent
                and prev
                and (prev.page != p or prev.start.col != col)
                and len(lines) >= 3
                and abs(lines[0].x - left) < 0.006
            ):
                starts = {key(r.get("raw"))[:18] for r in rows if r["page"] == p}
                rare = [
                    l
                    for l in lines
                    if 0.014 <= left - l.x <= 0.062
                    and len(key(l.text)) >= 18
                    and key(l.text)[:18] in starts
                    and not _subheading(l.text, labels)
                ]
                if len(rare) == 1 and not any(
                    key(l.text)[:18] in starts
                    for l in lines
                    if abs(l.x - left) < 0.006 and len(key(l.text)) >= 18
                ):
                    left, indent = rare[0].x, left
            if _first_line_indent(lines, left, indent, view, (r for r in rows if r["page"] == p)):
                left, indent = indent, left
            if not indent and 3 <= len(lines) <= 12 and prev:
                start = _last_indented_start(prev, lines, left, page)
                if start is not None:
                    left, indent = start, left
            has_anchor = any(u["uid"] in refs for u in units)
            for l in lines:
                if l is lines[0] and result and _continued_at_margin(result[-1], l, left, page):
                    prev = result[-1]
                    prev.lines.append(l)
                    continue
                if (
                    l.y < 0.13
                    and p > 2
                    and re.search(
                        r"제\s*\d+\s*권\s*제\s*\d+\s*호\s*[(（](?:19|20)\d{2}[.\s\d]*[)）]$", l.text
                    )
                    and len(l.text) < 50
                    and prev
                    and prev.page != p
                    and LINK.search(prev.raw or prev.start.text)
                ):
                    continue
                if (
                    l.y < 0.145
                    and p > 2
                    and len(key(l.text)) >= 8
                    and any(
                        u.get("type") == "Page-header"
                        and key((u.get("main_text") or "").partition("\n")[0]) == key(l.text)
                        for q in range(max(1, p - 4), p)
                        for u in page(q).get("unified", ())
                    )
                ):
                    # A repeated heading may have been included in a block
                    # with the first continuation line of the next page.
                    continue
                if (
                    prev
                    and l.p != prev.page
                    and l.y < 0.145
                    and not YEAR.search(l.text)
                    and not LINK.search(l.text)
                    and re.search(r"\d+\s*[-–~]\s*\d+[.。]$", prev.lines[-1].text)
                ):
                    # A running title on the next page is sometimes included
                    # in the first OCR paragraph despite the top margin.
                    prev = None
                if (
                    l.y < 0.145
                    and not YEAR.search(l.text)
                    and not LINK.search(l.text)
                    and (
                        l.x < left - 0.015
                        or l.x > left + 0.015
                        and (not indent or abs(l.x - indent) > 0.012)
                    )
                ):
                    continue
                if _subheading(l.text, labels):
                    tag = l.text
                    prev = None
                    continue
                threshold = min(0.011, abs(indent - left) * 0.52) if indent else 0.008
                if prev is not None and _next_line(prev, l):
                    prev.lines.append(l)
                elif abs(l.x - left) < threshold or BULLET.match(l.text):
                    prev = Entry([l], tag=tag)
                    result.append(prev)
                elif prev is not None and (
                    (indent and abs(l.x - indent) <= 0.012)
                    or 0.008 < l.x - left < 0.125
                    and (has_anchor or BULLET.match(prev.start.text))
                ):
                    prev.lines.append(l)
                else:
                    prev = None
            if closed:
                return result
    return result


class Witnesses:
    """Index each channel once per page, including rows inside a merged text block."""

    def __init__(self, view):
        self.w, self.h = view["w"], view["h"]
        self.lines = defaultdict(list)
        self.readings = defaultdict(list)
        self.boxes = []
        self.text = defaultdict(str)
        for u in _page_units(view):
            uid = u["uid"]
            for v in u.get("readings") or ():
                ch, raw = v.get("ch"), v.get("text") or ""
                if not ch or not raw:
                    continue
                if "<table" in raw.lower():
                    raw = re.sub(r"(?i)</tr\s*>", "\n", raw)
                    raw = re.sub(r"(?i)</?(?:table|tbody|tr|td|th)\b[^>]*>", " ", raw)
                whole = key(raw)
                self.text[ch] += whole
                self.readings[uid].append((ch, whole))
                for line in raw.splitlines():
                    text = clean(line)
                    if text:
                        self.lines[key(text)].append((ch, uid, text))
            for ch, members in (u.get("members") or {}).items():
                for part in members:
                    raw = part.get("text") or ""
                    if not raw or not part.get("box"):
                        continue
                    box = part["box"]
                    self.boxes.append((uid, ch, box, key(raw)))
                    if "\n" not in raw:
                        self.lines[key(raw)].append((ch, uid, clean(raw)))
            if not u.get("members") and u.get("main_text"):
                self.boxes.append((uid, "", u["box"], key(u["main_text"])))

    def anchor(self, line):
        token = key(line.text)
        if not token:
            return None
        matches = []
        prefix = token[:22]
        for uid, ch, box, text in self.boxes:
            x, y, r, b = box
            dy = abs(y / self.h - line.y)
            dx = abs(x / self.w - line.x)
            if dx > 0.085 or y / self.h > line.y + 0.025 or b / self.h < line.y - 0.01:
                continue
            if line.col and r / self.w < 0.48:
                continue
            if token in text:
                score = 4
            elif prefix in text and len(prefix) >= 7:
                score = 3
            elif len(token) >= 8 and token[-14:] in text:
                score = 2
            elif (
                len(token) >= 6
                and dy < 0.016
                and dx < 0.04
                and SequenceMatcher(None, prefix, text[: len(prefix)], autojunk=False).ratio() >= 0.75
            ):
                score = 1
            else:
                continue
            matches.append((score, dy < 0.016, -dy - dx, uid, box))
        if matches:
            return max(matches)[-2:]


def _stitch(lines, witnesses):
    value = ""
    for l in lines:
        part = l.text
        if not value:
            value = part
            continue
        # Retain all URL punctuation, including embedded query strings.
        tight = bool(re.search(r"(?:https?://|www\.)\S+$", value, re.IGNORECASE)) and not part.startswith(
            ("(", "（")
        )
        if (
            tight
            and re.search(r"\.(?:pdf|html?|aspx?|php)/?$", value, re.IGNORECASE)
            and re.match(r"^[A-Z가-힣][a-zA-Z가-힣]{2,}\s+", part)
        ):
            tight = False
        if not tight and not value.endswith((",", ":", ".", ";", "。")):
            sample = value[-6:] + part[:6]
            tight = any(sample in text for text in witnesses) and not re.search(
                r"\.(?:pdf|html?|aspx?|php)/?$", value, re.IGNORECASE
            )
        if (
            not tight
            and value
            and re.search(r"[가-힣]$", value)
            and re.fullmatch(
                r"(?:[가-힣]{1,5},\s*\d{1,4}(?:\(\d+\))?,\s*\d{1,6}[-–]\d{1,6}[.]|위(?:청구)?논문,\s*(?:19|20)\d\d[.]?)",
                part,
            )
            and lines[0].p != l.p
        ):
            tight = True
        value += ("" if tight else " ") + part
    value = re.sub(r"(https?://)\s+(?=[\w-]+[.])", r"\1", value, flags=re.IGNORECASE)
    return value.replace("｢", "「").replace("｣", "」").replace("⋅", "·").replace("･", "·")


def _printed_entry(entry, get):
    start = entry.start
    source = get(start.p)
    match = source.anchor(start)
    if not match:
        return False
    entry.uid, entry.box = match
    token = "".join(key(l.text) for l in entry.lines)
    entry.token = token
    if len(token) < 2 or len(token) > 1250:
        return False
    readings = source.lines[token]
    entry.standalone = sorted({ch for ch, uid, text in readings if ch and uid == entry.uid})
    portions = defaultdict(str)
    for line in entry.lines:
        # A cross-column work need not be contiguous in an OCR channel
        # sorted by vertical coordinates. Each column must independently
        # contain its full portion in the same corroborating channels.
        portions[line.p, line.col] += key(line.text)
    voices = None
    for (p, _), portion in portions.items():
        if not portion:
            continue
        corroboration = {ch for ch, text in get(p).text.items() if portion in text}
        voices = corroboration if voices is None else voices & corroboration
    entry.channels = sorted(voices or ())
    native = _stitch(entry.lines, [text for _, _, text in readings])
    # Do not silently invent a bracket or a URL character where a PDF font
    # lacks a Unicode mapping. Use a complete independent OCR reading.
    damaged = bool(re.search(r"[\ufffd\ue000-\uf8ff\U000f0000-\U0010fffd]", native))
    if damaged or not LINK.search(native) and len(entry.lines) > 1:
        choices = Counter(
            (text, uid)
            for ch, uid, text in readings
            if uid == entry.uid and not re.search(r"[\ufffd\x00-\x08]", text)
        )
        if choices:
            best = max(
                choices,
                key=lambda pair: (
                    choices[pair],
                    pair[0].count("『") + pair[0].count("「"),
                    -pair[0].count("*"),
                    -abs(len(pair[0]) - len(native)),
                ),
            )
            if damaged or (
                choices[best] >= 2
                and all(best[0].count(l) == best[0].count(r) for l, r in (("「", "」"), ("『", "』")))
            ):
                native = best[0]
    if re.search(r"[\ufffd\ue000-\uf8ff\U000f0000-\U0010fffd]", native) or key(native) != token:
        return False
    if re.match(r"^[. ]*(?:19|20)\d\d[a-z]?[.]\s", native):
        ditto = {
            ch: text
            for ch, uid, text in readings
            if uid == entry.uid and re.match(r"^_{2,}[. ]*(?:19|20)\d\d[a-z]?[.]\s", text)
        }
        if len(ditto) >= 2:
            # A horizontal ditto rule may be absent from the PDF text layer.
            # Only choose a complete agreeing reading, including the rule.
            native = min(ditto.values(), key=lambda t: (t.count("*"), len(t), t))
            entry.alternatives = ditto
    if BULLET.match(start.text) and not BULLET.match(native):
        native = BULLET.match(start.text)[0].strip() + " " + native.lstrip()
    # Some embedded fonts encode a Latin line-break hyphen as U+A813.
    # Keep the printed lines for audit. Accept the joined word only if two
    # independent OCR engines return the entire entry in the same block.
    if (
        "\ua813" in native
        and len(entry.channels) < 2
        and any(
            re.search(r"[A-Za-z]\ua813$", left.text) and re.match(r"[a-z]", right.text)
            for left, right in itertools.pairwise(entry.lines)
        )
    ):
        joined = re.sub(r"(?<=[A-Za-z])\ua813\s*(?=[a-z])", "", native)
        intact = {ch: t for ch, uid, t in source.lines[key(joined)] if ch and uid == entry.uid}
        if len(intact) >= 2 and "\ua813" not in joined and key(joined) == token.replace("\ua813", ""):
            entry.token = key(joined)
            entry.channels = entry.standalone = sorted(intact)
            entry.alternatives = intact
            native = joined
    entry.raw = native
    return True


def _paired_links(entries, rows):
    """Some directories print each title and dated URL on separate lines.

    Only combine alternating pairs in a single block if the original extraction
    already demonstrates this convention in at least two independent works.
    """
    pattern = re.compile(r"^https?://\S+[(（](?:19|20)\d\d[./-]\d{1,2}[./-]\d{1,2}[.]?[)）][.]?$")
    old = [key(r.get("raw")) for r in rows]
    j = 0
    while j < len(entries):
        run = []
        h = j
        while h + 1 < len(entries):
            label, url = entries[h : h + 2]
            if (
                label.uid != url.uid
                or label.uid != entries[j].uid
                or not pattern.match(url.raw)
                or LINK.search(label.raw)
                or not 3 <= len(label.token) <= 200
                or label.page != url.page
                or not label.standalone
                or len(url.standalone) < 2
                or len(set(label.channels) & set(url.channels)) < 2
                or label.raw.endswith((".", "。", ";"))
            ):
                break
            run.append((label, url))
            h += 2
        if len(run) < 3 or sum(any(a.token + b.token in s for s in old) for a, b in run) < 2:
            yield entries[j]
            j += 1
            continue
        for a, b in run:
            yield Entry(
                a.lines + b.lines,
                uid=a.uid,
                box=a.box,
                channels=sorted(set(a.channels) & set(b.channels)),
                raw=a.raw + " " + b.raw,
                token=a.token + b.token,
                tag=a.tag,
            )
        j = h


def inventory(rows, page, pdf, *, numbers=None):
    if numbers is None:
        numbers = region(rows, page, len(pdf))
    cache = {}

    def get(p):
        if p not in cache:
            cache[p] = Witnesses(page(p))
        return cache[p]

    entries = [entry for entry in segments(numbers, page, pdf, rows) if _printed_entry(entry, get)]
    if any(e.raw.startswith(("https://", "http://")) for e in entries):
        return list(_paired_links(list(wrapped_links(entries, get, rows)), rows))
    return entries


AUTHOR_YEAR = re.compile(r"^[가-힣]{2,5}(?:\s*[·∙ㆍ,]\s*[가-힣]{2,5}){0,10}\s*[(（](?:19|20)\d\d[)）]")


def _reading_group(votes):
    """Use a whole channel reading for a single unambiguous scanned work.

    Do not synthesize a sentence by choosing characters across OCR engines.
    """
    if len(votes) != 3 or any(len(readings) != 1 for readings in votes.values()):
        return None
    values = {ch: text for group in votes.values() for ch, text in group.items()}
    if len(values) != 3 or not all(
        AUTHOR_YEAR.match(t) and not LINK.search(t) and len(t) < 360 and not profile(t)
        for t in values.values()
    ):
        return None
    if len({tuple(re.findall(r"\d+", v)) for v in values.values()}) > 1:
        return None

    def score(t):
        return sum(SequenceMatcher(None, key(t), key(v), autojunk=False).ratio() for v in values.values())

    best = max(values.values(), key=lambda t: (score(t), not re.search(r"[�а-яА-Я]", t), -t.count("*")))
    if (
        min(SequenceMatcher(None, key(best), key(v), autojunk=False).ratio() for v in values.values())
        < 0.94
    ):
        return None
    return best, values


def _continued_block(u, p, page, col, tag):
    """Read only the first complete work in a known two-page OCR union."""
    span = u.get("cross_page") or {}
    if span.get("role") != "tail" or span.get("pages") != [p, p + 1]:
        return
    w, h = page(p)["w"], page(p)["h"]
    votes = defaultdict(dict)
    for reading in u.get("readings", ()):
        channel = reading.get("ch")
        first = clean((reading.get("text") or "").partition("\n")[0])
        if not (AUTHOR_YEAR.match(first) and re.search(r"\d+\s*[-~–]\s*\d+\.?$", first)):
            continue
        members = (u.get("members") or {}).get(channel, ())
        if len(members) < 2 or not all(v.get("box") for v in members[:2]):
            continue
        top, bottom = members[:2]
        if top["box"][1] < 0.64 * h or bottom["box"][1] > 0.28 * h:
            continue
        a, b = clean(top.get("text")), clean(bottom.get("text"))
        if len(key(a)) < 12 or len(key(b)) < 4 or key(a) + key(b) != key(first):
            continue
        votes[key(first)][channel] = first, top, bottom
    for token, votes_by_channel in votes.items():
        if len(votes_by_channel) < 2:
            continue
        raw, left, right = next(iter(votes_by_channel.values()))
        upcoming = page(p + 1)
        if not upcoming.get("w") or not upcoming.get("h"):
            continue
        parts = []
        for unit, n, width, height in [(left, p, w, h), (right, p + 1, upcoming["w"], upcoming["h"])]:
            x, y, r, b = unit["box"]
            parts.append(
                Line(n, x / width, y / height, r / width, b / height, clean(unit.get("text")), col)
            )
        yield Entry(
            parts,
            uid=u["uid"],
            box=left["box"],
            raw=raw,
            token=token,
            tag=tag,
            printed=False,
            channels=sorted(votes_by_channel),
            standalone=sorted(votes_by_channel),
        )


def scanned(numbers, page, rows, printed):
    """Use independently segmented channel lines when the text layer is absent.

    A heading in the other column is not a boundary on this side. Only
    admit an OCR-only line at a known margin and with independent readings.
    """
    seen = {e.page for e in printed}
    occupied = {r["page"] for r in rows}
    opened = False
    for p in numbers:
        view = page(p)
        if not view.get("w") or not view.get("h"):
            continue
        w, h = view["w"], view["h"]
        blocks = list(_page_units(view))
        head = next(
            (u for u in view["unified"] if ref_heading((u.get("main_text") or "").partition("\n")[0])), None
        )
        if head and head.get("box"):
            opened = True
        else:
            head = None
        if not opened:
            continue
        if p in seen:
            continue
        # Abstract labels are frequently tagged as page headers. They
        # are outside the candidate blocks, but still end a reference list.
        if not head and any(
            STOP.fullmatch(key(u.get("main_text") or "")) and u.get("type") == "Page-header"
            for u in view["unified"]
        ):
            break
        # For a whole missing subsection, require a printed heading on or
        # before this page, and a known bibliography after it.
        if p > max(occupied):
            break
        two = (
            any(u["box"][0] > w * 0.48 for u in blocks) and sum(u["box"][2] < w * 0.52 for u in blocks) >= 2
        )

        def rank(u, two=two, w=w):
            return int(two and u["box"][0] > w * 0.46), u["box"][1]

        tag = ""
        for u in sorted(blocks, key=rank):
            col, y = rank(u)
            if head and rank(u) < rank(head):
                continue
            if u is head:
                continue
            main = u.get("main_text") or ""
            first = main.partition("\n")[0]
            if STOP.fullmatch(key(first)) or NOTICE.match(key(first)[:60]) or profile(first):
                break
            if u.get("type") == "Section-header":
                tag = first
                continue
            if (u.get("cross_page") or {}).get("spans"):
                if p + 1 in numbers:
                    yield from _continued_block(u, p, page, col, tag)
                continue
            if not (0.055 * h <= y <= 0.94 * h):
                continue
            votes = defaultdict(dict)
            order = {}
            for r in u.get("readings") or ():
                ch = r.get("ch")
                if not ch:
                    continue
                for index, text in enumerate((r.get("text") or "").splitlines()):
                    token = key(text)
                    if len(token) >= 4:
                        votes[token][ch] = clean(text)
                        order.setdefault(token, index)
            group = _reading_group(votes)
            if group:
                chosen, readings = group
                votes = {key(chosen): readings}
            for token, reading in votes.items():
                if len(reading) < 2:
                    continue
                # URL punctuation, not only alphanumeric content, must agree.
                counts = Counter(reading.values())
                raw, frequency = counts.most_common(1)[0]
                if LINK.search(raw) and frequency < 2:
                    continue
                if not LINK.search(raw) and frequency == 1:
                    raw = min(counts, key=lambda s: ("�" in s, s.count("*"), -s.count("『"), -len(s)))
                if group:
                    raw = chosen
                if "�" in raw or _subheading(raw, set()) or profile(raw):
                    continue
                loc = next(
                    (
                        m["box"]
                        for parts in (u.get("members") or {}).values()
                        for m in parts
                        if m.get("box") and key(m.get("text")) == token
                    ),
                    u["box"],
                )
                line = Line(
                    p, loc[0] / w, loc[1] / h + order[token] * 0.00001, loc[2] / w, loc[3] / h, raw, col
                )
                yield Entry(
                    [line],
                    uid=u["uid"],
                    box=loc,
                    raw=raw,
                    token=token,
                    tag=tag,
                    printed=False,
                    channels=sorted(reading),
                    standalone=sorted(ch for ch, text in reading.items() if key(text) == token),
                    alternatives=reading if group else {},
                )


def wrapped_links(entries, get, rows):
    """Join a long URL broken at a flat margin or inside the access date.

    Several OCR lines can be one physical address. Require two independent
    channels reading the complete locator, with the PDF's punctuation.
    """
    recorded = {key(r["raw"]) for r in rows}
    i = 0
    while i < len(entries):
        e = entries[i]
        if (
            len(e.standalone) < 2
            and (
                LINK.search(e.raw)
                or i + 1 < len(entries)
                and entries[i + 1].uid == e.uid
                and LINK.search(entries[i + 1].raw)
            )
            and not re.search(r"[)）>]([.]?)$", e.raw)
        ):
            group = e.lines.copy()
            for j in range(i + 1, min(len(entries), i + 7)):
                more = entries[j]
                if (
                    more.uid != e.uid
                    or more.page != e.page
                    or more.start.col != e.start.col
                    or more.start.y - group[-1].b > 0.037
                    or LINK.search(more.raw)
                    and LINK.search(e.raw)
                    or more.tag != e.tag
                    or len(more.standalone) >= 2
                ):
                    break
                group.extend(more.lines)
                joined = Entry(group, tag=e.tag)
                if not _printed_entry(joined, get) or len(joined.standalone) < 2:
                    continue
                if (
                    joined.token in recorded
                    and len(re.findall(r"(?i)https?://", joined.raw)) == 1
                    and (
                        LINK.search(e.raw)
                        or not re.search(r"[.。!?]$", e.raw)
                        or re.search(r"(?:19|20)\d\d[.]\d{1,2}[.]\d{1,2}[.]$", e.raw)
                    )
                ):
                    e = joined
                    i = j
                    break
                if not re.fullmatch(
                    r"(?i)https?://\S+(?:\s+[(（]?(?:검색일?|접속일?|열람일?|최종|accessed|retrieved).{4,70})?",
                    joined.raw,
                ):
                    continue
                tight = re.sub(r"\s", "", joined.raw)
                channels = {
                    ch
                    for ch, uid, raw in get(e.page).lines[joined.token]
                    if uid == e.uid and re.sub(r"\s", "", raw) == tight
                }
                # One engine may insert a hyphen exactly at a line break.
                # Keep the PDF spelling, only with an independent exact vote.
                if len(channels) == 1:
                    variants = {tight[:k] + tight[k + 1 :] for k, c in enumerate(tight) if c == "_"}
                    offset = 0
                    for line in group[:-1]:
                        offset += len(re.sub(r"\s", "", line.text))
                        variants.add(tight[:offset] + "-" + tight[offset:])
                    channels.update(
                        ch
                        for ch, uid, raw in get(e.page).lines[joined.token]
                        if uid == e.uid and re.sub(r"\s", "", raw) in variants
                    )
                if len(channels) < 2 or re.search(r"[?&=_-]$", joined.raw):
                    continue
                joined.standalone = sorted(channels)
                e = joined
                i = j
                break
        yield e
        i += 1
