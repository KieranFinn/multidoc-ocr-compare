"""Printed French endnotes, marginal notes and signed thesis footnotes.

Run inside article_pages, before finalizing the negative checks. Only recover missing
notes when the page supplies both the callout and its separately laid out text.
"""

from __future__ import annotations

import re
from collections import Counter

from layoutx.latin.affiliations import fold
from layoutx.latin.library import Block, plain
from layoutx.ru.source import join

_NOTE = re.compile(r"^Note +([1-9]\d{0,2}) +(.+)")
_MARGIN = re.compile(r"^([1-9]\d?) +[-–] +[A-ZÀ-Ý]")
_KEY = "citations_or_footnotes"


def _body_notes(lines):
    starts = [(i, int(m[1])) for i, l in enumerate(lines) if (m := _NOTE.match(l.text))]
    if len(starts) < 2 or [n for _, n in starts] != list(range(1, len(starts) + 1)):
        return []
    # A line break may separate an inline "Note" from its number. No
    # re-numbering is allowed, and every number must have one matching call.
    body = lines[: starts[0][0]]
    anchors = []
    for i, line in enumerate(body):
        s = line.text
        if s.endswith("Note") and i + 1 < len(body) and body[i + 1].page == line.page:
            s += " " + body[i + 1].text.split()[0]
        for m in re.finditer(r"Note +([1-9]\d{0,2})(?!\d)", s):
            anchors.append((int(m[1]), line))
    if [n for n, _ in anchors] != [n for _, n in starts]:
        return []
    out = []
    for j, (idx, n) in enumerate(starts):
        stop = starts[j + 1][0] if j + 1 < len(starts) else len(lines)
        group = lines[idx:stop]
        if any(abs(l.x - group[0].x) > 18 or abs(l.size - group[0].size) > 2 for l in group):
            return []
        value = _NOTE.match(join(l.text for l in group))[2]
        if not 10 <= len(value) <= 3800:
            return []
        out.append((str(n), value, group, anchors[j][1]))
    return out


def _acronym(a, p, margin, value):
    """A numbered glossary note may expand a dotted initialism without a raised callout."""
    words = re.findall(r"[A-Za-zÀ-ÿ]+", value)
    parts = [
        word
        for word in words
        if word.lower() not in {"d", "l", "les", "le", "la", "de", "des", "du", "et", "à"}
    ]
    if not (4 <= len(parts) <= 10 and all(len(s) >= 3 for s in parts)):
        return
    letters = fold("".join(part[0] for part in parts)).upper()
    abbreviation = ".".join(letters) + "."
    token = re.compile(r"(?<![\w.])" + re.escape(abbreviation) + r"(?!\w\.)")
    hits = [r for r in a.lines(p) if r.x > margin.end and r.size > margin.size and token.search(r.text)]
    if len(hits) != 1 or len(token.findall(hits[0].text)) != 1:
        return
    proof = " ".join(item.get("main_text") or "" for item in a.ocr(p).get("unified", ()))
    proof = " ".join(proof.split()).replace("’", "'")
    if abbreviation in proof and value.replace("’", "'") in proof:
        return hits[0]


def _margins(a, first):
    notes, uncertain = [], []
    for p in range(first, a.count + 1):
        w = a.pages[p - 1]["w"]
        lines = a.rows(p)
        for j, line in enumerate(lines):
            m = _MARGIN.match(line.text)
            if not m or line.end > 0.43 * w or line.size > 9:
                continue
            group = [line]
            for other in lines[j + 1 :]:
                if (
                    _MARGIN.match(other.text)
                    or abs(other.end - line.end) > 4
                    or abs(other.size - line.size) > 0.65
                    or not 0.6 * line.size < other.y - group[-1].y < 1.65 * line.size
                ):
                    break
                group.append(other)
            if len(group) < 2:
                continue
            value = re.sub(r"^\d+ +[-–] +", "", join(l.text for l in group))
            token = re.compile(r"(?:(?:\b[A-Z]\.){2,}|[A-Za-zÀ-ÿ-]+) +" + m[1] + r"(?=[,.]|\s+[a-zà-ÿ])")
            matches = [
                l for l in a.lines(p) if l.x > line.end and l.size > line.size and token.search(l.text)
            ]
            # A numbered criterion or figure can share the same digit. Prefer an
            # explicit expansion and record the basis instead of inventing a callout.
            if term := _acronym(a, p, line, value):
                notes.append((m[1], value, group, term, "printed_acronym"))
            elif len(matches) == 1:
                notes.append((m[1], value, group, matches[0]))
            elif len(value) >= 36:
                uncertain.append((p, m[1], value))
    return notes, uncertain


def _star_notes(a, first):
    """Identify a prose callout opposite a smaller, separately set note.

    Author stars that only label a contact or a laboratory are handled by
    affiliations. A one-line address is not evidence of a textual note.
    """
    notes, uncertain = [], []
    for p in range(first, a.count + 1):
        w = a.pages[p - 1]["w"]
        lines = a.rows(p)
        for j, line in enumerate(lines):
            mark = re.match(r"^(\*{1,3})\s+[A-ZÀ-Ý]", line.text)
            if not mark or not (line.end < w * 0.27 or line.x > w * 0.73):
                continue
            group = [line]
            for other in lines[j + 1 :]:
                if (
                    other.text.startswith("*")
                    or abs(other.x - line.x) > 3
                    or abs(other.size - line.size) > 0.5
                    or not 0.65 * line.size < other.y - group[-1].y < 1.6 * line.size
                ):
                    break
                group.append(other)
            if len(group) < 3:
                continue
            value = join(l.text for l in group).lstrip("* ")
            if (
                len(value) < 65
                or "@" in value
                or re.match(
                    r"(?i)(?:adresse|université|laboratoire|institut|présent|present address)\b",
                    value,
                )
            ):
                continue
            token = re.compile(r"[a-zà-ÿ]{3,}" + re.escape(mark[1]) + r"(?=[\s.,;:)]|$)")
            anchors = [
                l
                for l in lines
                if l.size > line.size
                and token.search(l.text)
                and (l.end < line.x or l.x > max(r.end for r in group))
                and abs(l.y - line.y) <= 0.18 * a.pages[p - 1]["h"]
            ]
            if len(anchors) == 1 and value.endswith((".", "!", "?", ")")):
                notes.append((mark[1], value, group, anchors[0]))
            else:
                uncertain.append((p, mark[1], value))
    return notes, uncertain


def _signed_thesis(a, first):
    # The author asterisk also introduces a thesis citation. Do not extend
    # the bibliography into the parenthesised postal address that follows.
    lines = a.rows(first)
    signed = [l for l in lines if re.search(r"\w\s*\*$", l.text) and len(l.text) < 90]
    if not signed:
        return None
    for b in a.ocr(first).get("unified", []):
        for t in (b.get("main_text") or "").splitlines():
            m = re.match(r"^\*\s+([A-ZÀ-Ý][a-z]?\.\s+([A-ZÀ-Ý][\w'’-]{3,}),\s+.+)", t)
            if not m:
                continue
            text = plain(m[1])
            work = re.split(r"\s+\((?=(?:Centre|Institut|Laboratoire|Université|École)\b)", text)[0]
            if not re.search(r"\b(?:Mémoire|Thèse)\b.+\b(?:19|20)\d\d,\s*\d+\s*pages\b", work):
                continue
            name = m[2].casefold()
            marks = [l for l in signed if re.sub(r"\s+", "", l.text).casefold().endswith(name + "*")]
            starts = [
                j
                for j, l in enumerate(lines)
                if name in l.text.casefold()
                and re.match(r"^[•*]\s+", l.text)
                and l.y > 0.64 * a.pages[first - 1]["h"]
            ]
            if len(marks) != 1 or len(starts) != 1:
                continue
            line = lines[starts[0]]
            if marks[0].y >= line.y:
                continue
            group = [
                l
                for l in lines
                if l.y >= line.y
                and l.y < line.y + 10 * line.size
                and l.x >= line.x - 4
                and l.x < line.end
                and l.size <= line.size + 0.5
            ]
            return ("*", text, group, marks[0]), work
    return None


def _make(a, num, value, lines, anchor, basis=None):
    from layoutx.latin.bibliography import _entry

    blocks = [Block(l, "Footnote", None, l.text, l.text, a.pages[l.page - 1]["w"]) for l in lines]
    note = _entry(a, value, blocks, note=num)
    note["anchor"] = dict(a.location(anchor), quote=anchor.text[:220])
    if basis:
        note["anchor"]["basis"] = basis
    return note


def _thesis_byline(a, meta, thesis):
    (_, note, lines, anchor), work = thesis
    authors = meta.get("authors") or []
    text = note[len(work) :].strip()
    if text and "affiliations" in a.absences:
        # A research location and a postal address alone do not establish employment.
        a.absences.pop("affiliations")
        a.flags["affiliations"] = (
            f"第 {anchor.page} 页署名星号注在论文出处后列有研究单位和地址，是否为作者所属机构需核对。"
        )
        a.evidence["possible_affiliation"] = {
            **a.location(lines),
            "rule": "fr_thesis_address",
            "quote": re.split(r",\s*(?:BP|[0-9])", text.lstrip("("))[0][:160],
        }
    if len(authors) != 1 or a.flags.get("authors"):
        return
    person = authors[0]
    short = re.fullmatch(r"([A-ZÀ-Ý])\.\s+([A-ZÀ-Ý][\w'’-]{3,})", person.get("name") or "")
    printed = re.fullmatch(r"([A-ZÀ-Ý][a-zà-ÿ-]{2,})\s+([A-ZÀ-Ý ]{4,})\s*\*", anchor.text)
    if not short or not printed or printed[1][0] != short[1]:
        return
    family = printed[2].replace(" ", "")
    if family.casefold() != short[2].casefold():
        return
    if not any(
        (printed[1] + family).casefold() in re.sub(r"\s+", "", r.text).casefold()
        and r.y <= anchor.bottom + 6
        and r.bottom >= anchor.y - 6
        for r in a.ocr_lines(anchor.page)
    ):
        return
    full = printed[1] + " " + short[2]
    person.update(a.location(anchor), name=full, markers=["*"])
    person["evidence"] = {
        "parser": "fr_signed_thesis_byline",
        "line": anchor.text,
        "abbreviation": short[0],
    }
    a.set(meta, "authors", [person], [anchor], "fr_signed_thesis_byline")


def apply(a, meta, first):
    if a.language != "fr" or meta.get("footnote_refs") or meta.get("citation_spans"):
        return
    body = [l for p in range(first, a.count + 1) for l in a.rows(p)]
    notes = _body_notes(body)
    uncertain = []
    if not notes:
        notes, uncertain = _margins(a, first)
        stars, unresolved = _star_notes(a, first)
        notes.extend(stars)
        uncertain.extend(unresolved)
    thesis = None
    if not notes and not uncertain:
        thesis = _signed_thesis(a, first)
        if thesis:
            notes = [thesis[0]]
            _thesis_byline(a, meta, thesis)
    if notes:
        entries = [_make(a, *data) for data in notes]
        a.set(meta, "footnote_refs", entries, notes[0][2][:3], "fr_printed_note_callouts")
        meta.setdefault("footnote_ref_validation", {}).update(
            entry_count=len(entries),
            per_page=dict(Counter(str(e["page"]) for e in entries)),
            candidate_blocks=len(entries),
            dup_alarm=[],
        )
        if thesis and not meta.get("references"):
            (_, _, lines, anchor), work = thesis
            entry = _make(a, "*", work, lines, anchor)
            author, _, title = work.partition(", ")
            title = re.split(r"\.\s+(?:Mémoire|Thèse)\b", title, maxsplit=1)[0]
            dates = re.findall(r"\b(?:19|20)\d\d\b", work)
            entry.update(
                style="footnote",
                authors=[author],
                authors_raw=author,
                title=title or None,
                year=dates[0] if len(dates) == 1 else None,
            )
            a.set(meta, "references", [entry], lines[:3], "fr_signed_thesis_reference")
        a.absences.pop(_KEY, None)
    if uncertain:
        page, num, value = uncertain[0]
        a.absences.pop(_KEY, None)
        a.flags[_KEY] = f"第 {page} 页有边注 {num}「{value[:96]}」，未确认正文上标，需核对。"
