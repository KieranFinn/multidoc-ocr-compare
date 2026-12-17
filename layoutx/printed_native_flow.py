"""Paired bylines in the opening and closing title areas."""
from pathlib import Path
import re
import unicodedata

if __package__:
    from .printed_geometry import key, read_printed
    from .printed_byline_flow import _sources, _support, _personal, _CURATED
    from .printed_rosters import make_person
else:
    from printed_geometry import key, read_printed
    from printed_byline_flow import _sources, _support, _personal, _CURATED
    from printed_rosters import make_person

VERSION = "printed_native_flow_v1"
RULES = ("native_appointment_list", "native_star_list", "native_parallel_line", "native_counterpart_rows",
         "native_suffix_index", "native_parallel_register", "native_side_column")
_INST = re.compile(r"대학|학교|병원|센터|연구소|어린이집|사령부|교육원|교육청|협회|재단|의원")
_POST = re.compile(r"(?:,\s*(?:ABA\s*)?|\s+)(?:교수|교사|석사과정|박사과정생?|석사수료|박사수료|박사|부교수|조교수|조교|상담원|초빙교수|센터장|강사)$")
_KNAME = re.compile(r"([가-힣](?:\s*[가-힣]){1,3})\s*(\*{1,4}|†|\d\))?\s*\(([^()@]+)\)(\*{0,4})")
_EN = re.compile(r"([A-Z][A-Za-zÀ-ž, .’-]+?)\s*\**\s*\(([^()@]+)\)")
_DOT = r"[·⋅∙ㆍ․•]"
_HEADER = {"요약","초록","논문요약","국문초록","abstract","한글요약"}


def _block(rows, pattern):
    found = []
    for i,r in enumerate(rows[:20]):
        m = pattern.fullmatch(unicodedata.normalize("NFKC", r.text))
        if m:
            found.append((i,r,m))
    if len(found)<2:
        return
    a,b = found[0][0],found[-1][0]
    if (not a or b-a+1!=len(found) or b+1>=len(rows)
            or rows[a-1].size < 1.15*rows[a].size
            or any(abs(r.size-rows[a].size)>.35 for _,r,_ in found)
            or any(y.baseline-x.baseline>2.6*x.size for x,y in zip(rows[a:b], rows[a+1:b+1]))
            or key(rows[b+1].text) not in _HEADER and len(key(rows[b+1].text))<20):
        return
    return found


def _paired(rows):
    found = _block(rows,_EN)
    if found and all(_personal(re.sub(r"(?<=[a-z])-([A-Z])",r"\1",m[1])) and re.search(
            r"(?i)university|school|college|center|hospital|services|institute",m[2]) for _,_,m in found):
        return [m[1] for _,_,m in found],[r for _,r,_ in found]


def _profiles(rows):
    found = _block(rows,_KNAME)
    if found and all(_INST.search(m[3]) for _,_,m in found):
        return (RULES[0], [key(m[1]) for _,_,m in found],
                [[m[2] or m[4]] if m[2] or m[4] else [] for _,_,m in found],
                [_POST.sub("",m[3]).strip() for _,_,m in found],
                [r for _,r,_ in found], [])
    for i,r in enumerate(rows[:17]):
        if key(r.text)!="논문요약" or not i:
            continue
        group = []
        for row in reversed(rows[:i]):
            m = re.fullmatch(r"([가-힣*·⋅∙ㆍ․•]+[*])\s+([^@]{2,45})",row.text)
            if not m or not _INST.search(m[2]):
                break
            people = [re.fullmatch(r"([가-힣]{2,4})(\*{1,4})",t) for t in re.split(_DOT,m[1])]
            if not all(people):
                return
            group[:0] = [(p[1],[p[2]],m[2],row) for p in people]
        if len(group)>=2:
            return (RULES[1], [p[0] for p in group],[p[1] for p in group],[p[2] for p in group],
                    list(dict.fromkeys(p[3] for p in group)), [])
    for i,r in enumerate(rows[:14]):
        if i<1 or i+2>=len(rows):
            continue
        parts = re.split(r",\s*(?=[가-힣])",r.text)
        pairs = [re.fullmatch(r"([가-힣]{2,4})\(([^()]+)\)",p) for p in parts]
        if len(parts)>1 and all(p and _personal(p[2]) for p in pairs) and rows[i-1].size>r.size:
            return RULES[2],[p[1] for p in pairs],[[] for p in parts],[],[r],[p[2] for p in pairs]
        if key(rows[i+2].text)!="abstract":
            continue
        kr = re.split(_DOT,re.sub(r"^(?:\d+\))+", "",r.text))
        en = [s.strip() for s in re.split(_DOT,rows[i+1].text)]
        people = [re.fullmatch(r"([가-힣]{2,4})(\*{1,4})",t.strip()) for t in kr]
        if len(people)==len(en)>=2 and all(people) and all(_personal(s) for s in en):
            return RULES[2],[p[1] for p in people],[[p[2]] for p in people],[],[r,rows[i+1]],en


def _tail(rows):
    pair = _paired(rows)
    if pair:
        return pair
    result, lines = [], []
    for r,nxt in zip(rows[:16],rows[1:17]):
        if not re.fullmatch(r"\(.*(?:University|School|College).*\)",nxt.text,re.I):
            continue
        people = [s.strip() for s in re.split(_DOT,r.text)]
        if all(_personal(s) for s in people):
            result.extend(people)
            lines.extend([r,nxt])
    if result:
        return result,lines


def reconcile(meta,pages,units,offer,disabled,read,pdf,owned=()):
    out = {"version":VERSION}
    old = meta.get("authors") or []
    if (not old or meta.get("abstain") or set(owned)&{"authors","affiliations"}
            or any(p.get("source") in _CURATED for p in old)
            or not pdf or not Path(pdf).is_file()):
        return dict(out,state="unavailable_or_owned")
    try:
        import fitz
        with fitz.open(pdf) as document:
            rows = read_printed(document[0])
            group = _profiles(rows) or _roster(rows,old)
            if not group and (front:=_paired(rows)):
                names,band = front
                group = RULES[3],names,[[] for _ in names],[
                    re.sub(r",\s*(?:Professor|Teacher)$","",_EN.fullmatch(r.text)[2]) for r in band],band,[]
            if not group:
                return dict(out,state="no_closed_list")
            rule,names,marks,addresses,band,roman = group
            previous = [p.get("name") or "" for p in old]
            if rule in disabled or [v.strip() for v in previous]==names or len(set(names))!=len(names):
                return dict(out,state="disabled_or_intact")
            if rule==RULES[3] and (not set(map(key,previous))<=set(map(key,names))
                                   or len(previous)>=len(names)):
                return dict(out,state="not_subset")
            if rule in RULES[:2] and len(previous)>=len(names) and not any(
                    re.search(r"[()²³*†]|어린이집",s) for s in previous):
                if key("".join(previous)) not in {key(r.text) for r in rows[:15]}:
                    return dict(out,state="possible_old_author")
            if any(p.get("role") for p in old):
                return dict(out,state="prior_role")
            page=1
            opposite=[]
            if not roman and any(re.search("[a-zA-Z]",p.get("roman") or "") for p in old):
                tails=[]
                for n in range(max(2,len(document)-4),len(document)+1):
                    candidate=_tail(read_printed(document[n-1]))
                    if candidate and len(candidate[0])==len(names):
                        tails.append((n,*candidate))
                if len(tails)!=1:
                    return dict(out,state="ambiguous_counterpart")
                page,roman,opposite=tails[0]
    except (ImportError,OSError,RuntimeError,ValueError) as error:
        return dict(out,state="unavailable",error=type(error).__name__)
    old_spelling = {key(t):t for t in meta.get("affiliations") or [] if isinstance(t,str)}
    affiliations = [tuple(old_spelling.get(key(v),v) for v in (t if isinstance(t,tuple) else [t]))
                    for t in addresses]
    addresses = [x[0] if len(x)==1 else None for x in affiliations]
    unique = list(dict.fromkeys(v for x in affiliations for v in x))
    source = _sources(units(1))
    lhs = _support(names,source,full=True)
    rhs = _support(roman,_sources(units(page)),full=True) if roman else []
    if not lhs or roman and not rhs or unique and not _support(unique,source):
        return dict(out,state="not_corroborated")
    proof=dict(names=names,indexes=marks,organizations=unique,byline=[r.record()for r in band],
               coordinate_space="pdf_crop_pt",counterpart_page=page,counterpart=[r.record()for r in opposite],
               name_channels=lhs,roman=roman,roman_channels=rhs)
    people=[]
    for j,name in enumerate(names):
        item=make_person(name,roman[j] if roman else None," ".join(r.text for r in band),rule,
                         enpage=page,markers=marks[j],org=addresses[j] if addresses else None)
        item.update(source=VERSION,confidence={"source":VERSION+"_"+rule,"level":"low"})
        if affiliations:
            item["evidence"]["printed_affiliations"] = dict(page=1,values=list(affiliations[j]))
        people.append(item)
    offer(rule,"authors",people,1,proof)
    if addresses:
        offer(rule,"affiliations",unique,1,proof)
    return dict(out,state=rule)


def _roster(rows, old):
    """Adjacent numbered and parallel lists. Ignore unlabelled narrative rows."""
    given = [p.get("name","").strip() for p in old]
    for i,r in enumerate(rows[:17]):
        if not i or i+2>=len(rows):
            continue
        head = rows[i-1]
        if re.fullmatch("[1-9,*]+",head.text) and i>1:
            head=rows[i-2]
        if head.size < 1.1*r.size or rows[i+1].size>r.size+.2:
            continue
        addr=rows[i+1]
        if not _INST.search(addr.text) or len(addr.text)>185 or r.baseline-head.baseline>6*r.size:
            continue
        txt = re.sub(r"(?<=[가-힣])@(?=[가-힣])","",r.text)
        if len(txt)>145:
            continue
        if rows[i-1].size<.75*r.size and re.fullmatch("[1-9,*]+",rows[i-1].text) and (
                abs(rows[i-1].box[0]-r.box[2])<r.size):
            txt+=rows[i-1].text
        parts = re.split(_DOT if re.search(_DOT,txt) else r",\s*(?=[가-힣])",txt)
        matches = [re.fullmatch(r"([가-힣][가-힣 ]{1,14}|[A-Z][A-Za-z -]{5,35}?)\s*([1-9,]*[*†]*)",p.strip()) for p in parts]
        if not all(matches) or not any(re.search("[가-힣]",m[1]) for m in matches):
            continue
        names = [key(m[1]) if re.fullmatch(r"[가-힣](?: ?[가-힣]){1,2}",m[1]) else m[1].strip() for m in matches]
        if given==names or any(len(t)>4 and " " not in t for t in names):
            continue
        refs=[re.findall(r"\d+|[*†]",m[2]) for m in matches]
        if not any(refs) and len(names)<2:
            continue
        band=[r,addr]
        english=[]
        for j,v in enumerate(rows[:23]):
            if j==i or j+1>=len(rows) or not re.match("[A-Z]",v.text):
                continue
            if not re.search(r"(?i)University|School|College|Institute|Professor|Department|Director",rows[j+1].text):
                continue
            cuts = re.split(_DOT if re.search(_DOT,v.text) else r",\s*(?=[A-Z])",v.text)
            en=[re.sub(r"[\d*†,]+$","",s.strip()).strip() for s in cuts]
            if len(en)==len(names) and all(_personal(s) for s in en):
                english.append((en,v))
        back = re.split(r",\s+",addr.text)
        indexed=[re.fullmatch(r"(.+?)([1-9])",s) for s in back]
        addresses=[]
        if key(rows[i+2].text)=="요약" and all(indexed) and len(indexed)>1:
            links={m[2]:m[1] for m in indexed}
            if set(links)!={l[0] for l in refs if l} or not all(refs):
                continue
            addresses=[links[l[0]] for l in refs]
            return RULES[4],names,refs,addresses,band,[]
        if len(english)!=1:
            continue
        en,line=english[0]
        if abs(line.size-r.size)>.65:
            continue
        if len(names)==1 and not (len(given)<=2 and any(key(p.get("roman") or p.get("name"))==key(en[0]) for p in old)):
            continue
        if any(key(p.get("roman")) and key(p["roman"]) not in set(map(key,en)) and
               key(p["roman"]) not in {key(t.text) for t in rows[:20]} for p in old):
            continue
        if len(given)>len(names) and not all(key(s) in {key(t.text) for t in rows[:20]} or
                                             key(s) in set(map(key,names+en)) or key(s) in key(addr.text)
                                             for s in given):
            continue
        # Keep native affiliations when the printed rows have one label per unit.
        fragments=re.split(r"\s*(?:[,·⋅․])\s*(?=[1-9*])",addr.text)
        table={}
        for item in fragments:
            m=re.fullmatch(r"([1-9]|\*+)?(.+)",item)
            if not m or (m[1] or "") in table:
                table={}
                break
            table[m[1] or ""]=re.sub(r"\s+(?:교수|연구원|대학원생|대표)$","",m[2])
        if table and all(len(q)<=1 or len(set(q)&set(table))<=1 for q in refs):
            addresses=[table.get(next((k for k in q if k in table),""), "") for q in refs]
            if not all(addresses) or len(set(addresses))!=len(table):
                addresses=[]
        if len(table)>1 and any(len(q)>1 for q in refs) and all(
                all(m in table for m in q) if q else "" in table for q in refs):
            addresses=[tuple(table[m] for m in q) if q else (table[""],) for q in refs]
        romans=en if any(p.get("roman") or re.search("[A-Za-z]",p.get("name","")) for p in old) else []
        return RULES[5],names,refs,addresses,band+[line],romans
    for i,r in enumerate(rows[:14]):
        if i<2 or i+2>=len(rows):
            continue
        if not _INST.search(rows[i-1].text) or rows[i-2].size<1.3*r.size:
            continue
        names=re.split("[ㆍ·∙]",r.text)
        if len(names)<3 or not all(re.fullmatch("[가-힣]{2,4}",s) for s in names):
            continue
        if not any(s in given for s in names) or any(v.get("roman") for v in old):
            continue
        gutter=rows[i+1].box[0]
        if gutter<=r.box[2] or rows[i+2].size<=r.size:
            continue
        parts=[v for v in rows[i+1:i+13] if abs(v.box[0]-gutter)<r.size and abs(v.size-rows[i+1].size)<.15]
        en=[s.strip() for s in " ".join(v.text for v in parts).split(",")]
        if len(en)==len(names) and all(_personal(s)for s in en):
            return RULES[6],names,[[]for _ in names],[],[rows[i-1],r,*parts],[]

