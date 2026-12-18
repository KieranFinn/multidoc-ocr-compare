
"""Read the printed serial name and page span next to the issue statement.
No source is consulted outside the current article. Positions in an imprint
and the page numbers of the file are separate, auditable observations.
"""
import re
from collections import defaultdict

from .regions import letters,page_view,flatten,index_document
from .anchors import support

YEAR=re.compile(r"\b(?:19|20)\d\d(?:\b|년)")
NUMBER=re.compile(r"(?i)(?:\bvol(?:ume)?\s*\.?\s*\d+\s*[,·]?\s*(?:no|number)\.?\s*\d+|(?:제\s*)?\d+\s*권\s*(?:제\s*)?\d+\s*호)")
SPAN=re.compile(r"(?i)\bpp?\.?\s*(\d{1,5})\s*[-~–－]\s*(\d{1,5})(?!\d)")
IDENTIFIER=re.compile(r"(?i)(?:\s+(?:[pe][ -]?)?ISSN\s*[:：]?\s*\d{4}\s*[-–]\s*\d{3}[\dX]|\s+(?:https?://(?:dx\.)?doi.org/|(?:doi\s*:?\s*)?10\.\d{4,9}/))")
RUNNING=re.compile(r"^\s*(?:\d{1,4}[\s,|]+)?[「『《]?\s*([가-힣][가-힣 ·]{1,32}?)\s*[」』》]?\s*[|∣]?\s*(?:제\s*)?\d+\s*(?:권|호)")
ATOM=re.compile("[가-힣][가-힣 ·ㆍ]{1,38}")
ENGLISH=re.compile(r"(?:the )?(?:[\w'-]+ +){0,6}journal\b|\b(?:review|studies)\s+of\b",re.I)
CHANNEL="printed_serial"

def number_line(s):
    return re.match(r"\s*(19|20)\d\d\s*[,.(]?\s*Vol\.?\s*\d+",s,re.I)

def present(meta,f):
    return ((meta.get(f)or{}).get("value"))

def primary_headers(doc):
    hits=defaultdict(list)
    for i in sorted(map(int,doc["pages"])):
        if i==1:continue
        p=page_view(doc,i)
        if p.rotation:continue
        for block in p.blocks.values():
            if block["kind"]!="Page-header" or block["box"][1]>p.height*0.19:continue
            confirmed=defaultdict(dict)
            for ch,t in block["votes"]:
                found=RUNNING.match(t)
                if not found:continue
                label=flatten(found[1])
                confirmed[letters(label)][ch]=(label,t[:130])
            for k,voices in confirmed.items():
                if len(voices)<2 or len(k)<3:continue
                hits[k].append(dict(page=i,uid=block["uid"],box=block["box"],
                               channels=voices,value=next(iter(voices.values()))[0]))
    return hits

def imprints(front):
    for r in front.lines:
        if r.y>0.27*front.height:break
        if len(r.proof)<2 or len(r.raw)>145:continue
        if NUMBER.search(r.raw)and YEAR.search(r.raw):yield r

def caption_votes(page,row,label):
    votes=support(page,row,label)
    if len(votes)>=2 or not IDENTIFIER.search(row.raw):return votes
    # The PDF may draw a single line while the ISSN or DOI occupies
    # a different OCR box to the right. Check the left member itself.
    for uid,b in page.blocks.items():
        if b["kind"]!="Page-header":continue
        x,y,_,bottom=b["box"]
        if abs(row.x-x)>row.pt or not y-row.pt*0.5<=row.y<=bottom+row.pt*0.5:continue
        for ch,s in b["votes"]:
            if letters(s).startswith(letters(label)):votes.setdefault(ch,uid)
    return votes

def scanned_headers(page,key):
    """A scan may lack a text layer. Keep the OCR channels separate
    until each has identified the name, identifier and issue together.
    """
    if page.lines or "issn" not in key:return
    for uid,b in page.blocks.items():
        if b["kind"]!="Page-header" or b["box"][1]>page.height*0.22:continue
        labels=defaultdict(dict)
        for ch,s in b["votes"]:
            m=IDENTIFIER.search(s)
            if not m or "issn"not in m[0].lower()or letters(s[:m.end()])!=key:continue
            label=flatten(s[:m.start()])
            tail=s[m.end():]
            if not ATOM.fullmatch(label)or not (NUMBER.search(tail)and YEAR.search(tail)):continue
            labels[label][ch]=s[:240]
        for name,voices in labels.items():
            if len(voices)<2:continue
            yield dict(role="scanned_imprint",field="journal",value=name,page=page.number,
                channels=voices,row=dict(box=b["box"],uid=uid,page=page.number))


def margin_titles(doc,meta):
    """Facing leaves can repeat the native and translated journal on
    alternating sides of the folio. Require both languages, placement
    at the page edge, and the folio at its measured offset.
    """
    en=present(meta,"journal_en") or ""
    if not ENGLISH.search(en) or "2"not in doc["pages"]:return
    span=re.fullmatch(r"(\d+)\s*[-~–]\s*(\d+)",str(present(meta,"pages")or""))
    if not span:return
    first=int(span[1])
    native=defaultdict(list);other=[]
    for i in sorted(map(int,doc["pages"])):
        page=page_view(doc,i)
        if page.rotation:continue
        number=first+i-1
        for uid,b in page.blocks.items():
            if b["kind"] not in ("Page-footer","Page-number","Footnote")or b["box"][1]<0.83*page.height:continue
            names=defaultdict(dict)
            for ch,s in b["votes"]:
                word=flatten(s)
                pure=re.sub(r"^\d+\s*|\s*\d+$","",word)
                if letters(pure)==letters(en):
                    names[en][ch]=uid;continue
                m=re.fullmatch(r"(\d{1,5})\s*([가-힣][가-힣 ·]{3,26})|([가-힣][가-힣 ·]{3,26})\s*(\d{1,5})",word)
                if not m or int(m[1]or m[4])!=number:continue
                value=(m[2]or m[3]).strip()
                if value.endswith(("학보","논총","학회지","학술지","연구","논문집")):names[value][ch]=uid
            for val,channels in names.items():
                if len(channels)<2:continue
                row=dict(uid=uid,box=b["box"],page=i,channels=channels,value=val)
                if val==en:other.append(row)
                else:native[val].append(row)
        if page.lines and not any(v["page"]==i for v in other):
            r=page.lines[-1]
            if r.y>=.86*page.height and r.key in (letters(en)+str(number),str(number)+letters(en)):
                other.append(r.evidence())
    if not any(r["page"]<=2 for r in other):return
    for label,hits in native.items():
        leaf=hits[0]["page"]
        if leaf>2 or not any(r["page"]==3-leaf for r in other):continue
        if any((r["page"]-leaf)%2 for r in hits)or any((r["page"]-leaf)%2==0 for r in other):continue
        # Further leaves sometimes merge the folio with another OCR box.
        # Confirm the same number/name relation in the PDF itself.
        more=[]
        for i in sorted(map(int,doc["pages"])):
            if i<=2:continue
            pg=page_view(doc,i)
            expected=label if (i-leaf)%2==0 else en
            for r in pg.lines[-3:]:
                v=flatten(r.raw)
                if r.y<.84*pg.height:continue
                if letters(v)in (str(first+i-1)+letters(expected),letters(expected)+str(first+i-1)):
                    more.append(r.evidence())
        if len(hits)<2 and len(other)<2 and not more:continue
        yield dict(role="facing_folios",field="journal",value=label,page=leaf,channels=hits[0]["channels"],
                   row=hits[0],additional=hits+other+more)

def outside_serial(doc,meta):
    """An issue-only verso followed by author | article on the recto
    cannot validate a serial found only inside the body or bibliography.
    Return explicit evidence of abstention for that particular attribution.
    """
    issue=present(meta,"issue")
    old=present(meta,"journal")
    if (not issue or not old or present(meta,"volume") or
            not str(issue).isdigit()or "2"not in doc["pages"]):return
    span=re.fullmatch(r"(\d+)\s*[-~–]\s*\d+",str(present(meta,"pages")or""))
    if not span:return
    first=int(span[1]);side=[];paired=[]
    p=page_view(doc,1)
    if not p.lines or "doi" not in p.lines[0].key or p.lines[0].y>p.height*.21:return
    for f in ("journal","journal_en"):
        val=present(meta,f)
        if not val:continue
        if any(letters(val)in r.key for r in p.lines if r.y<p.height*.20):return
        if f=="journal_en"and (not re.fullmatch(r"u(?:[2-9]|\d{2,})_\d+",str(meta[f].get("uid")))
              or ENGLISH.search(val)):return
    for i in sorted(map(int,doc["pages"])):
        if i==1:continue
        pg=page_view(doc,i)
        if pg.rotation or not pg.lines:continue
        r=pg.lines[0]
        if r.y>pg.height*.18:continue
        num=first+i-1
        if i%2==0 and re.fullmatch(fr"\s*{num}\s+(?:제\s*)?{issue}\s*호\s*",r.value):
            side.append(r.evidence())
        if i%2==1 and re.search(fr"[|┃│].+\s+{num}\s*$",r.value):
            paired.append(r.evidence())
    if len(side)<2 or not paired:return
    return dict(role="unverified_running_head",field="journal",value=None,page=1,
                channels={},row=None,additional=dict(issue=side,article=paired,doi=p.lines[0].evidence()))

def logo_journal(page,citation):
    """A Latin acronym logo and the full name occupy a single OCR group.
    Record only a name read in full by independent OCR channels.
    """
    for uid,b in page.blocks.items():
        if b["kind"]!="Page-header" or not 0<citation.y-b["box"][1]<.12*page.height:continue
        forms=defaultdict(dict)
        for ch,s in b["votes"]:
            match=re.fullmatch(r"([A-Z]{3,8})\s+(JOURNAL OF [A-Z &]{8,72})",flatten(s))
            if not match:continue
            long=match[2].strip()
            initials="".join(w[0]for w in long.split() if w not in ("IN","OF","AND","THE","&"))
            if initials==match[1]:forms[long][ch]=s
        for long,channels in forms.items():
            if len(channels)>=2:
                yield dict(role="logo_title",field="journal_en",value=long,page=1,row=dict(uid=uid,box=b["box"]),
                           channels=channels,anchor=citation.evidence())

def parallel_headers(page,statement,local,en):
    """Two opposite columns, one headed by the native serial and date,
    the other by the translation immediately above the printed DOI.
    """
    if not local or not re.search("[가-힣]",local)or statement.x>page.width*0.46:return
    left=defaultdict(dict);right=defaultdict(dict)
    for uid,b in page.blocks.items():
        x,y,end,_=b["box"]
        if b["kind"]!="Page-header"or y>page.height*.19:continue
        for ch,t in b["votes"]:
            if end<page.width*.55:
                match=YEAR.search(t)
                if not match or not NUMBER.search(t):continue
                literal=flatten(t[:match.start()])
                if letters(literal)==letters(local)and re.fullmatch("[가-힣: ·]+",literal):
                    left[uid,literal][ch]=t[:160]
            if x>page.width*.5:
                literal=flatten(re.split(r"(?i)\s*(?:[ep]?issn\s*:?\s*\d|doi\s*[:：]|https?://doi\.org/)",t,maxsplit=1)[0])
                if literal==flatten(t) or len(literal)>90:continue
                if len(literal.split())>=4 and re.fullmatch(r"[A-Z][A-Za-z &,-]+",literal):
                    right[uid,literal][ch]=t[:180]
    for (uid,local_name),lv in left.items():
        if len(lv)<2:continue
        for (second,name),rv in right.items():
            if len(rv)<2:continue
            if abs(page.blocks[uid]["box"][1]-page.blocks[second]["box"][1])>2*statement.pt:continue
            same="".join(local.split())=="".join(local_name.split())
            for f,value,bid,channels in [("journal",local_name,uid,lv),("journal_en",name,second,rv)]:
                if (f=="journal" and (not same or local==value)) or(f=="journal_en"and en):continue
                yield dict(role="two_column_imprint",field=f,value=value,page=1,channels=channels,
                   row=dict(box=page.blocks[bid]["box"],uid=bid),anchor=statement.evidence(),
                   additional=dict(primary=lv,other=rv))

def review(doc,meta):
    doc=index_document(doc)
    p=page_view(doc,1)
    if p.rotation:return {}
    statements=list(imprints(p))
    proposals=defaultdict(list)
    def add(field,value,role,row,statement,channels,more=None,*,delimiters=False):
        same=(lambda s:re.sub(r"\s","",s))if delimiters else letters
        if not value or same(str(present(meta,field)or""))==same(str(value)):return
        if len(channels)<2:return
        ev=dict(role=role,field=field,value=value,page=row.page,channels=channels,row=row.evidence(),
                anchor=statement.evidence(),additional=more)
        proposals[field].append(ev)
    old=present(meta,"journal")or""
    en=present(meta,"journal_en")or""
    key=letters(old)
    for hit in scanned_headers(p,key):
        proposals["journal"].append(hit)
    if not statements and en:
        for hit in margin_titles(doc,meta):
            if letters(hit["value"])!=key:proposals["journal"].append(hit)
    if not statements and (excluded:=outside_serial(doc,meta)):
        proposals["journal"].append(excluded)
        if en:proposals["journal_en"].append(dict(excluded,field="journal_en"))
    if len(statements)==1:
        citation=statements[0]
        for hit in parallel_headers(p,citation,old,en):proposals[hit["field"]].append(hit)
        if not en:
            for hit in logo_journal(p,citation):proposals["journal_en"].append(hit)
        for r in p.lines:
            if r.y>citation.y+0.5*citation.pt:break
            if r==citation or citation.y-r.y>5*max(citation.pt,r.pt) or r.pt>2.65*citation.pt:continue
            label=flatten(IDENTIFIER.split(r.raw,maxsplit=1)[0])
            if len(label)<3 or len(label)>88 or label[0].isdigit()or "@"in label:continue
            k=letters(label)
            votes=caption_votes(p,r,label)
            if len(votes)<2:continue
            pair=re.fullmatch(r"([가-힣 ·․・]{3,35})\s*(?:\((Journal of [A-Za-z &,]{6,76})\))?",label,re.I)
            if pair and (pair[2]or re.search("[․・]",pair[1])):
                name=re.sub("(?<=[가-힣])[․・](?=[가-힣])","·",pair[1].strip())
                if key in (k,letters(name)):
                    add("journal",name,"script_boundary",r,citation,votes,delimiters=True)
                    if pair[2] and (not en or letters(en)==k):
                        add("journal_en",pair[2],"parenthesized_masthead",r,citation,votes)
                continue
            if ATOM.fullmatch(label):
                if key.startswith(k)and len(key)>len(k) and re.match(
                        r"(?:issn|pissn|eissn|[a-z]{2,})",key[len(k):]):
                    add("journal",label,"separate_identifier_or_language",r,citation,votes)
                elif (len(k)==len(key)>=5 and sum(i!=j for i,j in zip(key,k))==1 and
                      k.endswith(("학회지","논문지","학보","연구","학회논문집")) and
                      len(r.proof)>=2):
                    add("journal",label,"masthead_glyph",r,citation,votes)
            elif ","in label and re.fullmatch(r"[가-힣 ·]+,\s*[가-힣 ·]+",label):
                name=label.split(",")[0].strip()
                if k==key and re.search("대학교|연구원|연구소",label.split(",")[1]):
                    repeats=primary_headers(doc).get(letters(name))
                    if repeats:add("journal",name,"publisher_separated",r,citation,votes,repeats)
            elif not re.search(r"[가-힣]",label)and not re.search(r"[0-9/@]",label):
                printed=(IDENTIFIER.search(r.raw) and re.match(r"[A-Z][A-Za-z ,&]{8,60}$",label)
                         and number_line(citation.raw)and r.y<.16*p.height)
                large=(ENGLISH.search(label)and 1.4* citation.pt<r.pt<2.65*citation.pt and
                        any("issn"in z.key and z.y<r.y for z in p.lines[:6]))
                if ((printed or large)and not any(z.lang=="ko" and len(z.key)>3 and z.y<citation.y
                            and z.y>r.y-3*r.pt and not z.bad for z in p.lines)):
                    add("journal",label,"standalone_imprint",r,citation,votes)
                    if not en or letters(en)==key:add("journal_en",label,"latin_imprint",r,citation,votes)
                elif (k==key and len(k)>=9 and (not en or re.match(r"^[IVX]+\s*\.",en))
                        and (ENGLISH.search(label)or IDENTIFIER.search(r.raw))):
                    add("journal_en",label,"latin_imprint",r,citation,votes)
                elif ENGLISH.search(label)and k.startswith(letters(en))and letters(en)=="journal":
                    add("journal_en",label,"complete_parallel_title",r,citation,votes)
        m=SPAN.search(citation.raw)
        if m:
            a,b=map(int,m.groups())
            value=f"{a}-{b}"
            start=present(meta,"pages")
            if (0<a<b and b-a<1000 and start and re.fullmatch(r"\d+\s*[-~–]\s*\d+",str(start))
                    and 0.60<doc["count"]/(b-a+1)<1.42):
                channels=support(p,citation,m[0])
                add("pages",value,"printed_range",citation,citation,channels,
                    dict(file_pages=doc["count"],printed_pages=b-a+1))
    if (not statements and en and re.search("journal",en,re.I)and key):
        # Some opening leaves carry only the article title. The running
        # header prints the serial in both scripts with the same issue.
        matches=primary_headers(doc)
        for k,rows in matches.items():
            if k==key or not all(letters(en)in letters(t)for _,t in rows[0]["channels"].values()):continue
            if not all(letters(en)in letters(t)and re.search(r"(?i)\bvol\.?\s*\d+",t)
                       for _,t in rows[0]["channels"].values()):continue
            if not any(r.key.startswith(key) for r in p.lines if r.y<0.23*p.height):
                z=rows[0]
                proposals["journal"].append(dict(role="bilingual_issue",field="journal",value=z['value'],
                    page=z["page"],channels=z['channels'],row=z,additional=rows))
    changes={}
    for field,offers in proposals.items():
        if len({letters(z["value"])for z in offers})!=1:continue
        chosen=offers[0]
        if chosen["value"] is None:
            changes[field]=dict(before=meta.get(field),after=dict(value=None,uid=None,box=None,page=None,
                  confidence=dict(source=CHANNEL,level="low")),proof=chosen)
            continue
        row=chosen["row"]
        uid=row.get("uid")
        if not uid:
            ids=set(chosen["channels"].values())
            if len(ids)==1:uid=next(iter(ids))
        leaf=page_view(doc,chosen["page"])
        box=[round(x*leaf.frame[i%2]/(leaf.height if i%2 else leaf.width),2) for i,x in enumerate(row["box"])]
        result=dict(value=chosen["value"],page=chosen["page"],uid=uid,box=box,
                     confidence=dict(source=CHANNEL,level="high"if len(chosen["channels"])>=3 else"mid"))
        changes[field]=dict(before=meta.get(field),after=result,proof=chosen)
    return changes


def observed_folios(pdf):
    """Only report numbers seen on the physical leaves. Ignoring an unnumbered
    appendix is preferable to projecting folios from the size of the file.
    """
    offsets=defaultdict(dict)
    for i,pg in enumerate(pdf,1):
        if pg.rotation:continue
        height=pg.rect.height
        for x,y,right,bottom,s,*_ in pg.get_text("words"):
            if y<0.18*height:edge="head"
            elif bottom>0.82*height:edge="foot"
            else:continue
            m=re.fullmatch(r"[-–—－·]*(\d{1,5})[-–—－·]*",s)
            if not m:continue
            number=int(m[1])
            if number<i:continue
            ratio=round((y+bottom)/(2*height),2)
            positions=offsets[(number-i,edge)]
            if i not in positions or abs(ratio-0.5)>abs(positions[i]["y"]-0.5):
                positions[i]=dict(number=number,box=[round(n,2)for n in (x,y,right,bottom)],y=ratio)
    ranks=sorted(((len(v),k)for k,v in offsets.items()),reverse=True)
    if not ranks:return {}
    n,(offset,edge)=ranks[0]
    if n<max(3,len(pdf)*0.50)or (len(ranks)>1 and ranks[1][0]*2>=n):return {}
    rows=offsets[(offset,edge)]
    ys=sorted(z["y"]for z in rows.values())
    kept={i:d for i,d in rows.items()if abs(d["y"]-ys[n//2])<0.04}
    if len(kept)<max(3,len(pdf)*0.50):return {}
    start,end=min(kept),max(kept)
    return dict(first=kept[start]["number"],last=kept[end]["number"],
                first_leaf=start,last_leaf=end,observed=len(kept),edge=edge,rows=kept)


def measure(doc,meta,pdf):
    changes=review(doc,meta)
    if "pages" in changes:
        item=changes["pages"]
        data=item["proof"]["additional"]
        observed=observed_folios(pdf)
        # The full physical evidence belongs in the audit. A short version
        # travels with the range for publication in viewers and exports.
        data["folios"]=observed
        item["after"]["pagination"]=dict(
            file_pages=len(pdf),printed_pages=data["printed_pages"],
            folios={k:v for k,v in observed.items() if k!="rows"})
    return changes
