"""Recover damaged glyphs at the exact source position, retaining inconclusive readings for review."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

from layoutx.ru.source import clean

_BAD = re.compile("[\ufffd\x00]")
_MATH = re.compile("[\U0001d400-\U0001d7ff]")
_MARK = re.compile(r"^\s*(\d{1,3})[.)]?\s+")
_TAG = re.compile(r"</?(?:sup|sub|i|em)>")
_KEYS = ("references", "footnote_refs", "citation_spans")


def _plain(text):
    return clean(_TAG.sub("", text).replace("*", "").replace("’", "'").replace("$", ""))


def _key(text):
    return "".join(ch for ch in unicodedata.normalize("NFKC", _plain(text)) if ch.isalnum())


def _block(a, item):
    if not item.get("uid") or not item.get("page"):
        return None
    return next((b for b in a.ocr(item["page"]).get("unified", []) if b.get("uid") == item["uid"]), None)


def _readings(a, item, block):
    sources = {
        key: _plain(" ".join(r.get("text") or "" for r in rows))
        for key, rows in (block.get("members") or {}).items()
        if rows
    }
    page = item["page"]
    data = a.ocr(page)
    if block.get("box") and data.get("h") and data.get("w"):
        x, y, end, bottom = block["box"]
        sx, sy = a.pages[page - 1]["w"] / data["w"], a.pages[page - 1]["h"] / data["h"]
        native = [
            l.text
            for l in a.rows(page)
            if l.x < end * sx and l.end > x * sx and l.y < bottom * sy + 4 and l.bottom > y * sy - 4
        ]
        sources["pdf"] = _plain(" ".join(native))
    return sources


def _characters(text, sources):
    """Each single missing letter must be legible in the PDF and in a second reading."""
    if not sources.get("pdf"):
        return
    slots = []
    for match in _BAD.finditer(text):
        i = match.start()
        left = _key(text[:i])[-10:]
        right = _key(text[i + 1 :])[:10]
        if min(len(left), len(right)) < 7:
            return
        answers = defaultdict(set)
        for key, src in sources.items():
            found = re.findall(re.escape(left) + r"([^\W\d_])" + re.escape(right), _key(src))
            if len(found) == 1:
                answers[found[0]].add(key)
        if len(answers) != 1:
            return
        ch, keys = next(iter(answers.items()))
        if "pdf" not in keys or len(keys) < 2:
            return
        slots.append((i, ch, sorted(keys)))
    if slots:
        chars = list(text)
        for i, ch, _ in slots:
            chars[i] = ch
        return "".join(chars), "pdf_ocr_character", sorted({k for _, _, keys in slots for k in keys})


def _phrase(text, sources):
    """Use two exact independent readings between the same two literal anchors."""
    if len(_BAD.findall(text)) != 1:
        return
    index = _BAD.search(text).start()
    for span in range(1, 27):
        for extra in range(min(3, span)):
            start = index - extra
            end = start + span
            if end > len(text) - 13 or start < 12:
                continue
            before = _plain(text[:start])[-12:]
            after = _plain(text[end:])[:12]
            if min(len(before), len(after)) < 10:
                continue
            # Keep the exact boundary spaces when a broken font lost a word gap.
            if text[end].isspace():
                after = " " + after
            if text[start - 1].isspace():
                before += " "
            proposal = defaultdict(set)
            pat = re.compile(re.escape(before) + r"([ \wÀ-ÿ-]{1,30})" + re.escape(after))
            for key, src in sources.items():
                found = pat.findall(src)
                if len(found) == 1:
                    proposal[found[0]].add(key)
            if len(proposal) != 1:
                continue
            word, keys = next(iter(proposal.items()))
            if len(keys) < 2 or not word.strip():
                continue
            if span >= 5 and SequenceMatcher(None, text[start:end], word).ratio() < 0.60:
                continue
            if abs(len(word) - span) > 5:
                continue
            return text[:start] + word + text[end:], "anchored_agreement", sorted(keys)


def _spans(line):
    """Keep true exponents and indices on mathematical variables by their baseline."""
    parts = []
    spans = line["spans"]
    main = max(spans, key=lambda s: (s["size"], len(s["text"])))
    size, base = main["size"], main["origin"][1]
    for i, s in enumerate(spans):
        text = s["text"]
        if i and s["size"] < 0.83 * size and text.strip() and text.strip() not in {"′", "″"}:
            vertical = s["origin"][1] - base
            if abs(vertical) > 0.09 * size:
                tag = "sub" if vertical > 0 else "sup"
                text = f"<{tag}>{text}</{tag}>"
        parts.append(text)
    value = clean("".join(parts))
    value = re.sub(r"([\U0001d400-\U0001d7ff])(?=[A-Za-zÀ-ÿ]{2,})", r"\1 ", value)
    return re.sub("\u0307([\U0001d400-\U0001d7ff])", r"\1" + "\u0307", value)


def _native_note(a, item, cache):
    num = str(item.get("num") or "")
    if not num.isdigit() or not getattr(a, "source_pdf", None):
        return
    p = item["page"]
    rows = a.rows(p)
    starts = [
        i
        for i, l in enumerate(rows)
        if (m := _MARK.match(l.text))
        and m[1] == num
        and 6 <= l.size <= 11.5
        and l.y > a.pages[p - 1]["h"] * 0.55
    ]
    if len(starts) != 1:
        return
    start = starts[0]
    first = rows[start]
    group = [first]
    for l in rows[start + 1 :]:
        if (
            l.block != first.block
            or abs(l.size - first.size) > 0.65
            or _MARK.match(l.text)
            or not first.x - 2 < l.x < first.x + 24
        ):
            break
        group.append(l)
    if not any(_MATH.search(l.text) for l in group) or not group[-1].text.endswith((".", "»", "».")):
        return
    native = " ".join(l.text for l in group)
    if _BAD.search(native):
        return
    orig = _key(item["raw"])
    if len(orig) < 35 or SequenceMatcher(None, orig[:50], _key(_MARK.sub("", native))[:50]).ratio() < 0.87:
        return
    if "pdf" not in cache:
        import fitz

        path = Path(a.source_pdf)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != a.sha256:
            return
        cache["pdf"] = fitz.open(path)
    if p not in cache:
        import fitz

        cache[p] = cache["pdf"][p - 1].get_text(
            "dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
        )["blocks"]
    if not 0 <= first.block < len(cache[p]):
        return
    lines = cache[p][first.block].get("lines", [])
    vector = [clean("".join(s["text"] for s in l["spans"])) for l in lines]
    if vector.count(first.text) != 1:
        return
    i = vector.index(first.text)
    if vector[i : i + len(group)] != [l.text for l in group]:
        return
    text = _MARK.sub("", " ".join(_spans(l) for l in lines[i : i + len(group)]))
    if _key(text) != _key(_MARK.sub("", native)):
        return
    # Require the numbered block's own alternative OCR source to corroborate
    # the start, end and overall content. Native ordering resolves duplicate
    # formula fragments inserted by the merged OCR stream.
    ocr = a.ocr(p)
    items = ocr.get("unified", [])
    at = next((i for i, b in enumerate(items) if b.get("uid") == item.get("uid")), None)
    if at is None:
        return
    support = defaultdict(list)
    for b in items[at : at + 8]:
        if b.get("type") in {"Page-number", "Page-header", "Page-footer"}:
            break
        if b is not items[at] and _MARK.match(_plain(b.get("main_text") or "")):
            break
        for source, parts in (b.get("members") or {}).items():
            support[source].extend(r.get("text") or "" for r in parts)
    matches = []
    base = _key(text)
    for source, parts in support.items():
        if _BAD.search(" ".join(parts)):
            continue
        reading = _key(_MARK.sub("", _plain(" ".join(parts))))
        if not reading:
            continue
        if SequenceMatcher(None, base[:40], reading[:40]).ratio() < 0.9:
            continue
        if SequenceMatcher(None, base[-40:], reading[-40:]).ratio() < 0.86:
            continue
        if SequenceMatcher(None, base, reading, autojunk=False).ratio() >= 0.87:
            matches.append(source)
    if matches:
        return text, "numbered_math_note", ["pdf", *sorted(matches)]


def _repair(a, item, field, cache):
    block = _block(a, item)
    if not block:
        return
    raw = item["raw"]
    sources = _readings(a, item, block)
    if field != "citation_spans" and (field == "footnote_refs" or item.get("style") == "footnote"):
        answer = _native_note(a, item, cache)
        if answer:
            return answer
    return _characters(raw, sources) or _phrase(raw, sources)


def _replace(item, field, answer):
    raw, rule, _ = answer
    if not raw or _BAD.search(raw):
        return
    updated = {**item, "raw": raw}
    if rule == "numbered_math_note" and "page_end" in updated:
        updated["page_end"] = item["page"]
    if field == "citation_spans":
        label = item.get("citation_text")
        offset = item.get("offset") or ()
        old = item.get("sentence")
        if len(offset) != 2 or not label or not old or item["raw"] != old or old[slice(*offset)] != label:
            return
        lo, hi = offset
        if raw.endswith(old[lo:]):
            at = lo + len(raw) - len(old)
        elif raw.startswith(old[:hi]):
            at = lo
        else:
            return
        if at < 0 or raw[at : at + len(label)] != label:
            return
        updated.update(sentence=raw, offset=[at, at + len(label)])
    return updated


def apply(a, meta):
    """Return a compact audit. Do not mutate source blocks, UIDs or citation links."""
    report = {
        "rule": "latin_verified_glyphs",
        "recovered": [],
        "unresolved": [],
    }
    cache = {}
    try:
        for field in _KEYS:
            rows = meta.get(field) or []
            for i, item in enumerate(rows):
                raw = item.get("raw") or ""
                bad = _BAD.search(raw)
                if not bad:
                    continue
                entry = {k: item.get(k) for k in ("page", "uid", "num", "box")}
                entry.update(field=field, index=i, quote=raw[max(0, bad.start() - 58) : bad.start() + 91])
                answer = _repair(a, item, field, cache)
                fixed = _replace(item, field, answer) if answer else None
                if fixed is None:
                    report["unresolved"].append(entry)
                    if isinstance(item.get("confidence"), dict):
                        rows[i] = {**item, "confidence": {**item["confidence"], "level": "low"}}
                    continue
                rows[i] = fixed
                a.changes.setdefault(field, a.language + "_verified_glyphs")
                start = bad.start()
                entry.update(
                    rule=answer[1],
                    sources=answer[2],
                    replacement=fixed["raw"][max(0, start - 58) : start + 91],
                )
                report["recovered"].append(entry)
    finally:
        if "pdf" in cache:
            cache["pdf"].close()
    if report["recovered"] or report["unresolved"]:
        a.evidence["glyph_recovery"] = report
    unresolved = defaultdict(set)
    for entry in report["unresolved"]:
        key = "references" if entry["field"] == "references" else "citations_or_footnotes"
        unresolved[key].add(entry["page"])
    for field, pages in unresolved.items():
        label = "参考文献" if field == "references" else "引文或脚注"
        where = "、".join(str(v) for v in sorted(p for p in pages if p))
        location = f"PDF 第 {where} 页的" if where else ""
        note = f"{location}{label}有无法辨认的字符，保留原始读数，需核对原刊。"
        a.flags[field] = a.flags.get(field, "") + note
    return report
