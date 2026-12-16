"""Join parallel native / Roman bylines to starred bilingual affiliation notes."""

import copy
import re

if __package__:
    from . import printed_rosters as pr
    from .printed_recovery import witness
    from .printed_sections import clean, key
else:
    import printed_rosters as pr
    from printed_recovery import witness
    from printed_sections import clean, key

VERSION = "printed_notes_v1"
RULES = ("parallel_running_names", "parallel_address_notes")
_PARALLEL = re.compile(
    r"([가-힣]{2,4}\*{1,5}(?:\s*․\s*[가-힣]{2,4}\*{1,5})*)\s+"
    r"([A-Za-z .'-]+(?:\s*․\s*[A-Za-z .'-]+)*)\s*$"
)
_ROLES = re.compile(
    r"(?:[ ]*(?:부연구위원|선임연구위원|연구위원|수석연구원|책임연구원|선임연구원|부연구원|"
    r"연구교수|초빙교수|명예교수|부교수|정교수|겸임교수|조교수|교수|학생|석박사통합과정|석사과정|"
    r"박사과정\s*수료|박사과정|석사졸업|석사|박사|사무관)|\s+연구원)$"
)
_PLACE = re.compile(r"대학교|대학원|연구원|정보원|교육청|교통부|위원회|연구소|학부|학과|공사|은행")
_BAD = re.compile(r"[\x00\x01\ue000-\uf8ff]|저자|교수\(\s*교신|[:|@]|<sup>|연구임|학과 연구$|연구소 연구$")


def parse(front, pages, units):
    labels = list(re.finditer(r"(?im)^[ \t]*❙\s*abstract\s*❙", front))
    if len(labels) != 1 or not re.search(r"(?i)\be?ISSN\b", front[:320]):
        return
    before = front[: labels[0].start()].strip().splitlines()
    if len(before) < 4:
        return
    row = clean(" ".join(before[-2:]))
    m = _PARALLEL.search(row)
    if not m:
        return
    who = re.findall(r"([가-힣]{2,4})(\*{1,5})", m[1])
    native = [n for n, _ in who]
    markers = [len(stars) for _, stars in who]
    roman = [s.strip() for s in m[2].split("․")]
    if (
        not 1 <= len(native) <= 6
        or len(native) != len(roman)
        or not all(pr.roman_fit(s) for s in roman)
        or len(set(native)) != len(native)
        or len(set(map(key, roman))) != len(native)
        or markers != list(range(markers[0], markers[0] + len(markers)))
    ):
        return
    heads = [
        {"page": p, "text": t.splitlines()[0]}
        for p, t in sorted(pages.items())
        if p > 1 and t.strip() and key(t.splitlines()[0]) == key(m[2])
    ]
    if not heads:
        return
    a, b = witness(units(1), native), witness(units(1), roman)
    if (
        not a
        or not b
        or (
            not all(pr.pb.family_agrees(n, e) for n, e in zip(native, roman))
            and (len(heads) < 2 or min(len(a), len(b)) < 2)
        )
    ):
        return
    proof = {
        "byline": m[0],
        "headers": heads,
        "native": native,
        "markers": markers,
        "channels": a,
        "english": {"page": 1, "names": roman, "channels": b},
    }
    return native, roman, markers, proof


def addresses(front, markers, previous):
    results = []
    for number in markers:
        p = re.compile(r"(?<!\*)\*{" + str(number) + r"}(?!\*)\s*([^*\n|@]{3,95}?)\s*\|\s*[A-Za-z]")
        matches = list(p.finditer(front))
        if len(matches) != 1:
            return
        printed = matches[0][1].strip()
        text = re.sub(r"\(\s*(?:주저자|교신저자|공동저자|공저자|제\s*1저자)\s*\)$", "", printed).strip()
        if joined := re.fullmatch(r"(.+대학교 .+(?:학과|학부)) 교수 및 (.+연구원) 겸무연구원", text):
            # The joint appointment must also occur explicitly in a complete
            # institution row. Preserve both rows in the evidence and list.
            if not any(prev.endswith(joined[2]) and not _BAD.search(prev) for prev in previous):
                return
            local = joined[1]
        else:
            local = _ROLES.sub("", text)
        if (
            _BAD.search(local)
            or not _PLACE.search(local)
            or local == text
            or re.search(r"교수\s*및|겸무|연구원\s+및", local)
        ):
            return
        # Retain an existing legible spacing of a compact printed string.
        same = [s for s in previous if s and not _BAD.search(s) and key(s) == key(local)]
        if same and " " not in local:
            local = same[0]
        results.append((printed, local))
    return results


def reconcile(meta, pages, units, offer, disabled):
    front = pages.get(1, "")
    authors = meta.get("authors") or []
    old = meta.get("affiliations") or []
    if (
        not units
        or not authors
        or meta.get("abstain")
        or not all(isinstance(s, str) for s in old)
        or any(
            not isinstance(a, dict) or a.get("source") in {"publisher_registry", "odps_manual", "web_record"}
            for a in authors
        )
    ):
        return
    reading = parse(front, pages, units)
    if not reading:
        return
    native, en, markers, proof = reading
    aligned = pr.ordered(authors, native)
    marked = addresses(front, markers, old)
    if "parallel_running_names" not in disabled and not all(pr.romans(authors)):
        out = None
        if aligned and all(not a.get("roman") or key(a["roman"]) == key(s) for a, s in zip(authors, en)):
            out = copy.deepcopy(authors)
            for a, s in zip(out, en):
                if not a.get("roman"):
                    a["roman"] = s
                    a.setdefault("evidence", {})["printed_name_en"] = {"page": 1, "name": s}
        elif (
            marked
            and not any(pr.romans(authors))
            and len(proof["channels"]) >= 2
            and (
                all(key(a["name"]) in list(map(key, en)) for a in authors)
                or len(authors) == 1
                and len(native) > 1
                and key(authors[0]["name"]) in key((meta.get("title") or {}).get("value"))
                and bool(authors[0].get("affiliation"))
                and key(authors[0]["affiliation"]) in key(front[:500])
            )
        ):
            out = [
                pr.make_person(n, e, proof["byline"], "parallel_running_names", markers=["*" * j])
                for j, (n, e) in zip(markers, zip(native, en))
            ]
        if out:
            offer("parallel_running_names", "authors", out, 1, proof)
    if "parallel_address_notes" in disabled or not marked:
        return
    if any(a.get("affiliation") for a in meta.get("authors") or []):
        return
    normalized = list(dict.fromkeys(v for _, v in marked))
    if any(
        "겸무연구원" in raw
        and not any(a.endswith(raw.split(" 및 ")[-1].split(" 겸무연구원")[0]) for a in normalized)
        for raw, _ in marked
    ):
        return
    if normalized == old or not all(
        _BAD.search(s) or key(s) in key(front) or any(key(o) in key(s) or key(s) in key(o) for o in normalized)
        for s in old
    ):
        return
    if old and not (
        any(_BAD.search(s) or _ROLES.search(s) for s in old)
        or len(old) < len(normalized)
        or len(old) > len(normalized)
    ):
        return
    confirmed = witness(units(1), normalized)
    if confirmed:
        offer(
            "parallel_address_notes",
            "affiliations",
            normalized,
            1,
            dict(
                proof,
                notes=[k for k, v in marked],
                units=[v for k, v in marked],
                organization_channels=confirmed,
            ),
        )
