"""Resolve Portuguese author-year links after an OCR overlap has been removed.

Use physical PDF lines and their column order.  Author names, dates and
transitions between columns must all be supported by the file itself.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from types import SimpleNamespace

from layoutx.latin.bibliography import _entry
from layoutx.ru.reference_overlap import _manual, _valid

_CITE = "citations_or_footnotes"
_RULE = "pt_pdf_author_year_links"
_YEAR = re.compile(r"(?<![\d./-])(?:19|20)\d{2}(?!\d|\.\d)")
_HEAD = re.compile(r"referências(?: bibliográficas)?", re.IGNORECASE)
_SUR = r"[A-ZÀ-Ý][A-ZÀ-Ý'’\-]+(?: [A-ZÀ-Ý][A-ZÀ-Ý'’\-]+)*(?: JR\.)?"
_NAME = re.compile(r"(" + _SUR + r")[,.]\s*((?:[A-ZÀ-Ý]\.\s*){1,7})")
_START = re.compile(r"^" + _SUR + r"[,\.]\s+[A-ZÀ-Ý]\.")


@dataclass
class _Line:
    rows: list
    col: int

    @property
    def text(self):
        return " ".join(l.text.strip() for l in self.rows)

    @property
    def page(self):
        return self.rows[0].page

    @property
    def y(self):
        return self.rows[0].y

    @property
    def x(self):
        return self.rows[0].x

    @property
    def size(self):
        return self.rows[0].size


@dataclass
class _Work:
    head: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    repeat: list = field(default_factory=list)
    names: list = field(default_factory=list)
    year: str = ""
    access: bool = False
    data: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)


def _fold(s):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFD", str(s)).lower())


def _loc(a, lines):
    return a.location([l for line in lines for l in line.rows])


def _join(lines, witness=""):
    s = ""
    indexes = []
    for i, line in enumerate(lines):
        text = line.text.strip()
        if not text:
            continue
        broken = s.endswith("-") and re.search(r"(\w{2,})-$", s)
        ending = re.match(r"\w+", text)
        pair = (broken[1], ending[0]) if broken and ending else None
        if pair and ("".join(pair) in witness or text[:1].islower() and "-".join(pair) not in witness):
            s = s[:-1]
            indexes = indexes[:-1]
        elif (
            s.endswith(("-", "/"))
            and not s.endswith(" -")
            or re.search(r"(?:https?://|doi\.org/)\S+$", s)
            and text.startswith((".", "/"))
        ):
            pass
        elif s:
            s += " "
            indexes.append(i)
        s += text
        indexes.extend([i] * len(text))
    return s, indexes


def _split(lines, w):
    xs = Counter(round(l.x) for l in lines if 0.47 * w < l.x < 0.625 * w)
    return min((x - 2 for x, n in xs.items() if n >= 3), default=w)


def _cols(lines, split):
    for col in (0, 1):
        blocks = []
        for l in sorted((l for l in lines if (l.x >= split) == col), key=lambda l: (l.y, l.x)):
            if not blocks or abs(blocks[-1].y - l.y) > 2.5:
                blocks.append(_Line([l], col))
            else:
                blocks[-1].rows.append(l)
        for row in blocks:
            row.rows.sort(key=lambda l: l.x)
        if blocks:
            yield blocks


def _section(a, refs):
    start = min(r["page"] for r in refs)
    last = max(r["page"] for r in refs)
    heads = [l for l in a.rows(start) if _HEAD.fullmatch(l.text.strip())]
    if len(heads) != 1 or last <= start:
        return
    head = heads[0]
    hanging = head.text.isupper() and "BIBLIOGR" in head.text
    cols = []
    first_split = None
    for p in range(start, last + 1):
        info = a.pages[p - 1]
        w, h = info["w"], info["h"]
        native = [
            l for l in a.rows(p) if (0.091 if hanging else 0.045) * h < l.y < 0.917 * h and l.text.strip()
        ]
        split = _split(native, w)
        if p == start:
            first_split = split
        if hanging and split == w:
            return
        for col in _cols(native, split):
            if p == start and (hanging or col[0].col == 0):
                col = [l for l in col if l.y > head.y + 5]
            end = next(
                (
                    i
                    for i, l in enumerate(col)
                    if re.match(
                        r"^(?:Notas$|Recebido em:|Aprovado em:|Correspondência$)", l.text, re.IGNORECASE
                    )
                ),
                None,
            )
            if end is not None:
                col = col[:end]
            if col:
                cols.append(col)
    return head, first_split, hanging, cols


def _date(text):
    cleaned = re.sub(r"https?://\S+", "", text)
    years = set(_YEAR.findall(cleaned))
    return next(iter(years)) if len(years) == 1 else None


def _hanging(cols):
    works = []
    for col in cols:
        base = min(l.x for l in col)
        if sum(abs(l.x - base) < 3 for l in col) < 2:
            return
        for i, l in enumerate(col):
            if l.x < base + 5:
                if not re.fullmatch(r"[A-ZÀ-Ý\s’.,;'\-]+(?:\(Eds\)|\(Coord\.\))?[.;]?", l.text):
                    return
                if not works or works[-1].lines:
                    works.append(_Work())
                works[-1].head.append(l)
                continue
            if not works:
                return
            previous = works[-1]
            if previous.lines and (not i or l.y - previous.lines[-1].y > 1.75 * l.size):
                prev = _join(previous.lines)[0]
                if _date(prev) and prev.endswith("."):
                    works.append(_Work(repeat=previous.head or previous.repeat))
            works[-1].lines.append(l)
    return works


def _blocks(cols):
    works = []
    for col in cols:
        for i, l in enumerate(col):
            if not i or l.y - col[i - 1].y > 1.52 * l.size:
                if not _START.match(l.text):
                    return
                works.append(_Work())
            works[-1].lines.append(l)
    return works


def _names(heading):
    names = []
    originals = []
    pos = 0
    while hit := _NAME.match(heading, pos):
        names.append(hit[1])
        originals.append(hit[0].strip())
        pos = hit.end()
        if heading[pos : pos + 2] != "; ":
            break
        pos += 2
    if not names and re.fullmatch(r"[A-ZÀ-Ý ]{3,55}\.", heading):
        institution = heading[:-1]
        names = [
            institution
            if " " not in institution
            else "".join(
                u[0] for u in institution.split() if u not in ("O", "A", "E", "PARA", "DE", "DA", "DO")
            )
        ]
        originals = [heading]
        pos = len(heading)
    return names, originals, heading[:pos].strip()


def _work_data(a, r, old):
    if not r.lines:
        return
    source = r.head + r.lines
    heading = _join(r.head or r.repeat or r.lines)[0]
    witness = " ".join(
        z.get("main_text", "")
        for p in sorted({line.page for line in source})
        for z in a.ocr(p).get("unified", [])
    )
    text = _join(source, witness)[0]
    if not (year := _date(text)):
        return
    names, originals, credit = _names(heading)
    if not names:
        return
    r.names = names
    r.year = year
    r.access = bool(re.search(r"Acesso em:\s*\S{1,9}\s*" + year + r"\b", text, re.IGNORECASE))
    parts = []
    for line in source:
        if not parts or (line.page, line.col) != (parts[-1][0].page, parts[-1][0].col):
            parts.append([])
        parts[-1].append(line)
    locations = [_loc(a, g) for g in parts]
    loc = locations[0]
    if not all(row.get("uid") for row in locations):
        return
    saved = next(
        (
            u
            for u in old
            if _fold(u.get("raw", "")) == _fold(text)
            and u.get("page") == loc["page"]
            and u.get("year") == year
            and u.get("uid") == loc["uid"]
        ),
        None,
    )
    blocks = [SimpleNamespace(line=l, page=l.page, uid=loc["uid"]) for item in source for l in item.rows]
    row = deepcopy(saved) if saved else _entry(a, text, blocks)
    row.update(loc)
    row.update(
        page_end=source[-1].page,
        num=None,
        style="authoryear",
        authors=originals,
        authors_raw=credit,
        year=None if r.access else year,
        et_al=bool(re.match(r"\s*et al\.", heading[len(credit) :], re.IGNORECASE)),
    )
    if not saved:
        row.update(raw=text, confidence={"level": "high", "source": _RULE})
    _imprint(row, _join(r.lines, witness)[0] if r.head or r.repeat else text[len(credit) :].strip())
    r.data = row
    r.evidence = {"locations": locations, "credit": credit, "date": year, "access_date": r.access}
    if r.access:
        row["access_year"] = year
    if r.repeat:
        r.evidence["shared_heading"] = _loc(a, r.repeat)
        row["author_evidence"] = dict(**r.evidence["shared_heading"], quote=credit, rule=_RULE)
    return True


def _imprint(row, text):
    """The first prose phrase follows the printed initials, never the other authors."""
    text = re.sub(r"^(?:et al\.\s+)?(?:[A-ZÀ-Ý]\.\s+)?", "", text)
    # Keep a question followed by its subtitle together unless the next phrase is a journal or a city.
    q = re.search(r"(?:\.(?=\s+(?:\d+\. ed\. )?[A-ZÀ-Ý])|\?(?=\s+[A-ZÀ-Ý][^.]*?(?:,\s*v\.|:\s+)))", text)
    if not q or q.start() < 7:
        return
    title = text[: q.start() + int(q[0] == "?")].strip()
    if len(title) > 300 or _YEAR.search(title):
        return
    rest = text[q.end() :].strip()
    row["title"] = title
    row.update(volume=None, issue=None, pages=None, source=None)
    if re.match(r"(?i)^In:", rest):
        row["source"] = rest[3:].strip().split(". ", 1)[0] if re.match(r"^In: [^.,]+\. ", rest) else None
    else:
        journal = re.match(r"([^,.]{3,94}),(?:\s+[^,.]{1,40},){0,2}\s*(?=[vnp]\.\s*\d)", rest)
        if journal:
            row["source"] = journal[1].strip()
    for key, n in (("volume", "v"), ("issue", "n"), ("pages", "p")):
        hit = re.search(r"(?:^|[,.\s])" + n + r"\.\s*(\d{1,5}(?:[-–]\d{1,5})?)\b", rest)
        if hit:
            row[key] = hit[1]


def _maps(old, works):
    """An old, fused row may map to several works. Never choose one by its year alone."""
    keys = [_fold(w.data["raw"]) for w in works]
    if len(set(keys)) != len(keys):
        return
    result = []
    for r in old:
        x = _fold(r["raw"])
        hits = [j for j, y in enumerate(keys) if x in y or y in x]
        if not hits:
            hits = [
                j
                for j, y in enumerate(keys)
                if r.get("page") == works[j].data["page"]
                and SequenceMatcher(None, x, y, autojunk=False).find_longest_match().size >= 0.68 * len(x)
            ]
        if not hits:
            suffix = re.search(r"\b([A-ZÀ-Ý][A-ZÀ-Ý'-]+,\s*(?:[A-Z]\.\s*)+;?)$", r["raw"])
            if suffix:
                hits = [
                    j
                    for j, w in enumerate(works)
                    if r["page"] == w.data["page"] and _fold(w.data["raw"]).startswith(_fold(suffix[1]))
                ]
        if not hits:
            return
        result.append(hits)
    return result


def _body(a, section):
    head, split, hanging, _ = section
    for p in range(a.start, head.page + 1):
        page = a.pages[p - 1]
        lines = [l for l in a.rows(p) if 0.04 * page["h"] < l.y < 0.94 * page["h"] and l.text.strip()]
        boundary = (
            _split(lines, page["w"]) if not hanging and split < a.pages[head.page - 1]["w"] else page["w"]
        )
        if p == head.page:
            lines = [l for l in lines if l.y < head.y - 1 and l.x < boundary]
        rows = [line for col in _cols(lines, boundary) for line in col]
        text, index = _join(rows)
        yield p, rows, text, index


def _literal(s):
    return re.escape(re.sub(r" JR\.$", "", s)).replace("’", r"['’]").replace(r"\ ", r"\s+")


def _options(works):
    sep = r"(?:\s*[,;]\s*|\s+(?:e|&)\s*)"
    end = r"(?P<end>\s*\(\s*|\s*,\s*|\s+)$"
    emph = r"(?:,?\s*(?:et al\.?|e col\.|e colaboradores))"
    for j, w in enumerate(works):
        tokens = [_literal(n) for n in w.names]
        exact = [sep.join(tokens)]
        if len(tokens) > 2:
            exact.append(sep.join(tokens[:2]))
        if len(tokens) > 1 or w.data["et_al"]:
            exact.insert(0, tokens[0] + emph)
        if len(tokens) == 1 and w.data["et_al"]:
            exact = [tokens[0] + emph]
        for s in exact:
            yield re.compile(r"(?<![\w'’-])" + s + end, re.IGNORECASE), j, False
        if len(tokens) == 2:
            yield (
                re.compile(
                    r"(?<![\w'’-])(?P<variant>[A-ZÀ-Ý][\w'’-]{3,})" + sep + tokens[1] + end, re.IGNORECASE
                ),
                j,
                True,
            )


def _cite_options(before, year, options, works):
    found = []
    for pat, j, variant in options:
        hit = pat.search(before)
        if not hit:
            continue
        w = works[j]
        if variant:
            x, y = _fold(hit["variant"]), _fold(w.names[0])
            if x == y or year != w.year:
                continue
            if not (
                len(x) >= 5
                and SequenceMatcher(None, x, y).ratio() >= 0.88
                or " " in w.names[0]
                and x == _fold(w.names[0].split()[0])
            ):
                continue
        mismatch = year != w.year
        if mismatch and len(w.names) == 1:
            continue
        if hit["end"].isspace() and not re.search(r"[A-ZÀ-Ý]{3,}.*et al\.", hit[0]):
            continue
        found.append((hit.start(), mismatch, variant, j, "(" in hit["end"]))
    if not found:
        return
    found.sort()
    if len(found) > 1 and found[0][:3] == found[1][:3]:
        return
    return found[0]


def _line_location(a, lines):
    # The article's default minimum IoU discards single native lines inside large tables.
    segment = [l for l in lines if l.col == lines[0].col]
    loc = _loc(a, segment)
    if loc["uid"]:
        return loc
    x, y, r, b = loc["box"]
    boxes = []
    for z in a.ocr(loc["page"]).get("unified", []):
        if not z.get("uid") or not z.get("box"):
            continue
        x0, y0, r0, b0 = z["box"]
        coverage = (
            max(0, min(r, r0) - max(x, x0)) * max(0, min(b, b0) - max(y, y0)) / max(1, (r - x) * (b - y))
        )
        if coverage > 0.78:
            boxes.append(((r0 - x0) * (b0 - y0), z["uid"]))
    if boxes:
        loc["uid"] = min(boxes)[1]
    else:
        key = _fold(_join(segment)[0])
        matches = [
            z["uid"]
            for z in a.ocr(loc["page"]).get("unified", [])
            if z.get("uid")
            and z.get("type") in ("Picture", "Table", "Text")
            and len(key) >= 16
            and key in _fold(z.get("main_text") or "")
        ]
        if len(matches) == 1:
            loc["uid"] = matches[0]
    return loc


def _quote(s, start, end, narrative):
    tail = re.match(r"(?:,\s*p+\.\s*\d+(?:[-–]\d+)?)?\)", s[end:])
    if tail and narrative:
        return start, end + tail.end()
    if tail and start > 0 and s[start - 1] == "(":
        return start - 1, end + tail.end()
    if tail:
        bracket = s.rfind("(", max(0, start - 95), start)
        if bracket >= 0 and re.fullmatch(r"[^();]*?\bapud\s+", s[bracket + 1 : start], re.IGNORECASE):
            return bracket, end + tail.end()
    return start, end


def _span(a, rows, s, index, start, end, authors, years, targets, works, kind):
    source = rows[index[start] : index[end - 1] + 1]
    loc = _line_location(a, source)
    left = max(0, start - 175)
    right = min(len(s), end + 175)
    for marker in (". ", "! ", "? "):
        previous = s.rfind(marker, left, start)
        following = s.find(marker, end, right)
        if previous >= left:
            left = previous + 2
        if following >= 0:
            right = following + 1
    left = min(left, start)
    raw = s[left:right]
    links = [{"index": j, "num": works[j].data["num"], "uid": works[j].data["uid"]} for j in targets]
    span = dict(
        **loc,
        kind=kind,
        raw=raw,
        sentence=raw,
        citation_text=s[start:end],
        offset=[start - left, end - left],
        authors=[authors],
        year=years[0],
        linked_refs=links,
        n_candidates=len(links),
        confidence="exact" if links else "unlinked",
    )
    if len(years) > 1:
        span["years"] = years
    if source[-1].col != source[0].col:
        span["continuation"] = _line_location(a, [l for l in source if l.col != source[0].col])
    return span


def _spans(a, works, section):
    options = list(_options(works))
    spans = []
    uncertain = []
    for p, rows, s, index in _body(a, section):
        for hit in _YEAR.finditer(s):
            lo = max(0, hit.start() - 135)
            before = s[lo : hit.start()]
            q = _cite_options(before, hit[0], options, works)
            if not q:
                continue
            start, mismatch, variant, j, narrative = q
            w = works[j]
            authors = before[start:].rstrip(", (")
            start += lo
            years = [hit[0]]
            end = hit.end()
            targets = [] if mismatch or variant else [j]
            if narrative:
                extra = re.match(r",\s*((?:19|20)\d{2})\)", s[end:])
                if extra:
                    extra_hits = [t for t, v in enumerate(works) if v.year == extra[1] and v.names == w.names]
                    if len(extra_hits) != 1 or not targets:
                        return
                    targets.extend(extra_hits)
                    years.append(extra[1])
                    end += extra.end() - 1
                if s[end : end + 1] != ")":
                    return
            start, end = _quote(s, start, end, narrative)
            span = _span(
                a,
                rows,
                s,
                index,
                start,
                end,
                authors,
                years,
                targets,
                works,
                "narrative" if narrative else "parenthetical",
            )
            if not span.get("uid"):
                return
            if mismatch or variant:
                uncertain.append(
                    {
                        "index": len(spans),
                        "page": p,
                        "uid": span["uid"],
                        "text": span["citation_text"],
                        "ref_index": j,
                        "ref_page": w.data["page"],
                        "ref_uid": w.data["uid"],
                        "credit": w.data["authors_raw"],
                        "year": w.year,
                        "reason": "name" if variant else "year",
                    }
                )
            spans.append(span)
    return spans, uncertain


def _span_map(old, spans):
    """Every old quote must be recoverable in the original, even a grouped or clipped occurrence."""
    result = []
    keys = [_fold(s["citation_text"]) for s in spans]
    for c in old:
        key = _fold(c.get("citation_text") or "")
        if len(key) < 5:
            return
        matches = []
        for i, k in enumerate(keys):
            if key in k:
                matches.append([i])
            elif key.startswith(k):
                suffix = key[len(k) :]
                for j in range(i + 1, min(i + 10, len(keys))):
                    if not suffix.startswith(keys[j]) or spans[i]["page"] != spans[j]["page"]:
                        break
                    suffix = suffix[len(keys[j]) :]
                    if not suffix:
                        matches.append(list(range(i, j + 1)))
                        break
        if not matches:
            return
        candidates = [t for t in matches if abs(spans[t[0]]["page"] - c["page"]) <= 1]
        if not candidates:
            return

        def similarity(t, previous=c):
            item = spans[t[0]]
            a, b = previous.get("offset") or (0, 0)
            x, y = item["offset"]
            old = previous.get("raw") or ""
            score = SequenceMatcher(
                None,
                _fold(old[max(0, a - 75) : b + 75]),
                _fold(item["raw"][max(0, x - 75) : y + 75]),
                autojunk=False,
            ).ratio()
            return (
                score
                + 0.08 * (item["page"] == previous["page"])
                + 0.04 * (item["kind"] == previous.get("kind"))
            )

        result.append(max(candidates, key=similarity))
    return result


def _pending(a, m):
    ov = a.evidence.get("reference_overlap") or {}
    old = ov.get("unresolved") or []
    if not old or ov.get("rule") != "pt_verified_reference_overlap":
        return
    first = old[0]
    message = (
        f"第 {first['page']} 页「{first['text']}」等 {len(old)} 处引文旧关联与原刊书目不符。"
        "已保留引文和旧关联记录，需核对出处。"
    )
    if a.flags.get(_CITE) != message:
        return
    refs = m.get("references") or []
    spans = m.get("citation_spans") or []
    latest = ov
    if header := a.evidence.get("header_works"):
        if header.get("old_count") != ov.get("new_count"):
            return
        latest = header
    if (
        getattr(a, "incomplete_source", False)
        or m.get("manual")
        or m.get("manual_note")
        or m.get("protected")
        or set(getattr(a, "protected", ()) or ()) & {"references", "citation_spans", _CITE}
        or "references" in a.flags
        or "references" in a.absences
        or _CITE in a.absences
        or a.evidence.get("pt_more_links")
        or a.evidence.get("collection_entries")
        or len(refs) < 15
        or len(refs) != latest.get("new_count")
        or not spans
        or any(
            not isinstance(r, dict) or _manual(r) or r.get("source_review") or not r.get("page")
            for r in refs + spans
        )
        or any(r.get("style") != "authoryear" or r.get("num") is not None or not r.get("raw") for r in refs)
        or any(s.get("kind") not in ("parenthetical", "narrative") or s.get("linked_notes") for s in spans)
        or not _valid(spans, refs)
    ):
        return
    if not all(
        0 <= item["citation"] < len(spans) and spans[item["citation"]]["citation_text"] == item["text"]
        for item in old
    ):
        return
    return refs, spans, old


def _review(uncertain):
    grouped = defaultdict(list)
    for u in uncertain:
        grouped[u["ref_index"]].append(u)
    messages = []
    for group in grouped.values():
        u = group[0]
        pages = "、".join(map(str, sorted({x["page"] for x in group})))
        when = "年份" if u["reason"] == "year" else "作者写法"
        messages.append(
            f"第 {pages} 页「{u['text']}」共 {len(group)} 处与第 {u['ref_page']} 页书目"
            f"「{u['credit']} {u['year']}」{when}不一致，已保留原文，未强行关联，待核。"
        )
    return "".join(messages)


def apply(a, m, language):
    if language != "pt" or not (prior := _pending(a, m)):
        return
    refs, spans, old_conflicts = prior
    section = _section(a, refs)
    if not section:
        return
    head, _, hanging, cols = section
    works = (_hanging if hanging else _blocks)(cols)
    if not works or abs(len(works) - len(refs)) > len(refs) * 0.15:
        return
    if not all(_work_data(a, w, refs) for w in works):
        return
    mapping = _maps(refs, works)
    result = _spans(a, works, section)
    if not mapping or not result:
        return
    updated, uncertain = result
    if not updated or len(updated) < 0.67 * len(spans):
        return
    citation_map = _span_map(spans, updated)
    if not citation_map:
        return
    matched = {link["index"] for s in updated for link in s["linked_refs"]}
    # An inferred hanging-name continuation or a previously missing work requires
    # a second, independent witness in the article's text.
    old_targets = {j for hits in mapping for j in hits}
    if any(j not in matched and (w.repeat or j not in old_targets) for j, w in enumerate(works)):
        return
    final = [w.data for w in works]
    if not _valid(updated, final) or not all(
        s["raw"][slice(*s["offset"])] == s["citation_text"] for s in updated
    ):
        return
    conflicts = []
    for c in old_conflicts:
        positions = citation_map[c["citation"]]
        conflicts.append(
            {
                "previous": c,
                "now": positions,
                "resolved": all(bool(updated[i]["linked_refs"]) for i in positions),
            }
        )
    for s in updated:
        access = [link["index"] for link in s["linked_refs"] if works[link["index"]].access]
        if access:
            s["confidence"] = "partial"
            s["access_year_links"] = access
    proof = {
        "rule": _RULE,
        "heading": a.location(head),
        "mode": "hanging" if hanging else "paragraphs",
        "prior_references": refs,
        "prior_citations": spans,
        "reference_map": mapping,
        "citation_map": citation_map,
        "locations": [w.evidence for w in works],
        "previous_flag": a.flags[_CITE],
        "reviewed": conflicts,
        "pending": uncertain,
        "inserted": sorted(set(range(len(works))) - old_targets),
    }
    proof["prior_evidence"] = {k: a.evidence.get(k) for k in ("references", "citation_spans")}
    a.evidence["pt_more_links"] = proof
    m["references"], m["citation_spans"] = final, updated
    a.changes.update(references=_RULE, citation_spans=_RULE)
    for key, record in (("references", final[0]), ("citation_spans", updated[0])):
        a.evidence[key] = {k: record[k] for k in ("page", "box", "uid")}
        a.evidence[key].update(rule=_RULE, quote=(record.get("citation_text") or record["raw"])[:350])
    if uncertain:
        a.flags[_CITE] = _review(uncertain)
    else:
        a.flags.pop(_CITE)
    _end_credits(a, m, section, works)


def _body_calls(a, section, n):
    marks = []
    for p, rows, text, index in _body(a, section):
        for hit in re.finditer(r"\b([^\W\d_]{4,})\." + n + r"(?!\d)", text):
            word = hit[1]
            matching = [
                z
                for z in a.ocr(p).get("unified", [])
                if z.get("uid")
                and z.get("type") == "Text"
                and re.search(re.escape(word) + r"\.\s*<sup>" + n + r"</sup>", z.get("main_text") or "")
            ]
            if len(matching) != 1:
                continue
            loc = _line_location(a, [rows[index[hit.start()]]])
            if loc.get("uid") != matching[0]["uid"]:
                continue
            marks.append(dict(**loc, marker=n, quote=text[max(0, hit.start() - 72) : hit.end()]))
    return marks


def _end_credits(a, m, section, works):
    """Post-bibliography notes on the article's origin, funding and contributions."""
    if (
        m.get("footnote_refs")
        or "footnote_refs" in (getattr(a, "protected", ()) or ())
        or "footnote_refs" in a.absences
        or "footnote_refs" in a.flags
    ):
        return
    end = works[-1].lines[-1]
    p = end.page
    native = sorted([l for l in a.rows(p) if end.y + 5 < l.y < a.pages[p - 1]["h"] * 0.92], key=lambda l: l.y)
    if len(native) < 3 or native[0].text.strip().lower() != "notas":
        return
    sections = []
    for line in native[1:]:
        if hit := re.match(r"^(\d+)\s+", line.text):
            if int(hit[1]) != len(sections) + 1:
                return
            sections.append([])
        if not sections or line.size >= native[0].size:
            return
        sections[-1].append(_Line([line], 0))
    if len(sections) != 2:
        return
    notes = []
    details = []
    for i, lines in enumerate(sections, 1):
        n = str(i)
        raw = _join(lines)[0][len(n) :].strip()
        loc = _line_location(a, lines)
        if not raw.endswith(".") or not loc.get("uid"):
            return
        block = next((z for z in a.ocr(p).get("unified", []) if z.get("uid") == loc["uid"]), None)
        if not block:
            return
        marker = "<sup>" + n + "</sup>"
        reading = block.get("main_text") or ""
        if marker not in reading or _fold(raw) != _fold(reading.split(marker)[-1]):
            return
        if i == 1:
            if not (
                re.search(r"tese de doutorado", raw, re.IGNORECASE)
                and re.search(r"financiamento|conflito de interesses", raw, re.IGNORECASE)
            ):
                return
            role = "origin_and_disclosures"
        else:
            authors = [
                r.get("name", "") for r in m.get("authors", []) if isinstance(r, dict) and r.get("name")
            ]
            if not (
                len(authors) >= 2
                and all(x.split()[-1] + ":" in raw for x in authors)
                and re.search(r"concepção do projeto|redação do artigo", raw, re.IGNORECASE)
            ):
                return
            role = "author_contributions"
        calls = _body_calls(a, section, n)
        blocks = [SimpleNamespace(line=l, page=p, uid=loc["uid"]) for line in lines for l in line.rows]
        entry = _entry(a, raw, blocks, note=n)
        entry.update(**loc, page_end=p, role=role, confidence={"level": "high", "source": _RULE})
        notes.append(entry)
        details.append(dict(**loc, num=n, role=role, call=calls[0] if len(calls) == 1 else None))
    a.evidence["pt_more_links"]["end_credits"] = {"heading": a.location(native[0]), "items": details}
    a.evidence["footnote_refs"] = dict(**_line_location(a, sections[0]), quote=notes[0]["raw"], rule=_RULE)
    a.changes["footnote_refs"] = _RULE
    m["footnote_refs"] = notes
