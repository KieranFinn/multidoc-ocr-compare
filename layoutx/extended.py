# -*- coding: utf-8 -*-
"""在独立工作区补齐 layoutx 元数据，并支持工作台激活及基线留存。"""
import datetime
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import uuid

from metapy import abstract_doc, front, issue_doc, langid
from metapy.common import load_audit, save_audit

try:
    from . import abstracts, citations, masthead, references
except ImportError:
    import abstracts
    import citations
    import masthead
    import references

LAYOUT_FIELDS = ("title", "title_en", "authors", "affiliations", "keywords", "keywords_en")
SCALAR_FIELDS = ("abstract", "abstract_en", "journal", "journal_en", "year", "volume", "issue", "pages")
LIST_FIELDS = ("keywords_lines", "references", "footnote_refs", "citation_spans")
COVERAGE_FIELDS = LAYOUT_FIELDS + SCALAR_FIELDS + LIST_FIELDS + ("footnote_ref_validation",)
BASELINE_DIR = "_legacy_metadata"
CURATED_SOURCES = {"web_record", "publisher_registry", "odps_manual"}


def _write(doc_dir, meta):
    os.makedirs(doc_dir, exist_ok=True)
    content = json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8")
    _replace_bytes(os.path.join(doc_dir, "metadata.json"), content)


def _replace_bytes(path, content):
    fd, temp = tempfile.mkstemp(prefix=".layoutx-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def publish_active(doc, source_root, layout_root, meta):
    """激活已完成的 layoutx 元数据，首次写入前保留可随文档归档的旧版。"""
    if meta.get("doc") != doc or any(field not in meta for field in COVERAGE_FIELDS):
        raise ValueError("layoutx 元数据不完整: %s" % doc)
    active_dir = os.path.join(source_root, doc)
    if os.path.normcase(os.path.realpath(active_dir)) == os.path.normcase(
            os.path.realpath(os.path.join(layout_root, doc))):
        raise ValueError("layoutx 与工作台输出目录重合: %s" % doc)
    baseline_dir = os.path.join(active_dir, BASELINE_DIR)
    files = ("metadata.json", "metadata_audit.json")
    originals = {}
    for name in files:
        path = os.path.join(active_dir, name)
        if os.path.isfile(path):
            with open(path, "rb") as fh:
                originals[name] = fh.read()
    active = json.loads(originals.get("metadata.json", b"{}"))
    if originals.get("metadata.json") and active.get("metadata_engine") != "layoutx":
        os.makedirs(baseline_dir, exist_ok=True)
        for name, content in originals.items():
            snapshot = os.path.join(baseline_dir, name)
            if not os.path.exists(snapshot):
                _replace_bytes(snapshot, content)

    audit_source = os.path.join(layout_root, doc, "metadata_audit.json")
    audit_dest = os.path.join(active_dir, "metadata_audit.json")
    meta_dest = os.path.join(active_dir, "metadata.json")
    if not os.path.isfile(audit_source):
        raise FileNotFoundError("layoutx 审计产物缺失: %s" % doc)
    with open(audit_source, "rb") as fh:
        audit = json.loads(fh.read())
    # 两份产物打同一个代次戳: 进程若在两次 os.replace 之间被杀, load_audit()
    # 据此拒绝"新审计 + 旧题录"的混读, 而不是把拼不上的诊断当真值返回。
    gen = uuid.uuid4().hex
    new_meta = json.dumps(dict(meta, metadata_engine="layoutx", publish_id=gen),
                          ensure_ascii=False, indent=1).encode("utf-8")
    new_audit = json.dumps(dict(audit, publish_id=gen),
                           ensure_ascii=False, indent=1).encode("utf-8")
    _replace_bytes(meta_dest, new_meta)
    try:
        _replace_bytes(audit_dest, new_audit)
    except BaseException:
        if "metadata.json" in originals:
            _replace_bytes(meta_dest, originals["metadata.json"])
        else:
            os.unlink(meta_dest)
        raise


def _read(doc_dir):
    with io.open(os.path.join(doc_dir, "metadata.json"), encoding="utf-8") as fh:
        return json.load(fh)


def read_baseline(doc_dir):
    baseline = os.path.join(doc_dir, BASELINE_DIR, "metadata.json")
    if os.path.isfile(baseline):
        return _read(os.path.dirname(baseline)) or {}
    if not os.path.isfile(os.path.join(doc_dir, "metadata.json")):
        return {}
    active = _read(doc_dir) or {}
    return {} if active.get("metadata_engine") == "layoutx" else active


def _fill_curated_fields(meta, baseline):
    carried = {}
    for field in ("title", "title_en", *SCALAR_FIELDS):
        current = meta.get(field) or {}
        prior = baseline.get(field) or {}
        if not isinstance(prior, dict) or prior.get("value") in (None, ""):
            continue
        source = (prior.get("confidence") or {}).get("source")
        manual_title = field in ("title", "title_en") and source == "odps_manual" and prior.get("note")
        if source in CURATED_SOURCES and (manual_title or current.get("value") in (None, "")):
            meta[field] = prior
            carried[field] = source
    return carried


def _title_tokens_as_authors(meta):
    authors = meta.get("authors") or []
    title = meta.get("title") or {}
    words = set(re.findall(r"[가-힣]+", title.get("value") or ""))
    fragments = sum(
        author.get("name") in words and author.get("uid") == title.get("uid")
        and not any(author.get(key) for key in ("roman", "markers", "role"))
        and not front._looks_affil(author.get("affiliation"))
        for author in authors
    )
    return fragments >= 2


def _has_printed_bilingual_byline(authors):
    if not authors:
        return False
    for author in authors:
        proof = (author.get("evidence") or {}).get("printed_byline") or {}
        if (not re.fullmatch(r"[가-힣]{2,5}", re.sub(r"\s+", "", author.get("name") or ""))
                or not author.get("roman") or proof.get("source") != "printed_english_title"
                or len({"mineru", "dots", "paddle"}.intersection(proof.get("channels") or ())) < 2):
            return False
    return True


def _preserve_printed_authors(authors, fallback):
    """按印刷署名保留作者身份，同时承接同一人的明确机构和角色。"""
    def identity(value):
        return "".join(ch for ch in (value or "").casefold() if ch.isalpha())

    result = []
    for author in authors:
        name, roman = (identity(author.get(field)) for field in ("name", "roman"))
        keys = {name, roman, name + roman, roman + name}
        matches = [item for item in fallback if identity(item.get("name")) in keys]
        merged = dict(author)
        for field in ("affiliation", "role", "markers"):
            values = [item[field] for item in matches if item.get(field)]
            if not merged.get(field) and values and all(value == values[0] for value in values):
                merged[field] = values[0]
        result.append(merged)
    return result


def _recover_front_fields(doc, work_root, work_dir, layout_meta, baseline):
    with io.open(os.path.join(work_dir, "unified", "page_0.json"), encoding="utf-8") as fh:
        first_page = json.load(fh)
    multilingual = langid.classify_page(first_page) in ("ru", "pt", "fr")
    fields = [field for field in ("authors", "affiliations")
              if not layout_meta.get(field) and (not baseline or baseline.get(field))]
    current_authors = layout_meta.get("authors") or []
    current_title = (layout_meta.get("title") or {}).get("value") or ""
    roman_only = (len(current_authors) == 1 and current_authors[0].get("roman") == current_authors[0].get("name")
                  and bool(re.search(r"[가-힣]", current_title)))
    if (multilingual or roman_only or _title_tokens_as_authors(layout_meta)) and "authors" not in fields:
        fields.append("authors")
    if not (layout_meta.get("title") or {}).get("value") and (not baseline or (baseline.get("title") or {}).get("value")):
        fields.append("title")
    prior_english = (baseline.get("title_en") or {}).get("value") or ""
    if not (layout_meta.get("title_en") or {}).get("value") and (not baseline or _plausible_english_title(prior_english)):
        fields.append("title_en")
    if not fields:
        return layout_meta
    candidates = front.front_doc(doc, work_root) or {}
    if "authors" in fields and candidates.get("authors"):
        candidates["authors"] = [author for author in candidates["authors"]
                                 if front._valid_author_name(author.get("name"))
                                 and not front._is_noise_author_line(author.get("name"))]
        # 首页语种是启发式提示，不能覆盖已由两路原文互证的完整双语署名。
        if multilingual and _has_printed_bilingual_byline(current_authors):
            candidates["authors"] = _preserve_printed_authors(current_authors, candidates["authors"])
    if roman_only:
        local = (candidates.get("authors") or [])
        if len(local) == 1 and re.fullmatch(r"[가-힣]{2,5}", local[0].get("name") or "") and any(
                block["uid"] == local[0].get("uid") and block["type"] in ("Text", "Section-header")
                and front._fold(local[0]["name"]) in {
                    front._fold(line) for line in (block.get("main_text") or "").splitlines()}
                for block in first_page.get("unified", ())):
            candidates["authors"] = [dict(local[0], roman=current_authors[0]["roman"])]
        else:
            candidates.pop("authors", None)
    recovered = {field: candidates[field] for field in fields if candidates.get(field)}
    if "title" in recovered and not recovered["title"].get("value"):
        recovered.pop("title")
    if "title_en" in recovered and not _plausible_english_title(recovered["title_en"].get("value") or ""):
        recovered.pop("title_en")
    reasons = dict.fromkeys(recovered, "front")
    if prior_english and "title_en" in fields and "title_en" not in recovered:
        anchored = _anchored_english_title(work_dir, baseline["title_en"])
        if anchored:
            recovered["title_en"] = anchored
            reasons["title_en"] = "verified_baseline_anchor"
    if not recovered:
        return layout_meta
    result = dict(layout_meta, **recovered)
    if result.get("authors"):
        result.update(abstain=False, abstain_reason=None)
    audit = load_audit(work_dir)
    audit.setdefault("layout_fallback", {}).update(reasons)
    save_audit(work_dir, audit)
    return result


def _plausible_english_title(text):
    without_quotes = re.sub(r"[\"‘“][^\"’”]{1,12}[\"’”]", "", text)
    return (len(re.findall(r"[A-Za-z]{2,}", without_quotes)) >= 3
            and not re.search(r"[가-힣]|https?://|\b(?:doi|issn)\b|@", without_quotes, re.I))


def _anchored_english_title(work_dir, prior):
    page, uid = prior.get("page"), prior.get("uid")
    if not isinstance(page, int) or page < 1 or not uid:
        return None
    path = os.path.join(work_dir, "unified", "page_%d.json" % (page - 1))
    if not os.path.isfile(path):
        return None
    with io.open(path, encoding="utf-8") as fh:
        blocks = (json.load(fh) or {}).get("unified", [])
    text = prior["value"]
    for block in blocks:
        if block["uid"] != uid or block["type"] not in ("Section-header", "Text"):
            continue
        if any(front._fold(line) == front._fold(text) for line in (block.get("main_text") or "").splitlines()):
            return dict(prior, box=block["box"], confidence={"level": "mid", "source": "layoutx_verified_prior"})
    return None


def _recover_references(doc, work_root, work_dir, baseline):
    meta = _read(work_dir)
    if meta.get("references") or (baseline and not baseline.get("references")):
        return
    audit = load_audit(work_dir)
    references.grammar.refs_doc(doc, work_root)
    recovered = _read(work_dir).get("references") or []
    eligible = [row for row in recovered if references.is_valid_reference({"text": row.get("raw")})]
    if eligible:
        meta["references"] = eligible
        new_audit = load_audit(work_dir)
        for key in ("ref_yield_guard", "ref_coverage_guard"):
            if key in new_audit:
                audit[key] = new_audit[key]
        audit.setdefault("layout_fallback", {})["references"] = "refs"
    _write(work_dir, meta)
    save_audit(work_dir, audit)


def _recover_scalar_fields(doc, work_root, work_dir, baseline, fields, parser):
    """Recompute missing scalar fields from the same OCR evidence."""
    meta = _read(work_dir)
    missing = [field for field in fields if not (meta.get(field) or {}).get("value")
               and (not baseline or bool((baseline.get(field) or {}).get("value")))]
    if not missing:
        return
    audit = load_audit(work_dir)
    parser(doc, work_root)
    parsed = _read(work_dir)
    recovered = []
    for field in missing:
        value = parsed.get(field) or {}
        if value.get("value"):
            meta[field] = value
            recovered.append(field)
    _write(work_dir, meta)
    if recovered:
        audit.setdefault("layout_fallback", {}).update(dict.fromkeys(recovered, parser.__name__))
    save_audit(work_dir, audit)


def _link_inputs(source, target, *, pages_only=False):
    """解析器只读这些输入；同盘硬链接，跨盘临时复制，退出工作区即清理。

    unified/ 与 merged/ 是必需层；根级 merged.json 保存三渠道逐块原文，
    channel_lines/channel_blocks 从文档根读取。存在时按同一只读方式接入，
    缺失时保留原行为，页面层输入仍可继续解析。
    """
    def link_file(s, d):
        try:
            os.link(s, d)
        except OSError:
            shutil.copy2(s, d)

    for name in ("unified", "merged"):
        src = os.path.join(source, name)
        dst = os.path.join(target, name)
        if not os.path.isdir(src):
            raise FileNotFoundError("缺少 layoutx 扩展输入: %s" % src)
        os.makedirs(dst, exist_ok=True)
        for filename in os.listdir(src):
            if pages_only and not re.fullmatch(r"page_\d+\.json", filename):
                continue
            s = os.path.join(src, filename)
            d = os.path.join(dst, filename)
            if not os.path.isfile(s):
                continue
            link_file(s, d)

    aggregate = os.path.join(source, "merged.json")
    if os.path.isfile(aggregate):
        link_file(aggregate, os.path.join(target, "merged.json"))


def _base_metadata(doc, layout_meta):
    base = dict(layout_meta)
    base["doc"] = doc
    for field in SCALAR_FIELDS:
        base.setdefault(field, {"value": None, "page": None, "box": None,
                                "confidence": {"level": "low", "source": "layoutx"}})
    for field in LIST_FIELDS:
        base.setdefault(field, [])
    base.setdefault("footnote_ref_validation", {})
    return base


def _apply_source_review(meta, source_dir, work_dir):
    review = load_audit(source_dir).get("source_review")
    if not review or review.get("doc") != meta["doc"]:
        return
    pages = review.get("pages") or {}
    fields = review.get("fields") or {}
    if not pages or not fields or not fields.keys() <= set(LAYOUT_FIELDS + SCALAR_FIELDS):
        return
    for page, digest in pages.items():
        if not re.fullmatch(r"[0-9]+", page):
            return
        path = os.path.join(work_dir, "unified", "page_%s.json" % page)
        if not os.path.isfile(path):
            return
        with open(path, "rb") as fh:
            if hashlib.sha256(fh.read()).hexdigest() != digest:
                return
    meta.update(fields)
    if fields.get("authors"):
        meta.update(abstain=False, abstain_reason=None)
    audit = load_audit(work_dir)
    audit["source_review"] = review
    for name in ("ru_extraction", "latin_extraction"):
        if not meta.get(name):
            continue
        for detail in (meta[name], audit.get(name) or {}):
            for key in fields:
                for section in ("absent", "flags", "evidence", "changes"):
                    (detail.get(section) or {}).pop(key, None)
    save_audit(work_dir, audit)


def complete_metadata(doc, out_root, layout_meta, source_root, *, workbench=False, disabled_boundaries=(),
                      field_reviewer=None):
    """在独立输出根中计算完整字段，工作台链路启用有来源的补充证据。"""
    dest_dir = os.path.join(out_root, doc)
    with tempfile.TemporaryDirectory(prefix="layoutx_extended_") as work_root:
        work_dir = os.path.join(work_root, doc)
        os.makedirs(work_dir)
        source_dir = os.path.join(source_root, doc)
        _link_inputs(source_dir, work_dir)
        _write(work_dir, _base_metadata(doc, layout_meta))
        baseline = read_baseline(source_dir) if workbench else {}
        if workbench:
            layout_meta = _recover_front_fields(doc, work_root, work_dir, layout_meta, baseline)
            _write(work_dir, _base_metadata(doc, layout_meta))

        # 文献区与页底脚注区由 layoutx 定位；摘要和刊源使用本轮六字段做边界判断。
        references.extract_footnotes(doc, work_root)
        if "printed_citations" in disabled_boundaries:
            references.extract_references(doc, work_root, split_printed=False)
        else:
            references.extract_references(doc, work_root)
        if workbench:
            _recover_references(doc, work_root, work_dir, baseline)
        source_pdf = os.path.join(os.path.dirname(os.path.abspath(source_root)), "uploads", doc + ".pdf")
        abstracts.extract_abstracts(doc, work_root, source_pdf=source_pdf)
        if workbench:
            _recover_scalar_fields(doc, work_root, work_dir, baseline,
                                   ("abstract", "abstract_en"), abstract_doc)
        after_abstracts = _read(work_dir)
        layout_meta = dict(layout_meta)
        for field in ("keywords", "keywords_en"):
            if not layout_meta.get(field) and after_abstracts.get(field):
                layout_meta[field] = after_abstracts[field]
        masthead_result = masthead.extract_masthead(doc, work_root)
        if masthead_result:
            audit = load_audit(work_dir)
            audit["issue"] = masthead_result[1]
            save_audit(work_dir, audit)
        if workbench:
            _recover_scalar_fields(doc, work_root, work_dir, baseline,
                                   ("journal", "journal_en", "year", "volume", "issue", "pages"), issue_doc)

        merged = _read(work_dir)
        for field in LAYOUT_FIELDS:
            merged[field] = layout_meta.get(field)
        for field in ("layout", "abstain", "abstain_reason"):
            merged[field] = layout_meta.get(field)
        if workbench:
            carried = _fill_curated_fields(merged, baseline)
            if carried:
                layout_meta.update({key: merged[key] for key in carried if key in LAYOUT_FIELDS})
                audit = load_audit(work_dir)
                audit["carried_curation"] = carried
                save_audit(work_dir, audit)
        _write(work_dir, merged)

        # 引文对号必须使用本轮 references，而不是原工作台的 references。
        citations.extract_citations(doc, work_root)
        merged = _read(work_dir)
        for field in LAYOUT_FIELDS:
            merged[field] = layout_meta.get(field)
        for field in ("layout", "abstain", "abstain_reason"):
            merged[field] = layout_meta.get(field)
        if __package__:
            from . import source_boundaries
        else:
            import source_boundaries
        audit = load_audit(work_dir)
        audit["source_boundaries"] = source_boundaries.reconcile(
            merged, source_dir, source_pdf, disabled=disabled_boundaries)
        save_audit(work_dir, audit)
        if workbench:
            # Keep manual, hash-verified source reviews as the final authority.
            if __package__:
                from . import latin, ru
            else:
                import latin
                import ru
            for parser, error in ((ru, "ru_source_error"), (latin, "latin_source_error")):
                if parser.enrich(merged, audit, source_dir, source_pdf, protected=carried) or error in audit:
                    save_audit(work_dir, audit)
                    break
            _apply_source_review(merged, source_dir, work_dir)
            if field_reviewer is not None:
                audit = load_audit(work_dir)
                merged = field_reviewer(merged, audit)
                save_audit(work_dir, audit)
        merged["generated"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        audit = os.path.join(work_dir, "metadata_audit.json")
        audit_dest = os.path.join(dest_dir, "metadata_audit.json")
        previous = None
        if os.path.isfile(audit):
            os.makedirs(dest_dir, exist_ok=True)
            if os.path.isfile(audit_dest):
                with open(audit_dest, "rb") as fh:
                    previous = fh.read()
            with open(audit, "rb") as fh:
                _replace_bytes(audit_dest, fh.read())
        try:
            _write(dest_dir, merged)
        except BaseException:
            if os.path.isfile(audit):
                if previous is None:
                    os.unlink(audit_dest)
                else:
                    _replace_bytes(audit_dest, previous)
            raise
    return merged
