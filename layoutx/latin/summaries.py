"""Portuguese and French abstract and term bands, including rear translations."""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import replace
from functools import lru_cache

from layoutx.ru.source import clean

# Labels only, never generic mentions such as "en résumé" or "em resumo".
_HEADS = {
    "pt": r"r\s*e\s*s\s*u\s*m\s*o|sinopse",
    "fr": r"r\s*e\s*s\s*u\s*m\s*e\s*s?",
    "es": r"resumen",
    "en": r"a\s*b\s*s\s*t\s*r\s*a\s*c\s*t|absctrat|s\s*u\s*m\s*m\s*a\s*r\s*y|synopsis",
}
_WORDS = {
    "pt": (
        r"p+\s*a\s*l\s*a\s*v\s*r\s*a\s*s?[\s\-–—:]*c\s*h\s*a\s*v\s*e\s*s?|"
        r"descritores|uni[\s\-]*termos|termos (?:para|de) indexacao"
    ),
    "fr": r"(?:index de )?mot(?:s|\(s\))?[\s\-–—:]*clef?(?:s|\(s\))?(?:\s+additionnels?)?|descripteurs",
    "es": r"p+alabras?[\s\-–—:]*(?:claves?|llaves?)|descriptores",
    "en": r"(?:additional\s+)?k\s*e\s*ys?[\s\-–—:]*w\s*o\s*r\s*d\.?s?|index(?:ing)? terms|descriptors",
}
_LABELS = [
    (lang, kind, re.compile(r"^(?:" + pattern + r")(?=$|[^\w])"))
    for kind, labels in (("keywords", _WORDS), ("abstract", _HEADS))
    for lang, pattern in labels.items()
]
_REAR = re.compile(r"\(\s*(resume|abstract|summary|resumo)\s*\)\s*[.:]?$")
_MARKS = " .,:;-–—−―•*#|■◗◆►♦▪➤<>"
_STRUCTURED = re.compile(
    r"^(?:(?:objetivos?|objetivo do estudo|metodos?|resultados?|material e metodos|conclus(?:ao|oes)|"
    r"objectives?|background|methods?|findings|results?|conclusions?|purpose|introduction|introducao)(?:[:.–—-]|$))"
)
_STOP = re.compile(
    r"^[*#†\s]*(?:[1i]\s*[.:–—-]?\s*)?(?:i\s*n\s*t\s*r\s*o\s*d\s*u\s*(?:c\s*a\s*o|c\s*t\s*i\s*o\s*n)(?:\s*[.:–—-]?$|\s+\d)|"
    r"consideracoes iniciais|apresentacao$|conclusion[s]?$|avant[- ]propos|refer(?:e|ê)nc(?:ias|es)(?: bibliogra\w+)?$|"
    r"bibliographie\b|index$|notas?$|notes?$|auteurs?$|rem[ea]rciements?$|agradecimentos?$|"
    r"autor(?:es)?$|biographie\b|resumos$|table des matieres|material e metodos$|materiel et methodes$|"
    r"(?:tese|dissertacao) de (?:mestrado|doutorado) apresentada|"
    r"(?:[ivx]{1,4}|\d{1,2}\.?\s*)?(?:instituicao de origem|instituto de educacao|professor[a]? de |"
    r"especialista em |mestrand[oa] |engenheir[oa] |conflitos? de interesse|pour faire reference a cet article)|"
    r"(?:recebido|recebida|aceito|aceita|submetido|submetida|received|submitted|accepted|recu)(?:\b(?:\s*(?:em|on|le|in|[:–—-]|\d|$)))|"
    r"correspond[ea]nc[ei](?:a|\b)|adresse (?:de|pour)\b|"
    r"doi\s*[:.]|https?://|www\.|e-?mail\s*[:.]|classifica[cç]ao jel|classification jel|jel\b|"
    r"pacs\b|copyright\b|©|(?:para|pour|to) cit(?:ar|er|e) (?:este|cet|this)\b|how to cite\b|"
    r"(?:title|titulo)\s*:|(?:ams|msc) classification\b|"
    r"\d{1,2}\.?\s*(?:universidade|universite|professor|doutor|mestre|departamento)\b|"
    r"hal id|autorisation hal|distributed under|publication en ligne|document genere|liste des figures)"
)
_NEXT = re.compile(
    r"(?i)(?<=[.!?)]|\])\s+(?:palavras?\s*[\-–— ]*\s*chaves?|descritores|unitermos|termos (?:para|de) indexa[çc][aã]o|"
    r"mot(?:s|\(s\))?[\-–— ]*cl[éeè]f?(?:s|\(s\))?|palabras?[\-–— ]*claves?|key[\-–— ]*words?|index terms|"
    r"abstract|summary|resumo|resumen|r[ée]sum[ée])\s*[:.–—-]\s*"
)
_FUSED = re.compile(
    r"(?<!\w)(?:Palavras?[\s\-–—]*[Cc]haves?|PALAVRAS?[\s\-–—]*CHAVES?|Descritores|"
    r"Mot(?:s|\(s\))?[\s\-–—]*[Cc]l[éeè]f?(?:s|\(s\))?|MOT(?:S|\(S\))?[\s\-–—]*CL[ÉE]F?(?:S|\(S\))?|"
    r"Key[\s\-–—]*[Ww]ords?|KEY[\s\-–—]*WORDS?|"
    r"Abstract|ABSTRACT|Summary|SUMMARY|RESUMO|Resumo|R[éÉeE]sum[ée]|R[ÉE]SUM[ÉE]|Resumen|RESUMEN)"
    r"(?=\s*[:.>–—•]|$)"
)
_BROKEN = re.compile(r"[\x00-\x08\x0b-\x1f]|�{2,}|[a-zA-Z]{0,4}([a-zA-Z])\1{4}|_{5,}")
_NOISE = re.compile(
    r"(?i)https?://|\bwww\.|\S+@\S+\.\w{2,}|<table|the image (?:contains|shows)|"
    r"\b(?:doi|issn)\s*[:.]|hal id\s*:|\bautorisation hal\b"
)
_BEGIN = re.compile(r"^(?:\d{1,2}\s*[.)]\s*|[■◗◆►♦▪➤*#•<>\s]+)")
_GLYPHS = str.maketrans(
    {
        "\ufb00": "ff",
        "\ufb03": "ffi",
        "\ufb04": "ffl",
        "\u00ad": "-",
        "\u2011": "-",
        "\u2010": "-",
        "\x96": "–",
        "\x97": "—",
    }
)


def _fold(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def _clean(text):
    if "&" in text:
        text = html.unescape(text)
    return clean(text.translate(_GLYPHS)).replace("e´", "é").replace("E´", "É")


@lru_cache(maxsize=4096)
def _label(text):
    raw = _BEGIN.sub("", text)
    short = _fold(raw[:80])
    if re.match(
        r"(?:resumo (?:de tese|da |do |das |dos |historico|e conclusoes)|resumes? (?:de contrat|des conferences|de these)|"
        r"resumes, mots cles|(?:abstract|summary)[/=?]|summary of (?:progress|evidence)|"
        r"resume du rapport\b|descripteurs [a-z]|mot[- ]cle[,;]|"
        r"palavra[- ]chave [“\"«])",
        short,
    ):
        return None
    if re.match(
        r"(?:résume |résumés?\. [Cc]e sont |resumo [a-z]|résumé[́]|résumé (?:de|des|du) )",
        raw,
    ):
        return None
    if re.match(
        r"(?:palavras?[- ]chave,|descritores[,;]|resumes? (?:et|est|sont) [a-z])", short
    ) and short not in {"resume et abstract", "resume et mots cles"}:
        return None
    if re.match(r"(?:[Dd]escritores|[Dd]escriptors|palavras?[- ]chave|key words) [a-z]", raw):
        return None
    if short in {
        "resume et abstract",
        "resume et mots cles",
        "resume de l'article",
        "resume de l’article",
    }:
        return "fr", "abstract", ""
    for lang, kind, pattern in _LABELS:
        m = pattern.match(short)
        if m:
            rest = raw[m.end() :].lstrip(_MARKS)
            if kind == "keywords" and lang == "en":
                rest = re.sub(r"(?i)^words?\s*[:–—-]\s*", "", rest)
            return lang, kind, rest
    if len(raw) < 300 and ")" in raw[-4:] and not re.search(r"(?i)(?:\bp\.?\s*\d|\banais\b)", raw):
        rear = _REAR.search(_fold(raw))
        if rear:
            return {"resume": "fr", "resumo": "pt"}.get(rear[1], "en"), "abstract", ""
    return None


def _pdf_rows(a, p):
    """Handle overprinted bold type and detached key/value spans before reading columns."""
    result, groups = [], []
    for index, l in sorted(enumerate(a.rows(p)), key=lambda item: item[1].y):
        if not groups or l.y - groups[-1][0][1].y > 2.7:
            groups.append([])
        groups[-1].append((index, l))
    for l in (r for g in groups for _, r in sorted(g, key=lambda item: (item[1].x, item[0]))):
        text = _clean(l.text)
        if not text:
            continue
        l = replace(l, text=text)
        prev = result[-1] if result else None
        if prev and abs(prev.y - l.y) < 2 and l.x < prev.end - 2:
            if prev.text == text or prev.text.endswith(text):
                continue
            if l.text.startswith(prev.text) and abs(l.x - prev.x) < 3:
                result[-1] = l
                continue
            # A fake bold label can have a repeated initial followed by multiple
            # overprinted copies of the remainder, the last also carrying the list.
            if len(prev.text) < 40 and 0 <= l.x - prev.x <= 10 and prev.text.lstrip(prev.text[0]) in text:
                joined = prev.text[0] + text
                if _label(joined):
                    result[-1] = replace(prev, text=joined, end=l.end)
                    continue
        if (
            prev
            and prev.size > max(25, 2.1 * l.size)
            and prev.y - 4 <= l.y <= prev.bottom
            and abs(prev.end - l.x) < 13
            and len(prev.text) == 1
        ):
            join = "" if re.match(r"(?:ste|sta|m |he |his |rtigo|té )", text) else " "
            result[-1] = replace(l, x=prev.x, text=prev.text + join + text)
        elif (
            prev
            and abs(prev.bottom - l.bottom) <= 3.7
            and (
                -3 <= l.x - prev.end <= (25 if prev.block == l.block else 5)
                or prev.block == l.block
                and prev.x + 5 < l.x
                and -46 <= l.x - prev.end < -3
                and (len(l.text) <= 4 or l.end - prev.end > 15)
            )
        ):
            sep = "" if l.x < prev.end - 3 and re.match(r"^(?:[\d+\-]+|[.,;)\]])$", text) else " "
            result[-1] = replace(
                prev if len(prev.text) >= len(l.text) else l,
                x=prev.x,
                y=min(prev.y, l.y),
                end=max(prev.end, l.end),
                bottom=max(prev.bottom, l.bottom),
                text=prev.text + sep + l.text,
            )
        else:
            result.append(l)
    return result


def _join(a, rows):
    text = ""
    for row in rows:
        s = row.text
        if text.endswith("-") and re.match("[a-zà-ÿ]", s) and (m := re.search(r"(\w+)-$", text)):
            left, right = m[1].lower(), re.match(r"\w+", s)[0].lower()
            forms = a.word_forms
            hard = left + "-" + right in forms or (
                left + right not in forms
                and (
                    left
                    in {
                        "socio",
                        "sócio",
                        "franco",
                        "nord",
                        "sud",
                        "norte",
                        "sul",
                        "non",
                        "sous",
                        "semi",
                    }
                    or right in {"se", "lhe", "lhes", "lo", "la", "los", "las", "nos"}
                )
            )
            text = (text if hard else text[:-1]) + s
        else:
            text += " " + s
    return re.sub(r"\s+([,.;:!?%])", r"\1", clean(text))


def _terms(text):
    # Some Brazilian journals put a full stop, not a comma, between each term.
    text = re.split(
        r"(?i)\s+(?:JEL\b|Classifica[cç][ãa]o JEL|©|DOI\s*:|ISSN\b|Recebido em|E-mail:|"
        r"(?:title|t[íi]tulo)\s*:|(?:ams|msc) classification\b|##|Nos [úu]ltimos \d+ anos\b|"
        r"O presente artigo\b)",
        text,
    )[0]
    text = text.strip(_MARKS)
    if not text or len(text) > 640 or _NOISE.search(text) or _BROKEN.search(text):
        return []
    dots = r"(?<!\b[A-Z])\.(?=\s+[^\d])"
    if re.search(r"\b\d{1,2}\.\s*[A-Za-zÀ-ÿ]", text) and re.match(r"1\.", text):
        splitter = r"\b\d{1,2}\.\s*"
    elif ";" in text and len(re.findall(dots, re.sub(r"\b[A-Z][a-z]\.(?=\s+[a-z])", "", text))) >= 2:
        splitter = r";|" + dots
    elif ";" in text and text.count(",") <= 1:
        splitter = r";"
    elif ";" in text:
        splitter = r"[;,]"
    elif " / " in text:
        splitter = r"\s+/\s+"
    elif " | " in text:
        splitter = r"\s+\|\s+"
    elif len(re.findall(r"\s+[-–—]\s+", text)) >= 2 and text.count(",") < 2:
        splitter = r"\s+[-–—]\s+"
    elif len(re.findall(r"[a-zà-ÿ]-[A-ZÀ-Þ]", text)) >= 2 and "," not in text:
        splitter = r"(?<=[a-zà-ÿ])-(?=[A-ZÀ-Þ])"
    elif len(re.findall(dots, text)) >= max(2, text.count(",")):
        splitter = dots
    elif text.count(",") >= 1:
        splitter = r","
    else:
        splitter = dots + r"|\s+[•▪]\s+|\s+[–—-]\s+"
    values = []
    for piece in re.split(splitter, text):
        piece = piece.strip(_MARKS)
        if not piece or not any(c.isalpha() for c in piece):
            continue
        if len(piece) > 135 or len(piece.split()) > 18:
            return []
        values.append(piece)
    return values if 1 <= len(values) <= 28 and len(text) >= 3 else []


_STOPWORDS = {
    lang: set(words.split())
    for lang, words in {
        "pt": "da do das dos em uma um que nao sao as os com para ao foi nos esse esta este pela como mais ate tambem analise e por se na no",
        "fr": "le la les en du des une et dans ont nous qui ce cette est sont sur pour aux ces avec il ou elle plus au leur que se par etude",
        "en": "the an of its and for in to is are these this that as on by was were with from at between we our of have which has it also",
        "es": "los las una del el y en por para que sus su esta un como se al es este mas pero sobre son con desde",
    }.items()
}


def _languages(text):
    tokens = re.findall(r"[a-z]+", _fold(text))
    return {lang: sum(word in keys for word in tokens) for lang, keys in _STOPWORDS.items()}


def _valid(text, lang):
    if not 40 <= len(text) <= 7500 or _NOISE.search(text) or len(text.split()) < 7:
        return False
    if text.count("�") > 2 or _BROKEN.search(text) or sum(c.isalpha() for c in text) < len(text) * 0.5:
        return False
    if text.count("?") >= 3 and len(text) < 310:
        return False
    if re.match(
        r"(?i)(?:universidade |instituto |disciplinas de |departamento de |estudante de |"
        r"correspond[êe]ncia|endere[cç]o|[a-z].{0,60}@|DE THÈSE\b)",
        text,
    ):
        return False
    scores = _languages(text)
    if lang == "en" and scores["en"] < max(5, len(text) / 80):
        german = re.findall(
            r"(?i)\b(?:die|das|dem|den|der|des|und|ist|ein|eine|von|auch|als|mit|zu)\b",
            text,
        )
        if len(german) > max(6, scores["en"] * 2):
            return False
    return scores[lang] + 2 >= max(scores.values()) * 0.55


def _rubric(l):
    """Short stand-alone line in a list, often one keyword per row."""
    return len(l.text) < 90 and len(l.text.split()) < 10 and not l.text.endswith((",", ";", "-", "/"))


def _parallel(a, page, head, tag):
    """A keyword sidebar can run beside the whole summary (including its label)."""
    if tag[1] != "keywords" or tag[2]:
        return []
    w = a.pages[head.page - 1]["w"]
    if head.end - head.x >= 0.3 * w:
        return []
    rows = [
        l
        for l in page
        if l.y > head.y + 2
        and l.y < head.bottom + 176
        and (abs(l.x - head.x) < 0.07 * w or abs(l.end - head.end) < 0.045 * w)
        and l.end - l.x < 0.34 * w
    ]
    proof = []
    for l in rows:
        prev = proof[-1] if proof else head
        if (
            l.y > prev.bottom + 18
            or _label(l.text)
            or _STOP.match(_fold(l.text))
            or _NOISE.search(l.text)
            or not _rubric(l)
            and not l.text.endswith(";")
        ):
            break
        if proof and (l.bold and not prev.bold or l.size > prev.size + 1):
            break
        proof.append(l)
    if len(proof) < 2 or not any(
        l.end - l.x > 0.32 * w
        and head.y - 4 <= l.y < proof[-1].bottom
        and (l.x >= head.end or l.end <= head.x)
        for l in page
    ):
        return []
    return proof


def _term_break(prev, l):
    gap = l.y - prev.bottom
    if l.block == prev.block and l.block >= 0 and gap < 5:
        return False
    if prev.text.endswith(("-", ";", ",", "/", ":")):
        return False
    return (
        prev.text.endswith(".")
        and not re.search(r"\b[A-Z]\.$", prev.text)
        or gap > 4
        or l.bold != prev.bold
        or l.italic != prev.italic
        or abs(l.size - prev.size) > 0.5
        or l.text[:1].isupper()
        and len(l.text) >= 42
        and gap > 1
    )


def _separator(text):
    if len(text) > 240 or re.search(r"(?:\d\s*[=<>]|\S{2,}_[{\d]|\$|\\[a-z]+|[.?!] [A-Z][a-z])", text):
        return False
    return (
        text.count(" / ") >= 2
        or text.count(";") >= 2
        or text.count(" / ") == 1
        and "=" in text
        and not any(c.isdigit() for c in text)
        or len(re.findall(r"\s+[-–—]\s+", text)) >= 2
    )


def _cut(text):
    """A sentence can share a PDF line or OCR block with the following rubric."""
    if m := _FUSED.search(text):
        return text[: m.start()].rstrip(" •▪■➤")
    return _NEXT.split(text, maxsplit=1)[0].strip()


def _band(a, pages, head, tag):
    _lang, kind, rest = tag
    terms = kind == "keywords"
    page = pages(head.page)
    w = a.pages[head.page - 1]["w"]
    if terms and (vertical := _parallel(a, page, head, tag)):
        return vertical
    proof = []
    origin = head
    structured = bool(rest and _STRUCTURED.match(_fold(rest[:50])))
    if rest:
        cut = _cut(rest)
        if cut:
            proof.append(replace(head, text=cut))
        if cut != rest:
            return proof
    for l in page:
        # Short marginal labels may be aligned with the paragraph to their right.
        margin = (
            not proof
            and head.x < w * (0.78 if terms else 0.22)
            and -3 < l.x - head.end < (18 if terms else w * 0.2)
            and l.x < w * 0.38
            and l.end > w * 0.34
            and -6 <= l.y - head.y <= (6 if terms else 36)
        )
        if l.y <= head.y + 2 and (not margin or _label(l.text)):
            continue
        if (
            proof
            and head.x + 0.025 * w < origin.x
            and abs(l.x - head.x) <= w * 0.075
            and l.end <= origin.x
            and _label(l.text)
        ):
            break
        if (
            not proof
            and not terms
            and 0.4 * w <= head.x <= 0.5 * w
            and head.end < 0.61 * w
            and l.x > 0.48 * w
            and any(abs(x.y - l.y) < 5 and x.x < 0.25 * w and x.end > 0.4 * w for x in page)
        ):
            continue
        right_aligned = not proof and head.x > w * 0.65 and _STRUCTURED.match(_fold(l.text[:50]))
        if not (margin or right_aligned) and (l.x > origin.end + 7 or l.end < origin.x - (4 if proof else 1)):
            continue
        if (
            proof
            and abs(l.x - origin.x) > w * (0.25 if terms else 0.18)
            and not (l.x < origin.x and l.end >= origin.end - 6)
        ):
            continue
        text = l.text
        h = a.pages[l.page - 1]["h"]
        if l.y > h * 0.965 or text.isdigit() and l.y > h * 0.85:
            break
        prev = proof[-1] if proof else head
        piece = _fold(text[:120])
        subhead = not terms and _STRUCTURED.match(piece)
        if subhead and not proof:
            structured = True
        gap = l.y - prev.bottom
        if gap < -max(6.5, prev.size * 0.7) and l.block >= 0 and not margin and prev.block != l.block:
            continue
        # A translated article title may follow the label on its own line.
        title = (
            not terms
            and (not rest or prev.text.isupper())
            and 1 <= len(proof) <= 3
            and l.y < h * 0.9
            and l.block != prev.block
            and gap >= 3
            and (
                not prev.text.endswith((".", "!", "?", ":", "-", ","))
                or len(proof) == 1
                and gap >= 14
                and len(prev.text) < 125
                and prev.x > l.x + 6
            )
            and (
                prev.italic
                or prev.bold
                or prev.x > l.x + w * 0.05
                or gap > 14
                and len(proof) == 1
                or len(proof) == 1
                and len(prev.text) < 38
                and gap > 8
            )
            and len(text) > (20 if len(prev.text) < 38 else 40)
            and text[0].isupper()
        )
        if gap > (70 if not proof else 38 if title else 9 if terms else 17):
            break
        if (
            proof
            and not title
            and l.size
            and prev.size
            and abs(l.size - prev.size) > max(3.0, prev.size * 0.46)
            and (prev.block != l.block or terms)
        ):
            break
        if (
            _label(text)
            or _STOP.match(piece)
            and not (structured and subhead)
            or _NOISE.search(text[:115])
            or re.match(r"^\*?\s*recebido\s*\(", piece)
        ):
            break
        if _BROKEN.search(text[:15]) and re.search(r"([a-zA-Z])\1{4}", text[:15]):
            break
        if proof and _BROKEN.search(text) and prev.text.endswith("."):
            break
        if terms and proof and _term_break(prev, l):
            break
        if not terms and proof:
            if _separator(text) and (
                prev.text.endswith(".")
                and (l.block != prev.block or gap > 3)
                or text.count(" / ") >= 2
                and l.block != prev.block
            ):
                break
            if (
                not (title or structured and subhead)
                and l.block != prev.block
                and prev.text.endswith((".", "?", "!"))
                and (
                    l.size >= prev.size + 1.1
                    or l.bold
                    and not prev.bold
                    or gap > (17 if len(proof) < 3 else 12)
                )
            ):
                break
            if title:
                proof.clear()
        cut = _cut(text)
        if not cut:
            break
        proof.append(replace(l, text=cut))
        if len(proof) == 1 or l.end - l.x > origin.end - origin.x:
            origin = l
        if cut != text or len(proof) > (12 if terms else 145):
            break
    return proof


def _continuation(a, page, rows, lang):
    """Read a second column or page only when aligned with a visibly unfinished sentence."""
    if not rows:
        return []
    last = rows[-1]
    w, h = (a.pages[last.page - 1][k] for k in ("w", "h"))
    columns = []
    left = [l for l in rows if l.end < w * 0.55]
    if len(left) >= len(rows) * 0.65 and min(l.x for l in rows) < w * 0.25:
        right = [l for l in page(last.page) if l.x > max(row.end for row in left) and l.y < last.bottom + 6]
        for idx, marker in enumerate(right):
            if not _label(marker.text) or _label(marker.text)[:2] != (lang, "keywords") or not idx:
                continue
            first = idx - 1
            while (
                first
                and right[first].y - right[first - 1].bottom < 15
                and not _label(right[first - 1].text)
                and abs(last.size - right[first - 1].size) < 2
            ):
                first -= 1
            candidate = right[first:idx]
            if (
                candidate
                and candidate[-1].text.endswith(".")
                and marker.y - candidate[-1].bottom < 31
                and (
                    (not last.text.endswith(".") and candidate[0].text[:1].islower())
                    or _STRUCTURED.match(_fold(candidate[0].text))
                )
            ):
                scores = _languages(" ".join(r.text for r in candidate))
                if scores[lang] + 2 >= max(scores.values()) and not any(
                    _label(r.text) or _NOISE.search(r.text) or _STOP.match(_fold(r.text)) for r in candidate
                ):
                    return candidate
        columns.append([l for l in right if left[0].y - 12 < l.y])
    if last.text.endswith((".", "!", "?", ")", "]")):
        return []
    if last.page < a.count and last.y > h * 0.54:
        p = last.page + 1
        nh = a.pages[p - 1]["h"]
        columns.append([l for l in page(p) if 0.065 * nh <= l.y <= 0.84 * nh and not l.text.isdigit()])
    for column in columns:
        proof = []
        for index, l in enumerate(column):
            if not proof:
                if (
                    last.size
                    and abs(last.size - l.size) > 2
                    or _NOISE.search(l.text)
                    or len(l.text) <= 8
                    and not l.text.endswith(".")
                ):
                    continue
                if (
                    l.page != last.page
                    and index + 1 < len(column)
                    and column[index + 1].y - l.bottom > 16
                    and not l.text.endswith((".", "!", "?"))
                ):
                    continue
                if _label(l.text) or _STOP.match(_fold(l.text)):
                    break
                if l.text[:1].isupper() and not any(
                    _label(r.text) and _label(r.text)[:2] == (lang, "keywords") for r in column
                ):
                    continue
                if l.page == last.page and l.y > left[0].y + 12:
                    break
            elif abs(l.x - proof[0].x) > w * 0.13:
                continue
            elif (
                l.y - proof[-1].bottom > 17
                or _label(l.text)
                or _STOP.match(_fold(l.text))
                or _NOISE.search(l.text)
                or _separator(l.text)
                and proof[-1].text.endswith(".")
                or abs(last.size - l.size) > (4.5 if l.page == last.page else 2.3)
            ):
                break
            if proof and proof[-1].text.endswith(".") and l.y - proof[-1].bottom > 4:
                scores = _languages(l.text)
                if scores[lang] + 2 < max(scores.values()):
                    break
            proof.append(l)
            if len(proof) > 60:
                break
        if proof and (
            proof[-1].text.endswith((".", "!", "?", ")", "]"))
            or any(_label(r.text) and _label(r.text)[:2] == (lang, "keywords") for r in column)
        ):
            scores = _languages(" ".join(r.text for r in proof))
            if scores[lang] + 3 < max(scores.values()) * 0.7:
                continue
            return proof
    return []


def _following_terms(a, pages, rows):
    """Some bilingual French scientific journals separate terms with slashes."""
    last = rows[-1]
    w = a.pages[last.page - 1]["w"]
    items = []
    for row in pages(last.page):
        if row.y <= last.y + 2 or abs(row.x - last.x) > w * 0.19:
            continue
        prev = items[-1] if items else last
        if (
            row.y > prev.bottom + (32 if row.text.count(" = ") >= 2 and " / " in row.text else 24)
            or _label(row.text)
            or _STOP.match(_fold(row.text))
            or _NOISE.search(row.text)
            or len(row.text) > 200
        ):
            break
        if not items and not _separator(row.text):
            break
        if items and not _separator(row.text) and not items[-1].text.endswith(("/", "-", "–", ";", ",")):
            break
        items.append(row)
        if len(items) == 4:
            break
    terms = _terms(_join(a, items)) if items else []
    return (
        (terms, items)
        if (len(terms) >= 3 or len(terms) == 2 and all(" = " in t for t in terms))
        and all(len(t.split()) <= 8 and not re.search(r"\. [A-Z][a-z]", t) for t in terms)
        else None
    )


def _margin_terms(a, pages, head, rows):
    """An unlabelled vertical list under RÉSUMÉ can sit left of its paragraph."""
    w = a.pages[head.page - 1]["w"]
    if head.x > 0.2 * w or rows[0].x - head.end < 0.05 * w:
        return None
    items = []
    for l in pages(head.page):
        if (
            l.y > head.y + 5
            and l.y < rows[-1].bottom + (28 if items and items[-1].text.endswith((",", "-")) else 8)
            and l.end < rows[0].x
            and abs(l.x - head.x) < 0.035 * w
            and len(l.text) <= 50
        ):
            if _label(l.text) or _STOP.match(_fold(l.text)):
                break
            items.append(l)
    if not any(l.text.endswith((",", ";")) for l in items):
        return None
    terms = _terms(_join(a, items))
    return (terms, items) if len(terms) >= 2 and len(items) >= 2 else None


def _paired_terms(a, native, recognized):
    """A same-format list after the translated abstract can disambiguate noisy separators."""
    if a.language != "fr":
        return
    for code, other in (("fr", "en"), ("en", "fr")):
        target = code, "keywords"
        counterpart = native.get((other, "keywords")) or recognized.get((other, "keywords"))
        passage = native.get((code, "abstract"))
        if not passage or not counterpart or target in native or target in recognized:
            continue
        first, last = passage[1][0], passage[1][-1]
        for p in range(last.page, min(a.count, first.page + 1) + 1):
            page = _pdf_rows(a, p)
            for idx, row in enumerate(page):
                if p == last.page and row.y <= last.y + 2:
                    continue
                if row.text.startswith(("©", "* Correspondance", "*Correspondance")):
                    continue
                if _label(row.text) or _STOP.match(_fold(row.text)):
                    return
                if not 12 < len(row.text) < 180 or re.search(r"\d{4}|[,;.:?!] |^\d", row.text):
                    continue
                if row.page == counterpart[1][0].page and abs(row.y - counterpart[1][0].y) < 3:
                    continue
                previous = page[idx - 1] if idx else None
                if not previous or not previous.text.endswith((".", ")", "SAS")):
                    continue
                if not 3 < row.y - previous.bottom < 35 or abs(previous.x - row.x) > 36:
                    continue
                rows = [row]
                if (
                    row.text.endswith("-")
                    and idx + 1 < len(page)
                    and re.fullmatch(r"[a-z]{2,15}", page[idx + 1].text)
                ):
                    rows.append(page[idx + 1])
                text = _join(a, rows)
                # A detached dash overprinted in the PDF may survive in the OCR.
                if idx + 1 < len(page) and page[idx + 1].text == "-" and abs(page[idx + 1].y - row.y) < 6:
                    for l in a.ocr_lines(p):
                        if abs(l.y - row.y) <= 5:
                            fragment = re.split(r"(?<=[a-z])\s+(?=[A-Z])", l.text)[0]
                            if re.sub(r"\W", "", fragment) == re.sub(r"\W", "", text):
                                text = fragment
                                break
                parts = re.split(r"\s*/\s+|\s+/\s*|\s+[l1I]\s+|\s*[-—–]\s+", text)
                if (
                    not 3 <= len(parts) <= 14
                    or abs(len(parts) - len(counterpart[0])) > 2
                    or any(not re.search(r"[a-zA-ZÀ-ÿ]", t) or len(t.split()) > 8 for t in parts)
                ):
                    continue
                native[target] = (parts, rows)
                # The translated list also closes the passage. Keep the
                # continuation above it, never the neighbouring introduction.
                key = code, "abstract"
                if key in recognized:
                    bands = recognized[key][1]
                    clipped = [l for l in bands if l.page < p or l.page == p and l.y < row.y - 2]
                    text = _join(a, clipped)
                    if len(clipped) < len(bands) and text.endswith(".") and _valid(text, code):
                        recognized[key] = (text, clipped)
                extra = [l for l in page[:idx] if p != last.page or l.y > last.y + 2]
                if (
                    not extra
                    or extra[0].text.startswith(("©", "*"))
                    or not extra[-1].text.endswith((".", ")"))
                ):
                    return
                if p == last.page and extra[0].y > last.bottom + 37:
                    # When the text layer omits a displayed equation, the OCR
                    # can still read the formula and the remainder of the band.
                    extra = [l for l in a.ocr_lines(p) if last.bottom - 4 < l.y < row.y - 5]
                    if not extra or not extra[0].text.startswith("$$"):
                        return
                extension = _join(a, extra)
                scores = _languages(extension)
                if (
                    scores[code] >= max(6, max(scores.values()))
                    and _valid(extension, code)
                    and not any(l.size > 16 or _label(l.text) or _STOP.match(_fold(l.text)) for l in extra)
                ):
                    native[key] = (_join(a, passage[1] + extra), passage[1] + extra)
                return


def _split_languages(rows):
    """OpenEdition groups several translations under one RÉSUMÉS heading."""
    groups = [[]]
    for l in rows:
        if groups[-1]:
            prev = groups[-1][-1]
            if (
                (prev.block != l.block or l.page != prev.page or l.y - prev.bottom > 6)
                and prev.text.endswith((".", "?", "!", "»"))
                and (l.y - prev.bottom > 3 or l.page != prev.page or len(l.text) > 160)
            ):
                groups.append([])
        groups[-1].append(l)
    result = {}
    code = None
    for group in groups:
        scores = _languages(" ".join(l.text for l in group))
        language = max(scores, key=scores.get)
        if not code or scores[language] >= max(4, scores[code] * 1.6):
            code = language
        result.setdefault(code, []).extend(group)
    return result


def _heads(page):
    for l in page:
        if tag := _label(l.text):
            yield l, tag
        for m in _FUSED.finditer(l.text):
            if m.start() == 0 or l.block >= 0 and m.start() < 3:
                continue
            text = l.text[m.start() :]
            if tag := _label(text):
                yield replace(l, text=text), tag


def _isolated_lead(a, pages, head, terms, code):
    """A keyword box can sit beside an otherwise unmarked italic lead."""
    p = head.page
    rows = pages(p)
    width = a.pages[p - 1]["w"]
    groups = {}
    for l in rows:
        groups.setdefault(l.block, []).append(l)
    for body in groups.values():
        start, end = body[0], body[-1]
        if (
            len(body) < 4
            or not all(l.italic for l in body)
            or not end.text.endswith(".")
            or not start.text[:1].isupper()
        ):
            continue
        beside = (
            start.y - 12 < head.y < end.bottom
            and head.x > width * 0.62
            and end.end < head.x
            and any(l.end > width * 0.55 for l in body)
        )
        before = (
            0 < head.y - end.bottom < 38
            and abs(head.x - start.x) < 5
            and any(l.text.startswith("©") and end.y < l.y < head.y for l in rows)
        )
        following = (
            code == "en"
            and head.x > width * 0.60
            and terms
            and 0 <= start.y - terms[-1].bottom <= 30
            and abs(start.x - head.x) < 5
            and any(
                _fold(l.text) == "abstract" and abs(l.x - head.x) < 5 and 0 < head.y - l.y < 42 for l in rows
            )
        )
        text = _join(a, body)
        if (
            (beside or before or following)
            and _valid(text, code)
            and _languages(text)[code] >= 10
            and not any(_label(l.text) for l in body)
        ):
            return text, body
    if code == "fr":
        begin = next((l for l in rows if _fold(l.text) == "abstracts" and l.y < head.y), None)
        if begin and (
            index := next(
                (l for l in rows if _fold(l.text) == "index" and begin.y < l.y < head.y),
                None,
            )
        ):
            body = [l for l in rows if begin.y < l.y < index.y and abs(l.x - begin.x) < 6]
            text = _join(a, body)
            if (
                text.endswith(".")
                and _valid(text, code)
                and _languages(text)[code] >= 12
                and not _valid(text, "en")
            ):
                return text, body
    return None


def _before_keywords(a, pages, head, lang):
    """Read only a contiguous, typographically coherent paragraph boxed by a term label."""
    page = pages(head.page)
    w = a.pages[head.page - 1]["w"]
    rows = []
    for row in reversed(page):
        if row.y >= head.y - 2 or row.end < head.x - 3 or row.x > head.end + 5:
            continue
        prev = rows[-1] if rows else head
        if rows and abs(row.x - rows[0].x) > w * 0.14:
            continue
        gap = prev.y - row.bottom
        if gap > (14 if rows else 55) or gap < -max(6, prev.size * 0.6):
            break
        if _label(row.text) or _STOP.match(_fold(row.text)) or _NOISE.search(row.text):
            break
        if rows and (
            abs(row.size - rows[0].size) > 1.3
            or prev.italic
            and not row.italic
            and row.block != prev.block
            or row.bold
            and not prev.bold
            or row.text.isupper()
            and len(row.text) < 130
        ):
            break
        if not rows and (len(row.text) > 6500 or not row.text.endswith((".", "?", "!", ")", "»", "”"))):
            break
        if len(row.text) < 7 and row.text.isdigit():
            break
        rows.append(row)
    if not rows:
        return None
    rows.reverse()
    if (
        len(rows) > 1
        and rows[0].italic
        and rows[0].block != rows[1].block
        and not rows[1].italic
        and len(rows[0].text) < 72
        and rows[0].text[0].isupper()
        and rows[1].text[0].isupper()
        and not rows[0].text.endswith((".", "?", "!", ":"))
    ):
        rows.pop(0)
    text = _join(a, rows)
    if lang == "en" and re.match(r"^\d+\s+[A-Z ]{12,}\.\s+[A-Z][a-z]", text):
        rows[0] = replace(rows[0], text=re.sub(r"^\d+\s+[A-Z ]{12,}\.\s+", "", rows[0].text))
        text = _join(a, rows)
    if not (130 <= len(text) <= 6400 and _valid(text, lang)):
        return None
    scores = _languages(text)
    if (
        scores[lang] < 5
        or scores[lang] < max(scores.values())
        or not re.match(r"^[\"'“«(–—*]*[A-ZÀ-Þ]", text)
    ):
        return None
    if (
        re.search(
            r"(?i)\b(?:disciplinas de|escola [\w\s]+ de medicina|universidade federal d\w+)",
            text,
        )
        and len(text) < 300
    ):
        return None
    if re.match(
        r"(?i)(?:\d|(?:rev(?:ista)?|vol|n[oº])\.?\s|universi\w+ |sum[aá]rio:|bibliogr|copyright|"
        r"(?:conclus[oõ]es|eletrocardiograma|resultados|conclusions?)\s*:|diante do exposto)",
        text,
    ):
        return None
    if lang == "en" and len(rows[0].text.split()) >= 5 and rows[0].text.isupper():
        rows.pop(0)
        text = _join(a, rows)
        if not _valid(text, lang):
            return None
    return text, rows


def _parallel_abstract(a, pages, head, terms, lang):
    """Some multilingual end pages print titles, terms, then parallel abstracts."""
    if not terms or terms[-1].page != head.page or head.page < a.count - 1:
        return None
    w = a.pages[head.page - 1]["w"]
    page = pages(head.page)
    if not any(
        abs(l.y - head.y) <= 5
        and abs(l.x - head.x) > 0.2 * w
        and (t := _label(l.text))
        and t[1] == "keywords"
        and t[0] != lang
        for l in page
    ):
        return None
    start = next(
        (l for l in page if l.y > terms[-1].bottom and abs(l.x - head.x) <= 0.04 * w),
        None,
    )
    if not start or start.y > terms[-1].bottom + 31:
        return None
    rows = _band(a, pages, start, (lang, "abstract", start.text))
    text = _join(a, rows)
    if len(text) >= 170 and _valid(text, lang) and not _STOP.match(_fold(text[:45])):
        return text, rows
    return None


def _lead_paragraphs(a, p, page):
    """Keep aligned paragraphs together across line-level PDF blocks and page breaks."""
    rows = page(p)
    width, height = [a.pages[p - 1][k] for k in ("w", "h")]
    groups = []
    for right in (False, True):
        group = []
        for row in rows:
            if (
                (row.x > 0.46 * width) != right
                or row.text.isdigit()
                or len(row.text) < 3
                or row.text.startswith("©")
            ):
                continue
            if (
                row.y < 0.055 * height
                or row.y > 0.96 * height
                or _label(row.text)
                or _STOP.match(_fold(row.text))
                or _NOISE.search(row.text)
                or re.match(r"^[*†‡]|^[A-Z ]{7,}$|^3 [A-Z]\w+$", row.text)
            ):
                group = []
                continue
            if group:
                prev = group[-1]
                gap = row.y - prev.bottom
                if (
                    gap > max(17, 1.6 * prev.size)
                    or gap < -8
                    or abs(row.x - prev.x) > 0.09 * width
                    or abs(row.size - prev.size) > 1.5
                    or gap > 4
                    and prev.text.endswith((".", "?", "!", "]"))
                    and row.text[:1].isupper()
                    and (gap > prev.size * 0.88 or abs(row.x - prev.x) > 8)
                    or prev.bold != row.bold
                    and (len(group) == 1 or prev.text.endswith("."))
                    or re.match(r"^(?:This (?:article|paper)|Cet article|The present)", row.text)
                    and prev.text.endswith("?")
                    or re.match(r"^[A-Z ]{6,}\.\s*[-—]", row.text)
                ):
                    group = []
            if not group:
                groups.append(group)
            group.append(row)
    result = []
    for body in groups:
        if len(body) < 3:
            continue
        # A separate translated title sometimes precedes the smaller italic text.
        translated_title = bool(re.match(r"^[A-Z ]{6,}\.\s*[-—]", body[0].text))
        if translated_title:
            italics = next((i for i, l in enumerate(body[:3]) if l.italic), None)
            if italics:
                body = body[italics:]
            else:
                for i, l in enumerate(body[:3]):
                    boundary = re.search(r"(?<=[a-z0-9A-Z)]\.)\s+(?=[A-Z][a-z])", l.text)
                    if boundary:
                        body = [
                            replace(l, text=l.text[boundary.end() :]),
                            *body[i + 1 :],
                        ]
                        break
        if not body[0].text[:1].isupper() or body[0].text.isupper():
            continue
        text = _join(a, body)
        scores = _languages(text)
        code = max(scores, key=scores.get)
        if (
            code not in (a.language, "en")
            or scores[code] < (5 if translated_title else 7)
            or scores[code] < max(3 * scores["en" if code == a.language else a.language], scores["es"])
            or not (120 if translated_title else 155) <= len(text) <= 3800
            or not _valid(text, code)
            or re.search(r"\b(?:pp?\.\s*\d+[-–]\d+|HAL is a|L.archive ouverte|et al\.)", text)
        ):
            continue
        if not text.endswith((".", "!", "?", "]")) and p < a.count and body[-1].y > height * 0.69:
            extra = []
            for line in page(p + 1):
                if line.y < 0.08 * a.pages[p]["h"] and len(line.text) < 90:
                    continue
                if _label(line.text) or _STOP.match(_fold(line.text)):
                    tail = _join(a, extra)
                    if tail.endswith(".") and _valid(tail, code) and line.y - extra[-1].bottom < 55:
                        body = body + extra
                        text = _join(a, body)
                    break
                if (
                    abs(line.x - body[-1].x) > width * 0.10
                    or line.y > height * 0.5
                    or abs(line.size - body[-1].size) > 1.3
                ):
                    break
                extra.append(line)
        if not text.endswith((".", "!", "?", "]")) and not (translated_title and body[-1].italic):
            continue
        if result:
            prior, _, lines = result[-1]
            if (
                prior == code
                and lines[-1].page == p
                and 0 < body[0].y - lines[-1].bottom < 20
                and abs(body[0].x - lines[-1].x) < 5
                and body[0].size == lines[-1].size
            ):
                result.pop()
                body = lines + body
                text = _join(a, body)
        result.append((code, text, body))
    return result


def _side_lists(rows, english):
    """Require matching vertical term lists above and below the translated sidebar."""
    lists = []
    for before in (True, False):
        side = [
            l
            for l in rows
            if abs(l.x - english[0].x) < 4
            and (l.y < english[0].y if before else l.y > english[-1].y)
            and re.fullmatch(r"3 [A-ZÀ-Þ][\w'-]+", l.text)
        ]
        if not 3 <= len(side) <= 12:
            return {}
        lists.append(([l.text[2:] for l in side], side))
    if len(lists[0][0]) != len(lists[1][0]):
        return {}
    return {("fr", "keywords"): lists[0], ("en", "keywords"): lists[1]}


def _bilingual(a, heads):
    """Recover both unmarked abstracts, avoiding bilingual body text and references."""
    first = getattr(a, "article_start", a.start)
    both_terms = all((lang, "keywords") in heads for lang in (a.language, "en"))
    pages = set(range(first, min(first + 2, a.count) + 1))
    if both_terms:
        pages.update((a.count - 1, a.count))
    cache = {}

    def page(p):
        if p not in cache:
            cache[p] = _pdf_rows(a, p)
        return cache[p]

    for p in sorted(pages):
        if p < first:
            continue
        source = " ".join(l[-1] for l in a.pages[p - 1]["lines"])
        if "To cite this version" in source or "HAL is a multi" in source:
            continue
        words = _languages(source)
        if min(words["en"], words[a.language]) < 7:
            continue
        candidates = _lead_paragraphs(a, p, page)
        for i, (lang, text, body) in enumerate(candidates):
            for code, other, rows in candidates[i + 1 :]:
                if (
                    lang == code
                    or not 0.46 < len(text) / len(other) < 2.15
                    or abs(body[0].size - rows[0].size) > 1.5
                    or body[-1].page != p
                    or lang == "en"
                    and not both_terms
                ):
                    continue
                gap = rows[0].y - body[-1].bottom
                terms = {}
                if max(l.end for l in body) < min(l.x for l in rows) and a.language == "fr":
                    terms = _side_lists(page(p), rows)
                if not terms:
                    if (
                        abs(body[0].x - rows[0].x) >= 58
                        or not -3 < gap < 144
                        or any(
                            l.y > body[-1].bottom + 1
                            and l.y < rows[0].y - 2
                            and abs(l.x - body[0].x) <= 28
                            and len(l.text) > 105
                            and not _label(l.text)
                            for l in page(p)
                        )
                    ):
                        continue
                    if re.search(
                        r"(?i)(?:(?:p|vol)\.?\s*\d+|\d+)\s*[:,]\s*\d+[-–]\d+\.?$|;\s*(?:19|20)\d{2}\.$",
                        text + " " + other,
                    ):
                        continue
                return {
                    (lang, "abstract"): (text, body),
                    (code, "abstract"): (other, rows),
                    **terms,
                }
    return {}


_FRACTION = re.compile(r"([A-Z][a-z]?)_\{(\d{1,2}/\d{1,2})\}")
_FORMULA = re.compile(r"(?:[A-Z][a-z]?_\{\d{1,2}/\d{1,2}\}){3,}[A-Z][a-z]?_(?:\{\d{1,2}\}|\d)(?!\d)")
_SUBSCRIPTS = str.maketrans("0123456789/", "₀₁₂₃₄₅₆₇₈₉⁄")


def _verified_formula(a, paired):
    """Restore flattened fractions only from a matching translation AND an independent body block."""
    original = paired.get((a.language, "abstract"))
    english = paired.get(("en", "abstract"))
    if not (original and english):
        return
    page = original[1][0].page
    readings = {}
    for key, (_, band) in paired.items():
        if key[1] != "abstract":
            continue
        first = band[0]
        if first.page != page or first.block < 0 or any(l.block != first.block for l in band):
            return
        # Recover whole lines in the same block. A raised ion charge can split
        # the translated sentence into overlapping fragments in the text layer.
        lines = [l for l in a.lines(page) if l.block == first.block]
        if not lines or lines[0].text != first.text or lines[-1].text != band[-1].text:
            return
        text = _join(a, lines)
        hit = re.search(r"\bformul[ae]\s+(.{5,65}?)\s+(?=\()", text)
        if not hit or _FRACTION.search(text) or not _valid(text, key[0]):
            return
        readings[key] = text, lines, hit

    def compact(text):
        return re.sub(r"\\mathrm\{([A-Za-z]+)\}", r"\1", re.sub(r"\s+", "", text))

    def canonical(token):
        return token.replace("_{", "_").replace("}", "")

    def block(band, label):
        prefix = re.sub(r"\W", "", band[0].text)[:22]
        hits = [
            (l, compact(l.text))
            for l in a.ocr_lines(page)
            if abs(l.y - band[0].y) < 15
            and re.sub(r"\W", "", l.text).startswith(prefix)
            and label in compact(l.text)
        ]
        if len(hits) == 1:
            return hits[0]

    local = block(original[1], "formule")
    translation = block(english[1], "formula")
    if not local or not translation:
        return
    match = _FORMULA.match(translation[1].split("formula", 1)[1])
    if not match:
        return
    token = match[0]
    parts = _FRACTION.findall(token)
    fractions = [pair[1] for pair in parts]
    if re.findall(r"_\{(\d+/\d+)\}", local[1].split("formule", 1)[1]) != fractions:
        return
    if any(int(s.split("/")[1]) == 0 for s in fractions):
        return
    stem = "".join(name + n.replace("/", "1") for name, n in parts[:2])
    if any(not hit[1].startswith(stem) for _, _, hit in readings.values()):
        return
    if any(name not in readings[a.language, "abstract"][2][1] for name, _ in parts):
        return
    support = [
        l
        for l in a.ocr_lines(page)
        if l.y > english[1][-1].bottom + 5
        and any(canonical(m[0]) == canonical(token) for m in _FORMULA.finditer(compact(l.text)))
    ]
    if not support:
        return
    restored = canonical(token).replace("_", "").translate(_SUBSCRIPTS)
    result = dict(paired)
    for key, (text, lines, hit) in readings.items():
        corrected = text[: hit.start(1)] + restored + text[hit.end(1) :]
        result[key] = corrected, lines
    proof = {
        "value": restored,
        "translation": a.location([translation[0]]),
        "source": a.location([local[0]]),
        "body": a.location([support[0]]),
        "formula": token,
    }
    return result, proof


def _preamble(a, pages, first):
    """An isolated lead between the byline and a printed introduction heading."""
    for p in range(first, min(a.count, first + 2) + 1):
        rows = pages(p)
        for index, l in enumerate(rows):
            if index < 4 or not re.fullmatch(
                r"(?:[i1][.\s–—-]*)?intro(?:ducao|duction)[:.]?",
                re.sub(r"\s+", "", _fold(l.text)),
            ):
                continue
            prev = rows[index - 1]
            if prev.y < a.pages[p - 1]["h"] * 0.23 or not prev.text.endswith("."):
                continue
            paragraph = [x for x in rows[:index] if x.block == prev.block]
            if len(paragraph) < 3 or len(paragraph) > 35:
                continue
            text = _join(a, paragraph)
            if not (160 <= len(text) <= 2550 and _valid(text, a.language)):
                continue
            if not re.match(
                r"(?i)(?:(?:n?este|o|um) (?:artig[ao]|texto|estudo|trabalho|ensaio)|"
                r"(?:cet|le present) article|dans (?:le present|cet) article|cette etude)",
                _fold(text),
            ):
                continue
            if not any(x.size >= prev.size + 2 for x in rows[:index] if x.y < paragraph[0].y):
                continue
            return text, paragraph
    return None


def _ocr_leads(a, page, values):
    """Recover a merged lead or bilingual pair immediately before a shared term list."""
    for index, l in enumerate(page):
        if not (m := _FUSED.search(l.text)):
            continue
        tag = _label(l.text[m.start() :])
        if not tag or tag[0] != a.language:
            continue
        lang, kind, _ = tag
        prior = l.text[: m.start()].strip(" •*#")
        if kind == "keywords":
            if not prior and index:
                prev = page[index - 1]
                if l.y > prev.bottom + 65 or len(prev.text) < 170:
                    continue
                prior, l = prev.text, prev
                if index > 1:
                    penult = page[index - 2]
                    if 180 <= len(penult.text) <= 4000 and l.y - penult.bottom < 40:
                        left, right = _languages(penult.text), _languages(prior)
                        if (
                            left[lang] >= max(8, left["en"] * 2)
                            and right["en"] > max(8, right[lang] * 2)
                            and _valid(penult.text, lang)
                            and _valid(prior, "en")
                            and not _label(penult.text)
                            and not _label(prior)
                            and penult.text.endswith(".")
                        ):
                            values.setdefault((lang, "abstract"), (penult.text, [penult]))
                            values.setdefault(("en", "abstract"), (prior, [l]))
                        if prior.startswith("...") and penult.text.endswith("..."):
                            prior = penult.text + " " + prior
        elif (
            kind == "abstract"
            and a.language == "fr"
            and l.text.endswith("Résumé")
            and "##" in l.text
            and index + 1 < len(page)
            and _label(page[index + 1].text)
            and _label(page[index + 1].text)[:2] == (lang, "keywords")
        ):
            # Reading order in certain OCR blocks puts the title and author
            # around the body, followed by the heading itself.
            left = re.search(r"\b(?:Cet article |L['’]article |Cette étude )", prior)
            if not left:
                continue
            prior = re.sub(
                r"(?<=\.)\s+[A-ZÀ-Þ][a-zà-ÿ-]+\s+[A-ZÀ-Þ -]{3,}$",
                "",
                prior[left.start() :],
            )
        else:
            continue
        if (
            175 <= len(prior) <= 4500
            and prior.endswith((".", "!", "?"))
            and prior[0].isupper()
            and not _label(prior)
            and not _STOP.match(_fold(prior[:60]))
            and _valid(prior, lang)
            and not re.search(
                r"(?i)(?:tél\.|universidade|departamento|[;|]?\s*(?:http|www|doi)|\d{5}-\d{3})",
                prior,
            )
            and _languages(prior)[lang] >= 10
        ):
            values.setdefault((lang, "abstract"), (prior, [replace(l, text=prior)]))


def _separate_tail(text, rows, lang):
    """A compact unmarked term list may be printed at the end of the paragraph."""
    boundary = None
    for m in re.finditer(r"(?<=[.!?])\s+(?=\S)", text):
        if 14 <= len(text) - m.end() <= 245:
            tail = text[m.end() :]
            if (not tail.endswith((".", "!", "?")) or tail.count(";") >= 2 and len(tail) < 85) and (
                _separator(tail) or tail.count(" 1 ") >= 3
            ):
                items = _terms(tail.replace(" 1 ", " / "))
                if 2 <= len(items) <= 14 and max(len(t.split()) for t in items) <= 8:
                    boundary = m, items
    if boundary and _valid(text[: boundary[0].start()], lang):
        m, items = boundary
        tail = [rows[-1]]
        while len(tail) < len(rows) and len(" ".join(x.text for x in tail)) < len(text) - m.end() - 1:
            tail.insert(0, rows[-len(tail) - 1])
        return text[: m.start()], (items, tail)
    return text, None


def _local_terms(terms, lang):
    """Only override an English rubric with several independent local-language signals."""
    text = " ".join(terms).lower()
    if _languages(text)["en"] or re.search(r"\b\w+(?:ing|ness|ship|ment|tion|ments|tions)\b", text):
        return False
    if lang == "pt":
        morphology = re.findall(
            r"\b\w+(?:ções|ção|ários?|árias?|ais|eiros?|amentos?|imentos?|ências?|agens)\b",
            text,
        )
        support = re.findall(r"\b(?:de|do|da|dos|das|em|no|na|para|e)\b", text)
    else:
        morphology = re.findall(r"\b\w*(?:[èéêàçùâûîôïœ]\w*|iques?|ales?|elles?|eaux)\b", text)
        support = re.findall(r"\b(?:de|au|du|des|en|dans|sur|et|le|la|les)\b", text)
    return len(morphology) >= 2 and (bool(support) or len(morphology) >= 3)


def _without_credit(a, rows, code):
    """Exclude the self-citation and address sometimes printed between ABSTRACT and the text."""
    if not rows or not re.search(r"(?:\b[A-Z]\.){2}", rows[0].text):
        return rows
    for index, row in enumerate(rows[:5]):
        if index and re.match(r"^(?:Background|Objective|Purpose):\s", row.text):
            return rows[index:]
        if re.search(r"(?i)\bp\.\s*\d+[-–]\d+,\s*(?:19|20)\d{2}\.$", row.text):
            rest = rows[index + 1 :]
            if rest and _valid(_join(a, rest), code):
                return rest
    if code == "en" and re.search(r"(?i)\b(?:faculdade|universidade)\b", _join(a, rows)):
        page = _pdf_rows(a, rows[0].page)
        after = [l for l in page if l.y > rows[-1].y and abs(l.x - rows[0].x) < 30]
        if after and re.search(r"(?i)e-?mail:|\S@\w", after[0].text):
            stop = next(
                (
                    i
                    for i, l in enumerate(after)
                    if _label(l.text) and _label(l.text)[:2] == ("en", "keywords")
                ),
                None,
            )
            body = after[1:stop]
            if stop and body and body[-1].text.endswith(".") and _valid(_join(a, body), "en"):
                return body
    return rows


def _english_boundary(a, rows, local):
    """A translated abstract can resume after small-print notes or the running journal title."""
    if not rows:
        return rows
    for i, row in enumerate(rows[1:], 1):
        prev = rows[i - 1]
        boundary = row.page != prev.page or row.block != prev.block
        if not boundary:
            continue
        footer = re.match(
            r"(?i)^(?:\*?\s*(?:doutorand[ao]\b|faculdade de |[1-9]\s*escola )|"
            r"\d+[.]?\s+(?:ce travail|la num[ée]rotation)\b|"
            r".{2,38}, v\.\s*\d+, n\.\s*\d+|[A-ZÀ-Þ]+,\s*(?:[A-Z]\.)+\s*et al\.$)",
            row.text,
        )
        if not footer and not prev.text.endswith((".", "!", "?", ")")):
            continue
        if not footer and row.page == prev.page and row.y - prev.bottom < 4:
            continue
        prefix = _join(a, rows[:i])
        if len(prefix) < 140 or not _valid(prefix, "en") or _languages(prefix)["en"] < 9:
            continue
        if not footer:
            sample = _join(a, rows[i : i + 9])[:420]
            score = _languages(sample)
            if score[local] >= max(6, score["en"] * 2 + 2) or re.match(
                r"^[A-ZÀ-Þ -]+ [A-Z]\., [A-ZÀ-Þ -]+ [A-Z]\., (?:19|20)\d{2}\.", sample
            ):
                return rows[:i]
            continue
        if prev.page < a.count:
            p = prev.page + 1
            next_rows = _pdf_rows(a, p)
            for end, marker in enumerate(next_rows):
                label = _label(marker.text)
                if not label or marker.y > a.pages[p - 1]["h"] * 0.48:
                    continue
                if label[:2] not in (("en", "keywords"), ("es", "abstract")):
                    break
                start = end
                while start:
                    line = next_rows[start - 1]
                    if (
                        next_rows[start].y - line.bottom > (49 if end == start else 21)
                        or abs(line.size - prev.size) > 1.4
                        or line.text.isdigit()
                        or _label(line.text)
                        or _NOISE.search(line.text)
                    ):
                        break
                    start -= 1
                body = next_rows[start:end]
                tail = _join(a, body)
                if (
                    tail.endswith(".")
                    and _valid(tail, "en")
                    and _languages(tail)["en"] >= 5
                    and not re.search(r"(?i)\bet al\.", tail)
                ):
                    return rows[:i] + body
                break
        return rows[:i]
    return rows


def _find(a, ocr=False):
    values = {}
    hits = {}
    labeled = set()
    cache = {}

    def page(p):
        if p not in cache:
            if ocr:
                cache[p] = [replace(l, text=_clean(l.text)) for l in a.ocr_lines(p)]
            else:
                cache[p] = _pdf_rows(a, p)
        return cache[p]

    first = getattr(a, "article_start", a.start)
    for p in range(first, a.count + 1):
        if (
            not ocr
            and p > first + 3
            and p < a.count - 2
            and not re.search(
                r"(?i)résum|resum|abstract|summary|palavra|descritor|unitermo|mots?|key[\s-]*words?|index terms",
                " ".join(r[-1] for r in a.pages[p - 1]["lines"]),
            )
        ):
            continue
        for l, tag in _heads(page(p)):
            lang, kind, _rest = tag
            if lang not in (a.language, "en", "es"):
                continue
            k = (lang, kind)
            hits.setdefault(k, []).append(l)
            if not ocr and re.fullmatch(r"(?i)Resumo\s*/\s*Summary", l.text):
                w = a.pages[p - 1]["w"]
                for code, x in [("pt", 0.07), ("en", 0.52)]:
                    head = replace(l, x=w * x, end=w * (x + 0.38))
                    rows = _band(a, page, head, (code, kind, ""))
                    text = _join(a, rows)
                    if _valid(text, code):
                        values.setdefault((code, kind), (text, rows))
                continue
            rows = _band(a, page, l, tag)
            if not rows and p < a.count and l.y >= a.pages[p - 1]["h"] * 0.82:
                for start in page(p + 1):
                    h = a.pages[p]["h"]
                    if not (0.065 * h < start.y < 0.23 * h) or len(start.text) < 19:
                        continue
                    if _label(start.text) or _NOISE.search(start.text):
                        break
                    rows = _band(a, page, start, (lang, kind, start.text))
                    break
            if not rows:
                continue
            if kind == "abstract":
                if lang == "en" and a.language == "pt" and _fold(l.text) == "summary":
                    local = _join(a, rows)
                    if (
                        re.search(
                            r"(?i)(?:justificativas? e objetivos|m[ée]todos|resultados)\s*:",
                            local,
                        )
                        and _valid(local, "pt")
                        and not _valid(local, "en")
                        and any(_label(r.text) and _label(r.text)[:2] == ("pt", "keywords") for r in page(p))
                    ):
                        lang, k = "pt", ("pt", kind)
                rows.extend(_continuation(a, page, rows, lang))
                if not ocr:
                    rows = _without_credit(a, rows, lang)
                if lang == "en":
                    rows = _english_boundary(a, rows, a.language)
                if (
                    a.language == "fr"
                    and rows[0].text.startswith("2014 ")
                    and sum(r.text.count("2014 ") for r in page(p)) >= 2
                ):
                    rows[0] = replace(rows[0], text=rows[0].text[5:])
                if a.language == "fr" and _fold(l.text) in (
                    "resumes",
                    "resume et abstract",
                    "resume",
                ):
                    groups = _split_languages(rows)
                    if len(groups) > 1:
                        for code, group in groups.items():
                            text = _join(a, group)
                            if _valid(text, code):
                                values.setdefault((code, kind), (text, group))
                        continue
            s = _join(a, rows)
            if kind == "keywords":
                fused = _FUSED.search(s)
                if fused:
                    s = s[: fused.start()]
                value = _terms(s)
                if len(value) <= 1 and len(rows) >= 2 and all(_rubric(r) for r in rows):
                    value = _terms("; ".join(r.text for r in rows))
                if not value:
                    continue
                if lang == "en" and _local_terms(value, a.language):
                    key = (a.language, kind)
                    already = values.get(key)
                    if not already or " ".join(value) == " ".join(already[0]).replace(",", ""):
                        k = key
                        hits.setdefault(k, []).append(l)
            else:
                s = re.sub(r"(?:\s*\[(?:#|[A-Z])\])+$", "", s)
                s, trailing = _separate_tail(s, rows, lang)
                if not _valid(s, lang):
                    if lang == "fr" and _valid(s, "en"):
                        scores = _languages(s)
                        if scores["en"] > max(7, 3 * scores["fr"]):
                            values.setdefault(("en", kind), (s, rows))
                    continue
                value = s
                if terms := (
                    trailing
                    or _following_terms(a, page, rows)
                    or a.language == "fr"
                    and _margin_terms(a, page, l, rows)
                ):
                    values.setdefault((lang, "keywords"), terms)
            if kind == "keywords" and k not in labeled:
                values[k] = value, rows
                labeled.add(k)
            elif (
                k == ("en", "abstract")
                and k in values
                and len(values[k][0]) < 140
                and len(value) > 2 * len(values[k][0])
                and values[k][1][-1].page == l.page
                and values[k][1][-1].bottom <= l.y
            ):
                values[k] = value, rows
            else:
                values.setdefault(k, (value, rows))
        if ocr and a.language == "fr" and ("fr", "abstract") not in values:
            _ocr_leads(a, page(p), values)
    for (lang, kind), heads in hits.items():
        if kind != "keywords" or (lang, "abstract") in values:
            continue
        for head in heads:
            if not ocr and (lang, kind) in values:
                lead = _isolated_lead(a, page, head, values[lang, kind][1], lang)
                if lead:
                    values[lang, "abstract"] = lead
                    break
            if prior := _before_keywords(a, page, head, lang):
                values[lang, "abstract"] = prior
                break
            if (lang, kind) in values and (
                parallel := _parallel_abstract(a, page, head, values[lang, kind][1], lang)
            ):
                values[lang, "abstract"] = parallel
                break
    if not ocr and (a.language, "abstract") not in values and (preamble := _preamble(a, page, first)):
        values[a.language, "abstract"] = preamble
    return values, hits


def _choose(pdf, ocr, kind, lang):
    """Use the second reading to repair a cropped column or a damaged text layer."""
    if not pdf:
        return ocr
    if not ocr:
        return pdf
    text, _ = pdf
    other, _ = ocr
    if kind == "keywords":
        if (
            " ".join(other).startswith(" ".join(text) + " ")
            and len(other) <= len(text) + 2
            and len(" ".join(other)) < 220
            and re.search(r"(?i)\b(?:of|de|da|do|for|and|the)$", text[-1])
        ):
            return ocr
        if (
            " ".join(text).count('"') >= 5
            or re.search(r"[a-z]{4}\.[a-z]\b", " ".join(text))
            or len(text) == 1
            and 2 <= len(other) <= 12
            or len(text) <= 2
            and 3 <= len(other) <= 10
            and len(" ".join(text)) < len(" ".join(other)) * 0.6
        ):
            return ocr
        if len(text) > 10 and 2 <= len(other) <= 8:
            return ocr
        return pdf
    ends = (".", "!", "?", "»", ")", "]")
    if lang == "en" and len(other) > 180 and other.endswith(ends) and _fold(text[:39]) == _fold(other[:39]):
        tail = _languages(text[-230:])
        if _languages(other[-230:])["en"] > 7 and (
            max(tail["fr"], tail["pt"]) > max(7, 2 * tail["en"])
            or re.search(r"(?:19|20)\d{2}\s+[-—].+\d+\)?\s*:\s*\d+[-–]\d+\.?$", text[-380:])
        ):
            return ocr
    if text.endswith(ends) and not other.endswith(ends) and len(text) >= len(other) * 0.65:
        return pdf
    if (
        len(other) >= 190
        and len(text) < 145
        or len(other) >= 180
        and not text.endswith(ends)
        and other.endswith(ends)
        and len(other) >= 0.53 * len(text)
        and len(other) <= 3400
        and max(_languages(other).values()) == _languages(other)[lang]
        or len(other) >= len(text) * 1.12
        and not text.endswith((".", "!", "?", "»", ")", "]"))
        and other.endswith((".", "!", "?", "»", ")", "]"))
        and len(other) <= 3700
        or len(other) > 0.75 * len(text)
        and len(other) < 1.3 * len(text)
        and (len(re.findall(r"[¸˜´�]|\b(?:fi|fl)\s", text)) > 2 or text.count('"') >= 14)
    ):
        return ocr
    return pdf


def _repair_column(a, match, lang):
    """Find an independent, complete reading of a cropped paragraph beside a sidebar."""
    text, rows = match
    if text.endswith((".", "!", "?", ")", "]", "»")) or rows[0].block < 0 or len(text) < 100:
        return match
    prefix = re.sub(r"\W", "", _fold(text))[:48]
    for row in a.ocr_lines(rows[0].page):
        other = _clean(row.text)
        if (
            not len(text) * 1.15 < len(other) <= 4550
            or not other.endswith(".")
            or _FUSED.search(other)
            or not re.sub(r"\W", "", _fold(other)).startswith(prefix)
        ):
            continue
        scores = _languages(other[-320:])
        if _valid(other, lang) and scores[lang] >= max(scores.values()):
            return other, [replace(row, text=other)]
    return match


def _source_language(a, keys):
    if (
        a.language == "pt"
        and ("es", "abstract") in keys
        and not any(("pt", k) in keys for k in ("abstract", "keywords"))
    ):
        scores = _languages(a.full[:12000])
        if scores["es"] > max(25, scores["pt"] * 1.4, scores["en"] * 1.25):
            return "es"
    return a.language


def _can_check(a):
    # A repository citation sheet by itself cannot establish a publication's omissions.
    first = getattr(a, "article_start", a.start)
    if re.search(r"(?i)(?:HAL Id|To cite this version)\s*:", " ".join(l.text for l in a.first)):
        first = max(first, 2)
    if first > a.count:
        return False
    front = " ".join(r[-1] for p in a.pages[first - 1 : first + 2] for r in p["lines"])[:8000]
    if len(front) < 380 or _BROKEN.search(front) or max(_languages(front).values()) < 7:
        front += " ".join(l.text for p in range(first, min(first + 2, a.count) + 1) for l in a.ocr_lines(p))[
            :8000
        ]
    return len(re.findall(r"[a-zà-ÿ]", front.lower())) >= 135 and max(_languages(front).values()) >= 7


def _issue_summaries(a, pages):
    """Match a collected abstracts section to the citation printed in this same PDF."""
    cover = _pdf_rows(a, 1)
    mark = next(
        (i for i, l in enumerate(cover) if re.match(r"(?i)to cite this version", l.text)),
        None,
    )
    if not mark or mark + 1 >= len(cover):
        return {}
    citation = _fold(cover[mark + 1].text)
    byline = _fold(cover[mark - 1].text)
    if len(byline) < 5 or not citation.startswith(byline + ". "):
        return {}
    title = set(re.findall(r"\b[a-z]{5,}", citation[len(byline) + 2 :]))
    candidates = {}
    for p in range(min(pages), min(a.count, max(pages) + 1) + 1):
        lines = _pdf_rows(a, p)
        for row in lines:
            if _fold(row.text) != byline:
                continue
            column = [l for l in lines if l.y >= row.y and abs(l.x - row.x) < 5]
            heading = " ".join(l.text for l in column if l.block == row.block)
            first = next((l for l in column if l.block != row.block), None)
            if not first:
                continue
            body = [l for l in column if l.block == first.block]
            text = _join(a, body)
            scores = _languages(text)
            code = max(scores, key=scores.get)
            if not _valid(text, code) or code not in ("fr", "en") or len(text) < 170:
                continue
            if code == "fr" and len(title.intersection(re.findall(r"\b[a-z]{5,}", _fold(heading)))) < 2:
                continue
            candidates.setdefault((code, "abstract"), []).append((text, body))
    if len(candidates.get(("fr", "abstract"), [])) != 1:
        return {}
    return {key: values[0] for key, values in candidates.items() if len(values) == 1}


def _thesis(a, meta):
    """Read the first complete two-column thesis in a collection, only with matching byline and title."""
    p = getattr(a, "article_start", a.start)
    rows = _pdf_rows(a, p)
    headings = [l for l in rows if _fold(l.text) == "resumo de tese"]
    title = meta.get("title") or {}
    authors = meta.get("authors") or []
    if (
        len(headings) < 2
        or not isinstance(title, dict)
        or not isinstance(authors, list)
        or not authors
        or not isinstance(authors[0], dict)
    ):
        return {}
    band = [l for l in rows if headings[0].y < l.y < headings[1].y]
    bylines = [l for l in band if re.match(r"(?i)^autora?\s*:", l.text)]
    if len(bylines) != 1 or not any(_fold(l.text).startswith("tese ") for l in band):
        return {}
    large = [l for l in band if l.y < bylines[0].y and l.size > 1.24 * headings[0].size]

    def key(text):
        return re.sub(r"\W", "", _fold(str(text or "")))

    if (
        not large
        or key(_join(a, large)) != key(title.get("value"))
        or key(bylines[0].text.split(":", 1)[1]) != key(authors[0].get("name"))
        or not authors[0].get("name")
    ):
        return {}
    width = a.pages[p - 1]["w"]
    first = next(
        (
            l
            for l in band
            if l.y > bylines[0].bottom
            and l.end <= 0.53 * width
            and re.match(r"(?i)^(?:justificativa|objetivos?(?: geral)?)\s*:", l.text)
        ),
        None,
    )
    labels = [l for l in band if (tag := _label(l.text)) and tag[:2] == ("pt", "keywords")]
    if not first or len(labels) != 1 or labels[0].x < 0.48 * width:
        return {}
    label = labels[0]
    words = [l for l in band if l.block == label.block and l.x >= 0.48 * width and l.y >= label.y]
    # The continuation may start in lower case, even with a detached label.
    words[0] = replace(label, text=_label(label.text)[2])
    terms = _terms(_join(a, words))
    left = [l for l in band if l.end <= 0.53 * width and first.y <= l.y <= words[-1].bottom + first.size]
    right = [l for l in band if l.x >= 0.48 * width and first.y - 2 <= l.y < label.y - 2]
    body = left + right
    if (
        not left
        or not right
        or abs(right[0].y - first.y) > 3
        or len(terms) < 2
        or any(_label(l.text) or abs(l.size - first.size) > 1 for l in body)
    ):
        return {}
    text = _join(a, body)
    if not (
        text.endswith(".")
        and _valid(text, "pt")
        and re.search(
            r"objetivos?(?: geral)?\s*:.*material e metodos?\s*:.*(?:resultados?|conclusoes)\s*:",
            _fold(text),
        )
    ):
        return {}
    return {
        ("pt", "abstract"): (text, body),
        ("pt", "keywords"): (terms, [label, *words[1:]]),
    }


def _review_questions(a, heads, ocr):
    """A journal's review form asks questions about the manuscript's abstract."""
    if (
        len(heads) != 1
        or _fold(heads[0].text) != "resumo"
        or len(ocr) > 1
        or any(l.page != heads[0].page or abs(l.y - heads[0].y) > 16 for l in ocr)
    ):
        return False
    head = heads[0]
    rows = [l for l in _pdf_rows(a, head.page) if abs(l.x - head.x) <= 5 and abs(l.y - head.y) < 100]
    questions = [l for l in rows if l.y > head.y and l.block == head.block]
    return (
        any(l.y < head.y and _fold(l.text) == "titulo" for l in rows)
        and len(questions) >= 3
        and all(l.text.endswith("?") for l in questions)
        and any(l.y > questions[-1].y and _fold(l.text) == "introducao" for l in rows)
    )


def _english_only(pdf_heads, ocr_heads, native, recognized):
    """Check both readings of a single French heading covering an English passage."""
    samples = []
    for heads, values in ((pdf_heads, native), (ocr_heads, recognized)):
        french = heads.get(("fr", "abstract"), ())
        english = values.get(("en", "abstract"))
        if len(french) != 1 or not english or ("en", "abstract") in heads:
            return False
        text, rows = english
        scores = _languages(text)
        if (
            not re.match(r"^resume(?:\b|$)", _fold(french[0].text))
            or len(text) < 160
            or rows[0].page != french[0].page
            or not -3 <= rows[0].y - french[0].y < 95
            or scores["en"] <= max(14, 5 * scores["fr"])
            or not text.endswith(".")
        ):
            return False
        letters = re.sub(r"\W", "", _fold(text))
        samples.append((french[0].page, letters[:32], letters[-24:]))
    return samples[0] == samples[1]


def _issue_pointer(a, meta):
    """Detect a contents entry directing readers to an abstracts section beyond this extract."""
    first = getattr(a, "article_start", a.start)
    pages = meta.get("pages") or {}
    printed = re.findall(r"\d+", str(pages.get("value") if isinstance(pages, dict) else pages))
    for p in sorted(set(range(1, min(first, 5))) | {a.count}):
        for l in a.rows(p) + a.ocr_lines(p):
            if not re.search(r"(?i)r[ée]sum[ée]s", l.text):
                continue
            text = _fold(l.text)
            match = re.match(r"^resumes\s*\(francais[^)]{0,50}\)[.·… ]+(\d{2,4})\.?$", text) or re.search(
                r"(?<!\d)(\d{2,4})\.\s*biolines?\.\s+resumes\.", text
            )
            if match and int(match[1]) > max(a.count, int(printed[-1]) if printed else 0):
                return p, match[1]
    return None


def _english_lead(a):
    """An English research overview, inset between the byline and larger vernacular text."""
    first = getattr(a, "article_start", a.start)
    for p in range(first, min(first + 1, a.count) + 1):
        rows = _pdf_rows(a, p)
        for idx, line in enumerate(rows):
            if (
                idx < 2
                or not re.match(r"^This (?:paper|article|study)\b", line.text)
                or not 12 < line.y - rows[idx - 1].bottom < 60
            ):
                continue
            body = [l for l in rows[idx:] if l.block == line.block]
            if len(body) < 4 or idx + len(body) >= len(rows):
                continue
            below = rows[idx + len(body)]
            if (
                below.size < line.size + 2
                or below.y - body[-1].bottom < 9
                or not any(l.size >= line.size + 4 for l in rows[:idx])
            ):
                continue
            text = _join(a, body)
            if _valid(text, "en") and text.endswith(".") and _languages(text)["en"] >= 14:
                return text, body
    return None


def _check_translation(a, meta):
    """Keep verbatim structured abstracts, but flag a complete mismatch with their printed terms."""
    local, english = (meta.get(field) or {} for field in ("abstract", "abstract_en"))
    terms = meta.get("keywords_en")
    if not (isinstance(local, dict) and isinstance(english, dict) and isinstance(terms, list)):
        return
    primary = local.get("value") or ""
    other = english.get("value") or ""
    if (
        not primary
        or len(other) < 480
        or len(terms) < 3
        or not re.match(r"^(?:Objective|Purpose|Background):", other)
    ):
        return

    def stems(text):
        return {w[:4] for w in re.findall(r"[a-z]{5,}", _fold(text))}

    roots = stems(" ".join(terms))
    if (
        len(roots) >= 3
        and not roots.intersection(stems(other))
        and len(roots.intersection(stems(primary))) >= 2
    ):
        a.flags["abstract_en"] = (
            "原刊英文摘要与所列英文关键词及原文摘要用词明显不一致，已照录，需核实是否错配。"
        )


def _signed_excerpt(a, meta, start, pdf_heads, ocr_heads):
    """Distinguish an abridged talk from an independently printed abstract.

    Require the entire short text, all folios in the citation, its closing
    initials and an isolated title suffix above the byline in both readings.
    """
    if start != 2 or not 2 <= a.count <= 3 or not _can_check(a) or "pages" in a.flags:
        return
    key = "fr", "abstract"
    for heads in (pdf_heads, ocr_heads):
        labels = heads.get(key, ())
        if len(labels) != 1 or labels[0].page != start or not _fold(labels[0].text).endswith("(resume)"):
            return
    names = meta.get("authors") or []
    if len(names) != 1 or len(name := names[0]["name"].split()) != 2:
        return
    initials = "".join(w[0].upper() + "." for w in name)
    head = pdf_heads[key][0]
    if not any(
        head.bottom < l.y < head.bottom + 135
        and re.match(r"^par\s+", l.text, re.IGNORECASE)
        and _fold(l.text).endswith(_fold(name[-1]))
        for l in a.lines(start)
    ):
        return
    if not any(
        l.text.replace(" ", "") == initials and l.y > a.pages[-1]["h"] * 0.62 for l in a.lines(a.count)
    ):
        return
    span = str((meta.get("pages") or {}).get("value") or "")
    if not (m := re.fullmatch(r"(\d+)(?:-(\d+))?", span)) or int(m[2] or m[1]) - int(m[1]) != a.count - start:
        return
    if not re.search(rf"\bpp?\.\s*{span}(?![\d-])", " ".join(l.text for l in a.first), re.IGNORECASE):
        return
    for p in range(start, a.count + 1):
        if not any(
            l.text == str(int(m[1]) + p - start) and l.y > 0.85 * a.pages[p - 1]["h"] for l in a.lines(p)
        ):
            return
    return f"第{start}页署名前的 (résumé) 标明节录稿。已核对刊载页 {span} 至篇末署名 {initials}，未见另列法语摘要。"


def apply(a, meta):
    """Prefer printed bands and keep a failed reading distinct from a source omission."""
    native, pdf_heads = _find(a)
    recognized, ocr_heads = _find(a, ocr=True)
    _paired_terms(a, native, recognized)
    markers = set(pdf_heads) | set(ocr_heads)
    lang = _source_language(a, markers)
    checked = None
    terms = []
    issue = {l.page for l in pdf_heads.get(("fr", "abstract"), ()) if _fold(l.text) == "resumes"}
    collected = len(issue) >= 3
    if collected:
        native, recognized = _issue_summaries(a, issue), {}
        if native:
            checked = True
    lists = {
        (l.page, round(l.y))
        for l in pdf_heads.get((lang, "keywords"), ())
        if re.match(r"(?i)^(?:palavras?[- ]chaves?|mot(?:s|\(s\))?[- ]cl[éèe]f?(?:s|\(s\))?)\s*:", l.text)
    }
    multiple = len(lists) >= 3 and len({p for p, _ in lists}) >= 2
    thesis = multiple and lang == "pt" and _thesis(a, meta)
    if thesis:
        multiple = False
        native, recognized = thesis, {}
    paired = {}
    unclear = None
    formula_proof = None
    key = lang, "abstract"
    if (
        not multiple
        and not collected
        and lang == a.language
        and key not in markers
        and key not in native
        and key not in recognized
        and ("en", "abstract") not in markers
    ):
        paired = _bilingual(a, markers)
        if paired:
            text, lines = paired[key]
            if re.search(r"[A-Z][a-z]?\d{3}[A-Z][a-z]?\d{3}", text):
                # Flattened chemical subscripts can turn fractions into false integer values.
                if restored := _verified_formula(a, paired):
                    paired, formula_proof = restored
                else:
                    unclear = lines[0].page
                    paired = {}
            for k, match in paired.items():
                native[k] = match
                recognized.pop(k, None)
        elif (
            ("en", "abstract") not in native
            and ("en", "abstract") not in recognized
            and (lead := _english_lead(a))
        ):
            native["en", "abstract"] = lead
    english_terms = None
    if (
        lang == "fr"
        and ("fr", "keywords") in native
        and ("fr", "keywords") in recognized
        and ("fr", "abstract") not in native
        and ("fr", "abstract") not in recognized
        and ("en", "keywords") not in markers
        and _english_only(pdf_heads, ocr_heads, native, recognized)
    ):
        words, lines = native["fr", "keywords"]
        text = native["en", "abstract"][0].lower()
        overlap = [
            w for w in re.findall(r"[a-z]{5,}", " ".join(words)) if re.search(r"\b" + w + r"s?\b", text)
        ]
        if (
            words == recognized["fr", "keywords"][0]
            and len(set(overlap)) >= 3
            and lines[0].page == pdf_heads["fr", "abstract"][0].page
            and not _local_terms(words, "fr")
        ):
            english_terms = lines[0].page
            native["en", "keywords"] = native.pop(("fr", "keywords"))
            recognized.pop(("fr", "keywords"))
    proceedings = next(
        (
            l.page
            for l in pdf_heads.get(("fr", "abstract"), ())
            if _fold(l.text) == "(resume)"
            and l.size >= 14
            and any(
                r.y > l.y and r.y - l.bottom < 135 and re.match(r"(?i)^par\s+[A-ZÀ-Þ]", r.text)
                for r in a.rows(l.page)
            )
        ),
        None,
    )
    for code in (lang, "en"):
        for kind in ("abstract", "keywords"):
            field = kind + ("_en" if code == "en" else "")
            key = (code, kind)
            if field == "keywords" and english_terms:
                a.absent(
                    meta,
                    field,
                    f"第{english_terms}页仅在英文摘要后列出一组 Mots-Clés，词语与英文摘要相符，未见独立法语词表。",
                    "fr_english_terms_under_resume",
                    pages=[english_terms, a.count],
                )
                continue
            if field == "abstract" and unclear:
                a.clear(meta, field, f"{lang}_damaged_formula")
                a.flags[field] = (
                    f"第{unclear}页有双语摘要，但化学式的分数下标在文字层中连成整数，需核对原刊公式。"
                )
                continue
            if code == lang and multiple:
                a.clear(meta, field, f"{a.language}_multiple_summary_bands")
                a.flags[field] = "原刊有多组不同篇目的关键词和摘要，需核对本篇对应位置。"
                continue
            if field == "abstract" and proceedings:
                if reason := _signed_excerpt(a, meta, proceedings, pdf_heads, ocr_heads):
                    a.absent(meta, field, reason, "fr_signed_excerpt", pages=[proceedings, a.count])
                    continue
                a.clear(meta, field, "fr_summary_in_title")
                a.flags[field] = (
                    f"第{proceedings}页署名前的 (résumé) 表示节录稿，未核实是否另有独立法语摘要。"
                )
                continue
            match = _choose(native.get(key), recognized.get(key), kind, code)
            if match:
                if kind == "abstract":
                    match = _repair_column(a, match, code)
                value, rows = match
                source = "ocr" if rows[0].block < 0 else "pdf"
                marked = "matched_thesis" if thesis else "marked" if key in markers else "adjacent"
                if key in paired:
                    marked = "bilingual"
                rule = f"{a.language}_{code}_{kind}_{source}_{'collected' if collected else marked}"
                a.set(meta, field, value, rows, rule)
                if formula_proof and kind == "abstract" and key in paired:
                    a.evidence[field]["subscripts"] = formula_proof
                if kind == "keywords":
                    terms.append("; ".join(value))
                continue
            if code == "en":
                a.clear(meta, field, f"{a.language}_no_verified_{field}")
                continue
            if checked is None:
                checked = _can_check(a)
            label = {"pt": "葡语", "fr": "法语", "es": "西语"}[lang] + (
                "摘要" if kind == "abstract" else "关键词"
            )
            if key == ("fr", "abstract") and (pointer := _issue_pointer(a, meta)):
                page, printed = pointer
                a.clear(meta, field, "fr_summary_index_pointer")
                a.flags[field] = (
                    f"PDF第{page}页目录将 Résumés 指向印刷第{printed}页，"
                    "本文件未收录该页，需核实本篇是否另刊摘要。"
                )
            elif (
                checked
                and key == ("fr", "abstract")
                and _english_only(pdf_heads, ocr_heads, native, recognized)
            ):
                page = pdf_heads[key][0].page
                a.absent(
                    meta,
                    field,
                    f"第{page}页的 Résumé 下仅见英文摘要，已保留英文，全文未见独立法语摘要。",
                    "fr_english_under_resume",
                    pages=[page, a.count],
                )
            elif (
                checked
                and key == ("pt", "abstract")
                and _review_questions(a, pdf_heads.get(key, ()), ocr_heads.get(key, ()))
            ):
                page = pdf_heads[key][0].page
                a.absent(
                    meta,
                    field,
                    f"第{page}页的 Resumo 是审稿问卷栏目，全文未见独立葡语摘要。",
                    "pt_review_checklist",
                    pages=[getattr(a, "article_start", a.start), page],
                )
            elif key in markers or not checked:
                a.clear(meta, field, f"{a.language}_unresolved_{kind}")
                a.flags[field] = (
                    f"原刊有相关标识，尚未核实{label}内容或边界。"
                    if key in markers
                    else f"原刊文字层不足，无法核实是否刊载{label}。"
                )
                if (
                    not checked
                    and a.count == 2
                    and any("To cite this version" in l.text for l in a.first)
                    and any(b.get("type") == "Picture" for b in a.ocr(2).get("unified", []))
                ):
                    a.flags[field] = (
                        f"文件仅两页，首页为引用信息，第二页以图像为主，无法核实原刊是否刊载{label}。"
                    )
                    figures = a.ocr_lines(2)
                    a.incomplete_source = "第 1 页为存档引用，第 2 页以图像为主，缺少可核实的正文"
                    if (
                        len(figures) == 1
                        and re.match(r"(?i)^Intitulés?\s+des\s+\w+\s*:", figures[0].text)
                        and sum(l.text.count("*") for l in a.lines(2)) > 20
                    ):
                        a.incomplete_source = "第 1 页为存档引用，第 2 页只有图表和图例，缺少正文"
                        a.flags[field] = (
                            f"第1页为存档引用，第2页仅见图表和图例，缺少正文，无法核实原刊{label}。"
                        )
            else:
                a.absent(
                    meta,
                    field,
                    f"已核对原刊题录区、文末及全文识别文本，未见独立刊载的{label}。",
                    f"{a.language}_no_printed_{kind}",
                    pages=[getattr(a, "article_start", a.start), a.count],
                )
    meta["keywords_lines"] = terms
    _check_translation(a, meta)
