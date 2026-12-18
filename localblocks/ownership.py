"""Establish which printed object owns a disputed part of a heading."""
import re
from difflib import SequenceMatcher

from .credits import parse_credit
from .judge import closed
from .regions import UNIT, letters, short_name, SUB, language

def between_lines(frame,old):
    if len(frame.rows)<3:return
    parts=[r.key for r in frame.rows]
    if "".join(parts)!=letters(frame.value):return
    for i in range(1,len(parts)-1):
        mid=frame.rows[i]
        if len(mid.key)<3 or mid.head<2 or mid.pt<0.85*frame.rows[0].pt:continue
        if old=="".join(parts[:i]+parts[i+1:]) and not mid.key.isnumeric():
            return dict(inserted=mid.evidence())

def region_owner(frame,text):
    if len(text)<3 or SUB.match(text):return
    prev=frame.rows[-1]
    rows=[r for r in frame.page.lines if 0.5*prev.pt<r.y-prev.y<9*prev.pt]
    for i,row in enumerate(rows[:8]):
        if row.label or row.bad:break
        if len(row.proof)<2 or row.head or row.pt>1.03*frame.rows[0].pt:continue
        if row.lang=="lat" and row.key==text and len(text)>5:
            # Name recognition can strip a trailing parenthesis. If any
            # of its text remains unassigned, a subtitle may occupy this
            # line. Do not discard it just because its first words parse.
            people=parse_credit(row)
            if people and (letters("".join(people))==text or UNIT.search(row.value)):
                return dict(owner="byline",rows=[row.evidence()])
        if i==0 and len(text)>85 and row.key and text.startswith(row.key):
            # A title immediately followed by a full article paragraph can
            # also be truncated before the authors. Require a complete match.
            if not row.head and row.pt<0.78*frame.rows[0].pt and len(row.key)>20:
                matched=[]
                for candidate in rows:
                    if candidate.head or candidate.bad or len(candidate.proof)<2:break
                    matched.append(candidate)
                    if "".join(r.key for r in matched)==text:
                        return dict(owner="paragraph",rows=[r.evidence()for r in matched])

def prefix_owner(frame,prefix):
    if not prefix or frame.lang!="ko":return
    top=frame.rows[0]
    previous=[r for r in frame.page.lines if 0.5*top.pt<top.y-r.y<6*top.pt and
              r.pt<0.79*top.pt and r.lang=="lat" and not r.bad and len(r.proof)>=2]
    for i in range(len(previous)):
        seq=previous[i:]
        if not any(UNIT.search(r.value)for r in seq):continue
        for omit in (False,True):
            key="".join(re.sub(r"\d","",r.key)if omit else r.key for r in seq)
            target=re.sub(r"\d","",prefix)if omit else prefix
            if key==target and len(key)>16:
                return dict(owner="parallel_credit",rows=[r.evidence()for r in seq])

def repeated(frames,current):
    """Two independently printed openings agree on the same title and person.
    Require all text outside the title to belong to a separate numbered lane
    or a confirmed byline. Never drop unmatched words from a subtitle."""
    a=letters(current)
    if len(a)<6:return
    for frame in frames:
        if frame.page.number!=1 or frame.lang!="ko"or not closed(frame):continue
        b=letters(frame.value)
        if a==b:continue
        peer=next((f for f in frames if f.page.number==2 and f.lang==frame.lang and
                   letters(f.value)==b and len(f.channels)>=2 and f.rows[0].head>=2),None)
        if not peer or len(frame.channels)<2 or frame.rows[0].head<2:continue
        top=frame.rows[0]
        sections=[r for r in frame.page.lines
            if r.y>frame.following.y and r.key==a and len(r.proof)>=2 and r.pt<0.8*top.pt
            and re.match(r"^(?:[IVX]+|[Ⅰ-Ⅹ]+|\d+)\s*[.)]",r.raw)]
        if (len(sections)==1 and frame.following.key==peer.following.key
            and min(len(f.following.proof)for f in (frame,peer))>=2):
            return frame,"section_outside",dict(other=peer.evidence(),contents=sections[0].evidence())
        side=[r for r in frame.page.lines if r.end<top.x-0.5*top.pt and
              top.y-4*top.pt<r.y<frame.rows[-1].y+top.pt]
        numbers=[r for r in side if r.key.isdecimal()and len(r.key)<=3 and r.pt>1.2*top.pt]
        if len(numbers)!=1:continue
        adjacent=[x for x in frame.page.lines if 0.6*top.pt<x.y-frame.rows[-1].y<3.9*top.pt
                    and short_name(x.value) and x.pt<0.8*top.pt and x.lang=="ko" and len(x.proof)>=2]
        if len(adjacent)!=1:continue
        credit=adjacent[0]
        copy=[r for r in peer.page.lines if r.key==credit.key and len(r.proof)>=2 and not r.bad]
        if not copy:continue
        if a.count(b)==1:
            start,stop=a.split(b)
            sidekeys={"",numbers[0].key,"".join(r.key for r in side)}
            if start not in sidekeys or stop not in sidekeys|{credit.key}:continue
        elif len(a)<2*len(b) or credit.key not in a or b in a:continue
        return frame, "two_impressions",dict(other=peer.evidence(),side=[r.evidence()for r in side],
                 credits=[credit.evidence(),copy[0].evidence()])

def dedicated(frame,base,doc):
    """A complete terminal English front matter page can displace a phrase
    picked from the body. Require the old selection to have no title role."""
    old=base.get("title_en")or{}
    raw=old.get("value")or""
    n=frame.page.number
    if not (n>doc["count"]//2 and frame.lang=="lat"and closed(frame)
            and frame.boundary=="credit"and len(frame.channels)>=2
            and min(r.head for r in frame.rows)>=2 and len(letters(frame.value))>=25
            and frame.rows[0].y<0.42*frame.page.height and frame.following.pt<0.84*frame.rows[0].pt):
        return
    if not raw or not (1<int(old.get("page")or 0)<n and re.fullmatch(r"[^a-zA-Z]{0,8}\(.{4,110}\)",raw.strip())):return
    if any(len(r.proof)<2 or SUB.match(r.raw) for r in frame.rows):return
    lines=[r for r in frame.page.lines if r.y>frame.rows[-1].y+0.6*frame.rows[-1].pt]
    addr=[r for r in lines[:15] if UNIT.search(r.value)and len(r.proof)>=2 and not r.bad and r.pt<frame.rows[0].pt]
    if not addr:return
    captions=[r for r in lines if r.y>addr[0].y and len(r.proof)>=2 and re.match(r"^\W*key[ -]*words?\s*[:：]",r.raw,re.I)]
    if len(captions)!=1:return
    body=[r for r in lines if addr[-1].y<r.y<captions[0].y and language(r.value)=="lat"and len(r.proof)>=2]
    if len(body)<5 or sum(len(r.key)for r in body)<200:return
    return dict(units=[r.evidence()for r in addr],text=[body[0].id,body[-1].id],stop=captions[0].evidence())

def note_number(frame,current):
    row=frame.rows[-1]
    y=letters(frame.value)
    if not letters(current).startswith(y):return
    number=letters(current)[len(y):]
    if not re.fullmatch(r"\d{1,2}",number):return
    for mark in row.attachments:
        if mark["kind"]=="link_index" and letters(mark["text"])==number:
            return dict(owner="link_index",mark=mark)
    if not re.search(r"[¹²³⁰⁴⁵⁶⁷⁸⁹]+[)）]?$",current.strip()):return
    marks=[r for r in frame.page.lines if r.key==number and r.pt<0.7*row.pt and
        -0.15*row.pt<r.x-row.end<0.4*row.pt and 0.15*row.pt<row.y-r.y<0.8*row.pt]
    notes=[r for r in frame.page.lines if r.y>0.65*frame.page.height and
        len(r.proof)>=2 and r.pt<0.85*row.pt and re.match(r"^\s*"+number+r"[)）\s]",r.raw)
        and re.search(r"연구비|논문|지원|grant|supported",r.raw,re.I)]
    if len(marks)==len(notes)==1:
        return dict(owner="detached_note",mark=marks[0].evidence(),note=notes[0].evidence())

def other_regions(frame,current):
    """The old reading must be entirely explained by neighbouring roles."""
    x=letters(current);y=letters(frame.value)
    top=frame.rows[0]
    if (frame.page.number>2 or frame.lang!="ko" or len(y)<9 or frame.boundary!="credit"
        or len(frame.following.proof)<2 or frame.following.pt>=0.80*top.pt):return
    above=[r for r in frame.page.lines if 0.6*top.pt<top.y-r.y<8*top.pt and len(r.proof)>=2
           and r.pt<0.82*top.pt]
    for r in above:
        same=r.key==x
        if not same and 0<r.raw.count("\ufffd")<=2:
            pattern=".".join(re.escape(letters(part))for part in r.raw.split("\ufffd"))
            same=re.fullmatch(pattern,x) and any(letters(t).startswith(x) for pr in r.proof.values()
                        for _,t in frame.page.blocks[pr["uid"]]["votes"])
        if (same and top.key in x and frame.following.key in x and
            re.search(r"\b(?:19|20)\d{2}\b",r.raw)and re.search(r"\d+\s*[-–~]\s*\d+",r.raw)
            and r.pt<0.73*top.pt):
            return dict(owner="citation",rows=[r.evidence()])
    if x.count(y)!=1:return
    left,right=x.split(y)
    for i,r in enumerate(above):
        if not (r.head>=2 and re.fullmatch(r"(?:[ivx]+|\d+)?[가-힣]{0,6}(?:논문|특집|기획)",r.key)):continue
        group=above[i:]
        if len(group)>2 or left!="".join(t.key for t in group):continue
        if len(group)>1 and (not right or not all(t.pt<0.70*top.pt for t in group)):continue
        signed=[]
        if right:
            for row in frame.credit:
                if not (len(row.proof)>=2 and not row.head and row.pt<0.8*top.pt and
                        re.search("[*†‡]",row.raw) and re.fullmatch("[가-힣]{2,18}",row.key)):break
                signed.append(row)
                if "".join(v.key for v in signed)==right:break
            if "".join(v.key for v in signed)!=right:continue
        return dict(owner="section_and_credit",rows=[s.evidence()for s in group+signed])

def duplicated_text(frame,current):
    x=letters(current);y=letters(frame.value)
    if not (len(y)>=18 and frame.boundary=="credit" and len(frame.following.proof)>=2):return
    if x.endswith(y):
        prefix=x[:-len(y)]
        label=frame.previous
        if label and label.label and prefix.startswith(label.key):
            prefix=prefix[len(label.key):]
        if len(prefix)>=8 and prefix in y and prefix not in (label.key if label else ""):
            return dict(owner="copied_span",text=prefix,offset=y.index(prefix))
    if y.startswith(x) and len(y)-len(x)>=8 and x.endswith(y[len(x):]):
        last=frame.rows[-1]
        extra=y[len(x):]
        if last.key.endswith(extra*2) and last.head>=2 and len(last.proof)>=2:
            return dict(owner="printed_twice",text=extra,row=last.evidence())

def aligned_reading(frame,base,field,current):
    """Repair a small OCR spelling error only within the very same title group.
    A lost final line must occur intact in a misplaced name plus workplace."""
    old=base.get(field)or{}
    if (old.get("page")!=frame.page.number or frame.boundary!="credit"
            or len(frame.following.proof)<2 or not all(len(r.proof)>=2 for r in frame.rows)):return
    uids={q["uid"] for row in frame.rows for q in row.proof.values()}
    if old.get("uid") not in uids:return
    x=letters(current);full=letters(frame.value)
    if not 18<=len(x)<=310 or not 18<=len(full)<=310:return
    evidence={}
    y=full
    last=frame.rows[-1]
    if len(y)-len(x)>6 and len(frame.rows)>=2 and last.head>=2 and full.endswith(last.key):
        matches=[v for v in base.get("authors")or[] if v.get("uid")in uids and v.get("affiliation")
               and letters(v.get("name"))+letters(v.get("affiliation"))==last.key]
        if len(matches)!=1 or len(last.key)<8:return
        evidence["misplaced_row"]=last.evidence()
        y=y[:-len(last.key)]
    if len(frame.channels)<2 and not evidence:return
    for a in last.attachments:
        suffix=letters(a["text"])
        if a["kind"]=="note" and suffix.isdecimal()and x.endswith(suffix) and not y.endswith(suffix):
            evidence["note"]=a;x=x[:-len(suffix)]
    if x==y:return evidence or None
    if min(len(x),len(y))<16 or abs(len(x)-len(y))>3:return
    changes=[]
    for tag,i,j,k,l in SequenceMatcher(None,x,y,autojunk=False).get_opcodes():
        if tag=="equal":continue
        if max(j-i,l-k)>3 or (i==0 or j==len(x))and (not x[i:j]or not y[k:l]):return
        if not re.fullmatch("[a-z가-힣]+",x[i:j]+y[k:l]):return
        changes.append(dict(old=x[i:j],new=y[k:l],position=i))
    if sum(max(len(q["old"]),len(q["new"]))for q in changes)>max(3,0.035*len(y)):return
    return dict(owner="same_title_region",changes=changes,**evidence)

def resolve(doc,base,field,frames):
    current=(base.get(field)or{}).get("value")or""
    if not current:return None
    double=repeated(frames,current)
    if double:return double
    x=letters(current)
    found=[]
    for frame in frames:
        y=letters(frame.value)
        if not y or x==y or not closed(frame):continue
        if (aligned:=aligned_reading(frame,base,field,current)):
            found.append((frame,"same_title_region",aligned));continue
        if len(frame.channels)<2:continue
        if (attached:=note_number(frame,current)):
            found.append((frame,"verified_note_number",attached));continue
        if (owned:=other_regions(frame,current)):
            found.append((frame,"outside_title",owned));continue
        if (dup:=duplicated_text(frame,current)):
            found.append((frame,"repeated_span",dup));continue
        if field=="title" and category(frame,base,current):
            found.append((frame,"category_outside",dict(category=frame.previous.evidence())))
            continue
        repair=None
        if y in x and len(y)>=10:
            if x.startswith(y):repair=region_owner(frame,x[len(y):])
            elif x.endswith(y):repair=prefix_owner(frame,x[:-len(y)])
            if repair:
                found.append((frame,"separate_role",repair));continue
        if len(y)>len(x)>=12 and (gap:=between_lines(frame,x)):
            found.append((frame,"between_rows",gap));continue
        if r"\dagger" in current and letters(current.replace(r"\dagger",""))==y and any(
            "†"in r.raw for r in frame.rows):
            found.append((frame,"marker_encoding",dict(marker="†")));continue
        if field=="title_en" and (anchor:=dedicated(frame,base,doc)):
            found.append((frame,"separate_abstract_heading",anchor))
    if len(found)==1:return found[0]

def category(frame,base,current):
    prev=frame.previous
    if not (prev and prev.key==letters(current) and len(prev.proof)>=2
        and re.fullmatch(r"\W+[가-힣 ]{2,12}\W+",current.strip())
        and prev.pt<0.88*frame.rows[0].pt and frame.page.number<=2
        and len(letters(frame.value))>=12 and frame.rows[0].head>=2
        and frame.boundary=="credit"and len(frame.following.proof)>=2):return False
    return frame.following.key in {letters(a.get("name"))for a in base.get("authors")or[]}
