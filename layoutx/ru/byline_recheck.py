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
_ROLE_TAIL = re.compile(r"^(?:исследователь|эмерит|магистр)\b")
_ADDRESS_LABEL = re.compile(r"\.\s+[AА]д[рp][еe][сc]\b", re.I)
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
    if a.profile == "sociology":
        # A narrow author column can wrap the patronymic onto the next
        # bold line. A translation in parentheses or a job title is separate.
        if not (
            name == line.text and line.bold and line.x < 135 and line.size < 12
            and re.fullmatch(r"[А-ЯЁ-]{2,} [А-ЯЁ][а-яё-]+", name)
        ):
            return
        block = [r for r in a.rows(line.page) if r.block == line.block and r.y > line.y + 1]
        if not block:
            return
        row = block[0]
        suffix = re.fullmatch(r"([А-ЯЁ][а-яё-]+(?:вна|вич|ична|инична))\s*[—―–]", row.text)
        if not (
            suffix and row.bold and abs(row.x - line.x) < 3
            and abs(row.size - line.size) < 0.4 and abs(row.y - line.bottom) < 4
        ):
            return
        full = name + " " + suffix[1]
        rows = [line, row]
        proof = _record(
            a, "authors", "ru_sidebar_patronymic", rows, before=name, value=full,
            quote=join(r.text for r in rows),
        )
        u.update(a.location(rows))
        u["name"] = full
        u["evidence"]["confirmed_name"] = proof
        return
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
    if marker := _ADDRESS_LABEL.search(s):
        # The excerpt may end before the colon. Require the printed label
        # with its colon in the same biography, without inferring addresses.
        found = _ADDRESS_LABEL.search(text)
        unit = s[:marker.start()].strip()
        if (
            found and text[found.end():].lstrip().startswith(":")
            and affiliations.ORG.search(unit) and key(text[:found.start()]).endswith(key(unit))
        ):
            return unit
    if _ROLE_TAIL.match(s):
        # Trimmed credentials must not leave half of a hyphenated post.
        base = join(l.baseline_text or l.text for l in rows)
        compound = re.search(r"\b(?:профессор|доцент|студент(?:ка)?)-" + re.escape(s), base, re.I)
        if compound:
            return compound[0]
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
        if s in m["affiliations"] and (
            _SUFFIX.search(s) or _STUDY.match(s) or _ROLE_TAIL.match(s) or _ADDRESS_LABEL.search(s)
        ):
            choices[s].setdefault(_complete(s, rows), rows)
    fixes = {}
    for old, found in choices.items():
        if len(found) != 1 or old in found:
            continue
        ((new, rows),) = found.items()
        fixes[old] = new
        proof = _record(a, "affiliations", "ru_verified_institution", rows, before=old, value=new)
        if _ADDRESS_LABEL.search(old):
            proof.update(
                quote=join(r.text for r in rows),
                names=[p["name"] for p in m["authors"] if p.get("affiliation") == old],
            )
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


_UNIT_START = re.compile(
    r"^(?:департамент\b|факультет\b|институт\b|университет\b|кафедра\b|"
    r"директор Центра\b|декан факультета\b|[A-Z][A-Za-z ]+ University\b)", re.I
)
_SUBJECT = re.compile(
    r"^([а-яё -]{4,54}?(?: им\. [А-ЯЁ][а-яё]+ [А-ЯЁ][а-яё]+)?) "
    r"((?:Школы|факультета|[А-ЯЁ][а-яё-]+ университета)\b.+|[А-ЯЁ][а-яё-]+ университета)$"
)


def _parallel_position(a, value, raw, page):
    """Require the same person's independent English biography and an explicit comma."""
    subject = _SUBJECT.match(value)
    if not subject or value not in raw:
        return
    org_term = affiliations.ORG.search(subject[1])
    if org_term and not re.fullmatch(r"в области [а-яё -]+ организации", subject[1]):
        return
    head = re.search(
        r"\(([A-Za-zÀ-ž,. -]+)\)\s*[—―–]\s*(доцент|профессор)\s+$", raw.partition(value)[0], re.I
    )
    if not head:
        return

    def tokens(text):
        return sorted(re.findall(r"[a-zà-ž]+", text.lower()))

    name = tokens(head[1])
    if len(name) < 2:
        return
    expected = "School" if subject[2].startswith(("Школы", "факультета")) else "University"
    found = []
    for p in range(page + 1, a.count + 1):
        groups = defaultdict(list)
        for r in a.rows(p):
            if r.x < 140 and r.end < 270 and r.size <= 12.5:
                groups[r.block].append(r)
        for group in groups.values():
            text = join(r.text for r in group).partition("Address:")[0].strip()
            parts = re.split(r"\s+[—―–]\s+", text, 1)
            if len(parts) != 2 or tokens(parts[0]) != name:
                continue
            if org_term and " of Organizations, " not in parts[1]:
                continue
            if re.search(r"\bProfessor of [A-Za-z -]{3,55}, (?:[A-Za-z]+ ){0,3}" + expected + r"\b", parts[1]):
                found.append(dict(a.location(group), quote=text))
    if len(found) == 1:
        return head[2] + " " + subject[1], subject[2], found[0]


def _detached_position(value, raw):
    """Detect a residue left by stripping only the first word of a role."""
    fragment, comma, institute = value.partition(", ")
    if not comma or not _UNIT_START.match(institute) or value not in raw:
        return
    match = re.search(r"\b(профессор|студент(?:ка)?)\s+$", raw.partition(value)[0], re.I)
    if not match or len(fragment) > 60 or affiliations.ORG.search(fragment):
        return
    if match[1].lower() == "профессор":
        if not re.fullmatch(r"(?:[а-яё -]+|им\. [А-ЯЁ][а-яё]+\. [А-ЯЁ][а-яё-]+ в области [а-яё-]+)", fragment):
            return
    elif fragment not in ("бакалавриата", "магистратуры"):
        return
    return match[1] + " " + fragment, institute, None


def _separate_details(a, meta, notes):
    """Keep a complete printed role when its first word was previously stripped."""
    if a.profile not in ("media", "hse", "sociology"):
        return notes
    candidates = defaultdict(list)
    for text, rows in notes:
        if text not in meta["affiliations"]:
            continue
        raw = join(r.text for r in rows)
        role = _detached_position(text, raw)
        if not role and a.profile == "sociology" and rows:
            role = _parallel_position(a, text, raw, rows[0].page)
        candidates[text].append((rows, raw, role))
    replacements = {}
    for before, groups in candidates.items():
        if not all(role for _, _, role in groups) or len({role[1] for _, _, role in groups}) != 1:
            continue
        # Repeated identical faculty lines in separate, individually signed
        # biographies need a distinct piece of evidence for each author.
        linked = []
        owners = [u for u in meta["authors"] if u.get("affiliation") == before]
        for rows, raw, role in groups:
            people = affiliations._match_authors(a, meta["authors"], rows)
            if not people and len(groups) == len(owners) == 1:
                people = owners
            if len(people) != 1 or people[0] not in owners:
                break
            linked.append((people[0], rows, role, raw))
        if not len(linked) == len(groups) == len({id(x[0]) for x in linked}) == len(owners):
            continue
        value = groups[0][2][1]
        replacements[before] = value
        for person, rows, (role, _, confirmation), raw in linked:
            detail = _record(
                a, "affiliations", "ru_incomplete_role", rows, before=before, value=value,
                names=[person["name"]], position=role, quote=raw,
            )
            if len(groups) == 1:
                detail.update(prefix=before.removesuffix(value), suffix="")
            if confirmation:
                detail["confirmation"] = confirmation
            person["evidence"].setdefault("institution_details", []).append(detail)
            person["affiliation"] = value
            for link in person["evidence"].get("affiliations", []):
                if link["value"] == before:
                    link["value"] = value
            a.changes.setdefault("authors", "ru_incomplete_role")
    if replacements:
        meta["affiliations"] = list(dict.fromkeys(replacements.get(t, t) for t in meta["affiliations"]))
    return [(replacements.get(s, s), rows) for s, rows in notes]


def _other_post(a, value, raw):
    if value not in raw:
        return
    _, _, tail = raw.partition(value)
    match = re.fullmatch(r"([^;]*);\s*([^;]+);?\s*", tail)
    if not match:
        return
    gap, second = match.groups()
    if a.profile == "corporate" and re.search(r"\b\d{6}\b", gap):
        if not re.match(r"(?:профессор|доцент|преподаватель|финансовый аналитик)\b", second, re.I):
            return
        post = affiliations.ADDRESS.split(second, 1)[0].rstrip(" ,;.")
        if affiliations.ORG.search(post) or re.fullmatch(r"финансовый аналитик, «[^»]+»", post, re.I):
            return post
    if a.profile == "hse" and not gap.strip() and re.search(r"\bим\. [А-ЯЁ]\.[А-ЯЁ]\. \S+$", value):
        post = affiliations.ADDRESS.split(second, 1)[0].rstrip(" ,;.")
        if re.match(r"(?:доцент|профессор|преподаватель)\b", post, re.I) and affiliations.ORG.search(post):
            return post
    if a.profile == "foresight" and re.search(r"\d{4}-\d{3}", gap):
        parts = re.split(r",\s+(?:Rua|Avenida)\s+", second, 1)
        if len(parts) == 2 and re.search(r"\d{4}-\d{3}", parts[1]) and affiliations.ORG.search(parts[0]):
            return parts[0]


def _printed_key(a, meta, notes):
    """Read all print expansions in a single star-keyed institution block."""
    if a.profile != "foresight":
        return
    for value, rows in notes:
        if not rows or not rows[0].text.startswith("* ") or value not in meta["affiliations"]:
            continue
        heads = [(i, re.match(r"^(\*{1,5})\s+([^—–]{2,34})\s+[—–]\s+", r.text)) for i, r in enumerate(rows)]
        heads = [(i, m) for i, m in heads if m]
        if len(heads) < 2 or [len(m[1]) for _, m in heads] != list(range(1, len(heads) + 1)):
            continue
        pos = meta["affiliations"].index(value)
        for j, (start, m) in enumerate(heads[1:], 1):
            end = heads[j + 1][0] if j + 1 < len(heads) else len(rows)
            part = rows[start:end]
            raw = join(r.text for r in part)
            name, sep, _ = raw[len(m[1]):].strip().partition(". Адрес:")
            if not sep or not affiliations.ORG.search(name) or name in meta["affiliations"]:
                continue
            # The abbreviation and its exact marker must also be present in
            # a signed post. This is an expansion, not another appointment.
            if not any(
                m[2] + m[1] in join(r.text for r in rs) for _, rs in notes if rs != rows
            ):
                continue
            owners = [u for u in meta["authors"] if m[2] in (u.get("affiliation") or "")]
            if not owners:
                continue
            pos += 1
            meta["affiliations"].insert(pos, name)
            proof = _record(
                a, "affiliations", "ru_institution_key", part,
                abbreviation=m[2], value=name, quote=raw, names=[u["name"] for u in owners],
            )
            for u in owners:
                u["evidence"].setdefault("institution_key", []).append(proof)
            a.changes.setdefault("authors", "ru_institution_key")


def _extra_posts(a, meta, notes):
    if a.profile not in ("corporate", "hse", "foresight"):
        return
    for value, rows in notes:
        if value not in meta["affiliations"]:
            continue
        raw = join(r.text for r in rows)
        new = _other_post(a, value, raw)
        if not new or any(key(new) in key(s) for s in meta["affiliations"]):
            continue
        owners = affiliations._match_authors(a, meta["authors"], rows)
        if len(owners) != 1:
            continue
        u = owners[0]
        links = u["evidence"].get("affiliations", [])
        if not links and u.get("affiliation") == value:
            links = [dict(a.location(rows), value=value, rule="ru_printed_primary_post")]
        matches = [i for i, post in enumerate(links) if post["value"] == value]
        if len(matches) != 1:
            continue
        item = dict(a.location(rows), value=new, rule="ru_post_after_address")
        original = links[matches[0]]
        if original.get("marker"):
            item["marker"] = original["marker"]
        elif marker := re.match(r"^(\d+|[a-gасе])\s", rows[0].text):
            if marker[1] in u.get("markers", []):
                original["marker"] = item["marker"] = marker[1]
        links.insert(matches[0] + 1, item)
        u["evidence"]["affiliations"] = links
        meta["affiliations"].insert(meta["affiliations"].index(value) + 1, new)
        a.changes.setdefault("authors", "ru_post_after_address")
        _record(a, "affiliations", "ru_post_after_address", rows,
                value=new, name=u["name"], primary=value, quote=raw)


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
    if (
        multiple or a.profile in ("corporate", "hse", "foresight", "sociology")
        or any(
            _SUFFIX.search(s) or _STUDY.match(s) or _ROLE_TAIL.match(s) or _ADDRESS_LABEL.search(s)
            or _UNIT_START.match(s.partition(", ")[2])
            for s in values
        )
    ):
        notes = _units(a, meta, affiliations.extract(a))
        if multiple:
            _posts(a, meta, notes)
        notes = _separate_details(a, meta, notes)
        _extra_posts(a, meta, notes)
        _printed_key(a, meta, notes)
