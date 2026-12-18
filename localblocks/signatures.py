"""Align the signature rows bounded by a translated heading and its prose."""
from collections import defaultdict
from copy import deepcopy
import re
from .regions import UNIT, letters, page_view
from .credits import parse_text
from .identity import relation, match

FEATURE="signature_rows"
_EXPAND="signature_positions"
_OFFICE=re.compile(r"(?i)\b(?:faculty|research|association|ph\.?d|candidate|officer|student|graduate|counseling|psychology|center|auditor|society|agency|corporation|hospital|hospitality|univ|abstract|summary|keywords?|introduction|assistant|manager|master|director|academy|foundation|service|corresponding|writer|author|degree|science|art|industry|policy|prof|college|social|review|studies|copyright|journal|education|korea|business|the|law|council|national|korean|this|study|effects?|development|focusing|analysis)\b")
_ATTACHMENT=re.compile(r"[ *†‡\d,)\]）¹²³⁴⁵⁶⁷⁸⁹]+$")
_JOINED=re.compile(r"(?i)\s*(?:[·⋅ㆍ․•∙・‧＆&]|(?<=\s)and(?=\s))\s*")
def fragment(value):
    s=re.sub(r"^(?:\d{1,2}[)）])+","",value.strip()).strip(" :*†‡")
    if not s or not s[0].isupper():return []
    txt=re.split(r"\(|（|[|│┃]",s,maxsplit=1)[0].strip()
    if UNIT.search(txt)or _OFFICE.search(txt)or len(txt)>190:return []
    parts=[]
    for part in _JOINED.split(txt):
        v=_ATTACHMENT.sub("",part.strip())
        if not v:continue
        items=parse_text(v)
        if not items:return []
        for item in items:
            tokens=re.split(r"[ ,，]+",item)
            if len(letters(item))<4 or len(item)>43 or len(tokens)>5:return []
            if any(word and not word[0].isupper() and word.lower()not in ("de","van","von","der","la","le","al")
                   for word in tokens):return []
            parts.append(item)
    return parts

def signature(page,title,summary):
    rows=page.lines
    if not rows:return
    stream="";offset=[]
    for r in rows:
        offset.append(len(stream));stream+=letters(r.raw)
    tail=title[-min(21,len(title)):]
    if len(tail)<8:return
    start=stream.find(tail)
    intro=stream.find(summary[:21])if len(summary)>35 else -1
    if start<0 or intro>=0 and start>=intro:
        # The print can have a typo in the last title word. Locate a unique,
        # long leading run and require the start of the body independently.
        if intro<0 or len(title)<26:return
        begin=stream.find(title[:23])
        if begin<0 or begin>=intro:return
        stop=next((v for v in offset if v>=begin+len(title)-5),None)
        if stop is None or abs(stop-begin-len(title))>6:return
        end=stop
    else:end=start+len(tail)
    index=max(i for i,x in enumerate(offset)if x<end)
    if rows[index].y>.78*page.height:return
    # A title must end before the byline and the latter must end before body text.
    body=stream.find(summary[:21],end) if len(summary)>35 else -1
    names=[];evidence=[];address=False
    for i,r in enumerate(rows[index+1:index+23],index+1):
        if body>=0 and offset[i]>=body:break
        if r.y-rows[index].y>.365*page.height:break
        if r.key in ("abstract","summary","keywords")and names:break
        if r.margin>=2 or re.search(r"(?i)corresponding\s+author|@|https?://",r.raw):break
        if not r.key or r.key.isnumeric():continue
        candidates=fragment(r.value)
        if not candidates:
            if UNIT.search(r.value) or _OFFICE.search(r.value) or r.value.strip().startswith("("):
                if names:address=True
            if len(r.key)>56 and not UNIT.search(r.value) and body<0 or (not names and len(r.key)>22):break
            if names and len(r.key)>32 and r.value[-1:] in ".!?":break
            continue
        if r.pt>1.2*rows[index].pt:break
        for name in candidates:
            attested={}
            for uid,block in page.blocks.items():
                b=block["box"]
                assigned=any(v["uid"]==uid for v in r.proof.values())
                if not assigned and (not b or r.y<b[1]-r.pt or r.y>b[3]+r.pt):continue
                for voice,t in block["votes"]:
                    if letters(name) in letters(t):attested[voice]=uid
            if not attested:return
            names.append(name)
            evidence.append(dict(row=r.evidence(),votes=attested))
        if "("in r.value or "|"in r.value:address=True
    if not names or len(names)!=len(set(map(letters,names))):return
    return dict(page=page.number,names=names,rows=evidence,title=rows[index].evidence(),
                address=address,paragraph=body>=0)

def from_blocks(page,title):
    if any(len(r.key)>16 for r in page.lines):return
    for uid,b in page.blocks.items():
        s=b["text"].splitlines()[0]if b.get("text")else""
        if not ("("in s or "|"in s) or not UNIT.search(s):continue
        names=fragment(s)
        if len(names)!=1:continue
        label=[key for key,v in page.blocks.items()if v["box"][1]<b["box"][1] and
               len(title)>16 and title[-16:]in letters(v.get("text"))]
        votes={voice:uid for voice,v in b["votes"]if letters(names[0])in letters(v)}
        if len(votes)<2 or not label:continue
        return dict(page=page.number,names=names,rows=[dict(votes=votes,row=dict(uid=uid,
            text=s,box=b["box"],page=page.number))],title=label,address=True,paragraph=True)

def native_rows(doc):
    pg=page_view(doc,1)
    result=[]
    for r in pg.lines:
        if r.y>.67*pg.height or len(r.proof)<1:continue
        m=re.match(r"^(?:\d{1,2}[)）]\s*)?((?:[가-힣]{2,5}[*†‡]{1,8}\s*[·ㆍ․⋅]?\s*)+)",r.raw.strip())
        if m:
            workplace=r.raw.strip()[m.end():].strip()
            if workplace and not re.fullmatch("[가-힣A-Za-z0-9()·ㆍ .,-]{2,36}",workplace):continue
            for t in re.finditer(r"([가-힣]{2,5})([*†‡]+)",m[1]):
                result.append((t[1],r,workplace,list(t[2])))
    if result:yield result
    # A sequence of full name/appointment lines with separate footnote marks.
    role=[]
    for j,r in enumerate(pg.lines):
        if not .1*pg.height<r.y<.62*pg.height:continue
        txt=re.sub(r"^\d{1,2}[)）]\s*","",r.raw.strip())
        if re.fullmatch(r"[가-힣]{2,5}",txt):
            txt+="".join(s.raw for s in pg.lines[j+1:j+3]if abs(s.y-r.y)<r.pt*.45)
        if m:=re.match(r"^([가-힣]{2,5})\s*([†‡*]*)\s*\((.{3,75})\)",txt):
            if not (UNIT.search(m[3])or re.search("교사|채용|유치원|센터|박사",m[3])):continue
            role.append((m[1],r,m[3],list(m[2])))
    if role and role!=result:yield role
    # In a widely tracked byline a PDF row can contain just one syllable.
    rows=defaultdict(list)
    for r in pg.lines:
        if r.y<.62*pg.height and re.fullmatch("[가-힣]",r.value):
            rows[round(r.y)].append(r)
    for group in rows.values():
        if not 4<=len(group)<=27:continue
        parts=[]
        for r in sorted(group,key=lambda v:v.x):
            if not parts or r.x-parts[-1][-1].end>2.15*r.pt:parts.append([])
            parts[-1].append(r)
        if len(parts)>=2 and all(2<=len(t)<=4 for t in parts):
            yield [("".join(z.value for z in t),t[0],"",[])for t in parts]

def readings(doc,base):
    title=letters((base.get("title_en")or{}).get("value"))
    summary=letters((base.get("abstract_en")or{}).get("value"))
    for n in sorted(map(int,doc["pages"])):
        pg=page_view(doc,n)
        found=signature(pg,title,summary)or from_blocks(pg,title)
        if found:yield found


def _ordered(names,text):
    end=0;places=[]
    for name in names:
        place=text.find(letters(name),end)
        if place<0:return
        end=place+len(letters(name));places.append(place)
    return places

def choose(doc,base,expand=True):
    prior=base.get("authors")or[]
    if not prior or any(a.get("roman")or a.get("role")=="translator"for a in prior):return {}
    original=prior
    if expand:prior,spelling=printed_spellings(doc,prior)
    else:spelling=[]
    heading=signed_title(doc,base)
    if heading:base=dict(base,title_en=heading["after"])
    offers=list(readings(doc,base))
    if len(offers)!=1:return {}
    proof=offers[0];foreign=proof["names"]
    if len(foreign)>12:return {}
    native=[a.get("name")or"" for a in prior]
    if not all(native)or len(set(native))!=len(native):return {}
    pg=page_view(doc,1)
    stream="".join(letters(r.raw)for r in pg.lines if r.y<.7*pg.height)
    rows=None
    roles=list(native_rows(doc)) if expand else []
    alternatives=[group for group in roles if len(group)==len(foreign)
                  and set(native)<=set(v[0] for v in group)]
    if alternatives:
        rows=alternatives[0]
        if any([k[0]for k in q]!=[k[0]for k in rows]for q in alternatives):return {}
        native=[v[0]for v in rows]
    elif len(native)>len(foreign)and expand:
        # A title line must never be counted as an extra author.
        title=letters((base.get("title")or{}).get("value"))
        unsafe=[]
        for p in prior:
            line=letters((p.get("evidence")or{}).get("line"))
            if len(line)>=10 and line in title and letters(p["name"]) in line and (
                    not p.get("affiliation")or letters(p["affiliation"])in line):
                unsafe.append(p["name"])
        native=[n for n in native if n not in unsafe]
    if len(native)!=len(foreign) or len(set(native))!=len(native):return {}
    if not rows and all(letters(k) in stream for k in native):
        native.sort(key=lambda k:stream.find(letters(k)))
    scores=[[relation(n,k)for k in foreign]for n in native]
    anchored=_ordered(native,stream)
    paired=match(native,[(v,)for v in foreign])
    voices=min(len(record['votes'])for record in proof["rows"])
    if paired:
        ids=paired[0]
        if not proof["paragraph"]and not proof["address"]and voices<2:return {}
    else:
        if voices<2 or not (proof["address"]or proof["paragraph"]):return {}
        # Do not guess a permutation from order alone when name evidence conflicts.
        if not (anchored or rows)and not(len(native)==1 and proof["address"]):return {}
        ids=list(range(len(native)))
        if any(any(s>scores[i][i]and j!=i for j,s in enumerate(line))for i,line in enumerate(scores)):
            if not(rows and proof["address"]and min(line[i]for i,line in enumerate(scores))>=2):return {}
        weak=sum(line[i]<2 for i,line in enumerate(scores))
        if weak>1 and not(proof["address"]and proof["paragraph"] and voices>=3 and rows):return {}
        if len(native)==1:
            if not re.search(r"[,，' -]",foreign[0]):return {}
            printed=letters(native[0])
            if not printed or printed in letters((base.get("title") or {}).get("value")):return {}
            solitary=[r for r in pg.lines if r.y<.67*pg.height and not r.head and
                      (letters(re.sub(r"[*†‡]+\d{1,2}[)）]\s*$","",r.raw))==printed or (r.key.startswith(printed) and UNIT.search(r.raw)
                        and not re.search(r"[*†‡]+[·ㆍ․⋅]\s*[가-힣]",r.raw)))]
            if len(solitary)!=1 or len(solitary[0].proof)<1:return {}
            if len([a for a in roles if len(a)>1]):return {}
    if not (anchored or rows or paired or len(native)==1):return {}
    lookup={v["name"]:v for v in prior}
    result=[];created=[]
    for i,name in enumerate(native):
        if name in lookup:
            person=deepcopy(lookup[name])
        else:
            if not rows or scores[i][ids[i]]<2:return {}
            _,r,office,marks=rows[i]
            created.append(name)
            office=office.strip()or None
            unit_ids={v["uid"]for v in r.proof.values()}
            person=dict(name=name,markers=marks,page=pg.number,box=pg.coordinate([r]),
                        uid=next(iter(unit_ids))if len(unit_ids)==1 else None,affiliation=office,role=None,
                        source="printed_signature",confidence=dict(source="printed_signature",level="mid"),
                        evidence={"line":r.raw,"row":r.evidence()})
        person["roman"]=foreign[ids[i]]
        person.setdefault("evidence",{})["translated_signature"]=proof["rows"][ids[i]]
        result.append(person)
    evidence=dict(proof,identity=scores,mapping=ids,native=native,created=created,
                  origin=[p[1].evidence()for p in rows]if rows else [],ordered=anchored)
    evidence["spelling"]=spelling
    feature=_EXPAND if created or spelling or sorted(native)!=sorted(lookup)else FEATURE
    if len(prior)==len(result):
        # Preserve the supplied native order and attach by identity.
        result=sorted(result,key=lambda q:list(lookup).index(q["name"]))
    output={"authors":dict(before=original,after=result,switch=feature,reason="translated_signature",evidence=evidence)}
    if heading:output["title_en"]=heading
    return output

def printed_spellings(doc,old):
    page=page_view(doc,1)
    out=deepcopy(old)
    changes=[]
    for who in out:
        name=who["name"]
        candidates=[]
        for r in page.lines:
            if r.y>.62*page.height:continue
            found=re.fullmatch(r"\s*([가-힣一-鿿]{2,5})(?:\s*\(([一-鿿]{2,6})\))?[*†‡]+\s*",r.raw)
            if not found or not (found[2]or re.fullmatch("[一-鿿]+",found[1])):continue
            proposed=found[1]
            if len(name)!=len(proposed)or sum(a!=b for a,b in zip(name,proposed))!=1:continue
            block=page.blocks.get(who.get("uid"))
            if not block:continue
            proof={c for c,t in block["votes"] if proposed in t}
            if len(proof)>=2 or found[2] and proof and any(found[2]in t for c,t in block["votes"]):
                candidates.append((proposed,r,sorted(proof)))
        if len(candidates)==1:
            s,r,votes=candidates[0]
            who["name"]=s
            changes.append(dict(before=name,after=s,row=r.evidence(),votes=votes))
    return out,changes

def signed_title(doc,base):
    old=base.get("title_en")or{}
    t=letters(old.get("value"))
    body=letters((base.get("abstract_en")or{}).get("value"))
    if min(len(t),len(body))<68 or t[:55]!=body[:55]:return
    n=old.get("page")
    if str(n)not in doc["pages"]:return
    p=page_view(doc,n)
    for j,r in enumerate(p.lines):
        if r.key not in ("abstract","summary"):continue
        headings=[]
        for q in p.lines[j+1:j+8]:
            if not q.head or q.margin:break
            headings.append(q)
        if not headings or j+len(headings)+2>=len(p.lines):continue
        name,opening=p.lines[j+len(headings)+1:j+len(headings)+3]
        if not fragment(name.value)or not body.startswith(letters(opening.value)[:16]):continue
        text=" ".join(s.value for s in headings)
        if not 20<len(text)<320 or len(name.proof)<2 or body.startswith(letters(text)):continue
        return dict(before=old,after=dict(value=text,page=n,box=p.coordinate(headings),uid=None,
                         confidence=dict(source="signed_title",level="mid")),reason="title_above_byline",
                    switch=FEATURE,evidence=dict(page=n,rows=[q.evidence()for q in headings],
                         name=name.evidence(),opening=opening.evidence()))
