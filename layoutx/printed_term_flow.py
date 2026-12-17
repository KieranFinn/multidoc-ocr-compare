"""Isolate the keyword column and keep paired terms together across a page break."""

from collections import defaultdict
from pathlib import Path
import re

if __package__:
    from .printed_geometry import clean, key, ocr_sources, prose_lines
else:
    from printed_geometry import clean, key, ocr_sources, prose_lines


VERSION = "printed_term_flow_v1"
RULES = (
    "term_page_turn", "term_column_stop", "term_ending", "term_glyph",
    "term_semicolon", "term_translation_pairs",
)
_LABEL = re.compile(r"(?i)^[^a-zA-Z가-힣0-9]{0,6}(key[\s-]*words?|주\s*제\s*어|중\s*심\s*어|핵\s*심\s*어)\s*[:：]\s*")
_ORG = re.compile(r"(?i)\b(?:copyright|professor|received|accepted|revised|issn)\b|@|https?://|www\.|투고일자|게재확정")
_SECTION = re.compile(r"(?i)^(?:[ⅠI1][.．]\s*|introduction\b|서\s*론|머리말|abstract\b)")
_KO = re.compile("[가-힣]")
_TERM = re.compile(r"([가-힣][가-힣 ·ㆍ0-9\-‐.]*?)\s*\(\s*([A-Za-zÀ-ž][^가-힣()]*?)\s*\)")
_MARKUP = re.compile(r"(?i)</?(?:sub|sup|b|i|em|strong)>")
_TRAIL = re.compile(r"[,;，；]$")


def _split(s):
    stack = []
    outer = []
    for j, c in enumerate(s):
        if c in "(（[〈《【":
            stack.append(c)
        elif c in ")）]〉》】":
            if not stack or stack.pop() != "(（[〈《【"[")）]〉》】".index(c)]:
                return []
        elif not stack and c in ",;，；":
            outer.append((j, c))
    if stack:
        return []
    semicolon = any(c in ";；" for _, c in outer)
    start = 0
    result = []
    for i in [j for j, ch in outer if ch in ";；" or not semicolon] + [len(s)]:
        if s[start:i].strip():
            result.append(clean(s[start:i]))
        start = i+1
    return result


def _witness(terms, readings):
    support = []
    for t in terms:
        needle = key(t)
        if not needle:
            return
        found = []
        for ch, group in readings.items():
            for uid, s in group:
                if needle in key(_MARKUP.sub("", s)):
                    found.append({"ch": ch, "uid": uid})
                    break
        support.append(found)
    return support


def _rows(group, pos, width):
    line = group[pos]
    selected = [line]
    for nxt in group[pos+1:]:
        distance = nxt.baseline - selected[-1].baseline
        if distance > 2.2 * line.size:
            break
        if (distance < .72 * line.size or nxt.box[0] > line.box[2] or nxt.box[2] < line.box[0]
                or nxt.box[0] < line.box[0] - .08 * width):
            continue
        if (abs(nxt.size - line.size) > .25 or nxt.box[0] - line.box[0] > .27 * width
                or _LABEL.search(nxt.text) or _SECTION.match(nxt.text) or _ORG.search(nxt.text)):
            break
        selected.append(nxt)
    return selected


def _continuation(last, document, n, units):
    if n >= len(document) or last.baseline / document[n-1].rect.height < .7:
        return
    page = document[n]
    lines = [v for v in prose_lines(page) if v.baseline > page.rect.height * .104 and key(v.text)]
    if len(lines) < 2:
        return
    row, section = lines[:2]
    if (abs(row.size - last.size) > .22 or row.baseline > page.rect.height * .22 or
            not last.box[0] < row.box[0] < last.box[0] + .26 * page.rect.width or
            not _SECTION.match(section.text) or section.size < row.size * 1.12 or
            _ORG.search(row.text) or re.search(r"[.?]$", row.text) or
            not re.search(r"[A-Za-z]", row.text) or _KO.search(row.text)):
        return
    term = _split(row.text)
    support = _witness(term, ocr_sources(units(n+1)))
    if support and all(len(v) >= 2 for v in support):
        return row, section, term, support


def _one(field, prior, band, document, n, units, get_sources):
    joined = " ".join(v.text for v in band)
    s = _LABEL.sub("", joined)
    printed = _split(s)
    if (not all(isinstance(t, str) for t in prior) or len(prior) < 3 or len(printed) < 3 or
            not all(key(t) for t in printed) or _ORG.search(s) or re.search(r"[\ue000-\uf8ff\ufffd]", s)):
        return
    x, y = [key(t) for t in prior], [key(t) for t in printed]
    a, b = "".join(x), "".join(y)
    changed = [i for i, (left, right) in enumerate(zip(x, y)) if left != right]
    rule = signal = ""
    detail = {}
    if x == y and _TRAIL.search(s) and field == "keywords_en":
        cont = _continuation(band[-1], document, n, units)
        if not cont:
            return
        row, section, extra, extra_support = cont
        if any(key(e) in x for e in extra):
            return
        detail = dict(next_page=n+1, continuation=row.record(), next_heading=section.record(),
                      continuation_channels=extra_support)
        rule, signal, new = "term_page_turn", "hanging_indent_before_section", prior + extra
    elif x == y and "$" in " ".join(prior) and "*" in s and "$" not in s:
        rule, signal, new = "term_glyph", "literal_symbol", printed
    elif x == y:
        return
    elif a.startswith(b) and len(a) - len(b) >= 10 and (
            re.search(r"(?i)\b(?:vol|no)\.\s*\d|\b(?:p?issn|doi)\b", " ".join(prior)) or
            s.count(";") >= 2 and field == "keywords_en" and len(prior) > len(printed)
            and band[-1].box[2] < document[n-1].rect.width * .55):
        rule, signal, new = "term_column_stop", "following_imprint_or_article", printed
    elif len(x) == len(y) and len(changed) == 1:
        index = changed[0]
        old, text = x[index], y[index]
        if text.startswith(old) and 1 <= len(text) - len(old) <= 2 and index == len(x)-1:
            rule, signal = "term_ending", "last_word_clipped"
        elif len(old) == len(text) and sum(a != b for a, b in zip(old, text)) == 1:
            rule, signal = "term_glyph", "single_glyph"
        elif len(text) in (len(old) + 1, len(old) + 2) and len(old) >= 9 and (
                any(text[:j] + text[j+len(text)-len(old):] == old for j in range(len(old))) or
                text[:3] == old[:3] and text[-6:-1] == old[-5:] or
                any(text[:j] == old[:j] and text[j+2:] == old[j+1:] for j in range(len(old)))):
            rule, signal = "term_glyph", "typeset_letters"
        else:
            return
        new = list(prior)
        new[index] = printed[index]
    elif (len(x) > len(y) and s.count(";") >= 2 and
          any("," in v for v in printed) and len(b) == len(a) + 1 and
          any(b[:j] + b[j+1:] == a for j in range(len(a)))):
        rule, signal, new = "term_semicolon", "comma_within_descriptor", printed
    else:
        return
    witnessed = _witness(printed, get_sources(n))
    if not witnessed or any(not v for v in witnessed) or sum(len(v) > 1 for v in witnessed) < 2:
        return
    if rule == "term_ending" and len(witnessed[-1]) < 2:
        return
    return rule, new, dict(signal=signal, rows=[r.record() for r in band], terms=printed,
                           witnesses=witnessed, coordinate_space="pdf_crop_pt", **detail)


def _pair_slots(s):
    # Commas in the English descriptor belong to the English text.
    pieces = re.split(r"[,，;；]\s*(?=[가-힣])", s.strip().rstrip(".。"))
    result = []
    damaged = []
    for i, p in enumerate(pieces):
        p = p.strip()
        m = _TERM.fullmatch(p)
        if not m and i < len(pieces)-1 and _TERM.fullmatch(pieces[i+1].strip()):
            # At most one damaged delimiter within an otherwise uniform series.
            if "(" in p and ")" not in p:
                m = _TERM.fullmatch(p + ")")
            elif "(" not in p and p.endswith(")") and i and re.search(r"[가-힣]\d[A-Za-z]", p):
                m = _TERM.fullmatch(re.sub(r"(?<=[가-힣])\d(?=[A-Za-z])", "(", p, count=1))
            damaged.append({"slot": i, "literal": p})
        if not m:
            return
        result.append((m[1].strip(), m[2].strip().rstrip(",").rstrip()))
    if len(damaged) <= 1 and len(result) - len(damaged) >= 3:
        return result, damaged


def _gloss_band(band, following, document, n):
    last = band[-1]
    date = re.compile(r"투고일자\s*\d{4}")
    out = [(n, band)]
    after = [r for r in following if r.baseline > last.baseline + .7*last.size]
    if after and date.search(after[0].text.replace(" ", "")):
        return out, after[0]
    if not after and last.text.rstrip(".").endswith(")") and n < len(document):
        front = prose_lines(document[n])
        if front and key(front[0].text) == "참고문헌":
            return out, front[0]
    if (n == len(document) or last.baseline < .68 * document[n-1].rect.height
            or not _KO.search(last.text[-1:]) or
            not all(r.size < .9 * last.size for r in after if key(r.text))):
        return
    pg = document[n]
    top = [r for r in prose_lines(pg) if r.baseline > .09*pg.rect.height and key(r.text)]
    if (len(top) >= 2 and top[0].baseline < .22*pg.rect.height and abs(top[0].size-last.size) < .2
            and abs(top[0].box[0] - last.box[0]) < last.size and _KO.match(top[0].text)
            and date.search(top[1].text.replace(" ", ""))):
        return out+[(n+1, [top[0]])], top[1]


def _gloss(prior, scope, sources):
    if not scope:
        return
    chunks, following = scope
    raw = _LABEL.sub("", " ".join(r.text for _, group in chunks for r in group))
    parsed = _pair_slots(raw)
    if not parsed:
        return
    pairs, damaged = parsed
    readings = defaultdict(list)
    for n, _ in chunks:
        for name, group in sources(n).items():
            readings[name].extend(group)
    # At least one saved source for each term, including both halves
    # of a pair split across lines. Source order is checked against the
    # previous list, without trusting its OCR spelling.
    proof = _witness([t for pair in pairs for t in pair], readings)
    if not proof or any(not v for v in proof):
        return
    old = ", ".join(prior)
    old_terms = re.split(r"[,，;；]\s*(?=[가-힣])", old)
    if len(old_terms) != len(pairs):
        return
    left, right = [], []
    for j, ((a, b), hint) in enumerate(zip(pairs, old_terms)):
        if any(q["slot"] == j for q in damaged) and not hint.endswith(")"):
            hint += ")"
        m = re.match(r"^(.+?)\s*(?:\(|(?<=[가-힣])\d(?=[A-Za-z]))\s*(.+?)\)+$", hint)
        if not m or (key(a) != key(m[1]) and key(b) != key(m[2])):
            return
        if key(a) == key(m[1]):
            a = m[1].strip()
        else:
            a = clean(re.sub(r"(?<=[가-힣])\s+(?=[가-힣])", "", a))
            for group in readings.values():
                variant = next((s.strip() for _, line in group
                                for s in re.findall(r"([가-힣][가-힣 ·ㆍ0-9\-‐.]*?)\s*\(", line)
                                if key(s) == key(a)), "")
                if variant:
                    a = variant
                    break
        if (key(b) == key(m[2]) and m[2].count(" ") > b.count(" ")
                and m[2].replace(" ", "") == b.replace(" ", "")):
            b = m[2].strip()
        left.append(a)
        right.append(b)
    if len(set(map(key, left))) != len(left):
        return
    return left, right, dict(
        signal="labelled_paired_glosses", coordinate_space="pdf_crop_pt",
        pages=[n for n, _ in chunks], sections=[
            {"page": n, "rows": [v.record() for v in rows]} for n, rows in chunks
        ], following=following.record(), damaged=damaged, witnesses=proof,
        pairs=list(zip(left, right)),
    )


def _allow_pairs(prior, english):
    if english and not (all(isinstance(t, str) and "<" in t for t in english)
                        and re.match(r"(?i)^<table>", english[0])):
        return False
    return sum(isinstance(v, str) and bool(_TERM.search(v)) for v in prior) >= 3


def reconcile(meta, pages, units, offer, disabled, read, pdf, owned=()):
    result = {"version": VERSION}
    candidates = defaultdict(list)
    cache = {}

    def sources(n):
        if n not in cache:
            cache[n] = ocr_sources(units(n))
        return cache[n]

    fields = ("keywords", "keywords_en")
    prior = {f: meta.get(f) or [] for f in fields}
    if (set(fields).issubset(owned) or not any(isinstance(t, list) and len(t) >= 3 for t in prior.values())):
        return dict(result, state="no_free_list")
    if not pdf or not Path(pdf).is_file():
        return dict(result, state="no_pdf")
    both = not set(fields).intersection(owned) and _allow_pairs(*(prior[f] for f in fields))
    try:
        import fitz

        with fitz.open(pdf) as document:
            count = len(document)
            ranges = set(range(1, min(3, count)+1)) | set(range(max(1, count-(11 if both else 3)), count+1))
            for n in sorted(ranges):
                if n in pages and not _LABEL.search(pages[n]) and not re.search(
                    r"(?i)key[- ]*words?|주제어|중심어|핵심어", pages[n].replace(" ", "")
                ):
                    continue
                page = document[n-1]
                lines = prose_lines(page)
                for j, v in enumerate(lines):
                    label = _LABEL.search(v.text)
                    if not label:
                        continue
                    field = fields[0] if _KO.search(label[1]) else fields[1]
                    if field in owned or len(prior[field]) < 3:
                        continue
                    band = _rows(lines, j, page.rect.width)
                    if both and field == fields[0]:
                        coupled = _gloss(prior[field], _gloss_band(band, lines[j+1:], document, n), sources)
                        if coupled:
                            candidates["paired"].append((n, coupled))
                    else:
                        choice = _one(field, prior[field], band, document, n, units, sources)
                        if choice:
                            candidates[field].append((n, choice))
    except (ImportError, OSError, ValueError, RuntimeError) as error:
        return dict(result, state="unavailable", error=type(error).__name__)
    if len(candidates["paired"]) == 1:
        rule = "term_translation_pairs"
        n, (left, right, proof) = candidates["paired"][0]
        if rule not in disabled:
            offer(rule, fields[0], left, n, proof)
            offer(rule, fields[1], right, n, proof)
        return dict(result, paired=rule if rule not in disabled else "disabled")
    for f in fields:
        if len(candidates[f]) != 1:
            result[f] = "owned" if f in owned else "no_unique_conflict"
            continue
        n, (rule, new, proof) = candidates[f][0]
        result[f] = rule if rule not in disabled else "disabled"
        if rule not in disabled:
            offer(rule, f, new, n, proof)
    return result
