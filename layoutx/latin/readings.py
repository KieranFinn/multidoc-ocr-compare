"""Read individual OCR boxes before grouping merged neighboring titles or columns."""

from __future__ import annotations

import html
import re
from dataclasses import replace

from layoutx.ru.source import clean


def members(a, page):
    data = a.ocr(page)
    if not data.get("w") or not data.get("h"):
        return
    sx = a.pages[page - 1]["w"] / data["w"]
    sy = a.pages[page - 1]["h"] / data["h"]
    for row in a.ocr_lines(page):
        group = data["unified"][-row.block - 1]
        for channel, boxes in (group.get("members") or {}).items():
            for item in boxes:
                if not item.get("text") or not item.get("box"):
                    continue
                x, y, end, bottom = item["box"]
                if not (0 <= x < end and 0 <= y < bottom):
                    continue
                raw = html.unescape(item["text"].strip())
                formatted = raw.startswith("#")
                # Retain line boundaries: translations sometimes occupy a
                # single block, one language per line.
                lines = []
                for part in raw.splitlines():
                    part = re.sub(r"</?[^>]+>|[*#]", "", part)
                    part = re.sub(r"(?i)^\s*(?:Autorisation\s*HAL\s*)?HAL\s*Authorization\s*", "", part)
                    if text := clean(part):
                        lines.append(text)
                if lines:
                    line = replace(
                        row, text=" ".join(lines), x=x * sx, y=y * sy, end=end * sx, bottom=bottom * sy
                    )
                    yield channel, line, formatted, lines
