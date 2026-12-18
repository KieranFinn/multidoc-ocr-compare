"""Match repeated contributor profiles to a separately printed complete byline.
One bilingual contributor occupies one slot even when a preceding stage emitted
one record per spelling. Only explicitly associated local affiliations are linked.
"""
import re
from copy import deepcopy
from dataclasses import dataclass

from .anchors import support
from .credits import parse_credit,parse_text
from .regions import UNIT,letters,page_view,short_name
from .units import unit,divided

PERSON=re.compile(r"^((?:제\s*\d+|주|공동(?:\s*및\s*교신)?|교신)\s*저자)\s*[:：]?\s*"
        r"((?:[가-힣]\s*){2,5}|[A-Z][a-zA-Z.-]+(?:\s+[A-Z][a-zA-Z.-]+){1,3})$")
PREFIX=re.compile(r"^(?:Dr|Prof)\.\s+",re.I)
POST=re.compile(r"(?i)\b(?:director|designer|researcher|engineer|manager|student)\b")
POSITIONS={"디자이너":"designer","이사":"director","연구원":"researcher","엔지니어":"engineer"}

def enterprise(profile):
    """A trade name and a role must occupy separate slots on both printed lines."""
    left,right=profile.address,profile.foreign_address
    if min(len(left.proof),len(right.proof))<2 or "@"in right.value:return
    native=re.fullmatch(r"([가-힣]{2,18})\s+([가-힣]{2,6})",left.value)
    other=re.fullmatch(r"([A-Za-z][A-Za-z&. -]{1,38}),\s*([A-Za-z]+)",right.value)
    if not(native and other and POSITIONS.get(native[2])==other[2].lower()):return
    if re.search(r"프리랜서|개인|독립|무소속|freelanc|independent",left.value+right.value,re.I):return
    return dict(office=native[1],position=native[2],native=left.evidence(),other=right.evidence())

@dataclass(frozen=True)
class Profile:
    native:str
    roman:str
    role:str
    opening:object
    other:object
    address:object
    office:tuple
    foreign_address:object=None

def records(page):
    starts=[(i,q)for i,r in enumerate(page.lines)if (q:=PERSON.fullmatch(r.raw.strip()))]
    if not starts:return
    out=[]
    for pos,(i,m)in enumerate(starts):
        person=page.lines[i]
        if len(person.proof)<2 or person.margin>=2:return
        # Right-aligned side-by-side blocks may be interleaved in PDF order.
        # Match the edge of each block, never borrow the next person's lines.
        same_row=any(j!=i and abs(page.lines[j].y-person.y)<0.45*person.pt for j,_ in starts)
        end=next((j for j,_ in starts[pos+1:] if page.lines[j].y>person.y+0.45*person.pt),len(page.lines))
        lines=[r for r in page.lines[i+1:end]if r.y>person.y+0.5*person.pt and
               (not same_row or abs(r.end-person.end)<1.25*person.pt)][:7]
        if len(lines)<3:return
        addr=lines[0]
        office=unit(addr.value)
        # A contributor may give an occupation in place of a workplace.
        # It can delimit the profile but is never promoted to an institution.
        if not (office or UNIT.search(addr.value) or re.fullmatch(r"[가-힣]{2,15}(?:연구자|작가|디자이너|연구가|이사)",addr.key))or not addr.proof:return
        if len(addr.proof)<2:office=None
        if not (person.aligned(addr) and 0.55< (addr.y-person.y)/person.pt <2.5):return
        options=[]
        for j,r in enumerate(lines[1:],1):
            if r.y-person.y>8*person.pt or "@"in r.raw:break
            if (not r.aligned(person)or not 0.6*person.pt<r.pt<=1.1*person.pt
                or len(r.proof)<2 or UNIT.search(r.value)or POST.search(r.value)or len(r.key)>36):continue
            parsed=parse_text(PREFIX.sub("",r.value))if PREFIX.match(r.value)else parse_credit(r)
            if len(parsed)!=1:continue
            english=PREFIX.sub("",parsed[0])
            if not (","in english or short_name(english)or re.fullmatch(r"(?:[A-Z][a-z]+ ){2}[a-z]{2,10}",english)):continue
            if len(support(page,r,english))<2:continue
            tail=lines[j+1:j+4]
            if not any("@"in t.raw or UNIT.search(t.raw)or POST.search(t.raw)or
                    re.match(r"(?i)^Dept\.",t.value)for t in tail):continue
            options.append((r,english,tail[0]))
        if len(options)!=1:return
        other,english,work=options[0]
        name=m[2].strip()if m[2].isascii()else letters(m[2])
        if name.isascii() and letters(name)!=letters(english):return
        if len(addr.proof)<2 and (len(person.proof)<3 or len(other.proof)<3):return
        out.append(Profile(name,english,m[1].strip(),person,other,addr,office,work))
    if any(len({letters(getattr(t,col))for t in out})!=len(out)for col in ("native","roman")):return
    return out

def ordering(doc,profiles):
    """A complete separately printed row defines the order of the profiles."""
    names=[letters(x.native)for x in profiles]
    possible={}
    for n in ("2","3"):
        if n not in doc["pages"]:continue
        page=page_view(doc,n)
        if page.rotation:continue
        for line in page.lines:
            if line.margin or line.y>0.55*page.height:continue
            s=letters(line.raw.replace("ž","").replace("ㆍ",""))
            if len(s)!=sum(map(len,names)) or any(s.count(v)!=1 for v in names):continue
            indices=tuple(sorted(range(len(names)),key=lambda j:s.index(names[j])))
            if s!="".join(names[i]for i in indices)or not all(len(support(page,line,v))>=2 for v in names):continue
            possible[indices]=line
    if len(possible)==1:return [profiles[i]for i in next(iter(possible))]
    if not possible:return profiles

def confirmation(doc,people):
    for n in ("2","3"):
        if n not in doc["pages"]:continue
        page=page_view(doc,n)
        if page.rotation:continue
        seen={}
        for col in ("native","roman"):
            names=[letters(getattr(s,col))for s in people]
            for line in page.lines:
                if line.margin or line.y>0.55*page.height:continue
                actual=letters(line.raw.replace("ž","").replace("ㆍ",""))
                if actual!="".join(names):continue
                if any(len(support(page,line,name))<2 for name in names):continue
                seen[col]=line
                break
        if seen:return seen
    return {}

def bind(doc,base):
    authors=base.get("authors")or[]
    if not authors or "1" not in doc["pages"]:return
    if not any("저자"in x["text"].replace(" ","")for x in doc["pages"]["1"]["rows"]):return
    page=page_view(doc,1)
    people=records(page)
    if not people or len(people)>15:return
    people=ordering(doc,people)
    if not people:return
    counter=confirmation(doc,people)
    if not counter:return
    aliases={letters(n):i for i,s in enumerate(people)for n in (s.native,s.roman)}
    occupied=[[]for _ in people]
    redirected=[]
    for row in authors:
        value=letters(row.get("name"))
        i=aliases.get(value)
        if i is None and "native"in counter and value:
            if row.get("role") and not row.get("roman") and len(value)>=2:
                short=[j for j,p in enumerate(people) if len(p.native)==len(value)+1 and p.native.endswith(value)
                       and letters(row["role"])==letters(p.role)]
                if len(short)==1:i=short[0]
            if i is None and not any(row.get(k)for k in ("role","markers","affiliation")) and (
                    not row.get("roman") or letters(row["roman"])==value):
                owner=[p.foreign_address for p in people if p.foreign_address and
                   len(p.foreign_address.proof)>=2 and value==p.foreign_address.key and
                   POST.search(p.foreign_address.value)]
                if not owner and len(value)>=12 and value in letters((base.get("title_en")or{}).get("value")):
                    owner=[r for r in page.lines if r.key==value and r.head and len(r.proof)>=2 and r.y<people[0].opening.y]
                if len(owner)==1:
                    redirected.append(owner[0].evidence())
                    continue
        if i is None or row.get("roman")and aliases.get(letters(row["roman"]))!=i:return
        occupied[i].append(row)
    if any(len(group)>2 for group in occupied):return
    if any(not group for group in occupied) and (
        "native"not in counter or not any(occupied) or
        any(min(len(s.opening.proof),len(s.other.proof))<2 for s in people)):return
    duplicate=any(len(g)>1 for g in occupied)
    if not duplicate and len(authors)==len(people)and all(a.get("roman")and
        letters(a.get("name"))==letters(s.native)for a,s in zip(authors,people)):return
    result=[];offices=[]
    for i,(rows,c)in enumerate(zip(occupied,people)):
        if len({letters(r.get("name")) for r in rows})!=len(rows):return
        roles={r.get("role") for r in rows if r.get("role")}
        workplaces={r.get("affiliation")for r in rows if r.get("affiliation")}
        if len(roles)>1 or len(workplaces)>1 or any(r.get("markers")for r in rows):return
        prior=next((a for a in rows if letters(a.get("name"))==c.native),None)
        current=deepcopy(prior)if prior else dict(markers=[],name=c.native,
            page=1,box=page.coordinate([c.opening]),uid=None,evidence={},source="printed_profile",
            confidence=dict(source="printed_profile",level="high" if len(c.opening.proof)>=3 else"mid"))
        if roles and not letters(c.role).endswith(letters(next(iter(roles)))):return
        current["role"]=next((s for s in roles if letters(s)==letters(c.role)),c.role)
        current["affiliation"]=next(iter(workplaces),None)
        business=enterprise(c)
        if business and (not current["affiliation"]or letters(current["affiliation"])in
                {letters(business["office"]),c.foreign_address.key,c.address.key}):
            current["affiliation"]=business["office"]
            offices.append(business)
        if not current["affiliation"]and c.office:
            for t in base.get("affiliations")or[]:
                if not isinstance(t,str):continue
                if letters(t)==letters(c.office[0]):
                    current["affiliation"]=t
                    break
                if divided(t,*c.office):
                    current["affiliation"]=c.office[0]
                    break
        current["roman"]=c.roman
        if not isinstance(current.get("evidence"),dict):current["evidence"]={}
        current["evidence"]["printed_profile"]=dict(native=c.opening.id,roman=c.other.id,
                        institution=c.address.id,role=c.role,link=c.office,confirmation=[z.id for z in counter.values()])
        result.append(current)
    if result==authors:return
    ev=dict(page=1,boundary="labelled_profiles",offices=offices,rows=[s.opening.evidence()for s in people],
        byline=[s.other.evidence()for s in people],addresses=[s.address.evidence()for s in people],
        repeated=[x.evidence()for x in counter.values()],reassigned=redirected,
        slots=[dict(name=s.native,roman=s.roman,position=i,role=s.role,address=s.office)for i,s in enumerate(people)])
    return dict(before=authors,after=result,reason="collapse_bilingual_records"if duplicate else "parallel_profile",
        switch="printed_profiles",evidence=ev)

def profile_units(base,edit):
    offices=edit["evidence"].get("offices")or[]
    prior=base.get("affiliations")or[]
    if not offices or not all(isinstance(v,str)for v in prior):return {}
    printed={letters(entry[side]["text"]):entry["office"]for entry in offices for side in ("native","other")}
    names=list(dict.fromkeys([printed.get(letters(v),v)for v in prior]+[v["office"]for v in offices]))
    if prior==names:return {}
    return dict(affiliations=dict(before=prior,after=names,switch="printed_profiles",reason="printed_business",
              evidence=dict(page=1,boundary="paired_appointments",offices=offices)))
