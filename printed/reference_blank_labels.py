"""Recovery of short titles. Length never supplies evidence on its own:
every positive path requires complete, independently delimited fields.
"""
import re
from printed.reference_pages import key,plain
NAMES=("blank_short_city","blank_one_letter","blank_quoted_city","blank_short_degree",
       "blank_short_chapter","blank_short_translation","blank_short_standalone",
       "blank_short_institution","blank_short_series","blank_short_collection",
       "blank_short_editor","blank_quoted_url","blank_portal_and_path",
       "blank_press_declaration","blank_annual_heading","blank_dates_in_title",
       "blank_dated_web_release","blank_agency_release","blank_notice_meeting",
       "blank_triple_nouns","blank_period_headline","blank_parenthetic_report")
_CITY=r"[가-힣一-龥]{2,8}:\s*[가-힣一-龥 A-Za-z]{2,45}"
_BOOK=r"[『\uf000\U000f0854]"
_END=r"[』\uf000\U000f0855]"
_OTHER=("pages","issue","volume","publisher","container_title","doi","editor","notice_no")

def _sole(r,*keep):
    return not any(r.get(k)for k in _OTHER if k not in keep)

def _change(r,p,n,**x):
    if not x.get("title")or not key(x['title']):return
    if any(not key(v)or key(v)not in key(p["full_text"])for k,v in x.items()if k!="authors"):return
    if x.get("authors")and not all(key(a)in key(x["authors_raw"])for a in x["authors"]):return
    p.update(expected=x,comparison="vacant_printed_title")
    return NAMES[n],{k:v for k,v in x.items()if k=="authors"or key(v)!=key(r.get(k))}

def _initial(r,p):
    text=p["full_text"];a=key(r.get("authors_raw"));s=key(r.get("source"));y=r["year"]
    if not _sole(r,"pages"):return
    m=re.fullmatch(r"([^“『\d]{2,48}?)[.]\s*(\d{4})([a-z]?)[.]\s*([『“])([^”』“『]{1,36})[”』][.]?\s*(.+)",text)
    if not m or m[2]!=y or a and a!=key(m[1]):return
    by=m[1];title=m[5].rstrip(". ");tail=m[6].rstrip(". ")
    if not (1<=len(key(title))<=19 and key(title)in key(text)):return
    if s and s!=key(title+tail):return
    if m[4]=="『"and "』"not in text or m[4]=="“"and "”"not in text:return
    if not m[3]and not r.get("pages")and re.fullmatch(_CITY,tail)and re.fullmatch(r"[가-힣]{2,11}",by):
        if m[4]=="『"and len(key(title))==2 and not a and not r.get("authors")and not s:
            return _change(r,p,0,title=title,authors_raw=by,authors=[by],publisher=tail)
        if m[4]=="『"and len(key(title))==1 and a and s:
            return _change(r,p,1,title=title,source=tail)
        if m[4]=="“"and s and a and m[5].endswith(".")and len(key(title))>=3:
            return _change(r,p,2,title=title,source=tail)
    if m[4]!="“"or not m[5].endswith(".")or not a or not s:return
    if len(key(title))>=3 and not r.get("pages")and re.fullmatch(r"[一-龥]{2,16}大学[硕博]士学位论文",tail):
        return _change(r,p,3,title=title,source=tail)
    if (a and r.get("pages")and not m[3]and len(key(title))>=4 and
         (b:=re.fullmatch(r"In ([A-Z][^.,]{8,64})[.] ([A-Z][^.,]{5,70}(?:Company|Publishing|Press)),\s*(\d+[-–]\d+)",tail))
         and key(r["pages"])==key(b[3])):
        return _change(r,p,4,title=title,source=b[1],container_title=b[1],publisher=b[2])
    # The URL may contain Korean or wrapped tokens. Keep the existing literal
    # address and access note. No URL characters or escapes are generated.
    if r.get("pages")or len(key(title))<3 or r.get("layout")!="url":return
    old=re.fullmatch(r'“[^”]+”\s*(.+)',plain(r['source']))
    if not old or key(old[1])!=key(tail):return
    actual=old[1]
    match=re.fullmatch(r"(?:(?P<portal>[가-힣]{4,18})[.]\s*)?(?P<address>https?://[^()]{5,280})\s*\(\s*(?:최\s*종\s*)?검색일\s*:?\s*\d{4}[./]\s*\d{1,2}[./]\s*\d{1,2}\s*\)[.]?",actual)
    if not match or "http"in match["address"][5:]:return
    if not (len(p["ocr"])>=2 and key(match["address"])in key(text)):return
    p["access_locator"]=match["address"].strip()
    if m[3]:p["printed_year_suffix"]=m[3]
    return _change(r,p,12 if match["portal"]else 11,title=title,source=actual)

def _end(r,p):
    text=p["full_text"];a=key(r.get("authors_raw"));s=key(r.get("source"));y=r["year"];w=key(r.get("publisher"))
    if not a or not r.get("authors")or not y:return
    if m:=re.fullmatch(r"([^,]{2,24}),\s*"+_BOOK+r"([가-힣一-龥]{1,2})"+_END+r"\s*,?\s*(.*?)(?:,\s*)?(\d{4})[.]?",text):
        if key(m[1])!=a or m[4]!=y or s or not _sole(r,"publisher"):return
        title=m[2];tail=m[3].strip(" ,")
        if (w and (t:=re.fullmatch(r"([가-힣]{2,6})\s*옮김,\s*("+_CITY+r")",tail))
                  and key(t[2])==w):
            p["translator_statement"]=t[1]
            return _change(r,p,5,title=title)
        if w and key(tail)==w and re.search(r"(?:출판부|출판사|출판원)$",tail):
            return _change(r,p,7,title=title)
        if not tail and not w and re.search(r"(?:장로회|위원회|협의회|연합회|학회)$",m[1]):
            return _change(r,p,6,title=title)
        if (not w and re.fullmatch(r"[一-龥]{2,6}\s*主編",m[1])and
             (m2:=re.fullmatch(r"([上中下]),\s*("+_CITY+r")",tail))):
            p["volume_label"]=m2[1]
            return _change(r,p,10,title=title+" "+m2[1],publisher=m2[2])
    if (w and _sole(r,"publisher","volume","container_title")and r.get("volume")
           and r.get("container_title")and s and s==key(r["container_title"])and
           (m:=re.fullmatch(r"([^,]{2,12}),\s*「([가-힣]{2})」,\s*"+_BOOK+r"(.+?\(제(\d+)권 [^()]+\))"+_END+r",\s*("+_CITY+r"),\s*(\d{4})[.]?",text))
           and a==key(m[1])and s==key(m[3])and m[4]==r["volume"]and w==key(m[5])and y==m[6]):
        return _change(r,p,8,title=m[2])
    if (w and not s and _sole(r,"publisher")and len(p["ocr"])>=3 and
        (m:=re.fullmatch(r"([^,]{2,12}),\s*「([가-힣]{2})」,\s*([^「『」』]+?),\s*([가-힣]{3,20}),\s*(\d{4}),\s*(\d{1,4})쪽[.]?",text))
        and a==key(m[1])and w==key(m[4])and y==m[5]and m[2]in m[3]):
        named=re.findall(r"『([^』]+)』",plain(r['raw']))
        if len(named)==2 and named[0]==m[2]and key(named[1])==key(m[3]):
            return _change(r,p,9,title=m[2],source=named[1],container_title=named[1],pages=m[6])
    if (not s and _sole(r)and (m:=re.fullmatch(
         r"([一-龥]{2,9}),\s*(\d{4}),\s*"+_BOOK+r"([가-힣一-龥]{3,32}(?:연보|통계|年報|統計)\((\d{4})\))"+_END+r"[.]?",text))
          and m[4]==y and m[2]!=y and key(m[1])==a and 0<int(m[2])-int(y)<10):
        p["reference_period"]=y
        return _change(r,p,14,title=m[3],year=m[2])
    if (_sole(r,"pages")and not s and r.get("pages")and (m:=re.fullmatch(
           r"([가-힣]{3,19}(?:연구원|협회|위원회)),\s*『(.{4,52}\((\d{4})[~–-](\d{4})\))』\(\1,\s*(\d{4})\)[.]?",text))
          and key(m[3]+m[4])==key(r["pages"])and y==m[5]and a==key(m[1]+m[2].split(m[3])[0]+m[3])):
        p["range_inside_book"]=r["pages"]
        p["unverified_prior_locator"]=dict(pages=r["pages"])
        return _change(r,p,15,title=m[2],authors_raw=m[1],authors=[m[1]],source=m[1])

def _other(r,p):
    text=p["full_text"];a=key(r.get("authors_raw"));s=key(r.get("source"));y=r["year"]
    if not a or not r.get("authors")or not y:return
    if (not s and _sole(r,"pages")and r.get("pages")and r.get("layout")=="url"and
        (m:=re.fullmatch(r"([가-힣]{2,15}(?:부|청|처|원))[.]\s*\((\d{4})[a-z]?\)[.]\s*"
            r"([가-힣][가-힣 ]{2,36}\((\d{4})[~-](\d{4})\))\s*(보도자료)[.]\s*"
            r"(https?://[a-zA-Z\d.\-]+/[^\s()]+(?:\s+\d+[^\s()]*)?)"
            r"\((배포일자:\s*\2[.]\d{1,2}[.]\d{1,2}[.]?)\)[.]?",text))
        and a==key(m[1])and y==m[2]and int(m[4])<int(m[5])and key(m[4]+m[5])==key(r["pages"])
        and len(p["ocr"])>=3 and not re.search(r"(?<!\d)\s",m[7])):
        # Keep a year range already present in the legacy pages slot for
        # backwards compatibility. Do not interpret it as physical pages.
        p.update(range_inside_book=r["pages"],unverified_prior_locator=dict(pages=r["pages"]),
                 separate_note=m[8],access_locator=re.sub(r"(?<=\d)\s+(?=\d)","",m[7]))
        return _change(r,p,16,title=m[3],source=m[6])
    if not _sole(r):return
    if (not s and (m:=re.fullmatch(r"([가-힣]{2,16}(?:부|청|처|위|원))[.]\s*\((\d{4})[a-z]?\)[.]\s*(\2년 [^()]+?)\s*보도자료\((\2[.]\d{1,2}[.]\d{1,2}[.]?)\)[.]?",text))
           and a==key(m[1])and y==m[2]):
        p["separate_note"]=re.search(r"보도자료\([^()]+\)",text)[0]
        return _change(r,p,13,title=m[3])
    if (not s and (m:=re.fullmatch(r"([가-힣]{2,16}(?:일?보|뉴스|신문))[.]\s*(\d{4})[.]\s*(.{14,128})[.]\s*보도자료\((\2/\d{1,2}/\d{1,2})\)[.]?",text))
        and a==key(m[1])and y==m[2]and not re.search(r"https?://",m[3])):
        p["separate_note"]=re.search(r"보도자료\([^()]+\)",text)[0]
        # Dots within an unquoted newspaper heading can represent a printed
        # ellipsis or a shortened release. The complete line stays a reading.
        if re.search(r"[.]{3}|…",m[3]):p["undelimited_release"]=True
        return _change(r,p,13,title=m[3])
    if (not s and (m:=re.fullmatch(r"([가-힣]{2,15}(?:센터|연구소|연구원|위원회))\s*\((\d{4})\)\s*(\1\s*연차보고서\s*\2)[.]?",text))
             and a==key(m[1])and y==m[2]):
        return _change(r,p,17,title=m[3])
    if (not s and (m:=re.fullmatch(r"([^(),]{2,19})\s*\((\d{4})\)[.]\s*<([^<>]{5,46}(?:토론회|간담회|학술대회|세미나))>\s*\((\2[.]\s*\d+[.]\s*\d+[.]?)\)[.]?",text))
             and a==key(m[1])and y==m[2]):
        p["separate_note"]=m[4]
        return _change(r,p,18,title=m[3])
    if (s and (m:=re.fullmatch(r"([가-힣]{2,5})\s*\((\d{4})\)[.]\s*([가-힣]{2,9},\s*([가-힣]{2,9}),\s*[가-힣]{2,9})[.]\s*("+_CITY+r")[.]?",text))
             and a==key(m[1])and y==m[2]and s==key(m[4])):
        return _change(r,p,19,title=m[3],source=m[5])
    if (s and (m:=re.fullmatch(r"([가-힣]{2,8})\((\d{4})\),\s*(.{8,110}“[^”]+”),\s*([가-힣]{2,12}(?:신문|방송|경제|일보))\s+(\d{1,2}월\s*\d{1,2}일)[.]?",text))
             and a==key(m[1])and y==m[2]and s==key(m[3]+m[4]+m[5])):
        p["separate_note"]=m[5]
        return _change(r,p,20,title=m[3],source=m[4])
    if (s and (m:=re.fullmatch(r"([가-힣]{2,9}(?:신문|일보))\((\d{4})([.]\s*\d+[.]\s*\d+[.]?)\),\s*([^?!()]{6,72})[.]?",text))
             and a==key(m[1])and y==m[2]and s==key(m[4])and not re.search(r"미상|누락",m[4])):
        p["separate_note"]=m[2]+m[3]
        return _change(r,p,21,title=m[4].rstrip("."),source=m[1])

def propose(r,p):
    if (r.get("title")or not r.get("year")or not re.fullmatch(r"\d{4}",r['year'])or r.get('num')
          or key(r["raw"])!=key(p["full_text"]) or r.get("manual")or r.get("source_review")):return
    return _initial(r,p)or _end(r,p)or _other(r,p)

