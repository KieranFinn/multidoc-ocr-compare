"""Assign prior name fields to physically closed, bilingual name slots or to their real source.

Every input token needs an owner. A tempting alternative list alone cannot erase
a name, a position, an address or a second spelling.
"""
import re
from copy import deepcopy

from .identity import match,relation
from .regions import UNIT,letters,page_view
from .roster import bylines,korean,lines_under,paired_edit,under,matched_rows
from .units import column_credits

_ORDER=re.compile(r"^\s*(?:[Ⅰ-Ⅹ]+|\d+)[.．)）]")

def inside_contents(page,i,byline):
    """A continuation between two numbered items in a labelled table of contents."""
    rows=page.lines
    if i==0 or i+1>=len(rows)or rows[i].y<=byline.y:return
    a,x,b=rows[i-1:i+2]
    labels=[r for r in rows[max(0,i-16):i-1]if r.key in ("목차","차례","contents")
        and r.y>byline.y and r.head and len(r.proof)>=2]
    if (len(labels)!=1 or not (_ORDER.match(a.raw) and _ORDER.match(b.raw))
        or not (a.x<x.x and b.x<x.x and abs(a.x-b.x)<x.pt)
        or not all(len(r.proof)>=2 and abs(r.pt-x.pt)<0.08*x.pt for r in (a,b))
        or not (0.75*x.pt<x.y-a.y<2.5*x.pt and 0.75*x.pt<b.y-x.y<2.5*x.pt)):return
    return dict(owner="contents_line",rows=[r.evidence()for r in labels+[a,x,b]])

def ownership(pages,slot,value):
    """A non-name line must have a demonstrable role outside both bylines."""
    found={}
    for page,heading,people in pages:
        if slot.get("page") and slot["page"]!=page.number:continue
        top=heading[0]
        last=people[-1].row
        for i,r in enumerate(page.lines):
            if len(r.proof)<2 or any(r==x.row for x in people):continue
            role=""
            if r.key==value:
                context=inside_contents(page,i,last)
                if context:
                    found[r.id]=context
                    continue
                if r.label:role="section_caption"
                elif r.margin>=2:role="margin"
                elif r.end<min(x.x for x in heading)-top.pt and r.head and (
                      r.y>last.y or r.y<top.y):role="side_caption"
                elif (last.y<r.y<last.y+4.2*last.pt and UNIT.search(r.raw)
                      and r.aligned(last)and r.pt<=1.08*last.pt):role="address"
                elif (r.y>last.y+2.1*last.pt and r.head and i+2<len(page.lines)
                      and all(re.match(r"^\s*\d+[.)]",t.value)for t in page.lines[i+1:i+3])):
                    role="contents_head"
            if role:found[r.id]=dict(owner=role,row=r.evidence())
    if len(found)==1:return next(iter(found.values()))

def clean_credit(s):
    return re.sub(r"[ㆍᆞ]","",letters(s))

def fragmented_role(pages,old,prior,names,roman):
    """Attribute a *complete* line that was tokenised as several people."""
    result={}
    for page,heading,slots in pages:
        rows=[(r,"heading_line")for r in heading if r.head>=2 and len(r.proof)>=2]
        last=slots[-1].row
        for r in page.lines:
            if not (0.6*last.pt<r.y-last.y<7*last.pt and r.pt<last.pt and len(r.proof)>=2):continue
            mark=re.match(r"^([*†‡]+)",r.value)
            if not mark or not UNIT.search(r.value)or len(r.key)<12:continue
            if mark[1]not in re.findall(r"[*†‡]+",last.raw):continue
            rows.append((r,"signed_address"))
        for r,kind in rows:
            if len(r.key)<7:continue
            for start in range(len(old)-1):
                value=""
                for i in range(start,min(start+10,len(old))):
                    item=prior[i]
                    if (old[i]in names+roman or item.get("page")not in (None,page.number)
                        or any(item.get(k)for k in ("markers","affiliation","role","roman"))):break
                    value+=old[i]
                    if not r.key.startswith(value):break
                    if i>start and value==r.key:
                        for j in range(start,i+1):
                            result.setdefault(j,{})[r.id]=dict(owner=kind,row=r.evidence(),span=[start,i])
                        break
    return {j:next(iter(v.values()))for j,v in result.items()if len(v)==1}

def attached_address(value,slot,group):
    printed=slot.row.key
    person=letters(slot.name)
    if (not UNIT.search(slot.row.value) or not printed.startswith(person) or 
        sum(a.row==slot.row for a in group)!=1):return False
    office=printed[len(person):]
    return bool(office and value in printed and printed.index(value)<len(person)-2
                and printed.index(value)+len(value)>len(person)+3)

def aligned_cards(doc,slots,foreign):
    """A repeated full byline can anchor one Hanja name among bilingual cards."""
    if len(slots)!=len(foreign) or not all(s.workplace_row for s in slots+foreign):return
    unknown=[i for i,t in enumerate(slots) if re.fullmatch(r"[\u3400-\u9fff]{2,5}",t.name)]
    if len(unknown)!=1:return
    pg=page_view(doc,1)
    key="".join(s.name for s in slots)
    repeated=[r for r in pg.lines if r.y<pg.height*0.68 and len(r.proof)>=2 and r.key==key]
    table=[[relation(n.name,f.name) for f in foreign]for n in slots]
    if any(i not in unknown and (
            row[i]<(2 if repeated else 4) or row.count(max(row))!=1 or row[i]!=max(row)
            or sum(t[i]>=row[i] for t in table)!=1)for i,row in enumerate(table)):return
    return (list(range(len(slots))),table),repeated

def assign(doc,base,offers):
    prior=base.get("authors") or []
    if not prior or len(prior)>24:return
    native=bylines(doc,offers,base,"ko")
    if not native:return
    slots=native[2]
    names=[s.name for s in slots]
    old=[clean_credit(t.get("name"))for t in prior]
    if not all(old) or names==old:return
    en=bylines(doc,offers,base,"lat")
    if not en:return
    foreign=en[2]
    links=matched_rows(slots,foreign)
    repeated=[]
    if not links and (cards:=aligned_cards(doc,slots,foreign)):
        links,repeated=cards
    if not links or links[0]!=list(range(len(slots))):return
    roman=[letters(s.name)for s in foreign]
    if len(set(names+roman))!=2*len(names):return
    pages=[native,en]
    if native[0].number>2:
        for page,heading in lines_under(doc,offers,base,"ko"):
            if page.number>2:continue
            group=under(page,heading)
            if not group:continue
            first=korean(group[0],page)
            if [s.name for s in first]!=names:continue
            if group[0].pt>=heading[0].pt or group[0].head:continue
            pages.append((page,heading,first))
            if group[0] not in repeated:repeated.append(group[0])
    fragment=fragmented_role(pages,old,prior,names,roman)
    table=links[1]
    assigned={};evidence=[]
    # An entire recorded heading can have been split at word boundaries into
    # separate "authors". Require the full sequence, plus a true byline.
    prefix=0
    for end in range(2,len(old)):
        if ("".join(old[:end])==letters((base.get("title")or{}).get("value"))
            and old[end] in names and all(r.head and len(r.proof)>=2 for r in native[1])):
            prefix=end
    for j,(item,value) in enumerate(zip(prior,old)):
        source_note={}
        spelling=letters(item.get("roman"))
        trace=letters((item.get("evidence")or{}).get("line"))
        held=any(item.get(k)for k in ("role","affiliation"))
        if j<prefix:
            if held or spelling or item.get('markers') or value in names:return
            evidence.append(dict(original=j,owner="complete_heading",rows=[x.id for x in native[1]]))
            continue
        if value in names+roman:
            i=(names+roman).index(value)%len(names)
            kind="literal"
        elif j in fragment:
            evidence.append(dict(original=j,**fragment[j]))
            continue
        elif (len(names)==1 and value==names[0]+roman[0] and not (held or spelling or item.get("markers"))
              and slots[0].row.page==foreign[0].row.page and table[0][0]>=4
              and abs(slots[0].row.y-foreign[0].row.y)<2.5*slots[0].row.pt):
            evidence.append(dict(original=j,owner="two_scripts_one_slot",indices=[0]))
            continue
        elif len(old)==1 and len(names)>1 and value=="".join(names) and not held and not spelling:
            if len({s.row.id for s in slots})!=1 or any(max(row)<4 for row in table) and not trace: return
            if item.get("markers") and not all(m in slots[0].row.raw for m in item["markers"]):return
            evidence.append(dict(owner="joined_slots",indices=list(range(len(names)))))
            continue
        else:
            located=[]
            for n,s in enumerate(slots):
                other=foreign[n]
                if value.startswith(s.name) and value in letters(s.row.raw) and s.name!=value:
                    suffix=value[len(s.name):]
                    if suffix.isdecimal() and suffix in s.marks or s.workplace and letters(s.workplace)in suffix:
                        located.append((n,"attached_note"))
                if attached_address(value,other,foreign):
                    located.append((n,"attached_address"))
                if len(old)!=len(names)or n!=j:continue
                if (len(value)==len(s.name)+1 and value.startswith(s.name)and
                        s.row.key==trace and (not spelling or spelling==roman[n])and table[n][n]>=5 and
                        len(s.channels)>=2 and s.marks and all(
                            a==b for k,(a,b)in enumerate(zip(old,names))if k!=n)):
                    notes=[r for r in native[0].lines if
                            0<r.y-s.row.y<4*s.row.pt and value in r.key and len(r.proof)>=2
                            and ("논문"in r.key or "연구비"in r.key)]
                    if len(notes)==1:
                        source_note["note"]=notes[0].evidence()
                        located.append((n,"name_in_note"))
                        continue
                if (s.name.startswith(value) and len(value)+1==len(s.name)
                        and s.row.key==trace and len(s.channels)>=2 and table[n][n]>=2
                        and (spelling==roman[n]or (s.row.page==other.row.page and
                            all(a==b for k,(a,b)in enumerate(zip(old,names))if k!=n)))):
                    located.append((n,"clipped_slot"))
                    continue
                if table[n][n]<4:continue
                # A single dissenting OCR member is allowed to explain
                # *where* a bad spelling came from. The PDF and two other
                # members must support the full corrected Latin spelling.
                if (len(value)==len(roman[n])>=7 and len(other.channels)>=2 and
                    sum(x!=y for x,y in zip(value,roman[n]))==1 and not spelling and
                    all(v==roman[a]for a,v in enumerate(old)if a!=j)):
                    rivals={ch for uid in set(other.channels.values()) for ch,t in en[0].blocks[uid]["votes"]
                        if value in letters(t) and ch not in other.channels}
                    if rivals:located.append((n,"dissenting_reading"))
                if (not held and not spelling and trace and value in trace and value!=s.name
                    and len(names)>=2 and all(t.marks and len(t.channels)>=2 for t in slots)
                    and all(old[a]==label and label in trace for a,label in enumerate(names)if a!=j)):
                    located.append((n,"marked_slot"))
                    continue
                exact_line=bool(trace and (s.name in trace or value in trace) and trace.replace(value,s.name,1)==s.row.key)
                if len(value)==len(s.name)>=3 and sum(x!=y for x,y in zip(value,s.name))==1:
                    if (exact_line or trace==s.row.key or item.get("uid") in s.channels.values()) and (
                        spelling==roman[n] or len(s.channels)>=3):located.append((n,"same_slot"))
                if len(value)>=2 and s.name.endswith(value)and len(s.name)==len(value)+1 and (
                    s.name in trace or trace==s.row.key):located.append((n,"clipped_slot"))
            if not located:
                if not (item.get("role")or spelling or item.get("markers")):
                    address=letters(item.get("affiliation"))
                    columns=list(column_credits(native[0],names))
                    if len(columns)==1:
                        cells=[r for r in columns[0].lines[1:-1] if len(r.rows)==len(names)
                            and all(x.key==value and len(x.proof)>=2 for x in r.rows)
                            and (not address or address in r.key)]
                        if len(cells)==1:
                            evidence.append(dict(original=j,owner="repeated_department",
                                            row=[r.evidence() for r in cells[0].rows]))
                            continue
                if held or spelling or item.get("markers"):return
                role=ownership(pages,item,value)
                if not role:return
                evidence.append(dict(original=j,**role));continue
            if len(located)!=1:return
            i,kind=located[0]
        if spelling and spelling!=roman[i]:
            # A neighboring native slot was copied into a Latin column.
            if not any(z!=i and s.workplace and spelling==s.name+letters(s.workplace)
                        and spelling in trace and slots[i].row.key in trace
                        and (s.row==slots[i].row or trace=="".join(dict.fromkeys(t.row.key for t in slots)))
                        for z,s in enumerate(slots)):return
            kind="adjacent_native"
        if i in assigned:
            previous=assigned[i]
            if {old[previous],value}!={names[i],roman[i]}:return
            extra=j if value==roman[i]else previous
            if any(prior[extra].get(k)for k in ("role","affiliation")):return
            if any(m not in foreign[i].row.raw for m in prior[extra].get("markers")or[]):return
            if extra==previous:assigned[i]=j
            kind="parallel_spellings"
        else:assigned[i]=j
        evidence.append(dict(original=j,index=i,owner=kind,**source_note))
    if not assigned and len(names)>1 and min(max(row)for row in table)<3:
        if not all(s.marks for s in slots)or len(set(s.marks for s in slots))!=len(names):return
        if not all(s.marks in q.row.raw for s,q in zip(slots,foreign)):return
    if (old==roman and min(max(row)for row in table)<3 and
            (max(max(row)for row in table)<4 or sum(max(row)<3 for row in table)>1)):
        # An explicitly printed bilingual pair is required on both sides.
        if not all(any(r.head>=2 for r in heading)for _,heading,_ in pages):return
        if not all(s.workplace for s in slots)and not all(
            len(set(s.row.id for s in people))==1 and people[0].row.pt<0.94*heading[0].pt
            for page,heading,people in pages):return
    cleaned=deepcopy(prior)
    for item in evidence:
        if item["owner"]=="adjacent_native":cleaned[item["original"]]["roman"]=None
    result=paired_edit(cleaned,native,en,links,assigned,repeated,evidence)
    if result:
        result["before"]=prior
        return result
