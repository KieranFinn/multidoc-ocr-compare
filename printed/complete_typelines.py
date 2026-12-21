"""Read visibly typeset syllables and tokens inside a bounded abstract.

Use the actual painted characters on the baseline, a second PDF read and stored OCR.
Do not infer a spelling, silently regularize a repeated word or borrow a conclusion.
"""
from collections import Counter
import re

from layoutx import printed_abstract_flow as flow
from printed.print_choice import Offer, field_text, key
from printed.complete_text import _scalar, _folio, _updated

VERSION="complete_typelines_v1"
RULES=("recurring_mixed_region","recurring_term_across_pages","signed_syllable_sequence",
       "contracted_phrase_in_ocr","single_printed_syllable","isolated_printed_letter",
       "consecutive_word_after_turn","word_end_on_baseline","two_changed_word_forms",
       "printed_internal_dot")


def _visual(trace,row):
    x0,_,x1,_=row.box
    cells=[]
    for run in trace:
        if (run["type"]not in (0,1) or run["opacity"]<=.85
                or run.get("dir",(1,0))[0]<.995):continue
        for code,gid,(x,y),box in run["chars"]:
            if not(x0-1<x<x1+1 and abs(y-row.baseline)<.26*row.size):continue
            if code<=0 or not gid:continue
            if gid<0:
                if (gid!=-1 or chr(code) not in "il" or not cells or cells[-1][1]!="f" or
                        cells[-1][2]<=0 or x!=cells[-1][0] or box[2]!=box[0]):return
            elif key(chr(code)) and (box[2]<=box[0] or box[3]<=box[1]):return
            cells.append((x,chr(code),gid))
    cells.sort()
    v="".join(t for _,t,_ in cells)
    if not key(v)or key(v)!=key(row.text):return
    return v


def _hangul(a,b,endpoint):
    x,ix=_scalar(a);y,iy=_scalar(b)
    if len(x)<180 or len(y)<180 or key(a)!=x or key(b)!=y:return
    if re.search("[\ufffd\ue000-\uf8ff]",b):return
    # A run of visually unrelated CJK characters replacing the same syllable in
    # several occurrences can be resolved only if a separate keyword confirms it.
    spans=list(re.finditer(r"(?<=[가-힣])[\u4e00-\u9fff]{2,3}(?=[가-힣\s])",a))
    if (len(spans)>=3 and len({m[0]for m in spans})==1 and
        len(x)-len(y)==len(spans)*(len(spans[0][0])-1)):
        raw=spans[0][0]
        start=len(key(a[:spans[0].start()]))
        k=y[start];pair=y[start-1:start+1]
        if not re.fullmatch("[가-힣]{2}",pair)or pair not in key(endpoint):return
        if any(a[m.start()-1]!=pair[0]for m in spans):return
        proposal=a.replace(raw,k)
        if key(proposal)!=y:return
        return RULES[0],proposal,"同一韩文词内多次出现成串异文字形，逐次以印本单字复核，同页独立关键词再证",dict(
            before=raw,printed=k,repeated=len(spans),term=pair)
    if len(y)==len(x)+1 and a.count("·")==1 and b.count("ㆍ")==1:
        proposal=re.sub(r"(?<=[가-힣])\s*·\s*(?=[가-힣])","ㆍ",a)
        if key(proposal)==y and "ㆍ" in proposal:
            return RULES[9],proposal,"韩文词中间的印刷连接点被替成另一标点，保留原刊字形",dict(before="·",printed="ㆍ")
        return
    if len(x)==len(y):
        positions=[i for i,(q,r) in enumerate(zip(x,y)) if q!=r]
        if not 1<=len(positions)<=18:return
        if not all(5<=i<len(x)-5 and re.fullmatch("[가-힣]{2}",x[i]+y[i])for i in positions):return
        counts=Counter(y[i-1:i+2]for i in positions)
        term,n=counts.most_common(1)[0]
        if n>=4 and n>=len(positions)-1 and term in key(endpoint):
            rule=RULES[1];msg="跨页重复术语有同一音节被多次误读。原刊关键词、下一页续文和物理字形互证"
        elif len(positions)==1:
            rule=RULES[4];msg="摘要词内的音节发生字形替换，原刊基线逐字定位及整行识别可复证"
        elif 3<=len(positions)<=5 and len(set(x[i] for i in positions))==len(positions):
            rule=RULES[2];msg="多处短词字形破损，按原刊逐行读取，整段的其他字位均未移动"
        else:return
        chars=list(a)
        for i in positions:chars[ix[i]]=b[iy[i]]
        v="".join(chars)
        if key(v)!=y:return
        return rule,v,msg,dict(syllables=[(i,x[i],y[i])for i in positions],term=term if rule==RULES[1]else"")
    # Within a closed summary, one single-syllable reading and one fused pair.
    if len(x)!=len(y)+1 or re.search(r"[\u4e00-\u9fff]",a):return
    i=next((p for p,(aa,bb)in enumerate(zip(x,y))if aa!=bb),None)
    if not i or not 10<=i<len(y)-35:return
    j=next((p for p in range(i+1,len(y))if x[p]!=y[p]),None)
    if not j or j<=i+20 or j+15>=len(y) or x[j+2:]!=y[j+1:]:return
    if not re.fullmatch("[가-힣]{5}",x[i]+y[i]+x[j:j+2]+y[j]):return
    if ix[j+1]!=ix[j]+1 or not a[ix[j]+2].isspace() or not b[iy[j]+1].isspace():return
    if x[i-1]!=y[i-1] or not re.fullmatch("[가-힣]",x[i-1]):return
    v=a[:ix[i]]+b[iy[i]]+a[ix[i]+1:ix[j]]+b[iy[j]]+a[ix[j+1]+1:]
    if key(v)!=y:return
    return RULES[3],v,"同一封闭摘要区有异读和词尾多字，保留原刊两个位置的完整词形",dict(
        syllables=[(i,x[i],y[i]),(j,x[j:j+2],y[j])])


def _wordform(source,printed,turn):
    # The token axis preserves punctuation and all unrelated whitespace in A.
    pattern=r"[A-Za-z]+|\d+"
    a=list(re.finditer(pattern,source));b=list(re.finditer(pattern,printed))
    if len(a)<45:return
    if any(key(t)!=key("".join(v[0]for v in items))for t,items in [(source,a),(printed,b)]):return
    sites=[i for i,(u,v) in enumerate(zip(a,b)) if u[0]!=v[0]]
    if not sites:return
    i=sites[0]
    if not 3<i<len(a)-3:return
    if len(a)+1==len(b):
        if not all(x[0]==y[0]for x,y in zip(a[i:],b[i+1:])):return
        token=b[i][0]
        if (len(token)==1 and token.islower()and not turn and b[i+1][0].startswith(token)
              and len(b[i+1][0])>=2):
            rule=RULES[5];why="摘要行内独立的单字母与后词首字母重合，原刊分列两个字位，识别只留后词"
        elif (2<=len(token)<=5 and turn and token==b[i-1][0] and token.islower()):
            rule=RULES[6];why="跨页摘要排印有相邻重复词，识别只收一词并混入非印刷网址，按原页保留两词"
        else:return
        if printed[b[i-1].end():b[i].start()]!=" " or printed[b[i].end():b[i+1].start()]!=" ":return
        if source[a[i-1].end():a[i].start()]!=" ":return
        result=source[:a[i].start()]+token+" "+source[a[i].start():]
        return rule,result,why,dict(words=[(i,"",token)])
    if len(a)!=len(b)or turn:return
    if len(sites)==1:
        if not (b[i][0].startswith(a[i][0])and 3<=len(a[i][0])<=16 and
                len(a[i][0])+1==len(b[i][0])and b[i][0][-1].islower()):return
        if not (printed[b[i].end():b[i].end()+1].isspace() and source[a[i].end():a[i].end()+1].isspace()):return
        rule=RULES[7];why="识别遗漏单词最后一个实际排印的字母，完整词及前后语句均有原刊行和识别依据"
    elif len(sites)==2:
        j=sites[1]
        if (j-i<6 or len(a[i][0])-len(b[i][0])!=1 or len(b[j][0])-len(a[j][0])!=1 or
            not all(6<=len(a[k][0])<=16 and a[k][0].islower() and b[k][0].islower() and
                    a[k][0][:2]==b[k][0][:2] and a[k][0][-1]==b[k][0][-1] for k in sites)):return
        rule=RULES[8];why="同一摘要两个词中间分别多字和缺字，按印刷词形恢复，不替原刊修改拼写"
    else:return
    result=source
    for k in reversed(sites):result=result[:a[k].start()]+b[k][0]+result[a[k].end():]
    return rule,result,why,dict(words=[(k,a[k][0],b[k][0])for k in sites])


def _offer(meta,article,f,a,b,candidate,turn,area):
    if not candidate:return
    rule,result,msg,proof=candidate
    if key(result)!=key(b) or result==a:return
    frames=[(seq,v)for seq,v in flow._read(article.pdf)if seq[0].page==area['page']and v==b]
    if len(frames)!=1:return
    seq,b=frames[0]
    if (len(seq)>2 or not seq[-1].endpoint or not b.endswith((".","。","!","?"))
          or any(j.page!=i.page+1 for i,j in zip(seq,seq[1:]))):return
    if (rule in (RULES[1],RULES[6])) != (len(seq)==2):return
    verified=flow._evidence((("whole","closed_summary"),seq,b),article.units)
    if not verified or key(verified[0])!=key(result):return
    if key("".join(row.text for p in seq for row in p.rows))!=key(b):return
    proof.update(heading=seq[0].heading,endpoint=seq[-1].endpoint,regions=[list(p.box)for p in seq],
                 verified_lines=[],preexisting_url=(turn.proof if turn else None))
    anchors=[];bands=[]
    source=key(a)
    for p in seq:
        pg=article.pdf[p.page-1]
        trace=pg.get_texttrace()
        words=key("".join(x[4]for x in pg.get_text("words")))
        printed=key(pg.get_text())
        checked=[]
        for row in p.rows:
            s=key(row.text)
            if not s or s in source:continue
            if len(s)<12 or key(b).count(s)!=1 or printed.count(s)!=1 or words.count(s)!=1:return
            v=_visual(trace,row)
            if not v or s not in key(article.reread(p.page,row)):return
            checked.append(row)
            evidence=row.text
            votes=article.occurrence(p.page,row.text)
            if not votes and rule in (RULES[0],RULES[1]):
                options=[u for size in (18,14,10) for u in (s[:size],s[-size:])
                            if len(u)==size and article.occurrence(p.page,u)]
                if not options:return
                evidence=options[0]
            elif not votes:return
            if rule in (RULES[3],RULES[4],RULES[9]) and not article.occurrence(p.page,p.text):return
            if rule==RULES[3] and len(votes)<2:return
            if rule in (RULES[5],RULES[6],RULES[7],RULES[8]):
                if not any(re.search(r"\b"+re.escape(t[2])+r"\b",row.text)for t in proof["words"]):return
            if rule==RULES[7]and row.text.strip().endswith(proof["words"][0][2]):return
            anchors.append((p.page,evidence))
            proof["verified_lines"].append(dict(page=p.page,visible=v,full_channels=sorted(votes),anchor=evidence))
        if not checked:
            if turn and p==seq[-1] and key(p.text) in source and anchors:continue
            return
        bands.append((p.page,checked))
    if rule in (RULES[0],RULES[1]):
        term=proof['term'];all_channels=[r["full_channels"]for r in proof["verified_lines"]]
        if (len(all_channels)<4 or sum(bool(v)for v in all_channels)<len(all_channels)*.6
                or len(article.occurrence(seq[-1].page,term))<2):return
        marker=next((v for v in seq[-1].after if term in key(v.text) and key(v.text)==key(seq[-1].endpoint)),None)
        if not marker:return
        bands.append((seq[-1].page,[marker]));anchors.append((seq[-1].page,term))
    if turn:
        proof["prerequisite"]=dict(rule=turn.rule,field=f,value=field_text(turn.changes,f))
        bands+=turn.bands
        anchors+=turn.anchors
    return Offer(rule,_updated(meta,f,rule,result),bands,anchors,msg,proof)


def proposals(meta,art):
    if meta.get("abstain"):return
    for f in ("abstract","abstract_en"):
        if not isinstance(meta.get(f),dict):continue
        a=field_text(meta,f)
        if not a or len(a)<185 or "$"in a or not re.search("[.?!。]$",a):continue
        turn=None
        if re.search(r"(?m)^www\.",a):
            turn=next(iter(_folio(meta,art,f,a)),None)
            if not turn:continue
            a=field_text(turn.changes,f)
        x=key(a);n=meta[f].get("page")or 1
        options=[]
        for field in ("abstract","abstract_en") if turn else (f,):
            for area in art.regions.get(field,[]):
                if not area.get("endpoint")or area.get("page")!=n:continue
                b=area["value"];y=key(b)
                if (len(x)<180 or abs(len(x)-len(y))>25 or x==y
                        or (x[:16]!=y[:16]and not ("ㆍ"in b and "·"in a and x[:10]==y[:10]))or x[-16:]!=y[-16:]):continue
                options.append((area,b))
        if len(options)!=1:continue
        area,b=options[0]
        if re.search("[가-힣]",a)and not turn:
            cand=_hangul(a,b,area["endpoint"])
        elif re.fullmatch(r"[A-Za-z\d\s()[\]'’‘“”.,\-;:&!?%/\"–—]+",a):
            cand=_wordform(a,b,turn)
        else:continue
        if entry:=_offer(meta,art,f,a,b,cand,turn,area):yield entry
