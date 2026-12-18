"""Find missing printed lines between two contiguous spans in an already-read paragraph."""
import re
from copy import deepcopy

from .paragraphs import bands, compact
from .regions import JUNK, UNREADABLE, language, letters, page_view

CAPTION = re.compile(r"(?i)^\W{0,5}(?:key[ -]*words?|summary|abstract|키워드|주제어|주요어|요약|초록)\s*(?:$|[:：】\]])")

def body(b):
    return (len(b.rows)==1 and b.supported and not b.margin
        and not b.rows[0].head and not b.rows[0].label and len(b.key)>=14
        and not CAPTION.match(b.text) and not JUNK.search(b.text)
        and not UNREADABLE.search(b.text) and not b.text.startswith(("*","†","‡","※")))

def continues(left,right):
    r,s=left.rows[0],right.rows[0]
    if not (0.96<=s.pt/r.pt<=1.04 and abs(r.x-s.x)<2.4*r.pt):return False
    if r.page==s.page:
        return 0.85*r.pt< s.y-r.y<2.05*r.pt
    return (s.page==r.page+1 and r.y>0.61*left.page.height and s.y<0.28*right.page.height
        and r.original["font"]==s.original["font"])

def spans(doc):
    """One bad line is a hard break. Only page furniture is skipped at a page turn."""
    chain=[]
    for n in sorted(map(int,doc["pages"])):
        page=page_view(doc,n)
        if page.rotation:
            chain=[]
            continue
        for line in bands(page):
            if (line.margin or line.y<0.11*page.height and (line.key.isdigit() or re.search(r"\d",line.text))) and (
                line.y>0.72*page.height or line.y<0.15*page.height):
                continue
            if not body(line):
                chain=[]
                continue
            if chain and not continues(chain[-1],line):
                chain=[]
            chain.append(line)
            if len(chain)>6:chain.pop(0)
            if len(chain)>=3:yield tuple(chain)

def gap_candidates(doc,summary):
    """Both edges must be unique already present anchors. No change to the existing glyphs."""
    text=letters(summary)
    for window in spans(doc):
        tail=window[-1]
        if tail.key not in text:continue
        if window[-2].key in text:continue
        for i in range(len(window)-3,-1,-1):
            left=window[i]
            if left.key not in text:continue
            key=left.key+tail.key
            if text.count(key)!=1:break
            between=window[i+1:-1]
            if not any(c.page.number==tail.page.number for c in between):break
            if any(b.key in text or language(b.text)!=language(tail.text)for b in between):break
            if any(len(b.rows[0].proof)<2 for b in window[i:]):break
            if len(left.key)+len(tail.key)<53:break
            if language(left.text)!=language(tail.text) or not language(left.text):break
            if left.text.endswith("-") or any(b.text.endswith("-")for b in between):break
            if not all(len(set(b.rows[0].proof)&set(tail.rows[0].proof))>=2 for b in between):break
            yield text.index(key)+len(left.key),left,between,tail
            break

def restore(doc,base):
    fixes={}
    for f in ("abstract","abstract_en"):
        old=base.get(f)or{}
        summary=old.get("value")or""
        if len(summary)<150:continue
        candidates=list(gap_candidates(doc,summary))
        if not candidates or len(candidates)>5:continue
        if len({hit[0]for hit in candidates})!=len(candidates):continue
        expected=letters(summary)
        output=summary
        edges=[];rows=[]
        for offset,left,seq,right in sorted(candidates,key=lambda u:-u[0]):
            lo,hi=0,len(summary)
            while lo<hi:
                mid=(lo+hi)//2
                if len(letters(summary[:mid]))<offset:lo=mid+1
                else:hi=mid
            if not letters(summary[:lo]).endswith(left.key):break
            while lo<len(summary)and not summary[lo].isspace() and not summary[lo].isalnum():
                if summary[lo]not in ".,!?;:’”)]":break
                lo+=1
            if not letters(summary[lo:]).startswith(right.key):break
            if not output[lo:lo+1].isspace() and not re.search("[가-힣]",right.text):break
            new=compact(" ".join(v.text for v in seq))
            out=output[:lo].rstrip()+" "+new+" "+output[lo:].lstrip()
            intended=expected[:offset]+letters(new)+expected[offset:]
            if letters(out)!=intended:break
            before,after=left.rows[0],right.rows[0]
            edges.append(dict(left=before.evidence(),right=after.evidence(),
                              offset=lo,pages=[before.page,after.page]))
            rows.extend(r.evidence()for b in seq for r in b.rows)
            expected,output=intended,out
        else:
            value=deepcopy(old)
            value["value"]=output
            ordered=sorted(rows,key=lambda v:(v["page"],v["y"]))
            value.setdefault("evidence",{})["insertions"]=[
                dict(id=v["id"],box=v["box"],page=v["page"])for v in ordered]
            fixes[f]=dict(before=old,after=value,switch="paragraph_gap",reason="two_sided_gap",
                         evidence=dict(page=ordered[0]["page"],boundary="anchored_gap",rows=ordered,edges=edges[::-1]))
    return fixes
