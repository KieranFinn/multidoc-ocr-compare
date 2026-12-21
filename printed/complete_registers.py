"""Join superscripts and parenthesized appointment lines using closed byline regions."""
import re

from layoutx.printed_geometry import prose_lines
from printed.print_choice import Offer, field_text, key, letters, normalize, ordered
from printed.complete_names import _person

VERSION="complete_registers_v1"
RULES=("parallel_appointment_blocks","raised_index_roster","dual_numbered_school_lines",
       "staff_and_education_note","paired_note_and_coauthors")
_JOB=r"(?:소장|(?:초빙|겸임|조|부|전임|석좌|명예)?교수)"
_ORG=re.compile(r"대학교|대학원|대학|학과|연구소|연구원|센터")
_ENORG=re.compile(r"\b(?:University|Hospital|Medical (?:Center|Group)|College|Institute|School|Centre|Center|Univ)\b")
_FOOT=re.compile(r"\$\s*\^\s*\{\s*$")
_SIGN=re.compile(r"([가-힣]{2,4})\s*(\*{0,4})\s*\((.{4,70}?)\s*,?\s+("+_JOB+r")\)\s*(\*{0,4})")
_LATIN=re.compile(r"([A-Z][a-zA-Z'-]+,?\s+[A-Z][a-zA-Z'-]+(?:\s+[A-Z][a-zA-Z'-]+){0,3})\s*[*]{0,3}\s*(?:\((.+)\))?")


def _closed(s):
    level=0
    for c in normalize(s):
        if c=="(":level+=1
        if c==")":level-=1
        if level<0:return False
    return level==0


def _consistent(band):
    return bool(band) and all(abs(q.size-band[0].size)<.45 and
            .64*q.size<q.baseline-p.baseline<2.35*q.size for p,q in zip(band,band[1:]))


def _english(meta,art,count):
    n=(meta.get("title_en")or{}).get("page")
    expected=key(field_text(meta,"title_en"))
    if not n or not max(2,art.count-3)<=n<=art.count or len(expected)<12:return
    rows=prose_lines(art.pdf[n-1])[:16]
    for j,row in enumerate(rows[:5]):
        if key(row.text)!="abstract":continue
        for i in range(j+2,min(j+8,len(rows)-count)):
            if expected!=key("".join(t.text for t in rows[j+1:i])):continue
            roster=rows[i:i+count]
            if (not _consistent(roster) or min(x.size for x in rows[j+1:i])<roster[0].size*1.18 or
                   not roster[-1].size<rows[i+count].baseline-roster[-1].baseline or
                   len(rows[i+count].text)<32):continue
            names=[]
            for t in roster:
                m=_LATIN.fullmatch(normalize(t.text))
                if not m or (m[2]and not _ENORG.search(m[2])) or len(art.occurrence(n,m[1]))<2:break
                names.append(m[1])
            if len(set(map(key,names)))==count:return n,roster,names


def _parallel(meta,art,rows,old,people):
    if not old or not 1<=len(people)<=6 or all(_closed(x)for x in old):return
    title=key(field_text(meta,"title"))
    if len(title)<7:return
    for i,r in enumerate(rows[:20]):
        a=i-len(people)
        if a<1 or key(r.text)not in ("논문요약","요약","초록","국문요약","국문초록"):continue
        group=rows[a:i]
        if (not _consistent(group) or max(v.box[2]for v in group)-min(v.box[2]for v in group)>8*r.size
              or group[0].size*1.28>rows[a-1].size or
              not title.endswith(key(rows[a-1].text)) or len(key(rows[a-1].text))<5
              or not r.baseline-group[-1].baseline>group[0].size*1.4):continue
        slots=[];jobs=[];units=[];markers=[]
        for t in group:
            m=_SIGN.fullmatch(normalize(t.text))
            if not m or (m[2]and m[5]) or not _ORG.search(m[3]) or not _closed(m[3]):break
            if len(art.occurrence(1,t.text))<2:break
            # Prefer the original spelling and spacing when only the outside bracket leaked.
            versions=[re.sub(r",\s*"+re.escape(m[4])+r"$","",x.lstrip(":： ")) for x in old]
            value=next((x for x in versions if key(m[3])==key(x) and _closed(x) and
                         not re.search(r"^[\W_]|[*$]",x)),m[3])
            slots.append(m[1]);jobs.append(m[4]);units.append(value);markers.append(m[2]or m[5])
        if len(set(slots))!=len(people) or not any(markers):continue
        raw=key("".join(v.text for v in group))
        if any(not key(x) or key(x)not in raw and key(x)not in title for x in old):continue
        previous=[key(p.get("name")) for p in people]
        if not set(previous)&set(slots) or any(k not in slots and k not in jobs and k not in title for k in previous):continue
        if any(p.get("affiliation")and key(p["affiliation"])not in raw and
                   key(p["affiliation"])not in title for p in people):continue
        match=_english(meta,art,len(slots))
        if not match:continue
        n,foreign,roman=match
        if any(p.get("roman") and key(p["roman"])not in set(map(key,roman))and
                  not (key(p["roman"])in raw and _ORG.search(p["roman"]))for p in people):continue
        if previous==slots:
            if any(p.get("roman")and key(p["roman"])!=key(q)for p,q in zip(people,roman)):continue
            new=[dict(p,affiliation=u,roman=p.get("roman")or f)for p,u,f in zip(people,units,roman)]
        else:
            if any(p.get("role")or p.get("manual")for p in people):continue
            new=[_person(k,RULES[0],roman=f,unit=u,mark=mark) for k,f,u,mark in zip(slots,roman,units,markers)]
        return Offer(RULES[0],dict(affiliations=ordered(units),authors=new),[(1,[rows[a-1],*group,r]),(n,foreign)],
                 [(1,x.text)for x in group]+[(n,s)for s in roman],
                 "职称括号断裂或标题、职称进入署名，首页与文末两列等长且顺序可对应",
                 dict(names=slots,roman=roman,units=units,roles=jobs,marks=markers,after_title=rows[a-1].text))



def _raised(block):
    return [z.text.strip().rstrip(",") for r in block for z in r.spans if
            z.size<r.size*.78 and z.baseline<r.baseline-.2*r.size and
            re.fullmatch(r"[1-9](?:,[1-9])*,?",z.text.strip())]


def _blocks(address,indices):
    """Carry a shared department prefix and its institution together, without guessing an expansion."""
    starts=list(re.finditer(r"(?:^|[,;]\s+)((?:Departments of )?)([1-9])(?=[A-Z])",address))
    if not starts or starts[0].start()!=0:return
    units=[];mapping=[]
    for j,q in enumerate(starts):
        if j and not q[1] and re.match(r"[A-Z]",address[q.end():]) and not address[q.end():].startswith(
                ("Department of ","Division of ")) and address[q.start()]==",":continue
        mapping.append(q)
    spans={}
    for j,q in enumerate(mapping):
        block=address[q.start(1):mapping[j+1].start() if j+1<len(mapping)else None]
        nums=re.findall(r"[1-9](?=[A-Z])",block)
        if len(nums)>1:
            if (not q[1] or not re.search(r" and [1-9][A-Z]",block) or
                    not all(re.search(r"(?:, | and )"+u+"[A-Z]",block)for u in nums[1:])):return
            if any(block.count(x)!=1 for x in nums):return
        elif q[1]:return
        value=re.sub(r"[1-9](?=[A-Z])","",block)
        if (not _ENORG.search(value) or ","not in value or
                not re.fullmatch(r"[A-Z][a-zA-ZÀ-ž,./’' -]{9,240}[a-zA-Z]",value)
                or re.search(r"\b(?:of|and|the|in)$",value,re.I)):return
        for u in nums:spans[u]=len(units)
        units.append(value)
    if list(spans)!=indices or len(set(map(key,units)))!=len(units):return
    if letters("".join(units))!=letters(address):return
    return units,spans


def _superscripts(meta,art,rows,old,people):
    if not (2<=len(people)<=18 and any(_FOOT.search(p.get("name")or"")for p in people)):return
    if any(p.get("affiliation")or p.get("roman")for p in people):return
    cleaned=[_FOOT.sub("",p.get("name")or"").strip()for p in people]
    for i,r in enumerate(rows[:18]):
        if i<2 or not re.match(r"1(?:Division|Department) of ",r.text):continue
        group=[rows[i-1]]
        while i-len(group)>1 and len(group)<3 and _consistent([rows[i-len(group)-1]]+group):
            group.insert(0,rows[i-len(group)-1])
        title=rows[i-len(group)-1]
        if (title.size<1.13*group[0].size or len(key(title.text))<8 or
                not any(key(field_text(meta,k)).endswith(key(title.text)) for k in ("title","title_en"))
                or group[0].size<=r.size or not .9*r.size<r.baseline-group[-1].baseline<3.5*r.size):continue
        parts=re.findall(r"([A-Z][A-Za-z.' -]+?)\s*([1-9](?:,[1-9])*)(,\*)?", " ".join(t.text for t in group))
        if len(parts)!=len(people) or [v for k,v,t in parts]!=_raised(group):continue
        if [k.strip()for k,v,t in parts]!=cleaned:continue
        if letters("".join(cleaned))!=letters("".join(t.text for t in group)):continue
        markers=[v.split(",")+(["*"] if t else []) for k,v,t in parts]
        if any(set(p.get("markers")or[])-set(ms)for p,ms in zip(people,markers)):continue
        used={s for seg in markers for s in seg if s.isdigit()}
        indices=[str(v)for v in range(1,len(used)+1)]
        if set(indices)!=used:continue
        band=[r]
        for nxt in rows[i+1:i+12]:
            if not _consistent(band+[nxt]) or nxt.font!=r.font:break
            band.append(nxt)
        if len(band)<2 or _raised(band)!=indices or i+len(band)>=len(rows):continue
        if rows[i+len(band)].baseline-band[-1].baseline<2.2*r.size:continue
        raw=" ".join(t.text for t in band)
        if not re.search(r", (?:[A-Z]{2}, )?[A-Z][a-zA-Z]{1,18}$",raw):continue
        parsed=_blocks(raw,indices)
        if not parsed or any(letters(s)not in letters(raw)for s in old):continue
        if any(len(art.occurrence(1,t.text))<2 for t in group+band):continue
        units,spans=parsed
        new=[dict(p,name=v,markers=ms)for p,v,ms in zip(people,cleaned,markers)]
        return Offer(RULES[1],dict(authors=new,affiliations=units),
                  [(1,group+band)],[(1,t.text)for t in group+band],
                  "姓名尾部残留上标公式，按实际小字号上移位置与下方连续的机构编号复原名单及共用单位",
                  dict(names=cleaned,markers=markers,addresses=units,index_to_block=spans,printed=raw))


def _schools(meta,art,rows,old,people):
    if (len(people)!=2 or not all(p.get("roman")for p in people)
            or not any(re.search(r"\$\s*\^\s*\{\d+\)\}",s)for s in old)):return
    pairs=[]
    for i,t in enumerate(rows[:20]):
        if i<1 or not _consistent([rows[i-1],t]):continue
        m=re.fullmatch(r"1\)\s*(.+?)\s*[∙·]\s*2\)\s*(.+)",t.text)
        a=re.fullmatch(r"(.+?)\s*[*]?1\)\s*[∙·]\s*(.+?)\s*[*]?2\)",rows[i-1].text)
        if not m or not a or not all(len(art.occurrence(1,x.text))>=2 for x in rows[i-1:i+1]):continue
        pairs.append((i,m.groups(),a.groups()))
    if len(pairs)!=2:return
    for (i,schools,names),term in zip(pairs,("roman","name")):
        if [key(p[term])for p in people]!=list(map(key,names)):return
        if term=="roman" and not all(_ENORG.search(s) for s in schools):return
        if term=="name" and not all(s.endswith("학교")for s in schools):return
    i,schools,_=pairs[0];j=pairs[1][0]
    if i+1>=j or j+1>=len(rows) or key(rows[j+1].text)!="abstract":return
    if not any(key(t.text) and key(t.text)in key(field_text(meta,"title"))and t.size>rows[j].size
            for t in rows[i+1:j-1]):return
    sign=[s for s in rows[j+1:] if re.match(r"^[©ⓒ]\s*(?:19|20)\d\d[., ]",s.text)]
    if (len(sign)!=1 or any(letters(x)not in letters(sign[0].text) and
                     letters(x)not in letters("".join(schools)) for x in old)):return
    return Offer(RULES[2],dict(affiliations=list(schools)),[(1,rows[i-1:i+1]+rows[j-1:j+2]+sign)],
              [(1,t)for t in (*schools,*pairs[1][1])],"两组题名下署名和单位各有一对上标，排除下方版权归属",
              dict(printed=schools,parallel=pairs[1][1],copyright=sign[0].text))


def proposals(meta,art):
    people=meta.get("authors")or[]
    old=meta.get("affiliations")or[]
    if (not people or meta.get("abstain") or not all(isinstance(s,str)for s in old)
            or not(any(not _closed(s)or "$"in s for s in old)
                    or any(_FOOT.search(p.get("name")or"")for p in people))):return
    rows=prose_lines(art.pdf[0])
    for check in (_parallel,_superscripts,_schools,_degree_note,_credit_note):
        if result:=check(meta,art,rows,old,people):yield result



def _degree_note(meta,art,rows,old,people):
    """A slash separates appointments from past degrees. Preserve an explicitly ongoing program."""
    if (len(people)!=1 or not old or people[0].get("affiliation") or not any(
            not _closed(v)and re.search(r"\([A-Z][.]|[A-Z][.]\)",v) for v in old)):return
    signed=[q for q in rows[:16]if q.text.endswith("*")and key(q.text)==key(people[0].get("name"))]
    if len(signed)!=1:return
    for i,t in enumerate(rows):
        if not t.text.startswith("* ") or t.baseline<art.pdf[0].rect.height*.58:continue
        end=next((k for k in range(i+1,min(i+7,len(rows)))if re.match(r"1\)\s",rows[k].text)),0)
        block=rows[i:end]
        if not _consistent(block) or any(len(art.occurrence(1,s.text))<2 for s in block):continue
        text=" ".join(x.text for x in block)[2:]
        if not _closed(text) or text.count(" / ")!=1 or any(key(s)not in key(text)for s in old):continue
        jobs,history=text.split(" / ")
        listing=jobs.split(", ")
        if not 2<=len(listing)<=9 or not re.search(r"\([A-Z][.][A-Za-z.]+\)",history):continue
        roles=[];orgs=[]
        for value in listing:
            m=re.fullmatch(r"([^()/]{2,65})\s+((?:겸임|대우|초빙|조|부|전임|명예)?교수|(?:담임)?목사|대표|소장|관장)",value)
            if not m:break
            orgs.append(m[1]);roles.append(m[2])
        if len(roles)!=len(listing) or not any(_ORG.search(s) for s in orgs):continue
        term=re.search(r"[.]\s+([가-힣]{2,16}대학교(?:\s+[가-힣]+대학원)?)\s+[가-힣]{1,12}[석박]사\s*과정[.]?$",history)
        if term:orgs.append(term[1])
        if len(ordered(orgs))!=len(orgs):continue
        return Offer(RULES[3],dict(affiliations=orgs),[(1,signed+block)],
               [(1,signed[0].text)]+[(1,t)for t in orgs],
               "星号脚注中任职单位与教育经历由斜线分开，旧值从学位行中间起读",
               dict(appointments=listing,roles=roles,education=history,current_school=term[1]if term else None))


def _credit_note(meta,art,rows,old,people):
    """Two starred credits bound a sequence of individually signed graduate appointments."""
    if (not 4<=len(people)<=18 or not any("제1"in x and not _closed(x)for x in old)
         or any(p.get("affiliation")for p in people)):return
    names=[key(p.get("name"))for p in people]
    if not all(re.fullmatch("[가-힣]{2,4}",s)for s in names):return
    byline=[r for r in rows[:15] if key(r.text)=="".join(names) and r.text.count("*")==3]
    if len(byline)!=1 or not byline[0].text.endswith("**"):return
    for i,r in enumerate(rows):
        first=re.fullmatch(r"\*\s+(.+?(?:학과|학부|대학교|연구소))\s+"+_JOB+r"\s+\(제1저자\)",r.text)
        if not first or r.baseline<.64*art.pdf[0].rect.height or not _consistent(rows[i:]):continue
        band=rows[i:]
        if any(len(art.occurrence(1,t.text))<2 for t in band):continue
        whole="".join(t.text for t in band[1:])
        other=re.match(r"\*\*\s+([가-힣]{3,15}(?:청|원|관|연구소)\([A-Z]{2,9}\))\s+[^,]{2,50}로,\s+(.+?학과)\s+박사\s*수료\s*\(교신저자\)",whole)
        if not other or key(other[2])!=key(first[1]):continue
        rest=whole[other.end():]
        signed=list(re.finditer(r"([가-힣]{2,4})\(([^()]+)\)",rest))
        if ([s[1]for s in signed]!=names[1:-1] or re.sub(r"[가-힣]{2,4}\([^()]+\)","",rest).strip(", ")):continue
        group=re.fullmatch(r"([가-힣]{2,9}대)\s+(.+?학과)\s*-\s*이하\s+([가-힣]{2,9}대)\s*-\s*[석박]사과정",signed[0][2])
        if not group or group[1]!=group[3] or not key(first[1]).endswith(key(group[2])):continue
        added=[]
        for s in signed[1:]:
            exam=re.fullmatch(re.escape(group[1])+r"\s+[석박]사과정(?:,\s+([가-힣 ]+(?:위원회|관|원|센터|연구소)))?",s[2])
            if not exam:break
            if exam[1]:added.append(exam[1])
        else:
            if not added:continue
            orgs=ordered([first[1],other[1],group[1]+" "+group[2]]+added)
            if any(not art.occurrence(1,x)for x in orgs):continue
            return Offer(RULES[4],dict(affiliations=orgs),[(1,byline+band)],
                   [(1,byline[0].text)]+[(1,t)for t in orgs],
                   "首页第一作者脚注与通讯脚注后接逐名括注，换行拆断学位词和人名，括号内另列单位",
                   dict(first=first[1],corresponding=other[1],signed=[s.groups() for s in signed],
                        alias=group[1],additional=added))

