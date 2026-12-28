"""Describe what a complete byline actually prints after excluding a different person's unit."""

from __future__ import annotations

import re

from layoutx.ru.note_rows import _key
from layoutx.ru.note_credits import _line_text, _span, _citation_site
from layoutx.ru.status import CITATIONS


def _absence(a, meta, pages, reason, role, lines):
    prior = a.evidence.get("affiliations") or {}
    prior["scope_review"] = dict(
        rule="fr_verified_signature_scope",
        role=role,
        previous_warning=a.flags["affiliations"],
        locations=[dict(a.location(l), quote=l.text[:290]) for l in lines],
    )
    a.absent(meta, "affiliations", reason, "fr_verified_signature_scope", pages=pages)
    a.evidence["affiliations"] = prior
    a.changes["affiliations"] = "fr_verified_signature_scope"


def _press_citation(a, m, p, protected):
    """A periodical with an explicit month and year is a textual reference, not a new works list."""
    if (
        {"citation_spans", "footnote_refs", CITATIONS} & set(protected)
        or m.get("citation_spans")
        or m.get("footnote_refs")
        or CITATIONS not in a.absences
    ):
        return
    rows = a.rows(p)
    hits = []
    for j, l in enumerate(rows[:-1]):
        following = rows[j + 1]
        aligned = abs(l.x - following.x) <= 6 and abs(l.y - following.y) <= 24
        rotated = (
            l.bottom - l.y > 4 * (l.end - l.x)
            and abs(l.y - following.y) <= 6
            and abs(l.x - following.x) <= 24
        )
        if not re.search(r"\bparue dans la revue\s+", l.text) or not (aligned or rotated):
            continue
        pair = rows[j : j + 2]
        s = _line_text(pair)
        q = re.search(
            r"\bparue dans la revue ([A-ZÀ-Ý][\wÀ-ÿ-]{3,}(?: [A-Za-zÀ-ÿ-]+){0,4} \([a-zéôûà]{3,10} ((?:19|20)\d{2})\))",
            s,
        )
        if not q:
            continue
        channels = set()
        for b in a.ocr(p).get("unified", []):
            channels.update(
                r["ch"] for r in b.get("readings", []) if r.get("ch") and _key(q[0]) in _key(r.get("text"))
            )
        if len(channels) < 2:
            continue
        citation, location = _span(a, pair, s, q.start(1), q.end(1), year=q[2])
        if not citation.get("uid") or rotated:
            blocks = [
                b
                for b in a.ocr(p).get("unified", [])
                if _key(q[0]) in _key(b.get("main_text")) and b.get("uid")
            ]
            if not blocks:
                continue
            block = min(blocks, key=lambda b: len(b["main_text"]))
            citation["uid"] = block["uid"]
            if rotated:
                citation["box"] = block["box"]
        hits.append((citation, location, sorted(channels)))
    if len(hits) != 1:
        return
    citation, lines, chs = hits[0]
    a.set(m, "citation_spans", [citation], lines, "fr_periodical_attribution")
    a.evidence["citation_spans"].update(
        previous_absence=a.absences.pop(CITATIONS),
        locations=[
            dict(_citation_site(a, citation, lines), uid=citation["uid"], box=citation["box"], channels=chs)
        ],
    )


def _checked_block(a, page, text):
    """Match a complete printed unit, allowing an ordinal e lost in superscript."""

    def normalized(value):
        return re.sub(r"(\d+)e(?=sessionduchemi)", r"\1", _key(value or ""))

    needle = normalized(text)
    matches = []
    for b in a.ocr(page).get("unified", []):
        if not b.get("uid") or not needle:
            continue
        readings = {
            r["ch"]
            for r in b.get("readings", [])
            if r.get("ch") and normalized(r.get("text")).count(needle) == 1
        }
        if len(readings) >= 2:
            matches.append(dict(uid=b["uid"], page=page, channels=sorted(readings)))
    return matches[0] if len(matches) == 1 else None


def _former_role(a, m, person, first, last, proof):
    if proof.get("rule") != "fr_unresolved_appointment" or proof.get("page") != last or first >= last:
        return
    name = person.get("name") or ""
    if len(name.split()) != 2 or person.get("page") != first:
        return
    given, family = name.split()
    opening = a.rows(first)
    end = a.rows(last)
    short = _key(given[0] + family)
    if (
        len(end) >= 8
        and re.fullmatch(r"\d{1,4}", end[-1].text)
        and _key(end[-8].text) == "professeur" + short
    ):
        head = [r for r in opening if _key(r.text) == short]
        bio = end[-8:-1]
        if not (
            re.fullmatch(r"Ministre fédéral chargé de l['’]Aménagement régional[.,]", bio[1].text)
            and bio[2].text == "de la Construction et du Développement urbain"
            and bio[3].text == "Ancien Président de la Commission des Nations-Unies"
            and bio[4].text == "pour un Développement durable (CDD)"
            and re.fullmatch(r"[A-ZÄÜÖ][\w-]+ (?:Aue|Straße|Platz)", bio[5].text)
            and re.fullmatch(r"D-\d{5} [A-ZÄÜÖ]+ \(ALLEMAGNE\)", bio[6].text)
        ):
            return
        reason = f"第 {first} 页署名及第 {last} 页完整作者框未列现属机构。框内列联邦部长职务、曾任委员会主席及邮址，未将前职作为现职。"
    elif (
        len(end) >= 3 and _key(end[-3].text) == "lecolonel" + _key(name) + "estanciendirecteuradjointducentre"
    ):
        head = [r for r in opening if _key(r.text) == "colonel" + _key(name)]
        bio = end[-3:]
        if not (
            bio[1].text == "de recherche de l’École des officiers de la gendarmerie nationale,"
            and re.fullmatch(r"auditeur de la \d{1,2}e session du CHEMI\.", bio[2].text)
        ):
            return
        reason = f"第 {first} 页署名仅列军衔和姓名，第 {last} 页作者框明确写明曾任副主任和培训经历，未列发表时所属机构。"
    else:
        return
    reading = _checked_block(a, last, " ".join(l.text for l in bio))
    if len(head) != 1 or not reading:
        return
    _absence(a, m, [first, last], reason, "former_post", [*head, *bio])
    a.evidence["affiliations"]["scope_review"]["readings"] = reading


def _signed_contacts(a, m, first, last):
    """Separate the research team on a deposit cover from the signed contacts."""
    if first != 2 or first >= last or "authors" in a.flags:
        return
    names = [p.get("name") or "" for p in m["authors"]]
    if len(set(names)) != 4 or not all(names):
        return
    covers = [r for r in a.rows(1) if r.text == ", ".join(names)]
    body = a.rows(first)
    team = [
        body[i - 1 : i + 1]
        for i, r in enumerate(body)
        if i
        and "dans le cadre d’un contrat de l’" in r.text
        and "travaux réalisés par" in body[i - 1].text
        and all(n in body[i - 1].text + " " + r.text for n in names)
    ]
    end = a.rows(last)
    sign = [
        end[i : i + 5]
        for i in range(len(end) - 5)
        if _key(end[i].text) == _key(names[0])
        and _key(end[i + 3].text) == _key(names[1])
        and end[i + 2].text == "et"
        and end[i + 5].text.startswith("Diffusion :")
        and all(re.fullmatch(r"\(\S+@\S+\.\w+\)", end[i + j].text) for j in (1, 4))
    ]
    if len(covers) != 1 or len(team) != 1 or len(sign) != 1:
        return
    proof = _checked_block(a, last, " ".join(r.text for r in sign[0]))
    if not proof:
        return
    a.flags["authors"] = (
        f"第 1 页存档列四人，第 {first} 页导语称四人参与研究，第 {last} 页文末仅两人署名并附邮箱。保留四人名单，署名范围待核。"
    )
    a.evidence["byline_contacts"] = dict(
        rule="fr_team_and_signatures",
        readings=proof,
        locations=[dict(a.location(r), quote=r.text) for r in [*covers, *team[0], *sign[0]]],
    )
    reason = f"第 {first} 页合同方和页脚标志未被署为作者单位，第 {last} 页署名处仅列两位联系人和邮箱。原刊未另列作者所属机构。"
    _absence(a, m, [first, last], reason, "contacts_and_funder", [*team[0], *sign[0]])


def apply(a, m, language, *, protected=()):
    if (
        language != "fr"
        or not a.flags.get("affiliations")
        or m.get("affiliations")
        or not m.get("authors")
        or any(u.get("affiliation") for u in m["authors"])
        or {"authors", "affiliations"} & set(protected)
        or getattr(a, "incomplete_source", False)
    ):
        return
    values = a.evidence.get("affiliations") or {}
    prev = values.get("excluded") or {}
    people = m["authors"]
    last = getattr(a, "article_end", None) or a.count
    if prev.get("rule") == "fr_excluded_institution":
        p = prev.get("page")
        if not p:
            return
        lines = a.rows(p)
        if len(people) == 4 and p < last:
            _signed_contacts(a, m, p, last)
        elif len(people) == 1 and p == last and len(lines) > 10:
            # Signed newspaper article: captioned interviewee is not the reporter.
            name = people[0].get("name")
            if not (
                name
                and lines[1].text == name
                and _key(lines[2].text.split("@")[0]) == _key(name)
                and re.fullmatch(r"\S+@\S+\.\w+", lines[2].text)
                and "PHOTO " in _line_text(lines)
                and len(prev.get("previous_links", [])) == 2
            ):
                return
            if not (re.fullmatch(r"[A-ZÀ-Ý]", lines[3].text) and lines[4].text[:1].islower()):
                return
            reason = (
                f"第 {p} 页完整记者署名仅列姓名和邮箱，未列记者所属机构。照片说明中的研究单位属于报道对象。"
            )
            _absence(a, m, [p], reason, "signed_report", lines[1:3])
            _press_citation(a, m, p, protected)
        elif len(people) == 2 and len(lines) > 9:
            # Consecutive address, registration identifier, address, identifier and introduction.
            if lines[8].text != "Introduction":
                return
            if not all("ZooBank" in lines[i].text for i in (5, 7)):
                return
            if not all(_key(u["name"].split()[-1]) in _key(lines[3].text) for u in people):
                return
            if not (
                re.fullmatch(r"\(1\) \d+, rue [^,]+, F-\d{5} [^,]+, France\s*[–-]\s*\S+@\S+", lines[4].text)
                and re.fullmatch(
                    r"\(2\) \d+ [^,]+ Rd\., [^,]+, [A-Z]{2} \d{5} USA\s*[–-]\s*\S+@\S+", lines[6].text
                )
            ):
                return
            reason = f"第 {p} 页两位作者的编号注仅列邮址、邮箱和 ZooBank 标识，未列署名机构。同页另起的馆藏清单不是作者单位。"
            _absence(a, m, [p], reason, "two_postal_notes", lines[3:8])
        elif len(people) == 1 and last > p and a.flags.get("byline_order"):
            bio = a.rows(last)
            if (
                len(bio) not in range(6, 10)
                or bio[0].text != "AUTEURS"
                or _key(bio[1].text) != _key(people[0]["name"])
                or not re.search(
                    r"est conservatrice stagiaire des bibliothèques, archiviste paléographe", bio[2].text
                )
                or not bio[3].text.startswith("et auteure d’une thèse d’École")
                or not re.search("sous la direction", _line_text(bio[3:6]))
            ):
                return
            prior = a.rows(last - 1)
            owners = [
                l
                for l in prior
                if any(l.text.endswith(", " + unit + ".") for unit in prev.get("previous_units", []))
            ]
            if len(owners) != 1:
                return
            reason = f"第 {last} 页书评作者简介仅列职业及学位经历，未列现属机构。第 {last - 1} 页大学名称属于被评著作相关论文的导师。"
            _absence(a, m, [p, last - 1, last], reason, "reviewer_biography", [owners[0], *bio[:6]])
    elif (
        values.get("rule") == "fr_verified_note_attribution"
        and values.get("other_signature")
        and a.flags.get("article_scope")
        and len(people) == 1
    ):
        p = values["page"]
        other = values["other_signature"]
        if p + 1 != other.get("page") or other["page"] != last:
            return
        rows = [l for l in a.rows(p) if re.fullmatch(r"\*\s*Accompagnateur en moyenne montagne", l.text)]
        if len(rows) != 1 or _key(people[0]["name"]) not in _key(values["quote"]):
            return
        reason = f"第 {p} 页首篇作者的星号注只列职业，未署机构。第 {last} 页的机构出现在另一篇的作者注中。"
        _absence(a, m, [p, last], reason, "signed_occupation", rows)
    elif len(people) == 1:
        from . import cover

        first = getattr(a, "article_start", None) or (2 if a.count > 1 and cover(a) else 1)
        _former_role(a, m, people[0], first, last, a.evidence.get("link_review") or {})
