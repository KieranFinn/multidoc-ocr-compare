"""Reject spurious institution duplicates and retain job labels outside organization names."""
import re
from copy import deepcopy

from printed.print_choice import Offer, key, ordered
from layoutx.printed_geometry import ocr_sources

VERSION="complete_credit_boundaries_v1"
RULES=("same_printed_signature","signed_duplicate_credit","conjoined_appointments","funding_after_signed_unit",
       "parenthesized_contact_label")


def _single(rows,people,old,art):
    if len(people)!=1 or len(old)!=2:
        return
    person=people[0]
    wrong=person.get("affiliation")
    if (wrong not in old or person.get("affiliation_source") or person.get("page")!=1
            or not re.fullmatch("[가-힣]{2,5}",person.get("name",""))):
        return
    actual=old[1-old.index(wrong)]
    if (not all(re.fullmatch("[가-힣]{2,12}대학교",v)for v in old) or len(wrong)!=len(actual)
            or sum(a!=b for a,b in zip(wrong,actual))!=1
            or any(wrong in x.text for x in rows)):
        return
    by=person["name"]+" "+actual
    old_by=person["name"]+" "+wrong
    if (person.get("evidence") or {}).get("line")!=old_by:
        return
    for j,r in enumerate(rows[1:12],1):
        if (r.text!=by or j+1>=len(rows) or key(rows[j+1].text) not in {"논문요약","국문초록","요약","초록"}
                or rows[j-1].size<1.12*r.size):
            continue
        sources=ocr_sources(art.units(1))
        def witnesses(s):
            return {ch:uid for ch,parts in sources.items()for uid,text in parts if key(text)==key(s)}
        right,noise=witnesses(by),witnesses(old_by)
        if len(right)<2 or len(noise)!=1 or set(noise.values())!=set(right.values()):
            continue
        also=[x for x in rows[j+2:]if actual in x.text and x.text.startswith("*")]
        if len(also)!=1:
            continue
        row=dict(deepcopy(person),affiliation=actual,affiliation_source=dict(
            rule=RULES[0],page=1,physical=by,previous=wrong,confirmed=right,rejected=noise))
        yield Offer(RULES[0],dict(authors=[row],affiliations=[actual]),
                    [(1,[r,rows[j+1],also[0]])],[(1,by),(1,actual)],
                    "单人署名同一识别块分叉出第二个校名，按印本、两路识别和另一原刊行同步更正作者绑定",
                    dict(repeated=also[0].text,attested=right,dissent=noise,previous=wrong))
        return


_CREDIT=re.compile(r"(\*{1,6})\s*(제1저자|교신저자),\s*(.+?),\s*[\w.+-]+@[\w.-]+\.[A-Za-z]+")
_ORG=re.compile(r"([가-힣· ]{2,55}(?:학과|학부|협동과정|협회|연구소)) (박사과정|석사과정|대리|과장|조교수|부교수|교수)")


def _split_labels(rows):
    postings=[]
    for row in rows:
        m=_CREDIT.fullmatch(row.text)
        if not m:
            return
        values=re.split(r",\s+",m[3])
        for val in values:
            part=_ORG.fullmatch(val)
            if not part:
                return
            postings.append(dict(mark=m[1],label=m[2],unit=part[1],post=part[2],printed=val))
    return postings


def _label_duplicate(rows,people,old,art):
    if (len(people)!=2 or any(p.get("affiliation")for p in people)
            or len(old)<2 or not old[-1].startswith("제1자, ")):
        return
    duplicate=old[-1].removeprefix("제1자, ").split(", ")
    if not duplicate or not all(t in old[:-1]for t in duplicate):
        return
    names=[p.get("name","")for p in people]
    signs=["".join(p.get("markers")or[])for p in people]
    if (not all(re.fullmatch("[가-힣]{2,5}",v)for v in names) or
            not all(re.fullmatch(r"\*{1,6}",v)for v in signs) or len(signs[0])+1!=len(signs[1])):
        return
    byline=[s for j,s in enumerate(rows[:16])if j+1<len(rows)
            and re.split(r"\s*[·∙⋅]\s*",s.text)==[v+w for v,w in zip(names,signs)]
            and key(rows[j+1].text) in {"국문초록","요약","논문요약","초록"}]
    if len(byline)!=1:
        return
    notes=[r for r in rows if _CREDIT.fullmatch(r.text)]
    if (len(notes)!=2 or rows.index(notes[0])+1!=rows.index(notes[1])
            or notes[0].baseline<.57*art.pdf[0].rect.height
            or max(v.size for v in notes)>byline[0].size or abs(notes[0].size-notes[1].size)>.3
            or not all(len(art.occurrence(1,v.text))>=2 for v in notes)):
        return
    post=_split_labels(notes)
    if (not post or list(dict.fromkeys(v["mark"]for v in post))!=signs or
            any(v["label"]!=("제1저자" if v["mark"]==signs[0]else "교신저자")for v in post)):
        return
    institutions=ordered(v["unit"]for v in post)
    if (not all(any(t in (v['unit'],v['printed'])for v in post)for t in old[:-1])
            or any(not any(v['unit'] in t for t in old[:-1])for v in post)):
        return
    yield Offer(RULES[1],dict(affiliations=institutions),
                [(1,byline+notes)],[(1,name)for name in names]+[(1,v['printed'])for v in post],
                "第一作者标签漏一个字后重复进入单位，逐个核对星号与作者职务，保留全部独立机构及原职务记录",
                dict(byline=names,positions=post,discarded_duplicate=old[-1]))


_JOBS=re.compile(r"([가-힣]{2,12}대(?:학교)? [가-힣·]{2,25}연구(?:소|원)) (교수|원장|연구원) 및 "
                 r"([가-힣]{2,12}대(?:학교)? [가-힣·]{2,25}연구(?:소|원)) (객원연구원|연구원|교수)")


def _appointments(rows,people,old,art):
    if (len(people)!=1 or len(old)!=1 or people[0].get("affiliation")
            or not (m:=_JOBS.fullmatch(old[0])) or m[1]==m[3]):
        return
    name=people[0].get("name")or ""
    if not re.fullmatch("[가-힣]{2,5}",name):
        return
    for i,r in enumerate(rows[:15]):
        if (i<2 or r.text!=m[0] or rows[i-1].text.rstrip("*").strip()!=name
                or rows[i-2].size<1.2*rows[i-1].size or r.size>rows[i-1].size
                or not .65*r.size<=r.baseline-rows[i-1].baseline<=3.1*r.size
                or len(art.occurrence(1,r.text))<2):
            continue
        yield Offer(RULES[2],dict(affiliations=[m[1],m[3]]),
                    [(1,rows[i-1:i+1])],[(1,name),(1,m[1]),(1,m[3])],
                    "单人署名有两段独立的大学与研究机构，各自以职务闭合，单位错连成一项",
                    dict(positions=[dict(unit=m[1],post=m[2]),dict(unit=m[3],post=m[4])],
                         printed=m[0]))
        return


def proposals(meta,art):
    people=meta.get("authors")
    old=meta.get("affiliations")
    if (not people or not old or not art.count or meta.get("abstain") or
            not all(isinstance(t,str) and t for t in old)):
        return
    rows=art.lines(1)
    for fn in (_single,_label_duplicate,_appointments,_funding,_tagged):
        yield from fn(rows,people,old,art)



def _funding(rows,people,old,art):
    if len(people)!=1 or len(old)!=2 or not people[0].get("affiliation"):
        return
    person=people[0]
    org=person["affiliation"]
    if org not in old or not re.fullmatch(r"[가-힣]{2,12}대학교",org):
        return
    second=old[1-old.index(org)]
    if (not second.startswith(org+" ") or
            not re.fullmatch(r".{2,72}의 지원을 받았(?:음|다)",second)):
        return
    first=person["name"]+" "+org
    head=[i for i,r in enumerate(rows[:15]) if i>0 and i+1<len(rows) and r.text==first
          and rows[i-1].size>r.size*1.2 and "*" in rows[i-1].text
          and key(rows[i+1].text)in {"요약","논문요약","초록","국문초록"}]
    grants=[r for r in rows if r.baseline>.6*art.pdf[0].rect.height and
            re.fullmatch(r"\*\s*(?:이 논문은|본 연구는) "+re.escape(second)+r"\.",r.text)]
    if len(head)!=1 or len(grants)!=1:
        return
    if len(art.occurrence(1,first))<2 or len(art.occurrence(1,grants[0].text))<2:
        return
    k=head[0]
    yield Offer(RULES[3],dict(affiliations=[org]),[(1,rows[k-1:k+2]+grants)],
                [(1,first),(1,grants[0].text)],
                "署名只有一个单位，同校资助句由题名脚注引出，误入机构列表",
                dict(credit=first,separate_funding_note=grants[0].text,author_link_preserved=True))



_ROUND=re.compile(r"(\*{1,6})\s*\((제1저자|주저자|공동저자|교신저자)\) "
                  r"([가-힣·․ ]+대학교 [가-힣·․ ]+학과) (조교수|부교수|교수|박사|석사), "
                  r"(?i:e-?mail)\s*:\s*[\w.+-]+@[\w.-]+\.[A-Za-z]+")


def _tagged(rows,people,old,art):
    if (not 2<=len(people)==len(old)<=6 or any(t.get("affiliation") for t in people)
            or not any(re.match(r"^\(?(제1저자|주저자|공동저자|교신저자)\)",s)for s in old)):
        return
    names=[p.get("name","")+"".join(p.get("markers")or[])for p in people]
    if not all(re.fullmatch(r"[가-힣]{2,5}\*+",v) for v in names):
        return
    author=[r for r in rows[:18]if re.split(r"\s*[,·⋅]\s*",r.text)==names]
    parts=[(r,m)for r in rows if (m:=_ROUND.fullmatch(r.text))]
    if len(parts)!=len(old)or len(author)!=1 or any(
            r.baseline<.54*art.pdf[0].rect.height or len(art.occurrence(1,r.text))<2 for r,m in parts):
        return
    values=[]
    labels=[]
    for j,((r,m),s)in enumerate(zip(parts,old)):
        if m[1]!="*"*(j+1) or not names[j].endswith(m[1]) or names[j].count("*")!=j+1:
            return
        v=re.sub(r"^\(?"+re.escape(m[2])+r"\)\s+","",s)
        if key(v)!=key(m[3]):
            return
        values.append(v)
        labels.append(dict(number=j+1,printed=r.text,role=m[2],position=m[4]))
    if len(set(map(key,values)))!=len(values) or old==values:
        return
    yield Offer(RULES[4],dict(affiliations=values),[(1,author+[r for r,m in parts])],
                [(1,v)for v in values]+[(1,author[0].text)],
                "同版星号署名给出括号作者身份，单位左界误含身份标签，仅分离与序号相符的完整标签",
                dict(signed=labels))

