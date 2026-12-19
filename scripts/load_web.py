"""Repeatable single-Mac stress run against the local demo. Synthetic data only."""

import argparse
import asyncio
import csv
import json
import math
import os
import time
from pathlib import Path

import aiohttp
import psutil
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / os.environ.get("LOAD_OUT", "reports/load")
OUT.mkdir(exist_ok=True, parents=True)
URL = "http://127.0.0.1:8090"
fields = "profile trial rooms seconds cpu_pct ram_gib chat_count chat_p95_ms fps_min audio_min tracking_pct rows expected speech_p95_s passed".split()


def pct(values, p=0.95):
    return round(sorted(values)[math.ceil(len(values) * p) - 1], 2) if values else 0


def save(
    name,
    trial,
    n,
    start,
    samples,
    chat,
    passed,
    fps="",
    audio="",
    track="",
    rows="",
    expected="",
    delay="",
):
    row = dict(
        zip(
            fields,
            [
                name,
                trial,
                n,
                round(time.monotonic() - start, 1),
                round(sum(c for c, m in samples) / len(samples), 1),
                round(max(m for c, m in samples), 2),
                len(chat),
                pct(chat),
                fps,
                audio,
                track,
                rows,
                expected,
                delay,
                int(passed),
            ],
        )
    )
    path = OUT / "results.csv"
    new = not path.exists()
    with path.open("a") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        if new:
            writer.writeheader()
        writer.writerow(row)
    print(row, flush=True)


async def watch(samples):
    psutil.cpu_percent()
    while True:
        await asyncio.sleep(0.5)
        vm = psutil.virtual_memory()
        samples.append((psutil.cpu_percent(), (vm.total - vm.available) / 2**30))


async def until(sock, kind):
    while True:
        data = await sock.receive_json(timeout=10)
        if data["type"] == "denied":
            raise RuntimeError(data["text"])
        if data["type"] == kind:
            return data


async def chat_only(n, trial):
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=0)) as client:

        async def pair():
            a, b = [await client.ws_connect(URL + "/ws", origin=URL) for _ in range(2)]
            await a.send_json(dict(type="create"))
            code = (await until(a, "joined"))["code"]
            await b.send_json(dict(type="join", code=code))
            epoch = (await until(b, "joined"))["epoch"]
            while not (await until(a, "pair"))["ready"]:
                pass
            return a, b, epoch

        pairs = []
        for i in range(0, n, 15):
            pairs.extend(await asyncio.gather(*(pair() for _ in range(min(n - i, 15)))))
        times = []

        async def burst(pair, idx):
            a, b, epoch = pair
            if idx % 2:
                a, b = b, a
            t = time.perf_counter()
            await a.send_json(dict(type="chat", epoch=epoch, id=str(idx), text="а" * 100))
            row = (await until(b, "message"))["row"]
            times.append(1000 * (time.perf_counter() - t))
            assert row["id"] == str(idx)
            await until(a, "message")

        samples = []
        watcher = asyncio.create_task(watch(samples))
        start = time.monotonic()
        for i in range(8):
            await asyncio.gather(*(burst(p, i) for p in pairs))
            await asyncio.sleep(max(0, start + i + 1 - time.monotonic()))
        watcher.cancel()
        save("chat", trial, n, start, samples, times, len(times) == 8 * n and pct(times) <= 500)
        for a, b, _ in pairs:
            await a.send_json(dict(type="leave"))
        await asyncio.gather(*(w.close() for p in pairs for w in p[:2]))


# Browser instrumentation records counts and times. Never write chat content, images or voices.
INIT = """
window.Peer = RTCPeerConnection
window.RTCPeerConnection = class extends Peer{constructor(c){super(c);window.pc=this}}
window.timing={chat:[],rows:[],roles:[],errors:0}
const Original=WebSocket
window.WebSocket=class extends Original{
 constructor(url){
  super(url)
  this.addEventListener('message',e=>{
    if(typeof e.data!=='string')return
    const m=JSON.parse(e.data)
    if(m.type==='notice') timing.errors++
    if(m.type==='message' && m.row.role==='doctor')timing.chat.push(Date.now()-Number(m.row.text.slice(0,13)))
    if(m.type==='row'){
      timing.roles.push(m.row.role)
      timing.rows.push((Date.now()-m.row.at)/1000-(m.row.role==='doctor'?4.15:3.50))
      if(m.row.role==='patient'&&!m.row.text.includes('[ИМЯ_'))timing.errors++
    }
  })
 }
}
window.sample=async()=>{
 const stats=Array.from((await pc.getStats()).values())
 const s=k=>stats.find(v=>v.type==='inbound-rtp'&&v.kind===k)
 return {time:performance.now()/1000,frames:s('video')?.framesDecoded||0,
   audio:s('audio')?.packetsReceived||0,face:!!document.querySelector('#metrics b'),
   ok:pc.connectionState==='connected'}
}
"""


async def browsers(n, trial, profile, cycles):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            args=[
                "--autoplay-policy=no-user-gesture-required",
                "--disable-background-timer-throttling",
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
                "--enable-unsafe-swiftshader",
            ]
        )
        pages = []
        for i in range(n):
            a, b = [
                await browser.new_page(viewport={"width": 1130, "height": 720}) for _ in range(2)
            ]
            for p in (a, b):
                await p.add_init_script(INIT)
                p.set_default_timeout(12000)
            await a.goto(URL + "/#doctor", wait_until="domcontentloaded")
            await a.wait_for_selector("#code:not(:empty)")
            await b.goto(
                URL + "/#patient-" + await a.inner_text("#code"), wait_until="domcontentloaded"
            )
            await a.wait_for_selector("#connection.online")
            if profile == "full":
                await a.click("#textTab")
                await a.click("#start")
                await b.click("#allow")
                await a.click("#chatTab")
            if profile == "call":
                await b.click("[data-mode=off]")
            pages.extend([a, b])

        async def launch(p):
            await p.click("#demo")
            await p.click("#example")

        async def read():
            return await asyncio.gather(*(p.evaluate("sample()") for p in pages))

        async def post(p):
            await p.evaluate("""()=>{document.querySelector('#draft').value=Date.now()+' '+ 'a'.repeat(180);
                                document.querySelector('#composer').requestSubmit()}""")

        try:
            await asyncio.gather(*(launch(p) for p in pages))
            samples = []
            watcher = asyncio.create_task(watch(samples))
            start = time.monotonic()
            await asyncio.sleep(3)
            first = await read()
            checks = []
            count = 0
            duration = (cycles - 1) * 12 + 6 if profile == "full" else 15
            while time.monotonic() - start < duration:
                await asyncio.gather(*(post(p) for p in pages[::2]))
                count += n
                checks.extend(await read())
                await asyncio.sleep(1)
            if profile == "full":
                await asyncio.gather(*(p.click("#mic") for p in pages))
                await asyncio.sleep(10)
            last = await read()
            watcher.cancel()
            stats = await asyncio.gather(*(p.evaluate("timing") for p in pages))
            fps = round(
                min(
                    (b["frames"] - a["frames"]) / (b["time"] - a["time"])
                    for a, b in zip(first, last)
                ),
                1,
            )
            audio = min(b["audio"] - a["audio"] for a, b in zip(first, last))
            track = round(100 * sum(s["face"] for s in checks) / len(checks), 1)
            delays = [v for s in stats[1::2] for v in s["chat"]]
            latencies = [v for s in stats for v in s["rows"]]
            expected = 2 * n * cycles if profile == "full" else 0
            matched = sum(
                min(cycles, s["roles"].count(role))
                for s in stats[::2]
                for role in ("doctor", "patient")
            )
            passed = (
                all(s["ok"] for s in checks + last)
                and fps >= 12
                and audio > 0
                and (profile == "call" or track >= 90)
                and len(delays) == count
                and pct(delays) <= 500
                and all(not s["errors"] for s in stats)
            )
            if profile == "full":
                passed = (
                    passed
                    and pct(latencies) <= 10
                    and all(
                        s["roles"].count(r) == cycles for s in stats for r in ("doctor", "patient")
                    )
                )
            save(
                profile,
                trial,
                n,
                start,
                samples,
                delays,
                passed,
                fps,
                audio,
                track,
                matched,
                expected,
                pct(latencies),
            )
            with (OUT / "samples.jsonl").open("a") as f:
                print(
                    json.dumps(
                        dict(
                            profile=profile,
                            n=n,
                            trial=trial,
                            fps0=first,
                            fps1=last,
                            resources=samples,
                            timing=stats,
                        )
                    ),
                    file=f,
                )
        finally:
            await asyncio.gather(
                *(p.evaluate("document.getElementById('hangup').click()") for p in pages),
                return_exceptions=True,
            )
            await browser.close()


async def run(args):
    async with aiohttp.ClientSession() as c:
        config = await (await c.get(URL + "/config")).json()
        assert config["demo"] and (config["ai"] or args.profile != "full"), (
            "Запустите демо с моделями"
        )
    for n in args.rooms:
        if args.profile == "chat":
            await chat_only(n, args.trial)
        else:
            await browsers(n, args.trial, args.profile, args.cycles)
        await asyncio.sleep(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=["chat", "call", "face", "full"])
    parser.add_argument("rooms", type=int, nargs="+")
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--trial", type=int, default=1)
    asyncio.run(run(parser.parse_args()))
