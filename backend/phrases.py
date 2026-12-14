"""外贸话术库 —— 手机端/插件端共用的快捷回复模板。

设计：
- 每条话术有 id、中文原文、分类；译文不预存，走翻译引擎实时翻（语种无限扩展）。
- 支持用户自定义（存 JSON 文件，随项目走，可 git 管理），不写死在代码里。
- 变量用 {{变量}} 占位，前端可填入订单号/客户名等，翻译时原样保留英文变量。
"""
import json
import os
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent / "data" / "phrases.json"

# 内置话术（外贸高频场景）。变量用 {{name}} 形式，翻译时保留不被译。
BUILTIN = [
    {"id": "greet",        "category": "开场", "zh": "您好！很高兴为您服务，请问有什么可以帮您？"},
    {"id": "inquiry",      "category": "询价", "zh": "请问您想了解哪款产品？方便告诉我数量和目标市场吗？"},
    {"id": "quote",        "category": "报价", "zh": "好的，我这边给您整理一份正式报价单，请稍等。"},
    {"id": "moq",          "category": "报价", "zh": "这款的最小起订量是 {{MOQ}}，量大可以再谈价格。"},
    {"id": "shipping",     "category": "物流", "zh": "付款后我们会在 {{天数}} 个工作日内发货，发货后给您追踪单号。"},
    {"id": "tracking",     "category": "物流", "zh": "您的订单 {{单号}} 已发出，追踪单号是 {{运单号}}，可以随时查进度。"},
    {"id": "delay",        "category": "物流", "zh": "抱歉，因 {{原因}} 发货稍有延迟，预计 {{日期}} 发出，感谢您的耐心等待。"},
    {"id": "payment",      "category": "支付", "zh": "我们支持 {{支付方式}}，付款后请把凭证发我，我帮您确认。"},
    {"id": "address",      "category": "售后", "zh": "如需修改收货地址，请把新地址和下单手机号发我核验后为您处理。"},
    {"id": "return",       "category": "售后", "zh": "退货请先在后台申请，获得授权后按地址寄回，收到后为您退款。"},
    {"id": "complaint",    "category": "售后", "zh": "非常抱歉给您带来不便，我马上帮您核实，稍后给您明确答复。"},
    {"id": "human",        "category": "转人工", "zh": "这个问题我帮您转接同事跟进，请稍等片刻。"},
    {"id": "spec",         "category": "产品", "zh": "这款的规格参数是 {{规格}}，如需详细资料我可以发您。"},
    {"id": "certificate",  "category": "产品", "zh": "产品有 {{证书}} 认证，需要的话我可以发扫描件给您。"},
    {"id": "thanks",       "category": "收尾", "zh": "感谢您的信任，有问题随时找我！"},
    {"id": "followup",     "category": "收尾", "zh": "请问您那边考虑得怎么样了？有需要我补充的信息随时说。"},
]


def load() -> list:
    """优先读用户自定义话术文件，文件不存在则用内置。"""
    if DATA_FILE.exists():
        try:
            data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                return data
        except Exception:
            pass
    return [dict(x) for x in BUILTIN]


def save(items: list) -> bool:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    return True
