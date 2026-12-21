"""Restore fields within a physical [number] slot.

Keep the author-date interpretation separate from the comma grammar.
Do not dispute an existing complete clause merely because a different
punctuation or expansion is possible.
"""
from collections import Counter
from copy import deepcopy
import re
from printed.reference_pages import key,plain
from printed import reference_profiles as sections
from printed import reference_strips as geom
from printed import reference_square_sequence as sq

NAMES=("numbered_initials_before_edition","numbered_printed_degree","numbered_meeting_month",
   "numbered_year_as_range","numbered_website_in_authors","numbered_website_in_title",
   "numbered_same_quote_twice","numbered_journal_replaces_title","numbered_quote_after_leaf",
   "numbered_duplicated_column","numbered_missing_between_heads","numbered_recover_profile",
   "numbered_locator_and_issue","numbered_dotted_issue","numbered_joint_issue",
   "numbered_printed_abbreviation","numbered_page_range","numbered_article_locator",
   "numbered_page_in_other_font","numbered_issue_in_caption","numbered_issue_letter",
   "numbered_site_title","numbered_locator_in_exact_tail","numbered_before_imprint_page",
   "numbered_source_url_only")
_ALL=("title","source","volume","issue","pages","year","publisher","doi","editor","container_title","authors_raw")
_NOTES=("et_al","authors")
_EXPLICIT=re.compile(r"(?i)\b(?:pp?\s*[.]\s*|pp(?=\d)|article\s*)(e?\d{1,7}(?:\s*[-–]\s*\d{1,7})?)\b")
_NO=re.compile(r"(?i)\b(?:no|issue)[., ]?\s*(\d{1,3}[a-z]?(?:[-–]\d{1,3})?)\b")

def _old(r):
    return (r.get("style")=="bracketed"and r.get("uid")and r.get("raw")and r.get("page")
      and not (r.get("printed_structure")or r.get("source_review")or r.get("manual"))
      and (r.get("confidence")or{}).get("source")=="layoutx_region"
      and not any(isinstance(r.get(k),(dict,list))for k in _ALL))

def _byline(x):
    return {k:x[k]for k in ("authors_raw","authors","et_al")if x.get(k)}

def _range(r,x,p,full):
    a,b,c,y=[key(r.get(k))for k in ("title","source","authors_raw","year")]
    t,s,h,z=[key(x.get(k))for k in ("title","source","authors_raw","year")]
    v,i,q=[key(x.get(k))for k in ("volume","issue","pages")]
    vol,ix,no=[key(r.get(k))for k in ("volume","issue","pages")]
    # Reserve the printed page range for an unambiguous explicit label, never
    # a guessed expansion, access date, volume-like number or author initial.
    if not s or s!=b or not t or not y or y!=z or v!=vol or not v:return
    printed=p["full_text"];raw=key(r["raw"])
    if a!=t or c!=h:
        if not a or not t or not c or not h or no or not q or len(q)<3 or not ix==i:return
        old=sections._Q.fullmatch(sq._HEAD.sub('',plain(r["raw"]).replace("*","")))
        now=sections._Q.fullmatch(sq._HEAD.sub('',printed))
        if not old or not now or key(old[3])!=key(now[3]) or min(len(a),len(t))<14:return
        if a!=t:
            if c!=h or not raw.startswith(str(r["num"])+c):return
            p["unverified_prior_locator"]=dict(title=r["title"])
            p["source_variant"]=dict(title=x["title"],original=r["title"],location="old_title")
        else:
            if not raw.endswith(t+key(now[3])):return
            p["unverified_prior_locator"]=dict(authors_raw=r["authors_raw"])
            p["unverified_byline"]=[r["authors_raw"]]
    if (ix and ix!=i):
        if (a==t and raw==full and len(ix)<len(i)and i.startswith(ix)and no==q
            and any(key(m[1])==i for m in _NO.finditer(printed))):
            if re.fullmatch(r"\d+[a-z]",i):return 20,dict(issue=x["issue"])
            if re.fullmatch(r"\d+[-–]\d+",x["issue"]):return 14,dict(issue=x["issue"])
        return
    delta={}
    if not ix and i and any(key(m[1])==i for m in _NO.finditer(printed)):delta["issue"]=x["issue"]
    where=[m for m in _EXPLICIT.finditer(printed)if q and key(m[1])==q]
    if q and not no and len(where)==1 and s in key(printed[:where[0].start()])and z in key(printed[where[0].end():]):
        delta["pages"]=x["pages"]
        p['locator_label']=where[0][0]
    if not delta or (ix!=i and "issue"not in delta):return
    if not (raw==full or raw.startswith(full)or a!=t or c!=h or s+vol+ix in raw and q in raw and y in raw):return
    if a!=t:return 18,delta
    if c!=h:return 22,delta
    if "issue"in delta:return 12,delta
    if p.get('unresolved_printed_page_range'):return 15,delta
    if len(q)<2:return
    if any(x0 in x["pages"]for x0 in "-–"):return 16,delta
    return 17,delta

def _changes(r,x,p,others):
    a,b,c,y=[key(r.get(k))for k in ("title","source","authors_raw","year")]
    t,s,h,z=[key(x.get(k))for k in ("title","source","authors_raw","year")]
    raw=key(r["raw"]);full=key(p["full_text"]);u=p["heading"]
    if not raw.startswith(u)or r.get('num')!=int(u):return
    if r.get("et_al")and "authors"in x and not x.get("et_al") and c!=h:return
    if any(r.get(k)and key(r.get(k))!=key(x.get(k))for k in ("publisher","editor","doi","container_title")):return
    same=raw==full
    safe=all(not r.get(k)or key(r[k])==key(x.get(k))for k in ("volume","issue","pages"))
    by=_byline(x);loc={k:x[k]for k in ("volume","issue","year","pages","source","publisher")if x.get(k)}
    if s and t and r.get("pages")and safe and p.get("tail")and c==h and y==z:
        if (a and t.startswith(a) and b.endswith(s) and len(a)>=12 and a+b==t+s and
            same and p["style"]=="page"and (q:=sections._Q.fullmatch(sq._HEAD.sub('',p["full_text"]))) and
            key(q[2])==t and key(''.join(v['text']for v in p["first"]))==u+c+a):
            return 8,dict(title=x["title"],source=x["source"])
        if (p["style"]=="column"and len(p["first"])>=3 and not same and
           len(a)>=13 and b.endswith(s)and t not in raw and "<sub>"in r["raw"]):
            start,middle,end=[key(t0["text"])for t0 in (p["first"][0],p["first"][1],p["first"][-1])]
            # One displaced line was duplicated before the missing center.
            if len(p["first"])==3 and raw==start+end+full[len(start):] and middle in b and len(middle)>14:
                p["duplicate_line"]=p["first"][-1]
                return 9,dict(title=x["title"],source=x["source"])
    if s and t and p.get("tail")and safe and (not y or z!=y)and h and not same:
        left=key("".join(w["text"]for w in p['first']))
        right=key("".join(w["text"]for w in p["tail"]))
        tails=[j for j,y0 in others if key(y0.get("raw"))==right]
        if len(tails)==1 and raw.startswith(left):
            if (raw==left and not a and not b and not y and full==left+right
                  and c==left[len(u):]and h in c and right.endswith(z)):
                p["partner_slot"]=tails[0]
                return 10,dict(loc,title=x["title"],**by)
            if (p["style"]=="column"and y and y in raw[len(left):]and sections._BIO.search(r["raw"])and
                    h.startswith(left[len(u):])and len(left)>18 and t in right and s in right and z in right):
                p.update(partner_slot=tails[0],profile_suffix=r["raw"],disjoint_header=True)
                return 11,dict(loc,title=x["title"],**by)
    if same and t and s and y==z and safe:
        if (x.get("publisher")and not r.get('publisher')and c and h.startswith(c+a)and
                len(a)>=3 and len(x.get("authors",[]))>=3 and a in h and b in h and
                re.search(r"\d(?:st|nd|rd|th) ed\.$",x["title"])):
            return 0,dict(loc,title=x["title"],**by)
        if (p.get("inline_year")and c==h and "(pp."in p["full_text"]and
              " In "in p["full_text"]and x.get("publisher")and r.get("pages")and (a+b)in full and
              re.match(r"[A-Z][a-z]{2,10}\)\.",plain(r.get("title")))):
            return 2,dict(loc,title=x["title"])
        if (a and c==h and t==a+b and len(a)>9 and len(b)>3 and
            re.fullmatch(r'“[^“”]{8,276},\s*[^“”]+“',p['full_text'][p['full_text'].find("“"):p['full_text'].rfind("“")+1])
            and r.get("pages")and s not in b):
            return 6,dict(title=x["title"],source=x["source"])
        if a==s and c==h+t and not b and r.get("pages") and len(t)>=14 and len(h)>2:
            return 7,dict(title=x["title"],source=x["source"],**by)
        if (p.get("inline_year") and z and a+"pp"==t+s and b.startswith("pp") and x["source"].endswith(", pp") and
            x.get("volume")and b=="pp"+key(x["volume"])and r.get("pages")):
            p["separate_note"]=r["source"]
            return 23,dict(title=x["title"],source=x["source"][:-4],**by)
        if (a==t and b==s+key(x.get("volume"))+key(x.get("issue"))and x.get("pages")and
            x.get("volume") and x.get("issue") and c==h and not r.get("volume")and not r.get("issue")):
            k=13 if re.search(r" \d+\.\d+$",plain(r["source"]))else 19
            return k,loc
    if (not same and p.get("inline_year")and a==s and s and c==h and y==z and
           "ºC"in x.get("title","") and "°C"in r["raw"]and "°C"in r.get("source","")
           and key(r["raw"].replace("°C","ºC"))==full and not r.get("pages")):
        return 1,dict(title=x["title"],source=x["source"])
    if (same and t and s and x.get("pages") and p.get("inline_year")and y!=z and len(y)==4
        and y==key(x["pages"])[-4:] and not r.get("pages") and a and h.startswith(c+a)and c
        and s in b and x.get("issue")and len(x["authors"])>=3 and safe):
        return 3,dict(loc,title=x["title"],**by)
    if same and p.get("access_locator")and not h and not a and not b and not y and s and s==key(p["access_locator"]):
        if p.get("missing_title")and c==s and p["access_locator"].startswith("https://"):
            p["unverified_byline"]=[r["authors_raw"]]
            return 24,dict(source=x["source"])
        if p.get("heading_first")and t and c==t+"onlineavailable"+s:
            p["unverified_byline"]=[r["authors_raw"]]
            return 21,dict(title=x["title"],source=x["source"])
    if (same and p.get("group_byline")and t and not s and h==c+a+b and z==y and
        a and b and c and "["+x["title"]+"]" in p["full_text"]and not r.get("pages")):
        # All three old fields form a complete institutional hierarchy.
        # A bracket may denote a dataset instead of an article. Report a
        # second reading from diagnostics, without displacing this slot.
        return
    if same and p.get("access_locator")and x.get("title")and s==key(p["access_locator"]):
        if not a and not b and c and t in c and h and c.startswith(h+t)and not y:
            return 4,dict(title=x["title"],source=x["source"],**by)
        if a==t+s and not b and c==u+h and y and p.get("separate_note")and y in p["separate_note"]:
            p["unverified_prior_locator"]=dict(year=r["year"])
            return 5,dict(title=x["title"],source=x["source"],**by)
    return _range(r,x,p,full)


def _route(f,items):
    pages=sq.pages(f,items)
    if not pages:return {}
    heads=geom.labels(f,pages)
    freq=Counter(h[0]for h in heads)
    proposals={}
    for j,h in enumerate(heads):
        u,n,c,i=h
        if freq[u]!=1:continue
        prev=heads[j-1]if j else None;nxt=heads[j+1]if j+1<len(heads)else None
        if not (prev and prev[0]+1==u or nxt and nxt[0]==u+1):continue
        ix=[k for k,t in enumerate(items)if t.get("num")==u and t.get("page")==n
                and sq._HEAD.match(plain(t.get('raw')))]
        if len(ix)!=1:continue
        k=ix[0];r=items[k]
        if not _old(r):continue
        if not (m:=sections._slot(f,[],h,prev,nxt)):continue
        x,p,uid,box=m
        others=[(q,t)for q,t in enumerate(items)if q!=k and t.get("page")==p.get("last_page",n)]
        if not (edit:=_changes(r,x,p,others)):continue
        pos,data=edit
        delta={a:v for a,v in data.items()if v and (r.get(a)!=v if a in _NOTES else key(v)!=key(r.get(a)))}
        if ("authors"in delta and data.get("authors_raw")and
              re.search(r"</?(?:sub|sup)>",str(r.get("authors_raw")or""),re.I)and
              key(data["authors_raw"])==key(r["authors_raw"])):delta["authors_raw"]=data["authors_raw"]
        if not delta:continue
        if any(key(v)not in key(p["full_text"])for a,v in delta.items()if a not in _NOTES):continue
        p.update(mode="square_fields",comparison="explicit_ordinal_boundaries",expected=x)
        proposals[k]=(NAMES[pos],delta,p)
    return proposals

def route(f,items):
    if not getattr(f,"read_units",None)or not sq.pages(f,items):return {}
    if not hasattr(f,"supplemental_numbers"):f.supplemental_numbers={}
    signature=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
        tuple(repr(r.get(k))for k in _ALL+("authors",)),bool(r.get("printed_structure")),
        bool(r.get("manual")),bool(r.get("source_review")),(r.get("confidence")or{}).get("source"))for r in items)
    if signature not in f.supplemental_numbers:f.supplemental_numbers[signature]=_route(f,items)
    return f.supplemental_numbers[signature]

