"""One Mac, two origins. Validate HTTPS with our public CA, then exercise Chromium with fake devices."""

import asyncio
import base64
import hashlib
import re
import ssl
import sys
from pathlib import Path
from urllib.request import HTTPSHandler, ProxyHandler, build_opener

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from telemed.web_start import local_ip


async def expect(page, expression):
    for _ in range(60):
        if await page.evaluate(expression):
            return
        await asyncio.sleep(0.2)
    raise AssertionError(expression)


async def run(ip):
    patient_url = f"https://{ip}:8443/"
    folder = ROOT / "runtime/tls" / ip
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cadata=(folder / "Svyaz.cer").read_bytes())
    # No system trust changes. Verify signature chain, expiration and IP SAN.
    with build_opener(ProxyHandler({}), HTTPSHandler(context=ctx)).open(
        patient_url + "config", timeout=6
    ) as r:
        assert r.status == 200
    print("PASS: TLS certificate chain, IP, HTTPS")
    pub = x509.load_pem_x509_certificate((folder / "site.pem").read_bytes()).public_key()
    spki = pub.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    pin = base64.b64encode(hashlib.sha256(spki).digest()).decode()
    cmd = (ROOT / "Patient-Windows.cmd").read_bytes()
    assert b"\n" not in cmd.replace(b"\r\n", b"")
    script = cmd.decode("utf-8")
    settings = dict(re.findall(r'^set "(url|key)=([^"]+)"', script, re.MULTILINE))
    assert settings == {"url": patient_url + "#patient", "key": pin}
    assert "--ignore-certificate-errors " not in script and "PRIVATE KEY" not in script
    print("PASS: generated Windows file, URL, public key and CRLF")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            args=[
                "--ignore-certificate-errors-spki-list=" + settings["key"],
                "--no-proxy-server",
                "--use-fake-device-for-media-stream",
                "--use-fake-ui-for-media-stream",
                "--autoplay-policy=no-user-gesture-required",
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
            ]
        )
        a, b = [await browser.new_page(viewport={"width": 1280, "height": 720}) for _ in range(2)]
        for p in (a, b):
            await p.add_init_script(
                "window.PC=RTCPeerConnection;window.RTCPeerConnection=class extends PC{constructor(c){super(c);window.pc=this}}"
            )
            p.set_default_timeout(12000)
            p.on("pageerror", lambda e: print("JS error", e))
        await a.goto("http://127.0.0.1:8090/#doctor", wait_until="domcontentloaded")
        await a.wait_for_selector("#code:not(:empty)")
        await b.goto(settings["url"], wait_until="domcontentloaded")
        await b.wait_for_selector("#join")
        assert await b.evaluate("isSecureContext")
        assert not await b.is_visible("#create")
        await b.fill("#joinCode", await a.inner_text("#code"))
        await b.click("#join")
        await a.wait_for_selector("#connection.online")
        await b.fill("#draft", "Проверка HTTPS")
        await b.click("#send")
        await a.wait_for_selector("#messages .bubble")
        print("PASS: LAN address, code, WSS, chat and WebRTC")
        for p in (a, b):
            await p.click("#mic")
            await p.click("#camera")
        await b.click("#agree")
        for p in (a, b):
            await expect(p, "document.getElementById('remoteVideo').videoWidth>0")
            await expect(
                p,
                """async()=>Array.from((await pc.getStats()).values())
                .some(s=>s.type==='inbound-rtp'&&s.kind==='audio'&&s.packetsReceived>30)""",
            )
        await expect(b, "document.getElementById('faceState').textContent==='Лицо не найдено'")
        print(
            "PASS: browser device capture with fake sources, both audio/video directions, no face"
        )
        await a.click("#mic")
        await b.wait_for_selector("#remoteTile .mutedMic")
        await b.click("#camera")
        await a.wait_for_selector("#remoteVideo", state="hidden")
        await b.click("#hangup")
        await a.wait_for_selector("#messages .empty")
        await a.click("#hangup")
        print("PASS: mute, camera off and cleanup")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1] if len(sys.argv) > 1 else local_ip()))
