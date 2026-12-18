"""Choose between two readings of the same abstract produced in this invocation.

An explicit caption or a real paragraph in print can disprove a proposed cut.
A row at the next page's top is allowed to continue the preceding page. Channel
votes alone do not authorize a change.
"""
import re
import unicodedata
from collections import Counter, defaultdict
from .regions import index_document, page_view

COVER="summary_extent"
ORDER="summary_reading_order"
FOREIGN="summary_surroundings"
TAIL="summary_end_blocks"
SYLLABLES="summary_caption_text"
FEATURES=(COVER,ORDER,FOREIGN,TAIL)
_TAG=re.compile(r"</?(?:sub|sup|i|em|strong|b)>",re.I)
_HEAD=re.compile(r"(?:논문요약|한글요약|국문초록|국문요약|요약|초록|abstract|summary)$")
_NEXT=re.compile(r"^(?:주제어|주요어|핵심어|키워드|색인어|keywords?|keyterms?|abstract|jelcode|접수일|원고접수)")
_OPEN=re.compile(r"^(?:본연구|이연구|본논문|이논문|thispaper|thisstudy|inthisstudy)")
_END=re.compile(r"""[.!?。][”"')]*\s*$""")
_DATES=re.compile(r"^received.{2,70}(?:revised|accepted).{2,70}(?:19|20)\d{2}$")
def norm(s):
    value=_TAG.sub("",str(s or ""))
    return "".join(c for c in unicodedata.normalize("NFKC",value).casefold() if c.isalnum())
def delta(s,t):
    """A single insertion/deletion; no fuzzy text is returned."""
    if len(s)<=len(t):return
    first=0
    while first<len(t)and s[first]==t[first]:first+=1
    rest=len(t)-first
    if rest and not s.endswith(t[first:]):return
    return first,s[first:len(s)-rest],rest

def contents(doc,n):
    page=page_view(doc,n)
    rows=[];start=0
    for row in page.lines:
        part=norm(row.raw)
        if not part:continue
        rows.append((start,start+len(part),row,part))
        start+=len(part)
    return page,rows,"".join(v[3]for v in rows)

def support(page,phrase):
    channels=defaultdict(list)
    for uid,block in page.blocks.items():
        for channel,t in block["votes"]:
            channels[channel].append((uid,norm(t)))
    result={}
    for channel,items in channels.items():
        joined="".join(s for uid,s in items)
        hit=joined.find(phrase)
        if hit<0:continue
        pos=0;covered=[]
        for uid,s in items:
            if pos<hit+len(phrase) and pos+len(s)>hit:covered.append(uid)
            pos+=len(s)
        result[channel]=covered
    return result

def segment(page,rows,lo,hi):
    matched=[r for a,b,r,t in rows if a<hi and b>lo]
    if not matched:return
    return dict(page=page.number,rows=[r.id for r in matched],
                box=page.coordinate(matched),channels=sorted(set.union(*(set(r.proof)for r in matched))))

def locate(doc,n,body):
    """The candidate must be contiguous on paper, with at most one page boundary."""
    if str(n)not in doc["pages"] or len(body)<150:return
    page,rows,text=contents(doc,n)
    anchor=body[:24]
    begin=text.find(anchor)
    if begin<0 or text.count(anchor)!=1:return
    if not any(a==begin for a,b,x,t in rows) and not _HEAD.search(text[:begin]):return
    length=0
    while length<len(body)and begin+length<len(text)and text[begin+length]==body[length]:
        length+=1
    if length<75:return
    stop=begin+length
    first=segment(page,rows,begin,stop)
    if not first:return
    prefix=text[:begin];after=text[stop:]
    blocks=[first]
    if length<len(body):
        if str(n+1)not in doc["pages"]or len(body)-length<12:return
        if not any(b==stop for a,b,x,t in rows):return
        page2,rows2,t2=contents(doc,n+1)
        more=body[length:];off=t2.find(more)
        if not (0<=off<=115)or t2.count(more)!=1:return
        if not any(a==off and x.y<.32*page2.height for a,b,x,t in rows2):return
        extra=segment(page2,rows2,off,off+len(more))
        if not extra:return
        blocks.append(extra)
        after=t2[off+len(more):]
    head=support(page,body[:45])
    end=support(page,body[max(0,length-45):length])
    if not head or not end:return
    return dict(pages=blocks,head=head,end=end,before=prefix[-230:],after=after[:115],
                first_length=length,turn=text[stop:stop+130],next_label=bool(_NEXT.match(after)))

def same_body(doc,n,text,start,width):
    page,rows,whole=contents(doc,n)
    lo=whole.find(text[:24])
    if lo<0 or whole[lo+start:lo+start+width]!=text[start:start+width]:return
    changed=[r for i,j,r,t in rows if j>lo+start and i<lo+start+width]
    remainder=[r for i,j,r,t in rows if j>lo and i<lo+len(text)
               and (j>lo+start+width or i<lo+start)]
    if not changed or not remainder or any(r.margin or r.head for r in changed):return
    size=Counter(round(r.pt,1)for r in remainder).most_common(1)[0][0]
    if not size or any(abs(r.pt-size)>.06*size for r in changed):return
    shared=({p["uid"]for r in changed for p in r.proof.values()}
            &{p["uid"]for r in remainder for p in r.proof.values()})
    if not shared:return
    votes=support(page,text[start:start+width])
    if len(votes)<2:return
    return dict(size=size,shared=sorted(shared),votes=votes)

def compare(doc,n,field,initial,alternative,disabled=()):
    a,b=norm(initial),norm(alternative)
    if not a or not b or a==b or len(a)<170:return
    if COVER not in disabled and (change:=delta(a,b)):
        start,cut,tail=change
        if len(cut)>=55 and _END.search(initial) and not re.search(r"(?i)(?:key\s*words?|키\s*워\s*드|주[제요]어|핵심어)\s*[:：]",initial):
            match=locate(doc,n,a)
            if match and (_OPEN.match(a)or _HEAD.search(match["before"])) and match["next_label"]:
                if not re.search(r"(?:접수일|received\d|투고일|교신저자|심사완료|keywords|주제어)",cut):
                    if block:=same_body(doc,n,a,start,len(cut)):
                        return COVER,dict(match,reason="inside_paragraph",missing=[start,len(cut)],block=block)
    if FOREIGN not in disabled and (change:=delta(b,a)):
        start,extra,tail=change
        if 8<=len(extra)<=185:
            if _DATES.fullmatch(extra)and start and tail:
                match=locate(doc,n,a)
                if match and len(match["pages"])==2 and extra in match["turn"]:
                    return FOREIGN,dict(match,reason="editorial_dates",extra=extra)
            if start==0 and re.search(r"(?:대학|학과|교수|박사|연구원|university|department)",extra):
                match=locate(doc,n,a)
                if match and _HEAD.search(match["before"])and extra in match["before"]:
                    return FOREIGN,dict(match,reason="byline_before_caption",extra=extra)
    if ORDER not in disabled:
        swapped=len(a)==len(b)and Counter(a)==Counter(b)
        surplus=field=="abstract_en"and len(a)+4>=len(b)>len(a)and re.search("[一-鿿]",b)
        if swapped or (surplus and re.sub("[一-鿿]","",b)==a):
            match=locate(doc,n,a)
            if match and not locate(doc,n,b):
                return ORDER,dict(match,reason="physical_order" if swapped else "unaligned_glyph")


def ending(doc,n,value):
    """Exclude an adjacent table, an opposite column or a second copy of a page turn."""
    if str(n) not in doc["pages"]or "\n" not in value:return
    base,tail=(s.strip()for s in value.rsplit("\n",1))
    body,extra=norm(base),norm(tail)
    if not 12<=len(extra)<=240 or len(body)<260 or not _END.search(base):return
    p=page_view(doc,n)
    if len(extra)>=45 and str(n+1)in doc["pages"] and _END.search(tail):
        from difflib import SequenceMatcher
        # One OCR member already contains the first lines of the following
        # leaf. Use only the text of that continuation, exactly once.
        point=base.rfind(tail[:15])
        if point>120 and abs(len(norm(base[point:]))-len(extra))<=3:
            fold=norm(base[point:])
            if SequenceMatcher(None,fold,extra,autojunk=False).ratio()>=.96:
                proper=base[:point].rstrip()+" "+tail
                span=locate(doc,n,norm(proper))
                if span and len(span["pages"])==2 and span["first_length"]==len(norm(base[:point])):
                    following=page_view(doc,n+1)
                    channels=support(following,extra)
                    if len(channels)>=2:
                        return proper,dict(span,reason="duplicated_page_turn",next_votes=channels)
    table=(extra.startswith("key")and "words"in extra)
    reference=(bool(re.search(r"[가-힣].*[「『].*[」』].*(?:19|20)\d{2}",tail))
               and len(re.findall("[가-힣]",tail))>=6)
    if not table and not reference:return
    main=[];alien=[]
    for uid,unit in p.blocks.items():
        votes=unit["votes"];loc=unit["box"]
        if not loc:continue
        end=[c for c,t in votes if norm(t).endswith(body[-85:])]
        if len(end)>=2 and any(body[:38]in norm(t)for c,t in votes):
            main.append((uid,loc,end))
        matches=[c for c,t in votes if norm(t)==extra]
        semantic=[c for c,t in votes if "keywords" in norm(t)]
        if (reference and len(matches)>=2) or (table and matches and semantic):
            alien.append((uid,loc,matches,semantic))
    if len(main)!=1 or len(alien)!=1 or main[0][0]==alien[0][0]:return
    a,b=main[0][1],alien[0][1]
    if table and b[1]>=a[3]-.006*p.height and min(b[2],a[2])>max(b[0],a[0]):
        return base,dict(reason="keyword_cells",summary=main[0],other=alien[0],page=n)
    if reference and (b[2]<a[0] or b[0]>a[2]) and b[1]<a[3]:
        return base,dict(reason="opposite_bibliography",summary=main[0],other=alien[0],page=n)


def syllables(doc,n,value):
    """Exact, equally long printed paragraph between two captions. Preserve punctuation."""
    if str(n)not in doc["pages"]or _TAG.search(value)or not 180<=len(value)<=3400:return
    page,rows,text=contents(doc,n)
    headings=[i for i,j,r,s in rows if _HEAD.fullmatch(s)]
    if len(headings)!=1:return
    start=next(j for i,j,r,s in rows if i==headings[0])
    stop=next((i for i,j,r,s in rows if i>start and _NEXT.match(s)),None)
    if not stop:return
    paper=text[start:stop];prior=norm(value)
    if not paper or len(paper)!=len(prior)or prior==paper:return
    changes=[i for i,(x,y)in enumerate(zip(prior,paper))if x!=y]
    if len(changes)>max(2,len(prior)//40):return
    transcript=support(page,paper)
    if not transcript:return
    positions=[i for i,c in enumerate(value)for k in norm(c)]
    if len(positions)!=len(prior):return
    body=segment(page,rows,start,stop)
    edits=[];result=list(value)
    for i in changes:
        x=positions[i]
        if not re.fullmatch("[가-힣一-鿿]{2}",value[x]+paper[i]):return
        left=max(0,i-7);right=min(len(paper),i+8)
        where=support(page,paper[left:right])
        if not where:return
        # For an unusual CJK glyph, the complete line from the PDF and
        # the same printed phrase in another reading are required.
        if len(where)<2 and not re.fullmatch("[一-鿿]",paper[i]):return
        edits.append(dict(offset=x,before=value[x],after=paper[i],ocr=where))
        result[x]=paper[i]
    result="".join(result)
    if norm(result)!=paper:return
    return result,dict(reason="caption_to_terms",full=transcript,body=body,changes=edits)

def choose(raw,fields,doc,disabled=()):
    """Both readings come from the current PDF and current OCR in memory."""
    doc=index_document(doc)
    picked={};events={}
    for f in ("abstract","abstract_en"):
        a=raw.get(f)or{};b=fields.get(f)or{}
        initial=a.get("value")or"";observed=b.get("value")or"";n=b.get("page")
        if not observed or not n:continue
        decision=compare(doc,n,f,initial,observed,disabled)
        if decision:
            method,proof=decision
            chosen=a
        elif TAIL not in disabled and f=="abstract_en" and (result:=ending(doc,n,observed)):
            method=TAIL;value,proof=result
            chosen={**b,"value":value}
        else:continue
        events[f]=dict(method=method,page=n,proof=proof,before=observed,after=chosen["value"])
        picked[f]=dict(chosen,boundary_evidence=method)
    return picked,dict(version="summary_layout/1",methods={k:("disabled"if k in disabled else
                     "matched"if any(v["method"]==k for v in events.values())else"insufficient_evidence")
                     for k in FEATURES},events=events)
