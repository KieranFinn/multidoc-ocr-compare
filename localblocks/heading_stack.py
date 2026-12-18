"""Associate consecutive display lines with their byline or parallel heading.

Infer the end from an independently recognized neighbour. A header that includes
the following title, a small subtitle and its author in the same OCR group
need not share one semantic role.
"""
import re

from .observation import overlap
from .regions import LABEL, UNREADABLE, UNIT, flatten, letters, page_view

FEATURE="title_stack"
DATE=re.compile(r"(?:(?:논문)?(?:접수|투고|게재확정)일(?:자)?)(?:19|20)\d{6}$")
CONTENTS=re.compile(r"(?:목차|차례|contents)$",re.I)
DASHES="╶–—―﹣－-"

def key(s):
    return letters(s.replace("ꞏ","·").replace("ᆞ","·"))

def line_text(r):
    v=r.value.replace("ꞏ","·")
    if len(r.attachments)>1 and all(x["kind"]=="note"for x in r.attachments):
        v=re.sub(r"[*＊†‡][·∙⋅\s]*$","",v)
    return flatten(v.rstrip("*＊†‡").replace("\ufffd"," "))

def voices(page,r,word):
    votes={}
    for ch,p in r.proof.items():
        if p["cover"]>=0.5 and any(name==ch and (key(s).count(word)==1 or
                (r.head>=2 and word in key(s)and word==r.key))
                  for name,s in page.blocks[p["uid"]]["votes"]):
            votes[ch]=p["uid"]
    for uid,b in page.blocks.items():
        for ch,s in b["votes"]:
            members=b.get("parts",{}).get(ch)or[dict(text=s,box=b["box"])]
            if any(overlap(r.original["core"],v["box"])>=0.35 and
                    key(v["text"]).count(word)==1 for v in members):votes[ch]=uid
    return votes

def proposal(meta,f,page,rows,value,why,ev):
    if not value or UNREADABLE.search(value) or re.search(r"[\x00-\x08\x0b-\x1f]",value):return
    prev=(meta.get(f)or{}).get("value")or""
    if key(value)==key(prev):return
    sources=[voices(page,r,key(line_text(r)))for r in rows]
    if not all(sources):return
    ids=sorted(set(e for x in sources for e in x.values()))
    supporting=sorted(set.intersection(*(set(v)for v in sources)))
    ptr=dict(source=FEATURE,rows=[r.id for r in rows],channels=supporting,units=ids)
    after=dict(value=value,page=page.number,uid=ids[0]if len(ids)==1 else None,
        box=page.coordinate(rows),confidence=dict(source=FEATURE,level="high"if len(supporting)>=2 else"mid"),evidence=ptr)
    return dict(before=meta[f],after=after,reason=why,switch=FEATURE,
        evidence=dict(page=page.number,rows=[r.evidence()for r in rows],voices=sources,**ev))

def covers(first,above,nxt):
    gap=(nxt.y-above.y)/above.pt
    size=nxt.pt/first.pt
    if not (nxt.lang=="ko"and not nxt.bad and 0.57<gap<2.3 and 0.51<size<1.08
            and (abs(first.mid-nxt.mid)<1.3*first.pt or abs(first.x-nxt.x)<first.pt)):
        return False
    if len(nxt.key)<3 or (nxt.key.isdigit()or UNIT.search(nxt.value) and size<0.85):return False
    if size>0.93:return first.original["font"]==nxt.original["font"]or nxt.head>=2
    s=line_text(nxt)
    return (s.startswith(("(","（"))and s.endswith((")","）"))or s.startswith(tuple(DASHES))or
        above.value.endswith((":","："))or bool(nxt.head)and len(nxt.key)>=10)

def printed_credit(meta,credit):
    names=[letters(a.get("name"))for a in meta.get("authors")or[]]
    if not names or not all(names):return False
    return credit.key=="".join(names)or (
        credit.key.startswith(names[0])and any(credit.key==names[0]+letters(a)
         for a in ([meta["authors"][0].get("affiliation")] + list(meta.get("affiliations")or[]))if a))

def choose(page,rows,following,meta,doc):
    current=(meta.get("title")or{}).get("value")or""
    x=key(current)
    y="".join(key(line_text(t))for t in rows)
    if not x or x==y or len(y)<8:return
    flag=DATE.search(x)
    damaged=flag or LABEL.fullmatch(x) or CONTENTS.search(x)
    if not damaged and not (x.startswith(y)or y.startswith(x)):return
    evidence=dict(following=following.evidence())
    first=rows[0]
    if following.y-rows[-1].y>5*first.pt or following.pt>1.01*first.pt:return
    marked=printed_credit(meta,following)
    if not marked and following.lang!="lat" and not CONTENTS.search(x):return
    caption=flatten(" ".join(line_text(r)for r in rows))
    enough=all(len(voices(page,r,key(line_text(r))))>=2 for r in rows)
    if (page.number==1 and CONTENTS.search(x) and enough and len(rows)>=2
            and full_name(following) and first.pt>following.pt and first.head>=2):
        records=page.active
        tail=records[records.index(following)+1:][:2]
        if len(tail)!=2:return
        unit,contents=tail
        if (not UNIT.search(unit.value)or not CONTENTS.fullmatch(contents.key)
            or not x.endswith(following.key+contents.key) or
            not all(len(voices(page,t,t.key))>=2 for t in (following,unit,contents))):return
        if not any(x.startswith(t.key)and len(t.key)>=4 for t in rows):return
        evidence.update(unit=unit.evidence(),contents=contents.evidence())
        return proposal(meta,"title",page,rows,caption,"contents_below",evidence)
    if (flag or y.startswith(x)and x!=key(line_text(first)))and page.number==2 and marked:
        # A separate cover and the signed opening agree on the complete
        # letter sequence, even if the font substitutes spaces by U+FFFD.
        front=page_view(doc,1)
        starts=[]
        for i,r in enumerate(front.lines):
            if not r.head or r.lang!="ko":continue
            other=front.lines[i:i+len(rows)]
            if len(other)==len(rows)and all(key(line_text(a))==key(line_text(b))
                    and a.head and b.head for a,b in zip(rows,other)):
                starts.append(other)
        if len(starts)==1 and len(y)>=15 and all(len(r.proof)>=1 for r in rows):
            evidence["cover"]=[s.evidence()for s in starts[0]]
            if flag:
                body=x[:flag.start()]
                if len(body)!=len(y)or sum(a!=b for a,b in zip(body,y))>1:return
                stamp=next((s for s in front.lines if flag[0]in s.key),None)
                if not stamp:return
                evidence["date"]=stamp.evidence()
            elif len(x)<6:return
            return proposal(meta,"title",page,rows,caption,"repeated_opening",evidence)
    if page.number!=1 or first.head<2 or not enough or not marked:return
    if len(voices(page,following,following.key))<2:return
    if x==y+following.key and following.pt<0.86*first.pt and len(following.key)>2:
        return proposal(meta,"title",page,rows,caption,"byline_below",evidence)
    if len(rows)<2:return
    if LABEL.fullmatch(x):
        label=next((r for r in page.lines if r.y>following.y and r.key==x and r.label),None)
        if label and first.value.endswith((":","：")):
            evidence["label"]=label.evidence()
            return proposal(meta,"title",page,rows,caption,"label_below",evidence)
    if len(x)>=7 and x==key(line_text(first))and following.pt<=0.89*first.pt:
        if not all((r.head>=2 or r.attachments or r.value.startswith(("(","（"))) for r in rows[1:]):return
        return proposal(meta,"title",page,rows,caption,"caption_before_credit",evidence)

def full_name(r):
    return re.fullmatch("[가-힣]{2,4}",r.key)

def openings(doc,meta):
    found=[]
    for i in (1,2):
        if str(i)not in doc["pages"]:continue
        pg=page_view(doc,i)
        if pg.rotation:continue
        lines=pg.active
        for j,start in enumerate(lines[:10]):
            if (start.lang!="ko"or not start.head or start.bad or start.pt<11 or len(start.key)<5 or
                    not 0.05*pg.height<start.y<pg.height*0.44):continue
            rows=[start]
            for r in lines[j+1:j+5]:
                if not covers(start,rows[-1],r):break
                rows.append(r)
            if j+len(rows)>=len(lines):continue
            following=lines[j+len(rows)]
            if following.bad:continue
            hit=choose(pg,rows,following,meta,doc)
            if hit:found.append(hit)
    if len({x["after"]["value"]for x in found})==1:return found[0]

def paired_rows(doc,meta):
    pg=page_view(doc,1)
    parts=pg.active
    ko=key((meta.get("title")or{}).get("value")or"")
    en=key((meta.get("title_en")or{}).get("value")or"")
    if len(ko)<7 or len(en)<18 or pg.rotation:return {}
    for i,t in enumerate(parts[:9]):
        if t.key!=ko or t.head<2 or t.bad or not t.value or len(parts)<i+4:continue
        sub,parallel,credit=parts[i+1:i+4]
        if not (covers(t,t,sub) and t.pt>sub.pt>=parallel.pt and parallel.lang=="lat"
            and parallel.key.startswith(en) and len(parallel.key)>len(en)+9
            and 0.6<(parallel.y-sub.y)/sub.pt<2.4 and abs(sub.mid-parallel.mid)<1.6*t.pt
            and printed_credit(meta,credit)and not credit.bad and len(credit.proof)>=2):continue
        latter=line_text(parallel)
        if not re.search(r"[:：]",latter)or key(re.split("[:：]",latter,1)[0])!=en:continue
        votes=voices(pg,sub,key(line_text(sub)))
        connected=set(voices(pg,parallel,key(latter)).values())&set(votes.values())
        if not connected or not sub.head or not votes or len(voices(pg,parallel,key(latter)))<2:continue
        ev=dict(following=credit.evidence(),paired=[t.evidence(),sub.evidence(),parallel.evidence()])
        a=proposal(meta,"title",pg,[t,sub],line_text(t)+" "+line_text(sub),"paired_subtitle",ev)
        b=proposal(meta,"title_en",pg,[parallel],latter,"paired_subtitle",ev)
        if a and b:return {"title":a,"title_en":b}
    return {}

def from_contents(doc,meta):
    """A line classified as names can itself be a complete line of the title.
    Only reassign when it accounts for all unqualified fragments and a separate
    person and their affiliation are printed just before the contents.
    """
    old=meta.get("authors")or[]
    if len(old)<2 or any(a.get(k)for a in old for k in ("roman","affiliation","role","markers")):return
    names="".join(letters(a.get("name"))for a in old)
    heading=key((meta.get("title")or{}).get("value")or"")
    if len(names)<4 or names not in heading:return
    pg=page_view(doc,1)
    for i,t in enumerate(pg.active[:12]):
        if not full_name(t)or i<2 or len(pg.active)<i+3 or t.key in heading:continue
        unit,end=pg.active[i+1:i+3]
        if not UNIT.search(unit.value)or not CONTENTS.fullmatch(end.key):continue
        if unit.key not in {letters(x)for x in meta.get("affiliations",[])}:continue
        prior=pg.active[max(0,i-4):i]
        if not all(len(voices(pg,s,s.key))>=2 for s in (t,unit,end)):continue
        if not any(r.key==names and r.pt>t.pt for r in prior):continue
        if not any(r.head>=2 and "".join(a.key for a in prior[j:])==heading for j,r in enumerate(prior)):continue
        if not (abs(t.mid-unit.mid)<2*t.pt and 0.6<(unit.y-t.y)/t.pt<2.5):continue
        ptr=dict(source="title_credit",rows=[t.id,unit.id],channels=voices(pg,t,t.key))
        person=dict(name=t.key,roman=None,affiliation=flatten(unit.value.strip("()（）")),role=None,
                    markers=[],source="title_credit",box=pg.coordinate([t]),uid=None,page=1,evidence=ptr)
        return dict(before=old,after=[person],switch="title_credit",reason="heading_is_not_byline",
                    evidence=dict(person=t.evidence(),unit=unit.evidence(),end=end.evidence(),
                        prior=[r.evidence()for r in prior]))

def changes(doc,meta):
    result={}
    main=openings(doc,meta)
    if main:result["title"]=main
    else:result.update(paired_rows(doc,meta))
    return result
