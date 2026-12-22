"""Local recovery experiment. Only the current workbench's in-memory index is permitted."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .candidates.core import norm, seq

RIGHTS = re.compile(r"^(?:ⓒ|©|\([cC]\))\s*([A-Z][a-zA-Z'-]+(?:[ ,&-]+[A-Za-z'-]+){1,11})[. ]*$")
PUB = re.compile(
    r"\b(?:studies|journal|review|quarterly|bulletin|transactions|research|letters|annals)\b", re.I
)
ORG = re.compile(
    r"\b(?:office|university|association|council|committee|academ[yie]+|institute|school|press|organization|corporation|publisher|publishing|foundation|limited|inc|department|center|ministry)\b",
    re.I,
)
DOI = re.compile(r"(?i)\b10\.\d{4,9}\s*/\s*([a-z]{2,9})[.\-_/\d]")
HEAD = re.compile(r"(?i)^[\s#*<\[(（〈《【]*abstract[\s*>\])）〉》】:.]*")
DATE = re.compile(
    r"^(?P<byline>[A-Za-zÀ-ž., \-·⋅∙․ㆍ'’•&]{4,155}?)\s*[.]\s*(?P<date>(?:19|20)\d{2}[.,]\s*\d{1,2}[.,]\s*\d{1,2}[.])\s*"
)
SERIAL = re.compile(r"(?<!\d)(\d{1,4})(?:\s*\(\d+\))?\s*,\s*(\d{1,5})\s*[~‐‑–—−-]\s*(\d{1,5})[.]")
SEP = re.compile(r"\s*[·⋅∙ㆍ•〮ž‧]\s*")
PERSON = re.compile(
    r"[A-Z][a-zA-Z]+(?:[-'][A-Za-z]+)*(?:,\s*|\s+)[A-Za-z][a-zA-Z'-]+(?:\s+[A-Z][A-Za-z'-]+)?"
)
BY_CITE = re.compile(r"[A-Z][A-Za-z'-]+,\s*[a-zA-Z]+(?:[ -][A-Za-z]+){0,2}")
SERIES = re.compile(
    r"(?<![a-zA-Z])(?:[A-Z][a-zA-Z&’-]*(?:-[a-zA-Z]+)?(?:,?\s+|$)|of\s+|and\s+|the\s+|for\s+|in\s+|&\s+){2,18}$"
)
BOILER = re.compile(
    r"\b(?:DOI|research article|copyright|ISSN|Abstract|the purpose|this study|the author|received|corresponding)\b",
    re.I,
)


def clean(text):
    return " ".join(text.replace("\u00ad", "").split())


@dataclass
class Offer:
    field: str
    value: object
    method: str
    witnesses: list


def get_votes(ix, b):
    return [*ix.peers(b)]


def locate(ix, p, value, which=None):
    needles = [norm(s) for s in seq(value)]
    if not all(needles):
        return []
    matches = []
    for b in ix.by_page.get(p, ()):
        if which is not None and b.uid != which:
            continue
        for source in ix.peers(b):
            if all(v in source.key for v in needles):
                matches.append(source.find(value) if isinstance(value, str) else source.span())
    return matches


def native(ix, p, parts):
    pieces = [norm(s) for s in seq(parts)]
    if not all(pieces):
        return []
    ns = ix.rows.get(p, ())
    letters = "".join(s.key for s in ns)
    # Sidebars can alternate with the main column in the PDF text layer.
    wrapped = []
    for s in pieces:
        if s in letters:
            continue
        pair = next(
            (
                (left, right)
                for i, left in enumerate(ns)
                for right in ns[i + 1 : i + 7]
                if abs(left.box[0] - right.box[0]) < 0.015
                and 0.002 < right.y - left.y < 0.037
                and s not in left.key
                and s not in right.key
                and s in left.key + right.key
            ),
            None,
        )
        if not pair:
            return []
        wrapped.extend(r.span() for r in pair)
    bounds = [(letters.find(v), letters.find(v) + len(v)) for v in pieces if v in letters]
    start = 0
    spans = []
    for r in ns:
        end = start + len(r.key)
        if r.key and any(start < right and left < end for left, right in bounds):
            spans.append(r.span())
        start = end
    return (wrapped + spans)[:6]


def from_footer(ix):
    # A copyright line by itself identifies a rightsholder at most.
    for row in ix.rows.get(1, ()):
        if row.y < 0.81 or len(row.text) > 110:
            continue
        m = RIGHTS.fullmatch(row.text.strip())
        if not m:
            continue
        text = clean(m[1])
        if not PUB.search(text) or ORG.search(text) or BOILER.search(text):
            continue
        code = "".join(
            w[0].lower()
            for w in re.findall(r"[A-Za-z]+", text)
            if w.lower() not in {"and", "of", "the", "for", "in"}
        )
        if len(code) < 2:
            continue
        prefix = {v.lower() for line in ix.rows.get(1, ()) if line.y < 0.38 for v in DOI.findall(line.text)}
        prefix.update(
            v.lower() for b in ix.by_page.get(1, ()) if b.y < 0.38 for v in DOI.findall(b.text[:420])
        )
        if prefix != {code}:
            continue
        matches = locate(ix, 1, text)
        if matches:
            yield Offer(
                "JOURNAL_EN", text, "footer_with_serial_code", [matches[0], row.find(text), *matches[1:3]]
            )


def from_parallel(ix, base):
    if not base.get("JOURNAL"):
        return
    ko = norm(base["JOURNAL"])
    if len(ko) < 3:
        return
    for b in ix.by_page.get(1, ()):
        if b.y > 0.31 or not re.search("[가-힣]", b.text) or not PUB.search(b.text):
            continue
        support = {}
        for reading in ix.peers(b):
            text = clean(reading.text)
            if not (
                ko in reading.key
                and re.search(r"제\s*\d+\s*[집권호]", text)
                and re.search(r"(?:19|20)\d{2}\s*년", text)
            ):
                continue
            item = re.search(r"[가-힣]\s*([A-Z][A-Za-z, &’'-]{12,120})\s*제\s*\d+", text)
            if not item:
                continue
            v = clean(item[1])
            if not PUB.search(v) or ORG.search(v) or not SERIES.search(v) or BOILER.search(v):
                continue
            support.setdefault(norm(v), []).append((v, reading.find(v)))
        if len(support) != 1:
            continue
        signals = next(iter(support.values()))
        if len(signals) < 2:
            continue
        value = max((v for v, _ in signals), key=lambda v: v.count(" "))
        pages = native(ix, 1, value)
        if pages:
            yield Offer("JOURNAL_EN", value, "parallel_dated_masthead", [s for _, s in signals] + pages[:3])


def first_citation(ix, pg):
    blocks = ix.by_page.get(pg, ())
    for j, b in enumerate(blocks):
        if not re.search(r"(?:19|20)\d{2}\s*[.]", b.text[:195]):
            continue
        if not (
            HEAD.match(b.text) or (j and HEAD.match(blocks[j - 1].text) and len(blocks[j - 1].text) < 48)
        ):
            continue
        for source in [b, *get_votes(ix, b)]:
            text = clean(HEAD.sub("", source.text[:840]))
            match = DATE.match(text)
            if not match:
                continue
            authors = SEP.split(match["byline"].strip())
            if not 1 <= len(authors) <= 9 or not all(BY_CITE.fullmatch(x) for x in authors):
                continue
            first = text[match.end() :].strip()
            blocks_title = [(pg, b, first)]
            if not SERIAL.search(first) and len(first) < 215 and pg == 1:
                nextpage = ix.by_page.get(2, ())
                section = next(
                    (
                        z
                        for z in nextpage
                        if z.y < 0.33
                        and z.role not in ("Page-header", "Page-number", "Page-footer")
                        and re.match("[A-Za-z]", z.text.strip())
                        and len(z.text) > 30
                    ),
                    None,
                )
                if section:
                    blocks_title.append((2, section, clean(section.text[:730])))
            yield b, authors, blocks_title


def read_citation(ix, base, want):
    for pg in (1, 2):
        for b, authors, blocks in first_citation(ix, pg):
            if "AUTHOR_EN" in want:
                supporters = locate(ix, pg, authors, b.uid)
                witnesses = native(ix, pg, authors)
                if witnesses and supporters:
                    yield Offer("AUTHOR_EN", authors, "dated_byline", supporters[:3] + witnesses[:3])
            text = clean(" ".join(item[2] for item in blocks))
            cite = SERIAL.search(text)
            if not cite or cite.start() > 580 or not 0 < int(cite[2]) <= int(cite[3]):
                continue
            folios = re.findall(r"\d+", str(base["PAGES"] or ""))
            if folios != list(cite.groups()[1:]):
                continue
            if cite[1] not in {str(base["VOLUME"]), str(base["ISSUE"])}:
                continue
            before = text[: cite.start()].rstrip()
            if ". " not in before:
                continue
            heading, journal = before.rsplit(". ", 1)
            if (
                not 6 < len(journal) < 112
                or not PUB.search(journal)
                or BOILER.search(journal)
                or not SERIES.fullmatch(journal)
                or len(heading) < 10
            ):
                continue
            jp, jb, _ = blocks[-1]
            hits = locate(ix, jp, journal, jb.uid)
            paper = native(ix, jp, journal)
            if not paper or not hits:
                continue
            if "JOURNAL_EN" in want:
                yield Offer("JOURNAL_EN", journal, "self_citation_with_folios", hits[:3] + paper[:3])
            if "TITLE_EN" not in want:
                continue
            # A roman, unbolded line between the title and serial can label an additional subject.
            if ". " in heading:
                lead, trail = heading.rsplit(". ", 1)
                regular = [
                    r for r in ix.rows.get(jp, ()) if norm(trail) in r.key and "bold" not in r.font.lower()
                ]
                emphasized = [
                    r
                    for r in ix.rows.get(jp, ())
                    if r.key.endswith(norm(lead)[-12:]) and "bold" in r.font.lower()
                ]
                if (
                    regular
                    and emphasized
                    and len(trail.split()) <= 5
                    and len(lead) > 24
                    and any(0 < y.y - x.y < 0.05 for x in emphasized for y in regular)
                ):
                    heading = lead
                else:
                    continue
            if len(heading) > 400 or not re.fullmatch(r"[A-Z][^가-힣]{11,399}", heading):
                continue
            pieces = (
                [(jp, jb, heading)]
                if len(blocks) == 1 or not blocks[0][2]
                else [blocks[0], (jp, jb, heading[len(blocks[0][2]) :].strip())]
            )
            evidence = []
            for p, bb, v in pieces:
                ocr = locate(ix, p, v, bb.uid)
                ink = native(ix, p, v)
                if not ink or not ocr:
                    break
                evidence.extend([ocr[0], ink[0], *ocr[1:3]])
            else:
                yield Offer("TITLE_EN", heading, "dated_title", evidence)


def name_line(raw):
    """Parse one visual byline without accepting prose or institutional lines."""
    line = re.sub(r"<sup>[^<]{1,20}</sup>|\$\s*\^\s*\{[^}]*\}\s*\$", " · ", raw)
    line = clean(line)
    if len(line) > 400 or "@" in line or "://" in line or "�" in line and not re.search(r"\d\)", line):
        return []
    line = re.sub(r"^[^a-zA-Z\n]*[가-힣][^a-zA-Z\n]{0,35}(?=[A-Z])", "", line)
    if re.search(r"[가-힣]|(?:^|[ (])(?:Ven[.]|Dr[.]|Prof[.])", line):
        return []
    line = re.sub(r"\s*\([^()]{1,80}\)\s*,?", " · ", line)
    line = re.sub(r"(?<=[A-Za-z])[\d¹²³⁴⁵⁶⁷⁸⁹⁰*†)]+(?:\s*ID\b)?(?:\s*[-]\d+\*?©)?", "", line)
    line = re.sub(r"\s*(?:[·⋅∙ㆍ•〮ž‧�]\s*)+", " · ", line)
    line = re.sub(r"(?:·\s*,|,\s*·)", ",", line).strip("\t ,·")
    if not line or ORG.search(line) or PUB.search(line) or BOILER.search(line):
        return []
    parts = SEP.split(line)
    if len(parts) == 1 and line.count(",") >= 1 and all(" " in x.strip() for x in line.split(",")):
        parts = [x.strip() for x in line.split(",")]
    if (
        len(parts) == 1
        and line.count(",") == 0
        and "(" not in raw
        and not re.search(r"[가-힣]", raw)
        and not re.search(r"[*†¹²³0-9]", raw)
    ):
        return []
    # A middle dot inside a given name can precede a surname.
    if (
        len(parts) == 2
        and len(parts[0]) <= 3
        and " " not in parts[0]
        and re.fullmatch(r"[A-Z][a-z]+ [A-Z][a-z]+", parts[1])
    ):
        parts = ["·".join(parts)]
    if not all(re.fullmatch(r"[A-Z][A-Za-z'.·-]*(?:,?\s+(?:[A-Za-z'-]+|[A-Z][.])){1,2}", n) for n in parts):
        return []
    if any(
        re.search(
            r"\b(?:This|That|The|By|How|What|And|For|From|Using|Study|Result|Department|Graduate|Authors?)\b",
            n,
            re.I,
        )
        for n in parts
    ):
        return []
    return parts


def paired_columns(ix, base):
    """A bilingual name pair printed separately above each affiliation, in reading order."""
    title = norm(base.get("TITLE_EN"))
    if len(title) < 18:
        return
    rows = ix.rows.get(1, ())
    heads = [
        r
        for r in rows
        if r.y < 0.47 and len(r.key) > 9 and (title.startswith(r.key) or r.key.startswith(title[:20]))
    ]
    if not heads:
        return
    start = min(r.y for r in heads)
    pairs = []
    for r in rows:
        if not start < r.y < min(start + 0.27, 0.57):
            continue
        match = re.fullmatch(
            r"([가-힣]{2,5})[†\d*]*\s*,\s*([A-Z][a-zA-Z'-]+(?:\s+[A-Z][a-zA-Z'-]+){1,2})", clean(r.text)
        )
        if not match:
            continue
        value = match[2]
        if ORG.search(value) or BOILER.search(value):
            return
        hits = locate(ix, 1, [match[1], value])
        if not hits:
            return
        pairs.append((r, value, hits[0]))
    if not 2 <= len(pairs) <= 14:
        return
    pairs.sort(key=lambda z: (round(z[0].y, 2), z[0].box[0]))
    if not any(
        abs(a[0].y - b[0].y) < 0.008 and b[0].box[0] - a[0].box[0] > 0.14 for a, b in zip(pairs, pairs[1:])
    ):
        return
    if len({norm(s) for _, s, _ in pairs}) != len(pairs):
        return
    yield Offer(
        "AUTHOR_EN",
        [z[1] for z in pairs],
        "bilingual_columns",
        [z[2] for z in pairs] + [z[0].span() for z in pairs[:3]],
    )


def rank_styled(raw):
    """Preserve religious names and parenthetical personal aliases as printed."""
    if not re.search(r"\bVen[.]\s", raw) or len(raw) > 520:
        return []
    parts = SEP.split(re.sub(r"\s*\n\s*", " · ", re.sub(r",\s*\n", ", ", raw.strip())))
    if not 2 <= len(parts) <= 16:
        return []
    if not all(
        PERSON.fullmatch(n)
        or re.fullmatch(r"Ven[.]\s+[A-Z][a-zA-Z-]+\s+\([A-Z][a-zA-Z-]+,\s+[A-Za-z-]+\)", n)
        for n in parts
    ):
        return []
    if any(ORG.search(n) or PUB.search(n) or BOILER.search(n) for n in parts):
        return []
    return parts


def aligned_row(ix, b, parts):
    """If the OCR splits a horizontal byline around the affiliation text, recover the physical row."""
    if len(parts) != 1:
        return parts
    for row in ix.rows.get(b.page, ()):
        if abs(row.y - b.y) > 0.025 or not row.key.startswith(norm(parts[0])):
            continue
        names = re.split(r"\s{3,}", row.text.strip())
        if not 2 <= len(names) <= 12:
            continue
        groups = [name_line(x) for x in names]
        if not all(len(v) == 1 for v in groups):
            continue
        if norm(groups[0][0]) == norm(parts[0]):
            return [v[0] for v in groups]
    return parts


def parse_block(raw, tail):
    if not tail and "Ven." in raw:
        return rank_styled(raw)
    lines = re.sub(r",\s*\n\s*(?=[A-Z])", ", ", raw.strip()).splitlines()
    if not lines:
        return []
    if tail:
        lines = lines[-1:]
    if (
        not tail
        and len(lines) > 1
        and re.search("[가-힣]", lines[0])
        and not re.search("[a-zA-Z]{2}", lines[0])
    ):
        lines = lines[1:]
    result = []
    for j, line in enumerate(lines[:12]):
        paired = (
            j + 1 < len(lines)
            and re.fullmatch(r"\([^()]{4,90}\)", lines[j + 1].strip())
            and ORG.search(lines[j + 1])
        )
        parsed = name_line(line + " " + lines[j + 1] if paired else line)
        if not parsed:
            if j and line.strip().startswith("(") and line.strip().endswith(")"):
                continue
            if (
                j
                and re.search(
                    r"(?:Ven[.]|[A-Z]\w+, [A-Z].*?[·⋅∙]|[A-Z][a-z]+[ ,]+[A-Z][a-z-]+[*†]?\s*\()", line
                )
                and len(line) < 220
            ):
                return []
            break
        result.extend(parsed)
    return result


def same_block_names(ix, b, tail):
    groups = {}
    for source in [b, *get_votes(ix, b)]:
        parts = aligned_row(ix, b, parse_block(source.text, tail))
        if not 1 <= len(parts) <= 16 or len(parts) != len({norm(v) for v in parts}):
            continue
        spans = locate(ix, b.page, parts, b.uid)
        witnesses = native(ix, b.page, parts)
        if spans and witnesses:
            groups.setdefault(tuple(norm(v) for v in parts), (parts, spans, witnesses))
    if not groups:
        return None
    picks = sorted(groups, key=len, reverse=True)
    if all(
        picks[0][: len(k)] == k
        or (
            len(k) >= 2
            and k[:-1] == picks[0][: len(k) - 1]
            and len(k) < len(picks[0])
            and picks[0][len(k) - 1].startswith(k[-1])
        )
        for k in picks
    ):
        return groups[picks[0]]
    return None


def title_adjacent(ix, base):
    title = norm(base.get("TITLE_EN"))
    if not title or not 18 <= len(title) <= 350:
        return
    for p in sorted(ix.by_page):
        if p > 2 and p < ix.n - 5:
            continue
        blocks = ix.by_page[p]
        for i, b in enumerate(blocks):
            if b.y > 0.66 or b.role in ("Page-footer", "Page-header", "Table", "Caption"):
                continue
            prev = blocks[i - 1] if i else None
            ta = prev and (title[:26] in prev.key or title[-24:] in prev.key) and b.y - prev.box[3] < 0.14
            tb = title[:26] in b.key and b.role in ("Section-header", "Title")
            # OCR may combine the title, several bilingual columns and job descriptions.
            if (
                ta
                and prev
                and title[:26] in prev.key
                and re.search(r"[가-힣]{2,5}[*†0-9]*,\s*[A-Z][a-z]+", prev.text)
            ):
                continue
            if not (ta or tb):
                continue
            if not re.search("[A-Za-z]", b.text[:400]):
                continue
            if p == 1:
                # Require an independent Korean name line beside the secondary English byline.
                parallel = any(
                    re.search(r"[가-힣]{2,5}\s*(?:[·*†¹²³1]|<sup>|\$|[A-Z])", s.text[:130])
                    for block in blocks[max(i - 2, 0) : i + 3]
                    for s in [block, *ix.peers(block)]
                    if abs(block.y - b.y) < 0.19
                    and (
                        block.y >= b.y - 0.005
                        or block.role == "Text"
                        and re.search(
                            r"[가-힣]{2,5}[·ㆍ⋅∙¹²³]|[가-힣]{2,5}\s*[·ㆍ⋅∙]\s*[가-힣]{2,5}", s.text[:160]
                        )
                    )
                )
                if not parallel or re.search("제[0-9]+저자|교신저자|참여저자", b.text):
                    continue
            elif base["AUTHOR"] and not re.search(r"[가-힣一-龥]", "".join(base["AUTHOR"])):
                continue
            result = same_block_names(ix, b, tb)
            if not result:
                continue
            pieces, hits, wit = result
            for following in blocks[i + 1 : i + 4]:
                if (
                    following.y - b.box[3] > 0.09
                    or len(following.text) > 275
                    or following.role in ("Caption", "Table", "Page-header", "Page-footer")
                ):
                    break
                if any(re.search(r"[가-힣]", s.text[:80]) for s in [following, *ix.peers(following)]):
                    break
                extra = same_block_names(ix, following, False)
                if not extra:
                    break
                pieces.extend(extra[0])
                hits.extend(extra[1])
                wit.extend(extra[2])
            if any(norm(v) in title for v in pieces):
                continue
            if len(set(norm(v) for v in pieces)) != len(pieces):
                continue
            if len(pieces) == 1 and re.search(r"\b(?:School|University|Campus|College)\b", pieces[0], re.I):
                continue
            yield Offer("AUTHOR_EN", pieces, "title_neighbor_names", hits[:5] + wit[:3])


def paired_affiliations(ix, base):
    people = base.get("AUTHOR") or []
    if not 2 <= len(people) <= 12 or not all(re.fullmatch("[가-힣]{2,5}", x) for x in people):
        return
    for b in ix.by_page.get(1, ()):
        if b.y > 0.56 or not all(norm(x) in b.key for x in people):
            continue
        for src in ix.peers(b):
            text = clean(src.text)
            m = re.fullmatch(r"(.{4,90}?)\s*\(([^()]{5,125})\)", text)
            if not m or norm(m[1]) != norm(" ".join(people)):
                continue
            units = SEP.split(m[2])
            if len(units) != len(people) or len(set(units)) != len(units):
                continue
            if not all(
                re.fullmatch(r"(?:[가-힣]{1,14}(?:대|대학교|연구원|연구소)|[A-Z]{3,10})", x) for x in units
            ):
                continue
            if not any(re.search("[가-힣]", x) for x in units):
                continue
            printed = native(ix, 1, units)
            spans = locate(ix, 1, units, b.uid)
            if printed and len(spans) >= 2:
                yield Offer("AFFILIATION", units, "parallel_institutions", spans[:3] + printed[:3])


def proposals(ix, base, want):
    if "AFFILIATION" in want:
        yield from paired_affiliations(ix, base)
    if "JOURNAL_EN" in want:
        yield from from_footer(ix)
        yield from from_parallel(ix, base)
    if want & {"JOURNAL_EN", "TITLE_EN", "AUTHOR_EN"}:
        yield from read_citation(ix, base, want)
    if "AUTHOR_EN" in want:
        grid = list(paired_columns(ix, base))
        if grid:
            yield from grid
        else:
            yield from title_adjacent(ix, base)


TARGETS = ("JOURNAL_EN", "TITLE_EN", "AUTHOR_EN", "AFFILIATION")


def recover(ix, bundle):
    if bundle.info["upstream_abstain"] or bundle.info["missing"]:
        return {}
    want = {f for f in TARGETS if not bundle.original[f] and not bundle.groups[f].choices}
    if not want:
        return {}
    found = {}
    for item in proposals(ix, bundle.original, want):
        if item.field not in want:
            continue
        sig = tuple(norm(s) for s in seq(item.value))
        options = found.setdefault(item.field, {})
        options.setdefault(sig, item)
    return {f: next(iter(v.values())) for f, v in found.items() if len(v) == 1}


def augment(ix, bundle, found):
    for field, option in found.items():
        group = bundle.groups[field]
        assert not group.choices and not bundle.original[field]
        assert option.witnesses
        c = group.offer(option.value, option.method, 75, option.witnesses)
        assert c is not None
        ix.physical(group)
        group.finish(ix.n)
