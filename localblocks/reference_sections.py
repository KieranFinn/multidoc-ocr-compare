"""Stop a printed bibliography at the Korean summary, including interleaved columns.

All decisions use this article's own pre-review text, page roles and print.
A numbered entry spanning a column break needs two printed number anchors.
"""
from __future__ import annotations

from difflib import SequenceMatcher
import re

from layoutx.reference_roles import compact
from metapy.reference_text import reference_text

_SUMMARY = re.compile(r"^(?:국문)?(?:초록|요약|요지)")
_NUMBER = re.compile(r"^(\d{1,3})\.\s+")
_TAG = re.compile(r"</?su[bp]>")
_URL = re.compile(r"https?://\S*$", re.I)
_SUBMIT = re.compile(r"^(?:논문|원고)?(?:접수|투고|심사|게재확정)일")
_DATE = re.compile(r"(?:19|20)\d{2}")


def printed_lines(page):
    width, height = page.rect.width, page.rect.height
    if page.rotation or not width or not height:
        return []
    lines = []
    for x, y, r, b, text, _, kind in page.get_text("blocks"):
        if kind or r <= x or b <= y or not text.strip():
            continue
        line = " ".join(text.replace("\x01", " ").split())
        lines.append((x / width, y / height, r / width, b / height, line))
    return sorted(lines, key=lambda row: (row[1], row[0]))


def _join(parts):
    text = ""
    for part in parts:
        glue = "" if text.endswith("-") or _URL.search(text) else " "
        text = (text + glue + part).strip()
    return text


def _columns(lines, number, raw, page):
    # The entry starts at the foot of the left column. The right column
    # begins with its continuation or with the immediately following number.
    left = [r for r in lines if r[2] < .52 and .12 < r[1] < .91]
    right = [r for r in lines if r[0] >= .5 and .12 < r[1] < .91]
    start = [i for i, r in enumerate(left) if r[-1].startswith(f"{number}. ")]
    if len(start) != 1 or not right:
        return None
    left = left[start[0]:]
    cut = next((i for i, r in enumerate(left) if _SUMMARY.match(compact(r[-1]))), len(left))
    left = left[:cut]
    if not left or any(_NUMBER.match(r[-1]) for r in left[1:]):
        return None
    stop = next((i for i, r in enumerate(right) if _SUBMIT.match(compact(r[-1]))), None)
    if not stop:
        return None
    right = right[:stop]
    anchors = [(i, int(m[1])) for i, r in enumerate(right) if (m := _NUMBER.match(r[-1]))]
    if not anchors or [v for _, v in anchors] != list(range(number + 1, number + len(anchors) + 1)):
        return None
    first = _join(r[-1] for r in left)
    key = compact(first)
    if len(key) < 18 or not compact(_TAG.sub("", raw)).startswith(key):
        return None
    tail = right[:anchors[0][0]]
    if len(tail) > 14 or any(_SUMMARY.match(compact(r[-1])) for r in tail):
        return None
    pieces = [r[-1] for r in tail]
    # Old embedded fonts sometimes map the book-title brackets to private
    # glyphs. Take the exact reading only if all words and digits agree.
    glyphs = re.compile(r"[\ue000-\uf8ff뺷뺸]")
    if any(glyphs.search(s) for s in pieces):
        pieces = [_join(pieces)]
    for i, line in enumerate(pieces):
        if not glyphs.search(line):
            continue
        target = compact(glyphs.sub("", line))
        choices = [s for u in page["unified"] for r in u.get("readings") or ()
                   for s in (r.get("text") or "").splitlines()
                   if not glyphs.search(s) and compact(s) == target and "『" in s and "』" in s]
        if not choices:
            return None
        pieces[i] = choices[0]
    joined = _join([first, *pieces])
    if not (_DATE.search(joined) or re.search(r"https?://", joined)):
        return None
    other = []
    for j, (pos, seq) in enumerate(anchors):
        until = anchors[j + 1][0] if j + 1 < len(anchors) else len(right)
        other.append((seq, _join(r[-1] for r in right[pos:until]), right[pos][:4]))
    return joined, first, other, [list(row[:4]) for row in left + tail]


def _boundary(text, count):
    # Count folded characters but return an offset into the original string.
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi) // 2
        if len(compact(_TAG.sub("", text[:mid]))) <= count:
            lo = mid + 1
        else:
            hi = mid
    return lo - 1


def _overlap(text, abstract):
    key = compact(text)
    if len(key) < 55:
        return None
    if key in abstract:
        return 0, len(key)
    if sum(key[i:i+9] in abstract for i in range(0, len(key)-8, 9)) * 9 < .32 * len(key):
        return None
    matches = [m for m in SequenceMatcher(None, key, abstract, autojunk=False).get_matching_blocks()
               if m.size >= 8]
    if not matches:
        return None
    start, end = matches[0].a, matches[-1].a + matches[-1].size
    if end - start < 70 or sum(m.size for m in matches) < .8 * (end - start):
        return None
    return start, end


def _unit(page, value):
    key = compact(value)[:20]
    units = []
    for u in page["unified"]:
        texts = [u.get("main_text") or "", *(r.get("text") or "" for r in u.get("readings") or [])]
        if any(key in compact(s) for s in texts):
            units.append(u)
    return units[0] if len(units) == 1 else None


def changes(meta, page, lines):
    """Only a separately headed, post-bibliography summary can veto a row."""
    rows = meta.get("references") or []
    summary = meta.get("abstract") or {}
    if not rows or not isinstance(summary, dict):
        return []
    pg = summary.get("page")
    text = compact(summary.get("value") or "")
    if not pg or pg < 3 or not 75 <= len(text) <= 9000 or not re.search("[가-힣]{3}", text):
        return []
    if not any(r.get("page") and r["page"] <= pg and r.get("style") != "footnote" for r in rows):
        return []
    heads = [u for u in page(pg)["unified"]
             if _SUMMARY.match(compact((u.get("main_text") or "")[:18]))]
    if not heads:
        return []
    edits = {}
    # Table notes below an appendix are occasionally read as citations
    # numbered 2 and 3. Require the table, its note label and significance key.
    for p in {r["page"] for r in rows if re.match(r"^\d{1,2}\.\s*\*+p\s*<\s*0\.", r.get("raw") or "")
              and r.get("page") and 0 < pg - r["page"] <= 3}:
        units = page(p)["unified"]
        if not any(u.get("type") == "Table" for u in units):
            continue
        notes = [u for u in units if re.match(r"^주\s*:\s*1\.", u.get("main_text") or "")]
        if len(notes) != 1:
            continue
        by_uid = {u["uid"]: u for u in units}
        for i, r in enumerate(rows):
            u = by_uid.get(r.get("uid"))
            if (r.get("page") == p and u and r.get("num") in (2, 3)
                    and (u["box"][1] > notes[0]["box"][1] or u.get("cross_page", {}).get("role") == "tail")
                    and re.match(r"^[23]\.\s*(?:\*+p\s*<|t\s*시점)", r.get("raw") or "", re.I)):
                edits[i] = dict(index=i, page=p, uid=u["uid"], reason="table_note",
                                heading=notes[0]["uid"], before=r["raw"], action="drop")
    for i, r in enumerate(rows):
        p, raw, number = r.get("page"), r.get("raw") or "", r.get("num")
        if (not p or abs(p - pg) > 1 or r.get("style") == "footnote" or not 55 <= len(raw) <= 9000
                or not re.search("[가-힣]{3}", raw)):
            continue
        event = dict(index=i, page=p, uid=r.get("uid"), before=raw, summary_page=pg,
                     heading=heads[0]["uid"], reason="summary_body", action="drop")
        if (p == pg and number is None and re.match(r"^(?:주제어|핵심어|키워드)\s*[:：]", raw)
                and any(u.get("uid") == r.get("uid") and compact(raw) in compact(u.get("main_text") or "")
                        for u in page(pg)["unified"])):
            edits[i] = dict(event, reason="summary_keywords")
            continue
        match = _overlap(_TAG.sub("", raw), text)
        if match is None:
            continue
        start, end = match
        key = compact(_TAG.sub("", raw))
        if not start and end == len(key) and p >= pg and number is None:
            edits[i] = event
            continue
        if start < 10:
            continue
        if number is not None:
            if not isinstance(number, int) or not 2 <= number < 999 or end - start < .88 * len(text):
                continue
            result = _columns(lines(p), number, raw, page(p))
            if not result:
                continue
            joined, first, following, boxes = result
            if any(c in joined for c in ("\ufffd", "\x00")):
                continue
            edits[i] = dict(event, after=joined, action="replace", reason="summary_columns", boxes=boxes)
            for j, row in enumerate(rows):
                if (j != i and row.get("num") == number and row.get("uid") == r.get("uid")
                        and compact(row["raw"]) == compact(first)):
                    edits[j] = dict(event, index=j, before=row["raw"], reason="duplicate_head")
            # A wrapped column can have been assigned to the preceding page.
            # Insert missing trailing entries only with a unique OCR anchor.
            for seq, value, box in following:
                if any(t.get("num") == seq or compact(value)[:24] in compact(t.get("raw") or "")
                       for t in rows):
                    continue
                if not _DATE.search(value) or len(value) < 35:
                    break
                u = _unit(page(p), value)
                if u is None:
                    break
                edits[i].setdefault("insert", []).append(dict(num=seq, raw=value, page=p,
                                                               uid=u["uid"], box=u["box"]))
            continue
        if end != len(key):
            continue
        prefix = raw[:_boundary(raw, start)].rstrip()
        if (re.fullmatch(r"\d{1,4}\s+https?://doi.org/\S+", prefix)
                or prefix.startswith("*") and re.search(r"목사|교수", prefix) and not _DATE.search(prefix)):
            edits[i] = event
        elif _DATE.search(prefix) and len(prefix) >= 13:
            if any(j != i and compact(t["raw"]) == compact(prefix) for j, t in enumerate(rows)):
                edits[i] = dict(event, reason="duplicate_summary")
            else:
                edits[i] = dict(event, after=prefix, action="trim", reason="summary_suffix")
    return [edits[i] for i in sorted(edits)]


def _parsed(row, raw):
    """Reuse the existing bibliography grammar after changing a printed span."""
    from metapy import refs as grammar
    raw = reference_text(raw)
    fields = grammar._extract_fields(raw, tailflow=grammar._manual_like(raw))
    if any(k in grammar._validate_fields(fields) for k in grammar.T_NULL_KEYS):
        fields["title"] = None
    parsed = dict(row, raw=raw, confidence={"level": "mid", "source": "reference_sections"})
    for k in ("authors", "authors_raw", "et_al", "year", "title", "source", "volume", "issue",
              "pages", "doi", "lang", "notice_no", "grammar", "layout", "container_title", "publisher", "editor"):
        parsed[k] = fields.get(k)
    return parsed


def _trailing_summary(meta, page, count):
    """Recover an independent section when the front reader chose a different page."""
    rows = meta.get("references") or []
    if not rows:
        return None
    end = max((r.get("page") or 0 for r in rows), default=0)
    if not any(r.get("page") == end and len(r.get("raw") or "") >= 120
               and re.search(r"[가-힣]{3}", r["raw"]) for r in rows):
        return None
    for p in range(max(3, end), min(end + 1, count) + 1):
        units = page(p)["unified"]
        titles = [u for u in units if compact(u.get("main_text") or "") in ("국문초록", "국문요약")]
        if len(titles) != 1:
            continue
        y = titles[0]["box"][3]
        keys = [u["box"][1] for u in units if u["box"][1] > y
                and re.match(r"^(?:주제어|키워드|핵심어)", compact((u.get("main_text") or "")[:10]))]
        if not keys:
            continue
        paragraphs = [u for u in units if u["type"] == "Text" and y <= u["box"][1] < min(keys)]
        text = "\n".join(u.get("main_text") or "" for u in sorted(paragraphs, key=lambda u: u["box"][1]))
        if len(text) >= 120:
            return dict(page=p, value=text)
    return None


def _abstract_heading(unit):
    labels = {"abstract", "영문초록", "abstracts"}
    if compact(unit.get("main_text") or "") in labels:
        return True
    # An intra-page join can attach the byline to the heading. Only count
    # channels which still have a separate, leading heading member.
    return sum(bool(parts) and compact(parts[0].get("text") or "") in labels
               for parts in (unit.get("members") or {}).values()) >= 2


def english_summary(meta, page):
    """A full prose occurrence on the English summary page, never a shared citation alone."""
    summary = meta.get("abstract_en") or {}
    if not isinstance(summary, dict) or (summary.get("page") or 0) < 3:
        return []
    pg, text = summary["page"], compact(summary.get("value") or "")
    if len(text) < 100:
        return []
    out = []
    for i, row in enumerate(meta.get("references") or []):
        if row.get("page") != pg or row.get("num") is not None or row.get("style") == "footnote":
            continue
        raw = reference_text(row.get("raw") or "")
        if len(raw) < 140 or len(re.findall(r"\b[a-zA-Z]{4,}", raw)) < 10:
            continue
        key = compact(raw)
        if len(key) < 100:
            continue
        if key not in text and not (len(key) >= 230 and key[:18] in text and key[-18:] in text
                                    and _overlap(raw, text) == (0, len(key))):
            continue
        units = page(pg)["unified"]
        heads = [u for u in units if _abstract_heading(u)]
        u = next((b for b in units if b["uid"] == row.get("uid")), None)
        if not heads or not u:
            continue
        if u["box"][1] < heads[0]["box"][1] and sum(
                key in compact(v.get("text") or "") for v in u.get("readings") or ()) < 2:
            continue
        out.append(dict(index=i, page=pg, uid=row["uid"], reason="english_summary",
                        heading=heads[0]["uid"], action="drop", before=row["raw"]))
    return out


def editorial_columns(rows, events, lines):
    """Recover a continued number when OCR placed received dates at a column break."""
    edits = {}
    for event in events:
        if event.get("reason") != "editorial_suffix" or event.get("action") != "trim":
            continue
        prefix = event["after"]
        if _URL.search(prefix) or prefix.endswith((".", "。")):
            continue
        candidates = [(i, row) for i, row in enumerate(rows)
                      if row["raw"] == prefix and row.get("num") and row["page"] == event["page"]]
        if len(candidates) != 1:
            continue
        index, row = candidates[0]
        number, p = row["num"], row["page"]
        if not isinstance(number, int) or not any(r.get("num") == number + 1 for r in rows):
            continue
        reading = lines(p)
        left = [b for b in reading if b[2] < .52 and .10 < b[1] < .91]
        right = [b for b in reading if b[0] >= .5 and .10 < b[1] < .91]
        start = [i for i, b in enumerate(left) if b[-1].startswith(f"{number}. ")]
        stop = [i for i, b in enumerate(right) if b[-1].startswith(f"{number + 1}. ")]
        if len(start) != 1 or len(stop) != 1 or not 0 < stop[0] <= 10:
            continue
        before = _join(b[-1] for b in left[start[0]:])
        tail = _join(b[-1] for b in right[:stop[0]])
        if (not tail.endswith(".") or _NUMBER.match(tail)
                or SequenceMatcher(None, compact(prefix), compact(before), autojunk=False).ratio() < .985):
            continue
        join = "" if re.search(r"[가-힣]$", prefix) and re.match(r"[가-힣]", tail) else " "
        edits[index] = dict(index=index, page=p, uid=row["uid"], action="replace", reason="editorial_columns",
                            before=prefix, after=prefix + join + tail,
                            boxes=[list(b[:4]) for b in left[start[0]:] + right[:stop[0]]])
        # A second channel can emit the continuation alone after a running folio.
        for j, r in enumerate(rows):
            if r.get("num") is not None or r["page"] != p:
                continue
            token = compact(r["raw"])
            suffix = compact(tail)
            if (token.endswith(suffix) and re.fullmatch(
                    r"[가-힣]{2,32}제\d+권제\d+호20\d\d년\d{1,2}월\d{1,4}", token[:-len(suffix)])):
                edits[j] = dict(index=j, page=p, uid=r["uid"], before=r["raw"], action="drop",
                                reason="duplicate_continuation")
    return list(edits.values())


def reconcile(meta, audit, page, pdf):
    """Resolve boundary errors before citation links are calculated."""
    region = audit.get("layout_reference_region", {})
    evidence = region.get("recovered_before_appendix")
    if evidence:
        from .hanging_references import recover
        printed = recover(evidence, page, pdf)
        if printed:
            meta["references"] = [_parsed(row, row["raw"]) for row in printed]
            audit["references"] = [dict(num=None, page=row["page"], uid=row["uid"],
                                        basis="printed_hanging_indent", ch_agree=None, review_comment=None)
                                   for row in printed]
            region.update(entry_count=len(printed), printed_hanging_indent=True)
    observed = meta
    if ((meta.get("abstract") or {}).get("page") or 0) < 3:
        tail = _trailing_summary(meta, page, len(pdf))
        if tail:
            observed = dict(meta, abstract=tail)
    edits = changes(observed, page, lambda p: printed_lines(pdf[p - 1]))
    # The final OCR partition can expose a statement which was not a
    # separate candidate before splitting and reanchoring.
    from layoutx.reference_roles import reason
    for i, row in enumerate(meta.get("references") or []):
        raw = row.get("raw") or ""
        if not re.match(r"(?i)^(?:\d{1,2}\)\s*)?this (?:work|research|study) was ", raw):
            continue
        p = row["page"]
        u = next((u for u in page(p)["unified"] if u["uid"] == row["uid"]), None)
        if u:
            texts = [u.get("main_text") or "", *(r.get("text") or "" for r in u.get("readings") or ())]
            why = reason(raw, row.get("num"), texts, u["box"], None, 1, 1)
            if why == "funding_notice":
                edits.append(dict(index=i, page=p, uid=row["uid"], reason=why, action="drop", before=raw))
    used = {e["index"] for e in edits}
    edits.extend(e for e in english_summary(meta, page) if e["index"] not in used)
    used.update(e["index"] for e in edits)
    events = audit.get("reference_roles", {}).get("events", [])
    more = editorial_columns(meta.get("references") or [], events, lambda p: printed_lines(pdf[p - 1]))
    edits.extend(e for e in more if e["index"] not in used)
    from . import reference_margins
    used.update(e["index"] for e in edits)
    proof = reference_margins.changes(meta.get("references") or [], page, pdf)
    edits.extend(e for e in proof if e["index"] not in used)
    _apply_changes(meta, audit, edits)
    # Only examine numbered neighbours once false section rows have been excluded.
    from . import reference_numbers
    numbered = reference_numbers.changes(meta.get("references") or [], page, pdf)
    _apply_changes(meta, audit, numbered)
    from . import reference_profiles
    _apply_changes(meta, audit, reference_profiles.changes(meta.get("references") or [], page, pdf))
    from . import reference_brackets
    _apply_changes(meta, audit, reference_brackets.changes(meta.get("references") or [], page, pdf))
    from . import reference_flow
    reference_flow.reconcile(meta, audit, page, pdf, _parsed)
    from . import reference_coverage
    reference_coverage.reconcile(meta, audit, page, pdf, _parsed)


def _apply_changes(meta, audit, edits):
    if not edits:
        return
    rows = meta["references"]
    events = {e["index"]: e for e in edits}
    original = audit.get("references") or []
    kept, info = [], []

    def add(row, basis):
        kept.append(row)
        info.append(dict(num=row.get("num"), uid=row["uid"], page=row["page"],
                         basis=basis, ch_agree=None, review_comment=None))

    for i, row in enumerate(rows):
        event = events.get(i)
        for item in (event or {}).get("prepend", ()):
            add(_parsed(dict(item, style=row.get("style")), item["raw"]), "number_gap")
        if not event or event.get("reason") == "number_gap":
            if len(original) == len(rows):
                kept.append(row)
                info.append(original[i])
            else:
                add(row, "layoutx_region")
        elif event["action"] != "drop":
            if event.get("clear_number"):
                row = dict(row, num=None, style="authoryear")
            add(_parsed(row, event["after"]), event["reason"])
        for next_row in (event or {}).get("insert", ()):
            basis = event["reason"] if event["reason"] in {"printed_number_split", "number_gap"} else "printed_column"
            add(_parsed(dict(next_row, style=row.get("style")), next_row["raw"]), basis)
    reorder = next((e["printed_order"] for e in edits if e.get("printed_order")), None)
    if reorder and sorted(r["num"] for r in kept) == reorder == list(range(1, len(kept) + 1)):
        positions = sorted(range(len(kept)), key=lambda j: kept[j]["num"])
        kept = [kept[j] for j in positions]
        info = [info[j] for j in positions]
    meta["references"] = kept
    audit["references"] = info
    audit.setdefault("reference_roles", {"events": []})["events"].extend(edits)
    if "layout_reference_region" in audit:
        audit["layout_reference_region"]["entry_count"] = len(kept)
