(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const state = {enabled:false,ws:null,ctx:null,stream:null,source:null,node:null,gain:null,play:new Set(),next:0,generation:0,ready:false,muted:false};
  const guestInvite = new URLSearchParams(location.hash.slice(1)).get('invite');
  // Strip the secret from history/visible URL immediately; never send it in HTTP paths.
  if (location.hash) history.replaceState(null, '', location.pathname + location.search);
  if (guestInvite) {
    $('start').textContent='加入房间 / Join room';
    $('adminRow').hidden=true;
    $('language').value='en';
  }
  const status = text => { $('status').textContent=text; };

  // Streaming linear interpolation, preserving the fractional phase across block boundaries.
  function resampler(rate) {
    const step=rate/24000;
    let carry=0, hasCarry=false, offset=0;
    return function(input, muted){
      const data=new Float32Array(input.length+(hasCarry?1:0));
      if(hasCarry) data[0]=carry;
      if(!muted) data.set(input,hasCarry?1:0);
      else if(hasCarry) data[0]=0;
      if(!data.length)return new ArrayBuffer(0);
      const result=[];
      while(offset+1<data.length){
        const i=Math.floor(offset), f=offset-i;
        const s=Math.max(-1, Math.min(1, data[i]*(1-f)+data[i+1]*f));
        result.push(s<0 ? Math.round(s*32768):Math.round(s*32767));
        offset+=step;
      }
      offset-=data.length-1;
      carry=muted?0:data[data.length-1];
      hasCarry=true;
      const out=new ArrayBuffer(result.length*2), view=new DataView(out);
      result.forEach((v,i)=>view.setInt16(i*2,v,true));
      return out;
    };
  }

  function stop(reason, sendStop=true) {
    state.generation++;
    state.ready=false;
    const ws=state.ws;
    state.ws=null;
    if(ws){
      ws.onclose=ws.onerror=ws.onmessage=ws.onopen=null;
      try{ if(sendStop&&ws.readyState===WebSocket.OPEN) ws.send('stop'); ws.close(); }catch(_){}
    }
    for(const n of [state.source,state.node,state.gain])try{n?.disconnect();}catch(_){}
    if(state.node?.port)state.node.port.onmessage=null;
    if(state.node && 'onaudioprocess' in state.node)state.node.onaudioprocess=null;
    state.source=state.node=state.gain=null;
    state.stream?.getTracks().forEach(t=>t.stop());
    state.stream=null;
    for(const player of state.play)try{player.stop();}catch(_){}
    state.play.clear();
    if(state.ctx)state.ctx.close().catch(()=>{});
    state.ctx=null;
    state.next=0;
    state.muted=false;
    $('mute').textContent='静音 / Mute';
    $('start').disabled=!state.enabled;
    $('stop').disabled=true;
    $('mute').disabled=true;
    $('language').disabled=false;
    $('consent').disabled=false;
    $('inviteRow').hidden=true;
    $('invite').value='';
    $('token').value='';
    $('captions').textContent='';
    $('enableMic').hidden=true;
    $('enableMic').disabled=true;
    status(reason);
  }

  async function beginCapture(gen){
    if(gen!==state.generation||!state.ready||state.stream||document.hidden)return;
    $('enableMic').disabled=true;
    try{
      await state.ctx.resume();
      if(gen!==state.generation)return;
      const stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:true},video:false});
      if(gen!==state.generation||document.hidden){stream.getTracks().forEach(t=>t.stop());return;}
      state.stream=stream;
      stream.getTracks().forEach(t=>t.addEventListener('ended',()=>{if(gen===state.generation)stop('麦克风已停止 / Microphone stopped');}));
      await capture(gen);
      if(gen!==state.generation)return;
      $('enableMic').hidden=true;
      $('mute').disabled=false;
      status('实时双向翻译已连接 / Live translation connected');
    }catch(_){if(gen===state.generation)stop('无法启用麦克风 / Microphone unavailable');}
  }

  async function capture(gen) {
    if(!state.ctx || !state.stream) return;
    const ctx=state.ctx, stream=state.stream;
    const convert=resampler(ctx.sampleRate);
    const sendAudio=(samples)=>{
      if(gen!==state.generation||!state.ready||state.ws?.readyState!==WebSocket.OPEN)return;
      if(state.ws.bufferedAmount>48000){stop('网络拥堵，通话已停止 / Network congested; ended');return;}
      const bytes=convert(samples,state.muted);
      // On very low sample rates, split output into provider-bounded chunks.
      for(let i=0;i<bytes.byteLength;i+=24000) state.ws.send(bytes.slice(i,i+24000));
    };
    state.source=ctx.createMediaStreamSource(stream);
    let node;
    if(ctx.audioWorklet){
      try{
        await ctx.audioWorklet.addModule('/live-cloud/worklet.js');
        if(gen!==state.generation)return;
        node=new AudioWorkletNode(ctx,'pcm-collector',{numberOfInputs:1,numberOfOutputs:1,outputChannelCount:[1],channelCount:1});
        node.port.onmessage=e=>sendAudio(e.data);
      }catch(_){}
    }
    if(gen!==state.generation){node?.disconnect();return;}
    if(!node){
      node=ctx.createScriptProcessor(2048,1,1);
      node.onaudioprocess=e=>sendAudio(e.inputBuffer.getChannelData(0));
    }
    state.node=node;
    // Keep capture processor scheduled, without playing our own microphone.
    state.gain=ctx.createGain();
    state.gain.gain.value=0;
    state.source.connect(node);
    node.connect(state.gain);
    state.gain.connect(ctx.destination);
  }

  function playPCM(bytes){
    const ctx=state.ctx;
    if(!ctx||bytes.byteLength%2||!bytes.byteLength)return;
    if(ctx.state!=='running'){
      stop('声音输出暂停，重新加入 / Audio suspended; rejoin');return;
    }
    if(state.next-ctx.currentTime>5){stop('播放积压，通话已结束 / Audio backlog; ended');return;}
    const data=new DataView(bytes), n=bytes.byteLength/2;
    const buffer=ctx.createBuffer(1,n,24000), channel=buffer.getChannelData(0);
    for(let i=0;i<n;i++)channel[i]=data.getInt16(i*2,true)/32768;
    const player=ctx.createBufferSource();
    player.buffer=buffer;
    player.connect(ctx.destination);
    player.onended=()=>state.play.delete(player);
    state.play.add(player);
    state.next=Math.max(state.next,ctx.currentTime+0.06);
    player.start(state.next);
    state.next+=buffer.duration;
  }

  async function start(){
    if(!state.enabled){status('云同传服务尚未启用 / Cloud translation disabled');return;}
    if(state.ws||!$('consent').checked){status('请先明确同意 / Consent required');return;}
    if(!guestInvite&&!$('token').value){status('请输入网关密码 / Gateway token required');return;}
    if(!window.isSecureContext || !navigator.mediaDevices?.getUserMedia){
      status('需要 HTTPS 和麦克风授权 / HTTPS and microphone required');return;
    }
    const gen=++state.generation;
    $('start').disabled=true;
    $('stop').disabled=false;
    $('language').disabled=true;
    $('consent').disabled=true;
    $('captions').textContent='';
    status('准备连接翻译房间 / Connecting');
    try{
      const Context=window.AudioContext||window.webkitAudioContext;
      if(!Context)throw Error();
      const ctx=new Context();
      state.ctx=ctx;
      await ctx.resume();
      if(gen!==state.generation)return;
      const ws=new WebSocket((location.protocol==='https:'?'wss:':'ws:')+'//'+location.host+'/live-cloud/ws');
      state.ws=ws;
      ws.binaryType='arraybuffer';
      ws.onopen=()=>{
        if(gen!==state.generation)return;
        const data={action:guestInvite?'join':'create',language:$('language').value,consent:true};
        if(guestInvite)data.invite=guestInvite;else data.token=$('token').value;
        ws.send(JSON.stringify(data)); $('token').value='';
        status('等待连接 / Connecting');
      };
      ws.onmessage=e=>{
        if(gen!==state.generation)return;
        if(e.data instanceof ArrayBuffer){
          if(state.ready)playPCM(e.data);
          return;
        }
        try{
          const event=JSON.parse(e.data);
          if(event.type==='waiting'){
            $('invite').value=location.origin+'/live-cloud#invite='+encodeURIComponent(event.invite);
            $('inviteRow').hidden=false;
            status('请邀请另一位参与者，最多等待2分钟 / Invite the other person; wait up to 2 min');
          }else if(event.type==='connecting'){
            status('连接实时翻译服务 / Connecting translator');
          }else if(event.type==='ready'){
            state.ready=true;
            $('inviteRow').hidden=true;$('invite').value='';
            if(document.hidden){stop('页面不在前台，通话已停止 / Page hidden; call ended');return;}
            if(state.ctx.state!=='running'){
              $('enableMic').hidden=false;
              $('enableMic').disabled=false;
              status('点击启用麦克风 / Enable microphone');
            }else{
              status('请求麦克风权限 / Requesting microphone');
              beginCapture(gen);
            }
          }else if(event.type==='caption'&&typeof event.delta==='string'&&state.ready){
            $('captions').textContent=($('captions').textContent+event.delta).slice(-8000);
            $('captions').scrollTop=$('captions').scrollHeight;
          }else if(event.type==='ended'){
            const label={provider_error:'翻译服务失败 / Provider failed',timeout:'等待或通话超时 / Timed out',ended:'通话结束 / Call ended'};
            stop(label[event.reason]||label.ended,false);
          }else if(event.type==='error'){
            stop('房间或授权不可用 / Room or authorization unavailable',false);
          }
        }catch(_){stop('连接数据错误 / Connection data error');}
      };
      ws.onclose=()=>{if(gen===state.generation)stop('已断开或云服务未配置 / Disconnected or cloud disabled',false);};
      ws.onerror=()=>{if(gen===state.generation)stop('连接失败 / Connection failed',false);};
    }catch(_){if(gen===state.generation)stop('无法启用麦克风或连接 / Microphone or connection unavailable');}
  }

  $('start').addEventListener('click',start);
  $('enableMic').addEventListener('click',()=>beginCapture(state.generation));
  $('stop').addEventListener('click',()=>stop('通话已停止 / Call ended'));
  $('mute').addEventListener('click',()=>{state.muted=!state.muted;$('mute').textContent=state.muted?'解除静音 / Unmute':'静音 / Mute';});
  $('copy').addEventListener('click',async()=>{try{await navigator.clipboard.writeText($('invite').value);status('邀请已复制 / Invite copied');}catch(_){$('invite').select();}});
  addEventListener('pagehide',()=>stop('已停止 / Ended'));
  document.addEventListener('visibilitychange',()=>{if(document.hidden&&state.ready)stop('页面不在前台，通话已停止 / Page hidden; call ended');});
  fetch('/live-cloud/status',{cache:'no-store',credentials:'same-origin'}).then(async response=>{
    if(!response.ok)throw Error();
    const settings=await response.json();
    state.enabled=settings.enabled===true;
    $('start').disabled=!state.enabled;
    if(!state.enabled)status('云同传服务尚未启用 / Cloud translation disabled');
  }).catch(()=>status('无法检查云同传配置 / Cloud configuration unavailable'));

})();
