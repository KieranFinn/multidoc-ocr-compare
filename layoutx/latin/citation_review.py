"""Review newly recovered page references, split printed notes and non-bibliographic credits."""

from __future__ import annotations

import re
from collections import defaultdict
from itertools import pairwise

from layoutx.latin.affiliations import _join_column, fold
from layoutx.latin.page_citations import _entry
from layoutx.latin.readings import members

_FIELD = "citations_or_footnotes"
_RANGE = re.compile(r"(?i)\b(?:pp?|págs?)\.\s*(\d{1,4})\s*[-–—]\s*(\d{1,4})\b")
_DAMAGED = re.compile(
    r"(?i)(?:\b[lt]\s*[.;]\s*[ivxl\d]+\s*\?\s*(?:[ltp][.;])|"
    r"\b[lt]\s*;\s*[ivxl\d]+\s*[,?]\s*p\s*;\s*\d|"
    r"\bp\s*;\s*\d|\b[lt][.;]\s*[ivxl\d]+\s*\?\s*\d|\ufffd)"
)
_TRANSLATED = re.compile(
    r"\bTradução para o português (?:de|por) "
    r"([A-ZÀ-Þ][\w’-]+(?: (?:d[aeo]s? )?[A-ZÀ-Þ][\w’-]+){1,5}?)"
    r"(?=\s+(?:d[ao]\s+(?:Departamento|Instituto|Universidade|Faculdade)|\(|[-–])|[.,]|$)"
)
_UNIT = re.compile(r"^\*+\s*(?:D[ao]\s+)?((?:Universidade|Faculdade|Instituto) [^\d@:]{4,130})$")


def _issues(a, records):
    """Keep ranges as printed, including legitimate short forms such as 272-3."""
    grouped = defaultdict(list)
    for n, c in enumerate(records):
        raw = c.get("citation_text") or ""
        if any(len(left) == len(right) and int(left) > int(right) for left, right in _RANGE.findall(raw)):
            grouped["descending_range"].append((n, c))
        elif _DAMAGED.search(raw):
            grouped["unclear_locator"].append((n, c))
    if not grouped:
        return
    messages = []
    evidence = []
    for kind, hits in grouped.items():
        # Show the most informative example without changing the quoted source.
        _, sample = max(
            hits,
            key=lambda item: (
                "?" in item[1]["citation_text"],
                len(item[1]["citation_text"]) < 50,
            ),
        )
        page = sample["page"]
        raw = sample["citation_text"]
        if kind == "descending_range":
            reason = f"第 {page} 页引文「{raw}」起始页大于终止页，已照录，请核对原刊页码。"
        else:
            reason = f"第 {page} 页引文「{raw}」等 {len(hits)} 处卷页标记含异常标点或不清字符，已保留原文，需复核。"
        messages.append(reason)
        evidence.extend(
            {"index": n, "page": c["page"], "raw": c["citation_text"], "issue": kind} for n, c in hits
        )
    a.evidence["citation_spans"]["review"] = evidence
    a.flags.setdefault(_FIELD, " ".join(messages))


def _credit(a, meta):
    """Describe a verified non-citation credit only inside an existing absence annotation."""
    absent = a.absences.get(_FIELD)
    if not absent or absent.get("rule") != "pt_no_citations_or_notes" or _FIELD in a.flags:
        return
    pages = absent.get("pages") or []
    if not pages:
        return
    p = pages[0]
    h = a.pages[p - 1]["h"]
    sources = defaultdict(dict)
    for source, l, _, _ in members(a, p):
        if l.y < h * 0.65 or not re.search(r"(?i)texto original.{1,140}(?:revista|publicado)", l.text):
            continue
        if m := _TRANSLATED.search(l.text):
            sources[m[1]][source] = l
    confirmed = [(name, readings) for name, readings in sources.items() if len(readings) >= 2]
    if len(confirmed) == 1:
        name, readings = confirmed[0]
        l = next(iter(readings.values()))
        reason = f"第 {p} 页页下注说明原文发表情况及葡译者 {name}，属于译文来源说明。未见另列的正文引文或学术注释。"
        rule = "pt_translation_credit"
    else:
        rows = a.rows(p)
        selected = []
        for l in rows:
            m = _UNIT.fullmatch(l.text)
            if l.y < h * 0.65 or not m:
                continue
            unit = m[1].strip(" .")
            for author in meta.get("authors") or []:
                if "*" not in (author.get("markers") or []) or fold(author.get("affiliation") or "") != fold(
                    unit
                ):
                    continue
                if any(
                    n.y < l.y and n.text.endswith("*") and fold(n.text) == fold(author["name"]) for n in rows
                ):
                    selected.append((l, unit))
        if len(selected) != 1:
            return
        l, unit = selected[0]
        reason = f"第 {p} 页星号注仅标明作者单位「{unit}」，未见另列的正文引文或学术注释。"
        rule = "pt_affiliation_credit"
    a.absent(meta, _FIELD, reason, rule, pages)
    a.evidence[_FIELD] = {**a.location(l), "rule": rule, "quote": l.text[:650]}


def _continuation(a, p, prev):
    """A right-hand note can continue in the next left column below the running head."""
    if p >= a.count or prev.y < a.pages[p - 1]["h"] * 0.82:
        return []
    w, h = a.pages[p]["w"], a.pages[p]["h"]
    rows = sorted(
        (l for l in a.rows(p + 1) if l.x < w * 0.5 and l.end < w * 0.53 and l.y > h * 0.075),
        key=lambda l: (l.y, l.x),
    )
    if not rows or rows[0].y > h * 0.19 or not re.match(r"^[a-zà-ÿ]", rows[0].text):
        return []
    band = []
    for n in rows[:55]:
        if abs(n.size - prev.size) > 0.5 or abs(n.x - rows[0].x) > 6 or (band and n.y - band[-1].bottom > 9):
            break
        band.append(n)
    if not band or not band[-1].text.endswith((".", "!", "?")):
        return []
    return band


def _note_text(a, rows):
    """Keep a printed word break as a hyphen only if other readings also use it."""
    text = _join_column(rows)
    candidates = defaultdict(set)
    for prev, nxt in pairwise(rows):
        start = re.search(r"(\w+)-$", prev.text)
        end = re.match(r"[a-zà-ÿ]+", nxt.text)
        if start and end:
            candidates[prev.page].add((start[1], end[0]))
    for page, pairs in candidates.items():
        votes = defaultdict(set)
        for channel, line, _, _ in members(a, page):
            for left, right in pairs:
                if left + "-" + right in line.text:
                    votes[left, right].add(channel)
        for (left, right), sources in votes.items():
            if len(sources) >= 2:
                text = re.sub(r"\b" + re.escape(left + right) + r"\b", left + "-" + right, text)
    return text


def _split_notes(a, meta):
    """Use separate number spans, a native notes heading and a matching callout for every item."""
    if meta.get("footnote_refs"):
        return
    first = getattr(a, "article_start", None) or a.start
    for p in range(max(first, a.count - 2), a.count + 1):
        w = a.pages[p - 1]["w"]
        rows = sorted(a.rows(p), key=lambda l: (l.y, l.x))
        title = next(
            (l for l in rows if l.x >= w * 0.49 and l.text.strip().casefold() == "notas"),
            None,
        )
        if not title:
            continue
        right = [l for l in rows if l.y > title.bottom and l.x >= title.x - 3]
        starts = [l for l in right if abs(l.x - title.x) <= 3 and l.text.isdigit()]
        if not 2 <= len(starts) <= 14 or [n.text for n in starts] != [str(j + 1) for j in range(len(starts))]:
            continue
        preceding = [
            l.text
            for k in range(first, p + 1)
            for l in a.rows(k)
            if k < p or l.x < title.x - 3 or l.y < title.y
        ]
        calls = set(re.findall(r"(?<=[a-zà-ÿ.;:!?“”])(\d{1,2})(?=\s|[.,]|$)", "\n".join(preceding)))
        if not all(l.text in calls for l in starts):
            continue
        result = []
        for j, num in enumerate(starts):
            stop = starts[j + 1].y - 3 if j + 1 < len(starts) else a.pages[p - 1]["h"]
            band = [
                l
                for l in right
                if num.y - 2 <= l.y < stop and 4 <= l.x - num.x <= 45 and abs(l.size - num.size) < 0.5
            ]
            if not band or abs(band[0].y - num.y) > 3 or any(n.y - k.bottom > 10 for k, n in pairwise(band)):
                break
            if not band[-1].text.endswith((".", "!", "?")):
                if j + 1 != len(starts) or not (extra := _continuation(a, p, band[-1])):
                    break
                band.extend(extra)
            text = _note_text(a, band)
            if not 60 <= len(text) <= 2700:
                break
            result.append(_entry(a, num.text, text, [num, *band]))
        if len(result) == len(starts):
            a.set(
                meta,
                "footnote_refs",
                result,
                [title, *starts],
                "pt_verified_column_notes",
            )
            a.evidence["footnote_refs"]["page_end"] = result[-1]["page_end"]
            return


def apply(a, meta):
    """Run after the ordinary reference and note absence checks."""
    citations = meta.get("citation_spans") or []
    if not citations and not meta.get("footnote_refs") and a.language == "pt":
        _credit(a, meta)
        return
    evidence = a.evidence.get("citation_spans") or {}
    if not citations or evidence.get("rule") != a.language + "_printed_page_citation":
        return
    _issues(a, citations)
    if a.language == "pt":
        _split_notes(a, meta)
