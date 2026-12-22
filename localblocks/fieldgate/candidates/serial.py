"""Competition at the printed imprint. Marginal numerals have distinct roles."""

import re
from collections import defaultdict

from .core import NUM, distinct, norm

VOLUME = re.compile(r"(?:\bvol(?:ume)?\.?\s*0*(\d{1,3})\b|(?:제\s*)?0*(\d{1,3})\s*권)", re.I)
ISSUE = re.compile(r"(?:\b(?:no|issue)\.?\s*0*(\d{1,3})\b|(?:제\s*)?0*(\d{1,3})\s*호)", re.I)
PAIR = re.compile(r"(?<!\d)(\d{1,3})\s*\(\s*(\d{1,3})\s*\)\s*[:,.]")
RANGE = re.compile(r"(?<![\d.-])(\d{1,4})\s*[-~–—∼～−]\s*(\d{1,4})(?![\d-])")
YEAR = re.compile(r"(?<!\d)((?:19|20)\d\d)(?=(?:0[1-9]|1[0-2])?(?!\d))")
DATE = re.compile(r"접수|게재|심사|연구비|투고|received|accepted|revised|copyright", re.I)
JEN = re.compile(r"\b(?:journal|review|studies|annals|bulletin|transactions|quarterly)\b", re.I)
JKO = re.compile(
    r"^([가-힣·ㆍ\s]{2,25}?(?:학회지|연구|논총|학보|저널|논문집|아카이브지|연구지))(?=\s*(?:제?\s*\d|[|·｜(（]|\s+[A-Z]|$))"
)
_DUO_SEP = re.compile("[∙·•ㆍ|｜⋅]")
BILING = re.compile(r"([가-힣 ]{2,34})\s*[∙·•ㆍ|｜⋅]\s*([A-Z][a-zA-Z &’\'\-,.:]{5,110})")
STOP = re.compile(r"\s+(?:vol(?:ume)?|no|issue|[ep]?issn|doi|www)\b|(?<![a-zA-Z])\d", re.I)


def labelled(field, b, value):
    """Only the specific group licensed by its label. '8' in 108 is not issue 8."""
    t = b.text
    if DATE.search(t) or b.role in ("Footnote", "Page-number", "Page-footer"):
        return
    if field == "PAGES":
        for q in RANGE.finditer(t):
            if "%d-%d" % (int(q[1]), int(q[2])) == value:
                return b.span(*q.span())
        return
    if field == "YEAR":
        if not (
            VOLUME.search(t) or ISSUE.search(t) or PAIR.search(t) or re.search(r"\bpp?\.\s*\d+", t, re.I)
        ):
            return
        for m in YEAR.finditer(t):
            if m[1] == value and not re.match(r"년대|[~–-]\d", t[m.end() :]):
                return b.span(*m.span(1))
        return
    for m in (VOLUME if field == "VOLUME" else ISSUE).finditer(t):
        i = 1 if m[1] else 2
        if field == "ISSUE" and re.search(r"통\s*권\s*$", t[: m.start()]):
            continue
        if int(m[i]) == int(value):
            return b.span(*m.span(i))
    for m in PAIR.finditer(t):
        i = 1 if field == "VOLUME" else 2
        if int(m[i]) == int(value):
            return b.span(*m.span(i))


def journal_ok(f, x, z, independent=False):
    if (
        not x
        or len(x) > 112
        or re.search(r"https?|\d{4}|@|doi\.|[「」]|[<>]|\ufffd|\b(?:and|of|for|the|in|vol|no)\s*$", x, re.I)
    ):
        return False
    if f == "JOURNAL_EN":
        if len(x.split()) < 2 or re.search("[가-힣]", x) or len(norm(x)) < 8:
            return False
    elif not re.search("[가-힣\u3400-\u9fff]", x):
        return False
    return independent or norm(x) not in {norm(z.base["TITLE"]), norm(z.base["TITLE_EN"])}


WORD = re.compile(r"[A-Za-z]+|[0-9]")
DOI_CODE = re.compile(r"(?i)\b10\.\d{4,9}/([a-z]{3,9})(?=[./_-])")


def initials(t):
    return "".join(
        w[0].upper()
        for w in WORD.findall(t)
        if w.lower() not in ("the", "a", "an", "of", "and", "for", "in", "on", "to", "at", "by")
    )


def logo_prefix(v):
    m = re.search(r"\b(?:JOURNAL|Journal)\b", v)
    if m and m.start():
        prefix = v[: m.start()].strip().split()
        code = initials(v[m.start() :])
        if (
            len(code) >= 3
            and code in prefix
            and all(t == code or len(t) == 1 and t in code for t in prefix)
        ):
            return v[m.start() :]
    return v


def imprint_initial(z, src, t, bag):
    """One lost initial in a wordmark, constrained by the *same page's*
    independently observed DOI stem. Never infer a whole journal from an ID."""
    if not (src.page == 1 and src.role == "Page-header" and len(t) < 104 and JEN.search(t)):
        return
    gap = re.search(r"\b\d\s*-\s*(?=[A-Z])", t)
    if not gap or not re.fullmatch(r"[A-Za-z& \d.'-]+", t) or sum(c.isdigit() for c in t) != 1:
        return
    expected = initials(t)
    slot = next(i for i, c in enumerate(expected) if c.isdigit())
    if len(expected) < 4 or not slot or slot >= len(expected) - 1:
        return
    plain_key = norm(t[: gap.start()] + t[gap.end() :])
    peers = [s for s in z.ix.peers(src) if s.channel != src.channel and s.key == plain_key]
    if len(peers) < 2:
        return
    codes = {}
    for s in z.ix.margins:
        if s.page != 1 or s.y > 0.19 or s.channel == "unified":
            continue
        for m in DOI_CODE.finditer(s.text):
            code = m[1].upper()
            if (
                len(code) == len(expected)
                and code[:slot] == expected[:slot]
                and code[slot + 1 :] == expected[slot + 1 :]
            ):
                codes.setdefault(code, []).append(s.span(*m.span(1)))
    if len(codes) != 1:
        return
    code, proof = next(iter(codes.items()))
    if len({s.src.channel for s in proof}) < 2:
        return
    rebuilt = t[: gap.start()] + code[slot] + "-" + t[gap.end() :]
    if not journal_ok("JOURNAL_EN", rebuilt, z):
        return
    bag["JOURNAL_EN"].append((rebuilt, "imprint_initial", 75, src.span()))
    for q in proof[:2]:
        bag["JOURNAL_EN"].append((rebuilt, "imprint_initial", 75, q))


def scan(z):
    ix = z.ix
    issue = z.audit.get("issue") or {}
    bag = defaultdict(list)
    folios = defaultdict(dict)
    j = norm(z.base["JOURNAL"])
    cumulative = set()
    for b in ix.margins:
        raw = b.text.strip()
        if len(raw) <= 12:
            m = re.fullmatch(r"[-–•·\s]*(\d{1,4})[-–•·\s]*", raw)
            if m and (b.role == "Page-number" or b.y < 0.12 or b.y > 0.86):
                folios[b.page].setdefault(int(m[1]), []).append(b.span())
        if len(raw) < 5 or b.channel == "unified" and ix.votes.get(b.uid):
            continue
        if not (b.page in (1, 2, ix.n, ix.n - 1, ix.n - 2) or b.role == "Page-header"):
            continue
        t = " ".join(raw.replace("\ufffd", " ").split())
        if b.page <= 2 and re.search(r"(?i)journal|studies|review|[가-힣]{2}", t) or (j and b.y > 0.85):
            body = re.sub(r"^\d{1,4}\s+", "", t)
            duo = _DUO_SEP.search(body) and BILING.search(body)
            if duo and j and norm(duo[1]) == j:
                candidate = STOP.split(duo[2])[0].strip(" .,:-")
                if journal_ok("JOURNAL_EN", candidate, z):
                    bag["JOURNAL_EN"].append((candidate, "parallel_masthead", 86, b.find(candidate)))
            if b.y < 0.16 and (b.page == 1 or b.role == "Page-header"):
                if "-" in body and any(c.isdigit() for c in body):
                    imprint_initial(z, b, body, bag)
                v = re.split(r"[|｜]", body)[0]
                v = re.sub(r"\s*-\s*", "-", STOP.split(v)[0]).strip(" ,.#:")
                v = logo_prefix(MONTH.sub("", v))
                if (
                    JEN.search(v)
                    and re.fullmatch(r"[A-Za-z][A-Za-z .&'’/·,:–-]+", v)
                    and journal_ok("JOURNAL_EN", v, z)
                ):
                    if (
                        b.role == "Page-header"
                        or re.search(r"(?i)vol\.?|issn|\d+\(\d+\)", t)
                        or norm(z.base["JOURNAL_EN"]) in norm(v)
                        and z.base["JOURNAL_EN"]
                    ):
                        bag["JOURNAL_EN"].append((v, "masthead_lines", 86 + int("-" in v), b.find(v)))
                m = JKO.match(body)
                if (
                    m
                    and (b.role == "Page-header" or VOLUME.search(body))
                    and journal_ok("JOURNAL", m[1], z)
                ):
                    bag["JOURNAL"].append((m[1].strip(), "masthead_lines", 79, b.find(m[1])))
        if (
            b.page > 2
            or b.y > 0.235
            or DATE.search(t)
            or b.role in ("Footnote", "Page-number", "Page-footer")
            or len(t) > 275
        ):
            continue
        t = re.split(r"(?i)https?:|doi\b|[ep]?issn|www\.", t)[0]
        if not t:
            continue
        vol = VOLUME.search(t)
        iss = ISSUE.search(t)
        pair = PAIR.search(t)
        band = bool(
            vol or iss or pair or re.search(r"\bpp?\.\s*\d+|[|｜].*\d|제\s*\d+\s*[집권호]", t, re.I)
        )
        if not band and b.role != "Page-header" and not re.search(r"\b(?:19|20)\d\d\D+\d{1,4}\s*[-~–]", t):
            continue

        def add(f, v, label, score):
            if not v or not int(v):
                return
            spot = labelled(f, b, str(int(v)))
            if not spot and f == "YEAR" and j and j in norm(t):
                spot = b.find(v)
            if spot:
                bag[f].append((str(int(v)), label, score, spot))

        if vol:
            add("VOLUME", vol[1] or vol[2], "volume_label", 95)
        if iss:
            if re.search(r"통\s*권\s*$", t[: iss.start()]):
                cumulative.add(iss[1] or iss[2])
            else:
                add("ISSUE", iss[1] or iss[2], "issue_label", 95)
        if pair:
            add("VOLUME", pair[1], "volume_issue", 90)
            add("ISSUE", pair[2], "volume_issue", 90)
        yr = YEAR.search(t)
        if yr and (band or j and j in norm(t)) and not re.match(r"년대|[~–-]\d", t[yr.end() :]):
            add("YEAR", yr[1], "publication_band", 92)
        for r in RANGE.finditer(t):
            a, c = int(r[1]), int(r[2])
            if not (0 < a < c and c - a < 600) or (1800 <= a <= 2100 and c <= 2100):
                continue
            if not band and not (yr or abs(c - a + 1 - ix.n) < 2):
                continue
            if b.page == 1:
                bag["PAGES"].append((f"{a}-{c}", "imprint_range", 99, b.find(r[0])))
    track = []
    for p, obs in sorted(folios.items()):
        winners = sorted(obs, key=lambda v: len(obs[v]), reverse=True)
        if len(winners) > 1 and len(obs[winners[0]]) == len(obs[winners[1]]):
            continue
        v = winners[0]
        track.append((p, v))
    series = issue.get("layout_page_series") or {}
    z.result.info["cumulative_issue"] = sorted(cumulative)
    # Existing 86 series may stop before a blank or appendix leaf.
    if z.base["PAGES"]:
        span = RANGE.fullmatch(z.base["PAGES"])
        if (
            span
            and series.get("support", 0) >= 2
            and series.get("first") == int(span[1])
            and series.get("last") == int(span[2])
        ):
            for p, v in track:
                if v in (int(span[1]), int(span[2])):
                    bag["PAGES"].append((z.base["PAGES"], "series_endpoint", 82, folios[p][v][0]))
    if (
        track
        and track[0][0] == 1
        and track[-1][0] == ix.n
        and len(track) >= 2
        and all(v - p == track[0][1] - 1 for p, v in track)
    ):
        bag["PAGES"].append(
            (f"{track[0][1]}-{track[-1][1]}", "observed_folios", 83, folios[1][track[0][1]][0])
        )
    z.result.info.update(
        folios=track,
        printed_series=series,
        imprint_ranges=distinct([v for v, m, _, _ in bag["PAGES"] if m == "imprint_range"]),
    )
    native_serial(z, bag)
    if not z.base["JOURNAL"] or not z.base["VOLUME"] or not z.base["ISSUE"]:
        editorial_band(z, bag)
    if not z.base["JOURNAL_EN"]:
        side_imprint(z, bag)
    spread(z, bag)
    return bag


def serial(z, field, bag):
    g = z.groups[field]
    issue = z.audit.get("issue") or {}

    if field in ("VOLUME", "ISSUE") and g.choices:
        other = "ISSUE" if field == "VOLUME" else "VOLUME"
        value = z.base[field]
        if value and value == z.base[other] and not any(t[0] == value for t in bag.get(field, ())):
            if any(t[0] == value and t[1] in ("issue_label", "volume_label") for t in bag.get(other, ())):
                g.meta["check_role"] = "other_number"
                g.choices[0].features["other_number_label"] = 1

    def offer(v, m, score, spans, count):
        if field == "PAGES":
            r = re.fullmatch(r"(\d+)-(\d+)", v)
            if not r or int(r[2]) < int(r[1]):
                return
            delta = int(r[2]) - int(r[1]) + 1 - z.ix.n
        else:
            delta = 0
        g.offer(
            v,
            m,
            score,
            spans,
            features={
                "repeats": count,
                "page_delta": delta,
                "explicit_range": int(m == "imprint_range"),
                "inferred_initial": int(m == "imprint_initial"),
            },
        )

    vals = defaultdict(list)
    for v, m, score, s in bag.get(field, ()):
        vals[norm(v)].append((v, m, score, s))
    for li in vals.values():
        v, m, score, _ = max(li, key=lambda x: x[2])
        count = len({s.src.page for *_, s in li})
        if (
            field == "PAGES"
            and m == "imprint_range"
            and len(li) == 1
            and z.base[field]
            and z.base[field].startswith(v)
            and z.base[field] != v
        ):
            continue
        if field == "JOURNAL_EN" and any(
            norm(u).endswith(norm(v)) and len(norm(u)) > len(norm(v))
            for u, tag, _, _ in bag[field]
            if tag in ("native_masthead", "cited_imprint")
        ):
            continue
        if m == "parallel_masthead" and count < 2 and not JEN.search(v) and len(li) < 2:
            continue
        offer(v, m, score + min(4, count), [r[3] for r in li[:5]], count)
    # Do not promote a bare or ambiguous number merely because it occurs somewhere.
    for raw, pages in sorted((issue.get(field.lower() + "_candidates") or {}).items()):
        v = raw.strip()
        support = len(set(pages))
        first = 0 in pages
        if field not in NUM:
            if not journal_ok(field, v, z) or not (
                support >= 2 or first and field == "JOURNAL_EN" and JEN.search(v)
            ):
                continue
            if field == "JOURNAL" and (
                re.search("[A-Za-z0-9|∣｜]", v)
                or not re.search(r"(?:학회지|연구|논총|학보|저널|논문집|학술지|연구지|학회)$", v)
                or norm(v) in norm(z.base["TITLE"])
            ):
                continue
        elif field == "VOLUME":
            if not re.fullmatch(r"(vol|kwan):\d{1,3}", v):
                continue
            v = v.split(":", 1)[1]
        elif field == "ISSUE":
            if not re.fullmatch(r"\d{1,3}", v):
                continue
        elif field == "YEAR":
            if not re.fullmatch(r"(19|20)\d\d", v) or not (issue.get("year_candidates_strong") or {}).get(
                v
            ):
                continue
        elif field == "PAGES":
            if not first or not RANGE.fullmatch(v):
                continue
        if field in NUM and not first and support < 2:
            continue
        spans = []
        for b in z.ix.margins:
            if b.page - 1 not in pages or b.channel == "unified":
                continue
            if field in NUM:
                if v not in b.text or DATE.search(b.text) or re.search("doi|https?:", b.text, re.I):
                    continue
                if not (spot := labelled(field, b, v)):
                    continue
                spans.append(spot)
            elif norm(v) in b.key:
                spans.append(b.find(v))
            else:
                continue
            if len(spans) >= 3:
                break
        if not spans:
            continue
        offer(v, "rule_band", 72 + min(10, support), spans, support)
    if field == "PAGES":
        q = issue.get("layout_page_series") or {}
        if (
            q.get("support", 0) >= 2
            and q.get("first")
            and q.get("last")
            and q["last"] - q["first"] + 1 == z.ix.n
        ):
            offer(f"{q['first']}-{q['last']}", "rule_folios", 78, [], q["support"])


JOURNAL_LINE = re.compile(r"^[A-Z][A-Za-z.’'& \-,:]{5,110}$")
IN_BAND = re.compile(r"(?i)\bvol\.?\s*\d|[0-9]+\s*\(\d+\)\s*[:.,]|제\s*\d+\s*[호권]|doi[.:/]|\b[ep]?issn\b")
MONTH = re.compile(
    r"(?i)\s+(?:january|february|march|april|may|june|july|august|september|october|november|december)\s*$"
)


def native_serial(z, bag):
    ix = z.ix
    for p in dict.fromkeys((1, ix.n)):
        rows = [r for r in ix.rows.get(p, ())[:16] if r.y < 0.265]
        signals = [s for s in rows if IN_BAND.search(s.text.replace("�", " "))]
        if not signals:
            continue
        for i, s in enumerate(rows):
            if len(s.text) > 160 or s.votes < 1 or s.size > 13:
                continue
            line = " ".join(s.text.replace("�", " ").split())
            pair = PAIR.search(line)
            cut = re.split(
                r"\s+(?=(?:19|20)\d\d(?:\s|[;,.])|\d+\s*\(\d+\)\s*[:.,]|[Vv]ol[. ]\s*\d)", line, maxsplit=1
            )[0]
            if p > 1:
                serial_near = any(
                    abs(s.y - r.y) < 0.06 and re.search(r"(?i)issn|doi", r.text) for r in rows
                )
                if not pair or (p in ix.region and not serial_near):
                    continue
            if re.search(r"\.\s+Journal\b", cut):
                continue
            if not JOURNAL_LINE.fullmatch(cut) or not (JEN.search(cut) or pair):
                continue
            if not any(abs(s.y - r.y) < 0.085 for r in signals):
                continue
            proof = [s.span()]
            if cut.endswith((",", " of", " and", " for")) and i + 1 < len(rows):
                follow = rows[i + 1]
                if abs(follow.size - s.size) < 1.1 and follow.votes and JOURNAL_LINE.fullmatch(follow.text):
                    cut += " " + follow.text
                    proof.append(follow.span())
            if i > 0 and (
                rows[i - 1].text.endswith(",")
                and JEN.search(rows[i - 1].text)
                or re.search("(?i)journal of [a-z]+$", rows[i - 1].text)
            ):
                continue
            if cut.endswith(",") or not journal_ok("JOURNAL_EN", cut, z, len(proof) > 1 and s.votes >= 2):
                continue
            if s.votes < 2 and not pair:
                continue
            for sp in proof:
                bag["JOURNAL_EN"].append((cut, "native_masthead", 96, sp))
    # A bilingual self-citation is confined to the first page's imprint,
    # after a closing quotation mark and before the volume(issue) range.
    for b in ix.by_page.get(1, ()):
        if b.y > 0.185 or len(b.text) > 415:
            continue
        for s in ix.peers(b):
            t = " ".join(s.text.split())
            if not JEN.search(t):
                continue
            for m in re.finditer(
                r'(?i)[””"]\s*\*?((?:[A-Z][\w-]* ){0,4}Journal [A-Za-z, &’:-]{4,80})\*?\s+\d+\s*\(\d+\)\s*:\s*\d+\s*[-~–]',
                t,
            ):
                if journal_ok("JOURNAL_EN", m[1], z):
                    bag["JOURNAL_EN"].append((m[1], "cited_imprint", 98, s.find(m[1])))
            m = re.match(r"^(?:[A-Z]{1,5} ){3,7}(JOURNAL OF [A-Z &-]{6,85})\s*(?=https?://|$)", t)
            if m and ("doi.org" in t or b.role == "Page-header"):
                bag["JOURNAL_EN"].append((m[1].strip(), "logo_band", 81, s.find(m[1].strip())))


def spread(z, bag):
    """Allow two printed leaves per file page only on confirmed facing spreads."""
    ix = z.ix
    if 1 not in ix.sizes or ix.sizes[1][0] < 1.12 * ix.sizes[1][1] or ix.n < 3:
        return
    pairs = []
    heads = []
    for p in sorted(ix.rows):
        sides = defaultdict(list)
        for r in ix.rows[p][:9]:
            if r.y > 0.126 or len(r.text) > 102 or r.size > 11:
                continue
            for m in re.finditer(r"(?<!\S)(\d{1,4})(?!\S)", r.text.strip()):
                if m.start() != 0 and m.end() != len(r.text.strip()):
                    continue
                v = int(m[1])
                if 0 < v < 1900:
                    sides[int(r.x >= 0.49)].append((v, r.find(m[1])))
                    heads.append((p, v, r))
        for v, a in sides[0]:
            for w, b in sides[1]:
                if w == v + 1 and abs(a.src.y - b.src.y) < 0.025:
                    pairs.append((p, v, a, b))
    offsets = defaultdict(set)
    for p, v, *_ in pairs:
        offsets[v - 2 * (p - 1)].add(p)
    if not offsets:
        return
    offset = max(offsets, key=lambda x: len(offsets[x]))
    if len(offsets[offset]) < 2:
        return
    first = [(v, r) for p, v, r in heads if p == 1 and v in (offset, offset + 1)]
    last = [(v, r) for p, v, r in heads if p == ix.n and v in (offset + 2 * p - 2, offset + 2 * p - 1)]
    if first and last:
        a, x = min(first, key=lambda t: t[0])
        b, y = max(last, key=lambda t: t[0])
        z.result.info["spread_folios"] = [
            (p, v) for p, v, r in heads if v in (offset + 2 * p - 2, offset + 2 * p - 1)
        ]
        for v, r in ((a, x), (b, y)):
            bag["PAGES"].append((f"{a}-{b}", "facing_folios", 94, r.find(str(v))))


def side_imprint(z, bag):
    """Sideways wordmark followed by a serial numeral. The attached number
    stays untyped, without guessing whether it is a volume or issue."""
    for b in z.ix.by_page.get(1, ()):
        x, y, right, bottom = b.box
        if x < 0.88 and right > 0.12 or bottom - y < 1.85 * (right - x) or len(b.text) > 44:
            continue
        words = defaultdict(list)
        for s in z.ix.peers(b):
            m = re.fullmatch(r"\s*([A-Za-z]{3,16}[-–]?)\s*(\d{1,3})\s*", s.text)
            if m:
                words[m[1], m[2]].append(s.span(*m.span(1)))
        for (label, num), spans in words.items():
            if len(spans) < 2:
                continue
            if not any(
                m[1].casefold() == norm(label)
                for s in z.ix.margins
                if s.page == 1 and s.y < 0.18
                for m in DOI_CODE.finditer(s.text)
            ):
                continue
            for sp in spans:
                bag["JOURNAL_EN"].append((label, "side_imprint", 92, sp))
            z.result.info["side_number"] = num


# A signed editor's introduction may announce its own issue without a
# masthead. Only the opening of the published greeting can supply this band.
PREFACE = re.compile(r"^(?:권두언|발간사|창간사|머리말|편집[자장]의글|발행인의글|인사말|서문)$")
ANNOUNCEMENT = re.compile(r"제\s*(\d{1,3})\s*권\s*제\s*(\d{1,3})\s*호\s*(?:를|가|의)?\s*발(?:간|행)")
PERIODICAL = re.compile(r"[『《<〈「]([가-힣 ·ㆍ]{2,27})[」〉>》』]")


def editorial_band(z, bag):
    if not PREFACE.fullmatch(norm(z.base["TITLE"])):
        return
    blocks = [b for p in (1, 2) for b in z.ix.by_page.get(p, ())[:4]]
    votes = defaultdict(dict)
    for b in blocks:
        if b.role != "Text":
            continue
        for s in z.ix.peers(b):
            t = s.text[:245]
            m = ANNOUNCEMENT.search(t)
            if not m:
                # Explicit "this issue" directly follows a quoted publication,
                # including the opening of an editorial's second leaf.
                mark = PERIODICAL.match(t)
                if (
                    mark
                    and re.match(r"\s*이\s*번\s*호(?:에|는|도|를|\s)", t[mark.end() :])
                    and journal_ok("JOURNAL", mark[1], z)
                ):
                    votes["JOURNAL", mark[1].strip()][s.channel] = s.span(*mark.span(1))
                continue
            for i, field in ((1, "VOLUME"), (2, "ISSUE")):
                if int(m[i]):
                    votes[field, str(int(m[i]))][s.channel] = s.span(*m.span(i))
            marks = list(PERIODICAL.finditer(t, max(m.start() - 65, 0), m.start()))
            if len(marks) == 1 and journal_ok("JOURNAL", marks[0][1], z):
                mark = marks[0]
                votes["JOURNAL", mark[1].strip()][s.channel] = s.span(*mark.span(1))
    for (field, v), proof in votes.items():
        if len(proof) >= 2:
            for s in proof.values():
                bag[field].append((v, "issue_announcement", 82, s))
