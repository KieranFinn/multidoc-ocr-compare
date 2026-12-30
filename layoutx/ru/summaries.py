"""Recover abstract spans between printed boundaries, including unlabeled leads."""

from __future__ import annotations

from dataclasses import replace
import re
from .source import aligned, join, cyr, key

HEAD = re.compile(r"^[*#\s]*(?:[АA]ннотация|Резюме|Реферат)(?=$|[:.\s—])[*—.\s:]*", re.I)
EN = re.compile(r"^[*#\s]*(?:Abst?ract\d?|Summary)(?=$|[:.\s—])[*—.\s:]*", re.I)
STOP = re.compile(
    r"^(?:(?:\d{1,2}\.?\s*)?(?:введение|вводная часть|литература|заключение|introduction)\s*$|"
    r"ключевые\s+[cс]лова|key\s*words?\s*[:.]|JEL[:\s]|УДК\b|©|цитирование:|для цитирования|"
    r"список (?:литературы|источников)|благодарности\b|сведения об авторах|(?:for )?citation[:.]|"
    r"статья (?:поступила|принята)|references$|DOI\s*[:.]|E-mail\s*:|_{4,}|графическая аннотация|"
    r"(?:исследование|статья|работа) (?:выполнен[ао]|подготовлен[ао]) (?:при поддержке|за сч[её]т|в рамках))",
    re.I,
)


def _printed_wraps(parts):
    """Distinguish duplicated break marks from compounds at a line end."""
    merged = []
    for part in parts:
        if merged and re.search(r"[а-яё]--$", merged[-1]) and re.match("[а-яё]", part):
            merged[-1] = merged[-1][:-1]
        prefix = re.search(r"\b([а-яёa-z]+)-$", merged[-1], re.I) if merged else None
        suffix = re.match(r"([а-яёa-z]+)", part)
        if prefix and suffix:
            first, last = prefix[1].casefold(), suffix[1]
            compound = first + "-" + last
            if (
                re.fullmatch(r"во-(?:первых|вторых)|в-(?:третьих|четвертых|четвёртых)", compound)
                or re.fullmatch(r"[a-z]{3,}-(?:based|added|objective|dimensional|industrial)", compound)
                or re.fullmatch(r"(?:intra|inter)-industry|ex-(?:ante|post)", compound)
                or re.search(r"[a-z]+-service-$", merged[-1], re.I) and last == "ratio"
            ):
                merged[-1] += part
                continue
        merged.append(part)
    return merged


def assemble(rows, *, article=None):
    """Keep PDF reading order inside each column, including printed drop caps."""
    if not rows:
        return ""
    parts = [l.text for l in rows]
    if len(parts) > 1 and len(parts[0]) == 1 and rows[0].size > 20:
        # Drop caps can also be a one-character preposition.
        second = parts[1].split()[0].lower()
        if parts[0] in "ВСУИКОЯА" and re.match(
            r"(?:стать|настоя|начале|мир|период|рамк|работ|связи|центр|услови|ходе|"
            r"качеств|перв|целях|послед|результа|основе|середин|рассматр|нов|"
            r"развит|контекст|связ|соврем|экономи|научн|област|данно|помощью|"
            r"прошл|целом|итоге|отлич|сравн|исследован|течени|после|на|"
            r"сфер|России|междунар|разны|различ|конце|одним|числе|кажд|противополож|"
            r"эпоху|принятии|фокусе|кризисных)",
            second,
            re.I,
        ):
            pass
        elif parts[0] == "A" and second in ("new", "number", "study", "growing", "key", "major", "large"):
            pass
        else:
            parts = [parts[0] + parts[1]] + parts[2:]
    if article is not None:
        parts = _printed_wraps(parts)
    text = join(parts, article=article)
    text = re.sub(r"\s+([,.;:!?%])", r"\1", text)
    return re.sub(r"^[:•. \-—]+", "", text).strip()


def _ocr(a, page):
    return len(a.pages[page - 1]["lines"]) < 8 or any(
        len(row[-1]) > 1250 for row in a.pages[page - 1]["lines"]
    )


def _stream(a, page):
    if _ocr(a, page):
        return a.ocr_lines(page)
    if a.profile == "informatics":
        return a.lines(page)
    if a.profile == "sociology":
        # The synopsis widens below an author sidebar of variable height. Classify
        # whole PDF blocks before merging words, so short final lines survive and
        # a biography on the same baseline cannot be joined to the abstract.
        rows = a.rows(page)
        main = {l.block for l in rows if l.end > a.w * 0.46 or l.x > 145}
        return aligned(l for l in rows if l.block in main)
    return a.rows(page)


def _between(a, start, end, allow):
    selected = []
    for p in range(start[0], end[0] + 1):
        for l in _stream(a, p):
            if not start <= (p, l.y) < end or not allow(l):
                continue
            if re.match(r"^(?:_+|©|Выпуск №|Issue №|DOI:|E-mail:)", l.text, re.I):
                continue
            if STOP.match(l.text) and selected:
                return selected
            if l.text.isdigit() and len(l.text) < 5 and (l.y < a.h * 0.13 or l.y > a.h * 0.88):
                continue
            selected.append(l)
    return selected


def _marked(a, head, stop, english=False):
    profile = a.profile
    prefix = EN if english else HEAD
    rest = prefix.sub("", head.text)
    proof = []
    if rest:
        proof.append(replace(head, text=rest))
    start = (head.page, head.y + 1)
    end = stop or (head.page, a.pages[head.page - 1]["h"] * 0.90)
    if profile == "world":
        end = (min(a.count, head.page + 1), a.h * 0.90)
    if profile == "foresight":
        end = (head.page, stop[1] - 2 if stop and stop[0] == head.page else a.h * 0.87)
    if profile == "sociology" and english:
        # A short standalone heading on the left is filtered out with the
        # author sidebar in _stream. Read the boundary before filtering.
        for p in range(head.page, end[0] + 1):
            for row in a.rows(p):
                if start < (p, row.y) < end and row.bold and re.fullmatch(
                    r"Acknowledg(?:e)?ments?[.:]?", row.text, re.I
                ):
                    end = (p, row.y)
    sidebar = (
        profile == "media"
        and head.x >= 145
        and head.size == 10
        and (not stop or a.terms["keywords_en" if english else "keywords"][1][0].x < 140)
    )
    if sidebar:
        end = (head.page, a.h * 0.9)
    if end < start:
        end = (head.page, a.h * 0.9)

    def allow(l):
        info = a.pages[l.page - 1]
        if profile == "corporate" and english and stop and head.page + 1 == stop[0]:
            # This layout carries the same 12 pt column across both margins.
            # The running title, rotated masthead and folio lie outside it.
            return (
                24 <= l.y < info["h"] * 0.96
                and 11.8 <= l.size <= 12.1
                and l.x > 60
                and l.bottom - l.y < 24
                and "©" not in l.text
            )
        if l.y > info["h"] * 0.92 or l.y < info["h"] * 0.051:
            return False
        if l.block < 0:
            return (
                l.y > 116
                and "©" not in l.text[:3]
                and not l.text.isdigit()
                and not l.text.startswith("The image contains")
            )
        if profile == "world":
            return l.size >= 10 and l.x >= 48 and l.y > 55 and not l.text.isdigit()
        if profile == "informatics":
            return (
                l.size >= (8.8 if english else 9.3)
                and 49 < l.y < info["h"] - 62
                and l.size < 12
                and l.x >= 48
                and not re.search(r"БИЗНЕС-ИНФОРМАТИКА|BUSINESS INFORMATICS", l.text)
            )
        if profile == "media":
            if l.size <= 10 and head.size >= 11 and (
                l.y > 700 or l.y > info["h"] * 0.78 and re.match(r"^\d+\s+См\.", l.text)
            ):
                return False
            if l.y > 690 and (
                l.size > 20 or re.search("Коммуникации.{1,3}Медиа|Communications.{1,3}Media|©", l.text, re.I)
            ):
                return False
            return (
                (l.page == head.page or l.y > 112)
                and l.size >= 9.8
                and (head.x < 150 or l.x > 136)
                and l.y < 765
            )
        if profile == "foresight":
            return (9.3 <= l.size <= 12.2 or l.size > 19 and len(l.text) == 1) and "@" not in l.text
        if profile == "corporate":
            return 11.5 <= l.size <= 12.5 and l.x > 45 and l.bottom - l.y < 24
        if profile == "sociology":
            return (
                l.y >= 57
                and 11.8 <= l.size <= 12.5
                and l.y < 792
                and "@" not in l.text
                and not re.search(r"^(?:gmail\.com|[\w.]+\.ru)$", l.text)
            )
        return True

    rows = _between(a, start, end, allow)
    if profile == "foresight":
        caps = [l for l in rows if l.size > 20 and len(l.text) == 1]
        if caps:
            rows = [caps[0]] + [l for l in rows if l not in caps]
    for l in rows:
        if l.page == head.page and l.block == head.block and l.text == head.text:
            continue
        if profile == "world" and (l.size > 11.3 or (l.y < 60 and l.page != head.page)):
            break
        if profile == "media" and (l.size >= 13 or l.text.startswith("[") and l.y < 120):
            break
        if profile == "media" and proof and proof[-1].text.endswith((".", "?", "!")) and re.match(
            r"^(?:Оригинал статьи опубликован\b|The original version of the article in English is:|"
            r"(?:The original article|Full English text of this article) was published (?:at|in)\b)",
            l.text,
            re.I,
        ):
            break
        if (
            profile == "media"
            and (not stop or sidebar)
            and proof
            and l.page == proof[-1].page
            and l.y - proof[-1].bottom > 9
        ):
            # Some English conference summaries have paragraph breaks but no
            # keyword list. An agenda heading starts a separate section.
            if not (
                english
                and not stop
                and not l.bold
                and l.block == proof[-1].block
                and l.size == proof[-1].size
                and abs(l.x - proof[-1].x) < 3
                and l.y - proof[-1].bottom <= 18
            ):
                break
        if profile == "media" and l.size == 10 and l.bold and len(l.text) < 80 and proof:
            break
        if profile == "media" and "@" in l.text or "©" in l.text[:3]:
            continue
        if STOP.match(l.text):
            break
        if proof and l.page == proof[-1].page and l.block == proof[-1].block and l.text == proof[-1].text:
            continue
        if l.block < 0:
            clean_text = re.split(
                r"(?i)(?:ключевые\s+[cс]лова|key\s*words?\s*[:.]|для цитирования:)", l.text
            )[0].strip()
            if clean_text:
                proof.append(replace(l, text=clean_text))
            if len(clean_text) < len(l.text):
                break
        else:
            proof.append(l)
    return proof


def _unmarked(a, stop):
    profile = a.profile
    y = max([l.bottom for l in a.title_rows + a.byline_rows if l.page == a.start] or [100])
    if profile == "school":
        if not a.title_rows:
            return []
        # The signatories of an editorial may occur below its introductory note.
        y = max(l.bottom for l in a.title_rows)
        y = max([l.bottom for l in a.byline_rows if l.page == a.start and l.y < y + 25] + [y])
        first = [l for l in a.first if l.y > y - 1 and l.size >= 9.5]
        first = first[next((i for i, l in enumerate(first) if len(l.text) > 12), len(first)) :]
        if (
            not first
            or not first[0].italic
            or re.match(
                r"^(?:\d+\W|тест|вариант|задани[ея]|задач[аи]|изучив материал|выберите|организаторы|психологический тест)",
                first[0].text,
                re.I,
            )
        ):
            return []
        lead = []
        for l in first:
            if not l.italic or l.y > a.h * 0.935:
                break
            lead.append(l)
        if "�" in assemble(lead):
            for line in a.ocr_lines(a.start):
                if abs(line.y - lead[0].y) < 12 and (m := re.match(r"\*([^*]{100,})\*", line.text)):
                    return [replace(line, text=m[1])]
            return []
        return lead if len(assemble(lead)) >= 110 else []
    if profile == "demography" and not stop:
        stop = (a.start, a.h * 0.84)
    if profile == "corporate" and not stop:
        intro = next((l for l in a.first if l.size >= 13 and l.y > y + 90 and l.x > 50 and cyr(l.text)), None)
        if intro:
            stop = (intro.page, intro.y)
    if profile == "foresight" and stop:
        # Earlier editions use an unlabelled left-hand abstract opposite
        # the author profiles and a separate, right-hand keywords column.
        return [
            l
            for l in a.rows(1)
            if 10.7 <= l.size <= 12.3
            and l.x < a.w * 0.46
            and l.end < a.w * 0.56
            and 260 < l.y < a.h * 0.90
            and not "@" in l.text
        ]
    if not stop or stop < (a.start, y) or stop[0] > a.start + 2:
        return []
    if profile == "society":
        return _between(
            a,
            (a.start, y - 2),
            stop,
            lambda l: (
                l.size >= 10.9
                and l.size <= 20
                and l.y > 43
                and l.y < a.h * 0.93
                and not (l.bold and re.match(r"^[А-ЯЁ]\.\s*[А-ЯЁ]\.\d+", l.text))
                and not l.text.startswith("ЖУРНАЛ «")
            ),
        )
    if profile == "hse":
        rows = _between(
            a,
            (a.start, y - 3),
            stop,
            lambda l: 9.7 <= l.size <= 10.4 and l.y >= (115 if l.page == a.start else 82) and l.x > 65,
        )
        if rows and not rows[-1].text.endswith((".", "!", "?")):
            last = rows[-1]
            formula = [
                l
                for l in a.rows(last.page)
                if l.block == last.block
                and 0 < l.x - last.end < 22
                and abs(l.y - last.y) < 5
                and re.fullmatch(r"[A-Za-zА-Яа-я]{1,3}\s*\.?", l.text)
            ]
            if len(formula) == 2:
                base, sub = sorted(formula, key=lambda l: l.x)
                if sub.size < base.size and base.text.endswith("."):
                    rows.append(replace(base, text=base.text.rstrip(" .") + "_" + sub.text + "."))
        return rows
    if profile == "corporate":
        credits = [
            l
            for l in a.first
            if l.y > y - 2
            and l.italic
            and re.match(r"^(?:Признательность|Статья подготовлена при|Благодарности)", l.text, re.I)
        ]
        if credits:
            y = max(l.bottom for l in credits)
        return _between(
            a,
            (a.start, y - 2),
            stop,
            lambda l: (
                11.8 <= l.size <= 12.1
                and l.y >= 24
                and l.x > 45
                and l.y < (a.pages[l.page - 1]["h"] * 0.96 if l.page < stop[0] else 745)
                and l.bottom - l.y < 24
                and "©" not in l.text
            ),
        )
    if profile == "sociology":
        # Side biographies can extend over multiple pages but never into the
        # italic synopsis column. Do not treat their bottom edge as the title.
        start = max([l.y for l in a.title_rows] or [80]) + 1
        return _between(
            a,
            (a.start, start),
            stop,
            lambda l: l.y >= 57 and (l.x > 145 or l.page > a.start) and 11.8 <= l.size <= 12.5 and l.y < 792,
        )
    if profile == "demography":
        lead = _between(a, (a.start, y - 1), stop, lambda l: 9.6 <= l.size <= 10.5 and l.italic)
        for i, l in enumerate(lead):
            if re.match(r"^В Круглом столе", l.text) and i > 0:
                return lead[:i]
        return lead
    return []


def _continued_ocr(a, line, text):
    """Separate a repeated running title and copyright from a merged OCR block."""
    headers = [l.text for l in a.ocr_lines(line.page) if l.text.startswith("[") and l.y < 106]
    footer = re.search(r"©\s*Коммуникации\.\s*Медиа\.\s*Дизайн", text)
    if not headers or not footer:
        return [replace(line, text=text)]
    first = replace(line, text=text[: footer.start()].strip())
    for l in a.ocr_lines(line.page + 1) if a.count > line.page else []:
        title = headers[0]
        if (
            len(title) > 30
            and len(l.text) > len(title)
            and l.text[len(title)] == " "
            and sum(a != b for a, b in zip(title, l.text)) <= 2
        ):
            continuation = l.text[len(headers[0]) :].strip()
            if continuation:
                return [first, replace(l, text=continuation)]
    return [first]


def _media_native(a, page):
    """Require a single native abstract and word list in the same PDF block."""
    matches = [
        part
        for row in a.rows(page)
        for part in re.findall(r"Abstract\s*:\s*(.*?)\s*Key\s*words?\s*:", row.text)
    ]
    return "".join(matches[0].split()) if len(matches) == 1 else ""


def _media_spelling(a, line):
    """Retain printed spellings when OCR silently edits a single word."""
    native = _media_native(a, line.page)
    ocr = "".join(line.text.split())
    if len(native) < 500 or native == ocr or native[:80] != ocr[:80] or native[-80:] != ocr[-80:]:
        return line
    if len(native) == len(ocr):
        changes = [(x, y) for x, y in zip(native, ocr) if x != y]
        if len(changes) == 1 and all(ch.isalpha() for ch in changes[0]):
            chars = iter(native)
            return replace(line, text="".join(ch if ch.isspace() else next(chars) for ch in line.text))
    elif 0 < len(ocr) - len(native) <= 3:
        # An extra short OCR word must be independently delimited. Everything
        # else, including punctuation and case, must match the full PDF span.
        options = []
        for word in re.finditer(r"(?<= )[a-z]{1,3} ", line.text):
            candidate = line.text[:word.start()] + line.text[word.end():]
            if "".join(candidate.split()) == native:
                options.append(candidate)
        if len(options) == 1:
            return replace(line, text=options[0])
    return line


def _media_body(a, line, text):
    """An OCR block can put the Abstract label between two body paragraphs."""
    parts = re.split(r"\s+(?:##\s*)?Abstract\s*:", text, flags=re.I)
    if len(parts) == 2 and parts[1].strip():
        combined = " ".join(part.strip() for part in parts)
        # Require the entire body between explicit native PDF boundaries,
        # preserving PDF punctuation and taking only the spacing from OCR.
        native = _media_native(a, line.page)
        if native.replace("’", "'") == "".join(combined.split()).replace("’", "'"):
            chars = iter(native)
            return "".join(ch if ch.isspace() else next(chars) for ch in combined)
    return parts[0]


def _media_translation(a, until):
    """Handle labelled OCR text merged with a journal footer, before any heuristics."""
    for p in range(max(a.start, until.page - 1), until.page + 1):
        rows = a.ocr_lines(p)
        for n, label in enumerate(rows[:-1]):
            if not EN.fullmatch(label.text) or label.y < 110:
                continue
            body = rows[n + 1]
            if (p, body.y) >= (until.page, until.y) or not re.search(
                r"©\s*Коммуникации\.\s*Медиа\.\s*Дизайн", body.text
            ):
                continue
            text = re.sub(
                r"^©\s*Коммуникации\.\s*Медиа\.\s*Дизайн,\s*Том\s+\d+,\s*(?:№|N°)\s*\d+,\s*20\d\d\s+",
                "",
                body.text,
            )
            proof = _continued_ocr(a, body, text)
            if (
                proof[-1].page == until.page
                and proof[-1].y < until.y
                and appropriate(assemble(proof), True)
                and all(
                    key(l.text) and "©" not in l.text and key(l.text) in key(" ".join(r.text for r in a.rows(l.page)))
                    for l in proof
                )
            ):
                return proof
            # There is a matching marked block, but the continuation could not be
            # verified. Do not let a subsequent heuristic accept the same text.
            return []
    return None


def _foresight_translation(a):
    """A conference report may close with a separate two-column English lead."""
    title = a.evidence.get("title_en", {})
    if a.count < 2 or title.get("page") != a.count or not re.search(
        r"\b(?:conference|symposium|forum)\b", title.get("quote", ""), re.I
    ):
        return []
    rows = a.rows(a.count)
    heading = [l for l in rows if l.bold and l.size >= 12 and l.y > a.h * 0.4 and not cyr(l.text)]
    if not heading or not any(re.search(r"\b(?:conference|symposium|forum)\b", l.text, re.I) for l in heading):
        return []
    y = max(l.bottom for l in heading)
    if not any(cyr(l.text) and len(l.text) > 20 and l.bottom < y for l in rows):
        return []
    band = [l for l in rows if y < l.y < a.h * 0.95]
    caps = [l for l in band if l.size > 20 and re.fullmatch("[A-Z]", l.text)]
    if len(caps) != 1 or caps[0].x > a.w * 0.25 or caps[0].y - y > 36:
        return []
    body = [l for l in band if l != caps[0]]
    if any(not 9.3 <= l.size <= 11.5 or l.bold or cyr(l.text) or STOP.match(l.text) for l in body):
        return []
    left = sorted((l for l in body if l.end < a.w * 0.52), key=lambda l: l.y)
    right = sorted((l for l in body if l.x > a.w * 0.5), key=lambda l: l.y)
    if len(left) + len(right) != len(body) or min(len(left), len(right)) < 5:
        return []
    if abs(left[0].y - right[0].y) > 10 or not right[-1].text.endswith((".", "!", "?")):
        return []
    return [caps[0], *left, *right]


def _demography_reply(a):
    """A short reply can have a translated lead but no keywords in either language."""
    page = a.evidence.get("title_en", {}).get("page")
    if not page or "keywords" in a.terms:
        return []
    rows = a.lines(page)
    for n, row in enumerate(rows):
        if not (9.6 <= row.size <= 10.5 and row.italic and n and 80 < row.y < 200):
            continue
        byline = rows[n - 1]
        if not (10.8 <= byline.size <= 12 and byline.text.isupper() and not cyr(byline.text)):
            continue
        band = []
        for l in rows[n:]:
            if not (9.6 <= l.size <= 10.5 and l.italic):
                if re.match(r"^\d+\s+[A-Z]", l.text) and l.size < 9 and appropriate(assemble(band), True):
                    return band
                break
            band.append(l)
    return []


def _english_intro(a, until):
    """Unlabelled translations set between the English byline and its own word list."""
    if not until or a.profile not in ("society", "hse", "demography"):
        return []
    pages = range(max(a.start, until.page - 1), until.page + 1)
    rows = [l for p in pages for l in a.lines(p) if (p, l.y) < (until.page, until.y - 2)]
    if a.profile == "demography":
        band = []
        for l in reversed(rows):
            if l.y < 55 or l.y > a.h * 0.92 or l.text.isdigit():
                continue
            if 9.6 <= l.size <= 10.5 and l.italic:
                band.append(l)
            elif band or len(l.text) > 10:
                break
        return list(reversed(band))
    low, high = (9.65, 10.45) if a.profile == "hse" else (11.6, 20.2)
    rows = [
        l
        for l in rows
        if l.y > 45
        and l.y < a.h * 0.94
        and not l.text.isdigit()
        and not re.match(r"(?i)^key\s*words?\s*[:.]", l.text)
        and (low <= l.size <= high or "@" in l.text)
    ]
    starts = []
    for n, l in enumerate(rows):
        if "@" in l.text or not re.match(r"^[A-Z0-9«“(]", l.text) or len(l.text) < 9:
            continue
        if a.profile == "society" and (l.x < 48 or l.x > 100):
            continue
        if a.profile == "hse" and l.x > 172:
            continue
        prev = rows[n - 1] if n else None
        if not prev or prev.page != l.page or l.y - prev.bottom > 5 or "@" in prev.text:
            starts.append(n)
    email = max((i for i, l in enumerate(rows) if "@" in l.text), default=-1)
    for n in starts:
        if n <= email:
            continue
        band = rows[n:]
        text = assemble(band)
        if text[:25].isupper() or re.search(r"(?i)\b(?:ph\.?d\b|supervisor\b)", text[:80]):
            continue
        if (
            re.search("[А-Яа-яЁё]{3}", text[:110])
            or re.search(r"https?://", text[:200])
            or re.match(r"^[A-Z][a-z-]+ [A-Z][a-z-]+ ?[-–—]", text)
        ):
            continue
        if re.search(
            r"(?i)(?:\b(?:Faculty|Department) of\b|^.{0,50}\b(?:student|professor|associate|postgraduate)\b|^.{0,38}\bUniversity\b)",
            text[:130],
        ):
            continue
        if appropriate(text, True) and len(text) <= 5600:
            return band
    return []


def find(a, english=False):
    values = a.terms.get("keywords_en" if english else "keywords")
    until = values[1][0] if values else None
    stop = (until.page, until.y - 2) if until else None
    pattern = EN if english else HEAD
    if english:
        if a.profile == "foresight" and not until:
            return _foresight_translation(a)
        if a.profile == "demography" and not until:
            return _demography_reply(a)
        if a.profile in ("hse", "demography", "society"):
            return _english_intro(a, until)
        if a.profile == "media":
            labels = r"[АA]ннотация|Abstract|Summary"
            if until and re.search(r"ОТ РЕДАКЦИИ\s*:", a.full, re.I):
                labels += r"|FROM THE EDITORIAL(?=\s*:)"
            pattern = re.compile(rf"^(?:{labels})(?=$|[:.\s—])[*—.\s:]*", re.I)
            if until and _ocr(a, until.page):
                translated = _media_translation(a, until)
                if translated is not None:
                    return translated
                # OCR can place "Abstract" at the end of a merged biography/text box.
                for p in range(max(1, until.page - 1), until.page + 1):
                    for l in a.ocr_lines(p):
                        if (p, l.y) >= stop:
                            continue
                        m = re.search(r"(?:\S+@\S+\s+|^)(The (?:article|paper|study) .{90,})", l.text, re.I)
                        if m:
                            raw = _media_body(a, l, m[1])
                            return _continued_ocr(a, l, raw)
        if not until:
            if a.profile != "media":
                return []
            pages = range(max(a.start, a.count - 5), a.count + 1)
        else:
            pages = range(max(a.start, until.page - 2), until.page + 1)
    else:
        pages = range(a.start, min(a.count, a.start + 4 if a.profile == "media" else a.start + 1) + 1)
    if a.profile == "society" and not english and not until:
        return []
    if not english and a.profile == "media":
        if _ocr(a, 1):
            for l in a.ocr_lines(1):
                label = re.search(r"(?i)аннотаци[яи]\s*[:.]\s*", l.text)
                if label and len(l.text) > 300:
                    s = re.split("Ключевые слова", l.text[label.end() :], flags=re.I)[0]
                    if len(s) > 100:
                        return _continued_ocr(a, l, s.strip())
                if l.y < 105 and l.text.startswith("Статья посвящена") and "аннотация" in a.full.lower():
                    return _continued_ocr(a, l, l.text)
        pattern = re.compile(
            r"^(?:[АA]ннотация|Резюме|Реферат|ОТ РЕДАКЦИИ|Abstract)(?=$|[:.\s—])[*—.\s:]*", re.I
        )
    if not english and a.profile in ("school", "society", "hse", "corporate", "sociology", "demography"):
        return _unmarked(a, stop)
    for p in pages:
        for line in _stream(a, p):
            if pattern.match(line.text) and (
                not english
                or not stop
                or (p, line.y) < stop
                or (a.profile == "media" and line.x > 145 and until.x < 140 and p == until.page)
            ):
                if english and stop and p < until.page and a.profile == "foresight":
                    continue
                if a.profile == "society" and not english:
                    continue
                proof = _marked(a, replace(line, text=pattern.sub("", line.text)), stop, english)
                if not english and EN.match(line.text) and not cyr(assemble(proof)):
                    continue
                if english and not appropriate(assemble(proof), True):
                    continue
                if len(assemble(proof)) >= 44:
                    return proof
    if english and a.profile == "sociology" and until:
        rows = _stream(a, until.page)
        intro = next(
            (
                l
                for l in rows
                if l.x > 145 and l.y < until.y and re.match("This (?:review|article|paper) ", l.text)
            ),
            None,
        )
        if intro:
            return _between(
                a, (intro.page, intro.y), stop, lambda l: 11.8 <= l.size <= 12.5
            )
    if not english:
        return _unmarked(a, stop)
    return []


def appropriate(s, english):
    letters = sum(ch.isalpha() for ch in s)
    ratio = len(re.findall("[А-ЯЁа-яё]", s)) / max(1, letters)
    return (
        len(s) >= 45
        and len(s) < 8000
        and (ratio < 0.07 if english else ratio > 0.42 or s.startswith("Рецензия на:"))
        and not re.search(r"[\w.]+@[\w.-]+\.[a-z]{2,}", s, re.I)
        and len(re.findall(r"\w+", s)) > 6
    )


def _absence(a, meta):
    """Require an independently readable opening plus a negative full-text check."""
    title = (meta.get("title") or {}).get("value") or ""
    if not a.readable_front:
        return
    if re.match("ПАМЯТКА ДЛЯ АВТОРОВ", title, re.I):
        return "投稿须知中的摘要字样是格式要求，原文未为本稿单列摘要。"
    if a.has_text(r"\b(?:[аa]ннотация|резюме|реферат)\s*[:.]|\b[аa]ннотация\b"):
        return
    if a.profile == "school":
        return "教学或栏目材料，核对篇首和全文后未见独立的俄文摘要或提要。"
    if a.profile == "media" and re.search("РАСШИФРОВКА ВЫСТУПЛЕНИЯ", a.full, re.I):
        return "发言实录在署名后直接进入讲话，未单列俄文摘要。"
    if a.terms.get("keywords"):
        return
    if a.profile == "media" and a.has_text(r"\bAbstract\s*[:.]"):
        return "原刊另附英文摘要，俄文部分直接进入正文，未单列俄文摘要。"
    if a.profile in ("society", "media", "foresight", "hse", "world", "corporate", "sociology", "demography"):
        return "核对题名、署名后的正文起点及全文，未见单列的俄文摘要。"


def _hse_math(a, row):
    """Restore subscript and superscript fragments skipped by baseline alignment."""
    text = row.text
    end = re.search(r"\b([A-Za-z])\s+\.$", text)
    groups = list(re.finditer(r"\(\s*([a-zA-Z])\s*\)", text))
    if not end and not groups:
        return row
    raw = [
        l for l in a.rows(row.page) if l.block == row.block and abs(l.y - row.y) < 8
        and row.x - 1 <= l.x < row.end + 1
    ]
    if end:
        bases = [l for l in raw if l.italic and l.text == end[0]]
        if len(bases) == 1:
            b = bases[0]
            subs = [
                l for l in raw if l.italic and b.x < l.x < b.end and l.y > b.y + 3
                and l.size < b.size * 0.8 and re.fullmatch("[a-z]{1,3}", l.text)
            ]
            if len(subs) == 1:
                return replace(row, text=text[:end.start()] + end[1] + "_" + subs[0].text + ".")
    if not groups:
        return row
    bases = sorted((l for l in raw if l.italic and re.fullmatch("[a-zA-Z]", l.text)), key=lambda l: l.x)
    if [l.text for l in bases] != [m[1] for m in groups]:
        return row
    for m, base in reversed(list(zip(groups, bases))):
        marks = [
            l for l in raw if re.fullmatch(r"\*{1,2}", l.text) and abs(l.x - base.end) < 2
            and l.size < base.size * 0.8 and l.bottom < base.bottom - 2
        ]
        if len(marks) == 1:
            raised = "^*" if marks[0].text == "*" else "^{**}"
            text = text[:m.start()] + "(" + base.text + raised + ")" + text[m.end():]
    return replace(row, text=text)


def _school_marker(a, value):
    """Recover a control-encoded note number only with matching page evidence."""
    if value.count("\x04") != 1:
        return value
    left, right = value.split("\x04")
    if min(len(left), len(right)) < 20 or not right.startswith("."):
        return value
    rows = a.ocr_lines(a.start)
    pattern = re.compile(re.escape(left) + r"([1-9]\d?)" + re.escape(right))
    for row in rows:
        if match := pattern.search(row.text):
            if any(l.text.startswith(match[1] + " См.") and l.y > row.y for l in rows):
                return match[0]
    return value


def apply(a, meta):
    for english in (False, True):
        field = "abstract_en" if english else "abstract"
        proof = find(a, english)
        if english and a.profile == "hse":
            proof = [_hse_math(a, row) for row in proof]
        if english and a.profile == "media" and len(proof) == 1 and proof[0].block < 0:
            proof = [_media_spelling(a, proof[0])]
        value = assemble(proof, article=a)
        if a.profile == "school" and not english:
            value = _school_marker(a, value)
        if appropriate(value, english):
            rule = "ru_abstract_en" if english else "ru_abstract"
            if english and a.profile in ("demography", "foresight") and "keywords_en" not in a.terms:
                rule = "ru_translated_lead"
            if english and a.profile == "media" and any(
                re.fullmatch(r"FROM THE EDITORIAL\s*:", l.text, re.I)
                and 0 < proof[0].y - l.y <= 40 for l in a.lines(proof[0].page)
            ):
                rule = "ru_editorial_lead_en"
            if not english and a.profile in (
                "school",
                "hse",
                "society",
                "corporate",
                "sociology",
                "demography",
            ):
                rule = "ru_printed_lead"
            a.set(meta, field, value, proof, rule)
            meta[field]["from_tail"] = proof[0].page > a.start + 2
        elif not english:
            non_russian = not proof or len(re.findall("[А-Яа-яЁё]", value)) < len(value) * 0.08
            reason = _absence(a, meta) if non_russian else None
            if reason:
                a.absent(meta, field, reason, "ru_no_abstract_band")
            else:
                a.clear(meta, field, "ru_unresolved_abstract")
                a.flags[field] = "摘要区内容或版面需核对。"
        else:
            a.clear(meta, field, "ru_reject_wrong_summary")
