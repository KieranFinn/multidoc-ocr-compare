"""French front matter without explicit Résumé / Mots-clés labels.

Independent, physically separated passages only. Require the article title,
matching text in the page layers and either a second abstract, a term list,
or a separately typeset synopsis describing the study. Ordinary prose,
section introductions and author biographies are not evidence.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from layoutx.latin.affiliations import fold


def _value(meta, field):
    field = meta.get(field)
    return (field.get("value") if isinstance(field, dict) else field) or ""


def _terms(s):
    return set(re.findall(r"[^\W\d_]{4,}", s.casefold())) - {
        "avec",
        "pour",
        "dans",
        "dont",
        "leur",
        "leurs",
        "cette",
        "entre",
        "sont",
        "aussi",
    }


@dataclass
class _Block:
    lines: list
    text: str

    @property
    def top(self):
        return self.lines[0].y

    @property
    def bottom(self):
        return max(l.bottom for l in self.lines)

    @property
    def left(self):
        return min(l.x for l in self.lines)

    @property
    def right(self):
        return max(l.end for l in self.lines)

    @property
    def styled(self):
        return sum(bool(l.flags & 18) for l in self.lines) >= 0.9 * len(self.lines)


def _blocks(rows, ocr):
    grouped = defaultdict(list)
    for line in sorted(rows, key=lambda l: (l.y, l.x)):
        if line.text.strip():
            old = grouped[line.block]
            if old and old[-1].text == line.text and abs(old[-1].y - line.y) < 2:
                continue
            old.append(line)
    for lines in grouped.values():
        value = ""
        for l in lines:
            s = l.text.strip()
            if value.endswith("-") and (left := re.search(r"(\w{2,})-$", value)):
                right = re.match(r"[a-zà-ÿ]+", s)
                if right and re.search(r"\b" + re.escape(left[1] + right[0]) + r"\b", ocr, re.IGNORECASE):
                    value = value[:-1] + s
                    continue
            value = value + " " + s if value else s
        yield _Block(lines, value)


def _titles(title, page):
    # Inclusive spellings can differ by one plural suffix between the
    # archived citation and the original headline (étudiant.e.s).
    return title in page or (
        len(title) >= 25
        and any(title[: m.start()] + title[m.start() + 1 :] in page for m in re.finditer(r"s(?=es)", title))
    )


def _paragraph(b):
    return (
        len(b.lines) >= 3
        and 210 <= len(b.text) <= 2750
        and b.text.endswith((".", "!", "?"))
        and re.match(r"[A-ZÀ-Ý“«]", b.text)
        and not re.search(r"https?://|@|©|\b(?:HAL|ISBN|ISSN|Téléchargé)\b", b.text)
    )


def _same_text(b, scanned):
    s = fold(b.text)
    return s[:44] in scanned and s[-44:] in scanned


def _french(s):
    return (
        len(
            re.findall(
                r"\b(?:la|les|du|aux|de|des|une|sur|dans|est|qui|que)\b",
                s,
                re.IGNORECASE,
            )
        )
        >= 5
    )


def _parallel(left, right, width):
    return (
        abs(left.top - right.top) <= 5
        and left.right <= width * 0.52
        and left.right < right.left
        and right.right > width * 0.78
        and 0.62 < len(left.text) / len(right.text) < 1.65
        and abs(left.lines[0].size - right.lines[0].size) <= 0.6
    )


def _save(a, meta, field, value, lines, rule):
    if field in a.flags or _value(meta, field):
        return
    if field == "abstract_en" or field in a.absences:
        a.set(meta, field, value, lines, rule)


def _review(a, field, p, reason):
    if field in a.absences:
        a.absences.pop(field)
        a.flags[field] = f"PDF 第 {p} 页{reason}，需核对。"


def _candidate(a, meta, p, block, reason, rule, *, following=None):
    """Retain the printed reading of a doubtful synopsis, never promote it."""
    if "abstract" not in a.absences or _value(meta, "abstract"):
        return
    scanned = [fold(l.text) for l in a.ocr_lines(p)]
    # OCR sometimes joins the address above to the first paragraph. Require
    # the complete candidate at a block end and any editorial note separately.
    end = [i for i, s in enumerate(scanned) if s.endswith(fold(block.text))]
    if len(end) != 1 or (following and not any(
        i != end[0] and s == fold(following.text) for i, s in enumerate(scanned)
    )):
        _review(a, "abstract", p, reason)
        return
    a.set(meta, "abstract", block.text, block.lines, rule)
    meta["abstract"]["confidence"]["level"] = "low"
    a.flags["abstract"] = f"PDF 第 {p} 页{reason}，已照录候选，需核对。"
    if following:
        a.evidence["abstract"]["excluded"] = dict(a.location(following.lines), quote=following.text[:180])


def _slash_terms(a, meta, p, paragraphs, rows, scanned):
    for l in scanned:
        terms = re.split(r" +/ +", l.text)
        if not 3 <= len(terms) <= 9 or not all(
            re.fullmatch(r"[a-zà-ÿ][a-zà-ÿ'’ -]{2,42}", term) for term in terms
        ):
            continue
        if not any(abs(r.y - l.y) < 6 and fold(re.sub(r" [I|] ", " ", r.text)) == fold(l.text) for r in rows):
            continue
        if not any(
            0 < r.y - l.bottom < 65 and re.match(r"(?i)^(?:1[.)]?\s+)?introduction\b", r.text) for r in rows
        ):
            continue
        title_terms = _terms(_value(meta, "title"))
        if sum(bool(_terms(t) & title_terms) for t in terms) < 2:
            continue
        for b in paragraphs:
            if not (0 < l.y - b.bottom < 52 and _french(b.text)):
                continue
            if not re.match(r"(?i)^(?:ce travail|cet article|cette (?:étude|contribution)) ", b.text):
                continue
            _save(a, meta, "keywords", terms, [l], "fr_before_introduction_terms")
            reason = "词表和引言上方另有独立提要"
            if re.search(r"\b\w{2,3} \w{5,}\b", b.text) and any(
                len(word) >= 5 and word[1:] in _terms(b.text) and word not in _terms(b.text)
                for word in title_terms
            ):
                reason += "，部分单词或字形疑似残缺"
            _candidate(a, meta, p, b, reason, "fr_provisional_before_terms")
            return True
    return False


def _paired_cover(meta, b, blocks, w, h):
    keys = _value(meta, "keywords")
    if not (keys and _value(meta, "keywords_en")):
        return False
    if not (b.left > 0.19 * w and b.right < 0.8 * w and 0.31 * h < b.top < 0.75 * h):
        return False
    foot = " ".join(t.text for t in blocks if t.top > b.bottom + 0.11 * h)
    if not (
        re.search(r"(?i)\bmots?[- ]cl[ée]s?\s*:", foot)
        and re.search(r"(?i)\bkey ?words?\s*:", foot)
        and re.search(r"(?i)\b(?:texte|illustrations?|auteurs?)\s*:", foot)
    ):
        return False
    if any(t != b and len(t.text) > 150 and t.top < b.bottom + 20 for t in blocks):
        return False
    return len(_terms(" ".join(keys)) & _terms(b.text)) >= 2


def _translation(meta, b):
    translated = _value(meta, "abstract_en")
    if not translated or not b.styled or not 0.68 < len(b.text) / len(translated) < 1.55:
        return False

    def figures(t):
        numbers = re.findall(r"\b(?:19|20)\d\d\b|\b\d{1,2}(?:[ ,\u202f]\d{3})+\b", t)
        return {re.sub(r"\D", "", value) for value in numbers}

    return len(figures(b.text) & figures(translated)) >= 2


def _transition(a, page, b):
    """Match a pair of printed term symbols against PDF superscripts and OCR math."""
    term = re.search(r"\btransition\s+(\d)([A-Z])(\d)\s*→\s*(\d)([A-Z])(\d)\b", b.text)
    if not term or len(re.findall(r"[→⇌⇄↔∑∫]|[A-Z]\d+\s*[+−]", b.text)) != 1:
        return
    x, left, i, y, right, j = term.groups()
    marks = a.pages[page - 1].get("superscripts" if page == 1 else "note_markers", {})
    hits = [n for n, r in enumerate(a.rows(page)) if r in b.lines and term[0] in r.text]
    if len(hits) != 1:
        return
    raised, baseline = marks.get(str(hits[0]), ("", ""))
    if raised.split(", ") != [x, y] or f"{left}{i} → {right}{j}" not in baseline:
        return
    ocr = "".join(" ".join(r.text for r in a.ocr_lines(page)).split())
    math = f"^{{{x}}}{left}_{{{i}}}\\rightarrow^{{{y}}}{right}_{{{j}}}"
    if ocr.count("transition$" + math + "$") != 1:
        return
    upper = "⁰¹²³⁴⁵⁶⁷⁸⁹"
    lower = "₀₁₂₃₄₅₆₇₈₉"
    text = f"{upper[int(x)]}{left}{lower[int(i)]} → {upper[int(y)]}{right}{lower[int(j)]}"
    return _Block(b.lines, b.text[: term.start(1)] + text + b.text[term.end() :])


def _separate(a, meta, p, blocks, candidates, title, w, h):
    byline = [fold(v["name"].split()[-1]) for v in meta.get("authors", []) if v.get("name", "").strip()]
    for b in candidates:
        if not _french(b.text):
            continue
        before = [v for v in blocks if v.bottom <= b.top + 1]
        prior = fold(" ".join(v.text for v in before))
        above = [v for v in before if v.right > b.left and v.left < b.right]
        after = [v for v in blocks if v.top >= b.bottom and v.right > b.left and v.left < b.right]
        gap = b.top - max((v.bottom for v in above), default=b.top)
        below = min((v.top for v in after), default=h) - b.bottom
        if _paired_cover(meta, b, blocks, w, h) and _titles(title, prior):
            return b, "fr_cover_summary_before_paired_keywords"
        signed = any(len(n) >= 4 and n in prior for n in byline)
        if _titles(title, prior) and signed:
            for t in candidates:
                if not _parallel(b, t, w) or gap < 25:
                    continue
                if re.search(r"(?i)\b(?:cette contribution|cet article|cette étude)\b", b.text) and (
                    re.search(r"(?i)\bthis (?:article|paper|study)\b", t.text)
                    and len(
                        re.findall(
                            r"(?i)\b(?:the|to|on|of|this|which|and|with|these)\b",
                            t.text,
                        )
                    )
                    >= 7
                ):
                    _save(
                        a,
                        meta,
                        "abstract_en",
                        t.text,
                        t.lines,
                        "fr_english_parallel_summary",
                    )
                    return b, "fr_parallel_summary"
            if gap > 30 and below > 30 and _translation(meta, b):
                return b, "fr_summary_with_translated_figures"
        if _titles(title, prior) and b.styled and gap > 22 and below > 15 and b.left < 0.15 * w:
            for t in candidates:
                if (
                    _parallel(b, t, w)
                    and t.styled
                    and _french(t.text)
                    and re.search(
                        r"(?i)\b(?:enjeu|objet|objectif) de cette (?:recherche|étude)\b",
                        b.text,
                    )
                    and re.search(
                        r"(?i)\b(?:il en ressort|nos résultats|l.enquête montre)\b",
                        b.text,
                    )
                    and re.search(r"(?i)\b(?:enquête|analyse|données|questionnaire)\b", t.text)
                    and any(
                        n in fold(" ".join(v.text for v in blocks if v.top > t.bottom))
                        for n in byline
                        if len(n) >= 4
                    )
                ):
                    return _Block(b.lines + t.lines, b.text + " " + t.text), "fr_two_column_report_synopsis"
        if (
            b.left > 0.48 * w
            and b.top < 0.42 * h
            and gap > 45
            and below > 45
            and len(b.text) > 480
            and re.search(r"(?i)\bce numéro\b.*\b(?:enquête|effets|résultats)\b", b.text)
            and title in fold(" ".join(v.text for v in blocks if v.right < b.left and v.top < b.bottom))
        ):
            return b, "fr_title_side_research_synopsis"
        if (
            _titles(title, prior)
            and signed
            and b.left < 0.15 * w
            and gap > 30
            and re.match(r"(?i)Cet article présente la synthèse des résultats\b", b.text)
        ):
            adjacent = [
                v
                for v in candidates
                if 0 < v.top - b.bottom < 13
                and abs(v.left - b.left) < 4
                and abs(v.lines[0].size - b.lines[0].size) < 0.1
            ]
            if len(adjacent) == 1 and re.search(r"(?i)\b(?:résultats|enquête)\b", adjacent[0].text):
                if re.match(r"(?i)^La publication des résultats\b.*\breportée\b", adjacent[0].text):
                    _candidate(
                        a, meta, p, b, "署名下有独立研究综述段，未标明摘要，已排除紧随其后的延迟出版说明",
                        "fr_provisional_before_editorial", following=adjacent[0],
                    )
                    return None
                _review(
                    a,
                    "abstract",
                    p,
                    "署名下有独立研究综述段，兼有编者说明，摘要边界不清",
                )
                return None
        if not (_titles(title, prior) and b.styled and gap >= 11 and below >= 10 and b.top < h * 0.6):
            continue
        # A study description and clear typographical boundary are both
        # necessary. A bold lead sentence or an ordinary introduction is not.
        if (
            re.search(
                r"(?i)\b(?:cet article|cet essai|cette étude|la présente contribution)\b",
                b.text,
            )
            and signed
        ):
            if re.search(r"[→⇌⇄↔∑∫]|[A-Z]\d+\s*[+−]", b.text):
                if (verified := _transition(a, p, b)) and re.search(
                    r"(?i)\b(?:présente|montre|analyse|dresse|propose)\b", b.text
                ):
                    return verified, "fr_summary_verified_transition"
                _review(a, "abstract", p, "独立提要内有公式或上下标，文字层无法完整还原")
                return None
            if re.search(
                r"(?i)\b(?:a pour objet|présente|montre|analyse|dresse|propose)\b",
                b.text,
            ):
                return b, "fr_separate_article_synopsis"
        if (
            signed
            and len(b.text) > 900
            and gap >= 15
            and below >= 20
            and re.search(
                r"(?i)(?:\bl.étude\b.{0,130}\ba permis d.|\bon s.attache ici à montrer\b)",
                b.text,
            )
        ):
            return b, "fr_separate_research_synopsis"
        if (
            gap > 20
            and below > 20
            and b.left < 0.15 * w
            and b.right > 0.85 * w
            and re.match(r"(?i)(?:Après avoir|À partir d|Au terme d|Sur la base d)", b.text)
            and re.search(
                r"(?i)\bnous (?:suggérons|proposons|présentons|discutons|montrons)\b",
                b.text,
            )
        ):
            return b, "fr_full_width_research_synopsis"
    return None


def apply(a, meta):
    if a.language != "fr" or not set(a.absences) & {"abstract", "keywords"}:
        return
    title = fold(_value(meta, "title"))
    if len(title) < 14:
        return
    first = getattr(a, "article_start", a.start)
    # A deposited citation sheet and a publisher cover may both precede
    # the first article page. Keep the same title and byline checks there.
    limit = first + 1 + int(first == 1 and any("To cite this version" in r.text for r in a.first))
    last = min(getattr(a, "article_end", a.count), a.count, limit)
    for p in range(first, last + 1):
        rows = a.rows(p)
        if not rows:
            continue
        scanned = a.ocr_lines(p)
        text = " ".join(l.text for l in scanned)
        proof = fold(text)
        blocks = list(_blocks(rows, text))
        if not _titles(title, fold(" ".join(b.text for b in blocks))) and not _titles(title, proof):
            continue
        # Some typesetters put the first, indented line of a bold synopsis
        # in a separate PDF block while the OCR paragraph remains intact.
        for i in range(1, len(blocks)):
            b, prev = blocks[i], blocks[i - 1]
            if (
                len(prev.lines) == 1
                and prev.styled
                and b.styled
                and 0 <= b.top - prev.bottom < 3
                and abs(prev.right - b.right) < 5
                and abs(prev.lines[0].size - b.lines[0].size) < 0.2
                and not prev.text.endswith((".", "!", "?"))
                and b.text[0].islower()
                and fold(prev.text + b.text[:28]) in proof
            ):
                blocks[i] = _Block(prev.lines + b.lines, prev.text + " " + b.text)
        candidates = [b for b in blocks if _paragraph(b) and _same_text(b, proof)]
        if not candidates:
            continue
        if _slash_terms(a, meta, p, candidates, rows, scanned):
            return
        if "abstract" not in a.absences or _value(meta, "abstract"):
            continue
        page = a.pages[p - 1]
        match = _separate(a, meta, p, blocks, candidates, title, page["w"], page["h"])
        if match:
            b, rule = match
            _save(a, meta, "abstract", b.text, b.lines, rule)
            return
