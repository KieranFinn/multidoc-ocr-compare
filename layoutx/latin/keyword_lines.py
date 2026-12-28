"""Conservative lexical-band checks after bilingual summaries have been read."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace

from . import summaries as sm
from .affiliations import fold
from .readings import members

_LABEL = re.compile(
    r"(?i)^(?:(?:additional\s+)?keys?[\s\-–—]*(?:words?|works|woros)|"
    r"index(?:ing)?\s+(?:words|terms)|descriptors)\b[\s.:—–-]*"
)
_STOP = re.compile(
    r"(?i)(?:\s+(?:doi\b|(?:JEL|AMS|MSC)\s+classification|classification\s+(?:AMS|JEL)|"
    r"géographique\s*:|ISSN\b|©|http[s]?:|recebido em|introduction\b|introdução\b))"
)
_BAD = re.compile(
    r"(?i)https?://|@|[<>{}#\\=]|(?:^|\s)(?:we|this|these|our|was|were|nous|ce|cette|les|le|este|são|pour|que|du|das|da|dos|une|et|del|para|pela|por)(?:\s|$)|\b(?:nouveau|résumé|abstract|mots[- ]clés|page|revista|referências|palavras[- ]chave|j[eé]l|DOI|ISSN|copyright)\b"
)
_END = re.compile(
    r"(?i)\b(?:of|the|a|an|and|is|are|by|in|with|to|de|pour|da|du|on|le|les|et|la|for|from)\s*$"
)
_FOOTER = re.compile(
    r"(?i)\b(?:classification\s+(?:AMS|JEL)\b|géographique\s*:|(?:AMS|JEL)\s+classification\b)"
)
_BOTH = re.compile(r"(?i)^(?:abstract and key[- ]?words|r[ée]sum[ée] et mots[- ]cl[ée]s)$")


def _value(meta, k):
    v = meta.get(k)
    return (v.get("value") if isinstance(v, dict) else v) or ""


def _match(words):
    return fold(" ".join(words))


def _head_page(a, field):
    return (a.evidence.get(field) or {}).get("page_end") or (a.evidence.get(field) or {}).get("page")


def _english_context(meta, terms):
    """An English label alone is not evidence of English words."""
    body = _value(meta, "abstract_en")
    if not body or len(terms) < 2:
        return False
    words = re.findall(r"[a-z]+", sm._fold(body))
    if len(set(words) & sm._STOPWORDS["en"]) < 3:
        return False
    stems = {word[:5] for word in words if len(word) >= 5}
    candidates = {w[:5] for w in re.findall(r"[a-z]+", sm._fold(" ".join(terms))) if len(w) >= 5}
    return len(stems & candidates) >= 2


def _write(a, meta, field, items, band, rule):
    if not items or not band or items == meta.get(field) or field in a.flags:
        return False
    if field == "keywords_en" and _match(items) == _match(meta.get("keywords") or []):
        return False
    a.set(meta, field, items, band, f"{a.language}_{rule}")
    if len(band) == 1 and band[0].block < 0:
        # An OCR box can span an entire column. The nearest box by area may
        # actually belong to the neighbouring paragraph. Keep its original ID.
        line = band[0]
        group = a.ocr(line.page)["unified"][-line.block - 1]
        record = a.evidence[field]
        if group.get("uid"):
            record["uid"] = group["uid"]
        if line.bottom - line.y > 54:
            exact = [
                r
                for r in a.rows(line.page)
                if abs(line.y - r.y) < 15
                and fold(r.text).endswith(_match(items))
                and len(fold(r.text)) - len(_match(items)) < 22
            ]
            if len(exact) == 1:
                record["box"] = a.location(exact)["box"]
    return True


def _inline_after_summary(a, meta, field, abstract, p):
    """Read a native keyword header printed after the last sentence, even across a page break."""
    if not p or meta.get(field) or field in a.flags:
        return False
    english = field.endswith("_en")
    header = "keywords" if english else "mots[- ]clés"
    old = fold(_value(meta, abstract))
    if not old:
        return False
    rows = sorted(a.rows(p), key=lambda r: (r.y, r.x))
    for i, l in enumerate(rows):
        hit = re.fullmatch(r"(?i)(.{9,175}[.?!])\s+" + header + r"\s*:", l.text)
        if not hit or not old.endswith(fold(hit[1])):
            continue
        below = rows[i + 1 :]
        if p < a.count and (
            not below
            or (
                l.y > a.pages[p - 1]["h"] * 0.82
                and all(n.y > a.pages[p - 1]["h"] * 0.91 and n.y - l.y > 25 for n in below)
            )
        ):
            below = sorted(a.rows(p + 1), key=lambda r: (r.y, r.x))
        group = []
        for n in below[:6]:
            if abs(n.x - l.x) > 8 or abs(l.size - n.size) > 1.4 or (group and n.y - group[-1].bottom > 12):
                break
            if re.match(r"(?i)^(?:URL|Abstract|Résumé|DOI|ISSN|Introduction)\b|^https?:", n.text):
                break
            group.append(n)
        if not group or len(group) > 4:
            continue
        value = sm._join(a, group)
        terms = _terms(value) if english else sm._terms(value)
        if (
            not 3 <= len(terms) <= 11
            or value.count(",") != len(terms) - 1
            or any(len(t.split()) > 7 for t in terms)
        ):
            continue
        return _write(a, meta, field, terms, [l, *group], "keywords_after_summary_sentence")
    return False


def _paired_headings(a, meta, p):
    """A combined heading requires a separate terminal keyword line in each language."""
    if a.language != "fr" or meta.get("keywords") or meta.get("keywords_en"):
        return False
    if any(k in a.flags for k in ("abstract", "abstract_en", "keywords", "keywords_en")):
        return False
    rows = sorted(a.rows(p), key=lambda r: (r.y, r.x))
    heads = [(j, r) for j, r in enumerate(rows) if _BOTH.fullmatch(r.text)]
    if (
        len(heads) != 2
        or not heads[0][1].text.lower().startswith("r")
        or not heads[1][1].text.lower().startswith("a")
    ):
        return False
    both = []
    for k, (start, head) in enumerate(heads):
        end = heads[k + 1][0] if k == 0 else len(rows)
        field = "abstract_en" if k else "abstract"
        text = _value(meta, field)
        if not text or not isinstance(meta[field], dict):
            return False
        candidates = []
        for j in range(start + 2, min(end, start + 32)):
            line = rows[j]
            raw = sm._clean(line.text)
            if not 2 <= raw.count(",") <= 10 or not 18 <= len(raw) <= 218 or line.y - rows[j - 1].y < 16:
                continue
            terms = sm._terms(raw)
            if not 3 <= len(terms) <= 11 or any(len(t.split()) > 5 for t in terms):
                continue
            if not fold(text).endswith(fold(raw)):
                continue
            n = len(raw.strip(" ."))
            pos = text.lower().rfind(raw.strip(" .").lower())
            if pos < 80 or text[pos + n :].strip(" .") or not text[:pos].rstrip().endswith("."):
                continue
            candidates.append((field, raw, terms, [head, line]))
        if len(candidates) != 1:
            return False
        both.append(candidates[0])
    if len(both[0][2]) != len(both[1][2]):
        return False
    for field, raw, terms, rows in both:
        if _strip_tail(a, meta, field, raw, "paired_summary_boundary"):
            _write(a, meta, field.replace("abstract", "keywords"), terms, rows, "paired_summary_terms")
    return bool(meta.get("keywords_en"))


def _standalone(a, meta, p):
    """Accept a dash-separated line below a detached native heading when independently corroborated."""
    local = meta.get("keywords") or []
    if not 3 <= len(local) <= 12:
        return False
    rows = sorted(a.rows(p), key=lambda r: (r.y, r.x))
    for i, r in enumerate(rows):
        if not re.fullmatch(r"(?i)key[- ]?words?:?", r.text):
            continue
        body = []
        for row in rows[i + 1 : i + 4]:
            if row.y - r.y > 53 or row.x < r.x - 6 or row.x - r.x > 100:
                break
            if body and (row.y - body[-1].bottom > 8 or not body[-1].text.endswith(("-", "–", "—"))):
                break
            body.append(row)
        tail = " ".join(t.text for t in body)
        if tail.endswith(("-", "–", "—")) or len(re.findall(r" [-–—] ", tail)) < 2:
            continue
        terms = _terms(tail)
        if len(terms) != len(local) or _match(terms) == _match(local) or not _english_context(meta, terms):
            continue
        sources = {
            channel
            for channel, row, _, parts in members(a, p)
            if abs(row.y - body[0].y) < 9 and any(fold(t) == _match(terms) for t in parts)
        }
        if len(sources) < 2:
            continue
        if _write(a, meta, "keywords_en", terms, [r, *body], "en_keywords_indented_list"):
            a.evidence["keywords_en"]["readings"] = sorted(sources)
            return True
    return False


def _terms(raw):
    raw = _STOP.split(raw, maxsplit=1)[0].strip(" .-—–:;")
    if not 6 <= len(raw) <= 310 or _BAD.search(re.sub(r"\bSão (?=[A-Z])", "", raw)) or _END.search(raw):
        return []
    terms = (
        [v.strip(" .") for v in raw.split(";")]
        if raw.count(";") >= 2 and raw.count(",") < 2
        else sm._terms(raw)
    )
    if 2 <= len(terms) <= 15 and all(1 <= len(t.split()) <= 10 for t in terms):
        return terms
    return []


def _strip_tail(a, meta, field, raw, rule):
    """Retain the original location and all text preceding an explicitly verified list."""
    value = _value(meta, field)
    if not value or len(value) < len(raw) + 55:
        return False
    pattern = r"\s+".join(re.escape(x) for x in raw.strip(" .").split())
    hit = re.search(r"\s+" + pattern + r"\s*\.?\s*$", value, re.IGNORECASE)
    if not hit or not value[: hit.start()].rstrip().endswith((".", ")", "!", "?")):
        return False
    previous = meta[field]
    if not isinstance(previous, dict) or field in a.flags:
        return False
    previous["value"] = value[: hit.start()].rstrip()
    code = f"{a.language}_{rule}"
    if isinstance(previous.get("confidence"), dict):
        previous["confidence"] = {**previous["confidence"], "source": code}
    a.changes[field] = code
    ev = a.evidence[field]
    ev["rule"] = code
    ev["quote"] = previous["value"][:350]
    return True


def _ocr_terms(a, p):
    """Require two independent source channels to print the same delimited line."""
    hits = defaultdict(dict)
    for source, row, _, parts in members(a, p):
        for t in parts:
            m = _LABEL.match(t)
            if not m:
                continue
            raw = t[m.end() :]
            terms = _terms(raw)
            if terms:
                k = _match(terms)
                hits[k].setdefault(source, (terms, replace(row, text=t)))
    for variants in hits.values():
        if len(variants) >= 2:
            terms, row = max(
                variants.values(),
                key=lambda item: (bool(re.search(r"[´’']", item[1].text)), len(item[1].text)),
            )
            yield terms, row, sorted(variants)


def _extended(a, meta, p):
    old = meta.get("keywords_en") or []
    cur = _match(old)
    local = _match(meta.get("keywords") or [])
    ev = a.evidence.get("keywords_en", {})
    choices = []
    for terms, row, sources in _ocr_terms(a, p):
        new = _match(terms)
        if new == cur or not local or new == local:
            continue
        if cur:
            extended = cur in new and len(new) > len(cur) + 3 and len(new) < len(cur) * 2.5
            garbled = re.search(
                r"[/!]{2}|[<>!]|(?:v\.\s*\d+.+\d{4})", ev.get("quote", "")
            ) and p == _head_page(a, "abstract_en")
            if not (extended or garbled):
                continue
            if (
                extended
                and old
                and (len(terms) < len(old) and row.text.count(";") < 3 or len(terms) > len(old) + 4)
            ):
                continue
        elif p != _head_page(a, "abstract_en"):
            continue
        # If the publisher repeats the original language under 'Keywords',
        # a duplicate label cannot turn that material into a translation.
        if local and (new.startswith(local) or local.startswith(new)):
            continue
        if not cur and not _english_context(meta, terms):
            continue
        choices.append((terms, row, sources))
    if len(choices) != 1:
        return False
    terms, row, sources = choices[0]
    if not _write(a, meta, "keywords_en", terms, [row], "en_keywords_ocr_agreement"):
        return False
    a.evidence["keywords_en"]["readings"] = sources
    text = _value(meta, "abstract_en")
    if (
        text
        and (m := re.search(r"(?i)(?:keyworks|key[- ]?words)\s*:\s*([^:]{6,298})$", text))
        and fold(m[1]) == _match(terms)
    ):
        _strip_tail(a, meta, "abstract_en", m[0], "en_abstract_verified_keyword_boundary")
    return True


def _trim_footer(a, meta, field, p):
    current = meta.get(field) or []
    if not current or not p or field in a.flags:
        return False
    quote = a.evidence[field].get("quote", "")
    short = _FOOTER.split(quote, 1)[0].strip(" .,:")
    for u in meta.get("authors", []):
        name = u["name"].split()
        if len(name) < 2:
            continue
        prefix = re.split(r"\.\s+" + re.escape(name[0]) + r"(?:\s|$)", quote, 1)[0]
        if prefix != quote and fold(" ".join(name)) in fold(" ".join(l.text for l in a.rows(p))):
            short = prefix
    if short == quote.strip(" .,:"):
        return False
    new = sm._terms(short)
    if len(new) < 3 or not _match(current).startswith(_match(new)):
        return False
    if _match(new) == _match(current):
        return False
    meta[field] = new
    rule = f"{a.language}_keywords_stop_at_credit"
    a.changes[field] = rule
    a.evidence[field].update(rule=rule, quote=short)
    return True


def _slash_bands(a, meta, p):
    ev = a.evidence["keywords_en"]
    old = meta["keywords_en"]
    if a.language != "fr" or not ev["rule"].endswith("_adjacent") or ev["quote"].count("/") < 2:
        return False
    hits = defaultdict(dict)
    for channel, row, _, parts in members(a, p):
        for t in parts:
            if t.count(" / ") < 2 or len(t) > 230:
                continue
            items = [v.strip(" .") for v in t.strip().split(" / ")]
            if any(not 1 <= len(term.split()) <= 8 for term in items):
                continue
            if len(items) <= len(old) or len(items) > len(old) + 4:
                continue
            a0, b0 = _match(old), _match(items)
            if a0 != b0 and not (a0.replace("l", "") == b0.replace("l", "") and a0[:12] == b0[:12]):
                continue
            hits[tuple(items)].setdefault(channel, replace(row, text=t))
    accepted = [(list(t), rows) for t, rows in hits.items() if len(rows) >= 2]
    if len(accepted) != 1:
        return False
    terms, readings = accepted[0]
    return _write(
        a, meta, "keywords_en", terms, [next(iter(readings.values()))], "en_keywords_verified_slashes"
    )


def _vertical(a, meta, p):
    old = meta.get("keywords_en") or []
    if len(old) > 3:
        return False
    rows = a.rows(p)
    for i, r in enumerate(rows):
        if r.text.lower() != "descriptors":
            continue
        parallel = [
            k for k in rows if abs(k.y - r.y) < 3 and k.text.lower() in ("descritores", "descriptores")
        ]
        if not parallel:
            continue
        band = []
        for l in rows[i + 1 : i + 13]:
            if abs(l.x - r.x) > 5 or l.y - (band[-1] if band else r).bottom > 6:
                break
            band.append(l)
            if len(band) == len(meta.get("keywords") or []):
                break
        terms = [l.text.strip(". ") for l in band]
        if len(terms) > len(old) and _match(terms) == _match(old):
            return _write(a, meta, "keywords_en", terms, [r, *band], "en_keywords_descriptor_rows")
    return False


def apply(a, meta):
    if a.language not in {"fr", "pt"} or "keywords_en" in a.flags:
        return
    old = (meta.get("keywords"), meta.get("keywords_en"))
    english = _head_page(a, "abstract_en")
    p = _head_page(a, "keywords_en")
    if not p and not english:
        return
    if p:
        _trim_footer(a, meta, "keywords_en", p)
        local = _head_page(a, "keywords")
        if local:
            _trim_footer(a, meta, "keywords", local)
        _vertical(a, meta, p) or _slash_bands(a, meta, p) or _extended(a, meta, p)
        if english and p == english + 1:
            _extended(a, meta, english)
    elif english:
        if a.language == "fr" and not meta.get("keywords"):
            _paired_headings(a, meta, english)
            _inline_after_summary(a, meta, "keywords", "abstract", _head_page(a, "abstract"))
        if not meta.get("keywords_en"):
            _inline_after_summary(a, meta, "keywords_en", "abstract_en", english) or _standalone(
                a, meta, english
            ) or _extended(a, meta, english)
    if old != (meta.get("keywords"), meta.get("keywords_en")):
        meta["keywords_lines"] = ["; ".join(meta[k]) for k in ("keywords", "keywords_en") if meta.get(k)]
