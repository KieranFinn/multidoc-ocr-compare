"""A stored text block sometimes omits the emphasized start of the next
line and continues with a perfectly legible imprint. Read complete physical
lines from each text channel before interpreting the field boundaries.
"""
import re
from printed.reference_pages import plain,key
from printed.reference_sequence import _fold,_provenance
from printed.reference_reprint import _clean_run

def _index(f,n):
    if not hasattr(f,"line_head_index"):f.line_head_index={}
    if n not in f.line_head_index:
        heads={}
        for c,col in enumerate(f.at(n)["columns"]):
            values=[key(u["text"])for u in col]
            for i,u in enumerate(col):
                head="".join(values[i:i+3])[:12]
                if len(head)==12:heads.setdefault(head,[]).append((c,i,values))
        f.line_head_index[n]=heads
    return f.line_head_index[n]

def _joined(f,n,band):
    value,notes=_fold(f,n,n,band,[])
    for u,v in zip(band,band[1:]):
        first=re.search(r"[A-Za-zÀ-ž가-힣]{1,24}$",u["text"])
        last=re.match(r"^[a-zà-ž가-힣]{1,24}",v["text"])
        if not first or not last:continue
        x,y=first[0],last[0]
        pair=x+" "+y
        if len(x)+len(y)<2 or value.count(pair)!=1:continue
        word=x+y
        together={};apart={}
        for ch,segments in f.words(n).items():
            for uid,t in segments:
                if re.search(r"(?<!\w)"+re.escape(word)+r"(?!\w)",t):together[ch]=uid
                if re.search(r"(?<!\w)"+re.escape(pair)+r"(?!\w)",t):apart[ch]=uid
        if (len(together)>=2 or together and not apart and min(len(x),len(y))==1 and len(x)+len(y)>3):
            value=value.replace(pair,word)
            notes.append(dict(from_lines=pair,reading=word,channels=together,spaced=apart))
    return value,notes

def _observe(f,r):
    n=r["page"];raw=key(r["raw"])
    if not (1<=n<=f.count and 24<=len(raw)<=855):return
    hits=[]
    for c,i,values in _index(f,n).get(raw[:12],[]):
        col=f.column(n,c)[0];first=col[i];s=first["size"];left=first["box"][0]
        pg=f.at(n)
        if (not 5<s<17 or not .065*pg["height"]<first["baseline"]<.94*pg["height"]):continue
        text=""
        for j in range(i,min(i+13,len(col))):
            line=col[j];text+=values[j]
            if j==i:continue
            if (abs(line["size"]-s)>1.05 or not .57*s<line["baseline"]-col[j-1]["baseline"]<2.87*s or
                not -.55*s<line["box"][0]-left<7.7*s or
                line["baseline"]>.95*pg["height"] or len(text)>len(raw)+170):break
            if len(text)<=len(raw)or not text.endswith(raw[-4:]):continue
            old,missing,a,b=_clean_run(raw,text)
            if old or a<12 or b<4 or not missing or raw in text:continue
            if r.get('authors_raw')and a<len(key(r['authors_raw'])):continue
            if not re.search(r"[a-z가-힣一-龥]",missing):continue
            if text[:a]+text[len(text)-b:]!=raw:continue
            if f.locate(n,text)!=(c,i,j,0,0):continue
            votes=f.ocr(n,text)
            if sum(bool(ids)and ids[0]==r.get("uid")for ids in votes.values())<2:continue
            band=col[i:j+1]
            if not any(a-4<=len("".join(values[i:u]))<=a+len(missing)+3 for u in range(i+1,j+1)):continue
            p=dict(page=n,column=c,at=i,rows=band,ocr=votes,mode="restored_lines",left_anchor=a,right_anchor=b,
                 missing_run=missing,heading=r.get("authors_raw"),style="row")
            info=_provenance(f,n,p)
            if not info or info[0]!=r.get("uid"):continue
            full,notes=_joined(f,n,band)
            if key(full)!=text:continue
            if notes:p["line_folds"]=notes
            p["full_text"]=full
            hits.append(p)
    if len(hits)==1:return hits[0]

from copy import deepcopy
from collections import defaultdict
from printed import reference_closing as current
from printed import reference_publications as printed

NAMES=("gap_serial_label","gap_quoted_volume","gap_date_after_issue","gap_issue_without_volume",
       "gap_issue_supplanting_pages","gap_date_attached_to_title","gap_article_inside_quote",
       "gap_journal_separate_from_doi","gap_volume_attached_to_journal","gap_preserve_month",
       "gap_missing_quotation","gap_numbered_source","gap_dated_latin_byline",
       "gap_unsupported_serial_number","gap_roman_markers","gap_mixed_italics",
       "gap_roman_unclosed_title","gap_nested_quotation","gap_cjk_quoted_source",
       "gap_terminal_double_byline","gap_num_lastpage_year","gap_native_issue",
       "gap_hanging_inner_series","gap_foreign_serial_prefix","gap_journal_without_pages",
       "gap_articles_in_yearbook","gap_supplement","gap_named_article_number","gap_marked_last_initial","gap_institute_in_imprint",
       "gap_serial_drop_before_restart")

_YEAR=r"(?:18|19|20)[0-9]{2}"
_N=r"[A-ZÀ-Ž][A-Za-zÀ-ž’'\-]{1,42}"
_LAST=r"("+_N+r", (?:[A-Z]\. ?){1,3})"
_RANGE=r"\d{1,5}\s*[-–‐–—~]\s*\d{1,5}"
_CL=r"[가-힣一-龥a-zA-ZÀ-ž]"
_DASHES=r"[-–‐—~]"
_NUM=r"[A-Z]?\d{1,4}(?:\s*[-‐–]\s*\d{1,3})?"
def _body(r,p):
    a=key(r["authors_raw"]);year=str(r["year"]);u=p["full_text"]
    if not a:return
    if r.get("num"):
        k=re.match(r"^\[?"+str(int(r["num"]))+r"(?:\.|\])\s*",u)
        if not k:return
        u=u[k.end():]
    m=re.match(r"^(.{2,319}?)\s*[(]?("+_YEAR+r")([a-f]?)[)]?[,.:]?\s+(.+)$",u)
    if m and key(m[1])==a and m[2]==year:
        if m[3]:p["printed_year_suffix"]=m[2]+m[3]
        return m[4]
def _loc(s):
    return re.sub(r"\s+","",re.sub(_DASHES,"-",s))
def _strip_doi(p,r,s):
    q=re.fullmatch(r"(.{10,530}?)(?:[.;]?\s+)(?:https?://(?:dx\.)?doi\.org/|[Dd][Oo][Ii]:\s*)(10\.\d{4,9}/[A-Za-z0-9._/()\- ]{3,87}?)[.]?(?:\s*(\(최종검색일: [0-9/.-]+\)))?[.]?",s)
    if not q:return s,{}
    word=''.join(q[2].split())
    old=r.get("doi")
    if not old or not word.startswith(old)or not re.fullmatch(r"10\.\d{4,9}/[a-zA-Z0-9_\-/().]+\w",word):return s,{}
    if " "in q[2]:
        # A hard line wrap can interrupt a digit cluster. Do not
        # concatenate adjacent identifiers or infer a new suffix.
        lines=p["rows"]
        if not (q[2].count(" ")==1 and re.search(r"\d-? \d",q[2])and
             any(u["text"].endswith(q[2].split()[0])and v["text"].startswith(q[2].split()[1])for u,v in zip(lines,lines[1:]))):return s,{}
        p["wrapped_doi"]=q[2]
    if q[3]:p["access_date"]=q[3]
    return q[1],dict(doi=word)
def _ending(s,p):
    """Take explicit citation locators from the right before looking left for a title."""
    s=s.rstrip(" .")
    if q:=re.fullmatch(r"(.+?)[ ,]+(?:[Vv]ol(?:ume)?\.?\s*)?(\d{1,4})(?:,?\s*\(([Ss]uppl \d+|"+_NUM+r")\)|,?\s*[Nn]o[.,]?\s*("+_NUM+r"))?\s*[:,]\s*(?:pp?\.?\s*)?("+_RANGE+r")",s):
        lead,v,iss,no,pg=q.groups()
        if lead.endswith((" No."," no.")) and not(iss or no)and len(v)<=3:return lead[:-4].rstrip("."),dict(issue=v,pages=_loc(pg)),"issue"
        if re.search(r"\b(?:and|of|in|to|by|the|A|An|a|with)$",lead):return
        x=dict(volume=v,pages=_loc(pg))
        if iss or no:x["issue"]=iss or no
        return lead,x,"pages"
    if q:=re.fullmatch(r"(.+?)[ ,]+(?:[Vv]ol(?:ume)?\.?\s*)(\d{1,4})(?:,?\s*[Nn]o[.,]?\s*(\d+))?(?:\s+(\([A-Z][a-z]{2,9}\)))?",s):
        lead,v,iss,month=q.groups();x=dict(volume=v)
        if iss:x["issue"]=iss
        if month:p["separate_note"]=month
        return lead,x,"volume"
    if q:=re.fullmatch(r"(.+?),\s*(\d+)\((\d+)\)(?:,\s*([A-Z]{2}\d{5,7}))?",s):
        lead,v,iss,z=q.groups()
        if z:p["article_number"]=z
        return lead,dict(volume=v,issue=iss),"locator"if z else"no_pages"
    if q:=re.fullmatch(r"(.+?) (\d{1,3}), article number (\d{1,4})",s):
        p["article_number"]=q[3];return q[1],dict(volume=q[2]),"article"
    if q:=re.fullmatch(r"(.+?) (?:[Nn]o[.]\s*(\d+)|\((\d+)\)),\s*("+_RANGE+r")",s):
        return q[1],dict(issue=q[2]or q[3],pages=_loc(q[4])),"issue"
    if q:=re.fullmatch(r"(.+?)(?:,\s+pp\.\s*| (Vol\. n\.d\., no, n\.d\.)\s*,\s*)("+_RANGE+r")",s):
        if q[2]:p["separate_note"]=q[2]
        return q[1],dict(pages=_loc(q[3])),"indeterminate"if q[2]else"pages_alone"
def _left(b,p,r):
    # Matched quotation borders take precedence. A body-opening “ can be
    # mirrored at its right edge after an embedded title-in-title.
    if q:=re.fullmatch(r'([“"„])(.+)([“”"]),?\s*(.{3,142})',b):
        l,t,h,s=q.groups()
        if l+h not in ('""','“”','““','„“')or not _safe_quotes(t):return
        if l==h=='“':p["outer_brackets"]=[l,h]
        t=t.rstrip("., ")
        return t,s.strip(" ,"),"misoriented"if l+h=="““"else"quoted"
    if "”"in b and "“"not in b and (q:=re.fullmatch(r"([A-Z][^.?!]{12,227}),” ([A-Z][A-Za-z &-]{7,78})",b)):
        p["preserved_source_note"]="closing mark with no opening mark"
        return q[1],q[2],"left_open"
    if q:=re.fullmatch(r"(.{8,213})\. In: ([A-Z][A-Za-zÀ-ž ]{6,90}\. Zeitschrift [A-Za-zÀ-ž \-]{7,92})",b):
        p['separate_note']="In:"
        return q[1],q[2],"prefix"
    if re.search(r"\b(?:In|eds?|vol|pp?)[:. ]",b):return
    if q:=re.fullmatch(r"(.{6,284}?[?.!])\s+((?:[A-ZÀ-Ž]|journal )[A-Za-zÀ-ž &‐\/'-]{4,104})",b):
        if not q[1].endswith('.')or ". "not in q[1]:return q[1].rstrip("."),q[2],"bare"
    if q:=re.fullmatch(r"([가-힣 ,0-9A-Za-z]{9,125}), ([가-힣]{3,24})",b):
        return q[1],q[2],"native"
    if q:=re.fullmatch(r"([A-Z][^,]{3,53}, [A-Z][^,]{2,45}), ([A-Z][A-Za-z]+ & [A-Z][A-Za-z]+)",b):
        if key(q[1])==key(r.get('title'))+key(r.get("source")):return q[1],q[2],"comma"
def _safe_quotes(t):
    return t.count("“")==t.count("”")and t.count('"')%2==0 and t.count('(')==t.count(')')
def _byline(s,p,r):
    pat=r"("+_LAST+r", & "+_LAST+r")\s*\(("+_YEAR+r")\)\.\s+(.+)"
    if q:=re.fullmatch(pat,s):
        if key(q[2].split(",")[0])!=key(r["authors_raw"])or len(r.get("authors")or[])!=1:return
        if q[4]!=r['year'] and q[4]in r['raw'] and r["year"]not in s[-14:]:return
        return dict(authors_raw=q[1].strip(),authors=[q[2].strip(),q[3].strip()],year=q[4]),q[5]

def _journal(r,p):
    text=p['full_text'];b=_body(r,p);x={};kind=None
    if not b and (m:=_byline(text,p,r)):
        x,b=m;kind=12
    if not b:return
    body,ref=_strip_doi(p,r,b)
    if not (pair:=_ending(body,p)):return
    lead,loc,format=pair
    if not (unit:=_left(lead,p,r)):
        if x and (q:=re.fullmatch(r"([A-Z][a-zA-Z -]{12,137}), ([A-Z][a-zA-Z ]{5,61})",lead)):
            unit=q[1],q[2],"tail_date"
        else:return
    t,s,split=unit
    if not(_safe_quotes(t)and _safe_quotes(s)):return
    if re.search(r"(?i)\b(?:unpublished|edition|chapter|thesis|press)\b|[;,]|[<>\d]",s)and not re.fullmatch(r"[A-Z][A-Za-z ]{4,80} \([A-Za-z ]{5,69} Edition\)",s):
        if not (format=="article"and re.fullmatch(r"[A-Z][a-z]+, [A-Z][a-z]+ and [A-Z][a-z]+",s)):return
    if re.search(r"(?i)\b(?:eds?|vol|pp?)\.\s",t)or not 4<=len(key(t))<=350:return
    if not re.search(_CL,s)or re.search(r"(?i)^(?:and|of|on|in|theory of)\s",s):return
    if not (s[0].isupper()or s.startswith("journal ")or split=="native"):return
    if not x and not key(text).startswith(key(str(r.get("num")or "")+r["authors_raw"]+r["year"])):return
    x.update(loc,title=t,source=s,**ref)
    prior=r.get("pages");pg=x.get("pages")
    if prior and key(prior)!=key(pg):
        if key(prior)==key(x.get("issue")):
            p["range_inside_issue"]=prior;kind=4
        elif prior in t or key(prior)in key(x.get("doi")):
            p["range_inside_book"]=prior;kind=5
        else:return
    if r.get("issue")and key(r["issue"])!=key(x.get("issue")):
        if not str(x.get("issue")or"").startswith(str(r["issue"])+"-"):return
        p["prior_partial_issue"]=r["issue"]
        kind=22
    if r.get("volume")and r["volume"]!=x.get("volume"):return
    if r.get("year")!=x.get("year",r["year"]):
        if not pg or not pg.endswith("-"+r["year"]):return
        kind=20
    if r.get('num'):kind=11
    if kind is None:
        if format=="article":kind=27
        elif format=="indeterminate":kind=13
        elif format=="locator":kind=25
        elif format=="no_pages":kind=24
        elif format=="volume":kind=9 if p.get("separate_note")else 8
        elif format=="issue":kind=3
        elif format=="pages_alone":kind=10
        elif split=="native":kind=21
        elif split=="comma":kind=15
        elif split=="left_open":kind=16
        elif split=="misoriented":kind=17
        elif split=="prefix":kind=23
        elif split=="bare":kind=26 if str(x.get("issue")).startswith("Suppl")else 14
        elif key(r.get("title"))and key(r["title"])!=key(t)and key(t).startswith(key(r['title'])):kind=6
        elif ref:kind=7
        else:kind=0 if re.search(r"\b[Vv]ol",body)else 1
    return kind,x


def _quoted_end(r,p):
    u=p['full_text'];a=key(r["authors_raw"])
    if r.get("num"):return
    if q:=re.fullmatch(r"([^“”0-9]{3,95}),\s*“([^“”]{6,181})”,?\s*([A-Z][A-Za-z &‘’\-]{4,81})\s+(\d{1,3})(?:\((\d+)\))?, ("+_YEAR+r")(?:, pp[.]\s*("+_RANGE+r"))?\.",u):
        if not (a==key(q[1])and q[6]==r.get("year")and key(q[2])==key(r.get("title"))
            and key(q[7])==key(r.get("pages"))and not r.get("volume")and not r.get("issue")):return
        x=dict(source=q[3],volume=q[4])
        if q[5]:x["issue"]=q[5]
        return 2,x
    if q:=re.fullmatch(r"("+_LAST+r", & "+_LAST+r"), ([A-Z][a-zA-Z\- ]{10,117}), ([A-Z][a-zA-Z &\-:]{10,135}), (\d{1,3})\((\d{1,2})\), ("+_YEAR+r")\.",u):
        if (q[8]==r.get("year")and not r.get("title")and not r.get("pages") and
            key(q[2].split(",")[0])==a and key(r.get("source"))==key(q[3].split(",")[0])and
            len(r["authors"])==1 and not r.get("issue")and not r.get("volume")):
            return 19,dict(authors=[q[2],q[3]],authors_raw=q[1],title=q[4],source=q[5],volume=q[6],issue=q[7])
    if q:=re.fullmatch(r"(_{3,14}) \(("+_YEAR+r")\)\. “([가-힣 ]{6,70})\.”「([가-힣 ]{4,27})」 (\d{1,2}): ("+_RANGE+r")\.",u):
        s=q[4].replace(" ","")
        if (not re.fullmatch(r"_{3,14}",r["authors_raw"])or q[2]!=r.get("year")or key(q[3])!=key(r.get("title"))or
            key(q[6])!=key(r.get("pages"))or not s.endswith("논문집")or key(r.get("source"))!=key(s[:-2]+s[-1]+q[5]+q[6])):return
        p["ditto_byline"]=q[1];p["heading"]=q[2]
        return 18,dict(source=s,volume=q[5])
    if q:=re.fullmatch(_LAST+r" ("+_YEAR+r")\. “([A-Z][^“”\"]{15,260})\. ([A-Z][A-Za-z &]{7,68}) Vol\. (\d{4}), ("+_RANGE+r")[.]",u):
        if (q[2]==r.get("year")==q[5]==r.get("volume")and a==key(q[1].split(",")[0])and len(r["authors"])==1 and
            key(q[6])==key(r.get("pages"))and not r.get("source")and not r.get("issue")and
            key(q[1]+q[2]+q[3]).startswith(a+key(r.get("title")))):
            p["preserved_source_note"]="unmatched opening quote, repeated year as explicit volume"
            return 28,dict(authors=[q[1]],authors_raw=q[1],title=q[3],source=q[4])
    b=_body(r,p)
    if not b:return
    if q:=re.fullmatch(r"“(.{16,204})\.” ([A-Z][A-Za-z &\-]{9,74}(?:Research|University|Institute)), ([A-Z][A-Za-z ]{2,18}), ("+_RANGE+r")\.",b):
        if key(r.get("title"))==key(q[1])and key(q[4])==key(r.get("pages"))and not (r.get("volume")or r.get("issue")):
            return 29,dict(source=q[2]+", "+q[3])
    if q:=re.fullmatch(r"“([^“”]{19,149})\.” ([A-Z][a-z]{4,45}) (\d{1,3})\((\d{1,2})\)\. ([A-Z][A-Za-z ]{4,71} \([A-Z]{2,8}\)\.)",b):
        rows=p["rows"]
        if (len(rows)==4 and q[5]==plain(rows[-1]["text"])and abs(rows[0]["box"][0]-rows[-1]["box"][0])<2
            and all(row["box"][0]-rows[0]["box"][0]>s*1.1 for row,s in [(item,item["size"])for item in rows[1:3]])
            and key(r.get("title"))==key(q[1])and not any(r.get(k)for k in ("volume","issue","pages"))
            and key(r.get("source"))==key(q[3]+q[4]+q[5])):
            p["adjacent_work"]=q[5];p["unrelated_last_row"]=rows[-1]
            return 30,dict(source=q[2],volume=q[3],issue=q[4])


NAMES+=("gap_final_after_collective","gap_book_after_roman_initial","gap_two_people_before_monograph",
    "gap_year_then_east_asian_translation","gap_double_publication_year","gap_colon_after_period",
    "gap_publisher_after_page","gap_publication_place_in_source","gap_press_with_location","gap_publisher_and_edition",
    "gap_academic_closing","gap_publisher_legals","gap_translation_year_in_title","gap_early_author_year",
    "gap_between_roman_places","gap_edition_before_address","gap_roman_volume_after_title","gap_thesis_imprint",
    "gap_thesis_after_title","gap_dissertation_note","gap_report_issuer","gap_ordinal_in_report",
    "gap_working_paper_number","gap_report_publisher_credit","gap_report_series","gap_full_series_number",
    "gap_url_after_press","gap_uri_after_title","gap_doi_after_press","gap_institute_after_title",
    "gap_issue_in_earlier_reading","gap_semicolon_publisher","gap_standalone_working_paper","gap_book_institute",
    "gap_institution_publisher")

_PLACE=r"(?:[A-ZÀ-Ž][A-Za-zÀ-ž’.\- ]{1,29}(?:, [A-Z][A-Za-z. ]{1,21})?)"
_PUBL=r"[A-ZÀ-Ž][A-Za-zÀ-ž &,\-'/.’]{1,104}"
_ADDRESS=_PLACE+r": "+_PUBL
_TITLE=r"[A-ZÀ-Ž][A-Za-zÀ-ž0-9:,’‘’/;?!&\-‐–—() ]{3,216}?"
def _mono(t,z,page=None):
    x=dict(title=t.strip(),source=z.rstrip(" ."),publisher=z.rstrip(" ."))
    if page:x["pages"]=_loc(page)
    return x

def _roman(r,p):
    t=key(r.get("title"));a=key(r["authors_raw"]);s=key(r.get("source"));u=p["full_text"];y=r["year"]
    if not a or any(r.get(k)for k in ("pages","volume","doi","issue","et_al","num")):return
    if q:=re.fullmatch(r"([A-Z][A-Za-z ]+ of [A-Z][a-zA-Z ]{4,31}), ("+_TITLE+r"), ("+_ADDRESS+r"), ("+_YEAR+r")\.",u):
        if (key(q[1])==a and key(q[2]).startswith(t)and len(t)>=9 and s==key(q[3])and y==q[4]and
            t!=key(q[2])and len(r.get("authors")or[])>=3):
            p["group_byline"]=True
            return 31,dict(_mono(q[2],q[3]),authors=[q[1]])
    if q:=re.fullmatch(r"("+_N+r"), ("+_N+" (?:(?:d[a-z]+ )?"+_N+r"|& "+_N+r" (?:d[a-z]+ )?"+_N+r")), ("+_TITLE+r"), ("+_PUBL+r" Press), ("+_YEAR+r")[.]",u):
        if a==key(q[1])and t==key(q[2])and key(q[3]).startswith(s)and s and q[5]==y and len(r["authors"])==1:
            byline=q[1]+", "+q[2];names=byline.split(" & ")
            return 33 if len(names)==2 else 32,dict(_mono(q[3],q[4]),authors_raw=byline,authors=names)
    if q:=re.fullmatch(r"("+_N+r", "+_N+r" [A-Z]\.) ("+_TITLE+r"), ("+_YEAR+r"), ([가-힣 A-Z.]+ 지음), ([가-힣]{5,37})",u):
        if key(q[1]+q[2]).startswith(a)and t==key(q[4])and s==key(q[5])and y==q[3]:
            p["preserved_source_note"]=q[4]
            return 34,dict(_mono(q[2],q[5]),authors_raw=q[1],authors=[q[1]])
    if q:=re.fullmatch(r"("+_N+r" "+_N+r")\. ("+_TITLE+r"), ("+_PLACE+r": [A-Z]\. "+_N+r", "+_N+r"), ("+_YEAR+r")\(("+_YEAR+r")년 첫 출간\)\.",u):
        if (t==key(q[3].split(",")[-1])and not s and y==q[5]and int(q[4])>int(q[5])and
            key(q[1]+q[2]+q[3]).startswith(a)and a.startswith(key(q[1]+q[2]))):
            p['original_edition_note']=q[5]+"년 첫 출간"
            return 35,dict(_mono(q[2],q[3]),authors_raw=q[1],authors=[q[1]],year=q[4])
    if q:=re.fullmatch(r"("+_N+r" "+_N+r")\. ("+_YEAR+r")\. ("+_TITLE+r", ("+_YEAR+r")[-–]("+_YEAR+r")), trans\. ("+_N+" "+_N+r"), ("+_ADDRESS+r")\.",u):
        if a==key(q[1])and y==q[5]and int(q[2])>int(q[5])>int(q[4])and t==key("trans"+q[6])and s==key(q[7]):
            p["translator_statement"]=q[6];p["range_inside_book"]=q[4]+"–"+q[5]
            return 43,dict(_mono(q[3],q[7]),year=q[2],authors=[q[1]])

def _monograph(r,p):
    b=_body(r,p)
    if not b or not key(r.get("title"))or any(r.get(k)for k in ("editor","container_title","volume","notice_no")):return
    if re.search(r"(?:\.\s+[Ii]n[: ]+[A-Z]|[“”\"]|\b[Ee]ds?[.)],|[֐-ۿ])",b):return
    t=key(r["title"]);s=key(r.get("source"))
    if r.get("issue")and r.get("issue")!=r["year"]:return
    if q:=re.fullmatch(r"("+_TITLE+r")\. ("+_ADDRESS+r"), ("+_RANGE+r"|\d{1,3})\.?",b):
        if r.get("pages")and key(q[3])!=key(r["pages"])or not r.get("pages")and s!=key(q[3]):return
        if key(q[2]).endswith(s)or s==key(q[3]):
            return 37,_mono(q[1],q[2],q[3])
    if q:=re.fullmatch(r"("+_TITLE+r")\. ("+_PUBL+r"(?:Publishing House|Co\.\. Ltd\.|Publishing Group)), ("+_RANGE+r")\.",b):
        if key(q[3])==s==key(r.get("pages")):return 42,_mono(q[1],q[2],q[3])
    if r.get("pages"):return
    if q:=re.fullmatch(r"("+_TITLE+r")\. ([A-Z][A-Za-z &]{4,80}(?:Press|Publishing)), ([A-Z][a-zA-Z]{1,17})\.",b):
        if s==key(q[3])and t.endswith(key(q[2])):
            p["publication_place"]=q[3]
            return 39,dict(title=q[1],source=q[2]+", "+q[3],publisher=q[2])
    if q:=re.fullmatch(r"("+_TITLE+r")(?:, (.+? Classics ed\.)|\. (\d{1,2}(?:st|nd|rd|th) ed\.)|(\(\d{1,2}th Ed\.\))) ("+_ADDRESS+r")\.",b):
        p["separate_note"]=q[2]or q[3]or q[4]
        if q[2]and not re.fullmatch(_N+" Classics ed\\.",q[2]):return
        return 40 if q[2]else 46,_mono(q[1],q[5])
    if q:=re.fullmatch(r"("+_TITLE+r")\. (Trans\. "+_N+r" "+_N+r")\. ("+_ADDRESS+r")\.",b):
        p["translator_statement"]=q[2]
        return 44,_mono(q[1],q[3])
    if q:=re.fullmatch(r"("+_TITLE+r")\. (Volume [IVX]+)\.",b):
        if not s and t.endswith(key(q[2])):
            p["volume_label"]=q[2]
            return 47,dict(title=q[1],volume=q[2].split()[1])
    if q:=re.fullmatch(r"("+_TITLE+r") \((\d{1,2}th ed\.)\)\. ("+_ADDRESS+r"|"+_N+" "+_N+r")\.",b):
        if not s and t.endswith(key(q[3])):p["separate_note"]=q[2];return 46,_mono(q[1],q[3])
    if q:=re.fullmatch(r"("+_TITLE+r") (\[Unpublished (?:master’s thesis|doctoral dissertation)\])\. ("+_PUBL+r"University(?: of [A-Z][a-zA-Z ]+)?)\.",b):
        if not s and t.endswith(key(q[2]+q[3])):
            p["separate_note"]=q[2]
            return 48,dict(title=q[1],source=q[3])
    if q:=re.fullmatch(r"("+_TITLE+r")\. ((?:Unpublished )?(?:doctoral dissertation|Master’s thesis)), ("+_PUBL+r"University)\.",b):
        if s==key(q[3])and t.endswith(key(q[2])):
            p["separate_note"]=q[2]
            return 49,dict(title=q[1],source=q[3])
    if q:=re.fullmatch(r"("+_TITLE+r")\. (Inauguraldissertation)\. (Universität "+_N+r")\.",b):
        if not s and t.endswith(key(q[2]+q[3])):
            p["separate_note"]=q[2]
            return 50,dict(title=q[1],source=q[3])
    if q:=re.fullmatch(r"("+_TITLE+r")\. ("+_PUBL+r"University [A-Za-z]+), (MA|PhD)\.",b):
        if s==key(q[3])and t.endswith(key(q[2])):
            p["separate_note"]=q[3]
            return 50,dict(title=q[1],source=q[2])
    if q:=re.fullmatch(r"("+_TITLE+r")\. ((?:Government of [A-Z][a-z]+|Universität des [A-Z][a-z]+|[A-Z][a-zA-Z &]+ Foundation))\.",b):
        if not s and t.endswith(key(q[2])):return 51,_mono(q[1],q[2])
    if q:=re.fullmatch(r"("+_TITLE+r")\. ((?:School|Department) of [A-Za-z ]+, "+_PUBL+r"University)\.",b):
        if s==key(q[2].split(",")[1]):return 65,_mono(q[1],q[2])
    if q:=re.fullmatch(r"("+_TITLE+r")\. (Handbook of [a-z ]{3,69})\.",b):
        if not s and t.endswith(key(q[2])):return 41,dict(title=q[1],source=q[2],container_title=q[2])
    if q:=re.fullmatch(r"("+_TITLE+r"), (?:(\w+), )?([A-ZÀ-Ž][A-Za-zÀ-ž &\-]{2,66} University Press)[.]?",b):
        if key(q[3])==s and (not q[2]or t.endswith(key(q[2]))and q[3].startswith(q[2]+" ")):
            return 45,dict(title=q[1],publisher=q[3],source=(q[2]+", "if q[2]else "")+q[3])
    if q:=re.fullmatch(r"("+_TITLE+r")\. ((?:(?:(?:[A-Z][A-Za-z’\-]*|of) )+(?:Press|Publishing (?:Group|Co))|[A-Z][A-Za-z–\-]+/[A-Z][a-z]{3,14}))\.",b):
        if not s and t.endswith(key(q[2])):return 41,_mono(q[1],q[2])
    if q:=re.fullmatch(r"((?:[A-Z][A-Za-z ]{5,45} vs\. )?"+_TITLE+r")\. ("+_ADDRESS+r")\.",b):
        if re.search(r"(?i)(?:\bin [A-Z][.]|\bed\.\s+|[ ]\d+[-–]\d+|\btrans\.\s)",q[2]):return
        if r.get("issue"):
            if key(r["issue"])!=r["year"]or s:return
            p["unverified_prior_locator"]=dict(issue=r["issue"])
            return 61,_mono(q[1],q[2])
        if len(q[2])>75:return
        if ". "in q[1]and " vs. "not in q[1]:return
        return 36 if not s else 38,_mono(q[1],q[2])
    if q:=re.fullmatch(r"([A-ZÀ-Ž][A-Za-zÀ-ž ,’\-]{4,77}\. [A-Z][a-zA-ZÀ-ž ,.’\-0-9]{10,178})\. ("+_ADDRESS+r")\.",b):
        if not re.search(r"\b[0-9]{1,2}\. [A-ZÀ-Ž]",q[1])or not q[2].endswith(" S"):return
        if not s.endswith(key(q[2]))or not key(q[1]).startswith(t):return
        return 36,_mono(q[1],q[2])


def _report(r,p):
    b=_body(r,p)
    if not b or any(r.get(k)for k in ("pages","volume","publisher","container_title","editor","doi")):return
    t=key(r.get("title"));s=key(r.get("source"))
    if not t:return
    if q:=re.fullmatch(r"("+_TITLE+r") \(Working Paper No\. ((\d{4})-\d{2})\)\. ("+_PUBL+r")\.",b):
        if not s and q[3]==r.get("issue")==r["year"]and t.endswith(key(q[4]))and r.get("num"):
            p["separate_note"]="Working Paper No. "+q[2]
            return 52,dict(title=q[1],source=q[4],issue=q[2])
    if q:=re.fullmatch(r"("+_TITLE+r")\. ([A-Z ]{2,18} Working Paper Series)\. No\. ((\d{4})-\d{2})\. ("+_PUBL+r")\.",b):
        if not s and q[4]==r.get("issue")==r["year"]and t.startswith(key(q[1]))and t.endswith(key(q[5])):
            return 53,dict(title=q[1],source=q[2],issue=q[3],publisher=q[5])
    if q:=re.fullmatch(r"("+_TITLE+r"), ([A-Z]{2,9} Working Paper), No\. (\d{3,6})\.",b):
        if q[3]==r.get("issue")and key(q[1])==t and key(q[2])==s+"paper":return 63,dict(source=q[2])
    if q:=re.fullmatch(r"([A-Z][a-z]+ \d{1,2})\)\. ("+_TITLE+r") \((Catalogue No\. (\d{1,4})[-‐]\d{3}[-‐][A-Z])\)\. ("+_ADDRESS+r")\.",b):
        if r["issue"]==q[4]and t.startswith(key(q[1]))and t.endswith(key(q[3]+q[5].split(",")[0]))and s==key(q[5].split(",")[1]):
            p["separate_note"]=q[3];p["citation_date"]=q[1]
            return 56,dict(_mono(q[2],q[5]),issue=q[3].split()[-1])
    if r.get("issue"):return
    if q:=re.fullmatch(r"([A-Z][a-z]+ \d{1,2})\)\. ("+_TITLE+r")\. (Report on [A-Za-z ]{4,70}), (\d{4}[-–]\d{1,2}), ("+_RANGE+r")\. ("+_PUBL+r")\.",b):
        if t.startswith(key(q[1]))and s==key(q[2].split(",")[1])and q[4].startswith(str(r["year"]))and q[3].split()[-1]==q[6].split()[-1]:
            p["citation_date"]=q[1]
            return 55,dict(title=q[2],source=q[3],issue=q[4],pages=_loc(q[5]),publisher=q[6])
    if q:=re.fullmatch(r"("+_TITLE+r")\. ("+_PLACE+r": [A-Za-z ,.&’]{80,205})\.",b):
        if t.endswith(key(q[2].split(",")[0]))and key(r["authors_raw"])in key(q[2])and len(key(r["authors_raw"]))>16 and s in key(q[2]):
            return 54,_mono(q[1],q[2])
    if q:=re.fullmatch(r"("+_TITLE+r")\. (Unpublished monograph)\. ("+_PLACE+r": [A-Za-z-]+ [a-z ]+ institute\. [A-Za-z &]+ school)\.",b):
        if s.endswith("medicalschool")and s.startswith("il")and "high school"in q[3]:
            p["separate_note"]=q[2]
            return 64,dict(title=q[1],source=q[3])
    if q:=re.fullmatch(r"("+_TITLE+r")\. ([A-Z][a-zA-Z ]{10,77}[・·] [A-Z][a-zA-Z ]{10,77})\.",b):
        if not s and t.endswith(key(q[2]))and key(" ".join(q[2].split()[1:5]))==key(" ".join(q[2].split()[-4:])):
            return 60,_mono(q[1],q[2])

def _locate_url(p,s):
    tokens=s.split()
    if not tokens or len(tokens)>14:return
    url="".join(tokens)
    if not re.fullmatch(r"https?://[a-zA-Z0-9_\-\.]+\.[a-zA-Z]{2,9}/[A-Za-z0-9_\-+%&=?.#/:~,]*",url):return
    if any(not re.search(r"[A-Za-z0-9._/?&=-]",part)for part in tokens):return
    if re.search(r"https?://",url[8:]):return
    p["access_locator"]=url;p["printed_address"]=s
    return url

def _resources(r,p):
    t=key(r.get("title"));s=key(r.get("source"));b=_body(r,p)
    if not t or not b or any(r.get(k)for k in ("pages","volume","issue","publisher","editor")):return
    if r.get("doi"):
        body,fields=_strip_doi(p,r,b)
        if fields and (q:=re.fullmatch(r"("+_TITLE+r")\. ("+_N+r")",body))and not s and key(q[2])in t:
            return 59,dict(_mono(q[1],q[2]),**fields)
        if q:=re.fullmatch(r"“([^“”]{6,95})\.” ([A-Z][A-Za-z ]{8,76})\. ("+_PUBL+r"); <DOI: (https://doi\.or g/)(10[.][\w./-]+)>\.",b):
            if t==key(q[1])and r["doi"]==q[5]+">" and s.endswith(key(q[5])):
                p["access_locator"]=q[4].replace(" ","")+q[5]
                return 62,dict(title=q[1],source=q[2],container_title=q[2],publisher=q[3],doi=q[5])
        return
    if q:=re.fullmatch(r"("+_TITLE+r")\. ("+_PUBL+r" Press)\. (https?://\S+)",b):
        if not s and t.endswith(key(q[2]+q[3]))and _locate_url(p,q[3]):return 57,_mono(q[1],q[2])
    if q:=re.fullmatch(r"("+_TITLE+r")\. (https?://.+?) (\(최종검\s*색일: [0-9/]+\))\.",b):
        if not s and t.endswith(key(q[3]))and _locate_url(p,q[2]):
            p["access_date"]=q[3]
            return 58,dict(title=q[1])
    if q:=re.fullmatch(r"("+_TITLE+r")\. ("+_PUBL+r" University [A-Z][a-z]+); <DOI:(10\.\d \d{3,5}/[\w./-]+)>\.",b):
        if t.endswith(key(q[3]))and not s:
            p["wrapped_doi"]=q[3]
            return 62,dict(_mono(q[1],q[2]),doi=q[3].replace(" ",""))


NAMES+=("gap_release_date","gap_access_title","gap_retrieval_date","gap_bulletin_credit","gap_report_period",
       "gap_title_before_retrieved","gap_indented_newspaper","gap_internal_quotation_news","gap_title_ellipsis",
       "gap_chapter_before_in","gap_chapter_after_collection","gap_paragraph_before_edition","gap_volume_in_handbook",
       "gap_chapter_with_doi","gap_container_before_editor","gap_unpaged_container","gap_chapter_named_editor",
       "gap_quoted_book_end","gap_bare_edited_title","gap_meeting_name","gap_explicit_press_after_pages",
       "gap_foreign_section_after_period")
def _media(r,p):
    if not r.get("title")or any(r.get(k)for k in ("volume","issue","editor","pages","container_title","doi")):return
    u=p["full_text"];y=str(r["year"]);t=key(r["title"]);a=key(r["authors_raw"]);s=key(r.get("source"))
    if r.get("style")=="numbered"and r.get("num")and r.get("layout")=="url":
        q=re.fullmatch(r"(\d{1,3})\. ([가-힣]{2,5})\. \(("+_YEAR+r")\.([01]\d)\.([0-3]\d)\.\)\. (.{10,130}?[.]{1,3}) ([가-힣A-Za-z ]{2,19})\. (https?://[^\n]{14,177})",u)
        if not q or q[1]!=str(r["num"])or a!=q[2]or y!=q[3]or not 1<=int(q[4])<=12 or not 1<=int(q[5])<=31:return
        if not (_safe_quotes(q[6])and q[6].count("‘")==q[6].count("’")and ". "not in q[6].replace("... "," ")
            and "://"not in q[6]and _locate_url(p,q[8])and key(q[8])in key(r["raw"])):return
        if not any(row['text'].startswith(("https://","www."))or "https://"in row["text"]for row in p["rows"]):return
        p["citation_date"]=".".join(q.group(3,4,5))
        k=74 if q[6].endswith("...")else 73 if q[6].startswith("“")else 72
        title=q[6]if k==74 else q[6][:-1]
        return k,dict(title=title,source=q[7])
    if r.get("num"):return
    if q:=re.fullmatch(r"([A-Z0-9][A-Za-z0-9 ]{3,40})\. \(("+_YEAR+r"[a-z]?), ([A-Z][a-z]+ \d{1,2})\)\. ("+_TITLE+r") \[(Press release)\]\. (https?://[^<>]{13,224})",u):
        if key(q[1])==a and q[2]==y and t.startswith(key(q[3]))and _locate_url(p,q[6]):
            p["separate_note"]=q[5];p["citation_date"]=q[2]+" "+q[3]
            return 66,dict(title=q[4],source=q[1])
    if q:=re.fullmatch(r"([A-Z0-9]{4,10}) \(("+_YEAR+r"[a-z])\)\. ([A-Z][A-Za-z0-9. ]{14,172})\. Retrieved ([A-Z][a-z]{2,11} \d{2}, ("+_YEAR+r")), from ([A-Z0-9 ]+)\.",u):
        if key(q[1])==a and q[5]==y and q[6].endswith(q[1])and not s and t==key("from"+q[6])and q[3].endswith(q[1]):
            p["access_date"]=q[4]
            return 68,dict(title=q[3],source=q[6],year=q[2])
    if not (b:=_body(r,p)):return
    if q:=re.fullmatch(r"("+_TITLE+r")\. Retrieved from (https?://.+?)\.",b):
        if not s and t.endswith(key(q[2]))and _locate_url(p,q[2]):return 71,dict(title=q[1])
    if q:=re.fullmatch(r"([0-9]{4}-\d{2} [A-Za-z ]+ report)\. ([A-Z][a-zA-Z ]+ Government)\. Retrieved from (https?://.+?)",b):
        if not s and t.endswith(key(q[3]))and _locate_url(p,q[3]):return 70,_mono(q[1],q[2])
    if q:=re.fullmatch(r"("+_TITLE+r")\. ([A-Z][A-Za-z ]+ Institute)\. Retrieved ([A-Z][a-z]+ \d{1,2}, (\d{4})), from (https?://\S.{7,189})",b):
        if s==q[4]and key(q[2])in t and _locate_url(p,q[5]):
            p["access_date"]=q[3];return 69,_mono(q[1],q[2])
    if q:=re.fullmatch(r"(?:[A-Z][a-z]+ \d{1,2}\)\. )?([A-Z][^:]{5,64}, Inc\. [a-z][a-zA-Z0-9, -]{22,145})\. ([A-Z][a-zA-Z ]+, Inc\.) \[Website\]\. Retrieved from (https?://.+)",b):
        if (q[1].startswith(q[2])and t==key(q[2])and key(q[1])in s and "website"in s and
                s.endswith(key(q[3])[-40:])and p["left_anchor"]>len(key(q[1]+q[2]))and _locate_url(p,q[3])):
            p["separate_note"]="Website"
            return 67,dict(title=q[1],source=q[2])

def _volume(p,t,source,person=None,press=None,pages=None):
    u=t.strip()
    if u.startswith("“")and u.endswith("”"):u=u[1:-1]
    u=u.rstrip("., ")
    if (not u or not _safe_quotes(u)or not _safe_quotes(source)or len(key(u))<4 or len(key(source))<5 or
            re.search(r"(?i)(?:\bIn: [A-Z]|[.]\s*In\s+[A-Z]|\(eds?\b|\b(?:pp?|vol)\.)",source)
            or source.endswith((","," ",".”"))):return
    x=dict(title=u,source=source,container_title=source)
    if person:x["editor"]=person.strip(" ,")
    if press:x["publisher"]=press.rstrip(" .")
    if pages:x["pages"]=_loc(pages)
    return x

def _chapter(r,p):
    if any(r.get(k)for k in ("num","volume","issue","editor","publisher","container_title")):return
    if not r.get("title"):return
    u=p["full_text"];b=_body(r,p)
    if not b:
        if q:=re.fullmatch(r"(.{4,52}), “([^“”]{6,87})”, in ([A-Z][a-zA-Z .]{4,43} & [A-Z][a-zA-Z ]{4,52})\(eds\), ("+_TITLE+r"), ([A-Z][A-Za-z ]+University Press), ("+_YEAR+r")\.",u):
            if key(q[1])==key(r["authors_raw"])and key(q[2])==key(r["title"])and r["year"]==q[6]:
                return 83,_volume(p,q[2],q[4],q[3],q[5])
        return
    b,doi=_strip_doi(p,r,b)
    if r.get("doi")and not doi:return
    v=re.fullmatch(r"(.{6,223}?[.?!]|“[^“”]{5,187}[,.]”) [Ii]n[:]? (.{6,354})",b)
    if v:
        title,rest=v.groups()
        if q:=re.fullmatch(r"([A-Z][A-Za-zÀ-ž ,.&\-]{3,184}?)\s*\(([Ee]ds?\.?)\)[.,]?\s+(.{6,247})",rest):
            people,kind,work=q.groups()
            if not _safe_quotes(people)or re.search(r"(?i)(?:[.]\s*in\s|\b(?:press|publisher|volume)\b)",people):return
            if m:=re.fullmatch(r"(.{5,138}?),?\s+\(pp\. ("+_RANGE+r")\)[.,]\s+("+_PUBL+r"|"+_ADDRESS+r")[.]?",work):
                x=_volume(p,title,m[1],people,m[3],m[2])
                if x:x.update(doi)
                return 79 if doi else 86 if work.endswith("Publishing.")else 75,x
            if m:=re.fullmatch(r"(.+?) \(Vol\. (\d+); ("+_RANGE+r")\)\. ("+_ADDRESS+r")\.",work):
                x=_volume(p,title,m[1],people,m[4],m[3])
                if x:x['volume']=m[2]
                return 78,x
            if m:=re.fullmatch(r"("+_TITLE+r")(?: (\(\d+(?:st|nd|rd|th) ed\.\)))?\. ("+_ADDRESS+r"|"+_PUBL+r")(?:, ("+_RANGE+r"))?\.",work):
                if not (":"in m[3]or "Publications"in m[3]or "Press"in m[3]):return
                if m[2]:p["separate_note"]=m[2]
                return 77 if m[2]else 76 if m[4]else 81,_volume(p,title,m[1],people,m[3],m[4])
        if q:=re.fullmatch(r"("+_TITLE+r")\. ("+_PUBL+r"), ("+_RANGE+r")\.",rest):
            if key(r.get("pages"))==key(q[3]):return 85,_volume(p,title,q[1],None,q[2],q[3])
        if q:=re.fullmatch(r"([A-Z][a-zA-Z.,& ]{7,90}) eds\. ("+_TITLE+r")\. ("+_ADDRESS+r")",rest):
            return 82,_volume(p,title,q[2],q[1],q[3])
        if q:=re.fullmatch(r"("+_TITLE+r"), edited by ([A-Z][A-Za-z ]{3,57}), ("+_RANGE+r")\. ("+_ADDRESS+r")\.",rest):
            p["preserved_source_note"]=q[2]
            return 80,_volume(p,title,q[1],q[2],q[4],q[3])
    if q:=re.fullmatch(r"(“[^“”]{6,112}”) ([A-Z][A-Za-z,. ]{7,102}) eds?\. ("+_TITLE+r")(, \d+(?:st|nd|rd|th) Edition)?\. ("+_ADDRESS+r")\.",b):
        if q[4]:p["separate_note"]=q[4][2:]
        return 82,_volume(p,q[1],q[3],q[2],q[5])
    if q:=re.fullmatch(r"“([^“”]{9,180}),” Paper presented at (.{8,128}, [A-Z][a-z]+, [A-Z][a-z]+)\.",b):
        p["separate_note"]="Paper presented at"
        return 84,dict(title=q[1],source=q[2])
    if doi and (q:=re.fullmatch(r"("+_TITLE+r")\. ("+_TITLE+r"), ("+_RANGE+r")",b)):
        x=_volume(p,q[1],q[2],pages=q[3])
        if x:x.update(doi)
        return 87,x


NAMES+=("gap_editor_array_carry","gap_url_in_numbered_revision","gap_native_credit_before_url")
def _same_editors(r,p):
    if not isinstance(r.get("editor"),list)or not (r.get("container_title")and r.get("title")and r.get("source")):return
    if any(r.get(k)for k in ("pages","publisher","volume","issue","num","doi")):return
    s=_body(r,p)
    if not s:return
    q=re.fullmatch(r"“([^“”]{10,195})\.” In: ([A-Z][A-Za-z ,]{5,92}) \(eds\.\)\. ("+_TITLE+r")\. ("+_ADDRESS+r")\.",s)
    if (q and key(q[1])==key(r["title"])and q[2].split(", ")==r["editor"]and 
        key(r["source"]).endswith(key(r["container_title"]))and key(r["container_title"]).endswith(key(q[4]))):
        p["preserved_source_note"]=q[2]
        return 88,dict(source=q[3],container_title=q[3],publisher=q[4])

def _notice(r,p):
    a=key(r["authors_raw"]);y=r.get("year")
    if not r.get("title")or r.get("source")or r.get("num")or any(r.get(k)for k in ("pages","issue","volume","doi")):return
    q=re.fullmatch(r"([가-힣 ]{4,34}) \(("+_YEAR+r")\.(\d{2})\.(\d{2})\.\)\.? (.{8,86})\. (?:([가-힣]{5,17})\. 출처: )?(https?://[^\n]{17,205})",p["full_text"])
    if not (q and key(q[1])==a and q[2]==y and key(q[7])[-10:]in key(r["title"])and _locate_url(p,q[7])):return
    p["citation_date"]=".".join(q.group(2,3,4))
    if q[6]and a.endswith(q[6])and re.fullmatch(r"[가-힣 ?\-]{9,114}",q[5]):
        return 90,dict(title=q[5],source=q[6])
    if not q[6]and re.fullmatch(r"[가-힣 ]{6,74}\("+y+r"\.\d\d\.\d\d\. 개정\)",q[5]):
        return 89,dict(title=q[5])

def _assign(r,p):
    if isinstance(r.get("editor"),list):return _same_editors(r,p)
    for func in (_journal,_quoted_end,_roman,_report,_resources,_media,_chapter,_notice,_monograph):
        q=func(r,p)
        if q and q[1]:return q

def _possible(r):
    return (r.get("style")in ("authoryear","numbered")and r.get("uid")and r.get("year")
        and r.get("authors_raw")and isinstance(r.get("page"),int)and r.get("raw")
        and not (r.get("printed_structure")or r.get("manual")or r.get("source_review"))
        and (r.get("confidence")or{}).get("source")=="layoutx_region" and r.get("authors")
        and isinstance(r.get("year"),str)and all(not isinstance(r.get(k),(list,dict))for k in current._FIELDS if k!="editor"))
def _space(f,p,r):
    text=p['full_text'];n=p["page"]
    for m in re.finditer(r"\b([A-Z][a-z]{2,12})([A-Z][a-z]{3,14})\b",text):
        joined=m[0];split=m[1]+" "+m[2]
        if text.count(joined)!=1:continue
        sources={ch:uid for ch,words in f.words(n).items()for uid,word in words if r["uid"]==uid and split in word}
        if len(sources)>=2:
            text=text.replace(joined,split)
            p.setdefault("line_folds",[]).append(dict(from_lines=joined,reading=split,channels=sources))
    p["full_text"]=text

def _verified(rows,i,p,kind,x):
    r=rows[i];fresh=dict(r,**x);s=key(p["full_text"])
    if not fresh.get("title")or len(key(fresh["title"]))<3 or key(r["raw"]) in s:return
    if len(key(r["authors_raw"]))>=6 and s.count(key(r["authors_raw"])+key(r.get("year")))>1:return
    if any(val and (not key(val)or key(val)not in s)
           for k in current._FIELDS if not(k=="authors_raw"and p.get("ditto_byline"))
           for val in [fresh.get(k)]):return
    if any(v!=v.strip()for v in x.values()if isinstance(v,str)):return
    if "authors"in x and not all(key(name)and key(name)in key(fresh["authors_raw"])for name in x["authors"]):return
    if x.get("title")and not _safe_quotes(x["title"]):return
    if "title"in x and key(x["title"])==key(r.get("title"))and not re.search(r"[\n<>*]",r["title"]):
        if plain(r["title"]).strip(" .,“”\"")==x["title"]:x["title"]=r["title"]
    # The second reading must account for the missed passage, including the
    # junctions of the surrounding words, across its final fields and notes.
    parts={k:key(fresh.get(k))for k in current._FIELDS}
    covered=set()
    slots=list(parts.values())+[key(p.get(note))for note in ("separate_note","access_locator",
             "preserved_source_note","translator_statement","publication_place","volume_label","article_number")]
    field_coverage=set()
    for piece in slots+["pp","vol"]:
        if not piece:continue
        for hit in re.finditer(re.escape(piece),s):
            covered.update(range(hit.start(),hit.end()))
            if piece in slots:field_coverage.update(range(hit.start(),hit.end()))
    start=p["left_anchor"];stop=len(s)-p["right_anchor"]
    if not field_coverage.intersection(range(start,stop)):return
    if set(range(start,stop))-covered:return
    if r.get("pages")and x.get("pages")and key(x["pages"])!=key(r["pages"])and not (
         p.get("range_inside_issue")or p.get("range_inside_book")):return
    if r.get("volume")and x.get("volume")and key(x["volume"])!=key(r["volume"]):return
    if r.get("doi")and x.get("doi")and not key(x["doi"]).startswith(key(r["doi"])):return
    # A full spelling already held by another record takes priority.
    for j,other in enumerate(rows):
        if j==i:continue
        if key(other.get("raw"))in (s,key(r["raw"])):return
        if (key(other.get("title"))==parts["title"]and other.get("year")==fresh.get("year")and
            (key(r.get("title"))!=parts["title"]or key(other.get("source"))==parts["source"])):return
    return {k:v for k,v in x.items()if v and r.get(k)!=v}

def _read(f,items):
    result={}
    for i,r in enumerate(items):
        if not _possible(r):continue
        p=_observe(f,r)
        if not p:continue
        _space(f,p,r)
        if not (choice:=_assign(r,p)):continue
        kind,x=choice
        if not (patch:=_verified(items,i,p,kind,x)):continue
        p.update(expected=x,comparison="physical_lines_and_ocr_before_field_split")
        result[i]=(NAMES[kind],patch,p)
    return result

def route(f,items):
    if not getattr(f,"read_units",None):return {}
    if not hasattr(f,"interrupted_lines"):f.interrupted_lines={}
    sig=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
          tuple(repr(r.get(k))for k in current._FIELDS+("authors","layout","grammar")),bool(r.get("printed_structure")),
          bool(r.get("manual")),bool(r.get("source_review")),(r.get("confidence")or{}).get("source"))for r in items)
    if sig not in f.interrupted_lines:f.interrupted_lines[sig]=_read(f,items)
    return f.interrupted_lines[sig]

