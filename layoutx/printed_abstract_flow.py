"""Recover printed abstracts by page, column and contiguous rows of prose."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
import re
import unicodedata

if __package__:
    from .printed_geometry import clean, key, ocr_sources, prose_lines, unite
else:
    from printed_geometry import clean, key, ocr_sources, prose_lines, unite


VERSION = "printed_abstract_flow_v1"
RULES = (
    "abstract_missing_start", "abstract_missing_end", "abstract_bridge",
    "abstract_column_order", "abstract_prefix", "abstract_after_terms",
    "abstract_after_body", "abstract_interruption", "abstract_opening_area",
    "abstract_closing_area",
)
_KO = re.compile("[가-힣]")
_LAT = re.compile(r"[a-zA-ZÀ-ž]")
_HAN = re.compile("[一-鿿]")
_STOP = re.compile(
    r"(?i)^[^가-힣A-Za-z0-9]{0,8}(?:key[\s\-]*(?:words?|terms)|kyewords|index\s*terms|schl[üu]sselw[öo]rter|"
    r"stichw[öo]rter|주\s*제\s*어|핵\s*심\s*(?:주\s*제\s*)?어|키\s*워\s*드|핵\s*심\s*용\s*어|"
    r"주\s*요\s*(?:용\s*)?어|주\s*제\s*용\s*어|중\s*심\s*어|색\s*인\s*어|关键词|關鍵詞)"
    r"(?=$|[^a-zA-Z가-힣])"
)
_START = re.compile(
    r"(?i)^[^\w가-힣]{0,8}(?:abstract|summary|zusammenfassung|内容提要|內容提要|요\s*악(?=\s{1,3}본\s*연구)|(?:한\s*글|국\s*문|논\s*문)?\s*"
    r"(?:초\s*록|요\s*약(?:문)?))(?=$|[^a-zA-Z가-힣])[\s:：>\]〉】|❙〉.‐\-—–\ue000-\uf8ff\U000f0000-\U0010ffff]*"
)
_BODY = re.compile(
    r"(?i)^(?:[ⅠI1][.\s]*)?(?:머\s*리\s*말|들어가며|서\s*론|여는\s*말|introduction|"
    r"background\s+and\s+literature|references|참고\s*문헌|서\s*언|연구\s*목적|참고\s*자료)\s*$"
)
_FOOT = re.compile(
    r"(?i)^(?:[＊*†‡※]\s*|(?:copyright|correspondence\s*[:：]|(?:received|revised|accepted)\s*[:：\d]|corresponding author|"
    r"논문투고일|논문접수|투고일|게재확정|원고투고일|www\.|https?:|e-?mail\s*:|doi\s*:|교신저자))"
)
_NOISE = re.compile(
    r"(?i)@|https?://|www\.|<table|orcid|p?ISSN\b|논문투고일|게재확정|논문접수일|교신저자|"
    r"\b(?:corresponding author|all rights reserved|copyright ©|e-?mail\s*:|doi\s*:)|"
    r"[\ufffd\U000f0000-\U0010ffff]"
)
_KW_INLINE = re.compile(r"(?i)(?:\bKey\s*words?\s*[:：]|주제어\s*[:：]|핵심어\s*[:：])")
_END = re.compile(r"""[.!?。?!][‘’”"’)\]』＞>]*$""")
_MEASURE = re.compile(r"(?i)\b(?:purpose|methods?|results?|conclusions?)\s*:")
_HEADING_NAME = re.compile(
    r"(?i)^[^.,]{1,85}(?:[＊*†‡]|(?:university|professor|ph\.?\s*d\.?|institute|researcher|대학교|대학원|교수|연구소|학과)[)）.]?)$"
)
_REVIEWED = {"publisher_registry", "web_record", "odps_manual"}


def _language(value):
    k = len(_KO.findall(value))
    h = len(_HAN.findall(value))
    latin = len(_LAT.findall(value))
    if k > 0 and k >= .25 * latin:
        return "ko"
    if h > 2 and h > .8 * latin:
        return "zh"
    return "latin" if latin else ""


def _flat(text):
    return clean(text.replace("\u00ad", "").replace("\u200c", "").replace("\u200b", ""))


def _tokens(text):
    return key(re.sub(r"(?i)</?(?:sup|sub|i|b|em|strong)>", "", text or "").replace("ㆍ", ""))


def _label(row):
    if _STOP.match(row.text) and not re.match(r"(?i)^key\s*words?\s+(?:of|in|from|that|the|were|and)\b", row.text):
        return "terms"
    if _START.match(row.text):
        return "start"
    if _BODY.match(row.text):
        return "body"
    if _FOOT.match(row.text):
        return "foot"
    return ""


def _join(rows):
    result = ""
    for r in rows:
        note = [s for s in r.spans if re.fullmatch(r"\d{1,3}\)", s.text.strip())
                and r.baseline - s.baseline > .12 * r.size and s.size < .86 * r.size]
        s = _flat("".join(" " if v in note else v.text for v in r.spans)) if note else _flat(r.text)
        if not result:
            result = _START.sub("", s, count=1).strip()
        elif s:
            if result.endswith(("-", "‐")) and re.match("^[a-z]", s):
                result += s
            else:
                result += " " + s
    return result


@dataclass(frozen=True)
class Piece:
    page: int
    width: float
    height: float
    rows: tuple
    before: tuple
    after: tuple
    heading: str
    endpoint: str
    markers: tuple = ()

    @property
    def text(self):
        return _join(self.rows)

    @property
    def size(self):
        return Counter(r.size for r in self.rows).most_common(1)[0][0]

    @property
    def box(self):
        return unite(r.box for r in self.rows)


def _compatible(seq, row, width):
    prev = seq[-1]
    gap = row.baseline - prev.baseline
    separate = (prev.font == row.font and _END.search(prev.text)
                and len(seq) >= 3 and re.match(r"^[A-Z]", row.text)
                and abs(gap - 2 * (prev.baseline - seq[-2].baseline)) < .35 * prev.size)
    if not .71 * prev.size <= gap <= (3.5 if separate else 2.56) * prev.size:
        return False
    if abs(prev.size - row.size) > max(.25, .032 * prev.size):
        return False
    # A short last row can end well before the right margin. Left indents
    # and the width of the column still identify its paragraph.
    if abs(prev.box[0] - row.box[0]) > .12 * width:
        return False
    if abs(prev.box[2] - row.box[2]) > .43 * width and len(seq) == 1 and _HEADING_NAME.match(prev.text):
        return False
    if gap > 2.08 * prev.size and prev.font != row.font:
        return False
    return True


def split_page(lines, page, w, h):
    """Group physically adjacent rows even when the other column interleaves."""
    runs, barriers = [], []
    labels = {id(r): _label(r) for r in lines}
    for i, row in enumerate(lines):
        if row.text.lower() == "key" and any(re.match(r"(?i)^words?\b", s.text)
                                               for s in lines[i + 1:i + 5]):
            labels[id(row)] = "terms"
    for row in lines:
        label = labels[id(row)]
        if (label in {"terms", "body", "foot"} or label == "start" and
                len(key(_START.sub("", row.text))) < 12):
            barriers.append(row)
            continue
        if row.size < max(6.4, .008 * h) or row.size > max(14, .025 * h):
            continue
        if not .052 < row.baseline / h < .953 or not key(row.text):
            continue
        for seq in reversed(runs[-8:]):
            if label == "start":
                break
            if _compatible(seq, row, w) and not any(
                seq[-1].baseline < v.baseline <= row.baseline + .1 * row.size and (
                    v.box[2] >= seq[-1].box[0] or labels[id(v)] == "terms" and v.box[2] >= seq[-1].box[0] - .05 * w)
                and v.box[0] <= seq[-1].box[2] for v in barriers[-6:]
            ):
                seq.append(row)
                break
        else:
            runs.append([row])
            continue
        if label == "start":
            runs.append([row])
    for seq in runs:
        if len(seq) == 1 and len(key(seq[0].text)) < 5:
            continue
        x0, y0, x1, y1 = unite(v.box for v in seq)
        # Duplicated outlines used for bolding and tiny overlay symbols
        # should not count as paragraph starts or endings.
        before, after = [], []
        heading = endpoint = ""
        for r in lines:
            tag = labels[id(r)]
            if r.box[0] >= x1 + .028 * w or r.box[2] <= x0 - .028 * w:
                if not (tag in ("start", "terms") and x0 < w * .48 and x1 > w * .52):
                    continue
            if r.baseline < seq[0].baseline - .42 * seq[0].size:
                if r.size >= 6 and key(r.text):
                    before.append(r)
                if tag == "start" and seq[0].baseline - r.baseline <= .42 * h:
                    heading = r.text
            if r.baseline > seq[-1].baseline + .45 * seq[-1].size:
                if r.size >= 6 and key(r.text):
                    after.append(r)
                if (not endpoint and tag in ("terms", "body") and
                        r.baseline - seq[-1].baseline < .28 * h):
                    endpoint = r.text
        if labels[id(seq[0])] == "start":
            heading = _START.match(seq[0].text).group()
        markers = tuple(r for r in lines if r.size < .85 * seq[-1].size and
                        re.fullmatch(r"\d{1,3}\)", r.text) and
                        0 < seq[-1].baseline - r.baseline < .8 * seq[-1].size and
                        abs(r.box[0] - seq[-1].box[2]) < seq[-1].size)
        yield Piece(page, w, h, tuple(seq), tuple(before[-6:]), tuple(after[:5]), heading, endpoint, markers)


def _joinable(left, right):
    if right.page != left.page + 1 or left.endpoint or right.heading:
        return False
    if (len(right.rows) == 1 and (right.box[1] < .085 * right.height
            or not _END.search(right.text) and len(key(right.text)) < 32)):
        return False
    if any(_BODY.match(r.text) for r in right.before):
        return False
    if (left.box[3] < .51 * left.height or right.box[1] > .30 * right.height
            or abs(left.size - right.size) > max(.25, left.size * .025)):
        return False
    if len(left.rows) + len(right.rows) < 4:
        return False
    if _language(left.text) != _language(right.text):
        return False
    return True


def _columns(left, right):
    if right.page != left.page or left.endpoint or right.heading:
        return False
    if not (left.box[2] <= left.width * .53 and right.box[0] >= right.width * .47 and
            abs(left.size - right.size) <= .25):
        return False
    return bool(re.match("(?i)^Purpose\\s*:", left.text) and _STOP.match(right.endpoint)
                and re.search("(?i)conclusions?\\s*:", left.text + " " + right.text))


def _gather(pages):
    # Link the last paragraph on one page only to the first paragraph in
    # the same font on the next. Reject alternative continuations.
    for n, blocks in pages.items():
        for item in blocks:
            if not item.heading and not item.endpoint and len(item.rows) < 3:
                continue
            chain = [item]
            for _ in range(2):
                last = chain[-1]
                next_blocks = [v for v in pages.get(last.page + 1, ()) if _joinable(last, v)]
                if not next_blocks:
                    break
                candidate = min(next_blocks, key=lambda b: b.box[1])
                chain.append(candidate)
                if not candidate.endpoint and _END.search(candidate.text) and candidate.box[3] < .83 * candidate.height:
                    break
            for right in blocks:
                if _columns(item, right):
                    chain = [item, right]
                    break
            if len(chain) > 1:
                yield tuple(chain)
            yield (item,)


def _assemble(chain):
    result = chain[0].text
    for part in chain[1:]:
        s = part.text
        gap = "" if result.endswith(("-", "‐")) and re.match(r"^[a-z]", s) else " "
        result += gap + s
    return _flat(result)


def _regions(blocks):
    for chain in _gather(blocks):
        first, last = chain[0], chain[-1]
        if not first.heading and not last.endpoint:
            continue
        text = _assemble(chain)
        if len(key(text)) < (110 if _language(text) == "ko" else 180):
            continue
        bounded = _STOP.match(last.endpoint) and first.heading and last.rows[-1].size <= first.rows[0].size * 1.07
        if not (_END.search(text) or bounded and re.search(r"\bObjectives?:", text)) or _NOISE.search(text) or _KW_INLINE.search(text):
            continue
        yield chain, text



def _closed(chain):
    first, last = chain[0], chain[-1]
    if not first.heading and not _STOP.match(last.endpoint):
        return False
    if not first.heading and not first.before:
        return False
    if len(first.rows) < 2 and not first.heading:
        return False
    if not first.heading and first.box[1] / first.height < .15:
        return False
    if (first.before and (_BODY.match(first.before[-1].text) or _STOP.match(first.before[-1].text))
            and not _START.match(first.rows[0].text)):
        return False
    if re.match(r"(?i)^(?:received|revised|accepted)\b", first.text):
        return False
    if first.heading and not last.endpoint and first.box[1] > .75 * first.height:
        return False
    if first.heading and not last.endpoint and first.page > 3 and _language(first.text) == "latin":
        if len(chain) == 1 and not first.before:
            return False
    s = first.text
    if re.match(r"^[a-z]", s) and _language(s) == "latin":
        return False
    if re.match(r"(?i)^(?:[0-9]*\s*(?:department |professor |lecturer |corresponding |e-?mail |faculty )|"
                r"([ⅠⅡⅢⅣ]|[IVX]+)[.．]\s*|\[\d+\]|〈?부록|(?:제\s*\d+\s*장))", s):
        return False
    return True


def _frames(regions):
    closed = [(seq, text) for seq, text in regions if _closed(seq)]
    # The first page ending on a sentence is not a complete alternative
    # when the next matching body run continues directly up to the terms.
    included = {id(p) for seq, _ in closed if len(seq) > 1 for p in seq}
    return [(seq, text) for seq, text in closed if len(seq) > 1 or id(seq[0]) not in included]


def _inside(text, container):
    return len(text) >= 16 and text[:16] in container and text[-16:] in container


def _leakage(value):
    return (bool(_NOISE.search(value) or _KW_INLINE.search(value)) or
            re.search(r"(?i)\b(?:Key\s*(?:words?|terms)|kyewords|vol\.\s*\d|"
                      r"www\.|abstract)\b|핵심어|주제어|주요어|접수일|<tr>|</?td>|[①ⅠI1]\.\s*서\s*론", value))


def _precedes(before, old, first):
    if not before:
        return False
    if before == "abstract" and first.heading:
        return True
    if len(before) < 5:
        return False
    above = _tokens("".join(s.text for s in first.before))
    if _language(first.text) == "latin" and _language(old[:40]) == "ko" and first.heading:
        return True
    if first.before:
        row = first.before[-1]
        if (row.size >= .96 * first.size and row.size <= 1.04 * first.size
                and first.rows[0].baseline - row.baseline < 2.28 * first.size
                and not (_HEADING_NAME.match(row.text) or _START.match(row.text))):
            return False
    if _KO.search(old[:8]) and _language(first.text) == "ko":
        return bool(any(r.size > 1.25 * first.size and len(key(r.text)) >= 5
                        and key(r.text)[-5:] in before for r in first.before)
                    and not re.match(r"^(?:본\s*(?:연구|논문|고)|이\s*(?:연구|논문|글))", old))
    if re.search(r"(?i)^(?:the (?:main )?purpose |this (?:study|paper|research) |the aim |in this (?:article|study|paper) )", old):
        return False
    return (before in above or before[-15:] in above and (before[:12] in above
            or re.search(r"(?i)university|department|professor|<sup>", old))
            or before[:11] in above and "<sub>" in old)


def _reason(field, prior, chain, text, others):
    old = prior["value"]
    page = prior.get("page")
    x, y = _tokens(old), _tokens(text)
    first, last = chain[0], chain[-1]
    foreign = _language(text)
    language = _language(old)
    if x == y or not x:
        return
    if field == "abstract_en" and foreign != "latin" and not (
        foreign == language and _tokens(first.heading) == "abstract" and y.startswith(x)
    ):
        return
    start = y[:24] in x
    end = y[-24:] in x
    old_start = x[:24] in y
    old_end = x[-24:] in y
    cross = len(chain) > 1
    aligned = (first.heading and last.endpoint) or cross
    offset = x.find(y[:20])
    if (offset > 0 and _precedes(x[:offset], old, first) and (
            end or y in x or abs(len(x) - offset - len(y)) <= 4
            or first.heading and _STOP.match(last.endpoint) and _leakage(old))):
        return "abstract_prefix", "heading_or_byline"
    if foreign == language or start or end:
        if x in y and len(y) - len(x) >= 5:
            if y.startswith(x):
                return "abstract_missing_end", "continues_in_print"
            if y.endswith(x):
                return "abstract_missing_start", "earlier_paragraph"
            if aligned or first.before and last.endpoint:
                return "abstract_bridge", "inside_complete_abstract"
        if y in x:
            before, _, after = x.partition(y)
            if before or after:
                if before and not after:
                    return
                if before and not _precedes(before, old, first) and not _leakage(old):
                    return
                if _BODY.match(last.endpoint) and first.heading:
                    return "abstract_after_body", "introduction_heading"
                if after == "www" and _STOP.match(last.endpoint) or (
                        re.fullmatch(r"\d{1,3}", after) and last.endpoint and
                        re.search(r"\d+\)\s*$", old) and (_tokens(last.rows[-1].text).endswith(after)
                         or any(_tokens(v.text) == after for v in last.markers))):
                    return "abstract_after_body", "isolated_mark_or_footer"
                if len(after) >= 4 and (_KW_INLINE.search(old) or _STOP.match(last.endpoint)
                        or _leakage(old) or before and first.heading):
                    return "abstract_after_terms", "terms_or_following_section"
                if first.heading and (last.after and last.after[0].size < .90 * last.size or re.search(r"\d{1,4}\s*$", old)):
                    return "abstract_after_body", "adjacent_body_or_footer"
        if cross and last.page == first.page and _MEASURE.search(text) and (
            old_start or old_end or start or end
        ):
            return "abstract_column_order", "structured_columns"
        if cross:
            if start and end and len(y) > len(x) + 18:
                return "abstract_bridge", "middle_interrupted"
            if len(y) > len(x) + 30 and (start or old_start or old_end) and (last.endpoint or first.heading):
                return "abstract_missing_end", "continued_column_or_page"
            if len(x) > len(y) + 38 and (start or end or old_start or old_end):
                return "abstract_interruption", "material_between_pages"
        if len(x) > len(y) + 12 and (start or end) and last.endpoint:
            if start and _leakage(old):
                return "abstract_after_terms", "terms_after_last_sentence"
        if (start and len(x) > len(y) and _STOP.match(last.endpoint)
                and re.search(r"(?:\d[.\s-]*$|[가-힣].{0,16}(?:\d{4}\.))", old[-80:])
                and (len(x) - len(y) <= 4 or _KO.search(old[-40:]))
                and x[-15:] not in y):
            return "abstract_after_body", "dates_or_page_number"
        if len(y) > len(x) + 35 and aligned and (start or end or old_start or old_end):
            return ("abstract_missing_start" if end or old_end else "abstract_missing_end"), "subsection"
    # Whole-region failures require independent printed landmarks.
    front = first.page <= 3
    if not (first.heading and last.endpoint or front and _STOP.match(last.endpoint) or
            first.heading and _language(text) == "ko"):
        return
    if field == "abstract_en":
        if (foreign == "latin" and (language != "latin" and len(x) < 35 or "<table" in old.lower()
                or page and first.page == 1 and page not in (1, 2) and
                (len(x) < 40 or re.search(r"(?i)zusammenfassung", first.heading)))):
            return ("abstract_opening_area" if front else "abstract_closing_area"), "non_abstract_region"
        return
    if (foreign in {"ko", "zh"} and front and language == "latin"
            and (page and page > first.page or _tokens(first.heading) in {"국문초록", "국문요약", "논문요약"}
                 or _tokens(first.heading).startswith("요"))):
        return "abstract_opening_area", "primary_script_region"
    if foreign == language == "ko" and (len(x) < 50 or _leakage(old) and not (start or end)
            or page and page > 3 and front or len(x) * 3 < len(y) and first.heading and last.endpoint):
        return ("abstract_opening_area" if front else "abstract_closing_area"), "not_an_abstract"
    if (foreign == language == "ko" and first.heading and (len(x) * 3 < len(y) or page != first.page)
            and first.page not in (1, 2) and page == 1):
        return "abstract_closing_area", "local_abstract_at_end"
    if foreign == language == "latin" and first.page == 1 and page and page > 1 and not any(
        _language(v) != "latin" for _, v in others
    ):
        return "abstract_opening_area", "prose_instead_of_front_abstract"


def _select(field, prior, frames):
    if not prior or not prior.get("value"):
        return
    src = (prior.get("confidence") or {}).get("source") or ""
    if src.startswith("source_boundaries_") or src in _REVIEWED:
        return
    old = _tokens(prior["value"])
    proposals = []
    for seq, text in frames:
        reason = _reason(field, prior, seq, text, frames)
        if reason:
            proposals.append((reason, seq, text))
    if not proposals:
        return
    primary = [v for v in proposals if v[0][1] == "primary_script_region"]
    if primary:
        bounded = [v for v in primary if _STOP.match(v[1][-1].endpoint)]
        proposals = bounded or primary
    elif any(old == _tokens(s) for _, s in frames):
        return
    if len(proposals) > 1:
        ordered = [v for v in proposals if v[0][1] != "non_abstract_region" and (
            _tokens(v[2])[:24] in old or _tokens(v[2])[-24:] in old)]
        if ordered:
            proposals = ordered
    if len({_tokens(s) for _, _, s in proposals}) == 1:
        return proposals[0]


def _anchors(text, readings):
    """Verify a paragraph against separate OCR streams, including the interior."""
    seq = _tokens(text)
    if not seq:
        return
    width = min(14, max(4, len(seq) // 5))
    points = sorted({round(j * (len(seq) - width) / 7) for j in range(8)})
    anchors = [seq[i:i+width] for i in points]
    agreement = {}
    hits = []
    for ch, records in readings.items():
        parts = [(uid, _tokens(value)) for uid, value in records]
        full = "".join(s for _, s in parts)
        flags = [int(v in full) for v in anchors]
        count = sum(flags)
        if count < max(2, len(points) // 2):
            continue
        agreement[ch] = flags
        for uid, s in parts:
            if s and any(p in s for p in anchors):
                hits.append({"uid": uid, "ch": ch})
    if len(agreement) < 2:
        return
    return dict(anchors=anchors, offsets=points, coverage=agreement, units=hits)


def _spaced_stream(value):
    letters, breaks = [], set()
    for c in value:
        if c.isspace():
            breaks.add(len(letters))
        elif c.isalnum():
            letters.extend(key(c))
    return "".join(letters), breaks


def _spaces(text, readings):
    """Move a space only at a position attested in two independent readings."""
    if not _KO.search(text):
        return text
    seq, _ = _spaced_stream(text)
    if len(seq) < 14:
        return text
    streams = [_spaced_stream(" ".join(v for _, v in group)) for group in readings.values()]
    result = []
    pos = 0
    for c in text:
        if (c.isalnum() and result and (result[-1].isalnum() or
                result[-1] == " " and len(result) > 1 and result[-2].isalnum())):
            context = seq[max(0, pos-6):pos+6]
            if len(context) >= 7:
                votes = Counter()
                for stream, spaces in streams:
                    found = stream.find(context)
                    if found >= 0 and stream.find(context, found+1) < 0:
                        votes[found + min(pos, 6) in spaces] += 1
                if votes[True] >= 2 and result[-1].isalnum():
                    result.append(" ")
                elif votes[False] >= 2 and result[-1] == " " and _KO.match(c):
                    result.pop()
        result.append(c)
        if c.isalnum():
            pos += len(key(c))
    return "".join(result)


def _math(text, readings):
    repeated = re.compile(r"([𝛍𝜇µμ])\1{1,}")
    if not repeated.search(text):
        return text
    # A repeated mapping can hide an entire unit. The neighboring printed
    # numbers must occur beside the same symbol and unit in separate scans.
    for m in list(reversed(list(repeated.finditer(text)))):
        left = re.search(r"(\d+(?:\.\d+)?)\s*$", text[:m.start()])
        if not left:
            return
        pattern = re.compile(re.escape(left[1]) + r"\s*([µμ][a-zA-Z]{0,3})(?!\w)")
        names = Counter()
        for entries in readings.values():
            names.update({s for _, raw in entries for s in pattern.findall(raw)})
        accepted = [s for s, n in names.items() if n >= 2]
        if len(accepted) != 1:
            return
        text = text[:m.start()] + accepted[0] + text[m.end():]
    return text


def _symbols(text, piece, readings):
    """Interpret embedded font encodings only with local OCR corroboration."""
    symbols = {"\uf06d": "μ", "\uf057": "Ω"}
    for code, value in symbols.items():
        if code not in text:
            continue
        if not all("symbol" in s.font.lower() for r in piece.rows for s in r.spans if code in s.text):
            return
        count = sum(any(value in unicodedata.normalize("NFKC", raw.replace("\\mu", "μ").replace("\\Omega", "Ω"))
                        for _, raw in entries) for entries in readings.values())
        if count < 2:
            return
        text = text.replace(code, value)
    if "\uf000" in text:
        pairs = re.findall("\uf000([^\uf000]+)\uf000", text)
        if len(pairs) * 2 != text.count("\uf000"):
            return
        for title in pairs:
            known = any(key(found) == key(title) for entries in readings.values()
                        for _, raw in entries for found in re.findall("『([^』]+)』", raw))
            if not known:
                return
            text = text.replace("\uf000" + title + "\uf000", "『" + title + "』")
    if re.search(r"[\ue000-\uf8ff]", text):
        return
    if re.search("μm[23]", text) and any(
        s.text in ("2", "3") and s.size < .85 * r.size and s.baseline < r.baseline - .1 * r.size
        for r in piece.rows for s in r.spans):
        text = text.replace("μm2", "μm²").replace("μm3", "μm³")
    return _math(text, readings)


def _evidence(chosen, units):
    (rule, reason), seq, _ = chosen
    pieces = []
    fragments = []
    for q in seq:
        readings = ocr_sources(units(q.page))
        witnessed = _anchors(q.text, readings)
        if not witnessed:
            return
        corrected = _symbols(q.text, q, readings)
        if not corrected:
            return
        original = _tokens(corrected)
        corrected = _spaces(corrected, readings)
        if _tokens(corrected) != original:
            return
        fragments.append(corrected)
        pieces.append({
            "page": q.page, "pdf_box": [round(v, 2) for v in q.box], "rows": [v.record() for v in q.rows],
            "size": q.size, "witness": witnessed, "raised": [r.record() for r in q.markers],
            "previous": [v.record() for v in q.before[-2:]],
            "following": [v.record() for v in q.after[:2]],
        })
    text = fragments[0]
    for s in fragments[1:]:
        gap = "" if text.endswith(("-", "‐")) and re.match(r"^[a-z]", s) else " "
        text += gap + s
    return text, dict(
        signal=reason, placement="opening" if seq[0].page <= 3 else "closing",
        heading=seq[0].heading, endpoint=seq[-1].endpoint,
        coordinate_space="pdf_crop_pt", pages=[p.page for p in seq], sections=pieces,
    )


def _read(document):
    count = len(document)
    numbers = sorted(set(range(1, min(4, count) + 1)) | set(range(max(count - 3, 1), count + 1)))
    result = {}
    for n in numbers:
        pg = document[n-1]
        result[n] = list(split_page(prose_lines(pg), n, pg.rect.width, pg.rect.height))
    return _frames(list(_regions(result)))


def reconcile(meta, pages, units, offer, disabled, read, pdf):
    result = {"version": VERSION}
    fields = {}
    for field in ("abstract", "abstract_en"):
        prior = meta.get(field)
        if not isinstance(prior, dict) or not prior.get("value"):
            result[field] = "no_prior"
            continue
        source = (prior.get("confidence") or {}).get("source") or ""
        if source in _REVIEWED or source.startswith("source_boundaries_"):
            result[field] = "owned"
            continue
        fields[field] = prior
    if not fields:
        return result
    if not pdf or not Path(pdf).is_file():
        return dict(result, state="no_pdf")
    try:
        import fitz

        with fitz.open(pdf) as document:
            frames = _read(document)
    except (ImportError, OSError, ValueError, RuntimeError) as error:
        return dict(result, state="unavailable", error=type(error).__name__)
    result["regions"] = len(frames)
    for field, prior in fields.items():
        chosen = _select(field, prior, frames)
        if not chosen:
            result[field] = "no_unique_conflict" if frames else "no_closed_region"
            continue
        (rule, reason), seq, _ = chosen
        if rule in disabled:
            result[field] = "disabled"
            continue
        evidence = _evidence(chosen, units)
        if not evidence:
            result[field] = "unsupported_reading"
            continue
        proposed, proof = evidence
        result[field] = rule
        offer(rule, field, proposed, seq[0].page, proof)
    return result
