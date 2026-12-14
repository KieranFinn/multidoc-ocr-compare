"""Render the OCR encoding of angle brackets around titles in prose."""

import re


_BODY = r"(?:\\[ \t]|[^\\\r\n$<>{}]){1,180}?"
_DELIMITERS = re.compile(
    rf"(?<!\\)\$[ \t]*\\langle[ \t]*\$(?P<split>{_BODY})\$[ \t]*\\rangle[ \t]*\$"
    r"|(?<!\\)\$[^$\n]+\$|\\\([^\n]*?\\\)|\\\[[\s\S]*?\\\]"
    rf"|(?<!\\)\\langle(?![A-Za-z])(?P<plain>{_BODY})\\rangle(?![A-Za-z])"
)
_TITLE_TEXT = re.compile(r"[\w\s#.'’‘:;·,!?&()–—‐-]+")
_TITLE_WORD = re.compile(r"[A-Za-z]{4,}|[가-힣\u3400-\u9fff]{2,}")


def render_work_titles(value):
    r"""Render a textual \langle title\rangle pair as 〈title〉, preserving formulae."""
    if r"\langle" not in value:
        return value

    def render(match):
        body = match.group("plain") or match.group("split")
        if not body or value[max(0, match.start() - 12):match.start()].rstrip().endswith(r"\left"):
            return match.group()
        title = re.sub(r"\\[ \t]", " ", body).strip()
        if "_" in title or not _TITLE_TEXT.fullmatch(title) or not _TITLE_WORD.search(title):
            return match.group()
        return "〈" + title + "〉"

    return _DELIMITERS.sub(render, value)
