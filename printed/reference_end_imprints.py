"""Grammar for complete closing-date citations with a printed year at the right.
The title and source are parsed independently. Never promote a lone author,
institutional date or unsigned editorial line to the title of a work.
"""
import re
from printed.reference_pages import plain,key
from printed.reference_terminal_rows import YEAR

PAIRS={"「":"」","『":"』","“":"”","‘":"’","《":"》","〈":"〉",'"':'"',"\uf000":"\uf000",
       "\U000f0854":"\U000f0855","뺷":"뺸","｢":"｣"}
_BOOK=("『","《","\uf000","\U000f0854","뺷")
_DEGREE=re.compile(r"^.{2,67}(?:[석박]사(?:학위)?\s*논문|대학원[석박]사)$")
_HOUSE=re.compile(r"(?:출판부|출판사|출판원|출판문화원|북스|프레스|미디어|出版会|出版會|書房|書店|文庫|書院|堂|閣|書局|出版社)$")
_BODY=re.compile(r"(?:대학원|연구원|연구소|진흥원|학회|학술원|대학교|학술회|박물관|협회|학술재단|위원회|연구회|연구단|센터|문화원|학술원|정책원|재단|사회학회|진흥회|연구재단|공사|교육청|출판부)$")
_SCHOOL=re.compile(r"(?:학위논문|[석박]사논문|학위논문집|자료집|보고서|연구용역)$")
_STOP=re.compile(r"(?:접수|투고|수정원고|게재|^\(?\d{4}\)?[.,]|^검토[, ]|^\S+다[.]\s|[。！？]$|(?:신문|일보|뉴스|신문사|방송사).{0,9}\d+[.]\d+[.])")
_SIGN=re.compile(r"^\s*(?:[●■∙•*]\s*)?(?P<who>[가-힣一-龥]{2,11}(?:\s*[·ㆍ․・,･&]\s*[가-힣一-龥]{2,5}){0,7}(?:\s+(?:외|外)(?:\s*[1-9]인)?)?)\s*[,.，]\s*$")
_ONE=re.compile(r"^\s*(?:[●■∙•*]\s*)?([가-힣一-龥]{2,11}(?:\s*[·ㆍ․・･&]\s*[가-힣一-龥]{2,5}){0,7}(?:\s+(?:외|外))?)\s*[,，]\s*(.+)$")
_VOL=re.compile(r"^(?:(?:제\s*)?(\d{1,4}(?:[–-]\d{1,3})?)\s*(권|집|호))(?:\s*[,·.]?\s*(?:제\s*)?(\d{1,3}(?:[–-]\d{1,3})?)\s*호)?(?=\s*[,.(]|$|\s)")
_COMBINED=re.compile(r"^(\d{1,4})\s*\(\s*(\d{1,3})\s*\)(?=\s*[,.(]|$|\s)")
_NAME=re.compile(r"^[가-힣一-龥A-Za-z \-·&]{2,48}$")
_OFFICE=re.compile(r"^([가-힣一-龥]{2,7})\s*:\s*([^:;(),]{1,50})$")
_NAMES=re.compile(r"\s*(?:·|ㆍ|․|・|･|,|&)\s*")
def split_head(line):
    if not line or line[0]not in PAIRS:return
    a=line[0];b=PAIRS[a]
    level=1
    for j in range(1,len(line)):
        if line[j]==b:
            level-=1
            if level==0:
                title=line[1:j].rstrip(" ,")
                if not title or not key(title):return
                return title,line[j+1:].lstrip(' ,.'),line[:j+1]
        elif line[j]==a:level+=1

def _byline(who):
    by=who.strip()
    if not _SIGN.fullmatch(by+","):return
    etc=re.search(r"\s+(외|外)(?:\s*[1-9]인)?$",by)
    names=_NAMES.split(by[:etc.start()]if etc else by)
    if any(len(key(n))<2 or _STOP.search(n)or re.search('(?:외옮김|공저|옮김|역자|편저|교수|박사|석사|저자|엮음)$',n)for n in names):return
    if len(names)>1 and not all(2<=len(n)<=5 for n in names):return
    obj=dict(authors_raw=by,authors=names)
    if etc:obj["et_al"]=True
    return obj

def _serial(source,body,p):
    if len(key(source))not in range(2,64) or _STOP.search(source)or re.match(r"(?:제|통권)?\s*\d+\s*[권집호]$",source):return
    x=dict(source=source);body=body.lstrip(', .')
    if not body:return x
    if r:=_VOL.match(body):
        if r[2]=="호"and r[3]:return
        if r[2]=='권' or r[3]:
            x["volume"]=r[1]
            if r[3]:x["issue"]=r[3]
        elif r[2]in('호','집'):x["issue"]=r[1]
        p["printed_number_label"]=r[0];body=body[r.end():]
    elif r:=_COMBINED.match(body):
        x.update(volume=r[1],issue=r[2]);p["printed_number_label"]=r[0];body=body[r.end():]
    elif r:=re.match(r"^(?:통권\s*(?:제\s*)?(\d{1,4})\s*(?:집|호))(?=$|[\s,(])",body):
        x["issue"]=r[1];p["printed_number_label"]=r[0];body=body[r.end():]
    elif r:=re.match(r"^(\d{1,3}(?:[-–]\d{1,2})?|창간호)(?=(?:[,(\s]|$))",body):
        # Bare running numbers are common. Keep as a note until explicitly labeled.
        p["unlabeled_locator"]=r[1];body=body[r.end():]
    else:return
    if not body.strip(' ,.') :return x
    tail=body.lstrip(" .(").lstrip(', ')
    if not _NAME.fullmatch(tail)or not _BODY.search(tail):return
    x["publisher"]=tail
    return x

def _outlet(t,p):
    if not t or _STOP.search(t)or t.endswith(("과","의","에","에서")):return
    if r:=split_head(t):
        if not r[1]and t[0]in _BOOK and len(key(r[0]))<2:return
        p["marked_source"]=r[2]
        return _serial(r[0],r[1],p)
    if t.startswith("(")and p.get("imprint_in_parentheses")and _DEGREE.fullmatch(t[1:]):t=t[1:]
    if _DEGREE.fullmatch(t):
        p["degree_clause"]=t
        return dict(source=t)
    if r:=re.fullmatch(r"([^,「」『』()”‘’“\uf000]{2,48}?),?\s+((?:통권\s*)?(?:제\s*)?\d{1,4}(?:[-–]\d{1,3})?\s*[권집호].*)",t):
        x=_serial(r[1].rstrip('., '),r[2],p)
        if x:return x
    if _NAME.fullmatch(t)and (_HOUSE.search(t)or _BODY.search(t)or _SCHOOL.search(t)or
             re.fullmatch(r"[A-Z]{3,12}|[가-힣一-龥]{2,12}사",t)):
        if _HOUSE.search(t)or (t.endswith("사")and not t.endswith(("박사","석사","학사","공사","회사"))):
            p["press_after_title"]=t
            return dict(publisher=t)
        return dict(source=t)

def _work(t,p):
    if not t:return
    if (r:=_OFFICE.fullmatch(t))and len(key(r[2]))>=2 and not re.search(r"제\d+|권|호|논문",r[2]):
        p["imprint_after_place"]=r[1]
        # The location belongs to the imprint, preserve it with the publisher.
        return dict(publisher=t)
    if t.startswith('(')and p.get('imprint_in_parentheses'):t=t[1:].lstrip()
    if (not _NAME.fullmatch(t)or _STOP.search(t)or _SCHOOL.search(t) or
         re.search(r"(?:총서|논집|시리즈|권|호|논문|공저|編|翻訳|역|편|옮김|시론)$",t)):return
    p["book_imprint"]=t
    return dict(publisher=t)

def _marked(text,p):
    pos=next((j for j,t in enumerate(text)if t in PAIRS),None)
    if not pos or not (m:=_SIGN.fullmatch(text[:pos])):return
    if not (by:=_byline(m['who'])):return
    right=text[pos:];parts=split_head(right)
    if not parts:return
    name,outlet,marked=parts
    if (not 2<=len(key(name))<=245 or _STOP.search(name) or name.count("(")!=name.count(")")or
        name.count("『")!=name.count("』")or name.count("「")!=name.count("」")):return
    p["marked_title"]=marked
    if right[0]in _BOOK:
        if not (x:=_work(outlet,p)):return
        p["form"]="book"
    else:
        if not (x:=_outlet(outlet,p)):return
        p["form"]=("degree"if p.get("degree_clause")else"quoted")
    return dict(x,**by,title=name)

def _bare(text,p):
    if not (a:=_ONE.fullmatch(text)):return
    if not (by:=_byline(a[1])):return
    rest=a[2]
    if any(k in rest for k in PAIRS)or '」'in rest or '』'in rest:return
    if rest.count("(")!=rest.count(")"):return
    vals=re.split(r",\s*",rest)
    if not 1<=len(vals)<=5 or len(key(vals[0]))<3 or _STOP.search(vals[0]):return
    if re.fullmatch(r"[一-龥]{2,6}",a[1]) and re.fullmatch(r"[一-龥々のァ-ヴ・A-Za-z0-9 ()第]{3,40}",vals[0]):
        if len(vals)==2 and re.fullmatch(r"[一-龥]{2,12}",vals[1]):
            p["form"]="han_book";return dict(by,title=vals[0],source=vals[1])
        if len(vals)==1 and vals[0].endswith(')'):
            p.update(form="han_title_only",missing_source=True)
            return dict(by,title=vals[0])
    if (len(vals)<2 or len(key(vals[0]))<8 or not _NAME.fullmatch(vals[1])):return
    outlet=', '.join(vals[1:])
    x=_outlet(outlet,p)
    if not x or not (p.get("printed_number_label")or p.get("degree_clause")or _BODY.search(outlet)or
                          _SCHOOL.search(outlet)):return
    p["form"]="bare"
    return dict(by,**x,title=vals[0])

def parse(full,p):
    if not full or len(full)>520:return
    if not (m:=YEAR.search(full)):return
    if m[2]:p["separate_note"]=m[1]+m[2]
    if m[3]:p["imprint_in_parentheses"]=True
    text=full[:m.start()].rstrip(" ,.")
    if not text or _STOP.search(text):return
    q=_marked(text,p) or _bare(text,p)
    if not q:return
    q["year"]=m[1]
    body=key(full)
    if any(not key(z)or key(z)not in body for a,z in q.items()if a not in ("et_al","authors")):return
    if any(key(n)not in body for n in q['authors']):return
    return q

