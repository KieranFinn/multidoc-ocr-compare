"""Local OCR credentials. Only lane names leave the request dispatcher."""
import base64
from functools import lru_cache
import os
import re


CHANNELS = ("mineru", "paddle")
_TOKEN_KEY = re.compile(r"token(?:_([2-9]|[1-9][0-9]+))?")
_versions = dict.fromkeys(CHANNELS, 0)


def revision(channel):
    return _versions.get(channel, 0)


def changed(channel):
    """Wake unsent desktop claims on their next admission check."""
    _versions[channel] += 1
    unprotect.cache_clear()


def token_number(key):
    """The original primary key is slot 1. Gaps never renumber other credentials."""
    match = _TOKEN_KEY.fullmatch(key)
    return int(match[1] or 1) if match else 0


def token_key(number):
    return "token" if number == 1 else f"token_{number}"


def token_keys(meta):
    return sorted((key for key in meta if token_number(key)), key=token_number)


def label(number):
    """1 → A, 26 → Z, 27 → AA."""
    if number < 1:
        raise ValueError("invalid OCR credential number")
    name = ""
    while number:
        number, digit = divmod(number - 1, 26)
        name = chr(65 + digit) + name
    return name


def lane_label(lane):
    return lane.partition(":")[2] or "A"


def valid_lane(channel, lane):
    if lane == channel:
        return True
    base, _, suffix = lane.partition(":")
    return (channel in CHANNELS and base == channel and suffix != "A"
            and re.fullmatch("[A-Z]+", suffix) is not None)


def environment(channel):
    """Return configured slot → environment name without exposing secret values."""
    prefix = channel.upper() + "_API_TOKEN"
    result = {}
    for name in os.environ:
        if name.startswith(prefix):
            key = "token" + name[len(prefix):]
            if token_number(key) and os.environ.get(name, "").strip():
                result[key] = name
    return result


def routes(channel, meta):
    """Unique, nonempty credentials in numeric order, keeping legacy lane names."""
    result = {}
    seen = set()
    for key in token_keys(meta):
        value = meta[key]
        token = value.strip() if isinstance(value, str) else ""
        if not token or token in seen or token.startswith("dpapi:"):
            continue
        seen.add(token)
        number = token_number(key)
        lane = channel if number == 1 else channel + ":" + label(number)
        result[lane] = token
    return result


def route_names(cfg):
    return {channel: tuple(routes(channel, cfg.get(channel + "_api") or {})) for channel in CHANNELS}


def first_token(channel, meta):
    return next(iter(routes(channel, meta).values()), None)


def _dpapi(data, *, encrypt):
    """Use the current Windows account, without UI or a machine-wide key."""
    import ctypes as c
    from ctypes import wintypes as w

    class Blob(c.Structure):
        _fields_ = [("size", w.DWORD), ("data", c.c_void_p)]

    buf = c.create_string_buffer(data)
    src = Blob(len(data), c.addressof(buf))
    out = Blob()
    dll = c.WinDLL("crypt32", use_last_error=True)
    fn = dll.CryptProtectData if encrypt else dll.CryptUnprotectData
    if not fn(c.byref(src), None, None, None, None, 1, c.byref(out)):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(out.data, out.size)
    finally:
        c.memset(out.data, 0, out.size)
        c.windll.kernel32.LocalFree(c.c_void_p(out.data))


def protect(token):
    if not token or os.name != "nt":
        return token
    return "dpapi:" + base64.b64encode(_dpapi(token.encode(), encrypt=True)).decode("ascii")


@lru_cache(maxsize=128)
def unprotect(value):
    if not value.startswith("dpapi:"):
        return value
    if os.name != "nt":
        raise ValueError("需在保存令牌的 Windows 账户下解密")
    return _dpapi(base64.b64decode(value[6:], validate=True), encrypt=False).decode()
