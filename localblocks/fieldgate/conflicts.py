"""Evidence for selective review, never for automatic replacement.

Run this after the normal queue has been filled. All probes are local to
the document. No corpus-specific identifiers or replacement literals.
"""

import re
from collections import Counter

from . import continuity
from .candidates.core import norm
from .continuity import readings

_NAME_UNIT = re.compile(r"([가-힣]{2,5})\s*[*†‡⁎+ ]*\s*[（(]\s*([^（）()\n]{3,49})[)）]")
_MARKS = re.compile(r"</?(?:sup|sub|b|i)>|[$^{}]")
_UNIT = re.compile(r"대학교|대학원|대학|연구원|연구소|학과|학부|경찰서|병원|교육원|개발원|협회|사령부|센터")
_SCHOOL = re.compile(r"[가-힣]{2,12}(?:대학교|병원|대학원|연구소|경찰서|교육원|인재개발원)")
_JOB = re.compile(r"(?:실장|소장|박사|교수|[수슈]퍼바이저|교사|연구위원|연구원|강사)$")
_KO = re.compile("[가-힣]")
_FOLIO = re.compile(r"[\s–\-—·|]*(\d{1,5})[\s–\-—·|]*")
_DOI = re.compile(r"(?i)10\.\d{4,9}/[^\s]{3,100}?[\./](\d{1,5})(?![\w./])")


def _folios(ix, p):
    counts = Counter(
        int(m[1])
        for t in ix.by_page.get(p, ())
        if (t.y <= 0.16 or t.y >= 0.82) and len(t.text) <= 18
        for s in readings(ix, t)
        if (m := _FOLIO.fullmatch(s))
    )
    return {n for n, k in counts.items() if k >= 2}


def _publication(b, ix, rows):
    v = b.original
    first = ix.by_page.get(1, ())
    for field, method in (("ISSUE", "issue_label"), ("VOLUME", "volume_label")):
        if not v[field] or rows[field]["send"]:
            continue
        for c in b.groups[field].choices:
            feat = c.features
            if (
                "keep" not in c.methods
                and method in c.methods
                and "rule_band" in c.methods
                and feat.get("page") == 1
                and feat.get("native")
                and feat.get("ocr_count", 0) >= 2
            ):
                yield field, "serial_label_disagreement", [1]
    if (
        not rows["PAGES"]["send"]
        and ix.n >= 2
        and ix.n in ix.by_page
        and (m := re.fullmatch(r"(\d{1,6})[–~-](\d{1,6})", v["PAGES"] or ""))
    ):
        # A DOI suffix alone never establishes pagination. Both folios must
        # disagree with the current range and be exactly one document apart.
        start, end = map(int, m.groups())
        left = _folios(ix, 1)
        if left and start not in left:
            right = _folios(ix, ix.n)
            identifiers = {int(a) for t in first[:10] if t.y < 0.26 for a in _DOI.findall(t.text[:300])}
            if end not in right and any(x + ix.n - 1 in right for x in left & identifiers):
                yield "PAGES", "folio_disagreement", [1, ix.n]

    title, parallel = norm(v["TITLE"]), norm(v["TITLE_EN"])
    if len(title) < 6 or len(parallel) < 11 or rows["TITLE"]["send"]:
        return
    for j, t in enumerate(first[:14]):
        if t.y > 0.42 or t.key != title or t.role not in ("Section-header", "Title"):
            continue
        for u in first[j + 1 : j + 3]:
            if not -0.008 <= u.y - t.box[3] <= 0.047 or u.role not in ("Section-header", "Title", "Text"):
                continue
            heads = [norm(s).partition(parallel[:11]) for s in readings(ix, u) if len(s) < 350]
            if (
                sum(
                    bool(sep)
                    and 5 <= len(h) <= 75
                    and len(_KO.findall(h)) >= 4
                    and not any(norm(a) in h for a in v["AUTHOR"] if len(a) > 1)
                    for h, sep, _ in heads
                )
                >= 2
            ):
                yield "TITLE", "subtitle_before_translation", [1]


def _marked_units(ix, pages, expected, alternative):
    for p in pages:
        for t in ix.by_page.get(p, ()):
            if t.y < 0.55 or len(t.text) > 800:
                continue
            if (
                sum(
                    (s.count("@") >= 2 or len(re.findall(r"[1-9][.)]\s", s)) >= 2)
                    and all(a in norm(s) for a in expected + alternative)
                    for s in readings(ix, t)
                )
                >= 2
            ):
                return p


_PARALLEL_UNIT = re.compile(
    r"^\s*([\u3400-\u9fff가-힣]{2,6})\s*[*†‡]*\s*[(（]\s*([^()（）\n]{2,55}(?:大学|大學|대학교|연구소|병원|대학원))\s*[)）]"
)


def _parallel_roster(b, ix, names, nunits):
    """Find a second printed roster anchored by this title and at least one named author."""
    title = norm(b.original["TITLE"])
    if len(title) < 8 or not names:
        return None
    for p in sorted(ix.front):
        if p <= 1:
            continue
        blocks = ix.by_page.get(p, ())[:16]
        for j, t in enumerate(blocks):
            if t.y > 0.4 or title not in t.key or len(t.key) > len(title) + 40:
                continue
            authors = set()
            units = set()
            for u in blocks[j + 1 : j + 7]:
                if len(u.text) > 135 or u.y > t.y + 0.24 or u.role not in ("Text", "Section-header"):
                    continue
                pairs = Counter(
                    (m[1], norm(m[2])) for s in readings(ix, u) if (m := _PARALLEL_UNIT.match(s))
                )
                for (name, unit), count in pairs.items():
                    if count >= 2:
                        authors.add(name)
                        units.add(unit)
            if len(authors) >= 2 and authors.intersection(names) and len(units) > nunits:
                return p
    return None


def _credits(b, ix, rows):
    people = b.original["AUTHOR"]
    units = b.original["AFFILIATION"]
    names = [norm(x) for x in units]
    ap = rows["AUTHOR"]["pages"]
    up = rows["AFFILIATION"]["pages"]
    if units and rows["AUTHOR"]["send"] and not rows["AFFILIATION"]["send"]:
        p = _parallel_roster(b, ix, people, len(units))
        if p is not None:
            yield "AFFILIATION", "parallel_roster_units", [*up[:1], p]
            if len(ap) < 3:
                yield "AUTHOR", "parallel_roster_names", [*ap, p]
    if len(people) > 1:
        for c in b.groups["AUTHOR"].choices:
            if (
                "printed_byline" in c.methods
                and "keep" not in c.methods
                and sorted(people) == sorted(c.value())
                and list(people) != list(c.value())
            ):
                yield "AUTHOR", "byline_order", ap
                if units and any(
                    "initial" in alt.methods and "keep" not in alt.methods and len(alt.value()) > len(units)
                    for alt in b.groups["AFFILIATION"].choices
                ):
                    yield "AFFILIATION", "byline_pairing", up
    if units:
        for c in b.groups["AFFILIATION"].choices:
            if "keep" in c.methods:
                continue
            if (
                "parallel_units" in c.methods
                and len(units) == 1
                and len(c.value()) > 1
                and all(_UNIT.search(s) for s in c.value())
                and norm("".join(c.value())) == names[0]
            ):
                yield "AFFILIATION", "joined_units", up
            if (
                "marked_unit" in c.methods
                and len(people) > len(units)
                and c.features.get("ocr_count", 0) >= 2
            ):
                alt = [norm(x) for x in c.value()]
                if any(_UNIT.search(a) and all(u not in a and a not in u for u in names) for a in alt):
                    if p := _marked_units(ix, up, names, alt):
                        yield "AFFILIATION", "second_marked_unit", [p]
        for name in names:
            if (
                _JOB.search(name) and any(name.startswith(u) and len(name) > len(u) + 2 for u in names)
            ) or any(len(a) >= 4 and norm(a) in name and _JOB.search(norm(a)) for a in people):
                yield "AFFILIATION", "unit_with_position", up
    if not people:
        return
    schools = set()
    for t in ix.by_page.get(1, ())[:24]:
        if t.y > 0.55 or len(t.text) > 450 or not any(a in t.text for a in people):
            continue
        if "(" in t.text or "（" in t.text:
            groups = (_NAME_UNIT.findall(_MARKS.sub("", s)) for s in readings(ix, t))
            if (
                sum(
                    len({x for x, _ in pairs}) > len(people)
                    and set(people) <= {x for x, _ in pairs}
                    and sum(bool(_UNIT.search(y)) for _, y in pairs) >= 2
                    for pairs in groups
                )
                >= 2
            ):
                yield "AUTHOR", "incomplete_byline", [1]
                if units:
                    yield "AFFILIATION", "incomplete_byline", [1]
        if len(people) < 2 or not units:
            continue
        if len(units) == 1 and re.search(r"(?:학부|학과|연구소|전공)$", names[0]):
            for s in readings(ix, t):
                if names[0] in norm(s):
                    schools.update(x for x in _SCHOOL.findall(s) if x not in names[0])
        if (
            "병원" in t.text
            and any("병원" in u for u in units)
            and sum(
                s.count("병원") > len(units)
                and re.search(r"[¹²³⁴⁵⑴⑵]|<sup>|[\d+]\s*[가-힣]{2,}병원", s) is not None
                for s in readings(ix, t)
            )
            >= 2
        ):
            yield "AFFILIATION", "numbered_units", [1]
        if (
            len(people) > len(units)
            and len(people) >= 3
            and "missing_link" in rows["AFFILIATION"]["signals"]
            and sum(
                len(set(re.findall(r"[가-힣]{2,10}학과", s))) > len(units) and s.count("*") >= len(people)
                for s in readings(ix, t)
            )
            >= 2
        ):
            yield "AFFILIATION", "missing_marked_department", [1]
    if len(schools) > 1:
        yield "AFFILIATION", "orphan_department", [1]
    # Confirm a second source-language byline with the PDF rows as well.
    if (
        len(units) == 1
        and len(people) == 1
        and _KO.search(people[0])
        and not re.search(r"(?i)\b(?:department|faculty|school)\b", units[0])
        and re.search(r"(?i)\b(?:university|college|institute)\b", units[0])
        and not _KO.search(units[0])
    ):
        for p in sorted(ix.front):
            if p <= 1:
                continue
            for t in ix.by_page.get(p, ())[:14]:
                if t.y > 0.5 or len(t.text) > 120 or people[0] not in t.text:
                    continue
                lines = ix.rows.get(p, ())
                if sum(people[0] in s and bool(_SCHOOL.search(s)) for s in readings(ix, t)) >= 2 and any(
                    a.key == norm(people[0])
                    and _SCHOOL.search(r.text)
                    and re.search(r"(?:학과|학부|전공)$", r.key)
                    and 0 < r.y - a.y < 0.05
                    for a, r in zip(lines, lines[1:])
                ):
                    yield "AFFILIATION", "alternate_language_byline", [*up, p]
                    return


def _reference(b, row):
    pages = row["pages"]
    if not row["eligible"] or row["send"] or not pages:
        return
    entries = [g for g in b.local if g.kind == "entry" and g.meta.get("page") in pages]
    if not entries:
        return
    if "missing_number" in row["signals"] and len(entries) >= 2:
        yield "REFERENCE", "reference_number_gap", pages
    if "entry_variants" not in row["signals"]:
        return
    if any(re.search(r"\d\s*<sup>\d", b.original["REFERENCE"][g.at]) for g in entries):
        yield "REFERENCE", "reference_embedded_markup", pages
    if (
        row["score"] >= 0.2
        and sum(
            any("entry_reading" in c.methods and "keep" not in c.methods for c in g.choices)
            for g in entries
        )
        >= 3
    ):
        yield "REFERENCE", "reference_multiple_disagreements", pages


def offer(b, ix, rows):
    if b.info.get("missing") or b.info.get("upstream_abstain"):
        return
    yield from _publication(b, ix, rows)
    if not (rows["AUTHOR"]["send"] and rows["AFFILIATION"]["send"]):
        yield from _credits(b, ix, rows)
    yield from _reference(b, rows["REFERENCE"])
    for field in ("KEYWORD", "KEYWORD_EN", "ABSTRACT", "ABSTRACT_EN"):
        row = rows[field]
        pages = row["pages"]
        if (
            not row["eligible"]
            or not pages
            or (row["send"] and (field.startswith("KEYWORD") or len(pages) > 1))
        ):
            continue
        if row["send"] and field.startswith("ABSTRACT"):
            p = continuity.language_page(b, ix, field, pages)
            if p is not None and p not in pages:
                yield field, "abstract_language_page", [*pages, p]
        probe = (
            continuity.abstract(b, ix, field, pages)
            if field.startswith("ABSTRACT")
            else continuity.terms(b, ix, field, pages, row["score"])
        )
        for reason, proposed in probe:
            yield field, reason, proposed


def extend(b, ix, rows, before, *, cap, limits):
    """Use spare capacity only. Reference gaps can start a previously empty request."""
    sent = [r for r in rows.values() if r["send"]]
    spare = cap + limits.bonus - len(sent)
    if not limits.check_boundaries or b.info.get("missing") or b.info.get("upstream_abstain"):
        return {}
    shared = {p for r in sent for p in r["pages"]}
    anchor = None
    if not sent:
        anchor = next(
            (
                reason
                for _, reason, _ in _reference(b, rows["REFERENCE"])
                if reason in ("reference_number_gap", "reference_embedded_markup")
            ),
            None,
        )
        if not anchor:
            return {}

    observed = set(b.info["observed"])
    pool = {}
    for f, reason, ps in offer(b, ix, rows):
        r = rows[f]
        if not r["eligible"] or not ps or not set(ps) <= observed or not all(ix.by_page.get(p) for p in ps):
            continue
        if r["send"]:
            current = set(r["pages"])
            if current < set(ps) and len((shared | set(ps)) - before) <= limits.page_budget:
                r.setdefault("gate_pages", list(r["pages"]))
                r.update(pages=sorted(set(ps)), evidence_reason=reason)
                shared.update(ps)
        else:
            pool.setdefault(f, (reason, sorted(set(ps))))

    approved = {}
    if spare <= 0:
        return approved
    for f in sorted(pool, key=lambda f: (bool(anchor and f != "REFERENCE"), -rows[f]["score"])):
        reason, ps = pool[f]
        if anchor and f != "REFERENCE" and "REFERENCE" not in approved:
            break
        if len((shared | set(ps)) - before) > limits.page_budget:
            continue
        rows[f].update(send=True, pages=ps, review_reason=reason)
        approved[f] = reason
        shared.update(ps)
        if len(approved) >= spare:
            break
    return approved
