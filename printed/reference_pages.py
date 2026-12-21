"""Article-local printed reference rows, geometric flow and saved OCR attestation."""
from dataclasses import dataclass
import re
import unicodedata

from layoutx import printed_geometry as page_geometry

VERSION="reference_pages_v1"


def plain(s):
    text=unicodedata.normalize("NFKC",str(s or "").replace("ㆍ","·"))
    text=re.sub(r"(?i)</?(?:sub|sup|i|em|b|strong|span)>|\\(?:text|mathrm|mathbf|textsuperscript)\b","",text)
    text=re.sub(r"(?i)(?:[|\s]+(?:PUBMED|CROSSREF|FULL TEXT|Google Scholar|WWW\.KCI\.GO\.KR))+\s*[|]*\s*$","",text)
    return " ".join(text.replace("\uf613"," ").replace("\u00ad","").split())


def key(s):
    return "".join(c for c in plain(s).casefold()if c.isalnum())


def _physical(page):
    width,height=page.rect.width,page.rect.height
    ls=page_geometry.page_lines(page)
    original=ls
    if (sum(bool(re.fullmatch(r"""[,.“”‘’「」\s·'-]+""", v.text)) for v in ls)>=5
            or any(re.search(r"[가-힣]{15}|[『』]",v.text)for v in ls)):
        ls=page_geometry._reorder_printed(page,ls)
    lefts=[r for r in original if .38*width<r.box[2]<.507*width and r.box[0]<.31*width]
    rights=[r for r in original if .493*width<r.box[0]<.65*width and r.box[2]>.67*width]
    aligned=sum(any(abs(l.baseline-r.baseline)<.62*l.size for r in rights) for l in lefts)
    center=width/2
    if aligned>=2 or (len(lefts)>=6 and len(rights)>=6):
        cols=[[],[]]
        for item in ls:
            if item.box[0]<.36*width and item.box[2]>.69*width:
                a=[s for s in item.spans if s.text.strip() and s.box[0]<center]
                b=[s for s in item.spans if s.text.strip() and s.box[0]>=center]
                if a and b and min(v.box[0]for v in b)-max(v.box[2]for v in a)>.014*width:
                    for k,sign in enumerate((False,True)):
                        part=page_geometry.line([s for s in item.spans if (s.box[0]>=center)==sign])
                        if part:
                            cols[k].append(part)
                    continue
            cols[int(item.box[0]>=center)].append(item)
    else:
        cols=[ls]
    data=[]
    for k,col in enumerate(cols):
        out=[]
        for v in page_geometry.join_row_fragments(col,width,prose=True):
            if not key(v.text):
                continue
            x,y,z,b=v.box
            if out and (v.text==out[-1]["text"] and abs(y-out[-1]["box"][1])<.4
                        and abs(x-out[-1]["box"][0])<.4):
                continue
            record=v.record()
            record["col"]=k
            out.append(record)
        data.append(out)
    return dict(width=round(width,2),height=round(height,2),columns=data)


def inspect_page(pdf,units,n):
    page=pdf[n-1]
    band=_physical(page)
    channel=page_geometry.ocr_sources(units(n))
    band["ocr"]={k:[[uid,key(t)]for uid,t in v if t]for k,v in channel.items()}
    band["stream"]=key(page.get_text())
    return band


def _index(records):
    text=[];offset=[];pos=0
    for r in records:
        v=key(r["text"])
        offset.append((pos,pos+len(v)))
        text.append(v);pos+=len(v)
    return "".join(text),offset


def _occurrences(text,needle):
    pos=0
    while needle and (idx:=text.find(needle,pos))!=-1:
        yield idx
        pos=idx+len(needle)


def _OCR_index(records):
    total=0;text=[];parts=[]
    for uid,t in records:
        parts.append((uid,total,total+len(t)))
        text.append(t)
        total+=len(t)
    return "".join(text),parts


class Flow:
    def __init__(self,count,load,article_text=None,style_reader=None,read_units=None,scan_reader=None,trace_reader=None):
        self.trace_reader=trace_reader
        self.paint_spans={}
        self.read_units=read_units
        self.scan_reader=scan_reader
        self.word_channels={}
        self.word_index=None
        self.style_reader=style_reader
        self.styles={}
        self.article_text=article_text
        self._spelling=None
        self.count=count
        self.load=load
        self.pages={}
        self.indices={}
        self.channels={}

    def paint(self,n):
        """Text draw runs retain style boundaries when font names coincide."""
        if not self.trace_reader:return []
        if n not in self.paint_spans:self.paint_spans[n]=self.trace_reader(n)
        return self.paint_spans[n]

    def words(self,n):
        """Raw word spacing remains separate from the alphanumeric geometry index."""
        if n not in self.word_channels:
            segments=page_geometry.ocr_sources(self.read_units(n)) if self.read_units else {}
            self.word_channels[n]={k:[(uid,plain(s))for uid,s in parts]for k,parts in segments.items()}
        return self.word_channels[n]

    def style(self,n):
        if not self.style_reader:return []
        if n not in self.styles:self.styles[n]=self.style_reader(n)
        return self.styles[n]

    def spelling(self):
        if self._spelling is None:
            self._spelling=self.article_text() if self.article_text else {}
        return self._spelling

    def at(self,n):
        if n not in self.pages:
            self.pages[n]=self.load(n)
        return self.pages[n]

    def column(self,n,c):
        ident=(n,c)
        if ident not in self.indices:
            rows=self.at(n)["columns"][c]
            stream,offset=_index(rows)
            self.indices[ident]=(rows,stream,offset)
        return self.indices[ident]

    def ocr(self,n,needle):
        if n not in self.channels:
            self.channels[n]={name:_OCR_index(parts)for name,parts in self.at(n)["ocr"].items()}
        hits={}
        for name,(stream,parts)in self.channels[n].items():
            pos=stream.find(needle)
            if pos!=-1 and needle:
                hits[name]=[uid for uid,a,b in parts if a<pos+len(needle) and b>pos]
        return hits

    def locate(self,n,needle):
        if not needle or not n or not 1<=n<=self.count:
            return
        found=[]
        for c in range(len(self.at(n)["columns"])):
            rows,stream,offset=self.column(n,c)
            for idx in _occurrences(stream,needle):
                touched=[j for j,(a,b)in enumerate(offset)if a<idx+len(needle)and b>idx]
                first,last=touched[0],touched[-1]
                found.append((c,first,last,idx-offset[first][0],offset[last][1]-idx-len(needle)))
        if len(found)==1:
            return found[0]

    def witness(self,n,phrase):
        t=key(phrase)
        if not t or not n or not 1<=n<=self.count:
            return
        where=self.locate(n,t)
        if where:
            c,a,b,left,right=where
            rows=self.column(n,c)[0][a:b+1]
            return dict(page=n,column=c,rows=rows,left=left,right=right,mode="rows",ocr=self.ocr(n,t))
        if self.at(n)["stream"].count(t)==1:
            return dict(page=n,mode="pdf_stream",ocr=self.ocr(n,t))


    def across(self,n,phrase):
        """An exact stored entry can span a column or a page even with a complete raw."""
        text=key(phrase)
        if len(text)<32:
            return
        prefix=self.locate(n,text[:16])
        if not prefix:
            return
        c,a,_,left,_=prefix
        if left>5:
            return
        rows=self.column(n,c)[0]
        head=""
        for i in range(a,min(a+16,len(rows))):
            s=key(rows[i]["text"])
            head+=s[left:] if i==a else s
            if len(head)>=len(text) or not text.startswith(head):
                break
            if i+1<len(rows)and text.startswith(head+key(rows[i+1]["text"])):
                continue
            carry=self.carry(n,head)
            if not carry or carry["style"]=="row":
                continue
            tail=""
            for j,item in enumerate(carry["tail"]):
                tail+=key(item["text"])
                if head+tail==text:
                    m=carry["last_page"]
                    return dict(carry,tail=carry["tail"][:j+1],mode="intact_across",
                                ocr_first=self.ocr(n,head),ocr_tail=self.ocr(m,tail),
                                full_text=plain(phrase))
                if not text.startswith(head+tail):
                    break

    def serial_panels(self,n,phrase,pages):
        """Look forward from a unique entry beginning. Yield only a bounded page range."""
        text=key(phrase)
        p=key(pages)
        if len(text)<26 or not p or len(p)<3:
            return
        where=self.locate(n,text[:18])
        if not where:
            return
        c,a,b,left,_=where
        if left:
            return
        lines=self.column(n,c)[0]
        body=[];start=lines[a];continued_byline=False
        for i in range(a,min(a+14,len(lines))):
            t=lines[i]
            if abs(t["size"]-start["size"])>1.15:
                return
            if i>a and re.search(
                    r"^(?:\[\d+\]|\d+[.)]\s+\D|.{2,36}\s*\((?:19|20)\d\d[a-z]?\)\.\s+)",t["text"]):
                # An indented final credit line often contains the year. It must be
                # an exact continuation of the stored credit through that year.
                last=re.match(r"^.{2,36}\s*\((?:19|20)\d\d[a-z]?\)\.\s+",t["text"])
                if (not last or t["box"][0]<start["box"][0]+.7*start["size"]
                        or re.search(r"\((?:19|20)\d\d[a-z]?\)"," ".join(u["text"]for u in body))
                        or not text.startswith(key(" ".join(u["text"]for u in body)+last[0]))):
                    return
                continued_byline=True
            if i>a and t["baseline"]-body[-1]["baseline"]>start["size"]*2.6:
                return
            body.append(t)
            z=key("".join(v["text"]for v in body))
            if len(z)>len(text)+140:
                return
            if z.endswith(p) or re.search(p+r"(?:doi|https?://|https|www)",z):
                yield body[:],[],dict(page=n,column=c,mode="verified_rows",continued_byline=continued_byline,rows=body[:])
                return
            if i+1==len(lines) or lines[i+1]["baseline"]-t["baseline"]>t["size"]*2.4:
                carry=self.carry(n,z)
                if not carry or carry["style"]=="row":
                    return
                rest=[]
                for r in carry["tail"]:
                    rest.append(r)
                    z+=key(r["text"])
                    if z.endswith(p) or re.search(p+r"(?:doi|https|www)",z):
                        yield body[:],rest[:],dict(carry,tail=rest[:],mode="verified_across",continued_byline=continued_byline)
                        return
                return


    def carry(self,n,raw):
        """Read only the immediate hanging-indented continuation in physical reading order."""
        where=self.locate(n,key(raw))
        if not where:
            return
        c,a,b,lead,trail=where
        if trail or lead>5:
            return
        rows=self.column(n,c)[0]
        anchor=rows[a];last=rows[b]
        sz=last["size"]
        current=self.at(n)
        if (not 4<sz<18 or len(rows)<3 or
                any(abs(x["size"]-sz)>.85 for x in rows[a:b+1])):
            return
        x0=anchor["box"][0]
        m=n
        idx=c
        tail=rows[b+1:]
        style="row"
        limit=2.3*sz
        if tail and re.match(r"^(?:\[\d+\]|\d+[.)])\s*[^\W\d_]",tail[0]["text"]):
            return
        if (not tail or tail[0]["baseline"]-last["baseline"]>limit
                or last["baseline"]>.82*current["height"] and
                (tail[0]["baseline"]>.91*current["height"] or abs(tail[0]["size"]-sz)>1.0)):
            if any(abs(r["size"]-sz)<.45 and r["baseline"]<.90*current["height"] and
                   len(key(r["text"]))>15 and not re.match(r"https?://|www\.",r["text"])for r in tail):
                return
            if c+1<len(current["columns"]):
                idx+=1;style="column"
            elif n<self.count and last["baseline"]>.68*current["height"]:
                m+=1;idx=0;style="page"
            else:
                return
            tail=self.column(m,idx)[0]
            page=self.at(m)
            # Two-line running title on the outer margin with a smaller left indent below.
            if (len(tail)>2 and tail[0]["baseline"]<.16*page["height"] and
                    " / "in tail[0]["text"] and tail[0]["box"][0]>.5*page["width"] and
                    tail[1]["box"][0]>.5*page["width"] and tail[2]["box"][0]<.35*page["width"]
                    and tail[2]["baseline"]-tail[1]["baseline"]>2.25*sz):
                tail=tail[2:]
            # Skip running heads. Never skip an intervening body line.
            while tail:
                t=tail[0]
                if re.match(r"^(?:\[\d+\]|\d+[.)])\s*[^\W\d_]",t["text"]):
                    return
                if (t["baseline"]<.09*page["height"]or
                        t["baseline"]<.19*page["height"]and
                        (abs(t["size"]-sz)>.54 or re.search(r"(?i)^\d+\b|^vol\.|\bjournal of\b.+\bno\.",t["text"])
                          or len(tail)>1 and tail[1]["baseline"]-t["baseline"]>2.2*sz)):
                    tail=tail[1:]
                    continue
                break
            if not tail or tail[0]["baseline"]>.31*page["height"]:
                return
        if not tail:
            return
        first=tail[0]
        if re.match(r"^\((?:19|20)\d{2}[a-z]?\)\s*[.,]",first["text"]):
            return
        start=first["box"][0]
        if abs(first["size"]-sz)>.65 or first["baseline"]==last["baseline"] and style=="row":
            return
        if style=="row" and start<x0+.35*sz and not (
                b>a and abs(start-last["box"][0])<.45*sz and start>x0):
            return
        # The next hanging-indent reset, a change of type or a new item ends the carry.
        band=[]
        for t in tail:
            text=plain(t["text"])
            if (abs(t["size"]-sz)>.85 or t["box"][0]<start-.54*sz
                    or band and (t["baseline"]-band[-1]["baseline"]>limit or
                                abs(t["box"][0]-start)>1.6*sz)
                    or re.match(r"(?i)^\[?\d{1,3}(?:\]|\.(?!\d))\s+[^\W\d_]|^(?:https?://|www\.|received\b|accepted\b|doi:|게재|접수|심사|abstract\b|원고접수)",text)
                    or re.search(r"^(?:[가-힣]{2,4}(?:[,·\s]+[가-힣]{2,5})*|[A-Z][a-z'-]+, [A-Z]\.).{0,28}\s*\((?:19|20)\d\d[a-z]?\)",text)):
                break
            band.append(t)
        if not band:
            return
        return dict(style=style,first_page=n,first_column=c,first=rows[a:b+1],
                    last_page=m,last_column=idx,tail=band)


def scan_region(page,size,unit):
    import fitz
    if not size or min(size)<=0 or not unit.get("box") or len(unit["box"])!=4:
        return
    w,h=page.rect.width,page.rect.height
    if abs((size[0]/size[1])/(w/h)-1)>.02:return
    rect=fitz.Rect(*(x*full/grid for x,full,grid in zip(unit["box"],[w,h,w,h],list(size)*2)))
    if (rect.x0<.075*w or rect.x1>.97*w or rect.y0<.1*h or rect.y1>.96*h
            or not .4*w<rect.width<.84*w or not .01*h<rect.height<.065*h):
        return
    px=page.get_pixmap(matrix=fitz.Matrix(1.6,1.6),clip=rect,
                       colorspace=fitz.csGRAY,alpha=False)
    ink=px.samples
    if not ink or not .018<sum(v<160 for v in ink)/len(ink)<.38:return
    occupied=[i for i in range(px.height) if
              sum(v<160 for v in ink[i*px.stride:i*px.stride+px.width])>=4]
    bands=[]
    for y in occupied:
        if not bands or y-bands[-1][-1]>3:bands.append([y])
        else:bands[-1].append(y)
    if not 1<=len(bands)<=2 or min(len(a)for a in bands)<5:return
    return dict(box=[round(x,2)for x in rect],width=px.width,height=px.height,
                ink_rows=[(a[0],a[-1])for a in bands],uid=unit["uid"])


def draw_runs(page):
    return [(plain("".join(chr(c[0]) for c in s["chars"] if 0<=c[0]<=0x10ffff)),
             s["font"],[round(v,2) for v in s["bbox"]]) for s in page.get_texttrace()
             if s["dir"][0]>.98 and s["chars"] and s["type"] in (0,1)]


def build(article):
    from printed.reference_style import faces
    return Flow(article.count,lambda n:inspect_page(article.pdf,article.units,n),
                lambda:{page.number+1:page.get_text() for page in article.pdf},
                lambda n:faces(article.pdf[n-1]),article.units,
                lambda n,u:scan_region(article.pdf[n-1],article.page_size(n),u) if article.page_size else None,
                lambda n:draw_runs(article.pdf[n-1]))

