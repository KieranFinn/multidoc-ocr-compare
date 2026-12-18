"""Replace damaged characters only between unique, preserved anchors in verified runs."""
import re
from copy import deepcopy
from difflib import SequenceMatcher

from .passages import Passage,following
from .regions import letters,UNREADABLE,page_view

def projected(value):
    offsets=[]
    for i,c in enumerate(value):
        for token in letters(c):
            offsets.append(i)
    if len(offsets)!=len(letters(value)):return None
    return offsets

def unique_end(source,target,side):
    # Extend a repeated phrase until it has just one possible location.
    for n in (16,24,36,54,72):
        if n>len(target)//2:return
        anchor=target[:n]if side=="left"else target[-n:]
        pos=source.find(anchor)
        if pos<0:return
        if source.find(anchor,pos+1)<0:return pos if side=="left"else pos+n

def insert_between(old,oldpos,i,text,newpos,k,h):
    """Place a missing letter on the correct side of the retained word break.
    Both surrounding printed characters are already identical. Only one
    neighbouring character interval may change; keep other typography.
    """
    a,b=oldpos[i-1]+1,oldpos[i]
    left,right=newpos[k-1]+1,newpos[h]
    if a>b or left>newpos[k]or right<=newpos[h-1]:return
    gap=old[a:b]
    original=text[left:right]
    before=text[left:newpos[k]]
    after=text[newpos[h-1]+1:right]
    word=text[newpos[k]:newpos[h-1]+1]
    if not re.fullmatch(r"[a-zA-Z가-힣]+(?: [a-zA-Z가-힣]+)*",word):return
    if len(original)>24 or not re.fullmatch(r"[\s,.:;’'()-]*",gap+before+after):return
    if len(word)>4:
        # A missing complete phrase must be bounded by spaces, and all
        # existing punctuation must be preserved in the same order.
        if (not before.endswith(" ") or not after.endswith(" ") or not gap or
            before.strip()!=gap.strip() or after.strip()not in ("",".")):return
        return a,b,original
    if not before and after and after.strip()==gap.strip() and gap:
        return a,a,word
    if not after and before and before.strip()==gap.strip() and gap:
        return b,b,word
    if (before+after).strip()==gap.strip() and not gap.strip():
        if before and after:return a,b,original
        if gap and re.search("[A-Za-z]",word):return
        return b,b,word
    if gap==before+after:return a+len(before),a+len(before),word
    if gap.strip()=="".join((before+after).split()) and gap.strip():
        return a,b,original

def patch_for(r,old,source,doc=None):
    # Preserve spaces, styling, citations, and all characters outside the changed word.
    target=r.key
    if len(target)<85 or len(target)>3500 or target in source:return
    start=unique_end(source,target,"left");end=unique_end(source,target,"right")
    if start is not None and end is None and doc and following(doc,r)[0]:
        # An adjacent label provides an independent right stop for a short
        # Korean closing line. Never use a short phrase in running prose.
        tail=target[-5:]
        if re.fullmatch("[가-힣]{5}",tail)and source.endswith(tail)and source.count(tail)==1:
            end=len(source)
    if start is None or end is None:return
    if end<=start or abs(end-start-len(target))>min(12,0.035*len(target)):return
    before=source[start:end]
    a=0;b=0
    while a<min(len(before),len(target)) and before[a]==target[a]:a+=1
    while b<min(len(before),len(target))-a and before[-b-1]==target[-b-1]:b+=1
    if max(len(before),len(target))-a-b>1300:return
    lo=max(0,a-15);hi=max(0,b-15)
    matcher=SequenceMatcher(None,before[lo:len(before)-hi],target[lo:len(target)-hi],autojunk=False)
    diffs=[(start+lo+i,start+lo+j,lo+k,lo+h)for op,i,j,k,h in matcher.get_opcodes()if op!="equal"]
    if not 1<=len(diffs)<=7 or sum(max(j-i,h-k)for i,j,k,h in diffs)>max(3,0.014*len(target)):return
    if any(j-i>4 or h-k>(10 if i==j else 4) for i,j,k,h in diffs):return
    oldpos=projected(old);newpos=projected(r.text)
    if not oldpos or not newpos or letters(r.text)!=target:return
    result=[]
    for i,j,k,h in diffs:
        x=oldpos[i];y=oldpos[j-1]+1 if j>i else x
        new=r.text[newpos[k]:newpos[h-1]+1] if h>k else ""
        # Reject ambiguous tokens, marker deletion or automatic number changes.
        if i==j:
            insert=insert_between(old,oldpos,i,r.text,newpos,k,h)
            if not insert:return
            x,y,new=insert
        elif not re.fullmatch(r"[a-zA-Z가-힣]*",old[x:y]+new):return
        elif k==h:
            # Remove an OCR-only word and its surplus space together.
            # A transposition can also leave a false space inside a word.
            l=oldpos[i-1]+1;right=oldpos[j]
            if l>x or y>right or newpos[k-1]>=newpos[k]:return
            old_gap=old[l:x]+old[y:right]
            printed=r.text[newpos[k-1]+1:newpos[k]]
            if "".join(old_gap.split())=="".join(printed.split())and re.fullmatch(r"[\s,.:-]*",old_gap+printed):
                x,y,new=l,right,printed
        if any(q in old[max(0,x-1):y+1]for q in ("<",">","\\","$","^")):return
        if UNREADABLE.search(new):return
        result.append((x,y,new,i,j,target[k:h]))
    return result

def windows(page,source):
    """Use neighbouring rows when a longer paragraph includes another disputed part.
    Require complete PDF text in the same two OCR readings at the same location.
    """
    if page.rotation:return
    rows=page.lines
    supported=[r.key in source for r in rows]
    for i,r in enumerate(rows):
        if supported[i] or len(r.key)<12 or len(r.proof)<2 or r.bad or r.head:continue
        a=i-1 if i and supported[i-1]else i
        if i and not supported[i-1]and not rows[i-1].bad and not rows[i-1].head:continue
        stop=next((j for j in range(i+1,min(i+6,len(rows))) if supported[j]),None)
        b=stop+1 if stop is not None else i+1
        segment=rows[a:b]
        if not all(not v.bad and not v.head and len(v.proof)>=2 and abs(v.pt-r.pt)<=0.08*r.pt and
                    not UNREADABLE.search(v.value)for v in segment):continue
        if any(not (0.5*r.pt<y.y-x.y<2.5*r.pt and x.shares_column(y))
               for x,y in zip(segment,segment[1:])):continue
        key="".join(x.key for x in segment)
        if len(key)<85 or key[:16]not in source or key[-16:]not in source:continue
        shared=set.intersection(*(v.links for v in segment))
        for uid in sorted({u for ch,u,n in shared}):
            channels=sorted({ch for ch,t in page.blocks[uid]["votes"]if (ch,uid)in
                {(c,u)for c,u,j in shared} and key in letters(t)})
            if len(channels)>=2:
                yield Passage(page,tuple(segment),((uid,channels),),a,b)
                break

def align(base,units,skip,doc=None):
    result={}
    for field in ("abstract","abstract_en"):
        if field in skip:continue
        item=base.get(field)or{}
        original=item.get("value") or ""
        if len(original)<140 or len(original)>16000:continue
        source=letters(original)
        plans=[];witnesses=[]
        for r in units:
            if r.page.number!=item.get("page"):continue
            if r.key[:16] not in source:continue
            fixes=patch_for(r,original,source,doc)
            if fixes:
                plans.extend(fixes)
                witnesses.append(r)
        if doc is not None and str(item.get("page"))in doc["pages"]:
            for r in windows(page_view(doc,item["page"]),source):
                fixes=patch_for(r,original,source,doc)
                if fixes and not any(x in plans for x in fixes):
                    plans.extend(fixes)
                    witnesses.append(r)
        if not plans or len(plans)>12:continue
        plans.sort(reverse=True)
        if any(earlier[1]>=later[0] for later,earlier in zip(plans,plans[1:])):continue
        corrected=original;expected=source
        for x,y,new,i,j,norm in plans:
            corrected=corrected[:x]+new+corrected[y:]
            expected=expected[:i]+norm+expected[j:]
        if not (expected!=source and letters(corrected)==expected and all(v.key in expected for v in witnesses)):continue
        rows=[r for unit in witnesses for r in unit.rows]
        after=deepcopy(item)
        after["value"]=corrected
        after.setdefault("evidence",{})["glyph_rows"]=[r.id for r in rows]
        ev=dict(page=rows[0].page,boundary="concordant_paragraph",rows=[r.evidence()for r in rows],
            witnesses=[dict(page=s.page.number,uid=u,channels=c)for s in witnesses for u,c in s.members],
            substitutions=[dict(start=x,end=y,was=original[x:y],now=new) for x,y,new,*_ in reversed(plans)])
        result[field]=dict(before=item,after=after,evidence=ev,reason="printed_glyphs",switch="paragraph_letters")
    return result
