"""Verify complete hanging/paragraph lists against their own Russian PDF.
All positions are physical PDF pages and zero-based list indices.
No journal catalogue or DOI lookup participates in the extraction.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from difflib import SequenceMatcher
import html
import re
import unicodedata

from . import bibliography, foresight_sections, reference_overlap
from .source import key

_RULE = "ru_verified_printed_bibliography"
_LOOK = str.maketrans("авекмнорстухі", "abekmhopctyxi")
_DATE = re.compile(r"\(((?:1[6-9]|20)\d{2})([a-zа-я]?)\)\s+(?=\S)")
_DOI = re.compile(r"(?i)(?:doi\.\s*org/|doi\s*:\s*)(10\.\d{4,9}/[a-z0-9_./():;+%<>=-]+)")
_UNSURE = "citations_or_footnotes"


def _shape(t):
    s = html.unescape(re.sub(r"(?i)</?su[bp]>", "", t or ""))
    return key(unicodedata.normalize("NFKC", s)).translate(_LOOK)


def _repair_baselines(groups):
    # A single italic journal on the same printed line can be vertically
    # displaced by a fraction of a point and sorted into the previous work.
    for first, second in zip(groups, groups[1:]):
        left = second[0]
        while (
            len(first) > 1
            and first[-1].page == left.page
            and abs(first[-1].y - left.y) < 0.6
            and first[-1].x > left.end
        ):
            moved = first.pop()
            index = next(
                (j for j, l in enumerate(second) if l.y > left.y + 0.8 or l.x > moved.x), len(second)
            )
            second.insert(index, moved)
    return groups


def _legacy(a, refs):
    # Earlier issues omit a searchable heading but use a consistent pair of
    # margins throughout the tinted bibliography panel.
    groups = []
    for p in sorted({r["page"] for r in refs}):
        first = next(r for r in refs if r["page"] == p)
        token = _shape(first["raw"])[:14]
        rows = sorted(a.rows(p), key=lambda r: (r.y, r.x))
        hits = [l for l in rows if token and token in _shape(l.text)]
        if not hits:
            return
        base = hits[0].size
        if not 7.8 <= base <= 9.6:
            return
        edge_y = max([37.0] + [r.y + 1 for r in rows if key(r.text) == "библиография"])
        body = [r for r in rows if edge_y < r.y < 778 and abs(r.size - base) < 0.25]
        if hits[0] not in body:
            return
        if not groups:
            i = body.index(hits[0])
            while i and body[i].y - body[i - 1].y < 19:
                i -= 1
            body = body[i:]
        left = min(r.x for r in body)
        if not 30 < left < 100 or not any(6 < r.x - left < 10 for r in body):
            return
        for r in body:
            if r.x - left < 2.8:
                groups.append([r])
            elif groups:
                groups[-1].append(r)
            else:
                return
    return groups


def _paragraphs(a):
    lines = [r for p in range(a.start, a.count + 1) for r in a.rows(p)]
    head = bibliography._primary(a, lines, bibliography._headings(lines))
    if not head:
        return
    items = bibliography._hanging(a, bibliography._refs_region(a, lines, head))
    groups = []
    pending = []
    for i, (_, g) in enumerate(items):
        text = bibliography._join(g)
        if not bibliography._BIBLIO.search(text):
            if (
                groups
                and g[0].page == groups[-1][-1].page + 1
                and len(g) == 1
                and g[0].y < 115
                and re.fullmatch(r"[\w-]+\.pdf", text, re.I)
                and re.search(r"https?://\S+/$", groups[-1][-1].text)
            ):
                groups[-1].extend(g)
            elif (
                i + 1 < len(items)
                and len(g) >= 2
                and g[-1].text.endswith("//")
                and items[i + 1][1][0].page == g[-1].page + 1
                and g[-1].y > 600
                and items[i + 1][1][0].y < 115
                and bibliography._PRINTED_NAME.match(text)
            ):
                pending = g
            continue
        groups.append(pending + g)
        pending = []
    return groups


def _written(group, previous):
    """Do not silently dehyphenate URLs while recovering a changed reference."""
    merged = []
    for line in group:
        if (
            merged
            and re.search(r"https?://\S+$", merged[-1].text)
            and re.match(r"[A-Za-z0-9]", line.text)
            and (
                merged[-1].text[-12:] + line.text[:3] in previous
                or (merged[-1].text.endswith("://doi.") and line.text.startswith("org/10."))
                or (
                    re.search(r"https?://(?:dx\.)?doi\.org/10\.\d{4,9}/\S*[0-9.]$", merged[-1].text)
                    and re.fullmatch(r"[a-z0-9._-]*[0-9][a-z0-9._-]*", line.text)
                )
            )
        ):
            merged[-1] = replace(merged[-1], text=merged[-1].text + line.text)
        else:
            merged.append(line)
    return bibliography._join(merged)


def _carry_labels(printed, previous):
    # Keep a pre-existing emphasis span only at an unambiguous location.
    # No recovered words are taken from the OCR label.
    for match in re.finditer(r"(?<!\*)\*([^*\n]{4,})\*(?!\*)", previous):
        text = match[1]
        if printed.count(text) == 1 and previous.count(text) == 1 and match[0] not in printed:
            printed = printed.replace(text, match[0], 1)
    return printed


def _whole_url(a, group, raw, cache):
    """Reinstate a dropped URL hyphen only with an intact in-paper witness."""
    for first, second in zip(group, group[1:]):
        start = re.search(r"https?://\S+-$", first.text)
        if not start or not re.match(r"[a-z]", second.text):
            continue
        tail = second.text.split()[0].rstrip(",.;:»)]}”")
        full = start[0] + tail
        short = start[0][:-1] + tail
        if (
            len(short) < 22
            or raw.count(short) != 1
            or "doi.org/" in short
            or not re.search(re.escape(short) + r"(?=[\s,;.)»\]]|$)", raw)
        ):
            continue
        if "urls" not in cache:
            cache["urls"] = {}
            for page in range(a.start, a.count + 1):
                for line in a.rows(page):
                    for hit in re.finditer(r"https?://[^\s«»<>]+", line.text):
                        url = hit[0].rstrip(",.;:»)]}”")
                        cache["urls"].setdefault(url, []).append(dict(page=page, y=line.y, quote=line.text))
        intact = cache["urls"]
        if full in intact and short not in intact:
            return raw.replace(short, full), intact[full]
    return raw, []


def _groups(a, refs):
    if a.profile == "world":
        groups = _paragraphs(a)
    else:
        scan = foresight_sections._scan(a)
        if scan:
            heading, groups = scan
            font = Counter(g[0].size for g in groups).most_common(1)[0][0]
            groups = [
                g
                for g in groups
                if not (
                    font >= 8.9
                    and g[0].size <= 8.2
                    and g[0].page == heading.page
                    and re.match(r"^\d+\s+", g[0].text)
                )
            ]
        else:
            groups = _legacy(a, refs)
    if not groups or len(groups) != len(refs):
        return
    return _repair_baselines(groups)


def _map(refs, groups):
    """Return a bijection only when every start/end is individually evidenced."""
    ks = [_shape(bibliography._join(g)) for g in groups]
    owners = {}
    for i, old in enumerate(refs):
        q = _shape(old["raw"])
        if not q:
            return
        exact = [j for j, k in enumerate(ks) if k == q]
        if len(exact) == 1:
            j = exact[0]
        elif exact and i in exact:
            j = i
        else:
            hits = []
            for j, k in enumerate(ks):
                if len(k) < 38 or old["page"] not in {r.page for r in groups[j]}:
                    continue
                if q[:12] != k[:12] and q[-16:] != k[-16:]:
                    continue
                # An opening line or URL tail was discarded only if the
                # whole surviving part equals the adjoining native lines.
                if len(groups[j]) > 1 and (
                    q == _shape(bibliography._join(groups[j][1:]))
                    or q == _shape(bibliography._join(groups[j][:-1]))
                    or (
                        groups[j][0].page != groups[j][-1].page
                        and q == _shape(bibliography._join([l for l in groups[j] if l.page == old["page"]]))
                    )
                ):
                    hits.append(j)
                elif q.startswith(k) and re.search(r"(?i)Ф[ОΟ]Р|ΦΟΡ|ФОРСАЙТ", old["raw"][-34:]):
                    hits.append(j)
                elif SequenceMatcher(None, q, k, autojunk=False).ratio() >= 0.93:
                    hits.append(j)
            if len(hits) != 1:
                return
            j = hits[0]
        if j in owners or old["page"] not in {l.page for l in groups[j]}:
            return
        owners[j] = i
    return [owners[j] for j in range(len(groups))]


def _printed_doi(group):
    # Read complete identifiers across a physical wrap. No heuristic repair
    # of incomplete prefixes, punctuation or URL-encoded slash characters.
    joined = "".join(l.text.strip() for l in group)
    matches = list(_DOI.finditer(joined))
    if len(matches) != 1:
        return
    hit = matches[0]
    if joined[hit.end() :] and not re.match(r"[\s,;)\]»]", joined[hit.end() :]):
        return
    value = hit[1].rstrip(".;")
    if value.count("(") != value.count(")") or value.count("<") != value.count(">"):
        return
    if len(value.split("/", 1)[1]) < 3 or value.endswith(("-", "/", "_", ":")):
        return
    return value


def _printed_year(raw, old, cites):
    # Only the author-year position in a hanging list, never a citation
    # year embedded in the item title, pages, URL or date of access.
    if old.get("source_review") or old.get("year_evidence"):
        return
    match = _DATE.search(raw)
    if not match or match.start() > 200:
        return
    prefix = raw[: match.start()].strip()
    if not re.match(r"^[A-ZА-ЯЁÀ-Ž]", prefix) or re.search(r"\d{4}|https?:|://|[!?/]", prefix):
        return
    if len(prefix) > 60 and not re.search(r"\b[A-ZА-ЯЁ]\.", prefix):
        return
    year = match[1]
    prior = str(old.get("year") or "")
    if not re.fullmatch(r"(?:1[6-9]|20)\d{2}[A-Za-zА-Яа-я]?", prior) or prior[:4] == year:
        return
    if any(re.search(r"(?:19|20)\d\d", text) and year not in text for text in cites):
        return
    return year + match[2], year + match[2]


def _supported(a, group, cache):
    """Use both PDF anchors and the existing OCR from the printed page."""
    for p in {r.page for r in group}:
        if p not in cache:
            cache[p] = []
            for block in a.ocr(p).get("unified", ()):
                values = [block.get("main_text")] + [r.get("text") for r in block.get("readings") or ()]
                for text in values:
                    if text:
                        cache[p].append((_shape(text), block.get("uid")))
        segment = _shape(bibliography._join([r for r in group if r.page == p]))
        snippets = [segment[k : k + 18] for k in range(0, len(segment) - 17, 18)]
        if not snippets or not any(v in text for v in snippets for text, _ in cache[p]):
            return False
    return True


def _fields(a, item, group, raw, boundary):
    old = item["raw"]
    other = bibliography._entry(a, None, group, raw)
    if boundary:
        # The source entry starts earlier than the old OCR fragment.
        for k in ("authors", "authors_raw", "et_al", "title", "source", "year", "container_title"):
            if other.get(k):
                item[k] = other[k]
        loc = a.location(group)
        item.update(page=loc["page"], box=loc["box"])
        if loc.get("uid") or item.get("page") != group[-1].page:
            item["uid"] = loc.get("uid")
        if group[-1].page != group[0].page:
            item["page_end"] = group[-1].page
    else:
        for k in ("authors_raw", "title", "source", "container_title", "publisher", "editor"):
            prev = item.get(k)
            alt = other.get(k)
            if (
                not isinstance(prev, str)
                or not isinstance(alt, str)
                or len(prev) < 5
                or _shape(prev) in _shape(raw)
                or _shape(prev) not in _shape(old)
            ):
                continue
            if SequenceMatcher(None, _shape(prev), _shape(alt), autojunk=False).ratio() >= 0.91:
                item[k] = alt
                if k == "authors_raw" and other.get("authors"):
                    item["authors"] = other["authors"]
    item["raw"] = raw


def _address(group, raw, doi):
    """Only replace an entire, uniquely located printed identifier.

    Formatting ignores punctuation in the alignment key. It must not erase
    a slash or manufacture a hyphen in the text used as the URL.
    """
    lines = [r.text.strip() for r in group]
    whole = "".join(lines)
    for m in re.finditer(r"https?://[^\s,;]+", whole):
        url = m[0].rstrip(".)]»")
        if len(url) < 17 or whole.count(url) != 1:
            continue
        for start in re.finditer(r"https?:/", raw):
            pos = start.start()
            segment = re.split(r"[,;]", raw[pos:], 1)[0]
            token = segment.rstrip(" .)]»")
            tight = re.sub(r"\s", "", token)
            if len(tight) < 16 or raw.count(token) != 1:
                continue
            if abs(len(tight) - len(url)) != 1:
                continue
            # Only recover characters visible on the page. A hyphen that
            # actually ended a printed line remains ambiguous, unless this
            # same DOI is independently present in the structured field.
            shorter, longer = sorted((tight, url), key=len)
            i = next((i for i, (x, y) in enumerate(zip(shorter, longer)) if x != y), len(shorter))
            if longer[:i] + longer[i + 1 :] != shorter:
                continue
            if longer == url and longer[i] == "/":
                return token, url
            if longer[i] == "-":
                if (
                    longer == tight
                    and 7 <= i <= len(url) - 6
                    and any(
                        a.endswith(url[max(i - 7, 0) : i]) and b.startswith(url[i : i + 6])
                        for a, b in zip(lines, lines[1:])
                    )
                ):
                    return token, url
                if (
                    longer == url
                    and doi
                    and url.endswith(doi)
                    and url.startswith(("https://doi.org/", "http://doi.org/"))
                ):
                    return token, url
    return None


def _literal(a, group, rec, cache):
    """Restore literal differences that an alphanumeric list alignment cannot see."""
    result = rec.copy()
    edits = []
    printed = " ".join(l.text.strip() for l in group)

    def substitute(left, right):
        if not left or left == right or result["raw"].count(left) != 1:
            return
        result["raw"] = result["raw"].replace(left, right, 1)
        for k in ("authors_raw", "source", "title", "publisher", "container_title", "editor"):
            val = result.get(k)
            if isinstance(val, str) and val.count(left) == 1:
                result[k] = val.replace(left, right, 1)
        edits.append((left, right))

    address = _address(group, result["raw"], result.get("doi"))
    if address:
        substitute(*address)
    # A missing dotted capital or comma in an otherwise identical byline
    # can be obscured by case folding or an alphanumeric comparison.
    date = _DATE.search(printed)
    old_date = _DATE.search(result["raw"])
    if date and old_date and date[0] == old_date[0] and 4 <= date.start() <= 180:
        old = result["raw"][: old_date.start()].rstrip()
        new = printed[: date.start()].rstrip()
        if old != new and new.replace("İ.", "I.") == old:
            substitute(old, new)
            for k in ("authors_raw", "authors"):
                vals = result.get(k)
                if k == "authors" and isinstance(vals, list) and all(isinstance(y, str) for y in vals):
                    result[k] = [
                        new[old.index(y) : old.index(y) + len(y)] if old.count(y) == 1 else y for y in vals
                    ]
                elif isinstance(vals, str) and old.count(vals) == 1:
                    result[k] = new[old.index(vals) : old.index(vals) + len(vals)]
        elif (
            new != old
            and new.count(",") == old.count(",") + 1
            and any(new[: m.start()] + new[m.end() :] == old for m in re.finditer(r"(?<=\.),(?= [A-Z])", new))
        ):
            substitute(old, new)
            v = result.get("authors_raw")
            if isinstance(v, str) and v == old.rstrip("."):
                result["authors_raw"] = new.rstrip(".")
    # Recover space-free OCR strings from their native line. Do not use
    # external spelling, nor expand the title into a neighbouring field.
    title = result.get("title")
    if isinstance(title, str) and len(title) >= 32 and result["raw"].count(title) == 1:
        if " " not in title and re.search(r"[A-Za-z]{20}", title) and len(group) == 1:
            raw = result["raw"]
            guess = _carry_labels(printed, raw)
            if re.sub(r"\s", "", guess) == re.sub(r"\s", "", raw) and title not in guess:
                match = re.search(r"\s*".join(map(re.escape, title)), guess)
                if match and match[0].count(" ") >= 3:
                    substitute(raw, guess)
                    result["title"] = match[0]
        elif title not in printed and (m := re.search(re.escape(title), printed, re.I)):
            if title.casefold() == m[0].casefold() and sum(p != q for p, q in zip(title, m[0])) == 1:
                substitute(title, m[0])
    # Drop a spurious second closing bracket only when the native reading
    # is balanced and the two full strings otherwise agree.
    r = result["raw"]
    if r.count(")") == r.count("(") + 1 and printed.count(")") == printed.count("("):
        if (
            r.count(")),") == 1
            and r.replace(")),", "),").replace("No ", "№ ") == printed
            and r.count("))") == 1
        ):
            substitute("))", ")")
    # A space or a printed wrap inside a word may be removed only with a
    # witness in the same PDF. Never guess the spelling of a compound URL.
    for left, right in zip(group, group[1:]):
        x = re.search(r"(?<![\w/:.-])([а-яёА-ЯЁa-zA-Z]{2,})-{1,2}$", left.text)
        y = re.match(r"([а-яёa-z]{2,})(?![\w/-])", right.text)
        if not x or not y or re.search(r"(?:https?://|doi:)\S*$", left.text, re.I):
            continue
        word = x[1] + y[1]
        if len(word) < 6 or not re.search(
            r"\b" + re.escape(x[1]) + r"-? " + re.escape(y[1]) + r"\b", result["raw"]
        ):
            continue
        if "tokens" not in cache:
            cache["tokens"] = Counter(
                w.casefold()
                for p in range(a.start, a.count + 1)
                for ln in a.rows(p)
                for w in re.findall(r"(?<![\w/-])[а-яёА-ЯЁa-zA-Z]{5,}(?![\w/-])", ln.text)
            )
        witness = word.casefold() in cache["tokens"]
        if not witness and len(word) >= 13 and re.fullmatch(r"[а-яё]+(?:ого|ная)", word, re.I):
            stem = re.sub(r"(?:ого|ая)$", "", word.casefold())
            related = re.compile(
                re.escape(stem) + r"(?:ая|ых|ой|ого|ие|ые|ом|ий|ый|ое|ую|их|им|ому|ими|ым|ыми)"
            )
            witness = any(related.fullmatch(w) for w in cache["tokens"])
        if witness:
            for sign in ("- ", " "):
                substitute(x[1] + sign + y[1], word)
    return result, edits


def apply(a, meta, language):
    if (
        language != "ru"
        or getattr(a, "profile", "") not in ("foresight", "world")
        or getattr(a, "incomplete_source", False)
        or "printed_refcheck" in a.evidence
        or meta.get("protected")
        or meta.get("manual")
        or meta.get("manual_note")
        or {"references", "citation_spans", "footnote_refs"} & set(getattr(a, "protected", ()) or ())
    ):
        return
    refs = meta.get("references") or []
    spans = meta.get("citation_spans") or []
    notes = meta.get("footnote_refs") or []
    if (
        not refs
        or any(not isinstance(r, dict) or reference_overlap._manual(r) for r in [*refs, *spans, *notes])
        or any(not r.get("raw") or not r.get("page") or r.get("style") == "footnote" for r in refs)
        or any(s.get("linked_notes") or s.get("candidate_refs") for s in spans)
        or not reference_overlap._valid(spans, refs)
    ):
        return
    groups = _groups(a, refs)
    if not groups:
        return
    order = _map(refs, groups)
    if not order:
        return
    moves = {i: j for j, i in enumerate(order)}
    cache = {}
    proof = []
    final = []
    warning = []
    for j, i in enumerate(order):
        old = refs[i]
        g = groups[j]
        printed = _written(g, old["raw"])
        row = old.copy()
        cites = [
            s.get("citation_text", "")
            for s in spans
            if any(k["index"] == i for k in s.get("linked_refs") or [])
        ]
        if old.get("source_review"):
            if i != j:
                return
            final.append(old)
            continue
        changed = _shape(printed) != _shape(old["raw"])
        url_text, url_evidence = _whole_url(a, g, printed if changed else old["raw"], cache)
        doi = _printed_doi(g)
        year = _printed_year(printed, old, cites) if a.profile == "foresight" else None
        prior_doi = str(old.get("doi") or "").lower()
        corrected = doi and doi.lower() != prior_doi
        if (
            corrected
            and prior_doi
            and doi.lower().replace("-", "") == prior_doi.replace("-", "")
            and any(l.text.endswith("-") for l in g[:-1])
        ):
            # A hyphen at a wrap may be discretionary. Keep the existing
            # complete reading when this is the sole difference.
            corrected = False
        if corrected:
            row["doi"] = doi
        literal, edits = _literal(a, g, row, cache) if not (changed or url_evidence) else (row, [])
        if changed or year or corrected or i != j or url_evidence or edits:
            if not _supported(a, g, cache):
                if i != j:
                    return
                final.append(old)
                continue
            actions = []
            if edits:
                row = literal
                actions.append("restore_print")
            if changed:
                prefix = _shape(printed).endswith(_shape(old["raw"])) and len(printed) > len(old["raw"]) + 20
                _fields(a, row, g, _carry_labels(printed, old["raw"]), prefix)
                actions.append("restore_start" if prefix else "restore_print")
                if prefix and cites:
                    warning.append(dict(page=g[0].page, page_end=g[-1].page, index=j, citations=cites))
            if corrected:
                actions.append("doi")
            if url_evidence:
                row["raw"] = _carry_labels(url_text, old["raw"])
                actions.append("url_hyphen")
            if year:
                row["year"] = year[0]
                row["year_evidence"] = dict(rule=_RULE, printed=year[1], page=g[0].page)
                actions.append("year")
            if i != j:
                actions.append("order")
            proof.append(
                dict(
                    index=j,
                    prior=i,
                    page=g[0].page,
                    page_end=g[-1].page,
                    actions=actions,
                    y=g[0].y,
                    lines=[l.text for l in g],
                    url_evidence=url_evidence,
                    **({"literal_edits": edits} if edits else {}),
                )
            )
        final.append(row)
    if not proof or final == refs:
        return
    linked = []
    for span in spans:
        links = []
        for link in span.get("linked_refs") or []:
            dest = moves[link["index"]]
            links.append({**link, **reference_overlap._target(final[dest], dest)})
        linked.append(dict(span, linked_refs=links) if links else span)
    if not reference_overlap._valid(linked, final):
        return
    a.evidence["printed_refcheck"] = dict(
        rule=_RULE,
        items=proof,
        old_to_new=[moves[i] for i in range(len(refs))],
        previous={str(i): refs[i] for i in range(len(refs)) if final[moves[i]] != refs[i]},
        old_citations={str(i): span for i, span in enumerate(spans) if span != linked[i]},
        review=warning,
    )
    meta["references"] = final
    a.changes["references"] = _RULE
    if linked != spans:
        meta["citation_spans"] = linked
        a.changes["citation_spans"] = _RULE
    if warning:
        w = warning[0]
        msg = (
            f"第 {w['page']} 至 {w['page_end']} 页书目恢复了跨页条目的作者与标题。"
            f"原有 {len(w['citations'])} 处正文引文仍保留原关联，署名与引用形式不同，待核对。"
        )
        a.flags[_UNSURE] = " ".join(t for t in (a.flags.get(_UNSURE), msg) if t)
