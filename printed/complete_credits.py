"""Read signed appointments as blocks, including uncommon unit endings and continued notes."""
from copy import deepcopy
import re

from printed.print_choice import Offer,key,normalize,ordered,field_text
VERSION="complete_credits_v1"
RULES=("contact_then_employer","abbreviated_institution_under_credit","current_post_after_degree",
       "running_title_inside_address","contributor_bios_before_issn","degree_topic_in_employment",
       "marked_parallel_staff_credit","signed_department_in_note")


def _token(s):
    return normalize(s.replace("\u200c","").replace("\u200b",""))


def _compact(band):
    return (len(band)>=2 and all(abs(q.size-band[0].size)<.5 and
            .6*q.size<q.baseline-p.baseline<2.35*q.size for p,q in zip(band,band[1:])))


def _pair(meta,art,rows,old,authors):
    if len(old)!=1 or len(authors)!=2 or any(a.get("affiliation")for a in authors):return
    if ["".join(a.get("markers")or[])for a in authors]!=["*","**"]:return
    for i,t in enumerate(rows):
        if t.baseline<art.pdf[0].rect.height*.68 or not t.text.startswith("*"):continue
        group=rows[i:i+4]
        if len(group)==4 and _compact(group):
            names=[];units=[]
            for j,person in enumerate(authors):
                tag,item=group[2*j:2*j+2]
                m=re.fullmatch(r"([*]{1,2})\s*([A-Za-zÀ-ž .'-]{3,55})\((?:제1저자|교신저자),\s*[^()\s]+@[^()\s]+\)",_token(tag.text))
                u=_token(item.text)
                if (not m or m[1]!="*"*(j+1)or key(m[2])!=key(person.get("name")) or
                        not re.fullmatch(r"[a-zA-ZÀ-ž .-]{6,82}",u) or len(u.split())<2 or
                        item.box[0]-tag.box[0]<.5*t.size or abs(item.box[0]-group[1].box[0])>2
                        or len(art.occurrence(1,u))<2 or len(art.occurrence(1,m[2]))<2):
                    break
                names.append(m[2]);units.append(u)
            if len(set(units))==2 and old[0]in units:
                aligned=[dict(p,affiliation=u)for p,u in zip(authors,units)]
                return Offer(RULES[0],dict(affiliations=units,authors=aligned),[(1,group)],
                    [(1,z)for z in names+units],"作者联系行下各有同缩进单位，按署名顺序收全两行",
                    dict(order=names,units=units,matching="byline, stars, mail, indent and independent readings"))
        if (i+2==len(rows)and _compact(rows[i:])and abs(t.box[0]-rows[i+1].box[0])<1.8
                and _token(t.text).lstrip("* ")==old[0] and
                re.fullmatch(r"[가-힣]{2,8}대\s+[가-힣]{2,15}연구소",old[0])):
            last=re.fullmatch(r"\*{2}\s*([가-힣]{2,8}대)",_token(rows[-1].text))
            if not last or key(last[1])in key(old[0]) or len(art.occurrence(1,last[1]))<2:continue
            signature=".*".join(re.escape(a["name"])+r"\s*\*{"+str(j+1)+r"}"for j,a in enumerate(authors))
            tags=[v for v in rows[:i]if re.fullmatch(signature,_token(v.text))]
            if len(tags)!=1:continue
            pinned=any(x.get("type")=="Footnote" and key(old[0]+last[1])==key(x.get("main_text")) for x in art.units(1))
            if not pinned:continue
            return Offer(RULES[1],{"affiliations":old+[last[1]]},[(1,tags+rows[i:])],
                [(1,z)for z in [tags[0].text,old[0],last[1]]],"同一脚注第二行使用学校简称，完整保留原刊简称",
                dict(order=[a["name"]for a in authors],unexpanded=last[1]))


def _present(art,rows,old,authors):
    if not (len(old)==len(authors)==1 and re.fullmatch(r"[가-힣]{2,12}대학교",old[0]) and
            authors[0].get("affiliation")==old[0] and art.count>=3):return
    a=authors[0]
    tags=[q for q in rows[:18]if key(q.text)==key(a["name"]+old[0])]
    if len(tags)!=1:return
    for n in range(art.count-1,art.count+1):
        tail=art.lines(n)
        for i,t in enumerate(tail[:-1]):
            m=re.fullmatch(r"\*\s*"+re.escape(a["name"])+r"[은는]\s+[^,]+대학교\s+[^,]+학위[를을]\s+받았으며,\s*"
                           +re.escape(old[0])+r"\s+([가-힣]{2,8})",_token(t.text))
            if not m or not _compact(tail[i:i+2]):continue
            u=tail[i+1]
            m2=re.match(r"^([가-힣]{1,14}(?:센터|연구소|학과))\s+(?:연구|부|조|전임)?교수로 재직 중이다\.",_token(u.text))
            if not m2 or abs(t.box[0]-u.box[0])>1.2:continue
            joined=old[0]+" "+m[1]+m2[1]
            if len(art.occurrence(n,joined))<2:continue
            return Offer(RULES[2],dict(affiliations=[joined],authors=[dict(a,affiliation=joined)]),
                [(1,tags),(n,[t,u])],[(1,tags[0].text),(n,joined)],"首页学校在作者简介中另有跨行任职机构，排除此前就读学校",
                dict(assignment=joined,boundary="current post, before job title"))


def _running(meta,art,rows,old,authors):
    if len(old)<2 or len(authors)!=1 or not re.fullmatch(r"[가-힣]{2,15}대학교",old[0]):return
    heading=key(field_text(meta,"title"))
    if not all(len(key(q))>=12 and heading.startswith(re.sub(r"\d+$","",key(q)))for q in old[1:]):return
    labels=[q for q in rows[:16]if re.fullmatch(re.escape(authors[0]["name"].replace(" ",""))+r"\*{2}",_token(q.text).replace(" ",""))]
    notes=[q for q in rows if re.fullmatch(r"\*{2}\s*"+re.escape(old[0])+r"\s+(?:강사|교수)[.]\s*E-mail:\s*\S+@\S+",_token(q.text),re.I)]
    if len(labels)==len(notes)==1 and labels[0].baseline<notes[0].baseline and len(art.occurrence(1,old[0]))>=2:
        return Offer(RULES[3],{"affiliations":old[:1]},[(1,labels+notes)],[(1,old[0]),(1,authors[0]["name"])],
                     "署名脚注完整，另两行与本篇题名及带页码的短标题重合",
                     dict(header=field_text(meta,"title"),not_units=old[1:]))


def _academic(art,rows,old,authors):
    if not (len(authors)>=2 and len(old)==2 and any("©"in normalize(v)for v in old)
            and not any(a.get("affiliation")for a in authors)):return
    for i,row in enumerate(rows):
        if "ISSN"not in row.text or key(old[0])not in key(row.text)or i==len(rows)-1:continue
        if key(old[1])not in key(rows[i+1].text):continue
        for j in range(max(0,i-2*len(authors)),i):
            group=rows[j:i]
            if not _compact(group):continue
            text=" ".join(_token(t.text)for t in group)
            x=re.split(r"\(email:\s*[^() @]+@[^() @]+\)[.]?\s*",text)
            if len(x)!=len(authors)+1 or x[-1].strip():continue
            units=[];anchors=[]
            for p,a in zip(x,authors):
                m=re.fullmatch(r"(?:\d+ )?"+re.escape(a["name"])+r" is (?:a|an) (?:Lecturer|Professor|Ph[.]D[.]? Student)"
                               r"(?: (Dept[.] of [A-Za-z ]+?))? at ([A-Z][A-Za-z -]{2,36}University|[A-Z]{3,9})",p.strip())
                if not m:break
                u=(m[1]+" at " if m[1]else"")+m[2]
                if len(art.occurrence(1,u))<2:break
                units.append(u);anchors.extend([(1,a["name"]),(1,u)])
            if len(units)!=len(authors):continue
            return Offer(RULES[4],{"affiliations":ordered(units),
                "authors":[dict(a,affiliation=u)for a,u in zip(authors,units)]},[(1,group)],anchors,
                "刊名版权行覆盖了署名单位，按每个姓名、职位、单位和邮箱的顺序复核",
                dict(units=units,stop=row.record()))


def _degree(art,rows,old,authors):
    if not (old and "학위논문"in old[0] and "수정" in old[0] and "작성" in old[0]):return
    for i,row in enumerate(rows):
        if (not _token(row.text).startswith("* 본 논문은")or key(old[0])not in key(row.text)
                or key(authors[0]["name"])not in key(row.text)):continue
        group=rows[i+1:i+1+len(authors)]
        if len(group)!=len(authors) or not _compact([row]+group):continue
        units=[];anchors=[]
        for j,t in enumerate(group):
            m=re.fullmatch(r"([*]{2,}) ([가-힣]+대학교 [가-힣· ]+(?:과정|학과|전공)) (석사|박사|교수)"
                           r"(?:,\s*([가-힣]+연구원) 연구원)?\((?:단독저자|주저자|교신저자):\s*[^@\s]+@[^)\s]+\)",_token(t.text))
            if not m or len(m[1])!=j+2:break
            units.extend([m[2]]+([m[4]]if m[4]else[]));anchors.append((1,t.text))
        if (len(anchors)==len(authors) and len(units)>=1 and
                all(any(key(p)in key(q)for q in old[1:]) and len(art.occurrence(1,p))>=2 for p in units)):
            return Offer(RULES[5],{"affiliations":ordered(units)},[(1,[row]+group)],anchors,
                "排除首条学位论文改写声明，保留带署名角色和邮箱的任职单位",
                dict(declaration=row.record(),complete_units=units))


def _nulls(art,rows,old,authors):
    if not any("\x00"in v for v in old):return
    who=[q for q in authors if q.get("affiliation")]
    if len(who)!=1 or "\0"not in who[0]["affiliation"]:return
    idx=[i for i,t in enumerate(rows)if re.match(r"^\*{2,} ",t.text) and " | "in t.text]
    if not idx or len(idx)!=len(authors) or idx[-1]+1>=len(rows)or "@"not in rows[idx[-1]+1].text:return
    block=rows[idx[0]:idx[-1]+2]
    if not _compact(block):return
    titles=[];annotated=deepcopy(authors);anchors=[]
    for j,(a,start,stop)in enumerate(zip(annotated,idx,idx[1:]+[idx[-1]+2])):
        text=" ".join(_token(t.text)for t in rows[start:stop])
        m=re.fullmatch(r"([*]{2,}) ([가-힣]+대학교 [가-힣· ]+?) (?:석사과정|연구교수|교수)(?:\([가-힣]+저자\))? \| "
                       r"(?:Master’s Course|Research Professor|Professor), ([A-Z][A-Za-z &,]+University) \| "
                       r"(?:(?:First|Corresponding) Author \| )?\S+@\S+ \|",text)
        if not m or m[1]!="".join(a.get("markers",())):return
        if a.get("affiliation"):
            if key(a['affiliation'])!=key(m[3]):return
            a["affiliation"]=m[3]
        titles.append(m[2]);anchors.extend([(1,m[2]),(1,m[3])])
    if all(any(key(u)in key(v)for v in old)for u in titles):
        return Offer(RULES[6],dict(affiliations=ordered(titles),authors=annotated),[(1,block)],anchors,
            "署名脚注含空字符和角色残片，按星号及双语竖线恢复单位，保留英文关联",
            dict(labels=titles,markers=[a["markers"]for a in annotated]))


def proposals(meta,art):
    old=meta.get("affiliations")or[]
    people=meta.get("authors")or[]
    if not old or not people or not all(isinstance(s,str)for s in old):return
    rows=art.lines(1)
    for prop in (_pair(meta,art,rows,old,people),_present(art,rows,old,people),
                 _running(meta,art,rows,old,people),_academic(art,rows,old,people),
                 _degree(art,rows,old,people),_nulls(art,rows,old,people),
                 detailed_positions(RULES[7],art,rows,old,people)):
        if prop:yield prop


def detailed_positions(rule,art,rows,old,people,*,attached=False):
    """Match each parenthetical school to the department under the same footnote number."""
    if not 2<=len(people)<=8 or not old:return
    label=key(people[-1].get("name")) in ("요약","국문초록")
    if label and (people[-1].get("roman")or people[-1].get("role")):return
    roster=people[:-1]if label else people
    if len(roster)<2:return
    linepat=r"([가-힣]{2,5})\s*(\d{1,2}\))\s*\(([가-힣]{2,14}대학교)\)"
    names=[(i,m.groups())for i,s in enumerate(rows[:21])if(m:=re.fullmatch(linepat,_token(s.text)))]
    if len(names)!=len(roster)or names[-1][0]-names[0][0]!=len(roster)-1:return
    byline=rows[names[0][0]:names[-1][0]+1]
    if not _compact(byline)or byline[-1].baseline>art.pdf[0].rect.height*.65:return
    numbers=[int(g[1][:-1])for _,g in names]
    if numbers!=list(range(numbers[0],numbers[0]+len(names))):return
    if label:
        place=names[-1][0]+1
        if (place>=len(rows) or key(rows[place].text)!=key(people[-1]["name"]) or
            not re.fullmatch(r"[〈<【]\s*(?:요\s*약|국문초록)\s*[〉>】]",_token(rows[place].text))):return
        byline=byline+[rows[place]]
    if not attached and not label:
        if ordered(g[2]for _,g in names)!=old:return
        if any(a.get("markers")!=[g[1]] for a,(_,g) in zip(roster,names)):return
    else:
        if any(not any(key(u)in key(t.text)for t in byline[:len(roster)])for u in old):return
    positions=[];anchors=[];notes=[];new=[]
    for i,(person,(_,g))in enumerate(zip(roster,names)):
        if (person["name"]!=g[0] or person.get("affiliation")!=g[2] or
                len(art.occurrence(1,byline[i].text))<2):return
        rx=re.escape(g[1])+r"\s+("+re.escape(g[2])+r" [가-힣· ]{1,22}(?:학과|교육과|학부|연구소|전공)) " \
            r"(?:조교수|부교수|교수|강사|박사수료|박사과정|(?:전임)?연구원)" \
            r"(?:\s*/\s*교신저자:\s*\S+@\S+)?"
        candidates=[(r,m[1])for r in rows if r.baseline>.7*art.pdf[0].rect.height and
                    (m:=re.fullmatch(rx,_token(r.text)))]
        if len(candidates)!=1:return
        t,unit=candidates[0]
        if len(art.occurrence(1,unit))<2:return
        positions.append(unit);notes.append(t)
        anchors.extend([(1,byline[i].text),(1,unit)])
        new.append(dict(person,affiliation=unit,markers=[g[1]]))
    if (not _compact(notes)or not any("교신저자"in s.text and "@"in s.text for s in notes)
            or max(t.box[0]for t in notes)-min(t.box[0]for t in notes)>1.8):return
    if label and people[-1].get("affiliation")and people[-1]["affiliation"]not in positions:return
    return Offer(rule,dict(authors=new,affiliations=ordered(positions)),[(1,byline),(1,notes)],anchors,
        "署名简写和同号脚注共同确定院系，排除职称及摘要标签",
        dict(numbers=numbers,schools=[g[2]for _,g in names],units=positions,label_excluded=label))

