"""Opt-in browser QA: real microphone/capture/playback graph using synthetic Chromium audio.

Requires playwright plus a local Chromium executable. No genuine speech/model/WhatsApp
connection, no paid external API. Run explicitly; not part of default unit suite.
"""
import asyncio
import base64
import json
import os
import shutil
import socket
from unittest.mock import patch

import uvicorn
from playwright.async_api import async_playwright
from websockets.exceptions import ConnectionClosed

import realtime_provider as rp
from app import app
from test_realtime_provider import fixture, handshake, ENV


async def main():
    executable = os.getenv("TEST_CHROMIUM") or shutil.which("chromium")
    if not executable:
        raise SystemExit("Set TEST_CHROMIUM to a local Chromium executable")
    input_bytes = {"en": 0, "zh": 0}

    async def upstream(ws):
        language, _ = await handshake(ws)
        sent = False
        try:
            while True:
                event = json.loads(await ws.recv())
                assert event["type"] == "session.input_audio_buffer.append"
                pcm = base64.b64decode(event["audio"], validate=True)
                input_bytes[language] += len(pcm)
                if input_bytes[language] > 9600 and not sent:
                    # Synthetic audio fixture proves rendering only, not translation accuracy.
                    await ws.send(json.dumps({"type":"session.output_audio.delta",
                                              "delta":base64.b64encode(b"\0\0"*2400).decode()}))
                    await ws.send(json.dumps({"type":"session.output_transcript.delta",
                                              "delta":"fixture-"+language}))
                    sent = True
        except ConnectionClosed:
            return

    with patch.dict(os.environ, {**ENV,"GATEWAY_TOKEN":"fixture-token","REALTIME_PUBLIC_ORIGIN":""}):
        async with fixture(upstream):
            sock=socket.socket();sock.bind(("127.0.0.1",0)); port=sock.getsockname()[1]
            url=f"http://127.0.0.1:{port}/live-cloud"
            srv=uvicorn.Server(uvicorn.Config(app,log_level="critical",access_log=False,proxy_headers=False))
            task=asyncio.create_task(srv.serve(sockets=[sock]))
            for _ in range(100):
                if srv.started: break
                await asyncio.sleep(.02)
            assert srv.started
            try:
                async with async_playwright() as pw:
                    browser=await pw.chromium.launch(executable_path=executable,headless=True,args=[
                        "--no-sandbox","--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream",
                        "--autoplay-policy=no-user-gesture-required"])
                    ctx1=await browser.new_context(viewport={"width":390,"height":844},permissions=["microphone"])
                    ctx2=await browser.new_context(viewport={"width":1280,"height":800},permissions=["microphone"])
                    for ctx in (ctx1,ctx2):
                        await ctx.add_init_script("""
                          window.fixturePlayCount=0;window.fixtureRates=[];
                          const original=AudioBufferSourceNode.prototype.start;
                          AudioBufferSourceNode.prototype.start=function(...args){
                            window.fixturePlayCount++;
                            window.fixtureRates.push(this.buffer.sampleRate);
                            return original.apply(this,args);
                          };
                        """)
                    a=await ctx1.new_page();b=await ctx2.new_page()
                    errors=[]
                    for p in (a,b):p.on("pageerror", lambda e:errors.append(str(e)))
                    await a.goto(url)
                    await a.locator("#token").fill("fixture-token")
                    await a.locator("#consent").check()
                    await a.locator("#start").click()
                    await a.locator("#inviteRow").wait_for(state="visible",timeout=10000)
                    invite=await a.locator("#invite").input_value()
                    await b.goto(invite)
                    assert "#" not in b.url
                    await b.locator("#consent").check()
                    await b.locator("#start").click()
                    await a.get_by_text("fixture-zh",exact=True).wait_for(timeout=15000)
                    await b.get_by_text("fixture-en",exact=True).wait_for(timeout=15000)
                    for p in (a,b):
                        await p.wait_for_function("window.fixturePlayCount >= 1")
                        assert await p.evaluate("window.fixtureRates.includes(24000)")
                    assert input_bytes["en"]>9600 and input_bytes["zh"]>9600
                    await a.locator("#mute").click()
                    if os.getenv("TEST_BACKGROUND_STOP") == "1":
                        await a.evaluate("""Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});
                           document.dispatchEvent(new Event('visibilitychange'));""")
                        await a.get_by_text("页面不在前台，通话已停止 / Page hidden; call ended",exact=True).wait_for(timeout=5000)
                    else:
                        await a.locator("#stop").click()
                    await b.get_by_text("通话结束 / Call ended",exact=True).wait_for(timeout=5000)
                    assert await a.locator("#captions").text_content() == ""
                    assert await b.locator("#captions").text_content() == ""
                    assert not errors,errors
                    await browser.close()
                    print("PASS: Chromium dual browser, fake media, actual PCM upload/translated playback, captions, consent, stop")
            finally:
                srv.should_exit=True
                await asyncio.wait_for(task,5)
                sock.close()
    assert rp._leases==0


if __name__=="__main__":
    asyncio.run(main())
