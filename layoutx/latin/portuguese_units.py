"""Read Portuguese bylines, margin appointments and footnote markers in the PDF."""

from __future__ import annotations

import itertools
import re

from .affiliations import Note, _join_column, _org, _trim, fold

_ROMAN = re.compile(r"^(VIII|VII|VI|IV|IX|III|II|I|X|V)\s*[.)-]?\s*(?=[A-ZÀ-Ý][a-zà-ÿ])")
_PREFIX = re.compile(r"^(\*{1,6}|[¶#†‡]|[1-9]\d?)\s*[.)-]?\s*(?=[A-ZÀ-Ý]|$)")
_ENDMARK = re.compile(r"(?<=[A-Za-zÀ-ÿ)])([1-9]\d?)(?=\s*(?:[;,]|$))")
_ACRONYM = re.compile(
    r"\b(?:UF[A-Z]{1,6}|USP(?:-[A-Z]{1,5})?|UN(?:I|E)[A-Z]{2,8}|PUC[A-Z]{0,5}|"
    r"HCF[A-Z]{3,7}|FM[A-Z]{2,6}|U[A-Z]{2,5}RJ|UFRGS|FEE)\b"
)
_UNIT = re.compile(
    r"(?i)\b(?:setor de|n[úu]cleo de|comit[eê] [A-ZÀ-Ý]|colegiado de|disciplinas? de|"
    r"esta[çc][ãa]o experimental|divis[ãa]o de|departamento d[aoe]|secretaria municipal|"
    r"univ\.?\s+(?:nacl|federal)|centro de estudos|programa de p[óo]s[- ]gradua[çc][ãa]o|"
    r"instituto de [a-zç]|escola de|servi[çc]o de|(?:curso|laborat[óo]rio) de )"
)
_APPOINTMENT = re.compile(
    r"(?i)(?:\bprofessor[ae]?(?:\s+(?:assistente|associad[oa]|adjunt[oa]|titular|doutor[a]?)){0,2}|"
    r"pesquisador[a]?|docente|membro provis[óo]rio|m[eé]dic[oa]|enfermeir[oa]|psic[óo]log[oa])"
    r"(?:\s+(?:d[ao]|n[ao]|da|em)|,)\s+"
)
_LEARNER = re.compile(r"(?i)\b(?:doutorand[oa]|mestrand[oa]|graduand[oa]|acad[eê]mic[ao]|estudante)\b")
_TAIL = re.compile(
    r"(?i)(?:\s*[.;,]\s*(?:[ée](?:\s|$)|com (?:especializa|est[áa]gio|bolsa)|em fase de |"
    r"p[óo]s[- ]doutor|presidente |ex[- ]?presidente |editor\b|atu[aou]\b|mestre\b|"
    r"doutor[a]?\b|pesquisador[a]?\b|formad[oa]\b|coordenador[a]?\b|professor[a]?\b)|"
    r"\s+e (?:membro|integrante|cientista de dados|doutorand[ao]|pesquisador[a]?)\b|"
    r"\s+(?:estudo|trabalho) (?:realizado|desenvolvido)|\s*(?:[.;]|\s)\s*[1-9]\d?\s+"
    r"(?:fonoaudi[oó]log|psic[oó]log|psicanalista|m[ée]dic|professor|enfermeir|assist[a-z]+ prof|"
    r"alun[oa]|universidade|acad[êe]mic|doutor|departamento|engenheir|cirurgi[ãa]o))"
)
_REJECT = re.compile(
    r"(?i)^(?:institui[çc][ãa]o(?:\b(?! de origem))|equipe de sa[úu]de$|"
    r"universidade,?\s+\d|university (?:ave(?:nue)?\b|instructors)|"
    r"hospital universit[áa]rio durante\b|escola\s*\[(?:tese|disserta)|"
    r"associa[çc][ãa]o de professores [a-z]+-|[A-Z]{2,8},\s*\d+\s*p\.?$)|"
    r"\b(?:classifica[çc][ãa]o cl[ií]nica|acesso (?:em |\d)|sob o n[úu]mero|"
    r"\[tese\]|; c(?:19|20)\d\d|^\s*suporte financeiro|"
    r"fund[aç][çc]?[ãa]o de amparo [àa] pesquisa|entretien de\b|"
    r"(?:av\.|rua|avenida) (?:da )?universidade,?\s+\d|[ée]cole et l['’]injonction)"
)


def _institution(t):
    return bool(_UNIT.search(t) or _org(t) or _ACRONYM.search(t))


def _signed_people(t, authors):
    """Require the complete personal name on a short, separate line."""
    names = [(i, fold(a.get("name", ""))) for i, a in enumerate(authors)]
    key = fold(t)
    matches = set()
    for i, name in names:
        if len(name) >= 6 and name in key:
            matches.add(i)
            key = key.replace(name, "", 1)
    return matches if not key.strip("0123456789") or key in {"e", "por", "dr", "dra"} else set()


def _signature_bands(a, head, authors):
    """Handle repeated name-unit rows, including several names over one affiliation."""
    if len(authors) < 2:
        return []
    rows = sorted(a.rows(head), key=lambda r: (r.y, r.x))
    result = []
    waiting, last, prev = set(), set(), None
    for row in rows:
        if prev and (row.y - prev.bottom > 17 or abs(row.x - prev.x) > 0.34 * a.pages[head - 1]["w"]):
            waiting, last = set(), set()
        who = _signed_people(row.text, authors) if len(row.text) < 156 else set()
        if who:
            waiting.update(who)
            last = set()
            prev = row
        elif (
            (waiting or last)
            and len(row.text) < 157
            and _institution(row.text)
            and (
                not re.search(
                    r"(?i)(?:\btrabalho |financia|nota[s]?:|recebido|resumo|@|https?:)",
                    row.text,
                )
            )
        ):
            value = _TAIL.split(row.text, 1)[0].strip(" ,.-;")
            if _institution(value) and len(value) > 2:
                last = waiting or last
                result.append(Note(value, [row], "", set(last), "signed_unit"))
                waiting, prev = set(), row
        elif prev and abs(row.y - prev.y) > 4:
            waiting, last = set(), set()
    if len({frozenset(q.people) for q in result}) >= 2 and (
        len({i for q in result for i in q.people}) == len(authors)
        and not any(
            re.match(r"^\d|.*;\s*\w+", q.value) or q.value.endswith((" de", " e", " do")) for q in result
        )
    ):
        return result
    return []


def _bios(a, authors, head):
    """A named, e-mail-signed entry may give both a former degree and a current post."""
    if any(not u.get("name") for u in authors):
        return []
    result = []
    for p in range(max(head, a.count - 6), a.count + 1):
        if not any("@" in r[-1] for r in a.pages[p - 1]["lines"]):
            continue
        rows = sorted(a.rows(p), key=lambda l: (l.y, l.x))
        for j, row in enumerate(rows):
            if "@" not in row.text:
                continue
            key = fold(row.text.split("@")[0])
            who = {idx for idx, author in enumerate(authors) if key.startswith(fold(author["name"]))}
            if len(who) != 1:
                continue
            block = [row]
            for line in rows[j + 1 : j + 4]:
                if (
                    line.y - block[-1].bottom > 6
                    or "@" in line.text
                    or abs(line.x - row.x) > 25
                    or block[-1].text.endswith(".")
                ):
                    break
                block.append(line)
            t = _join_column(block).split("@", 1)[-1]
            if not _APPOINTMENT.search(t) and not _LEARNER.search(t):
                continue
            value = _pick(t)
            if value and len(value) < 185 and not _REJECT.search(value):
                result.append(Note(value, block, "", who, "signed_unit"))
    return result


def _explicit(a, head, authors, codes):
    """Supplement a flattened OCR marker band only when all authors' codes are present."""
    nums = {s for s in codes if s.isdigit()}
    if len(nums) < 2:
        return []
    for line in a.ocr_lines(head):
        parts = re.split(r"(?:^|[.;]\s+)([1-9])\.?\s+(?=[A-ZÀ-Ý])", line.text)
        if set(parts[1::2]) != nums or len(parts[1::2]) != len(nums):
            continue
        built = []
        for code, raw in zip(parts[1::2], parts[2::2]):
            if re.search(r"(?i)(?:\b[12]\d\d\d\b|[;:]\d+[-–]\d+|@|\bacesso|https?://)", raw):
                continue
            value = _pick(raw)
            if value and not _REJECT.search(value) and len(value) <= 180:
                built.append(Note(value, [line], code, set(), "printed_marker"))
        if len(built) == len(nums):
            return built
    return []


def _direct(a, head, authors):
    rows = a.lines(head)
    for i, l in enumerate(rows):
        if l.y > 0.53 * a.pages[head - 1]["h"]:
            break
        if (
            re.search(r"(?i)esta[çc][ãa]o\s*$", l.text)
            and i + 1 < len(rows)
            and (
                rows[i + 1].text.casefold().startswith("experimental")
                and all(
                    fold(u["name"]) in fold(" ".join(z.text for z in rows[max(0, i - 1) : i + 1]))
                    for u in authors
                )
            )
        ):
            block = [x for x in rows[i : i + 9] if x.y - l.y < 28]
            text = _join_column(block)
            m = re.search(r"(?i)esta[çc][ãa]o experimental .{3,67}, instituto [\w-]{4,34}", text)
            if m:
                return [Note(m[0], block, "", set(range(len(authors))), "signed_unit")]
        if (
            re.match(r"^Disciplinas de .+ \*\w+", l.text)
            and i
            and ("Universidade" in l.text and "*" in rows[i - 1].text)
        ):
            block = rows[i : i + 2] if not l.text.endswith(".") else [l]
            text = _join_column(block)
            start = text.index("Universidade")
            unit = text[start:].strip(" .")
            if 12 < len(unit) < 145:
                return [Note(unit, block, "", set(range(len(authors))), "signed_unit")]
        if (
            i
            and i < len(rows) - 1
            and re.match(r"^Departamento de ", l.text)
            and re.search(r"(?i)\b(?:tese|disserta[çc][ãa]o)\b", rows[i - 1].text)
            and re.match(r"(?i)apresentad[oa] em\b", rows[i + 1].text)
        ):
            return [Note(l.text.rstrip("."), [l], "", set(range(len(authors))), "signed_unit")]
    return []


def _valid(a, note, head, authors):
    raw = " ".join(l.text for l in note.rows)
    value = note.value
    l = note.rows[0]
    if note.reason == "byline" and any(
        sig.page == l.page
        and fold(sig.text).startswith("textoescritopor")
        and (l.end < sig.x or l.x > sig.end)
        for sig in getattr(a, "byline_rows", [])
    ):
        # A credit at the end of a two-column obituary may sit beside
        # the subject's professional history in the preceding column.
        return False
    if re.match(r"^\(\s*[∗•°·]\s*\)", raw) and _NOT_POST.search(raw):
        return False
    if _REJECT.search(value) or _REJECT.search(raw[:220]):
        return False
    if re.search(
        r"(?i)(?:^cnpq\b|^conselho nacional de desenvolvimento|^funda[çc][ãa]o de amparo|"
        r"\bsob$|\bno tema das?\b)",
        value,
    ):
        return False
    if re.search(
        r"(?i)\b(?:s[ãa]o essas as quest[õo]es|recebemos.{0,78}convite|"
        r"coopera[çc][ãa]o t[ée]cnica para o desenvolvimento|t[ií]tulo otorgado por|"
        r"inclu[íi]do no|depositad[oa]s?|independeram da classifica[çc][ãa]o)\b",
        raw,
    ):
        return False
    if l.page > head:
        earlier = [q for q in a.lines(l.page) if q.y < l.y + 3]
        if any(
            fold(q.text)
            in {
                "responsabilidadeeditorial",
                "editoresresponsaveis",
                "editorialboard",
                "comissaoeditorial",
            }
            for q in earlier
        ):
            return False
        if (
            note.code
            and any(
                re.fullmatch(
                    r"(?:\d+)?(?:referencias(?:bibliograficas)?|bibliografia)",
                    fold(q.text),
                )
                for q in earlier
            )
            and re.match(r"^\s*\d+[.-]", raw)
        ):
            return False
        if note.code and (
            re.match(r"^[A-ZÀ-Ý]{3,},\s*[A-ZÀ-Ý]", raw)
            or re.search(r"(?i)(?:^|[\s.])como (?:citar|referenciar)", raw)
        ):
            return False
    if note.reason != "signature":
        return True
    if re.search(
        r"(?i)(?:sob orienta[çc][ãa]o|tese de|com especializa[çc]|est[áa]gio doutoral)",
        raw,
    ):
        return False
    if re.match(r"^Prof\.?\s+[A-ZÀ-Ý]", raw) and not any(fold(u["name"]) in fold(raw) for u in authors):
        return False
    return not re.match(r"(?i)^(?:trabalho|estudo) (?:realizado|desenvolvido) (?:no|na|pel[ao])\b", raw)


def _site(a, head):
    rows = sorted(a.rows(head), key=lambda l: (l.y, l.x))
    for j, row in enumerate(rows):
        if not re.match(
            r"(?i)^\*?\s*(?:trabalho|estudo) (?:realizado|desenvolvido) (?:no|na|pel[ao]) ",
            row.text,
        ):
            continue
        proof = [row]
        for line in rows[j + 1 : j + 10]:
            if proof[-1].text.endswith(".") or line.y - proof[-1].bottom >= 6:
                break
            if abs(row.x - line.x) < 12 and abs(row.size - line.size) < 1.15:
                proof.append(line)
        text = _join_column(proof).split(". ", 1)[0]
        if _institution(text):
            a.evidence["study_site"] = dict(a.location(proof), rule="pt_study_site", quote=text[:300])
            return True
    return False


def _named_markers(a, head, authors):
    rows = a.rows(head)
    printed = {}
    for l in rows:
        if len(l.text) > 88 or not (m := re.search(r"([#¶†‡*]+|\d)(?:;\*)?$", l.text)):
            continue
        for i, author in enumerate(authors):
            if (
                len(fold(author["name"])) > 5
                and fold(l.text[: m.start()]) == fold(author["name"])
                and i not in printed
            ):
                printed[i] = m[1], l
    if len(printed) != len(authors) or len({x[0] for x in printed.values()}) < 2:
        return {}
    return printed


def _by_column(a, head, authors):
    """In an editorial, the three signature rows may all be in the second column."""
    w = a.pages[head - 1]["w"]
    rows = a.rows(head)
    right = [l for l in rows if l.x >= w * 0.5]
    if len(right) < 4:
        return []
    seq = []
    for line, unit in itertools.pairwise(right):
        who = _signed_people(line.text, authors)
        if len(who) != 1 or not 0 < unit.y - line.y < 24 or not _institution(unit.text):
            continue
        value = _TAIL.split(unit.text, 1)[0].strip(" ,;.-")
        if len(value) <= 150 and not _REJECT.search(value):
            seq.append(Note(value, [unit], "", who, "signed_unit"))
    if len(seq) > 1 and len(set().union(*(x.people for x in seq))) == len(authors):
        return seq
    return []


def _result(a, notes, codes, head):
    """Trim contact, source, career and funding tails without deleting faculty names."""
    chosen = []
    for q in notes:
        v = q.value.replace("\uf02d", "–").replace("\uf0b7", "·").replace("Pós- Graduação", "Pós-Graduação")
        if re.fullmatch(r"UMR\s*\d{3,5}", v):
            original = _join_column(q.rows)
            if group := re.search(r"\b[A-Z]{3,10}\s+\(" + re.escape(v) + r"\)", original):
                v = group[0]
        if v.endswith(" Dr"):
            lines = sorted(a.rows(q.rows[0].page), key=lambda r: r.y)
            for j, r in enumerate(lines):
                if not r.text.startswith("Dr. "):
                    continue
                previous = next(
                    (s for s in reversed(lines[max(0, j - 5) : j]) if v[:-3] in s.text),
                    None,
                )
                if previous:
                    v = v[:-2] + r.text.rstrip(".")
                    q.rows = [previous, r]
                    break
        if v == "Universidade do" and q.code:
            lines = a.rows(q.rows[0].page)
            given = [l for l in lines if l.text.startswith(q.code) and l.text.endswith(v)]
            next_col = [
                l
                for l in lines
                if given
                and l.x > given[0].end
                and l.y < given[0].y
                and l.text.startswith("Estado de ")
                and abs(l.size - given[0].size) < 0.7
            ]
            if len(given) == len(next_col) == 1:
                q.rows = [*given, *next_col]
                v += " " + re.split(r",\s*\d{4,}", next_col[0].text)[0]
        if re.search(
            r"(?i)^(?:cnpq\b|conselho nacional de desenvolvimento|"
            r"funda[çc][ãa]o de amparo|institui[çc][ãa]o\b(?! de origem)|"
            r"professor[a]?$|bolsista\b)",
            v,
        ):
            proof = _join_column(q.rows)
            if not (funded := re.search(r"\bCNPq\b.{0,72}?\b([A-Z]{3,9}/U[A-Z][A-Za-z]{2,8})\b", proof)):
                continue
            v = funded[1]
        if v.endswith(
            (
                "Gral",
                " Dr",
                "“Dr",
                "Prof",
                "Curso de Pós",
                "Department of",
                "de São",
                "do Rio",
                "Universidade do",
                "University of",
            )
        ):
            p = q.rows[0].page
            rows = sorted(a.rows(p), key=lambda r: (r.y, r.x))
            match = None
            for j, r in enumerate(rows):
                if v not in r.text:
                    continue
                block = [r]
                for l in rows[j + 1 : j + 7]:
                    if l.y - block[-1].bottom > 8:
                        break
                    if (abs(l.x - r.x) < 37 or block[-1].text.endswith("-")) and abs(l.size - r.size) < 2:
                        block.append(l)
                        break
                raw = _join_column(block)
                raw = raw[raw.find(v) :] if v in raw else ""
                expanded = re.match(
                    re.escape(v)
                    + r"(?:\.\s+(?:Dr\.\s+)?[A-ZÀ-Ý][\wà-ÿ.-]+(?:\s+[A-ZÀ-Ý][\wà-ÿ-]+){0,4}[”\"]?|"
                    r"-Gradua[çc][ãa]o em [A-ZÀ-Ý][\wà-ÿ-]+|"
                    r"\s+(?:Rio Grande do Sul|Estado de Santa Catarina|Paulo|Grande|Texas at Austin|"
                    r"Obstetrics and Gynecology, University of Toronto))",
                    raw,
                )
                if expanded:
                    match = expanded[0]
                    q.rows = block
                    break
            if match:
                v = match
        v = re.split(
            r"(?i)(?:\s+doi\b|\s+com a pesquisa\b|,?\s+(?:na )?linha de pesquisa\b|"
            r"\s*(?:;|,)\s*(?:m[eé]dico|bolsist|[0-9]{2,}(?:[.-]|,)|C\.\s*P\.|cx\b|rod\.|"
            r"rua |avenida |av\.|estrada |km |caixa postal|alameda |e\. [a-z]+ street)|"
            r"\.\s+(?:o autor|[1-9]\d?\s*(?:[A-ZÀ-Ý]|$))|:\s+\d+\s*fonoaudi|"
            r"\s+(?:servir de elemento|ensaio de |et\.?\s*alii|e consultor de|O _ \{|"
            r"com aux[íi]lio d|na [áa]rea de bot[âa]nica|[0-9]+EPAMIG))",
            v,
            maxsplit=1,
        )[0].strip(" .;,-")
        if re.search(r"(?i)(?:\w+-\s+e a |\bclassifica[çc][ãa]o cl[ií]nica\b)", v):
            continue
        v = (
            re.sub(r"\s+\d$", "", v)
            if re.search(r"(?i)\b(?:university of|hospital,|brasil|PR-BR)", v)
            else v
        )
        if q.code.isdigit() and re.search(r"[a-zà-ÿ]" + re.escape(q.code) + r"$", v):
            v = v[: -len(q.code)]
        if v in {"The University of", "University of", "Universidade do"}:
            continue
        if len(v) < 3 or _REJECT.search(v):
            continue
        q.value = v
        chosen.append(q)
    if any(q.reason == "byline" and q.rows[0].page == head for q in chosen) and len(chosen) >= 3:
        text = " ".join(row[-1] for row in a.pages[head - 1]["lines"])
        if len(re.findall(r"(?i)\b(?:introdu[çc][ãa]o|resultados|objetivo[s]?)\s*:", text)) >= 4:
            chosen = [q for q in chosen if q.reason != "signature"]
    return chosen


_NEW_UNIT = (
    r"(?:Universidade|Universidad|University|Instituto|Faculdade|Escola|Hospital|"
    r"Centro|Departamento|Department|College|School|Laborat[óo]rio)\b"
)
_INLINE_UNIT = re.compile(r"(?:^|[,;]\s*)([a-z])\s*(?=" + _NEW_UNIT + ")")
_NOT_POST = re.compile(
    r"(?i)(?:@|https?://|\b(?:doi|financia\w*|aux[ií]lio|suporte|agradec\w*|fomento|bolsa|"
    r"fapesp|cnpq|apoio|correspond\w*|endere[çc]o|rua|avenida|cep|submetid\w*|recebid\w*|"
    r"aceit\w*|accepted|received|resumo|refer[eê]ncia\w*|publica[çc][ãa]o|edito[r]a?|"
    r"trabalho|projeto|estudo|pesquisa realizada|congresso|disserta[çc][ãa]o|tese)\b|\d{4})"
)


def _printed_units(a, head, authors, codes):
    """Read a series of labelled units or one shared, bracketed footnote."""
    labels = {c for c in codes if re.fullmatch("[a-z]", c)}
    byline = [r for r in getattr(a, "byline_rows", []) if r.page == head]
    if len(labels) >= 2 and byline and all(set(u.get("markers") or []) & labels for u in authors):
        y = max(r.bottom for r in byline)
        for r in a.rows(head):
            if not -3 <= r.y - y < 28 or _NOT_POST.search(r.text):
                continue
            marks = list(_INLINE_UNIT.finditer(r.text))
            if len(marks) != len(labels) or {m[1] for m in marks} != labels or marks[0].start() != 0:
                continue
            ends = [m.start() for m in marks[1:]] + [len(r.text)]
            group = []
            for m, end in zip(marks, ends):
                value = r.text[m.end() : end].strip(" .;,")
                if 9 <= len(value) < 155 and _institution(value) and not _REJECT.search(value):
                    group.append(Note(value, [r], m[1], set(), "printed_marker"))
            if len(group) == len(labels):
                return group
    # A scanned asterisk inside parentheses can surface as a bullet or
    # degree sign. Only the single marker common to every signature qualifies.
    if codes != {"*"} or not all(u.get("markers") == ["*"] for u in authors):
        return []
    notes = []
    rows = sorted(a.rows(head), key=lambda r: (r.y, r.x))
    for r in rows:
        if r.y < a.pages[head - 1]["h"] * 0.66:
            continue
        m = re.match(r"^\(\s*[*∗•°·]\s*\)\s*[-–—:]?\s*(.*)$", r.text)
        if not m:
            continue
        band, value = [r], m[1]
        if not value:
            neighbor = next(
                (s for s in rows if s.block == r.block and 0 < s.x - r.end < 25 and abs(s.y - r.y) < 3),
                None,
            )
            if neighbor:
                band.append(neighbor)
                value = neighbor.text
        if (
            re.match(_NEW_UNIT, value)
            and 10 <= len(value) < 160
            and _institution(value)
            and not _NOT_POST.search(value)
            and not _REJECT.search(value)
        ):
            notes.append(Note(value.rstrip(" ."), band, "*", set(), "printed_marker"))
    return notes if len(notes) == 1 else []


def _signed_post(a, head, author):
    """An editor or signatory can state a post immediately under the name."""
    name = fold(author.get("name", ""))
    if len(name) < 7:
        return []
    post = re.compile(
        r"^(?:(?:Membro|Presidente|Diretor[a]?) d[ao] )?"
        r"((?:Comiss[ãa]o [^.;]{3,80} d[ao] )?(?:Sociedade|Associa[çc][ãa]o|Academia) [^.;]{5,120})\.?$"
    )
    clinic = re.compile(r"^(Cl[ií]nica privada d[ao] Dr[a]?\.? ([^,]+))(?:,.*)?$")
    out = []
    for p in sorted({head, a.count}):
        rows = sorted(a.rows(p), key=lambda r: (r.y, r.x))
        for signature in rows:
            if fold(signature.text) != name:
                continue
            after = [
                r
                for r in rows
                if signature.y + 2 < r.y < signature.bottom + 32
                and r.x < signature.end
                and r.end > signature.x
            ]
            if not after or after[0].y - signature.bottom > 10:
                continue
            r = after[0]
            block = [r]
            if (
                len(after) > 1
                and after[1].block == r.block
                and after[1].y - r.bottom < 6
                and re.match(r"^d[ao] (Sociedade|Associa[çc][ãa]o|Academia)\b", after[1].text)
            ):
                block.append(after[1])
            raw = _join_column(block)
            if _NOT_POST.search(raw) or _REJECT.search(raw):
                continue
            if (
                ((m := clinic.fullmatch(raw)) and fold(m[2]) == name)
                or (m := post.fullmatch(raw))
                and (
                    m[1] != raw.rstrip(".")
                    or r.block == signature.block
                    and abs(r.size - signature.size) < 1.5
                )
            ):
                value = m[1]
            else:
                continue
            out.append(Note(value, [signature, *block], "", {0}, "signed_unit"))
    return out if len(out) == 1 else []


def _rescue(a, head, authors):
    """Read an isolated author's footer or a sequence of signed contact cards."""
    result = []
    for p in range(head, a.count + 1):
        for row in a.ocr_lines(p):
            if "Contato:" in row.text and "Universidade" in row.text and "|" in row.text:
                for m in re.finditer(r"(\d)(Universidade [^@]{10,230}?)\.?\s+Contato:", row.text):
                    for i, author in enumerate(authors):
                        if m[1] in (author.get("markers") or []) and fold(row.text[: m.start()]).endswith(
                            fold(author.get("name", ""))
                        ):
                            result.append(Note(m[2].rstrip(" ."), [row], m[1], {i}, "signed_unit"))
        if len(authors) > 1:
            continue
        name = fold(authors[0].get("name", ""))
        markers = authors[0].get("markers") or []
        rows = a.lines(p)
        for j, row in enumerate(rows):
            single = fold(row.text).startswith(name) and _APPOINTMENT.search(row.text) and len(name) >= 6
            starred = "*" in markers and re.match(r"^[*•]\s*Professor[a]?\s+do\s+Departamento", row.text)
            if not single and not starred:
                if (
                    "@" in row.text
                    and row.y > a.pages[p - 1]["h"] * 0.61
                    and re.match(
                        r"^[1-9]\s+Universidade [^,]{4,85},\s*e-?mail\s*:",
                        row.text,
                        flags=re.IGNORECASE,
                    )
                    and row.text[0] in markers
                ):
                    value = row.text[1:].split(",")[0].strip()
                    return [Note(value, [row], row.text[0], {0}, "signed_unit")]
                continue
            block = [row]
            for r in rows[j + 1 : j + 3]:
                if abs(r.x - row.x) > 34 or r.y - block[-1].bottom > 8 or block[-1].text.endswith("."):
                    break
                block.append(r)
            raw = _join_column(block)
            if "@" not in raw and "Versão revista" not in raw:
                continue
            match = _APPOINTMENT.search(raw)
            if match and _institution(raw[match.end() :]):
                v = re.split(r"\.\s+|@|[;,]\s*E-?mail", raw[match.end() :])[0].strip(" .,")
                if len(v) < 180:
                    return [Note(v, block, "*" if starred else "", {0}, "signed_unit")]
    return result


def review_possible(meta, possible):
    excluded, open_items = [], []
    for p, t in possible:
        if re.match(r"(?i)^\d+[.) ]+\s*(?:tese de doutorado|tesis de doctorado)", t):
            why = "列出学位论文信息，未表明作者现任单位。"
        elif re.search(r"(?i)\b(?:pesquisa investiga|uma instituição que forma)\b", t):
            why = "机构词出自研究对象的描述。"
        elif re.search(r"(?i)declara[çc][õo]es do professor", t):
            why = "该单位属于文中受访者。"
        elif t.endswith(" University") and any(fold(u["name"]) in fold(t) for u in meta["authors"]):
            why = "英文标题中的 University 单词未给出具体单位名称。"
        else:
            open_items.append((p, t))
            continue
        excluded.append((p, why))
    return open_items, excluded


def refine(a, meta, notes, possible, head):
    from .portuguese_links import supplement

    result = _refine(a, meta, notes, possible, head)
    return supplement(a, meta["authors"], result, head)


def _refine(a, meta, notes, possible, head):
    authors = meta["authors"]
    # A medical credential can intervene between the last surname and its
    # superscript. Confirm the other signatures and the complete number run.
    for l in a.rows(head):
        if not l.superscripts or not 2 <= len(authors) <= 12 or authors[-1].get("markers"):
            continue
        superscripts = re.findall(r"\d+", l.superscripts)
        if (
            superscripts == [str(j + 1) for j in range(len(authors))]
            and all(u.get("markers") == [str(j + 1)] for j, u in enumerate(authors[:-1]))
            and re.search(r"(?i)(?:Ph\.?D|M\.?D|F[A-Z]{3,8})\s*\d+$", l.text)
            and all(fold(u.get("name", "")) in fold(l.text) for u in authors)
        ):
            authors[-1]["markers"] = [superscripts[-1]]
            a.changes["authors"] = "pt_medical_suffix"
    codes = {str(c) for u in authors for c in u.get("markers") or []}
    clean = []
    for q in notes:
        if not _valid(a, q, head, authors):
            continue
        q.value = _TAIL.split(q.value, 1)[0].strip(" ;,.-")
        if q.value and not _REJECT.search(q.value):
            clean.append(q)
    explicit = (
        _postfix(a, head, {s for s in codes if s.isdigit() or re.fullmatch("[a-z]", s)})
        or _signature_bands(a, head, authors)
        or _by_column(a, head, authors)
        or _direct(a, head, authors)
    )
    if explicit:
        return _result(a, explicit, codes, head)
    labels = _named_markers(a, head, authors)
    if labels:
        numbers = {m for m, _ in labels.values()}
        printed = _labelled(a, head, authors, numbers)
        if printed and {q.code for q in printed} == numbers:
            for i, (mark, line) in labels.items():
                for q in printed:
                    if q.code == mark:
                        q.people.add(i)
                        q.reason = "signed_unit"
                if authors[i].get("markers") != [mark]:
                    authors[i]["markers"] = [mark]
                    a.changes["authors"] = "pt_native_byline_markers"
            return _result(a, printed, codes, head)
    for q in clean:
        if q.value.endswith(("Hospital", "Instituto de Medicina Integral")):
            for line in a.rows(head):
                if q.value in line.text and (
                    m := re.search(
                        re.escape(q.value) + r"\s+Professor(?:\s+[A-ZÀ-Ý][a-zà-ÿ]+){1,4}",
                        line.text,
                    )
                ):
                    q.value, q.rows = m[0], [line]
                    break
    seen = {q.code for q in clean if q.code}
    unresolved = {s for s in codes if s not in seen}
    conflict = len(seen) < sum(bool(q.code) for q in clean)
    if codes and (
        unresolved
        or conflict
        or any(s in {"I", "II", "III"} for s in codes)
        or any(
            re.search(r"(?i)\b(?:department of|hospital, university of [a-z]+ \d)$", q.value) for q in clean
        )
    ):
        printed = _labelled(a, head, authors, codes) or _explicit(a, head, authors, codes)
        if printed and (not seen or len({q.code for q in printed} & codes) >= len(seen & codes)):
            result = _result(a, printed, codes, head)
            if result:
                return result
    if not clean or (len(authors) > 1 and not codes):
        bios = _bios(a, authors, head)
        if bios and len(set().union(*(q.people for q in bios))) == len(authors):
            return bios
    clean = _result(a, clean, codes, head)
    if not clean or (len(clean) == 1 and codes == {"*"} and clean[0].code != "*"):
        clean = _printed_units(a, head, authors, codes) or clean
    if not clean and len(authors) == 1:
        clean = _signed_post(a, head, authors[0])
    if not clean:
        clean = _rescue(a, head, authors)
    if not clean and _site(a, head):
        possible.append((head, a.evidence["study_site"]["quote"]))
    return clean


def _postfix(a, head, codes):
    if len(codes) < 2:
        return []
    groups = []
    for row in sorted(a.rows(head), key=lambda l: (l.y, l.x)):
        if row.y > a.pages[head - 1]["h"] * 0.57 or row.size > 12:
            continue
        if re.fullmatch(r"[a-z]\w+ .{9,120} & [a-z][A-ZÀ-Ý].{10,122}", row.text):
            parts = row.text.split(" & ")
            if {x[0] for x in parts} == codes and all(_institution(x[1:]) for x in parts):
                return [Note(x[1:], [row], x[0], set(), "suffix_marker") for x in parts]
        if not row.superscripts or not any(c in row.superscripts for c in codes):
            continue
        if not groups or abs(row.size - groups[-1][-1].size) > 0.6 or row.y - groups[-1][-1].bottom > 9:
            groups.append([])
        groups[-1].append(row)
    for group in groups:
        pieces = re.split(r";\s*|(?<=Brasil)\s+(?=[A-ZÀ-Ý])", _join_column(group))
        parsed = []
        for piece in pieces:
            m = re.match(r"^(.{5,200}?)(?:,\s*)?([1-9])(?=,|$|\s+[A-ZÀ-Ý])", piece)
            if (
                m
                and m[2] in codes
                and (_institution(m[1]) or re.search(r"(?:Institute|University)$", m[1]))
            ):
                parsed.append(Note(m[1].strip(", "), group, m[2], set(), "suffix_marker"))
        if len(parsed) == len(codes) and {q.code for q in parsed} == codes:
            return parsed
    for row in a.rows(head):
        if ";" not in row.text or row.y > a.pages[head - 1]["h"] * 0.57:
            continue
        pos, result = 0, []
        for m in _ENDMARK.finditer(row.text):
            value = row.text[pos : m.start()].strip(" ;,")
            if m[1] not in codes or not _institution(value) or len(value) > 146:
                break
            result.append(Note(value, [row], m[1], set(), "suffix_marker"))
            pos = m.end()
        if {r.code for r in result} == codes:
            return result
    return []


def _pick(t):
    original = t
    jobs = (
        []
        if re.match(r"^(?:Universidade|Instituto|Faculdade)\s", t)
        else list(_APPOINTMENT.finditer(original))
    )
    for pos in reversed(jobs):
        after = original[pos.end() :]
        if _institution(after.split(". ", 1)[0]):
            t = after
            break
    candidates = [m.start() for rx in (_UNIT, _ACRONYM) if (m := rx.search(t))]
    if m := _org(t):
        candidates.append(m.start())
    if not candidates:
        return ""
    raw = _TAIL.split(t[min(candidates) :], 1)[0].strip(" .:;,-")
    if raw.startswith(("Hospital,", "University,")) and (
        m := re.search(r"(?:[A-Z][a-zA-Z]+\s+){1,3}(?:Hospital|University),", t)
    ):
        raw = t[m.start() :]
    # A named hospital or institute may itself be named for a professor.
    value = _trim(raw) if not re.search(r"\bProfessor [A-Z][a-z]", raw) else raw
    value = re.split(r"(?i),\s*(?:rua |av[. ]|faixa de |caixa postal|Fone\b|CEP\b|e-mail)", value)[0]
    return value.strip(" .;,-") if len(value) >= 3 and _institution(value) else ""


def _labelled(a, head, authors, codes):
    """Do not assign the preceding note to a person whose row only lists a job."""
    rows = sorted(a.rows(head), key=lambda l: (l.y, l.x))
    for expr in (_ROMAN, _PREFIX):
        grouped = []
        for i, row in enumerate(rows):
            marker = expr.match(row.text)
            if not marker or row.size > 12.4 or row.y < a.pages[head - 1]["h"] * 0.12:
                continue
            code = marker[1]
            if code not in codes and code not in {"¶", "#"}:
                continue
            section = [row]
            for line in rows[i + 1 :]:
                if line.y - section[-1].bottom > 9 or len(section) > 5:
                    break
                if (
                    line.x >= row.end + 52
                    and row.end - row.x > 20
                    or line.end < row.x - 12
                    or line.x - row.x > a.pages[head - 1]["w"] * 0.16
                    and abs(line.x - row.x) > 46
                    and not section[-1].text.endswith("-")
                ):
                    continue
                if abs(line.size - row.size) > 1.65 and len(row.text) > 3:
                    break
                if expr.match(line.text) or re.match(
                    r"(?i)^(?:endere[çc]o|correspond|suporte|recebido|aceito|autor correspondente|"
                    r"trabalho realizado|agradecimento|introdu[cç][aã]o|resumo|abstract)",
                    line.text,
                ):
                    break
                section.append(line)
                if line.text.endswith(".") and len(section) > 2:
                    break
            raw = _join_column(section)
            if raw.startswith(code):
                raw = raw[len(code) :].lstrip(" .)-")
            if len(raw) > 500 or not re.search(
                r"(?i)(?:\b(?:professor|doutor|acad[eê]mic|"
                r"fonoaudi[oó]log|m[eé]dic|psic[oó]log)|"
                r"[A-ZÀ-Ý])",
                raw,
            ):
                continue
            if re.search(
                r"(?i)(?:; c[12]\d{3}|\bacesso em|[\[]tese\]|https?://|"
                r"\b(?:tabela|figura|resultados|nota)\b)",
                raw,
            ):
                continue
            value = _pick(raw)
            if value and len(value) <= 226 and not _REJECT.search(value):
                grouped.append(Note(value, section, code, set(), "printed_marker"))
        if len({x.code for x in grouped}) != len(grouped) or len(grouped) < 2:
            continue
        if (
            expr is _ROMAN
            or codes <= {x.code for x in grouped}
            or ((codes & {x.code for x in grouped}) and {x.code for x in grouped} >= {"*", "#", "¶"})
        ):
            return grouped
        if len(grouped) >= 3 and len(grouped) >= len(codes) * 0.75:
            return grouped
    return []
