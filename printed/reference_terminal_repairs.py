"""Find an original printed entry when A split it across two records, or its
markup swallowed part of a quoted title. Only exact physical anchors are used.
"""
from copy import deepcopy
from collections import Counter,defaultdict
import re
from printed.reference_pages import plain,key
from printed.reference_sequence import _provenance
from printed import reference_terminal_rows as terminal
from printed import reference_end_imprints as im
from printed import reference_closing as closing

NAMES=("closing_broken_title_across_leaf","closing_broken_journal_same_block",
       "closing_first_digit_after_turn","closing_publisher_next_leaf","closing_publisher_next_row",
       "closing_controls_in_heading","closing_script_inside_heading","closing_syllable_in_heading",
       "closing_doubled_syllable_in_book","closing_inner_parens_in_journal","closing_unreadable_book",
       "closing_mismatched_authority_label","closing_cjk_character_in_heading",
       "closing_han_edition_publisher","closing_alphabet_in_thesis",
       "closing_shared_han_variant","closing_interposed_running_number","closing_issuer_and_caption")
def _basic(r):
    return (closing._eligible(r)and not r.get("num")and not any(r.get(k)for k in
        ("pages","editor","doi","notice_no","container_title")))

def _compact_fields(r,x):
    diff={}
    for k,v in x.items():
        if not v:continue
        if k in ("authors","et_al"):
            if key(r.get("authors_raw"))==key(x["authors_raw"]):continue
            if v!=r.get(k):diff[k]=v
        elif key(r.get(k))!=key(v):diff[k]=v
    return diff

def _split(i,r,j,o,x,p):
    if not (i!=j and _basic(o)and _basic(r)and r.get("page")==p["page"]and
            r['uid']==p["start_uid"]and not r.get("year")and o.get("year")==x["year"]and
            p.get("marked_title")and p.get("marked_source")):return
    front,tail=key(r['raw']),key(o['raw'])
    if not front or not tail or front+tail!=key(p["full_text"]):return
    if o["page"]!=p.get("last_page",p['page']):return
    first=p.get("first")or p.get("rows");last=p.get("tail")
    if last:
        if (key("".join(t['text']for t in first))!=front or key("".join(t['text']for t in last))!=tail
             or sum(o["uid"]in u for u in p["ocr_tail"].values())<2):return
    elif (r["uid"]!=o['uid']or not any(key("".join(t['text']for t in first[:m]))==front
                                           for m in range(1,len(first)))):return
    if any(r.get(k)and key(r[k])!=key(x.get(k))for k in ("volume","issue","publisher")):return
    a,s,c=[key(r.get(k))for k in ("title","source","authors_raw")]
    t,b,h=[key(x[k])for k in ("title","source","authors_raw")]
    if not (front.startswith(h)and b and t and len(t)>=6):return
    if o.get("title")and key(o["title"])not in (b,key(x.get("publisher"))):return
    result=_compact_fields(r,x)
    if not a and not s and c==front and len(front)>len(h)+7:
        if h+t in front and front[len(h+t):] and b.startswith(front[len(h+t):])and not last:
            kind=1
        elif last and (h+t).startswith(front)and b in tail and len(h+t)>len(front):
            kind=0
        else:return
    elif (a==t and c==h and s in (b,b+"제")and not o.get("title")
            and front.startswith(h+t+b)):
        if p.get("printed_number_label")and s==b+"제"and tail.startswith(key(x.get('issue'))):
            kind=2
        elif (x.get("publisher")and key(x["publisher"])in tail):
            kind=3 if last else 4
        else:return
    else:return
    p.update(second_part=dict(slot=j+1,raw=o["raw"],uid=o["uid"],page=o["page"]),
             comparison="joined_exact_complements",opening_index=i+1)
    return kind,result

def _twin(r,x,p):
    """The same Han character in the credited body and book title is misread
    twice. Preserve the imprint and require the actual print in both readings.
    """
    if (not _basic(r) or r["page"]!=p["page"]or r['uid']!=p['start_uid']or p.get("tail")
          or not p.get("book_imprint")or not p.get("imprint_in_parentheses")
          or r.get("source")or r.get("volume")or r.get("issue")or r.get("publisher")
          or r.get("year")!=x["year"] or not r.get("authors_raw")or not r.get("title")):return
    carry=[]
    for k in ("authors_raw","title"):
        a,b=r[k],x[k]
        if len(a)!=len(b)or not re.fullmatch("[一-龥]{5,}",a)or not re.fullmatch("[一-龥]{5,}",b):return
        diff=[(u,v)for u,v in zip(a,b)if u!=v]
        if len(diff)!=1:return
        carry.extend(diff)
    if carry[0]!=carry[1]or r.get("authors")!=[r['authors_raw']]:return
    if key(r["raw"])!=key(r["authors_raw"]+r["title"]+x["publisher"]+x["year"]):return
    p.update(comparison="byline_and_book_repeat_same_glyph",old_ocr=dict(byline=r["authors_raw"],
          title=r["title"],variant=list(carry[0])))
    return 15,_compact_fields(r,x)

def _edition(r,x,p):
    if not (_basic(r)and r['page']==p["page"]and r["uid"]==p["start_uid"]and
            x.get("year")==r.get("year")and key(x["authors_raw"])==key(r.get("authors_raw"))
            and p.get("marked_title")and not p.get("tail")):return
    if not closing._unchanged(r,x)or r.get("issue")and not closing._same(r["issue"],x.get("issue")):return
    a,s=[key(r.get(k))for k in ("title","source")];h=key(x["authors_raw"]);t=key(x["title"])
    full=key(p["full_text"]);raw=key(r["raw"]);b=key(x.get("source"));w=key(x.get("publisher"))
    if (not t or t==a or not full.startswith(h+t) or not raw.startswith(h+a)
        or not full.endswith(x["year"])or not raw.endswith(x["year"])):return
    rest=full[len(h+t):]
    if not a:
        if (s or r.get("publisher")or not p.get('book_imprint')or not p.get("imprint_in_parentheses")
            or r.get("volume")or r.get('issue')or len(t)>6 or not w):return
        # The only OCR block for this name/date has a book and press, with
        # no saved fields. A neighboring book cannot borrow their slot.
        other={};rx=im.parse(plain(r["raw"]),other)
        if not (rx and other.get("book_imprint") and len(key(rx["title"]))==len(t)and
                len(key(rx.get("publisher")))==len(w) and
                key(rx['authors_raw'])==h and rx['year']==x['year']):return
        p["old_edition_ocr"]=rx
        return 10,_compact_fields(r,x)
    old=plain(r["title"])
    if raw!=h+a+rest:
        if not (len(t)>24 and s and b and p.get("printed_number_label")and s!=b
            and len(p.get('line_folds')or[])and x.get("volume")and r.get("volume")and x.get('issue')and r.get('issue')
            and rest==b+key(p["printed_number_label"])+x["year"]
            and raw==h+a+s+key(p["printed_number_label"])+x["year"]):return
        pos=11
    elif "\ufffd"in old and p.get("marked_source"):pos=5
    elif re.search(r"[a-z]{2,}(?=[가-힣])|[가-힣][a-z]{2,}",old)and not re.search("[a-z]",x["title"]):
        pos=14 if p.get("degree_clause")else 6
    elif re.search(r"[가-힣][一-龥][가-힣]",old)and not re.search(r"[一-龥]",x["title"]):pos=12
    elif p.get("form")=="book":
        if re.fullmatch("[一-龥]{3,}",x["title"])and h==w and not s:pos=13
        elif p.get("book_imprint")and s==w and x.get("et_al")and len(t)>=8 and len(a)==len(t):
            # Two readings agree on repeated text, unlike the earlier OCR.
            left=x["title"].split(" ")[0]
            if len(left)<2 or x["title"].count(left)<2:return
            pos=8
        else:return
    elif (s==b and s and "(" in x["source"] and x["source"].count('(')==x["source"].count(')')
            and str(r["source"]).count("(")!=str(r["source"]).count(")")):pos=9
    elif (p.get("marked_source")and p.get("unlabeled_locator")and key(p["unlabeled_locator"]).isdigit()
             and b and w and s==b+key(p["unlabeled_locator"])+w and len(t)>=8 and len(t)==len(a)
             and p.get("imprint_in_parentheses")):pos=16
    elif (b and b==s and w and x.get("volume")and x.get("issue")and p.get("printed_number_label")
          and not p.get("marked_source")and len(t)==len(a)and len(t)>18):pos=17
    elif (p.get("marked_source")and s and b and len(t)>=6 and p.get("printed_number_label")
               and raw.count(rest)==full.count(rest)==1 and len(a)==len(t)):
        pos=7
    else:return
    if not (s==b or (s and (s.startswith(b)and s in rest or s==w))or not s and w or pos==11):return
    # If the publisher is already stored as the only source, preserve that field.
    delta=_compact_fields(r,x)
    if "publisher"in delta and s==w and not b:del delta["publisher"]
    if pos==9:delta["source"]=x["source"]
    if p.get("unlabeled_locator")and r.get("source")and key(p["unlabeled_locator"])in s[len(b):]:
        nm=key(p['unlabeled_locator'])
        part=plain(r["source"])
        ix=next((i for i,ch in enumerate(part) if ch.isdigit() and key(part[:i])==b),None)
        if ix is None or not part[ix:].startswith(p['unlabeled_locator']):return
        delta["source"]=part[:ix+len(p["unlabeled_locator"])]
        p["preserved_source_note"]=delta["source"]
    p.update(comparison="same_block_byline_date_and_imprint",old_ocr=dict(title=old,source=r.get("source")))
    return pos,delta

def packets(f,a):
    for raw in terminal.entries(f,a):
        p=deepcopy(raw)
        if not (x:=im.parse(p["full_text"],p)):continue
        where=_provenance(f,p["page"],p)
        if not where:continue
        p.update(start_uid=where[0],start_box=where[1])
        yield x,p

def _resolve(f,a):
    index=defaultdict(list);seen=defaultdict(list);identity=defaultdict(list)
    for j,t in enumerate(a):
        if t.get('raw'):index[key(t["raw"])].append(j)
        if t.get("title"):seen[(key(t['title']),key(t.get("year")))].append(j)
        if _basic(t):
            identity[(t.get("page"),t["uid"],key(t.get("authors_raw")),key(t.get("year")))].append(j)
    readings=list(packets(f,a))
    freq=Counter((p["page"],p['start_uid'],key(x['authors_raw']),x['year'])for x,p in readings)
    found=defaultdict(list)
    for x,p in readings:
        if (key(x["title"]),x["year"])in seen:continue
        line=key(p['full_text'])
        if line in index:continue
        pos=(p["page"],p['start_uid'],key(x['authors_raw']),x['year'])
        values=identity.get(pos,[])
        if len(values)==1 and freq[pos]==1:
            i=values[0]
            edit=_edition(a[i],x,p)
        elif not values:
            twins=[(k,out)for k,r in enumerate(a)if (out:=_twin(r,x,p))]
            if len(twins)==1 and freq[pos]==1:
                i,(k,change)=twins[0]
                p.update(expected=x)
                found[i].append((NAMES[k],change,p))
                continue
            pairs=[(left,line[len(left):])for left in index if len(left)>9 and line.startswith(left)and
                   line[len(left):]in index and len(index[left])==len(index[line[len(left):]])==1]
            if len(pairs)!=1:continue
            left,right=pairs[0];i=index[left][0];j=index[right][0]
            edit=_split(i,a[i],j,a[j],x,p)
        else:continue
        if not edit:continue
        k,change=edit
        if (change and k>=5 and re.match(r"^[●■∙•*]",a[i].get("authors_raw")or "")and
                key(a[i]["authors_raw"])==key(x["authors_raw"]) and
                "".join(key(t)for t in (a[i].get("authors")or[]))=="".join(key(t)for t in x["authors"])):
            change.update(authors=x["authors"],authors_raw=x["authors_raw"])
        if not change or any(key(v)not in line for name,v in change.items()if name not in ("et_al","authors")):continue
        p.update(expected=x)
        found[i].append((NAMES[k],change,p))
    return {i:z[0]for i,z in found.items()if len(z)==1}

def route(f,a):
    if not getattr(f,"read_units",None)or not any(_basic(r)for r in a):return {}
    if not hasattr(f,"recovered_terminals"):f.recovered_terminals={}
    token=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
        tuple(repr(r.get(k)) for k in closing._FIELDS+("authors",)),bool(r.get("printed_structure")),
        bool(r.get("manual")),bool(r.get("source_review")),(r.get("confidence")or{}).get("source"))for r in a)
    if token not in f.recovered_terminals:f.recovered_terminals[token]=_resolve(f,a)
    return f.recovered_terminals[token]

