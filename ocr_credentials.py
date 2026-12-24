"""Local OCR credentials. Only lane names leave the request dispatcher."""
import base64
from functools import lru_cache
import os


def routes(channel, meta):
    """A retains the original provider name, B has a separate upload budget."""
    result = {}
    for key, lane in (("token", channel), ("token_2", channel + ":B")):
        token = (meta.get(key) or "").strip()
        if token and token not in result.values():
            result[lane] = token
    return result


def route_names(cfg):
    return {channel: tuple(routes(channel, cfg.get(channel + "_api") or {})) or (channel,)
            for channel in ("mineru", "paddle")}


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


@lru_cache(maxsize=4)
def unprotect(value):
    if not value.startswith("dpapi:"):
        return value
    if os.name != "nt":
        raise ValueError("需在保存令牌的 Windows 账户下解密")
    return _dpapi(base64.b64decode(value[6:], validate=True), encrypt=False).decode()
