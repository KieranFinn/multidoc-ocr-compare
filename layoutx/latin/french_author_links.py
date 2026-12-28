"""Cross-check disputed French bylines against signed paragraphs and address blocks."""

from __future__ import annotations

import re
import unicodedata as ud

from layoutx.ru.source import join


def fold(text):
    return "".join(c for c in ud.normalize("NFD", text.casefold()) if not ud.combining(c))


def letters(text):
    return re.sub(r"[^a-z0-9]", "", fold(text))


def _alias(name):
    # Match original and abbreviated names. A bare family name never suffices.
    bits = re.findall(r"[a-z]+", fold(name))
    if len(bits) < 2:
        return set()
    return {
        "".join(bits),
        bits[0][0] + "".join(bits[1:]),
        bits[0][0] + bits[-1],
        "".join(x[0] for x in bits[:-1]) + bits[-1],
    }


def _text(rows):
    return join(l.text for l in rows)


class Review:
    def __init__(self, a, meta):
        self.a, self.meta = a, meta
        self.people = meta["authors"]
        self.units = meta.get("affiliations") or []
        self.start = getattr(a, "article_start", None) or (
            2 if a.count > 1 and any("To cite this version" in l.text for l in a.first) else 1
        )
        self.end = getattr(a, "article_end", None) or a.count
        pages = sorted(
            set(range(self.start, min(self.start + 6, self.end + 1)))
            | set(range(max(self.start, self.end - 4), self.end + 1))
        )
        self.pages = {p: a.rows(p) for p in pages}
        self.actions = []

    def person(self, name):
        value = letters(name)
        matches = [u for u in self.people if value in _alias(u["name"])]
        return matches[0] if len(matches) == 1 else None

    def proof(self, rows, rule):
        proof = dict(self.a.location(rows), rule="fr_" + rule, quote=_text(rows)[:580])
        if len(rows) > 1:
            proof["witnesses"] = [dict(self.a.location(l), quote=l.text[:280]) for l in rows]
        return proof

    def link(self, u, unit, rows, rule, *, correct=False):
        if not u or not rows or not unit or (u.get("affiliation") and not correct):
            return
        unit = unit.strip(" ,.;")
        old = u.get("affiliation")
        if not 3 <= len(unit) <= 265 or "@" in unit or letters(unit) not in letters(_text(rows)):
            return
        unit = next((s for s in self.units if letters(s) == letters(unit)), unit)
        if old == unit:
            return
        proof = self.proof(rows, rule)
        proof.update(text=unit, name=u["name"])
        if old:
            proof["previous"] = old
        u["affiliation"] = unit
        u["evidence"]["verified_affiliation"] = proof
        if unit not in self.units:
            self.units.append(unit)
            self.a.evidence.setdefault("affiliations", {}).setdefault("notes", []).append(proof)
            self.a.changes["affiliations"] = proof["rule"]
        self.actions.append(proof)

    def replace_unit(self, old, new, rows, rule):
        if not old or old not in self.units or old == new or letters(new) not in letters(_text(rows)):
            return
        prior_index = self.units.index(old)
        for u in self.people:
            if u.get("affiliation") == old:
                self.link(u, new, rows, rule, correct=True)
        if not any(u.get("affiliation") == old for u in self.people):
            self.units.remove(old)
            if new not in self.units:
                proof = dict(self.proof(rows, rule), text=new, previous=old)
                self.a.evidence.setdefault("affiliations", {}).setdefault("notes", []).append(proof)
            elif self.units.index(new) > prior_index:
                self.units.remove(new)
            if new not in self.units:
                self.units.insert(prior_index, new)
            self.a.changes["affiliations"] = "fr_" + rule

    def rename(self, u, name, rows):
        if not u or name == u["name"] or letters(name) not in letters(_text(rows)):
            return
        proof = self.proof(rows, "verified_signature")
        proof.update(previous=u["name"], name=name)
        u["name"] = name
        u.update(self.a.location(rows))
        u["evidence"]["verified_name"] = proof
        self.actions.append(proof)

    def finish(self):
        if self.actions:
            self.a.changes["authors"] = "fr_signed_affiliations"
            self.a.evidence.setdefault("authors", {})["signed_affiliations"] = self.actions
            self.meta["affiliations"] = self.units
            source = self.a.evidence.setdefault("affiliations", {})
            if "notes" in source:
                old = [item for item in source["notes"] if item["text"] not in self.units]
                if old:
                    source.setdefault("prior_notes", []).extend(old)
                source["notes"] = [item for item in source["notes"] if item["text"] in self.units]
                if old and source["notes"]:
                    source["previous_location"] = {
                        k: source[k]
                        for k in ("page", "page_end", "box", "uid", "rule", "quote")
                        if k in source
                    }
                    first = source["notes"][0]
                    source.update(
                        {k: first[k] for k in ("page", "box", "uid", "rule", "quote") if k in first}
                    )
                    source["page_end"] = max(n["page"] for n in source["notes"])
            previous = source.pop("links", {})
            if previous:
                source["previous_links"] = previous
            links = {}
            for j, u in enumerate(self.people):
                proof = u["evidence"].get("verified_affiliation")
                if proof:
                    links[str(j)] = proof["rule"]
                elif u.get("affiliation") and str(j) in previous:
                    links[str(j)] = previous[str(j)]
            if links:
                source["links"] = links
            if all(u.get("affiliation") for u in self.people):
                self.a.flags.pop("author_affiliation", None)
                self.a.evidence.pop("author_affiliation", None)
        if self.a.flags.get("author_affiliation") and not self.a.evidence.get("link_review"):
            from .french_link_review import explain

            explain(self)


# Signed professional lines. Bound the wording at the next position, author or address.
_ROLES = [
    r"(?i:élue?|chargée? de mission au)\s+((?:Chambres? d['’][A-Za-zé]+|[A-Z]{4,10}))\b",
    r"maître d['’]enseignement\s+([A-Z]{3,9}),\s*chercheur associé",
    r"psychanalyste et chercheur associé au ([A-Z]{3,12})\.",
    r"MCF\s+([A-Z]{3,10},\s*[A-Z][a-zéè-]{3,20})$",
    r"(?:Chargé|Responsable) de [^@]{5,105},\s+([A-Z]{4,10}[-–][A-Z][a-zé-]{2,20})\b",
    r"(?:Directeur technique|Head of [\w ]{4,45})\s+([A-Z]{2,15} (?:Consultants|[A-Z]{4,15}))\b",
    r"Directeur (?:du |de [Il]['’])([A-Z](?:\s*\.\s*[A-Z]){3}\s*\.(?:-[A-Z][a-z]+)?)",
    r"(?:Maître de conférences HDR|maître de conférences),\s+([A-Z]{3,7} [A-Z][a-z]+(?:, [A-Z]+-? M@rsouin)?)",
    r"Sociologue à l['’](université de [^,]{6,65} \([A-Z]{2,8}\))",
    r"Stagiaire [^@]{2,60} du ([A-Z]{3,8} de [A-Z][^0-9,]{3,30})(?= \d|$)",
    r"Attaché temporaire d['’]Enseignement et de Recherche\s+([A-Z]{3,8})\s+Campus",
    r"(?:elle|il) exerce au sein de ([A-Z][A-Za-zÀ-ÿ-]{3,32}),\s+atelier de",
]
_ROLES = [re.compile(r) for r in _ROLES]


def _signed_roles(r):
    for p, lines in r.pages.items():
        for j, l in enumerate(lines):
            if not l.text or len(l.text) > 150 or l.text.startswith(("http", "©")):
                continue
            # A note may give a direct assignment for several names at once.
            block = re.search(r"([\w .’'-]+) et ([\w .’'-]+) sont [a-zé ]{4,45} chez (.{3,80})$", l.text)
            if block:
                one, two = r.person(block[1]), r.person(block[2])
                if one and two and one is not two and re.search(r" & |SAS\b|SARL\b", block[3]):
                    for u in (one, two):
                        r.link(u, block[3], [l], "joint_employment", correct=True)
            for u in r.people:
                if u.get("affiliation"):
                    continue
                text = letters(l.text)
                if not any(
                    text.startswith(s) or text.endswith(s) or ("et" + s + "psychanalyste") in text
                    for s in _alias(u["name"])
                ):
                    continue
                part = lines[j : j + 5]
                # Intervening names end the owner’s card, even within a shared column.
                for k, other in enumerate(part[1:], 1):
                    if any(
                        letters(other.text).startswith(s)
                        for b in r.people
                        if b is not u
                        for s in _alias(b["name"])
                    ):
                        part = part[:k]
                        break
                for k in range(1, len(part) + 1):
                    raw = _text(part[:k])
                    if len(raw) > 440:
                        break
                    for pattern in _ROLES:
                        found = pattern.search(raw)
                        if found:
                            name = found[1].split(", ")[0] if "@" in found[1] else found[1]
                            name = re.sub(r"\s*\.\s*", ".", name)
                            r.link(u, name, part[:k], "signed_profession")
                            break
                    if u.get("affiliation"):
                        break


def _cards(r):
    for p, lines in r.pages.items():
        for j, line in enumerate(lines[:-1]):
            name = line.text.strip(" ,.*\x02()")
            if len(name) > 80:
                continue
            u = r.person(name)
            if not u:
                continue
            after = lines[j + 1 : j + 8]
            if not after or after[0].y < line.y - 3:
                continue
            if len(name.split()) == 2 and letters(after[0].text) == letters(" ".join(name.split()[::-1])):
                after = after[1:]
            text = _text(after)
            if re.match(r"^CERAPS\s+\(UMR-CNRS \d+\)$", after[0].text) and "@" in text:
                r.link(u, after[0].text, [line, after[0]], "signature_research_unit", correct=True)
            if u.get("affiliation"):
                continue
            # Pairs of author/address lines and signed roles in bounded contact panels.
            for pattern in (
                r"^Forestry Officer (Forest Department Food and Agriculture Organization of the United Nations)\b",
                r"^Chef de la Division [^,]{3,65} (Haut-Commissariat [^@0-9]{10,110})\s+\d",
                r"^Chef de Service [^,]{3,80} (Direction Générale [^@]{5,125}République [A-Z][a-z]+)\s+\d",
                r"^(Unité [\w ,é]{6,90} INRA) F-\d",
                r"^([A-Z][a-z]{3,25} [A-Z][a-z]{3,25}) CONTACT\b",
                r"^([A-Z]{3,8} – Centro de [^,]{3,40}, Dpto\. [^,]{4,40}), Ctra\.",
            ):
                if match := re.search(pattern, text):
                    for n in range(1, len(after) + 1):
                        if letters(match[1]) in letters(_text(after[:n])):
                            r.link(u, match[1], [line, *after[:n]], "author_address_card")
                            break
                    break


def apply(a, meta):
    """Refine disputed author links only. Missing evidence leaves the review flag intact."""
    if getattr(a, "language", None) != "fr":
        return
    people = meta.get("authors") or []
    if not people or any(
        (u.get("evidence") or {}).get("parser") not in ("fr_byline", "fr_signed_thesis_byline")
        for u in people
    ):
        return
    # The footnote parser skips existing notes on a second pass. Repeat only
    # its byline check if the *same* signed thesis is still visible in print.
    notes = meta.get("footnote_refs") or []
    if (
        len(people) == 1
        and "affiliations" in a.absences
        and len(notes) == 1
        and notes[0].get("num") == "*"
        and notes[0].get("anchor")
        and re.search(r"\b(?:Mémoire|Thèse)\b", notes[0].get("raw") or "")
    ):
        from .french_note_callouts import _signed_thesis, _thesis_byline

        first = getattr(a, "article_start", None) or notes[0]["anchor"].get("page")
        thesis = _signed_thesis(a, first) if first else None
        if thesis and thesis[0][1] == notes[0]["raw"]:
            _thesis_byline(a, meta, thesis)
    if not set(a.flags).intersection({"author_affiliation", "affiliations", "byline_order"}):
        return
    from .french_signature_groups import groups
    from .french_link_review import screen

    r = Review(a, meta)
    if screen(r):
        return
    if "author_affiliation" in a.flags:
        _signed_roles(r)
        _cards(r)
    groups(r)
    r.finish()
