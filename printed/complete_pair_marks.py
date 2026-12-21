"""Recover a pair of printed book marks when a text layer has lost the encoding."""
import re
from layoutx.printed_geometry import ocr_sources, prose_lines
from printed.print_choice import Offer,field_text,letters,key
from printed.complete_text import _updated
from printed.complete_terms import top_level

VERSION="complete_pair_marks_v1"
RULES=("repeated_missing_book_marks","printed_book_in_terms","boxed_keyword_rows")
_QUOTES=re.compile(r"(?:\U000f0854([^\U000f0854\U000f0855]{3,80})\U000f0855|\uf000([^\uf000]{3,80})\uf000)")
_LABEL=re.compile(r"(?i)^\W*(?:key\s*words?|주\s*제\s*어|핵심어|중심어)\s*[:：]\s*")


def _witness(art,n,word,minimum):
    votes={}
    if len(key(word))<4 or re.search("[\ufffd\ue000-\uf8ff]",word):return votes
    for ch,entries in ocr_sources(art.units(n)).items():
        hits=[]
        for uid,s in entries:
            for match in re.findall("『([^』]{3,80})』",s):
                if key(match)==key(word):hits.append(uid)
        if len(hits)>=minimum:votes[ch]=hits
    return votes


def _marked(rows,word):
    return [(r,m[0])for r in rows for m in _QUOTES.finditer(r.text)
            if key(m[1]or m[2])==key(word)]


def _has_label(r,art,n):
    # A few PDFs simulate a bold label by drawing the same glyph twice.
    seen=set();text=[]
    for span in r.spans:
        k=(span.text,tuple(round(x,2)for x in span.box))
        if k not in seen:text.append(span.text);seen.add(k)
    label=letters("".join(text))
    return label in ("국문초록","논문요약","요약","초록","abstract") and len(art.occurrence(n,label))>=2


def _lost_pair(meta,art,f,old):
    n=meta[f].get('page')
    if (not n or not 1<=n<=art.count or old.count("�")<4 or
        old.count("�")%2 or len(old)<160):return
    tokens=re.findall("�([^�]{3,80})�",old)
    if len(set(tokens))!=1 or len(tokens)*2!=old.count("�"):return
    t=tokens[0];rows=prose_lines(art.pdf[n-1])
    items=_marked(rows,t)
    if len(items)!=len(tokens) or len(set(s for _,s in items))!=1:return
    if not any(_has_label(r,art,n) and
               r.baseline<items[0][0].baseline and r.size>=items[0][0].size for r in rows):return
    if any(key(r.text)not in key(old)or len(key(r.text))<15 for r,_ in items):return
    # The same work must have a normal Unicode title on the page and the OCR
    # channels must agree independently on its spelling and paired punctuation.
    unquoted=[r for r in rows if any(key(x)==key(t)for x in re.findall("『([^』]+)』",r.text))]
    votes=_witness(art,n,t,2)
    if len(votes)<2 or len(unquoted)!=1:return
    text=old.replace('�'+t+'�','『'+t+'』')
    if key(text)!=key(old) or "�" in text:return
    block=[r for r,_ in items];restored=[]
    if text.count("’")==text.count("‘")+1:
        # An opening quote at the start of the next physical row can go missing.
        # Keep a preceding space when the manuscript broke it across lines.
        for i,r in enumerate(rows):
            match=re.match("‘([가-힣]{2,14})’",r.text)
            if not match or not i or key(r.text)not in key(text):continue
            suffix=match[1]+"’"
            scans=ocr_sources(art.units(n))
            repeat=key(rows[i-1].text)[-10:]
            spots=[q.start() for q in re.finditer(re.escape(suffix),text)
                   if q.start() and text[q.start()-1]!="‘"and key(text[:q.start()]).endswith(repeat)]
            if len(spots)!=1 or sum(any(match[0] in re.sub(r"\s","",u) for _,u in seq)
                     for seq in scans.values())<2:continue
            loc=spots[0]
            if loc<10 or key(text[loc:])[:18]!=key(r.text)[:18]:continue
            restored.append((loc,r))
        if len(restored)==1:
            loc,r=restored[0];block.append(r)
            text=text[:loc].rstrip()+" ‘"+text[loc:]
    return Offer(RULES[0],_updated(meta,f,RULES[0],text),[(n,unquoted+block)],
                 [(n,r.text)for r in block], "同一书名两端变成替换字符，另一个印区及 OCR 保有成对书名号",
                 dict(page=n,second_witness=unquoted[0].record(),channels=votes,word=t))


def _book_term(art,values):
    if not isinstance(values,list)or not 2<=len(values)<=25:return
    damaged=[(i,_QUOTES.fullmatch(s))for i,s in enumerate(values)if isinstance(s,str)and
             re.search(r"[\uf000\U000f0854\U000f0855]",s)]
    if len(damaged)!=1 or not damaged[0][1]:return
    i,m=damaged[0];book=m[1]or m[2]
    printed="".join(key(z)for z in values)
    if not all(key(x) for x in values) or len(key(book))<4:return
    found=[]
    for n in sorted(set(range(1,min(3,art.count)+1))|set(range(max(1,art.count-2),art.count+1))):
        rows=prose_lines(art.pdf[n-1])
        for j,row in enumerate(rows):
            match=_LABEL.match(row.text)
            if not match:continue
            block=[row];body=row.text[match.end():]
            for r in rows[j+1:j+3]:
                if key(body)==printed:break
                if (not printed.startswith(key(body)) or abs(r.size-row.size)>.5 or
                        not .55*row.size<r.baseline-block[-1].baseline<2.3*row.size):break
                body+=" "+r.text;block.append(r)
            if key(body)!=printed or body.count(",")!=len(values)-1:continue
            if [key(a)for a in body.split(",")]!=list(map(key,values)):continue
            if len(_marked(block,book))!=1 or len(_marked(rows,book))<2:continue
            votes=_witness(art,n,book,2)
            if not votes or len(art.occurrence(n,book))<2:continue
            found.append((n,block,votes))
    if len(found)!=1:return
    n,block,votes=found[0]
    v=list(values);v[i]="『"+book+"』"
    return v,n,block,[(n,book),(n,values[-1])],dict(index=i,word=book,page=n,channels=votes)


def proposals(meta,art):
    if meta.get('abstain'):return
    for f in ("abstract","abstract_en"):
        if not isinstance(meta.get(f),dict):continue
        old=field_text(meta,f)
        if "�"in old and (item:=_lost_pair(meta,art,f,old)):yield item
    if item:=_boxed(meta.get("keywords_en"),art):yield item
    changes={};bands=[];anchors=[];proof={}
    for f in ("keywords","keywords_en"):
        if hit:=_book_term(art,meta.get(f)):
            v,n,block,checks,evidence=hit
            changes[f]=v;bands.append((n,block));anchors+=checks;proof[f]=evidence
    if changes:
        yield Offer(RULES[1],changes,bands,anchors,"原关键词两端的私用字形为成对书名号，保留本行全部词项和次序",proof)



def _boxed(values,art):
    """A label and the last keyword share one pair of lenticular brackets."""
    if (not isinstance(values,list) or not 2<=len(values)<=20
            or not all(isinstance(t,str) and t.strip() for t in values)):return
    previous=", ".join(values)
    if previous.count("】")!=1 or not previous.endswith("】") or "【" in previous:return
    suffix=[*values[:-1],values[-1][:-1].rstrip()]
    options=[]
    for n in sorted({1,max(1,art.count-1),art.count}):
        rows=prose_lines(art.pdf[n-1])
        for j,row in enumerate(rows):
            match=re.match(r"(?i)^【\s*key\s*words?\s*[:：]\s*",row.text)
            if not match:continue
            block=[row];body=row.text[match.end():].strip()
            for r in rows[j+1:j+5]:
                if (not body.endswith(",") or not .75*row.size<r.baseline-block[-1].baseline<1.96*row.size
                     or abs(r.size-row.size)>.25 or row.font!=r.font
                     or not 0<=r.box[0]-row.box[0]<9*row.size):break
                block.append(r);body+=" "+r.text
            if not body.endswith("】") or body.count("】")!=1 or "【" in body:continue
            groups=top_level(body[:-1])
            if (not groups or not len(suffix)<=len(groups)<=len(suffix)+2
                    or suffix!=groups[-len(suffix):] or len(set(map(key,groups)))!=len(groups)
                    or any(len(art.occurrence(n,t))<2 for t in groups)):continue
            options.append((groups,block,n))
    if len(options)!=1:return
    groups,block,n=options[0]
    return Offer(RULES[2],{"keywords_en":groups},[(n,block)],[(n,t) for t in groups],
                 "成对框线内的关键词完整续行，终括号误入末项或前面的词被当作标签",
                 dict(page=n,common_suffix=suffix,leading=groups[:len(groups)-len(suffix)],label=block[0].text))

