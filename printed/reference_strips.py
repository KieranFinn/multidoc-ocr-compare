"""Reconstruct independent reference columns and their physical rows."""
from printed.reference_pages import key,plain
from statistics import median
import re
LABEL=re.compile(r"^\[\s*([1-9]\d{0,2})\s*\][.]?(?=\s*[^\W_])")
def divide(parts,width):
    # Prefer a recurring physical gutter, including layouts where the two
    # columns are set to the left or right of the page centre.
    candidates=[]
    for i in range(434,566,3):
        x=i*width/1000
        left=right=obstacle=0;before=x-.06*width;after=x+.06*width
        for s,italic,face,(a,y,b,w) in parts:
            if b-a<.11*width:continue
            if a<x<b:
                obstacle+=1;continue
            if x-.078*width<b<=x and a<x-.21*width:
                before=max(before,b);left+=1
            if x<=a<x+.078*width and b>x+.21*width:
                after=min(after,a);right+=1
        if min(left,right)>=2 and after-before>.008*width:
            quality=3*min(left,right)+left+right-5*obstacle
            candidates.append((quality,min(left,right),-.5*abs(x/width-.5),(after+before)/2))
    if candidates and max(candidates)[0]>6:return max(candidates)[-1]

def recompose(parts,width,height):
    cut=divide(parts,width)
    cols=[[],[]] if cut else [[]]
    # Do not let a full-width running header become a line of either column.
    keep=sorted(parts,key=lambda t:((t[3][1]+t[3][3])/2,t[3][0]))
    for v in keep:
        s,i,face,(x,y,x1,b)=v
        if not s or b-y<3.5 or x1<x or x<0 or y<.052*height or b>.953*height:continue
        if cut and x<cut-3 and x1>cut+3:continue
        c=int(bool(cut and (x+x1)/2>=cut))
        rows=cols[c];centre=(y+b)/2
        if rows and abs(rows[-1][0]-centre)<.41*max(b-y,rows[-1][1]):
            rows[-1][2].append(v)
        else:rows.append((centre,b-y,[v]))
    out=[]
    for c,col in enumerate(cols):
        l=[]
        for centre,sz,spans in col:
            spans.sort(key=lambda x:x[3][0])
            box=[min(t[3][0]for t in spans),min(t[3][1]for t in spans),
                 max(t[3][2]for t in spans),max(t[3][3]for t in spans)]
            major=max(spans,key=lambda x:x[3][2]-x[3][0])
            text=plain(' '.join(t[0]for t in spans))
            if not key(text):continue
            s=major[3][3]-major[3][1]
            l.append(dict(text=text,box=box,baseline=round(major[3][3]-.16*s,2),size=round(s/1.14,2),
                          font=major[2],col=c))
        out.append(l)
    return dict(columns=out,width=width,height=height,gutter=cut)

def sheet(f,n):
    if not hasattr(f,"recomposed"):f.recomposed={}
    if n not in f.recomposed:
        p=f.at(n)
        f.recomposed[n]=recompose(f.style(n),p['width'],p['height'])
    return f.recomposed[n]

def labels(f,pages):
    out=[]
    for n in pages:
        p=sheet(f,n)
        for c,col in enumerate(p["columns"]):
            for i,t in enumerate(col):
                if ((m:=LABEL.match(t["text"]))and 5.7<t["size"]<15 and len(key(t["text"]))>=3
                       and .078*p["height"]<t["baseline"]<.939*p["height"]):
                    out.append((int(m[1]),n,c,i))
    return out
def strips(f,first,other):
    num,n,c,i=first;pg=sheet(f,n);col=pg["columns"][c]
    x=col[i]["box"][0];s=col[i]["size"];k=col[i]["font"]
    more,m,d,h=other if other else (None,n,c,len(col))
    level=(n,c)==(m,d)
    a=[col[i]]
    for v in col[i+1:h if level else len(col)]:
        if (abs(v["size"]-s)>1.36 or not .46*s<v["baseline"]-a[-1]["baseline"]<2.57*s
              or not -1.25*s<=v["box"][0]-x<=5.2*s or LABEL.match(v["text"])
              or len(a)>1 and abs(v["box"][0]-a[1]["box"][0])>1.34*s
              or re.fullmatch(r"[-–]?\s*\d+\s*[-–]?",v["text"])and v["baseline"]>.92*pg["height"]):break
        a.append(v)
    b=[]
    if more==num+1 and (m==n and d==c+1 or m==n+1 and d==0 and c==len(pg["columns"])-1):
        target=sheet(f,m)["columns"][d]
        t=target[h]
        if (len(col)-i-len(a)<=2 and abs(s-t['size'])<1.7):
            for v in reversed(target[:h]):
                if (abs(v["size"]-s)>1.36 or not .58*s<(b[-1]if b else t)["baseline"]-v["baseline"]<2.57*s
                      or not -1.25*s<=v["box"][0]-t["box"][0]<=5.2*s or LABEL.match(v["text"])
                      or b and abs(v["box"][0]-b[-1]["box"][0])>1.33*s
                      or v["box"][1]<.075*sheet(f,m)["height"]):break
                b.append(v)
    return a,list(reversed(b))

