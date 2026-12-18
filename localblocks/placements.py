"""Prove a native contributor list directly from the closed job table.
The number of Latin spellings is not a condition for reading a Korean column.
"""
import re
from copy import deepcopy

from .paragraphs import Band,bands, compact
from .identity import relation
from .regions import letters
from .roster import bylines, describe_slots, marks_for
from .units import Reading, fault, sources, unit

_NOTE = re.compile(r"([*†‡]+)\s*(.{3,75}?)\.\s*((?:제\s*\d+|교신|공|공동)저자)\s*[.,]")
_INDEX = re.compile(r"^(?:\d+|[Ⅰ-Ⅹ]+)[.)]\s*")


def notes(page,slots):
    """Attach only individual, explicit role notes by unique printed symbols."""
    marks=[s.marks for s in slots]
    if not all(marks) or len(set(marks))!=len(marks):return
    found={}
    rows=[]
    for b in bands(page):
        if b.y<0.56*page.height or len(b.rows)!=1 or not b.supported:continue
        match=_NOTE.match(compact(b.text))
        if not match or match[1]not in marks:continue
        address=unit(match[2])
        if not address or match[1]in found or not address[1]:return
        found[match[1]]=(address,match[3])
        rows.append(b)
    if set(found)!=set(marks):return
    links=tuple((s.name,(found[s.marks][0],))for s in slots)
    return Reading("signed_roles",tuple(rows),links),[found[m][1]for m in marks]


def signed_single(page,slot,previous,affiliations):
    """Recover the spelling on the very row the parser claims as its source.
    A different byline, a genuine second author, or an unlinked address cannot
    license this repair. No alternate string is obtained from another paper.
    """
    old=letters(previous.get("name"))
    trace=letters((previous.get("evidence")or{}).get("line"))
    if (slot.name!=slot.row.key or trace!=slot.name or not re.fullmatch("[가-힣]{2,5}",old)
            or previous.get("page")!=page.number or previous.get("role")=="translator"
            or any(r.key==old for r in page.lines if r!=slot.row)):return
    if previous.get("roman") and relation(slot.name,previous["roman"])<4:return
    usable={letters(v)for v in affiliations if isinstance(v,str)}
    if not usable:return
    choices=[g for g in sources(page,[slot.name])if g.method=="signed" and
             len(g.links[0][1])==1 and g.lines[0].rows[0]==slot.row]
    if not slot.marks:
        r=page.near([slot.row])
        if (r and r.aligned(slot.row)and len(r.proof)>=2 and r.pt<=slot.row.pt
                and 0.65*slot.row.pt<r.y-slot.row.y<2.6*slot.row.pt and
                re.fullmatch(r"\([^()]+\)",r.value)and (cell:=unit(r.value))):
            choices.append(Reading("under_name",(Band(page,[r]),),((slot.name,(cell,)),)))
    if len(choices)!=1:return
    org=letters(choices[0].links[0][1][0][0])
    if org not in usable or (previous.get("affiliation")and letters(previous["affiliation"])!=org):return
    return choices[0],[slot.role]


def verified(page,slots):
    raw=notes(page,slots)
    if raw:return raw
    names=[s.name for s in slots]
    groups=list(sources(page,names))
    if not groups or len({g.key()for g in groups})!=1:return
    g=groups[0]
    if not all(len(cells)==1 for _,cells in g.links):return
    if g.method=="labelled":
        if not all(s.role and s.workplace_row for s in slots):return
    elif g.method=="inline":
        if not all(s.workplace and len(s.channels)>=2 for s in slots):return
        if not all(post or re.search(r"(?:의사|교사)$",org) for _,((org,post),)in g.links):return
        if len({s.row.id for s in slots})!=len(slots):return
        after=[r for r in page.lines if r.y>slots[-1].row.y+0.55*slots[-1].row.pt]
        if not after:return
        if not(after[0].label or after[0].head>=2 or after[0].y-slots[-1].row.y>3*slots[-1].row.pt):return
    elif g.method!="columns":return
    return g,[s.role for s in slots]


def outline(page,last):
    below=[r for r in page.lines if r.y>last.y+1.6*last.pt and not r.margin]
    if not below or below[0].head<2:return {}
    if below[0].key!="머리말" or len(below[0].proof)<2:return {}
    for i,r in enumerate(below[1:14],1):
        if r.key=="맺음말" and r.head and len(r.proof)>=2 and i>=3:
            if not all(_INDEX.match(x.value) and len(x.proof)>=2 for x in below[1:i]):return {}
            return {row.key:row for row in [below[0],r]}
    return {}


def placement(page,heading,slots,prior,read,roles):
    """Account for every original record including nested appointments."""
    names=[s.name for s in slots]
    titles={t.key:t for t in heading if t.head>=2 and len(t.proof)>=2}
    address=[r for b in read.lines for r in b.rows]
    body="".join(b.key for b in read.lines)
    items=outline(page,slots[-1].row)
    lookup={};evidence=[]
    for j,person in enumerate(prior):
        name=letters(person.get("name"));role=person.get("role")
        place=letters(person.get("affiliation"))
        if not name or person.get("page")not in (1,None):return
        if name in names:
            i=names.index(name)
            if i in lookup:return
            if place and place!=letters(read.links[i][1][0][0])and not fault(person["affiliation"],read,page):return
            if role and roles[i]and letters(roles[i])!=letters(role):return
            lookup[i]=j
            evidence.append(dict(index=j,kind="name",slot=i))
            continue
        if person.get("roman")or person.get("markers"):return
        if name in items and read.method=="signed_roles":
            if role and role not in roles:return
            if place and not any(place==letters(p)for _,((p,_),)in read.links):return
            evidence.append(dict(index=j,kind="outline",row=items[name].evidence()))
        elif name+place in titles and not role and len(name+place)>=8:
            evidence.append(dict(index=j,kind="heading",row=titles[name+place].evidence()))
        else:
            uid=person.get("uid")
            matched=[r for r in address if name in r.key and len(r.proof)>=2 and uid and
                  any(v["uid"]==uid for v in r.proof.values())]
            if place and place not in body:return
            if role and not any(letters(role) in r.key for r in matched):return
            if not matched or len(name)<2:return
            if read.method=="inline" and not any(name==letters(job) for _,((_,job),)in read.links):return
            if read.method=="labelled" and not any(name in letters(k)for k in roles):return
            evidence.append(dict(index=j,kind="position",rows=[t.id for t in matched]))
    if sorted(lookup)!=list(lookup):return
    return lookup,evidence


def edits(doc,base,offers):
    prior=base.get("authors")or[]
    if not prior or len(prior)>18:return {}
    # If the roman field itself contains an adjacent native person's row,
    # the bilingual recognizer must relocate both spellings together.
    if any(re.search(r"[가-힣]",v.get("roman")or"")for v in prior):return {}
    group=bylines(doc,offers,base,"ko")
    if not group:return {}
    page,heading,slots=group
    if page.number!=1 or not 1<=len(slots)<=16:return {}
    if not any(r.head>=2 for r in heading)or min(len(s.channels)for s in slots)<2:return {}
    names=[s.name for s in slots]
    if [letters(v.get("name"))for v in prior]==names or not all(re.fullmatch("[가-힣]{2,5}",n)for n in names):return {}
    if len(slots)==1:
        if len(prior)!=1:return {}
        binding=signed_single(page,slots[0],prior[0],base.get("affiliations")or[])
    else:binding=verified(page,slots)
    if not binding:return {}
    read,roles=binding
    resolution=({0:0},[dict(index=0,kind="verified_origin",slot=0)]) if len(slots)==1 else placement(
        page,heading,slots,prior,read,roles)
    if not resolution:return {}
    source,allocation=resolution
    marker_sets,rows=marks_for(slots,[])
    people=[];places=[];contacts=[]
    for i,(slot,(name,((org,post),)))in enumerate(zip(slots,read.links,strict=True)):
        if name!=slot.name:return {}
        a=deepcopy(prior[source[i]])if i in source else {}
        old=re.findall(r"[*†‡]+|\d+","".join(a.get("markers")or[]))
        if old and old!=marker_sets[i]:
            if marker_sets.count(old)!=1:return {}
            owner=names[marker_sets.index(old)]
            notes=[r for r in page.lines if r.y>0.6*page.height and len(r.proof)>=2 and
                 owner in r.key and "교신저자"in r.key and r.raw.startswith(old[0])]
            if len(notes)!=1:return {}
            contacts.append(notes[0].evidence())
        if org not in places:places.append(org)
        a.update(name=name,affiliation=org,role=a.get("role") or roles[i]or None,
            markers=marker_sets[i],page=1,box=page.coordinate([slot.row]),
            uid=next(iter(slot.channels.values()))if len(set(slot.channels.values()))==1 else None,
            source="native_placements",confidence=dict(source="native_placements",level="mid"))
        a.setdefault("roman",None)
        if not isinstance(a.get("evidence"),dict):a["evidence"]={}
        a["evidence"]["placement"]=dict(name=slot.row.id,marker=rows[i].id,post=post,method=read.method)
        people.append(a)
    old=base.get("affiliations")or[]
    if not all(isinstance(v,str)for v in old):return {}
    # Retain any unrelated organization in its original form. Only text with
    # another exact physical owner is removed from the list of institutions.
    kept=[];owners=[]
    jobs={letters(post)for _,((_,post),)in read.links}
    heading_parts={letters(prior[a["index"]].get("affiliation"))for a in allocation
                   if a["kind"]=="heading"}
    for v in old:
        reason=fault(v,read,page)
        if letters(v)and letters(v)in heading_parts:reason="heading_part"
        if not reason and letters(v)in jobs:reason="job"
        if not reason and any(letters(v)==r.key and len(r.proof)>=2 and r.head>=2 for r in heading):
            reason="heading"
        if not reason:
            grant=[r for r in page.lines if r.y>0.65*page.height and r.raw.startswith("*")
                  and len(r.proof)>=2 and len(letters(v))>=15 and r.key==letters(v)
                  and "지원"in r.key and "연구"in r.key]
            if len(grant)==1:reason="funding";owners.append(grant[0].evidence())
        if not reason and v not in places+kept:kept.append(v)
    proof=dict(page=1,boundary=read.method,rows=describe_slots(slots),head=[r.evidence()for r in heading],
               cells=[r.evidence() for b in read.lines for r in b.rows],votes=read.matrix_votes,
               contacts=contacts,roles=roles,links=read.links,prior=allocation,retained=kept,owners=owners)
    result={}
    for field,before,after in (("authors",prior,people),("affiliations",old,places+kept)):
        if before!=after:
            result[field]=dict(before=before,after=after,switch="native_placements",
                               reason="native_placements_"+read.method,evidence=proof)
    return result
