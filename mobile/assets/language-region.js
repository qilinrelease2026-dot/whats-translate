/* User-visible clues only: actual ASR language/dialing prefix. Never nationality/location. */
(() => {
  "use strict";
  const map = window.CallingCodeRegions || {};
  const languageNames = {zh:"中文",en:"英语",yue:"粤语",ja:"日语",ko:"韩语",fr:"法语",ru:"俄语",es:"西班牙语",de:"德语"};
  function display(code, type) {
    try {
      const name = new Intl.DisplayNames(["zh-CN"], {type, fallback:"none"}).of(code);
      return name || code;
    } catch (_) { return code; }
  }
  const languageName = code => languageNames[code] || display(code,"language");
  const blank = () => ({status:"unknown",code:null,confidence:null});
  const unknownRegion = () => ({status:"unknown",calling_code:null,region_codes:[]});
  function regionFromCallingCode(value) {
    if (value === "" || value === null || value === undefined) return unknownRegion();
    if (typeof value !== "string" || !/^\+[1-9][0-9]{0,2}$/.test(value)) return {...unknownRegion(),status:"invalid"};
    const values = map[value.slice(1)];
    if (!Array.isArray(values) || !values.length) return {...unknownRegion(),status:"invalid"};
    if (values.length === 1 && values[0] === "001") return {status:"non_geographic",calling_code:value,region_codes:[]};
    return {status:values.length === 1 ? "single" : "shared",calling_code:value,region_codes:values.slice()};
  }
  function regionLabel(meta) {
    // Never trust server-returned region descriptions; recompute local calling code map.
    const safe = meta?.status === "invalid" ? {...unknownRegion(),status:"invalid"} : regionFromCallingCode(meta?.calling_code);
    if (safe.status === "invalid") return "区号无效（请选择国际区号，不输入完整号码）";
    if (safe.status === "unknown") return "未知 · 未提供区号";
    if (safe.status === "non_geographic") return safe.calling_code+" · 非地理号码（不对应国家/地区）";
    const regions = safe.region_codes.map(x=> display(x,"region"));
    if (safe.status === "single") return safe.calling_code+" · "+regions[0];
    return safe.calling_code+" · 多个国家/地区共享（无法仅凭区号确定）："+regions.join("、");
  }
  function safeSpeech(meta) {
    const confidence = typeof meta?.confidence === "number" && Number.isFinite(meta.confidence) && meta.confidence >=0 && meta.confidence<=1 ? meta.confidence : null;
    if (meta?.status === "unknown") return {...blank(),confidence};
    if (!["selected","detected"].includes(meta?.status) || typeof meta.code !== "string" || !/^[a-z]{2,3}$/.test(meta.code)) return blank();
    if (meta.status === "detected" && confidence !== null && confidence < .5) return {...blank(),confidence};
    return {status:meta.status,code:meta.code,confidence:meta.status==="detected"?confidence:null};
  }
  function selectedLanguage(code) {
    return safeSpeech({status:"selected",code,confidence:null});
  }
  function speechLabel(meta) {
    const safe = safeSpeech(meta);
    if (safe.status === "unknown") return safe.confidence!==null ? "未知 · 识别可信度不足" : "未知 · 尚无可靠自动识别结果";
    if (safe.status === "selected") return languageName(safe.code)+" · 手动选择，非自动检测";
    return languageName(safe.code)+" · 语音模型检测"+(safe.confidence!==null ? "（语言分数 "+Math.round(safe.confidence*100)+"%）" : "（模型未提供语言分数）");
  }
  function mount(container) {
    if (!container || !(container instanceof Element)) throw new TypeError("metadata container required");
    const card=document.createElement("section");
    card.className="language-region-card";
    const title=document.createElement("h3"); title.textContent="识别线索";
    const lang=document.createElement("p"); lang.className="language-region-line";
    const langTitle=document.createElement("strong"); langTitle.textContent="检测到的语音语言：";
    const language=document.createElement("span"); language.setAttribute("role","status"); language.setAttribute("aria-live","polite"); language.textContent=speechLabel(blank());lang.append(langTitle,language);
    const label=document.createElement("label");label.textContent="号码国际区号（可选，不填完整号码）";
    const choice=document.createElement("select");choice.setAttribute("aria-label","可选国际区号");
    choice.add(new Option("未知 / 未提供",""));
    for(const code of Object.keys(map).sort((a,b)=>Number(a)-Number(b))) {
      const region=regionFromCallingCode("+"+code);
      const suffix=region.status==="single"?display(region.region_codes[0],"region"):region.status==="shared"?"多个国家/地区共享":"非地理号码";
      choice.add(new Option("+"+code+" · "+suffix,"+"+code));
    }
    label.append(choice);
    const place=document.createElement("p");place.className="language-region-line";
    const placeTitle=document.createElement("strong");placeTitle.textContent="号码区号所属国家/地区：";
    const region=document.createElement("span");region.setAttribute("role","status");region.setAttribute("aria-live","polite");region.textContent=regionLabel(unknownRegion());place.append(placeTitle,region);
    const note=document.createElement("small");note.textContent="区号不是国籍或所在地。此页不读取个人 WhatsApp 号码，不上传、存储或猜测区号；拾音可能包含双方声音，语言标签仅对应本句语音。";
    card.append(title,lang,label,place,note);container.append(card);
    choice.addEventListener("change",()=>{region.textContent=regionLabel(regionFromCallingCode(choice.value));});
    return {
      updateSpeech(meta){language.textContent=speechLabel(meta);},
      updateRegion(meta){const safe=regionFromCallingCode(meta?.calling_code);choice.value=safe.calling_code||"";region.textContent=regionLabel(meta);},
      reset(){choice.value="";language.textContent=speechLabel(blank());region.textContent=regionLabel(unknownRegion());},
      destroy(){card.remove();}
    };
  }
  window.LanguageRegion=Object.freeze({regionFromCallingCode,regionLabel,speechLabel,selectedLanguage,mount});
})();
