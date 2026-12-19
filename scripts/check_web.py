"""Two browser contexts. No physical devices or personal data."""

import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

base = "http://127.0.0.1:8090"
root = Path(__file__).resolve().parents[1]
output = root / "runtime"


async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            args=[
                "--autoplay-policy=no-user-gesture-required",
                "--disable-background-timer-throttling",
                "--disable-renderer-backgrounding",
                "--enable-unsafe-swiftshader",
            ]
        )
        a, b = [await browser.new_page(viewport={"width": 1366, "height": 768}) for _ in range(2)]
        for p in (a, b):
            p.set_default_timeout(12000)
            p.on("pageerror", lambda e: print("JS error", e))
            p.on(
                "console",
                lambda msg: (
                    print("browser", msg.text[:240]) if msg.type in ("warning", "error") else None
                ),
            )
            p.on(
                "response",
                lambda r: print("HTTP", r.status, r.url[:60]) if r.status >= 400 else None,
            )
        await a.goto(base + "/#doctor", wait_until="domcontentloaded")
        await a.wait_for_selector("#code:not(:empty)")
        code = await a.inner_text("#code")
        await b.goto(base + "/#patient-" + code, wait_until="domcontentloaded")
        await a.wait_for_selector("#connection.online")
        await a.screenshot(path=output / "room.png")
        print("connected")
        await a.fill("#draft", "Привет! Проверка чата.")
        await a.click("#send")
        await b.wait_for_selector("#messages .bubble")
        await b.set_input_files("#file", output / "portrait.png")
        await a.wait_for_selector("#messages img")
        print("chat and image")
        await a.click("#textTab")
        await a.click("#start")
        await b.click("#allow")
        await b.click("#textTab")
        for p in (a, b):
            await p.click("#demo")
            await p.click("#example")
        await asyncio.sleep(4)
        print(
            "video state",
            await a.evaluate(
                "Array.from(document.querySelectorAll('video'),v=>[v.videoWidth,v.videoHeight,v.currentTime])"
            ),
        )
        print("tracking", await b.inner_text("#analysis"), await a.inner_text("#analysis"))
        await a.screenshot(path=output / "live.png")
        await a.wait_for_selector("#metrics b")
        for mode in ("mesh", "points", "box"):
            await a.click("[data-mode=" + mode + "]")
            await a.wait_for_selector("[data-mode=" + mode + "].active")
            await asyncio.sleep(0.4)
            assert await a.evaluate(
                "document.getElementById('remoteCanvas').getContext('2d').getImageData(0,0,640,480).data.some(x=>x>0)"
            )
        await a.click("[data-mode=mesh]")
        await a.wait_for_selector("#rows mark", timeout=40000)
        await b.wait_for_selector("#rows mark")
        await a.wait_for_selector("#rows .doctor", timeout=25000)
        await b.wait_for_selector("#rows .doctor", timeout=25000)
        print("rows", await a.inner_text("#rows"))
        assert "Петров" not in await a.inner_text("#rows")
        await a.screenshot(path=output / "full.png")
        async with a.expect_download() as dl:
            await a.click("#export")
        assert "Петров" not in Path(await (await dl.value).path()).read_text()
        assert not await b.is_visible("#export")
        await b.click("#camera")
        await a.wait_for_selector("#remoteVideo", state="hidden")
        await b.click("#hangup")
        await a.wait_for_selector("#messages .empty", state="attached")
        await a.wait_for_selector("#rows .empty")
        await a.click("#hangup")
        print("PASS")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
