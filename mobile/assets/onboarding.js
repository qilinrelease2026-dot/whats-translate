"use strict";
(() => {
  const $=id=>document.getElementById(id),set=(id,t)=>$(id).textContent=t;
  let configured=false,tokenRequired=false,refresh=0,initialAuto=true,mic=false,testing=false,testEpoch=0,testingStream=null;
  let active=false,starting=false,epoch=0,capture=null,queue=[],working=false,request=null,ended=false;
  const secure=()=>window.isSecureContext&&!!navigator.mediaDevices?.getUserMedia&&!!(window.AudioContext||window.webkitAudioContext);
  const langs=()=>({source:$("listen-source").value,target:$("listen-target").value});
  const languageView=window.LanguageRegion.mount($("listen-language-region"));
  const resetSpeech=()=>languageView.updateSpeech(window.LanguageRegion.selectedLanguage(langs().source));
  const token=()=>$("listen-token").value.trim();
  const constraint=()=>({audio:$("listen-device").value?{deviceId:{exact:$("listen-device").value},channelCount:1,echoCancellation:false,noiseSuppression:false,autoGainControl:false}:{channelCount:1,echoCancellation:false,noiseSuppression:false,autoGainControl:false},video:false});
  const status=t=>set("wizard-status",t);
  function controls(){
    const busy=active||starting;
    $("listen-setup").hidden=busy;$("listen-active-summary").hidden=!busy;
    $("listen-source").disabled=$("listen-target").disabled=$("listen-device").disabled=$("listen-consent").disabled=$("listen-token").disabled=busy;
    $("refresh-setup").disabled=busy; $("test-mic").disabled=!secure()||!navigator.onLine||testing||busy;
    $("begin-call").disabled=busy||!configured||!secure()||!navigator.onLine||!mic||!$("listen-consent").checked||(tokenRequired&&!token());
    $("pause-listen").disabled=!busy; $("end-listen").disabled=!busy&&$("listen-output").hidden;
    $("begin-call").textContent=ended?"重新开始看字幕":$("listen-output").hidden?"开始看翻译字幕":"继续看字幕";
    const step=busy?2:ended?3:mic?1:0;
    [...$("listen-steps").children].forEach((li,i)=>li.classList.toggle("current",i===step));
  }
  async function readConfig(){
    const gen=++refresh;configured=false;set("listen-engine","正在检查网关配置……");controls();
    set("device-check",!navigator.onLine?"设备离线，请检查网络。":secure()?"设备支持安全麦克风访问 · 检测后才继续。":"请用 HTTPS 安全网页和现代浏览器；同机手机个人通话不支持直接取音。");
    const c=new AbortController(),timer=setTimeout(()=>c.abort(),6000);
    try{const r=await fetch("/api/listen/status?"+new URLSearchParams(langs()),{cache:"no-store",redirect:"error",signal:c.signal});if(!r.ok)throw Error();const data=await r.json();if(gen!==refresh)return;configured=data.configured===true;const first=initialAuto;initialAuto=false;if(first&&langs().source===""&&!configured&&!data.cloud_blocked){$("listen-source").value="en";resetSpeech();status("当前网关未启用自动语种识别；已选择英语，也可手动更改。");return readConfig();}tokenRequired=data.gateway_token_required===true;$("listen-auth").hidden=!tokenRequired;if(tokenRequired&&!token())$("listen-auth").open=true;set("listen-engine",configured?"识别翻译已配置（尚未验证真实速度和质量）。":data.cloud_blocked?"当前网关允许云端回退，本模式已拒绝使用；请联系管理员。":"此语言组合的可信识别/翻译未配置，请联系管理员。");}
    catch{if(gen===refresh)set("listen-engine","无法检查网关，请检查网络后重试。")}finally{clearTimeout(timer);if(gen===refresh)controls()}
  }
  async function listLanguages(){try{const r=await fetch("/api/languages",{cache:"no-store",redirect:"error"});if(!r.ok)return;const data=await r.json();if(!Array.isArray(data.languages))return;for(const id of ["listen-source","listen-target"]){const sel=$(id),v=sel.value;for(const item of data.languages)if(/^[a-z]{2,3}$/.test(item.code)&&![...sel.options].some(o=>o.value===item.code))sel.add(new Option(item.name+" · "+item.en,item.code));sel.value=v;}}catch{}}
  $("test-mic").onclick=async()=>{
    if(testing||!secure())return;const gen=++testEpoch;testing=true;mic=false;set("mic-check","请允许浏览器使用麦克风……");controls();
    let stream;try{stream=await navigator.mediaDevices.getUserMedia(constraint());if(gen!==testEpoch){stream.getTracks().forEach(t=>t.stop());return;}testingStream=stream;mic=stream.getAudioTracks().some(t=>t.readyState==="live");set("mic-check",mic?"麦克风权限检查通过 · 检测不会上传音频。":"没有可用的输入设备，请连接麦克风重试。");
      if(navigator.mediaDevices.enumerateDevices){const devices=await navigator.mediaDevices.enumerateDevices();if(gen===testEpoch){const sel=$("listen-device"),previous=sel.value;sel.replaceChildren(new Option("默认麦克风 / 输入设备",""));let count=0;for(const d of devices)if(d.kind==="audioinput"&&d.deviceId)sel.add(new Option(d.label||"麦克风 "+(++count),d.deviceId));if([...sel.options].some(o=>o.value===previous))sel.value=previous;}}
    }catch{if(gen===testEpoch){mic=false;set("mic-check","麦克风不可用。请在浏览器或系统设置允许本站访问麦克风，再点击检测。")}}finally{stream?.getTracks().forEach(t=>t.stop());if(testingStream===stream)testingStream=null;if(gen===testEpoch){testing=false;controls()}}
  };
  $("listen-device").onchange=()=>{mic=false;set("mic-check","已切换输入设备，请重新检测。");controls()};
  function fresh(){return {roll:[],rollMs:0,parts:[],ms:0,voiced:0,silence:0,trigger:0}}
  function consume(input,c){if(c!==capture||!active||!input.length)return;
    const samples=new Float32Array(input),ms=samples.length*1000/c.rate,v=c.vad,voice=Math.sqrt(samples.reduce((s,x)=>s+x*x,0)/samples.length)>=.012;
    if(!v.parts.length){v.roll.push(samples);v.rollMs+=ms;while(v.rollMs>240&&v.roll.length>1)v.rollMs-=v.roll.shift().length*1000/c.rate;v.trigger=voice?v.trigger+ms:0;if(v.trigger>=80){v.parts=v.roll;v.ms=v.rollMs;v.voiced=v.trigger;v.roll=[];v.rollMs=0;status("检测到语音，正在收音……")}}
    else{v.parts.push(samples);v.ms+=ms;if(voice){v.voiced+=ms;v.silence=0}else v.silence+=ms;if(v.silence>=400||v.ms>=3200){if(v.voiced>=150)enqueue(wav(v.parts,c.rate));c.vad=fresh()}}
  }
  function wav(parts,rate){
    const length=parts.reduce((n,a)=>n+a.length,0),input=new Float32Array(length);let i=0;for(const p of parts){input.set(p,i);i+=p.length}
    const n=Math.floor(length*16000/rate),buffer=new ArrayBuffer(44+n*2),v=new DataView(buffer),str=(o,s)=>{for(let j=0;j<s.length;j++)v.setUint8(o+j,s.charCodeAt(j))};
    str(0,"RIFF");v.setUint32(4,36+n*2,true);str(8,"WAVE");str(12,"fmt ");v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);v.setUint32(24,16000,true);v.setUint32(28,32000,true);v.setUint16(32,2,true);v.setUint16(34,16,true);str(36,"data");v.setUint32(40,n*2,true);
    for(let j=0;j<n;j++){const a=Math.floor(j*rate/16000),b=Math.min(length,Math.max(a+1,Math.floor((j+1)*rate/16000)));let sum=0;for(let k=a;k<b;k++)sum+=input[k];const p=Math.min(1,Math.max(-1,sum/(b-a)));v.setInt16(44+j*2,p<0?p*32768:p*32767,true)}return buffer;
  }
  function enqueue(buffer){if(queue.length>=2){status("识别较慢，已跳过部分音频。请稍停再说，或手动暂停。");return;}queue.push(buffer);drain()}
  function addCaption(data){const card=document.createElement("article");card.className="listen-caption";const clue=document.createElement("small");clue.textContent="本句语音 · "+window.LanguageRegion.speechLabel(data.speech_language);card.append(clue,document.createElement("br"));for(const [label,value] of [["原文",data.text],["译文",data.translate_ok?data.translated:"翻译失败，请核对原文并重试。"]]){const title=document.createElement("small");title.textContent=label;const p=document.createElement("p");p.textContent=value;card.append(title,p)}const list=$("listen-captions");list.append(card);while(list.children.length>40)list.firstChild.remove();$("listen-empty").hidden=true;list.scrollTop=list.scrollHeight;}
  async function drain(){if(!active||working||!queue.length)return;const gen=epoch,buffer=queue.shift(),c=new AbortController();request=c;working=true;const timer=setTimeout(()=>c.abort(),45000);status("正在识别和翻译……");try{const headers={"Content-Type":"audio/wav"};if(token())headers.Authorization="Bearer "+token();const r=await fetch("/api/listen/phrase?"+new URLSearchParams(langs()),{method:"POST",headers,body:buffer,cache:"no-store",credentials:"same-origin",redirect:"error",signal:c.signal});if(gen!==epoch)return;if(!r.ok){if([401,403,503].includes(r.status)){pause(r.status===401?"网站密码不正确，请检查管理员提供的凭据。":r.status===403?"网站来源或权限配置错误，请联系管理员。":"识别翻译服务不可用，请联系管理员。",false);return;}throw Error(r.status===429?"识别服务繁忙，请稍后重试。":"短句识别请求失败，请重试。")}const d=await r.json();if(gen!==epoch)return;languageView.updateSpeech(d.speech_language);if(d.ok===true&&typeof d.text==="string"&&d.text){addCaption(d);status(d.translate_ok?"已显示翻译 · 继续听语音":d.speech_language?.status==="unknown"?"已显示原文，语音语言未能可靠检测；可手动选择语言后重试。":"原文已显示，但翻译失败；请检查语言组合或服务。")}else status("此句未能识别，请调整音源、降低噪声或重试。")}
    catch(e){if(gen===epoch)status(e.name==="AbortError"?"识别超时，已忽略该段，请重试。":e.message||"网络异常，请重试。")}
    finally{clearTimeout(timer);if(gen===epoch){request=null;working=false;drain()}}
  }
  function release(c){if(!c)return;try{if(c.tap?.port)c.tap.port.onmessage=null;if(c.tap)c.tap.onaudioprocess=null;for(const n of [c.tap,c.source,c.silent])n?.disconnect();}catch{}c.stream?.getTracks().forEach(t=>t.stop());c.context?.close().catch(()=>{})}
  function pause(reason,clear){++epoch;active=starting=false;request?.abort();request=null;working=false;queue=[];const c=capture;capture=null;release(c);if(clear){languageView.reset();$("listen-captions").replaceChildren();$("listen-empty").hidden=false;$("listen-output").hidden=true;$("listen-token").value="";$("listen-consent").checked=false;ended=true;}status(reason);controls()}
  $("begin-call").onclick=async()=>{if($("begin-call").disabled)return;const gen=++epoch;starting=true;ended=false;controls();status("准备开启麦克风……");let c={vad:fresh(),rate:0};
    try{const Context=window.AudioContext||window.webkitAudioContext;c.context=new Context();await c.context.resume();if(gen!==epoch){release(c);return;}c.stream=await navigator.mediaDevices.getUserMedia(constraint());if(gen!==epoch||document.hidden){release(c);if(gen===epoch)pause("页面不在前台；请重新开始。",false);return;}c.rate=c.context.sampleRate;c.source=c.context.createMediaStreamSource(c.stream);
      try{if(!c.context.audioWorklet||!window.AudioWorkletNode)throw Error();await c.context.audioWorklet.addModule("/mobile-assets/live-worklet.js");c.tap=new AudioWorkletNode(c.context,"live-mic-tap",{numberOfInputs:1,numberOfOutputs:1,outputChannelCount:[1],channelCount:1});c.tap.port.onmessage=e=>{if(e.data instanceof Float32Array)consume(e.data,c)};}catch{c.tap=c.context.createScriptProcessor(1024,1,1);c.tap.onaudioprocess=e=>{e.outputBuffer.getChannelData(0).fill(0);consume(e.inputBuffer.getChannelData(0),c)}}
      if(gen!==epoch||document.hidden){release(c);if(gen===epoch)pause("页面不在前台；请重新开始。",false);return;}c.silent=c.context.createGain();c.silent.gain.value=0;c.source.connect(c.tap);c.tap.connect(c.silent);c.silent.connect(c.context.destination);capture=c;active=true;starting=false;for(const track of c.stream.getAudioTracks())track.addEventListener("ended",()=>{if(capture===c)pause("麦克风已断开，请重新选择设备并开始。",false)});$("listen-output").hidden=false;status("正在听取语音 · 译文只显示在本页");controls();
    }catch{release(c);if(gen===epoch){mic=false;pause("无法开启麦克风，请允许本站访问麦克风并重新检测。",false)}}
  };
  $("pause-listen").onclick=()=>pause("已暂停，麦克风已关闭；字幕暂留本页，可继续。",false);
  $("end-listen").onclick=()=>pause("已结束，麦克风关闭，字幕与密码已清空；已发出的短句无法撤回。",true);
  for(const id of ["listen-source","listen-target"])$(id).onchange=()=>{if(!active&&!starting){initialAuto=false;resetSpeech();$("listen-captions").replaceChildren();$("listen-empty").hidden=false;readConfig()}};
  for(const id of ["listen-consent","listen-token"])$(id).addEventListener(id==="listen-consent"?"change":"input",controls);
  $("refresh-setup").onclick=readConfig;
  addEventListener("online",readConfig);addEventListener("offline",()=>{if(active||starting)pause("网络断开，已停止麦克风。恢复网络后可继续。",false);controls()});
  function cancelTest(){++testEpoch;testing=false;testingStream?.getTracks().forEach(t=>t.stop());testingStream=null;mic=false;set("mic-check","检测已取消，请重新检测。");controls()}
  document.addEventListener("visibilitychange",()=>{if(document.hidden){if(testing)cancelTest();if(active||starting)pause("页面进入后台，已暂停麦克风。返回后点击继续。",false)}});
  addEventListener("pagehide",()=>{cancelTest();pause("已离开。",true)});
  resetSpeech();listLanguages();readConfig();
})();
