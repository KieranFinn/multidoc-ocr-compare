"""Separate the article title from cover labels, running heads and bylines."""

import copy
import re

if __package__:
    from . import printed_notes, printed_pairs, printed_recovery, printed_rosters
    from .printed_headings import acceptable, gather
    from .printed_sections import clean, key
else:
    import printed_notes
    import printed_pairs
    import printed_recovery
    import printed_rosters
    from printed_headings import acceptable, gather
    from printed_sections import clean, key


VERSION = "printed_fronts_v1"
RULES = (
    "serial_in_title",
    "numbered_title_row",
    "starred_title_row",
    "heading_pointer",
    "cover_headings",
    "cover_parallel_names",
    "cover_note_units",
)

_REVIEW = {"web_record", "publisher_registry", "odps_manual"}
_ORG = re.compile(r"(?i)\b(?:university|department|college|institute|foundation)\b")
_COVER = re.compile(r"^(\d{2})\s+(기획논문|일반논문|특집논문)\s+")
_RUN = re.compile(r"^\d{1,4}\s+([^|]{9,126}?)\s*\|\s*([가-힣·․∙ ]+)$")
_DOTS = re.compile(r"\s*[·․∙]\s*")


def serial(front, pages, units, title, old):
    """Do not infer a subtitle from a (possibly shortened) running title."""
    if key(old) not in {key(row) for row in front.splitlines()[:4]} or not re.search(
        r"(?i)\b(?:journal|review|proceedings|transactions)\b", old
    ):
        return
    pair = printed_notes.parse(front, pages, units)
    if not pair:
        return
    byline = pair[-1]["byline"]
    before = front.split("❙")[0]
    row = clean(before)
    if not row.endswith(byline):
        return
    before = row[: -len(byline)].rstrip()
    heads = {}
    for p, t in sorted(pages.items()):
        if p > 1 and t.strip():
            head = t.splitlines()[0].strip()
            if acceptable(head) == "title_en" and head in before and len(key(head)) >= 32:
                ahead, _, rest = before.rpartition(head)
                if (
                    not key(ahead).endswith(key(title))
                    or not key(title)
                    or rest.strip()
                    and not rest.strip().startswith(("-", "–", "—"))
                ):
                    continue
                exact = head + rest
                if acceptable(exact) == "title_en":
                    heads.setdefault(exact, []).append({"page": p, "text": head})
    if len(heads) == 1:
        exact, rows = next(iter(heads.items()))
        return exact, {
            "byline": byline,
            "headers": rows,
            "label": old,
            "pages": [1] + [r["page"] for r in rows],
        }


def numbered(front, old):
    if not re.search(r"\d\s*(?:\}\s*\$)?\s*,", old):
        return
    lines = printed_recovery.seq(front)[:30]
    hits = []
    for i, row in enumerate(lines):
        parsed = printed_pairs.shape(row, True)
        if not parsed or len(parsed[0]) < 2 or not all(parsed[1]):
            continue
        for j in range(max(0, i - 5), i):
            body = " ".join(lines[j:i])
            rest = key(old)[len(key(body)) :]
            if (
                acceptable(body) == "title_en"
                and key(old).startswith(key(body))
                and key(row).startswith(rest)
                and rest.startswith(key(parsed[0][0]) + parsed[1][0])
            ):
                hits.append((body, {"byline": row, "numbered_names": parsed[0], "markers": parsed[1]}))
    if len(hits) == 1:
        return hits[0]


def starred(front, pages, units, primary, old):
    if key(primary) != key(old) or not _ORG.search(old):
        return
    lines = printed_recovery.seq(front)
    checked = printed_recovery.reverse(lines, pages, units)
    if not checked:
        return
    proof = checked[-1]
    who = proof["byline"]
    end = lines.index(next(t for t in lines if t.lower() == "abstract"))
    text = " ".join(lines[:end])
    if not text.endswith("* " + who) or not key(old).endswith(key(who)):
        return
    title = old[: -len(who)].rstrip(" *")
    if key(title) + key(who) == key(old) and key(text).endswith(key(old)) and acceptable(title) == "title_en":
        return title, proof


def pointer(front, records, primary, old, authors):
    """Require a whole heading block and identify the extra text positively."""
    if not old:
        return
    found = {}
    for block in records[:9]:
        if block.get("type") not in ("Title", "Section-header"):
            continue
        for heading, _ in gather(block):
            if (
                acceptable(heading) != "title_en"
                or len(key(heading)) < 30
                or key(heading) not in key(front)
                or key(heading) == key(old)
            ):
                continue
            extra = key(old)[len(key(heading)) :]
            proof = {"unit": block.get("uid"), "heading": heading}
            if (
                key(primary) == key(heading)
                and re.match(r"(?i)^Purpose\s*:", old)
                and key(old) in key(front)
                and re.search(r"(?i)\bMethods\s*:", front)
            ):
                proof["abstract_lead"] = old
            elif not key(old).startswith(key(heading)) or len(extra) < 6:
                continue
            elif (
                key(primary) == key(heading)
                and authors
                and authors[0].get("name")
                and extra.startswith(key(authors[0].get("name")))
                and any(key(row) == extra and re.search(r"\d\s*,", row) for row in front.splitlines())
            ):
                proof["byline"] = next(row for row in front.splitlines() if key(row) == extra)
            elif (
                front.strip().startswith("CORRECTION")
                and "doi" in extra
                and key(heading) + extra in key(front)
                and re.search(r"\d{4};\s*\d+:", old)
            ):
                proof["citation"] = old[len(heading) :]
            elif len(authors) == 1 and authors[0].get("name"):
                marked = [
                    row
                    for row in front.splitlines()
                    if "*" in row and _ORG.search(row) and key(row) == key(authors[0]["name"]) + extra
                ]
                if len(marked) != 1 or key(heading) + key(marked[0]) not in key(front):
                    continue
                proof["byline"] = marked[0]
            else:
                continue
            found.setdefault(key(heading), (heading, proof))
    if len(found) == 1:
        return next(iter(found.values()))


def cover(front, pages, units, primary, old, authors, orgs, offer, disabled):
    """Check the issue cover against the complete native running heading."""
    index = _COVER.match(front)
    if not index or not pages.get(3) or not pages.get(2):
        return
    line = pages[3].splitlines()[0].strip()
    header = _RUN.fullmatch(line)
    if not header:
        return
    title = header[1].strip()
    native = [key(t) for t in _DOTS.split(header[2])]
    if (
        not all(re.fullmatch("[가-힣]{2,4}", n) for n in native)
        or len(set(native)) != len(native)
        or len(native) > 4
        or key(title) not in key(front)
        or not all(key(n) in key(front) for n in native)
    ):
        return
    records = units(1)
    local = printed_recovery.witness(records, [title] + native)
    if len(local) < 2:
        return
    rows = printed_recovery.seq(front.replace("\x02", "\n"))
    names = []
    for i, t in enumerate(rows):
        parts = _DOTS.split(t)
        if (
            i < 3
            or len(parts) != len(native)
            or not all(printed_recovery._LATIN.fullmatch(s) and printed_rosters.roman_fit(s) for s in parts)
        ):
            continue
        if not all(printed_rosters.pb.family_agrees(n, s) for n, s in zip(native, parts)):
            continue
        end = i
        start = i
        while start > 2 and not re.search(r"[가-힣\x00-\x1f]", rows[start - 1]) and i - start < 7:
            start -= 1
        english = " ".join(rows[start:end])
        if acceptable(english) != "title_en" or key(english) + key(t) not in key(front):
            continue
        check = printed_recovery.witness(records, [english] + parts)
        if len(check) >= 2:
            names.append((english, t, parts, check))
    if len(names) != 1:
        return
    english, byline, latin, checks = names[0]
    # Restore a closing dash only when an OCR reading has that glyph.
    if (
        " -" in english
        and not english.endswith("-")
        and any(english + "-" in clean(u.get("main_text") or "") for u in records)
    ):
        english += "-"
    # A short running title must not cause us to drop a subtitle. Only
    # trim a signature when the previous full heading is printed on leaf 1.
    ending = re.compile(r"[\s·․∙]*".join(re.escape(c) for c in "".join(native)) + r"$")
    if (
        key(primary).startswith(key(title))
        and key(primary).endswith(key(header[2]))
        and key(primary) != key(title) + key(header[2])
    ):
        expanded = ending.sub("", primary).strip()
        if (
            key(expanded) in key(front)
            and len(printed_recovery.witness(records, [expanded])) >= 2
            and re.search(r"[-–—].+[-–—]$", expanded)
        ):
            title = expanded
    proof = {
        "pages": [1, 3],
        "byline": byline,
        "native": native,
        "sequence": index[1],
        "channels": local,
        "headers": [{"page": 3, "text": line}],
        "english": {"page": 1, "names": latin, "channels": checks, "title": english},
    }
    switched = key(primary) == key(english) and key(old).startswith(key(byline)) and _ORG.search(old)
    if "cover_headings" not in disabled:
        if switched or key(primary) in {index[1] + key(title), key(title) + key(header[2])}:
            offer("cover_headings", "title", title, 1, proof)
        if switched or key(old) == key(english) + key(byline):
            offer("cover_headings", "title_en", english, 1, proof)
    if not authors or any(a.get("source") in _REVIEW for a in authors):
        return
    a_names = [key(a.get("name")) for a in authors]
    rom = [key(n) for n in latin]
    result = None
    if a_names == native and all(not a.get("roman") or key(a["roman"]) == r for a, r in zip(authors, rom)):
        if not all(a.get("roman") for a in authors):
            result = copy.deepcopy(authors)
            for a, name in zip(result, latin):
                if not a.get("roman"):
                    a["roman"] = name
                    a.setdefault("evidence", {})["printed_name_en"] = {"page": 1, "name": name}
    elif (
        len(native) == 1
        and not any(a.get("affiliation") for a in authors)
        and (
            a_names == rom
            or a_names == [index[2]]
            or len(authors) == 2
            and a_names[1:] == rom
            and len(a_names[0]) >= 6
            and a_names[0] in key(english)
        )
        and all(
            not a.get("roman")
            or key(a["roman"]) in rom + [key(english)]
            or key(a["roman"]) == key(a["name"])
            and key(a["name"]) in key(english)
            for a in authors
        )
    ):
        result = [printed_rosters.make_person(native[0], latin[0], byline, "cover_parallel_names")]
    if result and "cover_parallel_names" not in disabled:
        offer("cover_parallel_names", "authors", result, 1, proof)
    if "cover_note_units" in disabled or orgs or any(a.get("affiliation") for a in authors):
        return
    labels = []
    for u in units(2)[:7]:
        parts = (u.get("main_text") or "").strip().splitlines()
        if len(parts) < 2 or key(parts[0]) != key("".join(native)):
            continue
        match = re.fullmatch(
            r"(.{3,44}(?:학과|협동과|연구원|연구소|대학교|위원회))\s+(?:연구교수|교수|박사과정|석사과정|전문\s*위원)(?:\s*·\s*교수)?",
            clean(" ".join(parts[1:])),
        )
        if not match:
            continue
        name = match[1]
        verified = printed_recovery.witness(units(2), [name] + native)
        additional = printed_recovery.witness(records, [name])
        echoed = {}
        if name.endswith("위원회") and len(verified) >= 3 and len(native) == 1:
            for p, t in sorted(pages.items()):
                if p > 3 and key(byline) in key(t[:200]) and re.search(r"(?i)committee\b", t[:200]):
                    echoed = {"secondary_page": p, "secondary_header": t[:200]}
                    break
        if len(verified) >= 2 and (key(name) in key(pages[2]) or len(additional) >= 2 or echoed):
            labels.append(
                (
                    name,
                    dict(
                        proof,
                        pages=[1, 2, 3] + ([echoed["secondary_page"]] if echoed else []),
                        organization_channels=verified,
                        **echoed,
                        front_channels=additional,
                        source_note=parts,
                        units=[name],
                    ),
                )
            )
    if len(labels) == 1:
        org, details = labels[0]
        offer("cover_note_units", "affiliations", [org], 2, details)


def reconcile(meta, pages, units, offer, disabled):
    if not units or not pages.get(1) or all(r in disabled for r in RULES):
        return
    front = pages[1]
    primary = (meta.get("title") or {}).get("value") or ""
    old = (meta.get("title_en") or {}).get("value") or ""
    authors = meta.get("authors") or []
    if not all(isinstance(a, dict) for a in authors):
        return
    if _COVER.match(front):
        cover(front, pages, units, primary, old, authors, meta.get("affiliations"), offer, disabled)
        return
    if not old:
        return
    records = units(1)
    variants = (
        ("serial_in_title", lambda: serial(front, pages, units, primary, old)),
        ("numbered_title_row", lambda: numbered(front, old)),
        ("starred_title_row", lambda: starred(front, pages, units, primary, old)),
        ("heading_pointer", lambda: pointer(front, records, primary, old, authors)),
    )
    candidates = {}
    for rule, read in variants:
        if rule in disabled:
            continue
        result = read()
        if result:
            title, proof = result
            if key(title) == key(old) or key(title) not in key(front):
                continue
            channels = printed_recovery.witness(records, [title])
            if len(channels) >= 2:
                candidates.setdefault(
                    key(title), (rule, title, dict(proof, heading=title, heading_channels=channels))
                )
    if len(candidates) == 1:
        rule, title, proof = next(iter(candidates.values()))
        offer(rule, "title_en", title, 1, proof)
        if rule == "starred_title_row" and key(primary) == key(old):
            offer(rule, "title", title, 1, proof)
