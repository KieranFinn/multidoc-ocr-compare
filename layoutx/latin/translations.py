"""Read separately printed English titles. A deposit cover is not a translation."""

from __future__ import annotations

import html
import re
from collections import defaultdict
from dataclasses import replace
from itertools import groupby, pairwise

from layoutx.ru.source import clean

from .affiliations import _head, fold
from .readings import members
from .scope import article_pages

_EN = frozenset(
    [
        "about",
        "accounting",
        "across",
        "activity",
        "adults",
        "after",
        "against",
        "among",
        "an",
        "analysis",
        "and",
        "application",
        "approach",
        "approaches",
        "as",
        "assessment",
        "at",
        "based",
        "before",
        "behavior",
        "behaviour",
        "between",
        "brazil",
        "brazilian",
        "business",
        "by",
        "capital",
        "care",
        "case",
        "challenges",
        "changes",
        "children",
        "clinical",
        "comparison",
        "computer",
        "contemporary",
        "control",
        "cultural",
        "design",
        "development",
        "diagnosis",
        "different",
        "disease",
        "diseases",
        "disorders",
        "during",
        "early",
        "economic",
        "education",
        "effect",
        "effectiveness",
        "effects",
        "english",
        "environmental",
        "equity",
        "evaluation",
        "evidence",
        "evolution",
        "exercise",
        "experience",
        "factors",
        "financial",
        "first",
        "for",
        "forests",
        "formation",
        "french",
        "from",
        "future",
        "game",
        "growth",
        "health",
        "hearing",
        "history",
        "how",
        "human",
        "identification",
        "impact",
        "in",
        "indicators",
        "induced",
        "influence",
        "initial",
        "insights",
        "into",
        "investigation",
        "its",
        "knowledge",
        "language",
        "learning",
        "life",
        "long",
        "management",
        "market",
        "medicine",
        "methods",
        "model",
        "models",
        "musical",
        "new",
        "of",
        "on",
        "outcomes",
        "over",
        "patients",
        "patterns",
        "performance",
        "perspective",
        "perspectives",
        "policy",
        "political",
        "politics",
        "potential",
        "practices",
        "price",
        "process",
        "processes",
        "production",
        "professional",
        "psychological",
        "public",
        "relationship",
        "relationships",
        "report",
        "research",
        "resistance",
        "response",
        "results",
        "review",
        "risk",
        "role",
        "school",
        "schools",
        "science",
        "season",
        "size",
        "social",
        "society",
        "soils",
        "species",
        "strategies",
        "structure",
        "students",
        "study",
        "surgery",
        "system",
        "teaching",
        "temperature",
        "the",
        "their",
        "through",
        "to",
        "toward",
        "towards",
        "training",
        "treatment",
        "treatments",
        "trials",
        "two",
        "under",
        "understanding",
        "use",
        "using",
        "water",
        "what",
        "where",
        "who",
        "with",
        "within",
        "without",
        "women",
        "work",
        "world",
        "writing",
        "years",
    ]
)
_OTHER = frozenset(
    [
        "actuel",
        "analise",
        "ao",
        "aos",
        "approche",
        "au",
        "aux",
        "avaliação",
        "avec",
        "brasil",
        "com",
        "como",
        "comportamento",
        "con",
        "contexte",
        "da",
        "dans",
        "das",
        "de",
        "del",
        "der",
        "des",
        "die",
        "do",
        "domaine",
        "dos",
        "du",
        "e",
        "educacao",
        "efeitos",
        "em",
        "en",
        "ensino",
        "entre",
        "est",
        "et",
        "etude",
        "etudes",
        "fin",
        "gestao",
        "la",
        "las",
        "le",
        "les",
        "los",
        "mais",
        "na",
        "nas",
        "no",
        "nos",
        "nouvelles",
        "ou",
        "par",
        "para",
        "pela",
        "pelo",
        "pesquisa",
        "politica",
        "pour",
        "processo",
        "que",
        "quelle",
        "quelques",
        "rapport",
        "reflexoes",
        "relatório",
        "revisao",
        "revue",
        "saude",
        "sobre",
        "sont",
        "sous",
        "suas",
        "sur",
        "são",
        "um",
        "uma",
        "un",
        "una",
        "und",
        "une",
        "vers",
        "von",
        "zur",
    ]
)
_BAD = re.compile(
    r"(?i)(?:\b(?:licen[cs]e|distributed under|creative commons|unported|open access|descriptors?|"
    r"descritores?|[a-z]*alavras[- ]?chave|mots[- ]cl[ée](?:fs?|s)?|PACS|available|sciences? journal|"
    r"publication|keywords|institut|laboratory|research institute|business school|printed by|"
    r"to appear|journal|published by|acknowledg[e]?ments|contexte actuel|der|und|von|contact)\b|"
    r"^(?:in order to|th is (?:paper|article)|background|methods|observations|objectives?)\b|"
    r"(?:\b(?:19|20)\d\d[;,]\s*(?:\d|[A-Z]?\.)|\b(?:vol|pp?)\.\s*\d|"
    r"\b(?:[a-z]+\s+[A-Z]{1,4},\s*){2}|\bcopyright\b|[©®]))|"
    r"(?:\b(?:doi|issn|keywords?|key[\s-]words?|abstract|summary|synopsis|résumé|resumo|introduction|"
    r"palavras?|mots[- ]cl[ée]|universidade|universit[ée]|faculty|department|correspondence|professor|received|"
    r"revista|references?|bibliographie|accepted|copyright|acknowledg(?:e)?ments?|e-mail|to cite this version|"
    r"HAL Id|journal of|university of|available online|table [0-9]|figure [0-9])\b|https?[:/]|www\.|@|"
    r"^[\dIVXivx]+\s*[.)-]\s+|^[\d.]+\s+[\w]|^(?:materials? and methods?|results?(?: and discussion)?|"
    r"discussion (?:and |of )?results?|conclusions?|study area|data and methods?|general discussion|"
    r"methodology|literature review|research methods?|statistical analysis|about the authors?)\s*$)"
)
_SENTENCE = re.compile(
    r"(?i)\b(?:is|are|was|were|has|have|had|been|be|will|can|could|should|might|may|did|we|our|i|they|"
    r"shows?|aims?|deals?|presents?|summarizes?|investigates?|studies show|discusses?|describes?|"
    r"this (?:paper|article|work|research|study|report)|it|these)\b"
)
_LABEL = re.compile(r"(?i)^(?:abstract|summary|synopsis)\s*[.:—–\-]?\s*$")
_SUFFIX = re.compile(
    r"(?i)\s*(?:[\[(]\s*(?:abstract|summary|synopsis)\s*[\])]|[-–—:]\s*(?:abstract|summary))\s*$"
)
_JOURNAL = re.compile(
    r"(?i)\b(?:journal (?:of|for)|[a-z]{4,} journal|communication studies|[a-z]{5,} review)\b"
)


def _line_text(rows):
    value = ""
    for line in rows:
        # Join only hyphens within split words, never a surname or a formula.
        t = html.unescape(line.text)
        if value.endswith("-") and t[:1].islower():
            value = value[:-1] + t
        else:
            value += " " + t
    value = clean(re.sub(r"[*#]+", "", value))
    value = re.sub(r"(?i)^\s*(?:Autorisation\s*HAL\s*)?HAL\s*Authorization\s*", "", value)
    value = re.sub(r"(?i)^(?:english )?title\s*[:—-]\s*", "", value)
    return _SUFFIX.sub("", value).strip(" •▶\t")


def _language(text):
    words = re.findall(r"[a-zÀ-ÿ]+", text.casefold())
    en = sum(w in _EN for w in words)
    foreign = sum(w in _OTHER for w in words)
    return en, foreign, len(words)


def _plausible(value, main, *, labelled=False, parallel=False, styled=False):
    screening = re.sub(r"(?i)\blaboratory(?=\s+[a-z]{3,})", "", value) if styled else value
    if not 10 <= len(value) <= 430 or _BAD.search(screening):
        return False
    if not value.rstrip(".") or re.search(
        r"(?:\b(?:of|and|for|with|in|the|at|to|from|between|a|on)\b|[:;,–—-])\s*$", value, re.IGNORECASE
    ):
        return False
    if not re.match(r"""[A-ZÀ-Ý0-9‘“"\[(«]""", value) or re.search(
        r"[\uFFFD\\<>|]|\d{5,}|\. [a-z]{4,} ", value
    ):
        return False
    key = fold(value)
    if key in main or main in key or value.count("(") != value.count(")"):
        return False
    en, other, n = _language(value)
    if not en or n < 3 or n > 58 or (other and (other >= en or other >= 3)):
        return False
    # The two title bands normally have comparable lengths. A large mismatch
    # most often means that the OCR swallowed a name or dropped a line.
    if len(main) > 24 and not (0.42 if parallel else 0.55) <= len(key) / len(main) <= 1.62:
        return False
    if re.search(
        r"(?i)\b(?:this paper|this article|in this study|objectives?|materials and methods|methods and results)\b",
        value,
    ):
        return False
    return parallel or not (_SENTENCE.search(value) and (not labelled or not value.endswith("?")))


def _bands(rows):
    for _, block in groupby(rows, key=lambda r: r.block):
        group = []
        for row in block:
            if group and (
                row.y - group[-1].bottom > 9
                or abs(group[-1].size - row.size) > 1.9
                or _LABEL.match(row.text)
                or _LABEL.match(group[-1].text)
                or (re.search(r"\b(?:der|die|und|von)\b", group[-1].text) and _language(row.text)[0] >= 2)
            ):
                yield group
                group = []
            group.append(row)
        if group:
            yield group


def _embedded(a, meta, p):
    """A French summary may begin with a nominal English title followed by prose."""
    if a.language != "fr":
        return
    paragraph = (meta.get("abstract_en") or {}).get("value") or ""
    yield from _styled_heading(a, p, paragraph)
    first = re.match(r"^(.{20,290}?)\.\s+(?=[A-Z0-9])", paragraph)
    if not first or _SENTENCE.search(first[1]) or re.search(r"\b[A-Z]\.$", first[1] + "."):
        return
    for line in a.ocr_lines(p):
        match = re.search(r"(?i)\bsummary\s*[-–—.:]+\s*", html.unescape(line.text))
        if not match:
            continue
        rest = html.unescape(line.text)[match.end() :]
        if fold(first[1]) in fold(rest[: len(first[1]) + 22]):
            yield first[1], [line], 11, "summary_title"


def _styled_heading(a, p, paragraph):
    """Preserve all title parts when their type changes inside a summary block."""
    if not paragraph:
        return
    label = r"\b(?:Summary|Abstract)\s*[.:\-—–]+\s*"
    pattern = re.compile(
        rf"(?:\*\*{label}(.{{15,350}}?)\*\*|{label}(\*{{1,2}})(.{{15,350}}?)\2)"
        r"(?=\s*(?:[-–—]\s*|\s+)\*{0,2}[A-Z0-9])",
        re.IGNORECASE,
    )
    data = a.ocr(p).get("unified", [])
    for line in a.ocr_lines(p):
        for group in (data[-line.block - 1].get("members") or {}).values():
            for item in group:
                raw = html.unescape(item.get("text") or "")
                if "*" not in raw or not (m := pattern.search(raw)):
                    continue
                title = clean(re.sub(r"</?[^>]+>|\*", "", m[1] or m[3])).strip(" .–—-")
                if not fold(paragraph).startswith(fold(title)) or _SENTENCE.search(
                    re.sub(r"\bI\b", "", title)
                ):
                    continue
                follow = fold(raw[m.end() :])[:27]
                if len(follow) < 18 or not fold(paragraph).startswith(fold(title) + follow):
                    continue
                yield title, [replace(line, text=title)], 19, "styled_summary_heading"


def _separate_heading(text, rows):
    """Do not append a separate, local-language running title to an English band."""
    key = fold(text)
    for prev, following in pairwise(rows):
        left, right = fold(prev.text), fold(following.text)
        if left + right != key:
            continue
        en, other, _ = _language(following.text)
        if (
            prev.block != following.block
            and following.y - prev.bottom > 6
            and not prev.text.endswith((":", ",", "-", "–"))
            and _language(prev.text)[0] >= 3
            and other >= 2
            and not en
        ):
            return prev.text
    return text


def _summary_headings(boxes, meta):
    """Join stacked headings between an explicit label and the first sentence."""
    paragraph = (meta.get("abstract_en") or {}).get("value") or ""
    if len(paragraph) < 85:
        return
    layers = defaultdict(list)
    for source, line, header, _ in boxes:
        layers[source].append((line, header))
    for source, group in layers.items():
        if not any(header for _, header in group):
            continue
        items = sorted(group, key=lambda item: item[0].y)
        for label, _ in items:
            if not _LABEL.fullmatch(label.text):
                continue
            tail = [
                (l, h) for l, h in items if l.y > label.y + 2 and max(label.x, l.x) < min(label.end, l.end)
            ]
            if len(tail) < 2:
                continue
            run = []
            for line, header in tail[:5]:
                prior = run[-1] if run else label
                if not -5 <= line.y - prior.bottom <= 28:
                    break
                if header or (
                    not run and len(tail) > 2 and tail[1][1] and re.match(r"(?i)^Part\s+\w+", tail[1][0].text)
                ):
                    run.append(line)
                    continue
                lead = line.text[:35]
                title = _line_text(run)
                if not run or len(lead) < 22 or fold(lead) not in fold(paragraph[:430]):
                    break
                if len(run) > 1 and re.match(r"^1\s*[-.–]", lead) and re.match(r"^[I1][.\-]", run[-1].text):
                    break
                if not 15 <= len(title) <= 385 or _SENTENCE.search(re.sub(r"\bI\s*\.", "", title)):
                    break
                # A paragraph split into a title-like fragment and an ordinary
                # sentence is not a heading. Check the spelling in another layer.
                others = [fold(l.text) for c, l, _, _ in boxes if c != source]
                if all(any(fold(r.text) in reading for reading in others) for r in run):
                    yield title, run, lead
                break


def _parallel_readings(a, meta, p, early):
    """Locate a separate translation even when a merged block includes two languages.

    Require matching text in independent readings and either a matching
    original heading directly above, or an adjacent, explicit abstract label.
    """
    main = fold((meta.get("title") or {}).get("value") or "")
    if len(main) < 10:
        return
    boxes = list(members(a, p))
    if not boxes:
        return
    height = a.pages[p - 1]["h"]
    body = a.lines(p)
    if p == (meta.get("abstract_en") or {}).get("page"):
        for title, run, _ in _summary_headings(boxes, meta):
            yield title, run, 18, "printed_summary_heading"
    native = fold(" ".join(l.text for l in body))
    raw = fold(" ".join(l.text for l in a.rows(p)))
    tops = []
    headings = []
    indexed = defaultdict(list)
    for channel, row, formatted, parts in boxes:
        whole = _line_text([row])
        normalized = fold(whole)
        if (
            early
            and row.y < height * 0.5
            and (normalized.rstrip("123") == main or len(main) > 22 and normalized.startswith(main))
        ):
            tops.append(row)
        if _LABEL.fullmatch(row.text) or re.match(r"(?i)^(?:abstract|summary)\s*[:.–-]", row.text):
            headings.append(row)
        for part in dict.fromkeys([whole, *parts[:4]]):
            text = _line_text([replace(row, text=part)])
            if not 10 <= len(text) <= 430 or _BAD.search(text):
                continue
            en, other, count = _language(text)
            if not en or other >= en or count < 3:
                continue
            indexed[fold(text)].append((channel, text, row, formatted))
    for k, hits in indexed.items():
        if k in main or main in k:
            continue
        count = len({item[0] for item in hits})
        printed = k in native or k in raw
        if count < 2 and not printed:
            continue
        preferred = sorted(
            hits,
            key=lambda item: (
                bool(re.search(r"[:;][A-Za-z]|\bof(?!fic)[a-z]{3,}\b", item[1])),
                not item[3],
                item[2].bottom - item[2].y,
            ),
        )
        for _, text, row, formatted in preferred:
            if len(fold(text)) < 12:
                continue
            adjacent = (
                early
                and row.y < height * 0.58
                and any(
                    -10 <= row.y - top.bottom <= 45 or top == row and fold(row.text).startswith(main + k)
                    for top in tops
                )
            )
            at_label = formatted and any(
                -6 <= row.y - label.bottom <= 28 or -6 <= label.y - row.bottom <= 28 for label in headings
            )
            across_byline = (
                early
                and formatted
                and count >= 2
                and printed
                and any(45 < row.y - top.bottom < height * 0.26 for top in tops)
                and any(
                    l.size >= 13.5 and abs(l.y - row.y) <= 10 and k.startswith(fold(l.text)) for l in body
                )
            )
            if not (adjacent or at_label or across_byline):
                continue
            if not formatted and not (printed and count >= 2):
                continue
            if _SENTENCE.search(text) and not (formatted and adjacent and printed):
                continue
            text = _separate_heading(text, body)
            yield text, [replace(row, text=text)], 17, "verified_parallel_heading"
            break


def _candidates(a, meta):
    head = _head(a)
    ap = (meta.get("abstract_en") or {}).get("page")
    for p in sorted({p for p in (head, head + 1, ap) if p and head <= p <= a.count}):
        rows = a.lines(p)
        height = a.pages[p - 1]["h"]
        early = head == p
        if early or p == ap:
            yield from _parallel_readings(a, meta, p, early)
        if p == ap:
            yield from _embedded(a, meta, p)
        bands = list(_bands(rows))
        for j, group in enumerate(bands):
            if len(group) > 6:
                continue
            text = _line_text(group)
            if not text:
                continue
            above = bands[j - 1][-1] if j else None
            below = bands[j + 1][0] if j + 1 < len(bands) else None
            if _SUFFIX.search(group[-1].text) and p == ap:
                yield text, group, 15, "abstract_heading"
            elif (
                p == ap
                and above
                and _LABEL.fullmatch(above.text)
                and below
                and group[0].y > above.y + 0.6 * above.size
                and below.y > group[-1].y + 0.6 * group[-1].size
                and (
                    group[-1].flags != below.flags
                    or group[-1].size > below.size + 0.45
                    or below.y - group[-1].bottom > 6
                )
            ):
                yield text, group, 13, "after_abstract_label"
            elif (
                p == ap
                and below
                and re.match(r"(?i)^(?:abstract|summary|synopsis)\b", below.text)
                and below.y - group[-1].bottom < 85
            ):
                # One PDF block per line is common in accounting journals.
                # Join just the continuous block of the same printed heading.
                for previous in reversed(bands[max(0, j - 4) : j]):
                    up = previous[-1]
                    first = group[0]
                    if (
                        abs(up.size - first.size) > 0.3
                        or up.flags != first.flags
                        or not 0 < first.y - up.y < 2 * up.size
                        or not (up.flags & 16 or up.text.isupper() and first.text.isupper())
                        or len(previous) + len(group) > 6
                        or _BAD.search(_line_text(previous))
                    ):
                        break
                    group = previous + group
                text = _line_text(group)
                text = re.sub(r"(?<=[A-Z])- (?=[A-Z]{2,})", "", text)
                yield text, group, 12, "before_abstract_label"
            elif early and group[0].y < height * 0.48 and group[-1].y < height * 0.53 and group[0].size >= 9:
                yield text, group, 8, "parallel_title"
        blocks = a.ocr(p).get("unified") or []
        for line in a.ocr_lines(p):
            b = blocks[-line.block - 1]
            header = b.get("type") in ("Title", "Section-header") or (b.get("main_text") or "").startswith(
                "#"
            )
            suffix = bool(_SUFFIX.search(line.text))
            if suffix and p == ap:
                yield _line_text([line]), [line], 16, "abstract_heading"
            elif header and (p == ap or early or (p == head + 1 and line.y < height * 0.25)):
                yield _line_text([line]), [line], 10, "parallel_heading"
            elif early and line.y < height * 0.42 and line.bottom < height * 0.49 and len(line.text) < 340:
                yield _line_text([line]), [line], 6, "parallel_line"


def _choose(a, meta):
    if paired := getattr(a, "parallel_title", None):
        return (*paired, "printed_parallel_title")
    title = (meta.get("title") or {}).get("value") or ""
    main = fold(title)
    journal = fold((meta.get("journal") or {}).get("value") or "")
    names = [fold(v.get("name", "")) for v in meta.get("authors", [])]
    abstract = fold((meta.get("abstract_en") or {}).get("value") or "")
    found = []
    for text, rows, rank, kind in _candidates(a, meta):
        # An OCR heading sometimes runs into the journal imprint or a byline.
        # Never append those fragments when extending a title over multiple lines.
        if re.search(r"(?i)\bISSN\b", text):
            masthead = (meta.get("journal") or {}).get("value") or ""
            if masthead and len(masthead) > 4:
                text = re.split(
                    r"\s+" + re.escape(masthead) + r"(?=,|\s+v\.)", text, maxsplit=1, flags=re.IGNORECASE
                )[0]
        text = re.split(r"\s+(?=[A-ZÀ-Ý]{3,},\s*[A-Z]\.\s*[A-Z]?\.?)", text, maxsplit=1)[0]
        if re.search(r"(?i)\b(?:author|copyright|rights reserved|by nc|submitted)\b|\^\s*\{\s*\d+\s*}", text):
            continue
        # In some journals a citation appears instead of a separate title.
        # Both an author and a trailing journal locator must be identifiable.
        if cite := re.match(
            r"^(.{4,122}?(?:\.\s+|,\s+(?:19|20)\d\d\.\s*[-–]\s*))([A-ZÀ-Ý].{14,276}?)\.\s+([A-ZÀ-Ý].{3,134})$",
            text,
        ):
            surnames = [w for q in meta.get("authors", []) for w in q.get("name", "").split() if len(w) >= 4]
            if any(fold(n) in fold(cite[1]) for n in surnames) and re.search(
                r"(?i)(?:\b(?:19|20)\d\d[.;]|\b(?:vol|[pvn])\.\s*\d|\b\d+\s*[:(]\s*\d)", cite[3]
            ):
                text, kind = cite[2], "translated_reference"
                rank = 14
        if re.search(
            r"(?:\.\s+(?:\d{4}|\w+\s*\([A-Z][a-z]+\))|\d{4}\.\s*[–—-]\s*[A-Z]|,\s*\d{4}\.\s*[–-])", text
        ):
            continue
        parallel = kind in ("verified_parallel_heading", "printed_summary_heading", "styled_summary_heading")
        if not _plausible(
            text, main, labelled=rank >= 10, parallel=parallel, styled=kind == "styled_summary_heading"
        ):
            continue
        k = fold(text)
        if re.search(
            r"(?i)\b(?:professeur|d[ée]partement|departamento|academy of|laboratoire|school of management|instituto)\b",
            text,
        ) or any(
            (len(unit) > 20 and unit in k) or (len(k) > 18 and k in unit)
            for unit in (fold(v) for v in meta.get("affiliations") or () if isinstance(v, str))
        ):
            continue
        if (journal and (k in journal or len(journal) > 14 and journal in k)) or any(
            n in k for n in names if len(n) > 8
        ):
            continue
        if (
            k in abstract
            and not parallel
            and kind not in {"summary_title", "abstract_heading"}
            and (not abstract.startswith(k) or len(k) > len(abstract) * 0.63)
        ):
            continue
        if (
            rank < 10
            and _language(text)[0] < 2
            and not re.search(r"(?i)\b(the|for|in|of|and|to|with)\b", text)
        ):
            continue
        if (
            kind == "parallel_title"
            and rows[0].size >= 12
            and _language(text)[0] >= 3
            and not _language(text)[1]
        ):
            rank = 14
        if rank < 10 and not (len(k) > 19 or _language(text)[0] >= 2):
            continue
        found.append((rank, text, rows, kind))
    if found:
        found.sort(key=lambda item: (item[0], len(item[1])), reverse=True)
        best = found[0]
        # Restore complete parallel headings when PDF and OCR wrap differently.
        for q in found:
            if (
                q[2][0].page == best[2][0].page
                and fold(best[1]) in fold(q[1])
                and 1.06 < len(q[1]) / len(best[1]) < 2
                and q[0] >= 6
                and _language(q[1])[1] <= _language(best[1])[1] + 1
            ):
                best = q
        return best[1:]


def _journal(a, meta):
    """Keep a distinct English masthead, never a URL or an issue locator."""
    main = fold((meta.get("journal") or {}).get("value") or "")
    prior = fold((meta.get("journal_en") or {}).get("value") or "")
    head = _head(a)
    choices = []
    h = a.pages[head - 1]["h"]
    rows = a.lines(head)
    for group in _bands(rows):
        if len(group) > 3 or group[0].y > h * 0.30:
            continue
        for proof in [group] if len(group) == 1 else [group, *([r] for r in group)]:
            text = _line_text(proof)
            if not _JOURNAL.search(text) or not (10 <= len(text) <= 135):
                continue
            if text.lower().endswith((" of", " agricultural", " and")):
                pos = rows.index(proof[-1])
                if pos + 1 >= len(rows):
                    continue
                extra = rows[pos + 1]
                if not (
                    abs(extra.size - proof[-1].size) < 1.5
                    and re.fullmatch(r"[A-Z][a-z]+(?: [A-Z][a-z]+){0,2}", extra.text)
                ):
                    continue
                proof = [*proof, extra]
                text = _line_text(proof)
            key = fold(text)
            if (
                not main
                or key == main
                or re.search(
                    r"(?i)(?:\b(?:de|da|des|and the|issn|www|http|vol|nº|issue|article|revista|revue)\b|[@/\\:;|\d])",
                    text,
                )
            ):
                continue
            if (
                key == prior
                or key in main
                or (len(prior) > 16 and prior in key)
                or (len(key) > 18 and key in prior)
            ):
                choices.append((text, proof))
    if choices:
        return max(choices, key=lambda q: len(q[0]))


def _separate_abstract(a, meta, text, rows, kind):
    """Retain the whole body when a separately verified title was read twice."""
    field = meta.get("abstract_en") or {}
    source = field.get("value") or ""
    page = field.get("page")
    if len(source) < 115 or page != rows[0].page or "abstract_en" in a.flags:
        return
    title = fold(text)
    if len(title) < 15:
        return
    tail = ""
    if kind == "printed_summary_heading":
        # In a scan, the text layer may have corrupted just the italic heading.
        # The same body prefix must occur verbatim in both layers.
        for candidate, _, lead in _summary_headings(list(members(a, page)), meta):
            if fold(candidate) == title and source.count(lead) == 1:
                cut = source.index(lead)
                if 0.55 < cut / len(text) < 1.55:
                    tail = source[cut:]
                    break
    if not tail and fold(source).startswith(title):
        for i in range(max(1, len(text) - 24), min(len(source), len(text) + 30)):
            if source[i].isspace() and fold(source[:i]) == title:
                tail = source[i:].lstrip(" .–—-:")
                break
    if not tail or not re.match(r"[A-Z0-9“‘(]", tail) or source == tail:
        return
    from .summaries import _valid

    if len(tail) >= 80 and _valid(tail, "en"):
        field["value"] = tail
        rule = f"{a.language}_separate_english_heading"
        a.changes["abstract_en"] = rule
        a.evidence.setdefault("abstract_en", {})["excluded_heading"] = {
            **a.location(rows),
            "rule": rule,
            "quote": source[: len(source) - len(tail)],
            "start": tail[:65],
        }


def apply(a, meta):
    with article_pages(a):
        value = _choose(a, meta)
        if value:
            text, rows, kind = value
            a.set(meta, "title_en", text, rows, a.language + "_en_" + kind)
            _separate_abstract(a, meta, text, rows, kind)
        elif (meta.get("title_en") or {}).get("value"):
            a.clear(meta, "title_en", a.language + "_no_english_title_band")
        secondary = _journal(a, meta)
        if secondary:
            text, rows = secondary
            a.set(meta, "journal_en", text, rows, a.language + "_en_journal")
        elif (meta.get("journal_en") or {}).get("value"):
            a.clear(meta, "journal_en", a.language + "_no_english_masthead")
