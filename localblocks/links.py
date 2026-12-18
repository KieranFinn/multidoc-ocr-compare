"""Resolve a printed citation against only the bibliography of its own paper.

Location is not a tiebreaker between different works. Keep the original span and
indices of possible targets when the printed identifier underdetermines a work.
"""
from collections import defaultdict
import re
import unicodedata

FEATURE="citation_identity"
GROUPS="citation_numeric_groups"
_YEAR=re.compile(r"(?<!\d)((?:1[6789]|20)\d{2})([a-z]?)(?!\d)",re.I)
_ET=re.compile(r"(?i)(?:\s*\bet\.?\s+al\.?|\s*\betc\.?|(?<=[가-힣一-鿿A-Za-zÀ-ž])\s*(?:등|외)(?:\s*\d+\s*인)?)\s*[,，.]*$")
_HTML=re.compile(r"(?i)</?(?:sup|sub|b|i|em|strong|span)>")
_SPLIT=re.compile(r"(?i)\s*(?:[&·•⋅∙・ㆍ․，,;；、/]|(?<=\s)(?:and|und|et|with)(?=\s)|(?<=[가-힣])(?:와|과)\s+(?=[가-힣]))\s*")
_NUMLABEL=re.compile(r"^\s*(?:\[\s*\d{1,3}\s*\]|\(?\d{1,3}[.)])\s*")
_START=re.compile(r"^([^\d「『“\"/:;]{2,170}?)[,. (（]+\s*((?:1[6789]|20)\d{2})([a-z]?)(?=[ .,，:)）])")
_MARK=re.compile(r"^(?:[_━―—─－-]{2,})")

def plain(t):
    return unicodedata.normalize("NFKC",_HTML.sub("",str(t or ""))).strip()

def key(t):
    # Hyphen, diacritics and source-specific separators do not change an author token.
    return "".join(c for c in unicodedata.normalize("NFKD",t.casefold())if c.isalnum()) if not re.search("[가-힣]",t) else "".join(c for c in t.casefold()if c.isalnum())

def tokens(t):
    return tuple(k for s in _SPLIT.split(t) if len(k:=key(s))>=2 and k not in ("and","und","et","al","jr","eds"))

def names(kind, token, year, literal, left):
    value=plain(token).strip(" ,.;()")
    explicit=plain(literal).strip("(（[. ")
    if kind=="parenthetical" and (hit:=_YEAR.search(explicit)):
        front=explicit[:hit.start()].strip(" ,.;")
        if front and key(front).startswith(key(value))and len(front)<=145:
            value=front
    if kind=="narrative":
        # A reverse lookup may have retained the last author alone. Bring in
        # only the immediately preceding name with a visible joiner.
        # The citation grammar can begin after a hyphen or apostrophe.
        # Restore only an uninterrupted printed surname, before looking left.
        prefix=re.search(r"(?:^|[\s(,;])([A-ZÀ-Ž][A-Za-zÀ-ž'’-]{0,35}[-’'])$",left)
        if prefix and re.fullmatch(r"[A-ZÀ-Ž][A-Za-zÀ-ž'’-]{1,35}",value):
            value=prefix[1]+value
            left=left[:prefix.start(1)]
        suffix=re.search(r"(?:^|[\s(,;])([A-ZÀ-Ž][A-Za-zÀ-ž'’-]{1,28}|[가-힣]{2,4})\s*(?:&|and|와|과|·|ㆍ|․)\s*$",plain(left))
        if suffix and key(suffix[1])!=key(value) and not re.search(r"\bet\s+al",value,re.I):
            value=suffix[1]+" & "+value
    parts=tokens(_ET.sub("",value))
    return parts

def lead(row):
    raw=_NUMLABEL.sub("",plain(row.get("raw")))
    authors=plain(row.get("authors_raw")or";".join(row.get("authors")or[]))
    head=_START.match(raw)
    year=plain(row.get("year")).lower()
    src="parsed"
    if head:
        text,yy,suffix=head.groups()
        if _MARK.match(text):
            text=authors
        if key(text)and (not key(authors)or key(text).startswith(key(authors))or key(authors).startswith(key(text))):
            if year[:4]==yy and suffix:
                year=yy+suffix.lower()
                if key(authors)==key(text)+suffix.lower():authors=text
            if not key(authors) or len(key(text))>len(key(authors)):
                authors=text
                src="printed_byline"
    # Handle labels accidentally read as part of the author in a numbered list.
    if row.get("num")is not None:
        authors=re.sub(r"^\s*"+re.escape(str(row["num"]))+r"[. \])]+","",authors)
    return authors,year,src

def identity(row):
    text,year,src=lead(row)
    words=tokens(_ET.sub("",text))
    joined=key(text)
    # Preserve word boundaries. Short surnames cannot be found inside unrelated names.
    lex=set(words)
    if joined:lex.add(joined)
    for alias in re.findall(r"\(([^()]{3,80})\)",text):
        if re.fullmatch(r"[A-Za-zÀ-ž가-힣][A-Za-zÀ-ž가-힣 .'-]+",alias):lex.add(key(alias))
    for person in row.get("authors")or[]:
        t=key(plain(person))
        if len(t)>=2 and t in joined:lex.add(t)
    for bit in re.findall(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*",text):
        if len(bit)>1:lex.add(key(bit))
    return dict(byline=joined,names=lex,first=words[0] if words else joined,year=year,
                origin=src,source=key(plain(row.get("raw"))))

def fit(who,r):
    if not who:return 0
    first=who[0]
    words=r["names"];byline=r["byline"]
    if not byline:return 0
    if (len(who)==1 and re.fullmatch("[一-鿿]{2}",first) and re.fullmatch("[一-鿿]{3,5}",r["first"])
            and r["first"].startswith(first)):return 4
    if first not in words and not (len(first)>=4 and byline.startswith(first)and not first.isascii()):
        return 0
    # Require co-authors in the order used by the citation.
    at=0
    for name in who:
        if name not in words and not (len(name)>=3 and not name.isascii()):return 0
        pos=byline.find(name,at)
        if pos<0:return 0
        at=pos+len(name)
    if "".join(who)==byline:return 5
    if first==r["first"] or (r["first"].startswith(first) and first in words):return 4
    if len(who)==1 and r["first"].endswith(first):return 3
    return 2

def candidates(who,r):
    # Keep uncertain OCR spellings available for review, never promote a
    # one-character discrepancy to a confirmed target by year alone.
    first=who[0]
    if any(w in r["names"] for w in who):return True
    if len(first)>=3 and r["first"].endswith(first):return True
    if len(first)<5:return False
    from metapy.cspan import _edit_distance_le1
    return any(abs(len(first)-len(s))<=1 and _edit_distance_le1(first,s) for s in r["names"])

def numeric_groups(sentence):
    regex=r"\[\s*\d{1,3}(?:\s*[,，;–—~-]\s*\d{1,3})+\s*\]"
    for m in re.finditer(regex,sentence):
        values=[]
        for part in re.split(r"[,，;]",m[0][1:-1]):
            bounds=list(map(int,re.findall(r"\d+",part)))
            if len(bounds)==1:values+=bounds
            elif len(bounds)==2 and bounds[0]<bounds[1] and bounds[1]-bounds[0]<=30:
                values.extend(range(bounds[0],bounds[1]+1))
            else:break
        else:
            if 1< len(values)<=40 and len(values)==len(set(values)) and min(values)>=1:
                yield m.start(),m.end(),tuple(values)

class Index:
    def __init__(self, refs):
        self.rows=[identity(r) for r in refs]
        self.year=defaultdict(list);self.num=defaultdict(list)
        labelled=defaultdict(list)
        for i,row in enumerate(self.rows):
            if row["year"]:self.year[row["year"][:4]].append(i)
            k=refs[i].get("num")
            if type(k)is int:
                self.num[k].append(i)
                if re.match(r"^\[\s*"+str(k)+r"\s*\]",plain(refs[i].get("raw"))):labelled[k].append(i)
        # A standalone continuation with a copied index is not a second
        # numbered work. Competing printed ordinals remain ambiguous.
        for k,values in labelled.items():
            other=[i for i in self.num[k] if i not in values]
            if other and all(re.match(r"(?i)^(?:doi\s*:|https?://(?:dx\.)?doi\.org/)",plain(refs[i].get("raw"))) for i in other):
                self.num[k]=values
        self.cache={}

    def group_hits(self,sentence):
        if len(self.num)<3:return
        for start,end,ordinals in numeric_groups(sentence):
            if all(len(self.num.get(k,()))==1 for k in ordinals):
                yield (start,end,"numeric",ordinals)

    def resolve(self,kind,value,year,text,left,number=None):
        if kind=="numeric":
            if isinstance(number,tuple):
                group=tuple(self.num[n][0] for n in number)
                return group,group,"printed_ordinal_group"
            pool=self.num.get(number,())
            return self.decide(pool,"printed_ordinal")
        who=names(kind,value,year,text,left)
        year=year.lower()
        separate=bool(_ET.search(value))
        cache_key=(who,year,separate)
        if cache_key not in self.cache:
            self.cache[cache_key]=self._resolve(who,year,separate)
        return self.cache[cache_key]

    def _resolve(self,who,year,separate=False):
        if not who:return (),(),"absent_name"
        pool=self.year.get(year[:4],[])
        named=[(score,i)for i in pool if (score:=fit(who,self.rows[i]))]
        if len(year)>4 and named:
            full=[(s,i)for s,i in named if self.rows[i]["year"]==year]
            if not full:return (),tuple(i for s,i in named),"unresolved_suffix"
            named=full
        if named:
            high=max(s for s,i in named)
            tied=[i for score,i in named if score==high]
            if high==2 and separate:return (),tuple(tied),"not_lead_author"
            return self.decide(tied,"name_and_date" if len(who)==1 else "ordered_names_and_date")
        uncertain=tuple(i for i in pool if candidates(who,self.rows[i]))
        if uncertain:return (),uncertain,"author_conflict"
        alternatives=[i for i,r in enumerate(self.rows) if fit(who,r)>=3]
        if alternatives:return (),tuple(alternatives),"date_conflict"
        return (),(),"year_only" if pool else "absent"

    def decide(self,indices,method):
        indices=tuple(indices)
        if not indices:return (),(),"missing_ordinal"
        if len(indices)==1:return indices,indices,method
        if len({self.rows[i]["source"]for i in indices})==1:
            return (indices[0],),indices,"same_printed_text"
        return (),indices,"ambiguous_"+method
