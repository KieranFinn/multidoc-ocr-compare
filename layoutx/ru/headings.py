"""Select a printed Russian title band by typography and surrounding roles."""

import re

from .source import Line, aligned, clean, cyr, join, key
from .imprint import ENGLISH, english_citations


def _subtitles(a, selected):
    """Keep adjacent display subtitles with their title, excluding the byline."""
    if not selected:
        return selected
    after = selected[-1].bottom
    later = [l for l in a.first if l.y > after - 3 and l not in selected]
    if not later:
        return selected
    first = later[0]
    gap = first.y - after
    if a.profile == "school":
        # This magazine also prints exercises and section labels in bold. A
        # subtitle is a second display band, not a new exercise or lesson.
        if not (
            gap < 24
            and first.bold
            and (
                first.size == 16
                or (
                    first.size == 10
                    and len(first.text) > 34
                    and first.x < a.w * 0.20
                    and (not first.italic or first.text.isupper())
                    and not re.search(
                        r"^(Урок|Тест|В соответствии|Приказ|К новому учебному году|"
                        r"Примерные варианты)",
                        first.text,
                        re.I,
                    )
                )
            )
        ):
            return selected
    elif a.profile == "media":
        if not (gap < 6 and 13.8 <= first.size <= 16.5 and cyr(first.text)):
            return selected
    elif a.profile == "world":
        if not (
            gap < 18
            and first.bold
            and 13.5 <= first.size <= 15.5
            and re.match(r"(?:Ответ на рецензию|Рецензия на книгу)", first.text, re.I)
        ):
            return selected
    elif a.profile == "sociology":
        if (
            gap < 30
            and first.bold
            and re.fullmatch(r"\d{1,2} [а-яё]+ \d{4} [—–-] \d{1,2} [а-яё]+ \d{4}", first.text)
        ):
            return selected + [first]
        if not (
            gap < 33
            and first.x <= 160
            and (
                re.match(r"Рецензия на книгу|Репортаж с", first.text, re.I)
                or (
                    first.italic
                    and "конференция" in selected[0].text.lower()
                    and re.search(r"\d{1,2}[−–-]\d{1,2} [а-яё]+ \d{4}", first.text)
                )
                or (first.size == 13.3 and first.bold)
            )
        ):
            return selected
    else:
        return selected
    for line in later:
        if (
            line.size != first.size
            or line.bold != first.bold
            or (
                line is not first
                and line.y - selected[-1].bottom
                > (18 if a.profile == "sociology" and re.match(r"\d{1,2}[−–-]\d{1,2}", line.text) else 6)
            )
            or (line.x > 160 and a.profile == "sociology")
        ):
            break
        selected.append(line)
    return selected


def band(a):
    code = a.profile
    if code == "media" and len(a.first) < 8:
        rows = [l for l in a.ocr_lines(1) if 118 < l.y < 310 and cyr(l.text) and l.text.isupper()]
        return rows[:2] if len(rows) > 1 and rows[1].text.startswith("РЕЦЕНЗИЯ НА") else rows[:1]
    if code == "foresight" and not any(l.size > 16 and l.y < 320 for l in a.first):
        return [
            l
            for l in a.ocr_lines(1)
            if l.y < 140
            and cyr(l.text)
            and 30 < l.bottom - l.y < 0.25 * a.h
            and not l.text.startswith(("*", "†"))
        ][:1]
    if code == "society" and not any(l.size >= 15.5 and l.y < 500 for l in a.first):
        # Some files include the end of a preceding paper before the first
        # Russian heading. Keep original page numbers for all evidence.
        for p in range(2, min(a.count, 12) + 1):
            ls = a.lines(p)
            if any(16 <= l.size <= 20 and cyr(l.text) and l.text.isupper() for l in ls) and any(
                l.size > 21 and l.y < 170 for l in ls
            ):
                a.start, a.first = p, ls
                a.flags["preceding_article"] = "本篇题头从第%d页开始，前方含上一篇内容。" % p
                break
    if code == "school" and any(l.text.startswith("СТАРТУЕТ в ") for l in a.first):
        return [l for l in a.first if l.size == 18 and l.bold and l.y < 240]
    if code == "foresight" and any(l.text == "СЕКЦИЯ" for l in a.first[:7]):
        return [l for l in a.first if l.y < 147 and l.size >= 12]
    if code == "demography" and "ОБРАЩЕНИЕ ГЛАВНОГО РЕДАКТОРА" in a.first[0].text:
        return a.first[:1]
    if code == "sociology":
        for l in a.first[:6]:
            if "ВСТУПИТЕЛЬНОЕ СЛОВО" in l.text:
                return [l]

    def candidate(l):
        if l.y > a.h * 0.75 or len(l.text) < 1:
            return False
        if code == "school":
            return l.size >= 15.9 and l.bold
        if code == "society":
            return (
                15.7 <= l.size <= 22.5
                and (l.size > 16.4 or l.bold or l.text.isupper())
                and (l.y > 165 or not l.bold or l.size < 21)
            )
        if code == "media":
            return l.size >= 13.8 and (l.y > 68 or l.size >= 25) and not l.text.startswith("[") and l.bold
        if code in ("foresight", "informatics"):
            return l.size >= (16 if code == "foresight" else 17) and not l.text.isdigit()
        if code == "world":
            return l.size >= 18 and not l.text.isdigit()
        if code == "hse":
            return 13.5 <= l.size < 16
        if code == "corporate":
            return 13.8 <= l.size < 17 and l.x > 30 and l.text != "References"
        if code == "sociology":
            return 19 <= l.size < 32
        if code == "demography":
            return 13 <= l.size <= 18 and l.bold
        return False

    parts = aligned([l for l in a.first if candidate(l)], wide=True)
    if code == "media" and parts:
        # A congress/date or an anniversary strapline can precede the title.
        # The running head, when available, corroborates the lower heading.
        running = key(" ".join(l.text for l in a.first if l.y < 120 and l.size <= 12))
        for n, row in enumerate(parts[1:], 1):
            if row.y - parts[n - 1].bottom > 12 and (
                re.match(r"К \d+-ЛЕТИЮ", parts[0].text)
                or (
                    len(key(row.text)) >= 12
                    and key(row.text) in running
                    and key(parts[0].text) not in running
                )
            ):
                parts = parts[n:]
                break
    if not parts and code == "hse":
        parts = [l for l in a.first if l.size == 12 and l.y < 200]
    if not parts and code == "society":
        parts = [l for l in a.first if l.size >= 22 and l.y < 200]
    if not parts:
        return []
    selected = [parts[0]]
    for line in parts[1:]:
        prior = selected[-1]
        if line.y - prior.bottom > max(10, prior.size * 0.9):
            break
        if line.size < prior.size - 1.6 and code not in ("media", "foresight", "world"):
            break
        if code == "society" and line.bold and not prior.bold:
            break
        if code == "society" and re.search(r"[А-ЯЁ]\.\s*[А-ЯЁ]\.\d*", line.text) and line.bold:
            break
        selected.append(line)
    return _subtitles(a, selected)


def title_value(a, rows):
    if not rows:
        return ""
    text = join((l.text for l in rows), article=a)
    # Resolve title-footnote marks only when matched to a note. A year,
    # part number or the numeric suffix of a technical term must survive.
    note_numbers = [
        m[1]
        for l in a.first
        if l.y > a.h * 0.45 and l.size <= 12 and (m := re.match(r"^(\d{1,3})\.?\s+[«А-ЯЁA-Z]", l.text))
    ]
    if a.profile == "sociology":
        footnotes = {
            l.text
            for l in a.rows(a.start)
            if l.y > a.h * 0.55 and l.size <= 8 and re.fullmatch(r"\d{1,2}", l.text)
        }
        for marker in sorted(footnotes, key=len, reverse=True):
            text = re.sub(r"(?<=[а-яёА-ЯЁ»).?!])" + marker + r"(?=[ ;.]|$)", "", text)
        if footnotes:
            text = re.sub(r";(?:\d{1,2};?)+$", "", text)
    for marker in sorted(set(note_numbers), key=len, reverse=True):
        if re.search(r"(?<=[а-яёА-ЯЁa-zA-Z»)?!])\s*" + marker + r"$", text):
            text = text[: -len(marker)].rstrip()
            break
        if re.search(r"COVID-19" + marker + r"$", text):
            text = text[: -len(marker)]
            break
    text = re.sub(r"(?<=[а-яёА-ЯЁ»)])\d{1,2}(?= Рецензия на книгу)", "", text)
    text = re.sub(r"^VR\s+", "", text)
    text = re.sub(r"\s*[*†]+\s*$", "", text).replace(" * ", " ")
    text = re.sub(r"[¹²³⁴⁵⁶⁷⁸⁹]$", "", text)
    # Some HSE notes begin with an unnumbered acknowledgement in the text layer.
    if a.profile == "hse" and any(
        l.size <= 9
        and l.y > a.h * 0.45
        and re.search(r"благодар|признател|материалы статьи|статьи обсуждал", l.text, re.I)
        for l in a.first
    ):
        text = re.sub(r"(?<=[а-яё])1$", "", text)
    if a.profile == "foresight" and re.search(r"[а-яё]{5,} [хы]\b", text):
        # A stressed glyph can be absent from the embedded layer.
        for l in a.ocr_lines(a.start):
            if (
                l.y < 180
                and key(l.text) != key(text)
                and re.fullmatch(re.escape(text).replace(r"\ х", "[ыи]х"), l.text)
            ):
                text = l.text
                break
    return clean(text)


def _english(text):
    return len(re.findall(r"[A-Za-z]", text)) >= 6 and not re.search(
        r"[\u0400-\u04ff]{2,}|https?://|@|www\.|ORCID|^\[|^(Abstract|References|Introduction|"
        r"Contents|Acknowledg[e]?ments|Conclusions?|Keywords)\b",
        text,
        re.I,
    )


def _english_citation(a):
    """Two-column citation on the title page, or a labelled translation."""
    if a.profile == "foresight":
        for text, _, span in english_citations(a, for_title=True):
            title = re.search(r"\(20\d\d\)\.?\s+(.+)", text)
            if title and _english(title[1]):
                return title[1].rstrip(" .,/"), span
    if a.profile == "informatics":
        for n, l in enumerate(a.first[:5]):
            if "Перевод статьи" not in l.text:
                continue
            rows = a.first[n : n + 5]
            for end, row in enumerate(rows[1:], 1):
                if not ENGLISH[a.profile].search(row.text):
                    continue
                text = join((r.text for r in rows[:end]), article=a).partition(":")[2].strip(" ./")
                title = re.sub(r"^(?:[\w'’-]+ (?:[A-Z][a-z]?\.\s*){1,3}(?:,\s*)?)+", "", text)
                if title != text and _english(title):
                    return title, rows[: end + 1]
    return "", []


def _media_subtitle(a, span):
    """Follow an attached subtitle across a change of weight or font size."""
    first = span[0]
    extra = []
    for row in a.lines(first.page):
        last = extra[-1] if extra else span[-1]
        if row.y <= last.y + 2:
            continue
        genre = re.fullmatch(r"Round Table Materials|Conference Report", row.text, re.I)
        if (
            row.y - last.bottom > (18 if genre else 8)
            or abs(row.x - first.x) > 5
            or not 13.8 <= row.size <= last.size + 0.5
            or not _english(row.text)
        ):
            break
        review = re.match(r"^REVIEW (?:FOR|OF)\b", row.text)
        if row.block != last.block and not review:
            break
        if not genre and not (row.text.isupper() and not row.bold):
            break
        if not (extra or genre or review or row.text.startswith("(") or last.text.endswith(".") and row.size >= 18):
            break
        extra.append(row)
        if genre:
            break
    text = " ".join(l.text for l in extra)
    if text.count("(") == text.count(")"):
        span.extend(extra)


def _english_title(a):
    # The second title is normally beside the English abstract. Take only a
    # contiguous display band and reject running headers, names and headings.
    code = a.profile
    limits = {
        "society": (13.8, 22.5),
        "media": (13.8, 32),
        "foresight": (20, 27),
        "hse": (13.5, 15),
        "corporate": (13.8, 15),
        "sociology": (21, 25),
        "demography": (11, 16),
        "informatics": (17, 25),
    }
    if code not in limits:
        return "", []
    if code == "media" and (len(a.first) < 8 or any(len(l.text) > 850 for l in a.first)):
        for page in range(a.count, max(a.start, a.count - 10), -1):
            for line in a.ocr_lines(page):
                if (
                    110 < line.y < 235
                    and 15 <= len(line.text) < 520
                    and line.text.isupper()
                    and _english(line.text)
                    and not re.match(r"ACKNOWLEDG|REFERENCES", line.text)
                ):
                    return line.text, [line]
    low, high = limits[code]
    for p in range(a.start + 1, a.count + 1):
        raw = a.pages[p - 1]["lines"]
        lines = []
        for row in raw:
            if code == "sociology" and re.fullmatch(r"(?:VR )?INTRODUCTORY REMARKS", row[-1]):
                return "INTRODUCTORY REMARKS", [Line(p, *row)]
            if not low <= row[4] <= high or row[0] < 26 or row[1] > a.h * 0.93:
                continue
            l = Line(p, *row)
            if code in ("media", "sociology", "demography") and not l.bold:
                continue
            if code == "corporate" and l.bold:
                continue
            if code == "demography" and (
                l.italic or l.size < 13 and (l.y > 180 or l.size < 11.8 and l.text != "FROM THE EDITOR")
            ):
                continue
            if code == "society" and not re.sub(r"’s\b|(?<=[A-Z][A-Z])s\b", "", l.text).isupper():
                continue
            if code == "media" and l.y < 105 and l.size < 25:
                continue
            if re.search(r"[\u0400-\u04ff]{2,}|^\[", l.text):
                continue
            lines.append(l)
        rows = aligned(lines, wide=True)
        for n, l in enumerate(rows):
            if not _english(l.text):
                continue
            if code == "demography" and (l.y > 105 or l.size < 13 and l.y > 74):
                continue
            span = [l]
            for row in rows[n + 1 :]:
                if abs(row.size - l.size) > 1.1 or row.y - span[-1].bottom > l.size * 0.75:
                    break
                span.append(row)
            if code == "demography":
                # A digest can open several sections with other papers' English
                # titles. Their next line is a bracketed reference, not a byline.
                following = next((r for r in a.lines(p) if r.y > span[-1].y + 2), None)
                if following and following.y - span[-1].bottom < 16 and re.match(
                    r"^\[.+\((?:19|20)\d{2}\)", following.text
                ):
                    continue
            if code == "media":
                _media_subtitle(a, span)
            text = join((r.text for r in span), article=a).strip("*† ")
            if code == "foresight" and any(r.text == "СЕКЦИЯ" for r in getattr(a, "title_rows", ())):
                span = [
                    r for r in a.lines(p) if 12 <= r.size <= 21 and abs(r.y - l.y) < 75 and not cyr(r.text)
                ]
                text = join((r.text for r in span), article=a)
            if 11 < len(text) < 550 and _english(text):
                return text, span
    return _english_citation(a)


def _clean_english(a, text, proof):
    # Isolated Cyrillic lookalikes and superscript footnote numbers can remain
    # in a visually Latin title because of the PDF's font encoding.
    text = text.translate(str.maketrans("АВЕКМНОРСТХаеорсху", "ABEKMHOPCTXaeopcxy"))
    if re.search(r"(?<=[A-Za-z)])\d{1,2}$", text):
        for row in a.rows(proof[0].page):
            note = re.match(r"^(\d{1,2})\s+[А-ЯЁA-Z]", row.text)
            if row.y > a.h * 0.55 and note and text.endswith(note[1]):
                text = text[: -len(note[1])]
                break
    return clean(text.replace(" * ", " "))


def apply(a, meta):
    rows = band(a)
    a.title_rows = rows
    value = title_value(a, rows)
    if value and cyr(value) and 3 <= len(value) < 600:
        a.set(meta, "title", value, rows, "ru_printed_title")
    if a.start > 1:
        folios = [l for l in a.first if l.y > a.h * 0.90 and l.text.isdigit()]
        if folios:
            first = int(folios[0].text)
            a.set(meta, "pages", "%d-%d" % (first, first + a.count - a.start), folios[0], "ru_article_folios")
    if a.profile == "world" and not rows and any("Уважаемые коллеги!" in l.text for l in a.first[:4]):
        a.absent(meta, "title", "编者致辞直接以称呼起文，未单列题名。", "ru_editorial_greeting")
    secondary, proof = _english_title(a)
    if secondary:
        secondary = _clean_english(a, secondary, proof)
        a.set(meta, "title_en", secondary, proof, "ru_printed_title_en")
    elif meta.get("title_en"):
        a.clear(meta, "title_en", "ru_no_english_title_band")
    return rows
