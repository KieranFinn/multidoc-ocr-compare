"""Identify a journal wrongly placed in the title column.

A title must have an opening boundary after a byline and date, and a closing
boundary before the *same* marked serial and its printed bibliographic tail.
"""
import re
from printed.reference_pages import plain, key

NAMES=("italic_source_in_heading","italic_source_with_volume","quoted_pair_before_locator",
       "journal_mark_after_sentence","marked_issue_then_society","reversed_marked_pages",
       "missing_title_before_named_volume","punctuation_before_closed_title")
_EXTRA=re.compile(r"(?i)\s*(?:https?\s*:\s*//|doi\s*:?\s*10\.\d{4}|www\.|검색일\s*[:：])")
_MULTI=re.compile(r"(?i)(?:\b(?:ed|eds|edition|vol|pp|no|et al)\.\s+|\b(?:https?|retrieved|doi|available)\b"
                  r"|[.|]\s+[A-Z][a-z-]{1,23},\s*[A-Z][.]|[|{}\x00-\x08\ufffd]|"
                  r"(?:\bin\b\s+[A-Z]\.|\(eds?\.\))|(?<!\w)(?:18|19|20)\d\d[)]\s*[.,])")
_MARKERS=(("「","」"),("『","』"),("“","”"),("《","》"),("〈","〉"),('"','"'),("‘","’"),("'","'"))
_LETTER=r"[A-Za-z가-힣一-龥]"
_CRED=re.compile(r"^([가-힣]{2,5}(?:\s*[·,]\s*[가-힣]{2,5}){0,5})\.?\s*\(?(?:18|19|20)[0-9]{2}\)?\s*[.,]")


def _heading(s):
    from printed.complete_references import title_ok
    text=s.strip(" *,.")
    for a,b in _MARKERS:
        if text.startswith(a)and text.endswith(b):
            text=text[1:-1].strip(" ,.")
            break
    if not (5<=len(key(text))<=365 and not _MULTI.search(text) and title_ok(text)):
        return
    if (text.count('"')%2 or text.count("<")!=text.count(">") or
            text.count("‘")>text.count("’") or re.search(r"[,;]\s*(?i:in)\s+[A-Z]",text)):
        return
    return text


def _different(row,title,source,extra):
    if not title or not source or key(title)==key(source):return
    a,b=key(title),key(source)
    if not (a+b in key(row["raw"]) and a and b and a.count(b)<=1):
        return
    if any(row.get(k) and key(row[k])!=key(v) for k,v in extra.items() if k in ("volume","issue","pages")):
        return
    if extra.get("volume") and extra.get("volume")==row.get("year"):return
    return True


def _emit(row,i,title,src,raw,extra):
    from printed.reference_interior import _changes
    if not _different(row,title,src,extra):return
    if not row.get("authors_raw") and not row.get("authors") and (m:=_CRED.match(raw)):
        extra=dict(extra,authors_raw=m[1],authors=re.split(r"\s*[·,]\s*",m[1]))
    return NAMES[i],_changes(row,title,src,**extra),raw


def _serial(row,raw,b,old):
    from printed.complete_references import _imprint,_journal,_P
    trimmed=_EXTRA.split(b)[0].strip(" ,")
    revised=re.sub(r"(?<=\d),\s*(?=\(\d+(?:[-–]\d+)?\))"," ",trimmed)
    revised=re.sub(r"(?<=\d),?\s*쪽(?:[.,]\s*[가-힣 ]{2,45}(?:학회|연구소))?[.]?$","",revised)
    revised=re.sub(r"(집|권)\s*(?:제)?(\d+)\s*호[,.]?\s*(?:pp?\.\s*)?",r"\1 제\2호, ",revised)
    revised=re.sub(r"(?<=[호집권])\s*[,.:]\s*(?:pp?\.\s*)?",", ",revised)
    m=_imprint(revised)
    if not m or "pages" not in m[1] or not m[1].get("volume"):return
    lead,extra,_=m
    vol=extra['volume']
    # When the volume is part of an italic run, both fields may have been copied as the title.
    for marker,close in (("*","*"),("「","」"),("『","』"),("〈","〉"),("《","》"),("“","”")):
        if marker=="*" and row.get("grammar")!="italic":continue
        if marker!="*"and not lead.endswith(close):continue
        if marker=="*":
            parts=re.findall(r"\*+([^*]+?)\*+",raw)
            parts=[q for q in parts if key(q)==old]
            if len(parts)!=1:continue
            s=plain(parts[0]).strip(" ,.")
            if key(s) and old.endswith(vol) and re.search(r"[, ]"+re.escape(vol)+r"$",s):
                s=re.sub(r"[, ]+"+re.escape(vol)+r"$","",s).strip(" ,.")
            if not lead.rstrip(" .").endswith(s):continue
            before=lead.rstrip(" .")[:-len(s)].rstrip()
            journal=_journal(s)
            if not journal or not before or before[-1] not in ".,“”’‘’!?:\"'」』":continue
            if before.endswith(":"):continue
            if before.endswith(",") and not before.rstrip(", ")[-1:].endswith(("”",'"',"」","』","’","'")):
                # A journal can follow a comma only when it is independently marked
                # and there is no intervening edition or publisher phrase.
                if not re.search(r"[가-힣]|(?i:\b(?:journal|studies|review|quarterly|bulletin|proceedings)\b)",s):continue
            kind=1 if old!=key(journal) else 0
        else:
            start=lead.rfind(marker)
            if start<=0:continue
            journal=_journal(lead[start:])
            if not journal or key(journal)!=old:continue
            before=lead[:start].strip()
            if not before or before[-1] not in ".,!?”'\"’」』〉》":continue
            kind=2 if before[0]in '“「『〈《"‘' else 3
            if "쪽" in trimmed and "쪽" not in revised:kind=4
            if re.search(r"제\d+(?:권|집)\s*(?:제)?\d+호",trimmed)and re.search(r"\bpp?[.]",trimmed):kind=5
        title=_heading(before)
        if not title or not journal or old not in (key(journal),key(journal+vol)):continue
        if (not key(b).startswith(key(title+journal)) or key(b).count(key(title+journal))!=1
                or key(raw).count(key(title+journal))!=1
                or re.search(r"(?i)(?:\b(?:In|edited by)\s*\w.{0,8}$|[.,]\s*[A-Z]\.)",title)):continue
        if (result:=_emit(row,kind,title,journal,raw,extra)):return result


def _unreadable(row,b,raw):
    from printed.complete_references import _journal
    # A missing heading can also be a single OCR formatting tag followed by its closer.
    if (q:=re.fullmatch(r"「([^「」]+)」\s*[,.:]?\s*[-‐]([가-힣· ]{2,39})\x03\s*,?\s*제(\d+)권\s*"
                         r"제(\d+)호\s*,?\s*(?:pp?\.\s*)?(\d+\s*[-–]\s*\d+)\.?",b)):
        return _emit(row,7,_heading(q[1]),_journal(q[2]),raw,dict(volume=q[3],issue=q[4],pages=q[5]))
    m=re.fullmatch(r"(.{9,260}),\s*([A-Z][A-Za-z &,-]{5,69}),\s*(?i:Vol\.)\s*(\d+),\s*(?i:No\.)\s*"
                   r"(\d+),\s*(?i:pp?\.)\s*(\d+\s*[-–]\s*\d+)\.?",b)
    if (m and re.search(r"(?i)\b(?:Journal|Review|Quarterly|Bulletin)\b",m[2])
            and row.get("pages") and row.get("volume") and row.get("issue")
            and key(row.get('source'))in map(key,m[1].split(','))):
        return _emit(row,6,_heading(m[1]),_journal(m[2]),raw,dict(volume=m[3],issue=m[4],pages=m[5]))


def recover(row):
    from printed.complete_references import _body
    t=row.get("title")
    if (row.get("grammar")not in ("italic","quoted","ambiguous_quote","noquote")or
            not re.fullmatch(r"(?:18|19|20)\d\d",str(row.get("year")or"")) or len(row['raw'])>950):
        return
    old=key(t)
    if old and (len(old)<2 or row.get('grammar')=='noquote'):return
    raw=plain(row['raw'])
    b=_body(row,raw)
    if not b:return
    if not old:return _unreadable(row,b,raw)
    if old not in key(b) or len(key(b))<len(old)+8 or len(re.findall(r"\((?:19|20)\d{2}\)",b))>1:return
    return _serial(row,raw,b,old)

