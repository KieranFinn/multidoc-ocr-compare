"""Plain bibliographic text from OCR. Keep the source channel's markup in the evidence."""
import re


_SCRIPT = re.compile(r"</?(?:sub|sup)\s*>", re.I)
_NUMBER = re.compile(r"<(sub|sup)>([-+−]?\d{1,3}[+−-]?)</\1\s*>", re.I)
_SCRIPTS = {
    "sup": str.maketrans("0123456789+-−", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻"),
    "sub": str.maketrans("0123456789+-−", "₀₁₂₃₄₅₆₇₈₉₊₋₋"),
}
_LINK = re.compile(r"(?:https?://|www\.|\bdoi:|\b10\.\d{4,9}/)\S*$", re.I)


def reference_text(text):
    """Unwrap only OCR script tags. Keep literal title brackets, URLs and scientific numbers."""
    if not text or "<" not in text:
        return text

    def number(match):
        tag, digits = match[1].lower(), match[2]
        left = text[:match.start()]
        right = text[match.end():]
        # A digit in a URL, a year, or a page range must stay an ordinary digit.
        if not _LINK.search(_SCRIPT.sub("", left)) and (
            re.search(r"[A-Za-zΑ-ω)]$", left)
            or tag == "sup" and re.match(r"[A-Z][a-z]?\b", right)
        ):
            return digits.translate(_SCRIPTS[tag])
        return digits

    return _SCRIPT.sub("", _NUMBER.sub(number, text))
