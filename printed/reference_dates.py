"""Read the author-date line and the final volume independently of the article title.
An explicit leading date, a complete locator and a single identified journal
have to be present. A number in the article title is never a date anchor.
"""
import re
from printed.reference_pages import key,plain
from printed.reference_register import _linegroup
from printed.reference_sequence import _fold

YEAR=r"(?:18|19|20)[0-9]{2}"
RANGE=r"[0-9]{1,6}\s*[-~−–—‐∼]\s*[0-9]{1,6}"
_LEAD=re.compile(r"^(?P<who>[^“”「」『』<>\[\]{};!?]{2,277}?)"
    r"(?:(?:\.?\s*)\(\s*(?P<when>"+YEAR+r")(?P<suffix>[abc])?(?:\.\s*(?P<month>\d{1,2}))?\s*\)\s*[.,: ]\s*"
    r"|(?:[.,]\s*|\s+)(?P<year>"+YEAR+r")(?P<extra>[abc])?[.,]\s+)(?P<body>.{10,685})$")
_LAST=re.compile(r"(?i)(?P<sep>[.,:]\s*|\s+)(?:(?:pp?|S)[.]\s*)?[.]?(?P<pages>"+RANGE+r")\s*[.]?$")
_DENY=re.compile(r"(?i)\b(?:https?|isbn|issn|doi|online|retrieved|available)\b|[@{}]|[…]{3}|\.(?:\s*[가-힣]{2,5}\s*)\((?:19|20)\d\d\)\.")
_BOX=r"[〈<「『\uf000\U000f0854\ue0cb]"
_END=r"[〉>」』\uf000\U000f0855\ue0cc]"
_KOREAN=re.compile(r"[\uac00-\ud7a3]")
_VOL=re.compile(r"(?i)(?P<sep>[.,]\s*|\s+)(?:Vol(?:ume)?\s*[.,]?\s*)?(?P<v>\d{1,3})"
                 r"(?:\s*(?:\(\s*(?P<i>\d{1,3}(?:/\d{1,3})?)\s*\)|[, ]+\s*No\.?\s*(?P<n>\d{1,3})))?$")
_KVOL=re.compile(r"(?P<sep>[.,]\s*|\s+|(?<="+_END+r"))(?:제\s*)?(?:(?P<v>\d{1,3})\s*(?P<class>권|집)(?:[,. ]*\s*(?:제\s*)?(?P<i>\d{1,3})\s*호)?|(?P<n>\d{1,3})\s*호)$")
_ONLY=re.compile(r"(?P<sep>[.,]\s*|\s+)(?:[Nn]o[.]?\s*(?P<i>\d{1,3})|\(\s*(?P<n>\d{1,3})\s*\))$")
_KNAMES=re.compile(r"[가-힣]{2,5}(?:\s*(?:[··‧ㆍ∙・⋅･•,]|[.]|및)\s*[가-힣]{2,5}){0,12}$")
_JOURNAL=re.compile(r"(?i)\b(?:journal|review|transactions|annual|annals|proceedings|magazine|reports|behavior|quarterly|letters|studies|education|research|bulletin|management|materials|scientist|science|sciences|studies|association)\b")
_DECORATED=re.compile(r"(?P<t>.{4,430}?)\s*[.,]?\s*"+_BOX+r"(?P<s>[^〈〉「」『』<>\uf000]{2,113})"+_END+r"$")
_PAIR=re.compile(r'^[“"「]\s*(?P<t>[^“”"「」]{4,466})[”"」]\s*[.,]?\s*(?P<s>.{2,130})$')
_MIXED=re.compile(r"\s(?:[A-Za-z]+|\d{1,4})\s*(?:[.\-:]\s*)?(?:vol|pp|no)\b",re.I)
_SPLIT=re.compile(r"(?:\.\s+|(?<=[?!])\s+)(?=[A-Za-z가-힣])")
_DENY_SOURCE=re.compile(r"(?i)\b(?:pp?|vol|no|in|eds?|press|edited|chapter|Retrieved)\b[. ]|\bpress(?:,|$)|[0-9]{3,}|(?i:\band$|^and\b)")
def _foot(rest):
    if not (m:=_LAST.search(rest)):return
    p=re.sub(r"\s+","",m["pages"])
    a,b=map(int,re.findall(r"[0-9]+",p))
    if a>b or a<1 or b-a>1500:return
    s=rest[:m.start()].strip()
    if _LAST.search(s):return
    if (g:=re.fullmatch(r'(.{15,495}?)[.]?\s+(\d{1,3})[,.]\s*(\d{1,2})',s))and re.search(r'(?i)pp?[.]',rest[m.start():]):
        if re.search(r'[”"]',g[1])and _JOURNAL.search(g[1]) and int(g[3])>0:
            return g[1].rstrip('.'),dict(volume=g[2],issue=g[3],pages=p),'dotted'
        return
    if (u:=_KVOL.search(s)):
        t=u["class"]
        if t=="집"and not u["i"]:v=None;i=u["v"]
        else:v=u["v"];i=u["i"]or u["n"]
        mark="both"if i and v else "issue"if i else"volume"
    elif (u:=_ONLY.search(s)) and u["i"]:
        v=None;i=u["i"];mark="issue"
    elif (u:=_VOL.search(s)):
        i=u["i"]or u["n"];v=u["v"]
        mark="vol"if not i else "serial"
    elif (u:=_ONLY.search(s)):
        v=None;i=u["i"]or u["n"];mark="issue"
    else:return
    head=s[:u.start()].strip(" ,")
    if not head or v and int(v)==0 or re.search(r"\d$",head):return
    return head,dict(volume=v,issue=i,pages=p),mark

def _quoted(heading):
    t=heading.strip(' ,')
    if not t:return
    if len(t)>3 and t[0]in '“"「'and t[-1]in '”"」':return t[1:-1].strip().rstrip(",")
    if t.count("“")+t.count('"')==1 and t.endswith("”"):return
    if t[0]in '“"「'or t[-1]in '”"」':t=t.strip('“”"「」 ')
    return t.rstrip(" ,.")

def _caption(h):
    if u:=_DECORATED.fullmatch(h):
        title=_quoted(u['t']);src=u['s'].strip();kind='marked'
        if not title or len(key(title))<5 or not _KOREAN.search(src):return
        if re.search(r"[\uf000「『].{2,50}[」』\uf000]\s*\d",title):return
        return title,src,kind
    if u:=_PAIR.fullmatch(h):
        t=u["t"].rstrip(",");s=u["s"].strip()
        if not s or _DENY_SOURCE.search(s)or (","in s and not _JOURNAL.search(s)):return
        if re.search(r'[「『〈“"”」』〉]',s):return
        return t,s,"quoted"
    parts=list(_SPLIT.finditer(h))
    if parts:
        u=parts[-1];t=h[:u.start()].strip();s=h[u.end():]
        if (_DENY_SOURCE.search(s)or len(key(s))<3 or len(key(s))>91 or len(key(t))<5 or
            re.search(r"[『』么」〈〉「<>“”\uf000]",s)or re.search(r"(?i)(?:\b[A-Z]|\bvs|\bed|\bvol|\bal)$",t)):return
        if re.search("[가-힣]",s):
            if not re.fullmatch(r"[가-힣 ·ㆍ:&과,]{3,45}",s):return
            if not (s.endswith(("연구","회지","논집","학보","학회","과학","논총","교육","치료","학","사회","법","전략","학회지","연구소","논문집","논문지","복지","보건","문화","포럼"))or"학회"in s):return
        elif not (re.fullmatch(r"[A-Z][A-Za-z &,:‐–'/-]{2,88}",s) and
                 (_JOURNAL.search(s)or re.fullmatch(r"[A-Z][a-z]{5,30}",s)or
                  len(s.split())>=2 and not re.search(r"\b[a-z]{6,}\b",s))):return
        if t.startswith('“')and t.count('“')==1: t=t[1:]
        if (t.count("“")!=t.count("”")or t.count("(")!=t.count(")")or t.endswith((' and',' of',' to',' in'))):return
        return t,s,"period"
    if u:=re.fullmatch(r"([가-힣].{7,224}?), ([가-힣 ]{3,38})",h):
        if (u[2].endswith(("학회지","논문집","연구","학보","논총","논문지","학","회지"))
             and _KOREAN.search(u[1])):return u[1],u[2],"comma"
    if u:=re.fullmatch(r"([가-힣].{7,224}.?)\.\s*([가-힣 ]{3,38})",h):
        if u[2].endswith(("학회지","논문집","연구","학보","논총","논문지","학","회지")):return u[1],u[2],"period"

def split(s):
    if not s or len(s)>985 or _DENY.search(s):return
    m=_LEAD.fullmatch(s)
    if not m or not (who:=m["who"].strip(" ,.")) or not re.search(r"[가-힣a-zA-Z]",who):return
    if (re.search(r"\d|(?i:\bet al\s*$)",who)or len(who)>230 or
        re.search(r"\d{1,4}\s*[-–]\s*\d{1,4}\s*\.\s*[가-힣a-zA-Z]",m["body"])):return
    last=_foot(m["body"])
    if not last:return
    h,parts,mark=last
    if not (cut:=_caption(h)):return
    t,src,kind=cut
    if (not t or not src or len(key(t))<5 or len(key(src))<2 or not re.search(r"[가-힣A-Za-z]",t)
        or "�"in t or "�"in src or re.search(r"[\ue000-\uf8ff\U000f0000-\U000ffffd]",src+t)):return
    if any((v and key(v)not in key(s))for v in (t,src,who)):return
    if kind!='marked'and t.count('(')!=t.count(')'):return
    date=m["when"]or m["year"]
    return dict(year=date,title=t,source=src,authors_raw=who,**parts),dict(
        boundary=kind,imprint_form=mark,month=m["month"],series_suffix=m["suffix"]or m["extra"])


NAMES=("date_in_quoted_heading","date_in_locator","date_serial_label_instead_of_title","date_korean_byline",
       "date_mixed_title_and_issue","date_name_holds_title","date_repeated_source_as_title",
       "date_lost_before_italic","date_divided_at_comma","date_month_as_caption",
       "date_title_missing","date_ko_attached_imprint","date_ko_comma_range","date_english_attached_imprint",
       "date_partial_source_in_title","date_weak_old_delimiter","date_dual_separator",
       "date_divided_korean_volume","date_attached_serial","date_marked_issue",
       "date_ending_in_source","date_unassigned_imprint","date_misread_volume","date_missing_pages",
       "date_repeated_number","date_restored_at_title_boundary",
       "date_printed_publishing_body","date_two_part_journal_type")

def _style(text,s):
    """Use a single continuous raw reading only for orthography, at identical letter positions."""
    t=plain(text);k=key(t)
    flat=plain(s).replace("*","")
    if not k or key(flat).count(k)!=1:return t
    slots=[i for i,z in enumerate(flat)for _ in key(z)]
    a=key(flat).find(k)
    if len(slots)!=len(key(flat)):return t
    candidate=flat[slots[a]:slots[a+len(k)-1]+1]
    if (key(candidate)!=k or any(ch in candidate for ch in ("[","]","<",">","{}","$","�"))
            or re.search(r"[\ue000-\uf8ff\U000f0000-\U000ffffd]",candidate)):return t
    # Keep the printed punctuation, casing and outer delimiters. Only import
    # Hangul spacing when the entire adjoining text agrees.
    keep=[p for p,ch in enumerate(t)if ch.isalnum()]
    if len(keep)!=len(k):return t
    inner=t[keep[0]:keep[-1]+1]
    if not _KOREAN.search(inner)or inner.replace(" ","")!=candidate.replace(" ",""):return t
    return t[:keep[0]]+candidate+t[keep[-1]+1:]

def _clean_path(r,w):
    if r.get('publisher'):
        end=key(r['publisher'])
        if (len(end)>1 and end in key(w) and
             (re.search(r"\d{1,5}\s*[-‐~–−—∼]\s*\d{1,6}",plain(r["publisher"])) or
              re.search(r"\d+\s*(?:권|집|호)",plain(r["publisher"])))):return True

def _edit(r,x,cert):
    x=dict(x)
    t,s,u,v,p=(key(x.get(k))for k in ("title","source","authors_raw","volume","pages"))
    a,b,c=(key(r.get(k))for k in ("title","source","authors_raw"))
    q=cert["boundary"];yr=x["year"];old=r.get("year")
    vol=x.get("volume");iss=x.get("issue")
    if (len(t)<6 or not s or not p or r.get("et_al") and not c or r.get("style")!="authoryear"
        or r.get("doi")or r.get("editor") or r.get('notice_no')
        or r.get("container_title")and key(r["container_title"]) not in (s,b)
        or r.get("publisher")and not _clean_path(r,cert["full_text"])):return
    if not old or key(old)!=yr and (not re.fullmatch(YEAR,old)or old not in t and old not in p):return
    if r.get("volume")and r["volume"]!=vol:return
    if r.get("issue")and r["issue"]!=iss:
        if (not vol or not iss or r["issue"]!=vol or r.get("volume")or cert["imprint_form"]!="both"
                or not re.search(r"제?\s*"+vol+r"\s*집\s*(?:제\s*)?"+iss+r"\s*호",cert["full_text"])):return
        cert["two_korean_numbers"]=[vol,iss]
    if r.get("pages")and key(r["pages"])!=p:
        if not (old and old!=yr and key(r['pages'])in t and old in key(r['pages'])and
                len(key(r["pages"]))==8 and p in b and s in b and t==a):return
        cert["range_in_title"]=r['pages']
    if r.get("publisher"):cert.update(unverified_prior_locator=dict(publisher=r["publisher"]))
    if r.get("container_title")and b!=s and key(r["container_title"])==b and b.startswith(s):x["container_title"]=x["source"]
    if c!=u:
        if (not _KNAMES.fullmatch(x["authors_raw"]) or not (not c or c.startswith(u+yr) or
              u.startswith(c)and (not a or a in u)) or b and key(b)not in key(cert['full_text'])):return
        if c and u.startswith(c)and len(c)<2:return
        x["authors"]=re.findall(r"[가-힣]{2,5}",x["authors_raw"])
        if not x["authors"]or key(''.join(x["authors"]))!=u:return
        if r.get("et_al"):return
    if len(t)<10 and not (q=="marked"or t==a):return
    if x['title'].count("“")!=x['title'].count("”")or x["title"].count("[")!=x['title'].count("]"):return
    if t!=a:
        pages_repeated=(q=="comma" and a==t+p and b==s+v and p==key(r.get("pages")) and vol)
        if not pages_repeated and not (a in key(cert["full_text"])and b in key(cert["full_text"])):return
        # Recognize the old partition itself. A broad sequence match never selects an edit.
        if a==s or a==s+v:
            if q not in ("marked","period","quoted"):return
            if q=="period"and len(s)<6 and not iss:return
            rule=2 if old!=yr else 3 if not c else 5 if t in c else 23 if not r.get("pages") and p in key(r.get("publisher")) else 6
        elif c!=u and u.startswith(c) and a in u:
            rule=3
        elif cert.get("month") and a.startswith(cert['month']+t) and s in a:rule=9
        elif not a and (t in b or t in c)and len(t)>=8:
            rule=10
        elif a in t and len(a)>=6 and q in ("marked","quoted"):
            rule=4 if old!=yr else 15
        elif t.startswith(a) and len(a)>=21 and q=="period"and s in b and b.startswith(t[len(a):])and len(b)>len(s):
            if not re.search(r"(?i)\b(?:journal|review|education|studies)\b",x["source"]):return
            rule=8
        elif pages_repeated:rule=12
        elif (q=="period" and "*"in r.get("raw","") and b.startswith(t+s)and b.endswith(p) and
              len(t)>30 and len(s)>=4 and len(a)>=10 and r.get("grammar")=="italic" and
              ((t.endswith(a)and ":"in x['title']and len(t)>len(a)) or
               (a.endswith(s) and a!=s and t.endswith(a[:-len(s)])and ","in x['title']and len(a)>len(s)+9))):
            rule=7
        elif (q=="comma" and a and b and a+b==t and len(a)>=5 and len(b)>=8 and
              x["title"].count("‘")==x["title"].count("’")==1 and
              "‘"in r['title']and "’"in r['source']and vol and key(r.get("pages"))==p):
            rule=8
        elif t+s in a and a.startswith(t+s):
            if a not in key(cert["full_text"]):return
            if q=="marked":rule=11
            elif q=="period":
                if len(s)<3 or x["title"].count('"')%2:return
                rule=13 if not _KOREAN.search(x["source"])else 11
            elif q=="quoted":rule=15
            else:return
        elif (a.startswith(t)and t+s in key(cert['full_text']) and len(a)>len(t) and
              s.startswith(a[len(t):])and b and b in s and q=="period"and ","in x["source"]):
            rule=14
        else:return
    elif yr!=old:
        rule=1 if old in p else 0
    elif c!=u:return
    elif b!=s:
        if not b and key(r.get("container_title"))==s and q=="marked":
            return 25,dict(source=r["container_title"])
        if not b or not b.startswith(s):return
        if b not in key(cert["full_text"]):return
        if cert["imprint_form"]=="dotted":rule=16
        elif b==s+p:rule=16
        elif q=="marked":rule=17
        elif q=="comma"and vol:rule=18
        elif q=="quoted"and iss and not vol:rule=19
        elif q=="quoted":rule=20
        elif q=="period"and vol:rule=18
        else:return
    elif cert.get("two_korean_numbers"):rule=22
    elif vol and iss and not r.get('volume')and not r.get('issue'):rule=21
    elif not r.get("pages")and p:rule=23
    elif vol and not r.get('volume') and r.get("pages"):rule=24
    elif iss and not r.get('issue') and r.get("pages"):rule=19
    else:return
    # An already matched reading of the same letters, including typography, stays.
    delta={k:w for k,w in x.items()if w and key(w)!=key(r.get(k))}
    if not delta:return
    if "source"in delta and delta["source"].startswith("In: "):
        cert["preposition"]="In: "
        delta["source"]=delta["source"][4:]
    for k in ("title","source","container_title"):
        if k in delta:delta[k]=_style(delta[k],r["raw"])
    return rule,delta


def _proof(f,n,token):
    if not hasattr(f,"publication_rows"):f.publication_rows={}
    k=(n,token)
    if k not in f.publication_rows:
        f.publication_rows[k]=_read(f,n,token)
    if result:=f.publication_rows[k]:
        x,p=result
        return dict(x),dict(p)

def _read(f,n,token):
    place=f.locate(n,token)
    if not place or place[-2:]!=(0,0):return
    c,i,j=place[:3];col=f.at(n)["columns"][c];band=col[i:j+1]
    if len(band)>10 or not _linegroup(band) or len(ocr:=f.ocr(n,token))<2:return
    t=band[0];s=t["size"]
    if len(band)>1 and band[1]["box"][0]-t["box"][0]<.53*s:return
    peers=[v for v in col[max(0,i-7):i]+col[j+1:j+9]if abs(v['box'][0]-t['box'][0])<.42*s
             and abs(v["size"]-s)<.86]
    if not peers:return
    text,fold=_fold(f,n,n,band,[])
    if key(text)!=token or not (m:=split(text)):return
    x,p=m
    p.update(page=n,mode="dated_serial",rows=band,ocr=ocr,column=c,full_text=text,neighbor=peers[0])
    if fold:p["line_folds"]=fold
    return x,p

def recover(f,items,i):
    r=items[i];n=r["page"]
    if (r.get("style")!="authoryear"or not r.get("year")or not n or n>f.count or
        r.get("printed_structure")or r.get("manual")or r.get("source_review")or
        (r.get("confidence")or{}).get("source")!="layoutx_region"or
        not _LAST.search(plain(r["raw"]).strip("*"))):return
    token=key(r["raw"])
    if len(token)<25:return
    if not (result:=_proof(f,n,token)):return
    x,p=result
    if not (z:=_edit(r,x,p)):return
    if any(j!=i and y.get("page")==n and key(y.get("raw"))==token for j,y in enumerate(items)):return
    rule,delta=z
    if "year"in delta and p.get("series_suffix"):
        delta["year"]+=p["series_suffix"]
    if any(key(v)not in token for k,v in delta.items()if k!="authors"):return
    _wrap(f,p,delta)
    if key(r.get("container_title"))==key(delta.get("source")) and "source"in delta:
        if (r.get("container_title")or"").isascii() or " "not in r["container_title"]:
            delta["source"]=r["container_title"]
    if (title:=delta.get("title"))and re.search(r"[가-힣]\. [가-힣 ]+$",title):
        sides=_korean_edge(f,r,p,x,delta)
        if not sides:return
        rule=sides
    if delta.get("title"):
        for row in p["rows"]:
            for u in re.finditer(r"([가-힣]+)․([가-힣]+)",row["text"]):
                a=u[1]+"."+u[2]
                if a in delta["title"]:
                    delta["title"]=delta["title"].replace(a,u[0],1)
                    p["printed_dot"]=u[0]
    p.update(expected=x)
    return NAMES[rule],delta,p


def _wrap(f,p,delta):
    """At an actual Hangul wrap consult the OCR units that witness this entry.
    Never change the spacing on the printed interior of an unbroken line.
    """
    rows=p["rows"]
    if len(rows)<2:return
    for name in ("title","source","container_title"):
        if name not in delta or not _KOREAN.search(delta[name]):continue
        for a,b in zip(rows,rows[1:]):
            left=re.search(r"([가-힣]{1,8})\s*$",a["text"]);right=re.match(r"\s*([가-힣]{1,8})",b["text"])
            if not left or not right:continue
            split=left[1]+" "+right[1];joint=left[1]+right[1];field=delta[name];token=key(field)
            if (len(joint)<3 or token.count(joint)!=1 or split not in field and joint not in field
                    or key(p["full_text"]).count(token)!=1):continue
            old=split if split in field else joint;new=joint if old==split else split
            evidence={}
            for ch,parts in f.words(p["page"]).items():
                for uid,value in parts:
                    if uid not in p["ocr"].get(ch,()):continue
                    if token in key(value)and new in value and old not in value:
                        evidence[ch]=uid;break
            if len(evidence)<2:continue
            delta[name]=field.replace(old,new,1)
            p.setdefault("hangul_wraps",[]).append(dict(field=name,old=old,new=new,units=evidence))


def _korean_edge(f,r,p,x,delta):
    first,end=delta["title"].rsplit(". ",1);src=delta.get("source")
    if not src or len(key(first))<8 or not re.fullmatch(r"[가-힣 ]{2,22}",end):return
    # An issuing body is proven by a statement in the same article.
    if (p['boundary']=="marked" and not r.get("publisher") and
            re.search(r"(위원회|협회|학회|연구소|연구원|대학원)$",end)):
        pattern=re.compile(re.escape(end)+r"(?:이|가)\s*발행하는\s*[〈<『]"+re.escape(src)+r"[〉>』]")
        for page,words in f.spelling().items():
            if page==p["page"]:continue
            if match:=pattern.search(words):
                delta.update(title=first,publisher=end)
                p["publishing_body"]=dict(page=page,literal=match[0])
                x.update(title=first,publisher=end)
                return 26
    # A full stop may be a real, internal part of the emphasized journal name.
    if p['boundary']!="period" or not (vol:=x.get("volume")):return
    rows=p['rows'];n=p['page']
    for a,b in zip(rows,rows[1:]):
        if not (a["text"].endswith(end+".") and b["text"].startswith(src)):continue
        spans=[s for s in f.style(n) if s[3][1]>=a["box"][1]-1 and s[3][3]<=b["box"][3]+1
               and s[3][0]>=min(a["box"][0],b["box"][0])-2 and s[3][2]<=max(a["box"][2],b["box"][2])+2]
        for j,(one,two)in enumerate(zip(spans,spans[1:])):
            if not (one[2]==two[2] and one[0].endswith(".") and key(one[0])==key(end)
                    and key(two[0])==key(src+vol) and any(s[2]!=one[2]and key(s[0])==key(first)for s in spans[:j])):continue
            delta.update(title=first,source=end+". "+src)
            p["series_font"]=spans
            x.update(title=first,source=delta["source"])
            return 27

