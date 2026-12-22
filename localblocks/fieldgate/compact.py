"""Optional transport form only. The canonical task, evidence checker and ticket are unchanged."""

from .context import CHANNELS

GUIDE = """
每页 blocks 中每个块按 [uid, role, box, readings] 排列，box 是归一化边界或 null。一个块内如果几路文字逐字符相同，readings 会把通道名用 + 连接，仅列一次原文。例如 "mineru+dots" 代表 mineru、dots 都是这一原文。引用 evidence 时 channel 必须仍用单独的原通道名，不能返回合并键。各块独立，禁止混用。"""


def pack(view):
    blocks = []
    savings = 0
    for b in view["blocks"]:
        raw = b["readings"]
        if len(raw) < 2 or len(set(raw.values())) == len(raw):
            blocks.append([b["uid"], b["role"], b["box"], raw])
            continue
        groups = {}
        for ch, t in raw.items():
            groups.setdefault(t, []).append(ch)
        blocks.append([b["uid"], b["role"], b["box"], {"+".join(v): t for t, v in groups.items()}])
        savings += sum(len(v) - 1 for v in groups.values())
    return dict(view, blocks=blocks), savings


def expand(view):
    """Validation helper, including preservation of the canonical channel order."""
    blocks = []
    for uid, role, box, raw in view["blocks"]:
        plain = {}
        for key, value in raw.items():
            for name in key.split("+"):
                if name not in CHANNELS or name in plain:
                    raise ValueError("invalid view channel")
                plain[name] = value
        blocks.append(
            dict(uid=uid, role=role, box=box, readings={k: plain[k] for k in CHANNELS if k in plain})
        )
    return dict(view, blocks=blocks)


def pack_request(req):
    return dict(req, views={p: pack(v)[0] for p, v in req["views"].items()})
