"""Resolve Portuguese contributor appointments from physical byline and note boundaries."""

from __future__ import annotations

import re
from copy import deepcopy
from itertools import pairwise

from .affiliations import Note, _distinct, _join_column, _link, fold
from .links import connect
from .portuguese_units import _REJECT, _TAIL, _institution, _pick

# Delimiters may be part of a single physical line, e.g. e-mail;3 or (b, d).
# Keep whole codes (not digits inside a postal address or a citation).
_CODE = r"(?:\*{1,6}|[1-9]\d?|VIII|VII|VI|IV|IX|III|II|I|X|V|[a-j])"
_LABEL = re.compile(
    r"(?:^|(?<=[;,.:])\s*|(?<=\s)(?=\())(?:\(\s*|(?<!\w))"
    r"(?P<label>" + _CODE + r"(?:\s*,\s*" + _CODE + r")*)"
    r"\s*\)?[.:\-–—]?\s*(?=[A-ZÀ-Þ][a-zà-ÿ]|[A-ZÀ-Þ]{2,}\b)"
)
_END = re.compile(
    r"(?i)(?:\b(?:recebid[oa]|aceit[eo]|aprovad[oa]|enviado|endere[çc]o|"
    r"correspond[eê]ncia|autor correspondente|apresentado|submetid[oa]|"
    r"introdu[çc][ãa]o|refer[eê]ncias|resumo|abstract|palavras[- ]chave|"
    r"trabalho (?:realizado|desenvolvido)|como citar|fonte:|ISSN|doi:)\b|"
    r"(?:\s|^)(?:Rev\.|Revista de |Ci[êe]ncia Rural,|ConTexto,|Planta Daninha,))"
)
_DISQUALIFY = re.compile(
    r"(?i)(?:\b(?:ex[- ](?:alun[oa]|professor|bolsista)|aux[ií]lio financeiro|mesmo autor|"
    r"trabalho apresentado|apoio financeiro|financiamento|patroc[ií]nio|orientad[oa] por|"
    r"tese apresentada|conv[eê]nio|acesso em|dispon[ií]vel em|figura|tabela|vol\.|"
    r"conflito de interesse|funda[çc][ãa]o de amparo|publica[çc][ãa]o)\b|"
    r"\b(?:18|19|20)\d{2}\s*[,;)]|https?://)"
)
_DIRECT = re.compile(
    r"\b(?:Empresa|Fundação|Companhia|Fazenda|Cl[ií]nica|Corpo de Bombeiros|"
    r"Organiza[çc][ãa]o das|Associa[çc][ãa]o Brasileira|Universidades?|"
    r"Centro (?:Vocacional|Tecnol[óo]gico|Universit[áa]rio)|Servi[çc]o de|"
    r"Embrapa|EPAMIG|CAPS [A-ZÀ-Þ]|Rede [A-ZÀ-Þ][a-zà-ÿ]+ de|Departamento [A-ZÀ-Þ][a-zà-ÿ]+-|"
    r"Servi[çc]o Nacional de|[A-Z]{2,6} Engenharia|"
    r"[A-ZÀ-Þ][a-z]+\s+[A-Z][\w-]+ (?:S[/\.]A|[Ff]lorestal))"
)
_ADDRESS = re.compile(
    r"(?i)(?:[,;–—]\s*(?:rod\.|estrada |rodovia|av(?:\.|enida)|rua |caixa postal|cx\.?|"
    r"CEP\b|via de acesso|BR\s*\d|fone|bairro|campus [A-Z]+, \d|km [0-9]+|[0-9]{4,})|"
    r"\b(?:e-?mail|fone|fax|Bolsista|telefone)\b|\s*[<(]?[^\s<>]*@[^\s<>]*|\s+<|"
    r"[,.]\s*(?:[A-Z]\. )?(?:Especialista|Membro|Graduad[oa]|Ex[- ]|Coordenador[a]?|"
    r"Supervisor[a]?|Doutor[a]?|Mestre|Mestr[ae]|Pesquisador[a]?|Diretor[a]?|"
    r"Contador[a]?|Professora?)\b)"
)
_NAMED_CODE = re.compile(
    r"\b(?:[A-Z][A-Z0-9.-]{1,12}(?:/[A-Z][A-Za-z-]{1,16})+|"
    r"U[A-Z]{1,4}[a-z]{0,4}[A-Z]?[a-z]{0,2}|"
    r"(?:[A-Z]{2,10}-)?(?:UNESP|UFRJ|USP|UFMG|FURG)|"
    r"[A-Z]{3,10}(?=,\s+[A-ZÀ-Þ][a-zà-ÿ]+| [-–] [A-ZÀ-Þ][a-zà-ÿ]+))\b"
)
_NOT_CODE = re.compile(
    r"^(?:CEP|CPF|CNPQ|CNPq|FAPESP|CAPES|FAPERJ|PDF|URL|ISSN|SUS|PIBIC|CRM|DSc|MBA|EUA|USA|BRA|CED|SBCP|Conselho Nacional de Desenvolvimento)\b",
    re.IGNORECASE,
)


def _work(raw):
    """A profession, a degree, an address or a funder alone is not an appointment."""
    text = _END.split(raw, 1)[0].strip(" \x07,.:;–-")
    text = re.split(
        r"(?i)\.\s+(?:P[oó]s[- ]doutor[a]?|Aceite|Recebido|Aceito|Artigo |Apoio |Bolsista|ORCID|Doutor[a]? e Mestr[ae])\b",
        text,
        maxsplit=1,
    )[0]
    text = re.split(r"(?:https?://(?:www\.)?orcid\.org/|\bORCID\b)", text, maxsplit=1)[0]
    text = re.sub(r"\bP[oó]s-\s+[Gg]radua", "Pós-Gradua", text)
    if not text or len(text) > 500 or _DISQUALIFY.search(text) or _REJECT.search(text):
        return ""
    # A short company name sometimes precedes a state road. Require its own
    # printed institutional mailbox in the same note, never derive it from one.
    if (m := re.match(r"([A-Z][a-z]{4,}), [A-Z]{2} [0-9]{2,4}, Km ", text)) and "@" + m[
        1
    ].lower() + "." in text.lower():
        return m[1]
    text = re.split(r"(?i)(?:\b(?:E-?mail|CEP)\s*:|\s*<|[<(]?\S+@\S+)", text, maxsplit=1)[0].strip(" .,(-")
    if not text or re.search(
        r"(?i)(?:bolsista do CNP|Pesquisador/Bolsista|Conselho Nacional de Desenvolvimento)", text
    ):
        return ""
    if m := re.match(r'^.*?da "([\w ]+ University)"', text):
        return m[1]
    if m := re.match(r"^[A-Z]{3,7}, [A-ZÀ-Þ][\w ]+, [A-Z]{2}, Brasil\b", text):
        return m[0]
    if m := re.match(r"^[A-ZÀ-Þ][a-zà-ÿ]+ d[ao] ([A-Z]{3,12}(?: e d[ao] [A-Z]{3,12})?);", text):
        return re.sub(" e d[ao] ", " e ", m[1])
    # Prefer a stated post over a degree that precedes it.
    roles = list(
        re.finditer(
            r"(?i)\b(?:[Pp]rofessor[ae]?|[Pp]esquisador[ae]?|[Dd]ocente|"
            r"diretor[a]?|assistente de dire[çc][ãa]o|membro do corpo cl[ií]nico)"
            r"(?:\s+[\w-]+){0,3}?\s+(?:do|da|no|na|em)\s+",
            text,
        )
    )
    if roles:
        later = text[roles[-1].end() :]
        if _institution(later) or _DIRECT.search(later) or _NAMED_CODE.search(later):
            text = later
    if m := re.search(
        r"\b(?:Supervisor|Supervisora)\s+[^–—]{3,80}[-–—]\s*([A-ZÀ-Þ].{2,50}\s+S\.?A\.?)$", text
    ):
        return m[1]
    if re.search(r"(?i)\b(?:Doutor[a]?|Mestr[ea]|Graduad[oa]|Especialista)\b.{0,52}?\bpel[ao]\s+", text):
        return ""
    value = _pick(text)
    # Printed divisions often consist entirely of slash-separated acronyms.
    if (
        (
            code := re.search(
                r"\b(?:[A-Za-z]{2,12}-)?[A-Z][a-zA-Z]{1,11}(?:/[A-Z][A-Za-z-]{1,16})+(?=[,.; ]|$)", text
            )
        )
        and (not value or fold(value) in fold(code[0]))
        and not _NOT_CODE.search(code[0])
    ):
        value = code[0]
    if not value and (m := re.search(r"(?:\b(?:d[ao]|n[ao]|e[m])|[–-])\s+([A-Z]{3,11})$", text)):
        value = m[1]
    if m := re.search(
        r"(?:PhD|MSc),\s+([A-Z][^,]{4,59} (?:Group|Laboratory|Company)),\s+([^,]+ Co\., Inc\.?)", text
    ):
        value = m[1] + ", " + m[2]
    if m := re.search(
        r"\b(?:Fonoaudi[oó]log[oa]|Fisioterapeuta) d[ao] ([A-Z][^,]{3,35} [-–] Assessoria [A-ZÀ-Þ][\w ]+)",
        text,
    ):
        value = m[1]
    direct = _DIRECT.search(text)
    if direct and (not value or direct.start() < text.find(value) and len(value) > 7):
        value = text[direct.start() :]
    if not value:
        for m in _NAMED_CODE.finditer(text):
            if len(m[0]) < 3 or _NOT_CODE.search(m[0]):
                continue
            value = m[0]
            break
    value = _ADDRESS.split(_TAIL.split(value, 1)[0], 1)[0].strip(' \t.,:;"–-')
    value = re.sub(r",\s*(?:Rod|Av|CP|BR)$", "", value)
    value = re.sub(r",\s*[a-zA-Z]+\s+assistente\s+do\s+.*", "", value)
    value = re.sub(r"^(.{12,90}), \1(?:,|$).*", r"\1", value)
    if len(value) > 165 and "," in value:
        value = value[:165].rsplit(",", 1)[0]
    if (
        not value
        or not 3 <= len(value) < 200
        or _NOT_CODE.search(value)
        or _REJECT.search(value)
        or _DISQUALIFY.search(value)
        or re.search(
            r"(?i)\b(?:d[ao]s?|[dn]e|Universidade|Departamento|e|da|com|pel[ao]|Cl[ií]nica)$", value
        )
        or "@" in value
        or value.endswith("/")
        or re.search(r"\b\d{4,}\b", value)
    ):
        return ""
    return value


def _runs(a, head):
    """Collect lines in the same marginal column, without entering the body."""
    h = a.pages[head - 1]["h"]
    rows = sorted(a.rows(head), key=lambda l: (l.y, l.x))
    for i, r in enumerate(rows):
        if r.size > 12.6 or r.y < h * 0.105 or len(r.text) > 440:
            continue
        seed = r.text.replace("∗", "*").replace("⋆", "*").replace("\x07", " ").strip()
        standalone = re.fullmatch(r"\(?\s*(" + _CODE + r")\s*\)?[.:-]?", seed)
        if not standalone and not _LABEL.search(seed):
            continue
        block = [r]
        if standalone:
            close = [n for n in rows if abs(n.y - r.y) < 4 and 0 <= n.x - r.end < 25 and len(n.text) > 3]
            if not close:
                continue
            neighbor = min(close, key=lambda l: l.x)
            block.append(neighbor)
            seed = seed + " " + neighbor.text
        for n in rows[i + 1 : i + 18]:
            if n in block:
                continue
            if n.y - block[-1].bottom > 9 or len(block) >= 8:
                break
            if n.end < r.x - 2 or n.x > r.x + 48 or n.x < r.x - 50:
                continue
            if abs(n.size - block[-1].size) > 1.65 or _END.match(n.text) or n.y < block[-1].y + 2:
                break
            if _LABEL.match(n.text.replace("\x07", " ")) or re.fullmatch(r"\(?" + _CODE + r"\)?", n.text):
                break
            block.append(n)
        raw = _join_column(block).replace("∗", "*").replace("⋆", "*").replace("\x07", " ")
        raw = re.sub(r"(?<=\d) E(?=Professora? )", " ", raw)
        hits = [
            m
            for m in _LABEL.finditer(raw)
            if ("(" not in m[0] or ")" in m[0])
            and not (
                re.match(r"[IVX]", m["label"])
                and m.end() > 0
                and m[0].endswith(m["label"])
                and raw[m.end() : m.end() + 2].isupper()
            )
        ]
        for j, m in enumerate(hits):
            if m.start() >= len(seed) and "@" not in raw[: m.start()]:
                continue
            if (
                m.start()
                and "," in raw[: m.start()]
                and "@" not in raw[: m.start()]
                and "–" in raw[m.end() : m.end() + 24]
                and re.match(r"^[A-Z][a-z]+ – ", raw[m.end() :])
            ):
                continue
            end = hits[j + 1].start() if j + 1 < len(hits) else len(raw)
            content = raw[m.end() : end]
            content = re.sub(r"^E(?=Professora? )", "", content)
            if len(content) < 4:
                continue
            yield re.split(r",\s*", m["label"]), content, block


def _marker_notes(a, head, authors, open_people):
    wanted = {str(s) for i in open_people for s in authors[i].get("markers") or []}
    if not wanted:
        return []
    allcodes = {str(s) for u in authors for s in u.get("markers") or []}
    hits = {}
    for labels, text, block in _runs(a, head):
        if "I" in labels and "1" in wanted and "I" not in allcodes and "2" in allcodes:
            labels = ["1" if c == "I" else c for c in labels]
        if not set(labels) <= allcodes or not wanted.intersection(labels):
            continue
        if not (value := _work(text)):
            continue
        for code in dict.fromkeys(label for label in labels if label in wanted):
            if code == "*" and any(c.strip("*") for c in allcodes):
                continue
            who = {i for i in open_people if code in (authors[i].get("markers") or [])}
            if not who:
                continue
            hits.setdefault(code, {})[fold(value)] = Note(value, block, code, who, "signed_unit")
    return [next(iter(vals.values())) for vals in hits.values() if len(vals) == 1]


def _structured(a, head, authors, codes):
    """Accept only a complete, non-conflicting block of labelled appointments."""
    actual = codes - {"*"}
    if not actual or not all(set(u.get("markers") or []) & actual for u in authors):
        return []
    band = [l for l in a.byline_rows if l.page == head]
    if not band:
        return []
    top = min(r.y for r in band)
    bottom = max(r.bottom for r in band)
    rows = sorted((r for r in a.rows(head) if top < r.y < bottom + 133), key=lambda l: (l.y, l.x))
    hits = {}

    def add(mark, value, row):
        who = {i for i, u in enumerate(authors) if mark in (u.get("markers") or [])}
        if who and 3 <= len(value) < 190 and not _REJECT.search(value):
            hits.setdefault(mark, {}).setdefault(fold(value), Note(value, [row], mark, who, "signed_unit"))

    for row in rows:
        t = row.text.strip(" .")
        if re.fullmatch(r"(?i)(?:resumo|abstract|introdução)", t):
            break
        # In several Brazilian clinical journals the superscript follows
        # the department, and precedes the city/country.
        if (
            (m := re.fullmatch(r"(.{9,144}),([1-9])\s+([A-ZÀ-Þ][^0-9]{3,65})", t))
            and re.search(r"\b(?:Hospital|Universidade|Instituto|Faculdade|Department)\b", m[1])
            and re.search(r"\s+[-–]\s+\w+$", m[3])
        ):
            add(m[2], m[1], row)
        if all(s.islower() and len(s) == 1 for s in actual):
            if m := re.fullmatch(r"([a-j])\*?[\w.-]+@[\w.-]+,\s+([A-Z]{3,8}),\s+Brasil", t):
                if not _NOT_CODE.search(m[2]):
                    add(m[1], m[2], row)
                continue
            labels = list(re.finditer(r"(?:^|,\s*)([a-j])(?=[A-ZÀ-Þ][a-z])", t))
            for ix, m in enumerate(labels):
                value = t[m.end() : labels[ix + 1].start() if ix + 1 < len(labels) else len(t)].strip(", .")
                if re.match(
                    r"^(?:Departamento|Servi[çc]o|Universidade|Faculdade)\b", value
                ) or re.fullmatch(r"(?:[A-Z][a-z]+ ){1,4}University", value):
                    add(m[1], value, row)
        if m := re.match(r"^\(([ivx]+)\)\s+(.+?)(?:\s+https?://.*)?$", t):
            value = m[2].strip(" .,")
            if _institution(value) and not _DISQUALIFY.search(value):
                add(m[1].upper(), value, row)
    if set(hits) == actual and all(len(values) == 1 for values in hits.values()):
        return [next(iter(values.values())) for values in hits.values()]
    return []


def _end_labels(a, authors, missing):
    """Editorial contact blocks can be spread over the last two pages."""
    roman = {s for u in authors for s in u.get("markers") or [] if re.fullmatch("[IVX]+", s)}
    if len(roman) < 3 or a.count < 2:
        return []
    hits = []
    for p in range(max(1, a.count - 1), a.count + 1):
        for r in a.rows(p):
            m = re.match(
                r"^([IVX]+(?:,\s*[IVX]+)+)\s+((?:Universidade|Instituto|Faculdade)\s+[^.;]{8,176})\.?$",
                r.text,
            )
            if not m:
                continue
            labels = set(re.split(r",\s*", m[1]))
            if labels <= roman:
                for mark in sorted(labels):
                    who = {i for i in missing if mark in authors[i].get("markers", [])}
                    if who:
                        hits.append(Note(m[2], [r], mark, who, "signed_unit"))
    return hits if len({q.code for q in hits}) == len(hits) else []


def _common_appointment(a, authors, notes, head, missing):
    """A department followed by a colon and a list of occupations is a group credit."""
    codes = {s for u in authors for s in u.get("markers") or []}
    if len(codes) < 2 or not all(u.get("markers") for u in authors) or len(notes) != 1:
        return []
    note = notes[0]
    if note.code or note.reason in {"contact", "signature", "signed_unit"}:
        return []
    rows = sorted(a.rows(head), key=lambda r: (r.y, r.x))
    for j, row in enumerate(rows):
        if row.y < a.pages[head - 1]["h"] * 0.62 or not re.match(
            r"^(?:Departamentos?|Servi[çc]o|Instituto|Faculdade) de\b", row.text
        ):
            continue
        band = [row]
        for nxt in rows[j + 1 : j + 5]:
            if abs(nxt.x - row.x) > 40 or nxt.y - band[-1].bottom > 6 or _END.match(nxt.text):
                break
            band.append(nxt)
        place, sep, roles = _join_column(band).partition(":")
        if not sep or not _institution(place) or not re.match(r"\s*[*1]", roles):
            continue
        marked = set(re.findall(r"(?:^|;)\s*(\*+|\d+)\s*(?=[A-ZÀ-Þ])", roles))
        if codes <= marked and fold(note.value)[:19] in fold(place):
            return [Note(note.value, band, "", set(missing), "signed_unit")]
    return []


_UNIT_START = re.compile(
    r"^(?:Universidade|Instituto|Faculdade|Hospital|Escola|Departamento|Centro (?:Universitário|de)|"
    r"Empresa de Pesquisa|Funda[çc][ãa]o|Secretaria|Associa[çc][ãa]o|U[A-Z]{2,6}$)\b"
)


def _shared_byline(a, head, authors, missing):
    """Name block immediately followed by its sole printed unit, not a contact address."""
    if any(set(u.get("markers") or []) - {"*"} for u in authors):
        return []
    by = [l for l in a.byline_rows if l.page == head]
    if not by or max(l.y for l in by) - min(l.y for l in by) > 99:
        return []
    y0 = min(l.y for l in by)
    y1 = max(l.bottom for l in by)
    rows = sorted((r for r in a.rows(head) if y0 - 4 <= r.y < y1 + 45), key=lambda l: (l.y, l.x))
    for j, r in enumerate(rows):
        if not _UNIT_START.match(r.text) or not 0 < r.y - y0 or r.y - y1 > 26:
            continue
        band = [l for l in rows[:j] if l.y < r.y - 2 and l.x < r.end and l.end > r.x]
        if not band or not 0 < r.y - band[-1].y <= 28 or len(band) > 10:
            continue
        text = fold(_join_column(band))
        if not all(fold(u["name"]) in text for u in authors):
            continue
        remainder = text
        for u in authors:
            remainder = remainder.replace(fold(u["name"]), "", 1)
        if len(remainder) > 3 or any(l.y - k.bottom > 16 for k, l in pairwise(band)):
            continue
        if any(_UNIT_START.match(l.text) for l in rows[j + 1 :] if l.y - r.bottom < 20) or re.search(
            r"\([A-Z]\.|;\s*(?:Universidade|Departamento|Instituto|Fundação)", r.text
        ):
            continue
        value = (
            re.split(r"(?:;|,?\s+[^\s,]+@|,?\s+e-?mail:)", r.text, maxsplit=1)[0]
            .strip(" ,.")
            .replace("˗", "-")
        )
        if value.count("(") != value.count(")"):
            continue
        if (
            not _DISQUALIFY.search(value)
            and not _END.search(value)
            and not _REJECT.search(value)
            and 3 < len(value) < 170
            and not value.endswith((" de", " da", " do", "-"))
        ):
            return [Note(value, [r], "", set(missing), "signed_unit")]
    return []


def _named_cards(a, head, authors, missing):
    """Bound a bio by its own byline, local column and the next name or e-mail."""
    names = {fold(u["name"]): i for i, u in enumerate(authors)}
    found = {}
    for p in sorted({head, *range(max(head, a.count - 4), a.count + 1)}):
        rows = sorted(a.rows(p), key=lambda l: (l.y, l.x))
        for j, r in enumerate(rows):
            name = fold(r.text).strip("0123456789")
            if name not in names or names[name] not in missing or len(name) < 8:
                continue
            band = []
            email = False
            last = r
            for n in rows[j + 1 : j + 26]:
                if n.y - r.y > 100:
                    break
                if (abs(n.x - r.x) > 42 and abs(n.end - r.end) > 4) or n.y - r.y < 3:
                    continue
                if n.y - last.bottom > 12:
                    break
                last = n
                if fold(n.text).strip("0123456789") in names or _END.match(n.text):
                    break
                if "orcid.org/" in n.text:
                    continue
                if re.match(
                    r"^(?:Resumo|Abstract|Referências|Palavras|http|Nosso|Este artigo|Av\.|Rua |Avenida )",
                    n.text,
                ):
                    break
                if "@" in n.text or re.match(r"(?i)^e-?mail", n.text):
                    email = True
                    if not re.match(r"(?i)^(?:[^\s]+@|e-?mail)", n.text):
                        band.append(n)
                    break
                band.append(n)
                if len(band) >= 6:
                    break
            if not band:
                continue
            if (
                len(band) >= 2
                and re.match(r"^\dUniversidade", band[0].text)
                and re.match(r"^.+ [-–] [A-Z]{2} [-–] Brasil$", band[-1].text)
            ):
                band.pop()
            text = _join_column(band)
            text = re.split(r"(?i)(?:\s+E-mail[ .:]|@|\bCEP\b|\s+https?://)", text, maxsplit=1)[0].strip(
                " ."
            )
            text = re.sub(r"^\d(?=[A-Z])", "", text)
            if re.match(r"(?i)^Engenheir[oa].{1,40}\(Universidade", text):
                continue
            role = re.search(
                r"(?i)\b(?:professor[a]?|docente|pesquisador[a]?|"
                r"fisioterapeuta|m[eé]dico|director of research|astr[oô]noma)\b",
                text,
            )
            if not email and not role and not _UNIT_START.match(text):
                continue
            if re.search(
                r"(?i)\b(?:trabalho realizado|agradec|artigo|publicad[ao]|recebido|"
                r"extra[íi]do|referência|bibliog|convidad[ao]|profissionais|é autor)\b",
                text,
            ):
                continue
            if re.match(r"(?i)^Doutor[a]? em .+ pela .+\. Professor", text):
                text = text[text.index(". Professor") + 2 :]
            named = re.search(
                r"(?:\bMuseu Nacional da |Corpo de Bombeiros da |Centro Universit[áa]rio de |"
                r"Center for Tobacco Research|Universidade (?:Estadual|Federal) d[aeo] |Universidade Regional |"
                r"Cedeplar/|Divis[ãa]o de Medicina)",
                text,
            )
            if named and not re.search(r"(?i)\b(?:Mestre|Doutor[a]?|Graduad[oa])\s+(?:em|pela)", text):
                value = text[named.start() :]
                if re.match(
                    r"^(?:Dra?\., )?Professor[a]? do Programa|^Professora Associada do Departamento", text
                ):
                    value = _pick(text)
            elif role and not re.search(r"(?i)\b(?:mestr[ea]|doutor[a]?)\s+em .+pela", text):
                value = _pick(text)
            elif email and re.search(r"\b(?:Universidade|Departamento) (?:Federal|Estadual|de )", text):
                value = _work(text)
            else:
                continue
            value = re.split(
                r"(?:\s*\|\s*(?:[A-Z]{2,3}-\d|CEP|Tel|[A-ZÀ-Þ][\w ]+ [-–] [A-Z]{2} [-–] Brasil))",
                value,
                maxsplit=1,
            )[0]
            value = re.split(
                r"(?i)(?:[,.]\s+(?:coordena|docente|atua|é |pesquisador|diretor|E-mail)|"
                r"\.\s+|,?\s+e (?:pesquisador|doutorando))",
                value,
                maxsplit=1,
            )[0].strip(" ,.-")
            if (
                not 4 <= len(value) <= 192
                or _DISQUALIFY.search(value)
                or _REJECT.search(value)
                or value.endswith((" da", " de", " do", " e", " dos", "-"))
            ):
                continue
            if not (
                _institution(value)
                or re.match(r"^(Corpo de Bombeiros|Cedeplar/|Centro Universit|Center for )", value)
            ):
                continue
            k = names[name]
            found.setdefault(k, {})[fold(value)] = Note(value, [r, *band], "", {k}, "signed_unit")
    out = []
    for values in found.values():
        unit = min(values, key=len)
        if all(unit in other for other in values):
            out.append(values[unit])
    return out


def _initials(a, head, authors):
    """Read an entire set of printed initials. Ambiguous initials identify nobody."""
    by = [l for l in a.byline_rows if l.page == head]
    if not by or any(u.get("markers") for u in authors):
        return []
    y = max(l.bottom for l in by)
    rows = sorted((l for l in a.rows(head) if y - 2 <= l.y <= y + 62), key=lambda l: (l.y, l.x))
    if not rows or not _UNIT_START.match(rows[0].text) or rows[0].y - y > 18:
        return []
    initials = {}
    for i, u in enumerate(authors):
        parts = re.findall(r"[^\W\d_]+", u["name"])
        key = "".join(s[0].upper() for s in parts if s.lower() not in {"de", "da", "do", "dos", "das", "e"})
        if key in initials or len(key) < 2:
            return []
        initials[key] = i
    for j, r in enumerate(rows):
        if abs(r.x - rows[0].x) > 15 or (j and r.y - rows[j - 1].bottom > 5):
            break
        if not r.text.endswith((")", ".")):
            continue
        out = []
        used = set()
        for part in re.split(r"(?<=\));\s*", _join_column(rows[: j + 1])):
            m = re.fullmatch(r"(.+?)\s+\(([A-ZÀ-Þ. ;]+)\)\.?", part)
            if not m or not _UNIT_START.match(m[1]):
                break
            value = m[1].split(". ", 1)[0]
            keys = {s.strip().replace(".", "") for s in m[2].split(";")}
            if not keys <= initials.keys() or used & keys or _REJECT.search(value):
                break
            out.append(Note(value, rows[: j + 1], "", {initials[k] for k in keys}, "signed_unit"))
            used.update(keys)
        else:
            if len(out) > 1 and used == initials.keys():
                return out
    return []


def _detached_markers(a, head, authors, notes):
    """A separate single-glyph span must touch the right edge of the author's name."""
    allowed = {q.code for q in notes if q.code}
    if len(allowed) < 2:
        return
    rows = [r for r in a.rows(head) if r.text in allowed]
    for u in authors:
        if u.get("markers"):
            continue
        names = [r for r in a.byline_rows if r.page == head and fold(r.text) == fold(u["name"])]
        labels = {r.text for r in rows for n in names if abs(n.y - r.y) < 3 and -3 <= r.x - n.end <= 5}
        if len(labels) == 1:
            u["markers"] = list(labels)
            a.changes["authors"] = "pt_joined_signature_marker"


def _collective(a, head, authors, notes):
    """Plural footnote applying to a continuous byline with one trailing marker."""
    if len(notes) != 1 or len(authors) < 3 or not notes[0].code:
        return []
    q = notes[0]
    if any(u.get("markers") for u in authors[:-1]) or authors[-1].get("markers") != [q.code]:
        return []
    if not re.match(
        r"^\d\s+(?:Enfermeiros|Professores|Pesquisadores|Médicos) integrantes do grupo\b",
        _join_column(q.rows),
    ):
        return []
    rows = sorted(
        {(l.y, l.x): l for l in a.byline_rows if l.page == head}.values(), key=lambda r: (r.y, r.x)
    )
    if not rows or any(n.y - r.bottom > 7 for r, n in pairwise(rows)):
        return []
    if fold(_join_column(rows)) != "".join(fold(u["name"]) for u in authors) + q.code:
        return []
    return [Note(q.value, q.rows, q.code, set(range(len(authors))), "signed_unit")]


def _repair(a, head, authors, notes):
    """Repair truncated or interleaved note text only with a matching native label."""
    for q in notes:
        q.value = re.sub(r",\s*(?:Rod|Av)$", "", q.value)
        if ", " in q.value:
            first, tail = q.value.rsplit(", ", 1)
            if len(tail) > 16 and first.endswith(" " + tail):
                q.value = first
    suspicious = [
        q
        for q in notes
        if q.code
        and len(q.value) > 40
        and (
            re.search(r"\bHospita de\b|Programa de Pós-Graduação em", q.value)
            or any(l.block < 0 for l in q.rows)
        )
    ]
    if not suspicious:
        return
    replacements = _marker_notes(a, head, authors, set(range(len(authors))))
    for q in suspicious:
        for fix in replacements:
            if not q.code or fix.code != q.code or len(fix.value) < 38:
                continue
            s, t = fold(q.value), fold(fix.value)
            if (s.replace("hospitade", "hospitalde") == t and s != t) or (
                s[:42] == t[:42]
                and s not in t
                and t not in s
                and "Universidade" in fix.value
                and "Universidade" not in q.value
            ):
                q.value, q.rows = fix.value, fix.rows


def _sidebar(a, head, authors, missing):
    """A narrow author column can contain whitespace beside the abstract."""
    if len(authors) < 3 or any(u.get("markers") for u in authors):
        return []
    rows = sorted(a.rows(head), key=lambda l: (l.y, l.x))
    w = a.pages[head - 1]["w"]
    band = [r for r in rows if r.x < w * 0.25 and r.end < w * 0.42]
    names = [fold(u["name"]) for u in authors]
    for start, r in enumerate(band):
        if fold(r.text) != names[0] or r not in a.byline_rows:
            continue
        names_band = band[start : start + len(names)]
        if [fold(l.text) for l in names_band] != names or any(abs(l.x - r.x) > 3 for l in names_band):
            continue
        tail = band[start + len(names) :]
        if not tail or not re.match(r"^Departamento de .+, Serviço", tail[0].text):
            continue
        unit = []
        for n in tail[:6]:
            if abs(n.x - r.x) > 3 or (unit and n.y - unit[-1].bottom > 8) or _END.search(n.text):
                break
            unit.append(n)
            if n.text.endswith("."):
                break
        value = _join_column(unit).strip(" .")
        if re.search(
            r"\b(?:Santa Casa|Hospital|Instituto|Universidade) de\b", value
        ) and not _REJECT.search(value):
            return [Note(value, unit, "", set(missing), "signed_unit")]
    return []


def _other_authors(a, authors, notes):
    """The principal author's note may explicitly identify the rest of the group."""
    if len(notes) != 1 or not notes[0].code or not notes[0].rows:
        return []
    q = notes[0]
    people = {i for i, u in enumerate(authors) if q.code in (u.get("markers") or [])}
    rest = set(range(len(authors))) - people
    if len(people) != 1 or any(authors[i].get("markers") for i in rest):
        return []
    if not re.search(r"(?i)\bautor[a]? principal\b", _join_column(q.rows)):
        return []
    r = q.rows[0]
    rows = sorted(
        (l for l in a.rows(r.page) if r.y - 5 <= l.y <= r.y + 160 and abs(l.x - r.x) < 30),
        key=lambda l: (l.y, l.x),
    )
    for j, line in enumerate(rows):
        if not re.search(r"(?i)\bos demais autores\b", line.text):
            continue
        band = rows[j : j + 3]
        m = re.search(
            r"Os demais autores são (?:alunos|estudantes|professores|pesquisadores)"
            r"(?: de (?:graduação|pós-graduação|mestrado|doutorado))? d[ao] "
            r"((?:Escola|Faculdade|Universidade|Instituto|Departamento) [^.;,]{4,122}?)(?= e (?:bolsistas|pesquisadores)|[.;,])",
            _join_column(band),
        )
        if m and not _REJECT.search(m[1]):
            return [
                Note(q.value, q.rows, q.code, people, "signed_unit"),
                Note(m[1], band, "", rest, "signed_unit"),
            ]
    return []


def _role_groups(a, head, authors):
    """A single byline may alternate groups of full names, occupations, and units."""
    if len(authors) < 3 or any(u.get("markers") for u in authors):
        return []
    role = re.compile(r"^engenheiros?[- ]+agrônomos?(?:\s*\(\s*\d+\s*\))?$", re.IGNORECASE)
    for row in a.byline_rows:
        if row.page != head or len(row.text) > 1400 or row.text.lower().count("engenheiro") < 2:
            continue
        parts = [x.strip(" .") for x in row.text.split(",")]
        group = []
        index = 0
        notes = []
        for j, t in enumerate(parts):
            if index < len(authors) and fold(re.sub(r"^e ", "", t)) == fold(authors[index]["name"]):
                group.append(index)
                index += 1
            elif group and role.fullmatch(t) and j + 1 < len(parts):
                value = parts[j + 1]
                if bool(re.match("(?i)^engenheiros", t)) != (len(group) > 1):
                    break
                if not re.fullmatch(
                    r"(?:Seção de|Estação Experimental de|Instituto|Departamento de|Universidade) [\w -]{3,86}",
                    value,
                ):
                    break
                notes.append(Note(value, [row], "", set(group), "signed_unit"))
                group = []
            elif not notes or notes[-1].value != t:
                break
        else:
            if not group and index == len(authors) and len(notes) > 1:
                return notes
    return []


def _printed_stars(a, head, authors, notes):
    """Read the original OCR spans before markdown cleanup strips double stars."""
    allowed = {q.code for q in notes if q.code and not q.code.strip("*")}
    if "**" not in allowed or any(set(u.get("markers") or []) - allowed - {"*"} for u in authors):
        return
    names = [fold(u["name"]) for u in authors]
    if len(names) != len(set(names)):
        return
    possibilities = set()
    for block in a.ocr(head).get("unified", []):
        rows = block.get("main_text", "").strip().splitlines()
        if len(rows) != len(authors):
            continue
        labels = []
        for n, row in zip(names, rows, strict=True):
            row = re.sub(r"</?sup>|[$^{}]", "", row).strip()
            hit = re.fullmatch(r"([^*]{3,106}?)\s*\(?(\*+)\)?", row)
            if not hit or fold(hit[1]) != n or hit[2] not in allowed:
                break
            labels.append(hit[2])
        else:
            possibilities.add(tuple(labels))
    if len(possibilities) != 1:
        return
    labels = possibilities.pop()
    # A single mark can refer to the paper's conference presentation.
    conference = any(re.match(r"^\*\s*Trabalho apresentado", l.text) for l in a.rows(head))
    if not any(u.get("markers") == [label] for u, label in zip(authors, labels, strict=True)):
        return
    for u, label in zip(authors, labels, strict=True):
        current = u.get("markers") or []
        if current and current != [label] and not (conference and current == ["*"] and "*" not in allowed):
            return
    for u, label in zip(authors, labels, strict=True):
        if u.get("markers") != [label]:
            u["markers"] = [label]
            a.changes["authors"] = "pt_raw_ocr_signature_marker"


def _clinical_posts(a, head, authors, codes):
    """Scanned clinical articles may retain the numbered job list only in OCR."""
    if len(codes) < 2 or not all(c == "I" or c.isdigit() for c in codes) or {"I", "1"} <= codes:
        return []
    labels = {"1" if c == "I" else c: c for c in codes}
    hits = {}
    for row in a.ocr_lines(head):
        if row.y < a.pages[head - 1]["h"] * 0.55 or len(row.text) > 450:
            continue
        if not re.match(r"^\(\d+\)\s+(?:Chefe|Assistente|Diretor)", row.text):
            continue
        for m in re.finditer(
            r"\((\d+)\)\s+(?:Chefe|Assistente|Diretor[a]?) d[ao] "
            r"((?:Pronto Socorro|Secção de|Seção de|Serviço de|Departamento de) [\w -]{5,99})"
            r"(?=\(\d+\)|\.?$)",
            row.text,
        ):
            if m[1] not in labels:
                continue
            code = labels[m[1]]
            who = {i for i, u in enumerate(authors) if code in (u.get("markers") or [])}
            if code in hits or not who:
                return []
            hits[code] = Note(m[2].strip(), [row], code, who, "signed_unit")
    if set(hits) == codes and set().union(*(q.people for q in hits.values())) == set(range(len(authors))):
        return list(hits.values())
    return []


def _repeated_star(a, head, authors, codes):
    """Disambiguate duplicated star labels by a full given name and surname in the same footnote."""
    if len(codes) < 3 or any(code.strip("*") for code in codes):
        return []
    entries = [
        (labels[0], raw, block)
        for labels, raw, block in _runs(a, head)
        if len(labels) == 1 and labels[0] in codes
    ]
    repeated = {k for k in codes if sum(c == k for c, _, _ in entries) > 1}
    if len(repeated) != 1:
        return []
    code = repeated.pop()
    signed = {}
    for mark, raw, block in entries:
        org = _work(raw)
        if not org:
            return []
        address = re.search(r"([\w-]+)\.([\w-]+)@", raw)
        if mark == code and address:
            who = {
                i
                for i, u in enumerate(authors)
                if [fold(u["name"].split()[n]) for n in (0, -1)] == [fold(address[1]), fold(address[2])]
            }
        else:
            who = {i for i, u in enumerate(authors) if mark in (u.get("markers") or [])}
        if len(who) != 1 or signed.keys() & who:
            return []
        i = next(iter(who))
        signed[i] = Note(org, block, mark, who, "signed_unit")
    return list(signed.values()) if len(signed) == len(authors) else []


def _joint_professors(a, head, authors, notes):
    """Disambiguate a title's conference marker from an explicit plural job description."""
    if len(authors) != 2 or len(notes) != 1 or notes[0].code != "**":
        return []
    if {tuple(u.get("markers") or []) for u in authors} != {("*",), ("**",)}:
        return []
    q = notes[0]
    raw = _join_column(q.rows)
    if re.match(r"^Professores adjuntos do Departamento", raw) and any(
        re.match(r"^\*\s*Trabalho apresentado", l.text) for l in a.rows(head)
    ):
        return [Note(q.value, q.rows, q.code, {0, 1}, "signed_unit")]
    jobs = re.findall(r"\bProf\. Dept[o]?\.\s+\w[^/;.]{3,65}/([A-Z]{3,10})\b", raw)
    if len(jobs) == 2 and jobs[0] == jobs[1] == q.value:
        return [Note(q.value, q.rows, q.code, {0, 1}, "signed_unit")]
    return []


def _current_jobs(a, head, authors, notes):
    """When an earlier degree and current employment coexist, prefer the printed post."""
    degrees = {
        q.code: q
        for q in notes
        if q.code
        and re.fullmatch(r"[A-Z]{3,11}", q.value)
        and re.search(r"\bpela " + re.escape(q.value) + r" \(\d{4}\)", _join_column(q.rows))
    }
    if not degrees:
        return
    for labels, raw, block in _runs(a, head):
        if len(labels) != 1 or labels[0] not in degrees:
            continue
        q = degrees[labels[0]]
        if not re.search(r"\bpela " + re.escape(q.value) + r" \(\d{4}\)", raw):
            continue
        job = re.search(r"(?:^|\. )Professora? d[ao] ([A-Z]{3,12})\.", raw)
        if not job or _NOT_CODE.search(job[1]):
            continue
        who = {i for i, u in enumerate(authors) if q.code in (u.get("markers") or [])}
        if who:
            q.value, q.rows, q.people, q.reason = job[1], block, who, "signed_unit"


def _single_credit(a, head, authors, notes):
    """A parent school and department can form a shared byline above a correspondence note."""
    if len(notes) != 1 or notes[0].code:
        return []
    q = notes[0]
    all_people = set(range(len(authors)))
    # All numbered credentials, including individual e-mails, precede the single
    # institution after a common dash. Neither a role nor an address alone suffices.
    if len(authors) >= 2 and all(u.get("markers") == [str(i + 1)] for i, u in enumerate(authors)):
        raw = _join_column(q.rows)
        m = re.fullmatch(r"(.+?)\s+[–—]\s+((?:Universidade|Faculdade|Instituto) [^.;@]{5,148})\.?", raw)
        if m and fold(q.value) == fold(m[2]):
            job = r"(\d+)\.\s+(?:Pós-doutor[a]?|Doutorand[oa]|Mestrand[oa]|Doutor[a]?|Mestr[ea])\s+\S+@\S+"
            if re.fullmatch(r"(?:" + job + r"\s*)+", m[1]) and re.findall(job, m[1]) == [
                str(i + 1) for i in range(len(authors))
            ]:
                return [Note(q.value, q.rows, "", all_people, "signed_unit")]
    if {s for u in authors for s in u.get("markers") or []} != {"*"}:
        return []
    rows = sorted(a.rows(head), key=lambda l: (l.y, l.x))
    for j, r in enumerate(rows[:-3]):
        if not any(t.y == r.y for t in a.byline_rows) or not all(
            fold(u["name"]) in fold(r.text) for u in authors
        ):
            continue
        school, dept, contact = rows[j + 1 : j + 4]
        if not re.match(r"^\*Autor correspondente", contact.text) or contact.y - r.y > 72:
            continue
        if not re.match(r"^(Escola|Faculdade|Instituto) ", school.text) or not dept.text.startswith(
            "Departamento de "
        ):
            continue
        lead = school.text.split(" da Universidade", 1)[0]
        if lead not in dept.text or fold(q.value) != fold(school.text + dept.text):
            continue
        return [Note(school.text + ", " + dept.text, [school, dept], "", all_people, "signed_unit")]
    return []


def supplement(a, authors, notes, head):
    """Preserve existing links. Add only relationships supported by the same article."""
    if len(authors) < 2 or not notes:
        return notes
    if groups := _other_authors(a, authors, notes):
        return groups
    if any("Hospita de" in q.value for q in notes):
        _repair(a, head, authors, notes)
    trial = deepcopy(authors)
    before = _distinct(deepcopy(notes))
    _link(trial, before)
    if all(u.get("affiliation") for u in trial):
        return notes
    connect(a, trial, before)
    missing = {i for i, u in enumerate(trial) if not u.get("affiliation")}
    if not missing:
        return notes
    _detached_markers(a, head, authors, notes)
    _printed_stars(a, head, authors, notes)
    _repair(a, head, authors, notes)
    _current_jobs(a, head, authors, notes)
    codes = {str(c) for u in authors for c in u.get("markers") or []}
    structured = (
        _structured(a, head, authors, codes)
        or _initials(a, head, authors)
        or _role_groups(a, head, authors)
        or _clinical_posts(a, head, authors, codes)
        or _repeated_star(a, head, authors, codes)
        or _joint_professors(a, head, authors, before)
        or _collective(a, head, authors, notes)
        or _single_credit(a, head, authors, before)
    )
    if structured:
        for q in structured:
            for old in notes:
                if (
                    old.value.startswith(q.value + ",")
                    and len(q.value) < 10
                    and not _DISQUALIFY.search(old.value)
                ):
                    q.value = old.value
                    q.rows += old.rows
        return structured
    extra = _common_appointment(a, authors, notes, head, missing)
    if not extra:
        extra = _marker_notes(a, head, authors, missing)
        extra.extend(_end_labels(a, authors, missing))
        remain = missing - {i for q in extra for i in q.people}
        if remain:
            extra.extend(
                _shared_byline(a, head, authors, remain)
                or _sidebar(a, head, authors, remain)
                or _named_cards(a, head, authors, remain)
            )
    for q in extra:
        if q.code:
            continue
        for old in notes:
            if fold(old.value) == fold(q.value) or (
                len(q.value) > 27 and old.value.startswith(q.value + " (")
            ):
                q.people.update(i for i, u in enumerate(trial) if u.get("affiliation") == old.value)
    return [*extra, *notes]
