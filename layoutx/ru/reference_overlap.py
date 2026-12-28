"""Remove only competing readings of the same printed bibliography location.

The original rows and any changed citation links remain in the audit. Repeated
works at separate printed locations are intentionally distinct.
"""

from __future__ import annotations

import html
import re
import unicodedata
from copy import deepcopy


def _chars(value):
    plain = html.unescape(re.sub(r"(?i)</?(?:strong|sup|sub|em|u|i|b)>", "", value or ""))
    plain = re.sub(r"\\(?:text|underline|mathrm|textit|textbf)\s*\{", "", plain)
    return "".join(c for c in unicodedata.normalize("NFC", plain.casefold()) if c.isalnum())


def _key(value):
    return "".join(c for c in unicodedata.normalize("NFKD", _chars(value)) if c.isalnum())


def _source(a, page, uid):
    if not uid or not isinstance(page, int) or not 1 <= page <= a.count:
        return None
    blocks = [b for b in a.ocr(page).get("unified") or [] if b.get("uid") == uid]
    return blocks[0] if len(blocks) == 1 else None


def _labels(block):
    yield block.get("main_text") or ""
    for batch in (block.get("members") or {}).values():
        yield " ".join(z.get("text") or "" for z in batch)


def _target(row, index):
    return {"index": index, "uid": row.get("uid"), "num": row.get("num")}


def _valid(citations, refs):
    for s in citations:
        for link in s.get("linked_refs") or []:
            if not isinstance(link, dict):
                return False
            ix = link.get("index")
            if type(ix) is not int or not 0 <= ix < len(refs):
                return False
            if any(link.get(k) != refs[ix].get(k) for k in ("num", "uid")):
                return False
    return True


def _snapshot(ref):
    return {k: ref.get(k) for k in ("page", "uid", "box")}


def _row(a, number, rows, raw, uid):
    from layoutx.latin.bibliography import _entry
    from layoutx.latin.library import Block

    blocks = [
        Block(line, "Text", uid if j == 0 else None, line.text, line.text, a.pages[line.page - 1]["w"])
        for j, line in enumerate(rows)
    ]
    rec = _entry(a, raw, blocks)
    rec["page_end"] = rows[-1].page
    if rec.get("num") != number or not rec.get("year") or not rec.get("title") or not rec.get("authors"):
        return None
    return rec


def _appendix(a, refs):
    """A numbered questionnaire following a fully printed reference series is not a bibliography."""
    if len(refs) < 7 or not all(
        r.get("style") == "numbered" and type(r.get("num")) is int and type(r.get("page")) is int
        for r in refs
    ):
        return None
    if len({r["num"] for r in refs}) == len(refs):
        return None
    start = min(r["page"] for r in refs)
    end = max(r["page"] for r in refs)
    if not 1 <= start < end <= a.count:
        return None
    sections = []
    for page in range(start + 1, end + 1):
        rows = a.rows(page)
        title = [
            l
            for l in rows
            if re.fullmatch(r"(?i)anexos?|ap[êe]ndices?", l.text) and l.y < a.pages[page - 1]["h"] * 0.2
        ]
        question = [l for l in rows if re.match(r"(?i)^question[áa]rio\b", l.text)]
        if title and question and 0 < question[0].y - title[0].y < 80:
            sections.append([title[0], question[0]])
    if len(sections) != 1:
        return None
    header = sections[0]
    stop = header[0].page
    options = {i for i, r in enumerate(refs) if r["page"] >= stop}
    kept = {i: r for i, r in enumerate(refs) if i not in options}
    if not options or len(kept) < 5 or max(r["page"] for r in kept.values()) != stop - 1:
        return None
    numbers = [r["num"] for r in kept.values()]
    if numbers != sorted(set(numbers)) or numbers[0] != 1:
        return None
    for ix in options:
        row = refs[ix]
        b = _source(a, row["page"], row.get("uid"))
        if row["num"] not in numbers or not b:
            return None
        text = b.get("main_text") or ""
        if not re.search(r"[□☐]\s*" + str(row["num"]) + r"\s*[.)]\s+", text):
            return None
        if _key(row["raw"])[:12] not in _key(text) or re.search(
            r"\b(?:19|20)\d\d\b|(?i:https?://|doi:)", row["raw"]
        ):
            return None
    marks = []
    for p in range(start, stop):
        native = a.rows(p)
        if p == start and not any(
            re.fullmatch("(?i)referências(?: bibliográficas)?", l.text) for l in native
        ):
            return None
        for l in native:
            if match := re.match(r"^(\d{1,3})\.(?:\s+|$)", l.text):
                marks.append((int(match[1]), l))
    if [n for n, l in marks] != list(range(1, numbers[-1] + 1)):
        return None
    gaps = sorted(set(range(1, numbers[-1] + 1)) - set(numbers))
    if len(gaps) != 1:
        return None
    gap = gaps[0]
    first = marks[gap - 1][1]
    following = marks[gap][1]
    p = first.page
    if (
        p + 1 != following.page
        or first.x < a.pages[p - 1]["w"] * 0.45
        or first.y < a.pages[p - 1]["h"] * 0.78
        or following.x > a.pages[p]["w"] * 0.3
        or following.y > a.pages[p]["h"] * 0.23
    ):
        return None
    # The OCR region may straddle the page break. Rebuild it independently
    # from the last right column and the head of the next left column.
    head = sorted(
        (l for l in a.rows(p) if l.y >= first.y and l.x >= first.x - 2 and abs(l.size - first.size) < 0.8),
        key=lambda l: (l.y, l.x),
    )
    tail = sorted(
        (
            l
            for l in a.rows(p + 1)
            if l.y < following.y and l.x < a.pages[p]["w"] * 0.46 and abs(l.size - following.size) < 0.8
        ),
        key=lambda l: (l.y, l.x),
    )
    if not head or not tail or not tail[0].text[0].islower():
        return None
    raw = " ".join(l.text for l in head + tail)
    blocks = [b for b in a.ocr(p).get("unified", []) if _key(b.get("main_text")) == _key(raw)]
    if len(blocks) != 1 or not blocks[0].get("uid"):
        return None
    inserted = _row(a, gap, head + tail, raw, blocks[0]["uid"])
    if not inserted:
        return None
    detail = {
        "boundary": a.location(header),
        "heading": " ".join(l.text for l in header),
        "start": a.location(head),
        "end": a.location(tail),
        "number": gap,
        "removed": sorted(options),
    }
    return kept, inserted, detail


def _appendix_citation(a, existing, entry, final):
    """Recover a previously ignored callout to the missing item only with an elevated OCR label."""
    from layoutx.latin.quotations import _numbers

    n = entry["num"]
    if any(n in _numbers(c.get("citation_text") or "") for c in existing if c.get("kind") == "numeric"):
        return None
    possible = []
    for p in range(1, entry["page"]):
        for b in a.ocr(p).get("unified", []):
            raw = b.get("main_text") or ""
            for hit in re.finditer(r"\^\s*\{(\d{1,3}(?:,\d{1,3})+)\}", raw):
                nums = _numbers(hit[1])
                if n not in nums or not all(1 <= k <= len(final) for k in nums):
                    continue
                rows = a.rows(p)
                found = [l for l in rows if re.search(r"[a-zà-ÿ]" + re.escape(hit[1]) + r"\.$", l.text)]
                if len(found) != 1 or not b.get("uid"):
                    continue
                group = [l for l in rows if l.block == found[0].block]
                line = " ".join(l.text for l in group)
                if _key(line) not in _key(raw) or not line.endswith(hit[1] + "."):
                    continue
                text = line.rsplit(". ", 1)[-1]
                if len(text) < 36 or not text[0].isupper():
                    continue
                pos = text.rindex(hit[1])
                loc = a.location(group)
                loc["uid"] = b["uid"]
                links = [_target(final[k - 1], k - 1) for k in nums]
                possible.append(
                    dict(
                        loc,
                        kind="numeric",
                        citation_text=hit[1],
                        offset=[pos, pos + len(hit[1])],
                        raw=text,
                        sentence=text,
                        linked_refs=links,
                        n_candidates=len(links),
                        confidence="exact",
                        authors=[],
                        year=None,
                    )
                )
    return possible[0] if len(possible) == 1 else None


def _appendix_links(a, spans, inserted, refs):
    from layoutx.latin.quotations import _numbers

    updated = deepcopy(spans)
    for s in updated:
        if s.get("kind") != "numeric" or s.get("page", 0) >= refs[0]["page"]:
            return None
        ns = _numbers(s.get("citation_text") or "")
        if (
            not ns
            or not all(1 <= v <= len(refs) for v in ns)
            or any(l["num"] not in ns for l in s.get("linked_refs") or [])
        ):
            return None
        targets = [_target(refs[n - 1], n - 1) for n in ns]
        s.update(linked_refs=targets, n_candidates=len(targets), confidence="exact")
    if fresh := _appendix_citation(a, updated, inserted, refs):
        # Keep existing citation order and record the new index separately.
        updated.append(fresh)
    return updated


_YEAR = re.compile(r"\b(?:1[5-9]\d\d|20\d\d)[a-z]?\b")
_MANUAL = re.compile("(?i)manual|human|curated|reviewed")
_FOOT = re.compile(r"(?i)^\s*(?:note\s*\d+|\d+\s+(?:en|le|il|les|voir|c[’']est)\b)")
_MARKER = re.compile(
    r"(?i)(?:^|\s)(?:[a-z][a-z.-]{1,25}\.?[,]?\s+)?(?:t\.?|т\.?|vol\.)\s*\d{1,3}\s*(?:n[°ºo]?|№)\s*\d+"
)
_DOI = re.compile(r"(?i)\b10\.\d{4,9}(?:/|%2f)[^\s<>*]+")
_CITE = "citations_or_footnotes"


def _manual(record):
    source = record.get("confidence")
    return bool(record.get("manual") or record.get("protected") or _MANUAL.search(str(source or "")))


def _eligible(r):
    return bool(
        r.get("style") in ("authoryear", "numbered", "bracketed")
        and r.get("raw")
        and r.get("page")
        and r.get("uid")
        and r.get("box")
        and not _manual(r)
    )


def _candidates(refs, keys):
    seen = {}
    for j, r in enumerate(refs):
        if not _eligible(r) or len(keys[j]) < 29:
            continue
        i = seen.setdefault((r["page"], keys[j]), j)
        if i != j:
            yield i, j
        if (
            j
            and _eligible(refs[j - 1])
            and len(keys[j - 1]) >= 29
            and keys[j - 1] != keys[j]
            and (keys[j - 1] in keys[j] or keys[j] in keys[j - 1])
        ):
            yield j - 1, j


def _native(a, p, memo):
    if p not in memo:
        rows = a.rows(p)
        letters = "".join(_chars(l.text) for l in rows)
        memo[p] = (rows, letters, _key(letters))
    return memo[p]


def _contains(block, value):
    return any(value in _key(t) for t in _labels(block))


def _same(a, b):
    return _snapshot(a) == _snapshot(b)


def _duplicate(a, rows, letters, u, v, first, second):
    # If spellings differ, the typeset accents decide. A displaced reading
    # can be removed only when a single physical line fits its counterpart.
    f0, f1 = _chars(u["raw"]), _chars(v["raw"])
    k0 = _key(f0)
    if not _contains(first, k0) or not _contains(second, k0):
        return None
    if not _same(u, v):
        hits = [l for l in rows if k0[:22] in _key(l.text)]
        if len(hits) != 1:
            return None
        loc = a.location(hits[0])["box"]

        def direct(r, block):
            box = r["box"]
            return (
                abs(box[1] - loc[1]) < 8
                and abs(box[0] - loc[0]) < 35
                and _key(block.get("main_text")).startswith(k0[:24])
            )

        matches = [direct(u, first), direct(v, second)]
        if sum(matches) != 1:
            return None
        pick = matches.index(True)
        if (f0, f1)[pick] not in letters:
            return None
        return pick
    if f0 == f1:
        return 0 if letters.count(f0) == 1 else None
    checks = [letters.count(k) == 1 for k in (f0, f1)]
    return checks.index(True) if sum(checks) == 1 else None


def _glyph(a, page, rows, x, y, short, long, source):
    """Typographic blank in an otherwise identical French quotation, with a literal Unicode reading."""
    marker = re.match(r"^(\d{1,3})\s+", long["raw"])
    if not marker or not re.search("[□�]", long["raw"]) or "«" not in long["raw"] or "»" not in long["raw"]:
        return None
    if not _same(short, long) or not _contains(source, y) or not y.startswith(x):
        return None
    number = int(marker[1])
    starts = [
        i for i, l in enumerate(rows) if re.match(rf"^{number}\s+", l.text) and _key(l.text)[:20] == y[:20]
    ]
    if len(starts) != 1:
        return None
    start = starts[0]
    stop = next(
        (i for i in range(start + 1, len(rows)) if re.match(rf"^{number + 1}\s+", rows[i].text)), None
    )
    if not stop or not 2 <= stop - start <= 7:
        return None
    band = rows[start:stop]
    if any(l.block != band[0].block for l in band):
        return None
    native = " ".join(l.text for l in band)

    def squash(t):
        return "".join(t.replace("’", "'").split())

    text = squash(native)
    placeholder = squash(long["raw"])
    if not re.fullmatch(re.sub(r"[□�]", "[ʿꜥʾ]", re.escape(placeholder)), text):
        return None
    if squash(short["raw"]).replace("□", "").replace("�", "") != squash(band[0].text).replace(
        "ꜥ", ""
    ).replace("ʿ", "").replace("ʾ", ""):
        return None
    corrected = deepcopy(long)
    corrected.update(a.location(band))
    corrected.update(raw=native, uid=long["uid"])
    for k in ("authors_raw", "title", "source"):
        if corrected.get(k) and re.search("[□�]", corrected[k]):
            corrected[k] = None
    if any(re.search("[□�]", v) for v in corrected.get("authors") or []):
        corrected["authors"] = []
    corrected["confidence"] = {"level": "low", "source": "fr_printed_character_review"}
    return (
        corrected,
        f"第 {page} 页第 {number} 条注有缺字方框。已照录原生文字层「{next(c for c in native if c in 'ʿꜥʾ')}」，需核对原刊字形及书目信息。",
    )


def _edition_tail(text, key):
    # Return original characters following a known unaccented prefix.
    if not key:
        return text
    size = 0
    for j, c in enumerate(text):
        size += len(_key(c))
        if size >= len(key):
            return text[j + 1 :].lstrip(" *.,;:<>–—-")
    return ""


def _repeat_tail(text, key):
    dois = [d.casefold().rstrip(".,") for d in _DOI.findall(text)]
    if len(dois) != 2 or dois[0] != dois[1]:
        return False
    return key in (_key(dois[0]), "doi" + _key(dois[0]), "httpsdoiorg" + _key(dois[0]))


def _suffix_part(short, long, x, y, full, source):
    # A surname and its initials often occupy the line before an isolated
    # initial + date. Other accepted tails start inside a proceedings citation.
    if len(x) < 30 or not _YEAR.search(short["raw"]):
        return False
    head = y[: -len(x)]
    if not head or not full or not _contains(source, y):
        return False
    if re.match(r"^[A-ZÀ-Þ]\.\s*(?:1[5-9]|20)\d\d", short["raw"]):
        return len(head) < 67 and not any(c.isdigit() for c in head)
    if re.match(r"(?i)^in\s*:\s*(?:congresso|encontro|national |simpósio|seminário)", short["raw"]):
        return not re.search(r"(?:19|20)\d\d", head)
    if re.match(r"^[A-ZÀ-Þ][\wÀ-ÿ]+(?: [A-ZÀ-Þ][\wÀ-ÿ]+)?: [A-Z]{3,}, \d{4}, p\.", short["raw"]):
        return re.search(r"(?i)\bIn:\s*(?:congresso|encontro)", long["raw"]) is not None and not re.search(
            r"(?:19|20)\d\d", head
        )
    if (
        len(head) <= 32
        and re.match(r"^[A-ZÀ-Þ][\wÀ-ÿ'’-]+,\s*(?:[A-Z]\.\s*){1,4}", long["raw"])
        and not any(c.isdigit() for c in head)
    ):
        return not re.match(r"^[A-ZÀ-Þ][\wÀ-ÿ'’-]+,\s*(?:[A-Z]\.\s*)", short["raw"])
    return False


def _decision(a, refs, keys, pair, cache, lang):
    i, j = pair
    if len(keys[i]) > len(keys[j]):
        i, j = j, i
    short, long = refs[i], refs[j]
    x, y = keys[i], keys[j]
    p = short["page"]
    if p != long["page"] or short.get("style") != long.get("style") or short.get("num") != long.get("num"):
        return
    source = _source(a, p, long["uid"])
    other = source if long["uid"] == short["uid"] else _source(a, p, short["uid"])
    if not source or not other:
        return
    rows, letters, pdf = _native(a, p, cache)
    same = _same(short, long)
    if lang == "fr" and (special := _glyph(a, p, rows, x, y, short, long, source)):
        return i, j, "native_callout", special
    if _FOOT.match(short["raw"]) or _FOOT.match(long["raw"]):
        return
    if not _YEAR.search(long["raw"]) and not _DOI.search(long["raw"]):
        return
    # One typeset occurrence. Never collapse a pair of genuinely printed rows,
    # even if OCR happens to have grouped them under a single identifier.
    if pdf.count(x) != 1 or (
        pdf.count(x[:24]) != 1 and (not y.endswith(x) or pdf.count(y[:30]) != 1 or pdf.count(x[-24:]) != 1)
    ):
        return
    if not _contains(other, x):
        return
    if x == y:
        choice = _duplicate(a, rows, letters, short, long, other, source)
        if choice is None:
            return
        return ((j, i) if choice == 0 else (i, j)) + ("printed_once", None)
    full = pdf.count(y) == 1
    if y.endswith(x):
        head = y[: -len(x)]
        if _suffix_part(short, long, x, y, full, source):
            return i, j, "citation_suffix", None
        if (
            re.fullmatch(r"(?:aprovado|recebido|aceito)em\d{8}", head)
            and _YEAR.search(short["raw"])
            and _contains(source, x)
            and head in pdf
        ):
            return j, i, "submission_stamp", None
        return
    if not y.startswith(x):
        return
    tail = y[len(x) :]
    # A complete reference followed by a second, independently extracted
    # entry is a contaminated duplicate. Never split the merged entry.
    if same and len(tail) >= 32 and x in pdf and _YEAR.search(short["raw"]):
        neighbors = [r for k, r in enumerate(refs) if k not in (i, j) and keys[k] == tail and _eligible(r)]
        if len(neighbors) == 1 and neighbors[0]["uid"] != short["uid"]:
            duplicate = neighbors[0]
            block = _source(a, duplicate["page"], duplicate["uid"])
            if block and _contains(block, tail) and _native(a, duplicate["page"], cache)[2].count(tail) == 1:
                return j, i, "separate_neighbor", None
    extra = _edition_tail(long["raw"], x)
    if same and _YEAR.search(short["raw"]) and p < a.count and len(tail) > 35 and not full:
        following, _, next_text = _native(a, p + 1, cache)
        finish = [l for l in rows if x[-16:] in _key(l.text) and l.y > a.pages[p - 1]["h"] * 0.77]
        start = [
            l
            for l in following
            if tail[:18] in _key(l.text) and l.y < a.pages[p]["h"] * 0.25 and l.x < a.pages[p]["w"] * 0.37
        ]
        if (
            len(finish) == len(start) == 1
            and next_text.count(tail) == 1
            and re.match(r"^(?:\(|[a-zà-ÿ])", extra)
            and not _YEAR.search(extra)
        ):
            amended = dict(long, page_end=p + 1)
            return i, j, "printed_continuation", (amended, None)
    if same and _YEAR.search(short["raw"]):
        if (
            _MARKER.search(extra)
            and len(extra) < 60
            and _DOI.search(short["raw"])
            and not _contains(source, y)
        ):
            return j, i, "running_imprint", None
        if _repeat_tail(long["raw"], tail):
            return j, i, "repeated_doi", None
        # A margin block in a different script cannot belong to this DOI.
        doi = _DOI.search(short["raw"])
        if (
            doi
            and doi[0].strip(".*").casefold() in short["raw"][-105:].casefold()
            and len(tail) > 65
            and re.fullmatch(r"[а-яё]{20,}", tail[:25])
            and not re.search("[а-яё]", x)
            and not full
            and (tail[:36] in pdf or p > 1 and tail[:36] in _native(a, p - 1, cache)[2])
        ):
            return j, i, "parallel_column", None
    if (
        full
        and _contains(source, y)
        and re.fullmatch(r"[^;:?!\d]{8,110},\s*(?:19|20)\d{2}\s*\[(?:19|20)\d{2}\]", short["raw"])
        and not _YEAR.search(extra)
    ):
        return i, j, "edition_year_only", None
    if full and _contains(source, y) and len(tail) >= 12:
        # Reject an extension that could introduce an additional work.
        if len(set(_YEAR.findall(long["raw"]))) > 1 or len(_DOI.findall(long["raw"])) > 1:
            return
        if _YEAR.search(long["raw"]) and (
            re.search(r"(?i)(?:;\s*|éd\.|[,(:-]|(?:19|20)\d\d\]?)$", short["raw"].strip())
            or (
                len(x) < len(y) * 0.85
                and not _YEAR.search(short["raw"])
                and not short["raw"].rstrip().endswith((".", "!", "?"))
            )
        ):
            return i, j, "citation_prefix", None


def _author_parts(span):
    first = next((s for s in span.get("authors") or [] if isinstance(s, str) and len(s) > 1), "")
    first = re.split(r"(?i)\s+(?:et al|e|y|et|and|и|&)\b|[,;]", first)[0]
    return _key(first), str(span.get("year") or "")[:4]


def _supported(span, row):
    """Check author/date against the survivor's own text, not its inferred subfields."""
    if span.get("kind") == "numeric":
        return row.get("num") is not None
    name, year = _author_parts(span)
    raw = row["raw"]
    if year and year not in raw:
        return False
    return not name or name in _key(raw)[:125]


def _relocate(a, span, refs, cache):
    # Only a unique first author and date in a single physically printed
    # reference may replace a pre-existing, demonstrably wrong partial link.
    name, year = _author_parts(span)
    if not year or len(name) < 4:
        return None
    possible = []
    for j, ref in enumerate(refs):
        if not _eligible(ref) or ref.get("num") is not None or not _key(ref["raw"]).startswith(name):
            continue
        if {y[:4] for y in _YEAR.findall(ref["raw"])} != {year}:
            continue
        if _key(ref["raw"]) not in _native(a, ref["page"], cache)[2]:
            continue
        possible.append(j)
    if len(possible) == 1:
        return possible[0]
    return None


def _rewrite(a, spans, aliases, index, final, cache):
    updated = deepcopy(spans)
    unresolved = []
    for n, span in enumerate(updated):
        before = span.get("linked_refs") or []
        if not before:
            continue
        after = []
        conflict = False
        for old in before:
            previous = old["index"]
            to = index[previous]
            if to is None:
                return None
            if previous in aliases and not _supported(span, final[to]):
                if span.get("confidence") not in ("partial", "unlinked"):
                    return None
                target = _relocate(a, span, final, cache)
                if target is None:
                    # A broken indirect link must not survive as a new assertion.
                    unresolved.append(
                        {
                            "citation": n,
                            "page": span.get("page"),
                            "text": span.get("citation_text"),
                            "old_index": previous,
                        }
                    )
                    conflict = True
                    continue
                to = target
            ref = {**old, **_target(final[to], to)}
            if ref not in after:
                after.append(ref)
        if before == after:
            continue
        old_candidates = span.get("n_candidates") or 0
        span["linked_refs"] = after
        span["n_candidates"] = max(len(after), old_candidates - len(before) + len(after))
        if conflict:
            span["confidence"] = "partial" if after else "unlinked"
            if not after:
                span["n_candidates"] = 0
    return updated, unresolved


def _protect(a, m, refs, citations):
    if not refs or any(not isinstance(r, dict) or _manual(r) for r in refs):
        return True
    if any(not isinstance(c, dict) or _manual(c) for c in citations):
        return True
    if (
        a.evidence.get("collection_entries")
        or a.evidence.get("reference_overlap")
        or getattr(a, "incomplete_source", None)
    ):
        return True
    if "references" in a.flags or "references" in a.absences:
        return True
    if "authors" in a.flags and "title" in a.flags:
        return True
    if {"references", "citation_spans", _CITE} & set(getattr(a, "protected", ()) or ()):
        return True
    if m.get("manual") or m.get("manual_note") or m.get("protected"):
        return True
    return not _valid(citations, refs)


def apply(a, meta, language):
    refs = meta.get("references") or []
    spans = meta.get("citation_spans") or []
    if language not in ("pt", "fr", "ru") or _protect(a, meta, refs, spans):
        return
    # Commit the pair of lists only after validating all old and new links.
    report = {}
    alerts = {}
    old_to_new = []
    before = {}
    appendix = _appendix(a, refs) if language == "pt" else None
    if appendix:
        kept, inserted, details = appendix
        final = sorted([*kept.values(), inserted], key=lambda r: r["num"])
        numeric = _appendix_links(a, spans, inserted, final)
        if numeric is None:
            return
        updated = numeric
        old_to_new = [r["num"] - 1 if i in kept else None for i, r in enumerate(refs)]
        before = {str(i): r for i, r in enumerate(refs) if i not in kept}
        rule = "pt_printed_questionnaire_boundary"
        report["appendix"] = details
        report["inserted_index"] = inserted["num"] - 1
        if re.fullmatch(r"[1-9][0-9]{5,7}", str(inserted.get("pages") or "")):
            alerts["references"] = (
                f"第 {inserted['page']}–{inserted['page_end']} 页第 {inserted['num']} 条书目跨页，原刊页码印作「{inserted['pages']}」未见分隔符。已照录，请核对页码。"
            )
    else:
        keys = [_key(r.get("raw")) for r in refs]
        aliases = {}
        survivors = {}
        rows = []
        cache = {}
        for pair in _candidates(refs, keys):
            decision = _decision(a, refs, keys, pair, cache, language)
            if not decision:
                continue
            drop, keep, why, repair = decision
            if drop in aliases or drop in aliases.values() or keep in aliases:
                continue
            if repair:
                survivors[keep], reason = repair
                if reason:
                    alerts["references"] = reason
                before[str(keep)] = refs[keep]
            aliases[drop] = keep
            before[str(drop)] = refs[drop]
            rows.append(
                {
                    "rule": why,
                    "removed_index": drop,
                    "retained_index": keep,
                    "source": _snapshot(refs[drop]),
                    "retained_source": _snapshot(refs[keep]),
                }
            )
        if not aliases:
            return
        kept = [i for i in range(len(refs)) if i not in aliases]
        rank = {old: new for new, old in enumerate(kept)}
        final = [survivors.get(i, refs[i]) for i in kept]
        old_to_new = [rank[aliases.get(i, i)] for i in range(len(refs))]
        result = _rewrite(a, spans, aliases, old_to_new, final, cache)
        if result is None:
            return
        updated, conflicts = result
        if conflicts:
            report["unresolved"] = conflicts
            alerts[_CITE] = (
                f"第 {conflicts[0]['page']} 页「{conflicts[0]['text']}」等 {len(conflicts)} 处引文旧关联与原刊书目不符。已保留引文和旧关联记录，需核对出处。"
            )
        report["decisions"] = rows
        rule = language + "_verified_reference_overlap"
    if not final or not _valid(updated, final) or len(updated) < len(spans):
        return
    report.update(
        rule=rule,
        old_count=len(refs),
        new_count=len(final),
        old_to_new=old_to_new,
        original_rows=before,
        old_citation_count=len(spans),
        old_citations={str(i): c for i, c in enumerate(spans) if c != updated[i]},
    )
    a.evidence["reference_overlap"] = report
    meta["references"] = final
    a.changes["references"] = rule
    if updated != spans:
        meta["citation_spans"] = updated
        a.changes["citation_spans"] = rule
    for key, message in alerts.items():
        if key not in a.flags:
            a.flags[key] = message
        elif message not in a.flags[key]:
            a.flags[key] += " " + message
