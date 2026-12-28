"""Portuguese and French printed journals, using only the article and its OCR."""

from __future__ import annotations

import json
import re
from collections import Counter
from copy import deepcopy
from pathlib import Path

from layoutx.ru.source import Article, read_pdf
from layoutx.ru.status import VERSION
from metapy import langid


def cover(a):
    """A HAL citation sheet belongs to the PDF but is not the start of the article."""
    return bool(re.search(r"(?i)\b(?:HAL Id|To cite this version)\s*:", " ".join(l.text for l in a.first)))


def identify(a):
    """Route by publication and text, including issues whose cover is a section divider."""
    has_cover = cover(a)
    opening = " ".join(l.text for l in a.first + a.ocr_lines(1))
    sample = " ".join(l[-1] for page in a.pages[int(has_cover) : 5] for l in page["lines"])[:18000]
    language = langid.classify(sample)
    pt_issue = re.search(
        r"(?i)\b(?:EM PAUTA\s*[-–]\s*v\.|Revista do Corpo Discente|Anos 90,\s*Porto Alegre|"
        r"Estudos Avançados\s+\d+\s*\(|Palavras[\s\-–]*chave|Revista Perspectiva\b)",
        opening,
    )
    words = Counter(re.findall("[a-zà-ÿ]+", sample.lower()))
    scores = {
        k: sum(words[t] for t in lex.split())
        for k, lex in (
            ("pt", "do da dos das ao não uma aos são que para pela com em"),
            ("fr", "une des du le les au est dans pour sur et cette"),
            ("es", "en una los el del y las por con como pero fueron fue más sin"),
            ("en", "of are is they their with for an was and that from by"),
        )
    }
    if has_cover:
        language = "fr"
    elif pt_issue:
        language = "pt"
    elif (
        language not in ("pt", "fr")
        or scores[language] < 6
        or scores[language] * 2 < max(scores["en"], scores["es"])
        and not (language == "pt" and re.search(r"(?i)\b(?:resumo|Brasil|universidade)\b", opening))
    ):
        return
    other = max(("es", "en"), key=scores.get)
    if scores[other] > max(65, 2 * scores[language]):
        label = {"es": "西班牙语", "en": "英语"}[other]
        a.flags["language"] = f"正文包含较多{label}内容，按原刊分语种保留题录，请核对语种。"
    return language


def extract(a, meta, audit, *, protected=()):
    """Enrich the native article, then restore curated fields and their precedence."""
    from layoutx.ru import reconcile

    from . import (
        affiliations,
        bibliography,
        evidence,
        french,
        french_author_links,
        french_folios,
        french_front_bands,
        given_names,
        headings,
        keyword_lines,
        portuguese,
        pt_review,
        section_summaries,
        summaries,
        translations,
        unit_spelling,
    )

    language = identify(a)
    if not language:
        return False
    a.profile = a.language = language
    kept = {k: deepcopy(meta[k]) for k in protected if k in meta}
    if language == "fr":
        if not french.apply(a, meta):
            return False
    else:
        portuguese.apply(a, meta)
    headings.apply(a, meta)
    affiliations.apply(a, meta)
    unit_spelling.apply(a, meta)
    summaries.apply(a, meta)
    section_summaries.apply(a, meta)
    french_front_bands.apply(a, meta)
    keyword_lines.apply(a, meta)
    translations.apply(a, meta)
    bibliography.apply(a, meta)
    given_names.apply(a, meta)
    if not ({"authors", "affiliations"} & kept.keys()):
        french_author_links.apply(a, meta)
    french_folios.apply(a, meta)
    pt_review.apply(a, meta)
    evidence.review_incomplete_source(a, meta)
    reconcile.apply(a, meta, language, protected=kept)
    for k, v in kept.items():
        meta[k] = v
        for section in (a.changes, a.absences, a.evidence, a.flags):
            section.pop(k, None)
    evidence.synchronize(meta, audit, a)
    detail = {
        "version": VERSION,
        "doc": meta["doc"],
        "profile": language,
        "sha256": a.sha256,
        "page_count": a.count,
        "last_page": getattr(a, "article_end", a.count),
        "first_page": getattr(a, "article_start", None)
        or (2 if cover(a) and a.count > 1 else (a.title_rows[0].page if a.title_rows else 1)),
        "absent": a.absences,
        "flags": a.flags,
    }
    meta["latin_extraction"] = detail
    audit["latin_extraction"] = {
        **detail,
        "evidence": a.evidence,
        "changes": a.changes,
        "protected": sorted(kept),
    }
    return True


def enrich(meta, audit, source_dir, source_pdf, *, protected=()):
    first = Path(source_dir) / "unified" / "page_0.json"
    if not first.is_file() or not Path(source_pdf).is_file():
        return False
    lang = langid.classify_page(json.loads(first.read_text(encoding="utf-8-sig")))
    if lang not in ("pt", "fr", "en"):
        return False
    # A bare divider may contain no classifiable running text. Avoid reading
    # every ordinary English PDF just to recognize this exceptional layout.
    if lang == "en" and not any(
        path.is_file()
        and langid.classify_page(json.loads(path.read_text(encoding="utf-8-sig"))) in ("pt", "fr")
        for path in (first.with_name("page_1.json"), first.with_name("page_2.json"))
    ):
        return False
    try:
        data = read_pdf(source_pdf)
    except (OSError, ValueError, RuntimeError) as exc:
        audit["latin_source_error"] = str(exc)
        return False
    if not data["pages"]:
        return False
    article = Article(data, source_dir)
    article.source_pdf = source_pdf
    return extract(article, meta, audit, protected=protected)
