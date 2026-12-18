"""A string is excluded from a workplace list only when another printed object
claims it, and a separate, verified workplace remains. Keep both witnesses.
"""
import re
from copy import deepcopy
from .paragraphs import bands
from .judge import short_delta
from .observation import overlap
from .regions import letters,page_view,UNIT
from .units import unit,canon,QUALIFIER,QUALIFIED_ROLE,divided

TERMS=re.compile(r"^(?:(?:핵심)?주제어|키워드|주요어|핵심어|keywords?)")
CONTENTS=re.compile(r"^(?:[ivx]{1,6}|[1-9])\s*[.)]\s*",re.I)
GRANT=re.compile(r"(?:연구비|연구과제|지원을받|지원하에|지원사업|연구기금|과제로|수행되|기반하여작성|본논문은)")
TAG=re.compile(r"^(?:(?:(?:주|공동|제\s*\d+|교신|참여)\s*저자)|(?:corresponding\s+author))\s*[,|:：]?\s*",re.I)
SUFFIX=re.compile(r"\s*[(（](?:주|공동|제\s*\d+|교신|참여)\s*저자[)）]\s*$")
def linked(value,prior,stream):
    k=letters(value)
    s=canon(re.sub(r"[\x00-\x08\x0e-\x1f\ufffd]"," ",value)).strip(" ,*$†‡^{}")
    clean=SUFFIX.sub("",TAG.sub("",s))
    shorter=unit(clean)
    if not shorter:return
    name,post=shorter
    candidates={letters(name),letters(clean)}
    others=[v for v in prior if v!=value and letters(v)in candidates and not(
        re.search(r"[\x00$^{}]",v) or TAG.match(v)or SUFFIX.search(v))]
    if not others:return
    if not (TAG.match(s)or SUFFIX.search(s)or re.search(r"[\x00$^{}]",value)):return
    for line in stream:
        if k in line.key and len(line.proof)>=2:
            return dict(role="labelled_duplicate",rows=[line.evidence()],original=value,
                        unit=name,post=post,retained=others[0])

def divided_post(doc,value):
    """Locate an organization followed by the complete printed position.
    Only a word already cut in half can be moved out of the organization.
    The removed fragment must begin a recognized position in the same row.
    """
    prior=re.fullmatch(r"(.{3,52}?)\s+("+QUALIFIER+r")",canon(value))
    if not prior or not re.fullmatch(r"[\w가-힣()·ㆍ -]+",prior[1]):return
    office=unit(prior[1])
    if not office or office[1]or letters(office[0])!=letters(prior[1]):return
    org=office[0];target=letters(org)
    hits=[]
    for no in (1,2):
        if str(no)not in doc["pages"]:continue
        page=page_view(doc,no)
        if page.rotation:continue
        for row in page.lines:
            if letters(value)not in row.key or len(row.proof)<2 or row.head>=2:continue
            start=row.key.find(target)
            before=row.key[:start];after=row.key[start+len(target):]
            post=re.match(QUALIFIED_ROLE,after)
            if not post or not divided(value,org,post[0]):continue
            if before and not (re.fullmatch(r"\d{1,2}",before)
                               or before.endswith("저자")and len(before)<30):continue
            # Position can be followed by contact information or the end of the credit.
            if after[post.end():] and not ("@"in row.raw or "저자"in row.raw or
                                        re.search("이메일|e-?mail",row.raw,re.I)):continue
            hits.append(dict(row=row.evidence(),post=post[0]))
    if len(hits)==1:return dict(variant=value,printed=org,hits=hits)

def rival_readings(doc,base):
    """Reconcile two readings of the *same* space on the page. Two different
    institutions with similar spellings must survive as separate entities."""
    original=base.get("affiliations") or []
    authors=base.get("authors")or[]
    if not all(isinstance(x,str)for x in original) or not authors:return {}
    pairs={letters(v):v for v in original+[a.get("affiliation")for a in authors]if isinstance(v,str)}
    variants=[v for old in pairs.values()if (v:=divided_post(doc,old))]
    keys=[k for k in pairs if 4<=len(k)<=44 and re.fullmatch(r"[가-힣]+",k)]
    rivals={(x,y)for x in keys for y in keys if x!=y and len(x)==len(y)
            and sum(a!=b for a,b in zip(x,y))==1}
    if not variants and not rivals:return {}
    page=page_view(doc,1)
    if page.rotation:return {}
    actual=[letters(r['text'])for pg in doc['pages'].values()for r in pg['rows']] if rivals else []
    corrections={letters(obj["variant"]):obj["printed"]for obj in variants}
    evidence=variants[:]
    for old,new in sorted(rivals):
        if any(old in r for r in actual) or not unit(pairs[new]):continue
        hits=[]
        for row in page.lines:
            if new not in row.key or len(row.proof)<2:continue
            for uid in sorted({p["uid"] for p in row.proof.values()}):
                block=page.blocks[uid]
                if overlap(row.original["core"],block["box"])<0.45:continue
                left={ch for ch,t in block["votes"]if old in letters(t)}
                right={ch for ch,t in block["votes"]if new in letters(t)}
                if left and not left & right and len(right)>=2:
                    hits.append(dict(row=row.evidence(),unit=uid,variant=sorted(left),agreement=sorted(right)))
        if not hits:continue
        if old in corrections:return {}
        corrections[old]=pairs[new]
        evidence.append(dict(variant=pairs[old],printed=pairs[new],hits=hits))
    if not corrections:return {}
    replacement=list(dict.fromkeys(corrections.get(letters(s),s)for s in original))
    people=deepcopy(authors)
    for item in people:
        k=letters(item.get("affiliation"))
        if k in corrections:
            item["affiliation"]=corrections[k]
            if not isinstance(item.get('evidence'),dict):item['evidence']={}
            item['evidence']['printed_office']=next(x['hits'][0]['row']['id']for x in evidence if letters(x['variant'])==k)
    reason="divided_position"if variants else "one_office_two_readings"
    proof=dict(page=evidence[0]["hits"][0]["row"]["page"],boundary="same_location",variants=evidence,
               rows=[hit["row"]for obj in evidence for hit in obj["hits"]])
    return {f:dict(before=base[f],after=v,reason=reason,switch="workplace_partition",evidence=proof)
            for f,v in (("affiliations",replacement),("authors",people))if v and v!=base[f]}

def in_text_block(value,page,base):
    """An entire discarded string belongs to a different, independently
    delimited block. Only remove it if no workplace line also prints it."""
    key=letters(value)
    if len(key)<6:return
    summaries=[letters((base.get(f)or{}).get("value"))for f in ("abstract","abstract_en")
              if (base.get(f)or{}).get("page")==page.number]
    summary=next((s for s in summaries if len(s)>=90 and key in s),None)
    alternate=None
    # A dissenting OCR member can itself supply a spurious workplace. Require
    # both ends of that occurrence in the physical paragraph and in the same
    # OCR unit; never use edit distance alone to discard a workplace.
    if not summary and len(key)>=14 and not unit(value):
        for text in summaries:
            pos=text.find(key[:6])
            if pos<0 or text.count(key[:6])!=1:continue
            choices=[text[pos:pos+n]for n in range(len(key)-1,len(key)+2)
                     if text[pos:pos+n].endswith(key[-2:]) and short_delta(key,text[pos:pos+n])]
            if len(choices)!=1:continue
            for uid,group in page.blocks.items():
                votes={ch:letters(t)for ch,t in group['votes']}
                variant=sorted(ch for ch,t in votes.items()if key in t)
                correct=sorted(ch for ch,t in votes.items()if choices[0] in t)
                if not variant or len(correct)<2 or set(variant)&set(correct):continue
                alternate=dict(original=key,printed=choices[0],unit=uid,variant=variant,channels=correct)
                summary=text;key=choices[0];break
            if alternate:break
    prefix=TERMS.match(key)
    items=[letters(t)for f in ("keywords","keywords_en")for t in base.get(f)or[] if isinstance(t,str)]
    group=key[prefix.end():] if prefix else key
    terms=bool(group and group in "".join(items) and (prefix or sum(bool(t) and t in group for t in items)>=2))
    prose=not unit(value) or re.search(r"(?:이|본)(?:연구|논문)|에서[는의]|에있는",key)
    if not terms and not (summary and len(key)>=7 and prose):return
    seq=bands(page)
    for i,first in enumerate(seq):
        if not first.supported or first.margin:continue
        if terms and TERMS.match(first.key):
            portion=[]
            for b in seq[i:i+4]:
                if not b.supported or b.margin or portion and b.y-portion[-1].y>2.5*first.pt:break
                portion.append(b)
                if key in "".join(x.key for x in portion):
                    return dict(role="terms",original=value,rows=[r.evidence()for z in portion for r in z.rows])
        if not summary or not prose or len(first.key)<12 or first.key not in summary:continue
        portion=[]
        for b in seq[i:i+5]:
            if (not b.supported or b.margin or any(r.head>=2 for r in b.rows)
                or portion and (b.y-portion[-1].y>2.5*first.pt or abs(b.pt-first.pt)>0.12*first.pt)):break
            portion.append(b)
            joined="".join(x.key for x in portion)
            if joined not in summary:break
            if key in joined and len(joined)>=max(len(key)+4,16):
                rows=[r for q in portion for r in q.rows]
                if any(key in r.key and r not in rows for r in page.lines):break
                if alternate and not any(v['uid']==alternate["unit"] for r in rows for v in r.proof.values()):break
                return dict(role="abstract",original=value,alternate=alternate,rows=[r.evidence()for r in rows])

def claim(value,prior,terms,page,base):
    key=letters(value)
    if not key:return
    seq=page.lines
    text_owner=in_text_block(value,page,base)
    if text_owner:return text_owner
    if len(key)>=6 and (TERMS.match(key) or key in terms):
        for i,line in enumerate(seq):
            if not TERMS.match(line.key) or len(line.proof)<2:continue
            collected=[line]
            for x in seq[i+1:i+5]:
                if (x.y-collected[-1].y>2.55*line.pt or x.margin>=2 or x.head>=2
                    or len(x.proof)<2 or x.pt>1.28*line.pt or "@"in x.raw):break
                collected.append(x)
            text="".join(r.key for r in collected)
            if key in text and (TERMS.match(key) or key in terms and not UNIT.search(value)):
                return dict(role="terms",original=value,rows=[r.evidence()for r in collected])
    if len(key)>=7 and CONTENTS.match(canon(value)):
        labels=[r for r in seq if r.key in ("목차","차례","contents")]
        for row in seq:
            if len(row.proof)<2 or not CONTENTS.match(canon(row.raw)):continue
            if key in row.key and any(0<row.y-t.y<page.height*0.45 for t in labels):
                return dict(role="contents",original=value,rows=[r.evidence()for r in labels+[row]])
    if len(key)>8 and GRANT.search(key):
        for i,row in enumerate(seq):
            if row.y<page.height*0.5 or len(row.proof)<2:continue
            tail=seq[i:i+2]
            if any(len(x.proof)<2 or x.margin<1 for x in tail):
                tail=tail[:1]
            if key in "".join(x.key for x in tail) and (row.margin>=2 or row.raw.startswith(("*","※","†"))):
                return dict(role="funding",original=value,rows=[r.evidence()for r in tail])
    if re.search(r"[\x00$^{}]|저자",value):return linked(value,prior,seq)

def separate(doc,base):
    prior=base.get("affiliations")or[]
    if len(prior)<2 or not all(isinstance(x,str)for x in prior):return
    page=page_view(doc,1)
    if page.rotation:return
    protected={letters(a.get("affiliation"))for a in base.get("authors")or[] if a.get("affiliation")}
    terms=letters("".join(str(t)for f in ("keywords","keywords_en")for t in base.get(f)or[]))
    keep=[];claimed=[]
    for val in prior:
        owner=claim(val,prior,terms,page,base)
        if not owner or letters(val)in protected and not owner.get("retained"):keep.append(val)
        else:claimed.append(owner)
    if not keep or not claimed:return
    confirmed=[]
    for item in keep:
        key=letters(item)
        if not unit(item)or len(key)<3:continue
        for r in page.lines:
            if (key in r.key and len(r.proof)>=2 and not TERMS.match(r.key)
                and not GRANT.search(r.key)and not CONTENTS.match(canon(r.raw))
                and all(r.id not in {row["id"]for row in ev["rows"]} for ev in claimed if ev["role"]!="labelled_duplicate")):
                confirmed.append(r.evidence());break
    if not confirmed:return
    proof=dict(page=1,boundary="workplace_partition",claims=claimed,
        rows=[z for change in claimed for z in change["rows"]],retained=confirmed)
    return dict(before=prior,after=keep,evidence=proof,switch="workplace_partition",reason="separate_nonunits")

# Partition only a printed contributor row. Stop if a second institution
# could be hidden inside the remaining text. Preserve the removed text and
# its page-level observations in the audit.
POSITION=re.compile(r"(?<!\S)(?:(?:명예|객원|전임|겸임|조|부|정|특임|초빙|산학협력중점(?:조|부)?)?교수|(?:시간|전임)?강사)(?=[\s,，(/]|$)")

def valid_tail(t,rows):
    # A second job, location, or ambiguous trailing name is protected.
    if re.search(r"[*·•]|\b및\b|대학|학교|센터|연구소|산업|재단|연대|기관",t):return False
    if re.fullmatch(r"\(?\s*(?:제\d+|교신|공동|주)(?:저자?|자)[)\x00 ]*",t):return True
    if re.match(r"^/\s*교신저자|^[\d -]{7,}$",t):return True
    if re.fullmatch(r"(?:[가-힣]+(?:시|구|로)\s*){1,4}[\w -]*\d+(?:-\d+)?",t):return True
    if any(r.raw.endswith("위원장") and letters(t)[:6] in r.key for r in rows) and "위원회 "not in t:return True
    return all(re.fullmatch(r"(?:[가-힣]{0,6}(?:박사|변호사)|목사|시인)(?:\([A-Za-z. ]+)?",v.strip())
               for v in t.strip(" /").split(","))
def workplaces(doc,base):
    prior=base.get("affiliations")or[]
    if not all(isinstance(x,str)for x in prior):return {}
    if not any(POSITION.search(v)or v.endswith("중점")for v in prior):return {}
    pg=page_view(doc,1)
    if pg.rotation:return {}
    changes={}
    proof=[]
    for val in prior:
        s=TAG.sub("",canon(val).lstrip("+ :," )).strip(" :,")
        match=POSITION.search(s)
        if not match and s.endswith("중점"):
            completions={m[0]for r in pg.lines if len(r.proof)>=2 and letters(s) in r.key
                         for m in POSITION.finditer(canon(r.raw)) if m[0].startswith(s.split()[-1])}
            if len(completions)==1:
                s=s.rsplit(" ",1)[0]+" "+next(iter(completions))
                match=POSITION.search(s)
        if not match:continue
        left=s[:match.start()].strip(" ,:·")
        rest=s[match.end():].strip(" ,:")
        dept=re.fullmatch(r"\(([^()]+(?:학과|학부|전공))\)",rest)
        if not left and rest:
            org=rest
        elif left and (dept or not UNIT.search(rest)):
            org=left
        else:continue
        office=unit(org)
        if not office or office[1]or letters(org)!=letters(office[0]):continue
        if not re.fullmatch(r"[\w가-힣()·ㆍ .-]+",org)or re.search(r"\d{3,}|저자|교수|강사",org):continue
        if not left:prefix=match[0]+" "+org
        else:prefix=org+" "+match[0]
        supported=[r for r in pg.lines if len(r.proof)>=2 and letters(prefix)in r.key and
                   (r.margin or "@" in r.raw or r.raw.strip().startswith(("*","†")))]
        if not supported:continue
        if left and rest:
            if dept and unit(org+rest) and any(letters(prefix+rest)in r.key for r in supported):
                org+=rest
            elif not valid_tail(rest,supported):
                continue
        changes[val]=org
        proof.append(dict(source=val,office=org,rows=[r.evidence()for r in supported]))
    if not changes:return {}
    updated=list(dict.fromkeys(changes.get(s,s)for s in prior))
    ev=dict(page=1,roles=proof,boundary="workplace_partition")
    if updated==prior:return {}
    result={"affiliations":dict(before=prior,after=updated,evidence=ev,switch="workplace_partition",reason="printed_workplace_role")}
    authors=base.get("authors")or[]
    names=[dict(a,affiliation=changes[a["affiliation"]])if a.get("affiliation")in changes else a for a in authors]
    if authors!=names:
        result["authors"]=dict(before=authors,after=names,evidence=ev,switch="workplace_partition",reason="printed_workplace_role")
    return result
