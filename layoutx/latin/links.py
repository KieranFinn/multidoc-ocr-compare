"""Associate unlinked Latin-script signatures with previously extracted notes.

Each assignment needs a marker pair or a signed institution block. The number
and order of names and institutions are not evidence of an association.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict

_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹∗⁎✱⋆", "0123456789****")
_ROMAN = {
    s: str(i + 1)
    for i, s in enumerate(("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"))
}
_CODE = r"(?:[1-9]\d?|[IVX]{1,5}|[a-h]|\*{1,10}|[†‡★•]+)"
_RANGE = re.compile(r"(?<![\w@/])[\[(]?((?:[1-9]\d?\s*[,–-]\s*)+[1-9]\d?)[\])]?\s*(?=[A-ZÀ-Þ])")
_NUM = re.compile(r"(?:^|(?<=[\s;,]))[\[(]?(?P<code>" + _CODE + r")[\]) .:–-]*$")
_SINGLE = re.compile(
    r"(?i)\b(?:professeure?|directeur|directrice|diretora?|enseignante?|étudiante?|doctorante?|professora?|pesquisadora?|mestre|doutora?|graduand[oa]|alun[oa]|estagiári[oa]|bolsista|autor|auteur|correspond\w*)\b"
)
_POSITION = re.compile(
    r"(?i)^(?:prof\.?|acad[eê]mic|doutor|discente|graduand|licenciad|estudante|m[eé]dic|docente|engenheir|pesquisador|mestre|mestrand|professor|doctorant|étudiant|chercheur|docteur|estagiári|alun[oa])"
)
_STOPS = re.compile(
    r"(?i)(?:\b(?:introduction|abstract|resumo|résumé|refer[eê]ncias|m[eé]thodes|doi|issn|isbn|abstracts?|bibliographie|references)\b|^https?://)"
)
_AFFIX = re.compile(r"(?i)^(?:filho|j[uú]nior|neto|sobrinho|fils)$")
_UNIT = re.compile(
    r"(?i)\b(?:universit[a-zé]+|institut[eo]?|laborato\w+|cent(?:re|ro)|facult\w+|"
    r"depart\w+|unite|INRA|CNRS|UMR|service|ecole|hopital|hospital|fundacao|hospita\w+)\b"
)
_MARKED = re.compile(r"^\s*[(\[]?(" + _CODE + r")[)\].:–-]?\s*(?=[A-ZÀ-Þ])")


def _tidy(s):
    s = re.sub(r"\$?\s*\^\s*\{([^{}]+)\}\s*\$?", r" \1 ", s)
    s = re.sub(r"</?sup>", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"(?<=\*)\s+(?=\*)", "", s.translate(_DIGITS))
    s = re.sub(r"(?<=\b[A-Z][a-z])/([a-z])", r"l\1", s)
    return " ".join(s.translate(_DIGITS).split())


def _key(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if c.isalnum())


def _simple(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c))


def _signature(name):
    words = re.findall(r"[^\W\d_]+", _simple(name))
    if not words:
        return None
    if len(words) > 2 and _AFFIX.fullmatch(words[-1]):
        words.pop()
    family = words[-1]
    if len(family) < 2:
        return None
    # Accept a full given name and its printed initial, including initials
    # in French signatures such as J.-P. DUPONT.
    prefix = r"(?<!\w)"
    if len(words) > 1:
        prefix += re.escape(words[0][0])
        prefix += (
            r"[a-z]{0,18}"
            if len(words[0]) == 1 and (len(family) > 3 or len(words) > 2)
            else "(?:" + re.escape(words[0][1:]) + r")?"
        ) + r"[ .\-]+"
        prefix += "".join(
            r"(?:" + re.escape(w[0]) + "(?:" + re.escape(w[1:]) + r")?[ .\-]+)?" for w in words[1:-1]
        )
    regular = prefix + re.escape(family) + r"(?:\s+(?:filho|junior|neto|sobrinho|fils))?(?=[a-h]\b|[^a-z]|$)"
    variants = [regular]
    if len(words) > 1 and len(words[0]) > 2:
        # A signature may place a capitalized family name first, e.g.
        # DUPONT Jean-Marie on a French cover with Jean-Marie Dupont.
        for cut in range(1, min(4, len(words))):
            rotated = words[cut:] + words[:cut]
            variants.append(r"(?<!\w)" + r"[\s,.'’\-]+".join(map(re.escape, rotated)) + r"(?![^\W\d_])")
    if len(words) > 1 and len(family) > 2:
        initials = r"[ .-]*".join(w[0] for w in words[:-1])
        variants.append(r"(?<!\w)" + re.escape(family) + r"[ ,]+" + initials + r"\.?(?=[^a-z]|$)")
    if len(words) > 1 and len(words[0]) == 2 and len(family) > 4:
        variants.append(
            r"(?<!\w)"
            + words[0][0]
            + r"[a-z]{2,15}[ .\-]+"
            + words[0][1]
            + r"[a-z]{2,15}[ .\-]+"
            + family
            + r"(?=[a-h]\b|[^a-z]|$)"
        )
    return re.compile("|".join(variants))


def _ranges(raw):
    codes = []
    for part in re.split(r"[,;/]", raw):
        span = part.strip().split("-")
        if len(span) == 1:
            span = part.strip().split("–")
        if not all(s.strip().isdigit() for s in span):
            return []
        start, stop = int(span[0]), int(span[-1])
        if not 1 <= start <= stop <= 32:
            return []
        codes.extend(str(i) for i in range(start, stop + 1))
    return codes


def _near(l, r):
    return (
        l.page == r.page
        and l.x <= r.end + 10
        and l.end >= r.x - 10
        and l.y < r.bottom + 6
        and l.bottom >= r.y - 6
    )


def _band(a, rows):
    seen = set()
    for r in rows:
        if r.text not in seen:
            seen.add(r.text)
            yield r
    # OCR and PDF text lose different portions of superscripts. Restrict
    # the second reading to the printed box, never the full bibliography.
    for page in {r.page for r in rows}:
        local = [r for r in rows if r.page == page]
        for l in a.rows(page) + a.ocr_lines(page):
            if l.text not in seen and any(_near(l, r) for r in local):
                seen.add(l.text)
                yield l


def _signatures(a, byline, notes, signed):
    """Search an additional actual article opening after a deposit cover.

    A title-page signature can have no markers while the author line on the
    following page does. Require two recognized coauthors on an extra line.
    """
    seen = set()
    for row in _band(a, byline):
        seen.add(row.text)
        yield row
    pages = {r.page for r in byline if r.page <= 3}
    pages.update(r.page for n in notes for r in n.rows if r.page <= 3)
    for p in sorted(pages):
        for row in a.lines(p) + a.ocr_lines(p):
            if row.text in seen or row.y > a.pages[p - 1]["h"] * 0.61 or len(row.text) > 600:
                continue
            if not re.search(r"[\d*∗¹²³⁴†‡]", row.text) or _STOPS.search(row.text):
                continue
            if re.search(r"(?i)\bet al\b|(?:19|20)\d\d[.,;)]|https?://", row.text):
                continue
            if len(signed(row.text)) > 1:
                seen.add(row.text)
                yield row


def _column_groups(a, q):
    """Return immediately preceding standalone signature lines in the same column."""
    anchor = q.rows[0]
    for rows in (a.rows(anchor.page), a.ocr_lines(anchor.page)):
        group = []
        boundary = anchor.y
        for r in sorted(rows, key=lambda l: -l.y):
            if r.y >= boundary - 3 or r.end < anchor.x - 12 or r.x > anchor.end + 12:
                continue
            if boundary - r.bottom > 28 or len(r.text) > 195 or _STOPS.search(r.text):
                break
            group.insert(0, r.text)
            yield " ".join(group)
            boundary = r.y
            if len(group) == 3:
                break


def _repeated_codes(a, notes, wanted):
    """Find duplicate appointments omitted by deduplication, with a printed code.

    Only expand an abbreviation given literally next to this very unit. A code
    beside a university elsewhere on a page does not identify a department.
    """
    known = defaultdict(set)
    for j, q in enumerate(notes):
        if not q.rows:
            continue
        for name in re.findall(r"^[^()]{5,78}\(([A-Z][A-Z0-9-]{2,13})\)$", q.value):
            if name not in {
                "CEP",
                "CPF",
                "ISSN",
                "BRASIL",
                "ORCID",
                "DOI",
                "CNRS",
                "INRA",
            }:
                known[name].add(j)
        if re.fullmatch(r"[A-Z][A-Z0-9-]{2,12}", q.value):
            known[q.value].add(j)
    for page in {l.page for q in notes for l in q.rows}:
        rows = a.lines(page)
        local = [j for j, q in enumerate(notes) if q.rows and q.rows[0].page == page]
        for k, line in enumerate(rows):
            text = _tidy(line.text)
            m = _MARKED.match(text)
            if not m or m[1] not in wanted:
                continue
            code = m[1]
            clause = text[m.end() :]
            if (
                not clause
                or _STOPS.search(clause)
                or re.search(
                    r"(?i)\b(?:19|20)\d\d\b|financiad|agrade[çc]|apoio|projeto de pesquisa financiado",
                    clause[:120],
                )
            ):
                continue
            if k + 1 < len(rows):
                nxt = rows[k + 1]
                if (
                    abs(nxt.x - line.x) < 15
                    and 0 < nxt.y - line.y < 18
                    and not (_MARKED.match(nxt.text) or _STOPS.search(nxt.text))
                ):
                    clause += " " + nxt.text
            clause = re.split(
                r"(?i)\b(?:e-?mail|correspond[êe]ncia|orcid|tel\.)\b|@|;\s*(?=[1-9][A-Z])",
                clause,
                maxsplit=1,
            )[0][:250]
            if re.search(
                r"(?i)\b(?:doutor|mestr[ea])\b.{1,75}?\be professor\w*\b.{0,58}?\buniversidade\b",
                clause,
            ):
                continue
            normalized = _key(clause)
            for j in local:
                q = notes[j]
                key = _key(q.value)
                if len(key) >= 14 and key in normalized:
                    before = normalized.split(key, 1)[0]
                    if (
                        not before
                        or len(before) < 108
                        and _POSITION.match(clause)
                        and not re.search(r"\d", before)
                    ):
                        yield j, code
            if _POSITION.match(clause):
                for alias, indexes in known.items():
                    if len(indexes) != 1 or not re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", clause):
                        continue
                    j = next(iter(indexes))
                    if j in local and not _UNIT.search(_simple(clause.split(alias, 1)[0])):
                        yield j, code


def _prefixes(source, key):
    """Separate signatures repeated in a single OCR paragraph."""
    plain = _simple(source)
    idx = [i for i, c in enumerate(plain) if c.isalnum()]
    collapsed = "".join(plain[i] for i in idx)
    start = 0
    while (position := collapsed.find(key, start)) != -1:
        begin = idx[position]
        left = idx[start - 1] + 1 if start else 0
        prefix = plain[left:begin]
        prefix = re.split(r"\S+@\S+\s+|[;|]", prefix)[-1]
        if len(prefix) < 310 and not _STOPS.search(prefix):
            yield prefix
        start = position + len(key)


def _matching_people(plain, patterns):
    """Reject initials that fit two people, even when both share a surname."""
    spans = defaultdict(set)
    for i, p in enumerate(patterns):
        if p:
            for m in p.finditer(plain):
                spans[m.span()].add(i)
    return {next(iter(group)): end for (_, end), group in spans.items() if len(group) == 1}


def _repeated_signatures(a, q, patterns, byline):
    """A deduplicated institution can occur in many separate biographies."""
    key = _key(q.value)
    if len(key) < 3 or q.reason not in {"byline", "signature", "note"} or not q.rows:
        return
    for page in {r.page for r in q.rows}:
        rows = sorted(a.rows(page), key=lambda r: r.y)
        for l in rows:
            if len(l.text) > 230 or _STOPS.search(l.text):
                continue
            if len(key) < 8 and not re.search(r"(?<!\w)" + re.escape(q.value) + r"(?!\w)", l.text):
                continue
            if key not in _key(l.text):
                continue
            for prefix in _prefixes(l.text, key):
                matches = _matching_people(prefix, patterns)
                if matches and (len(matches) == 1 or not _SINGLE.search(prefix)):
                    direct = {
                        i
                        for i, end in matches.items()
                        if not _UNIT.search(prefix[end:]) and len(prefix) - end < 108
                    }
                    if direct and (len(direct) > 1 or direct <= q.people or len(prefix) < 68):
                        yield direct, 94, "printed_signature"
            if (
                (len(q.people) < 2 and q.reason != "byline")
                or _SINGLE.search(l.text[:50])
                or len(_key(l.text).split(key, 1)[0]) > 16
            ):
                continue
            # Allow short intervening position lines, then stop at the first
            # separate signature. Do not cross to the adjacent column.
            boundary = l.y
            for prev in reversed(rows):
                if prev.y >= boundary - 3 or prev.x >= l.end + 4 or prev.end <= l.x - 4:
                    continue
                if boundary - prev.bottom > 17 or l.y - prev.y > 44 or _STOPS.search(prev.text):
                    break
                matches = _matching_people(_simple(prev.text), patterns)
                if matches:
                    evidence = set(matches)
                    if (
                        len(prev.text) < 32 + 48 * len(matches)
                        and (
                            evidence <= q.people
                            or prev in byline
                            or any(r.page == page and abs(prev.y - r.y) < 4 for r in byline)
                        )
                        and not _UNIT.search(_simple(prev.text))
                    ):
                        yield (
                            evidence,
                            88 - int(l.y - prev.bottom > 9),
                            "printed_column",
                        )
                    break
                if len(prev.text) > 175 or not (
                    _POSITION.match(prev.text) or len(prev.text) < 58 and not _UNIT.search(_simple(prev.text))
                ):
                    break
                boundary = prev.y


def _evidence(a, authors, notes, patterns):
    byline = list(getattr(a, "byline_rows", ()) or ())
    proofs = defaultdict(lambda: defaultdict(list))

    def add(i, q, score, rule):
        if not authors[i].get("affiliation"):
            proofs[i][q.value].append((score, rule))

    def signed(s):
        plain = _simple(s)
        return set(_matching_people(plain, patterns))

    # A raised number can recur on one institution after deduplication.
    # Recover it only when the text immediately introducing that exact unit
    # identifies it, or a compact range is printed before the unit.
    lookup = defaultdict(set)
    wanted = {str(t) for u in authors for t in u.get("markers") or ()}
    all_codes = {q.code for q in notes if q.code}
    if wanted - all_codes:
        for j, c in _repeated_codes(a, notes, wanted - all_codes):
            lookup[c].add(j)
    for ix, q in enumerate(notes):
        if q.code:
            lookup[q.code].add(ix)
        if not q.rows or not q.value:
            continue
        tokens = re.findall(r"\w+", _simple(q.value))
        key = _key(q.value)
        if len(key) < 3 or not tokens:
            continue
        phrase = re.compile(r"(?<![a-z])" + r"[\W_]*".join(map(re.escape, tokens)) + r"(?![a-z])")
        for reading in _band(a, q.rows):
            text = _tidy(reading.text)
            if len(text) > 2200:
                continue
            if reading.block < 0 and "*" in (q.code or ""):
                # OCR often renders each of *, ** and *** as a single star.
                # The original glyphs must support any alternate star count.
                continue
            plain = _simple(text)
            for hit in phrase.finditer(plain):
                prefix = text[max(0, hit.start() - 115) : hit.start()]
                multiple = _RANGE.search(prefix + "A")
                if multiple and multiple.end() == len(prefix):
                    for c in _ranges(multiple[1]):
                        lookup[c].add(ix)
                # A name immediately followed by its own (*) can run
                # into a different institution in a flattened OCR block.
                m = _NUM.search(prefix)
                if (
                    m
                    and (
                        m["code"] in wanted or not q.code or reading.block >= 0 and m["code"].startswith("*")
                    )
                    and not (
                        reading.block < 0 and "*" in m["code"] and (q.code or signed(prefix[: m.start()]))
                    )
                ):
                    lookup[m["code"]].add(ix)
                # Repeated appointments can differ only in their marker
                # and the name of the degree or position.
                for m in re.finditer(r"(?:^|\s)[(]?(" + _CODE + r")[).:]?\s+(?=[A-ZÀ-Þ])", prefix):
                    before = prefix[m.end() :]
                    if (
                        m[1] in wanted
                        and _POSITION.match(before)
                        and not (reading.block < 0 and "*" in m[1])
                        and not re.search(
                            r"\d|@|[;:•†‡*]|(?:universit|institut|laborato)\w*",
                            before,
                            re.IGNORECASE,
                        )
                    ):
                        lookup[m[1]].add(ix)
                # Some Brazilian articles put a digit after the institution.
                tail = text[hit.end() : hit.end() + 6]
                if (m := re.match(r"([1-9])(?=\s*[,;.]\s*|$)", tail)) and m[1] in wanted:
                    lookup[m[1]].add(ix)
    # Look for a symbol printed just *after* a particular complete name.
    # Never consume a footnote number preceding a different name.
    marks = [{str(t) for t in u.get("markers") or ()} for u in authors]
    if lookup:
        for reading in _signatures(a, byline, notes, signed):
            text = _tidy(reading.text)
            if len(text) > 900:
                continue
            plain = _simple(text)
            unambiguous = _matching_people(plain, patterns)
            for i, p in enumerate(patterns):
                if not p or i not in unambiguous or authors[i].get("affiliation") or marks[i]:
                    continue
                for hit in p.finditer(plain):
                    if hit.end() != unambiguous[i]:
                        continue
                    tail = text[hit.end() : hit.end() + 18]
                    if m := re.match(r"^\s*[(\[]?(" + _CODE + r")(?=[)\].,;J\s]|$)", tail):
                        remainder = text[hit.end() + m.end() :].lstrip(")] ")
                        if (
                            reading not in byline
                            and reading.block < 0
                            and re.match(
                                r"(?i)^(?:INRA|INRAT|I\.N\.R|universit|laborato|institut|départem|facult|cent(?:re|ro)|UMR\b|CNRS|école|service\b)",
                                remainder,
                            )
                        ):
                            continue
                        if m[1] in lookup and (m[1] != "e" or tail.lstrip().startswith("(")):
                            marks[i].add(m[1])

    for i, codes in enumerate(marks):
        for c in sorted(codes):
            if c in lookup:
                possible = lookup[c]
            elif c in _ROMAN and _ROMAN[c] not in wanted:
                possible = lookup.get(_ROMAN[c], ())
            elif (
                len(c) == 2
                and c[0] == c[1]
                and c[0] in "123456789"
                and any(c[0] + "⁰¹²³⁴⁵⁶⁷⁸⁹"[int(c[0])] in r.text for r in byline)
            ):
                possible = lookup.get(c[0], ())
            else:
                continue
            if len({notes[j].value for j in possible}) == 1:
                add(i, notes[next(iter(possible))], 100, "marker")

    # A byline or signature placed directly on a unit can describe a group.
    # Reject another named author's individual appointment and ambiguous
    # competing addresses. A correspondence asterisk alone does not divide a group.
    for q in notes:
        source = " ".join(r.text for r in q.rows)
        decorative = (
            not wanted
            and q.reason == "byline"
            and len(notes) == 1
            and (
                q.code == "*"
                and bool(re.search(r"\*[A-Z][^*]{15,}\*\s*$", source))
                or q.code == "1"
                and bool(re.search(r"1\.?\s*N\.\s*R\.\s*A\.", source))
                or q.code in _ROMAN
                and source.startswith(q.code + ". ")
            )
        )
        if (
            not q.rows
            or not q.value
            or q.code
            and not decorative
            or q.reason not in {"byline", "signature", "note"}
        ):
            continue
        row = q.rows[0]
        key = _key(q.value)
        items = []
        if len(key) >= 3:
            for prefix in _prefixes(source, key):
                matches = _matching_people(prefix, patterns)
                group = {i for i, end in matches.items() if not _UNIT.search(prefix[end:])}
                if group and not (len(group) > 1 and _SINGLE.search(prefix)):
                    items.append((group, 91, "signature"))
            items.extend(_repeated_signatures(a, q, patterns, byline))
        # Permit adjacent groups split over several rows. Stop at the
        # nearest signed row or at any unrelated intervening statement.
        for above in _column_groups(a, q):
            group = signed(above)
            if group:
                if not _SINGLE.search(above) and len(above) < 60 + 55 * len(group):
                    items.append((group, 83, "adjacent"))
                break
            if len(above) > 45 or _SINGLE.search(above) or _UNIT.search(_simple(above)):
                break
        if (
            len(q.people) > 1
            and q.reason in {"signature", "byline"}
            and re.search(r"(?i)\b(?:ils sont membres|les auteurs|os autores)\b", source[:80])
        ):
            items.append((set(q.people), 68, "group"))
        for group, score, rule in items:
            if len(group) > 1 and _SINGLE.search(source[:80]):
                continue
            if q.people and group.isdisjoint(q.people):
                continue
            for i in group:
                if not 0 <= i < len(authors):
                    continue
                if (
                    marks[i]
                    and not decorative
                    and not (marks[i] <= {"*", "†", "‡"} and not all_codes and len(group) > 1)
                ):
                    continue
                if q.people and i not in q.people and len(q.people) == 1:
                    continue
                if rule == "adjacent" and (
                    signed(source[:90])
                    or re.search(
                        r"(?i)(?:\|\s*«|^des\s+|^da\s+|^de\s+|co-encadrement)",
                        source[:110],
                    )
                ):
                    continue
                if q.reason == "note" and rule not in {
                    "signature",
                    "printed_signature",
                }:
                    continue
                # Guard against a source line actually belonging to an
                # unrelated heading or a list of references in the footer.
                if (
                    rule == "adjacent"
                    and not q.people
                    and not any(r.page == row.page and abs(r.bottom - row.y) < 40 for r in byline)
                ):
                    continue
                add(i, q, score, rule)
    return proofs


def connect(a, authors, notes):
    """Only fill missing affiliations. Return the evidence class by author index."""
    if not notes or not authors or all(u.get("affiliation") for u in authors):
        return {}
    patterns = [_signature(u.get("name") or "") for u in authors]
    result = {}
    proofs = _evidence(a, authors, notes, patterns)
    for i, options in proofs.items():
        ranked = sorted((max(hits), value) for value, hits in options.items())
        (score, rule), value = ranked[-1]
        if len(ranked) > 1 and ranked[-2][0][0] == score:
            continue
        authors[i]["affiliation"] = value
        result[i] = rule
    return result
