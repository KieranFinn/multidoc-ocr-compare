"""A keyword continuation needs another printed band with the same style and a final boundary."""
import re

from printed.complete_terms import top_level
from printed.print_choice import Offer, normalize, key

VERSION="complete_term_bands_v1"
RULES=("boxed_term_last_line","hanging_preposition_overleaf","term_list_before_imprint",
       "parallel_term_page_end","term_after_isolated_label","term_hanging_han_glosses")

LABEL=re.compile(r"(?i)^(【)?key\s*words?\s*[:：]\s*(.+)$")
DANGLING=re.compile(r"(?i)\b(?:of|and|or|in|to|as|from|for|by|with|without|on|at)$")
MARK=re.compile(r"(?i)\b(?:accepted|received|revised)\b|게재|심사|투고")
JOURNAL=re.compile(r"(?i)(?:19|20)\d\d\W+Vol\.\s*\d+\s+No\.\s*\d+\.?$")


def _same(x,y):
    return x.font==y.font and abs(x.size-y.size)<.21


def _keys(items):
    return [key(t) for t in items]


def _valid(parts):
    return (parts and len(set(_keys(parts)))==len(parts) and
            all(2<=len(key(s))<=110 and not re.search(r"(?i)https?://|@|www\.|[\uac00-\ud7a3]",s)for s in parts))


def _previous(lines,i,tag):
    start=lines[i]
    band=[start]
    for line in lines[i+1:i+6]:
        if (not _same(start,line) or not .75*start.size<line.baseline-band[-1].baseline<2.15*start.size
                or not -.35*start.size<line.box[0]-start.box[0]<9*start.size
                or re.search(r"[가-힣]",line.text) or LABEL.match(line.text)):
            break
        band.append(line)
        if tag[1] and line.text.endswith("】"):
            break
    return band," ".join([tag[2]]+[normalize(t.text)for t in band[1:]])


def _turn(art,n,band,text,terms):
    if not (n<art.count and len(band)>=2 and DANGLING.search(text) and
            band[-1].baseline>art.pdf[n-1].rect.height*.74 and
            abs(band[-1].box[2]-band[-2].box[2])<1.5*band[-1].size):
        return
    old=top_level(text)
    if not old or _keys(terms)!=_keys(old):
        return
    rows=art.lines(n+1)
    last=band[-1]
    for j,q in enumerate(rows[:2]):
        if (not _same(last,q) or abs(last.box[0]-q.box[0])>1.2*last.size
                or q.baseline>art.pdf[n].rect.height*.22 or q.box[2]>last.box[2]+last.size
                or not re.fullmatch(r"[A-Za-z][A-Za-z\- ]{1,42},\s*[A-Za-z][A-Za-z\- ]{1,48}",normalize(q.text))
                or j+1>=len(rows) or len(art.occurrence(n+1,q.text))<2
                or j and (rows[0].size>=q.size or not re.search(r"\d",rows[0].text))):
            continue
        note=rows[j+1]
        if not(MARK.search(note.text) and note.size<q.size and note.baseline-q.baseline>2*q.size):
            continue
        new=top_level(text+" "+normalize(q.text))
        if not _valid(new) or len(new)!=len(old)+1 or _keys(new[:-2])!=_keys(terms[:-1]):
            continue
        if not key(new[-2]).startswith(key(terms[-1])) or key(new[-2])==key(terms[-1]):
            continue
        return Offer(RULES[1],{"keywords_en":terms[:-1]+new[-2:]},[(n,band),(n+1,[q])],
            [(n,terms[-1]),(n+1,q.text)],"关键词在介词或连词后跨页，首行悬挂缩进延续至投稿记录之前",
            dict(last=last.record(),following=note.record(),same_font=True,restored=new[-2:]))


def _boxed(art,n,band,text,terms):
    if not (len(band)>=2 and text.endswith("】") and text.count("】")==1 and
            text.count("【")==0 and ","in text and band[0].box[0]<band[-1].box[0]
            and all(abs(t.box[0]-band[-1].box[0])<3 for t in band[1:])):
        return
    printed=top_level(text[:-1])
    if not (_valid(printed) and len(printed)==len(terms)+1 and
            _keys(terms)==_keys(printed[:-1]) and key(printed[-1]).endswith(key(band[-1].text))
            and key(printed[-1])!=key(band[-1].text) and len(art.occurrence(n,printed[-1]))>=2):
        return
    return Offer(RULES[0],{"keywords_en":terms+[printed[-1]]},[(n,band)],[(n,terms[-1]),(n,printed[-1])],
                 "方头括号内最后一项跨行，上轮在首行末尾过滤了未闭合词项",
                 dict(physical_terms=printed,indent=round(band[-1].box[0]-band[0].box[0],2)))


def _glosses(art,n,band,lines,i,text,terms):
    if (len(band)<3 or len(terms)<3 or len(lines)<=i+len(band)
            or not MARK.search(lines[i+len(band)].text) or band[1].box[0]-band[0].box[0]<band[0].size
            or any(abs(t.box[0]-band[1].box[0])>1.0 for t in band[2:])):
        return
    printed=top_level(re.sub(r"(?<=[一-龥])\s+(?=[一-龥])","",text))
    beginning=LABEL.match(normalize(band[0].text))
    initial=top_level(beginning[2])
    if (not _valid(printed) or len(printed)<=len(terms) or not initial or _keys(initial)!=_keys(terms)
            or _keys(printed[:len(terms)-1])!=_keys(terms[:-1]) or
            not key(printed[len(terms)-1]).startswith(key(terms[-1]))):
        return
    tail=printed[len(terms)-1:]
    if not all(re.fullmatch(r"[^()]+[(][一-龥]{2,16}[)]",p)and len(art.occurrence(n,p))>=2 for p in tail):
        return
    return Offer(RULES[5],{"keywords_en":terms[:-1]+tail},[(n,band)],[(n,p)for p in tail],
                 "悬挂缩进的英文关键词与汉字括注跨行，双语释文在收稿行之前闭合",
                 dict(unbroken_terms=printed,stop=lines[i+len(band)].record()))


def _imprint(art,rows,terms,peer):
    if not (peer and 3<=len(peer)<len(terms) and terms[:len(peer)]==peer
            and JOURNAL.search(terms[-1]) and len(terms)-len(peer)>=2):
        return
    for i,q in enumerate(rows):
        match=LABEL.match(normalize(q.text))
        if not match or match[1] or q.box[0]<.2*art.pdf[0].rect.width:
            continue
        matches=[t for t in rows[i+1:i+6]if _same(q,t) and 0<t.baseline-q.baseline<2.0*q.size
                 and t.box[0]>=q.box[0] and t.text.endswith(",")]
        if len(matches)!=1:continue
        last=matches[0]
        full=top_level((match[2]+" "+normalize(last.text)).rstrip(", "))
        if not full or _keys(full)!=_keys(peer):continue
        tail=" ".join(terms[len(peer):])
        bad=[t for t in rows if key(t.text)==key(tail)and t.baseline>last.baseline+5*last.size
             and t.size+1<q.size and t.box[0]+5*q.size<q.box[0]]
        if len(bad)==1 and len(art.occurrence(1,tail))>=2:
            return Offer(RULES[2],{"keywords":terms[:len(peer)]},[(1,[q,last])],[(1,q.text),(1,last.text)],
                         "原刊关键词右栏已经结束，后串是左下方独立期刊卷期页脚",
                         dict(imprint=bad[0].record(),line=last.record(),terms=full))


def _parallel(art,rows,prior,other):
    if not (len(other)==len(prior)+1 and len(prior)>=3 and prior==other[:-1]and
            art.count>=2 and not any(re.search("[가-힣]",s)for s in prior)):
        return
    if not rows:return
    q=rows[-1];tag=LABEL.match(normalize(q.text))
    if not tag or not q.text.endswith(",")or q.baseline<art.pdf[0].rect.height*.76:return
    full=top_level(tag[2].rstrip(", "))
    if not full or _keys(full)!=_keys(prior):return
    nxt=art.lines(2)
    if len(nxt)<3:return
    h,r,s=nxt[:3]
    if not (re.search(r"\d",h.text)and h.size<r.size and _same(q,r) and q.box[0]<r.box[0]
            and s.size>1.15*r.size and re.match(r"^[ⅠI1]\s*[.．]",s.text)
            and key(r.text)==key(other[-1]) and len(art.occurrence(2,r.text))>=2):return
    return Offer(RULES[3],{"keywords":prior+[normalize(r.text)]},[(1,[q]),(2,[r])],
                 [(1,prior[-1]),(2,r.text)],"同一印刷列表首行以逗号结束，章节标题前的次页续项仅被收进英文列表",
                 dict(next_heading=s.record(),previous_header=h.record()))


def _labelled(art,rows,terms):
    if not re.search(r"[a-zA-Z]{3,}$",terms[-1]):return
    for label,t in zip(rows,rows[1:]):
        if not (re.fullmatch("(?i)key\\s*words?",normalize(label.text)) and
                abs(label.baseline-t.baseline)<.35*t.size and label.box[2]<=t.box[0]+1 and
                t.text[-1:].isalpha() and len(art.occurrence(1,t.text))>=2):
            continue
        printed=top_level(normalize(t.text))
        if not _valid(printed) or _keys(printed[:-1])!=_keys(terms[:-1]):continue
        last=printed[-1]
        if len(last)>=5 and last[-1]==last[-2]and last[:-1]==terms[-1]:
            return Offer(RULES[4],{"keywords_en":terms[:-1]+[last]},[(1,[label,t])],[(1,last)],
                         "独立关键词标签与词行同基线，行末双写字母少一字",
                         dict(printed=printed,same_baseline=True))


def proposals(meta,art):
    en=meta.get("keywords_en")or[]
    native=meta.get("keywords")or[]
    if not art.count or not all(isinstance(s,str) and s for s in en+native):return
    if len(en)<2:return
    first=art.lines(1)
    for fun in (_parallel,_imprint):
        if q:=fun(art,first,native,en):yield q
    if q:=_labelled(art,first,en):yield q
    loose=bool(DANGLING.search(en[-1]))
    if not loose and (len(en)>12 or re.search("[가-힣]",en[-1])):return
    # A keyword note can be between the main text and bibliography.
    pages=range(1,art.count+1)if loose else (art.count,)
    for n in pages:
        rows=art.lines(n)
        for i,b in enumerate(rows):
            tag=LABEL.match(normalize(b.text))
            if not tag:continue
            band,text=_previous(rows,i,tag)
            proposal=_boxed(art,n,band,text,en)if tag[1]else _turn(art,n,band,text,en)
            if not proposal and not tag[1]:
                proposal=_glosses(art,n,band,rows,i,text,en)
            if proposal:
                yield proposal
                return

