"""Separate citations inside an OCR group. Do not mistake wrapped lines for new entries."""
import re
import unicodedata
from collections import defaultdict
from hashlib import sha256

FEATURE="reference_members"
YEAR=re.compile(r"(?<!\d)(?:1[6789]|20)\d{2}(?!\d)")
DIRECT=re.compile(r"""^(?:(?:\W{0,3})?[\w][^/「『“”"〈《:]{0,94}?[.,，。･·]\s*)?(?:[「『“"〈《])""")
DITTO=re.compile(r"^(?:_{2,}|[―—─－-]{2,})")
NEXT=re.compile(r"(?i)^(?:https?://|www\.|doi\b|\(?\d|vol\.|no\.|ISSN\b|pp?\.|retrieved\b|and\b|in\b|from\b|ed\.|available\b|accessed\b|journal of\b|[《〈<]\s*(?:http|www))")
CLOSER=re.compile(r"""(?:[.。!?！？）)\]』」」〉》’”"』>]|(?<!\d)\d{1,5}[a-z]?)$""")
START=re.compile(r"""^(?:[a-zA-ZÀ-ž가-힣一-鿿ぁ-んァ-ヶ_\u0400-\u04ff]|[「『“"〈《]|[―—─－-]{2})""")
BULLET=re.compile(r"^(?:[\\*▪·•◦●■○※☑]+)\s*")
STOP=re.compile(r"(?i)(?:^|\s)(?:abstract|keywords?|acknowledgments?|biograph(?:y|ies)|received|accepted|correspondence)\s*[:：]|투고일|게재확정|심사완료|논문접수|[\u2460-\u2473]")
def key(s):
    return ''.join(c for c in unicodedata.normalize("NFKC",s).casefold()if c.isalnum())

def details(s):
    s=BULLET.sub("",unicodedata.normalize("NFKC",s).strip())
    if len(s)>690 or len(key(s))<11 or STOP.search(s):return
    if re.match(r"^(?:<[^<>\d]{2,38}>|〈[^〈〉\d]{2,38}〉)[ (.]*",s)and YEAR.search(s[:58]) and re.search(r'[“"「][^”"」]{4,}[”"」]',s):return "periodical"
    if re.match(r'^\(?(?:19|20)\d\d[/.-]\d{1,2}[/.-]\d{1,2}\)?[. ]+\s*[“"「]',s) and re.search(r'[”"」]',s[15:]):return "dated_item"
    if NEXT.search(s):return
    if not START.match(s):return
    main=re.split(r"(?i)(?:https?://|www\.|doi:\s*10\.)",s,maxsplit=1)[0].rstrip("(<〈 ")
    if not CLOSER.search(s)and main==s and not re.search(r"[가-힣一-鿿ぁ-んァ-ヶ]$",s):return
    year=YEAR.search(main)
    if main!=s and 7<len(main)<270 and re.search(r'https?://[^\s]{8,}',s,re.I):
        if re.search(r'[“"「*].{4,}[”"」*]',main) and YEAR.search(s):return "web"
        if year and 2<year.start()<=65 and len(main)-year.end()>=12:return "web"
    if not year or not main or main.endswith((",",":","，")):
        if len(s)>44 and not year and re.search(r"[「『].+[」』]",main)and re.search(r"\d{1,4}[-~–]\d{1,4}",main):
            return "page_range"
        return
    if any(main.count(a)>main.count(b) for a,b in ("()","（）","「」","『』","《》")):return
    if main.count("“")>main.count("”")+main.count('"'):return
    # A complete quoted work, an author list followed by a year, or
    # an explicitly indicated repeat author. A date inside a URL is not a year.
    prefix=s[:year.start()].strip()
    if DITTO.match(s)or DIRECT.match(s):return "quoted"
    if re.search(r'[「『《“"]',prefix)and re.search(r'[」』》”"]',main[len(prefix.split(" ")[0]):]):
        return "quoted"
    if not (2<=len(prefix)<=210 and re.search(r"[^\W\d_]",prefix)):return
    if re.match(r"[a-z]",prefix)and not re.match(r"(?:van|de|von|d['’])",prefix):return
    if len(prefix)>85 and re.search(r"(?i)\bpp?\.\s*\d+\s*[-–~]\d+",main)and ","in prefix and ". "in prefix:return "imprint"
    if len(prefix)>85 and not (","in prefix and re.search(r"\(\s*$",prefix)):return
    if (re.search(r"[.,，(（<·]\s*$",prefix)or prefix.endswith("-"))and len(main)-year.end()>=7:
        return "author_year"
    if len(prefix)>=8 and (". " in prefix or ","in prefix or "，"in prefix):return "imprint"
    return None

def edges(unit):
    records=defaultdict(list)
    for ch,parts in (unit.get("members")or{}).items():
        for pos,p in enumerate(parts):
            if not p.get("box")or p.get("cat")in ("Page-number","Page-header","Page-footer"):continue
            value=key(p.get("text")or"")
            if len(value)>=9:records[ch].append((value,pos,p["box"]))
    return records

def witness(records,left,right):
    a=key(left);b=key(right)
    if min(len(a),len(b))<11:return {}
    found={}
    for ch,items in records.items():
        prev=[r for r in items if r[0].endswith(a[-10:])or (len(r[0])<len(a)and a.endswith(r[0]))]
        after=[r for r in items if r[0].startswith(b[:10])or (len(r[0])<len(b)and b.startswith(r[0]))]
        if len(prev)!=1 or len(after)!=1:continue
        x,i,p=prev[0];y,j,q=after[0]
        if i==j or q[1]<=p[1]or q[1]<p[3]-0.35*min(p[3]-p[1],q[3]-q[1]):continue
        if abs(q[0]-p[0])>0.22*max(p[2]-p[0],q[2]-q[0]):continue
        found[ch]=dict(prior=i,following=j,before_box=p,after_box=q,whole=(x==a)+(y==b))
    return found

def on_page(band,left,right):
    """Independent physical line break, common left margin, same column, unique location."""
    a,b=key(left),key(right)
    if min(len(a),len(b))<11:return {}
    found=[]
    for c,col in enumerate(band.get("columns",())):
        texts=[key(r["text"])for r in col]
        for j in range(1,len(col)):
            if not texts[j] or not "".join(texts[j:j+3]).startswith(b[:10]):continue
            last="".join(texts[max(0,j-3):j])
            if not last.endswith(a[-9:]):continue
            before,after=col[j-1]["box"],col[j]["box"]
            if not 0.2*min(after[3]-after[1],before[3]-before[1])<after[1]-before[1]<3.5*max(after[3]-after[1],before[3]-before[1]):continue
            starts=[i for i in range(max(0,j-12),j)if "".join(texts[i:j]).startswith(a[:10])]
            if len(starts)!=1:continue
            i=starts[0];prev=col[i]["box"]
            if abs(prev[0]-after[0])>.013*band["width"] and not DITTO.match(right):continue
            if abs(len("".join(texts[i:j]))-len(a))>max(5,0.2*len(a)):continue
            found.append(dict(column=c,prior=i,following=j,before_box=prev,after_box=after,
                              last_box=before,whole=int("".join(texts[i:j])==a)))
    return {"pdf":found[0]} if len(found)==1 else {}

ADJACENT="reference_adjacent_rows"

def secondary(text):
    """An imprint-led citation, a long author list or a dated notice in a repeated layout."""
    s=unicodedata.normalize("NFKC",text).strip()
    if re.match(r"^\d{1,4}\s*[|｜]",s):return
    if any(s.count(a)>s.count(b) for a,b in ("「」","『』","“”","()")):return
    if (len(s)>900 or len(key(s))<13 or STOP.search(s) or
            re.match(r"(?i)^(?:<?\s*(?:투고|원고|접수|https?:|www|doi\b|retrieved|accessed|journal of\b|vol\.|pp?\.)|\[\d+\])",s)):
        return
    if not re.search(r"[.。!?〉》>」』”)\d가-힣一-鿿ァ-ヶ]$",s):return
    head=re.split(r"(?i)<?(?:https?://|www\.)",s,maxsplit=1)[0]
    if len(head)!=len(s)and len(key(head))>=4 and re.search(r"[.·,「“〈]",head)and not s[0].isdigit():
        return "published_address"
    if re.search(r"(?i)[「“*『\"].{3,}[」”*』\"]",s)and re.search(r"제\s*\d+\s*[권호집]|[가-힣]+학회[. ]*$",s):
        return "periodical_issue"
    year=YEAR.search(s)
    if not year:return
    if re.match(r"^\((?:19|20)\d\d[a-z]?\)[., ]+\s*[“\"「]",s):
        return "date_column"
    if re.match(r"^[<〈][^<>〈〉]{2,32}[>〉]\s*[., ]*",s):return "labelled"
    if not re.match(r"^[가-힣一-鿿ァ-ヶぁ-んA-ZÀ-Ž]",s):return
    if re.match(r"(?i)^(?:in|ed|eds|and|with|from|accessed|last|university|publisher|conference)\b",s):return
    who=s[:year.start()].strip()
    if len(key(who))<2:return
    if re.match(r"^[가-힣]{2,9}\s+\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\.\s*선고",s):return "decision_date"
    if len(who)>65 and ","in who and re.match(r"(?:[A-ZÀ-Ž][\w'.-]+,\s*)",s) and re.search(r"[,.]|\($",who[-5:]):
        return "long_byline"
    if len(who)<55 and re.search(r"[.,，(]\s*$",who)and len(s)-year.end()>12:return "dated_heading"
    if len(s)>40 and ","in who and (re.search(r"[*“「『\"]",who)or re.search(r"(?i)\bet al\.|(?:,|\.)\s+[A-Z]\.",who)):
        return "marked_imprint"

def anchored_pair(records,left,right):
    """Duplicate surnames make a prefix ambiguous. Align the entire pair before accepting it."""
    from difflib import SequenceMatcher
    a,b=key(left),key(right)
    if min(len(a),len(b))<11:return {}
    def compare(x,y):
        if x==y:return 1.0
        if min(len(x),len(y))<16 or abs(len(x)-len(y))>max(2,.12*len(y)):return 0
        if not (x[:4]==y[:4] or x[-6:]==y[-6:] or x[4:10]==y[4:10]):return 0
        return SequenceMatcher(None,x,y,autojunk=False).ratio()
    found={}
    for voice,rows in records.items():
        opts=[]
        for (x,i,p),(y,j,q) in zip(rows,rows[1:]):
            if j!=i+1 or not (p[1]<q[1] and q[1]>=p[3]-.35*min(q[3]-q[1],p[3]-p[1])):continue
            if abs(q[0]-p[0])>.18*max(p[2]-p[0],q[2]-q[0]):continue
            f=compare(x,a)
            if f<.88:continue
            s=compare(y,b)
            if s<.88:continue
            opts.append(dict(prior=i,following=j,before_box=p,after_box=q,whole=int(f==1)+int(s==1),
                             alignment=[round(f,4),round(s,4)]))
        if len(opts)==1:found[voice]=opts[0]
    if len(found)>1 or any(v["whole"]==2 or min(v["alignment"])>=.94 and v["whole"] for v in found.values()):
        return found
    return {}

def page_turn(flow,a,b):
    """An entry may end on the next leaf immediately above the ditto line."""
    if not flow or b["page"]!=a["page"]+1:return
    left=key(a["raw"]);right=key(b["raw"])
    if min(len(left),len(right))<15:return
    first=flow.locate(a["page"],left[:12])
    second=flow.locate(b["page"],left[-9:]+right[:12])
    if not first or not second:return
    page=flow.at(b["page"]);col,i,j,_,_=second
    if j<=i or i>3:return
    data=page["columns"][col]
    if not key(data[i]["text"]).endswith(left[-9:]) or not key(data[i+1]["text"]).startswith(right[:8]):return
    return dict(page=b["page"],end=data[i]["box"],start=data[i+1]["box"])

def divisions(text,unit,physical=None,adjacent=True):
    lines=[t.strip()for t in text.splitlines()if t.strip()]
    if len(lines)<2:return
    members=edges(unit)
    if not physical and not any(len(s)>=2 for s in members.values()):return
    types=[details(t)for t in lines]
    relaxed=[secondary(x) if adjacent and not t else None for x,t in zip(lines,types)]
    changes=[]
    for i in range(1,len(lines)):
        left=types[i-1]or relaxed[i-1]
        right=types[i]or relaxed[i]
        if not left or not right:continue
        soft=not (types[i-1]and types[i])
        if any(lines[i-1].count(a)>lines[i-1].count(b) and lines[i].count(b)>lines[i].count(a)
               for a,b in ("“”","「」","『』","()")):continue
        proofs=witness(members,lines[i-1],lines[i])
        aligned=False
        if adjacent and (not proofs or soft):
            full=anchored_pair(members,lines[i-1],lines[i])
            if full:
                aligned=not proofs
                proofs.update(full)
        if physical and (soft or not proofs or not any(v["whole"] for v in proofs.values())):
            proofs.update(on_page(physical(),lines[i-1],lines[i]))
        if not proofs:continue
        if "pdf" not in proofs and all(v["whole"]==0 for v in proofs.values()) and len(proofs)<2 and "quoted"not in types[i-1:i+1]:continue
        if soft:
            if "pdf" not in proofs and (len(proofs)<2 or max(v["whole"]for v in proofs.values())<1):continue
            if len(proofs)==1 and "pdf"in proofs and not proofs["pdf"]["whole"]:continue
        changes.append(dict(at=i,types=[left,right],members=proofs,adjacent=soft or aligned))
    if not changes:return
    idx=[0]+[c["at"]for c in changes]+[len(lines)]
    pieces=["\n".join(lines[start:end])for start,end in zip(idx,idx[1:])]
    if "".join(key(t)for t in pieces)!=key(text):raise ValueError("citation partition lost text")
    return pieces,changes

REPEAT="reference_ditto"
MARKED="reference_bound_title"
_EDITOR=re.compile(r"(?i)\s+(?:\(eds?\.?\)|eds?\.?|편집|편|엮음)$")
_WRITER=re.compile(r"(?:(?:[.,]\s*|\s+저[.,]\s*)[^.,·『「]{2,16}\s+(?:역|옮김|번역)|\s+저)$")
_ROLE=r"(?:[.,]\s*)?[가-힣]{2,5}\s+(?:역|옮김|번역)[.,]\s*"
_AFTER=re.compile(r"^\s*(?:"+_ROLE+r")?[.,，(（ ]*(?:(?:1[6789]|20)\d{2}\b|(?:1[6789]|20)\d{2}[a-z]\b|[「『“\"〈《])")
_FIRST=re.compile(r"^([^「『“\"〈《:：;/\d]{2,84}?)[.,， (（]+(?=(?:1[6789]|20)\d{2}|[「『“\"〈《])")

_WESTERN=re.compile(r"^([A-ZÀ-Ž][^\W\d_.'’]{1,24}(?:[-'’][^\W\d_]+)?,\s+[A-ZÀ-Ž][^\W\d_.'’]{1,25})\.\s+(?=[A-Z“‘*])")
_MIXED=re.compile(r"^((?:[가-힣]{2,5},\s*)+[A-ZÀ-Ž][A-Za-zÀ-ž'’-]{1,22}\s+[A-ZÀ-Ž][A-Za-zÀ-ž'’-]{1,22})\s*\(((?:19|20)\d{2})\)[,.]\s*(.{8,195}),\s*([^,]{2,35}(?:출판사|연구원|학회|연구소)(?:\s*\2)?)[.]?$")

def marked_credit(r):
    text=r["raw"];candidate=_MIXED.fullmatch(text)
    if candidate:
        names,year,title,source=candidate.groups()
        if key(r.get("title")or "")in key(names)and key(r.get("authors_raw")or"")in key(names):
            return dict(authors_raw=names,authors=[v.strip()for v in names.split(",")],
                        year=year,title=title,source=source)
    m=_WESTERN.match(text)
    if not m or key(m[1].split(",")[0])!=key(r.get("authors_raw")or""):return
    old=r.get("title")or""
    given=m[1].split(",")[-1].strip()+". "
    if old.startswith(given) and old[len(given):] in text[m.end():] and len(old)>len(given)+8:
        return dict(authors_raw=m[1],authors=[m[1]],title=old[len(given):])

def author_anchor(r):
    raw=r["raw"]
    if "\n"in raw or DITTO.match(raw):return
    start=_FIRST.match(BULLET.sub("",raw))
    if not start:
        western=_WESTERN.match(raw)
        if western and key(r.get("authors_raw")or"")in (key(western[1]),key(western[1].split(",")[0])):
            return dict(authors_raw=western[1],authors=[western[1]],et_al=False)
        return
    name=start[1].strip(" ,.·")
    parsed=r.get("authors_raw")
    if parsed and key(parsed)!=key(name):return
    if not parsed and not re.fullmatch(r"[가-힣一-鿿A-Za-zÀ-ž .]{2,32}",name):return
    name=_EDITOR.sub("",_WRITER.sub("",name)).strip(",. ")
    if not (2<=len(key(name))<=65) or re.search(r"역$|[＿_]{2,}|[―—-]{2,}",name):return
    people=(r.get("authors") or []) if name==parsed else []
    if not people or any(key(t)not in key(name)for t in people):people=[name]
    return dict(authors_raw=name,authors=list(people),et_al=r.get("et_al"))

def marked_title(r):
    """Explicit inner work distinct from the container, or standalone title in italics."""
    raw=r["raw"];old=key(r.get("title")or "")
    m=re.search(r"「([^「」]{4,260})」\s*[,，. ]*\s*『([^『』]{2,86})』",raw)
    if m and not re.search(r"[「『」』]",raw[:m.start()]) and (not old or key(m[2])==old):
        return m[1],m.span(1)
    if not old and r.get("authors_raw") and r.get("year"):
        m=re.search(r"\b(?:1[6789]|20)\d{2}[a-z]?\s*[.)]\s*\*([^*\n]{5,210})\*[.]?\s*$",raw)
        if m and not re.search(r"(?i)https?://|doi:|\b(?:vol|no)\.",m[1]):
            return m[1],m.span(1)

def interpret(rows,groups,disabled=(),flow=None):
    """Interpret a repeat sign only between physically adjacent rows of the same group."""
    journal=[]
    for g in groups:
        start=g["begin"];last=None
        for i in range(start,start+g["count"]):
            r=rows[i];text=r["raw"]
            if "\n" in text:
                last=None;continue
            if MARKED not in disabled:
                credit=marked_credit(r)
                if credit:
                    journal.append(dict(rule=MARKED,index=i,uid=r["uid"],part="byline",
                                        before={f:r.get(f)for f in credit},after=credit))
                    r.update(credit)
                picked=marked_title(r)
                if picked and key(picked[0]):
                    journal.append(dict(rule=MARKED,index=i,uid=r["uid"],span=picked[1],
                                        before=r["title"],after=picked[0]))
                    r["title"]=picked[0]
            if REPEAT in disabled:continue
            mark=DITTO.match(text)
            if not mark:
                last=i if author_anchor(r) else None
                continue
            if last is None or g["count"]!=len(g["parts"]) or not _AFTER.match(text[mark.end():]):
                last=None;continue
            cross=None
            if r["uid"]!=rows[last]["uid"]:
                cross=page_turn(flow,rows[i-1],r) if ADJACENT not in disabled else None
                if not cross:
                    last=None;continue
            names=author_anchor(rows[last])
            journal.append(dict(rule=REPEAT,index=i,uid=r["uid"],sign=mark[0],anchor=last,turn=cross,
                                before={f:r.get(f)for f in names},after=names))
            r.update(names)
    return journal

def separate(entries,pdata,flow=None,disabled=()):
    from . import boundaries as edge
    out=[];audit=[];units={};covered={key(e["text"]) for e in entries}
    for e in entries:
        text=e["text"]
        if e.get("num")is not None:
            out.append(e);continue
        n=e["page"]-1
        grouped="\n" in text
        if not grouped and (not flow or edge.FUSED in disabled or len(YEAR.findall(text))<2):
            out.append(e);continue
        if grouped and FEATURE in disabled:
            out.append(e);continue
        if n not in units:
            units[n]={u["uid"]:u for u in pdata[n]["unified"]}
        unit=units[n].get(e["uid"])
        if grouped:
            result=divisions(text,unit,(lambda:flow.at(n+1)) if flow else None,ADJACENT not in disabled) if unit else None
        else:
            result=edge.fused(text,lambda:flow.at(n+1)) if unit else None
        if not result:
            out.append(e);continue
        parts,evidence=result
        retained=[]
        for part in parts:
            value=key(part)
            if value in covered:continue
            retained.append(part)
            covered.add(value)
        audit.append(dict(uid=e["uid"],page=e["page"],sha256=sha256(text.encode()).hexdigest(),
                           parts=parts,joins=evidence,begin=len(out),count=len(retained),
                           method=FEATURE if grouped else edge.FUSED))
        out.extend(dict(e,text=part)for part in retained)
    return out,audit


class Reader:
    """An article-local pass shared by the OCR splitter and the print field reader."""
    def __init__(self, pdf, page, disabled):
        from printed.print_choice import Article
        from printed.reference_pages import build
        self.flow = build(Article(pdf, lambda n: page(n)["unified"],
                                  page_size=lambda n: (page(n)["w"], page(n)["h"])))
        self.disabled = frozenset(disabled)
        self.groups = []
        self.readings = []
        self.margin = []
        self.number_events = []
        self.member_events = []

    def numbered(self,entries,pdata,ref_pages):
        if ORDINAL in self.disabled:return entries
        return number_run(entries,pdata,ref_pages,self.flow,self.number_events)

    def partition(self, entries, pdata, directory):
        from . import boundaries as edge
        if {FEATURE,edge.FUSED,edge.FOLIO} <= self.disabled:
            return entries
        # A cross-page OCR head may be owned by the previous page. Locate
        # the beginning of a combined entry before testing page-level margins.
        merged = [e for e in entries if e.get("num") is None and
                  ("\n" in e["text"] or len(YEAR.findall(e["text"]))>=2)]
        if merged:
            from metapy.refs import _reanchor_reference_entries
            _reanchor_reference_entries(merged, directory, pdata)
        if edge.FOLIO not in self.disabled:
            full={key(e["text"]) for e in entries}
            kept=[]
            for e in entries:
                result = edge.remove_margin(e["text"], e["page"], self.flow) if e.get("num") is None else None
                if result:
                    tail,proof=result
                    duplicate=key(tail) in full
                    self.margin.append(dict(uid=e["uid"],page=e["page"],raw=e["text"],after=tail,
                                            duplicate=duplicate,proof=proof))
                    if duplicate:continue
                    full.add(key(tail))
                    e=dict(e,text=tail)
                kept.append(e)
            entries=kept
        if FEATURE not in self.disabled:
            from .occurrences import between
            entries = between(entries, pdata, self.flow, details, self.member_events)
        out, self.groups = separate(entries, pdata, self.flow, self.disabled)
        return out

    def interpret(self, rows):
        self.readings = interpret(rows, self.groups, self.disabled, self.flow)

    def complete(self, meta, audit):
        from . import imprint, boundaries as edge
        for rule in (FEATURE,edge.FUSED):
            audit[rule] = dict(enabled=rule not in self.disabled,
                               groups=[x for x in self.groups if x["method"]==rule])
        audit[ADJACENT] = dict(enabled=ADJACENT not in self.disabled and FEATURE not in self.disabled,
                               boundaries=sum(bool(j.get("adjacent")) for g in self.groups for j in g["joins"]))
        audit[edge.FOLIO] = dict(enabled=edge.FOLIO not in self.disabled, events=self.margin)
        audit[FEATURE]["intervals"] = self.member_events
        audit[ORDINAL] = dict(enabled=ORDINAL not in self.disabled,events=self.number_events)
        for switch in (REPEAT, MARKED):
            audit[switch] = dict(enabled=switch not in self.disabled and not {FEATURE,edge.FUSED}<=self.disabled,
                                 events=[r for r in self.readings if r["rule"] == switch])
        rows = meta.get("references") or []
        if imprint.FEATURE in self.disabled or not rows:
            audit[imprint.FEATURE] = dict(enabled=imprint.FEATURE not in self.disabled, events=[])
            self._dates(rows,audit)
            return
        from printed import complete_references as printed
        _, proposals, trace = printed.choose(rows, self.flow)
        selected, denied = imprint.select(rows, proposals, trace)
        out = printed.apply(rows, selected)
        if len(out)<len(rows) or any(x["raw"]!=y["raw"] or x.get("uid")!=y.get("uid")
                                    for x,y in zip(rows,out)):
            raise ValueError("unstable printed reference index")
        self._dates(out,audit)
        meta["references"] = out
        audit[imprint.FEATURE] = dict(enabled=True, events=trace, rejected=denied,
                                      input_count=len(rows),output_count=len(out))
        if len(out) > len(rows):
            validation = audit.get("layout_reference_region")
            if validation:
                validation["prior_entry_count"] = validation["entry_count"]
                validation["entry_count"] = len(out)
            entries = audit.get("references")
            if isinstance(entries, list) and len(entries)==len(rows):
                entries.extend(dict(num=r.get("num"), uid=r.get("uid"), page=r.get("page"),
                                    basis=imprint.FEATURE, ch_agree=None, review_comment=None)
                               for r in out[len(rows):])

    def _dates(self,rows,audit):
        from . import boundaries as edge
        events=[]
        if edge.DATE not in self.disabled:
            for i,row in enumerate(rows):
                if result:=edge.date_position(row,self.flow):
                    year,evidence=result
                    row["year"]=year
                    events.append(dict(evidence,index=i))
        audit[edge.DATE]=dict(enabled=edge.DATE not in self.disabled,events=events)

ORDINAL="reference_printed_ordinal"
SQUARE=re.compile(r"(?m)^[ \t]*\[\s*(\d{1,3})\s*\][ \t]*(?=[^\s\d\[\]])")

def number_run(entries,pdata,ref_pages,flow,events):
    """Use explicit ordinal labels, never the position in a list. At a column
    break the OCR units can arrive in reverse order. Read the two fragments
    against their own print lines before accepting a continuous entry.
    """
    from layoutx.references import is_valid_reference
    from printed.reference_pages import key as folded,plain
    starts=[(e,int(m[1]))for e in entries if (m:=SQUARE.match(e["text"]))]
    known={n for e,n in starts}
    if len(known)<3 or sum(n+1 in known for n in known)<2:return entries
    if any(e.get("num")not in (None,n)for e,n in starts):return entries
    from .occurrences import resolve
    entries=resolve(entries,flow,SQUARE,events)
    # Assign literal labels only to the resulting intervals. Repeated numbers
    # remain ambiguous to the citation index when the print cannot decide.
    for i,e in enumerate(entries):
        if e.get("num") is not None or not (m:=SQUARE.match(e["text"])):continue
        n=int(m[1])
        events.append(dict(reason="printed_label",page=e["page"],uid=e["uid"],raw=e["text"],num=n))
        entries[i]=dict(e,num=n)
    used={e.get("num")for e in entries}
    missing={n+1 for n in known if n+1 not in used and (n+2 in known or n==max(known))}
    if not missing:return entries
    def part(u,n,t):
        src=folded(t)
        if len(src)<6:return
        support=sorted({v["ch"]for v in u.get("readings",[]) if src in folded(v.get("text"))})
        if len(support)<2:return
        stream=flow.at(n)["stream"]
        if src[:13]not in stream and not flow.locate(n,src[:13]):return
        return dict(uid=u["uid"],page=n,box=u["box"],channels=support,text=t)
    heads=defaultdict(list);tails=defaultdict(list)
    pages=set(ref_pages)|{p+1 for p in ref_pages if p+1 in pdata}
    for pg in sorted(pages):
        for u in pdata[pg]["unified"]:
            if u.get("type")!="Text":continue
            s=(u.get("main_text")or"").strip()
            labels=list(SQUARE.finditer(s))
            if not labels:continue
            last=int(labels[-1][1])
            if last in missing and (pg in ref_pages or (u.get("cross_page")or{}).get("role")=="head"):
                if len(labels)<2 or int(labels[-2][1])!=last-1:continue
                raw=plain(s[labels[-1].start():])
                if len(raw)>=14 and len(raw)<=800 and is_valid_reference({"text":raw}):
                    if proof:=part(u,pg+1,raw):heads[last].append(proof)
            first=int(labels[0][1])-1
            if first in missing:
                tail=plain(s[:labels[0].start()])
                if tail and len(tail)<600 and is_valid_reference({"text":tail}):
                    if proof:=part(u,pg+1,tail):tails[first].append(proof)
    for n,options in heads.items():
        if len(options)!=1 or len(tails[n])>1:continue
        head=options[0];tail=tails[n][0]if tails[n]else None
        if tail and tail["page"]-head["page"]not in(0,1):continue
        stem=head["text"]
        raw=stem
        if tail and not (YEAR.search(stem[-25:])and stem.endswith(".")):
            raw+=(""if re.search(r"https?://\S+$",stem)else" ")+tail["text"]
        elif tail:continue
        if not (YEAR.search(raw)or re.search(r"https?://\S+\.[a-z]{2,}(?:/|$)",raw,re.I)):continue
        if not tail and n+1 in known:continue
        if not tail and not (YEAR.search(raw[-42:])or re.search(r"https?://\S+\.\w{2,6}$",raw)):continue
        if re.search(r"\[\s*\d{1,3}\s*\]",raw[6:]):continue
        if not is_valid_reference({"text":raw}) or STOP.search(raw):continue
        k=folded(raw)
        if any(k in folded(e["text"]) or (len(k)>26 and k[:24] in folded(e["text"])) for e in entries):continue
        drop=[e for e in entries if not e.get("num") and
              any(t and t["uid"]==e["uid"] and folded(t["text"])==folded(e["text"]) for t in (head,tail))]
        entries=[e for e in entries if e not in drop]
        entries.append(dict(num=n,page=head["page"],col=0,uid=head["uid"],box=head["box"],
                       text=raw,block_review=True,block_level="mid"))
        events.append(dict(reason="printed_number_run",num=n,head=head,tail=tail,raw=raw,fragments=drop))
    return entries
