"""Portuguese and French bibliographies, numbered notes and body citations."""

from __future__ import annotations

import itertools
import re
from collections import Counter, defaultdict

from layoutx.ru.bibliography import _FIELDS

from . import library as lib
from .affiliations import _head, fold
from .quotations import citations
from .scope import includes

NOTE = re.compile(
    r"^\s*(?:\(?(\*{1,6}|[†‡•])\)?|[\[(]?\s*([1-9]\d{0,2})[\]).]?(?!\d))"
    r"\s*(?:[–—.-]\s*)?(?=[A-Za-zÀ-ÿ«<“\"(])"
)
NOTE_BREAK = re.compile(
    r"\s+(?=(?:<sup>(?:\d{1,3}|\*+)</sup>|\$?\s*\^\s*\{\d{1,3}\}\s*\$?)\s*[A-ZÀ-Ý])|"
    r"\s+(?=[1-9]\d?\s+[–—-]\s+(?:[A-ZÀ-Ý]|[a-z][a-z]))|"
    r"\n+(?=\s*(?:\*{1,6}\s*|\(?[1-9]\d{0,2}\)?[.)]?\s+)[A-ZÀ-Ý])"
)
REJECT_NOTE = re.compile(
    r"(?i)^(?:figure\b|tabela\b|tableau\b|tab\.\s*\d|conclusion|figura\b|quadro\b|gr[áa]fico\b|"
    r"r[ée]sum[ée]\b|resumo\b|abstract\b|keywords|palavras[- ]chave|mots[- ]cl[ée]s|"
    r"n[oº°]\s*\d|[a-z]?\s*=\s*\d|doi:|ISSN|ISBN|copyright|www\.[^ ]+$|[0-9 ]+$)"
)
MEDICAL = re.compile(
    r"^(?P<authors>[^.!?]{3,300})\.\s+(?P<title>[^.]{9,330})\.\s+"
    r"(?P<source>[^.]{2,95})\.\s*(?P<year>(?:19|20)\d{2});\s*(?P<volume>\d{1,4})"
    r"(?:\((?P<issue>\d+[A-Za-z]?)\))?\s*:\s*(?P<pages>\d+(?:[-–]\d+)?)\.?"
)
_KEYED_NOTE = re.compile(
    r"(?i)\b(?:cf\.|voir|cité|op\.\s*cit|apud|dispon[ií]vel|"
    r"consult[ée]|acesso|pp?\.\s*\d|ed\.\s*|doi\s*:)|https?://"
)
_AXIS = re.compile(
    r"^\s*(?:\d{1,4}(?:[.,]\d{1,4})?\s+){4,}|^\s*\d{10,}|"
    r"^\s*[\d/–.-]+[年月日][\d月日]*\s*$"
)
_CITE_THIS = re.compile(
    r"(?i)^(?:c[oó]mo (?:citar|referenciar)(?: este artigo)?|how to cite(?: this article)?|"
    r"citation de l['’]article|cita[çc][aã]o/citation|comment citer cet article)\s*:"
)
_EDITORIAL = re.compile(
    r"(?is)(?<!\S)[*\\]{0,4}(?:"
    r"(?:(?:artigo )?(?:recebid[ao]|submetid[ao])(?: para publica[çc][aã]o| [àa] avalia[çc][aã]o)? em|"
    r"enviad[ao]:|received(?: on|:))\s*:?\s*(?=\d|[a-z]{3,9}\.?\s+\d)(?=.{0,100}\b(?:aceit[ao]|aprovad[ao]|accepted|"
    r"vers[aã]o reformulada recebida)\b)|"
    r"cet article est publi[ée] sous la licence creative commons\b|"
    r"este [ée] um artigo publicado em acesso aberto (?:\(open access\) )?sob (?:uma|a) licen[çc]a creative common|"
    r"editor associado:(?=.{0,110}(?:orcid|submiss[aã]o:))|"
    r"concep[çc][aã]o e desenho da pesquisa:(?=.{0,2400}copyright\s*©)|"
    r"autor correspondente:(?=.{0,230}@)|sobre os autores (?=.{0,150}\bprofessor)|"
    r"campus universit[áa]rio (?=.{0,100}\bCEP:\s*\d{5}-\d{3})|"
    r"r[ée]agir sur www\.(?=.{0,200}reproduction autoris[ée]e))"
)
_NOTE_COPYRIGHT = re.compile(
    r"(?i)\s+(?:(?:https?://(?:dx\.)?doi\.org/10\.\S+\s+)?\d{4}-[\dX]{4}/|copyright )?"
    r"©\s*(?:19|20)\d\d\s+(?:by\s+.{5,150}|.{5,120}todos os direitos reservados\.)$"
)


def _medical(entry):
    """In Vancouver style, initials belong to the author list preceding the first full stop."""
    raw = lib.ORDER.sub("", entry.get("raw") or "")
    m = MEDICAL.match(raw)
    if not m or not re.search(r"\b[A-ZÀ-Ý]{1,5}(?:,|$)", m["authors"]):
        return entry
    fields = m.groupdict()
    people = fields.pop("authors")
    fields["authors_raw"] = people
    fields["et_al"] = bool(re.search(r"(?i)\bet al$", people))
    fields["authors"] = [s.strip() for s in people.split(",") if s.lower().strip() != "et al"]
    return {**entry, **fields}


def _entry(a, text, blocks, *, note=None, unnumbered_note=False):
    from metapy import refs as grammar

    is_note = unnumbered_note or note is not None
    num = note if is_note else lib.number(text)
    loc = a.location([b.line for b in blocks])
    loc["uid"] = blocks[0].uid or loc["uid"]
    style = {}
    if is_note:
        loc["page_end"] = blocks[-1].page
    else:
        style["style"] = "authoryear" if num is None else "bracketed" if text.startswith("[") else "numbered"
    if not is_note or grammar._fref_has_biblio_evidence(text):
        parsed = re.sub(
            r"(?<!\d)1\s+(9\d\d)\b",
            r"1\1",
            lib.NAMED.sub("", lib.ORDER.sub("", text), 1)
            if lib.NAMED.match(text)
            else lib.ORDER.sub("", text),
        )
        parsed = parsed.strip()
        if "( )" in parsed and not lib.YEAR.search(parsed):
            lines = a.lines(blocks[0].page)
            for l in lines:
                before = parsed.split("( )", 1)[0].strip()
                if len(before) < 6 or not fold(l.text).startswith(fold(before)):
                    continue
                match = re.search(r"\(((?:19|20)\d\d)\)", l.text)
                if match and fold(parsed.split("( )", 1)[1])[:14] in fold(l.text):
                    parsed = parsed.replace("( )", match[0], 1)
                    text = text.replace("( )", match[0], 1)
                    loc = a.location(l)
                    if is_note:
                        loc["page_end"] = blocks[-1].page
                    break
        fields = grammar._extract_fields(parsed, tailflow=is_note)
        values = {key: fields.get(key) for key in _FIELDS}
        if any(k in grammar.T_NULL_KEYS for k in grammar._validate_fields(fields)):
            values["title"] = None
    else:
        values = {key: None for key in _FIELDS}
        values.update(authors=[], et_al=False)
    confidence = {"level": "mid", "source": a.language + ("_page_note" if is_note else "_reference")}
    return _medical(dict(loc, **style, num=num, raw=text, **values, confidence=confidence))


def _key(raw):
    return fold(lib.ORDER.sub("", raw or ""))


def _reparse(a, item, text, block, *, note=False):
    """Parse just the supported excerpt. Keep its original anchor and printed number."""
    revised = _entry(a, text, [block], note=item.get("num") if note else None, unnumbered_note=note)
    return {**item, **{k: revised[k] for k in (*_FIELDS, "raw", "confidence")}}


def _note_boundaries(a, notes, items):
    if a.language != "pt" or not notes:
        return notes
    sources = {b.uid: b for b in items if b.uid and b.page == 1}
    result = []
    for note in notes:
        text = note["raw"]
        if note["page"] == 1:
            # The initial O in "O periódico" is sometimes read as marker 0.
            if str(note.get("num")) == "0" and re.fullmatch(
                r"(?i)peri[oó]dico .{3,120} est[áa] licenciado sob uma licen[çc]a CC-BY da Creative C[ao]mmons\.?",
                text,
            ):
                continue
            block = sources.get(note.get("uid"))
            match = _NOTE_COPYRIGHT.search(text)
            if (
                block
                and match
                and match.start() > 18
                and ("@" in text or "Brasil" in text or "trabalho" in text)
            ):
                note = _reparse(a, note, text[: match.start()], block, note=True)
        if re.search(r"\.\s+�\s*[+–-]\s*�\s*\w{0,3}$", text) and note.get("uid"):
            # A detached formula from the adjacent column is not part of
            # the note when all OCR readings end at the same full stop.
            end = text.rfind(".") + 1
            readings = _readings(a, note)
            if len(readings) >= 2 and all(fold(s).endswith(fold(text[:end])) for s in readings):
                note = {**note, "raw": text[:end]}
        result.append(note)
    return result


def _readings(a, entry):
    for block in a.ocr(entry["page"]).get("unified", []):
        if entry.get("uid") and block.get("uid") == entry["uid"]:
            return [
                lib.plain(" ".join(r.get("text") or "" for r in rows))
                for rows in (block.get("members") or {}).values()
                if rows
            ]
    return []


def _printed_range(a, ref):
    text = ref["raw"]
    match = re.search(r"\bp\.?\s*(\d{1,4})[\x00�](\d{1,4})\.?$", text)
    if not match or not int(match[1]) < int(match[2]):
        return ref
    readings = Counter()
    for row in _readings(a, ref):
        if fold(row) == fold(text):
            printed = re.search(rf"\bp\.?\s*({match[1]}[-–]{match[2]})\.?$", row)
            if printed:
                readings[printed[1]] += 1
    if len(readings) == 1 and max(readings.values()) >= 2:
        pages = next(iter(readings))
        return {**ref, "raw": text[: match.start(1)] + pages + text[match.end(2) :], "pages": pages}
    return ref


def _footer(a, page, text, journal):
    if not journal or len(text) < 24 or len(text) > 165 or not lib.YEAR.search(text):
        return False
    simplified = fold(text)
    if not simplified.lstrip("0123456789").startswith(journal):
        return False
    return any(
        l.y > a.pages[page - 1]["h"] * 0.86 and fold(l.text).startswith(simplified) for l in a.rows(page)
    )


def _reference_text(a, ref, title, journal):
    """Separate editorial material only at a verified boundary of a printed work."""
    text, page = ref["raw"], ref["page"]
    if ref.get("style") == "footnote" or page < a.count - 2:
        return text
    if _footer(a, page, text, journal):
        return ""
    if re.fullmatch(r"\d{3}\s+.{3,85}\s+\S+@\S+\s+https?://orcid\.org/[\dX-]{19}", text):
        return ""
    if (
        "@" in text
        and re.match(r"^[\wÀ-ÿ '-]{5,58}(?:\s*\([^ ]+@[^ ]+\))? é doutor[a]? em ", text)
        and re.search(r"Universi(?:dade|t[ée])", text)
    ):
        return ""
    if not ref.get("num"):
        instruction = _CITE_THIS.match(text)
        if instruction and lib.YEAR.search(text):
            # A work about citation practices can include the same phrase.
            # Require this article's title or a separately printed instruction
            # naming the same journal as well as a DOI.
            if len(title) >= 24 and (
                title in fold(text) or title[:24] in fold(text) and title[-24:] in fold(text)
            ):
                return ""
            if (
                journal
                and journal in fold(text)
                and re.search(r"10\.\d{4,9}/", text)
                and any(l.text.startswith(instruction[0]) for l in a.rows(page))
            ):
                return ""
        if re.match(
            r"(?i)^https?://creativecommons\.org/licenses/\S+\s+Pour la citation et la reproduction de cet article",
            text,
        ):
            return ""
        if re.search(r"(?i)ISSN.{0,30}Copyright.{0,45}Tous droits r[ée]serv[ée]s$", text) and any(
            fold(text) == fold(l.text) and l.y > a.h * 0.88 for l in a.lines(page)
        ):
            return ""
        if text.startswith("Diffusion :") and all(
            t in text for t in ("Imprimerie", "Dépôt légal", "Reproduction autorisée")
        ):
            return ""
        if journal and fold(text).startswith(journal):
            if re.search(r"(?i)\bContato com os autores:\s*$", text):
                return ""
            # Repeated footer with this paper's DOI carried over to the
            # licensing page or translated abstract after the bibliography.
            doi = re.match(r"(?i)^.{4,90} DOI:\s*https://doi\.org/10\.\S+\s+", text)
            if (
                doi
                and re.match(
                    r"(?i)(?:Resumen:|Este [ée] um artigo publicado em acesso aberto)", text[doi.end() :]
                )
                and any(l.y > a.h * 0.86 and fold(doi[0]) == fold(l.text) for l in a.rows(page))
            ):
                return ""
        if len(title) >= 26 and title in fold(text):
            # A separately typeset "Como citar" applies to the same article
            # only when both the printed heading and the full title agree.
            if any(
                fold(l.text) in {"comocitar", "comocitaresteartigo", "comoreferenciar"} for l in a.lines(page)
            ):
                return ""
            serial = re.search(r"(?i)\bISSN\s*\d{4}-[\dX]{4}\b", text)
            if serial and journal and journal in fold(text[: serial.end()]):
                footer = fold(text[: serial.end()])
                if (
                    all(
                        footer in fold(" ".join(l.text for l in a.lines(p) if l.y > a.h * 0.78))
                        for p in (1, page)
                    )
                    and page > 1
                ):
                    rest = text[serial.end() :].strip()
                    if not rest or rest.startswith("Correspondências sobre este artigo"):
                        return ""
                    if lib.YEAR.search(rest) and lib.looks_like_work(rest, True):
                        return rest
    match = _EDITORIAL.search(text)
    if match:
        prefix = text[: match.start()].rstrip()
        if not ref.get("num") and lib.YEAR.search(text) and (not prefix or _footer(a, page, prefix, journal)):
            return ""
        if len(prefix) > 26 and lib.YEAR.search(prefix):
            # Some journals print the article DOI on its own line, immediately
            # above the received/accepted dates, separate from the cited work.
            doi = re.search(r"\s+(https?://(?:dx\.)?doi\.org/10\.\S+)$", prefix)
            if doi and re.search(r"(?i)endere[çc]o para correspond[êe]ncia", text[match.start() :]):
                lines = a.rows(page)
                if any(
                    line.text == doi[1]
                    and abs(line.x - date.x) < 3
                    and 0 < date.y - line.y < 20
                    and date.text.startswith("Recebido em")
                    for line, date in itertools.pairwise(lines)
                ):
                    prefix = prefix[: doi.start()]
            return prefix
    # OCR may put the heading of a correspondence panel *below* its
    # contents. Require a complete journal locator before the line break.
    if "Correspondência:" in text and "E-mail:" in text and "@" in text:
        before, _, after = text.partition("\n")
        if after and re.search(r"\b(?:19|20)\d{2};\d+:\d+-\d+\.?$", before):
            return before
    return text


def _reference_boundaries(a, meta, items):
    """Remove non-works after linking, preserving each link's exact source row."""
    from .printed_lists import joined_fragments

    refs = meta["references"]
    if not refs:
        return
    spans = meta["citation_spans"]
    cited = {link["index"] for s in spans for link in s.get("linked_refs") or []}
    title = fold((meta.get("title") or {}).get("value") or "")
    journal = fold((meta.get("journal") or {}).get("value") or "")
    sources = {b.uid: b for b in items if b.uid}
    fragments = joined_fragments(a, refs, sources, cited)
    if any(
        not (block := sources.get(refs[i].get("uid")))
        or block.page != refs[i]["page"]
        or text
        and fold(text[:28]) not in fold(block.text)
        for i, text in fragments.items()
    ):
        fragments = {}
    result, position, changes, accepted = [], {}, [], {}
    for i, ref in enumerate(refs):
        block = sources.get(ref.get("uid"))
        original = ref
        if "�" in ref["raw"] or "\x00" in ref["raw"]:
            ref = _printed_range(a, ref)
            if original != ref:
                changes.append((original, ref["raw"]))
        updated = fragments[i] if i in fragments else _reference_text(a, ref, title, journal)
        if block and "�" in updated and ref["page"] == a.count:
            lines = a.lines(ref["page"])
            if (
                updated.startswith(block.text + " ")
                and "�" not in block.text
                and re.search(r"\((?:19|20)\d{2}\)$", block.text)
                and lines
                and fold(lines[-1].text) == fold(block.text)
            ):
                updated = block.text
        if updated != ref["raw"] and block and block.page == ref["page"]:
            if not updated:
                if i not in cited:
                    changes.append((ref, ""))
                    continue
            elif fold(updated[:28]) in fold(block.text):
                changes.append((ref, updated))
                ref = _reparse(a, ref, updated, block)
        identity = (ref["page"], ref.get("uid"), str(ref.get("num")), ref["raw"])
        if block and identity in accepted:
            previous, trimmed = accepted[identity]
            if (trimmed or original != ref) and ref.get("box") == result[previous].get("box"):
                position[i] = previous
                changes.append((original, ref["raw"]))
                continue
        position[i] = len(result)
        accepted[identity] = len(result), original != ref
        result.append(ref)
    if not changes or not result:
        return
    # Never let a stale secondary index point at a different work.
    if len(result) < len(refs):
        if any(s.get("candidate_refs") for s in spans):
            return
        adjusted = []
        for span in spans:
            links = span.get("linked_refs") or []
            if any(position[t["index"]] != t["index"] for t in links):
                links = [{**t, "index": position[t["index"]]} for t in links]
                span = {**span, "linked_refs": links}
            adjusted.append(span)
        if adjusted != spans:
            meta["citation_spans"] = adjusted
            a.changes["citation_spans"] = a.language + "_align_citations"
    meta["references"] = result
    a.changes["references"] = a.language + "_printed_bibliography"
    a.evidence["reference_boundaries"] = {
        "rule": a.language + "_printed_boundaries",
        "entries": [
            {k: r.get(k) for k in ("page", "box", "uid")} | {"quote": r["raw"][:350], "kept": text[:350]}
            for r, text in changes
        ],
    }


def _printable(record, first, total):
    page = record.get("page")
    return isinstance(page, int) and first <= page <= total and len(_key(record.get("raw"))) > 5


def _choose(a, meta, first, head, found):
    originals = meta.get("references") or []
    old = [r for r in originals if _printable(r, first, a.count) and includes(a, r)]
    if not found:
        return old
    printed = [r for r in old if r.get("style") != "footnote"]
    if head and printed:
        printed = [r for r in printed if r["page"] >= head.page]
    old_keys = {_key(r["raw"]): r for r in printed}
    numbered = {(_key(r["raw"]), str(r.get("num"))): r for r in printed}
    # Preserve channel agreement and structured fields when the same list was
    # already read correctly. Replace an unanchored list only with a stronger list.
    complete_numbers = [lib.number(t) for t, _ in found]
    sequential = len(found) >= 3 and complete_numbers == list(range(1, len(found) + 1))
    clean = len(printed) == len(old)
    new_works = sum(lib.looks_like_work(text, True) for text, _ in found)
    independent = all(b.uid is None and b.line.block >= 0 for _, rows in found for b in rows)
    use = (
        not printed
        or sequential
        and len(found) >= len(printed)
        or independent
        and len(found) > len(printed)
        or head
        and len(found) >= len(printed) * (1.12 if clean else 0.78)
        and new_works >= max(1, len(found) * 0.60)
    )
    if not use:
        return [_medical(x) for x in printed] if head else old
    seen = set()
    references = []
    for text, rows in found:
        key = _key(text)
        # An author may cite the same work under two separate printed numbers.
        # Preserve each anchor only when the entire numbered list is contiguous.
        identity = (key, str(lib.number(text))) if sequential else key
        if len(key) < 6 or identity in seen:
            continue
        seen.add(identity)
        original = numbered.get(identity) if sequential else old_keys.get(key)
        if (
            original
            and original["page"] == rows[0].page
            and str(original.get("num")) == str(lib.number(text))
        ):
            references.append(_medical(original))
        else:
            references.append(_entry(a, text, rows))
    return references or printed


def _scholarly(text):
    if not lib.YEAR.search(text):
        return False
    if re.search(
        r"(?i)(?:@|doutorand|mestrand|auteure? |correspond|profess|financiamento|"
        r"agradeço|remerci|recebido|aceito|soutenance|re[çc]u le)",
        text,
    ):
        return False
    return bool(
        lib.looks_like_work(text, True)
        and (lib.AUTHOR.match(text) or _KEYED_NOTE.search(text))
        or _KEYED_NOTE.search(text)
        and lib.DETAIL.search(text)
        and re.search(r"[A-ZÀ-Ý][A-Za-zÀ-ÿ-]+,\s*[A-ZÀ-Ý]|[A-Z]\.\s*[A-ZÀ-Ý][a-zà-ÿ]+", text)
    )


def _notes(a, meta, first, items, refs, ref_uids, recovered):
    old = meta.get("footnote_refs") or []
    by_page = defaultdict(set)
    for ref in refs:
        if ref.get("style") != "footnote":
            by_page[ref["page"]].add(_key(ref["raw"]))
    result, proof, seen = [], [], set()

    def in_list(page, key):
        return bool(
            key in by_page[page]
            or len(key) > 26
            and any(key[:36] in v[:60] or v[:36] in key[:60] for v in by_page[page] if len(v) > 26)
        )

    def repeated(page, key, marker):
        # Separate notes can cite the same source, letter or archival collection.
        # Never collapse two different printed note numbers on prefix similarity.
        marker = str(marker or "")
        for p, k, n in seen:
            if p != page or n and marker and n != marker:
                continue
            if k == key or len(k) >= 19 and len(key) >= 19 and (k in key or key in k):
                return True
            if n and marker == n and len(k) >= 42 and k[:42] == key[:42]:
                return True
        return False

    for note in old:
        if (
            not _printable(note, first, a.count)
            or not includes(a, note)
            or note.get("uid") in ref_uids
            or REJECT_NOTE.match(note["raw"])
            or _AXIS.match(note["raw"])
            or len(note["raw"]) > 4800
        ):
            continue
        page, key = note["page"], _key(note["raw"])
        if in_list(page, key) or repeated(page, key, note.get("num")):
            continue
        result.append(note)
        seen.add((page, key, str(note.get("num") or "")))
    for entry, lines in recovered:
        key = _key(entry["raw"])
        if repeated(entry["page"], key, entry.get("num")):
            continue
        result.append(entry)
        seen.add((entry["page"], key, str(entry.get("num") or "")))
        proof.extend(lines)
    existing = {x.get("uid") for x in result if x.get("uid")}
    for b in items:
        if b.kind != "Footnote" or b.uid in existing or b.uid in ref_uids:
            continue
        for part in NOTE_BREAK.split(b.original):
            text = lib.plain(part)
            match = NOTE.match(text)
            if not match:
                continue
            num = match[1] or match[2]
            value = text[match.end() :].strip()
            if not 8 <= len(value) < 1650 or REJECT_NOTE.match(value) or len(value.split()) < 2:
                continue
            key = _key(value)
            if in_list(b.page, key) or repeated(b.page, key, num):
                continue
            result.append(_entry(a, value, [b], note=num))
            proof.append(b.line)
            seen.add((b.page, key, str(num)))
    result = _note_boundaries(a, result, items)
    if result != old:
        result.sort(
            key=lambda v: (
                v["page"],
                int(v["num"]) if str(v.get("num")).isdigit() else 0,
                (v.get("box") or [0, 0])[1],
            )
        )
        if proof:
            a.set(meta, "footnote_refs", result, proof[:3], a.language + "_printed_notes")
        else:
            a.changes["footnote_refs"] = a.language + "_separate_bibliography"
            meta["footnote_refs"] = result
        report = meta.setdefault("footnote_ref_validation", {})
        report.update(
            entry_count=len(result),
            per_page=dict(Counter(str(n["page"]) for n in result)),
            region_excluded_ref_pages=sorted(k for k, v in by_page.items() if v),
            candidate_blocks=sum(b.kind == "Footnote" for b in items),
            dup_alarm=[],
        )
    return result


def _reference_findings(a, meta, first, native, items, headings):
    """Check section labels in context in both the native layer and OCR."""
    title = fold((meta.get("title") or {}).get("value") or "")
    journal = fold((meta.get("journal") or {}).get("value") or "")
    hints = [
        l
        for l in native
        if len(l.text) < 70
        and lib.HEAD.fullmatch(fold(l.text))
        and fold(l.text) not in ("reference", "referencia")
        and l.page >= a.count * 0.42
        and not (
            l.page == first
            and l.y < 0.31 * a.pages[first - 1]["h"]
            and fold(l.text) in title
            and len(title) > len(fold(l.text)) + 10
        )
    ]
    candidates = [
        b
        for b in items
        if lib.looks_like_work(b.text, True)
        and (lib.AUTHOR.match(b.text) or lib.number(b.text))
        and b.page >= a.count * 0.55
        and len(b.text) < 490
    ]
    if len(hints) == 1 and not candidates:
        label = hints[0]
        tail = [l for l in native if l.page == label.page and l.y >= label.bottom - 3]
        column = " ".join(l.text for l in tail if abs(l.x - label.x) < 28 and l.y - label.y < 64)
        if fold(label.text) in ("pourensavoirplus", "pourallerplusloin") and re.search(
            r"(?i)(?:consulter|voir|sur)\s+(?:le\s+)?site\s+(?:https?://|www\.)", column
        ):
            return False, f"第 {label.page} 页延伸阅读栏只指向网站，未列具体书目。"
        if (
            headings
            and tail
            and re.match(r"(?i)^fig(?:ure)?\.?\s*1\b", tail[0].text)
            and not any(lib._after(headings[0], b) for b in items)
            and sum(
                bool(re.match(r"(?i)^fig(?:ure)?\.?\s*\d+", l.text)) for l in native if l.page >= label.page
            )
            >= 2
        ):
            return False, f"第 {label.page} 页列有参考文献标题，标题后直接进入图版和图注，未刊书目条目。"
    if hints or headings:
        return True, ""
    if len(candidates) >= 2:
        if any(fold(b.text) in {"resenhas", "comptesrendus"} for b in items if b.page == first) and all(
            v.page != w.page for v, w in itertools.pairwise(candidates)
        ):
            return False, "本文为多篇书评，分散列出被评书目，未刊独立文献表。"
        if all(
            re.match(r"(?i)^(?:decr[ei]to\b|pal[áa]cio\b|exerc[ií]cio financeiro\b)", b.text)
            for b in candidates
        ):
            return False, "文末附录列出法令和财政文件，未刊独立参考文献表。"
        if all(re.match(r"(?i)^(?:photo|figure|fig\.|tableau)\b", b.text) for b in candidates):
            return False, "文末含有年份的条目为照片或图表说明，未列独立书目。"
        if not journal or not all(fold(b.text).startswith(journal) for b in candidates):
            return True, ""
    if a.language == "fr" and not candidates:
        for label in native:
            if fold(label.text) == "bibliographieenligne" and any(
                r.page == label.page and 0 < r.y - label.y < 40 and abs(r.x - label.x) < 48
                and re.match(r"(?i)^(?:https?://|www\.|bit\.ly/)", r.text) for r in native
            ):
                return False, f"第 {label.page} 页只刊出在线书目链接，本文未附书目条目。"
            if re.match(r"(?i)^pour en savoir plus\s*:\s*https?://\S+$", label.text):
                return False, f"第 {label.page} 页延伸阅读栏仅有网址，未列具体书目。"
        for b in items:
            if re.search(r"(?i)la bibliographie de cet(?:te)? article est accessible en ligne", b.text):
                return False, f"第 {b.page} 页注明书目另载于网站，本文未附书目条目。"
    span = str(first) if a.count == first else f"{first}–{a.count}"
    return False, f"已核对正文第 {span} 页及页下注，未见独立参考文献表或可分列书目。"


def _body_hint(text, marker, meta):
    for m in marker.finditer(text):
        left, right = text[max(0, m.start() - 60) : m.start()], text[m.end() : m.end() + 80]
        if m[0].startswith("["):
            if not left.strip() and any(
                fold(r["raw"]).startswith(fold(text)[:50]) and len(fold(text)) > 12
                for r in meta["references"]
            ):
                continue
            if r"\quad" in left or "=" in left or re.search(r"\d\s*[x×+]\s*", left):
                continue
        if re.search(r"(?i)(?:conven[çc][ãa]o|acordo|trait[ée]) de\s*$", left):
            continue
        if m[0].startswith("Directive (") and re.match(r"\s*\d+", right):
            continue
        if re.search(r"(?i)licen[cs]e\s+[\wÀ-ÿ'-]+\s+$", left) and re.match(r"\s*[–—-]\s*[A-ZÀ-Ý]", right):
            continue
        yield m[0]


def _negative(a, meta, first, items, headings):
    missing_refs = not meta["references"]
    missing_body = not (meta["citation_spans"] or meta["footnote_refs"])
    if not (missing_body or missing_refs):
        return
    pages = list(range(first, a.count + 1))
    native = [l for p in pages for l in a.lines(p)]
    # Check both layers again for undetected sections or citation markers.
    raw = "\n".join(l.text for l in native)
    ocr = "\n".join(b.text for b in items)
    readable = max(len(raw), len(ocr)) > 210
    if missing_refs and "references" not in a.flags:
        uncertain, reason = _reference_findings(a, meta, first, native, items, headings)
        if not readable or uncertain:
            a.flags["references"] = (
                "存在疑似文献表或书目条目，需核对原页。" if readable else "可读文字不足，无法核实文献表。"
            )
        else:
            a.absent(meta, "references", reason, a.language + "_no_bibliography", pages)
    if missing_body and "citations_or_footnotes" not in a.flags:
        marker = re.compile(
            r"\[[1-9]\d{0,2}(?:[-–,; ]+\d{1,3})*\]|"
            r"[A-ZÀ-Ý][\w'’-]{2,}\s+(?:et al\.?\s*)?\((?:19|20)\d\d[a-c]?\)|"
            r"\([A-ZÀ-Ý][\w'’-]{2,},\s*(?:19|20)\d\d"
        )
        printed = Counter(m[0] for b in items for m in marker.finditer(b.text))
        native_marks = Counter(m[0] for m in marker.finditer(raw))
        candidates = [
            b
            for b in items
            if b.kind == "Footnote" and NOTE.match(b.text) or any(_body_hint(b.text, marker, meta))
        ]
        if not readable or candidates or native_marks - printed:
            a.flags["citations_or_footnotes"] = (
                "疑似文内引文或脚注，需核对原页。" if readable else "可读文字不足，无法核实引文或脚注。"
            )
        else:
            span = str(first) if first == a.count else f"{first}–{a.count}"
            a.absent(
                meta,
                "citations_or_footnotes",
                f"核对第 {span} 页正文、页底和文末注，未见独立引文标记或脚注。",
                a.language + "_no_citations_or_notes",
                pages,
            )


def apply(a, meta):
    from .scope import article_pages

    with article_pages(a):
        _apply(a, meta)


def _apply(a, meta):
    from . import citation_review, french_note_callouts, glyphs, page_citations
    from .endnotes import recover
    from .note_quality import select
    from .numbered import repair_series
    from .numbered_links import reconcile
    from .printed_lists import better
    from .reference_columns import repair_columns, repair_interior

    first = _head(a)
    for k in ("references", "citation_spans", "footnote_refs"):
        meta.setdefault(k, [])
    items = list(lib.blocks(a, first))
    journal = fold((meta.get("journal") or {}).get("value") or "")
    if journal and len(journal) > 8:
        items = [
            b
            for b in items
            if not (
                b.line.y >= 0.89 * a.pages[b.page - 1]["h"]
                and len(b.text) < 175
                and fold(b.text).startswith(journal)
                and lib.YEAR.search(b.text)
            )
        ]
    head, found, headings = lib.find(a, items, meta["references"])
    head, found = better(a, items, first, head, found, meta["references"])
    refs = _choose(a, meta, first, head, found)
    recovered = []
    extra_evidence = []
    refs, extra = select(a, items, first, list(refs), meta["footnote_refs"])
    standalone = not refs
    had_endnotes = any(x.get("style") == "footnote" for x in meta.get("references") or [])
    if not extra and standalone and not had_endnotes:
        extra = recover(a, items, first)
    if extra:
        for num, raw, group, is_note in extra:
            if not raw or not group:
                continue
            entry = _entry(
                a,
                raw,
                group,
                note=str(num) if is_note and num is not None else None,
                unnumbered_note=is_note and num is None,
            )
            lines = [b.line for b in group]
            if is_note:
                recovered.append((entry, lines))
                if not standalone:
                    continue
                entry = {**entry, "style": "footnote"}
            elif num is not None:
                entry.update(num=num, style="bracketed" if raw.startswith("[") else "numbered")
            refs.append(entry)
            extra_evidence.append(lines[0])
    ref_uids = {x.get("uid") for x in refs if x.get("uid") and x.get("style") != "footnote"}
    ref_uids.update(b.uid for _, rows in found for b in rows if b.uid)
    notes = _notes(a, meta, first, items, refs, ref_uids, recovered)
    if not refs and notes and not had_endnotes:
        refs = [{**n, "style": "footnote"} for n in notes if _scholarly(n["raw"])]
    changed = refs != meta["references"]
    if changed:
        evidence = (
            ([head.line] if head else []) + [rows[0].line for _, rows in found[:2]] + extra_evidence[:3]
        )
        if not evidence and refs:
            uids = {r.get("uid") for r in refs}
            evidence = [b.line for b in items if b.uid in uids][:3]
        if refs and evidence:
            a.set(meta, "references", refs, evidence, a.language + "_printed_bibliography")
        else:
            meta["references"] = refs
            a.changes["references"] = a.language + "_printed_bibliography"
    topical = head and fold(head.text) == "reference" and head.page < a.count * 0.65
    body = [
        b
        for b in items
        if not head
        or topical
        or b.page < head.page
        or b.page == head.page
        and b.line.y < head.line.y
        and not lib._after(head, b)
    ]
    citations(a, meta, body, changed, first, ref_uids)
    _reference_boundaries(a, meta, items)
    repair_series(a, meta, items, head)
    repair_columns(a, meta, items, head)
    repair_interior(a, meta, items)
    reconcile(a, meta, body, first)
    glyphs.apply(a, meta)
    french_note_callouts.apply(a, meta, first)
    if "citations_or_footnotes" not in a.flags:
        page_citations.apply(a, meta)
    _negative(a, meta, first, items, headings)
    citation_review.apply(a, meta)
