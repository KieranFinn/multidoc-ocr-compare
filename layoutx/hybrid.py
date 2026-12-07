"""版面专用规则与通用抽取的混合分派。"""
import collections

VERSION = "hybrid-v1"
_RULES = collections.defaultdict(list)
_DISABLED = set()


def register(rule_id, field, matcher, parser):
    _RULES[field].append((rule_id, matcher, parser))


def unregister(rule_id):
    for field in list(_RULES):
        _RULES[field] = [row for row in _RULES[field] if row[0] != rule_id]


def configure(disabled=()):
    global _DISABLED
    _DISABLED = set(disabled)
    return VERSION, sorted(_DISABLED)


def dispatch(field, context, fallback):
    attempts = []
    for rule_id, matcher, parser in _RULES.get(field, ()):
        if rule_id in _DISABLED or not matcher(context):
            continue
        attempts.append(rule_id)
        value = parser(context)
        if value is not None:
            return value, rule_id, attempts
    return fallback(), None, attempts
