"""Page-level boundaries between a running imprint and references with missing OCR breaks."""
import re
import unicodedata

from .bibliography import key, YEAR, details, on_page
from .links import _START, plain
FOLIO="reference_running_imprint"
FUSED="reference_printed_rows"
DATE="reference_date_position"
_OUTER=re.compile(r"(?i)^([^\n\d「『“”]{3,90}\s*[., ]\s*(?:19|20)\d\d\s+Vol[. ]*\d{1,4}\s*[, ]+\s*No[. ]*\d{1,4}[. ]*)\s*(?=[^\s])")
_INVALID=re.compile(r"(?i)^(?:[a-z]+ (?![A-Z])|Available\b|Retrieved\b|http|doi\b|Source\b|Vol\.|Journal of\b|on\b|from\b|In:\s|\d+\s*권|검색일|자료|참고문헌|접속일|수정일|제\d+호)")
def positions(text):
    for i,v in enumerate(text):
        for x in unicodedata.normalize("NFKC",v).casefold():
            if x.isalnum():yield i

def remove_margin(s,n,flow):
    m=_OUTER.match(s)
    if not m:return
    prefix=key(m[1]);tail=s[m.end():]
    if not _START.match(tail)or len(key(tail))<20:return
    proof=[]
    for p in (n,n-1 if n>1 else n+1):
        if p<1 or p>flow.count:return
        page=flow.at(p)
        rows=[r for col in page["columns"] for r in col]
        hit=next((r for r in rows if (r["box"][1]>.89*page["height"]or r["box"][3]<.1*page["height"])
                  and key(r["text"])==prefix),None)
        if not hit:return
        if p==n:
            lead=next((r for r in rows if key(r["text"]).startswith(key(tail)[:14])),None)
            if not lead or abs(lead["box"][1]-hit["box"][1])<.06*page["height"]:return
        proof.append(dict(page=p,box=hit["box"],text=hit["text"]))
    return tail,dict(removed=s[:m.end()],rows=proof,entry=lead["box"])

def byline(s):
    m=_START.match(s)
    if not m or _INVALID.match(s)or not re.search(r"[^\W\d_]",m[1]):return
    if not re.match(r"[A-Z가-힣一-鿿À-Ž]|(?:van|de|von|del)\b",m[1]):return
    if len(m[1])>70 and ","not in m[1]:return
    return m

def fused(text,band):
    """Cut on an actual line start in the same column with a matching prior line ending."""
    if "\n"in text or len(text)>1400 or len(text)<36:return
    if not byline(text) or len(YEAR.findall(text))<2:return
    token=key(text)
    offsets=list(positions(text))
    if len(token)!=len(offsets):return
    page=band()
    cuts={}
    for c,col in enumerate(page["columns"]):
        for j in range(1,len(col)):
            q=col[j]
            lead=key(q["text"])
            if len(lead)<10:continue
            pos=token.find(lead[:10])
            if pos<15 or pos+13>=len(token)or token.find(lead[:10],pos+1)!=-1:continue
            idx=offsets[pos]
            if not re.search(r"""(?:[.。)）』」!?]|\d{1,4}[-–~]\d{1,4})\s*$""",text[:idx]):continue
            right=text[idx:]
            if not byline(right)or not re.search(r"[.,，(（]\s*(?:1[789]|20)\d\d",right[:176]):continue
            cuts[idx]=(c,j)
    if not cuts:return
    separators=[0]+sorted(cuts)+[len(text)]
    parts=[text[i:j].strip()for i,j in zip(separators,separators[1:])]
    types=[details(s) for s in parts]
    if not all(types):return
    joins=[]
    for j,idx in enumerate(separators[1:-1]):
        left,right=parts[j:j+2]
        c,k=cuts[idx]
        q=page["columns"][c][k]
        if not (proof:=on_page(page,left,right)):return
        if (proof["pdf"]["column"],proof["pdf"]["following"])!=(c,k):return
        last=proof["pdf"]["before_box"]
        if abs(q["box"][0]-last[0])>.65*q["size"]:return
        if not proof["pdf"]["whole"] and key(left)[:18]not in key("".join(v['text']for v in page['columns'][c][proof["pdf"]["prior"]:k])):return
        joins.append(dict(at=j+1,offset=idx,types=types[j:j+2],members=proof))
    if key(text)!="".join(key(t)for t in parts):raise ValueError("incomplete reference segmentation")
    return parts,joins


def date_position(r,flow):
    """Only an author/date slot can override a year inside a locator or a quoted work."""
    original=r.get("raw")or ""
    if (not original or r.get("num")is not None or r.get("style")=="footnote"
            or "\n"in original or r.get("manual") or r.get("source_review")):return
    text=plain(original)
    if not (m:=byline(text)):return
    credit,year,suffix=m.groups()
    if not key(credit)or key(credit)!=key(plain(r.get("authors_raw"))):return
    old=str(r.get("year")or"")[:4]
    if old==year or not old.isdigit()or len(old)!=4:return
    body=text[m.end():].strip()
    if not re.match(r"^(?:[).,，）:]|\s)",body) or _OUTER.match(text):return
    if re.search(r"(?i)(?:\b(?:vol|issue|no)\b\.?\s*\d|\bdoi\b|[가-힣]+(?:시행|호|개정))",credit):return
    competing=re.escape(old)
    if re.search(r"(?i)(?:\btranslat(?:ed|or|ion)\b|\b(?:reprint|edition)\b|(?:공역|번역|옮김|[가-힣]\s*역)[, .(]|[)]\s*역\b)",body):
        return
    if any(body.count(l)!=body.count(r) for l,r in ("“”","『』","「」")):return
    if re.search(r"(?i)(?:https?://|\b(?:doi|arxiv)\b).{0,260}"+competing,body) and not re.search(r"\.\s*[가-힣]{2,6}[.,]\s*"+competing+r"[.,]\s*[“『]",body):
        role="locator"
    elif re.search(r"(?:\d{1,5}\s*[-~−–—]\s*"+competing+r"|"+competing+r"\s*[-~−–—]\s*\d{1,5})\s*[.)]?\s*$",body):
        role="page_range"
    elif any(old in m[1] for rx in (r"「([^「」]{3,420})」",r"『([^『』]{3,420})』",
            r"“([^“”]{3,420})”",r'"([^"]{3,420})"',r"\*([^*]{3,420})\*")
            for m in re.finditer(rx,body)):
        role="quoted_work"
    elif old in str(r.get("title")or"") and re.search(r"\d{1,4}\s*[-~−–—]\s*\d{1,4}\.?\s*$",body):
        role="within_title"
    else:return
    # A second author/date sequence is a segmentation risk, not evidence for replacing a field.
    if re.search(r"""[.。]\s*(?:[가-힣]{2,5}(?:[·,]\s*[가-힣]{2,5})*|[A-Z][a-z]{2,18},\s*[A-Z][^"“]{0,15})[., (]+"""+competing,body):
        return
    n=r["page"];token=key(text[:m.end()])+key(body)[:10]
    if len(token)<12:return
    where=flow.locate(n,token)
    if not where or where[3]>1:return
    c,first,last,_,right=where
    votes=flow.ocr(n,token)
    if not votes:return
    rows=flow.column(n,c)[0][first:last+1]
    return year,dict(uid=r["uid"],page=n,role=role,before=r["year"],after=year,
                      byline=text[:m.end()],rows=[v["box"]for v in rows],ocr=votes)
