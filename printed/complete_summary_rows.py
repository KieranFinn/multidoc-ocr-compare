"""Re-read a summary across an embedded change of face and verify single OCR word expansions.

The original order and all surrounding characters are kept verbatim. An independently
typeset window is necessary. No dictionary corrections or translation.
"""
import re
from statistics import median

from layoutx import printed_abstract_flow as flow
from printed.print_choice import Offer, field_text, key
from printed.complete_typelines import _hangul, _visual
from printed.complete_text import _updated

VERSION = "complete_summary_rows_v1"
RULES = ("summary_mixed_face", "summary_extra_letter", "summary_expanded_word", "summary_heading_rule")


def _recheck(art, n, row):
    page = art.pdf[n-1]
    text = key(row.text)
    if len(text)<12 or key(page.get_text()).count(text)!=1:
        return
    if key("".join(x[4] for x in page.get_text("words"))).count(text)!=1:
        return
    if text not in key(art.reread(n,row)):
        return
    view = _visual(page.get_texttrace(),row)
    votes = art.occurrence(n,row.text)
    if view and votes:
        return dict(page=n,visible=view,channels=sorted(votes))


def _same_run(rows):
    if len(rows)<6 or not any(re.search("[a-zA-ZÀ-ž]{3}",r.text) for r in rows):
        return False
    base = median(r.size for r in rows)
    left = median(r.box[0] for r in rows)
    step = median(b.baseline-a.baseline for a,b in zip(rows,rows[1:]))
    if not 1.1*base<step<2.2*base:
        return False
    if any(abs(r.box[0]-left)>2*base or not .83*base<=r.size<=1.08*base or
           flow._label(r) or flow._NOISE.search(r.text) for r in rows):
        return False
    if any(abs(b.baseline-a.baseline-step)>.23*base for a,b in zip(rows,rows[1:])):
        return False
    small=[r for r in rows if r.size<.96*base]
    return bool(small) and all(re.search("[a-zA-ZÀ-ž]{3}",r.text) for r in small)


def _mixed(meta,art,f,a,n,region):
    # Mixed-font opening clauses sometimes leave only the bottom run in region.
    x=key(a)
    if not (region.get("endpoint") and len(x)>=200 and
            30<=len(x)-len(key(region["value"]))<len(x)*.45 and
            key(region["value"])[-22:]==x[-22:] and flow._language(a)=="ko"):
        return
    lines=flow.prose_lines(art.pdf[n-1])
    bounds=[(i,flow._label(r))for i,r in enumerate(lines) if flow._label(r)]
    pairs=[(i,j)for (i,s),(j,t) in zip(bounds,bounds[1:]) if s=="start"and t=="terms"
           and 7<=j-i<=55 and key(lines[j].text)==key(region["endpoint"])
           and not key(flow._START.sub("",lines[i].text,1))]
    if len(pairs)!=1:return
    i,j=pairs[0]
    head,last=lines[i],lines[j];rows=lines[i+1:j]
    if not _same_run(rows) or not flow._END.search(rows[-1].text):return
    text=flow._join(rows);y=key(text)
    if not y.endswith(key(region["value"])) or len(x)!=len(y) or x==y:return
    candidate=_hangul(a,text,last.text)
    if not candidate:return
    _,v,_,proof=candidate
    if len(proof.get("syllables",()))!=1 or key(v)!=y:return
    novel=[r for r in rows if key(r.text) not in x]
    if len(novel)!=1 or not (witness:=_recheck(art,n,novel[0])):return
    if len(witness["channels"])<2:return
    # Every row, including the small-font insertion, must be separately attested.
    if any(not art.occurrence(n,r.text) or key(r.text) not in key(art.reread(n,r))
           for r in (head,*rows,last)):return
    trace=art.pdf[n-1].get_texttrace()
    if any(not _visual(trace,r)for r in rows):return
    proof.update(heading=head.text,endpoint=last.text,verified_lines=[witness],
                 recovered_opening=rows[0].text,initial_block=region["value"])
    return Offer(RULES[0],_updated(meta,f,RULES[0],v),[(n,[head,*rows,last])],
                 [(n,r.text)for r in (head,rows[0],novel[0],rows[-1],last)],
                 "混排外文换字号造成摘要开头另成块，按标签间相同行距复原整段并核实词内韩文异读",proof)


def _expansion(a,b):
    def words(t):return list(re.finditer(r"[A-Za-z]+|\d+",t))
    src,dst=words(a),words(b)
    if len(dst)<55 or len(src)-len(dst) not in (0,1):return
    if any(key(s)!=key("".join(v[0]for v in ws)) for s,ws in ((a,src),(b,dst))):return
    i=next((i for i,(x,y)in enumerate(zip(src,dst))if x[0]!=y[0]),None)
    if i is None or not 4<i<len(dst)-4:return
    skip=len(src)-len(dst)
    if any(x[0]!=y[0]for x,y in zip(src[i+skip+1:],dst[i+1:])):return
    u=src[i+skip][0];v=dst[i][0]
    if not (3<=len(v)<=20 and u.islower()and v.islower()and
             u[:2]==v[:2] and v.isalpha() and u.isalpha()):return
    if skip:
        if (len(src[i][0])!=1 or not src[i][0].islower()or len(u)!=len(v) or
                u[:-1]!=v[:-1] or u[-1]==v[-1] or a[src[i].end():src[i+1].start()]!=" "):return
        rule=RULES[2]
    else:
        if len(u)!=len(v)+1 or not any(u[:k]+u[k+1:]==v for k in range(2,len(u))):return
        rule=RULES[1]
    start,end=src[i].start(),src[i+skip].end()
    if any((s[x.start()-1:x.start()]!=" " or s[y.end():y.end()+1]not in {" ",","})
           for s,x,y in ((a,src[i],src[i+skip]),(b,dst[i],dst[i]))):return
    new=a[:start]+v+a[end:]
    if key(new)!=key(b):return
    return rule,new,dict(index=i,before=a[start:end],printed=v)


def _expanded(meta,art,f,a,n,region):
    b=region["value"]
    if not re.fullmatch(r"""[A-Za-z\d\s()[\]'’‘“”.,\-;:&!?%/"–—]+""",a):return
    if not (len(key(a))==len(key(b))+1 and region.get("endpoint") and
            key(a)[:22]==key(b)[:22]and key(a)[-22:]==key(b)[-22:] and b.endswith(".")):return
    edit=_expansion(a,b)
    if not edit:return
    rule,v,proof=edit
    frames=[seq for seq,text in flow._read(art.pdf)if text==b and seq[0].page==n]
    if len(frames)!=1:return
    seq=frames[0]
    if (len(seq)>2 or not flow._STOP.match(seq[-1].endpoint or "") or
        (len(seq)>1 and seq[1].page!=n+1)):return
    if any(not art.occurrence(t.page,t.text) for t in seq):return
    confirmation=flow._evidence((("whole","closed_summary"),seq,b),art.units)
    if not confirmation or key(confirmation[0])!=key(b):return
    if key("".join(row.text for t in seq for row in t.rows))!=key(v):return
    novel=[(t,row) for t in seq for row in t.rows if key(row.text)not in key(a)]
    if len(novel)!=1:return
    piece,row=novel[0]
    if not re.search(r"\b"+re.escape(proof["printed"])+r"\b",row.text):return
    r=_recheck(art,piece.page,row)
    if not r or not set(r["channels"]).intersection(art.occurrence(piece.page,piece.text)):return
    proof.update(verified_lines=[r],heading=seq[0].heading,endpoint=seq[-1].endpoint,
                 pages=[t.page for t in seq],region=[t.box for t in seq])
    bands=[];anchors=[]
    for t in seq:
        group=[q for q in t.rows if q in (t.rows[0],t.rows[-1],row)]
        bands.append((t.page,group));anchors.extend((t.page,q.text)for q in group)
    return Offer(rule,_updated(meta,f,rule,v),bands,anchors,
            "封闭摘要内识别比印刷词形多字，逐字形和整段识别互证，保留原刊写法",proof)


def proposals(meta,art):
    if meta.get("abstain"):return
    for f in ("abstract","abstract_en"):
        if not isinstance(meta.get(f),dict):continue
        a=field_text(meta,f)
        if len(a)<230 or not a.endswith("."):continue
        n=meta[f].get("page")or 1
        areas=[r for r in art.regions.get(f,())if r.get("endpoint") and r.get("page")==n]
        if len(areas)!=1 or not 1<=n<=art.count:continue
        if key(areas[0]["value"])==key(a):
            if a.startswith(("|","│"))and (offer:=_rule(meta,art,f,a,n,areas[0])):yield offer
            continue
        choose=_mixed if re.search("[가-힣]",a) else _expanded
        if offer:=choose(meta,art,f,a,n,areas[0]):yield offer


def _edge_punct(before,printed):
    bar=re.match(r"^[|│][ \t]*\r?\n",before)
    if not bar:return
    text=before[bar.end():]
    if not text or not text[0].isalnum()or re.search(r"[|│]",text):return
    compact=lambda v:re.sub(r"\s","",v)
    if compact(text)==compact(printed):return text
    if (text.count("(")!=1 or text.count(")")!=1 or "<"in text or ">"in text or
            not re.search(r"\([가-힣0-9 ]{2,26}\)",text)):return
    revised=text.replace("(","<").replace(")",">")
    if compact(revised)==compact(printed):return revised


def _rule(meta,art,f,a,n,area):
    from layoutx.printed_geometry import ocr_sources
    v=_edge_punct(a,area["value"])
    if (not v or not area["heading"]or not area["endpoint"] or
          flow._language(v)!="ko"or (area.get("pages") or [n])!=[n] or
          not re.fullmatch(r"(?:국문)?(?:요약|초록)",key(area["heading"]))):return
    page=art.pdf[n-1];ls=flow.prose_lines(page)
    places=[i for i,t in enumerate(ls) if key(t.text)==key(area["heading"])]
    ends=[i for i,t in enumerate(ls)if key(t.text)==key(area["endpoint"])]
    if len(places)!=1 or len(ends)!=1 or not 6<=ends[0]-places[0]<=44:return
    band=ls[places[0]:ends[0]+1]
    head,last=band[0],band[-1];rows=band[1:-1]
    if (flow._label(head)!="start" or flow._label(last)!="terms" or
            key("".join(r.text for r in rows))!=key(v) or
            not 1.12*head.size<rows[0].baseline-head.baseline<3.7*head.size or
            abs(head.center-page.rect.width/2)>.12*page.rect.width or
            any(abs(t.size-rows[0].size)>.08*rows[0].size for t in rows)):return
    if any(key(t.text)not in key(art.reread(n,t))for t in rows):return
    if not all(art.occurrence(n,t.text)for t in (rows[0],rows[-1],last)):return
    scans=ocr_sources(art.units(n));close={};heading={}
    for ch,records in scans.items():
        for uid,s in records:
            raw=re.sub(r"(?i)</?(?:sub|sup)>","",s).replace("〈","<").replace("〉",">")
            if re.search(r"요약\s*[|│]\s*\n|초록\s*[|│]\s*\n",raw)and key(v)[:30]in key(raw):
                heading[ch]=uid
            if re.sub(r"\s","",v)in re.sub(r"\s","",raw):
                close[ch]=uid
    if not close or not heading or len(set(close)|set(heading))<2:return
    proof=dict(heading=head.text,endpoint=last.text,bar=heading,typeset=close)
    return Offer(RULES[3],_updated(meta,f,RULES[3],v),[(n,band)],
                 [(n,r.text)for r in (rows[0],rows[-1],last)],
                 "摘要标签的装饰竖线被识别成首行，按印刷标签、正文与关键词边界复原原有文字和括号",proof)
