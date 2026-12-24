"""One document, one binary gate. Model and features stay in process.
No training libraries, external lookup tables, archive or corpus access.
"""

from __future__ import annotations

import hashlib
import json
import math
from array import array
from functools import lru_cache
from pathlib import Path
from struct import Struct
from threading import Lock

from .risk import describe as _describe
from .signals import details

EXTRA = frozenset(
    [
        "abstract_length_balance",
        "abstract_short",
        "alt_advantage",
        "alt_clipped",
        "alt_close_width",
        "alt_credible_cut",
        "alt_digits",
        "alt_direct",
        "alt_embedded",
        "alt_encloses",
        "alt_extra",
        "alt_head",
        "alt_inner_noise",
        "alt_kept_items",
        "alt_method_count",
        "alt_native",
        "alt_outer",
        "alt_sources",
        "alt_subhead",
        "alt_subtail",
        "alt_support",
        "alt_tail",
        "alt_trim",
        "ambiguous_role",
        "byline_lead",
        "confirmed_sources",
        "en_absent",
        "excess_units",
        "foreign_ko",
        "imbalance",
        "keep_coverage",
        "keep_dots",
        "keep_methods",
        "keep_mineru",
        "keep_paddle",
        "keep_support",
        "linguistic_shift",
        "linked_author",
        "near_duplicate",
        "over_name",
        "page_delta",
        "pair_consensus",
        "pair_missing",
        "paragraphs",
        "parallel_factor",
        "parallel_values",
        "post",
        "ref_chars",
        "ref_consensus_rate",
        "ref_disputed_box",
        "ref_last_fraction",
        "ref_max_fraction",
        "ref_min",
        "ref_minority",
        "ref_moves",
        "ref_numbered_fraction",
        "ref_open_seam",
        "ref_outvoted",
        "ref_outvoted_rate",
        "ref_spread",
        "ref_weak_confidence_rate",
        "rival_count",
        "segmentation",
        "sentences",
        "series_support",
        "shared_lexemes",
        "subunits",
        "support_deficit",
        "supported",
        "term_overlap",
        "term_subcount",
        "too_few",
        "unit_mark",
        "unit_name_absent",
        "units_per_name",
        "whitespace",
        "word_count",
    ]
)


def describe(bundle):
    focus = _describe(bundle)
    richer = details(bundle, EXTRA)
    for r in focus:
        r.row.update(richer[r.field])
        r.row.update(bundle.page_signals.get(r.field, {}))
        # Do not count votes that all include the same foreign section.
        # Use the cross-field evidence row shared during model fitting.
        if r.row.get("rx_misplaced"):
            r.row.clear()
            r.row["rx_misplaced"] = 1
    return focus


MODEL_SHA256 = "3ddb6e251203bc16de68d1f4439824cf759e752d860e379e4d1a994855903535"


@lru_cache(maxsize=1)
def _matches_model(path, stamp, expected):
    """The UI can verify the pinned file without compiling the trees on the Qt thread."""
    return hashlib.sha256(path.read_bytes()).hexdigest() == expected


def model_available(language):
    if language != "ko":
        return False
    path = Path(__file__).with_name("model.json")
    try:
        info = path.stat()
        return _matches_model(path, (info.st_mtime_ns, info.st_size, info.st_ino), MODEL_SHA256)
    except OSError:
        return False


@lru_cache(maxsize=1)
def load_model():
    gate = Gate(Path(__file__).with_name("model.json"))
    if gate.digest != MODEL_SHA256:
        raise ValueError("field model digest mismatch")
    gate._accelerate()
    return gate


def _make_scorer(trees):
    """Build straight-line arithmetic only after validating the pinned model digest.

    Each comparison comes from bounds-checked integer indices and finite floats.
    No model strings, document text, or column names are interpolated.
    Keep the order of accumulation used by the portable interpreter.
    """
    lines = ["def score(x, total):"]
    for nodes, leaves in trees:

        def value(i):
            return cooked[i] if i >= 0 else repr(float(leaves[-1 - i]))

        cooked = [None] * len(nodes)
        for i in range(len(nodes) - 1, -1, -1):
            f, threshold, left, right = nodes[i]
            cooked[i] = f"({value(left)} if x[{int(f)}] <= {float(threshold)!r} else {value(right)})"
        lines.append("    total += " + cooked[0])
    lines.append("    return total")
    space = {"__builtins__": {}}
    exec(compile("\n".join(lines), "<validated-numeric-trees>", "exec"), space)
    return space["score"]


class Gate:
    """Read-only numerical LightGBM trees. The training matrix used float32."""

    def __init__(self, path):
        raw = Path(path).read_bytes()
        self.digest = hashlib.sha256(raw).hexdigest()
        model = json.loads(raw)
        if model["format"] != "kci-binary/1" or not model["trees"]:
            raise ValueError("unsupported field model")
        self.columns = tuple(model["columns"])
        self.cap = model["cap"]
        self.threshold = model["margin"]
        if not (type(self.cap) is int and 1 <= self.cap <= 6 and math.isfinite(self.threshold)) or len(
            self.columns
        ) != len(set(self.columns)):
            raise ValueError("invalid field threshold or columns")
        self.trees = tuple((tuple(map(tuple, t[0])), tuple(t[1])) for t in model["trees"])
        for nodes, leaves in self.trees:
            if (
                len(nodes) + 1 != len(leaves)
                or not nodes
                or not all(map(math.isfinite, leaves))
                or any(
                    not (
                        0 <= f < len(self.columns)
                        and math.isfinite(v)
                        and all(-len(leaves) <= child < 0 or i < child < len(nodes) for child in (l, r))
                    )
                    for i, (f, v, l, r) in enumerate(nodes)
                )
            ):
                raise ValueError("invalid field tree")

        # Link forward-only indices once. Tuples can be shared between documents.
        self._roots = tuple(self._link(nodes, leaves) for nodes, leaves in self.trees)

    @staticmethod
    def _link(nodes, leaves):
        linked = [None] * len(nodes)

        def child(index):
            return linked[index] if index >= 0 else (-1, leaves[-index - 1])

        for i in range(len(nodes) - 1, -1, -1):
            f, threshold, left, right = nodes[i]
            linked[i] = (f, threshold, child(left), child(right))
        return linked[0]

    _fast = None

    def _accelerate(self):
        if self.digest != MODEL_SHA256:
            raise ValueError("cannot compile an unpinned model")
        self._f32 = Struct(f"={len(self.columns)}f")
        # A process may handle a single article or a long stream. Prepare a small
        # prefix at a time. The uncompiled suffix is ALWAYS evaluated by the
        # original interpreter. No document values enter this shared state.
        self._fast = ((), self._roots)
        self._builder = Lock()
        self._compile_enabled = True

    def _prepare_block(self):
        if self._fast is None or not self._fast[1] or not self._compile_enabled:
            return
        if not self._builder.acquire(False):
            return
        try:
            ready, rest = self._fast
            if not rest or not self._compile_enabled:
                return
            start = len(self._roots) - len(rest)
            n = min(6, len(rest))
            try:
                fn = _make_scorer(self.trees[start : start + n])
            except (PermissionError, RuntimeError, MemoryError, SyntaxError):
                # If dynamic compilation is disabled, all remaining trees still run.
                self._compile_enabled = False
                return
            self._fast = ((*ready, fn), rest[n:])
        finally:
            self._builder.release()

    def margin(self, features):
        state = self._fast
        total = 0.0
        if state is not None:
            get = features.get
            raw = [get(c, 0) for c in self.columns]
            if not all(map(math.isfinite, raw)):
                raise ValueError("invalid field feature")
            try:
                values = self._f32.unpack(self._f32.pack(*raw))
            except OverflowError as e:
                raise ValueError("invalid field feature") from e
            ready, remaining = state
            for fn in ready:
                total = fn(values, total)
        else:
            row = array("f", (features.get(name, 0) for name in self.columns))
            if not all(map(math.isfinite, row)):
                raise ValueError("invalid field feature")
            values = tuple(row)
            remaining = self._roots
        for node in remaining:
            while node[0] >= 0:
                f, threshold, left, right = node
                node = left if values[f] <= threshold else right
            total += node[1]
        return total

    def decide(self, bundle):
        focus = describe(bundle)
        self._prepare_block()
        margins = [self.margin(t.row) for t in focus]
        rank = sorted(
            (i for i, t in enumerate(focus) if t.eligible and margins[i] >= self.threshold),
            key=lambda i: (-margins[i], i),
        )
        send = set(rank[: self.cap])
        return {
            t.field: dict(
                score=1 / (1 + math.exp(-margins[i])),
                send=i in send,
                eligible=t.eligible,
                pages=list(t.pages),
                signals=list(t.reasons),
                locators=list(t.location),
            )
            for i, t in enumerate(focus)
        }
