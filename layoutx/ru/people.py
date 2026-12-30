"""Byline, affiliation marks and author notes, with original page coordinates."""

import re
from dataclasses import replace

from .source import aligned, clean, cyr, join, key

CAP = r"[А-ЯЁA-Z]"
WORD = r"[А-ЯЁA-Z][А-ЯЁа-яёA-Za-zÀ-ž’'‑-]+"
INITIALS = rf"(?:(?:{CAP}[а-яё]?\.\s*){{1,3}}|[А-ЯЁ]{{2}}\.\s*)"
PERSON = re.compile(rf"(?<!\w)(?:{INITIALS}{WORD}|{WORD}(?:\s+\({WORD}\)|\s+{WORD})?\s*{INITIALS})")
MARK = re.compile(r"^\s*([0-9*†¹²³⁴⁵⁶⁷⁸⁹]+|[a-hа-д](?:[;,]\s*[a-hа-д])*)(?![\w.])")
LABEL = re.compile(
    r"^(?:Аннотаци|Ключевые слова|Abstract|Keywords|Резюме|Введение|В статье|Статья посвящена|Научн.*руководител)",
    re.IGNORECASE,
)
NO_PERSON = re.compile(
    r"автор(ы|ах|ов)|стать[яи]|введени|содержани|ключев|библиографи|рекомендац|материал[ыа]|обзор|содержани|реферат|памятка|круглый стол|обращение|предисловие|интервью|мнения|рецензия",
    re.IGNORECASE,
)


def _names(s, full=False):
    s = clean(s).strip("•,; ")
    if re.fullmatch(r"[А-ЯЁ]\.\s*(?:де|Аль)\s+[А-ЯЁ][а-яё]+", s):
        return [(s, [])]
    s = re.sub(r"(?<=[а-яё])([a-h](?:[;,]\s*[a-h])*)$", r" \1", s)
    s = re.sub(r"^(?:Интервьюер|Автор|Авторы)\s*:\s*", "", s, flags=re.IGNORECASE)
    if re.match("Рецензия на|Научный руководитель:|Статья подготовлена", s, re.IGNORECASE):
        return []
    if full and "," in s and not re.search(r"[a-h],[a-h]", s):
        return [pair for part in s.split(",") for pair in _names(part, True)]
    if full and re.fullmatch(rf"{WORD}\s+{CAP}\.\s*{WORD}", s):
        return [(s, [])]
    if not s or LABEL.match(s) or re.search("https|@|://", s):
        return []
    found = []
    for match in PERSON.finditer(s):
        name = match[0].strip().replace(" .", ".")
        if not cyr(name) or NO_PERSON.search(name) or re.fullmatch(r"[А-ЯЁ]{3,}\.", name):
            continue
        mark = MARK.match(s[match.end() :])
        found.append((name, [mark[1]] if mark else []))
    if not found and full:
        for part in re.split(r"\s*[,;•]\s*|\s+и\s+", re.sub(r"([a-h])[;,]\s*([a-h])\b", r"\1/\2", s)):
            part = re.sub(r"^(?:[0-9*]+|и )\s*", "", part).strip(" ,;.*†")
            codes = re.search(
                r"(?:\s+([a-hа-в](?:/[a-h])*)|([0-9¹²³⁴⁵⁶⁷⁸⁹]+)|(?<=[а-яё])(I{1,3}|IV|V|VI))$", part
            )
            if codes:
                part = part[: codes.start()].rstrip()
            if (
                cyr(part)
                and re.fullmatch(rf"{WORD}(?:\s+(?:{WORD}|[а-яё]{{1,4}})){{1,6}}", part)
                and not NO_PERSON.search(part)
                and not re.search(r"ВШЭ|УНИВЕРСИТЕТ|ГЛАВНЫЙ|Редакция|Институт |Форсайт|Статистик|МИОО", part)
            ):
                found.append((part, codes[0].strip().split("/") if codes else []))
    return found


def bylines(a):
    profile = a.profile
    rows = a.title_rows
    top = rows[0].y if rows else 0
    below = rows[-1].bottom - 3 if rows else 0
    first = a.first
    if profile == "school":
        lines = [l for l in first if 9.5 <= l.size <= 11 and l.bold and l.y < top and cyr(l.text)]
        side = [
            l
            for l in a.rows(1)
            if l.x < 127
            and 7.8 <= l.size <= 9.2
            and l.bold
            and re.fullmatch("[А-ЯЁ-]{2,},?", l.text)
            and l.y > 60
        ]
        if len(side) >= 3:
            side.sort(key=lambda l: l.y)
            lines.append(replace(side[0], text=" ".join(x.text for x in side[:3]), bottom=side[2].bottom))
        return lines
    if profile == "sociology":
        lines = [l for l in first if 11 < l.size < 15 and l.y < top and l.bold and l.y > 50]
        if not lines:
            for l in first:
                if l.bold and l.x < 135 and l.size < 12 and re.match(r"^[А-ЯЁ-]{2,}\s+[А-ЯЁ][а-яё]+", l.text):
                    lines.append(replace(l, text=l.text.split("(")[0].strip()))
        return lines
    if profile == "world" and not rows:
        return [l for l in a.lines(a.count)[-6:] if "редактор" not in l.text.lower() and len(l.text) < 42]
    if profile == "demography" and any("ОБРАЩЕНИЕ ГЛАВНОГО" in l.text for l in first[:2]):
        return first[-1:]
    if profile == "media" and len(first) < 8:
        return [l for l in a.ocr_lines(1) if 32 < l.y < 90 and l.text.startswith("[")]
    if profile == "foresight" and rows and rows[0].block < 0:
        return [l for l in a.ocr_lines(1) if 80 < l.y < 250 and len(l.text) < 95]
    if not rows:
        return []
    candidates = []
    for l in first:
        if l.y < below or l.y > a.h * 0.9 or l.x < 28 or l.end - l.x < 3:
            continue
        if LABEL.match(l.text) and not (
            l.text.lower().startswith("научн") or (profile == "media" and l.x < 280 and below < 280)
        ):
            break
        if profile == "media" and re.match(
            r"(?i)^(?:переводчик|перевод с |интервью брала|книга:|^абстракт:|литература\b)", l.text
        ):
            break
        if profile == "media" and candidates and l.text.casefold() == "интервьюер:":
            break
        if profile == "media" and re.search(r"(?i)\bпод ред\.|\b(?:издательств[оа]|изд\.)\s", l.text):
            continue
        if (
            profile == "society"
            and 9.4 <= l.size <= 18.3
            and l.bold
            and l.y < below + 95
            and not (
                ":" in l.text
                and re.search("интервью|встреча|беседа|круглый стол", join(x.text for x in rows), re.IGNORECASE)
            )
        ):
            candidates.append(l)
        if (
            profile == "media"
            and (l.bold or l.italic and l.y < below + 20)
            and 9.8 <= l.size < 13.5
            and l.y < below + 390
        ):
            candidates.append(l)
        if profile == "foresight" and 10.8 <= l.size <= 13.5 and (l.bold or l.y < below + 100):
            candidates.append(l)
        if profile == "hse" and 11.8 <= l.size <= 12.5 and l.y < below + 80:
            candidates.append(l)
        if profile == "world" and 13.8 <= l.size <= 15.3 and l.italic:
            candidates.append(l)
        if profile == "corporate" and 11.8 <= l.size < 13 and l.italic and l.y < below + 100:
            candidates.append(l)
        if profile == "demography" and 10.8 <= l.size <= 12.1 and l.y < below + 75 and l.text.isupper():
            candidates.append(l)
        if profile == "informatics" and 11.8 <= l.size <= 15.5:
            candidates.append(l)
    if profile in ("society", "hse", "corporate", "demography"):
        candidates = aligned(candidates, wide=True)
    if (
        profile == "media"
        and any(l.x > a.w * 0.5 for l in candidates)
        and all(l.end < a.w * 0.52 or l.x > a.w * 0.5 for l in candidates)
    ):
        candidates.sort(key=lambda l: (l.x > a.w * 0.5, l.y))
    return candidates


_SCHOOL_CREDIT = re.compile(
    r"^(?:Материал|Задания (?:олимпиады|по [а-яё-]+)) подготовил[аи]?\b\s*:?\s*", re.IGNORECASE
)
_SCHOOL_REFS = re.compile(
    r"^(?:Список (?:(?:использованной |рекомендуемой )?литературы|(?:использованных )?источников)"
    r"|Литература|Библиография|Библиографический список|References)\s*[:.]?$",
    re.IGNORECASE,
)
_SCHOOL_NAME = r"(?:[А-ЯЁ]\.\s*){1,3}[А-ЯЁ][а-яёА-ЯЁ-]+[0-9¹²³⁴⁵⁶⁷⁸⁹*†]*"
_SCHOOL_LIST = re.compile(rf"{_SCHOOL_NAME}(?:\s*[,;]\s*{_SCHOOL_NAME})*[,;.]?")


def _school_section_credits(a):
    """Each subject can have a separate, explicitly signed list of compilers."""
    found = []
    for page in range(a.start, a.count + 1):
        lines = a.lines(page)
        for pos, label in enumerate(lines):
            if _SCHOOL_REFS.fullmatch(label.text):
                return found
            match = _SCHOOL_CREDIT.match(label.text)
            if not match:
                continue
            # A credit may start on the label line. Continue only a visibly
            # unfinished list on the same page, never scan the next exercise.
            previous = label
            for row in lines[pos:]:
                if row.y - previous.y > 2.4 * previous.size:
                    break
                names = row.text[match.end() :] if row is label else row.text
                if not names and row is label:
                    continue
                if not _SCHOOL_LIST.fullmatch(names):
                    break
                found.extend((row, name, marks) for name, marks in _names(names))
                if not names.endswith((",", ";")):
                    break
                previous = row
    return found


def read_authors(a):
    rows = bylines(a)
    profile = a.profile
    found = []
    for idx, row in enumerate(rows):
        s = row.text
        if profile == "corporate" and row.superscripts:
            # The superscript sometimes precedes the dot of the last initial.
            s = re.sub(r"([А-ЯЁ]\. ?[А-ЯЁ])(\d+)\.", r"\1.\2", s)
        if profile == "media" and row.block < 0:
            s = s.split("]", 1)[-1]
        if profile == "media" and s.endswith("-") and idx + 1 < len(rows):
            s = s[:-1] + rows[idx + 1].text
        if profile == "society" and idx + 1 < len(rows) and re.match(r"^[А-ЯЁ]\s*\.", rows[idx + 1].text):
            s += " " + rows[idx + 1].text
        if profile == "demography" and s.startswith(("КРУГЛЫЙ СТОЛ", "ЖУРНАЛА")):
            continue
        if profile == "school" and s.isupper() and not s.endswith(",") and "." not in s:
            continue
        for name, marks in _names(
            s, profile in ("foresight", "demography", "school", "world", "media", "sociology", "corporate")
        ):
            found.append((row, name, marks))
    if profile == "media":
        names = [
            (l, n, m)
            for l in a.first
            if l.y < 78 and l.size <= 12 and len(l.text) < 140
            for n, m in _names(l.text)
        ]
        if names and (len(names) > len(found) or all("." not in n for _, n, _ in found)):
            found = names
        if any(t.text.startswith("[Интервью") for t in a.first[:2]):
            # An explicit interviewer signature is a separate editorial credit.
            # Do not infer it from the speakers in the dialogue.
            for pos, l in enumerate(a.first):
                credit = re.match(r"^(?:Интервьюер:|Интервью брала|Беседовала)\s*(.*)", l.text)
                if not credit:
                    continue
                source = l
                author = credit[1]
                if not author and pos + 1 < len(a.first) and a.first[pos + 1].y - l.y < 28:
                    source = a.first[pos + 1]
                    author = source.text
                if len(author) < 70:
                    found.extend((source, n, m) for n, m in _names(author, True))
                break
        if not found:
            # Some conference reports credit their author only alongside the
            # English abstract. Require the signature AND an adjacent author note.
            for page in range(max(1, a.count - 2), a.count + 1):
                lines = a.lines(page)
                for pos, l in enumerate(lines):
                    if not re.fullmatch(r"[A-Z][a-zA-Z’'-]+\s+[A-Z]\.", l.text):
                        continue
                    nearby = " ".join(x.text for x in lines[pos + 1 : pos + 7])
                    if "@" in nearby and re.search("Abstract|Keywords", nearby, re.IGNORECASE):
                        return [(l, l.text, [])]
    if not found and profile == "school":
        if any("вита-пресс" in l.text.casefold() for l in a.title_rows):
            # These are publisher catalogues: the body contains book authors.
            return []
        found = _school_section_credits(a)
        if found:
            # Keep every signature location for the unit check, including repeat
            # signatures removed from the list of distinct authors below.
            a.section_credits = list(dict.fromkeys(row for row, _, _ in found))
            return found
        # The remaining end credits include job titles, addresses and full
        # author notes, sometimes continuing on the next page.
        tail = [l for p in range(max(1, a.count - 2), a.count + 1) for l in a.lines(p) if l.y > 55]
        for pos, l in enumerate(tail):
            if _SCHOOL_REFS.fullmatch(l.text):
                break
            if re.match(r"Материал подготовили редакторы\b", l.text, re.IGNORECASE):
                for t in tail[pos : pos + 12]:
                    found.extend((t, n, m) for n, m in _names(t.text.split("(")[0]) if n[1:2] == ".")
            if re.match(r"Авторы заданий(?:\s*:|$)", l.text, re.IGNORECASE):
                for t in tail[pos:]:
                    if "Уважаемые читатели" in t.text or "Ф и н а н" in t.text or _SCHOOL_REFS.fullmatch(t.text):
                        break
                    found.extend((t, n, m) for n, m in _names(t.text) if n[1:2] == "." and n.count(".") >= 1)
            if "Материал подготовлен" in l.text:
                for t in tail[pos : pos + 3]:
                    for m in re.finditer(r"[А-ЯЁ]\.\s*[А-ЯЁ][а-яё]+", t.text):
                        found.append((t, m[0], []))
        if found or any(_SCHOOL_CREDIT.match(l.text) or _SCHOOL_REFS.fullmatch(l.text) for l in tail):
            return found
        for l in a.lines(a.count)[-12:]:
            if l.bold and len(l.text) < 65 and l.text.count(".") >= 2 and _SCHOOL_LIST.fullmatch(l.text):
                found.extend((l, n, m) for n, m in _names(l.text))
    if not found and profile in ("hse", "sociology") and a.count <= 6:
        for p in range(1, a.count + 1):
            for l in a.lines(p):
                if re.fullmatch(rf"{INITIALS}{WORD},?", l.text):
                    found.extend((l, n, m) for n, m in _names(l.text))
    if not found and profile == "demography":
        for l in a.first:
            if l.text.startswith("ИНСТИТУТ ДЕМОГРАФИИ НИУ ВШЭ"):
                found = [(l, l.text, [])]
    if not found and profile == "sociology":
        for l in a.first[:5]:
            if l.text.startswith("VR ВСТУПИТЕЛЬНОЕ СЛОВО"):
                found = [(l, "VR", [])]
    return found


_CREDIT_WORD = r"[А-ЯЁ][а-яё]{1,}(?:[-‑][А-ЯЁ][а-яё]+)*"
_TEXT_PERSON = re.compile(rf"{_CREDIT_WORD}(?:\s+{_CREDIT_WORD}){{1,2}}")
_TEXT_NOT_PERSON = re.compile(
    r"(?i)\b(?:редакци\w*|служба|фото\w*|автор\w*|отдел|материалы|центр|"
    r"агентство|университет|институт|конференци\w*|издательство|журнал)\b"
)


def _closing_text_credit(a):
    """A separately typeset Текст credit in an otherwise unsigned conference report."""
    if (a.profile != "foresight" or a.count < 2 or getattr(a, "incomplete_source", False)
            or not re.search(r"конференци|симпозиум", join(r.text for r in a.title_rows), re.I)):
        return []
    p = a.count
    rows = sorted(a.rows(p), key=lambda l: (l.y, l.x))
    labels = [i for i, l in enumerate(rows) if re.match(r"^Текст:\s+", l.text)]
    if len(labels) != 1:
        return []
    start = labels[0]
    label = rows[start]
    width = a.pages[p - 1]["w"]
    if label.block < 0 or not label.italic or not 8 <= label.size <= 12:
        return []
    found = []
    lines = []
    for row in rows[start : start + 4]:
        if (not row.italic or abs(label.size - row.size) > .2
                or abs(row.x + row.end - width) > .17 * width
                or lines and not 5 < row.y - lines[-1].y < label.size * 1.7):
            return []
        text = row.text[6:].strip() if not lines else row.text.strip()
        lines.append(row)
        for name in text.removesuffix(",").split(","):
            name = name.strip()
            if not _TEXT_PERSON.fullmatch(name) or _TEXT_NOT_PERSON.search(name):
                return []
            found.append((row, name, []))
        if not text.endswith(","):
            break
    if not found or lines[-1].text.endswith(",") or len(found) != len({key(n) for _, n, _ in found}):
        return []
    end = start + len(lines)
    if end >= len(rows):
        return []
    # Do not consume the photographer or a press office as a writer's institution.
    photo = rows[end]
    if (not re.match(r"^Фото:\s+\S", photo.text) or not photo.italic
            or not 5 < photo.y - lines[-1].y < 45):
        return []
    blocks = a.ocr(p).get("unified") or []
    printed = key(join(l.text for l in lines))
    witnesses = [b.get("uid") for b in blocks if printed in key(b.get("main_text")) and b.get("uid")]
    if len(witnesses) != 1 or not any(key(photo.text) in key(b.get("main_text")) for b in blocks):
        return []
    a.evidence["text_credit"] = dict(
        page=p, rule="ru_printed_text_credit", role="Текст", ocr_uid=witnesses[0],
        lines=[dict(a.location(l), quote=l.text) for l in lines],
        excluded=dict(a.location(photo), quote=photo.text, reason="photo_credit"),
    )
    return found


def unsigned_reason(a):
    """Positive genre checks after looking for signatures and end credits.

    A failed name regexp or an unknown layout is not proof of non-publication.
    """
    title = join(l.text for l in a.title_rows).lower()
    first = join(l.text for l in a.first[:12]).lower()
    if not title:
        return
    credit = re.compile(
        r"^(?:составитель|автор(?:ы)?[: ]|интервью (?:взял|брала)|беседовал[аи]?[ :]|материал подготов(?:ил|лен))",
        re.IGNORECASE,
    )
    if any(credit.match(l[-1]) for page in a.pages for l in page["lines"]):
        return
    if a.profile == "foresight" and any(re.match(r"^Текст:\s+", l.text) for l in a.rows(a.count)):
        return
    if a.profile == "school":
        if any(_SCHOOL_CREDIT.match(l[-1]) for page in a.pages for l in page["lines"]):
            return
        if "вита-пресс" in title:
            return "出版书目按书列出编著者，未单列本篇署名。"
        if title.startswith("указатель статей"):
            return "年度索引列出各篇作者，索引本身未署名。"
        if title.startswith("научно-практическая конференция") and "организаторы" in first:
            return "会议通知只列主办单位与会议安排，未单列稿件署名。"
        if "новый учебник" in title and "под общ. ред." in a.full.lower():
            return "连载教材节选仅在来源脚注列出教材编者，未另署本篇作者。"
        if "олимпиада" in title and "авторы заданий" not in a.full.lower():
            return "竞赛试题未列出题人或稿件作者。"
        if "психологический тест" in first or title.startswith(("тест ", "старинные финансовые задачи")):
            return "测试题或习题材料，题头和篇末均无作者署名。"
        if "методический инструментарий" in first or re.match(
            r"вы спрашиваете|коммерческая арифметика|рассчитываем сами", title
        ):
            return "教学辅导或读者问答栏目，未列文章署名。"
    if a.profile == "society":
        if title.startswith("сведения об авторах"):
            return "本篇是全期作者介绍名录，未另列名录编者。"
        if title.startswith("памятка для авторов"):
            return "投稿须知仅列编辑部联系人，未署文章作者。"
        if title.startswith(("интервью", "встреча", "беседа", "круглый стол", "специальный круглый стол")):
            return "访谈或会议实录按发言人记录，未另列稿件作者。"
        if title.startswith("дневник экспедиции"):
            return "考察日记未另署执笔人。"
    if a.profile in ("media", "world", "foresight", "sociology", "demography"):
        if re.search("конференци|симпозиум", title):
            return "会议公告或综述未单独列出稿件署名。"
        if "кругл" in first and "стол" in first:
            return "圆桌记录列出与会者或主持人，未另列文章署名。"
        if a.profile == "world" and title.startswith("обзор") and not a.byline_rows:
            return "期刊综述未列个人或团体署名。"


def apply(a, meta):
    authors = []
    rows = []
    seen = set()
    parsed = read_authors(a)
    credit = [] if parsed else _closing_text_credit(a)
    parser = "ru_printed_text_credit" if credit else "ru_byline"
    for line, name, marks in parsed or credit:
        n = key(name)
        if n in seen:
            continue
        seen.add(n)
        if not marks:
            marks = [
                l.text.rstrip("*")
                for l in a.first
                if l.page == line.page
                and -5 < l.x - line.end < 10
                and abs(l.y - line.y) < 6
                and l.size < line.size * 0.85
                and re.fullmatch(r"[а-гсa-g1-9](?:[,;]\s*[а-гсa-g1-9])*\*?", l.text)
            ]
        marks = [code for mark in marks for code in re.split(r"[,;]\s*", mark)]
        role = "главный редактор" if name == "VR" and "ГЛАВНОГО РЕДАКТОРА" in line.text else None
        if credit:
            role = "Текст"
        if a.profile == "media" and any(t.text.startswith("[Интервью") for t in a.first[:2]):
            if any(
                t.text.startswith(("Интервьюер:", "Интервью брала", "Беседовала")) and 0 <= line.y - t.y < 28
                for t in a.first
            ):
                role = "интервьюер"
            else:
                role = "собеседник"
        if a.profile == "media" and any(
            t.text.startswith("Научный руководитель:") and n in key(t.text) for t in a.first
        ):
            role = "научный руководитель"
        rows.append(line)
        authors.append(
            dict(
                a.location(line),
                name=name,
                markers=marks,
                role=role,
                affiliation=None,
                roman=name if not cyr(name) else None,
                confidence=0.95,
                evidence={"parser": parser, "line": line.text[:200]},
            )
        )
    a.byline_rows = rows
    if authors:
        a.set(meta, "authors", authors, list(dict.fromkeys(rows)) if credit else rows, parser)
        meta.update(abstain=False, abstain_reason=None)
    else:
        reason = unsigned_reason(a)
        if reason:
            meta.setdefault("authors", [])
            a.absent(meta, "authors", reason, "ru_unsigned_material")
            meta.update(abstain=True, abstain_reason="not_printed")
