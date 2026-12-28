"""Body citations with source offsets and conservative links to the current reference list."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace

from .affiliations import fold
from .library import NAMED, YEAR, plain
from .scope import includes

SERIES = r"[1-9]\d{0,2}(?:\s*(?:[,;–—-]|à|a)\s*[1-9]\d{0,2}){0,20}"
NUMBER = re.compile(r"\[\s*(" + SERIES + r")\s*\]|\(\s*(" + SERIES + r")\s*\)")
SUP = re.compile(
    r"(?i)<sup>\s*(\(?\s*" + SERIES + r"\s*\)?)\s*</sup>"
    r"|\$?\s*(?:\{\})?\^\s*\{\s*(\(?\s*" + SERIES + r"\s*\)?)\s*\}\s*\$?"
)
NAME = r"[A-ZÀ-ÖØ-Þ][\w'’\-]{2,30}"
DATE = r"(?:1[5-9]\d{2}|20[0-3]\d)[a-d]?"
CITE = re.compile(
    r"\((?:(?:cf|voir|ver|apud|selon)\.?\s+)?(?P<name>" + NAME + r")"
    r"[^()\n]{0,70}?(?:,\s*|\s+)(?P<year>" + DATE + r")(?:[,:;.\s][^()\n]{0,165})?\)"
)
NARRATIVE = re.compile(
    r"(?P<name>" + NAME + r")(?:\s+(?:et al\.?|(?:&|e|et|y|and)\s+" + NAME + r"))?\s*"
    r"\(\s*(?P<year>" + DATE + r")\s*(?:[,;:]\s*[^()]{1,44})?\)"
)
BOOK = re.compile(
    r"\blivros?\s+(?:(?:de sua autoria|publicados)\s*,\s*)?"
    r"(?P<works>[A-ZÀ-Ý][^.!?()\n]{8,141}\s+\(\d{4}\)"
    r"(?:\s*[;,]\s+e\s+[A-ZÀ-Ý][^.!?()\n]{8,125}\s+\(\d{4}\))?)"
)
SKIP = re.compile(
    r"(?i)^(?:r[ée]f[ée]rence [ée]lectronique|pour citer|to cite|how to cite|"
    r"como citar|copyright|©|ISSN|DOI\s*:|(?:re[çc]u le|recebido|accepted)\b|"
    r"tableau\b|fig(?:ure|ura)?\.?\s*\d|source\s*:|https?://)"
)
_REPOSITORY_NOTICE = re.compile(
    r"(?i)^(?:(?:Ie\s+)?Autorisatio[no]\s*HAL\s*HAL\s+Authorization|"
    r"(?:CC\s+BY\s+)?Distributed under a Creative Commons CC BY(?:-[A-Z]{2}){0,2} "
    r"\d\.\d - Attribution(?: - (?:Non-commercial use|ShareAlike|NoDerivatives))*"
    r" - International License)\s+"
)
NO_NAME = {
    "janvier",
    "mars",
    "abril",
    "mai",
    "janeiro",
    "brasil",
    "paris",
    "ano",
    "de",
    "vol",
    "decembre",
    "fig",
    "tabela",
    "adapte",
    "source",
    "france",
    "tableau",
    "voir",
    "portugal",
    "marco",
    "aout",
    "juillet",
    "julho",
    "june",
    "fevrier",
    "novembre",
    "octobre",
    "septembre",
}


def _numbers(part):
    part = part.strip("()[] \t")
    if not re.fullmatch(SERIES, part):
        return []
    numbers = []
    for section in re.split(r"[,;]", part):
        bounds = [int(n) for n in re.findall(r"\d+", section)]
        if len(bounds) == 1:
            numbers.append(bounds[0])
        elif len(bounds) == 2 and bounds[0] < bounds[1] <= bounds[0] + 100:
            numbers += list(range(bounds[0], bounds[1] + 1))
        else:
            return []
    return list(dict.fromkeys(numbers))


def _citation_key(text):
    numbers = _numbers(text)
    return tuple(numbers) if numbers else fold(text)


def _words(text):
    return [fold(t) for t in re.findall(r"[^\W\d_]{3,}", text)]


class Links:
    def __init__(self, references):
        self.refs = references
        self.numbers = defaultdict(list)
        self.codes = defaultdict(list)
        self.dated = defaultdict(list)
        for i, ref in enumerate(references):
            n = str(ref.get("num") or "")
            if n.isdigit() and ref.get("style") != "footnote":
                self.numbers[int(n)].append(i)
            raw = ref.get("raw") or ""
            code = NAMED.match(raw)
            if code and ref.get("style") != "footnote":
                self.codes[fold(code[1])].append(i)
            year = ref.get("year")
            if not year:
                match = YEAR.search(raw)
                year = match[0] if match else ""
            if year:
                authors = ref.get("authors_raw") or raw[:78]
                for t in set(_words(authors)[:6] + _words(raw)[:2]):
                    self.dated[t, str(year)[:4]].append(i)

    def relink(self, span):
        label = span.get("citation_text") or ""
        nums = _numbers(label)
        code = NAMED.fullmatch(label.strip())
        if code:
            groups = [self.codes.get(fold(code[1]), [])]
        elif nums:
            groups = [self.numbers.get(n, []) for n in nums]
        else:
            groups = []
            for segment in label.split(";"):
                y = YEAR.search(segment)
                if not y:
                    continue
                candidates = []
                for name in _words(segment[: y.start()]):
                    if name in {"voir", "apud", "selon", "ver", "citado", "citada"}:
                        continue
                    match = self.dated.get((name, y[0][:4]), [])
                    if match:
                        candidates = match
                        break
                groups.append(candidates)
        linked = list(dict.fromkeys(g[0] for g in groups if len(g) == 1))
        span["linked_refs"] = [
            {"index": i, "num": self.refs[i].get("num"), "uid": self.refs[i].get("uid")} for i in linked
        ]
        span["n_candidates"] = sum(len(g) for g in groups)
        span["confidence"] = (
            "exact" if linked and all(len(g) == 1 for g in groups) else "partial" if linked else "unlinked"
        )
        span.pop("candidate_refs", None)
        if span.get("link_basis"):
            span["link_basis"] = "printed_source"


def _matches(b, links):
    text = b.text
    if SKIP.match(text):
        return
    if links.codes:
        for m in NAMED.finditer(text):
            key = fold(m[1])
            if key in links.codes:
                yield m.start(), m.end(), "bracketed", None, None
    if len(text) < 25:
        return
    covered = []
    if links.numbers:
        # Superscripts are also used for exponents and units. Require a printed marker
        # immediately following prose and a matching printed bibliography number.
        for m in SUP.finditer(b.original):
            if b.original[: m.start()].count("$$") % 2:
                continue
            content = next(x for x in m.groups() if x is not None).strip()
            nums = _numbers(content)
            if not nums or not all(n in links.numbers for n in nums):
                continue
            left = plain(b.original[: m.start()])
            if not left or not (
                re.search(r"[^\W\d_][^\W\d_][.,:;!?)”’»]*$", left)
                or content.startswith("(")
                and left[-1:].isdigit()
            ):
                continue
            start = text.find(content, max(0, len(left) - 1))
            if not len(left) - 1 <= start <= len(left) + 2:
                continue
            end = start + len(content)
            covered.append((start, end))
            yield start, end, "numeric", None, None
        for m in NUMBER.finditer(text):
            if text[: m.start()].count("$$") % 2:
                continue
            if any(x <= m.start() < y for x, y in covered):
                continue
            nums = _numbers(m[0])
            if not nums or not all(n in links.numbers for n in nums):
                continue
            left = text[: m.start()].rstrip()
            if not left or re.search(
                r"(?i)(?:\d|%|eq|tab|fig|tableau|quadro|annexe|formule|"
                r"équation|figura|tabela|item|loi|art|modèle|modelo|anexo)\.?$",
                left,
            ):
                continue
            if m[2] and len(nums) == 1 and not re.search(r"[a-zà-ÿ][.,:;»”']?$", left):
                continue
            yield m.start(), m.end(), "numeric", None, None
    if "(" not in text:
        return
    for m in BOOK.finditer(text):
        for part in re.finditer(r"(?:^|[;,]\s+e\s+)([^;()]+\((\d{4})\))", m["works"]):
            i = m.start("works") + part.start(1)
            j = m.start("works") + part.end(1)
            covered.append((i, j))
            yield i, j, "work_title", None, part[2]
    for rx, kind in ((CITE, "parenthetical"), (NARRATIVE, "narrative")):
        for m in rx.finditer(text):
            if any(x <= m.start() < y for x, y in covered):
                continue
            name, year = m["name"], m["year"]
            key = fold(name)
            if key in NO_NAME and not links.dated.get((key, year[:4])):
                continue
            if kind == "parenthetical" and not (
                "," in m[0] or links.dated.get((key, year[:4])) or re.search(r"et al|\bp\.|;", m[0])
            ):
                continue
            if (
                kind == "narrative"
                and not links.dated.get((key, year[:4]))
                and not (
                    "et al" in m[0]
                    or re.search(
                        r"(?i)(?:selon|segundo|apud|de acordo com|[dD]’après|"
                        r"por|pour|como|par|(?:estudos|trabalhos)(?: teóricos)? de)\s+$",
                        text[: m.start()],
                    )
                    or len(list(NARRATIVE.finditer(text[max(0, m.start() - 76) : m.end() + 76]))) >= 2
                    and re.search(
                        r"(?i)(?:estudos|trabalhos|pesquisas|travaux|études)\b",
                        text[max(0, m.start() - 114) : m.start()],
                    )
                )
            ):
                continue
            yield m.start(), m.end(), kind, name, year


def _sentence(text, i, j):
    left = max(0, i - 360)
    for m in re.finditer(r"[.!?]\s+(?=[A-ZÀ-Ý])", text[left:i]):
        start = max(0, i - 360) + m.end()
        if start + 8 < i:
            left = start
    stop = re.search(r"[.!?](?=\s+[A-ZÀ-Ý]|$)", text[j : j + 340])
    right = j + stop.end() if stop else min(j + 340, len(text))
    if left == i and text[i : i + 1] == "(" and re.search(r"[”»]\.\s+$", text[:i]):
        # A parenthesized reference after the final quote belongs to that quotation.
        quotes = list(re.finditer(r"[“«]", text[max(0, i - 330) : i]))
        if quotes and not text[j:right].strip(" ."):
            left = max(0, i - 330) + quotes[-1].start()
    part = text[left:right]
    return part, [i - left, j - left]


def _attribution_uids(a, meta, split=()):
    result = {x.get("uid") for x in (meta.get("authors") or []) if x.get("uid")}
    for k in ("title", "title_en", "authors", "affiliations", "keywords", "keywords_en"):
        proof = a.evidence.get(k) or {}
        if k.startswith("keywords") and proof.get("uid") in split:
            continue
        if proof.get("uid"):
            result.add(proof["uid"])
        for sub in proof.get("notes", []):
            if sub.get("uid"):
                result.add(sub["uid"])
    return result


def _after_keywords(a, meta, body):
    """Some OCR blocks cover both the keyword line and the start of the article."""
    terms = defaultdict(set)
    for key in ("keywords", "keywords_en"):
        ev = a.evidence.get(key) or {}
        if ev.get("uid") and meta.get(key):
            terms[ev["uid"]].add(fold(" ".join(meta[key])))
    result = {}
    for b in body:
        if b.uid not in terms or b.kind != "Text" or "\n" not in b.original:
            continue
        rows = b.original.splitlines()
        for i, row in enumerate(rows[:-1]):
            match = re.match(
                r"(?i)^\s*(?:key[\s-]*words?|mots[\s-]*cl[ée]s|palavras[\s-]*chaves?|descritores)\s*[:.–-]?\s*(.+)$",
                plain(row),
            )
            if not match or fold(match[1]) not in terms[b.uid]:
                continue
            rest = "\n".join(rows[i + 1 :]).strip()
            # A second-language abstract and its keyword line can precede
            # the body in the same block, with a detached column heading.
            if re.search(r"(?i)\bkey[- ]?words\s*:[^\n]{8,245}\nAbstract\s+[A-ZÀ-Ý]", rest):
                rest = re.split(r"\nAbstract\s+(?=[A-ZÀ-Ý])", rest, 1)[-1]
            if len(rest) > 80 and not re.match(r"(?i)^(?:abstract|resumo|résumé|keywords|key words)\b", rest):
                result[b.uid] = replace(b, original=rest, text=plain(rest))
    return result


def _correspondence(b, authors):
    """A correspondence box may repeat the translated title and numbered byline."""
    if not re.match(r"(?i)^correspond[êe]ncia\s*[:.]", b.text) or "@" not in b.text:
        return False
    tail = fold(b.text[-270:])
    return (
        len(authors) >= 2
        and sum(bool(name := fold(person.get("name") or "")) and name in tail for person in authors) >= 2
    )


def _after_heading(span, article):
    """Preserve the exact existing citation label when a keyword prefix is removed."""
    sentence = span.get("sentence") or ""
    label = span.get("citation_text")
    if sentence == label and label and article.text.count(label) == 1:
        index = article.text.index(label)
        if index > 0 and re.search(r"[”»]\.\s+$", article.text[:index]):
            text, pos = _sentence(article.text, index, index + len(label))
            return {**span, "sentence": text, "raw": text, "offset": pos}
    if not sentence or sentence in article.text or sentence in article.original:
        return span
    if not re.match(
        r"(?i)^(?:key[\s-]*words?|mots[\s-]*cl[ée]s|palavras[\s-]*chaves?|descritores)\b", sentence
    ):
        return span if fold(sentence) in fold(article.text) else None
    offset = span.get("offset") or ()
    if len(offset) != 2 or not label or sentence[slice(*offset)] != label:
        return None
    start, end = offset
    anchor = article.text[:32]
    cut = sentence.find(anchor)
    if cut < 0 or cut > start or sentence.count(anchor) != 1:
        return None
    text = sentence[cut:]
    if fold(text) not in fold(article.text):
        return None
    return {**span, "sentence": text, "raw": text, "offset": [start - cut, end - cut]}


def _without_notice(span, block, authors):
    """Trim a HAL stamp prefixed to a sentence, preserving the exact cited occurrence."""
    sentence = span["sentence"]
    match = _REPOSITORY_NOTICE.match(sentence)
    if not match or not block or span.get("raw", sentence) != sentence:
        return span
    offset = span.get("offset") or ()
    label = span.get("citation_text")
    if len(offset) != 2 or not label or sentence[slice(*offset)] != label:
        return span
    start, stop = offset
    cut = match.end()
    # The article byline may share the OCR block with the notice. Only
    # remove a separate row that spells the credited authors, in order.
    source = _REPOSITORY_NOTICE.match(block.original)
    if source:
        row, newline, _ = block.original[source.end() :].partition("\n")
        row = plain(row)
        names = " ".join(person.get("name") or "" for person in authors)
        expected = [fold(w) for w in re.findall(r"[^\W\d_]+", names)]
        byline = re.sub(r"(?i)^par\s+|\s+et\s+", " ", row)
        printed = [fold(w) for w in re.findall(r"[^\W\d_]+", byline)]
        if (
            newline
            and expected
            and len(expected) == len(printed)
            and all(a == b or len(a) == 1 and b.startswith(a) for a, b in zip(expected, printed))
            and sentence.startswith(row + " ", cut)
        ):
            cut += len(row) + 1
    if start < cut:
        return span
    text = sentence[cut:]
    return {**span, "sentence": text, "raw": text, "offset": [start - cut, stop - cut]}


def _clean_spans(a, spans, blocks, split=()):
    """Deduplicate an OCR block repeated in adjacent columns or on consecutive pages.

    Use nearby words, not the number alone. A reference can be cited repeatedly.
    Where adjacent pages disagree, prefer the page with matching native text.
    """
    seen, pages, clean = {}, {}, []
    by_uid = {b.uid: b for b in blocks if b.uid}
    for span in spans:
        sentence = span["sentence"]
        label = span.get("citation_text") or ""
        offset = span.get("offset") or ()
        start = offset[0] if len(offset) == 2 and sentence[slice(*offset)] == label else sentence.find(label)
        if not label or start < 0:
            clean.append(span)
            continue
        before = fold(sentence[:start])[-19:]
        after = fold(sentence[start + len(label) :])[:18]
        key = ("L", before) if len(before) == 19 else ("R", after)
        if len(key[1]) < 16:
            clean.append(span)
            continue
        identity = (_citation_key(label), key)
        older = seen.get(identity)
        if older is None or abs(clean[older]["page"] - span["page"]) > 1:
            seen[identity] = len(clean)
            clean.append(span)
            continue

        def score(candidate, context=key[1]):
            p = candidate["page"]
            if p not in pages:
                pages[p] = fold(" ".join(l.text for l in a.rows(p)))
            block = by_uid.get(candidate.get("uid"))
            height = block.line.bottom - block.line.y if block else a.pages[p - 1]["h"]
            return context in pages[p], -height

        other = clean[older]
        # A clipped tail from a merged keyword block can appear independently
        # in a complete body paragraph. Keep the paragraph's original anchor.
        same = span["page"] == other["page"] and other["sentence"] != sentence
        if same and span.get("uid") in split and other["sentence"].endswith(sentence):
            continue
        if (same and other.get("uid") in split and sentence.endswith(other["sentence"])) or score(
            span
        ) > score(other):
            clean[older] = span
    return clean


def citations(a, meta, body, changed, first, ref_uids):
    from . import measurements

    old = meta.get("citation_spans") or []
    refs = meta.get("references") or []
    links = Links(refs)
    spans = []
    proof = []
    seen = set()
    suffix = _after_keywords(a, meta, body)
    excluded = ref_uids | _attribution_uids(a, meta, suffix)
    excluded.update(
        b.uid for b in body if b.uid and b.page == first and _correspondence(b, meta.get("authors") or [])
    )
    for previous in old:
        # Keep a previous sentence only if the entire text is still in the
        # article portion. Otherwise the split block is parsed again below.
        retained = suffix.get(previous.get("uid"))
        span = _after_heading(previous, retained) if retained else previous
        if not span:
            continue
        if (
            not span.get("sentence")
            or not first <= int(span.get("page") or 0) <= a.count
            or not includes(a, span)
            or span.get("uid") in excluded
            or SKIP.match(span["sentence"].strip())
        ):
            continue
        key = (span["page"], span.get("uid"), _citation_key(span.get("citation_text") or ""))
        if key in seen and span in spans:
            continue
        seen.add(key)
        span = dict(span)
        if changed or any(
            not isinstance(t.get("index"), int) or not 0 <= t["index"] < len(refs)
            for t in span.get("linked_refs") or []
        ):
            links.relink(span)
        spans.append(span)
    original = set(seen)
    for source in body:
        b = suffix.get(source.uid, source)
        if b.kind not in ("Text", "List-item", "Paragraph", "Footnote") or b.uid in ref_uids:
            continue
        combined = b.uid in excluded
        if combined and (len(b.text) < 420 or b.kind != "Text" or b.page != first):
            continue
        for i, j, kind, name, year in _matches(b, links):
            # A single block can contain the title, marker-bearing author list,
            # affiliations, and the first paragraph. Never use byline digits.
            if combined and (
                i < 180
                or kind not in ("parenthetical", "narrative")
                or not links.dated.get((fold(name), year[:4]))
            ):
                continue
            if b.kind == "Footnote" and kind not in {"parenthetical", "narrative"}:
                continue
            label = b.text[i:j]
            key = b.page, b.uid, _citation_key(label)
            if key in original or (key, i) in seen:
                continue
            seen.add((key, i))
            sentence, offset = _sentence(b.text, i, j)
            span = {
                "page": b.page,
                "uid": b.uid,
                "kind": kind,
                "sentence": sentence,
                "raw": sentence,
                "citation_text": label,
                "offset": offset,
                "authors": [name] if name else [],
                "year": year,
            }
            links.relink(span)
            spans.append(span)
            if len(proof) < 3:
                proof.append(b.line)
    spans = measurements.correct(a, _clean_spans(a, spans, body, suffix), links)
    if a.language == "fr" and first > 1:
        opening = {b.uid: b for b in body if b.uid and b.page == first}
        spans = [
            _without_notice(s, opening.get(s.get("uid")), meta.get("authors") or [])
            if s["page"] == first
            else s
            for s in spans
        ]
    if spans != old:
        spans.sort(key=lambda s: int(s.get("page", 0)))
        if proof and spans:
            kept = {s.get("uid") for s in spans}
            proof = [b.line for b in body if b.uid in kept][:3] or proof
            a.set(meta, "citation_spans", spans, proof, a.language + "_body_citations")
        else:
            a.changes["citation_spans"] = a.language + "_align_citations"
            meta["citation_spans"] = spans
