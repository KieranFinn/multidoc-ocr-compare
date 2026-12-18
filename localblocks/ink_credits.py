"""Read the two physically separate bylines of a paper without usable PDF text.

Ink supplies position only. No synthetic PDF row, inferred font or guessed
transliteration enters this path. Keep the channels and image bands auditable.
"""
import re
from collections import defaultdict
from copy import deepcopy
from difflib import SequenceMatcher

from .credits import KOREAN,parse_text
from .identity import match,relation
from .observation import letters,overlap
from .regions import flatten,UNIT

TAG = re.compile(r"\\(?:bullet|ast|star)|</?sup>|[$^{}]",re.I)
OCCUPATION=re.compile(r"(?i)\b(?:university|institute|college|museum|academy|school|centre|center|association|professor|researcher|ph[.]?d)\b")


def clean(text):
    return flatten(TAG.sub("",text)).strip()


def native_slot(text):
    text=clean(text)
    if not re.fullmatch(r"[가-힣*†‡＊•·⋅ㆍ∙․,;、/\s]+",text):return
    parts=re.split(r"[*†‡＊•·⋅ㆍ∙․,;、/]+",text.strip(" *†‡＊•"))
    names=[letters(t)for t in parts if t.strip()]
    if not names or any(not KOREAN.fullmatch(t) or UNIT.search(t)for t in names):return
    return names


def latin_slot(text):
    # A vertical rule introduces a separate, same-line address. It is
    # evidence of a byline and is never stored in the spelling.
    v=clean(text)
    parts=re.split(r"\s*(?:[|｜]|\sI\s)\s*",v,maxsplit=1)
    if len(parts)==2 and not OCCUPATION.search(parts[1]):return
    parts=parts[0].strip()
    if OCCUPATION.search(parts):return
    packed=parts.split(",")
    slots=[re.fullmatch(r"\s*([A-Z][A-Za-z]{5,19})\s*([*†‡]+)\s*",s)for s in packed]
    if len(slots)>1 and all(slots)and len(set(v[2]for v in slots))==len(slots):
        return [s[1]for s in slots]
    persons=[]
    for fragment in parts.split("/"):
        read=parse_text(fragment.strip())
        if not read:return
        persons.extend(read)
    return persons


def bands(cell):
    lines=cell["bands"]
    text=cell["text"].strip().splitlines()
    if not text:return
    if cell["lines"]==1:
        if len(text)==1:yield text[0],lines[0]
        return
    if len(text)<2:return
    # Recover the first credit above the prose or the final one below the
    # subtitle. Do not pretend that each OCR newline is a physical line.
    lead=lines[0]["box"]
    if (lines[1]["box"][1]-lead[3]>0.80*(lead[3]-lead[1]) and
        len(letters(text[1]))>=18 and len(letters(text[0]))<96):
        yield text[0],lines[0]
    if len(lines)==cell["lines"]<=3:
        tail=lines[-1]["box"]
        if (tail[1]-lines[-2]["box"][3]>0.65*(tail[3]-tail[1]) and
            len(letters("".join(text[:-1])))>=9 and len(letters(text[-1]))<87):
            yield text[-1],lines[-1]


def anchors(page,rect,title,byline):
    """Require an independently located, previously extracted heading above this line."""
    if len(title)<8:return []
    x,y,z,h=rect
    found=[]
    for cell in page["ink"]["cells"]:
        spans=cell["bands"]
        a,b,c,d=spans[0]["box"]
        key=letters(cell["text"])
        caption=(key=="abstract"and OCCUPATION.search(byline)and re.search(r"[|｜]",byline)
                and abs(x-c)<page["width"]*0.10
                and ((x+z)/2<page["width"]/2)==((a+c)/2<page["width"]/2))
        if not (0<y-b<page["height"]*0.27 and
                (max(x,a)<min(z,c)or caption)and d-b>=(h-y)*0.85):continue
        if cell["last"]["box"][3]>=y+1:
            # A heading may also contain the byline. The actual last band must
            # coincide with it. Only the preceding characters count as heading.
            if cell["lines"]<2 or min(overlap(rect,cell["last"]["box"]),
                overlap(cell["last"]["box"],rect))<0.71 or not key.endswith(letters(byline)):continue
            key=key[:-len(letters(byline))]
        if len(key)<8:continue
        if not (key in title or title in key or key[:18]==title[:18]):
            # Localize the preceding caption even if a few OCR glyphs disagree.
            # This comparison never supplies characters to a name or title.
            n=min(len(key),len(title))
            if not caption and (n<12 or cell["role"]not in ("Title","Section-header")
                or SequenceMatcher(None,key[:n],title[:n],autojunk=False).ratio()<0.86):continue
        found.append(dict(channel=cell["channel"],uid=cell["uid"],part=cell["part"],box=cell["box"]))
    return found if len({m["channel"]for m in found})>=2 else []


def rosters(page,title,read):
    cells=page["ink"]["cells"]
    votes=defaultdict(list)
    for cell in cells:
        if cell["role"] in ("Page-header","Page-footer","Footnote","Page-number","Table"):continue
        for line,location in bands(cell):
            x,y,z,h=location["box"]
            if z-x<10 or h-y<3.5 or y>page["height"]*0.67 or len(line)>210:continue
            names=read(line)
            if not names or len(names)>16 or len(set(map(letters,names)))!=len(names):continue
            # Independent channels must agree on token boundaries.
            key=tuple(re.sub(r"[, ]+"," ",n.strip().casefold())for n in names)
            item=dict(channel=cell["channel"],uid=cell["uid"],part=cell["part"],member=cell["box"],
                      text=line,observed=location)
            votes[key].append((names,item))
    for group in votes.values():
        for names,e in group:
            rect=e["observed"]["box"]
            peers={q["channel"]:q for _,q in group if
                min(overlap(rect,q["observed"]["box"]),overlap(q["observed"]["box"],rect))>=0.68}
            if len(peers)<2:continue
            heads=anchors(page,rect,title,e["text"])
            if not heads:continue
            yield names,dict(page=page["page"],readings=peers,heading=heads,
                             box=rect,kind="ocr_on_measured_ink",names=names)
            break


def complete_group(rows,native):
    """Never prefer an isolated name if the page prints several adjacent address rows."""
    reliable={names:e for names,e in rows.items()if match(native,[(n,None)for n in names])}
    if len(native)>1 and len(rows)==len(native) and all(len(s)==1 for s in rows):
        cells=sorted(rows.values(),key=lambda r:r["box"][1])
        if (len({v["page"]for v in cells})!=1 or not all(
            len([r for r in v["readings"].values()if OCCUPATION.search(r["text"])])>=2 for v in cells)):return reliable
        for first,second in zip(cells,cells[1:]):
            _,y,x,h=first["box"];r=second["box"]
            if abs(x-r[2])>1.5*(h-y)or not 0.5<(r[1]-y)/(h-y)<3.1:return reliable
        names=tuple(item["names"][0]for item in cells)
        reliable[names]=dict(page=cells[0]["page"],names=names,rows=cells,kind="separate_address_bands")
    return reliable

def repeated_alias(page,spelling,person):
    """Prove another printed spelling with reversed tokens in a named profile."""
    if not page.get("ink"):return
    options=[]
    for key,old in person.items():
        name=old.get("name") or ""
        if name.count(",")!=1:continue
        first,last=name.split(",")
        if letters(last+first)!=letters(spelling)or not letters(last)or not letters(first):continue
        if any(old.get(k)for k in ("role","affiliation","markers")):continue
        members=[]
        for cell in page["ink"]["cells"]:
            parts=cell["text"].strip().splitlines()
            if len(parts)>=2 and letters(parts[0])==key and OCCUPATION.search(parts[1]):
                members.append(dict(channel=cell["channel"],uid=cell["uid"],part=cell["part"],
                    printed=parts[0],observed=cell["bands"][0]))
        if len({m["channel"]for m in members})>=2:
            options.append((key,dict(page=page["page"],spelling=name,readings=members)))
    if len(options)==1:return options[0]

def reconcile(doc,base):
    prior=base.get("authors")or[]
    if not prior or len(prior)>24 or not any(r.get("ink")for r in doc["pages"].values()):return None,"not_applicable"
    if all(a.get("roman")and KOREAN.fullmatch(letters(a["name"]))for a in prior):return None,"complete"
    offers=[{},{}]
    for i,(field,read)in enumerate((("title",native_slot),("title_en",latin_slot))):
        key=letters((base.get(field)or{}).get("value"))
        for n,page in sorted(doc["pages"].items(),key=lambda row:int(row[0])):
            if (not page.get("ink")or page["ink"]["status"]!="measured"or (not i and int(n)>2)):continue
            for names,evidence in rosters(page,key,read):
                offers[i][tuple(names)]=evidence
        if i and len(offers[i])>1:offers[i]=complete_group(offers[i],next(iter(offers[0])))
        if len(offers[i])!=1:return None,("ambiguous_"if offers[i]else"unconfirmed_")+("latin_band"if i else"native_band")
    native,roman=(next(iter(q))for q in offers)
    links=match(native,[(v,None)for v in roman])
    if not links or links[0]!=list(range(len(native))):return None,"ambiguous_pair"
    by_name={letters(a["name"]):a for a in prior}
    variant=None
    if len(native)==len(prior)==1 and native[0] not in by_name:
        old=next(iter(by_name))
        k=native[0]; v=roman[0]
        trace=letters((prior[0].get("evidence")or{}).get("line"))
        # Same physical position, two agreeing OCR channels and the full
        # parallel spelling must all outweigh one conflicting recognition.
        if not (trace==k and KOREAN.fullmatch(old) and len(k)==len(old)>=3
                and sum(a!=b for a,b in zip(k,old))==1 and relation(k,v)>=5
                and relation(k,v)>relation(old,v) and not prior[0].get("roman")):return None,"native_conflict"
        by_name[k]=dict(by_name.pop(old),name=k)
        variant=dict(displaced=old,support=trace,comparison=[relation(old,v),relation(k,v)])
    if len(by_name)!=len(prior)or not all(n in by_name for n in native):return None,"native_conflict"
    after=[];aliases=[]
    for i,(k,v)in enumerate(zip(native,roman)):
        item=deepcopy(by_name.pop(k))
        duplicate=by_name.pop(letters(v),None)
        if not duplicate and len(native)==1 and len(by_name)==1:
            other=repeated_alias(doc["pages"]["1"],v,by_name)
            if other:
                by_name.pop(other[0]);aliases.append(other[1])
        if duplicate and (any(duplicate.get(f)for f in ("role","affiliation","markers")) or
             duplicate.get("roman") and letters(duplicate["roman"])!=letters(v)):return None,"occupied_slot"
        if item.get("roman")and letters(item["roman"])!=letters(v):return None,"roman_conflict"
        item["roman"]=item.get("roman")or v
        if not isinstance(item.get("evidence"),dict):item["evidence"]={}
        item["evidence"]["ink_byline"]=dict(position=i,native=offers[0][native]["page"],
              roman=offers[1][roman]["page"],source="ocr_members")
        after.append(item)
    if by_name:return None,"unassigned_slot"
    if after==prior:return None,"complete"
    return dict(before=prior,after=after,reason="ink_confirmed_pair",switch="ink_credits",
           evidence=dict(native=offers[0][native],roman=offers[1][roman],mapping=links[0],
               compatibility=links[1],boundary="measured_byline",text_source="ocr_members",variant=variant,
               aliases=aliases,geometry_source="pdf_raster",page=offers[1][roman]["page"])),"ink_confirmed_pair"
