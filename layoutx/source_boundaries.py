"""Late field corrections from printed boundaries. No comparison data is consulted."""

import collections
import copy
import itertools
import json
import re
import unicodedata
from contextlib import closing
from pathlib import Path

if __package__:
    from . import (
        printed_appointments,
        printed_blocks,
        printed_endmatter,
        printed_fronts,
        printed_headings,
        printed_imprint,
        printed_medical,
        printed_notes,
        printed_pairs,
        printed_paragraphs,
        printed_recovery,
        printed_references,
        printed_rosters,
        printed_sections,
        printed_synopses,
        printed_title_bands,
        printed_abstract_flow,
        printed_term_flow,
        printed_byline_flow,
        printed_native_flow,
        printed_vocabulary,
    )
    from .roman_names import _TAIL_SURNAME_ALIASES, _TAIL_SURNAME_VARIANTS
else:
    import printed_appointments
    import printed_blocks
    import printed_endmatter
    import printed_fronts
    import printed_headings
    import printed_imprint
    import printed_medical
    import printed_notes
    import printed_pairs
    import printed_paragraphs
    import printed_recovery
    import printed_references
    import printed_rosters
    import printed_sections
    import printed_synopses
    import printed_title_bands
    import printed_abstract_flow
    import printed_term_flow
    import printed_byline_flow
    import printed_native_flow
    import printed_vocabulary
    from roman_names import _TAIL_SURNAME_ALIASES, _TAIL_SURNAME_VARIANTS

EXTENSION_VERSION = "printed_extensions_v2"
EXTENSIONS = (
    printed_sections,
    printed_paragraphs,
    printed_vocabulary,
    printed_imprint,
    printed_rosters,
    printed_medical,
    printed_pairs,
    printed_notes,
    printed_recovery,
    printed_headings,
    printed_fronts,
    printed_synopses,
    printed_endmatter,
    printed_appointments,
    printed_title_bands,
    printed_abstract_flow,
    printed_term_flow,
    printed_byline_flow,
    printed_native_flow,
)
ADDITIONAL_RULES = tuple(rule for module in EXTENSIONS for rule in module.RULES) + printed_references.RULES
VERSION = "source_boundaries_v1"
RULES = (
    "korean_summary",
    "front_terms",
    "english_tail",
    "english_summary",
    "folio",
    "bilingual_band",
    "title_table",
    "front_byline",
    "role_suffix",
    "printed_roster",
    "english_names",
    "bounded_english",
    "labelled_title",
    "front_title",
    "english_terms",
    "paired_roster",
    "organization_line",
    "english_label",
    "published_summary",
    "tail_continuation",
    "printed_title_block",
    "printed_title_suffix",
    "running_roster",
    "marked_organizations",
    "running_names",
    *printed_blocks.RULES,
    *ADDITIONAL_RULES,
)
HEAD = re.compile(
    r"(?m)^[ ❶❚■▣◆│•●【\[]*(?:국문\s*초록|국문\s*요약|한글요약|논문요약|초\s*록|요\s*약)[】\]]?\s+"
)
END = re.compile(r"(?<![가-힣])(?:핵심주제어|주제어|핵심어|키워드|주요어)(?=\s*[:：]|\s+)")
NOISE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\ue000-\uf8ff\ufffd]|[\U000f0000-\U0010ffff]|https?://|www\.|@|<table",
    re.IGNORECASE,
)
HANGUL = re.compile("[가-힣]")
TITLE_ORGANIZATION = re.compile(
    r"(?i)\b(?:university|univ\.?|college|institute|school|department|division|ministry|bureau|"
    r"laborator(?:y|ies)|center|centre|academy|hospital|foundation|research)\b"
)
TITLE_PERSON = re.compile(r"[A-Z][A-Za-z'’-]+(?:\s+[A-Z][A-Za-z'’-]+){1,3}")
TITLE_FUNCTION_WORDS = re.compile(
    r"(?i)\b(?:of|the|for|with|between|among|from|under|on|in|to|as|by|and|"
    r"focusing|focused|analysis|study|effect|effects|development|comparison|considerations)\b"
)
ROMAN_SURNAMES = {variant for values in _TAIL_SURNAME_VARIANTS.values() for variant in values}
ROMAN_SURNAMES.update(variant for values in _TAIL_SURNAME_ALIASES.values() for variant in values)
ROMAN_SURNAMES.update({"heo", "hur"})


def compact(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value.replace("\uf613", " ")))


def plain(value):
    return " ".join(value.replace("\uf613", " ").split())


def _alnum(value):
    return "".join(char for char in unicodedata.normalize("NFKC", value or "") if char.isalnum())


def _alnum_prefix(value, length):
    count = 0
    for index, char in enumerate(value):
        for normalized in unicodedata.normalize("NFKC", char):
            if normalized.isalnum():
                count += 1
        if count >= length:
            return value[: index + 1], value[index + 1 :]


def _person_fragment(value):
    cleaned = re.sub(r"\$\s*\^\s*\{[^}]*\}\s*\$", " ", value)
    cleaned = re.sub(r"[\d*†‡¹²³⁴⁵⁶⁷⁸⁹⁰ª$^{}]", " ", cleaned)
    if TITLE_FUNCTION_WORDS.search(cleaned):
        return False
    words = re.findall(r"[A-Za-z][A-Za-z'’-]*", cleaned)
    return (
        2 <= len(words) <= 5
        and all(word[0].isupper() for word in words)
        and any(word.casefold() in ROMAN_SURNAMES for word in words)
    )


def _person_line(value, has_following_organization=False):
    if TITLE_FUNCTION_WORDS.search(value.replace(" and ", " ")):
        return False
    if " and " in value:
        return all(_person_fragment(part) for part in value.split(" and "))
    if "·" in value or "∙" in value:
        return all(_person_fragment(part) for part in re.split("[·∙]", value))
    if "," in value:
        parts = [part.strip() for part in value.split(",")]
        return all(_person_fragment(part) for part in parts) or (
            has_following_organization and _person_fragment(value)
        )
    return has_following_organization and _person_fragment(value)


def _organization_line(value, affiliations):
    if re.match(
        r"(?i)^(?:division|department|ministry|bureau|university|college|institute|school|center|centre|laboratory)\s+of\b",
        value,
    ):
        return True
    folded = _alnum(value)
    return bool(folded) and any(folded == _alnum(org) for org in affiliations)


def _byline_lines(lines, affiliations):
    if not lines:
        return False
    second_organization = len(lines) > 1 and _organization_line(lines[1], affiliations)
    first = lines[0]
    if _person_line(first, second_organization) or _organization_line(first, affiliations):
        return True
    words = re.findall(r"[A-Za-z][A-Za-z'’-]*", first)
    return bool(
        TITLE_PERSON.search(first)
        and TITLE_ORGANIZATION.search(first)
        and not TITLE_FUNCTION_WORDS.search(first)
        and any(word.casefold() in ROMAN_SURNAMES for word in words)
    )


def _printed_title_suffix(value, text, affiliations):
    """Match a complete printed title followed by an independent byline or organization."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    current = _alnum(value)
    candidates = {}
    for start in range(len(lines)):
        for end in range(start + 1, min(start + 7, len(lines) + 1)):
            printed = _alnum(" ".join(lines[start:end]))
            if not 18 <= len(printed) < len(current) or not current.startswith(printed):
                continue
            split = _alnum_prefix(value, len(printed))
            if not split:
                continue
            raw_title, raw_suffix = split
            if raw_suffix[:1] and not raw_suffix[0].isspace():
                continue
            title, suffix = raw_title.strip(), raw_suffix.strip()
            if len(_alnum(suffix)) < 8 or any(
                _byline_lines(lines[position : position + 2], affiliations)
                for position in range(start + 1, end)
            ):
                continue
            for skip in range(2):
                # A missing byline can separate the title and a copied organization.
                if skip and (end >= len(lines) or not _person_line(lines[end], True)):
                    continue
                for width in range(1, 4):
                    following = lines[end + skip : end + skip + width]
                    if len(following) != width or not _byline_lines(following, affiliations):
                        continue
                    anchor = _alnum(" ".join(following))
                    if len(anchor) < 5 or _alnum(suffix) != anchor:
                        continue
                    if skip and not _organization_line(following[0], affiliations):
                        continue
                    if not skip and _organization_line(following[0], affiliations):
                        continue
                    if width > 1 and not all(
                        a.endswith(",") or b.startswith(",") or _organization_line(b, affiliations)
                        for a, b in itertools.pairwise(following)
                    ):
                        continue
                    candidates[title] = {
                        "title_lines": lines[start:end],
                        "byline_lines": following,
                        "removed": suffix,
                    }
    if not candidates:
        return
    longest = max(len(_alnum(title)) for title in candidates)
    best = [item for item in candidates.items() if len(_alnum(item[0])) == longest]
    if len(best) == 1:
        return best[0]


def read_pdf(filename):
    if not Path(filename).is_file():
        return 0, {}, "missing_pdf"
    try:
        import pypdfium2 as pdfium

        with closing(pdfium.PdfDocument(str(filename))) as pdf:
            pages = {}
            for index in sorted({0, 1, 2, 3, len(pdf) - 1, len(pdf) - 2, len(pdf) - 3}):
                if 0 <= index < len(pdf):
                    with closing(pdf[index]) as page, closing(page.get_textpage()) as text:
                        pages[index + 1] = text.get_text_bounded().replace("\r", "").replace("\uf613", " ")
            return len(pdf), pages, "text" if any(pages.values()) else "scan"
    except (ImportError, OSError, ValueError, RuntimeError) as error:
        return 0, {}, type(error).__name__


def _summary(text):
    heads = list(HEAD.finditer(text))
    ends = list(END.finditer(text))
    if len(ends) != 1:
        return
    end = ends[0]
    if len(heads) == 1 and heads[0].end() < end.start():
        start = heads[0].end()
    elif not heads:
        # Contact block directly above an unlabelled summary, never prose in the body.
        contacts = list(re.finditer(r"(?m)^\s*\([^()\n]*@[^()\n]+\)\s*$", text[: end.start()]))
        if not contacts or not re.search(
            r"(?:제\s*\d+\s*저자|교신저자|주저자)", text[: contacts[-1].start()]
        ):
            return
        start = contacts[-1].end()
    else:
        return
    if re.match(r"[\s:：]*[,，]", text[end.end() :]):
        return  # broken PDF reading order: punctuation detached from the terms
    body = text[start : end.start()].strip().rstrip("●✚■").strip()
    if (
        not 120 <= len(body) <= 3200
        or not body.endswith(("다.", "다。"))
        or "교신저자" in body
        or len(HANGUL.findall(body)) < 75
        or NOISE.search(body)
        or re.search(r"[,，](?:\s*[,，]){2,}", body)
        or re.search(r"[가-힣]ž[가-힣]", body)
        or re.search(r"(?m)^\s*(?:[ⅠI1][.．]\s*서|참고문헌|Abstract\b|[*†])", body)
    ):
        return
    return body, text[end.end() :], text[end.start() : end.end()]


def _continued(pages):
    first, second = pages.get(1, ""), pages.get(2, "")
    heads = list(HEAD.finditer(first))
    ends = list(END.finditer(second))
    if len(heads) != 1 or len(ends) != 1 or END.search(first) or HEAD.search(second):
        return
    # Remove only a marked footer and a running head with an explicit folio.
    tail = first[heads[0].end() :]
    cut = re.search(r"(?m)^\s*(?:[*†]+|ISSN\s+\d{4}-)", tail)
    header = re.match(r"^(?:\d{1,4}\s+\d{1,3}호[ \t]*\n|[^\n]{2,65}\n\d{1,4}[ \t]*\n)", second)
    if not cut or not header or not re.search(r"@|https?://|ISSN", tail[cut.start() :]):
        return
    left = tail[: cut.start()].strip()
    right = second[header.end() : ends[0].start()].strip().rstrip("●").strip()
    if (
        min(len(left), len(right)) < 35
        or not right.endswith("다.")
        or len(left) + len(right) > 3000
        or NOISE.search(left + right)
        or re.search(r"목\s*차|게재확정|접수일|서\s*론\n", left + right)
    ):
        return
    return left + " " + right


def _without_repeated_title(body, title, prior):
    key = compact(title)
    if len(key) < 8 or not compact(body).startswith(key):
        return body
    match = re.match(r"^\s*" + r"\s*".join(re.escape(char) for char in key) + r"(?=\s|$)", body)
    if not match:
        return
    stripped = body[match.end() :].strip()
    previous = compact(prior)
    if (
        len(compact(stripped)) < 120
        or not stripped.endswith(("다.", "다。"))
        or (previous and previous[:40] not in compact(stripped)[:180])
    ):
        return
    return stripped


def _ko_body(body, old):
    """Keep existing word breaks for sparse OCR substitutions."""
    left, right = compact(old), compact(body)
    if left == right:
        return
    if (
        len(left) == len(right)
        and len(left) == len(re.sub(r"\s+", "", old))
        and len(right) == len(re.sub(r"\s+", "", body))
    ):
        changes = {i: y for i, (x, y) in enumerate(zip(left, right)) if x != y}
        if all(HANGUL.fullmatch(y) for y in changes.values()) and len(changes) <= max(3, len(left) // 40):
            chars = iter(enumerate(re.sub(r"\s+", "", old)))

            def replace(match):
                i, ch = next(chars)
                return changes.get(i, ch)

            return re.sub(r"\S", replace, old)
    # The labels select the entire printed paragraph. Do not hard-wrap inside a Korean word.
    return plain(re.sub(r"(?<=\S)\n(?=[가-힣])", "", body))


def _terms(tail, old):
    if len(old) < 2:
        return
    line = tail.lstrip(" \t\n:：●").split("\n")[0].strip()
    if not line or len(line) > 230 or NOISE.search(line) or line.endswith((",", "，", ".", ";")):
        return
    terms = [s.strip() for s in re.split("[,，]", line)]
    if not 3 <= len(terms) <= 15 or any(not t or len(t) > 48 or t.count("(") != t.count(")") for t in terms):
        return
    same = [compact(a) == compact(b) for a, b in zip(old, terms)]
    if sum(same) < max(2, len(terms) - 1):
        return
    # A list with a prose/byline suffix must agree up to the final term.
    if (
        len(old) > len(terms)
        and all(same[:-1])
        and compact(old[len(terms) - 1]).startswith(compact(terms[-1]))
    ):
        suffix = compact(old[len(terms) - 1])[len(compact(terms[-1])) :]
        if len(suffix) >= 5 and any(
            re.search(r"(?:다\.|이다|으며|에는|에서|하는|현재|대한)", t) for t in old[len(terms) - 1 :]
        ):
            return old[: len(terms) - 1] + [terms[-1]]
    if len(old) != len(terms) or all(same):
        return
    i = same.index(False)
    a, b = compact(old[i]), compact(terms[i])
    if (
        len(a) == len(b)
        and len(b) >= 2
        and sum(x != y for x, y in zip(a, b)) == 1
        and all(HANGUL.fullmatch(y) for x, y in zip(a, b) if x != y)
    ):
        return old[:i] + [terms[i]] + old[i + 1 :]


def _tail(text):
    """Title, then alternating English bylines and separate parenthesized institutions."""
    parts = re.split(r"(?im)^\s*<Abstract>\s*$", text)
    if len(parts) != 2:
        return
    lines = [line.strip() for line in parts[1].splitlines() if line.strip()]

    def institution(line):
        return re.fullmatch(r"\([^()]{3,110}\)", line) and re.search(
            r"(?i)\b(?:universit\w*|univ\.?|college|institute|foundation|academy|school|research|center|hospital)\b",
            line,
        )

    first = next((i for i, s in enumerate(lines) if institution(s)), None)
    if first is None or not 2 <= first <= 8:
        return
    if any(line.startswith("(") or "·" in line for line in lines[: first - 1]):
        return  # an unparsed author/institution pair is not part of the title
    title = " ".join(lines[: first - 1])
    if (
        not 18 <= len(title) <= 340
        or NOISE.search(title)
        or re.search(r"(?i)^(?:this (?:study|paper)|the purpose)|[가-힣]", title)
    ):
        return
    names = []
    pos = first - 1
    while pos + 1 < len(lines) and institution(lines[pos + 1]):
        name = lines[pos]
        if not all(
            re.fullmatch(r"[A-Z][A-Za-z.'-]+(?:,?\s+[A-Za-z][A-Za-z.'-]+){1,3}", part.strip())
            for part in name.split("·")
        ):
            return
        names.extend(part.strip() for part in name.split("·"))
        pos += 2
    remaining = "\n".join(lines[pos:])
    if not re.match(r"[A-Z]", remaining) or len(remaining) < 120:
        return
    return title, names, remaining


def _folio(count, pages, units, old):
    if count < 5 or not re.fullmatch(r"\d+[-–]\d+", old):
        return
    lo, hi = map(int, re.split("[-–]", old))
    if pages.get(count) and len(compact(pages[count])) < 60:
        return  # numbered blank verso
    if hi - lo + 1 == count:
        return
    candidates = collections.defaultdict(dict)
    for i in sorted({1, 2, 3, 4, count - 2, count - 1, count}):
        lines = pages.get(i, "").strip().splitlines()
        heads = lines[:1]
        if len(lines) > 1 and re.fullmatch(r"\d{1,4}", lines[1].strip()):
            heads.append(lines[1].strip())
        if not lines:
            heads = [
                u.get("main_text") or ""
                for u in units(i)[:3]
                if re.fullmatch(r"\d{1,4}", (u.get("main_text") or "").strip())
            ]
        for head in heads:
            for num in re.findall(r"^\d{1,4}(?=\s|$)|(?<=\s)\d{1,4}$", head.strip()):
                start = int(num) - i + 1
                if start > 0:
                    candidates[start][i] = head.strip()
    valid = [
        (s, ev)
        for s, ev in candidates.items()
        if len(ev) >= 5 and count in ev and (1 in ev or {2, 3, 4} <= ev.keys())
    ]
    if len(valid) == 1:
        start, evidence = valid[0]
        return f"{start}-{start + count - 1}", evidence


def _bounded_english(pages, prior):
    for number, text in pages.items():
        heads = list(re.finditer(r"(?im)(?:^|[*]\s+)[ ❚■]*abstract[ \t]*\n", text))
        if len(heads) != 1:
            continue
        raw = text[heads[0].end() :]
        end = re.compile(r"(?im)^[ \t●■❚]*key[ -]*words?\b\s*[:：\s]")
        used = [number]
        if not end.search(raw):
            following = pages.get(number + 1, "")
            band = re.match(
                r"^(?:[^\n]{1,95}\n\d{1,4}\s*\n|\d{1,4} [^\n]{1,95}\n|[^\n]{1,95} \d{1,4}\n)", following
            )
            if not band or not end.search(following):
                continue
            head = following[: band.end()]
            if not re.search(r"[가-힣\u3400-\u9fff]|호", head):
                continue
            raw = re.split(r"(?m)^\s*\*+\s*[A-Za-z]", raw)[0].strip() + " " + following[band.end() :]
            used.append(number + 1)
        parts = end.split(raw)
        if len(parts) != 2:
            continue
        raw = re.sub(r"(?<=[A-Za-z])\x02\s*(?=[a-z])", "", parts[0]).strip()
        start = re.search(
            r"(?m)^[ \t]*(?:This (?:study|paper|research|article) |Objective[s]?\s*[:：]|Purpose\s*[:：]|The purpose of (?:this|the) |Thanks to the |In this (?:study|paper))",
            raw,
        )
        if start is None or start.start() > 850:
            continue
        prefix, body = raw[: start.start()].strip(), raw[start.start() :].strip()
        if prefix and (re.search(r"[a-z]{3,}\.\s+[A-Z]", prefix) or len(prefix.split()) > 80):
            continue  # a previous sentence is not a byline
        if prefix and not re.search(
            r"(?i)university|college|institute|[*]|(?:^|\n)[A-Z][a-z]+[ ,·]+[A-Z][a-z]|[․·]", prefix
        ):
            continue
        if not prefix and "*" not in heads[0][0] and not re.search(r"[*]\s*$", text[: heads[0].start()]):
            continue
        if (
            not 320 <= len(body) <= 3950
            or not body.endswith(".")
            or NOISE.search(body)
            or HANGUL.search(body)
            or "*" in body
            or re.search(r"(?m)^\s*[*†]|[a-z] [.,] [.,]", body)
        ):
            continue
        # Require substantial literal overlap; a missing field needs an explicit byline.
        a, b = compact(prior).lower(), compact(body).lower()
        if a and (len(b) < len(a) or not (a in b or (a[:32] in b and a[-32:] in b))):
            continue
        if not a and (not prefix or not re.search(r"(?i)university|college|institute|\*\d+\)", prefix)):
            continue
        yield number, plain(body), used


def _roster(front, pages, authors, orgs):
    if not authors or not all(isinstance(org, str) for org in orgs):
        return
    old = [a.get("name") for a in authors]
    if len(set(old)) != len(old) or not all(old):
        return
    rows = []
    if "논문요약" in front:
        prefix = front.split("논문요약")[0]
        # Each inserted author must have a separate marked byline and an
        # independently extracted organization. Repeated running heads fix order.
        for line in prefix.splitlines():
            match = re.search(r"(?:^|[*]\s+)([가-힣]{2,4})(\*{1,5})\s+([^*·]{2,45})$", line.strip())
            if match and compact(match[3]) in {compact(t) for t in orgs}:
                rows.append((match[1], match[2], match[3], line))
        joined = "·".join(row[0] for row in rows)
        heads = [i for i, s in pages.items() if i > 1 and s.strip() and joined in s.strip().splitlines()[0]]
        if not joined or len(heads) < 2:
            return
    elif "핵심주제어" in front and "논문접수일" in front:
        for line in front[:750].splitlines():
            match = re.fullmatch(r"([가-힣]{2,4})\s*,?\s*(제\s*\d+\s*저자|교신저자|주저자)", line.strip())
            if match:
                rows.append((match[1], "", None, line))
        if front[:750].count("@") != len(rows):
            return
    names = [row[0] for row in rows]
    if (
        len(names) <= len(old)
        or len(set(names)) != len(names)
        or len(names) > 6
        or [name for name in names if name in old] != old
    ):
        return
    result = []
    for name, markers, org, line in rows:
        if name in old:
            result.append(authors[old.index(name)])
        else:
            result.append(
                {
                    "name": name,
                    "markers": list(markers),
                    "affiliation": org,
                    "role": None,
                    "roman": None,
                    "uid": None,
                    "page": 1,
                    "box": None,
                    "source": VERSION,
                    "evidence": {"line": line, "page": 1, "source": "pdf_byline"},
                }
            )
    return result, [row[3] for row in rows]


def _printed_front_title(title, authors, front, source_dir):
    if not title or not authors:
        return
    name = authors[0].get("name") or ""
    if title.endswith("*·") and name:
        prefix = title[:-2].strip()
        if len(prefix) >= 10 and compact(prefix + "*·**" + name) in compact(front):
            return prefix, {"byline": name, "marker": "*·**"}
    if title.startswith(("-", "–")):
        match = re.match(r"https?://doi\.org/\S+\n([^\n]{5,90})\n([–-][^\n]+)\n\d+\)\n([^\n]+)", front)
        if match and name and name in match[3] and compact(title[1:]) == compact(match[2][1:]):
            return plain(match[1] + " " + match[2]), {"byline": match[3]}
    if "\x03" not in title:
        return
    restored = re.sub(r"[-\x02]([^-\x02\x03]{1,60})\x03", r"『\1』", title)
    if "\x03" in restored or NOISE.search(restored):
        return
    if not all("\x02" + t + "\x03" in front for t in re.findall("『([^』]+)』", restored)):
        return
    raw = Path(source_dir) / "merged/page_0.json"
    if raw.is_file():
        for channel, blocks in json.loads(raw.read_bytes()).get("channels", {}).items():
            for block in (blocks or [])[:6]:
                if compact(block.get("text") or "") == compact(restored):
                    return restored, {"channel": channel, "box": block.get("box"), "line": block["text"]}


def _english_terms(page, values):
    # Require exact decomposition of the entire original list into printed
    # terms plus a byline/organization printed above the abstract.
    if not values or not re.search(r"\([^()]*\b(?:University|Institute|College)\)$", values[-1]):
        return
    split = re.split(r"(?im)^\s*key\s*words\s*[:：]\s*", page)
    if len(split) != 2 or "<Abstract>" not in split[0]:
        return
    head, tail = split
    if not 10 <= len(tail.strip()) <= 450 or NOISE.search(tail) or HANGUL.search(tail):
        return
    terms = [plain(term) for term in tail.strip().split(",")]
    if len(terms) < 2 or not all(terms) or any(t.count("(") != t.count(")") for t in terms):
        return
    raw = compact(",".join(values))
    prefix = compact(",".join(terms))
    if not raw.startswith(prefix):
        return
    suffix = raw[len(prefix) :].lstrip(",")
    byline = head.split("<Abstract>")[-1][:720].splitlines()
    if not re.match(r"^[A-Za-z][A-Za-z,.'·-]{3,}\(", suffix) or not any(
        compact(" ".join(byline[i : i + 3])).startswith(suffix) for i in range(len(byline))
    ):
        return
    return terms, {"keyword_line": tail.strip(), "excluded_byline": suffix}


def _paired_roster(front, authors):
    """Korean and Latin names on one line, followed by a native organization."""
    contact = re.search(r"(?im)^†\s*Corresponding Author\s*:\s*([^\n]+)", front)
    if not contact or not authors:
        return
    pattern = r"(?m)^([가-힣]{2,4})(†?),[ \t]*([A-Za-z][A-Za-z.,' -]{2,50})\n([^\n]+)"
    rows = list(re.finditer(pattern, front))
    marked = [m for m in rows if m[2]]
    if (
        len(marked) != 1
        or len(rows) > 15
        or len({m[1] for m in rows}) != len(rows)
        or compact(marked[0][3]).lower() != compact(contact[1]).lower()
    ):
        return
    if len(re.findall(r"(?m)^[가-힣]{2,4}†?,[ \t]+[A-Za-z]", front)) != len(rows):
        return
    names = [m[1] for m in rows]
    if not any(a.get("name") in names for a in authors):
        return
    if any(
        not HANGUL.search(m[4])
        or "," not in m[4]
        or len(m[4]) > 110
        or not re.fullmatch(r"[A-Za-z][A-Za-z.'-]*(?:,?\s+[A-Za-z][A-Za-z.'-]*){1,4}", m[3].strip())
        for m in rows
    ):
        return
    # Never drop an unaccounted-for Korean author. Some OCR parsers treat
    # job titles and department fragments as separate authors.
    for a in authors:
        old = a.get("name") or ""
        if old in names:
            continue
        if HANGUL.search(old) and not any(old in m[4].split(", ") for m in rows):
            return
        if not HANGUL.search(old) and not any(
            compact(old).casefold() in compact(front[m.start() : m.end() + 200]).casefold() for m in rows
        ):
            return
    result = []
    for m in rows:
        name, mark, roman, _org = m.groups()
        existing = next((a for a in authors if a.get("name") == name), None)
        author = (
            copy.deepcopy(existing)
            if existing
            else {
                "name": name,
                "markers": list(mark),
                "uid": None,
                "box": None,
                "affiliation": None,
                "role": None,
                "source": VERSION,
                "page": 1,
            }
        )
        author["roman"] = roman.strip()
        author.setdefault("evidence", {})["printed_pair"] = {"page": 1, "line": m[0]}
        result.append(author)
    if [(a["name"], a.get("roman")) for a in result] == [(a.get("name"), a.get("roman")) for a in authors]:
        return
    return result, [m[0] for m in rows]


def _single_organization(front, last, name):
    if not name or name not in front:
        return
    escaped = re.escape(name)
    leader = re.search(
        r"(?m)^\s*"
        + escaped
        + r"\s*,?\s*(?:교신저자|주저자|제1저자)\s*\n\s*((?:㈜|\(주\))[가-힣A-Za-z ]{2,42})\s+대표\s*\n\s*\([^()\n]+@[^()\n]+\)",
        front,
    )
    if leader:
        return leader[1].strip(), 1
    if re.search(r"(?m)^" + escaped + r"\*+\s*$", front):
        position = re.findall(
            r"(?m)^\*\s+([가-힣]{2,16}\s+[가-힣]{2,12}사)\s+(?:[가-힣]{1,6}대학장|학장|원장|소장)\s*$", front
        )
        if len(position) == 1:
            return position[0], 1
    affiliation = re.search(r"(?m)^" + escaped + r"\s*\n\(([가-힣]{2,10}대)\)\s*$", front)
    final = re.search(r"(?m)^" + escaped + r"\(교수\)\s*\n([가-힣]+대학교[^\n]{0,50})\n", last)
    if affiliation and final and final[1].startswith(affiliation[1][:-1]):
        return final[1].strip(), -1


def _published_summary(front, prior):
    """A standalone abstract between publication details and a comma-separated keyword row."""
    if not HANGUL.search(prior) or not re.search(r"(?m)^ISSN\s*\d{4}-\d{3}[\dX]", front):
        return
    heads = list(re.finditer(r"(?im)^Abstract[ \t]*\n", front))
    ends = list(re.finditer(r"(?im)^[ \t]*key[ -]*words?\s*[:：][ \t]*([^\n]+)", front))
    if len(heads) != 1 or len(ends) != 1:
        return
    header, end = heads[0], ends[0]
    if header.end() >= end.start() or len(end[1].split(",")) < 3 or HANGUL.search(end[1]):
        return
    before = front[: header.start()]
    if not re.search(r"(?is)\bReceived\b.{1,210}\bAccepted\b.{1,80}\bPublished\b.{1,40}\b20\d\d\b", before):
        return
    body = front[header.end() : end.start()].strip()
    if (
        not 350 <= len(body) <= 3800
        or not re.match(r"[A-Z]", body)
        or not body.endswith(".")
        or HANGUL.search(body)
        or NOISE.search(body)
        or re.search(r"(?im)^[ \t]*(?:[†*]|(?:\d+|[IⅤ]+)[.)]\s+|references\b)", body)
        or len(re.findall(r"[A-Za-z]{3,}", body)) < 45
    ):
        return
    return plain(body), {"label": header[0].strip(), "terms": end[1], "start": body[:45], "end": body[-45:]}


def _tail_continuation(pages, count, previous, title_en, title):
    """Recover two-page English prose when the old value was just the byline institution."""
    if not re.fullmatch(r"(?i)\([^()]*\b(?:univ\.?|university|college|institute)\)", previous.strip()):
        return
    first, second = pages.get(count - 1, ""), pages.get(count, "")
    part = _tail(first)
    if not part or not second or not title or not title_en or previous.strip() not in first:
        return
    name, authors, left = part

    def normalize(text):
        return re.sub(r"[\W_]", "", compact(text)).lower()

    if (
        normalize(name) != normalize(title_en)
        or len(authors) != 1
        or len(left) < 240
        or not re.search(r"[a-z]$", left)
        or re.search(r"(?i)\bkey\s*words?\b", left)
        or compact(authors[0] + previous) not in compact(first)
    ):
        return
    band, _, right = second.strip().partition("\n")
    if not compact(band).startswith(compact(title)) or not re.search(r"\d{1,4}$", band):
        return
    parts = re.split(r"(?im)^[ \t]*key[ -]*words?\s*[:：]", right)
    if len(parts) != 2 or len(parts[1].split(",")) < 3 or not re.match("[a-z]", parts[0]):
        return
    right = parts[0].strip()
    body = left + " " + right
    if (
        len(right) < 120
        or not right.endswith(".")
        or HANGUL.search(body)
        or NOISE.search(body)
        or len(body) > 4200
    ):
        return
    return plain(body), {"pages": [count - 1, count], "band": band, "byline": authors, "label": previous}


def _printed_title_block(title, authors, pages):
    """Require a delimited title in the first-page text and independent structural cues."""
    if not authors or not title or (not authors[0].get("name")):
        return
    first_name = compact(authors[0]["name"])
    lines = [line.strip() for line in pages.get(1, "").splitlines() if line.strip()][:16]
    if len(lines) < 3:
        return
    heads = {i: t.strip().splitlines()[0] for i, t in pages.items() if i > 1 and t.strip()}
    if re.match(r"^I\.\s*서\s*론", compact(title)):
        for i in range(1, min(len(lines) - 1, 8)):
            if not compact(lines[i]).startswith(first_name):
                continue
            # A table of contents has replaced the title, or a section prefix was attached.
            if re.match(r"^I\.서론II\.", compact(title)) and "III." in compact(title) and "결론" in title:
                if not compact("".join(lines[i + 1 :])).startswith(compact(title)):
                    return
                candidate = lines[i - 1]
                repeats = [j for j, h in heads.items() if compact(h) == compact(candidate)]
                if (
                    len(repeats) >= 2
                    and len(candidate) >= 9
                    and HANGUL.search(candidate)
                    and not NOISE.search(candidate)
                ):
                    return candidate, {"byline": lines[i], "running_heads": repeats, "line": candidate}
            elif i >= 2 and lines[i - 1].startswith(("-", "–")):
                main = lines[i - 2]
                sub = re.sub(r"[\x02\x03](?:\d+\))+$", "-", lines[i - 1])
                candidate = main + " " + sub
                repeats = [j for j, h in heads.items() if re.sub(r"^\d+", "", compact(h)) == compact(main)]
                if (
                    len(main) >= 10
                    and len(sub) >= 8
                    and sub.endswith("-")
                    and repeats
                    and not NOISE.search(candidate)
                    and compact(title) == "I.서론" + compact(candidate)
                ):
                    return candidate, {"byline": lines[i], "running_heads": repeats, "line": lines[i - 2 : i]}
            return
    if (
        title.count("ISSN") == 1
        and sum(bool(re.match(r"^ISSN\s*\d{4}-\d{3}[\dX]", line)) for line in lines) >= 2
    ):
        candidate = plain(title.replace("ISSN", " "))
        repeats = [
            j for j, h in heads.items() if first_name in compact(h) and compact(candidate) in compact(h)
        ]
        if (
            repeats
            and len(candidate) >= 16
            and compact(candidate) in compact("".join(lines))
            and not NOISE.search(candidate)
        ):
            return candidate, {"running_heads": repeats, "label": "ISSN", "line": candidate}
        return
    # Correct one different Hangul syllable, preserving prior spacing and punctuation.
    old = re.sub(r"\s", "", title)
    if not 12 <= len(old) <= 150 or NOISE.search(title):
        return
    found = []
    for i in range(1, min(len(lines) - 1, 8)):
        if not compact(lines[i]).startswith(first_name):
            continue
        if not re.search(r"논문요약|요약\s*[:：]|목\s*차|국문\s*초록", "\n".join(lines[i + 1 :])):
            continue
        for j in range(max(0, i - 4), i):
            candidate = re.sub(r"\s+", "", "".join(lines[j:i])).rstrip("*")
            if len(candidate) != len(old) or NOISE.search(candidate):
                continue
            delta = [(x, y) for x, y in zip(old, candidate) if x != y]
            if len(delta) != 1 or not all(HANGUL.fullmatch(c) for c in delta[0]):
                continue
            chars = iter(candidate)
            value = re.sub(r"\S", lambda _, chars=chars: next(chars), title)
            found.append((value, {"byline": lines[i], "line": lines[j:i], "syllable": list(delta[0])}))
    if len(found) == 1:
        return found[0]


def _running_roster(front, pages, authors):
    """Fill gaps only when marked first-page names agree with repeated running heads."""
    if not authors or front.count("논문요약") != 1:
        return
    prefix = front.partition("논문요약")[0].strip()
    if len(prefix) > 950:
        return
    rosters = collections.defaultdict(dict)
    for number, text in pages.items():
        if number <= 1 or not text.strip():
            continue
        line = text.strip().splitlines()[0]
        hit = re.search(r"[ㅁ□]\s*((?:[가-힣]{2,4}·){1,5}[가-힣]{2,4})\s+(\d{1,4})$", line)
        if hit:
            rosters[hit[1]][number] = int(hit[2])
    if len(rosters) != 1:
        return
    joined, headers = next(iter(rosters.items()))
    if len(headers) < 2 or len({folio - number for number, folio in headers.items()}) != 1:
        return
    names = joined.split("·")
    old = [r.get("name") for r in authors]
    if (
        len(names) <= len(old)
        or len(set(names)) != len(names)
        or len(set(old)) != len(old)
        or [name for name in names if name in old] != old
    ):
        return
    found = []
    for name in names:
        matched = list(re.finditer(r"(?<![가-힣])" + re.escape(name) + r"([*]{1,7})(?![*])", prefix))
        if len(matched) != 1:
            return
        found.append(matched[0])
    if any(found[i - 1].end() >= found[i].start() for i in range(1, len(found))):
        return
    if [len(x[1]) - i for i, x in enumerate(found)] not in ([1] * len(names), [2] * len(names)):
        return
    block = prefix[found[0].start() :]
    if len(re.findall(r"[가-힣][*]+", block)) != len(names) or "@" in block:
        return
    result = []
    rows = []
    for i, (name, hit) in enumerate(zip(names, found)):
        stop = found[i + 1].start() if i + 1 < len(found) else len(prefix)
        right = prefix[hit.end() : stop].strip(" ·･\r\n\t")
        rows.append({"name": name, "mark": hit[1], "following": right})
        if name in old:
            result.append(copy.deepcopy(authors[old.index(name)]))
        else:
            result.append(
                {
                    "name": name,
                    "markers": list(hit[1]),
                    "affiliation": None,
                    "role": None,
                    "roman": None,
                    "uid": None,
                    "page": 1,
                    "box": None,
                    "source": VERSION,
                    "evidence": {"page": 1, "line": block, "running_heads": sorted(headers)},
                }
            )
    return result, {"rows": rows, "head_pages": sorted(headers), "front": block}


def _running_names(last, title, authors):
    """Attach the complete parallel list only under the already established English title."""
    if not title or last.count("<Abstract>") != 1:
        return
    if __package__:
        from .roman_names import _tail_surname_variants
    else:
        from roman_names import _tail_surname_variants

    part = last.partition("<Abstract>")[2].replace("･", "·")
    part = re.sub(r"\)[ \t]*·[ \t]*(?=[A-Z])", ")\n", part)
    lines = [line.strip() for line in part.splitlines() if line.strip()]
    ends = [
        i
        for i in range(1, min(10, len(lines)))
        if compact("".join(lines[:i])).casefold() == compact(title).casefold()
    ]
    if len(ends) != 1:
        return
    pos = ends[0]
    names = []
    while pos + 1 < len(lines) and re.fullmatch(r"\([^()]{3,110}\)", lines[pos + 1]):
        if not re.search(
            r"(?i)univer|univ\.|college|institute|museum|academy|school|kindergarten|council|department",
            lines[pos + 1],
        ):
            return
        names.extend(v.strip() for v in lines[pos].split("·"))
        pos += 2
    if (
        len(names) != len(authors)
        or len(set(names)) != len(names)
        or pos >= len(lines)
        or len(" ".join(lines[pos:])) < 160
    ):
        return
    for name, author in zip(names, authors):
        if not re.fullmatch(r"[A-Z][A-Za-z.'-]+(?:,?\s+[A-Za-z][A-Za-z.'-]*){1,3}", name):
            return
        family = _tail_surname_variants(author["name"]) or set()
        words = re.findall("[a-z]+", name.lower())
        if sum(len(word) for word in words) < 5 or not {words[0], words[-1]} & family:
            return
        current = author.get("roman")
        if current and re.sub("[,. ]", "", current).lower() != re.sub("[,. ]", "", name).lower():
            return
    return names


def _marked_organizations(rows, old):
    if not old or not all(isinstance(x, str) for x in old):
        return
    printed = []
    for row in rows:
        org = row["following"]
        if not re.fullmatch(
            r"[가-힣a-zA-Z ()]{2,48}(?:대학교|대학|[가-힣]대|의회|유치원|박물관|개발원|[가-힣]국\([A-Z]{2,8}\))",
            org,
        ):
            return
        if org not in printed:
            printed.append(org)
    if set(old) < set(printed) and [t for t in printed if t in old] == old:
        return printed


def reconcile(meta, source_dir, pdf, *, disabled=(), printed=None):
    """Reconcile once after extraction and before any manual source review."""
    if __package__:
        from .roman_names import _tail_surname_variants
    else:
        from roman_names import _tail_surname_variants
    count, pages, state = printed if printed is not None else read_pdf(pdf)
    disabled = set(disabled)
    audit = {
        "version": VERSION,
        "pdf": state,
        "changes": {},
        "rules": {key: "disabled" if key in disabled else "insufficient_evidence" for key in RULES},
    }
    changes = audit["changes"]
    loaded = {}

    def units(page):
        if page not in loaded:
            path = Path(source_dir) / "unified" / f"page_{page - 1}.json"
            loaded[page] = (json.loads(path.read_bytes()).get("unified") or []) if path.is_file() else []
        return loaded[page]

    def value(key):
        return (meta.get(key) or {}).get("value") or ""

    def change(rule, field, new, page, evidence, *, unit=None):
        if rule in disabled or not new:
            return
        old = meta.get(field)
        scalar = isinstance(old, dict)
        prior = value(field) if scalar else old
        if new == prior or (scalar and compact(str(new)) == compact(str(prior))):
            return
        if scalar and (old.get("confidence") or {}).get("source") in (
            "odps_manual",
            "publisher_registry",
            "web_record",
        ):
            audit["rules"][rule] = "curated"
            return
        if field in changes:
            raise ValueError("conflicting field proposals: " + field)
        audit["rules"][rule] = "matched"
        proof = {"rule": rule, "page": page, "before": prior, "evidence": evidence}
        changes[field] = proof
        if scalar:
            meta[field] = {
                "value": new,
                "page": page,
                "box": (unit or {}).get("box"),
                "uid": (unit or {}).get("uid"),
                "confidence": {"source": VERSION + "_" + rule, "level": "low"},
                "evidence": {"source": VERSION, "rule": rule, "page": page},
            }
            if old.get("from_tail") and old.get("page") == page:
                meta[field]["from_tail"] = True
        else:
            meta[field] = new

    title = value("title")
    summaries = [(i, _summary(pages.get(i, ""))) for i in (1, 2)]
    summaries = [(i, s) for i, s in summaries if s]
    if not summaries:
        first, second = pages.get(1, ""), pages.get(2, "")
        # An editorial date footer interrupts the abstract; the next page begins
        # with the running journal band and ends the paragraph at its keyword label.
        footer = re.search(r"(?m)^\s*논문접수일\s*:", first)
        header = re.match(r"^[^\n]{1,70}제\s*\d+권\s*제\s*\d+호[^\n]*\n", second)
        if footer and header and not END.search(first) and "핵심주제어" in second:
            both = _summary(first[: footer.start()].strip() + " " + second[header.end() :])
            if both:
                summaries = [(1, both)]
    if not summaries:
        combined = _continued(pages)
        if combined:
            prior = value("abstract")
            combined = _without_repeated_title(combined, title, prior)
            if combined and (compact(prior)[:24] in compact(combined) or not HANGUL.search(prior)):
                change(
                    "korean_summary",
                    "abstract",
                    _ko_body(combined, prior),
                    1,
                    {"pages": [1, 2], "start": combined[:45], "end": combined[-45:]},
                )
    if len(summaries) == 1:
        page, (body, tail, label) = summaries[0]
        body = _without_repeated_title(body, title, value("abstract"))
        if body:
            change(
                "korean_summary",
                "abstract",
                _ko_body(body, value("abstract")),
                page,
                {
                    "start": body[:45],
                    "end": body[-45:],
                    "label": label,
                    "end_page": page if label in pages[page] else 2,
                },
            )
        terms = _terms(tail, meta.get("keywords") or [])
        if not terms and label == "핵심주제어":
            parts = [t.strip() for t in tail.lstrip(" \t\n:：").split("\n")[0].split(",")]
            prior = meta.get("keywords") or []
            if (
                len(parts) >= 3
                and len(prior) >= len(parts)
                and all(parts)
                and all(compact(a) == compact(b) for a, b in zip(parts[:-1], prior))
                and compact(prior[len(parts) - 1]).startswith(compact(parts[-1]))
            ):
                extra = compact("".join(prior[len(parts) - 1 :]))[len(compact(parts[-1])) :]
                if extra and any(
                    compact(row) == extra
                    for row in re.findall(
                        r"(?m)^\s*([가-힣]{2,4}\s*,?\s*(?:제\s*\d+\s*저자|교신저자|주저자))\s*$",
                        pages[1].replace(",", ""),
                    )
                ):
                    terms = prior[: len(parts) - 1] + [parts[-1]]
        if terms:
            change("front_terms", "keywords", terms, page, tail.strip()[:260])

    # A subtitle may have swallowed an entire abstract table.
    boundary = re.search(
        r"\s*[:：]\s*<table[^>]*>\s*<tr>\s*<td>\s*국문\s*(?:초록|요약)", title, re.IGNORECASE
    )
    if boundary:
        prefix = title[: boundary.start()].strip()
        matching = [
            u for u in units(1) if compact((u.get("main_text") or "").lstrip("# ")) == compact(prefix)
        ]
        if len(matching) == 1 and len(prefix) >= 10:
            change("title_table", "title", prefix, 1, matching[0]["uid"], unit=matching[0])

    bands = []
    for i in (1, 2, 3):
        for u in units(i)[:3]:
            band = re.fullmatch(
                r"\s*([가-힣 ]{3,50})\s*\|\s*([A-Za-z &.,-]{8,100})\s*\|\s*(\d{1,3})\s*\|\s*(20\d{2})(?:0[1-9]|1[0-2])\s*",
                u.get("main_text") or "",
            )
            if band and compact(band[2]).casefold() == compact(value("journal_en")).casefold():
                bands.append((i, band.groups(), u))
    if len(bands) == 3 and len({b[0] for b in bands}) == 3 and len({b[1] for b in bands}) == 1:
        _, (name, _, _, year), unit = bands[0]
        if (
            year == str(value("year"))
            and (meta.get("journal", {}).get("confidence") or {}).get("source")
            == "layoutx_primary_printed_journal"
        ):
            change("bilingual_band", "journal", name.strip(), 1, [u["uid"] for _, _, u in bands], unit=unit)
    folios = _folio(count, pages, units, str(value("pages")))
    if folios:
        change("folio", "pages", folios[0], min(folios[1]), folios[1])

    authors = copy.deepcopy(meta.get("authors") or [])
    front = pages.get(1, "")
    if "paired_roster" not in disabled:
        pairing = _paired_roster(front, authors)
        if pairing:
            authors, lines = pairing
            change("paired_roster", "authors", authors, 1, lines)
    if "authors" in changes and changes["authors"]["rule"] == "paired_roster" and meta.get("affiliations"):
        # A shared native parent printed on every row can disambiguate a list
        # containing just departments and the same parent in English.
        units_native = [line.splitlines()[1].split(",") for line in changes["authors"]["evidence"]]
        parents = {row[0].strip() for row in units_native}
        departments = {row[1].strip() for row in units_native}
        present = meta["affiliations"]
        if (
            len(parents) == 1
            and len(departments) >= 2
            and all(isinstance(x, str) for x in present)
            and all(re.search(r"학과$", x) for x in departments)
            and {x for x in present if HANGUL.search(x)} == departments
            and all(HANGUL.search(x) or x in front for x in present)
            and not any(a.get("affiliation") for a in authors)
        ):
            parent = next(iter(parents))
            if parent.endswith(("학교", "대학", "대학원")):
                change(
                    "organization_line",
                    "affiliations",
                    [parent + " " + row[1].strip() for row in units_native],
                    1,
                    units_native,
                )
    if not meta.get("affiliations") and len(authors) == 1 and not authors[0].get("affiliation"):
        single = _single_organization(front, pages.get(count, ""), authors[0].get("name"))
        if single:
            change("organization_line", "affiliations", [single[0]], count if single[1] < 0 else 1, single[0])
        elif "authors" in changes and changes["authors"]["rule"] == "paired_roster":
            line = changes["authors"]["evidence"][0].splitlines()[1]
            root = line.split(",")[0].strip()
            if len(root) >= 3 and HANGUL.search(root):
                change("organization_line", "affiliations", [root], 1, line)
    if not meta.get("keywords_en") and meta.get("keywords"):
        values = meta["keywords"]
        for i in (count, count - 1):
            tail_page = pages.get(i, "")
            match = re.search(r"(?m)^핵심어\s*[:：]\s*([^\n]+)", tail_page)
            if (
                match
                and "Abstract" in tail_page[: match.start()]
                and len(values) >= 3
                and not HANGUL.search(match[1])
                and re.search("[a-z]{3,}", match[1])
                and compact(match[1]) == compact(",".join(values))
            ):
                change("english_label", "keywords_en", list(values), i, match[0])
                break
    labelled = re.findall(
        r"(?m)^\s*([가-힣]{2,4})\s*,?\s*(?:제\s*\d+\s*저자|교신저자|주저자)\s*$", front[:950]
    )
    if (
        "authors" not in changes
        and "front_byline" not in disabled
        and len(authors) == len(labelled) > 0
        and len(set(labelled)) == len(labelled)
        and all(name.endswith(a.get("name") or " ") for name, a in zip(labelled, authors))
    ):
        for a, name in zip(authors, labelled):
            if len(name) == len(a["name"]) + 1 and not a.get("roman"):
                a["name"] = name
                a.setdefault("evidence", {})["printed_name"] = {"page": 1, "name": name}
        change("front_byline", "authors", authors, 1, labelled)

    # Same institution printed twice with distinct job titles is one organization.
    orgs = meta.get("affiliations") or []
    if len(orgs) == 1 and isinstance(orgs[0], str) and len(authors) >= 2:
        org = re.sub(r"\s+(?:학생|교수|대학원생)$", "", orgs[0])
        roles = set(
            re.findall(r"(?m)^\s*\**\s*" + re.escape(org) + r"\s+(학생|교수|대학원생)\s*$", front[:900])
        )
        if (
            org != orgs[0]
            and "대학교" in org
            and len(roles) >= 2
            and not any(a.get("affiliation") == orgs[0] for a in authors)
        ):
            change("role_suffix", "affiliations", [org], 1, sorted(roles))

    if "printed_roster" not in disabled and "authors" not in changes:
        roster = _roster(front, pages, authors, orgs)
        if roster:
            authors, proof = roster
            change("printed_roster", "authors", authors, 1, proof)
    if "running_roster" not in disabled and "authors" not in changes:
        roster = _running_roster(front, pages, authors)
        if roster:
            authors, proof = roster
            if "running_names" not in disabled:
                names = _running_names(pages.get(count, ""), value("title_en"), authors)
                if names:
                    for person, name in zip(authors, names):
                        person["roman"] = name
                        person.setdefault("evidence", {})["printed_name_en"] = {"page": count, "name": name}
                    proof["english"] = {"page": count, "names": names}
                    audit["rules"]["running_names"] = "matched"
            change("running_roster", "authors", authors, 1, proof)
            if "affiliations" not in changes:
                complete = _marked_organizations(proof["rows"], orgs)
                if complete:
                    change("marked_organizations", "affiliations", complete, 1, proof["rows"])
    if "title" not in changes:
        fixed = _printed_front_title(value("title"), authors, front, source_dir)
        if fixed:
            change("front_title", "title", fixed[0], 1, fixed[1])
    if "title" not in changes and "printed_title_block" not in disabled:
        block = _printed_title_block(value("title"), authors, pages)
        if block:
            change("printed_title_block", "title", block[0], 1, block[1])
    clean_terms = _english_terms(pages.get(count, ""), meta.get("keywords_en"))
    if clean_terms:
        change("english_terms", "keywords_en", clean_terms[0], count, clean_terms[1])
    tail = _tail(pages.get(count, ""))
    if tail:
        english, names, remaining = tail
        old = value("title_en")
        title_key = compact(english).lower()
        old_key = compact(old).lower()
        if (
            not old
            or old_key in title_key
            or (
                len(names) == 1
                and old_key.startswith(compact(names[0]).lower() + "(")
                and old_key.endswith(")")
            )
            or title_key in old_key
            or old_key.startswith(("thisstudy", "thispaper", "thepurpose"))
            or (
                compact(value("title")).lower() == title_key
                and len(old_key) >= len(title_key) + 30
                and re.search(r"[.!?](?:\s|$)", old)
                and (meta.get("title_en") or {}).get("page") != count
            )
            or re.search(r"\b(?:19|20)\d{2},\s*\d+;", old)
        ):
            change("english_tail", "title_en", english, count, {"byline": names})
        if (
            not any(a.get("roman") for a in authors)
            and len(authors) == len(names)
            and "authors" not in changes
            and not any(
                a.get("source") == VERSION or (a.get("evidence") or {}).get("printed_name") for a in authors
            )
            and compact(value("title_en")).lower() == title_key
        ):
            variants = [_tail_surname_variants(a.get("name")) or set() for a in authors]
            tokens = [set(re.findall("[a-z]+", name.lower())) for name in names]
            if "english_names" not in disabled and all(
                [j for j, t in enumerate(tokens) if choices & t] == [i] for i, choices in enumerate(variants)
            ):
                for author, name in zip(authors, names):
                    author["roman"] = name
                    author.setdefault("evidence", {})["printed_name_en"] = {"page": count, "name": name}
                change("english_names", "authors", authors, count, {"byline": names})
        parts = re.split(r"(?im)^\s*key\s*words?\s*[:：]", remaining)
        if len(parts) == 2:
            body = parts[0].strip()
            old = value("abstract_en")
            if (
                body.endswith(".")
                and 250 <= len(body) <= 3800
                and not NOISE.search(body)
                and not HANGUL.search(body)
                and re.match(
                    r"(?i)^(?:this |the |in |as |a |an |since |to |with |recent|we |based |during |it |for |there |on |while )",
                    body,
                )
                and (
                    not old
                    or compact(body)[:32].lower() in compact(old).lower()
                    or compact(old)[:32].lower() in compact(body).lower()
                )
            ):
                change(
                    "english_summary",
                    "abstract_en",
                    plain(body),
                    count,
                    {"start": body[:45], "end": body[-45:]},
                )
    if "abstract_en" not in changes and "published_summary" not in disabled:
        block = _published_summary(front, value("abstract_en"))
        if block:
            change("published_summary", "abstract_en", block[0], 1, block[1])
    if "abstract_en" not in changes and "tail_continuation" not in disabled:
        block = _tail_continuation(pages, count, value("abstract_en"), value("title_en"), value("title"))
        if block:
            change("tail_continuation", "abstract_en", block[0], count - 1, block[1])
    if "abstract_en" not in changes:
        options = list(_bounded_english(pages, value("abstract_en")))
        if len(options) == 1:
            page, body, used = options[0]
            change(
                "bounded_english",
                "abstract_en",
                body,
                page,
                {"pages": used, "start": body[:45], "end": body[-45:]},
            )
    if "title_en" not in changes and "printed_title_suffix" not in disabled:
        old = meta.get("title_en") or {}
        page = old.get("page") or 1
        restored = _printed_title_suffix(value("title_en"), pages.get(page, ""), meta.get("affiliations") or [])
        if restored:
            change("printed_title_suffix", "title_en", restored[0], page, restored[1])
    if "title_en" not in changes:
        old = value("title_en")
        for i, page in pages.items():
            match = re.search(
                r"(?m)^Abstract\s*\n([^|\n]+(?:\n[^|\n]+){0,5}?)\n([A-Za-z ',.-]+)\s*\|\s*[^|\n]*(?:University|College)",
                page,
            )
            if (
                match
                and len(compact(old)) >= 18
                and compact(match[1]).endswith(compact(old))
                and not NOISE.search(match[1])
            ):
                change("labelled_title", "title_en", plain(match[1]), i, match[2])
                break

    def read_byline_page(number):
        if not pdf or not Path(pdf).is_file():
            return ""
        try:
            import pypdfium2 as pdfium

            with closing(pdfium.PdfDocument(str(pdf))) as document:
                if number < 1 or number > len(document):
                    return ""
                with closing(document[number - 1]) as pg, closing(pg.get_textpage()) as text:
                    return text.get_text_bounded().replace("\r", "").replace("\uf613", " ")
        except (ImportError, OSError, ValueError, RuntimeError) as error:
            audit["byline_pdf_error"] = type(error).__name__
            return ""

    printed_blocks.reconcile(meta, pages, count, change, changes, disabled, units, read_byline_page)
    author_change = changes.get("authors", {})
    if author_change.get("rule") in ("running_byline", "column_roster"):
        detail = author_change["evidence"]
        if detail.get("english") and "column_names" not in disabled:
            audit["rules"]["column_names"] = "matched"
        if detail.get("column_affiliations") and "column_organizations" not in disabled:
            audit["rules"]["column_organizations"] = "matched"

    # An earlier accepted correction owns its field. Keep the modules
    # ordered, and preserve the exact field identity for reversal.
    audit["extension_version"] = EXTENSION_VERSION

    def dispatch(module):
        def offer(rule, field, new, page, evidence):
            if rule not in module.RULES:
                raise ValueError("unregistered rule: " + rule)
            if field in changes or rule in disabled:
                return
            if field == "authors" and any(
                isinstance(a, dict) and a.get("source") in {"odps_manual", "web_record", "publisher_registry"}
                for a in meta.get("authors") or []
            ):
                audit["rules"][rule] = "curated"
                return
            if module is not printed_recovery and field == "authors" and meta.get("abstain"):
                return
            change(rule, field, new, page, dict(evidence, version=module.VERSION))
            if field in changes and module is printed_recovery and field == "authors":
                changes[field]["coupled_before"] = {
                    "abstain": meta["abstain"], "abstain_reason": meta["abstain_reason"]
                }
                meta.update(abstain=False, abstain_reason=None)

        if not disabled.issuperset(module.RULES):
            if module in (printed_title_bands, printed_abstract_flow):
                audit[module.VERSION] = module.reconcile(meta, pages, units, offer, disabled, read_byline_page, pdf)
            elif module in (printed_term_flow, printed_byline_flow, printed_native_flow):
                audit[module.VERSION] = module.reconcile(
                    meta, pages, units, offer, disabled, read_byline_page, pdf, set(changes)
                )
            elif module is printed_endmatter:
                module.reconcile(meta, pages, units, offer, disabled, read_byline_page, pdf)
            else:
                module.reconcile(meta, pages, units, offer, disabled)

    for module in EXTENSIONS:
        dispatch(module)
    structured = printed_references.reconcile(meta, pages, read_byline_page, disabled)
    audit["structured_references"] = structured
    audit["rules"].update(structured["rules"])
    return audit
