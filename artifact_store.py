import io
import json
import os
import re
import shutil
import uuid


LAYERS = ("merged", "unified")
MANIFEST = "_artifact_manifest.json"
_PAGE_RE = re.compile(r"page_(\d+)\.json$")


def _atomic_json(path, payload):
    temp = path + ".tmp"
    try:
        with io.open(temp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def _manifest(layer_dir):
    try:
        with io.open(os.path.join(layer_dir, MANIFEST), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _valid(layer_dir, manifest=None):
    if not os.path.isdir(layer_dir):
        return False
    manifest = manifest if manifest is not None else _manifest(layer_dir)
    if manifest is None:
        return any(_PAGE_RE.match(f) for f in os.listdir(layer_dir))
    if not manifest.get("complete"):
        return False
    summary = "_unified_summary.json" if manifest.get("layer") == "unified" else "merged.json"
    if not os.path.isfile(os.path.join(layer_dir, summary)):
        return False
    expected = manifest.get("pages")
    actual = sorted(int(m.group(1)) for m in (_PAGE_RE.match(f) for f in os.listdir(layer_dir)) if m)
    return expected == actual


def _official(doc_dir, layer):
    return os.path.join(doc_dir, layer)


def _staging_root(doc_dir):
    path = os.path.join(doc_dir, ".staging")
    os.makedirs(path, exist_ok=True)
    return path


def _recover(doc_dir, layer):
    official = _official(doc_dir, layer)
    if os.path.isdir(official):
        return
    root = os.path.join(doc_dir, ".staging")
    if not os.path.isdir(root):
        return
    prefix = layer + "."
    backups = [os.path.join(root, f) for f in os.listdir(root)
               if f.startswith(prefix) and f.endswith(".bak")]
    for backup in sorted(backups, key=lambda p: os.path.getmtime(p), reverse=True):
        if not _valid(backup):
            continue
        try:
            os.rename(backup, official)
            return
        except OSError:
            return


def ready(doc_dir, layer):
    _recover(doc_dir, layer)
    return _valid(_official(doc_dir, layer))


def require_ready(doc_dir, layer):
    if not ready(doc_dir, layer):
        raise RuntimeError("%s 产物不存在、未完整提交或页清单不符" % layer)
    return _official(doc_dir, layer)


def generation(doc_dir, layer):
    path = require_ready(doc_dir, layer)
    manifest = _manifest(path)
    return (manifest or {}).get("generation") or "legacy"


def compatible(doc_dir):
    if not ready(doc_dir, "unified"):
        return False
    if not ready(doc_dir, "merged"):
        return True
    merged = _manifest(_official(doc_dir, "merged"))
    unified = _manifest(_official(doc_dir, "unified"))
    if not merged or not unified:
        return True
    return unified.get("merged_generation") == merged.get("generation")


def merged_json(doc_dir):
    official = _official(doc_dir, "merged")
    if _manifest(official):
        candidate = os.path.join(official, "merged.json")
        if os.path.isfile(candidate):
            return candidate
    return os.path.join(doc_dir, "merged.json")


class StagedArtifact(object):
    def __init__(self, doc_dir, layer, merged_generation=None):
        if layer not in LAYERS:
            raise ValueError("未知页产物层: %s" % layer)
        self.doc_dir, self.layer = doc_dir, layer
        self.generation = uuid.uuid4().hex
        self.merged_generation = merged_generation
        token = layer + "." + self.generation
        self.path = os.path.join(_staging_root(doc_dir), token + ".new")
        self.backup = os.path.join(_staging_root(doc_dir), token + ".bak")
        os.makedirs(self.path)
        self.committed = False

    def seed(self, source):
        if os.path.isdir(source):
            shutil.rmtree(self.path)
            shutil.copytree(source, self.path)
            old_manifest = os.path.join(self.path, MANIFEST)
            if os.path.exists(old_manifest):
                os.remove(old_manifest)
        return self

    def commit(self, pages, extra=None):
        if self.committed:
            raise RuntimeError("产物已提交")
        pages = sorted(int(p) for p in pages)
        actual = sorted(int(m.group(1)) for m in (_PAGE_RE.match(f) for f in os.listdir(self.path)) if m)
        if pages != actual:
            raise RuntimeError("%s 暂存页清单不符: %s != %s" % (self.layer, pages, actual))
        manifest = {"generation": self.generation, "layer": self.layer,
                    "complete": True, "pages": pages}
        if self.merged_generation:
            manifest["merged_generation"] = self.merged_generation
        if extra:
            manifest.update(extra)
        _atomic_json(os.path.join(self.path, MANIFEST), manifest)
        if not _valid(self.path, manifest):
            raise RuntimeError("%s 暂存产物校验失败" % self.layer)

        official = _official(self.doc_dir, self.layer)
        moved_old = False
        try:
            if os.path.isdir(official):
                os.rename(official, self.backup)
                moved_old = True
            os.rename(self.path, official)
            self.committed = True
        except BaseException:
            if not os.path.isdir(official) and moved_old and os.path.isdir(self.backup):
                os.rename(self.backup, official)
            raise
        if moved_old:
            shutil.rmtree(self.backup, ignore_errors=True)
        if self.layer == "merged":
            aggregate = os.path.join(official, "merged.json")
            temp = os.path.join(self.doc_dir, ".merged-%s.tmp" % self.generation)
            try:
                shutil.copyfile(aggregate, temp)
                os.replace(temp, os.path.join(self.doc_dir, "merged.json"))
            finally:
                if os.path.exists(temp):
                    os.remove(temp)
        return manifest

    def abort(self):
        if not self.committed:
            shutil.rmtree(self.path, ignore_errors=True)
