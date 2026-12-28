"""Recover French appointments across split OCR bylines and printed footnotes.

Both halves of a marker pair matter. A postal address, the number of names,
or the position of a name in an author list is never enough on its own.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher

from .affiliations import CONTACT, Note, _link, _org, fold
from .links import _simple, connect

_GLYPHS = str.maketrans("∗⁎✱⋆", "****")
_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_CODE = r"(?:[1-9]\d?|[a-h]|\*{1,8}|[†‡•+¥]{1,4})"
_SUFFIX = re.compile(r"^\s*[\[(]?\s*(" + _CODE + r"(?:\s*[,;]\s*" + _CODE + r")*)[*#]?\s*[\])]?(?!\w)")
_LABEL = re.compile(
    r"(?:^|(?<=;)|(?<=\s)(?=[\[(]))\s*(?:[\[(](" + _CODE + r")[\])]|"
    r"([1-9]\d?|\*{1,8}|[•†‡+¥]+))\s*[.:–-]?\s*(?=[A-ZÀ-Þ#])"
)
_STOP = re.compile(
    r"(?i)(?:\b(?:résumé|abstract|summary|introduction|mots[- ]clés|keywords|"
    r"reçu le|received|correspondance|auteur correspondant|bibliographie|références)\b)"
)
_POST = re.compile(
    r"(?i)(?:\b(?:[FB]-?)?\s*\d{5}\b|\b(?:b\.?\s*[pv]\.?s?\.?|via|rue|av\.?|bd|avenue|route|"
    r"boulevard|cedex|chemin|place|allée)\s+\w+)"
)
_SPLIT = re.compile(
    r"(?i)(?:\b(?:via|b\.?\s*[pv]\.?s?\.?)\s+\w+|(?<!\w)(?:F[- ]?)?\d{2} \d{3}\b|"
    r"\s+(?:[A-Z]\s*\d[A-Z]|[A-Z]\d[A-Z])\s*\d[A-Z]\d\b)"
)
_FORBIDDEN = re.compile(
    r"(?i)\b(?:photo|figure|tableau|annexe|note|projet|auteurs?|courriel|article|"
    r"ce(?:tte)?|nous|notre|cette|voir|correspond\w+|remercie\w*|contribution|adresse|"
    r"décédé\w*|communication|étude réalisée|financ\w+|est un|a été|déjà|en collaboration|"
    r"présenté|rédaction|bibliographie|résumé|extrait|www|supplément|édition)\b"
)
_ABBR = re.compile(r"^(?:(?:[A-ZÀ-Ý]\.){2,}|[A-ZÀ-Ý][A-ZÀ-Ý0-9/-]{2,}(?=\W|$))")
_CONTACT_ONLY = re.compile(
    r"(?i)^(?:correspondance|auteur correspondant|corresponding author|"
    r"auteur auquel doit être adressée la correspondance|l['’]ordre alphabétique correspond|contribution égale|décédé[es]?\b)"
)


def _normalize(raw):
    raw = unicodedata.normalize("NFC", raw.translate(_GLYPHS)).replace("$", "").replace("\\*", "*")
    raw = re.sub(r"</sup>\s*<sup>", "", raw, flags=re.IGNORECASE)
    raw = re.sub(
        r"<sup>([^<>]{1,23})</sup>|\^\s*\{([^{}]{1,23})\}",
        _sup,
        raw,
        flags=re.IGNORECASE,
    )
    raw = re.sub(
        "[" + _DIGITS + "]+",
        lambda m: "[" + unicodedata.normalize("NFKC", m[0]) + "]",
        raw,
    )
    raw = re.sub(r"(?<=\*)\s+(?=\*)", "", raw)
    return " ".join(raw.replace("HAL Authorization", "").split()).strip(" #")


def _sup(match):
    return "[" + (match[1] or match[2]).strip(" ()") + "]"


def _source(a, p, ocr):
    lines = a.ocr_lines(p) if ocr else a.rows(p)
    for line in lines:
        raw = line.text
        if ocr and line.block < 0:
            block = a.ocr(p)["unified"][-line.block - 1]
            if block.get("type") in {
                "Table",
                "Figure",
                "References",
                "Reference",
                "Page-number",
            }:
                continue
            raw = block.get("main_text") or raw
        for text in raw.splitlines():
            if text := _normalize(text):
                yield line, text


def _families(authors):
    # French agricultural journals also use "Dupont J.-P.¹" and
    # "DUPONT¹ Jean-Pierre". Only accept a unique family name.
    names = [_simple(u["name"].split()[-1]).strip(".*") for u in authors]
    for i, family in enumerate(names):
        if len(family) < 3 or names.count(family) != 1:
            continue
        key = re.escape(family).replace("’", "[’']").replace(r"\-", r"[- ]")
        yield i, re.compile(r"(?<![a-z])" + key + r"(?![a-z])")


def _signatures(a, p, authors, layers):
    patterns = dict(_families(authors))
    seen, found = {}, defaultdict(dict)
    for rows in layers:
        for line, text in rows:
            if line.y > a.pages[p - 1]["h"] * 0.65:
                continue
            simple = _simple(text)
            if len(simple) != len(text) or len(text) > 980:
                continue
            for i, pattern in patterns.items():
                hit = pattern.search(simple)
                if not hit or _STOP.search(text[: hit.start()]):
                    continue
                tail = text[hit.end() :]
                # Given names printed after the family name must really be
                # part of this author, not an intervening coauthor.
                given = authors[i]["name"].split()[:-1]
                if given and (
                    reverse := re.match(
                        r"\s+([A-ZÀ-Ý][a-zà-ÿ]*\.?(?:[-. ]+[A-ZÀ-Ý][a-zà-ÿ]*\.?){0,3})",
                        tail,
                    )
                ):
                    words = re.findall(r"[a-z]+", _simple(reverse[1]))
                    initials = re.findall(r"[a-z]+", _simple(" ".join(given)))
                    initials = [z for z in initials if z not in {"van", "de", "le", "la", "du"}]
                    actual = "".join(w[0] for w in words)
                    if len(words) == 1 and reverse[1].isupper():
                        actual = words[0]
                    expected = "".join(w[0] for w in initials)
                    if (
                        actual == expected
                        or sorted(actual) == sorted(expected)
                        or (len(words) > 1 and len(initials) == 1 and words[0] == initials[0])
                    ):
                        tail = tail[reverse.end() :]
                if len(text) > 235 and not re.search(r"[\[\]()*]", text) and len(patterns) < 5:
                    continue
                seen.setdefault(i, line)
                tail = re.sub(r"^(?:,\s*(?:MD|PhD|MPH)\s*)+", "", tail)
                if re.match(r"^\s*[12]\s*\d{3}", tail):
                    continue
                m = _SUFFIX.match(tail)
                if not m or re.match(r"\s*[a-h]", tail):
                    continue
                codes = tuple(re.split(r"\s*[,;]\s*", m[1]))
                # A unit numbered on the same line after a name can be
                # mistaken for the author's superscript.
                after = tail[m.end() :].strip()
                if after and _org(after[:32]) and not after.startswith((",", ";", "et ", "and ")):
                    continue
                found[i].setdefault(codes, line)
    paired = {i: next(iter(options.items())) for i, options in found.items() if len(options) == 1}
    return seen, paired


def _unit(text, postal=False):
    if _FORBIDDEN.search(text[:72]) or re.match(
        r"(?i)^(?:Dr\b|M\.|Mme|professeur|direct|doctor|chargée?)", text
    ):
        return ""
    raw = _STOP.split(text)[0].split(";")[0].strip(" -")
    if not raw or len(raw) > 340 and not _POST.search(raw[:160]):
        return ""
    # Within a numbered list, an acronym or industrial name can be the
    # entire institution, including for a company with no university words.
    raw = re.sub(r"(?i)^#\s*\d+,\s*[^,]*Building,\s*", "", raw)
    raw = re.sub(r"(?i)\s+[,.]?\d{1,4} bis[ ,]+(?:avenue|rue|av\.).*", "", raw)
    value = CONTACT.split(_SPLIT.split(raw)[0])[0].strip(" ,.:-")
    value = re.split(
        r"(?i), (?:cité |[A-Z]\d+, échangeur |parc d['’]activités|\d{1,3} X\b|North York,)",
        value,
    )[0]
    value = re.split(r"\s+Château \w+ de \w+$", value)[0].rstrip(" ,;")
    value = re.sub(r"\s*[,;]\s*\d{1,4}$", "", value)
    if not 3 <= len(fold(value)) <= 188 or value.count("(") != value.count(")"):
        return ""
    if re.search(r"(?i)\b(?:de|des|et|du|en|d['’]|la)$", value) or re.match(r"^\W*\d", value):
        return ""
    address = _POST.search(raw)
    if (
        _org(value)
        or _ABBR.match(value)
        or re.search(
            r"(?i)^(?:comité d['’]|groupement d['’]|réserve naturelle |bureau \w+,|chaire d['’]|"
            r"syndicat des |coopérative |Physics Department|Master \w+ [A-Z]{2,}|société biopharmaceutique|\w+, .{3,40}Development Centre)",
            value,
        )
    ):
        return value
    if (
        address
        and re.match(r"^(?!(?:La |Les |Le |Chez |Rue ))[A-ZÀ-Ý][\w '’-]{3,50}(?:,|$)", value)
        and len(value.split()) < 13
    ):
        return value
    if not postal and re.fullmatch(r"[A-ZÀ-Ý][a-zà-ÿ]{4,22}", value):
        return value
    return ""


def _labelled(layers, allowed):
    for rows in layers:
        for line, text in rows:
            matches = list(_LABEL.finditer(text))
            for j, match in enumerate(matches):
                code = match[1] or match[2]
                if code not in allowed:
                    continue
                end = matches[j + 1].start() if j + 1 < len(matches) else len(text)
                raw = text[match.end() : end].strip()
                raw = re.sub(
                    r"^(?:PhD,\s+)?Intervenant au (Master [\w-]+ [A-Z]{2,}),.*",
                    r"\1",
                    raw,
                )
                raw = re.sub(
                    r"^Directeur scientifique de la (société .{5,64}?, [A-Z][^.,]+, France)\..*",
                    r"\1",
                    raw,
                )
                if value := _unit(raw):
                    yield Note(value, [line], code, set(), "note")


def _proof(a, note, people, rule, rows):
    rows = list(dict.fromkeys(rows))
    a.evidence.setdefault("fr_author_links", []).append(
        dict(
            a.location(rows),
            rule=rule,
            authors=sorted(people),
            marker=note.code,
            unit=note.value,
            quote=" ".join(l.text for l in rows)[:520],
        )
    )


def _numbered(a, authors, notes, layers, seen, paired):
    # Do not infer a marker from the order of the institutions. A recovered
    # list must include at least one previously identified campus.
    marks = {i: {str(c).translate(_GLYPHS) for c in u.get("markers") or []} for i, u in enumerate(authors)}
    for i, (codes, _) in paired.items():
        if not marks[i] or set(codes).intersection(marks[i]):
            marks[i].update(codes)
    allowed = set().union(*marks.values())
    if len(allowed) < 2 or len(seen) < 2:
        return
    candidates = list(_labelled(layers, allowed))
    existing = {q.code for q in notes if q.code}
    if not existing.intersection(allowed):
        return
    for q in candidates:
        if q.code in existing:
            # A numbered line can restore a missing acronym, provided the
            # rest of the institution is identical on the very same page.
            for n in notes:
                if n.code != q.code or n.rows[0].page != q.rows[0].page:
                    continue
                prefix = re.match(r"^([A-Z][A-Z0-9]{2,9}(?: de [A-Z][\w-]+)?), (.+)", q.value)
                if prefix and fold(prefix[2]) == fold(n.value):
                    n.value, n.rows = q.value, q.rows
            continue
        if q.rows[0].block < 0:
            # Prefer native glyphs to OCR for a near-identical long unit.
            q = next(
                (
                    n
                    for n in candidates
                    if n.code == q.code
                    and n.rows[0].block >= 0
                    and len(n.value) > 30
                    and SequenceMatcher(None, q.value, n.value).ratio() > 0.973
                ),
                q,
            )
        matches = {i for i in marks if q.code in marks[i]}
        if not matches or not any(i in seen for i in matches):
            continue
        # Re-use an unlabelled version of the same printed note if the
        # shared extractor already located it without its marker.
        copied = next((n for n in notes if not n.code and fold(n.value) in fold(q.value)), None)
        if copied:
            copied.code = q.code
            q = copied
        else:
            notes.append(q)
        existing.add(q.code)
        _proof(a, q, matches, "fr_numbered_unit", q.rows)
    for i, (codes, line) in paired.items():
        if not all(c in existing for c in codes):
            continue
        previous = authors[i].get("markers") or []
        if previous and not set(codes).intersection(str(c).translate(_GLYPHS) for c in previous):
            continue
        if list(codes) == previous:
            continue
        authors[i]["markers"] = list(dict.fromkeys([*codes, *previous]))
        note = next(q for q in notes if q.code == codes[0])
        _proof(a, note, {i}, "fr_printed_superscript", [line, *note.rows])


def _contact_notes(layers):
    for rows in layers:
        for line, text in rows:
            m = re.match(r"^\s*[\[(]?(" + _CODE + r")[\])]?\s*(.+)", text)
            if m and _CONTACT_ONLY.match(m[2]):
                yield m[1], line


def _plain_before_star(a, notes, authors, rows, seen, paired):
    """Printed unmarked group followed by separately starred addresses."""
    if len(seen) != len(authors):
        return
    marked = {i for i, u in enumerate(authors) if u.get("markers")}
    plain = set(seen) - marked
    codes = {c for i in marked for c in authors[i]["markers"]}
    if not plain or not codes or not all(re.fullmatch(r"\*+", c) for c in codes):
        return
    if (
        plain.intersection(paired)
        or not codes <= {n.code for n in notes}
        or len([n for n in notes if not n.code]) > 1
    ):
        return
    # Follow the actual line breaks. A preceding author's superscript at the
    # end of a byline is not the marker of the first unnumbered institution.
    for j, (line, text) in enumerate(rows):
        if not max(r.y for r in seen.values()) - 7 <= line.y <= max(r.bottom for r in seen.values()) + 50:
            continue
        block = " ".join(t for _, t in rows[j : j + 4])
        split = re.search(r"\s+[\[(]?(\*+)[\])]?\s+(?=[A-ZÀ-Ý])", block)
        if not split or split[1] not in codes:
            continue
        before = block[: split.start()]
        after = block[split.end() :]
        if not _POST.search(before) or _LABEL.match(before) or re.search(r"[()*@]", before):
            continue
        if not any(q.code == split[1] and fold(q.value)[:10] in fold(after) for q in notes):
            continue
        value = _unit(before, postal=True)
        if not value or not re.match(r"^[A-ZÀ-Ý]", value):
            continue
        target = next(
            (q for q in notes if fold(q.value) in fold(value) or fold(value) in fold(q.value)),
            None,
        )
        if not target:
            target = Note(value, [line], "", set(), "byline")
            notes.append(target)
        target.people = plain
        target.reason = "signed_unit"
        target.code = ""
        _proof(a, target, plain, "fr_unmarked_group", [*dict.fromkeys(seen.values()), line])
        return


def _shared(a, notes, authors, layers, seen, paired, p):
    if len(seen) != len(authors) or not all(q.rows[0].page == p for q in notes):
        return
    rows = list(dict.fromkeys(seen.values()))
    if max(r.y for r in rows) - min(r.y for r in rows) > 110:
        return
    contacts = dict(_contact_notes(layers))
    marked = {c for u in authors for c in u.get("markers") or []}
    # A current address in a separate footnote must not replace the
    # affiliation on the common byline. Preserve that address as a note.
    current = [q for q in notes if re.search(r"(?i)adresse actuelle", q.rows[0].text)]
    auxiliary = [
        n
        for n in notes
        if n.code == "**"
        and "**" not in marked
        and any(not t.code and "(**)" in t.value for t in notes)
        and "*" in contacts
    ]
    for n in auxiliary:
        n.value = n.value.split(" [")[0]
    main = [q for q in notes if q not in current and q not in auxiliary]
    if not main:
        return
    if (
        current
        and len(main) == 1
        and main[0].code in {q.code for q in current}
        and main[0].reason == "byline"
        and any(fold(t).startswith(fold(main[0].value)[:14]) and not _LABEL.match(t) for _, t in layers[0])
    ):
        main[0].code = ""
    people = {i for i in seen if not set(authors[i].get("markers") or []) - contacts.keys()}
    if not people:
        return
    q = main[0]
    first = q.rows[0]
    if (
        q.code == "*"
        and len(authors) == 2
        and re.search(r"(?i)respectivement,\s+professeur et maître", first.text)
        and len(rows) == 1
        and len(main) == 1
    ):
        q.reason, q.people = "signed_unit", set(seen)
        _proof(a, q, q.people, "fr_joint_titles", [*rows, first])
        return
    if q.code == "1" and not marked and re.match(r"^1\.\s*N\.\s*R\.\s*A\.", first.text):
        other = next(
            (
                (l, t.strip("*"))
                for l, t in layers[0]
                if re.match(r"^\**I\.N\.R\.A\.", t) and fold(q.value)[:18] in fold(t)
            ),
            None,
        )
        if other:
            q.code = ""
            q.value = _unit(other[1]) or q.value
            q.rows = [other[0]]
            first = other[0]
    if (
        q.code in {"I", "h"}
        and len(main) == 1
        and not marked
        and not paired
        and any(fold(t).startswith(fold(q.value)[:16]) and not _LABEL.match(t) for _, t in layers[0])
    ):
        q.code = ""
    if any(n.code or n.reason not in {"byline", "note"} for n in main):
        return
    if any(i in paired and set(paired[i][0]) - contacts.keys() for i in people):
        return
    if not marked.issubset(contacts.keys() | {n.code for n in current}) and not people.intersection(
        i for i in seen if authors[i].get("markers")
    ):
        return
    group = len(rows) == 1
    together = all(n.rows[0] == first for n in main)
    block = " ".join(l.text for l in q.rows)
    postal = _POST.search(block)
    byline_below = first.y - max(r.bottom for r in rows)
    if len(main) > 1 and group and not marked and postal and first == rows[0]:
        # One native line can duplicate part of an OCR address with a
        # misspelt place name. Require the institution and postal code.
        numbers = set(re.findall(r"\b\d{5}\b", block))
        for n in main[1:]:
            raw = " ".join(l.text for l in n.rows)
            if (
                len(numbers) == 1
                and n.rows[0].block >= 0
                and first.block < 0
                and fold(n.value)[:19] in fold(block)
                and numbers.intersection(re.findall(r"\b\d{5}\b", raw))
            ):
                notes.remove(n)
        main = [n for n in main if n in notes]
        together = all(n.rows[0] == first for n in main)
    if len(main) > 1:
        if marked or not all(n.reason == "byline" for n in main) or not together or not postal:
            return
        # Multiple pieces of a single wrapped address can only be combined
        # if one OCR block contains one postal destination and no labels.
        if len(re.findall(r"(?<!\d)\d{5}(?!\d)", block)) != 1 or ";" in block or not group:
            return
        if not (re.search(r"(?i)collaboration technique", rows[0].text) or "UMR" in block):
            return
    if q.reason == "note":
        lead = re.search(r"(?i)\bpar\b.{0,8}\b\w", rows[0].text)
        if not (group and lead and postal and first.y > a.pages[p - 1]["h"] * 0.78 and not marked):
            return
    elif (
        not (group or (marked and contacts) or (current and marked == {n.code for n in current}))
        or not -80 <= byline_below <= 85
        or not postal
        and not (first in rows and re.search(r"\(\s*(?:Institut|Université|Laboratoire)", block))
    ):
        return
    if not marked and first not in rows and len(main) == 1 and not postal:
        return
    q.people = people
    q.reason = "signed_unit"
    _proof(a, q, people, "fr_shared_byline", [*rows, *q.rows, *contacts.values()])


_INSTITUTION = re.compile(
    r"(?i)^(?:universit[éeà]|laboratoire|pôle .{2,32}|office national|société |"
    r"région \w+|[ée]ducation nationale|service de la |servizio |ufficio |école |"
    r"institut |muséum national|[A-Z][\w '-]+ univ[., ]|direction technique,|"
    r"centre de recherche|département de|fondation |centre [A-ZÀ-Ý]|centre émergence |"
    r"centre emergence |.*?business school)"
)
_ROLE = re.compile(
    r"(?i)^(?:chargé|agrégé|docteur|professeure?|ingénieur|enseignant|doctorant|"
    r"maître|attaché|directeur|directrice|élu|chercheur|technicien)"
)
_CARD_CODE = re.compile(r"^(?:[A-ZÀ-Ý]{3,}(?:[-/][A-ZÀ-Ý]{2,})?)(?: de | en |, | / | [A-ZÀ-Ý])")


def _card_unit(text):
    """Narrow, stand-alone lines following the printed name on a card."""
    text = text.strip(" ,•*")
    if (
        _STOP.search(text)
        or (_FORBIDDEN.search(text) and not text.lower().startswith("élu "))
        or len(text) > 184
    ):
        return ""
    role = re.match(
        r"(?i)^(?:enseignant[- ]chercheur, |direct(?:rice|eur) |"
        r"ingénieur d['’]études, |désormais à l['’]|élu |professeure? senior, )(.+)",
        text,
    )
    if role:
        text = role[1]
    value = CONTACT.split(text)[0].strip(" .,-")
    value = re.split(
        r"(?i), (?:chargé|référent|responsable|docteur|titulaire|ancien|e-mail)\b",
        value,
    )[0]
    if re.search(r"(?i)\b(?:19\d{2}|20\d{2}|vol\.)\b", value):
        return ""
    if not 4 <= len(fold(value)) <= 135 or value.count("(") != value.count(")"):
        return ""
    if re.search(r"(?i)(?:\b(?:du|de|les|et|da|dans|la|ou)|\.)$", value):
        return ""
    if re.search(
        r"(?i)\b(?:est|sont|dans|était|il|elle|auteur|docteur|professeur|diplômé|journal)\b",
        value,
    ):
        return ""
    if _INSTITUTION.match(value) or _CARD_CODE.match(value) or (role and _ABBR.fullmatch(value)):
        return value
    if re.search(r"(?i)\bresponsable du programme\b", text):
        m = re.search(r", ([A-Z]{3,}-[A-ZÀ-Ý][\w-]+)(?:\s|$)", text)
        if m:
            return m[1]
    return ""


def _assign(a, notes, value, i, rows, rule="fr_signature_card"):
    key = fold(value)
    target = next((q for q in notes if fold(q.value) == key), None)
    if not target:
        for n in notes:
            base = fold(n.value)
            if (
                len(base) >= 12
                and key.startswith(base)
                and not n.code
                and len(rows) > 1
                and key in fold(" ".join(r.text for r in rows))
                and n.rows[0].page == rows[0].page
                and any(fold(z.value) == key[len(base) :] for z in notes)
            ):
                target = n
                target.value = value
                target.rows = rows
                break
            if key.startswith(base) and len(base) >= 12 and n.code:
                continue
            if (
                base.startswith(key + "responsable")
                or key.endswith(base)
                and len(base) >= 16
                and n.rows[0].page == rows[0].page
                or base.endswith(key)
                and len(key) >= 21
                and n.reason == "signature"
                and n.rows[0].page == rows[0].page
            ):
                target = n
                target.value = value
                break
    if not target:
        for previous in notes:
            if (
                len(key) >= 24
                and fold(previous.value).startswith(key)
                and previous.rows[0].page == rows[0].page
                and previous.rows[0].block < 0
                and fold(previous.rows[0].text).count(key) > 1
            ):
                # Keep the first, longer contact card on its own native
                # lines so that the shorter second one isn't deduplicated.
                end = next((j for j, r in enumerate(a.rows(rows[0].page)) if r == rows[0]), 0)
                before = a.rows(rows[0].page)[:end]
                if before and _simple(before[-1].text.strip()) == "et":
                    before = before[:-1]
                if before and fold(previous.value) in fold(" ".join(r.text for r in before[-12:])):
                    previous.rows = before[-12:]
        target = Note(value, rows, "", set(), "signed_unit")
        notes.append(target)
    if target.reason != "signed_unit":
        target.people = set()
    target.reason = "signed_unit"
    target.people.add(i)
    _proof(a, target, {i}, rule, rows)


def _cards(a, authors, notes, missing, pages):
    patterns = dict(_families(authors))
    # Find the entire heading, not an author mentioned in the preceding
    # prose. This also recognises inverted signatures and printed initials.
    for p in pages:
        lines = a.rows(p)
        for j, line in enumerate(lines):
            text = line.text.strip(" ,•■*")
            if not 4 < len(text) <= 70 or re.search(r"[@,:;()]", text):
                continue
            simple = _simple(text)
            matches = [i for i, pat in patterns.items() if pat.search(simple)]
            if len(matches) != 1 or matches[0] not in missing:
                continue
            i = matches[0]
            name = _simple(authors[i]["name"])
            words = re.findall("[a-z]+", name)
            family = patterns[i].search(simple)
            # Initial and family name must both identify a single author.
            if not words or not re.search(r"\b" + words[0][0], simple):
                continue
            if not family:
                continue
            rest = (simple[: family.start()] + " " + simple[family.end() :]).strip(" .†*")
            rest = re.sub(r"\d+$", "", rest)
            given = re.findall(r"[a-z]+", rest)
            if not given or (
                [z[:1] for z in given] != [z[:1] for z in words[:-1]]
                and not (
                    len(words) == 2 and len(given) == 2 and given[0] == words[0] and family.start() == 0
                )
            ):
                continue
            evidence = [line]
            prev = line
            for k, nxt in enumerate(lines[j + 1 : j + 9]):
                if not -3 <= nxt.y - prev.y <= 27:
                    break
                if line.end < nxt.x - 12 or nxt.end < line.x - 12:
                    break
                prev = nxt
                raw = nxt.text.strip()
                other = {v for v, pattern in patterns.items() if pattern.search(_simple(raw))}
                if other - {i} or "@" in raw and raw.index("@") < 10:
                    break
                evidence.append(nxt)
                if other == {i}:
                    if not k and re.search(r"\best\b", raw):
                        continue
                    break
                if k and len(evidence) > 2 and re.search(r"\best\b", evidence[1].text):
                    if not any("@" in l.text for l in lines[j + 1 : j + 10]):
                        break
                    if not re.match(r"^[A-ZÀ-Ý]", raw):
                        continue
                if raw.endswith(",") or re.search(r"(?i)^(?:muséum national|service de la|ufficio )", raw):
                    for extra in lines[j + k + 2 : j + k + 5]:
                        if (
                            not -2 <= extra.y - evidence[-1].y <= 20
                            or abs(extra.x - nxt.x) > 70
                            or _STOP.search(extra.text)
                            or CONTACT.search(extra.text)
                            or any(pat.search(_simple(extra.text)) for pat in patterns.values())
                        ):
                            break
                        if not (
                            raw.endswith(",")
                            or _simple(extra.text)[:1].islower()
                            and re.match(r"^(?:[a-zà-ÿ]|[A-ZÀ-Ý -]{5,}\s*\()", extra.text)
                        ):
                            break
                        raw += " " + extra.text
                        evidence.append(extra)
                value = _card_unit(raw)
                if not value:
                    if k or not _ROLE.match(raw):
                        break
                    continue
                _assign(a, notes, value, i, evidence)
                missing.discard(i)
                break


def _signed_roles(a, authors, notes, missing, pages):
    # A second source can be a named list of investigators. Require the
    # complete name, a separator and a direct institutional appointment.
    for p in pages:
        lines = a.rows(p)
        for j, line in enumerate(lines):
            if len(line.text) > 280:
                continue
            for i in tuple(missing):
                name = authors[i]["name"]
                if len(name) < 7 or _simple(name) not in _simple(line.text):
                    continue
                nearby = lines[j : j + 4]
                text = " ".join(l.text for l in nearby)
                at = _simple(text).find(_simple(name))
                tail = text[at + len(name) :]
                value = ""
                m = re.match(r"\s*\(([A-Z]{2,}(?:-[A-Z]{2,})? / [A-Z]{3,})\)", tail)
                if m:
                    value = m[1]
                m = re.match(
                    r",\s*((?:[ée]lu |professeure? ordinaire, |professeur des universités, ).{4,86})$",
                    line.text[at + len(name) :],
                    re.IGNORECASE,
                )
                if m:
                    value = _card_unit(
                        re.sub(
                            r"(?i)^professeure? (?:ordinaire|des universités), ",
                            "",
                            m[1],
                        )
                    )
                m = re.match(
                    r"\s+-\s+((?:Département|Université|Laboratoire) [^.]{12,176})\.",
                    tail,
                )
                if m and (" & " in m[1] or re.search(r"(?i)\bCHU\b", m[1])):
                    value = m[1]
                m = re.match(
                    r".{0,180}prépare une thèse .{1,110}à l['’]((?:É|E)cole Doctorale .{4,126}Université [^.]+)\.",
                    tail,
                )
                if m and re.match(r"\d+\.\s+", line.text):
                    value = m[1]
                if value:
                    _assign(a, notes, value, i, nearby, "fr_named_appointment")
                    missing.discard(i)


def _signed_contacts(a, authors, notes, missing, pages):
    """A correspondence line or a repeated affiliation with named e-mail."""
    patterns = dict(_families(authors))
    for p in pages:
        rows = a.rows(p)
        for j, line in enumerate(rows):
            text = line.text
            for i in tuple(missing.intersection(patterns)):
                family = patterns[i].search(_simple(text))
                lhs = fold(text.split("@")[0])
                words = authors[i]["name"].split()
                email = "@" in text and lhs in {
                    fold(words[-1]),
                    fold(words[0][0] + words[-1]),
                }
                if not family and not email:
                    continue
                if family and re.match(r"(?i)^auteur correspondant\s*:", text):
                    value = _card_unit(text[family.end() :].lstrip(", "))
                    if value:
                        _assign(a, notes, value, i, [line], "fr_named_correspondent")
                        missing.discard(i)
                if "@" not in text or (not email and family.start() > text.index("@")):
                    continue
                if j and 0 < line.y - rows[j - 1].y < 25:
                    prev = rows[j - 1]
                    hit = re.match(r"^([1-9])\.\s+(.+)", prev.text)
                    if hit and _org(hit[2]) and any(fold(n.value) in fold(hit[2]) for n in notes):
                        value = next(n.value for n in notes if fold(n.value) in fold(hit[2]))
                        _assign(a, notes, value, i, [prev, line], "fr_unit_email")
                        missing.discard(i)
                if j < 2 or i not in missing:
                    continue
                # Preserve the person's workplace as distinct from a
                # previous degree or a second position in the biography.
                if (
                    j >= 2
                    and re.match(r"^[*(†‡]+", rows[j - 2].text)
                    and _ROLE.match(rows[j - 2].text.lstrip("*()†‡ "))
                    and any(rows[j - 2].text.startswith(t) for t in authors[i].get("markers") or [])
                ):
                    value = _card_unit(rows[j - 1].text)
                    if value and (_org(value) or re.match(r"^Centre [A-ZÀ-Ý]", value)):
                        _assign(a, notes, value, i, rows[j - 2 : j + 1], "fr_unit_email")
                        missing.discard(i)
                        continue
                block = rows[max(0, j - 8) : j]
                starts = [k for k, l in enumerate(block) if fold(l.text) == fold(authors[i]["name"])]
                if not starts:
                    continue
                block = block[starts[-1] :]
                if any(pat.search(_simple(l.text)) for l in block for k, pat in patterns.items() if k != i):
                    continue
                for n in notes:
                    if any(fold(n.value) == fold(l.text) for l in block[1:]):
                        _assign(a, notes, n.value, i, [*block, line], "fr_unit_email")
                        missing.discard(i)
                        break


def _double_column(a, authors, notes, missing, pages):
    # Institutions sometimes repeat below each signature in side-by-side
    # contact cards. The flattened extraction retained only one occurrence.
    for p in pages:
        rows = a.rows(p)
        for j, line in enumerate(rows):
            for i, pattern in _families(authors):
                if i not in missing or not pattern.search(_simple(line.text)):
                    continue
                if len(line.text.split()) > 6 or not _simple(line.text).startswith(
                    _simple(authors[i]["name"])[0]
                ):
                    continue
                if not re.fullmatch(r"[\w.\-À-ÿ ]+", line.text):
                    continue
                for k in range(j + 1, min(j + 4, len(rows))):
                    nxt = rows[k]
                    if not 2 <= nxt.y - line.y <= 38 or line.x > nxt.end or line.end < nxt.x:
                        break
                    if k > j + 1 and not re.match(
                        r"(?i)^(?:section|ingénieur|chargée?|professeur|docteur)",
                        rows[j + 1].text,
                    ):
                        break
                    for q in notes:
                        if len(q.value) > 7 and fold(nxt.text) == fold(q.value):
                            _assign(
                                a,
                                notes,
                                q.value,
                                i,
                                rows[j : k + 1],
                                "fr_repeated_unit",
                            )
                            missing.discard(i)
                            break


def _unmarked_after(a, notes, authors, layers, seen, paired):
    # An unmarked line *following* the starred note can be lost inside
    # a single OCR block. Require both printed addresses on separate lines.
    if len(notes) != 1 or len(seen) != len(authors) or len(paired) != 1:
        return
    person, (codes, _) = next(iter(paired.items()))
    if codes != ("*",) or any(u.get("markers") for i, u in enumerate(authors) if i != person):
        return
    note = notes[0]
    for (first, text), (other, raw) in zip(layers[1], layers[1][1:]):
        if not re.match(r"^\(\*\)\s*", text) or not 2 <= other.y - first.y <= 20:
            continue
        if not _POST.search(text) or not _POST.search(raw) or _LABEL.match(raw):
            continue
        if fold(note.value)[6:17] not in fold(text):
            continue
        # Use the same line boundary from the native layer to split the
        # joined OCR record, which often preserves the acronym better.
        for src, joined in layers[0]:
            split = fold(raw)[4:26]
            if split not in fold(joined) or fold(note.value)[:17] not in fold(joined):
                continue
            candidate = next(
                (
                    joined[m.start() :]
                    for m in re.finditer(r"\b[A-ZÀ-Ý]\.", joined)
                    if fold(joined[m.start() :])[4:26] == split
                ),
                "",
            )
            value = _unit(candidate, postal=True)
            if not value or not _org(value):
                continue
            note.code, note.people, note.reason = "*", {person}, "signed_unit"
            _proof(a, note, {person}, "fr_starred_address", [seen[person], first, src])
            others = set(seen) - {person}
            q = Note(value, [other, src], "", others, "signed_unit")
            notes.append(q)
            _proof(a, q, others, "fr_unmarked_group", [other, src])
            return


def _consistent_superscript(authors, layers, seen, paired):
    # Restore a corrupted OCR surname only if the native name is intact,
    # both neighbours are known and the OCR line has a single discrepant
    # name. Spelling similarity by itself cannot prove a link.
    if len(authors) < 6 or len(seen) != len(authors) or len(paired) != len(seen) - 1:
        return
    i = next(iter(set(seen) - set(paired)))
    if authors[i].get("markers") or not 0 < i < len(authors) - 1:
        return
    name = _simple(authors[i]["name"])
    family = name.split()[-1]
    if len(family) < 6 or fold(seen[i].text) != fold(name):
        return
    patterns = dict(_families(authors))
    if i - 1 not in patterns or i + 1 not in patterns:
        return
    for row, raw in layers[0]:
        simple = _simple(_normalize(" ".join(row.text.split())))
        left, right = patterns[i - 1].search(simple), patterns[i + 1].search(simple)
        if not left or not right or left.end() >= right.start():
            continue
        middle = simple[left.end() : right.start()]
        # The adjacent entries can include the start of a collaborators'
        # list, but exactly one further numbered author is required.
        hits = re.findall(r"\b" + re.escape(name[0]) + r"[. ]+([a-z]{5,24})\s*\[([1-9]\d?)\]", middle)
        if len(hits) != 1:
            continue
        other, code = hits[0]
        same = any(other[:j] + other[j + 1 :] == family for j in range(len(other)))
        same |= (
            len(family) >= 8
            and len(other) == len(family) + 1
            and family[:4] == other[:4]
            and family[5:] == other[6:]
        )
        if not same or not any(code in markers for markers, _ in paired.values()):
            continue
        paired[i] = ((code,), row)
        return


def _name_index(text, authors, opening=""):
    """Return the sole full signature or unique initials/family match."""
    name = fold(text)
    if len(name) < 4 or not text.strip() or not re.fullmatch(r"[\w .’'–-]+", text):
        return None
    exact = []
    initials = []
    for i, u in enumerate(authors):
        parts = u["name"].split()
        if len(parts) < 2 or len(text.split()) < 2:
            continue
        if name in {fold(u["name"]), fold(" ".join(parts[::-1]))}:
            exact.append(i)
        elif (
            fold(parts[-1]) == fold(text.split()[-1])
            and fold(parts[0])[:1] == fold(text.split()[0])[:1]
            and len(text.split()) == len(parts)
            and (
                len(fold(parts[0])) == 1
                or len(fold(text.split()[0])) == 1
                or (
                    re.fullmatch(r"(?:[A-Z]\.-?){2,3}", text.split()[0])
                    and fold(text.split()[0]) == "".join(w[0] for w in _simple(parts[0]).split("-"))
                )
            )
        ):
            initials.append(i)
        elif (
            opening
            and len(name) >= 11
            and name in opening
            and len(parts) == len(text.split())
            and fold(parts[0]) == fold(text.split()[0])
            and abs(len(name) - len(fold(u["name"]))) == 1
            and re.sub(r"([a-z])\1", r"\1", name) == re.sub(r"([a-z])\1", r"\1", fold(u["name"]))
        ):
            # The body byline AND its signed endnote independently show
            # the same spelling when the cover doubled a consonant.
            initials.append(i)
    matches = exact or initials
    return matches[0] if len(matches) == 1 else None


def _author_directory(a, authors, notes, missing, pages):
    """An end-of-article AUTEURS section may continue on the next page."""
    start = max(min(pages), a.count - 2)
    opening = fold(" ".join(t.text for t in a.rows(min(pages))))
    section = False
    for p in range(start, a.count + 1):
        rows = a.rows(p)
        for j, row in enumerate(rows[:-1]):
            name = row.text.strip()
            if re.fullmatch(r"(?i)(?:[■•]\s*)?(?:les )?(?:auteurs|autrices)", name):
                section = True
                continue
            if not section:
                continue
            i = _name_index(name, authors, opening if p > min(pages) else "")
            if i is None or i not in missing:
                continue
            nearby = rows[j + 1 : j + 5]
            if "@" not in nearby[0].text and (
                not 3 <= nearby[0].y - row.y < 35 or abs(nearby[0].x - row.x) > 25
            ):
                continue
            unit = nearby[0].text
            used = [row, nearby[0]]
            if "@" in unit:
                if len(nearby) < 3 or not _ROLE.match(nearby[1].text):
                    continue
                text = " ".join(l.text for l in nearby[1:3])
                match = re.search(
                    r"(?i),\s*((?:université|laboratoire).{3,90}(?:université|laboratoire)[^.]{2,50})\.",
                    text,
                )
                if not match:
                    continue
                unit = match[1]
                used.extend(nearby[1:3])
            else:
                if (
                    len(nearby) > 1
                    and not CONTACT.search(unit)
                    and not nearby[1].text.isupper()
                    and re.search(r"(?i)\b(?:UMR|Université)\b[^,]*$", unit)
                    and (CONTACT.search(nearby[1].text) or re.match(r"^\d{3,4} ", nearby[1].text))
                ):
                    unit += " " + nearby[1].text
                    used.append(nearby[1])
                unit = re.split(r",\s*\d+ (?:Rte|[Rr]ue|[Aa]v\.?)\b", unit)[0]
                unit = CONTACT.split(unit)[0].strip(" ,.-")
            if not (_org(unit) or _ABBR.match(unit) or re.match(r"^(?:Istituto|EA |UMR )", unit)):
                continue
            if (
                len(fold(unit)) < 5
                or len(unit) > 190
                or unit.count("(") != unit.count(")")
                or _STOP.search(unit)
            ):
                continue
            _assign(a, notes, unit, i, used, "fr_author_directory")
            missing.remove(i)


def _publisher_notes(a, notes):
    """An OpenEdition publishing body is distinct from the author list."""
    kept = []
    for q in notes:
        line = q.rows[0]
        rows = a.rows(line.page)
        idx = next((k for k, t in enumerate(rows) if t == line), 0)
        publisher = idx and 0 < line.y - rows[idx - 1].y < 22 and fold(rows[idx - 1].text) == "editeur"
        portal = idx and re.search(
            r"(?i)portail de revues", " ".join(t.text for t in rows[max(0, idx - 3) : idx + 1])
        )
        if (publisher or portal) and q.reason == "byline" and not q.code:
            continue
        kept.append(q)
    if kept:
        notes[:] = kept


def _signed_biographies(a, authors, notes, missing, pages):
    """Named profiles with persistent IDs, and named present positions."""
    for p in pages:
        rows = a.rows(p)
        for j, row in enumerate(rows):
            i = _name_index(row.text, authors)
            if i in missing:
                # Academic bios may finish with the institutional acronyms
                # and IDREF identifier on the following line.
                block = rows[j : j + 6]
                profile = " ".join(t.text for t in block)
                if "IDREF" not in profile:
                    continue
                m = re.search(
                    r",\s*((?:[A-Z][A-Za-z]{2,10}, ){2,}[A-Z]{2,9}), [A-ZÀ-Ý][^.,]{1,38}, France[ .]+IDREF",
                    profile,
                )
                if m:
                    _assign(a, notes, m[1], i, block, "fr_author_profile")
                    missing.remove(i)
            for i in tuple(missing):
                name = authors[i]["name"]
                if len(name) < 7 or not _simple(row.text).startswith(_simple(name) + " est "):
                    continue
                block = rows[j : j + 5]
                text = re.sub(
                    r"(?<=\w)-\s+(?!(?:en|de|sur|du)-)(?=[a-zà-ÿ])", "", " ".join(t.text for t in block)
                )
                text = re.sub(r"-\s+(?=(?:en|de|sur|du)-)", "-", text)
                match = re.search(
                    r"(?i)(?:maître de conférences[^.]{0,82}à l['’]|chercheur associé au )((?:Institut [^.,]{5,112}|[A-Z]{4,11}))[,\.]",
                    text,
                )
                if match:
                    _assign(a, notes, match[1], i, block, "fr_present_position")
                    missing.remove(i)


def _laboratory_rows(note, sample):
    """Restore the team and parent institute above a shared postal address."""
    if len(sample) < 3 or not re.match(r"^(?:UMR|[ÉE]quipe)\s", sample[0].text):
        return [sample[0]]
    stop = next((i for i, line in enumerate(sample) if _POST.search(line.text)), 0)
    if stop < 2 or fold(note.value) not in fold(" ".join(r.text for r in sample[:stop])):
        return [sample[0]]
    lines = sample[:stop]
    if re.match(r"(?i)^(?:campus|domaine)\s", lines[-1].text):
        lines = lines[:-1]
    if not all(
        re.match(r"^(?:Unité |[A-ZÀ-Ý]{2,}(?=[ –,-]|$))", line.text) and len(line.text) <= 100
        for line in lines[1:]
    ):
        return [sample[0]]
    note.value = ", ".join(line.text.rstrip(",") for line in lines)
    note.rows = lines
    return lines


def _joint_signature(a, authors, notes, pages):
    """Require an intact group label or a contiguous stack of signature rows."""
    if any(u.get("markers") for u in authors):
        return
    signatures = dict(_families(authors))
    opening = fold(" ".join(t.text for t in a.rows(min(pages))))
    for q in notes:
        for source in notes:
            text = " ".join(l.text for l in source.rows)
            if (
                re.search(r"(?i)avec les contributions de ", text)
                and text.strip(" .").endswith(", " + q.value)
                and _ABBR.fullmatch(q.value)
            ):
                tail = re.split(r"(?i)avec les contributions de ", text)[-1]
                people = {i for i, pat in signatures.items() if pat.search(_simple(tail))}
                if len(people) == len(authors) - 1 and len(people) >= 2 and tail.count(",") == len(people):
                    q.code, q.reason, q.people = "", "signed_unit", people
                    _proof(a, q, people, "fr_named_contributors", source.rows)
            if (
                len(authors) == len(signatures) == 2
                and re.search(
                    r"(?i), professeur, et .{3,40}, maître de conférences, à l['’]université",
                    text,
                )
                and all(pat.search(_simple(text)) for pat in signatures.values())
                and fold(q.value) in fold(text)
            ):
                q.reason, q.people = "signed_unit", set(signatures)
                _proof(a, q, q.people, "fr_joint_appointment", source.rows)
    for p in pages:
        rows = a.rows(p)
        group = {}
        for j, row in enumerate(rows):
            text = row.text.strip()
            if group:
                prev = rows[j - 1]
                if not (3 <= row.y - prev.y <= 32 and abs(row.x - prev.x) < 75):
                    group.clear()
            name = re.sub(r"[\s,]+\S+@\S+$", "", text)
            printed = re.split(r"\s+[–—]\s+", name)
            names = [_name_index(part, authors, opening if p > min(pages) else "") for part in printed]
            if (
                len(printed) >= 3
                and p > min(pages)
                and all(fold(t) in opening for t in printed)
                and all(re.fullmatch(r"[\w. -]+ [A-ZÀ-Ý-]+", t) for t in printed)
            ):
                names = [i for i in names if i is not None]
            if names and all(i is not None for i in names):
                group.update((i, row) for i in names)
                continue
            # A narrow column can place the given name above the surname.
            if j + 1 < len(rows) and len(text.split()) == 1 and rows[j + 1].text.isupper():
                i = _name_index(text + " " + rows[j + 1].text, authors)
                if i is not None and 2 <= rows[j + 1].y - row.y < 17:
                    group[i] = rows[j + 1]
                    continue
            if group and row in group.values():
                continue
            if len(group) >= 2 and not _STOP.search(text):
                sample = [t for t in rows[j : j + 5] if 0 <= t.y - row.y < 58 and abs(t.x - row.x) < 80]
                block = " ".join(t.text for t in sample)
                if re.match(r"(?i)^[ée]tudiants?\s+(?:en )?master\b", block):
                    match = re.search(r"\b([A-ZÀ-Ý][\w-]{3,35} Université)\b", block)
                    linked = set(group)
                    if match and len(sample) == 5 and not any(n.people & linked for n in notes):
                        q = Note(match[1], sample, "", linked, "signed_unit")
                        notes.append(q)
                        _proof(a, q, linked, "fr_student_group", [*dict.fromkeys(group.values()), *sample])
                        group.clear()
                        continue
                if len(group) == len(authors) and all("@" in r.text for r in group.values()):
                    block = " ".join(t.text for t in sample[:2])
                options = [q for q in notes if len(fold(q.value)) >= 9 and fold(q.value) in fold(block)]
                if len(options) == 1:
                    q = options[0]
                    email_stack = len(group) == len(authors) and all("@" in r.text for r in group.values())
                    if not q.code or (q.code == "*" and email_stack):
                        if email_stack:
                            notes[:] = [
                                t
                                for t in notes
                                if t is q
                                or not (
                                    t.code == q.code
                                    and fold(t.value).startswith(fold(q.value))
                                    and re.search(r"(?i)\brev(ue|ista)\b", t.value[len(q.value) :])
                                )
                            ]
                        q.reason, q.people = "signed_unit", set(group)
                        _proof(
                            a,
                            q,
                            q.people,
                            "fr_grouped_signatures",
                            [*group.values(), *_laboratory_rows(q, sample)],
                        )
            group.clear()


def _byline_acronym(a, authors, notes, layers, seen):
    if len(notes) != 1 or len(seen) != len(authors) or any(u.get("markers") for u in authors):
        return
    note = notes[0]
    for rows in layers:
        for j, (line, text) in enumerate(rows):
            # Ignore an educational footnote explaining the pupils' age.
            if re.search(r"(?i)élèves d['’]environ \d+.*ans", note.value) and j:
                previous, caption = rows[j - 1]
                if (
                    not re.fullmatch(r"[A-Z]{2,}/[A-Z]{2,} de [\w -]+ [–-] [A-Z]{3,}", text)
                    or not 1 <= line.y - previous.y <= 28
                ):
                    continue
                if not all(p.search(_simple(caption)) for _, p in _families(authors)):
                    continue
                notes[:] = [Note(text, [line], "", set(seen), "signed_unit")]
                _proof(a, notes[0], set(seen), "fr_byline_abbreviation", [previous, line])
                return
            if (
                note.code == "h"
                and re.match(r"^h [A-Z]", text)
                and fold(note.value) in fold(text)
                and all(p.search(_simple(text)) for _, p in _families(authors))
            ):
                note.code, note.reason, note.people = "", "signed_unit", set(seen)
                _proof(a, note, set(seen), "fr_department_byline", [line])
                return


def reconcile(a, meta, notes, head):
    authors = meta["authors"]
    if not notes or not 2 <= len(authors) <= 60:
        return notes
    trial = [dict(u) for u in authors]
    _link(trial, notes)
    connect(a, trial, notes)
    if all(u.get("affiliation") for u in trial):
        return notes
    first = min(q.rows[0].page for q in notes)
    if first == head + 1:
        head = first
    layers = [list(_source(a, head, ocr)) for ocr in (True, False)]
    seen, paired = _signatures(a, head, authors, layers)
    # Scanned copies carry a library's dated documentation stamp across
    # the printed byline. It is never the station employing the authors.
    if len(notes) > 1 and any(n.reason == "byline" and not n.code for n in notes):
        notes = [
            n
            for n in notes
            if not (
                n.code == "***"
                and re.search(r"(?i)documentation\W+.{0,65}tél", n.rows[0].text)
                and re.search(r"(?i)ministère|documentation", n.value)
            )
        ]
    _publisher_notes(a, notes)
    for n in notes:
        if n.code and n.reason == "note":
            text = " ".join(row.text for row in n.rows)
            repeated = re.search(r"\b([A-ZÀ-Ý][\w-]+ Universit(?:ät|é) [A-ZÀ-Ý][\w-]+)\s+\1, ", text)
            if repeated and fold(repeated[1]) in fold(n.value):
                n.value = repeated[1]
    _consistent_superscript(authors, layers, seen, paired)
    _numbered(a, authors, notes, layers, seen, paired)
    _unmarked_after(a, notes, authors, layers, seen, paired)
    _plain_before_star(a, notes, authors, layers[0], seen, paired)
    _byline_acronym(a, authors, notes, layers, seen)
    _shared(a, notes, authors, layers, seen, paired, head)
    trial = [dict(u) for u in authors]
    _link(trial, notes)
    connect(a, trial, notes)
    missing = {i for i, u in enumerate(trial) if not u.get("affiliation")}
    if missing:
        pages = sorted({head} | {n.rows[0].page for n in notes})
        original = {id(n): n.value for n in notes}
        _joint_signature(a, authors, notes, pages)
        missing.difference_update(i for n in notes if n.reason == "signed_unit" for i in n.people)
        _author_directory(a, authors, notes, missing, pages)
        _signed_biographies(a, authors, notes, missing, pages)
        _cards(a, authors, notes, missing, pages)
        _signed_contacts(a, authors, notes, missing, pages)
        _double_column(a, authors, notes, missing, pages)
        if missing:
            if len(authors) >= 8 and len(notes) >= 5:
                pages = range(head, a.count + 1)
            _signed_roles(a, authors, notes, missing, pages)
        for n in notes:
            if n.reason == "signed_unit" and id(n) in original:
                n.people.update(i for i, u in enumerate(trial) if u.get("affiliation") == original[id(n)])
    return notes
