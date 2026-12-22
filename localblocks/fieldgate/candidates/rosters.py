"""Numbered print rosters. Match only adjacent byline and affiliation bands.

A complete, unique marker table is required for emitting links. Missing,
ambiguous and institutional author slots are never expanded by position.
"""

import re

from .core import norm

KNAME = re.compile(r"([가-힣]{2,4}|[가-힣 ]{7,48}(?:위원회|연구단|연구팀))(\d{1,2}(?:,\d{1,2}){0,2})?\)?[*†‡]*")
KUNIT = re.compile(r"대학교|대학원|대학|연구소|연구원|센터|학과|학부|병원|공사|진흥원")
UNIT = re.compile(r"(\d{1,2})?\)?\s*([가-힣][^@.]{2,94})")


def roster_line(row):
    return parse_names(row.text)


def parse_names(text):
    if len(text) > 215 or not re.search(r"[가-힣]\d", text):
        return
    bits = re.split(r"[ㆍ·•‧∙･]|,(?=\s*[가-힣])", text)
    if len(bits) < 2:
        return
    names = []
    for part in bits:
        q = KNAME.fullmatch(part.strip())
        if not q:
            return
        names.append((q[1], tuple(map(int, q[2].split(","))) if q[2] else ()))
    return names


def unit_band(rows, first, last, marks):
    def nearby(dest, inc):
        b = []
        while len(b) < 8 and 0 <= dest < len(rows):
            s = rows[dest]
            if abs(s.y - rows[first if inc < 0 else last].y) > 0.19 or len(s.text) > 240:
                break
            if not KUNIT.search(s.text) or not s.votes:
                break
            if b and abs(s.size - b[0].size) > 1:
                break
            b.append(s)
            dest += inc
        return b if inc > 0 else b[::-1]

    for band in (nearby(last + 1, 1), nearby(first - 1, -1)):
        if not band:
            continue
        units = {}
        for fragment in " ".join(s.text for s in band).split(","):
            m = UNIT.fullmatch(fragment.strip())
            if not m or not KUNIT.search(m[2]):
                break
            code = int(m[1] or 0)
            if code in units or code == 0 and units:
                break
            units[code] = m[2].strip()
        else:
            if marks == set(units) - {0} and set(units) - {0} == set(range(1, max(marks) + 1)):
                return units, band


def split_row(rows, i):
    """A font change may have detached an ordinal from the previous name.
    Require a tight baseline, touching boxes and supported fragments. Never
    attach a free-standing number from another column, caption or footnote.
    """
    r = rows[i]
    if len(r.text) > 90 or not r.text or not "가" <= r.text[-1] <= "힣":
        return
    joined = r.text
    last = i
    for j in range(i + 1, min(i + 9, len(rows))):
        s = rows[j]
        if not (s.votes and re.match(r"^\s*\d{1,2}(?:\s*[,ㆍ·•‧∙･*†‡]|$)", s.text)):
            break
        if abs(s.y - r.y) > 0.008 or not -0.006 <= s.x - rows[last].box[2] <= 0.018:
            break
        joined += s.text.strip()
        last = j
    if last > i:
        names = parse_names(joined)
        if names:
            return names, last


def numeric(z):
    rows = z.ix.rows.get(1, ())[:42]
    old = {norm(n).rstrip("0123456789") for n in z.base["AUTHOR"]}
    for i, r in enumerate(rows):
        if not r.votes or not 0.085 <= r.y <= 0.60:
            continue
        names = roster_line(r)
        last = i
        if not names and old:
            pieces = split_row(rows, i)
            if pieces and [n for n, _ in pieces[0]] == list(map(norm, z.base["AUTHOR"])):
                names, last = pieces
        if not names:
            continue
        for additional in rows[last + 1 : last + 5]:
            if abs(additional.size - r.size) > 0.8 or additional.y - rows[last].y > 0.042:
                break
            more = roster_line(additional)
            if not more:
                break
            names.extend(more)
            last += 1
        markers = {k for _, ms in names for k in ms}
        roster = [n for n, _ in names]
        if not 2 <= len(roster) <= 36 or len(set(roster)) != len(roster) or not markers:
            continue
        if old and not any(n in old for n in roster):
            continue
        match = unit_band(rows, i, last, markers)
        if not match:
            continue
        units, band = match
        spans = [s.span() for s in rows[i : last + 1]]
        z.groups["AUTHOR"].offer(roster, "numeric_roster", 98, spans, features={"markers": len(markers)})
        z.numeric = (names, units, spans, [s.span() for s in band])
        return


def english_list(z, p, g):
    """Long comma lists can contain a credited collective amid the names."""
    rows = z.ix.rows.get(p, ())[:42]
    if not hasattr(z, "numeric"):
        return
    korean, _, spans, _ = z.numeric
    if len(korean) < 6:
        return
    for i, s in enumerate(rows):
        if not s.votes or s.y < spans[-1].src.y or s.y > 0.71 or len(s.text) > 220 or s.text.count(",") < 2:
            continue
        if not re.search("[A-Za-z][0-9]", s.text):
            continue
        parts = [s]
        ended = False
        for r in rows[i + 1 : i + 9]:
            if re.search(r"(?i)\b(?:department|college|school|university)\b", r.text):
                ended = True
                break
            if not r.votes or abs(r.size - s.size) > 0.7 or r.y - parts[-1].y > 0.05:
                break
            parts.append(r)
        if not ended:
            continue
        names = []
        for item, (_, marks) in zip(" ".join(t.text for t in parts).split(","), korean):
            m = re.fullmatch(r"([A-Z][a-zA-Z'’()\-. ]{2,112}?)\s*(\d{1,2})?", item.strip())
            if not m or tuple([int(m[2])] if m[2] else []) != marks:
                break
            v = m[1].strip()
            if len(v.split()) > 5 and (
                marks or not re.search(r"(?i)association|committee|consortium|taskforce|group", v)
            ):
                break
            names.append(v)
        if len(names) == len(korean) and len(names) == 1 + sum(r.text.count(",") for r in parts):
            g.offer(names, "parallel_roster", 98, [r.span() for r in parts], features={"marker_alignment": 1})
            return
