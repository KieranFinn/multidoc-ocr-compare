"""Read Russian issue statements as a unit. A serial number in parentheses
after № is not a volume. Dates in article text are not publication dates.
"""

from collections import Counter
import re

from .source import Line, aligned, join, key

JOURNALS = {
    "school": "Экономика в школе",
    "society": "Бизнес. Общество. Власть",
    "media": "Коммуникации. Медиа. Дизайн",
    "foresight": "Форсайт",
    "hse": "Экономический журнал ВШЭ",
    "world": "Современная мировая экономика",
    "corporate": "Корпоративные финансы",
    "sociology": "Экономическая социология",
    "demography": "Демографическое обозрение",
    "informatics": "Бизнес-информатика",
}
FORMS = {key(title): code for code, title in JOURNALS.items()}
FORMS.update({"communicationsmediadesign": "media", "businessinformatics": "informatics"})
YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
ISSUE_NUMBER = r"\d+(?:\s*[-–—]\s*\d{1,2}(?!\d))?"
NUMBER = re.compile(rf"(?:№|N[º°]|No\.?)\s*({ISSUE_NUMBER})", re.I)
VOLUME = re.compile(r"(?<!\w)(?:[ТT]\.|[ТT]ом\b|volume\b|vol\.)\s*(\d+)", re.I)
PAGINATION = re.compile(r"\b[PРС]\.\s*(\d+)\s*[-–—]\s*(\d+)", re.I)
PRINTED = "ru_imprint"
NO_VOL = "刊头按期号或总期号编排，未印卷号。"
ENGLISH = {
    "society": r"Business[. ]+Society[. ]+(?:Government|Power)",
    "media": r"Communications?[. ]+Media[. ]+Design",
    "foresight": r"Foresight (?:and|&) STI Governance|Foresight[- ]Russia",
    "hse": r"HSE Economic Journal",
    "world": r"Contemporary World Economy",
    "corporate": r"(?:(?:E-)?Journal|J\.) of [CС]orporate Finance Research|[CС]orporate Finance",
    "sociology": r"Journal of Economic Sociology",
    "demography": r"Demographic Review",
    "informatics": r"Business Informatics",
}
ENGLISH = {k: re.compile(r"\b(?:" + v + r")\b", re.I) for k, v in ENGLISH.items()}
SCHOOL_NAME = (
    r'(?:журнал\s*)?[«"]?(?:экономика в школе|школьный экономический журнал|'
    r'финансовое приложение)[»"]?'
)
ISSUE_PART = (
    r"(?:\s*[,·./—–|\-]?\s*(?:(?:19|20)\d{2}(?:\s*г\.?)?|"
    r"(?:Том|[TТ]\.|№|No\.)\s*\d{1,3}(?:\s*[-–/]\s*\d{1,3})?))"
)
SCHOOL_IMPRINT = re.compile(SCHOOL_NAME + ISSUE_PART + r"*[,.]?", re.I)
SCHOOL_DETAILS = re.compile(ISSUE_PART + r"+[,.]?", re.I)


def margins(a, page):
    p = a.pages[page - 1]
    raw = a.rows(page)
    if len(raw) < 8 or max((len(l.text) for l in raw), default=0) > 1300:
        raw = a.ocr_lines(page) or raw
    margin = [
        l
        for l in raw
        if (l.y < p["h"] * 0.15 or l.y > p["h"] * 0.84) and l.bottom - l.y < 45 and len(l.text) < 230
    ]
    rows = aligned(margin, wide=True)
    # In the early design the tiny imprint is stacked to the right of the rubric.
    for lead in margin:
        if key(lead.text) == "коммуникациимедиа":
            for l in margin:
                if 0 < l.y - lead.y < 17 and re.match("ДИЗАЙН.*№", l.text, re.I):
                    rows.insert(
                        0,
                        Line(
                            page,
                            lead.x,
                            lead.y,
                            max(lead.end, l.end),
                            l.bottom,
                            l.size,
                            l.flags,
                            l.block,
                            lead.text + " " + l.text,
                        ),
                    )
    for l in raw:
        if re.match(r"выпуск\s*№.*©\s*корпоративные финансы", l.text, re.I):
            rows.insert(0, l)
    return rows


def identify(a):
    candidates = {}
    supplement = []
    pages = list(range(1, min(6, a.count) + 1))
    for p in pages:
        rows = margins(a, p)
        for line in rows:
            text = line.text
            k = key(text)
            if (
                line.y < 80
                and SCHOOL_IMPRINT.fullmatch(text)
                and k.startswith(("финансовоеприложение", "школьныйэкономическийжурнал"))
            ):
                supplement.append(line)
            for tag, code in FORMS.items():
                if tag not in k:
                    continue
                if code == "school":
                    if not SCHOOL_IMPRINT.fullmatch(text) or not (line.y < 75 and line.size <= 11):
                        continue
                elif code == "corporate":
                    if "выпуск" not in text.lower() or "©" not in text:
                        continue
                elif code == "hse":
                    if line.y > 120 or "ЭКОНОМИЧЕСКИЙ" not in text:
                        continue
                elif code == "foresight":
                    if line.y < a.pages[p - 1]["h"] * 0.8 or not YEAR.search(text) or not NUMBER.search(text):
                        continue
                elif code in ("society", "world", "demography", "sociology") and line.y > 105:
                    continue
                elif code == "media" and not (
                    "©" in text
                    or (
                        line.y > a.pages[p - 1]["h"] * 0.82
                        and YEAR.search(text)
                        and NUMBER.search(text)
                        and len(text) < 80
                    )
                ):
                    continue
                elif not (NUMBER.search(text) or YEAR.search(text)):
                    continue
                candidates.setdefault(code, []).append(line)
    if candidates:
        code = max(candidates, key=lambda c: len(candidates[c]))
        records = candidates[code]
        # When preliminary imprints disagree or lack a volume, check the
        # remaining physical pages too. Never use a date from the article body.
        if code in ("society", "corporate", "media", "informatics"):
            records = _all_imprints(a, code, records)
        return code, records
    if supplement and any(16 <= l.size <= 25 for l in a.first):
        return "school", supplement
    if a.count <= 3 and "первый номер нового журнала «Демографическое обозрение»" in a.full:
        rows = [l for l in a.first if "первый номер" in l.text or "Демографическое обозрение" in l.text]
        if len(rows) >= 2:
            return "demography", rows
    return None, []


def _all_imprints(a, code, records):
    rows = list(records)
    tags = [tag for tag, kind in FORMS.items() if kind == code]
    for page in range(7, a.count + 1):
        source = a.pages[page - 1]
        for raw in source["lines"]:
            x, y, _, bottom, _, _, _, text = raw
            if code == "corporate":
                if not re.match(r"выпуск\s*№.*©\s*корпоративные финансы", text, re.I):
                    continue
            elif code == "society":
                if not (y < 65 and "№" in text and "ЖУРНАЛ" in text):
                    continue
            elif code == "media":
                if y < source["h"] * 0.86 or "©" not in text:
                    continue
            else:
                if not (y < 70 or y > source["h"] * 0.90):
                    continue
                if len(text) > 100 or not (NUMBER.search(text) and YEAR.search(text)):
                    continue
            if (code == "corporate" or bottom - y < 40) and any(tag in key(text) for tag in tags):
                rows.append(Line(page, *raw))
    return rows


def _school(a, meta, records):
    """Check all running heads and explicit publisher/insert descriptions."""
    printed = []
    parent = None
    complete = True
    for p in range(1, a.count + 1):
        height = a.pages[p - 1]["h"]
        lines = a.rows(p)
        if len(lines) < 5 or sum(len(l.text) for l in lines) < 80:
            lines = a.ocr_lines(p) or lines
            complete &= bool(lines)
        edges = [l for l in lines if (l.y < 70 or l.y > height * 0.9) and l.size <= 11]
        for l in [*edges, *aligned(edges, wide=True)]:
            # A trailing year by itself can be the last line of a footnote.
            named = SCHOOL_IMPRINT.fullmatch(l.text)
            standalone = SCHOOL_DETAILS.fullmatch(l.text)
            if (named and YEAR.search(l.text)) or (
                (named or standalone) and (NUMBER.search(l.text) or VOLUME.search(l.text))
            ):
                printed.append(l)
        for idx, line in enumerate(lines):
            if "журнал" not in line.text.lower():
                continue
            span = lines[idx : idx + 3]
            text = " ".join(l.text for l in span)
            if re.search(r"журнал[ае]?\s*«экономика в школе»", text, re.I):
                parent = span
    vals = _ordinary("school", printed)
    if not a.evidence.get("journal"):
        if parent:
            a.set(meta, "journal", JOURNALS["school"], parent, "ru_printed_parent_journal")
        elif key(records[0].text).startswith("школьныйэкономическийжурнал"):
            a.set(meta, "journal", "Школьный экономический журнал", records[0], PRINTED)
            a.flags["imprint_supplement"] = "原文只有内刊刊名，按内刊页眉著录。"
        elif complete:
            a.absent(
                meta, "journal", "页眉只标“Финансовое приложение”增刊，全文未见母刊全名。", "ru_supplement"
            )
    for field, label in (("volume", "卷号"), ("year", "本篇出版年"), ("issue", "本篇期号")):
        if vals[field]:
            value, proof = vals[field][0]
            a.set(meta, field, value, proof, PRINTED)
        elif complete:
            a.absent(
                meta,
                field,
                "逐页核对刊头及页脚，未标%s。正文年份、学校编号和前期引文不作刊期。" % label,
                "ru_school_folios",
            )


def _issue_value(number):
    return int(number) if number.isdigit() else re.sub(r"\s*[-–—]\s*", "-", number)


def _hse(a, records):
    # Check even/odd running heads separately. The year and issue alternate.
    years, issues, vols = [], [], []
    for l in records:
        y = YEAR.search(l.text)
        n = NUMBER.search(l.text)
        if y:
            years.append((int(y.group()), l))
        if n:
            issues.append((_issue_value(n[1]), l))
    # The DOI contains a volume in this publisher's scheme. Require the
    # independently printed year and issue to agree before using that segment.
    for page in range(1, min(3, a.count) + 1):
        lines = a.lines(page)
        for pos, l in enumerate(lines):
            doi = re.search(r"10\.17323/1813-8691-(20\d\d)-(\d+)-(\d+)-(\d+)-(\d+)", l.text)
            loc = lines[max(0, pos - 2) : pos + 1]
            cite = re.search(
                r"(?:журнал ВШЭ|HSE Economic Journal)[.,]?\s*(20\d\d)"
                rf"(?:;\s*(\d+)\s*\(({ISSUE_NUMBER})\)|\.\s*Т\.\s*(\d+)\.\s*№\s*({ISSUE_NUMBER}))",
                " ".join(t.text for t in loc),
                re.I,
            )
            if doi or cite:
                m = doi or cite
                year = int(m[1])
                vol = int(m[2] or m[4])
                num = _issue_value(m[3] or m[5])
                if (not years or years[0][0] == year) and (cite or not issues or issues[0][0] == num):
                    if cite and issues and issues[0][0] != num:
                        a.flags["imprint_issue"] = "页眉与本文推荐引用的期号不同，按推荐引用著录。"
                        issues = [(num, loc)]
                    vols.append((vol, l if doi else loc))
                    if not years:
                        years.append((year, l if doi else loc))
                    if not issues:
                        issues.append((num, l if doi else loc))
    return {"year": years, "volume": vols, "issue": issues}


def _ordinary(code, records):
    result = {"year": [], "volume": [], "issue": []}
    for l in records:
        text = l.text
        y = YEAR.search(text)
        n = NUMBER.search(text)
        v = VOLUME.search(text)
        if y:
            result["year"].append((int(y.group()), l))
        if n:
            result["issue"].append((_issue_value(n[1]), l))
        if v:
            result["volume"].append((int(v[1]), l))
        if code == "demography" and not n:
            compact = re.search(r"20\d\d\.\s*(\d+)\s*\((\d+)\)", text)
            if compact:
                result["volume"].append((int(compact[1]), l))
                result["issue"].append((int(compact[2]), l))
    return result


def _pagination(a, meta, records):
    if a.profile == "demography":
        for l in records:
            m = re.search(r":\s*(\d+)\s*[-–—]\s*(\d+)", l.text)
            if m and int(m[1]) <= int(m[2]):
                if int(m[2]) - int(m[1]) + 1 != a.count:
                    a.flags["imprint_pages"] = "刊头明列%s–%s，和文件实际%d页不符，按刊头著录。" % (
                        m[1],
                        m[2],
                        a.count,
                    )
                a.set(meta, "pages", m[1] + "-" + m[2], l, "ru_printed_range")
                return
    if a.profile == "informatics":
        for l in records:
            m = PAGINATION.search(l.text)
            if m and "Business Informatics" in l.text:
                a.set(meta, "pages", m[1] + "-" + m[2], l, "ru_translated_article")
                return
    # Determine printed folios by offset consistency, not the PDF page count alone.
    votes = {}
    ends = (
        list(range(1, a.count + 1))
        if a.profile in ("school", "media")
        else sorted({1, 2, 3, a.count - 1, a.count} & set(range(1, a.count + 1)))
    )
    for p in ends:
        seen = set()
        h = a.pages[p - 1]["h"]
        rows = a.rows(p)
        if len(rows) < 8:
            rows += a.ocr_lines(p)
        for l in rows:
            if not (l.y < h * 0.15 or l.y > h * 0.85):
                continue
            text = l.text
            if a.profile == "media" and "©" in text:
                text = re.sub(r"©.*?20\d\d", "", text).strip()
            if re.fullmatch(r"[1-9]\d{0,2}", text):
                start = int(text) - p + 1
                if start > 0 and start not in seen:
                    votes.setdefault(start, []).append(l)
                    seen.add(start)
    if votes:
        start, proof = max(votes.items(), key=lambda pair: len(pair[1]))
        if len(proof) >= 2 and (len(proof) >= len(ends) / 2 or len(votes) == 1):
            a.set(meta, "pages", "%s-%s" % (start, start + a.count - 1), proof, "ru_folios")
            return
    if a.profile == "school":
        for p in ends:
            for l in a.ocr_lines(p):
                if l.y > a.h * 0.85 and re.fullmatch(r"[1-9]\d{0,2}", l.text):
                    start = int(l.text) - p + 1
                    if start > 0 and (not votes or start in votes):
                        a.set(meta, "pages", "%s-%s" % (start, start + a.count - 1), l, "ru_ocr_folio")
                        return
        if (
            not votes
            and all(a.ocr_lines(p) for p in ends)
            and all(
                not re.search(r"\d", l.text)
                for p in ends
                for l in a.ocr_lines(p)
                if l.y > a.h * 0.90 and len(l.text) < 8
            )
        ):
            a.absent(meta, "pages", "原页边缘未印可见页码，嵌入层仅见控制字符。", "ru_no_visible_folios")
    if (
        a.profile == "media"
        and not votes
        and all(a.ocr_lines(p) for p in ends)
        and all(not re.search(r"^\d{1,3}$", l.text) for p in ends for l in a.ocr_lines(p) if l.y > a.h * 0.88)
    ):
        a.absent(meta, "pages", "页脚只印版权信息或短横线，未见连续原刊页码。", "ru_unpaginated")


def check_folios(a, meta):
    """Check the society journal's bottom-right folios after the article start is known."""
    rule = a.evidence.get("pages", {}).get("rule")
    if a.profile != "society" or rule not in ("ru_folios", "ru_article_folios"):
        return
    span = meta["pages"]["value"]
    first = int(span.split("-")[0])
    conflicts = []
    for p in range(a.start, a.count + 1):
        page = a.pages[p - 1]
        printed = {
            int(row.text)
            for row in a.rows(p)
            if row.x > page["w"] * 0.85
            and row.y > page["h"] * 0.93
            and re.fullmatch(r"[1-9]\d{0,2}", row.text)
        }
        expected = first + p - a.start
        if len(printed) == 1 and expected not in printed:
            (actual,) = printed
            conflicts.append(f"PDF 第 {p} 页印为 {actual}，按页序推算为 {expected}。")
    if conflicts:
        a.flags["imprint_pages"] = f"页码不连续，保留页段 {span} 待核对。" + "".join(conflicts)


def english_citations(a, *, for_title=False):
    """Only accept a publisher-labelled citation, keeping its original column."""
    pattern = ENGLISH[a.profile]
    for page in range(1, min(2, a.count) + 1):
        rows = sorted(a.rows(page), key=lambda l: (l.y, l.x))
        for n, lead in enumerate(rows):
            if not re.match(r"^(Цитирование|Citation|For citation)\s*:", lead.text, re.I):
                continue
            span = [lead]
            for line in rows[n + 1 :]:
                if line.y - span[-1].bottom > 12 or len(span) >= 9:
                    break
                if abs(line.x - lead.x) < 18:
                    span.append(line)
            for end in range(1, len(span) + 1):
                text = join((l.text for l in span[:end]), article=a if for_title else None)
                match = pattern.search(text)
                if match:
                    yield text[: match.start()], match.group(), span[:end]
                    break


def _english_journal(a, meta):
    """Use a running title or the article's own citation, never a bibliography."""
    code = a.profile
    pattern = ENGLISH.get(code)
    if code == "foresight":
        for _, title, span in english_citations(a):
            a.set(meta, "journal_en", title, span, "ru_citation_journal_en")
            return
    if pattern:
        for p, page in enumerate(a.pages, 1):
            for raw in page["lines"]:
                x, y, _, bottom, _, _, _, text = raw
                if code == "corporate":
                    # On rotated spines the section name may be letter-spaced.
                    spine = (
                        x < 75
                        and bottom - y > page["h"] * 0.35
                        and pattern.match(text)
                        and re.search(r"\b(?:[А-ЯЁ]\s+){3,}[А-ЯЁ]\b", text)
                    )
                    if (x > 75 and y > 48) or not ("©" in text or re.search(r"\b[А-ЯЁ]{4,}", text) or spine):
                        continue
                elif code == "foresight":
                    if y < page["h"] * 0.90 or len(text) > 36:
                        continue
                elif code == "hse":
                    if y > 105 and p > 2:
                        continue
                elif code == "media" and y >= page["h"] * 0.84:
                    # Some even pages print the imprint just above the usual footer.
                    if not re.fullmatch(
                        r"(?:\d+\s+)?(?:©\s*)?Communications?[. ]+Media[. ]+Design,\s*"
                        r"Vol(?:ume|\.)\s*\d+,\s*№\s*\d+,\s*(?:19|20)\d\d(?:\s+\d+)?",
                        text,
                        re.I,
                    ):
                        continue
                elif y > 80 and y < page["h"] * 0.87:
                    continue
                rows = [Line(p, *raw)]
                match = pattern.search(text)
                if not match:
                    continue
                # An entry in the bibliography may itself mention the same journal.
                # Require a masthead, not just a title and a year near the page edge.
                if code in ("demography", "informatics", "media") and not re.fullmatch(
                    r"(?:\d+\s+)?(?:©\s*)?", text[: match.start()]
                ):
                    continue
                if code in ("media", "society", "demography", "world", "sociology", "informatics"):
                    if not (YEAR.search(text) or NUMBER.search(text) or "©" in text):
                        continue
                if code == "hse" and y > 105 and not (YEAR.search(text) or "журнал" in text.lower()):
                    continue
                value = match.group()
                if not value.lower().startswith("j. of "):
                    value = value.replace("С", "C").replace("с", "c")
                a.set(meta, "journal_en", value, rows, "ru_printed_journal_en")
                return
    if meta.get("journal_en"):
        a.clear(meta, "journal_en", "ru_no_english_masthead")


def apply(a, meta):
    a.profile, records = identify(a)
    code = a.profile
    if not code:
        return False
    name = JOURNALS[code]
    if not any(key(name) in key(l.text) for l in records):
        name = {"media": "Communications. Media. Design", "informatics": "Business Informatics"}.get(code)
    if name:
        proof = next(l for l in records if key(name) in key(l.text))
        a.set(meta, "journal", name, proof, PRINTED)
    _english_journal(a, meta)
    if code == "demography" and any("первый номер" in l.text for l in records):
        a.set(meta, "issue", 1, records[0], "ru_editorial_first_issue")
        for field, label in (("year", "年份"), ("volume", "卷号"), ("pages", "页码")):
            a.absent(meta, field, "创刊致辞仅自述为第一期，未印%s。" % label, "ru_first_editorial")
        return True
    _pagination(a, meta, records)
    if code == "school":
        _school(a, meta, records)
        return True
    values = _hse(a, records) if code == "hse" else _ordinary(code, records)
    for field, found in values.items():
        if found:
            votes = Counter(v for v, _ in found)
            winner = votes.most_common(1)[0][0]
            proof = next(l for v, l in found if v == winner)
            a.set(meta, field, winner, proof, PRINTED)
            if len(votes) > 1:
                a.flags["imprint_" + field] = "刊期印字不一致，采用重复最多的值，同票按先后顺序。%s" % dict(
                    votes
                )
        elif (
            field == "year"
            and code == "media"
            and values["issue"]
            and not any("©" in row[-1] and YEAR.search(row[-1]) for page in a.pages for row in page["lines"])
        ):
            a.absent(meta, "year", "逐页版权行只列卷期，未印出版年。", "ru_undated_copyright")
        elif (
            field == "volume" and code in ("corporate", "society", "informatics", "media") and values["issue"]
        ):
            a.absent(meta, "volume", NO_VOL, "ru_numbered_only")
    return True
