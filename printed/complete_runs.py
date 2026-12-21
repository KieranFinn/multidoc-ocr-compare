"""Recover short omissions inside a closed summary region, independently of byline language."""
from copy import deepcopy
import re

from printed.print_choice import Offer, key, field_text, letters
from printed.complete_text import _scalar, _updated

VERSION = "complete_runs_v1"
RULES = ("right_margin_letter", "repeated_letter_gap", "wrapped_negative_prefix",
         "missing_private_glyph", "raised_note_inside_summary", "folio_inside_summary",
         "body_after_summary", "continued_spelling")


def _gaps(x,y):
    # The second reading can add a few glyphs, never replace a word or lose a letter.
    if not 0 < len(y)-len(x) <= 9 or len(x)<110:
        return
    a=b=0
    spans=[]
    while a<len(x):
        if b>=len(y):
            return
        if x[a]==y[b]:
            a+=1
            b+=1
            continue
        end=b
        while end<len(y) and y[end]!=x[a]:
            end+=1
        if (a<8 or a+8>=len(x) or end==len(y) or end>b+4 or
                spans and a-spans[-1][0]<6):
            return
        spans.append((a,b,end))
        b=end
    return spans if b==len(y) else None


def _locate(art,pages,stream,at,size=1):
    places=[]
    for n in pages:
        for i,line in enumerate(art.lines(n)):
            text=key(line.text)
            if not text or len(text)<13 or stream.count(text)!=1:
                continue
            k=stream.index(text)
            if k<=at and at+size<=k+len(text):
                places.append((n,i,line,k))
    if len(places)==1:
        return places[0]


def _support(art,n,line):
    return len(art.occurrence(n,line.text))>=2


def _letter(meta,art,f,a,area):
    b=area["value"]
    spans=_gaps(key(a),key(b))
    if not spans:
        return
    x,ix=_scalar(a)
    y,iy=_scalar(b)
    if x!=key(a) or y!=key(b):
        return
    pages=area.get("pages") or [area["page"]]
    pairs=[]
    for i,u,v in spans:
        spot=_locate(art,pages,y,u,v-u)
        if not spot:
            return
        n,j,line,k=spot
        end=k+len(key(line.text))
        many=_support(art,n,line)
        piece=b[iy[u]:iy[v-1]+1]
        tail=y[u:v]
        where=ix[i]
        begin=where
        after=where
        if (piece.isascii() and len(piece)==1 and piece.isalpha() and end==v
                and many and ix[i]-ix[i-1]>1 and re.fullmatch(
                    r"[a-zA-Z]",a[ix[i-1]]) and line.text.strip().endswith(piece)
                and re.search(r"[A-Za-z]{2,}$",line.text)
                and not re.search(r"[-–]",a[ix[i-1]+1:where])):
            begin=after=ix[i-1]+1
            rule=RULES[0]
        elif (tail=="non" and v==end and many and line.text.lower().endswith("non-")
                and j+1<len(art.lines(n)) and a[ix[i-1]+1:where].isspace()):
            continuation=art.lines(n)[j+1]
            if (not y[v:].startswith(key(continuation.text))
                    or len(key(continuation.text))<18 or abs(continuation.size-line.size)>.4
                    or not .6*line.size < continuation.baseline-line.baseline < 2.5*line.size
                    or not _support(art,n,continuation)):
                return
            piece+="-"
            rule=RULES[2]
        elif (len(piece)==1 and many and re.fullmatch("[가-힣]",piece)
                and a[where-1:where]=="\ufffd"):
            begin-=1
            rule=RULES[3]
        elif (len(piece)==1 and piece.isascii() and piece.islower()
                and ix[i]==ix[i-1]+1 and iy[u-1]+2==iy[v] and
                re.fullmatch(r"[A-Za-z]{3}",b[iy[u-1]:iy[v]+1])):
            if not many:
                # On the first line of the next page, require the complete, separately
                # positioned word on this baseline, and an OCR reading of the full line.
                w=re.search(r"[a-zA-Z]+$",b[:iy[u]])
                z=re.match(r"[a-zA-Z]+",b[iy[v]:])
                if (not w or not z or n==pages[0] or j>1 or not art.occurrence(n,line.text)):
                    return
                word=w[0]+piece+z[0]
                tokens=[p for p in art.pdf[n-1].get_text("words") if p[4]==word
                        and p[1]<=line.baseline<=p[3]+1 and p[0]>=line.box[0]-.5
                        and p[2]<=line.box[2]+.5 and p[2]-p[0]>.27*line.size*len(word)]
                if len(word)<7 or not word.istitle() or len(tokens)!=1:
                    return
                rule=RULES[7]
            else:
                rule=RULES[1]
        else:
            return
        pairs.append((rule,n,j,line,begin,after,piece))
    if len({q[0] for q in pairs})!=1:
        return
    rule=pairs[0][0]
    if rule==RULES[1] and (len(pairs)<2 or len({v[-1].lower() for v in pairs})!=1):
        return
    result=a
    examples=[]
    for _,n,j,line,left,right,piece in reversed(pairs):
        result=result[:left]+piece+result[right:]
        examples.append(dict(page=n, line=j, original=[left,right], restored=piece,
                             context=a[left-16:right+16]))
    if key(result)!=y:
        return
    bands,anchors=[],[]
    for _,n,j,line,*_ in pairs:
        if (n,line.text) in anchors:
            continue
        band=[line]
        if rule==RULES[2]:
            band.append(art.lines(n)[j+1])
        bands.append((n,band))
        anchors.extend((n,t.text) for t in band)
    yield Offer(rule,_updated(meta,f,rule,result),bands,anchors,"原刊摘要行内部字符丢失",
                dict(changes=examples,heading=area.get("heading"),end=area.get("endpoint")))


def _notes(meta,art,f,a,area):
    text=area["value"]
    x=key(a)
    y=key(text)
    if len(y)<100 or not 1<=len(x)-len(y)<=4:
        return
    for m in re.finditer(r"(?<=[A-Za-z가-힣.,])(\d{1,3}\))",a):
        value=m[1]
        result=a[:m.start()]+a[m.end():]
        if key(result)!=y:
            continue
        pos=len(key(a[:m.start()]))
        spot=_locate(art,area.get("pages") or [area["page"]],x,pos,len(value)-1)
        if not spot:
            continue
        n,j,line,offset=spot
        candidates=[span for span in line.spans if span.text.strip()==value
                    and span.size<.84*line.size
                    and .12*line.size<line.baseline-span.baseline<.61*line.size]
        if len(candidates)!=1 or not _support(art,n,line):
            continue
        s=candidates[0]
        yield Offer(RULES[4],_updated(meta,f,RULES[4],result),[(n,[line])],[(n,line.text)],
                    "摘要夹入小号上标注码",
                    dict(position=m.span(),marker=value,size=s.size,baseline=s.baseline,box=s.box))
        return
    pages=area.get("pages") or []
    if len(pages)!=2 or pages[1]!=pages[0]+1:
        return
    p,q=pages
    for m in re.finditer(r"(?m)^[ \t]*(\d{1,4})[ \t]*$",a):
        left,right=a[:m.start()].rstrip(),a[m.end():].lstrip()
        if key(left+right)!=y:
            continue
        marker=[t for t in art.lines(p)[-4:] if t.baseline>.82*art.pdf[p-1].rect.height
                and re.match(r"^"+m[1]+r"\b",t.text)]
        numbers=[u for u in art.units(p) if u["type"]=="Page-number" and u["main_text"].strip()==m[1]]
        prior=[t for t in art.lines(p)[-8:] if len(key(t.text))>18 and key(left).endswith(key(t.text))]
        following=[t for t in art.lines(q)[:5] if len(key(t.text))>18 and key(right).startswith(key(t.text))]
        if len(marker)!=1 or len(numbers)!=1 or len(prior)!=1 or len(following)!=1:
            continue
        prev,nxt=prior[0],following[0]
        if (abs(prev.size-nxt.size)>.6 or prev.font!=nxt.font or nxt.baseline>.24*art.pdf[q-1].rect.height
                or marker[0].size>.91*prev.size or not _support(art,p,prev) or not _support(art,q,nxt)):
            continue
        yield Offer(RULES[5],_updated(meta,f,RULES[5],left+" "+right),
                    [(p,[prev,marker[0]]),(q,[nxt])],[(p,prev.text),(q,nxt.text)],
                    "跨页连续摘要混入页脚数字",dict(page_number=m[1],unit=numbers[0]["uid"]))
        return


def _body(meta,art,f,a,area):
    if (f!="abstract_en" or not area.get("endpoint") or not area.get("heading")
            or not re.match(r"(?i)^key\s*words?",area["endpoint"]) or len(area.get("pages",[]))!=1):
        return
    b=area["value"]
    p=area["page"]
    if len(b)<240 or len(a)<len(b)+155 or not re.search(r"[.!?]\s*$",b):
        return
    lines=art.lines(p)
    ends=[j for j,r in enumerate(lines) if len(letters(r.text))>24 and letters(b).endswith(letters(r.text))]
    if len(ends)!=1:
        return
    j=ends[0]
    if j+1>=len(lines) or not re.match(r"(?i)^key\s*words?",lines[j+1].text):
        return
    if not any(re.match(r"^(?:I|Ⅰ|1)\.?\s+Introduction\b",r.text,re.I) for r in lines[j+1:j+10]):
        return
    prefix=a.split("\n")[0]
    tail=a[len(prefix):].strip()
    if (not tail or not re.search("[가-힣]{3}",tail) or re.search("[가-힣]",prefix)
            or len(prefix)<240 or not prefix.endswith((".","?","!"))
            or not key(a).startswith(key(prefix)) or len(key(b))<len(key(prefix))):
        return
    if key(b)!=key(prefix):
        changes=list(_letter(meta,art,f,prefix,area))
        if len(changes)!=1:
            return
        correction=changes[0]
        repaired=correction.changes[f]["value"]
        anchors=correction.anchors[:]
        bands=correction.bands[:]
    else:
        repaired=prefix
        anchors=[]
        bands=[]
    if key(repaired)!=key(b) or not _support(art,p,lines[j]):
        return
    region=lines[j:j+2]
    bands.append((p,region))
    anchors.extend((p,row.text) for row in region)
    yield Offer(RULES[6],_updated(meta,f,RULES[6],repaired),bands,anchors,
                "英文关键词之后的双栏正文混入独立英文摘要",
                dict(removed=tail, next_label=lines[j+1].text, start=area["heading"]))


def proposals(meta,art):
    if meta.get("abstain"):
        return
    for f in ("abstract","abstract_en"):
        a=field_text(meta,f)
        if not a or not isinstance(meta.get(f),dict):
            continue
        # The column name of the earlier reader may have followed the article's main
        # language. Only match against the actual glyphs of this field on this page.
        for lang in ("abstract","abstract_en"):
            for area in art.regions.get(lang,[]):
                if (meta[f].get("page") or 1)!=area.get("page") or not area.get("value"):
                    continue
                if not (area.get("heading") or area.get("endpoint")):
                    continue
                yield from _letter(meta,art,f,a,area)
                yield from _notes(meta,art,f,a,area)
                yield from _body(meta,art,f,a,area)
