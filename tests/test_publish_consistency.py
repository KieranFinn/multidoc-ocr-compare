import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from layoutx import extended
from metapy.common import load_audit


class PublishConsistencyTests(unittest.TestCase):
    def _meta(self, doc):
        return dict({field: {} for field in extended.COVERAGE_FIELDS},
                    doc=doc, metadata_engine="layoutx")

    def _setup(self, tmp, original=None):
        src, lay = Path(tmp, "src"), Path(tmp, "lay")
        (src / "doc").mkdir(parents=True)
        (lay / "doc").mkdir(parents=True)
        if original is None:
            original = self._meta("doc")
        (src / "doc" / "metadata.json").write_text(
            json.dumps(original, ensure_ascii=False), encoding="utf-8")
        (lay / "doc" / "metadata_audit.json").write_text('{"basis": {}}', encoding="utf-8")
        return src / "doc", lay / "doc"

    def test_publish_stamps_metadata_and_audit_with_same_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            active, layout = self._setup(tmp)
            extended.publish_active("doc", str(active.parent), str(layout.parent), self._meta("doc"))
            meta = json.loads((active / "metadata.json").read_text(encoding="utf-8"))
            audit = json.loads((active / "metadata_audit.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["publish_id"], audit["publish_id"])
            self.assertEqual(load_audit(str(active)), audit)

    def test_load_audit_rejects_mixed_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            active = Path(tmp, "doc")
            active.mkdir()
            (active / "metadata.json").write_text('{"publish_id": "new"}', encoding="utf-8")
            (active / "metadata_audit.json").write_text(
                '{"publish_id": "old", "basis": "stale"}', encoding="utf-8")
            self.assertEqual(load_audit(str(active)), {})

    def test_failed_audit_commit_rolls_back_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            active, layout = self._setup(tmp)
            before = (active / "metadata.json").read_bytes()
            original = extended._replace_bytes
            calls = []

            def flaky(path, content):
                calls.append(path)
                if len(calls) == 2:
                    raise OSError("simulated crash between two replaces")
                return original(path, content)

            with mock.patch.object(extended, "_replace_bytes", side_effect=flaky):
                with self.assertRaises(OSError):
                    extended.publish_active("doc", str(active.parent), str(layout.parent),
                                            self._meta("doc"))
            self.assertEqual((active / "metadata.json").read_bytes(), before)
            self.assertFalse((active / "metadata_audit.json").exists())


if __name__ == "__main__":
    unittest.main()
