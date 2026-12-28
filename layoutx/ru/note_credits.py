"""Separate signed credits from scholarly annotations without discarding their evidence.

Run after note recovery and reference normalization, skipping curated lists and
articles with existing citations. Printed anchors take priority over OCR groups.
"""

from __future__ import annotations

import re
import unicodedata
from copy import deepcopy
from dataclasses import dataclass
from itertools import pairwise

from layoutx.ru.bibliography import _FIELDS
from layoutx.ru.source import join

_CITE = "citations_or_footnotes"
_LATIN = {
    "pt": re.compile(
        r"(?i)^(?:graduand[oa]|mestrand[oa]|doutor(?:a|and[oa])?|licenciad[oa]|prof(?:essor[ae]?)?\.?|"
        r"economista|cirurgi[aã]o|radiologista|do (?:curso|centro|departamento) de|"
        r"[A-ZÀ-Ý][\w'’ -]{6,55} é (?:major|professor|pesquisador)|orcid \(open researcher)\b"
    ),
    "fr": re.compile(
        r"(?i)^(?:université|ing[ée]nieur|docteur|charg[ée]e? d['’é]|adresse\s*:|rue |"
        r"office national (?:des|de la)|centre r[ée]gional de|d[ée]partement sant[ée]|"
        r"soci[ée]t[ée] fran[çc]aise|a l\s*['’]\s*[ée]poque|accompagnateur en|coordinateur du|"
        r"syndicat des|coop[ée]rative |CRPF |direction r[ée]gionale|association |institut d['’]|"
        r"producteur, cueilleur|[A-Z](?:\.[A-Z]){2,}\.,\s*\d+,\s*(?:rue|boulevard)|"
        r"(?:[A-ZÀ-Ý][\w'’., -]{1,65} )(?:b\.?\s*p\.? |[1-9]\d{4} [A-ZÀ-Ý]|[1-9]\d? (?:bd|rue|avenue) )|"
        r"[\w'’., -]{0,36}agence d[ée]partementale )"
    ),
}
_RU = re.compile(r"^([А-ЯЁ][а-яё-]+)\s+([А-ЯЁ][а-яё-]+)\s+([А-ЯЁ][а-яё-]+)\s*[-–—]\s*\w")
_STAR = r"(?:[*∗]\s*){1,5}"
_CALL = re.compile(r"^\s*(" + _STAR + r"|[1-9]\d?\s+)(.+)")
_BAD_NOTE = re.compile(r"(?i)^(?:voir |cf\.|см\.|источник|consulte|nota |fonte:|ver |extrait )")
_SUP = re.compile(r"<sup>\s*(\d+)\s*</sup>", re.IGNORECASE)
_HEADER = re.compile(
    r"(?i)^(?:список (?:использованной )?(?:литературы|источников)|литература|"
    r"библиографический список|referências(?: bibliográficas)?|bibliografia|"
    r"bibliographie|références(?: bibliographiques)?|notes|notas)\s*[:.]?$"
)


def _key(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.casefold()) if c.isalnum())


def _token(s):
    return re.sub(r"\s+", "", s.replace("∗", "*"))


def _line_text(lines):
    return re.sub(r"(?<=[à-ÿ])-\s+(?=[a-zà-ÿ])", "", join([r.text for r in lines]))


def _credit(n, authors, language):
    raw = (n.get("raw") or "").lstrip(" *\\-")
    if _BAD_NOTE.match(raw):
        return False
    if language == "ru":
        hit = _RU.match(raw)
        return bool(hit and any(_key(u.get("name") or "").startswith(_key(hit[1])) for u in authors))
    pat = _LATIN.get(language)
    return bool(pat and pat.match(raw))


def _site(a, rows):
    return dict(a.location(rows), quote=" ".join(r.text for r in rows)[:520])


def _trim_repeated(notes):
    """Only a trailing exact copy of the following signed note is removable."""
    result = list(notes)
    for i, (n, t) in enumerate(pairwise(notes)):
        if n.get("page") != t.get("page") or len(t.get("raw") or "") < 36:
            continue
        raw = n["raw"]
        for hit in _SUP.finditer(raw):
            if (
                hit[1] == str(t.get("num"))
                and len(raw[: hit.start()]) > 40
                and _key(raw[hit.end() :]) == _key(t["raw"])
            ):
                result[i] = {**n, **_empty_biblio(), "raw": raw[: hit.start()].rstrip()}
                break
    return result


@dataclass
class _Piece:
    mark: str
    body: str
    lines: list


def _piece(a, lines):
    first = lines[0].text
    hit = _CALL.match(first)
    if not hit:
        return
    mark = _token(hit[1])
    text = join([hit[2], *(r.text for r in lines[1:])]).strip(" -")
    return _Piece(mark, text, lines)


def _column(a, p, start):
    """A note column is narrower than a text page. Do not absorb the next column or running foot."""
    lines = []
    for r in a.rows(p):
        if (
            r.y < start.y - 0.5
            or abs(start.x - r.x) > 12
            or abs(r.size - start.size) > 0.8
            or r.text.isdigit()
            and len(r.text) < 4
        ):
            continue
        if (
            lines
            and (r.y - lines[-1].y < 2 or r.y - lines[-1].y > 2.65 * start.size)
            and not (r.y - lines[-1].y < 4.5 * start.size and re.match(r"(?i)^agence\b", r.text))
        ):
            break
        if lines and re.match(
            r"(?i)^(?:remerciements|correspondência|recebido|résumé|abstract|photo |fig\.|tableau)", r.text
        ):
            break
        lines.append(r)
    return lines


def _groups(a, p):
    h = a.pages[p - 1]["h"]
    for r in a.rows(p):
        if r.size > 10.8 or (
            r.y < h * 0.51 and not re.match(r"^\*\s*(?:Mestrand|Doutor)", r.text, re.IGNORECASE)
        ):
            continue
        if not (hit := _CALL.match(r.text)):
            continue
        if _token(hit[1]) not in {"1", "*"}:
            continue
        bands = []
        for l in _column(a, p, r):
            if (q := _CALL.match(l.text)) and (_token(q[1]).startswith("*") or _token(hit[1]) == "1"):
                bands.append([])
            if bands:
                bands[-1].append(l)
        if bands:
            parts = [_piece(a, b) for b in bands]
            if all(parts):
                yield parts


def _empty_biblio():
    # Addresses, dissertation topics and job descriptions are not publications.
    return {**dict.fromkeys(_FIELDS), "authors": [], "et_al": False}


def _note(a, piece, language):
    entry = {
        **a.location(piece.lines),
        **_empty_biblio(),
        "page_end": piece.lines[-1].page,
        "num": piece.mark,
        "raw": piece.body,
    }
    entry["confidence"] = {"level": "high", "source": language + "_verified_credit_notes"}
    return entry


def _crosses(parts, author_marks, notes):
    marks = [q.mark for q in parts]
    if len(marks) != len(author_marks) or sorted(marks) != sorted(author_marks):
        return False
    if marks not in (
        ["*" * i for i in range(1, len(marks) + 1)],
        [str(i) for i in range(1, len(marks) + 1)],
    ):
        return False
    old = _key(" ".join(n["raw"] for n in notes))
    return all(
        len(_key(q.body)) >= 13 and (_key(q.body)[:14] in old or _key(q.body)[-14:] in old) for q in parts
    )


def _other_note(a, p, n):
    """A separate numbered side note can share one OCR block with star notes."""
    m = re.search(r"(?:\\?\*){2,}", n.get("raw") or "")
    if not m or not str(n.get("num")).isdigit() or len(n["raw"][: m.start()]) < 24:
        return
    prefix = n["raw"][: m.start()].strip(" :")
    number = str(n["num"])
    key = _key(prefix)
    for l in a.rows(p):
        hit = re.match(r"^\(\s*(\d+|l|I)\s*\)\s*[:.]\s*(.+)", l.text)
        if not hit or hit[1].replace("l", "1").replace("I", "1") != number:
            continue
        rows = _column(a, p, l)
        if rows and _key(" ".join([hit[2]] + [r.text for r in rows[1:]])) == key:
            return _Piece(number, prefix, rows)


def _signed_group(a, note_rows, authors, language):
    """Require all ordered marks and the old credited text at the printed location."""
    author_marks = [str(v) for u in authors for v in u.get("markers") or []]
    if len(author_marks) < 2 or len(author_marks) != len(set(author_marks)):
        return
    for p in sorted({n.get("page") for n in note_rows if n.get("page")}):
        for parts in _groups(a, p):
            if not _crosses(parts, author_marks, note_rows):
                continue
            if not _credit({"raw": parts[0].body}, authors, language):
                continue
            if not all(
                _credit({"raw": part.body}, authors, language)
                or re.match(r"^(?:O\s*[.]\s*N\s*[.]|A l\s*['’])", part.body)
                for part in parts
            ):
                continue
            others = []
            for n in note_rows:
                if _credit(n, authors, language):
                    continue
                other = _other_note(a, p, n)
                if not other:
                    break
                others.append(other)
            else:
                if len(parts) + len(others) < len(note_rows):
                    continue
                return parts + others, bool(others)


def _align(previous, piece):
    """Keep clean accents, abbreviations and line breaks from an existing transcription."""
    target = _key(piece.body)
    for n in previous:
        raw = n["raw"].strip()
        if not _key(raw).startswith(target):
            continue
        for i in range(len(target), min(len(raw), len(piece.body) * 2) + 1):
            if _key(raw[:i]) == target:
                piece.body = (
                    raw[:i] + re.match(r"\s*[.)]+", raw[i:])[0] if re.match(r"\s*[.)]+", raw[i:]) else raw[:i]
                ).strip()
                return


def _fr_single(a, n):
    p = n["page"]
    source = _key(n["raw"])
    if len(source) < 20:
        return
    for parts in _groups(a, p):
        if len(parts) != 1 or parts[0].mark != "*":
            continue
        piece = parts[0]
        key = _key(piece.body)
        if (
            n["num"] == "*"
            and source.startswith(key)
            and len(source) - len(key) > 28
            and len(key) >= 34
            and len(piece.lines) >= 2
            and re.search(r"(?i)(?:tél|cedex|\d{5}\s|\d\s+\d{4}\s|(?:\d\s+){2,}\d)", piece.body)
        ):
            _align([n], piece)
            return piece
        if (
            str(n["num"]).isdigit()
            and re.search(r"(?i)^(?:institut |forêt |association |université )", piece.body)
            and key.endswith(str(n["num"]) + source)
            and any(re.match(r"(?i)^par\b.*\*", l.text) for l in a.rows(p) if l.y < piece.lines[0].y)
        ):
            piece.body = re.sub(
                r"\b(\d)\s+(\d{4})\b", r"\1\2", re.sub(r"(?<=[a-z])- (?=[A-Z])", "-", piece.body)
            )
            return piece
    # A scan may have the marker only in OCR. Verify the full postal line in print.
    for l in a.rows(p):
        if l.y < a.pages[p - 1]["h"] * 0.65 or l.size > 9:
            continue
        raw = re.sub(r"^[\W_]+", "", l.text)
        if not re.match(r"(?i)^(?:centre |université |association )", raw):
            continue
        lines = _column(a, p, l)
        if len(lines) < 2 or not re.search("(?i)cedex|cédex", lines[-1].text):
            continue
        piece = _Piece("*", _line_text(lines), lines)
        if (
            n["num"] == "*"
            and source.startswith(_key(piece.body))
            and len(source) - len(_key(piece.body)) > 30
        ):
            _align([n], piece)
            return piece


def _fr_companion(a, previous, people):
    """Two stars on an affiliation line often survive only as markup in one OCR block."""
    if len(people) != 2 or len(previous) > 2 or str(previous[0].get("num")) != "*":
        return
    p = previous[0].get("page")
    if not p or not previous[0]["raw"].startswith(("Technicien", "Ingénieur", "Docteur")):
        return
    candidates = [r for r in a.ocr(p).get("unified", []) if r.get("main_text")]
    surnames = [_key((u.get("name") or "").split()[-1]) for u in people if u.get("name")]
    if len(surnames) != 2:
        return
    printed = next(
        (
            r["main_text"]
            for r in candidates
            if re.search(r"\{\*\}.*\{\*\*\}", r["main_text"])
            and all(name in _key(r["main_text"]) for name in surnames)
        ),
        None,
    )
    if not printed:
        return
    rows = a.rows(p)
    previous_forms = [_key(n["raw"]) for n in previous]
    for r in candidates:
        hit = re.fullmatch(
            r"\*\*\s+((?:Ingénieur|Technicien|Professeur|Docteur)[^*\n]{14,172})", r["main_text"].strip()
        )
        if not hit:
            continue
        key = _key(hit[1])
        if any(key in q for q in previous_forms):
            continue
        lines = [
            l
            for l in rows
            if l.y > a.pages[p - 1]["h"] * 0.66
            and l.size < 10
            and len(_key(l.text)) > 10
            and _key(l.text) in key
        ]
        if lines and _key(_line_text(lines)) == key:
            return _Piece("**", hit[1], lines), printed


def _fr_bottom(a, notes):
    if len(notes) != 2 or [n.get("num") for n in notes] != ["*", "*"]:
        return
    n, r = notes
    if not re.match(r"^[A-Z](?:\.[A-Z]){2,}\.,\s*\d+,", n["raw"]) or n["page"] != r["page"]:
        return
    if not re.match(r"(?i)^rev[.].*suppl[.].*\d{4}[.]?$", r["raw"]):
        return
    rows = a.rows(n["page"])
    credit = next((l for l in rows if _key(l.text).startswith(_key(n["raw"])[:17])), None)
    imprint = next(
        (
            l
            for l in rows
            if l.y > a.pages[n["page"] - 1]["h"] * 0.8
            and re.match(r"^Rev\.\s", l.text)
            and _key(l.text)[-9:] == _key(r["raw"])[-9:]
        ),
        None,
    )
    if credit and imprint and credit.y + 2 * credit.size < imprint.y:
        return credit, imprint


def _fr_split_file(a, notes):
    pages = sorted({n["page"] for n in notes})
    if len(pages) != 2 or not all(n.get("num") == "*" for n in notes[:2]):
        return
    signs = []
    for p in pages:
        by = next((l for l in a.rows(p) if re.fullmatch(r"(?i)par [^\d]{4,65}\s*\*+", l.text)), None)
        if not by:
            return
        signs.append(by)
    if _key(signs[0].text) == _key(signs[1].text):
        return
    if len(notes) == 3 and str(notes[-1]["num"]).isdigit() and notes[-1]["page"] == pages[-1]:
        for parts in _groups(a, pages[-1]):
            if len(parts) != 1:
                continue
            part = parts[0]
            key = _key(part.body)
            if not key.startswith(_key(notes[1]["raw"]) + str(notes[-1]["num"])) or not re.search(
                r"(?i)b\.p\.\s*\d", part.body
            ):
                continue
            part.body = re.sub(r"\b(\d)\s+(\d{4})\b", r"\1\2", part.body)
            part.body = re.sub(r"(B\.P\.\s*\d)\s+(\d\b)", r"\1\2", part.body)
            part.body = re.sub(r"([A-ZÀ-Ý][a-zà-ÿ]{4,})(en-)", r"\1-\2", part.body)
            return signs, [notes[0], _note(a, part, "fr")]
    return signs, [_note(a, q, "fr") if (q := _fr_single(a, n)) else n for n in notes]


def _prior_units(a, m, log):
    log["previous_credit"] = {
        "authors": deepcopy(m.get("authors")),
        "affiliations": deepcopy(m.get("affiliations")),
        "evidence": deepcopy(a.evidence.get("affiliations")),
    }


def _fr_party(a, m, notes, log, protected):
    if {"authors", "affiliations"} & protected:
        return
    people = m.get("authors") or []
    units = m.get("affiliations") or []
    if len(units) != 1 or not isinstance(units[0], str):
        return
    unit = units[0]
    if not all(u.get("affiliation") == unit for u in people):
        return
    rule = "fr_verified_note_attribution"
    if "separate_signatures" in log and len(people) == 1 and len(notes) == 2:
        first, next_section = log["separate_signatures"]
        if _key(unit) in _key(notes[0]["raw"]) or _key(unit) not in _key(notes[1]["raw"]):
            return
        if _key(people[0]["name"]) not in _key(first["quote"]) or _key(people[0]["name"]) in _key(
            next_section["quote"]
        ):
            return
        _prior_units(a, m, log)
        people[0]["affiliation"] = None
        a.changes["authors"] = rule
        a.clear(m, "affiliations", rule)
        a.flags["affiliations"] = (
            f"第{first['page']}页第一篇署名注仅说明身份，第{next_section['page']}页单位属另一署名。请分篇核对。"
        )
        a.evidence["affiliations"] = {**first, "rule": rule, "other_signature": next_section}
    if "running_imprint" not in log or len(people) != 2:
        return
    p = notes[0]["page"]
    match = re.match(r"^([A-Z](?:\.[A-Z]){2,}\.),\s*\d+,", notes[0]["raw"])
    rows = a.rows(p)
    funding = next(
        (l for l in rows if "concours financier" in l.text.lower() and _key(unit) in _key(l.text)), None
    )
    names = [_key(u["name"].split()[-1]) for u in people]
    by = next(
        (
            l
            for l in rows
            if l.text.endswith("*")
            and l.text.count("*") == 1
            and all(name in _key(l.text) for name in names)
            and _key(l.text).endswith(names[-1])
        ),
        None,
    )
    if not (match and funding and by):
        return
    _prior_units(a, m, log)
    log["funding"] = _site(a, [funding])
    credit = log["printed_credit"]
    m["affiliations"] = [match[1]]
    a.changes["affiliations"] = rule
    a.evidence["affiliations"] = {
        **credit,
        "rule": rule,
        "signature": _site(a, [by]),
        "notes": [dict(credit, text=match[1], marker="*")],
    }
    people[0]["affiliation"] = None
    people[1]["affiliation"] = match[1]
    people[1]["markers"] = ["*"]
    a.changes["authors"] = rule
    a.flags["author_affiliation"] = (
        f"第{p}页仅末位作者有星号，资料注列{match[1]}。前一作者是否共用该单位待核，资助单位未作署名机构。"
    )


def _body(a, first, last, refs, lang=""):
    for p in range(first, last + 1):
        if lang == "ru" and any(r.get("page") == p for r in refs):
            return
        rows = _ru_rows(a.rows(p)) if lang == "ru" else a.rows(p)
        boundary = min((r.y for r in rows if _HEADER.fullmatch(r.text)), default=None)
        if any(r.get("page") == p for r in refs) and boundary is None:
            return
        band = []
        for l in rows:
            if boundary and l.y >= boundary:
                continue
            turn = (
                lang == "ru"
                and band
                and l.y < band[-1].y - 95
                and l.x > band[-1].x + 120
                and (
                    (band[-1].text.endswith(" от") and re.match(r"\d\d\.\d\d\.\d{4}\s+№", l.text))
                    or ("»" in l.text and re.search(r"№\s*\d+\s+«[^»]{4,138}$", _line_text(band[-5:])))
                )
            )
            if (
                band
                and not turn
                and not (
                    0 < l.y - band[-1].y <= 2.15 * max(l.size, band[-1].size)
                    and abs(band[-1].x - l.x) < (79 if lang == "ru" else 53)
                    and abs(band[-1].size - l.size) < 1.25
                )
            ):
                yield band
                band = []
            band.append(l)
        if band:
            yield band
        if boundary:
            return


def _site_rows(band, start, end):
    indices = [len(_line_text(band[: i + 1])) for i in range(len(band))]
    i = next((i for i, n in enumerate(indices) if n > start), 0)
    j = next((i for i, n in enumerate(indices) if n >= end), len(band) - 1)
    return band[i : j + 1]


def _pieces(rows):
    # The continuation of an act name may sit at the top of the right column.
    # A bounding box crossing columns would incorrectly cover most of the page.
    groups = []
    for row in rows:
        if not groups or row.y < groups[-1][-1].y - 30:
            groups.append([])
        groups[-1].append(row)
    return groups


def _citation_site(a, citation, rows):
    groups = _pieces(rows)
    site = dict(a.location(groups[0]), quote=citation["citation_text"])
    if not site.get("uid") and citation.get("uid"):
        site["uid"] = citation["uid"]
    if len(groups) > 1:
        site["segments"] = [_site(a, g) for g in groups]
    native = _line_text(rows)
    if citation["citation_text"] not in native:
        site["native"] = native
    return site


def _span(a, band, text, start, end, kind="narrative", names=(), year=None, pair=None):
    rows = _site_rows(band, start, end)
    left = max(0, start - 164)
    right = min(end + 118, len(text))
    if left:
        left = max(left, text.find(" ", left, start) + 1)
    if right < len(text):
        right = max(end, text.rfind(" ", end, right))
    raw = text[left:right]
    links = []
    if pair:
        j, ref = pair
        links.append({"index": j, "uid": ref.get("uid"), "num": ref.get("num")})
    citation = dict(
        a.location(_pieces(rows)[0]),
        kind=kind,
        raw=raw,
        sentence=raw,
        citation_text=text[start:end],
        offset=[start - left, end - left],
        authors=list(names),
        year=year,
        linked_refs=links,
        n_candidates=len(links),
        confidence="exact" if links else "unlinked",
    )
    return citation, rows


def _italic_runs(a, p):
    """Italic titles may be split over several baselines inside a single text block."""
    import fitz

    path = getattr(a, "source_pdf", None)
    if not path:
        return []
    try:
        with fitz.open(path) as f:
            if f.page_count != a.count:
                return []
            blocks = f[p - 1].get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)[
                "blocks"
            ]
    except (RuntimeError, ValueError, OSError):
        return []
    titles = []
    run = []
    for block in blocks:
        for l in block.get("lines", []):
            for s in l.get("spans", []):
                if not s["text"].strip():
                    continue
                # Some older embedded TrueType faces encode slant in the I00 font suffix.
                if s["flags"] & 2 or re.search(r"(?:Italic|Oblique|[0-9]I00$)", s["font"]):
                    run.append(s["text"])
                elif run:
                    titles.append(join(run))
                    run = []
    if run:
        titles.append(join(run))
    return [s for s in titles if 9 <= len(s) <= 138 and s[:1].isupper() and len(s.split()) >= 2]


_PT_NAME = (
    r"[A-ZÀ-Ý][a-zà-ÿ'’]+(?:-[A-ZÀ-Ý][a-zà-ÿ'’]+)?(?:\s+(?:(?:d[aeo]s?|La)\s+)?[A-ZÀ-Ý][a-zà-ÿ'’\-]+){0,4}"
)
_PT_REVIEW = (
    re.compile(
        r'\b(?:[Oo] )?livro [“"][^”"]{9,95}[”"] foi (?:produzido|publicado)[^.;]{4,100}?artigos escritos por ('
        + _PT_NAME
        + r")(?=\s+(?:em|no|para)\s|[,.;])"
    ),
    re.compile(
        r'\bcapítulo \d{1,2} (?:desta mesma|da) obra, intitulado [“"][^”"]{9,110}[”"], ('
        + _PT_NAME
        + r")(?=\s+[a-zà-ÿ])"
    ),
)
_SERIES = re.compile(r"(?:^|\b)(?:trabalhos?|livros?|obras?|e o) de (" + _PT_NAME + r"), $")
_QUOTED = re.compile(r"\(p\.\s*([1-9]\d{0,3}(?:\s*[-–]\s*\d{1,4})?)\)")
_NAMED_YEAR = re.compile(r"(?i:\bпо данным)\s+([А-ЯЁ][а-яё]{4,}\b|[А-ЯЁ]{3,8})\s+\(((?:19|20)\d{2})\)")
_VERSION = re.compile(r"(?:dernière )?version\s+\(((?:19|20)\d{2})\)\s+du document\s+«\s*([^»]{14,123}?)\s*»")
_PROVISION = re.compile(
    r"(?i)\b(?:disposto nos?|conforme determina o|consoante determina o|dispõe o|preceitua o|"
    r"estabeleceu o parágrafo único do|estabelece o|previstas? nos?|parte final do § \d\S? do)\s+"
    r"(artigos?\s+\d{1,3}(?:[º°Q?])?(?:\s+(?:a|e)\s+\d{1,3}[º°Q?]?)?(?: e seu parágrafo único,)?\s+da Lei"
    r"(?:\s+n[º°Q?P])?\s+\d{1,3}\.\d{3}(?:,\s+de\s+\d{1,2}\s+de\s+[a-zç]+\s+de\s+((?:19|20)\d{2}))?)"
)
_RESOLUTION = re.compile(
    r"\b(?:[Aa] )?Resolução n[º°]\s*\d{1,3}\.\d{3}/\d{2}(?= (?:determinou|veda|estabelece|exige)\b)"
)


def _provisions(a, band, text):
    for m in _PROVISION.finditer(text):
        i, j = m.span(1)
        source = text
        if re.search(r"[?]|n[QP]|\dQ", m[1]):
            # Require the same fully cited provision from both readings, on this page.
            def normalized(v):
                return re.sub(r"(?i)(?<=n)[º°QP?]|(?<=\d)[º°Q?]", "", v).casefold()

            p = band[0].page
            from layoutx.latin.readings import members

            readings = [l.text for l in a.ocr_lines(p)] + [v[1].text for v in members(a, p)]
            hits = {
                q[1]
                for raw in readings
                for q in _PROVISION.finditer(re.sub(r"(?<=\d)\.[º](?= )", "º", raw))
                if normalized(q[1]) == normalized(m[1]) and not re.search(r"[?]|n[QP]|\dQ", q[1])
            }
            if len(hits) != 1 or len(next(iter(hits))) != j - i:
                continue
            source = source[:i] + next(iter(hits)) + source[j:]
        yield _span(a, band, source, i, j, year=m[2])
    for m in _RESOLUTION.finditer(text):
        yield _span(a, band, text, m.start(), m.end())


def _book_titles(a, band, text, titles):
    for title in titles:
        i = text.find(title)
        if i < 0:
            continue
        j = i + len(title)
        left, right = text[:i], text[j:]
        if m := re.match(r"(?:\s+\(((?:1[5-9]|20)\d{2})\)|,\s+publicad[oa] em ((?:19|20)\d{2})\b)", right):
            names = []
            if (tail := re.match(r", de (" + _PT_NAME + r")(?=[,.])", right[m.end() :])) or (
                tail := re.search(r"\bpor ([A-Z]\.\s+" + _PT_NAME + r") em $", left)
            ):
                names = [tail[1]]
            yield _span(a, band, text, i, j + m.end(), year=m[1] or m[2], names=names)
        elif m := _SERIES.search(left):
            yield _span(a, band, text, m.start(1), j, names=[m[1]])
        elif m := re.match(r"(?: \[minha tradução\])?, de (" + _PT_NAME + r")(?=[,.])", right):
            yield _span(a, band, text, i, j + m.end(), names=[m[1]])
        elif m := re.search(r"\b(" + _PT_NAME + r"), ao (?:conceber|escrever|publicar) (?:o |a )?$", left):
            end = j
            if more := re.match(r" e depois ", right):
                second = next((v for v in titles if right[more.end() :].startswith(v)), None)
                if second:
                    end += more.end() + len(second)
            yield _span(a, band, text, m.start(1), end, names=[m[1]])


def _numeric(a, band, text, refs, notes):
    if len(refs) != 1 or refs[0].get("style") != "numbered" or str(refs[0].get("num")) != "1":
        return
    if (
        not refs[0].get("page")
        or refs[0]["page"] <= band[0].page
        or any(str(n.get("num")) == "1" for n in notes)
    ):
        return
    for i, l in enumerate(band):
        if l.superscripts != "1" or len(l.text) < 40:
            continue
        m = re.search(r'(?<=[»”"])1(?=[;,.]|$)', l.text)
        if not m or l.text[: m.start()] + l.text[m.end() :] != l.baseline_text:
            continue
        context = [l]
        if i and not re.search(r'[“«"]', l.text) and re.search(r'[“«"]', band[i - 1].text):
            context.insert(0, band[i - 1])
        raw = _line_text(context)
        pos = len(raw) - len(l.text) + m.start()
        if re.search(r'[“«"]', raw[: pos - 1]) and raw[pos : pos + 1] == "1":
            yield _span(a, context, raw, pos, pos + 1, "numeric", pair=(0, refs[0]))


def _citations(a, m, lang, notes, first, last):
    refs = m.get("references") or []
    runs = {}
    candidates = []
    loc = []
    numeric = []
    for band in _body(a, first, last, refs, lang):
        text = _line_text(band)
        if lang == "ru":
            candidates.extend(_ru_citations(a, band, text, refs))
            for q in _NAMED_YEAR.finditer(text):
                candidates.append(_span(a, band, text, q.start(1), q.end(), names=[q[1]], year=q[2]))
        if lang == "fr":
            for q in _VERSION.finditer(text):
                found = [
                    (j, r)
                    for j, r in enumerate(refs)
                    if _key(q[2]) in _key(r.get("raw") or "") and q[1] in (r.get("raw") or "")
                ]
                if len(found) == 1:
                    candidates.append(_span(a, band, text, q.start(), q.end(), year=q[1], pair=found[0]))
        if lang != "pt":
            continue
        for pat in (
            r"\b(?:como diz|como escreve|como afirma) ("
            + _PT_NAME
            + r") no capítulo \d{1,2} da [A-ZÀ-Ý][a-zà-ÿ]+ [A-ZÀ-Ý][a-zà-ÿ]+(?=[,.])",
            r"\b(?:método|análise|posição) de (" + _PT_NAME + r') n[ao] ["“][A-ZÀ-Ý][^"”]{6,55}["”]',
        ):
            for hit in re.finditer(pat, text):
                candidates.append(_span(a, band, text, *hit.span(), names=[hit[1]]))
        if refs:
            numeric.extend(_numeric(a, band, text, refs, notes))
        for pat in _PT_REVIEW:
            for q in pat.finditer(text):
                candidates.append(_span(a, band, text, q.start(), q.end(), names=[q[1]]))
        candidates.extend(_provisions(a, band, text))
        for q in _QUOTED.finditer(text):
            if len(text[: q.start()].strip()) >= 6:
                loc.append(
                    (
                        _span(a, band, text, q.start(), q.end(), "parenthetical"),
                        bool(re.search(r'[”»"]\s*$', text[: q.start()])),
                    )
                )
        if re.search(
            r"\((?:1[5-9]|20)\d{2}\)|publicad[oa] em \d{4}|(?:trabalhos?|livros?|obras?) de |, ao conceber |minha tradução",
            text,
        ):
            p = band[0].page
            if p not in runs:
                runs[p] = _italic_runs(a, p)
            candidates.extend(_book_titles(a, band, text, runs[p]))
    candidates.extend(v for v, quoted in loc if quoted or len(loc) >= 3 and any(t for _, t in loc))
    if len(numeric) >= 2:
        candidates.extend(numeric)
    ordered = {}
    for t, b in sorted(
        candidates,
        key=lambda item: (
            item[1][0].page,
            item[1][0].y,
            item[1][0].text.find(item[0]["citation_text"][:7]),
        ),
    ):
        ordered[(b[0].page, b[0].x, b[0].y, t["citation_text"])] = (t, b)
    return list(ordered.values())


def _proof(a, n):
    p = n["page"]
    key = _key(n["raw"])
    rows = a.rows(p)
    # Find the first line of the actual printed note, including split words.
    for i, l in enumerate(rows):
        text = " ".join(x.text for x in rows[i : i + 14])
        heads = _key(l.text)
        if not heads:
            continue
        if len(heads) < 5 and str(n.get("num")) != heads:
            continue
        joined = _key(text)
        if key[:24] in joined and joined.index(key[:24]) < min(10, len(heads)):
            return dict(a.location(l), num=n["num"], quote=n["raw"][:250], reading="pdf")
    for l in a.ocr_lines(p):
        if key[:22] in _key(l.text):
            return dict(a.location(l), num=n["num"], quote=n["raw"][:250], reading="ocr")
    return {
        "page": p,
        "num": n["num"],
        "quote": n["raw"][:250],
        "box": n.get("box"),
        "uid": n.get("uid"),
        "reading": "recorded_note",
    }


def _save_notes(a, m, prior, notes, lang, log):
    if notes == prior:
        return
    log["previous_notes"] = prior
    if old := a.evidence.get("footnote_refs"):
        log["previous_notes_source"] = old
    rule = lang + "_verified_credit_notes"
    m["footnote_refs"] = notes
    a.changes["footnote_refs"] = rule
    a.evidence["footnote_refs"] = {
        "rule": rule,
        "locations": [
            {k: n.get(k) for k in ("page", "page_end", "num", "uid", "box")} | {"quote": n["raw"][:280]}
            for n in notes
        ],
    }


def apply(a, meta, language, *, protected=()):
    """Review only empty citation lists with credit-only notes; never count the credits as spans."""
    prior = meta.get("footnote_refs") or []
    protected = set(protected) | set(getattr(a, "protected", ()) or ())
    if (
        not prior
        or len(prior) > 8
        or meta.get("citation_spans")
        or "note_credits" in a.evidence
        or getattr(a, "incomplete_source", False)
        or meta.get("manual")
        or meta.get("manual_note")
        or any(n.get("manual") for n in prior)
        or a.evidence.get("collection_entries")
        or {"citation_spans", "footnote_refs", "references", _CITE} & protected
        or any(not n.get("page") or not n.get("raw") for n in prior)
    ):
        return
    people = meta.get("authors") or []
    lang = language.lower()
    if lang not in {"fr", "pt", "ru"}:
        return
    first = getattr(a, "article_start", None) or a.start
    last = getattr(a, "article_end", None) or a.count
    if any(not first <= n["page"] <= last for n in prior):
        return
    log = {"rule": lang + "_signed_credit_review"}
    notes = prior
    independent = False
    is_credit = all(_credit(n, people, lang) for n in prior)
    if lang == "fr" and (result := _fr_companion(a, notes, people)):
        part, printed = result
        notes = [notes[0], _note(a, part, lang), *notes[1:]]
        log["signed_ocr"] = printed
        independent = len(notes) > 2
        is_credit = not independent
    elif lang == "fr" and (result := _fr_bottom(a, notes)):
        credit, imprint = result
        log.update(running_imprint=_site(a, [imprint]), printed_credit=_site(a, [credit]))
        notes = notes[:1]
        is_credit = True
    elif lang == "fr" and is_credit and (result := _fr_split_file(a, notes)):
        signatures, notes = result
        log["separate_signatures"] = [_site(a, [r]) for r in signatures]
    elif lang in {"fr", "pt"} and (result := _signed_group(a, prior, people, lang)):
        parts, independent = result
        for q in parts:
            if q.mark.startswith("*") and lang == "fr":
                _align(prior, q)
                q.body = re.sub(r"\b(\d)\s+(\d{4})\b", r"\1\2", q.body)
                q.body = re.sub(r"\( (\d) (\d)\s*\)", r"(\1\2)", q.body)
                q.body = re.sub(r"(?<=[A-Z]\. )(\d) (\d)$", r"\1\2", q.body)
        notes = [_note(a, q, lang) for q in parts]
        is_credit = not independent
    elif lang == "fr" and is_credit and len(prior) == 1 and (part := _fr_single(a, prior[0])):
        notes = [_note(a, part, lang)]
    elif lang == "ru" and is_credit:
        notes = _trim_repeated(notes)
    if not is_credit and not independent:
        return
    _save_notes(a, meta, prior, notes, lang, log)
    if lang == "fr":
        _fr_party(a, meta, notes, log, protected)
    log["notes"] = [dict(_proof(a, n), role=_role(n, lang, people)) for n in notes]
    a.evidence["note_credits"] = log
    if independent:
        log["has_independent_note"] = True
        return
    found = [] if log.get("separate_signatures") else _citations(a, meta, lang, notes, first, last)
    if not found and lang == "fr":
        from layoutx.latin.french_attributions import recover

        found = recover(a, meta, log, first, last)
    if not found and lang == "ru":
        found = _lesson_materials(a, meta, first, last)
    if found:
        rule = lang + "_verified_body_beside_credit"
        a.set(meta, "citation_spans", [c for c, rows in found], found[0][1], rule)
        a.evidence["citation_spans"]["locations"] = [_citation_site(a, c, rows) for c, rows in found]
        log["independent_citations"] = len(found)
        a.absences.pop(_CITE, None)
        return
    pages = "、".join(str(p) for p in sorted({n["page"] for n in notes}))
    roles = {
        "author_bio": "作者身份",
        "interviewee": "被访者身份",
        "author_identifier": "作者标识",
        "affiliation": "署名单位或通信地址",
        "adviser": "指导教师身份",
        "other_note": "署名资料",
    }
    label = "、".join(dict.fromkeys(roles[q["role"]] for q in log["notes"]))
    msg = f"第{pages}页仅见{label}注，未检出独立正文引文，需核对。"
    msg += _clarify(a, lang, first, last)
    if "separate_signatures" in log:
        msg += "各页有不同署名，资料注不可跨篇对应。"
    if _CITE in a.absences:
        log["previous_absence"] = a.absences.pop(_CITE)
    log["review"] = msg
    a.flags.setdefault(_CITE, msg)


def _ru_rows(rows):
    """Restore word fragments while keeping the native two-column reading order."""
    from dataclasses import replace

    result = []
    for l in rows:
        if result:
            previous = result[-1]
            if (
                abs(l.y - previous.y) < 1.5
                and -1 < l.x - previous.end < 73
                and abs(previous.size - l.size) < 1
            ):
                result[-1] = replace(previous, text=previous.text + " " + l.text, end=l.end)
                continue
        result.append(l)
    return result


_RU_ACT = re.compile(
    r"(?i)\b(?P<kind>федеральн\w{1,3} закон\w{0,2}|(?:постановлени\w{1,2}|распоряжени\w{1,2}) правительства "
    r"(?:РФ|Российской Федерации)|указ\w{0,2} президента (?:РФ|Российской Федерации))"
    r"(?: «[^»]{12,270}»)? от (?P<date>(?:\d{1,2}\.\d{1,2}\.|\d{1,2} [а-яё]{3,10} )(?P<year>(?:19|20)\d{2}))"
    r"(?:\s*(?:г\.|года))?\s*[№N]\s*(?P<num>\d{1,5}(?:[-–](?:ФЗ|р))?)\b(?: «[^»]{6,214}»)?(?: \(ст\. \d+\))?"
)
_RU_ARTICLE = re.compile(
    r"(?i)\bст\.\s*\d+(?:\.\d+)?\s+(?:ФЗ «[^»]{6,145}» №\s*)?\d{1,4}-ФЗ(?: от \d\d\.\d\d\.((?:19|20)\d\d) г\.)?"
)
_RU_WORK = re.compile(r"(?:работы|труда|книги) под названием:?\s*«([^»]{21,156})»")
_RU_PRESS = re.compile(r"\b([а-яё]{4,} [а-яё]{4,} [а-яё]{4,}), по данным «([А-ЯЁ][а-яё]+ [а-яё]+)»")
_RU_SCHOOL = re.compile(
    r"\bбыл взят (учебник для общеобразовательных учреждений ((?:[А-ЯЁ]\.[А-ЯЁ]\. [А-ЯЁ][а-яё]+, ){1,3}[А-ЯЁ]\.[А-ЯЁ]\. [А-ЯЁ][а-яё]+))"
)


def _ru_date(s):
    months = [
        "января",
        "февраля",
        "марта",
        "апреля",
        "мая",
        "июня",
        "июля",
        "августа",
        "сентября",
        "октября",
        "ноября",
        "декабря",
    ]
    m = re.fullmatch(r"(\d\d?) ([а-яё]+) ((?:19|20)\d{2})", s, re.IGNORECASE)
    if m and m[2].lower() in months:
        return f"{int(m[1]):02d}.{months.index(m[2].lower()) + 1:02d}.{m[3]}"
    return s


def _ru_citations(a, b, text, refs):
    named = re.compile(
        r"(?i:\bсогласно )((?i:указу президента россии)(?: [А-ЯЁ][а-яё]+){0,3} №\s*\d{1,4} «[^»]{12,122}»)"
    )
    for match in named.finditer(text):
        # A target year inside the quoted title is not the decree's issue year.
        yield _span(a, b, text, *match.span(1))
    for match in _RU_ACT.finditer(text):
        links = []
        for i, r in enumerate(refs):
            q = _RU_ACT.search(r.get("raw") or "")
            if (
                q
                and q["kind"][:8].lower() == match["kind"][:8].lower()
                and (_ru_date(q["date"]), q["num"]) == (_ru_date(match["date"]), match["num"])
            ):
                links.append((i, r))
        yield _span(a, b, text, *match.span(), year=match["year"], pair=links[0] if len(links) == 1 else None)
        # An adjacent short-number mention can expose a spurious digit in the print itself.
        number = match["num"]
        if len(number) > 3 and number.isdigit():
            page = b[0].page
            short = re.search(
                r"(?i)\b" + re.escape(match["kind"][:4]) + r"\w*\s+№\s*" + number[:-1] + r"\b",
                _line_text(a.rows(page)),
            )
            if short:
                a.flags.setdefault(
                    _CITE, f"第{page}页同时印有“{short[0]}”和“№ {number}”，引文编号按原样保留，需核对。"
                )
    for match in _RU_ARTICLE.finditer(text):
        if re.search(r"(?i)(?:согласно|в соответствии со) $", text[: match.start()]):
            yield _span(a, b, text, *match.span(), year=match[1])
    for match in _RU_WORK.finditer(text):
        # Citing a multivolume work does not necessarily mean the particular volume in the bibliography.
        if any(_key(match[1]) in _key(r.get("raw") or "") for r in refs):
            yield _span(a, b, text, match.start(1) - 1, match.end())
    for q in _RU_PRESS.finditer(text):
        words = q[2].split()
        matches = []
        for i, r in enumerate(refs):
            title, sep, source = (r.get("raw") or "").partition("//")
            if (
                sep
                and re.sub(r"^\d+[.)]\s*", "", title).casefold().startswith(q[1])
                and all(len(w) >= 5 and w.casefold()[:-2] in source.casefold().split(",")[0] for w in words)
            ):
                matches.append((i, r))
        if len(matches) == 1:
            yield _span(a, b, text, *q.span(), pair=matches[0])
    for q in _RU_SCHOOL.finditer(text):
        yield _span(a, b, text, *q.span(1), names=q[2].split(", "))


def _role(n, language, people):
    raw = n["raw"]
    if not _credit(n, people, language) and not re.match(r"^O\s*\.\s*N\s*\.", raw):
        return "other_note"
    if language == "ru":
        return "adviser" if "научный руководитель" in raw.lower() else "author_bio"
    if not people and re.search(r"\bé (?:major|professor|pesquisador)", raw, re.IGNORECASE):
        return "interviewee"
    if re.search(r"(?i)^(?:orcid|email)", raw):
        return "author_identifier"
    if re.match(
        r"(?i)^(?:prof|mestrand|graduand|doutor|licenciad|économiste|economista|cirurgião|radiologista|ingénieur|accompagnateur|coordinateur|chargée? |technicien|docteur)",
        raw,
    ):
        return "author_bio"
    return "affiliation"


_LESSON = re.compile(
    r"(?<!\d)(?:[1-9]|1[01])\s+класс,\s*учебник под редакцией\s+([А-ЯЁ][а-яё-]{4,}),\s*"
    r"тема «[^.;»]{4,135}(?:»(?:,\s*«[^.;»]{4,135}»)*|(?=\.))"
)


def _lesson_materials(a, m, first, last):
    """A list of grade-specific textbook uses can precede the bibliography in the same column."""
    pages = {q["page"] for q in m.get("references") or [] if q.get("page")}
    if not pages or not first <= min(pages) <= last:
        return []
    p = min(pages)
    native = a.rows(p)
    heads = [
        j
        for j, l in enumerate(native)
        if re.fullmatch(r"(?:Образовательные ресурсы|Список литературы)\s*:", l.text)
    ]
    if len(heads) != 1:
        return []
    rows = native[: heads[0]]
    start = [j for j, l in enumerate(rows) if re.match(r"^(?:Обществознание|История|Литература)\s*:", l.text)]
    if not start or len(rows) - start[0] > 115:
        return []
    band = _ru_rows(rows[start[0] :])
    text = _line_text(band)
    printed = _key(" ".join(l.text for l in a.ocr_lines(p)))
    result = []
    for hit in _LESSON.finditer(text):
        q = _key(hit[0])
        if printed.count(q) != 1 or _key(text).count(q) != 1:
            continue
        citation, loc = _span(a, band, text, *hit.span(), names=[hit[1]])
        if not citation.get("uid"):
            continue
        result.append((citation, loc))
    return result if len(result) >= 2 else []


def _clarify(a, language, first, last):
    if language == "fr":
        pattern = r"\(cf\.\s+[A-Z][a-zà-ÿ]+['’]\s+\d{2}\)|[A-Z][a-zà-ÿ]{3,}, en (?:19|20)\d{2} indiquait"
    elif language == "ru":
        pattern = r"[Уу]чебники по [а-яё]+ под редакцией [А-ЯЁ][а-яё]+"
    else:
        return ""
    for p in range(first, last + 1):
        if q := re.search(pattern, _line_text(a.rows(p))):
            return f"第{p}页“{q[0]}”的出处待核。"
    return ""
