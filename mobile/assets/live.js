"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const state = {
    ws:null, room:null, role:null, language:null, peerLanguage:null, invite:null,
    ready:false, connected:0, pending:false, lastError:false, queue:[], mic:null, micEpoch:0,
    busy:false, speech:[], speaking:false, voiceEpoch:0,
    micStarting:false, sessionEpoch:0
  };
  const MAX_CAPTIONS=40, MAX_QUEUE=2, MAX_PHRASE_MS=3200;
  const secretPattern=/^[A-Za-z0-9_-]{8,160}$/;
  const langPattern=/^[a-z]{2,3}$/;
  const current=(socket,epoch)=>state.ws===socket&&state.sessionEpoch===epoch;
  const text=(id,message)=>$(id).textContent=message;
  function status(message){text("room-status",message)}
  function setBusy(value){state.busy=value;for(const id of ["create-room","join-room","invite-input","your-lang","partner-lang","gateway-token"])$(id).disabled=value}
  function updateControls(){
    $("start-mic").disabled=!state.ready||state.connected<2||!!state.mic||state.micStarting||!navigator.onLine;
    $("stop-mic").disabled=!state.mic&&!state.micStarting;
  }
  function parseInvite(input){
    const url=new URL(input.trim(),location.href);
    if(url.origin!==location.origin||url.pathname!=="/mobile-assets/live.html"||url.search)throw Error("邀请链接必须来自当前网关 / Invite must belong to this gateway");
    const params=new URLSearchParams(url.hash.slice(1)), room=params.get("room"),token=params.get("token"),language=params.get("language");
    if(!secretPattern.test(room||"")||!secretPattern.test(token||"")||!langPattern.test(language||""))throw Error("邀请链接无效 / Invalid invitation");
    return {room,token,language};
  }
  function inviteUrl(room,token,language){
    const url=new URL("/mobile-assets/live.html",location.origin);
    url.hash=new URLSearchParams({room,token,language}).toString();
    return url.href;
  }
  async function post(path,body,token){
    const controller=new AbortController();const timeout=setTimeout(()=>controller.abort(),15000);
    try{
      const headers={"Content-Type":"application/json"};
      if(token)headers.Authorization="Bearer "+token;
      const r=await fetch(path,{method:"POST",headers,body:JSON.stringify(body),cache:"no-store",credentials:"same-origin",redirect:"error",signal:controller.signal});
      if(!r.ok)throw Error(r.status===401?"未授权或令牌无效 / Unauthorized or invalid token":r.status===403?"当前网关未允许该访问 / Gateway denied access":r.status===404?"房间不可用 / Room not available":r.status===409?"房间已满或已失效 / Room full or expired":r.status===429?"服务繁忙，请稍后再试 / Busy; retry later":r.status===503?"本地同传引擎未启用或服务繁忙，请联系管理员 / Local interpreter unavailable or busy; contact administrator":"网关请求失败 / Gateway request failed ("+r.status+")");
      return await r.json();
    }catch(e){
      if(e.name==="AbortError"||e instanceof TypeError)throw Error("网络或网关不可用 / Network or gateway unavailable");
      throw e;
    }finally{clearTimeout(timeout)}
  }
  function displayLang(code){
    try{const zh=new Intl.DisplayNames(["zh-CN"],{type:"language"}).of(code),en=new Intl.DisplayNames(["en"],{type:"language"}).of(code);return zh+" · "+en}catch{return String(code)}
  }
  async function languages(){
    try{
      const r=await fetch("/api/languages",{cache:"no-store",redirect:"error"});if(!r.ok)return;
      const list=(await r.json()).languages;
      if(!Array.isArray(list))return;
      for(const id of ["your-lang","partner-lang"]){
        const select=$(id),v=select.value;select.replaceChildren();
        for(const item of list)if(langPattern.test(item?.code||""))select.add(new Option(item.name+" · "+item.en,item.code));
        if([...select.options].some(o=>o.value===v))select.value=v;
      }
    }catch{}
  }
  // A fragment never travels in the HTTP request. Erase from history immediately.
  if(location.hash){
    try{const invite=parseInvite(location.href);$("invite-input").value=inviteUrl(invite.room,invite.token,invite.language);$("create-form").hidden=true;text("entry-status","已收到邀请，点击加入 / Invitation received; tap Join")}
    catch(e){text("entry-status",e.message)}
    history.replaceState(null,"",location.pathname);
  }
  languages();
  function roomView(room,join,invite){
    state.room=room;state.role=join.role;state.language=join.language;state.peerLanguage=join.peer_language;state.invite=invite;
    $("start-card").hidden=true;$("room-card").hidden=false;$("caption-card").hidden=false;
    $("invite-panel").hidden=!invite;$("invite-output").value=invite||"";$("invite-output").hidden=true;$("invite-output").type="password";
    $("show-invite").textContent="显示邀请 / Show invite";$("invite-input").value="";$("gateway-token").value="";
    text("language-state",displayLang(state.language)+" ⇄ "+displayLang(state.peerLanguage));
    text("room-state","连接中… / Connecting");status("正在连接网关 / Connecting to gateway");updateControls();
  }
  async function enter(room,token,language,invite){
    const join=await post("/api/live/rooms/"+encodeURIComponent(room)+"/join",{token,language});
    if(!secretPattern.test(join?.session_token||"")||!langPattern.test(join.language||"")||!langPattern.test(join.peer_language||""))throw Error("网关响应无效 / Invalid gateway response");
    roomView(room,join,invite);
    const url=new URL("/api/live/rooms/"+encodeURIComponent(room)+"/ws",location.origin);url.protocol=location.protocol==="https:"?"wss:":"ws:";
    const epoch=++state.sessionEpoch;
    const socket=new WebSocket(url.href);
    state.ws=socket;socket.binaryType="arraybuffer";
    const connectTimeout=setTimeout(()=>{if(current(socket,epoch)&&!state.ready){leave("连接超时，请重新加入 / Connection timed out; rejoin")}},12000);
    socket.onopen=()=>{if(current(socket,epoch))socket.send(JSON.stringify({type:"auth",token:join.session_token}))};
    socket.onmessage=e=>{
      if(!current(socket,epoch)||typeof e.data!=="string")return;
      let m;try{m=JSON.parse(e.data)}catch{return}
      if(m.type==="ready"){
        clearTimeout(connectTimeout);state.ready=true;
        text("room-state","等待对方 / Waiting for partner");status("已连接；等候另一人加入 / Connected; waiting for peer");updateControls();
      }else if(m.type==="presence"){
        state.connected=Number(m.connected)||0;
        text("room-state",state.connected>=2?"双方在线 / Both online":"等待对方 / Waiting for partner");
        if(state.connected>=2){
          status("双方已连接；点击开启麦克风 / Both connected; tap Start mic");
        }else{
          stopMic(true);cancelSpeech();status("对方未在线，麦克风已关闭 / Peer offline; mic stopped");
        }
        updateControls();
      }else if(m.type==="processing"){
        state.lastError=false;status("正在识别和翻译 / Interpreting…");
      }else if(m.type==="idle"){
        state.pending=false;
        if(state.ready&&state.connected>=2&&state.mic){if(!state.lastError)status("可继续讲话 / Ready for next phrase");drain()}
      }else if(m.type==="translation"){
        if(!["incoming","outgoing"].includes(m.direction)||typeof m.translated_text!=="string"||typeof m.source_text!=="string")return;
        addCaption(m);
        if(m.direction==="incoming"&&$("auto-speak").checked)play(m.translated_text,m.language);
      }else if(m.type==="error"){
        state.lastError=true;status("此句处理失败 / Phrase not processed: "+String(m.message||"请重试 / Please retry").slice(0,240));
      }
    };
    socket.onerror=()=>{if(current(socket,epoch))status("连接异常 / Connection error")};
    socket.onclose=()=>{clearTimeout(connectTimeout);if(current(socket,epoch))leave("连接已关闭；请重新加入 / Connection closed; rejoin")};
  }
  $("create-room").onclick=async()=>{
    if(state.busy)return;
    if(!navigator.onLine){text("entry-status","设备离线 / Offline");return}
    const language=$("your-lang").value,peer_language=$("partner-lang").value;
    if(language===peer_language){text("entry-status","请选择不同的语言 / Select different languages");return}
    setBusy(true);text("entry-status","正在创建 / Creating…");
    try{
      const result=await post("/api/live/rooms",{language,peer_language},$("gateway-token").value.trim());
      if(!secretPattern.test(result?.room_id||"")||!secretPattern.test(result.room_token||"")||!secretPattern.test(result.peer_token||""))throw Error("网关响应无效 / Invalid gateway response");
      await enter(result.room_id,result.room_token,language,inviteUrl(result.room_id,result.peer_token,peer_language));
    }catch(e){if(state.room)leave(e.message);else text("entry-status",e.message)}
    finally{setBusy(false)}
  };
  $("join-room").onclick=async()=>{
    if(state.busy)return;setBusy(true);text("entry-status","正在加入 / Joining…");
    try{const i=parseInvite($("invite-input").value);await enter(i.room,i.token,i.language,null)}
    catch(e){if(state.room)leave(e.message);else text("entry-status",e.message)}
    finally{setBusy(false)}
  };
  $("show-invite").onclick=()=>{
    const input=$("invite-output");input.hidden=!input.hidden;input.type=input.hidden?"password":"text";$("show-invite").textContent=input.hidden?"显示邀请 / Show invite":"隐藏邀请 / Hide invite";
  };
  $("copy-invite").onclick=async()=>{
    if(!state.invite)return;
    try{await navigator.clipboard.writeText(state.invite);status("邀请已复制，请发送给可信参与者 / Invite copied; share only with the intended person")}
    catch{$("invite-output").hidden=false;$("invite-output").type="text";$("show-invite").textContent="隐藏邀请 / Hide invite";$("invite-output").focus();$("invite-output").select();status("请手动复制选中链接 / Copy selected invite manually")}
  };
  function send(message){
    if(!state.ws||state.ws.readyState!==WebSocket.OPEN)return false;
    try{state.ws.send(message);return true}catch{return false}
  }
  function drain(){
    if(state.pending||!state.ready||state.connected<2||!state.queue.length||!state.mic)return;
    if(!state.ws||state.ws.readyState!==WebSocket.OPEN)return;
    if(state.ws.bufferedAmount>500000){state.queue.length=0;status("网络拥堵，已跳过积压音频 / Network congestion; queued audio dropped");return}
    const wav=state.queue.shift();state.pending=true;
    if(!(send(JSON.stringify({type:"audio_start",mime:"audio/wav"}))&&send(wav)&&send(JSON.stringify({type:"audio_end"})))){
      state.pending=false;leave("发送失败，请重新加入 / Send failed; rejoin");
    }
  }
  function emitPhrase(parts,rate){
    if(!state.mic||state.connected<2)return;
    if(state.queue.length>=MAX_QUEUE){status("处理速度较慢，已跳过超出队列的语句；请稍停再说 / Interpreting too slowly; extra phrase dropped. Please pause.");return}
    state.queue.push(toWav(parts,rate));drain();
  }
  function toWav(parts,rate){
    const length=parts.reduce((n,a)=>n+a.length,0),input=new Float32Array(length);let i=0;
    for(const p of parts){input.set(p,i);i+=p.length}
    const outputRate=16000,n=Math.floor(length*outputRate/rate);
    const buffer=new ArrayBuffer(44+n*2),v=new DataView(buffer);
    const str=(offset,s)=>{for(let j=0;j<s.length;j++)v.setUint8(offset+j,s.charCodeAt(j))};
    str(0,"RIFF");v.setUint32(4,36+n*2,true);str(8,"WAVE");str(12,"fmt ");v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);v.setUint32(24,outputRate,true);v.setUint32(28,outputRate*2,true);v.setUint16(32,2,true);v.setUint16(34,16,true);str(36,"data");v.setUint32(40,n*2,true);
    for(let j=0;j<n;j++){
      const start=Math.floor(j*rate/outputRate),end=Math.min(length,Math.max(start+1,Math.floor((j+1)*rate/outputRate)));let sum=0;
      for(let k=start;k<end;k++)sum+=input[k];
      const p=Math.max(-1,Math.min(1,sum/(end-start)));v.setInt16(44+j*2,p<0?p*32768:p*32767,true);
    }
    return buffer;
  }
  function freshVad(){return {roll:[],rollMs:0,parts:[],ms:0,voiced:0,silence:0,trigger:0}}
  function consume(samples,mic){
    if(mic!==state.mic)return;
    if(state.connected<2||!state.ready||($("echo-pause").checked&&state.speaking)){mic.vad=freshVad();return}
    if(!samples.length)return;
    const data=new Float32Array(samples),ms=data.length*1000/mic.rate;
    const energy=Math.sqrt(data.reduce((sum,s)=>sum+s*s,0)/data.length);
    const v=mic.vad,voice=energy>=0.012;
    if(!v.parts.length){
      v.roll.push(data);v.rollMs+=ms;
      while(v.rollMs>240&&v.roll.length>1)v.rollMs-=v.roll.shift().length*1000/mic.rate;
      v.trigger=voice?v.trigger+ms:0;
      if(v.trigger>=80){v.parts=v.roll;v.ms=v.rollMs;v.voiced=v.trigger;v.roll=[];v.rollMs=0;text("mic-state","检测到语音 / Speaking…")}
    }else{
      v.parts.push(data);v.ms+=ms;
      if(voice){v.voiced+=ms;v.silence=0}else v.silence+=ms;
      if(v.silence>=400||v.ms>=MAX_PHRASE_MS){
        if(v.voiced>=150)emitPhrase(v.parts,mic.rate);
        mic.vad=freshVad();text("mic-state","麦克风已开启 / Mic on · listening");
      }
    }
  }
  function disconnectMic(mic){
    if(!mic)return;
    if(mic.tap?.port){mic.tap.port.onmessage=null;try{mic.tap.port.close()}catch{}}
    if(mic.tap)mic.tap.onaudioprocess=null;
    for(const node of [mic.tap,mic.source,mic.silent]){try{node?.disconnect()}catch{}}
    mic.stream?.getTracks().forEach(t=>t.stop());
    if(mic.context&&mic.context.state!=="closed")mic.context.close().catch(()=>{});
  }
  $("start-mic").onclick=async()=>{
    if(state.mic||state.micStarting||!state.ready||state.connected<2)return;
    if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia||!(window.AudioContext||window.webkitAudioContext)){
      status("浏览器没有安全麦克风权限；使用 HTTPS 或 localhost / Microphone requires HTTPS or localhost");return
    }
    const epoch=++state.micEpoch;state.micStarting=true;updateControls();
    let mic={vad:freshVad(),rate:0,context:null,source:null,tap:null,silent:null,stream:null};
    try{
      // Create/resume directly in the user gesture for Safari and mobile browsers.
      const Context=window.AudioContext||window.webkitAudioContext;
      mic.context=new Context();
      await mic.context.resume();
      mic.stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
      if(epoch!==state.micEpoch||!state.ready||state.connected<2){disconnectMic(mic);return}
      mic.rate=mic.context.sampleRate;mic.source=mic.context.createMediaStreamSource(mic.stream);
      try{
        if(!mic.context.audioWorklet||!window.AudioWorkletNode)throw Error("worklet unavailable");
        await mic.context.audioWorklet.addModule("/mobile-assets/live-worklet.js");
        mic.tap=new AudioWorkletNode(mic.context,"live-mic-tap",{numberOfInputs:1,numberOfOutputs:1,outputChannelCount:[1],channelCount:1,channelCountMode:"explicit"});
        mic.tap.port.onmessage=e=>{if(e.data instanceof Float32Array)consume(e.data,mic)};
      }catch{
        if(!mic.context.createScriptProcessor)throw Error("browser unsupported");
        mic.tap=mic.context.createScriptProcessor(1024,1,1);
        mic.tap.onaudioprocess=e=>{e.outputBuffer.getChannelData(0).fill(0);consume(e.inputBuffer.getChannelData(0),mic)};
      }
      if(epoch!==state.micEpoch||!state.ready||state.connected<2){disconnectMic(mic);return}
      mic.silent=mic.context.createGain();mic.silent.gain.value=0;mic.source.connect(mic.tap);mic.tap.connect(mic.silent);mic.silent.connect(mic.context.destination);
      state.mic=mic;state.lastError=false;for(const track of mic.stream.getAudioTracks())track.addEventListener("ended",()=>{if(state.mic===mic){stopMic(true);status("麦克风权限已结束 / Microphone disconnected")}});
      $("mic-state").classList.add("active");text("mic-state","麦克风已开启 / Mic on · listening");status("请分短句讲话 / Speak in short phrases");
    }catch(e){disconnectMic(mic);if(epoch===state.micEpoch)status("无法开启麦克风，请检查浏览器权限 / Microphone unavailable; check browser permission")}
    finally{if(epoch===state.micEpoch){state.micStarting=false;updateControls()}}
  };
  function stopMic(cancel){
    ++state.micEpoch;state.micStarting=false;const mic=state.mic;state.mic=null;
    disconnectMic(mic);state.queue.length=0;
    if(cancel&&state.pending)send(JSON.stringify({type:"cancel"}));
    $("mic-state").classList.remove("active");text("mic-state","麦克风已关闭 / Mic off");updateControls();
  }
  $("stop-mic").onclick=()=>{stopMic(true);status("已停止收音；已传输的音频无法撤回 / Mic stopped; previously sent audio cannot be recalled")};
  function localVoice(language){
    const synth=window.speechSynthesis;
    if(!synth||!window.SpeechSynthesisUtterance||!langPattern.test(language||""))return null;
    const voices=synth.getVoices().filter(v=>v.localService===true);
    return voices.find(v=>v.lang.toLowerCase().split(/[-_]/)[0]===language.toLowerCase())||null;
  }
  function play(content,language,manual=false){
    if(!localVoice(language)){text("voice-status","未找到本地 "+displayLang(language)+" 语音 / Local voice unavailable; captions only");return}
    if(state.speech.length>=MAX_QUEUE){text("voice-status","语音播放积压；请手动播放字幕 / Playback backlog; tap caption to replay");return}
    // A manual button click runs speak() synchronously for user-gesture protected browsers.
    state.speech.push({content,language});if(manual&&!state.speaking)speakNext();else speakNext();
  }
  function speakNext(){
    if(state.speaking||!state.speech.length||!state.ready)return;
    const {content,language}=state.speech.shift(),voice=localVoice(language);
    if(!voice){text("voice-status","本地语音不可用 / Local voice unavailable");return}
    const u=new SpeechSynthesisUtterance(content);u.voice=voice;u.lang=voice.lang;
    state.speaking=true;const epoch=state.voiceEpoch;
    if($("echo-pause").checked&&state.mic){state.mic.vad=freshVad();text("mic-state","播放中暂停收音 / Playback · capture paused")}
    let timedOut=false;
    const timeout=setTimeout(()=>{if(epoch!==state.voiceEpoch)return;timedOut=true;cancelSpeech();text("voice-status","播放超时，请点字幕手动播放 / Playback timed out; tap a caption")},Math.min(45000,5000+content.length*250));
    const done=error=>{
      clearTimeout(timeout);if(timedOut||epoch!==state.voiceEpoch)return;
      state.speaking=false;if(state.mic){state.mic.vad=freshVad();text("mic-state","麦克风已开启 / Mic on · listening")}
      text("voice-status",error?"无法自动播放，请点字幕手动播放 / Playback unavailable; tap a caption":"");speakNext();
    };
    u.onstart=()=>{if(epoch===state.voiceEpoch)text("voice-status","正在播放译音 / Playing translation")};
    u.onend=()=>done(false);u.onerror=()=>done(true);
    try{window.speechSynthesis.speak(u)}catch{done(true)}
  }
  function cancelSpeech(){
    ++state.voiceEpoch;state.speech.length=0;state.speaking=false;
    try{window.speechSynthesis?.cancel()}catch{}
    if(state.mic){state.mic.vad=freshVad();text("mic-state","麦克风已开启 / Mic on · listening")}
  }
  $("auto-speak").onchange=()=>{if(!$("auto-speak").checked)cancelSpeech()};
  $("echo-pause").onchange=()=>{if(state.mic)state.mic.vad=freshVad()};
  function addCaption(m){
    const article=document.createElement("article");article.className="caption "+m.direction;
    const title=document.createElement("small");title.textContent=(m.direction==="incoming"?"对方 / Peer":"我 / Me")+" · "+displayLang(m.source_language)+" → "+displayLang(m.language)+(Number.isFinite(m.elapsed_ms)?" · "+Math.round(m.elapsed_ms)+" ms (gateway)":"");
    const source=document.createElement("p");source.textContent=m.source_text.slice(0,10000);
    const target=document.createElement("p");target.className="translated";target.textContent=m.translated_text.slice(0,10000);
    article.append(title,source,target);
    if(m.direction==="incoming"){
      const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent="播放译音 / Play translation";button.onclick=()=>play(target.textContent,m.language,true);article.append(button);
    }
    const list=$("captions");list.append(article);while(list.children.length>MAX_CAPTIONS)list.firstChild.remove();$("no-captions").hidden=true;list.scrollTop=list.scrollHeight;
  }
  function clearCaptions(){$("captions").replaceChildren();$("no-captions").hidden=false}
  $("clear-captions").onclick=clearCaptions;
  function leave(reason){
    ++state.sessionEpoch;const socket=state.ws;state.ws=null;
    state.ready=false;state.connected=0;
    stopMic(false);cancelSpeech();state.pending=false;state.lastError=false;state.room=state.role=state.language=state.peerLanguage=state.invite=null;
    try{socket?.close()}catch{}
    $("invite-output").value="";$("invite-input").value="";$("gateway-token").value="";$("invite-panel").hidden=true;$("invite-output").hidden=true;$("invite-output").type="password";$("create-form").hidden=false;
    clearCaptions();text("voice-status","");text("language-state","");status("");
    $("room-card").hidden=true;$("caption-card").hidden=true;$("start-card").hidden=false;setBusy(false);
    text("entry-status",reason||"已退出；已停止麦克风、清空字幕 / Left; microphone stopped and captions cleared");
  }
  $("leave-room").onclick=()=>leave();
  addEventListener("offline",()=>{if(state.room)leave("网络断开；已停止麦克风 / Network disconnected; mic stopped")});
  addEventListener("pagehide",()=>{if(state.room)leave()});
  document.addEventListener("visibilitychange",()=>{if(document.hidden&&(state.mic||state.micStarting)){stopMic(true);status("页面进入后台，已关闭麦克风；返回后重新开启 / Backgrounded; restart mic when you return")}});
  updateControls();
})();
