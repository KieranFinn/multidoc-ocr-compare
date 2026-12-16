"""Late evidence for name and organization columns; do not translate affiliations."""

import copy
import re
import unicodedata

if __package__:
    from . import printed_blocks as pb
    from .printed_sections import clean, key
else:
    import printed_blocks as pb
    from printed_sections import clean, key

VERSION = "printed_rosters_v1"
RULES = (
    "numbered_schools",
    "school_names",
    "side_by_side_names",
    "credential_rows",
    "role_addresses",
    "matching_addresses",
    "starred_units",
    "tail_parentheses",
)
_SPLIT = r"\s*[,·•⋅∙ㆍ・‧․]\s*"
_DOT = r"\s*[·•⋅∙ㆍ・‧․]\s*"
_ORG = re.compile(
    r"대학|학교|교육청|교육원|연구소|연구원|병원|센터|학부|학과|의원|도서관|재단|기업|공사|위원회|협회|기획팀|연구실|부서"
)
_ROLES = re.compile(
    r"(?:\s+|,\s*)(?:박사과정생|석사과정생|석박사통합과정|박사과정\s*수료|석사과정\s*수료|박사수료"
    r"|박사과정|석사과정|박사|석사|정교수|부교수|조교수|겸임교수|교수|초빙교수|강사|객원교수|전임강사"
    r"|학술연구교수|연구교수|산학협력중점교수|교사|교장|선임연구원|연구위원|연구원|센터장|소장|대표이사)$"
)
_ENGLISH_ORG = re.compile(
    r"\b(?:univ(?:ersity)?|school|college|hospital|clinic|institute|center|laboratory|library|"
    r"education|academy|ministry|department|association|office)\b",
    re.IGNORECASE,
)
_NAT = re.compile(r"([가-힣]{2,4})\s*(\*?)([1-9])\)?(\*?)")
_ENG = re.compile(r"([A-Za-z'’.\-]+(?:[ \t]+[A-Za-z'’.\-]+){1,4})\s*(\*?)([1-9])\)?(\*?)")
_KR_ROW = re.compile(r"([가-힣]{2,4})(\*{0,4})\s*\(([^()@]{3,54})\)")
_EN_ROW = re.compile(r"([A-Za-zÀ-ž'’. ,-]{4,50}?)(\*{0,4})\s*\(([^()@]{3,90})\)")


def clean_org(t):
    full = clean(t).strip(" .")
    org = _ROLES.sub("", full).rstrip(", ")
    if (
        3 <= len(org) <= 52
        and _ORG.search(org)
        and not re.search(r"[@|<>★:]|(?:저자|통신|연락처|지원으로|연구비)", org)
    ):
        return org


def make_person(name, roman, source, rule, *, enpage=1, markers=None, org=None):
    who = pb.new_person(name, 1, source)
    who.update(roman=roman or None, markers=markers or [], affiliation=org, source=VERSION)
    who["confidence"] = {"source": VERSION + "_" + rule, "level": "low"}
    who["evidence"]["source"] = rule
    if roman:
        who["evidence"]["printed_name_en"] = {"page": enpage, "name": roman}
    return who


def names(rows):
    return [a.get("name") or "" for a in rows]


def romans(rows):
    return [a.get("roman") or "" for a in rows]


def without_marker(name):
    return re.sub(r"[0-9*)†‡\s]+$", "", unicodedata.normalize("NFKC", name)).strip()


def ordered(existing, native):
    return [key(without_marker(n)) for n in names(existing)] == list(map(key, native))


def roman_fit(lat):
    return (
        2 <= len(lat.replace(",", " ").split()) <= 5
        and not _ENGLISH_ORG.search(lat)
        and not re.search(r"\b(?:for|and|of|with|to|the|on|in|a study|effect|research)\b", lat, re.IGNORECASE)
        and all(c.isalpha() or c in " .,'’-" for c in lat)
    )


def exact_column(old, ordered_names, en, row, pg, rule, offer, proof):
    if not ordered(old, ordered_names) or len(en) != len(old) or len(set(map(key, en))) != len(en):
        return
    if not all(roman_fit(s) for s in en):
        return
    if any(r and key(r) != key(e) for r, e in zip(romans(old), en)):
        return
    if all(romans(old)) and names(old) == ordered_names:
        return
    out = copy.deepcopy(old)
    for item, name, latin in zip(out, ordered_names, en):
        item["name"] = name
        if not item.get("roman"):
            item["roman"] = latin
            item.setdefault("evidence", {})["printed_name_en"] = {"page": pg, "name": latin, "line": row}
    offer(rule, "authors", out, 1, dict(proof, english={"page": pg, "names": en, "row": row}))


def numbered(rows, old, orgs, offer):
    candidates = []
    for i, line in enumerate(rows[:-1]):
        found = [_NAT.fullmatch(s) for s in re.split(_SPLIT, line)]
        if 1 <= len(found) <= 10 and all(found):
            native = [m[1] for m in found]
            if not ordered(old, native) or len(set(native)) != len(native):
                continue
            index = [m[3] for m in found]
            raw = rows[i + 1]
            if raw == "1" and i + 2 < len(rows):
                raw += rows[i + 2]
            parts = re.split(r"\s*[,·•⋅∙ㆍ・‧․]\s*(?=[1-9]\)?)", raw.rstrip(", "))
            org_matches = [re.fullmatch(r"([1-9])\)?\s*([가-힣][가-힣A-Za-z ·]{1,46})", s) for s in parts]
            if not all(org_matches):
                continue
            ids = [m[1] for m in org_matches]
            if ids != [str(j + 1) for j in range(len(ids))] or set(ids) != set(index):
                continue
            units = [m[2].strip() for m in org_matches]
            if not all(_ORG.search(s) and clean_org(s) == s for s in units) or len(units) != len(set(units)):
                continue
            candidates.append((native, index, line, raw, units))
    if len(candidates) != 1:
        return
    native, markers, line, org_line, units = candidates[0]
    proof = {
        "native": native,
        "markers": markers,
        "byline": line,
        "organization_line": org_line,
        "units": units,
        "page": 1,
    }
    # Never replace a more specific affiliation just because another line is shorter.
    bad = re.compile(r"^[¹²³⁴⁵⁶⁷⁸⁹0-9]|[¹²³⁴⁵⁶⁷⁸⁹0-9]\)?[가-힣]|[·∙⋅]|^Institute of ", re.IGNORECASE)
    if (
        orgs != units
        and all(isinstance(v, str) for v in orgs)
        and all(key(v) in key(org_line) or bad.search(v) and not _ORG.search(v) for v in orgs)
        and not any(a.get("affiliation") and a["affiliation"] not in units for a in old)
    ):
        offer("numbered_schools", "affiliations", units, 1, proof)
    choices = []
    for i, latin in enumerate(rows):
        if i + 1 < len(rows) and re.fullmatch(r"[1-9]\)", rows[i + 1]) and latin.endswith("*"):
            latin += rows[i + 1]
        parts = re.split(_SPLIT, latin)
        if len(parts) != len(native):
            continue
        found = [_ENG.fullmatch(t) for t in parts]
        if not all(found) or [m[3] for m in found] != markers:
            continue
        en = [m[1] for m in found]
        if all(pb.family_agrees(n, e) for n, e in zip(native, en)):
            choices.append((en, latin))
    if len(choices) == 1:
        exact_column(old, native, *choices[0], 1, "school_names", offer, proof)


def side_by_side(rows, old, offer):
    for i, s in enumerate(rows[:-1]):
        if not re.fullmatch(r"(?i)[❙│| ]*Abstract[❙│| ]*", rows[i + 1]):
            continue
        found = re.search(r"([가-힣]{2,4}\*+(?:[·⋅∙․]\s*[가-힣]{2,4}\*+)+)\s+([A-Za-z, .·⋅∙․'’\-]+)$", s)
        if not found:
            continue
        parts = re.split(_DOT, found[1])
        native = [item.rstrip("*") for item in parts]
        en = re.split(_DOT, found[2].strip())
        if not len(native) == len(en) == len(old) or len(set(native)) != len(native):
            continue
        if [name.strip() for name in names(old)] == native and all(romans(old)):
            continue
        if not all(roman_fit(e) for e in en):
            continue
        if not (
            [key(n) for n in names(old)] == list(map(key, en))
            or ordered(old, native)
            and all(pb.family_agrees(n, e) for n, e in zip(native, en))
        ):
            continue
        if any(a.get("affiliation") or a.get("role") for a in old):
            continue
        people = [
            make_person(n, e, s, "side_by_side_names", markers=[item[len(n) :]])
            for n, e, item in zip(native, en, parts)
        ]
        offer(
            "side_by_side_names",
            "authors",
            people,
            1,
            {"byline": s, "native": native, "english": {"page": 1, "names": en}, "boundary": rows[i + 1]},
        )
        return


def credential_rows(rows, pages, old, orgs, offer):
    heads = [i for i, v in enumerate(rows[:20]) if re.match(r"<\s*요\s*약\s*>(?:\s+|$)", v)]
    if len(heads) != 1:
        return
    front = []
    for line in reversed(rows[: heads[0]]):
        m = _KR_ROW.fullmatch(line)
        if not m and front and re.search(r"\*\s+(?=[가-힣]{2,4}\s*\()", line):
            m = _KR_ROW.fullmatch(re.split(r"\*\s+(?=[가-힣]{2,4}\s*\()", line)[-1])
        if not m:
            break
        front.insert(0, m)
    if not 2 <= len(front) <= 8:
        return
    native = [m[1] for m in front]
    institutions = [clean_org(m[3]) for m in front]
    if len(set(native)) != len(native) or not all(institutions):
        return
    tails = []
    for pg, body in pages.items():
        if pg <= 2 or not re.search(r"(?im)^Abstract\s*$", body):
            continue
        portion = re.split(r"(?im)^Abstract\s*$", body, maxsplit=1)[1].strip().splitlines()[:14]
        latin = []
        for i, line in enumerate(portion):
            m = _EN_ROW.fullmatch(line.strip())
            if m and roman_fit(m[1].strip()) and _ENGLISH_ORG.search(m[3]):
                latin.append((i, m))
        if not latin:
            for line in portion:
                parts = [s.strip().rstrip("*") for s in re.split(_DOT, line.strip())]
                if len(parts) != len(native) or not all(roman_fit(r) for r in parts):
                    continue
                if not all(re.fullmatch(r"[A-Za-z, .'-]{4,45}", r) for r in parts):
                    continue
                repeated = [n for n, t in pages.items() if n > 1 and key("".join(native)) in key(t[:160])]
                if not repeated and not all(pb.family_agrees(n, e) for n, e in zip(native, parts)):
                    continue
                if len(set(map(key, parts))) == len(parts):
                    tails.append((pg, parts, [line.strip()], repeated))
            continue
        if len(latin) != len(native) or latin[-1][0] - latin[0][0] + 1 != len(native):
            continue
        en = [v[1].strip() for _, v in latin]
        if len(set(map(key, en))) != len(en):
            continue
        repeated = [n for n, t in pages.items() if n > 1 and key("".join(native)) in key(t[:160])]
        if not repeated and not all(pb.family_agrees(n, e) for n, e in zip(native, en)):
            continue
        tails.append((pg, en, [v[0] for _, v in latin], repeated))
    if len(tails) != 1:
        return
    pg, en, lines, repeated = tails[0]
    if any(n and key(n) not in set(map(key, en)) for n in romans(old)):
        return
    if not any(n in native for n in names(old)):
        return
    if any(re.fullmatch(r"[가-힣]{2,4}", n) and n not in native for n in names(old)):
        return
    proof = {
        "native": native,
        "units": institutions,
        "bylines": [m[0] for m in front],
        "english": {"page": pg, "names": en, "lines": lines},
        "headers": repeated,
    }
    # Reconstruct complete rows only from explicit name, institution, role pairs.
    people = []
    for m, e, org in zip(front, en, institutions):
        who = make_person(m[1], e, m[0], "credential_rows", enpage=pg, markers=[m[2]] if m[2] else [], org=org)
        who["role"] = m[3][len(org) :].strip(", ") or None
        people.append(who)
    cleaned = list(dict.fromkeys(institutions))
    if names(old) != native or romans(old) != en or orgs != cleaned:
        offer("credential_rows", "authors", people, 1, proof)
        offer("credential_rows", "affiliations", cleaned, 1, proof)


def byline_notes(rows, old, orgs, pages, offer):
    native = [without_marker(s) for s in names(old)]
    if (
        not native
        or not all(re.fullmatch(r"[가-힣]{2,4}", s) for s in native)
        or len(native) != len(set(native))
    ):
        return
    text = "\n".join(rows)
    marked = re.compile(r"([가-힣]{2,4})\s*(\d\))")
    hits = []
    for ln in rows[:20]:
        matches = list(marked.finditer(ln))
        if (
            matches
            and [x[1] for x in matches] == native
            and not re.sub(r"[\s·•⋅∙ㆍ・‧․,]", "", marked.sub("", ln))
        ):
            hits.append((ln, [m[2] for m in matches]))
    if len(hits) != 1 or not re.search(r"<\s*초\s*록\s*>", text):
        return
    printed, indices = hits[0]
    if len(set(indices)) != len(indices):
        return
    addresses = []
    for idx in indices:
        parts = list(
            re.finditer(
                r"(?<!\d)" + re.escape(idx) + r"\s*(?:제\s*1저자|주저자|교신저자|공동저자)\s*[:,]\s*"
                r"([^@\n]{3,70}?)(?:\s*,\s*(?:e-?mail|이메일)\s*[:：]?\s*|\s+\()([A-Za-z0-9_.+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]+)",
                text,
                re.IGNORECASE,
            )
        )
        if len(parts) != 1:
            return
        addresses.append(parts[0])
    units = [clean_org(m[1]) for m in addresses]
    proof = {"native": native, "byline": printed, "indices": indices, "footnotes": [m[0] for m in addresses]}
    if (
        all(units)
        and not any(a.get("affiliation") for a in old)
        and all(
            isinstance(org, str)
            and (org in units or org in rows[-2:] or any(key(org) in key(m[1]) for m in addresses))
            for org in orgs
        )
    ):
        offer("role_addresses", "affiliations", list(dict.fromkeys(units)), 1, dict(proof, units=units))
    mails = [m[2].casefold() for m in addresses]
    if len(set(mails)) != len(mails):
        return
    for pg, body in pages.items():
        if pg < 3 or not all(body.casefold().count(m) == 1 for m in mails):
            continue
        if [body.casefold().index(m) for m in mails] != sorted(body.casefold().index(m) for m in mails):
            continue
        match = re.search(r"(?m)^([^\n]{4,240})\n\s*<\s*Abstract\s*>", body)
        if not match:
            continue
        pieces = re.split(_DOT, match[1].strip())
        en = [re.fullmatch(r"([A-Za-z ,.'’\-]+?)\s*(\d{1,2})\)", s) for s in pieces]
        if not all(en) or len(en) != len(native) or len({m[2] for m in en}) != len(en):
            continue
        en_names = [m[1].strip() for m in en]
        notes = re.findall(
            r"(?im)^(\d{1,2})\)\s*((?:(?!^\d+\))[\s\S]){1,280}?@[a-zA-Z0-9.\-]+\.[a-zA-Z]+)", body
        )
        if not all(any(num == m[2] and mail in s.casefold() for num, s in notes) for m, mail in zip(en, mails)):
            continue
        exact_column(
            old,
            native,
            en_names,
            match[1],
            pg,
            "matching_addresses",
            offer,
            dict(proof, paired_mails=len(mails)),
        )
        break


def starred(rows, old, orgs, offer):
    native = names(old)
    if not native or any(not re.fullmatch(r"[가-힣]{2,4}", n) for n in native):
        return
    text = "\n".join(rows)
    choices = []
    for s in rows[:20]:
        matches = re.findall(r"([가-힣]{2,4})[ \t]*(\*{1,6})(?!\*)", s)
        if matches and [n for n, _ in matches] == native:
            choices.append((s, [m for _, m in matches]))
    if len(choices) != 1 or any(a.get("affiliation") for a in old):
        return
    line, marks = choices[0]
    if len(set(marks)) != len(native):
        return
    units = []
    labels = []
    for mark in marks:
        body = r"([가-힣A-Za-z ·]{2,49}?)"
        boundary = r"(?:\s*\((?:주저자|교신저자|제1저자|공동저자|공저자|단독저자)(?::[^)\n]+)?\))?"
        found = list(
            re.finditer(
                r"(?m)(?:^|[|\s])" + re.escape(mark) + r"[ \t]*" + body + boundary + r"[ .]*(?=\||$)", text
            )
        )
        if len(found) != 1:
            return
        m = found[0]
        org = clean_org(m[1])
        if not org or org == m[1].strip() or not re.search(r"대학|학교|연구소|연구원", org):
            return
        units.append(org)
        labels.append(m[0].strip())
    if any(not isinstance(v, str) for v in orgs):
        return
    # A printed departmental or campus qualifier cannot be dropped.
    if not all(
        any(key(v) in key(t) or key(unit) in key(v) for t, unit in zip(labels, units))
        or bool(re.search("저자|교수|박사|석사|제1자|교신자", v))
        for v in orgs
    ):
        return
    clean_list = list(dict.fromkeys(units))
    if orgs != clean_list:
        offer(
            "starred_units",
            "affiliations",
            clean_list,
            1,
            {"byline": line, "markers": marks, "notes": labels, "units": units},
        )


def tail_parentheses(pages, old, offer):
    if not old or any(romans(old)) or len(old) > 7:
        return
    native = names(old)
    if not all(re.fullmatch(r"[가-힣]{2,4}", n) for n in native):
        return
    found = []
    for pg, text in pages.items():
        if pg < 3:
            continue
        label = re.search(r"(?im)^[ \t]*[\[<]\s*Abstract\s*[\]>]", text)
        if not label:
            continue
        for line in text[label.end() :].strip().splitlines()[:9]:
            parts = re.split(_DOT, line.strip())
            if len(parts) != len(native):
                continue
            en = [_EN_ROW.fullmatch(part.strip()) for part in parts]
            if not all(en) or not all(_ENGLISH_ORG.search(m[3]) for m in en):
                continue
            if not all(pb.family_agrees(n, m[1]) for n, m in zip(native, en)) and not (
                len(native) == 1
                and key(native[0]) in key(text[: label.start()])
                and re.search(r"\d+\s*\)", pages[1][:420])
            ):
                continue
            if key("".join(native)) not in key(pages.get(1, "")[:850]):
                continue
            found.append(([m[1].strip() for m in en], line, pg))
    if len(found) == 1:
        exact_column(old, native, *found[0], "tail_parentheses", offer, {"native": native, "page": 1})


def reconcile(meta, pages, units, offer, disabled):
    old = meta.get("authors") or []
    if meta.get("abstain") or not old or not all(isinstance(a, dict) for a in old):
        return
    if any(a.get("source") in {"publisher_registry", "odps_manual", "web_record"} for a in old):
        return
    orgs = meta.get("affiliations") or []
    rows = [
        clean(t).translate(str.maketrans("¹²³⁴⁵⁶⁷⁸⁹", "123456789"))
        for t in pages.get(1, "").splitlines()
        if t.strip()
    ]
    if not rows:
        return
    numbered(rows, old, orgs, offer)
    side_by_side(rows, old, offer)
    credential_rows(rows, pages, old, orgs, offer)
    byline_notes(rows, old, orgs, pages, offer)
    starred(rows, old, orgs, offer)
    tail_parentheses(pages, old, offer)
