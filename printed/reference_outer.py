"""Treat the outermost pair of quotation marks as a second, independent title region.

A second dated byline, a return to an outer margin, or an unanchored serial
ends the region. A parenthesized date inside a title cannot replace the
year next to the signed authors.
"""
import re
from printed.reference_pages import key,plain

NAMES=("range_in_signed_heading","nested_date_in_heading","hanging_quoted_serial",
       "turn_before_quoted_imprint","quoted_chapter_on_next_page","embedded_book_mark",
       "inner_name_before_medium","title_and_series_inverted","imprint_inside_last_quote",
       "initial_comma_before_serial","heading_before_chapter_note","inner_mark_before_date",
       "numbered_proceedings_as_heading","quotation_in_lecture_title","first_word_before_dated_paper",
       "chapter_replaced_by_edition","year_inside_numbered_book","imprint_replaced_by_report")
_START=re.compile(r'^([^"“”『』「」〈〉]{2,155}?)[., ]\s*[(]?((?:18|19|20)\d{2})(?:\)[.,]?|[.,])\s*(["“「『《〈].+)$')
_EXTENT=r"(\d{1,5}\s*[-–—~]\s*\d{1,5})"
_SERIALS=(
    (r"제?\s*(\d{1,3})(?:권|집)(?:\s*제?\s*(\d{1,3})호)?",("volume","issue")),
    (r"제?\s*(\d{1,3})호",("issue",)),
    (r"(\d{1,3})?\s*\((\d{1,3})\)",("volume","issue")),
    (r"(?i:vol[.]?\s*(\d{1,3}),?\s*no[.,]?\s*(\d{1,3}))",("volume","issue")),
)


def _serial(tail):
    from printed.complete_references import _enclosed,_journal
    named=_enclosed(tail)
    if not named:
        m=re.fullmatch(r"([A-Z][A-Za-z &:,]{3,91}?)\s+(Vol[.] .+)",tail)
        if not m:return
        named=m.groups()
    s,loc=named
    if not _journal(s):return
    for p,cols in _SERIALS:
        m=re.fullmatch(p+r"\s*[:,]\s*(?:[가-힣]+학회,\s*pp[.]\s*)?"+_EXTENT+r"\.?",loc)
        if m:
            return s,dict({k:v for k,v in zip(cols,m.groups()) if v},pages=m.groups()[-1])


def _proof(flow,r,s):
    n=r["page"]
    proof=flow.witness(n,s)
    if (not proof or proof.get("mode")!="rows"or proof["left"]or proof["right"]
            or not proof["ocr"]or len(proof["rows"])>12):return
    rows=proof["rows"]
    if any(abs(a["size"]-rows[0]["size"])>1.05 for a in rows):return
    if any(not (.5*rows[0]["size"]<b["baseline"]-a["baseline"]<3.3*rows[0]["size"]
                    or abs(b["baseline"]-a["baseline"])<.3 and re.fullmatch(r"\d{4}\.",plain(a["text"]))
                       and b["box"][0]>a["box"][2])
           for a,b in zip(rows,rows[1:])):return
    return proof


def _finish(flow,r,b,raw):
    from printed.complete_references import _joined,_enclosed
    n=r["page"]
    turn=flow.carry(n,raw)
    if not turn or len(turn["tail"])>9:return
    m=turn["last_page"]
    rest=" ".join(a["text"]for a in turn["tail"])
    votes=flow.ocr(m,key(rest))
    first=flow.ocr(n,key(raw))
    if min(len(first),len(votes))<2:return
    # No byline may intervene. Use all of the hanging text or abstain.
    if (re.search(r"(?i)https?://|[.,]\s*[(]?(?:19|20)\d{2}[a-z]?[.)]|^[A-Za-z-]+,\s+[A-Z]\.",rest)
            or re.search(r"[『“「].+?[』”」].+[『“「]",rest)):return
    body=_joined(b,turn["tail"])
    if re.search(r"[가-힣]{4,}$",b) and re.match(r"^[가-힣]{1,2}[.]?”",rest):
        body=body.replace(b+" ",b,1)
    q=_enclosed(body)
    if not q:return
    t,head=q
    if not key(t).startswith(key(b))or len(key(t))<len(key(b))+2:return
    proof=dict(turn,ocr_first=first,ocr_tail=votes,full_text=_joined(raw,turn["tail"]))
    return q,proof


def _printed_source(flow,s):
    if " " in s and re.fullmatch(r"[가-힣]+ [가-힣]+",s):
        v=s.replace(" ","")
        if any(v in p for p in flow.spelling().values()):return v
    return s


def recover(flow,r):
    from printed.complete_references import _enclosed,title_ok,_balanced
    if r["style"]!="authoryear"or not r.get("title"):return
    raw=plain(r["raw"])
    if len(raw)>820 or not (a:=_START.fullmatch(raw)):return
    name,y,body=a.groups()
    repeated=bool(re.fullmatch("_{3,}",name)and name==r.get("authors_raw"))
    if not repeated and (len(key(name))<2 or key(name)!=key(r.get("authors_raw"))):return
    old=key(r["title"]);year=str(r.get("year")or"")
    if len(old)<2:return
    q=_enclosed(body)
    joining=False
    if not q:
        if (not key(body).startswith(old) or r.get("pages") or r.get("volume") or r.get("issue")
                or year!=y or body.endswith((".",")","”","」","』"))):return
        more=_finish(flow,r,body,raw)
        if not more:return
        q,proof=more
        joining=True
    elif key(q[0])==old:return
    else:
        proof=_proof(flow,r,raw)
        if not proof:return
    t,tail=q
    # Rare typographical order: the closing quote follows the journal.
    enclosed=re.fullmatch(r"(.+?)[.]\s*(『[^『』]+』)",t)
    if enclosed and re.fullmatch(r"\d+\(\d+\),\s*\d+[-–]\d+\.?",tail):
        t=enclosed[1]
        tail=enclosed[2]+" "+tail
    elif enclosed:return
    k=key(t)
    if (not tail or len(k)<5 or not title_ok(t) or t.count('"')%2 or t.count("<")!=t.count(">")
            or "\ufffd"in t or not _balanced(t) or len(k)>320 or
            re.search(r"(?:[.]|,\s*)\s*(?:19|20)\d{2}[a-z]?[.]\s*[「“『]|_{3,}",tail)):return
    if not joining and len(proof["ocr"])<2:
        proof["title_ocr"]=flow.ocr(r["page"],k)
        if len(proof["title_ocr"])<2 and not (body.startswith("『") and key(t+tail) in key(raw)
                and re.fullmatch(r"[\u3400-鿿]{2,8}:\s*[\u3400-鿿]{2,20}出版社\.?",tail)):return
    s=tail.strip(" .,")
    fields={}
    if serial:=_serial(tail):
        s,fields=serial
        if joining:
            if not old or not k.startswith(old):return
            s=_printed_source(flow,s)
            idx=2 if proof["style"]=="row" else 3
        elif enclosed:
            if not k.endswith(old):return
            idx=8
        elif year and y!=year and k.endswith(old):
            if re.search(r"\("+re.escape(year)+r"\s*[-~∼–]\s*(?:19|20)\d\d[^)]*\)",t):
                idx=0
            elif re.search(r"\([^(]*[, ]\s*"+re.escape(year)+r"\)",t):
                idx=1
            else:return
        elif key(s)==old and old in key(r.get("source")) and old not in k:
            idx=7
        elif (k.endswith(old) and 1<=len(k)-len(old)<=3 and re.match(r"^[가-힣0-9]{1,3},",t)
                and key(s)==key(r.get("source"))):
            idx=9
            if r.get("issue")==fields.get("volume")and not fields.get("issue")and "집" in tail:
                fields.pop("volume",None)
        else:return
        for field,value in fields.items():
            if r.get(field)and key(r[field])!=key(value):
                if not (field=="issue"and not r.get("volume")and r[field]==fields.get("volume")
                        and re.search(r"제?\d+(?:권|집)\s*제?\d+호",tail)):return
        if "학회, pp." in tail and r.get("publisher"):
            v=re.search(r"([가-힣]+학회),\s*pp\.",tail)
            if v:fields["publisher"]=v[1]
    elif joining:
        if not (m:=re.fullmatch(r"([A-Z][A-Za-z &]{7,85}),\s*pp\.\s*"+_EXTENT+r"\.?",s)):return
        idx=4
        s=m[1]
        fields=dict(container_title=s,pages=m[2])
    elif (body.startswith("『")and k.startswith(old) and len(k)>len(old)+1 and
          re.search(r"[“「].+[”」].+",t) and re.fullmatch(r"[\u3400-鿿]{2,8}:\s*[\u3400-鿿]{2,26}出版社",s)):
        idx=5
        fields["publisher"]=s.split(":")[-1].strip()
    elif (k.startswith(old)and len(k)>len(old)+1 and re.search(r"[“「『].+[”」』].+",t)and
          re.fullmatch(r"(?:Ph[.]D[.] Diss[.], [\w ]+ University|[가-힣 ]+(?:학술대회|발표) ?논문집)",s)):
        idx=6
    elif (k.endswith(old)and len(k)>len(old)and body.startswith("“")and
          re.fullmatch(r"『[^『』]+』,\s*[\w ,]+저\.\s*[가-힣 ]+역[.]\s*[가-힣 ]+:\s*[\w ]+[.]\s*\d+-\d+",s)):
        idx=10
        fields["container_title"]=_enclosed(s)[0]
    elif (k.startswith(old)and len(k)>len(old)+1 and re.search(r'[“「『"].+[”」』"]',t)and
          re.fullmatch(r"\((?:최종)?검색일:\s*20\d{2}[/.-]\d{1,2}[/.-]\d{1,2}\.?\)",s)):
        idx=11
        if m:=re.search(r"(\(\d+월\s*\d+일\))$",t):
            s=m[1]+" "+s
            t=t[:m.start()].rstrip()
    elif (old not in k and old in key(r.get("source")) and tail.startswith("「")
          and re.fullmatch(r"「[^「」]+논문집」,\s*[^:]{2,26}:\s*[가-힣 ]+",s)
          and (container:=_enclosed(tail)) and key(container[0])==old):
        idx=12
        fields["container_title"]=container[0]
    elif (k.startswith(old)and t.startswith("“")and "”:"in t and r.get("pages") and
          re.fullmatch(r"\ufffd[가-힣]+\ufffd\s*제\d+호,\s*\d+-\d+",s)):
        idx=13
        s=s[1:s.index("\ufffd",1)]
        if r.get("container_title"):fields["container_title"]=s
    elif (k.endswith(old) and len(k)>len(old) and re.match(r"^[가-힣]{1,3},",t)
          and re.fullmatch(r"『[^『』]+』\s*\(\d+월\s*\d+일\)",s) and key(s)==key(r.get("source"))):
        idx=14
    elif (key(s)==key(r.get("source"))and (m:=re.fullmatch(
            r"(?:([가-힣 ]+) 편,\s*)?『([^『』]+)』(?:[.]\s*[가-힣 ]+:\s*[가-힣 ]+|\s+\d{1,4})",s))
          and key(m[2])==old and old not in k):
        idx=15
        fields["container_title"]=m[2]
        if m[1]:fields["editor"]=m[1]
    elif (year and y!=year and t.endswith("("+year+")")and body.startswith("「")
          and (m:=re.fullmatch(r"『([^『』]+)』,\s*[가-힣 ]+",s))and key(m[1])==old and key(s)==key(r.get("source"))):
        idx=16
        fields["container_title"]=m[1]
    elif ((m:=re.fullmatch(r"([가-힣 ]+연구원),\s*『([^『』]+보고서)』\s*제(\d+)호,\s*"+_EXTENT,s))
          and key(m[2])==old and key(t+m[1]+m[2])==key(r.get("source"))
          and (not r.get("pages") or key(r["pages"])==key(m[4]))):
        idx=17
        fields.update(container_title=m[2],publisher=m[1],issue=m[3],pages=m[4])
        s=m[1]+", 『"+m[2]+"』"
    else:return
    if repeated and idx!=7:return
    if year and y!=year and idx not in (0,1,16):return
    if not key(s)or key(t+s) not in key(proof.get("full_text",raw)):return
    if year!=y:fields["year"]=y
    if idx not in (10,12)and key(r.get("source"))!=key(s):
        fields["source"]=s
    fields["title"]=t
    proof.update(attestation="outer_pair_with_imprint",printed_title=t,printed_source=s,printed_year=y)
    return NAMES[idx],fields,proof
