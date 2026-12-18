"""Concordant runs of text. PDF ink establishes spelling and reading order;
at least two colocated OCR members must attest to the complete run.
A run does not acquire an abstract role until both adjacent regions are accounted for.
"""
from collections import Counter
from html import unescape
from dataclasses import dataclass
from functools import cached_property
import re

from .paragraphs import compact,END
from .terms import MARKUP, term_columns
from .regions import page_view,letters,language,UNREADABLE,JUNK,UNIT

SUMMARY=re.compile(r"^(?:국문초록|한글초록|요약|국문요약|초록|abstract|summary)$",re.I)
TERMS=re.compile(r"^\W{0,5}(?:key[ -]*words?|key[ -]*terms?|주제어|주요어|핵심어|키워드|색인어)\s*(?:$|[:：|】\]∣ㅣ])",re.I)
NUMBERED=re.compile(r"^\s*(?:\d+[.)]|[Ⅰ-Ⅹ]+[.)]?)\s+")
ENDNOTE=re.compile(r"원고접수|게재승인|투고일|게재확정|논문투고|접수일|게재일|등록일|학술지|연구비|Corresponding Author",re.I)

@dataclass(frozen=True)
class Passage:
    page:object
    rows:tuple
    members:tuple
    begin:int
    end:int

    @cached_property
    def key(self):
        return "".join(r.key for r in self.rows)

    @cached_property
    def text(self):
        return compact(" ".join(r.value for r in self.rows))

    @property
    def lang(self):
        return language(self.text)

    @property
    def first(self):return self.rows[0]

    @property
    def last(self):return self.rows[-1]

    def merge(self,nxt):
        return Passage(self.page,self.rows+nxt.rows,self.members+nxt.members,self.begin,nxt.end)

    def evidence(self,kind):
        return dict(page=self.page.number,boundary=kind,members=[dict(uid=uid,channels=ch)for uid,ch in self.members],
                    rows=[r.evidence()for r in self.rows])

def rows_to_units(page):
    if page.rotation or not page.lines:return []
    parts=[r.key for r in page.lines]
    starts={};length=0
    for i,k in enumerate(parts):
        starts[length]=i
        length+=len(k)
    starts[length]=len(parts)
    ink="".join(parts)
    found={}
    for unit in page.blocks.values():
        if unit["kind"]!="Text" or len(unit["text"])<75:continue
        readings={}
        for ch,s in unit["votes"]:
            q=letters(s)
            if len(q)>=70:readings.setdefault(q,set()).add(ch)
        for q,channels in readings.items():
            if len(channels)<2:continue
            pos=ink.find(q)
            if pos not in starts or pos+len(q) not in starts or ink.find(q,pos+1)>=0:continue
            a,b=starts[pos],starts[pos+len(q)]
            rows=tuple(page.lines[a:b])
            if len(rows)<2 or not rows[0].pt or len(rows)>400:continue
            if not (max(r.pt for r in rows)<=1.18*min(r.pt for r in rows)and
                    all(not r.bad and not r.head and not UNREADABLE.search(r.value)for r in rows)):
                continue
            tested=sum(len(r.key)for r in rows if len({ch for ch,t in r.proof.items()
                        if t["uid"]==unit["uid"] and ch in channels})>=2)
            if tested<0.83*len(q):continue
            if any(not (0.55*x.pt<y.y-x.y<2.65*x.pt and (x.shares_column(y)or x.end>y.x) or
                    abs(y.y-x.y)<0.15*x.pt and -0.6*x.pt < y.x-x.end<4*x.pt)
                   for x,y in zip(rows,rows[1:])):continue
            found[a,b]=Passage(page,rows,((unit["uid"],sorted(channels)),),a,b)
    # Some channels group the byline and the abstract in a single large box.
    # A separate run within it requires a real change of type or spacing AND
    # a complete match in two members. Never infer a split by token count.
    if any(len(b["text"])>=200 and b["kind"]=="Text"for b in page.blocks.values()):
        occupied={i for a,b in found for i in range(a,b)}
        group=[]
        for i,r in enumerate(page.lines+[None]):
            body= r and i not in occupied and not (r.bad or r.head or UNREADABLE.search(r.value))
            if group:
                prev=group[-1]
                if not (body and 0.94*prev.pt<=r.pt<=1.06*prev.pt and prev.shares_column(r)
                    and 0.55*prev.pt<r.y-prev.y<2.45*prev.pt):
                    if len(group)>=3:
                        keys="".join(row.key for row in group)
                        if len(keys)>=125:
                            linked=Counter(v["uid"]for row in group for v in row.proof.values())
                            for uid,n in linked.most_common(2):
                                block=page.blocks[uid]
                                if n<len(group)*1.7 or block["kind"]!="Text":continue
                                votes=sorted({ch for ch,t in block["votes"]if keys in letters(t)})
                                if len(votes)<2:continue
                                a=i-len(group)
                                found[a,i]=Passage(page,tuple(group),((uid,votes),),a,i)
                                break
                    group=[]
            if body:group.append(r)
    return [found[k]for k in sorted(found)]

def passages(units):
    result=[]
    for r in units:
        if result:
            left=result[-1]
            if (left.page is r.page and left.end==r.begin and left.lang==r.lang
                and abs(r.first.pt-left.last.pt)<0.07*left.last.pt and r.first.shares_column(left.last)
                and 0.5*left.last.pt<r.first.y-left.last.y<2.65*left.last.pt
                and not TERMS.match(r.text)and not NUMBERED.match(r.text)):
                result[-1]=left.merge(r)
                continue
        result.append(r)
    return result

def body_of(r):
    if len(r.key)<145 or len(r.rows)<4 or not r.lang:return False
    if r.lang=="lat" and not (r.text[0].isupper() and len(re.findall(r"\b[a-z]{2,}",r.text))>=15):return False
    if r.lang=="ko"and len(re.findall("[가-힣]",r.text))<55:return False
    return bool(END.search(r.text) and not (NUMBERED.match(r.text) or JUNK.search(r.text)
                    or ENDNOTE.search(r.text) or TERMS.match(r.text)
                    or any(TERMS.match(x.raw)for x in r.rows)))

def upper(r,base):
    prior=r.page.lines[max(0,r.begin-17):r.begin]
    earlier=[x for x in prior if SUMMARY.fullmatch(x.key) and x.y+0.5*x.pt<r.first.y]
    field="title_en"if r.lang=="lat"else "title"
    title=letters((base.get(field)or{}).get("value"))
    printed="".join(x.key for x in prior)
    if earlier:return "label",earlier[-1:]
    if len(title)>=8 and title in printed and any(x.head for x in prior):
        return "heading",prior
    if r.lang=="lat":
        headings=[x for x in prior if x.head>=2 and x.lang=="lat" and len(x.proof)>=2 and x.pt>=1.22*r.first.pt]
        if (headings and sum(len(x.key) for x in headings)>=24
            and any(UNIT.search(t.raw) and t.y>headings[-1].y for t in prior)
            and len([t for t in prior if t.y>headings[-1].y and t.pt>r.first.pt and t.lang=="lat"])>=1):
            return "credit_heading",prior
    return None,[]

def following(doc,r):
    page=r.page
    after=page.lines[r.end:r.end+10]
    def stop(rows):
        for i,s in enumerate(rows):
            if s.margin>=2 or len(s.key)<2 or s.key.isdecimal():continue
            cells=term_columns(rows[i:i+4])
            if cells:
                left,right,_=cells
                return "term_columns",left+right
            if TERMS.match(s.raw) and len(s.proof)>=1:return "terms",rows[i:i+5]
            if s.key=="key"and len(rows)>i+1 and rows[i+1].key.startswith("word"):
                return "terms",rows[i:i+9]
            break
        return "",[]
    end,body=stop(after)
    if end:return end,body,[]
    if not all(x.margin>=2 or x.key.isdecimal()or x.y>0.91*page.height and len(x.key)<10 for x in after):
        return "",[],[]
    n=page.number+1
    if str(n)not in doc["pages"]:return "",[],[]
    nxt=page_view(doc,n)
    furniture=[]
    for i,s in enumerate(nxt.lines[:7]):
        if TERMS.match(s.raw) or s.key=="key":
            end,body=stop(nxt.lines[i:i+10])
            if end and s.y<0.31*nxt.height:return end,body,furniture
        if s.margin>=2 or s.key.isdecimal()or s.y<0.15*nxt.height and s.pt<=1.12*r.last.pt:
            furniture.append(s)
        else:break
    return "",[],[]

def preamble(r,text):
    """Check every discarded token against the byline in front of the body.
    Table-cell reading order can differ from PDF order. Do not admit any prose."""
    if r.lang!="lat" or r.begin<2:return
    earlier=[]
    for row in reversed(r.page.lines[:r.begin]):
        if row.margin>=2 or row.head>=2 or row.label or row.pt>1.28*r.first.pt:break
        if not row.key.isdigit() and len(re.findall(r"\b[a-z]{2,}",row.raw))>=5:return
        if row.key and not row.key.isdecimal():earlier.insert(0,row)
    if not earlier or r.first.y-earlier[-1].y<2.75*r.first.pt:return
    block=" ".join(row.raw for row in earlier)
    if not UNIT.search(block):return
    # The first characters of the printed passage must follow the address
    # exactly. Bind all omitted names and words even if split among columns.
    seed=r.text[:18].strip()
    if not seed or text.count(seed)!=1:return
    omitted=text.split(seed,1)[0]
    raw=unescape(re.sub(r"<[^<>]*>"," ",omitted)).replace(r"\dagger"," ")
    if re.search(r"[가-힣]",raw):return
    def words(s):
        return Counter(re.findall(r"[a-zà-ž]+",s.casefold()))
    tokens=words(raw)
    if not tokens or tokens-words(block):return
    return earlier

def adjacent_owner(doc,r,suffix):
    """Bind the entire surplus to a page number or the start of a different object."""
    if suffix.isdecimal() and len(suffix)<5:
        for row in r.page.lines[r.end:]:
            if row.key==suffix and row.y>=0.85*r.page.height and len(row.proof)>=2:
                return [row]
    if len(suffix)<9 or str(r.page.number+1) not in doc["pages"]:return
    later=page_view(doc,r.page.number+1)
    rows=[]
    for row in later.lines[:12]:
        if not rows:
            if row.margin>=2 or row.key.isdecimal():continue
            if not re.match(r"^[\s<〈【\[]*(?:부록|별첨|첨부|appendix)\b",row.raw,re.I):return
        if len(row.proof)<2:return
        rows.append(row)
        if suffix=="".join(x.key for x in rows):return rows

def different_object(doc,r,text,tail):
    """Another detected object owns the incumbent value, after a complete captioned summary."""
    key=letters(text)
    if len(key)<120 or not tail:return
    if re.fullmatch(r"\s*<table\b.*?</table>\s*",text,re.I|re.S):
        n=r.page.number+1
        if str(n)not in doc["pages"]:return
        other=page_view(doc,n)
        for block in other.blocks.values():
            if block["kind"]!="Table":continue
            cells=letters(MARKUP.sub("",text))
            readings={ch:letters(MARKUP.sub("",v))for ch,v in block["votes"]}
            votes=sorted(ch for ch,s in readings.items()if s==cells)
            rows=text.lower().count("<tr")
            structure=sorted({ch for ch,s in block["votes"] if rows>=3 and s.lower().count("<tr")==rows
                and len(cells)>=100 and readings[ch].startswith(cells[:24])and readings[ch].endswith(cells[-24:])})
            if votes and len(structure)>=2:
                return dict(kind="table",uid=block["uid"],box=block["box"],page=n,votes=votes,structure=structure)
    if r.lang!="ko" or r.page.number>2 or r.key[:20]in key or r.key[-20:]in key:return
    following=[row for row in r.page.lines[r.end+1:] if row.y>tail[0].y+2*tail[0].pt]
    markers=[row for row in following[:4] if NUMBERED.match(row.raw) and row.pt>r.last.pt*1.15]
    if len(markers)!=1:return
    title=markers[0]
    for row in following[:4]:
        if (row.x<=title.end or abs(row.y-title.y)>title.pt or len(row.proof)<2 or
            len(row.key)<12 or not key.startswith(row.key)):continue
        lane=[x for x in following if x.y>=row.y and x.x>title.end and x.shares_column(row)]
        proven=[]
        for x in lane:
            if len(x.proof)<2 or not key.startswith("".join(z.key for z in proven)+x.key):break
            proven.append(x)
        if sum(len(x.key)for x in proven)>=70 and len(proven)>=3:
            return dict(kind="next_section",page=row.page,rows=[x.evidence()for x in [title]+proven])

def envelope(doc,base,r,field):
    start,prior=upper(r,base)
    if not start:return
    end,tail,furniture=following(doc,r)
    if not end:return
    old=base.get(field)or{}
    text=old.get("value")or""
    key=letters(text)
    extra={}
    if key==r.key:
        if not (start=="label" and re.match(r"^\s*[■▣□]\s+",text)
              and any(re.match(r"^\s*[■▣□]",row.raw)for row in prior)):return
        reason="caption_ornament"
    elif key and key.count(r.key)==1:
        prefix,suffix=key.split(r.key)
        if not prefix and not suffix:return
        if prefix:
            earlier=preamble(r,text)
            if not earlier:return
            prior=earlier
        if suffix:
            terms="".join(x.key for x in tail)
            mark="".join(x.key for x in furniture)
            if end=="term_columns" and (suffix not in terms or min(len(row.proof)for row in tail)<2):
                # An OCR spelling may differ within the VALUES. Verify membership of
                # the exact surplus in two members, never copy their letters as PDF.
                ids=set.intersection(*({x["uid"]for x in row.proof.values()}for row in tail))
                blocks=page_view(doc,tail[0].page).blocks
                support={k:uid for uid in sorted(ids) for k,t in blocks[uid]["votes"] if letters(t).startswith("keywords"+suffix)}
                if len(suffix)>=12 and len(support)>=2:
                    terms=suffix
                    extra["owner_votes"]=support
                elif min(len(row.proof)for row in tail)<2:return
            if len(suffix)<5 or not (suffix in terms or suffix in mark or (
                len(suffix)>=12 and re.fullmatch("[가-힣0-9]+",suffix)
                and suffix==re.sub("[^가-힣0-9]","",mark))):
                owner=adjacent_owner(doc,r,suffix)
                if not owner:return
                extra["owner"]=[x.evidence()for x in owner]
        reason="exclude_surroundings"
    elif not key:
        if r.lang!=("lat" if field.endswith("_en")else "ko"):return
        if len(r.key)<240:return
        reason="labelled_paragraph"
    elif field=="abstract" and r.lang=="ko" and language(text)=="lat" and start=="label":
        other=letters((base.get("abstract_en")or{}).get("value"))
        if len(other)<80 or other not in key:return
        reason="parallel_summary"
    elif start=="label" and r.lang==("lat"if field.endswith("_en")else "ko") and old.get("page")==r.page.number:
        found=different_object(doc,r,text,tail)
        if not found:return
        extra["owner"]=found
        reason="wrong_object"
    else:return
    ev=r.evidence(reason)
    ev.update(extra)
    ev.update(start=start,prior=[row.evidence()for row in prior],stop=[row.evidence()for row in tail],
        running=[row.evidence()for row in furniture])
    channels=sorted(set.intersection(*(set(x[1]) for x in r.members)))
    uid=r.members[0][0] if len(r.members)==1 else None
    value=dict(value=r.text,page=r.page.number,box=r.page.coordinate(r.rows),uid=uid,
            confidence=dict(level="high" if len(channels)>=3 else "mid",source="printed_passage"),
            evidence=dict(source="printed_passage",rows=[x.id for x in r.rows],
                          units=[t[0]for t in r.members],channels=channels))
    return dict(before=base.get(field),after=value,evidence=ev,switch="paragraph_edges",reason=reason)

def locate_units(doc):
    return [r for n in sorted(map(int,doc["pages"]))for r in rows_to_units(page_view(doc,n))]

def closed(doc,base,units):
    options=[]
    for r in passages(units):
        if not body_of(r):continue
        for f in ("abstract","abstract_en"):
            if found:=envelope(doc,base,r,f):options.append((f,found))
    counts=Counter(f for f,_ in options)
    return {f:t for f,t in options if counts[f]==1}
