"""Compete with the existing field structure of a closing-year entry.
The evidence parser never uses the saved structure to infer the new reading.
"""
from collections import defaultdict,Counter
from copy import deepcopy
import re
from printed.reference_pages import key,plain
from printed import reference_terminal_rows as bands
from printed import reference_end_imprints as final

NAMES=("closing_inner_book_in_thesis","closing_source_as_article","closing_work_in_byline",
       "closing_title_and_journal_join","closing_title_and_press_join","closing_missing_title_and_byline",
       "closing_statute_number_in_title","closing_explicit_volume_issue","closing_label_after_quoted_source",
       "closing_source_publisher_outside","closing_quoted_research_group","closing_hanging_degree_line",
       "closing_book_place","closing_book_publisher","closing_press_after_comma",
       "closing_issuer_after_volume","closing_issuer_after_issue","closing_running_issue_label",
       "closing_restored_source","closing_running_issue_in_source","closing_explicit_volume",
       "closing_institution_after_series","closing_cjk_collected_issue","closing_leading_volume_in_source")
_FIELDS=("authors_raw","title","source","year","volume","issue","pages","publisher","doi",
         "container_title","editor","notice_no")

def _eligible(r):
    return (r.get("style")=="authoryear"and r.get("uid")and isinstance(r.get("page"),int)
        and not (r.get("printed_structure")or r.get("manual")or r.get("source_review"))
        and (r.get("confidence")or{}).get("source")=="layoutx_region"
        and r.get("raw")and all(not isinstance(r.get(k),(list,dict))for k in _FIELDS))

def _unchanged(r,x):
    for k in ("year","publisher","volume","editor","doi","pages","container_title","notice_no"):
        if k=="container_title"and r.get(k)and key(r[k])==key(x.get("source")):continue
        if r.get(k)and key(r[k])!=key(x.get(k)):return False
    return not r.get("et_al")or x.get("et_al")

def _same(stored,new):
    return key(stored)==key(new)

def _restore_spaces(r,x,p):
    """A page line break can land inside a Korean word. Prefer the earlier raw
    spacing only for a literal match of the corresponding letters and punctuation.
    """
    raw=plain(r["raw"])
    for k in ("title","source","publisher"):
        val=x.get(k)
        if not val or val in raw or not re.search('[가-힣]',val):continue
        tight="".join(val.split())
        if len(tight)<4 or len(tight)>300:continue
        compact="".join(raw.split())
        if compact.count(tight)!=1:continue
        start=compact.index(tight);ids=[i for i,s in enumerate(raw)if not s.isspace()]
        old=raw[ids[start]:ids[start+len(tight)-1]+1]
        if old!=val and len(old.split())>=len(val.split()):
            p.setdefault('earlier_spacing',{})[k]=dict(full=val,reading=old)
            x[k]=old

def _inside_title(r,x,p):
    # An article number in a statute, cultural asset identifier, etc. cannot
    # supply the issue if the series after the title gives its own explicit issue.
    a=plain(r.get('issue'));b=plain(x.get("issue"))
    if (not a or not b or a==b or not a.isdigit()or not p.get("marked_title")or not p.get("marked_source")
        or not p.get("printed_number_label")or a not in p["marked_title"]):return
    if not re.search(r"제\s*"+re.escape(a)+r"\s*호",p["marked_title"]):return
    if not re.search(r"(?<!\d)"+re.escape(b)+r"\s*호",p["printed_number_label"]):return
    p["label_in_title"]=dict(retained_in_title=a,actual=p["printed_number_label"])
    return True

def _edit(r,x,p):
    full=key(p['full_text']);raw=key(r['raw'])
    if not full or full!=raw or not _unchanged(r,x):return
    a,b,c,y=[key(r.get(k))for k in ("title","source","authors_raw","year")]
    t,s,h,z=[key(x.get(k))for k in ("title","source","authors_raw","year")]
    if not t or not h or not z or z!=y or not full.startswith(h+t):return
    if any(key(r[k])not in full for k in _FIELDS if r.get(k)):return
    if not p.get("marked_title")and p.get("form")!="bare":return
    label=key(p.get("printed_number_label"));locator=key(p.get("unlabeled_locator"))
    w=key(x.get("publisher"))
    if r.get("issue")and not _same(r["issue"],x.get("issue")):
        if not (a==t and c==h and _inside_title(r,x,p)):return
    # A source bearing an unlabelled number is left unchanged even if the
    # publication society can be identified beyond that number.
    keep_note=bool(locator and b and key(p.get("unlabeled_locator"))in b[len(s):])
    if p.get("unlabeled_locator")and w and b==s+locator+w:keep_note=True
    prefix=key(re.split(r"권",p.get("printed_number_label",""))[0]+"권")if "권"in p.get("printed_number_label","")else""
    if b and s and b not in {s,s+prefix,s+label,s+label+w,s+locator+w,s+locator,s+w,s+z,s+label+z,
                               s+'통권',s+'통권'+key(x.get("issue"))+'호',s+key(x.get("volume"))+key(x.get("issue"))}:
        if not (a and a+b==t+s or a==t+s and b in (label+w,label)):return
    if b and not s:
        # Existing citation treats the whole press statement as source.
        # It is already present. Never replace it with an empty source.
        return
    if c!=h and not (not c or c==h+t and a==s):return
    def delta(*allow):
        q={}
        for k,v in x.items():
            if k not in allow or not v:continue
            if k=="source"and keep_note:
                if not w or b!=s+locator+w:continue
                # Keep the entire untyped number with its existing printing.
                phrase=plain(r["source"])
                jump=[j for j in range(1,len(phrase))if phrase[j].isalnum()and key(phrase[j:])==w]
                if len(jump)!=1:continue
                v=phrase[:jump[0]].rstrip(" (,")
                if key(v)!=s+locator:continue
                p["preserved_source_note"]=v
            if k in ("authors","et_al"):
                if v!=r.get(k):q[k]=v
            elif key(v)!=key(r.get(k)):q[k]=v
        return q
    loc=("source","volume","issue","publisher")
    if a!=t:
        if not p.get("marked_title"):return
        nested=x["title"].split("』",1)
        if (a and t.startswith(a)and a+b==t+s and p.get("degree_clause")and c==h
                and len(nested)==2 and "『"in nested[0]and key(nested[0])==a and key(nested[1])):
            return 0,delta("title",*loc)
        if a==t+w and w and not b and c==h and p.get("form")=="book":
            return 4,delta("title",*loc)
        if p.get("marked_source")and s and len(t)>=5 and len(s)>=2:
            if not a and not b and not c and not r.get('authors'):
                return 5,delta("title","authors_raw","authors","et_al",*loc)
            if a==s and not b and (not c or c==h+t)and (not r.get("authors")or c):
                return (2 if c else 1),delta("title","authors_raw","authors","et_al",*loc)
            if a==t+s and c==h and not r.get("publisher"):
                return 3,delta("title",*loc)
        return
    if not c or h!=c:return
    patch=delta(*loc)
    if not patch:return
    if p.get('label_in_title'):return 6,patch
    if p.get("form")=="degree":
        if not b and s:return 11,patch
        return
    if not s and w:
        if p.get("imprint_after_place"):return 12,patch
        if p.get("book_imprint"):return 13,patch
        if p.get("press_after_title"):return 14,patch
        return
    if p.get("form")=="bare" and not (label and b==s and s):return
    if keep_note:
        if "publisher"in patch:return 21,patch
        return
    if "volume"in patch and "issue"in patch:return 7,patch
    if "issue"in patch:
        if p.get('printed_number_label','').rstrip().endswith("집"):return 22,patch
        if 'source'in patch:return 8,patch
        if b and p.get("marked_source"):return 8,patch
        return
    if "volume"in patch:
        if prefix and b==s+prefix and x.get("issue"):return 23,patch
        return 20,patch
    if "publisher"in patch:
        if "source"in patch and w:
            if p.get("imprint_in_parentheses"):return 9,patch
            return 10,patch
        if x.get("volume"):return 15,patch
        if x.get("issue"):return 16,patch
        return
    if "source"in patch:
        if not b and p.get("marked_source"):return 18,patch
        if label.startswith('통권')and x.get("issue")and b in {s+label,s+'통권'}:
            return (17 if b==s+'통권'else 19),patch
    return

def _material(f,items):
    where=defaultdict(list)
    for i,r in enumerate(items):
        if _eligible(r):where[key(r["raw"])].append(i)
    packets=[]
    for original in bands.entries(f,items):
        p=deepcopy(original)
        if not (x:=final.parse(p['full_text'],p)):continue
        spot=where.get(key(p["full_text"]),[])
        if len(spot)!=1:continue
        i=spot[0];r=items[i]
        if r["page"]!=p["page"]:continue
        _restore_spaces(r,x,p)
        e=_edit(r,x,p)
        if not e or not e[1]:continue
        k,change=e
        p.update(expected=x,comparison="physical_closing_year",anchor_slot=i+1)
        if any(key(v)not in key(p['full_text'])for a,v in change.items()if a not in ("authors","et_al")):continue
        packets.append((i,NAMES[k],change,p))
    counts=Counter(i for i,*etc in packets)
    return {i:(rule,part,p)for i,rule,part,p in packets if counts[i]==1}

def route(f,items):
    if not getattr(f,"read_units",None)or not any(_eligible(r)for r in items):return {}
    if not hasattr(f,"closing_structures"):f.closing_structures={}
    token=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
        tuple(repr(r.get(k)) for k in _FIELDS+("authors",)),bool(r.get("printed_structure")),
        bool(r.get("manual")),bool(r.get("source_review")),(r.get("confidence")or{}).get("source"))for r in items)
    if token not in f.closing_structures:f.closing_structures[token]=_material(f,items)
    return f.closing_structures[token]

