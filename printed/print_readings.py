"""Non-mutating second readings for explicitly frozen text.

These suggestions are deliberately not part of project() or the reported winners.
No write, comparison service, reference table or corpus lookup.
"""
from collections import defaultdict
import re
import unicodedata as ud

from layoutx.printed_geometry import key, ocr_sources

RULES=("decimal_ink_in_blank","mathematical_zero_advance")
FIELDS=("title","title_en","abstract","abstract_en")


def _font_digit(page,face,gid):
    """Require exactly one embedded font buffer with that glyph, no inferred number."""
    import fitz
    bare=lambda v:re.sub(r"^[A-Z]{6}\+","",v).lower().replace(" ","")
    known=[]
    for xref,_,_,font,*_ in page.get_fonts():
        if xref<=0 or bare(face)!=bare(font):continue
        try:
            buffer=page.parent.extract_font(xref)[3]
            if not buffer:continue
            characters=fitz.Font(fontbuffer=buffer)
            inverse=[chr(c)for c in characters.valid_codepoints() if c and characters.has_glyph(c)==gid]
        except (RuntimeError,ValueError,TypeError):return
        if len(inverse)!=1 or inverse[0]not in "0123456789":return
        known.append((xref,inverse[0]))
    if len(known)==1:return known[0]


def _visible(page,box):
    import fitz
    x0,y0,x1,y1=box
    w=x1-x0;ht=y1-y0
    if min(w,ht)<1:return False
    tile=page.get_pixmap(matrix=fitz.Matrix(4,4),colorspace=fitz.csGRAY,
                          clip=fitz.Rect(x0+w*.08,y0+ht*.06,x1-w*.08,y1-ht*.07),alpha=False)
    pixels=tile.samples
    return bool(pixels) and .06<sum(v<156 for v in pixels)/len(pixels)<.77


def _normalized(s):
    t=ud.normalize("NFKC",s or "")
    t=re.sub(r"\\mu(?![a-z])","μ",t)
    t=re.sub(r"\\(?:text|mathrm|mathbf|mathit)(?![a-z])","",t)
    return "".join(c for c in t.replace("−","-").casefold()if c.isalnum() or c in ".-")


def _sources(units,before,after):
    expected=_normalized(after)
    if len(expected)<14:return {}
    hits={}
    for ch,group in ocr_sources(units).items():
        for uid,s in group:
            t=_normalized(s)
            if t.count(expected)==1 and _normalized(before) not in t:
                hits[ch]=uid
                break
    return hits


def _atoms(page,row):
    x0,_,x1,_=row.box
    a=[]
    for run in page.get_texttrace():
        if run["type"]not in (0,1)or run["opacity"]<=.85 or run["dir"][0]<.99:continue
        for c,gid,(x,y),b in run['chars']:
            if x0-.5<=x<x1+.5 and abs(y-row.baseline)<.42*row.size:
                a.append((chr(c),gid,x,y,b,run["font"]))
    return sorted(a,key=lambda t:t[2])


def _decimal(page,row):
    a=_atoms(page,row);s="".join(t[0]for t in a)
    if key(s)!=key(row.text):return
    candidates=list(re.finditer(r"(?<![\d.])\d{1,4}(\. )(?=-[A-Za-z]{1,6}\b)",s))
    if len(candidates)!=1:return
    match=candidates[0];i=match.end()-1
    _,gid,x,y,box,face=a[i]
    if gid<=0 or a[i-1][5]!=face or a[i+1][5]!=face or abs(a[i+1][3]-y)>.15:return
    if not (abs(a[i+1][2]-box[2])<=.18*row.size and
            .33*row.size<=box[2]-x<=.72*row.size):return
    resolved=_font_digit(page,face,gid)
    if not resolved or not _visible(page,box):return
    ref,value=resolved
    return dict(xref=ref,gid=gid,face=face,ink_box=list(box),printed=value,
                before=s,after=s[:i]+value+s[i+1:],token=match[0])


def _paired(cells,index):
    if index==0:return False
    a=cells[index-1];b=cells[index]
    return (a[0]==b[0]and a[1]>0 and b[1]==-1 and a[2:4]==b[2:4]and
            a[4][2]>a[4][0] and b[4][2]==b[4][0] and a[5]==b[5])


def _overprint(page,row,token):
    cells=_atoms(page,row)
    occur=[i for i,x in enumerate(cells) if x[0]==token]
    if len(occur)!=2 or not _paired(cells,occur[1]):return
    c=cells[occur[0]]
    if not _visible(page,c[4]):return
    v=ud.normalize("NFKC",token)
    if not re.fullmatch("[α-ωΑ-Ω]",v):return
    return dict(face=c[5],ink_box=list(c[4]),gid=c[1],continuation=-1,printed=v,
                before=row.text,after=row.text.replace(token*2,v),token=token*2)


def _offer(art,n,value,rule):
    if rule==RULES[0]:
        hits=list(re.finditer(r"(?<![\d.])\d{1,4}\. (?=-[A-Za-z]{1,6}\b)",value))
        if len(hits)!=1:return
        token=hits[0][0]
    else:
        tokens=set(re.findall(r"([\U0001d400-\U0001d7ff])\1",value))
        if len(tokens)!=1:return
        c=tokens.pop();token=c*2
        if value.count(token)<2:return
    x=key(value)
    matches=[r for r in art.lines(n)if token in r.text and len(key(r.text))>=22 and x.count(key(r.text))==1]
    if len(matches)!=value.count(token):return
    change=value;witness=[]
    for row in matches:
        p=art.pdf[n-1]
        if rule==RULES[0]:
            rec=_decimal(p,row)
            if not rec or rec["token"]!=token:return
            new=token[:-1]+rec['printed']
        else:
            rec=_overprint(p,row,c)
            if not rec:return
            new=rec["printed"]
        channels=_sources(art.units(n),rec["before"],rec["after"])
        if len(channels)<2:return
        rec.update(row=row.record(),ocr=channels,page=n)
        witness.append(rec)
        change=change.replace(token,new,1)
    if len({r["printed"] for r in witness})!=1 or token in change:return
    return dict(rule=rule,page=n,original=value,candidate=change,witnesses=witness)


def readings(meta,art,*,disabled=()):
    out={}
    for field in FIELDS:
        item=meta.get(field)
        if not isinstance(item,dict) or not item.get("value"):continue
        n=item.get("page") or 1
        if not 1<=n<=art.count:continue
        options=[r for rule in RULES if rule not in disabled and (r:=_offer(art,n,item['value'],rule))]
        if len(options)==1:out[field]=options[0]
    return out
