"""Check paragraph order against the resident PDF text between two printed labels.

A missing or unreliable text layer gives no evidence. Rows are never sent to
the reader or used to generate text. Every retained substring comes from a
numbered OCR passage in the sealed request.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from . import abstract_spans as spans
from .apply import content, index_block, key, proof, require, validate_urls, verify_measurements
from .korean_extract import EMBEDDED, FIELD, _ref, catalog, slice_part
from .korean_window import END, HANGUL, HEAD, INTRO, NOTICE, OPEN, TERMS, lines, wrong_role


def columns(raw):
    """Recognize a Korean heading in the lower left and Abstract at right."""
    w, h = raw.get("width"), raw.get("height")
    if not w or not h:
        return ""
    rows = [r for r in raw.get("rows", ()) if r.get("box") and r.get("text")]
    a = [r for r in rows if r["box"][0] < w * .4 and r["box"][1] > h * .4
         and HEAD.match(r["text"]) and len(key(r["text"])) <= 6]
    b = [r for r in rows if r["box"][0] >= w * .49 and key(r["text"]) == "abstract"]
    if len(a) != 1 or len(b) != 1:
        return ""
    y = a[0]["box"][1]
    end = b[0]["box"][1]
    left, right = [], []
    for r in rows:
        x, top, rightmost, _ = r["box"]
        if x < .45 * w and rightmost < .54 * w and y < top < .94 * h:
            left.append(r)
        if x >= .49 * w and h * .32 < top < end:
            right.append(r)
    order = lambda r: (round(r["box"][1] / 3), r["box"][0])
    left.sort(key=order)
    right.sort(key=order)
    if not left or not right or abs(right[0]["box"][1] - y) > h * .55:
        return ""
    if right[0]["box"][1] > y or not END.search(right[-1]["text"].strip()):
        return ""
    s = "".join(r["text"] for r in left + right)
    if len(HANGUL.findall(s)) < max(65, .32 * len(s)) or NOTICE.search(s):
        return ""
    return key(s)


def spread(document, pages):
    """Physical scans containing two facing pages, read left then right."""
    collected = []
    for page in pages:
        raw = document.get("pages", {}).get(str(page), {})
        w, h = raw.get("width", 0), raw.get("height", 0)
        if not h or w <= h or not raw.get("rows"):
            return ""
        for col in (0, 1):
            rows = sorted((r for r in raw["rows"] if r.get("box") and
                           int(r["box"][0] >= w / 2) == col and .065 * h < r["box"][1] < .94 * h),
                          key=lambda r: (r["box"][1], r["box"][0]))
            for r in rows:
                t = (r.get("text") or "").strip()
                if not collected:
                    if HEAD.match(t):
                        collected.append(HEAD.sub("", t))
                    continue
                if TERMS.match(t):
                    s = "".join(collected)
                    return key(s) if END.search(s) and len(HANGUL.findall(s)) > 80 and len(s) < 5500 else ""
                if re.match(r"^(?:\*|※|†|‡|[＊])", t):
                    break
                if INTRO.match(t) or NOTICE.search(t):
                    return ""
                collected.append(t)
    return ""


def boundary(document, pages, title=""):
    """Read continuous, single-column summaries, stopping at the keyword label."""
    if not pages:
        return ""
    first = document.get("pages", {}).get(str(pages[0]), {})
    if first.get("width", 0) > first.get("height", 0):
        return spread(document, pages)
    paired = columns(first)
    if paired:
        return paired
    active = False
    collected = []
    for page in pages:
        raw = document.get("pages", {}).get(str(page), {})
        rows = raw.get("rows") or []
        if not rows:
            return ""
        previous_box = None
        for i, row in enumerate(rows):
            text = (row.get("text") or "").strip()
            if not text:
                continue
            start = HEAD.match(text)
            if start:
                if active:
                    return ""
                active = True
                text = text[start.end():].strip()
                if not text:
                    continue
            if not active:
                continue
            box = row.get("box") or []
            if len(box) != 4:
                return ""
            if TERMS.match(text):
                # A keyword list printed beside the label sometimes sorts above it.
                if (collected and not END.search(collected[-1][2]) and collected[-1][0] == page
                        and abs(collected[-1][1] - box[1]) <= 12 and collected[-1][2].count(",") >= 2):
                    collected.pop()
                if not collected or not END.search(collected[-1][2]):
                    return ""
                body = "".join(t for _, _, t in collected)
                if len(HANGUL.findall(body)) < max(54, len(body) * .30):
                    return ""
                token = key(body)
                heading = key(title or "")
                if len(heading) > 12 and token.startswith(heading):
                    token = token[len(heading):]
                return token if 90 <= len(token) <= 5200 else ""
            if INTRO.match(text):
                return ""
            if re.match(r"^(?:\*|※|†|‡|[＊])", text):
                break
            # A separated footer may lack a visible asterisk. It is not a
            # cross-page gap when the next page resumes above the keywords.
            if (previous_box and page != pages[-1] and box[1] >= raw["height"] * .74
                    and box[1] - previous_box[3] >= raw["height"] * .03 and OPEN.match(text)
                    and re.search(r"지원[을에]|교신저자|과제번호|재원으로|연구교수|수정.{0,4}보완|박사수료|NRF-",
                                  "".join((r.get("text") or "").replace(" ", "") for r in rows[i:i + 8]))):
                break
            if (box[1] >= raw["height"] * .77 and re.search(
                    r"연구지원사업|에\s*의해\s*연구되었음", text)):
                break
            if (box[1] >= raw["height"] * .77 and len(text) < 70 and
                    re.search(r"(?:대학교|대학원|연구소|연구원|교수|박사|석사|강사)\s*$", text)):
                break
            if box[1] > raw["height"] * .86 and re.fullmatch(r"[\s\d\-–]+", text):
                continue
            if (collected and collected[-1][0] != page and box[1] < raw["height"] * .23
                    and (text.isdigit() or (len(text) == 1 and HANGUL.match(text)))):
                continue
            if (collected and collected[-1][0] != page and len(key(text)) >= 12
                    and key(text) in key(title or "") and box[1] < raw["height"] * .2):
                continue
            if collected and collected[-1][0] != page and (box[1] < raw["height"] * .105 or
                    (box[1] < raw["height"] * .145 and (len(key(text)) <= 5 or re.search(r"제\s*\d+\s*[권호]", text))) or
                    (len(text) < 65 and re.search(r"^\d+\s+|\s+\d+$", text) and box[1] < raw["height"] * .14)):
                continue
            if NOTICE.search(text):
                return ""
            collected.append((page, box[1], text))
            previous_box = box
    return ""


def align(entries, target, selected):
    """Find a chain of complete passages. Do not fill missing OCR from the PDF."""
    options = []
    for i, e in entries.items():
        text = HEAD.sub("", e.text).strip()
        t = key(text)
        if (not 10 <= len(t) <= 11000 or not HANGUL.search(text)
                or TERMS.match(text) or INTRO.match(text) or NOTICE.search(text[:70])):
            continue
        if not any(t[j:j + 10] in target for j in range(0, len(t) - 9, 7)):
            continue
        a = target.find(t)
        if a >= 0:
            if target.count(t) > 1:
                continue
            b = a + len(t)
            matched = len(t)
        else:
            runs = [r for r in SequenceMatcher(None, target, t, autojunk=False).get_matching_blocks() if r.size >= 7]
            if not runs:
                continue
            # A fused English translation can echo a quoted title in
            # Korean. Keep only the contiguous run around the best anchor.
            pivot = max(runs, key=lambda r: r.size)
            runs = [r for r in runs if abs((r.a - r.b) - (pivot.a - pivot.b)) <= 5]
            first, last = runs[0], runs[-1]
            a = max(0, first.a - first.b)
            b = min(len(target), last.a + len(t) - last.b)
            if first.b > 6:
                a = first.a
            if (len(t) - last.b - last.size > 6 or
                    (last.a + last.size == len(target) and last.b + last.size < len(t))):
                b = last.a + last.size
                # A reading may continue directly into the introduction.
                text = spans._prefix(text, last.b + last.size)
                text = re.sub(r"\s*[■•●◆◎※*]+\s*$", "", text).strip()
                t = key(text)
            if first.b > 6:
                text = text[len(spans._prefix(text, first.b)):].strip()
                t = key(text)
            if abs(len(t) - (b - a)) > max(2, len(t) * .008):
                continue
            matched = sum(r.size for r in runs)
            if matched / max(len(t), b - a) < .74:
                continue
        if b <= a or not text:
            continue
        reward = (matched - (b - a - matched) * 2 - 1
                  + .008 * (b - a) * (i in selected) - (len(text) > 45 and " " not in text) * 5)
        options.append((a, b, i, text, reward))
    best = {0: (0, [])}
    for a, b, i, text, reward in sorted(options):
        if a not in best:
            continue
        score, chosen = best[a]
        if chosen and entries[chosen[-1][0]].page > entries[i].page:
            continue
        if b not in best or score + reward > best[b][0]:
            best[b] = (score + reward, chosen + [(i, text)])
    return best.get(len(target), (0, []))[1]


def bridge(entries, selected, target):
    """Join the most faithful reading to a missing interior supplied by a second one.

    Both sides must survive in the original order with *only* insertions.
    The resulting whole body must agree exactly with the normalized print.
    """
    if not 100 <= len(target) <= 3200:
        return None
    for i, first, text in selected:
        k = key(text)
        if not (18 <= len(target) - len(k) <= 800 and len(k) >= .55 * len(target)
                and k[:20] == target[:20] and k[-20:] == target[-20:]):
            continue
        ops = [r for r in SequenceMatcher(None, k, target, autojunk=False).get_opcodes() if r[0] != "equal"]
        if not ops or any(r[0] != "insert" for r in ops):
            continue
        a, b = ops[0][3] - 12, ops[-1][4] + 12
        token = target[a:b]
        if a < 1 or b >= len(target) or len(token) > 850:
            continue
        for j, second in entries.items():
            if (first.page, first.uid) != (second.page, second.uid) or set(first.channels) & set(second.channels):
                continue
            other = key(second.text)
            if other.count(token) != 1:
                continue
            start = other.index(token)
            left = len(spans._prefix(text, a))
            right = len(spans._prefix(text, len(k) - len(target) + b))
            low = len(spans._prefix(second.text, start))
            high = len(spans._prefix(second.text, start + len(token)))
            candidate = text[:left] + second.text[low:high] + text[right:]
            if key(candidate) == target:
                return [(i, candidate)], j
    return None


def _letters(text):
    """Index a single Hangul syllable between two unique seven-character anchors."""
    result = {}
    for i in range(7, len(text) - 7):
        if HANGUL.match(text[i]):
            pair = text[i - 7:i], text[i + 1:i + 8]
            result[pair] = text[i] if pair not in result else None
    return result


def spellings(item, value, log):
    """Correct one syllable only after a successful extraction.

    A different reading in the very same block must agree with the print.
    On scans without native rows, both other OCR channels must agree.
    """
    if not log.get("changed") or not log.get("parts") or not item.printed:
        return value, log
    offsets = [m.start() for m in re.finditer(r"[^\W_]", value)]
    norm = key(value)
    # Folding can split or merge characters. Never guess a raw offset.
    if len(offsets) != len(norm) or "".join(value[i] for i in offsets).casefold() != norm:
        return value, log
    ix = index_block(item.request["views"])
    original = _letters(norm)
    evidence = list(log["evidence"])
    pages, edits = {}, {}
    for p, uid in dict.fromkeys((e["page"], e["uid"]) for e in evidence):
        if p not in pages:
            rows = item.printed.get("pages", {}).get(str(p), {}).get("rows") or ()
            pages[p] = _letters(key(" ".join(r.get("text") or "" for r in rows))) if rows else None
        readings = ix[p, uid]["readings"]
        maps = {ch: _letters(key(" ".join(lines(s)))) for ch, s in readings.items()}
        selected = [e["channel"] for e in evidence if (e["page"], e["uid"]) == (p, uid)]
        for ch in selected:
            for pair, old in maps[ch].items():
                if not old or original.get(pair) != old:
                    continue
                alternatives = {c: t[pair] for c, t in maps.items() if t.get(pair) and t[pair] != old}
                if not alternatives:
                    continue
                if pages[p] is None:
                    if len(alternatives) < 2 or len(set(alternatives.values())) != 1:
                        continue
                    new = next(iter(alternatives.values()))
                else:
                    new = pages[p].get(pair)
                    if new not in alternatives.values():
                        continue
                start = offsets[norm.index(pair[0] + old + pair[1]) + 7]
                if start in edits and edits[start]["after"] != new:
                    return value, log
                witnesses = [dict(page=p, uid=uid, channel=c) for c, t in alternatives.items() if t == new]
                edits[start] = dict(start=start, before=old, after=new, witnesses=witnesses, native=pages[p] is not None)
    if not edits or len(edits) > 4:
        return value, log
    text = list(value)
    for start, edit in edits.items():
        text[start] = edit["after"]
        for witness in edit["witnesses"]:
            if witness not in evidence:
                evidence.append(witness)
    result = "".join(text)
    if len(evidence) > 80 or NOTICE.search(result) or EMBEDDED.search(result) or HEAD.match(result):
        return value, log
    evidence.sort(key=lambda e: e["page"])
    return result, dict(log, evidence=evidence, korean_spellings=[edits[k] for k in sorted(edits)])


def verify(item, answer, value, log):
    """Adjudicate only a valid, article-bound selection. No change on defer."""
    if not item.printed or not answer or answer.get("action") != "extract":
        return value, log
    if log["status"] == "rejected" and log.get("error") not in {
        "unselected_prose", "overlapping_spans", "repeated_span", "different_abstract",
        "unfinished_abstract", "non_body", "not_korean_prose", "reversed_pages",
    }:
        return value, log
    if log["status"] not in ("rejected", "repaired", "keep"):
        return value, log
    original = item.bundle.original
    prior = original[FIELD]
    old = key(prior or "")
    task = item.request["tasks"][FIELD]
    target = boundary(item.printed, task["pages"], original.get("TITLE"))
    if not target:
        return value, log
    # A verified complete local body wins over a larger stitched reading.
    if old == target:
        return prior, dict(status="keep", changed=False, printed_boundary=True)
    reordered = (len(old) >= 100 and len(old) == len(target) and old[:30] in target[30:]
                 and old[-30:] in target[:-30] and (old + old).find(target) > 0)
    corrupt = bool(spans.LATEX.search(prior or "") and spans.coverage(target, old) < .94)
    check_order = reordered or corrupt
    if log["status"] == "keep" and not check_order and not wrong_role(prior) and len(target) <= len(old) + 8:
        return value, log
    ix = index_block(item.request["views"])
    entries, _ = catalog(ix, task["pages"])
    selected = [slice_part(p, entries) for p in answer["parts"]]
    if len({i for i, _, _ in selected}) != len(selected):
        return value, log
    anchors = key(" ".join(t for _, _, t in selected))
    if spans.coverage(target, anchors) < .28 or (
        not any(target[j:j + 18] in anchors for j in (0, 12, len(target) - 30, len(target) - 18))
    ):
        return value, log
    if old and not wrong_role(prior) and not check_order:
        if abs(len(old) - len(target)) <= 8 and spans.coverage(target, old) >= .84:
            return prior, dict(status="keep", changed=False, printed_boundary=True)
        if len(target) + 24 < len(old) and not spans.duplicates(old):
            return value, log
    chain = align(entries, target, {i for i, _, _ in selected})
    extra = None
    if not chain or "".join(key(t) for _, t in chain) != target:
        joined = bridge(entries, selected, target)
        if joined:
            chain, extra = joined
    if not chain:
        return value, log
    candidate = spans.join([t for _, t in chain])
    norm = content(candidate, 50000)
    if not END.search(candidate) or NOTICE.search(candidate) or EMBEDDED.search(candidate):
        return value, log
    if not (len(HANGUL.findall(candidate)) >= max(40, len(candidate) * .25)
            and abs(len(norm) - len(target)) <= max(3, len(target) * .006)
            and min(spans.coverage(norm, target), spans.coverage(target, norm)) >= .86):
        return value, log
    # Require a match on both ends, not just a similar vocabulary.
    if not (norm[:16] == target[:16] and norm[-16:] == target[-16:]):
        return value, log
    if key(value or "") == norm and log["status"] == "repaired":
        return value, dict(log, printed_boundary=True)
    if check_order and norm != target:
        return value, log
    if norm == old or (len(norm) <= len(old) + 8 and not check_order and not wrong_role(prior) and not spans.duplicates(old)):
        return prior, dict(status="keep", changed=False, printed_boundary=True)
    evidence = []
    for i, _ in chain:
        ev = _ref(entries[i])
        if ev not in evidence:
            evidence.append(ev)
    if extra is not None:
        evidence.append(_ref(entries[extra]))
    sources = proof(ix, task["pages"], evidence)
    spans.guard_repeats(candidate)
    validate_urls([candidate], sources)
    verify_measurements(candidate, sources)
    return candidate, dict(status="repaired", changed=True, parts=answer["parts"], evidence=evidence,
                           selected=[i for i, _ in chain] + ([extra] if extra is not None else []),
                           printed_boundary=True, realigned=True)
