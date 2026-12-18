"""Recognize a complete heading in the abstract, independently of its line wrap."""
import re
from copy import deepcopy
from .heading_stack import key,line_text,proposal,voices
from .identity import match
from .regions import UNIT, page_view, flatten, letters
from .roster import latin, readings

CREDIT="counterpart_credit"
FEATURE="abstract_title"
PAIR=re.compile(r"^([가-힣]{2,5})([*†‡]{1,4})[ꞏ·⋅∙ㆍ・•]([가-힣]{2,5})([*†‡]{1,4})$")
PUNCT=re.compile("[·⋅ㆍ・ꞏ.,∙•]")

def natives(doc,meta):
    old=meta.get("authors")or[]
    if not old or any(a.get("role")=="translator"for a in old):return
    names=[letters(a.get("name"))for a in old]
    pg=page_view(doc,1)
    if len(old)==1 and not any(old[0].get(k)for k in ("affiliation","role","markers","roman")):
        chunks=PUNCT.split(old[0].get("name")or"")
        if len(chunks)==2 and all(re.fullmatch("[가-힣]{2,5}",t)for t in chunks):
            for r in pg.lines[:16]:
                raw=re.sub(r"^\d{1,3}\)","",re.sub(r"\s","",r.marked))
                m=PAIR.fullmatch(raw)
                if (not m or [m[1],m[3]]!=chunks or m[2]==m[4]or
                     not all(len(readings(pg,r,n))>=2 for n in chunks)):continue
                return chunks,r,[m[2],m[4]]
    if not all(re.fullmatch("[가-힣]{2,5}",t)for t in names)or len(names)!=len(set(names)):return
    cells=[r for r in pg.lines[:16] if r.y<pg.height*0.55 and not r.bad and 
           key(r.value).startswith("".join(names))and len(r.key)<60 and
           all(len(readings(pg,r,n))>=2 for n in names)]
    if len(cells)!=1:return
    row=cells[0]
    if key(row.value)!="".join(names):
        if len(names)!=1 or key(row.value)not in {names[0]+letters(u)for u in meta.get("affiliations")or[]}:return
    return names,row,[]

def subtitles(lines,head):
    if not lines:return []
    first=lines[0]
    if not (first.value.startswith(("(","（")) and 0.60*head.pt<first.pt<head.pt and 
            abs(first.mid-head.mid)<1.5*head.pt):return []
    tail=[]
    for t in lines[:3]:
        if t.bad or t.lang!="lat"or abs(t.pt-first.pt)>first.pt*0.06 or len(t.proof)<2:return []
        if UNIT.search(t.value):return []
        if tail and (not t.aligned(tail[-1]) or t.y-tail[-1].y>2.2*first.pt):return []
        tail.append(t)
        if t.value.endswith((")","）")):return tail
    return []

def boundary(page,meta,native):
    names,_,_=native
    current=letters((meta.get("title_en")or{}).get("value"))
    lines=page.active
    if page.rotation:return
    for i,r in enumerate(lines[:11]):
        if r.bad or r.head<2 or r.lang!="lat"or r.y>page.height*.42 or len(r.key)<8:continue
        before=lines[i-1] if i else None
        caption=before and before.key in ("abstract","summary","englishabstract")and len(before.proof)>=2
        if not caption and not current.startswith(r.key):continue
        rows=[r]
        for b in lines[i+1:i+7]:
            if (b.bad or b.lang!="lat" or not b.head or not b.proof or abs(b.pt-r.pt)>r.pt*.07
                    or not b.aligned(rows[-1]) or not .62*r.pt<b.y-rows[-1].y<2.4*r.pt):break
            rows.append(b)
        raw="".join(s.key for s in rows)
        idx=i+len(rows)
        sub=subtitles(lines[idx:],r)if current==raw else []
        if sub and sub[0].y-rows[-1].y<2.5*r.pt:rows+=sub;idx+=len(sub)
        else:sub=[]
        full="".join(s.key for s in rows)
        if not (29<len(full)<260 and idx<len(lines)):continue
        if current and current!=raw and not current.startswith(full):continue
        if not caption and not sub:continue
        if not sub and full==current:continue
        if current==raw and not sub:continue
        if not caption and i and before.head>=2 and not before.bad:continue
        if len(rows)==1 and not current:continue
        if idx>=len(lines)or not .7*r.pt<lines[idx].y-rows[-1].y<4*r.pt:continue
        slots=[];by=[]
        for row in lines[idx:idx+len(names)]:
            if row.bad or row.pt>0.92*r.pt or len(row.key)>85 or row.head>=2:break
            if by and (not row.aligned(by[-1])or row.y-by[-1].y>2.6*row.pt):break
            people=latin(row,page)
            if not people:break
            by.append(row);slots.extend(people)
            if len(slots)>=len(names):break
        best=match(names,[(s.name,None)for s in slots])
        if not best or best[0]!=list(range(len(slots))):continue
        if sum(max(scores)>=5 for scores in best[1])<max(1,len(slots)-1):continue
        next_i=idx+len(by)
        if next_i>=len(lines):continue
        next_row=lines[next_i]
        if not caption and next_row.key not in ("summary","abstract"):continue
        if caption and current:
            suffix=current[len(full):]
            actual="".join(v.key for v in by)
            if not suffix or not suffix.startswith(actual):continue
            if suffix!=actual and not (next_row.value.startswith("(")and suffix==actual+next_row.key):continue
        if not current and not (letters((meta.get("abstract_en")or{}).get("value")).startswith(next_row.key)
                     and len(next_row.key)>=17):continue
        evidence=dict(earlier=before.evidence()if before else None,following=next_row.evidence(),
            byline=[b.evidence() for b in by],credits=[s.description()for s in slots],
            native=native[1].evidence(),matrix=best[1])
        title=proposal(meta,"title_en",page,rows,flatten(" ".join(line_text(t)for t in rows)),
                       "signed_abstract_caption",evidence)
        if title:
            title["switch"]=FEATURE
            title["after"]["confidence"]["source"]=FEATURE
            title["after"]["evidence"]["source"]=FEATURE
            yield title,slots

def changes(doc,meta,link_names=True):
    if doc["count"]<3:return {}
    val=(meta.get("title_en")or{}).get("value")or""
    if val and len(val)<24:return {}
    native=natives(doc,meta)
    if not native:return {}
    results=[]
    for i in sorted(map(int,doc["pages"])):
        if i<=doc["count"]//2:continue
        results.extend(boundary(page_view(doc,i),meta,native))
    if len(results)!=1:return {}
    title,slots=results[0];ret={"title_en":title}
    if not link_names:return ret
    prior=meta["authors"];names,row,marks=native
    evidence=title["evidence"]
    if marks:
        pg=page_view(doc,1)
        new=[dict(name=n,markers=list(sig),roman=None,affiliation=None,role=None,source=CREDIT,
                  box=pg.coordinate([row]),uid=None,page=1)for n,sig in zip(names,marks)]
    else:new=deepcopy(prior)
    for person,slot in zip(new,slots):
        if person.get("roman"):
            if letters(person["roman"])!=letters(slot.name):return ret
        else:
            person["roman"]=slot.name
            person.setdefault("evidence",{})[CREDIT]=dict(native=row.id,roman=slot.description())
    if prior!=new:
        ret["authors"]=dict(before=prior,after=new,switch=CREDIT,reason="abstract_names",evidence=evidence)
    return ret
