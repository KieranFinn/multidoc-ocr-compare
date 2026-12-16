"""Match parallel ordered author rows, affiliation numbers and printed notes."""

import copy
import itertools
import re

if __package__:
    from . import printed_rosters as pr
    from .printed_recovery import headers, witness
    from .printed_sections import clean, key
else:
    import printed_rosters as pr
    from printed_recovery import headers, witness
    from printed_sections import clean, key

VERSION = "printed_pairs_v1"
RULES = ("parallel_name_rows", "parallel_department_rows", "marked_tail_groups", "marked_group_units")
_SEP = re.compile(r"\s*[,·•∙⋅ㆍ・․]\s*")
_DOTS = re.compile(r"\s*[·•∙⋅ㆍ・․]\s*")
_LATIN = re.compile(r"[A-Z][a-zA-ZÀ-ž'’.-]+(?:[, ]+[A-Z][a-zA-ZÀ-ž'’.-]+){1,4}")
_KOREAN = re.compile(r"[가-힣]")
_SUFFIX = r"\s*(\*?)([1-9]?)\)?(\*?)"
_NUMBERED = re.compile(r"([가-힣]{2,4})" + _SUFFIX)
_FOREIGN = re.compile(r"(" + _LATIN.pattern + r")" + _SUFFIX)
_ROLE = re.compile(
    r"\s+(?:박사수료|석사수료|박사과정생?|석사과정생?|석박사통합과정|석박사과정|학부생|대학원생|학생|"
    r"박사|석사|학사과정|연구위원|강사|교사|부교수|조교수|정교수|교수|겸임교수|겸직교수|초빙교수|연구교수|교수대우|"
    r"연구원|수석연구원|선임연구원|책임연구원|대표|대표이사|기관장|팀장|수석부장|이사|소장|원장|센터장)$"
)
_SEP_NUM = re.compile(r"(?:\s*[,·∙⋅ㆍ・]\s*|\s+)(?=[1-9]\)?\s*[가-힣])")
_INST = re.compile(r"대학|학교|연구소|교육청|교육원|연구원|센터|병원|재단|도서관|위원회|사범대학|공사")
_POLLUTED = re.compile(
    r"(?i)<sup>|</sup>|^교신저자|^저자|^Professor,|^Lecturer,|\d\)?\s*[가-힣]|[¹²³⁴⁵⁶⁷⁸⁹]|\x00"
)


def shape(row, english=False):
    match = _FOREIGN if english else _NUMBERED
    if len(row) > 320:
        return
    parts = _SEP.split(row)
    # A marked English name may itself contain a comma. The author
    # separator follows the affiliation marker in that format.
    if english and re.search(r"[A-Za-z]\s*[1-9]\)?\*?\s*,", row):
        parts = re.split(r"(?<=[1-9*)])\s*,\s*", row)
    matches = [match.fullmatch(s) for s in parts]
    if not all(matches) or not 1 <= len(matches) <= 10:
        return
    names = [m[1] for m in matches]
    numbers = [m[3] for m in matches]
    stars = [bool(m[2] or m[4]) for m in matches]
    if len(set(names)) != len(names) or (any(numbers) and not all(numbers)):
        return
    if english and not all(pr.roman_fit(s) for s in names):
        return
    return names, numbers, stars


def trimmed(rows):
    """PDF may put a starred superscript on the next line."""
    out = []
    for i, s in enumerate(rows):
        if not s:
            continue
        if i + 1 < len(rows) and s.endswith("*") and re.match(r"^\d\)(?:\s*[·∙]|$)", rows[i + 1]):
            s += rows[i + 1]
        if "\x02" in s:
            s = s.rsplit("\x02", 1)[-1]
        if re.search(r"\d\)\*\s+[A-Z].*(?:University|College|School)", s):
            s = re.split(r"(?<=\)\*)\s+", s, maxsplit=1)[0]
        out.append((i, s))
    return out


def compatible(old, native):
    if not old:
        return False
    previous = [key(pr.without_marker(s)) for s in pr.names(old)]
    target = list(map(key, native))
    if previous == target:
        return True
    if any(pr.romans(old)):
        return False
    if (
        len(target) == len(previous)
        and len(target) >= 2
        and sum(a == b for a, b in zip(previous, target)) == len(target) - 1
    ):
        return all(
            a == b
            or b.startswith(a)
            and len(a) >= 2
            or a.startswith(b)
            or (a[0:1] == b[0:1] and len(set(previous)) < len(previous) and len(b) == len(a) == 3)
            for a, b in zip(previous, target)
        )
    return len(target) == len(previous) + 1 and any(
        target[:j] + target[j + 1 :] == previous for j in range(len(target))
    )


def updated(old, native, english, pg, rule, proof, marks=None, local_orgs=None):
    if not compatible(old, native) or not all(pr.roman_fit(x) for x in english):
        return
    if len(english) != len(native) or len(set(map(key, english))) != len(native):
        return
    if pr.ordered(old, native):
        result = copy.deepcopy(old)
    else:
        if any(pr.romans(old)):
            return
        if not local_orgs and any(a.get("affiliation") for a in old):
            return
        result = []
        for j, name in enumerate(native):
            same = [a for a in old if key(a.get("name")) == key(name)]
            if len(same) == 1:
                result.append(copy.deepcopy(same[0]))
            else:
                result.append(pr.make_person(name, None, proof["byline"], rule))
    if any(a.get("roman") and key(a["roman"]) != key(e) for a, e in zip(result, english)):
        return
    for j, (a, n, e) in enumerate(zip(result, native, english)):
        a["name"] = n
        if not a.get("roman"):
            a["roman"] = e
            a.setdefault("evidence", {})["printed_name_en"] = {"page": pg, "name": e}
        if marks and not a.get("markers") and marks[j]:
            a["markers"] = [marks[j]]
        if local_orgs and (not a.get("affiliation") or key(a["affiliation"]) != key(local_orgs[j])):
            a["affiliation"] = local_orgs[j]
    if pr.names(result) != pr.names(old) or pr.romans(result) != pr.romans(old):
        return result


def departments(rows, index, nums):
    if not all(nums) or index + 1 >= len(rows):
        return
    i = index + 1
    row = rows[i]
    if row in ("1", "1)") and i + 1 < len(rows):
        row += rows[i + 1]
        i += 1
    while (
        i + 1 < len(rows)
        and i < index + 5
        and (
            re.search(r"(?:[,·∙]\s*|, [1-9]\)?)$", row)
            or re.match(r"^[1-9]\)?\s*[가-힣]", rows[i + 1])
            and not re.match(r"^\d+[.)]\s*(?:서|연구)", rows[i + 1])
        )
    ):
        row += " " + rows[i + 1]
        i += 1
    fields = _SEP_NUM.split(row)
    candidates = [re.fullmatch(r"([1-9])\)?\s*([가-힣][가-힣A-Za-z ()·⋅&.-]{1,68})", f) for f in fields]
    if not all(candidates):
        return
    markers = [m[1] for m in candidates]
    if set(nums) != set(markers) or markers != [str(j + 1) for j in range(len(markers))]:
        return
    named = [m[2].strip(" .") for m in candidates]
    units = [_ROLE.sub("", f) for f in named]
    if not (
        all(len(key(u)) >= 3 and u.count("(") == u.count(")") for u in units)
        and any(_INST.search(u) for u in units)
        and all(_INST.search(u) or _ROLE.search(f) for u, f in zip(units, named))
    ):
        return
    if any(re.search("저자|접수|연구비|논문|지원받|제출|[※:]", u) for u in units):
        return
    return list(dict.fromkeys(units)), row


def parallel(meta, rows, old, orgs, units, offer, disabled):
    if not re.search(r"(?i)abstract\b", "\n".join(rows)) or not old:
        return
    native_rows = []
    foreign_rows = []
    for i, row in trimmed(rows):
        if (nat := shape(row)) and compatible(old, nat[0]):
            native_rows.append((i, row, nat))
        if lat := shape(row, True):
            foreign_rows.append((i, row, lat))
    if len(native_rows) != 1:
        return
    i, line, (native, nums, stars) = native_rows[0]
    other = []
    for j, latin, (names, numbers, marks) in foreign_rows:
        if len(names) != len(native) or abs(j - i) > 14:
            continue
        equal = nums == numbers and (marks == stars or not any(stars) and marks.count(True) == 1)
        if not equal and (len(native) != 1 or not (nums == ["1"] and marks == [True] and not any(numbers))):
            continue
        if not any(nums) and not any(stars):
            continue
        family = [pr.pb.family_agrees(n, e) for n, e in zip(native, names)]
        if not all(family) and (
            not all(nums) or len(set(nums)) != len(nums) or len(native) < 2 or not any(family) or marks != stars
        ):
            continue
        other.append((names, latin))
    if len(other) != 1:
        return
    names, latin = other[0]
    actual = witness(units(1), native)
    foreign = witness(units(1), names)
    if not actual or not foreign or max(len(actual), len(foreign)) < 2:
        return
    if not pr.ordered(old, native) and len(actual) < 2:
        return
    proof = {
        "byline": line,
        "native": native,
        "markers": nums,
        "stars": stars,
        "channels": actual,
        "english": {"page": 1, "names": names, "row": latin, "channels": foreign},
    }
    if "parallel_name_rows" not in disabled:
        result = updated(old, native, names, 1, "parallel_name_rows", proof, nums)
        if result:
            offer("parallel_name_rows", "authors", result, 1, proof)
    if "parallel_department_rows" in disabled or any(a.get("affiliation") for a in old):
        return
    org_match = departments(rows, i, nums)
    if not org_match:
        return
    desired, source = org_match
    if orgs == desired or not all(isinstance(o, str) for o in orgs):
        return
    # Only replace a damaged row, a role attached as part of an organization,
    # or an incomplete set. Do not collapse full departments to a parent.
    clean_current = [re.sub(r"(?i)</?sup>", "", o) for o in orgs]
    contaminated = any(_POLLUTED.search(o) or _ROLE.search(o) for o in orgs)
    full = "".join(key(s) for s in rows)
    if not (contaminated or len(orgs) < len(desired)):
        return
    for o in clean_current:
        if not (key(o) in key(source) or key(o) in full or _POLLUTED.search(o)):
            return
        if (
            _KOREAN.search(o)
            and _INST.search(o)
            and not (key(o) in key(source) or any(key(u) in key(o) for u in desired))
        ):
            return
    verified = witness(units(1), desired)
    if not verified:
        return
    offer(
        "parallel_department_rows",
        "affiliations",
        desired,
        1,
        dict(proof, organization_line=source, units=desired, organization_channels=verified),
    )


def parse_tail(t):
    rows = [clean(s) for s in t.splitlines() if s.strip()]
    anchors = [i for i, s in enumerate(rows[:4]) if re.fullmatch(r"(?i)<\s*abstract\s*>", s)]
    if len(anchors) != 1:
        return
    subset = rows[anchors[0] + 1 : anchors[0] + 17]
    groups = []
    for j, s in enumerate(subset):
        if j < 1 or not re.fullmatch(r"\(?[A-Za-zÀ-ž ,.'&’()-]{2,110}\)(?:\s+[A-Z][A-Za-z .-]+)?", s):
            continue
        if not pr._ENGLISH_ORG.search(s):
            continue
        before = subset[j - 1]
        if ") " in before:
            before = before.rsplit(") ", 1)[-1]
        pieces = _DOTS.split(before)
        if all(_LATIN.fullmatch(k) and pr.roman_fit(k) for k in pieces):
            groups.append((pieces, s.split(")")[0].strip("("), j))
    if not groups or not all(b[2] == a[2] + 2 or b[2] == a[2] + 1 for a, b in itertools.pairwise(groups)):
        return
    return groups


def marked(meta, pages, rows, old, orgs, units, offer, disabled):
    if not old or any(pr.romans(old)):
        return
    h = headers(pages)
    if not h:
        return
    native = _DOTS.split(h[0][1])
    if (
        not 1 <= len(native) <= 6
        or len(set(native)) != len(native)
        or not all(re.fullmatch(r"[가-힣]{2,4}", s) for s in native)
        or not compatible(old, native)
    ):
        return
    stop = [i for i, s in enumerate(rows[:16]) if key(s) == "논문요약"]
    if len(stop) != 1:
        return
    text = " ".join(rows[: stop[0]])
    hits = [list(re.finditer(re.escape(n) + r"\s*\*{1,5}(?!\*)\s*(?:\d\))?", text)) for n in native]
    if not all(len(v) == 1 for v in hits):
        return
    starts = [v[0] for v in hits]
    if [m.start() for m in starts] != sorted(m.start() for m in starts):
        return
    parts = []
    group = []
    org_names = []
    for j, m in enumerate(starts):
        item = text[m.end() : starts[j + 1].start() if j + 1 < len(starts) else None].strip(" ·∙⋅ㆍ")
        group.append(native[j])
        if not item:
            continue
        if not re.fullmatch(r"[가-힣A-Za-z ()·&-]{3,53}", item) or not _INST.search(item):
            return
        parts.append(group)
        org_names += [item] * len(group)
        group = []
    if group or len(org_names) != len(native):
        return
    tails = [(p, s) for p, t in sorted(pages.items()) if p > 3 and (s := parse_tail(t))]
    if len(tails) != 1:
        return
    p, groups = tails[0]
    en = [n for names, org, j in groups for n in names]
    if len(en) != len(native):
        return
    aligned = [len(g[0]) for g in groups] == list(map(len, parts))
    surname = [pr.pb.family_agrees(n, e) for n, e in zip(native, en)]
    if not (all(surname) or aligned and len(h) >= 2):
        return
    first = witness(units(1), native)
    last = witness(units(p), en)
    if not first or not last or (not all(surname) and min(len(first), len(last)) < 2):
        return
    proof = {
        "byline": text[starts[0].start() :],
        "native": native,
        "organizations": org_names,
        "channels": first,
        "headers": [{"page": i, "text": s} for i, s in h],
        "pages": [1, p],
        "english": {"page": p, "names": en, "groups": [g[:2] for g in groups], "channels": last},
    }
    if "marked_tail_groups" not in disabled:
        paired = pr.ordered(old, native)
        result = updated(
            old, native, en, p, "marked_tail_groups", proof, local_orgs=None if paired else org_names
        )
        if result:
            offer("marked_tail_groups", "authors", result, 1, proof)
    if "marked_group_units" not in disabled:
        desired = list(dict.fromkeys(org_names))
        if (
            orgs != desired
            and all(isinstance(s, str) for s in orgs)
            and len(witness(units(1), desired)) >= 2
            and all(
                s in desired
                or "*" in s
                and key(s) in key(text)
                or any(
                    len(key(s)) == len(key(org)) and sum(a != b for a, b in zip(key(s), key(org))) == 1
                    for org in desired
                )
                for s in orgs
            )
            and all(not a.get("affiliation") or a["affiliation"] in desired for a in meta.get("authors") or [])
        ):
            offer("marked_group_units", "affiliations", desired, 1, proof)


def reconcile(meta, pages, units, offer, disabled):
    old = meta.get("authors") or []
    if (
        not units
        or not old
        or meta.get("abstain")
        or not pages.get(1)
        or any(
            not isinstance(a, dict) or a.get("source") in {"publisher_registry", "odps_manual", "web_record"}
            for a in old
        )
    ):
        return
    orgs = meta.get("affiliations") or []
    rows = [
        clean(s).translate(str.maketrans("¹²³⁴⁵⁶⁷⁸⁹", "123456789")) for s in pages[1].splitlines() if s.strip()
    ]
    if "parallel_name_rows" not in disabled or "parallel_department_rows" not in disabled:
        parallel(meta, rows[:42], old, orgs, units, offer, disabled)
    if "marked_tail_groups" not in disabled or "marked_group_units" not in disabled:
        marked(meta, pages, rows, old, orgs, units, offer, disabled)
