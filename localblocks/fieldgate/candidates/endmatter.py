"""Separate note-source hypotheses and back-matter signals for bibliography.
No printed text is changed. The resulting features belong to the row, not its label.
"""

import re

from .core import norm, plain

NOTE_TITLE = re.compile(r"^(?:주|주석|주해|미주|각주|각주및미주|notes|endnotes|footnotes|주기)$")
APPENDIX = re.compile(r"^\W*(?:부록(?:\W|\d|$)|appendix\b|저자\s*소개|필자\s*소개|author biographies)", re.I)
STAT = re.compile(
    r"(?i)(?:(?:^|\s)\*{1,4}\s*p\s*[=≤<]\s*0?\.\d|^(?:표\s*\d+\s*)?(?:주|참고|비고|note)\s*[:：])"
)
BIO = re.compile(
    r"^(?:[\*＊†‡•]\s*)?[가-힣]{2,4}\s*(?:\([^)]{1,30}\)\s*[:：]|은\s|는\s).{0,118}(?:학위|석사|박사|재직|교수|연구원|근무|졸업)"
)
FUND = re.compile(
    r"(?i)^\s*(?:\d{1,3}\)|\*{1,4}|[†‡])?\s*(?:(?:본|이)\s*(?:글|논문|연구)(?:은|는|에|의|를).{0,110}(?:발표|지원|학술대회|연구비|수행)|(?:this|the) (?:paper|study|work|research) (?:was|is) (?:partly )?(?:supported|funded|based))"
)
PAREN = re.compile(r"^\s*(?:\(?\d{1,3}\)\s+|[¹²³⁴⁵⁶⁷⁸⁹]\s*)")
NUM = re.compile(r"(?m)^\s*(\d{1,3})\)\s*")


def source_bands(ix, active):
    """A labelled note/appendix band ends at a new bibliography heading.
    A small local number sequence is suggestive, not grounds for deletion."""
    tags = {}
    under = ""
    table_page = 0
    for p in sorted(active):
        for b in ix.by_page.get(p, ()):
            t = b.text.strip()
            if not t or b.role in ("Page-number", "Page-header", "Page-footer"):
                continue
            if len(t) <= 44:
                key = b.key
                if key in ("참고문헌", "참고자료", "인용문헌", "references", "bibliography"):
                    under = ""
                elif NOTE_TITLE.fullmatch(key):
                    under = "note_heading"
                elif APPENDIX.match(t):
                    under = "appendix"
            if b.role == "Table":
                table_page = p
            if under:
                tags[b.uid] = under
            if b.role == "Footnote":
                tags[b.uid] = "footnote"
            if table_page == p and STAT.search(t[:100]):
                tags[b.uid] = "table_note"
            if b.role != "Footnote" and ("\n" in t or PAREN.match(t)):
                marks = NUM.findall(t[:1450])
                if len(marks) >= 2 and int(marks[1]) == int(marks[0]) + 1:
                    tags.setdefault(b.uid, "numbered_notes")
    return tags


def kind_for(entry, b, flags, tail, tag, after_table):
    if entry.get("style") == "footnote":
        return "footnote_route"
    text = entry["raw"]
    if tag == "note_heading":
        return tag
    if tail or tag or b and b.role == "Footnote":
        s = text[:180]
        if STAT.search(s):
            return "table_note"
        if after_table and re.match(r"^\s*\d{1,2}[.)]\s+", s) and not flags["credit"]:
            return "table_note"
        if BIO.match(s):
            return "biography"
        if FUND.match(s):
            return "funding_note"
        if tag == "appendix":
            return tag
        if tag == "footnote":
            return tag
        if tag == "numbered_notes":
            return tag
    return ""


# A separate translation heading is frequently attached to the final source
# in the original-language section. Only trim the complete tail pattern.
TRANSLATION = re.compile(
    r"(?i)\s+(?:[•·*-]?\s*국한?문\s*참고(?:자료|문헌)의?\s*영(?:문|어)\s*표기\s*)?"
    r"\(?\s*English\s+translation\s*/\s*romanization\s+of\s+references?\s+originally\s+written\s+in\s+Korean\s*\)?\s*$"
)


def appended_section(value, key, next_blocks, title):
    if len(value) > 48 and "ranslation" in value[-140:]:
        match = TRANSLATION.search(value, max(14, len(value) - 180))
        if match:
            return match.start(), "translation_heading", []
    # An independently marked abstract on the next page and the exact end
    # of this paper's title have to agree. Merely citing the paper is not enough.
    if (
        len(title) < 24
        or len(key) < 36
        or not key.endswith(title[-17:])
        or not next_blocks
        or not any(b.key in ("abstract", "영문초록", "영문요약") for b in next_blocks[:7])
    ):
        return
    for b in next_blocks[:10]:
        if not (16 <= len(b.text) <= 240 and title.endswith(b.key) and key.endswith(b.key)):
            continue
        lo = max(12, len(value) - len(b.text) - 32)
        for match in re.finditer(r"\s+", value[lo:]):
            cut = lo + match.start()
            if norm(value[cut:]) == b.key:
                return cut, "next_title", [b.span()]


def without_running_title(value, next_blocks, journal):
    """Require the exact peer masthead AND the next physical text continuation."""
    if len(journal) < 7 or "\n" not in value or not next_blocks:
        return
    a, b = value.split("\n", 1)
    if len(a) < 20 or len(b) < 16 or journal not in norm(b[:100]):
        return
    for block in next_blocks[:5]:
        if block.role != "Text" or len(block.text) < 8:
            continue
        # A unified rectangle may be the median of many members. It is the
        # first text line on the next page that certifies the continuation.
        prefix = norm(block.text[:60].split("\n", 1)[0])[:12]
        if len(prefix) < 7:
            return
        # Test only the short interval immediately after the physical break.
        for m in re.finditer(r"\s+", b[:110]):
            if norm(b[m.end() : m.end() + 44]).startswith(prefix) and norm(b[: m.start()]).endswith(journal):
                return plain(a) + " " + plain(b[m.end() :]), block.span(
                    0, min(len(block.text.split("\n", 1)[0]), len(b) - m.end())
                )
        return


# Publication dates and years inside citations are not enough. A Korean CV
# timeline also prints a colon, an appointment or degree and a
# nearby profile heading. The original character offsets stay reversible.
PERIOD = re.compile(
    r"^(?:[•▪■-]\s*)?(?:19|20)\d\d\s*년\s*\d{1,2}\s*월\s*(?:[~–-]\s*(?:현재|(?:19|20)\d\d\s*년\s*\d{1,2}\s*월)\s*)?[:：]"
)
GRADUATION = re.compile(r"^(?:19|20)\d\d\s*[:：].{3,115}졸업\s*\(\s*(?:학사|석사|박사)\s*\)$")
CAREER = re.compile(
    r"(?i)대학교|대학원|학사\)|박사\)|석사\)|교수|연구원|연구소|재직|university|research fellow|professor"
)
PROFILE = re.compile(r"(?:[정준종]?\s*회\s*원\s*[\]】]|관\s*심\s*분\s*야|저자\s*소개)")
BILINGUAL = re.compile(r"\n\s*([가-힣](?:\s*[가-힣]){1,3})\s*\(\s*([A-Za-z.,'’ -]{3,48})\s*\)\s*$")


def profile_tail(z, page, value):
    period = (PERIOD.match(value) or GRADUATION.match(value)) if len(value) < 240 else None
    name = BILINGUAL.search(value, max(15, len(value) - 78)) if not period and "\n" in value else None
    if period:
        if not CAREER.search(value):
            return
    elif name:
        if norm(name[1]) not in {norm(u) for u in z.base["AUTHOR"]}:
            return
        if z.base["AUTHOR_EN"] and norm(name[2]) not in {norm(u) for u in z.base["AUTHOR_EN"]}:
            return
    else:
        return
    page_blocks = z.ix.by_page.get(page, ())
    if not any(PROFILE.search(b.text[:100]) or PROFILE.search(b.text[-90:]) for b in page_blocks):
        return
    witness = value if period else name[0].strip()
    for b in page_blocks:
        if period and period.re is GRADUATION and not PROFILE.search(b.text[:100]):
            continue
        if witness in b.text:
            return (None if period else name.start()), b.find(witness)
        if period and len(b.text) < 1600 and norm(witness) in b.key:
            # Rebase a split CV row only when its complete non-space text agrees.
            lo = b.text.find(witness[:4])
            hi = b.text.find(witness[-3:], max(lo, 0))
            if 0 <= lo < hi and norm(b.text[lo : hi + 3]) == norm(witness):
                return None, b.span(lo, hi + 3)
            return None, b.span()
