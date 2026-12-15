/* 语音音频拦截（页面主世界 / world: MAIN / document_start）
 *
 * WhatsApp Web 会把收到的语音条解密成 blob:https://web.whatsapp.com/<uuid>
 * 交给 <audio> 播放。我们只拦截这个已解密的 blob URL 并转给内容脚本，
 * 不去碰端到端加密、不拉 CDN、不读 WhatsApp 内部 Store——那是浏览器已经做好的事。
 *
 * 合规：不修改音频、不自动播放、不发送任何消息，只把 URL 交给扩展做转写显示。
 * 其他站点注入后是 no-op（manifest 已限定域名）。
 */
(() => {
  "use strict";
  const MARK = "__wt_voice_url__";

  function isVoiceUrl(v) {
    if (typeof v !== "string") return false;
    // WhatsApp Web 语音条：blob:https://web.whatsapp.com/...；blob 只在当前页有效
    return v.startsWith("blob:") || /\.ogg(\?|$)/i.test(v) || /\.opus(\?|$)/i.test(v);
  }

  try {
    const proto = HTMLMediaElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, "src");
    if (!desc || !desc.set) return;
    Object.defineProperty(proto, "src", {
      configurable: true,
      enumerable: desc.enumerable,
      get() { return desc.get.call(this); },
      set(value) {
        if (isVoiceUrl(value)) {
          try {
            window.postMessage({ [MARK]: true, url: value }, window.location.origin);
          } catch (_) { /* 跨源场景忽略，不打断页面播放 */ }
        }
        return desc.set.call(this, value);
      }
    });
  } catch (_) { /* 页面 CSP 或改动导致 patch 失败时静默降级，不影响用户 */ }
})();
