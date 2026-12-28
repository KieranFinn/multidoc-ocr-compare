"""Independently headed summaries printed outside a standard journal abstract band."""

from __future__ import annotations

import re

from .summaries import _fold, _join, _languages, _valid


def _letters(text):
    return re.sub("[^a-z0-9]", "", _fold(text))


def _same_text(a, page, text):
    """Reject reconstructed sections that include a header, footer, or missing paragraph."""
    recognized = _letters(" ".join(row.text for row in a.ocr_lines(page)))
    plain = _letters(text)
    return len(plain) >= 100 and plain in recognized


def _spaced_reference_names(text, printed):
    def combine(m):
        name = re.sub(r"[ -]", "", m[1])
        number = m[2].replace(" ", "")
        if number + name.casefold() not in printed:
            return m[0]
        return name + " " + number

    return re.sub(r"\b([A-Z][a-z]{3,}|[A-Z] [a-z] - (?:[a-z] ){3,}[a-z]) (\d \d)\b", combine, text)


def _combined(a, p, head):
    """The next page starts with an independently typeset English counterpart."""
    if p == a.count:
        return
    next_page = a.lines(p + 1)
    if not any(
        row.y < 0.23 * a.pages[p]["h"] and _letters(row.text) == "summaryandconclusions" for row in next_page
    ):
        return
    body = [r for r in a.lines(p) if head.bottom <= r.y < 0.96 * a.pages[p - 1]["h"]]
    if len(body) < 3 or not body[-1].text.endswith((".", "!", "?")):
        return
    text = _join(a, body)
    if not _valid(text, "pt") or _languages(text)["pt"] < 7 or not _same_text(a, p, text):
        return
    if re.search(r"\d \d\b", text):
        printed = _letters(" ".join(r.text for i in range(p + 1, a.count + 1) for r in a.lines(i)))
        text = _spaced_reference_names(text, printed)
    return text, body


def _report(a, p, head):
    """An executive summary between the contents and introduction, not an ordinary section."""
    if p <= 1 or p >= a.count or head.y > 0.24 * a.pages[p - 1]["h"]:
        return
    if not any(_letters(row.text) == "sommaire" for row in a.lines(p - 1)):
        return
    if not any(
        row.y < 0.25 * a.pages[p]["h"] and _letters(row.text) == "introduction" for row in a.lines(p + 1)
    ):
        return
    body = [r for r in a.lines(p) if head.bottom <= r.y < 0.90 * a.pages[p - 1]["h"]]
    if len(body) < 3 or not body[-1].text.endswith(".") or any(r.size >= head.size for r in body):
        return
    text = _join(a, body)
    if not re.match(
        r"(?i)^(?:ce|le présent) (?:dossier|rapport|document) (?:présente|résume|expose)\b",
        text,
    ):
        return
    if not _valid(text, "fr") or _languages(text)["fr"] < 10 or not _same_text(a, p, text):
        return
    return text, body


def _bracketed_abstract(a, meta, page):
    """The review series uses inward-facing chevrons to separate the abstract from the text."""
    rows = a.rows(page)
    if not any(_letters(r.text) == "synthese" for r in rows):
        return
    if not any(_letters(l[-1]) == "summary" for p in a.pages[page:] for l in p["lines"]):
        return
    w, h = (a.pages[page - 1][k] for k in ("w", "h"))
    for head in rows:
        if head.x > 0.23 * w or head.y > 0.24 * h or not re.match(r"^[>›]\s*[A-ZÀ-Ý]", head.text):
            continue
        col = sorted(
            (l for l in rows if abs(l.x - head.x) < 3 and l.y >= head.y),
            key=lambda l: l.y,
        )
        group = []
        for l in col:
            if (
                abs(l.size - head.size) > 0.6
                or l.end > 0.52 * w
                or group
                and l.y - group[-1].y > 1.75 * l.size
            ):
                break
            group.append(l)
            if l.text.endswith(("<", "‹")):
                break
        if len(group) < 4 or not group[-1].text.endswith(("<", "‹")):
            continue
        text = _join(a, group)[1:-1].strip()
        if _valid(text, "fr") and _languages(text)["fr"] >= 8 and _same_text(a, page, text):
            a.set(meta, "abstract", text, group, "fr_bracketed_review_summary")
        else:
            a.absences.pop("abstract", None)
            a.flags["abstract"] = f"第 {page} 页双尖括号间有法语提要，文字识别不一致，需核实。"
        return


def _brief(a, meta, page):
    """Keep the standfirst and side terms for review: neither band is explicitly labelled."""
    rows = sorted(a.rows(page), key=lambda l: (l.y, l.x))
    w, h = (a.pages[page - 1][k] for k in ("w", "h"))
    title = _letters((meta.get("title") or {}).get("value") or "")
    heads = [l for l in rows if l.size >= 18 and _letters(l.text) == title and l.y < h * 0.34]
    drops = [l for l in rows if len(l.text) == 1 and l.text.isalpha() and l.size > 30 and l.y > h * 0.3]
    if len(heads) != 1 or not drops:
        return
    lead = [
        r
        for r in rows
        if heads[0].bottom < r.y < drops[0].y and abs(r.x - heads[0].x) < 2 and 11 <= r.size <= 13
    ]
    text = _join(a, lead)
    if not (4 <= len(lead) <= 14 and text.endswith(".") and _valid(text, "fr") and _same_text(a, page, text)):
        return
    if "abstract" in a.absences:
        a.set(meta, "abstract", text, lead, "fr_brief_standfirst")
        a.flags["abstract"] = f"第 {page} 页标题与正文大首字母之间有独立导语，未标注摘要，保留候选待核。"
    if "keywords" not in a.absences:
        return
    side = [r for r in rows if r.x >= w * 0.645 and lead[0].y < r.y < drops[0].y + h * 0.105]
    words = [r for r in side if r.text.isupper() and r.y > drops[0].y and 8 <= r.size <= 11]
    if len(words) >= 3:
        terms = [r.text for r in words]
        if _letters(" ".join(terms)) not in _letters(" ".join(r.text for r in a.ocr_lines(page))):
            return
        kind = "侧栏主题词"
    else:
        words = [r for r in side if r.y < drops[0].y and r.text.isalpha() and r.text.islower()]
        if len(words) < 4 or len({r.size for r in words}) < 2:
            return
        # A decorative cloud may merge adjacent words in the native text.
        # Resolve a boundary only where the OCR layer agrees letter-for-letter.
        vocab = set(re.findall(r"[a-zà-ÿ]+", " ".join(r.text for r in a.ocr_lines(page))))
        terms = []
        for word in words:
            s = word.text
            if s in vocab:
                terms.append(s)
            else:
                splits = [(s[:i], s[i:]) for i in range(4, len(s) - 3) if s[:i] in vocab and s[i:] in vocab]
                if len(splits) != 1:
                    return
                terms.extend(splits[0])
        kind = "右栏词云"
    a.set(meta, "keywords", terms, words, "fr_brief_side_terms")
    a.flags["keywords"] = f"第 {page} 页有{kind}，未明确标为关键词，已保留所列词语待核。"
    printed = "; ".join(terms)
    if printed not in (meta.get("keywords_lines") or []):
        meta["keywords_lines"] = [printed, *(meta.get("keywords_lines") or [])]


def apply(a, meta):
    first = getattr(a, "article_start", a.start)
    if a.language == "fr":
        journal = _letters((meta.get("journal") or {}).get("value") or "")
        p = max(first, 2 if any("To cite this version" in l.text for l in a.first) else 1)
        if p <= a.count and journal in {"cereqbref", "brefducereq"}:
            _brief(a, meta, p)
        if p <= a.count and journal == "medecinesciences" and "abstract" in a.absences:
            _bracketed_abstract(a, meta, p)
    if "abstract" not in a.absences:
        return
    for p in range(first, a.count + 1):
        for head in a.lines(p):
            if a.language == "pt" and _letters(head.text) == "resumoeconclusoes":
                name, rule = "Resumo e conclusões", "pt_combined_summary"
                reading = _combined(a, p, head)
            elif (
                a.language == "fr"
                and p <= first + 7
                and re.match(r"(?i)^synth[èe]se\s*[-—–:]", head.text)
                and p > 1
                and any(_letters(r.text) == "sommaire" for r in a.lines(p - 1))
            ):
                name, rule = "Synthèse", "fr_report_summary"
                reading = _report(a, p, head)
            else:
                continue
            if reading:
                text, body = reading
                a.set(meta, "abstract", text, body, rule)
                a.evidence["abstract"]["heading"] = {
                    **a.location(head),
                    "text": head.text,
                }
            else:
                a.absences.pop("abstract", None)
                a.flags["abstract"] = f"PDF 第 {p} 页有 {name} 栏目，内容或边界尚需复核。"
                a.evidence["possible_summary"] = {
                    **a.location(head),
                    "quote": head.text,
                }
            return
