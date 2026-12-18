"""Read native and Latin bylines independently, then reconcile their printed slots.

The two printed rows must prove the entire order. A romanization is evidence for
identity only. It cannot generate a letter of either spelling.
"""
import re
from copy import deepcopy
from dataclasses import dataclass,replace

from .anchors import locate, support, under
from .observation import overlap
from .credits import KOREAN, numbered_names, parse_credit,parse_text
from .identity import match,relation
from .parallel import typeset_lines
from .regions import LABEL, UNIT, language, letters, page_view,heading_key
from .units import ROLE_ADDRESS, appointment_cell, canon, staff_summary, unit

SEPARATOR=re.compile(r"\s*[·⋅∙•ㆍ･・‧․,;]\s*|\s{6,}|(?<=[가-힣]{2})\s{3,}(?=[가-힣]{2})|(?<=[*†‡)])\s+(?=[가-힣])|(?<=[*†‡])(?=[가-힣]{2,5}[*†‡])")
SLOT=re.compile(r"(?P<name>(?:[가-힣]\s*){2,5})(?P<before>[*†‡\d) ]*)(?:\((?P<job>[^()]{2,65})\))?(?P<after>[*†‡\d) ]*)")
ADDRESS_NOUN=re.compile(r"(?i)센터|연구소|병원|상담소|사무소|\b(?:cent(?:er|re)|academy|bank|hospital|office|association|foundation)\b")

@dataclass(frozen=True)
class Slot:
    name: str
    row: object
    channels: dict
    marks: str=""
    workplace: str=""
    workplace_row: object=None
    role: str=""
    mark_proof: dict=None

    def description(self):
        return dict(value=self.name,row=self.row.id,page=self.row.page,channels=self.channels,
                    **({"mark_proof":self.mark_proof}if self.mark_proof else {}),
                    marks=self.marks,workplace=self.workplace,role=self.role,
                    address_row=self.workplace_row.id if self.workplace_row else None)

def readings(page,line,name):
    found=support(page,line,name)
    if (len(found)<2 and re.match(r"^\d{1,3}[)）]",line.raw.strip())
            and len(letters(name))>=5 and len(line.raw)<140):
        # A detached counter can be included in a merged OCR group. Accept
        # the exact *whole* name line only at the edge of that group and only
        # with independent member-level coverage of the actual PDF row.
        strip=lambda s:letters(re.sub(r"^\s*(?:\d{1,3}[)）])+\s*","",re.sub(r"</?sup>","",s)))
        target=strip(line.raw)
        for uid,b in page.blocks.items():
            voices={}
            for ch,t in b["votes"]:
                pieces=t.splitlines()
                if pieces and any(strip(z)==target for z in (pieces[0],pieces[-1])):
                    voices[ch]=uid
            if len(voices)<2:continue
            if any(overlap(line.original["core"],p["box"])>=0.7 and
                   any(strip(k)==target for k in p["text"].splitlines())
                   for ch in voices for p in b.get("parts",{}).get(ch,[])):
                found.update(voices)
    if len(found)>=2 or not re.search(r"\s{3,}",line.raw):return found
    # One PDF baseline may contain two independently boxed columns of authors.
    # Check the vertical intersection and the containment of the smaller box.
    x0,y0,x1,y1=line.original["core"]
    for group in page.blocks.values():
        x,y,right,bottom=group["box"]
        if min(bottom,y1)-max(y,y0)<0.55*(y1-y0):continue
        if min(right,x1)-max(x,x0)<0.7*min(x1-x0,right-x):continue
        for ch,t in group["votes"]:
            if any(letters(n)==letters(name)for n in t.splitlines()):
                found.setdefault(ch,group["uid"])
    return found

def separate_stars(page,group):
    """Some PDFs place a second, smaller star directly after a starred name.
    Resolve a collision only when *both* another reading of the complete
    byline and ordered, marked author notes identify the shorter token.
    """
    if len(group)<2 or len({s.marks for s in group})==len(group):return group
    if not all(re.fullmatch(r"\*+",s.marks)for s in group):return group
    line=group[0].row
    spans=line.original['spans']
    doubles=[j for j,(a,b)in enumerate(zip(spans,spans[1:]))
             if a["text"].endswith("*") and b["text"]=="*"and b["pt"]<0.85*a["pt"]]
    if len(doubles)!=1:return group
    left=letters("".join(s["text"]for s in spans[:doubles[0]+1]))
    cuts=[i for i in range(len(group))if left=="".join(x.name for x in group[:i+1])]
    if len(cuts)!=1:return group
    cut=cuts[0];changed=group[cut].marks[:-1]
    if not changed:return group
    tags=[changed if i==cut else s.marks for i,s in enumerate(group)]
    if len(set(tags))<len(group):return group
    template="".join(s.name+t for s,t in zip(group,tags))
    def marked(t):return re.sub(r"[^가-힣*]","",canon(t))
    voices={ch:uid for uid in sorted({x["uid"]for x in line.proof.values()})
            for ch,t in page.blocks[uid]["votes"]if marked(t)==template}
    if len(voices)<2:return group
    notes=[r for r in page.lines if r.y>page.height*0.65 and "저자"in r.key and len(r.proof)>=2]
    if len(notes)!=len(group):return group
    proof=[]
    for t,r in zip(tags,notes):
        voters={ch:uid for uid in sorted({x["uid"]for x in r.proof.values()})
                for ch,v in page.blocks[uid]["votes"]
                if re.search(r"(?<!\*)"+re.escape(t)+re.escape(marked(r.raw).lstrip("*")[:7]),marked(v))}
        if len(voters)<2:return group
        proof.append(dict(tag=t,channels=voters,note=r.evidence()))
    result=group[:]
    result[cut]=replace(group[cut],marks=changed,mark_proof=dict(whole=voices,notes=proof))
    return result

def korean(line,page):
    raw=line.marked.replace("\ufffd"," ").strip(" ,")
    separate=re.fullmatch(r"([가-힣]{2,5}[*†‡]*)\s*[|┃│]\s*([^|┃│]{3,65})",raw)
    if separate and UNIT.search(separate[2])and len(line.proof)>=2:
        name=letters(separate[1])
        voices=readings(page,line,name)
        if len(voices)>=2 and not UNIT.search(name) and not LABEL.fullmatch(name):
            return [Slot(name,line,voices,separate[1][len(name):],separate[2])]
    # Parenthesized workplaces may have their own delimiters.
    raw=re.sub(r"\([^()]*\)",lambda m: re.sub(r"\s+"," ",m[0]),raw)
    # Preserve complete parenthesized cells, including commas between
    # an institution and the role of its author.
    groups=[m.span()for m in re.finditer(r"\([^()]*\)",raw)]
    entries=[];start=0
    for sep in SEPARATOR.finditer(raw):
        if any(a<sep.start()<b for a,b in groups):continue
        entries.append(raw[start:sep.start()])
        start=sep.end()
    entries.append(raw[start:])
    if len(entries)==1 and re.search(r"[가-힣] {4,5}[가-힣]",raw):
        # Fixed-pitch syllables within one name have much smaller gaps
        # than the repeated gutters between people on the same baseline.
        parts=re.split(r" {4,5}",raw)
        if all(re.fullmatch(r"[가-힣](?: {1,2}[가-힣]){1,4}[*†‡]*",s)for s in parts):
            entries=parts
    if len(entries)>1 and (unit(entries[-1])and UNIT.search(entries[-1])or ADDRESS_NOUN.search(entries[-1])) and not re.search(r"[*†‡]",entries[-1]):
        tail=entries.pop()
        entries[-1]=entries[-1]+" "+tail
    result=[]
    for text in entries:
        part=canon(text)
        entry=SLOT.fullmatch(part)
        inline=""
        # A fully parsed name plus parenthetical job is indivisible.
        # Never transfer its last syllable to a free-standing address.
        left=None if entry and entry["job"]else re.fullmatch(r"([가-힣]{2,5}[*†‡\d)]*)\s+(.+)",part)
        if not entry and not left and "("not in part and ")"not in part and UNIT.search(part):
            left=re.fullmatch(r"([가-힣](?:\s+[가-힣]){1,4}[*†‡\d)]*)\s+(.+)",part)
        if left and (unit(left[2]) or ADDRESS_NOUN.search(left[2])):
            entry=SLOT.fullmatch(left[1])
            inline=left[2]
        if not entry:return []
        name=letters(entry["name"])
        if not KOREAN.fullmatch(name) or LABEL.fullmatch(name) or UNIT.search(name):return []
        job=entry["job"] or inline
        if job and not (UNIT.search(job) or appointment_cell(job) or ADDRESS_NOUN.search(job)):return []
        marks=(entry["before"]+entry["after"]).replace(" ","")
        votes=readings(page,line,name)
        if len(votes)<2:return []
        result.append(Slot(name,line,votes,marks,job))
    return separate_stars(page,result)

def latin(line,page):
    if UNIT.search(line.value) and not re.search(r"\(.*\)|[|┃│]",line.value):return []
    if re.search(r"(?i)\buniv\.",line.value)and "("not in line.value:return []
    values=parse_credit(line)
    # Wide equal gutters between people on the same PDF baseline have often
    # been collapsed to one space in extracted text. Use actual printed gaps.
    blocks=re.split(r"\s{3,}",line.raw.strip().rstrip("*†‡"))
    if len(blocks)>1 and all(re.fullmatch(r"[A-Za-z][a-zA-Z,\-'. ]+",v) and 2<=len(v.split())<=4 for v in blocks):
        values=blocks
    if not values and not UNIT.search(line.value):
        if re.fullmatch(r"[a-z][a-z-]{1,14} [A-Z][A-Za-z-]{1,22}",line.value):
            values=[line.value]
        chunks=[v.strip() for v in line.value.split(",")]
        if 4<=len(chunks)<=12 and len(chunks)%2==0 and all(re.fullmatch(
                r"[A-Z][A-Za-z-]+(?: [A-Za-z-]+)?",v)for v in chunks):
            values=[", ".join(chunks[k:k+2])for k in range(0,len(chunks),2)]
    result=[]
    for name in values:
        votes=readings(page,line,name)
        if len(votes)<2:return []
        result.append(Slot(name,line,votes))
    return result

def continued_affiliation(page,rows):
    """Join two byline rows only where the newline is inside a workplace.
    Each person's *complete* spelling is still local to one physical row.
    """
    if len(rows)<2:return
    a,b=rows[:2]
    if (a.value.count("(")-a.value.count(")")!=1 or b.value.count(")")-b.value.count("(")!=1
            or abs(a.pt-b.pt)>a.pt*0.08 or not a.aligned(b)or not 0.7*a.pt<b.y-a.y<2.35*a.pt
            or len(a.proof)<2 or len(b.proof)<2):return
    combined=a.value+" "+b.value
    units=re.findall(r"\(([^()]*)\)",combined)
    if not units or not all(UNIT.search(v) or ADDRESS_NOUN.search(v)for v in units):return
    names=parse_text(re.sub(r"\([^()]*\)","",combined))
    if not names or len(names)!=len(units):return
    result=[]
    for name,place in zip(names,units):
        hits=[row for row in (a,b)if name in row.value]
        if len(hits)!=1:return
        voices=readings(page,hits[0],name)
        if len(voices)<2:return
        result.append(Slot(name,hits[0],voices,workplace=place,workplace_row=b))
    return result

def lines_under(doc,offers,base,lang):
    f="title_en"if lang=="lat" else "title"
    text=(base.get(f)or{}).get("value")or""
    key=heading_key(text)
    if len(key)<7:return
    seen=set()
    def allowed(pg,rows):
        stamp=tuple(x.id for x in rows)
        if not stamp or stamp in seen or rows[0].y>0.66*pg.height:return False
        if not any(x.head for x in rows)or not any(len(x.proof)>=2 for x in rows):return False
        seen.add(stamp)
        return True
    for frame in offers:
        if frame.lang==lang and heading_key(frame.value)==key and allowed(frame.page,frame.rows):
            yield frame.page, frame.rows
            if frame.boundary=="parallel":
                # A parallel title intervenes, then the first-language byline
                # and its notes. The other spelling may be on the last page.
                other="title_en"if lang=="ko"else"title"
                partner=heading_key((base.get(other)or{}).get("value"))
                for tail in offers:
                    if (tail.page.number==frame.page.number and tail.lang!=lang and
                        frame.following==tail.rows[0] and tail.credit and tail.credit[0].lang==lang
                        and len(tail.credit[0].proof)>=2 and tail.credit[0].pt<0.95*tail.rows[0].pt
                        and heading_key(tail.value)==partner and all(len(r.proof)>=2 for r in tail.rows)):
                        pair=tuple(frame.rows)+tuple(tail.rows)
                        if allowed(frame.page,pair):yield frame.page,pair
    for n in sorted(map(int,doc["pages"])):
        pg=page_view(doc,n)
        rows=locate(pg,text)
        if not rows and lang=="ko"and n<=2 and len(key)<12 and not pg.rotation:
            exact=[r for r in pg.lines if r.key==key and r.head>=2 and len(r.proof)>=2 and not r.bad]
            if len(exact)==1:rows=tuple(exact)
        if not rows and lang=="lat" and n<=2 and len(key)>=18 and not pg.rotation:
            rows=typeset_lines(pg,key)
        if rows and allowed(pg,rows):yield pg,rows
        if n==1 and not rows and lang=="ko" and len(key)>=15 and not pg.rotation:
            # A merged OCR block can hide the heading label. Require the exact
            # printed title, then corroborate the byline from the final credits.
            exact=[r for r in pg.lines if r.key==key and r.proof and not r.bad and r.y<pg.height*0.61]
            if len(exact)!=1 or (exact[0].id,) in seen:continue
            below=under(pg,exact)
            if not below or below[0].pt>0.91*exact[0].pt:continue
            slots=korean(below[0],pg)
            if slots and staff_summary(doc,[s.name for s in slots]):
                yield pg,tuple(exact)

def alternating(page,heading,lang):
    """Detect a run of repeated (name, appointment, optional email) groups.
    Once a second group starts it is unsafe to treat the first name as complete.
    """
    seq=[r for r in page.lines if r.y>heading[-1].y+0.53*heading[-1].pt and len(r.key)>1]
    while (seq and seq[0].pt<0.75*heading[0].pt and not seq[0].proof and
           re.fullmatch(r"(?:\d+[)）])+",seq[0].value)):
        seq=seq[1:]
    if len(seq)<4 or seq[0].y-heading[-1].y>6*heading[-1].pt:return None
    read=korean if lang=="ko"else latin
    names=[];i=0;step=None
    while i+1<len(seq) and len(names)<16:
        person=seq[i]
        if person.bad or person.head>=2 or person.label or person.pt>=heading[0].pt:break
        if names and (abs(person.pt-names[0].row.pt)>0.06*person.pt or
                      person.y-seq[i-1].y>4.25*person.pt):break
        cell=read(person,page)
        if lang=="ko" and not cell and re.fullmatch(r"[\u3400-\u9fff]{2,5}",person.value) and len(person.proof)>=2:
            cell=[Slot(person.value,person,support(page,person,person.value))]
        if len(cell)!=1 or len(cell[0].channels)<2:break
        location=seq[i+1]
        if location.label or location.head or not location.proof:break
        # A superscript and a parenthesized institution can be a second
        # PDF text object touching the name on the same baseline.
        same=re.fullmatch(r"(\d+[)])\s*\(([^()]{3,50})\)",canon(location.raw))
        if (lang=="ko" and same and not cell[0].marks and len(location.proof)>=2 and
            abs(location.y-person.y)<0.15*person.pt and abs(location.x-person.end)<0.85*person.pt):
            if not(unit(same[2])or UNIT.search(same[2])):break
            cell=[replace(cell[0],marks=same[1])]
            address=same[2];role=""
        else:
            if (location.pt>=0.985*person.pt or
                not 0.73*person.pt<location.y-person.y<2.6*person.pt or not location.aligned(person)):break
            tag=ROLE_ADDRESS.fullmatch(canon(location.value))
            role,address=(tag[1],tag[2])if tag else ("",location.value.strip("() "))
        if not (UNIT.search(address) or ADDRESS_NOUN.search(address) or (lang=="ko"and unit(address))):break
        if len(location.proof)<2 and not (location.value.startswith("(")and location.value.endswith(")")):break
        k=cell[0]
        end=i+2
        if end<len(seq)and "@"in seq[end].raw and seq[end].y-location.y<2.5*person.pt:end+=1
        if names and step!=end-i:return []
        names.append(Slot(k.name,person,k.channels,k.marks,address,location,role))
        step=end-i;i=end
    if len(names)<2:
        if names and i<len(seq) and not seq[i].bad and abs(seq[i].pt-names[0].row.pt)<0.05*seq[i].pt and (
            seq[i].y-seq[i-1].y<3.5*seq[i].pt and (read(seq[i],page) or re.fullmatch(r"[\u3400-\u9fff]{2,5}",seq[i].value))):
            return []
        return None
    if i<len(seq) and not (seq[i].label or seq[i].head or seq[i].y-seq[i-1].y>2.6*seq[i-1].pt):return []
    if len({letters(s.name)for s in names})!=len(names):return []
    return names

def bylines(doc,offers,base,lang):
    """All consumers see the same parse of the same caption in this call."""
    cache=doc.get("_parsed")
    if cache is None:return _bylines(doc,offers,base,lang)
    key=("byline",lang,tuple((base.get(field)or{}).get("value")for field in ("title","title_en")),
         tuple((frame.ids,frame.value) for frame in offers))
    if key not in cache:cache[key]=_bylines(doc,offers,base,lang)
    return cache[key]

def matched_rows(slots,foreign):
    direct=match([t.name for t in slots],[(x.name,x.row)for x in foreign])
    if direct:return direct
    # In a pair of adjacent lists sharing the same delimiter there can be
    # one name for which Korean romanization gives no evidence (e.g. a
    # different language). Only the unique unmatched slot can take it.
    n=len(slots)
    if n<3 or n!=len(foreign)or not all(len(s.channels)>=2 for s in slots+foreign):return
    a,b=slots[0].row,foreign[0].row
    if (a.page!=b.page or not 0.6*a.pt<abs(a.y-b.y)<2.7*a.pt or not a.aligned(b)
            or any(x.row!=a for x in slots)or any(x.row!=b for x in foreign)):return
    separators=lambda r:re.findall("[·⋅∙•･・‧․]",r.raw)
    if len(separators(a))!=n-1 or separators(a)!=separators(b):return
    table=[[relation(s.name,f.name)for f in foreign]for s in slots]
    if (sum(row[i]==0 for i,row in enumerate(table))!=1 or max(map(max,table))<4
            or any(x for i,row in enumerate(table)for j,x in enumerate(row)if i!=j)):return
    return list(range(n)),table

def stacked(offers,base):
    """Two title rows can share a pair of adjacent bylines in the same lane."""
    headings={code:letters((base.get(field)or{}).get("value"))
              for code,field in (("ko","title"),("lat","title_en"))}
    usable=[f for f in offers if f.page.number<=2 and len(f.channels)>=2 and
            f.lang in headings and letters(f.value)==headings[f.lang]]
    for first in usable:
        if first.boundary!="parallel":continue
        for tail in usable:
            if first.lang==tail.lang or first.following!=tail.rows[0]or len(tail.credit)<2:continue
            a,b=tail.credit[:2]
            if not (a.lang!=b.lang and not a.head and not b.head and a.aligned(b)
                    and max(a.pt,b.pt)<max(tail.rows[0].pt,first.rows[0].pt)
                    and 0.55<(b.y-a.y)/a.pt<2.7):continue
            ko,eng=(a,b)if a.lang=="ko"else (b,a)
            native=korean(ko,tail.page)
            roman=latin(eng,tail.page)
            if not native or len(roman)!=len(native):continue
            pair=matched_rows(native,roman)
            if not pair or pair[0]!=list(range(len(native))):continue
            yield {first.lang:(first.page,first.rows,native if first.lang=="ko"else roman),
                   tail.lang:(tail.page,tail.rows,native if tail.lang=="ko"else roman)}

def _bylines(doc,offers,base,lang):
    read=korean if lang=="ko"else latin
    candidates=[]
    for page,heading in lines_under(doc,offers,base,lang):
        cards=alternating(page,heading,lang)
        if cards is not None:
            if cards:candidates.append((page,heading,cards))
            continue
        lines=under(page,heading)
        if not lines:continue
        if lang=="lat"and (joined:=continued_affiliation(page,lines)):
            candidates.append((page,heading,joined))
            continue
        if len(lines)==1 and lines[0].pt<0.75*heading[0].pt and re.fullmatch(
                r"(?:\d+[)）]){2,5}",lines[0].value):
            # Detached note counters can lie between heading and credit.
            more=under(page,lines)
            if more and len(more[0].proof)>=2 and more[0].y-heading[-1].y<6*heading[0].pt:
                lines=more
        group=[]
        for line in lines:
            if line.key.isdigit()and line.pt<0.82*heading[0].pt:continue
            if line.pt>heading[0].pt or line.margin>=2 or line.label:break
            if line.head>=2 and not (lang=="lat" and not group and line.pt<0.95*heading[0].pt
                    and re.search(r"[*†‡]\s*$",line.raw)and len(line.proof)>=2):break
            if group:
                previous=group[-1].row
                cells=all("("in r.value and ")"in r.value and len(r.proof)>=2 for r in (line,previous))
                bound=0.16 if cells and line.aligned(previous)else 0.09
                if abs(line.pt-group[0].row.pt)>bound*line.pt or line.y-previous.y>2.65*line.pt:break
            found=read(line,page)
            if not found:break
            group.extend(found)
        if not group or len(group)>16 or len({letters(x.name) for x in group})!=len(group):continue
        candidates.append((page,heading,group))
    if not candidates:
        candidates=[pair[lang]for pair in stacked(offers,base)]
    if not candidates:return
    detailed=[entry for entry in candidates if entry[2][0].workplace_row]
    if detailed and all(tuple(letters(x.name)for x in entry[2])==tuple(
            letters(x.name)for x in detailed[0][2][:len(entry[2])])for entry in candidates):
        candidates=detailed
    if len({tuple(letters(i.name) for i in hits)for _,_,hits in candidates})!=1:return
    return candidates[0]

def describe_slots(slots):
    rows={s.row.id:s.row.evidence()for s in slots}
    return list(rows.values())

def self_contained(native,latin):
    np,kn,ko=native
    ep,en,ro=latin
    if (len({s.row.id for s in ko})!=1 or len({s.row.id for s in ro})!=1
        or ko[0].row.pt>=kn[0].pt or ro[0].row.pt>=en[0].pt
        or any(len(s.channels)<2 for s in ko+ro)):return
    def after(page,slot):
        return [r for r in page.lines if 0.55*slot.pt<r.y-slot.y<6*slot.pt and len(r.key)>1]
    a=after(np,ko[0].row)
    b=after(ep,ro[0].row)
    native_address=any(v.workplace for v in ko)
    if not native_address and a and UNIT.search(a[0].raw) and len(a[0].proof)>=2:
        native_address=True
    if not native_address or not a or not any(r.label for r in a[:2]):return
    if not b or len(b[0].proof)<2 or len(b[0].key)>95 or b[0].pt>1.08*ro[0].row.pt:return
    if not (UNIT.search(b[0].raw) or re.fullmatch(r"\([A-Z][A-Za-z& .,-]{5,88}\)",b[0].value)):return
    if not b[0].aligned(ro[0].row) or b[0].y-ro[0].row.y>2.6*ro[0].row.pt:return
    return [r.evidence()for r in a[:2]+b[:1]]

def spelling_span(line,names):
    """Find the unique partition of one signed line.
    A dot between syllables and a comma inside a reversed name belong to
    the spelling. Do not replace them with generated hyphens or spaces.
    """
    from functools import lru_cache

    raw=line.value
    if not re.search(r"[·⋅∙•･・‧․,]",raw)or len(raw)>240 or len(names)>12:return
    cuts=list(re.finditer(r"(?:\s*[·⋅∙•･・‧․,;&]\s*|\s+and\s+|\s{3,})",raw))
    if not cuts or len(cuts)>28:return
    begins=[0]+[t.end()for t in cuts]
    ends=[t.start()for t in cuts]+[len(raw)]
    @lru_cache(None)
    def alternatives(person,start):
        if person==len(names):return [()]if start==len(begins)else []
        candidates=[]
        for end in range(start,min(len(begins),start+3)):
            part=raw[begins[start]:ends[end]].strip()
            text=re.sub(r"[*†‡0-9)]+$","",part).strip()
            if not re.fullmatch(r"[A-Za-z][A-Za-z ,.'’·⋅∙•･・‧․-]{3,39}",text):continue
            if text.count(",")>1 or not 2<=len(text.replace(","," ").split())<=4:continue
            if len(re.findall(r"[·⋅∙•･・‧․]",text))>1:continue
            if re.search(r"\s+[·⋅∙•･・‧․]|[·⋅∙•･・‧․]\s+",text):continue
            if re.search(r"\band\b",text,re.I)or UNIT.search(text):continue
            if relation(names[person],text)<2:continue
            for tail in alternatives(person+1,end+1):
                candidates.append(((text,begins[start],ends[end]),)+tail)
                if len(candidates)>1:return candidates
        return candidates
    found=alternatives(0,0)
    if len(found)!=1:return
    values=found[0]
    links=match(names,[(v,line)for v,a,b in values])
    if not links or links[0]!=list(range(len(names))):return
    return values

def partitioned_byline(doc,base,offers,names):
    found={}
    for page,heading in lines_under(doc,offers,base,"lat"):
        rows=under(page,heading)
        if len(rows)<2:continue
        line,nxt=rows[:2]
        if (line.bad or line.head or len(line.proof)<2 or line.pt>=heading[0].pt
            or nxt.y-line.y<0.65*line.pt or not (nxt.label or nxt.head or UNIT.search(nxt.value)
            or (nxt.y-line.y>2.25*line.pt and len(nxt.key)>32))):continue
        parts=spelling_span(line,names)
        if not parts:continue
        cells=[Slot(s,line,readings(page,line,s))for s,a,b in parts]
        if any(len(s.channels)<2 for s in cells):continue
        found[line.id]=((page,heading,cells),dict(row=line.id,spans=[[a,b]for s,a,b in parts],
                    stop=nxt.evidence()))
    if len(found)==1:return next(iter(found.values()))

def complete_positions(native,roman):
    """Disambiguate one forced slot, only in two complete placement records."""
    page,heading,slots=roman
    ko=native[2]
    if len(ko)<2:return
    if (len({t.row.id for t in slots})==1 and len({t.row.id for t in ko})==1
            and all(t.marks and len(t.channels)>=2 for t in ko)
            and all(len(t.channels)>=2 for t in slots)):
        # Cross-check the complete marker sequence in both printed lists.
        marks=re.findall(r"[*†‡]+",slots[0].row.raw)
        if (len(set(marks))>=2 and marks==[t.marks for t in ko]
                and re.sub(r"[*†‡]","",slots[0].row.key)=="".join(letters(t.name)for t in slots)):
            return describe_slots(ko+slots)
    if (all(s.workplace and len(s.channels)>=2 for s in ko) and
        len(set(s.row.id for s in ko))==len(slots)==len(set(s.row.id for s in slots)) and
        all(len(s.channels)>=2 and re.search(r"\([^()]{3,100}\)\s*[*†‡]*$",s.row.value)
            and (UNIT.search(s.row.value) or ADDRESS_NOUN.search(s.row.value))for s in slots)):
        return describe_slots(ko+slots)
    rows=list(dict.fromkeys(v.row for v in slots))
    printed=[item for r in rows for item in numbered_names(r)]
    if [t[1] for t in printed]!=list(range(1,len(slots)+1)):return
    if [letters(t[0])for t in printed]!=[letters(q.name)for q in slots]:return
    if not any(t[2] for t in printed) or any(t[2]!=k.marks for k,t in zip(ko,printed)):return
    n=page.lines.index(rows[-1])+1
    cells=page.lines[n:n+len(slots)]
    if len(cells)!=len(slots):return
    for i,r in enumerate(cells,1):
        if not (re.match(r"^"+str(i)+r"[)）]",r.raw) and len(r.proof)>=2
                and r.pt<rows[0].pt and r.y-(cells[i-2]if i>1 else rows[-1]).y<2.6*rows[0].pt):return
    return [r.evidence()for r in cells]

def literal_byline(doc,base,offers,names):
    """A name already in the record can contain more than five syllables.
    Require every syllable, mark and boundary of a full printed list."""
    if not all(re.fullmatch(r"[가-힣]{2,14}|[\u3400-\u9fff]{2,5}",n)for n in names):return
    candidates=[]
    for page,heading in lines_under(doc,offers,base,"ko"):
        if page.number>2:continue
        lines=under(page,heading)
        if not lines:continue
        r=lines[0]
        if r.pt>=heading[0].pt or r.label or r.head or len(r.proof)<2:continue
        parts=re.split(r"[·⋅∙•ㆍ･・‧․,;]",r.raw)
        if len(parts)!=len(names):continue
        slots=[]
        for n,part in zip(names,parts):
            m=re.fullmatch(re.escape(n)+r"([*†‡\d)]*)",canon(part).replace(" ",""))
            if not m:break
            voices=readings(page,r,n)
            if len(voices)<2:break
            slots.append(Slot(n,r,voices,m[1]))
        if len(slots)==len(names):candidates.append((page,heading,slots))
    if len(candidates)==1:return candidates[0]


def caption_end(group,summary):
    """Require the actual opening of the corresponding summary immediately
    below all names and addresses. No intervening unassigned person is allowed."""
    page,heading,people=group
    body=letters((summary or{}).get("value"))
    if len(body)<70 or summary.get("page")!=page.number:return
    if (not all(len(s.channels)>=2 for s in people)
            or not any(r.head>=2 for r in heading)or any(len(r.proof)<2 for r in heading)):return
    last=people[-1].workplace_row or people[-1].row
    if not (0.4*heading[-1].pt<people[0].row.y-heading[-1].y<5.5*heading[-1].pt):return
    if people[0].row.pt>0.96*max(x.pt for x in heading):return
    rows=[r for r in page.lines if r.y>last.y+last.pt*0.35 and r.key]
    seen=[];opening="";addresses=0
    for r in rows[:17]:
        if r.y-(seen[-1]if seen else last).y>7*last.pt or len(r.proof)<2:return
        seen.append(r)
        if not opening:
            if r.label and re.fullmatch(r"(?:.{0,3}(?:초록|요약)|abstract|summary)",r.key):
                continue
            if (addresses<2 and r.pt<=last.pt and UNIT.search(r.raw)and
                not body.startswith(r.key)and len(r.key)<90 and not r.label
                and r.aligned(last)and not re.search(r"[*†‡]",r.raw)):
                addresses+=1
                continue
        opening+=r.key
        if opening[:50]!=body[:min(50,len(opening))]:return
        if len(opening)>=36:return [r.evidence()for r in seen]


def outline_end(group):
    """A typeset table of contents can precede the native abstract."""
    page,_,slots=group
    if not all(len(s.channels)>=2 and (s.marks or s.workplace)for s in slots):return
    last=slots[-1].workplace_row or slots[-1].row
    below=[z for z in page.lines if z.y>last.y+0.56*last.pt and z.key][:4]
    if not below:return
    first=below[0]
    if first.y-last.y>13*last.pt or len(first.proof)<2:return
    if first.head>=2 and first.label and re.fullmatch(r"(?:.{0,3})(초록|요약)",first.key):
        return [first.evidence()]
    index=int(first.key in ("목차","차례"))
    if len(below)<index+2:return
    first,second=below[index:index+2]
    if not(re.match(r"^(?:Ⅰ|I|1)\s*[.)．]",first.value)
           and re.match(r"^(?:Ⅱ|II|2)\s*[.)．]",second.value)
           and len(first.proof)>=2 and len(second.proof)>=2
           and abs(second.x-first.x)<1.5*first.pt and 0.75*first.pt<second.y-first.y<4*first.pt):return
    return [r.evidence()for r in below[:index+2]]

def paired_boundaries(native,roman,base):
    a,b=native[0],roman[0]
    if a.number>2 or b.number<=a.number:return
    left=caption_end(native,base.get("abstract")) or outline_end(native)
    right=caption_end(roman,base.get("abstract_en"))
    if left and right:return left+right


def close_pair(doc,base,offers):
    """Try an exact cover only after the original matcher abstained. With a
    foreign spelling, a unique remaining slot is usable only when both full
    bylines terminate in addresses, and every other correspondence is strong."""
    old=base.get("authors")or[]
    if not old or all(a.get("roman") for a in old) or any(a.get("role")=="translator" for a in old):return
    names=[letters(a.get("name"))for a in old]
    if not all(names)or len(set(names))!=len(names):return
    native=bylines(doc,offers,base,"ko")
    unusual=not all(KOREAN.fullmatch(v)for v in names)
    if not native and unusual:native=literal_byline(doc,base,offers,names)
    if not native or [s.name for s in native[2]]!=names:return
    roman=bylines(doc,offers,base,"lat")
    partition=None
    if not roman or len(roman[2])!=len(names):
        proposal=partitioned_byline(doc,base,offers,names)
        if not proposal:return
        roman,partition=proposal
    roster=roman[2]
    matrix=[[relation(k,t.name)for t in roster]for k in names]
    if len({letters(x.name)for x in roster})!=len(names):return
    weaker=[]
    for i,row in enumerate(matrix):
        if any(row[j]>row[i]or matrix[j][i]>row[i]for j in range(len(row)) if j!=i):return
        if row[i]<2 or row.count(row[i])>1 or sum(k[i]==row[i]for k in matrix)>1:weaker.append(i)
    extra=[]
    if partition and max(map(max,matrix))<4:
        extra=self_contained(native,roman)
        if not extra:return
    if weaker:
        if len(weaker)!=1:return
        if not unusual and all(matrix[i][i]>=4 for i in range(len(names))if i not in weaker):
            extra=complete_positions(native,roman)
            if not extra and (len(names)==1 or not any(matrix[weaker[0]])):
                extra=self_contained(native,roman)
        if not extra:extra=paired_boundaries(native,roman,base)
        if not extra:return
    after=deepcopy(old)
    for native_slot,latin_slot,a in zip(native[2],roster,after):
        if a.get("roman"):
            if letters(a["roman"])!=letters(latin_slot.name):return
            continue
        a["roman"]=latin_slot.name
        if not isinstance(a.get("evidence"),dict):a["evidence"]={}
        a["evidence"]["parallel_names"]=dict(native=native_slot.description(),roman=latin_slot.description())
    return dict(before=old,after=after,reason="closed_roster",switch="closed_roster",
        evidence=dict(page=native[0].number,boundary="unique_remaining"if weaker else"complete_pair",
        rows=describe_slots(native[2]),byline=describe_slots(roster),anchors=[s.id for s in native[1]+roman[1]],
        native=[s.description()for s in native[2]],roman=[s.description()for s in roster],
        addresses=extra,partition=partition,compatibility=matrix,mapping=list(range(len(names)))))

def unassign(doc,base,offers):
    """Retire a spurious person only if we can reassign their source line."""
    prior=base.get("authors") or []
    if len(prior)<2:return {}
    title=letters((base.get("title")or{}).get("value"))
    def origin(row):
        detected=letters(((row.get("evidence") or {}).get("line")or"").replace(r"\dagger",""))
        name=letters(row.get("name"))
        if not detected and len(name)>5 and name in title and not row.get("markers"):
            return name
        return detected
    if not any((q:=origin(r)) and (q in title or LABEL.fullmatch(q)) for r in prior):
        return {}
    native=bylines(doc,offers,base,"ko")
    if not native:return {}
    page,heading,slots=native
    names=[s.name for s in slots]
    old=[letters(r.get("name"))for r in prior]
    if len(names)>=len(old)or [v for v in old if v in names]!=names:return {}
    keep=[];owners=[];unstable=set()
    for row,name in zip(prior,old):
        if name in names:
            keep.append(row)
            continue
        line=origin(row)
        if not name or row.get("role")or name not in line:return {}
        hits=[r for r in heading if line in r.key and len(r.proof)>=2]
        if not hits and LABEL.fullmatch(line):
            hits=[r for r in page.lines if r.label and r.key==line and len(r.proof)>=2]
        if len(hits)!=1:return {}
        for key in ("affiliation","roman"):
            value=letters(row.get(key))
            if value and value not in line:return {}
        if row.get("affiliation"):unstable.add(letters(row["affiliation"]))
        owners.append(hits[0].evidence())
    # Enforce an exact cover: all survivors, and all surplus tokens, are witnessed.
    ev=dict(page=page.number,boundary="byline_partition",rows=describe_slots(slots),
           owners=owners,slots=[s.description()for s in slots])
    edits=dict(authors=dict(before=prior,after=keep,reason="non_author_origin",
        evidence=ev,switch="byline_partition"))
    existing=base.get("affiliations")or[]
    unsafe=unstable-{letters(x.get("affiliation"))for x in keep}
    if unsafe and existing and all(isinstance(v,str)for v in existing):
        shorter=[v for v in existing if letters(v)not in unsafe]
        if shorter and len(shorter)!=len(existing):
            edits["affiliations"]=dict(before=existing,after=shorter,reason="non_author_origin",
                                evidence=ev,switch="byline_partition")
    return edits

def marks_for(slots,shared_row):
    """Markers attach to a position in print, not a position in an earlier list."""
    def tokens(value):return re.findall(r"\d{1,2}|[*†‡]+",canon(value))
    marks=[tokens(s.marks) for s in slots]
    rows=[s.row for s in slots]
    if len(shared_row)==1 and not any(marks):
        # An unnumbered parallel credit can repeat the marked opening byline.
        line=shared_row[0]
        pieces=SEPARATOR.split(line.raw.strip())
        groups=[re.fullmatch(r"(.+?)([*†‡]+)",t)for t in pieces]
        if len(groups)==len(slots) and all(g and letters(g[1])==s.name for g,s in zip(groups,slots)):
            marks=[tokens(g[2]) for g in groups]
            rows=[line]*len(slots)
    return marks,rows

def paired_edit(prior,native,english,match_data,source,shared_row,allocation):
    np,koheading,slots=native
    ep,latinheading,roman=english
    foreign=all(language(a.get("name")or"")=="lat"for a in prior)
    paired_cards=all(t.workplace_row for t in slots+roman)
    markers,marker_rows=marks_for(slots,shared_row)
    assignments=[]
    after=[]
    for i,s in enumerate(slots):
        eng=roman[i]
        before=prior[source[i]]if i in source else {}
        old_roman=before.get("roman")
        if old_roman and letters(old_roman)!=letters(eng.name):return None
        person=deepcopy(before)
        if foreign or not before or letters(before.get("name"))!=s.name:
            # Keep the foreign appointment and author role on the same person.
            # Do not assign another author's job or use an unverified surname.
            for k in ("_parser","_rescue","_confidence"):person.pop(k,None)
            person.update(name=s.name,markers=markers[i],page=np.number,
                box=np.coordinate([s.row]),uid=next(iter(s.channels.values()))if len(set(s.channels.values()))==1 else None,
                source="printed_parallel_byline",confidence=dict(level="high"if len(s.channels)>2 else "mid",
                     source="printed_parallel_byline"),evidence={})
            person.setdefault("affiliation",None)
            person.setdefault("role",None)
        person["roman"]=old_roman or eng.name
        current=re.findall(r"\d{1,2}|[*†‡]+",canon("".join(person.get("markers")or[])))
        if current!=markers[i]:
            if person.get("page") not in (None,marker_rows[i].page):return None
            # An empty slot can release a wrongly attached mark only if the
            # same row of names proves who actually bears it.
            if current and not markers[i] and markers.count(current)!=1:return None
            if current and person.get("role"):return None
            person["markers"]=markers[i]
        assignments.append(dict(position=i,row=marker_rows[i].id,page=marker_rows[i].page,marks=markers[i]))
        if paired_cards and s.role and not person.get("role"):person["role"]=s.role
        if not isinstance(person.get("evidence"),dict):person["evidence"]={}
        person["evidence"]["parallel_names"]=dict(native=s.description(),roman=eng.description())
        after.append(person)
    evidence=dict(page=np.number,boundary="parallel_roster",rows=describe_slots(slots),byline=describe_slots(roman),
        addresses=[v.workplace_row.evidence()for v in slots+roman if v.workplace_row],
        repeat_credit=[q.evidence()for q in shared_row],
        native_heading=[v.id for v in koheading],latin_heading=[v.id for v in latinheading],
        native_slots=[x.description()for x in slots],roman_slots=[x.description()for x in roman],
        marker_slots=assignments,prior_slots=sorted((i,v) for i,v in source.items()),mapping=match_data[0],compatibility=match_data[1])
    evidence["allocation"]=allocation
    direct=all(x["owner"] in {"literal","parallel_spellings","same_slot","marked_slot",
                              "dissenting_reading","clipped_slot"}for x in allocation)
    return dict(before=prior,after=after,reason="paired_slots"if direct else"accounted_roster",
                switch="parallel_roster"if direct else"byline_partition",evidence=evidence)
