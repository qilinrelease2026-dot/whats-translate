// Only user-selected gateway. Credentials stay in extension storage, not page DOM.
const defaults={gateway:"http://127.0.0.1:8765",myLang:"zh",outLang:"en",autoIncoming:false,autoVoice:false,showOriginal:true,keywordTrigger:false};
chrome.runtime.onInstalled.addListener(async()=>{const current=await chrome.storage.sync.get(defaults);await chrome.storage.sync.set({...current,autoIncoming:false,autoVoice:false});});
const paths=new Set(["/api/translate","/api/detect","/api/transcribe"]);
chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
 if(msg.type!=="wt:api"||!sender.url?.startsWith("https://web.whatsapp.com/")||!paths.has(msg.path))return;
 (async()=>{try{const cfg=await chrome.storage.sync.get(defaults);const {gatewayToken}=await chrome.storage.local.get("gatewayToken");
 if(msg.expectedGateway!==cfg.gateway||msg.expectedLang!==cfg.myLang||(msg.kind==="voice"&&!cfg.autoVoice)||(msg.kind==="incoming"&&!cfg.autoIncoming))throw Error("Settings changed; request cancelled");const u=new URL(cfg.gateway);if(u.protocol!=="https:"&&!(u.protocol==="http:"&&["127.0.0.1","localhost"].includes(u.hostname)))throw Error("Invalid gateway");
 if(u.username||u.password||u.search||u.hash)throw Error("Invalid gateway");
 const headers={"Content-Type":"application/json"};if(gatewayToken)headers.Authorization="Bearer "+gatewayToken;
 const r=await fetch(u.origin+msg.path,{method:"POST",redirect:"error",headers,body:JSON.stringify(msg.body||{}),cache:"no-store",signal:AbortSignal.timeout(90000)});if(!r.ok)throw Error("HTTP "+r.status);reply({data:await r.json()});}catch(e){reply({error:e.message||"Gateway unavailable"});}})();return true;
});
