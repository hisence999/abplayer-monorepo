# -*- coding: utf-8 -*-
"""文件名解析：从文件名中提取番号、清洗标题、识别字幕/无码/分片等标记。

设计要点：
1. 先剥离发布组、站点域名、方括号广告等噪声；
2. 在噪声清洗「之前」提取字幕/无码等标记，避免 -C / -U 这类后缀被误删；
3. 按照「特例规则 -> 通用规则」的顺序匹配番号，先命中先返回；
4. 番号统一格式化（大写字母 + 连字符 + 去前导零后补足 3 位）。
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Dict, Optional

# ---------------------------------------------------------------- 噪声清洗

# 站点/发布组前后缀
_SITE_TLDS = r"com|net|org|cc|xyz|tv|me|info|app|top|club|life|vip|biz|io|la"
_NOISE_PATTERNS = [
    re.compile(rf"^\s*[a-z0-9\-]+\.(?:{_SITE_TLDS})\s*[@\-_]+", re.I),
    # 站点水印「4k2.com@番号」。@ 必须一并吃掉，否则后面的 @番号 规则会把品番整段删掉。
    re.compile(rf"(?:https?://)?(?:www\.)?[a-z0-9\-]{{2,}}\.(?:{_SITE_TLDS})@?", re.I),
    # 发布组 @handle。连字符后面常常就是番号，不能把 @NHVR-115 整段吞掉。
    re.compile(r"@[a-z][a-z0-9_]{1,30}(?![a-z0-9_\-])", re.I),
    re.compile(r"\[[^\]]*\]"),
    re.compile(r"【[^】]*】"),
    re.compile(r"（[^）]*）"),
    # 半角括号只剥水印/字幕这类标记。(SSIS-001) 里的番号不能一起删掉。
    re.compile(r"\((?:水印|有水印|新水印|无码|無碼|字幕|中字|破解)\)"),
    # 站点水印把后缀写成 1a 这类非标准 TLD 时，靠 @ 识别，例如 www.98T.1a@IPX-247。
    re.compile(r"(?:^|[\s_\-])(?:www\.)?[a-z0-9][a-z0-9\-]*\.[a-z0-9]{2,}@", re.I),
]

# 画质/编码等技术噪声
_TECH_NOISE = re.compile(
    r"\b(?:1080p|1080i|720p|480p|2160p|4k|8k|uhd|fhd|hd|sd|x264|x265|h\.?264|h\.?265|hevc|avc|"
    r"aac|ac3|dts|flac|mp3|web-?dl|webrip|bluray|blu-?ray|bdrip|bdmv|hdrip|dvdrip|dvdiso|remux|"
    r"xvid|divx|10bit|8bit|60fps|30fps|24fps|hdr|sdr|multi|repack|proper)\b",
    re.I,
)

# 标记识别（在清洗前跑）
_FLAG_RULES: Dict[str, re.Pattern] = {
    "subtitle": re.compile(
        r"(中文字幕|中字|简体|繁體|繁体|字幕|chinese\s*sub(?:title)?s?|\bsubbed\b|"
        r"[-_](?:c|ch|uc|chs|cht|sub)(?=[\s.\-_\]]|$)|"      # -C / -CH / _UC 等带分隔符
        r"(?<=\d)(?:ch|chs|cht|chn|chi|chinese|unc|uc|c|u|sub)(?=$|[\s._\-]))",  # 171CH 紧贴数字无分隔符
        re.I,
    ),
    # ltx / restored / -res 是无码修复版的隐式记号，和 -U、无码、去马赛克一样。
    # res、u 只在分隔符上认，避免 resolution、uhq 被算进去。
    "uncensored": re.compile(
        r"(无码|無碼|无修正|無修正|无码破解|破解|"
        r"去马赛克|去馬賽克|无马赛克|無馬賽克|马赛克破解|馬賽克破解|"
        r"uncensor(?:ed)?|decensor(?:ed)?|uncen|nomosaic|unmosaic|"
        r"mosaic[._\-\s]?removed|removed[._\-\s]?mosaic|"
        r"ltx|"
        r"(?:^|[-_.\s])(?:restored\d*|res|uc|cl|u)(?=[-_.\s]|$)|"
        r"(?<=\d)(?:unc|uc|cl)(?=$|[\s._\-]))",
        re.I,
    ),
    "leak": re.compile(r"(流出|泄漏|泄露|\bleak(?:ed)?\b)", re.I),
    "hd4k": re.compile(r"(\b4k\b|\b2160p\b|\buhd\b)", re.I),
    "vr": re.compile(r"(\bvr\b|\bvr视频\b|3dvr)", re.I),
}

# 分片。VR 常见四种写法都要认：
#   sivr-270-7 / dsvr01546-4          番号后再接一段小序号
#   MDVR-027_A / BIKMVR-078C / _F     字母段，A=1 … H=8；VR 才把 C/F/G/H 当段号
#   BIBIVR-011-R3_4K / -R2_sbs        R 加序号，后面可以跟画质
#   .part2 / cd2 / part2-icao.me      关键字
#   SAVR-300f-4k60fps                 字母段在画质前，4k 和 60fps 连写也剥掉
# 普通片的 -C / -U 仍是中文字幕 / 无码，不当成段号。番号本身的数字（MDVR-018、3DSVR-0953）也不是段号。
_PART_KEYWORD = re.compile(
    r"(?:^|[-_.\s@]|(?<=\d))(?:cd|part|pt|disc|disk|vol|dvd)[-_.\s]?(\d{1,2})(?=[-_.\s]|$)",
    re.I,
)
_PART_OF = re.compile(r"(?:^|[-_.\s])(\d{1,2})of(\d{1,2})(?=[-_.\s]|$)", re.I)
_PART_R = re.compile(r"[-_.\s]r(\d{1,2})$", re.I)
_PART_NUM = re.compile(r"[-_.\s](\d{1,2})$")
_PART_LETTER = re.compile(r"[-_\s]([a-z])$", re.I)
_PART_GLUED = re.compile(r"(\d)([a-z])$", re.I)
# kavr00358vrv18khia2 / h_1127gopj00586vrv1uhqe4：vrv 标记贴在番号后，最后一位才是段号。
_PART_VRV = re.compile(r"(?i)^(.*)vrv\d+[a-z][a-z0-9]*(\d)$")
_PART_PAREN = re.compile(r"[-_.\s]?[\(\[](\d{1,2})[\)\]]")
_QUALITY_TAIL = re.compile(
    r"(?:[_\-\s.]+(?:180x180|"
    r"(?:\d{3,4}p|[2-8]k|12k)(?:\d{2,3}fps)?|\d{3,5}x\d{3,5}|"
    r"\d{2,3}fps|180|360|3d[hv]|(?:sbs|ou|tb|lr)(?:180)?|rl|hq|uhq|hdr|high|"
    r"vr(?:180|360)?|3dvr|fisheye|mkx200|uhd|fhd|h\.?26[45]|x26[45]|hevc|avc|restored\d*))+$",
    re.I,
)
_NON_VR_PART_LETTERS = set("abde")

# 清洗后若标题只剩这些残渣，说明并没有真正的标题
_JUNK_TITLE = {
    "c", "u", "uc", "ch", "chs", "cht", "sub", "subs", "full", "hd", "fhd", "new",
    "mp4", "mkv", "avi", "wmv", "final", "ver", "part", "cd", "carib", "leak", "fin",
}

# 通用规则里需要排除的假前缀
_FAKE_PREFIX = {
    "cd", "part", "pt", "disc", "disk", "vol", "ep", "sp", "ch", "no", "nov", "hd",
    "mp", "ts", "av", "vr", "the", "and", "for", "ver", "rev", "top", "new", "sub",
}


def _fmt_num(num: str, min_width: int = 3) -> str:
    stripped = num.lstrip("0") or "0"
    return stripped.zfill(min_width) if len(stripped) < min_width else stripped


# 数字前缀属于正式番号的素人系列（只看字母部分）。
# 无分隔符的 DMM CID（h_1248kiwvr00266）里，其余开头数字是厂商号，要去掉。
_MARKET_KEEP_LETTERS = {
    "ARA", "DAYD", "DCV", "DOC", "EVA", "GANA", "HHL", "JAC", "JKZ", "LUXU",
    "MAAN", "MFC", "MIUM", "MLA", "NTK", "NTR", "OOTS", "ORE", "OREC", "OTIM",
    "SCUTE", "SIMM", "SIRO", "SUKE",
}


def _fmt_market(m: re.Match) -> str:
    digits, letters, _sep, num = m.group(1), m.group(2), m.group(3), m.group(4)
    letters_u = letters.upper()
    number = _fmt_num(num)
    # 300NTK / 259LUXU 的数字属于品番；1248KIWVR、116SHN 的数字是 DMM 厂商号。
    if letters_u in _MARKET_KEEP_LETTERS:
        return f"{digits}{letters_u}-{number}"
    return f"{letters_u}-{number}"


def _fmt_standard(m: re.Match) -> str:
    suffix = (m.group(3) or "").upper()
    return f"{m.group(1).upper()}-{_fmt_num(m.group(2))}{suffix}"


# ---------------------------------------------------------------- 番号规则
# 每条规则： (规则名, 正则, 格式化函数)
_CODE_RULES: list[tuple[str, re.Pattern, Any]] = [
    (
        "FC2",
        re.compile(r"fc-?2[\s\-_]*(?:ppv|PPV)?[\s\-_]*(\d{6,8})", re.I),
        lambda m: f"FC2-PPV-{m.group(1)}",
    ),
    (
        "HEYZO",
        re.compile(r"heyzo[\s\-_]*(?:hd)?[\s\-_]*(\d{4})", re.I),
        lambda m: f"HEYZO-{m.group(1)}",
    ),
    (
        "XXX-AV",
        re.compile(r"xxx[\s\-_]*av[\s\-_]*(\d{4,5})", re.I),
        lambda m: f"XXX-AV-{m.group(1)}",
    ),
    (
        "GIRLSDELTA",
        re.compile(r"girlsdelta[\s\-_]*(\d{3,5})(?![a-z0-9])", re.I),
        lambda m: f"GIRLSDELTA-{_fmt_num(m.group(1))}",
    ),
    (
        "JVRPORN",
        re.compile(r"jvrporn[\s\-_]*(\d{5,8})(?![a-z0-9])", re.I),
        lambda m: f"JVRPORN-{m.group(1)}",
    ),
    (
        # FANZA CID 13dsvr00953 / 13dsvr01650，以及文件名 3DSVR-0953。
        # 前面的 1 是厂商号；品番本身是 3DSVR。编号习惯保留 4 位。
        "3DSVR",
        re.compile(
            r"(?<![a-z0-9])(?:h_)?(?:1)?3dsvr[\s\-_]*(\d{3,5})(?![a-z0-9])",
            re.I,
        ),
        lambda m: f"3DSVR-{_fmt_num(m.group(1), 4)}",
    ),
    (
        "MARKET",  # 259LUXU-1234 / 300MAAN-123；无分隔符时 1248kiwvr00266 要去掉厂商号
        re.compile(
            r"(?<![a-z0-9])(\d{2,4})([a-z]{2,6})([\s\-_]+)?(\d{2,5})(?![a-z0-9])",
            re.I,
        ),
        _fmt_market,
    ),
    (
        "DATE-NUM",  # 无码厂常见 123456-789 / 010112_001
        re.compile(r"(?<!\d)(\d{6})[\-_](\d{2,3})(?!\d)"),
        lambda m: f"{m.group(1)}-{m.group(2)}",
    ),
    (
        "LABEL-NUM",  # T28-625 这类「1 个字母 + 数字」厂牌
        re.compile(r"(?<![a-z0-9])([a-z]\d{2,4})-(\d{2,5})(?![a-z0-9])", re.I),
        lambda m: f"{m.group(1).upper()}-{_fmt_num(m.group(2))}",
    ),
    (
        "TOKYOHOT",  # n1234 / n-0846 / k1234
        re.compile(r"(?<![a-z0-9])([nk])[\s\-_]?(\d{4})(?![a-z0-9])", re.I),
        lambda m: f"{m.group(1).lower()}{m.group(2)}",
    ),
    (
        # 厂牌超过 6 个字母时，STANDARD 会漏。必须带连字符，避免英文句子被拆成番号。
        "LONG-LABEL",
        re.compile(r"(?<![a-z0-9])([a-z]{7,12})-(\d{2,5})(?![a-z0-9])", re.I),
        lambda m: f"{m.group(1).upper()}-{_fmt_num(m.group(2))}",
    ),
    (
        "STANDARD",  # ABC-123 / ABCD00123 / ssis 001 / IRO061C / IBW-411Z / MDVR-018B
        # 厂牌前缀 [2,6] 字母 + 可选分隔符 + 编号。
        # 紧跟的字幕/版本/分片字母（ch/c/u/j/a/b 等）吞掉，不写进番号。
        # Z 是 IBW 等厂牌的正式后缀，保留为 IBW-411Z。
        re.compile(
            r"(?<![a-z0-9])"
            r"([a-z]{2,6})"
            r"[\s\-_.]?"
            r"(\d{1,5})"
            r"(z)?"
            r"(?:[\s._\-]?(?:ch|chs|cht|chn|chi|chinese|unc|uc|c|u|cl|sub|multi|j|a|b|d|e))*"
            r"(?![a-z0-9])",
            re.I,
        ),
        _fmt_standard,
    ),
]


def _strip_noise(text: str) -> str:
    out = text
    # 剥离紧贴番号数字后的字幕 / 分片后缀：760CH -> 760、018B -> 018、877J -> 877。
    # 只作用于数字后的边界，避免误伤 CHN-123、3DSVR（D 后面还有字母）。
    # Z 不剥：IBW-411Z 的 Z 是正式品番。
    out = re.sub(
        r"(?<=\d)(?:ch|chs|cht|chinese|unc|uc|c|j|a|b|d|e|sub)(?=$|[\s._\-])",
        " ",
        out,
        flags=re.I,
    )
    for pat in _NOISE_PATTERNS:
        out = pat.sub(" ", out)
    # DMM 高清前缀、贴在编号后的 vrv 发布标记、左右/上下立体标记。
    out = re.sub(r"(?<![a-z0-9])h_(?=\d)", " ", out, flags=re.I)
    out = re.sub(r"(?<=\d)vrv[0-9][a-z0-9]*", " ", out, flags=re.I)
    out = re.sub(
        r"(?:^|[\s_\-])(?:lr_180|180_lr|tb_180|180_tb)(?=$|[\s_\-.])",
        " ",
        out,
        flags=re.I,
    )
    out = _TECH_NOISE.sub(" ", out)
    # 4K60fps、5K_90FPS 这类粘在一起的画质标记，词边界规则吃不到。
    out = re.sub(
        r"(?:^|[\s._\-])(?:(?:4k|5k|8k|2160p|1440p|1080p|720p|480p|"
        r"60fps|90fps|30fps|24fps|uhq|uhd|fhd)+)(?=$|[\s._\-])",
        " ",
        out,
        flags=re.I,
    )
    out = re.sub(r"\s+", " ", out).strip(" .-_")
    return out


def detect_flags(raw: str) -> Dict[str, int]:
    return {name: int(bool(pat.search(raw))) for name, pat in _FLAG_RULES.items()}


def edition_rank(path_or_name: str) -> int:
    """默认播放优先级：ltx 最高，restored / res 其次，其余无码记号再次。

    只看文件名和直接父目录，不看更上层的盘符或分类夹。
    """
    text = str(path_or_name or "").replace("\\", "/")
    name = text.rsplit("/", 1)[-1]
    parent = text.rsplit("/", 1)[0].rsplit("/", 1)[-1] if "/" in text else ""
    stem = name.rsplit(".", 1)[0]
    raw = f"{parent} {stem}".strip()
    if re.search(r"ltx", raw, re.I):
        return 3
    if re.search(r"(?:^|[-_.\s])(?:restored\d*|res)(?=[-_.\s]|$)", raw, re.I):
        return 2
    if _FLAG_RULES["uncensored"].search(raw):
        return 1
    return 0


_RES_RULES = [
    (re.compile(r"\b(?:2160p|4k|uhd)\b", re.I), "2160p"),
    (re.compile(r"\b(?:1440p|2k)\b", re.I), "1440p"),
    (re.compile(r"\b(?:1080p|fullhd|fhd)\b", re.I), "1080p"),
    (re.compile(r"\b(?:720p)\b", re.I), "720p"),
    (re.compile(r"\b(?:480p|sd)\b", re.I), "480p"),
]


def detect_resolution(raw: str) -> str:
    """从文件名/目录名提取分辨率标签，用于同番号多版本的质量比较。"""
    for pat, label in _RES_RULES:
        if pat.findall(raw):
            return label
    return ""


def _letter_part(base: str, letter: str) -> Optional[int]:
    """尾部单字母是否是段号。U 一律是无码；C/F/G/H 只在番号含 vr 时是段号。"""
    letter = (letter or "").lower()
    if len(letter) != 1 or letter == "u" or not letter.isalpha():
        return None
    if re.search(r"vr", base or "", re.I):
        return ord(letter) - ord("a") + 1
    if letter in _NON_VR_PART_LETTERS:
        return ord(letter) - ord("a") + 1
    return None


def _part_in_range(n: int) -> bool:
    return 1 <= n <= 30


def volume_core(stem: str) -> str:
    """去掉末尾画质、立体标记和 restored，便于认段号。"""
    return _QUALITY_TAIL.sub("", (stem or "").strip()).rstrip("._- ")


def volume_parts(stem: str) -> tuple[str, Optional[int], str, int]:
    """扫描和播放共享段号识别。保留段号后的版本标签及 1ofN 声明的总段数。"""
    raw = (stem or "").strip()
    if not raw:
        return "", None, "", 0

    for pat in (_PART_KEYWORD, _PART_OF):
        found = list(pat.finditer(raw))
        if not found:
            continue
        match = found[-1]
        number = int(match.group(1))
        if _part_in_range(number):
            total = int(match.group(2)) if pat is _PART_OF else 0
            return raw[:match.start()].rstrip("._- @"), number, raw[match.end():], total

    core = volume_core(raw)
    suffix = raw[len(core):]
    vrv = _PART_VRV.search(core)
    if vrv and _part_in_range(int(vrv.group(2))):
        return vrv.group(1).rstrip("._- "), int(vrv.group(2)), raw[len(vrv.group(1)):vrv.start(2)] + suffix, 0

    rev = _PART_R.search(core)
    if rev and _part_in_range(int(rev.group(1))):
        return core[: rev.start()].rstrip("._- "), int(rev.group(1)), suffix, 0

    num = _PART_NUM.search(core)
    if num and _part_in_range(int(num.group(1))):
        base = core[: num.start()].rstrip("._- ")
        # 前面已经有一组至少 3 位的番号数字，末尾这个小数字才是段号。
        if re.search(r"\d{3,}", base):
            return base, int(num.group(1)), suffix, 0

    paren = list(_PART_PAREN.finditer(core))
    if paren and _part_in_range(int(paren[-1].group(1))):
        match = paren[-1]
        return core[: match.start()].rstrip("._- "), int(match.group(1)), raw[match.end():], 0

    separated = _PART_LETTER.search(core)
    if separated:
        base = core[: separated.start()].rstrip("._- ")
        number = _letter_part(base, separated.group(1))
        if number:
            return base, number, suffix, 0

    glued = _PART_GLUED.search(core)
    if glued:
        base = core[:-1]
        number = _letter_part(base, glued.group(2))
        if number:
            return base, number, suffix, 0
    return raw, None, "", 0


def split_volume(stem: str) -> tuple[str, Optional[int]]:
    """拆出 (去掉分片后缀的基础名, 分片序号)。没有分片后缀时序号为 None。"""
    base, number, _, _ = volume_parts(stem)
    return base, number


def detect_part(stem: str) -> int:
    _base, number = split_volume(stem)
    return number or 1


def extract_code(text: str) -> tuple[Optional[str], str, str]:
    """返回 (格式化番号, 原始匹配串, 规则名)。未识别时返回 (None, '', '')。"""
    cleaned = _strip_noise(text)
    for name, pat, fmt in _CODE_RULES:
        for m in pat.finditer(cleaned):
            if name == "STANDARD" and m.group(1).lower() in _FAKE_PREFIX:
                continue
            if name == "MARKET" and len(m.group(1)) + len(m.group(2)) < 4:
                continue
            return fmt(m), m.group(0), name
    return None, "", ""


# 发布组 / 压制标记。LTX、restored、wm 不是片名。
# ja / wm / pj 太短，只在分隔符边界上剥；LTX 等允许贴在中文名末尾（小岛美子LTX）。
_RELEASE_TOKEN = r"ltx|jasna|pj|restored\d*|remuxed|uhq|wm|ja"
_RELEASE_NOISE = re.compile(
    rf"(?:^|[\s._\-])(?:{_RELEASE_TOKEN})(?=[\s._\-]|$)",
    re.I,
)
_RELEASE_TAIL = re.compile(r"(?:ltx|jasna|restored\d*|remuxed|uhq)$", re.I)
# 已经把点号洗成空格的水印，例如标题字段里的「www 98T 1a@」。
_SPACED_SITE = re.compile(r"(?:^|\s)www(?:\s+[a-z0-9]+){1,4}\s*@", re.I)


def _clean_title(stem: str, code_raw: str) -> str:
    title = _strip_noise(stem)
    if code_raw:
        title = title.replace(code_raw, " ")
    title = re.sub(
        r"(中文字幕|中字|简体|繁體|繁体|字幕|无码|無碼|无修正|無修正|uncensored|uncen|"
        r"chinese\s*sub(?:title)?s?|subbed|流出|泄漏|泄露|leaked|leak|破解)",
        " ", title, flags=re.I,
    )
    title = re.sub(r"[-_\s.]+(?:cd|part|pt|disc|disk|vol)[-_\s.]?\d{1,2}\b", " ", title, flags=re.I)
    # 去掉孤立的 -c / -u / -uc / -ch 之类的版本后缀
    title = re.sub(r"(?:^|[\s._\-])(?:c|u|uc|ch|chs|cht|sub)(?=[\s._\-]|$)", " ", title, flags=re.I)
    title = _RELEASE_NOISE.sub(" ", title)
    title = _RELEASE_TAIL.sub(" ", title)
    title = _SPACED_SITE.sub(" ", title)
    # 孤立的 VR、修正序号 R1/R3。格式标记，不是片名。
    title = re.sub(r"(?:^|[\s._\-])(?:vr|r\d{1,2})(?=[\s._\-]|$)", " ", title, flags=re.I)
    title = re.sub(r"[\s._\-]+", " ", title).strip(" .-_@")
    if title.lower() in _JUNK_TITLE or len(title) <= 1:
        return ""
    return title


def is_placeholder_title(title: str, code: str = "") -> bool:
    """文件名残渣或纯番号。刮削到真标题时应当覆盖。"""
    text = (title or "").strip()
    if not text:
        return True
    # 连字符和空格不同仍是同一番号，例如文件名留下的「MURIKURI 013」。
    # 日文片名里的汉字不能算进比较，否则「DASD-572 近親…」会被看成纯番号。
    folded = re.sub(r"[^A-Za-z0-9]", "", text).upper()
    code_folded = re.sub(r"[^A-Za-z0-9]", "", code or "").upper()
    other = re.sub(r"[A-Za-z0-9\s._\-]+", "", text)
    if code_folded and folded == code_folded and not other:
        return True
    washed = _clean_title(text, "")
    if code:
        washed = re.sub(re.escape(str(code)), " ", washed, flags=re.I)
        washed = re.sub(r"[\s._\-]+", " ", washed).strip(" .-_")
    return not washed


def path_fingerprint(path: str) -> str:
    return hashlib.sha1(str(path).lower().encode("utf-8", "ignore")).hexdigest()[:12]


def parse_file(path: str | Path) -> Dict[str, Any]:
    """解析单个视频文件路径，返回归并所需的全部信息。"""
    p = Path(path)
    stem = p.stem
    raw = f"{p.parent.name} {stem}"  # 目录名常常也带番号，一并参与判断

    flags = detect_flags(raw)
    part = detect_part(stem)
    resolution = detect_resolution(raw)

    code, code_raw, rule = extract_code(stem)
    if not code:  # 文件名没有就退回目录名
        code, code_raw, rule = extract_code(p.parent.name)
        if code:
            rule += "(dir)"

    title = _clean_title(stem, code_raw)
    if not title:
        title = code or stem

    if code:
        key = code.upper()
        has_code = 1
    else:
        key = f"NC:{path_fingerprint(str(p))}"
        has_code = 0

    return {
        "key": key,
        "code": code or "",
        "has_code": has_code,
        "code_rule": rule,
        "title": title,
        "part": part,
        "resolution": resolution,
        "folder": str(p.parent),
        "filename": p.name,
        "ext": p.suffix.lower(),
        **flags,
    }
