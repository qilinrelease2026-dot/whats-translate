# 可选离线中英短语语音翻译（试验功能）

这是 **分句语音识别 → 本地翻译 → 客户端合成语音** 的低成本保底路径，不是逐词实时同传，也不读取个人 WhatsApp 通话流。无需在线语言 API，但浏览器或客户端需要连接用户信任的自托管后端。精度、等待时间和麦克风权限取决于硬件、输入语言和客户端，本模式不保证商业通话翻译质量；不要据此直接确认价格、数量、日期和订单标识。

## 安装后端可选依赖

先按原部署指南安装后端，再在同一个 Python 虚拟环境中从项目根目录执行：

```sh
python -m pip install -r backend/requirements-local.txt
```

由管理员手动准备本地模型（程序启动或处理语音时不会联网下载）。两个 Vosk 模型和两个 Argos 模型约 220 MB 压缩体积；请在可信主机上下载官方文件并检查：

| 文件（下载后解压，保留原目录名） | SHA-256（本次已验证下载文件） |
| --- | --- |
| [vosk-model-small-cn-0.22.zip](https://alphacephei.com/vosk/models/vosk-model-small-cn-0.22.zip) | `3af8b0e7e0f835ae9d414ce5df580237a3cfb08d586c9fbbb0f7ff29ad5b14ba` |
| [vosk-model-small-en-us-0.15.zip](https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip) | `30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498` |
| [translate-zh_en-1_9.argosmodel](https://argos-net.com/v1/translate-zh_en-1_9.argosmodel) | `62e7af5a3a48b530e47b7b3e5c78c2de79073ecd815750d2bf3ab35b4a67da2d` |
| [translate-en_zh-1_9.argosmodel](https://argos-net.com/v1/translate-en_zh-1_9.argosmodel) | `433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab` |

以上 SHA-256 是本次实际下载副本的完整性校验，不是发布方数字签名。不要从未知镜像下载模型，不要把模型或模型目录中的文件加入项目仓库。

模型文件都是 ZIP 格式，可执行 `python -m zipfile -e <已下载文件> <模型根目录>`。模型根目录例：

```text
/path/to/offline-models/
  vosk-model-small-cn-0.22/
  vosk-model-small-en-us-0.15/
  translate-zh_en-1_9/
  translate-en_zh-1_9/
```

仅设置管理员指定的绝对路径：

```sh
LOCAL_VOSK_ROOT=/path/to/offline-models
LOCAL_MT_ROOT=/path/to/offline-models
ASR_MODE=local_only
TRANSLATE_MODE=local_only
ALLOW_CLOUD_ASR=0
ALLOW_CLOUD_TRANSLATION=0
ASR_DEMO=0
ASR_LOCAL=0
TRUST_ASR_SELFHOST=0
TRUST_LIBRETRANSLATE=0
```

不要设定不受信的第三方服务。模型未安装或无法加载时明确报错，模型文件存在检查不等同于性能或准确性验收。Vosk 此适配器只支持 16 kHz 单声道 PCM16 WAV 且语言明确为中文/英文；Argos 此适配器只支持中英两个已安装的明确方向。第一句可能有模型加载延迟，正式部署前在隔离环境实测，保持同一服务进程。浏览器语音合成如无确认为本地的目标语言语音时，只显示字幕，不应悄悄发送文本至在线 TTS 服务。

## 复现真实免费引擎测试

后端（不安装模型也可运行的安全测试）：

```sh
cd backend
python test_local_phrase.py
```

验证真实模型时需要提前安装 eSpeak NG 和 FFmpeg（都是本地工具），准备模型、配置前述环境变量。

```sh
python test_local_phrase.py --real-voice-benchmark --repetitions 1
```

基准会临时生成四段中英文合成语音，使用真实模型读取 PCM WAV、生成译文、合成译音，输出每段实测时间，并删除临时音频文件。不会把任何语音送往在线服务。它不是物理设备、真实人声或 WhatsApp 电话验收；输出的译文需要人工判断准确性，延迟包括首次加载费用而不包括网络上传和实际播放时间。不要把仅非空输出视为准确率通过。

## 真实基准的结果与限制（2026-12-30）

在共享 CPU 测试环境，使用 eSpeak NG 合成四句非用户语音。实际 Vosk→Argos→eSpeak 各段均生成 WAV 输出，但翻译质量未通过：

| 参考语义 | 实际识别 | 实际译文 |
| --- | --- | --- |
| Hello. How much does this product cost? | the low how much does this product cast | 产品投出多少 |
| 您好，请问这个产品多少钱？ | 您好请问这个场景多少钱 | How much is this? |
| Thank you very much. | thank you very much | 非常感谢 |
| 非常感谢您的帮助。 | 那稍大一些里的房租 | That's a little bigger. |

1/4 完整正确、1/4 部分正确、2/4 错误（仅这四条合成样本的人工判断，不代表统计准确率）。将正确参考文字直接交给 Argos 时，四句语义正确，主要识别瓶颈为小型 Vosk 模型和合成音色。实测 ASR 2.668–18.163 秒、MT 0.147–4.797 秒、eSpeak 合成 0.033–0.108 秒，含冷启动，不含网络传输和实际播放。模型需预热和进一步真实人声、噪声、口音、数字与延迟验收，不应作为唯一商用语音引擎。

### 更准确的可选 Whisper 本地识别（仍需验收）

同一批合成音频另用项目原有 faster-whisper tiny（多语言、CPU int8、约 75 MB 权重）实测：

| 参考语义 | Whisper 识别 | Argos 译文 |
| --- | --- | --- |
| Hello. How much does this product cost? | Hello, how much does this product cost? | 你好,这产品要多少钱? |
| 您好，请问这个产品多少钱？ | 請問這個產品多少錢 | How much is this product? |
| Thank you very much. | Thank you very much. | 非常感谢 |
| 非常感谢您的帮助。 | 非常擔心的盘主 | A very worried owner. |

2/4 完整正确、1/4 部分正确（礼貌开场遗漏、核心问价保留）、1/4 错误；有改善，但未达到生产准确率。首次 ASR 15.966 秒，后三条 8.347、6.255、7.817 秒；MT 1.228、1.314、0.159、0.222 秒（不同合成语速、测试环境负载和实际输入会影响结果）。不能称为无等待实时同传。

要采用 Whisper 优先、Vosk 可选降级，在管理员手工安装 [官方多语言 tiny CTranslate2 模型](https://huggingface.co/Systran/faster-whisper-tiny) 并准备本地绝对路径后设置：

```sh
ASR_LOCAL=1
ASR_LOCAL_MODEL=/path/to/offline-models/whisper-tiny
HF_HUB_OFFLINE=1
TRANSFORMERS_OFFLINE=1
```

保留前述禁止云端和外部自托管回退的设置。模型文件需要包括 config.json、model.bin、tokenizer.json、vocabulary.txt，全部准备完成再启动；不要让运行时根据模型名称自行下载。实际测试版本 faster-whisper 1.2.1、CTranslate2 4.9.5。可先用无敏感内容的合成示例，在已启用授权的本地网关 `/api/transcribe` 分别试一次两个语种和目标译文，确认模型已载入同一服务进程，再开始测试房间。不要用真实客户电话预热。

## 许可证与模型来源

- [Vosk API](https://github.com/alphacep/vosk-api) 和 [模型目录](https://alphacephei.com/vosk/models/)：本次选择的两个小型模型为 Apache-2.0。
- [Argos 官方模型索引](https://github.com/argosopentech/argospm-index)：上述两个 1.9 模型压缩包内部 README 均注明其原始 OPUS 模型是 CC BY 4.0。署名：Jörg Tiedemann、Santhosh Thottingal，《OPUS-MT — Building open translation services for the World》，EAMT 2020。适配器使用 [CTranslate2](https://github.com/OpenNMT/CTranslate2) 和 [SentencePiece](https://github.com/google/sentencepiece) 直接推理，无需安装较大的完整 Argos/PyTorch 软件栈。
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 和 [tiny 模型](https://huggingface.co/Systran/faster-whisper-tiny)：MIT，手动下载并自行保管模型。
- [eSpeak NG](https://github.com/espeak-ng/espeak-ng)：GPL-3.0 或更高版本；仅用于可选本地合成音频基准，不随项目分发。生产语音可选其他合法、经许可审查的本地 TTS。
- 本文不是对商业使用的法律保证；上线或再分发模型前须核对具体模型版本、训练数据与供应方条款。本源码不分发第三方权重。
