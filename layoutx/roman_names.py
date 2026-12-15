"""Surname spellings shared by extraction and conservative byline comparison."""
import re

# 常见韩姓 -> 罗马转写变体（保守守卫用；只做「是否可能同一人」的宽松判定）。
_TAIL_SURNAME_VARIANTS = {
    "김": {"kim", "gim"}, "이": {"lee", "yi", "rhee"}, "박": {"park", "bak", "pak"},
    "최": {"choi", "choe"}, "정": {"jung", "jeong", "chung"}, "조": {"cho", "jo"},
    "윤": {"yoon", "yun"}, "장": {"jang", "chang"}, "임": {"lim", "im"},
    "한": {"han"}, "오": {"oh"}, "서": {"seo", "suh"}, "신": {"shin", "sin"},
    "권": {"kwon", "kweon"}, "황": {"hwang"}, "안": {"ahn", "an"}, "송": {"song"},
    "유": {"yoo", "yu", "ryu"}, "류": {"yoo", "yu", "ryu"},
    "전": {"jeon", "jun", "chun"}, "홍": {"hong"}, "고": {"ko", "go"},
    "문": {"moon", "mun"}, "양": {"yang"}, "손": {"son"},
    "배": {"bae", "pae"}, "백": {"baek", "paek"}, "남": {"nam"},
    "심": {"shim", "sim"}, "노": {"noh", "roh"}, "강": {"kang", "gang"},
    "구": {"koo", "gu"},
    "연": {"yeon", "yon"},
    # 2 字复姓优先于首字判定
    "남궁": {"namkung", "namgoong", "namgung"}, "사공": {"sagong", "sakong"},
    "선우": {"sunwoo", "seonwoo"}, "제갈": {"jegal", "jekal"},
    "황보": {"hwangbo"},
}
_TAIL_COMPOUND_SURNAMES = ("남궁", "사공", "선우", "제갈", "황보")

# 语料中确证的高频异写补充（上表逐项保留，仅扩充 allowed variants，
# 避免把 "Yim, Young-eon"(임) / "You, Hyo Jin"(유) / "Goo, Hye Kyoung"(구)
# / "Paik, Chan Young"(백) 这类正确署名误判成跨作者错配）。
_TAIL_SURNAME_ALIASES = {
    "임": {"yim"}, "유": {"you"}, "류": {"you"},
    "구": {"goo"}, "백": {"paik"},
}


def _tail_surname_variants(author_name):
    """取 authors[0] 的姓：复姓优先，否则首字；无法判定返回 None。"""
    name = (author_name or "").strip()
    for comp in _TAIL_COMPOUND_SURNAMES:
        if name.startswith(comp):
            return set(_TAIL_SURNAME_VARIANTS[comp]) | _TAIL_SURNAME_ALIASES.get(comp, set())
    if name and "\uac00" <= name[0] <= "\ud7a3":
        # 外文姓名音译（如 고바야시요시아키）无法按韩姓拆姓，放行不拦。
        m = re.match(r"[\uac00-\ud7a3]+", name)
        if m and len(m.group(0)) >= 5:
            return None
        base = _TAIL_SURNAME_VARIANTS.get(name[0])
        if base is not None:
            return set(base) | _TAIL_SURNAME_ALIASES.get(name[0], set())
    return None
