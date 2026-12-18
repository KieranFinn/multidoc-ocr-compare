"""Independent, explicitly marked fields at the edges of a summary."""
from .regions import page_view,letters,UNREADABLE,UNIT
from .terms import LABEL,END
from collections import Counter
from difflib import SequenceMatcher
import re

KEY="printed_term_label"
TITLE="separated_title"
CREDIT="citation_heading"
PLACE="byline_address"
FEATURES=(KEY,TITLE,CREDIT,PLACE)

def edit(before,after,what,why,proof):
    return dict(before=before,after=after,switch=what,reason=why,evidence=proof)
def value(m,key):
    return (m.get(key)or{}).get("value")or""

def evidence(page,rows):
    return dict(page=page.number,rows=[r.evidence()for r in rows])

def bracketed(page,roman):
    for i,r in enumerate(page.lines):
        m=LABEL.fullmatch(r.raw.strip())
        if not m or m[1]not in ("[","【")or END[m[1]]!=m[3] or m[2].isascii()!=roman:continue
        body=m[4];rows=[r]
        for t in page.lines[i+1:i+4]:
            if not (.6*r.pt<t.y-rows[-1].y<=2.18*r.pt and abs(t.pt-r.pt)<.075*r.pt):
                break
            if t.margin or t.head>=2 or t.x<r.x-.7*r.pt or len(t.proof)<1:break
            if re.match(r"^(?:[*†‡]|\d[.)]|[IVXⅠ-Ⅹ]+[. ])",t.raw):break
            rows.append(t)
            body+=("" if t.raw.lstrip().startswith("(") else " ")+t.raw.strip()
        if not 2<=body.count(",")<=13 or len(body)>310 or body.rstrip().endswith((",",";")):continue
        if "@"in body or re.search(r"https?://|[가-힣]다[.]|(?:Received|Copyright)\b",body,re.I):continue
        if roman and re.search("[가-힣]",body)or not roman and not re.search("[가-힣]",body):continue
        clean=body.replace("�","")
        wanted=letters(clean)
        matches={}
        for uid,b in page.blocks.items():
            for source,txt in b["votes"]:
                p=LABEL.match(txt.strip().replace("\n"," "))
                if not p or letters(p[2])!=letters(m[2]):continue
                ss=p[4].strip()
                if letters(ss).startswith(wanted) and not UNREADABLE.search(ss):
                    for j in range(min(len(ss),len(clean)+30),max(0,len(wanted)-1),-1):
                        part=ss[:j].strip()
                        if letters(part)==wanted and part.count(",")==body.count(","):
                            matches[source]=(uid,part)
                            break
        if len(matches)<2:continue
        if any(sum(abs(len(t)-len(v))for t,v in zip(a.split(","),body.split(",")))>25 for uid,a in matches.values()):continue
        # OCR can preserve an intra-word join across a PDF line break.
        options=Counter(v[1]for v in matches.values())
        final=max(options,key=lambda t:(options[t],-abs(len(t)-len(body))))
        if re.search(r"[\ufffd\ue000-\uf8ff$]|\\[a-zA-Z]",final):continue
        if any(final.count(l)!=final.count(h)for l,h in ("()","「」","『』")):continue
        keywords=[t.strip() for t in final.split(",")]
        if not all(1<len(letters(x))<78 for x in keywords) or len(set(keywords))!=len(keywords):continue
        yield keywords,dict(evidence(page,rows),votes=matches)

def term_fields(doc,m):
    output={}
    for k in ("keywords","keywords_en"):
        old=m.get(k)or[]
        if old and not (k=="keywords_en"and all(isinstance(v,str)for v in old)
                        and letters("".join(old)).startswith("doihttp")):continue
        found=[]
        for n in sorted(map(int,doc["pages"])):
            if k=="keywords"and n>2:continue
            found.extend(bracketed(page_view(doc,n),k.endswith("_en")))
        if len(found)==1:
            values,proof=found[0]
            output[k]=edit(m.get(k),values,KEY,"bracketed_terms",proof)
    return output

def title_block(doc,m):
    current=m.get("title")or{}
    s=current.get("value")or"";a=letters(s)
    if len(a)<10 or not current.get("uid"):return
    n=current.get("page")
    if str(n)not in doc["pages"]:return
    page=page_view(doc,n);origin=page.blocks.get(current["uid"])
    if not origin or origin["kind"]not in ("Section-header","Title"):return
    votes=origin["votes"]
    t=value(m,"title_en")
    if re.search(r"\s[A-Za-z]$",s)and t.startswith(s[-1]+" "):
        sub=s[:-1].strip()
        agree=[ch for ch,v in votes if letters(v)==letters(sub+t)]
        if len(agree)>=2:
            return edit(current,dict(current,value=sub),TITLE,"joined_translation",
                        dict(page=n,uid=current["uid"],votes=agree))
    if UNREADABLE.search(s):
        choices=[(" ".join(x.split()),ch) for ch,x in votes if not UNREADABLE.search(x)
                 and not re.search(r"[$@]|\\[a-z]",x)and letters(x)!=a and not re.search(r"[\u4e00-\u9fff]",x)
                 and len(letters(x))>=12 and SequenceMatcher(None,letters(x),a,autojunk=False).ratio()>.77]
        if len(choices)>=2:
            scored=[]
            for y,ch in choices:
                f=letters(y)
                others=[letters(t)for name,t in votes if name!=ch]
                if not all(len(t)>9 for t in others):continue
                support=sum(SequenceMatcher(None,t,f,autojunk=False).ratio()for t in others)
                scored.append((round(support,6),y,ch))
            scored.sort(reverse=True)
            if len(scored)>1 and (scored[0][0]>scored[1][0]or scored[0][1]==scored[1][1]):
                return edit(current,dict(current,value=scored[0][1]),TITLE,"damaged_heading",
                            dict(page=n,uid=current["uid"],readings=votes,scores=scored))
    # The original font may distinguish two syllables or a diacritic that
    # some OCR channels have conflated. Accept a complete title only.
    groups=[r for r in page.lines if r.y<=.48*page.height and r.head
            and any(v.get("uid")==current["uid"]for v in r.proof.values())]
    if not groups or len(groups)>6:return
    paper=" ".join(r.value for r in groups).strip(" *†‡")
    b=letters(paper)
    if b==a or len(b)!=len(a) or UNREADABLE.search(paper) or not re.search("[가-힣]",paper):return
    if len(b)<15 or sum(x!=y for x,y in zip(a,b))>max(2,len(a)//18):return
    if any(c.isdigit() or k.isdigit() for c,k in zip(a,b)if c!=k):return
    agree=[ch for ch,text in votes if letters(text)==b]
    if not agree:return
    if not all(len(x.proof)>=1 for x in groups):return
    return edit(current,dict(current,value=paper),TITLE,"printed_title_spelling",
                dict(evidence(page,groups),votes=agree))


def bold_heading(doc,base):
    existing=value(base,"title_en")
    if existing and not letters(existing).startswith("keywords"):return {}
    page=page_view(doc,1)
    for pos,label in enumerate(page.lines):
        if label.key!="abstract":continue
        group=page.lines[pos+1:pos+10]
        if not group:continue
        spans=group[0].original["spans"]
        if not len(spans)>=3 or "bold" not in spans[0].get("font","").lower():continue
        if not re.fullmatch(r"\s*(?:19|20)\d{2}\.\s*\d{1,2}\.\s*\d{1,2}\.\s*",spans[1]["text"]):continue
        text=[];evidence_rows=[];closed=False
        for k,r in enumerate(group):
            pieces=r.original["spans"]or[dict(text=r.raw,font=r.original["font"])]
            body=[]
            for v in pieces[2 if k==0 else 0:]:
                if "bold"not in v.get("font","").lower():
                    if v["text"].strip():closed=True;break
                    continue
                body.append(v["text"])
            if body:
                text.append("".join(body).strip())
                evidence_rows.append(r)
            if closed:break
        line=" ".join(text).rstrip(". ")
        if not closed or len(line)<20 or len(line)>320 or UNREADABLE.search(line):continue
        if not evidence_rows or min(len(r.proof)for r in evidence_rows)<1:continue
        voices={}
        for block in page.blocks.values():
            for c,t in block["votes"]:voices[c]=voices.get(c,"")+letters(t)
        witness=[c for c,t in voices.items()if letters(line)in t]
        if not witness:continue
        obj=dict(value=line,page=1,uid=None,box=page.coordinate(evidence_rows),
                 confidence=dict(source=CREDIT,level="mid"))
        proof=dict(evidence(page,evidence_rows),voices=witness,date=spans[1]["text"])
        return {"title_en":edit(base.get("title_en"),obj,CREDIT,"title_after_date",proof)}
    return {}

def address(doc,base):
    places=base.get("affiliations")or[]
    if not all(isinstance(a,str)for a in places):return
    pg=page_view(doc,1)
    authors=base.get("authors")or[]
    if not authors:return
    values=[letters(a.get("roman"))for a in authors]
    # Both a signed row and the address directly preceding Abstract are required.
    if all(values) and (not places or len(places)==2 and any(t.startswith("Department of ")for t in places)):
        for i,r in enumerate(pg.lines[:-1]):
            if not all(v in r.key for v in values) or len(r.proof)<2:continue
            q=pg.lines[i+1]
            if not (UNIT.search(q.value)or re.search(r"(?i)\b(?:library|academy|council)\b",q.value)):continue
            if q.y-r.y>2.6*r.pt or q.y<=r.y or len(q.proof)<2 or q.margin or len(q.value)>132:continue
            if not any(s.key=="abstract"for s in pg.lines[i+2:i+5]):continue
            if places and not all(letters(v)in q.key for v in places):continue
            if re.search("[가-힣@]",q.value):continue
            return edit(base.get("affiliations"),[q.value.strip()],PLACE,"address_before_summary",evidence(pg,[r,q]))
    if len(places)<2:return
    owners={letters(a.get("affiliation"))for a in authors if a.get("affiliation")}
    removed=[];kept=[];raw=[]
    for s in places:
        token=letters(s)
        if not token or token in owners:
            kept.append(s);continue
        cause=None
        if re.match(r"^(?:핵심주제어|주제어|keywords)\s*[:：]",s,re.I):cause="term_label"
        elif len(token)==1 and any(t.startswith(token)for t in owners):cause="partial_syllable"
        elif len(token)>=9 and token in letters(value(base,"title")) and not UNIT.search(s):cause="title"
        elif (re.search(r"\)\s*[·ㆍ•⦁]",s)or re.search(r"[*†‡]{2,}",s)) and any(t and t in token for t in owners):
            if all(any(t and t in letters(v)for v in places if v!=s) for t in owners):
                cause="merged_name_and_address"
        if not cause and owners and len(token)>=12:
            hit=next((r for r in pg.lines if r.margin and (token in r.key or re.sub(r"\d{4}년\d{1,2}월\d{1,2}일","",r.key).endswith(token)) and re.search(r"논문은|연구는|지원받",r.value)),None)
            if hit:
                raw.append(hit.evidence());cause="acknowledgement"
        if cause:removed.append([s,cause])
        else:kept.append(s)
    if kept and removed:
        return edit(places,kept,PLACE,"separate_non_address",dict(page=1,excluded=removed,rows=raw,
                    contributors=[a.get("affiliation")for a in authors]))

def prepare(doc,base):
    authors=base.get("authors")or[]
    places=base.get("affiliations")or[]
    if len(authors)==2 and all(isinstance(t,str)for t in places):
        a,b=authors
        left=a.get("name")or""
        middle=a.get("affiliation")or""
        right=b.get("name")or""
        org=b.get("affiliation")
        # A two-word name can end just before the first footnote marker.
        # Require a complete matching byline, a shared unit and both signatures.
        if (re.fullmatch("[가-힣]{2,5}",left) and re.fullmatch("[가-힣]{4,9}",middle)
                and org in places and middle in places and UNIT.search(org or "")
                and len((a.get("roman")or"").split())==2 and b.get("roman")):
            pg=page_view(doc,1)
            full=left+" "+middle
            votes={c for b0 in pg.blocks.values()for c,t in b0["votes"] if letters(middle+right+org) in letters(t)}
            found=[r for r in pg.lines if r.y<.6*pg.height and r.proof and len(votes)>=2 and
                   re.fullmatch(re.escape(full)+r"[*†‡]+\s*[·⋅․ㆍ]\s*"+re.escape(right)
                                +r"[*†‡]+\s*"+re.escape(org),r.raw.strip())]
            if len(found)==1 and all((v in (org,middle)or middle in v and right in v and org in v) for v in places):
                evidence1=evidence(pg,found)
                names=[dict(a,name=full,affiliation=org),b]
                return {"authors":edit(authors,names,PLACE,"name_before_marker",evidence1),
                        "affiliations":edit(places,[org],PLACE,"shared_unit",evidence1)}
    place=address(doc,base)
    return {"affiliations":place}if place else {}

# Same title location, different ink roles. A control byte cannot be a printed
# word. Keep the original word sequence unless the entire trailing credit is
# independently read as a byline.
ANNOTATION = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f*﹡＊†‡●]")
NOTE = re.compile(r"[*﹡＊†‡●][*﹡＊†‡●,·]*")

def printed_marks(doc,base,field):
    current=base.get(field)or{}
    raw=current.get("value")or""
    quote=raw.rfind("‘")>raw.rfind("’")
    if not ANNOTATION.search(raw)and not quote:return
    leaf=current.get("page")
    if str(leaf)not in doc["pages"]:return
    pg=page_view(doc,leaf)
    block=pg.blocks.get(current.get("uid"),{})
    votes=block.get("votes",[])
    rows=[r for r in pg.lines if r.head and r.y<pg.height*.65 and
          (any(v.get("uid")==current.get("uid")for v in r.proof.values())
           or (len(r.key)>12 and r.key==letters(raw)))]
    if not rows or pg.rotation:return
    marked=" ".join(r.raw for r in rows)
    text=raw
    supporting=[]
    if "\x00" in text and any("\ufffd" in r.raw for r in rows):
        # Word separators must agree with a separate reading, even with
        # a second-language title or a subtitle in the same OCR block.
        corroborated=[r for r in rows if len(r.key)>=6 and r.key in letters(text)
                      and "\ufffd" in r.raw and len(r.proof)>=2]
        if corroborated:
            text=" ".join(text.replace("\x00"," ").split())
    if "\x03" in text:
        def restore(m):
            name=m[1]
            if "\ufffd"+name+"\ufffd" not in marked:return m[0]
            if not any("『" in v and "』"in v and SequenceMatcher(None,letters(v),letters(raw)).ratio()>.84
                       for ch,v in votes if "\x03" not in v):return m[0]
            return "『"+name+"』"
        text=re.sub(r"-([^\x03\-\n]{2,60})\x03",restore,text)
    if field=="title_en" and ("\x00" in raw or NOTE.search(raw)):
        people=base.get("authors")or[]
        names="".join(letters(r.get("roman")or"")for r in people)
        key=letters(marked)
        if (len(people)>=2 and all(r.get("roman")for r in people)and len(key)>18
                and letters(text)==key+names and sum(letters(v)==key for ch,v in votes)>=2):
            next_rows=[r for r in pg.lines if r.y>rows[-1].y and r.key]
            if (next_rows and next_rows[0].key==names and next_rows[0].pt<rows[-1].pt*.9
                    and len(next_rows[0].proof)>=2):
                stop=next((i for i,c in enumerate(text)if c.isalpha() and letters(text[i:])==names),None)
                if stop:
                    text=text[:stop].rstrip()
                    supporting.append(next_rows[0])
    # A detached superscript and a matching marginal note establish ownership.
    # Do not strip math, literal stars or daggers just because they are present.
    if NOTE.search(text):
        below=[r for r in pg.lines if r.y>.54*pg.height and NOTE.match(r.raw.strip())]
        notes=[s for r in rows for s in r.original["spans"]
               if s["pt"]<.83*r.pt and NOTE.fullmatch(s["text"].strip())]
        found=list(NOTE.finditer(text))
        if below and len(found)==len(notes)==1 and letters(text)!=letters(marked):
            # The typography and a complete alternate reading must agree.
            clean=marked.replace(notes[0]["text"],"").strip()
            if (letters(clean) and not UNREADABLE.search(clean) and len(letters(clean))>=15
                    and re.search(r"(?<=[가-힣])[A-Za-z](?=[가-힣])",text)
                    and not re.search(r"(?<=[가-힣])[A-Za-z](?=[가-힣])",clean)
                    and any(letters(v)==letters(clean) for _,v in votes)
                    and SequenceMatcher(None,letters(text),letters(clean)).ratio()>.89):
                text=clean
                supporting.extend(below)
        elif below and len(found)==len(notes)==1 and letters(text)==letters(marked):
            hit=found[0]
            if (hit[0].replace("＊","*").replace("﹡","*")==notes[0]["text"].strip().replace("＊","*").replace("﹡","*")):
                text=text[:hit.start()]+text[hit.end():]
                supporting.extend(below)
        elif len(found)==1 and found[0].end()==len(text) and letters(text)==letters(marked) and not NOTE.search(marked):
            if sum(letters(v)==letters(text)and not NOTE.search(v)for _,v in votes)>=2:
                text=text[:found[0].start()].rstrip()
    if quote and marked==text+"’":text=marked
    if not text or text==raw:return
    return edit(current,dict(current,value=text),TITLE,"heading_ink_roles",
                dict(evidence(pg,rows+supporting),uid=current.get("uid"),readings=votes))
