"""Parallel author lists from title pages and signed summaries."""
from copy import deepcopy
import re

from printed.complete_names import _person
from printed.print_choice import Offer, field_text, key, letters, normalize, ordered


VERSION="complete_signatures_v1"
RULES=("grouped_name_before_unit","credit_instead_of_contents","signed_collective",
       "parallel_single_author","native_name_and_role","native_stack_before_english",
       "native_byline_under_title","closing_names_above_unit","closing_profile_lines",
       "closing_title_and_byline","parallel_inline_profile")

_KUNIT=re.compile(r"대학|학교|학과|학부|교실|병원|연구소|연구원|재단|전문가|교수|센터")
_ROMAN=re.compile(r"[A-Za-zÀ-ž][-a-zA-ZÀ-ž.'’]+(?:[,]? +[A-Za-zÀ-ž][-a-zA-ZÀ-ž.'’]*){1,6}")
_HEADING={"논문요약","국문초록","국문요약","초록","한국어초록","국문제요","한글요약"}
_SIGN=re.compile(r"(?:\s*\*+|\s*[\d]{1,2}\))$")


def _signed(rows, title):
    t=key(title)
    if len(t)<7:
        return
    for i,line in enumerate(rows[:16]):
        if len(key(line.text))<3:
            continue
        for start in range(max(0,i-6),i+1):
            if key("".join(v.text for v in rows[start:i+1]))==t:
                return start,i+1


def _composite(meta,art):
    people=meta.get("authors") or []
    if len(people)<3 or any(p.get("roman") or p.get("affiliation") for p in people):
        return
    if not all(re.fullmatch("[가-힣]{2,5}",v.get("name","")) for v in people):
        return
    first=art.lines(1)
    head=_signed(first,field_text(meta,"title"))
    if not head or head[1]+3>=len(first):
        return
    start=head[1]
    a,dept,b,org=first[start:start+4]
    m=re.fullmatch(r"([가-힣]{2,5}(?: [가-힣]{2,5}){1,3})\s*\*",a.text)
    z=re.fullmatch(r"([가-힣 ]{2,8})\s*\*\*",b.text)
    if (not m or not z or not _KUNIT.search(dept.text) or not _KUNIT.search(org.text)
            or abs(a.size-b.size)>.5 or abs(dept.size-org.size)>.6
            or first[start-1].size<a.size*1.2 or not a.size>dept.size-.1):
        return
    if (m[1].split()+[key(z[1])]!=[p["name"] for p in people]
            or len({p.get("uid")for p in people[:-1]})!=1):
        return
    for n in range(art.count,max(1,art.count-4),-1):
        rows=art.lines(n)
        title=_signed(rows,field_text(meta,"title_en"))
        if not title or not any(key(r.text)=="abstract" for r in rows[:title[0]]):
            continue
        j=title[1]
        if j+5>=len(rows):
            continue
        c,v,post,d,w,job=rows[j:j+6]
        if (not _ROMAN.fullmatch(c.text) or not _ROMAN.fullmatch(d.text)
                or not all(re.search("University|Department|School",t.text)for t in (v,w))
                or not all(re.search("Professor|course|student|Doctor",t.text,re.I)for t in (post,job))):
            continue
        out=[_person(m[1],RULES[0],roman=c.text,mark="*"),
             _person(key(z[1]),RULES[0],roman=d.text,mark="**")]
        yield Offer(RULES[0],{"authors":out},[(1,[a,dept,b,org]),(n,rows[j:j+6])],
                    [(1,m[1]),(1,z[1]),(n,c.text),(n,d.text)],
                    "同一署名行内含空格，原名单被切成多个作者",
                    dict(markers=["*","**"],aligned_roles=[post.text,job.text]))
        return


def _contents(meta,art):
    people=meta.get("authors") or []
    p=(meta.get("title") or {}).get("page") or 1
    if (p<3 or p>art.count or len(people)<3 or sum(str(v.get("name")).startswith("/") for v in people)<2
            or any(v.get("roman") or v.get("affiliation") or not v.get("page") or v["page"]>=p for v in people)):
        return
    first=art.lines(p)
    title=field_text(meta,"title")
    where=_signed(first,title)
    if not where or where[1]>=len(first) or where[0]>2:
        return
    a=first[where[1]]
    m=re.fullmatch(r"([가-힣]{2,4})\*",a.text)
    if not m or a.size*1.3>first[where[1]-1].size:
        return
    signed=[]
    for t in first[where[1]+1:]:
        label=re.fullmatch(r"\*\s*(?:주저자|교신저자)\s*:\s*"+re.escape(m[1])+
                           r"\s+(.+?(?:과|부|대학교|연구소))\s+(?:부|조|겸임)?교수\s*\|\s*\S+@\S+", t.text)
        if label and "대학교" in label[1]:
            signed.append((t,label[1]))
    if len(signed)!=1:
        return
    note,unit=signed[0]
    for n in range(art.count,max(p,art.count-4),-1):
        tail=art.lines(n)
        where=_signed(tail,title)
        if not where or where[1]>=len(tail) or not any(key(v.text)=="abstract" for v in tail[:where[0]]):
            continue
        latin=tail[where[1]]
        if not _ROMAN.fullmatch(latin.text) or latin.size>=tail[where[1]-1].size:
            continue
        result={"authors":[_person(m[1],RULES[1],p,latin.text,unit,"*")]}
        if not meta.get("affiliations"):
            result["affiliations"]=[unit]
        yield Offer(RULES[1],result,[(p,[a,note]),(n,tail[where[0]:where[1]+1])],
                    [(p,m[1]),(p,unit),(n,latin.text)],"封面目录中的其他论文作者替代正文署名",
                    dict(article_title=title,closing_page=n,credit=note.text))
        return


def _collective(meta,art):
    people=meta.get("authors") or []
    if (len(people)!=1 or art.count!=1 or people[0].get("roman")
            or not re.search(r"성명서|선언문|호소문",field_text(meta,"title"))):
        return
    rows=art.lines(1)
    for j in range(max(1,len(rows)-4),len(rows)):
        note=rows[j]
        m=re.fullmatch(r".{0,44}[‘'“]([가-힣]{2,20}(?:학회|협회|위원회))[’'”]\s*(?:연구자|회원|일원)\s*일동",note.text)
        if (not m or not re.fullmatch(r"\d{4}년\s*\d{1,2}월(?:\s*\d{1,2}일)?",rows[j-1].text)
                or m[1] not in field_text(meta,"title") or
                not any(key(note.text)==key(x) for x in meta.get("affiliations")or[])):
            continue
        who=people[0].get("name")
        earlier=[v for v in rows[:j] if who and v.text.startswith(who) and m[1] in v.text and len(v.text)>9]
        if len(earlier)!=1 or len(who)>3:
            continue
        out=_person(m[1],RULES[2],unit=m[1])
        out["evidence"]["signature"]=note.text
        yield Offer(RULES[2],dict(authors=[out]),
                    [(1,[earlier[0],rows[j-1],note])],[(1,m[1]),(1,note.text)],
                    "集体署名被遗漏，正文连接词被选为作者",dict(signature=note.text))
        return


def _english_lines(people, rows):
    """Require all Latin names in order on lines of the principal credit panel."""
    loc=[]
    cursor=(0,-1)
    for p in people:
        name=p.get("roman") or p.get("name") or ""
        if (not _ROMAN.fullmatch(name) or len(letters(name))<5 or
                re.search(r"(?i)\b(?:editorial|keywords|journal|graduate|academic|department|university|press)\b",name)):
            return
        choices=[]
        for j,r in enumerate(rows[:28]):
            text=letters(r.text)
            if letters(name) not in text or len(text)>125 or r.size<7:
                continue
            pos=text.index(letters(name))
            if (j,pos)>cursor:
                choices.append((j,pos))
        if not choices:
            return
        cursor=choices[0]
        loc.append(cursor[0])
    if loc and max(loc)-min(loc)<=max(2,len(people)):
        return sorted(set(loc))


def _named(records,values,n,rule):
    """Preserve references, role, markers and existing roman spelling."""
    newer=deepcopy(records)
    for p,s in zip(newer,values):
        previous=p["name"]
        p["name"]=s
        if not p.get("roman"):
            p["roman"]=previous
        p["native_source"]=dict(source=VERSION,rule=rule,page=n,
                                printed=s,roman=p.get("roman"))
    return newer


def _offer(records,ids,first,n,values,band,rule,cause):
    newer=_named(records,values,n,rule)
    bases=[(1,[first[i]for i in ids]),(n,band)]
    return Offer(rule,dict(authors=newer),bases,
                 [(1,t["roman"]) for t in newer]+[(n,v)for v in values],
                 cause,dict(alignment=list(zip(values,[p["roman"]for p in newer])),
                            native_page=n,latin_rows=ids))


def _parallel(meta,art):
    people=meta["authors"]
    p=(meta.get("title") or {}).get("page")or 1
    if p not in (1,2) or p>art.count or not re.search("[가-힣]",field_text(meta,"title")):
        return
    first=art.lines(1)
    rows=art.lines(p)
    head=_signed(rows,field_text(meta,"title"))
    if not head or head[1]+1>=len(rows):
        return
    i=head[1]
    name=rows[i]
    # A single Hangul credit followed by institution, then a parallel Latin title and byline.
    one=re.fullmatch(r"([가-힣]{2,4})\s*(\*?)",name.text)
    if (one and p==1 and len(people) in (1,2) and i+3<len(rows)
            and rows[i-1].size>=1.12*name.size and _KUNIT.search(rows[i+1].text)):
        head_en=_signed(rows,field_text(meta,"title_en"))
        if head_en and head_en[0]==i+2 and head_en[1]<len(rows):
            j=head_en[1]
            x=rows[j]
            roman=x.text.strip(" *")
            prior=[v for v in people if key(v.get("name"))==key(roman)]
            if (len(prior)==1 and _ROMAN.fullmatch(roman) and abs(x.size-name.size)<.8 and
                    (not one[2] or x.text.endswith(one[2])) and x.size*1.08<rows[j-1].size):
                others=[v for v in people if v not in prior]
                if others and not (one[2] and
                        all(not v.get("roman") and not v.get("affiliation") and
                            re.fullmatch("[가-힣]{2,4}",v.get("name","")) for v in others)):
                    return
                if others and not art.occurrence(1,one[1]):
                    return
                if others and len(art.occurrence(1,one[1]))<2:
                    return
                yield _offer(prior,[j],rows,1,[one[1]],rows[i:j],RULES[3],
                             "双语题名之间的本语署名遗漏或被当作另一个人")
                return
    if not all(_ROMAN.fullmatch(v.get("name","")) for v in people):
        return
    idx=_english_lines(people,first)
    if not idx:
        return
    if p==2 and len(people)==1:
        match=re.fullmatch(r"([가-힣 ]{2,9})\s*\(([^()]+?)\s*(교사|교수|강사|박사수료|박사과정)\)\s*\*+",name.text)
        if (match and not re.search(r"[가-힣]\s*[가-힣]\s*[가-힣]\s*\(",rows[i+1].text) and _KUNIT.search(match[2]) and re.fullmatch("[가-힣]{2,4}",key(match[1]))
                and name.size*1.2<rows[i-1].size and any(key(v.text)=="abstract" for v in first[idx[-1]+1:idx[-1]+5])):
            yield _offer(people,idx,first,p,[key(match[1])],rows[head[0]:i+1],RULES[4],
                         "次页本语题名下的姓名与职务括号未分开")
            return
    if p!=1 or len(people)<2:
        return
    if _KUNIT.search(name.text) and name.size<.82*rows[i-1].size:
        credit=rows[i+1]
        tokens=[re.sub(r"\d+$","",s.strip()) for s in re.split(r"[ㆍ·⋅]",credit.text)]
        if (len(tokens)==len(people) and all(re.fullmatch("[가-힣]{2,4}",s) for s in tokens)
                and idx[0]==i+2 and rows[i-1].size>1.15*credit.size and credit.size>name.size):
            yield _offer(people,idx,first,p,tokens,rows[i-1:i+2],RULES[5],
                         "机构与英文署名间的本语横排署名漏读")
            return
    second=_signed(first,field_text(meta,"title_en"))
    if second and second[0]==i and second[1]==idx[0]-1 and max(idx)+1<len(first):
        signed=first[second[1]]
        tokens=re.split(r"[ㆍ·⋅]",signed.text.lstrip("*"))
        words=[t.strip(" *")for t in tokens]
        if (len(words)==len(people) and all(re.fullmatch(r"[가-힣]{2,4}\*+",t)for t in tokens)
                and len(idx)==1 and key(first[idx[0]+1].text)=="abstract"):
            yield _offer(people,idx,first,p,words,[signed],RULES[6],
                         "题名下的多重脚注星号吞掉本语署名行")


def _ending(meta,art):
    people=meta["authors"]
    if art.count<4 or len(people)>6 or not all(
            _ROMAN.fullmatch(t.get("name","")) and
            (not t.get("roman") or key(t["name"])==key(t["roman"])) for t in people):
        return
    first=art.lines(1)
    idx=_english_lines(people,first)
    if not idx:
        return
    for n in range(art.count,max(2,art.count-3),-1):
        rows=art.lines(n)
        if len(rows)<5:
            continue
        for j,credit in enumerate(rows[:10]):
            if j<2 or j+1>=len(rows) or len(credit.text)>86:
                continue
            prior=rows[max(0,j-6):j]
            heading=any(key(v.text) in _HEADING for v in prior)
            title=[v for v in prior if re.search("[가-힣]{2}",v.text) and len(key(v.text))>=7
                   and v.size>=1.05*credit.size]
            if not title:
                continue
            if (heading and re.fullmatch(r"[(（].{2,60}[)）]",rows[j+1].text)
                    and _KUNIT.search(rows[j+1].text) and rows[j+1].size<credit.size):
                names=[s.strip() for s in re.split("[·⋅ㆍ]",credit.text)]
                if len(names)==len(people) and all(re.fullmatch("[가-힣]{2,5}",name) for name in names):
                    yield _offer(people,idx,first,n,names,title+rows[j:j+2],RULES[7],
                                 "文末本语摘要的署名行在括号机构行上方")
                    return
            if (heading and j+len(people)<len(rows) and
                    key(rows[j-1].text) not in _HEADING and rows[j-1].size>=1.08*credit.size):
                names=[]
                for t in rows[j:j+len(people)]:
                    match=re.fullmatch(r"([가-힣]{2,5}(?: [가-힣]{2,5}){0,3})\(([가-힣]{2,10},\s*[^()]{2,52})\)",t.text)
                    if (not match or abs(t.size-credit.size)>.35 or
                            not (_KUNIT.search(match[2]) or match[2].endswith("담당자"))):
                        break
                    names.append(match[1])
                if len(names)==len(people) and len(rows[j+len(people)].text)>17:
                    yield _offer(people,idx,first,n,names,title+rows[j:j+len(people)],RULES[8],
                                 "文末本语摘要分行列出姓名和国家机构，原结果只保留英文")
                    return
            # The byline is spaced and centred. Accept it only between a heading and body.
            if (len(people)==1 and re.fullmatch(r"[가-힣](?: [가-힣]){2,3}(?:\d+\))?",credit.text)
                    and (heading or key(rows[j+1].text) in _HEADING|{"abstract"}) and
                    (rows[j-1] in title or any(t.size>credit.size*1.1 for t in title))):
                value=re.sub(r"[\s\d)]","",credit.text)
                yield _offer(people,idx,first,n,[value],title+rows[j:j+2],RULES[9],
                             "文末题名与摘要之间的逐字排印署名未关联")
                return


def _profiles(meta,art):
    people=meta["authors"]
    if (art.count<4 or len(people)<2 or not all(_ROMAN.fullmatch(t.get("name",""))
            and t.get("roman")==t["name"] for t in people)):
        return
    first=art.lines(1)
    indices=_english_lines(people,first)
    if not indices:
        return
    names=[v["name"] for v in people]
    roman=[key(x) for x in names]
    found=[]
    for n in (art.count-1,art.count):
        rows=art.lines(n)
        for j,r in enumerate(rows):
            m=re.fullmatch(r"([가-힣](?:\s*[가-힣]){1,4})\s*\(([^()]+)\)",r.text)
            label=key(m[2]) if m else key(r.text)
            if label not in roman or not any("관심분야" in key(p.text) for p in rows[j+1:j+14]):
                continue
            found.append((n,r,roman.index(label),key(m[1]) if m else None))
    if [i for _,_,i,_ in found]!=list(range(len(people))) or not any(v for *_,v in found):
        return
    anchors=[(1,t)for t in names]
    bands=[(1,[first[j]for j in indices])]
    out=deepcopy(people)
    for n,r,i,v in found:
        anchors.append((n,r.text))
        bands.append((n,[r]))
        if v:
            out[i]=_named([people[i]],[v],n,RULES[10])[0]
    yield Offer(RULES[10],dict(authors=out),bands,anchors,"作者简介明确并排印出两种姓名",
                dict(roman=names,profiles=[v for *_,v in found]))


def proposals(meta,art):
    if (not art.count or not meta.get("authors") or meta.get("abstain")
            or not isinstance(meta.get("title"),dict)
            or any(p.get("native_source") for p in meta["authors"])):
        return
    for lookup in (_contents,_collective,_composite,_parallel,_ending,_profiles):
        yield from lookup(meta,art)
