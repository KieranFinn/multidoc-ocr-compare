"""Follow running headers and displaced panels for books, chapters and proceedings."""
import re
from printed.reference_pages import key,plain
from printed.reference_resets import _spread,_witness,_typography,_num,_numeric,_footer_doi,_DOI

NAMES=("chapter_inside_next_indent","chapter_editors_before_break","chapter_imprint_after_break",
       "chapter_quoted_container","chapter_editor_follows_volume","chapter_source_publisher",
       "title_second_korean_book","chapter_coauthor_after_break",
       "thesis_new_panel","thesis_dissertation_after_fold","school_label_after_title",
       "conference_after_broken_title","conference_institution_series","conference_unbound_pages",
       "imprint_before_lost_press","imprint_publishers_city","book_title_after_subtitle",
       "imprint_after_hangul_heading","imprint_after_korean_edition","press_after_local_heading",
       "institution_repeated_after_date","report_after_clear_folio","journal_prepress_note",
       "publisher_after_mapped_edition","publisher_omission_before_translation",
       "byline_before_report_city",
       "printed_deposit_after_question","printed_date_under_journal_folio")
_RANGE=r"\d{1,4}\s*[-–]\s*\d{1,4}"
_CITY=r"[A-Z][a-zA-Z]{1,14}(?: [A-Z][a-zA-Z]{1,14})?(?:, [A-Z]{2})?"
_PRESS=r"[A-Z][A-Za-z,. &'’-]{2,66}"
_SERIAL=re.compile(r"^[가-힣]{2,20}(?:대학교|학회|연구원|은행)$")


def _chapter(body,proof,r):
    from printed.complete_references import _special
    prev=key(r.get('title'))
    doi={}
    if (dm:=_DOI.search(body)):
        doi=dict(doi=dm[1].replace(" ","").rstrip("."))
        body=body[:dm.start()].strip()
    if (p:=_special(body))and p[0]=="carry_chapter":
        v=p[1]
        if not (v.get("editor")and v.get("publisher") and _numeric(v.get("pages","")) and
               re.fullmatch(r"[a-zA-Z.,:&\s'-]{3,62}",v["publisher"]) and
               5<=len(key(v["container_title"]))<=175):return
        if not prev or not any(key(x).startswith(prev)or prev.startswith(key(x))
                               for x in (v['title'],v['container_title'])):return
        if r.get("pages") and key(r["pages"])!=key(v["pages"]):return
        if doi:v.update(doi)
        kind=(2 if r.get('pages') and prev==key(v["container_title"]) else
              1 if key(v['editor']).endswith(key(proof["tail"][0]["text"].split(" (Ed")[0]))else 0)
        return kind,v
    if doi:return
    m=re.fullmatch(r'“(.+?)\.” In (.+?) \([Ee]ds\.\)[.,] (.+?)\. ('+_CITY+r': '+_PRESS+r')(?:, ('+_RANGE+r'))?\.',body)
    if m and prev==key(m[1])and 3<len(m[2])<100 and 5<len(m[3])<150:
        v=dict(title=r["title"],editor=m[2],source=m[3],container_title=m[3],publisher=m[4])
        if m[5]:v["pages"]=m[5].replace(" ","")
        return 3,v
    m=re.fullmatch(r"(.+?)\. In (.+?, \d+(?:st|nd|rd|th) Ed\.) Edited by: ([A-Za-z., ]+) Vol\. (\d+)\. ("+_CITY+r": "+_PRESS+r"), ("+_RANGE+r")\.",body)
    if m and key(m[1])==prev and not r.get("pages"):
        return 4,dict(title=r["title"],editor=m[3],container_title=m[2],source=m[2],publisher=m[5],volume=m[4],pages=m[6])
    m=re.fullmatch(r"(.+?), In (.+?), pp\. ("+_RANGE+r"), ("+_PRESS+r")\.",body)
    if m and prev==key(m[1])and key(m[3])==key(r.get('pages'))and key(m[4])==key(proof["tail"][0]["text"]):
        return 5,dict(title=r["title"],source=m[2],container_title=m[2],publisher=m[4],pages=r["pages"])
    m=re.fullmatch(r"「(.+?)」, 「(.+?)」, ([가-힣]{2,16}연구원)\.",body)
    if m and key(m[1])==prev and r.get('publisher')and proof["footer"]:
        return 6,dict(title=r["title"],source=m[2],container_title=m[2],publisher=m[3])
    m=re.fullmatch(r"(.+?), (.+?\([가-힣 ]+ (?:공저|공편)\)), ([가-힣]{2,6}: [가-힣]{2,15})\.",body)
    if m and key(m[1])==prev and key(m[2]).startswith(key(r.get('source'))) and '(' in str(r.get('source')):
        return 7,dict(title=r["title"],source=m[2],container_title=m[2],publisher=m[3])


def _thesis(body,proof,r):
    from printed.complete_references import _grade
    if (q:=_grade(body))and "대학교"in q[1] and "학위"in q[1] and q[1].endswith("논문"):
        if not (len(proof["ocr_tail"])>=3 and re.fullmatch("[가-힣]{2,4}",r.get("authors_raw")or"")):return
        if r.get("pages"):
            if not re.search(r"\d+\(\d+\),\s*"+re.escape(r['pages']),r["raw"]):return
            proof["unverified_prior_locator"]={"pages":r["pages"]}
        return 8,dict(title=q[0],source=q[1])
    m=re.fullmatch(r"(.+?) \(((?:Doctoral dissertation|Master[’']s thesis), .+?)\)\.",body)
    if (m and _num(proof['first'][0]['text'])and "University" in m[2] and
         key(m[1]).startswith(key(r.get("title")))and len(key(m[2]))<=80):
        return 9,dict(title=m[1],source=m[2])
    m=re.fullmatch(r"(.{5,65}?)\. (School of [A-Za-z ]+, [A-Za-z ]+ University)\.",body)
    if m and r.get('pages') and key(m[1]).startswith(key(r.get("title"))) and r["title"]:
        if not re.search(r"\(pp[.]\s*\d+\s*[-–]\s*\d+\)",r['raw']):return
        proof["unverified_prior_locator"]={"pages":r["pages"]}
        return 10,dict(title=m[1],source=m[2])


def _meeting(body,proof,r):
    if not _num(proof["first"][0]["text"]):return
    m=re.fullmatch(r"(.+?)\. (In [a-zA-Z &]+? Conference [A-Za-z ,&-]+?) \(pp\. ("+_RANGE+r")\)\. ([A-Z]{3,12})\.",body)
    if m and not r.get('pages'):
        return 11,dict(title=m[1],source=m[2],container_title=m[2][3:],pages=m[3],publisher=m[4])
    m=re.fullmatch(r"(.+?)\. (\d{4}년도 .+?학술대회논문집) \(pp\. ("+_RANGE+r")\)\. ([가-힣]{3,15}학회)\.",body)
    if m and m[4] in m[2] and r.get("doi"):
        return 12,dict(title=m[1],source=m[2],pages=m[3],publisher=m[4])
    m=re.fullmatch(r"(.+?)\. ([가-힣A-Za-z ]+학술대회 논문집), ("+_RANGE+r")\.",body)
    if m and key(m[1]).startswith(key(r.get("title")))and not r.get('source')and r.get('title'):
        return 13,dict(title=m[1],source=m[2],pages=m[3])


def _press(body,proof,r):
    prev=key(r.get("title"));old=key(r.get("source"))
    numbered=_num(proof["first"][0]["text"])
    footer=key("".join(t["text"]for t in proof["footer"])).lstrip("0123456789")
    inserted=bool(len(footer)>=6 and footer in key(r["raw"]))
    m=re.fullmatch(r"(.+?), ("+_PRESS+r" Press)\.",body)
    if m and inserted and prev==key(m[1]) and key(m[2])==key(proof["tail"][0]["text"]):
        return 14,dict(title=m[1],source=m[2],publisher=m[2])
    m=re.fullmatch(r"(.+?)\. ("+_CITY+r": "+_PRESS+r")\.",body)
    if m and inserted and not old and key(r["raw"]).endswith(key(m[2])) and prev.startswith(key(m[1])[:12]):
        return 15,dict(title=m[1],source=m[2],publisher=m[2].split(": ",1)[1])
    m=re.fullmatch(r"(.+?\?) ("+_CITY+r": "+_PRESS+r")\.",body)
    if m and not prev and len(old)>12 and key(m[1]).startswith(old) and m[2].endswith(("Press","Pub")):
        return 16,dict(title=m[1],source=m[2],publisher=m[2].split(": ",1)[1])
    m=re.fullmatch(r"[\uf000『](.+?)[\uf000』], ([가-힣]{2,5}: ([가-힣]{2,15}))\.",body)
    if m and numbered and prev==key(m[1]) and "『" in r["raw"]:
        return 17,dict(title=r["title"],source=m[2],publisher=m[3])
    m=re.fullmatch(r"(.+?)\s*, ([가-힣]{2,5}, ([가-힣]{2,15}))\.",body)
    if m and prev==key(m[1])and "『"in r["raw"]and "역"in r["authors_raw"]and not old:
        return 18,dict(title=r["title"],source=m[2],publisher=m[3])
    m=re.fullmatch(r"(.+?), ("+_CITY+r": ("+_PRESS+r"))\.",body)
    if m and numbered and prev==key(m[1]) and old.startswith(prev)and len(old)>len(prev)and key(m[1]+m[2]).startswith(old):
        return 19,dict(title=r["title"],source=m[2],publisher=m[3])
    m=re.fullmatch(r"([가-힣]+보고서\((\d{4})\.\s*\d{1,2}\))\. ([가-힣]+ [가-힣]+)\.",body)
    if (m and numbered and key(m[3])==key(r["authors_raw"])and _SERIAL.fullmatch(key(m[3]))
         and m[2]==str(r['year'])and not old):
        return 20,dict(title=m[1],source=r["authors_raw"],publisher=r["authors_raw"])
    m=re.fullmatch(r"(.+?)\. ([가-힣]{2,12}연구원)\.",body)
    if m and numbered and r.get("doi")and not old and r["doi"] in r['raw']:
        return 21,dict(title=m[1],source=m[2],publisher=m[2])
    m=re.fullmatch(r"“(.+?)”, ([A-Z][a-zA-Z &]{2,60}), (In press Corrected Proof, Available online \d{1,2} [A-Z][a-z]+ \d{4})\.",body)
    if m and inserted and prev==key(m[1])and old.startswith(key(m[2])):
        proof['separate_note']=m[3]
        return 22,dict(title=r["title"],source=m[2])



def _inside(body,r,proof,first,tail):
    s=key(r["raw"]);prev=key(r.get('title'))
    m=re.fullmatch(r"(.+?) (\(\d{1,2}(?:st|nd|rd|th) ed\.\))\. ("+_CITY+r": ("+_PRESS+r"))\.",body)
    if (m and prev.startswith(key(m[1])[:17]) and len(prev)>=20 and
            s.endswith(key(m[2]+m[3])) and key(m[3]).endswith(key(r.get('source')))
            and key(r.get('source'))and key(m[4]).endswith(key(tail))):
        return 23,dict(title=m[1]+" "+m[2],source=m[3],publisher=m[4])
    m=re.fullmatch(r"(.+?) (\([A-Z][A-Za-z -]{12,142}\))\. (PhD diss\., ([A-Za-z ]+ University))\.",body)
    if (m and len(key(m[1]))>26 and prev.startswith(key(m[1])[:23])
           and prev.endswith(key(m[2]+" PhD diss")) and key(r.get('source'))==key(m[4])
           and key(first).endswith(key(m[2])[:-len(key(tail.split(")")[0]))])):
        return 24,dict(title=m[1]+" "+m[2],source=m[3])


def _report(r,first,tail):
    from printed.reference_continued import _names
    if (r.get("title")or not r.get("source")or key(r['raw'])!=key(first) or
            not (m:=re.fullmatch(r"(.+?) ((?:19|20)\d{2})\.",first))):return
    if not (v:=re.fullmatch(r"([A-Z].{15,135}?)\. ("+_CITY+r": ("+_PRESS+r"))\.",tail)):return
    if not key(r["source"])in key(m[1]) or not (n:=_names(dict(r,source=None),m[1]+" ("+m[2]+").")):return
    if not n[1].get("authors"):return
    return 25,dict(title=v[1],source=v[2],publisher=v[3],**n[1])


def _access(body,r,proof,first,tail):
    if not _num(first)or not r.get("title"):return
    m=re.fullmatch(r"([A-Z][^?]{9,170}\?) (.+?)\. Retrieved from (https?://[A-Za-z.-]+\. [a-z]{2,6}/[A-Za-z0-9/.]+)",body)
    if (m and first.endswith(".") and key(m[3]).endswith(key(tail))and key(r["title"])==key(m[2])
          and "University"in m[2] and len(m[2])<148):
        proof["access_locator"]=m[3].replace(" ","")
        return 26,dict(title=m[1],source=m[2])
    m=re.fullmatch(r"“(.+?),” (Accessed [A-Z][a-z]{2,9} \d{1,2}, \d{4}, (https?://[a-z0-9./-]+))\.",body)
    if (m and first.endswith("Accessed")and key(m[1])==key(r['title']) and r.get('volume') and r.get("issue")
         and re.search(r"Vol\.\s*\d+, No\.\s*\d+",r['raw'])and re.fullmatch(r"https?://[a-z0-9.-]+\.[a-z]{2,5}",m[3])):
        proof["unverified_prior_locator"]={k:r[k]for k in ("volume","issue")}
        proof["access_locator"]=m[3]
        return 27,dict(title=r["title"],source=m[2])


def _readable(flow,proof,fields,k,r):
    # Recover only spaces at known line wraps. Keep all printed letters and punctuation.
    from collections import defaultdict
    if k==8:
        for name in ["title","source"]:
            v=fields[name];nt=proof["last_page"]
            w=key(v);pos=key(''.join(x['text']for x in proof["tail"])).find(w)
            cut=0
            if pos<0:
                for i in range(1,len(w)-4):
                    if key(''.join(x['text']for x in proof["tail"])).startswith(w[i:]):
                        cut=i;break
                if not cut:continue
            votes=defaultdict(set)
            for channel,units in flow.words(nt).items():
                for uid,unit in units:
                    hits=list(re.finditer(r"[a-zA-Z0-9가-힣]",unit))
                    text=''.join(m[0]for m in hits)
                    offset=text.find(w[cut:])
                    if offset<0:continue
                    sl=unit[hits[offset].start():hits[offset+len(w)-cut-1].end()]
                    if key(sl)==w[cut:]:votes[sl].add(channel)
            if not votes:continue
            sl=max(votes,key=lambda t:len(votes[t]))
            if len(votes[sl])<2:continue
            base=v[:next(m.end() for i,m in enumerate(re.finditer(r"[가-힣]",v),1)if i==cut)]+" " if cut else ""
            if base and len(key(base))>5:
                rx=r"\s*".join(map(re.escape,"".join(base.split())))
                if (found:=re.search(rx,plain(r["raw"]))) and len(found[0].split())>len(base.split()):
                    proof["spacing"].append(dict(field=name,from_raw=found[0]))
                    base=found[0]+" "
            new=base+sl
            if new!=v and re.sub(r"\s","",v)==re.sub(r"\s","",new):
                proof["spacing"].append(dict(field=name,source=sorted(votes[sl]),text=sl,page=nt))
                fields[name]=new
    if k==9:
        rows=proof["first"]+proof["tail"]
        for u,y in zip(rows,rows[1:]):
            a=re.search(r"\b([a-zA-Z]{2,10})-$",u["text"].strip())
            b=re.match(r"([a-z]{3,12})\b",y["text"].strip())
            if not a or not b:continue
            pair=a[1]+"-"+b[1];word=a[1]+b[1]
            if fields["title"].count(pair)!=1:continue
            examples=[(n,m[0])for n,t in flow.spelling().items()
                      for m in re.finditer(r"\b"+word+r"\b",t,re.I)]
            units={c for c,units in flow.words(proof["last_page"]).items()
                   if any(re.search(r"\b"+word+r"\b",p)for uid,p in units)}
            if len(examples)>=2 or len(units)>=2:
                fields["title"]=fields["title"].replace(pair,word)
                proof.setdefault("word_folds",[]).append(dict(split=pair,term=word,pdf=examples[:2],ocr=sorted(units)))


def recover(flow,rows,i):
    from printed.complete_references import _body,_joined,_balanced,title_ok
    r=rows[i]
    if not r.get("authors_raw") or not (proof:=_spread(flow,r)):return
    a,b=proof["first"],proof["tail"]
    first=_joined(plain(a[0]["text"]),a[1:])
    tail=_joined(plain(b[0]["text"]),b[1:])
    full=_joined(first,b)
    h,z,s=map(key,(first,tail,r["raw"]))
    if (len(h)<13 or len(full)>755 or h+z!=key(full)or h+z in s or s[:12]!=h[:12]or
            not _witness(flow,proof,first,tail) or len(proof['ocr_tail'])<2):return
    if any(j!=i and v.get("year")==r["year"] and key(v.get("raw")).startswith(h[:24])for j,v in enumerate(rows)):return
    body=_body(r,full)
    if not body:picked=_report(r,first,tail)
    elif s.startswith(h):
        picked=(_chapter(body,proof,r)or _meeting(body,proof,r)or _press(body,proof,r)
                or _access(body,r,proof,first,tail)or _thesis(body,proof,r))
    else:
        picked=_inside(body,r,proof,first,tail)
        if not picked and proof["footer"] and s[:22]==h[:22]:
            alt=_press(body,proof,r)
            if alt and alt[0]==15:picked=alt
    if not picked:return
    k,fields=picked
    if (not title_ok(fields["title"].strip(" .")) or not _balanced(fields["source"]) or
            not 3<=len(key(fields["source"]))<=176 or
            any(key(v)not in h+z for name,v in fields.items()if name!="authors") or
            any(r.get(x)and not fields.get(x)and not proof.get("unverified_prior_locator",{}).get(x)
                for x in ("pages","volume","issue","publisher","editor","container_title")) or
            (fields.get("pages") and not _numeric(fields["pages"]))):return
    if r.get("doi")and not fields.get("doi")and not _footer_doi(r,proof):return
    proof.update(full_text=full,mode="signed_in_book",spacing=_typography(flow,r,fields,proof))
    _readable(flow,proof,fields,k,r)
    if any(key(v)not in h+z for name,v in fields.items()if name!="authors"):return
    return NAMES[k],fields,proof
