"""Read the name of a work before an access date or publication-type label.
No web access. Addresses are retained only as printed identifiers.
"""
import re
from printed.reference_pages import plain,key
from printed import reference_intact_titles as intact
from printed import reference_line_runs as lines
from printed.reference_closing import _FIELDS

_YEAR=lines._YEAR
_URL=r"(?:https?:\s*//|www\.)(?:(?!https?:)[a-zA-Z0-9 \-.:?%_~/#&=+,]){5,360}"
NAMES=("print_net_issuer_then_name","print_net_registered_at_copyright",
       "print_net_date_part_of_name","print_net_series_year_final",
       "print_net_publisher_at_end","print_net_cited_before_print","print_net_edition_note",
       "print_net_issued_language","print_net_byline_acronym","print_net_research_body",
       "print_net_abbreviated_identity","print_net_library_address")

def _url(r,p,token):
    loc="".join(token.split())
    if not re.fullmatch(r"(?:https?://|www\.)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?:[/:?][\w.\-~/#%?:&=+,]*)?",loc):return
    # Keep punctuation from the actual printed address, especially isolated
    # underscores and line-end dashes. Store the competing raw spelling.
    m=re.search(_URL,plain(r["raw"]))
    if not m or not key(m[0]).startswith(key(loc)):return
    current="".join(m[0].split()).rstrip(".,")
    if current!=loc:
        p["printed_address"]={"physical":token,"raw":m[0],"punctuation_variants":True}
        # A hyphen at the break of a URL may be an actual character.
        # If the literal line run and the OCR slot agree, keep it.
        rows="".join("".join(v["text"].split())for v in p["rows"])
        if current in rows and current.replace("-","")==loc.replace("-","")and key(current)==key(loc):loc=current
    if " "in token:p.setdefault("printed_address",{"physical":token})
    p["access_locator"]=loc
    return loc

def _vancouver(r,p):
    if not (r.get("num")and r.get("title")and r.get("year")and r.get("layout")=="url")or r.get("source"):return
    q=re.fullmatch(r"(\d{1,3})\. (.{8,331}?)\s*\[Internet\]\. (.{2,161}?)[;:] (c?)("+_YEAR+
        r") \[cited (("+_YEAR+r") [A-Z][a-z]{2,8} [0-3]?\d)\]\. Available from:? ("+_URL+r"?)(?:\. ([A-Z][a-z]{3,15})\.)?\.?",p["full_text"])
    if not q:return
    index,head,city,c,y,access,then,token,lang=q.groups()
    if (str(r.get("num"))!=index or not _url(r,p,token)or re.search(r"[;!?]|\s\[",city)or
        not re.search("[A-Za-z]",city)or "http"in head or "Internet"in head):return
    if r["year"]not in (y,then)and not (r["year"]in head and r["year"]in token):return
    if not (key(r["title"])in key(token)or key("Available from")in key(r["title"])):return
    if r.get("volume"):
        if r["volume"]!=access.split()[-1]:return
        p["unverified_prior_locator"]=dict(volume=r["volume"])
    if r.get("issue"):return
    x=dict(source=city,publisher=city,year=y)
    # The publication year comes from the imprint. Year(s) in an article
    # title and the subsequently printed access date are kept separately.
    p["access_date"]=access;p["separate_note"]="[Internet]"+(" / "+lang if lang else"")
    p["printed_year_suffix"]=c+y
    if r["year"]!=y:p["repeated_dates"]=[r["year"],y]
    by=r"(?:[A-Z][a-z][A-Za-z\'-]{1,22} [A-Z]{1,4}|(?:[A-Z]\.[A-Z]\. )?[A-Z][A-Za-z ,’'()&\-]{2,122}(?:,? [A-Z]\.[A-Z]\. [A-Za-z ’'-]{3,103})?)"
    m=re.fullmatch(r"("+by+r")\. ([A-Z0-9][^.;\[\]]{4,198})\.?",head)
    if m:
        name,title=m.groups()
        if key(name)not in key(r.get("authors_raw"))or not key(r["authors_raw"]).startswith(key(name)):return
        if title.startswith("In: ")or not lines._safe_quotes(title):return
        if re.search(r" \([A-Z]{2,9}\)$",name):i=8
        elif re.search(r"[A-Z]\.[A-Z]\. ",name):i=10
        elif int(then)<int(y):
            p["preserved_source_note"]="access precedes stated publication"
            i=5
        elif "."in head[-2:]:i=6
        elif r["year"]not in (then,y):i=3
        elif re.search(_YEAR,title):i=2
        elif lang:i=7
        elif c:i=1
        elif key(city).endswith(key(name.split()[-1]))and ":"in city:i=9
        else:i=0
    else:
        m=re.fullmatch(r"("+_YEAR+r" [A-Za-z -]{4,73}), ((?:[A-Z]\.[A-Z]\. )?[A-Z][A-Za-z ]{4,59})",head)
        if not m or r.get("authors_raw")or not city.endswith(": "+m[2]):return
        title,name=m.groups();i=4
    p["heading"]=index+" "+head
    return i,dict(x,title=title,authors_raw=name,authors=[name])

def _available(r,p):
    if r.get("style")!="bracketed"or r.get("source")or not(r.get("num")and r.get("title")):return
    q=re.fullmatch(r"\[(\d{1,3})\] ([A-Z][a-zA-Z'-]+, [A-Z]\.): ([A-Z][A-Za-z0-9 -]{9,139})\. ([A-Z][A-Za-z ]{3,66} Inc\.), ("+_YEAR+r") \[Online\]\. Available: ("+_URL+r")\.",p["full_text"])
    if (q and str(r["num"])==q[1]and r["year"]==q[5]and key(q[2]+q[3]+q[4])==key(r["authors_raw"])
        and key(r["title"])==key("Online Available"+q[6])and _url(r,p,q[6])):
        p["heading"]=q[1]+q[2];p["separate_note"]="[Online]"
        return 11,dict(authors=[q[2]],authors_raw=q[2],title=q[3],source=q[4],publisher=q[4])


NAMES+=("print_net_press_quote_with_lead","print_net_nested_speech","print_net_question_with_comma",
        "print_net_quoted_item_and_outlet","print_net_coverage_before_issue","print_net_named_speech",
        "print_net_caption_behind_credit","print_net_magazine_month","print_net_forum_record",
        "print_net_quoted_release","print_net_ordinal_headline","print_net_quote_after_figures",
        "print_net_document_signatories","print_net_annual_document","print_net_agency_announcement",
        "print_net_report_with_percent","print_net_edition_in_another_language","print_net_newspaper_translation",
        "print_net_date_after_interior_quote","print_net_news_after_comma","print_net_publication_known_as_site",
        "print_net_article_in_reference_book","print_net_chapter_in_report","print_net_press_dateline")

def _credit(name):
    return dict(authors=[name],authors_raw=name)

def _news(r,p):
    if not (r.get("title")and r.get("year"))or r.get("pages"):return
    u=p["full_text"];y=r["year"];t=key(r["title"]);s=key(r.get("source"));a=key(r.get("authors_raw"))
    if not t:return
    if q:=re.fullmatch(r"([가-힣]{2,6})\. ("+_YEAR+r")\. 「([가-힣 ]{4,42})」(\(("+_YEAR+r")년 기준\))\. 『([가-힣]{3,25})』 제(\d+)호\.",u):
        if (a==key(q[1])and q[2]>q[5]and t==key(q[3])and s==key(q[4]+q[6])and q[7]==r.get("issue")and y==q[5]):
            p["separate_note"]=q[4];p["repeated_dates"]=[y,q[2]]
            return 16,dict(year=q[2],source=q[6])
    if r.get("issue"):return
    if not a:
        if q:=re.fullmatch(r"([가-힣]{2,5})\. “([^“”]{4,72})\.” 『([가-힣 ]{5,62})』\. ("+_URL+r") \(최종검색일: (("+_YEAR+r")/\d{1,2}/\d{1,2})\)\.",u):
            if not s and key(q[3])==t and q[6]==y and _url(r,p,q[4]):
                p["heading"]=q[1];p["access_date"]=q[5];p["unverified_prior_locator"]={"year":y}
                return 33,dict(_credit(q[1]),title=q[2],source=q[3],container_title=q[3])
        if q:=re.fullmatch(r"([가-힣]{2,4}(?:·[가-힣]{2,4})+)\. ("+_YEAR+r")\. “([가-힣 ]{3,59})\.” ([가-힣0-9 ]{5,66})\. ([가-힣]{2,6}: [가-힣]{3,24})\.",u):
            if not s and key(q[4])==t and q[2]==y:
                p["heading"]=q[1]
                return 34,dict(authors_raw=q[1],authors=q[1].split("·"),title=q[3],source=q[4].strip(),container_title=q[4].strip(),publisher=q[5])
        return
    if q:=re.fullmatch(r"([가-힣]{2,4})\. ("+_YEAR+r")\. ('[^']{4,48}'\.{3}[一-龥가-힣]+, [A-Z0-9\-]{2,19} [가-힣 ]{2,33}'[가-힣]{2,14}')\.” 『([가-힣 ]{3,13})』\s*("+_URL+r")\s*\(검색일: (\d{4,5}/\d{1,2}/\d{1,2})\)\.",u):
        if (q[2]==y and key(q[1]+q[2]+q[3].split(",")[0])==a and key(q[4])==t and not s and
                _url(r,p,q[5])):
            p["heading"]=q[1];p["unpaired_marker"]="”";p["access_date"]=q[6]
            return 15,dict(_credit(q[1]),title=q[3],source=q[4].replace(" ",""))
    if q:=re.fullmatch(r"([가-힣]{2,12}(?: \d{1,3})?)\. ("+_YEAR+r")\. ([가-힣]{2,7}, \d{4}년 [가-힣0-9 ]{6,91})\. 보도자료 *\(("+_YEAR+r"/\d\d/\d\d)\.?\)",u):
        if (q[2]==y==q[4][:4]and key(q[1]+y+q[3].split(",")[0])==a and not s and
            key(q[3]).endswith(t.removesuffix("보도자료"))and t.endswith("보도자료")):
            p["heading"]=q[1];p["citation_date"]=q[4]
            return 18,dict(_credit(q[1]),title=q[3],source="보도자료")
    if q:=re.fullmatch(r"([가-힣 ]{3,32}) \(("+_YEAR+r"[a-z]?)\.(\d\d\.\d\d)\.\)\. (“[^“”]{7,86}” [가-힣 ]{5,66}) \[보도자료\]\. ("+_URL+r")",u):
        if (q[2][:4]==y and key(q[1])==a and key(q[4].split("”")[0])==t and
                t+s==key(q[4]+"보도자료"+q[5])and _url(r,p,q[5])):
            p["citation_date"]=q[2]+"."+q[3];return 21,dict(title=q[4],source="보도자료")
    if q:=re.fullmatch(r"(\d{1,3})\. ([가-힣]{2,5})\. \(("+_YEAR+r"\.\d\d\.\d\d)\.\)\. (“[^“”]{4,52}”\.{3} [가-힣0-9 ]{3,48}‘[가-힣 ]{2,28}’)\. ([가-힣]{2,13})\. ("+_URL+r")",u):
        if (str(r.get("num"))==q[1]and a==key(q[2])and y==q[3][:4]and t==key(q[4].split("”")[0])and
                t+s==key(q[4]+q[5]+q[6])and _url(r,p,q[6])):
            p["citation_date"]=q[3];return 22,dict(title=q[4],source=q[5])
    if q:=re.fullmatch(r"(\d{1,3})\. ([가-힣]{2,5}), ("+_YEAR+r"), ([가-힣 ]{6,45}, [가-힣 \d]{5,50}\(\d{1,3}(?:\.\d)?%\) “([^“”]{5,44})”), (\d{1,2}월 \d{1,2}일), ([가-힣]{2,17}), ("+_URL+r")",u):
        if (str(r.get("num"))==q[1]and key(q[2])==a and q[3]==y and key(q[5])==t and
                key(q[6]+q[7]+q[8])==s and _url(r,p,q[8])):
            p["citation_date"]=q[3]+" "+q[6];return 23,dict(title=q[4],source=q[7])
    if q:=re.fullmatch(r"([A-Z][A-Za-z0-9\-]{1,32}\.[a-z]{2,8})\. \(("+_YEAR+r")\)\. ([A-Z][A-Za-z0-9 :\-]{4,72}, [a-z ]{3,84}) (\[\d{1,3}\])\. Retrieved (\d{1,2} [A-Z][a-z]{2,9} ("+_YEAR+r"))\.",u):
        if (q[2]==y==q[6]and a==key(q[1]+y+q[3].split(",")[0])and not s and
                key(q[3].split(",")[1]+q[4]+"Retrieved"+q[5])==t+y):
            p["heading"]=q[1];p["access_date"]=q[5];p["separate_note"]=q[4]
            return 32,dict(_credit(q[1]),title=q[3],source=q[1])
    b=lines._body(r,p)
    if not b:return
    if q:=re.fullmatch(r'“([A-Z][A-Za-z ]{5,83}, "[A-Z][A-Za-z ]{4,49}" [A-Za-z ]{6,106}) (\[N\])\.” ([A-Z][A-Za-z ]+ (?:News|Times|Post))\((\d+ 월 \d+ 일), (\([A-Z]\d+\))\.',b):
        if t==key(q[1].split(",")[0])and key(b)==t+s:
            p["citation_date"]=q[4];p["separate_note"]=q[2]+" "+q[5];p["unpaired_marker"]="("
            return 12,dict(title=q[1],source=q[3])
    if q:=re.fullmatch(r"“([A-Z][^“”]{5,82}“[^“”]{3,48}\.” [a-z][a-zA-Z0-9 ’-]{9,117})\.” ((?:[a-z0-9-]+\.){2,5}[a-z]{2,6}/\S{6,134}) \(Accessed: ("+_YEAR+r"/\d\d/\d\d)\)\.",b):
        if key(q[1].split("”")[0])==t and t+s==key(b):
            p["access_date"]=q[3];p["access_locator"]=q[2]
            return 13,dict(title=q[1],source=q[2].split("/")[0])
    if q:=re.fullmatch(r"([A-Z][a-zA-ZÀ-ž ]{4,55}‘[a-zA-ZÀ-ž]+, [a-zA-ZÀ-ž]+’ [A-Za-zÀ-ž ]{11,98}\?)“ ("+_URL+r") \(Accessed: ("+_YEAR+r"/\d\d/\d\d)\)\.",b):
        if t==key(q[1].split(",")[0])and key(b)==t+s and _url(r,p,q[2]):
            p["access_date"]=q[3];p["unpaired_marker"]="“"
            return 14,dict(title=q[1],source=q[2].split("/")[2])
    if q:=re.fullmatch(r"([가-힣]{2,4} “([^“”]{5,85})\.”) 보도자료 \(("+_YEAR+r"/\d\d/\d\d)\)\.",b):
        if key(q[2])==t and s==key("보도자료"+q[3])and q[3][:4]==y and re.fullmatch(r"[가-힣]{3,15}",a):
            p["citation_date"]=q[3];return 17,dict(title=q[1],source="보도자료")
    if q:=re.fullmatch(r"([가-힣 ]{4,42}, [가-힣 ]{9,96}), ([가-힣]{2,14}웹진) (\d{1,2}월), \(("+_URL+r"), 자료검색일 ("+_YEAR+r"\.\d{2}\.\d{2})\.\)",b):
        if key(q[1])==t+s and s and _url(r,p,q[4]):
            p["access_date"]=q[5];p["separate_note"]=q[3];return 19,dict(title=q[1],source=q[2])
    if q:=re.fullmatch(r"(제\d{1,3}회 [가-힣0-9 ]{3,46}포럼⌜([가-힣0-9, ]{6,78})⌟포럼 자료집)\. ("+_URL+r") \(검색일: ("+_YEAR+r"\.\d{2}\.\d{2})\.\)",b):
        if t==key(q[2])and s.startswith("포럼자료집")and _url(r,p,q[3]):
            p["access_date"]=q[4];return 20,dict(title=q[1],source=r["authors_raw"])
    if q:=re.fullmatch(r"([A-Z][A-Za-zÀ-žß ]{7,47}\. [A-Z][A-Za-zÀ-žß ]{4,38}, [A-Za-zÀ-žß ]{4,43}\. [A-Z][A-Za-zÀ-žß ]+ ("+_YEAR+r")-\d{4} [A-Za-zÀ-žß ,()\/\d\-]{19,168}\([A-Z]{2,8}\))\. ("+_URL+r") \(Zugriff am (\d\d\.\d\d\."+_YEAR+r")\)\.",b):
        if (t==key(q[1].split(",")[0])and q[2]==y and key(q[1]).startswith(t+s)and s and
                key(q[1]).endswith(a[-3:])and _url(r,p,q[3])):
            p["access_date"]=q[4];return 24,dict(title=q[1],source=r["authors_raw"])
    if q:=re.fullmatch(r"(([A-ZÀ-Ž]{2,10})-[A-Za-zÀ-žß]+ \d{4}[–-] ?("+_YEAR+r")\. [A-Za-zÀ-žß]{2,26}, [A-Za-zÀ-žß -]{9,117})\. ("+_URL+r") \(Zugriff am (\d\d\.\d\d\."+_YEAR+r")\)\.",b):
        if (t==key(q[1].split(",")[0])and y==q[3]and a.endswith(key(q[2]))and _url(r,p,q[4])):
            p["access_date"]=q[5];return 25,dict(_credit(r["authors_raw"]),title=q[1].replace("– ","–"),source=r["authors_raw"])
    if q:=re.fullmatch(r"([A-Z][a-zA-Z ]{6,63}, [a-z][A-Za-z ]{3,45}, [A-Z][a-z]{2,28})\. Retrieved from ("+_URL+r")",b):
        if (key(q[1].rsplit(",",1)[0])==t and s==key(b)and
                re.match(r"^(?:Ministry|Department|Office) of ",r["authors_raw"])and _url(r,p,q[2])):
            return 26,dict(_credit(r["authors_raw"]),title=q[1],source=r["authors_raw"])
    if q:=re.fullmatch(r"([가-힣0-9 ]{7,77}, [가-힣0-9 ]{5,59}\d+%)\. <(보도자료)>\. (("+_YEAR+r")년 \d{1,2}월 \d{1,2}일)\.",b):
        if t==key(q[1].split(",")[0])and q[4]==y and key(b)==t+s:
            p["citation_date"]=q[3];return 27,dict(title=q[1],source=q[2])
    if q:=re.fullmatch(r"([A-Z][A-Za-z ]{12,115}, ("+_YEAR+r") \(\d{4}년도[가-힣 ]{4,67}\))\.",b):
        if t+s==key(q[1])and q[2]==y and r.get("num")and re.fullmatch(r"[A-Z]{2,9}",r["authors_raw"]):
            return 28,dict(title=q[1],source=r["authors_raw"])
    if q:=re.fullmatch(r'“([^“”]{3,57})” (\([A-Z][A-Za-z ]{4,83}\))\. ([A-Z][a-z]{2,10} \d{1,2})\.',b):
        if key(q[1])==t and key(q[2]+q[3])==s and re.fullmatch(r"[A-Z][a-z]+ [A-Z][a-z]+",r["authors_raw"]):
            p["citation_date"]=q[3];return 29,dict(title=q[1]+" "+q[2],source=r["authors_raw"])
    if q:=re.fullmatch(r'“([^“”"]{4,71}\.{3}[A-Z0-9 ]{0,11}"[^“”"]{4,53})”, (\d{1,2}\.\d{1,2})\.',b):
        if (key(q[1].split('"')[0])==t and t+s==key(b)and re.fullmatch(r"[가-힣A-Z]{3,14}",r["authors_raw"])
            and 1<=int(q[2].split(".")[0])<=12 and 1<=int(q[2].split(".")[1])<=31):
            p["citation_date"]=q[2];p["unpaired_marker"]='"'
            return 31 if ","in q[1]else 30,dict(title=q[1],source=r["authors_raw"])
    if q:=re.fullmatch(r"([A-Z][a-zA-Z0-9 $’'\-]{5,146})\. ([A-Z][A-Za-z ]{4,41})\. Retrieved ([A-Z][a-z]+ \d{1,2}, \d{4}), from",b):
        if (r.get("grammar")=="italic"and not r.get("num")and key(q[2])==t and s.startswith(key(q[1]+q[2]))):
            p["access_date"]=q[3];p["continued_address"]=True
            return 35,dict(title=q[1],source=q[2])


def _address_following(f,r,p):
    n=p["page"];c=p["column"];rows=p["rows"];size=rows[0]["size"]
    if not (n<f.count and len(f.at(n)["columns"])==len(f.at(n+1)["columns"])==1 and
            f.column(n,c)[0][-1]==rows[-1]and len(rows)>1):return
    col=f.column(n+1,c)[0]
    if len(col)<3:return
    start=0
    if re.match(r"^\d+ [A-Z][A-Z ,&]* \d{4}$",col[0]["text"])and col[0]["font"]!=rows[-1]["font"]:start=1
    if not col[start]["text"].startswith(("http://","https://")):return
    oldleft=rows[0]["box"][0];indent=rows[1]["box"][0]
    if not 1.1*size<indent-oldleft<5*size:return
    band=[]
    for u in col[start:start+6]:
        if abs(u["box"][0]-indent)>.64*size:break
        if abs(u["size"]-size)>.7 or u["baseline"]>.4*f.at(n+1)["height"]:return
        if band and not .55*size<u["baseline"]-band[-1]["baseline"]<2*size:return
        if not re.fullmatch(r"[\w./:\-#%&?=]+",u["text"]):return
        band.append(u)
    if not (band and start+len(band)<len(col)):return
    following=col[start+len(band)]
    if abs(following["box"][0]-oldleft)>.6*size or not re.search(r" \("+_YEAR+r"\)\.",following["text"]):return
    url=''.join(t["text"]for t in band)
    votes=f.ocr(n+1,key(url))
    if len(votes)<2 or f.locate(n+1,key(url))!=(c,start,start+len(band)-1,0,0):return
    p.update(access_locator=url,last_page=n+1,tail=band,first_page=n,first=p.pop("rows"),
        ocr_first=p["ocr"],ocr_tail=votes,full_text=p["full_text"]+" "+url,second_part=url,
        style="page",next_header=following)
    return True

def _spelling(f,r,p):
    loc=p.get("access_locator")
    if not loc or p.get("tail"):return
    fresh="".join("".join(row["text"].split())for row in p["rows"])
    old=(p.get("printed_address")or{}).get("raw")
    raw="".join(old.split()).rstrip(".,")if old else ""
    candidates={loc}
    if raw and key(raw)==key(loc):candidates.add(raw)
    if len(candidates)==1 and loc in fresh:return
    marks={}
    for address in sorted(candidates):
        marks[address]={"print":address in fresh,"ocr":[ch for ch,items in f.words(p["page"]).items()
            if address in "".join("".join(t.split())for uid,t in items)]}
    p["printed_address"]=dict(p.get("printed_address")or{},readings=marks)
    if raw in marks and not marks[loc]["print"]and marks[raw]["print"]and marks[raw]["ocr"]:p["access_locator"]=raw


NAMES+=("print_net_label_in_credit","print_net_work_on_home_page",
      "print_net_catalogue_entry","print_net_group_repeated","print_net_name_in_brackets",
      "print_net_cjk_site_heading","print_net_resource_on_platform",
      "print_net_multiple_body_credit","print_net_directory_before_scope")
def _sites(r,p):
    if r.get("year")or r.get("title")or r.get("source")or r.get("num")or r.get("layout")!="url":return
    if r.get("grammar")!="unknown"or not r.get("authors_raw"):return
    q=re.fullmatch(r"(.{2,112}?)\s*\("+r"([^()]{1,43}? )?("+_URL+r"), 자료검색일 ("+_YEAR+r"\.\d ?\d\.\d ?\d)\.?\)\.?",p["full_text"])
    if not q:return
    name,qual,url,date=q.groups()
    if not (key(r["authors_raw"]).startswith(key(name))and key(r["authors_raw"]).endswith("자료검색일")and _url(r,p,url)):return
    p["access_date"]=date.replace(" ","");p["heading"]=name
    if qual and re.fullmatch(r"[가-힣]{2,19}홈페이지,? ",qual)and re.fullmatch(r"[가-힣]{3,22}(?:문학관|기념관)",name):
        site=qual.rstrip(", ")
        return 37,dict(_credit(site[:-4]),title=name,source=site)
    if qual:return
    if m:=re.fullmatch(r"([가-힣]{2,28}), ([가-힣]{3,23}-[가-힣]{3,21}),",name):
        return 38,dict(_credit(m[1]),title=m[2],source=m[1])
    if m:=re.fullmatch(r"([A-Z][A-Za-z ]{6,46}), ([A-Z][a-zA-Z: ]{4,72}), \1,",name):
        return 39,dict(_credit(m[1]),title=m[2],source=m[1])
    if m:=re.fullmatch(r"([A-Z]{2,9}) <([가-힣 0-9]{3,36})>",name):
        return 40,dict(_credit(m[1]),title=m[2],source=m[1])
    if m:=re.fullmatch(r"([一-龥ぁ-ヿ]{2,23}(?:府|県|サイト))[-–]([一-龥ぁ-ヿ0-9 ]{5,45})",name):
        return 42,dict(_credit(m[1]),title=m[2],source=m[1])
    if re.fullmatch(r"[A-Za-z0-9ぁ-ヿ一-龥⋅・ ]{4,65}",name)and re.search(r"[ぁ-ヿ]",name):
        # A page caption with no printed person: it is safe to read the
        # caption. Do not infer a byline or date from a domain name.
        p["unverified_byline"]=r["authors_raw"]
        return 41,dict(title=name)
    if m:=re.fullmatch(r"([가-힣]{4,19}) ([가-힣]{3,21}시스템)",name):
        return 43,dict(_credit(m[1]),title=m[2],source=m[1])
    if m:=re.fullmatch(r"([가-힣]{3,41})(?: )?(홈페이지)",name):
        if re.search(r"(?:재단|시청|군청|위원회|협회|연합회|센터|진흥원|기관|문학관|도서관)$",m[1]):
            return 36,dict(_credit(m[1]),title=name,source=m[1])
    if m:=re.fullmatch(r"([가-힣]{2,24}) (공식 블로그|전자도서관)",name):
        return 44,dict(_credit(m[1]),title=name,source=m[1])

NAMES+=("print_standard_title_in_byline","print_standard_in_series","print_statutory_short_title",
       "print_order_caption","print_report_after_division","print_project_label_before_report",
       "print_bilingual_edition","print_part_before_place","print_title_before_legal_place",
       "print_volume_after_legal_series","print_quoted_name_inside_book",
       "print_book_before_imprint_year","print_collection_before_edition",
       "print_series_after_book","print_title_and_second_imprint",
       "print_book_editor_after_heading","print_literal_after_in")
def _works(r,p):
    u=p["full_text"];a=key(r.get("authors_raw"));y=r.get("year");t=key(r.get("title"));s=key(r.get("source"))
    if not (a and y and t)or r.get("pages")or r.get("volume"):return
    if r.get("num")and r["style"]=="bracketed":
        if q:=re.fullmatch(r"\[(\d{1,3})\] ([A-Z0-9][A-Za-z0-9 -]{4,132} (?:Standard|Specification)), (([A-Z]{2,9}) [Ss]tandard), ([A-Z][A-Z0-9.\-]{3,38}), ("+_YEAR+r")\.",u):
            if str(r["num"])==q[1]and a==key(q[2])and t==key(q[3])and s==key(q[5])and y==q[6]and not r.get("issue"):
                p["heading"]=q[1]+q[2];p["separate_note"]=q[3]
                return 45,dict(_credit(q[4]),title=q[2],source=q[3]+", "+q[5])
        if q:=re.fullmatch(r"\[(\d{1,3})\] ([A-Z][A-Za-z ]{5,74} [–—] [A-Z][a-z -]{8,126}), (([A-Z]{2,8}) \d{3,8} Ed\. \d+\.\d+), ([A-Z][a-z]{2,9})\. ("+_YEAR+r")\.",u):
            if a==key(q[2])and q[1]==str(r["num"])and t==key(q[3])and s==key(q[5])and y==q[6]and not r.get("issue"):
                p["heading"]=q[1]+q[2];p["citation_date"]=q[5]+". "+q[6]
                return 46,dict(_credit(q[4]),title=q[2],source=q[3])
        if q:=re.fullmatch(r"\[(\d{1,3})\] ([A-Z][A-Za-z ]{4,61} Act), (By Law No\. (\d{3,7})), Released: ("+_YEAR+r")\.",u):
            if a==key(q[2])and str(r["num"])==q[1]and key(q[3])==t and s=="released"and r.get("issue")==q[4]and y==q[5]:
                p["unverified_byline"]=r.get("authors_raw");p["unverified_prior_locator"]={"issue":r["issue"]}
                return 47,dict(title=q[2],source=q[3])
        if q:=re.fullmatch(r"\[(\d{1,3})\] [A-Z]\.\s*[A-Za-z-]+, ([A-Z][A-Za-z ]{7,67}), ([A-Z][A-Za-z ]{8,109}), edited by ((?:[A-Z]\. ){1,3}[A-Z][a-z-]+)\. ("+lines._ADDRESS+r"), ("+_YEAR+r")\.",u):
            if (t==key(q[2])and str(r["num"])==q[1]and key(q[3])==s and y==q[6]and not r.get("issue")
                 and key(u).startswith(q[1]+a+t)):
                return 60,dict(container_title=q[3],editor=q[4],publisher=q[5])
        return
    if r.get("num"):return
    b=lines._body(r,p)
    if b:
        if q:=re.fullmatch(r'(Decision No\. (\d{1,6})/[a-zA-Z-]+ dated [A-Z][a-z]+ \d+, ('+_YEAR+r') on [a-zA-Z ]{5,72}"([^"]{3,63})")\.',b):
            if t==key(q[4])and q[3]==y and q[2]==r.get("issue")and not s:
                p["unverified_prior_locator"]={"issue":q[2]};p["old_source_is_title"]=r.get("source")
                return 48,dict(title=q[1],source=r["authors_raw"])
        if r.get("issue"):return
        if q:=re.fullmatch(r"([A-Z][a-z]+ (?:Division|Department)), (Article \d{1,3} [A-Z][A-Za-z0-9 '’\-]{15,142})\.",b):
            if t==key(q[1])and key(q[2])==s and " of "in r["authors_raw"]and re.fullmatch(r"[A-Z][A-Za-z ]{9,96}",r["authors_raw"]):
                return 49,dict(_credit(r["authors_raw"]),title=q[2],source=q[1])
        if q:=re.fullmatch(r"『([가-힣]{2,18}자료집)』 (\d{1,3})\. ([가-힣]{4,32}자료집)\. ([가-힣]{2,5}: [가-힣 ]{3,45})\.",b):
            if t==key(q[1])and s==key(q[2]+q[3]+q[4]):
                p["volume_label"]=q[2];return 51,dict(lines._mono(q[1]+" "+q[2]+". "+q[3],q[4]),volume=q[2])
        if q:=re.fullmatch(r"([A-Z][A-Za-z ]{6,87}, Pt\. (\d{1,3}), [A-Z][A-Za-z ]{5,55})\. ("+lines._ADDRESS+r")\.",b):
            if key(q[1]+q[3])==t+s and t.endswith("pt"+q[2]):
                p["volume_label"]="Pt. "+q[2];return 52,lines._mono(q[1],q[3])
        if q:=re.fullmatch(r"([A-ZÀ-Ž][a-zÀ-žß]{3,23}, [A-Z][a-zA-ZÀ-žß ]{3,38}‘[A-Z][A-Za-zÀ-žß -]{5,56}\?’)\. ("+lines._ADDRESS+r")\.",b):
            if t==key(q[1].split(",")[0])and t+s==key(q[1]+q[2]):return 55,lines._mono(q[1],q[2])
        if q:=re.fullmatch(r"([A-Z][a-zA-ZÀ-žß -]{8,90}\. [A-Z][a-zA-ZÀ-žß -]{6,89} \d{4})\. Band (\d+)\. ("+lines._ADDRESS+r")\.",b):
            if t==key(q[1])and s==key(b)and r.get("grammar")=="italic":
                p["volume_label"]="Band "+q[2]
                return 58,dict(source=q[3],volume=q[2],publisher=q[3])
        if q:=re.fullmatch(r"([A-Z][A-Za-z :,→\-]{15,148})\. ([A-Z][a-zA-Z ]+ series on [a-zA-Z ]{16,126}): ([A-Z][A-Za-z, &-]+, Inc\.)",b):
            if t==key(q[1])and s==key(b)and r.get("grammar")=="italic":
                return 59,dict(source=q[2],publisher=q[3])
        return

    if r.get("issue"):return
    if q:=re.fullmatch(r"([一-龥]{2,13})\. ([一-龥ぁ-ヿ]{5,47} 「([一-龥ぁ-ヿ]{5,47})」)\.\(("+_YEAR+r"年\d{1,2}月)\)",u):
        if a==key(q[1]+q[2].split(" ")[0])and t==key(q[3])and s==key(q[4])and q[4].startswith(y):
            p["citation_date"]=q[4];p["heading"]=q[1]
            return 50,dict(_credit(q[1]),title=q[2],source=q[1])
    if q:=re.fullmatch(r"([A-Z][A-Za-zÀ-žß-]{3,35}), ([A-Z][A-Za-zÀ-žß ]{4,45} \d{1,3}\. [A-Za-zÀ-žß ]{4,37}, [A-Z][A-Za-zÀ-žß, -]{12,146}\?), ([A-ZÀ-Ž][A-Za-zÀ-žß -]{3,29}) ("+_YEAR+r")\.",u):
        if a==key(q[1])and t==key(q[2].split(",")[0])and s==key(q[2].split(",")[1])and q[4]==y:
            p["publication_place"]=q[3];return 53,dict(title=q[2],source=q[3])
    if q:=re.fullmatch(r"([A-Z][A-Za-zÀ-žß-]{3,35}), ([A-Z][A-Za-zÀ-žß ]{4,45} \d{1,3}\. [A-Z]{2,9}, [A-Z][A-Za-zÀ-žß, -]{12,149}), Bd\. ([XIV]{1,6}), ("+_YEAR+r")\.",u):
        if a==key(q[1])and t==key(q[2].split(",")[0])and s==key(q[2].split(",")[1])and q[4]==y:
            p["volume_label"]="Bd. "+q[3];p["old_source_is_title"]=r["source"]
            return 54,dict(title=q[2],volume=q[3])
    if q:=re.fullmatch(r"([A-Z]\. [A-Za-zÀ-žß ]{3,44} Kommentar [A-Za-zÀ-žß ]{8,106}), Buch (\d{1,2}), ([A-Z][A-Za-zÀ-žß ]{8,95}), ([A-Z][A-Za-zÀ-žß -]{3,62}), ("+_YEAR+r")\.",u):
        if key(q[1])==a and key("Buch"+q[2])==t and key(q[3])==s and q[5]==y:
            p["unverified_byline"]=r["authors_raw"];p["volume_label"]="Buch "+q[2]
            return 56,dict(lines._mono(q[1]+", Buch "+q[2]+", "+q[3],q[4]),volume=q[2])
    if q:=re.fullmatch(r"([A-Z][A-Za-zÀ-žß ]{1,31}Kommentar [A-Za-zÀ-žß ]{2,77}), ((?:Bd\.|Band) (\d+)\. [A-Za-zÀ-žß -]{4,119}), (\d{1,2}\. Auflage), ([A-Z][A-Za-zÀ-žß. -]{3,43}), ("+_YEAR+r")\.",u):
        if key(q[1])==a and t==key(q[2])and s==key(q[4])and q[6]==y:
            p["unverified_byline"]=r["authors_raw"];p["separate_note"]=q[4]
            return 57,dict(lines._mono(q[1]+", "+q[2],q[5]),volume=q[3])

def _foreign(r,p):
    # In: followed by a sentence in lowercase is editorially unusual.
    # Keep that full printed second section with the actual journal,
    # in source; never supply a word to change the printed reading.
    if ((r.get("confidence")or{}).get("source")!="regex"or r.get("style")!="authoryear"or
       not r.get("pages")or r.get("issue")or r.get("volume")or not r.get("authors_raw")or not r.get("title")):return
    b=lines._body(r,p)
    if not b or not b.count(". In: ")==1:return
    q=re.fullmatch(r"([A-Z][A-Za-z ‐\-]{12,146})\. In: ([a-z]+: [a-z ,\-]{8,95}\. [A-Z][a-zA-Z -]{6,44}) (\d{1,2}), ("+lines._RANGE+r")\.",b)
    if (not q or key(q[4])!=key(r["pages"])or key(b)!=key(r["title"])+key(r["source"])+key(q[4])or
        not key(r["title"]).startswith(key(q[1]+"In"))or not key(r["source"]).endswith(q[3])):return
    names=re.split(r"; | & ",r["authors_raw"])
    if len(names)<3 or not all(re.fullmatch(r"[A-Z][A-Za-z'-]{2,28}, [A-Z](?:\. [A-Z])?\.?",n)for n in names):return
    p["separate_note"]="In:";p["preserved_source_note"]=q[2]
    return 61,dict(title=q[1].replace("‐ ","‐"),source=q[2],volume=q[3],authors=names)

def _possible(r):
    if (not r.get("uid")or r.get("style")not in ("numbered","bracketed","authoryear")or
        not isinstance(r.get("page"),int)or not r.get("raw")or len(r["raw"])>1010 or
        r.get("num")and not str(r["num"]).isdecimal()or r.get("manual")or r.get("source_review")or
        r.get("printed_structure")or (r.get("volume")and "[cited "not in r["raw"])or r.get("doi")or r.get("container_title")or
        r.get("publisher")or r.get("editor")or not all(not isinstance(r.get(k),(list,dict))for k in _FIELDS)):return
    if r.get("year")and not isinstance(r["year"],str):return
    if (r.get("confidence")or{}).get("source")=="regex":
        return (r.get("pages")and ". In: "in r["raw"]and ";"in r["raw"]or
                r.get("layout")=="url"and "Zugriff am "in r["raw"]and r.get("year")and r.get("title"))
    if (r.get("confidence")or{}).get("source")!="layoutx_region"or r.get("pages"):return
    return ((r.get("title")and r.get("year")and
            (r.get("layout")=="url"or r.get("grammar")=="quoted"or "Pt."in r["raw"]or "?<"in r["raw"]or re.search(r"https?:|Accessed:|Retrieved |자료|[Ff]orum|\b(?:[Ss]tandard|Act|Decision|Division|Buch|Kommentar|Auflage|Pt\.|Band|Bd\.|edition|Ed\.|series|edited by)\b|[?]’|「|“|⌜|기준|\. \S+, \d{4} |년도|—|\d+\. [A-Za-zÀ-žß]+",r["raw"])))
            or not r.get("title")and "자료검색일"in r["raw"]and "http"in r["raw"])

def _evaluate(f,items,i):
    r=items[i]
    if not _possible(r):return
    p=intact._physical(f,r,predicate=False,empty_heading=True)
    if not p:return
    if r["confidence"]["source"]=="regex":
        choices=(_foreign,)if r.get("pages")else (_news,)
    elif r.get("volume"):choices=(_vancouver,)
    else:choices=(_vancouver,_available,_sites,_news,_works)
    for fn in choices:
        copy=dict(p)
        if not (pair:=fn(r,copy)):continue
        k,x=pair
        if copy.get("continued_address")and not _address_following(f,r,copy):continue
        _spelling(f,r,copy)
        if not (patch:=intact._verify(items,i,copy,k,x)):continue
        copy.update(expected=x,mode="print_media",comparison="imprint_and_access_syntax")
        return NAMES[k],patch,copy

def route(f,items):
    if not getattr(f,"read_units",None):return {}
    if not hasattr(f,"printed_resources"):f.printed_resources={}
    sig=tuple((r.get("uid"),r.get("style"),r.get("page"),r.get("raw"),r.get("num"),r.get("et_al"),
        tuple(repr(r.get(k))for k in _FIELDS+("authors","layout","grammar")),
        bool(r.get("manual")),bool(r.get("source_review")),bool(r.get("printed_structure")),
        (r.get("confidence")or{}).get("source"))for r in items)
    if sig not in f.printed_resources:
        f.printed_resources[sig]={i:v for i in range(len(items))if (v:=_evaluate(f,items,i))}
    return f.printed_resources[sig]

