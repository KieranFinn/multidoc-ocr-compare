"""Facing summary leaves and a printed band of parallel parenthetical terms.

The running head, short title, byline and author note are separate from the
body. A complete printed sequence must end at the article boundary, or at
a labelled appendix. English spellings and the original term order are kept.
"""

import re
import unicodedata

VERSION = "printed_endmatter_v1"
RULES = ("facing_local_body", "facing_english_body", "paired_term_glosses", "raised_note_in_summary")
_EN = re.compile(r"(?im)^[ \t]*[\[【][ \t]*(?:ABSTRACT|ABTRACT|ABSTRCT)[ \t]*[\]】][ \t]*$")
_KO = re.compile(
    r'(?m)^[ \t]*[■▣][ \t]*초[ \t]*록[ \t]*(?:[“"]([^"”\n]{1,115}(?:\n[^"”\n]{1,95}){0,2})[”"])?[ \t]*\n'
)
_FOLIO = re.compile(
    r"(?:[-–]?\s*\d{1,4}\s*[-–]?|\d{1,4}\s+.{2,60}제\s*\d+권\s*제\s*\d+호[^\n]{0,32}|"
    r"[가-힣 ]{2,18}\s*/\s*[^/\n]{2,85}\s+\d{1,4})"
)
_BAD = re.compile(r"(?i)https?://|www\.|@|[\ufffd\ue000-\uf8ff]|\bkey\s*words?\s*[:：]|주제어\s*[:：]|참고문헌|■|\bReferences\b\s*$")
_NOTE = re.compile(r"^(?:\d{1,3}\)\s*)?[*⁕]\s*(?=[A-Za-z])")
_TERM = re.compile(r"([가-힣][가-힣0-9 ·ㆍ.\-]{0,45}?)\s*\(\s*([A-Za-z][A-Za-zÀ-ÿ0-9 /’,.‘'&\-]{2,105}?(?:\([A-Za-zÀ-ÿ ]{2,32}\))?)\s*\)")
_LABEL = re.compile(r"(?m)(?:^|(?<=\.))[ \t]*주\s*제\s*어\s*[:：]\s*")


def _key(s):
    return "".join(c for c in unicodedata.normalize("NFKC", s or "").casefold() if c.isalnum())


def _value(meta, k):
    return (meta.get(k) or {}).get("value") or ""


def _content(text):
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    while lines and _FOLIO.fullmatch(lines[0]):
        lines.pop(0)
    return lines


def _glosses(meta, end, read, units, offer):
    old = meta.get("keywords") or []
    other = meta.get("keywords_en") or []
    if (
        len(old) < 3
        or not all(isinstance(s, str) and re.search("[가-힣]", s) for s in old)
        or sum(bool(_TERM.fullmatch(s)) for s in old) < 3
        or (other and not all(re.search(r"</?(?:td|table|tr)\b", s) for s in other))
    ):
        return
    hits = []
    for page in range(max(1, end - 6), end + 1):
        text = read(page)
        for match in _LABEL.finditer(text):
            tail = " ".join(text[match.end() :].split())
            terms = []
            start = 0
            while len(terms) < 21:
                item = _TERM.match(tail, start)
                if not item:
                    break
                terms.append((item[1].strip(), item[2].strip()))
                stop = item.end()
                sep = re.compile(r"(?:\s*[,;，；]\s*|\s+)").match(tail, stop)
                if not sep:
                    break
                start = sep.end()
            if not 3 <= len(terms) <= 20:
                continue
            band = tail[:stop]
            if _key(band) != _key("".join(old)) or re.match(r"^\s*[,;，；]", tail[stop:]):
                continue
            if len(set(a for a, _ in terms)) != len(terms) or any(b.endswith(",") for _, b in terms):
                continue
            anchors = []
            for unit in units(page):
                channels = {
                    item.get("ch")
                    for item in unit.get("readings") or ()
                    if item.get("ch") and _key("주제어" + band) in _key(item.get("text"))
                }
                if len(channels) >= 2:
                    anchors.append((unit, sorted(channels)))
            if len(anchors) == 1:
                unit, channels = anchors[0]
                hits.append((page, terms, dict(line=band, uid=unit.get("uid"), box=unit.get("box"), channels=channels)))
    if len(hits) != 1:
        return
    pg, pairs, evidence = hits[0]
    # Retain word spaces of the stored terms across physical line wraps.
    original = [_TERM.fullmatch(s) for s in old]
    if all(original) and len(original) == len(pairs):
        if any(_key(m[1]) != _key(a) or _key(m[2]) != _key(b) for m, (a, b) in zip(original, pairs)):
            return
        pairs = [(m[1].strip(), b) for m, (_, b) in zip(original, pairs)]
    # This is one reversible split. Neither language may lose a term.
    for i, field in enumerate(("keywords", "keywords_en")):
        offer("paired_term_glosses", field, [pair[i] for pair in pairs], pg, evidence)


def _local_body(meta, start, stop, read, label, offer):
    first = read(start)
    rest = first[label.end() :]
    title = _key(_value(meta, "title"))
    if label[1] and title and not (_key(label[1])[:12] in title or title[:12] in _key(label[1])):
        return
    parts = [" ".join(rest.split())]
    for n in range(start + 1, stop):
        parts.append(" ".join(_content(read(n))))
    if not all(parts):
        return
    body = " ".join(parts)
    old = _key(_value(meta, "abstract"))
    new = _key(body)
    if (
        old == new
        or len(re.findall("[가-힣]", body)) < 100
        or not body.endswith(("다.", "다.”", "다.'", "다.’"))
        or _BAD.search(body)
        or not (old and (new[:48] in old or old[:48] in new or new[-48:] in old))
    ):
        return
    if len(old) == len(new) and abs(len(body) - len(_value(meta, "abstract"))) < 4 and not label[1]:
        return
    offer(
        "facing_local_body", "abstract", body, start,
        dict(pages=list(range(start, stop)), parts=parts, heading=label[0].strip(), end_page=stop - 1),
    )


def _note_marker(pdf, page, paragraph):
    """Prove a note number by its raised baseline and reduced point size."""
    found = list(re.finditer(r"(?<=[A-Za-z][,.])(\d{1,3}\))(?=\s+[A-Za-z])", paragraph))
    if not pdf or len(found) != 1:
        return
    mark = found[0]
    try:
        import fitz

        with fitz.open(str(pdf)) as document:
            blocks = document[page - 1].get_text("dict", flags=3)["blocks"]
    except (ImportError, OSError, RuntimeError, ValueError, IndexError):
        return
    matches = []
    for block in blocks:
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            for left, item, right in zip(spans, spans[1:], spans[2:]):
                if item["text"].strip() != mark[0] or not item["flags"] & 1:
                    continue
                if not (
                    item["size"] < 0.89 * min(left["size"], right["size"])
                    and min(left["origin"][1], right["origin"][1]) - item["origin"][1] > 0.08 * left["size"]
                    and left["text"].strip().endswith((",", "."))
                    and _key(paragraph[:mark.start()]).endswith(_key(left["text"])[-18:])
                    and _key(paragraph[mark.end():]).startswith(_key(right["text"])[:18])
                ):
                    continue
                matches.append(dict(page=page, text=mark[0], box=list(item["bbox"]), size=item["size"],
                                    baseline=item["origin"][1], adjacent=[left["origin"][1], right["origin"][1]]))
    if len(matches) == 1:
        return (paragraph[:mark.start()].strip(), paragraph[mark.end():].strip()), matches[0]


def _english_body(meta, page, last, read, header, offer, pdf, disabled):
    lines = _content(read(page)[header.end() :])
    title = _key(_value(meta, "title_en"))
    authors = meta.get("authors") or []
    if len(title) < 12 or len(authors) != 1:
        return
    title_end = next((i for i in range(1, min(7, len(lines))) if _key(" ".join(lines[:i])) == title), 0)
    if not title_end:
        return
    lines = lines[title_end:]
    roman = _key(authors[0].get("roman") or authors[0].get("name"))
    spelling = _key(lines[0])
    if spelling != roman and not (
        not authors[0].get("roman")
        and re.fullmatch(r"[A-Za-z][A-Za-z ,.'\-]{4,55}\s*[*⁕]", lines[0])
        and re.search("[가-힣]", authors[0].get("name") or "")
    ):
        return
    byline = lines.pop(0)
    if lines and re.fullmatch(r"[*⁕]\s*(?:\d{1,3}\))?", lines[0]):
        byline += " " + lines.pop(0)
    note = next((i for i, s in enumerate(lines) if _NOTE.match(s)), None)
    if note is not None and note < len(lines) - 4:
        return
    foot = " ".join(lines[note:]) if note is not None else ""
    parts = [" ".join(lines[:note])]
    if len(parts[0]) < 170:
        return
    note_split = None
    if foot and "raised_note_in_summary" not in disabled:
        note_split = _note_marker(pdf, page, parts[0])
    end = page
    while end < last:
        continuation = _content(read(end + 1))
        if not continuation or re.match(r"^[\[【<]?\s*부\s*록", continuation[0]):
            if not continuation and end + 1 != last:
                return
            break
        if end - page >= 4 or any(_NOTE.match(t) for t in continuation):
            return
        parts.append(" ".join(continuation))
        end += 1
    source_pages = list(range(page, end + 1))
    evidence = dict(heading=header[0], byline=byline, note=foot, end_page=end)
    if note_split:
        parts[:1] = note_split[0]
        source_pages.insert(0, page)
        evidence.update(marker=note_split[1], anchor_rule="raised_note_in_summary")
    body = " ".join(parts)
    old = _key(_value(meta, "abstract_en"))
    new = _key(body)
    if (
        new == old
        or (old and not (new[:46] in old or old[:46] in new or new[-46:] in old))
        or _BAD.search(body)
        or re.search(r"[가-힣]|\*|[\x00-\x08]", body)
        or not re.search(r"""[.!?]["'”’)]?$""", body)
        or not 280 <= len(new) <= 7800
    ):
        return
    offer(
        "facing_english_body", "abstract_en", body, page,
        dict(evidence, pages=source_pages, parts=parts),
    )


def reconcile(meta, pages, units, offer, disabled, read_page=None, pdf=None):
    if not pages:
        return
    count = max(pages)
    if count < 3:
        return
    extra = {}

    def read(n):
        if n in pages:
            return pages[n]
        if n not in extra:
            extra[n] = read_page(n) if read_page and 1 <= n <= count else ""
        return extra[n]

    candidates = {n for n in pages if n >= max(3, count - 2)}
    for k in ("abstract_en", "abstract"):
        pg = (meta.get(k) or {}).get("page")
        if type(pg) is int and 3 <= pg <= count and (k == "abstract_en" or _KO.search(read(pg))):
            candidates.update(range(pg, min(pg + 3, count + 1)))
    if sum(bool(_TERM.fullmatch(s)) for s in meta.get("keywords") or []) >= 3:
        candidates.update(range(max(3, count - 4), count + 1))
    targets = []
    for pg in sorted(candidates):
        text = read(pg)
        header = _EN.search(text)
        if not header or header.start() > 120 or _content(text[:header.start()]):
            continue
        local = [(n, match) for n in (pg - 3, pg - 2, pg - 1) if n > 0 and (match := _KO.search(read(n)))]
        if len(local) == 1:
            targets.append((pg, header, *local[0]))
    if len(targets) != 1:
        return
    pg, en, start, ko = targets[0]
    if "facing_local_body" not in disabled:
        _local_body(meta, start, pg, read, ko, offer)
    if "facing_english_body" not in disabled:
        _english_body(meta, pg, count, read, en, offer, pdf, disabled)
    if "paired_term_glosses" not in disabled:
        _glosses(meta, start, read, units, offer)
