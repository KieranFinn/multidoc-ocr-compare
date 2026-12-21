"""Close a single physical citation when the OCR block contains multiple works."""
import re
from printed.reference_pages import key,plain
from printed.reference_register import _linegroup

NAMES=("quote_different_from_one_channel","heading_with_damaged_name",
       "doi_after_korean_heading","imprint_on_scanned_rows","imprint_word_over_page",
       "locator_after_two_column_break","italic_imprint_over_gutter",
       "dissertation_before_another_author","press_before_other_column",
       "proceedings_before_other_column")

def _band(flow,n,block):
    t=key("".join(x["text"]for x in block))
    if not t or t not in flow.at(n)["stream"] or not _linegroup(block):
        return
    z=flow.locate(n,t)
    if z and z[3:]==(0,0):
        return dict(page=n,rows=block,column=z[0],ocr=flow.ocr(n,t))


def _scan(flow,r,fields):
    n=r["page"]
    if not flow.scan_reader or not flow.read_units or flow.at(n)["stream"] or any(flow.at(n)["columns"]):
        return
    s=plain(r["raw"])
    if (not re.fullmatch(r"[가-힣]{2,4}(?:, (?:[가-힣]{2,4}|[A-Z][a-z]{2,18}))* "
                    r"\((?:19|20)\d{2}\)\. [가-힣 ·]{9,75}\. [가-힣]{3,16}, \d+\(\d+\), pp\. *\d+-\d+\.",s)
           or not fields.get("title") or not fields.get("source") or not fields.get("pages") or
           key(fields['title']+fields['source'])!=key(r["title"]) or
           key(r.get('pages'))!=key(fields['pages']) or
           key(r.get('source'))!=key(fields.get("volume"))+key(fields.get("issue"))):
        return
    group=flow.read_units(n)
    for i,u in enumerate(group):
        if (i<1 or i+1>=len(group) or u["uid"]!=r["uid"] or u["type"]!="Text" or u["box"]!=r["box"]
                or plain(u["main_text"])!=s):continue
        if not all(w["type"]=="Text" and abs(u["box"][0]-w["box"][0])<.08*(w["box"][3]-w["box"][1])
                   and re.search(r"\((?:19|20)\d\d\)",w.get("main_text")or"")
                   for w in [group[i-1],group[i+1]]):continue
        if group[i-1]["box"][3]>u["box"][1] or group[i+1]["box"][1]<u["box"][3]:continue
        votes={t['ch']:[u["uid"]] for t in u.get("readings")or() if t.get("ch") and plain(t.get("text"))==s}
        if len(votes)<3 or len(votes)!=len(u.get("readings")or()):continue
        visual=flow.scan_reader(n,u)
        if not visual:return
        return NAMES[3],fields,dict(mode="scan",page=n,rows=[dict(box=visual["box"],text=s)],
               ocr=votes,raster=visual,full_text=s,neighbor_units=[group[i-1]["uid"],group[i+1]["uid"]])


def _substitution(flow,r,base,fields):
    from printed import complete_references as cr
    if (base not in("serial_decorated_source","serial_journal_in_title")
            or not r.get("pages") or r.get("style")!="authoryear" or not r.get("authors")
            or not all(re.fullmatch("[가-힣]{2,4}",v)for v in r["authors"])):
        return
    n=r["page"];raw=plain(r['raw'])
    if not re.search("[一-鿿]|[가-힣][a-z]{2,}",raw):return
    if len(flow.at(n)["columns"])!=1 or not fields.get("source"):return
    all_rows=flow.at(n)["columns"][0]
    token=key(fields["source"])+key(fields.get("volume"))+key(fields.get("issue"))+key(r.get("pages"))
    if r.get("doi"):token+=key("http://dx.doi.org/"+r["doi"])
    hit=flow.locate(n,token)
    if not hit or hit[4]:return
    stop=hit[2]+1
    for begin in range(max(0,stop-4),stop-1):
        block=all_rows[begin:stop]
        cert=_band(flow,n,block)
        if not cert or len([k for k,v in cert["ocr"].items()if r["uid"]in v])<2:continue
        printed=plain(" ".join(t["text"]for t in block))
        s=printed
        if r.get("doi"):
            link=block[0]["text"].endswith("http://")and "http:// dx.doi.org/"+r["doi"]
            if not link or not s.endswith(link):continue
            s=s[:-len(link)].strip()
        match=cr._AUTHOR_YEAR.fullmatch(s)
        if not match or match["year"]!=str(r["year"]):continue
        z=cr._imprint(match["body"])
        if not z:continue
        info=cr._boundary(z[0])
        if (not info or key(info[1])!=key(fields["source"])
                or any(key(z[1].get(k))!=key(fields.get(k))for k in("volume","issue","pages"))):
            continue
        name=match["names"].rstrip(" .")
        heading=info[0]
        cert.update(full_text=printed,mode="two_channel_heading",base_rule=base)
        if base=="serial_decorated_source":
            if (len(block)!=3 or key(name)!=key(r["authors_raw"]) or info[2]!="quoted"
                    or key(r["container_title"])!=key(info[1]) or not s.count("『")==s.count("』")==1
                    or not re.fullmatch(r"[가-힣 ]{20,100}",heading) or not flow.read_units):continue
            unit=next((u for u in flow.read_units(n) if u["uid"]==r["uid"]),{})
            m=cr._AUTHOR_YEAR.fullmatch(plain(unit.get("main_text")))
            if not m or key(m[0])!=key(s):continue
            quoted=cr._enclosed(m["body"])
            if not quoted or key(quoted[0])!=key(heading):continue
            if r.get("publisher") and key(r.get("publisher"))==key(r.get("pages")):
                cert["unverified_prior_locator"]={"publisher":r["publisher"]}
            return NAMES[0],dict(fields,title=quoted[0]),cert
        names=name.split(", ")
        if (len(names)!=len(r["authors"]) or names[1:]!=r["authors"][1:]
                or not re.fullmatch("[가-힣]{3}",names[0]) or names[0][:2]!=r["authors"][0][:2]
                or not fields.get("title") or re.search("[一-鿿]|[가-힣][a-z]{2,}",heading)
                or key(fields["title"])[-8:]!=key(heading)[-8:] or len(block)!=2):
            continue
        if r.get("doi"):
            if len(names)!=1 or not re.search("[一-鿿]",fields["title"]):continue
            ix=2
        else:
            if len(names)<2 or not re.search("[가-힣][a-z]{2,}",fields["title"]):continue
            ix=1
            first=re.search("[가-힣]+$",plain(block[0]["text"]))
            second=re.match("[가-힣]+",plain(block[1]["text"]))
            if first and second and first[0]+second[0]in fields["title"]:
                heading=heading.replace(first[0]+" "+second[0],first[0]+second[0])
        return NAMES[ix],dict(fields,title=heading,authors_raw=name,authors=names),cert


def _cross_page(flow,r,fields):
    from printed import complete_references as cr
    n=r['page']
    if (not r.get("authors") or not fields.get("title")or not fields.get("source")
            or not fields.get("issue")or not fields.get("volume")or not fields.get("pages")
            or not all(re.fullmatch("[가-힣]{3}",s)for s in r["authors"])
            or n>=flow.count or not re.search(r"\. https://",r["raw"])
            or len(flow.at(n)["columns"])!=2):return
    second=flow.at(n+1)
    if len(second["columns"])!=2:return
    right=flow.at(n)["columns"][1]
    left=second["columns"][0]
    if len(right)<4 or len(left)<7:return
    label=left[0];start=right[-1];last=left[1];size=start["size"]
    if (not .1*second["height"]<label["baseline"]<.16*second["height"] or
        start["baseline"]<.78*flow.at(n)["height"] or
        not 2.6*size<last["baseline"]-label["baseline"]<5.2*size or abs(last["size"]-size)>.85):
        return
    if len(r["authors"])==1:
        ix=4;head=[start];tail=left[1:5]
        if (not re.fullmatch("[가-힣]{3} \\(\\d{4}\\)\\. [가-힣 ]{6,32}",plain(start["text"]))
            or not plain(tail[2]["text"]).startswith("https://") or not tail[3]["text"].startswith("?")
            or not re.fullmatch(r"[A-Z][a-z]+, \d+\(\d+\), \d+-\d+\.",plain(tail[1]["text"]))):
            return
    else:
        ix=5;head=right[-2:];tail=left[1:3]
        if (not re.fullmatch(r"\d+-\d+\.",plain(last["text"])) or
            not tail[1]["text"].startswith("https://") or not _linegroup(head)):
            return
    follow=left[1+len(tail)]
    if (not re.match(r"[가-힣]{3}\s*\(\d{4}\)",plain(follow["text"])) or
        not 1.1*size<tail[0]["box"][0]-follow["box"][0]<2.7*size or
        any(abs(t["box"][0]-tail[0]["box"][0])>.76*size or not .9*size<t["baseline"]-p["baseline"]<2.5*size
            for p,t in zip(tail,tail[1:]))):return
    original=key(r["raw"])
    pre=plain(" ".join(t["text"]for t in head))
    post=plain(" ".join(t["text"]for t in tail))
    first=flow.ocr(n,key(pre));end=flow.ocr(n+1,key(post))
    if (not first or not end or key(pre)not in flow.at(n)["stream"]or key(post)not in second["stream"]
        or flow.locate(n,key(pre))!=(1,len(right)-len(head),len(right)-1,0,0)
        or flow.locate(n+1,key(post))!=(0,1,len(tail),0,0)):
        return
    address=post[post.index("https://"):].replace(" ","")
    txt=pre+" "+post[:post.index("https://")].strip()
    a=cr._AUTHOR_YEAR.fullmatch(txt)
    if not a or a["year"]!=r["year"]:return
    point=cr._imprint(a["body"])
    if not point or any(key(point[1].get(k))!=key(fields.get(k)) for k in ("volume","issue","pages")):return
    proof=dict(first_page=n,last_page=n+1,first_column=1,last_column=0,
               style="page",first=head,tail=tail,ocr_first=first,ocr_tail=end,access_locator=address,
               full_text=txt+" "+address,running_head=label,following=follow,mode="serial_over_page")
    if ix==4:
        if (key(a["names"])!=key(r["authors_raw"]) or len(first)<2 or
            len(flow.ocr(n+1,key("".join(t["text"]for t in tail[:2]))))<2):return
        branch=cr._boundary(point[0])
        if not branch or key(branch[0])!=key(fields["title"]):return
        src=fields["source"]+" "+plain(tail[1]["text"]).split(",")[0]
        if key(src)!=key(branch[1])or not re.fullmatch("[A-Z][A-Za-z ]+ [A-Z][a-z]+",src):return
        return NAMES[ix],dict(fields,source=src),proof
    names=a["names"].strip(" .").split(", ")
    if (len(end)<2 or len(names)!=len(r["authors"]) or names[1:]!=r["authors"][1:]
            or not re.fullmatch("[가-힣]{3}",names[0]) or names[0][::2]!=r["authors"][0][::2]
            or not original.endswith(key(address)) or key(point[0])!=key(fields["title"]+fields["source"])):return
    if not (p:=cr._boundary(point[0])) or key(p[0])!=key(fields["title"]):return
    return NAMES[ix],dict(fields,title=p[0],authors_raw=", ".join(names),authors=names),proof

def _two_italics(flow,r):
    from printed import complete_references as cr
    if (r.get("grammar")!="italic" or r.get("volume") or r.get("pages")
           or not r.get("title") or not r.get("year") or "\n" not in r["raw"]):return
    split=re.fullmatch(r"(.{28,490}?) \*([A-Z][A-Za-z ]{5,85})\*\s*\n\s*"
                       r"\*([A-Z][A-Za-z ]{5,70})\*, (\d{1,3}), (\d{1,6})\.",r["raw"])
    if (not split or key(split[2])!=key(r["title"]) or len(split[2].split())<3
            or not cr._journal(split[2]+" "+split[3])):return
    para=flow.across(r["page"],r["raw"])
    if (not para or para["style"]!="column" or len(para["tail"])!=1 or
        not _linegroup(para["first"]) or min(len(para["ocr_first"]),len(para["ocr_tail"]))<2 or
        not key(para["first"][-1]["text"]).endswith(key(split[2])) or
        key(para["tail"][0]["text"])!=key(split[3]+split[4]+split[5])):return
    t=cr._body(r,split[1])
    if not t or not t.endswith(".") or not cr.title_ok(t[:-1]):return
    source=split[2]+" "+split[3]
    return NAMES[6],dict(title=t[:-1],source=source,volume=split[4],pages=split[5]),para


def _detached(flow,r,base):
    from printed import complete_references as cr
    parts=r["raw"].splitlines()
    if len(parts)not in(2,3) or not r.get("title") or not r.get("year"):return
    tail=plain(parts[-1]).replace("*","")
    first=plain(" ".join(parts[:-1])).replace("*","")
    body=cr._body(r,first)
    if not body or not first.endswith(".") or len(key(tail))<21:return
    n=r["page"];found=flow.locate(n,key(first))
    if not found or found[3:]!=(0,0):return
    c,a,b=found[:3];columns=flow.at(n)["columns"];col=columns[c]
    if c!=0 or len(col)<=b+2:return
    band=col[a:b+1];after=col[b+1];sz=band[0]["size"]
    cert=_band(flow,n,band)
    if (not cert or len(cert["ocr"])<2 or len(band)<2 or
        abs(after["box"][0]-band[0]["box"][0])>.5*sz or
        not .7*sz<after["baseline"]-band[-1]["baseline"]<2.6*sz):
        return
    cert.update(mode="reset_after_work",full_text=first,following=after,base_rule=base,extraneous=tail)
    m=re.fullmatch(r"(.{10,190}?), ([A-Z][A-Za-z ]{3,54} University Doctoral Dissertation\. "
                   r"[A-Z][A-Za-z ]{3,38}, [A-Z]\.[A-Z]\.[A-Z]\.)",body)
    if m and base=="serial_comma_in_title" and len(columns)==1:
        if (not key(tail).startswith(key(r["authors_raw"])) or not key(after["text"]).startswith(key(r["authors_raw"]))
            or not tail.endswith(").") or key(m[1])!=key(r["title"])
            or not re.search(r"[, ]\d+\(\d+\)\.$",tail)
            or not key(tail).startswith(key(after["text"])) or not cr.title_ok(m[1])
            or not flow.ocr(n,key(after["text"]))):return
        return NAMES[7],dict(source=m[2].rstrip(".")+"."),cert
    if (not r.get("pages") or len(columns)!=2 or len(columns[1])<4 or
        not key(tail).endswith(key(r["pages"])) or not flow.ocr(n,key(tail))
        or not re.search(r"\(\d{4}\)|^[A-Z][-A-Za-z]+, [A-Z]\.",after["text"])):return
    other=columns[1]
    if (not key(other[0]["text"]+other[1]["text"]).startswith(key(tail))
            or not other[0]["baseline"]<.23*flow.at(n)["height"]
            or not any(re.search(r"https?://doi[.]org/",t["text"])for t in other[1:3])):return
    cert.update(other_column=other[:3],unverified_prior_locator=dict(pages=r["pages"]))
    book=re.fullmatch(r"([A-Z][a-zA-Z ]{10,80})\. ([A-Z][A-Za-z ]{2,46} Press)\.",body)
    if (book and base=="serial_journal_in_title" and key(book[1]+book[2])in key(r["title"])
           and not r.get("publisher")):
        return NAMES[8],dict(title=book[1],source=book[2],publisher=book[2]),cert
    conf=re.fullmatch(r"([가-힣0-9 ]{7,58})\. ((?:19|20)\d{2}년 [가-힣.· ]+심포지엄), ([가-힣]{5,29})\.",body)
    if (conf and base=="serial_comma_in_title" and key(conf[1]+conf[2])==key(r["title"])
            and conf[3] in conf[2] and not r.get("publisher") and not r.get("container_title")):
        return NAMES[9],dict(title=conf[1],source=conf[2]+", "+conf[3],publisher=conf[3],container_title=conf[2]),cert


def recover(flow,r,base,fields):
    if r.get("style")!="authoryear" or not r.get("year")or not r.get("title"):return
    if not base:return _two_italics(flow,r)
    if base=="serial_journal_in_title":
        if loc:=_scan(flow,r,fields):return loc
        if spread:=_cross_page(flow,r,fields):return spread
    if base in ("serial_journal_in_title","serial_comma_in_title"):
        if split:=_detached(flow,r,base):return split
    return _substitution(flow,r,base,fields)
