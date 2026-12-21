"""Re-read bracketed records where the number survived but the field did not.

Separate column proof is required when the registered fragment already
contains a date, title, or locator belonging to a different physical entry.
"""
import re
from printed.reference_pages import key,plain
from printed import reference_square_sequence as order
from printed import reference_strips as page

NAMES=("square_year_from_biography","square_title_interrupted_by_membership",
       "square_abstract_before_foot","square_missing_journal_overleaf",
       "square_gutter_different_work","square_page_different_work","square_orphaned_imprint",
       "square_quoted_trademark","square_wrong_name_in_heading","square_language_as_title",
       "square_bibliographic_work","square_heading_web_entry","square_byline_source_handoff",
       "square_final_page_range","square_article_number","square_single_locator",
       "square_printed_volume","square_unclosed_article","square_title_no_quotation",
       "square_wrapped_date","square_next_year","square_label_as_volume","square_stray_subscript",
       "square_trailing_membership","square_site_no_caption","square_initial_journal_year",
       "square_year_repeat")

def _offered(f,pages):
    if not hasattr(f,"square_deck"):f.square_deck={}
    if pages in f.square_deck:return f.square_deck[pages]
    heads=page.labels(f,pages);data={}
    for j,h in enumerate(heads):
        u,n,c,i=h
        a=heads[j-1]if j else None;b=heads[j+1]if j+1<len(heads)else None
        if (a is None or a[0]!=u-1)and (b is None or b[0]!=u+1):continue
        data[h]=(a,b)
    f.square_deck[pages]=data
    return data


def _foreign(f,deck,here,t):
    if len(t)<24:return
    found=[]
    for h,(left,right)in deck.items():
        if h==here or h[0]==here[0]:continue
        a,b=page.strips(f,h,right)
        s=key(''.join(u["text"]for u in a+b))
        if not s.endswith(t)or not b or not right or right[0]!=h[0]+1:continue
        votes=order._vote(f,right[1],b)
        if not votes or not order._vote(f,h[1],a):continue
        found.append(dict(heading=h[0],page=h[1],printed=a,tail=b,last_page=right[1],
                          ending=t,ocr=votes))
    if len(found)==1:return found[0]


def _fresh(r,x,keys=None):
    a={}
    for k,v in x.items():
        if (not v or keys and k not in keys or key(v)==key(r.get(k))):continue
        a[k]=v
    if 'authors'in a and 'authors_raw'not in a and key("".join(r.get("authors")or[]))==key("".join(a["authors"])):
        a.pop("authors")
    return a


def _crossed(f,deck,h,cert,body,r):
    if not cert.get("tail"):return
    old=key(r["raw"]);lead=key(" ".join(z["text"]for z in cert["first"]))
    if not old.startswith(lead) or len(lead)<22 or old==key(cert["full_text"]):return
    if not (x:=order._fields(body,cert))or not x.get("source")or not x.get("year")or not x.get("title"):return
    if r.get("et_al") and not x.get("et_al"):return
    if any(r.get(k)and key(r[k])!=key(x.get(k))for k in ("editor","publisher","doi","container_title","notice_no")):return
    t=old[len(lead):]
    if not t:
        if not r.get("title") or key(r["title"])!=key(x["title"]) or not x.get("pages"):return
        if r.get("source")and not key(x["source"]).startswith(key(r["source"])):return
        if r.get("year")and r.get("year")!=x.get("year")or r.get("volume")or r.get("pages"):return
        rule=3
    elif (re.match(r"^(?:준|종신|학생|정)?회원",t) or
          re.fullmatch(r"[가-힣]{2,4}[a-z]{6,16}",t)):
        if (r.get("year")and r["year"]!=x["year"]and r["year"]not in t
                or any(r.get(k) and key(r[k])!=key(x.get(k))for k in ("pages","issue"))):return
        if r.get("volume")and r["volume"]!=x.get("volume")and r["volume"]!=str(h[0]):return
        cert.update(intrusive_band=r["raw"],opposite_column_text=t)
        rule=2 if cert["style"]=="page"else 0 if key(r.get("title"))==key(x["title"])else 1
    elif re.search(r"\$\s*\^\{™\}\s*\$",r["raw"]):
        if key(re.sub(r"\$\s*\^\{™\}\s*\$","",r["raw"]))!=key(cert["full_text"]):return
        if not key(x["source"])in key(r.get("title"))or r.get("year")!=x["year"]or r.get("source"):return
        cert.update(ocr_math_instead_of_quote=r["raw"])
        rule=7
    elif q:=_foreign(f,deck,h,t):
        cert["displaced_from"]=q
        if any(r.get(k)and key(r[k])!=key(x.get(k))and key(r[k])not in t for k in ("year","pages","volume","issue")):return
        suspect={k:r[k]for k in ("pages","volume","issue")if r.get(k)and not x.get(k)}
        if suspect:cert.update(unverified_prior_locator=suspect)
        rule=6 if suspect else 4 if cert["style"]=="column"else 5
    else:return
    return rule,_fresh(r,x)


_LANGUAGE=re.compile(r"(?i)^\(in Korean?\)$")
_CREDIT=r"(?:[A-Z]\.\s*){1,4}[A-Z][a-zA-Z-]*"
_BY=_CREDIT+r"(?:(?:,? and |, )"+_CREDIT+r")*"
def _lang(body,cert):
    if not (note:=re.search(r"\.?\s*(\(in Korean?\))\.?$",body,re.I)):return
    cert["separate_note"]=note[1]
    raw=body[:note.start()].strip()
    if m:=re.fullmatch("("+_BY+r")[.,] (.{6,255}?)[.,] ([A-Z][A-Za-z& ]{4,123}), ((?:vol\..+?, )?(?:19|20)\d{2})",raw,re.I):
        names=m[1]
        t=order._imprint(m[3]+", "+m[4]+".",cert)
        if not t or not t.get("year"):return
        if not t.get("volume")and not re.search(r"(?i)university|institute|school|press",m[3]):return
        t.update(authors_raw=names,authors=re.split(",? and |, ",names),title=m[2])
        return t
    if m:=re.fullmatch(r"((?:Ministry|Department|Council) of [A-Za-z,& ]{4,70})\. (.+?)\. (Press Release on .+, \d{4})",raw):
        if t:=order._imprint(m[3]+".",cert):
            return dict(t,authors=[m[1]],authors_raw=m[1],title=m[2])
    if m:=re.fullmatch(r"([A-Z][a-z]+ of [A-Z][a-z]+), (.{18,140} notice), ((?:19|20)\d{2})",raw):
        return dict(authors=[m[1]],authors_raw=m[1],title=m[2],year=m[3])
    if m:=re.fullmatch(r"([A-Z][A-Za-z ]{4,38})[.] ([a-zA-Z0-9.-]+\.[a-z]{2,4}) \((Notice - .{15,146})\)\. (\d{4})",raw):
        return dict(authors=[m[1]],authors_raw=m[1],title=m[3],source=m[2],year=m[4])


def _clean(r,x):
    return (not (r.get("et_al")and not x.get("et_al")) and
            all(not r.get(k) or key(r[k])==key(x.get(k))for k in
                ("volume","issue","pages","year","publisher","container_title","editor","doi")))


def _web(r,body,cert):
    if r.get("title")or r.get("year")or r.get("source")or not re.search(r"https?://",body):return
    if m:=re.fullmatch(r"([^,]{2,52}), (.{3,138}?)\s*\[(?:Internet|Online)\][,.](?: Available:)?\s*(https?://\S+)",body):
        label,title,url=m.groups()
    elif m:=re.fullmatch(r"([A-Z][A-Za-z ]+) \[Internet\] (https?://[^,]{5,140}), (.{10,99})\.",body):
        label,url,title=m.groups()
    elif m:=re.fullmatch(r"([A-Z][A-Za-z ]+), ([A-Z][A-Za-z ]{12,92})[.] (https?://\S+)",body):
        label,title,url=m.groups()
    else:return
    if key(label+title)not in key(r["authors_raw"])and key(title)not in key(r["authors_raw"]):return
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9. -]{0,51}",label)and not re.fullmatch(_CREDIT,label):return
    u=url.strip(".").replace(" ","")
    if re.fullmatch(r"[A-Z][a-z]{2,25} [A-Z][a-z]{2,25}",title) and key(label)!=key(title):
        return
    if not u or key(title)not in key(body)or len(key(title))<4:return
    cert["access_locator"]=u
    return dict(authors_raw=label,authors=[label],title=title,source=u)


def _literal(r,body,cert):
    if _LANGUAGE.fullmatch(plain(r.get("title"))):
        x=order._fields(body,cert)or _lang(body,cert)
        if (x and x.get("title") and x.get("year")==r.get("year")and x.get("authors_raw")
                and not r.get("source") and key(x["title"])in key(body)
                and _clean(r,x)and len(key(x["title"]))>=8 and not _LANGUAGE.fullmatch(x["title"])):
            return 9,x
    if not r.get("title")and (x:=_web(r,body,cert)):
        if _clean(r,x):return 11,x
    if (not r.get("title")and r.get("year") and
        (m:=re.fullmatch(r"([A-Z][a-zA-Z-]+), ([A-Z])\., (.{8,180}?), ([A-Z][a-z]+: [^,]{4,90}), (\d{4})\.",body))and
        key(m[3])==key(r.get("source"))and r["year"]==m[5]and key(r.get("authors_raw"))==key(m[1])):
        return 10,dict(title=m[3],source=m[4],publisher=m[4],authors_raw=m[1]+", "+m[2]+".",authors=[m[1]+" "+m[2]])
    if not r.get("title")and r.get("year")and not r.get("pages"):
        if (m:=re.fullmatch(r"((?:[A-Z][a-z]+, [A-Z]\., ){2,7}and [A-Z][a-z]+, [A-Z]\.), ([^,]{16,165}), ([A-Z][a-z]+), (\d{4})\.",body)
             )and r["year"]==m[4] and key(r.get("source"))in key(m[1])and key(r.get("authors_raw"))in key(m[1]):
            return 12,dict(title=m[2],source=m[3],authors_raw=m[1],
                           authors=[a+" "+b for a,b in re.findall(r"([A-Z][a-z]+), ([A-Z])\.",m[1])])
        if (m:=re.fullmatch(r"(.{18,115} Law), ((?:19|20)\d\d)\.",body)) and key(r.get("authors_raw"))==key(m[1])and r["year"]==m[2]:
            cert["unverified_byline"]=[r["authors_raw"]]
            return 18,dict(title=m[1])
    if (r.get("title") and not r.get("source")and r.get("year")and
            (m:=re.fullmatch(r"(.{15,255}), (document [A-Z]+-[A-Z] [A-Z][.]\d+-\d+), (\d{4})[.]",body))
            and r["year"]==m[3]and key(r.get("authors_raw"))==key(m[1]) and key(r["title"])==key(m[2])):
        cert["unverified_byline"]=[r["authors_raw"]]
        return 18,dict(title=m[1],source=m[2])

    x=order._fields(body,cert)
    if not x or not x.get("source"):return
    a,t,s=map(key,(r.get("authors_raw"),r.get("title"),r.get("source")))
    b,u,w=map(key,(x.get("authors_raw"),x.get("title"),x["source"]))
    if (not t and not s and not u and cert.get("missing_title")and cert.get("access_locator")
            and w and key(body)==a and "[Internet]"in body):
        cert["unverified_byline"]=[r["authors_raw"]]
        return 24,dict(source=x["source"])
    if not (t and a and u and x.get("year")and w):return
    y=x["year"]
    if (a+t==b and s==u and len(u)>=18 and len(x.get("authors",()))>=2 and
            _clean(r,x)and t==key(x["authors"][-1]) and order._QUOTED.match(body)):
        return 8,x
    if (not b and a==u and t==w and not s and not r.get("pages") and
            _clean(r,x) and "Plan "in x["title"]and x["source"].startswith("Ministry of ")):
        cert["unverified_byline"]=[r["authors_raw"]]
        return 18,dict(title=x["title"],source=x["source"])
    if not b or a!=b:return
    if (t==u+w and s==key("Vol."+str(x.get("volume"))) and x.get("title","").startswith("“")
            and re.match(r"Journal of ",x["source"])and _clean(r,x) and
            body.count("“")==1 and "”"not in body and x.get("pages")):
        cert["unpaired_quote"]=True
        return 17,dict(source=x["source"],title=x["title"].lstrip("“ "))
    if t!=u:return
    if (not r.get("year") and s==w+y and len(w)>=7 and _clean(r,x)
            and not x.get("volume") and body.endswith(", "+y+".")):
        return 19,dict(year=y,source=x["source"])
    if r.get("year")!=y:return
    v,i,p=(x.get(k)or""for k in ("volume","issue","pages"))
    if (v and i and p and not r.get("pages")and not r.get("volume")and not r.get("issue")
            and r["raw"].count("<sub>")>=9 and r["title"].count("<sub>")>=3
            and key(x["source"]+"vol"+v+"no"+i+"pp"+p+y)==s and not re.search(r"\d",x["title"])
            and cert.get("rows") and max(z["size"]for z in cert["rows"]) - min(z["size"]for z in cert["rows"])<1):
        cert["layout_markup"]=r["raw"]
        return 22,dict(title=x["title"],source=x["source"],volume=v,issue=i,pages=p)
    if (not s and p and _clean(r,x) and key(r.get("pages"))==key(p) and len(w)>12 and order._QUOTED.match(body)):
        src=x["source"]
        if src.startswith(y+" ") and order._CONFERENCE.search(src):return 25,dict(source=src)
        if src.startswith(y+", ") and v and i and re.fullmatch(r"[A-Z][A-Za-z ]+ (?:Institute|Society)",src[6:]):
            return 26,dict(source=src[6:])
    if (v and i and p and not r.get("volume") and not r.get("issue") and _clean(r,x)
            and key(x["source"]+v+i+p)==s and v+"("+i+")"in body and len(w)>=6):
        return 16,dict(source=x["source"],volume=v,issue=i,pages=p)
    if (v and r.get("volume")and v!=r["volume"]and i and p and r.get("issue")==i and key(p)==key(r.get("pages"))
            and s==w and re.search(r"(?i)\bvol\.\s*"+v+r"\b",body)
            and re.search(r"\b[A-Za-z]"+re.escape(r["volume"])+r"\b",x["title"])):
        return 21,dict(volume=v)
    if not p or r.get("pages")or not _clean(r,x):return
    if (not r.get("volume")and s==key(x["source"]+"Article"+p) and re.fullmatch(r"\d{1,8}",p)
            and re.search(r"(?i)\bArticle\s*"+p+r"\b",body)):
        return 14,dict(pages=p,source=x["source"])
    if s!=w or (v,i)!=((r.get("volume")or ""),(r.get("issue")or"")):return
    m=re.search(r"(?i)\b(pp?\.|Article)\s*"+re.escape(p)+r"(?=[,.]|\s*$)",body)
    if not m:return
    if z:=re.fullmatch(r"(\d{1,7})[-–](\d{1,7})",p):
        if int(z[2])<int(z[1]) or m[1].lower()=="article":return
        return 13,dict(pages=p)
    if re.fullmatch(r"\d{1,7}",p):
        if m[1].lower()=="article":cert["locator_label"]=m[1];return 14,dict(pages=p)
        return 15,dict(pages=p)


def _both(f,deck,h,after,cert,body,r):
    if not (after and after[0]==h[0]+1 and after in deck):return
    if r.get("num") or not r.get("year")or not r.get("title"):return
    x=order._fields(body,cert)
    if not x or not x.get("year")or x["year"]==r["year"]:return
    if not all(key(r.get(k))==key(x.get(k))for k in ("authors_raw","title","source","volume","issue","pages")):return
    text=key(r["raw"]);pref=key(cert["full_text"])
    if not text.startswith(pref)or len(text)<=len(pref)+25:return
    if not (y:=_packet(f,after,*deck[after])):return
    if key(y[1]["full_text"])!=text[len(pref):]or r["year"]not in y[0]:return
    cert["next_number_owns_year"]=y[1]
    return 20,dict(year=x["year"])


def _profile(r,body,p):
    full=key(p["full_text"])
    raw=key(r["raw"])
    if not (raw.startswith(full)and ("[Internet]"in body or "[Online]"in body)):return
    t=raw[len(full):]
    if (not t or not r.get("year")or r["year"]not in t or not r.get("title")or
            key(r["title"])not in t or key(r.get("source"))not in t or "회원"not in t or "관심분야"not in t):return
    if not (x:=order._fields(body,p))or not x.get("title")or not x.get("source"):return
    if r.get("et_al") or any(r.get(k)for k in ("pages","volume","issue","doi","publisher","editor")):return
    p.update(unverified_prior_locator=dict(year=r["year"]),profile_suffix=r["raw"])
    return 23,x


def _packet(f,h,left,right):
    if not hasattr(f,"square_packets"):f.square_packets={}
    k=(h,left,right)
    if k not in f.square_packets:f.square_packets[k]=order._packet(f,h,left,right)
    v=f.square_packets[k]
    if v:return v[0],dict(v[1])


def route(f,rows):
    pages=order.pages(f,rows)
    if not pages:return {}
    deck=_offered(f,pages)
    choices={}
    for h,(before,after)in deck.items():
        u,n,c,i=h
        if sum(q[0]==u for q in deck)!=1:continue
        stored=order._existing(rows,h)
        if len(stored)!=1:continue
        j=stored[0];r=rows[j]
        if (r.get("style")!="bracketed"or r.get("page")!=n or r.get("printed_structure")or
            r.get("source_review")or r.get("manual")or not r.get("raw") or
            (r.get("confidence")or{}).get("source")!="layoutx_region"):continue
        front=key(page.sheet(f,n)["columns"][c][i]["text"])[:20]
        if len(front)<7 or not key(r["raw"]).startswith(front):continue
        if not (v:=_packet(f,h,before,after)):continue
        body,cert=v
        if key(r["raw"])==key(cert["full_text"]):
            z=_literal(r,body,cert)
        else:
            z=(_crossed(f,deck,h,cert,body,r) or _both(f,deck,h,after,cert,body,r)
                or _profile(r,body,cert))
        if not z:continue
        rule,x=z
        change=_fresh(r,x)
        if rule==22:change["title"]=x["title"]
        if not change:continue
        if any(key(a)not in key(body)for a in change.get("authors",[])):continue
        if any(key(b)not in key(body)for k,b in change.items()if k not in ("authors","et_al")):continue
        cert.update(mode="square_fields",comparison="heading_plus_physical_rows")
        choices[j]=(NAMES[rule],change,cert)
    return choices
