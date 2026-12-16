"""Named and frame-bounded paragraphs on the opening and closing leaves.

All text comes from the article. The layout order of columns and detached
headings is checked against the stored channels before proposing a value.
"""

import re
from collections import defaultdict

if __package__:
    from .printed_sections import anchors, clean, key, restored_breaks, signals
else:
    from printed_sections import anchors, clean, key, restored_breaks, signals

VERSION = "printed_paragraphs_v1"
RULES = (
    "labelled_local_paragraph",
    "byline_below_label",
    "roster_paragraph",
    "framed_local_paragraph",
    "continued_local_paragraph",
    "numbered_english_paragraph",
    "closing_english_paragraph",
    "editorial_boundary",
    "continued_english_paragraph",
    "english_primary_mirror",
)
_KO = re.compile("[가-힣]")
_KHEAD = re.compile(
    r"^[ \t]*[◇■□▮【\[<〈《«]*[ \t]*(?:국[ \t]*문[ \t]*)?(?:초[ \t]*록|요[ \t]*약)[ \t]*[》〉>\]】»]*[ \t]*$"
)
_EHEAD = re.compile(r"(?i)^[<【\[▮]?\s*abstract\s*[>\]】]?$")
_KEND = re.compile(
    r"(?<![가-힣])(?:[◇■□▪▮【\[〈<][ \t]*)?(?:주[ \t]*제[ \t]*어|주요[ \t]*(?:어|용어)|핵심[ \t]*(?:어|용어)|"
    r"중심[ \t]*(?:어|단어)|키워드)[ \t]*(?:[:：>〉]|(?=[ \t]+[가-힣a-zA-Z0-9]))"
)
_EEND = re.compile(r"(?i)(?<![a-z])(?:[￭◇■□▪▮【\[〈<]\s*)?key\s*words?\s*(?:[:：>〉]|(?=[ \t]+[A-Za-z]))")
_UNSAFE = re.compile(
    r"(?im)[\x00-\x08\x0b-\x1f\ue000-\uf8ff\ufffd\U000f0000-\U0010ffff]|"
    r"@|https?://|www\.|<table|</?\w+>|orcid|corresponding author|creative commons|"
    r"국문초록|교신저자|투고일|접수일|게재확정|abstract\s*[:—]|"
    r"^\s*(?:\*|[†‡]|[0-9]+\)Department|Received:|Accepted:|Revised:|Introduction\b|Tel:|Copyright|"
    r"References\b|Table\s+\d|Figure\s+\d|[ⅠⅡⅢ]\s*\.)"
)
_KROLE = re.compile(
    r"(?:교수|수료|과정|수련생|박사|교사|연구원|전문가|졸업|과장|강사|전공의|대학원생|경찰관|졸업생)$"
)
_INDEX = re.compile(
    r"^(\d{1,2})\)\s*(?:Department |School |Division |College |Institute |Center |Graduate |Faculty )",
    re.IGNORECASE,
)
_PLACE = re.compile(
    r"(?i)\b(?:University|Hospital|Medical Center|College|Institute|Commission|School|Professor|Researcher)\b"
)
_FOOT = re.compile(r"^\d{1,4}\s+[^@]{3,50}▪\s*제\d+권\s*▪\s*제\d+호\s*▪\s*(?:19|20)\d\d$")
_DATES = re.compile(r"원고투고일\s*\d{4}년.+원고심사일\s*\d{4}년.+게재확정일\s*\d{4}년")


def lines(text):
    return [x.strip() for x in text.splitlines() if x.strip()]


def ending(seq, pattern):
    ends = []
    for i, line in enumerate(seq):
        for m in pattern.finditer(line):
            lead = line[: m.start()].strip()
            if lead and not lead.endswith((".", "!", "?", ".”", ")")):
                continue
            if "," not in " ".join(seq[i : i + 3])[m.end() : 280]:
                continue
            ends.append((i, lead, m[0].strip()))
    return ends[0] if len(ends) == 1 else None


def valid(s, english):
    if not 185 <= len(s) <= 5200 or _UNSAFE.search(s) or not re.search(r'[.!?][)”"]?$', s):
        return False
    if english:
        return not _KO.search(s) and re.match("[A-Z]", s) and len(re.findall(r"[A-Za-z]{3,}", s)) >= 26
    return (
        len(_KO.findall(s)) >= 110
        and s.endswith(("다.", "다.”"))
        and not re.search(r"주제어\s*[:：]|주요어\s*[:：]|(?:^|\s)key\s*words?\s*:", s, re.IGNORECASE)
    )


def body_starts(seq, first, last, current, signals_on_page, *, english=False):
    """Find an actual paragraph at a unit edge or at the old excerpt's start."""
    old = key(current)
    minimum = 40 if english else 19
    for i in range(first, last):
        row = seq[i]
        if len(row) < minimum or len(key(row)) < minimum - 5 or _UNSAFE.search(row):
            continue
        if english:
            words = re.findall(r"[A-Za-z]{3,}", row)
            if (
                len(words) < 4
                or sum(w[0].isupper() for w in words) * 2 >= len(words)
                or re.match(r"^(?:[A-Z][a-z.,-]+ ){3,}", row)
            ):
                continue
            if (
                _KO.search(row)
                or not re.match(r"^[A-Z][a-z]", row)
                or _PLACE.search(row)
                or re.search(r"[A-Z][a-z]+, [A-Z][a-z]+,", row)
            ):
                continue
        elif len(_KO.findall(row)) < 12:
            continue
        prefix = key(" ".join(seq[i : min(i + 2, last)]))[:24]
        if len(prefix) < 18:
            continue
        votes = sum(
            any(key(t.lstrip("# ")).startswith(prefix) for _, t in reads) for reads in signals_on_page.values()
        )
        if votes >= 2 or (
            old.startswith(prefix)
            and sum(any(prefix in key(t) for _, t in reads) for reads in signals_on_page.values()) >= 2
        ):
            return i


def labelled_local(seq, end, n):
    stop, lead, label = end
    hits = [i for i, s in enumerate(seq[:stop]) if _KHEAD.fullmatch(s)]
    if len(hits) != 1:
        return
    h = hits[0]
    first = h + 1
    rule = "labelled_local_paragraph"
    detail = {"head": seq[h], "tail": label}
    if n > 2 and key(seq[h]) == "국문초록":
        rows = [
            i
            for i in range(h + 2, min(h + 14, stop))
            if re.fullmatch(r"\([^()]{2,42}(?:대학교|대학|대학원|연구원)\)", seq[i])
            and re.fullmatch(r"[가-힣 ]{2,9}", seq[i - 1])
        ]
        if rows:
            first = rows[-1] + 1
            detail["byline"] = seq[h + 1 : first]
            rule = "byline_below_label"
    if first >= stop or len(seq[first]) < 15:
        return
    if rule == "labelled_local_paragraph" and n > 2 and key(seq[h]) == "국문초록":
        return
    raw = "\n".join([*seq[first:stop], lead]).strip()
    if not re.search(r"교수$|대학교$|교신저자|\(\w+대학교\)", seq[first]):
        return rule, raw, detail


def local_roles(seq, end):
    stop, lead, label = end
    if key(label) != "주요어" or stop < 8 or not any(re.search(r"\bVol\.\s*\d+,\s*No\.", s) for s in seq):
        return
    before = "\n".join(seq[:stop])
    if "†" not in before or not re.search(r"(?:대학교|대학원|병원|센터)", before):
        return
    idx = [
        i
        for i in range(3, stop - 3)
        if len(seq[i]) <= 62
        and _KROLE.search(seq[i])
        and len(seq[i + 1]) >= 36
        and len(_KO.findall(seq[i + 1])) >= 22
    ]
    if len(idx) != 1:
        return
    i = idx[0] + 1
    raw = "\n".join([*seq[i:stop], lead]).strip()
    if re.search(r"^(?:[가-힣]{2,9}대학교|[가-힣]{2,9}병원|[가-힣]+학과)", seq[i]):
        return
    return "roster_paragraph", raw, {"role": seq[i - 1], "tail": label}


def local_frame(seq, end, by, prior):
    stop, lead, label = end
    heads = [i for i, s in enumerate(seq) if s.startswith("\x02") and key(s) == "국문요약"]
    if len(heads) != 1 or heads[0] <= stop or not label.startswith("▪"):
        return
    foot = [i for i in range(stop) if "@" in seq[i]]
    if not foot:
        return
    first = foot[-1] + 1
    if first >= stop or body_starts(seq, first, stop, prior, by) != first:
        return
    return (
        "framed_local_paragraph",
        "\n".join([*seq[first:stop], lead]).strip(),
        {"head": "국문요약", "tail": label, "preceding": "byline contact"},
    )


def local_pair(seq, next_seq, by, prior):
    end = ending(next_seq, _KEND)
    if not (end and _FOOT.fullmatch(next_seq[0]) and key(seq[-1]) == "국문초록" and seq[-1].startswith("▮")):
        return
    stop, lead, label = end
    foot = next((j for j, s in enumerate(seq) if j > 2 and s.startswith("*")), None)
    if not foot:
        return
    first = body_starts(seq, 2, foot, prior, by)
    if first is None or first >= foot or stop < 1:
        return
    one = "\n".join(seq[first:foot])
    two = "\n".join([*next_seq[1:stop], lead]).strip()
    if len(one) < 150 or len(two) < 35 or not _KO.search(two):
        return
    return [one, two], {
        "head": seq[-1],
        "tail": label,
        "preceding": seq[first - 1],
        "next_header": next_seq[0],
        "footer": seq[foot][:50],
    }


def indexed_english(seq, end):
    stop, lead, label = end
    rows = [(i, int(m[1])) for i, s in enumerate(seq[:stop]) if (m := _INDEX.match(s))]
    if (
        not rows
        or [v for _, v in rows] != list(range(1, len(rows) + 1))
        or any(i != rows[0][0] + j or not _PLACE.search(seq[i]) for j, (i, _) in enumerate(rows))
    ):
        return
    if "†" not in "".join(seq[: rows[0][0]]) or not any("Corresponding Author" in s for s in seq[stop + 1 :]):
        return
    first = rows[-1][0] + 1
    if (
        first >= stop
        or len(seq[first]) < 42
        or _PLACE.search(seq[first])
        or re.search(r"(?i)^Ph\.D|^M\.A\.", seq[first])
    ):
        return
    return "\n".join([*seq[first:stop], lead]).strip(), {"numbered": [seq[i] for i, _ in rows], "tail": label}


def english_heading(seq, limit, by, prior):
    markers = [i for i, s in enumerate(seq) if _EHEAD.fullmatch(s)]
    moved = [i for i, s in enumerate(seq) if s.startswith("\x02") and key(s) == "abstract"]
    if len(markers) + len(moved) != 1:
        return
    h = (markers or moved)[0]
    first = body_starts(seq, h + 1 if markers else 2, limit, prior, by, english=True)
    if not first or first >= limit or re.search(r"\b(?:in|since|for)\s+\d{4}\.$", seq[first - 1]):
        return
    if moved:
        if not _PLACE.search(seq[first - 1]):
            return
    elif first == h + 1:
        if not key(prior).startswith(key(seq[first])[:25]) or any(
            _PLACE.search(line) or re.match(r"^\w+,\s*[A-Z][-A-Za-z]+(?:\s*\(|\s*[·ㆍ]|$)", line)
            for line in seq[first + 1 : min(limit, first + 5)]
        ):
            return
    elif first != h + 1 and not (
        _PLACE.search(seq[first - 1])
        or re.fullmatch(r"[A-Z][a-z'-]+,\s*[A-Z][a-zA-Z-]+(?:[ ·ㆍ,]+[A-Za-z,-]+)*", seq[first - 1])
        or (len(seq[first - 1]) <= 56 and key(prior).startswith(key(seq[first])[:35]))
    ):
        return
    return first, {"head": seq[h].strip("\x02 "), "preceding": seq[first - 1][:120]}


def en_pair(seq, next_seq, by, prior):
    end = ending(next_seq, _EEND)
    if not end or not seq or not next_seq or ending(seq, _EEND):
        return
    stop, lead, label = end
    if stop < 1 or not re.search(r"\d{1,4}", next_seq[0]) or not _KO.search(next_seq[0]):
        return
    limit = len(seq) - int(seq[-1].startswith("\x02") and key(seq[-1]) == "abstract")
    start = english_heading(seq, limit, by, prior)
    if not start:
        return
    i, proof = start
    one = "\n".join(seq[i:limit])
    two = "\n".join([*next_seq[1:stop], lead]).strip()
    if (
        len(one) < 190
        or len(two) < 40
        or not re.match(r"[A-Za-z0-9(]", two)
        or re.search(r"\b(?:Vol\.|No\.|ISSN|University|Department of)\b", two[:100])
    ):
        return
    return [one, two], dict(proof, tail=label, next_header=next_seq[0])


def editorial(seq, second):
    heads = [i for i, s in enumerate(seq) if s.lower() == "abstract"]
    if not (
        len(heads) == 1
        and len(second) >= 3
        and _DATES.search(second[1])
        and re.match(r"^(?:I|Ⅰ)\.", second[2])
        and re.search(r"Vol\.\s*\d+", second[0])
    ):
        return
    first = heads[0] + 1
    if first >= len(seq):
        return
    return "\n".join(seq[first:]), {
        "head": "Abstract",
        "tail": "page_end",
        "dates": second[1],
        "next_header": second[0],
    }


def corroborate(by, raw):
    direct = anchors(by, raw, 19)
    if len(direct) >= 2:
        return direct
    target = key(raw)
    if len(target) < 55:
        return
    start, stop = target[:30], target[-30:]
    for ch, groups in by.items():
        full = "".join(key(t) for _, t in groups)
        if (
            ch not in direct
            and start[8:] in full
            and stop[:-8] in full
            and full.index(start[8:]) < full.rindex(stop[:-8])
        ):
            direct[ch] = [uid for uid, t in groups if start[8:] in key(t) or stop[:-8] in key(t)]
    if len(direct) >= 2:
        return direct
    if len(target) < 145:
        return
    for ch, groups in by.items():
        full = "".join(key(t) for _, t in groups)
        if ch in direct:
            continue
        left = [target[i : i + 14] for i in (0, 12, 24)]
        right = [target[-i - 14 : len(target) - i] for i in (0, 12, 24)]
        marks = [target[i : i + 16] for i in range(40, len(target) - 34, max(15, (len(target) - 80) // 6))]
        if (
            any(t in full for t in left)
            and any(t in full for t in right)
            and sum(t in full for t in marks) >= max(3, len(marks) - 2)
        ):
            direct[ch] = [uid for uid, t in groups if any(s in key(t) for s in left + right)]
    if len(direct) >= 2:
        return direct


def reconcile(meta, pages, units, offer, disabled):
    if not pages or not units or all(r in disabled for r in RULES):
        return
    parsed = {p: lines(t) for p, t in pages.items() if t.strip()}
    prior = {f: (meta.get(f) or {}).get("value") or "" for f in ("abstract", "abstract_en")}
    cache = {}

    def read(n):
        if n not in cache:
            cache[n] = signals(units(n))
        return cache[n]

    choices = defaultdict(list)

    def add(rule, field, nums, parts, detail):
        if rule in disabled:
            return
        english = field == "abstract_en"
        if english and any(re.search(r"(?<![A-Za-z0-9])\x02|\x02(?![A-Za-z0-9])", s) for s in parts):
            return
        if not valid("\n".join(parts).replace("\x02", "-" if english else "\x02"), english):
            return
        channels = []
        texts = []
        for n, s in zip(nums, parts):
            verified = corroborate(read(n), s)
            if not verified:
                return
            channels.append(verified)
            texts.append(restored_breaks(s, read(n))[0] if english else clean(s))
        text = "\n".join(texts)
        item = meta.get(field) or {}
        old = prior[field]
        before, after = key(old), key(text)
        title = key((meta.get("title_en" if english else "title") or {}).get("value"))
        if len(title) >= 14 and after.startswith(title[:32]):
            return
        if re.search(r"(?:,\s*){2,}|^\s*[,)]", text, re.MULTILINE):
            return
        if before == after:
            return
        if old:
            if not ((item.get("confidence") or {}).get("source") or "").startswith(("layoutx", "regex")):
                return
            if not english and _KO.search(old) and item.get("page") not in [None, *nums]:
                return
            # Keep distinct language renditions. Values containing a title
            # or a byline can start before, or end beyond, the verified text.
            if (
                not english
                and not _KO.search(old)
                and not (prior["abstract_en"] and not _KO.search(prior["abstract_en"][:120]) and nums[0] == 1)
            ):
                return
            if english and _KO.search(old) and not re.search("[a-zA-Z]{4}", old):
                return
            if (
                (english or _KO.search(old))
                and not (rule == "editorial_boundary" and ("@" in old or "<table" in old or _KO.search(old)))
                and not (
                    after[:22] in before
                    or after[-22:] in before
                    or before[:22] in after
                    or before[-22:] in after
                )
            ):
                return
        if english and rule in ("closing_english_paragraph", "continued_english_paragraph"):
            # Do not introduce an earlier article title, editorial block
            # or byline before an already aligned paragraph.
            if (
                before.find(after[:28]) > 0
                and before[:25] in key(pages[nums[0]])
                and (
                    before.index(after[:28]) > 160
                    and not re.search(r"(?i)University|Commission|Associate Professor|<sup>|[가-힣]", old[:300])
                )
            ):
                return
            if before[:40] and after.find(before[:40]) > 0:
                return
        proof = dict(detail, channels=channels[0], start=texts[0][:62], end=texts[-1][-62:], pages=nums)
        if len(nums) > 1:
            proof.update(parts=texts, part_channels=channels, join=[texts[0][-42:], texts[1][:42]])
        choices[field].append((rule, text, nums[0], proof))

    for n, seq in sorted(parsed.items()):
        following = parsed.get(n + 1)
        ke = ending(seq, _KEND)
        ee = ending(seq, _EEND)
        if ke:
            for result in (
                labelled_local(seq, ke, n),
                local_roles(seq, ke) if n == 1 else None,
                local_frame(seq, ke, read(n), prior["abstract"]) if n == 1 else None,
            ):
                if result:
                    rule, body, proof = result
                    add(rule, "abstract", [n], [body], proof)
        if n == 1 and following:
            if pair := local_pair(seq, following, read(n), prior["abstract"]):
                add("continued_local_paragraph", "abstract", [1, 2], pair[0], pair[1])
            if dates := editorial(seq, following):
                add("editorial_boundary", "abstract_en", [1], [dates[0]], dates[1])
        if ee and n > 2:
            stop, lead, label = ee
            if block := indexed_english(seq, ee):
                add("numbered_english_paragraph", "abstract_en", [n], [block[0]], block[1])
            if head := english_heading(seq, stop, read(n), prior["abstract_en"]):
                i, proof = head
                raw = "\n".join([*seq[i:stop], lead]).strip()
                add("closing_english_paragraph", "abstract_en", [n], [raw], dict(proof, tail=label))
        if n > 2 and following and (pair := en_pair(seq, following, read(n), prior["abstract_en"])):
            add("continued_english_paragraph", "abstract_en", [n, n + 1], pair[0], pair[1])
    for field, options in choices.items():
        if len(options) == 1:
            rule, text, num, proof = options[0]
            offer(rule, field, text, num, proof)

    if "english_primary_mirror" in disabled or choices.get("abstract"):
        return
    old = prior["abstract"]
    if not old or not re.search(r"(?i)received:|accepted:|open access|원고투고일|게재확정일", old):
        return
    seq = parsed.get(1, [])
    heads = [i for i, s in enumerate(seq) if s.lower() == "abstract"]
    if len(heads) != 1 or _KO.search(old[:90]):
        return
    tail = ending(seq, _EEND)
    if tail and heads[0] < tail[0]:
        raw_text = "\n".join([*seq[heads[0] + 1 : tail[0]], tail[1]]).strip()
    elif bounded := editorial(seq, parsed.get(2, [])):
        raw_text = bounded[0]
    else:
        return
    if not valid(raw_text, True) or not (supported := corroborate(read(1), raw_text)):
        return
    existing = clean(raw_text)
    if key(existing) == key(old) or not (key(existing)[:20] in key(old) and key(existing)[-20:] in key(old)):
        return
    offer(
        "english_primary_mirror",
        "abstract",
        existing,
        1,
        {
            "head": "Abstract",
            "tail": tail[2] if tail else "page_end",
            "start": existing[:55],
            "end": existing[-55:],
            "channels": supported,
        },
    )
