"""Expand author initials only from a corroborated full byline in the same article."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import replace

_CONTACT = re.compile(r"(?i)\b(?:corresponding author|autor para correspondencia)\s*:?\s*")


def _plain(text):
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def _letters(text):
    return re.sub("[^a-z]", "", _plain(text).lower())


def _abbreviated(name):
    match = re.fullmatch(r"((?:[A-ZÀ-Þ]\.?[ -]?){1,4})\s+([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ’' -]+)", name)
    if not match or len(_letters(match[2])) < 3:
        return
    return _letters(match[1]), match[2]


def _patterns(initials, family):
    # An unused initial or a partial match of a compound given name is not evidence.
    prefix = r"[ -]".join(ch.upper() + r"[A-Za-z]{2,}" for ch in initials)
    suffix = re.escape(_plain(family)).replace("’", "['’]").replace(r"\ ", r"\s+")
    surname = rf"(?P<family>(?i:{suffix}))"
    given = rf"(?P<given>{prefix})"
    return (
        re.compile(rf"(?<![A-Za-z'-]){given}\s+{surname}(?![A-Za-z'-])"),
        re.compile(rf"^{surname},?\s+{given}(?![A-Za-z'-])"),
    )


def _byline(text, match):
    before = text[: match.start()].strip()
    after = text[match.end() :].strip()
    if re.search(
        r"(?i)\bet al\b|\b(?:photo|figure|bibliographie|references|d'apres|cite par|selon)\b", before
    ):
        return False
    if re.match(r"^(?:\(\d{4}\)|,?\s*(?:19|20)\d{2}\b|et al\b)", after):
        return False
    if (contact := _CONTACT.search(before)) and contact.end() == len(before):
        return True
    if not re.search(r"(?:^|[,;*/&\-]|(?:^|\s)(?:par|et|avec|de|Pr|Dr|e)\s*)$", before):
        return False
    return not after or bool(re.match(r"(?:[^A-Za-z]|[a-h]\b|et\b|and\b)", after))


def _clean_family(original, printed):
    # Retain the deposit's spelling and word boundaries unless the printed
    # surname supplies a missing accent, or the deposit used only lowercase.
    if _letters(original) != _letters(printed):
        return original
    if (
        original.isupper()
        or original.islower()
        or (printed != _plain(printed) and original == _plain(original))
    ):
        if printed.isupper():
            return " ".join(
                w.lower() if w in {"DE", "DU", "VAN", "VON"} else w.title() for w in printed.split()
            )
        return printed
    return original


def _byline_rows(rows):
    for i, line in enumerate(rows):
        yield line
        # A comma-separated list can wrap between a final given name and its surname.
        if i + 1 >= len(rows) or not re.search(r",\s+[A-ZÀ-Þ][a-zà-ÿ-]{2,}$", line.text):
            continue
        following = rows[i + 1]
        if (
            re.match(r"[A-ZÀ-Þ]{3,},\s", following.text)
            and abs(line.size - following.size) < 0.5
            and -5 < following.y - line.bottom < 9
        ):
            yield replace(
                line,
                text=line.text + " " + following.text,
                bottom=following.bottom,
                x=min(line.x, following.x),
                end=max(line.end, following.end),
            )


def _candidate(a, pages, initials, family):
    patterns = _patterns(initials, family)
    results = defaultdict(list)
    for p, native, recognized in pages:
        for line in native:
            if len(line.text) > 250:
                continue
            text = _plain(line.text)
            if line.y > a.pages[p - 1]["h"] * 0.67 and not _CONTACT.search(text):
                continue
            for pattern in patterns:
                match = pattern.search(text)
                if not match or not _byline(text, match):
                    continue
                first = line.text[slice(*match.span("given"))]
                last = line.text[slice(*match.span("family"))]
                if _letters(last) != _letters(family) or _letters(first) in {"par", "des", "les", "pour"}:
                    continue
                if first.isupper():
                    first = first.title()
                full = first + " " + _clean_family(family, last)
                # Look only at the matching part of the page, not the bibliography.
                key = _letters(match[0])
                signature = _letters(line.text)
                support = next(
                    (
                        other
                        for other, letters in recognized
                        if key in letters
                        and (
                            other.y < line.bottom + 16
                            and other.bottom > line.y - 16
                            or len(signature) >= 19
                            and signature in letters
                        )
                    ),
                    None,
                )
                printed = line.text[match.start() : match.end()] if _CONTACT.search(text) else line.text
                results[_letters(full)].append((full, line, support, printed))
    if len(results) != 1:
        return
    return next((item for item in next(iter(results.values())) if item[2]), None)


_TWO_WORDS = re.compile(r"(?<![A-Za-zÀ-ÿ'-])(?=([A-ZÀ-Þ][A-Za-zÀ-ÿ'-]{2,}) ([A-ZÀ-Þ][A-Za-zÀ-ÿ'-]{2,})\b)")


def _repeated_spelling(a, first, name, others):
    """Two pages must attest the same spelling. Never reverse a surname-first list."""
    if (
        a.language != "fr"
        or first >= a.count
        or not re.fullmatch(r"[A-ZÀ-Þ][A-Za-zÀ-ÿ'-]{2,} [A-ZÀ-Þ][A-Za-zÀ-ÿ'-]{2,}", name)
    ):
        return
    given, family = map(_letters, name.split())
    for line in a.lines(first)[:24]:
        if line.y > 0.63 * a.pages[first - 1]["h"] or len(line.text) > 175:
            continue
        if re.search(r"(?i)\b(?:19\d\d|20\d\d|ORCID|référence|bibliographie)\b", line.text):
            continue
        for hit in _TWO_WORDS.finditer(line.text):
            words = list(hit.groups())
            x, y = map(_letters, words)
            reverse = (x, y) == (family, given) and x != y
            if reverse:
                neighbors = _letters(line.text).replace(x + y, "")
                if not any(s in neighbors for s in others if len(s) >= 8) and not (
                    not neighbors and words[1].isupper() and not words[0].isupper()
                ):
                    continue
            elif x != given:
                continue
            elif y == family:
                if not name.isascii() or (words[0] + words[1]).isascii():
                    continue
            elif abs(len(family) - len(y)) != 1 or re.sub(r"(.)\1", r"\1", family) != re.sub(
                r"(.)\1", r"\1", y
            ):
                continue
            full = " ".join(w.title() if w.isupper() else w for w in words)
            if _letters(full) in others or not any(
                _letters(full) in _letters(l.text) for l in a.ocr_lines(first)
            ):
                continue
            pattern = re.compile(rf"(?<!\w){re.escape(full)}(?!\w)", re.IGNORECASE)
            again = next(
                (
                    l
                    for p in range(first + 1, a.count + 1)
                    for l in a.lines(p)
                    if pattern.search(l.text) and not re.search(r"\((?:19|20)\d\d\)", l.text)
                ),
                None,
            )
            if again:
                return full, line, again, line.text


def apply(a, meta):
    """Keep order, marks and existing institution assignments untouched."""
    people = meta.get("authors") or []
    if not people or "authors" in a.flags or "byline_order" in a.flags:
        return
    entries = [_abbreviated(p["name"]) for p in people]
    if not any(entries) and a.language != "fr":
        return
    names = Counter(_letters(p["name"]) for p in people)
    first = getattr(a, "article_start", None) or (
        2 if any("To cite this version" in l.text for l in a.first) else 1
    )
    pages = (
        [
            (p, list(_byline_rows(a.lines(p))), [(l, _letters(l.text)) for l in _byline_rows(a.ocr_lines(p))])
            for p in range(first, min(first + 1, a.count) + 1)
        ]
        if any(entries)
        else []
    )
    expanded = []
    corrected = []
    for index, (person, entry) in enumerate(zip(people, entries)):
        old = _letters(person["name"])
        if names[old] > 1:
            continue
        found = (
            _candidate(a, pages, *entry)
            if entry
            else _repeated_spelling(a, first, person["name"], names.keys() - {old})
        )
        if not found:
            continue
        full, line, support, printed = found
        if _letters(full) != old and _letters(full) in names:
            continue
        loc = a.location(line)
        proof = {
            "index": index,
            ("abbreviation" if entry else "deposit_name"): person["name"],
            "name": full,
            "quote": printed,
            "previous_location": {key: person.get(key) for key in loc},
            **loc,
            ("ocr" if entry else "printed_again"): a.location(support),
        }
        if entry:
            expanded.append(proof)
        else:
            proof["second_quote"] = support.text[:220]
            corrected.append(proof)
        person.update(loc, name=full)
        prior = person.get("evidence") or {}
        person["evidence"] = {
            **prior,
            "line": printed,
            "previous_line": prior.get("line"),
            "printed_name": proof,
        }
        names[_letters(full)] += 1
    if expanded or corrected:
        rule = f"{a.language}_printed_given_names" if expanded else "fr_repeated_name_spelling"
        a.changes["authors"] = rule
        proof = a.evidence.setdefault("authors", {"rule": rule})
        if expanded:
            proof["expanded"] = expanded
        if corrected:
            proof["corrected"] = corrected
