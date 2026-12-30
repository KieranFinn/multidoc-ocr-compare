"""Select a printed Russian title band by typography and surrounding roles."""

import re
from dataclasses import replace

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


def _media_ocr_review(a, main, label):
    """Use the review line before a merged OCR byline, corroborated by the PDF."""
    row = next((r for r in a.ocr_lines(main.page) if r.y > main.bottom - 2), None)
    if not row or row.y - main.bottom > 26 or abs(row.x - main.x) > 4:
        return [main]
    # The unified text can include the previous page's footer. Independent
    # readings retain the original newline separating the authors.
    block = a.ocr(main.page)["unified"][-row.block - 1]
    readings = {}
    for channel, parts in block.get("members", {}).items():
        if not parts:
            continue
        first = (parts[0].get("text") or "").partition("\n")[0]
        first = clean(re.sub(r"(?:\^\{\d+\}|<sup>\d+</sup>|[¹²³⁴⁵⁶⁷⁸⁹]+)$", "", first))
        if first.startswith(label) and first.isupper() and re.search(r"\b(?:19|20)\d{2}\.?$", first):
            readings.setdefault(first, set()).add(channel)
    for text, channels in readings.items():
        if len(channels) >= 2 and any(key(r.text).startswith(key(main.text + text)) for r in a.lines(main.page)):
            return [main, replace(row, text=text)]
    return [main]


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
        rows = [l for l in a.first if l.y < 147 and l.size >= 12]
        date = next((l for l in a.first if rows and l.y > rows[-1].bottom - 2), None)
        if (
            date
            and date.y - rows[-1].bottom < 12
            and abs(date.x + date.end - a.w) < 14
            and 11 <= date.size <= 13
            and re.fullmatch(r"\d{1,2}[–−-]\d{1,2} [а-яё]+ (?:19|20)\d{2} г\.", date.text)
        ):
            rows.append(date)
        return rows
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
    # A book's authors can be printed between its English title and the
    # review label. Never take an ordinary "By ..." line as a subtitle.
    later = [r for r in a.lines(first.page) if r.y > span[-1].y + 2]
    if len(later) >= 3:
        credit, label, reviewer = later[:3]
        if (
            re.match(r"^By\s+\S", credit.text, re.I)
            and re.fullmatch(r"\(book review\)", label.text, re.I)
            and credit.block == label.block == span[-1].block
            and credit.bold and not label.bold
            and 13 <= credit.size <= 15 and 11 <= label.size <= 13
            and abs(credit.x - first.x) < 4 and abs(label.x - first.x) < 4
            and abs(credit.y - span[-1].bottom) < 5 and abs(label.y - credit.bottom) < 5
            and reviewer.bold and reviewer.block != label.block and reviewer.x > label.x + 45
        ):
            cited = key("Рецензия на " + credit.text[3:] + " ".join(r.text for r in span))
            if cited in key(" ".join(r.text for r in a.first)):
                span.extend([credit, label])
                return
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


def _sociology_subtitle(a, span):
    """Mirror a printed Russian subtitle only when the English page prints its own band."""
    russian = " ".join(r.text for r in a.title_rows)
    last = span[-1]
    later = [r for r in a.lines(last.page) if r.y > last.bottom - 2]
    if not russian or not later or later[0].y - last.bottom > 22:
        return
    first = later[0]
    if (
        first.bold
        and 13 <= first.size <= 14
        and abs((first.x + first.end) - (last.x + last.end)) < 6
        and re.fullmatch(r"\d{1,2} [A-Za-z]+ \d{4} [—–-] \d{1,2} [A-Za-z]+ \d{4}", first.text)
        and re.findall(r"\d+", first.text) == re.findall(r"\d+", russian)
    ):
        span.append(first)
        return
    review = bool(
        re.search(r"Рецензия на книгу\b", russian, re.I)
        and re.match(r"Book review\s*:", first.text, re.I)
    )
    if not review and not re.search(r"конференци|семинар", russian, re.I):
        return
    # A single narrow-spaced, left-aligned block ends before the author and
    # abstract columns. Stop even if the next column shares a font size.
    extra = []
    for row in later:
        if row.block != first.block:
            break
        if abs(row.x - span[0].x) > 4 or (extra and row.y - extra[-1].bottom > 4):
            return
        if review:
            if row.bold or not 11.8 <= row.size <= 12.2:
                return
        elif not (row.bold and 13 <= row.size <= 14.2 or row.italic and 11.8 <= row.size <= 12.2):
            return
        extra.append(row)
    subtitle = " ".join(r.text for r in extra)
    years = re.findall(r"\b(?:19|20)\d{2}\b", subtitle)
    if not any(year in russian for year in years) or not _english(subtitle):
        return
    if review or re.search(r"\b(?:Conference|Seminar)\b", " ".join(r.text for r in span + extra), re.I):
        span.extend(extra)


def _demography_subtitle(a, span, row):
    """A smaller bold event line can precede the English abstract."""
    if not (
        row and row.bold and not row.italic and 11 <= row.size < 13
        and abs(row.x - span[0].x) <= 4 and 0 <= row.y - span[-1].bottom < 14
        and re.match(r"^(?:Round table|Conference|Seminar|Symposium)\b", row.text, re.I)
    ):
        return
    russian = " ".join(r.text for r in a.title_rows)
    date = re.search(r"\(((?:19|20)\d{2})\)(\d{1,2})?$", row.text)
    if not date or date[1] not in russian or not re.search(
        r"круглый стол|конференци|семинар|симпозиум", russian, re.I
    ):
        return
    if date[2]:
        # Footnote numbers are removed only when both the PDF's raised glyph
        # and the corresponding note on this page identify the same marker.
        base = row.text[: date.start(2)]
        marks = a.pages[row.page - 1].get("note_markers", {})
        if not any(marker == date[2] and plain == base for marker, plain in marks.values()):
            return
        if not any(r.y > a.h * 0.55 and r.text.startswith(date[2] + " ") for r in a.lines(row.page)):
            return
        row = replace(row, text=base)
    span.append(row)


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
                    span = _media_ocr_review(a, line, "REVIEW FOR THE BOOK:")
                    return join((r.text for r in span), article=a), span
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
                _demography_subtitle(a, span, following)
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


def _translated_heading(a, cover):
    """A translation editor's preface may have a separate display title.

    Require the translated paper's own byline and abstract, and corroborate
    its heading and author with the running head on the very first page.
    Keep the original article pagination, which includes the introduction.
    """
    if a.profile != "media" or not cover or cover[0].page != 1:
        return None
    if not any(
        re.fullmatch(r"\(?научный редактор перевода\)?", row.text, re.I)
        and 0 <= row.y - cover[-1].bottom < 100 for row in a.first
    ):
        return None
    if any(re.match(r"^Аннотация\s*:", r.text, re.I) for r in a.first):
        return None
    running = {key(r.text) for r in a.first if r.y < 105 and 9 <= r.size <= 12}
    matches = []
    for page in range(2, min(a.count, 8) + 1):
        rows = a.lines(page)
        for n, row in enumerate(rows[:-1]):
            if not (
                110 < row.y < 320 and row.bold and 14 <= row.size <= 18
                and cyr(row.text) and row.text.isupper() and key(row.text) in running
            ):
                continue
            author = rows[n + 1]
            if not (
                author.bold and 10 <= author.size < row.size and key(author.text) in running
                and re.fullmatch(r"[А-ЯЁ][а-яё-]+\s+(?:[А-ЯЁ]\.\s*){1,2}", author.text)
                and 0 <= author.y - row.bottom < 55
            ):
                continue
            below = [r for r in rows[n + 2:] if author.y < r.y < author.y + 300]
            if any(re.match(r"^Переводчик(?:и)?\s*:", r.text, re.I) for r in below) and any(
                re.match(r"^Аннотация\s*:", r.text, re.I) for r in below
            ):
                matches.append([row])
    return matches[0] if len(matches) == 1 else None


def apply(a, meta):
    rows = band(a)
    a.title_rows = rows
    # A shared review/byline OCR block is evidence for the text only. Keep
    # the byline search boundary above it so the first affiliation survives.
    proof = rows
    if a.profile == "media" and len(rows) == 1 and rows[0].block < 0:
        proof = _media_ocr_review(a, rows[0], "РЕЦЕНЗИЯ НА:")
    translation = _translated_heading(a, proof)
    if translation:
        proof = translation
    value = title_value(a, proof)
    if value and cyr(value) and 3 <= len(value) < 600:
        rule = "ru_translated_title" if translation else "ru_printed_title"
        a.set(meta, "title", value, proof, rule)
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
        if a.profile == "sociology":
            # The subtitle can itself be a multilingual bibliographic citation.
            # Preserve its original script instead of transliterating initials.
            extended = proof.copy()
            _sociology_subtitle(a, extended)
            if len(extended) > len(proof):
                extra = join((r.text for r in extended[len(proof) :]), article=a)
                if len(secondary) + 1 + len(extra) < 550:
                    secondary, proof = secondary + " " + extra, extended
        a.set(meta, "title_en", secondary, proof, "ru_printed_title_en")
    elif meta.get("title_en"):
        a.clear(meta, "title_en", "ru_no_english_title_band")
    return rows
