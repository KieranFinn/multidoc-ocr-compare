"""Recover a work title broken by a *field boundary* inside a complete citation.

Read entire physical row runs. Require a unique printed range with no residual
text at either end, matching OCR provenance and an independently closed right
edge. Never extend a range to the next publication. The raw line is immutable.
"""
import re
from printed import reference_closing as closing
from printed.reference_pages import key,plain
from printed.reference_sequence import _provenance
from printed import reference_line_runs as lines

_YEAR=lines._YEAR
_PAGES=lines._RANGE
NAMES=("band_comma_continuation","band_native_continuation","band_embedded_quote",
       "band_two_mentions_of_year","band_leading_word_in_journal","band_title_at_year",
       "band_italic_is_journal","band_italic_and_issue_range","band_volume_in_italic",
       "band_article_at_suffix","band_issue_is_not_pages","band_title_swallowed_journal",
       "band_title_swallowed_issue","band_title_swallowed_pages","band_secondary_sentence",
       "band_wrapped_doi_and_issue","band_series_inside_year","band_title_at_url",
       "band_numerical_end_in_title","band_subscript_in_title","band_source_also_has_title",
       "band_journal_with_issue","band_source_pages_before_doi","band_numbered_journal",
       "band_roman_quoted_issue","band_native_volume_after_source")

def _candidate(r):
    return (r.get("style")in ("authoryear","numbered","bracketed")and r.get("uid")and
        r.get("year")and r.get("raw")and isinstance(r.get("year"),str)and isinstance(r.get("page"),int)and
        not(r.get("printed_structure")or r.get("source_review")or r.get("manual")or
            r.get("publisher")or r.get("editor")or r.get("container_title"))and
        r.get("title")and r.get("authors_raw")and (r.get("confidence")or{}).get("source")=="layoutx_region"
        and all(not isinstance(r.get(k),(list,dict))for k in closing._FIELDS)
        and len(r["raw"])<1100 and not re.search(r"[\x00-\x08]",r["raw"]))

def _physical(f,r,*,predicate=True,empty_heading=False):
    n=r["page"];w=key(r["raw"])
    if not 1<=n<=f.count or not 16<=len(w)<=800:return
    loc=f.locate(n,w)
    if not loc or loc[3]or loc[4]:return
    c,start,last,_,_=loc
    if last-start>19:return
    col=f.column(n,c)[0];band=col[start:last+1]
    if not band:return
    top=band[0];s=top["size"];left=top["box"][0];h=f.at(n)["height"]
    if not (5<s<17 and top["baseline"]>.036*h and band[-1]["baseline"]<.96*h):return
    for u,v in zip(band,band[1:]):
        same=(abs(v["baseline"]-u["baseline"])<.12*s and .03*s<v["box"][0]-u["box"][2]<4.8*s)
        if (abs(v["size"]-s)>1.1 or not (same or .59*s<v["baseline"]-u["baseline"]<3.07*s and
            -1.28*s<v["box"][0]-left<8.55*s) or
            re.match(r"^\[\d{1,3}\]\s+[A-Za-z가-힣一-龥]",v["text"])):return
    votes=f.ocr(n,w)
    if sum(bool(ids)and ids[0]==r.get("uid")for ids in votes.values())<2:return
    p=dict(page=n,column=c,at=start,rows=band,ocr=votes,style="row",
           heading=r.get("authors_raw"),mode="intact_print_band")
    origin=_provenance(f,n,p)
    if not origin or origin[0]!=r.get("uid"):return
    # Folding OCR fragments is more costly than the boundary check; do
    # this after the text-only screen and verify the reading a second time.
    p["full_text"]=plain(" ".join(x["text"]for x in band))
    if key(p["full_text"])!=w:return
    if last+1<len(col):
        nxt=col[last+1];x0=top["box"][0];x1=nxt["box"][0]
        if abs(x0-x1)<.67*s and 1.1*s<nxt["baseline"]-band[-1]["baseline"]<3*s:
            if re.match(r"^[A-Z][a-zA-Z-]{1,25}, [A-Z]\.\s*(?:[A-Z]\. )?\("+_YEAR+r"[a-z]?\)",nxt["text"]):p["new_publication"]=nxt
            if r.get("num")and re.match(r"^\["+str(int(r["num"])+1)+r"\] ",nxt["text"]):p["next_ordinal"]=nxt
    if empty_heading and not r.get("authors_raw"):
        p["heading"]=band[0]["text"]
    elif not key(r.get("authors_raw")):
        if not re.fullmatch(r"_{3,12}",r["authors_raw"]):return
        date="("+str(r["year"])+")."
        anchor=[b for t,font,b in f.paint(n)if t==date and b[1]<top["baseline"]<b[3]and
                1.1*s<b[0]-left<6.4*s]
        recorded=[ch for ch,ls in f.words(n).items()for uid,text in ls if uid==r["uid"]and
            r["authors_raw"]+" "+date in text]
        if len(anchor)!=1 or not recorded:return
        p["underlined_credit"]=dict(mark=r["authors_raw"],date=date,bounds=anchor[0],channels=recorded)
        p["heading"]=date
    if predicate and not _parse(r,dict(p)):return
    full,notes=lines._joined(f,n,band)
    p["full_text"]=full
    if notes:p["line_folds"]=notes
    lines._space(f,p,r)
    if key(p["full_text"])==w:return p

def _keep_math(r,p,title):
    """Preserve superscript/subscript markup already in a reliable title.

    A plain chemical formula from the physical line can be identified
    with the exact old TeX token only when there is one possible location.
    """
    raw=r.get("title")or""
    if "$"not in raw and not re.search(r"<(?:sup|sub)>\d",raw):return title
    pattern=re.compile(r"\$\s*([A-Z][A-Za-z]{0,6})[_^]\{(\d{1,3})\}\s*\$|([A-Za-z]{1,7})<(?:sup|sub)>(\d+)</(?:sup|sub)>")
    found=list(pattern.finditer(raw))
    if not found or raw.count("$")!=2*sum(q[0].startswith("$")for q in found):return
    marked={}
    for m in found:
        before=(m[1]or m[3])+(m[2]or m[4])
        marked.setdefault(before,[]).append(m[0])
    for before,wanted in marked.items():
        k=r"(?<![A-Za-z0-9])"+re.escape(before)+r"(?!\d)"
        if len(re.findall(k,title))!=len(wanted)or len(set(wanted))>1:return
        title=re.sub(k,lambda _:wanted[0],title)
        p.setdefault("subscript",[]).append({"print":before,"old_markup":wanted[0],"count":len(wanted)})
    return title

def _journal(r,p):
    if not r.get("title")or not r.get("authors_raw"):return
    if r.get("num")and not str(r["num"]).isdecimal():return
    pair=lines._journal(r,p)
    if not pair:return
    kind,x=pair
    if any(k in x for k in ("authors","authors_raw","year")):return
    body=lines._body(r,p)
    if not body or any(ord(c)in (0xfffe,0xfffd)for c in body):return
    u=key(r.get("title"));a=key(r.get("source"))
    t=key(x["title"]);s=key(x["source"]);volume=key(x.get("volume"));issue=key(x.get("issue"))
    pages=key(x.get("pages"));doi=key(x.get("doi"))
    if not u or u==t and s==a or len(s)<(3 if kind==21 else 4)or len(t)<4:return
    if not (pages or volume)or re.search(r"(?i)\b(?:vol\.?|no\.?|pp?\.)$",x["source"]):return
    if re.search(r"(?i)(?:https?://|[.] doi\b|[,. ]pp[.]\s*\d|\d+(?:\(\d+\))?[, ]+\d+\s*[-–]\s*\d+|\b(?:Press|Publisher)\b[,.:] |\.\s*In[: ] [A-Z])",x["title"]):return
    # One work and one imprint must account for the whole dated part,
    # including the end of the previous title or publication string.
    journal_body=body if not doi else re.split(r"(?:https?://|(?i:doi):)",body)[0]
    inside=re.findall(_PAGES,x["title"])
    if inside and not all(re.fullmatch(_YEAR+r"\s*[-–]\s*"+_YEAR,g)or g==r.get("pages")or re.fullmatch(r"\d{1,2}-\d{1,2}",g)for g in inside):return
    if len(re.findall(_PAGES,journal_body))>len(inside)+bool(pages)+bool(re.search(r"[-–]",str(x.get("issue","")))):return
    if key(body).count(t)!=1 or (doi and x.get("doi")!=r.get("doi")and not (p.get("wrapped_doi")and x["doi"].startswith(r["doi"]))):return
    if x.get("year")or (r.get("doi")and not doi):return
    if (s in t and len(s)>12)or re.search(r"\b[A-Z][a-z]+[.]\s+[A-Z]\.?$",x["title"]):return
    if p.get("range_inside_book")and key(r.get("pages"))not in t:return
    if re.search(r"[.;]\s*[A-Z][A-Za-z]{1,26},\s+[A-Z][.]",x["title"]):return
    if key(r.get("pages"))and key(r.get("pages"))!=pages and not (
            p.get("range_inside_issue")or p.get("range_inside_book")):return
    if not lines._safe_quotes(x["title"])or not lines._safe_quotes(x["source"]):return
    basis=None
    if u==t:
        if not a or s not in a:return
        if key(r.get("source")).startswith(t+s):basis=20
        elif not a.startswith(s):return
        elif p.get("range_inside_issue"):basis=10
        elif kind==3:basis=21
        elif r.get("doi"):basis=22
        elif r.get("num"):basis=23
        elif kind==21:basis=25
        else:basis=24
        x.pop("title")
    elif u in t:
        if not (a and a in key(body)):return
        if kind==21 and t==u+a and len(a)>4:basis=1 if issue else 0
        elif kind==6 and "“"in x["title"]and "”"in x["title"]and t.startswith(u):basis=2
        elif (p.get("printed_year_suffix")and r["year"]in x["title"]and not t.startswith(u)and
                t.split(r["year"],1)[-1].startswith(u)):basis=3
        elif (t.startswith(u)and (t+s+volume+issue).startswith(u+a)and ","in x["title"]and pages):basis=0
    elif u.startswith(t+s)or u.startswith(t+"in"+s):
        if u.startswith(t+"in"+s)and kind==23:basis=14
        elif p.get("range_inside_book"):basis=18
        elif p.get("range_inside_issue"):basis=10
        elif u==t+s and re.match(r"(?i)^vol\.? ",r.get("source")or""):basis=30
        elif u==t+s:basis=12 if issue and not pages else 11
        elif u==t+s+volume+issue:basis=12
        elif u in (t+s+volume+issue+pages,t+s+volume+issue+pages+"httpsdoiorg"+doi):basis=13
        elif key(body)==u:basis=13
        if "$"in r["title"]and basis is not None:basis=19
    elif (u in (s,s+volume)or s=="the"+u)and t+s in a:
        if s=="the"+u:basis=4
        elif p.get("range_inside_issue"):basis=7
        elif u==s+volume:basis=8
        elif x.get("issue")and not pages:basis=9
        else:basis=6
    elif (r["year"]in x["title"]and u.endswith(s)and
            t.endswith(u[:-len(s)])and u[:-len(s)]and a==volume+issue):basis=5
    elif (doi and pages and issue==r.get("year")and not a and u.startswith(pages)and u.endswith(doi)):
        p["repeat_volume"]=x.pop("issue");basis=17
    if basis is None:return
    if "title"in x:
        title=_keep_math(r,p,x["title"])
        if not title:return
        x["title"]=title
    if p.get("wrapped_doi")and u!=t:basis=15
    if key(x.get("issue"))==r["year"] or volume==r["year"]:
        if volume==r["year"]and re.search(r"\b"+r["year"]+r"\(\d+\)",body):
            p["annual_volume"]=volume;basis=16
        else:return
    return basis,x


NAMES+=("band_initial_outside_opening_quote","band_cjk_tail_after_inner_title",
        "band_opening_quote_at_both_edges","band_in_multiword_serial",
        "band_foreign_volume_label","band_announced_publication",
        "band_periodical_and_year","band_article_number_after_place",
        "band_dissertation_after_place","band_nested_quote_in_law_title",
        "band_article_before_abbreviated_imprint","band_event_after_title",
        "band_timestamp_after_title","band_work_after_initials","band_periodical_and_infix")

def _special(r,p):
    u=p["full_text"];a=key(r.get("authors_raw"));y=r.get("year")
    t=key(r.get("title"));s=key(r.get("source"));pg=key(r.get("pages"))
    if not (y and a and t)or r.get("doi"):return
    b=lines._body(r,p)
    if not r.get("num") and (not b or b.startswith(("im Erscheinen)", "in press)", "S. "))):
        if q:=re.fullmatch(r"([A-Z][A-Za-z .\-]{6,105}), “(“[A-Z][A-Za-z -]{3,46}” [A-Z][A-Za-z ,:\-]{15,197})“, ([A-Z][A-Za-z &\-]{4,56}), ("+_YEAR+r"), pp\. ("+_PAGES+r")\.",u):
            if a==key(q[1])and y==q[4]and pg==key(q[5])and key(q[2]+q[3])==t+s:
                p["outer_brackets"]=["“","“"];p["inner_quote"]=q[2].split("”")[0]+"”"
                return 28,dict(title=q[2],source=q[3])
        if q:=re.fullmatch(r"([A-ZÀ-Ž][A-Za-zÀ-žß\-]{2,29}), ((?:Der|Die|Das|Ein|Eine) “[^“”]{5,55}”: [A-ZÀ-Ž][a-zA-ZÀ-žß -]{14,154}[?!]?), ([A-Z]{2,10}) ("+_YEAR+r"), S\. (\d{1,5}) ff\.",u):
            if (q[4]==y and key(q[1]+q[2].split()[0])==a and key(q[2].split('“')[1].split('”')[0])==t and
                    key(q[1]+q[2]+q[3]+y+"S"+q[5]+"ff")==a+t+s and not pg):
                p["separate_note"]="S. "+q[5]+" ff.";p["unresolved_printed_page_range"]=p["separate_note"]
                p["heading"]=q[1]
                return 35,dict(title=q[2],authors_raw=q[1],authors=[q[1]],source=q[3])
        if q:=re.fullmatch(r"(.{6,96}?) \(("+_YEAR+r"), (im Erscheinen|in press)\)\. ([A-Z][A-Za-zÀ-žß -]{16,145})\. In: ([A-Z][A-Za-zÀ-žß -]{5,57}\. Zeitschrift für [A-Za-zÀ-žß -]{9,91})\.",u):
            if (key(q[1])==a and q[2]==y and not (s or pg)and key(q[3]+q[4]+"In"+q[5])==t):
                p["separate_note"]=q[3]
                return 31,dict(title=q[4],source=q[5])
        if q:=re.fullmatch(r"([A-ZÀ-Ž][A-Za-zÀ-žß\-]{2,29}(?:, [A-Z]\.)?), ([A-Z][A-Za-zÀ-žß, –\-]{9,133}[?]?), ([A-Z]{2,9}|[A-Z][a-zA-Z]{2,7}\. Online) ("+_YEAR+r"), S\. (\d{1,5}) ff\.",u):
            if (q[4]==y and key(q[1]+q[2]+q[3])==a and t==key("S"+q[5]+"ff")and not s and not pg and
                " In:"not in q[2]and q[2].count(",")<=1):
                p["separate_note"]="S. "+q[5]+" ff.";p["unresolved_printed_page_range"]=p["separate_note"]
                p["heading"]=q[1]
                return 32,dict(title=q[2],authors_raw=q[1],authors=[q[1]],source=q[3])
        credit=r"[A-ZÀ-Ž][A-Za-zÀ-žß-]{2,23}, (?:[A-Z]\.){1,3}"
        if q:=re.fullmatch(r"((?:"+credit+r"/){1,3}"+credit+r"): ([A-Z][A-Za-zÀ-žß -]{4,79}: [A-Z][A-Za-zÀ-žß -]{9,92})\. In: (Zeitschrift für [A-Za-zÀ-žß -]{4,76}) (\d{1,3}) \(("+_YEAR+r")\), S\. ("+_PAGES+r")\.",u):
            if (q[5]==y and key(q[6])==pg and t==key("S"+q[6])and not s and
                 key(q[1]+q[2]+"In"+q[3]+q[4])==a):
                p["heading"]=q[1]
                return 39,dict(authors_raw=q[1],authors=q[1].split("/"),title=q[2],source=q[3],volume=q[4])
        return
    if not b:return
    if q:=re.fullmatch(r"([A-Z][A-Za-zÀ-žß -]{5,49} “([A-Za-zÀ-žß -]{3,61})”)\. In *: ([A-Z][A-Za-zÀ-žß -]{3,59}) (\d{1,3}), (\d{1,2}), S\. ("+_PAGES+r")\.",b):
        if (key(q[2])==t and pg==key(q[6])and s==key("In"+q[3]+q[4]+q[5]+"S"+q[6])):
            p["inner_quote"]=q[2];return 40,dict(title=q[1],source=q[3],volume=q[4],issue=q[5])
    if q:=re.fullmatch(r"([A-Z])“([a-z]{3,19} [^“”]{10,240})\.” ([A-Z][A-Za-z &\-]{5,91}) [Vv]ol\. (\d{1,3}), [Nn]o\. (\d{1,3}), ("+_PAGES+r")\.",b):
        if t==key(q[2])and s==key(q[3])and r.get("volume")==q[4]and r.get("issue")==q[5]and pg==key(q[6]):
            p["missing_head"]=q[1];p["outer_brackets"]=["“","”"]
            return 26,dict(title=q[1]+q[2],source=q[3])
    if q:=re.fullmatch(r"([ぁ-ヿ一-龥⋅・'’\d]{5,54}」[ぁ-ヿ一-龥]{3,30}), ([一-龥]{3,20}) (\d{1,3})\((\d{1,2})\), ("+_PAGES+r")\.",b):
        if (key(q[1].split("」")[0])==t and pg==key(q[5])and key(b)==t+s and r.get("grammar")=="remnant_quote"):
            p["unpaired_marker"]="」"
            return 27,dict(title=r["title"]+"」"+q[1].split("」")[1],source=q[2],volume=q[3],issue=q[4])
    if q:=re.fullmatch(r"([A-ZÀ-Ž][A-Za-zÀ-žß ,:()\-/–]{14,235})\. In: ([a-zA-ZÀ-žß –-]{5,67}\. Zeitschrift für [a-zA-ZÀ-žß –-]{6,90}), (\d{1,3})\((\d{1,2})\), ("+_PAGES+r")\.",b):
        if key(q[1]).startswith(t+s)and s and t!=key(q[1])and pg==key(q[5]):
            p["separate_note"]="In:"
            return 29,dict(title=q[1],source=q[2],volume=q[3],issue=q[4])
    if q:=re.fullmatch(r"([A-ZÀ-Ž][A-Za-zÀ-žß ,:()\-/–]{14,240})\. In: ([a-zA-ZÀ-žß -]{0,35}Zeitschrift für [A-Za-zÀ-žß -]{5,84}), Jg\. (\d{1,3}) \((\d{1,3})\), ("+_PAGES+r")\.",b):
        if t==key(q[1]+"In"+q[2])and s==key("Jg"+q[3]+q[4])and pg==key(q[5]):
            p["volume_label"]="Jg.";p["source_designator"]=r["source"];return 30,dict(title=q[1],source=q[2],volume=q[3],issue=q[4])
    if q:=re.fullmatch(r"([A-Z][A-Za-z0-9 '():\-]{20,223}, [A-Z][A-Za-z ]{2,40})\. ([A-Z][A-Za-z &-]{5,76}) (\d{1,3})\((\d{1,2})\): (\d{3,7})\.",b):
        if (r.get("num")and key(q[1].split(",")[0])==t and t+s==key(b)and not pg and
                (title:=_keep_math(r,p,q[1]))):
            p["unlabeled_locator"]=q[5]
            return 33,dict(title=title,source=q[2],volume=q[3],issue=q[4])
    if q:=re.fullmatch(r"([A-Z][A-Za-z0-9 '():\-]{20,231}, [A-Z][A-Za-z ]{2,35})\. ((?:Master['’]s Thesis|Doctoral Dissertation), (?:University of [A-Z][a-zA-Z -]{3,43}|[A-Z][A-Za-z -]{3,47} University))\.",b):
        if (r.get("num")and key(q[1].split(",")[0])==t and key(q[1]+q[2].split(",")[0])==t+s and not pg and
                (title:=_keep_math(r,p,q[1]))):
            return 34,dict(title=title,source=q[2])
    if q:=re.fullmatch(r"([A-Z][A-Za-z -]{14,146}, [a-z][a-z -]{6,59}), ([A-Z][a-z]{1,6}\. J\. [A-Za-z &-]{9,67}), Vol\. (\d{1,3}), No\. (\d{1,3}), pp\.\s*("+_PAGES+r"), available at (https?://\S{12,170})",b):
        if (key(q[1])==t+s and q[3]==r.get("volume")and r.get("issue")==q[4]and pg==key(q[5])):
            p["access_locator"]=q[6]
            return 36,dict(title=q[1],source=q[2])
    if (q:=re.fullmatch(r"([A-Z][A-Za-z :\-]{12,171}, [a-z][a-z -]{4,39})\. (Papers? (?:contributed to|presented at) [a-zA-Z &-]{12,103}, [A-Z][a-z]+ ("+_YEAR+r"), [A-Za-z -]+, [A-Za-z ]{4,41})\. ("+lines._ADDRESS+r")\.",b)):
        if key(q[1]+q[2]).startswith(t+s)and t==key(q[1].split(",")[0])and q[3]==y and not pg:
            return 37,dict(title=q[1],source=q[2],publisher=q[4])
    if q:=re.fullmatch(r"([A-Z][A-Za-z :\-]{12,188}, [A-Z][a-zA-Z ]{5,52}, and [A-Z][a-zA-Z ]{5,59}) (On [A-Z][a-z]+ \d{1,2}, a paper was delivered at (?:the )?)([A-Z][A-Za-z ’'\-]{29,217})\.",b):
        if t==key(q[1].split(",")[0])and s==key(q[1].split(",")[1])and not pg:
            p["separate_note"]=q[2].strip();return 38,dict(title=q[1],source=q[3])


NAMES+=("band_foreign_label_month","band_foreign_roman_issue","band_collected_text",
        "band_foreign_press_editor","band_foreign_editor_code","band_paper_by_day",
        "band_part_before_in","band_repeated_publication_name",
        "band_title_after_underline","band_bracketed_sponsor","band_film_role_label",
        "band_distinct_foreign_translation","band_press_after_credits","band_meeting_caption",
        "band_annual_meeting","band_course_grade_in_title","band_series_sentence",
        "band_list_ends_before_new_person","band_third_item_after_abbreviation",
        "band_public_body_by_year","band_numbered_institute_statement",
        "band_news_source_across_baseline")

def _source_first(r,p):
    if r.get("num")or r.get("source")or r.get("doi")or r.get("issue")or r.get("volume"):return
    text=p["full_text"];a=key(r.get("authors_raw"));y=r.get("year")
    t=key(r.get("title"));pg=key(r.get("pages"))
    if not (a and t and str(r["title"]).startswith("S. ")):return
    if q:=re.fullmatch(r"([A-Z][A-Za-zÀ-žß]{3,22}), ([A-Z][a-zA-ZÀ-žß -]{14,108}), in: ([A-Z][A-Za-zÀ-žß /-]{12,94}), ([A-Z][A-Za-zÀ-žß -]{10,109}), ("+_YEAR+r"), S\. (\d{1,4})\.",text):
        if (key(q[1]+q[2]+"in"+q[3]+q[4])==a and y==q[5]and t==key("S"+q[6])and not pg and "/"in q[3]):
            p["heading"]=q[1];p["preserved_source_note"]=q[3]
            return 47,dict(title=q[2],authors_raw=q[1],authors=[q[1]],source=q[4],container_title=q[4],pages=q[6])
    if text.count("In:")!=1 or text.count("S. ")!=1:return
    h=re.fullmatch(r"([A-ZÀ-Ž][a-zA-ZÀ-žß-]{2,28}, (?:[A-Z][a-z]?\.){1,3}(?: v\.)?): (.{4,219})\. In:\s*(.{5,316}), S\. (\d{1,5}(?:-\d{1,5})?)\.(\d{1,2})?",text)
    if not h or t!=key("S"+h[4]+(h[5]or ""))or not a.startswith(key(h[1]+h[2]+"In")):return
    if pg and pg!=key(h[4])and not re.match(r"^.+ Vol\. [XLIV]+, nos\. \d+-\d+ ",h[3]):return
    if h[5]:
        # Retain a separate raised note alongside the raw citation.
        p["preserved_source_note"]=h[5]
    p["heading"]=h[1]
    x=dict(title=h[2],authors_raw=h[1],authors=[h[1]],pages=h[4])
    if q:=re.fullmatch(r"([A-Z][A-Za-zÀ-žß -]{5,60}) (\d{1,3})\. Jg\., H\.(\d+) \(([A-Za-zÀ-žß/]{4,48}) ("+_YEAR+r")\)",h[3]):
        if y==q[5]and pg==key(h[4]):
            p["volume_label"]="Jg.";p["separate_note"]=q[4];return 41,dict(x,source=q[1],volume=q[2],issue=q[3])
    if q:=re.fullmatch(r"([A-Z][A-Za-zÀ-žß -]{5,60}) Vol\. ([XLIV]{1,9}), nos\. (\d+-\d+) \(([a-z-]{5,42}) ("+_YEAR+r")([a-f]?)\)",h[3]):
        if pg==key(q[3])and y==q[5]:
            p["range_inside_issue"]=r["pages"];p["separate_note"]=q[4]
            if q[6]:p["printed_year_suffix"]=y+q[6]
            return 42,dict(x,source=q[1],volume=q[2],issue=q[3])
    if q:=re.fullmatch(r"(Ders\.)\: (.{5,98})\. ("+lines._ADDRESS+r") ("+_YEAR+r")",h[3]):
        if y==q[4]and pg==key(h[4]):
            p["unverified_byline"]=q[1]
            return 43,dict(x,container_title=q[2],source=q[2],publisher=q[3])
    if q:=re.fullmatch(r"([A-Z][a-zA-ZÀ-žß. /]{4,94}) \(Hrsg\.\): (.{9,173})\. ([A-Z][A-Za-zÀ-žß/ -]{2,36}: [A-Z][A-Za-zÀ-žß -]{2,58})\s*("+_YEAR+r")",h[3]):
        if y==q[4]and pg==key(h[4])and "In:"not in q[2]:
            p["separate_note"]="Hrsg."
            return 45 if "al."in q[1]else 44,dict(x,editor=q[1],container_title=q[2],source=q[2],publisher=q[3].strip())
    if q:=re.fullmatch(r"([A-Z][A-Za-zÀ-žß -]{4,45}) Nr\. (\d+) vom (\d{1,2}\. [A-Za-zÀ-žß]{3,13} ("+_YEAR+r"))",h[3]):
        if y==q[4]and not pg and re.fullmatch(r"\d+",h[4]):
            p["citation_date"]=q[3];return 46,dict(x,source=q[1],issue=q[2])

def _books(r,p):
    if any(r.get(k)for k in ("volume","issue","editor","doi","publisher")):return
    text=p["full_text"];a=key(r.get("authors_raw"));y=r.get("year")
    t=key(r.get("title"));s=key(r.get("source"));pg=key(r.get("pages"))
    if not t:return
    if q:=re.fullmatch(r"([가-힣]{2,6})\((" +_YEAR+r")\)\. ([가-힣]{3,12}), ([가-힣0-9.\- ]{3,38}), (<\d{3} ?\d [가-힣 ]{4,49}> 제\d+차 [가-힣 -]{2,16} 토론회) \(("+_YEAR+r")\. (\d{1,2})\. (\d{1,2})\)\.",text):
        if (y==q[2]==q[6]and a==key(q[1]+y+q[3])and t==key(q[4])and not (s or pg)and key(q[5]).startswith(y)):
            p["citation_date"]=". ".join(q.group(6,7,8));p["heading"]=q[1]
            return 55,dict(title=q[3],authors_raw=q[1],authors=[q[1]],source=q[4]+", "+re.sub(r"(?<=\d) (?=\d)","",q[5]))
    if q:=re.fullmatch(r"[〈<]([가-힣 0-9]{2,56})[〉>], ([가-힣]{2,5}(?:·[가-힣]{2,5}){1,5}) (감독), ([가-힣]{2,8}: [가-힣A-Za-z ]{2,43}), ("+_YEAR+r")\.",text):
        if a==key(q[1])and t==key(q[2]+q[3])and s==key(q[4])and q[5]==y and not pg:
            p["heading"]=q[1];p["separate_note"]=q[3]
            return 51,dict(title=q[1],authors_raw=q[2],authors=q[2].split("·"))
    if q:=re.fullmatch(r"\[(\d{1,3})\] ([가-힣 ]{3,46}\([A-Za-z ]{4,76}, [A-Z]{2,8}\) [가-힣]{1,11}보고서), (\(주\)[가-힣]{3,25}), ("+_YEAR+r")\.(\d{2})\.",text):
        if (key(text.split(",")[0])==a and str(r.get("num"))==q[1]and y==q[4]and
            key(q[2]).endswith(t)and not (pg or s)and 1<=int(q[5])<=12):
            p["citation_date"]=q[4]+"."+q[5];p["heading"]=q[1]+q[2];p["group_byline"]=True
            return 50,dict(title=q[2],authors_raw=q[3],authors=[q[3]],source=q[3])
    if q:=re.fullmatch(r"\[(\d{1,3})\] ((?:Ministry|Department|Bureau) of [A-Z][A-Za-z ]{1,25}, [A-Z][A-Za-z ]{2,26} and [A-Z][A-Za-z ]{3,30}), (("+_YEAR+r") [A-Z][A-Za-z ]{6,65} (?:White Paper|Report)), ("+_YEAR+r")\.",text):
        if (q[1]==str(r.get("num"))and key(q[2])==a+t and y==q[4]==q[5]and s==key(q[3])and not pg):
            p["heading"]=q[1]+q[2];p["group_byline"]=True
            return 60,dict(title=q[3],source=q[2],authors=[q[2]],authors_raw=q[2])
    if q:=re.fullmatch(r"\[(\d{1,3})\] ([A-Z][A-Za-z ]{3,60} (?:Forum|Council|Agency|Institute)), ([A-Z][A-Za-z ]{3,45}, [A-Z][A-Za-z ]{9,101}), ("+_YEAR+r")\.",text):
        if (q[1]==str(r.get("num"))and key(q[2])==a and y==q[4]and t+s==key(q[3])and s and not pg and
                " and "in q[3].split(", ")[1]and not re.search(r"\b(?:Press|Publishing|Ed|Ltd|Journal|University|Proceedings)\b",q[3])):
            p["heading"]=q[1]+q[2];p["group_byline"]=True
            return 61,dict(title=q[3],source=q[2],authors=[q[2]],authors_raw=q[2])
    b=lines._body(r,p)
    if not b:return
    if pg:
        if q:=re.fullmatch(r"([A-Z][A-Za-z ]{3,44} (\d+-\d+) [A-Za-z :\-]{6,121}, [A-Z][a-z]+, and [A-Za-z ]{9,126})\. ([A-Z][a-zA-Z ]+ & [A-Z][a-zA-Z]+)\.",b):
            if t==key(q[1].split(",")[0])and s==key(q[1].split(",")[1])and key(q[2])==pg:
                p["range_inside_book"]=q[2]
                return 56,lines._mono(q[1],q[3])
        return
    if q:=re.fullmatch(r"([A-Z][A-Za-z -]{4,69}, for [A-Za-z ]{4,43})\. ([A-Z][A-Za-z ]{12,80})\. ([A-Z]{2,6} [A-Za-z ]+ Library)\. ([A-Z][a-zA-Z ]{2,25}: [A-Z]{2,7})\.",b):
        if key(q[1]+q[2]+q[3]+q[4])==t+s and t==key(q[1].split(",")[0]):
            p["publication_place"]=q[4];return 57,dict(title=q[1],source=q[2]+". "+q[3],publisher=q[3])
    if q:=re.fullmatch(r"([가-힣 ]{3,43}: [가-힣 ]{2,33}, [가-힣 ]{2,21}, [가-힣 ]{3,18}), ([가-힣. ]{5,62}(?:토론회|세미나|학술대회)), ([가-힣]{2,5}: [가-힣]{3,30})\.",b):
        if key(q[1].split(",")[0])==t and key(q[1].split(",")[1])==s:
            return 54,dict(title=q[1],source=q[2],publisher=q[3])
    if q:=re.fullmatch(r"([가-힣 ]{3,35}-[가-힣 ]{5,41}, [가-힣 ]{4,67}), ([가-힣]{3,15})\.",b):
        if key(q[1])==t+s and s and len(r.get("authors")or[])==2 and all(key(k)in t for k in r["authors"]):
            return 53,lines._mono(q[1],q[2])
    if q:=re.fullmatch(r"(<[가-힣 ]{6,68}>) \(([가-힣, ]{14,218}) 공동위탁연구\)\. ([가-힣]{2,8}): ([가-힣, ]{14,218})\.",b):
        places=[k.replace(" ","")for k in q[4].split(", ")]
        if (key(q[2])==key(q[4])and 2<=len(places)<=14 and all(2<=len(k)<=21 for k in places)
                and t==key(q[1]+places[0])and s==key(places[1])):
            p["separate_note"]=q[2]+" 공동위탁연구"
            return 48,lines._mono(q[1][1:-1],q[3]+": "+", ".join(places))
    if q:=re.fullmatch(r"((?:\([가-힣 ]{2,23}\))?[가-힣 ]{3,74}\[[A-Z][a-zA-Z,: -]{9,160}\])\. \(([가-힣 ,]{2,56} (?:공역|역)\))\. ([가-힣 ]{2,8}: [가-힣 ]{2,32})\. \((원 ?본발간일 \d{4}년)\)\.",b):
        if key(q[1]+q[2]).startswith(t+s)and t==key(q[1].split(",")[0])and s:
            p["translator_statement"]=q[2][:-1];p["original_edition_note"]=q[4]
            return 52,lines._mono(q[1],q[3])
    if q:=re.fullmatch(r"([A-Z][a-zA-Z -]{3,74}, [a-z][a-z ]{2,29}, and [a-z][a-z -]{4,54})\.",b):
        if (key(q[1].split(",")[0])==t and key(q[1].split(",")[1])==s and
                not r.get("num")and len(p["rows"])==1 and p.get("new_publication")):
            p["old_source_is_title"]=r["source"]
            return 58,dict(title=q[1])
    if q:=re.fullmatch(r"([A-Z][a-zA-Z’ -]{14,176}, [A-Z][a-zA-Z ]{2,38}, _[A-Z][a-zA-Z]+_[A-Z][a-zA-Z]+_ [A-Z][a-zA-Z ]{3,26})",b):
        if (key(q[1].split(",")[0])==t and key(q[1].split(",")[1])==s and r.get("num")and p.get("next_ordinal")):
            p["old_source_is_title"]=r["source"];return 59,dict(title=q[1])


def _fragment(r,p):
    if any(r.get(k)for k in ("num","volume","doi","pages","issue")):return
    t=key(r.get("title"));s=key(r.get("source"));y=r.get("year")
    if p.get("underlined_credit"):
        q=re.fullmatch(r"\(("+_YEAR+r")\)\. <([가-힣 0-9,:-]{9,84})>\. ([가-힣 ]{2,6}): ([가-힣]{2,22})\.",p["full_text"])
        if (q and q[1]==y and key(q[2]).startswith(t+s)and s and q[2].count(",")>=1 and
                key(q[2].split(",")[0])==t and key(q[3]+q[4])in key(r["raw"])):
            return 49,lines._mono(q[2],q[3].replace(" ","")+": "+q[4])
    b=lines._body(r,p)
    if not b or not (t and s and r["style"]=="numbered"):return
    if q:=re.fullmatch(r"([A-Z][a-zA-Z -]{12,113}, [a-z][a-z -]{3,48})\.",b):
        if (key(q[1])==t+s and t==key(q[1].split(",")[0])and
                re.fullmatch(r"[A-Z]{2,8} (?:Group|Inc|Corp)",r["authors_raw"])):
            return 62,dict(title=q[1])

def _continuing(f,items,i,p,x):
    # A second OCR slot begins at an indented line with a printed source,
    # then several fragments at the same baseline and a wrapped URL.
    # Retain both original slots. This is not a second newspaper headline.
    r=items[i];n=p["page"];c=p["column"];band=p["rows"]
    if i+1>=len(items)or len(band)!=1:return
    r2=items[i+1];u=band[0];s=u["size"];left=u["box"][0]
    if (r2.get("page")!=n or r2.get("uid")!=r["uid"]or r2.get("manual")or r2.get("source_review")
        or r2.get("printed_structure")or r2.get("layout")!="url"or not r2.get("title")):return
    full=key(r["raw"]+r2["raw"])
    pos=f.locate(n,full)
    if not pos or pos[:2]!=(c,p["at"])or pos[3]or pos[4]or not 2<=pos[2]-p["at"]<=14:return
    more=f.column(n,c)[0][p["at"]+1:pos[2]+1];rows=band+more
    if not 1.05*s<more[0]["box"][0]-left<6.5*s:return
    for before,after in zip(rows,more):
        if not (abs(after["size"]-s)<.5 and after["box"][0]>left+.95*s and
                 (.75*s<after["baseline"]-before["baseline"]<1.95*s or
                  abs(after["baseline"]-before["baseline"])<.2*s and after["box"][0]>before["box"][2])):return
    votes=f.ocr(n,full)
    if sum(bool(v)and v[0]==r.get("uid")for v in votes.values())<2:return
    value,notes=lines._joined(f,n,rows)
    if key(value)!=full:return
    q=re.fullmatch(r"([A-Z]{2,8})\. Retrieved ([A-Z][a-z]+ \d{1,2}, ("+_YEAR+r")), from (https?://[\w./&=%?-]+)",value.split(x["title"]+". ")[-1])
    if (not q or not r["authors_raw"].startswith(q[1]+" ")or q[3]!=r2.get("year")or
            not key(r2["title"]).endswith(key(q[4]))):return
    p.update(ocr=votes,full_text=value,rows=rows,access_locator=q[4],access_date=q[2],
        other_work_index=i+1,line_folds=notes,second_part=r2["raw"])
    x["source"]=q[1]
    return x

def _parse(r,p):
    if r.get("num")and not str(r["num"]).isdigit():return
    for fn in (_fragment,_special,_source_first,_books,_journal):
        saved=dict(p);value=fn(r,saved)
        if value:
            p.update(saved)
            return value

def _verify(items,i,p,k,x):
    r=items[i];u=key(p["full_text"]);fresh=dict(r,**x)
    if not (fresh.get("title")and len(key(fresh["title"]))>=2):return
    if not fresh.get("authors_raw")and not p.get("leader_in_print")and not (p.get("unsigned_publication")and not fresh.get("authors")
        and fresh.get("source")and fresh.get("year")and fresh.get("issue")and
        not any(name in x for name in ("authors","authors_raw"))):return
    if len(key(r["raw"]))<15 and not (p.get("three_readings")and p.get("dated_neighbors")and
            len(p.get("ocr",{}))>=3 and p.get("citation_date")and key(p.get("heading"))==key(fresh["title"])
            and key(fresh["title"]+p["citation_date"])==u):return
    if u!=key(r["raw"])and not p.get("second_part"):return
    for name in closing._FIELDS:
        val=fresh.get(name)
        if not val:continue
        if name=="authors_raw"and (p.get("underlined_credit")or p.get("leader_in_print")or p.get("ditto_byline")):continue
        if not key(val)or key(val)not in u:return
    if "authors"in x:
        if any(not key(v)or key(v)not in key(fresh["authors_raw"])for v in x["authors"]):return
    if r.get("num")!=fresh.get("num"):return
    if r.get("year")!=fresh.get("year"):
        if not (p.get("repeated_dates")==[r.get("year"),fresh.get("year")]and r.get("year")in u and
            fresh.get("year")in u and re.fullmatch(_YEAR,fresh["year"])) :return
    for name in ("volume","issue","pages","doi"):
        if not r.get(name)or key(r.get(name))==key(fresh.get(name)):continue
        if name=="pages"and (p.get("range_inside_issue")or p.get("range_inside_book")):continue
        if name=="pages"and p.get("issn_not_pages")==r.get("pages")and re.search(
                re.escape(fresh["pages"])+r"\. ISSN *: *"+re.escape(r["pages"])+r"\.?$",p["full_text"]):continue
        if name=="issue"and p.get("issue_was_collection")==[r.get("issue"),fresh["issue"]]and fresh.get("volume")==r.get("issue"):continue
        if name=="doi"and p.get("wrapped_doi")and x["doi"].startswith(r["doi"]):continue
        return
    if any(not v or v!=v.strip()or re.search(r"[\ufffe\ufffd]",v) for v in x.values()if isinstance(v,str)):return
    if "title"in x:
        quoted=x["title"]
        if p.get("unpaired_marker")=='"'and quoted.count('"')==1 and quoted in p["full_text"]:
            quoted=quoted.replace('"',"")
        if (p.get("low_high_quote")and quoted in p["full_text"]and quoted.endswith(p["low_high_quote"])and
            re.fullmatch(r"„[^„“”]+”",p["low_high_quote"])):quoted=quoted.replace("„","“")
        if not lines._safe_quotes(quoted)or quoted.count("[")!=quoted.count("]"):return
    if x.get("source")and not lines._safe_quotes(x["source"]):return
    if x.get("title")and (key(x["title"])in ("pp","page","no","vol")or "://"in x['title']):return
    # One physical record may have two style analyses. The analysis that
    # already contains the intact title has priority, including when only
    # its publication field needs repair.
    sig=key(fresh["title"])
    for j,other in enumerate(items):
        if j==i or other.get("year")!=r["year"]:continue
        old=key(other.get("title"))
        if not old or sig!=old:continue
        if ("title"in x and key(r.get("title"))!=sig)or key(other.get("source"))==key(fresh.get("source")):
            p["complete_on_record"]=True;p["other_work_index"]=j
            break
    return {k:v for k,v in x.items()if v and r.get(k)!=v and
                (k not in ("volume","issue","pages")or key(r.get(k))!=key(v))}

def _read(f,items):
    answer={}
    for i,r in enumerate(items):
        if not _candidate(r):continue
        if r.get("num")and not str(r["num"]).isdecimal():continue
        # Avoid spending a physical pass on an ordinary, closed source.
        if (r.get("volume")and r.get("pages")and r.get("source")and r.get("grammar")!="italic"and
            not re.search(r'[A-Z]“[a-z]|[“"][^“”"]+[“"]|[“”"\n]|</|https?://',r["raw"])):continue
        if not (proof:=_physical(f,r)):continue
        if not (result:=_parse(r,proof)):continue
        k,x=result
        if k==62 and not _continuing(f,items,i,proof,x):continue
        if not (delta:=_verify(items,i,proof,k,x)):continue
        proof.update(expected=x,comparison="printed_borders_before_punctuation")
        answer[i]=NAMES[k],delta,proof
    return answer

def route(f,items):
    if not getattr(f,"read_units",None):return {}
    if not hasattr(f,"intact_boundaries"):f.intact_boundaries={}
    sig=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
        tuple(repr(r.get(k))for k in closing._FIELDS+("authors","layout","grammar")),
        bool(r.get("manual")),bool(r.get("source_review")),bool(r.get("printed_structure")),
        (r.get("confidence")or{}).get("source"))for r in items)
    if sig not in f.intact_boundaries:f.intact_boundaries[sig]=_read(f,items)
    return f.intact_boundaries[sig]

