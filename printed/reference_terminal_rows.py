"""Page and channel evidence for references ending in the publication date."""
import re
from collections import Counter
from printed.reference_pages import plain,key
from printed.reference_sequence import _fold
from printed import reference_date_rows as sh

HEAD=re.compile(r'''^(?:[●■∙•*]\s*)?(?=[가-힣一-龥])[^0-9()\[\]「『“”」』\uf000\U000f0854\U000f0855]{1,74}[,，.]\s*''')
YEAR=re.compile(r'''(?:[,.，]\s*|\s+|\()((?:18|19|20)\d\d)([.]\s*[01]?\d(?:[.]\s*\d{1,2})?)?[.]?\s*(\)?)\s*[.,。]?$''')
_DENY=re.compile(r'''(?i)(?:접수일|투고일|수정일|수정원고|게재확정|게재\s*결정일|https?://|www\.|doi\.org|@\w|\.?\b(?:revision received|accepted|received)\b|[\ufffd])''')

def _vote(f,n,c,j,rows):
    part=key(''.join(row['text']for row in rows))
    if not part or f.locate(n,part)!=(c,j,j+len(rows)-1,0,0):return {}
    return f.ocr(n,part)

def _letter_breaks(f,text,n,m,rows):
    """Record an attested reading when OCR preserves the continuous word."""
    notes=[]
    for u,v in zip(rows,rows[1:]):
        a=re.search(r"([가-힣一-龥]{1,14})$",u['text'])
        b=re.match(r"([가-힣一-龥]{1,14})",v['text'])
        if not (a and b):continue
        left,right=a[0],b[0];old=left+" "+right
        if text.count(old)!=1:continue
        target=left+right;votes={};spaced=set()
        for page in dict.fromkeys([n,m]):
            for ch,words in f.words(page).items():
                for uid,reading in words:
                    if target in reading:votes[ch]=[page,uid]
                    if old in reading:spaced.add(ch)
        if n!=m and not votes and not spaced and len(target)>2 and min(len(left),len(right))==1:
            same=[j for j,value in f.spelling().items()if target in value]
            if same and not any(old in value for value in f.spelling().values()):
                votes['same_article']=[same[0],target]
        if len(votes)>=2 or (votes and not spaced and len(target)>2 and min(len(left),len(right))==1):
            text=text.replace(old,target)
            notes.append(dict(from_lines=old,reading=target,channels=votes,spaced=sorted(spaced)))
    return text,notes

def _scan(f,head,last,initial=HEAD):
    start,b,z,label=head;marker=f.at(start)["columns"][b][z]
    witnesses=[]
    for n in range(start,last+1):
        pg=f.at(n)
        for c,col in enumerate(pg["columns"]):
            for i,r in enumerate(col):
                if (n,c,i)<=head[:3]:continue
                if sh._STOP.fullmatch(key(r["text"])):return witnesses
                text=plain(r['text'])
                if not initial.match(text):continue
                s=r["size"];x=r['box'][0]
                if (not 5.5<s<15 or not .076*pg['height']<r['baseline']<.94*pg['height']
                    or i and 0<r["baseline"]-col[i-1]["baseline"]<2.3*s and
                    abs(col[i-1]['size']-s)<.9 and .56*s<x-col[i-1]["box"][0]<6.3*s and
                    not re.match(r"[ⅠⅡⅢⅣⅤ0-9]+[.]",col[i-1]['text'])):continue
                band,edge=sh._remainder(col,i,pg['height'])
                if not band or len(band)>7:continue
                neighbors=sh._neighbours(col,i,len(band),s)
                if not neighbors:continue
                tail=[];m=n
                if edge and not YEAR.search(plain(' '.join(row["text"]for row in band))):
                    if boundary:=sh._leaf(f,n,c,band):
                        m,h,j,tail,other=boundary
                        if m>last or len(tail)>5 or HEAD.match(plain(tail[0]['text'])):continue
                full=plain(" ".join(v['text']for v in band+tail))
                year=YEAR.search(full)
                if not year or year.start()<8 or _DENY.search(full):continue
                if (year[2]and (int(year[2].split('.')[1])not in range(1,13)or
                    year[2].count(".")==2 and not 0<int(year[2].split('.')[2])<32)):continue
                if len(YEAR.findall(full))!=1:continue
                votes=_vote(f,n,c,i,band)
                if len(votes)<2:continue
                packet=dict(page=n,column=c,at=i,left_peers=neighbors,neighbor=col[min(neighbors,key=lambda j:abs(j-i))],
                        heading_section=dict(page=start,column=b,at=z,row=marker),
                        mode="year_final",year=year[1],heading=text.split(",")[0].strip())
                if tail:
                    proof=_vote(f,m,h,j,tail)
                    if len(proof)<2:continue
                    packet.update(first_page=n,last_page=m,next_at=j,next_column=h,first=band,tail=tail,ocr_first=votes,
                                  ocr_tail=proof,style="column"if m==n else"page",right_peer=other)
                else:packet.update(rows=band,ocr=votes)
                full,folds=_fold(f,n,m,band,tail)
                full,folds_extra=_letter_breaks(f,full,n,m,band+tail)
                if folds or folds_extra:packet["line_folds"]=folds+folds_extra
                packet["full_text"]=full
                witnesses.append(packet)
    return witnesses

def _read(f,scope,initial=HEAD):
    rows=_scan(f,*scope,initial)
    freq=Counter(key(r["full_text"])for r in rows)
    keep=[]
    for r in rows:
        if freq[key(r["full_text"])]!=1:continue
        band=r.get("rows")or r["first"]
        other=[]
        for p in rows:
            if r is p or abs(r["page"]-p["page"])>1:continue
            b=p.get("rows")or p["first"]
            if abs(b[0]["size"]-band[0]["size"])>.9:continue
            if r["page"]==p["page"]and r["column"]==p["column"]and abs(b[0]["box"][0]-band[0]["box"][0])>5:continue
            other.append((p["page"],p["column"],p["at"]))
        if len(other)<1:
            if len(r["left_peers"])<4 or len(band)<2:continue
            peer=f.at(r["page"])["columns"][r["column"]]
            corroborating=[j for j in r["left_peers"] if initial.match(plain(peer[j]["text"]))
                  and re.search(r"(?:19|20)\d{2}",plain(" ".join(v["text"]for v in peer[j:j+3])))]
            if len(corroborating)<3:continue
            other=[(r["page"],r["column"],j)for j in corroborating]
            r["neighboring_date_lines"]=corroborating
        r["aligned_publications"]=other[:5]
        keep.append(r)
    return keep

def entries(f,rows):
    if not getattr(f,"read_units",None) or not rows:return []
    scope=sh.section(f,rows)
    if not scope:return []
    if not hasattr(f,'last_year_evidence'):f.last_year_evidence={}
    if scope not in f.last_year_evidence:f.last_year_evidence[scope]=_read(f,scope)
    return f.last_year_evidence[scope]

