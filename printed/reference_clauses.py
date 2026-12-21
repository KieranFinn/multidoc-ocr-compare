"""A nested headline or marked subtitle can end after the first closing delimiter.

The surviving title fragment is a locator only. The author/date prefix and a
separate imprint, byline, date, or retrieval boundary must also agree.
"""
import re
from printed.reference_pages import key, plain


NAMES=("paired_inner_book", "continued_italic_book", "inline_title_before_thesis",
       "after_quoted_news_lead", "year_last_paired_subtitle", "headline_inside_headline",
       "continued_question_with_imprint", "serial_after_region_marker",
       "series_meeting_credit", "native_quote_in_headline",
       "embedded_brackets_and_date", "title_before_dated_release",
       "credit_between_inner_quotes", "shared_year_heading_and_pages",
       "reversed_inner_punctuation", "two_date_imprint")


def _part(row,t):
    from printed.complete_references import _sure_title
    old=key(row.get("title"))
    if (len(t)>340 or not _sure_title(row,t) or len(old)<3 or key(t).count(old)!=1 or
            t.count('"')%2 or re.search(r"(?i)\b(?:doi|vols?|retrieved|issn|ed|press|university|https?|published)\b"
               r"|\b(?:[A-Z]\.\s*){2,}|\d+\(\d+\)|\b\d+[-–]\d+\s*[,;]|[\x00-\x07\ufffd]|"
               r"(?:학위논문|pp[.]|세미나 자료집)|\.\s+\w+,\s*[A-Z]\.",t)):
        return False
    if (any(old==key(x)for x in t.split(",")[1:-1]) or
            any(old==key(t[:m.start()])for m in re.finditer(r"\s[-–－]",t))):
        return True
    if any(old in (key(t[:m.start()]),key(t[m.end():])) for m in re.finditer(
            r"""[,:;·<>\[\]“”'‘’「」『』"〈〉()⌜⌟]|\.{2,}""",t)):
        return True
    for m in re.finditer(r"""[「『“"〈⌜]([^」』”"〉⌟]{2,240})[」』”"〉⌟]""",t):
        if key(m[1])==old:
            return True
    return False


def _offer(row,idx,title,source,text,**changes):
    from printed.reference_interior import _changes
    t=title.strip(" .")
    if (not t or not _part(row,t) or not source or len(source)>135 or
            re.search(r"[\x00-\x07\ufffd]",source) or not key(source) or
            key(t) not in key(text) or key(source) not in key(text)):
        return
    for name,value in changes.items():
        if row.get(name) and key(row[name])!=key(value):
            return
    return NAMES[idx],_changes(row,t,source,**changes),text


def _internal(row,body,raw):
    # A nested book title has to close before the publisher. Include the full
    # balanced phrase even if the inner quoted title looks well formed alone.
    from printed.complete_references import _journal
    m=re.fullmatch(r"『(.+?)』\s*[.,]\s*([가-힣 ]{3,55})\.?",body)
    if m and re.search("[“「『]",m[1]):
        return _offer(row,0,m[1],m[2],raw)
    # A department/degree line is an independent end marker.
    m=re.fullmatch(r'([^.]*(?:『[^』]+』|「[^」]+」|,[^.,])[^.]*)[.]\s*'
                   r'((?:[가-힣一-龥 ]+ )?(?:석사|박사)학위논문)(?:[.]\s*(.*))?',body)
    if m and key(m[1]).count(key(row["title"]))==1:
        tail=(m[2]+(" "+m[3] if m[3] and not m[3].startswith('http')else"")).rstrip(". ")
        return _offer(row,2,m[1],tail,raw)
    # The English title continues after a shift from slanted to regular type.
    m=re.fullmatch(r'[*]([^*]+)[*] ([A-Za-z][A-Za-z’ \-]{2,60})[.]\s+'
                   r'((?:[A-Z][a-zA-Z ]+, [A-Z]{2}:\s*[^.]+|[^.]+ (?:Press|Publications)))\.?',raw[raw.find("*"):] if "*"in raw else "")
    if (m and key(m[1])==key(row.get("title")) and
            re.search(r"(?:\b(?:and|of|for|the|to)|['’]s)$",m[1],re.I)
            and key(body).startswith(key(m[1]+m[2]))):
        from printed.complete_references import title_ok
        from printed.reference_interior import _changes
        t=m[1]+" "+m[2]
        if title_ok(t) and not re.search(r"\b(?:eds?|edition|vol)\b",m[2],re.I):
            return NAMES[1],_changes(row,t,m[3]),raw
    m=re.fullmatch(r'“([^“”]+,\s*[^“”]+,\s*(?:19|20)\d{2})“[.]\s*'
                   r'([A-Z][A-Za-z &]+) (\d{1,3}) (\d+[-–]\d+)\.?',body)
    if m and key(m[1].split(",")[0])==key(row.get("title")):
        return _offer(row,14,m[1],m[2],raw,volume=m[3],pages=m[4])
    # The main clause ends in a question, not at the preceding comma.
    m=re.fullmatch(r'([가-힣一-龥ぁ-んァ-ヴ0-9 :_·\-]+,\s*[가-힣0-9 ·]{3,68}[?])[, ]+\s*'
                   r'([가-힣 ·]{2,30}(?:\s*\d+호)?)(?:,\s*([0-9]+[-–][0-9]+))?\.?',body)
    if m and key(m[1].split(",")[0])==key(row.get("title")):
        return _offer(row,6,m[1],m[2],raw,**(dict(pages=m[3])if m[3]else{}))
    m=re.fullmatch(r'(.+?)[.]\s*(?:<|〈)([가-힣A-Z ·]{2,38})(?:>|〉),\s*(\d{1,3})\((\d{1,3})\)\.?',body)
    if m and m[1].count(",")>=1 and not re.search(r"[.]\s|[<>]",m[1]):
        return _offer(row,7,m[1],m[2],raw,volume=m[3],issue=m[4])
    m=re.fullmatch(r'([^.,]+,[^.,]+,[^.,]+)[.]\s*([가-힣 ]+(?:학술대회|발표회)[가-힣 ]+(?:집|자료)(?:\([0-9.]+\))?)\.?',body)
    if m and key(m[1].split(",")[1])==key(row.get("title")):
        return _offer(row,8,m[1],m[2],raw)
    m=re.fullmatch(r'([^,.]{2,45}(?:“[^”]+”|「[^」]+」)[^,.]{1,50})[,.]\s*'
                   r'(?:<([^>]+)>,\s*No\.\s*(\d+)|([一-龥]{2,18}报))\.?',body)
    if m:
        return _offer(row,9,m[1],m[2]or m[4],raw,**(dict(issue=m[3]) if m[3] else {}))
    m=re.fullmatch(r'(“[^”]{3,63}”[ .…]+[가-힣 ]{5,50}),\s*([가-힣& ]{2,26} \d+월 \d+일)\.?',body)
    if m:
        return _offer(row,3,m[1],m[2],raw)
    m=re.fullmatch(r'["“]([^"“”]*?["“][^"“”]+["”][^"“”]+?)["”][.]\s*'
                   r'([^.,]+),\s*([A-Z][a-z]+\s+\d{1,2}(?:st|nd|th|rd)?)[.]\s*https?://\S.*',body)
    if m and not re.search(r"[.]\s+[A-Z][a-z]",m[1]):
        return _offer(row,5,m[1],m[2],raw)
    m=re.fullmatch(r'(.+?)[.]\s*([A-Za-z ]+(?:Staff Report|Working Paper)),\s*[A-Z][a-z]+ (?:19|20)\d\d\.?',body)
    if m and m[1].count(",")>=2 and "“"in m[1] and not re.search(r"[.]\s",m[1]):
        return _offer(row,11,m[1],m[2],raw)


def _terminal(row,raw):
    yr=str(row.get("year") or "")
    if not re.fullmatch(r"(?:19|20)\d{2}",yr):
        return
    a=key(row.get("authors_raw"))
    if len(a)<2:
        return
    m=re.fullmatch(r'([가-힣· ]{2,30}),\s*“([^“”]+)”\s*[:：]\s*([^“”]+)”,\s*'
                   r'([가-힣 ]{3,40}),\s*(\d+)\((\d+)\),\s*'+yr+r',\s*pp\.\s*(\d+[-–]\d+)\.?',raw)
    if m and key(m[1])==a:
        return _offer(row,15,m[2]+" : "+m[3],m[4],raw,volume=m[5],issue=m[6],pages=m[7])
    m=re.fullmatch(r'([^,]{2,50}),\s*“([^“”]+)”\s*[-–－]\s*([^-–－]{4,78})\s*[-–－]\s*'
                   r'([가-힣0-9 ]*(?:세미나|발표회)(?: 제\d+회)?),\s*'+yr+r'\.?',raw)
    if m and key(m[1])==a:
        return _offer(row,4,m[2]+" -"+m[3]+"-",m[4],raw)
    m=re.fullmatch(r'([^,]{2,50}),\s*(.+?\([^()]+,\s*[^()]+\)\s*(?:검토보고서|보고서|연구|분석)),\s*'
                   r'([가-힣 ]{3,32}),\s*'+yr+r'\.?',raw)
    if m and key(m[1])==a:
        return _offer(row,10,m[2],m[3],raw)
    m=re.fullmatch(r'([^,]{2,40}),\s*「([^「」]{2,70}」[^「」]{4,95})」,\s*『([^』]+)』,\s*'+yr+
                   r'[.]\s*\d{1,2}[.]\s*\d{1,2}[.]?',raw)
    if m and a==key(m[1]):
        return _offer(row,12,"「"+m[2],m[3],raw)
    m=re.fullmatch(r'([^,]{2,40}),\s*([^,]+,(?:[^,]{1,26},)?[^,]{2,82}(?:연구|중심으로|분석)),\s*'
                   r'([가-힣]{3,30}) 제(\d{1,3})집,\s*([가-힣 ]{3,45}연구소),\s*'+yr+r'\.?',raw)
    if m and key(m[1])==a:
        return _offer(row,13,m[2],m[3],raw,volume=m[4],publisher=m[5])


def recover(row):
    from printed.complete_references import _body
    if not row.get("title") or not row.get("year"):
        return
    raw=plain(row["raw"])
    if not 21<len(raw)<=700 or not re.search(r"""["“”<「『*,]""",raw):
        return
    body=_body(row,raw)
    if not body and re.fullmatch(r"_{2,}",str(row.get("authors_raw"))):
        label=re.fullmatch(r"_{2,}\s*\("+re.escape(str(row["year"]))+r"\)[.]\s+(.+)",raw)
        if label:
            body=label[1]
    if not body and (re.search(r"\((?:19|20)\d{2}\)",str(row.get("authors_raw")or"")) and
                     not row.get("source") and not row.get("et_al")):
        m=re.fullmatch(r"([가-힣·ㆍ]{2,48}|[A-Z][a-zA-Z ]{3,58} \([A-Z]{2,9}\))[.]?\s*\("+
                       re.escape(str(row["year"]))+r"\)\. ([^,]+,\s*[^,]+,\s*.+)",raw)
        if (m and key(row.get("authors_raw"))==key(raw[:raw.find(",")])
                and key(row.get("title"))==key(m[2].split(",")[1])):
            q=_internal(row,m[2],raw)
            if q and q[0] in (NAMES[8],NAMES[11]):
                authors=re.split(r"[·ㆍ]",m[1])
                if all(re.fullmatch(r"[가-힣]{2,4}|[A-Z][a-zA-Z ]{3,58} \([A-Z]{2,9}\)",s)for s in authors):
                    q[1].update(authors=authors,authors_raw=m[1])
                    return q
    if body:
        answer=_internal(row,body,raw)
        if answer:
            return answer
    return _terminal(row,raw)

