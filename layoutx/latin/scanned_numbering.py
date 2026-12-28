"""Repair an OCR-split footnote run only when its physical blocks and calls agree.

Read individual members rather than merged cross-page OCR.  A repeated
number may be suppressed only on the strength of an explicit printed erratum.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from types import SimpleNamespace

from layoutx.latin.bibliography import _entry, _scholarly
from layoutx.ru.reference_overlap import _manual, _valid
from layoutx.ru.source import Line

_SUP = re.compile(r"<sup>\s*([1-9]\d{0,2})\s*</sup>", re.IGNORECASE)
_FIELDS = ("footnote_refs", "references", "citation_spans")
_RULE = "fr_scanned_note_run"


def _fold(s):
    return re.sub("[^a-z0-9]", "", unicodedata.normalize("NFD", s).lower())


def _plain(s):
    s = re.sub(r"</?(?:sup|sub|i|b)>|(?<!\\)\*", "", s).replace(r"\*", "*")
    return " ".join(s.split())


def _eligible(m):
    notes, refs, spans = (m.get(k) or [] for k in _FIELDS)
    if len(notes) < 28 or not refs or m.get("manual") or m.get("manual_note"):
        return False
    if any(
        not isinstance(r, dict) or _manual(r) or r.get("source_review")
        for rows in (notes, refs, spans)
        for r in rows
    ):
        return False
    if any(r.get("style") != "footnote" for r in refs) or not _valid(spans, refs):
        return False
    if any(r.get("linked_notes") or r.get("kind") == "numeric" for r in spans):
        return False
    if not all(r.get("uid") and r.get("page") and r.get("raw") for r in notes + refs):
        return False
    numbers = [int(r["num"]) for r in notes if re.fullmatch(r"[1-9]\d{0,2}", str(r.get("num")))]
    size = len(notes)
    return (
        len(numbers) == size
        and size - len(set(numbers)) >= max(4, 0.095 * size)
        and 0.8 * size <= max(numbers) <= 1.2 * size
    )


def _source(p, z, v):
    return {"page": p, "uid": z["uid"], "box": v["box"], "text": v["text"]}


def _members(z, engine="dots"):
    return (z.get("members") or {}).get(engine) or []


def _witnesses(z, n):
    engines = []
    for ch, vs in (z.get("members") or {}).items():
        if not vs:
            continue
        prefix = re.sub(r"</?sup>|\^|[$*{}]", "", vs[0]["text"]).strip()
        q = re.match(r"^(\d(?:\s*\d)?)(?:\D|$)", prefix)
        if q and q[1].replace(" ", "") == str(n):
            engines.append(ch)
    return engines


@dataclass
class _Note:
    num: int
    body: str
    start: dict
    witnesses: list
    call: dict
    tail: dict | None = None
    repeat: list = field(default_factory=list)
    correction: dict | None = None

    @property
    def sources(self):
        return [self.start, *self.repeat] + ([self.tail] if self.tail else [])


def _calls(p, blocks):
    calls = defaultdict(list)
    for z in blocks:
        if z.get("type") != "Text":
            continue
        for v in _members(z):
            s = v["text"]
            for q in _SUP.finditer(s):
                if not s[: q.start()].strip(' \t\n"«*'):
                    continue
                n = q[1]
                left = _plain(s[: q.start()])[-130:]
                right = _plain(s[q.end() :])[:130]
                if not left or not re.search(r"[^\W\d_]", left):
                    continue
                if s[q.start() - 1].isspace():
                    left += " "
                if s[q.end() : q.end() + 1].isspace():
                    right = " " + right
                engines = [
                    ch
                    for ch, vs in (z.get("members") or {}).items()
                    if any(
                        re.search(r"(?:<sup>\s*" + n + r"\s*</sup>|\^\s*\{\s*" + n + r"\s*\})", u["text"])
                        for u in vs
                    )
                ]
                calls[int(n)].append(
                    {
                        "page": p,
                        "uid": z["uid"],
                        "box": v["box"],
                        "offset": [len(left), len(left) + len(n)],
                        "raw": left + n + right,
                        "engines": engines,
                    }
                )
    return calls


def _errata(a):
    """An editorial replacement must name the folio, the note and the missing opening."""
    p = a.count
    page = a.ocr(p).get("unified", [])
    rows = [(z, v) for z in page for v in _members(z)]
    if not rows or _fold(rows[0][1]["text"]) != "erratacorrige":
        return {}, {}
    repeats = {}
    additions = {}
    for i, (z, v) in enumerate(rows):
        s = v["text"]
        repeated = re.search(r"\bla note (\d+) \(imprimée deux fois\)", s, re.IGNORECASE)
        if repeated:
            repeats[int(repeated[1])] = _source(p, z, v)
        q = re.search(r"\bp\.\s*(\d+)[,.]\s*(?:nota/)?note\s+(\d+)\s*:", s, re.IGNORECASE)
        if not q:
            continue
        n = int(q[2])
        for j in range(i + 1, min(i + 5, len(rows))):
            node, part = rows[j]
            match = re.fullmatch(r'"\s*<sup>' + str(n) + r'</sup>\s*(.+?)"', part["text"].strip(), re.DOTALL)
            instructions = " ".join(u["text"] for _, u in rows[i + 1 : j])
            if not match or not re.search("le début de la note manque", instructions, re.IGNORECASE):
                continue
            if not any(_fold(match[1]) in _fold(u["text"]) for u in _members(node, "paddle")):
                continue
            calls = _calls(p, [b for b in page if b.get("uid") != node["uid"]]).get(n, [])
            if len(calls) == 1:
                additions[n] = {
                    "folio": q[1],
                    "heading": _source(p, z, v),
                    "instruction": instructions,
                    "source": _source(p, node, part),
                    "body": match[1],
                    "call": calls[0],
                }
    return repeats, additions


def _restore(p, blocks, following, n, add):
    """Join a supplied opening only to the isolated unnumbered piece above the next note."""
    if not any(
        z.get("type") == "Page-number" and _fold(z.get("main_text", "")) == add["folio"] for z in blocks
    ):
        return
    candidates = []
    for z in blocks:
        if z.get("type") != "Text" or len(_members(z)) != 2:
            continue
        top, tail = _members(z)
        text = tail["text"]
        if (
            not text[:1].islower()
            or not text.rstrip().endswith(".")
            or tail["box"][1] <= top["box"][3]
            or tail["box"][3] > following["box"][1] + 10
            or abs(tail["box"][0] - following["box"][0]) > 50
        ):
            continue
        if not any(
            _fold(t["text"])[:32] == _fold(text)[:32] and _fold(t["text"])[-18:] == _fold(text)[-18:]
            for t in _members(z, "paddle")
        ):
            continue
        candidates.append(
            _Note(
                n,
                add["body"] + " " + text,
                _source(p, z, tail),
                ["dots", "paddle"],
                add["call"],
                correction=add,
            )
        )
    if len(candidates) == 1:
        return candidates[0]


def _join(previous, p, z, v):
    raw = v["text"].strip()
    body = previous.body
    clean = _plain(raw)
    if (
        p != previous.start["page"] + 1
        or previous.tail
        or not clean[:1].islower()
        or body.rstrip("* ").endswith((".", "!", "?"))
        or not clean.endswith(".")
        or not any(_fold(u["text"])[:20] == _fold(clean)[:20] for u in _members(z, "paddle"))
    ):
        return False
    previous.tail = _source(p, z, v)
    previous.body = body[:-1] + raw if body.endswith("-") and raw[0].islower() else body + " " + raw
    return True


def _series(a):
    repeats, additions = _errata(a)
    notes = []
    tail = False
    for p in range(a.start, a.count + 1):
        page = a.ocr(p)
        blocks = page.get("unified", [])
        foot = [z for z in blocks if z.get("type") == "Footnote"]
        if not foot:
            continue
        if not page.get("w") or not page.get("h") or any(not _members(z) or not z.get("uid") for z in foot):
            return
        calls = _calls(p, blocks)

        def order(z, page=page):
            box = _members(z)[0]["box"]
            return box[0] > page["w"] / 2, box[1]

        for i, z in enumerate(sorted(foot, key=order)):
            v = _members(z)[0]
            s = v["text"].strip()
            mark = _SUP.match(s)
            loc = _source(p, z, v)
            if not mark:
                if i or not notes or not tail or not _join(notes[-1], p, z, v):
                    return
                tail = False
                continue
            if tail:
                return
            n = int(mark[1])
            body = s[mark.end() :].strip()
            if not body or len(calls[n]) != 1:
                return
            engines = _witnesses(z, n)
            if len(engines) < 2 and len(calls[n][0]["engines"]) < 2:
                return
            if n == len(notes):
                last = notes[-1]
                if (
                    n not in repeats
                    or i
                    or last.repeat
                    or p != last.start["page"] + 1
                    or _plain(body) != _plain(last.body)
                ):
                    return
                last.repeat.append(dict(loc, erratum=repeats[n], call=calls[n][0]))
                continue
            if n == len(notes) + 2 and n - 1 in additions and i == 0:
                missing = _restore(p, blocks, v, n - 1, additions[n - 1])
                if not missing:
                    return
                notes.append(missing)
            if n != len(notes) + 1:
                return
            cross = z.get("cross_page") or {}
            tail = cross.get("spans") and cross.get("role") == "tail"
            if len(_members(z)) != 1 and not tail:
                return
            notes.append(_Note(n, body, loc, engines, calls[n][0]))
    return None if tail else notes


def _work(note):
    """Also recognise a printed italic title with place/year or 'cit. supra' and page."""
    body = note.body
    if _scholarly(body):
        return True
    if not re.search(r"\*[^*]{8,140}\*", body):
        return False
    if re.search(r"\(cit\. supra\),\s*p\.\s*\d", body, re.IGNORECASE):
        return True
    byline = re.search(r"\b[A-ZÀ-Ý][a-z]?\.\s+(?:(?:de|von|du)\s+)?[A-ZÀ-Ý][^\W\d_]+", body)
    catalogue = re.search(r"\bcatalogue de l[’']exposition\b", body, re.IGNORECASE)
    return bool((byline or catalogue) and re.search(r"\b(?:1[7-9]|20)\d{2}\b", body))


def _imprint(body):
    """Treat a single marked title with its own name and date as a unit.

    Never copy the year or the title parsed from an adjacent note on a merged line.
    """
    if body.count("*") != 2 or len(re.findall(r"\b(?:1[7-9]|20)\d{2}\b", body)) != 1:
        return {}
    before, title, after = body.split("*")
    if len(title) < 8 or re.search(r"\b(?:op|art|loc)\.\s*cit\.", title, re.IGNORECASE):
        return {}
    author = re.search(
        r"(?<![\w.-])((?:[A-ZÀ-Ý][a-z]?\.-?){1,3}\s+(?:(?:de|von|du)\s+)?"
        r"[A-ZÀ-Ý][^\W\d_]+(?:[ -][A-ZÀ-Ý][^\W\d_]+)?),\s*$",
        before,
    )
    if not author:
        return {}
    pub = re.match(
        r"(?:\s+[IVX]+)?(?:,\s+[A-ZÀ-Ý][^\W\d_]+(?:-[A-ZÀ-Ý][^\W\d_]+)?,?|:\s+([A-Z]{2,8}),)"
        r"\s+((?:1[7-9]|20)\d{2})\b(?![-–])",
        after,
    )
    if not pub:
        return {}
    data = {
        "authors": [author[1]],
        "authors_raw": author[1],
        "title": _plain(title),
        "year": pub[2],
        "source": pub[1],
    }
    pages = re.match(r",\s*(?:p\.\s*)?(\d{1,4}[-–]\d{1,4})\b", after[pub.end() :])
    if pages:
        data["pages"] = pages[1]
    return data


def _row(a, note):
    loc = note.start
    p = loc["page"]
    page = a.ocr(p)
    info = a.pages[p - 1]
    x, y, x2, y2 = [val * info[k] / page[k] for val, k in zip(loc["box"], ("w", "h", "w", "h"))]
    body = _plain(note.body)
    line = Line(p, x, y, x2, y2, y2 - y, 0, 0, body)
    data = _entry(a, body, [SimpleNamespace(page=p, uid=loc["uid"], line=line)], note=str(note.num))
    data.update(_imprint(note.body))
    data.update(
        page=p,
        page_end=(note.tail or loc)["page"],
        uid=loc["uid"],
        box=loc["box"],
        raw=body,
        confidence={"level": "mid", "source": _RULE},
    )
    return data


def _old_targets(old, byloc):
    from difflib import SequenceMatcher

    targets = []
    for row in old:
        note = byloc.get((row["page"], row["uid"]))
        if not note:
            return
        first = _SUP.sub("", note.start["text"].strip(), count=1) if note.tail else note.body
        x, y = _fold(first), _fold(row["raw"])
        size = min(36, len(x), len(y))
        if not size or SequenceMatcher(None, x[:size], y[:size]).ratio() < 0.80:
            return
        targets.append(note.num)
    return targets


def _pointer(i, row):
    return {"index": i, "num": row["num"], "uid": row["uid"]}


def _nonbody(span, byloc):
    n = byloc.get((span.get("page"), span.get("uid")))
    text = span.get("citation_text") or ""
    return bool(
        n
        and n.correction
        and not span.get("linked_refs")
        and re.fullmatch(r"\d{1,3} \(\d{4}\)", text)
        and text in n.start["text"]
        and span.get("sentence")
        and _fold(span["sentence"]) in _fold(n.start["text"])
    )


def _graph(a, m, series):
    byloc = {(s["page"], s["uid"]): r for r in series for s in r.sources}
    if len(byloc) != sum(len(r.sources) for r in series):
        return
    old_notes, old_refs, old_spans = (m.get(k) or [] for k in _FIELDS)
    old_order = _old_targets(old_notes, byloc)
    ref_order = _old_targets(old_refs, byloc)
    if not old_order or not ref_order or abs(len(series) - len(old_notes)) > len(old_notes) * 0.1:
        return
    if (
        sum(str(n) != str(row["num"]) and str(row["num"]) in str(n) for n, row in zip(old_order, old_notes))
        < 4
    ):
        return
    notes = [_row(a, r) for r in series]
    ref_nums = sorted(set(ref_order) | {r.num for r in series if _work(r)})
    refs = [dict(deepcopy(notes[n - 1]), style="footnote") for n in ref_nums]
    ref_map = [ref_nums.index(n) for n in ref_order]
    spans = []
    excluded = []
    for old in old_spans:
        if _nonbody(old, byloc):
            excluded.append(old)
            continue
        new = deepcopy(old)
        for link in new.get("linked_refs") or []:
            j = ref_map[link["index"]]
            link.update(_pointer(j, refs[j]))
        spans.append(new)
    for n in series:
        c = n.call
        spans.append(
            {
                "page": c["page"],
                "uid": c["uid"],
                "box": c["box"],
                "kind": "numeric",
                "sentence": c["raw"],
                "raw": c["raw"],
                "citation_text": str(n.num),
                "offset": c["offset"],
                "linked_refs": [],
                "linked_notes": [_pointer(n.num - 1, notes[n.num - 1])],
                "n_candidates": 1,
                "confidence": "exact",
            }
        )
    if not _valid(spans, refs) or not _valid([{"linked_refs": s.get("linked_notes")} for s in spans], notes):
        return
    proof = {
        "rule": _RULE,
        "old": {k: m.get(k, []) for k in _FIELDS},
        "note_map": [n - 1 for n in old_order],
        "reference_map": ref_map,
        "nonbody_spans": excluded,
        "new_footnote_sources": sorted(set(ref_nums) - set(ref_order)),
        "locations": [
            {
                "num": str(n.num),
                "sources": n.sources,
                "engines": n.witnesses,
                "correction": n.correction,
                "call": n.call,
            }
            for n in series
        ],
    }
    return (notes, refs, spans), proof


def _flag(a, key, reason):
    if reason not in a.flags.get(key, ""):
        a.flags[key] = a.flags.get(key, "") + reason


def apply(a, m, language):
    if (
        language != "fr"
        or getattr(a, "incomplete_source", False)
        or any(k in (getattr(a, "protected", ()) or ()) for k in _FIELDS)
        or "scanned_numbering" in a.evidence
        or not _eligible(m)
    ):
        return
    series = _series(a)
    result = series and _graph(a, m, series)
    if not result:
        _flag(a, "citations_or_footnotes", "页脚编号多处重复，无法逐一对应正文上标及续文，保留原文待核。")
        return
    rows, proof = result
    for key, values in zip(_FIELDS, rows):
        m[key] = values
        a.changes[key] = _RULE
    a.evidence["scanned_numbering"] = proof
    for n in series:
        if re.search(r"[⟦⟧]", n.body):
            reason = f"第 {n.start['page']} 页第 {n.num} 注的特殊字符及转写有异读，已保留原始识别结果，待核。"
            _flag(a, "citations_or_footnotes", reason)
            if any(r["num"] == str(n.num) for r in rows[1]):
                _flag(a, "references", reason)
