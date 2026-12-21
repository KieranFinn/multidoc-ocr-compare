"""Adjudicate entries affected by a neighbouring date, title, or imprint.
A complete line sequence is required, including the hanging continuation.
"""
import re
from copy import deepcopy
from collections import defaultdict,Counter
from printed.reference_pages import key,plain
from printed import reference_terminal_rows as bands
from printed import reference_end_imprints as im
from printed import reference_closing as closing
from printed import reference_terminal_repairs as repair
from printed.reference_sequence import _provenance

NAMES=("closing_year_from_next_work","closing_annual_in_next_issue","closing_dates_on_ditto",
       "closing_next_script_in_record","closing_next_notice_in_article","closing_previous_text_in_names",
       "closing_year_after_pages","closing_lost_journal_before_pages","closing_duplicate_after_imprint",
       "closing_following_report_year","closing_journal_private_right","closing_period_in_byline",
       "closing_volume_adjoining_year","closing_spaced_name_and_journal",
       "closing_inner_release","closing_nested_document","closing_notice_angle_brackets",
       "closing_quoted_report_overrun")

def _cut(f,p,start,end):
    n=p["page"];c=p["column"];col=f.at(n)["columns"][c]
    if not 0<=start<end<=len(col)or end-start>6:return
    new=col[start:end];ocr=bands._vote(f,n,c,start,new)
    if len(ocr)<2:return
    return dict(page=n,column=c,at=start,rows=new,ocr=ocr,
                full_text=plain(" ".join(v["text"]for v in new)))

def _same(r,x,fields):
    return all(key(r.get(k))==key(x.get(k))for k in fields)

def _fix(r,x,p):
    v=repair._compact_fields(r,x)
    p.update(expected=x,previous_capture=dict(slot_raw=r['raw'],uid=r['uid']))
    return v

def _alias(p):
    """Alternate separators change no word or digit in the evidence."""
    full=p["full_text"];h=full
    if h.count("‧")and not h.startswith("‧"):
        h=h.replace("‧","·");p["name_separator"]="‧"
    if (t:=re.match(r"^([가-힣]{2,4})\s+[.]\s+([가-힣]{2,4})(?=,\s*「)",h)):
        h=h[:t.end()].replace(" . ","·")+h[t.end():];p["name_separator"]=t[0]
    if (t:=re.match(r"^([가-힣])\s([가-힣])(?=,\s*「)",h)):
        h=t[1]+t[2]+h[t.end():];p["spaced_name"]=t[0]
    if (h.count("\uf000")==h.count("』")==1 and "『"not in h and h.index("\uf000")<h.index("』")
         and re.search(r"」,?\s*\uf000[^『』]{2,22}』",h)):
        h=h.replace("\uf000","『");p["unpaired_marker"]="\uf000"
    if t:=re.search(r"(?i)(?<=』)\s*Vol[.]\s*(\d{1,3})(?=\s*\(\d{4}\)[.]?$)",h):
        p["vol_literal"]=t[0];h=h[:t.start()]+" "+t[1]+"권"+h[t.end():]
    if (h==full and re.search(r"제\s*\d+호,\s*[^,]+\s*처,\s*\d{4}[.]?$",h)
                 and (m:=re.fullmatch(r"(.+?,\s*[“「].+[”」],\s*[^,]+?\s*제\s*\d+호),\s*([가-힣]{3,14}처),\s*(\d{4})[.]?",h))):
        x=im.parse(m[1]+", "+m[3]+".",p)
        if x and not x.get("publisher"):
            p.update(public_body=m[2])
            return dict(x,publisher=m[2])
    if x:=im.parse(h,p):return x
    if m:=re.fullmatch(r"([가-힣]{2,5}),\s*([^,「」『』]{12,104}),\s*([가-힣 ]{2,29}?)\s+(제\s*\d+\s*집),\s*(\d{4})[,]",h):
        s=im._serial(m[3],m[4],p)
        if s and s.get("issue"):
            p.update(form="bare",before_pages=True)
            return dict(s,authors_raw=m[1],authors=[m[1]],title=m[2],year=m[5])

def _next(f,p):
    if not p.get("rows"):return
    n=p['page'];i=p['at']+len(p["rows"]);c=p["column"];col=f.at(n)["columns"][c]
    if i>=len(col):return
    head=col[i];first=p["rows"][0];last=p["rows"][-1]
    if (abs(first["box"][0]-head["box"][0])>4 or abs(head["size"]-first["size"])>1
            or not .8*head["size"]<head["baseline"]-last['baseline']<5*head["size"]):return
    return head,i

def _before(f,r,x,p,near,byraw):
    full=key(p["full_text"]);raw=key(r["raw"]);rest=raw[len(full):]
    if (not rest or not raw.startswith(full)or p.get("tail")or not r.get('year')
           or not r.get("title")or not _same(r,x,("authors_raw",))):return
    if not (nextline:=_next(f,p)):return
    h,j=nextline;n=p["page"];c=p["column"];tail=key(h["text"])
    if not (tail and rest.startswith(tail)and (len(f.ocr(n,tail))>=2 or
            rest==tail and len(byraw.get(rest,[]))==1 and key(r["title"])in tail and f.ocr(n,tail))):return
    same=key(r["title"])==key(x["title"])
    if (same and p.get("before_pages")and r.get("pages")and not r.get("source")and key(r["pages"])in rest
          and r["year"]==x["year"]and r.get("issue")==x["issue"]and not any(r.get(k)for k in ("doi","publisher","volume"))
          and re.fullmatch(r"(?i)pp?[.]\s*\d{1,4}[-–]\d{1,4}[.]?",plain(h['text']))and tail==rest):
        z=_cut(f,p,p["at"],j+1)
        if not z:return
        p.update(z);return 7,_fix(r,x,p)
    if r.get('pages')or r.get('editor')or r.get("container_title")or r.get("notice_no"):return
    p["adjacent_line"]=h
    if same and r["year"]!=x["year"]and raw.endswith(r["year"])and (
           x["year"]not in rest or x.get("source","").endswith("위원회")and
           re.search(r"\("+x["year"]+r"년\s*개정판\)",x["title"])):
        if (q:=near.get((n,c,j)))and q[0]and key(q[1]['full_text'])==rest and q[0]["year"]==r["year"]:
            if (r.get("doi")or r.get("publisher")or r.get("et_al")):return
            u,v=q
            p["adjacent_work"]=dict(heading=u["authors_raw"],title=u["title"],year=u["year"],rows=v.get("rows"))
            if (p.get("unlabeled_locator")and v.get("unlabeled_locator")and
                _same(x,u,("authors_raw",)) and key(r["source"])==key(x["source"]+p["unlabeled_locator"])
                and not r.get("volume")and not r.get("issue")):
                return 0,_fix(r,dict(year=x["year"]),p)
            if (x.get("issue")and r.get("issue")==x["issue"]and _same(r,x,("source",))
                and x.get("publisher")and not x.get("volume")and r.get("volume")==u.get("volume")and
                u.get("volume")and u.get("issue")and u.get("publisher")and u['authors_raw']!=x['authors_raw']):
                p["unverified_prior_locator"]=dict(volume=r["volume"])
                return 1,_fix(r,x,p)
        if (p.get("imprint_after_place")and p.get("form")=="book"and key(r.get("source"))==key(x["publisher"])
             and not any(r.get(k)for k in ("publisher","volume","issue","doi"))):
            q=_cut(f,p,j,j+2)
            if (not q or key(q["full_text"])!=rest or any(not re.fullmatch(
                   r"[-–—_]{3,},\s*『[^』]+』,\s*[가-힣]{2,7}:\s*[^,]+,\s*\d{4}[.]?",plain(v["text"]))for v in q["rows"])):return
            p["other_books"]=q
            return 2,_fix(r,dict(year=x["year"]),p)
        if (p.get("marked_title")and x.get("source","").endswith("위원회")and
               _same(x,r,("source",))and re.match(r"^[一-龥]{2,8}[.]\s*「",plain(h['text']))and
               r.get("doi")and key(r["doi"])in rest and not any(r.get(k)for k in ("issue","volume","publisher"))):
            p["unverified_prior_locator"]=dict(doi=r["doi"])
            return 3,_fix(r,dict(year=x["year"]),p)
        if (p.get("public_body")and x.get("issue")and _same(x,r,("source","issue"))and
              not r.get("volume")and not r.get("doi")and not r.get('publisher')
              and len(byraw.get(rest,[]))==1 and "논문집"in h["text"]):
            p["other_work_index"]=byraw[rest][0]+1
            return 9,_fix(r,x,p)
    if (not same and p.get("marked_source")and x.get("publisher")and
           not r.get("doi")and r.get("publisher")and r['year']==x["year"]and
           key(r["title"])in rest and key(r["publisher"])in rest and x.get("issue")==r.get("issue")and
           (not r.get("volume")or x.get("volume")==r.get("volume"))):
        if (x.get("volume")and key(r["source"])==key(x["source"]+p["printed_number_label"]+x["publisher"])
            and len(key(r["title"]))>=10 and key(r["title"])in tail and re.search(r"제\d{4}-\d+호",r["publisher"])):
            q=_cut(f,p,j,j+4)
            if not q or key(q["full_text"])!=rest:return
            p["following_notices"]=q
            return 4,_fix(r,x,p)
        if (p.get("name_separator")and len(x["authors"])>=2 and len(byraw.get(rest,[]))==1 and
                key(r.get("source"))==key(x["source"])and rest==tail):
            p["other_work_index"]=byraw[rest][0]+1
            return 8,_fix(r,x,p)

def _after(f,r,x,p,near):
    full=key(p["full_text"]);raw=key(r["raw"]);prior=raw[:-len(full)]
    if not prior or not raw.endswith(full)or not r.get("title")or not r.get("year"):return
    if p.get('tail'):
        if (not repair._basic(r)or not _same(r,x,("title","year","source","volume","issue"))
            or not x.get("volume")or not x.get("issue")or not x.get("publisher")or r.get("publisher")):return
        candidate=near.get((p['page'],p["column"],p["at"]-1))
        if not candidate or not candidate[0]:return
        u,v=candidate
        if (key(v['full_text'])!=prior or key(r['authors_raw'])+u["year"]!=prior or
            u["year"]==x["year"]or len(v["rows"])!=1 or u["authors_raw"]==x["authors_raw"]):return
        p["preceding_work"]=v
        return 5,_fix(r,x,p)
    if (not r.get("pages")or r.get("doi")or not p.get("degree_clause")or
        not r.get('volume')or not r.get('issue')or not r.get('source')or r['year']!=x["year"]):return
    k=max((a for a in p["left_peers"]if a<p["at"]),default=-1)
    if not (q:=_cut(f,p,k,p['at']))or key(q["full_text"])!=prior:return
    if not prior.startswith(key(r["authors_raw"]+r["title"]+r["source"])):return
    m=re.search(r"제\s*(\d+)권\s*,\s*제\s*(\d+)호,\s*((?:19|20)\d\d),\s*pp[.]\s*(\d+[-–]\d+)[.]?$",q["full_text"])
    if not m or m[3]==x["year"]or (m[1],m[2],key(m[4]))!=(r["volume"],r['issue'],key(r["pages"])):return
    p["following_work"]={k:p[k]for k in ("at","full_text","rows","ocr")}
    p.update(q,heading=r["authors_raw"],year=m[3])
    for k in ("line_folds","marked_title","degree_clause","form"):p.pop(k,None)
    return 6,_fix(r,dict(year=m[3]),p)


def _remark(p,r,x):
    if (not repair._basic(r)or r.get("year")!=x.get("year")or not p.get("marked_title")
        or not p.get("marked_source")or not p.get("printed_number_label")
        or r.get("volume")and r["volume"]!=x.get("volume")
        or r.get("issue")and r["issue"]!=x.get("issue")
        or r.get("publisher")or r.get("et_al")):return
    line=key(p["full_text"]);raw=key(r['raw']);h,t,b=[key(x[k])for k in ("authors_raw","title","source")]
    a,s,c=[key(r.get(k))for k in ("title","source","authors_raw")]
    if line==raw and a==b and not s:
        if p.get("unpaired_marker")and c==h+t and r.get("issue")and r.get("volume"):
            return 10,_fix(r,x,p)
        if (p.get("name_separator")and key(p["name_separator"])==h and not c and not r.get("authors")and len(x["authors"])==2
              and p.get("separate_note")and x.get("issue")and x.get("volume")):
            x["authors_raw"]=p["name_separator"]
            return 11,_fix(r,x,p)
        if p.get("vol_literal")and r.get("volume")and c==h:
            p["printed_number_label"]=p["vol_literal"]
            return 12,_fix(r,x,p)
    if (p.get("spaced_name")and h==c and len(t)>=22 and len(t+b)==len(a)and a.endswith(b)
        and b and x.get("publisher")and x.get("issue")and s==key(p["printed_number_label"]+x["publisher"])
        and raw==h+a+s+x["year"]and not r.get('volume')):
        p["old_ocr"]=dict(title=r["title"],source=r["source"])
        return 13,_fix(r,x,p)

def _nested(f,p,r):
    if (not repair._basic(r)or not r.get("authors_raw")or not r.get("title")or not r.get("source")
        or any(r.get(k)for k in ("publisher","volume","issue","et_al")) or p.get("tail")or
        r.get("year")!=p["year"]or len(p["ocr"])<3):return
    raw=key(r['raw']);value=plain(p['full_text']);line=key(value)
    a,s,h=[key(r[k])for k in ("title","source","authors_raw")]
    if not line.startswith(h)or not raw.startswith(h+a):return
    y=p["year"]
    if raw==line and "「"in value and "」"in value and "“"in value and value.count("”")==1:
        m=re.fullmatch(r'([^,]{3,29}),\s*“([^“”]*「[^「」]+」[^「」“”]{2,43})”\s*(.*)',value)
        if not m or key(m[1])!=h or key(m[2].split("」")[0])!=a:return
        title=m[2];following=m[3].rstrip(".")
        if (u:=re.fullmatch(r"(보도자료|보고서|발표자료),\s*(\d{4}[.]\s*\d{1,2}[.]\s*\d{1,2})",following)):
            if not s.endswith(key(u[1]))or key(title+u[1])!=a+s:return
            p["separate_note"]=u[2]
            return 14,_fix(r,dict(title=title,source=u[1]),p)
        if (u:=re.fullmatch(r"\((\d{4}[.]\s*\d{1,2}[.]\s*\d{1,2})[.]?\)",following)):
            m0=re.fullmatch(r"([가-힣]{3,16}(?:위원회|기관|원|부))\s+(결정문|의견서|조사보고서)",m[1])
            if not m0 or not s.endswith(key(u[1]))or key(title+u[1])!=a+s:return
            p.update(separate_note=u[1],imprint_before_title=m[1])
            return 15,_fix(r,dict(authors_raw=m0[1],authors=[m0[1]],title=title,source=m0[2]),p)
    if raw==line and "<"in value and ">"in value:
        m=re.fullmatch(r"([^,]+(?:팀|단|위원회)),\s*([^<>]+<[^<>]+,\s*[^<>]+>)\s+(자료집|논문집|요약집),\s*\d{4}[.]?",value)
        if (not m or key(m[1])!=h or a!=key(m[2].split(",")[0])or a+s!=key(m[2]+m[3])
                 or m[2].count(",")!=1):return
        return 16,_fix(r,dict(title=m[2],source=m[3]),p)
    if raw.startswith(line)and len(raw)>len(line)+24 and "”"not in value:
        m=re.fullmatch(r"([가-힣]{3,13}(?:연구원|연구소|공사)),\s*“([^,“”]{8,100}),\s*\1,\s*\d{4}[.]",value)
        nxt=_next(f,p)
        if not m or not nxt:return
        q=_cut(f,p,nxt[1],nxt[1]+1)
        if not q or raw!=line+key(q["full_text"]):return
        other=re.fullmatch(r'([가-힣]{2,4}(?:·[가-힣]{2,4})+),\s*"(.{12,111})[,]"[ ]*([가-힣]{2,13}),\s*\d{4}[.]\d{1,2}[.]\d{1,2}[.]?',q["full_text"])
        if not other or h!=key(m[1])or s!=key(other[2]+other[3])or a!=key(m[2])+h+y+key(other[1]):return
        p.update(adjacent_work=q,unpaired_marker="“")
        return 17,_fix(r,dict(title=m[2],source=m[1]),p)

def _resolve(f,a):
    positions=defaultdict(list);raws=defaultdict(list)
    for i,r in enumerate(a):
        if r.get("raw"):raws[key(r["raw"])].append(i)
        if closing._eligible(r)and not r.get("num"):positions[(r["page"],r["uid"])].append(i)
    near={}
    for band in bands.entries(f,a):
        p=deepcopy(band);n=p["page"]
        where=_provenance(f,n,p)
        if not where:continue
        p["start_uid"]=where[0]
        x=_alias(p)
        if x:
            for k in ("title","source","publisher"):
                if x.get(k):x[k]=x[k].strip()
        near[(n,p["column"],p["at"])]=(x,p)
    found=defaultdict(list)
    for (n,c,j),(x,p) in near.items():
        whole=key(p["full_text"])
        if not whole:continue
        for i in positions.get((n,p["start_uid"]),()):
            r=a[i];raw=key(r["raw"])
            if len(raws[raw])!=1 or not raw:continue
            q=deepcopy(p);out=None
            if x:
                if raw!=whole:
                    if raw.startswith(whole):out=_before(f,r,x,q,near,raws)
                    elif raw.endswith(whole):out=_after(f,r,x,q,near)
                if not out and (raw==whole or p.get("spaced_name")):out=_remark(q,r,deepcopy(x))
            elif raw.startswith(whole):out=_nested(f,q,r)
            if not out:continue
            k,delta=out
            if not delta or any(key(v)not in key(q["full_text"])for name,v in delta.items()if name not in ("authors","et_al")):continue
            if any(key(r[t])not in key(q["full_text"]) and t not in delta and
                   q.get("unverified_prior_locator",{}).get(t)!=r[t] for t in closing._FIELDS if r.get(t)):continue
            q.update(comparison="closing_recover_from_neighbor")
            found[i].append((NAMES[k],delta,q))
    return {i:z[0]for i,z in found.items()if len(z)==1}

def route(f,a):
    if not getattr(f,"read_units",None)or not any(closing._eligible(r)for r in a):return {}
    if not hasattr(f,"overflow_tables"):f.overflow_tables={}
    token=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
          tuple(repr(r.get(k))for k in closing._FIELDS+("authors",)),bool(r.get("printed_structure")),
          bool(r.get("manual")),bool(r.get("source_review")),(r.get("confidence")or{}).get("source"))for r in a)
    if token not in f.overflow_tables:f.overflow_tables[token]=_resolve(f,a)
    return f.overflow_tables[token]

