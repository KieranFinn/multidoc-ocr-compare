"""Resolve the role of a printed title, independently of which language opens the article."""
import re

from .anchors import support
from .judge import closed,short_delta
from .paragraphs import bands
from .regions import Frame,heading_key as reference_key,language, letters, page_view

SECTION = re.compile(r"^\s*(?:\d+(?:\.\d+)*[.)]?\s+|[Ⅰ-Ⅹ]+[.)]?\s+)")
CITE = re.compile(r"(?:19|20)\d\d\s*[.,):].{0,320}?(?:\d+\(\d+\)|\d+\s*[-–]\s*\d+)",re.S)
RECEIVED = re.compile(r"(?:논문)?(?:접수일|게재확정일|심사완료일|수정일|투고일)")

def native_head(frame):
    if frame.lang!="ko" or not frame.channels or not closed(frame):
        return False
    first=frame.rows[0]
    by=frame.following
    return bool(
        first.head>=2 and by.pt <= 0.86*first.pt
        and len(letters(frame.value))>=7 and not SECTION.match(first.raw)
        and by.lang=="ko" and len(by.key)<=45
        and (len(by.proof)>=2 or (by.proof and re.search(r"[*＊†‡]",by.raw)
             and any(x.label and "초록"in x.key and by.y<x.y<by.y+7*by.pt for x in frame.page.lines)))
        and frame.boundary in ("credit","affiliation") and not by.label
        and not re.search(r"[.!?]\s*$",by.value)
    )

def typeset_lines(page,expected):
    """A justified line may be emitted by the PDF as one box per word.
    Check the complete physical run, in reading order, against the claimed title."""
    seq=bands(page)
    for i,first in enumerate(seq):
        if first.y>0.53*page.height:break
        if not expected.startswith(reference_key(first.text))or not any(x.head>=2 for x in first.rows):continue
        used=[];seen=""
        for band in seq[i:i+8]:
            if not 0.72<band.pt/first.pt<1.15 or any(r.margin>=2 or len(r.proof)<2 for r in band.rows):break
            if used and band.y-used[-1].y>2.25*first.pt:break
            seen+=reference_key(band.text)
            if not expected.startswith(seen):break
            used.extend(band.rows)
            if seen==expected and len(used)>1 and sum(len(x.key)for x in used if x.head)>=0.75*len(expected):
                return tuple(used)

def printed_run(page,expected):
    return [x.evidence() for x in typeset_lines(page,expected) or ()]

def repeated_native(doc):
    """Confirm a disputed heading against two separate printed page headers.
    A single matching OCR channel contributes no additional votes.
    """
    heads={}
    for i in sorted(map(int,doc["pages"])):
        if i<5:continue
        pg=page_view(doc,i)
        for r in pg.lines[:4]:
            if r.y>0.135*pg.height or len(r.key)<15 or not r.proof or r.lang!="ko":continue
            heads.setdefault(r.key,{})[i]=r
    samples={k:list(v.values()) for k,v in heads.items()if len(v)>=2}
    if not samples:return
    for n in ("2","3","4"):
        if n not in doc["pages"]:continue
        pg=page_view(doc,n)
        for i,r in enumerate(pg.lines[:8]):
            if r.bad or r.head<2 or r.lang!="ko" or r.y>0.38*pg.height:continue
            group=[];spoken=""
            for j,line in enumerate(pg.lines[i:i+5],i):
                if (line.bad or not line.head or not line.proof or abs(line.pt-r.pt)>0.05*r.pt
                    or (group and not 0.69*r.pt<line.y-group[-1].y<2.1*r.pt)):break
                spoken+=line.key
                group.append(line)
                if spoken not in samples:continue
                if not all(z.pt<0.8*r.pt for z in samples[spoken]):break
                after=[z for z in pg.lines[j+1:j+7]if not z.key.isdecimal()]
                if len(after)<3:break
                name,work,label=after[:3]
                if not(name.lang==work.lang=="ko" and name.pt<0.8*r.pt and name.pt>work.pt
                        and 1.0< (name.y-line.y)/r.pt<4 and not name.head
                        and re.fullmatch("[가-힣]{2,5}",name.key) and re.search(r"[*†‡]",name.raw)
                        and label.label and re.search("요약|초록",label.key)
                        and min(len(a.proof)for a in after[:3])>=2):break
                value=" ".join(pg.witness_text(z)for z in group)
                if letters(value)!=spoken:break
                frame=Frame(pg,tuple(group),pg.lines[i-1]if i else None,name,(name,work),(),value,"credit")
                return frame,[z.evidence()for z in samples[spoken]]

def partner(doc, offers, base):
    """Preserve the other language independently. Never replace an unmatched foreign title."""
    current=(base.get("title") or {}).get("value")or ""
    other=(base.get("title_en") or {}).get("value")or ""
    x,y=reference_key(current),reference_key(other)
    if language(current)!="lat" or min(len(x),len(y))<9 or x not in y:
        return None
    candidates=[q for q in offers if native_head(q)]
    repeated=[]
    if not candidates and (verified:=repeated_native(doc)):
        candidate,repeated=verified
        candidates=[candidate]
    if len({letters(q.value)for q in candidates})!=1:
        return None
    native=candidates[0]
    printed=[q for q in offers if q.lang=="lat" and max(r.head for r in q.rows)>=2
        and q.channels and (y==reference_key(q.value) or (x in reference_key(q.value) and reference_key(q.value) in y))]
    if printed:
        return native,dict(pair_role="independent_credit",parallel=printed[0].evidence(),running=repeated)
    if repeated:return
    for n in (1,2):
        if str(n)not in doc["pages"]:continue
        pg=page_view(doc,n)
        anchored=printed_run(pg,y)
        if anchored:
            return native,dict(pair_role="separate_words",parallel=dict(page=n,rows=anchored))
        for unit in pg.blocks.values():
            if unit["kind"] not in ("Section-header","Title"):continue
            channels=sorted({channel for channel,text in unit["votes"]if reference_key(text)==y})
            if len(channels)<2:continue
            linked=[r for r in pg.lines if any(v["uid"]==unit["uid"]for v in r.proof.values())]
            if not linked or not any(r.head for r in linked) or linked[0].y>0.6*pg.height:continue
            if sum(len(reference_key(r.value))for r in linked if reference_key(r.value)in y)<0.53*len(y):continue
            return native,dict(pair_role="parallel_unit",parallel=dict(page=n,uid=unit["uid"],
                rows=[r.evidence()for r in linked],channels=channels))
    return None

def from_paragraph(doc,frame,base):
    if frame.rows[0].head<2 or not frame.channels:
        return None
    if frame.lang=="lat":
        return from_summary(frame,base)
    if frame.page.number!=1 or frame.lang!="ko":return None
    was=base.get("title")or{}
    old=letters(was.get("value"))
    n=was.get("page")
    if len(old)<105 or len(old)<3*len(letters(frame.value))or str(n)not in doc["pages"]:
        return None
    source=page_view(doc,n)
    common=[r for r in source.lines if not r.head and not r.margin and len(r.key)>14
        and r.key in old and len(r.proof)>=2 and r.pt<frame.rows[0].pt*0.94]
    if len(common)<2 or sum(len(r.key)for r in common)<0.4*len(old):return None
    names= [letters(a.get("name"))for a in base.get("authors") or ()]
    if not names or not all(names):return None
    end=frame.rows[-1]
    byline=[b for b in bands(frame.page) if end.y<b.y<end.y+5.0*end.pt and b.pt<0.9*frame.rows[0].pt
        and all(not r.label for r in b.rows) and re.sub("[^가-힣]","",b.text)=="".join(names)
        and (b.supported or len(b.rows)==len(names)==1 and
             len(support(frame.page,b.rows[0],names[0]))>=2)]
    if len(byline)!=1:return None
    return "paragraph_outside",dict(reassigned=[r.evidence()for r in common],
        signed=[r.evidence()for r in byline[0].rows],
        name_votes=[support(frame.page,r,n) for r in byline[0].rows for n in names if n in r.key])

def merged_front(offers,base):
    """An OCR unit can swallow an entire first page. Confirm the independent
    printed headings and both signed lines before using the first one."""
    old=letters((base.get("title")or{}).get("value"))
    other=letters((base.get("title_en")or{}).get("value"))
    if len(old)<220 or len(other)<15 or old.count(other)!=1:return
    first,rest=old.split(other)
    if len(first)<8 or len(rest)<100:return
    ko=[x for x in offers if x.page.number==1 and x.lang=="ko" and x.boundary=="parallel" and
        len(x.channels)>=2 and min(r.head for r in x.rows)>=2 and
        (letters(x.value)==first or short_delta(letters(x.value),first))]
    en=[x for x in offers if x.page.number==1 and x.lang=="lat" and closed(x) and letters(x.value)==other]
    if len(ko)!=1 or len(en)!=1 or ko[0].following!=en[0].rows[0]:return
    rows=en[0].credit[:2]
    if len(rows)!=2 or [v.lang for v in rows]!=["ko","lat"] or any(len(v.proof)<2 for v in rows):return
    if not rest.startswith("".join(r.key for r in rows)):return
    keys=[r for r in en[0].page.lines if r.y>rows[1].y and len(r.key)>16 and r.key in rest and len(r.proof)>=2]
    if len(keys)<3:return
    return ko[0],"fused_opening",dict(translated=en[0].evidence(),credits=[r.evidence()for r in rows],
                                      relocated=[r.id for r in keys])

def from_summary(frame,base):
    old=base.get("title_en")or{}
    paragraph=base.get("abstract_en")or{}
    key=letters(old.get("value"))
    if not (len(key)>=160 and key==letters(paragraph.get("value")) and
            paragraph.get("page")==old.get("page")==frame.page.number and closed(frame)
            and len(frame.channels)>=2 and min(r.head for r in frame.rows)>=2):return
    names=[letters(a.get("roman"))for a in base.get("authors")or[]]
    if not names or not all(names):return
    tail=[b for b in bands(frame.page)if b.y>frame.rows[-1].y+0.5*frame.rows[-1].pt]
    if not tail or not tail[0].supported or re.sub(r"\d+","",tail[0].key)!="".join(names):return
    labels=[i for i,b in enumerate(tail[:5]) if b.key in ("abstract","summary")and b.supported]
    if len(labels)!=1:return
    body=[b for b in tail[labels[0]+1:] if b.supported and len(b.key)>20 and b.key in key]
    if len(body)<2 or sum(len(b.key)for b in body)<0.65*len(key):return
    return "summary_in_title",dict(signed=tail[0].evidence(),caption=tail[labels[0]].evidence(),
             relocated=[r.id for b in body for r in b.rows])

def unmix(frame, current):
    """A repeating title quoted in front matter is not the entire journal citation."""
    if frame.page.number>2 or not current or frame.lang!="ko":
        return None
    x,y=letters(current),letters(frame.value)
    if len(y)<9 or x==y or frame.rows[0].head < 2:return None
    fragments=[letters(r.value)for r in frame.rows]
    i=0
    for fragment in fragments:
        start=x.find(fragment,i)
        if not fragment or start==-1:return None
        i=start+len(fragment)
    if closed(frame) and CITE.search(current):
        prior=[r for r in frame.page.lines if r.y<frame.rows[0].y and len(r.proof)>=1
            and re.search(r"(?:19|20)\d{2}",r.raw) and (fragments[0] in r.key or r.key in x)]
        if prior and not x.startswith(y):
            return "front_citation",dict(imprint=[r.evidence()for r in prior])
    if x.startswith(y) and "<table" in current and len(RECEIVED.findall(current))>=2:
        receipts=[r for r in frame.page.lines if RECEIVED.search(r.raw)]
        if receipts and all(r.y>frame.rows[-1].y for r in receipts):
            return "receipt_outside",dict(imprint=[r.evidence()for r in receipts])
    return None
