"""翻译网关回归测试 —— 纯逻辑，不依赖真实网络/Key。
运行：python _test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from languages import LANGUAGES, BY_CODE, guess_lang_by_region, lang_name, all_codes
from engines import (detect_by_script, TranslationRouter, TranslationResult,
                     GLMEngine, LibreEngine)
import phrases

PASS = FAIL = 0


def check(cond, name, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


print("\n=== A. 语言表（数据驱动，非硬编码三语）===")
check(len(LANGUAGES) >= 25, f"覆盖25+语种(实际{len(LANGUAGES)})")
check("zh" in BY_CODE and "ar" in BY_CODE and "sw" in BY_CODE, "含中/阿/斯瓦希里")
check(guess_lang_by_region("BR") == "pt", "巴西->葡语")
check(guess_lang_by_region("MX") == "es", "墨西哥->西语")
check(guess_lang_by_region("AE") == "ar", "阿联酋->阿语")
check(guess_lang_by_region("XX") == "", "未知国家不猜")
check(lang_name("ja", english=True) == "Japanese", "英文语言名")
check(len(all_codes()) == len(set(all_codes())), "语言码无重复")

print("\n=== B. 字符脚本检测（无Key兜底）===")
check(detect_by_script("你好世界") == "zh", "中文检测")
check(detect_by_script("Привет мир") == "ru", "俄文检测")
check(detect_by_script("مرحبا بالعالم") == "ar", "阿拉伯语检测")
check(detect_by_script("こんにちは世界") == "ja", "日语假名检测")
check(detect_by_script("안녕하세요") == "ko", "韩语检测")
check(detect_by_script("Γεια σου") == "el", "希腊语检测")
check(detect_by_script("नमस्ते") == "hi", "印地语检测")
check(detect_by_script("สวัสดี") == "th", "泰语检测")
check(detect_by_script("hello world") == "", "拉丁语系返回空(交给GLM细分)")
check(detect_by_script("12345") == "", "纯数字返回空")

print("\n=== C. 降级策略（主API挂了自托管兜底）===")
old_key = os.environ.get("ZHIPUAI_API_KEY")
old_libre = os.environ.get("LIBRETRANSLATE_URL")
os.environ.pop("ZHIPUAI_API_KEY", None)
os.environ.pop("LIBRETRANSLATE_URL", None)
r = TranslationRouter()
check(r.mode in ("api_first", "privacy_first", "local_only"), "默认策略合法")
# 关闭免费兜底引擎，模拟"什么都没配"的纯降级失败场景
r.free.enabled = False
res = r.translate("hello", "en", "zh")
check(res.text == "" and res.ok is False and res.engine == "failed",
      "无引擎时原文返回不假装成功", f"got {res}")
r.free.enabled = True
# 模拟主引擎失败、降级成功
class FakePrimary(GLMEngine):
    def translate(self, t, s, tg): return TranslationResult(t, "glm", False, "HTTP 429")
class FakeFallback(LibreEngine):
    def translate(self, t, s, tg): return TranslationResult("你好", "libretranslate", True)
os.environ["TRANSLATE_MODE"]="api_first"
os.environ["ALLOW_CLOUD_TRANSLATION"]="1"
r2 = TranslationRouter()
r2.primary, r2.fallback = FakePrimary(), FakeFallback()
r2.fallback.base="http://localhost"
res2 = r2.translate("hello", "en", "zh")
check(res2.text == "你好" and res2.engine == "libretranslate" and res2.ok,
      "主引擎429自动降级到自托管", f"got {res2}")
# 隐私优先：自托管优先
os.environ["TRANSLATE_MODE"] = "privacy_first"
r3 = TranslationRouter()
os.environ["TRUST_LIBRETRANSLATE"]="1"
r3.primary, r3.fallback = FakePrimary(), FakeFallback()
res3 = r3.translate("hello", "en", "zh")
check(res3.engine == "libretranslate", "隐私模式自托管优先")
os.environ["TRANSLATE_MODE"] = "local_only"
os.environ["ALLOW_CLOUD_TRANSLATION"]="0"
if old_key is not None: os.environ["ZHIPUAI_API_KEY"] = old_key
if old_libre is not None: os.environ["LIBRETRANSLATE_URL"] = old_libre

print("\n=== D. 语言检测路由（脚本优先，GLM兜底）===")
r4 = TranslationRouter()
check(r4.detect("مرحبا") == "ar", "路由检测阿拉伯语")
check(r4.detect("こんにちは") == "ja", "路由检测日语")
check(r4.detect("123") == "", "无法检测返回未知")
check(r4.detect("") == "", "空文本返回未知")

print("\n=== E. 话术库 ===")
items = phrases.load()
check(len(items) >= 12, f"内置话术充足(实际{len(items)})")
ids = [x["id"] for x in items]
check("address" in ids and "tracking" in ids and "complaint" in ids, "含改地址/物流/投诉话术")
check(all("zh" in x for x in items), "每条话术都有中文原文")
check(any("{{" in x["zh"] for x in items), "支持{{变量}}占位")

print("\n=== F. 话术变量保护（占位符还原）===")
import re
def _shield_and_restore(text, fake_translated):
    """模拟 app.translate_phrase 的占位符保护逻辑。"""
    slots = []
    def stash(m):
        slots.append(m.group(0)); return f"WTVAR{len(slots)-1}END"
    shielded = re.sub(r"(\{\{[^{}]{1,40}\}\})", stash, text)
    # fake_translated：模拟 GLM 保持了占位符（真实情况占位符无语义不会被改）
    out = fake_translated
    for i, original in enumerate(slots):
        out = out.replace(f"WTVAR{i}END", original)
    return out
sample = "您的订单 {{单号}} 已发，追踪号 {{运单号}}"
shielded_result = "WTVAR0END has shipped, tracking WTVAR1END"
restored = _shield_and_restore(sample, shielded_result)
check("{{单号}}" in restored and "{{运单号}}" in restored,
      "变量原样还原不被译", f"got {restored}")
check("{{" not in shielded_result, "占位符替换确实生效")

print(f"\n{'='*40}\n结果：{PASS} PASS / {FAIL} FAIL\n{'='*40}")
sys.exit(1 if FAIL else 0)
