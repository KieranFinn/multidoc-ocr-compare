"""Printed source bands with independent position, language and identity checks."""

import copy
import itertools
import re
import unicodedata

if __package__:
    from . import printed_terms
    from .roman_names import _tail_surname_variants
else:
    import printed_terms
    from roman_names import _tail_surname_variants

RULES = (
    *printed_terms.RULES,
    "numbered_roles",
    "parallel_title",
    "parallel_names",
    "heading_boundary",
    "paired_article_title",
    "paired_article_names",
    "doi_journal",
    "section_label",
    "orcid_byline",
    "framed_summary",
    "framed_terms",
    "column_roster",
    "periodical_span",
    "parallel_imprint",
    "running_byline",
    "column_names",
    "column_summary",
    "column_english",
    "column_terms",
    "column_organizations",
    "adjacent_names",
    "adjacent_title",
    "seasonal_issue",
    "paired_title",
    "paired_names",
)
SEP = r"[․·•⋅∙ㆍ・･‧▪]"
HEAD = re.compile(r"^\s*((?:[가-힣]{2,4}" + SEP + r"\s*){1,6}[가-힣]{2,4})\s*/\s*(.{6,})$")
TERM = re.compile(r"^\s*(?:주제어|주요어|핵심어)\s*[:：]\s*")
EN_TERM = re.compile(r"(?i)^\s*key\s*words?\s*[:：]\s*")
BAD = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\ue000-\uf8ff\ufffd]|@|https?://|www\.|<table|[,，](?:\s*[,，]){2,}",
    re.IGNORECASE,
)


def key(s):
    return "".join(c for c in unicodedata.normalize("NFKC", str(s or "")).casefold() if c.isalnum())


def line(s):
    return " ".join(s.split())


def value(meta, field):
    row = meta.get(field)
    return row.get("value") if isinstance(row, dict) else row


def new_person(name, page, source):
    return {
        "name": name,
        "roman": None,
        "markers": [],
        "role": None,
        "affiliation": None,
        "uid": None,
        "box": None,
        "page": page,
        "source": "printed_blocks_v1",
        "confidence": {"level": "low", "source": "printed_blocks_v1"},
        "evidence": {
            "page": page,
            "printed_name": {"page": page, "name": name},
            "line": source,
        },
    }


def imprint(meta, pages, count, offer):
    """Prefer an explicit article range to page numbers restarting at one."""
    front = pages.get(1, "")
    journal = value(meta, "journal")
    if not journal or len(key(journal)) < 3:
        return
    ranges = list(
        re.finditer(
            r"(?m)^([^\n]{3,80})\n[ \t]*제\s*(\d{1,3})\s*권\s*제\s*(\d{1,2})\s*호\s*"
            r"((?:19|20)\d\d)년\s*(?:0?[1-9]|1[0-2])월[.]?\s*pp?\.\s*(\d{1,4})\s*[-~∼～–]\s*(\d{1,4})[ \t]*$",
            front,
        )
    )
    if len(ranges) == 1:
        m = ranges[0]
        first, last = int(m[5]), int(m[6])
        if (
            key(m[1]) == key(journal)
            and first > 1
            and last - first + 1 == count >= 4
            and str(value(meta, "pages")) == f"1-{count}"
            and [str(value(meta, f)) for f in ("volume", "issue", "year")] == list(m.groups()[1:4])
        ):
            offer(
                "periodical_span",
                "pages",
                f"{first}-{last}",
                1,
                {"imprint": m[0], "pdf_pages": count},
            )

    hits = list(
        re.finditer(
            r"(?im)^([^\n]{6,110}?)\s+ISSN\s*[:：]?\s*\d{4}-\d{3}[\dX][^\n]*\n\s*"
            r"Vol\.\s*(\d{1,3})\s*,\s*No\.\s*(\d{1,2})[.,]?\s+([A-Z]{3,9})\s+((?:19|20)\d{2})"
            r"\s*[ⓒ©][^\n]*\b\5\b",
            front[:520],
        )
    )
    if len(hits) != 1 or key(hits[0][1]) != key(journal):
        return
    m = hits[0]
    repeat = {}
    for pg, text in pages.items():
        if pg <= 1 or not text.strip():
            continue
        h = text.strip().splitlines()[0]
        if key(h) == key(str(first_folio(meta, pg)) + journal + m[4] + m[5]):
            repeat[pg] = h
    if len(repeat) < 2 or not any(i <= 4 for i in repeat):
        return
    if any(str(value(meta, f) or number) != number for f, number in (("volume", m[2]), ("issue", m[3]))):
        return
    for f, v in (("year", m[5]), ("volume", m[2]), ("issue", m[3])):
        if not value(meta, f) or (f == "year" and str(value(meta, f)) != v):
            offer("parallel_imprint", f, int(v), 1, {"imprint": m[0], "repeated": repeat})


def first_folio(meta, page):
    m = re.fullmatch(r"(\d+)[–-]\d+", str(value(meta, "pages")))
    return int(m[1]) + page - 1 if m else -1


def column_block(meta, pages):
    """Names on the running head must recur in exactly that order under the full title."""
    title = key(value(meta, "title"))
    if len(title) < 9:
        return
    found = {}
    for number, text in pages.items():
        if number <= 1 or not text.strip():
            continue
        first = text.strip().splitlines()[0]
        m = HEAD.fullmatch(first)
        if not m or key(m[2]) != title:
            continue
        names = tuple(re.split(SEP + r"\s*", m[1]))
        if len(set(names)) == len(names):
            found.setdefault(names, {})[number] = first
    if len(found) != 1:
        return
    names, headers = next(iter(found.items()))
    rows = [s.strip() for s in pages.get(1, "").splitlines() if s.strip()]
    positions = [
        i
        for i, t in enumerate(rows[:16])
        if key(t) == "".join(names) and re.fullmatch(r"[가-힣 \t*†‡․·ㆍ∙]{4,110}", t)
    ]
    if len(positions) != 1:
        return
    i = positions[0]
    if not any(key("".join(rows[start:i])) == title for start in range(max(0, i - 6), i)):
        return
    if not (
        re.search(r"[†‡]", rows[i])
        and "교신저자" in pages[1]
        and any("교신저자" in s and any(name in key(s) for name in names) for s in rows[i + 2 :])
    ):
        return
    if not any(re.search("대학교|대학원|병원|학과", x) for x in rows[i + 1 : i + 3]):
        return
    return (
        list(names),
        rows,
        i,
        {"line": rows[i], "head_pages": headers, "names": list(names)},
    )


def column_local(rows, index, size):
    labels = [j for j, s in enumerate(rows) if TERM.match(s)]
    if len(labels) != 1 or labels[0] < index + 4:
        return
    end = labels[0]
    roles = re.compile(
        r"(?:석사(?:졸업생?|과정|수료|재학)?|박사(?:졸업생?|과정|수료|재학)?|(?:조|부|정|연구|겸임)?교수(?:/소장)?|대학원생|임상심리전문가|연구원)"
    )
    candidates = []
    for j in range(index + 2, min(index + 6, end)):
        text = re.sub(r"\s+", "", rows[j])
        if len(roles.findall(text)) == size and not roles.sub("", text):
            candidates.append(j)
    if len(candidates) != 1:
        return
    start = candidates[0] + 1
    body = "\n".join(rows[start:end])
    if (
        len(re.findall("[가-힣]", body)) < 100
        or not 165 <= len(body) <= 3100
        or not body.endswith(("다.", "다。"))
        or BAD.search(body)
        or re.search(r"[†‡*]|교신저자|논문접수|참고문헌", body)
    ):
        return
    # Never split an unspaced Hangul word at a hard line break.
    cleaned = line(re.sub(r"(?<=[가-힣])\n(?=[가-힣])", "", body))
    return cleaned, rows[end], rows[index + 1 : start]


def english_pages(meta, count):
    pages = [n for n in (count, count - 1, count - 2) if n > 1]
    anchor = (meta.get("title_en") or {}).get("page")
    if isinstance(anchor, int) and max(2, count - 6) <= anchor <= count and anchor not in pages:
        pages.append(anchor)
    return pages


def english_column(meta, pages, count, names):
    title = key(value(meta, "title_en"))
    if len(title) < 15:
        return
    candidates = []
    for page in english_pages(meta, count):
        text = re.sub(
            r"(?im)^([1-9]\))[ \t]*\n(?=(?:Department|College|Graduate|School|University|Division|Institute|Center)\b)",
            r"\1 ",
            pages.get(page, ""),
        )
        rows = [s.strip() for s in text.splitlines() if s.strip()]
        ends = [i for i, s in enumerate(rows) if EN_TERM.match(s)]
        if len(ends) != 1:
            continue
        end = ends[0]
        heads = [i for i in range(1, min(end, 12)) if key("".join(rows[:i])).endswith(title)]
        if not heads:
            continue
        start = max(heads)
        # Require a whole numbered author list followed by the first numbered department.
        departments = [
            i
            for i in range(start + 1, min(end, start + 14))
            if re.match(
                r"^1\)\s*(?:Department|College|Graduate|School|University|Division|Institute|Center)\b",
                rows[i],
                re.IGNORECASE,
            )
        ]
        if len(departments) != 1:
            continue
        pos = departments[0]
        group = " ".join(rows[start:pos]).strip(" *")
        if re.search(r"[가-힣@]|[^\x00-\x7f†‡’]", group):
            continue
        parts = re.split(r"\s*([1-9])\)\s*[†‡]?\s*", group)
        roman = parts[:-1:2]
        markers = parts[1::2]
        if (
            parts[-1]
            or len(roman) != len(names)
            or len(set(roman)) != len(roman)
            or not all(valid_person(s) for s in roman)
            or set(markers) != {str(i) for i in range(1, len(set(markers)) + 1)}
        ):
            continue
        dept = rows[pos:end]
        ids = [s[0] for s in dept if re.match(r"^[1-9]\)", s)]
        if ids != sorted(set(markers)):
            continue
        body = ""
        if all(
            re.match(
                r"^\d\)\s*(?:Department|College|Graduate|School|University|Division|Institute|Center)\b",
                s,
                re.IGNORECASE,
            )
            and re.search(r"University|College|Hospital|Institute", s, re.IGNORECASE)
            for s in dept[: len(ids)]
        ):
            prose = dept[len(ids) :]
            if prose and re.match(
                r"^(?:This |The |In |It |Previous |Recent |We |Although |Despite |A |An |As |Drug |Social )",
                prose[0],
            ):
                trial = line(" ".join(prose))
                if (
                    250 <= len(trial) <= 3950
                    and trial.endswith(".")
                    and not BAD.search(trial)
                    and not re.search(
                        r"[가-힣*†‡]|university|Professor|\d\)\s*Department",
                        trial,
                        re.IGNORECASE,
                    )
                ):
                    body = trial
        candidates.append(
            (
                roman,
                page,
                body,
                {"line": group, "departments": ids, "key_line": rows[end]},
            )
        )
    if len(candidates) == 1:
        return candidates[0]


def valid_person(s):
    return bool(
        re.fullmatch(r"[A-Z][A-Za-z'’-]+(?:,? [A-Za-z][A-Za-z'’-]*){1,3}", s)
        and 4 <= len(key(s)) <= 38
        and not re.search(
            r"(?i)\b(?:university|college|department|professor|abstract|keywords?|the|or|of|and|for|on|from|with|in|study|international|research)\b",
            s,
        )
    )


def words_after_label(rows, pattern=TERM):
    hits = [i for i, row in enumerate(rows) if pattern.match(row)]
    if len(hits) != 1:
        return
    j = hits[0]
    text = pattern.sub("", rows[j]).strip()
    if not text or text[-1] in ",，.;:、" or BAD.search(text):
        return
    if j + 1 < len(rows) and not re.match(
        r"^(?:[*†‡※]|교신저자|Corresponding|[ⓒ©]|Tel\b|[가-힣]{2,5}\s*[:：]|이 논문|본 연구는|논문접수|[0-9]+\))",
        rows[j + 1],
    ):
        return
    terms = [s.strip() for s in re.split("[,，]", text)]
    if (
        3 <= len(terms) <= 12
        and len(set(terms)) == len(terms)
        and all(
            2 <= len(t) <= 50 and re.search("[가-힣]", t) and t.count("(") == t.count(")") for t in terms
        )
    ):
        return terms, rows[j]


def row_names(meta, names, rows, index, evidence, english, align_orgs):
    old = meta.get("authors") or []
    if any(
        not isinstance(a, dict) or (a.get("affiliation") and not isinstance(a["affiliation"], str))
        for a in old
    ):
        return
    unique = {a.get("name"): a for a in old}
    romans = [a["roman"] for a in old if a.get("roman")]
    if english and any(key(r) not in {key(s) for s in english[0]} for r in romans):
        return
    # A partial old byline often attaches the first Latin name to the last
    # native author. Do not carry that association into an expanded roster.
    if not english and romans and [a.get("name") for a in old] != names:
        return
    if any(
        a.get("affiliation")
        and a.get("name") not in names
        and not any(key(a["affiliation"]) in key(org) for org in meta.get("affiliations") or [])
        and not (
            evidence.get("columns")
            and a["name"] in rows[index + 2].split()
            and key(a["name"] + " " + a["affiliation"]) == key(rows[index + 2])
        )
        for a in old
    ):
        return
    proof = dict(evidence)
    if english:
        en_names, pg, _, details = english
        proof["english"] = dict(details, page=pg, names=en_names)
    people = []
    for i, name in enumerate(names):
        person = copy.deepcopy(unique.get(name) or new_person(name, 1, rows[index]))
        if english and person.get("roman") != en_names[i]:
            person["roman"] = en_names[i]
            person.setdefault("evidence", {})["printed_name_en"] = {
                "page": pg,
                "name": en_names[i],
            }
        old_aff = person.get("affiliation") or ""
        school_row = rows[index + 1].split()
        dep_row = rows[index + 2].split()
        if (
            align_orgs
            and (
                old_aff.count("대학교") >= 2
                or (evidence.get("columns") and (not old_aff or old_aff in school_row))
            )
            and len(school_row) == len(dep_row) == len(names)
            and all(re.fullmatch(r"[가-힣]{2,15}(?:대학교|병원)", t) for t in school_row)
            and all(re.fullmatch(r"[가-힣․·]{2,20}(?:학과|학부|대학원)", t) for t in dep_row)
        ):
            person["affiliation"] = school_row[i] + " " + dep_row[i]
            proof["column_affiliations"] = [rows[index + 1], rows[index + 2]]
        people.append(person)
    return people, proof


def bilingual_columns(meta, pages, count, offer, disabled, units, page_reader):
    block = column_block(meta, pages)
    source_rule = "running_byline"
    if not block and "column_roster" not in disabled and units and pages.get(1):
        block = abbreviated_block(meta, pages, units)
        source_rule = "column_roster"
    if not block:
        return
    names, rows, i, evidence = block
    if page_reader and ("column_names" not in disabled or "column_english" not in disabled):
        pages = dict(pages)
        for pg in english_pages(meta, count):
            if pg not in pages:
                pages[pg] = page_reader(pg)
    english = english_column(meta, pages, count, names) or shared_department(meta, pages, count, names)
    use_english = english if "column_names" not in disabled else None
    if source_rule not in disabled or [a.get("name") for a in meta.get("authors") or []] == names:
        roster = row_names(
            meta,
            names,
            rows,
            i,
            evidence,
            use_english,
            "column_organizations" not in disabled,
        )
        if roster:
            people, proof = roster
            rule = (
                source_rule
                if [a.get("name") for a in meta.get("authors") or []] != names
                else "column_names"
            )
            offer(rule, "authors", people, 1, proof)
    old_terms = meta.get("keywords") or []
    if not old_terms or (old_terms == meta.get("keywords_en") and not re.search("[가-힣]", str(old_terms))):
        words = words_after_label(rows)
        if words:
            offer(
                "column_terms",
                "keywords",
                words[0],
                1,
                {"label": words[1], "byline": rows[i]},
            )
    local = column_local(rows, i, len(names))
    if local:
        body, label, affiliations = local
        prior = value(meta, "abstract") or ""
        if (
            not re.search("[가-힣]", prior)
            or key(prior) == key(value(meta, "abstract_en"))
            or key(body)[:42] in key(prior)[:250]
            or key(prior)[:42] in key(body)[:220]
        ):
            offer(
                "column_summary",
                "abstract",
                body,
                1,
                {
                    "above": affiliations,
                    "key_line": label,
                    "start": body[:50],
                    "end": body[-50:],
                },
            )
        # If the repeated institution cells were joined or a contact line
        # was swallowed, retain each distinct school and department in order.
        orgs = meta.get("affiliations") or []
        first = affiliations[0].split()
        second = affiliations[1].split() if len(affiliations) == 3 else []
        if (
            len(first) == len(names) == len(second)
            and all(re.fullmatch(r"[가-힣]{2,15}(?:대학교|병원)", a) for a in first)
            and all(re.fullmatch(r"[가-힣․·]{2,20}(?:학과|학부|대학원)", a) for a in second)
            and all(isinstance(a, str) for a in orgs)
            and any(re.search(r"(?i)corresponding|대학교 .+대학교|^학과$|석사과정", s) for s in orgs)
            and not any(
                a.get("affiliation") and not re.search("대학교|병원", a["affiliation"])
                for a in meta.get("authors") or []
            )
        ):
            org_values = list(dict.fromkeys(f"{a} {b}" for a, b in zip(first, second)))
            offer(
                "column_organizations",
                "affiliations",
                org_values,
                1,
                {
                    "rows": affiliations,
                    "names": names,
                    "per_column": list(zip(first, second)),
                },
            )
    if english and english[2]:
        _, pg, body, detail = english
        prior = value(meta, "abstract_en") or ""
        if not prior or (
            key(body)[:52] in key(prior)[:650]
            and (key(body)[-28:] in key(prior) or key(prior)[-32:] in key(body))
        ):
            offer(
                "column_english",
                "abstract_en",
                body,
                pg,
                dict(detail, start=body[:50], end=body[-50:]),
            )


def family_agrees(name, roman):
    tokens = re.findall("[a-z]+", roman.lower())
    variants = _tail_surname_variants(name) or set()
    return bool(tokens and {tokens[0], tokens[-1]} & variants)


def parse_people(text, names):
    """Read whole marked rows, stopping on a missing, ambiguous or unmatched author."""
    if len(text) > 420 or "@" in text or "://" in text or not text:
        return
    marker = re.sub(r"(\d+)\)", r"\1", text)
    row = line(
        re.sub(
            r"(?<=[a-zA-Z])(?:\s*\d{1,2}(?:,\d{1,2})*)?[*†‡]*\s*(?=[,․·•⋅∙ㆍ・･‧▪]|$)",
            "",
            marker,
        )
    )
    row = re.sub(r"\s+([,․·•⋅∙ㆍ・･‧▪])", r"\1", row)
    if re.search(r"[가-힣\d*†‡]", row):
        return
    options = [re.split(SEP, row), re.split(r"\s*,\s*|\s+and\s+", row)]
    if ";" in row:
        options.append(row.split(";"))
    exact = set()
    for option in options:
        parts = tuple(line(s) for s in option)
        if len(parts) != len(names) or len(set(parts)) != len(parts):
            continue
        if all(valid_person(r) and family_agrees(name, r) for name, r in zip(names, parts)):
            exact.add(parts)
    if len(exact) == 1:
        return list(next(iter(exact)))


def attached_byline(meta, pages, count):
    """Require full English title, independently printed Korean roster and a complete adjacent byline."""
    authors = meta.get("authors") or []
    names = [p.get("name") or "" for p in authors]
    if (
        not 1 <= len(names) <= 12
        or len(set(names)) != len(names)
        or not all(re.fullmatch("[가-힣]{2,4}", name) for name in names)
    ):
        return
    old = value(meta, "title_en") or ""
    title = key(old)
    if len(title) < 16 or not re.search("[A-Za-z]", old) or len(old) > 460:
        return
    front = pages.get(1, "")[:1450]
    native = next(
        (s for s in front.splitlines() if re.sub("[^가-힣]", "", s) == "".join(names) and len(s) <= 300),
        None,
    )
    if not native:
        return
    found = {}
    for pg in sorted({1, count, count - 1, count - 2}):
        if pg not in pages:
            continue
        lines = [s.strip() for s in pages[pg].splitlines() if s.strip()][:32]
        for start in range(min(len(lines), 32)):
            if not key(lines[start]) or not title.startswith(key(lines[start])[:12]):
                continue
            for end in range(start + 1, min(start + 7, len(lines))):
                group = lines[start:end]
                printed = line(" ".join(group))
                if not 16 <= len(key(printed)) <= len(title) or not title.startswith(key(printed)):
                    continue
                if re.search(r"[가-힣]|[<>{}]|@|https?://", printed):
                    continue
                for width in range(1, min(4, 1 + len(lines) - end)):
                    source = lines[end : end + width]
                    row = " ".join(source)
                    # A single line may have a second copy of the Korean names
                    # before the corresponding English names.
                    if re.search("[가-힣]", row):
                        bilingual = re.fullmatch(r"([가-힣 *†‡․·•⋅∙ㆍ・･‧▪,]+)\s+([A-Z].+)", row)
                        if not bilingual or key(bilingual[1]) != "".join(names):
                            continue
                        row = bilingual[2]
                    if width > 1 and not all(
                        a.endswith(",") or b.startswith(",") for a, b in itertools.pairwise(source)
                    ):
                        continue
                    roman = parse_people(row, names)
                    if not roman:
                        continue
                    if any(
                        person.get("roman") and key(person["roman"]) != key(rom)
                        for person, rom in zip(authors, roman)
                    ):
                        continue
                    suffix = title[len(key(printed)) :]
                    clean_suffix = "".join(c for c in suffix if not c.isdigit())
                    if suffix and clean_suffix != key(" ".join(roman)):
                        continue
                    if len(roman) == 1 and not (
                        re.search(r"[*†‡]|\d", " ".join(source))
                        or re.match(
                            r"(?i)^(?:this (?:study|paper|article)|the purpose|abstract\b|[(]?(?:division|department|university|institute|professor)\b)",
                            " ".join(lines[end + width : end + width + 2]),
                        )
                    ):
                        continue
                    if len({n[0] for n in names}) < len(names) and not re.search(
                        r"\d|[*†‡]", " ".join(source)
                    ):
                        continue
                    if suffix:
                        ends = [
                            i
                            for i in range(1, len(old))
                            if old[i].isspace() and key(old[:i]) == key(printed)
                        ]
                        if not ends:
                            continue
                        clean = old[: ends[0]].strip()
                    else:
                        clean = old
                    proof = {
                        "title_lines": group,
                        "line": row,
                        "byline": roman,
                        "front": native,
                    }
                    found[clean, tuple(roman)] = (clean, roman, pg, proof)
    if len(found) == 1:
        return next(iter(found.values()))


def reconcile(meta, pages, count, change, changes, disabled, units=None, page_reader=None):
    def offer(rule, field, new, page, evidence, *, unit=None):
        if field in changes or rule in disabled:
            return
        if field in ("authors", "affiliations") and meta.get("abstain"):
            return
        change(
            rule,
            field,
            new,
            page,
            dict(evidence, version="printed_blocks_v1"),
            unit=unit,
        )

    front = pages.get(1, "")
    if not front or not any(rule not in disabled for rule in RULES):
        return
    journal_band(meta, front, offer)
    mirrored_header(meta, front, offer)
    if units:
        anchored_title(meta, front, units, offer)
        if "title_en" not in changes:
            heading_boundary(meta, front, units, offer)
        orcid_roster(meta, front, units, offer)
    imprint(meta, pages, count, offer)
    seasonal_year(meta, pages, offer)
    apply_header(meta, pages, offer)
    parallel_line(meta, front, offer)
    apply_framed(meta, pages, offer)
    printed_terms.reconcile(meta, pages, units, offer, disabled)
    bilingual_columns(meta, pages, count, offer, disabled, units, page_reader)
    if not meta.get("abstain"):
        result = attached_byline(meta, pages, count)
        if result:
            title, roman, page, proof = result
            offer("adjacent_title", "title_en", title, page, proof)
            if "adjacent_names" not in disabled:
                people = copy.deepcopy(meta.get("authors") or [])
                for author, name in zip(people, roman):
                    if not author.get("roman"):
                        author["roman"] = name
                        author.setdefault("evidence", {})["printed_name_en"] = {
                            "page": page,
                            "name": name,
                        }
                offer("adjacent_names", "authors", people, page, proof)


def seasonal_year(meta, pages, offer):
    """The issue year must be printed beside the journal, not just a submission date."""
    journal = key(value(meta, "journal"))
    if (
        len(journal) < 4
        or not isinstance(meta.get("year"), dict)
        or (meta["year"].get("confidence") or {}).get("source") != "regex"
    ):
        return
    printed = {}
    for pg, text in pages.items():
        if pg <= 1 or not text.strip():
            continue
        heading = text.strip().splitlines()[0]
        m = re.fullmatch(
            r"(\d{1,4})\s*[∙·•⋅]\s*([가-힣 ]{4,35})\s*\(((?:19|20)\d\d)년\s*(봄|여름|가을|겨울)호\)",
            heading,
        )
        if m and key(m[2]) == journal:
            printed[pg] = (m[3], m[4], heading)
    if not printed or len({(a, b) for a, b, _ in printed.values()}) != 1:
        return
    year = next(iter(printed.values()))[0]
    confirmation = re.findall(r"게재확정일\s*[:：]\s*((?:19|20)\d\d)년", pages.get(1, ""))
    if confirmation == [year] and str(value(meta, "year")) != year:
        offer(
            "seasonal_issue",
            "year",
            int(year),
            min(printed),
            {
                "headers": {i: row[2] for i, row in printed.items()},
                "front_acceptance_year": year,
            },
        )


def paired_header(meta, front):
    """Match two complete bylines via their independent affiliation markers."""
    split = re.split(r"(?m)^[ \t]*요[ ]*약\s+", front)
    if len(split) != 2 or not re.search(r"(?im)^\s*abstract\s+", split[1]):
        return
    top = [s.strip() for s in split[0].splitlines() if s.strip()]
    if len(top) > 40:
        return
    title = key(value(meta, "title"))
    if len(title) < 8:
        return
    native = re.compile(r"([가-힣]{2,4})\s*(\d?[*]?)")
    latin = re.compile(r"([A-Z][A-Za-z'’-]+(?: [A-Za-z][A-Za-z'’-]*){1,3})\s*(\d?[*]?)")
    matched = []
    for i, row in enumerate(top):
        if not key("".join(top[:i])).endswith(title):
            continue
        parts = [native.fullmatch(s.strip()) for s in row.split(",")]
        if not 1 <= len(parts) <= 9 or not all(parts):
            continue
        markers = [m[2] for m in parts]
        names = [m[1] for m in parts]
        if (
            not all(markers)
            or len(set(names)) != len(names)
            or sum("*" in m for m in markers) != 1
            or (
                len(names) > 1
                and [m.strip("*") for m in markers] != [str(j + 1) for j in range(len(names))]
            )
        ):
            continue
        for j in range(i + 3, len(top) - 1):
            romans = [latin.fullmatch(s.strip()) for s in top[j].split(",")]
            if not all(romans) or [m[2] for m in romans] != markers:
                continue
            english = [m[1] for m in romans]
            if len(set(english)) != len(names) or not all(valid_person(r) for r in english):
                continue
            if not re.search(
                r"(?i)University|Department|College|Professor|Institute|School",
                " ".join(top[j + 1 :]),
            ):
                continue
            if not any(re.search(r"대학|연구소|교수|학부|학과|학생", t) for t in top[i + 1 : j - 1]):
                continue
            if len(names) == 1 and not (
                family_agrees(names[0], english[0])
                or re.search(r"교신저자\s*[:：]\s*" + re.escape(names[0]) + r"\s*\(", front)
            ):
                continue
            k = j
            while k > i + 1 and not re.search("[가-힣]", top[k - 1]) and re.search("[A-Za-z]", top[k - 1]):
                k -= 1
            if not (i + 1 < k < j and re.search("[가-힣]", top[k - 1]) and j - k <= 5):
                continue
            en_title = line(" ".join(top[k:j]))
            if (
                not 16 <= len(key(en_title)) <= 290
                or BAD.search(en_title)
                or re.search(
                    r"(?i)^(?:Key Words|Abstract|Professor|Student|Department)\b",
                    en_title,
                )
                or en_title.count("(") != en_title.count(")")
            ):
                continue
            matched.append(
                (
                    names,
                    english,
                    en_title,
                    {
                        "line": row,
                        "byline": top[j],
                        "markers": markers,
                        "title_lines": top[k:j],
                        "native_affiliation": top[i + 1 : k],
                    },
                )
            )
    if len(matched) == 1:
        return matched[0]


def apply_header(meta, pages, offer):
    front = pages.get(1, "")
    result = paired_header(meta, front)
    if not result:
        return
    native, english, title, proof = result
    old = value(meta, "title_en") or ""
    polluted = bool(re.match(r"(?i)^key[ -]*words?\s*[:：]", old) and key(old) in key(front))
    if (
        not old
        or polluted
        or (
            key(old).startswith(key(title))
            and re.sub(r"\d", "", key(old)[len(key(title)) :]) == key("".join(english))
        )
    ):
        offer("paired_title", "title_en", title, 1, proof)
    orgs = numbered_organizations(meta, proof, front)
    if orgs:
        offer("numbered_roles", "affiliations", orgs[0], 1, orgs[1])
    authors = meta.get("authors") or []
    existing = [a.get("name") for a in authors]
    # The two marked rows must bind to the entire roster, in the printed order.
    if existing != native or any(
        a.get("roman") and key(a["roman"]) != key(r) for a, r in zip(authors, english)
    ):
        return
    people = copy.deepcopy(authors)
    for person, roman in zip(people, english):
        if not person.get("roman"):
            person["roman"] = roman
            person.setdefault("evidence", {})["printed_name_en"] = {
                "page": 1,
                "name": roman,
                "markers": proof["markers"],
            }
    offer("paired_names", "authors", people, 1, proof)


def stacked_people(row, names, prior=()):
    words = row.split()
    if len(words) > 18 or not 2 <= len(names) <= 5 or len({a[0] for a in names}) != len(names):
        return
    answers = []

    def match(offset, picked):
        if len(picked) == len(names):
            if offset == len(words):
                answers.append(picked)
            return
        rich = _tail_surname_variants(names[len(picked)]) or set()
        for width in (2, 3, 4):
            part = words[offset : offset + width]
            if (
                len(part) != width
                or (
                    part[-1].lower() not in rich
                    and not (
                        not rich
                        and len(names) == 2
                        and len(prior) == 1
                        and key(" ".join(part)) == key(prior[0])
                        and bool(_tail_surname_variants(names[1 - len(picked)]))
                    )
                )
                or not valid_person(" ".join(part))
            ):
                continue
            match(offset + width, picked + [" ".join(part)])

    match(0, [])
    if len(answers) == 1:
        return answers[0]


def shared_department(meta, pages, count, names):
    title = key(value(meta, "title_en"))
    if len(title) < 16:
        return
    options = []
    for pg in english_pages(meta, count):
        rows = [s.strip() for s in pages.get(pg, "").splitlines() if s.strip()]
        for i, r in enumerate(rows[:13]):
            if i < 2 or not key("".join(rows[:i])).endswith(title):
                continue
            prior = [a["roman"] for a in meta.get("authors") or [] if a.get("roman")]
            roman = stacked_people(r.strip("† "), names, prior)
            if not roman:
                continue
            remaining = [s for s in rows[i + 1 :] if s not in ("†", "‡")]
            if not remaining or not re.match(
                r"(?i)^(?:Department of|[A-Za-z -]+ University\b)", remaining[0]
            ):
                continue
            if not any(EN_TERM.match(w) for w in remaining):
                continue
            body = ""
            off = 1
            if (
                len(remaining) > 1
                and re.search(r"(?i)\b(?:professor|student|graduate)\b", remaining[1])
                and len(remaining[1]) < 88
            ):
                off += 1
            end = next(j for j, w in enumerate(remaining) if EN_TERM.match(w))
            text = line(" ".join(remaining[off:end]))
            if (
                re.match(r"^(?:The |This |We |In |As |Although |Parent-child )", text)
                and text.endswith(".")
                and 250 <= len(text) <= 3950
                and not BAD.search(text)
                and not re.search(r"[가-힣*†‡]|university|professor|Department", text, re.IGNORECASE)
            ):
                body = text
            options.append(
                (
                    roman,
                    pg,
                    body,
                    {"line": r, "department": remaining[0], "key_line": remaining[end]},
                )
            )
    if len(options) == 1:
        return options[0]


FRAMED = re.compile(
    r"(?m)^[ \t]*(?:<{1,2}[ \t]*(?:(?:국문|한글)[ \t]*)?(?:초[ \t]*록|요[ \t]*약)[ \t]*>{1,2}"
    r"|〈[ \t]*(?:초[ \t]*록|요[ \t]*약)[ \t]*〉|▮[ \t]*국문초록|요[ \t]+약)[ \t]*$"
)
END_LABEL = re.compile(
    r"(?m)^[ \t]*(?:[▪●▮]?[ \t]*(?:주[ \t]*제[ \t]*어|키워드|핵심용어|핵심어|주요어)[ \t]*[:：]"
    r"|<[ \t]*주제어[ \t]*>)[ \t]*"
)


def framed_rows(meta, pages):
    sections = []
    for pg in (1, 2, 3):
        text = pages.get(pg, "")
        heads, ends = list(FRAMED.finditer(text)), list(END_LABEL.finditer(text))
        if len(heads) != 1 or len(ends) != 1:
            continue
        start, end = heads[0], ends[0]
        if start.end() >= end.start() or start[0].count("<") != start[0].count(">"):
            continue
        if pg == 3 and not (
            text[: start.start()].strip() == "" and "핵심용어" in end[0] and not pages.get(2, "").strip()
        ):
            continue
        body = text[start.end() : end.start()].strip()
        if (
            not 150 <= len(body) <= 3600
            or len(re.findall("[가-힣]", body)) < 95
            or not body.endswith(("다.", "다。"))
            or BAD.search(body)
            or re.search(
                r"(?m)^[ \t]*[Ⅰ①▶●*†‡]|교신저자|접수일|참고문헌|[가-힣]ž[가-힣]|(?:^|\n)\s*목\s*차",
                body,
            )
            or (len(key(value(meta, "title"))) >= 8 and key(body).startswith(key(value(meta, "title"))))
        ):
            continue
        tail = text[end.end() :].strip()
        if not re.match(r"[가-힣A-Za-z0-9‘“「『(]", tail):
            continue
        sections.append((pg, body, tail, start[0].strip(), end[0].strip()))
    if len(sections) == 1:
        return sections[0]


def framed_terms(tail):
    rows = [s.strip() for s in tail.splitlines() if s.strip()]
    if not rows:
        return
    end = 1
    if rows[0].endswith((",", "，")) and len(rows) > 1:
        end = 2
    if end < len(rows) and not re.match(
        r"^(?:[*†‡※]|교신저자|[1-9][.)]|[ⓒ©]|주저자|논문접수|제1저자|본 논문|이 논문)",
        rows[end],
    ):
        return
    raw = " ".join(rows[:end])
    if (
        len(raw) > 265
        or BAD.search(raw)
        or raw[-1] in "，,;.:、"
        or re.search(r"[*†‡<>]|교신저자|접수일|대학교", raw)
    ):
        return
    terms = [s.strip() for s in re.split("[,，]", raw)]
    if (
        3 <= len(terms) <= 12
        and len(set(terms)) == len(terms)
        and all(1 < len(s) <= 52 and s.count("(") == s.count(")") for s in terms)
        and sum(bool(re.search("[가-힣]", s)) for s in terms) >= 2
    ):
        return terms, raw


def apply_framed(meta, pages, offer):
    slot = framed_rows(meta, pages)
    if not slot:
        return
    pg, body, tail, head, label = slot
    prior = value(meta, "abstract") or ""
    a, b = key(prior), key(body)
    proof = {"heading": head, "label": label, "start": body[:46], "end": body[-46:]}
    if (
        not a
        or not re.search("[가-힣]", prior)
        or (
            len(a) > 60
            and (a[:34] in b[:180] or b[:34] in a[:240])
            and (a[-36:] in b or b[-36:] in a or a in b or b in a)
        )
    ):
        cleaned = line(re.sub(r"(?<=[가-힣])\n(?=[가-힣])", "", body))
        if a != b and not (
            a
            and len(a) == len(b)
            and re.search("[0-9]", a)
            and re.findall(r"\d+", a) != re.findall(r"\d+", b)
        ):
            offer("framed_summary", "abstract", cleaned, pg, proof)
    terms = framed_terms(tail)
    old = meta.get("keywords") or []
    if terms and (not old or (old == meta.get("keywords_en") and not re.search("[가-힣]", str(old)))):
        offer("framed_terms", "keywords", terms[0], pg, dict(proof, raw=terms[1]))


def abbreviated_block(meta, pages, units):
    """An abbreviated running head alone never determines the other authors."""
    front = pages[1]
    title = key(value(meta, "title"))
    if len(title) < 10 or "교신저자" not in front or "†" not in front:
        return
    repeated = {}
    for pg, text in pages.items():
        if pg <= 1 or not text.strip():
            continue
        h = text.strip().splitlines()[0]
        match = re.fullmatch(r"([가-힣]{2,4})\s+등\s*/\s*(.{8,})", h)
        if match and key(match[2]) == title:
            repeated[pg] = (match[1], h)
    if not repeated or len({v[0] for v in repeated.values()}) != 1:
        return
    lead = next(iter(repeated.values()))[0]
    rows = [s.strip() for s in front.splitlines() if s.strip()]
    candidates = {}
    for u in units(1)[:12]:
        for reading in u.get("readings") or []:
            raw = reading.get("text") or ""
            groups = re.findall(
                r"(?m)^[ \t]*([가-힣](?:[ \t]*[가-힣]){1,3})[*†‡]*[ \t]*\n[ \t]*"
                r"([가-힣]+(?:대학교|병원))\s*\n[ \t]*([가-힣․·]+(?:학과|학부|대학원))\s*\n",
                raw,
            )
            if not 4 <= len(groups) <= 7:
                continue
            native, schools, depts = zip(*groups)
            names = tuple(key(a) for a in native)
            if names[0] != lead or len(set(names)) != len(names):
                continue
            for i in range(1, min(14, len(rows) - 3)):
                if (
                    key(rows[i]) != "".join(names)
                    or tuple(rows[i + 1].split()) != schools
                    or tuple(rows[i + 2].split()) != depts
                    or not key("".join(rows[:i])).endswith(title)
                ):
                    continue
                if not any(
                    "교신저자" in r and any(name in key(r) for name in names) for r in rows[i + 4 :]
                ):
                    continue
                candidates[names] = (
                    list(names),
                    rows,
                    i,
                    {
                        "line": rows[i],
                        "names": list(names),
                        "head_pages": {pg: h for pg, (_, h) in repeated.items()},
                        "columns": [list(g) for g in groups],
                        "uid": u.get("uid"),
                        "channel": reading.get("ch") or reading.get("channel"),
                    },
                )
    if len(candidates) == 1:
        return next(iter(candidates.values()))


def journal_band(meta, front, offer):
    if value(meta, "journal_en") or not value(meta, "journal"):
        return
    header = re.match(
        r"^([A-Za-z][A-Za-z ,&.:'-]{7,89}?)\s+https?://doi\.org/10\.\d+/[A-Za-z]+\.(\d{4})\.(\d{1,3})\.(\d{1,2})\.(\d{1,4})\s*\n"
        r"\2,\s*Vol\.\s*\3,\s*No\.\s*\4,\s*\5[-–](\d{1,4})\.\s*\n-\s*(\d{1,4})\s*-",
        front,
    )
    if not header or int(header[7]) != int(header[5]) or key(header[1]) != key(value(meta, "journal")):
        return
    if [str(value(meta, k)) for k in ("year", "volume", "issue", "pages")] != [
        header[2],
        header[3],
        header[4],
        str(int(header[5])) + "-" + str(int(header[6])),
    ]:
        return
    offer("doi_journal", "journal_en", header[1], 1, {"header": header[0]})


def anchored_title(meta, front, units, offer):
    primary = value(meta, "title") or ""
    old = value(meta, "title_en") or ""
    if not (
        18 <= len(key(primary)) <= 340
        and re.search("[A-Za-z]", primary)
        and not re.search("[가-힣\u3400-\u9fff]|<[^>]+>", primary)
        and not BAD.search(primary)
    ):
        return
    if not (
        re.fullmatch(
            r"(?i)(?:introduction|correspondence to|conflict of interest|abstract|author contributions)",
            old,
        )
        and re.search(r"(?im)^[ \t]*" + re.escape(old) + r"[ \t]*$", front)
    ):
        return
    src = meta.get("title") or {}
    if src.get("page") != 1 or not src.get("uid") or key(primary) not in key(front):
        return
    blocks = units(1)[:12]
    matches = [
        u
        for u in blocks
        if u.get("uid") == src["uid"]
        and u.get("type") in ("Title", "Section-header")
        and key(primary) in {key(r.get("text")) for r in u.get("readings") or []}
    ]
    if len(matches) != 1:
        return
    unit = matches[0]
    channels = {
        r["ch"] for r in (unit.get("readings") or []) if r.get("ch") and key(r.get("text")) == key(primary)
    }
    if len(channels) < 2:
        return
    offer(
        "section_label",
        "title_en",
        primary,
        1,
        {"uid": unit["uid"], "channels": sorted(channels), "label": old},
        unit=unit,
    )


def alpha_words(s):
    s = re.sub(r"(?i)</?sup>|\b(?:ORCID|ID)\b", " ", s)
    return "".join(c for c in unicodedata.normalize("NFKC", s).casefold() if c.isalpha())


def orcid_roster(meta, front, units, offer):
    old = meta.get("authors") or []
    labels = {
        "check for updates",
        "author contributions",
        "conflict of interest",
        "open access",
        "original article",
    }
    if not any(line(a.get("name") or "").casefold() in labels for a in old):
        return
    if any(a.get("affiliation") or a.get("role") for a in old):
        return
    heads = list(re.finditer(r"(?im)^\s*ORCID iDs\s*\n", front))
    if len(heads) != 1:
        return
    block = front[heads[0].end() :]
    links = list(
        re.finditer(
            r"(?m)^([^\n]+?)\s*\nhttps?://orcid\.org/((?:\d{4}-){3}\d{3}[\dX])[ \t]*$",
            block,
        )
    )
    if (
        not 1 <= len(links) <= 20
        or len(links) != front.count("orcid.org/")
        or links[0].start() != 0
        or len({m[2] for m in links}) != len(links)
        or any(block[a.end() : b.start()].strip() for a, b in itertools.pairwise(links))
    ):
        return
    names = [line(m[1]) for m in links]
    if len(set(names)) != len(names) or not all(
        2 <= len(s.split()) <= 5
        and len(s) <= 52
        and all(c.isalpha() or c in " .-'’" for c in s)
        and not re.search("[가-힣]", s)
        for s in names
    ):
        return
    joined = alpha_words(" ".join(names))
    affiliations = r"(?:department|division|school|faculty|breast|college|endocrine|university|center|centre|institute|hospital)"
    found = []
    for u in units(1)[:14]:
        t = u.get("main_text") or ""
        clean = alpha_words(t)
        if not clean.startswith(joined) or not re.match(affiliations, clean[len(joined) :]):
            continue
        channels = [
            r["ch"]
            for r in u.get("readings") or []
            if r.get("ch") and alpha_words(r.get("text") or "").startswith(joined)
        ]
        if len(set(channels)) >= 2:
            found.append((u, channels))
    if len(found) != 1:
        return
    unit, channels = found[0]
    # Only replace a bogus label or a damaged copy of a name in the verified roster.
    if any(
        line(a.get("name") or "").casefold() not in labels
        and alpha_words(a.get("name") or "") not in {alpha_words(s) for s in names}
        for a in old
    ):
        return
    people = []
    for name in names:
        person = new_person(name, 1, unit["main_text"][: len(joined) + len(names) * 12])
        person.update(uid=unit["uid"], box=unit.get("box"))
        person["evidence"].update(source="orcid_ordered_byline", channels=channels)
        people.append(person)
    offer(
        "orcid_byline",
        "authors",
        people,
        1,
        {
            "names": names,
            "channels": channels,
            "uid": unit["uid"],
            "links_checked": len(links),
            "matched_block": "ORCID iDs",
        },
    )


def heading_boundary(meta, front, units, offer):
    old = value(meta, "title_en") or ""
    if not (22 <= len(old) <= 490 and re.search("[A-Za-z]", old) and not re.search("[가-힣]", old)):
        return
    title = key(old)
    blocks = units(1)[:16]
    answers = {}
    for u, next_unit in itertools.pairwise(blocks):
        if u.get("type") not in ("Section-header", "Title") or next_unit.get("type") != "Text":
            continue
        heading = key(u.get("main_text"))
        if not (18 <= len(heading) < len(title) and title.startswith(heading) and heading in key(front)):
            continue
        channels = sorted(
            {r.get("ch") for r in u.get("readings") or [] if r.get("ch") and key(r.get("text")) == heading}
        )
        if len(channels) < 2:
            continue
        ends = [i for i in range(1, len(old)) if old[i].isspace() and key(old[:i]) == heading]
        if not ends:
            continue
        kept = old[: ends[0]].strip()
        suffix = old[ends[0] :].strip()
        if kept.endswith((",", ":", "/")) or not re.match("[A-Z]", suffix):
            continue
        text = alpha_words(suffix)
        support = alpha_words(next_unit.get("main_text") or "")
        following = support[len(text) :]
        if (
            len(text) < 7
            or text not in alpha_words(front)
            or not support.startswith(text)
            or not re.match(
                r"(?:department|division|college|school|center|university|faculty|institute|professor|assistant|associate|laboratory|graduate)",
                following,
            )
        ):
            continue
        row = unicodedata.normalize("NFKC", suffix)
        row = re.sub(r"\$\s*\^\s*\{[\d, *]+\}\s*\$|</?sup>|[\d*†‡]", "", row)
        parts = [line(x) for x in re.split(SEP + "|,", row)]
        if not parts or not all(valid_person(s) for s in parts):
            continue
        if not re.search(r"[가-힣]", value(meta, "title") or "") or key(value(meta, "title")) not in key(
            front
        ):
            continue
        answers[kept] = (
            u,
            {
                "uid": u["uid"],
                "channels": channels,
                "following": next_unit["uid"],
                "removed": suffix,
            },
        )
    if len(answers) == 1:
        result, (unit, proof) = next(iter(answers.items()))
        offer("heading_boundary", "title_en", result, 1, proof, unit=unit)


def mirrored_header(meta, front, offer):
    heads = list(re.finditer(r"(?m)^[ \t]*OPEN ACCESS\s*\n[ \t]*RESEARCH ARTICLE\s*\n", front))
    if len(heads) != 1:
        return
    end = re.split(r"(?m)^\s*ABSTRACT\s*$", front[heads[0].end() :])
    if len(end) != 2 or len(end[0]) > 1550:
        return
    rows = [s.strip() for s in end[0].splitlines() if s.strip()]
    native_title = key(value(meta, "title"))
    if len(native_title) < 8 or not re.search("[가-힣]", native_title):
        return
    matches = []
    divider = SEP + "|,"
    for j in range(3, len(rows) - 1):
        if not key("".join(rows[:j])).endswith(native_title):
            continue
        ko = [re.fullmatch(r"([가-힣]{2,4})\s*(\d?[*]?)", s.strip()) for s in re.split(divider, rows[j])]
        if not 1 <= len(ko) <= 8 or not all(ko):
            continue
        names = [m[1] for m in ko]
        digits = [m[2] for m in ko]
        if len(set(names)) != len(names) or not re.search(
            "학교|대학|연구소|교육원", " ".join(rows[j + 1 :])
        ):
            continue
        for i in range(1, min(7, j)):
            en = [
                re.fullmatch(r"([A-Z][A-Za-z'’-]+(?: [A-Za-z'’-]+){1,3})\s*(\d?[*]?)", s.strip())
                for s in re.split(divider, rows[i])
            ]
            if len(en) != len(ko) or not all(en) or [a[2] for a in en] != digits:
                continue
            roman = [m[1] for m in en]
            if len(set(roman)) != len(roman) or not all(valid_person(s) for s in roman):
                continue
            if not all(family_agrees(name, r) for name, r in zip(names, roman)) and not (
                len(names) >= 2
                and len(set(digits)) == len(digits)
                and all(re.search(r"\d", s) for s in digits)
            ):
                continue
            if not re.search(
                r"(?i)\b(?:University|School|College|Institute|Center)\b",
                " ".join(rows[i + 1 : j]),
            ):
                continue
            english = line(" ".join(rows[:i]))
            if not 15 <= len(key(english)) <= 255 or BAD.search(english) or re.search("[가-힣]", english):
                continue
            matches.append(
                (
                    english,
                    names,
                    roman,
                    {
                        "line": rows[j],
                        "byline": rows[i],
                        "digits": digits,
                        "title_lines": rows[:i],
                    },
                )
            )
    if len(matches) != 1:
        return
    english, names, roman, proof = matches[0]
    old_title = key(value(meta, "title_en"))
    if not old_title or (old_title.startswith(key("".join(roman))) and len(old_title) > len(key(roman[0]))):
        offer("paired_article_title", "title_en", english, 1, proof)
    old = meta.get("authors") or []
    if any(p.get("affiliation") or p.get("role") for p in old):
        return
    if [a.get("name") for a in old] == names:
        if any(a.get("roman") and key(a["roman"]) != key(r) for a, r in zip(old, roman)):
            return
        authors = copy.deepcopy(old)
    elif len(old) == 1 and old[0].get("name") == "OPEN ACCESS" and not old[0].get("roman"):
        authors = [new_person(n, 1, proof["line"]) for n in names]
    else:
        return
    for person, r in zip(authors, roman):
        if not person.get("roman"):
            person["roman"] = r
            person.setdefault("evidence", {})["printed_name_en"] = {
                "page": 1,
                "name": r,
            }
    offer("paired_article_names", "authors", authors, 1, proof)


def numbered_organizations(meta, proof, front):
    """Only paired marker/role rows may split job titles off the Korean affiliations."""
    markers = proof["markers"]
    raw = meta.get("affiliations") or []
    if not (
        2 <= len(markers) <= 8
        and raw
        and all(isinstance(s, str) for s in raw)
        and not any(a.get("affiliation") for a in meta.get("authors") or [])
    ):
        return
    if front.count(proof["byline"]) != 1:
        return
    korean = line(" ".join(proof["native_affiliation"]))
    english = line(re.split(r"(?m)^[ \t]*요[ ]*약\s+", front.split(proof["byline"])[1])[0])
    rows = []
    for text in (korean, english):
        split = re.split(r"(?:^|,\s*|\s+)([1-9])\s*(?=[A-Za-z가-힣])", text)
        if split[0] or split[1::2] != [s.strip("*") for s in markers]:
            return
        rows.append(split[2::2])
    roles = {
        "교수": r"(?:Assistant |Associate |Full )?Professor",
        "학생": r"(?:(?:Under)?graduate )?Student",
        "석사": r"Master(?:'s)?",
        "박사": r"Ph[.]?\s*D[.]?",
        "박사수료": r"Ph[.]?\s*D[.]?\s*Candidate",
        "박사과정": r"Ph[.]?\s*D[.]?\s*(?:Candidate|Student)",
        "석사과정": r"Master(?:'s)?\s*(?:Course|Student)",
    }
    values = []
    for ko, en in zip(*rows):
        if " " not in ko:
            return
        org, role = ko.rsplit(" ", 1)
        if (
            role not in roles
            or not re.match("^" + roles[role] + r"\s*,", en, re.IGNORECASE)
            or BAD.search(org)
            or not re.search(
                r"(?:대학교|대학원|연구소|기술원|학부|학과|학전공|학전공\)|무용과)$",
                org,
            )
            or org.count("(") != org.count(")")
            or not re.search("[가-힣]", org)
        ):
            return
        values.append(org)
    if not all(any(key(v) in key(org) for org in raw) for v in values):
        return
    if not all(any(key(v) in key(org) for v in values) for org in raw):
        return
    return list(dict.fromkeys(values)), {
        "rows": rows,
        "markers": markers,
        "byline": proof["byline"],
    }


def parallel_line(meta, front, offer):
    """A complete bilingual line with graded footnote marks immediately before an abstract."""
    matches = list(
        re.finditer(
            r"(?m)(?<![가-힣])([가-힣]{2,4}[*]{1,6}(?:[․·∙ㆍ⋅][가-힣]{2,4}[*]{1,6}){1,5})[ \t]+"
            r"([A-Z][a-zA-Z’'․·∙ㆍ⋅ \t-]{6,208})[ \t]*\n[ \t]*[❙❚|]?[ \t]*Abstract[ \t]*[❙❚|]?[ \t]*\n",
            front,
        )
    )
    if len(matches) != 1:
        return
    match = matches[0]
    native = re.split(SEP, match[1])
    names = [s.strip("*") for s in native]
    roman = [s.strip() for s in re.split(SEP, match[2])]
    starts = {s.count("*") - i for i, s in enumerate(native)}
    if (
        len(starts) != 1
        or min(starts) not in (1, 2)
        or len(names) != len(roman)
        or len(set(names)) != len(names)
        or len(set(roman)) != len(roman)
        or not all(valid_person(x) for x in roman)
    ):
        return
    old = value(meta, "title_en") or ""
    eng_title = re.sub(r"\s*[❙❚|]\s*Abstract\s*[❙❚|]\s*$", "", old)
    if eng_title.endswith(match[2].strip()):
        eng_title = eng_title[: -len(match[2].strip())].strip()
    if len(key(eng_title)) < 16 or not key(front[: match.start()]).endswith(key(eng_title)):
        return
    proof = {
        "line": match[1],
        "byline": roman,
        "markers": [s.count("*") for s in native],
        "next": "Abstract",
    }
    offer("parallel_title", "title_en", eng_title, 1, proof)
    existing = meta.get("authors") or []
    if [p.get("name", "").strip() for p in existing] != names:
        return
    if any(p.get("roman") and key(p["roman"]) != key(r) for p, r in zip(existing, roman)):
        return
    result = copy.deepcopy(existing)
    for a, r in zip(result, roman):
        if not a.get("roman"):
            a["roman"] = r
            a.setdefault("evidence", {})["printed_name_en"] = {"page": 1, "name": r}
    offer("parallel_names", "authors", result, 1, proof)
