"""Single-document adapter for a source-only worker. No publisher, corpus state or labels.
The worker uses an isolated input root containing uploads/<key>.pdf and out/<key>/
with the original unified and merged OCR. The integration is process-based because
the upstream workbench configures global paths. Use one call at a time per process.
"""

import hashlib
import json
import re
import tempfile
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from threading import RLock

# Load MuPDF with the process stream, before per-article redirection.
# Its diagnostic callback retains the stream for the life of the module.
import fitz

from .bridge import existing
from .document import observe_document
from .pipeline import SWITCHES, apply, decide, reading_identity
from . import serials, bibliography, imprint, links, boundaries, extent

_WORKER = RLock()


def validated(root, key, *, workspace=False):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", key):
        raise ValueError("invalid source key")
    root = Path(root).resolve()
    article = root / "out" / key
    pdf = root / "uploads" / (key + ".pdf")
    if not (
        pdf.is_file()
        and pdf.resolve().is_relative_to(root)
        and article.resolve().is_relative_to(root)
    ):
        raise ValueError("invalid source tree")
    if not workspace and not {f.name for f in article.iterdir()} <= {"unified", "merged", "merged.json"}:
        raise ValueError("expected only OCR inputs, never metadata or past decisions")
    def layer_pages(folder):
        return {f.name for f in folder.iterdir()
                if not workspace or re.fullmatch(r"page_\d+\.json",f.name)}
    names = layer_pages(article/"unified")
    if not names or names != {f"page_{i}.json" for i in range(len(names))}:
        raise ValueError("missing or unexpected unified OCR page")
    if layer_pages(article/"merged")!=names:
        raise ValueError("mismatched OCR layers")
    for layer in ("unified","merged"):
        directory=article/layer
        if not directory.resolve().is_relative_to(article) or any(
            f.is_symlink() or not f.is_file() for f in directory.iterdir()
        ):
            raise ValueError("OCR layers must be local to the article")
    aggregate=article/"merged.json"
    if aggregate.is_symlink() or (aggregate.exists() and not aggregate.is_file()):
        raise ValueError("invalid article OCR aggregate")
    return article, pdf, len(names)


@contextmanager
def isolated_workbench():
    """Bound article-local caches to a single call, including exceptional exits."""
    import layoutx.extract as lx
    import layoutx.fingerprint as fingerprint

    previous = []
    try:
        for attr in ("_DOC_CHANNEL_CACHE", "_TOKEN_SUPPORT_CACHE","_PRIOR_CACHE"):
            previous.append((lx, attr, getattr(lx, attr)))
            setattr(lx, attr, {})
        for attr in ("ROOT", "NEW"):
            previous.append((lx, attr, getattr(lx, attr)))
        previous.append((fingerprint, "ROOT", fingerprint.ROOT))
        yield lx
    finally:
        for mod, k, v in reversed(previous):
            setattr(mod, k, v)


def _read(
    meta, audit, pdf_path, ocr_page, *, raw_summaries, disabled, prior_readers, disabled_readers, page_count,
    on_evidence=None,
):
    """Run the accepted and experimental readers on a single, fresh workbench record."""
    from layoutx.source_boundaries import read_pdf

    path = Path(pdf_path)
    with path.open("rb") as fp:
        if hasattr(hashlib, "file_digest"):
            src = hashlib.file_digest(fp, "sha256").hexdigest()
        else:  # Python 3.10
            digest = hashlib.sha256()
            for chunk in iter(lambda: fp.read(262144), b""):
                digest.update(chunk)
            src = digest.hexdigest()
    with fitz.open(path) as pdf:
        if page_count is not None and len(pdf) != page_count:
            raise ValueError("OCR/PDF page count mismatch")
        doc = observe_document(pdf, src, ocr_page)
        if not meta.get("abstain"):
            selected,checks=extent.choose(raw_summaries,meta,doc,disabled)
            meta={**meta,**selected}
            audit["summary_layout"]=checks
        enabled=serials.CHANNEL not in disabled
        journal=serials.measure(doc,meta,pdf) if enabled else {}
        meta={**meta,**{f:v["after"] for f,v in journal.items()}}
        audit[serials.CHANNEL]=dict(enabled=enabled,file_pages=len(pdf),fields=journal)
        incumbent = None
        if prior_readers:
            count, pages, reader = read_pdf(path)
            if count != len(pdf):
                raise ValueError("inconsistent source readers: " + reader)
            incumbent = existing(meta, pdf, src, ocr_page, pages, disabled=disabled_readers)
    choice = decide(doc, meta, disabled=set(disabled).intersection(SWITCHES), incumbent=incumbent)
    proposed = apply(meta, choice, source=src, readings=reading_identity(doc))
    if on_evidence is not None:
        on_evidence(proposed, choice, meta, audit, doc, ocr_page)
    return proposed, choice, meta


FEATURES=(*SWITCHES,serials.CHANNEL,bibliography.FEATURE,bibliography.MARKED,bibliography.ADJACENT,
          bibliography.REPEAT,bibliography.ORDINAL,imprint.FEATURE,links.FEATURE,links.GROUPS,
          boundaries.FOLIO,boundaries.FUSED,boundaries.DATE,*extent.FEATURES)


def extract_one(
    root, key, *, disabled=(), prior_readers=True, disabled_readers=(), include_input=False, workspace=False,
    on_evidence=None,
):
    """Read one isolated original once through the extraction pipeline. No persisted output."""
    from .workbench import initial

    disabled=frozenset(disabled)
    if disabled.difference(FEATURES):
        raise ValueError("unknown feature switch")
    article, pdf, count = validated(root, key,workspace=workspace)

    @lru_cache(maxsize=64)
    def page(i):
        if not 1 <= i <= count:
            raise ValueError("outside page range")
        return json.loads((article / "unified" / f"page_{i - 1}.json").read_bytes())

    try:
        with (
            _WORKER,
            isolated_workbench(),
            tempfile.TemporaryDirectory(prefix="kci_reader_") as scratch,
        ):
            meta,audit,raw_summaries = initial(key,article,pdf,scratch,page=page,disabled=disabled)
            if meta["doc"] != key or "carried_curation" in audit or "source_review" in audit:
                raise ValueError("source must be clean")
            chosen,decision,initial_meta = _read(
                meta,
                audit,
                pdf,
                page,
                raw_summaries=raw_summaries,
                disabled=disabled,
                prior_readers=prior_readers,
                disabled_readers=disabled_readers,
                page_count=count,
                on_evidence=on_evidence,
            )
            if include_input:
                # Audit evidence may use integer page keys. Expose the same JSON
                # types (including page keys and tuples) in both entry points.
                return (chosen,decision,initial_meta,json.loads(json.dumps(audit,ensure_ascii=False,allow_nan=False)))
            return chosen,decision
    finally:
        page.cache_clear()
