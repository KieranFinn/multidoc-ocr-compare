"""Resolve journal / article reversals from the order of type runs.

The range of each work is pinned by the original row and two OCR witnesses.
For the second reading the repeated italic token must close the same
sentence as the right-hand journal, with a complete locator or status.
"""
import re
from printed.reference_pages import key,plain
from printed import reference_intact_titles as intact
from printed import reference_line_runs as lines
from printed import reference_intact_media as printed
from printed.reference_closing import _FIELDS

_YEAR=lines._YEAR
_RANGE=lines._RANGE
NAMES=(
    "serial_vol_no_pages","serial_italic_volume","serial_italic_issue",
    "serial_pages_without_volume","serial_number_after_issue",
    "serial_final_volume","serial_issued_without_pages","serial_advance_status",
    "serial_first_doi","serial_issn_label","serial_electronic_pages",
    "serial_named_issue","serial_number_in_parentheses","serial_supplement",
    "serial_parenthetical_range","serial_issue_after_colon","serial_unnamed_identifier",
    "serial_issue_without_volume","serial_year_as_imprint","serial_single_kanji_run",
    "serial_preposed_volume","serial_early_view","serial_month_in_title",
    "serial_roman_preliminaries","serial_with_corporate_publisher",
    "serial_series_number","serial_article_id_after_age",
)

def _identifier(value):
    q=re.fullmatch(r"(\d{4})-(\d{3}[\dX])",value)
    if not q:return False
    return sum(j*(10 if d=="X"else int(d))for j,d in enumerate("".join(q.groups())[::-1],1))%11==0

def _suffix(value,p,r):
    # Return the last character of the title + venue pair, the locator
    # values, and its grammatical family. Keep nonnumeric printed notes.
    z=value.rstrip(". ")
    if m:=re.search(r"\. (Online First Publication|Advance online publication)$",z):
        p["separate_note"]=m[1];z=z[:m.start()]
    if r.get("doi"):
        v,x=lines._strip_doi(p,r,z)
        if not x or x.get("doi")!=r["doi"]:return
        z=v.rstrip(". ")
        if z.endswith(", 0(0)")and p.get("separate_note"):
            p["preserved_source_note"]="0(0)"
            return z[:-6],{},8
    if re.search(r"https?://|(?i:doi:)",z):return
    if p.get("separate_note")=="Advance online publication":
        return z,{},7
    if q:=re.fullmatch(r"(.+), (ahead-of-print)\s*\(\2\)",z):
        p["separate_note"]=z[len(q[1])+2:]
        return q[1],{},7
    if q:=re.fullmatch(r"(.+?)[, ]+(?i:vol\.?)\s*(\d{1,3})[,\.]?\s+(?i:no\.?)\s*(\d+),\s*(?:pp\.\s*)?("+_RANGE+")",z):
        return q[1],dict(volume=q[2],issue=q[3],pages=lines._loc(q[4])),0
    if q:=re.fullmatch(r"(.+?)[,.] (\d{1,3}): (\d{2,5}), ("+_RANGE+")",z):
        return q[1],dict(volume=q[2],issue=q[3],pages=lines._loc(q[4])),15
    if q:=re.fullmatch(r"(.+?): (Early View), (\d{1,3})\((\d+)\), Article (e\d+)",z):
        p["article_number"]=q[5];p["separate_note"]=q[2]
        return q[1],dict(volume=q[3],issue=q[4]),21
    if q:=re.fullmatch(r"(.+?), \((\d+)\), ("+_RANGE+r")",z):
        return q[1],dict(issue=q[2],pages=lines._loc(q[3])),17
    if q:=re.fullmatch(r"(.+), No\. (\d{1,5})",z):
        return q[1],dict(issue=q[2]),25
    z=re.sub(r"(?<=\d)\s*([-–])\s*(?=\d{1,4}$)",r"\1",z)
    if q:=re.fullmatch(r"(.+?)[,\. ]+(\d{1,4})\s*(?:\(([A-Za-z0-9_ -]{1,18})\))?(?:[:,] (.+))?",z):
        lead,num,issue,loc=q.groups()
        if len(num)==4 and num!=r["year"]and not issue and not loc:return
        x=dict(volume=num)
        if issue:
            if re.fullmatch(r"\d{1,4}",issue):x["issue"]=issue
            elif re.fullmatch(r"\d{5,8}",issue):p["unlabeled_locator"]=issue
            elif re.fullmatch(r"(?:[A-Z][A-Za-z]{3,16}|[Ss]uppl(?:_| )\d{1,2}|Pt \d{1,2}-\d{1,2}|\d{1,2}-\d{1,2})",issue):
                x["issue"]=issue
            else:return
        if not loc:return lead,x,6 if issue else 5
        if re.fullmatch(_RANGE,loc):
            x["pages"]=lines._loc(loc)
            if not issue:return lead,x,1
            if issue==r.get("pages")or issue=="Pt "+str(r.get("pages")):
                if "-"not in issue:return
                p["range_inside_issue"]=issue
                return lead,x,14
            return lead,x,(12 if issue.isdigit()and len(issue)>4 else
                           13 if issue.lower().startswith(("suppl","pt "))else
                           11 if issue.isalpha()else 2)
        if not issue:return
        if re.fullmatch(r"\d{1,5}",loc):
            p["unlabeled_locator"]=loc
            if r["year"]==num:
                p["annual_volume"]=num;p["separate_note"]=num+"("+issue+")"
                return lead,{},18
            return lead,x,4
        if re.fullmatch(r"e\d+-e\d+",loc)and r.get("doi"):
            x["pages"]=loc;return lead,x,10
        if re.fullmatch(r"[A-Z]{2}\d{5,9}",loc):
            p["article_number"]=loc;return lead,x,26
        if m:=re.fullmatch(r"([ivx]+, [ivx]+-[ivx]+), ("+_RANGE+r")",loc):
            p["separate_note"]=m[1];x["pages"]=lines._loc(m[2]);return lead,x,23
    if q:=re.fullmatch(r"(.+?)[,\.] (?:pp\.\s*)?("+_RANGE+")",z):
        page=lines._loc(q[2])
        if _identifier(page):
            p["unlabeled_locator"]=q[2]
            if r.get("pages"):p["unverified_prior_locator"]={"pages":r["pages"]}
            return q[1],{},9
        if q[1].endswith(" Press")and "pp."in z:return q[1],dict(pages=page),24
        return q[1],dict(pages=page),3
    if q:=re.fullmatch(r"(.+) (\d{12,21})",z):
        p["unlabeled_locator"]=q[2];return q[1],{},16
    if q:=re.fullmatch(r"(.+) (\d{1,2}월 \d{1,2}일)",z):
        p['citation_date']=q[2];return q[1],{},22


def _journal(r,p):
    if r.get("grammar")!="italic"or not all(r.get(k)for k in ("title","source","authors_raw","year")):return
    u=key(r["title"]);s=key(r["source"])
    if len(u)<4 or len(u)>154 or s.startswith(u)or s.count(u)!=1:return
    b=lines._body(r,p)
    if not b or len(b)>538 or not key(b).startswith(s):return
    packet=_suffix(b,p,r)
    if not packet:return
    main,x,k=packet
    if not (5<=len(main)<449 and s.startswith(key(main))):return
    if ("pages"in x and r.get("pages")and not p.get("range_inside_issue")and
            key(x["pages"])!=key(r["pages"])):return
    if k==26 and r.get("pages")and re.fullmatch(r"\d\d?-\d\d?",r["pages"])and re.search(r"\baged "+re.escape(r["pages"]).replace(r"\-","[-–]")+r"\. ",main):
        p["range_inside_book"]=r["pages"];p["unverified_prior_locator"]=dict(pages=r["pages"])
    if (r.get("pages")and "pages"not in x and not p.get("range_inside_book")and k!=9)or (r.get("volume")and r["volume"]!=x.get("volume")):return
    if r.get("issue")and x.get("issue")!=r["issue"]:return
    options=[]
    for m in re.finditer(r"[,\.] |(?<=[?!]) ",main):
        title,source=main[:m.start()],main[m.end():]
        if not 4<=len(source)<=149 or len(key(title))<6 or not key(source):continue
        if k==3 and (h:=re.fullmatch(r"(\d{1,3}) ([A-Z][A-Za-z ]{4,83} Journal (?:of|for) [A-Za-z ]{4,91})",source))and key(source)==u:
            k=20;x["volume"]=h[1];p["volume_label"]=h[1];source=h[2]
        if (not re.match(r"^[A-ZÀ-Ž一-龥가-힣]",source)or re.search(r"\b(?:[Ee]d[s]?|Vol|pp|[Nn]o)\.|: |\. ",source)
            and not (k==21 or re.match(r"^[A-Z]{2,10}: [A-Z]",source))):continue
        su=key(source)
        old=u in (su,su+key(x.get("volume")),su+key(x.get("volume"))+key(x.get("issue")))
        if not old:
            old=(k==20 and u==x["volume"]+su or k==3 and u==su+key(x.get("pages"))or
                 k==7 and p.get("separate_note","").startswith("ahead")and u==su+"aheadofprint"or
                 k==8 and u==su+"0"or
                 k==21 and u==su+"earlyview"+key(x["volume"])+key(x["issue"])or
                 k==10 and ":"in source and u==key(source.split(":",1)[1])+x["volume"]or
                 k==2 and (q:=re.fullmatch(r"[A-Z][A-Za-z-]{6,32} \(([A-Za-z ]{12,71})\)",source))and key(q[1])==u)
        if not old:continue
        if not re.fullmatch(r"[a-zA-ZÀ-ž가-힣一-龥0-9 &,'’():\-]+",source):continue
        if re.search(r"[,;]\s*(?:\d{1,3}[,:(]|[A-Z]\.)|\b[Ii]n:?\s+[A-ZÀ-Ž][a-z]+, [A-Z]\.|(?:^|\. )(?:In|Eds?)[: ]|(?:\bed\.|\bPress[.,]|https?://|\.\s*\(\d{4}\))",title):continue
        if any(c in title for c in "<>[]")or re.search(r" [A-Z]\.[,(]|[.?!] [A-Z][a-z]+ [A-Z]\.",title):continue
        if re.search(r"\b(?:\d{1,3}, )?\d{1,4}\s*[-–]\s*\d{1,4}",title)and not p.get("range_inside_book")and not re.search(_YEAR+r"\s*[-–]\s*"+_YEAR,title):continue
        if re.search(r"[\u3040-\u30ff]",title)and re.fullmatch("[一-龥]{6,32}",source):
            title=title.replace(" ","");k=19
        if k==24:x["publisher"]=source
        options.append((title,source))
    if len(options)!=1:return
    title,source=options[0]
    if key(title)in key(source)or key(source)in key(title)or re.search(r"\b(vs|[A-Z])\.$",title):return
    if not (lines._safe_quotes(title)and lines._safe_quotes(source)):return
    p["contrasting_type"]=dict(italic=r["title"],venue=source,terminus=b[len(main):])
    return k,dict(x,title=title,source=source)


NAMES+=(
    "serial_repeated_conference_with_edition","serial_repeated_conference_with_ordinal",
    "serial_two_forms_of_credit","serial_numbered_journal_month",
    "serial_open_page_in_law_review","serial_open_page_after_quoted_term",
    "serial_open_page_after_court_references",
)
def _other_style(r,p):
    y=r.get("year");u=p["full_text"];t=key(r.get("title"));a=key(r.get("authors_raw"));s=key(r.get("source"))
    pg=key(r.get("pages"))
    if not(t and a and y)or r.get("volume")or r.get("issue")or r.get("doi"):return
    if r.get("grammar")=="italic"and r.get("style")=="authoryear"and pg:
        b=lines._body(r,p)
        if not b:return
        if q:=re.fullmatch(r"([A-Z][A-Za-z0-9 \-]{8,144}), (([A-Z][A-Za-z ]{11,77}?) ([A-Z][A-Za-z ]{11,77})), (("+_YEAR+r")\. [A-Z]{2,13} \6\. \d{1,2}(?:st|nd|th) [A-Z]{2,12} International Workshop on), ("+_RANGE+r")\.",b):
            if key(q[3])==key(q[4])and q[6]==y and key(q[2]+y)==t and key(q[1]+q[2])==s and key(q[7])==pg:
                p["same_journal_print"]=q[2]
                return 27,dict(title=q[1],source=q[2]+", "+q[5])
        if q:=re.fullmatch(r"([A-Z][A-Za-z0-9 \-]{8,144}), (("+_YEAR+r" \d{1,2}(?:st|nd|th) International Conference on) ([A-Z][A-Za-z ]{13,95} \([A-Za-z-]{3,26}\)) \4), \3, ("+_RANGE+r")\.",b):
            if q[3].startswith(y)and key(q[2])==t and key(q[1]+q[2])==s and key(q[5])==pg:
                p["same_journal_print"]=q[2]
                return 28,dict(title=q[1],source=q[2]+", "+q[3])
        if q:=re.fullmatch(r"(([A-Z][a-zA-Z']{2,28}), (?:[A-Z]\. ){1,2},?& ([A-Z][a-zA-Z']{2,28})[.,] [A-Z]\.) \(("+_YEAR+r")\)\. ([A-Z][A-Za-z -]{14,151})\. ([A-Z][A-Za-z ]{9,91}), ("+_RANGE+r")\.",b.replace("., & ", ". & ")):
            if (key(q[2]+q[3])==a and q[4]==y and q[6] and t==key(q[6])and pg==key(q[7])and
                   key(q[5]+q[6]+q[7])==s and re.match(r"[A-Z][a-zA-Z']+ & [A-Z][a-zA-Z']+[,]? "+y,u)):
                original=b[:b.index(" ("+y+")")]
                p["separate_note"]=u[:u.index(b)].rstrip()
                return 29,dict(authors_raw=original,authors=original.split(", & "),title=q[5],source=q[6])
        return
    if r.get("style")=="bracketed"and r.get("num")and not pg:
        if q:=re.fullmatch(r"\[(\d{1,3})\] ([A-Z][A-Za-z -]{3,38}: [A-Z][A-Za-z -]{6,98}), ([A-Z][A-Za-z ]+ Journal of [A-Za-z ]{3,52}), (January|February|March|April|May|June|July|August|September|October|November|December) ("+_YEAR+r")",u):
            if str(r["num"])==q[1]and a==key(q[2])and t==key(q[3])and s==key(q[4])and y==q[5]:
                p["unverified_byline"]=r["authors_raw"];p["citation_date"]=q[4]+" "+y
                return 30,dict(title=q[2],source=q[3])
    if not (r.get("style")=="authoryear"and not s and not pg and re.fullmatch(r"\d+ff",t)):return
    q=re.fullmatch(r"([A-ZÀ-Ž][a-zA-ZÀ-žß\-]{2,31}), (.{7,197}), ([A-Z][A-Za-z]{1,6}) ("+_YEAR+r"), (\d{1,5} ff\.)",u)
    if not q or y!=q[4]or key(q[5])!=t:return
    name,title,journal=q[1],q[2],q[3]
    if m:=re.fullmatch(r"([A-Z][A-Za-zÀ-žß -]{17,123} - [A-Z]{2,7} [A-Z]{2,6}) "+_YEAR+r", \d+ und [A-Z]{2,6} "+_YEAR+r", \d+",title):
        if a!=key(name+m[1]):return
        k=33
    elif a==key(name+title+journal):
        if re.fullmatch(r"[A-Z][A-Za-zÀ-žß –\-:()§\d]{6,138}\??",title):k=31
        elif re.fullmatch(r"[A-Z][A-Za-zÀ-žß –\-]{12,157} „[A-Z][A-Za-zÀ-žß ]{3,42}”",title):
            p["low_high_quote"]=title[title.index("„"):];k=32
        else:return
    else:return
    p["heading"]=name;p["unresolved_printed_page_range"]=p["separate_note"]=q[5]
    return k,dict(authors_raw=name,authors=[name],title=title,source=journal)


NAMES+=("serial_in_press_before_index_links","serial_numeral_in_title_before_index",
        "serial_online_journal_code","serial_issn_after_pages","serial_issn_after_volume",
        "serial_thesis_doi_suffix","serial_disjoint_last_page")
def _technical(r,p):
    y=r.get("year");u=p["full_text"];t=key(r.get("title"));a=key(r.get("authors_raw"));s=key(r.get("source"))
    pg=key(r.get("pages"))
    if not(a and y)or r.get("volume")or r.get("issue"):return
    if r.get("num")and r["style"]=="numbered"and not(pg or s or r.get("doi")):
        name=r"[A-Z][a-zA-Z-]{1,30}(?: [A-Z][a-z]{1,16})? [A-Z]{1,4}"
        m=re.fullmatch(r"(\d+)\. ("+name+r"(?:, "+name+r"){2,7}(, et al)?)\. (.+)",u)
        if not m or str(r.get("num"))!=m[1]or not re.search(r"(?:\bPUBMED|CROSSREF)\s*$",r.get("title")or""):return
        label=m[2]+("."if m[3]else"")
        p["heading"]=m[1]+". "+label
        x=dict(authors_raw=label,authors=m[2].removesuffix(", et al").split(", "))
        if m[3]:x["et_al"]=True
        elif r.get("et_al"):return
        if q:=re.fullmatch(r"([A-Z][A-Za-z0-9 ’':\-]{15,185})\. ([A-Z][A-Za-z ]{4,63}), in press ("+_YEAR+r")\.",m[4]):
            if (r["title"].strip()=="PUBMED | CROSSREF"and a==key(label+q[1]+q[2]+"in press")and y==q[3]):
                p["separate_note"]="in press"
                return 34,dict(x,title=q[1],source=q[2])
        if q:=re.fullmatch(r"([A-Z][A-Za-z ]{4,53} \(\d{1,3}\)[A-Z][A-Za-z /:]{11,175}\?) ([A-Z][A-Za-z ]{4,63}) ("+_YEAR+r")\.(\d{1,3}):("+_RANGE+r")\.",m[4]):
            if y==q[3]and a==key(label+q[1]+q[2])and t==key(q[4]+q[5]):
                return 35,dict(x,title=q[1],source=q[2],volume=q[4],pages=lines._loc(q[5]))
        return
    if not t or r.get("num")or r["style"]!="authoryear":return
    if r.get("doi"):
        if q:=re.fullmatch(r"([A-Z][a-zA-Z]+ [A-Z][a-zA-Z]+)\. ([A-Z][A-Za-z ]{7,108}), ((?:MA|PhD) thesis)\. doi:(10\.\d{4,7}/[a-z0-9.]+)\. ("+_YEAR+r")\.(\d{3,8})\.",u):
            if (not s and not pg and a==key(q[1]+q[2])and t==key(q[3]+"doi"+q[4])and y==q[5]and
                r.get("doi")==q[4]+"."+y+"."+q[6]):
                p["unverified_prior_locator"]=dict(year=y);p["preserved_source_note"]="date appears only in DOI";p["heading"]=q[1]
                return 39,dict(printed._credit(q[1]),title=q[2],source=q[3])
        return
    if "[J]"not in u:return
    if s and not pg:
        b=lines._body(r,p)
        if b and (q:=re.fullmatch(r"“([A-Z][A-Za-z :]+ \[J\]\.)” ([A-Z][A-Za-z ]{3,41}) \((\d+)\), ("+_RANGE+r"; \d+)\.",b)):
            if t==key(q[1])and s==key(q[2]+q[3]+q[4]):
                return 40,dict(source=q[2],issue=q[3],pages=q[4])
        surname=r"[A-Z][A-Z-]{1,29} [A-Z](?: [A-Z])?"
        if q:=re.fullmatch(r"("+surname+r", "+surname+r")\. ([A-Z][A-Za-z ,:.\d\-]{8,123})\[J\]\. ("+_YEAR+r"), (\d+)\((\d+)\)\. ISSN: (\d{4}-\d{3}[\dX]), ("+printed._URL+r")",u):
            if (a==key(q[1]+q[2]+"J")and t==key(q[4]+q[5]+"ISSN"+q[6])and s==key(q[7])and
                    y==q[3]and _identifier(q[6])and printed._url(r,p,q[7])):
                p["separate_note"]="[J] ISSN: "+q[6];p["heading"]=q[1]
                return 36,dict(authors=q[1].split(", "),authors_raw=q[1],title=q[2],volume=q[4],issue=q[5])
    elif not s and pg:
        if q:=re.fullmatch(r"([A-Z][a-z]+ [A-Z]\.[A-Z][a-z]+), ([A-Z][A-Za-z ]{7,119})\[J\]\.([A-Z][A-Za-z& ]{4,47}), ("+_YEAR+r"),(\d+):(\d+-\d+)\. ISSN *: *(\d{4}-\d{3}[\dX])\.",u):
            if (a==key(q[1]+q[2]+"J"+q[3])and y==q[4]and key(q[5]+q[6]+"ISSN"+q[7])==t and
                r.get("pages")==q[7]and _identifier(q[7])):
                p["separate_note"]="[J] ISSN: "+q[7];p["issn_not_pages"]=q[7];p["unlabeled_locator"]=q[5];p["heading"]=q[1]
                return 37,dict(printed._credit(q[1]),title=q[2],source=q[3],pages=q[6])
        if q:=re.fullmatch(r"([A-Z][a-z]+ [A-Z][a-z]+)\. ([A-Z][A-Za-z ]{7,136}) \[J\]\. ([A-Z][A-Za-z ]{6,68}), ("+_YEAR+r"), (\d+)\((\d+)\): (\d+-\d+)\. ISSN: *(\d{4}-\d{3}[\dX])\.",u):
            if (a==key(q[1]+q[2]+"J"+q[3])and y==q[4]and key(q[5]+q[6]+q[7]+"ISSN"+q[8])==t and
                r.get("pages")==q[7]and _identifier(q[8])):
                p["separate_note"]="[J] ISSN: "+q[8];p["heading"]=q[1]
                return 38,dict(printed._credit(q[1]),title=q[2],source=q[3],volume=q[5],issue=q[6])


NAMES+=("serial_invisible_subscript","serial_nested_subscript",
    "serial_assembly_in_source","serial_journal_in_corner_quotes",
    "serial_conference_after_date","serial_association_after_session",
    "serial_name_after_mixed_marks","serial_unreadable_five_digit_date",
    "serial_coauthor_in_title","serial_coauthor_before_url","serial_ordinal_before_two_names",
    "serial_quoted_clause_before_article","serial_conference_month","serial_seminar_full_date")
def _cjk(r,p):
    u=p["full_text"]
    if r.get("doi")or not re.search("[가-힣]",u):return
    a=key(r.get("authors_raw"));y=r.get("year");t=key(r.get("title"));s=key(r.get("source"));pg=key(r.get("pages"))
    vol=r.get("volume");iss=r.get("issue");num=str(r.get("num")or"")
    if not a:return
    if not (t or s or y or vol or iss or num)and a==key(u):
        if q:=re.fullmatch(r"([가-힣]{2,4}, [가-힣]{2,4})\((\d{5})\. ([가-힣 ,]{11,78})\. ([가-힣]{3,25}), (\d{1,3})\((\d{1,3})\), ("+_RANGE+r")\.",u):
            if pg and pg==key(q[7]):
                p["heading"]=q[1];p["separate_note"]="("+q[2]+"."
                p["preserved_source_note"]="printed five-digit date"
                return 48,dict(authors_raw=q[1],authors=q[1].split(", "),title=q[3],source=q[4],volume=q[5],issue=q[6])
        return
    if not y:return
    if not (vol or iss or num or pg)and t and s:
        if q:=re.fullmatch(r"([가-힣]{2,4}(?:, [가-힣]{2,4})+) \(("+_YEAR+r")\. (\d\d\. \d\d)\)\. ([가-힣 ]+, [가-힣 ]+, [가-힣 ]{7,82})\. (\2년 [가-힣 ]{6,35}자료집), (\d{1,4})-\6\. (온라인)",u):
            if (a==key(q[1])and y==q[2]and t==key(q[3]+q[4].split(",")[0])and s==key(q[4].split(",")[1])):
                p["citation_date"]=q[2]+". "+q[3];p["separate_note"]=q[7]
                return 45,dict(title=q[4],source=q[5],pages=q[6]+"-"+q[6])
    if not (s or vol or iss)and pg and t:
        q=re.fullmatch(r"(?:(\d{1,3})\. )?([가-힣]{2,4}(?:, [가-힣]{2,4}){1,6})\(("+_YEAR+r")\)\.? ([가-힣一-龥A-Za-z0-9 “”,:()\-]{5,145})\. ([가-힣]{4,36}|[A-Z][A-Za-z ]{7,78}),? (\d{1,3})\((\d{1,3})\)[:,] ("+_RANGE+r")\.(?: ("+printed._URL+r"))?",u)
        if q and y==q[3]and pg==key(q[8])and (q[1]or"")==num:
            names=q[2].split(", ")
            if (a in (key(num+names[0]),key(names[0]))and t==key(names[1])and
                (not q[9]or printed._url(r,p,q[9]))):
                p["heading"]=num+q[2]
                return (51 if num else 50 if q[9]else 49),dict(authors=names,authors_raw=q[2],
                         title=q[4],source=q[5],volume=q[6],issue=q[7])
    b=lines._body(r,p)
    if not b:return
    if r.get("title")=="<sub>"and not pg and not num:
        if q:=re.fullmatch(r"「([가-힣 ]{4,49}(?:- 「[가-힣 ]{3,34}」 [가-힣 ]{4,49}-)?)」, ([가-힣 ]{3,37}) *, (?:제(\d+)권, 제(\d+)호, )?pp\.("+_RANGE+r")\.",b):
            if s==key(q[1])and q[3]==vol and q[4]==iss and q[1].count("「")==q[1].count("」"):
                return (42 if "「"in q[1]else 41),dict(title=q[1],source=q[2].rstrip(),pages=lines._loc(q[5]))
    if vol or iss:return
    if not s and not pg and not num:
        if q:=re.fullmatch(r"([가-힣 ?]{6,113})\. 「([가-힣 ]{3,44}(?:자료집|논문집))」\.",b):
            if t==key(q[2])and r.get("grammar")=="quoted":
                return 43,dict(title=q[1],source=q[2])
        if t:return
        if q:=re.fullmatch(r"([가-힣 ]{7,99})\. ([가-힣 ]{4,44}(?:논문집|연구)) *\(("+_YEAR+r"\.\d{2})\)\.",b):
            if y==q[3][:4]:
                p["citation_date"]=q[3]
                return 53,dict(title=q[1],source=q[2])
        if q:=re.fullmatch(r"([가-힣 :・·]{6,88})\. <([가-힣]{3,24}세미나)\(("+_YEAR+r"\.\d{2}\.\d{2})\.\)>\.",b):
            if y==q[3][:4]:
                p["citation_date"]=q[3]
                return 54,dict(title=q[1],source=q[2])
    if not s:return
    if q:=re.fullmatch(r"([가-힣 :]{6,73}), 『([가-힣]{4,28})』, ("+_RANGE+r")\.",b):
        if pg==key(q[3])and t==key(q[2])and s==key(b):return 44,dict(title=q[1],source=q[2])
    if q:=re.fullmatch(r"「([가-힣 ,]{6,103})」, [『\U000f0854]([가-힣 ]{3,55})[』\U000f0855], ([가-힣]{4,35}), pp\. ("+_RANGE+r")\.",b):
        if pg==key(q[4])and t==key(q[2])and s==t+key(q[3]):
            return 46,dict(title=q[1],source=q[2],publisher=q[3])
    if q:=re.fullmatch(r"“([가-힣0-9 :]{6,113})」, [『\uf000]([가-힣A-Z ]{3,45})[』\uf000], (\d+)\((\d+)\):("+_RANGE+r")\.",b):
        if t==key(q[2])and s==t+q[3]+q[4]+key(q[5])and not pg and num:
            p["outer_brackets"]=["“","」"]
            return 47,dict(title=q[1],source=q[2],volume=q[3],issue=q[4],pages=lines._loc(q[5]))
    if q:=re.fullmatch(r"([가-힣 ]{3,37}“[一-龥가-힣()]{2,22}”[가-힣 ,]{5,62})\. ([가-힣]{4,33}) (\d+)\((\d+)\): ("+_RANGE+r")\.",b):
        if not t and pg==key(q[5])and s==key(b)and num:
            return 52,dict(title=q[1],source=q[2],volume=q[3],issue=q[4])


NAMES+=("serial_meeting_after_comma_in_date","serial_seminar_after_periodical",
        "serial_doubled_marks_and_letter_pages","serial_open_mark_without_partner",
        "serial_year_repeated_inside_volume","serial_year_after_venue",
        "serial_name_before_proceedings","serial_initial_before_french_title")

def _meeting(r,p):
    u=p["full_text"];num=str(r.get("num")or"")
    a=key(r.get("authors_raw"));y=r.get("year");t=key(r.get("title"));s=key(r.get("source"));pg=key(r.get("pages"))
    if not(y and a)or r.get("grammar")!="noquote":return
    if not num and r["style"]=="authoryear"and not (r.get("volume")or r.get("issue")):
        if r.get("doi"):
            q=re.fullmatch(r"(.{6,139}?) \(("+_YEAR+r"), ([A-Z][a-z]+ \d+-\d+)\)\. ([A-Za-z ]{12,136}, [A-Z]{2,9} and [A-Z]{2,9})\. (\2 International Conference on [A-Za-z ]{7,69} \([A-Za-z]{2,14}\)) \(pp\. ("+_RANGE+r")\)\. ([A-Z][A-Za-z -]{2,41}), ([A-Z][a-zA-Z ]{3,29})\. https://doi\.org/(10\.\d{4,8}/\S+)",u)
            if (q and a==key(q[1])and q[2]==y and t==key(q[3]+q[4].split(",")[0])and
                s==key(q[4].split(",")[1]+q[5]+"pp"+q[6]+q[7])and pg==key(q[6])and q[9]==r["doi"]):
                p["citation_date"]=q[2]+", "+q[3];p["publication_place"]=q[7]+", "+q[8]
                return 55,dict(title=q[4],source=q[5])
            return
        if pg:return
        if q:=re.fullmatch(r"([가-힣]{2,4})\(("+_YEAR+r")\)\. ([가-힣 ]{6,95})\. <([A-Z가-힣 ]{3,36})>, (세미나 자료)\((\2\.\d\d\.\d\d)\)\.",u):
            if a==key(q[1]+y+q[3]+q[4])and y==q[2]and t==key(q[5])and not s:
                p["heading"]=q[1];p["separate_note"]=q[5];p["citation_date"]=q[6]
                return 56,dict(printed._credit(q[1]),title=q[3],source=q[4])
        if q:=re.fullmatch(r"([A-ZÀ-Ž][a-zÀ-žß-]+), ([A-Z]\.), ([A-ZÀ-Ž][A-Za-zÀ-žß -]{8,91}), in: ([A-Z][A-Za-zÀ-žß ]{7,71}) n°(\d+), ((?:[A-Z]\.)+[A-Z]), ("+_YEAR+r")\.",u):
            if not t and a==key(q[1])and s==key(q[3])and y==q[7]:
                return 62,dict(printed._credit(q[1]+", "+q[2]),title=q[3],source=q[4],issue=q[5],publisher=q[6])
        return
    if not num or r.get("doi"):return
    if r["style"]=="bracketed":
        if not t and not s and pg and not (r.get("volume")or r.get("issue")):
            q=re.fullmatch(r"\[(\d{1,3})\] ([A-Z ]{4,32}: [A-Z][A-Za-z -]{6,72})\. In (Proceedings of the [A-Za-z ]{5,64}), ("+_YEAR+r"), pp\.\s*("+_RANGE+r"), ("+_YEAR+r")\.",u)
            if q and q[1]==num and a==key(num+q[2]+"In"+q[3])and pg==key(q[5])and y==q[6]:
                p["heading"]=q[1];p["unverified_byline"]=r["authors_raw"];p["separate_note"]=q[4]
                p["repeated_dates"]=[q[4],y]
                return 61,dict(title=q[2],source=q[3]+", "+q[4])
        if not (r.get("volume")and r.get("issue")and t and s):return
        name=r"(?:[A-ZÀ-Ž]\. ?){1,3}[A-ZÀ-Ž][A-Za-zÀ-ž-]{1,29}"
        m=re.fullmatch(r"\[(\d+)\] ("+name+r"(?:, "+name+r"){1,11}, (?:and )?"+name+r"), (.+)",u)
        if not m or m[1]!=num:return
        names=m[2].replace(", and ",", ").split(", ")
        if [key(q)for q in names[:3]]!=[a,t,s]:return
        x=dict(authors_raw=m[2],authors=names);p["heading"]=m[1]+" "+m[2]
        if q:=re.fullmatch(r"‘‘([A-Z][A-Za-z0-9 ,:—\-]{11,184}),’’ ([A-Z][A-Za-z .]{4,54}), vol\. (\d+), no\. (\d+), pp\. ([A-Z]\d+[–-][A-Z]\d+), ([A-Z][a-z]{2}\.) ("+_YEAR+r")\.",m[3]):
            if q[3]==r["volume"]and q[4]==r["issue"]and not pg and y==q[7]:
                p["citation_date"]=q[6]+" "+y;p["outer_brackets"]=["‘‘","’’"]
                return 57,dict(x,title=q[1],source=q[2],pages=lines._loc(q[5]))
        if q:=re.fullmatch(r"“ ([A-Z][a-zA-Z -]{12,194}), ([A-Z][a-zA-Z ]{3,47}), Vol\.(\d+), No\.(\d+), pp\.("+_RANGE+r"), ("+_YEAR+r")\.",m[3]):
            if r["volume"]==q[3]and r["issue"]==q[4]and pg==key(q[5])and y==q[6]:
                p["unpaired_marker"]="“"
                return 58,dict(x,title=q[1],source=q[2])
    if r["style"]=="numbered"and not s and not (r.get("volume")or r.get("issue")):
        if q:=re.fullmatch(r"(\d{1,3})\. ([A-Z][A-Za-z-]+ (?:[A-Z]\. ){0,2}[A-Z]\., [A-Z]\. [A-Z][A-Za-z-]+, and (?:[A-Z]\. ){1,3}[A-Z][A-Za-z-]+)\(("+_YEAR+r")\) ([A-Z][A-Za-z -]{12,172})\. ([A-Z][A-Za-z ]{4,64}) (\d{1,3})\(\3\): ("+_RANGE+r")\.",u):
            names=q[2].replace(", and ",", ").split(", ")
            if q[1]==num and a==key(num+names[0])and t==key(names[1])and y==q[3]and pg==key(q[7]):
                p["heading"]=num+q[2];p["repeat_volume"]=q[3]
                return 59,dict(authors=names,authors_raw=q[2],title=q[4],source=q[5],volume=q[6])
        if q:=re.fullmatch(r"(\d{1,3})\. (.{3,112})\(("+_YEAR+r")\) ([A-Z][A-Za-z :-]{12,162})\. ([A-Z][A-Za-z ]{6,47}) \3\((\d{1,3})\)\.",u):
            if q[1]==num and a==key(q[2])and t==key(q[4]+q[5]+y+q[6])and not pg and y==q[3]:
                p["annual_volume"]=q[3];p["separate_note"]=q[3]+"("+q[6]+")"
                return 60,dict(title=q[4],source=q[5],issue=q[6])


def _word_runs(r,p,x):
    # A PDF ligature that ends a line may be treated as a detached
    # word. Require both an adjacent lowercase continuation and a
    # literal unsplit word from the preserved original record.
    if not x.get("title"):return
    raw=plain(r["raw"]);name=x["title"]
    for left,right in zip(p["rows"],p["rows"][1:]):
        a=re.search(r"[A-Za-z]{3,21}[ﬁﬂﬀﬃﬄ]$",left["text"])
        b=re.match(r"[a-z]{2,21}\b",right["text"])
        if not a or not b:continue
        before=plain(a[0])+" "+b[0];after=before.replace(" ","")
        if name.count(before)==1 and raw.count(after)==1:
            name=name.replace(before,after)
            p.setdefault("line_folds",[]).append(dict(from_lines=before,reading=after,word_printing=left["text"]))
    def attached(m):
        word=m[1]+"-"+m[2]
        if raw.count(word)!=1:return m[0]
        p.setdefault("line_folds",[]).append(dict(from_lines=m[0],reading=word,word_printing=m[0]))
        return word
    x["title"]=re.sub(r"\b([a-z]{2,6})- ([A-Z][a-z]{4,21})\b",attached,name)

def _possible(r):
    if (not r.get("uid")or r.get("style")not in ("numbered","bracketed","authoryear")or
        not isinstance(r.get("page"),int)or not r.get("raw")or len(r["raw"])>1010 or
        not r.get("authors_raw")or r.get("num")and not str(r["num"]).isdecimal()or
        r.get("manual")or r.get("source_review")or r.get("printed_structure")or r.get("container_title")or
        r.get("publisher")and r.get("layout")!="ko_book"or r.get("editor")or r.get("notice_no")or
        (r.get("confidence")or{}).get("source")!="layoutx_region"or
        not all(not isinstance(r.get(k),(dict,list)) for k in _FIELDS)):return
    if r.get("year")and not isinstance(r["year"],str):return
    if r.get("grammar")=="italic":
        return r.get("title")and r.get("source")and r.get("year")
    t=r.get("title")or""
    return (not t or len(key(t))<=6 or r.get("num")and r.get("volume")and r.get("issue") or
            r.get("num")and re.search(r"[가-힣]",r["raw"]) or len(key(t))<=13 and r.get("pages") or "PUBMED"in t or "ISSN"in t or "thesis. doi:"in t or
            bool(re.search(r"\bff\.$|\[J\]|학술|세미나|Journal of|제\d+권|\bInternational Conference on\b|[\d]{4}\(\d+\)\.$",r["raw"])))

def _evaluate(f,items,i):
    r=items[i]
    if not _possible(r):return
    p=intact._physical(f,r,predicate=False,empty_heading=True)
    if not p:return
    for fn in (_journal,_other_style,_technical,_cjk,_meeting):
        proof=dict(p)
        if not (pair:=fn(r,proof)):continue
        k,x=pair
        if r.get("publisher"):
            pub=key(r["publisher"])
            if k==46:
                if not r.get("pages")or pub!=key(x["publisher"]+"pp"+r["pages"]):continue
            elif k in (44,47):
                if (k==44 and pub!=key(r["pages"]))or (k==47 and pub!=key(x["volume"]+x["issue"]+x["pages"])):continue
                proof["unverified_prior_locator"]={"publisher":r["publisher"]}
            else:continue
        if "title"in x:_word_runs(r,proof,x)
        if not (patch:=intact._verify(items,i,proof,k,x)):continue
        proof.update(expected=x,mode="print_serial",comparison="journal_and_locator")
        return NAMES[k],patch,proof

def route(f,items):
    if not getattr(f,"read_units",None):return {}
    if not hasattr(f,"printed_serials"):f.printed_serials={}
    sig=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
        tuple(repr(r.get(k))for k in _FIELDS+("authors","layout","grammar")),
        bool(r.get("manual")),bool(r.get("source_review")),bool(r.get("printed_structure")),
        (r.get("confidence")or{}).get("source"))for r in items)
    if sig not in f.printed_serials:
        f.printed_serials[sig]={i:v for i in range(len(items))if (v:=_evaluate(f,items,i))}
    return f.printed_serials[sig]

