"""Review French affiliations against signed columns, biographies and citations.

The first pass is deliberately multilingual.  Here a note still has its original
rows, so fragments taken from an adjacent column or a bibliography can be
discarded before they produce a link to a person.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import replace

from .affiliations import CONTACT, STOP, Note, _head, _join_column, _org, fold, tidy
from .links import _signature, _simple

# A thesis citation often begins on the previous line, with only "doctorat,
# Université ..." on the line that happened to match. Some scans lose the è.
_CITE = re.compile(
    r"(?i)\b(?:th[èe~]?se(?:s)?\b|dissertation|doctorat\b|docteur[- ]ing[ée]nieur|"
    r"thesis|(?:ph\.?\s*d\.?|dipl[oô]m[ée]e?)\s+de\s+l['’ʼ]|"
    r"ing[ée]nieur,\s+universit[ée].{0,70}\(\d{4}\)|"
    r"(?:annuaire|bulletin)\s+(?:de |du |d['’ʼ])|"
    r"r[ée]f[ée]rences bibliographiques|(?:pp?\.\s*\d|[ée]ds?\)|\d+\s+p\.)|"
    r"pr[ée]sent[ée]e? et soutenu|actes du colloque|sous la direction de)\b"
)
_DEGREE = re.compile(
    r"(?i)\b(?:dipl[oô]m[ée]e?|ancien(?:ne)? [ée]l[èe]ve|docteur(?:e)?\s+(?:en [^,.;]{2,66} )?"
    r"|ph\.?\s*d\.?)\s*de\s+(?:l['’ʼ]|la )?$"
)
_UNRELATED = re.compile(
    r"(?i)(?:^(?:photo\b|clich[ée]\b|type d[ée]pos[ée]|l[ée]gende\b|illustration\b|"
    r"texte sur la mission|extrait d['’]une [ée]tude|lors de la |l['’]association .{0,60} renvoie |"
    r"professeur [A-ZÀ-Ý-]+ qui est|dans son m[ée]tier |fragmentarium de )|"
    r"\b(?:ph\. and drawing |est ancien directeur|ou les universit[ée]s\)|"
    r"en collaboration avec (?:Mme|M\.|Monsieur|Madame)|(?:mis|mise|d[ée]velopp[ée]e?) avec l['’]|"
    r"annuaire de l['’ʼ][ée]cole|(?:type|sp[ée]cimen) d[ée]pos[ée]|le devenir de la |"
    r"pour (?:toute |plus d['’])?information compl[ée]mentaire)\b)"
)
_PROSE = re.compile(
    r"(?i)\b(?:renvoie [àa]|proc[èe]de [àa]|se situe|est incon\w*|a exploit[ée]|"
    r"a toujours [ée]t[ée]|et ayant |en terme[s]? de|gr[âa]ce [àa]|au programme [«\"]|"
    r"au service de la libert[ée]|service de la libert[ée]|et de l['’]ind[ée]pendance|"
    r"dirig[ée] [àa] l['’][ée]poque|ou en lyc[ée]e|d[ée]veloppe une activit[ée]|"
    r"les informations recueillies|lors de la |d[ée]partement [àa] probl[èe]me|"
    r"la mise en|qui portaient|au cours des|et le management de|(?:photo|dessin)\s+[A-Z]\.)"
)
_OTHER = re.compile(
    r"(?i)(?:^|\s)(?:[ée]diteur(?:s)?|comit[ée] (?:de r[ée]daction|scientifique)|"
    r"conseil de r[ée]daction|r[ée]dact(?:eur|rice)s? en chef|"
    r"pour toute information compl[ée]mentaire|missionn[ée]e? par|"
    r"autoris[ée] (?:l['’])?acc[èe]s|(?:acc[èe]s|pr[êe]t) aux .{0,25}collections)\b"
)
_ADDRESS = re.compile(
    r"(?i)(?:^|\s|,)(?:"
    r"(?:\d+\s*(?:bis|ter|[ab])?[,.]?\s+)?(?:impasse|allee|all[ée]e|parvis|boulevard|"
    r"avenue|route|rue|domaine de|viale|via|chemin|c\.so|ctra\.|b[âa]timent)\b|"
    r"\d{1,4}\s*(?:bis|ter)\b|(?:tour|case|anthropole)\s+\d+\b|"
    r"(?:pavillon|knowledge spa|zone de|pol[ií]gono industrial)\s+(?=[a-zÀ-ÿ])|"
    r"[A-Za-zÀ-ÿ]+(?:strasse|straße)\b|(?:ETH[- ]Zentrum|CH-\d{4})|"
    r"\d+\s+(?:[\w-]+\s+){1,3}(?:Drive|Street|House|Hall|Lane|Road|Park)\b|"
    r"(?<!UR )(?<!UMR )(?<!EA )(?<!CNRS )\d{2,4}\s+(?-i:[A-ZÀ-Ý]{4,},\s*[A-ZÀ-Ý][\w-]+ [A-ZÀ-Ý])|"
    r"(?<!UR )(?<!UMR )(?<!EA )(?<!CNRS )\d{2,4} [A-Z] [A-Z][a-z]+ [A-Z]|"
    r"m[ée]l\b|IDREF\b|Pl\.?$|Ctra\.\s|BP\s*\d+\b|Chariae\s+|ZAC du\b|"
    r"(?:[\w-]+ ){1,2}Lodge\b)"
)
_TAIL = re.compile(
    r"(?i)(?:,\s*|\s+)(?:o[ùu] (?:il|elle) |puis de |historien(?:ne)? de |"
    r"titulaire d['’]|auditeur de |chercheur sp[ée]cialis[ée]|portant sur |"
    r"charg[ée]e? de mission |docteure? en |ancien(?:ne)? [ée]l[èe]ve |"
    r"(?-i:Projet de recherche |Peut-on )|"
    r"au moment de |r[ée]dacteur en chef|directeur de la |"
    r"(?-i:[ÀA]u cours |[ÀA]u$)|(?:\*+\s*){2}|[àa] [\w-]+ et dans )"
)
_END = re.compile(r"(?i)(?:\s+(?:et|ou)|[ ,;]*[?*]|(?:\s|,)+)$")


def _raw(note):
    return tidy(" ".join(l.text for l in note.rows)).lstrip(" —–-*#")


def _adjacent(a, line):
    rows = a.ocr_lines(line.page) if line.block < 0 else a.lines(line.page)
    j = next((j for j, r in enumerate(rows) if r == line), None)
    if j is None:
        return "", ""
    return (
        " ".join(r.text for r in rows[max(0, j - 3) : j])[-270:],
        " ".join(r.text for r in rows[j + 1 : j + 3])[:135],
    )


def _invalid(a, note, journal, head):
    raw = _raw(note)
    value = note.value
    core = fold(value)
    line = note.rows[0]
    # Do not confuse a journal's running footer with the legal entity of the
    # same name. A signed office or a marked address can establish the latter.
    if (
        journal
        and len(journal) >= 8
        and core.startswith(journal)
        and (
            re.search(r"(?i)\bt\.\s*[IVXL\d]+\b|\bn[º°]\s*\d|\bdu \d|en terme|est incon", raw)
            and not re.search(r"(?i)adresse|président|\d+\s*,?\s*rue", raw)
        )
    ):
        return True
    if re.match(r"(?i)^institut\s*\([^)]+\)$", value) and not note.people:
        return True
    if (
        _PROSE.search(value)
        or _UNRELATED.search(raw[:260])
        or re.search(
            r"(?i)\bou les universit[ée]s\)|^.{1,38}\s+\d+\s+p\.\s*$|(?:et|ou) (?:les )?universités\)|"
            r"\bextrait d['’]une [ée]tude|\b(?:huile sur|aquarelle sur|gravure sur|photographie de)\b|"
            r"\b\d{1,3}\s*[x×]\s*\d{1,3}\s*(?:cm|mm)\b",
            raw[:180],
        )
    ):
        return True
    if re.search(
        r"(?i)(?:^d[ée]partement [àa] probl[èe]me|^chaire de recherche sur |"
        r"^univ\..*, [A-Z]{2}$|^polytechnique$|\bphoto [a-z]\.|"
        r"^(\w+) \([A-Z]$|, (?:chose|gr[âa]ce [àa])$)",
        value,
    ):
        return True
    if re.search(
        r"(?i)\b(?:p[ée]riode qui|(?:développe|exerce) une activité|"
        r"qui portaient|, a exploité|r[ée]alis[ée]e? dans le cadre|"
        r"financement du minist[èe]re|ancien directeur adjoint)\b",
        raw[:160],
    ):
        return True
    j = raw.lower().find(value[:22].lower())
    if j >= 0 and _DEGREE.search(raw[:j]):
        return True
    if note.reason not in {"signature", "contact"}:
        # The first visible page of a scan can contain an unsigned narrative
        # rather than a byline. An obituary often names several schools.
        if not note.code and not note.people and "@" not in raw:
            if re.search(
                r"(?i)^\s*au mus[ée]e|apr[èe]s le concours|il suivit les cours|"
                r"et de [A-ZÀ-Ý]\w+ [A-ZÀ-Ý]\w+ [àa] l['’]",
                raw,
            ):
                return True
            if (
                line.page > 1
                and not any(r.page == line.page for r in a.byline_rows)
                and any(re.match(r"(?i)^in memoriam\b", r.text) for r in a.rows(line.page)[:6])
            ):
                return True
        return False
    prev, after = _adjacent(a, line)
    if _OTHER.search(prev[-128:]) or _OTHER.match(raw[:70]):
        return True
    if re.search(r"(?i),\s*M(?:me)?\.\s+[A-Z][.\s].{1,90},\s*direct(?:eur|rice)", raw):
        return True
    # A signed biographical paragraph can mention the author's thesis after
    # their appointment. Only inspect the prefix through the candidate itself.
    if j >= 0:
        lead = raw[:j]
    else:
        lead = raw[:70]
    if _CITE.search(lead) or re.search(
        r"(?i)^\s*(?:de )?doctorat\b|^Ph\.\s*D\.\s*Thesis|"
        r"^ing[ée]nieur, .{0,60}\((?:19|20)\d\d\)",
        raw,
    ):
        return True
    if (
        line.page > head
        and not note.code
        and not re.search(
            r"@|(?:professeur|chargée?|doctorante?|"
            r"maître de|chercheu\w*)\b",
            raw[:128],
            re.IGNORECASE,
        )
    ):
        if re.search(
            r"(?i)th[èe~]?se\s*(?:de|pour le)?\s*$|dissertation,.{1,80}$|"
            r"r[ée]f[ée]rences bibliographiques.{0,65}$",
            prev,
        ):
            return True
        if re.search(r"(?i)\b(?:pp?\.\s*\d|[ée]ds?\)|\d+\s+p\.)", raw[: max(90, j + len(value) + 22)]):
            return True
        if value.endswith(", Paris") and re.search(r"\b(?:19|20)\d\d,\s*p\.", after):
            return True
    return False


def _clean(value, journal, authors):
    value = _TAIL.split(_ADDRESS.split(value, maxsplit=1)[0], maxsplit=1)[0]
    value = re.split(r"(?i),\s*(?:B\.?\s*P\.?\s*\d|F[- ]\d{5}|\d+\s+(?:rue |chemin ))", value)[0]
    value = re.sub(r"(?<=\))\s+(?=[A-ZÀ-Ý]{3,} UMR\s*\d)", ", ", value)
    value = re.sub(r"(?<=\w),{2,} ", ", ", value)
    value = re.sub(r"(?i)(?<=\))\s*directeur de l['’]axe\s+", ", ", value)
    value = re.split(r"(?<=\w)\s+(?=Visiting Professor)|(?<=\))\s+(?=[A-ZÀ-Ý].{13,130} : )", value)[0]
    value = re.sub(r"\s*\(\*\)\s*(?=,|$)", "", value)
    # OCR sometimes replaces a diacritic, e.g. ł by l. In an English byline
    # keep the institute, never the leading first name and uppercase surname.
    value = re.sub(r"^(?:[A-ZÀ-Ž][\w-]+ ){1,2}[A-ZÀ-ŻŁ-]{4,} (?=Institute |Department )", "", value)
    # A following author's name is sometimes reversed or is all capitals.
    for author in authors:
        name = author.get("name", "")
        parts = re.findall(r"[^\W\d_]+", name)
        if len(parts) < 2 or len(parts[0]) < 2:
            continue
        forms = [r"[\s-]+".join(map(re.escape, ws)) for ws in (parts, parts[-1:] + parts[:-1])]
        m = re.search(r"(?i)\b(?:" + "|".join(forms) + r")\b", value)
        if not m:
            continue
        if m.start() > 7 and not value[m.end() :].lstrip().startswith(")"):
            value = value[: m.start()]
        elif not m.start() and _org(value[m.end() :]):
            value = value[m.end() :]
    value = re.split(r"(?<! et)(?<! de)\s+(?=[A-ZÀ-Ý][a-zà-ÿ-]{2,} [A-ZÀ-Ý-]{4,} - [A-ZÀ-Ý])", value)[0]
    value = re.sub(
        r"(?i),\s*(?:analyste au sein du|chercheur au|chargé de recherche et de documentation au)\s+",
        ", ",
        value,
    )
    value = re.sub(r"(?i)\s*et enseignante? à l['’]", ", ", value)
    value = _END.sub("", value).strip(" ;*–—-,.:")
    value = re.sub(
        r"(?<=\w) Universit([ée]) (?:[dD]e |[dD][’'])",
        lambda m: ", " + m[0].lstrip() if value.startswith("Université ") else m[0],
        value,
    )
    value = re.sub(r"(?i)\s+([A-ZÀ-Ý]{1,2}\s+)?(?:CAPES|CNPq)\s*[-/].*$", "", value)
    value = re.sub(r"^(Université d[eu] [\w-]+)(, .+?), \1$", r"\1\2", value)
    if (
        journal
        and len(journal) >= 10
        and fold(value).endswith(journal)
        and not re.match(r"(?i)^(?:association|société|revue)\b", value)
    ):
        for m in re.finditer(r"\s+", value):
            if fold(value[m.end() :]) == journal and m.start() > 10:
                value = value[: m.start()]
                break
    while value.endswith(")") and value.count(")") > value.count("("):
        value = value[:-1].strip()
    if "(" in value and value.count("(") > value.count(")"):
        value = value.rsplit("(", 1)[0].strip()
    return value.rstrip(" ,;:-")


def _filtered(a, meta, notes):
    journal = fold((meta.get("journal") or {}).get("value") or "")
    head = _head(a)
    authors = meta["authors"]
    title = fold((meta.get("title") or {}).get("value") or "")
    kept = []
    for note in notes:
        if note.code and re.search(r"(?i)\bdocteure? en ", _raw(note)):
            raw = _raw(note)
            # The same signed note can state both the granting institution
            # and where the person is currently employed.
            role = next((r for r in _BIO.finditer(raw) if r[0].lower().startswith("professeur")), None)
            if role and (position := _office(raw[role.end() :])):
                note = replace(note, value=position)
        if _invalid(a, note, journal, head):
            continue
        note = _unbreak(a, note)
        value = _clean(_restore_prefix(note), journal, authors)
        if title:
            for gap in re.finditer(r"\s", value):
                tail = fold(value[gap.end() :])
                if (
                    gap.start() > 13
                    and len(tail) > 22
                    and tail[:28] in title
                    and not re.search(r"(?i) (?:de|du|des|et|d['’])$", value[: gap.start()])
                ):
                    value = value[: gap.start()].rstrip(" -,:")
                    break
        if len(fold(value)) >= 3:
            kept.append(replace(note, value=value))
    return kept


# A signature can be in a margin only a few words wide. Aligned text lines
# crossing the whole page would splice these words into the main paragraph.
_UNIT_START = re.compile(
    r"(?i)^(?:universit[ée]s?\b|(?:(?:[a-zÀ-ÿ-]+ )?university of |(?:haute )?[ée]cole\b|"
    r"institut(?:e)?\b|laboratoire\b|section de |conservatoire\b|service (?:de |des |d['’])|"
    r"syndicat\b|association\b|(?:(?:national|european) )?cent(?:re|er) (?:de |for |d['’]|national)|"
    r"conseil g[ée]n[ée]ral\b|projet (?:r[ée]gional|europ[ée]en)\b|"
    r"ministeri(?:um f[üu]r|o de)\b|[aá]rea de |centre de |facult[ée] de |"
    r"(?-i:[A-ZÀ-Ý]{2,}(?:[- ][A-Z]{2,})* (?:RESEARCH\b|\((?:EA|UMR|UR)\s*\d|\w+ Business School))))"
)
_ROLES = re.compile(
    r"(?i)^(?:ing[ée]nieur|technicien|chef de |(?:head|director) of |professeure?|"
    r"pr[ée]sident(?:e)?|chercheu(?:r|se)|doctorant(?:e)?|direct(?:eur|rice))\b"
)
_STOP_ROW = re.compile(
    r"(?i)(?:^(?:t[ée]l|courriel|fax|b[. ]?p\.?|email|c\.\s*p\.|chemin|rue|"
    r"de haut en bas|photo|l[ée]gende|annexe|©|bibliographie|domaine de |le petit |"
    r"\d{1,5}(?:\s|[.,])|[\d ]{5}\b)|\S*@|\b(?:a pour |ont [ée]t[ée]|"
    r"est un|notre |dans cette |ce travail|son travail|il est |elle est |"
    r"les [ée]tudiants|et ses |par ailleurs|nous |ce projet|depuis )\b)"
)
_CODE_HEAD = re.compile(r"^[A-ZÀ-Ý][A-ZÀ-Ý0-9/-]{1,12}[, –-]+")
_APPT = re.compile(
    r"(?i)^(?:pr[ée]sidente?(?: d['’]honneur)? de |doctorante? [àa] l['’]|"
    r"professeure? [àa] (?:la |l['’])|charg[ée]e? de recherche (?:au |[àa] l['’]))"
)


def _same_column(prev, row):
    return (
        row.y >= prev.y + 2
        and row.y - prev.bottom <= max(16, prev.size * 1.4)
        and row.end >= prev.x - 8
        and row.x <= prev.end + 8
    )


def _continuation(group, row):
    prev = group[-1]
    first = group[0]
    s = row.text
    if (
        STOP.match(s)
        or _STOP_ROW.search(s)
        or _ADDRESS.match(s)
        or CONTACT.match(s)
        or _CITE.match(s)
        or len(s) > 95
        or s.count(". ") > 1
        or prev.text.endswith((".", ";", "?", "!"))
    ):
        return False
    if prev.text.endswith("-"):
        return True
    if (prev.text == "Université" and s.startswith("Centre ")) or re.match(
        r"^(?:Knowledge Spa|Hôpital|Maison des Sciences|Campus\b)", s
    ):
        return False
    if re.match(r"(?i)^universit[ée] ", s) and _UNIT_START.match(prev.text):
        return False
    if re.search(r"(?i)(?:,|\b(?:de|des|d[eu]s?|et|und|du|la|le|and|of|for))$", prev.text):
        return True
    if s.startswith("«") and s.endswith("»") and re.search(r"\b(?:EA|UMR)\s*\d+", prev.text):
        return True
    if s[:1].islower() and len(s) < 47:
        return True
    if first.end - first.x < 128 and first.size <= 12 and len(s) < 37:
        return bool(
            re.match(r"^(?:[A-ZÀ-Ý][\w-]+$|[A-ZÀ-Ý][\w-]+ (?:[A-ZÀ-Ý][\w-]+|de|y|et)\b)", s)
            or re.match(r"(?i)^(?:universit[ée]|centro |instituto |f[üu]r |gmbh\b)", s)
        )
    return s.isupper() and prev.text.isupper() and len(s) < 68 and not _UNIT_START.match(s)


def _extend(rows, j):
    group = [rows[j]]
    for row in rows[j + 1 : j + 13]:
        if not _same_column(group[-1], row) or not _continuation(group, row):
            break
        group.append(row)
    return group


def _column_text(group):
    value = _join_column(group)
    return re.sub(r"(?<=[A-ZÀ-Ý])-\s+(?=[A-ZÀ-Ý])", "-", value)


def _unbreak(a, note):
    """Use the true next row of the same column for cut words."""
    start = note.rows[0]
    if start.block < 0 or not (
        start.text.endswith("-") or start.text.endswith(",") and start.end - start.x < 100
    ):
        return note
    rows = a.rows(start.page)
    j = next((j for j, r in enumerate(rows) if r == start), None)
    if j is None or not start.text.startswith(note.value):
        return note
    group = _extend(rows, j)
    if len(group) > 1 and (group[1].text[0].islower() or start.text.endswith(",")):
        return replace(note, value=_column_text(group), rows=group)
    return note


def _direct(value, journal):
    s = _APPT.sub("", value).strip(" ,*:-")
    if not s or len(s) > 110 or _STOP_ROW.search(s) or STOP.match(s) or _CITE.search(s):
        return ""
    if _UNIT_START.match(s) or fold(s) == journal:
        return s
    code = _CODE_HEAD.match(s)
    if code and (_org(s) or _UNIT_START.match(s[code.end() :])):
        return s
    if _org(s) and _org(s).start() == 0 and len(s) < 72:
        return s
    return ""


def _signers(row, patterns):
    if len(row.text) > 54 or re.search(r"[@:;()?!\d]", row.text):
        return set()
    simple = re.sub(r"['’ʼ]", " ", _simple(row.text.strip(" ,–*†.")))
    return {i for i, pat in enumerate(patterns) if pat and pat.fullmatch(simple)}


def _native_notes(a, meta, pages, journal):
    authors = meta["authors"]
    patterns = [_signature(u["name"]) for u in authors]
    for p in pages:
        rows = a.rows(p)
        for j, r in enumerate(rows[:-1]):
            if " - " in r.text:
                label, unit = r.text.split(" - ", 1)
                signed = _signers(replace(r, text=label), patterns)
                if len(signed) == 1 and re.fullmatch(
                    r"(?:[A-ZÀ-Ý][\w-]+ ){1,3}(?:Conseil|Consultants|Consulting|GmbH|SARL)", unit
                ):
                    yield Note(unit, [r], "", signed, "signature")
            who = _signers(r, patterns)
            if len(who) != 1:
                continue
            k = j + 1
            if not _same_column(r, rows[k]):
                continue
            if _ROLES.match(rows[k].text) and not _APPT.match(rows[k].text):
                k += 1
                if k >= len(rows) or not _same_column(rows[k - 1], rows[k]):
                    continue
            first = _direct(rows[k].text, journal)
            if not first or _CITE.match(first) or _PROSE.search(first):
                continue
            group = _extend(rows, k)
            # A second byline must not be appended to a short lab name.
            group = group[: next((n for n, l in enumerate(group) if n and _signers(l, patterns)), len(group))]
            text = _APPT.sub("", _column_text(group))
            h = k + len(group)
            if h < len(rows) and _same_column(group[-1], rows[h]):
                other = rows[h]
                if (
                    re.match(r"(?i)^(?:[A-ZÉ]{3,8}, )?universit[ée] ", other.text)
                    and not CONTACT.search(other.text)
                    and not _ADDRESS.search(other.text)
                    and len(other.text) < 68
                    and not _PROSE.search(other.text)
                    and not _STOP_ROW.search(other.text)
                    and not fold(text).startswith(fold(other.text))
                ):
                    group.append(other)
                    text = text.rstrip(",") + ", " + other.text
            if len(text) <= 220 and not _PROSE.search(text):
                yield Note(text, group, "", who, "signature")


def _same_author(q, old):
    return (
        not old.code and q.rows[0].page == old.rows[0].page and q.people == old.people and len(q.people) == 1
    )


def _combine(notes, extra):
    """Prefer a precisely signed native variant to the overlapping OCR text."""
    key = fold(extra.value)
    if not key:
        return
    for old in notes:
        if fold(old.value) == key:
            if (
                _same_author(extra, old)
                and extra.rows[0].block >= 0
                and old.rows[0].block < 0
                and len(_raw(old)) > 1.4 * len(extra.value)
            ):
                old.value, old.rows = extra.value, extra.rows
            if old.people or not old.code:
                old.people.update(extra.people)
            return
    if extra.reason in ("byline", "note"):
        for old in notes[:]:
            if old.code or old.rows[0].page != extra.rows[0].page:
                continue
            v = fold(old.value)
            if len(v) >= 10 and (v in key or v[:24] in key):
                notes.remove(old)
    if any(re.fullmatch(re.escape(fold(old.value)) + r"\d", key) for old in notes):
        return
    if any(
        extra.people
        and extra.people <= q.people
        and fold(q.value) in key
        and key.replace(fold(q.value), "", 1) == fold(t.value)
        for q in notes
        for t in notes
        if q is not t and extra.people <= t.people
    ):
        return
    adjacent = [q for q in notes if _same_author(extra, q)]
    if adjacent:
        if any(
            key in fold(q.value)
            and len(key) + 4 < len(fold(q.value))
            and fold(q.value).count(key) == 1
            and not _PROSE.search(q.value)
            and not re.search(r"\)\s*Univ|[A-Z]{2,}\s+(?:et|et de)\s+", q.value)
            for q in adjacent
        ):
            return
        for old in adjacent:
            v = fold(old.value)
            if min(len(v), len(key)) >= 10 and (
                v in key
                or key in v
                or v[:13] == key[:13]
                or v[:24] in key
                or key[:24] in v
                or v.startswith("universitede")
                and key.startswith("universitesde")
                and v[12:] in key
            ):
                notes.remove(old)
    notes.append(extra)


# Short author bios and address blocks may be a single OCR paragraph even
# when the native layer has one word per row or an unreadable next column.
_INITIALS = re.compile(r"(?:^|;)\s*([A-ZÀ-Ý])\.\s*([A-ZÀ-Ý])\.\s*:\s*")
_BIO = re.compile(
    r"(?i)\b(?:enseignante?|professeure?|enseignant[- ]chercheur|doctorante?|"
    r"charg[ée]e? de projet scientifique [^,.;]{1,65}?(?=\s+au\s+)|"
    r"chercheu(?:r|se)|membre|charg[ée]e? de (?:recherches?|projet scientifique)"
    r"(?: [^,.;]{1,52}?)?)\s+(?:associ[ée]e? )?"
    r"(?:[àa] (?:la |l['’ʼ])?|au |du |de l['’ʼ])"
)
_BOUND = re.compile(
    r"(?i)(?:(?<=[a-zà-ÿ\)])\.\s+|;\s*|\s+(?:propose|o[ùu] |est aussi |"
    r"et (?:[àa] l['’ʼ]|enseignante?|doctorante?|professeure?|avocat|membre|charg[ée]e?|directeur)|"
    r"sp[ée]cialiste |dans le cadre |depuis |en tant que )|"
    r",\s*(?:elle |il |n[ée]e? |titulaire |doctorante? |chercheu[rse]+ |en |puis |ancien))"
)
_LABEL = re.compile(r"^(?:[a-zA-ZÀ-ÿ.-]+\s+)?[A-ZÀ-Ý]{3,10}[-/A-ZÀ-Ý]*\b")


def _office(value):
    value = _BOUND.split(value, maxsplit=1)[0]
    value = CONTACT.split(value, maxsplit=1)[0].strip(" (),.-*") if "(" not in value else value
    if (
        len(value) > 176
        or _PROSE.search(value)
        or re.search(
            r"(?i)\b(?:thèse |soutenue |dipl[oô]m[ée]|références|ancien |lors de |obtient |"
            r"20[0-3]\d|19\d\d|ses travaux|elle a )|@|https?",
            value,
        )
    ):
        return ""
    if not (_UNIT_START.match(value) or _LABEL.match(value) or _org(value) and _org(value).start() < 10):
        return ""
    return value


def _person_pattern(name):
    parts = re.findall(r"[^\W\d_]+", _simple(name))
    if len(parts) < 2:
        return None
    initial = parts[0]
    first = initial[0] + r"\w*" if len(initial) == 1 else re.escape(initial)
    last = r"[\s-]+".join(map(re.escape, parts[1:]))
    return re.compile(r"(?<!\w)" + first + r"[ .\-]+" + last + r"(?![a-z])")


def _initials(line, authors):
    signatures = list(_INITIALS.finditer(line.text))
    for j, mark in enumerate(signatures):
        initials = mark[1] + mark[2]
        names = []
        for i, u in enumerate(authors):
            parts = u["name"].split()
            if len(parts) >= 2:
                pair = (parts[0][0] + parts[-1][0]).upper()
                if initials == pair or initials == pair[::-1]:
                    names.append(i)
        if len(names) != 1:
            continue
        end = signatures[j + 1].start() if j + 1 < len(signatures) else len(line.text)
        unit = line.text[mark.end() : end].strip()
        unit = re.split(r",\s*\d+\b", unit)[0]
        if _UNIT_START.match(unit) and len(unit) < 165 and not _CITE.search(unit):
            yield Note(unit, [line], "", {names[0]}, "signature")


def _parentheses(line, text, matches):
    """A list with an explicit institution in parentheses after each name."""
    result = []
    for who, m in matches:
        right = text[m.end() :].lstrip()
        v = re.match(r"\(([^()]{7,160})\)", right)
        if not v or _CITE.search(v[1]) or not _org(v[1]):
            continue
        unit = _direct(v[1], "")
        if unit:
            result.append(Note(unit, [line], "", {who}, "byline"))
    if len(result) >= 2:
        yield from result


def _signed_bios(line, text, matches):
    for j, (i, m) in enumerate(matches):
        end = matches[j + 1][1].start() if j + 1 < len(matches) else len(text)
        after = text[m.end() : end].lstrip(", *")
        if not re.match(
            r"(?i)^(?:est |charg[ée]e? de |enseignante?\b|chercheu[rs]e? |"
            r"professeure? |[\w.+-]+@|\(.*?\) (?:est |charg[ée]e? ))",
            after,
        ):
            continue
        if "@" in after[:72]:
            after = re.sub(r"^[\w.+-]+@[\w.-]+,?\s*", "", after)
        for role in _BIO.finditer(after[:390]):
            unit = _office(after[role.end() :])
            if unit:
                yield Note(unit, [line], "", {i}, "signature")
        # A standalone "Professeur des universités, …, Université-X, labo"
        # is distinct from a generic degree "docteur de l'Université".
        bio = re.search(r"(?i)^professeure? des universit[ée]s.{0,105},\s*(universit[ée][- ].+)", after)
        if bio and _office(bio[1]):
            yield Note(_office(bio[1]), [line], "", {i}, "signature")


def _contact_group(line, text, matches, authors):
    """Shared appointments written immediately after the byline in parentheses."""
    if not matches or len(matches) < 2:
        return
    j = matches[-1][1].end()
    group = re.match(r"[\s\d,*]{0,11}\(\s*((?:[1-9]\s+)?(?:[A-ZÀ-Ý]{2,})[^()]{6,380})\)", text[j:])
    if not group or not re.search(r"\b\d{5}\b|\bBP\s*\d", group[1]):
        return
    people = {i for i, _ in matches}
    for part in group[1].split(";"):
        tag = re.match(r"^\s*(?:([1-9])\s+)?(.+)", part)
        if not tag:
            continue
        unit = CONTACT.split(tag[2], maxsplit=1)[0].rstrip(" ,.")
        if not _LABEL.match(unit) or not 3 <= len(unit) <= 174:
            continue
        code = tag[1] or ""
        if code:
            people = {i for i, m in matches if code in re.match(r"[\d ,*]*", text[m.end() :])[0]}
        if code:
            for i in people:
                visible = re.match(r"[\d ,*]*", text[next(m.end() for n, m in matches if n == i) :])[0]
                printed = re.findall(r"[1-9]", visible)
                labels = set(re.findall(r"(?:^|;)\s*([1-9])\s+", group[1]))
                if printed and set(printed) <= labels and not authors[i].get("markers"):
                    authors[i]["markers"] = printed
        yield Note(unit, [line], code, people, "note" if code else "byline")


def _secondary(a, meta, pages, journal):
    authors = meta["authors"]
    patterns = [_person_pattern(u["name"]) for u in authors]
    for p in pages:
        for line in a.ocr_lines(p):
            text = tidy(line.text).strip(" *—-")
            if not 6 <= len(text) <= 1550:
                continue
            if _INITIALS.match(text) and p >= a.count - 1:
                yield from _initials(line, authors)
            if len(authors) == 1 and p >= a.count - 1:
                # Some journals use a one-author biographical footer without
                # repeating the name. Both the role and the campus are printed.
                for match in re.finditer(
                    r"(?:^| et )(?:allocataire de recherche|monit(?:eur|rice)) "
                    r"\(([A-ZÀ-Ý][\w-]+ (?:[IVX]+|[1-9]))\)",
                    text,
                    re.IGNORECASE,
                ):
                    yield Note(match[1], [line], "", {0}, "signature")
            plain = _simple(text)
            matches = sorted(
                [(i, m) for i, pat in enumerate(patterns) if pat and (m := pat.search(plain))],
                key=lambda t: t[1].start(),
            )
            if not matches or len(plain) != len(text):
                continue
            kinds = a.ocr(p)["unified"][-line.block - 1].get("type", "")
            if kinds in {"Figure", "Table", "Reference", "References", "Page-header", "Page-number"}:
                continue
            yield from _parentheses(line, text, matches)
            yield from _contact_group(line, text, matches, authors)
            yield from _signed_bios(line, text, matches)
            if len(matches) != 1:
                continue
            i, signed = matches[0]
            tail = text[signed.end() :].strip(" ,–-")
            start = text[: signed.start()].strip()
            # Lists of units name each director after, not before, their unit.
            if re.match(r"(?i)^direct(?:eur|rice)\b", tail) and _UNIT_START.match(start):
                unit = re.split(r",\s*M(?:me)?\.\s*$", start)[0]
                yield Note(unit, [line], "", {i}, "signature")
            if signed.start() <= 6 and "@" in tail and _direct(tail[:60], journal):
                unit = CONTACT.split(tail, maxsplit=1)[0].strip(" ,.-")
                if 4 <= len(unit) < 185:
                    yield Note(unit, [line], "", {i}, "signature")


def _restore_prefix(note):
    value = note.value
    raw = _raw(note)
    if value in {"UMR", "UR", "EA"}:
        label = re.search(r"((?:[A-ZÀ-Ý]{3,10}, )?" + value + r"\s*\d{3,5}, [^.;]{4,142})", raw)
        if label:
            value = re.split(r",\s*(?:F[- ]?)?\d{5}\b", label[1])[0].strip(" ,.")
    if re.match(r"^(?:EA|UMR|UR)\s*\d+\b", value):
        m = re.search(r"([A-ZÀ-Ý][\w/-]{2,12}\s*\()" + re.escape(value[:7]), raw)
        if m and len(re.findall(r"[A-ZÀ-Ý]", m[1])) > 1:
            value = m[1] + value
            if value.count("(") == value.count(")") + 1:
                value += ")"
    if re.match(r"(?i)^laboratoire ", value):
        m = re.search(r"([A-ZÀ-Ý][\w-]+ Université \(école doctorale [^)]+\), )laboratoire ", raw)
        if m:
            value = m[1] + value
    return value


def refine(a, meta, notes, possible):
    """Keep direct appointments, checking both reading orders when needed."""
    kept = _filtered(a, meta, notes)
    authors = meta["authors"]
    head = _head(a)
    journal = fold((meta.get("journal") or {}).get("value") or "")
    pages = {q.rows[0].page for q in notes if q.reason in ("signature", "contact")}
    damaged = any(
        re.search(r"(?<=[a-zà-ÿ])-(?:\s+[a-z]|$)", r.text) for q in kept for r in q.rows if r.block >= 0
    )
    if not kept:
        pages.update(range(head, a.count + 1))
    elif len(kept) < len(notes) or damaged or any(re.search(r"(?<=[a-zà-ÿ])\d$", q.value) for q in kept):
        pages.update({head, a.count})
    if pages and len(authors) <= 60:
        for q in _native_notes(a, meta, sorted(pages), journal):
            q.value = _clean(q.value, journal, authors)
            if len(fold(q.value)) < 4 or _invalid(a, q, journal, head):
                continue
            _combine(kept, q)
    if not kept or damaged or any(q.value.count(")") > q.value.count("(") for q in notes):
        keypages = {head, min(head + 1, a.count), a.count, max(head, a.count - 1)}
        keypages.update(q.rows[0].page for q in notes)
        for q in _secondary(a, meta, sorted(keypages), journal):
            q.value = _clean(q.value, journal, authors)
            if len(fold(q.value)) < 3:
                continue
            _combine(kept, q)
    if not kept:
        pages_to_check = {n for n, _ in possible if head <= n <= a.count}
        for q in _numbered_role(a, meta, range(head, a.count + 1)):
            q.value = _clean(q.value, journal, authors)
            if q.value:
                _combine(kept, q)
        for q in _marked_notes(a, meta, head, pages_to_check):
            q.value = _clean(q.value, journal, authors)
            if 3 <= len(fold(q.value)) <= 165:
                _combine(kept, q)
    clipped = len(kept) == 1 and kept[0].value.startswith("University,")
    if (not kept or clipped) and 0 < len(authors) <= 60:
        patterns = [_signature(u["name"]) for u in authors]
        if all(patterns):
            addresses = list(_signed_addresses(a, meta, head, patterns))
            if not kept or (
                clipped and len(addresses) == 1 and addresses[0].value.endswith(" " + kept[0].value)
            ):
                kept = addresses
            if not kept:
                kept.extend(_profile_notes(a, head, patterns, possible))
    for n, q in enumerate(kept):
        if q.value.lower().startswith("laboratoire ") and q.rows[0].block >= 0:
            p = q.rows[0].page
            for l in a.ocr_lines(p):
                if fold(q.value)[:27] not in fold(l.text):
                    continue
                full = _restore_prefix(replace(q, rows=[l]))
                if full != q.value:
                    kept[n] = replace(q, rows=[l], value=full)
                    break
        if not q.code and re.search(r"\b(?:en|dans|de|pour|sur)$", q.value):
            better = _signed_contact(a, meta, q, head)
            if better:
                kept[n] = better
    if pages and len(authors) > 1:
        for q in _explicit_profiles(a, meta, sorted(pages)):
            _combine(kept, q)
    if len(kept) == 1 and len(fold(kept[0].value)) <= 12:
        structured = list(_named_units(a, meta, head))
        if structured and all(fold(kept[0].value) in fold(q.value) for q in structured):
            kept = structured
    if len(kept) == 1 and len(authors) == 2 and not kept[0].code:
        # Shared byline with one starred contributor. Only assign the other
        # row if both unit rows and the printed marker are actually present.
        marked = {i for i, u in enumerate(authors) if "*" in (u.get("markers") or [])}
        if len(marked) == 1 and not authors[1 - next(iter(marked))].get("markers"):
            rows = a.rows(head)
            j = next((j for j, r in enumerate(rows) if r == kept[0].rows[0]), -1)
            if j >= 0 and j + 1 < len(rows) and _same_column(rows[j], rows[j + 1]):
                other = rows[j + 1]
                match = re.match(r"^\(\*\)\s*(.+?),\s+(?:F[- ]?)?\d{5}\b", other.text)
                if match and (_org(match[1]) or _CODE_HEAD.match(match[1])):
                    kept[0].people = {0, 1} - marked
                    kept.append(Note(match[1], [other], "*", marked, "note"))
    _starred_margins(a, authors, kept, head)
    from .french_links import reconcile

    return reconcile(a, meta, _repair_links(a, meta, kept), head)


def _byline_suffix(text, patterns):
    """The whole byline must be present, without an intervening sentence or contributor."""
    simple = _simple(text)
    if len(simple) != len(text):
        return
    spans = sorted(m.span() for pat in patterns if (m := pat.search(simple)))
    if len(spans) != len(patterns) or spans[0][0]:
        return
    for (_, end), (start, _) in itertools.pairwise(spans):
        if end > start or not re.fullmatch(r"[\s,*&;]*(?:et\s+)?", simple[end:start]):
            return
    return text[spans[-1][1] :].lstrip(" *,")


def _postal_unit(value):
    """Retain a lab and its parent, stopping before a post box, street or postal code."""
    if not re.search(r"\b\d{5}\b", value) or _CITE.search(value) or _PROSE.search(value):
        return ""
    text = CONTACT.split(value, maxsplit=1)[0]
    text = re.split(r"(?i)\bB\.?P\.?\s*\d+", text, maxsplit=1)[0].strip(" *,;.")
    if 5 <= len(text) <= 160 and (
        _org(text)
        or _CODE_HEAD.match(text)
        or _UNIT_START.match(text)
        or re.match(r"(?i)^unit[ée] (?:associ[ée]e |de )", text)
    ):
        return text
    return ""


def _signed_addresses(a, meta, head, patterns):
    """Recover sparse scientific headings and compact byline panels."""
    rows = a.lines(head)
    everyone = set(range(len(patterns)))
    for j, row in enumerate(rows[:-1]):
        # A journal submission date bounds the address even if the main
        # typesetting leaves several empty lines below the authors.
        if not j or row.y > a.pages[head - 1]["h"] * 0.6 or not re.search(r"\d{5}", row.text):
            continue
        receipt = rows[j + 1]
        if not re.match(r"(?i)^\(?\s*(?:reçu[e]?|received)\b", receipt.text) or not re.search(
            r"\b(?:19|20)\d\d\b", receipt.text
        ):
            continue
        if not (0 <= row.y - rows[j - 1].y < 72 and 0 < receipt.y - row.y < 54):
            continue
        signers = " ".join(l.text for l in rows[:j] if 0 <= rows[j - 1].y - l.y < 5)
        if _byline_suffix(signers, patterns) != "":
            continue
        if unit := _postal_unit(row.text):
            # A star referencing only reprint requests is not a lab number.
            marks = {m for u in meta["authors"] for m in u.get("markers", [])}
            common = marks == {"*"} and any(
                re.match(r"(?i)^\*\s*(?:correspondance|corresponding author)\b", l.text) for l in rows
            )
            yield Note(unit, [row], "", everyone, "signed_unit" if common else "byline")
            return
    for row in a.ocr_lines(head):
        text = tidy(row.text)
        if not 6 <= len(text) <= 250 or row.y > a.pages[head - 1]["h"] * 0.7:
            continue
        suffix = _byline_suffix(text, patterns)
        if not suffix:
            continue
        if re.fullmatch(r"[A-ZÀ-Ý]{2,10}(?:\s*/\s*[A-ZÀ-Ý]{2,10}){2,4}", suffix):
            yield Note(suffix, [row], "", everyone, "byline")
            return
        if len(patterns) == 1:
            role = re.fullmatch(
                r"(?i)(?:pr[ée]sidente? de l['’])?(association [\w’' -]{5,95}|mairie de [\w’' -]{2,49})",
                suffix,
            )
            if role and not _STOP_ROW.search(suffix):
                yield Note(role[1], [row], "", everyone, "signature")
                return
            lab = re.fullmatch(
                r"(?i)(?:docteure? en [\w -]{2,48}, )?chercheu(?:re?|se) associ[ée]e? au "
                r"((?-i:[A-ZÀ-Ý][\w-]*-[A-ZÀ-Ý][\w-]+ [A-ZÀ-Ý][\w-]+ ?\d+))",
                suffix,
            )
            if lab:
                yield Note(lab[1], [row], "", everyone, "signature")
                return
        # The pair of names alone cannot establish which person belongs
        # to the university and which to the publishing company.
        pair = re.fullmatch(
            r"(Universit[ée] [^,;]{3,63}), ([A-Z]{2,10} [ÉE]ditions?\s*[–—-]\s*[\w'-]+)", suffix
        )
        if (
            len(patterns) == 2
            and pair
            and any(fold(l.text) == fold(suffix) and abs(l.y - row.y) < 48 for l in rows)
        ):
            for unit in pair.groups():
                yield Note(unit, [row], "", set(), "unassigned")
            return
    if len(patterns) > 1:
        yield from _inset_address(a, meta, head, patterns)


def _inset_address(a, meta, head, patterns):
    """Short proceedings can print two different articles on the same line.

    Read only the address in the same column after the complete matching
    byline. A broken word may run from the last block onto the next sheet.
    """
    native = a.rows(head)
    groups = []
    for j, row in enumerate(native):
        if not re.search(r"\(\s*Unit[ée]\b", row.text, re.IGNORECASE):
            continue
        group = [row]
        for more in native[j + 1 : j + 7]:
            if not _same_column(group[-1], more):
                break
            group.append(more)
            if ")" in more.text:
                groups.append((_column_text(group), group))
                break
    title = fold((meta.get("title") or {}).get("value") or "")
    blocks = a.ocr_lines(head)
    if blocks and head < a.count and len(title) >= 12:
        row = blocks[-1]
        text = tidy(row.text).replace("*", "")
        if fold(text).startswith(title) and re.search(r"\(Unit[ée]\b[^()]{0,90}-$", text, re.IGNORECASE):
            for more in a.ocr_lines(head + 1)[:6]:
                rest = tidy(more.text).lstrip("* ")
                if not re.match(r"^[a-zà-ÿ][^()]{1,152}\)", rest):
                    continue
                groups.append((text[:-1] + rest, [row, more]))
                break
    for text, group in groups:
        before, _, after = text.partition("(")
        if not after or ")" not in after:
            continue
        if title and fold(before).startswith(title):
            for dot in re.finditer(r"\.\s+", before):
                if fold(before[: dot.start()]) == title:
                    before = before[dot.end() :]
                    break
        if _byline_suffix(before.strip(), patterns) != "":
            continue
        unit = _postal_unit(after.split(")", 1)[0])
        if unit and re.match(r"(?i)^unit[ée] (?:associ[ée]e |de )", unit):
            yield Note(unit, group, "", set(range(len(patterns))), "byline")
            return


def _profile_notes(a, head, patterns, possible):
    """Check authors' own current appointments, even in a bio before the endnotes."""
    if len(patterns) != 1:
        return
    match = patterns[0]
    candidates = []
    for p in range(head, a.count + 1):
        lines = a.ocr_lines(p)
        for j, line in enumerate(lines):
            text = tidy(line.text)
            if not 5 <= len(text) <= 1350:
                continue
            # A named previous and current officeholder can share one sentence.
            director = re.search(
                r"(?i)\bancien(?:ne)? direct(?:eur|rice) du (Mus[ée]e [^,.;]{4,108}), "
                r"et l['’]auteur(?:e|ice)?, (?:nouvelle |nouveau )?direct(?:eur|rice) de ce mus[ée]e\b",
                text,
            )
            if director and not _CITE.search(text[: director.start()]):
                yield Note(director[1], [line], "", {0}, "signature")
                return
            simple = _simple(text)
            name = match.search(simple)
            if (
                not name
                or len(simple) != len(text)
                or not re.fullmatch(r"(?i)(?:professeure? |(?:le |la )?colonel )?", text[: name.start()])
            ):
                continue
            tail = text[name.end() :].strip(" *,")
            current = re.match(r"(?i)^est post[- ]?doctorante? au (.+)", tail)
            if current:
                offices = re.split(r"(?i) et chercheu(?:r|se) associ[ée]e? au ", current[1].split(". ")[0])
                if all(
                    _office(value) or re.fullmatch(r"Centre des [\w'’ -]{4,74}", value) for value in offices
                ):
                    for value in offices:
                        yield Note(value.rstrip("."), [line], "", {0}, "signature")
                    return
            if not tail and p >= a.count - 1:
                for more in lines[j + 1 : j + 4]:
                    role = re.fullmatch(
                        r"(?i)Depuis [\w ]{1,20}\d{4}, (?:consultant|ing[ée]nieur|responsable)\w* "
                        r"[^.;]{0,110}au sein du (cabinet [\w -]{4,62})\.?",
                        more.text,
                    )
                    if role and line.y <= more.y < line.y + 74:
                        yield Note(role[1], [line, more], "", {0}, "signature")
                        return
            if re.search(
                r"(?i)^(?:est ancien(?:ne)? direct(?:eur|rice)|ing[ée]nieur [\w ]{0,29}(?:du |des )"
                r"|ministre .{0,135}ancien pr[ée]sident)|"
                r"^(\d+) \1 [-–] [A-ZÀ-Ý][\w-]+, \d{5}\b.{0,70}@",
                tail,
            ):
                candidates.append((line, text))
    for line, text in candidates:
        possible.append((line.page, text[:240]))
        a.evidence.setdefault("affiliation_candidates", []).append(
            dict(a.location([line]), quote=text[:310], rule="fr_uncertain_appointment")
        )


def _marked_notes(a, meta, head, possible_pages):
    """Marked offices with direct appointment or address evidence.

    A publication masthead often begins with a markdown star as well.
    Correspondence, a role, or a matching numbered byline is required.
    """
    authors = meta["authors"]
    patterns = [_person_pattern(u["name"]) for u in authors]
    for page in sorted({head, min(a.count, head + 1)} | possible_pages):
        for line in a.ocr_lines(page):
            text = tidy(line.text)
            if len(text) > 1850:
                continue
            if len(authors) == 1 and (page == head or page in possible_pages) and text.startswith("*"):
                s = text.lstrip("* ")
                if re.match(r"(?i)^(?:[àa] l\s*['’]\s*[ée]poque |doctorante?\b)", s):
                    match = re.match(
                        r"(?i)^[àa] l\s*['’]\s*[ée]poque [àa] l\s*['’]\s*((?:[a-z]\s*\.\s*){3,7})",
                        s,
                    )
                    if match:
                        yield Note(re.sub(r"\s", "", match[1]), [line], "*", {0}, "note")
                        continue
                    if re.search(r"(?i),\s*charg[ée]e? de cours [àa] ", s) and _org(s):
                        unit = re.sub(r"(?i)^doctorante? ", "", s.split(".")[0])
                        unit = re.sub(r"(?i),\s*charg[ée]e? de cours [àa]\s*", ", ", unit)
                        yield Note(unit, [line], "*", {0}, "note")
                        continue
                if "@" in s[:180] and _org(s) and _org(s).start() == 0:
                    unit = CONTACT.split(s, maxsplit=1)[0].strip(" *,.")
                    if len(unit) < 135 and not _CITE.search(unit) and not _PROSE.search(unit):
                        yield Note(unit, [line], "*", {0}, "note")
            if len(authors) < 2 or not re.search(r"\(\d+\)\s*\(\d+\)", text):
                continue
            plain = _simple(text)
            for group in re.finditer(r"\((\d+)\)\s+\(\1\)\s+([^;]{15,210})", text):
                unit = CONTACT.split(group[2], maxsplit=1)[0].strip(" ,.")
                if not _UNIT_START.match(unit) or _PROSE.search(unit):
                    continue
                who = {
                    i
                    for i, pat in enumerate(patterns)
                    if pat
                    and (m := pat.search(plain[: group.start()]))
                    and re.match(r"\s*\(" + group[1] + r"\)", text[m.end() :])
                }
                if len(who) == len(authors):
                    yield Note(unit, [line], group[1], who, "byline")


def _repair_links(a, meta, notes):
    """Check label/name pairs before linking. Never use list order as proof."""
    authors = meta["authors"]
    codes = {q.code for q in notes if q.code}
    if len(authors) > 1 and len(codes) >= 2 and any(c.isdecimal() for c in codes):
        # The byline can place an attached digit on the last word of the
        # laboratory below the name. Spaced digits in university names stay.
        signatures = [_signature(u["name"]) for u in authors]
        matched = {}
        rows = a.rows(_head(a))
        for j, r in enumerate(rows[:-1]):
            if not re.search(r"(?<=[a-zà-ÿ])\d$", rows[j + 1].text) or not _org(rows[j + 1].text):
                continue
            who = _signers(r, signatures)
            if len(who) == 1 and _same_column(r, rows[j + 1]):
                matched.setdefault(rows[j + 1].text[-1], []).append((who, rows[j + 1]))
        if len(matched.keys() & codes) >= 2:
            for code, links in matched.items():
                if len(links) != 1:
                    continue
                people, line = links[0]
                for q in notes:
                    if q.code == code:
                        q.people = people
                    elif not q.code and line in q.rows and q.value.endswith(code):
                        q.value, q.people = q.value[:-1], people
    if len(authors) > 1 and len(notes) == 1:
        q = notes[0]
        raw = _simple(_raw(q))
        if not q.code and fold(raw).count(fold(q.value)) == len(authors):
            pats = [_person_pattern(u["name"]) for u in authors]
            starts = [pat.search(raw) for pat in pats if pat]
            if len(starts) == len(authors) and all(starts):
                spans = sorted((m.start(), m.end()) for m in starts)
                if all(
                    fold(q.value) in fold(raw[end:stop])
                    for (_, end), (stop, _) in zip(spans, spans[1:] + [(len(raw), 0)])
                ):
                    q.people = set(range(len(authors)))
                    q.reason = "byline"
    return notes


class _Review(list):
    """Keep the rejection trail separate from unresolved candidates."""

    def __init__(self):
        super().__init__()
        self.excluded = []


def _unrelated_note(meta, text):
    text = tidy(text).strip("* ")
    journal = fold((meta.get("journal") or {}).get("value") or "")
    title = fold((meta.get("title") or {}).get("value") or "")
    # Printed citation formats also repeat the author's own name.
    if len(journal) > 19 and re.search(r"(?i)»[,.]\s*[\w'’]|[.]\s+In\s*:", text):
        venue = re.split(r"(?i)»[,.]\s*|[.]\s+In\s*:\s*", text)[-1]
        if len(fold(venue)) > 17 and fold(venue)[:18] in journal:
            return "本文引用格式内的刊名"
    if (
        journal
        and fold(text).startswith(journal)
        and re.search(r"(?i)\bt\.\s*[IVXLC\d]+|\bn[°º]|\b(?:19|20)\d\d\b|\.\s+(?:il|elle|nous) ", text)
    ):
        return "刊名或页脚"
    if re.match(r"(?i)^(?:bulletin|annuaire) (?:du |de |d['’])", text) and re.search(
        r"(?:19|20)\d\d\b", text
    ):
        return "刊名或页脚"
    if re.match(r"(?i)^(?:[•*]\s*)?Ex\.\s+(?:cours |formation )", text):
        return "文中举例"
    numbered = re.match(r"^[(*\[]?(\d{1,3})[.)\]]?\s*[-—–]?\s+(.+)", text)
    if not numbered:
        return ""
    detail = numbered[2]
    if re.match(r"(?i)^(?:extrait de l['’]entretien|entretien avec )", detail):
        return "受访者介绍"
    if re.match(r"(?i)^article extrait d['’]une th[èe]se", detail):
        return "论文来源说明"
    if re.search(r"(?i)\bp{1,2}\.\s*\d+\s*[-–]\s*\d+|«\s*\[?…|^l['’]examen de .{0,30}l['’]ouvrage", detail):
        return "书目、引文或书评正文"
    if re.search(r"(?i)\b(?:[ée]tait (?:rest[ée]e?|compos[ée]e?)|qui est enseignant dans)\b", detail):
        return "文中叙述"
    org = _org(detail)
    if (
        detail.isupper()
        and title
        and org
        and len(fold(org[0])) >= 4
        and fold(org[0]) in title
        and re.match(r"(?i)^U[EF][A-Z]+\b", org[0])
    ):
        return "章节标题中的断词"
    outsider = re.search(
        r"(?:^|,\s+)([A-ZÀ-Ý][a-zà-ÿ-]{2,} [A-ZÀ-Ý][\w’'-]+)(?:\s+est |,\s*(?:[Pp]rofesseure?|"
        r"[Cc]hercheu[rs]e?)| a dirigé )",
        detail,
    )
    if outsider:
        mentioned = fold(outsider[1].split()[-1])
        if all(mentioned not in fold(u["name"]) for u in meta.get("authors", [])):
            return "脚注明确介绍了其他人"
    return ""


def review_possible(meta, possible, a=None):
    """Reject only candidates with a concrete competing interpretation."""
    result = _Review()
    for p, text in possible:
        reason = _unrelated_note(meta, text)
        if not reason and a is not None:
            number = re.match(r"^(\d+)\.\s*[—–-]\s*(?:[ÉéEe]tudiant|[Pp]rofesseur|[Dd]octora)", text)
            if number:
                # Collections often include individual contributors who have
                # their own note number in a parenthesized section heading.
                target = re.compile(r"\(([A-ZÀ-Ý][a-zà-ÿ-]+ [A-ZÀ-Ý][\w'-]+?)" + number[1] + r"\)")
                hits = {fold(m[1]) for l in a.rows(p) if (m := target.search(l.text))}
                if len(hits) == 1 and not any(
                    fold(u["name"].split()[-1]) in next(iter(hits)) for u in meta["authors"] if u.get("name")
                ):
                    reason = "脚注编号对应章节的其他署名"
        if reason:
            if (p, reason) not in result.excluded:
                result.excluded.append((p, reason))
        elif (p, text) not in result:
            result.append((p, text))
    return result


def _numbered_role(a, meta, pages):
    """An explicit self-description or a matching name+number is required."""
    if len(meta["authors"]) != 1:
        return
    name = _signature(meta["authors"][0]["name"])
    if not name:
        return
    for p in pages:
        blocks = a.ocr_lines(p)
        for line in blocks:
            text = tidy(line.text)
            m = re.match(r"^(\d{1,2})[.)]\s*(.+)", text)
            if not m:
                continue
            body = m[2]
            self_description = re.match(r"(?i)^(?:notre|ma) mission,\s*en tant que ", body)
            exact = any(
                name.fullmatch(_simple(l.text.rstrip()[: -len(m[1])]).strip())
                for l in blocks
                if l.text.rstrip().endswith(m[1])
            )
            if not (self_description or exact):
                continue
            role = _BIO.search(body[:110])
            if role:
                unit = _office(body[role.end() :])
                if unit:
                    yield Note(unit, [line], m[1] if exact else "", {0}, "note")


def _named_units(a, meta, p):
    """Name, short label, University on a single native line."""
    patterns = [_person_pattern(u["name"]) for u in meta["authors"]]
    for r in a.rows(p):
        if len(r.text) > 141 or ", " not in r.text:
            continue
        prefix, unit = r.text.split(", ", 1)
        if not re.match(r"^[A-ZÀ-Ý]{3,10}[- ]Universit[ée]\b", unit):
            continue
        who = {i for i, pat in enumerate(patterns) if pat and pat.match(_simple(prefix))}
        if len(who) == 1 and not _CITE.search(unit):
            yield Note(unit, [r], "", who, "byline")


def _signed_contact(a, meta, q, head):
    """Prefer an attested full name+unit+contact to a dangling body fragment."""
    prefix = fold(q.value.split()[0])
    if len(prefix) < 8:
        return None
    signatures = {fold(u["name"]).replace("l", "i"): i for i, u in enumerate(meta["authors"])}
    pages = {head, min(head + 1, a.count), a.count, max(head, a.count - 1)}
    for p in sorted(pages):
        rows = a.rows(p)
        for j, line in enumerate(rows):
            if j < 1 or prefix not in fold(line.text):
                continue
            prev = rows[j - 1]
            # Some text layers split a surname and conflate lowercase l and i.
            owner = signatures.get(fold(prev.text).replace("l", "i"))
            if owner is None or not _same_column(prev, line) or len(line.text) > 75:
                continue
            next_rows = rows[j + 1 : j + 13]
            if not any("@" in r.text and abs(r.x - line.x) < 50 for r in next_rows):
                continue
            group = [line]
            if (
                next_rows
                and _same_column(line, next_rows[0])
                and re.match(
                    r"(?i)^(?:forschungsinstitut|laboratoire|institut|département)", next_rows[0].text
                )
            ):
                for r in next_rows:
                    if (
                        r.y < line.y
                        or r.y > line.bottom + 33
                        or r.x < line.x - 8
                        or "@" in r.text
                        or re.search(r"\d|strasse|platz|rue ", r.text, re.IGNORECASE)
                    ):
                        break
                    group.append(r)
            text = " ".join(r.text for r in group)
            return Note(text, group, "", {owner}, "signature")
    return None


def _explicit_profiles(a, meta, pages):
    """A staff profile can place a postal block several lines below the name."""
    authors = meta["authors"]
    surnames = [fold(u["name"].split()[-1]) for u in authors]
    for p in pages:
        rows = a.rows(p)
        for j, row in enumerate(rows):
            if not re.fullmatch(r"[A-Z][\w -]+ (?:Business School|School of [\w -]+), [\w -]+", row.text):
                continue
            nearby = " ".join(l.text for l in rows[max(0, j - 7) : j])
            contact = " ".join(l.text for l in rows[j + 1 : j + 5])
            owns = {
                i
                for i, family in enumerate(surnames)
                if len(family) >= 4
                and family in fold(nearby)
                and re.search(re.escape(family) + r"@", _simple(contact))
            }
            if len(owns) == 1:
                yield Note(row.text, [row], "", owns, "signature")


def _starred_margins(a, authors, notes, head):
    """Recover spaced stars and dingbat stars in the native margin."""
    if not any(q.code.startswith("*") for q in notes) or len(authors) < 2:
        return
    rows = a.rows(head)
    if not any("\uf02a" in r.text or re.match(r"^\*\s+\*", r.text) for r in rows):
        return
    owners = {}
    for row in rows:
        s = row.text.replace("\uf02a", "*")
        for m in re.finditer(r"\b([^\W\d_]{3,})\s*(\*{1,6})(?!\*)", s):
            people = {i for i, u in enumerate(authors) if fold(m[1]) == fold(u["name"].split()[-1])}
            if len(people) == 1:
                owners.setdefault(m[2], set()).update(people)
    if len(owners) < 2:
        return
    for j, row in enumerate(rows):
        m = re.match(r"^((?:\*\s*){1,6})(.+)", row.text.replace("\uf02a", "*"))
        if not m:
            continue
        code = m[1].replace(" ", "")
        if code not in owners:
            continue
        old = next((q for q in notes if q.code == code), None)
        if old:
            old.people = owners[code]
            old.value = re.sub(r"\( *(\d) +(\d) *\)", r"(\1\2)", old.value)
            if fold(old.value) in fold(row.text):
                old.rows = [row]
        else:
            dotted = re.match(
                r"(?i)^(?:[àa] l['’]époque [àa] (?:l['’]|la ))?((?:[a-z]\.){3,7})\s*\(?\s*(\d)\s*(\d)\s*\)?",
                m[2],
            )
            if dotted:
                value = f"{dotted[1]} ({dotted[2]}{dotted[3]})"
                notes.append(Note(value, [row], code, owners[code], "note"))
            elif re.match(r"(?i)^assistant(?:e)? en ", m[2]):
                group = _extend(rows, j)
                text = _column_text(group)
                unit = _org(text)
                if not unit:
                    continue
                value = _office(text[unit.start() :].replace("\uf02a", ""))
                if not value:
                    continue
                notes.append(Note(value, group, code, owners[code], "note"))
        if any(q.code == code for q in notes):
            for i in owners[code]:
                if not authors[i].get("markers"):
                    authors[i]["markers"] = [code]
