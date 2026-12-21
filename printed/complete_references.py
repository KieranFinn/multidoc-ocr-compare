"""Two readings of each existing bibliography entry.

UID, original text, source geometry, order, number, citation links and prior reviews
are immutable. A second parser works from the two ends of the printed entry,
including the next hanging-indent band when an OCR unit ended early.
"""
from copy import deepcopy
import hashlib
import re
from printed.reference_pages import key, plain
from printed import reference_clauses
from printed import reference_reprint
from printed import reference_parallel
from printed import reference_frames
from printed import reference_roles
from printed import reference_interruptions
from printed import reference_edges
from printed import reference_brackets
from printed import reference_style
from printed import reference_register
from printed import reference_turns
from printed import reference_outer
from printed import reference_galleys
from printed import reference_locator
from printed import reference_endmatter
from printed import reference_wordbreaks
from printed import reference_witness
from printed import reference_leaf
from printed import reference_resets
from printed import reference_continued
from printed import reference_works
from printed import reference_columns
from printed import reference_composite
from printed import reference_numbered_bands
from printed import reference_imprint_year
from printed import reference_sequence
from printed import reference_square
from printed import reference_square_sequence
from printed import reference_square_fields
from printed import reference_dates
from printed import reference_date_slots
from printed import reference_partition
from printed import reference_profiles
from printed import reference_details
from printed import reference_closing
from printed import reference_terminal_repairs
from printed import reference_terminal_gaps
from printed import reference_terminal_overflow
from printed import reference_folio_slots
from printed import reference_split_edition
from printed import reference_inline_books
from printed import reference_western_books
from printed import reference_line_runs
from printed import reference_intact_titles
from printed import reference_intact_media
from printed import reference_intact_serials
from printed import reference_intact_decisions
from printed import reference_blank_slots

VERSION="complete_references_v1"
RULES=(
    "carry_same_column","carry_between_columns","carry_next_page","carry_publisher",
    "carry_degree_note","carry_chapter","carry_report","carry_bare_journal",
    "numbered_year_after_source","numbered_second_author","numbered_title_in_authors",
    "serial_colon_pages","serial_comma_in_title","serial_quote_in_title",
    "serial_journal_in_title","serial_decorated_source","serial_article_locator",
    "degree_after_title","city_after_title","retrieval_after_title","carry_retrieval",
    "printed_source_continuation","intact_serial_core","intact_foot_of_serial",
    "nested_title_quotes","explicit_title_before_imprint","quoted_body_date",
    "bracketed_journal_delimiter","balanced_volume_heading","multiline_degree",
    "comma_before_edition_date","comma_before_serial","title_before_press",
    "marked_web_title","marked_italic_serial","separated_page_range",
    "intact_entry_across_leaf","intact_serial_margins","missing_source_with_locator",
    "title_gap_before_source","printed_glyph_in_serial",
    "numbered_emphasis_inside_title","inner_voice_in_quotes","academic_subtitle_before_journal",
    "headline_before_url","marked_title_before_link","inline_name_in_numeric_serial",
    "press_before_edition","headline_before_access_date","comma_before_academic_tail",
    "dot_between_volume_issue","period_in_short_journal","paired_journal_delimiters",
    "date_in_newspaper","full_serial_from_rectangles","journal_repeated_in_heading",
    "issue_range_not_page","academic_title_before_degree","quoted_heading_before_series",
    "edition_after_heading","title_before_dated_medium","printed_lecture_name",
    "region_before_publisher","series_comma_before_volume","retrieval_inside_quote",
    "closed_broadcast_heading","emphasis_inside_book","withheld_conference_title",
    "marked_title_and_dated_tail","serial_with_regex_byline","title_in_parallel_brackets",
    "consecutive_nested_headings","marked_serial_glyphs","numbered_title_press",
    "title_with_empty_issue","period_before_page_range",
    "last_words_before_citation","same_title_at_page_end","journal_inside_quote",
    "year_in_printed_title","italic_after_question","title_before_retrieved",
    "imprint_glyph_from_panel","bibliography_edition_line","labeled_volume_and_issue",
    "indented_final_credit","split_latin_diacritic","range_issue_and_locator",
    "two_leaf_regex_byline",
)+reference_clauses.NAMES+reference_reprint.NAMES+reference_parallel.NAMES+("consecutive_next_leaf",)+reference_frames.NAMES+reference_roles.NAMES+reference_interruptions.NAMES+reference_edges.NAMES+reference_brackets.NAMES+reference_style.NAMES+reference_register.NAMES+reference_turns.NAMES+reference_outer.NAMES+reference_galleys.NAMES+reference_locator.NAMES+reference_endmatter.NAMES+reference_wordbreaks.NAMES+reference_witness.NAMES+reference_leaf.NAMES+reference_resets.NAMES+reference_continued.NAMES+reference_works.NAMES+reference_columns.NAMES+reference_composite.NAMES+reference_numbered_bands.NAMES+reference_imprint_year.NAMES+reference_sequence.NAMES+reference_square.NAMES+reference_square_sequence.NAMES+reference_square_fields.NAMES+reference_dates.NAMES+reference_date_slots.NAMES+reference_partition.NAMES+reference_profiles.NAMES+reference_details.NAMES+reference_closing.NAMES+reference_terminal_repairs.NAMES+reference_terminal_gaps.NAMES+reference_terminal_overflow.NAMES+reference_blank_slots.NAMES+reference_folio_slots.NAMES+reference_split_edition.NAMES+reference_inline_books.NAMES+reference_western_books.NAMES+reference_line_runs.NAMES+reference_intact_titles.NAMES+reference_intact_media.NAMES+reference_intact_serials.NAMES+reference_intact_decisions.NAMES

_P=r"[a-zA-Z]?\d{1,7}(?:\s*[-‐‑–—~−]\s*[a-zA-Z]?\d{1,7})?"
_YEAR=r"(?:18|19|20)\d{2}"
_AUTHOR_YEAR=re.compile(r"^(?P<names>.{1,550}?)(?:\s*[(]|\s+)(?P<year>"+_YEAR+r")[a-z]?(?:\s*[)]\s*[.,:;]?|[.,:;])\s*(?P<body>.+)$")
_END=re.compile(r"(?i)(?:[.,]\s*|\s+)(?:vol(?:ume)?\.?\s*)?(?P<v>\d{1,4})"
                r"(?:\s*(?:\(\s*(?P<i>[\dA-Za-z]{1,5}(?:[-/]\d+)?)\s*\)|,?\s*no\.\s*(?P<j>\d{1,4})))?"
                r"\s*(?P<sep>[,:])\s*(?:pp?\.?\s*|article\s+)?(?P<p>"+_P+r")\.?\s*$")
_KEND=re.compile(r"[,·. ]?\s*제\s*(?P<v>\d{1,4})\s*(?:집|권)(?:\s*제?\s*(?P<i>\d{1,3})\s*호)?"
                 r"\s*[,:]\s*(?:pp?\.\s*)?(?P<p>"+_P+r")\.?$")
_SERIAL_ONLY=re.compile(r"[, ]\s*(?P<v>\d{1,4})\((?P<i>\d{1,3})\)\.?$")
_ITALIC=re.compile(r"[*]+")
_MARKED=re.compile(r"^(?:“(.+?)”|\"(.+?)\"|「(.+?)」|『(.+?)』|〈(.+?)〉|《(.+?)》)\s*[,.:]?\s*(.+)$")
_BAD_TITLE=re.compile(r"(?i)(?:https?://|www\.|\b(?:pubmed|crossref|retrieved|issn)\b|\bdoi[ :]|[{}]|^\d+\.\s+[A-Z]\.)")
_JOURNAL_BAD=re.compile(r"(?i)(?:[{}<>!?;@＝]|https?:|(?:^|\s)(?:vol\.?|no\.|pp\.|in:|retrieved|doi[:]?)\s|[가-힣]다\.|(?:19|20)\d\d[;,])")
_BR=(("(",")"),("[","]"),("「","」"),("『","』"),("“","”"),("〈","〉"),("《","》"))


def _balanced(t):
    return all(t.count(a)==t.count(b)for a,b in _BR)


def _body(row,raw):
    text=_ITALIC.sub("",plain(raw)).strip()
    text=re.sub(r"(?i)\s+\'?\s*’\s*s\b","’s",text)
    match=_AUTHOR_YEAR.fullmatch(text)
    if not match or match["year"]!=str(row.get("year")):
        return
    a=match["names"]
    if re.search(r"https?://|[“”「」]",a) or len(key(a))<2:
        return
    clean=re.sub(r"^(?:\[\d+\]|\d+[.)])\s*","",a)
    old=key(row.get("authors_raw"))
    if old and old not in (key(clean),key(a)) and not key(a).endswith(old):
        return
    return match["body"].lstrip(" .,")


def title_ok(s):
    return (len(key(s))>=5 and not _BAD_TITLE.search(s) and _balanced(s)
            and not s.rstrip().endswith((",",":",";","/","("))
            and not re.search(r"(?i)(?:\bet al\.|\s(?:and|the|for|of|in|by|with|a|an))$",s)
            and not re.search(r"\.\s+[A-Za-z가-힣-]{2,}, [A-Z]\..{0,35}\("+_YEAR+r"\)",s))


def _short_journal(s):
    # A chain of printed initials / abbreviated words after a sentence boundary.
    return (bool(re.fullmatch(r"(?:[A-Z][a-z]{0,8}\.?\s+){1,8}[A-Z][a-z]{1,7}",s))
            and bool(re.search(r"\.\s",s)) and not re.search(r"(?:\b[A-Z]\.\s+){2}",s)
            and any(re.fullmatch(r"(?:[A-Z]|[A-Z][a-z]{1,5})\.",part) for part in s.split()[:-1]))


def _journal(s):
    s=s.strip(' .,;*')
    if s.startswith("-") and s.endswith("\x03"):
        s=s[1:-1].strip()
    if re.search(r"[\x00-\x08\ufffd]",s):
        return
    for a,b in (("『","』"),("「","」"),("《","》"),("〈","〉"),("<",">"),("\uf000","\uf000"),("≪","≫"),("“","”")):
        if s.startswith(a) and s.endswith(b):
            s=s[len(a):-len(b)].strip()
            break
    if (not 2<=len(key(s))<=115 or _JOURNAL_BAD.search(s) or not _balanced(s) or
            any(c in s for c in "“”「」『』〈〉\"") or not any(c.isalpha()for c in s)
            or re.search(r"^\d|[,:-]$",s) or len(s.split())>18
            or re.search(r"\.\s",s) and not _short_journal(s)):
        return
    return s


def _imprint(body,allow_short=False):
    q=re.split(r"(?i)\s+(?:https?\s*:\s*//|doi:?\s*10\.\d{4}|www\.|검색일\s*[:：])",body)[0].strip(" ,")
    dotted=re.search(r"(?:,?\s+)(\d{1,4})\.(\d{1,3}):\s*(?:pp?\.\s*)?("+_P+r")\.?$",q)
    if dotted:
        if 1800<=int(dotted[1])<=2099:
            return
        return q[:dotted.start()].rstrip(" ,"),dict(volume=dotted[1],issue=dotted[2],pages=dotted[3]),"dot"
    match=_KEND.search(q) or _END.search(q)
    if not match and allow_short:
        match=_SERIAL_ONLY.search(q)
    if not match:
        return
    parts=match.groupdict()
    fields=dict(volume=parts["v"])
    if issue:=parts.get("i")or parts.get("j"):
        fields["issue"]=issue
    if pages:=parts.get("p"):
        fields["pages"]=pages
    lead=q[:match.start()].strip(" ,")
    if re.search(r"(?i)\bNo$",lead) and "issue" not in fields:
        fields["issue"]=fields.pop("volume")
        lead=lead[:-2].rstrip(" ,")
    if not lead:
        return
    if re.search(r"\b\d{1,3}\(\d{1,3}\)$|\b(?:January|February|March|April|May|June|July|August|September|October|November|December)$",lead,re.I):
        return
    return lead,fields,parts.get("sep","")


def _boundary(lead):
    # Close the outer title before considering punctuation inside it.
    mark=_MARKED.fullmatch(lead)
    if mark:
        t=next(p for p in mark.groups()[:-1] if p)
        s=mark.groups()[-1]
        if title_ok(t.rstrip("., ")) and (src:=_journal(s)):
            return t.rstrip("., "),src,"quoted"
    for br in re.finditer(r"[.!?]\s+",lead):
        title=lead[:br.start()+1].rstrip(". ")
        journal=lead[br.end():]
        if (title_ok(title) and _short_journal(journal) and _journal(journal)
                and not re.search(r"\b(?:e\.g|i\.e|al|etc|dr|vs|st)$",title,re.I)):
            return title,journal,"abbreviation"
    for m in reversed(list(re.finditer(r"(?:[.!?]\s+|[.]\s*(?=[<『《〈]))",lead))):
        t=lead[:m.start()+1].rstrip(". ")
        s=_journal(lead[m.end():])
        if (not s or not title_ok(t) or re.search(r"(?i)\b(?:e\.g|i\.e|al|etc|vol|inc|dr|mr|ms|vs|st)$",t)
                or re.search(r"\b[A-Z]$",t) and len(t)>1 and t[-2]=="."):
            continue
        if re.search(r"[a-zA-Z]",s[0])and not s[0].isupper():
            continue
        return t,s,"sentence"


def _grade(t):
    # A degree note may be preceded by a school or followed by an institution.
    match=re.fullmatch(r"(.+?)[.」”]\s*,?\s*([^“”「」,.]{0,60}(?:박사|석사)\s*학위\s*(?:청구\s*)?논문(?:,\s*[^.,]{2,50})?)\.?",t)
    if match:
        title,source=match.groups()
        if m:=re.fullmatch(r"(.+?)\.\s+([가-힣]{2,16}대학교\s*(?:[가-힣]*대학원)?)",title):
            title=m[1]
            source=m[2]+". "+source
        return title.lstrip("「“").rstrip(". "),source
    m=re.fullmatch(r"([^.,]{6,200}?)\s+([가-힣]{2,12}대학교(?:\s+대학원)?\s+(?:석사|박사)학위\s*논문)\.?",t)
    if m:
        return m.groups()
    match=re.fullmatch(r"(.+?)\.\s+((?i:unpublished (?:master[’']s|doctoral) (?:thesis|dissertation)\.\s+)[^.]{3,100})\.?",t)
    if match:
        return match.groups()


def _book(t):
    m=re.fullmatch(r"(.+?)\.\s+([^.:;]{2,42}:\s+[^:;]{2,130})\.?",t)
    if not m or re.search(r"연구보고\s+\d",m[1]) or re.search(r"https?|\d|[<>{}]|\.\s",m[2])or len(m[2].split(":")[0].split())>4:
        return
    return m[1],m[2].rstrip(".")


def _special(text):
    m=re.fullmatch(r"(.+?)\.\s+(Retrieved from https?://.+?\.pdf)\.?",text)
    if m and title_ok(m[1]):
        return RULES[20],dict(title=m[1],source=m[2])
    m=re.fullmatch(r"(.+?)\.\s+In\s+(.+?)\s*\(Eds?\.\),?\s+(.+?)\s*\(pp\.\s*("+_P+r")\)\.\s*(.+?)\.?",text)
    if m and title_ok(m[1]) and title_ok(m[3]):
        return RULES[5],dict(title=m[1],container_title=m[3],editor=m[2],pages=m[4],source=m[3],publisher=m[5])
    m=re.fullmatch(r"(.+?)\.\s*(\(연구보고\s+[-\d]+\)\.\s*.+?:\s*[가-힣]{2,20})\.?",text)
    if m and title_ok(m[1]):
        return RULES[6],dict(title=m[1],source=m[2])
    m=re.fullmatch(r"(.+?)\.\s+((?:[A-Z][^.;:]{1,90}(?:Press|Publications)(?:, [A-Z][A-Za-z ]+)?|[가-힣 ]{2,25}연구원))\.?",text)
    if m and title_ok(m[1]):
        return RULES[3],dict(title=m[1],source=m[2])
    m=re.fullmatch(r"(.+?)\.\s+([A-Z][^.;:]{1,80} (?:Journal|Management|Studies))(?:,\s*("+_P+r"))?\.?",text)
    if m and title_ok(m[1]):
        return RULES[7],dict(title=m[1],source=m[2],**({"pages":m[3]}if m[3]else{}))


def _joined(first,tail):
    # Honor explicit printed joiners. Do not invent a new spelling across an arbitrary fold.
    t=first.strip()
    for line in tail:
        x=plain(line["text"])
        if t.endswith("-") and re.search("[a-z]-$",t) and re.match("[a-z]",x):
            t+=x
        elif x.startswith("-")and re.search(r"[가-힣]$",t)and re.match(r"-[가-힣]",x):
            t+=x
        elif re.search(r"[가-힣]$",t) and re.match(r"^(?:[로서이은을의에서과]|응적|해)\s",x):
            t+=x
        elif (re.search(r"(?:^|[. ]+)한$",t) and x.startswith("국") or
              t.endswith("대") and x.startswith("학교")):
            t+=x
        else:
            t+=" "+x
    return t


def _carry(row,flow):
    if row.get("style")not in ("authoryear","numbered","bracketed") or not row.get("year"):
        return
    raw=row["raw"];title=key(row.get("title"))
    if (not title or len(title)<5 or row.get("pages") or row.get("volume")
            or not key(raw).endswith(title) or not _body(row,raw)):
        return
    n=row["page"]
    piece=raw
    pos=flow.carry(n,piece)
    # A DOI's terminal digits can be prepended to the first line of the following item.
    if not pos and re.match(r"^\d+\s+[A-Z][a-z]+,",piece) and row["style"]=="authoryear":
        trimmed=re.sub(r"^\d+\s+","",piece)
        if flow.locate(n,key(trimmed)):
            piece=trimmed
            pos=flow.carry(n,piece)
    if not pos:
        return
    head=_body(row,raw)
    if head.endswith((":”",':"')):
        head=head[:-1]
    if _imprint(head) or _book(head) or re.search(r"\d+\(\d+\)\s*:$",head):
        return
    m=pos["last_page"]
    for length in range(1,len(pos["tail"])+1):
        tail=pos["tail"][:length]
        body=_joined(head,tail)
        body=_heal_wrap(body,tail)
        if "(pp." in body and re.search(r"\d-\d+ \d+\)",body):
            body=re.sub(r"(?<=\d) (?=\d+\))","",body)
        resolved=None
        if re.search(r"\.\s+In\s+|\(Eds?\.\),",body):
            if length!=len(pos["tail"]):
                continue
            chapter=_special(body)
            if not chapter or chapter[0]!=RULES[5]:
                return
            resolved=chapter
        elif (z:=_imprint(body)) and (q:=_boundary(z[0])):
            t,s,why=q
            if not z[1].get("pages") or not re.search(r"[0-9]",z[1]["pages"]):
                continue
            rule=RULES[{"row":0,"column":1,"page":2}[pos["style"]]]
            resolved=rule,dict(title=t,source=s,**z[1])
        elif q:=_grade(body):
            resolved=RULES[4],dict(title=q[0],source=q[1])
        elif length==len(pos["tail"]) and (q:=_book(body)):
            resolved=RULES[3],dict(title=q[0],source=q[1])
        elif length==len(pos["tail"]):
            resolved=_special(body)
        if not resolved:
            continue
        rule,v=resolved
        if not title_ok(v["title"]) or not _balanced(v["source"]):
            continue
        if rule==RULES[5]:
            if not (key(v["container_title"]).startswith(title) or key(v["title"]).startswith(title)
                    or key(head).startswith(key(v["title"]+" In"))):
                continue
        elif head.endswith((".","!","?")) and key(head)!=key(v["title"]):
            continue
        elif not key(v["title"]).startswith(title):
            continue
        if len(pos["tail"])>length:
            next_text=plain(pos["tail"][length]["text"])
            if (re.match(r"^(?:\d+|[,(,:]|and\b|[a-z])",next_text) and
                    not re.match(r"^(?:https?://|www\.|doi:)",next_text)):
                continue
        head_sources=flow.ocr(n,key(piece))
        tail_sources=flow.ocr(m,key("".join(t["text"]for t in tail)))
        evidence=dict(pos,tail=tail,ocr_first=head_sources,ocr_tail=tail_sources,
                      full_text=_joined(plain(piece),tail),base_raw=piece)
        if rule==RULES[3] and (alt:=reference_brackets.translated_book(flow,row,v,evidence)):
            return alt
        return rule,v,evidence



def _internal(row):
    from printed.reference_headings import interpret
    from printed.reference_interior import recover
    return (_inner(row) or _marked_entry(row) or _more_fields(row) or interpret(row)
            or recover(row) or reference_clauses.recover(row) or reference_parallel.recover(row) or reference_frames.recover(row) or reference_roles.recover(row))


def _eligible(r):
    return (r.get("uid") and isinstance(r.get("page"),int) and r.get("page")>0 and
            r.get("style") in ("numbered","authoryear","bracketed") and r.get("raw")
            and not r.get("printed_structure") and not r.get("source_review")
            and not r.get("manual") and
            (r.get("confidence")or{}).get("source") in ("layoutx_region","regex"))


def _print_ok(flow,evidence):
    if "first_page"in evidence:
        return bool(evidence["ocr_first"]and evidence["ocr_tail"])
    if evidence.get("ocr"):
        return True
    return bool(evidence.get("first_tokens")and evidence.get("last_tokens") and evidence.get("middle_tokens"))


def _proof(flow,r,text):
    seen=flow.witness(r["page"],text)
    if not seen:
        return {}
    if not seen["ocr"]:
        term=key(text)
        k=len(term)//2
        if len(term)>46:
            for name,part in [("first_tokens",term[:23]),("middle_tokens",term[k-12:k+12]),("last_tokens",term[-23:])]:
                seen[name]=flow.ocr(r["page"],part)
    return seen


def choose(rows,flow,*,locked=False,disabled=()):
    """Return two independent sparse patches and the reason for every decision."""
    selected={};raw_b={};audit=[]
    sequence_slots,omitted=reference_sequence.route(flow,rows)
    labels,extras=reference_square_sequence.route(flow,rows)
    sequence_slots.update(reference_square_fields.route(flow,rows))
    sequence_slots.update(labels)
    profile_tails,unread=reference_profiles.route(flow,rows)
    sequence_slots.update(profile_tails)
    details=reference_details.route(flow,rows)
    omitted+=unread
    omitted+=extras
    omitted+=reference_date_slots.route(flow,rows)
    partitions=reference_partition.route(flow,rows)
    closing=reference_closing.route(flow,rows)
    terminal_repairs=reference_terminal_repairs.route(flow,rows)
    omitted+=reference_terminal_gaps.route(flow,rows)
    overflow=reference_terminal_overflow.route(flow,rows)
    empty_slots=reference_blank_slots.route(flow,rows)
    folio_slots=reference_folio_slots.route(flow,rows)
    split_edition=reference_split_edition.route(flow,rows)
    inline_books=reference_inline_books.route(flow,rows)
    western_books=reference_western_books.route(flow,rows)
    line_runs=reference_line_runs.route(flow,rows)
    intact_titles=reference_intact_titles.route(flow,rows)
    intact_media=reference_intact_media.route(flow,rows)
    intact_serials=reference_intact_serials.route(flow,rows)
    intact_decisions=reference_intact_decisions.route(flow,rows)
    rightmost={(r.get("page"),r.get("year"),key(r.get("title"))):i for i,r in enumerate(rows)}
    for i,r in enumerate(rows):
        if not _eligible(r):
            continue
        candidate=reference_endmatter.append_range(flow,r) or _carry(r,flow)
        if candidate:
            rule,fields,evidence=candidate
        else:
            result=_internal(r)
            if not result:
                rule,fields,text,evidence=None,{},None,{}
            else:
                rule,fields,text=result
                evidence=_proof(flow,r,text)
            if not evidence or not _print_ok(flow,evidence):
                if text and (alt:=_inside_witness(flow,r,rule,fields,text)):
                    rule,fields,evidence=alt
                elif text and (cross:=flow.across(r["page"],text)):
                    evidence=dict(cross,base_rule=rule)
                    if rule not in reference_clauses.NAMES+reference_parallel.NAMES:
                        rule=RULES[36]
                elif text and (recovered:=_read_panel(flow,r,rule,fields,text)):
                    rule,fields,evidence=recovered
                else:
                    from printed.reference_interior import from_page
                    if found:=from_page(flow,r,rule,fields):
                        rule,fields,evidence=found
            if (not evidence or not _print_ok(flow,evidence)) and (
                    reprint:=reference_reprint.from_rows(flow,r,rule,fields)):
                rule,fields,evidence=reprint
            if not evidence or not _print_ok(flow,evidence):
                if gap:=reference_interruptions.from_rows(flow,r):
                    rule,fields,evidence=gap
            if not evidence or not _print_ok(flow,evidence):
                if edge:=reference_edges.from_rows(flow,r):
                    rule,fields,evidence=edge
            if (not evidence or not _print_ok(flow,evidence)) and text:
                if signed:=reference_brackets.read_again(flow,r,rule,fields,text):
                    rule,fields,evidence=signed
            if not evidence and rule and (witness:=reference_register.read_head(flow,r,rule,fields)):
                rule,fields,evidence=witness
            if not evidence and rule and (span:=reference_turns.read_span(flow,r,rule,fields)):
                rule,fields,evidence=span
            if not evidence and rule and (adjacent:=reference_reprint.following_leaf(flow,rows,i,fields)):
                evidence=adjacent
                if rule not in reference_parallel.NAMES:
                    evidence["base_rule"]=rule
                    rule="consecutive_next_leaf"
        if not rule and (styled:=reference_style.read_italic(flow,r)):
            rule,fields,evidence=styled
        if not rule and (outer:=reference_outer.recover(flow,r)):
            rule,fields,evidence=outer
        if (not evidence or not _print_ok(flow,evidence)) and (band:=reference_galleys.revisit(flow,r)):
            rule,fields,evidence=band
        if rule and not evidence and (restored:=reference_witness.again(flow,rows,i,rule,fields)):
            rule,fields,evidence=restored
        if not rule and (linked:=reference_locator.separate(flow,r)):
            rule,fields,evidence=linked
        if not evidence and (leaf:=reference_leaf.read(flow,rows,i,rule,fields)):
            rule,fields,evidence=leaf
        if not evidence and (reset:=reference_resets.revisit(flow,rows,i)):
            rule,fields,evidence=reset
        if not evidence and (continued:=reference_continued.recover(flow,rows,i)):
            rule,fields,evidence=continued
        if not evidence and (work:=reference_works.recover(flow,rows,i)):
            rule,fields,evidence=work
        if not evidence and rule and (columns:=reference_columns.recover(flow,rows,i,rule,fields)):
            rule,fields,evidence=columns
        if not evidence and (joint:=reference_composite.recover(flow,r,rule,fields)):
            rule,fields,evidence=joint
        if ((not evidence or (r.get('confidence')or{}).get('source')=='regex' and rule in RULES[8:11])
                and (numbered:=reference_numbered_bands.recover(flow,rows,i))):
            rule,fields,evidence=numbered
        if not evidence and (dated:=reference_imprint_year.recover(flow,rows,i)):
            rule,fields,evidence=dated
        if i in sequence_slots and not evidence:
            rule,fields,evidence=sequence_slots[i]
        if not evidence and (square:=reference_square.recover(flow,r)):
            rule,fields,evidence=square
        if not evidence and (dated_fields:=reference_dates.recover(flow,rows,i)):
            rule,fields,evidence=dated_fields
        if evidence.get("continued_byline"):
            evidence["panel_rule"]=rule
            rule=RULES[85]
        if (not evidence and i in intact_media and (r.get("confidence")or{}).get("source")=="regex"):
            rule,fields,evidence=intact_media[i]
        if ((r.get("confidence")or{}).get("source")=="regex" and
                rule not in reference_numbered_bands.NAMES+reference_intact_media.NAMES):
            if (rule==RULES[36] and evidence.get("base_rule") in RULES[11:15]
                    and fields.get("volume") and fields.get("pages") and fields.get("title")
                    and evidence.get("style")=="page" and len(evidence.get("ocr_first",{}))>=2
                    and len(evidence.get("ocr_tail",{}))>=2):
                rule=RULES[88]
            elif (not rule or rule not in RULES[11:15]+(RULES[51],) or not fields.get("title")
                    or not evidence.get("rows") or len(evidence.get("ocr",{}))<2):
                continue
            if re.search(r"(?i): Number$",fields.get("source","")):
                fields["source"]+=" "+fields.pop("volume")
            if rule!=RULES[88]:
                evidence["base_rule"]=rule
                rule=RULES[69]
        if folded:=reference_wordbreaks.choose(flow,r,rule,fields,evidence):
            rule,fields,evidence=folded
        if not evidence and i in partitions:
            rule,fields,evidence=partitions[i]
        if not evidence and i in details:
            rule,fields,evidence=details[i]
        if not evidence and i in closing:
            rule,fields,evidence=closing[i]
        if not evidence and i in terminal_repairs:
            rule,fields,evidence=terminal_repairs[i]
        if not evidence and i in overflow:
            rule,fields,evidence=overflow[i]
        if not evidence and i in empty_slots:
            rule,fields,evidence=empty_slots[i]
        if not evidence and i in folio_slots:
            rule,fields,evidence=folio_slots[i]
        if not evidence and i in split_edition:
            rule,fields,evidence=split_edition[i]
        if not evidence and i in inline_books:
            rule,fields,evidence=inline_books[i]
        if not evidence and i in western_books:
            rule,fields,evidence=western_books[i]
        if i in line_runs:
            line_rule,reading,study=line_runs[i]
            # Restore a dropped title run when the prior reading found only
            # the publication. All fields of the first recovery must agree.
            extends=(evidence and line_rule=="gap_article_inside_quote" and
                     "title"not in fields and fields and set(fields)<={"source","volume","issue","pages"}and
                     all(key(reading.get(k,r.get(k)))==key(val)for k,val in fields.items()))
            if not evidence or extends:
                rule,fields,evidence=line_rule,reading,study
        if not evidence and i in intact_titles:
            rule,fields,evidence=intact_titles[i]
        if not evidence and i in intact_media:
            rule,fields,evidence=intact_media[i]
        if not evidence and i in intact_serials:
            rule,fields,evidence=intact_serials[i]
        if not evidence and i in intact_decisions:
            rule,fields,evidence=intact_decisions[i]
        if completed:=reference_date_slots.extend(flow,rows,i,rule,fields,evidence):
            rule,fields,evidence=completed
        # A repeated date may identify an annual volume or a publication year.
        # Keep the title and source boundaries without asserting an uncertain locator.
        if (str(fields.get("volume"))==str(r.get("year")) and fields.get("volume") and
                not re.search(r"(?:;|\bvol(?:ume)?\.?)\s*"+re.escape(str(fields["volume"]))+r"\b",plain(r["raw"]),re.I)):
            fields={k:v for k,v in fields.items() if k not in ("volume","issue")}
        change={k:v for k,v in fields.items() if v and r.get(k)!=v and
                (k not in ("volume","issue","pages") or key(r.get(k))!=key(v))}
        if not change:
            continue
        if rule not in RULES:
            raise ValueError("undeclared citation rule")
        if set(change)-{"title","authors","authors_raw","et_al","source","volume","issue","pages",
                       "container_title","publisher","editor","year","doi"}:
            raise ValueError("immutable reference key")
        # Never let an earlier, damaged duplicate displace an existing complete title
        # for the same article and printed page. No registry or prior alignment is read.
        signature=(r["page"],fields.get("year",r.get("year")),key(fields.get("title",r.get("title"))))
        duplicate=("title" in change or "authors" in change) and (
            (rightmost.get(signature,-1)>i and not (evidence.get("disjoint_header")and
                rule in reference_details.NAMES and evidence.get("partner_slot")==rightmost[signature]and
                not rows[rightmost[signature]].get("num")and not rows[rightmost[signature]].get("manual")and
                not rows[rightmost[signature]].get("source_review")and not rows[rightmost[signature]].get("printed_structure")and
                key(rows[rightmost[signature]].get("authors_raw"))!=key(fields.get("authors_raw"))))
            or bool(evidence.get("complete_on_record")))
        weak=((rule==RULES[35] and not fields.get("volume") and fields.get("title","").count(",")<2)
              or (rule==RULES[30] and len(key(fields["title"].rsplit(",",1)[-1]))<4))
        reason=("disabled" if rule in disabled else "protected" if locked else
                "chapter_or_book" if "title" in change and not (fields.get("pages") or r.get("pages")) and
                fields.get("editor") and fields.get("container_title") and
                key(fields["container_title"])==key(r.get("title")) else
                "source_designator" if evidence.get("source_designator")else
                "undelimited_release" if evidence.get("undelimited_release")else
                "indeterminate_single_comma" if weak else
                "existing_complete_entry" if duplicate else
                "no_unique_pdf_range" if not evidence else "insufficient_ocr" if not _print_ok(flow,evidence)
                else "printed_title_and_imprint")
        passed=reason=="printed_title_and_imprint"
        record=dict(version=VERSION,index=i,uid=r["uid"],page=r["page"],rule=rule,
                    raw=r["raw"],raw_sha256=hashlib.sha256(r["raw"].encode()).hexdigest(),
                    before={k:r.get(k)for k in change},after=change,choice="B" if passed else "A",
                    reason=reason,proof=evidence)
        audit.append(record)
        if reason=="disabled":
            continue
        mark=dict(version=VERSION,rule=rule,fields=sorted(change),page=r["page"],uid=r["uid"],
                  source="printed_boundary_and_ocr")
        if ("source"in change and not r.get("doi") and "http"not in change["source"]
                and (address:=re.search(r"https?://[^\n]+",str(r.get("source")or "")))):
            mark["access_locator"]=address[0]
        if evidence.get("mode")=="adjacent_page"or evidence.get("relocated"):
            mark["evidence_page"]=evidence["page"]
        if evidence.get("access_locator"):
            mark["access_locator"]=evidence["access_locator"]
        if evidence.get("separate_note"):
            mark["citation_note"]=evidence["separate_note"]
        for problem in ("unverified_prior_locator","unresolved_printed_page_range","as_printed_abbreviation",
                        "contradictory_pages","unprinted_numbers","printed_number","unverified_byline",
                        "subscript","inner_quote","missing_head","same_ending_records","repeat_volume","label_in_title","unlabeled_locator","preserved_source_note",
                        "second_part","old_ocr","old_edition_ocr","unpaired_marker","imprint_before_title",
                        "adjacent_work","other_work_index","range_inside_book","reference_period",
                        "same_physical_edition","old_source_is_title","translator_statement","volume_label",
                        "doi_misread_as_year","journal_designator","also_printed_doi","printed_doi_line","printed_year_suffix","partial_names",
                        "footer_values","repeated_footer","printed_locator_values","raised_ordinal",
                        "annual_volume","word_readings","same_journal_print","recovered_first_slot","suffix_fragment",
                        "publication_place","original_edition_note","contrasting_type","outer_brackets",
                        "range_inside_issue","article_number","citation_date","access_date","ditto_byline","wrapped_doi",
                        "prior_partial_issue","printed_address","missing_run","underlined_credit","repeated_dates","issn_not_pages","low_high_quote",
                        "leader_in_print","false_ordinal","partner_uid","issue_was_collection","docket","unsigned_publication","series_mark"):
            if evidence.get(problem):
                mark[problem]=evidence[problem]
        if "full_text"in evidence:
            mark.update(full_text=evidence["full_text"],last_page=evidence.get("last_page",r["page"]),
                        flow=evidence.get("style","row"))
        raw_b[i]=dict(change,printed_structure=mark)
        if passed:
            selected[i]=deepcopy(raw_b[i])
    reference_partition.keep_occurrences(rows,selected,audit)
    reference_sequence.append(omitted,rows,raw_b,selected,audit,version=VERSION,disabled=disabled,locked=locked)
    return raw_b,selected,audit


def apply(rows,patch):
    out=deepcopy(rows)
    for i,delta in sorted(patch.items()):
        if delta.get("printed_structure",{}).get("appended"):
            if i!=len(out) or i<len(rows) or not delta.get("uid") or not delta.get("raw"):
                raise ValueError("ordinal recovery cannot renumber existing positions")
            out.append(deepcopy(delta))
            continue
        if out[i].get("printed_structure"):
            raise ValueError("duplicate structural repair")
        out[i].update(deepcopy(delta))
    return out



_VAN=re.compile(
    r"(?P<num>[1-9]\d{0,2})\.\s+(?P<a>[^.;:]{3,390}?)\.\s+"
    r"(?P<t>.{7,680}[.?!])\s+(?P<s>[A-Z][A-Za-z&()'\- ]{1,78})\s+"
    r"(?P<y>"+_YEAR+r");\s*(?P<v>\d{1,4})(?:\((?P<i>\d{1,3})\))?\s*:\s*"
    r"(?P<p>"+_P+r"(?:\.e\d{1,3})?)\.?")
_SUR=re.compile(r"(?:[^\W\d_][^\W\d_’'\-]*(?:[’'\-][^\W\d_]+)* ){1,5}[A-ZÀ-ÖØ-Þ]{1,5}(?: 2nd| 3rd| Jr| Sr)?")


def _numbered(row,raw):
    if (row["style"]!="numbered" or row.get("source")or row.get("volume")
            or row.get("issue")or not row.get("authors_raw")):
        return
    text=re.sub(r"(?i)\s+(?:\|?\s*(?:PUBMED|CROSSREF)[\s|]*)+(?:www\.kci\.go\.kr\s*)?(?:https?://\S+)?$","",raw)
    match=_VAN.fullmatch(text)
    if not match or row.get("num") and str(row["num"])!=match["num"]:
        return
    t,s=match["t"].rstrip("."),match["s"]
    author=match["a"]
    if not title_ok(t) or not _journal(s) or re.search(r"\d{4}\s*;|^In:|\.\s+[a-zA-Z]+\s+[A-Z]{1,4},",t):
        return
    if any(x in t for x in ("<sub>","^{","*","@","In: ")):
        return
    names=[z.strip()for z in author.split(",")]
    et=names[-1].casefold()=="et al"
    if et:
        names.pop()
    if not names or not all(_SUR.fullmatch(x)for x in names):
        return
    if row.get("et_al") and not et:
        return
    old=key(row.get("title"))
    year=row.get("year")
    if year and year!=match["y"] and year not in t:
        return
    if row.get("pages") and key(row["pages"])!=key(match["p"])and key(row["pages"])not in key(t):
        return
    if key(row["authors_raw"]).startswith(key(match["num"]+names[0])) and len(names)>1:
        rule=RULES[9]
    elif old and old.startswith(key(match["v"]+match["p"])):
        rule=RULES[8]
    elif (key(s)in old or key(names[0])in key(row["authors_raw"]) or not old):
        rule=RULES[10]
    else:
        return
    fields=dict(title=t,source=s,volume=match["v"],pages=match["p"],
                authors_raw=author+("."if et else ""),authors=names,year=match["y"])
    if et:
        fields["et_al"]=True
    if match["i"]:
        fields["issue"]=match["i"]
    return rule,fields,text


def _author_serial(row,body,raw):
    z=_imprint(body,True)
    if not z:
        return
    lead,fields,sep=z
    q=_boundary(lead)
    if not q:
        return
    t,s,style=q
    if (re.search(r"(?i)\b(?:eds?|editions?)\b[.)]|[.] In\b|[.] \(\d{4}\)",t)
            or not title_ok(t) or _BAD_TITLE.search(s)
            or re.search(r"(?i)(?:\s(?:and|of|for|the|in|to)|[;:])$",s)):
        return
    a,b=key(row.get("title")),key(t)
    if not a:
        return
    oldsrc=key(row.get("source"))
    oldvol=key(row.get("volume"))
    oldissue=key(row.get("issue"))
    oldpages=key(row.get("pages"))
    if (oldvol and oldvol!=key(fields.get("volume")) or
            oldissue and oldissue!=key(fields.get("issue")) or
            oldpages and oldpages!=key(fields.get("pages"))):
        return
    short=len(b)>=len(a)+2 and a in b
    overshoot=len(a)>len(b) and a.startswith(b)and key(s)in a[len(b):]
    if not (short or overshoot or a==b):
        return
    if (short and (re.search(r"^([“「『\"])[^”」』\"]+[”」』\"]\.?\s+[\w가-힣]",t) or
                   re.search(r"[,，]\s*[가-힣]{1,4}\.\s*[가-힣]{1,4}$",t))):
        return
    if re.fullmatch(r"(?i)January|February|March|April|May|June|July|August|September|October|November|December",s):
        return
    if oldsrc and oldsrc not in key(body) and oldsrc not in key(s):
        return
    if oldsrc==key(s) and not short and not overshoot and all(row.get(k)for k in fields):
        return
    if a==b and not row.get("source")and len(s)<3:
        return
    if not fields.get("pages")and (not short or not fields.get("issue")):
        return
    if overshoot and not row.get("source")and sep==":":
        rule=RULES[11]
    elif short and (a==key(t.split(",")[0]) or a==key(t.split("，")[0])):
        rule=RULES[12]
    elif short and (row.get("grammar")in ("quoted","ambiguous_quote","remnant_quote") or
                       any(a==key(k)for k in re.findall(r"[<“‘「『\"]([^>”’」』\"]+)[>”’」』\"]",t))):
        rule=RULES[13]
    elif overshoot:
        rule=RULES[14]
    elif a==b and oldsrc and oldsrc!=key(s) and key(s) in oldsrc:
        residual=oldsrc.replace(key(s),"",1)
        if not any(not row.get(k) for k in fields) or not re.fullmatch(r"(?i)(?:vol|no|p{1,2}|\d|권|제|호|집)+",residual):
            return
        rule=RULES[15]
    elif a==b and (not oldsrc or key(s)==oldsrc) and fields.get("pages") and (
            not oldvol or not oldpages or fields.get("issue")and not oldissue):
        rule=RULES[16]
    else:
        return
    if (sep=="dot" and re.search(r"(?:신문|일보|뉴스|Times|Daily)$",s)
            and 1<=int(fields["volume"])<=12 and 1<=int(fields["issue"])<=31):
        fields={"pages":fields["pages"],"source":s+", "+fields["volume"]+"."+fields["issue"]}
        oldsrc=key(s)
        rule=RULES[53]
    elif sep=="dot":
        rule=RULES[50]
    elif style=="abbreviation":
        rule=RULES[51]
    elif "\x03" in lead and re.search(r"-[^\x03]+\x03$",lead):
        rule=RULES[52]
    if a!=b:
        fields["title"]=t
    if oldsrc!=key(s):
        fields["source"]=s
    if row.get("container_title")and key(row["container_title"])==oldsrc and oldsrc!=key(s):
        fields["container_title"]=s
    return rule,fields,raw


def _partial(row,text,raw):
    old=key(row.get("title"))
    if not old or row.get("pages")or row.get("volume") or row.get("issue"):
        return
    if not (","in text or "「"in text or "“" in text):
        return
    target=_grade(text)
    rule=RULES[17]
    if not target:
        target=_book(text)
        rule=RULES[18]
    if not target:
        m=re.fullmatch(r"(.+?)\.\s+(Retrieved .{3,80}?from https?://.+)",text,re.I)
        if not m:
            return
        target=m.groups()
        rule=RULES[19]
    t,s=target
    if (not title_ok(t) or old not in key(t) or len(key(t))<len(old)+3
            or not (old==key(t.split(",")[0])or row.get("grammar")in ("quoted","remnant_quote"))
            or re.search(r"\.\s+(?:In|[A-Z]\.)\s|[(]Eds|[「“].*[」”]\s*,?\s*[『《]|[{}]",t)
            or re.search(r"[.]\s+[A-Z][A-Za-z]{2,}\s",t) or not _balanced(s)):
        return
    if rule==RULES[19]:
        m=re.fullmatch(r"(.+?)\.\s+([A-Z][A-Za-z0-9&' ]{2,38})",t)
        if m:
            t=m[1];s=m[2]+". "+s
        if re.search(r"\.\s+",t):
            return
    if rule==RULES[18]:
        if re.search(r"\([가-힣]{1,3}판\)$",t):
            return
        if re.search(r"(?i)(?:\bSt|\bvol|\bpt|\bdr|\bmr|\bet al)$",t):
            return
        if (old!=key(t.split(",")[0]) or re.search(
                r"(?i)\b(?:eds?|editions?|volume|vol|trans|revision|version|inc)\b|[가-힣]역\)?$| 역[).]?$|보고서|번역|연구총서|신문|위탁연구|보도자료|�|[.?]\s|[」』”〉>]\s*[,，]|[,.]\s*[\"“].*\bin\b|‘|(?:19|20)\d{2}[.]\s*\d+",t)
                or t.count("<")!=t.count(">") or t.startswith(("“",'"',"「","『","〈")) and not
                t.endswith(("”",'"',"」","』","〉"))):
            return
    v=dict(title=t,source=s)
    if row.get("container_title") and key(row["container_title"])==key(row.get("source")):
        v["container_title"]=s
    return rule,v,raw


def _inner(row):
    text=plain(row["raw"])
    if not 22<=len(text)<=1600:
        return
    if got:=_numbered(row,text):
        return got
    if not row.get("year")or not row.get("title")or not row.get("authors_raw"):
        return
    body=_body(row,text)
    if body and not re.search(r"\b(?:PUBMED|CROSSREF)\b|\d+\s*\.\s*\w+\s*,\s*\w+.*\("+_YEAR+r"\)\.",body):
        return _author_serial(row,body,text) or _partial(row,body,text)



def _slice(rows,left,right):
    """Project exact alphanumeric boundary offsets to a range of printed glyphs."""
    text=" ".join(plain(t["text"])for t in rows)
    offsets=[i for i,c in enumerate(text) for _ in key(c) if c.isalnum()]
    if len(offsets)!=len(key(text)) or left<0 or right<0 or left+right>=len(offsets):
        return
    return text[offsets[left]:offsets[len(offsets)-right-1]+1]


def _inside_witness(flow,row,rule,changes,text):
    """No full raw match. Prove each changed part over its own closed span.

    The byline and URL stay unchanged even when their OCR disagrees. A continuation
    in the journal position requires one uniquely bounded physical segment *and*
    a saved OCR reading containing the extended journal, volume and pages.
    """
    if "authors" in changes or "authors_raw" in changes or rule in RULES[17:21]:
        return
    revised=dict(row,**changes)
    title,source,volume,issue,pages=[key(revised.get(f)) for f in (
        "title","source","volume","issue","pages")]
    tok=volume+issue+pages
    if (not source or not volume or not pages or len(title)<7 or
            not (title+source+tok) in key(text)):
        return
    n=row["page"]
    if len(title+source+tok)>=23:
        core=flow.witness(n,title+source+tok)
        if core and core["ocr"]:
            return RULES[22],changes,dict(core,base_rule=rule,range="title_to_pages")
    if (where:=flow.locate(n,title)) and len(tok)>=4:
        c,first,end,_,_=where
        rows,stream,offset=flow.column(n,c)
        start=stream.index(title)+len(title)
        at=stream.find(tok,start)
        here=stream[start:at]
        if (at>start and len(here)<=110 and len(here)>=len(source)+2 and
                (here.startswith(source)or here.endswith(source)) and
                (proof:=flow.witness(n,title+here+tok)) and proof.get("mode")=="rows"):
            parts=proof["rows"]
            full=_slice(parts,proof["left"]+len(title),proof["right"]+len(tok))
            if full:
                full=re.sub(r"(?<=[a-z])- (?=[a-z])","-",full)
            if (full and key(full)==here and _journal(full)and not re.search(
                    r"\d{4}|\b(?:Article|Issue|Series|Vol|No)\.?$|\.\s|[<>{}\[\]\"]",full,re.I)
                    and not full.endswith((" of"," and"," for"," in")) and
                    all(abs(r["size"]-rows[end]["size"])<1.15 for r in parts)):
                if not proof["ocr"]:
                    proof["ocr"]=flow.ocr(n,here+tok)
                if proof["ocr"]:
                    patch=dict(changes,source=full)
                    if "container_title" in patch:
                        patch["container_title"]=full
                    return RULES[21],patch,dict(proof,base_rule=rule,range="physical_source",recovered=full)
    if (not ("title" in changes or "container_title" in changes) and len(source+tok)>=16
            and rule in RULES[15:17]+(RULES[50],) and
            (end:=flow.witness(n,source+tok)) and end["ocr"] and
            key(row.get("source")).startswith(source)):
        return RULES[23],changes,dict(end,base_rule=rule,range="source_to_pages")



def _heal_wrap(body,rows):
    """Rejoin an alphabetic word only if it also appears unbroken within the credit."""
    for prev,nxt in zip(rows,rows[1:]):
        end=re.search(r"\b([a-zA-Z]{2,})$",prev["text"])
        start=re.match(r"^([a-z]{2,})\b",nxt["text"])
        if end and start:
            joined=end[1]+start[1]
            if re.search(r"\b"+re.escape(joined)+r"\b",body):
                body=body.replace(end[1]+" "+start[1],joined)
    return body


def _enclosed(text):
    if not text:
        return
    end=dict(zip("“「『〈《<\"", "”」』〉》>\"")).get(text[0])
    if not end:
        return
    depth=1
    for i,ch in enumerate(text[1:],1):
        if ch==end:
            depth-=1
        elif ch==text[0]:
            depth+=1
        if depth==0:
            return text[1:i].strip(" .,"),text[i+1:].lstrip(" .,")
    return


def _sure_title(row,t):
    old=key(row.get("title"))
    return bool(old and len(old)>=2 and old in key(t) and len(key(t))>=len(old)+2 and title_ok(t)
                and not re.search(r"\ufffd|\b(?:PUBMED|CROSSREF)\b|^\s*\d+[)\]]|.{2}\.\s*[^.]{2,30}\s+\(\d{4}\)\.",t))


def _marked_entry(row):
    raw=plain(row["raw"])
    if len(raw)>1200 or not row.get("title"):
        return
    heading=raw.strip()
    if match:=re.fullmatch(r"([^\d「『《〈“<>]{2,140}?)[,.]?\s*[\s(,]("+_YEAR+r")[a-z]?(?:[.,]|\)[.,]?)\s*([“「『《〈\"<].+)",heading):
        names,year,body=match.groups()
        if row.get("authors_raw") and key(row["authors_raw"])!=key(names):
            return
        dated=True
    elif match:=re.fullmatch(r"([^「『《〈“<>\d]{2,70}?),\s*([“「『《〈\"<].+)",heading):
        names,body=match.groups()
        dated=False
        year=row.get("year")
        if not year or not re.search(str(year)+r"(?:[.)년]|$)",body)or key(row.get("authors_raw"))!=key(names):
            return
    elif heading.startswith(("〈","「")) and "https://"in heading:
        mark=_enclosed(heading)
        if (mark and _sure_title(row,mark[0])and mark[1].startswith("https://") and
                re.search("(?i)news|뉴스|신문|일자|일\\.",mark[1])):
            return RULES[33],dict(title=mark[0]),raw
        return
    else:
        return
    pair=_enclosed(body)
    if not pair:
        return
    t,tail=pair
    if not _sure_title(row,t) or not tail or re.search(r"[“「『].+?[”」』].*[“「『]",tail):
        return
    source=_enclosed(tail)
    patch=dict(title=t)
    if source:
        name,imprint=source
        if not _journal(name) or not _balanced(imprint) or re.search(
                r"(?:[「『“」』”]|\b"+_YEAR+r"\.\s+[A-Z][a-z]+,\s+[A-Z]|[가-힣]{2,5}\.\s*\d{4}\.)",imprint):
            return
        if dated and imprint and not re.match(
                r"(?i)^(?:\d|[第제권집]|[([]|통권|Vol\.|No\.|pp?\.|https?://|[가-힣]{1,3}호)",imprint):
            return
        if not dated and str(year)not in imprint:
            return
        if row.get("source")and key(name) not in key(row["source"]) and key(row["source"]) not in key(body):
            return
        if row.get("source") and key(row["source"])==key(name):
            pass
        else:
            patch["source"]=tail.rstrip(".")
        rule=RULES[24] if re.search(r"[『「“〈<]",t) else RULES[25]
        if dated and str(row.get("year"))!=year:
            if (row.get("year") and re.search(r"\("+re.escape(str(row["year"]))+r"[.]\d+\s*[~–-]\s*"+_YEAR,t)
                    and names and key(names)==key(row.get("authors_raw"))):
                return RULES[79],dict(patch,year=year),raw
            if not row.get("year") or not re.search(r"[-~–]\s*"+str(row["year"]),t):
                return
            if not any(x in names for x in ("·","·","・",","," ")):
                return
            patch["year"]=year
            rule=RULES[26]
        if row.get("container_title")and key(row["container_title"])in key(body)and key(row["container_title"])!=key(name):
            patch["container_title"]=name
        return rule,patch,raw
    if (not dated and "『"in t and "』"in t and re.fullmatch(
            r"[^:]{2,16}:\s*.{2,60},\s*"+_YEAR+r"\.?",tail)):
        return RULES[24],dict(title=t,source=tail.rstrip(".")),raw
    if (dated and key(year)==key(row.get("year")) and key(tail) and
            re.fullmatch(r"(?:[A-Z][a-zA-Z0-9&., -]{2,60}[,.: ]+)(?:Vol\.\s*\d+(?:,\s*No\.\s*\d+)?|\d+\(\d+\))[,:]\s*"+_P+r"\.?",tail)):
        return RULES[25],dict(title=t,source=tail.rstrip(".")),raw


def _more_fields(row):
    raw=plain(row["raw"])
    if not row.get("year")or not row.get("title")or len(raw)>1200:
        return
    text=_body(row,raw)
    if not text or re.search(r"(?i)(?:\bdoi:|\bIn\s+[A-Z][.]|\(eds?\.\)|\btrans\.|[{}]|\ufffd)",text):
        return
    matches=[]
    old=key(row["title"])
    def clipped(t):
        if not _sure_title(row,t):
            return False
        b=key(t)
        if (t.startswith(("「","“","『",'"'))and (u:=_enclosed(t)) and u[1] and
                (key(u[0])==old or not u[0].endswith("?"))):
            return False
        if old in [key(t[:m.start()])for m in re.finditer(r"[,，]",t)]:
            return True
        if t.startswith(("「","『","“",'"'))and re.search(r"^.+?[」』”\"].\s+[A-Z]",t):
            return False
        return bool(re.search(r"[“‘「『〈<\"]",t) and (old in b))
    m=re.fullmatch(r"(.{5,450}?)[,.]\s*([<『〈《「][^>〉』》」]{2,105}[>〉』》」])\s*,?\s*(.+?)\.?",text)
    if (m and clipped(m[1])and not re.search(r"[「『〈<].+?[」』〉>]\s*,?\s*[가-힣]{2,5}\s*편",m[1])
            and re.fullmatch(r"(?:통권\s*)?(?:제?\s*\d{1,4}\s*(?:[권집호]|년)?)(?:\s*(?:제?\d{1,3}호|\(\d{1,3}\)))?(?:\s*[,:]\s*(?:pp?\.\s*)?"+_P+r")?",m[3])):
        title=m[1].strip()
        if title.startswith(("「","“","『")):
            return
        return RULES[27],dict(title=title,source=m[2]+", "+m[3]),raw
    m=re.fullmatch(r"(<[^<>]{5,210}>)[.,]\s+([^<>!?]{2,75})\.?",text)
    if m and _sure_title(row,m[1]) and (":"in m[2] or re.search("연구원|출판사",m[2])):
        return RULES[28],dict(title=m[1],source=m[2]),raw
    m=re.fullmatch(r"(.{8,370}?)[.]\s*((?:미간행\s*)?(?:박사|석사)\s*학위\s*(?:청구\s*)?논문[.,]\s*[^<>{}|]{2,82}?(?:대학원|학교)(?:[.,]\s*[가-힣]{2,5})?)\.?",text)
    if not m:
        m=re.fullmatch(r"(.{8,370}?)\s+([가-힣]{2,14}대학교\s+(?:석사|박사)학위논문)\.?",text)
    if not m:
        m=re.fullmatch(r"(.{8,370}?)[.]\s*([^가-힣.,]{0,2}[가-힣]{2,18}대학교[^.,]{0,28}(?:석사|박사)\s*학위\s*(?:청구\s*)?논문)\.?",text)
    if m and clipped(m[1]) and not re.search(r"(?:대학원|대학교)$|^(?:석사|박사)|\.\s+[가-힣]{2,6}\s",m[1]):
        return RULES[29],dict(title=m[1].rstrip("."),source=m[2]),raw
    m=re.fullmatch(r"(.+?),\s*([^,\d]{1,30}\s*\d{1,2}월\s*\d{1,2}일|\d{1,2}월\s*\d{1,2}일,\s*[^.]{2,35})\.?",text)
    if m and clipped(m[1])and m[1].count(",")in (1,2) and not m[1].startswith(("「","『","“")):
        title,source=m[1],m[2]
        if re.match(r"\d+월.+,\s*보도자료",source) and title.count(",")>=2:
            last=title.rsplit(",",1)[1].strip()
            if len(last)<17 and not re.search(r"[\s.’]",last):
                title=title.rsplit(",",1)[0]
                source=last+", "+source
        return RULES[30],dict(title=title,source=source),raw
    z=_imprint(text)
    if z:
        lead,fields,sep=z
        m=re.fullmatch(r"(.+),\s*([가-힣一-鿿ぁ-ヺ·・ ]{2,28})",lead)
        if (m and clipped(m[1])and not re.search(r"\.\s*|[「」『』]",m[1])and
                re.search(r"(?:학회지|연구|紀要|저널|학회보|신문|잡지|技術|저널|사회|논문집|서관)$",m[2])
                and len(m[1])>10 and fields.get("pages")):
            if not any(row.get(k)and key(row[k])!=key(x)for k,x in fields.items()):
                title,source=m[1],m[2]
                if k:=re.fullmatch(r"(.+?중심으로)\s+(.{2,26})",source):
                    title+=", "+k[1]
                    source=k[2]
                elif re.search("에서|중심|대한 |[가-힣][을를] ",source):
                    return
                return RULES[31],dict(title=title,source=source,**fields),raw
    m=re.fullmatch(r"([^\n]{7,350}?)\.\s+([^.;:]+?(?:Press|Publications|Books Ltd|출판사|연구소|센터|연구원))(?:,\s*("+_P+r"))?\.?",text)
    if (m and clipped(m[1]) and not re.search(r"(?i)\b(?:trans|ed|vol|edition|volume)\b|[.]\s|[「」『』]|, [A-Z][a-z]{1,9} [A-Z]\.",m[1])
            and not row.get("volume")and not row.get("issue") and
            not re.search(r"(?i)\b(?:univ|ed|trans)$|[,]\s*[^,:]{2,22}:\s*Univ$",m[1])):
        return RULES[32],dict(title=m[1],source=m[2],**({"pages":m[3]}if m[3]else{})),raw
    m=re.fullmatch(r"(.{5,260}?)\.\s+\*([^*]{3,92})\*\s*,?\s*(?:Vol\.?\s*(\d+),?\s*No\.?\s*(\d+)|(\d+)\((\d+)\),\s*("+_P+r"))\.?",raw,re.I)
    if m and (article:=_body(row,m[1])) and clipped(article) and _journal(m[2]):
        return RULES[34],dict(title=article,source=m[2],volume=m[3]or m[5],issue=m[4]or m[6],
                              **({"pages":m[7]}if m[7]else{})),raw
    m=re.fullmatch(r"(.{7,330}?)\.\s+([A-Z][^.:;!?]{2,85}?)\s*,?\s*(?:([1-9]\d{0,2})\s+|, )([a-zA-Z]?\d{1,5}[-–]\d{1,5})\.?",text)
    if m and clipped(m[1])and _journal(m[2])and not re.search(r"\.\s|[」』”]\s+[A-Z]",m[1]):
        journal=m[2].strip()
        parts=re.fullmatch(r"(.+?),\s*(\d{1,3})(\(\d+\))?",journal)
        if parts:
            return RULES[35],dict(title=m[1],source=parts[1],volume=parts[2],pages=m[4],
                                  **({"issue":parts[3][1:-1]} if parts[3] else {})),raw
        return RULES[35],dict(title=m[1],source=journal,pages=m[4],**({"volume":m[3]}if m[3]else{})),raw



def _closed_run(original,printed):
    """Exact shared edges and a single intervening damage site. Never a report matcher."""
    if original==printed:
        return "", ""
    lead=0
    for x,y in zip(original,printed):
        if x!=y:
            break
        lead+=1
    tail=0
    while (tail+lead<min(len(original),len(printed))
           and original[-tail-1]==printed[-tail-1]):
        tail+=1
    if (lead+tail<max(5,min(len(original),len(printed))*.75) or
            (min(lead,tail)<2 and min(len(original),len(printed))<8)):
        return
    return original[lead:len(original)-tail],printed[lead:len(printed)-tail]


def _read_panel(flow,row,base,fields,text):
    if base not in RULES[11:17]+RULES[50:53]+(RULES[35],RULES[67]):
        return
    changed=dict(row,**fields)
    pages=changed.get("pages")
    if not pages or not changed.get("volume") and base not in (RULES[35],RULES[67]):
        return
    n=row["page"]
    for head,tail,proof in flow.serial_panels(n,text,pages):
        raw=_joined(head[0]["text"],head[1:]+tail)
        b=_body(row,raw)
        if not b:
            continue
        z=_imprint(b)
        if not z or any(key(changed.get(k))!=key(z[1].get(k)) for k in ("volume","issue","pages")
                        if base not in (RULES[35],RULES[67]) or changed.get(k)):
            continue
        q=_boundary(z[0])
        if not q:
            continue
        title,source,kind=q
        if (not title_ok(title) or not _journal(source) or
                re.search(r"(?i)\b(?:eds?|vol|editions?|press|etc|vs)$|\. In\b|\ufffd",title)
                or re.search(r"(?i)\b(?:of|a|to|the|in|for|and)$",source)):
            continue
        a,b=key(changed.get("title")),key(changed.get("source"))
        t,s=key(title),key(source)
        if not a or not b or len(a)<7 or len(b)<2:
            continue
        patch=dict(fields)
        if tail:
            fst=flow.ocr(n,key("".join(v["text"]for v in head)))
            snd=flow.ocr(proof["last_page"],key("".join(v["text"]for v in tail)))
            if not fst or not snd:
                continue
            proof.update(ocr_first=fst,ocr_tail=snd)
            support=min(len(fst),len(snd))
        else:
            proof["ocr"]=flow.ocr(n,t+s)
            proof["imprint"]=flow.ocr(n,s+key(z[1]["volume"])+key(z[1].get("issue"))+key(pages))
            proof["pages_ocr"]=flow.ocr(n,key(head[-1]["text"]))
            support=len(proof["ocr"])
            if not support or not (proof["imprint"] or proof["pages_ocr"]):
                continue
        if (base in (RULES[35],RULES[67]) and "title"in fields and a==t and support>=2
                and not row.get("volume") and not row.get("issue") and z[1].get("volume")
                and len(b)>=8 and len(a)>=18 and (s.startswith(b) or b==s+key(z[1].get("issue")))
                and not re.search(r"\d",s) and z[1].get("pages")):
            rule=RULES[87]
            patch.update(z[1],source=source)
        elif (base not in (RULES[35],RULES[67]) and support>=2 and a==t and len(a)>=9 and
                "source" in fields and len(s)>=6 and len(b)>=6 and (gap:=_closed_run(b,s)) and
                len(gap[0]) in (1,2) and len(gap[1]) in (1,2) and gap[0]!=gap[1]
                and not re.search(r"\d",gap[0]+gap[1])):
            rule=RULES[82]
            patch.update(source=source)
            if "container_title" in patch or key(row.get("container_title"))==b:
                patch["container_title"]=source
        elif base in (RULES[35],RULES[67]):
            continue
        elif a==t and b==s:
            rule=RULES[37]
        elif a==t and (b in s or _closed_run(b,s)) and len(s)>len(b):
            if (b not in s and (support<2 or _closed_run(b,s)[0])
                    or re.search(r"(?i)(?:\d{2,}|^editorial\b|\b(?:Issue|Bulletin|Article number)$)",source)):
                continue
            rule=RULES[38]
            patch["source"]=source
            if "container_title" in patch or key(row.get("container_title"))==b:
                patch["container_title"]=source
        elif b==s and "title"in patch and (gap:=_closed_run(a,t)) and not gap[0]:
            if (support<2 or len(gap[1])>18 or
                    a.endswith(gap[1]) and t.endswith(gap[1]+gap[1])):
                continue
            rule=RULES[39]
            patch["title"]=title
        elif (support>=2 and b==s and "title"in patch and (gap:=_closed_run(a,t))
                and len(gap[1]) in (1,2,3) and len(gap[0]) in (1,2)
                and len(t)>=18 and len(a)>=18 and _balanced(title)
                and not re.search(r"\d",gap[0]+gap[1])):
            rule=RULES[40]
            patch["title"]=title
        else:
            continue
        proof.update(full_text=raw,base_rule=base,attestation="year_to_locator",
                     boundary=kind,printed_title=title,printed_source=source)
        return rule,patch,proof
