"""Recover the partition of an already recorded author-date entry from type,
page placement, a repeated hanging margin and independent literal readings.

A representation error may preserve all characters but put entire field runs
in the byline.  The script-order proof only identifies the damaged slot.  The
replacement always comes from the physically ordered, independently read row.
"""
from collections import defaultdict
from copy import deepcopy
import re
from printed.reference_pages import key,plain
from printed import reference_dates as rd
from printed import reference_wordbreaks as spelling
from printed import reference_date_slots as vacant
from printed import reference_date_rows as lines
from printed import reference_publications as pub

NAMES=("date_shifted_into_publication","date_shifted_into_article","date_shifted_thesis",
       "date_shifted_first_issue","date_shifted_edition","date_displaced_script",
       "date_shifted_newsletter","date_omitted_serial_number","date_separator_inside_caption",
       "date_journal_start_only","date_complete_before_doi","date_serial_at_turn",
       "date_serial_marked_bound","date_explicit_month_after_source","date_quoted_publishing_body",
       "date_period_and_issue","date_article_instead_of_caption","date_degree_designation",
       "date_chapter_editor","date_press_not_title","date_imprint_split_state",
       "date_imprint_hangul","date_imprint_latin","date_official_website",
       "date_imprint_volume_count","date_quoted_website","date_edition_and_place",
       "date_translation_contributors","date_chapter_with_press","date_hanging_broken_bracket")
_FIELDS=("title","source","year","volume","issue","pages","editor","publisher","container_title","doi")
_KO=re.compile(r"[가-힣]")
_THESIS=re.compile(r"(.{8,156}?)\.\s*([가-힣 ]{2,21}대\s*(?:학\s*교|학|\s+학\s*원)(?:\s*[가-힣 ]{1,12}대학원)?\s*,\s*[석박]\s*사\s*학\s*위\s*논\s*문)\.?$")
_HAMPER=re.compile(r"(?i)[「」『』〈〉<>“”\"]|(?:\b(?:edited|editors?|translated|translators?|editors?|eds|et al)\b|[외편] |[가-힣] 옮김|[가-힣] 공역)|\.\s+(?:[Ii]n|[Ff]rom)\s|\(\s*pp?[.]|\d\s*[-–~]\s*\d+\s*$")
_PAREN=re.compile(r"\([^()]{1,86}\)")
_BAD_LOCATION=re.compile(r"(?i)\b(?:journal|journalism|volume|issue|winter|annual|summer|studies|stud(?:y|ies)|unpublished|abstract|retrieved|symposium|edited|conference|thesis)\b|[0-9;]|(?:학회지|논문집|논문|제[권호])")
def streams(s):
    return "".join(_KO.findall(s)),_KO.sub("",s)

def _scribes(p):
    """The alternate layout must put all script runs in physical order."""
    text=p["rest"]
    if not (who:=pub.names(p["byline"],p))or len(who)>14:return
    if any(not re.fullmatch(r"[가-힣]{2,5}",n)for n in who)and not (
          len(who)==1 and re.fullmatch(r"[가-힣]{2,11}(?:연구원|연구소|학회|재단|협회)",who[0])):return
    if q:=_THESIS.fullmatch(text):
        kind="thesis";x=dict(title=q[1],source=q[2])
    elif q:=re.fullmatch(r"([가-힣 ]{8,120})\.\s*([가-힣 ]{2,26}연구소)[., ]+\s*(창간호)\.?",text):
        kind="opening_issue";x=dict(title=q[1],source=q[2],issue=q[3])
    elif q:=re.fullmatch(r"([가-힣 ]{4,39}\s*\([0-9]{1,2}판\))\.\s*([가-힣]{2,8}사)\.",text):
        kind="edition";x=dict(title=q[1],source=q[2])
    elif q:=re.fullmatch(r"([A-Z0-9]{2,6}[가-힣 ]{12,89})\.\s*([가-힣 ]{2,26}연구소,\s*[가-힣]{0,4}연구보고서 \d{4}-\d{1,3})\.",text):
        kind="report";x=dict(title=q[1],source=q[2])
    elif q:=re.fullmatch(r"([A-Z가-힣 ]{6,61})\.\s*([A-Z]{1,9} 뉴스레터) 제(\d{1,4})호\.?",text):
        kind="newsletter";x=dict(title=q[1],source=q[2],issue=q[3])
    elif q:=re.fullmatch(r"([가-힣 ]{10,124})\.\s*([가-힣]{2,6}[과와]\s+[가-힣]{2,8}) (\d{1,3})\((\d{1,3})\),\s*("+rd.RANGE+r")\.",text):
        kind="period";x=dict(title=q[1],source=q[2],volume=q[3],issue=q[4],pages=q[5])
    else:return
    p["form"]=kind
    x.update(authors_raw=p["byline"],authors=who,year=p["year"])
    return x

def _script(p,old,r):
    """Require complete script projections in the same order and a dated
    occurrence preceded by title content in the stored author field."""
    if (p.get("suffix")or key(r.get("year"))!=p["year"] or
        p["year"]not in old or not old.startswith(key(p["byline"]))):return
    h=key(r.get("authors_raw"));yr=p["year"];u=key(p["byline"])
    if not h or not h.startswith(u)or not old.startswith(h+yr)or len(h)<len(u)+4:return
    body=key(p["full_text"]);a,b=streams(body);c,d=streams(old)
    if len(a)<10 or (a,b)!=(c,d)or not b.startswith(yr)or not old.startswith(a[:min(6,len(h))]):return
    if not (x:=pub.parse(p)or _scribes(p)) or key(x["authors_raw"])!=u:return
    if not _KO.search(x["title"])or x.get("et_al")or r.get("et_al"):return
    t=key(x["title"]);s=key(x["source"])
    if p["form"]=="period":
        if (not rd._KNAMES.fullmatch(p["byline"])or not x.get("pages")or
            key(r.get("pages"))!=key(x["pages"]) or old.replace(yr,"",1)!=body.replace(yr,"",1)):return
        rule=0 if len(h)>len(u+t) else 1
    else:
        rule={"thesis":2,"opening_issue":3,"edition":4,"report":5,"newsletter":6}.get(p["form"])
        if rule is None:return
    if any(key(value)not in body for k,value in x.items()if k!="authors"):return
    p.update(stream_match={"hangul":a,"other":b,"old_year_after":len(h),"print_year_after":len(u)})
    return rule,x

def _book(p,x,r):
    kind=p["form"];s=x["source"];t=x["title"];a=key(r.get("title"));b=key(r.get("source"))
    y=key(t);z=key(s)
    if (x.get("doi") or r.get("pages")or r.get("issue")or r.get("volume")or
           r.get("container_title")or r.get("editor")or r.get("publisher")):return
    if kind=="official" and "Retrieved from "in p["rest"] and s.endswith(" Official Website"):
        if a==key(p["rest"]) and z.startswith(key(x["authors_raw"])) and not b:return 23
        return
    if kind=="web" and not a and y in b and z in b and p.get("separate_note")and len(z)>24:
        return 25
    if kind=="book" and re.fullmatch(r"[가-힣 ]{2,7}\s*:\s*[가-힣 ]{2,31}",s):
        if (m:=re.fullmatch(r"([가-힣0-9 ]{6,121})\s*(\([가-힣]{2,5}(?:,\s*[가-힣 ]{2,6})+\s+역\))",t)):
            if not a.startswith(key(m[1])) or not y.startswith(a) or len(a)<=len(key(m[1])):return
            p["separate_note"]=m[2]
            x.update(title=m[1].strip())
            return 27
        if (m:=re.fullmatch(r"([가-힣 ]{4,61}:\s*[가-힣 ]{2,30},\s*[가-힣 ]{2,30},\s*[가-힣 ]{2,50})>",t)):
            if not y.startswith(a+b) or not a or not b:return
            p["terminal_bracket"]=">"
            x["title"]=m[1]
            return 29
    if (kind=="book"and (m:=re.fullmatch(r"([A-Z][a-zA-Z ]{2,33}:\s*[A-Z][a-zA-Z ]{3,63} Press), (\d{1,4})",s)) and
        re.fullmatch(r"[A-Za-z ]{6,221}:\s*[a-zA-Z ]{2,39},\s*[a-zA-Z ]{2,39},\s*[a-zA-Z ]{2,39}",t)and y.startswith(a+b)and a and b):
        x.update(source=m[1],pages=m[2])
        return 8
    if not a.startswith(y)or len(a)==len(y)or len(y)<5:return
    if a+b!=y+z and not (a==y+z and b in z):return
    if _HAMPER.search(t) or "://"in s or t.endswith(("-",":",",","/",".")):return
    unmarked=_PAREN.sub("",t)
    if re.search(r"[.?!]\s|\)\.\s|\b(?:ed|pp|al)\.",unmarked):return
    if kind=="press":
        if a==y+z and not b and s.endswith(" Press"):return 19
        return
    if kind!="book"or ":"not in s or s.count(":")!=1 or _BAD_LOCATION.search(s):return
    place,publisher=map(str.strip,s.split(":"))
    if (not (2<=len(key(place))<=26 and 2<=len(key(publisher))<=72)or
            re.search(r",.*[,]|(?:^| )\w{1,2}$",place)and ","not in place and len(key(place))>2 or
            not (re.fullmatch(r"[가-힣 ]{2,8}",place)or re.fullmatch(r"[A-Z][A-Za-z ,]{1,30}",place))):return
    if not (_KO.search(publisher)or re.match(r"[A-ZÀ-Þ]",publisher))or publisher.endswith(("-","&",",")):return
    if not (a.startswith(y+key(place)[:2])or b and a+b==y+z):return
    if b and a!=y+z:return 20
    if _KO.search(s):return 21
    if re.search(r"(?i)\((?:\d+[^()]{0,7})?ed\.\)",t):return 26
    return 22


def _slot(p,x,r,raw):
    a,b=key(r.get("title")),key(r.get("source"))
    t,s,z=key(x["title"]),key(x.get("source")),key(x["year"])
    if not s or t==a or key(r.get("authors_raw"))!=key(p["byline"])or key(r["year"])!=z:return
    whole=key(p["full_text"]);kind=p["form"]
    if not a in whole or not b in whole:return
    if len(t)<5 or re.search(r"[\ue000-\uf8ff]",x["title"]):return
    vol,issue,pg=map(lambda k:key(x.get(k)),("volume","issue","pages"))
    if raw!=whole:
        if (kind!="period" or not vol or not pg or issue or r.get("volume")or
            not whole.endswith(s+vol+pg) or raw!=whole[:-len(vol+pg)]+pg or
            not t.startswith(a+b) or len(a)<15 or len(b)<4 or key(r.get("pages"))!=pg):return
        p.update(absent_volume=vol)
        return 7
    if (kind=="press"and x["source"].endswith(" Press")and r.get("pages")and
             (m:=re.fullmatch(r"(.{6,278}?)\.\s+In:?\s+([A-ZÀ-Þ][^()]{3,163}?)\s+\(Eds?\.\),?\s+(.{7,257}?)\s*\(pp[.]\s*("+rd.RANGE+r")\)",x["title"]))):
        if (not a.startswith(key(m[1])+"in")or not key(m[4])==key(r["pages"])or
                re.search(r"\bIn\s+[A-Z]",m[1])or not pub._sane(m[3])):return
        x.update(title=m[1].strip(),publisher=x["source"],source=m[3].strip(),container_title=m[3].strip(),
                 pages=m[4],editor=m[2].rstrip(", "))
        return 28
    if kind in ("press","book","official","web"):return _book(p,x,r)
    if kind=="degree":
        if a.startswith(t)and len(a)>len(t)and a+b==t+s and re.search(r"사\s*학\s*위\s*논\s*문",x["source"]):return 17
        return
    if kind=="chapter":
        if (not a.startswith(t+"in")or not pg or not x.get("editor")or not x.get("publisher") or
                " In "not in p["rest"]or re.search(r"(?i)\.\s+in\s",x["title"]) or
                (r.get("container_title")and key(r["container_title"])not in (b,s))):return
        return 18
    if kind=="month":
        if a==t+s and issue and issue==b:return 13
        return
    if kind=="press_range":
        if not _HAMPER.search(x["title"])and a==t+s and b==pg and s.endswith("publishinghouse"):return 24
        return
    if kind not in ("period","marked","quoted","article","single")or not pg or not(vol or issue):return
    if not len(s)>=3 or len(t)<7 or " In "in x["title"]and "(Ed"in x["title"]:return
    if kind=="marked"and x.get("publisher")and a==s and key(x["publisher"])in key(r.get("publisher")):return 14
    if kind=="marked"and a==t+s and (s==b or b==vol+issue):return 12
    if t.startswith(a+b) and len(a)>9 and len(b)>3 and x["title"].count(",")>=2:return 8
    if s.startswith(a)and len(a)>3 and t in b and s in b:return 11 if p.get("tail")else 9
    if (a not in (t+s,t+s+vol,t+s+vol+issue,t+s+vol+issue+pg,s+vol,s)or not
          (b in ("",s,vol,issue,vol+issue,pg)or (t in b and s in b)or b in vol+issue+pg)):return
    if kind=="article"and a==s+vol:return 16
    if x.get("doi"):return 10
    if p.get("tail"):return 11
    return 15

def _delta(f,p,x,r,rule):
    body=key(p["full_text"])
    # A frozen, credible locator may not be sacrificed for a more complete heading.
    for name in ("volume","issue","pages","publisher","editor","container_title","doi"):
        former=key(r.get(name))
        if not former:continue
        if not x.get(name):
            if former not in body:return
            if (name=="container_title" and former==key(r.get("title"))and p["form"]=="degree"):
                x[name]=x["source"]
            continue
        if former==key(x[name]):continue
        if (former in body and name in ("publisher","container_title","editor")):continue
        if former!=key(r["year"]) or name not in ("issue","volume"):return
    for k in ("title","source","publisher","container_title"):
        if k in x:
            x[k]=vacant._word(f,p,rd._style(x[k],r["raw"]),k)
            x[k],fold=spelling.joins(f,p,x[k])
            if fold:p.setdefault("word_support",[]).extend(fold)
    changes={k:v for k,v in x.items()if v and k in _FIELDS and key(v)!=key(r.get(k))}
    if "title"not in changes:return
    if rule<7:
        changes.update(authors=x["authors"],authors_raw=x["authors_raw"])
    if any(key(v)not in body for k,v in changes.items()if k!="authors"):return
    p.update(mode="author_date_partition",expected=x,heading=p["byline"],old_order=r["raw"])
    return NAMES[rule],changes,p

def _recover(f,source,r):
    if (r.get("style")!="authoryear"or not r.get("uid")or not r.get("year")or
            r.get("page")!=source["page"]or r.get("printed_structure")or r.get("manual")
            or r.get("source_review")or (r.get("confidence")or{}).get("source")!="layoutx_region"):return
    if any(isinstance(r.get(k),(list,dict))for k in _FIELDS):return
    raw=key(r.get("raw"));u=key(source["byline"]);yr=source["year"];w=key(source["full_text"])
    if not u or len(raw)<16 or not raw.startswith(u)or key(r["year"])[:4]!=yr:return
    p=deepcopy(source)
    if raw!=w and not raw.startswith(u+yr):
        if not (a:=_script(p,raw,r)):return
        rule,x=a
    else:
        if not (x:=pub.parse(p)):return
        if (rule:=_slot(p,x,r,raw))is None:return
    return _delta(f,p,x,r,rule)

def _resolve(f,items):
    old=defaultdict(list)
    for i,r in enumerate(items):
        if r.get("style")=="authoryear"and r.get("year")and r.get("raw"):
            old[(r.get("page"),key(r.get("year"))[:4],key(r["raw"])[:2])].append(i)
    observations=defaultdict(list)
    seen=defaultdict(list)
    for i,r in enumerate(items):
        if r.get("title"):seen[(key(r["title"]),key(r.get("year")))].append(i)
    for source in lines.entries(f,items):
        who=key(source["byline"])
        positions=old.get((source["page"],source["year"],who[:2]),())
        touched=[]
        for i in positions:
            if v:=_recover(f,source,items[i]):
                if any(j!=i for j in seen.get((key(v[1]["title"]),key(items[i]["year"])),())):continue
                touched.append((i,v))
        if len(touched)==1:observations[touched[0][0]].append(touched[0][1])
    return {i:q[0]for i,q in observations.items()if len(q)==1}

def route(f,items):
    if not getattr(f,"read_units",None):return {}
    if not hasattr(f,"entry_partitions"):f.entry_partitions={}
    fingerprint=tuple((r.get("uid"),r.get("page"),r.get("style"),r.get("raw"),r.get("authors_raw"),
        tuple(repr(r.get(k)) for k in _FIELDS),bool(r.get("printed_structure")),bool(r.get("manual")),
        bool(r.get("source_review")),r.get("et_al"),(r.get("confidence")or{}).get("source"))for r in items)
    if fingerprint not in f.entry_partitions:
        f.entry_partitions[fingerprint]=_resolve(f,items)
    return f.entry_partitions[fingerprint]


def keep_occurrences(rows,selected,audit):
    """Protect the identity of an older recovery of exactly the same printing.

    Include candidates whose switch is currently off. Turning off an old
    rule must never transfer its slot to a duplicate under a different rule.
    """
    seen=defaultdict(list)
    for v in audit:
        if v["rule"]in NAMES or v["reason"]not in ("printed_title_and_imprint","disabled"):continue
        i=v["index"];r=rows[i];patch=v["after"]
        t=key(patch.get("title",r.get("title")))
        y=key(patch.get("year",r.get("year")))
        if t and y:seen[(t,y)].append(i)
    for v in audit:
        if v["rule"]not in NAMES or v["choice"]!="B":continue
        i=v["index"]
        m=seen.get((key(v["after"]["title"]),key(rows[i].get("year"))))
        if not m:continue
        selected.pop(i,None)
        v.update(choice="A",reason="existing_complete_entry")
        v["proof"]=dict(v["proof"],other_recovered_slots=[j+1 for j in m])

