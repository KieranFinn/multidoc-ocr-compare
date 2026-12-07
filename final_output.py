import io
import json
import os
import tempfile

import workspaces


def sync_metadata(doc, out_root):
    doc_dir = os.path.join(out_root, doc)
    metadata_path = os.path.join(doc_dir, "metadata.json")
    if not os.path.isfile(metadata_path):
        return None
    with io.open(metadata_path, encoding="utf-8") as fh:
        metadata = json.load(fh)
    entity_path = os.path.join(workspaces.entity_output(out_root), doc, "ner_lite.json")
    entities = []
    if os.path.isfile(entity_path):
        with io.open(entity_path, encoding="utf-8") as fh:
            entities = (json.load(fh).get("records") or [])
    metadata["entities"] = entities
    fd, temp = tempfile.mkstemp(prefix=".metadata-", dir=doc_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(metadata, fh, ensure_ascii=False, indent=1)
        os.replace(temp, metadata_path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return len(entities)
