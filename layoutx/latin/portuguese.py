"""Brazilian journal front matter from printed type, headings and running imprints."""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections import defaultdict
from dataclasses import replace
from difflib import SequenceMatcher

from ..ru.source import aligned, clean


def _fold(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


def _key(text):
    return re.sub(r"[\W_]+", "", _fold(text))


def _value(meta, key):
    v = meta.get(key)
    return v.get("value") if isinstance(v, dict) else v


def _close(s, t):
    if not s or not t or abs(len(s) - len(t)) > max(len(s), len(t)) * 0.4:
        return 0
    return SequenceMatcher(None, s, t, autojunk=False).ratio()


def _page(a):
    """Some offprints include the issue cover and editorial board before the paper."""
    front = _key(" ".join(l.text for l in a.first[:12]))
    if a.count >= 3 and "ufrgs" in front and "nestaedicao" in front:
        return 3
    if a.count >= 3 and "estudosavancados" in front and len(a.first) < 6 and len(a.lines(2)) < 5:
        return 3
    if (
        len(a.first) < 4 and a.count > 1 and not any(len(l.text) > 5 and l.size >= 9 for l in a.first)
    ) and not any(len(l.text) > 26 for l in a.ocr_lines(1)):
        return 2
    return 1


def _text(s):
    s = re.sub(r"\$\s*\^\{([^{}]+)}\s*\$|\^\{([^{}]+)}", r"\1\2", s)
    return clean(s.translate(str.maketrans("\x91\x92\x93\x94\x96\x97", "‘’“”–—"))).strip("# ")


def _part(s):
    return re.sub(
        r"(?i)^(?:artigos?|resenhas?|original articles?|dossi[eê]|entrevista|"
        r"artigo original|artigo cient[ií]fico|pesquisa|revis[aã]o|relato de pesquisa|"
        r"resultados|editorial|notas e comunica[cç][oõ]es|resumo de tese|"
        r"ci[eê]ncias? agr[aá]rias?|revis[aã]o de literatura|prote[cç][aã]o de plantas|"
        r"revis[aã]o sistem[aá]tica|parte experimental|relato de caso|original article|"
        r"artigo de revis[aã]o|documentos|notas sobre livros/booknotes|"
        r"correla[cç][aã]o cl[ií]nico-radiol[oó]gica|ci[eê]ncia & sa[uú]de coletiva)\s*[:.]?$",
        "",
        s,
    )


def _label(s):
    return re.match(
        r"(?i)^(?:(?:r[eé]sumo|abstract|resumen|sinopse|summary|resenha|"
        r"introdu[cç][aã]o|palavras[- ]?chave|key[- ]?words?|descritores|"
        r"agradecimentos|material e m[eé]todos|resultados e discuss[aã]o|"
        r"refer[eê]ncias(?: bibliogr[aá]ficas)?(?=$|[.:])|conclus[oõ]es|correspond[eê]ncia)"
        r"(?:$|[:.\s–-])|(?:issn|doi|https?|www|orcid)\b)",
        s.strip("*# "),
    )


def _candidate(s):
    return (
        len(_key(s)) >= 3
        and len(s) <= 510
        and not _label(s)
        and _part(s)
        and not re.match(
            r"(?i)^(?:artigo original|relato de caso|revis[aã]o sistem[aá]tica|"
            r"dossi[eê]:|art[ií]culo original|n[oó]tas sobre livros)\s+\w+",
            s,
        )
        and not re.search(
            r"(?i)https?[:/]|www\.|@|\b(?:vol\.?|n[.º°]|v\.)\s*\d+[,.]|"
            r"\b(?:ISSN|ISBN|DOI|ORCID)\b|\b(?:19|20)\d\d\s*;\s*\d+",
            s,
        )
    )


def _word_wrap(lines):
    text = ""
    for row in lines:
        s = _text(row.text)
        if text.endswith("-") and s[:1].isalnum():
            text += s
        else:
            text += " " + s
    return clean(text)


def _title_text(lines):
    text = _word_wrap(lines)
    text = text.replace("*", "") if lines[0].block < 0 else text
    text = re.sub(r"[\s*∗†‡¹²³⁴⁵⁶⁷⁸⁹#^]+$", "", text)
    last = lines[-1]
    if last.superscripts:
        mark = last.superscripts.split(",")[-1].strip()
        if mark and text.endswith(mark) and mark.isdigit():
            text = text[: -len(mark)]
    if last.block < 0 and re.search(r"\^\{\d+\}", last.text):
        text = re.sub(r"\d{1,2}$", "", text)
    return text.strip(" *∗†‡")


def _accented_heading(a, text, rows):
    """A display font can leave accents visible on paper but absent from its text map."""
    if not rows or not text.isascii() or len(text) < 15 or rows[0].size < 14:
        return None
    page = rows[0].page
    readings = a.ocr_lines(page)[:10]
    data = a.ocr(page)
    # Merged blocks sometimes inherit the box of an adjacent byline. The
    # original OCR heading still has its own text and exact coordinates.
    for row in list(readings):
        if row.block >= 0 or not data.get("w") or not data.get("h"):
            continue
        for group in (data["unified"][-row.block - 1].get("members") or {}).values():
            for member in group:
                if not member.get("box") or not member.get("text"):
                    continue
                x, y, end, bottom = member["box"]
                sx, sy = a.pages[page - 1]["w"] / data["w"], a.pages[page - 1]["h"] / data["h"]
                readings.append(
                    replace(
                        row,
                        x=x * sx,
                        y=y * sy,
                        end=end * sx,
                        bottom=bottom * sy,
                        text=clean(member["text"].lstrip("# ").replace("*", "")),
                    )
                )
    for line in readings:
        if abs(line.y - rows[0].y) > 12 or line.bottom < rows[-1].y:
            continue
        # OCR can include a following byline. Never allow it to change
        # the title boundary, the words, or any existing punctuation.
        candidate = line.text[: len(text)]
        if (
            candidate.isascii()
            or line.text[len(text) : len(text) + 1].isalpha()
            or any(
                _fold(left) != _fold(right) and (left, right) != (" ", "-")
                for left, right in zip(text, candidate)
            )
            or len(candidate) != len(text)
        ):
            continue
        words = re.findall(r"\w+", candidate)
        accented = [w for w in words if not w.isascii()]
        if accented and all(w.casefold() in a.word_forms for w in accented):
            return candidate, line


def _headings(a, p):
    result = []
    raw = a.ocr(p).get("unified") or []
    for line in a.ocr_lines(p):
        b = raw[-line.block - 1]
        if (
            (b.get("type") in ("Section-header", "Title") or (b.get("main_text") or "").startswith("#"))
            and _candidate(line.text)
            and line.y < a.h * 0.47
        ):
            result.append(line)
    return result


def _english(s):
    words = re.findall(r"\w+", _fold(s))
    return sum(
        w
        in {
            "the",
            "and",
            "in",
            "as",
            "for",
            "of",
            "on",
            "with",
            "an",
            "among",
            "from",
            "into",
            "to",
            "study",
            "effects",
            "assessment",
            "evaluation",
            "analysis",
            "brazilian",
            "brazil",
            "using",
            "learning",
            "development",
            "health",
            "students",
            "after",
            "before",
            "challenges",
            "diagnosis",
            "treatment",
            "results",
            "patients",
            "teaching",
            "between",
            "during",
        }
        for w in words
    )


def _portuguese(s):
    words = re.findall(r"\w+", _fold(s))
    return sum(
        w
        in {
            "de",
            "da",
            "dos",
            "do",
            "no",
            "na",
            "nas",
            "nos",
            "das",
            "um",
            "uma",
            "em",
            "os",
            "pelo",
            "para",
            "com",
            "que",
            "por",
            "sobre",
            "ao",
            "e",
            "aos",
            "entre",
            "brasil",
            "brasileira",
            "atraves",
            "estudo",
        }
        for w in words
    ) + int("ç" in s.casefold())


def _title_band(a, p, text, band, prior):
    # OCR often joins the bilingual pair or the byline in one heading.
    # Split at a baseline/style change, keeping the printed Portuguese heading.
    start, end = band[0], band[-1]
    lines = a.lines(p)
    covered = [
        l
        for l in lines
        if l.y >= start.y - 7
        and l.y < end.bottom - 2
        and l.end > start.x
        and l.x < start.end
        and l.size >= 8.4
        and l.bottom - l.y < 3 * l.size
        and len(_key(l.text)) >= 2
    ]
    if start.block >= 0:
        covered = band
    if not covered:
        return text, band
    key = _key(text)
    if len(covered) > 1:
        first = covered[0]
        for j in range(1, len(covered)):
            l, prev = covered[j], covered[j - 1]
            before, after = _title_text(covered[:j]), _title_text(covered[j:])
            if l.y - prev.y < 0.45 * prev.size or len(_key(before)) < 8:
                continue
            changed = (
                l.y - prev.y >= prev.size * 1.45
                or abs(l.size - first.size) > 1
                or l.italic != first.italic
                or l.bold != first.bold
            )
            en = _english(after) >= 2 or _english(after) >= 1 and _portuguese(after) == 0
            author_tail = (
                j == len(covered) - 1
                and l.x - first.x > a.w * 0.16
                and _pieces(_signed_text(l))
                and len(before) > 36
                and before.isupper()
                and not l.text.isupper()
            )
            if (
                author_tail
                or (
                    changed
                    and (
                        en
                        and _english(after) >= 2
                        and _portuguese(before) > 0
                        or abs(l.size - first.size) > 3
                        and _pieces(_signed_text(l))
                        or l.y - prev.y >= prev.size * 1.96
                        and _pieces(_signed_text(l))
                    )
                    or len(after) > 18
                    and _english(after) >= 2
                    and _portuguese(before) > 0
                    and _english(before) == 0
                    and _portuguese(after) == 0
                )
            ) and _close(_key(_title_text(covered)), key) > 0.82:
                return before, covered[:j]
    # Some journals set the subtitle in a smaller font on the next line.
    if start.block >= 0 and end in lines:
        tail = lines[lines.index(end) + 1 :][:6]
        add = []
        for l in tail:
            prev = add[-1] if add else end
            if (
                l.y - prev.y < 0.58 * prev.size
                or l.y - prev.y > 1.88 * prev.size
                or l.size < 10
                or l.size >= start.size * 0.99
                or _label(l.text)
                or _pieces(_signed_text(l))
                or l.y >= a.h * 0.5
                or add
                and abs(l.size - add[0].size) > 0.6
                or l.italic != start.italic
                or re.search(r"[\x80-\x9f�]", l.text)
            ):
                break
            add.append(l)
        if add and _portuguese(_word_wrap(add)) > 0 and not _english(_word_wrap(add)):
            full = _title_text(band + add)
            if _key(full) == _key(prior) or (start.size >= 17 and end.size > add[0].size and len(text) < 108):
                return full, band + add
    return text, band


def _display_and_heading(a, p, lines, headings, prior, choices):
    old = _key(prior)
    for h in headings:
        if h.y > 0.45 * a.h or len(_key(h.text)) < 10:
            continue
        selected = [
            row
            for row in lines
            if row.bottom > h.y + 2
            and row.y < h.bottom - 2
            and row.end > h.x
            and row.x < h.end
            and len(_key(row.text)) > 2
        ]
        if not selected:
            continue
        selected[0]
        top = max(l.size for l in selected)
        if top < 9 or h.y < 0.061 * a.h and top < 12 or h.y > a.h * 0.3 and p != 1:
            continue
        proof = [row for row in selected if row.size >= top * 0.83]
        full = _key(_word_wrap(proof))
        match = _title_text([h])
        key = _key(match)
        if full != key and key.startswith(full) and 9 < len(full) < len(key):
            visible = re.sub(r"[^\w]+", "", match)
            if len(visible) > len(full) + 3 and key != old:
                continue
        if _close(full, key) < 0.68 and key != old and not any(_key(row.text) in key for row in proof):
            continue
        if len(key) > 330 or re.search(
            r"(?i)^(\d+(\.\d+)? )?(?:introdu[cç][aã]o|participantes|refer[eê]ncias|"
            r"revis[aã]o sistem[aá]tica|prote[cç][aã]o de plantas|relato de caso|"
            r"autoria|enfermagem|correla[cç][aã]o cl[ií]nico-radiol[oó]gica)\b",
            match,
        ):
            continue
        score = min(top, 24) + 8 + min(4, len(key) / 14) - 12 * h.y / a.h
        if key == old:
            score += 4
        if re.search(
            r"(?i)\b(?:the|and|with|among|from|effects of|on the|in the|of the)\b",
            match,
        ):
            score -= 5
        if len(key) < 16:
            score -= 3
        if (
            key == full
            and len(selected) == len(proof)
            and not re.search(r"[\u0080-\u009f�]", "".join(l.text for l in proof))
        ):
            choices.append((score, _title_text(proof), proof))
        else:
            choices.append((score, match, [h]))


def _title(a, p, prior):
    """Score coherent display bands only. A repeated OCR heading supports a band."""
    lines = a.lines(p)
    headings = _headings(a, p)
    keys = {_key(l.text) for l in headings}
    old = _key(prior)
    choices = []
    for n, l in enumerate(lines):
        if l.y > a.h * 0.48 or l.size < 8.7 or l.x < 12 or not _candidate(l.text):
            continue
        if l.bottom - l.y > l.size * 3 or (l.y < a.h * 0.145 and _PAIR.search(l.text)):
            continue
        band = [l]
        for t in lines[n + 1 : n + 13]:
            prev = band[-1]
            if (
                t.x > max(r.end for r in band) + 8 or t.end < min(r.x for r in band) - 8
            ) and t.y <= prev.y + l.size * 1.55:
                continue
            if (
                abs(t.size - l.size) > max(0.65, l.size * 0.065)
                or t.bold != l.bold
                or t.italic != l.italic
                or t.y - prev.y > 1.86 * l.size
                or t.y < prev.y + l.size * 0.48
                or _label(t.text)
                or len(t.text) > 140
                or "@" in t.text
            ):
                break
            if t.block != prev.block and t.y - prev.y > 1.36 * l.size and _key(_title_text(band)) in keys:
                break
            band.append(t)
        text = _title_text(band)
        key = _key(text)
        if len(key) < 6 or len(text) > 445:
            continue
        score = min(l.size, 24) + 1.8 * l.bold + min(4, len(key) / 14) - 10 * l.y / a.h
        if key in keys:
            score += 6
        if key == old:
            score += 4
        if l.bold and l.y < a.h * 0.18 and len(key) > 36:
            score += 3
        if l.y > a.h * 0.38 and p == 1:
            score -= 5
        if re.search(r"(?:[IVX]{1,4}|\d+|[*∗])$", text) and _pieces(_signed_text(l)) and len(key) < 30:
            score -= 6
        if (
            n
            and lines[n - 1].block == l.block
            and lines[n - 1].size == l.size
            and l.y - lines[n - 1].y < l.size * 1.4
        ):
            score -= 5
        if l.y < a.h * 0.07 and l.size <= 12:
            score -= 6
        if len(key) < 14 or re.search(r"(?i)^(?:[a-z]\.?\s*){1,3}$", text):
            score -= 4
        if re.search(r"(?i)\b(?:the|and|with|among|from|effects of|on the|in the|of the)\b", text):
            score -= 3
        choices.append((score, text, band))
    _display_and_heading(a, p, lines, headings, prior, choices)
    if choices:
        _, text, band = max(choices, key=lambda z: z[0])
        start = band[0]
        if len(lines) >= 5 and (start.size >= 11 or start.block < 0 or start.size >= 8.7 and start.bold):
            if (
                headings
                and headings[0].bottom < start.y
                and headings[0].y < a.h * 0.12
                and _key(headings[0].text) == old
            ):
                return _title_text(headings[:1]), headings[:1]
            return _title_band(a, p, text, band, prior)
    if headings:
        for line in headings:
            if len(_key(line.text)) > 14:
                return _title_text([line]), [line]
    if choices:
        _, text, band = max(choices, key=lambda z: z[0])
        return text, band
    return "", []


# A byline can contain superscript numbers, letters, roman numerals, stars
# and several coauthors across one or more baselines.
_MARKERS = "0123456789¹²³⁴⁵⁶⁷⁸⁹⁰*∗†‡⁎"
_PARTICLES = {
    "de",
    "do",
    "da",
    "dos",
    "das",
    "del",
    "di",
    "du",
    "e",
    "y",
    "la",
    "van",
    "von",
    "d",
    "des",
    "den",
}
_NOT_NAME = re.compile(
    r"(?i)\b(?:universidad\w*|institut\w*|centro|departament\w*|faculdade|fundacao|grupo|"
    r"programa|especializ\w+|prof\w*|doutor\w*|graduad\w*|graduacao|mestre|mestrad\w*|pos|"
    r"revista|hospital|escola|pesquis\w*|curso|laboratorio|biblioteca|colegio|academia|"
    r"conselho|servico|associacao|edito\w*|engenharia|introducao|sumario|objetivos?|"
    r"abstract|resumo|resumen|relato|artigo|publicad\w+|recebido|aceito|estudo|estudos|"
    r"resenhas?|analise|educacao|palavras|comunicacao|resultados?|teoria|"
    r"brazil|porto alegre|rio de janeiro|sao paulo|minas gerais|fundamentos|"
    r"belo horizonte|jaboticabal|campinas|curitiba|salvador ba|instituicao|cidade universitaria|"
    r"predio|campus|universitari\w*|review|articles?|articulos|quimica|enfermagem|artes|homenagem|producao|"
    r"santa catarina|artigos|coordenador\w*|entomology|rio grande do sul|ribeirao preto|arquivos?|editoras?|"
    r"caixa postal|joao pessoa|campina grande|assuntos gerais|nota tecnica|endereco|rua|avenida|av\. |"
    r"blood|pressure|opiniao|opinion|tax|service|origem|traducao|referencias|diretrizes|immunoperoxidase|"
    r"fase a\s*guda|publicacoes|diretor\w*|secretari\w*|recife|arquivo|tribunal|index|throat|"
    r"material e metodo\w*|publlshers|publishers|sociedade brasileira|congresso|traducao|"
    r"fortaleza|deutscher|caring|practice|origen|intensivos|aguda|metodo|interpelando|"
    r"management|economia|saude|ciencia\w*|histor\w*|the|of|with|from|in|research|"
    r"university|department|faculty|school|section|study|original|editorial|title|"
    r"correo|email|endereco|autor\w*|orientador\w*|contato|revisao|correspond\w*)\b"
)


def _is_name(name):
    tokens = name.split()
    if not 2 <= len(tokens) <= 10 or len(name) > 88 or _NOT_NAME.search(_fold(name)):
        return False
    if not re.fullmatch(r"[^\W\d_][^\W\d_.'’\-]*(?:[^\d_]*[^\W\d_])?\.?", name):
        return False
    if re.search(r"[^\w.'’\-\s]", name):
        return False
    if any(
        t[:1].islower() and t.casefold() not in _PARTICLES and not t.startswith(("d’", "d'")) for t in tokens
    ):
        return False
    if tokens[-1].lower() in _PARTICLES or tokens[0].casefold() in {
        "a",
        "o",
        "os",
        "as",
        "um",
        "uma",
        "e",
        "de",
        "da",
        "do",
        "dos",
        "das",
        "em",
        "para",
        "por",
        "no",
        "na",
        "como",
        "brasileira",
        "on",
        "seção",
        "relações",
        "ministro",
    }:
        return False
    if name.endswith((" Brasil", " BRASIL")) and (len(tokens) < 3 or " - " in name):
        return False
    return len(_key(name)) >= 5 and sum(len(t.strip(".")) > 1 for t in tokens) >= 1


def _normal_marks(mark):
    mark = mark.translate(str.maketrans("¹²³⁴⁵⁶⁷⁸⁹⁰∗⁎", "1234567890**"))
    return re.findall(r"\d{1,2}|\*+|†+|‡+|[a-z]|[IVX]+", mark)


def _signed_text(row):
    s = row.text
    s = re.sub(
        r"([1-9])([¹²³⁴⁵⁶⁷⁸⁹])",
        lambda m: m[1] if int(m[1]) == unicodedata.digit(m[2]) else m[0],
        s,
    )
    if row.baseline_text and re.search(r"[a-zIVX]", row.superscripts):
        # Locate the actual superscript spans instead of removing every
        # occurrence of a superscript letter in the author's given name.
        seq = SequenceMatcher(None, row.baseline_text, s, autojunk=False)
        for op, _, _, start, end in reversed(seq.get_opcodes()):
            if op == "insert" and re.fullmatch(r"[a-zIVX*∗†‡0-9,.\s]+", s[start:end]):
                mark = s[start:end].strip(" ,.")
                if mark:
                    s = s[:start] + "§" + mark + "§" + (" " if s[start:end].endswith(" ") else "") + s[end:]
    s = _text(s)
    s = re.sub(r"(?i)^(?:Ms\.|Me\.|Msc\.|Profª)\s+", "", s)
    s = re.sub(r"^(?:&|e)\s+", "", s)
    s = re.sub(r"§([a-z])([*∗]?)§\1(?=\W|$)", r"\1§\1\2§", s.replace("¶", "*"))
    s = re.sub(r"\s+(?:USP|UF[A-Z]{2,5}|UNICAMP|PUC[-/][A-Z]{2})$", "", s)
    s = s.replace("˜a", "ã").replace("˜o", "õ").replace("c¸", "ç")
    s = re.sub(r"\((?:Fisioterapeuta|Medico|Médico|Psicólogo|Nutricionista)\)", "", s)
    s = re.sub(r"(?<=\w)\s*\(([ivx]{1,5})\)", lambda m: "§" + m[1].upper() + "§", s)
    s = re.sub(r"\s+(?:iD|ID)(?=\s*[;,])", "", s)
    s = re.sub(r"\s+([a-z])\.\s+(?=[A-Z])", lambda m: " " + m[1].upper() + ". ", s)
    s = re.sub(
        r"(?i)^(?:resenhad[oa]s? por|por(?:/by)?|autor(?:es)?\s*:|entrevista realizada por|comentado por:)\s+",
        "",
        s,
    )
    s = re.sub(
        r"(?i)\s*[-–,]?\s*\(?(?:orcid\s*:\s*)?(?:https?://)?(?:orcid\.org/)?\d{4}-\d{4}-\d{4}-[\dX]{4}\)?",
        "",
        s,
    )
    s = re.sub(r'\s*\((?:["\'~]+|[A-ZÁÉÍÓÚ-]+,\s*[^)]+|[^()]*@[^()]*|)\)\s*$', "", s)
    s = re.sub(r"(?<=\d)[-–](?=\d)", ",", s)
    s = re.sub(r"\s*\([A-Z][A-Z0-9ÁÉÍÓÚ./\-]{1,20}\)(?=[*0-9⁰¹²³⁴⁵⁶⁷⁸⁹]+$)", "", s)
    s = re.sub(r"^(\s*[|■•]\s*)", "", s).rstrip(" •|")
    s = re.sub(r"(?<=\w)\s+[•*]$", "*", s)
    s = re.sub(
        r"([A-Za-zÀ-ÿ])´([aeiou])",
        lambda m: m[1] + unicodedata.normalize("NFC", m[2] + "\u0301"),
        s,
    )
    s = re.sub(r"(?i)\b(?:prof\.|dr[a]?\.|ph\.d\.)\s+", "", s)
    s = re.sub("[\ue000-\uf8ff\u200c\u200d]", "", s)
    s = re.sub(r"(?i),\s*(?:TSA|Ph\.?D\.?|M\.?D\.?)(?=\d|[,;]|$)", "", s)
    # The regional surgical college credential precedes its author's
    # affiliation number. Keep that number on the same side of the delimiter.
    s = re.sub(r",\s*[AT]CBC-[A-Z]{2}\s*(?=[0-9¹²³⁴⁵⁶⁷⁸⁹]+(?:\s*[,;.]|$))", "", s)
    s = re.sub(r"\(([\d*∗, ]+)\)", r"\1", s)
    s = re.sub(
        r"(?i)<?\s*[\w.+-]+@[\w.\-]+>?|\(?https?://(?:www\.)?orcid\.org/[\dX-]+\)?|\(\d{4}-\d{4}-\d{4}-[\dX]{4}\)",
        "",
        s,
    )
    s = re.split(
        r"(?i)\s+[-–—|]\s*(?=Universi|Faculd|Institu|Hospit|Fundac|Centro|Esc[oô]la|Departamento)",
        s,
    )[0]
    s = re.sub(r"\s*(?:iD|ID|ORCID)\s*$", "", s)
    s = re.sub(r"\s*\([A-Z][A-Z0-9ÁÉÍÓÚ./\-]{1,20}\)(?:\s*et\.?\s*al(?:ii)?\.?)?\s*$", "", s)
    s = re.sub(r"\s*[\[(]([a-z](?:,\s*[a-z])*|[IVX]+)[\])]", r"§\1§", s)
    s = re.sub(r"(?<=[a-záéíóúãõç.])([IVX]{1,5})(?=[,;\s]|$)", r"§\1§", s)
    s = re.sub(r"(?<=\w),?\s+([IVX]{1,6})(?=[,;\s]|$)", r"§\1§", s)
    s = re.sub(r"\s+([*∗†‡])", r"\1", s)
    s = re.sub(r"\s*([,;])\s*(?:[,;]\s*)+", r"\1 ", s)
    return s.strip()


def _pieces(s):
    if "@" in s or "http" in s or ":" in s or len(s) > 600:
        return []
    if re.match(r"^\d{1,2}\s+[A-ZÀ-Þ]", s):
        s = re.sub(
            r"(?:^|,\s*)(\d{1,2})\s+([A-ZÀ-Þ][^,]+)",
            lambda m: ("; " if m.start() else "") + m[2] + m[1],
            s,
        )
    # In “A. Silva, *B. Costa” the star is attached to Costa. Moving
    # it across the comma reverses the printed affiliation.
    s = re.sub(
        r"([,;]\s*)([*∗†‡]+)([A-ZÀ-Þ][^,;]+)",
        lambda m: m[1] + m[3].rstrip() + m[2],
        s,
    )
    s = re.sub(
        r"§([a-zIVX, .]+)§",
        lambda m: "§" + m[1].replace(",", ".").replace(" ", "") + "§",
        s,
    )
    s = re.sub(r"(§[a-zIVX.]+§)(?=[A-ZÀ-Þ][a-zA-ZÀ-ÿ])", r"\1;", s)
    s = re.sub(rf"(?<=[{_MARKERS}§])\s+(?=[A-ZÀ-Þ][a-zA-ZÀ-ÿ])", ";", s)
    s = re.sub(r"\s+(?:&|and|y)\s+(?=[A-ZÀ-Þ])", ";", s)
    s = re.sub(r"(?<=\w)\s+[eE]\s+(?=[A-ZÀ-Þ][\w.'-]+\s+[A-ZÀ-Þ])", ";", s)
    s = re.sub(rf"(?<=[{_MARKERS}§])\s+[eE]\s+(?=[A-ZÀ-Þ])", ";", s)
    # Many Brazilian agronomy and laboratory journals use SURNAME, initials.
    s = re.sub(r"^([A-Z][a-zà-ÿ]+),\s+([A-ZÀ-Þ][^;,0-9§]+)(§[IVX]+§)$", r"\2 \1\3", s)
    s = re.sub(
        r"(^|[;,]\s*)([A-ZÀ-Þ][A-ZÀ-Þ'-]{2,}(?:\s+[A-ZÀ-Þ'-]{2,})?),\s*((?:[A-ZÀ-Þ]\.\s*){1,6}|(?:[A-ZÀ-Þ]\.)+[A-ZÀ-Þ])(?=[0-9¹²³⁴⁵⁶⁷⁸⁹;§,]|$)",
        lambda m: m[1] + m[3].strip() + " " + m[2],
        s,
    )
    if re.search(r"(^|;\s*)[A-ZÀ-Þ-]{3,},\s+[A-ZÀ-Þ][a-zà-ÿ]", s) and ";" in s:
        s = re.sub(
            r"(^|;\s*)([A-ZÀ-Þ-]{3,}),\s*([^§;0-9*]+)",
            lambda m: m[1] + m[3].strip() + " " + m[2],
            s,
        )
    s = re.sub(r",\s*(?=[^\W\d_])", ";", s)
    pairs = []
    for part in s.split(";"):
        part = part.strip(" ,•|")
        part = re.sub(r"\s+(?:e|and|&)$", "", part).rstrip()
        mark = re.search(rf"((?:§[^§]+§|[{_MARKERS}])(?:[ ,{_MARKERS}]*))\.?$", part)
        code = _normal_marks(mark[1]) if mark else []
        name = (part[: mark.start()] if mark else part).strip(" ,")
        name = re.sub(r"^[IVX]{1,5}\s+(?=[A-ZÀ-Þ]{2})", "", name)
        if not _is_name(name) and name.endswith(".") and len(name.split()[-1]) > 3:
            name = name[:-1]
        if _is_name(name):
            pairs.append((name, code))
    return pairs


def _byline_segments(a, p, title):
    """Recover names wrapped in a column, preserving the full bounding boxes."""
    top, bottom = title[0].y, title[-1].bottom
    rows = a.lines(p)
    usable = []
    for row in rows:
        if row.y < 12 or row.y > a.h * 0.87 or row.size < 4 or row.y < top - 170 or row.y > bottom + 520:
            continue
        overlay = top - 1 <= row.y < bottom - 1
        if (
            row in title
            or _label(row.text)
            or _key(row.text) in {"resumo", "abstract", "resumen"}
            or (overlay and row.end > min(r.x for r in title) + 6 and row.x < max(r.end for r in title) - 6)
        ):
            continue
        if _PAIR.search(row.text) or _VOL.search(row.text) or _MED.search(row.text):
            continue
        s = _signed_text(row)
        # A line starting with the lower-case remainder of a surname would
        # normally be rejected. Require a marked list, the same column, and
        # the complete spelling in the OCR block before joining across fonts.
        if usable and re.match(r"^[a-zà-ÿ]{2,}[0-9¹²³⁴⁵⁶⁷⁸⁹]+(?:[;,.]|$)", s):
            prev, before = usable[-1]
            if (
                re.search(r"[0-9¹²³⁴⁵⁶⁷⁸⁹][;,].* [A-ZÀ-Þ][a-zà-ÿ]+-$", before)
                and abs(prev.x - row.x) < 4
                and -3 < row.y - prev.bottom < prev.size
                and prev.bold == row.bold
            ):
                piece = before[:-1] + s
                names = _pieces(piece)
                if (
                    len(names) >= 2
                    and all(marks for _, marks in names)
                    and any(
                        abs(l.y - prev.y) < 8
                        and l.bottom >= row.bottom - 8
                        and _key(l.text) == _key(prev.text + row.text)
                        for l in a.ocr_lines(p)
                    )
                ):
                    usable[-1] = (
                        replace(
                            prev,
                            end=max(prev.end, row.end),
                            bottom=row.bottom,
                            text=prev.text + " " + row.text,
                        ),
                        piece,
                    )
                    continue
        if (
            not s
            or len(s) > 350
            or s[0].islower()
            and s.split()[0] not in _PARTICLES
            or not re.search(r"[^\W\d_]", s)
            or _NOT_NAME.search(_fold(s))
        ):
            continue
        if not re.fullmatch(r"[\w\s.'’\-,;&*§∗†‡¹²³⁴⁵⁶⁷⁸⁹⁰]+", s):
            continue
        if usable:
            prev, before = usable[-1]
            adjacent = (
                abs(row.size - prev.size) <= 0.85
                and row.bold == prev.bold
                and -row.size * 0.38 < row.y - prev.bottom < row.size * 1.25
                or abs(row.size - prev.size) <= 0.85
                and row.bold == prev.bold
                and row.size * 0.52 <= row.y - prev.y <= row.size * 1.55
            )
            if (
                adjacent
                and row.x < prev.end + 12
                and prev.x < row.end + 12
                and not (
                    row.text.startswith("e ")
                    or row.y - prev.bottom > row.size * 0.7
                    and prev.block == row.block
                    or before.isupper()
                    and len(before.split()) == 1
                    and not s.isupper()
                    and prev.block != row.block
                )
            ):
                tail = re.split(r"[,;&]", before)[-1].strip()
                first = re.split(r"[,;&]", s)[0].strip()
                bridge = re.search(r"[a-zA-ZÀ-ÿ.]$", tail) and (
                    re.search(r"[,;&]", before)
                    or len(tail.split()) == 1
                    or len(first.split()) == 1
                    or tail.split()[-1].lower() in _PARTICLES
                    or first.split()
                    and first.split()[0].lower() in _PARTICLES
                    or before.isupper()
                    and s.isupper()
                    and re.search(r"[§*∗0-9]", first)
                    or re.search(r"[§*∗0-9¹²³⁴⁵⁶⁷⁸⁹]", first)
                    and row.x > a.w * 0.10
                    and row.end < a.w * 0.32
                )
                if bridge or re.search(r";\s*[A-ZÀ-Þ-]{3,},$", before):
                    piece = before + " " + s
                    if _pieces(piece) and len(piece) <= 580:
                        joined = replace(
                            prev,
                            x=min(prev.x, row.x),
                            end=max(prev.end, row.end),
                            bottom=row.bottom,
                            text=prev.text + " " + row.text,
                        )
                        usable[-1] = (joined, piece)
                        continue
        usable.append((row, s))
    return usable


def _author_rows(a, p, title, prior):
    if not title:
        return []
    rows = a.lines(p)
    bottom = title[-1].bottom
    top = title[0].y
    previous = {_key(u.get("name") or "") for u in prior if isinstance(u, dict)}
    found = []
    for row, s in _byline_segments(a, p, title):
        pairs = _pieces(s)
        # A line ending in E inside the same narrow marked biography block
        # often joins the two parts of a single compound surname.
        if (
            len(pairs) == 2
            and not pairs[0][1]
            and pairs[1][1]
            and re.fullmatch(r"[A-ZÀ-Þ ]+ E [A-ZÀ-Þ ]+\d{1,2}", s)
            and any(l.block == row.block and l.text.endswith(" E") for l in rows)
        ):
            pairs = [(s.rstrip("0123456789"), pairs[1][1])]
        if not pairs:
            continue
        context = (
            any(
                re.search(
                    r"(?i)@|orcid|universidade|universidad|hospital|professor|doutor|institut",
                    l.text,
                )
                for l in rows
                if 0 < l.y - row.y < 32 or l == row
            )
            or "@" in row.text
            or "orcid" in row.text
        )
        matches = sum(_key(v[0]) in previous for v in pairs)
        marked = sum(bool(v[1]) for v in pairs)
        score = 3 * bool(marked) + min(4, len(pairs) - 1) + 3 * bool(matches) + 2.7 * context
        score += row.italic + 0.5 * row.bold + 0.8 * (row.size >= 9)
        score += 2 if row.y >= bottom - 1 else 0.9
        score -= min(3, min(abs(row.y - bottom), abs(row.y - top)) / 85)
        if row.text.isupper() and not marked and not matches:
            score -= 0.7
        if len(s) > sum(len(pair[0]) for pair in pairs) * 1.6 + 13:
            score -= 4
        if row.y < a.h * 0.063 or any(
            _label(t.text) and t.x <= row.x + 15
            for t in rows
            if bottom < t.y < row.y and not re.search(r"(?i)orcid|http|@|doi", t.text)
        ):
            score -= 4
        if not matches and not marked and not context and row.size < 9 and row.y > bottom + 60:
            score -= 2
        if (not marked and not context and row.size > 18 and not matches) or row.size > 25:
            score -= 4
        if not marked and not context and all(s.isupper() for s, _ in pairs) and len(s) > 24 and not matches:
            score -= 2
        if row.y >= bottom - 2 and row.y < bottom + 55:
            score += 1.5
        if any(w[1] for w in pairs):
            score += 1
        if row.size >= 13 and abs(row.y - bottom) < 260 and len(pairs) == 1 and len(pairs[0][0]) >= 9:
            score += 2
        if marked and row.size >= 8 and row.y > bottom + 320:
            score += 1.6
        if top - 1 <= row.y < bottom and marked:
            score += 2
        found.append((score, row, pairs))
    if not found:
        return []
    if any(any(v[1] for v in pairs) for _, _, pairs in found):
        found = [(score, row, pairs) for score, row, pairs in found if score >= 0 or any(v[1] for v in pairs)]
    found.sort(key=lambda item: (item[1].y, item[1].x))

    def cluster(item):
        score, row, _pairs = item
        similar = sum(
            1
            for weight, l, t in found
            if l != row
            and abs(l.size - row.size) < 0.4
            and abs(l.y - row.y) < 125
            and row.bold == l.bold
            and weight > 0.25
        )
        return score + min(similar, 3) * 0.8

    best = max(found, key=cluster)
    if best[0] < 1:
        return []
    band = [best]
    idx = found.index(best)
    for seq in (reversed(found[:idx]), found[idx + 1 :]):
        prev = best[1]
        for candidate in seq:
            score, row, pairs = candidate
            similar = abs(row.size - best[1].size) < 0.45 and row.bold == best[1].bold
            marked = any(x[1] for x in pairs)
            both_marked = marked and any(x[1] for x in best[2])
            maxgap = 100 if similar and score > 0 else 52 if score > 1 else 33
            if abs(prev.y - row.y) > maxgap:
                if abs(prev.y - row.y) > 100:
                    break
                continue
            if (row.y < top - 3) != (best[1].y < top - 3) and not both_marked:
                break
            if (
                abs(row.size - best[1].size) > (2.25 if both_marked else 1.15)
                or (row.bold != best[1].bold and not both_marked)
                or (score < -0.25 and not both_marked)
                or score < -2
            ):
                continue
            prev = row
            band.append(candidate)
    band.sort(key=lambda v: (v[1].y, v[1].x))
    return [(row, name, markers) for _, row, pairs in band for name, markers in pairs]


def _starred_continuation(a, p, candidates):
    """Read the last row of a scanned byline when the PDF stops at a comma."""
    printed = list(dict.fromkeys(r for r, _, _ in candidates))
    if (
        len(printed) < 2
        or not printed[-1].text.endswith(",")
        or not all(m and re.fullmatch(r"\*+", m[0]) for _, _, m in candidates)
    ):
        return
    summary = next(
        (l for l in a.lines(p) if 0 < l.y - printed[-1].bottom < 55 and re.match(r"(?i)^Resumo\b", l.text)),
        None,
    )
    if not summary:
        return
    notes = {
        stars
        for l in a.lines(p)
        if l.y > a.h * 0.75
        for stars in re.findall(r"(?<!\*)(\*+)(?=[A-ZÀ-Þ])", l.text)
    }
    native = [(name, marks) for _, name, marks in candidates]
    for row in a.ocr_lines(p):
        if row.block >= 0 or abs(row.y - printed[0].y) > 6 or row.bottom < summary.y:
            continue
        block = a.ocr(p)["unified"][-row.block - 1]
        # Unified Markdown removes consecutive stars. Check the original OCR
        # readings, and require one that preserves both the printed line breaks
        # and every distinct footnote marker. All readings must agree on names.
        names, complete = [], []
        for source in (block.get("members") or {}).values():
            raw = "\n".join(r.get("text") or "" for r in source)
            lead = re.split(r"(?i)\n\s*\**Resumo\b", raw, maxsplit=1)
            if len(lead) != 2:
                continue
            text = lead[0].strip()
            if text.startswith("*") and text.endswith("*") and "\\*" in text:
                text = text[1:-1].replace("\\*", "*")
            pairs = _pieces(clean(text))
            if len(pairs) <= len(native) or pairs[: len(native)] != native:
                continue
            names.append([name for name, _ in pairs])
            lines = text.splitlines()
            if (
                len(lines) == len(printed) + 1
                and all(_signed_text(r) == clean(t) for r, t in zip(printed, lines))
                and all(m and len(m) == 1 for _, m in pairs)
                and {m[0] for _, m in pairs} == notes
            ):
                complete.append((pairs, lines[-1]))
        if len(names) >= 2 and all(v == names[0] for v in names) and len(complete) == 1:
            pairs, text = complete[0]
            tail = replace(row, text=text, y=printed[-1].bottom, bottom=summary.y)
            return [*candidates, *((tail, name, marks) for name, marks in pairs[len(native) :])]


def _numbered_column(a, p, candidates):
    """Recover a missed name between aligned signatures with damaged raised numerals."""
    first, last = candidates[0][0], candidates[-1][0]
    if (
        first.page != p
        or last.page != p
        or first.block < 0
        or not 0 < last.y - first.y < a.h * 0.20
        or not all(re.search(r"\s\([\dIlZ]{1,2}\)$", row.text) for row, _, _ in candidates)
    ):
        return
    rows = [
        row
        for row in a.lines(p)
        if first.y <= row.y <= last.y and abs(row.x - first.x) < 3 and abs(row.size - first.size) < 0.6
    ]
    if not len(candidates) <= len(rows) <= 12:
        return
    readings = [re.fullmatch(r"(.+?)\s+\((\d{1,2}|[IlZ])\)", row.text) for row in rows]
    if not all(m and _is_name(m[1]) for m in readings) or not any(m[2] in ("I", "l", "Z") for m in readings):
        return
    original = {row for row, _, _ in candidates}
    if [m[1] for row, m in zip(rows, readings) if row in original] != [name for _, name, _ in candidates]:
        return
    for line in a.ocr_lines(p):
        if line.block >= 0 or abs(line.x - first.x) > 6 or line.y > first.bottom or line.bottom < last.y:
            continue
        # A merged OCR block may transpose two names. Read its independent
        # line-level sources and require two agreeing with the native order.
        block = a.ocr(p)["unified"][-line.block - 1]
        supported = []
        for group in (block.get("members") or {}).values():
            lines = [s for item in group for s in (item.get("text") or "").splitlines() if s.strip()]
            if len(lines) != len(rows):
                continue
            parsed = [
                re.fullmatch(r"(.+?)\s*\((\d{1,2})\)", clean(re.sub(r"</?sup>|[*$^{}]", "", s)))
                for s in lines
            ]
            if all(
                alt and pdf[1] == alt[1] and (not pdf[2].isdigit() or pdf[2] == alt[2])
                for pdf, alt in zip(readings, parsed)
            ):
                supported.append([m[2] for m in parsed])
        markers = [str(i + 1) for i in range(len(rows))]
        if len(supported) >= 2 and all(marks == markers for marks in supported):
            a.evidence["byline_numbers"] = dict(
                a.location(rows),
                rule="pt_confirmed_numbered_column",
                quote=" ".join(r.text for r in rows),
                markers=markers,
                source="pdf+ocr",
            )
            return [(row, m[1], [number]) for row, m, number in zip(rows, readings, markers)]


def _ocr_byline(a, p, title, candidates):
    """Use compact OCR blocks where scans or raised type broke the PDF byline."""
    if len(candidates) > 2 and all(v[2] for v in candidates):
        return _starred_continuation(a, p, candidates) or _numbered_column(a, p, candidates) or candidates
    if not title:
        return candidates
    for l in a.ocr_lines(p):
        if (
            l.y < title[-1].bottom - 12
            or l.y > title[-1].bottom + 118
            or l.bottom - l.y > a.h * 0.145
            or _label(l.text)
            or len(l.text) > 365
            or _NOT_NAME.search(_fold(l.text))
        ):
            continue
        s = _signed_text(l)
        pairs = _pieces(s)
        if not pairs or len(s) > sum(len(k) for k, _ in pairs) * 1.4 + 8:
            continue
        if (
            len(pairs) == len(candidates)
            and sum(bool(c) for _, c in pairs) > sum(bool(c) for _, _, c in candidates)
            and {_key(n) for n, _ in pairs} == {_key(t) for _, t, _ in candidates}
        ):
            return [(l, n, c) for n, c in pairs]
        if (
            len(pairs) > len(candidates) >= 2
            and all(c for _, c in pairs)
            and _key("".join(n for n, _ in pairs)) == _key("".join(n for _, n, _ in candidates))
        ):
            # The words agree exactly. Raised type visible only to OCR
            # disambiguates where one printed name ends and the next begins.
            return [(l, n, c) for n, c in pairs]
        if len(pairs) <= len(candidates) or (not any(c for _, c in pairs) and p == 1):
            continue
        printed = [r for r in a.lines(p) if l.y - 10 <= r.y < l.bottom + 2]
        if printed and _close(_key(_word_wrap(printed)), _key(s)) < 0.75:
            continue
        if candidates and not all(
            any(_close(_key(v[1]), _key(n)) >= 0.8 for n, _ in pairs) for v in candidates
        ):
            continue
        return [(l, n, c) for n, c in pairs]
    return candidates


def _cover(a, p):
    return p == 3 and "ufrgs" in _key(_word_wrap(a.first[:5]))


def _name_from_scan(row, ocr):
    """Restore word gaps in tracked capitals using the OCR of the same line."""
    s = _signed_text(row).replace('"*', "*").rstrip(" '\"»”‘’").replace("!", "I")
    key = _key(s)
    if len(key) < 6:
        return None
    if len(s.split()) > 6 or s.count(" ") > len(key) * 0.38:
        for h in ocr:
            if row.bottom < h.y - 6 or row.y > h.bottom + 6:
                continue
            normalized = ""
            pos = []
            text = _text(h.text)
            for j, c in enumerate(text[:400]):
                if z := _key(c):
                    normalized += z
                    pos.extend([j] * len(z))
            start = normalized.find(key)
            if start >= 0:
                corrected = text[pos[start] : pos[start + len(key) - 1] + 1]
                if _is_name(corrected):
                    return row, corrected, _normal_marks(re.sub(r"[^*†‡0-9]", "", s))
    for h in ocr:
        if row.bottom < h.y - 6 or row.y > h.bottom + 6:
            continue
        alt = _signed_text(h).strip(" *†‡")
        if _is_name(alt) and _close(_key(alt), key) > 0.89:
            return row, alt, _normal_marks(re.sub(r"[^*†‡0-9]", "", s))
    pairs = _pieces(s.strip(" \"'"))
    if len(pairs) == 1:
        return row, *pairs[0]


def _cover_front(a, p, text, rows):
    if not _cover(a, p):
        return text, rows, []
    front = a.lines(p)[:10]
    visible = a.ocr_lines(p)
    if any(
        _key(l.text) in ("resenha", "resenhas") or re.match(r"^\d+\s*[–-]\s+\w+", l.text) for l in front[:2]
    ):
        result = []
        for l in a.lines(a.count)[-7:]:
            if not _is_name(l.text) or len(l.text.split()) < 3:
                continue
            result = [(l, l.text, [])]
            break
        lead = next(
            (n for n, l in enumerate(front) if re.match(r"^\d+\s*[–-]\s+\w+", l.text)),
            None,
        )
        if lead is not None:
            rows = front[lead : lead + 1]
            if lead + 1 < len(front) and re.fullmatch(r"\d{4}\s*[-–]\s*\d{4}", front[lead + 1].text):
                rows.append(front[lead + 1])
            text = re.sub(r"^\d+\s*[-–]\s*", "", _word_wrap(rows))
        elif _key(front[0].text) == "resenha":
            for l in visible:
                if m := re.match(r"([A-ZÀ-Þ]{5,}: [^.]{12,150})\.\s", l.text):
                    text, rows = m[1], [l]
                    break
        return text, rows, result
    candidates = []
    for l in front:
        if l.y > a.h * 0.38 or l.size > 12.3 or l.y < front[0].y + 16:
            continue
        if re.match(r"^(?:[0-9]|[a-z])", l.text) or _key(l.text) == "introducao":
            break
        if name := _name_from_scan(l, visible):
            candidates.append(name)
    if candidates and rows and candidates[0][0].y < rows[-1].bottom + 2:
        original = [l for l in front if l.y < candidates[0][0].y - 4]
        if original and _key(_word_wrap(original)) in _key(text):
            text, rows = _title_text(original), original
    return text, rows, candidates


def _display_groups(a, p):
    """Return coherent rows in each column, including the two title languages."""
    front = [
        l
        for l in a.lines(p)[:23]
        if l.y < a.h * 0.43
        and l.size >= 7
        and l.bottom - l.y <= l.size * 2.5
        and len(_key(l.text)) > 2
        and l.end - l.x > 28
    ]
    bands = []
    for l in front:
        for group in reversed(bands):
            prev = group[-1]
            if (
                abs(l.size - prev.size) <= 0.75
                and l.bold == prev.bold
                and (l.italic == prev.italic or l.bold)
                and l.x <= prev.end
                and prev.x <= l.end
                and 0.47 * l.size < l.y - prev.y < 1.9 * l.size
                and not _label(l.text)
                and not _UNWANTED.search(l.text)
                or l.block == prev.block
                and abs(l.size - prev.size) <= 0.3
                and l.bold
                and prev.bold
                and 0.47 * l.size < l.y - prev.y < 1.86 * l.size
                and len(group) < 5
            ):
                group.append(l)
                break
        else:
            bands.append([l])
    return bands


def _bilingual_front(a, p, text, rows):
    """Constrain a bilingual title to a single language family and printed band."""
    if not rows or p != 1:
        return text, rows
    initial = _key(text)
    if not initial or rows[0].size >= 32:
        return text, rows
    groups = _display_groups(a, p)
    for choice in groups:
        lead = choice[0]
        proposed = _title_text(choice)
        key = _key(proposed)
        if (
            len(key) < 12
            or len(key) > 330
            or not _candidate(proposed)
            or _label(proposed)
            or re.match(r"(?i)^objetivos?[:.]", proposed)
        ):
            continue
        related = key in initial or initial in key
        if related and len(key) > len(initial) and len(choice) > 1 and initial in key:
            if (
                key.startswith(initial)
                and not _pieces(_signed_text(choice[-1]))
                and (
                    _english(_title_text(choice[1:])) < 2
                    and not _NOT_NAME.search(_fold(choice[-1].text))
                    or lead.bold
                    and (choice[-1].block == lead.block or lead.text.endswith(":"))
                )
            ):
                return proposed, choice
            if (
                key.endswith(initial)
                and key.startswith(_key(lead.text))
                and len(choice) <= 4
                and lead.y > 35
                and _portuguese(proposed) > 0
            ):
                return proposed, choice
        for other in groups:
            if choice is other or other[0].size < 8:
                continue
            alt = _title_text(other)
            altkey = _key(alt)
            if len(altkey) < 12 or len(altkey) > 360 or not _candidate(alt):
                continue
            stacked = (
                -3 <= other[0].y - choice[-1].bottom <= 3 * lead.size
                and other[0].x <= lead.end
                and other[0].end >= lead.x
            )
            facing = abs(lead.y - other[0].y) < 4 and lead.end < other[0].x + 6
            if not stacked and not facing:
                continue
            if (
                not (0.55 < len(key) / len(altkey) < 1.8)
                or _pieces(_signed_text(other[0]))
                and len(other) == 1
            ):
                continue
            if _label(other[0].text) or _label(lead.text) or re.match(r"(?i)^objetivos?:|resenh", alt):
                continue
            if other[0].size < 0.61 * lead.size or len(other) > 6 or len(choice) > 6:
                continue
            if _key(alt).startswith("em" + key[:8]):
                continue
            if (_portuguese(proposed) > 0 and _english(proposed) <= 1 and _english(alt) >= 2) and (
                related
                or altkey in initial
                or initial in altkey
                or ("diretriz" in _key(_word_wrap(a.first[:6])) and _key(alt).endswith("treatment"))
            ):
                return proposed, choice
            if (
                _english(proposed) >= 2
                and _portuguese(proposed) == 0
                and _portuguese(alt) >= 2
                and (related or altkey in initial or _key(_word_wrap(a.first[4:5])) == "diretriz")
            ):
                return alt, other
    return text, rows


def _printed_band(a, p, text, rows):
    """Recover display boundaries lost to column merging and shifts in type size."""
    if p != 1 or not rows or not text:
        return text, rows
    initial = _key(text)
    top = sorted(
        (l for l in a.rows(p) if l.y < a.h * 0.48 and l.size >= 8.5),
        key=lambda l: (l.y, l.x),
    )
    first = rows[0]
    # The masthead may precede a whole title in one OCR block, separated
    # by a heading marker. Require the rest of the heading verbatim in print.
    for l in a.ocr_lines(p)[:2]:
        if re.match(r"(?i)^relato de pesquisa\s*#+", l.text):
            tail = l.text.rsplit("#", 1)[-1].strip()
            if (
                len(_key(tail)) > 40
                and _key(tail)[:40] in initial
                and _key(tail)[-12:] in _key(_word_wrap(a.first))
            ):
                return tail, [l]
        if "#" in l.text and re.match(r"(?i)^em pauta\b", l.text):
            tail = l.text.rsplit("#", 1)[-1].strip()
            if 25 < len(initial) < len(_key(tail)) < 220 and _key(tail).endswith(initial):
                return tail, [l]
    if first.size >= 16 and _english(text) >= 2 and _portuguese(text) == 0:
        # Some covers place a second large title at the foot of the page.
        bottom = sorted(
            (l for l in a.rows(p) if l.y > a.h * 0.55 and abs(l.size - first.size) < 0.6),
            key=lambda l: l.y,
        )
        if bottom and len({l.block for l in bottom}) == 1:
            alt = _title_text(bottom)
            if _portuguese(alt) >= 2 and _english(alt) == 0 and 0.6 < len(_key(alt)) / len(initial) < 1.6:
                return alt, bottom
    for ix, l in enumerate(top):
        segment = _key(_title_text([l]))
        if l.size < 10 or len(segment) < 10:
            continue
        if initial == segment * 2:
            return _title_text([l]), [l]
        if not initial.startswith(segment):
            continue
        if l.x > a.w * 0.5 and l.size >= 13:
            # Native visual lines can concatenate Portuguese and English
            # across the gutter. Recover independent PDF blocks instead.
            for left in top[: ix + 2]:
                if (
                    abs(left.y - l.y) > 3
                    or left.end > l.x
                    or left.block == l.block
                    or abs(left.size - l.size) > 0.5
                ):
                    continue
                pt_band = [
                    r for r in top if r.block == left.block and r.end <= l.x and abs(r.size - l.size) < 0.5
                ]
                en_band = [
                    r for r in top if r.block == l.block and r.x >= left.end and abs(r.size - l.size) < 0.5
                ]
                if (
                    pt_band
                    and en_band
                    and _key(_title_text(en_band)) == initial
                    and _english(text) >= 1
                    and _portuguese(_title_text(pt_band)) >= 2
                ):
                    return _title_text(pt_band), pt_band
        if not (next_rows := top[ix + 1 : ix + 3]):
            continue
        below = next_rows[0]
        if (
            l.bold
            and not below.bold
            and abs(below.size - l.size) < 0.5
            and len(next_rows) == 2
            and initial.startswith(_key(_title_text([l, below])))
            and _key(next_rows[1].text)[:12] in initial
            and _portuguese(l.text) > 0
            and _english(_word_wrap(next_rows)) > 0
            and _english(l.text) == 0
        ):
            # Two translations, or a translation and the byline, have
            # been merged with the bold lead into a single OCR heading.
            return _title_text([l]), [l]
        if (
            below.y - l.y > 1.9 * l.size
            and abs(l.size - below.size) < 0.5
            and l.size >= 15
            and _key(_title_text([l, below])) == initial
            and _portuguese(l.text) >= 2
            and _english(l.text) == 0
            and _english(below.text) > 0
        ):
            return _title_text([l]), [l]
    # A tracked subtitle may be split into individual glyphs in both
    # layers. Keep the native word boxes and use body words to resolve
    # a short preposition or conjunction joined to a long noun.
    if (
        len(a.first) > 4
        and _key(_word_wrap(a.first[:2])) == initial
        and a.first[2].text.startswith("E S T U D O ")
    ):
        band = [r for r in a.rows(p) if a.first[1].bottom < r.y < a.first[4].y]
        if band and all(re.fullmatch(r"(?:[A-ZÀ-Þ,] ){2,}[A-ZÀ-Þ,]", r.text) for r in band):
            words = set(re.findall(r"[^\W_]+", _word_wrap(a.first[5:]).upper()))
            parts = []
            for r in sorted(band, key=lambda r: (round(r.y / 4), r.x)):
                word = r.text.replace(" ", "")
                term = word.rstrip(",")
                if len(term) > 7 and term not in words:
                    if word.startswith("COM") and term[3:] in words:
                        word = "COM " + word[3:]
                    elif word.endswith("E") and term[:-1] in words:
                        word = word[:-1] + " E"
                parts.append(word)
            return _title_text(a.first[:2]) + ": " + " ".join(parts), a.first[:4]
    if first.block < 0 or first.size < 8.5:
        return text, rows
    last = rows[-1]
    before = [l for l in top if l.y < first.y and l.x <= first.end and l.end >= first.x]
    after = [l for l in top if l.y > last.y and l.x <= last.end and l.end >= last.x]
    if before:
        lead = before[-1]
        if (
            lead.block == first.block
            and lead.size > first.size
            and lead.text.endswith(":")
            and first.text[:1].islower()
            and first.y - lead.y < 2 * lead.size
        ):
            full = [lead, *rows]
            return _title_text(full), full
    if after:
        tail = after[0]
        if (
            tail.block == last.block
            and tail.y - last.y < 1.8 * last.size
            and tail.size >= 0.77 * last.size
            and (
                re.search(r"(?i)\b(?:na|no|da|do|de|em|e)$", text)
                or tail.text.startswith("(")
                and tail.text.endswith(")")
                and len(tail.text) > 20
            )
        ):
            full = [*rows, tail]
            return _title_text(full), full
        if (
            tail.text[:1].islower()
            and tail.bold
            and first.bold
            and tail.y - last.y < 2 * last.size
            and any(_key(_title_text([*rows, tail])) in _key(r.text) for r in a.first[:4] if r.size < 10)
        ):
            return text.rstrip(":") + ": " + _title_text([tail]), [*rows, tail]
        if (
            any(_key(r.text).startswith("novosestudos") for r in a.first[-5:])
            and text.isupper()
            and 13 <= first.size <= 15
            and 11.5 <= tail.size <= 12.5
            and tail.x < first.x - 20
            and tail.y - last.bottom < 34
            and not tail.text.isupper()
            and len(after) >= 2
            and _is_name(_signed_text(after[1]))
        ):
            return text + (" " if text.endswith(("?", ":", "!")) else ": ") + _title_text([tail]), [
                *rows,
                tail,
            ]
    if len(top) >= 2 and first in top[:2]:
        head, sub = top[:2]
        if (
            head.text.isupper()
            and head.bold
            and head.size > sub.size
            and 12 < sub.y - head.bottom < 26
            and abs((head.x + head.end) - (sub.x + sub.end)) < 8
            and re.fullmatch(r"(?:RELATO DE CASO|ESTUDO D ?E [A-ZÀ-Þ ]+ CASO ?S)", sub.text)
        ):
            subtitle = re.sub(r"\bD E\b", "DE", sub.text).replace("CASO S", "CASOS")
            return head.text + ": " + subtitle, [head, sub]
    return text, rows


def _specific_front(a, p, text, rows):
    """Distinguish reviews and editorials from standard research articles."""
    if _cover(a, p):
        return _cover_front(a, p, text, rows)
    front = a.lines(p)
    ocr = a.ocr_lines(p)
    keys = [_key(l.text) for l in front[:7] + ocr[:6]]
    text, rows = _bilingual_front(a, p, text, rows)
    text, rows = _printed_band(a, p, text, rows)
    if "homenagem" in keys and rows:
        # The tribute may start in the left column, with prose already flowing
        # down the right. Keep each signature with its own small-print contact.
        left = sorted(
            (l for l in a.rows(p) if l.end <= a.w * 0.52),
            key=lambda l: (l.y, l.x),
        )
        block = [l for l in left if l.block == rows[0].block and l.size >= 12]
        if block and _key(text) in _key(_word_wrap(block)):
            people = [
                (l, l.text, [])
                for l in left
                if l.y > block[-1].bottom
                and l.size >= 9
                and _is_name(l.text)
                and any(
                    0 < s.y - l.y < 70 and s.size < l.size and "@" in s.text and abs(s.end - l.end) < 12
                    for s in left
                )
            ]
            if people:
                return _title_text(block), block, people
    for l in ocr[:12]:
        if l.text.startswith("RELATO DE CASO ") and l.text.count("*") >= 3:
            pairs = _pieces(_signed_text(l).removeprefix("RELATO DE CASO "))
            direct = {
                _key(n): c for line in front if abs(l.y - line.y) < 60 for n, c in _pieces(_signed_text(line))
            }
            if len(pairs) > 2 and sum(_key(n) in direct for n, c in pairs) >= 2:
                return (
                    text,
                    [*rows],
                    [(l, n, direct.get(_key(n)) or c) for n, c in pairs],
                )
        if l.text.lower().count("engenheiro") >= 3 and "agrônomo" in l.text:
            signatures = []
            for span in re.split(r",\s+(?:e\s+)?", l.text):
                if span.isupper() and _is_name(span):
                    signatures.append((l, span, []))
            if len(signatures) >= 3:
                return text, rows, signatures
    if (
        rows
        and len(
            [l for l in front if l.x < a.w * 0.25 and l.bold and l.y > rows[-1].bottom and _is_name(l.text)]
        )
        >= 4
    ):
        # A narrow column of biography boxes can continue below the abstract.
        signed = [
            l for l in front if l.x < a.w * 0.25 and l.bold and l.y > rows[-1].bottom and _is_name(l.text)
        ]
        if len([l for l in front if l.x < a.w * 0.25 and "@" in l.text]) >= 3:
            groups = {}
            for r in signed:
                groups.setdefault(r.block, []).append(r)
            names = [(grp[0], _word_wrap(grp), []) for grp in groups.values() if _is_name(_word_wrap(grp))]
            if len(names) >= 4:
                return text, rows, names
    if "melhorescomunicacoeslivres" in keys and rows:
        people = [r for r in front if abs(r.x - rows[-1].x) < 8 and 0 <= r.y - rows[-1].bottom < 28]
        if people:
            group = [r for r in people if r.block == people[0].block]
            parsed = _pieces(_word_wrap(group))
            if len(parsed) >= 2:
                return (
                    text,
                    rows,
                    [
                        (
                            next(
                                (r for r in group if name.split()[0] in r.text),
                                group[0],
                            ),
                            name,
                            codes,
                        )
                        for name, codes in parsed
                    ],
                )
    if "panoramainternacional" in keys and a.count == p + 1:
        # A column crossing the page boundary ends with a right-justified
        # signature immediately above its own reference list on page two.
        for r in ocr:
            if r.x < a.w * 0.6 or not (
                m := re.search(r"\b[A-ZÀ-Þ][A-ZÀ-Þ ]{17,}[A-ZÀ-Þ]{2}(?=\s+\w)", r.text[:130])
            ):
                continue
            left = [l for l in a.lines(p + 1) if l.x < a.w * 0.34]
            ref = next((l for l in left if _key(l.text) == "referencias"), None)
            if ref:
                group = [
                    l
                    for l in left
                    if 0 < ref.y - l.y < 36 and l.bold and l.text.isupper() and _is_name(l.text)
                ]
                if group and all(abs(l.end - group[0].end) < 4 for l in group):
                    return m[0], [r], [(l, l.text, []) for l in group]
    if a.count > p and any(r.size > 40 for r in front[:8]):
        # Display covers repeat a running signature next to the résumé. Do
        # not include a translator appearing only in the separate credits.
        running = {_key(r.text) for r in front if r.size < 13}
        for l in a.lines(p + 1)[:16]:
            pieces = _pieces(_signed_text(l))
            if len(pieces) == 1 and _key(pieces[0][0]) in running:
                return text, rows, [(l, *pieces[0])]
    if "editorial" in keys:
        for r in a.ocr_lines(a.count):
            if (m := re.match(r"^(.{7,58}?)\s+Editor(?:a| Responsável)$", r.text)) and _is_name(m[1]):
                return text, rows, [(r, m[1], [])]
    if a.count > p and any(k.startswith("editoriais") for k in keys):
        for r in a.lines(p + 1)[:3]:
            m = re.match(r"^Editorial\.\s+([^.]{15,100})\.\s+([^.]{7,55})\.", r.text)
            if m and _is_name(m[2]) and any(_key(l.text) == _key(m[1]) for l in ocr):
                return m[1], [r], [(r, m[2], [])]
    if any(len(re.findall(r"[\u0100-\u017f]", l.text)) >= 5 for l in front[:15]):
        # Broken font maps can produce Latin Extended-A gibberish. Require
        # two independent, mutually consistent OCR renderings of the names.
        for r in ocr[:10]:
            pieces = _pieces(_signed_text(r))
            if len(pieces) > 1 and any(_key(r.text) in _key(l.text) for l in ocr[:10] if l != r):
                return text, rows, [(r, *entry) for entry in pieces]
    if "resenhas" in keys:
        for r in ocr:
            if (
                (m := re.match(r"^(.{7,53}?) é (?:pós-|doutor|professor|mestre)", r.text))
                and _is_name(m[1])
                and any(_key(l.text) == _key(m[1]) for l in front)
            ):
                return text, rows, [(r, m[1], [])]
    if any(
        k.startswith(("revadmemp", "revistadeadministracaodeempresas"))
        for k in [_key(l.text) for l in ocr[-6:] + a.ocr_lines(a.count)[-5:]]
    ):
        for r in ocr[:8]:
            if r.y > 40 or not 12 < len(r.text) < 65 or r.text[-1] in ".," or not _candidate(r.text):
                continue
            for u in a.lines(a.count):
                if _is_name(u.text):
                    match = next(
                        (
                            l
                            for l in a.ocr_lines(a.count)
                            if abs(l.y - u.y) < 5
                            and _is_name(l.text)
                            and _close(_key(l.text), _key(u.text)) > 0.90
                        ),
                        None,
                    )
                    if match:
                        return r.text, [r], [(match, match.text, [])]
                    if any(l.text.endswith(u.text) for l in a.ocr_lines(a.count)):
                        return r.text, [r], [(u, u.text, [])]
    if any(k.startswith("radmemp") for k in keys + [_key(l.text) for l in ocr[-6:]]):
        for l in ocr[:10]:
            m = re.search(r"#\s+([A-ZÀ-Þ][A-ZÀ-Þ: -]{26,})", l.text)
            if not m and (l.y > a.h * 0.13 or l.bottom - l.y < a.h * 0.23 or not l.text.isupper()):
                continue
            head = m[1].strip() if m else l.text
            if len(head) > 18 and len(head) < 240:
                auth = [
                    (u, _signed_text(u).strip(" *"), ["*"] if "*" in u.text else [])
                    for u in ocr
                    if 0.2 * a.h < u.y < 0.42 * a.h and _is_name(_signed_text(u).strip(" *"))
                ]
                return head, [l], auth
    if any(k.startswith("resenhasreviews") for k in keys) and front:
        raw = [l for l in a.rows(p) if l.y > a.h * 0.07 and l.x < a.w * 0.5]
        if len(raw) > 2 and raw[0].size >= 8 and raw[0].text.endswith("-"):
            review = raw[0].text[:-1] + raw[1].text
            title = re.split(r"\.\s*(?=[A-Z])", review)[0]
            for l in ocr[:8]:
                if (m := re.match(r"^\*([^*]+)\*", l.text)) and _key(m[1]) == _key(title):
                    return m[1].strip().rstrip("."), raw[:2], []
            return title, raw[:2], []
    if len(front) >= 5 and any("cientifica" in k and "communication" in k for k in keys):
        lead = [l for l in front[:10] if 13 < l.size < 19 and l.y > 0.1 * a.h]
        if lead:
            return _title_text(lead), lead, []
    if (
        len(front) > 2
        and _key(front[0].text).startswith("correlacaoclinico")
        and front[1].text.startswith("Caso ")
    ):
        return _title_text(front[1:3]), front[1:3], []
    if len(front) > 4 and _key(front[0].text).startswith("sexualidadsaludysociedad") and "issn" in keys[2]:
        return _title_text(front[3:4]), front[3:4], []
    if rows and rows[0].block >= 0 and rows[0].bold:
        lead = rows[0]
        siblings = [
            l
            for l in front
            if l.block == lead.block
            and l.bold
            and abs(l.size - lead.size) < 0.75
            and abs(l.y - lead.y) <= 3 * l.size
        ]
        if (
            len(siblings) > len(rows)
            and _key(text) in _key(_word_wrap(siblings))
            and _word_wrap(siblings).lower().startswith("descritores ")
        ):
            return _title_text(siblings), siblings, []
    if rows and front and _key(front[0].text).startswith("quimnova"):
        first = [l for l in front[:7] if l.bold and l.size < 11 and l.y > a.h * 0.06 and l.y < 0.15 * a.h]
        if first:
            head = [l for l in first if l.y - first[0].y < l.size * 1.6]
            if _key(_title_text(head)) in _key(text):
                return _title_text(head), head, []
    if (
        front
        and _key(front[0].text).startswith("entrevistacom")
        and len(front) > 1
        and _pieces(_signed_text(front[1]))
    ):
        return _title_text(front[:1]), front[:1], []
    if any(k.startswith("empautav") for k in keys):
        people = []
        for l in front:
            if not (12.8 <= l.size <= 16.5 and a.h * 0.23 < l.y < a.h * 0.76):
                continue
            s = _text(l.text)
            if _is_name(s) or re.fullmatch(r"[\wÀ-ÿ ]+ \([\wÀ-ÿ ]+\)", s):
                people.append((l, s, []))
            elif s.endswith(("*", "∗")) and _is_name(s.rstrip("*∗ ")):
                name = s.rstrip("*∗ ")
                people.append((l, name, _normal_marks(s[len(name) :])))
        if "resenha" in keys and people:
            for l in ocr:
                if (
                    l.y < people[0][0].y
                    and 12 < len(l.text) < 245
                    and re.search(r"\b(?:19|20)\d\d\b", l.text)
                    and "em pauta" not in l.text.lower()
                ):
                    return l.text.split(people[0][1])[0].strip(), [l], people
        if people:
            return text, rows, people
    if any(k.startswith("cnpj") for k in keys):
        head = [
            l
            for l in front
            if l.text.isupper() and re.match(r"^(?:DA DIRETORIA|À COMISSÃO|MEDIEVAIS DO)", l.text)
        ]
        signs = [
            (l, l.text.split("/", 1)[1].strip(), []) for l in a.lines(a.count) if l.text.startswith("As./")
        ]
        if head and signs:
            return _word_wrap(head), head, signs
    if not front and a.count > 1:
        second = a.lines(p + 1)
        if (
            len(second) > 3
            and _is_name(second[0].text)
            and abs(second[1].y - second[0].y) < 4
            and second[1].x > second[0].end
        ):
            return (
                _title_text(second[1:3]),
                second[1:3],
                [(second[0], second[0].text, [])],
            )
    if "mensagemaosleitores" in keys and front:
        return front[0].text, front[:1], []
    if (
        len(front) >= 2
        and front[0].size >= 10
        and front[0].text.isupper()
        and _is_name(text.rstrip("0123456789*"))
    ):
        toptext = re.sub(r"\s+ARTIGO$", "", _word_wrap(front[:2]))
        if (
            front[1].text.endswith("ARTIGO")
            and _key(toptext) in _key(_word_wrap(ocr[:4]))
            and len(toptext) > 34
        ):
            return toptext, front[:2], []
    if front and front[0].text.startswith(("RÉPLICA:", "Réplica:")):
        return _title_text(front[:2]), front[:2], []
    if (front and re.search(r"(?i)orcid|https?://", front[0].text or "") is None and len(front) > 4) and (
        _pieces(_signed_text(front[0]))
        and front[2].size >= front[0].size * 1.45
        and front[2].text.endswith(":")
    ):
        return _title_text(front[2:4]), front[2:4], []
    if "resenhas" in keys:
        for l in ocr:
            if m := re.search(
                r"(\b(?:(?!RESENHAS?\b)[A-ZÀ-Þ]{2,} ){0,2}[A-ZÀ-Þ]{4,},\s+[A-ZÀ-Þ][a-zà-ÿ][^#]{15,212}?(?:\d{2,4}\s*(?:pp?|págs?)\.|\b(?:19|20)\d\d\.\s*ISBN[^ ]*\s*[\d\-]+))",
                l.text,
            ):
                caption = re.sub(
                    r"\b(\w+)-\s+([a-zà-ÿ]+)\b",
                    lambda word: (
                        word[1] + word[2] if (word[1] + word[2]).casefold() in a.word_forms else word[0]
                    ),
                    m[1].strip(),
                )
                return caption, [l], []
    if front and len(front) > 15 and a.count > 1 and rows and 0 < rows[0].size < 12:
        for l in front:
            if (
                l.size >= 12
                and l.y > a.h * 0.51
                and 14 < len(l.text) < 100
                and not _label(l.text)
                and not _pieces(_signed_text(l))
            ) and any(_key(l.text) in _key(r.text) for r in (a.lines(2)[:3] if a.count > 1 else [])):
                signature = []
                for r in front:
                    if (
                        l.bottom <= r.y < l.bottom + 62
                        and _is_name(_signed_text(r).strip("*"))
                        and r.text.endswith("*")
                    ):
                        signature.append((r, _signed_text(r).strip("*"), ["*"]))
                return _title_text([l]), [l], signature
    if (
        (
            ocr
            and len(ocr[0].text) >= 12
            and _close(_key(ocr[0].text), _key(front[0].text if front else "")) > 0.65
            and ocr[0].y < 40
        )
        and (
            rows
            and rows[0].y > ocr[0].y + 22
            and rows[0].size < 12
            and not _label(ocr[0].text)
            and not _UNWANTED.search(ocr[0].text)
            and _candidate(ocr[0].text)
            and rows[0].x > a.w * 0.22
        )
        and (not _YEAR.search(ocr[0].text) and not _PAIR.search(ocr[0].text) and len(ocr[0].text) < 65)
    ):
        return ocr[0].text, [ocr[0]], []
    return text, rows, []


def _interview(a, text, rows):
    """An interview subject alone is not a signed byline."""
    if not rows or not re.search(r"(?i)\bentrevista\b", text):
        return None
    masthead = any(
        _key(l.text) == "revistaperspectiva" for p in _edge_pages(a, rows[0].page) for l in a.lines(p)[:2]
    )
    if not masthead:
        return None
    proof = re.split(r"(?i)\bentrevista\b.*?\bcom\b\s+", text, maxsplit=1)
    if len(proof) != 2:
        return None
    s = re.sub(
        r"(?i)^(?:o Major do Ex[eé]rcito Brasileiro|a Mestra em Relações Internacionais|a Professora Doutora)\s+",
        "",
        proof[1],
    )
    who = re.split(r",|\d|\s+(?:s=)?[Ss]obre\b", s)[0].strip(" *")
    if not _is_name(who):
        return None
    return who


def _participant_credit(a, meta, p):
    """A guideline's collective authorship and individual participants are distinct."""
    labels = {_key(l.text) for l in a.lines(p)[:34]}
    if not {"autoria", "participantes"}.issubset(labels):
        return []
    rows = sorted(a.rows(p), key=lambda l: (l.y, l.x))
    lead = next((r for r in rows if _key(r.text) == "autoria"), None)
    if not lead:
        return []
    column = [r for r in rows if r.y > lead.y and abs(r.x - lead.x) < 12]
    split = next((j for j, r in enumerate(column) if _key(r.text) == "participantes"), None)
    if not split or split >= len(column) - 1:
        return []
    bodies = column[:split]
    groups = []
    for r in bodies:
        if groups and groups[-1].endswith("-") and r.text[:1].islower():
            groups[-1] = groups[-1][:-1] + r.text
        elif re.match(r"^(?:Sociedade|Associa[çc][ãa]o|Academia|Federa[çc][ãa]o)\s+", r.text):
            groups.append(r.text)
        else:
            return []
    people = []
    for r in column[split + 1 :]:
        if people and r.block != people[-1].block:
            break
        people.append(r)
    names = [n.strip() for n in _word_wrap(people).split(",")]
    if len(names) < 2 or not all(re.fullmatch(r"(?:[A-ZÀ-Þ][\wÀ-ÿ'-]+\s+){1,4}[A-Z]{1,5}", n) for n in names):
        return []
    a.set(meta, "corporate_authors", groups, bodies, "pt_collective_authorship")
    return [(next((r for r in people if n.split()[0] in r.text), people[0]), n, []) for n in names]


def _authorship_note(a):
    """Recover a signed end credit even when the next column is running prose."""
    page = a.count
    rows = sorted(a.rows(page), key=lambda r: (r.y, r.x))
    starts = [l for l in rows if re.match(r"(?i)^texto escrito por\s+", l.text)]
    candidates = []
    for lead in starts:
        block = [lead]
        for line in rows:
            if line.y <= lead.y or line.x >= lead.end or line.end <= lead.x:
                continue
            if (
                line.y - block[-1].bottom > 6
                or abs(line.size - lead.size) > 1
                or block[-1].text.endswith(".")
                or len(block) >= 6
            ):
                break
            block.append(line)
        candidates.append((_word_wrap(block), lead))
    candidates.extend(
        (r.text, r) for r in a.ocr_lines(page) if re.match(r"(?i)^texto escrito por\s+", r.text)
    )
    for raw, r in candidates:
        if r.y < a.pages[page - 1]["h"] * 0.42:
            continue
        names = re.split(
            r"\s+[-–—]\s+(?=(?:Professor|Docente|Pesquisador|M[eé]dico))",
            raw,
            maxsplit=1,
        )[0]
        names = re.sub(r"(?i)^texto escrito por\s+", "", names).rstrip(".")
        parts = re.split(r"(?:,\s*|\s+e\s+)", names)
        if parts and all(_is_name(n) for n in parts):
            # Prefer a complete OCR text block when it contains the entire credit.
            anchor = next(
                (q for q in a.ocr_lines(page) if _key(q.text).startswith("textoescritopor" + _key(names))),
                r,
            )
            return [(anchor, n, []) for n in parts]
    return []


def _signed_elsewhere(a, p, title):
    """Small editorials and correspondence are commonly signed at the end."""
    if not title:
        return []
    if credit := _authorship_note(a):
        return credit
    front = a.lines(p)
    for ix, l in enumerate(front):
        if re.match(r"(?i)^autor:\s+", l.text):
            pairs = _pieces(_signed_text(l))
            if pairs:
                return [(l, n, c) for n, c in pairs]
        if m := re.match(r"(?i)^relatores conselheiros:\s+(.+)", l.text):
            s = m[1]
            if s.endswith(" e") and ix + 1 < len(front):
                s += " " + front[ix + 1].text
            return [(l, n, c) for n, c in _pieces(s)]
    for l in a.ocr_lines(p):
        s = _signed_text(l).replace("\\", "")
        if (
            not front
            and l.y < a.h * 0.22
            and (m := re.match(r"(.{7,65}?)\* (?=[A-ZÀ-Þ])", s))
            and _is_name(m[1])
        ):
            return [(l, m[1], ["*"])]
        m = re.match(
            r"(.{6,81}?)\s+(?:Funda[cç][aã]o|Col[eé]gio|Universidade|University|Professor[ae]?\b|\*\s+[A-Z][a-z]+\s+[a-z])",
            s,
        )
        if m and _is_name(m[1].strip(" *")) and l.y < title[-1].bottom + 135:
            return [(l, m[1].strip(" *"), _normal_marks(re.sub("[^*]", "", m[1])))]
        if (m := re.match(r"(?i)^(.+?),\s*pesquisador(?:a)?\b", s)) and _is_name(m[1]):
            return [(l, m[1], [])]
        s = re.split(r"(?i)\s*(?:\* )?(?:autor correspondente|orcid|endere[cç]o para)\b", s)[0]
        if l.y >= title[-1].bottom - 12 and l.y < title[-1].bottom + 148 and len(s) < 192:
            pairs = _pieces(s)
            if pairs and all(m for _, m in pairs) and len(s) < sum(len(v[0]) for v in pairs) * 1.45 + 8:
                return [(l, n, c) for n, c in pairs]
    if a.count > 1:
        second = a.lines(2)[:6]
        running = []
        for l in second:
            if l.y > a.h * 0.11 or not _is_name(l.text) or l.text.endswith("."):
                continue
            if (
                a.count > 2
                and any(_key(l.text) == _key(z.text) for z in a.lines(a.count)[:5])
                or _key(l.text) in _key(_word_wrap(front[:10]))
            ):
                if re.search(
                    r"(?i)\b(?:rev|bras|arq|gastroenterol|j\.|otorrinolaringol)\b",
                    l.text,
                ):
                    continue
                running.append((l, l.text, []))
        if running:
            return running
    candidates = []
    for idx in sorted({1, min(a.count, 2), a.count}):
        lines = a.lines(idx)
        for j, l in enumerate(lines):
            if l.y < a.h * 0.13 or l.y > a.h * 0.97 or l.size < 7 or l.size > 17 or len(l.text) > 78:
                continue
            if idx == p and l.y < title[-1].bottom - 5 and not (l.bold and l.y > title[0].y - 6):
                continue
            s = _signed_text(l).strip(" •")
            if s.endswith(".") or re.search(
                r"(?i)\b(?:arq|rev|abordagem|entrevista|gastroenterol|editorial|"
                r"referencias|presidente|trabalho|departamento|publicações|impress[oã]|"
                r"profissionais|linhas|internacional|manual|medicina|projeto|abstract)\b",
                s,
            ):
                continue
            pairs = _pieces(s)
            if len(pairs) != 1 or len(s) > len(pairs[0][0]) + 6:
                continue
            name, code = pairs[0]
            if len(name.split()) < 2 or any(len(t) > 16 for t in name.split()):
                continue
            context = " ".join(r.text for r in lines[j + 1 : j + 4])
            score = 2 * bool(code) + 2 * l.bold + l.italic
            if re.match(r"(?i)^(?:por/by|prof\.|dr\.)", l.text):
                score += 5
            if re.search(
                r"(?i)@|coordenador|editor|presidente|universidade|professor|institut|doutor|prof\.",
                context,
            ):
                score += 2
            if j >= len(lines) - 4:
                score += 3
            if idx == a.count:
                score += 1
            if len(name.split()) >= 3:
                score += 1
            if name.isupper() and len(name.split()) > 5:
                score -= 3
            candidates.append((score, l, name, code))
    if not candidates:
        return []
    weight, lead, _, _ = max(candidates, key=lambda z: z[0])
    if weight < 2:
        return []
    return [
        (l, n, c)
        for z, l, n, c in candidates
        if l.page == lead.page
        and abs(l.y - lead.y) < 74
        and abs(l.size - lead.size) < 0.45
        and l.flags == lead.flags
        and z >= weight - 4
    ]


def _set_people(a, meta, candidates):
    people = []
    rows = []
    seen = set()
    for row, name, codes in candidates:
        name = re.sub(r"\s+(?:USP|UF[A-Z]{2,5}|UNICAMP|PUC[-/][A-Z]{2})$", "", name)
        identity = _key(name)
        if identity in seen:
            continue
        seen.add(identity)
        rows.append(row)
        people.append(
            dict(
                a.location(row),
                name=name,
                markers=codes,
                affiliation=None,
                roman=None,
                role=None,
                confidence=0.95,
                evidence={"parser": "pt_byline", "line": row.text[:240]},
            )
        )
    if people:
        a.byline_rows = rows
        a.set(meta, "authors", people, rows, "pt_byline")
        if meta.get("abstain_reason") in (None, "no_author_evidence"):
            meta.update(abstain=False, abstain_reason=None)


def _entry(a, title, heading, names, byline):
    """Keep a pair of independent, locatable readings outside the article-level fields."""

    def evidence(rows):
        return dict(
            a.location(rows),
            source="unified" if rows[0].block < 0 else "pdf",
            quote=" ".join(r.text for r in rows)[:600],
        )

    return {
        "title": title,
        "authors": names,
        "title_evidence": evidence(heading),
        "authors_evidence": evidence(byline),
    }


def _thesis_entries(a, p):
    for page in range(p, a.count + 1):
        rows = a.lines(page)
        boundaries = [i for i, l in enumerate(rows) if _key(l.text) == "resumodetese"]
        for i, stop in zip(boundaries, [*boundaries[1:], len(rows)]):
            band = rows[i + 1 : stop]
            signers = [l for l in band if re.match(r"(?i)^autora?\s*:\s*\S", l.text)]
            if len(signers) != 1:
                continue
            signer = signers[0]
            name = signer.text.split(":", 1)[1].strip()
            # Advisors, a translated heading and the thesis submission note
            # all occupy separate, smaller lines in this layout.
            heading = [l for l in band if l.y < signer.y and l.size > 1.24 * rows[i].size]
            if (
                _is_name(name)
                and 1 <= len(heading) <= 6
                and all(abs(l.x - signer.x) < 6 and abs(l.size - heading[0].size) < 1 for l in heading)
                and _candidate(_title_text(heading))
            ):
                yield _entry(a, _title_text(heading), heading, [name], [signer])


def _column_entries(a, p, reviews):
    """Read a displayed title and the very next signature in its own column."""
    for page in range(p, a.count + 1):
        blocks = defaultdict(list)
        for l in a.rows(page):
            blocks[l.block].append(l)
        groups = sorted(blocks.values(), key=lambda g: (g[0].x + g[0].end >= a.w, g[0].y))
        for heading in groups:
            first = heading[0]
            byline = min(
                (g for g in groups if g[0].y > first.y and abs(g[0].x - first.x) < 4),
                key=lambda g: g[0].y,
                default=None,
            )
            if not byline:
                continue
            signer = byline[0]
            if (
                not 1 <= len(heading) <= 8
                or len(byline) > 4
                or not 0 <= signer.y - heading[-1].bottom <= 3.5 * first.size
                or any(abs(l.x - first.x) > 4 for l in heading + byline)
                or any(abs(l.size - first.size) > 0.8 for l in heading)
                or any(abs(l.size - signer.size) > 0.8 for l in byline)
            ):
                continue
            text = _word_wrap(heading)
            signed = _word_wrap(byline).rstrip(".")
            if reviews:
                # The inverted name and year introduce the book, whereas a
                # separate, bold personal name signs the review.
                if (
                    not all(l.bold for l in heading + byline)
                    or not re.match(r"^[A-ZÀ-Þ][A-ZÀ-Þ '-]{2,},\s+\S", text)
                    or not _YEAR.search(text)
                    or not re.search(r"\b\d+\s+pp?\.$", text)
                    or not _is_name(signed)
                ):
                    continue
                names = [signed]
                text = clean(re.sub(r"(?<=[a-zà-ÿ])-\n(?=[a-zà-ÿ])", "", "\n".join(r.text for r in heading)))
            else:
                names = re.split(r"\s*[,;]\s*", signed)
                if (
                    not first.size > 1.2 * signer.size
                    or not _candidate(text)
                    or len(names) < 2
                    or not all(_is_name(n) for n in names)
                ):
                    continue
            yield _entry(a, text, heading, names, byline)


def _commentary_entries(a, p):
    """Follow the three-column reading order through a page break to a signed reference list."""
    events = []
    for page in range(p, a.count + 1):
        rows = a.rows(page)
        for l in a.ocr_lines(page):
            # A shadowed display may repeat each word in the PDF text layer.
            # Accept an OCR heading only over large, bold capitals in print.
            match = re.search(r"\b[A-ZÀ-Þ]{2,}[A-ZÀ-Þ :\-]{15,}[A-ZÀ-Þ]{2,}\??(?=\s|$)", l.text[:180])
            if not match or not any(
                r.bold
                and r.size >= 12
                and r.text.isupper()
                and r.end > l.x
                and r.x < l.end
                and abs(r.y - l.y) < 10
                for r in rows
            ):
                continue
            events.append((page, int(l.x * 3 / a.w), l.y, "title", (match[0], l)))
        for ref in rows:
            if _key(ref.text) not in ("referencia", "referencias"):
                continue
            byline = sorted(
                (
                    r
                    for r in rows
                    if 0 < ref.y - r.y < 45
                    and r.bold
                    and r.size < ref.size
                    and ref.x - 3 <= r.x
                    and r.end < ref.x + a.w / 3
                    and r.text.isupper()
                    and _is_name(r.text)
                ),
                key=lambda r: r.y,
            )
            if byline and all(abs(r.end - byline[0].end) < 4 for r in byline):
                events.append((page, int(ref.x * 3 / a.w), ref.y, "signature", byline))
    events.sort(key=lambda e: e[:3])
    for current, following in itertools.pairwise(events):
        if current[3] == "title" and following[3] == "signature" and following[0] <= current[0] + 1:
            title, row = current[4]
            byline = following[4]
            yield _entry(a, title, [row], [r.text for r in byline], byline)


def _collection(a, p):
    """A collection can have readable individual credits without a unique target article."""
    headers = {_key(l.text) for l in a.ocr_lines(p)[:3] + a.lines(p)[:4]}
    if sum(bool(re.match(r"(?i)^autora?\s*:\s+", l.text)) for l in a.lines(p)) > 1:
        kind, label = "theses", "学位论文摘要"
        entries = list(_thesis_entries(a, p))
    elif "melhorescomunicacoeslivres" in headers:
        kind, label = "conference", "会议摘要"
        entries = list(_column_entries(a, p, reviews=False))
    elif "resenhas" in headers and a.count > 18:
        kind, label = "reviews", "书评"
        entries = list(_column_entries(a, p, reviews=True))
    elif "panoramainternacional" in headers:
        kind, label = "commentaries", "短文"
        entries = list(_commentary_entries(a, p))
    else:
        return
    note = f"原件含多篇{label}，题名和署名仅为候选，请核对目标篇目。"
    if len(entries) >= 2:
        a.evidence["collection_entries"] = {"rule": "pt_" + kind, "entries": entries}
        note += f"已另列 {len(entries)} 组分篇题名和署名证据。"
    a.flags["title"] = a.flags["authors"] = note


_YEAR = re.compile(r"(?<!\d)(?:18|19|20)\d\d(?!\d)")
_VOL = re.compile(r"(?i)\b(?:v(?:ol(?:ume)?)?|ano)\.?\s*([1-9]\d{0,2}|0\d)(?!\d)")
_ISSUE = re.compile(
    r"(?i)\bn(?:[.º°˚o]|[uú]m(?:ero)?)?[.º°o]?\s*([1-9]\d{0,2}|0\d)(?:\s*([/\-])\s*(\d{1,3})(?!\d))?(?!\d)"
)
_RANGE = re.compile(r"(?<![0-9])([1-9]\d{0,4})\s*[-–—−]\s*(\d{1,5})(?!\d)")
_PAIR = re.compile(
    r"(?i)(?<!\d)(\d{1,3})\s*\(\s*((?:\d{1,3}(?:\s*[-/]\s*\d{1,3})?(?:\s+su[p]+\w?\.?\s*\d+)?|(?:n\.\s*)?(?:spe|suppl?|supl|especial)\.?\s*\d*))\s*\)"
)
_MED = re.compile(r"(?i)(?<!\d)((?:18|19|20)\d\d)\s*([\w./,\- ]{0,21})\s*;\s*(\d{1,3})(?!\d)")
_PLACE = re.compile(
    r"(?i)(?:[,_|–— \-]+)(?:Porto Alegre|Rio de Ja\s*neiro|S[aã]o Paulo|Bras[ií]lia|"
    r"Jaboticabal|Campinas|Vi[cç]osa|Recife|Lavras|Uberl[aâ]ndia|Curitiba|Belo Horizonte|"
    r"Santa Maria|Ouro Preto|Florian[oó]polis|Salvador|Ribeir[aã]o Preto|S[aã]o Carlos|"
    r"Guarulhos|Botucatu|Fortaleza|Natal|Vit[oó]ria|Maring[aá]|Goi[aâ]nia|"
    r"Mar[ií]lia|Campo Grande|Bauru|S[aã]o Leopoldo|Rio de Janeiro/Recife/Santo Andr[eé]|"
    r"Pelotas|Manaus|Bel[eé]m|Niter[oó]i|Londrina|Piracicaba)(?:\s*[-(,]\s*(?:[A-Z]{2}|Brasil|USP)\)?)?$"
)
_TRIM = " .,•|_:/–—-"
_UNWANTED = re.compile(
    r"(?i)https?|www\.|@|©|\b(?:aceit[oa]|recebid[oa]|aprovad[oa]|submetid[oa]|accepted|"
    r"received|submitted|publicad[oa] em|universidade|faculdade|correspond[eê]ncia|"
    r"dispon[ií]vel|acesso em|et al|ISSN|ISBN|DOI|ORCID|tabela|figura|fonte)\b"
)


def _num(v):
    if isinstance(v, str) and v.isdigit():
        return int(v)
    return v


def _page_range(match):
    """Expand journal contractions like 619–22 and 533–6."""
    x, y = match[1], match[2]
    if len(y) < len(x):
        end = int(x[: -len(y)] + y)
        if end < int(x):
            end += 10 ** len(y)
    else:
        end = int(y)
    if int(x) < end < int(x) + 350:
        return f"{int(x)}-{end}"


def _journal(text):
    s = text.strip(_TRIM + ";❙*\x95")
    s = re.sub(r"\s*❙+\s*", " ", s)
    s = re.sub(r"(?i)\s*\[internet\]$", "", s).strip(_TRIM)
    s = re.sub(r"(?i)^Resumo de Tese\s+(?=Rev\.)", "", s)
    # A printed date range can precede the year. The month names and
    # the place between vertical separators belong to the imprint.
    s = re.sub(rf"(?i)[, ]+{_MONTH}\.?\s*[-–/]\s*{_MONTH}$", "", s)
    s = re.sub(r" I ([^|,]{3,32}) I$", r", \1", s)
    s = re.sub(r"(?i)\.\s*S[aã]o Paulo\.N\.S[eé]r$", "", s)
    s = re.sub(r"(?i)\s+Brazilian Journal of [A-Za-z ]+$", "", s)
    # Non-Unicode font maps may put the accents beside their letters.
    s = s.replace("´ı", "í").replace("¸c", "ç").replace("c¸", "ç")
    s = re.sub(r"\s*˜([ao])", lambda m: unicodedata.normalize("NFC", m[1] + "\u0303"), s)
    s = _PLACE.sub("", s).strip(_TRIM)
    s = re.sub(r"^\d{1,4}\s*(?=[A-ZÀ-Þ])|(?<![a-z]) \d{1,4}$", "", s).strip(_TRIM)
    s = re.sub(r"(?i)^.*(?:\. |• ®)(?=Em Pauta|CoDAS|Interface\b|Rev(?:ista)?\b)", "", s)
    s = re.sub(r"^[©®\s•\d]+", "", s).strip(_TRIM)
    s = re.sub(r"[ ·]+$", "", s)
    s = re.sub(
        r"(?i),\s*(?:Rio Claro \(SP\)|S\. Paulo|Campinas, SP|Piracicaba, SP|Bragan[cç]a Paulista)$",
        "",
        s,
    )
    s = re.sub(r"(?i),\s*(?:Campinas;\s*Sorocaba,\s*SP|Guarulhos/Porto Seguro)$", "", s)
    s = re.sub(r", (?:RJ|SP)$", "", s)
    s = re.sub(r"(?i)^(?:.+\.\s+)?(Gal[aá]xia) \(S[aã]o Paulo,\s*online\)$", r"\1", s)
    if (
        not 2 <= len(s) <= 96
        or _UNWANTED.search(s)
        or _PLACE.fullmatch(" " + s)
        or _YEAR.search(s)
        or _RANGE.search(s)
        or len(s.split()) > 13
        or re.search(
            r"(?i)^(\d+|ano|vol\.?|supl\.?|volume|n[uú]mero|n[.º°]|Alegre|Tropical|"
            r"(?:jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)[\-./][\-./a-z ]*)$|[;=]",
            s,
        )
        or len(re.findall(r"[^\W\d_]", s)) < 2
    ):
        return None
    return s


def _roman(word):
    total = prev = 0
    for c in reversed(word.upper()):
        n = {"I": 1, "V": 5, "X": 10, "L": 50}[c]
        total += n if n >= prev else -n
        prev = n
    return total


def _read_imprint(text):
    """Interpret a publication line. Never use years standing alone as dates."""
    if not 6 < len(text) < 205 or not re.search(r"\d", text):
        return None
    s = re.sub(r"(?i)\b[ep-]?issn\s*[: ]?\s*\d{4}-\d{3}[\dx][, /]*(?=[vn]\. )", "", _text(text))
    s = re.split(r"(?i)(?:\b[ep-]?issn\b|https?://|www\.|\bdoi\b)", s)[0].strip(_TRIM)
    s = re.sub(r"(?i)^.*\bet al\.?\s+(?:/\s*)?", "", s)
    s = re.sub(r"^©\s*", "", s)
    s = s.replace("[ ", "(").replace(" ]", ")")
    s = re.sub(r"(?i)\bn\s*\((\d+)\.(\d+)\)", r"v.\1 n.\2", s)
    s = re.sub(r"(?i)\bVoI\.\s*(\d+)\s*-\s*NII\s*(\d+)", r"Vol. \1 n. \2", s)
    # In a scan the raised ordinal in Nº can resemble a 9. Only interpret
    # it this way when a separate issue number precedes a dated month.
    if _VOL.search(s):
        s = re.sub(
            rf"(?i)\bN9\s+(\d{{1,3}})(?=,\s*{_MONTH}[a-zç]*,?\s+(?:19|20)\d{{2}}\b)",
            r"Nº \1",
            s,
        )
    s = re.sub(r"\bN[?\"]\s*(?=\d)", "N. ", s)
    s = re.sub(r"(?i)\b[Vv](\d+)[Nn](\d+)", r"v. \1 n. \2", s)
    # A slash before a separately printed page range can mark volume/issue.
    # Do not split a year, a DOI fragment or a bare double issue.
    s = re.sub(
        r"(?i)\bvol\.\s*(\d{1,3})\s*/\s*(\d{1,2})(?=\s*\|\s*p\.\s*\d+[-–]\d+.*\b(?:19|20)\d\d\b)",
        r"vol. \1 n. \2",
        s,
    )
    s = re.sub(r"\b[Vv](?:ol)?\.\s*([IVXL]{1,8})\b", lambda m: "vol. " + str(_roman(m[1])), s)
    s = re.sub(r"(?i)\bp\.p\.\s*(\d+),\s*(\d+)", r"p. \1-\2", s)
    s = re.sub(r"(?<!\d)(\d)\s+(\d)\s*\((?=\d+\))", r"\1\2(", s)
    s = re.sub(r"(?<=/)1\s+9(?=\d\d)", "19", s)
    s = re.sub(
        r"\b(?:[Aa]no )?([IVXL]{1,6})\s*(?=\(\d|,\s*n[º.°])",
        lambda m: "v. " + str(_roman(m[1])) + " ",
        s,
    )
    s = re.sub(
        r"(?i)(\b[a-zç]{3,10})/(\d\d)$",
        lambda m: m[1] + ("/19" if int(m[2]) >= 40 else "/20") + m[2],
        s,
    )
    if not s or _UNWANTED.search(s):
        return None
    dv = _VOL.search(s)
    di = _ISSUE.search(s)
    pair = _PAIR.search(s)
    med = _MED.search(s)
    dates = list(_YEAR.finditer(s))
    ranges = [m for m in _RANGE.finditer(s) if _page_range(m)]
    bounds = [m.start() for m in (pair, med, dv, di) if m]
    vol = dv[1] if dv else None
    issue = (di[1] + (di[2] or "") + (di[3] or "")) if di else None
    if med:
        vol = med[3]
        dbl = re.match(
            r"(?:\s*:\s*(\d{1,3})\s*:|\s*/\s*(\d{1,2})(?!\d)|\((\d+-[A-Z])\))",
            s[med.end() :],
        )
        if dbl:
            issue = dbl[1] or dbl[2] or dbl[3]
    if pair and not (dv and di):
        vol = pair[1]
        issue = pair[2].replace(" ", "")
    if not bounds:
        bare = re.search(
            r"(?<!\d)([1-9]\d{0,2})\s*(?::\s*(?=\d+\s*[-–—]|e\d+)|"
            r"(?=\((?:19|20)\d\d\)|,\s*e\d{3,}))",
            s,
        )
        if bare and (dates or re.search(r",\s*e\d{4,}", s)):
            bounds.append(bare.start())
            vol = bare[1]
        elif m := re.search(r"\b(\d{1,3})\s*[❙■]+\s*[A-ZÇÃÉ]+\s+((?:19|20)\d\d)", s):
            bounds.append(m.start())
            issue = m[1]
        elif m := re.search(r"\b(?:19|20)\d\d\s*;\s*e\d{4,}", s):
            bounds.append(m.start())
        else:
            return None
    start = min(bounds)
    if dates and dates[0].start() < start and start - dates[0].end() <= 20:
        start = dates[0].start()
    if dv and (dots := re.match(r"\.(\d\d)\s*:", s[dv.end() :])):
        issue = dots[1]
    if (
        dv
        and not issue
        and (bare_issue := re.match(r",\s*(\d{1,2}),\s*\d+\s*[-–—]\s*\d+\s*\(\d{4}\)", s[dv.end() :]))
    ):
        issue = bare_issue[1]
    if not issue:
        special = re.search(
            r"(?i)\b(?:s[úu]pp?l?\.?\s*[1-9IVX]|(?:edi[cç][aã]o|n[uú]mero) especial|n\.?\s*(?:esp(?:ecial)?|spe)\.?(?:\s*\d+)?)\b",
            s[start:],
        )
        if special:
            issue = special[0]
    prefix = s[:start]
    if med:
        # Some footers place the current folio between the journal and
        # the date. Strip it only when the same locator opens the page range.
        folio = re.search(r"\s+(\d{1,4}(?:\.e\d+)?)\s*$", prefix)
        if folio and re.search(r":\s*" + re.escape(folio[1]) + r"\s*[-–—]", s[med.end() :]):
            prefix = prefix[: folio.start()]
    journal = _journal(prefix)
    year = _num(med[1] if med else dates[-1][0] if dates else None)
    spans = [_page_range(m) for m in ranges if m.start() > start and (not di or m.start() >= di.end())]
    pages = spans[-1] if spans else None
    if not (year or pages or journal and vol and (issue or re.search(r",\s*e\d{4,}", s))):
        return None
    return {
        k: _num(v)
        for k, v in {
            "journal": journal,
            "year": year,
            "volume": vol,
            "issue": issue,
            "pages": pages,
        }.items()
        if v
    }


def _edge_pages(a, p):
    return sorted({z for z in (p, p + 1, p + 2, a.count) if 1 <= z <= a.count})


def _imprints(a, p):
    """Favour the same publication line repeated on several pages over a citation."""
    found = []
    repeats = defaultdict(set)
    for page in _edge_pages(a, p):
        h = a.pages[page - 1]["h"]
        w = a.pages[page - 1]["w"]
        for ls in (a.lines(page), a.ocr_lines(page)):
            bibliography = next(
                (
                    l.y
                    for l in ls
                    if _key(l.text)
                    in {
                        "referencias",
                        "referenciasbibliograficas",
                        "references",
                        "bibliografia",
                    }
                ),
                None,
            )
            edge = [l for l in ls if l.y < 0.16 * h or l.y > 0.78 * h]
            wide = [l for l in aligned(edge, wide=True) if l not in edge and l.y >= 0.85 * h]
            for line in ls + wide:
                y = line.y / h
                side = (line.end < w * 0.15 or line.x > w * 0.85) and line.bottom - line.y > 50
                if (0.15 < y < 0.78 and not side and not (line in ls[:3] or line in ls[-3:])) or len(
                    line.text
                ) > 220:
                    continue
                info = _read_imprint(line.text)
                if not info:
                    continue
                if (
                    bibliography is not None
                    and line.y > bibliography
                    and re.match(r"^\s*\[?\d{1,3}[.)\]]\s+", line.text)
                ):
                    continue
                key = tuple(info.get(k) for k in ("year", "volume", "issue", "pages"))
                repeats[key].add(page)
                score = len(info) * 2 + ("year" in info) + ("journal" in info)
                score += (
                    int(y <= 0.085 or y >= 0.918 or side) * 2 + int(page == p) * 1.6 + int(line.block >= 0)
                )
                if line in wide:
                    score -= 2
                if page == a.count and page != p and "pages" in info and not (y < 0.09 or y > 0.94 or side):
                    score -= 7
                if page > p and 0.085 < y < 0.915 and not side:
                    score -= 5
                if span := info.get("pages"):
                    x, y2 = map(int, span.split("-"))
                    score += 4 if abs((y2 - x) - (a.count - p)) <= 1 else -2
                if re.match(r"^(?:\d+[.)]\s|[a-z])", line.text) and not line.text.islower():
                    score -= 2
                if info.get("volume") == 0 or "volume" in info and not info["volume"]:
                    continue
                if line in ls[:2] or line in ls[-2:]:
                    score += 1
                found.append((key, score, line, info))
    ranked = [(score + 3 * min(2, len(repeats[key]) - 1), line, info) for key, score, line, info in found]
    return sorted(ranked, key=lambda z: -z[0])


def _folio(row, page, p, end):
    text = row.text.strip("| ")
    extent = end - p + 1
    m = re.fullmatch(r"(?i)(?:p(?:[áa]gina|\.)? )?(\d{1,5})(?:\s*[/|–-]\s*|\s+de\s+)(\d+)", text)
    if m and int(m[2]) == extent and int(m[1]) == page - p + 1:
        return "", int(m[1])
    m = re.fullmatch(r"e?\d{4,10}-(\d{1,3})", text)
    if m and int(m[1]) == page - p + 1:
        return "", int(m[1])
    if m := re.fullmatch(r"([Se]?)(\d{1,5})", text):
        return m[1], int(m[2])
    if re.fullmatch(r"[ivxl]{1,5}", text):
        return "roman", _roman(text)
    if re.fullmatch(r"\d(?: \d){1,3}", text):
        return "", int(text.replace(" ", ""))
    if len(text) > 145 or re.search(r"(?i)\b(?:ISSN|ISBN|DOI)\b|https?:", text):
        return None
    m = re.match(r"(\d{1,5})\s*(?:/|\s+de\s+)(\d+)\s+\D", text)
    if m and int(m[2]) == extent and int(m[1]) == page - p + 1:
        return "", int(m[1])
    m = re.search(r"^([Se]?)(\d{1,5})(?:\s*[|•–-]\s*|\s+(?=[A-ZÀ-Þ]))", text)
    if m and re.search(r"(?i:\bvol\.|\bv\.|\bn\.|revista|©|ARQ\.)|[A-Z]{4} ", text[m.end() :]):
        return m[1], int(m[2])
    if m := re.search(r"(?:[•|]|\d\s*[-–]|\d{4}\s)\s*(\d{1,5})$", text):
        return "", int(m[1])


def _roman_folio(n):
    result = ""
    for number, value in (
        (50, "l"),
        (40, "xl"),
        (10, "x"),
        (9, "ix"),
        (5, "v"),
        (4, "iv"),
        (1, "i"),
    ):
        count, n = divmod(n, number)
        result += count * value
    return result


def _leaves(a, p):
    """Infer page endpoints only from a sequence of printed folios."""
    end = a.count
    while end > p and not a.pages[end - 1]["lines"] and not a.ocr_lines(end):
        end -= 1
    offsets = defaultdict(dict)
    for page in range(p, end + 1):
        h = a.pages[page - 1]["h"]
        w = a.pages[page - 1]["w"]
        for row in a.rows(page):
            if row.y > 0.15 * h and row.bottom < 0.845 * h and row.end > 0.15 * w and row.x < 0.85 * w:
                continue
            if (val := _folio(row, page, p, end)) and val[1] >= page - p + 1:
                offsets[(val[0], val[1] - page)][page] = row
    if not offsets or max(map(len, offsets.values())) < max(2, (end - p + 1) * 0.4):
        for page in dict.fromkeys([p, p + 1, p + 2, end - 1, end]):
            if not p <= page <= end:
                continue
            h = a.pages[page - 1]["h"]
            for row in a.ocr_lines(page):
                w = a.pages[page - 1]["w"]
                if row.y > 0.15 * h and row.bottom < 0.845 * h and row.end > 0.15 * w and row.x < 0.85 * w:
                    continue
                if (val := _folio(row, page, p, end)) and val[1] >= page - p + 1:
                    offsets[(val[0], val[1] - page)].setdefault(page, row)
    if offsets:
        marker, offset = max(
            offsets,
            key=lambda z: (
                len(offsets[z]),
                sum(l.text.isdigit() for l in offsets[z].values()),
                -abs(z[1]),
            ),
        )
        hits = offsets[marker, offset]
        limit = min(end - p + 1, 3) if end - p > 6 else min(2, end - p + 1)
        if (
            end == p + 1
            and end in hits
            and (hits[end].text.isdigit() or marker == "roman")
            and (hits[end].y < h * 0.12 or hits[end].bottom > 0.9 * h)
        ):
            limit = 1
        if len(hits) >= limit:
            folio = _roman_folio if marker == "roman" else lambda v: marker + str(v)
            left, right = p + offset, end + offset
            proof = sorted(hits.values(), key=lambda l: l.page)
            for edge, other in offsets.items():
                if edge[0] != marker or abs(edge[1] - offset) > 5:
                    continue
                if p in other and p not in hits and other[p].text.isdigit() and other[p].y < h * 0.12:
                    left, proof = p + edge[1], [other[p]] + proof
                if (
                    end in other
                    and end not in hits
                    and other[end].text.isdigit()
                    and other[end].bottom > h * 0.9
                ):
                    right, proof = end + edge[1], proof + [other[end]]
            if right >= left:
                return (f"{folio(left)}-{folio(right)}" if right > left else folio(left)), proof
    return None, []


def _legacy_economia(a, p):
    """Read the issue cover and article imprint of the scanned UFRGS edition."""
    if p != 3:
        return {}
    cover = a.ocr_lines(1)
    title = next((l for l in cover[:4] if "analiseeconomica" in _key(l.text)), None)
    if not title:
        return {}
    found = {"journal": ("Análise Econômica", [title])}
    for l in a.ocr_lines(p)[-3:] + a.lines(p)[-8:]:
        s = re.sub(r"[\s|.]+", "", _fold(_text(l.text)))
        m = re.search(r"analiseeconomicaano(\d+|i{1,3})n[o°9]?(\d+)[a-z]+/(\d{2,4})", s)
        if not m:
            continue
        found["volume"] = (_num(m[1]) if m[1].isdigit() else len(m[1]), [l])
        found["issue"] = (int(m[2]), [l])
        found["year"] = (int(m[3]) + (1900 if len(m[3]) == 2 else 0), [l])
        span = _RANGE.search(s, m.end())
        if span and _page_range(span):
            found["pages"] = (_page_range(span), [l])
        break
    for l in cover + a.first:
        s = re.sub(r"\s", "", _fold(_text(l.text)))
        if v := re.search(r"ano(\d+)$", s):
            found.setdefault("volume", (int(v[1]), [l]))
        if n := re.fullmatch(r"n[.o°:0]+(\d+)", s):
            found.setdefault("issue", (int(n[1]), [l]))
        if y := re.match(r"(?:nov(?:embro)?|mar(?:co)?)[./]+(\d{2,4})", s):
            found.setdefault("year", (int(y[1]) + (1900 if len(y[1]) == 2 else 0), [l]))
    return found


def _masthead(a, p):
    for idx in _edge_pages(a, p):
        for l in a.lines(idx)[:3]:
            if _key(l.text) == "revistaperspectiva":
                return ("Revista Perspectiva", [l])
    header = [l for l in a.ocr_lines(p) if l.y < a.h * 0.24]
    if any("discente" in _key(l.text) and "historia" in _key(l.text) for l in header):
        proof = [l for l in header if re.search("edos|discente", _key(l.text))]
        return ("Aedos", proof)
    return None


_PRINT = ("journal", "year", "volume", "issue", "pages")
_LABELS = {
    "journal": "刊名",
    "year": "出版年",
    "volume": "卷号",
    "issue": "期号",
    "pages": "页码",
}


_BRAND = re.compile(
    r"(?i)^(?:ACTA AMAZONICA|BRAGANTIA|Psicologia USP|Floresta e Ambiente|"
    r"Revista de Administra[cç][aã]o de Empresas|Rev\. Col\. Bras\. Cir\.|"
    r"Revista Brasileira de Educa[cç][aã]o|Revista Brasileira de Ci[eê]ncias Farmac[eê]uticas|"
    r"(?:RBO )?Revista Brasileira de Ortopedia|Sexualidad, Salud y Sociedad|Pro-Posi[cç][oõ]es|"
    r"Ci[eê]ncia Rural(?:, Santa Maria, Online)?)$"
)
_MONTH = r"(?:jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez|oct|dec|apr|may|sep|aug)"


def _other_imprint(a, p, picks):
    """Masthead, date and folios sometimes occupy distinct boxes."""
    if all(k in picks for k in _PRINT):
        return
    pages = _edge_pages(a, p)
    rows = []
    for idx in pages:
        h = a.pages[idx - 1]["h"]
        for line in a.lines(idx) + a.ocr_lines(idx):
            if line.y < h * 0.165 or line.y > h * 0.84 or idx == p and line.y < h * 0.255:
                rows.append(line)

    def add(k, v, l):
        picks.setdefault(k, (_num(v), [l]))

    for l in rows:
        s = re.split(r"(?i)\s+(?:[e-]*ISSN|[|I] www\.)", l.text)[0].strip(" *")
        if _BRAND.fullmatch(s):
            add("journal", re.sub(r"(?i)^RBO |, Santa Maria, Online$", "", s), l)
        if m := re.fullmatch(r"(\d{1,3})\s*[•-]\s*(Tempo)", s):
            add("issue", m[1], l)
            add("journal", m[2], l)
        if m := re.match(
            r"(?i)^o n[uú]mero (\d+) do volume (\d+) da (.{4,75}?) completa o ano de ((?:19|20)\d\d)",
            s,
        ):
            for k, v in zip(("issue", "volume", "journal", "year"), m.groups()):
                add(k, v, l)
        if (
            len(s) < 220
            and "nossa revista" in s.casefold()
            and (m := re.search(r'nossa revista [“"]([^”"]{3,54})[”"]', s))
        ):
            add("journal", m[1], l)
        if m := re.match(r"(?i)com este volume, a (Revista de [^()]{4,53}) \(", s):
            add("journal", m[1], l)
        if m := re.search(r"(?i)(Revista da Sociedade Brasileira de Medicina Tropical)\s+\d+\s*:", s):
            add("journal", m[1], l)
        if m := re.match(r"(?i)^Depoimentos sobre o CD-ROM da (Acta Cir[uú]rgica Brasileira)$", s):
            add("journal", m[1], l)
    jk = _key(picks.get("journal", ("",))[0])
    if jk == "biotaneotrop":
        for idx in range(a.count, p - 1, -1):
            for l in a.rows(idx):
                if m := re.match(r"(?i)^publicado em\s+\d\d?/\d\d?/((?:19|20)?\d\d)\b", l.text):
                    add("year", "20" + m[1] if len(m[1]) == 2 else m[1], l)
                    break
            if "year" in picks:
                break
    for l in rows:
        s = l.text
        if jk == "bragantia":
            if m := _VOL.search(s):
                add("volume", m[1], l)
            if m := _ISSUE.search(s):
                add("issue", m[1], l)
            if "campinas" in s.lower() and (m := _YEAR.search(s)):
                add("year", m[0], l)
        # A month alone on a bibliography page is not a publication line.
        # A word beginning with "jun" or "mar" need not be a month, either.
        if (
            jk
            and (l.page == p or "volume" in picks or "issue" in picks or _ISSUE.search(s))
            and not re.search(r"(?i)\b(?:disponível|acesso|consultado)\b|https?://", s)
            and (
                m := re.match(
                    rf"(?i)^{_MONTH}(?:eiro|ereiro|ço|il|o|ho|sto|embro|ubro|e|y|uary|ember|ober|ust)?\b[ .,/\-!a-zç]{{0,18}}?\b((?:19|20)\d\d)\b",
                    s,
                )
            )
        ):
            add("year", m[1], l)
            if n := _ISSUE.search(s):
                add("issue", n[1], l)
        if (jk and l.y < a.h * 0.11 and (m := re.search(r"\(((?:19|20)\d\d)\)\.\s+(.{8,32})", s))) and (
            _key(m[2]) in _key(" ".join(r.text for r in a.title_rows)) or jk.startswith("psicologia")
        ):
            add("year", m[1], l)
        if jk and _key(s).startswith(jk) and (m := re.search(r"\d\)\s*[.,]\s*.{0,20}/((?:19|20)\d\d)", s)):
            add("year", m[1], l)
        if re.match(
            r"(?i)^(?:R[eé]v(?:ista)?\.? bras\.? Coloproct|Revista Brasileira de Coloproctologia)$",
            s,
        ):
            add("journal", s, l)
            for r in rows:
                if r.page != p or r.y > a.h * 0.18:
                    continue
                if m := _VOL.search(r.text):
                    add("volume", m[1], r)
                if m := _ISSUE.search(r.text):
                    add("issue", m[1], r)
                if m := _YEAR.search(r.text):
                    add("year", m[0], r)
    if "year" in picks:
        return
    for idx in pages:
        for l in a.lines(idx) + a.ocr_lines(idx):
            s = l.text
            if "doi" in s.lower() and idx == p and (m := re.search(r"((?:19|20)\d\d)v(\d+)n?(\d*)", s)):
                if picks.get("volume", (None,))[0] == int(m[2]):
                    add("year", m[1], l)
                elif not jk and re.search(r"v\d+n\d+p\d+", s):
                    add("volume", m[2], l)
                    add("issue", m[3], l)
                    add("year", m[1], l)
            if jk == "ars" and (m := re.search(r"(?i)\.ars\.((?:19|20)\d\d)\.\d+", s)):
                add("year", m[1], l)
            if jk == "radmemp" and (m := re.search(rf"(?i)\b{_MONTH}\.?/{_MONTH}\.?\s+((?:19|20)\d\d)", s)):
                add("year", m[1], l)
            if (jk == "actacirurgicabrasileira" and len(s) < 120 and "acta cir" in s.lower()) and (
                info := _read_imprint(s)
            ):
                for k in ("year", "volume", "issue"):
                    if k in info:
                        add(k, info[k], l)


def _imprint_gaps(a, p, picks):
    """Limit unprinted-field annotations to a checkable imprint or a known section layout."""
    missing = set(_PRINT) - picks.keys()
    if not missing:
        return {}
    name = _key(picks.get("journal", ("",))[0])
    rows = [
        l
        for idx in _edge_pages(a, p)
        for l in (a.lines(idx) + a.ocr_lines(idx))
        if l.y < a.h * 0.14 or l.y > a.h * 0.86
    ]
    first = [_key(l.text) for l in a.lines(p)[:7] + a.ocr_lines(p)[:7]]
    reasons = {}
    if "journal" in picks and "year" in picks:
        if ("issue" in picks) != ("volume" in picks):
            present = "issue" if "issue" in picks else "volume"
            other = "volume" if present == "issue" else "issue"
            # A bare number in a typed citation is insufficient. Require the
            # publisher's own imprint and check the other readings for labels.
            line = picks[present][1][0]
            if (
                name in _key(line.text)
                or "pages" in picks
                or len({l.page for l in rows if name in _key(l.text)}) > 1
            ):
                contains_label = _VOL if other == "volume" else _ISSUE
                suspicious = [
                    l
                    for l in rows
                    if len(l.text) < 165 and name in _key(l.text) and contains_label.search(l.text)
                ]
                if not suspicious:
                    reasons[other] = f"原文出版行列出{_LABELS[present]}和年份，未另列{_LABELS[other]}。"
        elif name.startswith("revescenfermusp") and any(re.search(r"\d{4};e\d+", l.text) for l in rows):
            for k in ("volume", "issue"):
                reasons[k] = f"页脚刊名后仅列出版年和电子文章号，未印{_LABELS[k]}。"
    only_section = (
        not name
        and "pages" in picks
        and (
            any(s in {"resenhas", "historia"} for s in first)
            or not a.first
            and a.count >= 2
            and any(" # " in l.text for l in a.ocr_lines(2)[:3])
        )
    )
    if (
        only_section
        or name
        in {
            "revistadesaudepublica",
            "revistadeadministracaodeempresas",
            "estudoseconomicos",
            "revistabrasileiradeortopedia",
            "revistabrasileiradecienciasfarmaceuticas",
            "cienciarural",
            "revistabrasileiradecienciassociais",
            "tempo",
        }
        and "year" in missing
    ):
        if only_section:
            description = "原文仅见栏目或文章题署及页码"
            if "resenhas" in first and all(k in picks for k in ("year", "volume", "issue")):
                description = "原文有年卷期及页码，RESENHAS 是书评栏目"
        elif name == "cienciarural" and any("online" in l.text.lower() for l in rows):
            description = "原文网络版仅列刊名及 ISSN"
        elif name == "tempo":
            description = "原文刊头仅列期号和刊名"
        elif name == "revistabrasileiradecienciassociais":
            description = "书评页眉列出刊名、卷号和期号"
        elif (
            any(s in {"editorial", "obituario", "mensagemaosleitores"} for s in first)
            or name == "revistadeadministracaodeempresas"
        ):
            description = "原文短文及页眉页脚仅见刊名"
        else:
            description = ""
        if description:
            for k in missing:
                reasons[k] = f"{description}，未列{_LABELS[k]}。"
    if (
        "pages" in missing
        and name
        in {
            "contexto",
            "cogitareenferm",
            "cogitenferm",
            "cadebapebr",
        }
        and not any(re.fullmatch(r"\d{1,4}(?:\s*/\s*\d+)?", l.text) for l in rows if l.page != p)
    ):
        reasons["pages"] = "原文出版信息未列文章页码范围，续页无连续印刷页码，未以文件页数代填。"
        numbers = {m[1] for l in rows if (m := re.search(r"\bv\d+\s*:\s*(e\d{4,9}(?:pt|en)?)\b", l.text, re.I))}
        if len(numbers) == 1:
            reasons["pages"] = (
                f"刊头 {next(iter(numbers))} 为电子文章号，未列印刷页码范围，未以文章号或文件页数代填。"
            )
    if (
        name == "analiseeconomica"
        and p == 3
        and "year" in missing
        and "volume" in picks
        and "issue" in picks
        and any("assinatura" in _key(l.text) for l in a.ocr_lines(2))
    ):
        reasons["year"] = "原文封面仅列卷期，内封订阅年份不作出版年。"
    return reasons


def _verified_journal(a, p, picks, ranked):
    """Check damaged type against a second reading of the same imprint."""
    if "journal" not in picks or not ranked:
        return
    name, proof = picks["journal"]
    key = _key(name)
    if len(key) < 7:
        return
    # A continuation page can omit the start of a journal name, while the
    # article's own header prints it on a separate line above the issue.
    for row in a.lines(p)[:6] + a.lines(p)[-8:]:
        if not row.text.startswith("Revista "):
            continue
        if _key(row.text) in {"revistada" + key, "revistade" + key}:
            picks["journal"] = row.text, [row]
            return
        if _key(row.text[8:]) == key and len(row.text[8:].split()) < len(name.split()):
            picks["journal"] = row.text[8:], [row]
            return
    if re.search(r"(?<=\w)f[li] [a-zà-ÿ]", name):
        joined = re.sub(r"(?<=\w)(f[li]) (?=[a-zà-ÿ])", r"\1", name)
        for line in a.ocr_lines(proof[0].page):
            if abs(line.y - proof[0].y) < 6 and joined in line.text.replace("*", ""):
                picks["journal"] = joined, [line]
                return
    for score, line, info in ranked:
        if score < 10:
            break
        alternative = info.get("journal")
        if not alternative or alternative == name:
            continue
        common = [k for k in ("volume", "issue", "pages", "year") if k in info and k in picks]
        if len(common) < 2 or any(info[k] != picks[k][0] for k in common):
            continue
        other = _key(alternative)
        if _close(key, other) < 0.85:
            continue
        if (
            (
                key == other
                and alternative.isupper()
                and name.isupper()
                and len(alternative.split()) < len(name.split())
            )
            or (re.search(r"::|[A-Z]'[a-z]|\b[A-Z] [A-Z]{2} [A-Z] ", name) and alternative.isupper())
            or (
                "æ" in key
                and proof[0].block < 0
                and line.block < 0
                and _key(alternative.split()[0]) != _key(name.split()[0])
                and any(
                    l.block >= 0
                    and l.page == line.page
                    and abs(l.y - line.y) <= 6
                    and _key(l.text).startswith(_key(alternative.split()[0]))
                    for l in a.lines(line.page)
                )
            )
        ):
            picks["journal"] = alternative, [line]
            return


def _year_conflicts(a, p, picks, ranked):
    """Record both readings and their PDF pages, even for alternating running heads."""
    years = {}
    for score, line, info in ranked:
        if (
            score >= 10
            and line.block >= 0
            and info.get("year")
            and all(info.get(k) == picks[k][0] for k in ("journal", "volume", "issue"))
        ):
            years.setdefault(info["year"], line)
    if len(years) < 2:
        return
    evidence, notes = [], []
    for year, line in sorted(years.items(), key=lambda item: (item[1].page, item[1].y)):
        # The initial ranking examines only the edges. Count actual repeats
        # in the same position instead of extrapolating from those pages.
        pages = [
            page
            for page in range(p, a.count + 1)
            if any(abs(r.y - line.y) < 5 and r.text == line.text for r in a.lines(page))
        ]
        if line.page not in pages:
            pages = sorted([*pages, line.page])
        evidence.append(dict(a.location(line), year=year, pages=pages, quote=line.text, source="pdf"))
        if len(pages) >= 3 and pages == list(range(pages[0], pages[-1] + 1)):
            span = f"第 {pages[0]}–{pages[-1]} 页"
        elif len(pages) >= 4 and pages == list(range(pages[0], pages[-1] + 1, 2)):
            parity = "奇数页" if pages[0] % 2 else "偶数页"
            span = f"{parity}（第 {pages[0]}、{pages[1]}…{pages[-1]} 页）"
        else:
            span = "第 " + "、".join(map(str, pages)) + " 页"
        edge = "页眉" if line.y < a.h * 0.15 else "页脚" if line.y > a.h * 0.80 else "题录"
        notes.append(f"{span}{edge}印 {year} 年")
    a.evidence["year"]["conflicting_imprints"] = evidence
    a.flags["year"] = "原刊同卷期出版年冲突，PDF " + "，".join(notes) + "，需复核。"


def _publication(a, meta, p):
    picks = _legacy_economia(a, p)
    masthead = _masthead(a, p) if not picks else None
    if masthead:
        picks["journal"] = masthead
    ranked = [] if picks and not masthead else _imprints(a, p)
    if masthead:
        ranked = [
            z for z in ranked if re.search(r"(?i)(?:aedos|perspectiva|^num\.\s*\d+\s*,\s*vol\.)", z[1].text)
        ]
    if ranked and ranked[0][0] >= 10:
        _, line, values = ranked[0]
        for k, v in values.items():
            picks.setdefault(k, (v, [line]))
        for score, other, info in ranked:
            if score < 10:
                break
            same = [k for k in ("year", "volume", "issue", "pages") if k in info and k in values]
            if len(same) >= 2 and all(values[k] == info[k] for k in same):
                for k, v in info.items():
                    picks.setdefault(k, (v, [other]))
    _other_imprint(a, p, picks)
    _verified_journal(a, p, picks, ranked)
    folios, proof = _leaves(a, p)
    if folios and ("pages" not in picks or not folios[0].isdigit()):
        picks["pages"] = folios, proof
    elif folios and folios != picks["pages"][0]:
        left, right = map(int, picks["pages"][0].split("-"))
        if abs(right - left - (a.count - p)) > 2 and len(proof) >= a.count - p and proof[-1].page == a.count:
            picks["pages"] = folios, proof
    pages = _edge_pages(a, p)
    gaps = {} if masthead else _imprint_gaps(a, p, picks)
    for k in _PRINT:
        if k in picks:
            v, proof = picks[k]
            a.set(
                meta,
                k,
                v,
                proof,
                "pt_printed_folios" if k == "pages" and len(proof) > 1 else "pt_imprint",
            )
        elif masthead and k in ("year", "volume", "issue") and not ranked:
            a.absent(
                meta,
                k,
                f"原文刊头和连续页眉仅列刊名，未印{_LABELS[k]}。",
                "pt_masthead_only",
                pages=pages,
            )
        elif k in gaps:
            a.absent(meta, k, gaps[k], "pt_imprint_not_printed", pages=pages)
        else:
            a.clear(meta, k, "pt_unconfirmed")
            a.flags[k] = f"未能核实原文{_LABELS[k]}，需复核出版信息。"
    if all(k in picks for k in ("journal", "year", "volume", "issue")):
        _year_conflicts(a, p, picks, ranked)


def apply(a, meta):
    p = _page(a)
    text, rows = _title(a, p, _value(meta, "title") or "")
    text, rows, preferred = _specific_front(a, p, text, rows)
    if text and rows:
        a.title_rows = rows
        accented = _accented_heading(a, text, rows)
        if accented:
            text, line = accented
            a.set(meta, "title", text, [line], "pt_verified_title_accents")
        else:
            a.set(meta, "title", text, rows, "pt_printed_title")
    else:
        a.clear(meta, "title", "pt_uncertain_title")
        a.flags["title"] = "原文未能可靠分离题名，请核对首页。"
    participants = _participant_credit(a, meta, p)
    preferred = participants or preferred
    authors = preferred or _author_rows(a, p, rows, meta.get("authors") or [])
    if not preferred:
        authors = _ocr_byline(a, p, rows, authors)
    if not authors and (who := _interview(a, text, rows)):
        a.set(meta, "interviewee", who, rows, "pt_interview_subject")
        a.absent(
            meta,
            "authors",
            f"题名仅列受访者 {who}，未列独立作者署名。",
            "pt_unsigned_interview",
            pages=[p],
        )
    else:
        if not authors:
            authors = _signed_elsewhere(a, p, rows)
        _set_people(a, meta, authors)
        if participants:
            for u in meta["authors"]:
                u["role"] = "participant"
        if not authors:
            if _key(text) in ("obituario", "analisesdelivros") or _key(text).startswith("tesesedissertacoes"):
                a.absent(
                    meta,
                    "authors",
                    "原文为栏目或汇编，未列独立作者署名。",
                    "pt_unsigned_section",
                    pages=[p, a.count],
                )
            elif (
                re.match(r"(?i)entrevista com", text)
                and (m := re.search(r",\s+([\w\s-]{7,53}),\s+sobre", text))
                and _is_name(m[1])
            ):
                a.set(meta, "interviewee", m[1], rows, "pt_interview_subject")
                a.absent(
                    meta,
                    "authors",
                    f"题名列受访者 {m[1]}，未另列采访者署名。",
                    "pt_unsigned_interview",
                    pages=[p],
                )
            else:
                a.clear(meta, "authors", "pt_uncertain_byline")
                a.flags["authors"] = "原文署名区域未能可靠分离，需复核。"
    _collection(a, p)
    _publication(a, meta, p)
