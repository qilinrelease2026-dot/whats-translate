// 后台服务：仅做配置默认值，不发消息、不自动操作。
chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.sync.set({
    gateway: "http://127.0.0.1:8765",  // 自建翻译网关地址，用户可在 popup 改
    myLang: "zh",                       // 卖家自己的语言（译文显示语言）
    autoIncoming: true,                 // 收到消息自动显示译文
    showOriginal: true,                 // 保留原文
    keywordTrigger: false               // 是否只翻含关键词的消息（省额度）
  });
});
