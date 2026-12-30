"""Read institutional evidence in the author zone, not the article's subject."""

import re
from dataclasses import replace

from .source import clean, join, key

ORG = re.compile(
    r"универси|институт|академи[яиюе]|факультет|кафедр|лаборатори|департамент|научн\w+ школ|высш\w+ школ|"
    r"школ[аыеу]|колледж|фонд[аеу]?\b|издательств|компани[яиею]|гимназ|лице[йяе]|банк[ауе]?\b|"
    r"предприяти|министерств|правительств|\bцентра?\b|исследовательск\w+ групп|(?:образовательн|бюджетн)\w+ учрежден|"
    r"отделени[ея]|ассоциаци|корпораци|администраци|инспекци|библиотек|агентств|редакци|комитет|"
    r"фирм[аеыу]\b|организаци[ия]|служб[аые]|вуз[ае]?\b|партнерств|училищ|музе[яйе]|"
    r"\b(?:РАН|РФФИ|ГУУ|РЭУ|РГУ|ГАУ|МГУ|МГИМО|МГПУ|МГТУ|ФУ|МИОО|СОШ|ГОУ|ВШЭ|РАНХиГС|РГАУ|МГЮА|СПбГУ|"
    r"НИУ|НИИ|РСПП|МЭИ|ИМЭМО|МИЭМ|ИСЭПН|ИСМО|ФГОБУ|НИФИ|ФГБОУ|МФТИ|РЭШ|МГППУ|ИСИЭЗ|НФ|ИЭП|ШЭМ|"
    r"ОАО|ООО|ЗАО|ПАО|ФГУП|МБУ|АО|УрФУ|СПбГЭУ|ФГАОУ|ЦЭМИ|КПМГ|РЭА|ИПУ|НИТУ|МЭСИ|РАО|HSE)\b|"
    r"управления по|ГЦРО|главный редактор журнала|секретарь (?:журнала|издания)|министра |"
    r"МГУП\b|НПО\b|МТРК|МГИК|президент российск|студия|телекомпан|совета по|"
    r"\b(?:РГГУ|ЯрГУ|АСК|ГК|РГПУ|ТГУ|МПГУ|МГУП|РГСУ|СФУ|ГИТИС|СИА|САФУ|МГИУ|МЭШ|КонфОП|СПбШЭиМ|"
    r"РУДН|ЧОУ|АНО|ФГ|SYNTHON|ВЭБ|БФУ|КузГТУ|МИА)\b|телеканал|галерея|клиника|акционерное общество|группа компаний|"
    r"союз[а]? промышленников|CSC PHARMA|государственной думы|государственн\w+ дум[а-яё]|"
    r"\bсоюз .{0,12}директоров|Management Consulting|Ltd\.?|RAND [ЕE]urope|"
    r"TNS Russia|экономическ\w+ комисси[яие]|европейская комиссия|политическ\w+ групп|academic journal|"
    r"священник .{1,50}пустыни|троице-сергиев\w+ пустын|"
    r"NAUMEN|associates|technologies corporation|mail\.ru group|инвестиционного просвещения|"
    r"universit|institute|laborator|school of|department of|faculty of|academ[yia]|college|centre for|center for",
    re.IGNORECASE,
)
STOP = re.compile(
    r"^(?:Аннотац|Ключевые|Abstract|Keywords|Введение|Цитирование|Для цитирования|"
    r"Благодарност|Финансировани|Статья (?:поступ|подгот|выполн|посвящ)|"
    r"В статье|Сведения об автор|Список литератур|Литература|Рецензи[яи] на|DOI|"
    r"Работа (?:выполн|подгото)|Исследование (?:выполн|подгот)|Уважаемые читатели)",
    re.IGNORECASE,
)
ADDRESS = re.compile(
    r"\b(?:Почтовый адрес|По адресу|Адрес|[ЕE]\s*[-–]?\s*mail|Электронн\w+ (?:адрес|почт\w+)|Контактн\w+ телефон|"
    r"ORCID|Researcher\s?ID|SPIN[ -]|Scopus |Телефон|Эл\. почта|Тел\.|e-mail)\s*[:.№(—-]?"
    r"|(?:[,;(]\s*)?\b\d{5,}\b|\b(?:ул|просп|(?<!им\. )д)\.\s|\b[\w.+%-]+@[\w.-]+"
    r"|(?:\+?7|8)\s*[-(]?\s*\d{3}[- )\d]{7,}|\b(?:моб(?:ильный)?|Контактный|тел\.?)\s*[:.]"
    r"|(?:[.,;]\s*)?\b(?:E[ -]?mai|Е[ -]?ma[iі]|e[ -]ma)[\w.-]*[: ]|"
    r"\b(?:Рабочий адрес|Почтовый адрес|Почта|Электронный адрес|Индекс|Контактная информация)\b",
    re.IGNORECASE,
)
PERSON_WORD = r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁа-яё][а-яё]+)*"
NAME = re.compile(
    rf"^\s*(?:[0-9*]+\s*\.?\s*)?({PERSON_WORD}(?:\s+\({PERSON_WORD}\))?"
    rf"(?:\s+{PERSON_WORD}){{1,3}}(?:\s+[А-ЯЁ]\.)?)\s*(?:[–—―]|\s-\s*)\s*"
)
BIO_NAME = re.compile(
    r"^(?:[А-ЯЁ][А-ЯЁа-яё-]+\s+){1,3}(?:[А-ЯЁ]\.\s+)?[А-ЯЁ][А-ЯЁа-яё-]+"
    r"\s*(?:\([^()]*@[^()]*\))?[.,]\s*"
)
DEMOGRAPHY_END = re.compile(
    r"^(?:СТАТЬЯ |РЕЦЕНЗИЯ |ОБЗОР ПОСТУПИЛ|ИССЛЕДОВАНИЕ |МНЕНИЕ,|АВТОР[Ы ]|ПУБЛИКАЦИЯ |"
    r"РАБОТА |ПЕРЕВОД |БЛАГОДАРНОСТ|В ОСНОВУ |\* [^EЕ])",
    re.IGNORECASE,
)
NEW_POSITION = re.compile(
    r";\s*|,\s+(?=(?:заведующ|(?:главный|старший|младший|ведущий) научный сотрудник|"
    r"доцент кафедры|профессор кафедры|преподаватель|директор|руководитель|инженер |лаборант |"
    r"(?:специально назначенный|приглашенный) профессор|стаж[её]р-исследователь|"
    r"(?:м|с)\.н\.с\.|депутат |председатель подкомитета|действительный государственный советник))",
    re.IGNORECASE,
)
POSTCODE = re.compile(
    r",\s*(?:(?:[A-ZÀ-Ž][\w.'’/-]*[ ,]){0,2}\s*)?(?=[^()]{0,55}\d{1,4}\b)"
    r"(?:[0-9]+[\s,]+[A-Za-zÀ-ž]|[A-Za-zÀ-ž][^()]*?\d|P\.?\s?O\.?\s?Box )"
    r"|,\s*[^,()]{1,40}\s+пр\.\s*,?\s*\d+"
)
CREDENTIAL = re.compile(
    r"^(?:[ДдКк]\.\s*[а-яё. ]{1,15}\.?\s*н\.|(?:кандидат|доктор)\s+[^,;]{1,50} наук|"
    r"магистрант|аспирант\b|профессор|доцент|студент(?:ка)?(?: \d(?:-го)? курса)?|"
    r"(?:старший |младший |ведущий )?научный сотрудник)\s*[,;.:—-]?\s*",
    re.IGNORECASE,
)


def trim(s):
    s = clean(s).strip(" ,:;–—-*")
    s = re.sub(r"^(?:Автор|Научный руководитель):\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^(?:\d+\s*[.:]?\s*(?=[А-ЯЁA-Z])|[*†]+\s*|(?:[a-gа-дс]|[IVX]+)\s+)", "", s)
    s = re.sub(r"^(?:[А-ЯЁ]\.\s*){1,2}[А-ЯЁ][а-яё-]+,\s*", "", s)
    s = NAME.sub("", s)
    s = re.sub(
        rf"^{PERSON_WORD}\s+{PERSON_WORD}\s+{PERSON_WORD},\s*(?=(?:к\.|д\.|канд\.|доктор|магистр))", "", s
    )
    s = re.sub(r"^[А-ЯЁ][А-ЯЁ -]{3,70}\s*\([^)]*@[^)]*\)[, ]*", "", s)
    s = re.sub(r"\s*\([^()]*@[^()]*\)", "", s)
    s = ADDRESS.split(s, 1)[0].rstrip(" ,;.*")
    s = re.split(r"\s+\d{2,4} (?:Broadway|[A-Z][A-Za-z]+ (?:Road|Street|St\.))", s)[0]
    s = POSTCODE.split(s, 1)[0]
    s = re.split(r"\.\s+(?=(?:Основатель |В \d{4}|Главный редактор двенадцати|Был |Ранее ))", s)[0]
    s = re.split(
        r"(?i:\b(?:статья поступила|статья (?:подгот|выполн)|ключевые слова|работа выполнена|научный руководитель:))|\s+\d+\s+[А-ЯЁ][а-яё]+ [А-ЯЁ][а-яё]+ ",
        s,
    )[0]
    s = re.sub(r"^([А-ЯЁ][а-яё-]+\s+(?:[А-ЯЁ]\.\s*){1,2})(?=[А-ЯЁа-яё])", "", s)
    s = re.sub(
        r"(?:[,.;]?\s*Рабочий|,?\s*Контактный|,?\s*Электронная почта|[ (]*\+?7[\d ()-]{9,})$",
        "",
        s,
        flags=re.IGNORECASE,
    )
    for _ in range(3):
        part = CREDENTIAL.sub("", s)
        if not ORG.search(part):
            break
        s = part
    s = re.sub(r"\s*\([^()]{2,46}, (?:Россия|Российская Федерация|Москва)\)$", "", s)
    s = re.sub(r"(?:\s*[.(]\s*г\.\s*[^()]+$|\s+\(куратор исследования\)\s*)", "", s, flags=re.IGNORECASE)
    s = re.sub(
        r"(?:[.,]|\s+\()\s*(?:г\.\s*)?(?:Москва|Санкт-Петербург|Казань|Россия|Российская Федерация|Russia|Moscow)[,. )]*$",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"^(\(куратор исследования\)\s*|и (?=исполняющий )|г\.\s*)|(?:\s+г\.?|\s+[a-g])$",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"(?:\s*[,;(]?\s*)(?:\+?7|8)?[0-9() -]{6,}$", "", s)
    s = re.sub(r"(?<=\w)-\s+(?=[а-яё]{2})", "", s)
    s = re.sub(r"(?<=[а-яё])- (?=[А-ЯЁ])", "-", s)
    return s.strip(" .,:;–—-*")


def zone(a):
    """Yield groups of co-located, verbatim institutional notes."""
    code = a.profile
    top = a.title_rows[0].y if a.title_rows else 0
    y = a.title_rows[-1].bottom - 3 if a.title_rows else 0
    if code == "school":
        if not a.byline_rows:
            return []
        rows = [
            l
            for l in a.first
            if 55 < l.y < top
            and 7 <= l.size <= 10
            and l not in a.byline_rows
            and any(n.page == 1 and 0 < l.y - n.y < 75 for n in a.byline_rows)
        ]
        rows.extend(
            l
            for l in a.rows(1)
            if l.x < 126
            and l.end < 150
            and l.y >= top
            and l.size <= 9
            and not l.bold
            and any(n.page == 1 and 0 < l.y - n.y < 175 for n in a.byline_rows)
        )
        signatures = a.section_credits or a.byline_rows
        for t in sorted({l.page for l in signatures if l.page != 1 or a.section_credits}):
            # A new exercise can mention a school or a bank in its opening line.
            # Its heading ends the preceding list of compilers, even on the same page.
            bylines = [n for n in signatures if n.page == t]
            boundary = 0
            for l in a.lines(t):
                if re.match(r"^(?:ЗАДАЧ[АИ]|ЭССЕ)(?:\s+\d+|\s*[:.]|$)", l.text, re.I):
                    boundary = l.y
                elif l.y > 55 and not l.text.isdigit() and any(
                    n.y > boundary and -25 < l.y - n.y < 38 for n in bylines
                ):
                    rows.append(l)
        return rows
    if code == "sociology":
        sidebar = [
            l
            for n in range(1, min(a.count, 4) + 1)
            for l in a.rows(n)
            if l.x < 140 and l.end < 190 and 10.5 <= l.size <= 12 and l.y > 68
        ]
        blocks = {(l.page, l.block) for l in sidebar if l.size <= 11.8}
        return [l for l in sidebar if (l.page, l.block) in blocks]
    if code == "society":
        notes = [l for l in a.first if l.y > max(345, y) and l.size <= 12.3 and l.y < a.h * 0.94 and l.x >= 30]
        # The older design uses 11/12pt for numbered author notes. Begin
        # at an author marker, not a preceding body paragraph of the same size.
        k = next(
            (
                i
                for i, l in enumerate(notes)
                if re.match(r"^[*0-9]{1,3}\.?\s*[А-ЯЁ]", l.text)
                or (l.text.isdigit() and i + 1 < len(notes) and abs(notes[i + 1].y - l.y) < 6)
                or NAME.match(l.text)
            ),
            None,
        )
        if k is not None:
            return notes[k:]
        return [l for l in notes if l.size <= 10.8]
    if code == "corporate":
        rows = [
            l
            for l in a.first
            if l.y > max(y, 615) and l.x > 32 and (l.size < 11 or l.y > 745) and l.y < a.h * 0.97
        ]
        start = next((i for i, l in enumerate(rows) if re.match(r"^\d{1,2}[.]?\s*[А-ЯЁA-Z]", l.text)), 0)
        return rows[start:]
    if code == "hse":
        if a.byline_rows and a.byline_rows[0].page > 1:
            name = a.byline_rows[0]
            return [l for l in a.lines(name.page) if 0 < l.y - name.y < 47 and l.size <= name.size]
        return [l for l in a.first if l.y > 320 and l.size < 9.7 and l.x >= 35]
    if code == "demography":
        if any("ОБРАЩЕНИЕ ГЛАВНОГО" in l.text for l in a.first[:2]):
            return a.first[-3:-1]
        rows = []
        for l in a.first:
            if l.y <= y or not (l.size < 9.4 or "@" in l.text or l.text.startswith("ИНСТИТУТ ДЕМОГРАФИИ")):
                continue
            if DEMOGRAPHY_END.match(l.text):
                break
            # Multiple numbered institutions can occupy the same line of the imprint.
            parts = re.split(r"(?<=;)\s+(?=\d{1,2}\s+[А-ЯЁ]{2})", l.text)
            rows.extend(replace(l, text=part) for part in parts)
        return rows
    if code == "media" and len(a.first) < 8:
        rows = []
        for l in a.ocr_lines(1):
            if l.y < y or l.y >= 570:
                continue
            if re.match(r"Аннотация|Ключевые слова", l.text, re.IGNORECASE):
                break
            raw = re.split(r"Аннотация|Ключевые слова", l.text, maxsplit=1, flags=re.IGNORECASE)[0]
            # A review may end its title block with a signed institution but no email.
            tail = re.search(r"([А-ЯЁ][а-яё-]+\s+(?:[А-ЯЁ]\.\s*){2})\s*([^@.]{5,110})$", raw)
            if tail and ORG.search(tail[2]) and any(key(tail[1]) in key(n.text) for n in a.byline_rows):
                rows.append(replace(l, text=tail[0]))
            # OCR often puts a book citation, several names and the abstract in
            # one block. Preserve its coordinates but only retain signed entries.
            for m in re.finditer(
                r"[А-ЯЁ][а-яё-]+\s+(?:[А-ЯЁ]\.\s*){1,2}[^@]{5,400}?\s+\*?[\w.+%-]+@[\w.-]+", raw
            ):
                rows.append(replace(l, text=m[0]))
        return rows
    if code == "foresight" and a.title_rows and a.title_rows[0].block < 0:
        return [l for l in a.rows(1) if 460 < l.y < 575 and l.size <= 10]
    if code == "media" and a.byline_rows:
        name = a.byline_rows[0]
        if name.page > 1:
            return [l for l in a.lines(name.page) if 0 < l.y - name.y < 72 and l.x >= name.x - 10]
        if any(l.text.startswith("Переводчики") for l in a.first):
            # The translator biographies describe different people. In a memoir,
            # an explicit first-person introduction can supply the author's post.
            for l in a.first:
                intro = re.match(r"Я (?:поч[её]тный )?профессор ([^.!?]+)\.", l.text, re.IGNORECASE)
                if intro and ORG.search(intro[1]):
                    return [l]
        if any("редактор перевода" in l.text.lower() for l in a.first):
            for p in range(2, min(a.count, 6) + 1):
                rows = a.lines(p)
                for k, l in enumerate(rows):
                    if key(l.text) == key(name.text) and l.y >= 100:
                        return [v for v in rows[k + 1 : k + 8] if v.y < l.y + 70 and v.size < 11]
    if code == "media" and any(5.5 < l.size < 8 and l.x < 185 for l in a.first):
        return [l for l in a.first if l.size < 8 and l.y > 80 and l.y < a.h * 0.9 and l.x < 220]
    if code == "foresight":
        # The Roman-numbered roster is set in two columns in both 8 and 9 pt.
        # Read original lines before alignment can concatenate the two columns.
        for size in (8, 9):
            rows = [l for l in a.rows(1) if l.size == size and 280 < l.y < a.h * 0.9]
            if any("@" in l.text for l in rows) and (
                (size == 8 and any(ORG.search(l.text) for l in rows))
                or sum(bool(re.match(r"^[IVX]+\s+", l.text)) for l in rows) >= 2
            ):
                return sorted(rows, key=lambda l: (l.x > a.w * 0.46, l.y))
        # The older design sets 9pt author notes next to the 12pt lead.
        right = [l for l in a.first if 8.5 <= l.size <= 9.5 and l.x > a.w * 0.46 and l.y > 350]
        if any(NAME.match(l.text) for l in right) and any("@" in l.text for l in right):
            edge = next((i for i, l in enumerate(right) if STOP.match(l.text)), len(right))
            return right[:edge]
    if code == "world" and not a.title_rows:
        return []
    if code in ("world", "media") and a.byline_rows and a.byline_rows[0].y >= y:
        y = a.byline_rows[0].y
    rows = []
    for l in a.first:
        if l.y < y or l.y > a.h * 0.93:
            continue
        if STOP.match(l.text):
            break
        if code == "world" and (l.italic and l.size > 12 or l.size <= 8):
            continue
        if code == "media" and l.text in ("Интервьюер:", "Интервью брала"):
            continue
        if code == "media" and (l.size > 11.5 and l.y > y + 40 and not l.bold):
            break
        if code == "media" and re.match("Переводчик|Перевод с |От редакции|Книга:", l.text, re.IGNORECASE):
            break
        if code == "foresight" and l.size >= 11 and not l.bold and l.y > y + 190:
            break
        if code == "informatics" and l.size > 9.6 and l.size < 12 and not l.italic:
            break
        rows.append(l)
    if code == "media" and a.byline_rows:
        # Read a two-column roster down each column before moving across.
        left = any(l.x < a.w * 0.35 for l in a.byline_rows)
        right = any(l.x > a.w * 0.5 for l in a.byline_rows)
        if left and right and all(l.end < a.w * 0.52 or l.x > a.w * 0.5 for l in a.byline_rows):
            rows.sort(key=lambda l: (l.x > a.w * 0.5, l.y))
    return rows


def _biography_prefix(a, text):
    m = BIO_NAME.match(text)
    if m and not ORG.search(re.sub(r"\([^()]*@[^()]*\)", "", m[0])):
        terms = set(re.findall(r"[а-яё]{3,}", m[0].casefold()))
        if any(terms.intersection(re.findall(r"[а-яё]{3,}", l.text.casefold())) for l in a.byline_rows):
            return m


def groups(a):
    rows = zone(a)
    part = []
    bylines = set(a.section_credits or a.byline_rows)
    for l in rows:
        if a.profile == "informatics" and re.match(r"^[a-g][А-ЯЁ][а-яё]", l.text) and ORG.search(l.text):
            l = replace(l, text=l.text[0] + " " + l.text[1:])
        text = l.text
        if STOP.match(text):
            if part:
                yield part
                part = []
            if a.profile in ("demography", "hse") and "поступил" in text.lower():
                break
            continue
        school_note = (
            a.profile == "school"
            and l in bylines
            and l.page > 1
            and (re.match(r"^(?:[А-ЯЁ]\.\s*){1,2}[А-ЯЁ][а-яё-]+,\s+[а-яё]", text) or ORG.search(text))
        )
        if l in bylines and not school_note:
            if part:
                yield part
                part = []
            continue
        if part and (
            part[-1].page != l.page
            or l.y - part[-1].bottom > 5
            or l.y < part[-1].y - 2
            or re.match(r"^(?:\d{1,3}[.)]?\s*[А-ЯЁA-Z]|[a-fа-гс]\s+[А-ЯЁA-Z]|[IVX]+\s+[А-ЯЁA-Z])", text)
            or (
                NAME.match(text)
                and not (a.profile == "sociology" and re.fullmatch(r"[А-ЯЁ-]{3,}", part[-1].text))
            )
            or school_note
            and re.match(r"^[А-ЯЁ]\.", text)
            or (
                "@" in part[-1].text
                and (a.profile != "demography" or not re.search(r"\([^()]*@[^()]*\)", part[-1].text))
            )
            or (a.profile == "demography" and _biography_prefix(a, text))
            or (a.profile in ("foresight", "informatics") and (l.size < 8 or l.size > 11))
        ):
            yield part
            part = []
        if text.isdigit() or re.match(r"^(?:https?://|www\.|Ключевые|©|DOI:)", text, re.IGNORECASE):
            continue
        part.append(l)
    if part:
        yield part


def _institution(a, text):
    if a.profile == "media" and re.search(r"\bКорреспондент РБК\b", text, re.IGNORECASE):
        return True
    if a.profile == "foresight" and re.fullmatch(
        r"(?:Старший преподаватель,\s*)?[Зз]аведующ(?:ий|ая) (?:кафедрой|лабораторией)", text
    ):
        return False
    if ORG.search(text):
        return True
    return a.profile == "foresight" and re.search(
        r"\b(?:Instituto|Pharmaceuticals|Foundation|Company|Lab|Региональный парламент|"
        r"Исследовательский совет|торгово-промышленная палата)\b",
        text,
    )


_SUPERVISOR = re.compile(
    rf"^Научный руководитель\s*[:–—-]\s*({PERSON_WORD})\s+{PERSON_WORD}\s+{PERSON_WORD}(?=\s*[,–—-])"
)
_REPORT_CREDIT = re.compile(r"(?<=\.)\s+АВТОРЫ ДОКЛАДА:\s*(?=[А-ЯЁ]\.\s*[А-ЯЁ]\.\s*[А-ЯЁ]{2})")
_STUDENT_GROUP = re.compile(
    rf"^(\d{{1,3}})\s+({PERSON_WORD})\s+{PERSON_WORD}\s+{PERSON_WORD}\s*[–—-]\s*"
    r"студент(?:ка)? группы [А-ЯЁA-Z0-9-]+\s*\.?$"
)


def _author_scope(a, rows, separate):
    """Keep a separately credited person's note outside the author institution."""
    if not a.byline_rows or a.profile not in ("society", "demography"):
        return rows
    for i, row in enumerate(rows):
        if a.profile == "society":
            match = _SUPERVISOR.match(row.text)
            if not match or not any(l.page == row.page and l.y < row.y for l in a.byline_rows):
                continue
            # Explicitly credited coauthors can also be supervisors.
            if any(key(match[1]) in key(line.text) for line in a.byline_rows):
                continue
            if not ORG.search(join(l.text for l in rows[i:])):
                continue
            kept, rule = rows[:i], "ru_separate_supervisor"
        else:
            match = _REPORT_CREDIT.search(row.text)
            if not match or len(a.byline_rows) != 1 or not ORG.search(a.byline_rows[0].text):
                continue
            kept = rows[:i] + [replace(row, text=row.text[:match.start()])]
            if not ORG.search(join(l.text for l in kept)):
                continue
            rule = "ru_separate_report_credit"
        if separate is not None:
            separate.append(
                dict(a.location(rows), rule=rule, lines=[dict(a.location(l), text=l.text) for l in rows])
            )
        return kept
    return rows


def extract(a, *, separate=None):
    notes = []
    for rows in groups(a):
        rows = _author_scope(a, rows, separate)
        if not rows:
            continue
        raw = join(l.text for l in rows)
        if a.profile == "foresight" and "@" in raw and not re.match(r"^[IVX]+\s", raw):
            # Keep raised post markers in the evidence, outside the name of the department.
            raw = join(l.baseline_text or l.text for l in rows)
        if a.profile == "hse" and a.byline_rows and a.byline_rows[0].page == 1 and not NAME.match(raw):
            # These notes have the form 'Surname Given Patronymic – ...'.
            # Project credits precede them in the very same font and column.
            continue
        if a.profile == "demography":
            m = _biography_prefix(a, raw)
            if m:
                raw = raw[m.end() :]
            raw = re.sub(
                r"^КАНДИДАТ [А-ЯЁ ]+ НАУК\. С \d{4} ПО \d{4} Г\. – СОТРУДНИК .{1,60}? ОТДЕЛА ", "ОТДЕЛА ", raw
            )
        if a.profile == "sociology":
            if not re.search(
                "[—―–]|профессор|аспирант|студент|заведующ|сотрудник|специалист|Адрес:", raw, re.IGNORECASE
            ):
                continue
            raw = re.sub(r"^[^—―–\uf8e7]{1,105}[—―–\uf8e7]\s*", "", raw)
        if a.profile == "media":
            raw = re.sub(r"^Я (?:поч[её]тный )?профессор ([^.!?]+)\..*$", r"\1", raw, flags=re.IGNORECASE)
            if re.search(r"\b(?:Т\. \d|М\.:|СПб\.:|ISBN)\s*", raw):
                continue
            raw = re.sub(r"^.{1,210}новых технологий\. (?=Директор )", "", raw)
        if a.profile == "school":
            raw = re.sub(
                r"^Материал подготовили редакторы издательских проектов\s+", "", raw, flags=re.IGNORECASE
            )
            raw = re.sub(
                r"^Материал подготовлен .+?преподавателем\s+(.+?)\s+(?:[А-ЯЁ]\.)+[А-ЯЁ][а-яё-]+$", r"\1", raw
            )
            raw = re.sub(r"^[^—–]*оргкомитета олимпиады [—–] ", "", raw, flags=re.IGNORECASE)
        # A labelled company can have only a trade name, country and street address.
        trade_name = a.profile == "foresight" and re.match(
            r"^[a-gасе]\s+[\dA-Z][A-Za-z\d &.-]{3,60},\s+[А-ЯЁ][а-яё]+,\s+[^@]+\d", raw
        )
        if not (trade_name or _institution(a, raw)):
            continue
        if re.search(
            r"(?i)при (?:финансовой )?поддержке|грант[ау]? |авторы благодарят|выража\w* благодарност|сайте |ссылк[аи]|цитиров|©|^Источник|^URL:|^\d*\s*(?:Исследование[, ]|Данный материал подготовлен|Статья подготовлена)",
            raw,
        ):
            continue
        note = trim(raw)
        if a.profile == "society" and len(note) > 320:
            note = re.sub(r", (?=(?:заместитель председателя|Председатель Совета директоров)\b)", "; ", note)
            note = note.removesuffix(" (")
        if a.profile == "foresight":
            note = re.split(r",?\s+\d+-\d+\s+(?=[A-Z])|,\s+Pza\.\s+", note)[0]
        pieces = NEW_POSITION.split(note) if len(note) > 150 else [note]
        if len(pieces) > 1 and not all(ORG.search(p) for p in pieces) and len(note) <= 245:
            pieces = [note]
        for s in pieces:
            if len(s) > 320 or len(key(s)) < 3 or not (trade_name or _institution(a, s)):
                continue
            if s.endswith("-") or re.search("^[^ ]+@|https|www\\.|@|Ключевые слова", s, re.IGNORECASE):
                continue
            notes.append((s, rows))
    return notes


def _absence_reason(a):
    """Account separately for unsigned matter and signed material without a post."""
    if "authors" in a.absences:
        return "原刊未刊载本篇署名，文中出现的单位没有作者隶属关系。"
    if not a.byline_rows:
        return
    notes = join(l.text for l in zone(a))
    heading = join(l.text for l in a.first[:6])
    tail = join(l.text for l in a.lines(a.count)[-8:])
    life = re.search(r"\(\d{4}\s*[-–—−]\s*\d{4}\)", notes)
    if a.profile == "school":
        if re.fullmatch(r"историк(?:, [^ ]+@[^ ]+)?", notes, re.IGNORECASE):
            return "作者简介只注明职业为历史学家，未列任职机构。"
        if any(l.page != a.count for l in a.section_credits) and not ORG.search(notes):
            return "分节的试题编写或材料整理人员名单只列姓名，未列单位。"
        if (
            all(l.page == a.count for l in a.byline_rows)
            and not ORG.search(notes)
            and re.search(r"(?:Задания.*|Материал) подготовил[аи]", notes, re.IGNORECASE)
        ):
            return "篇末的试题编写或材料整理人员名单只列姓名，未列单位。"
        if "МАРАФОН" in heading and all(l.page == a.count for l in a.byline_rows) and not ORG.search(notes):
            return "活动介绍篇末仅有个人署名，未标注署名者的任职单位。"
    if a.profile == "society" and not ORG.search(notes):
        if "руководитель проекта" in notes and "автор телеграм-канала" in notes:
            return "两条署名脚注仅列个人项目、授课情况、自媒体及联系方式，未注明任职机构。"
        if re.search(r"выпускни[кц].*программы профессиональной переподготовки", notes, re.IGNORECASE):
            return "署名脚注只给出进修课程、结业年份及联系方式，未列单位。"
    if a.profile == "society" and len(a.byline_rows) == 1:
        # A class identifier is not an institution. Require the entire note area,
        # the same byline number and surname, and an independently named supervisor.
        rows = zone(a)
        if len(rows) >= 2 and (student := _STUDENT_GROUP.fullmatch(rows[0].text)):
            line = a.byline_rows[0]
            if (
                student[1] in re.findall(r"\d+", line.text)
                and key(student[2]) in key(line.text)
                and _SUPERVISOR.match(rows[1].text)
                and ORG.search(join(l.text for l in rows[1:]))
                and _author_scope(a, rows, None) == rows[:1]
                and not any(re.match(r"^\d+\s*[А-ЯЁ]", l.text) for l in rows[2:])
            ):
                return "原文未列作者机构。署名脚注只注明班级，后列院系属于另署姓名的导师。"
    if a.profile == "media" and not ORG.search(notes):
        if re.search(
            r"Магистр медиакоммуникаций|бакалавр по специальности|Кандидат (?:искусствоведения|социологических наук)",
            notes,
            re.IGNORECASE,
        ):
            return "作者栏只注明学位或专业，未列任职单位或毕业学校。"
        if "Интервью" in heading and "Беседовала" in notes:
            return "访谈页眉及采访说明仅列姓名，未标注所属机构。"
    if a.profile == "world" and "Уважаемые коллеги!" in heading and "редактор" in tail:
        return "编辑寄语篇末只署编辑职务和姓名，未列所属机构。"
    if a.profile == "sociology":
        if "ВСТУПИТЕЛЬНОЕ СЛОВО ГЛАВНОГО РЕДАКТОРА" in heading and not notes:
            return "主编序言只有缩写署名和编辑身份，未列所属机构。"
        if life and not ORG.search(notes):
            return "历史著作摘译的作者简介只列生卒年及学术领域，未注明任职机构。"
        if not notes and a.byline_rows[0].page > 1 and re.search(r"\b[A-Z]\. [A-Z]\. [A-Z][a-z]+", tail):
            return "短文在俄文及英文篇末分别署名，均未附单位。"
    if a.profile == "demography":
        if "НЕЗАВИСИМЫЙ ЭКСПЕРТ" in notes:
            return "原刊明确署为独立专家，未刊载所属机构。"
        if life and any("ПРЕДИСЛОВИЕ" in l.text for l in a.first):
            return "历史文献只注明原作者的生卒年，另列的单位属于序言或注释撰写者。"


def _match_authors(a, authors, rows):
    """Link the printed post using a superscript, a full name, or proximity."""
    first = rows[0]
    marker = re.match(r"^(\d+|[а-дсa-g](?!\.)|[IXV]+)(?![а-яёА-ЯЁa-z])", first.text)
    if marker:
        # Latin 'a/c' and Cyrillic 'а/с' look alike in the printed superscripts.
        table = str.maketrans("ас", "ac")
        code = marker[1].translate(table)
        matches = [u for u in authors if any(v.translate(table) == code for v in u.get("markers", []))]
        if matches:
            return matches
    if a.profile in ("society", "demography", "hse", "world", "sociology", "school", "corporate", "media") or (
        a.profile == "foresight" and NAME.match(first.text)
    ):
        lead = join(l.text for l in rows)[:100]
        if a.profile == "school":
            lead = re.sub(r"^[^—–]*оргкомитета олимпиады [—–] ", "", lead, flags=re.IGNORECASE)
            if (
                lead.startswith("Материал подготовили редакторы издательских проектов ")
                and len(authors) == len(a.byline_rows)
                and all(l.page == first.page and 0 < l.y - first.y < 90 for l in a.byline_rows)
            ):
                return authors
        lead = re.sub(r"\([^)]*@[^)]*\)", "", lead)
        lead = re.sub(r"^(?:Автор|Научный руководитель):\s*", "", lead)
        lead = re.split(r"[—–―]| - |[,;(]", lead)[0]
        words = set(re.findall("[а-яёa-z-]{2,}", lead.casefold()))
        matches = []
        for u in authors:
            name = set(re.findall("[а-яёa-z-]{2,}", u["name"].casefold()))
            if name and name <= words:
                matches.append(u)
        if len(matches) == 1:
            return matches
    if a.profile in ("school", "informatics", "media", "foresight") and not marker:
        # A note belongs to the signature immediately above it, in the same
        # column. Shared lines containing several authors cannot disambiguate it.
        candidates = []
        for u, l in zip(authors, a.byline_rows):
            if first.page != l.page or not 0 < first.y - l.y <= 34:
                continue
            if a.profile == "media" and not l.x - 80 <= first.x <= l.end + 30:
                continue
            candidates.append((l.y, u))
        if candidates:
            last = max(v for v, _ in candidates)
            matches = [u for v, u in candidates if v == last]
            if len(matches) == 1:
                return matches
    return []


def _link_posts(a, author, matches, rule):
    # The workbench shows one affiliation. Keep every printed link in source order.
    author["affiliation"] = matches[0][0]
    author["evidence"]["affiliations"] = [
        dict(a.location(lines), value=s, rule=rule) for s, lines in matches
    ]


def _foresight_columns(a, authors, notes, rows):
    """Read the Roman-numbered author key and the separate institution rows."""
    roman = re.compile(r"^([IVX]+)\s+")
    labels = [(m[1], l) for l in rows if (m := roman.match(l.text))]
    anchors = dict(labels)
    if (
        len(anchors) != len(labels)
        or len(anchors) != len(authors)
        or any(len(u["markers"]) != 1 or u["markers"][0] not in anchors for u in authors)
        or len({u["markers"][0] for u in authors}) != len(authors)
        or sum("@" in l.text for l in rows) < len(authors)
    ):
        return
    posts = [
        (s, lines)
        for s, lines in notes
        if not roman.match(lines[0].text) and not lines[0].text.startswith("*")
    ]
    if not posts or len(posts) > 2:
        return
    split = a.w * 0.46
    for author in authors:
        if author.get("affiliation"):
            continue
        label = anchors[author["markers"][0]]
        if len(posts) == 1:
            if len(notes) > 1 and (label.x < split) != (posts[0][1][0].x < split):
                continue
            choices = posts
        elif posts[0][1][0].x < split <= posts[1][1][0].x:
            # One institution below each column of numbered positions.
            choices = [p for p in posts if (p[1][0].x < split) == (label.x < split) and p[1][0].y > label.y]
        else:
            # Two stacked institutions at right. A new row must align with a numbered position.
            second = posts[1][1][0]
            if second.x < split or not any(abs(l.y - second.y) < 3 for l in anchors.values()):
                continue
            choices = [posts[0]] if label.y < posts[0][1][-1].bottom else []
            if abs(label.y - second.y) < 3:
                choices = [posts[1]]
        if len(choices) == 1:
            _link_posts(a, author, choices, "ru_roster_column")


def _foresight_links(a, authors, notes):
    """A block lists one or more name/contact pairs, then their institutions."""
    names = a.byline_rows
    rows = zone(a)
    if len(set(names)) == 1 and len(authors) > 1:
        if all(u["markers"] for u in authors):
            return _foresight_columns(a, authors, notes, rows)
        # In older issues the right column repeats full names before the posts.
        names = [l for l in rows if NAME.match(l.text)]
        if [key(NAME.match(l.text)[1]) for l in names] != [key(u["name"]) for u in authors]:
            return
    elif any(abs(l.x + l.end - a.w) > a.w * 0.1 for l in names):
        return
    if (
        len(names) != len(authors)
        or not names
        or len({l.y for l in names}) != len(names)
        or any(l.page != 1 or l.block < 0 for l in names)
        or any(u["markers"] for u in authors)
    ):
        return
    table = str.maketrans("асе", "ace")
    pending = []
    for pos, (person, name) in enumerate(zip(authors, names)):
        end = names[pos + 1].y if pos + 1 < len(names) else a.h
        block = [l for l in rows if name.y < l.y < end]
        contact = next((l for l in reversed(block) if "@" in l.text), None)
        if not contact or contact.y - name.y > 60:
            pending.clear()
            continue
        # Match actual raised glyphs, never a suffix guessed from flattened text.
        cut = block.index(contact) + 1
        marks = [
            code.translate(table)
            for line in block[:cut]
            for code in re.split(r"[,;]\s*", line.superscripts)
            if code
        ]
        pending.append((person, marks))
        tail = block[cut:]
        if not tail and end - contact.bottom <= 40:
            continue
        group, pending = pending, []
        institutions = [(s, lines) for s, lines in notes if lines[0] in tail]
        if not institutions or institutions[0][1][0] != tail[0]:
            continue
        indexed = {}
        for s, lines in institutions:
            label = re.match(r"^([a-gасе]|\d+)\s+", lines[0].text)
            code = label[1].translate(table) if label else ""
            indexed[code] = s, lines
        if len(indexed) != len(institutions):
            continue
        if "" in indexed and (len(indexed) > 1 or any(m for _, m in group) or tail[0].y - contact.bottom > 30):
            continue
        for author, codes in group:
            if (author.get("affiliation") and not codes) or not all(c in indexed for c in codes or [""]):
                continue
            matches = [indexed[c] for c in dict.fromkeys(codes or [""])]
            author["markers"] = list(dict.fromkeys(codes))
            _link_posts(a, author, matches, "ru_post_superscript" if codes else "ru_group_institution")


def _corroborating_lines(a, name, institution):
    """Require a second, named author note before resolving a mismatched number."""
    if a.profile == "informatics":
        initials = re.fullmatch(r"([А-ЯЁ])\.\s*([А-ЯЁ])\.\s*([А-ЯЁ][а-яё-]+)", name)
        if not initials:
            return
        first, middle, last = initials.groups()
        signature = re.compile(rf"{re.escape(last)} {first}[а-яё-]+ {middle}[а-яё-]+")
        unit = key(institution)
    elif a.profile == "corporate" and "НИУ ВШЭ" in institution:
        # Only accept an unambiguous Latin spelling in the parallel author panel.
        initials = re.fullmatch(r"([А-Я])\.\s*[А-Я]\.\s*([А-Я][а-я-]+)", name)
        if not initials:
            return
        roman = str.maketrans("абвгдезиклмнопрстуф", "abvgdeziklmnoprstuf")
        first, last = (s.lower().translate(roman).capitalize() for s in initials.groups())
        signature = re.compile(rf"{first}[a-z-]+ {re.escape(last)},?")
        unit = "nruhse"
    else:
        return
    for p in range(max(2, a.count - 4), a.count + 1):
        rows = a.rows(p)
        for i, row in enumerate(rows):
            if not signature.fullmatch(row.text):
                continue
            block = [l for l in rows[i : i + 5] if l.block == row.block]
            if unit in key(join(l.text for l in block[1:])):
                return block


def _review_links(a, authors, notes):
    """An institution printed for one person cannot stand in for all coauthors."""
    if not a.byline_rows or len(authors) < 2:
        return
    missing = [u for u in authors if not u.get("affiliation")]
    if len(missing) == 1 and len(missing[0]["markers"]) == 1 and a.profile in ("corporate", "informatics"):
        u = missing[0]
        used = {v["affiliation"] for v in authors if v.get("affiliation")}
        unused = [(s, lines) for s, lines in notes if s not in used]
        if len(unused) == 1:
            s, lines = unused[0]
            label = re.match(r"^(\d+|[a-g])\.?\s", lines[0].text)
            mark = u["markers"][0]
            if label and label[1] != mark:
                proof = _corroborating_lines(a, u["name"], s)
                if proof:
                    _link_posts(a, u, unused, "ru_cross_checked_post")
                    u["evidence"]["post_confirmation"] = a.location(proof)
                    a.flags["author_affiliation"] = (
                        f"{u['name']} 的署名上标 {mark} 与机构编号 {label[1]} 不一致，"
                        f"已依据 PDF 第 {proof[0].page} 页的署名说明关联机构，保留待复核。"
                    )
                    return
    if missing:
        names = "、".join(u["name"] for u in missing)
        a.flags["author_affiliation"] = f"原文未见可明确对应的所属机构，以下作者的机构已留空待核对。{names}"


def apply(a, meta):
    if a.evidence.get("text_credit") and a.byline_rows:
        a.absent(
            meta, "affiliations", "仅有撰稿署名，原页未列作者机构。",
            "ru_no_author_institution", pages=[a.evidence["text_credit"]["page"]],
        )
        return
    if "authors" in a.absences:
        meta.setdefault("affiliations", [])
        a.absent(meta, "affiliations", _absence_reason(a), "ru_unsigned_material")
        return
    values = []
    proof = []
    seen = set()
    authors = meta.get("authors") or []
    separate = []
    notes = extract(a, separate=separate)
    if separate:
        a.evidence["separate_credits"] = separate
    for s, rows in notes:
        k = key(s)
        if k not in seen:
            values.append(s)
            seen.add(k)
            proof.extend(row for row in rows if row not in proof)
        for au in _match_authors(a, authors, rows):
            if not au.get("affiliation"):
                au["affiliation"] = s
    if values:
        a.set(meta, "affiliations", values, proof, "ru_affiliation_note")
        a.evidence["affiliations"]["notes"] = [dict(a.location(row), quote=row.text[:160]) for row in proof]
        if len(authors) == 1:
            authors[0]["affiliation"] = authors[0].get("affiliation") or values[0]
        elif (
            len(values) == 1
            and a.profile in ("informatics", "foresight")
            and not any(u.get("markers") for u in authors)
            and not (a.profile == "foresight" and re.match(r"^(?:\d+|[a-gасе])\s", proof[0].text))
            and a.byline_rows
            and all(l.y < proof[0].y and l.page == proof[0].page for l in a.byline_rows)
        ):
            for u in authors:
                u["affiliation"] = values[0]
        if a.profile == "foresight" and (
            a.pages[0].get("superscripts") or any(not u.get("affiliation") for u in authors)
        ):
            _foresight_links(a, authors, notes)
        _review_links(a, authors, notes)
    else:
        reason = _absence_reason(a)
        if reason:
            meta.setdefault("affiliations", [])
            pages = sorted({1, a.count, *(l.page for l in a.section_credits or a.byline_rows)})
            if a.profile == "society" and separate:
                pages = sorted({note["page"] for note in separate} | {l.page for l in a.byline_rows})
            a.absent(
                meta,
                "affiliations",
                reason,
                "ru_no_author_institution",
                pages=pages,
            )
