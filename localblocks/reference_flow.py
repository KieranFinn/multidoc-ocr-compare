"""Reconcile out-of-order, unnumbered references with a complete printed column.

An OCR tail can contain the next page's first block, even though its members
are also visible on that page. Never discard a long record on length alone.
Both the printed list and every input record have to be accounted for.
"""
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
import re

from layoutx.reference_roles import compact, heading
from metapy.reference_text import reference_text


_YEAR = re.compile(r"(?<!\d)(?:18|19|20)\d{2}(?!\d)")
_URL = re.compile(r"https?://[^,，]+", re.I)
_WEB_DATE = re.compile(r"』,\s*((?:19|20)\d\d)\.\d{1,2}\.\d{1,2}\.,\s*https?://", re.I)


def _key(text):
    return compact(reference_text(text).replace("ʻ", ""))


def _links(text):
    return _URL.findall(re.sub(r"\s+", "", reference_text(text)))


@dataclass
class _Printed:
    page: int
    uid: str
    box: list
    lines: list = field(default_factory=list)
    witnesses: list = field(default_factory=list)

    @property
    def key(self):
        return "".join(_key(line) for _, line in self.lines)

    @property
    def across(self):
        return self.lines[-1][0] != self.page


def _column(pg, ocr, first):
    """Read one text column with two stable left edges. Reject column pairs."""
    w, h = pg.rect.width, pg.rect.height
    if pg.rotation or not w or not h:
        return []
    fragments = []
    for block in pg.get_text("dict", flags=0)["blocks"]:
        for line in block.get("lines", []):
            x, y, r, b = line["bbox"]
            value = "".join(s["text"] for s in line["spans"]).strip()
            if value and y > .10 * h and b < .94 * h:
                fragments.append((y/h, x/w, r/w, b/h, value))
    bands = []
    for item in sorted(fragments):
        if not bands or item[0] - bands[-1][0][0] > .004:
            bands.append([])
        bands[-1].append(item)
    labels = {_key(u.get("main_text") or "") for u in ocr["unified"]
              if u.get("type") == "Section-header"}
    result = []
    for band in bands:
        band.sort(key=lambda f: f[1])
        y, x, _, b, _ = band[0]
        text = " ".join(q[-1] for q in band)
        if first:
            if heading(text) and _key(text) in labels:
                first = False
            continue
        if len(text) < 32 and _key(text) in labels and not _YEAR.search(text):
            continue
        if any(right[1] - left[2] > .06 for left, right in zip(band, band[1:])):
            return []
        result.append((x, y, max(f[2] for f in band), b, text))
    if not result or not any(r - x > .51 for x, _, r, _, _ in result):
        return []
    return result


def _anchor(ocr, band):
    """Use the actual first-line member on this page, not the joined block's box."""
    x, y, _, b, text = band
    prefix = _key(text)[:28]
    if len(prefix) < 10:
        return None
    candidates = []
    for u in ocr["unified"]:
        for members in (u.get("members") or {}).values():
            for item in members:
                box = item.get("box")
                if not box or item.get("cat") not in ("Text", "List-item"):
                    continue
                if (abs(box[0]/ocr["w"] - x) > .04 or abs(box[1]/ocr["h"] - y) > .014
                        or box[3]/ocr["h"] < (y+b)/2):
                    continue
                value = item.get("text") or ""
                actual = _key(value)[:len(prefix)]
                score = SequenceMatcher(None, actual, prefix, autojunk=False).ratio()
                if score >= .80:
                    candidates.append((score, reference_text(value) == value, -box[3], u["uid"], box))
    if candidates:
        best = max(candidates)
        if len({c[3] for c in candidates if c[:2] == best[:2]}) == 1:
            return best[3], best[4]


def _printed(page, pdf, start, end):
    records = []
    for p in range(start, end+1):
        ocr = page(p)
        lines = _column(pdf[p-1], ocr, p == start)
        counts = Counter(round(x, 2) for x, *_ in lines)
        if len(counts) != 2 or min(counts.values()) < 2:
            return []
        left, indent = sorted(counts)
        if not (.035 <= left <= .30 and .02 <= indent-left <= .13):
            return []
        for band in lines:
            if round(band[0], 2) == left:
                anchor = _anchor(ocr, band)
                if not anchor:
                    return []
                record = _Printed(p, *anchor)
                block = next(u for u in ocr["unified"] if u["uid"] == record.uid)
                record.witnesses = [reference_text(t.strip()) for r in block.get("readings") or ()
                                    for t in (r.get("text") or "").splitlines() if t.strip()]
                records.append(record)
            if not records:
                return []
            records[-1].lines.append((p, band[-1]))
    return records


def _native(record, prior):
    """Use the printed spelling only when brackets can be verified in the OCR."""
    if _URL.search(prior):
        return None
    # A complete, clean reading preserves title punctuation in scripts for
    # which the native layer often substitutes half-width punctuation.
    if not any("｢" in line or "「" in line for _, line in record.lines):
        for reading in record.witnesses:
            if _key(reading) == record.key and not re.search(r"[\x00-\x1f\ufffd*]", reading):
                return reading
    text = ""
    for _, part in record.lines:
        boundary = text.split("\ufffd")[-1][-4:] + part[:4]
        unbroken = not part.startswith(("<", "〈")) and not text.endswith((",", ":"))
        glue = "" if unbroken and any(boundary in s for s in record.witnesses) else " "
        text = (text + glue + part).strip()
    text = text.replace("⋅", "·").replace("｢", "「").replace("｣", "」")
    if "\ufffd" in text:
        books = {_key(book) for s in [prior, *record.witnesses]
                 for book in re.findall(r"『([^』]+)』", s)}
        text = re.sub("\ufffd([^\ufffd]+)\ufffd",
                      lambda m: "『" + m[1] + "』" if _key(m[1]) in books else m[0], text)
    if "\ufffd" in text or _key(text) != record.key:
        return None
    return text


def _punctuation(record, prior):
    """Repair mismatched delimiters only where the printed title has both edges."""
    native = " ".join(t for _, t in record.lines).replace("｢", "「").replace("｣", "」")
    if "ʻ" in prior and "’" in native and prior.replace("ʻ", "’") == native:
        return native
    damaged = re.search(r"「([^」]+?)[”»],\s*『([^』]+)』", prior)
    if not damaged:
        return prior
    title = re.search(r"「([^」]+)」", native)
    if not title or _key(title[1]) != _key(damaged[1]):
        return prior
    # Keep the original channel's internal typography and exact URL.
    ending = re.search(r"[?!.。！？]*$", title[1])[0]
    work = damaged[1].rstrip("?!.。！？") + ending
    source = damaged[2]
    if source.startswith("“") and source.endswith("”") and source[1:-1] in native and source not in native:
        source = source[1:-1]
    return prior[:damaged.start()] + "「" + work + "」, 『" + source + "』" + prior[damaged.end():]


def _match(record, rows, tokens, used):
    target = record.key
    choices = [i for i, row in enumerate(rows) if i not in used and abs(row["page"]-record.page) <= 1]
    exact = [i for i in choices if tokens[i] == target]
    if exact:
        # A duplicated channel reading may have the right letters but a damaged URL.
        i = min(exact, key=lambda j: (bool(re.search(r"[\x00-\x08\ufffd]", rows[j]["raw"])),
                                      rows[j]["uid"] != record.uid, j))
        return [i], _punctuation(record, reference_text(rows[i]["raw"]))
    if record.across and record.lines[-1][0] == record.page + 1:
        pieces = [(_key(text), p) for p, text in record.lines]
        groups = ["".join(k for k, p in pieces if p == pg) for pg in (record.page, record.page + 1)]
        indices = [[i for i in choices if tokens[i] == k and rows[i]["page"] == record.page + offset]
                   for offset, k in enumerate(groups)]
        if min(map(len, groups)) >= 12 and all(len(v) == 1 for v in indices):
            ids = [v[0] for v in indices]
            return ids, _native(record, " ".join(rows[i]["raw"] for i in ids))
    near = []
    for i in choices:
        old = tokens[i]
        if (len(target) < 35 or abs(len(old)-len(target)) > 2 or
                re.findall(r"\d+", old) != re.findall(r"\d+", target)):
            continue
        seq = SequenceMatcher(None, old, target, autojunk=False)
        if seq.quick_ratio() < .95 or seq.ratio() < .95:
            continue
        delta = sum(max(b-a, d-c) for op,a,b,c,d in seq.get_opcodes() if op != "equal")
        if delta <= 2:
            near.append(i)
    if len(near) == 1:
        return near, _native(record, rows[near[0]]["raw"])
    return [], None


def _redundant(row, token, records, values):
    """Prove an exact copy, a page-turn suffix, or two entire adjacent citations."""
    if len(token) < 24:
        return False
    for j, r in enumerate(records):
        if abs(r.page-row["page"]) > 1:
            continue
        if token == values[j]:
            return _links(row["raw"]) == _links(" ".join(line for _, line in r.lines))
        if r.across:
            tail = " ".join(line for p, line in r.lines if p > r.page)
            if token == _key(tail):
                return _links(row["raw"]) == _links(tail)
        if j+1 < len(values) and token.endswith(values[j] + values[j+1]):
            prefix = token[:len(token)-len(values[j])-len(values[j+1])]
            if not _links(row["raw"]) and (not prefix or len(prefix) >= 12 and values[j].startswith(prefix)):
                return True
    return False


def recover(rows, page, pdf):
    """Return an entire verified sequence or no edits. Never use a comparison database."""
    if not rows or any(not r.get("page") or r.get("num") is not None or r.get("style") == "footnote"
                       for r in rows):
        return []
    pages = [r["page"] for r in rows]
    if pages == sorted(pages) or not (1 <= min(pages) < max(pages) <= len(pdf)):
        return []
    tokens = [_key(r.get("raw") or "") for r in rows]
    if not any(len(t) >= 65 and sum(len(s) >= 25 and len(s) < len(t) and s in t
                                    for s in tokens) >= 2 for t in tokens):
        return []
    records = _printed(page, pdf, min(pages), max(pages))
    if not records or len(records) >= len(rows) or not any(r.across for r in records):
        return []
    values = [r.key for r in records]
    if len(set(values)) != len(records) or any(
            not _YEAR.search(" ".join(t for _, t in r.lines)) for r in records):
        return []
    used, result = set(), []
    for r in records:
        ids, text = _match(r, rows, tokens, used)
        if (not text or len(set(ids)) != len(ids) or _key(text) != r.key
                or _links(text) != _links(" ".join(line for _, line in r.lines))):
            return []
        used.update(ids)
        result.append(dict(indices=ids, page=r.page, uid=r.uid, box=r.box, raw=text,
                           end_page=r.lines[-1][0]))
    for i, row in enumerate(rows):
        if i not in used and not _redundant(row, tokens[i], records, values):
            return []
    return result


def _fields(row, earlier):
    """Read only components with visible delimiters; keep access dates out of the year."""
    raw = row["raw"]
    web = _WEB_DATE.search(raw)
    if web and re.search(r"접속일\s*[:：]", raw):
        row["year"] = web[1]
        row["layout"] = "url"
        source = re.search(r"『([^『』]+)$", raw[:web.start()])
        if source:
            row["source"] = source[1]
        if re.match(r"^_{3,},", raw) and earlier and earlier[-1].get("layout") == "url":
            row["authors"] = list(earlier[-1].get("authors") or ())
    quoted = re.match(r"^([^,，]{2,48}),\s*「([^」]+)」", raw)
    if quoted:
        author, row["title"] = quoted.groups()
        row["authors_raw"] = author
        if re.fullmatch(r"[A-Z][a-z]+(?:[ -][A-Z][a-z]+){1,2}", author):
            row["authors"] = [author]
        elif re.fullmatch(r"[一-鿿](?:\s*[一-鿿]){1,3}", author):
            row["authors"] = [author.replace(" ", "")]
        journal = re.fullmatch(r",\s*『([^』]+)』,\s*(\d+)\((\d+)\),\s*(\d{4})\.", raw[quoted.end():])
        if journal:
            row.update(source=journal[1], volume=journal[2], issue=journal[3], year=journal[4])
    # A surname followed by two initials is still one author. Do not
    # promote an unquoted title fragment to an extra name.
    prefix = re.match(r'^((?:[A-ZÀ-Þ][^\W\d_]+,\s*(?:[A-Z]\.\s*){1,3},\s*){2,})(?:[A-Z][a-z]+,\s*)?[“"]', raw)
    if prefix:
        names = prefix[1].rstrip(", ")
        row["authors_raw"] = names
        row["authors"] = [n.replace(",", "").rstrip(".") for n in re.split(r",\s*(?=[A-ZÀ-Þ][^\W\d_]+,)", names)]
    person = re.match(r"^([A-Z][a-z]+(?: [A-Z][a-z]+){1,2}),\s*[“\"]", raw)
    if person:
        row["authors"] = [person[1]]
    thesis = re.match(r"^([A-Z][a-z]+), ([A-Z])\.,\s*([一-鿿]{8,})\s*[(（](?:碩士|博士)論文[)）]"
                      r"[,，]\s*([一-鿿]+)[,，]\s*(\d{4})\.", raw)
    if thesis:
        row.update(authors=[thesis[1]+" "+thesis[2]], authors_raw=thesis[1]+", "+thesis[2]+".",
                   title=thesis[3], source=thesis[4], year=thesis[5])


def reconcile(meta, audit, page, pdf, parse):
    original = meta.get("references") or []
    sequence = recover(original, page, pdf)
    if not sequence:
        return
    result, info = [], []
    for entry in sequence:
        source = original[entry["indices"][0]]
        text = entry["raw"]
        row = parse(source, text) if source["raw"] != text else dict(source)
        row.update(page=entry["page"], uid=entry["uid"], box=entry["box"])
        _fields(row, result)
        result.append(row)
        info.append(dict(num=None, page=row["page"], uid=row["uid"], basis="printed_reference_flow",
                         ch_agree=None, review_comment=None))
    # Group/column offsets refer to the old list. Keep them as history, so
    # the classifier cannot apply them to unrelated rows in the new order.
    previous = {k: audit.pop(k) for k in ("reference_members", "reference_print") if k in audit}
    audit["reference_flow"] = dict(before=original, audit=audit.get("references"),
                                   previous=previous, mapping=sequence)
    audit["references"] = info
    if "layout_reference_region" in audit:
        audit["layout_reference_region"]["entry_count"] = len(result)
    meta["references"] = result
