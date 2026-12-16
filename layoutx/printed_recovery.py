"""Recover abstained rosters only with independently bounded spelling and order.

This layer cannot override an edited, partly populated, or unreasoned abstention.
It proposes the byline as one unit. The writer keeps all evidence for both
languages, even when the primary affiliation is printed in the local language.
"""

import re

if __package__:
    from . import printed_rosters as pr
    from .printed_sections import clean, key, signals
else:
    import printed_rosters as pr
    from printed_sections import clean, key, signals

VERSION = "printed_recovery_v1"
RULES = (
    "translated_single_byline",
    "running_shared_byline",
    "numbered_dual_byline",
    "contact_clinical_byline",
    "author_note_byline",
    "cjk_parallel_byline",
)
_HAN = re.compile(r"[\u3400-\u9fff]")
_DISC = re.compile(r"^(?:<|〈)\s*(?:한글초록|논문요약|국문초록)\s*(?:>|〉)$")
_TAIL_ROW = re.compile(r"^\(([가-힣a-zA-Z &·]{3,44})\)$")
_EN_AFF = re.compile(
    r"^[A-Z][A-Za-z &.'’-]{2,65}\b(?:University|College|Foundation|Institute)(?: of [A-Z][a-z]+)?$"
)
_LATIN = re.compile(r"^[A-Z][A-Za-zÀ-ž.’'-]*(?: [A-Z][A-Za-zÀ-ž.’'-]*){1,4}$")


def seq(page):
    return [clean(t) for t in page.splitlines() if t.strip()]


def witness(records, strings):
    targets = [key(s) for s in strings]
    if not all(targets):
        return {}
    out = {}
    for ch, parts in signals(records).items():
        full = "".join(key(t) for _, t in parts)
        if all(s in full for s in targets):
            offset = 0
            spans = [(full.index(s), full.index(s) + len(s)) for s in targets]
            ids = []
            for uid, t in parts:
                stop = offset + len(key(t))
                if any(start < stop and end > offset for start, end in spans) and uid:
                    ids.append(uid)
                offset = stop
            out[ch] = ids
    return out


def person(native, roman, source, rule, *, local=1, latin=1, marker=None):
    item = pr.make_person(native, roman, source, rule, enpage=latin, markers=[marker] if marker else [])
    item["page"] = local
    item["source"] = VERSION
    item["confidence"]["source"] = VERSION + "_" + rule
    item["evidence"]["page"] = local
    item["evidence"]["printed_name"]["page"] = local
    return item


def headers(pages):
    rows = []
    for n, t in sorted(pages.items()):
        if n <= 1:
            continue
        for line in seq(t)[:2]:
            if m := re.fullmatch(r".{8,96}▫\s*(.+?)\s+\d{1,4}", line):
                rows.append((n, m[1]))
    if rows and len({key(s) for _, s in rows}) == 1:
        return rows
    return []


def reverse(front, pages, units):
    hs = headers(pages)
    if not hs:
        return
    rows = seq(pages[max(pages)])
    ts = [i for i, s in enumerate(rows[:4]) if _DISC.fullmatch(s)]
    labels = [i for i, s in enumerate(front[:10]) if s.lower() == "abstract"]
    if len(ts) != 1 or len(labels) != 1 or labels[0] < 2:
        return
    start = ts[0]
    who = [
        (i, s, m[1])
        for i, s in enumerate(rows[:-1])
        if start + 1 < i < start + 7
        and re.fullmatch(r"[가-힣]{2,4}", s)
        and (m := _TAIL_ROW.fullmatch(rows[i + 1]))
    ]
    if len(who) != 1:
        return
    idx, native, org = who[0]
    if (
        not pr.clean_org(org)
        or idx + 2 >= len(rows)
        or len(rows[idx + 2]) < 20
        or not re.search(r"[가-힣]", rows[idx + 2])
    ):
        return
    before = front[labels[0] - 1]
    row = before.rsplit("*", 1)[-1].strip()
    author = hs[0][1]
    en = author
    if not row.startswith(en + " "):
        # A shortened running head is never itself the name. Accept one
        # visibly truncated last token only with a full marked front row and
        # a repeated, independent short header on a different leaf.
        if len(hs) < 2 or "*" not in before or not re.search(r" [A-Z]$", author) or not row.startswith(author):
            return
        matched = re.match(re.escape(author) + r"[a-z]{1,6}(?= )", row)
        if not matched:
            return
        en = matched[0]
    inst = row[len(en) :].strip()
    if not (_LATIN.fullmatch(en) and pr.roman_fit(en) and _EN_AFF.fullmatch(inst)):
        return
    p = max(pages)
    english = witness(units(1), [en, inst])
    local = witness(units(p), [native, org])
    if len(english) < 2 or len(local) < 2:
        return
    item = person(native, en, rows[idx], RULES[0], local=p)
    proof = {
        "pages": [1, p],
        "headers": [{"page": a, "text": b} for a, b in hs],
        "byline": row,
        "english": {"page": 1, "names": [en], "organization": inst, "channels": english},
        "native": [native],
        "native_page": p,
        "organization": org,
        "channels": local,
        "local_title": clean(" ".join(rows[start + 1 : idx])),
    }
    return [item], [org], proof


def shared(front, pages, units):
    labels = [i for i, s in enumerate(front[:18]) if s.lower() == "abstract"]
    if len(labels) != 1 or labels[0] < 2:
        return
    row = front[labels[0] - 1]
    joined = re.fullmatch(r"([A-Za-z ,.'-]+)\s*\(([^()]+?University),\s*Professor\)\*+", row)
    if not joined:
        return
    people = [s.strip() for s in joined[1].split(",")]
    if not 2 <= len(people) <= 5 or not all(_LATIN.fullmatch(s) and pr.roman_fit(s) for s in people):
        return
    repeated = [
        (n, seq(t)[0])
        for n, t in pages.items()
        if n > 1 and seq(t) and key(seq(t)[0].split(" / ")[0]) == key(joined[1]) and " / " in seq(t)[0]
    ]
    proof = witness(units(1), people + [joined[2]])
    if len(repeated) < 2 or len(proof) < 2:
        return
    return (
        [person(s, s, row, RULES[1]) for s in people],
        [joined[2]],
        {"byline": row, "headers": [{"page": n, "text": s[:160]} for n, s in repeated], "channels": proof},
    )


def indexed(front, pages, units):
    if len(pages) < 2:
        return
    matches = [i for i, s in enumerate(front) if s.startswith("1)Department of ")]
    if len(matches) != 1 or matches[0] < 4:
        return
    i = matches[0]
    if i + 1 >= len(front) or not front[i + 1].startswith("2)Department of "):
        return
    a, marker, b, last = front[i - 4 : i]
    if marker != "1)" or last != "2)†" or not all(_LATIN.fullmatch(s) and pr.roman_fit(s) for s in (a, b)):
        return
    addr = [
        re.fullmatch(
            r"\d\)(Department of .+?, [A-Za-z -]+ University), (?:M\.A\.|Ph\.D\.|[A-Za-z ]*Professor)", s
        )
        for s in front[i : i + 2]
    ]
    if not all(addr):
        return
    p = max(pages)
    candidates = []
    for s in seq(pages[p])[:14]:
        m = re.fullmatch(r"([가-힣] [가-힣] [가-힣]) ([가-힣] [가-힣] [가-힣])†", s)
        if m and all(pr.pb.family_agrees(key(n), e) for n, e in zip(m.groups(), (a, b))):
            candidates.append([key(n) for n in m.groups()])
    if len(candidates) != 1:
        return
    native = candidates[0]
    first = witness(units(1), [a, b])
    other = witness(units(p), native)
    if len(first) < 2 or len(other) < 2:
        return
    return (
        [person(n, e, n, RULES[2], local=p, marker=str(j)) for j, (n, e) in enumerate(zip(native, (a, b)), 1)],
        [x[1] for x in addr],
        {
            "pages": [1, p],
            "byline": front[i - 4 : i],
            "organizations": front[i : i + 2],
            "native": native,
            "channels": other,
            "english": {"page": 1, "names": [a, b], "channels": first},
        },
    )


def clinical(front, pages, units):
    if not any(re.match(r"(?i)^(?:case report|original article)\b", s) for s in front[:8]):
        return
    correspondents = [
        m[1].strip()
        for s in front
        if (m := re.fullmatch(r"([A-Za-z .'-]+)\s+\(ORCID \d{4}-\d{4}-\d{4}-[\dX]{4}\)", s))
    ]
    if len(correspondents) != 1:
        return
    found = []
    for i, s in enumerate(front):
        if i < 2 or not s.startswith("Department of "):
            continue
        parts = front[i - 1].split(", ")
        if not 2 <= len(parts) <= 12:
            continue
        people = [re.sub(r"1$", "", n) for n in parts]
        if (
            not all(_LATIN.fullmatch(x) and pr.roman_fit(x) for x in people)
            or correspondents[0] not in people
            or len(set(people)) != len(people)
        ):
            continue
        if not all(x == y or x == y + "1" for x, y in zip(parts, people)):
            continue
        if "University" not in s and "Hospital" not in s:
            continue
        if (
            parts == people
            and re.search(r", (?:Republic of )?[A-Z][a-z]+$", s)
            and "Hospital" in s
            and not s.endswith("University")
        ):
            orgs = [s]
            text = s
        elif parts != people and len(front) >= i + 3 and not s.endswith("."):
            text = " ".join(front[i : i + 3])
            orgs = text.split("; 1")
            if (
                len(orgs) != 2
                or not orgs[1].startswith("Department of ")
                or not all(re.search(r"University|Hospital", a) for a in orgs)
                or not re.fullmatch(r"[A-Za-z .,/;-]+", orgs[1])
                or text.endswith(".")
            ):
                continue
        else:
            continue
        channels = witness(units(1), people)
        if len(channels) < 2:
            continue
        result = [
            person(n, n, front[i - 1], RULES[3], marker=("1" if m != n else None))
            for n, m in zip(people, parts)
        ]
        found.append(
            (
                result,
                orgs,
                {
                    "byline": front[i - 1],
                    "channels": channels,
                    "organizations": text,
                    "corresponding": correspondents[0],
                    "organization_indices": [int(a != b) for a, b in zip(people, parts)],
                },
            )
        )
    if len(found) == 1:
        return found[0]


def notes(front, pages, units):
    title = " ".join(front[:14])
    m = re.search(
        r"(?<!\d)1\s+((?:[A-Z][A-Za-z.'-]*(?:\s+[A-Z][A-Za-z.'-]*){1,4},\s+){2,8}&\s+"
        r"[A-Z][A-Za-z.'-]*(?:\s+[A-Z][A-Za-z.'-]*){1,4})2\b",
        title,
    )
    if not m:
        return
    people = m[1].replace("& ", "").split(", ")
    if not all(_LATIN.fullmatch(s) and pr.roman_fit(s) for s in people):
        return
    block = clean(" ".join(front[9:40]))
    pattern = ".*?".join(re.escape(n) for n in people)
    notes = re.search(r"\b2 " + pattern + r".{10,200}?\(email:\s*[\w+.-]+@[\w.-]+\)", block)
    if not notes or notes[0].count("(email:") != len(people):
        return
    inst = re.findall(r"([A-Z][a-z]+(?: [A-Z][a-z]+)? University)\s*\(email:", notes[0])
    if len(inst) != len(people) or len(set(inst)) != 1:
        return
    channels = witness(units(1), people)
    if len(channels) >= 2:
        return (
            [person(s, s, m[1], RULES[4]) for s in people],
            [inst[0]],
            {
                "byline": m[1],
                "channels": channels,
                "notes": [{"name": n, "organization": a} for n, a in zip(people, inst)],
            },
        )


def cjk(front, pages, units):
    if not headers(pages) or not any(s == "内容提要" for s in front[:7]):
        return
    i = front.index("内容提要")
    if i < 2:
        return
    raw = front[i - 1]
    name = re.fullmatch(r"([\u3400-\u9fff] [\u3400-\u9fff]{1,2}) ([\u3400-\u9fff]{2,10}大学)", raw)
    if not name or key(headers(pages)[0][1]) != key(name[1]):
        return
    p = max(pages)
    tail = seq(pages[p])
    en = [
        (s, tail[j + 1])
        for j, s in enumerate(tail[:9])
        if j + 1 < len(tail) and _LATIN.fullmatch(s) and re.fullmatch(r"\([A-Za-z -]+University\)", tail[j + 1])
    ]
    if len(en) != 1 or "<Abstract>" not in tail or not pr.roman_fit(en[0][0]):
        return
    channels = witness(units(1), [name[1], name[2]])
    other = witness(units(p), list(en[0]))
    if not channels or len(other) < 2:
        return
    return (
        [person(key(name[1]), en[0][0], raw, RULES[5], latin=p)],
        [name[2]],
        {
            "pages": [1, p],
            "byline": raw,
            "channels": channels,
            "headers": [{"page": a, "text": b} for a, b in headers(pages)],
            "english": {"page": p, "names": [en[0][0]], "organization": en[0][1], "channels": other},
        },
    )


def reconcile(meta, pages, units, offer, disabled):
    if (
        meta.get("authors")
        or meta.get("abstain") is not True
        or meta.get("abstain_reason") != "no_author_evidence"
        or not pages.get(1)
        or not units
    ):
        return
    front = seq(pages[1])
    candidates = []
    for rule, parser in zip(RULES, (reverse, shared, indexed, clinical, notes, cjk)):
        if rule not in disabled and (result := parser(front, pages, units)):
            candidates.append((rule, result))
    if len(candidates) != 1:
        return
    rule, (authors, orgs, proof) = candidates[0]
    proof["previous_abstention"] = "no_author_evidence"
    proof["printed_names"] = [a["name"] for a in authors]
    offer(rule, "authors", authors, authors[0]["page"], proof)
    if meta.get("authors") != authors:
        return
    previous = meta.get("affiliations") or []
    if previous == orgs:
        return
    if rule == RULES[0] and not all(isinstance(x, str) and key(x) in key(proof["byline"]) for x in previous):
        # An author may be attached to the first institution while other
        # complete departments are printed independently in a footnote.
        english = proof["english"]["organization"]
        if not all(isinstance(x, str) and key(x) in key(pages[1]) for x in previous):
            return
        if not any(key(x) == key(proof["byline"]) for x in previous):
            return
        kept = list(dict.fromkeys(english if key(x) == key(proof["byline"]) else x for x in previous))
        if not all(key(x) in key(pages[1]) for x in kept) or len(witness(units(1), kept)) < 2:
            return
        offer(
            rule, "affiliations", kept, 1, dict(proof, units=kept, department_channels=witness(units(1), kept))
        )
        return
    if rule == RULES[4] and not all(
        isinstance(x, str) and re.search(r"(?i)review|©|academy", x) for x in previous
    ):
        return
    offer(rule, "affiliations", orgs, authors[0]["page"] if rule == RULES[0] else 1, dict(proof, units=orgs))
