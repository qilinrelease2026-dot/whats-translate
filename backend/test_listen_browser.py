"""Opt-in real Chromium UX flow: synthetic audio and mock ASR/MT; no real call."""
import asyncio, math, socket, struct, tempfile, wave
from pathlib import Path
from unittest.mock import patch
import uvicorn
from playwright.async_api import async_playwright
from asr import ASRResult
from engines import TranslationResult
import app as gateway
import os

TOKEN="fixture-listen-token"
async def main():
    executable=os.getenv("TEST_CHROMIUM")
    if not executable:raise SystemExit("Set TEST_CHROMIUM to the locally installed executable")
    with tempfile.TemporaryDirectory() as temp:
        sample=Path(temp)/"mic.wav"
        with wave.open(str(sample),"wb") as w:
            w.setparams((1,2,48000,0,"NONE","not compressed"))
            w.writeframes(b"".join(struct.pack("<h",int(7000*math.sin(2*math.pi*440*i/48000))) if i<48000 else b"\0\0" for i in range(120000)))
        with patch.object(gateway,"TOKEN",TOKEN),patch.object(gateway.asr_router,"allow_cloud",False),patch.object(gateway.router,"allow_cloud",False),patch.object(gateway.asr_router,"configured",return_value=["local"]),patch.object(gateway.router.local_phrase,"supported",return_value=True),patch.object(gateway.asr_router,"transcribe",return_value=ASRResult("Please confirm 50 cartons","local",True,"","en",.93)) as asr,patch.object(gateway.router,"translate",return_value=TranslationResult("请确认五十箱","fixture",True)):
            sock=socket.socket();sock.bind(("127.0.0.1",0));port=sock.getsockname()[1];base=f"http://127.0.0.1:{port}"
            server=uvicorn.Server(uvicorn.Config(gateway.app,log_level="critical",access_log=False,proxy_headers=False))
            task=asyncio.create_task(server.serve(sockets=[sock]))
            for _ in range(100):
                if server.started:break
                await asyncio.sleep(.05)
            assert server.started
            try:
                async with async_playwright() as p:
                    browser=await p.chromium.launch(executable_path=executable,headless=True,args=["--no-sandbox","--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream","--use-file-for-fake-audio-capture="+str(sample)])
                    for width in (320,390,412,1280):
                        ctx=await browser.new_context(viewport={"width":width,"height":844},permissions=["microphone"])
                        await ctx.add_init_script("""window.fixtureTracks=[];const original=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);navigator.mediaDevices.getUserMedia=async constraints=>{const stream=await original(constraints);fixtureTracks.push(...stream.getTracks());return stream;};""")
                        page=await ctx.new_page();errors=[];outside=[]
                        page.on("pageerror",lambda e:errors.append(str(e)))
                        page.on("request",lambda r:outside.append(r.url) if not r.url.startswith(base+"/") else None)
                        await page.goto(base+"/m");await page.get_by_text("识别翻译已配置",exact=False).wait_for()
                        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
                        assert await page.locator("#begin-call").is_disabled()
                        assert await page.evaluate("fixtureTracks.length===0")
                        await page.locator("#test-mic").click();await page.get_by_text("麦克风权限检查通过",exact=False).wait_for()
                        await page.wait_for_function("fixtureTracks.every(t=>t.readyState==='ended')")
                        assert await page.locator("#begin-call").is_disabled()
                        await page.locator("#listen-token").fill(TOKEN);await page.locator("#listen-consent").check()
                        await page.locator("#begin-call").click();await page.get_by_text("请确认五十箱",exact=True).wait_for(timeout=20000)
                        assert await page.get_by_text("Please confirm 50 cartons",exact=True).is_visible()
                        assert await page.evaluate("fixtureTracks.some(t=>t.readyState==='live')")
                        assert await page.get_by_text("英语 · 语音模型检测",exact=False).count()>=1
                        await page.get_by_label("可选国际区号").select_option("+1")
                        assert await page.get_by_text("多个国家/地区共享（无法仅凭区号确定）",exact=False).count()>=1
                        await page.locator("#pause-listen").click();await page.wait_for_function("fixtureTracks.every(t=>t.readyState==='ended')")
                        before=await page.locator("#listen-captions article").count();await page.wait_for_timeout(300);assert await page.locator("#listen-captions article").count()==before
                        await page.locator("#begin-call").click();await page.wait_for_function("fixtureTracks.some(t=>t.readyState==='live')")
                        await page.evaluate("""Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'));""")
                        await page.wait_for_function("fixtureTracks.every(t=>t.readyState==='ended')")
                        await page.locator("#end-listen").click();assert await page.locator("#listen-captions").text_content()=="" and await page.locator("#listen-token").input_value()==""
                        assert not errors,errors
                        assert not outside,outside
                        print(f"PASS {width}px: initial no capture, permission test stops tracks, explicit consent, real PCM upload, original/Chinese fixture captions, pause, resume, background stop, end clears, no outside requests")
                        await ctx.close()
                    await browser.close()
                    assert asr.call_count>=2
            finally:
                server.should_exit=True
                await asyncio.wait_for(task,5);sock.close()
if __name__=="__main__":asyncio.run(main())
