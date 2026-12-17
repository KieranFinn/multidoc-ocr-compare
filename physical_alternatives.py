"""Independently enumerate closed printed regions, including competitors rejected upstream."""
if __package__:
    from .layoutx import printed_title_bands as titles, printed_abstract_flow as abstracts
else:
    from layoutx import printed_title_bands as titles, printed_abstract_flow as abstracts


def extract(document, pages, units):
    out = {}
    def read(n):
        return pages.get(n) or document[n-1].get_text()
    for band, text, parts, notes, bound, channels in titles._candidates(
            document, pages, units, read, set(), len(document)):
        lang = titles._lang(text)
        if not lang:
            continue
        field = "title_en" if lang == "latin" else "title"
        out.setdefault(field, []).append(dict(
            value=text, page=band.page, boundary=bound, lines=[r.record() for r in band.rows],
            following=band.after[0].text, notes=notes, support=channels,
            location="end" if band.closing else "front"))
    for seq, text in abstracts._read(document):
        lang = abstracts._language(text)
        if not lang:
            continue
        field = "abstract_en" if lang == "latin" else "abstract"
        out.setdefault(field, []).append(dict(
            value=text, page=seq[0].page, pages=[p.page for p in seq],
            heading=seq[0].heading, endpoint=seq[-1].endpoint,
            boxes=[p.box for p in seq]))
    return out
