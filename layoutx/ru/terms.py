"""Russian keywords and English keywords have independent evidence."""

from __future__ import annotations

import re
from .source import clean, cyr, join, key

KW = re.compile(
    r"^\s*[*•#\[\]·]*\s*(ключев[ыь]е\s*[сc]лова|[kк][eе]y\s*[- ]?\s*words?)\s*[:：.\-—]*\s*", re.I
)
END = re.compile(
    r"^(?:[0-9]{0,2}\.?\s*(?:введение|заключение|литература|методология|основная часть|introduction)\s*$|"
    r"(?:для )?цитировани[яе]|citatio[n]|for citation|please cite|JEL\b|JEL[ -]?классификац|"
    r"references|DOI\b|ORCID|УДК|ББК|Аннотация|Резюме|Abstract|Keywords|Ключевые слова|"
    r"Благодарности|Статья (?:подготовлена|поступила|принята|выполнена)|"
    r"Исследование выполнено|©|Acknowledg|Funding[:.]|Received\b|Сведения об автор|Научный руководитель|_{3,}|Автор благодарит|"
    r"Адрес\b|(?:E[-–]?mail|Рецензия на)\b|(?:www\.|https?://)|Финансирование\s*[:.]|"
    r"(?:[1-9]\d*)?\s+[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+(?:вич|вна)\s*[–—-])",
    re.I,
)


def _clean_terms(raw):
    s = re.split(
        r"(?i)\s+(?:цитирование\s*:|для цитирования|for citation|citation\s*:|JEL\b|JEL[- ]?classification|"
        r"DOI\s*[:.]|УДК\b|Abstract[:.]|аннотация[:.]|Введение\b|©|E-mail\s*:|"
        r"благодарности[:.]|статья поступила|[1-9]\d*\s*https?:)",
        raw,
    )[0]
    values = []
    delimiter = ";" if ";" in s and max(map(len, s.split(";"))) <= 125 and s.count(",") <= 2 else ";,"
    depth = begin = 0
    parts = []
    for pos, ch in enumerate(s):
        if ch in "([«":
            depth += 1
        elif ch in ")]»":
            depth = max(0, depth - 1)
        elif ch in delimiter and not depth:
            # «Иное, чем …» is a comparative construction within a term.
            # Retain the printed comma, including inflected forms of иной.
            if (
                ch == ","
                and re.match(r"\s+чем\s+\w", s[pos + 1:], re.I)
                and re.search(r"\bин(?:ой|ая|ое|ые|ого|ому|ым|ом|ую|ых|ыми)\s*$", s[begin:pos], re.I)
            ):
                continue
            parts.append(s[begin:pos])
            begin = pos + 1
    parts.append(s[begin:])
    for part in parts:
        part = clean(part).strip(":.•*;, ")
        if not part or part.isnumeric() or key(part) in ("ключевыеслова", "keywords"):
            continue
        if len(part) > 180 or "@" in part or "http" in part.lower():
            break
        values.append(part)
    return values


def _parallel_terms(values):
    """Verify mixed delimiters against the other printed list on this article."""
    if not {"keywords", "keywords_en"} <= values.keys():
        return
    left, right = sorted(("keywords", "keywords_en"), key=lambda k: len(values[k][0]))
    terms, rows = values[left]
    parallel, other = values[right]
    if len(terms) >= len(parallel) or any(l.block < 0 for l in rows + other):
        return
    # Require two independently labelled lists and an unambiguous parallel
    # list. A bilingual parenthesis or a list with only commas is insufficient.
    if rows == other or not all(KW.match(group[0].text) for group in (rows, other)):
        return
    if not all(";" in " ".join(l.text for l in group) for group in (rows, other)):
        return
    if any("," in t for t in parallel):
        return
    result = []
    for term in terms:
        if "," not in term:
            result.append(term)
            continue
        # Keep titles, parentheticals, decimal numbers, suspended prefixes
        # and modifiers intact. Split only whole phrases already in print.
        if re.search(r"""[()\[\]«»“”"]|-,|,(?!\s)|,\s+(?:and|or|и|или|чем|котор\w*|which|who)\b""", term, re.I):
            return
        parts = re.split(r",\s+", term)
        if any(len(key(t)) < 2 or t.isnumeric() for t in parts):
            return
        for j, part in enumerate(parts, len(result)):
            if j >= len(parallel):
                return
            if re.search(r"\b(?:и|или|and|or)\b", part, re.I) and not re.search(
                r"\b(?:и|или|and|or)\b", parallel[j], re.I
            ):
                return
        result.extend(parts)
    if len(result) == len(parallel):
        values[left] = result, rows


def _candidate(rows, start, article=None):
    line = rows[start]
    text = line.text
    index = start + 1
    if text.lower() in ("ключевые", "key") and index < len(rows):
        text += " " + rows[index].text
        index += 1
    label = KW.match(text)
    if not label:
        return
    parts = [text[label.end() :]]
    proof = rows[start:index]
    for nxt in rows[index : index + 55]:
        prev = proof[-1]
        # In OCR the entire bibliography may overlap the keywords box. Do not
        # let an oversized following block swallow the last legitimate term.
        if line.block < 0 and any(parts) and len(nxt.text) > 640:
            break
        if END.search(nxt.text) or re.fullmatch(r"\d{1,4}", nxt.text) and len("".join(parts)) > 5:
            break
        if nxt.y < prev.y - 5 or nxt.y > prev.bottom + 23 or nxt.page != prev.page:
            break
        if (abs(nxt.size - prev.size) > 2.3 and any(parts)) or (parts[0] and nxt.size > line.size + 1):
            break
        if nxt.x > prev.end + 45 and nxt.y < prev.bottom - 3 and nxt.block != prev.block:
            break
        if (
            len("".join(parts)) > 8
            and (prev.text.endswith(".") and not re.search(r"[А-ЯЁA-Z]\.$", prev.text))
            and nxt.text[:1].isupper()
        ):
            break
        continued = bool(
            prev.text.endswith((",", ";", "-"))
            or (prev.italic and nxt.italic and nxt.text[:1].islower() and abs(prev.size - nxt.size) < 0.3)
            or re.search(r"(?:^|\s)(?:о|в|по|на|для|of|in|and)$", prev.text, re.I)
        )
        if (
            parts[0]
            and nxt.size < prev.size - 0.8
            and prev.size >= 9.8
            and not (continued and nxt.size >= prev.size - 1.5)
        ):
            break
        if len("".join(parts)) > 8 and nxt.block != prev.block:
            if (
                abs(prev.size - nxt.size) > 1.5
                or nxt.y - prev.bottom > (10 if continued else 5)
                or nxt.bold
                and not prev.bold
                or prev.italic
                and not nxt.italic
                or prev.text.endswith(("!", "?"))
                or (prev.text.endswith(".") and not re.search(r"[А-ЯЁA-Z]\.$", prev.text))
            ):
                break
        if sum(len(x) for x in parts) > 640:
            break
        if "@" in nxt.text:
            break
        parts.append(nxt.text)
        proof.append(nxt)
    raw = join(parts, article=article)
    if line.block < 0:
        raw = re.split(
            r"(?<=[а-яё])\s+(?=[А-ЯЁ][а-яё]{2,}\s|По данным\b|В \d{4}\b)|"
            r"(?<=[a-z])\s+(?=[A-Z][a-z]+,\s+[A-Z]\.)",
            raw,
        )[0]
    values = _clean_terms(raw)
    if not values:
        return
    target = "keywords" if re.search(r"[А-ЯЁа-яё]{2,}", " ".join(values)) else "keywords_en"
    if target == "keywords_en" and label[1].lower().startswith("ключ") and all(v.isupper() for v in values):
        # A labelled Russian list can contain exclusively international abbreviations.
        target = "keywords"
    return target, values, proof


def find(a):
    results = {}
    head = range(a.start, min(a.count, a.start + (4 if a.profile == "media" else 2)) + 1)
    tail = range(max(a.start, a.count - 4), a.count + 1)
    pages = dict.fromkeys([*head, *tail])
    for p in range(a.start, a.count + 1):
        if p not in pages and (
            len(a.pages[p - 1]["lines"]) < 8
            or any(
                re.match(r"^[\s*•#]*(?:ключев|[kк][eе]y\s*[- ]?\s*words?)", l[-1], re.I)
                for l in a.pages[p - 1]["lines"]
            )
        ):
            pages[p] = None
    for p in pages:
        rows = a.rows(p)
        if len(rows) < 8 or max((len(l.text) for l in rows), default=0) > 1100:
            rows = a.ocr_lines(p)
        for index, l in enumerate(rows):
            if not re.match(r"^[\s*•#]*(?:ключев|[kк][eе]y)", l.text, re.I):
                continue
            candidate = _candidate(rows, index, a)
            if candidate:
                field, values, proof = candidate
                if field not in results or len(results[field][0]) < 2 and len(values) > 2:
                    results[field] = values, proof
    if "keywords" not in results:
        for p in head:
            for line in a.ocr_lines(p):
                label = re.search(r"(?i)(?:\bключевые\s+[cс]лова\s*[:：.\-–—*]*\s*)", line.text)
                if label:
                    raw = re.split(
                        r"(?<=[а-яё])\s+(?=[А-ЯЁ][а-яё]{2,}\s|В \d{4}\b)", line.text[label.end() :]
                    )[0]
                    items = _clean_terms(raw)
                    if len(items) > 1 and any(map(cyr, items)) and len(raw) < 650:
                        results["keywords"] = items, [line]
                        return results
    return results


def _ocr_word_list(a, items, rows):
    """Correct one extra OCR letter only against a fully delimited native list."""
    if len(rows) != 1 or rows[0].block >= 0 or len(items) < 3:
        return items
    matches = [
        m[1]
        for line in a.rows(rows[0].page)
        if (m := re.search(r"Ключевые\s*слова\s*:\s*(.+?)\s*Введение", line.text, re.I))
    ]
    if len(matches) != 1:
        return items
    native = _clean_terms(matches[0])
    if len(native) != len(items):
        return items
    def compact(v):
        return "".join(v.split())

    diff = [i for i, s in enumerate(items) if compact(s) != compact(native[i])]
    if len(diff) != 1:
        return items
    i = diff[0]
    term = items[i]
    target = compact(native[i])
    if len(target) + 1 != len(compact(term)):
        return items
    variants = {
        term[:n] + term[n + 1:]
        for n, ch in enumerate(term) if ch.isalpha() and compact(term[:n] + term[n + 1:]) == target
    }
    if len(variants) == 1:
        return [*items[:i], variants.pop(), *items[i + 1:]]
    return items


def apply(a, meta):
    values = find(a)
    _parallel_terms(values)
    if "keywords" in values:
        items, proof = values["keywords"]
        items = _ocr_word_list(a, items, proof)
        values["keywords"] = items, proof
        pair = re.search(r"\s*\(([a-zA-Z][a-zA-Z ,\-']{25,})\)$", items[-1])
        if pair and pair[1].count(",") >= 2:
            items[-1] = items[-1][: pair.start()]
            values.setdefault("keywords_en", (_clean_terms(pair[1]), proof))
    instructions = re.match("ПАМЯТКА ДЛЯ АВТОРОВ", (meta.get("title") or {}).get("value") or "", re.I)
    if instructions:
        values = {}
        a.clear(meta, "keywords", "ru_guidelines_example")
        a.clear(meta, "keywords_en", "ru_guidelines_example")
    a.terms = values
    for field in ("keywords", "keywords_en"):
        if field in values:
            items, rows = values[field]
            if field == "keywords_en":
                # A Cyrillic 'с' in an otherwise Latin word breaks exact search.
                # The original spelling remains in keywords_lines and the audit quote.
                items = [
                    re.sub(r"\b[Сс](?=[a-z]{2,}\b)", lambda m: "C" if m[0] == "С" else "c", item)
                    for item in items
                ]
            a.set(meta, field, items, rows, "ru_labeled_terms")
        elif field == "keywords" and instructions:
            a.absent(
                meta,
                field,
                "投稿须知中的关键词字样是格式要求，原文未为本稿列出关键词。",
                "ru_guidelines_example",
            )
        elif field == "keywords" and a.readable_front and not a.has_text(r"ключев[ыь]е\s*[сc]лова"):
            reason = "核对全文及识别文本，未见俄文关键词表。"
            if "keywords_en" in values:
                reason += "单列的英文关键词已另存。"
            a.absent(meta, field, reason, "ru_no_keyword_list")
        elif field == "keywords":
            a.clear(meta, field, "ru_unresolved_keywords")
            a.flags[field] = "检测到关键词线索，尚未确认本篇俄文词表。"
        elif cyr(str(meta.get(field))):
            a.clear(meta, field, "ru_reject_wrong_language")
    meta["keywords_lines"] = [
        join((l.text for l in rows), article=a)
        if all(l.block >= 0 for l in rows)
        else ("Ключевые слова: " if field == "keywords" else "Keywords: ") + "; ".join(items)
        for field, (items, rows) in values.items()
    ]
