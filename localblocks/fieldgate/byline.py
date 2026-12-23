"""Reconcile printed author lists after field review, with an independent reversible audit."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import re

from ..identity import match, relation
from ..observation import identity
from .apply import require
from .candidates.core import norm, project
from .printed import SEP, RNAME, baselines, candidates, clean, support, Person

RULE = "printed_byline_v1"


def stripped(value):
    return re.sub(r"(?:\s*[\d,)*†]+|\s+ID)+$", "", clean(value or "")).strip()


def same_typo(a, b):
    a, b = norm(a), norm(b)
    return bool(2 <= len(a) == len(b) <= 6 and re.fullmatch("[가-힣]+", a + b)
                and sum(x != y for x, y in zip(a, b)) == 1)


def roman(value):
    return stripped(value.split("(", 1)[0])


def _explain(old, names, people, title, page):
    """No truncation. Every disappearing author needs its own explanation."""
    before = [norm(s) for s in old]
    after = [norm(s) for s in names]
    clean_before = [norm(stripped(s)) for s in old]
    if not after or not all(after) or len(set(after)) != len(after):
        return
    if before == after or Counter(before) == Counter(after):
        return
    if all(n in before for n in after) and len(before) > len(after):
        # Reject a subset unless the extras are demonstrable duplicates / non-authors.
        if any(re.fullmatch("[가-힣]{2,4}", s) and norm(s) not in after and
               norm(s) not in title and s != "중심으로" for s in old):
            return
    if all(RNAME.fullmatch(roman(x)) for x in old) and all(re.fullmatch("[가-힣]{2,5}", s) for s in names):
        linked = match(names, [(roman(x),) for x in old])
        if linked:
            return "parallel_heading", dict(enumerate(linked[0]))
        return
    links = {}
    joined = norm("".join(names))
    inline = "".join(norm(x.unit) for x in people)
    translated = any("옮김" in b["text"] and any(b["uid"] == q.uid for q in people)
                     for b in page["blocks"])
    if translated and all(any(norm(x) in norm(b["text"]) and "옮김" in b["text"] for b in page["blocks"])
                          for x in old):
        return "credited_translators", {}
    for j, raw in enumerate(old):
        tag = norm(stripped(raw))
        if not tag:
            return
        if tag in after:
            links[after.index(tag)] = j
            continue
        if "번역" in raw or "옮김" in raw:
            continue
        if norm(SEP.sub("", stripped(raw))) == joined or tag in inline or tag in title or re.fullmatch(r"〈.*〉", raw):
            continue
        if re.search("주식회사|대학교|대학원", raw):
            continue
        if re.fullmatch("[A-Za-zÀ-ž., '’()&-]+", raw) and (
            any(a.cue == "role" and a.role for a in people) or
            any(norm(a.roman) == tag for a in people)
        ):
            continue
        # A Latin gloss, workplace, marker, or country can be stuck to a name.
        combined = [i for i, s in enumerate(after) if tag.startswith(s) and (
            "(" in raw or re.search("[가-힣] *[A-Za-z]", raw) or
            tag[len(s):] and norm(people[i].unit).startswith(tag[len(s):])
        )]
        if len(combined) == 1:
            links.setdefault(combined[0], j)
            continue
        if len(names) >= len(old) and len(tag) == 2 and len(after) == 1 and len(after[0]) == 3 \
                and tag in after[0] and people[0].mark:
            links[0] = j
            continue
        typos = [i for i, s in enumerate(after)
                 if same_typo(s, tag) and s not in before and people[i].cue]
        if len(typos) == 1 and (len(old) == len(people) or links or any(s in clean_before for s in after)):
            links.setdefault(typos[0], j)
            continue
        return
    if not links and not (
        any("번역" in v for v in old)
        or any(norm(SEP.sub("", stripped(s))) == joined or norm(s) in title for s in old)
    ):
        return
    if len(names) == 1 and not people[0].cue:
        return
    return "full_byline", links


def _box(page, uid):
    block = next(b for b in page["blocks"] if b["uid"] == uid)
    w, h = page["width"], page["height"]
    x, y = page.get("frame") or (w, h)
    return dict(uid=uid, page=page["page"],
                box=[round(v * k, 2) for v, k in zip(block["box"], (x/w, y/h, x/w, y/h))])


def _footnotes(page, people):
    """Only bind unique markers printed next to both author roles and institutions."""
    if not all(re.fullmatch(r"\*{1,6}", a.mark) for a in people):
        return {}
    if len(set(a.mark for a in people)) != len(people):
        return {}
    found = {}
    for row in page["rows"]:
        m = re.fullmatch(r"(\*{1,6})\s*(제\s*1저자|공동저자|교신저자)\s*[:,]\s*"
                         r"([^@:;,]{2,85}?(?:학과|학부|대학원|대학교|연구소))\s+"
                         r"(?:교수|부교수|조교수|강사|박사|석사|연구원|박사과정|석사과정)[. ]*", row["text"])
        if m:
            mark, role, unit = m.groups()
        else:
            m = re.fullmatch(
                r"(\*{1,6})\s*([가-힣一-鿿][가-힣一-鿿 ,·]{2,70}?(?:학과|학부|대학원|대학교|교육부|학部|学部))"
                r"\s*,?\s*(?:조교수|부교수|교수|박사(?:학위)?과정(?:수료|졸업)?|석사(?:학위)?과정)"
                r"(?:\s*\(?.{0,68})?", row["text"]
            )
            if not m:
                continue
            mark, unit = m.groups()
            role = next((v for v in ("제1저자", "교신저자", "공동저자") if v in row["text"]), None)
        if mark in {a.mark for a in people}:
            proof = support(page, [row], Person(unit))
            if not proof or mark in found:
                return {}
            found[mark] = (role, unit, _box(page, proof.uid))
    return found if len(found) == len(people) else {}


def _roman_line(meta, document, people, assigned):
    """Accept an aligned bilingual signature, never a generated transliteration."""
    p = (meta.get("title_en") or {}).get("page")
    page = document["pages"].get(str(p))
    if len(people) < 2 or not page or not page.get("rows"):
        return []
    possibilities = []
    stacked = []
    signature = []
    for y, cells in baselines(page):
        if y > 0.57:
            continue
        parts = []
        marks = []
        for text, _, rows in cells:
            text = re.sub(r",\s*(?:B\.H\.Sc\.|Ph\.D\.|O\.T\.)", "", text)
            text = re.sub(r" *\([^()]{2,130}\)", "", text)
            for s in re.split(r"[⋅·ㆍ・∙]| {6,}|(?<=[\d*]),\s*", text):
                marker = re.search(r"([0-9*†]+)$", s.strip())
                marks.append(marker[1] if marker else "")
                parts.append((stripped(s), rows))
        if len(parts) == 1 and RNAME.fullmatch(parts[0][0]) and y > 0.12:
            s, rows = parts[0]
            if found := support(page, rows, Person(s)):
                if any(relation(person.name, s) >= 2 for person in people):
                    stacked.append(found)
                if re.search(r"\s*\(.{2,}\)\s*$", cells[0][0]) or re.fullmatch(r"[A-Z][a-z]+, [A-Z][A-Za-z -]+", s):
                    signature.append(found)
        if len(parts) != len(people) or not all(RNAME.fullmatch(s) for s, _ in parts):
            continue
        fixed = [i for i, ((s, _), a) in enumerate(zip(parts, people)) if
                 relation(a.name, s) >= 3 or norm(assigned.get(i)) == norm(s)]
        markers_match = all(marks) and len(set(marks)) == len(parts) and marks == [a.mark for a in people]
        if len(fixed) < len(parts) - 1 and not (markers_match and fixed):
            continue
        if any(norm(assigned[i]) != norm(x[0]) for i, x in enumerate(parts) if assigned.get(i)):
            continue
        if not markers_match and any(any(relation(person.name, s) > relation(people[i].name, s)
                   for person in people) for i, (s, _) in enumerate(parts)):
            continue
        lines = [support(page, rows, Person(s)) for s, rows in parts]
        if all(lines) and len({v.name for v in lines}) == len(people):
            possibilities.append([(v.name, _box(page, v.uid)) for v in lines])
    if not possibilities and len(stacked) == len(people):
        hit = match([v.name for v in people], [(v.name,) for v in stacked])
        if hit and hit[0] == list(range(len(people))):
            return [(v.name, _box(page, v.uid)) for v in stacked]
    if not possibilities and len(signature) == len(people):
        exact = [i for i, (a, s) in enumerate(zip(people, signature)) if relation(a.name, s.name) >= 4]
        if len(exact) == len(people) - 1 and all(
            not any(relation(p.name, s.name) > relation(a.name, s.name) for p in people)
            for a, s in zip(people, signature)
        ):
            return [(s.name, _box(page, s.uid)) for s in signature]
    return possibilities[0] if len(possibilities) == 1 else []


def _role_credits(page, people):
    """Resolve separate bilingual role blocks only with two local readings per name."""
    if len(people) < 2 or not all(p.cue == "role" and p.role for p in people):
        return {}
    found = {}
    for i, person in enumerate(people):
        if not re.fullmatch("[가-힣]{2,5}", person.name):
            continue
        box = next(b["box"] for b in page["blocks"] if b["uid"] == person.uid)
        options = {}
        for block in page["blocks"]:
            x, y, end, _ = block["box"]
            # A second block belongs only to the same column immediately below the role.
            if block["uid"] != person.uid and not (
                -0.01 <= (y - box[3]) / page["height"] <= 0.045
                and min(end, box[2]) - max(x, box[0]) >= 0.40 * min(end - x, box[2] - box[0])
            ):
                continue
            for ch, text in block["votes"]:
                for line in text.splitlines()[:5]:
                    name = line.strip()
                    if not RNAME.fullmatch(name) or relation(person.name, name) < 5:
                        continue
                    if any(relation(p.name, name) >= relation(person.name, name)
                           for j, p in enumerate(people) if j != i):
                        continue
                    options.setdefault((name, block["uid"]), set()).add(ch)
        strong = [(s, uid, sorted(ch)) for (s, uid), ch in options.items() if len(ch) >= 2]
        if len(strong) == 1:
            s, uid, channels = strong[0]
            found[i] = dict(name=s, channels=channels, **_box(page, uid))
    return found


def _fill_credits(authors, page, people):
    filled = False
    seen = {norm(a.get("roman")) for a in authors if a.get("roman")}
    for i, mark in _role_credits(page, people).items():
        if authors[i].get("roman") or norm(mark["name"]) in seen:
            continue
        authors[i]["roman"] = mark["name"]
        authors[i]["evidence"] = dict(authors[i].get("evidence") or {}, printed_name_en=mark)
        seen.add(norm(mark["name"]))
        filled = True
    return filled


def _materialize(meta, document, page, people, how, links):
    old = meta["authors"]
    units = list(meta.get("affiliations") or [])
    names = [x.name for x in people]
    binding = _footnotes(page, people)
    latin = {}
    for i, item in enumerate(people):
        prior = old[links[i]] if i in links else {}
        name = prior.get("name", "")
        if item.roman:
            latin[i] = item.roman
        elif how == "parallel_heading":
            latin[i] = roman(name)
        elif RNAME.fullmatch(item.name):
            latin[i] = item.name
        elif prior.get("roman") and norm(prior["roman"]) not in {norm(n) for n in names}:
            latin[i] = stripped(prior["roman"])
        elif mix := re.search("[가-힣] *(" + r"[A-Z][A-Za-z, '’-]+" + r")$", name):
            if RNAME.fullmatch(mix[1]):
                latin[i] = mix[1]
    # A previously misplaced transcription can only be rescued by a unique identity match.
    for j, row in enumerate(old):
        s = row.get("roman")
        if s and j not in links.values() and s not in latin.values():
            possible = [i for i, n in enumerate(names) if relation(n, s) >= 5]
            if len(possible) == 1:
                latin.setdefault(possible[0], s)
    parallel = _roman_line(meta, document, people, latin)
    updated = []
    for i, item in enumerate(people):
        mark = _box(page, item.uid)
        prior = deepcopy(old[links[i]]) if i in links else {}
        markers = list(item.mark) if re.fullmatch(r"\*+", item.mark) else prior.get("markers") or []
        evidence = dict(prior.get("evidence") or {})
        evidence.update(parser=RULE, reading=item.name, **mark,
                        printed_rows=list(item.row_ids), channels=list(item.channels))
        if parallel:
            latin[i], en = parallel[i]
            evidence["printed_name_en"] = dict(name=latin[i], **en)
        elif item.roman:
            evidence["printed_name_en"] = dict(name=item.roman, **mark)
        elif not latin.get(i):
            evidence.pop("printed_name_en", None)
        aff = prior.get("affiliation")
        if aff and any(norm(n) in norm(aff) for n in names if len(norm(n)) >= 3 and n != item.name):
            aff = None
            prior.pop("affiliations", None)
            evidence.pop("institution_bindings", None)
        role = item.role or prior.get("role")
        if binding:
            printed_role, aff, loc = binding[item.mark]
            role = printed_role or role
            if aff not in units:
                units.append(aff)
            prior["affiliations"] = [aff]
            evidence["printed_institution"] = dict(name=aff, **loc)
        elif item.unit:
            # A parenthetical affiliation is evidence for that name only. A longer
            # existing department can remain if it is under the same institution.
            raw_unit = re.sub(
                r"[\s,]+(?:석사과정|박사과정|조교수|부교수|교수|교사|연구원|부?연구위원|강사|센터장|교육위원장|교감)$",
                "", item.unit,
            )
            raw_unit = re.sub(r"^(?:전|중국)\s+", "", raw_unit)
            block = next(b for b in page["blocks"] if b["uid"] == item.uid)
            cooccurs = any(norm(item.name) in norm(text) and norm(raw_unit) in norm(text)
                           for _, text in block["votes"])
            if cooccurs and 2 <= len(raw_unit) <= 70 and not re.search(r"[@|┃*]|전 회장", raw_unit):
                pool = [u for u in units if norm(u) == norm(raw_unit)]
                if not aff or norm(raw_unit) not in norm(aff) or aff.startswith("("):
                    aff = pool[0] if pool else raw_unit
                    if aff not in units:
                        units.append(aff)
                    prior["affiliations"] = [aff]
                    evidence.pop("institution_bindings", None)
                    evidence["printed_institution"] = dict(name=aff, **mark)
        prior.update(name=item.name, roman=latin.get(i), markers=markers, affiliation=aff,
                     role=role, source=RULE, confidence=0.85, evidence=evidence, **mark)
        updated.append(prior)
    _fill_credits(updated, page, people)
    patch = {"authors": updated}
    if units and units != meta.get("affiliations"):
        patch["affiliations"] = units
    return patch


def reconcile(meta, document):
    if not document or not meta.get("authors"):
        return meta, None
    old = [a.get("name") or "" for a in meta["authors"]]
    title = norm((meta.get("title") or {}).get("value") or "")
    allowed = []
    for p, people in candidates(meta, document):
        page = document["pages"][str(p)]
        names = [q.name for q in people]
        if [norm(s) for s in names] == [norm(s) for s in old]:
            if not all(q.cue == "role" for q in people) or all(a.get("roman") for a in meta["authors"]):
                return meta, None
            authors = deepcopy(meta["authors"])
            if not _fill_credits(authors, page, people):
                return meta, None
            return _record(meta, {"authors": authors}, page, people, "printed_credits")
        explain = _explain(old, names, people, title, page)
        if explain:
            allowed.append((page, people, *explain))
    if len(allowed) != 1:
        return meta, None
    page, people, how, links = allowed[0]
    patch = _materialize(meta, document, page, people, how, links)
    return _record(meta, patch, page, people, how)


def _record(meta, patch, page, people, how):
    result = dict(meta, **patch)
    before, after = project(meta), project(result)
    diff = [f for f in before if before[f] != after[f]]
    if how == "printed_credits":
        require(diff == ["AUTHOR_EN"], "invalid_credits")
    else:
        require("AUTHOR" in diff and set(diff) <= {"AUTHOR", "AUTHOR_EN", "AFFILIATION"}, "invalid_roster")
    prior = {k: meta.get(k) for k in patch}
    evidence = [dict(name=a.name, uid=a.uid, channels=list(a.channels), rows=list(a.row_ids), cue=a.cue)
                for a in people]
    audit = dict(rule=RULE, basis=how, page=page["page"], proof=evidence, changed=diff, prior=prior,
                 created=[k for k in patch if k not in meta], before=identity(prior), after=identity(patch))
    return result, audit


def undo(meta, layer):
    prior = layer["prior"]
    require(identity(prior) == layer["before"] and
            identity({k: meta.get(k) for k in prior}) == layer["after"], "edited_printed_byline")
    restored = {**meta, **deepcopy(prior)}
    for k in layer["created"]:
        require(k in prior and prior[k] is None, "invalid_printed_key")
        del restored[k]
    return restored
