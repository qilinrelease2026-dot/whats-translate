"""外贸常用语种表 —— 语言列表由数据驱动，不再硬编码中英俄三种。

覆盖 25+ 外贸高频语种，每个语种带：
- code: 标准语言码（用于翻译引擎 / LibreTranslate）
- name: 中文名
- en: 英文名
- script: 文字系统（用于快速检测与展示）
- regions: 常见国家/地区码（用于按客户号码国家码猜语言，本地离线查表）

新增语种只需在这里加一行，翻译引擎与接口自动支持，不用改其它代码。
"""
# (code, 中文名, English, script, 常见地区码列表)
LANGUAGES = [
    ("zh",   "中文",       "Chinese",       "han",      ["CN", "TW", "HK", "SG"]),
    ("en",   "英语",       "English",       "latin",    ["US", "GB", "AU", "CA", "IN", "PH", "NG", "ZA"]),
    ("ru",   "俄语",       "Russian",       "cyrillic", ["RU", "BY", "KZ"]),
    ("es",   "西班牙语",   "Spanish",       "latin",    ["ES", "MX", "AR", "CO", "CL", "PE"]),
    ("fr",   "法语",       "French",        "latin",    ["FR", "BE", "CH", "CA", "SN", "CI"]),
    ("de",   "德语",       "German",        "latin",    ["DE", "AT", "CH"]),
    ("pt",   "葡萄牙语",   "Portuguese",    "latin",    ["PT", "BR"]),
    ("it",   "意大利语",   "Italian",       "latin",    ["IT"]),
    ("nl",   "荷兰语",     "Dutch",         "latin",    ["NL", "BE"]),
    ("pl",   "波兰语",     "Polish",        "latin",    ["PL"]),
    ("tr",   "土耳其语",   "Turkish",       "latin",    ["TR"]),
    ("ar",   "阿拉伯语",   "Arabic",        "arabic",   ["AE", "SA", "EG", "MA", "DZ", "QA", "KW"]),
    ("he",   "希伯来语",   "Hebrew",        "hebrew",   ["IL"]),
    ("hi",   "印地语",     "Hindi",         "devanagari", ["IN"]),
    ("ur",   "乌尔都语",   "Urdu",          "arabic",   ["PK"]),
    ("bn",   "孟加拉语",   "Bengali",       "bengali",  ["BD"]),
    ("th",   "泰语",       "Thai",          "thai",     ["TH"]),
    ("vi",   "越南语",     "Vietnamese",    "latin",    ["VN"]),
    ("id",   "印尼语",     "Indonesian",    "latin",    ["ID"]),
    ("ms",   "马来语",     "Malay",         "latin",    ["MY", "SG"]),
    ("ja",   "日语",       "Japanese",      "japanese", ["JP"]),
    ("ko",   "韩语",       "Korean",        "korean",   ["KR"]),
    ("uk",   "乌克兰语",   "Ukrainian",     "cyrillic", ["UA"]),
    ("cs",   "捷克语",     "Czech",         "latin",    ["CZ"]),
    ("ro",   "罗马尼亚语", "Romanian",      "latin",    ["RO"]),
    ("el",   "希腊语",     "Greek",         "greek",    ["GR"]),
    ("sv",   "瑞典语",     "Swedish",       "latin",    ["SE"]),
    ("da",   "丹麦语",     "Danish",        "latin",    ["DK"]),
    ("fi",   "芬兰语",     "Finnish",       "latin",    ["FI"]),
    ("no",   "挪威语",     "Norwegian",     "latin",    ["NO"]),
    ("hu",   "匈牙利语",   "Hungarian",     "latin",    ["HU"]),
    ("fa",   "波斯语",     "Persian",       "arabic",   ["IR"]),
    ("sw",   "斯瓦希里语", "Swahili",       "latin",    ["KE", "TZ"]),
]

BY_CODE = {code: {"code": code, "name": cn, "en": en, "script": sc, "regions": rg}
           for code, cn, en, sc, rg in LANGUAGES}

# 国家码 -> 语种（离线查表用；一国多语时取第一个，插件端可让用户改）
REGION_TO_LANG = {}
for code, cn, en, sc, regions in LANGUAGES:
    for region in regions:
        REGION_TO_LANG.setdefault(region, code)


def guess_lang_by_region(region_code: str) -> str:
    """按国家/地区码离线猜语种，猜不到返回空串（让调用方用默认值）。"""
    if not region_code:
        return ""
    return REGION_TO_LANG.get(region_code.strip().upper(), "")


def lang_name(code: str, english: bool = False) -> str:
    info = BY_CODE.get(code or "")
    if not info:
        return code or ""
    return info["en"] if english else info["name"]


def all_codes():
    return [c for c, *_ in LANGUAGES]
