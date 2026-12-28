"""Cross-check French publication fields against marks in the actual issue.

This runs after the article has been delimited. Never infer an unprinted
first folio from the number of PDF sheets or from a run of numbers alone.
Preserve explicit conflicts and the location of the previous source.
"""

from __future__ import annotations

from collections import defaultdict
import re

from layoutx.latin.affiliations import fold
from layoutx.latin.portuguese import _roman


_RULE = "fr_publication_"
_MONTH = r"(?:janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre)"
_FRACTION = re.compile(r"^(?:(?:.{15,175} [-–] )?(?:Page\s+)?(\d{1,3})\s*(?:/|de)\s*(\d{1,3}))$", re.I)


def _value(meta, field):
    v = meta.get(field)
    return v.get("value") if isinstance(v, dict) else v


def _text(rows):
    return " ".join(l.text for l in rows)


def _loc(a, line):
    return dict(a.location(line), quote=line.text[:320])


def _old(a, meta, key):
    old = a.evidence.get(key) or meta.get(key) or {}
    return dict(
        value=_value(meta, key),
        **{k: old[k] for k in ("page", "box", "uid", "quote", "rule") if k in old},
    )


def _record(a, meta, key, value, lines, kind, *, review=None, more=None):
    rule = _RULE + kind
    source = _old(a, meta, key)
    if str(source.get("rule", "")).startswith(_RULE):
        return
    if value:
        a.set(meta, key, value, lines, rule)
    else:
        a.clear(meta, key, rule)
        a.absences.pop(key, None)
        a.evidence[key] = dict(_loc(a, lines[0]), rule=rule)
    a.changes[key] = rule
    proof = a.evidence[key]
    proof["corroboration"] = [_loc(a, l) for l in lines]
    if source["value"] is not None:
        proof["prior"] = source
    if more:
        proof.update(more)
    if review:
        a.flags[key] = review


def _pending(a, meta, key, lines, reason):
    if key in a.flags:
        return
    rule = _RULE + "disputed_single_folio"
    src = _old(a, meta, key)
    a.flags[key] = reason
    a.evidence[key] = dict(src, rule=rule, prior=src, corroboration=[_loc(a, l) for l in lines])
    a.changes[key] = rule
    if isinstance(meta.get(key), dict):
        meta[key]["confidence"] = dict(level="low", source=rule)


def _cover(a):
    rows = a.rows(1)
    mark = next((i for i, l in enumerate(rows) if re.search(r"(?i)to cite this version\s*:", l.text)), None)
    return rows[mark + 1 :] if mark is not None else []


def _self_title(meta, lines):
    title = fold(_value(meta, "title") or "")
    return len(title) >= 18 and title[:40] in fold(_text(lines))


def _publisher_volume(a, meta, first, end, cover):
    """A calendar year can double as a volume. Require publisher PRISM,
    the printed journal and serial, the same DOI, page interval and year.
    """
    if "volume" not in a.absences or not getattr(a, "source_pdf", None):
        return
    year, issue, pages = (str(_value(meta, k) or "") for k in ("year", "issue", "pages"))
    cite = _text(cover)
    if (
        not all((year, issue, pages))
        or not issue.isdigit()
        or not re.search(rf"\b{year},\s*{year}\s*\({issue}\),\s*pp?\.\s*{re.escape(pages)}\b", cite)
    ):
        return
    import fitz

    try:
        with fitz.open(a.source_pdf) as doc:
            xml = doc.get_xml_metadata() or ""
    except (OSError, ValueError, RuntimeError):
        return

    def prism(k):
        values = set(re.findall(rf"<prism:{k}>\s*([^<>]{{1,190}}?)\s*</prism:{k}>", xml))
        return next(iter(values)) if len(values) == 1 else ""

    doi = prism("doi")
    if (
        (prism("volume"), prism("number"), prism("pageRange")) != (year, issue, pages)
        or year not in prism("coverDisplayDate")
        or not doi.startswith("10.")
        or doi.casefold() not in cite.casefold()
    ):
        return
    journal = fold(_value(meta, "journal") or "")
    heads = []
    for p in (first, end):
        for l in a.rows(p):
            if (
                len(journal) >= 8
                and journal in fold(l.text)
                and year in l.text
                and re.search(rf"(?i)\bn[°º]\s*{issue}\b", l.text)
            ):
                heads.append(l)
                break
    if len({l.page for l in heads}) == 2:
        label = next((l for l in cover if f"({issue})" in l.text), cover[-1])
        _record(
            a,
            meta,
            "volume",
            int(year),
            [label, *heads],
            "prism_annual_volume",
            more={"prism": dict(volume=year, number=issue, pageRange=pages, doi=doi)},
        )


def _publisher_link(a, meta, first):
    """A direct publisher download printed with the citation and the journal
    index is admissible. General links, DOI suffixes and cited URLs are not.
    """
    if "issue" not in a.absences:
        return
    journal = fold(_value(meta, "journal") or "")
    volume, year, pages = (str(_value(meta, k) or "") for k in ("volume", "year", "pages"))
    rows = a.rows(first)
    if len(journal) < 8 or not volume.isdigit() or not re.fullmatch(r"\d+-\d+", pages):
        return
    intro = next(
        (
            l
            for l in rows
            if f"{journal}volume{volume}{year}pages" in fold(l.text)
            and "a".join(pages.split("-")) in fold(l.text)
        ),
        None,
    )
    if not intro or not _self_title(meta, rows):
        return
    for j, l in enumerate(rows):
        if fold(l.text) != "commenttelechargercetarticle":
            continue
        if not any(fold(x.text) == "commentcitercetarticle" for x in rows[max(0, j - 7) : j]):
            continue
        if not any(
            journal in fold(x.text) and pages in x.text.replace("–", "-") for x in rows[max(0, j - 4) : j]
        ):
            continue
        path = "".join(x.text.strip() for x in rows[j + 1 : j + 3])
        m = re.fullmatch(
            rf"https?://([\w.-]+/[\w./-]+/revue-([\w-]+)/)volume-{volume}-numero-(\d{{1,3}})/?", path, re.I
        )
        if not m or fold(m[2]) != journal:
            continue
        # Check issuer and journal slug against the separate link to all
        # articles in that same journal, printed immediately below.
        rest = "".join(t.text for t in rows[j + 3 : j + 10])
        if m[1] not in rest or "touslesarticles" not in fold(rest):
            continue
        _record(
            a,
            meta,
            "issue",
            int(m[3]),
            [*rows[j : j + 3], intro],
            "publisher_download",
            more={"publisher_link": path},
        )
        return


def _margin_groups(a, first, end):
    # Keep only marginal serial lines. Regular page references and form
    # numbers in the body cannot qualify as running publication information.
    groups = defaultdict(list)
    for p in range(first, end + 1):
        h = a.pages[p - 1]["h"]
        seen = set()
        for l in a.rows(p):
            if l.y > 0.14 * h and l.bottom < 0.86 * h:
                continue
            s = l.text.strip().replace("–", "-").replace("—", "-")
            if 6 <= len(s) <= 155 and s not in seen and re.search(r"\d", s):
                groups[s].append(l)
                seen.add(s)
    return groups


def _header_matches(meta, abbr):
    long = re.findall(r"[^\W\d_]{4,}", _value(meta, "journal") or "")
    short = re.findall(r"[^\W\d_]{3,}", abbr)
    return len(short) >= 2 and all(any(fold(t).startswith(fold(s)) for t in long) for s in short)


def _serials(a, meta, first, end, cover):
    if not cover or end - first < 1 or {"year", "volume", "issue"}.intersection(a.flags):
        return
    journal = fold(_value(meta, "journal") or "")
    year, vol, issue, pages = (str(_value(meta, k) or "") for k in ("year", "volume", "issue", "pages"))
    if not journal or not year or not pages:
        return
    intro = a.rows(first)
    opening = _text(intro)
    cite = _text(cover)
    repeated = _margin_groups(a, first, end)
    for s, group in repeated.items():
        if len(group) < 2:
            continue
        one, last = group[0], group[-1]
        pair = [one, last]
        where = f"PDF 第 {one.page}、{last.page} 页"
        if (
            not vol
            and issue
            and "volume" in a.absences
            and len(group) >= 3
            and one.page == first
            and last.page == end
        ):
            m = re.fullmatch(r"(.{4,70}) \((\d{4})\) (\d{1,3}):(\d+-\d+)", s)
            if (
                m
                and m[2] == year
                and m[4] == pages
                and pages in cite
                and _header_matches(meta, m[1])
                and m[3] != issue
            ):
                _record(a, meta, "volume", int(m[3]), pair, "repeated_abbreviated_volume")
                return
        if not vol and issue and "issue" not in a.flags:
            m = re.fullmatch(rf"(?i){_MONTH}\s+{year}\s*-\s*n[°º]\s*(\d+)", s)
            if m and int(m[1]) > 0 and issue.isdigit() and int(m[1]) != int(issue):
                label = next((l for l in intro if re.fullmatch(rf"(?i)n[°º]\s*{m[1]}", l.text)), None)
                if (
                    label
                    and journal in fold(opening)
                    and _self_title(meta, intro)
                    and all(any(fold(l.text) == journal for l in a.rows(h.page)) for h in pair)
                ):
                    _record(
                        a,
                        meta,
                        "issue",
                        int(m[1]),
                        [label, *pair],
                        "repeated_issue",
                        review=f"PDF 第 {first} 页刊头及第 {one.page}、{last.page} 页均标第 {m[1]} 期，"
                        f"与第 1 页存档题录第 {issue} 期不同，按原刊著录，需核对。",
                    )
                    return
        if vol and not issue and "year" not in a.flags:
            m = re.fullmatch(r"(?i)(.{4,75}?),\s*vol\.\s*(\d{1,3})\s*\((\d{4})\)", s)
            if (
                m
                and fold(m[1]) == journal
                and m[2] == vol
                and m[3] != year
                and len(group) >= 3
                and _self_title(meta, intro)
                and re.fullmatch(r"\d+-\d+", pages)
                and any(l.text == pages.split("-")[0] for l in intro)
                and any(l.text == pages.split("-")[1] for l in a.rows(end))
            ):
                _record(
                    a,
                    meta,
                    "year",
                    int(m[3]),
                    pair,
                    "repeated_year",
                    review=f"{where}卷 {vol} 刊头标注 {m[3]}，第 1 页存档出版年为 {year}。"
                    "按原刊著录，需核对出版年与卷年。",
                )
                return
        if not (vol and issue):
            continue
        label = re.fullmatch(rf"(?i)(.+?)\s+n[°º]\s*(\d+)\s*\[\s*({_MONTH})\s+(\d{{4}})\s*\]", s)
        if (
            label
            and fold(label[1]) == journal
            and label[2] == vol
            and fold(label[3]) == fold(issue)
            and label[4] == year
            and len(group) >= 3
        ):
            _record(a, meta, "issue", int(vol), pair, "issue_with_month")
            a.absent(
                meta,
                "volume",
                f"{where}均为第 {vol} 期，括号里是月份 {label[3]}，原刊未另列卷号。",
                "fr_no_serial",
                [one.page, last.page],
            )
            return
        if not re.fullmatch(r"\d+-\d+", pages):
            continue
        m = re.fullmatch(r"(?i)vol\.\s*(\d{1,3}),\s*n[°º]\s*(\d{1,4})(?:,\s*(\d+-\d+)\.?)?", s)
        if m and "volume" not in a.flags and int(m[1]) > 0 and m[1] != vol:
            if (
                m[3] == pages
                and m[2] == issue
                and year in opening
                and journal in fold(opening)
                and _self_title(meta, intro)
            ):
                _record(
                    a,
                    meta,
                    "volume",
                    int(m[1]),
                    pair,
                    "journal_volume",
                    review=f"{where}本篇刊头均为卷 {m[1]}、第 {issue} 期、{pages} 页，"
                    f"与第 1 页存档卷 {vol} 不同，按原刊著录，需核对。",
                )
                return
            guide = next(
                (
                    l
                    for l in intro
                    if re.fullmatch(
                        rf"(?i){year}/{re.escape(issue)}\s+n[°º]\s*{re.escape(vol)}\s*\|\s*pages\s*"
                        + pages.replace("-", r"\s+à\s+"),
                        l.text,
                    )
                ),
                None,
            )
            if guide and m[2] == vol and journal in fold(opening) and not m[3]:
                note = (
                    f"PDF 第 {first} 页为 {year}/{issue}、总第 {vol} 期，第 {one.page}、"
                    f"{last.page} 页刊脚为卷 {m[1]}、第 {m[2]} 期。第 1 页存档是 {vol} ({issue})，"
                    "原刊与存档卷期含义不同，按原刊著录，需核对。"
                )
                for k, value in (("volume", m[1]), ("issue", m[2])):
                    _record(
                        a,
                        meta,
                        k,
                        int(value),
                        pair + [guide],
                        "issue_and_annual_part",
                        review=note,
                        more={"annual_part": issue},
                    )
                return
        m = re.search(r"(?i)\btome\s+([IVXLCDM]+)\s*\((\d+)\)\s*:\s*(\d+-\d+)\.?$", s)
        if (
            m
            and str(_roman(m[1])) == vol
            and m[3] == pages
            and m[2] != issue
            and "issue" not in a.flags
            and year in opening
            and _self_title(meta, intro)
            and len(group) >= 3
            and journal.replace("set", "et") in fold(s).replace("set", "et")
        ):
            _record(
                a,
                meta,
                "issue",
                int(m[2]),
                pair,
                "roman_serial",
                review=f"{where}本篇页眉为卷 {m[1]}、第 {m[2]} 期、{pages} 页，"
                f"与第 1 页存档第 {issue} 期不同，按原刊著录，需核对。",
            )
            return
        m = re.fullmatch(r"(?i)(.{4,60}?),\s*(\d{4})/(\d+)\s*\(n[°º]\s*(\d+)\),\s*p+\.\s*(\d+-\d+)\.?", s)
        if (
            m
            and m[5] == pages
            and m[4] == vol
            and m[3] == issue
            and m[2] != year
            and journal.startswith(fold(m[1]))
            and "year" not in a.flags
        ):
            doi = next(
                (
                    l
                    for l in intro
                    if l.text.startswith("DOI")
                    and "10." in l.text
                    and l.text[l.text.index("10.") :].strip() in cite
                ),
                None,
            )
            if doi:
                _record(
                    a,
                    meta,
                    "year",
                    int(m[2]),
                    pair + [doi],
                    "annual_part_year",
                    review=f"{where}本篇引文均为 {m[2]}/{issue}、总第 {vol} 期，DOI、页段相符，"
                    f"第 1 页存档年份为 {year}。按原刊引文著录，需核对。",
                )
                return


def _sequence(a, start, end, begin, form, *, footer=False):
    """Follow a printed line across pages. Reject competing or broken runs."""
    seen = []
    for p in range(start, end + 1):
        h = a.pages[p - 1]["h"]
        n = begin + p - start
        hits = []
        for row in a.rows(p):
            ratio = row.y / h
            if (0.174 < ratio < 0.86 or not (0 <= ratio < 1)) or (footer and ratio < 0.86):
                continue
            match = form.fullmatch(row.text)
            if not match or int(match[1]) != n:
                continue
            if seen:
                ref = seen[0][0]
                if abs(ratio - ref.y / a.pages[start - 1]["h"]) > 0.013:
                    continue
                if len(seen) >= 2:
                    same_side = seen[-2][0]
                    if abs(same_side.x - row.x) > 22:
                        continue
            hits.append((row, match))
        if len(hits) != 1:
            return []
        seen.append(hits[0])
    return seen


def _byline(meta, rows):
    names = {fold(person.get("name") or "") for person in (_value(meta, "authors") or [])}
    return next((l for l in rows if any(len(s) >= 7 and s in fold(l.text) for s in names)), None)


def _documented_extent(a, meta, first, end, cover, pages):
    """First folio suppressed by design: only an independent explicit extent
    plus uninterrupted folios up to that extent may confirm the start.
    """
    start = a.rows(first)
    if not _self_title(meta, start) or not _self_title(meta, cover):
        return False
    full = pages.isdigit()
    marked = _sequence(a, first, end, 1, _FRACTION) if full else []
    run = marked or _sequence(a, first + 1, end, 2, _FRACTION)
    explicit = bool(run)
    if not explicit and not full:
        run = _sequence(a, first + 1, end, 2, re.compile(r"(\d{1,3})"))
    if len(run) < 3:
        return False
    last = run[-1][1][1]
    if explicit and any(m[2] != last for _, m in run):
        return False
    cite = _text(cover)
    spans = re.findall(r"\b(\d{1,3})\s+p\.", cite)
    if spans and set(spans) != {last}:
        return False
    proof = [run[0][0], run[-1][0]]
    more = {"extent": int(last), "first_folio_visible": bool(marked)}
    if not full and pages != "1-" + last:
        return False
    if explicit:
        author = _byline(meta, start)
        year = str(_value(meta, "year") or "")
        if not author or not year or year not in _text(start):
            return False
        proof.append(author)
        journal = fold(_value(meta, "journal") or "")
        if full and pages != last:
            # The old "page" is in fact the article identifier. Confirm it
            # from both the title leaf and a matching running citation.
            serial = str(_value(meta, "issue") or _value(meta, "volume") or "")
            label = next(
                (
                    l
                    for l in start
                    if re.fullmatch(rf".{{4,65}}\s+{year},\s*{re.escape(serial)},\s*{pages}", l.text)
                    and _header_matches(meta, l.text.split(year)[0])
                ),
                None,
            )
            if (
                not label
                or not serial
                or not all(any(x.text.endswith(label.text) for x in a.rows(p)) for p in (first + 1, end))
            ):
                return False
            proof.append(label)
            more["article_id"] = pages
        elif not journal or journal not in fold(_text(start)):
            return False
        kind = "printed_denominator"
    else:
        # “12 p.” is an extent. “pp. 12” is not. Require the inscription
        # twice, plus a matching signature in the concluding text.
        labels = [l for l in cover if re.search(rf"\b{last}\s+p\.", l.text)]
        signer = _byline(meta, a.rows(end - 1) + a.rows(end))
        if len(labels) < 2 or not signer or not re.search(r"(?i)\bintroduction\b", _text(start)):
            return False
        proof += labels[:2] + [signer]
        more["numbered_final_leaf_only"] = len(a.rows(end)) == 1
        kind = "signed_extent"
    _record(a, meta, "pages", "1-" + last, proof, kind, more=more)
    return True


_DIGIT = re.compile(r"(\d{1,4})")
_PIPE = re.compile(r"(?=\||\d+\s*\|)\|?\s*(\d{1,4})\s*\|?")


def _article_locators(a, meta, first, end, pages):
    """Preserve the eLocator separately when the PDF also prints page numbers."""
    title_rows = a.rows(first)
    title = _text(title_rows)
    issuer = "Référence électronique" in title and "journals.openedition.org/" in title
    citation = "Recommended Citation" in title and f"Article {pages}" in title
    if issuer or citation:
        body = first + 1
        if not _self_title(meta, a.rows(body)):
            return False
    else:
        body = first
        if not ("Comment citer cet article" in title and "DOI" in title):
            return False
        if not a.rows(end) and not a.ocr_lines(end):
            end -= 1
    run = _sequence(a, body, end, 1, _DIGIT)
    if len(run) < 3:
        return False
    last = run[-1][1][1]
    proof = [run[0][0], run[-1][0]]
    review = None
    more = {"article_id": pages}
    if issuer:
        # Suppressed print references cannot be replaced by online folios.
        if re.search(r"(?i)édition imprimée|pagination\s*:|ne correspond pas", title):
            return False
        label = next((l for l in title_rows if re.search(rf"(?i)\bdocument\s+{pages}\b", l.text)), None)
        if not label and re.search(rf"journals\.openedition\.org/[\w-]+/{pages}\b", title):
            label = next((l for l in title_rows if re.search(rf"10\.4000/[\w-]+\.{pages}\b", l.text)), None)
        if not label and pages == str(_value(meta, "issue")):
            year = _value(meta, "year")
            label = next((l for l in title_rows if re.fullmatch(rf"{pages}\s*\|\s*{year}", l.text)), None)
            more = {"issue_label": pages}
            review = (
                f"第 1 页存档页码为 {pages}，与 PDF 第 {first} 页的期号相同。"
                f"第 {body}–{end} 页印有电子版页码 1–{last}，已保留该页段，需核对版本。"
            )
        more["edition"] = "electronic"
    elif citation:
        label = next((l for l in title_rows if l.text == f"Article {pages}"), None)
    else:
        journal = fold(_value(meta, "journal") or "")
        year = _value(meta, "year")
        label = next(
            (
                l
                for l in title_rows
                if len(journal) >= 10
                and fold(l.text).startswith(journal)
                and re.search(rf"{year},\s*\d+\s*:\s*{pages}$", l.text)
            ),
            None,
        )
        if (
            not label
            or not re.search(rf"10\.\d+/[\w-]+\.{pages}\b", title)
            or not any(l.text == label.text for l in a.rows(end))
        ):
            return False
    if not label:
        return False
    proof.append(label)
    _record(a, meta, "pages", "1-" + last, proof, "numbered_article", review=review, more=more)
    return True


def _folios(a, meta, first, end, cover):
    if not cover or first >= end:
        return
    pages = str(_value(meta, "pages") or "")
    rule = a.evidence.get("pages", {}).get("rule")
    if rule == "fr_contiguous_folios" and "pages" in a.flags:
        _documented_extent(a, meta, first, end, cover, pages)
        return
    if (
        rule != "fr_hal_pages"
        or "pages" in a.flags
        or not re.fullmatch(r"[1-9]\d{0,6}", pages)
        or not re.search(rf"\bpp\.\s*{pages}\b(?!\s*[-–])", _text(cover))
    ):
        return
    rows = a.rows(first)
    if not _self_title(meta, rows):
        if first + 2 <= end:
            _short_intro(a, meta, first, end, pages)
        # Introduction / title and Title (Introduction) may switch order.
        title = fold(_value(meta, "title") or "")
        head = "introduction"
        journal = fold(_value(meta, "journal") or "")
        if not (
            title.endswith(head)
            and len(title) > len(head) + 10
            and head + title[: -len(head)] in fold(_text(rows))
            and journal in fold(_text(rows))
        ):
            return
        run = _sequence(a, first, end, int(pages), _PIPE)
        if len(run) >= 3:
            last = run[-1][1][1]
            _record(a, meta, "pages", f"{pages}-{last}", [run[0][0], run[-1][0]], "mirrored_folios")
        return
    if _documented_extent(a, meta, first, end, cover, pages):
        return
    if _article_locators(a, meta, first, end, pages):
        return
    _unconfirmed(a, meta, first, end, pages)


def _short_intro(a, meta, first, end, pages):
    title = fold(_value(meta, "title") or "")
    journal = fold(_value(meta, "journal") or "")
    year = str(_value(meta, "year") or "")
    if not (9 <= len(title) < 18 and journal and year):
        return
    opening = a.rows(first)[:5]
    line = next(
        (
            l
            for i, l in enumerate(opening)
            if title in fold(l.text)
            and journal in fold(l.text)
            and year in l.text
            and "introduction" in fold(_text(opening[i : i + 2]))
        ),
        None,
    )
    if line and len(_text(a.rows(end))) > 850 and not re.search(r"\bpp?\.\s*\d+\s*[-–]", line.text):
        _pending(
            a,
            meta,
            "pages",
            [line, a.rows(end)[0]],
            f"第 1 页存档仅列 {pages}，PDF 第 {first} 页同题导言延续至第 {end} 页，未找到完整刊页，需核对。",
        )


def _unconfirmed(a, meta, first, end, pages):
    """Report a single deposited number when the matching body extends
    over multiple leaves. A manuscript sequence is not a print range.
    """
    rows = a.rows(first)
    text = _text(rows)
    if end - first < 2 and not (">>CHAPO" in text and ">>" in _text(a.rows(end))):
        return
    prefix = f"第 1 页存档仅列 {pages}，"
    if "Accepted Manuscript" in text:
        run = _sequence(a, first + 1, end, 1, re.compile(r"Page (\d+) of (\d+)"))
        if run and all(m[2] == run[-1][1][1] for _, m in run):
            _pending(
                a,
                meta,
                "pages",
                [run[0][0], run[-1][0]],
                prefix + f"PDF 第 {first + 1}–{end} 页为录用稿自编号 1–{run[-1][1][1]}，"
                "不能据此确定出版页段，需核对。",
            )
        return
    if first + 3 <= end and _self_title(meta, a.rows(first + 1)):
        run = _sequence(a, first + 2, end, 2, re.compile(pages + r"-(\d{1,3})"), footer=True)
        if run:
            _pending(
                a,
                meta,
                "pages",
                [run[0][0], run[-1][0]],
                prefix + f"PDF 第 {first + 2}–{end} 页可见 {run[0][0].text} 至 {run[-1][0].text}，"
                f"{pages} 为页码前缀，题名页未见完整起页，需核对。",
            )
            return
    run = _sequence(a, first, end, 1, _DIGIT)
    if run and run[-1][1][1] != pages:
        _pending(
            a,
            meta,
            "pages",
            [run[0][0], run[-1][0]],
            prefix + f"PDF 第 {first}–{end} 页自编号 1–{run[-1][1][1]}，无法据稿内编号确认出版页段，需核对。",
        )
        return
    run = _sequence(a, first + 1, end, 2, _DIGIT, footer=True) or _sequence(a, first + 1, end, 2, _DIGIT)
    if len(run) >= 3:
        _pending(
            a,
            meta,
            "pages",
            [run[0][0], run[-1][0]],
            prefix + f"PDF 第 {first} 页题名页未印起页，第 {first + 1}–{end} 页可见自编号 "
            f"2–{run[-1][1][1]}，仍需核对出版页段。",
        )
        return
    run = _sequence(a, first, end - 1, 1, _DIGIT)
    if (
        len(run) >= 3
        and int(run[-1][1][1]) + 1 == int(pages)
        and "ISSN" in _text(a.rows(end))
        and len(_text(a.rows(end))) > 600
    ):
        _pending(
            a,
            meta,
            "pages",
            [run[0][0], run[-1][0], a.rows(end)[0]],
            prefix + f"PDF 第 {first}–{end - 1} 页印有 1–{run[-1][1][1]}，第 {end} 页仍有正文及刊记，"
            "未见相应末页号，需核对。",
        )
        return
    title = fold(_value(meta, "title") or "")
    if len(title) < 22:
        return
    heads = [
        next(
            (
                l
                for l in a.rows(p)
                if l.y < 0.10 * a.pages[p - 1]["h"] and title[:22] in fold(l.text) and len(l.text) < 95
            ),
            None,
        )
        for p in (first + 1, end)
    ]
    if all(heads) and heads[0].text == heads[-1].text and end - first >= 3:
        _pending(
            a,
            meta,
            "pages",
            heads,
            prefix + f"PDF 第 {first + 1}、{end} 页仍有本篇同题页眉，未见完整出版页段，需核对。",
        )


def apply(a, meta):
    if a.language != "fr" or getattr(a, "incomplete_source", None):
        return
    cover = _cover(a)
    first = getattr(a, "article_start", None) or (2 if cover else a.start)
    end = min(getattr(a, "article_end", None) or a.count, a.count)
    if not (1 <= first <= end):
        return
    _publisher_volume(a, meta, first, end, cover)
    _publisher_link(a, meta, first)
    _serials(a, meta, first, end, cover)
    _folios(a, meta, first, end, cover)
