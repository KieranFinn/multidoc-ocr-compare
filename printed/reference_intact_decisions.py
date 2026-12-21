"""Calendar dates and legal identifiers printed as integral parts of an entry.

All dates, role words and suffixes in this module are read from the physical
publication. No docket lookup or resolution of abbreviated year numbers.
"""
from datetime import date
import re
from printed.reference_pages import plain,key
from printed import reference_intact_titles as intact
from printed import reference_intact_media as media
from printed import reference_line_runs as lines
from printed.reference_closing import _FIELDS

_YEAR=lines._YEAR
NAMES=("calendar_day_inside_citation","calendar_day_over_leaf",
       "calendar_court_date","calendar_court_date_compressed","calendar_court_date_before_letter",
       "calendar_joined_cases","calendar_two_part_verdict","calendar_number_only",
       "calendar_same_sitting","calendar_full_bench","calendar_bracket_after_verdict")

def _date_check(y,m,d):
    try:return bool(date(int(y),int(m),int(d)))
    except ValueError:return False

def _two_rows(f,items,i,p):
    """Intercept an apparent ordinal only when proved to be a month.
    Original indices stay intact, including the separate month reading.
    """
    r=items[i];n=p["page"];c=p["column"];band=p["rows"];row=band[-1];size=band[0]["size"]
    if not (r.get("style")=="numbered"and r.get("title")and r.get("year")and
            not any(r.get(k)for k in ("volume","issue","pages","doi","editor","publisher"))):return
    if not re.search(r"[가-힣]+법원 "+_YEAR+r"\.$",p["full_text"]):return
    oldleft=band[0]["box"][0]
    col=f.column(n,c)[0]
    over=col[-1]==row
    if over:
        if n>=f.count or r.get("num")or len(f.at(n)["columns"])!=1 or len(f.at(n+1)["columns"])!=1:return
        a=f.column(n+1,c)[0]
        if not(len(a)>=3 and a[0]["baseline"]<.13*f.at(n+1)["height"]and
            a[0]["font"]!=row["font"]and re.search(r"[·ㆍ]\s*\d{1,5}$",a[0]["text"])):return
        y,z=a[1:3]
        if not (1.7*size<y["box"][0]-oldleft<6*size and y["baseline"]<.24*f.at(n+1)["height"]and
                re.match(r"[가-힣]{2,4}(?:[·⋅ㆍ][가-힣]{2,4})*, [“「]",z["text"])):return
    else:
        k=p["at"]+len(band)
        if k+2>len(col)or not (r.get("num")and len(band)>=2):return
        y,z=col[k:k+2]
        if not(1.1*size<y["box"][0]-oldleft<4.5*size and abs(y["box"][0]-row["box"][0])<.32*size and
               1.04*size<y["baseline"]-row["baseline"]<2.6*size and
               z["text"].startswith(str(int(r["num"])+1)+". ")):return
    if not(abs(z["box"][0]-oldleft)<.58*size and 1.05*size<z["baseline"]-y["baseline"]<2.67*size
           and max(abs(y["size"]-size),abs(z["size"]-size))<.64 ):return
    # A dominant line typeface changes if a row contains mostly digits.
    # Use the face of the year at the break and of the leading month.
    if row["font"]!=y["font"]:
        glyphs=[(tx,fo,box)for tx,fo,box in f.paint(n)
               if box[1]-1<row["baseline"]<box[3]+1 and row["box"][0]-.5*size<box[0]<row["box"][2]
               and fo==y["font"]and str(r["year"])in tx]
        if not glyphs:return
        p["contrasting_type"]=dict(last_year=glyphs,month_font=y["font"])
    m=n+int(over);b=plain(y["text"]);s=key(b)
    matches=[j for j,q in enumerate(items)if q.get("page")==m and q.get("num")and
             q.get("style")=="numbered"and q.get("raw")and key(q["raw"])==s]
    if len(matches)!=1:return
    j=matches[0];r2=items[j]
    if r2.get("manual")or r2.get("source_review")or not r2.get("uid"):return
    loc=f.locate(m,s);ocr=f.ocr(m,s)
    if not (loc==(c,1 if over else k,1 if over else k,0,0)and
            sum(bool(v)and v[0]==r2["uid"]for v in ocr.values())>=2):return
    p.update(full_text=p["full_text"]+" "+b,second_part=b,partner_slot=j,
             next_header=z,partner_uid=r2["uid"],false_ordinal=r2["num"])
    if over:
        p.update(first_page=n,last_page=m,style="page",first=p.pop("rows"),tail=[y],
                 ocr_first=p["ocr"],ocr_tail=ocr)
    else:
        w=key(p["full_text"])
        if f.locate(n,w)!=(c,p["at"],k,0,0):return
        checks=f.ocr(n,w)
        if sum(bool(v)and v[0]==r["uid"]for v in checks.values())<2:return
        p.update(rows=band+[y],ocr=checks)
    a=key(r["authors_raw"]);t=key(r["title"])
    if over:
        q=re.fullmatch(r"([가-힣]{2,4}), “([가-힣 ]{8,96} -[가-힣]{1,12}법원 ("+_YEAR+r")\. (\d{1,2})\. (\d{1,2})\. 선고 \d{4}[가-힣]{1,5}\d{1,8} 판결-), 「([가-힣]{3,22})」 제(\d+)권 제(\d+)호\(\3\. (\d{1,2})\)\.",p["full_text"])
        if not (q and a==key(q[1])and t==key(q[2].split(q[3])[0])and r["year"]==q[3]==r2.get("year")
             and int(q[4])==int(r2["num"])and _date_check(q[3],q[4],q[5])and 1<=int(q[9])<=12 and
             not r.get("source")and r2.get("volume")==q[7]and r2.get("issue")==q[8]and
             key(q[6])==key(r2.get("title"))):return
        p["unpaired_marker"]="“";p["citation_date"]=q[3]+". "+q[9]
        return 1,dict(title=q[2],source=q[6],volume=q[7],issue=q[8])
    q=re.fullmatch(r"(\d+)\. ([가-힣]{2,4}), ("+_YEAR+r"), 「([가-힣 ]{8,83})」, [『\uf000]([가-힣]{3,21})[』\uf000], (([가-힣]{1,14}법원) \3\. (\d{1,2})\. (\d{1,2})\. 선고 (\d{4})([가-힣]{1,4}\d{1,8} 판결))\.",p["full_text"])
    if not (q and q[1]==str(r["num"])and a==key(q[2])and q[3]==r["year"]and key(q[4])==t and
            key(r.get("source"))==key(q[5]+q[7])and _date_check(q[3],q[8],q[9])and
            int(q[8])==int(r2["num"])and r2.get("year")==q[10]and key(q[11])==key(r2.get("title"))):return
    p["separate_note"]=q[6];p["preserved_source_note"]=q[6]
    return 0,dict(source=q[5]+", "+q[6])


_COURT=r"(?:[가-힣]{1,13}(?:법원|재판소)|헌재)"
_DAY=r"("+_YEAR+r")\. *(\d{1,2})\. *(\d{1,2})\.?"
_CASE=r"(?:\d{2}|"+_YEAR+r")[가-힣]{1,5} *\d{1,10}"

def _ruling(r,p):
    if r.get("num")or r.get("pages")or r.get("issue")or r.get("volume")or not r.get("year"):return
    a=key(r.get("authors_raw"));t=key(r.get("title"));s=key(r.get("source"));y=r["year"]
    u=p["full_text"].rstrip(".")
    if not a or not u.startswith(a+" "):return
    if q:=re.fullmatch("("+_COURT+r") ("+_YEAR+r")([가-힣]{1,4}\d{1,9} 판결)",u):
        if q[1]==a and q[2]==y and t==key(q[3])and not s:
            p["docket"]=y+q[3].split()[0]
            return 7,dict(title=u,source=q[1])
        return
    q=re.fullmatch("("+_COURT+") "+_DAY+r"(,?) *(선고),? ("+_CASE+r")(.*)",u)
    if not q:return
    court,year,month,day,comma,word,n,tail=q.groups()
    if not(_date_check(year,month,day)and a==key(court)and year==y):return
    if t+s!=key(u)[len(a+y):]:
        if not(comma and not t and s==key(word)and tail==", 판결"):return
        k=4
    elif re.fullmatch(r", "+_CASE+r"\(병합\) 판결",tail)and s==key(tail):k=5
    elif re.fullmatch(r"\.\d{1,7}\(병합\) 결정",tail)and not s:k=8
    elif re.fullmatch(r" 전원재판부\[[가-힣·ㆍ]{2,16}\] 결정",tail)and not s:k=10
    elif re.fullmatch(r"(?: 전원합의체|\(전원합의체\)| 헌법불합치) (?:판결|결정)",tail)and not s:k=9
    elif re.fullmatch(r" ?(?:판결|결정)",tail)or tail=="":
        if s:
            if s!=key(n+tail)or t!=key(month+day+word):return
            k=6
        else:k=3 if re.match(_COURT+r" \d{4}\.\d",u)else 2
    else:return
    p["citation_date"]=u[len(court)+1:u.index(word)].rstrip(" ,")
    p["docket"]=n+tail
    # This work has no separate headline. Its canonical printed name
    # consists of the court, decision date, docket and decision type.
    return k,dict(title=u,source=court)


NAMES+=("calendar_case_in_author_cell","calendar_company_caption","calendar_caption_before_pinpoint",
    "calendar_reporter_without_page","calendar_notice_of_denial","calendar_case_after_named_court",
    "calendar_decision_with_two_dates","calendar_search_by_case","calendar_high_court",
    "calendar_european_docket","calendar_vacant_case_name")
def _cases(r,p):
    u=p["full_text"];a=key(r.get("authors_raw"));t=key(r.get("title"));s=key(r.get("source"));y=r.get("year")
    if not (y and r["style"]=="authoryear")or r.get("pages")or r.get("num"):return
    if not re.search(r"\b(?:v|vs)\. ",u):return
    if r.get("volume"):
        if q:=re.fullmatch(r"([A-ZÀ-Ž][A-Za-zÀ-žß]+gericht [A-ZÀ-Ž][A-Za-zÀ-žß ]{2,31}) v\. (\d\d)\.(\d\d)\.("+_YEAR+r")([–-]\d+ [A-Z] \d+/\d+ und \d+ [A-Z] \d+/\d+) \(\4\)\.",u):
            if (q[4]==y and a==key(q[1]+"v"+q[2]+q[3])and not t and not s and not r.get("issue")and
                q[2]==r["volume"]and _date_check(y,q[3],q[2])):
                p["unverified_prior_locator"]={"volume":q[2]};p["citation_date"]=q[2]+"."+q[3]+"."+y;p["heading"]=q[1]
                return 20,dict(media._credit(q[1]),title=u.split(" (")[0],source=q[1])
        return
    if iss:=r.get("issue"):
        if q:=re.fullmatch(r"([A-Z][A-Za-z ]{1,61}Court), ([A-Z][a-z]+\. [A-Za-z ]+ vs\. [A-Za-z &]+ on \d+ [A-Z][a-z]+), ("+_YEAR+r"), (Suit[e]? No\. (\d+)/\3) \(\3\)\.",u):
            if a==key(q[1])and t==key(q[2])and q[3]==y and q[5]==iss and not s:
                p["unverified_prior_locator"]={"issue":iss}
                return 17,dict(title=q[2]+", "+q[3],source=q[4])
        if q:=re.fullmatch(r"([A-Z][a-zA-Z ]+ v\. [A-Z][a-zA-Z ]+, et al\.), (Case No\. (\d+)-[A-Za-z0-9-]+) \(([A-Z][a-zA-Z ]+ Decision), ("+_YEAR+r")\)\.",u):
            if not(a or s)and t==key(q[1]+q[2]+q[4])and q[3]==iss and q[5]==y:
                p["unverified_prior_locator"]={"issue":iss};p["unsigned_publication"]=True
                return 18,dict(title=q[1],source=q[2]+" ("+q[4]+", "+y+")")
        return
    if s or not a:return
    if q:=re.fullmatch(r"([A-Z][A-Za-z ]{4,36}Court of [A-Za-z ]{2,37}), ([A-Za-z .]+ v\. [A-Z][a-zA-Z .]+), (et al), (("+_YEAR+r") [A-Z]{2,6} \d{1,6}) \(\5\)\.",u):
        if a==key(q[1]+q[2])and t==key(q[3])and q[5]==y:
            p["heading"]=q[1];return 16,dict(media._credit(q[1]),title=q[2]+", "+q[3],source=q[4])
    if q:=re.fullmatch(r"([A-Z][A-Za-z ]{2,43}Court of [A-Za-z ]{2,53}), ([A-Za-z .]+ v\. [A-Z][a-zA-Z .]+), (("+_YEAR+r") [A-Za-z ]{3,25} \d+), (decided on \d{1,2} [A-Z][a-z]+ \4) \(\4\)\.",u):
        if a==key(q[1])and t==key(q[2])and q[4]==y:
            p["citation_date"]=q[5];return 19,dict(source=q[3])
    if q:=re.fullmatch(r"([A-Z][A-Za-z -]+ v\. [A-Z][A-Za-z -]+), (\d+ [A-Z]\.\dd \d+ \(\d+(?:th|nd|st|rd) Cir\. ("+_YEAR+r")\)), (cert\. denied, \d+ U\.S\. \d+ \(\3\))",u):
        if a==key(q[1])and t==key(q[2])and q[3]==y:
            p["separate_note"]=q[4];p["unverified_byline"]=r["authors_raw"]
            return 15,dict(title=q[1],source=q[2]+", "+q[4])
    if q:=re.fullmatch(r"([A-Z][a-zA-Z., &\-]+ v\. [A-Z][A-Za-z.'& ,\-]+), ((\d{1,3}) (?:U\.S\.|S\. Ct\.)(?: *(\d{1,5}))?)(?:, (\d{1,5}(?:-\d{1,4})?))? \(("+_YEAR+r")\)\.?",u):
        name,base,v,page,pin,year=q.groups()
        if year!=y or name.count(" v. ")!=1 or not a:return
        if key(name)==a and t==key(base):k=13 if pin else 11 if page else 14
        elif key(name)==a+t and name.startswith(r["authors_raw"]+", ")and t:k=12
        elif not t and key(name)==a+"inc"and name.endswith(", Inc."):k=21
        else:return
        p["unverified_byline"]=r["authors_raw"];p["volume_label"]=v
        if pin:p["separate_note"]=pin
        return k,dict(title=name,source=base+(", "+pin if pin else""),volume=v)


NAMES+=("calendar_reported_issue","calendar_several_paper_dates","calendar_bulletin_date",
        "calendar_amended_table","calendar_legal_citation_residue","calendar_legal_citation_empty",
        "calendar_legal_order_issued")
def _publication(r,p):
    if r.get("num")or r.get("pages")or r.get("volume")or not r.get("year"):return
    t=key(r.get("title"));a=key(r.get("authors_raw"));s=key(r.get("source"));y=r["year"];u=p["full_text"]
    if not t:return
    if not(a or r.get("authors"))and r.get("issue"):
        q=re.fullmatch(r"「([가-힣 ]{4,43})」 (\[시행 "+_DAY+r"\] \[([가-힣]{2,13}) 제(\d{3,8})호, "+_DAY+r", [가-힣]{2,17}\])",u)
        if (q and q[7]==r["issue"]and y==q[8]and t==key(q[1])and _date_check(*q.group(3,4,5))and
            _date_check(*q.group(8,9,10))and (not s or s==key(q[2].split(" 제")[0]))):
            p["unsigned_publication"]=True;p["unverified_prior_locator"]={"issue":q[7]}
            p["heading"]=q[1]
            return (27 if not s else 28 if q[6].endswith("령")else 26),dict(source=q[2])
        return
    if r.get("issue")or not a or s:return
    if q:=re.fullmatch(r"([가-힣 ]{3,49} 시행규칙 \[별표 \d+\])\. (<개정 "+_DAY+r">) ([가-힣 ]{4,39}\(제\d+조 관련\))\.",u):
        if (a==key(q[1]+"개정")and q[3]==y and t==key(q[4]+q[5]+q[6])and _date_check(*q.group(3,4,5))):
            p["citation_date"]=q[2];p["unverified_byline"]=r["authors_raw"]
            return 25,dict(title=q[6],source=q[1])
    if r.get("grammar")!="noquote":return
    date_part=_YEAR+r"년 \d{1,2}월 \d{1,2}일"
    q=re.fullmatch(r"<([가-힣0-9· ]{2,23})>\. ("+date_part+"(?:; "+date_part+r"){0,7})\.",u)
    if q and key(q[1])==a and r["authors_raw"].startswith("<")and r["authors_raw"].endswith(">"):
        # Only the publication or document name is designated. Dates
        # identify the cited issues, not a missing newspaper headline.
        ds=q[2].split("; ")
        if not all(_date_check(*re.findall(r"\d+",d))for d in ds):return
        if len(set(ds))!=len(ds)or ds[-1][:4]!=y or t!=key(ds[-1][4:]):return
        p["citation_date"]=q[2]
        if re.fullmatch(r"\d+·\d+ [가-힣]{2,19}선언",q[1]):
            p["unverified_byline"]=r["authors_raw"]
            return 24,dict(title=q[1])
        if not re.fullmatch(r"[가-힣]{3,19}",q[1]):return
        p["preserved_source_note"]="publication cited with dates only"
        return (23 if len(ds)>1 else 22),dict(title=q[1],source=q[1])


_SHORT=r"^<([가-힣]{3,12})>\. ("+_YEAR+r")년 (\d{1,2})월 (\d{1,2})일\.$"
def _issue_line(f,r):
    """Only for a publication/date-only listing with no article headline."""
    n=r["page"];w=key(r["raw"])
    if not (13<=len(w)<16 and 1<=n<=f.count and r.get("authors_raw")):return
    loc=f.locate(n,w)
    if not loc or loc[1]!=loc[2]or loc[3:]!=(0,0):return
    c,t=loc[:2];col=f.column(n,c)[0];top=col[t];s=top["size"]
    if not(5<s<16 and .04*f.at(n)["height"]<top["baseline"]<.95*f.at(n)["height"]):return
    m=re.fullmatch(_SHORT,plain(top["text"]))
    if not m or not _date_check(*m.group(2,3,4))or key(top["text"])!=w:return
    around=[]
    for v in col[max(0,t-2):t]+col[t+1:t+3]:
        if (abs(v["box"][0]-top["box"][0])>.45*s or abs(v["size"]-s)>.5 or
            not 1.06*s<abs(v["baseline"]-top["baseline"])<5*s or v["font"]!=top["font"]):continue
        if (q:=re.fullmatch(_SHORT,plain(v["text"])))and q[1]!=m[1]and _date_check(*q.group(2,3,4)):
            around.append(v)
    votes=f.ocr(n,w)
    if not around or sum(bool(v)and v[0]==r["uid"]for v in votes.values())<3:return
    packet=dict(page=n,column=c,at=t,rows=[top],style="row",full_text=plain(top["text"]),ocr=votes,
        heading=r["authors_raw"],dated_neighbors=around,three_readings=True)
    origin=intact._provenance(f,n,packet)
    if origin and origin[0]==r["uid"]:return packet


NAMES+=("calendar_angle_volume_issue","calendar_angle_volume_letters",
        "calendar_angle_preceding_collection","calendar_angle_named_issue",
        "calendar_angle_one_number","calendar_angle_single_volume",
        "calendar_angle_total","calendar_angle_cumulative","calendar_angle_season_number",
        "calendar_angle_season_pages","calendar_angle_season","calendar_angle_month",
        "calendar_angle_numeric_date","calendar_angle_printed_pages","calendar_angle_named_series",
        "calendar_angle_series_across_leaf","calendar_angle_number_in_publisher")

def _angle_start(r,p):
    a=key(r.get("authors_raw"));y=r.get("year")
    if not y or r.get("num")or not(r.get("title")and r.get("source")):return
    if ">"not in r["title"]or re.search(r"</?(?:s[uU][pb]|span)>",r["title"]):return
    q=re.fullmatch(r"(.{0,117}?) *\(("+_YEAR+r"[a-e]?)\)[.,]? (.{4,236}?)[.] *<([^<>]{2,97})[>)] *,?[.]? (.{1,271})",p["full_text"])
    if not q or key(q[1])!=a or q[2][:4]!=y:return
    prefix,year,title,source,suffix=q.groups()
    if not a and not(p.get("ditto_byline")or p.get("leader_in_print")):return
    if not re.fullmatch(r"[A-Za-z0-9ㄱ-힣一-龥 &·・,/:.()\-]+",source):return
    if not re.search(r"[가-힣]",title):
        if not (re.fullmatch(r"[A-Z]{2,8}",source)and re.search("[A-Za-zÀ-ž]{6,}",title)and
            re.fullmatch(lines._RANGE+r"\.?",suffix)and key(suffix)==key(r.get("pages"))):return
    if p["full_text"][q.end(4)]==")":
        if not (re.fullmatch(r"[가-힣]{2,16}학회지",source)and re.fullmatch(r"\d{1,3}\(\d+\)\.?",suffix)):return
        p["unpaired_marker"]=")"
    if not title.strip()or key(title+source)!=key(r["title"])or len(key(source))<2:return
    if re.search(r"\([12]\d\d\d[a-e]?\)\. |https?:|Pp\.|\d+권 \d+호[.]",title):return
    if re.search(r"[<>]",title)and not re.fullmatch(r"[^<>]{5,}: <[가-힣]{2,16}>[을를] [^<>]{2,28}",title):return
    if title.count("‘")!=title.count("’")and not ("’"in title and "‘"not in title):return
    if len(year)==5:p["printed_year_suffix"]=year
    # The previous title includes the original venue. Require an exact
    # corroborated venue before relying on its word spaces across lines.
    old=re.fullmatch(r"\.?\s*(.+?)\. *<([^<>]{2,97})>[,. ]*",r["title"])
    if not(old and key(old[1])==key(title)and key(old[2])==key(source)):return
    for numeral in re.findall(r"[①-⑳]",old[1]):
        if (title.count(plain(numeral))!=1 or numeral not in "".join(row["text"]for row in p["rows"])):return
        title=title.replace(plain(numeral),numeral)
        p["series_mark"]=numeral
    if " "in source and " "not in old[2]and re.fullmatch(r"[가-힣一-龥 ]+",source):
        if any(source.split(" ")[0]in row["text"]and source.split(" ")[-1]not in row["text"]for row in p["rows"]):
            p.setdefault("line_folds",[]).append(dict(from_lines=source,reading=old[2],old_venue=old[2]))
            source=old[2]
    return dict(title=title,source=source),suffix.rstrip(" .,")

def _angle(f,items,i,p):
    r=items[i];pair=_angle_start(r,p)
    if not pair:return
    x,z=pair
    prev=key(r["source"]);sig=key(z);old_issue=r.get("issue");old_vol=r.get("volume")
    old_pages=key(r.get("pages"));publisher=r.get("publisher")
    q=re.fullmatch(r"(.+?)[.,]+ *(?:pp?\. *)?("+lines._RANGE+r")",z)
    if q and key(q[2])==old_pages:
        z=q[1].rstrip(". ")
    elif old_pages and sig!=old_pages:return
    elif q and not old_pages and prev in (key(q[1]),sig)and (
         re.fullmatch(r"통권 *\d+호",q[1])and old_issue and old_issue+"호"in prev or
         re.fullmatch(_YEAR+r"년 *[가-힣]{1,2}호",q[1])):
        x["pages"]=re.sub(r"\s+","",q[2]);z=q[1]
        p["separate_note"]=z
    if extended:=_venue_tail(f,r,p,x,z,prev):return extended
    phrases=x["title"].split(",")
    if not (prev in (sig,key(z))or (old_issue and key(z)in (prev+old_issue+"호",prev+"제"+old_issue+"호")) or
            old_issue and len(phrases)==3 and key(phrases[1])==prev and
                re.fullmatch(r"(?:제 *\d+권 )?제 *"+re.escape(old_issue)+r"호",z)or
            publisher and re.fullmatch(r"제 *\d+권, *\d+호",z)and key(x["source"])in prev):return
    if not publisher and (m:=re.fullmatch(r"(\d{1,3})\((\d{1,3})\)",z)):
        if not old_vol and not old_issue:return 29,dict(x,volume=m[1],issue=m[2])
    if m:=re.fullmatch(r"(?:제 *)?(\d{1,3}) *(권|집),? *(?:제 *)?(\d{1,3}) *호",z):
        v,designator,k=m.groups()
        if old_vol and v!=old_vol:return
        if publisher:
            if key(publisher)==key(z)and old_vol==v and old_issue==k:
                p["unverified_prior_locator"]={"publisher":publisher}
                return 45,x
            if key(publisher)!=k+"호"or old_vol!=v or old_issue:return
            p["unverified_prior_locator"]={"publisher":publisher}
            return 45,dict(x,issue=k)
        if designator=="집":
            if old_issue==v and v!=k and not old_vol:p["issue_was_collection"]=[v,k]
            elif old_issue and old_issue!=k:return
            p["volume_label"]=v+designator
            return 31,dict(x,volume=v,issue=k)
        if not old_issue or old_issue==k:return 30,dict(x,volume=v,issue=k)
        return
    if publisher and old_pages and key(publisher)==old_pages and z.startswith("통권"):
        p["unverified_prior_locator"]={"publisher":publisher};publisher=None
    if publisher:return
    if m:=re.fullmatch(r"(?:제 *)?(\d{1,3}) *(?:권|집)",z):
        if not old_issue and (not old_vol or m[1]==old_vol):return 34,dict(x,volume=m[1])
    if old_vol:return
    if m:=re.fullmatch(r"(통권 *)?(?:제 *|No\. *)?(\d{1,4}) *(호)?(?:\(루계 (?:제 *)?(\d+)호\))?",z):
        if m[1]or m[3]or z.startswith("No. "):
            if old_issue and old_issue!=m[2]:return
            if m[4]:p["separate_note"]=z
            if m[1]:p["separate_note"]=z
            return (36 if m[4]else 35 if m[1]else 32),dict(x,issue=m[2])
        if not old_issue and len(z)<=3 and not old_pages:
            p["unlabeled_locator"]=z
            return 33,x
    if m:=re.fullmatch(r"("+_YEAR+r") *년 *(봄|여름|가을|겨울) *호(?:\(통권 *(?:제 *)?(\d+)호\))?",z):
        if m[1]!=r["year"]or old_issue and old_issue!=m[3]:return
        p["separate_note"]=z
        if m[3]:return 37,dict(x,issue=m[3])
        return (38 if old_pages else 39),x
    if old_issue:return
    if m:=re.fullmatch(r"(\d{1,2})월호",z):
        if 1<=int(m[1])<=12:p["separate_note"]=z;return 40,x
    if m:=re.fullmatch(r"("+_YEAR+r")\.(\d{1,2})(?:\.(\d{1,2}))?",z):
        if m[1]==r["year"]and _date_check(m[1],m[2],m[3]or 1):
            p["citation_date"]=z;return 41,x
    if re.fullmatch(lines._RANGE,z):
        if old_pages and sig==old_pages:return 42,x
        if not old_pages and re.fullmatch(r"(?:[12]\d)?\d\d-\d\d",z)and z[:2]in (r["year"][:2],r["year"][-2:]):
            p["unlabeled_locator"]=z;return 43,x
    if z=="제"and not old_pages and _new_issue(f,items,p,r,x):return 44,x

def _new_issue(f,items,p,r,x):
    n=p["page"];c=p["column"];band=p["rows"];left=band[0]["box"][0];s=band[-1]["size"]
    if not (f.count>n and f.column(n,c)[0][-1]==band[-1] and len(f.at(n+1)["columns"])==len(f.at(n)["columns"])==1):return
    col=f.column(n+1,c)[0]
    if len(col)<3:return
    header,lead,nxt=col[:3]
    if not (header["baseline"]<.14*f.at(n+1)["height"]and lead["baseline"]<.24*f.at(n+1)["height"]
        and lead["font"]!=header["font"]and nxt["font"]==lead["font"]and abs(lead["size"]-s)<.52 and
        re.search(r"\bVol\. \d+ No\. \d+ \(\d{4}\)",header["text"])
        and 1.2*s<lead["box"][0]-left<4.8*s and abs(nxt["box"][0]-left)<.42*s and
        1.07*s<nxt["baseline"]-lead["baseline"]<2.71*s and
        re.match(r"^[가-힣]{2,4}\("+_YEAR+r"\)\.",nxt["text"])):return
    m=re.fullmatch(r"("+_YEAR+r"-\d{1,4})호\.",lead["text"])
    if not m or not m[1].startswith(r["year"]):return
    token=key(m[0]);positions=[j for j,u in enumerate(items)if u.get("page")==n+1 and key(u.get("raw"))==token]
    if len(positions)!=1 or f.locate(n+1,token)!=(c,1,1,0,0):return
    proof=f.ocr(n+1,token);pos=positions[0]
    if sum(bool(z)and z[0]==items[pos].get("uid")for z in proof.values())<3:return
    p.update(first_page=n,last_page=n+1,style="page",first=p.pop("rows"),tail=[lead],
        full_text=p["full_text"]+m[0],second_part=m[0],partner_slot=pos,next_header=nxt,
        ocr_first=p["ocr"],ocr_tail=proof,partner_uid=items[pos]["uid"])
    x["issue"]=m[1]
    return True


def _dated_band(f,r):
    marker=r.get("authors_raw")or""
    if 13<=len(key(r["raw"]))<16:return _issue_line(f,r)
    if key(marker)or not(r.get("title")and r.get("year")and ">" in r["title"]):
        return intact._physical(f,r,predicate=False,empty_heading=True)
    if marker and not re.fullmatch(r"_{3,14}",marker):return
    if not (p:=intact._physical(f,dict(r,authors_raw=None),predicate=False,empty_heading=True)):return
    head=p["rows"][0];n=r["page"];s=head["size"];y=head["baseline"]
    when=re.match(r"(_{3,14} *)?(\("+re.escape(r["year"])+r"[a-e]?\)[.,]) ",p["full_text"])
    if not when:return
    lead=when[1];date0=when[2];p["heading"]=date0
    if lead and marker and lead.strip()==marker:
        if any(marker+" "+date0 in text for seq in f.words(n).values()for uid,text in seq if uid==r["uid"]):
            p["ditto_byline"]=marker
            return p
        return
    pieces=[(text,b)for text,fo,b in f.paint(n)if b[1]<y<b[3]and abs(b[0]-head["box"][0])<7*s]
    dates=[b for tx,b in pieces if tx==date0]
    if not dates:
        dates=[(b[0],min(b[1],q[1]),q[2],max(b[3],q[3]))for tx,b in pieces for u,q in pieces
               if tx=="("and tx+u==date0 and -.32*s<=q[0]-b[2]<=.33*s]
    if len(dates)!=1:return
    bounds=dates[0]
    blanks=[b for tx,b in pieces if not tx.strip()and 1.25*s<b[2]-b[0]<6*s and 0<=bounds[0]-b[2]<.68*s]
    if len(blanks)!=1:return
    anchors={}
    for ch,words in f.words(n).items():
        for uid,value in words:
            if uid!=r["uid"]:continue
            marks=re.findall(r"(_{3,14}) *"+re.escape(date0),value)
            if not marks:continue
            if marker and marker not in marks:continue
            anchors[ch]=marks
    if not anchors:return
    p["leader_in_print"]=dict(date=date0,mark=marker,empty_run=blanks[0],bounds=bounds,channels=anchors)
    return p


def _possible(r):
    if (not r.get("uid")or r.get("style")not in ("authoryear","bracketed","numbered")or
        not isinstance(r.get("page"),int)or not r.get("raw")or len(r["raw"])>1024 or
        any(r.get(q)for q in ("manual","source_review","printed_structure","doi","editor"))or
        (r.get("confidence")or{}).get("source")!="layoutx_region"or
        not r.get("year")or not isinstance(r["year"],str)or r.get("num")and not str(r["num"]).isdecimal()or
        not all(not isinstance(r.get(k),(dict,list))for k in _FIELDS)):return
    return bool("<"in (r.get("title")or"")or re.search(r"<|선고|판결|결정|\bv(?:s)?\. |\[(?:시행|별표)|[가-힣]법원 \d{4}\.$",r["raw"]))

def _evaluate(f,items,i):
    r=items[i]
    if not _possible(r)or not (p:=_dated_band(f,r)):return
    for fn in (_two_rows,_ruling,_cases,_publication,_angle):
        if fn!=_angle and r.get("publisher"):continue
        proof=dict(p)
        if p.get("line_folds"):proof["line_folds"]=list(p["line_folds"])
        if not (pair:=fn(f,items,i,proof)if fn in (_angle,_two_rows)else fn(r,proof)):continue
        k,x=pair
        if container:=r.get("container_title"):
            if not (fn==_angle and x.get("source")and x.get("title")):continue
            if r.get("layout")=="ko_5seg":
                if not (k in (30,35,46,47)and r.get("issue")and
                    (container=="통권"and k==35 or k!=35 and re.fullmatch(
                       r"제 *"+re.escape(x.get("volume")or r.get("volume")or"_")+r"(?:권|집)",container))):continue
            elif r.get("layout")=="ko_thesis":
                if not (k==45 and key(container)==key(r.get("title"))and r.get("volume")and
                    r.get("issue")and key(r.get("publisher"))==key(r.get("source"))):continue
                proof["preserved_source_note"]="printed volume after discussion of theses"
            else:continue
            x["container_title"]=x["source"]
        if not (patch:=intact._verify(items,i,proof,k,x)):continue
        proof.update(expected=x,mode="print_calendar",comparison="dated_work_and_publication")
        return NAMES[k],patch,proof

def route(f,items):
    if not getattr(f,"read_units",None):return {}
    if not hasattr(f,"printed_calendar"):f.printed_calendar={}
    sig=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
        tuple(repr(r.get(k))for k in _FIELDS+("authors","layout","grammar")),
        bool(r.get("manual")),bool(r.get("source_review")),bool(r.get("printed_structure")),
        (r.get("confidence")or{}).get("source"))for r in items)
    if sig not in f.printed_calendar:
        f.printed_calendar[sig]={i:v for i in range(len(items))if (v:=_evaluate(f,items,i))}
    return f.printed_calendar[sig]

NAMES+=("calendar_angle_publisher_and_pages","calendar_angle_collection_publisher",
        "calendar_angle_second_book","calendar_angle_year_locator",
        "calendar_angle_season_count","calendar_angle_launch",
        "calendar_angle_report_publisher","calendar_angle_annual_meeting",
        "calendar_angle_collection_year","calendar_angle_place_of_issue",
        "calendar_angle_series_volume","calendar_angle_issue_month",
        "calendar_angle_printed_brief","calendar_angle_date_subject",
        "calendar_angle_companion_caption","calendar_angle_online_source")
def _venue_tail(f,r,p,x,z,prev):
    """More than one publication fact after a bracketed venue. Keep distinct
    roles distinct. Never infer a full page number from a shortened range.
    """
    y=r["year"];v=r.get("volume");h=r.get("issue");j=r.get("publisher")
    pages=r.get("pages");source=x["source"]
    if j and pages:
        q=re.fullmatch(r"제(\d{1,3})(권|집)(?: 제(\d+)호)?, ([가-힣]{2,23}(?:위원회|학회|연구소|연구원|협회|출판부))",z)
        if not (q and key(j)==key(q[4]+pages)and key("제"+q[1]+q[2])==prev and
             h==q[3]and (v==q[1]or not v and q[2]=="집")):return
        p["separate_note"]=z
        return (47 if q[2]=="집"else 46),dict(x,volume=q[1],publisher=q[4])
    if j or prev!=key(z)and not (","in z and prev==key(z.split(",")[0])and
               ("시리즈"in z or "세미나 발제문"in z)):return
    if v:
        if h and pages and prev==key(z)and re.fullmatch(
                "제 *"+re.escape(v)+"권 제"+re.escape(h)+r"호 \d+권",z):
            p["separate_note"]=z;return 48,x
        return
    if h:
        if re.fullmatch(r"(?:봄|여름|가을|겨울)호\(통권 *"+re.escape(h)+r"호\)",z):
            p["separate_note"]=z;return 50,x
        if m:=re.fullmatch(r"(\d{1,3})권 (\d+)호\. \[전자자료\] URL: (https?://[A-Za-z0-9/?._&=% -]{15,200})",z):
            if h!=m[2]or pages or not re.search(r"\.\w{2,4}/",m[3]):return
            p["separate_note"]=z
            p["preserved_source_note"]="address printed across rows"
            return 61,dict(x,volume=m[1])
        return
    if pages and z=="창간호":
        p["separate_note"]=z;return 51,x
    if re.fullmatch(r"[가-힣]{2,21}(?:위원회|재단|협회|연구소)",z) and source.endswith(("보고서","논문집")):
        return 52,dict(x,publisher=z)
    if q:=re.fullmatch(r"([가-힣]{2,20}학회) "+y+r"년 (?:춘|추)계학술발표대회",z):
        if key(q[1])in key(source)and source.endswith("논문집")and not pages:
            p["separate_note"]=z;return 53,dict(x,publisher=q[1])
    if re.fullmatch(y+r" *[가-힣]{2,20}학회 (?:특별)?세미나(?: 토론문| 발제문)?",z):
        p["separate_note"]=z
        return 54,dict(x,source=source+", "+z)
    if pages:return
    if q:=re.fullmatch(r"([가-힣]{2,5}): ([가-힣]{2,29}(?:연구원|출판사|출판부))",z):
        p["separate_note"]=z;return 55,dict(x,publisher=q[2])
    if q:=re.fullmatch(r"([가-힣 ]{2,21}시리즈), (\d+)권",z):
        if not source.endswith(("연구소","연구원")):return
        return 56,dict(x,source=q[1],volume=q[2],publisher=source)
    if q:=re.fullmatch(r"(NO-\d{1,4})\(("+y+r"-\d\d)\)",z):
        if 1<=int(q[2][-2:])<=12:p["citation_date"]=q[2];return 57,dict(x,issue=q[1][3:])
    if q:=re.fullmatch(r"("+y+r"-\d\d) \((\d{2,4})\)",z):
        if not (1<=int(q[1][-2:])<=12 and p.get("series_mark")):return
        p["citation_date"]=q[1];p["unlabeled_locator"]=q[2];return 58,x
    if q:=re.fullmatch(y+r"(?:\((\d\d)\)|-(\d))",z):
        if 1<=int(q[1]or q[2])<=12:p["unlabeled_locator"]=z;return 49,x
    if q:=re.fullmatch("("+_YEAR+r")\.(\d{1,2})",z):
        if q[1]!=y and _date_check(q[1],q[2],1)and source.endswith("논문집"):
            p["citation_date"]=z;p["preserved_source_note"]="separate date after proceedings"
            return 59,x
    if q:=re.fullmatch(r"([가-힣 ·・]{5,60}학술적, [가-힣 ·・]{4,27}>) (세미나 발제문)\. ("+y+r"년(\d{1,2})월(\d{1,2})일)",z):
        if not (source.endswith("학회")and _date_check(y,q[4],q[5])):return
        p["unpaired_marker"]=">";p["citation_date"]=q[3]
        return 60,dict(x,source=source+", "+q[1][:-1]+" "+q[2])
