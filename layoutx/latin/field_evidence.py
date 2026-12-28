"""French archive-cover discrepancies with independent printed and OCR evidence.

Pass after note_credits. A cover citation cannot overwrite two matching
printed series identifiers. A street number cannot stand for a signed footnote.
"""

from __future__ import annotations

import re
from collections import defaultdict
from copy import deepcopy

from layoutx.latin.affiliations import fold
from layoutx.latin.readings import members
from layoutx.ru.bibliography import _FIELDS

_BANNER = re.compile(r"(?i)\b(Revue de l[’']École doctorale ED\s+(\d{2,4}))\b")
_TOC = re.compile(r"(?i)\brésumés,?\s+mots[- ]cl[ée]s et biographies des auteurs\b")
_STAR = re.compile(r"^\s*((?:\*\s*){1,3})([A-ZÀ-Ý].{3,})")
_STREET = re.compile(r"(?i)^(?:rue|boulevard|avenue|place|chemin|impasse)\b")
_NAME = r"[A-ZÀ-Ý][A-Za-zÀ-ÿ-]+(?: [A-ZÀ-Ý][A-Za-zÀ-ÿ'’-]+){1,3}"
_TWO = re.compile(r"^par (" + _NAME + r") \(\*\) et (" + _NAME + r") \(\*\*\)$", re.IGNORECASE)
_CITE = "citations_or_footnotes"
_NOTE = "fr_verified_credit_notes"


def _value(meta, k):
    v = meta.get(k)
    return v.get("value") if isinstance(v, dict) else v


def _at(a, lines):
    return dict(a.location(lines), quote=" ".join(l.text for l in lines)[:500])


def _banner(a, p, series):
    name, number = [], []
    support = defaultdict(set)
    for ch, line, *_ in members(a, p):
        if line.y > a.pages[p - 1]["h"] * 0.25:
            continue
        if re.match(re.escape(series) + r"(?=\s|$)", line.text, re.IGNORECASE):
            support["name"].add(ch)
            name.append(line)
        if q := _BANNER.search(line.text):
            support[q[2]].add(ch)
            number.append((q, line))
    if len(support) != 2 or len(support["name"]) < 2 or not name or not number:
        return
    m, row = number[0]
    if len(support[m[2]]) < 2:
        return
    rows = [name[0], row]
    return (m[2], m[1], rows, {"channels": {k: sorted(v) for k, v in support.items()}, **_at(a, rows)})


def _covers(a, m, protected, changes):
    if "journal" in protected or a.count < 4:
        return
    value = _value(m, "journal") or ""
    archive = re.fullmatch(
        r"([A-ZÀ-Ý][\wà-ÿ-]{3,})\.\s+(?i:Revue de l[’']école doctorale .{2,120}? ED\s+(\d{2,4}))", value
    )
    if not archive:
        return
    archive_at = next((l for l in a.rows(1) if fold(value) in fold(l.text)), None)
    if not archive_at:
        return
    opening = _banner(a, 2, archive[1])
    final = _banner(a, a.count, archive[1])
    if not (opening and final and opening[0] == final[0] != archive[2]):
        return
    entry = {
        "rule": "fr_two_issue_banners",
        "before": deepcopy(m["journal"]),
        "prior": deepcopy(a.evidence.get("journal")),
        "archive": _at(a, [archive_at]),
        "printed": [opening[3], final[3]],
    }
    a.set(m, "journal", archive[1] + ". " + opening[1], opening[2], entry["rule"])
    a.evidence["journal"].update(secondary=final[3], archive=entry["archive"])
    a.flags["journal"] = (
        f"第2页和第{a.count}页原刊刊头均为 ED {opening[0]}，第1页存档题录为 ED {archive[2]}。采用原刊刊名，异名待核。"
    )
    changes["journal"] = entry
    rows = a.ocr_lines(a.count)
    title = fold(_value(m, "title") or "")[:35]
    article = next((r for r in rows if len(title) > 20 and title in fold(r.text)), None)
    contents = next((r for r in rows if _TOC.search(r.text)), None)
    if not (article and contents and article.y < contents.y):
        return
    label = _TOC.search(contents.text)[0]
    if re.search(r"\b\d{1,3}\b", contents.text.replace(label, "")[:12]):
        return
    supplements = {"contents": _at(a, [contents]), "article": _at(a, [article]), "prior": {}}
    for field, zh in [("abstract", "摘要"), ("keywords", "关键词")]:
        if field in protected or _value(m, field) or field not in a.absences or field in a.flags:
            continue
        supplements["prior"][field] = deepcopy(a.absences[field])
        a.absences[field] = {
            **a.absences[field],
            "reason": f"本篇正文未见法语{zh}。第{a.count}页整刊目录另列“{label}”，未指明对应本篇，文件未收该栏目内容。",
        }
    if supplements["prior"]:
        entry["supplements"] = supplements


def _signed_column(a, p, count):
    """Native star anchors and continuous postal lines must match two original OCR readings."""
    rows = a.rows(p)
    starts = [
        (i, l, q)
        for i, l in enumerate(rows)
        if l.y > a.pages[p - 1]["h"] * 0.5 and l.size < 10 and (q := _STAR.match(l.text))
    ]
    if [q[1].replace(" ", "") for i, l, q in starts] != ["*" * j for j in range(1, count + 1)]:
        return
    readings = defaultdict(lambda: defaultdict(set))
    for ch, l, *_ in members(a, p):
        text = l.text.strip(" *")
        if re.search(r"(?i)cedex(?:\s*\d+)?$", text):
            readings[fold(text)][text].add(ch)
    result = []
    for i, start, q in starts:
        lines = [start]
        for l in rows[i + 1 : i + 11]:
            if (
                abs(l.x - start.x) > 11
                or abs(l.size - start.size) > 0.8
                or l.y <= lines[-1].y
                or l.y - lines[-1].y > 7 * l.size
                or _STAR.match(l.text)
            ):
                break
            lines.append(l)
            if re.search(r"(?i)cedex(?:\s*\d+)?$", l.text):
                break
        key = fold(q[2] + " " + " ".join(l.text for l in lines[1:]))
        if key not in readings or len(lines) < 2:
            return
        forms = readings[key]
        choices = [(s, ch) for s, ch in forms.items() if len(ch) >= 2]
        if len(choices) != 1:
            return
        text, channels = choices[0]
        marker = q[1].replace(" ", "")
        note = {
            **dict.fromkeys(_FIELDS),
            **a.location(lines),
            "page_end": p,
            "num": marker,
            "raw": text,
            "authors": [],
            "et_al": False,
            "confidence": {"level": "high", "source": _NOTE},
        }
        result.append((note, {**_at(a, lines), "reading": text, "num": marker, "channels": sorted(channels)}))
    return result


def _store(a, m, changes, notes, sites):
    changes["footnote_refs"] = {
        "before": m["footnote_refs"],
        "prior": deepcopy(a.evidence.get("footnote_refs")),
        "printed": sites,
    }
    m["footnote_refs"] = notes
    a.changes["footnote_refs"] = _NOTE
    a.evidence["footnote_refs"] = {"rule": _NOTE, "locations": sites}


def _dossiers(a, m, protected, changes):
    ns = m.get("footnote_refs") or []
    if (
        len(ns) != 1
        or any(c.get("linked_notes") for c in m.get("citation_spans") or [])
        or ns[0].get("manual")
        or {"footnote_refs", "citation_spans", "references", _CITE} & protected
    ):
        return
    old = ns[0]
    people = m.get("authors") or []
    p = old.get("page")
    if not p or not people or not isinstance(old.get("raw"), str):
        return
    # Consecutive short articles use the same star with different signatories.
    if len(people) == 1 and old.get("num") == "*" and p == a.count == 2 and a.evidence.get("note_credits"):
        by = []
        for page in (1, p):
            names = [l for l in a.rows(page) if re.fullmatch(r"par [^*\d]{7,57}\s*\*", l.text, re.IGNORECASE)]
            if len(names) != 1:
                return
            by.append(names[0])
        u = people[0]
        unit = u.get("affiliation")
        if (
            not unit
            or not u.get("name")
            or fold(u["name"]) not in fold(by[0].text)
            or fold(u["name"]) in fold(by[1].text)
        ):
            return
        if fold(unit) in fold(old["raw"]):
            return
        items = _signed_column(a, 1, 1)
        if not items or not fold(items[0][0]["raw"]).startswith(fold(unit)):
            return
        on_second = next(
            (
                l
                for l in a.rows(p)
                if l.y > by[1].y and _STAR.match(l.text) and fold(old["raw"]).startswith(fold(l.text))
            ),
            None,
        )
        if not on_second:
            return
        first, site = items[0]
        other = {**_at(a, [on_second]), "num": "*", "reading": old["raw"], "role": "other_signature"}
        _store(a, m, changes, [first, old], [site, other])
        proof = a.evidence["note_credits"]
        changes["footnote_refs"]["previous_credit"] = deepcopy(proof)
        proof["separate_signatures"] = [_at(a, [l]) for l in by]
        proof["notes"] = [dict(site, role="affiliation"), other]
        proof["review"] = "第1页和第2页仅见不同文章的署名单位注，分别保留。未检出独立正文引文，需核对。"
        a.flags[_CITE] = proof["review"]
        return
    if (
        len(people) != 2
        or not str(old.get("num")).isdigit()
        or not _STREET.match(old["raw"])
        or {"authors", "affiliations"} & protected
        or p == 1
    ):
        return
    if [u.get("markers") for u in people] != [["*"], ["**"]]:
        return
    current = m.get("affiliations") or []
    if len(current) != 2 or not all(u.get("name") and u.get("affiliation") in current for u in people):
        return
    sign = next((l for l in a.rows(p) if _TWO.fullmatch(l.text)), None)
    if not sign:
        return
    names = _TWO.fullmatch(sign.text).groups()
    if not all(fold(name.split()[-1]) == fold(u["name"].split()[-1]) for name, u in zip(names, people)):
        return
    witness = {ch for ch, l, *_ in members(a, p) if all(fold(name) in fold(l.text) for name in names)}
    if len(witness) < 2:
        return
    parts = _signed_column(a, p, 2)
    if not parts:
        return
    notes = [n for n, site in parts]
    if not fold(notes[1]["raw"]).endswith(fold(str(old["num"]) + old["raw"])):
        return
    pairs = []
    for j, (note, u) in enumerate(zip(notes, people)):
        start = re.sub(r"^(?:Chargé[e]? de recherche au |Ingénieur du [A-Z-]+,\s*)", "", note["raw"])
        clean = re.split(
            r",\s*\d+\s+(?:rue|avenue|boulevard|place|chemin|impasse)\b",
            start,
            maxsplit=1,
            flags=re.IGNORECASE,
        )
        if len(clean) != 2:
            return
        unit = clean[0]
        prior = re.sub(r",\s*\d$", "", u["affiliation"])
        if len(prior) < 21 or not fold(unit).startswith(fold(prior)):
            return
        pairs.append(unit)
    rule = "fr_two_signed_addresses"
    new = deepcopy(people)
    adoption = []
    for u, name, unit in zip(new, names, pairs):
        u["affiliation"] = unit
        suffix = u["name"].split()[-1]
        printed = name.rsplit(" ", 1)[0] + " " + suffix
        if fold(printed) != fold(u["name"]):
            old_initials = fold(u["name"].rsplit(" ", 1)[0])
            initials = fold("".join(x[:1] for x in re.split(r"[\s-]+", name.rsplit(" ", 1)[0])))
            if len(old_initials) > 4 or initials == old_initials:
                return
            stored = next((l for l in a.rows(1) if u["name"] in l.text), None)
            if not stored:
                return
            adoption.append([u["name"], printed, _at(a, [stored])])
            u["name"] = printed
            u.update(a.location(sign))
            u["evidence"] = {**(u.get("evidence") or {}), "parser": rule, "line": sign.text}
    if not adoption:
        return
    proof = {**_at(a, [sign]), "rule": rule, "readings": sorted(witness), "aliases": adoption}
    changes["signed"] = {
        "before": {"authors": people, "affiliations": current},
        "evidence": proof,
        "previous_author": deepcopy(a.evidence.get("authors")),
        "previous_unit": deepcopy(a.evidence.get("affiliations")),
    }
    _store(a, m, changes, notes, [s for n, s in parts])
    m["authors"] = new
    m["affiliations"] = pairs
    a.evidence["authors"] = proof
    a.evidence["affiliations"] = {
        **proof,
        "notes": [dict(site, marker=n["num"], text=unit) for (n, site), unit in zip(parts, pairs)],
    }
    a.changes.update(authors=rule, affiliations=rule)
    a.flags.setdefault(
        "authors",
        f"第1页存档署名 {adoption[0][0]} 与第{p}页原刊完整署名 {adoption[0][1]} 的名字首字母冲突，采用原刊全名待核。",
    )


def apply(a, meta, language, *, protected=()):
    if (
        language != "fr"
        or meta.get("manual")
        or meta.get("manual_note")
        or getattr(a, "incomplete_source", False)
        or "printed_field_review" in a.evidence
    ):
        return
    locked = set(protected) | set(getattr(a, "protected", ()) or ())
    changes = {}
    _covers(a, meta, locked, changes)
    _dossiers(a, meta, locked, changes)
    if changes:
        a.evidence["printed_field_review"] = changes
