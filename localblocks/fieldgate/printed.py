"""Read ordered bylines from printed rows and matching OCR, never from comparison data.

An item can be present in a heading without being its *only* author. Read complete
baselines first, independently of the names under review. Never synthesize names.
"""
from __future__ import annotations

import re
import unicodedata as ud
from collections import Counter
from dataclasses import dataclass, replace

from .candidates.core import norm, plain

SEP = re.compile(r"[·•⋅․・ꞏㆍᆞ･∙⦁‧ž]|(?<!\d),|,(?!\d)")
ROMAN = r"[A-Za-zÀ-ž][a-zA-ZÀ-ž'’.-]*(?:,? +[a-zA-ZÀ-ž][a-zA-ZÀ-ž'’.-]*){1,5}"
RNAME = re.compile(ROMAN + r"\Z")
ROLE = re.compile(r"^(?:제\s*1|교신|공동|주)\s*저자\s*[|┃]")
JOB = re.compile(r"대학|교수|연구원|강사|학과|교사|연구소|학교|병원|대표|부장|소장|경찰서|교감|어린이집|조합|회장|평가원|연구위원")
BAD = re.compile(
    r"^(?:주저자|공동저자|제일저자|맺음말|특별기고|서평|요약|초록|국문|목차|차례|서론|머리말|연구|주제어|논문|결론|영문|이메일|교신|저자|번역|학과|대학|교수|"
    r"중심으로|방법|들어가며|이론적|제목|목적|한국어|키워드|감사의|접수|초청|일반|해설|특집|논설|전공|목표|경영학|심리학)"
    r"|(?:대학|대학교|연구원|학회|학과|학부|교수|학전공|학원|연구|연구소|학술지|학과장|의원|위원|교육청|박사)$"
)
KOR = r"[가-힣]"
CJK = r"[\u3400-\u9fff]"
PAREN_LATIN = re.compile(r"\((" + ROMAN + r")\)")
BILINGUAL = re.compile(r"([가-힣](?:\s*[가-힣]){1,4})[†*]?\s*,\s*(" + ROMAN + r")$")


@dataclass(frozen=True)
class Person:
    name: str
    mark: str = ""
    roman: str = ""
    unit: str = ""
    cue: str = ""
    uid: str = ""
    channels: tuple = ()
    row_ids: tuple = ()
    role: str = ""


def clean(text):
    text = re.sub(r"\$?\s*\^\s*\{([^{}]*)\}\s*\$?", r"\1", plain(text))
    return ud.normalize("NFKC", text).strip()


def korean(text):
    words = text.split()
    name = "".join(words)
    if len(name) <= 4 or any(len(w) == 1 for w in words[:-1]) and len(name) <= 5:
        return name
    return " ".join(words)


def read_item(text, *, separated=False, role=False):
    text = re.sub(r"^(?:[0-9]{1,2}\)\s*)+", "", text.strip()).strip()
    if not text or text.startswith(("*", "†")):
        return
    if re.search(r"\(번역\)|옮김$", text):
        return
    if separated and re.fullmatch(r"[가-힣 ]{5,35}위원회", text):
        return Person(text, cue="collective")
    if role and RNAME.fullmatch(text):
        return Person(text, roman=text, cue="role")
    if m := BILINGUAL.fullmatch(text):
        return Person(korean(m[1]), roman=m[2], cue="parallel")
    text = text.split("┃", 1)[0].split("|", 1)[0].strip()
    text = re.sub(r"\((?:제1|교신|공동|주)저자\)$", "", text)
    latin = unit = ""
    if m := PAREN_LATIN.search(text):
        latin = m[1]
        text = text[:m.start()] + text[m.end():]
    elif m := re.fullmatch(r"(.+?)\s*\(([^()]{2,70})\)\s*([*†]*)", text):
        if not re.fullmatch(CJK + r"{2,8}", m[2]):
            if not (JOB.search(m[2]) or re.search(r"[*†]\s*$", m[1])):
                return
            unit, text = m[2], m[1] + m[3]
    if m := re.fullmatch(r"(.+?)([*†]{1,6}(?:\d+\))?)\s*(.+)", text):
        if re.search(r"[가-힣]", m[3]) and not re.search(r"[*†]|번역|[|┃]", m[3]):
            text, unit = m[1] + m[2], m[3].strip()
    if m := re.fullmatch(r"([가-힣]{2,4})\s+((?:[가-힣]{2} )?[가-힣]{2,14}대학교)", text):
        text, unit = m[1], m[2]
    tag = re.search(r"((?:[*†‡※⁎✝★☆ⓒ▪\d][,) ]*\s*)+)$", text)
    mark = "".join(tag[1].split()) if tag else ""
    base = text[:tag.start()].strip() if tag else text.strip()
    cue = "role" if role else "paired" if latin else "unit" if unit else "mark" if mark else ""
    if m := re.fullmatch(r"([가-힣 ]+)(\(" + CJK + r"{2,8}\))", base):
        return Person(korean(m[1]) + m[2], mark, latin, unit, "alias")
    if re.fullmatch(CJK + r"{2,5}", base) and (mark or separated):
        return Person(base, mark, cue="han")
    if separated and mark and RNAME.fullmatch(base):
        return Person(base, mark, cue="foreign")
    if not re.fullmatch(r"[가-힣 ]+", base):
        return
    name = korean(base)
    if BAD.search(name) or len(name) < 2:
        return
    if len(name) > 4:
        if JOB.search(name) or re.search(r"본부|대학원|중심으로| 목사$", name):
            return
        if not separated and " " in name and any(p.endswith(("으로", "의", "을", "에")) for p in name.split()):
            return
        if not (mark and (separated or " " in name) and len(name) <= 26):
            return
        if " " not in name and len(name) > 7:
            return
    if not cue and not separated and len(name) != 3 and " " not in base:
        return
    return Person(name, mark, latin, unit, cue)


def parse_cell(text, role=False):
    text = clean(text).replace("․", "·")
    if re.search(r"/.*옮김", text):
        text = text.split("/", 1)[0]
    if "(번역:" in text:
        text = text.split("(번역:", 1)[0]
    if "┃" in text or "|" in text:
        text = re.split(r"[┃|]", text, 1)[0].strip()
    if role or BILINGUAL.fullmatch(text):
        one = read_item(text, role=role)
        return [one] if one else []
    # Protect commas within a romanisation or an affiliation.
    parts = []
    start = level = 0
    for i, char in enumerate(text):
        if char == "(":
            level += 1
        if char == ")":
            level = max(0, level - 1)
        if not level and (SEP.match(text, i) or char == "." and text[i-1:i] == "*"):
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    out = []
    for part in parts:
        if not part.strip() or "(번역)" in part:
            continue
        item = read_item(part, separated=len(parts) > 1)
        if not item:
            return []
        if len(parts) > 1 and not item.cue:
            item = replace(item, cue="separated")
        out.append(item)
    return out


def baselines(page):
    w, h = page["width"], page["height"]
    raw = []
    for row in page["rows"]:
        l, y, r, b = row.get("core") or row["box"]
        if row.get("pt", 10) < 5 or not 0.055 < y / h < 0.65:
            continue
        raw.append((y / h, l / w, r / w, row))
    lines = []
    for y, x, end, row in sorted(raw, key=lambda x: x[:2]):
        if not lines or y - lines[-1][0] > 0.004:
            lines.append((y, []))
        lines[-1][1].append((x, end, row))
    for y, band in lines:
        cells = []
        for x, end, row in sorted(band, key=lambda x: x[0]):
            txt = row["text"].strip()
            if not txt:
                continue
            if cells and (x - cells[-1][1] <= 0.006 or
                          (x - cells[-1][1] < 0.05 and re.fullmatch("[가-힣][†*]?", txt)
                           and re.fullmatch("[가-힣]{1,3}", cells[-1][0]))):
                cells[-1][0] += txt
                cells[-1][1] = end
                cells[-1][2].append(row)
            else:
                cells.append([txt, end, [row]])
        if cells:
            yield y, cells


def support(page, rows, item):
    """Require a co-located OCR reading, including when a PDF word spans glyph boxes."""
    y = (rows[0].get("core") or rows[0]["box"])[1]
    x0 = min(r["box"][0] for r in rows)
    x1 = max(r["box"][2] for r in rows)
    match = {q.get("uid") for r in rows for q in r.get("proof", {}).values() if isinstance(q, dict)}
    pick = []
    for b in page["blocks"]:
        left, top, right, bottom = b["box"]
        named = b["uid"] in match
        if not named and not (left < x1 and right > x0 and top - 0.018 * page["height"] <= y <= bottom):
            continue
        needle = norm(item.name)
        votes = [ch for ch, s in b["votes"] if needle in norm(plain(s))]
        if votes:
            pick.append((len(votes), named, b["uid"], tuple(votes)))
    if not pick:
        return
    _, _, uid, channels = max(pick)
    return replace(item, uid=uid, channels=channels, row_ids=tuple(r["id"] for r in rows))


def printed_lines(page, lo, hi):
    lines = list(baselines(page))
    for i, (y, cells) in enumerate(lines):
        if not lo <= y <= hi:
            continue
        follow = lines[i + 1] if i + 1 < len(lines) else None
        next_text = follow[1][0][0] if follow and follow[0] - y < 0.042 else ""
        role = bool(ROLE.match(next_text)) and len(cells) == 1
        found = []
        for text, _, rows in cells:
            for part in re.split(r" {6,}", text):
                items = parse_cell(part, role=role)
                if not items:
                    found = []
                    break
                for person in items:
                    proof = support(page, rows, person)
                    if not proof:
                        break
                    if not proof.cue and re.fullmatch(r"\(.+대학교\)", next_text):
                        proof = replace(proof, cue="unit", unit=next_text[1:-1])
                    found.append(proof)
                else:
                    continue
                found = []
                break
            if not found:
                break
        if found:
            yield y, found



def _repeat(document, name):
    # Running heads are corroboration for an observed spelling, never extra people.
    return sum(
        any(b["box"][1] < page["height"] * 0.15 and norm(name) in norm(b["text"])
            for b in page.get("blocks", ()))
        for page in document["pages"].values()
    )


def role_blocks(page, document, old):
    groups = []
    for b in page["blocks"]:
        votes, roles = {}, {}
        for ch, text in b["votes"]:
            m = re.fullmatch(r"(주|교신|공동)\s*저자\s*([가-힣 ]{2,12}|" + ROMAN + ")",
                             text.split("\n")[0].strip())
            if m:
                name = m[2].replace(" ", "") if re.search(KOR, m[2]) else m[2]
                votes.setdefault(name, []).append(ch)
                roles[name] = m[1]
        if not votes:
            continue
        credible = [n for n in votes if n in old and _repeat(document, n) >= 2] if len(votes) > 1 else []
        name = credible[0] if len(credible) == 1 else max(votes, key=lambda n: len(votes[n]))
        if not credible and len(votes[name]) < 2:
            return []
        role = roles[name]
        proof = Person(name, uid=b["uid"], channels=tuple(votes[name]), cue="role", role=role + " 저자")
        if RNAME.fullmatch(name):
            for other in old:
                if sorted(name.split()) == sorted(other.split()):
                    alt = next((z for z in page["blocks"] if sum(
                        other in t for _, t in z["votes"]) >= 2), None)
                    if alt:
                        proof = replace(proof, name=other, uid=alt["uid"],
                                        channels=tuple(c for c, t in alt["votes"] if other in t))
                    break
        groups.append(({"주": 0, "공동": 1, "교신": 2}[role], *b["box"][1::-1], proof))
    if len(groups) >= 2 and sum(g[0] == 0 for g in groups) == 1 and any(g[0] == 2 for g in groups):
        return [g[-1] for g in sorted(groups, key=lambda v: v[:3])]
    return []


def _syllables(name):
    return tuple(divmod(ord(x) - 44032, 28) for x in name)


def _consensus(options):
    # Use only an observed spelling. A disagreement in vowel and one in final
    # consonant can leave a unique reading supported in each component.
    if len(options) != 3 or not all(re.fullmatch("[가-힣]{3}", n) for n in options):
        return
    components = [tuple(c for pair in _syllables(n) for c in pair) for n in options]
    if len({n[:2] for n in options}) != 1:
        return
    for name, values in zip(options, components):
        if all(sum(t[j] == x for t in components) >= 2 for j, x in enumerate(values)):
            return name


def scan(page, lo, hi, old):
    for block in page["blocks"]:
        if not lo <= block["box"][1] / page["height"] <= hi:
            continue
        votes = {}
        for ch, text in block["votes"]:
            people = []
            for part in text.splitlines():
                items = parse_cell(part)
                if not items:
                    people = []
                    break
                people.extend(items)
            if people:
                votes[ch] = people
        count = Counter(tuple(q.name for q in v) for v in votes.values())
        if not count:
            continue
        names, n = count.most_common(1)[0]
        if len(names) == 1 and len(old) == 1 and len(count) == 3 and all(len(k) == 1 for k in count):
            pick = _consensus([k[0] for k in count])
            if pick and old[0] in {k[0] for k in count} and any(x[0].mark for x in votes.values()):
                ch = next(c for c, xs in votes.items() if xs[0].name == pick)
                return [replace(votes[ch][0], uid=block["uid"], channels=(ch,), cue="syllables")]
        if n >= 2 and len(names) >= 2:
            channels = tuple(c for c, xs in votes.items() if tuple(x.name for x in xs) == names)
            people = votes[channels[0]]
            if all(x.cue in ("unit", "paired", "parallel", "mark", "separated") for x in people):
                return [replace(x, uid=block["uid"], channels=channels) for x in people]
    return []


def candidates(meta, document):
    title = meta.get("title") or {}
    p = title.get("page") or 1
    page = document["pages"].get(str(p))
    if not page or not page.get("blocks"):
        return
    old = [x["name"] for x in meta.get("authors") or [] if x.get("name")]
    if not old or any(x.get("role") == "translator" for x in meta["authors"]):
        return
    box = title.get("box")
    start = box[3] / (page.get("frame") or (page["width"], page["height"]))[1] if box else 0.12
    lo = max(0.1, start - 0.015)
    hi = min(0.6, start + 0.22) if box else 0.57
    if not any(lo <= (row.get("core") or row["box"])[1] / page["height"] <= hi for row in page["rows"]):
        people = role_blocks(page, document, old) or scan(page, lo, hi, old)
        if people:
            yield p, people
    previous, group = 0, []
    for y, people in printed_lines(page, lo, hi):
        if not any(re.search("[가-힣一-鿿]", a.name) for a in people) and not all(
            a.cue == "role" for a in people
        ):
            continue
        limit = 0.115 if people[0].cue == "role" else 0.035
        if group and (y - previous > limit or (people[0].cue == "role") != (group[-1].cue == "role")):
            yield p, group
            group = []
        group += people
        previous = y
    if group:
        yield p, group
