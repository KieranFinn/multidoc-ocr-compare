"""Prove that displaced page notes belong to a printed numbered bibliography.

A numbered block alone is not enough. Require the section title, matching
neighbouring records, a printed label and source text, and a unique route
for every previous citation. Keep earlier notes and unrelated annotations.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from copy import deepcopy
from difflib import SequenceMatcher

from .source import join

_HEAD = re.compile(
    r"(?i)^(?:bibliographie|bibliografia|r[eé]f[eé]r[eê]nces?|refer[eê]ncias?"
    r"(?:\s*[-–—/]\s*references)?|литература|список литературы|список использованных источников)[.:]?$"
)
_MARK = re.compile(r"^(?:\[\s*(\d{1,3})\s*\]|(\d{1,3})\.)(?!\d)\s*")
_YEAR = re.compile(r"\b(?:1[5-9]|20)\d{2}\b")
_PROTECTED = {"references", "citation_spans", "footnote_refs", "citations_or_footnotes"}
_FROM = "printed_bibliography_series"


def _key(s):
    norm = unicodedata.normalize("NFKD", re.sub(r"</?\w+>", "", s or "").casefold())
    return "".join(c for c in norm if c.isalnum())


def _strip(t):
    return _MARK.sub("", t, count=1)


def _start(t, style):
    match = _MARK.match(t)
    if match and (style == "bracketed") == bool(match[1]):
        return int(match[1] or match[2])
    return None


def _join(rows):
    text = join(l.text for l in rows)
    # A URL wrapped in narrow columns can split after a domain dot or slash.
    text = re.sub(r"(?<=[a-zÀ-ÿ])- (?=[a-zà-ÿ])", "", text)
    text = re.sub(r"https?://\s+", lambda m: m[0].strip(), text)
    text = re.sub(r"(?i)(https?://\S*[./_]) (?=[A-Za-z0-9])(?!PMid:)", r"\1", text)
    return text


def _similar(left, right):
    a, b = _key(left), _key(right)
    if min(len(a), len(b)) < 18:
        return False
    if a.startswith(b) or b.startswith(a):
        return True
    size = min(65, len(a), len(b))
    return SequenceMatcher(None, a[:size], b[:size], autojunk=False).ratio() >= 0.87


def _point(a, lines):
    return [dict(a.location(l), text=l.text) for l in lines]


def _entry(a, language, style, number, lines, text):
    if language == "ru":
        from .bibliography import _entry as parse

        obj = parse(a, number, lines, text)
    else:
        from layoutx.latin.bibliography import _entry as parse
        from layoutx.latin.library import Block

        blocks = [Block(l, "Reference", None, l.text, l.text, a.pages[l.page - 1]["w"]) for l in lines]
        obj = parse(a, text, blocks)
    first = []
    for line in lines:
        if line.page != lines[0].page or abs(line.x - lines[0].x) > 60:
            break
        first.append(line)
    loc = a.location(first)
    obj.update(loc, num=number, style=style)
    obj["confidence"] = dict(level="high", source=language + "_" + _FROM)
    if lines[-1].page != lines[0].page:
        obj["page_end"] = lines[-1].page
    return obj


def _visible(rows, j):
    """Take the labelled line and its continuations in the same physical column."""
    first = rows[j]
    result = [first]
    for t in rows[j + 1 : j + 15]:
        delta = t.y - result[-1].y
        if not (-2.5 <= delta <= 19 and -4 <= t.x - first.x <= 42):
            break
        if (
            _MARK.match(t.text)
            or re.fullmatch(r"(?:19|20)\d{2}(?:[–-]\d{4})?", t.text)
            or _HEAD.match(t.text)
            or re.match(r"^(?:Resumen|Resumo|Abstract|Annexe)$", t.text)
        ):
            break
        if delta < 2 and t.x < result[-1].end - 5:
            break
        result.append(t)
    return result


def _tail(rows, j):
    """Lines immediately above the next number at a column/page transition."""
    first = rows[j]
    result = []
    prev = first
    for t in rows[max(0, j - 8) : j][::-1]:
        delta = prev.y - t.y
        if not (2 < delta <= 26 and -3 <= t.x - first.x <= 40):
            break
        if (
            _MARK.match(t.text)
            or _HEAD.match(t.text)
            or len(t.text) < 4
            or re.fullmatch(r"(?:19|20)\d{2}", t.text)
        ):
            break
        if delta > 19 and not re.search(r"(?i)(https?://|[a-z]{2,}/|gov\.|\.htm|\.pdf|doi\.)", t.text):
            break
        result.insert(0, t)
        prev = t
    return result


def _represented(entry, lines):
    return _similar(_strip(entry.get("raw") or ""), _strip(_join(lines)))


class Section:
    def __init__(self, a, refs, notes, language, numbers, style):
        self.a, self.refs, self.notes, self.language = a, refs, notes, language
        self.numbers, self.style = numbers, style
        self.low, self.high = min(numbers), max(numbers)
        first, last = refs[numbers[self.low]]["page"], refs[numbers[self.high]]["page"]
        tail = min(getattr(a, "article_end", None) or a.count, last + 1)
        start = max(getattr(a, "article_start", None) or 1, first - 1)
        self.pages = {p: a.rows(p) for p in range(start, tail + 1)}
        self.labels = defaultdict(list)
        self.heading = None
        self.chronology = False
        self.extras = {}
        self.moved = {}
        self.replaced = {}
        self.reused = {}
        self.extended = []
        for p, rows in self.pages.items():
            for j, line in enumerate(rows):
                if p <= first and _HEAD.fullmatch(line.text):
                    if (
                        not self.heading
                        or line.page < self.heading.page
                        or (line.page == self.heading.page and line.y > self.heading.y)
                    ):
                        self.heading = line
                code = _start(line.text, style)
                if code:
                    self.labels[code].append((p, j))
        self.chronology = (
            self.heading is not None
            and self.heading.text.upper() == "BIBLIOGRAPHIE"
            and any(t.text.startswith("BIBLIOGRAPHIE ") for t in self.pages[first])
            and sum(
                bool(re.fullmatch(r"(?:19|20)\d{2}", t.text)) for rows in self.pages.values() for t in rows
            )
            >= 5
        )
        for n, spots in list(self.labels.items()):
            if len(spots) < 2 or n not in self.numbers:
                continue
            entry = self.refs[self.numbers[n]]
            matches = [
                (p, j)
                for p, j in spots
                if p == entry["page"] and _represented(entry, _visible(self.pages[p], j))
            ]
            if len(matches) > 1:
                equal = [
                    (p, j)
                    for p, j in matches
                    if _key(_join(_visible(self.pages[p], j))) == _key(entry["raw"])
                ]
                if equal:
                    matches = equal[:1]
            if len(matches) == 1:
                self.labels[n] = matches

    def source(self, n, *, tail=True):
        if len(self.labels[n]) != 1:
            return []
        p, j = self.labels[n][0]
        rows = self.pages[p]
        first = rows[j]
        if self.heading and p < self.heading.page:
            return []
        if (
            self.heading
            and p == self.heading.page
            and first.y < self.heading.y - 5
            and first.x <= self.heading.x + 42
        ):
            return []
        lines = _visible(rows, j)
        if not tail or len(self.labels[n + 1]) != 1:
            return lines
        q, k = self.labels[n + 1][0]
        following = self.pages[q][k]
        if q == p + 1 or (q == p and following.x - first.x > self.a.w * 0.25 and following.y < first.y):
            cont = _tail(self.pages[q], k)
            if cont and cont[0].y < self.a.pages[q - 1]["h"] * 0.62:
                lines.extend(cont)
        return lines

    def printed(self, n):
        if n not in self.numbers:
            return False
        rows = self.source(n, tail=False)
        return bool(rows and _represented(self.refs[self.numbers[n]], rows))

    def corroborated(self):
        if not self.heading:
            return False
        # Existing anchors must reproduce both the observed sequence and its wording.
        sample = list(self.numbers)[:6]
        return sum(self.printed(n) for n in sample) >= min(3, len(sample))

    def build(self, n, note=None):
        rows = self.source(n)
        if not rows:
            return
        raw = _join(rows)
        text = _strip(raw)
        if len(text) < 24 or not rows[0].page:
            return
        if note and (rows[0].page != note.get("page") or not _similar(note.get("raw"), text)):
            return
        if not _YEAR.search(text):
            if not (self.chronology and re.search(r"p\. \d+[-–]\d+", text)):
                return
        if self.chronology:
            raw = re.split(r"\s+(?=h\s*t\s*t\s*p\s*s?\s*:)(?!https?://)", raw)[0]
            if not ("p. " in raw or re.search(r"^(\d+\.) .{55,}https://", raw)):
                return
        elif not re.search(r"(?:[.);!?]|[0-9A-Za-z]$)", text[-1:]):
            return
        # An existing undetected number in an adjacent record calls for a
        # separate verified split, not another copy.
        if any(
            _key(text[:54]) in _key(self.refs[self.numbers[i]]["raw"])
            for i in (n - 1, n + 1)
            if i in self.numbers
        ):
            return
        entry = _entry(self.a, self.language, self.style, n, rows, raw)
        if note and note.get("uid"):
            entry["uid"] = note["uid"]
        if not entry.get("uid"):
            key = _key(raw)[:38]
            choices = [row for row in self.a.ocr_lines(rows[0].page) if _key(row.text).startswith(key)]
            if len(choices) == 1:
                entry["uid"] = self.a.location(choices[0])["uid"]
        if self.chronology:
            p, j = self.labels[n][0]
            ages = [l for l in self.pages[p][:j] if re.fullmatch(r"(?:19|20)\d{2}(?:-\d{4})?", l.text)]
            if ages and ages[-1].text.isdigit():
                entry["year"] = ages[-1].text
                rows = [ages[-1], *rows]
            else:
                entry["year"] = None
        if not entry.get("uid"):
            return
        if note and len(_key(text)) < len(_key(note["raw"])) * 0.75:
            # A joined body paragraph is acceptable only when it is also
            # found outside the reference zone in a native body line.
            tail = _key(note["raw"])[-48:]
            if not tail or tail not in _key(_join(self.pages[rows[0].page])):
                return
        if len(_key(text)) < 15:
            return
        return entry, rows

    def promote(self):
        groups = defaultdict(list)
        for j, note in enumerate(self.notes):
            s = str(note.get("num") or "")
            if (
                s.isdigit()
                and 0 < int(s) <= self.high + 3
                and int(s) not in self.numbers
                and note.get("page") in self.pages
                and not note.get("anchor")
            ):
                groups[int(s)].append(j)
        proposed = {}
        for n, indexes in groups.items():
            if len(indexes) != 1:
                continue
            j = indexes[0]
            if found := self.build(n, self.notes[j]):
                proposed[n] = (j, found)
        if not proposed:
            return
        # Verify an entire displaced leading run before moving any of its notes.
        if self.low >= 5 and min(proposed) == 1 and max(proposed) >= self.low - 1:
            if (
                len(proposed) < (self.low - 1) * 0.55
                or self.low > 160
                or not self.printed(self.low)
                or not self.printed(self.low + 1)
            ):
                return
            lead = {n: self.build(n) for n in range(1, self.low)}
            if not all(lead.values()) or any(len(self.labels[n]) != 1 for n in lead):
                return
            self.extras.update(lead)
            self.moved.update({n: j for n, (j, _) in proposed.items() if n in lead})
        for n, (j, found) in proposed.items():
            if n in self.extras:
                continue
            left = next((k for k in range(n - 1, max(0, n - 4), -1) if self.printed(k)), None)
            right = next((k for k in range(n + 1, n + 4) if self.printed(k)), None)
            if not (
                left
                and right
                or n == 1
                and right
                and self.printed(right + 1)
                or left
                and self.high < n <= self.high + 3
                and self.printed(left - 1)
            ):
                continue
            lo = left + 1 if left else 1
            hi = right if right else n + 1
            additions = {}
            for k in range(lo, hi):
                if k in self.numbers:
                    continue
                adjacent = found if k == n else self.build(k)
                if not adjacent:
                    break
                additions[k] = adjacent
            else:
                if n in additions:
                    self.extras.update(additions)
                    self.moved[n] = j

    def recover_neighbours(self):
        if not self.extras:
            return
        # A split note sometimes hides another line in the facing column.
        # Resolve only a single gap between printed and verified neighbours.
        absent = set(range(self.low + 1, self.high)) - set(self.numbers) - set(self.extras)
        for n in sorted(absent):
            if not self.printed(n - 1) or not self.printed(n + 1):
                continue
            exact = self.build(n)
            if not exact:
                if self.chronology and (shared := self.shared_catalogue(n)):
                    self.extras[n] = shared
                continue
            entry, rows = exact
            text = _key(_strip(entry["raw"]))[:48]
            if any(text in _key(r["raw"]) for r in self.refs):
                continue
            if not self.chronology and not re.search(
                r"(?i)https?://|[.;,]\s*(?:v\.|p\.|\d{1,3})", entry["raw"]
            ):
                continue
            self.extras[n] = exact

    def shared_catalogue(self, n):
        """Numbered chapters sharing an imprint and a parallel list of page ranges."""
        if len(self.labels[n]) != 1 or len(self.labels[n + 1]) != 1:
            return
        p, j = self.labels[n][0]
        rows = self.source(n, tail=False)
        after = self.source(n + 1, tail=False)
        if not rows or not after or after[0].page != p:
            return
        printed = _join(rows)
        following = _join(after)
        short = re.fullmatch(r"\d+\. «\s*([^»]+?)\s*»(, dans| et)", printed)
        if not short or "respectivement p. " not in following:
            return
        ocr = [l for l in self.a.ocr_lines(p) if _key(l.text) == _key(printed)]
        year = [l for l in self.pages[p][:j] if re.fullmatch(r"(?:19|20)\d\d", l.text)]
        if len(ocr) != 1 or not year:
            return
        group = [rows]
        if short[2] == " et":
            if not re.match(r"^\d+\. «[^»]+», dans ", following):
                return
            source = re.search(r"\(éd\.\), ([^,]{6,100}),", following)
            count = 2
            rank = 0
        else:
            for k in range(n - 1, max(n - 8, 0), -1):
                prev = self.source(k, tail=False)
                if not prev or prev[0].page != p or not re.fullmatch(r"\d+\. «[^»]+» et", _join(prev)):
                    break
                group.insert(0, prev)
            source = re.search(r"^\d+\. \(avec [^)]+\), (.{6,156}?), [A-ZÀ-Ý]\w+ \(", following)
            count = len(group)
            rank = count - 1
        if not source or count < 2:
            return
        tail = re.sub(r"\([^()]*\)", "", following.split("respectivement p. ", 1)[1])
        pages = re.findall(r"\b(?:[IVXL]+[-–][IVXL]+|\d+[-–]\d+)\b", tail)
        if len(pages) != count or len(set(pages)) != count:
            return
        entry = _entry(self.a, self.language, self.style, n, rows, printed)
        if not entry.get("uid"):
            return
        entry.update(
            title=short[1],
            source=source[1],
            pages=pages[rank],
            year=year[-1].text,
            volume=None,
            issue=None,
            authors=[],
            authors_raw=None,
            et_al=False,
            shared_imprint=dict(num=n + 1, page=p, order=rank + 1, total=count),
        )
        return entry, [year[-1], *[t for part in group for t in part], *after]

    def resolve_fragments(self):
        """Re-use detached sections, including continuations across columns."""
        if not self.extras:
            return
        for i, entry in enumerate(self.refs):
            if entry.get("num") is not None:
                continue
            raw = entry.get("raw") or ""
            part = _key(raw)
            if len(part) < 18:
                continue
            for n, (added, lines) in self.extras.items():
                if _key(_strip(added["raw"])) == part and added["page"] == entry["page"]:
                    self.reused[i] = n
                    break
            if i in self.reused:
                continue
            # A missing dot after a number cannot invalidate a row aligned
            # exactly with its two numbered neighbours.
            if match := re.match(r"^(\d{1,3}) [A-ZÀ-Ý]", raw):
                n = int(match[1])
                if (
                    n in self.numbers
                    or n in self.extras
                    or not self.printed(n - 1)
                    or not self.printed(n + 1)
                    or not _YEAR.search(raw)
                ):
                    continue
                pos = [
                    (p, j)
                    for p, rows in self.pages.items()
                    for j, t in enumerate(rows)
                    if p == entry["page"]
                    and t.text.startswith(match[1] + " ")
                    and _key(_join(_visible(rows, j))) == part
                ]
                if len(pos) != 1:
                    continue
                p, j = pos[0]
                t = self.pages[p][j]
                neighbours = [self.source(k, tail=False)[0] for k in (n - 1, n + 1)]
                if not (
                    all(l.page == p and abs(l.x - t.x) < 3 for l in neighbours)
                    and neighbours[0].y < t.y < neighbours[1].y
                ):
                    continue
                self.extras[n] = (dict(entry, num=n, style=self.style), _visible(self.pages[p], j))
                self.reused[i] = n
                continue
            for n, idx in self.numbers.items():
                orig = self.refs[idx]
                if orig["page"] not in (entry["page"], entry["page"] - 1) or len(self.labels[n + 1]) != 1:
                    continue
                rows = self.source(n)
                if len(rows) < 2:
                    continue
                head = self.source(n, tail=False)
                if head == rows:
                    continue
                tail = rows[len(head) :]
                if tail[0].page != entry["page"] or _key(_join(head)) != _key(orig["raw"]):
                    continue
                suffix = _key(_join(tail))
                if len(suffix) < 18 or not part.endswith(suffix):
                    continue
                if len(suffix) != len(part):
                    # A running title may precede a continuation in OCR. It
                    # must be printed identically on at least two sheets.
                    trash = part[: -len(suffix)]
                    if (
                        len(trash) < 20
                        or sum(
                            any(
                                _key(t.text) == trash and t.y > self.a.pages[p - 1]["h"] * 0.85 for t in lines
                            )
                            for p, lines in self.pages.items()
                        )
                        < 2
                    ):
                        continue
                changed = deepcopy(orig)
                changed["raw"] = orig["raw"].rstrip() + " " + _join(tail)
                changed["page_end"] = tail[-1].page
                if not changed.get("year") and len(years := _YEAR.findall(_join(tail))) == 1:
                    changed["year"] = years[0]
                self.replaced[n] = (changed, rows)
                self.reused[i] = n
                break

    def continuation_notes(self):
        """Reject a stand-alone number that is part of a full cross-column title."""
        for j, note in enumerate(self.notes):
            tag = str(note.get("num") or "")
            if not tag.isdigit() or note.get("anchor") or int(tag) <= self.high:
                continue
            if note.get("page") not in self.pages or self.labels[int(tag)]:
                continue
            key = _key(tag + " " + note.get("raw", ""))
            if len(key) < 28:
                continue
            for n, idx in self.numbers.items():
                item = self.refs[idx]
                if note["page"] != item["page"] or not _key(item["raw"]).endswith(key):
                    continue
                rows = self.source(n)
                first = self.source(n, tail=False)
                if len(first) == len(rows) or not rows:
                    continue
                if (
                    _key(_join(rows)) == _key(item["raw"])
                    and _key(_join(rows[len(first) :])) == key
                    and self.printed(n + 1)
                ):
                    self.extended.append((j, n, rows))


_IMPRINT = re.compile(
    r"^(?P<title>.{8,360})\.\s+(?P<source>[A-ZÀ-Ý][^.;:,0-9\[\]]{1,66}?)"
    r"[,.]?\s*(?:\[(?i:internet|online)\]\.?\s*)?(?P<year>(?:19|20)\d{2})"
    r"(?: [A-Za-z]{3,4})?(?:\s*\[(?:acesso em|citado|cited)[^\]]+\])?\s*;\s*"
    r"(?P<volume>\d{1,4})(?:\((?P<issue>\d{1,4})\))?\s*:\s*"
    r"(?P<pages>e?\d+(?:[-–]\d+)?)\b"
)
_VOLUMES = re.compile(
    r"^(?P<title>.{8,360})\.\s+(?P<source>[A-ZÀ-Ý][^.;:,0-9\[\]]{2,66}?),"
    r" v\. (?P<volume>\d+), p\. (?P<pages>\d+[-–]\d+), (?P<year>(?:19|20)\d{2})\.$"
)


def _parts(entry, chronological=False):
    """Use the imprint's publication year. Keep access years in the raw source."""
    raw = entry["raw"].replace("*", "")
    text = re.sub(r"^(?:\[\d+\]|\d+\.?)(?=\s|https?:)\s*", "", raw)

    def set_fields(head=None, people=None, **fields):
        entry.update(authors_raw=head or None, authors=people or [], et_al=bool(head and "et al" in head))
        for key in ("title", "source", "year", "volume", "issue", "pages", "publisher"):
            entry[key] = fields.get(key)
        if match := re.search(r"(?i)doi\.org/(10\.\d{4,9}/[^\s]+)", text):
            entry["doi"] = match[1].rstrip(".,;")

    if chronological:
        if entry.get("shared_imprint"):
            return
        quoted = re.match(r"^(?:\(avec [^)]*\),\s*)?(?:Notice )?«\s*(.+?)\s*»,\s*(.*)$", text)
        if quoted:
            pages = re.search(r"\bp\. (\d+[-–]\d+)", quoted[2])
            imprint = re.match(r"(?:dans )?([^\d]+?)\s+(\d+(?:[-–]\d+)?)(?:,\s*(\d+))?", quoted[2])
            set_fields(
                title=quoted[1],
                year=entry.get("year"),
                pages=pages[1] if pages else None,
                source=imprint[1] if imprint else None,
                volume=imprint[2] if imprint else None,
                issue=imprint[3] if imprint else None,
            )
        elif match := re.match(r"^(.{18,215}?), Paris \(([^)]+)\)\. https?://", text):
            set_fields(title=match[1], publisher=match[2], year=entry.get("year"))
        return
    if re.match(r"^https?://\S+,\s*(?:acessad[ao]|consulté)\b", text):
        set_fields()
        return
    # A compact journal listing can omit article titles altogether, occasionally
    # putting two short citations under a single printed number.
    short = re.match(
        r"^([A-ZÀ-ŸØ-]+, (?:[A-Z]\. ?)+(?:et [A-ZÀ-ŸØ-]+, (?:[A-Z]\. ?)+)?), "
        r"([^;]+?) (\d+) \((\d{4})\) ([^;]+?)([.;])",
        text,
    )
    if short:
        single = short[6] == "."
        set_fields(
            short[1],
            short[1].split(" et "),
            year=short[4],
            source=short[2] if single else None,
            volume=short[3] if single else None,
            pages=short[5] if single else None,
        )
        return
    # Bracketed availability dates follow a corporate author and a publisher.
    report = re.match(
        r"^(.{8,110}?)\. (.+?) \[Internet\]\. (?:[^:;]+: )?([^;]+); "
        r"((?:19|20)\d\d) \[(?:cited|citado) [^\]]+\]",
        text,
    )
    if report:
        head = report[1]
        title = report[2]
        if " - " in title and ". " in title:
            more, title = title.split(". ", 1)
            head += ". " + more
        set_fields(head, [head], title=title, publisher=report[3], year=report[4])
        return
    book = re.match(r"^([A-ZÀ-Ý][a-zà-ÿ-]+, [A-Z]\.); (.{14,250}), ([^:]+): [^,]+, (\d{4})\.$", text)
    if book:
        set_fields(book[1], [book[1]], title=book[2], publisher=book[3], year=book[4])
        return
    head, sep, rest = text.partition(". ")
    authors = re.sub(r",?\s+et al$", "", head)
    names = re.split(r", | & ", authors)
    if (
        sep
        and names
        and all(re.fullmatch(r"[A-ZÀ-Ý][\wÀ-ÿ'’-]+(?: [A-Za-zÀ-ÿ-]+){0,3} [A-ZÀ-Ý]{1,5}", s) for s in names)
    ):
        rest = rest.lstrip("—– ")
        if found := _IMPRINT.match(rest):
            set_fields(head, names, **found.groupdict())
        elif found := re.match(
            r"^(.+?)\. ([^.]+) \[online\]\. (\d{4})\.(\d+) \((\d+)\)"
            r" \[capturado em [^\]]+\]; (\d+[-–]\d+)\.",
            rest,
        ):
            set_fields(
                head,
                names,
                title=found[1],
                source=found[2],
                year=found[3],
                volume=found[4],
                issue=found[5],
                pages=found[6],
            )
        return
    author = re.match(
        r"^([A-ZÀ-Ý-]+, (?:[A-Z]\. ?)+(?:; [A-ZÀ-Ý-]+, (?:[A-Z]\. ?)+)*"
        r"(?:\s*et al\.)?)\s+(.+)$",
        text,
    )
    if author and (work := _VOLUMES.match(author[2])):
        names = re.sub(r"\s*et al\.$", "", author[1]).split("; ")
        set_fields(author[1], names, **work.groupdict())


def _ordered(section):
    original = section.refs
    for changed, _ in [*section.extras.values(), *section.replaced.values()]:
        _parts(changed, section.chronology)
    numbered = {n: section.replaced.get(n, (original[i],))[0] for n, i in section.numbers.items()}
    numbered.update({n: pair[0] for n, pair in section.extras.items()})
    ids = sorted(numbered)
    at = {n: i for i, n in enumerate(ids)}
    new = [numbered[n] for n in ids]
    forward = []
    for j, item in enumerate(original):
        if j in section.reused:
            forward.append(at[section.reused[j]])
        elif item.get("num") is not None:
            forward.append(at[item["num"]])
        else:
            # Never relocate an unidentified interior item across a numbered one.
            if j < max(section.numbers.values()):
                return
            forward.append(len(new))
            new.append(item)
    return new, forward


def _valid(spans, refs):
    for span in spans:
        for field in ("linked_refs", "candidate_refs"):
            for target in span.get(field) or ():
                if not isinstance(target, dict):
                    return False
                i = target.get("index")
                if type(i) is not int or not 0 <= i < len(refs):
                    return False
                if any(k in target and target[k] != refs[i].get(k) for k in ("num", "uid")):
                    return False
    return True


def _list_marker(section, span):
    label = span.get("citation_text") or ""
    if span.get("candidate_refs") or not re.fullmatch(r"\[\d+\]|\d+\s*\(\d{4}\)", label):
        return False
    for n, j in section.moved.items():
        old = section.notes[j]
        if (
            span.get("page") != old["page"]
            or not old.get("uid")
            or span.get("uid") != old["uid"]
            or section.style != "bracketed"
        ):
            continue
        full = _key(str(n) + " " + old["raw"])
        sentence = _key(span.get("sentence"))
        if (
            len(sentence) >= 8
            and sentence in full
            and _key(label) in sentence
            and (label == f"[{n}]" or re.fullmatch(r"\d+\s*\(\d{4}\)", label))
        ):
            return True
    return False


def _rewrite(section, old, refs, forward):
    from layoutx.latin.quotations import Links, _numbers

    lookup = Links(refs)
    extra = set(section.extras)
    result, removed = [], {}
    for j, span in enumerate(old):
        if _list_marker(section, span):
            removed[str(j)] = deepcopy(span)
            continue
        current = deepcopy(span)
        for k in ("linked_refs", "candidate_refs"):
            for item in current.get(k) or []:
                i = forward[item["index"]]
                item.update(index=i, uid=refs[i].get("uid"), num=refs[i].get("num"))
        if (
            current.get("kind") == "numeric"
            and not current.get("candidate_refs")
            and set(_numbers(current.get("citation_text") or "")) & extra
        ):
            proposed = deepcopy(current)
            lookup.relink(proposed)
            if {r["index"] for r in current.get("linked_refs") or []} <= {
                r["index"] for r in proposed.get("linked_refs") or []
            } and proposed["confidence"] == "exact":
                current = proposed
        result.append(current)
    return result, removed


def _repeat(span, others):
    """The OCR can also include the line that starts an adjacent sheet."""
    from layoutx.latin.quotations import _citation_key

    text = span["sentence"]
    start, end = span["offset"]
    before = _key(text[:start])[-33:]
    after = _key(text[end:])[:33]
    for old in others:
        if (
            abs(old["page"] - span["page"]) > 1
            or not old.get("offset")
            or _citation_key(old.get("citation_text") or "") != _citation_key(span["citation_text"])
        ):
            continue
        left, right = old["offset"]
        raw = old.get("sentence") or ""
        for a, b in ((before[::-1], _key(raw[:left])[-33:][::-1]), (after, _key(raw[right:])[:33])):
            window = min(len(a), len(b))
            if window >= 10 and SequenceMatcher(None, a[:window], b[:window]).ratio() > 0.86:
                return True
        if old["page"] == span["page"] and old.get("uid") == span.get("uid"):
            return True
    return False


def _native_brackets(section, index, spans, first):
    """A reconstituted leading column can restore bracket citations in the body."""
    from layoutx.latin import quotations as qt

    a = section.a
    result = []
    for p in range(first, section.heading.page):
        groups = []
        for row in a.rows(p):
            if not groups or abs(groups[-1][-1].x - row.x) > 45 or not 1 < row.y - groups[-1][-1].y < 22:
                groups.append([])
            groups[-1].append(row)
        for rows in groups:
            raw = _join(rows)
            for match in re.finditer(r"\[\d{1,3}(?:\s*[,;–-]\s*\d{1,3})*\]", raw):
                tag = match[0]
                numbers = qt._numbers(tag)
                if not numbers or not (section.extras.keys() & set(numbers) or len(section.extras) > 12):
                    continue
                left = raw[: match.start()].rstrip()
                if len(left) < 12 or re.search(r"(?i)(?:\d|fig|tableau|tab|page|annexe)\.?$", left):
                    continue
                sentence, offset = qt._sentence(raw, match.start(), match.end())
                if len(sentence) < 22 or sentence[slice(*offset)] != tag:
                    continue
                # Map the direct text to the matching OCR paragraph, including
                # an OCR paragraph that also contains unrelated address lines.
                key = _key(left)[-15:] + _key(tag)
                contacts = [l for l in a.ocr_lines(p) if key in _key(l.text)]
                if not contacts and len(numbers) == 2 and "," in tag:
                    # A margin callout can intrude between the two lines of
                    # a native label. Verify both halves and their neighbours.
                    before = _key(left)[-16:] + str(numbers[0])
                    after = str(numbers[1]) + _key(raw[match.end() :])[:16]
                    if len(after) >= 15:
                        contacts = [
                            l
                            for l in a.ocr_lines(p)
                            if before in _key(l.text) and after in _key(l.text).split(before, 1)[-1][:88]
                        ]
                if not contacts:
                    continue
                uid = a.ocr(p)["unified"][-contacts[0].block - 1].get("uid")
                if not uid:
                    continue
                s = dict(
                    page=p,
                    uid=uid,
                    kind="numeric",
                    sentence=sentence,
                    raw=sentence,
                    offset=offset,
                    citation_text=tag,
                    authors=[],
                    year=None,
                )
                index.relink(s)
                if s["confidence"] == "exact" and not _repeat(s, [*spans, *result]):
                    result.append(s)
    return result


def _supplement(section, refs, spans):
    """Accept only independent body markers with native context and an exact route."""
    if section.language not in ("fr", "pt") or not section.extras or section.chronology:
        return []
    from layoutx.latin import library, quotations as qt
    from layoutx.latin.numbered_links import _printed_label

    index = qt.Links(refs)
    first = getattr(section.a, "article_start", None) or 1
    stop = section.heading.page
    nums = [s["citation_text"] for s in spans if s.get("kind") == "numeric" and s.get("citation_text")]
    if len(nums) >= 4 and all(label.startswith("[") for label in nums):
        return _native_brackets(section, index, spans, first)
    if not nums:
        return []
    existing = {(s.get("page"), s.get("uid"), qt._citation_key(s.get("citation_text") or "")) for s in spans}
    ctx = {}
    inserted = []
    for block in library.blocks(section.a, first):
        if block.page >= stop or block.kind not in ("Text", "Paragraph") or not block.uid:
            continue
        for i, j, kind, _, _ in qt._matches(block, index):
            if kind != "numeric":
                continue
            label = block.text[i:j]
            if not set(qt._numbers(label)).intersection(section.extras):
                continue
            key = (block.page, block.uid, qt._citation_key(label))
            if key in existing or not _printed_label(section.a, block, i, j, ctx):
                continue
            sentence, pos = qt._sentence(block.text, i, j)
            if sentence[slice(*pos)] != label or len(sentence) < 24:
                continue
            if any(
                s.get("page") == block.page
                and qt._citation_key(s.get("citation_text") or "") == key[-1]
                and _key(sentence) in _key(s.get("sentence"))
                for s in spans
            ):
                continue
            span = dict(
                uid=block.uid,
                page=block.page,
                citation_text=label,
                sentence=sentence,
                raw=sentence,
                offset=pos,
                kind="numeric",
                authors=[],
                year=None,
            )
            index.relink(span)
            if span["confidence"] == "exact" and not _repeat(span, [*spans, *inserted]):
                inserted.append(span)
                existing.add(key)
    return inserted


def apply(a, meta, language):
    """Recover verified numbered items atomically. No other metadata or flags change."""
    refs = meta.get("references") or []
    notes = meta.get("footnote_refs") or []
    spans = meta.get("citation_spans") or []
    if (
        language not in ("pt", "fr", "ru")
        or not notes
        or len(refs) < 4
        or _FROM in a.evidence
        or "references" in a.absences
        or "references" in a.flags
        or getattr(a, "incomplete_source", None)
        or meta.get("manual")
        or meta.get("protected")
        or _PROTECTED.intersection(getattr(a, "protected", ()) or ())
    ):
        return
    if any(not isinstance(x, dict) or x.get("manual") or x.get("protected") for x in (*refs, *notes, *spans)):
        return
    indexed = [(r.get("num"), i) for i, r in enumerate(refs) if r.get("num") is not None]
    if len(indexed) < 4 or len(indexed) < 0.8 * len(refs):
        return
    if not all(type(n) is int and 0 < n < 1000 and refs[i].get("page") for n, i in indexed):
        return
    numbers = dict(indexed)
    if len(numbers) != len(indexed) or list(numbers) != sorted(numbers):
        return
    styles = {refs[i].get("style") for i in numbers.values()}
    if len(styles) != 1 or not styles.issubset({"bracketed", "numbered"}):
        return
    start = refs[indexed[0][1]]["page"]
    end = refs[indexed[-1][1]]["page"]
    if not any(
        note.get("page")
        and start - 1 <= note["page"] <= end + 1
        and not note.get("anchor")
        and str(note.get("num")).isdigit()
        and int(note["num"]) not in numbers
        for note in notes
    ):
        return
    if not _valid(spans, refs):
        return
    section = Section(a, refs, notes, language, numbers, styles.pop())
    if not section.corroborated():
        return
    section.promote()
    section.recover_neighbours()
    section.resolve_fragments()
    section.continuation_notes()
    if not section.moved and not section.extended:
        return
    plan = _ordered(section)
    if not plan:
        return
    final, forward = plan
    old_indices = set(section.moved.values()) | {j for j, _, _ in section.extended}
    remaining = [t for i, t in enumerate(notes) if i not in old_indices]
    rewritten, removed = _rewrite(section, spans, final, forward)
    inserted = _supplement(section, final, rewritten)
    if inserted:
        rewritten.extend(inserted)
        rewritten.sort(key=lambda s: s["page"])
    if (
        not _valid(rewritten, final)
        or (not remaining and not rewritten)
        or len(remaining) + len(old_indices) != len(notes)
    ):
        return
    rule = language + "_" + _FROM
    report = dict(
        rule=rule,
        heading=_point(a, [section.heading])[0],
        old_count=len(refs),
        new_count=len(final),
        old_to_new=forward,
        original_notes={str(j): deepcopy(notes[j]) for j in sorted(old_indices)},
        original_rows={
            str(i): deepcopy(refs[i]) for i in set(section.reused) | {numbers[n] for n in section.replaced}
        },
        original_citations=deepcopy(spans),
        removed_list_markers=removed,
        new_body_markers=inserted,
        previous_validation=deepcopy(meta.get("footnote_ref_validation")),
        entries=[
            dict(
                num=n,
                quoted_rows=_point(a, rows),
                uid=entry.get("uid"),
                quote=entry["raw"],
                source_note=section.moved.get(n),
                replaced=n in section.replaced,
            )
            for n, (entry, rows) in sorted({**section.extras, **section.replaced}.items())
        ],
        continuation_notes=[
            dict(note_index=j, number=n, quoted_rows=_point(a, rows)) for j, n, rows in section.extended
        ],
    )
    a.evidence[_FROM] = report
    for k, updated in (("references", final), ("footnote_refs", remaining), ("citation_spans", rewritten)):
        if updated != meta.get(k):
            meta[k] = updated
            a.changes[k] = rule
    if not isinstance(meta.get("footnote_ref_validation"), dict):
        meta["footnote_ref_validation"] = {}
    meta["footnote_ref_validation"].update(
        entry_count=len(remaining),
        per_page=dict(Counter(str(x["page"]) for x in remaining)),
        candidate_blocks=len(remaining),
    )
    meta["footnote_ref_validation"].setdefault("dup_alarm", [])
