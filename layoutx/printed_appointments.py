"""Affiliation boundaries in signed notes, employment statements and bylines.

An explicit rank is kept in evidence. A degree-granting or former institution
does not establish current employment. Do not shorten a department to a parent.
"""

import copy
import re

if __package__:
    from . import printed_rosters as roster
    from .printed_recovery import witness
    from .printed_sections import key
else:
    import printed_rosters as roster
    from printed_recovery import witness
    from printed_sections import key

VERSION = "printed_appointments_v1"
RULES = (
    "current_appointment", "signed_biographies", "signed_rank_note",
    "repeated_department", "parenthetic_positions",
)
_RANK = (
    r"(?:산학협력중점|학술연구|석좌|명예|초빙|전임|강의전담|겸임|외래|객원|연구|전공|부|조|정)?교수"
    r"|(?:전임|시간|외래)?강사|(?:석사|박사)(?:과정(?:\s*수료|생)?|수료|졸업생?)"
    r"|(?:전문|수석|선임|책임|전임|부)?연구(?:원|위원)|센터장|소장|대표이사|대표|교사|교장"
)
_INSTITUTION = re.compile(
    r"(?:대학교|대학원|대학|학부|학과|교실|전공|교육원|연구소|병원|연구원|연구센터|기획소|도서관|고등학교|중학교|초등학교|센터|위원회|협회|재단|칼리지|교육청)$"
)
_POSITION = re.compile(
    r"(?P<org>[가-힣A-Za-z·ㆍ･․ ,()&\-]{3,58}?)\s+(?P<rank>" + _RANK + r")"
    r"(?:\s*[,/]\s*[가-힣]{1,12}(?:박사|석사))?"
)
_CURRENT = re.compile(
    r"현재(?P<org>[가-힣·ㆍ･․]{3,40}?)(?:에서|에)?(?P<rank>" + _RANK + r")"
    r"(?:으로|로)(?:재직(?:중|하|해)|있다|근무(?:중|하))"
)
_BIO = re.compile(r"(?m)^[ \t]*([가-힣]{2,4})\s*[\(（]([^()（）\n]{2,20})[\)）]\s*[:：]")
_MARK = re.compile(r"(?:\d{1,2}\))?\s*(\*{1,4})\s*(.+)")
_BAD = re.compile(r"박사학위|현재|논문|연구의|연구는|연구비|학술대회|후원|지원을|연구를|원고|저자|소속|학위논문|주제어|선정|참고문헌")
_PAREN = re.compile(r"([가-힣]{2,4})\s*[(（]([^()（）]{3,68})[)）](\*{0,3})")


def _valid(text):
    return bool(
        _INSTITUTION.search(text)
        and len(key(text)) >= 4
        and text.count("(") == text.count(")")
        and not _BAD.search(text)
    )


def _appointment(text):
    # Join only layout whitespace for the test. Return the actual printed slice.
    indexes = [i for i, c in enumerate(text) if not c.isspace()]
    flat = "".join(text[i] for i in indexes)
    found = list(_CURRENT.finditer(flat))
    if len(found) != 1:
        return
    m = found[0]
    printed = text[indexes[m.start("org")]:indexes[m.end("org") - 1] + 1]
    org = " ".join(re.sub(r"대학[ \t]*\n[ \t]*교", "대학교", printed).split())
    if not _valid(m["org"]) or re.search("취득|수료|하다|에서|겸직|역임|후에|근무|근무한|졸업|전직|출신", m["org"]):
        return
    return org, m["rank"], " ".join(text[indexes[m.start()]:indexes[m.end() - 1] + 1].split())


def _profiles(meta, pages, units, offer, disabled):
    authors = meta.get("authors") or []
    if not authors or len(authors) > 6 or max(pages) < 4:
        return
    front = pages.get(1, "")
    bios = []
    for pg in sorted(pages)[-3:]:
        text = pages[pg]
        matches = list(_BIO.finditer(text))
        for i, label in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            bios.append((label[1], pg, _appointment(text[label.end():end])))
    names = [v[0] for v in bios]
    if not bios or len(set(names)) != len(names) or len(bios) > 6:
        return
    joined = "".join(names)
    starts = [s for s in front.splitlines()[:13] if "*" in s and key(s) == joined]
    if len(starts) != 1 or not witness(units(1), names):
        return
    prior = roster.names(authors)
    if prior != names:
        if (
            "signed_biographies" in disabled
            or any(roster.romans(authors))
            or any(a.get("affiliation") for a in authors)
            or len(names) < 2 or not set(prior) < set(names)
            or [n for n in names if n in prior] != prior
        ):
            return
        last = max(pages)
        rows = pages[last].strip().splitlines()[:12]
        parallel = []
        for row in rows:
            roman = [n.strip() for n in row.split("&")]
            if len(roman) == len(names) and all(roster.roman_fit(n) for n in roman):
                parallel.append(roman)
        if len(parallel) != 1 or not witness(units(last), parallel[0]):
            return
        en = parallel[0]
        if len(witness(units(1), names)) < 2 or len(witness(units(last), en)) < 2:
            return
        evidence = dict(pages=sorted({1, last, *(pg for _, pg, _ in bios)}), byline=starts[0], names=names,
                        english=dict(page=last, names=en), signatures=[(name, pg) for name, pg, _ in bios])
        result = []
        for name, latin in zip(names, en):
            if name in prior:
                row = copy.deepcopy(authors[prior.index(name)])
                row["roman"] = latin
                row.setdefault("evidence", {})["printed_name_en"] = {"page": last, "name": latin}
            else:
                row = roster.make_person(name, latin, starts[0], "signed_biographies", enpage=last)
                row.update(source=VERSION, confidence={"source": VERSION, "level": "low"})
            result.append(row)
        offer("signed_biographies", "authors", result, 1, evidence)
    if (
        "current_appointment" in disabled
        or meta.get("affiliations")
        or any(a.get("affiliation") for a in authors)
        or not all(v for _, _, v in bios)
    ):
        return
    detail = []
    for name, pg, (org, rank, phrase) in bios:
        channels = witness(units(pg), [name, org])
        if len(channels) < 2:
            return
        detail.append(dict(name=name, page=pg, organization=org, rank=rank, line=phrase, channels=channels))
    organizations = list(dict.fromkeys(e["organization"] for e in detail))
    proof = dict(pages=sorted({1, *(e["page"] for e in detail)}), byline=starts[0], appointments=detail)
    offer("current_appointment", "affiliations", organizations, detail[0]["page"], proof)


def _signed(meta, page, units, offer):
    authors = meta.get("authors") or []
    if len(authors) != 1 or authors[0].get("affiliation"):
        return
    name = authors[0].get("name") or ""
    if not re.fullmatch("[가-힣]{2,4}", name):
        return
    lines = [s.strip() for s in page.splitlines() if s.strip()]
    bylines = []
    for i, row in enumerate(lines[:25]):
        m = re.fullmatch(r"(?:\d+\))?\s*([가-힣 ]{2,9})\s*(\*{1,4})(?:\d+\))?", row)
        if m and key(m[1]) == name:
            bylines.append((i, m[2]))
    if len(bylines) != 1:
        return
    idx, mark = bylines[0]
    candidates = []
    for line in lines[idx + 1:]:
        star = _MARK.fullmatch(line)
        if not star or star[1] != mark or _BAD.search(line):
            continue
        content = re.split(r"(?i),\s*(?:e-?mail\s*:|\S+@\S+)", star[2])[0].strip(" .")
        # Only degree-only qualifications can follow an explicit post.
        content = re.sub(r"(?:,\s*[가-힣· ]{2,19}학\s*박사(?:과정)?){1,2}$", "", content)
        parts = [_POSITION.fullmatch(s.strip()) for s in content.split("/")]
        if not all(parts) or len(parts) > 2:
            continue
        names = [m["org"].strip(" ,") for m in parts]
        if not all(_valid(o) for o in names):
            continue
        candidates.append((line, names, [m["rank"] for m in parts]))
    if len(candidates) != 1:
        return
    line, named, ranks = candidates[0]
    existing = meta.get("affiliations") or []
    if list(map(key, named)) == list(map(key, existing)):
        return
    consistent = all(any(key(x).startswith(key(o)) or key(o).startswith(key(x)) for o in named) for x in existing)
    if existing and not consistent:
        contents = lines[idx + 1:lines.index(line)]
        if not contents or key(contents[0]) != "목차":
            return
        entries = {key(s) for s in contents[1:] if re.match(r"^[-–•·]\s+", s)}
        if not all(key(item) in entries for item in existing):
            return
    if any(
        key(x).startswith(key(o)) and len(key(x)) > len(key(o)) and key(x) not in key(line)
        for o in named for x in existing
    ):
        return
    channels = witness(units(1), named)
    if len(channels) < 2:
        return
    offer("signed_rank_note", "affiliations", named, 1,
          dict(byline=lines[idx], note=line, ranks=ranks, channels=channels))


def _repeated(meta, page, units, offer):
    old = meta.get("authors") or []
    if not old or any(a.get("affiliation") for a in old):
        return
    rows = [r.strip() for r in page.splitlines() if r.strip()]
    contact = re.search(r"(?im)^[†‡]\s*교신저자\s*\(Corresponding Author\)\s*:\s*([가-힣 ]{2,7})\s*/\s*([^/\n]*)\s*/", page)
    if not contact:
        return
    matches = []
    for i, line in enumerate(rows[:14]):
        if not re.fullmatch(r"[가-힣 †‡]{6,54}[†‡]", line) or i + 2 >= len(rows):
            continue
        names = re.findall(r"([가-힣] [가-힣] [가-힣])", line)
        native = list(map(key, names))
        if not 2 <= len(names) <= 6 or key(line) != "".join(native) or key(contact[1]) not in native:
            continue
        if not set(roster.names(old)) <= set(native):
            continue
        match = re.fullmatch(r"(.+?)(?:\s+\1){" + str(len(names) - 1) + r"}", rows[i + 1])
        if not match or not _valid(match[1]) or key(match[1]) not in key(contact[2]):
            continue
        if not re.search(r"교수|과정|졸업|수료|전공의", rows[i + 2]):
            continue
        matches.append((line, rows[i + 1], match[1]))
    if len(matches) != 1:
        return
    line, group, name = matches[0]
    prior = meta.get("affiliations") or []
    if [key(s) for s in prior] == [key(name)] or any(
        _valid(v) and len(key(v)) > len(key(name)) and key(name) in key(v) for v in prior
    ):
        return
    channels = witness(units(1), [name])
    if len(channels) >= 2:
        offer("repeated_department", "affiliations", [name], 1,
              dict(byline=line, repeated=group, contact=contact[0], channels=channels))


def _parentheses(meta, page, units, offer):
    authors = meta.get("authors") or []
    names = roster.names(authors)
    found = [_PAREN.fullmatch(s.strip()) for s in page.splitlines()[:25]]
    people = [m for m in found if m]
    if not people or [m[1] for m in people] != names:
        return
    entries = [_POSITION.fullmatch(m[2].strip()) for m in people]
    if not all(entries) or not all(_valid(m["org"]) for m in entries):
        return
    result = copy.deepcopy(authors)
    for person, match, row in zip(result, entries, people):
        previous = person.get("affiliation")
        if previous and key(previous) not in (key(match["org"]), key(match[0])):
            return
        if previous and key(previous) != key(match["org"]):
            person["affiliation"] = match["org"]
            person.setdefault("evidence", {})["printed_position"] = dict(page=1, line=row[0], rank=match["rank"])
    new = list(dict.fromkeys(m["org"] for m in entries))
    prior = meta.get("affiliations") or []
    if any(not any(key(v) in key(row[0]) for row in people) for v in prior):
        return
    channels = witness(units(1), names + new)
    if len(channels) < 2:
        return
    proof = dict(lines=[row[0] for row in people], channels=channels)
    if result != authors:
        offer("parenthetic_positions", "authors", result, 1, proof)
    if prior != new:
        offer("parenthetic_positions", "affiliations", new, 1, proof)


def reconcile(meta, pages, units, offer, disabled):
    first = pages.get(1, "")
    if (
        not first or not meta.get("authors") or meta.get("abstain")
        or not all(isinstance(s, str) for s in meta.get("affiliations") or [])
    ):
        return
    if not {"current_appointment", "signed_biographies"} <= set(disabled):
        _profiles(meta, pages, units, offer, disabled)
    if "signed_rank_note" not in disabled:
        _signed(meta, first, units, offer)
    if "repeated_department" not in disabled:
        _repeated(meta, first, units, offer)
    if "parenthetic_positions" not in disabled:
        _parentheses(meta, first, units, offer)
