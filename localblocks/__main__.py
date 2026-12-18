"""Small CLI for a clean source tree, with a fresh destination for each invocation."""

import argparse
import contextlib
import json
import sys
import tempfile
from pathlib import Path

import fitz

from .engine import FEATURES, extract_one


def main():
    p = argparse.ArgumentParser(prog="python -m localblocks")
    p.add_argument("root", type=Path, help="clean root containing uploads and out")
    p.add_argument("key")
    p.add_argument("dest", type=Path, help="new, independent candidate directory")
    p.add_argument("--disable", action="append", default=[], choices=FEATURES)
    p.add_argument("--without-existing-readers", action="store_true")
    o = p.parse_args()
    dest = o.dest.resolve()
    if dest.is_relative_to(o.root.resolve()) or dest.exists():
        raise ValueError("choose a new destination outside the inputs")
    if not dest.parent.is_dir():
        raise ValueError("missing output parent")
    previous = tempfile.tempdir
    try:
        fitz.set_messages(stream=sys.stderr)
        tempfile.tempdir = str(dest.parent)
        with contextlib.redirect_stdout(sys.stderr):
            candidate, decision, _, audit = extract_one(
                o.root, o.key, disabled=o.disable, prior_readers=not o.without_existing_readers,
                include_input=True
            )
    finally:
        tempfile.tempdir = previous
    dest.mkdir(exist_ok=False)
    for fn, data in [("decision.json", decision), ("candidate.json", candidate), ("audit.json",audit)]:
        with (dest / fn).open("x", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    print(
        json.dumps(
            dict(
                source=decision["source"],
                edits=sorted(decision["edits"]),
                version=decision["version"],
            )
        )
    )


if __name__ == "__main__":
    main()
