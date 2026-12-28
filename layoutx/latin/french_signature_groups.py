"""Second witnesses for shared addresses, multiple signatures and parallel French bylines."""

import re

from .french_author_links import _text, letters


def _ordered(r, raw):
    rest = letters(raw)
    for u in r.people:
        name = letters(u["name"])
        if name not in rest:
            return False
        rest = rest.split(name, 1)[1]
    return True


def _shared(r):
    """A single, bounded institutional panel can serve several signatures."""
    page = r.pages[r.start]
    if not r.units or len(r.people) < 2:
        return
    whole = max(r.units, key=len)
    if all(letters(s) in letters(whole) for s in r.units):
        for j, l in enumerate(page):
            if not _ordered(r, _text(page[j : j + 2])) or l.y > r.a.h * 0.48:
                continue
            # In a news article the common address is beside the unnumbered roster.
            if not any(u.get("markers") for u in r.people):
                for k, lead in enumerate(page):
                    if (
                        not re.search(r"^(?:Institut de |Inserm,|Laboratoire de )", lead.text)
                        or abs(lead.y - l.y) > r.a.h * 0.19
                    ):
                        continue
                    block = page[k : k + 7]
                    contact = next((q for q, t in enumerate(block) if "@" in t.text), None)
                    if contact is None or not 1 <= contact < 7:
                        continue
                    block = block[: contact + 1]
                    contact_name = letters(block[-1].text.split("@")[0])
                    if not any(
                        letters(u["name"].split("-")[-1].split()[-1]) in contact_name for u in r.people
                    ):
                        continue
                    if not letters(_text(block)).startswith(letters(whole)):
                        continue
                    for u in r.people:
                        r.link(u, whole, block, "shared_contact_panel")
                    for old in list(r.units):
                        if old != whole and not any(u.get("affiliation") == old for u in r.people):
                            r.units.remove(old)
                            r.a.changes["affiliations"] = "fr_contact_panel_fragments"
                    return
    # One line per author, followed immediately by a single common institution.
    if len(r.units) == 1 and len(r.people) <= 7:
        for j, line in enumerate(page):
            lines = page[j : j + len(r.people)]
            if not all(
                r.person(re.sub(r"\s*[\d*]+\s*$", "", t.text)) is u for t, u in zip(lines, r.people)
            ) or len(lines) != len(r.people):
                continue
            tail = page[j + len(lines) : j + len(lines) + 2]
            address = _text(tail)
            if len(tail) < 2 or not re.search(r"(?i)\buniversit[ée]", address):
                continue
            if letters(whole) not in letters(address):
                continue
            foot = _text(page)
            if any(re.search(r"\s+\d+$", t.text) for t in lines):
                if not re.search(r"\b1\. [\w.-]+@.*\b2\. BP ", foot):
                    continue
                address = re.sub(r"\s+2$", "", address)
            elif any("*" in t.text for t in lines):
                if not re.search("AUTEUR À CONTACTER", foot):
                    continue
            elif len(r.people) > 1:
                continue
            if address != whole:
                r.replace_unit(whole, address, tail, "contact_label_not_affiliation_number")
            for u in r.people:
                r.link(u, address, [*lines, *tail], "common_signature_block")
            return
    # Parenthesized address immediately after a complete byline.
    if len(r.units) == 1:
        for j, line in enumerate(page):
            if _ordered(r, line.text) and "(" in line.text and re.search(r"\(Uni-?$", line.text):
                group = page[j : j + 4]
                if _text(group).endswith(")") and letters(whole) in letters(_text(group)):
                    for u in r.people:
                        r.link(u, whole, group, "parenthesized_signature")
                    return
    # A footnote for a joint scientific communication ends with a single postal address.
    if len(r.units) == 2 and not any(u.get("markers") or u.get("affiliation") for u in r.people):
        note = next((l for l in page if l.text.startswith("Note (") and _ordered(r, l.text)), None)
        if note:
            for p in r.pages:
                for t in r.a.ocr_lines(p):
                    if all(letters(s) in letters(t.text) for s in r.units) and re.search(
                        r"\b\d{5}\b", t.text
                    ):
                        for u in r.people:
                            r.link(u, r.units[0], [t], "common_laboratory_postal_address")
                        return


def _signed(r):
    for p, lines in r.pages.items():
        for j, line in enumerate(lines):
            txt = line.text
            if not 4 < len(txt) < 185:
                continue
            block = lines[j : j + 4]
            part = _text(block)
            # Authors who explicitly name an organization in their own biographies.
            if txt.startswith("Quelques mots à propos de :") and len(block) >= 2:
                u = r.person(txt.split(":", 1)[-1])
                found = re.match(
                    r"([^,]{3,50}, [^,]{3,55} Universität), [Cc]hargée? de recherche", block[1].text
                )
                if found:
                    r.link(u, found[1], block[:2], "signed_academic_profile")
            if txt.startswith("* ") and " est docteure" in part:
                first = _text(lines[j : j + 10])
                identity = first.split(" est docteure")[0]
                u = r.person(identity)
                for unit in r.units:
                    if u and letters(unit) in letters(first):
                        r.link(u, unit, lines[j : j + 10], "signed_research_profile")
                        break
            # The end-of-article staff directory gives two names and titles over one affiliation.
            if len(block) == 4 and abs(block[0].y - block[1].y) < 3:
                first, second = r.person(txt), r.person(block[1].text)
                if (
                    first
                    and second
                    and first is not second
                    and re.match(r"Directeur|Ingénieur", block[2].text)
                    and re.match(r"Directeur|Ingénieur", block[3].text)
                ):
                    group = lines[j : j + 7]
                    units = [s for s in r.units if letters(s) == letters(_text(group[4:]))]
                    if len(units) == 1:
                        for u in (first, second):
                            r.link(u, units[0], group, "paired_directory")
            # A joint acknowledgement of a laboratory beside the technical role.
            for u in r.people:
                if u.get("affiliation"):
                    continue
                named = re.search(
                    re.escape(u["name"]) + r"\s*\([^()]{3,30}, ([A-Z][a-zA-Z]{2,14})\)", part, re.I
                )
                if named and re.search(r"\(\w+, " + re.escape(named[1]) + r"\)", part):
                    head = _text(r.pages[r.start][:22])
                    if f"({named[1]})" in head and u["name"] in head:
                        r.link(u, named[1], block, "repeated_parenthetical_post")
                match = re.match(
                    r"^(.{3,42}), (?:Aspirant )?(Fonds national de recherche scientifique)\.$", txt
                )
                if match and r.person(match[1]) is u:
                    r.link(u, match[2], [line], "signed_scientific_fund")
                if "," in txt and r.person(txt.split(",")[0]) is u and len(block) > 1:
                    next_line = block[1].text
                    if re.search(r"\b(?:Professeur|Maître de conférences)", txt):
                        research = re.match(
                            r"((?:Centre de recherche|Laboratoire )[^0-9]{12,155}), \d+", next_line
                        )
                        if research:
                            r.link(u, research[1], block[:2], "signed_scientific_address")
                if txt.startswith("1. ") and " sont ingénieurs" in txt:
                    text = _text(block[:2])
                    match = re.search(
                        r"1\. (.+?) et (.+?) sont ingénieurs agronomes ([A-Z]\w+), "
                        r"(.+?) Professeur .+? à (\w+) et (.+?) ingénieur agronome [^,]+, "
                        r"Directeur de (.+)\.$",
                        text,
                    )
                    if match:
                        for name, unit in ((1, 3), (2, 3), (4, 5), (6, 7)):
                            if r.person(match[name]) is u:
                                r.link(u, match[unit], block[:2], "named_professional_note")
                if re.fullmatch(r"[A-Z]\. [\w-]+, université .+\.", txt):
                    lead, unit = txt.split(", ", 1)
                    author = u["name"].split()
                    if (
                        len(author) == 3
                        and letters(lead) == letters(author[0][0] + author[1])
                        and any(
                            letters(t.text).startswith(
                                letters(" ".join(author[:2])) + letters(r.people[-1]["name"])
                            )
                            for t in r.pages.get(p - 1, ())
                        )
                    ):
                        r.link(u, unit, [line], "parallel_short_signature")
            # A lower-case letter identifies a signed side contact.
            if re.match(r"^.{4,36} a et .{4,36} b$", txt) and len(r.people) == 2:
                second = r.person(txt.split(" a et ")[1][:-2])
                for k in range(j + 1, min(j + 14, len(lines))):
                    if lines[k].text.startswith("b. "):
                        for unit in r.units:
                            if letters(_text(lines[k : k + 4])).startswith("b" + letters(unit)):
                                r.link(second, unit, lines[k : k + 3], "lettered_contact")


def _contact_rosters(r):
    for p, lines in r.pages.items():
        for j, line in enumerate(lines):
            if j + 2 >= len(lines):
                continue
            name, unit, email = line.text, lines[j + 1].text, lines[j + 2].text
            if (
                p == r.start
                and "@" in email
                and len(name.split()) in (2, 3)
                and re.match(r"^(?:Laboratoire [A-Z]+|[A-Z]{3,9}\s*–)\s*–?\s*Faculté", unit)
            ):
                for u in r.people:
                    if u.get("affiliation"):
                        continue
                    n1, n2 = letters(name), letters(u["name"])
                    reverse = letters(" ".join(u["name"].split()[::-1]))
                    seated = (
                        len(name.split()) == len(u["name"].split()) == 3
                        and letters(" ".join(name.split()[:2])) == letters(" ".join(u["name"].split()[:2]))
                        and re.sub(r"(.)\1", r"\1", n1) == re.sub(r"(.)\1", r"\1", n2.rstrip("e"))
                        and name.split()[-1].lower() in email.lower()
                    )
                    if n1 in (n2, reverse) or seated:
                        r.link(u, unit, lines[j : j + 3], "signed_department")
                        if u.get("affiliation") and n1 != n2:
                            r.rename(u, name.title(), [line])
            if j + 4 < len(lines) and name == name.upper() and lines[j + 1].text.startswith(", "):
                u = r.person(name)
                if not u or u.get("affiliation") or "@" not in unit:
                    continue
                # The institution can be drawn as outlines, leaving only the city and email in PDF text.
                for block in r.a.ocr_lines(p):
                    hit = re.search(
                        re.escape(name)
                        + r"\s+((?:UMR|CNRS|Institut|Université)[^@]{5,132}?)\s+"
                        + re.escape(unit.split()[-1]),
                        block.text,
                        re.I,
                    )
                    if hit and letters(unit.split()[-2]) in letters(hit[1]):
                        r.link(u, hit[1], [block], "ocr_signed_contact")
            if re.match(r"^R?[\wÀ-ÿ]+ [\wÀ-ÿ'-]+$", name) and lines[j + 1].text.isupper():
                # Names on separate lines over a compact departmental address.
                pair = r.person(name + " " + lines[j + 1].text)
                if pair and lines[j + 2].text.startswith("Département"):
                    group = lines[j : j + 9]
                    for s in r.units:
                        if letters(s) in letters(_text(group)):
                            r.link(pair, s, group, "paired_department")
            if re.fullmatch(r"[\wÀ-ÿ]+ [\wÀ-ÿ]+", name) and "-" in unit:
                initials = "".join(t[0] for t in name.split())
                u = r.person(initials + unit)
                if u and re.fullmatch(r"[A-Z]{3,8} – Centro de", email):
                    group = lines[j : j + 6]
                    expr = re.match(r"(.{4,95}), Ctra\.", _text(group[2:]))
                    if expr:
                        r.link(u, expr[1], group, "international_department")
                        full_name = name + " " + unit.title()
                        if u.get("affiliation") and letters(full_name) in letters(
                            _text(r.pages[r.start][:15])
                        ):
                            r.rename(u, full_name, group[:2])


def _cover(r):
    """When a scan and deposit disagree, keep the disagreement visible."""
    if "byline_order" in r.a.flags and len(r.people) == 2:
        rows = r.pages[r.start]
        names = [person["name"] for person in r.people]
        signatures = [
            [l for l in rows if l.text.isupper() and letters(l.text) == letters(name)] for name in names
        ]
        if not all(len(group) == 1 for group in signatures):
            return
        cite = next(
            (rows[j + 1] for j, t in enumerate(rows[:-1]) if t.text.startswith("Pour citer cet article")),
            None,
        )
        if cite and all(
            letters(name.split()[0] + name.split()[-1][0]) in letters(cite.text) for name in names
        ):
            proof = r.proof([signatures[0][0], signatures[1][0], cite], "order_corroboration")
            proof["reason"] = f"第 {r.start} 页两份署名及该页推荐引用均列两人，存档顺序疑点保留。"
            r.a.evidence["link_review"] = proof
            if proof["reason"] not in r.a.flags["byline_order"]:
                r.a.flags["byline_order"] += proof["reason"]
        return
    if (
        r.pages[r.start]
        or len(r.people) != 2
        or len(r.units) != 1
        or any(u.get("affiliation") for u in r.people)
    ):
        return
    rows = r.a.ocr_lines(r.start)
    for j, line in enumerate(rows[:-1]):
        names = re.sub(r"^.*?HAL Authorization\s+", "", line.text)
        group = re.split(r",\s+|\s+et\s+", names)
        if (
            len(group) != 3
            or not all(re.fullmatch(r"[A-Z]\. [A-Z][\w-]+", name) for name in group)
            or not letters(rows[j + 1].text).startswith(letters(r.units[0]))
        ):
            continue
        matched = [r.person(name) for name in group]
        if sum(bool(u) for u in matched) != 2 or len(set(map(letters, group))) != 3:
            continue
        roster = []
        for name, u in zip(group, matched):
            if not u:
                u = dict(
                    r.a.location(line),
                    name=name,
                    markers=[],
                    role=None,
                    roman=None,
                    confidence=0.95,
                    affiliation=None,
                    evidence={"parser": "fr_byline", "line": line.text},
                )
            roster.append(u)
            r.link(u, r.units[0], [line, rows[j + 1]], "scanned_joint_byline")
        if all(u.get("affiliation") for u in roster):
            r.meta["authors"] = r.people = roster
            r.a.flags["byline_order"] = (
                f"存档封面列两人，第 {r.start} 页原刊署名列三人且顺序不同，按原刊著录，保留核对。"
            )
            r.a.evidence["link_review"] = dict(
                r.proof([line], "printed_roster"), reason=r.a.flags["byline_order"]
            )
        return


def _independent_witnesses(r):
    # Several adjacent occupational captions assign the same agency. Cross-check
    # the names against a separate participant list rather than joining columns.
    first = r.pages[r.start]
    if len(r.people) == 2 and r.end > r.start:
        cards = []
        for t in r.a.ocr_lines(r.start):
            match = re.search(r"(?:Technicien|Ingénieur) [a-zé]+ - (Agence [^,.\n]*\([A-Z.]+\))", t.text)
            if match:
                cards.append((match[1], t))
        if len(cards) == 2 and letters(cards[0][0]) == letters(cards[1][0]):
            roster = r.pages[r.end]
            if "Liste des participants" in _text(roster[:5]):
                # Convert abbreviated names only with matching first initial and family.
                proper = []
                for u in r.people:
                    matches = [
                        l
                        for l in roster
                        if re.fullmatch(r"[A-Z]\w+ [A-ZÀ-Ÿ-]+", l.text)
                        and r.person(l.text[0] + l.text.split()[-1]) is u
                    ]
                    if len(matches) == 1:
                        name = matches[0]
                        address = [t for t in roster if abs(t.x - name.x) < 5 and 6 < t.y - name.y < 28]
                        if not address:
                            continue
                        code = letters(cards[0][0].split("(")[-1])
                        if not (
                            letters(_text(address)).startswith(letters(cards[0][0]))
                            or letters(address[0].text).replace("5", "s") == code
                        ):
                            continue
                        proper.append((u, name, address))
                if len(proper) == len(r.people):
                    for u, name, address in proper:
                        r.link(
                            u,
                            cards[0][0],
                            [cards[0][1], cards[1][1], name, *address],
                            "parallel_agency_roles",
                            correct=True,
                        )
                        r.rename(u, name.text.title(), [name])
                    for unit in list(r.units):
                        other = [
                            t
                            for t in roster
                            if t.text == unit and all(abs(t.x - n.x) > 75 for _, n, _ in proper)
                        ]
                        if other and not any(u.get("affiliation") == unit for u in r.people):
                            r.units.remove(unit)
                            proof = r.proof(other, "separate_directory_column")
                            proof["text"] = unit
                            r.a.evidence.setdefault("affiliations", {}).setdefault("removed", []).append(
                                proof
                            )
        # The same signature card can recur in the margins of two pages.
        if len(r.units) == 1:
            for p in range(r.end, max(1, r.end - 3), -1):
                rows = r.pages.get(p, [])
                for j, ln in enumerate(rows):
                    if len(ln.text.split()) != 3 or not ln.text.split()[1].isupper():
                        continue
                    former = _text(rows[max(0, j - 2) : j])
                    anchor = r.person(former)
                    if not anchor or not anchor.get("affiliation"):
                        continue
                    u = next((u for u in r.people if not u.get("affiliation")), None)
                    fn, mid, last = ln.text.split()
                    if not u or letters(u["name"]) != letters(last + fn[0] + mid):
                        continue
                    unit = r.units[0]
                    block = rows[j : j + 5]
                    if letters(unit) not in letters(_text(block)) or letters(ln.text) not in letters(
                        _text(first[:8])
                    ):
                        continue
                    if sum("@" in t.text for t in rows[j : j + 12]) < 2:
                        continue
                    r.link(u, unit, block, "shared_bilingual_address")
                    r.rename(u, ln.text.title(), [ln])
        # The author whose email closes a numbered address is also identified,
        # but other coauthors lacking a superscript must stay unresolved.
    if len(r.units) == 1 and len(r.people) >= 3:
        for j, line in enumerate(first[:18]):
            if not _ordered(r, line.text) or not re.search(r"\([1-9]\)$", line.text):
                continue
            block = first[j + 1 : j + 3]
            raw = _text(block)
            if not re.match(r"^\([1-9]\)\s*:", raw) or "Courriel" not in raw or "@" not in raw:
                continue
            person = re.search(r"Courriel\s*:\s*([\w.-]+)@", raw)
            if person and letters(r.units[0]) in letters(raw):
                r.link(r.person(person[1]), r.units[0], block, "signed_institutional_contact")

    # A separate author biography disambiguates the asterisk that introduces
    # the whole panel rather than just the last name in a row.
    for p, rows in r.pages.items():
        for j, t in enumerate(rows):
            if "est docteure en" in t.text and j and "préparatrice à" in _text(rows[j : j + 4]):
                u = r.person(rows[j - 1].text)
                panel = rows[j - 1 : j + 4]
                if u and re.search(r"préparatrice à l[’']ENS\.", _text(panel)) and "ENS" in r.units:
                    r.link(u, "ENS", panel, "separate_author_bio", correct=True)
            if "doctorant, Univ" in t.text and j >= 2:
                person = _text(rows[j - 2 : j]).split(" est")[0].replace("- ", "-")
                u = r.person(person[:1] + person.split(" ", 1)[-1])
                if person and u and u["name"].startswith(person[:1] + "."):
                    witness = next((l for l in rows if person in l.text and ", " in l.text), None)
                    if witness:
                        r.rename(u, person, [witness, *rows[j - 2 : j]])
            # Two neighboring numbered address rows must not become one string.
            if j + 1 < len(rows) and re.match(r"^1 [A-Z]{3,9}, laboratoire ", t.text):
                following = rows[j + 1]
                if not re.match(r"^2 [A-Z]{3,9}, ", following.text):
                    continue
                for unit in list(r.units):
                    if " 2 " in unit and letters(unit) in letters(_text([t, following])):
                        r.replace_unit(unit, t.text[2:], [t], "separate_numbered_addresses")
            # An unassigned historical institution or cited department is not
            # part of the author's appointment in a separate signed paragraph.
            if j + 1 < len(rows):
                raw = _text(rows[j : j + 2])
                if re.search(r"sont créés en \d{4}|ministère .{4,80}\(\d{4}\), c.est-à-dire", raw):
                    for unit in list(r.units):
                        if (
                            letters(unit) in letters(raw)
                            and not any(u.get("affiliation") == unit for u in r.people)
                            and any(u.get("affiliation") for u in r.people)
                        ):
                            r.units.remove(unit)
                            r.a.changes["affiliations"] = "fr_exclude_cited_institution"
                            proof = r.proof(rows[j : j + 2], "excluded_context")
                            proof["text"] = unit
                            r.a.evidence.setdefault("affiliations", {}).setdefault("removed", []).append(
                                proof
                            )
    if any(u.get("affiliation", "") and u["affiliation"].startswith("CERAPS (UMR-CNRS") for u in r.people):
        for s in list(r.units):
            if re.fullmatch(r"CNRS \d{4}", s) and not any(u.get("affiliation") == s for u in r.people):
                r.units.remove(s)


def _extended(r):
    # A running OCR line may concatenate a numbered foot address and a byline.
    first = r.pages[r.start]
    for j, line in enumerate(first[:18]):
        if j + 1 >= len(first):
            continue
        following = first[j + 1]
        if (
            len(r.people) == 3
            and len(r.units) == 1
            and '"' in line.text
            and following.text.startswith('1"')
            and line.text.count("1") == 1
            and letters(line.text)
            == letters(r.people[0]["name"] + "1" + r.people[1]["name"] + r.people[2]["name"])
            and letters(following.text).startswith("1" + letters(r.units[0]))
        ):
            u = r.people[-1]
            if u.get("affiliation") == r.units[0] and not u.get("markers"):
                proof = r.proof([line, following], "separate_postal_marker")
                proof.update(name=u["name"], previous=u["affiliation"])
                u["affiliation"] = None
                u["evidence"]["excluded_link"] = proof
                r.actions.append(proof)
                r.a.evidence["link_review"] = dict(
                    proof, reason=(f"第 {r.start} 页仅首位作者带编号，末位姓名后的数字另起一行，属于地址行。")
                )
        # A single printed byline in a two-name deposit. Keep the discrepancy
        # unresolved when the second deposit name has no other identified role.
        if (
            len(r.people) == 2
            and len(r.units) == 1
            and line.text.isupper()
            and j + 4 < len(first)
            and first[j + 4].text == "Résumé"
            and "@" in first[j + 3].text
            and "UNIVERSITY-" in following.text
        ):
            u = r.person(line.text)
            if not u or u.get("affiliation") != r.units[0]:
                continue
            other = next(x for x in r.people if x is not u)
            if other.get("page") == 1 and r.start == 2 and not other.get("affiliation"):
                title = _text(first[j + 1 : j + 3])
                if title.endswith(r.units[0]):
                    r.replace_unit(r.units[0], title, first[j : j + 4], "unabridged_department")
                rows = [t for t in r.a.first if t.text == other["evidence"].get("line")]
                r.a.evidence["link_review"] = dict(
                    r.proof([*first[j : j + 4], *rows], "separate_cover_names"),
                    reason=f"第 1 页存档列两人，第 {r.start} 页原刊仅列 {u['name']} 一人及其单位，另一人署名与机构均待核。",
                )
        if (
            j + 4 < len(first)
            and len(r.people) == 2
            and re.search(r"^par .+ et .+ \*$", line.text)
            and _ordered(r, line.text)
            and r.people[1].get("affiliation")
            and not r.people[0].get("affiliation")
        ):
            r.a.evidence["link_review"] = dict(
                r.proof([line], "single_final_asterisk"),
                reason=f"第 {r.start} 页仅末位署名后有星号，不能确定该说明同时适用于首位作者。",
            )
    if len(r.people) == 2:
        for p, rows in r.pages.items():
            for j, t in enumerate(rows):
                if t.text.startswith("Auteur correspondant : Dr ") and j >= 4:
                    lead = t.text.split("Dr ", 1)[-1].split(",")[0]
                    u = r.person(lead[0] + lead.split()[-1])
                    if not u or not u.get("affiliation") or u["affiliation"] not in t.text:
                        continue
                    if _ordered(r, rows[j - 4].text) and all(s in _text(rows[j - 3 : j]) for s in r.units):
                        r.rename(u, lead, [rows[j - 4], t])
                        if (
                            rows[j - 1].text.startswith("Institut ")
                            and rows[j - 2].text.rstrip(",") in r.units
                        ):
                            r.replace_unit(
                                rows[j - 2].text.rstrip(","),
                                _text(rows[j - 2 : j]).split(", Paris")[0],
                                rows[j - 2 : j],
                                "continued_department",
                            )
    # A multi-chapter report can give explicit attributions apart from its cover.
    if len(r.people) < 5 or not any(
        "quatre projets retenus" in t.text for rows in r.pages.values() for t in rows
    ):
        return

    def reverse(name):
        parts = name.split()
        return r.person(" ".join(parts[-1:] + parts[:-1]))

    for p in range(r.start, r.end + 1):
        if p in r.pages:
            rows = r.pages[p]
        else:
            rows = r.a.rows(p)
        for j, t in enumerate(rows[:12]):
            found = re.fullmatch(
                r"([A-ZÀ-Ÿ'-]+ [A-ZÀ-Ÿ][\wÀ-ÿ-]+) - (Université de .+, [A-Z]{3,10}, [A-Z]{3,10})", t.text
            )
            if found:
                r.link(reverse(found[1]), found[2], [t], "signed_chapter")
            if j + 3 >= len(rows):
                continue
            if (
                t.text.startswith("CENTRE ")
                and "Avec la participation de" in rows[j - 1].text
                and j >= 2
                and rows[j + 1].text.endswith("CNRS")
                and rows[j + 2].text == "Introduction"
            ):
                u = reverse(rows[j - 2].text.split(",")[0])
                unit = t.text.split(" - ")[0]
                if not u:
                    continue
                code = "".join(s[0] for s in unit.split())
                second = [
                    l for chunk in r.pages.values() for l in chunk if f"({u['name']}, {code}, CNRS)" in l.text
                ]
                if second:
                    r.link(u, unit, rows[j - 2 : j + 2] + second, "chapter_and_summary")
            if " et " in t.text and " – CENTRE " in t.text and " et " in rows[j + 1].text:
                group = [reverse(name) for name in re.split(r", | et ", t.text.split(" – ")[0])]
                if len(group) > 1 and all(u and not u.get("affiliation") for u in group):
                    r.a.evidence["link_review"] = dict(
                        r.proof(rows[j : j + 2], "multi_unit_chapter"),
                        reason=f"第 {p} 页章节署名将多位作者与两个研究单位合列，未按人分配，保留待核。",
                    )


def groups(r):
    _cover(r)
    if "author_affiliation" not in r.a.flags:
        return
    _shared(r)
    _signed(r)
    _contact_rosters(r)
    _independent_witnesses(r)
    _extended(r)
    from .french_scanned_marks import check

    check(r)
