"""语音转写模块回归测试。运行：python _asr_test.py"""
import os
import base64
import importlib

PASS = 0
FAIL = 0


def check(cond, name, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def fresh_asr(**env):
    """用指定环境变量重新加载 asr 模块，拿到干净的 router。"""
    for k in ("ASR_DEMO", "ASR_MODE", "GROQ_API_KEY", "OPENAI_API_KEY",
              "ASR_KEY", "ASR_LOCAL", "ASR_LOCAL_MODEL", "ALLOW_CLOUD_ASR", "TRUST_ASR_SELFHOST"):
        os.environ.pop(k, None)
    os.environ.update(env)
    import sys
    sys.modules.pop("asr", None)
    return importlib.import_module("asr")


print("=== A. base64 音频解码 ===")
m = fresh_asr()
check(m.decode_audio(base64.b64encode(b"hello").decode()) == b"hello", "正常 base64 解码")
check(m.decode_audio("!!!not-base64!!!") == b"", "非法 base64 返回空")
check(m.decode_audio("") == b"", "空串返回空")

print("\n=== B. 演示引擎（ASR_DEMO=1）===")
m = fresh_asr(ASR_DEMO="1")
r = m.ASRRouter()
check(r.demo.available(), "演示引擎已启用")
res = r.transcribe("¿Cuál es el precio?".encode())
check(res.ok and res.engine == "demo", "演示转写成功且标注 engine=demo",
      f"got {res}")
check(res.text == "¿Cuál es el precio?", "演示转写原文正确", f"got {res.text}")
check(r.configured() == [], "configured() 不含演示引擎")

print("\n=== C. 无转写服务时明确失败（绝不假装听懂）===")
m = fresh_asr()
r = m.ASRRouter()
check(r.configured() == [], "没有配置任何真实引擎")
res = r.transcribe(b"\x00\x01audio")
check(not res.ok and res.text == "", "无服务时 ok=False 且原文为空", f"got {res}")
check("no ASR engine" in res.error, "错误信息说明无引擎", f"got {res.error}")

print("\n=== D. 后端优先级顺序 ===")
m = fresh_asr(ASR_MODE="api_first", ALLOW_CLOUD_ASR="1")
r = m.ASRRouter()
names = [e.name for e in r.engines()]
check(names == ["groq", "openai", "selfhost", "local"],
      "api_first 顺序正确", f"got {names}")
m = fresh_asr(ASR_MODE="privacy_first", TRUST_ASR_SELFHOST="1")
r = m.ASRRouter()
names = [e.name for e in r.engines()]
check(names == ["local", "selfhost"],
      "privacy_first 自托管优先", f"got {names}")

print("\n=== E. 配置了 key 的引擎 available ===")
m = fresh_asr(GROQ_API_KEY="gk", ASR_MODEL="whisper-large-v3-turbo", ASR_MODE="api_first", ALLOW_CLOUD_ASR="1")
r = m.ASRRouter()
check(r.groq.available(), "Groq 引擎有 base+key+model 时可用")
check(r.configured() == ["groq"], "configured 列出 groq", f"got {r.configured()}")
m = fresh_asr(ASR_BASE_URL="http://127.0.0.1:8000/v1", ASR_KEY="sk", ASR_MODEL="large-v3", TRUST_ASR_SELFHOST="1")
r = m.ASRRouter()
check(r.selfhost.available(), "自托管引擎可用")
check(r.configured() == ["selfhost"], "configured 列出 selfhost", f"got {r.configured()}")

print("\n=== F. 演示引擎非文本音频失败 ===")
m = fresh_asr(ASR_DEMO="1")
r = m.ASRRouter()
res = r.transcribe(b"\xff\xfe\x00binary")
check(not res.ok, "非文本音频在演示模式下也失败", f"got {res}")

print("\n=== G. ASRResult 结构 ===")
m = fresh_asr()
res = m.ASRResult("t", "eng", True, "")
check(res.text == "t" and res.engine == "eng" and res.ok and res.error == "",
      "ASRResult 字段正确")

print("\n=== H. 本地免费引擎（无需 key）===")
m = fresh_asr(ASR_LOCAL="1", ASR_DEMO="1")
r = m.ASRRouter()
check(r.local.available(), "ASR_LOCAL=1 时本地引擎可用")
check(r.configured() == ["local"], "configured 列出 local", f"got {r.configured()}")
names = [e.name for e in r.engines()]
check(names.index("local") < names.index("demo"),
      "本地引擎排在演示引擎之前", f"got {names}")
m = fresh_asr()
r = m.ASRRouter()
check(not r.local.available(), "默认不启用本地引擎（不自动下载模型）")
check("local" not in r.configured(), "未启用时 configured 不含 local")

print(f"\n{'='*40}")
print(f"结果：{PASS} PASS / {FAIL} FAIL")
print(f"{'='*40}")
if FAIL:
    raise SystemExit(1)
