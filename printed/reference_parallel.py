"""Preserve secondary titles printed in the same reference, including glosses in parentheses."""
import re

from printed.reference_pages import key, plain

NAMES=("printed_parallel_book","printed_parallel_press","printed_parallel_web",
       "quotation_with_access_date","quotation_before_labelled_link",
       "double_quote_inside_numbered_title","side_title_after_legal_phrase",
       "interior_title_before_serial","interior_clause_in_news",
       "report_period_before_series","continued_lowercase_book",
       "italic_terminal_phrase","quoted_article_with_month","numbered_standard_at_end")


def _entry(row,name,title,source,text,**loc):
    from printed.complete_references import title_ok
    from printed.reference_interior import _changes
    title=title.strip(" .")
    a=key(row["title"])
    t=key(title);s=key(source)
    if (not title_ok(title) or not s or len(s)>130 or t.count(a)!=1 or len(a)<3 or len(t)<len(a)+3
            or len(t)>390 or t not in key(text) or s not in key(text)
            or re.search(r"(?i)[\ufffd\x00-\x08]|\b(?:https?|accessed|doi|retrieved|www)\b",title)
            or any(row.get(k) and key(row[k])!=key(v)for k,v in loc.items())):
        return
    return NAMES[name],_changes(row,title,source,**loc),text


def _gloss(row,lead,raw):
    # Parentheses are not an extra title by themselves. Require marked text,
    # an entire Latin phrase free of typographic role and edition labels and a
    # separate third component that identifies publication or retrieval.
    a=re.fullmatch(r'(?:[*]([^*]+)[*]|"([^"]+)"|“([^“”]+)”)\s*'
                   r'\(([A-Z][^()]{8,239})\)[.]\s*(.{3,350})',lead)
    if not a:
        return
    head=a[1]or a[2]or a[3];extra=a[4];end=a[5]
    if (key(head)!=key(row["title"]) or " " not in head or len(extra.split())<3
            or not re.fullmatch(r"""[A-Za-zÀ-Žà-ž0-9 ,:’\-!?‘.;&/"'“”]+""",extra)
            or re.search(r"(?i)\b(?:ed|eds|edition|vol|part|no|press|available|printing|paper|series|"
                         r"proceedings|reprint|chapter|translated|thesis|journal|retrieved|accessed|"
                         r"university|pp|translation|trans|translator|institute|working|isbn)\b",extra)
            or key(extra)==key(head) or extra.count('"')%2):
        return
    full=head+" ("+extra+")"
    if (a[1] and re.fullmatch(r"[A-Z][A-Za-z -]{2,26}: [A-Z][A-Za-z &.,'-]{1,45}\.",end)):
        return _entry(row,0,full,end.rstrip("."),raw)
    press=re.fullmatch(r"[*]([A-Z][A-Za-z &.]{1,42})[*][.]\s*"
                       r"((?:[A-Z][a-z]{2,9} \d{1,2}|\d{1,2} [A-Z][a-z]{2,9}))[.]?",end)
    if press and not a[1]:
        return _entry(row,1,full,press[1]+". "+press[2],raw)
    web=re.fullmatch(r"[*]([A-Z][A-Za-z0-9 &.]{1,48})[*][.]\s*Retrieved [A-Z][a-z]+ \d{1,2},\s*"
                     r"\d{4},\s*from:?\s+https?://\S+",end)
    if web and a[1]:
        return _entry(row,2,full,web[1],raw)


def _press(row,body,raw):
    old=key(row["title"])
    m=re.fullmatch(r'“(.+?)\.\s*”\s*<(https?://[^ <>]+)>\s*\(검색일\s*[:：]\s*[\d.]+\)[.]?',body)
    if m and m[1].count("...")==1 and not re.search(r"(?<![.])[.]\s+[A-Z가-힣]",m[1]):
        t=m[1]
        if re.fullmatch(r"[^“”]+”\.\.\..+",t) and old==key(t.split("”")[0]):
            t="“"+t
        elif not (t.count("“")==t.count("”")==1 and
                  re.fullmatch(r"[^“”]+”[^“”]+“\.\.\..+",t) and old==key(t.split("”")[0])):
            return
        return _entry(row,3,t,m[2],raw)
    m=re.fullmatch(r'“([^“”]*“[^“”]+”[^“”]{4,130})”\.\s*\[ONLINE\]\s*Available at:\s*'
                   r'(https?://\S+)\s*\[Accessed [^\]]+\]',body)
    if m and key(m[1].split("”")[0])==old:
        return _entry(row,4,m[1],m[2],raw)
    m=re.fullmatch(r'([^.]{2,68}[.]{3}“[^“”]{4,80}”)\.\s*\(검색일 [\d.]+\)[.]\s*(https?://\S+)',body)
    if m and key(m[1].split("“")[-1])==old:
        return _entry(row,8,m[1],m[2].rstrip("."),raw)
    m=re.fullmatch(r'([A-Za-z ]+,\s*[A-Za-z ]+)”\.\s*(\d{1,3} [A-Z][a-z]+)[.]?',body)
    if m and key(m[1].split(",")[-1])==old:
        return _entry(row,9,m[1],m[2],raw)
    m=re.fullmatch(r'\*([^*]*,[^*]+)\* ([a-z]{4,25})[.]\s*([A-Z][a-zA-Z ]{2,28}: [^.,]{2,48})\.',body)
    if m and key(m[1])==old:
        return _entry(row,10,m[1]+" "+m[2],m[3],raw)
    m=re.fullmatch(r'([A-Z][^*.]+:[^*.]+ )\*([^*]{6,72})\*\.\s*([A-Z][a-zA-Z &]+ Press, [A-Z][a-zA-Z ]+)\.',body)
    if m and key(m[2])==old:
        return _entry(row,11,m[1]+m[2],m[3],raw)


def _final_date(row,raw,year):
    a=key(row.get("authors_raw"));t=key(row['title'])
    if len(a)<2:
        return
    m=re.fullmatch(r'\[(\d{1,3})\]\s+([^"]+),\s*"([^"]+"[^"]+"[^"]+),"\s+'
                   r'([A-Z][A-Za-z &]+),\s*Vol[.]\s*(\d+),\s*pp[.]\s*(\d+[-–]\d+),\s*'+year+r'[.]?',raw)
    if m and a==key(m[2]) and t==key(m[3].split('"')[0]):
        return _entry(row,5,m[3],m[4],raw,volume=m[5],pages=m[6])
    m=re.fullmatch(r"([가-힣· ]+),\s*“([^“”]+)”(에 관한 [가-힣 ]+),\s*([가-힣 ]+),\s*"
                   r"제(\d+)권 제(\d+)호,\s*([가-힣 ]+학회) \("+year+r"\.\s*\d+[.]\)",raw)
    if m and a==key(m[1]) and t==key(m[2]):
        return _entry(row,6,"“"+m[2]+"”"+m[3],m[4],raw,volume=m[5],issue=m[6],publisher=m[7])
    m=re.fullmatch(r"([가-힣· ]+),\s*「([^「」]{3,72}「[^「」]+」와 <[^<>]+>[^,]{2,54}),\s*"
                   r"『([^『』]+)』제(\d+)권 (\d+)호,\s*([가-힣 ]+),\s*"+year+r"\.",raw)
    if m and a==key(m[1]) and t==key(m[2].split("」")[0]):
        return _entry(row,7,m[2],m[3],raw,volume=m[4],issue=m[5],publisher=m[6])
    m=re.fullmatch(r"([가-힣· ]+),\s*[“]([^“”]{2,140})[”],\s*([가-힣 ]{3,28}),\s*((?:19|20)\d{2})"
                   r"\.\s*\d{1,2}\.\s*\d{1,2}\.\s*https?://\S+.*?\(검색\s*"+year+r"\..+",raw)
    if m and a==key(m[1]) and m[2].count('"')==2 and t==key(m[2].split('"')[1]) and m[4]<=year:
        value=_entry(row,12,m[2],m[3],raw.split("http")[0].strip())
        if value:
            value[1]["year"]=m[4]
            return value
    m=re.fullmatch(r"([가-힣 ]+),\s*([가-힣 ]{4,80}「[^」]+」),\s*([가-힣 ]{3,42}) 제(\d+)호,\s*"+
                   year+r"\.\s*\d+[.]",raw)
    if m and a==key(m[1]) and t==key(m[2].split("「")[-1]):
        return _entry(row,13,m[2],m[3],raw,issue=m[4])


def recover(row):
    year=str(row.get("year")or"")
    if not row.get("authors_raw") or not row.get("title") or len(row["raw"])>850 or not re.fullmatch(r"(?:19|20)\d{2}",year):
        return
    raw=plain(row["raw"])
    m=re.fullmatch(r"(.{2,130}?)\s*\("+year+r"(?:[, ]+[A-Z][a-z]+ \d{1,2}|[./]\d{1,2}[./]\d{1,2})?\)"
                   r"\s*[.,]\s*(.+)",raw)
    if m and key(m[1])==key(row.get("authors_raw")):
        return _gloss(row,m[2],raw) or _press(row,m[2],raw)
    return _final_date(row,raw,year)

