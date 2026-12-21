"""Continue only a proven bibliographic head past an intervening folio or a column reset."""
import re
from printed.reference_pages import key,plain

NAMES=("serial_displaced_by_folio","serial_across_columns","serial_at_open_quotation",
       "serial_incomplete_locator","marked_source_after_pagebreak","marked_source_after_linebreak",
       "continued_italic_heading","continued_degree_at_break","continued_book_before_place")
_STOP=re.compile(r"(?i)^(\[\d+\]|\d{1,3}\.\s+\w|\w{2,20},\s*[A-Z]\.|"
                 r"\w{2,16}[,.]\s*\(?[12]\d{3}|[가-힣]{2,6}\s*[,.·]\s*(?:[가-힣]{2,6}\s*)?\(?(?:19|20)\d{2})")
_SAME=re.compile(r"(?i)(?:^\w{1,17}(?:\s*\W){0,2}\s+\(?[12]\d{3}\)?[.,]\s+|"
                 r"\b(?:received|accepted|copyright)\b|[|{}@]|^\w[.]\s*[A-Z][.])")
_NOISE=re.compile(r"(?i)(?:\b(?:pubmed|crossref|retrieved|issn|https?|www)\b|"
                  r"[(](?:19|20)\d\d[)]\s*[.,]|\b(?:et al|vol|eds|pp)[.]|[|{}\ufffd]|"
                  r"\.\s+[A-Z][a-z-]+,\s*[A-Z]\.)")


def _marked(body):
    from printed.complete_references import _journal
    # Some serif fonts map the paired journal brackets to a private-use pair.
    q=re.fullmatch(r"「([^「」]{7,270})」[.,]\s*([『뺷\U000f0854])([^『』뺷뺸\U000f0854\U000f0855]{2,60})"
                   r"([』뺸\U000f0855]),?\s*제\s*(\d+)권,?\s*(?:제\s*(\d+)호,?\s*)?"
                   r"(?:([가-힣 ·]{2,41}(?:학회|협회|연구원|연구소)),\s*)?"
                   r"pp?\.\s*(\d+\s*[-–]\s*\d+)\.?",body)
    if q and q[2]+q[4] in ("『』","뺷뺸","\U000f0854\U000f0855") and (s:=_journal(q[3])):
        vals=dict(volume=q[5],pages=q[8])
        if q[6]:vals["issue"]=q[6]
        if q[7]:vals['publisher']=q[7].strip()
        return q[1],s,vals


def _accepted(row,head,b,tail,mode):
    from printed.complete_references import _imprint,_boundary,_book,_grade,title_ok,_balanced
    if (not b or not head or not key(head) or _imprint(head) or _grade(head)
            or _STOP.search(tail) or _SAME.search(tail)
            or re.search(r"(?i)(?:https?|www|retrieved|doi:|[가-힣]{1,7}대학교\s*$)",head)
            or len(b)>550 or re.search(r"[가-힣A-Za-z]{2,22}\.\s*\(?(?:19|20)\d\d\)?\.\s+[A-Z가-힣「“]",tail)):
        return
    if marked:=_marked(b):
        title,source,loc=marked
        rule=5 if mode=='row'else 4
    elif mode=="row":return
    elif (z:=_imprint(b))and (q:=_boundary(z[0])):
        title,source,style=q
        loc=z[1]
        if not (loc.get("pages")and (loc.get("volume")or loc.get("issue"))):return
        if (not key(b).startswith(key(title+source)) or
                re.search(r"[.]\s+[([]?(?:19|20)\d\d[.)]|[.]\s+In\s",title)):return
        if mode=="column":rule=1
        elif key(row.get("title"))==key(source):rule=6
        elif key(title).startswith(key(head))and key(title)!=key(head):rule=2
        elif key(title)==key(row.get("title")):rule=3
        else:rule=0
    elif (z:=_grade(b))and mode in ("column","page"):
        if not re.search(r"[가-힣]대학|(?i:unpublished|thesis|university)",tail):return
        title,source=z
        loc={};rule=7
    elif (head.endswith(":")and (z:=_book(b))and len(tail)<75 and
          not re.search(r"\d|\bIn\s",tail) and key(row.get("title")).startswith(key(head)[:15])):
        title,source=z
        loc={};rule=8
    else:return
    if (not title_ok(title)or not _balanced(source) or len(key(title))>360 or not key(source)
            or title.count('"')%2 or _NOISE.search(title+" "+source) or len(key(title))<6
            or re.search(r"(?i)(^https?|publisher|\.?\s*\bno\.\s*\d+|대학원$)",title)):
        return
    t=key(title);a=key(row.get("title"));h=key(head)
    if not (h.startswith(t)or t.startswith(h)):return
    if a and not (a==key(source)or t.startswith(a)or a.startswith(t)or
                  len(h)>=12 and (a.startswith(h[:12])or a.startswith(key(source))) or
                  a in h and len(a)>=7):
        return
    if (any(row.get(k) and key(row[k])!=key(loc.get(k))for k in("volume","issue","pages"))
            or row.get("publisher") and loc.get("publisher") and key(row['publisher'])!=key(loc['publisher'])
            and not (key(loc['publisher'])in key(row['publisher']) and key(loc.get('pages'))in key(row['publisher']))):
        return
    return rule,title,source,loc


def _spacing(flow,row,title,source,edge):
    """Use older spacing only for identical characters. Never guess a word break."""
    records=[]
    output=[]
    for name,value in (("title",title),("source",source)):
        original=plain(row.get(name) or "").strip(" ,.")
        if re.search("[가-힣]",value):
            original=re.sub(r'^[“"「『](.*?)[”"」』]$',r"\1",original).strip(" ,.")
            if (original!=value and re.sub(r"\s+","",original)==re.sub(r"\s+","",value)
                    and len(original.split())>=len(value.split())):
                value=original
            else:
                rows=edge["first"]+edge["tail"]
                for a,b in zip(rows,rows[1:]):
                    p=re.search(r"[가-힣]+$",a["text"].rstrip())
                    q=re.match(r"[가-힣]+",b["text"].lstrip())
                    if not p or not q or (len(p[0])!=1 and len(q[0])!=1):continue
                    space=p[0]+" "+q[0]
                    if value.count(space)!=1:continue
                    joined=p[0]+q[0]
                    if "".join(original.split()).count(joined)==1:
                        if joined in original:
                            value=value.replace(space,joined)
                            records.append(dict(field=name,word=joined,source="preserved_spacing"))
                        continue
                    for width in range(min(6,len(q[0])),max(1,len(q[0])//2)-1,-1):
                        half=q[0][:width]
                        if len(half)==1 and len(q[0])>1:break
                        target=p[0]+half
                        attested=[];conflict=False
                        for n,s in flow.spelling().items():
                            if p[0]+" "+half in s:conflict=True;break
                            if target in s:
                                at=s.find(target)
                                attested.append(dict(page=n,text=s[max(0,at-14):at+len(target)+16],
                                                     count=s.count(target)))
                        if not conflict and sum(r["count"]for r in attested)>=2:
                            value=value.replace(space,joined)
                            records.append(dict(field=name,word=target,source="unbroken_in_print",examples=attested[:2]))
                            break
        output.append(value)
    return output[0],output[1],records


def _panels(flow,row):
    from printed.complete_references import _joined,_body
    raw=key(row["raw"]);n=row["page"]
    if (len(raw)<24 or not row.get("year") or not row.get("authors_raw") or
            (row.get("confidence")or{}).get("source")!="layoutx_region" or len(raw)>780):
        return
    where=flow.locate(n,raw[:24])
    if not where:return
    c,i,_,before,_=where
    if before:return
    items=flow.column(n,c)[0]
    samepage=len(items)-i>10
    if samepage and not ("「"in plain(row["raw"])and "」" not in plain(row["raw"])):return
    start=items[i]
    for j,line in enumerate(items[i:i+8],i):
        if j>i and (line['box'][0]<start['box'][0]+3 or abs(line['size']-start['size'])>1 or
                    line['baseline']-items[j-1]['baseline']>2.9*line['size']):break
        first=_joined(plain(start["text"]),items[i+1:j+1])
        h=key(first)
        if not raw.startswith(h):break
        if len(h)<24:continue
        if not (head:=_body(row,first)):continue
        if not (e:=flow.carry(n,first)):continue
        if e['style']=='row' and not (head.startswith("「")and "」"not in head):continue
        text=_joined(first,e['tail']);b=_body(row,text)
        tail=_joined("",e["tail"]).strip()
        m=e["last_page"];t=key(tail)
        if not t or len(t)<4 or not b or h+t==raw or raw.startswith(h+t):continue
        if len(e["tail"])>7 or not (v:=_accepted(row,head,b,tail,e['style'])):continue
        # The raw channel may have read the footer or even the next author.
        # No text after the stable head is reused without physical verification.
        a=flow.ocr(n,h);z=flow.ocr(m,t)
        if not a or not z:continue
        rank,title,source,loc=v
        if rank in (4,5):
            alt=flow.ocr(m,re.sub("[뺷뺸]","",t))
            if len(alt)>len(z):z=alt
        if len(a)<2 or len(z)<2:continue
        if rank==0 and raw==h and not (loc.get("pages")and key(source)in key(b)):continue
        if e["style"]=="page" and not raw==h and rank not in (4,6):
            # Record any isolated page furniture separately from the heading.
            e["after_first"]=[t for t in items[j+1:j+4]]
        title,source,spacing=_spacing(flow,row,title,source,e)
        proof=dict(e,ocr_first=a,ocr_tail=z,full_text=text,raw_prefix=len(h),spacing=spacing,
                   untrusted_suffix=len(raw)-len(h),mode="continuous_entry")
        yield NAMES[rank],dict(title=title,source=source,**loc),proof


def from_rows(flow,row):
    options=list(_panels(flow,row))
    if len(options)==1:return options[0]

