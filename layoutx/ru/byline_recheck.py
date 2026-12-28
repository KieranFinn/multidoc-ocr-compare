"""Verify compact author initials, eponymous institutions and multiple byline links."""

import re
from collections import defaultdict

from . import affiliations
from .source import join, key

_SUFFIX = re.compile(r"\b(?:им\.?|имени(?: академика)?)\s*(?:[А-ЯЁ]\.?\s*){0,2}$")
_EPONYM = re.compile(
    r"\b(?:им\.|имени(?: академика)?)\s*(?:[А-ЯЁ]\.\s*){1,2}[А-ЯЁ][а-яё-]{2,}»?"
    r"(?: Национального исследовательского университета «[^»]{4,65}»|, филиал в г\. [А-ЯЁ][а-яё-]+)?"
)
_STUDY = re.compile(r"^\d(?:-го)? (?:года(?: обучения)?|курса|бакалавриата)[;,]?\s+")
_MARKS = str.maketrans("асе", "ace")
_LOOKALIKE = str.maketrans("ABCEHKMOPTXY", "АВСЕНКМОРТХУ")


def _record(a, field, rule, rows, **info):
    """Keep the existing extraction audit and attach the source of each refinement."""
    loc = a.location(rows)
    proof = dict(loc, rule=rule, **info)
    a.changes[field] = rule
    evidence = a.evidence.setdefault(field, dict(loc, rule=rule))
    evidence.setdefault("refinements", []).append(proof)
    return proof


def _name(a, u, line):
    """Require the same family name and independent confirmation of all initials."""
    name = u["name"]
    if a.profile == "society":
        # A superscript can interrupt the last initial before its closing period.
        m = re.fullmatch(r"([А-ЯЁ][а-яё-]+) ([А-ЯЁA-Z])\.?(?:([А-ЯЁA-Z])\.)?", name)
        if not m:
            return
        last = re.escape(m[1])
        printed = re.search(rf"\b{last}\s+([А-ЯЁA-Z])\.?\s*([А-ЯЁA-Z])\.?\s*(\d{{1,3}})\.?(?=,|$)", line.text)
        if not printed:
            return
        first, middle, number = printed.groups()
        if first != m[2] or (m[3] and middle != m[3]) or u.get("markers") not in ([], [number]):
            return
        first, middle = first.translate(_LOOKALIKE), middle.translate(_LOOKALIKE)
        full = f"{m[1]} {first}.{middle}."
        if full == name and u.get("markers") == [number]:
            return
        # The numbered biographical note must spell out both given names.
        pattern = re.compile(rf"^{number}\s*{last} {first}[а-яё-]+ {middle}[а-яё-]+\b")
        matches = [r for r in a.rows(line.page) if r.y > line.y and pattern.search(r.text)]
        if len(matches) != 1 or number not in re.split(r"[,;]\s*", line.superscripts):
            return
        u["markers"] = [number]
    elif a.profile == "hse":
        m = re.fullmatch(r"([А-ЯЁ][а-яё-]+) ([А-ЯЁ])\.", name)
        if not m:
            return
        printed = re.search(rf"\b{re.escape(name)}-([А-ЯЁ])\.([А-ЯЁ])\.", line.text)
        if not printed:
            return
        full = printed[0]
        pattern = re.compile(rf"^{re.escape(m[1])} {m[2]}[а-яё]+-{printed[1]}[а-яё]+ {printed[2]}[а-яё]+\b")
        matches = [r for r in a.rows(line.page) if r.y > line.y and pattern.search(r.text)]
        if len(matches) != 1:
            return
    elif a.profile == "informatics":
        m = re.fullmatch(r"([А-ЯЁ])\.-([А-ЯЁ]\.) ([А-ЯЁ][а-яё-]+)", line.text)
        if not m or name != f"{m[2]} {m[3]}":
            return
        full = line.text
        reversed_name = f"{m[3]} {m[1]}.-{m[2]}"
        matches = [
            r
            for r in a.rows(line.page)
            if r.text.startswith(("Цитирование:", "Для цитирования:")) and reversed_name in r.text
        ]
        if len(matches) != 1:
            return
    else:
        return
    proof = _record(
        a,
        "authors",
        "ru_confirmed_initials",
        [line],
        before=name,
        value=full,
        confirmation=a.location(matches),
    )
    u["name"] = full
    u["evidence"]["confirmed_name"] = proof
    if "author_affiliation" in a.flags:
        a.flags["author_affiliation"] = a.flags["author_affiliation"].replace(name, full)


def _complete(s, rows):
    """Restore honorific names lost when 'Г.' is interpreted as the city prefix 'г.'."""
    text = join(l.text for l in rows)
    old = _SUFFIX.search(s)
    if old:
        # Align the abbreviated ending in the exact same institutional note.
        names = [
            m
            for m in _EPONYM.finditer(text)
            if m[0].startswith(old[0]) and key(text[: m.start()]).endswith(key(s[: old.start()])[-18:])
        ]
        if len(names) == 1:
            s = s[: old.start()] + names[0][0]
    if _STUDY.match(s) and re.search(r"\b(?:аспирант|магистрант|студент(?:ка)?)\s+\d", text, re.I):
        unit = _STUDY.sub("", s)
        if affiliations.ORG.search(unit) and key(unit) in key(text):
            s = unit
    return s


def _units(a, m, notes):
    choices = defaultdict(dict)
    for s, rows in notes:
        if s in m["affiliations"] and (_SUFFIX.search(s) or _STUDY.match(s)):
            choices[s].setdefault(_complete(s, rows), rows)
    fixes = {}
    for old, found in choices.items():
        if len(found) != 1 or old in found:
            continue
        ((new, rows),) = found.items()
        fixes[old] = new
        _record(a, "affiliations", "ru_verified_institution", rows, before=old, value=new)
    if fixes:
        m["affiliations"] = list(dict.fromkeys(fixes.get(s, s) for s in m["affiliations"]))
        for person in m["authors"]:
            if person.get("affiliation") in fixes:
                person["affiliation"] = fixes[person["affiliation"]]
                a.changes.setdefault("authors", "ru_verified_institution")
            for link in person["evidence"].get("affiliations", []):
                if link.get("value") in fixes:
                    link["value"] = fixes[link["value"]]
    return [(fixes.get(s, s), rows) for s, rows in notes]


def _markers(a, line):
    # Some journals place the raised letters in a separate, smaller PDF line.
    marks = line.superscripts
    if not marks:
        small = [
            l.text
            for l in a.rows(line.page)
            if -5 < l.x - line.end < 10
            and abs(l.y - line.y) < 6
            and l.size < line.size * 0.85
            and re.fullmatch(r"[a-gасе](?:[,;]\s*[a-gасе])+\*?", l.text)
        ]
        if len(small) != 1:
            return []
        marks = small[0]
    return re.split(r"[,;]\s*", marks.rstrip("*").translate(_MARKS))


def _posts(a, m, notes):
    # The UI shows one primary affiliation. Keep all labeled institutions in print order.
    index = defaultdict(list)
    for value, rows in notes:
        label = re.match(r"^([a-gасе])\s+", rows[0].text)
        if label and value in m["affiliations"]:
            index[label[1].translate(_MARKS)].append((value, rows))
    for u, line in zip(m["authors"], a.byline_rows):
        codes = [s.translate(_MARKS) for s in u.get("markers") or []]
        if len(codes) < 2 or u["evidence"].get("affiliations") or len(set(codes)) != len(codes):
            continue
        if codes != _markers(a, line) or not all(len(index[c]) == 1 for c in codes):
            continue
        assigned = [index[c][0] for c in codes]
        if any(rows[0].page != line.page or rows[0].y <= line.y for _, rows in assigned):
            continue
        previous = u.get("affiliation")
        if previous and previous not in {s for s, _ in assigned}:
            # An earlier occupational description remains available, independently
            # of its parent institution printed in the affiliation key.
            found = [rs for s, rs in notes if s == previous]
            if len(found) != 1:
                continue
            u["evidence"]["position_note"] = dict(a.location(found[0]), value=previous)
        affiliations._link_posts(a, u, assigned, "ru_multiple_byline_posts")
        for code, link in zip(codes, u["evidence"]["affiliations"]):
            link["marker"] = code
        _record(
            a,
            "authors",
            "ru_multiple_byline_posts",
            [line],
            name=u["name"],
            markers=codes,
            affiliations=u["evidence"]["affiliations"],
        )


def apply(a, meta):
    """Only refine freshly parsed names. Skip manual authors and ambiguous matches."""
    authors = meta.get("authors")
    if (
        not authors
        or len(authors) != len(a.byline_rows)
        or any((u.get("evidence") or {}).get("parser") != "ru_byline" for u in authors)
    ):
        return
    for u, line in zip(authors, a.byline_rows):
        _name(a, u, line)
    values = meta.get("affiliations")
    if not values:
        return
    multiple = a.profile in ("foresight", "informatics") and any(
        len(u.get("markers") or []) > 1 and not u["evidence"].get("affiliations") for u in authors
    )
    if multiple or any(_SUFFIX.search(s) or _STUDY.match(s) for s in values):
        notes = _units(a, meta, affiliations.extract(a))
        if multiple:
            _posts(a, meta, notes)
