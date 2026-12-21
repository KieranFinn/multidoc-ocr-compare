"""Restore dropped quotation marks, historical letters and damaged runs on a signed abstract page.

The page defines the glyph sequence. No dictionary of titles, authors, or subject terms is used.
"""
import re
from layoutx import printed_abstract_flow as flow
from layoutx.printed_geometry import ocr_sources
from printed.print_choice import Offer, key, letters, field_text
from printed.complete_text import _updated, _scalar

VERSION="complete_glyphs_v1"
RULES=("raised_command_for_bracket","superscript_for_book_title",
       "historical_hangul_in_summary","mixed_ocr_inside_hangul","repeated_hangul_misread",
       "duplicated_initial_syllable","counter_in_following_line")
_LEGACY={"\uf537":"\u1112\u119e","\ue99a":"\u1109\u11a1\u11a8"}
_FORMULA=re.compile(r"\$\s*\{\s*\^\s*\{\\P\}\s*([A-Z][A-Z0-9 /:\-]{5,50})\}\s*\$")


def _ink_groups(image):
    w=image.width
    ink={(i%w,i//w) for i,v in enumerate(image.samples)if v<175}
    groups=[]
    while ink:
        a=ink.pop();cc=[a];stack=[a]
        while stack:
            x,y=stack.pop()
            for j in range(x-1,x+2):
                for k in range(y-1,y+2):
                    if (j,k)in ink:
                        ink.remove((j,k));cc.append((j,k));stack.append((j,k))
        if len(cc)>=10:
            u,v=zip(*cc)
            groups.append([min(u),min(v),max(u),max(v),len(cc)])
    return sorted(groups,key=lambda p:p[1])


def _shape(glyph,parts):
    # At 72 pixels per em the two historical jamo combinations are visually distinct.
    if len(parts)!=4:return False
    if glyph=="\uf537":
        accent,bar,ring,dot=parts
        return (accent[3]<bar[1] and bar[3]<ring[1] and ring[3]<dot[1] and
                bar[2]-bar[0]>34 and 20<ring[2]-ring[0]<40 and ring[3]-ring[1]>13 and
                4<dot[2]-dot[0]<18 and 3<dot[3]-dot[1]<16 and 24<dot[0]<39)
    if glyph=="\ue99a":
        stroke,initial,dot,final=sorted(parts[:2],key=lambda z:-z[0])+parts[2:]
        return (stroke[0]>39 and stroke[3]-stroke[1]>27 and initial[2]<stroke[0] and
                initial[3]<dot[1]<final[1] and dot[2]<stroke[0] and dot[2]-dot[0]<16 and
                final[2]-final[0]>30 and final[3]-final[1]>13)
    return False


def _archaic_page(page,box):
    import fitz
    x0,y0,x1,y1=box
    evidence=[]
    for run in page.get_texttrace():
        for code,gid,(x,y),bb in run["chars"]:
            if not (x0-1<x<x1+1 and y0-1<y<y1+1):continue
            ch=chr(code)
            if ch not in _LEGACY:continue
            s=run['size']
            if (not 4<s<50 or not run['font'].lower().startswith(("hcrbatang","hcrdotum"))
                    or run['dir'][0]<.99 or not gid):return
            zone=(x,y-.9*s,x+.97*s,y+.15*s)
            scale=72/s
            tile=page.get_pixmap(matrix=fitz.Matrix(scale,scale),clip=fitz.Rect(zone),
                                 colorspace=fitz.csGRAY,alpha=False)
            components=_ink_groups(tile)
            if not _shape(ch,components):return
            evidence.append(dict(code=hex(code),font=run["font"],gid=gid,clip=zone,
                                 printed=_LEGACY[ch],components=components))
    return evidence


def _archaic(meta,art,f,old,seq,b):
    if (len(seq)!=1 or not seq[0].heading or "‘’" not in old or "‘ㆍ’" not in b or
        old.count("‘’")!=1 or b.count("‘ㆍ’")!=1 or not any(c in b for c in _LEGACY) or
        set(re.findall(r"[\ue000-\uf8ff]",b))-set(_LEGACY)):return
    n=seq[0].page
    marks=_archaic_page(art.pdf[n-1],seq[0].box)
    if not marks or len(marks)!=sum(b.count(c)for c in _LEGACY):return
    if not any("‘ㆍ’"in text for rows in ocr_sources(art.units(n)).values()for _,text in rows):return
    # Never use the commercial font's opaque code as text. At each affected
    # position the OCR must have read a Hangul syllable, not another word.
    candidate=old.replace("‘’","‘ㆍ’")
    src,idx=_scalar(candidate)
    ref=[s for c in b for s in ([c]if c in _LEGACY else list(key(c)))]
    if len(src)!=len(ref):return
    replacements=[];repeated={}
    for i,(x,y) in enumerate(zip(src,ref)):
        if x==y:continue
        if not re.fullmatch("[가-힣]",x):return
        if y in _LEGACY:
            if repeated.setdefault(y,x)!=x:return
        elif (i+1>=len(ref)or ref[i+1]not in _LEGACY or
              not re.fullmatch("[가-힣]",y)or abs(ord(x)-ord(y))%28 or
              (ord(x)-0xac00)//588!=(ord(y)-0xac00)//588):return
        replacements.append((idx[i],_LEGACY.get(y,y)))
    for start,val in reversed(replacements):candidate=candidate[:start]+val+candidate[start+1:]
    if key(candidate)!=key("".join(_LEGACY.get(c,c)for c in b)):return
    anchors=[]
    for row in seq[0].rows:
        if re.search(r"[\ue000-\uf8ff]|‘ㆍ’",row.text):
            word=max(re.findall(r"[가-힣 ]+",row.text),key=lambda s:len(letters(s)),default='')
            if len(letters(word))<5 or not art.occurrence(n,word):return
            anchors.append((n,word))
    if not anchors:return
    return Offer(RULES[2],_updated(meta,f,RULES[2],candidate),[(n,seq[0].rows)],anchors,
                 "古韩文字母在引号内脱落，私用字形被识别成现代音节",
                 dict(page=n,marks=marks,heading=seq[0].heading,endpoint=seq[0].endpoint,
                      original_codes=list(map(hex,map(ord,re.findall(r"[\ue000-\uf8ff]",b))))))


def _quotes(art,old,parts,b):
    if len(_FORMULA.findall(old))>=2:
        tokens=_FORMULA.findall(old)
        printed=re.findall("『([^』]+)』",b)
        if len(tokens)!=len(printed)or any(key(a)!=key(x)for a,x in zip(tokens,printed)):return
        candidate=_FORMULA.sub(lambda m:"『"+m[1].strip()+"』",old)
        candidate=re.sub(r"』,\s+and\s+『","』 and 『",candidate) if "』 and 『" in b else candidate
        if re.sub(r"\s","",candidate)!=re.sub(r"\s","",b):return
        for a in tokens:
            votes={ch for p in parts for ch,rows in ocr_sources(art.units(p.page)).items()
                    for _,raw in rows for s in re.findall("『([^』]+)』",raw)if key(s)==key(a)}
            sequences={ch for p in parts for ch,rows in ocr_sources(art.units(p.page)).items()
                       if any(key(a)in key(raw)for _,raw in rows)}
            if not votes or len(sequences)<2:return
        candidate=re.sub(r"[ ]{2,}『"," 『",candidate)
        return RULES[0],candidate,"书名号误转成上标公式，连续编号的括号起止均可复核"
    if old.count("⁸")>=2 and "『"not in old and "』"not in old:
        z=re.findall("『([^』]{4,72})』",b)
        if len(z)!=old.count("⁸") or len(set(z))!=1 or old.count("⁸"+z[0])!=len(z):return
        channels=ocr_sources(art.units(parts[0].page))
        if not any(sum(s.count("『"+z[0]+"』")for _,s in rows)>=len(z) for rows in channels.values()):return
        if sum(key(b) in key("".join(s for _,s in rows))for rows in channels.values())<2:return
        if len(parts)!=1 or not b.endswith("."):return
        return RULES[1],b,"重复书名的引号被读成上标数字，完整引文与同一摘要的两路全文一致"


def _counter(article,old,parts,b):
    if len(parts)!=1:return
    a=key(old);z=key(b)
    aa=re.sub(r"[0-9]","",a);zz=re.sub(r"[0-9]","",z)
    if aa!=zz or a==z or re.findall(r"\d+",a)!=re.findall(r"\d+",z):return
    shifts=[(x,y)for x,y in zip(re.finditer(r"\d+",a),re.finditer(r"\d+",z))
            if x.start()!=y.start()]
    if len(shifts)!=1:return
    x,y=shifts[0]
    if x.start()-y.start() not in range(5,45)or len(x[0])!=1:return
    if not re.search(r"\d개",b)or not z[y.end():].startswith("개"):return
    if not re.search(r"[,，]\s*"+x[0]+r"[가-힣]",old):return
    n=parts[0].page
    rows=parts[0].rows
    if any(not re.fullmatch(r"[가-힣0-9A-Za-z\s.,:;()/‘’“”%-]+",r.text)for r in rows):return
    for t in [z[y.start()-7:y.end()+7],z[x.start()-7:x.end()+7]]:
        if len(t)<14 or sum(t in key("".join(s for _,s in seq))for seq in ocr_sources(article.units(n)).values())<2:return
    return RULES[6],b,"数字量词在断行后移位，两个位置均有原刊和双通道支持"



def _hangul(art,old,parts,b):
    # Only substitute an isolated Hangul syllable on a fixed character axis.
    # Latin sequences are eligible only when trapped between two Hangul syllables.
    masked=re.sub(r"(?<=[가-힣])[a-zA-Z]{2,4}(?=[가-힣])","\ufffc",old)
    axis=[(u,i) for i,c in enumerate(masked)for u in (c if c=="\ufffc" else key(c))]
    target=key(b)
    if len(axis)!=len(target)or len(axis)<170:return
    diff=[(i,pos,c,t)for i,((c,pos),t)in enumerate(zip(axis,target))if c!=t]
    if not 1<=len(diff)<=10:return
    if any(i<6 or i>=len(axis)-6 or not re.fullmatch(r"[가-힣一-龥\ufffc]",c)
           or not re.fullmatch(r"[가-힣]",t) for i,pos,c,t in diff):return
    if any(c=="\ufffc"or '\u4e00'<=c<='\u9fff'for i,pos,c,t in diff):
        rule=RULES[3];reason="韩文词中混入异文字形，整段重读及对应行与原刊一致"
    elif len(diff)>=4 and any(sum(c==q and t==z for _,_,q,z in diff)>=2 for _,_,c,t in diff):
        rule=RULES[4];reason="同一音节被多次混读，原刊各行有独立字形支持"
    elif (len(diff)==1 and any(t==axis[i-1][0]or t==axis[i+1][0]or
             c in (axis[i-2][0],axis[i-1][0],axis[i+1][0],axis[i+2][0])for i,pos,c,t in diff)):
        rule=RULES[5];reason="相邻音节同化，独立排印字与多通道整句一致"
    else:return
    if re.search(r"[\ufffd\ue000-\uf8ff]",b):return
    old_copy=list(masked)
    for i,pos,c,t in diff:
        old_copy[pos]=t
    text="".join(old_copy)
    if key(text)!=target:return
    # Keep the exact range sign only with the same numeric span in both readings.
    for a0,b0 in re.findall(r"(\d+)\s*∼\s*(\d+)",b):
        text=re.sub(r"(?<!\d)("+a0+r"\s*)~(?=\s*"+b0+r"(?!\d))",r"\1∼",text)
    if "$" in text and "$" not in b:
        stripped=re.sub(r"\$([a-zA-Z]\s*(?:<=?|>=?|=|≤|≥)\s*\d+(?:[.]\d+)?)\$",r"\1",text)
        if (re.sub(r"\s","",stripped)==re.sub(r"\s","",b) and
            all(re.sub(r"\s","",m) in re.sub(r"\s","",art.pdf[p.page-1].get_text())
                for p in parts for m in re.findall(r"\$([^$]+)\$",text))):
            text=stripped
    for i,pos,c,t in diff:
        hits=[(p.page,r)for p in parts for r in p.rows if len(key(r.text))>=13 and
              target.count(key(r.text))==1 and target.index(key(r.text))<=i<
                  target.index(key(r.text))+len(key(r.text))]
        if len(hits)!=1:return
        n,row=hits[0]
        page=art.pdf[n-1]
        s=key(row.text)
        if (key(page.get_text()).count(s)!=1 or
            key("".join(w[4]for w in page.get_text("words"))).count(s)!=1):return
        if len(art.occurrence(n,row.text))<(2 if rule==RULES[5]else 1):return
    return rule,text,reason


def _resolve(meta,art,f,a,area):
    frames=[q for q in flow._read(art.pdf)if q[0][0].page==area['page']and q[1]==area['value']]
    if len(frames)!=1:return
    parts,b=frames[0]
    if len(parts)>2 or not parts[-1].endpoint:return
    if any(c in b for c in _LEGACY):
        return _archaic(meta,art,f,a,parts,b)
    result=flow._evidence((("whole","closed_summary"),parts,b),art.units)
    if not result:return
    b,proof=result
    if key(a)==key(b)or not b.endswith((".","!","?","。")):return
    if _FORMULA.search(a) or "⁸"in a:
        parsed=_quotes(art,a,parts,b)
    elif not re.search("[가-힣]",b):return
    else:
        parsed=_hangul(art,a,parts,b) or _counter(art,a,parts,b)
    if not parsed:return
    rule,chosen,reason=parsed
    anchors=[];blocks=[]
    for p in parts:
        rows=[]
        for r in p.rows:
            s=key(r.text)
            if not s or s in key(a):continue
            if _LEGACY.keys() & set(r.text):return
            if len(letters(r.text))<5 or not art.occurrence(p.page,r.text):return
            rows.append(r)
            anchors.append((p.page,r.text))
        if rows:blocks.append((p.page,rows))
    if not anchors:return
    if rule in (RULES[3],RULES[4],RULES[5]) and not any(
            key(b) in key("".join(s for _,s in entries))
            for p in parts for entries in ocr_sources(art.units(p.page)).values()):
        if not all(len(art.occurrence(n,t))>=2 for n,t in anchors):return
    proof["anchors_changed"]=anchors
    return Offer(rule,_updated(meta,f,rule,chosen),blocks,anchors,reason,proof)


def proposals(meta,art):
    if meta.get("abstain"):return
    for f in ("abstract","abstract_en"):
        if not isinstance(meta.get(f),dict):continue
        old=field_text(meta,f)
        a=key(old);p=meta[f].get("page")or 1
        if not old or len(a)<170:continue
        options=art.regions.get(f,[])
        if len(options)!=1:continue
        area=options[0];new=area["value"];b=key(new)
        if (not b or area['page']!=p or not area.get('endpoint') or a==b or
            a[:12]!=b[:12]or a[-12:]!=b[-12:]or abs(len(a)-len(b))>12):continue
        if not (re.search(r"[\u4e00-\u9fff⁸가-힣]",old)or _FORMULA.search(old)):continue
        if (len(a)!=len(b) and not (_FORMULA.search(old)or "⁸"in old or
                re.search(r"(?<=[가-힣])[a-zA-Z]{2,4}(?=[가-힣])",old)or
                any(c in new for c in _LEGACY))):continue
        if item:=_resolve(meta,art,f,old,area):yield item

