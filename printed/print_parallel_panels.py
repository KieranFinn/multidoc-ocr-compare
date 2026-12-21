"""Read the independent Korean panel on foreign-language papers.

Additional evidence only. The primary title and English title remain independently
addressable, and a Korean panel never supplies text to an English field.
"""
import re
from layoutx import printed_title_bands as title
from layoutx import printed_abstract_flow as abst
from printed.print_choice import field_text, key

RULES=("parallel_korean_heading","parallel_korean_summary")


def _acceptable(t):
    return (t.size>=11.55 and len(key(t.text))>=2 and
            title._KO.search(t.text) and not title._BIB.search(t.text)
            and not title._label(t.text) and not title._EXCLUDE.search(t.text)
            and not title._ORG.search(t.text) and not title._JOURNAL.search(t.text)
            and not title._CONTROL.search(t.text))


def _same_band(cols,v,width):
    h=cols[0];p=cols[-1]
    if not _acceptable(v):return False
    if not (p.size*.86<=v.size<=p.size*1.05 and h.size*.86<=v.size<=h.size*1.05):return False
    if abs(p.size-v.size)>.045*p.size and not (p.text.endswith((':','：'))or title._SUB.match(v.text)):
        return False
    return (.89*p.size<=v.baseline-p.baseline<=2.15*p.size and
            title._aligned(p,v,width))


def _groups(lines,width,height):
    """Only return a run terminated by a distinct line at an author-sized font."""
    seen=set()
    for j,r in enumerate(lines[:16]):
        if r.baseline>height*.56 or j in seen or not _acceptable(r) or r.size<11.9:continue
        if abs(r.center-width/2)>.15*width:continue
        block=[r];seen.add(j);k=j+1
        while k<len(lines)and _same_band(block,lines[k],width):
            block.append(lines[k]);seen.add(k);k+=1
        if not 1<=len(block)<=4:continue
        if any(title._name(z.text)and len(key(z.text))<7 for z in block[:1]):continue
        if len(key("".join(z.text for z in block)))<10:continue
        if k<len(lines) and lines[k].size<.55*r.size and re.fullmatch("[0-9*†]+",lines[k].text):k+=1
        if k>=len(lines):continue
        credit=lines[k]
        if (not 1.02<= (credit.baseline-block[-1].baseline)/block[-1].size<=4.95
                or credit.size>r.size*.95 or len(key(credit.text))>99
                or abst._label(credit) or title._BIB.search(credit.text)):continue
        two=(k+1<len(lines) and abs(credit.baseline-lines[k+1].baseline)<.3*r.size and
             credit.box[2]<lines[k+1].box[0] and
             all(2<=len(key(u.text))<=5 and title._lang(u.text)=="ko"for u in lines[k:k+2]) and
             any(title._ORG.search(u.text)for u in lines[k+2:k+7]))
        if not two and not any(title._label(u.text) or abst._label(u)=="start"for u in lines[:k+9]):
            if not any(u.size>=r.size*.77 and not title._KO.search(u.text) and
                       len(title._WORD.findall(u.text))>=4 and not title._BIB.search(u.text)
                       for u in lines[:k+8]):continue
        chunks=[];marks=[]
        for x in block:
            t,m=title._row_text(x)
            chunks.append(x.text if key(t)==key(x.text) and not x.text.endswith(('*','†','‡')) else t)
            marks.extend(m)
        text=" ".join(chunks)
        if re.search(r"[:：]\s*$",text) or text.count("(")!=text.count(")"):continue
        yield block,credit,text,marks


def _spacing(art,n,text,rows):
    # Transfer spaces only, using two equal OCR votes over the literal Korean phrase.
    breaks={}
    for ch,units in title.ocr_sources(art.units(n)).items():
        for _,record in units:
            t=re.sub(r"<[^>\n]{1,15}>","",record)
            points=[(i,k)for i,c in enumerate(t)for k in key(c)]
            seq="".join(c for i,c in points)
            x=key(text)
            if seq.count(x)!=1:continue
            a=seq.index(x);chars=[i for i,c in points[a:a+len(x)]]
            if any(i==j for i,j in zip(chars,chars[1:])):continue
            breaks[ch]={j for j,(i,k)in enumerate(zip(chars,chars[1:]),1)
                        if any(z.isspace() for z in t[i+1:k])}
            break
    if len(breaks)<2:return text
    x=key(text)
    joins=set()
    pos=0
    for row in rows[:-1]:
        pos+=len(key(title._row_text(row)[0]))
        joins.add(pos)
    answer=[];nkey=0
    for i,c in enumerate(text):
        yes=sum(nkey in s for s in breaks.values())
        if c==" "and nkey in joins and i and i+1<len(text)and not yes and (
            title._KO.fullmatch(text[i-1]) and title._KO.fullmatch(text[i+1])):
            continue
        if (yes>=2 and yes>len(breaks)/2 and i and title._KO.fullmatch(text[i-1])
            and title._KO.fullmatch(c)):answer.append(" ")
        answer.append(c);nkey+=len(key(c))
    result="".join(answer)
    return result if key(result)==x else text


def _read_title(art,n):
    page=art.pdf[n-1];lines=abst.prose_lines(page)
    for block,credit,text,marks in _groups(lines,page.rect.width,page.rect.height):
        if any(key(u.text)not in key(art.reread(n,u)) for u in block):continue
        per_line=[art.occurrence(n,t.text)for t in block]
        full=art.occurrence(n,text)
        if not full and not all(per_line):continue
        clean=_spacing(art,n,text,block)
        yield dict(rule=RULES[0],page=n,text=clean,raw=text,rows=[r.record()for r in block],
                 boundary=credit.record(),marks=marks,ocr=per_line,full=full)


def _read_summary(art,area):
    text=area["value"];n=area["page"]
    if (not text or abst._language(text)!="ko" or len(key(text))<150
            or (area.get("pages")or [n])!=[n] or not abst._END.search(text)):return
    lines=abst.prose_lines(art.pdf[n-1])
    windows=[]
    for i,line in enumerate(lines):
        if not key(text).startswith(key(line.text)) or len(key(line.text))<9:continue
        cur=""
        for k,r in enumerate(lines[i:],i):
            cur+=key(r.text)
            if not key(text).startswith(cur):break
            if cur==key(text):
                windows.append((i,k+1))
                break
    if len(windows)!=1:return
    i,k=windows[0];rows=lines[i:k]
    if len(rows)<4 or not i or k==len(lines):return
    if any(abst._label(x) in ("body","terms","foot")for x in rows):return
    labels=[u.text for u in lines[:i] if abst._label(u)=="start"]
    terms=[u.text for u in lines[k:k+3] if abst._label(u)=="terms" or re.match(r"^주\s*제\s*어",u.text)]
    if not terms:return
    start=art.occurrence(n,rows[0].text);end=art.occurrence(n,rows[-1].text)
    if not start or not end:return
    return dict(rule=RULES[1],page=n,text=text,rows=[u.record()for u in rows],
                heading=labels,preceding=lines[i-1].record(),terms=terms,ocr=[start,end])


def readings(meta,art,*,disabled=()):
    result={}
    a=field_text(meta,"title");b=field_text(meta,"title_en")
    if not a or key(a)!=key(b)or title._lang(a)!="latin":return result
    regions=[v for v in art.regions.get("abstract",())if abst._language(v.get("value")or"")=="ko"]
    windows={1}
    windows.update(v['page']for v in regions)
    windows.update(v["page"]for v in art.regions.get("title",()) if title._lang(v['value'])=="ko")
    if RULES[0] not in disabled:
        candidates=[v for n in sorted(windows) if 1<=n<=art.count for v in _read_title(art,n)]
        if len(candidates)==1:result["title"]=candidates[0]
    if RULES[1] not in disabled and len(regions)==1:
        k=field_text(meta,"abstract")
        if (k and (not field_text(meta,"abstract_en")or key(k)==key(field_text(meta,"abstract_en"))) and abst._language(k)=="latin"
                and 1<=regions[0]["page"]<=art.count):
            if reading:=_read_summary(art,regions[0]):result["abstract"]=reading
    return result
