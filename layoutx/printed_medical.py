"""Identify self-contained numbered departments and their printed author rows."""

import re

if __package__:
    from .printed_rosters import make_person, names, roman_fit
    from .printed_sections import clean, key
else:
    from printed_rosters import make_person, names, roman_fit
    from printed_sections import clean, key

VERSION = "printed_medical_v1"
RULES = ("indexed_departments", "shared_department_line")
_MARK = re.compile(r"([A-Za-zÀ-ž .’'\-]{4,58}?)\s*([1-9](?:,[1-9])*)(,\*)?")
_UNIT = re.compile(
    r"\b(?:academy|college|department|division|school|university|health|hospital|"
    r"institute|laboratory|center|clinic|foundation|medical|medicine)\b",
    re.IGNORECASE,
)
_ARTICLE = re.compile(r"(?i)(?:original article|review article|short communication|editorial|case report)")
_LINK = re.compile(r"(?m)^([A-Za-zÀ-ž .’'\-]{4,58})\nhttps?://orcid\.org/((?:\d{4}-){3}\d{3}[\dX])\s*$")
_BAD = re.compile(
    r"[\x00-\x08\ue000-\uf8ff\ufffd가-힣@]|https?://|www\.|"
    r"\b(?:abstract|received|contributions|copyright|email|orcid|published|issn|correspondence)\b",
    re.IGNORECASE,
)


def alpha(s):
    return "".join(c for c in s.lower() if c.isalpha())


def channels(region, byline):
    target = alpha("".join(byline))
    found = {}
    for unit in region:
        for r in unit.get("readings") or []:
            text = re.sub(
                r"\b(?:ID|iD|ORCID)\b|\\(?:text|mathrm|textsuperscript)\b|</?sup>", "", r.get("text") or ""
            )
            if r.get("ch") and target in alpha(text):
                found[r["ch"]] = unit.get("uid")
    return found


def registry(front):
    matches = list(_LINK.finditer(front))
    if not matches or not re.search(r"(?m)^ORCID iDs\s*$", front):
        return []
    if len({m[2] for m in matches}) != len(matches) or len(matches) != front.count("orcid.org/"):
        return []
    return [m[1].strip() for m in matches]


def ordered_subset(small, full):
    order = list(map(key, full))
    seq = list(map(key, small))
    return bool(
        seq
        and len(set(seq)) == len(seq)
        and set(seq) <= set(order)
        and [order.index(n) for n in seq] == sorted(order.index(n) for n in seq)
    )


def candidates(lines, start, indexed):
    first = start - 1
    while first > 0 and lines[first - 1].endswith(",") and start - first < 6:
        first -= 1
    row = clean(" ".join(lines[first:start]))
    if first < 1 or len(row) > 480:
        return
    if indexed:
        marks = [_MARK.fullmatch(s.strip()) for s in re.split(r",\s+(?=[A-Za-zÀ-ž])", row)]
        if not 1 <= len(marks) <= 20 or not all(marks):
            return
        names = [v[1].strip() for v in marks]
        indices = [v[2].split(",") for v in marks]
    else:
        names = [s.strip() for s in row.split(",")]
        indices = [["1"] for _ in names]
    if not all(roman_fit(n) for n in names) or len(set(map(key, names))) != len(names):
        return
    return names, indices, row, lines[first - 1]


def affiliations(lines, start, indexed, title):
    # The address list must end at the next printed title or the page edge.
    i = start
    grouped = {}
    while i < len(lines):
        t = lines[i]
        if len(title) >= 20 and key(" ".join(lines[i : i + 4])).startswith(title[:20]):
            break
        if _BAD.search(t):
            return
        if indexed and re.fullmatch("[1-9]", t):
            if int(t) != len(grouped) + 1:
                return
            grouped[t] = []
        else:
            if not indexed:
                grouped.setdefault("1", [])
            if not grouped or re.match(r"^\d", t):
                return
            grouped[str(len(grouped))].append(t)
        i += 1
    result = [clean(" ".join(v)) for v in grouped.values()]
    if not result or len(set(map(key, result))) != len(result):
        return
    if any(
        not 15 <= len(s) <= 310
        or not _UNIT.search(s)
        or s.endswith(",")
        or s.count("(") != s.count(")")
        or "," not in s
        for s in result
    ):
        return
    return result, ("page_end" if i == len(lines) else lines[i])


def parse(meta, front, units):
    orcids = registry(front)
    if not orcids or not re.search(r"(?m)^Correspondence to\s*$", front):
        return
    title = key((meta.get("title_en") or {}).get("value") or (meta.get("title") or {}).get("value"))
    lines = [clean(t) for t in front.splitlines() if t.strip()]
    found = []
    for i, line in enumerate(lines):
        if not i or i + 1 > len(lines):
            continue
        indexed = line == "1"
        if not indexed and not re.match(
            r"(?:Department|Division|School|College|Faculty|Institute|Center) of ", line
        ):
            continue
        if not (res := candidates(lines, i, indexed)):
            continue
        byline, indices, row, before = res
        if not ordered_subset(orcids, byline):
            continue
        if not (address := affiliations(lines, i, indexed, title)):
            continue
        orgs, end = address
        if {s for refs in indices for s in refs} != {str(x + 1) for x in range(len(orgs))}:
            continue
        supporters = channels(units(1), byline)
        complete = len(orcids) == len(byline)
        if not complete and (len(supporters) < 2 or not _ARTICLE.fullmatch(before)):
            continue
        if not indexed and not complete:
            continue
        if any(len(set(items)) != len(items) for items in indices):
            continue
        found.append(
            (
                byline,
                indices,
                row,
                orgs,
                indexed,
                {
                    "page": 1,
                    "names": byline,
                    "markers": indices,
                    "byline": row,
                    "units": orgs,
                    "stop": end,
                    "orcid_names": orcids,
                    "channels": supporters,
                    "source": "ordered_author_block",
                },
            )
        )
    if len(found) == 1:
        return found[0]


def reconcile(meta, pages, units, offer, disabled):
    old = meta.get("authors") or []
    if (
        meta.get("abstain")
        or not old
        or not pages.get(1)
        or any(a.get("source") in {"publisher_registry", "odps_manual", "web_record"} for a in old)
        or any(a.get("roman") or a.get("role") or re.search("[가-힣]", a.get("name") or "") for a in old)
    ):
        return
    result = parse(meta, pages[1], units)
    if not result:
        return
    byline, indices, row, orgs, indexed, proof = result
    rule = "indexed_departments" if indexed else "shared_department_line"
    if rule in disabled:
        return
    people = []
    for name, numbers in zip(byline, indices):
        linked = [orgs[int(n) - 1] for n in numbers]
        who = make_person(
            name,
            None,
            row,
            rule,
            markers=numbers if indexed else [],
            org=linked[0] if len(linked) == 1 else None,
        )
        who["evidence"]["printed_affiliations"] = {
            "page": 1,
            "indices": numbers if indexed else [],
            "values": linked,
        }
        people.append(who)
    if names(old) != byline or any(a.get("affiliation") and a["affiliation"] not in orgs for a in old):
        offer(rule, "authors", people, 1, proof)
    if meta.get("affiliations") != orgs:
        offer(rule, "affiliations", orgs, 1, proof)
