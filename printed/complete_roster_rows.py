"""Follow signatures through credit lists even when a paragraph interrupts a list."""
import re

from printed.complete_names import _person
from printed.print_choice import Offer, field_text, key, letters, normalize, ordered

VERSION="complete_roster_rows_v1"
RULES=("starred_credits_among_biographies","last_signed_row_and_unit","starred_unit_with_signed_name",
       "shared_program_below_columns","indexed_institute_after_grant","correspondent_in_organization",
       "signed_credit_letter","surplus_character_in_department")
_POST=r"(?:(?:연구|조|부|전임|객원|초빙|정|명예)?교수|교사|강사|박사과정|석사과정|(?:책임|선임|전임)연구원)"
_UNIT=r"[A-Za-z가-힣·ㆍ ]{2,50}(?:학부|학과|교육과|대학교|대학원|전공|학교|병원|유치원|연구소|센터|연구원)"
_MARKED=re.compile(r"^(\*{1,9})\s*(?:제\s*1\s*저자|공저자|공동저자|주저자|교신저자)\.\s*("+_UNIT+r")\s+"+_POST+r"\.\s*E[- ]?mail\s*:\s*\S+@\S+$",re.I)
_SIGNED=re.compile(r"([가-힣]{2,4})\s*\(\s*([A-Z][A-Za-z \-’.]{1,24},\s*[A-Za-z \-’.]{2,30})\s*\)\s*(\*{1,8})")
_NOTE=re.compile(r"(\*{1,8})\s*("+_UNIT+r")\s+"+_POST+r"(?:\(\s*(?:교신저자|주저자|제1저자)\s*:\s*[^()]+@[^()]+\))?")
_WHO=re.compile(r"(?:연구비|지원|후원|연구는|본연구|발표|논문은|학술연구|대표논저)")


def _at_top(rows,i,title):
    return i and len(key(title))>=6 and any(letters("".join(s.text for s in rows[k:i]))==letters(title)
        for k in range(max(0,i-6),i))


def _biographies(meta,old,people,art,rows):
    stars=["".join(p.get("markers")or[])for p in people]
    if not (1<=len(old)<len(people) and stars==["*"*(i+1)for i in range(len(people))]):return
    line=next((i for i,t in enumerate(rows[:16]) if
               letters(t.text)==letters("".join(p["name"]for p in people))and
               re.findall(r"\*+",t.text)==stars and
               _at_top(rows,i,field_text(meta,"title"))),None)
    if not line:return
    names=[];notes=[];marks=[];ids=[]
    for j,r in enumerate(rows[line+1:],line+1):
        a=_MARKED.fullmatch(normalize(r.text))
        if not a:continue
        if (r.size>=rows[line].size or r.baseline<art.pdf[0].rect.height*.52 or
            _WHO.search(a[2])or len(art.occurrence(1,a[2]))<2):return
        notes.append(r);marks.append(a[1]);names.append(a[2]);ids.append(j)
    if (marks!=stars or len(set(names))!=len(people) or
          not set(map(key,old))<set(map(key,names)) or max(t.size for t in notes)-min(t.size for t in notes)>.4
          or len({s.split(" ")[0]for s in names})!=1):return
    gaps=[s for a,b in zip(ids,ids[1:])for s in rows[a+1:b]]
    if not gaps or not any("대표"in s.text and "논저"in s.text for s in gaps):return
    if any(q.text.startswith("*")for q in gaps):return
    return Offer(RULES[0],dict(affiliations=names),[(1,[rows[line],*rows[ids[0]:ids[-1]+1]])],
             [(1,rows[line].text),*((1,x)for x in names)],
             "作者的代表论著附注夹在星号脚注之间，后续署名的单位未入表，按星号数和电子邮箱分界恢复",
             dict(previous=old,signatures=stars,units=names,separating_notes=[g.text for g in gaps]))


def _consecutive(rows):
    return bool(rows) and all(abs(x.size-rows[0].size)<.37 and .6*x.size<x.baseline-y.baseline<2.45*x.size
                              for y,x in zip(rows,rows[1:]))


def _signed_bands(meta,old,people,art,rows):
    if not people or len(old)>len(people)or len(people)>9:return
    if any(not p.get("roman")or not re.fullmatch(r"\*+","".join(p.get("markers")or [])) for p in people):return
    for j,last in enumerate(rows[:23]):
        if key(last.text)not in ("요약","초록","국문요약","국문초록"):continue
        first=j
        while first>0 and _SIGNED.fullmatch(normalize(rows[first-1].text)):first-=1
        if not (max(2,len(people))<=j-first<=len(people)+2 and _consecutive(rows[first:j])):continue
        if (not _at_top(rows,first,field_text(meta,"title")) or rows[first-1].size<1.14*rows[first].size or
           max(q.box[2]for q in rows[first:j])-min(q.box[2]for q in rows[first:j])>rows[first].size):continue
        signed=[_SIGNED.fullmatch(normalize(t.text)).groups()for t in rows[first:j]]
        names,roman,stars=map(list,zip(*signed))
        if (stars!=["*"*(len(stars[0])+i)for i in range(len(names))]or
            len(set(names))!=len(names)or len(set(roman))!=len(names)):continue
        if any((p.get("name"),key(p.get("roman")),"".join(p.get("markers")or[]))!=(name,key(foreign),star)
               for p,(name,foreign,star) in zip(people,signed)):continue
        if any(len(art.occurrence(1,n))<2 or not art.occurrence(1,r)for n,r,_ in signed):continue
        notes=[(t,m) for t in rows[j+1:] if (m:=_NOTE.fullmatch(normalize(t.text)))and t.baseline>art.pdf[0].rect.height*.66]
        if [m[1]for t,m in notes]!=stars or not _consecutive([t for t,m in notes]):continue
        units=[m[2] for t,m in notes]
        if not set(map(key,old))<set(map(key,units)) or any(len(art.occurrence(1,x))<2 for x in units):continue
        if any(p.get("affiliation")and key(p["affiliation"])!=key(x)for p,x in zip(people,units)):continue
        if art.count<2:continue
        en=art.lines(art.count)[:18]
        gap=next((a for a in range(2,len(en)-len(names)+1)
                  if all(letters(t.text.split("(")[0])==letters(r)and "("in t.text and t.text.endswith(")")for r,t in zip(roman,en[a:]))),None)
        if not gap or not any(key(x.text)=="abstract"for x in en[:gap]):continue
        full=en[gap:gap+len(names)]
        if not all(art.occurrence(art.count,s)for s in roman):continue
        changes=dict(affiliations=ordered(units))
        if len(people)<len(names):
            rule=RULES[1];why="连排的双语姓名丢失末行且脚注漏收单位，逐个星号、末页署名和首行至摘要间的字级共同复核"
            changes["authors"]=list(people)+[_person(name,rule,roman=r,unit=units[ix],mark=s)
                                    for ix,(name,r,s) in enumerate(signed)if ix>=len(people)]
        else:
            rule=RULES[2];why="姓名列齐全但署名脚注缺单位，按星号及末页各行同序署名恢复完整机构列表"
        return Offer(rule,changes,[(1,rows[first-1:j+1]+[t for t,m in notes]),(art.count,full)],
                 [(1,x)for x in (*names,*units,*roman)]+[(art.count,x)for x in roman],why,
                 dict(previous=old,signatures=stars,units=units,names=names,roman=roman))


def _program(meta,old,people,art,rows):
    if len(old)!=1 or len(people)<2 or not old[0].endswith(("대학원","대학교")):return
    n=len(people)
    for i,r in enumerate(rows[:21]):
        if i<2*n+1 or not r.text.endswith("전공"):continue
        programs=r.text.split()
        if len(programs)!=n or len(set(programs))!=1 or not re.fullmatch(r"[가-힣]{3,22}전공",programs[0]):continue
        names=rows[i-2*n:i-n];schools=rows[i-n:i]
        if not _at_top(rows,i-2*n,field_text(meta,"title")):continue
        if [letters(x.text)for x in names]!=[letters(x["name"])for x in people]:continue
        if any(key(x.text)!=key(old[0]) for x in schools):continue
        if (max(s.baseline for s in schools)-min(s.baseline for s in schools)>.48*r.size
            or not r.size*.6<r.baseline-schools[0].baseline<r.size*2.6 or
            any(abs(q.size-r.size)>.45 for q in schools) or
            len(art.occurrence(1,programs[0]))<2 or len(art.occurrence(1,old[0]))<2):continue
        if len(rows)<i+1+n or not all(re.fullmatch(_POST+r"|석사졸업|박사졸업",q.text) for q in rows[i+1:i+1+n]):continue
        return Offer(RULES[3],dict(affiliations=[old[0]+" "+programs[0]]),[(1,rows[i-2*n:i+1+n])],
                [(1,old[0]),(1,programs[0])],"并列校名下一行的专业名被合成单个文本块，列数、专业重复次数及下方职称相符",
                dict(previous=old,programs=programs))


def _margin(meta,old,people,art,rows):
    if len(old)!=1:return
    if (len(people)==1 and re.match(r"^[~∼～]\s*\d+",old[0]) and
            re.search(r"(연구소|학회)$",old[0]) and len(rows)>12):
        label=re.sub(r"^[~∼～]\s*\d+\s*","",old[0])
        if not any(key(t.text)==key(label)for t in rows[:6]):return
        names=[i for i,r in enumerate(rows[:14]) if re.fullmatch(re.escape(people[0]["name"])+r"[1-9]\)",r.text)]
        if len(names)!=1 or key(rows[names[0]+1].text)not in ("초록","요약","국문초록"):return
        i=names[0];mark=rows[i].text[-2:]
        terms=[(t,m[1])for t in rows[i+1:] if (m:=re.fullmatch(re.escape(mark)+r"\s*("+_UNIT+r")\s+"+_POST+
            r"\s*,\s*(?:이메일|E[- ]?mail)\s*:\s*\S+@\S+",normalize(t.text)))]
        if len(terms)!=1 or len(art.occurrence(1,terms[0][1]))<2:return
        line,unit=terms[0]
        return Offer(RULES[4],dict(affiliations=[unit]),[(1,[rows[i],rows[i+1],line])],[(1,unit),(1,people[0]["name"])],
                     "卷页末端及出版单位误入机构，恢复署名序号对应的页脚任职单位并排除相邻资助说明",
                     dict(previous=old,unit=unit,mark=mark))
    if not re.fullmatch(r"교신저자\s*[:：]\s*[가-힣]{2,5}",old[0])or len(people)<2:return
    slots=[key("".join(p.get("markers")or[]))for p in people]
    if slots!=[str(i+1)for i in range(len(people))] or not any(letters(old[0]).endswith(p["name"])for p in people):return
    for i,r in enumerate(rows[1:18],1):
        if not letters(r.text)==letters("".join(p["name"]for p in people))or re.findall(r"\d+",r.text)!=slots:continue
        if i+2>=len(rows)or not key(rows[i+2].text).startswith(("abstract","요약","초록")):continue
        if not _at_top(rows,i,field_text(meta,"title"))or rows[i+1].size>=r.size:continue
        matches=list(re.finditer(r"(\d+)\s*("+_UNIT+r")\s+"+_POST,normalize(rows[i+1].text)))
        if [m[1]for m in matches]!=slots or letters("".join(m[0]for m in matches))!=letters(rows[i+1].text):continue
        us=[m[2]for m in matches]
        if not all(len(art.occurrence(1,u))>=2 for u in us):continue
        return Offer(RULES[5],dict(affiliations=ordered(us)),[(1,rows[i-1:i+3])],[(1,r.text),*((1,s)for s in us)],
                     "通讯作者标签和人名覆盖单位，按标题下方序号行提取各院系，止于摘要",
                     dict(previous=old,units=us,markers=slots))


def _credit_identity(meta,old,people,art,rows):
    """A second reading of an entire signed row. No character replacement table."""
    if not 1<=len(people)==len(old)<=6:return
    if not all(re.fullmatch(_UNIT,x) for x in old)or any(_WHO.search(t) for t in old):return
    if any(not re.fullmatch(r"[가-힣]{2,5}",p.get("name")or"")for p in people):return
    names=[p["name"] for p in people]
    title=field_text(meta,"title")
    band=[];units=[];marks=[]
    for i,line in enumerate(rows[:16]):
        if i<1 or not _at_top(rows,i,title)or rows[i-1].size<line.size*1.13:continue
        summary=key(rows[i+1].text) if i+1<len(rows)else""
        if len(names)==1 and summary in ("논문요약","초록","국문초록","요약"):
            m=re.fullmatch(re.escape(names[0])+r"\s+("+_UNIT+r")",normalize(line.text))
            if m and line.box[0]>art.pdf[0].rect.width*.43:
                band=[line];units=[m[1]];break
        signed=re.findall(r"([가-힣]{2,5})\s*(\*+)",normalize(line.text))
        if (not signed or [m[0]for m in signed]!=names or letters(line.text)!=letters("".join(names)) or
            [m[1]for m in signed]!=["".join(p.get("markers")or[])for p in people]):continue
        marks=[m[1]for m in signed]
        if len(set(marks))!=len(marks):continue
        band=[line]
        for name,mark in signed:
            matched=[]
            for t in rows[i+1:]:
                if t.baseline<art.pdf[0].rect.height*.65 or t.size>=line.size or "@" not in t.text:continue
                m=re.fullmatch(re.escape(mark)+r"\s*(?:(?:주저자|교신저자|제1저자)\s*:\s*"+re.escape(name)+
                    r"\s*,\s*)?("+_UNIT+r")\s*(?:,?\s+"+_POST+r"\s*[,|]\s*\S+@\S+|\((?:교신저자|주저자|제1저자),\s*\S+@\S+\))",
                    normalize(t.text))
                if m:matched.append((t,m[1]))
            if len(matched)!=1:break
            band.append(matched[0][0]);units.append(matched[0][1])
        if len(units)!=len(people):return
        break
    if (not band or len(units)!=len(old) or set(map(key,units))==set(map(key,old))
          or len(set(units))!=len(old)):return
    # Require one structurally identified discrepancy, the exact same type of unit,
    # corroboration of both readings and intact remaining identities.
    changed=[i for i,x in enumerate(units)if key(x)!=key(old[i])]
    if len(changed)!=1:return
    idx=changed[0];before=key(old[idx]);now=key(units[idx])
    if not (before.endswith(now[-3:]) and len(now)>=5 and art.occurrence(1,old[idx])
            and all(art.occurrence(1,t)for t in units)):return
    if len(before)==len(now):
        if (before[:2]!=now[:2] and before[2:]!=now[2:] or
            len(before)>8 and before[-5:]!=now[-5:]):return
        rule=RULES[6];why="机构整行与认证署名一一对应，PDF 字层及同位置识别通道复证校名或中心名，排除异读字"
    else:
        if (len(art.occurrence(1,units[idx]))<2 or not before.startswith(now[:5]) or
            not before.endswith(now[-4:])or not now.endswith("학과")):return
        rule=RULES[7];why="院系名中间出现 OCR 多字，完整星号署名、职称和邮箱独立限定院系原文"
    if not all(art.occurrence(1,x)for x in names):return
    if not all(letters(u)in letters(art.reread(1,t))for u,t in zip(units,band[-len(units):])):return
    updates=dict(affiliations=units)
    if any(p.get("affiliation")for p in people):
        if any(p.get("affiliation")and key(p["affiliation"])!=key(x)for p,x in zip(people,old)):return
        updates["authors"]=[dict(p,affiliation=u)if p.get("affiliation")else p for p,u in zip(people,units)]
    return Offer(rule,updates,[(1,band)],[(1,x)for x in (*names,*units)],why,
                 dict(previous=old,units=units,markers=marks,alternate_channel=art.occurrence(1,old[idx])))


def proposals(meta,art):
    people=meta.get("authors")or[]
    old=meta.get("affiliations")or[]
    if (not old or not people or meta.get("abstain") or not all(isinstance(x,str)for x in old)
            or not any(re.search("[가-힣]",s)for s in old)):return
    rows=art.lines(1)
    for reader in (_biographies,_signed_bands,_program,_margin,_credit_identity):
        if p:=reader(meta,old,people,art,rows):
            yield p
            return

