"""Article-local candidate selection. The caller owns persistence and provenance locks."""
from copy import deepcopy
from dataclasses import dataclass
import re
import unicodedata

from layoutx.printed_geometry import key, read_printed, ocr_sources


VERSION = "print_choice_v1"


def letters(s):
    return "".join(x for x in key(s) if x.isalpha())


def field_text(meta, name):
    value = meta.get(name)
    if isinstance(value, dict):
        value = value.get("value")
    return value or ""


def normalize(s):
    return " ".join(unicodedata.normalize("NFKC", s).split())


def ordered(values):
    seen = set()
    out = []
    for v in values:
        if key(v) and key(v) not in seen:
            out.append(v)
            seen.add(key(v))
    return out


class Article:
    """Cache only the pages read in this article. No global lookup or batch access."""
    def __init__(self, pdf, units, regions=None, page_size=None):
        self.page_size = page_size
        self.regions = regions or {}
        self.pdf, self.units = pdf, units
        self.count = len(pdf)
        self._lines, self._channels, self._text = {}, {}, {}

    def lines(self, n):
        if n not in self._lines:
            self._lines[n] = read_printed(self.pdf[n-1])
        return self._lines[n]

    def channels(self, n):
        if n not in self._channels:
            self._channels[n] = {
                ch: [(uid, letters(re.sub(
                    r"(?i)</?(?:sup|sub|em|b|span|i)>|\\(?:mathrm|text|textsuperscript)\b", "", t)))
                     for uid, t in rows]
                for ch, rows in ocr_sources(self.units(n)).items()}
        return self._channels[n]

    def occurrence(self, n, s):
        word = letters(s)
        if not word:
            return {}
        matches = {}
        for ch, rows in self.channels(n).items():
            for i, (uid, text) in enumerate(rows):
                if word in text:
                    matches[ch] = [uid]
                    break
                if len(word) >= 7 and i+1 < len(rows) and word in text+rows[i+1][1]:
                    matches[ch] = [uid, rows[i+1][0]]
                    break
        return matches

    def text(self, n):
        if n not in self._text:
            page = self.pdf[n-1]
            self._text[n] = (page, page.get_textpage())
        return self._text[n]

    def reread(self, n, line):
        page, tp = self.text(n)
        x, y, right, bottom = line.box
        pad = .2*line.size
        clip=(x-pad, y-pad, right+pad, bottom+pad)
        text=page.get_textbox(clip,textpage=tp)
        if letters(line.text) not in letters(text):
            # Ligatures and standalone corporation marks can be stored at the end of
            # the content stream. Re-collect single characters inside this baseline only.
            chars=[((ch["bbox"][0]+ch["bbox"][2])/2,ch["c"])
                   for block in page.get_text("rawdict",clip=clip,flags=0)["blocks"]
                   for row in block.get("lines",()) if row["dir"][0]>.98
                   for span in row["spans"]for ch in span["chars"]
                   if abs(ch["origin"][1]-line.baseline)<.29*line.size]
            physical="".join(t for _,t in sorted(chars))
            if letters(line.text) and letters(line.text) in letters(physical):
                return physical
        return text


@dataclass(frozen=True)
class ScannedCredit:
    uid: str
    text: str
    box: tuple

    def record(self):
        return dict(text=self.text, box=self.box, uid=self.uid, source="scanned_footnote")

    def supported(self, article, n):
        import fitz
        if article.lines(n) or not article.page_size:
            return False
        matches=[u for u in article.units(n) if u.get("uid")==self.uid and u.get("type")=="Footnote"]
        if len(matches)!=1 or matches[0].get("main_text")!=self.text:
            return False
        size=article.page_size(n)
        page=article.pdf[n-1]
        box=tuple(round(x*scale/total,2) for x,scale,total in
                  zip(matches[0]["box"],[page.rect.width,page.rect.height]*2,list(size)*2))
        if box!=self.box or box[1]<.6*page.rect.height or box[3]>page.rect.height:
            return False
        pix=page.get_pixmap(clip=fitz.Rect(box), colorspace=fitz.csGRAY)
        pixels=pix.samples
        if not pixels:
            return False
        fraction=sum(x<150 for x in pixels)/len(pixels)
        return .008<fraction<.65


@dataclass
class Offer:
    rule: str
    changes: dict
    bands: list
    anchors: list
    cause: str
    proof: dict

    def record(self):
        return dict(rule=self.rule, fields=list(self.changes), cause=self.cause,
                    bands=[dict(page=n, rows=[t.record() for t in rows]) for n, rows in self.bands],
                    anchors=self.anchors, proof=self.proof)


def putative_addition(old, new):
    """The *only* exception for a generated roster is a previously absent roman string."""
    if not old or len(old) != len(new):
        return False
    added = False
    for x, y in zip(old, new):
        if x == y:
            continue
        if x.get("roman") or not y.get("roman") or dict(x, roman=y["roman"]) != y:
            return False
        added = True
    return added


def guard(article, stable, candidate, *, locked, hard, disabled):
    report = {}
    def reject(reason):
        return False, dict(report, reason=reason)
    if candidate.rule in disabled:
        return reject("disabled")
    change = candidate.changes
    if not change or not candidate.cause or not candidate.bands or not candidate.anchors:
        return reject("unproven")
    if any(not v or v == stable.get(f) for f, v in change.items()):
        return reject("empty_or_unchanged")
    if set(change) & set(hard):
        return reject("reviewed")
    for f in change:
        if f in locked:
            if (f != "authors" or "authors_en" in hard or "authors_en" in locked
                    or not putative_addition(stable["authors"], change["authors"])):
                return reject("protected")
            report["blank_roman_only"] = True
    if "authors" in change:
        if "authors_en" in set(locked)|set(hard):
            if [(p.get("name"),p.get("roman")) for p in change["authors"]] != [
                    (p.get("name"),p.get("roman")) for p in stable.get("authors",[])]:
                return reject("protected_roman")
        if "affiliations" in set(locked)|set(hard):
            if [p.get("affiliation") for p in change["authors"] if p.get("affiliation")] != [
                    p.get("affiliation") for p in stable.get("authors",[]) if p.get("affiliation")]:
                return reject("protected_link")
        names = [key(p.get("name")) for p in change["authors"]]
        if not all(names) or len(set(names)) != len(names):
            return reject("ambiguous_identity")
        if any(p.get("source") in {"odps_manual", "publisher_registry", "web_record"}
               for p in stable.get("authors", [])):
            return reject("curated")
    if "affiliations" in change:
        previous={key(v) for v in stable.get("affiliations",[]) if isinstance(v,str)}
        for value in change["affiliations"]:
            label=key(value)
            if label in previous:
                continue
            if re.search(r"(?:교수|강사|박사(?:과정|수료)?|과정수료|과정생|전임연구원|선임연구원|석사과정|공동저자|교신저자)$",label):
                return reject("appointment_leak")
            if any(label.startswith(s) and re.fullmatch(r"(?:수석|선임|전임)?연구원",label[len(s):])
                   for s in previous if s):
                return reject("role_only_extension")
    # Recover text from the rectangles again, rather than trusting the parser's joined value.
    visible, scans = {}, {}
    for n, rows in candidate.bands:
        if n<1 or n>article.count or not rows:
            return reject("invalid_region")
        for row in rows:
            if isinstance(row, ScannedCredit):
                if not row.supported(article,n) or set(change)!={"affiliations"}:
                    return reject("unverified_scan")
                scans.setdefault(n,[]).append(row)
            else:
                visible.setdefault(n,[]).append(letters(article.reread(n,row)))
    proof = []
    for n, s in candidate.anchors:
        term = letters(s)
        found = term and (any(term in t for t in visible.get(n, []))
                          or term in "".join(visible.get(n, [])))
        sources = article.occurrence(n, s)
        if n in scans:
            ids={v.uid for v in scans[n] if term and term in letters(v.text)}
            sources={ch:u for ch,u in sources.items() if any(q in ids for q in u)}
            if len(sources)<2:
                return reject("scan_without_consensus")
        proof.append(dict(page=n, text=s, pdf=bool(found), raster=n in scans, ocr=sources))
    report["attested"] = proof
    if not all(x["pdf"] or x["raster"] for x in proof):
        return reject("outside_physical_rows")
    if not all(x["ocr"] for x in proof):
        return reject("ocr_not_confirmed")
    return True, dict(report, reason="raster_and_independent_ocr" if scans else "printed_boundary_and_ocr")


def _attach_names(original, earlier, candidate):
    """Combine an independently printed affiliation with the same ordered native roster."""
    if not original or not len(original)==len(earlier)==len(candidate):
        return
    combined=[]
    for x,y,z in zip(original,earlier,candidate):
        if not z.get("native_source") or (z.get("roman") or "") != (x.get("roman") or x.get("name")):
            return
        if any(x.get(k)!=y.get(k) for k in set(x)|set(y) if k!="affiliation"):
            return
        if any(x.get(k)!=z.get(k) for k in set(x)|set(z) if k not in ("name","roman","native_source")):
            return
        row=deepcopy(z)
        if "affiliation" in y:
            row["affiliation"]=y["affiliation"]
        combined.append(row)
    return combined


def decide(stable, article, providers, *, locked=(), hard=(), disabled=()):
    """Return a raw challenger, a chosen snapshot and the independent recheck log."""
    result, alternative = deepcopy(stable), deepcopy(stable)
    audit = dict(version=VERSION, rules={}, decisions=[])
    used = set()
    for module in providers:
        audit["rules"].update({name:"disabled" if name in disabled else "no_closed_region"
                               for name in module.RULES})
        for proposal in module.proposals(stable, article):
            if proposal.rule not in module.RULES:
                raise ValueError("undeclared rule")
            proposal.changes = {k:v for k,v in proposal.changes.items() if stable.get(k)!=v}
            if not proposal.changes:
                continue
            item = proposal.record()
            item["version"] = module.VERSION
            group = set(proposal.changes)
            combined=None
            if group=={"authors"} and "authors" in used:
                combined=_attach_names(stable.get("authors"),result["authors"],proposal.changes["authors"])
            if combined:
                proposal.changes["authors"]=combined
                item["composed_with_prior_affiliation"]=True
            # Bind a dependent reading to the *exact* successful prior result. For a
            # signed profile permit only lossless separation of an honorific. For
            # a bilingual institution list permit appending missing names only.
            dependency=proposal.proof.get("prerequisite")
            joint=False
            if dependency:
                f=dependency["field"]
                allowed=f in {"abstract","abstract_en"}
                if (f=="authors" and group=={f} and proposal.rule=="honorific_parallel_profile"
                        and dependency["rule"]=="closing_profile_lines"):
                    from printed.complete_honorifics import separated
                    allowed=separated(result[f],proposal.changes[f])
                if (f=="affiliations" and group=={f} and proposal.rule in
                        {"finish_second_numbered_list","detached_terminal_institution_index"}
                        and dependency["rule"]=="numbered_native_credits"):
                    from printed.complete_institution_rows import simple_append
                    allowed=simple_append(result[f],proposal.changes[f])
                joint=(group=={f} and allowed and f in used and
                       field_text(result,f)==dependency["value"] and
                       any(entry["choice"]=="B" and entry["fields"]==[f] and
                           entry["rule"]==dependency["rule"] for entry in audit["decisions"]))
            if dependency and not joint:
                good, evidence = False, dict(reason="missing_preceding_reading")
            elif group & used and not combined and not joint:
                good, evidence = False, dict(reason="earlier_supported_region")
            else:
                good, evidence = guard(article, stable, proposal, locked=locked, hard=hard, disabled=disabled)
                # Confidence measures agreement, not the strength of the rule.
                if good and "folios" in proposal.proof:
                    ballots=[]
                    for source in proposal.proof["folios"]:
                        page=source["page"]
                        u=next((item for item in article.units(page)if item["uid"]==source["uid"]),{})
                        text=str(source["number"])
                        channels={v["ch"] for v in u.get("readings") or () if v.get("ch") and
                                  re.search(r"(?<!\d)"+re.escape(text)+r"(?!\d)",v.get("text")or"")}
                        ballots.append(channels)
                    intersection=sorted(set.intersection(*ballots)) if ballots else []
                    if proposal.proof.get("pdf_only_numbers"):
                        intersection=[]
                    evidence["folio_agreement"]=intersection
                    if "pages" in proposal.changes and not proposal.proof.get("inferred_start"):
                        level="high" if len(intersection)>=3 else "mid" if len(intersection)>=2 else "low"
                        proposal.changes["pages"]["confidence"]["level"]=level
                if proposal.rule not in disabled:
                    alternative.update(deepcopy(proposal.changes))
                if good:
                    used.update(group)
                    result.update(deepcopy(proposal.changes))
            item.update(choice="B" if good else "A", check=evidence)
            if not good:
                item["held"] = proposal.changes
            audit["rules"][proposal.rule] = "selected" if good else evidence["reason"]
            audit["decisions"].append(item)
    return alternative, result, audit

