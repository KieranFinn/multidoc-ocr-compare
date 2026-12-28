"""Split a reference only where complete works begin on distinct physical lines."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from copy import deepcopy

_YEAR = re.compile(r"(?<!\d)(?:17|18|19|20)\d{2}(?!\d)")
_ORD = re.compile(r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})\s*[.)])\s*")
_PAREN = re.compile(r"\(((?:17|18|19|20)\d{2}[а-яa-z]?)\)")
_ITALIC = re.compile(r"</?(?:b|i|u|em|strong)>", re.I)


def _key(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text or "").casefold() if c.isalnum())


def _search(rows, raw):
    text = "".join(_key(row.text) for row in rows)
    target = _key(_ITALIC.sub("", raw))
    loc = text.find(target)
    if not target or loc == -1 or text.find(target, loc + 1) >= 0:
        return
    finish = loc + len(target)
    buf = []
    offset = 0
    for row in rows:
        n = len(_key(row.text))
        if offset >= finish:
            break
        if n and offset + n > loc:
            if not buf and offset < loc or offset + n > finish:
                return
            buf.append(row)
        offset += n
    return buf


def _page_lines(a, item, cache):
    p = item.get("page")
    if type(p) is not int or not 1 <= p <= a.count or item.get("page_end", p) != p:
        return
    if p not in cache:
        cache[p] = a.rows(p)
    rows = cache[p]
    text = item["raw"].strip()
    native = _search(rows, text)
    if native:
        return native
    b = item.get("box")
    ocr = a.ocr(p)
    if not b or not ocr.get("w"):
        return
    w = a.pages[p - 1]["w"] / ocr["w"]
    h = a.pages[p - 1]["h"] / ocr["h"]
    x, y, end, bottom = b[0] * w, b[1] * h, b[2] * w, b[3] * h
    same = [r for r in rows if r.bottom > y - 14 and r.y < bottom + 30 and r.x < end + 3 and r.end > x - 3]
    for band in (same, sorted(same, key=lambda r: (round(r.y / 3), r.x))):
        native = _search(band, text)
        if native:
            return native


_REPEAT = re.compile(r"^(?:[—–]{2,}|[_-]{3,})\s*[.,]?\s*")
_NUM = re.compile(r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})(?:[.)]\s*|\s+))")
_NAMES = r"[A-Za-zА-Яа-яЁёÀ-ÿĀ-žŒœȘșȚț'’\-]+"
_CAP = r"[A-ZÀ-ÝА-ЯЁŒ]"
_INIT = rf"{_CAP}(?:[.-]{_CAP})*\.?"
_UPPER = r"[A-ZÀ-ÝА-ЯЁŒ][A-ZÀ-ÝА-ЯЁŒ'’\-]{2,}"
_HEAD = re.compile(
    rf"^(?:(?:du|de|der|den|des|von|van|d['’])\s*){{0,3}}({_CAP}{_NAMES})"
    rf"(?:\s+{_NAMES}){{0,2}}(?:,?\s+(?:\(?{_INIT}\.?|\(\d{{4}}\)|{_CAP}[\w\-]+[,.])|,\s*)"
)
_ABNT = re.compile(
    rf"^(?:{_UPPER}(?:\s+{_UPPER}){{0,2}})(?:\s*,\s*{_CAP}|\s+{_CAP}[a-zà-ÿ]{{2,}}(?:[,.]|\s+{_CAP}))"
)
_LONG_KEY = re.compile(
    rf"^({_UPPER})(?:\s+[–-]\s+{_UPPER})?\s+((?:18|19|20)\d{{2}})(?:-\d{{4}})?\s+{_CAP}\.\s+{_UPPER}"
)
_MEDICAL = re.compile(rf"^(?:d['’])?{_CAP}{_NAMES}\s+{_CAP}{{1,5}}(?:,\s*{_CAP}{_NAMES}\s+{_CAP}{{1,5}}|\. )")
_FRENCH_DASH = re.compile(rf"^{_UPPER}\s*\({_CAP}[\w.-]{{0,7}}\)")
_CYRILLIC_LIST = re.compile(r"^(?:[А-ЯЁ][а-яё-]{2,}\s+(?:[А-ЯЁ]\.\s*){1,2},\s*){2,}$")
_REJECT = re.compile(
    r"(?i)^(?:in[:. ]|dans |ed\.|par |doi\s*:|issn|isbn|www\.|https?[:.]|url\s*:|p+\.\s|"
    r"vol\.|в кн|в сб|цитируется|пер\.|дата обращения|reprinted|translated|consult[ée]|recuperado|"
    r"на сайте|режим доступа|наряду|источник|accessed|disponível|acesso|tradu[çc]|available|"
    r"note\s+\d|voir |edited by|sous la dir|отв\.|под ред|[№#]|figure |table |ibidem|ibid\b)"
)
_TAIL = re.compile(
    r"(?i)(?:\.\s+(?:in|dans|em|в кн|в сб)\s*:?|(?:^|\s)(?:in:|p+\.|n°|vol\.|v\.|с\.|"
    r"под ред\.|dir\.|[№#]|trad\.|пер\.|cf\.|voir|doi:?|acesso em:?|https?://|//|et|&|and|e))\s*$"
)
_END = re.compile(r"(?:[\d.!?)]|(?i:https?://|doi:\s*|10\.\d+/)\S{7,}|(?i:\.pdf|university press))$")
_IMPRINT = re.compile(
    r"(?i)(?:\d\s*[-–—]\s*\d|\w[.:]\s+\w|\b\d+\s*p\.|(?:https?:|doi:|//)|"
    r"\b(?:vol\.|[vт]\.|pp?\.|ed\.|press|éd\.|editora|editions|revue|journal|springer|gallimard)\b|"
    r"\b(?:17|18|19|20)\d\d[a-z]?\s*[,;:]\s*\d+)"
)


def _plain(s):
    return " ".join(_ITALIC.sub("", s).replace("*", "").split())


def _style(text, numbered):
    s = _plain(text)
    if numbered:
        s = _NUM.sub("", s).lstrip().lstrip()
    s = re.sub(r"^[-•]\s*", "", s, count=1) if not _REPEAT.match(s) else s
    if _REJECT.match(s) or not _YEAR.search(s) or len(s) < 29:
        return
    repeat = _REPEAT.match(s)
    if repeat:
        return "ditto"
    if re.fullmatch(
        r"[А-ЯЁ][а-яё]+\s+(?:[а-яё]+\s+){1,5}«[^»]{18,155}»\s*\(\d{4}\)\.\s+.{12,}https?://\S+", s
    ):
        return "institutional"
    if _FRENCH_DASH.match(s) and re.search(r"\.\s*—\s*", s):
        return "dash"
    if _LONG_KEY.match(s):
        return "keyed"
    if _MEDICAL.match(s) and re.search(r"\b(?:19|20)\d{2}\s*(?:[;:]|,\s*\d+:)", s):
        return "medical"
    date = _PAREN.search(s)
    if date and 1 < date.start() <= 220:
        names = s[: date.start()].strip()
        if re.match(
            r"^(?:Ministère|Institut|Commission|Conseil|Ministério|Instituto)\s+[a-zà-ÿ]", names
        ) and not re.search(r"[;:/\d]", names):
            return "author_year"
        if not re.search(r"[;:/\d\[\]«»“”?!]|(?i:\b(?:ed|dir|ред|org|сост|eds)\.\))", names) and (
            re.match(rf"^{_CAP}{_NAMES}(?:\s+{_CAP}{_NAMES})?[,]?$", names) or _HEAD.match(names + " ")
        ):
            return "author_year"
    if _ABNT.match(s) and (_IMPRINT.search(s) or s.count(",") >= 2):
        return "caps"
    if (
        re.match(rf"^{_CAP}{_NAMES},\s+{_CAP}(?:{_NAMES})?\.", s)
        and _IMPRINT.search(s)
        and re.search(r"(?:17|18|19|20)\d{2}\.?$", s)
    ):
        return "surname"
    m = _YEAR.search(s)
    if (
        m
        and m.start() <= 200
        and _HEAD.match(s)
        and re.search(rf"(?:\b{_CAP}\.|{_CAP}{{2}})\s*,?\s*$", s[: m.start()])
    ):
        return "initial_year"
    if numbered and _HEAD.match(s) and _IMPRINT.search(s):
        return "numbered"


def _tail(s):
    return _TAIL.search(s) and not re.search(r"\b\d+\s+p\.$", s)


def _complete(s, kind, numbered):
    if not kind:
        return False
    s = _plain(s)
    if numbered:
        s = _NUM.sub("", s)
    if len(s) < 33 or sum(ch.isalpha() for ch in s) < 19:
        return False
    if (
        _tail(s)
        or not _END.search(s)
        or any(s.count(left) != s.count(right) for left, right in (("(", ")"), ("[", "]"), ("«", "»")))
    ):
        return False
    if kind in ("author_year", "ditto", "initial_year"):
        date = _PAREN.search(s) if kind == "author_year" else _YEAR.search(s)
        if date and date.start() < 16 and kind == "ditto" and len(s[date.end() :]) < 22:
            return False
        if kind != "ditto" and len(s[date.end() :]) < 24:
            return False
    if kind == "institutional":
        return True
    if kind == "dash":
        return bool(re.search(r"\.\s*—\s+.{5,}\.\s*—\s+.{5,}", s))
    return _IMPRINT.search(s) or (kind in ("caps", "keyed", "ditto") and s.count(",") >= 2 and len(s) >= 40)


def _final(s):
    s = _plain(s)
    return _END.search(s) and not _tail(s)


def _candidate_break(rows, i, numbered, raw):
    first, prev, line = rows[0], rows[i - 1], rows[i]
    if prev.page == line.page:
        if line.y - prev.y < min(5, line.size * 0.73) or line.y - prev.y > max(75, 6 * line.size):
            return
        if abs(line.x - first.x) > 4:
            # A repeated-author line can be followed by an explicitly signed
            # entry that is aligned with its continuation indent.
            if not (
                line.x < first.x
                and first.x - line.x <= 20
                or (
                    line.text.startswith(". (")
                    and 0 < line.x - first.x <= 30
                    and re.search(r"\n[—–]{2,}\.\s*\(", raw)
                )
                or _REPEAT.match(first.text)
                and abs(line.x - prev.x) <= 3
            ):
                return
    elif line.page != prev.page + 1:
        return
    ahead = " ".join(r.text for r in rows[i:])[:850]
    left = " ".join(r.text for r in rows[:i])
    if not _YEAR.search(left) or not _YEAR.search(ahead) or not _final(left):
        return
    if numbered and not _NUM.match(ahead):
        return
    kind = _style(ahead, numbered)
    if not kind and ahead.startswith(". (") and re.search(r"\n[—–]{2,}\.\s*\(", raw):
        kind = "ditto"
    if not kind:
        return
    if kind in ("initial_year", "medical", "caps", "keyed", "surname") and not numbered:
        if prev.page == line.page and line.block == prev.block and line.y - prev.y < 1.52 * line.size:
            return
    return kind


def _split_native(rows, text, numbered):
    parts = [0]
    for j in range(1, len(rows)):
        if _candidate_break(rows, j, numbered, text):
            parts.append(j)
    if len(parts) < 2:
        return
    parts.append(len(rows))
    # Anchor on printed words rather than spaces. Keep punctuation, emphasis,
    # URLs and repeated-author dashes in the source string exactly as deposited.
    offsets = [0]
    for split in parts[1:-1]:
        n = sum(len(_key(l.text)) for l in rows[:split])
        places = [m for m in re.finditer(r"\s+", text) if len(_key(_ITALIC.sub("", text[: m.start()]))) == n]
        if not places:
            return
        offsets.append(places[0].end())
    offsets.append(len(text))
    pieces = []
    for j, lo in enumerate(offsets[:-1]):
        raw = text[lo : offsets[j + 1]].strip()
        selected = rows[parts[j] : parts[j + 1]]
        if _key(_ITALIC.sub("", raw)) != _key(" ".join(l.text for l in selected)):
            return
        pieces.append((raw, selected))
    return pieces


def _spanning_rows(a, item, cache):
    """Require an explicit cross-page OCR block and exact native runs on
    both consecutive physical pages. Never bridge a title or an unknown leaf.
    """
    p = item["page"]
    if p + 1 > min(a.count, getattr(a, "article_end", None) or a.count):
        return
    block = next(
        (b for b in a.ocr(p).get("unified", []) if item.get("uid") and b.get("uid") == item["uid"]), {}
    )
    cross = block.get("cross_page") or {}
    if not cross.get("spans") or cross.get("pages") != [p, p + 1]:
        return
    target = _key(_ITALIC.sub("", item["raw"]))
    left = cache[p]
    if p + 1 not in cache:
        cache[p + 1] = a.rows(p + 1)
    right = cache[p + 1]
    options = []
    for i, line in enumerate(left):
        if not _key(line.text) or not target.startswith(_key(line.text)):
            continue
        pos = 0
        for j, part in enumerate(left[i:], i):
            key = _key(part.text)
            if not key or not target.startswith(key, pos):
                break
            pos += len(key)
            if pos < 30 or pos + 30 > len(target) or not _final(part.text):
                continue
            matched = _search(right, target[pos:])
            if matched and matched[0].y < 0.31 * a.pages[p]["h"]:
                options.append(left[i : j + 1] + matched)
    return options[0] if len(options) == 1 else None


def _ocr_pieces(a, item, numbered):
    """Image-only pages: at least two independent readings must each
    start the next entry on a new line within the exact same OCR block.
    """
    from dataclasses import replace

    p = item["page"]
    if len(a.rows(p)) > 3 and sum(len(l.text) for l in a.rows(p)) > 180:
        return
    block = next(
        (b for b in a.ocr(p).get("unified", []) if item.get("uid") and b.get("uid") == item["uid"]), {}
    )
    main = block.get("main_text") or ""
    raw = item["raw"]
    if (
        "\n" not in main
        or _key(_ITALIC.sub("", main)) != _key(_ITALIC.sub("", raw))
        or (block.get("cross_page") or {}).get("spans")
    ):
        return
    readings = block.get("readings") or []
    src = next(
        (l for l in a.ocr_lines(p) if a.ocr(p)["unified"][-l.block - 1].get("uid") == item["uid"]), None
    )
    if not src:
        return
    offsets = [0]
    for delim in re.finditer(r"\n+", main):
        left, right = main[: delim.start()], main[delim.end() :]
        if not _YEAR.search(left) or not _final(left) or not _style(right, numbered):
            continue
        probe = _key(_ITALIC.sub("", right))[:36]
        if len(probe) < 27:
            continue
        witnesses = {
            r.get("ch")
            for r in readings
            if r.get("ch")
            and any(
                _key(_ITALIC.sub("", line)).startswith(probe)
                for line in (r.get("text") or "").splitlines()[1:]
            )
        }
        if len(witnesses) < 2:
            continue
        n = len(_key(_ITALIC.sub("", left)))
        found = next(
            (m.end() for m in re.finditer(r"\s+", raw) if len(_key(_ITALIC.sub("", raw[: m.start()]))) == n),
            None,
        )
        if found:
            offsets.append(found)
    if len(offsets) <= 1:
        return
    offsets.append(len(raw))
    parts = []
    for j, idx in enumerate(offsets[:-1]):
        s = raw[idx : offsets[j + 1]].strip()
        parts.append((s, [replace(src, text=s)]))
    return parts


def _supplement_first(a, cache, pieces, index, numbered):
    """A hanging continuation cannot be the start of an author list.
    Recover only an immediately preceding standalone row consisting
    exclusively of comma-terminated Cyrillic surnames and initials.
    """
    raw, rows = pieces[0]
    if index or numbered or rows[0].block < 0 or not re.match(r"^[А-ЯЁ][а-яё-]+\s+[А-ЯЁ]\.", raw):
        return
    line = rows[0]
    candidates = [
        l
        for l in cache.get(line.page, [])
        if -1 <= line.y - l.bottom <= 4
        and 4 <= line.x - l.x <= 25
        and abs(l.size - line.size) < 0.5
        and _CYRILLIC_LIST.fullmatch(l.text)
        and abs(pieces[1][1][0].x - l.x) <= 2
    ]
    if len(candidates) == 1:
        row = candidates[0]
        pieces[0] = (row.text + " " + raw, [row, *rows])
        return row.text


def _segments(a, item, cache, index):
    text = item.get("raw") or ""
    numbered = item.get("style") in ("numbered", "bracketed") and bool(item.get("num"))
    page = item.get("page")
    if (
        item.get("style") not in ("numbered", "bracketed", "authoryear")
        or numbered != bool(item.get("num"))
        or item.get("joined_piece")
        or type(page) is not int
        or item.get("page_end", page) != page
        or not (getattr(a, "article_start", None) or a.start)
        <= page
        <= min(a.count, getattr(a, "article_end", None) or a.count)
        or len(text) < 68
        or len(text) > 3300
        or len(_YEAR.findall(text)) < 2
        or "\ufffd" in text
        or re.search(r"(?i)<sup>|(?:^|\s)Note\s+\d+\b", text)
    ):
        return
    rows = _page_lines(a, item, cache)
    if not rows:
        rows = _spanning_rows(a, item, cache)
    if rows:
        pieces = _split_native(rows, text, numbered)
    else:
        pieces = _ocr_pieces(a, item, numbered)
    if not pieces or len(pieces) > 8:
        return
    if (
        item.get("style") != "authoryear"
        and not numbered
        and any(_style(s, False) != "author_year" for s, _ in pieces)
    ):
        return
    if any(not _complete(s, _style(s, numbered), numbered) for s, _ in pieces):
        return
    # Every pair must really begin on distinct physical lines.
    if any(parts[0].page != parts[-1].page for _, parts in pieces):
        return
    if numbered:
        nums = [_NUM.match(_plain(s)) for s, _ in pieces]
        if not all(nums) or not str(item.get("num")).isdigit():
            return
        start = int(item["num"])
        if any(int(m[1] or m[2]) != start + i for i, m in enumerate(nums)):
            return
    else:
        if any(_ORD.match(_plain(s)) for s, _ in pieces):
            return
    extra = _supplement_first(a, cache, pieces, index, numbered)
    return pieces, extra


def _head(s, numbered):
    s = _plain(s)
    if numbered:
        s = _NUM.sub("", s).lstrip()
    if not _REPEAT.match(s):
        s = re.sub(r"^[-•]\s*", "", s)
    return s


def _date(s, kind):
    if kind == "dash":
        s = s.split("—")[-1]
    if kind == "keyed":
        return _LONG_KEY.match(s)[2]
    if kind == "medical":
        hit = re.search(r"\b((?:19|20)\d{2})\s*(?:[;:]|,\s*\d+:)", s)
        return hit[1] if hit else None
    if kind in ("author_year", "institutional"):
        return _PAREN.search(s)[1]
    s = re.split(r"(?i)https?://|doi\s*:|acesso em|dispon[ií]vel em|consulté le|дата обращения", s)[0]
    s = re.sub(r"\b\d+\s*[-–—]\s*\d+\b", "", s)
    hit = re.match(r"^[—–_-]+\s*[.,]?\s*\(?((?:17|18|19|20)\d{2}[a-zа-я]?)\b", s)
    if hit:
        return hit[1]
    years = set(re.findall(r"\b(?:17|18|19|20)\d{2}[a-zа-я]?\b", s))
    return years.pop() if len(years) == 1 else None


def _dash_fields(row, s):
    # French small-cap surnames and parenthesized initials are followed
    # by distinct printed title / imprint separators.
    chunks = re.split(r"\.\s*—\s+", s)
    if len(chunks) < 3:
        return
    authors, title, imprint = chunks[:3]
    people = re.split(r",\s*(?=[A-ZÀ-Ý])", authors)
    if not all(_FRENCH_DASH.fullmatch(t) for t in people):
        return
    row.update(authors_raw=authors, authors=people, title=title, source=None)
    head = re.split(r"(?i),\s*(?:vol\.|n[°º]|tome|pp?\.)", imprint)
    if len(head) > 1:
        row["source"] = head[0]
    elif " : " in imprint:
        row["publisher"] = imprint.split(" : ", 1)[1].split(",")[0]


def _refresh(row, s, kind, year):
    if year:
        row["year"] = year
    if kind == "dash":
        _dash_fields(row, s)
    elif kind == "medical":
        # Vancouver month-free citations may print "year, volume" in
        # place of "year;volume". A page ending in 19xx is not a year.
        from layoutx.latin.bibliography import _medical

        tmp = re.sub(r"(?<=\d{4})\s*[,;]\s*(?=\d{1,4}(?:\(\d+\))?\s*:)", ";", s)
        tmp = re.sub(r"(?<=\d):\s+(?=\d)", ":", tmp)
        if _medical({"raw": tmp}).get("authors"):
            values = _medical({"raw": tmp})
            values.pop("raw")
            row.update(values)
    elif kind == "institutional":
        date = _PAREN.search(s)
        row.update(authors_raw=None, authors=[], title=s[: date.start()].strip(), source=None)
    elif kind == "author_year":
        date = _PAREN.search(s)
        front = s[: date.start()].strip()
        rest = s[date.end() :].lstrip(" .,:")
        if " // " in rest:
            title, imprint = rest.split(" // ", 1)
            if len(title) >= 12:
                row["title"] = title.rstrip(". ")
                match = re.search(r"№\s*(\d+)\b", imprint)
                if match:
                    row["issue"] = match[1]
        if row.get("authors_raw") and _key(row["authors_raw"]) not in _key(front):
            row.update(authors_raw=front, authors=[front])
    elif kind == "ditto" and (hit := _REPEAT.match(s)):
        # Preserve the dash as printed. Do not invent a name in this row.
        row.update(authors_raw=hit[0].rstrip(" ,."), authors=[])
    for k in ("title", "source"):
        value = row.get(k)
        if value and (not _key(value) or re.match(r"(?i)^[).,;:]|^(?:https?:|doi\s*:|pp?\.\s*\d)", value)):
            row[k] = None


_INTERNET = re.compile(
    r"^(?P<authors_raw>[^.]{4,260})\.\s+(?P<title>.{12,370}?)\.\s+"
    r"(?P<source>[A-Z][\w .&-]{1,55}?)\s*(?:\[Internet\])?\.?\s+"
    r"\(?(?P<year>(?:19|20)\d{2})\)?(?:\s+\[cited [^\]]{5,55}\])?(?:\s*[,;]\s*|\s+)"
    r"(?P<volume>\d{1,3})(?:\((?P<issue>[\w ]{1,14})\))?\s*[:,]\s*"
    r"(?P<pages>e?\d{1,7}(?:[-–—]\d{1,6})?)\b"
)
_BOOK = re.compile(
    r"(?P<title>[^*]{10,240}?)\.\s+(?P<place>[A-ZÀ-Ý][\w'-]+(?: [A-ZÀ-Ý][\w'-]+){0,2}(?:, [A-Z]{2})?)"
    r": (?P<pub>[^,;]{2,55})(?:,\s*(?:19|20)\d{2})?\.$"
)
_BOLD = re.compile(
    r"^.{2,140}?\s+((?:18|19|20)\d{2})\.\s+(.{10,230}?)\.\s+\*\*(.+?)\s+"
    r"(\d{1,3})(?::\*\*|\*\*(?:\((\d+)\))?:)(\d{1,4}[-–]\d{1,4})\.$"
)


def _special_fields(row, s, kind):
    """Resolve bounded structures not covered by the general parser."""
    # The matched block includes place, date, volume and page or eLocator.
    # A survey year in the title and a retrieval year are not publication dates.
    article = _INTERNET.match(s)
    if article and re.search(r"(?:^|,\s*)(?:de |d['’])?[A-ZÀ-Ý][\w’'‐-]+ [A-Z]{1,5}(?=,|$)", article[1]):
        found = article.groupdict()
        found["pages"] = found["pages"].replace("–", "-").replace("—", "-")
        found["authors"] = [t.strip() for t in article[1].split(",") if t.strip().lower() != "et al"]
        found["et_al"] = bool(re.search(r"\bet al$", article[1]))
        row.update(found)
        return
    if kind == "keyed":
        key = re.match(
            rf"^.+?\s+\d{{4}}(?:-\d{{4}})?\s+((?:{_CAP}\.\s+{_UPPER})(?:\s+–\s+{_CAP}\.\s+{_UPPER})?)", s
        )
        if key:
            row.update(authors_raw=key[1], authors=key[1].split(" – "))
    if kind == "numbered" and s.startswith("Arrêt "):
        body = re.split(r",\s*https?://", s, maxsplit=1)[0]
        row.update(title=body, authors_raw=None, authors=[], source=None)
    if kind == "author_year":
        date = _PAREN.search(s)
        rest = s[date.end() :].strip(" .,:") + "."
        head = s[: date.start()].strip()
        original = _key(row.get("authors_raw") or "")
        if _key(head) != original and len(head) < 152 and original and _key(head).startswith(original):
            row["authors_raw"] = head
            if re.fullmatch(rf"(?:{_CAP}{_NAMES}\s+{_INIT},\s*)+{_CAP}{_NAMES}\s+{_INIT}", head):
                row["authors"] = head.split(", ")
        if book := _BOOK.fullmatch(rest):
            row.update(title=book["title"], publisher=book["pub"], source=None)
        elif re.match(r"[^.]{12,190}\.\s+In\s*:", rest):
            row["title"] = rest.partition(". ")[0]
            row["source"] = None
        elif re.fullmatch(r"[^.]{13,199}\.\s+[^.]{3,80},\s*\d{1,4}(?:\(\d{1,3}\))?,\s*\d+[-–]\d+\.", rest):
            title, tail = rest.split(". ", 1)
            row.update(title=title, source=tail.split(",", 1)[0])
    raw = row["raw"]
    if kind in ("caps", "initial_year", "ditto", "author_year", "surname"):
        m = _BOLD.match(raw)
        if m and not re.search(r"[.:]{2}", m[3]):
            row.update(
                year=m[1],
                title=_plain(m[2]),
                source=_plain(m[3]).rstrip(","),
                volume=m[4],
                issue=m[5],
                pages=m[6].replace("–", "-"),
            )
        book = re.fullmatch(
            r".{1,98}?\s+\*([^*]{9,220})\*\.?\s+[A-ZÀ-Ý][\wÀ-ÿ' -]{1,44}:\s+([^:,]{2,64})(?:,\s*\d{4})?\.",
            raw,
        )
        if book and not re.search(r"\b(?:in|dans|ed)\s*:", raw, re.I):
            row.update(title=book[1].rstrip("."), publisher=book[2], source=None)
    for key in ("title", "source"):
        value = row.get(key)
        if value and (
            re.search(r"(?i)(?:^| )https?://|\bdoi\s*:", value)
            or re.match(r"(?i)^(?:in\s*:|[.,;)]|\d{1,4}$)", value)
        ):
            row[key] = None
        elif value:
            row[key] = _plain(value)
    if row.get("title") and _key(row["title"]) == _key(row.get("source")):
        row["source"] = None


def _entry(a, raw, rows, num, style, language):
    if language == "ru":
        from layoutx.ru.bibliography import _entry as parse

        row = parse(a, num, rows, raw)
    else:
        from layoutx.latin.bibliography import _entry as parse
        from layoutx.latin.library import Block

        blocks = [Block(l, "Text", None, l.text, l.text, a.pages[l.page - 1]["w"]) for l in rows]
        row = parse(a, raw, blocks)
    if not row.get("uid"):
        target = _key(_ITALIC.sub("", raw))
        ids = [
            b["uid"]
            for b in a.ocr(rows[0].page).get("unified", [])
            if b.get("uid")
            and target in _key(_ITALIC.sub("", re.sub(r"</?sup>", "", b.get("main_text") or "")))
        ]
        if len(ids) == 1:
            row["uid"] = ids[0]
    row.update(raw=raw, style=style, num=num)
    row["confidence"] = {"level": "mid", "source": language + "_separate_printed_work"}
    return row


def _routes(pieces, numbered, backlinks):
    """A bare index is not enough to choose a child. Require a unique
    printed number or both a first author and a publication year.
    """
    output = {}
    if not backlinks:
        return output
    names = []
    years = []
    for raw, _ in pieces:
        head = _head(raw, numbered)
        kind = _style(raw, numbered)
        front = head.split(",", 1)[0].split()
        authors = {_key(" ".join(front[:n])) for n in range(1, min(len(front) + 1, 5))}
        names.append((names[-1] if names else set()) if kind == "ditto" else authors)
        years.append(_date(head, kind))
    for pos, link, span in backlinks:
        cited = _plain(span.get("citation_text") or "")
        if numbered and span.get("kind") == "numeric":
            n = str(link.get("num"))
            if not n.isdigit() or not re.search(rf"(?<!\d){n}(?!\d)", cited):
                return
            matching = [
                i
                for i, (raw, _) in enumerate(pieces)
                if int(next(t for t in _NUM.match(_plain(raw)).groups() if t)) == int(n)
            ]
        else:
            people = span.get("authors") or []
            year = str(span.get("year") or "")
            if not people or not year or year[:4] not in cited or not isinstance(people[0], str):
                return
            who = re.split(r"(?i)\bet al\.?|\b(?:and|et|и|e)\s+|[,;&]", people[0])[0]
            name = _key(who)
            if len(name) < 3 or name not in _key(cited):
                return
            matching = [
                i
                for i, (author, date) in enumerate(zip(names, years))
                if date and name in author and (date == year or date[:4] == year)
            ]
        if len(matching) != 1:
            return
        output[pos] = matching[0]
    return output


def _propose(a, refs, index, cache, backlinks, language, originals, numbers):
    item = refs[index]
    if not isinstance(item, dict) or not (result := _segments(a, item, cache, index)):
        return
    parts, extra = result
    numbered = bool(item.get("num"))
    if numbered and any(str(int(item["num"]) + j) in numbers for j in range(1, len(parts))):
        return
    normalized = [_key(_ITALIC.sub("", raw)) for raw, _ in parts]
    if len(set(normalized)) != len(parts):
        return
    # A joined OCR block can cover a work that was also recovered as an
    # independent row elsewhere in the list. Reuse it only when the two
    # readings point to the same unique native run on that very leaf.
    reuse = {}
    for j, (raw, lines) in enumerate(parts):
        other = originals.get(normalized[j])
        if not other:
            continue
        if (
            len(other) != 1
            or abs(other[0] - index) <= 1
            or numbered
            or lines[0].block < 0
            or refs[other[0]].get("page") != lines[0].page
            or refs[other[0]].get("style") != item.get("style")
            or not refs[other[0]].get("uid")
            or refs[other[0]].get("num") is not None
        ):
            return
        if _search(cache[lines[0].page], raw) != lines:
            return
        reuse[j] = other[0]
    mapping = _routes(parts, numbered, backlinks)
    if mapping is None:
        return
    rows, locations = [], []
    for j, (raw, lines) in enumerate(parts):
        no = int(item["num"]) + j if numbered else None
        entry = _entry(a, raw, lines, no, item["style"] if numbered else "authoryear", language)
        if not entry.get("uid"):
            return
        head = _head(raw, numbered)
        kind = _style(raw, numbered)
        _refresh(entry, head, kind, _date(head, kind))
        _special_fields(entry, head, kind)
        entry["joined_piece"] = {"source_index": index, "part": j, "count": len(parts)}
        rows.append(entry)
        locations.append(
            {
                "page": entry["page"],
                "box": entry["box"],
                "uid": entry["uid"],
                "reading": "ocr_consensus" if lines[0].block < 0 else "pdf",
                "first_line": lines[0].text[:145],
                "last_line": lines[-1].text[-105:],
            }
        )
    return rows, mapping, reuse, {"before": deepcopy(item), "pieces": locations, "restored_line": extra}


def apply(a, meta, language):
    """Split verified joins and remap all affected citation targets atomically."""
    refs = meta.get("references") or []
    if (
        not refs
        or language not in ("ru", "fr", "pt")
        or "joined_works" in a.evidence
        or "references" in a.flags
        or "references" in a.absences
        or getattr(a, "incomplete_source", None)
        or {"references", "citation_spans", "citations_or_footnotes"}.intersection(
            getattr(a, "protected", ()) or ()
        )
        or a.evidence.get("collection_entries")
        or meta.get("protected")
        or meta.get("manual")
        or meta.get("manual_note")
    ):
        return
    spans = meta.get("citation_spans") or []
    if any(not isinstance(x, dict) or x.get("manual") or x.get("protected") for x in (*refs, *spans)):
        return
    links = defaultdict(list)
    for i, span in enumerate(spans):
        for j, target in enumerate(span.get("linked_refs") or []):
            if not isinstance(target, dict):
                return
            k = target.get("index")
            if type(k) is not int or not 0 <= k < len(refs):
                return
            if any(target.get(field) != refs[k].get(field) for field in ("uid", "num")):
                return
            links[k].append(((i, j), target, span))
    originals = defaultdict(list)
    for i, row in enumerate(refs):
        originals[_key(_ITALIC.sub("", row.get("raw") or ""))].append(i)
    numbers = {str(row.get("num")) for row in refs if row.get("num") is not None}
    cache, planned, reused, created = {}, {}, set(), set()
    for i in range(len(refs)):
        if i in reused:
            continue
        item = _propose(a, refs, i, cache, links[i], language, originals, numbers)
        if not item:
            continue
        parts, _, reuse, _ = item
        keys = {_key(_ITALIC.sub("", row["raw"])) for row in parts}
        if keys & created or any(k in planned for k in reuse.values()):
            continue
        planned[i] = item
        reused.update(reuse.values())
        created.update(keys)
        numbers.update(str(part["num"]) for part in parts if part["num"] is not None)
    if not planned:
        return

    # Construct the full graph before committing any edit. A reused work
    # can occur before or after the OCR block that originally swallowed it.
    current, history, position = [], [], {}
    for i, row in enumerate(refs):
        if i not in planned:
            position[i, 0] = len(current)
            current.append(row)
            continue
        parts, _, reuse, proof = planned[i]
        start = len(current)
        for j, part in enumerate(parts):
            if j not in reuse:
                position[i, j] = len(current)
                current.append(part)
        history.append(dict(index=i, first_new_index=start, inserted=len(current) - start, **proof))
    for change in history:
        i = change["index"]
        for j, original in planned[i][2].items():
            position[i, j] = position[original, 0]
            change["pieces"][j]["reused_index"] = original
        for n, part in enumerate(change["pieces"]):
            part["final_index"] = position[i, n]

    revisions, targets = {}, set()
    for i, items in links.items():
        mapping = planned[i][1] if i in planned else {}
        for pos, link, _ in items:
            idx = position[i, mapping.get(pos, 0)]
            if (pos[0], idx) in targets:
                return
            targets.add((pos[0], idx))
            new = dict(index=idx, uid=current[idx].get("uid"), num=current[idx].get("num"))
            if any(link.get(k) != v for k, v in new.items()):
                revisions[pos] = (dict(link), new)
    rule = language + "_separate_printed_works"
    before_links = []
    if revisions:
        updated = deepcopy(spans)
        for (i, j), (before, new) in revisions.items():
            updated[i]["linked_refs"][j].update(new)
            before_links.append(dict(span=i, link=j, before=before, after=new))
        meta["citation_spans"] = updated
        a.changes["citation_spans"] = rule
    meta["references"] = current
    a.changes["references"] = rule
    a.evidence["joined_works"] = {"rule": rule, "changes": history, "links": before_links}
