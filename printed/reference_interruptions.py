"""Rebuild missing print runs from a complete hanging-indented citation.

A single deletion between two fixed anchors is a diagnostic for rereading the
physical rows, never a basis for accepting the words themselves. The original
characters on either side, both row boundaries and an OCR witness are mandatory.
"""
import re
from printed.reference_pages import plain,key
from printed.reference_reprint import _clean_run

NAMES=("omitted_italic_journal","omitted_volume_run","omitted_title_run",
       "omitted_article_and_journal","missing_before_publication_place",
       "missing_before_imprint_name","report_before_institution","punctuated_issue_run")
_UNSAFE=re.compile(r"(?i)[|\x00-\x08\ufffd]|\b(?:pubmed|doi|retrieved|available|editions?|vol|pp|eds)\b"
                   r"|[.]\s+(?:In|Trans|in)\b|\(?(?:19|20)\d\d\)\s*[.,]|[.]\s+[A-Z][a-z]+,\s*[A-Z]\.")
_PLACE=r"(?:St\.\s+)?[A-ZÀ-Ž][A-Za-zÀ-žÖöÜü ’.&-]{1,27}(?:[,\.]\s*[A-Z][A-Za-z-]{1,13}\.?)?"
_PUB=r"[A-ZÀ-Ž][A-Za-zÀ-ž&.,’'/ -]{2,89}"


def _closed(rows):
    """Only the first line of an entry may be flush with the left margin."""
    if len(rows)<2 or len(rows)>9:return False
    h=rows[0];s=h["size"]
    if not 4<s<17 or rows[1]["box"][0]-h["box"][0]<.6*s:return False
    if any(abs(t["size"]-s)>1.15 or abs(t["box"][0]-rows[1]["box"][0])>1.3*s or
           not .65*s<t["baseline"]-p["baseline"]<3.15*s
           for p,t in zip(rows,rows[1:])):return False
    return True


def _serial(row,b):
    from printed.complete_references import _imprint,_boundary,_journal
    norm=re.sub(r"(?i)(\bvol\.\s*\d+,?\s*no),\s*(\d+)",r"\1. \2",b)
    norm=re.split(r"\s*;\s*<(?i:doi):",norm)[0]
    z=_imprint(norm)
    if not z:return
    lead,loc,_=z
    if not loc.get("volume") or not loc.get("pages"):return
    if any(row.get(k)and key(row[k])!=key(loc.get(k)) for k in ("volume","issue","pages")):return
    mark=_boundary(lead)
    if not mark:return
    t,s,h=mark
    if not _journal(s) or not key(b).startswith(key(t+s)):return
    old=key(row.get("title"))
    if norm!=b:rule=7
    elif key(t)==old:rule=0
    elif key(t)in old or (key(t).startswith(old)and len(old)*1.5<len(key(t))):rule=1
    elif key(s)==key(row.get("source"))or (old.startswith(key(t)[:16]) and old.endswith(key(s))):rule=2
    else:rule=3
    return rule,t,s,loc


def _book(row,b):
    from printed.complete_references import title_ok
    if (any(row.get(k) for k in ("pages","issue","volume","container_title"))or len(b)>340
            or re.search(r"(?i)https?|www\.|(?:^|\s)(?:in|trans|ed|vol|pp)\.\s|[,;]\s*in\s+[A-Z]\.",b)):
        return
    # A publisher-place pair is not another segment of the book title.
    for sep in (r"\.\s+",r"[,;]\s+"):
        q=re.fullmatch(r"(.{7,246}?)"+sep+r"("+_PLACE+r"\s*:\s*("+_PUB+r"))[.]?",b)
        if q and not re.search(r"\b[a-z]{3,}\.\s+[A-Z][a-z]{3,}\s+[A-Z]",q[3]):
            place=q[2].split(":",1)[0].strip()
            if ", "in place and " and "in place.split(", ",1)[-1]: continue
            return 4,q[1].strip(" ."),q[2].strip(" ."),{}
    m=re.fullmatch(r"(.{7,250})[.?]\s+([A-Z][A-Za-z-]+(?:\s+[A-Z&][A-Za-z-]*){0,6})\.",b)
    if m and title_ok(m[1]) and (
        re.search(r"\b(?:Press|Media|Publishers|Publications|Books|Publishing|University|Verlag)$",m[2])
        or key(m[2])==key(row.get("source")) or len(m[2].split())==1 and
        len(key(m[2]))>=6 and plain(row['raw']).endswith(". "+m[2]+".")):
        return 5,m[1],m[2],{}
    m=re.fullmatch(r"(.{7,250})\.\s+([A-Z][A-Za-z\d -]{4,90}(?:Department|Report|Institute|Parliament|Commission))\.",b)
    if m:return 6,m[1],m[2],{}


def _parse(row,x):
    from printed.complete_references import _body,title_ok,_balanced
    b=_body(row,x)
    if not b:return
    data=_serial(row,b) or _book(row,b)
    if not data:return
    rank,t,s,loc=data
    if (not 5<=len(key(t))<=320 or not 2<=len(key(s))<=115 or _UNSAFE.search(t+s)
            or not title_ok(t)or not _balanced(s)or t.count('"')%2 or t.startswith(("In ","In: "))
            or re.search(r"(?i)\(eds?[.)]|\b[ivx]+\.\s+[A-Z]\.|\b[A-Z]\.\s+[A-Z]\.|"
                         r"\b(?:trans|eds?)\.?\s+[A-Z]|[,;]\s*\d+\s*\(\d+\)",t)
            or key(t+s)not in key(x)):
        return
    if rank in (4,5,6)and re.search(r"\bin [A-Z][a-z]{1,25},|\bIn\b.{0,64}\([Ee]d| \([Ee]ds?[).]",t):return
    return rank,t,s,loc


def _split_note(t):
    """Keep actual edition, translator, and thesis notes in the physical record."""
    m=re.search(r"(?i)(?:\s*\[Unpublished (?:master[’']?s|doctoral) (?:thesis|dissertation)\]"
                r"|\s*[(]\d+(?:st|nd|rd|th)\s+ed[.][)]|,\s*\d+(?:st|nd|rd|th) Edition"
                r"|[.]\s+translated by [A-Za-z .-]+|[.]\s+[A-Z]{2,10} End of Grant Report [A-Z]?\d+"
                r"|\s+\([^()]{2,90}\s+Nr[.]\s*\d+,\s+\w+\s+\d{4}\))$",t)
    return (t[:m.start()].rstrip(),t[m.start():].strip(" ,."))if m else(t,"")


def from_rows(flow,row):
    from printed.complete_references import _joined
    from printed.reference_interior import _changes
    n=row["page"]
    if (not row.get("year") or not row.get("authors_raw") or row.get("grammar")not in ("noquote","quoted","italic")
            or len(row["raw"])>810 or (row.get("confidence")or{}).get("source")!="layoutx_region"):
        return
    a=key(row["raw"])
    if len(a)<28:return
    where=flow.locate(n,a[:24])
    if not where:return
    col,i,_,lead,_=where
    if lead!=0:return
    rr=flow.column(n,col)[0]
    block=[rr[i]]
    for item in rr[i+1:i+9]:
        if (item['box'][0]-rr[i]['box'][0]<3 or abs(item["size"]-rr[i]["size"])>1.4 or
                item["baseline"]-block[-1]["baseline"]>3.5*rr[i]["size"]):break
        block.append(item)
    if not _closed(block):return
    text=_joined(plain(block[0]['text']),block[1:])
    b=key(text)
    if len(b)<len(a)+3 or len(b)>len(a)+172:return
    before,insert,left,right=_clean_run(a,b)
    if before or left<24 or right<4 or not re.search(r"[A-Za-z가-힣一-龥]",insert):return
    if a!=b[:left]+b[-right:]or flow.locate(n,b)!=(col,i,i+len(block)-1,0,0):return
    # Require contiguous testimony across the missing run, not its occurrence elsewhere.
    ocr=flow.ocr(n,b)
    seam=flow.ocr(n,b[left-12:len(b)-right+min(right,10)])
    if not seam or (not ocr and len(seam)<2):return
    info=_parse(row,text)
    if not info:return
    rank,t,s,loc=info
    start=b.find(key(t+s))
    if start<0 or left<start or left>=start+len(key(t+s))+len(key(loc.get("volume"))):return
    if key(row.get("title"))==key(t) and plain(row["title"])==row['title'] and not row['title'].endswith((".",",")):
        t=row['title']
    qualifier=""
    if rank in (4,5,6):
        t,qualifier=_split_note(t)
        if len(key(t))<6 or re.search(r"\b(?:[B-HJ-Zb-hj-z]\s+[a-z]{2,}|[Ii] [a-z]\b)",t):
            return
    attrs=_changes(row,t,s,**loc)
    proof=dict(mode="physical_gap",style="row",page=n,column=col,rows=block,full_text=text,
               left_anchor=left,right_anchor=right,restored=insert,ocr=ocr,seam=seam)
    if qualifier:
        proof["separate_note"]=qualifier
    if not ocr:
        for field,part in [("first_tokens",b[:23]),("middle_tokens",b[len(b)//2-10:len(b)//2+10]),("last_tokens",b[-23:])]:
            proof[field]=flow.ocr(n,part)
    return NAMES[rank],attrs,proof

