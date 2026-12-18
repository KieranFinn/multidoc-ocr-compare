"""Use the printed block after the title to link complete roman bylines.
An unambiguous matching is mandatory; this module never writes a transliteration.
"""

import re
from copy import deepcopy
from dataclasses import replace

from .anchors import anchor_byline, latin_credit, support
from .identity import match, relation
from .paragraphs import Band, bands
from .regions import UNIT, flatten, letters, page_view, short_name

KOREAN = re.compile(r"^[가-힣]{2,5}$")
_DELIMS = re.compile(
    r"[·⋅∙•ㆍ･・‧∗⁕;․]|(?:\s+and\s+)|\s*&\s*|(?<=[\d*†)])(?:\s*[,]\s*|\s+[^\w ]?\s*)(?=[A-Z])"
)
_NOTE = re.compile(r"^(?:\d{1,2}[.)）]?|[†‡*＊]+)\s*|[†‡*＊¹²³⁰⁴⁵⁶⁷⁸⁹\d]+[)）]?\s*$")


def numbered_names(row):
    """Superscripts must split people before a display string loses those markers."""
    value=row.raw.strip()
    if not re.search(r"\d[)）]",value) or UNIT.search(value):return []
    cells=[]
    while value:
        token=re.match(r"([A-Z][A-Za-z.'’, -]{2,52}?)\s*(\d{1,2})[)）]([†‡*]*)",value)
        if not token:return []
        name=token[1].strip()
        if not 2<=len(name.split())<=4 or name.count(",")>1:return []
        cells.append((name,int(token[2]),token[3]))
        value=value[token.end():].strip()
        if len(cells)>16:return []
    return cells

def parse_credit(row):
    # Only exact literal substrings. A comma can reverse one name or separate people.
    numbered=numbered_names(row)
    if len(numbered)>1:return [s for s,_,_ in numbered]
    # A vertical rule explicitly separates the name from the workplace.
    # Only interpret it inside a title-anchored run with a complete first cell.
    pair=re.fullmatch(r"([A-Za-zÀ-ž .,'’-]{4,49})\s*[|┃│]\s*([A-Za-z .,'’&()-]{5,83})",row.value.strip())
    if pair and (UNIT.search(pair[2]) or len(pair[2].split())>=2 and "," in pair[1]):
        first=parse_text(pair[1])
        if len(first)==1:return first
    return parse_text(row.value)

def parse_text(value):
    """Read a plain credit fragment without assuming it has PDF spans."""
    plain = re.sub(r"^(?:\s*\d{1,2}[)）])+\s*", "", value.replace("\ufffd", " ")).lstrip(" ,")
    # Punctuation inside a parenthetical workplace does not separate people.
    plain = re.sub(
        r"\([^()]*\)",
        lambda m: "" if UNIT.search(m[0]) else m[0],
        plain,
    )
    plain = re.sub(r"(?<=[A-Za-z])\s+[^\sA-Za-z0-9]\s+(?=[A-Z])", "·", plain)
    pieces = []
    for part in _DELIMS.split(plain):
        part = part.strip()
        if not part or (letters(part) or "0").isdigit():
            continue
        part = _NOTE.sub("", part).strip()
        part = re.sub(r"\s*\([^()]+\)$", "", part).strip()
        part = _NOTE.sub("", part).strip()
        if not part or UNIT.search(part):
            return []
        split = [v.strip() for v in re.split("[,，]",part)]
        found = split if len(split) > 1 and all(len(v.split()) >= 2 for v in split) else [part]
        if any(
            not 2 <= len(re.findall(r"[A-Za-zÀ-ž]+", v)) <= 6
            or not 2 <= len(re.sub("[,，]"," ",v).split()) <= 5
            or v.count(",")+v.count("，") > 1
            or not re.fullmatch(r"[A-Za-zÀ-ž][A-Za-zÀ-ž .,，'’\-]+", v)
            or not v[0].isupper()
            for v in found
        ):
            return []
        # The full-width and ASCII commas denote the same internal
        # surname boundary. The original row remains in the evidence.
        pieces.extend(v.replace("，",",") for v in found)
    return pieces


def location(row):
    return dict(
        id=row.id, page=row.page, text=row.raw, box=row.original["box"], channels=sorted(row.proof)
    )


def persons(frame):
    roster = []
    for r in frame.credit:
        if not r.key or r.key.isdecimal():
            continue
        if r.pt > frame.rows[0].pt or r.head >= 2:
            break
        if roster and r.y - roster[-1][1].y > 2.55 * r.pt and len(r.value.split()) >= 6:
            break
        # All authors in a band precede the reduced-size row(s) of appointments.
        if roster and r.pt < 0.965 * roster[0][1].pt and r.y - roster[-1][1].y > 0.65 * r.pt:
            continue
        names = parse_credit(r)
        if not names:
            if UNIT.search(r.raw) or r.raw.strip().startswith(("(", "（")):
                continue
            break
        if len(r.proof) < 2 and any(len(support(frame.page, r, v)) < 2 for v in names):
            return []
        roster.extend((v, r) for v in names)
    return roster


def native_bands(page, names):
    for b in bands(page):
        # Wide gutters are also used to centre two author names. Keep the full
        # byline when its complete content is accounted for by the given roster.
        ink = re.sub("[^가-힣]", "", b.text)
        if ink == "".join(sorted(names, key=lambda n: ink.find(n))):
            yield b
            continue
        current = []
        for r in b.rows:
            if current and r.x - current[-1].end > max(6 * r.pt, 0.1 * page.width):
                yield Band(page, current)
                current = []
            current.append(r)
        if current:
            yield Band(page, current)


def native_evidence(doc, names, confidence, adjacent=None):
    """Witness names as a unit, including a row typeset with one glyph per text box."""
    evidence = {}
    for k in ("1", "2"):
        if k not in doc["pages"]:
            continue
        page = page_view(doc, k)
        for b in native_bands(page, names):
            if b.y > 0.70 * page.height or len(b.key) > max(36, len(names) * 12) or b.margin:
                continue
            contiguous = re.sub("[^가-힣]", "", b.text)
            grouped = contiguous == "".join(sorted(names, key=lambda n: contiguous.find(n)))
            for i, n in enumerate(names):
                if n in evidence or n not in b.key:
                    continue
                if not grouped and KOREAN.fullmatch(contiguous) and contiguous != n:
                    continue
                chosen = next((r for r in b.rows if n in letters(r.raw)), None)
                if not chosen and not grouped:
                    continue
                row = chosen or b.rows[0]
                if row.margin >= 2:
                    continue
                votes = support(page, row, n)
                # A single OCR reading can only corroborate a full printed name with
                # independent strong evidence from the opposite byline.
                parallel = (
                    adjacent
                    and adjacent.page == row.page
                    and row.aligned(adjacent)
                    and 0.8 < (adjacent.y - row.y) / row.pt < 1.9
                    and len(adjacent.proof) >= 2
                )
                if len(votes) < 2 and not (grouped and (confidence[i] >= 4 or parallel) and votes):
                    continue
                evidence[n] = dict(
                    page=int(k),
                    ids=[r.id for r in b.rows if grouped or r == row],
                    text=b.text,
                    votes=votes,
                    box=page.coordinate(b.rows),
                )
        if len(evidence) == len(names):
            break
    return [evidence[n] for n in names] if len(evidence) == len(names) else []


def single_with_address(frame, credit):
    """One byline on each side and a closed, separate address. No sound assumption."""
    if len(credit) != 1:
        return False
    v, row = credit[0]
    if len(row.proof) < 2 or not short_name(v) or row.pt >= frame.rows[0].pt:
        return False
    if not (2 <= len(v.replace(",", " ").split()) <= 4 and row == frame.credit[0]):
        return False
    if len(frame.credit) == 1:
        return "(" in row.raw and bool(UNIT.search(row.raw)) and ")" in row.raw
    below = frame.credit[1]
    return (
        below.pt < 0.97 * row.pt
        and below.raw.strip().startswith("(")
        and bool(UNIT.search(below.raw))
        and len(below.proof) >= 2
    )


def wrapped(frame, names):
    if len(names) != 1 or len(frame.credit) < 2:
        return
    a, b = frame.credit[:2]
    if (
        not re.fullmatch(r"[A-Z][a-z]+", a.value)
        or abs(a.pt - b.pt) > 0.05 * a.pt
        or not 0.7 < (b.y - a.y) / a.pt < 1.9
        or not a.aligned(b)
        or not short_name(b.value)
        or min(len(a.proof), len(b.proof)) < 2
    ):
        return
    v = flatten(a.value + " " + b.value)
    if relation(names[0], v) >= 4:
        return [(v, a)], b


def side_column(frame, names):
    """Narrow credit beside a wide heading. Resolve wrapped names within that lane."""
    if len(names) < 2:
        return
    left = min(x.x for x in frame.rows)
    right = max(x.end for x in frame.rows)
    top = frame.rows[0]
    results = []
    for side in ((lambda r: r.x > right + top.pt), (lambda r: r.end < left - top.pt)):
        adjacent = [x for x in frame.page.lines if x.y > top.y - top.pt and side(x)]
        if len(adjacent) < 3:
            continue
        start = adjacent[0]
        if abs(start.y - top.y) > top.pt or start.pt >= top.pt or start.lang != "lat":
            continue
        group = []
        for r in adjacent:
            if not (
                0.95 < r.pt / start.pt < 1.05
                and len(r.proof) >= 2
                and abs(r.x - start.x) < start.pt
                and (not group or 0.75 < (r.y - group[-1].y) / r.pt < 1.8)
            ):
                break
            group.append(r)
        if len(group) < 2 or len(group) == len(adjacent):
            continue
        place = adjacent[len(group)]
        if not (
            place.pt < 0.94 * start.pt
            and UNIT.search(place.value)
            and place.y - group[-1].y < 3 * start.pt
        ):
            continue
        literal = " ".join(x.value for x in group)
        people = [flatten(t) for t in literal.split(",")]
        if len(people) != len(names) or not all(short_name(v) for v in people):
            continue
        candidate = [(v, group[0]) for v in people]
        links = match(names, candidate)
        if not links or any(max(scores) < 4 for scores in links[1]):
            continue
        results.append((candidate, group))
    return results[0] if len(results) == 1 else None


def attach_roster(base, frames, doc):
    authors = base.get("authors") or []
    if not authors or any(a.get("roman") for a in authors):
        return None, "already_linked_or_no_native"
    names = [letters(a.get("name", "")) for a in authors]
    if any(not KOREAN.fullmatch(v) for v in names) or len(set(names)) != len(names):
        return None, "ambiguous_native"
    title = letters((base.get("title_en") or {}).get("value"))
    matched = [
        replace(fr, credit=cells)
        for fr in frames
        if fr.lang == "lat"
        and letters(fr.value) == title
        and (cells := latin_credit(fr.credit, names))
    ]
    fallback = anchor_byline(doc, base)
    if not matched and fallback:
        matched = [fallback]
    if len(matched) > 1:
        groups = [tuple(letters(v) for v, _ in persons(fr)) for fr in matched]
        if len(set(groups)) > 1:
            return None, "missing_unique_title"
    frame = matched[0] if matched else None
    if not frame:
        return None, "missing_unique_title"
    credit = persons(frame)
    if fallback and len(credit) != len(names) and fallback.ids == frame.ids:
        fresh = persons(fallback)
        if len(fresh) == len(names):
            credit, frame = fresh, fallback
    extra = None
    if not credit:
        join = wrapped(frame, names)
        if join:
            credit, extra = join
    lateral = []
    if len(credit) != len(names):
        nearby = side_column(frame, names)
        if not nearby:
            return None, "incomplete_roster"
        credit, lateral = nearby
    if len({letters(v) for v, _ in credit}) != len(names):
        return None, "duplicate_credit"
    result = match(names, credit)
    mechanism = "side_column" if lateral else "mutual"
    if not result and single_with_address(frame, credit):
        result = ([0], [[relation(names[0], credit[0][0])]])
        mechanism = "single_address"
    if not result:
        return None, "ambiguous_identity"
    mapping, matrix = result
    # Confirm each local name is physically present in the opening area.
    native = native_evidence(
        doc,
        names,
        [matrix[i][j] for i, j in enumerate(mapping)],
        adjacent=credit[0][1] if len(credit) == 1 else None,
    )
    if not native:
        return None, "unverified_native"
    after = deepcopy(authors)
    for i, position in enumerate(mapping):
        name, row = credit[position]
        after[i]["roman"] = name
        after[i].setdefault("evidence", {})["local_byline"] = dict(
            native=native[i]["ids"],
            roman=location(row),
            continuation=location(extra) if extra else None,
            title=frame.ids,
        )
        if lateral:
            proof = after[i]["evidence"]["local_byline"]
            proof["roman"] = [location(x) for x in lateral]
            proof["slot"] = position
    ev = dict(
        page=frame.page.number,
        heading=frame.ids,
        origin=frame.boundary,
        native=native,
        method=mechanism,
        byline=[
            dict(location(r), votes=support(frame.page, r, r.value if extra else n))
            for n, r in credit
        ]
        + ([location(extra)] if extra else []),
        mapping=mapping,
        compatibility=matrix,
        names=[v for v, _ in credit],
    )
    if lateral:
        ev["byline"] = [location(x) for x in lateral]
    return dict(
        before=authors,
        after=after,
        reason="printed_bijection",
        switch="bilingual_credit",
        evidence=ev,
    ), "paired"
