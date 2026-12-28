"""Reconcile numbered notes with the printed note band and the body callouts.

A gap in numbering is only a search hint. A note needs a native start, a
coherent end and independent confirmation by either OCR or existing text.
Do not turn bibliography numbers or a list of answer choices into notes.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass

from layoutx.ru.source import join

_START = re.compile(r"^([1-9]\d{0,2})([.)]?)(?:\s+|(?=[A-ZÀ-ÝА-ЯЁ«]))(\S.+)$")
_TAG = re.compile(r"</?(?:sup|sub|i|b|em|strong|u)>", re.I)
_INITIAL = re.compile(r"^\s*(?:<sup>\s*([1-9]\d{0,2})\s*</sup>|\$\s*\^\{([1-9]\d{0,2})\}\s*\$)\s*")
_TERM = re.compile(r"[.?!»…)\]”’\"']\s*$")
_BAD = re.compile(r"[\x00\ufffd\ue000-\uf8ff□☐]")
_BOUNDARY = re.compile(
    r"(?i)^(?:references|bibliographie|références(?: bibliographiques)?|bibliografia|referências(?: bibliográficas)?|литература|список (?:использованной )?литературы|примечания|notes|notas|anexo|annexe|apêndice)\s*[.:]?$"
)
_NOISE = re.compile(
    r"(?i)^(?:fig(?:ure)?|page|tableau|tabela|таблица|рис)\.?\s+\d|^©|(?:[Ee]-?mail|doi|issn|isbn)\s*[:.]\s*|___+|\b(?:[Aa]ccept[ée]e?|[Rr]ecebido em)\b"
)


def _key(text):
    return "".join(
        c
        for c in unicodedata.normalize("NFKD", _TAG.sub("", text or "")).casefold()
        if c.isalnum() and c not in "ꜥʿʾʼ"
    )


def _body(text, num):
    matched = _INITIAL.match(text)
    if matched and str(num) in matched.groups():
        return text[matched.end() :]
    return text


def _integer(row):
    s = str(row.get("num") or "")
    return int(s) if re.fullmatch(r"[1-9]\d{0,2}", s) else 0


@dataclass
class Start:
    number: int
    punct: str
    lines: list
    text: str
    stop: int = 0

    @property
    def line(self):
        return self.lines[0]

    @property
    def page(self):
        return self.line.page

    def similar(self, other):
        return (
            self.punct == other.punct
            and abs(self.line.size - other.line.size) < 0.9
            and (self.page != other.page or abs(self.line.x - other.line.x) < 12)
        )


def _starts(a, language, low, high):
    """Keep each physical block separate from the header, main text and other columns."""
    first = getattr(a, "article_start", None) or a.start
    last = min(a.count, getattr(a, "article_end", None) or a.count)
    calls = defaultdict(list)
    points = defaultdict(list)
    for p in range(first, last + 1):
        sheet = a.pages[p - 1]
        raised = sheet.get("note_markers") or sheet.get("superscripts") or {}
        rows = a.rows(p)
        for i, row in enumerate(rows):
            m = _START.match(row.text)
            for n in re.findall(r"(?<!\d)[1-9]\d{0,2}(?!\d)", raised.get(str(i), [""])[0]):
                if not (m and m[1] == n) and not row.text.startswith(n + " ") and len(row.text) >= 14:
                    calls[int(n)].append(row)
            if (
                not m
                or not low <= int(m[1]) <= high
                or not 5.0 <= row.size <= 13.5
                or row.y < sheet["h"] * 0.035
            ):
                continue
            if _BOUNDARY.match(m[3]):
                continue
            region = [row]
            stop = 0
            for l in rows[i + 1 : i + 45]:
                if (
                    l.block == region[-1].block
                    and abs(l.y - region[-1].y) <= row.size * 0.28
                    and -2 <= l.x - region[-1].end < row.size * 2
                    and abs(l.size - row.size) < 0.7
                    and l.x < sheet["w"] * 0.9
                ):
                    region.append(l)
                    continue
                if (
                    l.y <= region[-1].y + row.size * 0.34
                    or abs(l.x - row.x) > max(32, 3.1 * row.size)
                    or abs(l.size - row.size) > 0.85
                    or l.y - region[-1].y > row.size * 2.0
                    or l.y > sheet["h"] * 0.966
                ):
                    break
                if nxt := _START.match(l.text):
                    stop = int(nxt[1])
                    break
                if (
                    _BOUNDARY.match(l.text)
                    or _NOISE.match(l.text)
                    or (
                        l.text.isnumeric()
                        and (l.block != region[-1].block or not re.fullmatch(r"(?:18|19|20)\d\d", l.text))
                    )
                ):
                    break
                region.append(l)
            text = join(
                [m[3]] + [l.text for l in region[1:]], article=a if language == "ru" else None
            ).lstrip("\x07 \t")
            points[int(m[1])].append(Start(int(m[1]), m[2], region, text, stop))
    return points, calls


def _anchor(note, x):
    value = _key(_body(note.get("raw") or "", x.number))
    start = _key(x.text)
    if not value or not start or x.page != note.get("page"):
        return False
    shortest = min(28, len(value), len(start))
    return shortest >= 4 and value[:shortest] == start[:shortest]


def _call(a, x, calls):
    candidates = [
        l for l in calls.get(x.number, []) if l.page < x.page or (l.page == x.page and l.y + 5 < x.line.y)
    ]
    if not candidates:
        return None
    filtered = [
        l for l in candidates if l.size > x.line.size - 0.35 and not l.text.lstrip().startswith(str(x.number))
    ]
    return filtered[-1] if filtered else None


def _reading(a, p):
    return _key(" ".join(l.text for l in a.ocr_lines(p)))


def _channels(a, p, ocr):
    if ("boxes", p) not in ocr:
        from layoutx.latin.readings import members

        boxes = defaultdict(list)
        for c, l, *_ in members(a, p):
            boxes[c].append(l)
        ocr["boxes", p] = {
            k: [l.text for l in sorted(rows, key=lambda l: (l.y, l.x))] for k, rows in boxes.items()
        }
    return ocr["boxes", p]


def _spacing(a, x, ocr):
    """Some native text layers separate every syllable. Keep the exact printed letters."""
    if not re.search(r"(?:\b[a-zà-ÿ]{1,3} ){5}|(?:\b[a-zà-ÿ] ){4}", x.text, re.I):
        return x.text
    from dataclasses import replace
    from layoutx.latin.pt_review import _respaced

    body = re.sub(r"^[-–—]\s+", "", x.text)
    found = _respaced([replace(x.line, text=body)], _channels(a, x.page, ocr))
    if found:
        return found
    if not re.search(r"(?:\b[a-zà-ÿ]{1,3} ){7}|(?:\b[a-zà-ÿ] ){4}", x.text, re.I):
        return x.text


def _support(a, x, ocr):
    if x.page not in ocr:
        ocr[x.page] = _reading(a, x.page)
    merged = ocr[x.page]
    s = _key(x.text)
    if not s:
        return
    if str(x.number) + s in merged:
        return "full_ocr"
    if len(s) > 31 and s in merged:
        return "text_ocr"
    if len(s) >= 56 and str(x.number) + s[:22] in merged and s[-22:] in merged:
        begin = merged.index(str(x.number) + s[:22])
        last = merged.find(s[-22:], begin) - begin + 22
        if abs(last - len(s) - len(str(x.number))) <= max(3, len(s) * 0.026):
            return "ends_ocr"
    if len(s) >= 18:
        views = [_key(" ".join(group)) for group in _channels(a, x.page, ocr).values()]
        if sum(v.count(s) == 1 for v in views) >= 2 and any(str(x.number) + s in v for v in views):
            return "two_ocr"


def _entry(a, language, x, raw, old=None):
    if language == "ru":
        from layoutx.ru.bibliography import _entry as make

        row = make(a, str(x.number), x.lines, raw, note=True)
    else:
        from layoutx.latin.bibliography import _entry as make
        from layoutx.latin.library import Block

        blocks = [Block(l, "Footnote", None, l.text, l.text, a.pages[l.page - 1]["w"]) for l in x.lines]
        row = make(a, raw, blocks, note=str(x.number))
    if old:
        row = {**old, **row, "num": old.get("num"), "uid": old.get("uid") or row.get("uid")}
    level = "low" if re.search(r"[\x00\ufffd□☐]", raw) else "mid"
    row["confidence"] = {"level": level, "source": language + "_verified_note_band"}
    return row


def _related_reference(x, refs):
    """Avoid adding a numbered bibliography to the notes of a different section."""
    text = _key(x.text)[:34]
    return any(
        r.get("page") == x.page
        and r.get("style") in ("numbered", "bracketed")
        and _integer(r) == x.number
        and text in _key(r.get("raw"))
        for r in refs
    )


def _position(items, x):
    # Preserve all existing notes in the same order. Neighbours can be on the previous page.
    earlier = [
        j
        for j, n in enumerate(items)
        if n.get("page", 0) < x.page or n.get("page") == x.page and 0 < _integer(n) < x.number
    ]
    later = [
        j
        for j, n in enumerate(items)
        if n.get("page", 0) > x.page or n.get("page") == x.page and _integer(n) > x.number
    ]
    i = max(earlier, default=-1) + 1
    if i <= min(later, default=len(items)):
        return i


def _between(x, anchors, calls, a):
    nearby = {
        i: q
        for i, q in anchors.items()
        if 0 < abs(x.number - i) <= 18
        and x.similar(q)
        and ((q.page, q.line.y) < (x.page, x.line.y)) == (i < x.number)
    }
    if len(nearby) < 2:
        return
    prev = max((i for i in nearby if i < x.number), default=0)
    after = min((i for i in nearby if i > x.number), default=0)
    on_page = sum(q.page == x.page for q in nearby.values())
    call = _call(a, x, calls)
    tail = False
    if prev and not after and not on_page and call and prev == x.number - 1:
        last = nearby[prev]
        continuation = (
            x.page == last.page + 1
            and x.line.y < a.pages[x.page - 1]["h"] * 0.25
            and x.stop == x.number + 1
            and last.line.y > 0.72 * a.pages[last.page - 1]["h"]
            and last.number - 1 in nearby
            and abs(last.line.x - x.line.x) < 8
        )
        margin = (
            x.page - last.page <= 2
            and abs(last.line.x - x.line.x) < 6
            and x.page == call.page
            and last.line.y > 0.65 * a.pages[last.page - 1]["h"]
            and x.line.y > 0.72 * a.pages[x.page - 1]["h"]
            and call.size >= x.line.size + 1
            and len(nearby) >= 3
            and not x.punct
        )
        tail = bool(continuation or margin)
    if not prev or not after:
        if not call or min(abs(x.number - i) for i in nearby) > 4 or not (on_page or tail):
            return
    if not call and (on_page < 2 or not prev or not after or after - prev > 6):
        return
    if (
        not on_page
        and not tail
        and (not call or call.page != x.page or x.line.y < 0.54 * a.pages[x.page - 1]["h"])
    ):
        return
    if x.line.y < a.pages[x.page - 1]["h"] * 0.45 and not (on_page or tail):
        return
    return (prev, after, call, on_page)


def _loc(a, x, action, **kw):
    return dict(a.location(x.lines), number=x.number, action=action, **kw)


def _prefix(raw, x, y):
    """The suffix must actually belong to the following *printed* note."""
    if not (x.page == y.page and x.stop == y.number and x.similar(y)):
        return
    pattern = (
        rf"(?<![\w.])(?:<sup>\s*{y.number}\s*</sup>|\$\s*\^\{{{y.number}\}}\s*\$|{y.number}[.)]?)(?=\s*\S)"
    )
    raw = _body(raw, x.number)
    body = _key(x.text)
    target = _key(y.text)
    if len(body) < 4 or len(target) < 4:
        return
    for m in re.finditer(pattern, raw):
        before, after = raw[: m.start()].rstrip(), raw[m.end() :].strip()
        tail = _key(after)
        if not tail or not (tail.startswith(target[:38]) or (len(tail) > 20 and target.startswith(tail))):
            continue
        if _key(before) == body:
            return before
    # A raised tens digit can be lost by one OCR channel. Both complete
    # printed notes must already have been found in the native row sequence.
    if y.number >= 10 and len(target) > 25:
        for m in re.finditer(
            rf"(?<!\w)(?:<sup>{y.number % 10}</sup>|\$\s*\^\{{{y.number % 10}\}}\s*\$)\s+", raw
        ):
            if _key(raw[: m.start()]) == body and _key(raw[m.end() :]) == target:
                return raw[: m.start()].rstrip()


def _trim(a, language, items, anchors, changes):
    for j, note in enumerate(items):
        i = _integer(note)
        if (
            not i
            or i not in anchors
            or i + 1 not in anchors
            or note.get("manual")
            or note.get("source_review")
        ):
            continue
        x, y = anchors[i], anchors[i + 1]
        if x.page != note["page"] or note.get("page_end", x.page) != x.page:
            continue
        raw = note["raw"]
        if not (prefix := _prefix(raw, x, y)):
            continue
        items[j] = _entry(a, language, x, prefix, note)
        changes.append(_loc(a, x, "trim", before=raw, following=y.number))


def _unpack(a, language, items, points, calls, anchors, refs, changes):
    """Partition a compound note only when every character belongs to a verified part."""
    ocr = {}
    counts = Counter(_integer(u) for u in items)
    for note in list(items):
        i = _integer(note)
        x = anchors.get(i)
        if not x or x.stop != i + 1 or note.get("manual") or note.get("source_review"):
            continue
        old = _key(_body(note["raw"], i))
        first = _key(x.text)
        if len(first) < 4:
            continue
        if not old.startswith(first + str(i + 1)):
            # A Greek omicron inside a polytonic quotation is often read as
            # Latin o. Only accept it with two independent readings and an
            # otherwise letter-for-letter match of the entire note sequence.
            if (
                "ο" not in first
                or _support(a, x, ocr) != "two_ocr"
                or old[: len(first)] != first.replace("ο", "o")
                or not old[len(first) :].startswith(str(i + 1))
            ):
                continue
        pending = old[len(first) :]
        chain = []
        last = x
        for k in range(i + 1, min(i + 26, 1000)):
            if not pending or counts[k] > 1:
                break
            choices = []
            for nxt in points.get(k, []):
                if (
                    not nxt.similar(last)
                    or nxt.page < last.page
                    or nxt.page > min(last.page + 1, note.get("page_end") or x.page)
                ):
                    continue
                if nxt.page == last.page and (nxt.line.y <= last.line.y or last.stop != k):
                    continue
                if nxt.page > last.page and (
                    last.stop or last.lines[-1].y < a.pages[last.page - 1]["h"] * 0.68
                ):
                    continue
                token = str(k) + _key(nxt.text)
                if len(_key(nxt.text)) < 4 or not pending.startswith(token):
                    continue
                if k in anchors and anchors[k] != nxt:
                    continue
                if k not in anchors and (
                    counts[k]
                    or _related_reference(nxt, refs)
                    or _BAD.search(nxt.text)
                    or _NOISE.search(nxt.text)
                ):
                    continue
                call = _call(a, nxt, calls)
                if k not in anchors and not (call and _support(a, nxt, ocr)):
                    continue
                choices.append((nxt, token, call))
            if len(choices) != 1:
                break
            last, token, call = choices[0]
            chain.append((last, call))
            pending = pending[len(token) :]
        if pending or not chain or not _support(a, x, ocr):
            continue
        group = list(items)
        index = group.index(note)
        group[index] = _entry(a, language, x, x.text, note)
        additions = []
        for nxt, call in chain:
            if nxt.number in anchors:
                continue
            pos = _position(group, nxt)
            if pos is None:
                break
            text = _spacing(a, nxt, ocr) if language == "pt" else nxt.text
            if not text:
                break
            group.insert(pos, _entry(a, language, nxt, text))
            additions.append(
                _loc(
                    a,
                    nxt,
                    "add",
                    between=[i, last.number],
                    basis="verified_sequence",
                    call=dict(a.location(call), quote=call.text[:180]),
                    spacing=text != nxt.text,
                )
            )
        else:
            items[:] = group
            changes.append(_loc(a, x, "trim", before=note["raw"], following=last.number))
            changes.extend(additions)
            for nxt, _ in chain:
                anchors[nxt.number] = nxt
                counts[nxt.number] = 1


def _add(a, language, items, points, calls, anchors, refs, changes):
    used = {_integer(u) for u in items}
    ocr = {}
    low, high = min(anchors), max(anchors)
    for number in sorted(points):
        if number in used or not max(1, low - 4) <= number <= high + 4:
            continue
        found = []
        for x in points[number]:
            if (
                len(x.lines) >= 44
                or not 4 <= len(x.text) <= 2200
                or not x.text[:1].strip()
                or not re.search(r"[^\W\d_]{2}", x.text)
            ):
                continue
            if _BAD.search(x.text) or _NOISE.search(x.text) or _related_reference(x, refs):
                continue
            context = _between(x, anchors, calls, a)
            if not context:
                continue
            prev, after, call, local = context
            ibid = bool(re.fullmatch(r"(?i)Ibid\.?", x.text))
            if x.stop not in (0, number + 1) or not (x.stop or _TERM.search(x.text) or ibid):
                continue
            if not x.stop and re.search(r"(?i)\b(?:p|pp|vol|с|стр|т|no|n)\.$", x.text):
                continue
            proof = _support(a, x, ocr)
            if not proof or proof not in ("full_ocr", "two_ocr") and not call:
                continue
            if (not x.stop and not call) or len(x.text) < 12 and not (call and local and (x.stop or ibid)):
                continue
            if (
                not x.stop
                and x.line.y < 0.40 * a.pages[x.page - 1]["h"]
                and local < 2
                and not (local == 1 and prev and x.number == prev + 1 and len(x.lines) >= 4)
            ):
                continue
            found.append((x, call, prev, after, proof))
        if len(found) != 1:
            continue
        x, call, prev, after, proof = found[0]
        # An unnumbered item can already represent exactly this note. Never duplicate it.
        if any(
            u.get("page") == x.page and _key(u.get("raw")) == _key(x.text) and not _integer(u) for u in items
        ):
            continue
        pos = _position(items, x)
        if pos is None:
            continue
        # Do not duplicate an embedded note unless its boundary can be recovered.
        if any(
            u.get("page") == x.page
            and len(_key(x.text)) >= 19
            and _key(x.text) in _key(u.get("raw"))
            and not (_integer(u) in anchors and _prefix(u["raw"], anchors[_integer(u)], x))
            for u in items
        ):
            continue
        text = _spacing(a, x, ocr) if language == "pt" else x.text
        if not text or re.search(r"[\x00-\x1f]", text):
            continue
        updated = _entry(a, language, x, text)
        # A run-in secondary number can be mistaken for the printed marker.
        # Never create two notes for one anchored line.
        near = [
            u
            for u in items
            if u.get("page") == x.page
            and updated.get("uid")
            and u.get("uid") == updated["uid"]
            and len(_key(u.get("raw"))) >= 20
            and _key(text).endswith(_key(u.get("raw")))
            and _integer(u) != number
        ]
        if near:
            if len(near) != 1 or not call or near[0].get("manual") or near[0].get("source_review"):
                continue
            orig = near[0]
            prefix = _key(text)[: -len(_key(orig["raw"]))]
            if prefix:
                if not prefix.isdigit() or str(_integer(orig)) not in (prefix, str(number) + prefix):
                    continue
            elif not (
                len(_key(text)) >= 26
                and str(number).endswith(str(_integer(orig)))
                and len(str(number)) > len(str(_integer(orig)))
            ):
                continue
            if _integer(orig) in anchors:
                continue
            j = items.index(orig)
            items.pop(j)
            items.insert(pos - int(j < pos), updated)
            changes.append(
                _loc(a, x, "renumber", before=orig, call=dict(a.location(call), quote=call.text[:180]))
            )
            anchors[number] = x
            continue
        items.insert(pos, updated)
        changes.append(
            _loc(
                a,
                x,
                "add",
                between=[prev, after],
                basis=proof,
                spacing=text != x.text,
                call=dict(a.location(call), quote=call.text[:180]) if call else None,
            )
        )
        anchors[number] = x


def _fix_numbers(a, language, items, points, calls, anchors, changes):
    """A split superscript can drop the tens digit and collide with an earlier note."""
    occupied = {_integer(u) for u in items}
    ocr = {}
    for u in list(items):
        old = _integer(u)
        if not old or u.get("manual") or u.get("source_review") or not u.get("uid"):
            continue
        if old in anchors and anchors[old].page == u.get("page"):
            continue
        body = _key(u.get("raw"))
        if len(body) < 26:
            continue
        choices = []
        for j, candidates in points.items():
            if j in occupied or j <= old or not str(j).endswith(str(old)):
                continue
            for x in candidates:
                if x.page != u["page"] or _key(x.text) != body:
                    continue
                context = _between(x, anchors, calls, a)
                if not context or not context[2] or context[3] < 2 or not _support(a, x, ocr):
                    continue
                if a.location(x.lines).get("uid") == u["uid"]:
                    choices.append((x, context[2]))
        if len(choices) != 1:
            continue
        x, call = choices[0]
        reduced = list(items)
        reduced.remove(u)
        idx = _position(reduced, x)
        if idx is None:
            continue
        reduced.insert(
            idx,
            {
                **u,
                "num": str(x.number),
                "confidence": {"level": "mid", "source": language + "_verified_note_band"},
            },
        )
        changes.append(_loc(a, x, "renumber", before=u, call=dict(a.location(call), quote=call.text[:180])))
        items[:] = reduced
        occupied.add(x.number)
        anchors[x.number] = x


def apply(a, meta, language):
    notes = meta.get("footnote_refs") or []
    numbered = [n for n in notes if _integer(n)]
    if len(numbered) < 2 or getattr(a, "incomplete_source", False):
        return
    counts = Counter(_integer(n) for n in numbered)
    if len(counts) < 2:
        return
    points, calls = _starts(a, language, 1, 999)
    anchors = {}
    for note in numbered:
        n = _integer(note)
        if counts[n] != 1:
            continue
        matched = [x for x in points.get(n, []) if _anchor(note, x)]
        if len(matched) == 1:
            anchors[n] = matched[0]
    if len(anchors) < 2:
        return
    result = list(notes)
    changes = []
    _fix_numbers(a, language, result, points, calls, anchors, changes)
    _unpack(a, language, result, points, calls, anchors, meta.get("references") or [], changes)
    _trim(a, language, result, anchors, changes)
    # An inserted fragment can establish the end of its predecessor. Stop
    # when the set of confirmed numbers no longer grows.
    previous = 0
    while len(anchors) > previous:
        previous = len(anchors)
        _add(a, language, result, points, calls, anchors, meta.get("references") or [], changes)
        if len(anchors) > previous:
            _fix_numbers(a, language, result, points, calls, anchors, changes)
        _trim(a, language, result, anchors, changes)
    if changes:
        rule = language + "_verified_note_band"
        a.evidence["printed_notes"] = {"rule": rule, "changes": changes}
        meta["footnote_refs"] = result
        a.changes["footnote_refs"] = rule
