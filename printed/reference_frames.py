"""Bibliographic clauses with independent markers for heading, year and source."""
import re
from printed.reference_pages import key, plain

NAMES=("serial_range_in_heading","report_range_before_identifier","report_year_in_name",
       "identifier_after_inner_quote","issue_after_enumerated_heading","book_inside_book",
       "quote_before_retrieved_source","heading_with_date_in_byline",
       "year_between_two_headings","italic_section_after_colon","remnant_in_serial",
       "reported_decimal_in_series","numbered_inner_question")


def _emit(row,rule,title,src,raw,**changes):
    from printed.reference_interior import _changes
    from printed.complete_references import title_ok
    old=key(row.get("title"))
    t=title.strip(" .")
    h=key(t)
    if (not title_ok(t) or len(h)>320 or len(old)<3 or len(old)+2>len(h)
            or h.count(old)!=1 or h not in key(raw) or key(src) not in key(raw)
            or t.count('"')%2 or re.search(r"\ufffd|[|]|[A-Z]\.\s+[A-Z][.]|[.]\s+[가-힣]{2,5}\s*[(]",t)
            or any(row.get(k) and key(row[k])!=key(s)for k,s in changes.items()if k in ("volume","issue","pages"))):
        return
    return NAMES[rule],_changes(row,t,src,**changes),raw


def _dated(row,b,raw):
    old=key(row["title"])
    m=re.fullmatch(r'([^,]+,\s*((?:18|19|20)\d{2})[-–~]((?:18|19|20)\d{2}))\.\s*'
                   r'([가-힣· ]{3,42})(\d{1,3}),\s*(\d+[-–]\d+)\.?',b)
    if m and m[2]<m[3]<=row["year"] and key(m[1].split(",")[0])==old:
        return _emit(row,0,m[1],m[4],raw,volume=m[5],pages=m[6])
    m=re.fullmatch(r'([^.,]+,\s*((?:18|19|20)\d{2})[-–~]((?:18|19|20)\d{2}))\.\s*'
                   r'([A-Z][A-Za-z ]+Report [A-Z]{1,5}\s*\d{3,8})\.?',b)
    if m and m[2]<m[3]<=row["year"] and key(m[1].split(",")[0])==old:
        return _emit(row,1,m[1],m[4],raw)
    m=re.fullmatch(r'([^,]{2,80}(?:[(]\d+[)])?,\s*[^,]{5,93}),\s*'
                   r'([一-龥ぁ-んァ-ヶー・가-힣 ]{2,41}(?:紀要|論集|학회지))\s*(\d{1,3}),\s*(\d+[-–]\d+)\.?',b)
    if (m and re.search(r"\(\d+\),",m[1]) and key(m[1].split(",")[0])==old):
        return _emit(row,4,m[1],m[2],raw,volume=m[3],pages=m[4])
    m=re.fullmatch(r'(About [A-Z][A-Za-z-]{3,27}|[A-Z]{2,9} Transcript: [^.]{5,134})\.\s*'
                   r'\*([A-Z][A-Za-z-]{2,26})\*\. Retrieved [A-Z][a-z]+ \d{1,2}, \d{4},\s*from:?\s+https?://\S+',raw[raw.find("). ")+3:])
    if m and old==key(m[2]) and old in key(m[1]) and key(b).startswith(key(m[1])):
        return _emit(row,6,m[1],m[2],raw)
    m=re.fullmatch(r'([A-Z][A-Za-z ]+,\s*'+row["year"]+r',\s*\d{1,3}[.]\s*[A-Z][A-Za-z ]+)\.\s*출처:\s*(https?://.+?)(?:\(검색일.*|$)',b)
    if m and key(m[1].split(",")[0])==old and m[1].split(",")[0].endswith(("Report","Bulletin","Series")):
        return _emit(row,8,m[1],m[2].strip(),raw)
    m=re.fullmatch(r'“?([가-힣]{2,18}\d,\d,\s*[가-힣 ]{5,56}),\s*([가-힣 ]{2,37}(?:연구소|연구원|센터))\.',b)
    if m and old==key(m[1].split(",")[0]):
        return _emit(row,11,m[1],m[2],raw)
    m=re.fullmatch(r'([^“”?.]+“[^“”]+”\?\s*[A-Z][^.]+),”\s*([A-Z][A-Za-z &]+),\s*'
                   r'(\d+)\((\d+)\),\s*(\d+[-–]\d+)\.?',b)
    if (m and old==key(m[1].split("“")[1].split("”")[0]) and re.match(r"\d+[.]\s",raw)):
        return _emit(row,12,m[1],m[2],raw,volume=m[3],issue=m[4],pages=m[5])
    m=re.fullmatch(r'([^.“”]{5,143}“[^“”]{2,52}”[^.]{4,99})\.\s*'
                   r'([A-Z][A-Za-z &]+),\s*(\d+)\((\d+)\),\s*(\d+[-–]\d+)[.]'
                   r'(?:\s+[A-Za-zÀ-ž &.,-]{3,90})?',b)
    if (m and key(m[1].split("“")[-1])==old and "Journal" in m[2] and
            key(m[2])==key(row.get("source")) and key(row.get("pages"))==key(m[5])):
        return _emit(row,10,m[1],m[2],raw,volume=m[3],issue=m[4],pages=m[5])


def recover(row):
    from printed.complete_references import _body
    if not (row.get("authors_raw") and row.get("title") and isinstance(row.get("year"),str)
            and re.fullmatch(r"(?:19|20)\d{2}",row["year"]) and len(row["raw"])<641):
        return
    raw=plain(row["raw"])
    b=_body(row,raw)
    if b and (candidate:=_dated(row,b,raw)):
        return candidate
    old=key(row["title"]);a=key(row["authors_raw"]);y=row["year"]
    m=re.fullmatch(r'([가-힣 ]{3,22})\s*\('+y+r'\),\s*([가-힣 ]{3,63}보고서) ('+y+r')\.',raw)
    if (m and key(m[2])==old and a==key(m[1])+y and not row.get("source")
            and row.get("authors")==[row["authors_raw"]]):
        return _emit(row,2,m[2]+" "+y,"",raw,authors=[m[1]],authors_raw=m[1])
    m=re.fullmatch(r'([A-Z][a-z]+ [A-Z][a-z]+)\.\s*([A-Za-z -]{4,35}"[^"]{2,52}" [A-Za-z &-]{9,210})'
                   r'\[J\]\.\s*([A-Za-z &]+),\s*'+y+r',\s*\((\d+)\):\s*(\d+[-–]\d+)\.\s*ISSN:\s*\d{4}-\d{3}[\dXx]\.',raw)
    if (m and old==key(m[2].split('"')[1]) and a==key(m[1]+m[2].split('"')[0]) and
            key(row.get("pages"))==key(m[5]) and not row.get("et_al")):
        return _emit(row,3,m[2],m[3],raw,authors=[m[1]],authors_raw=m[1],issue=m[4],pages=m[5])
    m=re.fullmatch(r'[-– ]*_{2,},\s*『(『[^『』]+』과 『[^『』]+』[^『』]+)』\(([^,()]{2,44}),\s*'+y+r'\)\.?',raw)
    if m and key(m[1].split("』")[0])==old:
        return _emit(row,5,m[1],m[2],raw,publisher=m[2])
    m=re.fullmatch(r"([A-Z][a-zA-Z'-]+, [A-Z]\.) \(([A-Z][a-z]+[. ]\d{1,2}), "+y+
                   r"\)\. ([^.]+“[^“”]+”[^.]+)\. ([A-Z][A-Za-z ]{2,35})\. Retrieved from https?://\S+",raw)
    if m and key(m[1]+m[2])==a and key(m[3].split("“")[1].split("”")[0])==old:
        return _emit(row,7,m[3],m[4],raw,authors=[m[1]],authors_raw=m[1])
    m=re.fullmatch(r'([A-Z][A-Za-z]+ [A-Z]) & ([A-Z]\. [A-Z][A-Za-z]+),\s*([A-Z][A-Za-z ]+)\s*:\s*'
                   r'[*]([^*]{12,165})[*],\s*([A-Z][a-zA-Z ]+)\s*:\s*([A-Z][A-Za-z ]+ Press),\s*'+y+r'\.',raw)
    if (m and old==key(m[4]) and a==key(m[1]+m[2]+m[3]) and not row.get("source")
            and [key(v)for v in row.get("authors",())]==[key(m[i])for i in (1,2,3)]):
        return _emit(row,9,m[3].strip()+" : "+m[4],m[5].strip()+" : "+m[6],raw,
                     publisher=m[6],authors=[m[1],m[2]],authors_raw=m[1]+" & "+m[2])

