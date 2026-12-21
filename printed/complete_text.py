"""Physical checks for interrupted summaries and OCR substitutions at printed endpoints."""
from copy import deepcopy
import re

from printed.print_choice import Offer, key, field_text, letters


VERSION="complete_text_v1"
RULES=("abstract_join_folio","abstract_last_run","abstract_displaced_run","abstract_quoted_script")
_SITE=re.compile(r"(?mi)^(?:https?://)?www\.(?:[\w-]+\.)+[a-z]{2,8}[ \t]*$")
_PLAIN=re.compile(r"[A-Za-z가-힣]+(?: [A-Za-z가-힣]+){0,4}")


def _updated(meta,f,rule,value):
    result=deepcopy(meta[f])
    result["value"]=value
    result["confidence"]={"source":rule,"level":"low"}
    return {f:result}


def _folio(meta,art,f,a):
    sites=list(_SITE.finditer(a))
    if len(sites)!=1:
        return
    mark=sites[0]
    before,after=a[:mark.start()].rstrip(),a[mark.end():].lstrip()
    if len(before)<110 or len(after)<92 or not re.search(r"[a-z]$",before) or not re.match(r"[a-z]",after):
        return
    page=meta[f].get("page") or 1
    if not 1<=page<art.count:
        return
    last=art.lines(page)[-6:];first=art.lines(page+1)[:8]
    tail=[r for r in last if len(key(r.text))>=19 and key(before).endswith(key(r.text))]
    head=[r for r in first if len(key(r.text))>=19 and key(after).startswith(key(r.text))]
    if len(tail)!=1 or len(head)!=1:
        return
    x,y=tail[0],head[0]
    if (abs(x.size-y.size)>.28 or x.font!=y.font or abs(x.box[0]-y.box[0])>1.8*x.size
            or x.baseline<art.pdf[page-1].rect.height*.65 or y.baseline>art.pdf[page].rect.height*.28):
        return
    if any(key(mark[0]) in key(row.text) for row in last+first):
        return
    if any(z.baseline>x.baseline and abs(z.size-x.size)<.4 and len(letters(z.text))>8 for z in last):
        return
    if any(z.baseline<y.baseline and abs(z.size-y.size)<.25 and len(letters(z.text))>8 for z in first):
        return
    # Require independently located text on the two sides of the interrupted sentence.
    yield Offer(RULES[0],_updated(meta,f,RULES[0],before+" "+after),
                [(page,[x]),(page+1,[y])],[(page,x.text),(page+1,y.text)],
                "non_printed_url_between_pages",dict(excluded=mark[0]))


def _scalar(s):
    text,offsets=[],[]
    for i,c in enumerate(s):
        for ch in key(c):
            offsets.append(i)
            text.append(ch)
    return "".join(text),offsets


def _overlap(a,b):
    for i,(x,y) in enumerate(zip(a,b)):
        if x!=y:
            return i
    return min(len(a),len(b))


def _repair(meta,art,f,a,area):
    b=area["value"]
    if len(a)<180 or abs(len(key(a))-len(key(b)))>32 or key(a)==key(b):
        return
    left,apos=_scalar(a); right,bpos=_scalar(b)
    start=_overlap(left,right)
    end=min(_overlap(left[::-1],right[::-1]),min(len(left),len(right))-start)
    if start<28 or end and end<16 or max(len(left),len(right))-start-end>31:
        return
    # Expand an edit inside an English word up to matching word boundaries only.
    while start>0 and start<len(left) and start<len(right):
        if not any(re.fullmatch(r"[A-Za-z]{2}",s[k[j-1]:k[j]+1])
                   for s,k,j in ((a,apos,start),(b,bpos,start))):
            break
        start-=1
    while 0<end<min(len(left),len(right)):
        if not any(re.fullmatch(r"[A-Za-z]{2}",s[k[-end-1]:k[-end]+1])
                   for s,k in ((a,apos),(b,bpos))):
            break
        end-=1
    if start<20 or min(len(left),len(right))<=start+end:
        return
    i,j=apos[start],apos[len(left)-end-1]+1
    x,y=bpos[start],bpos[len(right)-end-1]+1
    src,original=b[x:y],a[i:j]
    if (not _PLAIN.fullmatch(src) or not _PLAIN.fullmatch(original)
            or max(len(src),len(original))>32 or len(key(src))<3 or len(key(original))<3):
        return
    script=bool(re.fullmatch("[A-Za-z]{4,}",original)and re.fullmatch("[가-힣]{3,}",src))
    if end==0:
        if not area.get("endpoint") or len(key(src))<6 or not re.search(r"[.!?。]\s*$",b):
            return
        rule=RULES[1]
    elif script and re.search(r"[〈《<「『]\s*$",a[:i]) and re.match(r"[가-힣]",a[j:]):
        rule=RULES[3]
    elif len(key(src))>=6 and len(key(original))>=5:
        rule=RULES[2]
    else:
        return
    # An intact line has to contain the replacement and a unique neighboring anchor.
    pages=area.get("pages")or [area["page"]]
    targets=[]
    for n in pages:
        for t in art.lines(n):
            z=key(t.text)
            if len(z)<15 or key(src)not in z or z not in right or right.count(z)!=1:
                continue
            pos=right.index(z)
            if not pos<=start<len(right)-end<=pos+len(z):
                continue
            if not ((start-pos)>=9 or pos+len(z)-(len(right)-end)>=9):
                continue
            # A different word read by another OCR channel alone is insufficient.
            if len(art.occurrence(n,t.text)) < (1 if script else 2):
                continue
            if letters(original) in letters(t.text) or not t.size:
                continue
            targets.append((n,t))
    if len(targets)!=1:
        return
    n,t=targets[0]
    result=a[:i]+src+a[j:]
    if key(result)!=right:
        return
    yield Offer(rule,_updated(meta,f,rule,result),[(n,[t])],[(n,t.text)],
                "omitted_or_misread_run",dict(before=original,printed=src,position=[i,j],endpoint=area.get("endpoint")))


def proposals(meta,art):
    if meta.get("abstain"):
        return
    for f in ("abstract","abstract_en"):
        text=field_text(meta,f)
        if not text or not isinstance(meta[f],dict):
            continue
        if _SITE.search(text):
            yield from _folio(meta,art,f,text)
        regions=art.regions.get(f,[])
        if len(regions)==1:
            yield from _repair(meta,art,f,text,regions[0])

