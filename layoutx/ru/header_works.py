"""Restore standalone works lost in a running header or a merged OCR block."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from collections import Counter, defaultdict
from copy import deepcopy

from .source import join

_YEAR = re.compile(r"(?<!\d)(?:1[5-9]|20)\d\d[a-z]?(?!\d)")
_HEAD = re.compile(
    r"(?i)^(?:[n■•0-9]+\s*[.–/-]?\s*)?(?:bibliographie|bibliographiques?|bibliografia|r[eé]f[eé]r[eê]nces?(?: bibliographiques)?|refer[eê]ncias?"
    r"(?: bibliogr[áa]ficas)?|литература|список литературы|references)[.:]?$"
)
_AUTHOR = re.compile(
    r"^(?:[A-ZА-ЯЁÀ-Ý][\w’.'-]{1,38}(?: [A-ZА-ЯЁÀ-Ý][\w’'-]{1,26}){0,3}"
    r"(?:,\s*[A-ZА-ЯЁÀ-Ý]|,?\s+[A-ZА-ЯЁÀ-Ý]{1,3}\.|\s*\((?:19|20)\d\d\))"
    r"|\d{1,3}[.)]\s*[A-ZА-ЯЁÀ-Ý]|\[\d{1,3}\]\s*[A-ZА-ЯЁÀ-Ý])"
)
_CUT = re.compile(
    r"(?i)\b(?:ACESS[OA] (?:EM|A)|ACCESSED|dispon[ií]vel (?:em|on)|consulté le|"
    r"дата обращения|doi\s*:)|https?://"
)
_RULE = "header_works"
_PROTECTED = {"references", "citation_spans", "citations_or_footnotes", "footnote_refs"}


def _key(text):
    text = re.sub(r"</?\w+>", "", text or "")
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if c.isalnum())


def _text(rows):
    text = join(t.text for t in rows)
    text = re.sub(r"(?<=[a-zÀ-ÿ])- (?=[a-zà-ÿ])", "", text)
    text = re.sub(r"https?://\s+", lambda m: m[0].strip(), text)
    text = re.sub(r"(https?://\S*[./_]) (?=[a-z0-9])", r"\1", text)
    text = re.sub(r"(?<=\d)([-–]) (?=\d)", r"\1", text)
    return text


def _member_index(a, p):
    """Each OCR engine casts a single vote regardless of how many blocks it produced."""
    index = defaultdict(list)
    for block in a.ocr(p).get("unified", ()):
        uid = block.get("uid")
        if not uid:
            continue
        for source, parts in (block.get("members") or {}).items():
            for part in parts:
                s = _key(part.get("text"))
                if len(s) >= 18:
                    index[source].append((uid, block.get("type"), part.get("cat"), s))
    return index


def _recognised(index, raw):
    s = _key(raw)
    proof = {}
    for source, parts in index.items():
        match = None
        for uid, kind, cat, text in parts:
            if s not in text:
                if len(s) >= 90 and abs(len(s) - len(text)) <= 2 and s[-19:] == text[-19:]:
                    tail = text if text[:36] == s[:36] else text[1:]
                    if (
                        tail[:36] == s[:36]
                        and SequenceMatcher(None, s, tail, autojunk=False).ratio() >= 0.988
                    ):
                        match = (uid, kind, cat, True)
                continue
            separate = text == s or text[1:] == s
            if not match or separate:
                match = (uid, kind, cat, separate)
            if separate:
                break
        if match:
            proof[source] = match
    return proof


def _blocks(rows, j):
    start = rows[j]
    part = []
    for t in rows[j : j + 14]:
        if part:
            if (
                (not (-22 <= t.x - start.x <= 56) or not 1 < t.y - part[-1].y < max(20, start.size * 2.1))
                and not (abs(t.y - part[-1].y) < 1.8 and t.x >= part[-1].end - 1)
                or abs(t.size - start.size) > 3
                or _HEAD.match(t.text)
            ):
                break
        part.append(t)
        text = _text(part)
        if len(text) > 790:
            return
        if len(text) >= 54 and _YEAR.search(text):
            yield list(part), text


def _scan_fixed(a, p, known, rows, after_heading=None):
    index = None
    for j, t in enumerate(rows):
        if (after_heading is not None and j <= after_heading) or not _AUTHOR.match(t.text):
            continue
        best = None
        for lines, text in _blocks(rows, j):
            s = _key(text)
            if len(s) < 38:
                continue
            if s[:34] in known:
                break
            if index is None:
                index = _member_index(a, p)
            proof = _recognised(index, text)
            if len(proof) >= 2 and any(x[3] for x in proof.values()):
                best = (lines, text, proof)
        if best:
            lines, raw, proof = best
            # Consensus blocks sometimes contain several complete entries.
            # Split only on a new printed line after an independently dated work.
            cuts = [0]
            for k, x in enumerate(lines[1:], 1):
                if not _AUTHOR.match(x.text):
                    continue
                prior = _text(lines[cuts[-1] : k])
                boundary = (
                    re.search(r"[.?!»”\)]$|https?://\S+$", prior)
                    or (re.search(r"\d{4}$", prior) and prior[:10] == x.text[:10])
                    or (
                        x.y - lines[k - 1].y > 1.4 * x.size
                        and abs(x.x - lines[0].x) < 4
                        and re.match(r"^.{2,75}(?:\., |\()(?:1[5-9]|20)\d\d", x.text)
                    )
                )
                if _YEAR.search(prior) and _YEAR.search(_text(lines[k:])) and boundary:
                    cuts.append(k)
            cuts.append(len(lines))
            for lo, hi in zip(cuts, cuts[1:]):
                group = lines[lo:hi]
                raw = _text(group)
                if len(raw) < 47 or not _YEAR.search(raw):
                    continue
                yield group, raw, proof, hi < len(lines), len(cuts) > 2


def _duplicate(candidate, entries):
    key = _key(candidate)
    for text in entries:
        if len(text) < 18:
            continue
        if text in key or key in text:
            return True
        # Retain separate works by the same author and in the same journal,
        # but never import an OCR rendering of the same title.
        if key[:16] == text[:16] and (key[17:36] in text or key[-23:] in text or key[30:61] in text):
            return True
        matches = sum(key[i : i + 18] in text for i in range(0, len(key) - 17, 16))
        if matches >= 2 and matches * 16 > min(len(key), len(text)) * 0.42:
            return True
    return False


def _looks_like_work(text, boundary=False):
    if re.search(
        r"[\x00-\x08\uFFFD]|\b(?:ISSN|Copyright|Ibid\.|Vol\.\s*\d+,\s*Issue|op\. cit\.)", text, re.I
    ):
        return False
    if not (
        text[0].isalpha()
        and text[0].isupper()
        and (boundary or re.search(r"[.?!»”)\]\d]$|https?://\S+$", text))
    ):
        return False
    if re.search(r"(?i): voir |\(1[789]\d{2}[-–]\d{4}\), [^,]*\.$|[А-Я]\.[А-Я]\.$", text):
        return False
    if re.search(r"\b(?:vol|v|n|pp?)\.\s*\d", text, re.I) and not re.search(
        r"[.?!»)]|\(\d{4}\)", re.split(r"\b(?:vol|v|n|pp?)\.\s*\d", text, 1, flags=re.I)[0]
    ):
        return False
    if re.search(r"[\x7f-\x9f]|\bs\.\s*d\.\.*$", text, re.I):
        return False
    if re.search(r"\d{4}\.[A-ZÀ-Ý]{3,},|https?://\S+ [A-ZÀ-Ý][^.,;]{1,18} *\(\d{4}\)", text):
        return False
    cut = _CUT.split(text, 1)[0]
    if not _YEAR.search(cut) or len(cut) < 32:
        return False
    return bool(re.search(r"\b(?:pp?|vol|n)\.?\s*\d|,\s*\d{1,3}\s*[(,:]|[.:] .{6,}", cut, re.I))


class Band:
    """Locate verified rows in the reading order of the original PDF."""

    def __init__(self, a, refs):
        self.a, self.refs = a, refs
        self.start = min(e["page"] for e in refs)
        self.end = max(e["page"] for e in refs)
        self.intro = None
        if self.start > max(1, getattr(a, "article_start", 1) or 1):
            prior = a.rows(self.start - 1)
            titles = [j for j, l in enumerate(prior) if _HEAD.fullmatch(l.text)]
            if len(titles) == 1 and prior[titles[0]].y > 0.46 * a.pages[self.start - 2]["h"]:
                self.intro = self.start - 1, titles[0]
                self.start -= 1
        self.pages = {p: a.rows(p) for p in range(self.start, self.end + 1)}
        self.raw = [_key(r["raw"]) for r in refs]
        self.text = " ".join(self.raw)
        self.points = {}
        self.positions = {}
        self.maindoc = {}
        self.headings = []
        self.links = {}
        self.anchors = {}
        self.local = defaultdict(list)
        for p, rows in self.pages.items():
            chunks = [_key(l.text) for l in rows]
            s = "".join(chunks)
            self.maindoc[p] = s
            off = 0
            for j, t in enumerate(rows):
                self.positions[id(t)] = (p, j)
                if _HEAD.match(t.text):
                    self.headings.append((p, j))
                if chunks[j] and t.bottom - t.y < max(35, 3 * t.size):
                    self.points[p, j] = s[off : off + 140]
                off += len(chunks[j])
        bylead = defaultdict(list)
        for pos, text in self.points.items():
            bylead[text[:14]].append((pos, text))
        for i, (entry, raw) in enumerate(zip(refs, self.raw)):
            if len(raw) < 20:
                continue
            matches = []
            for pos, fragment in bylead[raw[:14]]:
                if pos[0] != entry["page"]:
                    continue
                length = 0
                for left, right in zip(raw, fragment):
                    if left != right:
                        break
                    length += 1
                if length >= min(25, len(raw)):
                    matches.append((length, pos))
                elif length >= 14 and len(raw) >= 58 and len(fragment) >= 58:
                    if SequenceMatcher(None, raw[:58], fragment[:58], autojunk=False).ratio() >= 0.96:
                        matches.append((length, pos))
            if not matches:
                continue
            matches.sort(reverse=True)
            if len(matches) > 1 and matches[0][0] == matches[1][0]:
                continue
            pos = matches[0][1]
            self.anchors[i] = pos
            if pos in self.links:
                j = self.links[pos]
                if j is None or not entry.get("uid") or entry.get("uid") != refs[j].get("uid"):
                    self.links[pos] = None
                continue
            self.links[pos] = i
        self.links = {pos: i for pos, i in self.links.items() if i is not None}
        self.columns = {}
        for p, rows in self.pages.items():
            starts = sorted(rows[j].x for q, j in self.links if q == p)
            # Allow a short final column only with a clear printed gutter.
            self.columns[p] = [
                (x + y) / 2
                for n, (x, y) in enumerate(zip(starts, starts[1:]), 1)
                if y - x > 90
                and (
                    min(n, len(starts) - n) >= 2
                    or all(rows[j].end <= y + 2 for q, j in self.links if q == p and x - 30 <= rows[j].x <= x)
                )
            ]
        self.marks = sorted(self.links, key=self.reading_order)
        for p, j in self.marks:
            self.local[p].append((p, j))

    def reading_order(self, point):
        p, j = point
        first = self.pages[p][j]
        column = sum(first.x > gap for gap in self.columns[p])
        return p, column, first.y, j

    def _repeated(self, p, raw):
        prefix = _key(raw)[:38]
        lo, hi = max(1, p - 4), min(self.a.count, p + 3)
        for k in range(lo, hi + 1):
            if k == p:
                continue
            if k not in self.maindoc:
                self.maindoc[k] = _key(" ".join(t.text for t in self.a.rows(k)))
            if prefix in self.maindoc[k]:
                return True
        return False

    def propose(self):
        for p in self.pages:
            prior = self.intro and self.intro[0] == p
            if not self.local.get(p) and not prior:
                continue
            for rows, text, proof, boundary, shared in _scan_fixed(
                self.a, p, self.text, self.pages[p], self.intro[1] if prior else None
            ):
                if (
                    not _looks_like_work(text, boundary)
                    or _duplicate(text, self.raw)
                    or self._repeated(p, text)
                ):
                    continue
                t = rows[0]
                start = self.positions[id(t)]
                end = self.positions[id(rows[-1])]
                if end[1] + 1 < len(self.pages[p]):
                    following = self.pages[p][end[1] + 1]
                    if (
                        0 < following.y - rows[-1].y < 2.3 * t.size
                        and abs(following.x - t.x) < 35
                        and re.match(r"^(?:Dissertação|Tese|Thèse|Éditions)\b", following.text)
                    ):
                        continue
                if any(start <= point <= end for point in self.local[p]):
                    continue
                if any(
                    len(l.text) > 25
                    and _AUTHOR.match(l.text)
                    and _YEAR.search(l.text)
                    and _YEAR.search(_text(rows[:k]))
                    and re.search(r"[.)]$", rows[k - 1].text)
                    for k, l in enumerate(rows[1:], 1)
                ):
                    continue
                location = self.reading_order(start)
                before = [k for k in self.marks if self.reading_order(k) < location and k[0] >= p - 1]
                after = [k for k in self.marks if self.reading_order(k) > location and k[0] <= p + 1]
                if (
                    not after
                    or not before
                    and (
                        len(after) < 2
                        or not any(h < start and (h[0] == p or h == self.intro) for h in self.headings)
                    )
                ):
                    continue
                prev = before[-1] if before else None
                nxt = after[0]
                neighbours = [self.pages[q][j] for q, j in before[-2:] + after[:2] if q == p or prior]
                if not any(abs(l.x - t.x) < 13 and abs(l.size - t.size) < 1.65 for l in neighbours):
                    continue
                if not any(group[2] in ("Text", "Paragraph", "Reference") for group in proof.values()):
                    continue
                if not any(typ[3] and typ[2] not in ("Page-header", "Page-footer") for typ in proof.values()):
                    continue
                yield dict(
                    page=p,
                    start=start,
                    end=end,
                    prev=prev,
                    nxt=nxt,
                    after=self.links[nxt],
                    shared=shared,
                    before=self.links[prev] if prev else None,
                    rows=rows,
                    text=text,
                    proof=proof,
                )


def _ordered(section, targets):
    """Only reorder continuous ranges in which *every* old work has a unique PDF line."""
    positions = section.anchors
    order = list(range(len(section.refs)))
    spans = []
    for p in {x["page"] for x in targets}:
        indices = [i for i, (q, j) in positions.items() if q == p]
        if not indices:
            continue
        lo, hi = min(indices), max(indices)
        if not all(i in positions for i in range(lo, hi + 1)):
            continue
        spans.append((lo, hi))
    groups = []
    for lo, hi in sorted(spans):
        if groups and lo <= groups[-1][1]:
            groups[-1][1] = max(groups[-1][1], hi)
        else:
            groups.append([lo, hi])
    for lo, hi in groups:
        run = sorted(order[lo : hi + 1], key=lambda i: section.reading_order(positions[i]))
        # Native rows can also be stored right-column first. Do not promote
        # irregular wraps to a global reordering of correctly indexed entries.
        for left, right in zip(run, run[1:]):
            p, j = positions[left]
            q, k = positions[right]
            x, y = section.pages[p][j], section.pages[q][k]
            if p == q and (y.x < x.x - 70 or (y.y < x.y - 4 and y.x < x.x + 70)):
                break
        else:
            order[lo : hi + 1] = run
    return order


def _year(raw):
    text = _CUT.split(raw, 1)[0]
    text = re.split(r"[\[(]1(?:re|ère|a|ª)\s+éd", text, flags=re.I)[0]
    dates = list(_YEAR.finditer(text))
    if not dates:
        return None
    if re.match(r"^[A-ZÀ-Ý][A-ZÀ-Ý .'-]{2,45}$", text[: dates[0].start()]) or re.search(
        r"[A-ZÀ-Ý]\.,?\s+$", text[: dates[0].start()]
    ):
        return dates[0][0]
    for t in dates:
        prefix = text[: t.start()]
        if (
            prefix.endswith("(")
            and not re.search(r"[a-zà-ÿ]{2}\. [A-ZÀ-Ý][a-zà-ÿ]{2} .{10}", prefix)
            and (len(prefix) < 64 or re.search(r"[A-ZÀ-Ý][.,]?\s*\($", prefix))
            and not re.match(r"[-–]\d{4}", text[t.end() :])
        ):
            return t[0]
    imprint = [
        t
        for t in dates
        if text[t.start() - 1 : t.start()] not in ("[", "–", "-")
        and not re.match(r"[-–]\d{4}", text[t.end() :])
    ]
    return (imprint[-1] if imprint else dates[0])[0]


_APA = re.compile(r"^(.{3,500}?)\s*\(((?:1[5-9]|20)\d\d[a-z]?)(?:, [^)]{2,24})?\)[.,:]?\s+(.+)$")
_TITLE = re.compile(r"^(.{5,350}?)[.?]\s+([A-ZÀ-Ý][^:]{1,100}?,\s*.*)$")
_FR_DATE = re.compile(r"^(.{3,390}?),\s*((?:1[5-9]|20)\d\d[a-z]?)[,:.]\s+(?:– )?(.+)$")
_PT_NAMES = re.compile(
    r"([A-ZÀ-Ý][A-ZÀ-Ý’'. -]{0,40},\s*(?:"
    r"(?:[A-ZÀ-Ý]\.\s*){1,7}|[A-ZÀ-Ý](?=;)|"
    r"[A-ZÀ-Ý][a-zà-ÿ’'-]+(?: (?:[A-ZÀ-Ý][a-zà-ÿ’'-]+|de|da|do|dos|das|e)){0,6}"
    r"(?: [A-ZÀ-Ý])?(?=[.;])))"
)


def _pt_head(raw):
    authors = []
    text = raw
    while True:
        found = _PT_NAMES.match(text)
        if not found:
            return None
        authors.append(found[1].strip())
        text = text[found.end() :].lstrip(". ")
        more = re.match(r"(?:;\s*)?et al\.\s+", text)
        if more:
            text = text[more.end() :]
            break
        if text.startswith((";", "&")):
            text = text[1:].strip()
            continue
        break
    text = re.sub(r"^\((?:Org|Coord|Ed)s?\.\)\.\s*", "", text, flags=re.I)
    if not text or not re.match(r"(?:[A-ZÀ-Ý«“‘]|\d{4}[a-z]?\.)", text):
        return None
    return authors, bool(more), text


def _technical_title(body):
    quoted = re.match(r"^[«“](.{6,400}?)[»”]", body)
    if quoted:
        return quoted[1].strip()
    part = re.match(r"^(.{6,400}?)(?:\.\s+(?:[A-ZÀ-ÝА-ЯЁ–\[(]|\d{1,4}\b)|\?\s+[A-ZÀ-ÝА-ЯЁ])", body)
    if part and len(part[1].split()) >= 2:
        t = part[1]
        if re.search(r"\s[A-ZÀ-Ý]$", t):
            return None
        return t + ("?" if body[len(t)] == "?" else "")
    return None


def _parse(a, language, candidate):
    lines, raw = candidate["rows"], candidate["text"]
    proof = candidate["proof"]
    owners = Counter(v[0] for v in proof.values())
    uid = owners.most_common(1)[0][0]
    if language == "ru":
        from .bibliography import _entry

        item = _entry(a, None, lines, raw)
    else:
        from layoutx.latin.bibliography import _entry
        from layoutx.latin.library import Block

        width = a.pages[lines[0].page - 1]["w"]
        blocks = [Block(l, "Reference", uid, l.text, l.text, width) for l in lines]
        item = _entry(a, raw, blocks)
    item.update(
        uid=uid,
        num=None,
        style="authoryear",
        raw=raw,
        confidence={"level": "high", "source": language + "_" + _RULE},
    )
    year = _year(raw)
    if year:
        item["year"] = year
    aa = _APA.match(raw)
    pt = _pt_head(raw) if language == "pt" else None
    fr = _FR_DATE.match(raw) if language == "fr" else None
    body = ""
    if aa and aa[2] == year and not re.search(r"[a-zà-ÿа-я]{4} [a-zà-ÿа-я]{2,}", aa[1]):
        head = re.sub(r"\s*\((?:Org|Ed)s?\.\)\.?$", "", aa[1], flags=re.I).strip()
        item["authors_raw"] = head
        if language == "ru" and re.search("[А-ЯЁ]", head):
            item["authors"] = re.split(r"\s*,\s*(?=[А-ЯЁ][а-яё])", head)
        body = aa[3]
    elif pt:
        names, more, body = pt
        item.update(authors_raw="; ".join(names) + (" et al." if more else ""), authors=names, et_al=more)
        body = re.sub(r"^\d{4}[a-z]?\.\s+", "", body)
    elif fr and fr[2] == year and (fr[1].endswith(".") or int(year[:4]) < 1800):
        head = fr[1]
        item["authors_raw"] = head
        item["authors"] = re.split(r"(?<=\.),\s+(?=[A-ZÀ-Ý])|\s+et\s+(?=[A-ZÀ-Ý])", head)
        body = fr[3]
    elif language == "pt":
        lead = re.match(
            r"^([A-ZÀ-Ý]{3,}, [A-ZÀ-Ý]\., [A-ZÀ-Ý]\.|"
            r"(?:[A-ZÀ-Ý]{3,} (?:[A-ZÀ-Ý]\.){1,5}(?:, )?){1,5}|"
            r"[A-ZÀ-Ý][A-ZÀ-Ý ]{4,40}\.|[A-Z][a-z]{4,} [IVX]+\.)\s+(.+)$",
            raw,
        )
        if lead:
            head = lead[1].rstrip()
            item.update(authors_raw=head, authors=re.split(r", (?=[A-ZÀ-Ý]{3,} )", head))
            body = lead[2]
    elif language == "fr":
        dated = re.match(r"^([A-ZÀ-Ý][A-ZÀ-Ý. et]{3,45}) (\d{4})(?:[-–]\d{4})? (.+)$", raw)
        persons = re.match(r"^((?:[A-ZÀ-Ý ]+, [A-ZÀ-Ý]\., ){2,6})(.+)$", raw)
        if dated:
            item.update(authors_raw=dated[1], authors=[dated[1]], year=dated[2])
            body = dated[3]
            phrase = re.match(r"^(.{10,350}?)(?:\s+dans\s+| in [A-Z]|\. [A-Z])", body)
            if phrase:
                item["title"] = phrase[1].strip(" «»")
        elif persons:
            head = persons[1].rstrip(", ")
            item.update(authors_raw=head, authors=re.split(r"(?<=\.), ", head))
            body = persons[2]
    if body:
        title = _TITLE.match(body)
        detected = _technical_title(body)
        if detected:
            item["title"] = detected
        if title and detected and title[1] in detected:
            source, tail = title[2].split(",", 1)
            if (
                len(source) > 3
                and not source.startswith(("In ", "In:"))
                and re.search(r"\b(?:v|vol|pp?|n)\.\s*\d|^\s*\d+", tail, re.I)
            ):
                item["source"] = source.strip()
            elif item.get("source") and not re.search(r"[A-Za-zÀ-ÿ]{3}", item["source"]):
                item["source"] = None
        elif fr and not item.get("title"):
            t = re.match(r"^(.{8,300}?),\s+[A-ZÀ-Ý][\w-]+,\s+", body)
            if t:
                item["title"] = t[1]
    return item


def _valid(spans, refs):
    for span in spans:
        for field in ("linked_refs", "candidate_refs"):
            for link in span.get(field) or ():
                if not isinstance(link, dict):
                    return False
                i = link.get("index")
                if type(i) is not int or not 0 <= i < len(refs):
                    return False
                if any(key in link and link[key] != refs[i].get(key) for key in ("num", "uid")):
                    return False
    return True


def _proof(a, row, item, index):
    return dict(
        index=index,
        page=item["page"],
        box=item["box"],
        uid=item["uid"],
        quote=item["raw"],
        before_old_index=row["before"],
        after_old_index=row["after"],
        native_rows=[dict(a.location(t), uid=item["uid"], text=t.text) for t in row["rows"]],
        ocr={
            ch: dict(
                uid=value[0],
                block_type=value[1],
                member_type=value[2],
                separate_block=value[3] and not row["shared"],
            )
            for ch, value in row["proof"].items()
        },
    )


def apply(a, meta, language):
    """Insert attested independent entries. Existing references remain intact."""
    refs = meta.get("references") or []
    spans = meta.get("citation_spans") or []
    notes = meta.get("footnote_refs") or []
    if (
        language not in ("pt", "fr", "ru")
        or len(refs) < 3
        or _RULE in a.evidence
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
    if any(
        r.get("style") != "authoryear"
        or r.get("num") is not None
        or not r.get("raw")
        or type(r.get("page")) is not int
        or not 1 <= r["page"] <= a.count
        for r in refs
    ):
        return
    if not _valid(spans, refs):
        return
    band = Band(a, refs)
    rows = list(band.propose())
    if not rows:
        return
    order = _ordered(band, rows)
    rank = {v: i for i, v in enumerate(order)}
    additions = defaultdict(list)
    seen = [_key(n.get("raw")) for n in notes]
    used = set()
    for row in sorted(rows, key=lambda r: band.reading_order(r["start"])):
        left, right = row["before"], row["after"]
        location = band.reading_order(row["start"])
        # Bind leading and trailing page entries to the page they belong to.
        # The following page can itself start with a misplaced header block.
        if left is None and row["page"] <= min(r["page"] for r in refs):
            right = order[0]
        elif row["nxt"][0] > row["page"] and left is not None:
            following = [i for i in order if refs[i]["page"] > row["page"] and rank[i] > rank[left]]
            if following:
                right = following[0]
        elif row["prev"] and row["prev"][0] < row["page"]:
            following = [
                i
                for i in order
                if i in band.anchors
                and refs[i]["page"] == row["page"]
                and band.reading_order(band.anchors[i]) > location
            ]
            if following:
                right = following[0]
        if left is not None and rank[left] >= rank[right]:
            continue
        points = {(row["page"], j) for j in range(row["start"][1], row["end"][1] + 1)}
        if points.intersection(used) or _duplicate(row["text"], seen):
            continue
        additions[right].append(row)
        used.update(points)
        seen.append(_key(row["text"]))
    if not additions:
        return
    final = []
    forward = {}
    entries = []
    for old in order:
        for row in additions.get(old, ()):
            item = _parse(a, language, row)
            entries.append(dict(_proof(a, row, item, len(final)), insert_before_old_index=old))
            final.append(item)
        forward[old] = len(final)
        final.append(refs[old])
    new = deepcopy(spans)
    previous = {}
    for j, span in enumerate(new):
        for field in ("linked_refs", "candidate_refs"):
            for link in span.get(field) or ():
                i = forward[link["index"]]
                link.update(index=i, num=final[i].get("num"), uid=final[i].get("uid"))
        if span != spans[j]:
            previous[str(j)] = spans[j]
    if not _valid(new, final):
        return
    rule = language + "_" + _RULE
    meta["references"] = final
    a.changes["references"] = rule
    if previous:
        meta["citation_spans"] = new
        a.changes["citation_spans"] = rule
    a.evidence[_RULE] = dict(
        rule=rule,
        old_count=len(refs),
        new_count=len(final),
        old_to_new=[forward[j] for j in range(len(refs))],
        old_citations=previous,
        entries=entries,
    )
